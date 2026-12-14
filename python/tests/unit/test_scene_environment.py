"""Unit & integration tests for procedural surrounding-scene generator and AI Copilot tools."""

from __future__ import annotations

import ast
import base64
import json
import re
import urllib.request
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

import structai.export as export_pkg
from structai.export import (
    SURROUNDING_SCENE_PRESETS,
    add_custom_scene_elements_to_usm,
    compute_site_footprint_usm,
    convert_scene_file_to_glb,
    extract_scene_asset_walkthrough_physics,
    generate_surrounding_scene_for_usm,
    read_glb_triangles_and_colors_yup,
)
from structai.usm import (
    Material,
    Member,
    Meta,
    Node,
    SceneAsset,
    Section,
    UsmModel,
    compute_csi_axes,
    save_usm,
)
from structai.viewer.app import StructAIViewerWindow
from structai.viewer.copilot.tools import (
    ToolRegistry,
    _should_include_tool,
    build_default_registry,
)
from structai.viewer.editor import ModelEditSession
from structai.viewer.state import GOVERNING_CASE_KEY


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def _make_sample_frame_model() -> UsmModel:
    mat_c = Material(id="C40", type="concrete", grade="C40", e=3.25e7, nu=0.2, density=25.0, fc=19.1)
    sec_col = Section(id="C500x500", shape="rect", dims={"h": 0.5, "b": 0.5}, material_id="C40")
    sec_bm = Section(id="B300x600", shape="rect", dims={"h": 0.6, "b": 0.3}, material_id="C40")

    nodes = [
        Node(id="N1", xyz=(0.0, 0.0, 0.0), restraint=(True,) * 6),
        Node(id="N2", xyz=(10.0, 0.0, 0.0), restraint=(True,) * 6),
        Node(id="N3", xyz=(10.0, 8.0, 0.0), restraint=(True,) * 6),
        Node(id="N4", xyz=(0.0, 8.0, 0.0), restraint=(True,) * 6),
        Node(id="N5", xyz=(0.0, 0.0, 4.0)),
        Node(id="N6", xyz=(10.0, 0.0, 4.0)),
        Node(id="N7", xyz=(10.0, 8.0, 4.0)),
        Node(id="N8", xyz=(0.0, 8.0, 4.0)),
    ]
    pts = {n.id: n.xyz for n in nodes}

    def _mem(mid: str, ni: str, nj: str, sec: str, role: str) -> Member:
        return Member(
            id=mid,
            i_node=ni,
            j_node=nj,
            section_id=sec,
            role=role,  # type: ignore[arg-type]
            local_axes=compute_csi_axes(pts[ni], pts[nj]),
        )

    members = [
        _mem("C1", "N1", "N5", "C500x500", "column"),
        _mem("C2", "N2", "N6", "C500x500", "column"),
        _mem("C3", "N3", "N7", "C500x500", "column"),
        _mem("C4", "N4", "N8", "C500x500", "column"),
        _mem("B1", "N5", "N6", "B300x600", "beam"),
        _mem("B2", "N6", "N7", "B300x600", "beam"),
        _mem("B3", "N7", "N8", "B300x600", "beam"),
        _mem("B4", "N8", "N5", "B300x600", "beam"),
    ]
    return UsmModel(
        meta=Meta(project="EnvTestFrame", units="kN_m_C"),
        materials=[mat_c],
        sections=[sec_col, sec_bm],
        nodes=nodes,
        members=members,
    )


def _write_box_obj(
    path: Path,
    x0: float,
    x1: float,
    y0: float,
    y1: float,
    z0: float,
    z1: float,
) -> Path:
    verts = [
        (x0, y0, z0),
        (x1, y0, z0),
        (x1, y1, z0),
        (x0, y1, z0),
        (x0, y0, z1),
        (x1, y0, z1),
        (x1, y1, z1),
        (x0, y1, z1),
    ]
    faces = [
        (1, 4, 3, 2),
        (5, 6, 7, 8),
        (1, 2, 6, 5),
        (3, 4, 8, 7),
        (1, 5, 8, 4),
        (2, 3, 7, 6),
    ]
    lines = [f"v {x:.6f} {y:.6f} {z:.6f}" for x, y, z in verts]
    lines.extend(f"f {a} {b} {c} {d}" for a, b, c, d in faces)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_surrounding_scene_presets_and_reexports(tmp_path: Path) -> None:
    expected = {
        "SURROUNDING_SCENE_PRESETS",
        "CUSTOM_ELEMENT_KINDS",
        "compute_site_footprint_usm",
        "generate_surrounding_scene_for_usm",
        "add_custom_scene_elements_to_usm",
    }
    assert expected.issubset(set(export_pkg.__all__))

    for idx, preset in enumerate(SURROUNDING_SCENE_PRESETS):
        model = _make_sample_frame_model()
        assets_dir = tmp_path / preset / "assets"
        created, rep = generate_surrounding_scene_for_usm(
            model,
            assets_dir=assets_dir,
            base_dir=tmp_path / preset,
            preset=preset,
            seed=100 + idx,
        )
        assert rep["preset"] == preset
        assert rep["trees"] >= 4
        assert rep["total_triangles"] > 200
        assert len(created) >= 2
        assert created[0].collision == "floor"
        assert any(a.collision == "none" for a in created)

        # Verify multi-material distinct colors readable by read_glb_triangles_and_colors_yup
        all_unique_colors: set[tuple[int, int, int]] = set()
        for a in created:
            glb_file = (tmp_path / preset) / a.asset_path
            assert glb_file.is_file()
            verts, tris, rgba = read_glb_triangles_and_colors_yup(glb_file)
            assert verts.shape[0] > 0 and tris.shape[0] == a.triangle_count
            unique_rgb = {tuple(int(c) for c in row[:3]) for row in rgba}
            all_unique_colors.update(unique_rgb)

            colliders, floors = extract_scene_asset_walkthrough_physics(
                a, base_dir=tmp_path / preset
            )
            if a.collision == "floor":
                assert len(floors) >= 1
            elif a.collision == "solid":
                assert len(colliders) >= 1

        assert len(all_unique_colors) >= 4

    with pytest.raises(ValueError, match="Unsupported preset"):
        generate_surrounding_scene_for_usm(
            _make_sample_frame_model(),
            assets_dir=tmp_path / "bad",
            preset="moon_base",
        )


def test_replace_existing_preserves_user_rhino_assets_and_frames_blank_model(
    tmp_path: Path,
) -> None:
    obj_src = _write_box_obj(tmp_path / "rhino_shell.obj", 40.0, 56.0, 20.0, 34.0, 0.0, 12.0)
    shell_glb = tmp_path / "rhino_shell.glb"
    meta = convert_scene_file_to_glb(obj_src, shell_glb, z_up=True, color_hex="#38bdf8")

    blank_model = UsmModel(meta=Meta(project="BlankWithRhinoEnv", units="kN_m_C"))
    user_asset = SceneAsset(
        id="SA1",
        name="Rhino Facade",
        source_format="3dm",
        asset_path="rhino_shell.glb",
        category="facade",
        collision="solid",
        triangle_count=meta["triangle_count"],
        bounds_m=meta["bounds_usm"],
    )
    blank_model.scene_assets.append(user_asset)

    fx0, fx1, fy0, fy1, z0 = compute_site_footprint_usm(blank_model, base_dir=tmp_path)
    assert (fx0, fx1, fy0, fy1, z0) == pytest.approx((40.0, 56.0, 20.0, 34.0, 0.0), abs=1e-3)

    created_1, _ = generate_surrounding_scene_for_usm(
        blank_model,
        assets_dir=tmp_path / "env_assets",
        base_dir=tmp_path,
        preset="sakura_garden",
        replace_existing=True,
    )
    assert len(created_1) >= 2
    assert blank_model.scene_assets[0].id == "SA1"
    assert blank_model.scene_assets[0].name == "Rhino Facade"

    # Regenerating replaces [环境] layers without removing SA1
    created_2, rep_2 = generate_surrounding_scene_for_usm(
        blank_model,
        assets_dir=tmp_path / "env_assets",
        base_dir=tmp_path,
        preset="city_plaza",
        replace_existing=True,
    )
    assert rep_2["removed_count"] == len(created_1)
    assert blank_model.scene_assets[0].id == "SA1"
    assert len(blank_model.scene_assets) == 1 + len(created_2)


def test_add_custom_scene_elements_relative_and_explicit(tmp_path: Path) -> None:
    model = _make_sample_frame_model()
    elements = [
        {"kind": "road", "side": "south", "distance_m": 8.0, "width_m": 6.0, "depth_m": 6.0},
        {"kind": "water", "side": "east", "distance_m": 10.0, "width_m": 12.0, "depth_m": 14.0},
        {"kind": "building", "x": -22.0, "y": 4.0, "width_m": 12.0, "depth_m": 10.0, "height_m": 18.0},
        {"kind": "wall", "x0": -4.0, "y0": -4.0, "x1": 14.0, "y1": -3.6, "height_m": 2.0},
        {"kind": "sakura_tree", "side": "north", "distance_m": 6.0, "count": 5, "spacing_m": 5.0},
        {"kind": "streetlamp", "x": 2.0, "y": -6.0, "yaw_deg": 90.0},
        {"kind": "bench", "x": 5.0, "y": -5.5},
        {"kind": "car", "x": 3.0, "y": -11.0, "yaw_deg": 0.0},
    ]
    created, rep = add_custom_scene_elements_to_usm(
        model,
        elements,
        assets_dir=tmp_path / "custom_assets",
        base_dir=tmp_path,
        name="校园南广场",
    )
    assert len(created) == 5  # road, water, building, wall + batched props
    assert {a.collision for a in created} == {"floor", "solid", "none"}
    assert sum(1 for a in created if a.collision == "solid") == 2  # building and wall separated
    assert rep["total_triangles"] > 100
    for a in created:
        glb_path = tmp_path / a.asset_path
        _, tris, rgba = read_glb_triangles_and_colors_yup(glb_path)
        assert tris.shape[0] == a.triangle_count
        assert np.unique(rgba, axis=0).shape[0] >= 1


def test_individual_generated_building_blocks_move_and_delete(tmp_path: Path) -> None:
    _ensure_qapp()
    model = _make_sample_frame_model()
    usm_path = tmp_path / "env_per_block.usm"
    save_usm(model, usm_path)

    win = StructAIViewerWindow(model=model, model_path=usm_path, headless_test=True)
    try:
        created, rep = generate_surrounding_scene_for_usm(
            win._model,
            assets_dir=tmp_path / "assets",
            base_dir=tmp_path,
            preset="city_plaza",
            seed=7,
        )
        win._sync_scene_assets_after_mutation("Generated city_plaza")
        bldgs = [a for a in created if a.collision == "solid"]
        assert len(bldgs) == rep["buildings"] >= 4
        target_a = bldgs[0]
        other_a = bldgs[1]

        # Move a single generated building independently
        moved = win.move_selected_scene_assets(5.0, -3.0, 1.0, asset_ids=[target_a.id])
        assert moved == 1
        updated_a = next(a for a in win._model.scene_assets if a.id == target_a.id)
        untouched_b = next(a for a in win._model.scene_assets if a.id == other_a.id)
        assert updated_a.offset_xyz == pytest.approx((5.0, -3.0, 1.0))
        assert untouched_b.offset_xyz == pytest.approx((0.0, 0.0, 0.0))

        # Delete a single generated building without affecting others or ground
        removed = win.delete_selected_scene_assets(asset_ids=[target_a.id])
        assert removed == 1
        remaining_ids = {a.id for a in win._model.scene_assets}
        assert target_a.id not in remaining_ids
        assert other_a.id in remaining_ids
        assert f"scene_asset_{target_a.id}" not in win.plotter.renderer.actors
        assert f"scene_asset_{other_a.id}" in win.plotter.renderer.actors
    finally:
        win.close()


class _FakeEnvCopilotHost:
    def __init__(self, model: UsmModel, model_path: Path) -> None:
        self.session = ModelEditSession(model)
        self.model_path = model_path
        self.edited: list[tuple[str, bool]] = []

    def get_model(self) -> UsmModel | None:
        return self.session.model

    def get_model_path(self) -> Path | None:
        return self.model_path

    def get_edit_session(self) -> ModelEditSession | None:
        return self.session

    def get_selection(self) -> list[tuple[str, str]]:
        return []

    def get_display_state(self) -> dict[str, Any]:
        return {"mode": "model", "case_name": GOVERNING_CASE_KEY}

    def get_last_code_report(self) -> Any | None:
        return None

    def set_last_code_report(self, report: Any) -> None:
        _ = report

    def apply_viewport_focus(self, **kwargs: Any) -> None:
        _ = kwargs

    def notify_model_edited(self, label: str, *, full_rebuild: bool = False) -> None:
        self.edited.append((label, full_rebuild))

    def trigger_etabs_solve(self) -> str:
        return ""

    def trigger_report_build(self, output_dir: str | None = None) -> str:
        _ = output_dir
        return ""

    def load_usm_file(self, path: str | Path) -> None:
        _ = path

    def select_objects(self, **kwargs: Any) -> list[tuple[str, str]]:
        _ = kwargs
        return []

    def set_view_filter(self, **kwargs: Any) -> dict[str, Any]:
        _ = kwargs
        return {}


def test_copilot_surrounding_scene_tools_and_viewer_e2e(tmp_path: Path) -> None:
    tools_export_path = (
        Path(__file__).resolve().parents[2]
        / "src"
        / "structai"
        / "viewer"
        / "copilot"
        / "tools_export.py"
    )
    tree = ast.parse(tools_export_path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert all(not alias.name.startswith("PySide6") for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert not (node.module or "").startswith("PySide6")

    reg: ToolRegistry = build_default_registry()
    specs = {s.name: s for s in reg.list_specs()}
    assert specs["generate_surrounding_scene"].risk_level == "edit"
    assert specs["add_scene_elements"].risk_level == "edit"

    for phrase in ("在周围生成樱花公园场景", "建筑周边加一排道路和路灯", "city plaza surrounding"):
        assert _should_include_tool(
            "generate_surrounding_scene", {"has_model": False, "user_text": phrase}
        )
        assert _should_include_tool("add_scene_elements", {"has_model": False, "user_text": phrase})

    _ensure_qapp()
    model = _make_sample_frame_model()
    usm_path = tmp_path / "env_viewer.usm"
    save_usm(model, usm_path)

    win = StructAIViewerWindow(model=model, model_path=usm_path, headless_test=True)
    try:
        assert win._copilot_host is not None
        out_gen = reg.execute(
            "generate_surrounding_scene",
            win._copilot_host,
            {"preset": "sakura_garden", "include_water": True, "tree_density": "medium"},
        )
        assert out_gen.ok is True
        assert len(out_gen.data["asset_ids"]) >= 2
        assert len(win._model.scene_assets) >= 2
        assert win.scene_assets_panel.asset_list.count() >= 2

        for aid in out_gen.data["asset_ids"]:
            actor_name = f"scene_asset_{aid}"
            assert actor_name in win.plotter.renderer.actors
            assert win.plotter.renderer.actors[actor_name].GetMapper().GetArrayName() == "RGBA"

        out_add = reg.execute(
            "add_scene_elements",
            win._copilot_host,
            {
                "name": "南侧樱花大道",
                "elements": [
                    {"kind": "road", "side": "south", "distance_m": 10.0},
                    {"kind": "sakura_tree", "side": "south", "distance_m": 7.0, "count": 4},
                ],
            },
        )
        assert out_add.ok is True
        assert len(win._model.scene_assets) == len(out_gen.data["asset_ids"]) + 2

        win.show_walkthrough_tab()
        assert win.walkthrough_widget.is_server_running is True
        base_url = win.walkthrough_widget.server_url
        assert base_url is not None
        first_aid = out_gen.data["asset_ids"][0]
        with urllib.request.urlopen(f"{base_url}scene_assets/{first_aid}.glb", timeout=5) as resp:
            assert resp.status == 200
            assert resp.read()[:4] == b"glTF"

        html_out = tmp_path / "env_walkthrough.html"
        rep_html = win.export_walkthrough_html_file(html_out)
        assert rep_html["scene_asset_count"] == len(win._model.scene_assets)
        html_text = html_out.read_text(encoding="utf-8")
        m = re.search(
            r"window\.__STRUCTAI_WALKTHROUGH_CONFIG__\s*=\s*(\{.*?\});</script>",
            html_text,
            flags=re.DOTALL,
        )
        assert m is not None
        cfg = json.loads(m.group(1))
        assert len(cfg["sceneAssets"]) == len(win._model.scene_assets)
        raw0 = base64.b64decode(cfg["sceneAssets"][0]["glbBase64"])
        assert raw0[:4] == b"glTF"
    finally:
        win.close()
