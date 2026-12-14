"""Unit tests for YJK `.ydb` reverse import (`dtlmodel.ydb` + `dtlCalc.ydb` -> `UsmModel`)."""

from __future__ import annotations

import sqlite3
import struct
from pathlib import Path
from typing import Any

import pytest

from structai.usm import (
    Area,
    AreaLoad,
    LineLoad,
    LoadPattern,
    Loads,
    Material,
    Member,
    Meta,
    Node,
    Section,
    UsmModel,
    compute_csi_axes,
    validate_usm,
)
from structai.viewer.copilot.tools import ToolRegistry, build_default_registry
from structai.yjk import import_yjk_project_to_usm


def _build_synthetic_dtl_project(root: Path) -> tuple[Path, Path]:
    """Create a realistic GBK-encoded `dtlmodel.ydb` + `dtlCalc.ydb` with shared StdFlrID."""
    draw_dir = root / "施工图"
    draw_dir.mkdir(parents=True, exist_ok=True)
    model_ydb = draw_dir / "dtlmodel.ydb"
    calc_ydb = draw_dir / "dtlCalc.ydb"

    cm = sqlite3.connect(str(model_ydb))
    cm.executescript(
        """
        CREATE TABLE tblProjectPara (ID INTEGER PRIMARY KEY, ParaVal BLOB);
        CREATE TABLE tblStdFlr (ID INTEGER PRIMARY KEY, No_ INTEGER, Height INTEGER);
        CREATE TABLE tblFloor (
            ID INTEGER PRIMARY KEY, No_ INTEGER, Name TEXT, StdFlrID INTEGER,
            LevelB REAL, Height REAL
        );
        CREATE TABLE tblColSect (
            ID INTEGER PRIMARY KEY, No_ INTEGER, Name TEXT, Mat INTEGER, Kind INTEGER,
            ShapeVal TEXT, b REAL, h REAL
        );
        CREATE TABLE tblBeamSect (
            ID INTEGER PRIMARY KEY, No_ INTEGER, Name TEXT, Mat INTEGER, Kind INTEGER,
            ShapeVal TEXT, b REAL, h REAL
        );
        CREATE TABLE tblJoint (
            ID INTEGER PRIMARY KEY, No_ INTEGER, StdFlrID INTEGER, X REAL, Y REAL, HDiff REAL
        );
        CREATE TABLE tblGrid (
            ID INTEGER PRIMARY KEY, No_ INTEGER, StdFlrID INTEGER, Jt1ID INTEGER, Jt2ID INTEGER
        );
        CREATE TABLE tblColSeg (
            ID INTEGER PRIMARY KEY, No_ INTEGER, StdFlrID INTEGER, SectID INTEGER, JtID INTEGER,
            Rotation REAL, HDiffB REAL
        );
        CREATE TABLE tblBeamSeg (
            ID INTEGER PRIMARY KEY, No_ INTEGER, StdFlrID INTEGER, SectID INTEGER, GridID INTEGER,
            HDiff1 REAL, HDiff2 REAL, Rotation REAL
        );
        CREATE TABLE tblSlab (
            ID INTEGER PRIMARY KEY, No_ INTEGER, StdFlrID INTEGER,
            VertexX TEXT, VertexY TEXT, VertexZ TEXT,
            RoomIsHole INTEGER, Thickness INTEGER, dead REAL, live REAL
        );
        CREATE TABLE tblProperty (ID INTEGER, Name TEXT, Type INTEGER, ShapeVal TEXT);
        CREATE TABLE tblLoadSect (
            ID INTEGER PRIMARY KEY, No INTEGER, ElementKind INTEGER, ShapeVal TEXT, strName TEXT
        );
        CREATE TABLE tblLoadSeg (
            ID INTEGER PRIMARY KEY, No INTEGER, SectID INTEGER, Type INTEGER,
            ElementID INTEGER, StdFlrID INTEGER
        );
        """
    )
    # Share StdFlrID=10 across Story1 (bot=0, H=4000) and Story2 (bot=4000, H=4000)
    cm.execute("INSERT INTO tblStdFlr VALUES (10, 1, 4000)")
    cm.execute("INSERT INTO tblFloor VALUES (1, 1, '1F', 10, 0.0, 4000.0)")
    cm.execute("INSERT INTO tblFloor VALUES (2, 2, '2F', 10, 4000.0, 4000.0)")
    cm.execute("INSERT INTO tblColSect VALUES (101, 1, '', 6, 1, '1,600,600,6,101,', 600.0, 600.0)")
    cm.execute(
        "INSERT INTO tblBeamSect VALUES "
        "(201, 1, '', 5, 2, '2,10,500,250,16,250,16,5,201,', 250.0, 500.0)"
    )
    pts = [(1, 0.0, 0.0), (2, 6000.0, 0.0), (3, 6000.0, 6000.0), (4, 0.0, 6000.0)]
    for jid, x, y in pts:
        cm.execute("INSERT INTO tblJoint VALUES (?, ?, 10, ?, ?, 0.0)", (jid, jid, x, y))
        cm.execute("INSERT INTO tblColSeg VALUES (?, ?, 10, 101, ?, 0.0, 0.0)", (300 + jid, jid, jid))
    edges = [(1, 1, 2), (2, 2, 3), (3, 3, 4), (4, 4, 1)]
    for gid, j1, j2 in edges:
        cm.execute("INSERT INTO tblGrid VALUES (?, ?, 10, ?, ?)", (gid, gid, j1, j2))
        cm.execute(
            "INSERT INTO tblBeamSeg VALUES (?, ?, 10, 201, ?, 0.0, 0.0, 0.0)",
            (400 + gid, gid, gid),
        )
    # Hinged end release on beam 401 and a GBK warning row (tests GBK text_factory resilience)
    cm.execute("INSERT INTO tblProperty VALUES (401, 'SpBeam', 12, '0,1,1,-1,0,0,')")
    cm.execute(
        "INSERT INTO tblProperty VALUES (401, 'Warn', 99, ?)",
        ("轴压比超限 Uc=0.76".encode("gbk"),),
    )
    cm.execute(
        "INSERT INTO tblSlab VALUES (501, 1, 10, '0,6000,6000,0,', '0,0,6000,6000,', "
        "'0,0,0,0,', 0, 120, 4.0, 16.5)"
    )
    cm.execute(
        "INSERT INTO tblSlab VALUES "
        "(502, 2, 10, '0,1000,1000,0,', '0,0,1000,1000,', '0,0,0,0,', 1, 120, 0, 0)"
    )
    cm.execute(
        "INSERT INTO tblLoadSect VALUES (601, 1, 12, '1.000,12.000,0.000,0.000,0.000,0.000,0.000,', '')"
    )
    cm.execute("INSERT INTO tblLoadSeg VALUES (701, 1, 601, 2, 401, 10)")
    cm.execute("INSERT INTO tblProjectPara VALUES (302, '30203')")
    cm.execute("INSERT INTO tblProjectPara VALUES (325, '32502')")
    cm.execute("INSERT INTO tblProjectPara VALUES (330, ?)", (struct.pack("<4f", 3.0, 2.0, 5.0, 5.0),))
    cm.commit()
    cm.close()

    cc = sqlite3.connect(str(calc_ydb))
    cc.executescript(
        """
        CREATE TABLE tblLoadCaseDef (
            ID INTEGER PRIMARY KEY, Kind INTEGER, Category INTEGER, Name TEXT, CoeInf TEXT
        );
        CREATE TABLE tblBeamSeg (
            ID INTEGER PRIMARY KEY, TowNo INTEGER, FlrNo INTEGER, MdlFlr INTEGER, MdlNo INTEGER,
            Jt1 INTEGER, Jt2 INTEGER
        );
        CREATE TABLE tblColSeg (
            ID INTEGER PRIMARY KEY, TowNo INTEGER, FlrNo INTEGER, MdlFlr INTEGER, MdlNo INTEGER,
            Jt1 INTEGER, Jt2 INTEGER
        );
        CREATE TABLE tblBeamForce (ID INTEGER, LoadCase INTEGER, Val TEXT, ValAdjusted TEXT);
        CREATE TABLE tblColForce (ID INTEGER, LoadCase INTEGER, Val TEXT, ValAdjusted TEXT);
        CREATE TABLE tblRCColDsn (ID INTEGER PRIMARY KEY, ZYB TEXT);
        CREATE TABLE tblRCBeamDsn (ID INTEGER PRIMARY KEY, AsTop TEXT, AsBtm TEXT, Asv TEXT);
        """
    )
    cc.execute("INSERT INTO tblLoadCaseDef VALUES (1, 100, 1, ?, '')", ("恒载".encode("gbk"),))
    cc.execute("INSERT INTO tblLoadCaseDef VALUES (2, 101, 2, ?, '')", ("活载".encode("gbk"),))
    cc.execute("INSERT INTO tblLoadCaseDef VALUES (8, 4, 4, ?, '')", ("X正偏规定水平力".encode("gbk"),))
    # Map Story 2, beam 1 -> calc ID 1000001; Story 1, col 1 -> calc ID 2000001
    cc.execute("INSERT INTO tblBeamSeg VALUES (1000001, 1, 2, 2, 1, 1, 2)")
    cc.execute("INSERT INTO tblColSeg VALUES (2000001, 1, 1, 1, 1, 1, 1)")
    cc.execute(
        "INSERT INTO tblBeamForce VALUES (1000001, 1, ?, '')",
        ("-10,-5,0,5,10;0,0,0,0,0;0,0,0,0,0;30,20,0,-20,-30;1,1,1,1,1;0,0,0,0,0",),
    )
    cc.execute(
        "INSERT INTO tblBeamForce VALUES (1000001, 8, ?, '')",
        ("-99,0,0,0,99;0,0,0,0,0;0,0,0,0,0;50,0,0,0,-50;0,0,0,0,0;0,0,0,0,0",),
    )
    cc.execute(
        "INSERT INTO tblColForce VALUES (2000001, 1, ?, '')",
        ("120.0,10.0,20.0,30.0,-850.0,0.5;-60.0,-5.0,20.0,30.0,-820.0,0.5",),
    )
    cc.execute("INSERT INTO tblRCColDsn VALUES (2000001, '0.45,0.75,-850,-820')")
    cc.execute("INSERT INTO tblRCBeamDsn VALUES (1000001, '1100,600,600', '600,450,300', '28.0,28.0')")
    cc.commit()
    cc.close()
    return model_ydb, calc_ydb


def test_import_ydb_model_and_dtlcalc_with_gbk_and_shared_stdflr(tmp_path: Path) -> None:
    model_ydb, _calc_ydb = _build_synthetic_dtl_project(tmp_path)
    out_usm = tmp_path / "out" / "imported.usm"

    model, report = import_yjk_project_to_usm(
        model_ydb,
        output_usm_path=out_usm,
        primary_cases_only=True,
    )
    assert out_usm.is_file()
    issues = validate_usm(model)
    assert issues == []

    # 2 floors sharing StdFlrID=10 -> 8 columns + 8 beams = 16 members, 2 slabs (hole skipped)
    assert report.story_count == 2
    assert report.column_count == 8
    assert report.beam_count == 8
    assert report.slab_count == 2
    assert report.release_count == 2
    assert report.result_source == "dtlCalc.ydb"
    assert report.result_cases == ["DEAD"]
    assert report.result_member_count == 2

    # Base nodes restrained automatically
    base_nodes = [n for n in model.nodes if abs(n.xyz[2]) < 1e-6]
    assert len(base_nodes) == 4
    assert all(n.restraint == (True, True, True, True, True, True) for n in base_nodes)

    # Loads & preprocess params preserved
    assert len(model.loads.area) == 4  # 2 floors * (dead + live)
    assert len(model.loads.line) == 2
    assert all(ll.pattern == "LIVE" and ll.val_i == pytest.approx(12.0) for ll in model.loads.line)
    assert report.preprocess_params["damping_mode"] == 32502
    assert report.preprocess_params["steel_damping_pct"] == pytest.approx(2.0)

    # Forces mapped accurately to B_F2_1 and C_F1_1, skipping secondary case 8
    assert model.results is not None
    dead_forces = model.results.member_forces["DEAD"]
    assert dead_forces["B_F2_1"].m3[0] == pytest.approx(-10.0)
    assert dead_forces["B_F2_1"].v2[0] == pytest.approx(30.0)
    assert dead_forces["C_F1_1"].p == [-850.0, -820.0]
    assert dead_forces["C_F1_1"].m3 == [120.0, -60.0]


def test_forward_export_then_reverse_import_round_trip(tmp_path: Path) -> None:
    from structai.runners.yjk_bridge import export_ydb, find_yjk_cli
    from structai.usm import save_usm

    if find_yjk_cli() is None:
        pytest.skip("structai-yjk CLI binary not built")

    mat_s = Material(
        id="Q355", type="steel", grade="Q355", e=2.06e8, nu=0.3, density=78.5, fy=355000.0
    )
    sec_col = Section(
        id="C400",
        shape="box",
        dims={"b": 0.4, "h": 0.4, "tw": 0.016, "tf": 0.016},
        material_id="Q355",
    )
    sec_bm = Section(
        id="B500",
        shape="i_section",
        dims={"h": 0.5, "bf": 0.25, "tw": 0.01, "tf": 0.016},
        material_id="Q355",
    )
    pts = {
        "N1": (0.0, 0.0, 0.0),
        "N2": (6.0, 0.0, 0.0),
        "N3": (6.0, 6.0, 0.0),
        "N4": (0.0, 6.0, 0.0),
        "N5": (0.0, 0.0, 3.6),
        "N6": (6.0, 0.0, 3.6),
        "N7": (6.0, 6.0, 3.6),
        "N8": (0.0, 6.0, 3.6),
    }
    nodes = [
        Node(id=k, xyz=v, restraint=(True,) * 6 if v[2] == 0.0 else (False,) * 6)
        for k, v in pts.items()
    ]
    members = [
        Member(id=f"C{i}", i_node=f"N{i}", j_node=f"N{i+4}", section_id="C400", role="column",
               local_axes=compute_csi_axes(pts[f"N{i}"], pts[f"N{i+4}"]))
        for i in range(1, 5)
    ] + [
        Member(id="B1", i_node="N5", j_node="N6", section_id="B500", role="beam",
               local_axes=compute_csi_axes(pts["N5"], pts["N6"])),
        Member(id="B2", i_node="N6", j_node="N7", section_id="B500", role="beam",
               local_axes=compute_csi_axes(pts["N6"], pts["N7"])),
        Member(id="B3", i_node="N7", j_node="N8", section_id="B500", role="beam",
               local_axes=compute_csi_axes(pts["N7"], pts["N8"])),
        Member(id="B4", i_node="N8", j_node="N5", section_id="B500", role="beam",
               local_axes=compute_csi_axes(pts["N8"], pts["N5"])),
    ]
    usm_in = UsmModel(
        meta=Meta(project="RoundTrip", units="kN_m_C"),
        materials=[mat_s],
        sections=[sec_col, sec_bm],
        nodes=nodes,
        members=members,
        areas=[
            Area(
                id="S1",
                node_ids=["N5", "N6", "N7", "N8"],
                type="slab",
                thickness=0.12,
                material_id="Q355",
            )
        ],
        load_patterns=[
            LoadPattern(id="DEAD", type="dead", self_weight_factor=1.0),
            LoadPattern(id="LIVE", type="live", self_weight_factor=0.0),
        ],
        loads=Loads(
            area=[AreaLoad(area_id="S1", pattern="DEAD", direction="gravity", value=3.0)],
            line=[LineLoad(member_id="B1", pattern="DEAD", direction="gravity", val_i=8.0, val_j=8.0)],
        ),
    )
    usm_path = tmp_path / "fwd.usm"
    ydb_path = tmp_path / "fwd.ydb"
    save_usm(usm_in, usm_path)
    export_ydb(usm_path, ydb_path)

    rev_model, rev_report = import_yjk_project_to_usm(ydb_path)
    assert validate_usm(rev_model) == []
    assert rev_report.column_count == 4
    assert rev_report.beam_count == 4
    assert rev_report.slab_count == 1
    assert len(rev_model.loads.area) == 1
    assert len(rev_model.loads.line) == 1
    assert rev_model.loads.line[0].val_i == pytest.approx(8.0)


def test_copilot_yjk_import_ydb_tool(tmp_path: Path) -> None:
    model_ydb, _ = _build_synthetic_dtl_project(tmp_path)
    loaded_paths: list[str] = []

    class _FakeHost:
        def get_model(self) -> Any:
            return None

        def get_model_path(self) -> Path | None:
            return None

        def get_edit_session(self) -> Any:
            return None

        def get_selection(self) -> list[tuple[str, str]]:
            return []

        def get_display_state(self) -> dict[str, Any]:
            return {}

        def get_last_code_report(self) -> Any:
            return None

        def set_last_code_report(self, report: Any) -> None:
            return None

        def apply_viewport_focus(self, **kwargs: Any) -> None:
            return None

        def notify_model_edited(self, label: str, *, full_rebuild: bool = False) -> None:
            return None

        def trigger_etabs_solve(self) -> str:
            return ""

        def trigger_report_build(self, output_dir: str | None = None) -> str:
            return ""

        def load_usm_file(self, path: str | Path) -> None:
            loaded_paths.append(str(path))

    reg: ToolRegistry = build_default_registry()
    out = reg.execute("yjk_import_ydb", _FakeHost(), {"ydb_path": str(model_ydb)})
    assert out.ok is True
    assert out.data["column_count"] == 8
    assert out.data["beam_count"] == 8
    assert len(loaded_paths) == 1
    assert Path(loaded_paths[0]).is_file()


def test_import_ydb_negative_base_remaps_story_drift_z_and_plan_shows_all(tmp_path: Path) -> None:
    """Negative LevelB models remap wdisp.out Z so Plan view shows columns + beams + slabs."""
    from structai.viewer.state import (
        ViewerFilter,
        compute_model_bounds,
        extract_story_elevations,
        filter_areas,
        filter_members,
    )

    model_ydb, _ = _build_synthetic_dtl_project(tmp_path)
    cm = sqlite3.connect(str(model_ydb))
    cm.execute("UPDATE tblFloor SET LevelB=-2000.0, Height=1950.0 WHERE No_=1")
    cm.execute("UPDATE tblFloor SET LevelB=-50.0, Height=4000.0 WHERE No_=2")
    cm.commit()
    cm.close()

    design_dir = tmp_path / "设计结果"
    design_dir.mkdir(parents=True, exist_ok=True)
    # Emulate YJK wdisp.out starting from z=0.00 (shifted +2.0m relative to LevelB=-2.0m)
    wdisp_text = (
        "\n  === 工况9 === X 方向地震作用下的楼层最大位移\n\n"
        "    2     1     2000001      4.00     4.00         4000\n"
        "                2000001      1.00     1.00       1/1000     10.00%    1.00\n"
        "    1     1     1000001      1.00     1.00         1950\n"
        "                1000001      1.00     1.00       1/1950    100.00%    1.00\n"
    )
    (design_dir / "wdisp.out").write_bytes(wdisp_text.encode("gbk"))

    model, report = import_yjk_project_to_usm(model_ydb, design_dir=design_dir)
    assert report.story_count == 2
    assert model.results is not None and model.results.story_drifts
    elevs = extract_story_elevations(model)
    assert elevs == [("1F", pytest.approx(-0.05)), ("2F", pytest.approx(3.95))]

    xmin, xmax, ymin, ymax, _zmin, _zmax = compute_model_bounds(model)
    for _name, z in elevs:
        flt = ViewerFilter(clip_box=(xmin - 1.0, xmax + 1.0, ymin - 1.0, ymax + 1.0, z - 0.5, z + 0.5))
        ms = filter_members(model, flt)
        ars = filter_areas(model, flt)
        assert sum(1 for m in ms if m.role == "column") == 4
        assert sum(1 for m in ms if m.role == "beam") == 4
        assert len(ars) == 1


def test_import_ydb_m2_materials_subbeam_ecc_holes_combos_and_rc_design(tmp_path: Path) -> None:
    """Verify HNTDJ C50 override, support, Ecc, tblSubBeam, holes, combos & RC design."""
    model_ydb, calc_ydb = _build_synthetic_dtl_project(tmp_path)
    cm = sqlite3.connect(str(model_ydb))
    cm.executescript(
        """
        CREATE TABLE IF NOT EXISTS tblStdFlrPara (
            StdFlrID INTEGER, Kind INTEGER, ParaVal VARIANT
        );
        CREATE TABLE IF NOT EXISTS tblSubBeam (
            ID INTEGER PRIMARY KEY, No_ INTEGER, StdFlrID INTEGER, SectID INTEGER,
            X1 REAL, Y1 REAL, Z1 REAL, X2 REAL, Y2 REAL, Z2 REAL
        );
        CREATE TABLE IF NOT EXISTS tblSlabHole (
            ID INTEGER PRIMARY KEY, No_ INTEGER, StdFlrID INTEGER, SlabID INTEGER
        );
        """
    )
    cm.execute("ALTER TABLE tblBeamSeg ADD COLUMN Ecc INTEGER DEFAULT 0")
    cm.execute("UPDATE tblBeamSeg SET Ecc=-300 WHERE ID=401")
    cm.execute("INSERT INTO tblProperty VALUES (301, 'HNTDJ', 5, '-50.000000')")
    cm.execute("INSERT INTO tblProperty VALUES (1, 'support', 3, '1')")
    cm.execute("INSERT INTO tblStdFlrPara VALUES (10, 0, 40)")
    cm.execute("INSERT INTO tblSubBeam VALUES (901, 1, 10, 201, 3000.0, 0.0, 0.0, 3000.0, 6000.0, 0.0)")
    cm.execute("INSERT INTO tblSlabHole VALUES (801, 1, 10, 501)")
    cm.commit()
    cm.close()

    cc = sqlite3.connect(str(calc_ydb))
    cc.executescript(
        """
        CREATE TABLE tblLoadCombine (
            ID INTEGER PRIMARY KEY, CombKind INTEGER, D REAL, L REAL, WXP REAL,
            WXN REAL, WYP REAL, WYN REAL, EX REAL, EY REAL, EZ REAL, TEM REAL
        );
        """
    )
    cc.execute("INSERT INTO tblLoadCombine VALUES (1, 1, 1.3, 1.5, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)")
    cc.execute("INSERT INTO tblLoadCombine VALUES (2, 1, 1.2, 0.6, 0.0, 0.0, 0.0, 0.0, 1.3, 0.0, 0.0, 0.0)")
    cc.execute("UPDATE tblRCColDsn SET ZYB='0.82,0.75,-850,-820' WHERE ID=2000001")
    cc.commit()
    cc.close()

    model, report = import_yjk_project_to_usm(model_ydb, primary_cases_only=True)
    assert validate_usm(model) == []
    # 8 main beams + 2 sub-beams (1 per floor)
    assert report.beam_count == 10
    assert report.hole_count == 2  # 1 RoomIsHole slab + 1 tblSlabHole row
    assert report.combination_count == 2
    assert report.design_result_count == 2
    assert any(mat.grade == "C50" for mat in model.materials)
    col1 = next(m for m in model.members if m.id == "C_F1_1")
    assert next(s for s in model.sections if s.id == col1.section_id).material_id == "C50"
    bm1 = next(m for m in model.members if m.id == "B_F1_1")
    assert bm1.offset_local == pytest.approx((0.0, 0.0, -0.3))
    assert any(m.id.startswith("SB_F1_") and m.releases_i[4] and m.releases_j[4] for m in model.members)
    assert len(model.combinations) == 2
    assert any("SEIS_X" in c.factors for c in model.combinations)
    assert model.results is not None
    col_des = model.results.concrete_design["C_F1_1"]
    assert col_des.pmm_ratio == pytest.approx(0.82)
    assert "轴压比" in col_des.warning_summary
    bm_des = model.results.concrete_design["B_F2_1"]
    assert bm_des.as_top_cm2 == pytest.approx(11.0)
    assert bm_des.as_bot_cm2 == pytest.approx(6.0)


def test_import_ydb_resolves_9999_slab_thickness_and_loads_from_stdflr(tmp_path: Path) -> None:
    """Slab rows with Thickness/dead/live == 9999 must inherit standard floor defaults."""
    model_ydb, _ = _build_synthetic_dtl_project(tmp_path)
    cm = sqlite3.connect(str(model_ydb))
    cm.executescript(
        """
        CREATE TABLE IF NOT EXISTS tblStdFlrPara (
            StdFlrID INTEGER, Kind INTEGER, ParaVal VARIANT
        );
        """
    )
    cm.execute("INSERT INTO tblStdFlrPara VALUES (10, 1, 160)")
    cm.execute("INSERT INTO tblStdFlrPara VALUES (10, 24, 2.5)")
    cm.execute("INSERT INTO tblStdFlrPara VALUES (10, 25, 4.0)")
    cm.execute("UPDATE tblSlab SET Thickness=9999, dead=9999.0, live=9999.0 WHERE ID=501")
    cm.commit()
    cm.close()

    model, _report = import_yjk_project_to_usm(model_ydb)
    assert validate_usm(model) == []
    assert all(a.thickness != pytest.approx(9.999) for a in model.areas)
    assert all("9999" not in (a.section_id or "") for a in model.areas)
    slab = next(a for a in model.areas if a.id.startswith("S_"))
    assert slab.thickness == pytest.approx(0.16)
    assert slab.section_id == "SLAB_160"
    assert all(al.value < 100.0 for al in model.loads.area)
    dead_load = next(al for al in model.loads.area if al.area_id == slab.id and al.pattern == "DEAD")
    live_load = next(al for al in model.loads.area if al.area_id == slab.id and al.pattern == "LIVE")
    assert dead_load.value == pytest.approx(2.5)
    assert live_load.value == pytest.approx(4.0)


def test_import_ydb_support_property_only_restrains_base_not_first_floor_slab(tmp_path: Path) -> None:
    """Explicit YJK tblProperty support=1 must restrain column bottoms, never slab tops."""
    from structai.viewer.state import DisplayOptions

    assert DisplayOptions().show_supports is False

    model_ydb, _ = _build_synthetic_dtl_project(tmp_path)
    cm = sqlite3.connect(str(model_ydb))
    cm.execute("UPDATE tblFloor SET LevelB=-2650.0, Height=2600.0 WHERE No_=1")
    cm.execute("UPDATE tblFloor SET LevelB=-50.0, Height=4000.0 WHERE No_=2")
    for jt_id in (1, 2, 3, 4):
        cm.execute("INSERT INTO tblProperty VALUES (?, 'support', 3, '1')", (jt_id,))
    cm.commit()
    cm.close()

    model, _report = import_yjk_project_to_usm(model_ydb)
    restrained = [n for n in model.nodes if any(n.restraint)]
    assert len(restrained) == 4
    assert all(n.xyz[2] == pytest.approx(-2.65) for n in restrained)
    assert not any(abs(n.xyz[2] - (-0.05)) < 1e-3 for n in restrained)


def test_import_ydb_kind26_steel_h_sections_keep_i_section_shape(tmp_path: Path) -> None:
    """YJK Kind=26 steel library & explicit H-sections must import as i_section, never rect."""
    model_ydb, _ = _build_synthetic_dtl_project(tmp_path)
    cm = sqlite3.connect(str(model_ydb))
    cm.execute(
        "INSERT INTO tblBeamSect VALUES "
        "(601, 2, 'HN1000X300', 5, 26, '26,39,-1,1000,0,300,36,19,0,5,5,601,', 0.0, 0.0)"
    )
    cm.execute(
        "INSERT INTO tblBeamSect VALUES "
        "(602, 3, 'HN630X200', 5, 26, '26,33,1,20,0,20,3,3,0,5,5,602,', 0.0, 0.0)"
    )
    cm.commit()
    cm.close()

    model, _report = import_yjk_project_to_usm(model_ydb)
    sec_map = {s.id: s for s in model.sections}
    assert sec_map["HN1000X300"].shape == "i_section"
    assert sec_map["HN1000X300"].dims == pytest.approx({"h": 1.0, "bf": 0.3, "tw": 0.019, "tf": 0.036})
    assert sec_map["HN630X200"].shape == "i_section"
    assert sec_map["HN630X200"].dims["h"] == pytest.approx(0.63)
    assert sec_map["HN630X200"].dims["bf"] == pytest.approx(0.20)
