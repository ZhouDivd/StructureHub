# StructAI Hub

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![.NET](https://img.shields.io/badge/.NET-8.0%20%2F%2010.0-512BD4.svg)](StructAI.sln)
[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB.svg)](python/pyproject.toml)

以 **Rhino 9 / Grasshopper 1 (C#)** 为建模前端、**ETABS 22 (C# 强类型 OAPI)** 做整体结构分析与规范设计、**Abaqus 2025 (Python Headless)** 做关键节点壳/实体有限元细部分析、**PySide6 + VTK / PyVista** 做统一三维桌面后处理工作台、**Antigravity AI + MCP** 统一调度的跨软件结构工程中台。

> **English Summary**: *StructAI Hub* is an open-source, cross-software structural engineering hub bridging **Rhino 9 / Grasshopper 1 (C#)**, **CSI ETABS 22 (OAPI)**, **Abaqus 2025 (Headless Shell/Solid `C3D8R` FEA)**, **GB Code Checking & Word/Markdown Reports**, and a **PySide6 + VTK/PyVista** desktop workbench via a single **Unified Structural Model (`schemas/usm.schema.json`, `kN-m-°C`)** and **MCP** orchestration.

---

## 效果展示 / Visual Showcase

| 6 层框架-剪力墙结构变形云图（`WIND_X`） | 30m K6 单层球面网壳变形云图（单线云图叠加未变形线框） |
| :---: | :---: |
| ![6 层框剪变形云图](docs/images/wall_frame_6story_deformed.png) | ![30m K6 网壳变形云图](docs/images/dome_30m_deformed.png) |

<p align="center">
  <img src="docs/images/abaqus_solid_joint_view_cuts.png" alt="Abaqus 2025 C3D8R 实体节点与四向 View Cut 剖切云图" width="92%" />
  <br />
  <em>Abaqus 2025 全六面体实体单元（C3D8R）箱形柱-钢梁放坡加腋节点与 VTK 四向 View Cut 剖切云图（12 阶 Abaqus Rainbow）</em>
</p>

---

## 架构概览

StructAI Hub 采用 **“C# 强类型几何与 CSI 引擎层 + Python 有限元节点 / VTK / 规范 / MCP 编排层”** 的双语言架构，通过统一结构模型契约 **`schemas/usm.schema.json`（USM，单位 `kN-m-°C`）** 严格解耦：

- **建模前端（`.NET 10`, `net10.0-windows`）**
  - `StructAI.Rhino`：基于 `RhinoCommon` + `RTree` 提取杆件、面单元、支座及 `UserText` 属性并导出/回写 USM JSON。
  - `StructAI.Grasshopper`：原生 Grasshopper 1 `.gha` 电池库，配合 `rhino-ai` MCP 的 `g1_*` 工具与 `gh_bridge.py` 实现参数化建模与 USM 导出闭环。
- **跨语言核心与 ETABS 22 引擎（`.NET 8`, `net8.0` / `net8.0-windows`）**
  - `StructAI.Core`：USM 模型、单位换算、CSI 右手局部轴、国标材料/截面（含门刚变截面 `TH*/TB*`）/荷载组合（恒/活/风/地震/温度）、全局静力平衡校验。
  - `StructAI.Etabs`：通过文件锁与纯 ASCII 暂存目录（`C:\Temp\structai_run`）安全调度 `ETABSv1.dll`，支持静力、模态、**变截面梁（`SetNonPrismatic`）**、**P-Δ 二阶效应**、**特征值屈曲分析**、**温度荷载（`SetLoadTemperature`）**、**地震等效侧力（`Quake`）** 以及 **ETABS 原生钢结构/混凝土设计结果回读**。
- **Python 科学计算与后处理层（`Python 3.15`）**
  - `structai.usm` & `structai.runners`：Pydantic v2 严密契约模型、GB 50009 / GB 50011 组合生成器（恒/活/风/地震/温度），以及 ETABS / Rhino / GH 桥接器。
  - `structai.viewer`：基于 **PySide6 + VTK / PyVista** 的桌面级三维工作台与离屏渲染管线。
  - `structai.abaqus`：整体 → 局部 6 分量内力转换与平衡门禁（自由节点残差 `< 0.5%`）、三大节点 **Abaqus 2025 Python 3.10** 无头模板（支持 **壳单元 `S4R` 与六面体实体单元 `C3D8R`**）、`.cae` / `.inp` / `.odb` → `.vtu` 自动导出、JGJ 7 解析对比与 12 阶 Abaqus Rainbow 四向剖切云图。
  - `structai.codes` & `structai.report`：GB 50017 / GB 50011 / GB 50010 规范校核及白底高清 Word (`.docx`) / Markdown 计算书自动生成。
  - `structai.mcp_server` & `plugin/structai-hub`：暴露 12 个高层 MCP 工具，打包为 Antigravity 标准插件。

---

## 工程目录

```text
StructAI-Hub/
├─ StructAI.sln                             # .NET 解决方案
├─ LICENSE                                  # MIT 开源协议
├─ CONTRIBUTING.md                          # 贡献指南与离线测试说明
├─ README.md
├─ schemas/
│  └─ usm.schema.json                       # 跨语言 USM JSON Schema 唯一事实源
├─ docs/
│  ├─ PROJECT_PLAN.md                       # 分阶段开发计划与里程碑
│  ├─ CONVENTIONS.md                        # 单位、全局/局部轴与求解安全约定
│  ├─ images/                               # README 展示截图
│  └─ adr/                                  # 架构决策记录
├─ dotnet/
│  ├─ StructAI.Core/                        # net8.0: USM、单位、局部轴、国标库、平衡校验
│  ├─ StructAI.Cad/                         # net8.0-windows: ACadSharp + Rhino3dm 无头 DWG/DXF -> .3dm / USM CLI
│  ├─ StructAI.Rhino/                       # net10.0-windows: RhinoCommon 导出/导入/RTree
│  ├─ StructAI.Grasshopper/                 # net10.0-windows: .gha 原生 GH1 电池库
│  ├─ StructAI.Etabs/                       # net8.0-windows: ETABS 22 OAPI 强类型适配器 CLI
│  └─ StructAI.Tests/                       # xUnit 单元测试
├─ python/
│  ├─ pyproject.toml
│  ├─ src/structai/
│  │  ├─ usm/                               # Pydantic USM、单位、局部轴、截面与组合库
│  │  ├─ runners/                           # etabs_cli.py / rhino_bridge.py / gh_bridge.py / cad_bridge.py
│  │  ├─ viewer/                            # PySide6 + VTK 桌面工作台、View Cut、PMM 曲线与离屏渲染
│  │  ├─ abaqus/                            # 节点下传、壳/实体 Abaqus 2025 模板、ODB->VTU 与 JGJ 7 校核
│  │  ├─ codes/                             # GB 50017 / GB 50011 / GB 50010 规范校核引擎
│  │  ├─ report/                            # Word (.docx) + Markdown 计算书自动生成器
│  │  └─ mcp_server/                        # FastMCP stdio 编排服务（structai-mcp, 12 工具）
│  └─ tests/                                # pytest 全量单元测试（251 项）
├─ plugin/structai-hub/                     # Antigravity 插件包（MCP / Skill / Rules / SVG）
├─ scripts/
│  ├─ launch-gui.ps1                        # 一键启动 VTK 桌面工作台
│  ├─ install-gh.ps1                        # 安装 StructAI.Grasshopper.gha 至 GH Libraries
│  ├─ install-plugin.ps1                    # 部署 structai-hub 插件至 ~/.gemini/config/plugins/
│  └─ run-acceptance.ps1                    # 端到端验收脚本
└─ examples/                                # .3dm / .gh 示例模型
```

---

## 环境安装与构建

```powershell
# 1. Release 构建整个 .NET 解决方案并运行 C# 单元测试
dotnet build StructAI.sln --configuration Release
dotnet test StructAI.sln --configuration Release

# 2. 创建/激活 Python 环境并安装全部依赖与单元测试
cd python
.\.venv\Scripts\pip.exe install -e ".[all]"
.\.venv\Scripts\pytest.exe tests -m "not live and not integration" -q

# 3. （可选）部署 Grasshopper 电池与 Antigravity MCP 插件
cd ..
.\scripts\install-gh.ps1
.\scripts\install-plugin.ps1
.\python\.venv\Scripts\structai-mcp.exe --list-tools
```

---

## 使用说明

### 一、VTK 桌面三维工作台（`structai-gui`）

启动方式（可带 USM JSON、带结果 JSON 或直接双击桌面的 `StructAI-GUI` 快捷方式）：

```powershell
# 方式 1：根目录启动脚本
.\scripts\launch-gui.ps1 output\final_results.json

# 方式 2：直接运行 GUI 入口
.\python\.venv\Scripts\structai-gui.exe output\final_results.json
```

#### 核心操作与功能说明
1. **CAD / ETABS 鼠标交互逻辑**
   - **左键单击**：点选单根杆件、节点或面单元（右下实时显示截面、内力与状态）。
   - **左键框选**：从左向右拖框为 **Window 框选**（全包含选中），从右向左拖框为 **Crossing 框选**（碰线即选中）；配合 `Ctrl` 可多选批量改截面/约束/释放。
   - **右键拖动**：旋转三维视图；**中键拖动**平移；**滚轮**缩放。
   - **防误改保护**：右侧属性与荷载面板的所有数字框、下拉框与滑块已屏蔽鼠标滚轮误触，滚动面板时不会意外改动参数。
2. **显示模式与自动结果联动**
   - 支持 **建筑/结构模型、变形云图、内力图（受拉侧绘弯矩图，`P/V2/V3/T/M2/M3`）、模态振型动画、应力比 / 配筋（RC 自动切换 B/H 边与上下部配筋表达）** 5 大模式。
   - 若打开的是纯几何 USM 文件（如 `model.json`），切换到结果模式或按应力比着色时会自动查找并加载同目录下的 **`*_results.json`**。
   - **默认最不利包络**：切换到“应力比 / 配筋”模式或“按应力比着色”时，默认进入 **`最不利组合包络 / Governing`**（自动取全部荷载组合中的最不利值；有 ETABS 原生设计结果时优先采用 ETABS 校核值），亦可在顶部下拉框手动切换任意单个荷载工况/组合。
3. **悬浮卡片、标注与 ETABS 风格图形首选项**
   - **自由拖动卡片**：右上角英文工程图例卡片与模态振型模式下的**周期+平动/扭转系数卡片**均可鼠标左键自由拖动，双击复位。
   - **缩放不消失标注**：构件中点应力比/配筋/内力标注采用屏幕投影，无论放大多少倍均清晰居中显示。
   - **ETABS 风格图形首选项**：顶部菜单 **`选项 / Options → 图形首选项(P)...`**（快捷键 `Ctrl+,`）可集中调节全部构件标注开关、字号（`6~32 pt`）、字体（`Arial / Courier / Times`）、线宽、透明度、抗锯齿以及 **1x / 2x / 3x / 4x 超采样高清截图倍率**。
   - **工作台会话持久化**：`文件 → 保存/加载工作台会话`（`Ctrl+Shift+S / O`）一键保存和恢复相机视角、过滤器、色阶范围、剖切及选区状态。
4. **单构件内力图 & 柱 PMM 相关曲线**
   - 选中杆件后点击右侧 **`查看选中杆件内力图`**，或在视口中 **`Ctrl + 左键`** 点击杆件，直接弹窗查看沿杆长剪力/弯矩/轴力/扭矩图与控制截面数值。
   - 选中框架柱后点击 **`绘制柱 PMM 曲线`**，基于纤维截面（GB/ACI 参数可调）绘制 `P-M3 / P-M2 / M2-M3 / 3D 屈服面` 并叠加外荷载作用点校核。
5. **Abaqus `.vtu` 云图查看与实时 View Cut 剖切**
   - `文件 → 打开 Abaqus VTU...`（或右侧 **`剖切与 VTU`** 页签）加载节点 `.vtu` 结果后，自动以 **Abaqus 原生 12 阶离散 Rainbow 色带** 渲染。
   - 支持 **`X / Y / Z` 单平面实时拖动剖切**、**反转（Flip）**、**三维盒体剖切** 与 **图例色阶随剖切区域动态更新**，以及一键 **`离线导出四向剖切图 (Full + X/Y/Z)`**。

---

### 二、ETABS 22 高级分析与设计（USM 驱动）

在 USM JSON 的 `analysis_options`、`sections` 与 `loads` 中可按需开启以下高阶能力：

- **变截面梁（Non-Prismatic）**：截面支持 `shape: "tapered"` 或简写解析 `parse_section("TH500-900x250x10x16", "Q355")` / `"TB300x500-800"`，ETABS 端自动调用 `SetNonPrismatic`，VTK 端按真实起止截面高度放样拉伸。
- **P-Δ 二阶效应**：设置 `analysis_options.p_delta = True`（默认重力荷载系数 `1.2 DEAD + 0.5 LIVE`），自动建立非线性静力刚度工况 `PDELTA_GRAV` 并串联线性静力与模态工况。
- **特征值屈曲分析**：设置 `analysis_options.buckling = True` 与 `buckling_modes`，求解后自动回读临界屈曲因子至 `results.buckling`。
- **温度与地震荷载 + 规范组合**：`loads.temperature` 支持杆件/面单元均匀温差与梯度温差；`generate_gb50009_combos(wind_id=..., seismic_x_id=..., seismic_y_id=..., temp_id=...)` 自动生成 GB 50009 / GB 50011 全部承载力与正常使用组合。
- **ETABS 原生钢/混设计结果回读**：设置 `run_steel_design = True` / `run_concrete_design = True`（可指定 `"Chinese 2018"` / `"AISC 360-16"` 等规范），直接将 ETABS 设计控制比与配筋面积回写至 `results.steel_design` 与 `results.concrete_design`。

---

### 三、Abaqus 2025 无头节点有限元（壳单元 / 全实体 `C3D8R`）

```python
from structai.abaqus import AbaqusJointRunner, extract_joint_handoff
from structai.usm import load_usm
from structai.viewer.submodel import render_abaqus_section_cuts

model = load_usm("output/single_bay_solid_test/single_bay_frame_results.json")
spec = extract_joint_handoff(model, node_id="N00_1", case_name="ULS_D_L_WX", stub_length_mm=750.0)

# 可选：切换为全六面体实体单元 C3D8R（默认 0 为壳单元 S4R）
spec.geometry_params_mm["use_solid_elements"] = 1.0

res = AbaqusJointRunner(num_cpus=4).run(spec, output_dir="output/abaqus_N00_1")
# 自动导出 N00_1.cae / N00_1.inp / N00_1.odb / N00_1.vtu（便于发给他人直接用 Abaqus CAE 复核）
render_abaqus_section_cuts(res.vtu_path, "output/abaqus_N00_1/view_cuts", background_color="white")
```

- **箱形柱-钢梁节点细部构造规则（内置于 `beam_column_box.py`）**：
  - 所有汇交梁默认 **梁顶齐平**；带屋面坡度斜梁按柱面角度自动 **竖向斜切贴合**；
  - 梁底高差 **$\Delta h \le 100\text{ mm}$**：矮梁端部 `500 mm` 范围内下翼缘自动线性放坡过渡至共用下隔板；
  - 梁底高差 **$\Delta h > 100\text{ mm}$**：柱内对应矮梁下翼缘标高自动增设独立水平加劲隔板。

---

### 四、离屏渲染 CLI 快捷命令

```powershell
# 导出单张高清白底图（支持 model / deformed / modal / force_diagram / utilization）
.\python\.venv\Scripts\python.exe -m structai.viewer output\final_results.json `
  --mode utilization --single-line --bg white --screenshot output\dc_governing.png

# 导出 2×2 四视图汇总或模态/变形动画
.\python\.venv\Scripts\python.exe -m structai.viewer output\final_results.json `
  --mode modal --modal-index 1 --animate output\mode1.mp4
```

---

### 五、CAD (DWG / DXF) 轻量化无头翻模（`StructAI.Cad`）

基于纯开源 **`ACadSharp` + `Rhino3dm`**，无需启动 AutoCAD 或 Rhino 即可从二进制 `.dwg` / `.dxf` 直接提取图层、中心线、块引用（`Insert`）、闭合柱轮廓与标注文字，输出带 `str.*` 属性的 **`.3dm`** 与通过校验的 **USM JSON**：

```powershell
# 1. 先检查 DWG/DXF 图层、线条、闭合柱多边形与标注文本（供人工/AI 制定映射）
.\python\.venv\Scripts\python.exe -m structai.runners.cad_bridge inspect plan.dwg --out output\cad_summary.json

# 2. 直接翻模输出 Rhino .3dm（单位米、带 str.* UserText）与 USM JSON
.\python\.venv\Scripts\python.exe -m structai.runners.cad_bridge convert plan.dwg `
  --out-3dm output\plan.3dm --out-usm output\plan.usm.json --elevation 4.0 --story-height 4.0 --split-intersections
```

---

## 里程碑进度

| 里程碑 | 阶段 | 核心交付 | 状态 |
| :--- | :--- | :--- | :--- |
| **M0** | **Phase 0** | 双语言 Monorepo、`StructAI.sln`、`usm.schema.json`、C#/Python USM v0.1 跨语言互读与局部轴单测 | 已完成 |
| **M1** | **Phase 1** | `StructAI.Rhino` + `StructAI.Etabs` 整体链路、3 层框架 / 6 层框剪 / 10×10 网架验证 | 已完成 |
| **M1.5** | **Phase 1.5 (Grasshopper 1)** | `StructAI.Grasshopper`（`.gha` 原生电池库）、`gh_bridge.py` 与 `g1_*` 参数化闭环 | 已完成 |
| **M2** | **Phase 2** | `structai.viewer` PySide6 + VTK 专业三维工作台（P1/P2 模块化、会话持久化、PMM 曲线、View Cut、ETABS 风格首选项） | 已完成 |
| **M3** | **Phase 3** | `structai.abaqus` 节点下传、壳/实体 `C3D8R` 无头模板、`.cae/.inp/.odb/.vtu` 导出与四向剖切云图 | 已完成 |
| **M4** | **Phase 4** | `structai.codes` & `structai.report`（GB 50017 / GB 50011 / GB 50010 校核与 Word / Markdown 计算书） | 已完成 |
| **M5** | **Phase 5 (v1.0+)** | `structai-mcp` 12 工具统一编排、ETABS 高级分析与设计回读（变截面/P-Δ/屈曲/温震/原生设计） | 已完成 |

---

## 参与贡献 & 开源协议

- 欢迎提交 Issue 与 Pull Request，贡献流程与离线测试方式请见 [CONTRIBUTING.md](CONTRIBUTING.md)。
- 本项目基于 [MIT License](LICENSE) 开源。
