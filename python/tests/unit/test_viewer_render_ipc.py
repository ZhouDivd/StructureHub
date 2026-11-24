"""Unit tests for viewer picking, TCP IPC bridge, and offscreen PyVista/Pillow rendering."""

from __future__ import annotations

import json
import socket
from pathlib import Path

import numpy as np
import pytest
import pyvista as pv
from PIL import Image

from structai.usm import (
    Area,
    DisplacementResult,
    LocalAxes,
    Material,
    Member,
    MemberForceResult,
    Meta,
    Node,
    Section,
    StoryDriftResult,
    UsmModel,
    UsmResults,
)
from structai.viewer import render as render_mod
from structai.viewer.ipc import (
    ViewerCommand,
    ViewerEvent,
    ViewerIpcBridge,
    parse_viewer_command,
    serialize_viewer_event,
)
from structai.viewer.picking import format_pick_summary, resolve_pick_from_cell
from structai.viewer.render import (
    apply_camera_preset,
    find_cjk_font_path,
    overlay_chinese_banner,
    populate_plotter,
    render_deformed_animation,
    render_multiview_grid,
    render_snapshot,
)
from structai.viewer.state import (
    BACKGROUND_PRESETS,
    CameraPreset,
    DisplayOptions,
    SceneBuildResult,
    ViewerFilter,
    ViewerMode,
    compute_model_bounds,
    is_light_background,
    resolve_background_color,
)


def _sample_usm_model() -> UsmModel:
    col_axes = LocalAxes(e1=(0.0, 0.0, 1.0), e2=(1.0, 0.0, 0.0), e3=(0.0, 1.0, 0.0))
    beam_axes = LocalAxes(e1=(1.0, 0.0, 0.0), e2=(0.0, 0.0, 1.0), e3=(0.0, -1.0, 0.0))
    return UsmModel(
        meta=Meta(project="ViewerTestFrame"),
        materials=[
            Material(id="C30", type="concrete", grade="C30", e=3.0e7, nu=0.2, density=25.0, fc=14.3),
        ],
        sections=[
            Section(id="COL400", shape="rect", dims={"b": 0.4, "h": 0.4}, material_id="C30"),
            Section(id="BM300x600", shape="rect", dims={"b": 0.3, "h": 0.6}, material_id="C30"),
            Section(id="SLAB150", shape="slab", dims={"thickness": 0.15}, material_id="C30"),
        ],
        nodes=[
            Node(id="N1", xyz=(0.0, 0.0, 0.0), restraint=(True, True, True, True, True, True)),
            Node(id="N2", xyz=(6.0, 0.0, 0.0), restraint=(True, True, True, True, True, True)),
            Node(id="N3", xyz=(6.0, 4.0, 0.0), restraint=(True, True, True, True, True, True)),
            Node(id="N4", xyz=(0.0, 4.0, 0.0), restraint=(True, True, True, True, True, True)),
            Node(id="N5", xyz=(0.0, 0.0, 3.6)),
            Node(id="N6", xyz=(6.0, 0.0, 3.6)),
            Node(id="N7", xyz=(6.0, 4.0, 3.6)),
            Node(id="N8", xyz=(0.0, 4.0, 3.6)),
        ],
        members=[
            Member(
                id="C1",
                i_node="N1",
                j_node="N5",
                section_id="COL400",
                role="column",
                local_axes=col_axes,
            ),
            Member(
                id="B1",
                i_node="N5",
                j_node="N6",
                section_id="BM300x600",
                role="beam",
                local_axes=beam_axes,
            ),
        ],
        areas=[
            Area(
                id="A1",
                node_ids=["N5", "N6", "N7", "N8"],
                type="slab",
                thickness=0.15,
                material_id="C30",
                section_id="SLAB150",
            )
        ],
        results=UsmResults(
            story_drifts={
                "WIND_X": [StoryDriftResult(story="Story1", direction="X", drift=0.0012, z=3.6)],
            },
            node_displacements={
                "WIND_X": {
                    "N1": DisplacementResult(u1=0.0, u2=0.0, u3=0.0, r1=0.0, r2=0.0, r3=0.0),
                    "N5": DisplacementResult(u1=0.012, u2=0.003, u3=-0.001, r1=0.0, r2=0.0, r3=0.0),
                    "N6": DisplacementResult(u1=0.015, u2=0.004, u3=-0.002, r1=0.0, r2=0.0, r3=0.0),
                }
            },
            member_forces={
                "WIND_X": {
                    "C1": MemberForceResult(
                        stations=[0.0, 1.8, 3.6],
                        p=[-320.0, -310.0, -300.0],
                        v2=[45.0, 45.0, 45.0],
                        v3=[0.0, 0.0, 0.0],
                        t=[0.0, 0.0, 0.0],
                        m2=[0.0, 0.0, 0.0],
                        m3=[80.0, 0.0, -82.0],
                    ),
                    "B1": MemberForceResult(
                        stations=[0.0, 3.0, 6.0],
                        p=[-15.0, -15.0, -15.0],
                        v2=[55.0, 0.0, -60.0],
                        v3=[0.0, 0.0, 0.0],
                        t=[1.0, 1.0, 1.0],
                        m2=[0.0, 0.0, 0.0],
                        m3=[-90.0, 75.0, -95.0],
                    ),
                }
            },
        ),
    )


def _synthetic_scene() -> SceneBuildResult:
    col_box = pv.Box(bounds=(-0.2, 0.2, -0.2, 0.2, 0.0, 3.6)).triangulate()
    col_box.cell_data["member_index"] = np.zeros(col_box.n_cells, dtype=np.int32)
    col_box.point_data["disp_mm"] = np.linspace(0.0, 12.0, col_box.n_points, dtype=float)

    beam_box = pv.Box(bounds=(0.0, 6.0, -0.15, 0.15, 3.3, 3.9)).triangulate()
    beam_box.cell_data["member_index"] = np.ones(beam_box.n_cells, dtype=np.int32)
    beam_box.point_data["disp_mm"] = np.linspace(12.0, 15.0, beam_box.n_points, dtype=float)

    member_solids = col_box.merge(beam_box, merge_points=False)

    slab_pts = np.array(
        [
            [0.0, 0.0, 3.6],
            [6.0, 0.0, 3.6],
            [6.0, 4.0, 3.6],
            [0.0, 4.0, 3.6],
        ],
        dtype=float,
    )
    slab_faces = np.array([4, 0, 1, 2, 3], dtype=np.int64)
    area_surface = pv.PolyData(slab_pts, faces=slab_faces)
    area_surface.cell_data["area_index"] = np.array([0], dtype=np.int32)
    area_surface.point_data["disp_mm"] = np.array([12.4, 15.6, 14.0, 11.5], dtype=float)

    ghost_pts = np.array([[0.0, 0.0, 0.0], [0.0, 0.0, 3.6], [6.0, 0.0, 3.6]], dtype=float)
    ghost_lines = pv.PolyData(ghost_pts, lines=np.array([2, 0, 1, 2, 1, 2], dtype=np.int64))

    node_pts = np.array([[0.0, 0.0, 0.0], [0.0, 0.0, 3.6], [6.0, 0.0, 3.6]], dtype=float)
    nodes_cloud = pv.PolyData(node_pts)
    nodes_cloud.point_data["node_index"] = np.array([0, 1, 2], dtype=np.int32)
    nodes_cloud.point_data["disp_mm"] = np.array([0.0, 12.4, 15.6], dtype=float)

    supports_glyphs = pv.Cube(center=(0.0, 0.0, -0.15), x_length=0.5, y_length=0.5, z_length=0.3)
    loads_glyphs = pv.Arrow(start=(-1.0, 0.0, 3.6), direction=(1.0, 0.0, 0.0), scale=1.0)

    return SceneBuildResult(
        member_solids=member_solids,
        area_surface=area_surface,
        ghost_lines=ghost_lines,
        nodes_cloud=nodes_cloud,
        supports_glyphs=supports_glyphs,
        loads_glyphs=loads_glyphs,
        member_ids_rendered=["C1", "B1"],
        area_ids_rendered=["A1"],
        node_ids_rendered=["N1", "N5", "N6"],
        scalar_name="disp_mm",
        scalar_title="Disp (mm)",
        scalar_range=(0.0, 15.6),
        auto_scale_used=20.0,
        max_displacement_mm=15.6,
        case_used="WIND_X",
    )


def test_picking_member_area_node_and_out_of_range() -> None:
    model = _sample_usm_model()
    scene = _synthetic_scene()

    # Pick a cell belonging to beam B1 (member_index == 1)
    beam_cell_id = int(np.flatnonzero(scene.member_solids.cell_data["member_index"] == 1)[0])
    evt_member = resolve_pick_from_cell(model, scene, "member", beam_cell_id, world_point=(3.0, 0.0, 3.6))
    assert evt_member.object_type == "member"
    assert evt_member.object_id == "B1"
    assert evt_member.role == "beam"
    assert evt_member.section_id == "BM300x600"
    assert evt_member.material_id == "C30"
    assert evt_member.story == "Story1"
    assert evt_member.metrics["length_m"] == pytest.approx(6.0)
    assert evt_member.metrics["P_kN"] == pytest.approx(15.0)
    assert evt_member.metrics["V2_kN"] == pytest.approx(60.0)
    assert evt_member.metrics["M3_kNm"] == pytest.approx(95.0)
    summary_m = format_pick_summary(evt_member)
    assert "B1" in summary_m and "Story1" in summary_m and "M3=95.0kN*m" in summary_m

    # Pick area A1
    evt_area = resolve_pick_from_cell(model, scene, "area", 0)
    assert evt_area.object_type == "area"
    assert evt_area.object_id == "A1"
    assert evt_area.role == "slab"
    assert evt_area.material_id == "C30"
    assert evt_area.story == "Story1"
    assert evt_area.metrics["thickness_m"] == pytest.approx(0.15)
    assert evt_area.metrics["area_m2"] == pytest.approx(24.0)
    assert "max_disp_mm" in evt_area.metrics
    assert "A1" in format_pick_summary(evt_area)

    # Pick node N5 (point index 1 -> "N5")
    evt_node = resolve_pick_from_cell(model, scene, "node", 1)
    assert evt_node.object_type == "node"
    assert evt_node.object_id == "N5"
    assert evt_node.role == "joint"
    assert evt_node.story == "Story1"
    assert evt_node.metrics["u1_mm"] == pytest.approx(12.0)
    assert evt_node.metrics["u2_mm"] == pytest.approx(3.0)
    assert evt_node.metrics["u3_mm"] == pytest.approx(-1.0)
    assert evt_node.metrics["disp_mm"] == pytest.approx((12.0**2 + 3.0**2 + 1.0**2) ** 0.5, abs=1e-2)
    assert "N5" in format_pick_summary(evt_node)

    # Fallback when dataset is absent
    minimal_scene = SceneBuildResult(member_ids_rendered=["C1", "B1"], case_used="WIND_X")
    evt_fallback = resolve_pick_from_cell(model, minimal_scene, "member", 0)
    assert evt_fallback.object_type == "member"
    assert evt_fallback.object_id == "C1"

    # Out of range & negative IDs
    assert resolve_pick_from_cell(model, scene, "member", -1).object_type == "none"
    assert resolve_pick_from_cell(model, scene, "member", 9999).object_type == "none"
    assert resolve_pick_from_cell(model, scene, "area", 99).object_type == "none"
    assert resolve_pick_from_cell(model, scene, "node", 99).object_type == "none"
    assert format_pick_summary(resolve_pick_from_cell(model, scene, "area", 99)) == "No object selected"


def test_ipc_codec_and_loopback_bridge() -> None:
    cmd = parse_viewer_command('{"action": "highlight", "payload": {"member_id": "B1"}}\n')
    assert cmd == ViewerCommand(action="highlight", payload={"member_id": "B1"})

    raw_evt = serialize_viewer_event(ViewerEvent(event="picked", payload={"id": "B1"}))
    decoded = json.loads(raw_evt)
    assert decoded["event"] == "picked"
    assert decoded["payload"]["id"] == "B1"
    assert "\n" not in raw_evt

    received_cmds: list[ViewerCommand] = []
    bridge = ViewerIpcBridge(host="127.0.0.1", port=0)

    def _handler(c: ViewerCommand) -> dict[str, object] | None:
        received_cmds.append(c)
        if c.action == "set_mode":
            return {"mode": c.payload.get("mode")}
        return None

    bridge.register_handler(_handler)
    port = bridge.start()
    assert port > 0

    try:
        with socket.create_connection(("127.0.0.1", port), timeout=2.0) as client:
            reader = client.makefile("r", encoding="utf-8")

            client.sendall(b'{"action": "ping", "payload": {}}\n')
            pong_line = reader.readline()
            pong_evt = ViewerEvent.model_validate_json(pong_line)
            assert pong_evt.event == "pong"

            client.sendall(b'{"action": "set_mode", "payload": {"mode": "deformed"}}\n')
            ack_line = reader.readline()
            ack_evt = ViewerEvent.model_validate_json(ack_line)
            assert ack_evt.event == "ack"
            assert ack_evt.payload["mode"] == "deformed"

            bridge.broadcast(ViewerEvent(event="picked", payload={"object_id": "B1"}))
            bcast_line = reader.readline()
            bcast_evt = ViewerEvent.model_validate_json(bcast_line)
            assert bcast_evt.event == "picked"
            assert bcast_evt.payload["object_id"] == "B1"

            client.sendall(b'{"action": "unknown_action"}\n')
            err_line = reader.readline()
            err_evt = ViewerEvent.model_validate_json(err_line)
            assert err_evt.event == "error"

        assert [c.action for c in received_cmds] == ["ping", "set_mode"]
    finally:
        bridge.stop()

    assert bridge.bound_port == 0


def test_overlay_chinese_banner_produces_non_blank_png(tmp_path: Path) -> None:
    _ = find_cjk_font_path()
    base = np.full((600, 960, 3), 24, dtype=np.uint8)
    out_img = overlay_chinese_banner(
        base,
        title="三层框架风荷载变形云图",
        subtitle="Case: WIND_X | Max Disp = 15.60 mm",
        footer="StructAI-Hub VTK Viewer",
    )
    assert out_img.shape == (600, 960, 3)
    assert out_img.dtype == np.uint8
    assert not np.array_equal(out_img, base)

    out_png = tmp_path / "banner_cjk.png"
    Image.fromarray(out_img).save(out_png)
    assert out_png.is_file()
    with Image.open(out_png) as loaded:
        assert loaded.size == (960, 600)
        arr = np.asarray(loaded)
        assert arr.std() > 5.0


def test_populate_plotter_and_camera_presets_offscreen() -> None:
    model = _sample_usm_model()
    scene = _synthetic_scene()
    bounds = compute_model_bounds(model)

    plotter = pv.Plotter(off_screen=True, window_size=(640, 480))
    try:
        opts = DisplayOptions(mode=ViewerMode.DEFORMED, camera_preset=CameraPreset.ISO)
        actors = populate_plotter(plotter, model, scene, opts)
        assert "member" in actors
        assert "area" in actors
        assert "node" in actors
        assert "ghost" in actors
        assert "supports" in actors
        assert "loads" in actors

        for preset in (CameraPreset.ISO, CameraPreset.TOP, CameraPreset.FRONT, CameraPreset.RIGHT):
            apply_camera_preset(plotter, preset, bounds)
            pos, focal, up = plotter.camera_position
            if preset == CameraPreset.TOP:
                assert pos[2] > focal[2]
                assert abs(up[1] - 1.0) < 1e-3
            elif preset == CameraPreset.FRONT:
                assert pos[1] > focal[1]
                assert abs(up[2] - 1.0) < 1e-3
            elif preset == CameraPreset.RIGHT:
                assert pos[0] > focal[0]
                assert abs(up[2] - 1.0) < 1e-3
            else:
                assert pos[2] > focal[2]
                assert abs(up[2] - 1.0) < 1e-3

            img = plotter.screenshot(return_img=True)
            assert img.shape == (480, 640, 3)
            assert img.std() > 2.0
    finally:
        plotter.close()


def test_render_snapshot_multiview_and_animation_with_scene_stub(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model = _sample_usm_model()

    def _stub_build_scene(
        m: UsmModel,
        options: DisplayOptions | None = None,
        flt: ViewerFilter | None = None,
    ) -> SceneBuildResult:
        _ = (m, options, flt)
        return _synthetic_scene()

    monkeypatch.setattr(render_mod, "build_scene", _stub_build_scene)

    snap_path = render_snapshot(
        model,
        tmp_path / "snap.png",
        options=DisplayOptions(mode=ViewerMode.DEFORMED),
        width=640,
        height=480,
        title="三层框架风荷载变形云图",
        subtitle="WIND_X",
    )
    assert snap_path.is_file()
    with Image.open(snap_path) as im:
        assert im.size == (640, 480)
        assert np.asarray(im).std() > 5.0

    grid_path = render_multiview_grid(
        model,
        tmp_path / "grid.png",
        panel_size=(400, 300),
        title="四视图总览",
        legend_gutter=False,
    )
    assert grid_path.is_file()
    with Image.open(grid_path) as im:
        assert im.size == (800, 600)
        assert np.asarray(im).std() > 5.0

    legend_grid_path = render_multiview_grid(
        model,
        tmp_path / "grid_legend.png",
        panel_size=(400, 300),
        title="四视图总览",
    )
    assert legend_grid_path.is_file()
    with Image.open(legend_grid_path) as im:
        # panels keep their size, the legend gets its own gutter on the right
        assert im.size[1] == 600
        assert im.size[0] > 800

    mp4_path = render_deformed_animation(
        model,
        tmp_path / "anim.mp4",
        options=DisplayOptions(mode=ViewerMode.DEFORMED),
        n_frames=6,
        fps=10,
        width=320,
        height=240,
        title="风荷载动画",
    )
    assert mp4_path.is_file()
    assert mp4_path.stat().st_size > 500


def test_background_color_presets_and_white_theme_render(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert resolve_background_color("white") == BACKGROUND_PRESETS["white"] == "#ffffff"
    assert resolve_background_color("#abc") == "#aabbcc"
    assert resolve_background_color("") == "#11161f"
    assert is_light_background("white") is True
    assert is_light_background("#f1f5f9") is True
    assert is_light_background("#11161f") is False

    base_white = np.full((360, 640, 3), 255, dtype=np.uint8)
    light_banner = overlay_chinese_banner(
        base_white,
        title="纯白背景报告图",
        subtitle="White Background",
        footer="ISO",
        light_theme=True,
    )
    assert light_banner.shape == (360, 640, 3)
    assert int(light_banner[200, 320, 0]) == 255

    model = _sample_usm_model()
    monkeypatch.setattr(
        render_mod,
        "build_scene",
        lambda m, options=None, flt=None: _synthetic_scene(),
    )
    white_png = render_snapshot(
        model,
        tmp_path / "white_snap.png",
        options=DisplayOptions(mode=ViewerMode.DEFORMED, background_color="white"),
        width=640,
        height=480,
        title="白底变形云图",
    )
    assert white_png.is_file()
    with Image.open(white_png) as im:
        arr = np.asarray(im)
        # Bottom-left background margin should be bright white (~255)
        assert int(arr[-20, 20].mean()) > 235
