# StructAI-Hub 2D 语义结构布置前端开发计划（远景路线图）

> **状态**：`Planned / Deferred（待启动）`  
> **前置里程碑（硬门禁）**：须在 **YJK 全链路（USM → `.ydb` 导出 → 前处理/计算调度 → 计算结果回传 USM 与后处理校核）** 彻底打通并验收稳定后，再启动本计划。  
> **核心定位**：补齐“AI + Rhino 难以精准描述不规则柱网/异形结构局部修正”的短板，在 StructAI-Hub 内提供 **“建筑底图叠放 + 2D 语义化三维构件绘制与修正”** 前端，直接读写 USM 并驱动商业求解器（ETABS / YJK / Abaqus）。

---

## 1. 产品定位与边界

### 1.1 我们要做什么
- **唯一结构计算建模前端**：在现有 StructAI-Hub（PySide6 + VTK + USM）中新增轻量 **2D 平面/立面语义布置视图**，与 3D 视图实时联动。
- **AI + 人工混合工作流**：
  1. **AI + Rhino / 参数化脚本**：负责规则框架、空间网架/网壳、自由曲面等 80% 批量建模与截面优化；
  2. **2D 语义布置视图**：叠放建筑/机电专业底图（DXF / 矢量 PDF），由工程师通过点选、捕捉、拖拽完成不规则柱网、抽柱、错位次梁、异形剪力墙、偏心对齐、楼板开洞等 20% 精准修正；
  3. **USM 单一数据源（Single Source of Truth）**：所有 2D 操作直接修改内存中的 `UsmModel`，零“图纸转模型”二次翻译，即时送 ETABS / YJK / Abaqus 求解并回传结果。
- **对外提资导出**：计算优化完成后，可将最终结构布置（轴网、构件定位、截面标注）一键导出标准 DXF，供建筑/机电提资及下游施工图深化。

### 1.2 我们明确不做什么（严格控边界）
- **不做通用 CAD 替代品**：不复刻 AutoCAD 的数百个通用二维制图命令，**不集成 GPL 协议的开源 CAD 内核（如 LibreCAD / QCAD）**，避免协议传染与语义绑定失控。
- **不做全套施工图出图**：22G101 平法原位标注、梁柱节点详图、楼梯大样、图审 DWG 归档仍交由 AutoCAD / 探索者 / YJK 施工图等既有工具完成。
- **不自研逆向天正 DWG 解析器**：初期通过 **DXF + 矢量 PDF**（天然绕开天正自定义代理对象与 SHX 字体乱码）解决底图接入；远期按商业需求再考虑 ODA 等成熟商业 SDK 或 IFC 通道。

---

## 2. 架构设计：为什么与 USM 天然契合

2D 视图不维护独立的二维图元数据表，而是 `UsmModel` 在指定 **工作平面（Working Plane）** 上的正交交互投影。

```text
+-----------------------------------------------------------------------+
|                       StructAI-Hub 2D/3D Workbench                    |
+-------------------------------+---------------------------------------+
|  只读参考底图层 (Underlay)     |  USM 语义构件层 (Single Source)       |
|  - DXF / 矢量 PDF 解析缓存     |  - Node / Member / Area / Loads       |
|  - 图层开关 / 淡显 / 校准矩阵  |  - ModelEditSession (Undo/Redo 栈)    |
|  - 空间索引 (端点/交点/垂足)   |  - 2D 工作面 <-> 3D VTK 实时同步      |
|  * 不进入 USM 计算实体列表 *   |  - 拓扑保护 (容差合并 / 自动打断)     |
+-------------------------------+---------------------------------------+
                                          |
                                          v
            ETABS 22 / YJK (.ydb + 结果回传) / Abaqus 2025 / GB 校核 / 提资 DXF
```

### 2.1 工作平面（Working Plane）到三维 USM 的映射规则
利用现有 [schema.py](file:///d:/AntiGravity项目/StructAI-Hub/python/src/structai/usm/schema.py) 与 [state.py](file:///d:/AntiGravity项目/StructAI-Hub/python/src/structai/viewer/state.py) 能力：

1. **有楼层建筑模型（`has_story_concept(model) == True`）**：
   - 当前平面工作面位于楼层 `Story_k`（标高 `Z_top`，层高 `H = Z_top - Z_bot`）：
     - **画柱**：单点 `(x, y)` → 自动创建下节点 `(x, y, Z_bot)`、上节点 `(x, y, Z_top)` 与 `Member(role="column")`；
     - **画梁**：两点 `(x1, y1) -> (x2, y2)` → 在 `Z_top` 创建/复用节点与 `Member(role="beam")`；
     - **画剪力墙**：多段线 `(x1, y1) -> (x2, y2)` → 沿 `[Z_bot, Z_top]` 竖向拉伸生成 `Area(type="wall")`；
     - **画楼板/开洞**：闭合多边形 → 在 `Z_top` 生成 `Area(type="slab")`（或对所在楼板做多边形布尔开洞拆分）；
   - 当前立面工作面位于轴线 `X = x0` 或 `Y = y0`：
     - **画斜撑**：两点直接生成跨层 `Member(role="brace")`。
2. **无楼层空间结构（`has_story_concept(model) == False`）**：
   - 支持 **任意标高水平切面（Z-cut）**、**X/Y 竖向剖切面**、或 **俯视投影面（自动捕捉现有 3D 节点真实 `(x, y, z)`）**；
   - 新建节点可按当前指定标高 `Z` 或按参考曲面插值 `z(x, y)` 生成三维坐标，构件自动归入 `group`（如上弦/下弦/腹杆）。
3. **三维工程属性随画笔一次写入**：
   - `section_id`（截面预设下拉/快捷吸管）；
   - `local_axes` 与 `beta`（落笔即调用 `compute_csi_axes(p_i, p_j, beta)`，保证 CSI 右手系）；
   - `cardinal_point` & `offset_local`（边梁外皮对齐、梁顶平齐等偏心控制）；
   - `releases_i` / `releases_j`（次梁两端铰接预设）；
   - `restraint`（底端固接/铰接支座预设）与 `group`。

---

## 3. 现有可复用资产

| 现有模块 | 路径 | 复用方式 |
| :--- | :--- | :--- |
| USM 数据模型与校验 | `python/src/structai/usm/schema.py`, `axes.py`, `validate.py` | 直接作为 2D 编辑器的底层模型、局部轴计算器与合法性校验器 |
| 模型编辑与撤销栈 | `python/src/structai/viewer/editor.py`, `edit_actions.py` | 扩展 `ModelEditSession`，将 2D 绘制、拖拽、打断、批量改截面纳入统一 Undo/Redo |
| 楼层/空间判别与轴网 | `python/src/structai/viewer/state.py` | 复用 `has_story_concept`、`extract_story_elevations`、`extract_grid_axes`、`infer_member_group` |
| 多标签与分屏视口 | `python/src/structai/viewer/document_tabs.py`, `multi_viewport.py` | 新增 `2D 布置` Tab，支持“左 2D 布置 + 右 3D 实时预览”分屏 |
| CAD 解析与拓扑修复经验 | `dotnet/StructAI.Cad/`（`CadDocumentReader.cs`, `CadTopologyRepair.cs` 等） | 复用图层命名规范与节点容差修复逻辑，并保持 Python/C# 一致性 |
| 内置 AI Copilot | `python/src/structai/viewer/copilot/` | 后期注册底图辅助识别工具，实现“AI 初布 + 人工 2D 精修” |

---

## 4. 分阶段开发里程碑（待 YJK 全链路完成后按序启动）

### 阶段 M1：矢量底图引擎（Underlay Engine）
**目标**：流畅加载建筑/机电底图作为只读背景，支持图层过滤、坐标校准与毫秒级捕捉。

- **功能清单**：
  1. **DXF 解析器**（`ezdxf`）：提取 `LINE` / `LWPOLYLINE` / `POLYLINE` / `ARC` / `CIRCLE` / `TEXT` / `MTEXT` / 展开 `INSERT` 块参照，保留图层名与颜色；
  2. **矢量 PDF 解析器**（`PyMuPDF / fitz`）：提取 PDF 矢量路径线段与文字，作为绕开“天正自定义实体 + SHX 乱码”的零成本主力通道；
  3. **底图校准与管理**：
     - 单位自动识别与手动倍率（`mm → m`）；
     - **两点定标尺 + 基点平移 + 旋转对齐**（对齐至 USM 全局原点与轴网）；
     - 图层面板（勾选显隐、一键灰显、透明度滑块 `10% ~ 100%`）；
  4. **空间索引与捕捉引擎**：
     - 基于网格桶 / R-Tree 构建底图与 USM 共享捕捉索引；
     - 支持捕捉：**端点（Endpoint）、中点（Midpoint）、交点（Intersection）、垂足（Perpendicular）、最近点（Nearest）、轴网交点**。
- **验收标准**：
  - 加载 10 万条矢量线段的 DXF 或 PDF 底图耗时 `< 2.5 s`，缩放/平移交互帧率 `>= 50 fps`；
  - 捕捉响应延迟 `< 10 ms`，底图完全不污染 `UsmModel` 校验与节点/构件计数。

---

### 阶段 M2：2D 正交工作平面画布与 2D/3D 联动
**目标**：在工作台内提供接近 CAD 手感的 2D 平面/立面视口，并与现有 3D VTK 视图实时同步。

- **技术选型建议**：
  - 优先采用 **GPU 加速 2D 画布**（PySide6 `QOpenGLWidget` 或轻量化 VTK 2D 正交平行投影视口 + Qt HUD 覆盖层绘制动态捕捉标记与橡皮筋辅助线），避免纯 `QGraphicsScene` 在大底图下 CPU 掉帧。
- **功能清单**：
  1. 在 `document_tabs.py` 新增 **`2D 布置`** 标签页，并支持与 `整体结构 3D` 左右分屏；
  2. **工作平面切换器**：
     - 建筑模式：按楼层列表切换平面（可叠加显示“下一层柱墙淡显投影”，方便上下层对齐），或按 `X/Y` 轴线切换立面；
     - 空间结构模式：按标高 `Z` 切片、X/Y 剖面或俯视全投影切换；
  3. **CAD 习惯操作**：中键平移、滚轮以鼠标为中心缩放、左键点选 / 从左向右实框选（全包含）/ 从右向左虚框选（交叉即选）、`ESC` 取消、`Space/Enter` 重复上一命令、正交开关（`F8`）、动态尺寸提示与相对坐标输入（`@dx,dy` 或 `角度<长度`）；
  4. **双向选中高亮**：2D 选中构件同步在 3D 视口、属性检视卡和结果表中高亮。
- **验收标准**：
  - 2D 与 3D 分屏下，增删改构件在 `< 100 ms` 内双视图同步刷新；
  - 现有 3D Viewer 所有单测与 UI 测试 100% 无回归。

---

### 阶段 M3：语义化 3D 构件绘制与实时拓扑保护（核心阶段）
**目标**：实现完整的结构构件 2D 绘制、编辑与拓扑自愈，使画完的模型直接可算。

- **绘制与编辑工具集**：
  1. **轴网生成器**：快速生成正交/弧形轴网或从底图选中线条转为参考轴网；
  2. **构件画笔**（带顶部/侧边快捷属性条：截面、材料、转角 `beta`、偏心、端释放）：
     - 柱（单点 / 批量轴交点布置）；
     - 梁（连续折线画主梁、两点画次梁、等分跨度批量布次梁）；
     - 剪力墙（沿中心线/边线画墙、自动设厚度与网格提示）；
     - 楼板与洞口（闭合多边形画板、内部矩形/多边形开洞）；
     - 斜撑与支座（立面/空间连杆、节点约束一键赋固接/铰接）；
  3. **CAD 高频修改命令**：
     - 移动（`M`）、复制（`CO`）、镜像（`MI`）、偏移（`O`）、阵列（`AR`）、修剪/延伸（`TR/EX`）、删除（`E`）、格式刷/属性吸管（匹配截面/角色/端释放）；
  4. **三大关键工程保护机制**：
     - **节点容差吸附与自动合并**（默认 `tol = 5 mm`）；
     - **梁-梁 / 柱-梁交点自动打断（Auto-Split）**：新次梁搭到既有主梁上时，自动在交点生成共享节点并将原主梁拆分为两段（继承原截面/荷载/分组，释放仅保留在对应外端）；
     - **多层竖向联动开关**：在平面拖动柱节点时可选「仅移动本层」或「联动上下层同轴柱节点」，防止误操作拽斜竖柱。
- **验收标准**：
  - 在不规则多边形柱网底图上完成 1 个 3 层异形框剪/框架模型布置（含抽柱、斜梁、偏心边梁、次梁搭接与开洞），直接通过 `validate_usm(model)` 零错误；
  - 导出至 YJK 与 ETABS 均能顺利求解且支座静力平衡误差 `< 0.5%`；
  - 所有操作均支持 `Ctrl+Z / Ctrl+Y` 多步撤销/重做。

---

### 阶段 M4：AI Copilot 底图辅助识别与协同建模
**目标**：让内置 AI Copilot 参与底图理解，形成“底图识别初布 → 人工 2D 精修”的半自动高效流程。

- **功能清单**：
  1. 为 `copilot/tools.py` 新增只读底图查询工具（如 `underlay_list_layers`、`underlay_detect_grids`、`underlay_detect_columns_walls`）；
  2. 几何启发式 + Copilot 协作：
     - 从指定底图图层自动提取主轴网；
     - 识别闭合填充/矩形柱轮廓、平行双线剪力墙中心线，生成**候选构件预览层**（高亮待确认，用户勾选或框选接受后再写入 USM）；
     - 支持自然语言批量下达布置指令（如“把当前选中的 4 块异形板内沿短跨方向按间距 ≤ 2.8m 自动布次梁，截面 H350x175，两端铰接”）。
- **验收标准**：
  - 典型办公/住宅标准层 DXF/PDF 底图，AI 初布准确率 `>= 80%`，人工在 2D 界面 3 分钟内可修正为可计算 USM 模型。

---

### 阶段 M5：结构布置图 DXF 提资导出
**目标**：形成对外提资闭环，使结构计算改完截面后可直接输出规范的布置底图给建筑/机电与 AutoCAD 施工图团队。

- **功能清单**：
  1. 基于 `ezdxf` 实现 `USM → 结构布置图 DXF` 导出器（按楼层或空间分组生成对应平面图）；
  2. 自动分标准图层（`AXIS`、`COL`、`WALL`、`BEAM`、`SLAB`、`DIM`、`TEXT`），绘制柱实心填充/轮廓、梁双线（按截面宽 `b` 与偏心绘制）、轴网轴号与尺寸标注、截面代号文字（如 `KL 300x600`、`H400x200x8x12`）；
  3. 支持按当前 2D 工作平面一键导出单层或批量导出全楼布置图。
- **验收标准**：
  - 导出的 DXF 在 AutoCAD / 浩辰 / 中望中打开无乱码、图层清晰、尺寸与 USM 几何误差 `< 1 mm`。

---

## 5. 建议模块目录结构（预规划）

```text
python/src/structai/viewer/layout2d/
├── __init__.py
├── underlay.py          # DXF / 矢量 PDF 底图解析、图层管理、校准变换矩阵
├── spatial_index.py     # 底图与 USM 共享空间索引、多类型对象捕捉 (SnapEngine)
├── working_plane.py     # 楼层平面 / 立面 / 空间切面投影与 2D<->3D 坐标映射
├── topology_ops.py      # 容差合并、梁交点自动打断 (Auto-Split)、柱上下层联动
├── tools_draw.py        # 柱/梁/墙/板/洞口/斜撑/轴网交互绘制状态机与快捷命令
├── canvas_widget.py     # GPU 加速 2D 正交画布、框选、捕捉光标、动态输入 HUD
├── panel.py             # 2D 布置容器（工具栏 + 底图图层面板 + 工作面切换器）
├── underlay_detect.py   # 底图轴网/柱/墙启发式识别与跨内短跨次梁填充 (M4)
└── dxf_export.py        # USM -> 提资用结构布置图 DXF 导出器 (M5)
```

核心数据契约草案（与 `UsmModel` 解耦）：

```python
@dataclass
class UnderlaySegment:
    layer: str
    p1: tuple[float, float]
    p2: tuple[float, float]
    color: str = "#64748b"

@dataclass
class WorkingPlane:
    kind: Literal["story_plan", "elevation_x", "elevation_y", "z_cut"]
    name: str
    origin_m: tuple[float, float, float]
    z_bot_m: float          # 柱/墙底标高（建筑模式）
    z_top_m: float          # 梁/板/柱顶标高
    slice_tol_m: float = 0.25
```

---

## 6. 关键风险与规避策略

| 风险点 | 影响 | 规避策略 |
| :--- | :--- | :--- |
| 国内原始 DWG 含天正代理实体导致开源读取丢图 | 底图墙柱缺失或乱码 | 优先主打 **矢量 PDF + 天正导出 T3/DXF** 双通道；保留远期接入商业 ODA SDK 的抽象接口 `UnderlayReader` |
| 纯 Python 渲染超大商业底图掉帧 | 工程师觉得卡顿弃用 | 底图线段打包为 NumPy 顶点缓冲走 OpenGL / VTK 批渲染，绝不逐条创建 Qt Widget/GraphicsItem |
| 2D 自由绘制引入孤立节点/搭空梁/重叠杆 | YJK / ETABS 求解奇异或报错 | 所有写操作强制经过 `topology_ops.py` 容差吸附 + Auto-Split，且实时展示拓扑告警标记 |
| 需求膨胀滑向“平法施工图” | 开发周期无限拉长 | 严守边界：只输出计算模型与提资布置图 DXF，配筋详图与审图出图明确交回 AutoCAD |

---

## 7. 当前执行顺序与交付状态

1. **YJK 全链路**（USM → `.ydb` → 无头计算 → `.out` 解析 → Viewer 云图 + GB 规范校核）：**已完成**。
2. **2D 语义结构布置工作台（按 M1 → M2 → M3 → M5 → M4 交付）**：
   - **M1**：`underlay.py` + `spatial_index.py`（DXF / 矢量 PDF 底图解析、图层管理、两点校准、NumPy + 空间网格捕捉，`.dwg` 直读暂缓）— **已完成**
   - **M2**：`working_plane.py` + `canvas_widget.py` + `panel.py` + 2D-3D 分屏联动（楼层/立面/Z 切片工作面、正交画布、框选、下层虚线叠加）— **已完成**
   - **M3**：`topology_ops.py` + `tools_draw.py` + `editor.py`（轴网/梁/柱/撑/板/开洞/剪力墙绘制、`Auto-Split` 自动打断、垂直柱同步、CAD 修改命令与全栈撤销重做）— **已完成**
   - **M5**：`dxf_export.py`（`AXIS / COL / WALL / BEAM / SLAB / DIM / TEXT` 标准分层提资 DXF 导出）— **已完成**
   - **M4**：`underlay_detect.py` + `copilot/tools.py`（底图轴网/柱/墙识别预览、跨内次梁填充及 5 个 Copilot 工具集）— **已完成**
