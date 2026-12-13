# StructAI Hub

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![.NET](https://img.shields.io/badge/.NET-8.0%20%2F%2010.0-512BD4.svg)](StructAI.sln)
[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB.svg)](python/pyproject.toml)

以 **Rhino 9 / Grasshopper 1 (C#)** 为建模前端、**内置二维语义布置工作台（DXF/PDF 底图 + 2D/3D 分屏直绘）** 与 **ETABS 22 (C# 强类型 OAPI)** / **YJK 8.1 盈建科 (`.ydb` + 无头文本计算书闭环)** 做整体结构分析与规范配筋、**Abaqus 2025 (Python Headless)** 做关键节点壳/实体有限元细部分析、**PySide6 + VTK / PyVista** 做统一三维桌面后处理与 **内置 AI Copilot** 工作台、**Antigravity AI + MCP** 统一调度的跨软件结构工程中台。

> **English Summary**: *StructAI Hub* is an open-source, cross-software structural engineering hub bridging **Rhino 9 / Grasshopper 1 (C#)**, a **2D Semantic Layout & DXF/PDF Underlay Workbench (`layout2d` + DXF export + resizable 2D/3D split)**, **CSI ETABS 22 (OAPI)**, **YJK 8.1 (`.ydb` export, deep `.ydb`/`dtlCalc.ydb` reverse import, headless solve, `.out` calculation parsing & searchable 8-category pre-processing UI)**, **Abaqus 2025 (Headless Shell/Solid `C3D8R` FEA)**, **GB Code Checking & Word/Markdown Reports**, and a **PySide6 + VTK/PyVista (Revit-style Wireframe/Hidden-Line/Shaded/PBR+SSAO visual styles, true I-sections & thick slabs, geometry caching) + Embedded AI Copilot (38 tools with context-aware dynamic routing, 5 skills, full transcript logging)** desktop workbench via a single **Unified Structural Model (`schemas/usm.schema.json`, `.usm`/`.json`, `kN-m-°C`)** and **MCP** orchestration (`structai-mcp` + `yjk-mcp`).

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

StructAI Hub 采用 **“C# 强类型几何与 CSI/YJK 引擎层 + Python 有限元节点 / VTK / Copilot / 规范 / MCP 编排层”** 的双语言架构，通过统一结构模型契约 **`schemas/usm.schema.json`（USM，默认 `.usm` 扩展名并完全兼容 `.json`，单位 `kN-m-°C`）** 严格解耦：

- **建模与翻模前端（`.NET 10` / `.NET 8`）**
  - `StructAI.Rhino`：基于 `RhinoCommon` + `RTree` 提取杆件、面单元、支座及 `UserText` 属性并导出/回写 USM。
  - `StructAI.Grasshopper`：原生 Grasshopper 1 `.gha` 电池库，配合 `rhino-ai` MCP 的 `g1_*` 工具与 `gh_bridge.py` 实现参数化建模与 USM 导出闭环。
  - `StructAI.Cad`：基于 `ACadSharp` + `Rhino3dm` 无头解析 `.dwg` / `.dxf`，直接翻模输出 `.3dm` 与 USM。
- **跨语言核心、ETABS 22 与 YJK 8.1 引擎（`.NET 8`, `net8.0` / `net8.0-windows`）**
  - `StructAI.Core`：USM 模型、单位换算、CSI 右手局部轴、国标材料/截面（含门刚变截面 `TH*/TB*`）/荷载组合（恒/活/风/地震/温度）、全局静力平衡校验，以及 **`UsmStructureClassifier` 空间自由曲面与多层建筑自动识别**。
  - `StructAI.Etabs`：通过文件锁与纯 ASCII 暂存目录（`C:\Temp\structai_run`）安全调度 `ETABSv1.dll`，支持静力、模态、**变截面梁（`SetNonPrismatic`）**、**P-Δ 二阶效应**、**特征值屈曲分析**、**温度荷载（`SetLoadTemperature`）**、**地震等效侧力（`Quake`）** 以及 **ETABS 原生钢/混设计结果回读**。
  - `StructAI.Yjk`（`structai-yjk.exe`）：原生生成 YJK 8.1 SQLite **`.ydb`** 数据库（楼层/节点/网格/梁柱墙板/恒活荷载/钢筋与砼材料标签），支持 **`--params <json>` 完整前处理计算参数覆盖**（`tblProjectPara` + `tblStdFlrPara`）。
- **Python 科学计算、三维工作台与 AI 编排层（`Python 3.11+`）**
  - `structai.usm` & `structai.runners`：Pydantic v2 严密契约模型、GB 50009 / GB 50011 组合生成器，以及 ETABS / YJK / Rhino / GH / CAD 桥接器。
  - `structai.yjk`：YJK 8.1 无头调度（默认跟随项目目录，无需手动搬运 Temp）、**完整 `.ydb` 与 `dtlCalc.ydb` 工程逆向导入（网格/次梁/偏心/材料标号/工况组合/配筋设计指标）**、**8 大类完整前处理参数模型（`YjkPreprocessParams`）与 GB 50011 特征周期/α_max 自动推算**、`.out` 文本计算书全量解析（`wmass.out / wdisp.out / wzq.out / wwnl.out / wpj.out`）并回写 USM。
  - `structai.viewer`：基于 **PySide6 + VTK / PyVista** 的 **B+C 融合布局** 桌面工作台（Activity Rail + 多文档视口标签 + **Revit 风格四套视觉样式（线框 / 白模隐藏线 / 着色+轮廓 / PBR+SSAO 真实感）与真实工字钢/厚板实体** + **`SceneGeometryCache` 几何缓存 / `StaticOn()` 批处理 / 150ms 交互期降级** + **2D 语义布置工作台与可拖拽 2D-3D 分屏对照** + **精简悬浮 HUD 与楼层/立面快速切换** + **选区角色色点过滤条 (`SelectionFilterBar`) 与右键交互菜单** + **3D 点/线/面荷载矢量箭头与数值标注** + **内置 AI Copilot 38 工具（含原生 Abaqus 节点下传与求解）与上下文动态路由侧栏**）；`viewer/layout2d` 基于 `ezdxf` + `PyMuPDF` 提供 DXF/矢量 PDF 底图校准与捕捉、拓扑自动打断语义绘模、底图柱墙识别及标准分层 DXF 提资导出。
  - `structai.abaqus`：整体 → 局部 6 分量内力转换与平衡门禁（自由节点残差 `< 0.5%`）、**Abaqus 2025 Python 3.10** 无头模板（支持 **壳单元 `S4R` 与六面体实体单元 `C3D8R`**）、`.cae` / `.inp` / `.odb` → `.vtu` 自动导出、JGJ 7 解析对比与 12 阶 Abaqus Rainbow 四向剖切云图。
  - `structai.codes` & `structai.report`：GB 50017 / GB 50011 / GB 50010 规范校核（含 YJK/ETABS 原生混凝土配筋整合）及白底高清 Word (`.docx`) / Markdown 计算书自动生成（含 **`2.6 YJK 文本计算书专项指标汇总`**）。
  - `structai.mcp_server`、`structai.yjk_mcp` & `plugin/structai-hub`：`structai-mcp`（12 工具）与独立 `yjk-mcp`（5 工具）统一编排，打包为 Antigravity 标准插件。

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
│  ├─ PLAN_2D_SEMANTIC_LAYOUT_EDITOR.md     # 二维语义布置编辑器设计规划
│  ├─ CONVENTIONS.md                        # 单位、全局/局部轴与求解安全约定
│  ├─ images/                               # README 展示截图
│  └─ adr/                                  # 架构决策记录
├─ dotnet/
│  ├─ StructAI.Core/                        # net8.0: USM、单位、局部轴、空间结构分类、平衡校验
│  ├─ StructAI.Cad/                         # net8.0-windows: ACadSharp + Rhino3dm 无头 DWG/DXF -> .3dm / USM CLI
│  ├─ StructAI.Rhino/                       # net10.0-windows: RhinoCommon 导出/导入/RTree
│  ├─ StructAI.Grasshopper/                 # net10.0-windows: .gha 原生 GH1 电池库
│  ├─ StructAI.Etabs/                       # net8.0-windows: ETABS 22 OAPI 强类型适配器 CLI
│  ├─ StructAI.Yjk/                         # net8.0-windows: YJK 8.1 .ydb 导出与前处理参数 CLI
│  └─ StructAI.Tests/                       # xUnit 单元测试（119 项）
├─ python/
│  ├─ pyproject.toml
│  ├─ src/structai/
│  │  ├─ usm/                               # Pydantic USM、单位、局部轴、截面与组合库
│  │  ├─ runners/                           # etabs_cli / yjk_bridge / rhino_bridge / gh_bridge / cad_bridge
│  │  ├─ yjk/                               # YJK 8.1 无头求解器、8 类前处理参数、.out 计算书解析器
│  │  ├─ viewer/                            # PySide6 + VTK B+C 工作台、2D 布置工作台、YJK 参数面板与 Copilot
│  │  │  ├─ layout2d/                       # DXF/PDF 底图、RTree 捕捉、2D->3D 拓扑编辑、识图与 DXF 导出
│  │  │  └─ copilot/                        # OpenAI/DeepSeek/Kimi/GLM/Ollama、32 工具、5 技能与完整对话日志
│  │  ├─ abaqus/                            # 节点下传、壳/实体 Abaqus 2025 模板、ODB->VTU 与 JGJ 7 校核
│  │  ├─ codes/                             # GB 50017 / GB 50011 / GB 50010 规范校核引擎
│  │  ├─ report/                            # Word (.docx) + Markdown 计算书自动生成器（含 YJK 专项汇总）
│  │  ├─ mcp_server/                        # FastMCP stdio 主编排服务（structai-mcp, 12 工具）
│  │  └─ yjk_mcp/                           # FastMCP stdio 盈建科专项服务（yjk-mcp, 5 工具）
│  └─ tests/                                # pytest 全量单元测试（397 项）
├─ plugin/structai-hub/                     # Antigravity 插件包（MCP / Skill / Rules / SVG）
├─ scripts/
│  ├─ launch-gui.ps1                        # 一键启动 VTK 桌面工作台
│  ├─ install-gh.ps1                        # 安装 StructAI.Grasshopper.gha 至 GH Libraries
│  ├─ install-plugin.ps1                    # 部署 structai-hub 插件至 ~/.gemini/config/plugins/
│  └─ run-acceptance.ps1                    # 端到端验收脚本
└─ examples/                                # .3dm / .gh / .usm 示例模型
```

---

## 环境安装与构建

```powershell
# 1. Release 构建整个 .NET 解决方案并运行 C# 单元测试（119 项）
dotnet build StructAI.sln --configuration Release
dotnet test StructAI.sln --configuration Release

# 2. 创建/激活 Python 环境并安装全部依赖与单元测试（397 项）
cd python
.\.venv\Scripts\pip.exe install -e ".[all]"
.\.venv\Scripts\pytest.exe tests -q

# 3. （可选）部署 Grasshopper 电池与 Antigravity MCP 插件
cd ..
.\scripts\install-gh.ps1
.\scripts\install-plugin.ps1
.\python\.venv\Scripts\structai-mcp.exe --list-tools
.\python\.venv\Scripts\yjk-mcp.exe --list-tools
```

---

## 使用说明

### 一、VTK 桌面三维工作台（`structai-gui`）与内置 AI Copilot

启动方式（支持 `.usm` / `.json` 模型与结果文件，或直接双击桌面快捷方式）：

```powershell
# 方式 1：根目录启动脚本
.\scripts\launch-gui.ps1 output\final_results.usm

# 方式 2：直接运行 GUI 入口
.\python\.venv\Scripts\structai-gui.exe output\final_results.usm
```

#### 核心操作与功能说明
1. **B+C 融合布局、悬浮 HUD 与多文档视口**：
   - 左侧 **Activity Rail** 一键切换「模型与选区（统一构件树+多维过滤）/ 求解与规范 / 剖切与 VTU / AI Copilot」；顶部支持 **多文档标签页（Multi-Document Tabs）** 与紧凑折叠菜单，视口内配备 **精简单行 HUD（含楼层/立面快速切换与收敛在「显示 ▾」的画布背景设定）、选区角色色点过滤条 (`SelectionFilterBar`) 与悬浮属性卡片**。
   - **大模型性能自适应与 Revit 风格视觉样式**：底部与顶部 HUD 支持 **「线框 / 白模 (隐藏线) / 着色 (Revit) / 真实 (PBR + SSAO)」** 一键切换，常规尺度自动放样 **真实 12 顶点工字钢截面与实体厚板/厚墙**，配合 **`SceneGeometryCache` 几何缓存、`mapper.StaticOn()` 静态批处理与交互拖动 150ms 动态 LOD**；当导入模型杆件数 **`>= 2000`** 时自动启用轻量优先模式，并在加载阶段渲染 **3D 点/线/面荷载矢量箭头与数值标注**。
2. **CAD / ETABS 鼠标交互逻辑、右键菜单与 `.ydb` 拖拽直达**：
   - **左键单击 / Window & Crossing 框选**（支持点/梁柱/楼板剪力墙面单元混合框选）+ **3D 视口右键上下文菜单**（选中同截面、隔离选中、查内力/PMM、节点下传 Abaqus 等）；支持直接将 **`.usm` / `.json` / `.ydb`**（含 `dtlCalc.ydb`）拖入窗口或从近期文件快速打开。
   - 右侧属性与荷载面板数字框/下拉框已屏蔽滚轮误触。
3. **显示模式与自动结果联动**：
   - 支持 **建筑/结构模型、变形云图、内力图（`P/V2/V3/T/M2/M3`）、模态振型动画、应力比 / 配筋（仅钢构件验算应力比，混凝土构件按配筋/轴压比显示与YJK/ETABS混凝土设计同步）** 5 大模式，默认展示 **`最不利组合包络 / Governing`**。
   - 打开纯几何文件（如 `model.usm` / `model.json`）时自动匹配同目录结果文件，支持 `Ctrl+,` 打开图形首选项与 `1x~4x` 超采样高清导出。
4. **单构件内力图 & 柱 PMM 相关曲线**：
   - 选中杆件或 **`Ctrl + 左键`** 点击杆件即弹窗查看内力图；选中框架柱点击 **`绘制柱 PMM 曲线`** 可校核 `P-M3 / P-M2 / M2-M3 / 3D 屈服面`。
5. **Abaqus `.vtu` 云图查看与实时 View Cut 剖切**：
   - 加载 `.vtu` 后按 **Abaqus 原生 12 阶 Rainbow 色带** 渲染，支持 `X / Y / Z` 单平面实时拖动剖切、三维盒体剖切及一键导出四向剖切图。
6. **嵌入式 AI Copilot 助手侧栏（38 工具动态路由 + 5 工程技能 + 完整对话日志）**：
   - 内置 **GPT (OpenAI) / DeepSeek / Kimi (Moonshot) / GLM (智谱) / Custom (Ollama 本地模型)** 多模型配置预设，按当前画布/结果/底图/用户输入意图 **动态按需路由工具 Schema（常规建模可省约 30%~40% Prompt Token）**；支持推理过程折叠、自适应宽度表格与 Markdown 渲染、**`web_search` / `web_fetch` 联网检索**、Rhino 9 联动、选区过滤与楼层切换、**Abaqus 2025 原生细部节点下传与求解（`abaqus_node_handoff` / `abaqus_node_run`）**、**YJK 8.1 原生导模/逆向导入（`yjk_import_ydb` / `yjk_export_ydb` / `yjk_run_and_pull`）** 以及 **DXF/PDF 底图识别与分区主次梁布置**。
   - **完整对话日志输出**：自动按会话保存未截断的 Markdown / JSON 完整对话记录至 `output/copilot_logs/`，面板右上角 **「日志」** 下拉菜单支持一键保存 `.md`/`.json`、复制完整对话或精简诊断报告。

---

### 二、二维语义结构布置工作台（`2D 布置` & 2D-3D 分屏对照）

在桌面工作台顶部标签切换至 **`2D 布置`** 或点击 **`2D-3D 分屏对照`**，即可在 CAD 级正交平面画布上直接绘制带截面/支座/释放属性的三维结构，并与 3D VTK 视口实时联动（详设见 [docs/PLAN_2D_SEMANTIC_LAYOUT_EDITOR.md](docs/PLAN_2D_SEMANTIC_LAYOUT_EDITOR.md)）：

- **多工作平面切换**：支持结构层平面（`1F / 2F...`）、X/Y 轴立面、非规则空间网格 `Z` 切片与全投影，可选叠加 **下层虚线幽灵参考**。
- **DXF / 矢量 PDF 参考底图与空间捕捉**：基于 `ezdxf` + `PyMuPDF`（`.dwg` 直读暂缓、后续版本接入），支持图层显隐/灰化/透明度调节、基点+旋转+缩放/两点校准，以及基于 NumPy + `SpatialSnapIndex` 的端点/中点/交点/垂足/最近点精确捕捉（命令行支持绝对 `@dx,dy`、相对与极坐标 `dist<angle` 输入）。
- **语义 3D 绘图与拓扑保护 CAD 修改**：内置 **正交/标准/弧形轴网生成器**、自定义截面管理器、连续梁（支持梁顶齐平 `cardinal_point=8`）、点柱（跨层对齐）、斜撑、弧形构件、矩形/自动生成楼板、楼板矩形开洞、双线剪力墙及 **次梁批量等分布置（支持 3/4 等分及 X/Y 向批量应用到柱跨）**；所有交汇梁自动执行 **拓扑打断 (`Auto-Split`)**，配合 **移动（可选垂直柱同步）/ 复制阵列 / 镜像 / 偏移 / 修剪延伸 / 格式刷 / `Ctrl+Z/Y` 全栈撤销重做**，确保导出 USM 零悬挂节点。
- **2D-3D 可拖拽分屏对照**：支持自由拖动分屏比例与双色主题联动，点击或修改 2D 构件实时同步 3D 视口渲染。
- **底图 AI 辅助识图与次梁填充**：一键 **`识别柱墙`** 或通过 Copilot 对话识别轴网、封闭柱与双线剪力墙（青色虚线预览，确认 **`写入模型`** 后写入 USM），支持基于选区或边界坐标的短跨次梁均布填充。
- **CAD 提资 DXF 导出**：点击 **`导出 DXF...`** 或调用 `export_layout_dxf()`，按 **`AXIS / COL / WALL / BEAM / SLAB / DIM / TEXT`** 标准图层与 `$INSUNITS = 4`（毫米）输出可直接在 AutoCAD / 中望 / 浩辰打开的带轴号气泡、梁柱截面标注及实心填充施工布置图。

---

### 三、YJK 8.1（盈建科）全流程闭环、8 页签前处理面板与 `yjk-mcp`

StructAI Hub 提供 **USM → `.ydb` → 无头计算 → `.out` 计算书解析 → USM / 规范校核 / Word 计算书** 的完整 YJK 8.1 自动化链路：

- **8 页签完整前处理计算参数面板（Viewer + CLI + MCP 共用）**：
  - 在工作台左侧 **「求解与规范 → YJK 前处理参数」** 或顶部 **「导出 ▼ → YJK 前处理参数...」** 打开交互式表单（支持 JSON 导入/导出及 `yjk_configure_params` MCP 工具）：
    1. **总体与控制**：结构体系（`10101..10114`）、结构材料、施工模拟（`60101..60105`）、地下室/嵌固端/裙房/转换层/加强层、刚性楼板假定、水平力夹角、墙/板元细分尺寸、求解器步数与收敛精度。
    2. **地震与抗震等级**：设防烈度（`302`）、地震分组（`301`）、场地类别（`303`）、框架/钢框架/剪力墙抗震等级（`701..703`）、振型数、周期折减、阻尼比、偶然偏心与双向扭转，支持 **一键按 GB 50011 推算 $T_g$ 与 $\alpha_{\max}$**。
    3. **风荷载与刚度**：地面粗糙度（`201`）、基本风压、风振与舒适度参数、中梁刚度放大上限、连梁地震/风折减系数。
    4. **内力调整与活载**：剪重比调整、梁端调幅/扭矩折减、实配超配系数、薄弱层放大、`0.2V0` 调整及活荷载不利布置层号。
    5. **材料与构造配筋**：柱/梁/墙砼等级（`C20..C80`，同步 `tblStdFlrPara` 与 `tblProperty.hntdj`）、主筋/箍筋级别、默认钢号（`Q235..Q460`）、容重、保护层厚度、箍筋间距及剪力墙分布筋配筋率。
    6. **荷载组合系数**：结构重要性系数 $\gamma_0$、恒/活/风/地震分项系数及 $\psi_c / \psi_f / \psi_q$。
    7. **地下室参数**：土水平抗力比例系数 $m$、外墙保护层、回填土容重/侧压力系数、室外地坪与地下水位标高。
    8. **原始键值覆盖**：支持以表格形式直接编辑任意 `tblProjectPara (ID -> ParaVal)` 与 `tblStdFlrPara (Kind -> ParaVal)`。
- **`.out` 文本计算书与配筋结果解析**：
  - 无头运行后自动解析 `wmass.out`（总质量、有效质量系数、周期比、刚重比、剪重比）、`wdisp.out`（层间位移角与位移比）、`wzq.out`（振型周期）、`wwnl.out`（构件内力）与 `wpj.out`（梁柱实配/计算配筋面积），并在 `build_report` 计算书生成 **`2.6 YJK 文本计算书专项指标汇总`** 章节。
- **独立 `yjk-mcp` 服务端（5 个 MCP 工具）**：
  - `yjk_status`：检测 `yjks.exe`、`structai-yjk.exe` 与 `YjkLauncher.exe` 授权状态；
  - `yjk_configure_params`：弹出交互面板或无头校验并持久化前处理参数 JSON；
  - `yjk_export_ydb`：USM 导出为 `.ydb`（可选传入 `params_json`）；
  - `yjk_run_and_pull`：全自动导模、无头计算与结果回写 `.usm`；
  - `yjk_read_results`：直接解析既有 YJK 设计结果目录。

---

### 四、ETABS 22 高级分析与设计（USM 驱动）

在 USM 的 `analysis_options`、`sections` 与 `loads` 中可按需开启以下高阶能力：

- **变截面梁（Non-Prismatic）**：截面支持 `shape: "tapered"` 或简写解析 `parse_section("TH500-900x250x10x16", "Q355")` / `"TB300x500-800"`，ETABS 端自动调用 `SetNonPrismatic`，VTK 端按真实起止截面高度放样拉伸。
- **P-Δ 二阶效应**：设置 `analysis_options.p_delta = True`（默认重力荷载系数 `1.2 DEAD + 0.5 LIVE`），自动建立非线性静力刚度工况 `PDELTA_GRAV` 并串联线性静力与模态工况。
- **特征值屈曲分析**：设置 `analysis_options.buckling = True` 与 `buckling_modes`，求解后自动回读临界屈曲因子至 `results.buckling`。
- **温度与地震荷载 + 规范组合**：`loads.temperature` 支持杆件/面单元均匀温差与梯度温差；`generate_gb50009_combos(wind_id=..., seismic_x_id=..., seismic_y_id=..., temp_id=...)` 自动生成 GB 50009 / GB 50011 全部承载力与正常使用组合。
- **ETABS 原生钢/混设计结果回读**：设置 `run_steel_design = True` / `run_concrete_design = True`（可指定 `"Chinese 2018"` / `"AISC 360-16"` 等规范），直接将 ETABS 设计控制比与配筋面积回写至 `results.steel_design` 与 `results.concrete_design`。

---

### 五、Abaqus 2025 无头节点有限元（壳单元 / 全实体 `C3D8R`）

```python
from structai.abaqus import AbaqusJointRunner, extract_joint_handoff
from structai.usm import load_usm
from structai.viewer.submodel import render_abaqus_section_cuts

model = load_usm("output/single_bay_solid_test/single_bay_frame_results.usm")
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

### 六、离屏渲染 CLI 快捷命令

```powershell
# 导出单张高清白底图（支持 model / deformed / modal / force_diagram / utilization）
.\python\.venv\Scripts\python.exe -m structai.viewer output\final_results.usm `
  --mode utilization --single-line --bg white --screenshot output\dc_governing.png

# 导出 2×2 四视图汇总或模态/变形动画
.\python\.venv\Scripts\python.exe -m structai.viewer output\final_results.usm `
  --mode modal --modal-index 1 --animate output\mode1.mp4
```

---

### 七、CAD (DWG / DXF) 轻量化无头翻模（`StructAI.Cad`）

基于纯开源 **`ACadSharp` + `Rhino3dm`**，无需启动 AutoCAD 或 Rhino 即可从二进制 `.dwg` / `.dxf` 直接提取图层、中心线、块引用（`Insert`）、闭合柱轮廓与标注文字，输出带 `str.*` 属性的 **`.3dm`** 与通过校验的 **USM**：

```powershell
# 1. 先检查 DWG/DXF 图层、线条、闭合柱多边形与标注文本（供人工/AI 制定映射）
.\python\.venv\Scripts\python.exe -m structai.runners.cad_bridge inspect plan.dwg --out output\cad_summary.json

# 2. 直接翻模输出 Rhino .3dm（单位米、带 str.* UserText）与 USM
.\python\.venv\Scripts\python.exe -m structai.runners.cad_bridge convert plan.dwg `
  --out-3dm output\plan.3dm --out-usm output\plan.usm --elevation 4.0 --story-height 4.0 --split-intersections
```

---

## 里程碑进度

| 里程碑 | 阶段 | 核心交付 | 状态 |
| :--- | :--- | :--- | :--- |
| **M0** | **Phase 0** | 双语言 Monorepo、`StructAI.sln`、`usm.schema.json`、C#/Python USM v0.1 跨语言互读与局部轴单测 | 已完成 |
| **M1** | **Phase 1** | `StructAI.Rhino` + `StructAI.Etabs` 整体链路、3 层框架 / 6 层框剪 / 10×10 网架验证 | 已完成 |
| **M1.5** | **Phase 1.5 (Grasshopper 1)** | `StructAI.Grasshopper`（`.gha` 原生电池库）、`gh_bridge.py` 与 `g1_*` 参数化闭环 | 已完成 |
| **M2** | **Phase 2** | `structai.viewer` PySide6 + VTK 专业三维工作台（B+C 融合布局、多文档视口、会话持久化、PMM 曲线、View Cut、ETABS 风格首选项） | 已完成 |
| **M3** | **Phase 3** | `structai.abaqus` 节点下传、壳/实体 `C3D8R` 无头模板、`.cae/.inp/.odb/.vtu` 导出与四向剖切云图 | 已完成 |
| **M4** | **Phase 4** | `structai.codes` & `structai.report`（GB 50017 / GB 50011 / GB 50010 校核与 Word / Markdown 计算书） | 已完成 |
| **M5** | **Phase 5** | `structai-mcp` 12 工具统一编排、ETABS 高级分析与设计回读（变截面/P-Δ/屈曲/温震/原生设计）、`StructAI.Cad` 无头翻模 | 已完成 |
| **M6** | **Phase 6 (v1.1+)** | **YJK 8.1 完整闭环**（`StructAI.Yjk` / `yjk-mcp` / 8 页签前处理面板 / `.out` 计算书解析与报告 2.6 节）、**内置 AI Copilot 侧栏**、`.usm` 扩展名与 **空间结构无楼层建模/圆管放样** | 已完成 |
| **M7** | **Phase 7 (2D Layout Workbench)** | **`structai.viewer.layout2d` 二维语义布置工作台 (M1–M6)**：DXF/矢量 PDF 底图校准与 `SpatialSnapIndex` 捕捉、可拖拽 2D-3D 分屏联动、正交/标准/弧形轴网与梁柱墙板开洞/批量次梁绘图、自定义截面、拓扑 `Auto-Split` 与 CAD 修改命令、标准分层 DXF 提资导出 | 已完成（`.dwg` 直读后续跟进） |
| **M8** | **Phase 8 (Copilot & YJK Hub)** | **AI Copilot 36 工具集与工程体验升级**：国标截面简写解析（`BM/KL/KZ` + `HN1100/HN800`）、选区过滤/楼层切换、YJK 8.1 原生 `.ydb`/无头计算工具、`web_search/web_fetch`、自适应宽度气泡/表格渲染与完整 Markdown/JSON 对话日志导出 | 已完成 |
| **M9** | **Phase 9 (YDB 逆向与全面打磨)** | **YJK `.ydb` / `dtlCalc.ydb` 深度逆向导入**（材料标号/次梁/梁偏心/荷载组合/砼配筋/标准层 `9999` 默认板厚与荷载继承）、**3D 荷载矢量与数值标注**、**3D 右键上下文菜单与 `.ydb` 拖拽打开**、**精简 HUD + `SelectionFilterBar` 角色色点 + 侧边可搜索 YJK 参数面板**、**Copilot 动态路由与 Abaqus 原生通道 (38 工具)** | 已完成 |
| **M10** | **Phase 10 (Revit 视觉样式与大模性能引擎)** | **四套 Revit 风格视觉样式（线框 / 白模隐藏线 / 着色+轮廓 / PBR+SSAO 真实感）**、**纯 NumPy 真实 12 顶点工字钢放样与实体厚板/厚墙挤出**、**`SceneGeometryCache` 几何缓存 / 材质分批 `StaticOn()` / 交互期 150ms 动态 LOD**，以及 **混凝土不验算钢构应力比专项适配** | 已完成 |

---

## 参与贡献 & 开源协议

- 欢迎提交 Issue 与 Pull Request，贡献流程与离线测试方式请见 [CONTRIBUTING.md](CONTRIBUTING.md)。
- 本项目基于 [MIT License](LICENSE) 开源。
