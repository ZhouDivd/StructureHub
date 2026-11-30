"""Chinese Markdown (.md) structural engineering calculation book generator."""

from __future__ import annotations

import os
from collections import Counter
from pathlib import Path
from typing import Any

from structai.abaqus.jgj7 import Jgj7ComparisonReport
from structai.codes.models import (
    CheckStatus,
    CodeCheckReport,
    RcMemberCheck,
    SteelMemberCheck,
    StructureSystem,
)
from structai.run_manifest import RunManifest, manifest_markdown_lines
from structai.usm import UsmModel
from structai.yjk.out_parser import YjkParsedResults

TOP_MEMBER_LIMIT = 30

SYSTEM_LABELS_ZH: dict[StructureSystem, str] = {
    StructureSystem.RC_FRAME: "钢筋混凝土框架结构",
    StructureSystem.RC_WALL_FRAME: "钢筋混凝土框架-剪力墙结构",
    StructureSystem.RC_SHEAR_WALL: "钢筋混凝土剪力墙结构",
    StructureSystem.STEEL_FRAME: "钢框架结构",
    StructureSystem.SPACE_GRID: "空间网格（网架/网壳）结构",
}

MATERIAL_TYPE_LABELS_ZH: dict[str, str] = {
    "concrete": "混凝土",
    "steel": "钢材",
    "other": "其他",
}

SECTION_SHAPE_LABELS_ZH: dict[str, str] = {
    "rect": "矩形",
    "i_section": "工字形/H型",
    "pipe": "圆管",
    "box": "箱形/方管",
    "slab": "楼板",
    "wall": "剪力墙",
    "user": "自定义",
}

ROLE_LABELS_ZH: dict[str, str] = {
    "column": "柱",
    "beam": "梁",
    "brace": "支撑",
    "truss": "桁架/网架杆件",
    "other": "其他",
}

LOAD_TYPE_LABELS_ZH: dict[str, str] = {
    "dead": "恒荷载",
    "live": "活荷载",
    "wind": "风荷载",
    "seismic": "地震作用",
    "other": "其他",
}

IMAGE_CAPTIONS_ZH: dict[str, str] = {
    "multiview": "结构三维多视图（等轴测 / 平面 / 正立面 / 侧立面）",
    "deformed": "结构位移变形图",
    "force_diagram": "结构内力分布图",
    "utilization": "构件应力比/控制比云图",
    "modal": "结构振型图",
}

DEFLECTION_KEY_LABELS_ZH: dict[str, str] = {
    "case_name": "控制工况",
    "max_deflection_mm": "最大竖向挠度 (mm)",
    "span_m": "计算跨度 (m)",
    "span_mm": "计算跨度 (mm)",
    "limit_ratio": "挠度限值比例 (L/n)",
    "limit_denominator": "挠度限值分母",
    "limit_mm": "规范允许挠度限值 (mm)",
    "utilization": "挠度利用比",
    "status": "校核结论",
}


def resolve_report_title(
    model: UsmModel,
    code_report: CodeCheckReport,
    title: str = "",
) -> str:
    """Resolve the display title for a structural calculation book."""
    if title.strip():
        return title.strip()
    project = (code_report.project or model.meta.project or "未命名工程").strip()
    return f"{project} 结构设计计算书"


def format_system_label(system: StructureSystem) -> str:
    """Format a StructureSystem enum as Chinese description plus code identifier."""
    zh = SYSTEM_LABELS_ZH.get(system, system.value)
    return f"{zh} ({system.value})"


def format_section_dims(dims: dict[str, float]) -> str:
    """Format USM section dimensions (stored in meters) in millimeters."""
    if not dims:
        return "—"
    parts = [f"{k}={v * 1000.0:.1f} mm" for k, v in dims.items()]
    return ", ".join(parts)


def format_load_factors(factors: dict[str, float]) -> str:
    """Format load combination pattern factors cleanly."""
    if not factors:
        return "—"
    return " + ".join(f"{factor:g}×{pattern}" for pattern, factor in factors.items())


def status_counts(statuses: list[CheckStatus]) -> tuple[int, int, int]:
    """Return ``(pass_count, warn_count, fail_count)`` for a list of check statuses."""
    counts = Counter(statuses)
    return (
        counts.get(CheckStatus.PASS, 0),
        counts.get(CheckStatus.WARN, 0),
        counts.get(CheckStatus.FAIL, 0),
    )


def top_steel_checks(
    checks: list[SteelMemberCheck],
    limit: int = TOP_MEMBER_LIMIT,
) -> list[SteelMemberCheck]:
    """Return top ``limit`` steel checks sorted descending by ``governing_ratio``."""
    return sorted(checks, key=lambda c: c.governing_ratio, reverse=True)[:limit]


def top_rc_checks(
    checks: list[RcMemberCheck],
    limit: int = TOP_MEMBER_LIMIT,
) -> list[RcMemberCheck]:
    """Return top ``limit`` RC checks sorted descending by ``governing_ratio``."""
    return sorted(checks, key=lambda c: c.governing_ratio, reverse=True)[:limit]


def normalize_reaction_row(case_name: str, values: dict[str, float]) -> dict[str, Any]:
    """Extract case-insensitive base reaction components in kN and kN*m."""
    lowered = {k.lower(): float(v) for k, v in values.items()}
    return {
        "case": case_name,
        "fx": lowered.get("fx", 0.0),
        "fy": lowered.get("fy", 0.0),
        "fz": lowered.get("fz", 0.0),
        "mx": lowered.get("mx", 0.0),
        "my": lowered.get("my", 0.0),
        "mz": lowered.get("mz", 0.0),
    }


def relative_image_path(image_path: str | Path, report_path: Path) -> str:
    """Compute a POSIX relative path from ``report_path.parent`` to ``image_path``."""
    img = Path(image_path)
    try:
        rel = os.path.relpath(img.resolve(), start=report_path.resolve().parent)
        return Path(rel).as_posix()
    except ValueError:
        return img.as_posix()


def image_caption(key: str) -> str:
    """Return a readable Chinese caption for a figure key."""
    if key in IMAGE_CAPTIONS_ZH:
        return IMAGE_CAPTIONS_ZH[key]
    cleaned = key.replace("_", " ").strip()
    return f"计算分析附图（{cleaned}）" if cleaned else "计算分析附图"


def _md_escape(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def _render_overview_section(model: UsmModel, code_report: CodeCheckReport) -> list[str]:
    support_count = sum(1 for node in model.nodes if any(node.restraint))
    lines: list[str] = [
        "## 1. 工程概况与模型统计",
        "",
        "### 1.1 模型几何与单元统计",
        "",
        "| 统计项 | 数值 / 内容 | 备注 |",
        "| :--- | :--- | :--- |",
        f"| 节点总数 | {len(model.nodes)} | 其中带支座约束节点 {support_count} 个 |",
        f"| 杆件单元总数 | {len(model.members)} | 含柱、梁、支撑、桁架/网架杆件 |",
        f"| 面单元总数 | {len(model.areas)} | 楼板、剪力墙、膜单元 |",
        f"| 材料定义数量 | {len(model.materials)} | 单位制 `{model.meta.units}` |",
        f"| 截面定义数量 | {len(model.sections)} | — |",
        f"| 基本荷载工况数 | {len(model.load_patterns)} | — |",
        f"| 荷载组合数 | {len(model.combinations)} | — |",
        "",
        "### 1.2 材料清单",
        "",
    ]

    if model.materials:
        lines.extend(
            [
                "| 材料 ID | 类型 | 牌号 | 弹性模量 E (MPa) | 泊松比 ν | 重度 (kN/m³) | "
                "fy (MPa) | fc (MPa) |",
                "| :--- | :---: | :--- | ---: | ---: | ---: | ---: | ---: |",
            ]
        )
        for mat in model.materials:
            mat_type = MATERIAL_TYPE_LABELS_ZH.get(mat.type, mat.type)
            fy_str = f"{mat.fy / 1000.0:.1f}" if mat.fy is not None else "—"
            fc_str = f"{mat.fc / 1000.0:.1f}" if mat.fc is not None else "—"
            lines.append(
                f"| `{_md_escape(mat.id)}` | {mat_type} | {_md_escape(mat.grade)} | "
                f"{mat.e / 1000.0:,.0f} | {mat.nu:.2f} | {mat.density:.1f} | "
                f"{fy_str} | {fc_str} |"
            )
    else:
        lines.append("无材料定义。")

    lines.extend(["", "### 1.3 截面清单", ""])
    if model.sections:
        lines.extend(
            [
                "| 截面 ID | 截面形式 | 关联材料 | 几何尺寸 |",
                "| :--- | :---: | :--- | :--- |",
            ]
        )
        for sec in model.sections:
            shape_zh = SECTION_SHAPE_LABELS_ZH.get(sec.shape, sec.shape)
            dims_str = format_section_dims(sec.dims)
            lines.append(
                f"| `{_md_escape(sec.id)}` | {shape_zh} | "
                f"`{_md_escape(sec.material_id)}` | {_md_escape(dims_str)} |"
            )
    else:
        lines.append("无截面定义。")

    lines.extend(["", "### 1.4 荷载工况与组合系数表", ""])
    if model.load_patterns:
        lines.extend(
            [
                "#### 基本荷载工况",
                "",
                "| 工况 ID | 荷载类型 | 自重乘数 |",
                "| :--- | :---: | ---: |",
            ]
        )
        for lp in model.load_patterns:
            lp_type = LOAD_TYPE_LABELS_ZH.get(lp.type, lp.type)
            lines.append(f"| `{_md_escape(lp.id)}` | {lp_type} | {lp.self_weight_factor:.2f} |")
        lines.append("")
    else:
        lines.extend(["无基本荷载工况定义。", ""])

    if model.combinations:
        lines.extend(
            [
                "#### 荷载组合",
                "",
                "| 组合 ID | 规范/分类 | 包络组合 | 组合表达式 |",
                "| :--- | :---: | :---: | :--- |",
            ]
        )
        for combo in model.combinations:
            code_str = _md_escape(combo.code) if combo.code else "—"
            env_str = "是" if combo.is_envelope else "否"
            expr = _md_escape(format_load_factors(combo.factors))
            lines.append(f"| `{_md_escape(combo.id)}` | {code_str} | {env_str} | {expr} |")
    else:
        lines.append("无荷载组合定义。")

    return lines


def _render_global_section(model: UsmModel, code_report: CodeCheckReport) -> list[str]:
    gs = code_report.global_summary
    lines: list[str] = [
        "## 2. 整体计算指标校核（GB 50011 / JGJ 3 / JGJ 7）",
        "",
        f"- **整体校核总评**: **{gs.overall_status.value}**",
        f"- **最大层间位移角利用比**: `{gs.max_drift_utilization:.3f}`",
        f"- **最大扭转位移比**: `{gs.max_disp_ratio:.3f}`",
        "",
        "### 2.1 结构基本周期与周期比（Tt / T1）",
        "",
    ]

    if gs.period_check is not None:
        pc = gs.period_check
        lines.extend(
            [
                "| T1 (s) | T2 (s) | T3 (s) | 周期比 Tt/T1 | 规范限值 | 校核结论 |",
                "| ---: | ---: | ---: | ---: | ---: | :---: |",
                f"| {pc.t1_s:.4f} | {pc.t2_s:.4f} | {pc.t3_s:.4f} | "
                f"{pc.tt_over_t1:.3f} | ≤ {pc.limit_ratio:.2f} | **{pc.status.value}** |",
            ]
        )
    else:
        lines.append("未提供结构周期比校核数据。")

    if model.results is not None and model.results.modal:
        lines.extend(
            [
                "",
                "| 振型阶次 | 周期 T (s) | 频率 f (Hz) |",
                "| ---: | ---: | ---: |",
            ]
        )
        for m in model.results.modal[:12]:
            lines.append(f"| {m.mode} | {m.period_s:.4f} | {m.frequency_hz:.3f} |")

    lines.extend(["", "### 2.2 基底反力汇总", ""])
    if gs.base_reactions_summary:
        lines.extend(
            [
                "| 工况 / 组合 | Fx (kN) | Fy (kN) | Fz (kN) | Mx (kN·m) | My (kN·m) | Mz (kN·m) |",
                "| :--- | ---: | ---: | ---: | ---: | ---: | ---: |",
            ]
        )
        for case_name, vals in gs.base_reactions_summary.items():
            row = normalize_reaction_row(case_name, vals)
            lines.append(
                f"| `{_md_escape(row['case'])}` | {row['fx']:.2f} | {row['fy']:.2f} | "
                f"{row['fz']:.2f} | {row['mx']:.2f} | {row['my']:.2f} | {row['mz']:.2f} |"
            )
    else:
        lines.append("无基底反力汇总数据。")

    lines.extend(["", "### 2.3 弹性层间位移角校核", ""])
    if gs.drift_checks:
        lines.extend(
            [
                "| 楼层 | 方向 | 工况 | 最大层间位移角 | 规范限值 | 利用比 | 结论 |",
                "| :--- | :---: | :--- | ---: | ---: | ---: | :---: |",
            ]
        )
        for dc in gs.drift_checks:
            lines.append(
                f"| {_md_escape(dc.story)} | {_md_escape(dc.direction)} | "
                f"`{_md_escape(dc.case_name)}` | 1/{dc.drift_denominator:.0f} ({dc.max_drift:.6f}) | "
                f"1/{dc.limit_denominator:.0f} | {dc.utilization:.3f} | **{dc.status.value}** |"
            )
    else:
        lines.append(
            "本模型为空间结构体系，无楼层概念，不适用弹性层间位移角校核（改按 JGJ 7 竖向挠度限值控制）。"
            if gs.structure_system == StructureSystem.SPACE_GRID
            else "无层间位移角校核数据。"
        )

    lines.extend(["", "### 2.4 扭转位移比校核（GB 50011 第 3.4.3 条）", ""])
    if gs.disp_ratio_checks:
        lines.extend(
            [
                "| 楼层 | 方向 | 工况 | 最大位移 (mm) | 平均位移 (mm) | 位移比 | 限值 | 结论 |",
                "| :--- | :---: | :--- | ---: | ---: | ---: | ---: | :---: |",
            ]
        )
        for dr in gs.disp_ratio_checks:
            lines.append(
                f"| {_md_escape(dr.story)} | {_md_escape(dr.direction)} | "
                f"`{_md_escape(dr.case_name)}` | {dr.max_disp_mm:.2f} | {dr.avg_disp_mm:.2f} | "
                f"{dr.disp_ratio:.3f} | ≤ {dr.limit_ratio:.2f} | **{dr.status.value}** |"
            )
    else:
        lines.append(
            "本模型为空间结构体系，无楼层概念，不适用楼层扭转位移比校核。"
            if gs.structure_system == StructureSystem.SPACE_GRID
            else "无扭转位移比校核数据。"
        )

    lines.extend(["", "### 2.5 网架/空间结构竖向挠度校核（JGJ 7）", ""])
    if gs.deflection_check_mm is not None:
        lines.extend(["| 指标名称 | 校核数值 |", "| :--- | :--- |"])
        for k, v in gs.deflection_check_mm.items():
            label = DEFLECTION_KEY_LABELS_ZH.get(k, k)
            val_str = f"{v:.3f}" if isinstance(v, float) else str(v)
            lines.append(f"| {_md_escape(label)} | {_md_escape(val_str)} |")
    else:
        lines.append("当前结构体系无网架竖向挠度专项校核记录。")

    return lines


def yjk_summary_rows(yjk_results: YjkParsedResults) -> list[list[str]]:
    """Build key YJK text calculation-book summary rows for Markdown and Word."""
    rows = [
        ["混凝土容重 (kN/m³)", f"{yjk_results.concrete_unit_weight_kn_m3:.2f}"],
        [
            "恒载 / 活载 / 总质量 (t)",
            f"{yjk_results.dead_mass_t:.2f} / {yjk_results.live_mass_t:.2f} / "
            f"{yjk_results.total_mass_t:.2f}",
        ],
        [
            "振型参与质量系数 X / Y (%)",
            f"{yjk_results.modal_mass_x_pct:.2f}% / {yjk_results.modal_mass_y_pct:.2f}%",
        ],
        ["第一扭转/平动周期比 Tt/T1", f"{yjk_results.torsion_period_ratio:.3f}"],
    ]
    if yjk_results.min_shear_weight_x_pct > 0.0 or yjk_results.min_shear_weight_y_pct > 0.0:
        lim = (
            f"（规范限值 ≥ {yjk_results.shear_weight_limit_pct:.2f}%）"
            if yjk_results.shear_weight_limit_pct > 0
            else ""
        )
        rows.append([
            f"最小楼层剪重比 X / Y{lim}",
            f"{yjk_results.min_shear_weight_x_pct:.3f}% / {yjk_results.min_shear_weight_y_pct:.3f}%",
        ])
    if yjk_results.min_stiffness_ratio_x > 0.0 or yjk_results.min_stiffness_ratio_y > 0.0:
        rows.append([
            "最小楼层侧移刚度比 X / Y",
            f"{yjk_results.min_stiffness_ratio_x:.4f} / {yjk_results.min_stiffness_ratio_y:.4f}",
        ])
    if yjk_results.min_stiff_weight_seismic_x > 0.0 or yjk_results.min_stiff_weight_wind_x > 0.0:
        rows.append([
            "最小刚重比（地震 X/Y | 风载 X/Y）",
            f"{yjk_results.min_stiff_weight_seismic_x:.2f} / {yjk_results.min_stiff_weight_seismic_y:.2f} | "
            f"{yjk_results.min_stiff_weight_wind_x:.2f} / {yjk_results.min_stiff_weight_wind_y:.2f}",
        ])
    return rows


def _render_yjk_calc_section(yjk_results: YjkParsedResults | None) -> list[str]:
    if yjk_results is None:
        return []
    lines: list[str] = [
        "",
        "### 2.6 YJK 文本计算书专项指标汇总（`wmass.out` / `wzq.out`）",
        "",
        "| 校核指标 | 计算结果 |",
        "| :--- | :--- |",
    ]
    for k, v in yjk_summary_rows(yjk_results):
        lines.append(f"| {_md_escape(k)} | {_md_escape(v)} |")

    if yjk_results.floor_calc_rows:
        lines.extend([
            "",
            "| 楼层 | 质量 (t) | 偏心率 Eex/Eey | 刚度比 Ratx/Raty | 地震剪力 Vx/Vy (kN) "
            "| 剪重比 X/Y (%) | 地震刚重比 X/Y | 抗剪承载力比 X/Y |",
            "| :---: | ---: | :---: | :---: | :---: | :---: | :---: | :---: |",
        ])
        for r in yjk_results.floor_calc_rows:
            lines.append(
                f"| {r.floor_no}F | {r.mass_t:.2f} | {r.eex:.4f}/{r.eey:.4f} | "
                f"{r.ratx:.3f}/{r.raty:.3f} | {r.seismic_vx_kn:.2f}/{r.seismic_vy_kn:.2f} | "
                f"{r.shear_weight_x_pct:.3f}/{r.shear_weight_y_pct:.3f} | "
                f"{r.stiff_weight_seismic_x:.1f}/{r.stiff_weight_seismic_y:.1f} | "
                f"{r.shear_cap_ratio_x:.2f}/{r.shear_cap_ratio_y:.2f} |"
            )

    if yjk_results.overturning_checks:
        lines.extend([
            "",
            "| 整体抗倾覆工况 | 抗倾覆力矩 Mr (kN·m) | 倾覆力矩 Mov (kN·m) | 比值 Mr/Mov | 零应力区 (%) |",
            "| :--- | ---: | ---: | ---: | ---: |",
        ])
        for o in yjk_results.overturning_checks:
            lines.append(
                f"| {_md_escape(o.case_label)} | {o.mr_knm:.1f} | {o.mov_knm:.1f} "
                f"| {o.ratio:.2f} | {o.zero_stress_pct:.2f} |"
            )
    return lines


def _render_member_checks_section(code_report: CodeCheckReport) -> list[str]:
    lines: list[str] = ["## 3. 构件规范校核明细", ""]

    steel_all = code_report.steel_checks
    s_pass, s_warn, s_fail = status_counts([c.status for c in steel_all])
    steel_top = top_steel_checks(steel_all, TOP_MEMBER_LIMIT)

    lines.append("### 3.1 钢构件 GB 50017-2017 校核（按控制比降序 Top 30）")
    lines.append("")
    if steel_all:
        lines.append(
            f"共校核钢构件 **{len(steel_all)}** 根（PASS: {s_pass}，WARN: {s_warn}，FAIL: {s_fail}），"
            f"下表列出最不利前 **{len(steel_top)}** 根构件："
        )
        lines.extend(
            [
                "",
                "| 序号 | 构件 ID | 类型 | 截面 | 牌号 | 控制工况 | 长细比 λmax/[λ] | "
                "稳定系数 φmin | 强度比 | 稳定比 | 控制比 | 结论 |",
                "| ---: | :--- | :---: | :--- | :---: | :--- | ---: | ---: | ---: | ---: | ---: | :---: |",
            ]
        )
        for idx, c in enumerate(steel_top, start=1):
            role_zh = ROLE_LABELS_ZH.get(c.role, c.role)
            lines.append(
                f"| {idx} | `{_md_escape(c.member_id)}` | {role_zh} | "
                f"`{_md_escape(c.section_id)}` | {_md_escape(c.material_grade)} | "
                f"`{_md_escape(c.governing_case)}` | {c.lambda_max:.1f}/{c.lambda_limit:.0f} | "
                f"{c.phi_min:.3f} | {c.strength_ratio:.3f} | {c.stability_ratio:.3f} | "
                f"**{c.governing_ratio:.3f}** | **{c.status.value}** |"
            )
    else:
        lines.append("无钢构件校核数据。")

    lines.append("")

    rc_all = code_report.rc_checks
    r_pass, r_warn, r_fail = status_counts([c.status for c in rc_all])
    rc_top = top_rc_checks(rc_all, TOP_MEMBER_LIMIT)

    lines.append("### 3.2 混凝土构件 GB 50010 / GB 50011 校核（按控制比降序 Top 30）")
    lines.append("")
    if rc_all:
        lines.append(
            f"共校核混凝土构件 **{len(rc_all)}** 根（PASS: {r_pass}，WARN: {r_warn}，FAIL: {r_fail}），"
            f"下表列出最不利前 **{len(rc_top)}** 根构件："
        )
        lines.extend(
            [
                "",
                "| 序号 | 构件 ID | 类型 | 截面 | 材料 | 控制工况 | 轴压比 μ/[μ] | "
                "配筋 As (mm²) / 配筋率 | 抗剪比 | 控制比 | 结论 |",
                "| ---: | :--- | :---: | :--- | :---: | :--- | ---: | ---: | ---: | ---: | :---: |",
            ]
        )
        for idx, c in enumerate(rc_top, start=1):
            role_zh = ROLE_LABELS_ZH.get(c.role, c.role)
            lines.append(
                f"| {idx} | `{_md_escape(c.member_id)}` | {role_zh} | "
                f"`{_md_escape(c.section_id)}` | {_md_escape(c.material_grade)} | "
                f"`{_md_escape(c.governing_case)}` | {c.axial_compression_ratio:.3f}/{c.axial_limit:.2f} | "
                f"{c.as_req_mm2:.0f} ({c.as_ratio_pct:.2f}%) | {c.shear_ratio:.3f} | "
                f"**{c.governing_ratio:.3f}** | **{c.status.value}** |"
            )
    else:
        lines.append("无混凝土构件校核数据。")

    return lines


def _render_exceedances_section(code_report: CodeCheckReport) -> list[str]:
    lines: list[str] = ["## 4. 超限与预警清单（Exceedances）", ""]
    if not code_report.exceedances:
        lines.append("全部通过，无超限项。")
        return lines

    lines.append(f"共检测到 **{len(code_report.exceedances)}** 项超限或预警记录：")
    lines.append("")
    for idx, item in enumerate(code_report.exceedances, start=1):
        lines.append(f"{idx}. {item}")
    return lines


def _render_jgj7_section(jgj7_report: Jgj7ComparisonReport | None) -> list[str]:
    lines: list[str] = ["## 5. 关键节点 Abaqus 精细有限元与 JGJ 7 规范对比", ""]
    if jgj7_report is None:
        lines.append("未传入关键节点 Abaqus 精细有限元与 JGJ 7 对比结果。")
        return lines

    rib_text = "带加劲肋" if jgj7_report.has_rib else "无加劲肋"
    conv_text = "已收敛" if jgj7_report.converged else "未收敛"
    sphere_spec = f"WS{jgj7_report.sphere_d_mm:.0f}×{jgj7_report.sphere_t_mm:.0f}"
    lines.extend(
        [
            "| 校核参数 | 数值 / 结果 |",
            "| :--- | :--- |",
            f"| 关键节点 ID | `{_md_escape(jgj7_report.node_id)}` |",
            f"| 控制工况 | `{_md_escape(jgj7_report.case_name)}` |",
            f"| 焊接空心球规格 | `{sphere_spec}`（{rib_text}） |",
            f"| 钢材屈服强度 fy | {jgj7_report.material_fy_mpa:.1f} MPa |",
            f"| JGJ 7 控制杆件 | `{_md_escape(jgj7_report.controlling_member_id)}` |",
            f"| JGJ 7 最大承载力利用比 | **{jgj7_report.max_jgj7_utilization:.3f}** |",
            f"| Abaqus 峰值 Mises 应力 | {jgj7_report.abaqus_max_mises_mpa:.2f} MPa |",
            f"| Abaqus 应力比 (Mises / fy) | **{jgj7_report.abaqus_stress_ratio:.3f}** |",
            f"| Abaqus 最大等效塑性应变 PEEQ | {jgj7_report.abaqus_max_peeq:.6f} |",
            f"| Abaqus 最大相对位移 | {jgj7_report.abaqus_max_disp_mm:.3f} mm（{conv_text}） |",
            "",
        ]
    )

    if jgj7_report.stub_checks:
        lines.extend(
            [
                "### 5.1 汇交杆件 JGJ 7-2010 承载力分项对比",
                "",
                "| 杆件 ID | 截面 | 管外径 d (mm) | 轴力 N (kN) | 受力状态 | "
                "JGJ 7 承载力 (kN) | 利用比 | 构造检查 |",
                "| :--- | :--- | ---: | ---: | :---: | ---: | ---: | :---: |",
            ]
        )
        for stub in jgj7_report.stub_checks:
            sense_zh = "受压" if stub.load_sense == "compression" else "受拉"
            geom_status = "PASS" if stub.geometry_ok else "WARN"
            lines.append(
                f"| `{_md_escape(stub.member_id)}` | `{_md_escape(stub.section_id)}` | "
                f"{stub.pipe_od_mm:.1f} | {stub.axial_force_kn:.2f} | {sense_zh} | "
                f"{stub.capacity_kn:.2f} | {stub.jgj7_utilization:.3f} | **{geom_status}** |"
            )

    if jgj7_report.geometry_warnings:
        lines.extend(["", "### 5.2 节点构造提示", ""])
        for warn in jgj7_report.geometry_warnings:
            lines.append(f"- {warn}")

    return lines


def _render_figures_section(
    image_paths: dict[str, str | Path] | None,
    report_path: Path,
) -> list[str]:
    lines: list[str] = ["## 6. 后处理附图", ""]
    if not image_paths:
        lines.append("无后处理附图。")
        return lines

    for idx, (key, raw_path) in enumerate(image_paths.items(), start=1):
        rel = relative_image_path(raw_path, report_path)
        caption = image_caption(key)
        lines.extend(
            [
                f"### 图 {idx} {caption}",
                "",
                f"![{caption}]({rel})",
                "",
            ]
        )
    return lines


def build_markdown_report(
    model: UsmModel,
    code_report: CodeCheckReport,
    output_path: str | Path,
    *,
    image_paths: dict[str, str | Path] | None = None,
    jgj7_report: Jgj7ComparisonReport | None = None,
    title: str = "",
    run_manifest: RunManifest | None = None,
    yjk_results: YjkParsedResults | None = None,
) -> Path:
    """Generate a Chinese Markdown (.md) structural engineering calculation book."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    resolved_title = resolve_report_title(model, code_report, title)
    project_name = code_report.project or model.meta.project
    gov_cases = ", ".join(code_report.governing_cases) if code_report.governing_cases else "—"

    lines: list[str] = [
        f"# {resolved_title}",
        "",
        f"- **项目名称**: {project_name}",
        f"- **结构体系**: {format_system_label(code_report.structure_system)}",
        f"- **计算单位制**: `{model.meta.units}`（力 kN / 弯矩 kN·m / 长度 m / 应力 kPa）",
        f"- **控制荷载工况**: {gov_cases}",
        f"- **校核总结论**: **{code_report.overall_status.value}**"
        f"（超限/预警项 {len(code_report.exceedances)} 项）",
        "",
    ]

    lines.extend(_render_overview_section(model, code_report))
    lines.append("")
    lines.extend(_render_global_section(model, code_report))
    lines.extend(_render_yjk_calc_section(yjk_results))
    lines.append("")
    lines.extend(_render_member_checks_section(code_report))
    lines.append("")
    lines.extend(_render_exceedances_section(code_report))
    lines.append("")
    lines.extend(_render_jgj7_section(jgj7_report))
    lines.append("")
    lines.extend(_render_figures_section(image_paths, out))
    if run_manifest is not None:
        lines.append("")
        lines.extend(manifest_markdown_lines(run_manifest))

    out.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    return out


__all__ = [
    "DEFLECTION_KEY_LABELS_ZH",
    "IMAGE_CAPTIONS_ZH",
    "LOAD_TYPE_LABELS_ZH",
    "MATERIAL_TYPE_LABELS_ZH",
    "ROLE_LABELS_ZH",
    "SECTION_SHAPE_LABELS_ZH",
    "SYSTEM_LABELS_ZH",
    "TOP_MEMBER_LIMIT",
    "build_markdown_report",
    "format_load_factors",
    "format_section_dims",
    "format_system_label",
    "image_caption",
    "normalize_reaction_row",
    "relative_image_path",
    "resolve_report_title",
    "status_counts",
    "top_rc_checks",
    "top_steel_checks",
]
