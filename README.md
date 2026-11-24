# StructAI Hub

以 **Rhino 9 / Grasshopper 1 (C#)** 为唯一建模前端、**ETABS 22 (C# 强类型 OAPI)** 做整体结构分析、**Abaqus 2025 (Python Headless)** 做关键节点精细分析、**VTK / PyVista (Python)** 做统一三维后处理、**Antigravity AI + MCP** 统一调度的跨软件结构工程中台。

## 架构概览

StructAI Hub 采用 **“C# 强类型几何与 CSI 引擎层 + Python 有限元节点 / VTK / 规范 / MCP 编排层”** 的双语言架构，通过统一结构模型契约 **`schemas/usm.schema.json`（USM，单位 `kN-m-°C`）** 解耦：

- **建模前端（`.NET 10`, `net10.0-windows`）**：
  - `StructAI.Rhino`：基于 `RhinoCommon` + `RTree` 提取杆件、面单元、支座及 `UserText` 属性并导出/回写 USM JSON。
  - `StructAI.Grasshopper`：原生 Grasshopper 1 `.gha` 电池库，配合 `rhino-ai` MCP 的 `g1_*` 工具与 `gh_bridge.py` 实现参数化建构与 USM 导出闭环。
- **跨语言核心与整体分析（`.NET 8`, `net8.0` / `net8.0-windows`）**：
  - `StructAI.Core`：USM 模型、单位换算、CSI 局部轴算法、国标材料/截面/组合库及平衡检查。
  - `StructAI.Etabs`：强类型调用 `ETABSv1.dll`（`structai-etabs.exe`），支持 COM 文件锁串行访问与 ASCII 暂存求解。
- **Python 科学计算与编排层（`Python 3.15`）**：
  - `structai.usm`（Pydantic v2 契约模型，与 C# 保持零误差往返一致）与 `structai.runners`（`etabs_cli.py`、`rhino_bridge.py`、`gh_bridge.py`）。
  - `structai.viewer`：基于 **VTK / PyVista + PySide6** 的统一三维后处理桌面查看器与离屏导出管线，支持模型实体拉伸、单线云图、自由明暗背景切换、弯矩/轴力/剪力包络图、模态振型动画（MP4）、近似 D/C 应力比、构件拾取与全局-局部对比（`submodel.py`）。
  - `structai.abaqus`：整体 → 局部节点内力下传与平衡检查（`handoff.py`）、三大节点参数化 **Abaqus 2025 Python 3.10** 无头模板（焊接空心球 / 圆管相贯 / H 梁-箱形柱带内隔板）、`odb_export.py`（ODB → `.vtu`）、`AbaqusJointRunner` 与 **JGJ 7-2010** 解析对比（`jgj7.py`）。
  - `structai.codes` & `structai.report`：**GB 50017-2017**（钢构件强度/整体稳定 $\varphi$/长细比）、**GB 50011**（周期比/层间位移角/扭转位移比）、**GB 50010** 混凝土设计校核（支持 ETABS 中国规范表解析与 USM 解析兜底），以及自动嵌入白底 VTK 插图与 Abaqus 节点对比的 Word (`.docx`) / Markdown 计算书生成器。
  - `structai.mcp_server`（`structai-mcp`）& `plugin/structai-hub`：提供 12 个高层 MCP 编排工具（`project_status`、`rhino_export_usm`、`usm_validate`、`etabs_push`、`etabs_run_and_pull`、`viewer_open`、`viewer_render`、`viewer_get_pick`、`node_handoff`、`abaqus_node_run`、`code_check`、`build_report`），并打包为可直接安装到 Antigravity 的标准插件包（`SKILL.md` + `AGENTS.md` + `mcp_config.json` + SVG 图标）。

## 工程目录

```text
StructAI-Hub/
├─ StructAI.sln                             # .NET 解决方案
├─ README.md
├─ schemas/
│  └─ usm.schema.json                       # 跨语言 USM JSON Schema 唯一事实源
├─ docs/
│  ├─ PROJECT_PLAN.md                       # 分阶段开发计划与里程碑
│  ├─ CONVENTIONS.md                        # 单位、全局/局部轴与求解安全约定
│  └─ adr/                                  # 架构决策记录
├─ dotnet/
│  ├─ StructAI.Core/                        # net8.0: USM 模型、单位、局部轴、国标库、校验
│  ├─ StructAI.Rhino/                       # net10.0-windows: RhinoCommon 导出/导入/RTree 节点合并
│  ├─ StructAI.Grasshopper/                 # net10.0-windows: .gha 原生 GH1 电池库
│  ├─ StructAI.Etabs/                       # net8.0-windows: ETABSv1.dll 强类型适配器与 CLI
│  └─ StructAI.Tests/                       # xUnit 单元测试（USM / 局部轴 / 跨语言互读）
├─ python/
│  ├─ pyproject.toml
│  ├─ src/structai/
│  │  ├─ usm/                               # Pydantic USM、单位、局部轴、国标截面/材料/组合
│  │  ├─ runners/                           # etabs_cli.py / rhino_bridge.py / gh_bridge.py
│  │  ├─ viewer/                            # VTK / PyVista + PySide6 三维后处理查看器、CLI 与 submodel 对比
│  │  ├─ abaqus/                            # 节点下传、Abaqus 2025 无头模板、ODB->VTU、Runner 与 JGJ 7 校核
│  │  ├─ codes/                             # GB 50017 / GB 50011 / GB 50010 规范校核引擎
│  │  ├─ report/                            # Word (.docx) + Markdown 结构计算书自动生成器
│  │  └─ mcp_server/                        # FastMCP stdio 编排服务（structai-mcp, 12 工具）
│  └─ tests/unit/                           # pytest 单元测试与跨语言一致性测试
├─ plugin/structai-hub/                     # Antigravity 标准化插件包（MCP / Skill / Rules / SVG）
├─ scripts/
│  ├─ install-gh.ps1                        # 一键安装 StructAI.Grasshopper.gha 至 GH Libraries
│  └─ install-plugin.ps1                    # 一键部署 structai-hub 插件至 ~/.gemini/config/plugins/
└─ examples/
   ├─ frame_3story.3dm                      # 3 层框架样例
   ├─ wall_frame_6story.3dm                 # 6 层框剪样例
   ├─ grid_10x10.3dm                        # 10x10 网架样例
   ├─ parametric_grid.gh                    # GH1 参数化网架样例
   └─ parametric_frame.gh                   # GH1 参数化框架样例
```

## 快速构建、测试与安装

```powershell
# 1. Release 构建整个 .NET 解决方案（含 StructAI.Grasshopper.gha）
dotnet build StructAI.sln --configuration Release

# 2. 运行 C# 单元测试
dotnet test StructAI.sln --configuration Release

# 3. 安装 Grasshopper 1 原生电池库（.gha）到本机 GH Libraries 目录
.\scripts\install-gh.ps1

# 4. 安装 Viewer & Report 全部可选依赖并运行 Python 单元测试与代码检查
cd python
.\.venv\Scripts\pip.exe install -e ".[all]"
.\.venv\Scripts\pytest.exe -v
.\.venv\Scripts\ruff.exe check src tests

# 5. 启动三维交互式 VTK 工作台 GUI（支持孤立/隐藏/剖切、截面/支座/释放/荷载手动编辑与 Undo/Redo、VTU 云图、后台求解与规范校核）或离屏导出 PNG / MP4
.\.venv\Scripts\structai-gui.exe ..\output\rhino_frame_3story_results.json
.\.venv\Scripts\python.exe -m structai.viewer ..\output\rhino_frame_3story_results.json --mode force_diagram --component m3 --offscreen --screenshot ..\output\viewer\m3.png

# 6. 一键安装 Antigravity StructAI Hub 插件并验证 structai-mcp 工具列表（桌面 GUI 也可在仓库根目录运行 .\scripts\launch-gui.ps1）
cd ..
.\scripts\launch-gui.ps1 output\rhino_frame_3story_results.json
.\scripts\install-plugin.ps1
.\python\.venv\Scripts\structai-mcp.exe --list-tools
```

## 里程碑进度

| 里程碑 | 阶段 | 核心交付 | 状态 |
| :--- | :--- | :--- | :--- |
| **M0** | **Phase 0** | 双语言 Monorepo、`StructAI.sln`、`usm.schema.json`、C#/Python USM v0.1 跨语言互读与局部轴单测 | 已完成 |
| **M1** | **Phase 1** | `StructAI.Rhino` + `StructAI.Etabs`（`structai-etabs.exe`）整体链路、3 层框架 / 6 层框剪 / 10×10 网架验证 | 已完成 |
| **M1.5** | **Phase 1.5 (Grasshopper 1)** | `StructAI.Grasshopper`（`.gha` 原生电池库）、`gh_bridge.py`、`scripts/install-gh.ps1`、`examples/parametric_*.gh` 与 MCP `g1_*` 参数化闭环 | 已完成 |
| **M2** | **Phase 2** | `structai.viewer` 统一 VTK / PyVista + PySide6 三维后处理查看器（五模式、四视图、MP4 动画、拾取与 IPC） | 已完成 |
| **M3** | **Phase 3** | `structai.abaqus` 整体 → 局部节点下传、三大 Abaqus 2025 无头模板、ODB→VTU、JGJ 7 对比与同屏回显 | 已完成 |
| **M4** | **Phase 4** | `structai.codes` & `structai.report`（GB 50017 / GB 50011 / GB 50010 校核与 Word / Markdown 计算书） | 已完成 |
| **M5** | **Phase 5 (v1.0)** | `structai-mcp` 12 工具统一编排、`plugin/structai-hub` 插件打包与全链路端到端验证 | 已完成 |
