"""Chinese Word (.docx) structural engineering calculation book generator."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from docx import Document
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Inches, Pt, RGBColor

from structai.abaqus.jgj7 import Jgj7ComparisonReport
from structai.codes.models import CheckStatus, CodeCheckReport, StructureSystem
from structai.report.markdown_report import (
    DEFLECTION_KEY_LABELS_ZH,
    LOAD_TYPE_LABELS_ZH,
    MATERIAL_TYPE_LABELS_ZH,
    ROLE_LABELS_ZH,
    SECTION_SHAPE_LABELS_ZH,
    TOP_MEMBER_LIMIT,
    format_load_factors,
    format_section_dims,
    format_system_label,
    image_caption,
    normalize_reaction_row,
    resolve_report_title,
    status_counts,
    top_rc_checks,
    top_steel_checks,
    yjk_summary_rows,
)
from structai.run_manifest import RunManifest, manifest_table_rows
from structai.usm import UsmModel
from structai.yjk.out_parser import YjkParsedResults

_FONT_NAME = "微软雅黑"
_NAVY_HEX = "1e3a5f"
_STRIPE_HEX = "f8fafc"
_TEXT_DARK = RGBColor(0x0F, 0x17, 0x2A)
_TEXT_MUTED = RGBColor(0x47, 0x55, 0x69)
_WHITE = RGBColor(0xFF, 0xFF, 0xFF)
_NAVY_RGB = RGBColor(0x1E, 0x3A, 0x5F)

_STATUS_STYLES: dict[str, tuple[str, RGBColor]] = {
    "PASS": ("dcfce7", RGBColor(0x16, 0x65, 0x34)),
    "WARN": ("fef3c7", RGBColor(0x92, 0x40, 0x0E)),
    "FAIL": ("fee2e2", RGBColor(0x99, 0x1B, 0x1B)),
}


def _apply_east_asia_font(oxml_element: Any, font_name: str = _FONT_NAME) -> None:
    """Attach explicit w:eastAsia font attributes compatible with python-docx 1.2 + lxml 6."""
    r_pr = oxml_element.get_or_add_rPr()
    r_fonts = r_pr.find(qn("w:rFonts"))
    if r_fonts is None:
        r_fonts = OxmlElement("w:rFonts")
        r_pr.insert(0, r_fonts)
    for attr in ("w:ascii", "w:hAnsi", "w:eastAsia", "w:cs"):
        r_fonts.set(qn(attr), font_name)


def _configure_style(
    doc: Document,
    style_name: str,
    *,
    size_pt: float,
    bold: bool = False,
    color: RGBColor = _TEXT_DARK,
    space_before_pt: float = 0.0,
    space_after_pt: float = 4.0,
) -> None:
    if style_name not in doc.styles:
        return
    style = doc.styles[style_name]
    style.font.name = _FONT_NAME
    style.font.size = Pt(size_pt)
    style.font.bold = bold
    style.font.color.rgb = color
    _apply_east_asia_font(style.element, _FONT_NAME)
    if hasattr(style, "paragraph_format"):
        style.paragraph_format.space_before = Pt(space_before_pt)
        style.paragraph_format.space_after = Pt(space_after_pt)


def _setup_document_styles(doc: Document) -> None:
    for section in doc.sections:
        section.top_margin = Inches(0.8)
        section.bottom_margin = Inches(0.8)
        section.left_margin = Inches(0.7)
        section.right_margin = Inches(0.7)

    _configure_style(doc, "Normal", size_pt=10.0, bold=False, color=_TEXT_DARK, space_after_pt=4.0)
    _configure_style(
        doc,
        "Heading 1",
        size_pt=14.0,
        bold=True,
        color=_NAVY_RGB,
        space_before_pt=12.0,
        space_after_pt=6.0,
    )
    _configure_style(
        doc,
        "Heading 2",
        size_pt=11.5,
        bold=True,
        color=_NAVY_RGB,
        space_before_pt=8.0,
        space_after_pt=4.0,
    )
    _configure_style(
        doc,
        "Heading 3",
        size_pt=10.5,
        bold=True,
        color=_TEXT_DARK,
        space_before_pt=6.0,
        space_after_pt=3.0,
    )


def _shade_cell(cell: Any, fill_hex: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    for existing in tc_pr.findall(qn("w:shd")):
        tc_pr.remove(existing)
    shd = parse_xml(f'<w:shd {nsdecls("w")} w:val="clear" w:color="auto" w:fill="{fill_hex}"/>')
    tc_pr.append(shd)


def _set_cell_margins(cell: Any, top: int = 60, bottom: int = 60, left: int = 90, right: int = 90) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    for existing in tc_pr.findall(qn("w:tcMar")):
        tc_pr.remove(existing)
    mar_xml = (
        f'<w:tcMar {nsdecls("w")}>'
        f'<w:top w:w="{top}" w:type="dxa"/>'
        f'<w:left w:w="{left}" w:type="dxa"/>'
        f'<w:bottom w:w="{bottom}" w:type="dxa"/>'
        f'<w:right w:w="{right}" w:type="dxa"/>'
        "</w:tcMar>"
    )
    tc_pr.append(parse_xml(mar_xml))


def _set_row_repeat_header(row: Any) -> None:
    tr_pr = row._tr.get_or_add_trPr()
    if tr_pr.find(qn("w:tblHeader")) is None:
        tr_pr.append(OxmlElement("w:tblHeader"))
    if tr_pr.find(qn("w:cantSplit")) is None:
        tr_pr.append(OxmlElement("w:cantSplit"))


def _set_cell_text(
    cell: Any,
    text: str,
    *,
    bold: bool = False,
    color: RGBColor = _TEXT_DARK,
    size_pt: float = 9.0,
    align: WD_ALIGN_PARAGRAPH = WD_ALIGN_PARAGRAPH.LEFT,
) -> None:
    cell.text = ""
    cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
    _set_cell_margins(cell)
    para = cell.paragraphs[0]
    para.alignment = align
    para.paragraph_format.space_before = Pt(0)
    para.paragraph_format.space_after = Pt(0)
    run = para.add_run(text)
    run.font.name = _FONT_NAME
    run.font.size = Pt(size_pt)
    run.font.bold = bold
    run.font.color.rgb = color
    _apply_east_asia_font(run._r, _FONT_NAME)


def _apply_status_cell(cell: Any, status_text: str, *, size_pt: float = 9.0) -> None:
    key = status_text.strip().upper()
    fill_hex, text_color = _STATUS_STYLES.get(key, ("f1f5f9", _TEXT_DARK))
    _shade_cell(cell, fill_hex)
    _set_cell_text(
        cell,
        key,
        bold=True,
        color=text_color,
        size_pt=size_pt,
        align=WD_ALIGN_PARAGRAPH.CENTER,
    )


def _add_styled_paragraph(
    doc: Document,
    text: str,
    *,
    bold: bool = False,
    color: RGBColor = _TEXT_DARK,
    size_pt: float = 10.0,
    align: WD_ALIGN_PARAGRAPH = WD_ALIGN_PARAGRAPH.LEFT,
    space_after_pt: float = 4.0,
) -> Any:
    para = doc.add_paragraph()
    para.alignment = align
    para.paragraph_format.space_before = Pt(0)
    para.paragraph_format.space_after = Pt(space_after_pt)
    run = para.add_run(text)
    run.font.name = _FONT_NAME
    run.font.size = Pt(size_pt)
    run.font.bold = bold
    run.font.color.rgb = color
    _apply_east_asia_font(run._r, _FONT_NAME)
    return para


def _add_styled_table(
    doc: Document,
    headers: list[str],
    rows: list[list[str]],
    *,
    font_size_pt: float = 8.5,
    right_align_cols: set[int] | None = None,
    center_align_cols: set[int] | None = None,
    status_cols: set[int] | None = None,
) -> Any:
    right_cols = right_align_cols or set()
    center_cols = center_align_cols or set()
    stat_cols = status_cols or set()

    table = doc.add_table(rows=1 + len(rows), cols=len(headers))
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = True

    hdr_row = table.rows[0]
    _set_row_repeat_header(hdr_row)
    for col_idx, header in enumerate(headers):
        cell = hdr_row.cells[col_idx]
        _shade_cell(cell, _NAVY_HEX)
        _set_cell_text(
            cell,
            header,
            bold=True,
            color=_WHITE,
            size_pt=font_size_pt,
            align=WD_ALIGN_PARAGRAPH.CENTER,
        )

    for row_idx, row_vals in enumerate(rows):
        row = table.rows[row_idx + 1]
        tr_pr = row._tr.get_or_add_trPr()
        if tr_pr.find(qn("w:cantSplit")) is None:
            tr_pr.append(OxmlElement("w:cantSplit"))
        stripe = row_idx % 2 == 1
        for col_idx, val in enumerate(row_vals):
            cell = row.cells[col_idx]
            if col_idx in stat_cols and val.strip().upper() in _STATUS_STYLES:
                _apply_status_cell(cell, val, size_pt=font_size_pt)
                continue
            if stripe:
                _shade_cell(cell, _STRIPE_HEX)
            align = WD_ALIGN_PARAGRAPH.LEFT
            if col_idx in right_cols:
                align = WD_ALIGN_PARAGRAPH.RIGHT
            elif col_idx in center_cols:
                align = WD_ALIGN_PARAGRAPH.CENTER
            _set_cell_text(cell, val, size_pt=font_size_pt, align=align)

    spacer = doc.add_paragraph()
    spacer.paragraph_format.space_before = Pt(0)
    spacer.paragraph_format.space_after = Pt(4)
    return table


def _add_title_banner(
    doc: Document,
    model: UsmModel,
    code_report: CodeCheckReport,
    resolved_title: str,
) -> None:
    banner = doc.add_table(rows=1, cols=1)
    banner.style = "Table Grid"
    banner.alignment = WD_TABLE_ALIGNMENT.CENTER
    cell = banner.cell(0, 0)
    _shade_cell(cell, _NAVY_HEX)
    _set_cell_margins(cell, top=160, bottom=160, left=180, right=180)
    para = cell.paragraphs[0]
    para.alignment = WD_ALIGN_PARAGRAPH.CENTER
    para.paragraph_format.space_before = Pt(0)
    para.paragraph_format.space_after = Pt(2)
    run = para.add_run(resolved_title)
    run.font.name = _FONT_NAME
    run.font.size = Pt(16.0)
    run.font.bold = True
    run.font.color.rgb = _WHITE
    _apply_east_asia_font(run._r, _FONT_NAME)

    sub = cell.add_paragraph()
    sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
    sub.paragraph_format.space_before = Pt(2)
    sub.paragraph_format.space_after = Pt(0)
    sub_run = sub.add_run("StructAI-Hub 中国结构规范自动校核计算书（GB 50017 / GB 50010 / GB 50011 / JGJ 7）")
    sub_run.font.name = _FONT_NAME
    sub_run.font.size = Pt(9.5)
    sub_run.font.color.rgb = RGBColor(0xE2, 0xE8, 0xF0)
    _apply_east_asia_font(sub_run._r, _FONT_NAME)

    doc.add_paragraph().paragraph_format.space_after = Pt(2)

    project_name = code_report.project or model.meta.project
    gov_cases = ", ".join(code_report.governing_cases) if code_report.governing_cases else "—"
    meta_rows = [
        ["项目名称", project_name, "结构体系", format_system_label(code_report.structure_system)],
        ["计算单位制", f"{model.meta.units} (kN-m-C)", "控制荷载工况", gov_cases],
        ["超限/预警项数", str(len(code_report.exceedances)), "校核总结论", code_report.overall_status.value],
    ]
    meta_table = doc.add_table(rows=len(meta_rows), cols=4)
    meta_table.style = "Table Grid"
    meta_table.alignment = WD_TABLE_ALIGNMENT.CENTER
    for r_idx, row_vals in enumerate(meta_rows):
        for c_idx, val in enumerate(row_vals):
            c = meta_table.rows[r_idx].cells[c_idx]
            if c_idx in (0, 2):
                _shade_cell(c, "eef2f6")
                _set_cell_text(c, val, bold=True, color=_NAVY_RGB, size_pt=9.0)
            elif r_idx == 2 and c_idx == 3:
                _apply_status_cell(c, val, size_pt=9.5)
            else:
                _set_cell_text(c, val, size_pt=9.0)

    doc.add_paragraph().paragraph_format.space_after = Pt(4)


def _add_overview_section(doc: Document, model: UsmModel) -> None:
    doc.add_heading("1. 工程概况与模型统计", level=1)
    support_count = sum(1 for node in model.nodes if any(node.restraint))

    doc.add_heading("1.1 模型几何与单元统计", level=2)
    _add_styled_table(
        doc,
        ["统计项", "数值", "说明"],
        [
            ["节点总数", str(len(model.nodes)), f"含支座约束节点 {support_count} 个"],
            ["杆件单元总数", str(len(model.members)), "含柱、梁、支撑、桁架/网架杆件"],
            ["面单元总数", str(len(model.areas)), "楼板、剪力墙、膜单元"],
            ["材料数量", str(len(model.materials)), f"单位制 {model.meta.units}"],
            ["截面数量", str(len(model.sections)), "截面参数见表 1.3"],
            ["基本荷载工况数", str(len(model.load_patterns)), "荷载定义见表 1.4"],
            ["荷载组合数", str(len(model.combinations)), "组合系数见表 1.5"],
        ],
        font_size_pt=9.0,
        right_align_cols={1},
    )

    doc.add_heading("1.2 材料清单", level=2)
    if model.materials:
        mat_rows = [
            [
                m.id,
                MATERIAL_TYPE_LABELS_ZH.get(m.type, m.type),
                m.grade,
                f"{m.e / 1000.0:,.0f}",
                f"{m.nu:.2f}",
                f"{m.density:.1f}",
                f"{m.fy / 1000.0:.1f}" if m.fy is not None else "—",
                f"{m.fc / 1000.0:.1f}" if m.fc is not None else "—",
            ]
            for m in model.materials
        ]
        _add_styled_table(
            doc,
            ["材料 ID", "类型", "牌号", "弹性模量 E (MPa)", "泊松比", "重度 (kN/m³)", "fy (MPa)", "fc (MPa)"],
            mat_rows,
            font_size_pt=8.5,
            center_align_cols={1},
            right_align_cols={3, 4, 5, 6, 7},
        )
    else:
        _add_styled_paragraph(doc, "无材料定义。", color=_TEXT_MUTED)

    doc.add_heading("1.3 截面清单", level=2)
    if model.sections:
        sec_rows = [
            [
                s.id,
                SECTION_SHAPE_LABELS_ZH.get(s.shape, s.shape),
                s.material_id,
                format_section_dims(s.dims),
            ]
            for s in model.sections
        ]
        _add_styled_table(
            doc,
            ["截面 ID", "截面形式", "关联材料", "几何尺寸"],
            sec_rows,
            font_size_pt=8.5,
            center_align_cols={1},
        )
    else:
        _add_styled_paragraph(doc, "无截面定义。", color=_TEXT_MUTED)

    doc.add_heading("1.4 荷载工况与组合系数表", level=2)
    if model.load_patterns:
        lp_rows = [
            [
                lp.id,
                LOAD_TYPE_LABELS_ZH.get(lp.type, lp.type),
                f"{lp.self_weight_factor:.2f}",
            ]
            for lp in model.load_patterns
        ]
        _add_styled_table(
            doc,
            ["工况 ID", "荷载类型", "自重乘数"],
            lp_rows,
            font_size_pt=8.5,
            center_align_cols={1},
            right_align_cols={2},
        )
    else:
        _add_styled_paragraph(doc, "无基本荷载工况定义。", color=_TEXT_MUTED)

    if model.combinations:
        combo_rows = [
            [
                c.id,
                c.code or "—",
                "是" if c.is_envelope else "否",
                format_load_factors(c.factors),
            ]
            for c in model.combinations
        ]
        _add_styled_table(
            doc,
            ["组合 ID", "规范/分类", "包络组合", "组合表达式"],
            combo_rows,
            font_size_pt=8.5,
            center_align_cols={1, 2},
        )
    else:
        _add_styled_paragraph(doc, "无荷载组合定义。", color=_TEXT_MUTED)


def _add_global_section(doc: Document, model: UsmModel, code_report: CodeCheckReport) -> None:
    doc.add_heading("2. 整体计算指标校核（GB 50011 / JGJ 3 / JGJ 7）", level=1)
    gs = code_report.global_summary
    _add_styled_paragraph(
        doc,
        f"整体指标结论：{gs.overall_status.value}  |  "
        f"最大层间位移角利用比：{gs.max_drift_utilization:.3f}  |  "
        f"最大扭转位移比：{gs.max_disp_ratio:.3f}",
        bold=True,
        size_pt=9.5,
    )

    doc.add_heading("2.1 结构基本周期与周期比（Tt / T1）", level=2)
    if gs.period_check is not None:
        pc = gs.period_check
        _add_styled_table(
            doc,
            ["T1 (s)", "T2 (s)", "T3 (s)", "周期比 Tt/T1", "规范限值", "校核结论"],
            [
                [
                    f"{pc.t1_s:.4f}",
                    f"{pc.t2_s:.4f}",
                    f"{pc.t3_s:.4f}",
                    f"{pc.tt_over_t1:.3f}",
                    f"≤ {pc.limit_ratio:.2f}",
                    pc.status.value,
                ]
            ],
            font_size_pt=9.0,
            right_align_cols={0, 1, 2, 3, 4},
            status_cols={5},
        )
    else:
        _add_styled_paragraph(doc, "未提供结构周期比校核数据。", color=_TEXT_MUTED)

    if model.results is not None and model.results.modal:
        modal_rows = [
            [str(m.mode), f"{m.period_s:.4f}", f"{m.frequency_hz:.3f}"]
            for m in model.results.modal[:12]
        ]
        _add_styled_table(
            doc,
            ["振型阶次", "周期 T (s)", "频率 f (Hz)"],
            modal_rows,
            font_size_pt=8.5,
            center_align_cols={0},
            right_align_cols={1, 2},
        )

    doc.add_heading("2.2 基底反力汇总", level=2)
    if gs.base_reactions_summary:
        react_rows = []
        for case_name, vals in gs.base_reactions_summary.items():
            row = normalize_reaction_row(case_name, vals)
            react_rows.append(
                [
                    row["case"],
                    f"{row['fx']:.2f}",
                    f"{row['fy']:.2f}",
                    f"{row['fz']:.2f}",
                    f"{row['mx']:.2f}",
                    f"{row['my']:.2f}",
                    f"{row['mz']:.2f}",
                ]
            )
        _add_styled_table(
            doc,
            ["工况 / 组合", "Fx (kN)", "Fy (kN)", "Fz (kN)", "Mx (kN·m)", "My (kN·m)", "Mz (kN·m)"],
            react_rows,
            font_size_pt=8.5,
            right_align_cols={1, 2, 3, 4, 5, 6},
        )
    else:
        _add_styled_paragraph(doc, "无基底反力汇总数据。", color=_TEXT_MUTED)

    doc.add_heading("2.3 弹性层间位移角校核", level=2)
    if gs.drift_checks:
        drift_rows = [
            [
                dc.story,
                dc.direction,
                dc.case_name,
                f"1/{dc.drift_denominator:.0f} ({dc.max_drift:.6f})",
                f"1/{dc.limit_denominator:.0f}",
                f"{dc.utilization:.3f}",
                dc.status.value,
            ]
            for dc in gs.drift_checks
        ]
        _add_styled_table(
            doc,
            ["楼层", "方向", "工况", "最大层间位移角", "规范限值", "利用比", "结论"],
            drift_rows,
            font_size_pt=8.5,
            center_align_cols={1},
            right_align_cols={3, 4, 5},
            status_cols={6},
        )
    else:
        msg = (
            "本模型为空间结构体系，无楼层概念，不适用弹性层间位移角校核（改按 JGJ 7 竖向挠度限值控制）。"
            if gs.structure_system == StructureSystem.SPACE_GRID
            else "无层间位移角校核数据。"
        )
        _add_styled_paragraph(doc, msg, color=_TEXT_MUTED)

    doc.add_heading("2.4 扭转位移比校核（GB 50011 第 3.4.3 条）", level=2)
    if gs.disp_ratio_checks:
        disp_rows = [
            [
                dr.story,
                dr.direction,
                dr.case_name,
                f"{dr.max_disp_mm:.2f}",
                f"{dr.avg_disp_mm:.2f}",
                f"{dr.disp_ratio:.3f}",
                f"≤ {dr.limit_ratio:.2f}",
                dr.status.value,
            ]
            for dr in gs.disp_ratio_checks
        ]
        _add_styled_table(
            doc,
            ["楼层", "方向", "工况", "最大位移 (mm)", "平均位移 (mm)", "位移比", "限值", "结论"],
            disp_rows,
            font_size_pt=8.5,
            center_align_cols={1},
            right_align_cols={3, 4, 5, 6},
            status_cols={7},
        )
    else:
        msg = (
            "本模型为空间结构体系，无楼层概念，不适用楼层扭转位移比校核。"
            if gs.structure_system == StructureSystem.SPACE_GRID
            else "无扭转位移比校核数据。"
        )
        _add_styled_paragraph(doc, msg, color=_TEXT_MUTED)

    doc.add_heading("2.5 网架/空间结构竖向挠度校核（JGJ 7）", level=2)
    if gs.deflection_check_mm is not None:
        defl_rows = [
            [
                DEFLECTION_KEY_LABELS_ZH.get(k, k),
                f"{v:.3f}" if isinstance(v, float) else str(v),
            ]
            for k, v in gs.deflection_check_mm.items()
        ]
        _add_styled_table(doc, ["校核指标", "结果数值"], defl_rows, font_size_pt=9.0, status_cols={1})
    else:
        _add_styled_paragraph(doc, "当前结构体系无网架竖向挠度专项校核记录。", color=_TEXT_MUTED)


def _add_yjk_calc_section(doc: Document, yjk_results: YjkParsedResults | None) -> None:
    if yjk_results is None:
        return
    doc.add_heading("2.6 YJK 文本计算书专项指标汇总（wmass.out / wzq.out）", level=2)
    _add_styled_table(
        doc,
        ["校核指标", "计算结果"],
        yjk_summary_rows(yjk_results),
        font_size_pt=8.5,
    )
    if yjk_results.floor_calc_rows:
        floor_rows = [
            [
                f"{r.floor_no}F",
                f"{r.mass_t:.2f}",
                f"{r.eex:.4f}/{r.eey:.4f}",
                f"{r.ratx:.3f}/{r.raty:.3f}",
                f"{r.seismic_vx_kn:.2f}/{r.seismic_vy_kn:.2f}",
                f"{r.shear_weight_x_pct:.3f}/{r.shear_weight_y_pct:.3f}",
                f"{r.stiff_weight_seismic_x:.1f}/{r.stiff_weight_seismic_y:.1f}",
                f"{r.shear_cap_ratio_x:.2f}/{r.shear_cap_ratio_y:.2f}",
            ]
            for r in yjk_results.floor_calc_rows
        ]
        _add_styled_table(
            doc,
            [
                "楼层",
                "质量 (t)",
                "偏心率 Eex/Eey",
                "刚度比 Ratx/Raty",
                "地震剪力 Vx/Vy (kN)",
                "剪重比 X/Y (%)",
                "地震刚重比 X/Y",
                "抗剪承载力比 X/Y",
            ],
            floor_rows,
            font_size_pt=8.0,
            center_align_cols={0, 2, 3, 4, 5, 6, 7},
            right_align_cols={1},
        )
    if yjk_results.overturning_checks:
        ot_rows = [
            [
                o.case_label,
                f"{o.mr_knm:.1f}",
                f"{o.mov_knm:.1f}",
                f"{o.ratio:.2f}",
                f"{o.zero_stress_pct:.2f}",
            ]
            for o in yjk_results.overturning_checks
        ]
        _add_styled_table(
            doc,
            ["整体抗倾覆工况", "抗倾覆力矩 Mr (kN·m)", "倾覆力矩 Mov (kN·m)", "比值 Mr/Mov", "零应力区 (%)"],
            ot_rows,
            font_size_pt=8.5,
            right_align_cols={1, 2, 3, 4},
        )


def _add_member_checks_section(doc: Document, code_report: CodeCheckReport) -> None:
    doc.add_heading("3. 构件规范校核明细", level=1)

    steel_all = code_report.steel_checks
    s_pass, s_warn, s_fail = status_counts([c.status for c in steel_all])
    steel_top = top_steel_checks(steel_all, TOP_MEMBER_LIMIT)

    doc.add_heading("3.1 钢构件 GB 50017-2017 校核（Top 30 最不利构件）", level=2)
    if steel_all:
        _add_styled_paragraph(
            doc,
            f"共校核钢构件 {len(steel_all)} 根（PASS: {s_pass}，WARN: {s_warn}，FAIL: {s_fail}），"
            f"下表按控制比降序列出最不利前 {len(steel_top)} 根构件：",
            size_pt=9.5,
        )
        steel_rows = [
            [
                str(idx),
                c.member_id,
                ROLE_LABELS_ZH.get(c.role, c.role),
                c.section_id,
                c.material_grade,
                c.governing_case,
                f"{c.lambda_max:.1f}/{c.lambda_limit:.0f}",
                f"{c.phi_min:.3f}",
                f"{c.strength_ratio:.3f}",
                f"{c.stability_ratio:.3f}",
                f"{c.governing_ratio:.3f}",
                c.status.value,
            ]
            for idx, c in enumerate(steel_top, start=1)
        ]
        _add_styled_table(
            doc,
            [
                "序号",
                "构件 ID",
                "类型",
                "截面",
                "牌号",
                "控制工况",
                "λmax/[λ]",
                "φmin",
                "强度比",
                "稳定比",
                "控制比",
                "结论",
            ],
            steel_rows,
            font_size_pt=8.0,
            center_align_cols={0, 2, 4},
            right_align_cols={6, 7, 8, 9, 10},
            status_cols={11},
        )
    else:
        _add_styled_paragraph(doc, "无钢构件校核数据。", color=_TEXT_MUTED)

    rc_all = code_report.rc_checks
    r_pass, r_warn, r_fail = status_counts([c.status for c in rc_all])
    rc_top = top_rc_checks(rc_all, TOP_MEMBER_LIMIT)

    doc.add_heading("3.2 混凝土构件 GB 50010 / GB 50011 校核（Top 30 最不利构件）", level=2)
    if rc_all:
        _add_styled_paragraph(
            doc,
            f"共校核混凝土构件 {len(rc_all)} 根（PASS: {r_pass}，WARN: {r_warn}，FAIL: {r_fail}），"
            f"下表按控制比降序列出最不利前 {len(rc_top)} 根构件：",
            size_pt=9.5,
        )
        rc_rows = [
            [
                str(idx),
                c.member_id,
                ROLE_LABELS_ZH.get(c.role, c.role),
                c.section_id,
                c.material_grade,
                c.governing_case,
                f"{c.axial_compression_ratio:.3f}/{c.axial_limit:.2f}",
                f"{c.as_req_mm2:.0f} ({c.as_ratio_pct:.2f}%)",
                f"{c.shear_ratio:.3f}",
                f"{c.governing_ratio:.3f}",
                c.status.value,
            ]
            for idx, c in enumerate(rc_top, start=1)
        ]
        _add_styled_table(
            doc,
            [
                "序号",
                "构件 ID",
                "类型",
                "截面",
                "材料",
                "控制工况",
                "轴压比 μ/[μ]",
                "As (mm²) / 配筋率",
                "抗剪比",
                "控制比",
                "结论",
            ],
            rc_rows,
            font_size_pt=8.0,
            center_align_cols={0, 2, 4},
            right_align_cols={6, 7, 8, 9},
            status_cols={10},
        )
    else:
        _add_styled_paragraph(doc, "无混凝土构件校核数据。", color=_TEXT_MUTED)


def _add_exceedances_section(doc: Document, code_report: CodeCheckReport) -> None:
    doc.add_heading("4. 超限与预警清单（Exceedances）", level=1)
    if not code_report.exceedances:
        _add_styled_paragraph(
            doc,
            "全部通过，无超限项。",
            bold=True,
            color=_STATUS_STYLES[CheckStatus.PASS.value][1],
            size_pt=10.0,
        )
        return

    _add_styled_paragraph(
        doc,
        f"共检测到 {len(code_report.exceedances)} 项超限或预警记录：",
        bold=True,
        color=_STATUS_STYLES[CheckStatus.FAIL.value][1],
        size_pt=10.0,
    )
    exc_rows = [[str(idx), item] for idx, item in enumerate(code_report.exceedances, start=1)]
    _add_styled_table(doc, ["序号", "超限 / 预警明细"], exc_rows, font_size_pt=9.0, center_align_cols={0})


def _add_jgj7_section(doc: Document, jgj7_report: Jgj7ComparisonReport | None) -> None:
    doc.add_heading("5. 关键节点 Abaqus 精细有限元与 JGJ 7 规范对比", level=1)
    if jgj7_report is None:
        _add_styled_paragraph(doc, "未传入关键节点 Abaqus 精细有限元与 JGJ 7 对比结果。", color=_TEXT_MUTED)
        return

    rib_text = "带加劲肋" if jgj7_report.has_rib else "无加劲肋"
    conv_text = "已收敛" if jgj7_report.converged else "未收敛"
    summary_rows = [
        ["关键节点 ID", jgj7_report.node_id],
        ["控制工况", jgj7_report.case_name],
        ["焊接空心球规格", f"WS{jgj7_report.sphere_d_mm:.0f}×{jgj7_report.sphere_t_mm:.0f}（{rib_text}）"],
        ["材料屈服强度 fy", f"{jgj7_report.material_fy_mpa:.1f} MPa"],
        ["JGJ 7 控制杆件", jgj7_report.controlling_member_id],
        ["JGJ 7 最大承载力利用比", f"{jgj7_report.max_jgj7_utilization:.3f}"],
        ["Abaqus 峰值 Mises 应力", f"{jgj7_report.abaqus_max_mises_mpa:.2f} MPa"],
        ["Abaqus 应力比 (Mises / fy)", f"{jgj7_report.abaqus_stress_ratio:.3f}"],
        ["Abaqus 最大等效塑性应变 PEEQ", f"{jgj7_report.abaqus_max_peeq:.6f}"],
        ["Abaqus 最大相对位移 / 收敛状态", f"{jgj7_report.abaqus_max_disp_mm:.3f} mm（{conv_text}）"],
    ]
    _add_styled_table(doc, ["校核参数", "数值 / 结果"], summary_rows, font_size_pt=9.0)

    if jgj7_report.stub_checks:
        doc.add_heading("5.1 汇交杆件 JGJ 7-2010 承载力分项对比", level=2)
        stub_rows = [
            [
                s.member_id,
                s.section_id,
                f"{s.pipe_od_mm:.1f}",
                f"{s.axial_force_kn:.2f}",
                "受压" if s.load_sense == "compression" else "受拉",
                f"{s.capacity_kn:.2f}",
                f"{s.jgj7_utilization:.3f}",
                "PASS" if s.geometry_ok else "WARN",
            ]
            for s in jgj7_report.stub_checks
        ]
        _add_styled_table(
            doc,
            [
                "杆件 ID",
                "截面",
                "管外径 d (mm)",
                "轴力 N (kN)",
                "受力状态",
                "JGJ 7 承载力 (kN)",
                "利用比",
                "构造检查",
            ],
            stub_rows,
            font_size_pt=8.5,
            center_align_cols={4},
            right_align_cols={2, 3, 5, 6},
            status_cols={7},
        )

    if jgj7_report.geometry_warnings:
        doc.add_heading("5.2 节点构造提示", level=2)
        for warn in jgj7_report.geometry_warnings:
            _add_styled_paragraph(doc, f"• {warn}", size_pt=9.0)


def _add_figures_section(doc: Document, image_paths: dict[str, str | Path] | None) -> None:
    doc.add_heading("6. 后处理附图", level=1)
    if not image_paths:
        _add_styled_paragraph(doc, "无后处理附图。", color=_TEXT_MUTED)
        return

    for idx, (key, raw_path) in enumerate(image_paths.items(), start=1):
        img_path = Path(raw_path)
        caption = f"图 {idx} {image_caption(key)}"
        if not img_path.is_file():
            _add_styled_paragraph(doc, f"{caption}（图像文件不存在：{img_path}）", color=_TEXT_MUTED)
            continue

        pic_para = doc.add_paragraph()
        pic_para.alignment = WD_ALIGN_PARAGRAPH.CENTER
        pic_para.paragraph_format.space_before = Pt(6)
        pic_para.paragraph_format.space_after = Pt(2)
        pic_para.add_run().add_picture(str(img_path), width=Inches(6.0))

        _add_styled_paragraph(
            doc,
            caption,
            bold=True,
            color=_TEXT_MUTED,
            size_pt=9.0,
            align=WD_ALIGN_PARAGRAPH.CENTER,
            space_after_pt=8.0,
        )


def _add_run_manifest_section(doc: Document, manifest: RunManifest) -> None:
    """Append the run-traceability appendix (inputs/outputs sha256, solver, equilibrium)."""
    doc.add_heading("附录 A 运行溯源（Run Traceability）", level=1)
    _add_styled_table(
        doc,
        ["溯源项", "内容"],
        manifest_table_rows(manifest),
        font_size_pt=8.5,
    )
    _add_styled_paragraph(
        doc,
        "本附录将本计算书与一次具体求解运行一一对应；模型内容以 sha256 指纹为准，"
        "指纹不一致即表示计算书与当前模型不再匹配。",
        size_pt=9.0,
        color=_TEXT_MUTED,
    )


def build_docx_report(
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
    """Generate a Chinese Word (.docx) structural engineering calculation book."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    resolved_title = resolve_report_title(model, code_report, title)
    doc = Document()
    _setup_document_styles(doc)
    _add_title_banner(doc, model, code_report, resolved_title)
    _add_overview_section(doc, model)
    _add_global_section(doc, model, code_report)
    _add_yjk_calc_section(doc, yjk_results)
    _add_member_checks_section(doc, code_report)
    _add_exceedances_section(doc, code_report)
    _add_jgj7_section(doc, jgj7_report)
    _add_figures_section(doc, image_paths)
    if run_manifest is not None:
        _add_run_manifest_section(doc, run_manifest)

    doc.save(str(out))
    return out


__all__ = ["build_docx_report"]
