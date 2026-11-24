# StructAI Hub 项目开发计划（v1.1 技术栈优选版）

> **一句话定位**：以 **Rhino 9 / Grasshopper（C#）** 为唯一建模前端、**ETABS 22（C# 强类型 OAPI）** 做整体结构分析、**Abaqus 2025（Python Headless）** 做关键节点精细分析、**VTK / PyVista（Python）** 做统一三维后处理，由 **Antigravity AI + MCP** 统一调度的“结构工程 AI 中台”。
>
> **v1.1 核心升级**：根据本机实测运行时环境（Rhino 9 = `.NET 10.0`、ETABS 22 = `.NET 8.0`、Abaqus 2025 = `Python 3.10.5`、VTK/MCP = `Python 3.15.2`），将技术栈优选为 **“C# 强类型几何与 CSI 引擎层 + Python 有限元节点/VTK/规范/MCP 编排层”** 的双语言架构，通过 **USM JSON Schema** 实现跨语言零歧义解耦。
>
> **项目代号**：StructAI Hub　|　**工程目录**：`D:\AntiGravity项目\StructAI-Hub`　|　**计划周期**：17 周（2026-11-25 ～ 2027-03-23）

---

## 一、项目目标与范围

### 1.1 核心目标（v1.0 必须达成）
1. **AI + C# 强类型建模**：在 Rhino 9 中通过 AI（rhino-ai `run_csharp`）或 Rhino C# 插件/手工建模，基于 `UserText` + 图层携带结构属性，用 `RhinoCommon` + `RTree` 高效导出为统一结构模型 USM（JSON）。
2. **一键整体分析（C# 原生 OAPI）**：通过编译型 C# 适配程序（`structai-etabs.exe`）直接引用 `ETABSv1.dll`，强类型推送 USM 至 ETABS 22 → 求解 → 高速回收完整结果至 USM 结果集。
3. **统一三维后处理（Python VTK/PyVista）**：独立 PySide6 + PyVista 桌面查看器渲染真实截面挤出模型、变形、内力图、模态动画、应力比云图，支持鼠标拾取并将构件/节点编号回传给 AI。
4. **整体 → 局部节点自动下传（核心卖点）**：点选关键节点 → 提取相连杆件几何、局部轴、截面与包络杆端内力 → 生成 Abaqus 实体节点模型并无头求解 → ODB 转 VTU 回显到同一视口。
5. **规范校核与计算书**：GB 50017 钢构件、GB 50011 层间位移角等基础校核，自动生成带高清图表的 Word / Markdown 计算书。

### 1.2 不在 v1.0 范围（进入 Backlog）
- 自研有限元求解器（明确不做，计算全部交给 ETABS / Abaqus）。
- SAP2000 适配（本机未安装，C# 适配器接口预留 `ICsiAdapter`，后续引入 `SAP2000v1.dll` 即可扩展）。
- Grasshopper 2（GH2）独立电池与商业级 Rhino/Yak（`.rhp`/`.yak`）打包发布（v1.0 已先交付 GH1 原生 `.gha` 电池库与 MCP `g1_*` 参数化闭环）。
- Web 版查看器（trame）、Tekla / Revit 导出、参数化优化闭环。

---

## 二、技术栈优选与本机实测环境

### 2.1 为什么采用“C# + Python 双引擎”？

| 领域 | 选用语言 | 本机实测运行环境 | 优选理由 |
| :--- | :--- | :--- | :--- |
| **Rhino 几何导出与拓扑清洗** | **C# (`.NET 10`)** | Rhino 9 (`RhinoCommon.dll`, `net10.0`) | 原生强类型调用 `RhinoCommon`；`RTree` 空间节点合并比 Python 快 10~100×；天然兼容 `rhino-ai` 的 `run_csharp`，后续零重构直接打包为 Rhino `.rhp` 插件或 GH `.gha` 电池 |
| **ETABS 22 批量推送与结果拉取** | **C# (`.NET 8 / 10`)** | ETABS 22 (`ETABSv1.dll`, `net8.0`) | 直接强类型引用 `ETABSv1.dll`（枚举 `eUnits`、`ref` 数组编译期检查），彻底消灭 Python `comtypes` 数错元组/类型错配痛点；大批量读写与提表提速 5~20× |
| **USM 跨语言契约** | **JSON Schema** | `usm.schema.json` | 单一事实源，同时映射 C# `StructAI.Core`（`System.Text.Json`）与 Python `structai.usm`（`Pydantic v2`），自动做跨语言序列化一致性回归测试 |
| **Abaqus 2025 精细节点分析** | **Python 3.10 / 3.15** | Abaqus 2025 内核 (`Python 3.10.5`) + `abaqus-mcp v4.1` | Abaqus 内核原生即为 Python，脚本生成、headless 求解与 ODB 提取天然契合 |
| **VTK 三维后处理查看器** | **Python 3.15** | `vtk 9.7.2` + `pyvista 0.49.2` + `pyvistaqt 0.14.0` + `PySide6 6.12.0` | 生态远超 C# ActiViz（开源版常年滞后且完整版收费），本机 3.15 已全部实测跑通 |
| **规范校核 / 计算书 / MCP 编排** | **Python 3.15** | `numpy 2.5.5` + `matplotlib 3.11.2` + `python-docx` + `mcp 1.30.0` (`<2`) | 公式迭代快、图表/Word 生态成熟、MCP 工具开发与维护成本最低 |

### 2.2 现有基础资产与缺口（已实测）

| 资产 / 工具 | 位置 / 版本 | 状态 |
| :--- | :--- | :--- |
| Rhino 9 + `rhino-ai` MCP（含 `run_csharp`） | `C:\Program Files\Rhino 9` | 已就绪（`net10.0`） |
| ETABS 22 + `csi-etabs` MCP（18 工具） | `C:\Program Files\Computers and Structures\ETABS 22` / `D:\AntiGravity项目\csi-mcp` | 已就绪（`net8.0`，OAPI v2.01） |
| Abaqus 2025 + `abaqus-mcp` v4.1（13 工具） | `C:\SIMULIA` / `D:\AntiGravity项目\Abaqus-mcp` | 已就绪（19 项单测通过） |
| Python 3.15.2 + VTK/PyVista Demo | `D:\AntiGravity项目\ETABS-Demo` | 已验证（3 层框架平衡与渲染通过） |
| **.NET SDK（编译 C# 必需）** | 本机仅装有 `.NET 8.0.4` & `10.0.2` Runtime，**未装 SDK** | **Phase 0 第一步安装**（`winget install Microsoft.DotNet.SDK.10`） |
| **Git（版本管理）** | 本机未安装 | **Phase 0 第一步安装**（`winget install Git.Git`） |

---

## 三、总体架构

```mermaid
flowchart LR
    AI["Antigravity AI 调度"] --> RMCP["rhino-ai MCP"]
    AI --> SMCP["structai-mcp Python 编排层"]
    AI --> EMCP["csi-etabs MCP 临时查表/设计"]
    AI --> AMCP["abaqus-mcp v4.1"]

    RMCP -->|"run_csharp / 插件"| RH["Rhino 9 C# StructAI.Rhino"]
    RMCP -->|"g1_* 参数化画布"| GH["Grasshopper 1 C# StructAI.Grasshopper (.gha)"]
    RH -->|"写入"| USM["USM JSON 跨语言契约"]
    GH -->|"写入"| USM
    SMCP -->|"gh_bridge.py / rhino_bridge.py"| USM
    SMCP -->|"调用 CLI"| ETCLI["structai-etabs.exe C# 强类型 OAPI"]
    ETCLI <-->|"ETABSv1.dll"| ET["ETABS 22 整体分析"]
    ETCLI -->|"回收结果"| RES["USM 结果集"]
    RES --> VW["VTK 查看器 PyVista + PySide6"]
    VW -->|"点选节点"| HO["节点下传模块 Python handoff"]
    HO -->|"生成 Abaqus 脚本"| AMCP
    AMCP --> AB["Abaqus 2025 headless"]
    AB -->|"ODB 转 VTU"| VW
    RES --> CK["规范校核 GB 50017 / 50011"]
    CK --> RP["Word / Markdown 计算书"]
    VW --> RP
```

### 3.1 分层职责
| 层 | 语言 | 内容 | 原则 |
| :--- | :--- | :--- | :--- |
| L0 商业软件 | — | Rhino 9 / Grasshopper 1、ETABS 22、Abaqus 2025 | 只当“建模画布”和“算力内核”，不耦合业务逻辑 |
| L1 跨语言契约 | JSON Schema | `schemas/usm.schema.json` | 唯一事实源，C# 与 Python 两侧模型严格对齐并通过互读测试 |
| L2 .NET 引擎层 | **C# (.NET 8/10)** | `StructAI.Core`、`StructAI.Rhino`、`StructAI.Grasshopper`（`net10.0-windows`, `.gha` 原生电池库 + `rhino-ai` `g1_*` MCP 参数化画布）、`StructAI.Etabs`（CLI + 类库） | 吃透 RhinoCommon、Grasshopper 1 SDK 与 `ETABSv1.dll` 强类型优势，零 COM 动态反射坑 |
| L3 Python 引擎层 | **Python 3.15** | `structai.usm`、`runners`（`etabs_cli.py` / `rhino_bridge.py` / `gh_bridge.py`）、`handoff`、`abaqus` 模板、`viewer`（VTK）、`checks`、`report` | 发挥 VTK/PyVista、Abaqus、科学计算与文档生成优势 |
| L4 MCP 编排层 | **Python 3.15** | `structai-mcp`（≤ 15 个高层工具）+ 现有 `rhino-ai`（含 `g1_*`）/ `csi-etabs` / `abaqus-mcp` | 屏蔽底层跨进程调用细节，向 AI 提供简洁任务级工具 |

### 3.2 关键设计决策（ADR）
1. **C# / Python 边界清晰，以 USM JSON + CLI 通信**：Python 编排层通过 `subprocess`（`stdin=DEVNULL`）调用编译好的 `structai-etabs.exe push|run|pull`（返回结构化 JSON），不在 Python 里用 `pythonnet` 强行混载 .NET 运行时，彻底规避跨运行时内存/线程崩溃。
2. **内部单位统一为 `kN-m-°C`**（与 ETABS `eUnits.kN_m_C` 一致）；Abaqus 适配器边界统一换算为 `N-mm-MPa`。
3. **局部轴沿用 CSI 约定**（1 轴 = `i→j`；2/3 轴按 CSI 默认规则 + 转角 $\beta$），在 USM 中显式落盘三根单位轴向量 `{e1, e2, e3}`，C# 与 Python 使用完全一致的算法并用同一组测试用例交叉校验。
4. **C# `StructAI.Etabs` 与开源 `csi-etabs` MCP 分工协作**：确定性批量建模、推送、求解与结果回收走 `structai-etabs.exe`（高速强类型）；临时交互式查表、查 1,281 个官方 API 文档或调用冷门设计命令走 `csi-etabs` MCP；两者共用同一文件锁串行访问 ETABS 实例。
5. **Abaqus 默认全程 headless**（`run_abaqus_batch`），规避 Abaqus GUI 插件循环阻塞。
6. **求解目录强制 ASCII 暂存**（`C:\Temp\structai_run\...`），算完自动回拷 `.edb` / `.odb` 至中文工程目录。
7. **TargetFramework 策略**：`StructAI.Core` 目标 `net8.0`（可同时被 `.NET 8` 和 `.NET 10` 项目无痛引用）；`StructAI.Etabs` 目标 `net8.0-windows`（与 ETABS 22 运行时完全一致）；`StructAI.Rhino` 与 `StructAI.Grasshopper`（`.gha` 原生电池库）目标 `net10.0-windows`（与 Rhino 9 / GH1 运行时完全一致）。

---

## 四、统一结构模型 USM（v0.1 契约要点）

```text
USM (usm.schema.json)
├─ meta: usm_version, project, units(kN,m,C), created_by, source(rhino/etabs)
├─ materials: id, type(concrete/steel), grade(C30/Q355), E, nu, density, fy/fc
├─ sections: id, shape(rect/I/H/pipe/box/user), dims, material_id
├─ nodes: id, xyz, restraint[6], tags
├─ members: id, i_node, j_node, section_id, role(column/beam/brace/truss),
│           local_axes{e1,e2,e3}, beta, releases_i[6], releases_j[6], group
├─ areas: id, node_ids[], type(slab/wall/membrane), thickness, material_id
├─ load_patterns: id, type(dead/live/wind/seismic), self_weight_factor
├─ loads: point(node), line(member, dist), area(uniform), each -> pattern
├─ combinations: id, factors{pattern: factor}, code(GB50009), envelope flag
└─ results (可选，按工况/组合分组):
   modal(T,f,mass_ratio), reactions, node_disp, member_forces(stations, P,V2,V3,T,M2,M3),
   story_drift, design(DC ratio)
```

**Rhino 属性约定（`UserText` 优先，图层仅作显示分组）**：

| UserText 键 | 示例值 | 说明 |
| :--- | :--- | :--- |
| `str.role` | `column` / `beam` / `brace` / `truss` / `slab` / `wall` / `support` | 构件类型 |
| `str.section` | `COL_500x500` / `H400x200x8x13` / `P108x8` | 截面编号，映射截面库 |
| `str.material` | `C30` / `Q355` | 材料等级 |
| `str.release` | `i:M2M3;j:M2M3` | 端部释放（网架杆件铰接） |
| `str.restraint` | `111111` / `111000` | 支座约束（点对象） |
| `str.load.DEAD` | `1.5` | 面荷载 kN/m² 或线荷载 kN/m |
| `str.beta` | `0` | 截面转角（度） |

---

## 五、工程目录结构（双语言 Monorepo）

```text
D:\AntiGravity项目\StructAI-Hub\
├─ StructAI.sln                            # .NET 解决方案
├─ pyproject.toml / requirements.lock      # Python 3.15 依赖（锁定 mcp<2）
├─ README.md
├─ schemas\
│  └─ usm.schema.json                      # 跨语言 USM JSON Schema 唯一事实源
├─ docs\
│  ├─ PROJECT_PLAN.md / USM_SCHEMA.md / CONVENTIONS.md
│  └─ adr\                                 # 架构决策记录
├─ dotnet\                                 # C# 强类型几何与 CSI 引擎层
│  ├─ StructAI.Core\                       # net8.0: USM C# 模型、单位、局部轴、校验
│  ├─ StructAI.Rhino\                      # net10.0-windows: RhinoCommon 导出/RTree合并/属性读写
│  ├─ StructAI.Grasshopper\                # net10.0-windows: .gha 原生电池库 + rhino-ai g1_* MCP 参数化画布
│  ├─ StructAI.Etabs\                      # net8.0-windows: 引用 ETABSv1.dll，编译 structai-etabs.exe
│  └─ StructAI.Tests\                      # xUnit 单元测试（USM/局部轴/跨语言互读）
├─ python\                                 # Python 科学计算、VTK、Abaqus 与 MCP 层
│  ├─ src\structai\
│  │  ├─ usm\        schema.py units.py axes.py validate.py sections.py materials_gb.py combos_gb.py
│  │  ├─ runners\    etabs_cli.py (调用 structai-etabs.exe) rhino_bridge.py gh_bridge.py
│  │  ├─ abaqus\     node_templates\ script_gen.py odb_export.py vtu.py
│  │  ├─ handoff\    node_extract.py envelope.py transform.py
│  │  ├─ viewer\     app.py scene.py glyphs.py diagrams.py picking.py ipc.py render.py
│  │  ├─ checks\     gb50017.py gb50011_drift.py
│  │  └─ report\     builder.py templates\
│  ├─ mcp\structai_mcp.py                  # 新编排层 MCP（≤ 15 工具）
│  └─ tests\         unit\ golden\ integration\
├─ scripts\
│  └─ install-gh.ps1                       # 一键部署 StructAI.Grasshopper.gha 至 Grasshopper Libraries
├─ examples\
│  ├─ frame_3story.3dm  wall_frame_6story.3dm  grid_10x10.3dm
│  └─ parametric_grid.gh  parametric_frame.gh
└─ agy\              skills\ rules\        # Antigravity 技能与规则（最终打包为插件）
```
现有 `Abaqus-mcp`、`csi-mcp` 在 v1.0 前保持原独立路径（不破坏已生效的 `mcp_config.json`）。

---

## 六、分阶段开发计划与里程碑

> 工作量假设：**1 名结构工程师 + AI 智能体协作，每周约 20 小时**。

| 阶段 | 周次 | 日期 | 里程碑 |
| :--- | :--- | :--- | :--- |
| Phase 0 基础工程 | W1 | 11/25 – 12/01 | **M0** 双语言仓库 + `.NET SDK` + USM 跨语言契约与单测 |
| Phase 1 C# Rhino → ETABS 整体链路 | W2 – W4 | 12/02 – 12/22 | **M1** Rhino 模型经 C# 一键算出 ETABS 结果 |
| Phase 1.5 Grasshopper 1 参数化闭环 | W4.5 | 12/20 – 12/22 | **M1.5** 原生 `.gha` 电池库 + MCP `g1_*` 参数化建构与 USM 导出 |
| Phase 2 Python VTK 查看器 v1 | W5 – W7 | 12/23 – 01/12 | **M2** 统一三维后处理 + 拾取回传 |
| Phase 3 整体 → 局部节点下传 | W8 – W11 | 01/13 – 02/09 | **M3** 点选节点自动出 Abaqus 结果并回显 |
| 缓冲周（春节） | W12 | 02/10 – 02/16 | 修 Bug / 补测试 / 性能调优 |
| Phase 4 规范校核与计算书 | W13 – W15 | 02/17 – 03/09 | **M4** 自动生成 Word/MD 计算书 |
| Phase 5 MCP 编排、技能与发布 | W16 – W17 | 03/10 – 03/23 | **M5 = v1.0** 一句话跑通全流程 |

### Phase 0 基础工程（W1）
- 安装 **Git** 与 **`.NET 10 SDK`**（同时可编译 `net8.0` 与 `net10.0`），验证 `dotnet --info`。
- 创建 `D:\AntiGravity项目\StructAI-Hub` 双语言 monorepo、`StructAI.sln`、`python/.venv`（锁定 `mcp<2`）、`xUnit` + `pytest` + `ruff`。
- 编写 `CONVENTIONS.md` 与 `schemas/usm.schema.json`（单位、局部轴、正负号、坐标转换）。
- 在 **C# (`StructAI.Core`)** 与 **Python (`structai.usm`)** 同步实现 USM v0.1，并用同一套 JSON 夹具跑通 **C# 写 → Python 读 → Python 写 → C# 读** 跨语言无损往返测试。
- **验收**：`dotnet test` 与 `pytest` 各 ≥ 20 例全部通过，跨语言局部轴计算误差 `< 1e-12`。

### Phase 1 C# Rhino → USM → C# ETABS（W2–W4）
- **`StructAI.Rhino`（C# / `RhinoCommon`）**：
  - 提取线（杆件）、Brep/Mesh 面（楼板/剪力墙）、点（支座）及其 `UserText` 属性；
  - 用 `Rhino.Geometry.RTree` 按容差高效合并节点、自动打断交叉梁柱（可选）、检测零长杆/重复杆/悬挂节点；
  - 输出标准 USM JSON（支持在 `rhino-ai` `run_csharp` 中一键调用，也可单独加载 DLL）。
- **`StructAI.Etabs`（C# / `ETABSv1.dll` → `structai-etabs.exe`）**：
  - 强类型封装材料（C20–C60、Q235/Q355/Q420）、截面（矩形、H/I、圆管、箱形）、按 Z 标高自动建楼层、端部释放、支座、荷载、GB 50009 荷载组合；
  - 支持文件锁串行访问 + ASCII 暂存目录（`C:\Temp\structai_run`）求解；
  - 强类型高速回收模态、基底反力、节点位移、杆件分站内力、层间位移角写回 USM JSON，并自动执行 $\sum R$ 与 $\sum F$ 误差 `< 0.1%` 平衡断言。
- **验收用例**：① 3 层框架（完全复现 Demo 结果：`LIVE FZ=864 kN`, `WIND_X FX=-180 kN`, `T1=0.3509 s`）② 6 层带剪力墙框架 ③ 10×10 正放四角锥网架（同步验证风险 R5）。

### Phase 1.5 Grasshopper 1 原生 `.gha` 电池库与 MCP `g1_*` 参数化闭环（W4.5，里程碑 M1.5）
- **`StructAI.Grasshopper`（`net10.0-windows` / `.gha` 原生电池库）**：
  - 基于 `Grasshopper.dll` / `GH_IO.dll` 与 `StructAI.Core` / `StructAI.Rhino`，构建原生 GH1 结构电池（杆件/面单元装配、截面与材料指定、支座与荷载定义、USM 模型组装与 JSON 导出）；
  - 编译自动生成 `StructAI.Grasshopper.gha`，零反射、强类型对接下游 `StructAI.Etabs` 分析链路。
- **`scripts/install-gh.ps1` 部署脚本**：
  - 一键将编译后的 `StructAI.Grasshopper.gha` 及其依赖程序集复制到本机 Grasshopper Libraries 目录并解除区域锁定。
- **Python 桥接与 `rhino-ai` `g1_*` MCP 闭环（`python/src/structai/runners/gh_bridge.py`）**：
  - 与 `rhino-ai` MCP 的 `g1_*` 工具协同，支持 AI 构建/修改参数化 GH1 画布、触发画布求解并读取 USM 导出结果。
- **验收用例**：`examples/parametric_grid.gh`（参数化网架）与 `examples/parametric_frame.gh`（参数化框架）在 GH1 中求解无报错，输出符合 `usm.schema.json` 的有效 USM JSON 并通过一致性校验。

### Phase 2 Python VTK 查看器 v1（W5–W7）
- PySide6 桌面窗口 + 离屏渲染双模式；模型树（楼层/分组/构件类型筛选）。
- 真实截面挤出（按 USM 局部轴定向，涵盖矩形/H型钢/圆管/箱形）、支座/荷载符号、局部轴箭头开关。
- 结果可视化：变形（Hermite 插值）、N/V/M 内力图、模态动画、应力比云图、剖切/按层隔离。
- **拾取回传**：点选构件/节点 → 属性面板 + 通过本地 IPC 回传 ID 给 `structai-mcp`。
- 导出 PNG / MP4（标准多视角一键出图，无中文字体乱码）。
- **验收**：5,000 根构件模型交互流畅；拾取编号与 ETABS 一致；离屏出图稳定。

### Phase 3 整体 → 局部节点下传（W8–W11，核心）
- **节点提取与包络（Python `handoff`）**：按节点 ID 收集相连杆件与控制组合杆端内力，执行 `kN-m → N-mm` 与杆件局部 → 节点局部坐标变换，自动检查并输出节点力平衡残差。
- **Abaqus 节点模板库（Python 3.10 兼容）**：
  1. 焊接空心球（含/不含加劲肋）— 基于已建 `WS600×25` 原型；
  2. 圆管相贯节点（K/KK/X 型）；
  3. H 型钢梁 – 箱形柱刚接节点（带内隔板）；
  4. （后续）螺栓球节点。
- **无头求解与回显**：通过 `abaqus-mcp` `run_abaqus_batch` 求解 → ODB 导出 VTU → 在 VTK 查看器中与整体模型同屏对照展示。
- **验收**：点选网架上弦节点，10 分钟内无人值守完成全流程；焊接球极限/应力结果与 JGJ 7 公式对比并写入报告。

### Phase 4 规范校核与计算书（W13–W15）
- 钢构件：GB 50017 强度、整体稳定（$\varphi$）、长细比（H/圆管/箱形）。
- 混凝土构件：通过 `structai-etabs.exe` / `csi-etabs` 直接读取 ETABS 中国规范设计结果表，不重复造轮子。
- 整体指标：层间位移角（GB 50011 限值）、周期比、位移比。
- 计算书：Word（`python-docx`）+ Markdown 双格式，自动嵌入 VTK 截图、组合表、超限清单。
- **验收**：Demo 工程自动出计算书；抽检 10 根构件与手算一致。

### Phase 5 MCP 编排、技能与发布（W16–W17）
- `structai-mcp` 高层工具（≤ 15 个）：`rhino_export_usm`、`usm_validate`、`etabs_push`、`etabs_run_and_pull`、`viewer_open` / `viewer_render` / `viewer_get_pick`、`node_handoff`、`abaqus_node_run`、`code_check`、`build_report`、`project_status`。
- Antigravity 技能（`SKILL.md`）与规则（单位/局部轴约定、ASCII 暂存、COM 串行锁），打包为 Antigravity 插件。
- **验收**：新开对话一句话——“把 Rhino 当前模型推到 ETABS 计算，挑最不利节点做 Abaqus 校核并出计算书”——端到端自动跑通。

---

## 七、测试与验证策略

| 层级 | 工具 | 内容 | 依赖 | 运行时机 |
| :--- | :--- | :--- | :--- | :--- |
| .NET 单元测试 | `xUnit` (`dotnet test`) | C# USM 读写、局部轴、截面几何、节点容差合并 | 无 | 每次提交 |
| Python 单元测试 | `pytest` | Python USM、单位、组合系数、坐标变换、GB 校核公式 | 无 | 每次提交 |
| 跨语言契约测试 | `xUnit` + `pytest` | C# ↔ Python 共享 Golden USM JSON 往返一致性 | 无 | 每次提交 |
| Golden 渲染/报告测试 | `pytest` | 固定结果快照测试 VTK 离屏出图与计算书生成 | 无 | 每次提交 |
| 真实软件集成测试 | `dotnet test` / `pytest` 标记 | 真实调用 Rhino 9 / ETABS 22 / Abaqus 2025 与基准校核 | 本机授权 | 每个里程碑前 |

---

## 八、风险与对策

| 编号 | 风险 | 影响 | 对策 |
| :--- | :--- | :--- | :--- |
| R1 | C# `structai-etabs.exe` 与 `csi-etabs` MCP 同时操作 ETABS（COM 单线程） | 调用冲突/卡死 | 共享文件锁串行化；统一附着已运行实例 |
| R2 | 中文路径导致求解器失败 | 计算中断 | 强制 `C:\Temp\structai_run` 暂存，算完回拷 |
| R3 | Rhino 9 (`net10.0`) 与 ETABS 22 (`net8.0`) 程序集加载版本差异 | 引用/运行冲突 | `StructAI.Core` 目标 `net8.0`；Rhino 与 ETABS 拆为独立进程/项目，经 JSON 通信 |
| R4 | `mcp 2.x` 破坏性变更 | MCP 无法启动 | 锁定 `mcp<2` |
| R5 | Abaqus GUI 监听阻塞界面 | 交互转圈 | 全流程默认 headless |
| R6 | ETABS 楼层体系不适合大跨网架/网壳 | 建模/结果失真 | Phase 1 W2 做 10×10 网架验证；如不适合则通过 `ICsiAdapter` 接入 SAP2000 |
| R7 | 局部轴/正负号在下传中出错 | 节点结果错误（高危） | C#/Python 交叉单测 + 局部轴可视化 + 节点不平衡残差自检 |
| R8 | 软件授权合规 | 交付/商用风险 | 正式项目与对外交付使用正版授权 |

---

## 九、本周立即行动（Phase 0 / W1）
1. 安装 **Git** 与 **`.NET 10 SDK`**（`winget` 一键安装），验证 `dotnet --info` 与 `git --version`。
2. 创建 `D:\AntiGravity项目\StructAI-Hub` 双语言 monorepo（`StructAI.sln` + `python/.venv`）。
3. 编写 `CONVENTIONS.md` 与 `schemas/usm.schema.json`。
4. 同步实现 C# `StructAI.Core` 与 Python `structai.usm` v0.1，跑通 `xUnit` + `pytest` 跨语言互读测试。
5. 用 C# 复刻并升级 `ETABS-Demo` 为 `StructAI.Etabs` 雏形（直引 `ETABSv1.dll`），验证 3 层框架结果完全吻合。

---

## 十、待您确认项
1. **双语言边界**：Rhino 导出 & ETABS OAPI 用 **C#（.NET 8/10）**，VTK 后处理 & Abaqus 节点 & 规范/计算书 & MCP 编排用 **Python 3.15**，这个分工是否符合您的预期？
2. **安装 `.NET 10 SDK` 与 `Git`**：本机目前仅有 `.NET 8/10 Runtime` 尚无编译 SDK，是否同意 Phase 0 第一步直接通过 `winget` 安装？
3. **其余默认项**（同 v1.0）：框架先行 + Phase 1 验证网架、Word + Markdown 双格式计算书、`Abaqus-mcp` 与 `csi-mcp` 暂保持独立目录。