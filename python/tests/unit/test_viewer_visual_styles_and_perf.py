"""Unit tests for Revit visual styles, I-section/thick-slab geometry, caching, and LOD."""

from __future__ import annotations

import numpy as np
import pytest
import pyvista as pv
from PySide6.QtWidgets import QApplication

from structai.usm import (
    Area,
    Member,
    Meta,
    Node,
    Section,
    UsmModel,
    compute_csi_axes,
    gb_concrete,
    gb_steel,
    parse_section,
)
from structai.viewer.app import StructAIViewerWindow
from structai.viewer.mesh_builders import (
    build_areas_mesh,
    build_extruded_members_mesh,
    split_extruded_mesh_by_material,
)
from structai.viewer.render import populate_plotter
from structai.viewer.scene import SceneGeometryCache, build_scene, clear_scene_geometry_cache
from structai.viewer.state import ColorBy, DisplayOptions, ViewerFilter, ViewerMode, VisualStyle


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def _make_mixed_bay_model() -> UsmModel:
    mat_c = gb_concrete("C35")
    mat_s = gb_steel("Q355")
    sec_col = Section(id="COL500x500", shape="rect", dims={"b": 0.5, "h": 0.5}, material_id=mat_c.id)
    sec_bm = parse_section("HN600x200x11x17", mat_s.id).model_copy(update={"id": "HN600x200"})
    nodes = [
        Node(id="N1", xyz=(0.0, 0.0, 0.0), restraint=(True,) * 6),
        Node(id="N2", xyz=(6.0, 0.0, 0.0), restraint=(True,) * 6),
        Node(id="N3", xyz=(6.0, 5.0, 0.0), restraint=(True,) * 6),
        Node(id="N4", xyz=(0.0, 5.0, 0.0), restraint=(True,) * 6),
        Node(id="N5", xyz=(0.0, 0.0, 4.0)),
        Node(id="N6", xyz=(6.0, 0.0, 4.0)),
        Node(id="N7", xyz=(6.0, 5.0, 4.0)),
        Node(id="N8", xyz=(0.0, 5.0, 4.0)),
    ]
    members = [
        Member(
            id="C1",
            role="column",
            i_node="N1",
            j_node="N5",
            section_id=sec_col.id,
            local_axes=compute_csi_axes((0.0, 0.0, 0.0), (0.0, 0.0, 4.0)),
        ),
        Member(
            id="C2",
            role="column",
            i_node="N2",
            j_node="N6",
            section_id=sec_col.id,
            local_axes=compute_csi_axes((6.0, 0.0, 0.0), (6.0, 0.0, 4.0)),
        ),
        Member(
            id="B1",
            role="beam",
            i_node="N5",
            j_node="N6",
            section_id=sec_bm.id,
            cardinal_point=8,
            local_axes=compute_csi_axes((0.0, 0.0, 4.0), (6.0, 0.0, 4.0)),
        ),
    ]
    areas = [
        Area(
            id="S1",
            node_ids=["N5", "N6", "N7", "N8"],
            type="slab",
            thickness=0.16,
            material_id=mat_c.id,
            section_id="SLAB_160",
        ),
        Area(
            id="W1",
            node_ids=["N1", "N4", "N8", "N5"],
            type="wall",
            thickness=0.30,
            material_id=mat_c.id,
            section_id="WALL_300",
        ),
    ]
    return UsmModel(
        meta=Meta(project="revit_style_test", units="kN_m_C"),
        materials=[mat_c, mat_s],
        sections=[sec_col, sec_bm],
        nodes=nodes,
        members=members,
        areas=areas,
    )


def test_i_section_fine_vs_coarse_lod() -> None:
    model = _make_mixed_bay_model()
    node_map = {n.id: n for n in model.nodes}
    sec_map = {s.id: s for s in model.sections}
    mat_map = {m.id: m for m in model.materials}

    fine = build_extruded_members_mesh(
        model.members, node_map, sec_map, material_map=mat_map, detail_level="fine"
    )
    coarse = build_extruded_members_mesh(
        model.members, node_map, sec_map, material_map=mat_map, detail_level="coarse"
    )
    assert fine is not None and coarse is not None
    # 2 concrete rect cols * 6 quads + 1 steel I-beam * 18 quads = 30 cells
    assert fine.n_cells == 2 * 6 + 1 * 18
    assert coarse.n_cells == 3 * 6
    assert "member_index" in fine.cell_data and "material_code" in fine.cell_data

    batches = split_extruded_mesh_by_material(fine)
    assert set(batches.keys()) == {"concrete", "steel"}
    assert batches["concrete"].n_cells == 12
    assert batches["steel"].n_cells == 18
    assert np.all(batches["steel"].cell_data["member_index"] == 2)


def test_extruded_thick_slabs_and_walls() -> None:
    model = _make_mixed_bay_model()
    node_map = {n.id: n for n in model.nodes}

    flat = build_areas_mesh(model.areas, node_map, extrude_thickness=False)
    solid = build_areas_mesh(model.areas, node_map, extrude_thickness=True)
    assert flat is not None and solid is not None
    assert flat.n_cells == 2
    # Each 4-gon solid emits top + bottom + 4 sides = 6 cells
    assert solid.n_cells == 12
    assert "area_index" in solid.cell_data
    assert set(solid.cell_data["area_index"].tolist()) == {0, 1}

    # Slab S1 at z=4.0 with t=0.16 extrudes downward to [3.84, 4.0]; wall W1 along x=0 offsets +-0.15
    assert solid.bounds[0] == pytest.approx(-0.15, abs=1e-4)
    assert solid.bounds[5] == pytest.approx(4.0, abs=1e-4)


def test_four_visual_styles_render_offscreen() -> None:
    model = _make_mixed_bay_model()
    for style in (
        VisualStyle.WIREFRAME,
        VisualStyle.HIDDEN_LINE,
        VisualStyle.SHADED,
        VisualStyle.REALISTIC,
    ):
        opts = DisplayOptions(
            mode=ViewerMode.MODEL,
            visual_style=style,
            background_color="#eef2f6",
            enable_ssao=True,
        )
        sc = build_scene(model, opts)
        pl = pv.Plotter(off_screen=True, window_size=(320, 240))
        try:
            actors = populate_plotter(pl, model, sc, opts)
            assert "member" in actors
            if style == VisualStyle.WIREFRAME:
                assert sc.member_solids is None
            else:
                assert sc.member_solids is not None
                assert "area" in actors
            if style in (VisualStyle.SHADED, VisualStyle.REALISTIC):
                assert "member_steel" in actors and "member_concrete" in actors
            pl.render()
        finally:
            pl.close()


def test_scene_geometry_cache_hit_and_invalidation() -> None:
    clear_scene_geometry_cache()
    cache = SceneGeometryCache(max_entries=4)
    model = _make_mixed_bay_model()

    sc1 = build_scene(
        model,
        DisplayOptions(mode=ViewerMode.MODEL, visual_style=VisualStyle.SHADED, color_by=ColorBy.ROLE),
        geometry_cache=cache,
    )
    assert sc1.stats["cache_hit"] is False

    # ColorBy switch reuses cached solid/line geometry with zero vertex rebuild
    sc2 = build_scene(
        model,
        DisplayOptions(mode=ViewerMode.MODEL, visual_style=VisualStyle.REALISTIC, color_by=ColorBy.SECTION),
        geometry_cache=cache,
    )
    assert sc2.stats["cache_hit"] is True
    assert "category_code" in sc2.member_solids.cell_data

    # Filter change misses cache cleanly
    sc3 = build_scene(
        model,
        DisplayOptions(mode=ViewerMode.MODEL, visual_style=VisualStyle.SHADED, color_by=ColorBy.ROLE),
        flt=ViewerFilter(roles=["beam"]),
        geometry_cache=cache,
    )
    assert sc3.stats["cache_hit"] is False
    assert sc3.member_ids_rendered == ["B1"]


def test_viewer_hud_visual_style_switcher() -> None:
    _ensure_qapp()
    win = StructAIViewerWindow(headless_test=True)
    try:
        win.load_model(_make_mixed_bay_model())
        idx = win.visual_style_combo.findData(VisualStyle.REALISTIC.value)
        assert idx >= 0
        win.visual_style_combo.setCurrentIndex(idx)
        assert win._options.visual_style == VisualStyle.REALISTIC
        assert win._options.show_extruded_sections is True

        wf_idx = win.visual_style_combo.findData(VisualStyle.WIREFRAME.value)
        win.visual_style_combo.setCurrentIndex(wf_idx)
        assert win._options.visual_style == VisualStyle.WIREFRAME
        assert win._options.show_extruded_sections is False
    finally:
        win.close()


def test_scene_geometry_cache_invalidates_on_middle_member_section_replace() -> None:
    from structai.viewer.editor import ModelEditSession
    from structai.viewer.layout2d import (
        ensure_stories,
        generate_orthogonal_frame_grid,
        make_blank_usm_model,
    )

    _ensure_qapp()
    clear_scene_geometry_cache()
    base = make_blank_usm_model("sec_cache_repro")
    sess = ModelEditSession(base)
    generate_orthogonal_frame_grid(
        sess,
        x_spans=[6.0, 6.0],
        y_spans=[6.0],
        story_heights=[4.0, 4.0],
        beam_section="BEAM300x600",
    )
    sess.model.stories = ensure_stories(sess.model)
    big_sec = parse_section("BEAM500x1200", "C30").model_copy(update={"id": "BEAM500x1200"})
    sess.model.sections.append(big_sec)
    assert len(sess.model.members) > 10

    # Target a middle-index beam (neither in [:3] nor [-3:])
    mid_beam = next(m for m in sess.model.members[3:-3] if m.role == "beam")

    win = StructAIViewerWindow(model=sess.model, headless_test=True)
    try:
        assert win._scene is not None and win._scene.member_solids is not None
        z_min_before = float(win._scene.member_solids.bounds[4])

        replaced = win.replace_section_for_objects("member", [mid_beam.id], "BEAM500x1200")
        assert replaced == 1
        assert win._scene is not None and win._scene.member_solids is not None
        assert win._scene.stats["cache_hit"] is False
        assert float(win._scene.member_solids.bounds[5]) >= z_min_before

        sc_fresh = build_scene(
            win._model,
            DisplayOptions(
                mode=ViewerMode.MODEL,
                visual_style=VisualStyle.SHADED,
                color_by=ColorBy.ROLE,
            ),
            geometry_cache=SceneGeometryCache(max_entries=0),
        )
        assert sc_fresh.member_solids is not None
        assert win._scene.member_solids.bounds == pytest.approx(sc_fresh.member_solids.bounds)
    finally:
        win.close()


def test_close_project_button_and_action_resets_workbench() -> None:
    _ensure_qapp()
    win = StructAIViewerWindow(model=_make_mixed_bay_model(), headless_test=True)
    try:
        assert win._model is not None
        assert win.edit_session is not None
        assert hasattr(win.header_bar, "close_btn")
        assert hasattr(win, "action_close")

        win.header_bar.close_btn.click()
        assert win._model is None
        assert win._model_path is None
        assert win.edit_session is None
        assert win._scene is None
        assert win.windowTitle() == "StructAI 3D Workbench"
        assert win.model_tree_panel.tree.topLevelItemCount() == 0

        # Clicking close again when no model is open is a safe no-op
        win.header_bar.close_btn.click()
        assert win._model is None
        assert pytest.approx(0.0) == 0.0
    finally:
        win.close()
