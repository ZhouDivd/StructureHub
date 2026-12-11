"""Pure-Python Engineering Skill Router & domain SOP templates (zero PySide6)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Sequence

SkillLevel = Literal["L1", "L2"]


@dataclass(frozen=True)
class EngineeringSkill:
    """Structured domain skill definition for StructAI Copilot orchestration."""

    skill_id: str
    name: str
    level: SkillLevel
    description: str
    triggers: tuple[str, ...]
    do_not_trigger: tuple[str, ...]
    requires_tools: tuple[str, ...]
    side_effects: tuple[str, ...]
    instructions: str


BUILTIN_SKILLS: tuple[EngineeringSkill, ...] = (
    EngineeringSkill(
        skill_id="space_grid_section_opt",
        name="空间网架/桁架截面分级优化",
        level="L2",
        description=(
            "按 GB 50017 / JGJ 7 对空间网架或桁架杆件进行 TC_/BC_/WD_ 分组、"
            "Q355B 圆管截面分级升档、L/250 挠度控制与静定支座热锁定检查。"
        ),
        triggers=("网架", "桁架", "空间结构", "截面优化", "分级优化", "升档"),
        do_not_trigger=("原理", "概念", "公式", "是什么"),
        requires_tools=(
            "run_gb_code_check",
            "query_results",
            "run_modeling_script",
            "run_etabs_analysis",
            "focus_viewport",
        ),
        side_effects=("mutate_sections", "trigger_etabs_solve"),
        instructions=(
            "执行空间网架/桁架截面分级优化标准流程：\n"
            "1. **先审计、后改模、重算前确认**：先调用 `run_gb_code_check` 与 `query_results`"
            "（关注模态周期、支座反力、最大竖向挠度与杆件应力比/长细比），不得未经展示方案就直接触发 "
            "`run_etabs_analysis` 重算。\n"
            "2. **杆件分组规范**：按前缀或组名 `TC_`（上弦杆）、`BC_`（下弦杆）、`WD_`（腹杆/斜腹杆）"
            "归类，保持同组截面规格规整，避免一杆一截面。\n"
            "3. **Q355B 钢管分级序列**：优先采用 Q355B 无缝/焊管分级序列 "
            "`P89x5` → `P114x5` → `P140x5` → `P159x6`（USM `parse_section` 中对应 "
            "`PIPE89x5` / `PIPE114x5` / `PIPE140x5` / `PIPE159x6`），对超限或长细比超标组逐级升档，"
            "同时控制全跨挠度满足 `L/250` 限值（JGJ 7 / GB 50017）。\n"
            "4. **静定支座与热锁定检查**：核查边界约束是否为合理的静定/单向或双向滑动支座"
            "（如固定铰 + X/Y 向释放滑动铰），避免多点全固结导致温度荷载下产生虚假热锁定内力。\n"
            "5. **视口联动与输出**：先用 Markdown 表格给出各组当前截面、控制工况、"
            "应力比/挠度超限情况及建议升档方案，"
            "调用 `focus_viewport` 高亮最不利杆件；经用户确认后，再通过 `run_modeling_script` 批量更新截面"
            "（并在脚本内调用 `validate_usm`）及确认执行 `run_etabs_analysis`。"
        ),
    ),
    EngineeringSkill(
        skill_id="gb_code_exceedance_fix",
        name="GB 50017/50011 超限诊断与升档",
        level="L2",
        description=(
            "基于 GB 50017 / GB 50011 / GB 50010 执行全模型超限诊断，"
            "输出 Markdown 超限汇总表、视口高亮超限构件并给出最小用钢量增量升档建议。"
        ),
        triggers=("超限", "不通过", "应力比", "长细比", "位移角", "调优", "校核整改"),
        do_not_trigger=("原理", "规范条文是什么"),
        requires_tools=(
            "run_gb_code_check",
            "query_members",
            "focus_viewport",
            "edit_member_section",
        ),
        side_effects=("mutate_sections",),
        instructions=(
            "执行 GB 50017 / GB 50011 超限诊断与最小增量整改流程：\n"
            "1. **运行规范校核**：调用 `run_gb_code_check` 获取全局指标（周期比、层间位移角、扭转位移比、"
            "网架挠度）与构件级校核结果（强度/稳定应力比、长细比、轴压比）。\n"
            "2. **Markdown 表汇总**：使用清晰的 Markdown 表格列出所有 `FAIL` / `WARN` 项"
            "（构件 ID / 楼层、角色、现截面、控制工况、主控指标与利用率），"
            "并调用 `query_members` 核对几何与分组。\n"
            "3. **视口高亮定位**：调用 `focus_viewport`（如 `mode='utilization'` 并传入超限 `member_ids`）"
            "在三维视口中直观定位超限杆件。\n"
            "4. **最小吨位升档建议**：优先提出用钢量增量最小、同组协调的截面升档方案"
            "（先输出对比表与预估增量，再按需调用 `edit_member_section` 实施修改"
            "并提示截面变更后需重算内力）。"
        ),
    ),
    EngineeringSkill(
        skill_id="parametric_modeling_macro",
        name="复杂参数化建模整块脚本",
        level="L2",
        description=(
            "针对曲面网壳、空间桁架、旋转楼梯等复杂体系编写自包含参数化 USM 建模脚本，"
            "强制执行 kN_m_C 单位制、CSI 局部轴与校核闭环。"
        ),
        triggers=("曲面", "网壳", "空间桁架", "旋转楼梯", "参数化建模", "从零建模", "批量生成"),
        do_not_trigger=("单个构件", "手改一根"),
        requires_tools=("run_modeling_script", "validate_usm", "focus_viewport"),
        side_effects=("replace_model",),
        instructions=(
            "执行复杂参数化建模整块脚本编写规范：\n"
            "1. **严格单位制 `kN_m_C`**：所有坐标用 `m`、荷载用 `kN` / `kN/m` / `kN/m^2` / `kN*m`、"
            "材料模量与屈服强度用 `kPa`（优先使用 `gb_steel` / `gb_concrete` 与 `parse_section`）。\n"
            "2. **CSI 局部轴与释放/约束**：每根 `Member` 必须通过 `compute_csi_axes(p_i, p_j)` "
            "计算右手系局部轴；"
            "桁架/网壳腹杆或纯二力杆合理设置 `role='truss'` 与端部铰接释放 `releases_i/j`；"
            "支座节点必须设置静定可行的 `restraint`（6-DOF `[U1, U2, U3, R1, R2, R3]`）。\n"
            "3. **脚本内自检闭环**：在 `run_modeling_script` 脚本末尾务必赋值 `result_model = ...`，"
            "并在脚本内或紧随其后调用 `validate_usm(result_model)`"
            "（及有结果时调用 `run_code_checks(result_model)`），"
            "确认无拓扑/孤立节点/零长度杆件错误。\n"
            "4. **视口刷新**：建模完成后调用 `focus_viewport` 展示生成后的模型"
            "并汇报节点数、构件数与荷载摘要。"
        ),
    ),
    EngineeringSkill(
        skill_id="model_qa_and_results_audit",
        name="模型体检与内力/模态审计",
        level="L1",
        description=(
            "只读模式全面审计模型几何拓扑合法性、基底反力平衡、模态周期振型、最大位移与 Top-K 控制构件。"
        ),
        triggers=("体检", "检查模型", "基底反力", "平衡", "周期", "模态", "最不利构件"),
        do_not_trigger=("修改", "删除", "重算"),
        requires_tools=("get_model_summary", "validate_usm", "query_results", "query_members"),
        side_effects=(),
        instructions=(
            "执行只读模型体检与内力/模态审计（严禁修改模型）：\n"
            "1. **基础概况与合法性**：依次调用 `get_model_summary` 与 `validate_usm`，确认单位制 `kN_m_C`、"
            "节点/构件/截面/荷载工况数量及 USM 拓扑完整性（有无悬空节点、无效截面或无支座约束）。\n"
            "2. **计算结果审计**：调用 `query_results(kind='all')` 与 `query_members`，提取：\n"
            "   - **模态周期表**（前几阶周期 `T_i`、频率与特征）；\n"
            "   - **基底反力平衡表**（各工况 `Fx, Fy, Fz, Mx, My, Mz` 与竖向荷载平衡核查）；\n"
            "   - **最大位移/挠度表**（控制工况与最大节点位移）；\n"
            "   - **Top-K 最不利构件表**（按轴力 `P`、剪力 `V2`、弯矩 `M3` 排序）。\n"
            "3. **结构化报告**：全部以清晰的 Markdown 表格呈现关键指标与潜在风险提示，不执行任何改模工具。"
        ),
    ),
    EngineeringSkill(
        skill_id="zonal_beam_layout_and_dxf",
        name="分区调梁、批量次梁与底图建模",
        level="L2",
        description=(
            "针对指定柱网/截面区域（如“600x25钢柱区域”），自动定位平面范围并批量修改主梁截面、"
            "布置等分次梁及处理 DXF/PDF 底图直接成模（不依赖 Rhino 或既有 Area 单元）。"
        ),
        triggers=(
            "区域",
            "主梁",
            "次梁",
            "道次梁",
            "等分",
            "钢柱区",
            "钢柱区域",
            "批量布梁",
            "底图建模",
            "dxf",
        ),
        do_not_trigger=("什么是", "原理", "为什么"),
        requires_tools=(
            "get_model_summary",
            "query_members",
            "edit_member_section",
            "layout2d_infill_secondary_beams",
            "underlay_query_entities",
        ),
        side_effects=("修改既有主梁截面规格", "新增两铰次梁并在交叉处自动打断主梁"),
        instructions=(
            "执行分区主次梁调整或 DXF/PDF 底图直接建模：\n"
            "1. **自动分区定位（禁止反问坐标）**：调用 `get_model_summary` 查看 "
            "`story_zs_m`、`sections` 与 `section_bboxes_xy`；若用户提及柱截面（如 `600x25`），"
            "再调 `query_members(section_contains='600x25', role='column')` 精确得到目标区格的 "
            "`x_range` / `y_range` 与楼面标高 `story_z_m`。\n"
            "2. **主梁截面批量切换**：分别用 `query_members(role='beam', orientation='X', "
            "x_range=..., y_range=...)` 与 `orientation='Y'` 选出目标区 X/Y 向主梁，直接传入简写"
            "（如 `HN1100`、`HN800`）调 `edit_member_section`（工具自动匹配或补全 GB 4 参数截面）。\n"
            "3. **无 Area 也可直接布次梁**：即使 `areas == 0`，也直接调用 "
            "`layout2d_infill_secondary_beams(x_range=..., y_range=..., "
            "y_beam_count=..., section_spec=..., story_z_m=...)`，自动识别封闭柱跨并生成"
            "顶平齐(`cardinal_point=8`)、两端铰接的次梁，不要向用户索要 `area_id` 或区格坐标。\n"
            "4. **DXF/PDF 底图直建**：使用 `underlay_query_entities`、`underlay_detect_grids`、"
            "`underlay_detect_columns_walls`、`layout2d_draw_elements` 及 `run_modeling_script` "
            "直接成模；最后调用 `validate_usm` 校验并以 3~5 列精简表汇报改动明细。"
        ),
    ),
)


class SkillRouter:
    """Deterministic keyword-and-guard router for selecting an EngineeringSkill."""

    def __init__(self, skills: Sequence[EngineeringSkill] | None = None) -> None:
        self._skills: list[EngineeringSkill] = list(skills) if skills is not None else list(BUILTIN_SKILLS)

    def list_skills(self) -> list[EngineeringSkill]:
        """Return all registered skills in registration order."""
        return list(self._skills)

    def get(self, skill_id: str) -> EngineeringSkill | None:
        """Look up a skill by ``skill_id``."""
        for skill in self._skills:
            if skill.skill_id == skill_id:
                return skill
        return None

    def match(self, user_text: str) -> EngineeringSkill | None:
        """Select the highest-scoring skill for ``user_text``, respecting ``do_not_trigger`` guards."""
        if not user_text or not user_text.strip():
            return None

        text_lower = user_text.lower()
        best_skill: EngineeringSkill | None = None
        best_score = 0.0

        for skill in self._skills:
            if any(term.lower() in text_lower for term in skill.do_not_trigger if term):
                continue

            hits = [trig for trig in skill.triggers if trig and trig.lower() in text_lower]
            if not hits:
                continue

            # Base score = number of matched triggers; +1 bonus for multi-trigger specificity;
            # small tie-breaker favoring longer/more specific trigger phrases.
            score = float(len(hits))
            if len(hits) > 1:
                score += 1.0
            score += sum(len(trig) for trig in hits) * 0.01

            if score > best_score:
                best_score = score
                best_skill = skill

        return best_skill if best_score > 0.0 else None


__all__ = [
    "BUILTIN_SKILLS",
    "EngineeringSkill",
    "SkillLevel",
    "SkillRouter",
]
