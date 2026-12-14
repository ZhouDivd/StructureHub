"""Integration tests for SceneAssetsPanel, VTK overlay, walkthrough serving, .3dm, and Copilot tools."""

from __future__ import annotations

import ast
import base64
import json
import os
import re
import threading
import urllib.request
from pathlib import Path
from typing import Any

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QMimeData, QPoint, Qt, QUrl
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import QApplication

from structai.export import convert_scene_file_to_glb, find_structai_cad_exe
from structai.usm import (
    Area,
    Material,
    Member,
    Meta,
    Node,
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

_REPO_ROOT = Path(__file__).resolve().parents[3]


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def _make_sample_frame_model() -> UsmModel:
    mat_c = Material(id="C40", type="concrete", grade="C40", e=3.25e7, nu=0.2, density=25.0, fc=19.1)
    sec_col = Section(id="C500x500", shape="rect", dims={"b": 0.5, "h": 0.5}, material_id="C40")
    sec_bm = Section(id="B300x600", shape="rect", dims={"b": 0.3, "h": 0.6}, material_id="C40")
    sec_slab = Section(id="SLAB_150", shape="slab", dims={"thickness": 0.15}, material_id="C40")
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
    areas = [
        Area(
            id="S1",
            node_ids=["N5", "N6", "N7", "N8"],
            type="slab",
            section_id="SLAB_150",
            thickness=0.15,
            material_id="C40",
        )
    ]
    return UsmModel(
        meta=Meta(project="SceneIntegrationFrame", units="kN_m_C"),
        materials=[mat_c],
        sections=[sec_col, sec_bm, sec_slab],
        nodes=nodes,
        members=members,
        areas=areas,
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
    quads = [
        (1, 4, 3, 2),
        (5, 6, 7, 8),
        (1, 2, 6, 5),
        (2, 3, 7, 6),
        (3, 4, 8, 7),
        (4, 1, 5, 8),
    ]
    lines = ["# Box OBJ"]
    for vx, vy, vz in verts:
        lines.append(f"v {vx} {vy} {vz}")
    for a, b, c, d in quads:
        lines.append(f"f {a} {b} {c} {d}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _walkthrough_server_threads() -> list[threading.Thread]:
    return [t for t in threading.enumerate() if t.name == "structai-walkthrough-http" and t.is_alive()]


def test_viewer_scene_rail_panel_vtk_overlay_walkthrough_and_html(tmp_path: Path) -> None:
    qapp = _ensure_qapp()
    model = _make_sample_frame_model()
    usm_path = tmp_path / "tower.usm"
    save_usm(model, usm_path)

    # Prepare one .obj (walkable deck) and one .glb (solid facade wall)
    deck_obj = _write_box_obj(tmp_path / "podium_deck.obj", -2.0, 8.0, -2.0, 8.0, -0.3, 0.0)
    wall_obj_tmp = _write_box_obj(tmp_path / "curtain_wall_src.obj", 6.2, 6.6, 0.0, 6.0, 0.0, 4.0)
    wall_glb = tmp_path / "curtain_wall.glb"
    convert_scene_file_to_glb(wall_obj_tmp, wall_glb, z_up=True, color_hex="#38bdf8", opacity=0.6)

    win = StructAIViewerWindow(model=model, model_path=usm_path, headless_test=True)
    try:
        # 1. Rail & panel wiring + non-zero width form layout invariant
        assert len(win.activity_rail.RAIL_ITEMS) == 7
        assert "scene" in win.activity_rail.buttons
        assert hasattr(win, "scene_assets_panel")
        assert hasattr(win, "action_import_scene_asset")

        win.resize(1280, 820)
        win.show()
        win._open_rail_page("scene", drawer_open=True)
        qapp.processEvents()
        panel = win.scene_assets_panel
        assert win.activity_rail.active_page() == "scene"
        assert panel.inspector_group.isEnabled() is False
        for field in (
            panel.name_edit,
            panel.category_combo,
            panel.collision_combo,
            panel.opacity_spin,
            panel.offset_x_spin,
            panel.offset_y_spin,
            panel.offset_z_spin,
            panel.rotation_z_spin,
            panel.scale_spin,
        ):
            assert field.width() > 60 and field.height() >= 20

        # 2. Import .obj (floor) and .glb (solid)
        a_floor, rep_floor = win.import_scene_asset_file(
            deck_obj,
            name="Podium Deck",
            category="terrain",
            collision="floor",
            opacity=0.95,
        )
        assert a_floor.id == "SA1"
        assert rep_floor["triangle_count"] == 12

        a_solid, rep_solid = win.import_scene_asset_file(
            wall_glb,
            name="East Curtain Wall",
            category="curtain_wall",
            collision="solid",
            opacity=0.65,
        )
        assert a_solid.id == "SA2"
        assert rep_solid["triangle_count"] == 12
        assert len(win._model.scene_assets) == 2
        assert win.edit_session is not None and win.edit_session.is_dirty is True
        assert panel.asset_list.count() == 2

        # 3. Pickable VTK overlay actors added with per-cell RGBA scalars & toggleable
        actors = win.plotter.renderer.actors
        assert "scene_asset_SA1" in actors
        assert "scene_asset_SA2" in actors
        assert actors["scene_asset_SA1"].GetPickable() == 1
        assert actors["scene_asset_SA2"].GetPickable() == 1
        mapper1 = actors["scene_asset_SA1"].GetMapper()
        assert mapper1.GetArrayName() == "RGBA"
        assert mapper1.GetScalarVisibility() == 1
        assert mapper1.GetScalarModeAsString() == "UseCellData"

        # 4. Walkthrough widget stays lazy and NEVER embeds QWebEngineView inside main QMainWindow
        assert hasattr(win.walkthrough_widget, "launch_window_btn")
        assert win.walkthrough_widget._popup_window is None
        assert win.walkthrough_widget._loaded is False
        assert win.walkthrough_widget.is_server_running is False

        panel.overlay_check.setChecked(False)
        assert "scene_asset_SA1" not in win.plotter.renderer.actors
        assert "scene_asset_SA2" not in win.plotter.renderer.actors
        panel.overlay_check.setChecked(True)
        assert "scene_asset_SA1" in win.plotter.renderer.actors
        assert "scene_asset_SA2" in win.plotter.renderer.actors

        # 4. Walkthrough widget stays lazy until tab switch (still isolated from main window)
        assert win.walkthrough_widget._loaded is False
        assert win.walkthrough_widget.is_server_running is False

        # 5. Switching to "游戏漫游" starts HTTP server & serves /scene_assets/<id>.glb
        win.show_walkthrough_tab()
        assert win.doc_tabs.is_walkthrough_tab_active() is True
        assert win.walkthrough_widget._loaded is True
        assert win.walkthrough_widget.is_server_running is True
        base_url = win.walkthrough_widget.server_url
        assert base_url is not None

        for asset_id in ("SA1", "SA2"):
            with urllib.request.urlopen(f"{base_url}scene_assets/{asset_id}.glb", timeout=5) as resp:
                assert resp.status == 200
                data = resp.read()
                assert data[:4] == b"glTF"
                assert len(data) > 100

        # 6. Export standalone HTML embeds both sceneAssets and solid/floor physics
        html_out = tmp_path / "tower_walkthrough.html"
        html_rep = win.export_walkthrough_html_file(html_out)
        assert html_out.is_file()
        assert html_rep["scene_asset_count"] == 2
        html_text = html_out.read_text(encoding="utf-8")
        match = re.search(
            r"window\.__STRUCTAI_WALKTHROUGH_CONFIG__\s*=\s*(\{.*?\});</script>",
            html_text,
            flags=re.DOTALL,
        )
        assert match is not None
        cfg = json.loads(match.group(1))
        scene_assets_cfg = cfg.get("sceneAssets") or []
        assert len(scene_assets_cfg) == 2
        assert {entry["id"] for entry in scene_assets_cfg} == {"SA1", "SA2"}
        for entry in scene_assets_cfg:
            raw_glb = base64.b64decode(entry["glbBase64"])
            assert raw_glb[:4] == b"glTF"
        payload = cfg.get("payload") or {}
        colliders = payload.get("colliders") or []
        slab_floors = payload.get("slab_floors") or []
        assert any(
            len(box) == 6 and box[0] >= 6.1 and box[1] <= 6.7
            for box in colliders
        )
        assert any(
            len(flr) == 5 and flr[0] <= -1.9 and flr[1] >= 7.9 and abs(flr[4]) < 0.05
            for flr in slab_floors
        )

        # 7. Updating properties and removing via panel signals
        panel.select_asset("SA2")
        assert panel.inspector_group.isEnabled() is True
        panel.opacity_spin.setValue(0.40)
        col_idx = panel.collision_combo.findData("none")
        panel.collision_combo.setCurrentIndex(col_idx)
        panel.offset_x_spin.setValue(1.5)
        panel.offset_y_spin.setValue(-0.5)
        panel.offset_z_spin.setValue(0.25)
        panel.apply_btn.click()

        updated_sa2 = next(a for a in win._model.scene_assets if a.id == "SA2")
        assert updated_sa2.opacity == pytest.approx(0.40)
        assert updated_sa2.collision == "none"
        assert updated_sa2.offset_xyz == pytest.approx((1.5, -0.5, 0.25))

        # Toggle item visibility checkbox off -> hides VTK actor
        sa2_item = panel.asset_list.item(1)
        assert sa2_item is not None
        sa2_item.setCheckState(Qt.CheckState.Unchecked)
        assert next(a for a in win._model.scene_assets if a.id == "SA2").visible is False
        assert "scene_asset_SA2" not in win.plotter.renderer.actors

        # Remove selected asset via panel remove button
        panel.select_asset("SA2")
        panel.remove_btn.click()
        assert [a.id for a in win._model.scene_assets] == ["SA1"]
        assert panel.asset_list.count() == 1
    finally:
        win.close()

    assert _walkthrough_server_threads() == []


def test_viewer_scene_drag_drop_and_rhino_dialog(tmp_path: Path) -> None:
    _ensure_qapp()
    model = _make_sample_frame_model()
    usm_path = tmp_path / "drop_test.usm"
    save_usm(model, usm_path)
    obj_path = _write_box_obj(tmp_path / "dropped_canopy.obj", 0.0, 2.0, 0.0, 2.0, 3.0, 3.5)

    win = StructAIViewerWindow(model=model, model_path=usm_path, headless_test=True)
    try:
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(obj_path))])
        drag = QDragEnterEvent(
            QPoint(10, 10),
            Qt.DropAction.CopyAction,
            mime,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        win.dragEnterEvent(drag)
        assert drag.isAccepted() is True

        drop = QDropEvent(
            QPoint(10, 10),
            Qt.DropAction.CopyAction,
            mime,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        win.dropEvent(drop)
        assert drop.isAccepted() is True
        assert len(win._model.scene_assets) == 1
        assert win._model.scene_assets[0].source_format == "obj"

        # Rhino 9 live import dialog builds valid C# export script without error
        dlg = win._on_import_rhino_scene_dialog()
        assert dlg is not None
        from PySide6.QtWidgets import QPlainTextEdit

        script_editors = dlg.findChildren(QPlainTextEdit)
        assert len(script_editors) == 1
        assert "RhinoSceneAssetExporter" in script_editors[0].toPlainText()
        dlg.close()
    finally:
        win.close()


def test_offline_3dm_import_end_to_end(tmp_path: Path) -> None:
    cad_exe = find_structai_cad_exe()
    assert cad_exe is not None and cad_exe.is_file()

    sample_3dm = _REPO_ROOT / "examples" / "frame_3story.3dm"
    assert sample_3dm.is_file()

    _ensure_qapp()
    model = _make_sample_frame_model()
    usm_path = tmp_path / "frame_with_3dm.usm"
    save_usm(model, usm_path)

    win = StructAIViewerWindow(model=model, model_path=usm_path, headless_test=True)
    try:
        asset, report = win.import_scene_asset_file(
            sample_3dm,
            name="Rhino 3Story Slabs",
            category="facade",
            collision="solid",
        )
        assert asset.id == "SA1"
        assert asset.source_format == "3dm"
        assert asset.triangle_count > 0
        assert report.get("triangle_count", 0) > 0
        assert "scene_asset_SA1" in win.plotter.renderer.actors
        assert win.scene_assets_panel.asset_list.count() == 1
    finally:
        win.close()


class _FakeSceneCopilotHost:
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


def test_copilot_scene_asset_tools_zero_pyside6_routing_and_execution(tmp_path: Path) -> None:
    # 1. Verify tools_export.py has zero PySide6 imports
    tools_export_path = (
        _REPO_ROOT / "python" / "src" / "structai" / "viewer" / "copilot" / "tools_export.py"
    )
    tree = ast.parse(tools_export_path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert all(not alias.name.startswith("PySide6") for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert not (node.module or "").startswith("PySide6")

    # 2. Verify registration & routing keywords
    reg: ToolRegistry = build_default_registry()
    spec_map = {s.name: s for s in reg.list_specs()}
    assert spec_map["import_scene_asset"].risk_level == "edit"
    assert spec_map["manage_scene_assets"].risk_level == "edit"

    for kw in ("导入 3dm 幕墙场景", "调整楼梯碰撞属性", "挂载 STL 配景"):
        assert _should_include_tool("import_scene_asset", {"has_model": False, "user_text": kw})
        assert _should_include_tool("manage_scene_assets", {"has_model": False, "user_text": kw})

    # 3. Execute import_scene_asset and manage_scene_assets (list / update / remove)
    model = _make_sample_frame_model()
    usm_path = tmp_path / "copilot_scene.usm"
    obj_path = _write_box_obj(tmp_path / "west_facade.obj", 0.0, 1.0, 0.0, 4.0, 0.0, 4.0)
    host = _FakeSceneCopilotHost(model, usm_path)

    res_imp = reg.execute(
        "import_scene_asset",
        host,
        {
            "input_path": str(obj_path),
            "name": "West Facade",
            "category": "curtain_wall",
            "collision": "solid",
            "offset_xyz": [1.0, 2.0, 0.0],
            "rotation_z_deg": 45.0,
            "scale": 1.0,
            "opacity": 0.7,
        },
    )
    assert res_imp.ok is True
    assert res_imp.data["asset"]["id"] == "SA1"
    assert res_imp.data["triangle_count"] == 12
    assert len(host.edited) == 1

    res_list = reg.execute("manage_scene_assets", host, {"action": "list"})
    assert res_list.ok is True
    assert res_list.data["count"] == 1
    assert res_list.data["scene_assets"][0]["name"] == "West Facade"

    res_upd = reg.execute(
        "manage_scene_assets",
        host,
        {
            "action": "update",
            "asset_id": "SA1",
            "visible": False,
            "collision": "floor",
            "opacity": 0.5,
            "offset_xyz": [3.0, -1.0, 0.5],
        },
    )
    assert res_upd.ok is True
    assert res_upd.data["asset"]["visible"] is False
    assert res_upd.data["asset"]["collision"] == "floor"
    assert res_upd.data["asset"]["opacity"] == pytest.approx(0.5)
    assert res_upd.data["asset"]["offset_xyz"] == pytest.approx((3.0, -1.0, 0.5))
    assert len(host.edited) == 2

    res_rem = reg.execute(
        "manage_scene_assets",
        host,
        {"action": "remove", "asset_id": "SA1"},
    )
    assert res_rem.ok is True
    assert res_rem.data["removed_id"] == "SA1"
    assert res_rem.data["remaining_count"] == 0
    assert len(host.edited) == 3

    # 4. Also verify live viewer Copilot host preserves scene_assets across notify_model_edited
    _ensure_qapp()
    win = StructAIViewerWindow(model=_make_sample_frame_model(), model_path=usm_path, headless_test=True)
    try:
        assert win._copilot_host is not None
        out = reg.execute(
            "import_scene_asset",
            win._copilot_host,
            {"input_path": str(obj_path), "name": "Live Host Facade", "collision": "solid"},
        )
        assert out.ok is True
        assert len(win._model.scene_assets) == 1
        assert win._model.scene_assets[0].name == "Live Host Facade"
        assert win.scene_assets_panel.asset_list.count() == 1
        assert "scene_asset_SA1" in win.plotter.renderer.actors

        # 5. Blank structural model + imported scene asset auto-frames VTK camera
        blank_asset_obj = _write_box_obj(tmp_path / "remote_blank.obj", 40.0, 50.0, 10.0, 20.0, 0.0, 8.0)
        win.new_model("BlankWithRhino")
        win._camera_initialized = False
        win.import_scene_asset_file(blank_asset_obj, name="RemoteRhino", category="facade")
        assert win._camera_initialized is True
        assert "scene_asset_SA1" in win.plotter.renderer.actors
        focal = win.plotter.camera.focal_point
        assert 35.0 <= focal[0] <= 55.0
        assert 5.0 <= focal[1] <= 25.0
    finally:
        win.close()


def test_scene_asset_3d_pick_highlight_live_move_nudge_and_delete(tmp_path: Path) -> None:
    from PySide6.QtGui import QKeyEvent

    from structai.export import add_custom_scene_elements_to_usm

    _ensure_qapp()
    model = _make_sample_frame_model()
    usm_path = tmp_path / "interactive_scene.usm"
    save_usm(model, usm_path)
    user_obj = _write_box_obj(tmp_path / "user_canopy.obj", 0.0, 3.0, 0.0, 3.0, 4.0, 4.4)

    win = StructAIViewerWindow(model=model, model_path=usm_path, headless_test=True)
    try:
        user_asset, _ = win.import_scene_asset_file(user_obj, name="User Canopy", category="facade")
        created, _ = add_custom_scene_elements_to_usm(
            win._model,
            [
                {"kind": "building", "x": -18.0, "y": 3.0, "width_m": 10.0, "depth_m": 8.0, "height_m": 12.0},
                {"kind": "building", "x": 22.0, "y": 3.0, "width_m": 10.0, "depth_m": 8.0, "height_m": 14.0},
            ],
            assets_dir=tmp_path / "env_assets",
            base_dir=tmp_path,
            name="东西配楼",
        )
        assert len(created) == 2
        win._sync_scene_assets_after_mutation("Added two buildings")
        b1, b2 = created
        panel = win.scene_assets_panel

        # Auto-selects first item when non-empty so inspector & delete button are ready immediately
        assert panel.inspector_group.isEnabled() is True
        assert panel.remove_btn.isEnabled() is True
        assert panel.clear_env_btn.isEnabled() is True

        # 1. Project center of b1 to VTK display coords and pick in 3D (pick_mask="all")
        win.resize(1200, 800)
        win.show()
        win.plotter.view_isometric()
        win.plotter.reset_camera()
        renderer = win.plotter.renderer
        bounds_b1 = win._scene_asset_world_bounds(b1.id)
        assert bounds_b1 is not None
        cx = 0.5 * (bounds_b1[0] + bounds_b1[1])
        cy = 0.5 * (bounds_b1[2] + bounds_b1[3])
        cz = 0.5 * (bounds_b1[4] + bounds_b1[5])
        renderer.SetWorldPoint(cx, cy, cz, 1.0)
        renderer.WorldToDisplay()
        dp = renderer.GetDisplayPoint()
        evt = win._pick_at_display_pos(float(dp[0]), float(dp[1]), multi=False)
        assert evt is not None
        assert evt.object_type == "scene_asset"
        assert evt.object_id == b1.id
        assert ("scene_asset", b1.id) in win._selected_objects
        assert panel.selected_asset_id() == b1.id
        assert "focus_highlight" in win.plotter.renderer.actors

        # Right-click context menu contains move/rotate/hide/delete actions for scene_asset
        ctx_menu = win._show_viewport_context_menu(None)
        assert ctx_menu is not None
        action_texts = [act.text() for act in ctx_menu.actions() if act.text()]
        assert any("删除选中体块" in t for t in action_texts)
        assert any("拖拽移动体块" in t for t in action_texts)

        # 2. Structural priority pick still hits member B1 even when scene assets exist
        b1_mem_mid = (3.0, 0.0, 4.0)
        renderer.SetWorldPoint(*b1_mem_mid, 1.0)
        renderer.WorldToDisplay()
        dp_mem = renderer.GetDisplayPoint()
        evt_mem = win._pick_at_display_pos(float(dp_mem[0]), float(dp_mem[1]), multi=False)
        assert evt_mem is not None
        assert evt_mem.object_type in ("member", "node")

        # 3. Live spinbox edit moves block immediately without clicking Apply
        win._on_scene_asset_selected_in_panel(b1.id)
        panel.select_asset(b1.id, emit_signal=False)
        panel.offset_x_spin.setValue(4.5)
        cur_b1 = next(a for a in win._model.scene_assets if a.id == b1.id)
        assert cur_b1.offset_xyz[0] == pytest.approx(4.5)

        # 4. Quick nudge +Y and +15 deg rotate
        panel.nudge_step_spin.setValue(2.0)
        panel.nudge_buttons["y_plus"].click()
        panel.nudge_buttons["rot_ccw"].click()
        cur_b1 = next(a for a in win._model.scene_assets if a.id == b1.id)
        assert cur_b1.offset_xyz[1] == pytest.approx(2.0)
        assert cur_b1.rotation_z_deg == pytest.approx(15.0)

        # 5. Arrow key nudging & Delete key removes selected block
        win.setFocus()
        key_right = QKeyEvent(
            QKeyEvent.Type.KeyPress, Qt.Key.Key_Right, Qt.KeyboardModifier.NoModifier
        )
        win.keyPressEvent(key_right)
        cur_b1 = next(a for a in win._model.scene_assets if a.id == b1.id)
        assert cur_b1.offset_xyz[0] == pytest.approx(6.5)

        key_del = QKeyEvent(
            QKeyEvent.Type.KeyPress, Qt.Key.Key_Delete, Qt.KeyboardModifier.NoModifier
        )
        win.keyPressEvent(key_del)
        assert all(a.id != b1.id for a in win._model.scene_assets)
        assert f"scene_asset_{b1.id}" not in win.plotter.renderer.actors
        assert any(a.id == b2.id for a in win._model.scene_assets)

        # 6. Clear generated environment keeps user-imported asset
        cleared = win.clear_generated_scene_assets()
        assert cleared == 1
        assert [a.id for a in win._model.scene_assets] == [user_asset.id]
    finally:
        win.close()
