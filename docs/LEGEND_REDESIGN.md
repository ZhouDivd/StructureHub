# 云图图例（Color Legend）改版说明

日期：2026-11-24 · 状态：**未提交**（按要求保留在工作区）

## 1. 问题

旧实现直接用 VTK `vtkScalarBarActor`（`render.py::_scalar_bar_args`），导出图与桌面工作台都受此影响：

| 现象 | 影响 |
| :--- | :--- |
| 标题与顶端数值重叠（`Disp (mm)` 压在 `8.88` 上） | 首行信息不可读 |
| 无刻度线、无背板、紧贴图像右边缘 | 与几何、图框互相干扰 |
| `%.2f` 固定两位小数（`0.00`、`77.04`） | 小值显得"有精度没意义"，大值位数僵化 |
| 多视图每个面板各生一条 `Section Role 0.00–4.00` | 同一信息重复 4 次且压在面板页脚 |
| 分类量（构件角色）用连续彩虹色 | 分类被读成渐变 |
| 非对称内力范围（`-26.71 … 77.04`） | 0 不在色带中点，正负判断失真 |

## 2. 参考的开源做法

- **连续量表用平滑渐变 + 刻度线**（ParaView / VisIt 行为），并要求图例与视口共用同一套颜色映射；
- **三有效数字的自适应定点 / 科学计数**（Abaqus / ANSYS 数值标注习惯），端点加粗；
- **卡片式背板（圆角 + 描边 + 柔和投影）**，半透明以保留背景（ParaView 图例默认悬浮）；
- **发散量强制对称范围**（内力、弯矩），0 恰在色带中点（工程内力图惯例）；
- **分类量用离散调色板 + 只列实际出现的类别**（ParaView categorical / Abaqus 构件分组）；
- **应力比用绿→黄→红专用色带**并在限值处标注（Abaqus / ANSYS 利用率图）。

## 3. 实现

新增 `python/src/structai/viewer/legend.py`（PIL 单一渲染源）：

- `LegendSpec / LegendEntry / LegendTick / LegendLayout`：与渲染后端无关的图例描述；
- `format_tick(value, span)`：3 位有效数字，`>=1e5` 或 `<1e-3` 转 `1.23e6` / `4.20e-4`；
- `symmetric_range(vmin, vmax)`：发散量对称化；
- `build_colormap / role_colormap / utilization_colormap`：返回 matplotlib colormap，**actor 与图例共用同一对象**；
- `build_continuous_spec / build_categorical_spec / resolve_legend_spec`：从 `SceneBuildResult` 推导图例；
- `legend_layout / legend_extent / draw_legend_pil / render_legend_overlay`：卡片几何与绘制。

配套改动：

| 文件 | 改动 |
| :--- | :--- |
| `viewer/render.py` | 删除 VTK scalar bar；快照 / 多视图 / 动画三条路径统一叠加图例；内力与弯矩 `clim` 对称化；`dc_ratio` 走绿→红；`role_code` 走离散分类色；多视图右侧预留图例栏（`legend_gutter=True`） |
| `viewer/app.py` | 新增 Qt 覆盖层（点击穿透、随窗口 resize 重定位）；`export_screenshot` 导出时补画图例；VTU 局部视图改用同一套图例 |
| `viewer/legend_overlay.py`（新增） | PySide6 覆盖层，复用 Pillow 卡片，保证 GUI 与导出图一致 |
| `viewer/submodel.py` | Abaqus 子模型快照与整体/局部对比图改用新图例 |

图例所含信息：中文标题 + 单位（如「位移 (mm)」）、6 级刻度（发散量 5 级）、端点加粗、限值标注（`1 限值`）、分类图例仅列实际出现的构件类型。

## 4. 验证

- `ruff check src tests`：通过；
- `pytest tests`：**227 passed**（新增 `test_legend.py` 28 条、`test_legend_overlay.py` 3 条）；
- `render_multiview_grid` 尺寸契约：`legend_gutter=False` 仍为 `(2*panel_w, 2*panel_h)`，默认模式在右侧加宽以容纳图例；
- 目视核对：位移云图（浅色）、弯矩图（深色，±93.8 对称）、应力比（绿→红 + 限值）、多视图角色分类、Abaqus 子模型、GUI 覆盖层、桌面导出截图；
- `output/v1_e2e_demo/report/figures/` 三张报告图已用新图例重生成。

## 5. 已知取舍

- 视口表面是连续插值，故图例用**连续渐变**而非工程条纹（两者一致优先）；
- 分类图例按实际出现的 `role_code` 过滤，纯桁架模型只显示一行，避免列出不存在的构件类型；
- 图例目前固定右上（导出图）/右上（GUI），暂未提供位置切换。
