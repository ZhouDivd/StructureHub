"""Unit tests for Copilot story tools (`create_story`, `copy_story`, `assemble_stories`)
and YJK `.ydb` reverse-import `UsmModel.stories` / `std_floor_no` recovery.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pytest

from structai.usm import (
    Area,
    AreaLoad,
    LoadPattern,
    Loads,
    Member,
    Meta,
    Node,
    StoryDef,
    UsmModel,
    compute_csi_axes,
    gb_concrete,
    load_usm,
    parse_section,
    validate_usm,
)
from structai.viewer.copilot.tools import build_default_registry
from structai.viewer.editor import ModelEditSession
from structai.yjk import import_ydb_model, import_yjk_project_to_usm


class _FakeStoryCopilotHost:
    def __init__(self, model: UsmModel | None) -> None:
        self.session: ModelEditSession | None = ModelEditSession(model) if model is not None else None
        self.model_path: Path | None = Path("C:/Temp/story_copilot_test.usm")
        self.selection: list[tuple[str, str]] = []
        self.display_state: dict[str, Any] = {"mode": "model"}
        self.last_report: Any | None = None
        self.edited_notifications: list[tuple[str, bool]] = []
        self.loaded_usm_paths: list[str] = []

    def get_model(self) -> UsmModel | None:
        return self.session.model if self.session is not None else None

    def get_model_path(self) -> Path | None:
        return self.model_path

    def get_edit_session(self) -> ModelEditSession | None:
        return self.session

    def get_selection(self) -> list[tuple[str, str]]:
        return list(self.selection)

    def get_display_state(self) -> dict[str, Any]:
        return dict(self.display_state)

    def get_last_code_report(self) -> Any | None:
        return self.last_report

    def set_last_code_report(self, report: Any) -> None:
        self.last_report = report

    def apply_viewport_focus(self, **_kwargs: Any) -> None:
        return None

    def notify_model_edited(self, label: str, *, full_rebuild: bool = False) -> None:
        self.edited_notifications.append((label, full_rebuild))

    def trigger_etabs_solve(self) -> str:
        return ""

    def trigger_report_build(self, output_dir: str | None = None) -> str:
        return ""

    def load_usm_file(self, path: str | Path) -> None:
        self.loaded_usm_paths.append(str(path))


def _make_single_story_building() -> UsmModel:
    mat = gb_concrete("C35")
    col_sec = parse_section("COL500x500", mat.id)
    bm_sec = parse_section("BM300x600", mat.id)
    slab_sec = parse_section("SLAB120", mat.id)

    nodes = [
        Node(id="N1", xyz=(0.0, 0.0, 0.0), restraint=(True,) * 6),
        Node(id="N2", xyz=(6.0, 0.0, 0.0), restraint=(True,) * 6),
        Node(id="N3", xyz=(6.0, 6.0, 0.0), restraint=(True,) * 6),
        Node(id="N4", xyz=(0.0, 6.0, 0.0), restraint=(True,) * 6),
        Node(id="N5", xyz=(0.0, 0.0, 4.0)),
        Node(id="N6", xyz=(6.0, 0.0, 4.0)),
        Node(id="N7", xyz=(6.0, 6.0, 4.0)),
        Node(id="N8", xyz=(0.0, 6.0, 4.0)),
    ]
    members = [
        Member(
            id=f"C{i}",
            i_node=f"N{i}",
            j_node=f"N{i + 4}",
            section_id=col_sec.id,
            role="column",
            local_axes=compute_csi_axes(nodes[i - 1].xyz, nodes[i + 3].xyz),
            group="1F",
        )
        for i in range(1, 5)
    ] + [
        Member(
            id="B1",
            i_node="N5",
            j_node="N6",
            section_id=bm_sec.id,
            role="beam",
            local_axes=compute_csi_axes(nodes[4].xyz, nodes[5].xyz),
            group="1F",
        ),
        Member(
            id="B2",
            i_node="N6",
            j_node="N7",
            section_id=bm_sec.id,
            role="beam",
            local_axes=compute_csi_axes(nodes[5].xyz, nodes[6].xyz),
            group="1F",
        ),
        Member(
            id="B3",
            i_node="N7",
            j_node="N8",
            section_id=bm_sec.id,
            role="beam",
            local_axes=compute_csi_axes(nodes[6].xyz, nodes[7].xyz),
            group="1F",
        ),
        Member(
            id="B4",
            i_node="N8",
            j_node="N5",
            section_id=bm_sec.id,
            role="beam",
            local_axes=compute_csi_axes(nodes[7].xyz, nodes[4].xyz),
            group="1F",
        ),
    ]
    areas = [
        Area(
            id="S1",
            node_ids=["N5", "N6", "N7", "N8"],
            type="slab",
            thickness=0.12,
            material_id=mat.id,
            section_id=slab_sec.id,
        )
    ]
    stories = [
        StoryDef(no=1, name="1F", std_floor_no=1, bottom_z=0.0, height=4.0, is_basement=False)
    ]
    return UsmModel(
        meta=Meta(project="StoryCopilotTest", units="kN_m_C"),
        materials=[mat],
        sections=[col_sec, bm_sec, slab_sec],
        nodes=nodes,
        members=members,
        areas=areas,
        load_patterns=[LoadPattern(id="DEAD", type="dead", self_weight_factor=1.0)],
        loads=Loads(area=[AreaLoad(area_id="S1", pattern="DEAD", direction="gravity", value=2.5)]),
        stories=stories,
    )


def test_copilot_story_tools_create_copy_assemble_and_undo() -> None:
    reg = build_default_registry()
    host = _FakeStoryCopilotHost(_make_single_story_building())
    assert host.session is not None

    # 1. create_story: top + copy_verticals=True, and basement
    res_top = reg.execute(
        "create_story",
        host,
        {"name": "2F", "height": 3.6, "position": "top", "copy_verticals": True},
    )
    assert res_top.ok is True and res_top.undoable is True
    assert res_top.data["story_count"] == 2
    assert res_top.data["created_story"]["name"] == "2F"
    assert res_top.data["created_story"]["bottom_z"] == pytest.approx(4.0)
    assert res_top.data["created_story"]["top_z"] == pytest.approx(7.6)
    assert host.edited_notifications[-1][1] is True
    assert sum(1 for m in host.session.model.members if m.role == "column") == 8

    res_b1 = reg.execute(
        "create_story",
        host,
        {"name": "B1", "height": 4.5, "position": "basement", "copy_verticals": True, "std_floor_no": 10},
    )
    assert res_b1.ok is True and res_b1.undoable is True
    assert res_b1.data["story_count"] == 3
    assert [s["name"] for s in res_b1.data["stories"]] == ["B1", "1F", "2F"]
    assert res_b1.data["created_story"]["is_basement"] is True
    assert res_b1.data["created_story"]["bottom_z"] == pytest.approx(-4.5)
    assert res_b1.data["created_story"]["std_floor_no"] == 10
    assert validate_usm(host.session.model) == []

    # Undo B1 restores 2-story state cleanly
    assert host.session.undo() is True
    assert [s.name for s in host.session.model.stories] == ["1F", "2F"]

    # 2. copy_story: copy 1F (no=1) to existing 2F (no=2) AND create 2 new stories linked as standard floor
    res_copy = reg.execute(
        "copy_story",
        host,
        {
            "source_story_no": 1,
            "target_story_nos": [2],
            "create_new_count": 2,
            "new_height": 3.6,
            "include_roles": ["column", "beam"],
            "include_slabs": True,
            "include_loads": True,
            "link_standard_floor": True,
        },
    )
    assert res_copy.ok is True and res_copy.undoable is True
    assert res_copy.data["story_count"] == 4
    assert len(res_copy.data["copied_stories"]) == 3
    assert all(s["std_floor_no"] == 1 for s in res_copy.data["stories"])
    assert host.edited_notifications[-1][1] is True
    assert len(host.session.model.areas) == 4
    assert len(host.session.model.loads.area) == 4
    assert validate_usm(host.session.model) == []

    # Undo copy_story
    assert host.session.undo() is True
    assert len(host.session.model.stories) == 2

    # 3. assemble_stories: rebuild full building stack with basement + 1F + repeated 2F..4F
    res_asm = reg.execute(
        "assemble_stories",
        host,
        {
            "base_elevation_m": -4.5,
            "rows": [
                {
                    "name": "B1",
                    "std_floor_no": 1,
                    "height": 4.5,
                    "repeat_count": 1,
                    "is_basement": True,
                    "source_story_no": 1,
                },
                {
                    "name": "1F",
                    "std_floor_no": 2,
                    "height": 4.2,
                    "repeat_count": 1,
                    "is_basement": False,
                    "source_story_no": 1,
                },
                {
                    "name": "2F",
                    "std_floor_no": 3,
                    "height": 3.6,
                    "repeat_count": 3,
                    "is_basement": False,
                    "source_story_no": 1,
                },
            ],
            "include_loads": True,
        },
    )
    assert res_asm.ok is True and res_asm.undoable is True
    assert res_asm.data["story_count"] == 5
    assert res_asm.data["std_floor_count"] == 3
    assert host.edited_notifications[-1][1] is True
    stories = host.session.model.stories
    assert [s.name for s in stories] == ["B1", "1F", "2F", "3F", "4F"]
    assert [s.bottom_z for s in stories] == pytest.approx([-4.5, 0.0, 4.2, 7.8, 11.4])
    assert [s.height for s in stories] == pytest.approx([4.5, 4.2, 3.6, 3.6, 3.6])
    assert [s.std_floor_no for s in stories] == [1, 2, 3, 3, 3]
    assert [s.is_basement for s in stories] == [True, False, False, False, False]
    assert validate_usm(host.session.model) == []

    # Undo assemble_stories restores previous 2-story model
    assert host.session.undo() is True
    assert len(host.session.model.stories) == 2


def _create_five_story_ydb(db_path: Path, *, include_stdflr_no: bool = True) -> Path:
    conn = sqlite3.connect(str(db_path))
    std_cols = (
        "ID INTEGER PRIMARY KEY, No_ INTEGER, Height INTEGER"
        if include_stdflr_no
        else "ID INTEGER PRIMARY KEY, Height INTEGER"
    )
    conn.executescript(
        f"""
        CREATE TABLE tblProjectPara (ID INTEGER PRIMARY KEY, ParaVal TEXT);
        CREATE TABLE tblStdFlr ({std_cols});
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
    if include_stdflr_no:
        conn.execute("INSERT INTO tblStdFlr VALUES (1, 1, 4500)")
        conn.execute("INSERT INTO tblStdFlr VALUES (2, 2, 3600)")
    else:
        conn.execute("INSERT INTO tblStdFlr VALUES (1, 4500)")
        conn.execute("INSERT INTO tblStdFlr VALUES (2, 3600)")

    # B1 (StdFlrID=1) + 1F..4F (StdFlrID=2)
    conn.execute("INSERT INTO tblFloor VALUES (1, 1, 'B1', 1, -4500.0, 4500.0)")
    conn.execute("INSERT INTO tblFloor VALUES (2, 2, '1F', 2, 0.0, 4200.0)")
    conn.execute("INSERT INTO tblFloor VALUES (3, 3, '2F', 2, 4200.0, 3600.0)")
    conn.execute("INSERT INTO tblFloor VALUES (4, 4, '3F', 2, 7800.0, 3600.0)")
    conn.execute("INSERT INTO tblFloor VALUES (5, 5, '4F', 2, 11400.0, 3600.0)")
    conn.execute("INSERT INTO tblProjectPara VALUES (104, '1')")

    conn.execute("INSERT INTO tblColSect VALUES (101, 1, '', 6, 1, '1,500,500,6,101,', 500.0, 500.0)")
    conn.execute("INSERT INTO tblBeamSect VALUES (201, 1, '', 6, 1, '1,300,600,6,201,', 300.0, 600.0)")

    pts = [(0.0, 0.0), (6000.0, 0.0), (6000.0, 6000.0), (0.0, 6000.0)]
    jt_id = 1
    grid_id = 1
    col_id = 1
    beam_id = 1
    for sf_id in (1, 2):
        sf_jts: list[int] = []
        for idx, (x, y) in enumerate(pts, start=1):
            conn.execute("INSERT INTO tblJoint VALUES (?, ?, ?, ?, ?, 0.0)", (jt_id, idx, sf_id, x, y))
            conn.execute(
                "INSERT INTO tblColSeg VALUES (?, ?, ?, 101, ?, 0.0, 0.0)",
                (col_id, idx, sf_id, jt_id),
            )
            sf_jts.append(jt_id)
            jt_id += 1
            col_id += 1
        for idx in range(4):
            j1 = sf_jts[idx]
            j2 = sf_jts[(idx + 1) % 4]
            conn.execute("INSERT INTO tblGrid VALUES (?, ?, ?, ?, ?)", (grid_id, idx + 1, sf_id, j1, j2))
            conn.execute(
                "INSERT INTO tblBeamSeg VALUES (?, ?, ?, 201, ?, 0.0, 0.0, 0.0)",
                (beam_id, idx + 1, sf_id, grid_id),
            )
            grid_id += 1
            beam_id += 1

    conn.commit()
    conn.close()
    return db_path


def test_ydb_reverse_import_recovers_stories_and_std_floors(tmp_path: Path) -> None:
    ydb_path = _create_five_story_ydb(tmp_path / "five_story.ydb", include_stdflr_no=True)

    # 1. Direct importer API
    model, report, _index = import_ydb_model(ydb_path)
    assert validate_usm(model) == []
    assert report.story_count == 5
    assert report.column_count == 20
    assert report.beam_count == 20
    assert report.preprocess_params["basement_floors"] == 1

    assert len(model.stories) == 5
    assert [s.no for s in model.stories] == [1, 2, 3, 4, 5]
    assert [s.name for s in model.stories] == ["B1", "1F", "2F", "3F", "4F"]
    assert [s.bottom_z for s in model.stories] == pytest.approx([-4.5, 0.0, 4.2, 7.8, 11.4])
    assert [s.height for s in model.stories] == pytest.approx([4.5, 4.2, 3.6, 3.6, 3.6])
    assert [s.std_floor_no for s in model.stories] == [1, 2, 2, 2, 2]
    assert [s.is_basement for s in model.stories] == [True, False, False, False, False]

    # 2. Copilot yjk_import_ydb tool round-trip
    reg = build_default_registry()
    host = _FakeStoryCopilotHost(None)
    out_usm = tmp_path / "imported_five.usm"
    out = reg.execute(
        "yjk_import_ydb",
        host,
        {"ydb_path": str(ydb_path), "output_usm_path": str(out_usm)},
    )
    assert out.ok is True
    assert out.data["story_count"] == 5
    loaded = load_usm(out_usm)
    assert loaded.stories == model.stories


def test_ydb_reverse_import_legacy_stdflr_no_fallback_and_para104_basement(tmp_path: Path) -> None:
    ydb_path = _create_five_story_ydb(tmp_path / "legacy_no.ydb", include_stdflr_no=False)
    # Also test LevelB >= 0 for story 1 while tblProjectPara ID=104 marks 1 basement floor
    conn = sqlite3.connect(str(ydb_path))
    conn.execute("UPDATE tblFloor SET LevelB=0.0 WHERE No_=1")
    conn.execute("UPDATE tblFloor SET LevelB=4500.0 WHERE No_=2")
    conn.execute("UPDATE tblFloor SET LevelB=8700.0 WHERE No_=3")
    conn.execute("UPDATE tblFloor SET LevelB=12300.0 WHERE No_=4")
    conn.execute("UPDATE tblFloor SET LevelB=15900.0 WHERE No_=5")
    conn.commit()
    conn.close()

    model, report = import_yjk_project_to_usm(ydb_path)
    assert validate_usm(model) == []
    assert report.story_count == 5
    assert [s.std_floor_no for s in model.stories] == [1, 2, 2, 2, 2]
    assert [s.is_basement for s in model.stories] == [True, False, False, False, False]
