"""Unit tests for walkthrough HTML exporter, asset server, Qt widget, and export package re-exports."""

from __future__ import annotations

import base64
import json
import os
import re
import struct
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtWidgets import QApplication

import structai.export as export_pkg
import structai.viewer.walkthrough as walkthrough_pkg
import structai.viewer.walkthrough.exporter as walkthrough_exporter
from structai.usm import (
    Area,
    Material,
    Member,
    Meta,
    Node,
    SceneAsset,
    Section,
    UsmModel,
    compute_csi_axes,
)
from structai.viewer.walkthrough import (
    WalkthroughWidget,
    export_walkthrough_html,
    render_walkthrough_html_document,
)
from structai.viewer.walkthrough.exporter import (
    collect_walkthrough_scene_assets,
    read_walkthrough_bundle,
)
from structai.viewer.walkthrough.widget import _WalkthroughAssetServer

_MOCK_TEMPLATE = """<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <style>
/*__INLINE_HUD_CSS__*/
  </style>
</head>
<body>
  <div id="app"></div>
  <script>
window.__WALKTHROUGH_CONFIG__ = __WALKTHROUGH_CONFIG_JSON__;
  </script>
  <script>
/*__INLINE_THREE_JS__*/
  </script>
  <script>
/*__INLINE_GLTF_LOADER_JS__*/
  </script>
  <script>
/*__INLINE_ENGINE_JS__*/
  </script>
</body>
</html>
"""


def _ensure_qapp() -> QApplication:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def _create_mock_assets_dir(root: Path) -> Path:
    (root / "assets").mkdir(parents=True, exist_ok=True)
    (root / "template.html").write_text(_MOCK_TEMPLATE, encoding="utf-8")
    (root / "hud.css").write_text(".hud { color: #e2e8f0; }\n", encoding="utf-8")
    (root / "assets" / "three.min.js").write_text(
        "window.THREE = { version: 'r147', esc: '\\1\\n' };\n",
        encoding="utf-8",
    )
    (root / "assets" / "GLTFLoader.js").write_text(
        "window.THREE.GLTFLoader = function() {};\n",
        encoding="utf-8",
    )
    (root / "engine.js").write_text(
        "console.log('walkthrough engine ready');\n",
        encoding="utf-8",
    )
    return root


def _make_simple_portal_model(*, project: str = "PortalWalkthroughTest") -> UsmModel:
    materials = [
        Material(id="Q355B", type="steel", grade="Q355B", e=2.06e8, nu=0.3, density=78.5, fy=355e3),
        Material(id="C30", type="concrete", grade="C30", e=3.0e7, nu=0.2, density=25.0, fc=14.3e3),
    ]
    sections = [
        Section(
            id="HN400x200x8x13",
            shape="i_section",
            dims={"h": 0.40, "bf": 0.20, "tw": 0.008, "tf": 0.013},
            material_id="Q355B",
        ),
        Section(
            id="C500x500",
            shape="rect",
            dims={"h": 0.50, "b": 0.50},
            material_id="C30",
        ),
    ]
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
    node_map = {n.id: n.xyz for n in nodes}

    def _mk_member(mid: str, i_id: str, j_id: str, sec_id: str, role: str) -> Member:
        return Member(
            id=mid,
            i_node=i_id,
            j_node=j_id,
            section_id=sec_id,
            role=role,
            local_axes=compute_csi_axes(node_map[i_id], node_map[j_id], 0.0),
        )

    members = [
        _mk_member("C1", "N1", "N5", "C500x500", "column"),
        _mk_member("C2", "N2", "N6", "C500x500", "column"),
        _mk_member("C3", "N3", "N7", "C500x500", "column"),
        _mk_member("C4", "N4", "N8", "C500x500", "column"),
        _mk_member("B1", "N5", "N6", "HN400x200x8x13", "beam"),
        _mk_member("B2", "N6", "N7", "HN400x200x8x13", "beam"),
        _mk_member("B3", "N7", "N8", "HN400x200x8x13", "beam"),
        _mk_member("B4", "N8", "N5", "HN400x200x8x13", "beam"),
    ]
    areas = [
        Area(
            id="S1",
            node_ids=["N5", "N6", "N7", "N8"],
            thickness=0.12,
            material_id="C30",
            type="slab",
        )
    ]
    return UsmModel(
        meta=Meta(project=project, source="unit_test"),
        materials=materials,
        sections=sections,
        nodes=nodes,
        members=members,
        areas=areas,
    )


def _extract_embedded_config(html: str) -> dict[str, Any]:
    match = re.search(
        r"window\.__WALKTHROUGH_CONFIG__\s*=\s*(\{.*?\});",
        html,
        flags=re.DOTALL,
    )
    assert match is not None, "Could not locate __WALKTHROUGH_CONFIG__ assignment in HTML"
    return json.loads(match.group(1))


def test_export_and_walkthrough_package_reexports() -> None:
    expected_export = {
        "export_usm_to_glb",
        "build_walkthrough_payload",
        "export_usm_to_obj",
        "export_usm_to_ifc",
    }
    assert expected_export.issubset(set(export_pkg.__all__))
    for name in expected_export:
        assert callable(getattr(export_pkg, name))

    expected_walkthrough = {
        "export_walkthrough_html",
        "render_walkthrough_html_document",
        "WalkthroughWidget",
    }
    assert expected_walkthrough.issubset(set(walkthrough_pkg.__all__))
    for name in expected_walkthrough:
        assert getattr(walkthrough_pkg, name) is not None


def test_render_walkthrough_html_inline_and_script_escaping(tmp_path: Path) -> None:
    assets_dir = _create_mock_assets_dir(tmp_path / "wt_assets")
    tricky_name = "Test</script><script>alert('xss')</script><!--comment-->"
    payload = {
        "project": tricky_name,
        "stories": [{"name": "1F", "z_m": 0.0, "spawn_yup": [3.0, 1.65, -3.0]}],
        "inspection_targets": [],
    }

    html = render_walkthrough_html_document(
        payload,
        glb_base64="Z2xURg==",
        glb_url=None,
        inline_assets=True,
        assets_dir=assets_dir,
    )

    assert "/*__INLINE_HUD_CSS__*/" not in html
    assert "__WALKTHROUGH_CONFIG_JSON__" not in html
    assert "/*__INLINE_THREE_JS__*/" not in html
    assert "/*__INLINE_GLTF_LOADER_JS__*/" not in html
    assert "/*__INLINE_ENGINE_JS__*/" not in html

    assert ".hud { color: #e2e8f0; }" in html
    assert "window.THREE = { version: 'r147', esc: '\\1\\n' };" in html
    assert "window.THREE.GLTFLoader = function() {};" in html
    assert "console.log('walkthrough engine ready');" in html

    # Script breakout sequence must be escaped in raw HTML yet decode identically via JSON.
    assert "</script><script>alert" not in html
    assert r"<\/script>" in html
    assert "<!--comment-->" not in html
    assert r"\u003c!--comment-->" in html

    cfg = _extract_embedded_config(html)
    assert cfg["glbBase64"] == "Z2xURg=="
    assert cfg["glbUrl"] is None
    assert cfg["payload"]["project"] == tricky_name


def test_render_walkthrough_html_external_assets_mode(tmp_path: Path) -> None:
    assets_dir = _create_mock_assets_dir(tmp_path / "wt_assets")
    payload = {"project": "InAppDemo", "stories": [], "inspection_targets": []}

    html = render_walkthrough_html_document(
        payload,
        glb_base64="SHOULD_BE_OMITTED",
        glb_url=None,
        inline_assets=False,
        assets_dir=assets_dir,
    )

    assert '<link rel="stylesheet" href="/hud.css">' in html
    assert '<script src="/assets/three.min.js"></script>' in html
    assert '<script src="/assets/GLTFLoader.js"></script>' in html
    assert '<script src="/engine.js"></script>' in html
    assert "SHOULD_BE_OMITTED" not in html

    cfg = _extract_embedded_config(html)
    assert cfg["glbBase64"] is None
    assert cfg["glbUrl"] == "/model.glb"
    assert cfg["payload"]["project"] == "InAppDemo"


def test_render_walkthrough_html_missing_asset_raises(tmp_path: Path) -> None:
    empty_dir = tmp_path / "missing_assets"
    empty_dir.mkdir()
    with pytest.raises(FileNotFoundError, match="template.html"):
        render_walkthrough_html_document({}, inline_assets=True, assets_dir=empty_dir)

    (empty_dir / "template.html").write_text(_MOCK_TEMPLATE, encoding="utf-8")
    with pytest.raises(FileNotFoundError, match="hud.css"):
        render_walkthrough_html_document({}, inline_assets=True, assets_dir=empty_dir)


def test_export_walkthrough_html_writes_offline_document(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assets_dir = _create_mock_assets_dir(tmp_path / "wt_assets")
    monkeypatch.setattr(walkthrough_exporter, "_WALKTHROUGH_DIR", assets_dir)

    model = _make_simple_portal_model(project="OfflinePortal")
    out_file = tmp_path / "nested" / "dir" / "walkthrough.html"

    summary = export_walkthrough_html(model, out_file)

    assert out_file.is_file()
    assert summary["path"] == str(out_file)
    assert summary["file_size_bytes"] == out_file.stat().st_size
    assert summary["glb_size_bytes"] > 100
    assert summary["story_count"] >= 1
    assert summary["inspection_target_count"] >= 1

    html_text = out_file.read_text(encoding="utf-8")
    cfg = _extract_embedded_config(html_text)
    assert cfg["glbUrl"] is None
    assert isinstance(cfg["glbBase64"], str) and len(cfg["glbBase64"]) > 20
    decoded_glb = base64.b64decode(cfg["glbBase64"])
    assert decoded_glb[:4] == b"glTF"
    assert len(decoded_glb) == summary["glb_size_bytes"]


def test_walkthrough_asset_server_serves_and_stops_cleanly(tmp_path: Path) -> None:
    assets_dir = _create_mock_assets_dir(tmp_path / "wt_assets")
    server = _WalkthroughAssetServer(assets_dir=assets_dir)
    assert not server.is_running

    server.start()
    try:
        assert server.is_running
        base_url = server.url
        glb_sample = b"glTF\x02\x00\x00\x00\x14\x00\x00\x00\x00\x00\x00\x00JSON"
        html_sample = "<!doctype html><html><body>walkthrough</body></html>".encode("utf-8")

        rev = server.update_scene(html_sample, glb_sample)
        assert rev == 1

        with urllib.request.urlopen(f"{base_url}index.html?v={rev}", timeout=3.0) as resp:
            assert resp.status == 200
            assert "text/html" in resp.headers.get("Content-Type", "")
            assert resp.read() == html_sample

        with urllib.request.urlopen(f"{base_url}model.glb", timeout=3.0) as resp:
            assert resp.status == 200
            assert resp.headers.get("Content-Type") == "model/gltf-binary"
            assert resp.read() == glb_sample

        with urllib.request.urlopen(f"{base_url}hud.css", timeout=3.0) as resp:
            assert resp.status == 200
            assert b".hud" in resp.read()

        with urllib.request.urlopen(f"{base_url}assets/three.min.js", timeout=3.0) as resp:
            assert resp.status == 200
            assert b"window.THREE" in resp.read()

        with urllib.request.urlopen(f"{base_url}favicon.ico", timeout=3.0) as resp:
            assert resp.status == 204

        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(f"{base_url}does-not-exist", timeout=3.0)
        assert exc_info.value.code == 404
    finally:
        server.stop()

    assert not server.is_running
    assert server._get_html_bytes() == b""
    assert server._get_glb_bytes() == b""


def test_walkthrough_widget_lazy_init_load_and_cleanup(tmp_path: Path) -> None:
    _ensure_qapp()
    assets_dir = _create_mock_assets_dir(tmp_path / "wt_assets")
    model = _make_simple_portal_model(project="WidgetPortal")

    widget = WalkthroughWidget(headless_test=True, assets_dir=assets_dir)
    loaded_events: list[dict[str, Any]] = []
    export_clicks: list[bool] = []
    widget.sceneLoaded.connect(loaded_events.append)
    widget.exportHtmlRequested.connect(lambda: export_clicks.append(True))

    try:
        # Lazy initialization: no server started before ensure_loaded().
        assert not widget.is_loaded
        assert not widget.is_server_running
        assert widget.server_url is None

        widget.set_model(model, auto_load=False)
        assert not widget.is_loaded
        assert not widget.is_server_running

        # Explicit load builds GLB, starts server, serves HTML + GLB.
        assert widget.ensure_loaded() is True
        assert widget.is_loaded
        assert widget.is_server_running
        assert widget.server_url is not None
        assert len(loaded_events) == 1
        assert "WidgetPortal" in widget.status_label.text()

        with urllib.request.urlopen(f"{widget.server_url}?v=1", timeout=3.0) as resp:
            assert resp.status == 200
            served_html = resp.read().decode("utf-8")
        cfg = _extract_embedded_config(served_html)
        assert cfg["glbUrl"] == "/model.glb"
        assert cfg["glbBase64"] is None

        with urllib.request.urlopen(f"{widget.server_url}model.glb", timeout=3.0) as resp:
            assert resp.status == 200
            served_glb = resp.read()
        assert served_glb[:4] == b"glTF"
        assert len(served_glb) == loaded_events[0]["glb_size_bytes"]

        # Clicking export button emits signal when connected (no blocking dialog).
        widget.export_html_btn.click()
        assert export_clicks == [True]
    finally:
        widget.cleanup()

    assert not widget.is_server_running
    assert not widget.is_loaded
    assert widget.server_url is None
    assert widget.last_summary is None


def test_real_walkthrough_assets_if_present(tmp_path: Path) -> None:
    """When real modular frontend files are present, verify end-to-end offline HTML export."""
    real_dir = walkthrough_exporter._WALKTHROUGH_DIR
    js_files = sorted((real_dir / "js").glob("*.js")) if (real_dir / "js").is_dir() else []
    css_files = sorted((real_dir / "css").glob("*.css")) if (real_dir / "css").is_dir() else []
    required = [
        real_dir / "template.html",
        real_dir / "assets" / "three.min.js",
        real_dir / "assets" / "GLTFLoader.js",
    ]
    if not all(p.is_file() for p in required) or not js_files or not css_files:
        pytest.skip("Modular frontend static assets not present")

    assert len(js_files) >= 5
    assert len(css_files) >= 3
    assert not (real_dir / "engine.js").exists()
    assert not (real_dir / "hud.css").exists()

    js_bundle = read_walkthrough_bundle(real_dir, "js")
    css_bundle = read_walkthrough_bundle(real_dir, "css")
    for symbol in (
        "window.__STRUCTAI_WT__",
        "createTwinTailAnimeAvatar",
        "renderMinimap",
        "toggleCameraView",
        "applySceneAssetDisplayState",
    ):
        assert symbol in js_bundle
    assert "#hud-minimap" in css_bundle
    assert "@media (max-width: 900px)" in css_bundle

    model = _make_simple_portal_model(project="RealAssetsPortal")
    out_file = tmp_path / "real_walkthrough.html"
    summary = export_walkthrough_html(model, out_file)

    assert summary["file_size_bytes"] > 500_000
    html = out_file.read_text(encoding="utf-8")
    assert "/*__INLINE_HUD_CSS__*/" not in html
    assert "__WALKTHROUGH_CONFIG_JSON__" not in html
    assert "/*__INLINE_THREE_JS__*/" not in html
    assert "/*__INLINE_GLTF_LOADER_JS__*/" not in html
    assert "/*__INLINE_ENGINE_JS__*/" not in html
    assert "btn-toggle-scene-assets" in html
    assert "createTwinTailAnimeAvatar" in html
    assert "renderMinimap" in html
    assert "toggleCameraView" in html


def test_read_walkthrough_bundle_modular_and_http_serving(tmp_path: Path) -> None:
    mod_dir = tmp_path / "modular_assets"
    (mod_dir / "css").mkdir(parents=True)
    (mod_dir / "js").mkdir(parents=True)
    (mod_dir / "css" / "01_a.css").write_text(".a { color: red; }", encoding="utf-8")
    (mod_dir / "css" / "02_b.css").write_text(".b { color: blue; }", encoding="utf-8")
    (mod_dir / "js" / "01_a.js").write_text("window.A = 1;", encoding="utf-8")
    (mod_dir / "js" / "02_b.js").write_text("window.B = 2;", encoding="utf-8")

    css_bundle = read_walkthrough_bundle(mod_dir, "css")
    js_bundle = read_walkthrough_bundle(mod_dir, "js")
    assert css_bundle == ".a { color: red; }\n\n.b { color: blue; }"
    assert js_bundle == "window.A = 1;\n\nwindow.B = 2;"

    server = _WalkthroughAssetServer(assets_dir=mod_dir)
    server.start()
    try:
        with urllib.request.urlopen(f"{server.url}hud.css", timeout=3.0) as resp:
            assert resp.status == 200
            assert resp.read().decode("utf-8") == css_bundle
        with urllib.request.urlopen(f"{server.url}engine.js", timeout=3.0) as resp:
            assert resp.status == 200
            assert resp.read().decode("utf-8") == js_bundle
    finally:
        server.stop()


def test_export_walkthrough_html_embeds_scene_assets_and_physics(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assets_dir = _create_mock_assets_dir(tmp_path / "wt_assets")
    monkeypatch.setattr(walkthrough_exporter, "_WALKTHROUGH_DIR", assets_dir)

    # Create a valid real GLB by exporting our simple portal model
    base_model = _make_simple_portal_model(project="SceneAssetBase")
    scene_dir = tmp_path / "scene_files"
    scene_dir.mkdir()
    facade_glb = scene_dir / "facade_skin.glb"
    terrace_glb = scene_dir / "terrace_floor.glb"
    export_pkg.export_usm_to_glb(base_model, facade_glb)
    export_pkg.export_usm_to_glb(base_model, terrace_glb)

    # Also test stub-GLB bounds_m fallback
    stub_glb = scene_dir / "stub_wall.glb"
    stub_glb.write_bytes(b"glTF\x02\x00\x00\x00\x14\x00\x00\x00\x00\x00\x00\x00JSON")

    model = _make_simple_portal_model(project="OfflineWithSceneAssets")
    _, base_payload = export_pkg.build_walkthrough_payload(model)
    base_collider_count = len(base_payload["colliders"])
    base_floor_count = len(base_payload["slab_floors"])

    model.scene_assets = [
        SceneAsset(
            id="facade_01",
            name="幕墙外立面",
            source_format="3dm",
            asset_path="scene_files/facade_skin.glb",
            category="curtain_wall",
            offset_xyz=(10.0, 2.0, 0.0),
            rotation_z_deg=90.0,
            scale=1.0,
            opacity=0.65,
            visible=True,
            collision="solid",
            triangle_count=120,
            bounds_m=[0.0, 0.0, 0.0, 6.0, 6.0, 4.0],
        ),
        SceneAsset(
            id="terrace_01",
            name="景观平台",
            source_format="glb",
            asset_path="scene_files/terrace_floor.glb",
            category="terrain",
            offset_xyz=(20.0, 0.0, 0.0),
            rotation_z_deg=0.0,
            scale=1.0,
            opacity=1.0,
            visible=True,
            collision="floor",
            triangle_count=64,
            bounds_m=[0.0, 0.0, 0.0, 6.0, 6.0, 4.0],
        ),
        SceneAsset(
            id="stub_solid",
            name="简化碰撞体",
            source_format="glb",
            asset_path="scene_files/stub_wall.glb",
            category="prop",
            offset_xyz=(30.0, 0.0, 0.0),
            rotation_z_deg=0.0,
            scale=1.0,
            opacity=0.9,
            visible=True,
            collision="solid",
            bounds_m=[-1.0, -1.0, 0.0, 1.0, 1.0, 3.0],
        ),
        SceneAsset(
            id="hidden_prop",
            name="隐藏配景",
            source_format="glb",
            asset_path="scene_files/facade_skin.glb",
            category="prop",
            visible=False,
            collision="solid",
        ),
        SceneAsset(
            id="missing_file",
            name="缺失文件",
            source_format="glb",
            asset_path="scene_files/does_not_exist.glb",
            category="prop",
            visible=True,
            collision="solid",
        ),
    ]

    out_file = tmp_path / "out" / "walkthrough_with_scene.html"
    summary = export_walkthrough_html(model, out_file, base_dir=tmp_path)

    assert summary["scene_asset_count"] == 3
    html_text = out_file.read_text(encoding="utf-8")
    cfg = _extract_embedded_config(html_text)

    assert len(cfg["sceneAssets"]) == 3
    by_id = {entry["id"]: entry for entry in cfg["sceneAssets"]}
    assert set(by_id.keys()) == {"facade_01", "terrace_01", "stub_solid"}

    facade_entry = by_id["facade_01"]
    assert facade_entry["name"] == "幕墙外立面"
    assert facade_entry["glbUrl"] is None
    assert isinstance(facade_entry["glbBase64"], str)
    assert base64.b64decode(facade_entry["glbBase64"])[:4] == b"glTF"
    assert facade_entry["offset_xyz"] == [10.0, 2.0, 0.0]
    assert facade_entry["rotation_z_deg"] == 90.0
    assert facade_entry["opacity"] == 0.65

    # Colliders and walkable floors merged + bounds expanded to include offset=30m stub
    payload = cfg["payload"]
    assert len(payload["colliders"]) > base_collider_count
    assert len(payload["slab_floors"]) > base_floor_count
    assert payload["bounds_yup"]["max"][0] >= 31.0


def test_walkthrough_asset_server_and_widget_serve_scene_assets_via_http(tmp_path: Path) -> None:
    _ensure_qapp()
    assets_dir = _create_mock_assets_dir(tmp_path / "wt_assets")

    # 1. Direct _WalkthroughAssetServer extra_files route verification
    server = _WalkthroughAssetServer(assets_dir=assets_dir)
    server.start()
    try:
        scene_glb_sample = b"glTF\x02\x00\x00\x00\x18\x00\x00\x00\x04\x00\x00\x00JSON{}"
        rev = server.update_scene(
            b"<html>ok</html>",
            b"glTF\x02\x00\x00\x00",
            extra_files={"/scene_assets/curtain_1.glb": scene_glb_sample},
        )
        assert rev == 1

        with urllib.request.urlopen(
            f"{server.url}scene_assets/curtain_1.glb",
            timeout=3.0,
        ) as resp:
            assert resp.status == 200
            assert resp.headers.get("Content-Type") == "model/gltf-binary"
            assert resp.read() == scene_glb_sample

        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(f"{server.url}scene_assets/unknown.glb", timeout=3.0)
        assert exc_info.value.code == 404
    finally:
        server.stop()
    assert server._get_extra_file("/scene_assets/curtain_1.glb") is None

    # 2. WalkthroughWidget end-to-end HTTP serving with zero base64 overhead
    model = _make_simple_portal_model(project="WidgetScenePortal")
    scene_dir = tmp_path / "attached"
    scene_dir.mkdir()
    skin_path = scene_dir / "skin.glb"
    export_pkg.export_usm_to_glb(model, skin_path)
    expected_skin_bytes = skin_path.read_bytes()

    model.scene_assets = [
        SceneAsset(
            id="arch skin/01",
            name="建筑表皮",
            source_format="3dm",
            asset_path="attached/skin.glb",
            category="facade",
            opacity=0.8,
            visible=True,
            collision="solid",
        )
    ]

    entries, extra_files, extra_colliders, extra_floors = collect_walkthrough_scene_assets(
        model,
        base_dir=tmp_path,
        inline_base64=False,
    )
    assert len(entries) == 1
    assert entries[0]["glbBase64"] is None
    assert entries[0]["glbUrl"] == "/scene_assets/arch_skin_01.glb"
    assert extra_files["/scene_assets/arch_skin_01.glb"] == expected_skin_bytes
    assert len(extra_colliders) >= 1
    assert extra_floors == []

    widget = WalkthroughWidget(headless_test=True, assets_dir=assets_dir)
    try:
        widget.set_model(model, base_dir=tmp_path, auto_load=False)
        assert not widget.is_loaded
        assert not widget.is_server_running

        assert widget.ensure_loaded() is True
        assert widget.last_summary is not None
        assert widget.last_summary["scene_asset_count"] == 1
        assert "建筑场景: 1" in widget.status_label.text()

        assert widget.server_url is not None
        with urllib.request.urlopen(f"{widget.server_url}?v=1", timeout=3.0) as resp:
            served_html = resp.read().decode("utf-8")
        cfg = _extract_embedded_config(served_html)
        assert len(cfg["sceneAssets"]) == 1
        assert cfg["sceneAssets"][0]["glbBase64"] is None
        asset_url = cfg["sceneAssets"][0]["glbUrl"]
        assert asset_url == "/scene_assets/arch_skin_01.glb"

        with urllib.request.urlopen(
            f"{widget.server_url}{asset_url.lstrip('/')}",
            timeout=3.0,
        ) as resp:
            assert resp.status == 200
            assert resp.headers.get("Content-Type") == "model/gltf-binary"
            assert resp.read() == expected_skin_bytes
    finally:
        widget.cleanup()


def test_empty_structural_model_with_scene_asset_frames_spawn_and_minimap(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assets_dir = _create_mock_assets_dir(tmp_path / "wt_assets")
    monkeypatch.setattr(walkthrough_exporter, "_WALKTHROUGH_DIR", assets_dir)

    # Create a remote colored GLB away from origin: USM x=[50,70], y=[20,40], z=[0,12]
    skin_src = _make_simple_portal_model(project="OffsetSkin")
    skin_glb = tmp_path / "skin_remote.glb"
    export_pkg.export_usm_to_glb(skin_src, skin_glb)
    glb_bytes, payload_src = export_pkg.build_walkthrough_payload(skin_src)
    assert payload_src

    blank_model = UsmModel(meta=Meta(project="RhinoOnlyScene", units="kN_m_C"))
    base_glb, base_payload = export_pkg.build_walkthrough_payload(blank_model)
    assert base_glb[:4] == b"glTF"
    json_len = struct.unpack_from("<I", base_glb, 12)[0]
    base_gltf = json.loads(base_glb[20 : 20 + json_len].decode("utf-8"))
    assert len(base_gltf.get("scenes") or []) >= 1

    blank_model.scene_assets = [
        SceneAsset(
            id="SA_RHINO",
            name="Remote Building",
            source_format="3dm",
            asset_path=skin_glb.name,
            offset_xyz=(50.0, 20.0, 0.0),
            collision="solid",
        )
    ]

    entries, _, extra_colliders, extra_floors = collect_walkthrough_scene_assets(
        blank_model,
        base_dir=tmp_path,
        inline_base64=True,
    )
    merged = walkthrough_exporter.merge_scene_assets_into_payload(
        base_payload, entries, extra_colliders, extra_floors
    )

    # Empty structural model should adopt scene bounds rather than sticking to [0,0,0]
    assert merged["bounds_yup"]["min"][0] > 40.0
    assert merged["bounds_yup"]["max"][0] > merged["bounds_yup"]["min"][0]
    assert len(merged["stories"]) == 1
    spawn = merged["stories"][0]["spawn_yup"]
    # Spawn stands outside +Z front edge looking at building center, not origin [0, 1.65, 0]
    assert spawn[0] > 40.0
    assert spawn[1] == pytest.approx(merged["bounds_yup"]["min"][1] + 1.65, abs=0.05)
    assert spawn[2] > merged["bounds_yup"]["max"][2]

    st_name = merged["stories"][0]["name"]
    mm_bounds = merged["minimap"]["stories"][st_name]["bounds"]
    assert mm_bounds[0] == pytest.approx(merged["bounds_yup"]["min"][0])
    assert mm_bounds[1] == pytest.approx(merged["bounds_yup"]["max"][0])

    out_html = tmp_path / "rhino_only.html"
    rep = export_walkthrough_html(blank_model, out_html, base_dir=tmp_path)
    assert rep["scene_asset_count"] == 1
    assert out_html.is_file()
