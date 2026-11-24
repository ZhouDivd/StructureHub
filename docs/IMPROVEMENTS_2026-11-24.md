# StructAI Hub 工程改进记录（1 + 2 + 3 + 4）

> 交付日期：2026-11-24（CST，UTC+8）
> 基线提交：`0b5248c`（验收报告 `docs/ACCEPTANCE_REPORT.md` 的受检版本）
> 本轮范围：落实验收后提出的四项工程改进，并补上统一 CI 入口。

---

## 0. 一句话结论

四项改进全部落地：**6 条工程不变量已从文档变成求解入口的硬约束**、**已知答案（闭式解 + 独立平衡复核）基准层已可一键跑并接入 CI**、**每次求解自动落 run manifest 且计算书附录可反查**、**编辑会话改为增量命令式撤销、GUI 后台任务可防重入/可取消/关窗不再硬杀线程**；`app.py` 从 84.3 KB/约 2 010 行拆到 70.2 KB/1 623 行。全量回归：**ruff 0 错、pytest 196 passed、xUnit 103 passed、MCP 12 工具**。

---

## 1. 不变量 → 代码硬约束（改进 1）

| 约束 | 落点 | 行为 |
| :--- | :--- | :--- |
| 交接前必须平衡 | `abaqus/handoff.py::assert_handoff_solvable`、`equilibrium_blocker` | `runner.run()` 在**任何求解器启动前**校验，不平衡直接抛错 |
| 容差单一来源 | `handoff.py::BALANCE_TOLERANCE = 0.005` | 提取、校验、manifest 共用同一常量，不再各处写死 |
| 豁免必须留痕 | `EquilibriumCheck.exemption_reason` / `EXEMPTION_ATTACHED_AREAS` / `EXEMPTION_RESTRAINED_NODE` | 原来"挂板/带支座就默认平衡"的分支现在带原因字段，并写入 manifest 与计算书 |
| 暂存路径必须 ASCII | `runner.run()` 入口校验 | 非 ASCII staging root 直接 `ValueError`，避免 Abaqus/ETABS 静默失败 |
| 平衡结果必须落盘 | `runners/etabs_cli.py::_equilibrium_dict` → run manifest | 成功/失败分支都写 `all_passed / max_relative_error / case_count / tolerance` |
| 计算书必须能溯源 | `report/*::run_manifest` + `mcp_server::build_report(run_manifest_path)` | md 增「附录 A 运行溯源」，docx 增同名标题+表格；MCP 缺省按 USM 路径就近查 manifest |

测试：`python/tests/unit/test_handoff_enforcement.py`（含"不平衡交接被拒绝"的入口级断言）。

---

## 2. 已知答案基准验证层（改进 2）

新增 `structai.benchmarks` 包，**期望值全部来自材料力学闭式解，与求解器无关**：

- `cases.py`：悬臂、简支、轴向三个零自重算例（`density=0`、`self_weight_factor=0`），期望值给闭式公式与容差；
- `equilibrium.py`：只凭 USM 的几何/重度/荷载重算合力，与基底反力比对 `ΣR + ΣF = 0`；
  - 本轮补齐**组合工况**复核：按声明分项系数线性叠加各工况合力，可同时验证"求解器是否用对了分项系数"；
  - 报告的工况/组合分开计数，不再把组合行误判成"独立合力为 0"的超大误差。
- `runner.py` / `__main__.py`：
  - `python -m structai.benchmarks` — 实机跑 ETABS 闭式基准（`all_passed` 决定退出码）；
  - `--offline` — 生成算例包 + 对已有 `output/*_results.json` 做独立复核；
  - `--audit-only` — 只做复核；
  - `--gate` — **CI 门禁**：自重系数为 0 的工况必须与反力一致（相对误差 ≤ 0.005），否则退出码 1。

测试：`test_benchmarks_analytic.py`（闭式解与容差）、`test_equilibrium_audit.py`（本次新增：工况/组合/错系数/覆盖全部结果工况）。

### 2.1 基准层首轮实跑发现的问题（重要）

对仓库现有 6 个结果文件、42 个工况/组合跑了独立复核，得到：

| 模型 | 自重工况 DEAD：独立重算 vs 求解器 | 相对误差 | 结论 |
| :--- | ---: | ---: | :--- |
| `gh_grid_d12` / `gh_grid_d18` / `rhino_grid_10x10` 纯杆系 | 完全相等 | 0.000% | PASS |
| `rhino_frame_3story` | **3 523.50 kN vs 3 442.50 kN** | **2.299%** | REVIEW |
| `rhino_wall_frame_6story` | **18 986.40 kN vs 18 597.60 kN** | **2.048%** | REVIEW |

- **纯杆系模型分毫不差**，说明单位链、密度、截面面积换算这条链路是对的；
- 差异只出现在**带楼板自重的混凝土框架**上，且组合工况的偏差是自重工况的线性继承；
- 3 层框架差 **81 kN = 3.24 m³ × 25 kN/m³**，而 3.24 m³ 恰好等于 **36 根梁 × 0.18 m² × 0.5 m**。
- **推断（未经证实）**：求解器端可能按"端部刚域/净长"扣减了杆件自重（每端 0.25 m ≈ 柱截面 0.5 m 的一半）。要证实必须在 ETABS 侧查 frame end offsets / 自重计入长度，本轮**没有**启动 ETABS 联机核对，因此该结论标注为推断。

处置方式（诚实优先，不做"调容差掩盖"）：`--gate` 只对自重系数为 0 的工况设硬门禁（这类工况必须精确一致）；含自重工况输出 `REVIEW` 并在报告里写明"需人工确认建模口径，不代表平衡恒等式失效"。

**这条差异正是新增基准层的价值**：原来 149 个测试全绿也发现不了它，因为过去的验证都是"程序自洽"，没有独立于求解器的第二答案。

---

## 3. run manifest 运行溯源（改进 3）

- `run_manifest.py`：`RunManifest`（pydantic）、`sha256_file/fingerprint`、`start_manifest/finalize_manifest`、`manifest_path_for`、`find_manifest_for_usm`、md/docx 渲染；
- ETABS push/run、Abaqus run 的成功与失败分支都落 `*_run_manifest.json`，含输入 USM 指纹、求解器版本、耗时、平衡结论、产物路径；
- 计算书：Markdown 附录 A / Word 一级标题「附录 A 运行溯源」，把"这份计算书是哪次运行算出来的"钉死；
- MCP `build_report` 支持 `run_manifest_path`，不传则按 USM 路径就近查找。

测试：`test_run_manifest.py`。

---

## 4. 规模化短板重构（改进 4）

### 4.1 编辑会话：整模型深拷贝 → 增量命令式撤销

`viewer/editor.py` 重写历史层：

| 项 | 改前 | 改后 |
| :--- | :--- | :--- |
| 每步历史代价 | `model.model_copy(deep=True)` 全模型深拷贝 | 只记录被改对象（`_IndexedSwap` / `_LoadEdit` / `_DeleteMembersEdit`） |
| 200 杆模型做 3 次编辑 | 3 份完整模型副本 | `history_stats()["touched_objects"] <= 14`（测试断言） |
| 撤销语义 | 恢复整模型快照 | 命令自带的 `revert()`，`redo()` 重放 |
| 新增截面 | 无法回滚 | 撤销时移除本次新建的 `Section` |
| 点荷载替换 | 不可逆 | 记录被替换项，撤销恢复原荷载与原索引 |
| UI 接口 | `can_undo/can_redo` | 保持兼容，另加 `undo_label/redo_label/history_stats()` |

测试：`test_edit_history.py`（8 例：补丁体积、截面回滚、角色/释放往返、荷载创建与回滚、替换与清空、删杆件连带线荷载、`max_history` 截断、标签）。

### 4.2 后台任务：防重入 + 可取消 + 关窗不再硬杀

新增 `viewer/tasks.py`：

- `TaskController`：最多 1 个并发任务；忙时 `submit()` 返回 `False`（按钮同时置灰，双提交被拒并记日志）；
- `CancelToken`：协作式取消（`raise_if_cancelled()`），ETABS/Abaqus 任务在求解前后各设一个检查点；
- `shutdown(timeout)`：`cancel + requestInterruption + wait`，**替代原来对阻塞 QThread 无效的 `quit()`**；超时返回 `False` 让窗口决定，而不是假装关掉了；
- 信号：`busyChanged / taskStarted / taskSucceeded / taskFailed / taskCancelled / taskRejected`。

`app.py::closeEvent` 改为：

1. `shutdown(2000)`；2. 若仍有商业软件求解在跑 → 弹框询问"放弃等待并关闭"，默认 **No**（不再静默丢任务）；3. headless 模式直接 `event.ignore()`。

测试：`test_task_controller.py`（7 例：结果回收、忙时拒绝、取消生效、不可中断任务的 shutdown 返回 False、空池取消、token 语义）。

### 4.3 `app.py` 拆分

| 模块 | 职责 | 行数 |
| :--- | :---: | ---: |
| `viewer/app.py` | 窗口装配、渲染、控件同步、IPC | 1 623（改前约 2 010） |
| `viewer/solve_actions.py` | 求解/下传/报告四类长任务动作 + 忙态与取消入口 | 181 |
| `viewer/edit_actions.py` | 选择/聚焦、隔离隐藏、编辑应用、撤销重做、保存 | 274 |
| `viewer/tasks.py` | 任务控制器 | 191 |

`app.py` 由 84,309 B → **70,201 B（−17%）**；三个新模块均为纯 mixin，不改公共 API（`StructAIViewerWindow` 的方法名全部保留，既有测试无需改动）。

---

## 5. 统一 CI 入口（配套）

`scripts/run-acceptance.ps1`：

```
ruff check → pytest(offscreen Qt) → benchmarks --offline --gate → MCP 工具清单(=12) → dotnet build/test
```

- 自动回退到 `C:\Program Files\dotnet\dotnet.exe`（本机 `dotnet` 不在 PATH）；
- 参数：`-SkipDotnet / -SkipPytest / -SkipBenchmarks / -ExpectMcpTools 12`；
- 任一环节失败 → 退出码 1，并打印失败环节的末 25 行输出；
- 顺手修掉 `test_mcp_server.py` 的 stdio 握手用例的**竞态**：原写法 `subprocess.run(input=...)` 会立刻关闭 stdin，FastMCP 的 stdio 传输在 EOF 时可能丢掉仍在缓冲的请求（实测约 1/3 概率少一条响应）。改为 `Popen` 交互式写入、读到两条响应后再关 stdin，连跑 3 次稳定通过。

本轮实跑：`pwsh scripts/run-acceptance.ps1` → **PASSED**（ruff 0、pytest 196、gate PASS、MCP 12、dotnet build 0 错、xUnit 103）。

---

## 6. 验证证据（本轮实测）

| 检查 | 命令 | 结果 |
| :--- | :--- | :--- |
| 代码风格 | `ruff check python\src python\tests` | All checks passed |
| Python 单测 | `pytest python\tests -q`（`QT_QPA_PLATFORM=offscreen`） | **196 passed**（改前 149，验收时 177） |
| C# 单测 | `dotnet test -c Release --no-build` | **103 passed / 0 failed** |
| 解析基准 + 平衡复核 | `python -m structai.benchmarks --offline --gate` | 42 工况复核完成，门禁 PASS |
| MCP 工具面 | `structai-mcp --list-tools` | 12 个工具 |
| CI 总入口 | `pwsh scripts/run-acceptance.ps1` | PASSED |

---

## 7. 明确未做 / 下一轮建议

1. **未在 ETABS 22 上实跑闭式基准**（`python -m structai.benchmarks` 的实机分支）：需要拉起 ETABS 联机，本轮为避免长时间占用许可没有执行。建议在有许可窗口时跑一次，并把 `output/benchmarks/etabs/benchmark_report.md` 一起归档——这是"解析解对求解器"的最终证据。
2. **自重工况 2% 差异未定位到根因**：需要在 ETABS 侧核对 frame end offsets / 自重计入长度（见 2.1），确认后要么修 C# 侧建模、要么在计算书里显式披露口径。
3. **取消是协作式的**：ETABS/Abaqus 子进程不能被安全杀掉，取消只能"求解结束后不回填结果"。若要真正中断，需要把这层改成 `Popen` + 进程组终止，并处理许可释放。
4. `docs/ACCEPTANCE_CHECKLIST.md` 的 `1e-12` 笔误（P2-7）仍按"改清单不改代码"处理，本轮未动清单。
