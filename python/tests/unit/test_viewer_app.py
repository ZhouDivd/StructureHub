"""Unit tests for the PySide6 StructAI 3D viewer window, CLI, and package exports."""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pyvista as pv
from PySide6.QtWidgets import QApplication

import structai.viewer as viewer_pkg
from structai.usm import (
    Area,
    DisplacementResult,
    Material,
    Member,
    MemberForceResult,
    Meta,
    ModalResult,
    Node,
    Section,
    StoryDriftResult,
    UsmModel,
    UsmResults,
    compute_csi_axes,
    save_usm,
)
from structai.viewer.__main__ import build_parser, main
from structai.viewer.app import StructAIViewerWindow
from structai.viewer.state import (
    CameraPreset,
    DisplayOptions,
    ForceComponent,
    PickEvent,
    ViewerFilter,
    ViewerMode,
)


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def _has_scene_and_render() -> bool:
    return (
        importlib.util.find_spec("structai.viewer.scene") is not None
        and importlib.util.find_spec("structai.viewer.render") is not None
    )


def _make_sample_model() -> UsmModel:
    mat_c = Material(
        id="C40",
        type="concrete",
        grade="C40",
        e=3.25e7,
        nu=0.2,
        density=25.0,
        fc=19.1,
    )
    sec_col = Section(
        id="C500x500",
        shape="rect",
        dims={"b": 0.5, "h": 0.5},
        material_id="C40",
    )
    sec_beam = Section(
        id="B300x600",
        shape="rect",
        dims={"b": 0.3, "h": 0.6},
        material_id="C40",
    )

    nodes = [
        Node(id="N1", xyz=(0.0, 0.0, 0.0), restraint=(True, True, True, True, True, True)),
        Node(id="N2", xyz=(6.0, 0.0, 0.0), restraint=(True, True, True, True, True, True)),
        Node(id="N3", xyz=(6.0, 6.0, 0.0), restraint=(True, True, True, True, True, True)),
        Node(id="N4", xyz=(0.0, 6.0, 0.0), restraint=(True, True, True, True, True, True)),
        Node(id="N5", xyz=(0.0, 0.0, 4.0)),
        Node(id="N6", xyz=(6.0, 0.0, 4.0)),
        Node(id="N7", xyz=(6.0, 6.0, 4.0)),
        Node(id="N8", xyz=(0.0, 6.0, 4.0)),
    ]
    node_xyz = {n.id: n.xyz for n in nodes}

    def _member(mid: str, i_id: str, j_id: str, sec_id: str, role: str) -> Member:
        return Member(
            id=mid,
            i_node=i_id,
            j_node=j_id,
            section_id=sec_id,
            role=role,  # type: ignore[arg-type]
            local_axes=compute_csi_axes(node_xyz[i_id], node_xyz[j_id]),
            group="Story1",
        )

    members = [
        _member("C1", "N1", "N5", "C500x500", "column"),
        _member("C2", "N2", "N6", "C500x500", "column"),
        _member("C3", "N3", "N7", "C500x500", "column"),
        _member("C4", "N4", "N8", "C500x500", "column"),
        _member("B1", "N5", "N6", "B300x600", "beam"),
        _member("B2", "N6", "N7", "B300x600", "beam"),
        _member("B3", "N7", "N8", "B300x600", "beam"),
        _member("B4", "N8", "N5", "B300x600", "beam"),
    ]
    areas = [
        Area(
            id="S1",
            node_ids=["N5", "N6", "N7", "N8"],
            type="slab",
            thickness=0.15,
            material_id="C40",
        )
    ]

    disp_wind = {
        "N1": DisplacementResult(u1=0.0, u2=0.0, u3=0.0, r1=0.0, r2=0.0, r3=0.0),
        "N2": DisplacementResult(u1=0.0, u2=0.0, u3=0.0, r1=0.0, r2=0.0, r3=0.0),
        "N3": DisplacementResult(u1=0.0, u2=0.0, u3=0.0, r1=0.0, r2=0.0, r3=0.0),
        "N4": DisplacementResult(u1=0.0, u2=0.0, u3=0.0, r1=0.0, r2=0.0, r3=0.0),
        "N5": DisplacementResult(u1=0.015, u2=0.002, u3=-0.001, r1=0.0, r2=0.001, r3=0.0),
        "N6": DisplacementResult(u1=0.015, u2=0.002, u3=-0.001, r1=0.0, r2=0.001, r3=0.0),
        "N7": DisplacementResult(u1=0.014, u2=0.002, u3=-0.001, r1=0.0, r2=0.001, r3=0.0),
        "N8": DisplacementResult(u1=0.014, u2=0.002, u3=-0.001, r1=0.0, r2=0.001, r3=0.0),
    }
    disp_dead = {
        nid: DisplacementResult(u1=0.001, u2=0.0, u3=-0.003, r1=0.0, r2=0.0, r3=0.0)
        for nid in node_xyz
    }
    force_wind = {
        m.id: MemberForceResult(
            stations=[0.0, 0.5, 1.0],
            p=[-120.0, -110.0, -100.0],
            v2=[25.0, 25.0, 25.0],
            v3=[0.0, 0.0, 0.0],
            t=[0.0, 0.0, 0.0],
            m2=[0.0, 0.0, 0.0],
            m3=[-50.0, 0.0, 50.0],
        )
        for m in members
    }
    force_dead = {
        m.id: MemberForceResult(
            stations=[0.0, 0.5, 1.0],
            p=[-200.0, -195.0, -190.0],
            v2=[10.0, 0.0, -10.0],
            v3=[0.0, 0.0, 0.0],
            t=[0.0, 0.0, 0.0],
            m2=[0.0, 0.0, 0.0],
            m3=[-20.0, 40.0, -20.0],
        )
        for m in members
    }
    results = UsmResults(
        modal=[ModalResult(mode=1, period_s=0.625, frequency_hz=1.6)],
        node_displacements={"WIND_X": disp_wind, "DEAD": disp_dead},
        member_forces={"WIND_X": force_wind, "DEAD": force_dead},
        story_drifts={
            "WIND_X": [
                StoryDriftResult(story="Story1", direction="X", drift=0.00375, z=4.0),
            ]
        },
    )

    return UsmModel(
        meta=Meta(project="ViewerTestFrame"),
        materials=[mat_c],
        sections=[sec_col, sec_beam],
        nodes=nodes,
        members=members,
        areas=areas,
        results=results,
    )


def test_package_exports_do_not_require_qapp() -> None:
    assert hasattr(viewer_pkg, "ViewerMode")
    assert hasattr(viewer_pkg, "StructAIViewerWindow")
    assert hasattr(viewer_pkg, "launch_viewer")
    assert "StructAIViewerWindow" in viewer_pkg.__all__

    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import structai.viewer as v; "
                "from PySide6.QtWidgets import QApplication; "
                "assert QApplication.instance() is None; "
                "assert v.ViewerMode.MODEL.value == 'model'"
            ),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr


def test_window_construction_controls_and_pick(tmp_path: Path) -> None:
    _ensure_qapp()
    model = _make_sample_model()
    window = StructAIViewerWindow(
        model=model,
        initial_options=DisplayOptions(mode=ViewerMode.MODEL),
        headless_test=True,
    )
    try:
        assert window._headless is True
        assert isinstance(window.plotter, pv.Plotter)
        assert window.summary_labels["nodes"].text() == "8"
        assert window.summary_labels["cases"].text() == "2"
        assert window.summary_labels["modal_t1"].text() == "0.625 s"
        assert window.story_list.count() == 1
        assert set(window.role_checks) == {"column", "beam", "brace", "wall", "slab"}
        assert window.section_combo.count() == 3

        scene_deformed = window.set_mode(ViewerMode.DEFORMED)
        assert window._options.mode == ViewerMode.DEFORMED
        assert window.mode_combo.currentData() == ViewerMode.DEFORMED

        scene_case = window.set_case("DEAD")
        assert window._options.case_name == "DEAD"
        assert window.case_combo.currentData() == "DEAD"

        window.set_mode(ViewerMode.FORCE_DIAGRAM)
        scene_force = window.set_force_component(ForceComponent.P)
        assert window._options.force_component == ForceComponent.P
        assert window.component_combo.currentData() == ForceComponent.P

        window.set_camera(CameraPreset.TOP)
        assert window._options.camera_preset == CameraPreset.TOP

        scene_filtered = window.set_filter(ViewerFilter(roles=["column"]))
        assert window._filter.roles == ["column"]
        assert window.role_checks["column"].isChecked()
        assert not window.role_checks["beam"].isChecked()

        window.reset_filter_btn.click()
        assert window._filter == ViewerFilter()
        assert window.role_checks["beam"].isChecked()

        window.toggle_actions["show_nodes"].setChecked(True)
        assert window._options.show_nodes is True

        assert "single_line_contours" in window.toggle_actions
        assert window.toggle_actions["single_line_contours"].isChecked() is True
        window.set_mode(ViewerMode.DEFORMED)
        scene_extruded_def = window.set_single_line_contours(False)
        assert window._options.single_line_contours is False
        assert window.toggle_actions["single_line_contours"].isChecked() is False
        if _has_scene_and_render() and scene_extruded_def is not None:
            assert scene_extruded_def.member_solids is not None
        scene_single_def = window.set_single_line_contours(True)
        assert window._options.single_line_contours is True
        if _has_scene_and_render() and scene_single_def is not None:
            assert scene_single_def.member_solids is None

        window.scale_spin.setValue(50.0)
        assert window._options.scale_factor == 50.0
        window.auto_scale_check.setChecked(True)
        assert window._options.scale_factor is None

        window.mode_spin.setValue(3)
        assert window._options.modal_index == 3

        window.set_background_color("white")
        assert window._options.background_color == "#ffffff"
        assert window.bg_combo.currentData() == "#ffffff"
        assert "#f8fafc" in window.styleSheet()

        window.set_background_color("#2a3b4c")
        assert window._options.background_color == "#2a3b4c"
        assert window.bg_combo.currentData() == "__custom__"
        assert "#0f141c" in window.styleSheet()

        window.set_background_color("dark")
        assert window._options.background_color == "#11161f"

        scene_filtered = window.set_filter(ViewerFilter(roles=["column"]))

        pick = PickEvent(
            object_type="member",
            object_id="C1",
            label="C1",
            role="column",
            section_id="C500x500",
            material_id="C40",
            story="Story1",
            world_point=(0.0, 0.0, 2.0),
            metrics={"P_max_kN": -120.0, "M3_max_kNm": 50.0},
        )
        window.handle_pick_event(pick)
        assert window.pick_labels["id"].text() == "C1"
        assert window.pick_labels["role"].text() == "column"
        assert window.pick_labels["story"].text() == "Story1"
        assert window.pick_labels["section"].text() == "C500x500"
        assert "P_max_kN" in window.pick_labels["metrics"].text()

        shot_path = tmp_path / "viewer_shot.png"
        if not window.plotter.renderer.actors:
            window.plotter.add_mesh(pv.Cube())
        saved = window.export_screenshot(shot_path)
        assert saved.exists()
        assert saved.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"

        if _has_scene_and_render():
            assert scene_deformed is not None
            assert scene_deformed.max_displacement_mm > 0.0
            assert scene_case is not None
            assert scene_case.case_used == "DEAD"
            assert scene_force is not None
            assert scene_force.diagram_mesh is not None
            assert scene_filtered is not None
            assert len(scene_filtered.member_ids_rendered) == 4
            assert all(mid.startswith("C") for mid in scene_filtered.member_ids_rendered)
    finally:
        window.close()


def test_window_load_model_from_path(tmp_path: Path) -> None:
    _ensure_qapp()
    model = _make_sample_model()
    usm_file = tmp_path / "frame.usm.json"
    save_usm(model, usm_file)

    window = StructAIViewerWindow(headless_test=True)
    try:
        assert window.summary_labels["nodes"].text() == "-"
        result = window.load_model(model, path=usm_file)
        assert window.summary_labels["nodes"].text() == "8"
        assert "ViewerTestFrame" in window.windowTitle()
        if _has_scene_and_render():
            assert result is not None
            assert len(result.member_ids_rendered) == 8
    finally:
        window.close()


def test_cli_help_and_parser(tmp_path: Path) -> None:
    parser = build_parser()
    args = parser.parse_args(
        [
            "sample.json",
            "--mode",
            "force_diagram",
            "--case",
            "WIND_X",
            "--component",
            "m3",
            "--camera",
            "front",
            "--scale",
            "25.0",
            "--modal-index",
            "2",
            "--single-line",
            "--no-areas",
            "--line-width",
            "6.0",
            "--offscreen",
            "--ipc",
        ]
    )
    assert args.usm_json == "sample.json"
    assert args.mode == "force_diagram"
    assert args.case == "WIND_X"
    assert args.component == "m3"
    assert args.camera == "front"
    assert args.scale == 25.0
    assert args.modal_index == 2
    assert args.single_line is True
    assert args.extruded is False
    assert args.no_areas is True
    assert args.line_width == 6.0
    assert args.offscreen is True
    assert args.ipc is True

    args_extruded = parser.parse_args(["sample.json", "--extruded", "--bg", "white"])
    assert args_extruded.extruded is True
    assert args_extruded.single_line is False
    assert args_extruded.background == "white"

    args_hex_bg = parser.parse_args(["sample.json", "--background", "#fafafa"])
    assert args_hex_bg.background == "#fafafa"

    env = dict(os.environ)
    env["QT_QPA_PLATFORM"] = "offscreen"
    proc = subprocess.run(
        [sys.executable, "-m", "structai.viewer", "--help"],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert proc.returncode == 0
    assert "--screenshot" in proc.stdout
    assert "--multiview" in proc.stdout
    assert "--animate" in proc.stdout

    if _has_scene_and_render():
        usm_file = tmp_path / "cli_frame.usm.json"
        out_png = tmp_path / "cli_shot.png"
        save_usm(_make_sample_model(), usm_file)
        rc = main([str(usm_file), "--screenshot", str(out_png), "--offscreen"])
        assert rc == 0
        assert out_png.exists()
        assert out_png.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
