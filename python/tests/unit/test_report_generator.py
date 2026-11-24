"""Unit tests for the Chinese Markdown & Word structural calculation book generator."""

from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.oxml.ns import qn
from PIL import Image

from structai.abaqus.jgj7 import Jgj7ComparisonReport, Jgj7StubComparison
from structai.codes.models import (
    CheckStatus,
    CodeCheckReport,
    DisplacementRatioCheck,
    GlobalCheckSummary,
    PeriodRatioCheck,
    RcMemberCheck,
    SteelMemberCheck,
    StoryDriftCheck,
    StructureSystem,
)
from structai.report import (
    ReportBundle,
    build_docx_report,
    build_markdown_report,
    generate_calculation_book,
)
from structai.usm import (
    Area,
    Combination,
    LoadPattern,
    Material,
    Member,
    Meta,
    ModalResult,
    Node,
    Section,
    UsmModel,
    UsmResults,
    compute_csi_axes,
    gb_concrete,
    gb_steel,
)


def _sample_usm_model() -> UsmModel:
    mat_steel = gb_steel("Q355")
    mat_conc = gb_concrete("C35")
    sec_col = Section(
        id="HW400x400x13x21",
        shape="i_section",
        dims={"h": 0.4, "bf": 0.4, "tw": 0.013, "tf": 0.021},
        material_id=mat_steel.id,
    )
    sec_rc = Section(
        id="COL500x500",
        shape="rect",
        dims={"b": 0.5, "h": 0.5},
        material_id=mat_conc.id,
    )
    nodes = [
        Node(id="N1", xyz=(0.0, 0.0, 0.0), restraint=(True, True, True, True, True, True)),
        Node(id="N2", xyz=(6.0, 0.0, 0.0), restraint=(True, True, True, True, True, True)),
        Node(id="N3", xyz=(0.0, 0.0, 4.0)),
        Node(id="N4", xyz=(6.0, 0.0, 4.0)),
        Node(id="N5", xyz=(0.0, 6.0, 4.0)),
        Node(id="N6", xyz=(6.0, 6.0, 4.0)),
    ]
    members = [
        Member(
            id="C1",
            i_node="N1",
            j_node="N3",
            section_id=sec_col.id,
            role="column",
            local_axes=compute_csi_axes((0.0, 0.0, 0.0), (0.0, 0.0, 4.0)),
        ),
        Member(
            id="C2",
            i_node="N2",
            j_node="N4",
            section_id=sec_rc.id,
            role="column",
            local_axes=compute_csi_axes((6.0, 0.0, 0.0), (6.0, 0.0, 4.0)),
        ),
        Member(
            id="B1",
            i_node="N3",
            j_node="N4",
            section_id=sec_col.id,
            role="beam",
            local_axes=compute_csi_axes((0.0, 0.0, 4.0), (6.0, 0.0, 4.0)),
        ),
    ]
    areas = [
        Area(
            id="S1",
            node_ids=["N3", "N4", "N6", "N5"],
            type="slab",
            thickness=0.12,
            material_id=mat_conc.id,
        )
    ]
    return UsmModel(
        meta=Meta(project="示范双体系厂房项目", units="kN_m_C"),
        materials=[
            mat_steel,
            mat_conc,
            Material(id="MAT_AUX", type="other", grade="AUX", e=1e7, nu=0.25, density=20.0),
        ],
        sections=[sec_col, sec_rc],
        nodes=nodes,
        members=members,
        areas=areas,
        load_patterns=[
            LoadPattern(id="DEAD", type="dead", self_weight_factor=1.0),
            LoadPattern(id="LIVE", type="live", self_weight_factor=0.0),
            LoadPattern(id="WIND_X", type="wind", self_weight_factor=0.0),
        ],
        combinations=[
            Combination(
                id="ULS_1.3D_1.5L",
                factors={"DEAD": 1.3, "LIVE": 1.5},
                code="GB 50009",
            ),
            Combination(
                id="SLS_1.0D_1.0W",
                factors={"DEAD": 1.0, "WIND_X": 1.0},
                code="GB 50009",
            ),
        ],
        results=UsmResults(
            modal=[
                ModalResult(mode=1, period_s=0.620, frequency_hz=1.613),
                ModalResult(mode=2, period_s=0.580, frequency_hz=1.724),
                ModalResult(mode=3, period_s=0.450, frequency_hz=2.222),
            ]
        ),
    )


def _sample_code_report(*, include_exceedances: bool = True) -> CodeCheckReport:
    steel_checks: list[SteelMemberCheck] = []
    for idx in range(1, 36):
        if idx == 35:
            ratio = 1.12
            status = CheckStatus.FAIL
        elif idx == 34:
            ratio = 0.94
            status = CheckStatus.WARN
        else:
            ratio = 0.25 + 0.018 * idx
            status = CheckStatus.PASS
        steel_checks.append(
            SteelMemberCheck(
                member_id=f"ST_{idx:02d}",
                role="column" if idx % 2 == 0 else "beam",
                section_id="HW400x400x13x21",
                shape="i_section",
                material_grade="Q355",
                governing_case="ULS_1.3D_1.5L",
                length_m=4.0,
                k_eff=1.0,
                area_cm2=218.7,
                ix_cm=17.5,
                iy_cm=10.1,
                wx_cm3=3330.0,
                wy_cm3=1120.0,
                n_kn=-1250.0,
                v2_kn=85.0,
                v3_kn=12.0,
                m2_knm=18.0,
                m3_knm=210.0,
                f_design_mpa=305.0,
                fv_design_mpa=175.0,
                buckling_class="b",
                lambda_x=45.0,
                lambda_y=79.0,
                lambda_max=79.0,
                lambda_limit=150.0,
                slenderness_ratio=0.527,
                phi_x=0.88,
                phi_y=0.71,
                phi_min=0.71,
                strength_ratio=round(ratio * 0.85, 3),
                stability_ratio=ratio,
                governing_ratio=ratio,
                status=status,
            )
        )

    rc_checks = [
        RcMemberCheck(
            member_id="C2",
            role="column",
            section_id="COL500x500",
            material_grade="C35",
            governing_case="ULS_1.3D_1.5L",
            source="usm_analytical",
            axial_force_kn=-1820.0,
            shear_force_kn=140.0,
            moment_knm=165.0,
            axial_compression_ratio=0.68,
            axial_limit=0.85,
            as_req_mm2=2650.0,
            as_ratio_pct=1.06,
            shear_ratio=0.45,
            governing_ratio=0.80,
            status=CheckStatus.PASS,
        ),
        RcMemberCheck(
            member_id="B_RC_1",
            role="beam",
            section_id="COL500x500",
            material_grade="C35",
            governing_case="ULS_1.3D_1.5L",
            source="usm_analytical",
            axial_force_kn=-40.0,
            shear_force_kn=260.0,
            moment_knm=340.0,
            axial_compression_ratio=0.05,
            axial_limit=0.85,
            as_req_mm2=3200.0,
            as_ratio_pct=1.28,
            shear_ratio=0.92,
            governing_ratio=0.92,
            status=CheckStatus.WARN,
        ),
    ]

    exceedances = (
        ["钢构件 ST_35 (HW400x400x13x21) 整体稳定控制比 1.120 > 1.000 (FAIL)"]
        if include_exceedances
        else []
    )
    overall = CheckStatus.FAIL if include_exceedances else CheckStatus.PASS

    return CodeCheckReport(
        project="示范双体系厂房项目",
        structure_system=StructureSystem.STEEL_FRAME,
        governing_cases=["ULS_1.3D_1.5L", "SLS_1.0D_1.0W"],
        global_summary=GlobalCheckSummary(
            structure_system=StructureSystem.STEEL_FRAME,
            period_check=PeriodRatioCheck(
                t1_s=0.620,
                t2_s=0.580,
                t3_s=0.450,
                tt_over_t1=0.726,
                limit_ratio=0.90,
                status=CheckStatus.PASS,
            ),
            drift_checks=[
                StoryDriftCheck(
                    story="1F",
                    direction="X",
                    case_name="SLS_1.0D_1.0W",
                    max_drift=0.0021,
                    drift_denominator=476.0,
                    limit_drift=0.0040,
                    limit_denominator=250.0,
                    utilization=0.525,
                    status=CheckStatus.PASS,
                )
            ],
            disp_ratio_checks=[
                DisplacementRatioCheck(
                    story="1F",
                    direction="X",
                    case_name="SLS_1.0D_1.0W",
                    max_disp_mm=12.4,
                    avg_disp_mm=10.5,
                    disp_ratio=1.181,
                    limit_ratio=1.50,
                    status=CheckStatus.PASS,
                )
            ],
            max_drift_utilization=0.525,
            max_disp_ratio=1.181,
            base_reactions_summary={
                "ULS_1.3D_1.5L": {
                    "fx": 12.5,
                    "fy": -8.2,
                    "fz": 3840.0,
                    "mx": 45.0,
                    "my": 110.5,
                    "mz": 3.2,
                }
            },
            deflection_check_mm={
                "case_name": "SLS_1.0D_1.0W",
                "max_deflection_mm": 18.5,
                "span_m": 24.0,
                "limit_mm": 60.0,
                "utilization": 0.308,
                "status": "PASS",
            },
            overall_status=CheckStatus.PASS,
        ),
        steel_checks=steel_checks,
        rc_checks=rc_checks,
        exceedances=exceedances,
        overall_status=overall,
    )


def _sample_jgj7_report() -> Jgj7ComparisonReport:
    return Jgj7ComparisonReport(
        node_id="J_TOP_102",
        case_name="ULS_1.3D_1.5L",
        sphere_d_mm=400.0,
        sphere_t_mm=14.0,
        has_rib=True,
        controlling_member_id="TR_01",
        max_jgj7_utilization=0.642,
        abaqus_max_mises_mpa=248.6,
        material_fy_mpa=355.0,
        abaqus_stress_ratio=0.700,
        abaqus_max_peeq=0.000120,
        abaqus_max_disp_mm=1.84,
        converged=True,
        stub_checks=[
            Jgj7StubComparison(
                member_id="TR_01",
                section_id="PIPE_140x6",
                pipe_od_mm=140.0,
                axial_force_kn=-520.0,
                load_sense="compression",
                capacity_kn=810.0,
                jgj7_utilization=0.642,
                geometry_ok=True,
            ),
            Jgj7StubComparison(
                member_id="TR_02",
                section_id="PIPE_114x5",
                pipe_od_mm=114.0,
                axial_force_kn=310.0,
                load_sense="tension",
                capacity_kn=540.0,
                jgj7_utilization=0.574,
                geometry_ok=False,
            ),
        ],
        geometry_warnings=["Wall thickness ratio t/tw=2.33 >= 1.50 (示例构造提示)"],
    )


def _make_sample_png(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (640, 360), color=(30, 58, 95))
    img.save(path)
    return path


def test_build_markdown_report_sections_and_top30(tmp_path: Path) -> None:
    model = _sample_usm_model()
    report = _sample_code_report(include_exceedances=True)
    jgj7 = _sample_jgj7_report()
    png_path = _make_sample_png(tmp_path / "figures" / "multiview.png")

    md_out = build_markdown_report(
        model,
        report,
        tmp_path / "calc_book.md",
        image_paths={"multiview": png_path},
        jgj7_report=jgj7,
    )
    assert md_out.is_file()
    content = md_out.read_text(encoding="utf-8")

    for expected in (
        "1. 工程概况与模型统计",
        "2. 整体计算指标校核（GB 50011 / JGJ 3 / JGJ 7）",
        "3. 构件规范校核明细",
        "4. 超限与预警清单（Exceedances）",
        "5. 关键节点 Abaqus 精细有限元与 JGJ 7 规范对比",
        "6. 后处理附图",
        "共校核钢构件 **35** 根",
        "前 **30** 根构件",
        "ST_35",
        "1.120",
        "J_TOP_102",
        "WS400×14",
        "![结构三维多视图（等轴测 / 平面 / 正立面 / 侧立面）](figures/multiview.png)",
    ):
        assert expected in content

    # Verify descending Top-30 truncation: lowest-ratio ST_01 (0.268) must be excluded.
    assert "| `ST_01` |" not in content


def test_build_markdown_report_no_exceedances(tmp_path: Path) -> None:
    model = _sample_usm_model()
    report = _sample_code_report(include_exceedances=False)

    md_out = build_markdown_report(model, report, tmp_path / "clean.md")
    content = md_out.read_text(encoding="utf-8")
    assert "全部通过，无超限项" in content


def test_build_docx_report_structure_styles_status_and_images(tmp_path: Path) -> None:
    model = _sample_usm_model()
    report = _sample_code_report(include_exceedances=True)
    jgj7 = _sample_jgj7_report()
    png_path = _make_sample_png(tmp_path / "figures" / "deformed.png")

    docx_out = build_docx_report(
        model,
        report,
        tmp_path / "calc_book.docx",
        image_paths={"deformed": png_path},
        jgj7_report=jgj7,
    )
    assert docx_out.is_file()

    doc = Document(str(docx_out))

    # Verify Microsoft YaHei w:eastAsia configured on Normal & Heading 1
    for style_name in ("Normal", "Heading 1"):
        r_pr = doc.styles[style_name].element.find(qn("w:rPr"))
        assert r_pr is not None
        r_fonts = r_pr.find(qn("w:rFonts"))
        assert r_fonts is not None
        assert r_fonts.get(qn("w:eastAsia")) == "微软雅黑"

    headings = [p.text for p in doc.paragraphs if p.style.name.startswith("Heading")]
    assert any("1. 工程概况与模型统计" in h for h in headings)
    assert any("2. 整体计算指标校核" in h for h in headings)
    assert any("3. 构件规范校核明细" in h for h in headings)
    assert any("4. 超限与预警清单" in h for h in headings)
    assert any("5. 关键节点 Abaqus" in h for h in headings)
    assert any("6. 后处理附图" in h for h in headings)

    assert len(doc.tables) >= 4
    assert len(doc.inline_shapes) >= 1

    cell_fills: dict[str, set[str]] = {"PASS": set(), "FAIL": set(), "WARN": set()}
    for tbl in doc.tables:
        for row in tbl.rows:
            for cell in row.cells:
                txt = cell.text.strip()
                if txt in cell_fills:
                    tc_pr = cell._tc.find(qn("w:tcPr"))
                    if tc_pr is not None:
                        shd = tc_pr.find(qn("w:shd"))
                        if shd is not None:
                            cell_fills[txt].add((shd.get(qn("w:fill")) or "").lower())

    assert "dcfce7" in cell_fills["PASS"]
    assert "fee2e2" in cell_fills["FAIL"]
    assert "fef3c7" in cell_fills["WARN"]


def test_generate_calculation_book_bundle_without_autorender(tmp_path: Path) -> None:
    model = _sample_usm_model()
    report = _sample_code_report(include_exceedances=True)
    jgj7 = _sample_jgj7_report()
    extra_png = _make_sample_png(tmp_path / "extra" / "custom_view.png")

    bundle = generate_calculation_book(
        model,
        tmp_path / "out",
        basename="plant_check",
        code_report=report,
        jgj7_report=jgj7,
        extra_images={"custom_view": extra_png},
        auto_render=False,
    )

    assert isinstance(bundle, ReportBundle)
    assert bundle.project == "示范双体系厂房项目"
    assert bundle.overall_status == "FAIL"
    assert bundle.exceedance_count == 1
    assert Path(bundle.markdown_path).is_file()
    assert Path(bundle.docx_path).is_file()
    assert bundle.embedded_images == {"custom_view": str(extra_png)}

    doc = Document(bundle.docx_path)
    assert len(doc.inline_shapes) == 1
