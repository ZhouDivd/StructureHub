"""Tests for DXF/PDF architectural wall load assignment, rendering, dialog UI, and Copilot tool."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import ezdxf
from PySide6.QtWidgets import QApplication

from structai.usm import UsmModel, validate_usm
from structai.viewer.copilot.tools import build_default_registry
from structai.viewer.editor import ModelEditSession
from structai.viewer.glyphs import build_load_labels, build_loads_glyphs
from structai.viewer.layout2d import (
    UnderlayDocument,
    WorkingPlane,
    build_working_planes,
    copy_story,
    draw_beam,
    draw_column,
    draw_shear_wall,
    draw_slab,
    load_underlay,
    make_blank_usm_model,
)
from structai.viewer.layout2d.underlay_detect import WallCandidate
from structai.viewer.layout2d.wall_load_assigner import (
    ArchWallLoadConfig,
    apply_arch_wall_load_plan,
    extract_arch_wall_centerlines,
    plan_arch_wall_loads,
    suggest_arch_wall_layers,
)
from structai.viewer.layout2d.wall_load_dialog import WallLoadAssignDialog


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _add_double_wall(
    msp: Any,
    p1: tuple[float, float],
    p2: tuple[float, float],
    thick_mm: float,
    layer: str,
) -> None:
    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
    length = math.hypot(dx, dy)
    nx, ny = -dy / length, dx / length
    hw = 0.5 * thick_mm
    msp.add_line(
        (p1[0] + nx * hw, p1[1] + ny * hw),
        (p2[0] + nx * hw, p2[1] + ny * hw),
        dxfattribs={"layer": layer},
    )
    msp.add_line(
        (p1[0] - nx * hw, p1[1] - ny * hw),
        (p2[0] - nx * hw, p2[1] - ny * hw),
        dxfattribs={"layer": layer},
    )


def _build_two_bay_frame() -> tuple[ModelEditSession, WorkingPlane]:
    model = make_blank_usm_model(project="arch_wall_test")
    sess = ModelEditSession(model)
    plane = build_working_planes(sess.model)[0]  # 1F Z=3.60m, bot=0.0

    for x in (0.0, 6.0, 12.0):
        for y in (0.0, 5.0):
            draw_column(sess, plane, (x, y), section_spec="COL400x400", restraint="FIXED")

    for y in (0.0, 5.0):
        draw_beam(sess, plane, (0.0, y), (6.0, y), section_spec="BM300x600", auto_split=False)
        draw_beam(sess, plane, (6.0, y), (12.0, y), section_spec="BM300x600", auto_split=False)
    for x in (0.0, 6.0, 12.0):
        draw_beam(sess, plane, (x, 0.0), (x, 5.0), section_spec="BM300x600", auto_split=False)

    draw_shear_wall(sess, plane, (12.0, 0.0), (12.0, 5.0), thickness_m=0.25)
    draw_slab(sess, plane, [(0.0, 0.0), (6.0, 0.0), (6.0, 5.0), (0.0, 5.0)], thickness_m=0.12)
    draw_slab(sess, plane, [(6.0, 0.0), (12.0, 0.0), (12.0, 5.0), (6.0, 5.0)], thickness_m=0.12)
    return sess, plane


def _create_arch_wall_dxf(path: Path) -> Path:
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 4  # mm
    msp = doc.modelspace()
    doc.layers.add("AXIS", color=1)
    doc.layers.add("A-WALL", color=3)

    msp.add_line((0.0, 0.0), (12000.0, 0.0), dxfattribs={"layer": "AXIS"})
    # Near beam y=5.0 (300 mm inside left bay)
    _add_double_wall(msp, (1000.0, 4700.0), (5000.0, 4700.0), 200.0, "A-WALL")
    # Slab line load (700 mm away from bottom beam in left bay)
    _add_double_wall(msp, (1000.0, 700.0), (5000.0, 700.0), 150.0, "A-WALL")
    # Orthogonal wall crossing center beam x=6000 mm
    _add_double_wall(msp, (2000.0, 2500.0), (10000.0, 2500.0), 200.0, "A-WALL")
    # Wall overlapping structural shear wall at x=12000 mm
    _add_double_wall(msp, (12000.0, 500.0), (12000.0, 4500.0), 250.0, "A-WALL")
    # Skewed 45 deg wall inside right bay
    _add_double_wall(msp, (7000.0, 1000.0), (9500.0, 3500.0), 180.0, "A-WALL")

    doc.saveas(path)
    return path


def test_extract_centerlines_orthogonal_and_skewed(tmp_path: Path) -> None:
    dxf_path = _create_arch_wall_dxf(tmp_path / "arch_walls.dxf")
    ul = load_underlay(dxf_path)

    suggested = suggest_arch_wall_layers(ul)
    assert suggested == ["A-WALL"]

    cands = extract_arch_wall_centerlines(
        ul,
        ArchWallLoadConfig(layers=["A-WALL"], min_wall_thick_m=0.08, max_wall_thick_m=0.35),
    )
    assert len(cands) == 5
    thicks = sorted(round(c.thickness_m, 2) for c in cands)
    assert thicks == [0.15, 0.18, 0.2, 0.2, 0.25]


def test_wall_load_plan_500mm_threshold_orthogonal_crossing_shear_wall_and_clip() -> None:
    sess, plane = _build_two_bay_frame()
    cfg = ArchWallLoadConfig(
        unit_weight_kn_m3=7.5,
        plaster_kn_m2=0.35,
        opening_factor=0.85,
        beam_snap_tol_m=0.50,
        deduct_beam_slab_height=True,
    )
    cands = [
        # 1. Parallel 300 mm from top beam y=5.0 -> beam line load
        WallCandidate(p1_xy=(1.0, 4.7), p2_xy=(5.0, 4.7), thickness_m=0.20, layer="A-WALL"),
        # 2. Parallel 700 mm from bottom beam -> slab line load
        WallCandidate(p1_xy=(1.0, 0.7), p2_xy=(5.0, 0.7), thickness_m=0.15, layer="A-WALL"),
        # 3. Orthogonal crossing middle beam x=6.0 -> split into 2 slab line loads
        WallCandidate(p1_xy=(2.0, 2.5), p2_xy=(10.0, 2.5), thickness_m=0.20, layer="A-WALL"),
        # 4. Overlaps shear wall at x=12.0 -> skipped
        WallCandidate(p1_xy=(12.0, 0.5), p2_xy=(12.0, 4.5), thickness_m=0.25, layer="A-WALL"),
        # 5. Extends outside slab y < 0 -> clipped piece on slab + unmatched outside piece
        WallCandidate(p1_xy=(3.0, -1.5), p2_xy=(3.0, 2.0), thickness_m=0.20, layer="A-WALL"),
    ]
    plan = plan_arch_wall_loads(sess.model, None, plane, cfg, wall_candidates=cands)

    assert plan.beam_count == 1
    assert plan.slab_count == 4  # 1 (@y=0.7) + 2 (split cross x=6) + 1 (clipped y=0..2)
    assert plan.skipped_shear_wall_count == 1
    assert plan.unmatched_count == 1

    ll = plan.beam_loads[0]
    expected_beam_q = round((0.20 * 7.5 + 0.35) * (3.6 - 0.6) * 0.85, 3)
    assert abs(ll.val_i - expected_beam_q) < 1e-3
    assert abs(ll.dist_i - 1.0 / 6.0) < 1e-3
    assert abs(ll.dist_j - 5.0 / 6.0) < 1e-3

    slab_q_020 = round((0.20 * 7.5 + 0.35) * (3.6 - 0.12) * 0.85, 3)
    cross_loads = [sl for sl in plan.slab_line_loads if abs(sl.p1[1] - 2.5) < 1e-3]
    assert len(cross_loads) == 2
    assert len({sl.area_id for sl in cross_loads}) == 2
    assert all(abs(sl.val_i - slab_q_020) < 1e-3 for sl in cross_loads)


def test_apply_replace_preserves_manual_undo_redo_and_standard_floor_sync() -> None:
    sess, plane = _build_two_bay_frame()
    beam_id = next(m.id for m in sess.model.members if m.role == "beam")
    sess.add_line_load(beam_id, "DEAD", direction="gravity", values=(5.0, 5.0))
    assert any(ll.source_tag == "" and ll.val_i == 5.0 for ll in sess.model.loads.line)

    cfg = ArchWallLoadConfig(replace_existing_auto=True)
    cands = [
        WallCandidate(p1_xy=(1.0, 4.7), p2_xy=(5.0, 4.7), thickness_m=0.20, layer="A-WALL"),
        WallCandidate(p1_xy=(1.0, 1.5), p2_xy=(5.0, 1.5), thickness_m=0.20, layer="A-WALL"),
    ]
    plan = plan_arch_wall_loads(sess.model, None, plane, cfg, wall_candidates=cands)
    apply_arch_wall_load_plan(sess, plane, plan, cfg)
    assert validate_usm(sess.model) == []
    assert len(sess.model.loads.slab_line) == 1
    assert any(ll.source_tag == "" and ll.val_i == 5.0 for ll in sess.model.loads.line)

    # Re-applying replaces previous auto wall loads cleanly while preserving manual line load
    apply_arch_wall_load_plan(sess, plane, plan, cfg)
    assert len(sess.model.loads.slab_line) == 1
    assert sum(1 for ll in sess.model.loads.line if ll.source_tag == "arch_wall_auto") == 1
    assert any(ll.source_tag == "" and ll.val_i == 5.0 for ll in sess.model.loads.line)

    assert sess.undo() is not None
    assert sess.redo() is not None
    assert len(sess.model.loads.slab_line) == 1

    # Copying story with include_loads clones SlabLineLoad onto target story
    created = copy_story(
        sess,
        source_story_no=1,
        create_new_count=1,
        include_loads=True,
        link_standard_floor=True,
    )
    assert len(created) == 1
    assert len(sess.model.loads.slab_line) == 2
    assert validate_usm(sess.model) == []


def test_render_3d_glyphs_2d_dialog_and_copilot_tool(tmp_path: Path) -> None:
    _ensure_qapp()
    dxf_path = _create_arch_wall_dxf(tmp_path / "dialog_walls.dxf")
    ul = load_underlay(dxf_path)
    sess, plane = _build_two_bay_frame()

    previews: list[Any] = []
    dlg = WallLoadAssignDialog(
        sess.model,
        ul,
        plane,
        on_preview=previews.append,
    )
    try:
        assert "A-WALL" in dlg.selected_layers()
        plan = dlg.run_preview()
        assert len(previews) == 1
        assert plan.beam_count >= 1
        assert plan.slab_count >= 3
        assert dlg.preview_table.rowCount() >= 4
    finally:
        dlg.close()

    # Run Copilot tool directly
    class _Host:
        def __init__(self, s: ModelEditSession, underlay: UnderlayDocument, pl: WorkingPlane) -> None:
            self._s = s
            self._ul = underlay
            self._pl = pl
            self.notes: list[str] = []

        def get_model(self) -> UsmModel:
            return self._s.model

        def get_edit_session(self) -> ModelEditSession:
            return self._s

        def get_selection(self) -> list[tuple[str, str]]:
            return []

        def get_underlay(self) -> UnderlayDocument:
            return self._ul

        def get_layout2d_plane(self) -> WorkingPlane:
            return self._pl

        def notify_model_edited(self, note: str, *, full_rebuild: bool = False) -> None:
            self.notes.append(note)

    host = _Host(sess, ul, plane)
    reg = build_default_registry()
    outcome = reg.execute("layout2d_auto_assign_wall_loads", host, {"beam_snap_tol_mm": 500})
    assert outcome.ok is True
    assert outcome.data["beam_count"] >= 1
    assert outcome.data["slab_count"] >= 3
    assert len(sess.model.loads.slab_line) == outcome.data["slab_count"]

    # 3D load glyphs & labels render cleanly with SlabLineLoad present
    glyph_mesh = build_loads_glyphs(sess.model, span=12.0, active_pattern="DEAD")
    assert glyph_mesh is not None and glyph_mesh.n_cells > 0
    pos, texts = build_load_labels(sess.model, active_pattern="DEAD")
    assert len(pos) == len(texts) and any("kN/m" in t for t in texts)

    # Drawer exposes architectural wall load button without adding a top-bar button
    from structai.viewer.layout2d import Layout2DPanel

    panel = Layout2DPanel()
    panel.sync_from_model(sess.model, sess)
    try:
        assert not hasattr(panel, "top_wall_load_btn")
        assert panel.wall_load_btn.text() == "建筑墙自动导荷..."
    finally:
        panel.close()
