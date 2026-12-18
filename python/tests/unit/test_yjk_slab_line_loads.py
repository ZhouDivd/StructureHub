"""Tests for USM SlabLineLoad validation and YJK .ydb bidirectional slab line load support."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from structai.runners.yjk_bridge import export_ydb
from structai.usm import (
    Area,
    LoadPattern,
    Loads,
    Member,
    Meta,
    Node,
    SlabLineLoad,
    StoryDef,
    UsmModel,
    compute_csi_axes,
    gb_concrete,
    parse_section,
    save_usm,
    validate_usm,
)
from structai.yjk import import_ydb_model


def _make_slab_line_model() -> UsmModel:
    c35 = gb_concrete("C35")
    col_sec = parse_section("COL400x400", material_id="C35")
    bm_sec = parse_section("BM300x600", material_id="C35")
    slab_sec = parse_section("SLAB120", material_id="C35")

    bot_coords = [(0.0, 0.0, 0.0), (6.0, 0.0, 0.0), (6.0, 5.0, 0.0), (0.0, 5.0, 0.0)]
    top_coords = [(0.0, 0.0, 3.6), (6.0, 0.0, 3.6), (6.0, 5.0, 3.6), (0.0, 5.0, 3.6)]
    nodes: list[Node] = []
    for idx, xyz in enumerate(bot_coords, start=1):
        nodes.append(
            Node(id=f"NB{idx}", xyz=xyz, restraint=(True, True, True, True, True, True))
        )
    for idx, xyz in enumerate(top_coords, start=1):
        nodes.append(Node(id=f"NT{idx}", xyz=xyz))

    members: list[Member] = []
    for idx in range(1, 5):
        pi, pj = bot_coords[idx - 1], top_coords[idx - 1]
        members.append(
            Member(
                id=f"C{idx}",
                i_node=f"NB{idx}",
                j_node=f"NT{idx}",
                section_id=col_sec.id,
                role="column",
                local_axes=compute_csi_axes(pi, pj),
            )
        )
    for idx in range(4):
        nxt = (idx + 1) % 4
        pi, pj = top_coords[idx], top_coords[nxt]
        members.append(
            Member(
                id=f"B{idx + 1}",
                i_node=f"NT{idx + 1}",
                j_node=f"NT{nxt + 1}",
                section_id=bm_sec.id,
                role="beam",
                local_axes=compute_csi_axes(pi, pj),
            )
        )

    areas = [
        Area(
            id="S1",
            node_ids=["NT1", "NT2", "NT3", "NT4"],
            type="slab",
            thickness=0.12,
            material_id="C35",
            section_id=slab_sec.id,
        )
    ]

    return UsmModel(
        meta=Meta(project="slab_line_test", units="kN_m_C", source="test"),
        materials=[c35],
        sections=[col_sec, bm_sec, slab_sec],
        nodes=nodes,
        members=members,
        areas=areas,
        load_patterns=[
            LoadPattern(id="DEAD", type="dead", self_weight_factor=1.0),
            LoadPattern(id="LIVE", type="live", self_weight_factor=0.0),
        ],
        loads=Loads(
            slab_line=[
                SlabLineLoad(
                    area_id="S1",
                    pattern="DEAD",
                    direction="gravity",
                    p1=(1.5, 1.0),
                    p2=(4.5, 3.0),
                    val_i=12.5,
                    val_j=12.5,
                    width=0.20,
                    source_tag="arch_wall_auto",
                ),
                SlabLineLoad(
                    area_id="S1",
                    pattern="LIVE",
                    direction="gravity",
                    p1=(2.0, 0.5),
                    p2=(2.0, 4.5),
                    val_i=4.0,
                    val_j=4.0,
                    width=0.12,
                ),
            ]
        ),
        stories=[StoryDef(no=1, name="1F", std_floor_no=1, bottom_z=0.0, height=3.6)],
    )


def test_usm_slab_line_load_validation() -> None:
    model = _make_slab_line_model()
    assert validate_usm(model) == []

    bad = model.model_copy(
        update={
            "loads": Loads(
                slab_line=[
                    SlabLineLoad(
                        area_id="MISSING_SLAB",
                        pattern="MISSING_PAT",
                        p1=(1.0, 1.0),
                        p2=(1.0, 1.0),
                        val_i=5.0,
                        val_j=5.0,
                    )
                ]
            )
        }
    )
    errs = validate_usm(bad)
    assert any("MISSING_SLAB" in e for e in errs)
    assert any("MISSING_PAT" in e for e in errs)
    assert any("near-zero length" in e for e in errs)


def test_yjk_slab_line_load_export_import_roundtrip(tmp_path: Path) -> None:
    model = _make_slab_line_model()
    in_usm = tmp_path / "slab_line_rt.usm"
    save_usm(model, in_usm)
    out_ydb = tmp_path / "slab_line_rt.ydb"
    report = export_ydb(in_usm, out_ydb, mapping_path=tmp_path / "slab_line_rt.json")
    assert report.slab_count == 1
    assert report.load_count >= 2

    con = sqlite3.connect(str(out_ydb))
    try:
        sects = con.execute(
            "SELECT ID, ElementKind, ShapeVal FROM tblLoadSect WHERE ElementKind = 65"
        ).fetchall()
        assert len(sects) == 2
        segs = con.execute(
            "SELECT No, Type, ElementID, strParas1, nPtCnt FROM tblLoadSeg "
            "WHERE SectID IN (SELECT ID FROM tblLoadSect WHERE ElementKind = 65) "
            "ORDER BY No"
        ).fetchall()
        assert len(segs) == 2
        assert all(row[4] == 0 for row in segs)
    finally:
        con.close()

    imported, imp_report, _idx = import_ydb_model(out_ydb)
    assert validate_usm(imported) == []
    assert imp_report.slab_count == 1
    assert len(imported.loads.slab_line) == 2

    by_pat = {sl.pattern: sl for sl in imported.loads.slab_line}
    assert set(by_pat) == {"DEAD", "LIVE"}

    dead_sl = by_pat["DEAD"]
    assert abs(dead_sl.val_i - 12.5) < 1e-3
    assert abs(dead_sl.width - 0.20) < 1e-3
    assert abs(dead_sl.p1[0] - 1.5) < 1e-2 and abs(dead_sl.p1[1] - 1.0) < 1e-2
    assert abs(dead_sl.p2[0] - 4.5) < 1e-2 and abs(dead_sl.p2[1] - 3.0) < 1e-2

    live_sl = by_pat["LIVE"]
    assert abs(live_sl.val_i - 4.0) < 1e-3
    assert abs(live_sl.width - 0.12) < 1e-3
    assert abs(live_sl.p1[0] - 2.0) < 1e-2 and abs(live_sl.p1[1] - 0.5) < 1e-2
    assert abs(live_sl.p2[0] - 2.0) < 1e-2 and abs(live_sl.p2[1] - 4.5) < 1e-2


def test_real_dtlmodel_ydb_slab_line_loads_import() -> None:
    sample = Path(r"D:\项目文件\2026\03 钢厂改造\廊架模型\TEST\施工图\dtlmodel.ydb")
    if not sample.is_file():
        return
    model, report, _idx = import_ydb_model(sample)
    assert report.slab_count > 0
    assert len(model.loads.slab_line) >= 4
    vals = {round(sl.val_i, 2) for sl in model.loads.slab_line}
    assert 18.0 in vals
    assert all(abs(sl.width - 0.20) < 1e-3 for sl in model.loads.slab_line)
    errs = [e for e in validate_usm(model) if "SlabLineLoad" in e]
    assert errs == []
