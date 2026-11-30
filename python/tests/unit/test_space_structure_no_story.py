"""Tests ensuring space structures without floor/story concepts avoid fake stories across viewer, codes, reports, and copilot."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from structai.codes import (
    StructureSystem,
    check_displacement_ratios,
    check_story_drifts,
    infer_structure_system,
    run_code_checks,
)
from structai.report.markdown_report import build_markdown_report
from structai.usm import (
    Area,
    DisplacementResult,
    LoadPattern,
    Member,
    Meta,
    ModalResult,
    Node,
    ReactionResult,
    StoryDriftResult,
    UsmModel,
    UsmResults,
    compute_csi_axes,
    gb_concrete,
    gb_steel,
    load_usm,
    parse_section,
)
from structai.viewer.app import StructAIViewerWindow
from structai.viewer.copilot.tools import build_default_registry
from structai.viewer.picking import format_pick_summary, resolve_pick_from_cell
from structai.viewer.state import (
    ColorBy,
    ViewerFilter,
    extract_member_groups,
    extract_story_elevations,
    filter_members,
    has_story_concept,
    infer_member_group,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
GRID_36_OPT = REPO_ROOT / "output" / "grid_36x36" / "grid_36x36_opt_results.json"


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    return QApplication.instance() or QApplication([])


def _make_curved_space_grid_model(*, with_stale_drifts: bool = True) -> UsmModel:
    mat = gb_steel("Q355")
    sec_pipe = parse_section("P114x5", mat.id).model_copy(update={"id": "P114x5"})

    coords: dict[str, tuple[float, float, float]] = {
        "N_B1": (0.0, 0.0, 0.0),
        "N_B2": (6.0, 0.0, 0.4),
        "N_B3": (12.0, 0.0, 0.0),
        "N_B4": (0.0, 6.0, 0.5),
        "N_B5": (6.0, 6.0, 1.1),
        "N_B6": (12.0, 6.0, 0.5),
        "N_T1": (3.0, 3.0, 2.2),
        "N_T2": (9.0, 3.0, 2.6),
    }
    nodes = [
        Node(
            id=nid,
            xyz=xyz,
            restraint=(True, True, True, False, False, False) if nid in ("N_B1", "N_B3") else (False,) * 6,
        )
        for nid, xyz in coords.items()
    ]

    def _mem(mid: str, ni: str, nj: str, role: str = "brace") -> Member:
        return Member(
            id=mid,
            i_node=ni,
            j_node=nj,
            section_id=sec_pipe.id,
            role=role,  # type: ignore[arg-type]
            local_axes=compute_csi_axes(coords[ni], coords[nj]),
        )

    members = [
        _mem("TC_1", "N_T1", "N_T2", role="beam"),
        _mem("BC_1", "N_B1", "N_B2", role="beam"),
        _mem("BC_2", "N_B2", "N_B3", role="beam"),
        _mem("BC_3", "N_B4", "N_B5", role="beam"),
        _mem("BC_4", "N_B5", "N_B6", role="beam"),
        _mem("WD_1", "N_B1", "N_T1", role="brace"),
        _mem("WD_2", "N_B2", "N_T1", role="brace"),
        _mem("WD_3", "N_B2", "N_T2", role="brace"),
        _mem("WD_4", "N_B3", "N_T2", role="brace"),
    ]

    story_drifts = (
        {
            "WIND_X": [
                StoryDriftResult(story="Story1", direction="X", drift=0.002, z=0.4),
                StoryDriftResult(story="Story2", direction="X", drift=0.003, z=2.6),
            ]
        }
        if with_stale_drifts
        else {}
    )
    node_disps = {
        "WIND_X": {
            nid: DisplacementResult(u1=0.004, u2=0.001, u3=-0.018, r1=0.0, r2=0.0, r3=0.0)
            for nid in coords
        }
    }
    results = UsmResults(
        modal=[
            ModalResult(mode=1, period_s=0.20, frequency_hz=5.0),
            ModalResult(mode=2, period_s=0.18, frequency_hz=5.55),
            ModalResult(mode=3, period_s=0.17, frequency_hz=5.88),
        ],
        base_reactions={"WIND_X": ReactionResult(fx=10.0, fy=0.0, fz=80.0, mx=0.0, my=0.0, mz=0.0)},
        story_drifts=story_drifts,
        node_displacements=node_disps,
    )

    return UsmModel(
        meta=Meta(project="CurvedGrid_Test"),
        materials=[mat],
        sections=[sec_pipe],
        nodes=nodes,
        members=members,
        load_patterns=[LoadPattern(id="WIND_X", type="wind", self_weight_factor=0.0)],
        results=results,
    )


def _make_box_arch_truss_model() -> UsmModel:
    mat = gb_steel("Q355")
    sec_box = parse_section("B300x300x12", mat.id).model_copy(update={"id": "BOX300"})
    coords = {
        "N1": (0.0, 0.0, 0.0),
        "N2": (5.0, 0.0, 3.0),
        "N3": (10.0, 0.0, 4.5),
        "N4": (15.0, 0.0, 3.0),
        "N5": (20.0, 0.0, 0.0),
    }
    nodes = [
        Node(
            id=nid,
            xyz=xyz,
            restraint=(True, True, True, False, False, False) if nid in ("N1", "N5") else (False,) * 6,
        )
        for nid, xyz in coords.items()
    ]
    members = [
        Member(id="M1", i_node="N1", j_node="N2", section_id="BOX300", role="beam", local_axes=compute_csi_axes(coords["N1"], coords["N2"])),
        Member(id="M2", i_node="N2", j_node="N3", section_id="BOX300", role="beam", local_axes=compute_csi_axes(coords["N2"], coords["N3"])),
        Member(id="M3", i_node="N3", j_node="N4", section_id="BOX300", role="beam", local_axes=compute_csi_axes(coords["N3"], coords["N4"])),
        Member(id="M4", i_node="N4", j_node="N5", section_id="BOX300", role="beam", local_axes=compute_csi_axes(coords["N4"], coords["N5"])),
    ]
    return UsmModel(
        meta=Meta(project="BoxArchTruss"),
        materials=[mat],
        sections=[sec_box],
        nodes=nodes,
        members=members,
    )


def _make_frame_with_curved_roof() -> UsmModel:
    mat = gb_concrete("C30")
    sec_col = parse_section("500x500", mat.id).model_copy(update={"id": "C500"})
    sec_bm = parse_section("300x600", mat.id).model_copy(update={"id": "B300"})
    coords = {
        "N1": (0.0, 0.0, 0.0),
        "N2": (6.0, 0.0, 0.0),
        "N3": (0.0, 0.0, 4.0),
        "N4": (6.0, 0.0, 4.0),
        "N5": (0.0, 0.0, 8.0),
        "N6": (6.0, 0.0, 8.0),
        "N_ROOF_MID": (3.0, 0.0, 9.7),
    }
    nodes = [
        Node(id=nid, xyz=xyz, restraint=(True,) * 6 if xyz[2] == 0.0 else (False,) * 6)
        for nid, xyz in coords.items()
    ]
    members = [
        Member(id="C1", i_node="N1", j_node="N3", section_id="C500", role="column", local_axes=compute_csi_axes(coords["N1"], coords["N3"])),
        Member(id="C2", i_node="N2", j_node="N4", section_id="C500", role="column", local_axes=compute_csi_axes(coords["N2"], coords["N4"])),
        Member(id="C3", i_node="N3", j_node="N5", section_id="C500", role="column", local_axes=compute_csi_axes(coords["N3"], coords["N5"])),
        Member(id="C4", i_node="N4", j_node="N6", section_id="C500", role="column", local_axes=compute_csi_axes(coords["N4"], coords["N6"])),
        Member(id="B1", i_node="N3", j_node="N4", section_id="B300", role="beam", local_axes=compute_csi_axes(coords["N3"], coords["N4"])),
        Member(id="R1", i_node="N5", j_node="N_ROOF_MID", section_id="B300", role="brace", local_axes=compute_csi_axes(coords["N5"], coords["N_ROOF_MID"])),
        Member(id="R2", i_node="N_ROOF_MID", j_node="N6", section_id="B300", role="brace", local_axes=compute_csi_axes(coords["N_ROOF_MID"], coords["N6"])),
    ]
    return UsmModel(
        meta=Meta(project="FrameCurvedRoof"),
        materials=[mat],
        sections=[sec_col, sec_bm],
        nodes=nodes,
        members=members,
    )


class _DummyHost:
    def __init__(self, model: UsmModel) -> None:
        self._model = model

    def get_model(self) -> UsmModel:
        return self._model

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

    def set_last_code_report(self, _report: Any) -> None:
        pass


def test_space_structure_classification_and_no_story_extraction(tmp_path: Path) -> None:
    grid = _make_curved_space_grid_model(with_stale_drifts=True)
    arch = _make_box_arch_truss_model()

    assert has_story_concept(grid) is False
    assert extract_story_elevations(grid) == []
    assert has_story_concept(arch) is False
    assert extract_story_elevations(arch) == []

    assert extract_member_groups(grid) == [
        "上弦 (Top Chord)",
        "下弦 (Bottom Chord)",
        "腹杆 (Web / Diagonal)",
    ]
    assert infer_member_group(grid.members[0]) == "上弦 (Top Chord)"
    assert infer_member_group(grid.members[-1]) == "腹杆 (Web / Diagonal)"

    # Filter by spatial group
    top_only = filter_members(grid, ViewerFilter(groups=["上弦 (Top Chord)"]))
    assert [m.id for m in top_only] == ["TC_1"]

    # GB 50011 checks recognize non-story structures & skip story drift / torsion ratio
    assert infer_structure_system(grid) == StructureSystem.SPACE_GRID
    assert infer_structure_system(arch) == StructureSystem.SPACE_GRID
    assert check_story_drifts(grid, StructureSystem.SPACE_GRID) == []
    assert check_displacement_ratios(grid) == []

    report = run_code_checks(grid)
    assert report.global_summary.structure_system == StructureSystem.SPACE_GRID
    assert report.global_summary.drift_checks == []
    assert report.global_summary.disp_ratio_checks == []
    md_path = build_markdown_report(grid, report, tmp_path / "calc.md")
    md_text = md_path.read_text(encoding="utf-8")
    assert "无楼层概念" in md_text

    # Copilot get_model_summary reports spatial structure (no stories)
    reg = build_default_registry()
    outcome = reg.execute("get_model_summary", _DummyHost(grid), {})
    assert outcome.ok is True
    assert outcome.data["has_story_concept"] is False
    assert outcome.data["stories"] == []
    assert "上弦 (Top Chord)" in outcome.data["groups"]
    assert "no stories" in outcome.summary


def test_viewer_space_grid_ui_uses_spatial_groups_instead_of_stories(qapp: QApplication) -> None:
    grid = _make_curved_space_grid_model(with_stale_drifts=True)
    w = StructAIViewerWindow(model=grid, headless_test=True)
    try:
        # 1. ModelTree uses spatial groups instead of bogus Story1..StoryN
        tree = w.model_tree_panel.tree
        assert "空间分组" in tree.headerItem().text(0)
        top_labels = [tree.topLevelItem(i).text(0) for i in range(tree.topLevelItemCount())]
        assert top_labels == ["上弦 (Top Chord)", "下弦 (Bottom Chord)", "腹杆 (Web / Diagonal)"]
        assert all("Story" not in lbl and "Z=" not in lbl for lbl in top_labels)

        # 2. Filter drawer uses spatial groups and filters rendered members
        assert w.story_group.title() == "空间分组过滤"
        assert w.story_list.count() == 3
        w.story_list.item(0).setCheckState(Qt.CheckState.Unchecked)
        qapp.processEvents()
        assert "TC_1" not in w._scene.member_ids_rendered
        w._on_reset_filter()

        # 3. Plan/Elevation panel shows 标高 instead of 楼层 with zero Story labels
        assert w.plan_elev_panel.story_label is not None
        assert w.plan_elev_panel.story_label.text() == "标高"
        combo_texts = [
            w.plan_elev_panel.story_combo.itemText(i)
            for i in range(w.plan_elev_panel.story_combo.count())
        ]
        assert combo_texts
        assert all("Story" not in txt for txt in combo_texts)

        # 4. Results table column 2 is 分组 and displays spatial group names
        tbl = w.results_table_panel.table
        assert tbl.horizontalHeaderItem(2).text() == "分组"
        row_groups = {tbl.item(r, 0).text(): tbl.item(r, 2).text() for r in range(tbl.rowCount())}
        assert row_groups["TC_1"] == "上弦 (Top Chord)"
        assert row_groups["BC_1"] == "下弦 (Bottom Chord)"
        assert row_groups["WD_1"] == "腹杆 (Web / Diagonal)"

        # 5. Picking a member has story == "" and group populated, and ColorBy.STORY uses Group
        scene_grp = w.set_color_by(ColorBy.STORY)
        assert scene_grp is not None
        assert scene_grp.scalar_title == "Group"
        tc_idx = scene_grp.member_ids_rendered.index("TC_1")
        evt = resolve_pick_from_cell(grid, scene_grp, "member", tc_idx)
        assert evt.story == ""
        assert evt.group == "上弦 (Top Chord)"
        assert "Story" not in format_pick_summary(evt)
        w.handle_pick_event(evt)
        assert w.floating_inspector.pick_field_labels["story"].text() == "分组:"
        assert w.pick_labels["story"].text() == "上弦 (Top Chord)"
    finally:
        w.close()


def test_real_grid_36x36_has_no_stories(qapp: QApplication) -> None:
    if not GRID_36_OPT.is_file():
        pytest.skip("output/grid_36x36/grid_36x36_opt_results.json not present")
    model = load_usm(GRID_36_OPT)
    assert has_story_concept(model) is False
    assert extract_story_elevations(model) == []
    assert extract_member_groups(model) == [
        "上弦 (Top Chord)",
        "下弦 (Bottom Chord)",
        "腹杆 (Web / Diagonal)",
    ]

    w = StructAIViewerWindow(model=model, headless_test=True)
    try:
        assert w.model_tree_panel.tree.topLevelItemCount() == 3
        assert w.story_group.title() == "空间分组过滤"
    finally:
        w.close()


def test_building_frame_with_curved_roof_keeps_story_concept_regression(qapp: QApplication) -> None:
    model = _make_frame_with_curved_roof()
    assert has_story_concept(model) is True
    elevations = extract_story_elevations(model)
    # Must extract the 2 column story levels (4.0m, 8.0m) without creating a fake Story3 at roof apex 9.7m
    assert [name for name, _ in elevations] == ["Story1", "Story2"]
    assert [round(z, 2) for _, z in elevations] == [4.0, 8.0]

    w = StructAIViewerWindow(model=model, headless_test=True)
    try:
        assert "楼层" in w.model_tree_panel.tree.headerItem().text(0)
        assert w.story_group.title() == "楼层过滤"
        assert w.plan_elev_panel.story_label is not None
        assert w.plan_elev_panel.story_label.text() == "楼层"
        assert w.results_table_panel.table.horizontalHeaderItem(2).text() == "楼层"
        assert w.floating_inspector.pick_field_labels["story"].text() == "楼层:"
    finally:
        w.close()
