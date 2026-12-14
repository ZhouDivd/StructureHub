"""Integration tests for Viewer walkthrough tab, digital asset exports, and Copilot export tools."""

from __future__ import annotations

import base64
import json
import re
import threading
import urllib.request
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtWidgets import QApplication, QWidget

from structai.usm import (
    Area,
    Material,
    Member,
    Meta,
    Node,
    Section,
    SteelDesignResult,
    UsmModel,
    UsmResults,
    compute_csi_axes,
)
from structai.viewer.app import StructAIViewerWindow
from structai.viewer.copilot.tools import (
    ToolRegistry,
    _should_include_tool,
    build_default_registry,
)
from structai.viewer.document_tabs import DocumentViewportTabs
from structai.viewer.state import GOVERNING_CASE_KEY


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def _make_sample_frame_model(*, with_results: bool = True) -> UsmModel:
    mat_s = Material(id="Q355", type="steel", grade="Q355", e=2.06e8, nu=0.3, density=78.5, fy=355.0)
    mat_c = Material(id="C40", type="concrete", grade="C40", e=3.25e7, nu=0.2, density=25.0, fc=19.1)
    sec_col = Section(
        id="BOX400x400x16",
        shape="box",
        dims={"h": 0.4, "b": 0.4, "tw": 0.016, "tf": 0.016},
        material_id="Q355",
    )
    sec_bm = Section(
        id="HN400x200x8x13",
        shape="i_section",
        dims={"h": 0.4, "b": 0.2, "tw": 0.008, "tf": 0.013},
        material_id="Q355",
    )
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
        _mem("C1", "N1", "N5", "BOX400x400x16", "column"),
        _mem("C2", "N2", "N6", "BOX400x400x16", "column"),
        _mem("C3", "N3", "N7", "BOX400x400x16", "column"),
        _mem("C4", "N4", "N8", "BOX400x400x16", "column"),
        _mem("B1", "N5", "N6", "HN400x200x8x13", "beam"),
        _mem("B2", "N6", "N7", "HN400x200x8x13", "beam"),
        _mem("B3", "N7", "N8", "HN400x200x8x13", "beam"),
        _mem("B4", "N8", "N5", "HN400x200x8x13", "beam"),
    ]
    areas = [
        Area(
            id="S1",
            node_ids=["N5", "N6", "N7", "N8"],
            type="slab",
            section_id="SLAB_150",
            thickness=0.15,
            material_id="C40",
        ),
    ]
    results = None
    if with_results:
        results = UsmResults(
            steel_design={
                "C1": SteelDesignResult(pmm_ratio=0.62, pmm_combo="COMB1", status="OK"),
                "B1": SteelDesignResult(pmm_ratio=0.95, pmm_combo="COMB1", status="OK"),
                "B2": SteelDesignResult(pmm_ratio=1.08, pmm_combo="COMB1", status="OVERSTRESSED"),
            }
        )

    return UsmModel(
        meta=Meta(project="WalkthroughIntegrationFrame", units="kN_m_C"),
        materials=[mat_s, mat_c],
        sections=[sec_col, sec_bm, sec_slab],
        nodes=nodes,
        members=members,
        areas=areas,
        results=results,
    )


class _MockCopilotHost:
    """Minimal CopilotHost stub for exercising export tools without Qt."""

    def __init__(self, model: UsmModel | None, model_path: Path | None = None) -> None:
        self._model = model
        self._model_path = model_path

    def get_model(self) -> UsmModel | None:
        return self._model

    def get_model_path(self) -> Path | None:
        return self._model_path

    def get_edit_session(self) -> Any:
        return None

    def get_selection(self) -> list[tuple[str, str]]:
        return []

    def get_display_state(self) -> dict[str, Any]:
        return {"mode": "model", "case_name": GOVERNING_CASE_KEY}

    def get_last_code_report(self) -> Any:
        return None

    def set_last_code_report(self, report: Any) -> None:
        _ = report

    def apply_viewport_focus(self, **kwargs: Any) -> None:
        _ = kwargs

    def notify_model_edited(self, label: str, *, full_rebuild: bool = False) -> None:
        _ = (label, full_rebuild)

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


def _walkthrough_server_threads() -> list[threading.Thread]:
    return [t for t in threading.enumerate() if t.name == "structai-walkthrough-http" and t.is_alive()]


def test_document_tabs_optional_walkthrough_backwards_compat() -> None:
    _ensure_qapp()
    tabs = DocumentViewportTabs(
        global_widget=QWidget(),
        results_table_widget=QWidget(),
        layout2d_widget=QWidget(),
        headless=True,
    )
    try:
        assert tabs.tab_widget.count() == 4
        assert tabs.walkthrough_widget is None
        assert tabs._walkthrough_tab_index is None
        assert tabs.is_walkthrough_tab_active() is False
        tabs.show_walkthrough_tab()  # no-op when absent
        assert tabs.current_index() == 0
    finally:
        tabs.shutdown()


def test_viewer_walkthrough_tab_lazy_init_activation_and_shutdown() -> None:
    _ensure_qapp()
    model = _make_sample_frame_model(with_results=True)
    win = StructAIViewerWindow(headless_test=True)
    try:
        # 5 tabs including "游戏漫游"
        assert win.doc_tabs.tab_widget.count() == 5
        assert win.doc_tabs.tab_widget.tabText(4) == "游戏漫游"
        assert win.doc_tabs.is_walkthrough_tab_active() is False

        # Export & View actions wired
        assert hasattr(win, "action_export_digital_asset")
        assert hasattr(win, "action_export_walkthrough")
        assert hasattr(win, "action_open_walkthrough")
        popup_menu = win.header_bar.export_menu_btn.menu()
        assert popup_menu is not None
        popup_actions = popup_menu.actions()
        assert win.action_export_digital_asset in popup_actions
        assert win.action_export_walkthrough in popup_actions

        # Lazy init: startup must NOT start server or build GLB
        assert win.walkthrough_widget._loaded is False
        assert win.walkthrough_widget.is_server_running is False
        assert win.walkthrough_widget._server is None

        # load_model() must remain lazy (still no server or GLB build)
        win.load_model(model)
        assert win.walkthrough_widget._loaded is False
        assert win.walkthrough_widget.is_server_running is False
        assert win.walkthrough_widget._server is None

        # Switching across non-walkthrough tabs must NEVER trigger ensure_loaded()
        for idx in (1, 2, 3, 0):
            win.doc_tabs.set_current_index(idx)
            assert win.doc_tabs.is_walkthrough_tab_active() is False
            assert win.walkthrough_widget._loaded is False
            assert win.walkthrough_widget.is_server_running is False

        # Editing while on Global 3D tab keeps walkthrough lazy & dirty
        assert win.apply_section_to_selected("HN400x200x8x13", member_ids=["B1"]) is True
        assert win.walkthrough_widget._loaded is False
        assert win.walkthrough_widget.is_server_running is False

        # Switching to "游戏漫游" tab triggers lazy load & local asset server
        win.show_walkthrough_tab()
        assert win.doc_tabs.is_walkthrough_tab_active() is True
        assert win.walkthrough_widget._loaded is True
        assert win.walkthrough_widget.is_server_running is True
        base_url = win.walkthrough_widget.server_url
        assert base_url is not None and base_url.startswith("http://127.0.0.1:")

        with urllib.request.urlopen(f"{base_url}index.html", timeout=5) as resp:
            assert resp.status == 200
            html_bytes = resp.read()
            assert b"WalkthroughIntegrationFrame" in html_bytes
            assert b"/model.glb" in html_bytes

        with urllib.request.urlopen(f"{base_url}model.glb", timeout=5) as resp:
            assert resp.status == 200
            glb_bytes = resp.read()
            assert glb_bytes[:4] == b"glTF"
            assert len(glb_bytes) > 256
    finally:
        win.close()

    # Shutdown must cleanly stop HTTP server with zero lingering server threads
    assert win.walkthrough_widget.is_server_running is False
    assert win.walkthrough_widget._server is None
    assert _walkthrough_server_threads() == []


def test_viewer_export_digital_asset_and_walkthrough_html(tmp_path: Path) -> None:
    _ensure_qapp()
    model = _make_sample_frame_model(with_results=True)
    win = StructAIViewerWindow(model=model, headless_test=True)
    try:
        # 1. GLB export
        glb_path = tmp_path / "frame_asset.glb"
        glb_rep = win.export_digital_asset(glb_path)
        assert glb_path.is_file()
        assert glb_path.read_bytes()[:4] == b"glTF"
        assert glb_rep["file_size_bytes"] == glb_path.stat().st_size
        assert glb_rep["triangle_count"] > 0

        # 2. OBJ + MTL export
        obj_path = tmp_path / "frame_asset.obj"
        obj_rep = win.export_digital_asset(obj_path, y_up=True)
        mtl_path = Path(obj_rep["mtl_path"])
        assert obj_path.is_file()
        assert mtl_path.is_file()
        assert f"mtllib {mtl_path.name}" in obj_path.read_text(encoding="utf-8")
        assert obj_rep["triangle_count"] > 0

        # 3. IFC4 export
        ifc_path = tmp_path / "frame_asset.ifc"
        ifc_rep = win.export_digital_asset(ifc_path)
        assert ifc_path.is_file()
        ifc_text = ifc_path.read_text(encoding="ascii")
        assert ifc_text.startswith("ISO-10303-21;")
        assert "IFC4" in ifc_text
        assert ifc_rep["column_count"] == 4
        assert ifc_rep["beam_count"] == 4
        assert ifc_rep["slab_count"] == 1

        # 4. .3dm explicitly rejected
        with pytest.raises(ValueError, match="Unsupported digital asset format"):
            win.export_digital_asset(tmp_path / "forbidden.3dm")

        with pytest.raises(ValueError, match="Unsupported digital asset format"):
            win.export_digital_asset(tmp_path / "out.bin", fmt="3dm")

        # 5. Offline HTML walkthrough export
        html_path = tmp_path / "frame_walkthrough.html"
        html_rep = win.export_walkthrough_html_file(html_path)
        assert html_path.is_file()
        assert html_rep["file_size_bytes"] == html_path.stat().st_size
        assert html_rep["story_count"] >= 2
        assert html_rep["inspection_target_count"] >= 1

        html_text = html_path.read_text(encoding="utf-8")
        assert "THREE" in html_text
        assert "GLTFLoader" in html_text
        assert 'src="/assets/three.min.js"' not in html_text

        # Extract embedded config JSON and verify valid base64 GLB payload
        match = re.search(
            r"window\.__STRUCTAI_WALKTHROUGH_CONFIG__\s*=\s*(\{.*?\});</script>",
            html_text,
            flags=re.DOTALL,
        )
        assert match is not None
        cfg = json.loads(match.group(1))
        assert isinstance(cfg["glbBase64"], str) and len(cfg["glbBase64"]) > 100
        decoded_glb = base64.b64decode(cfg["glbBase64"])
        assert decoded_glb[:4] == b"glTF"
    finally:
        win.close()


def test_copilot_export_tools_registration_routing_and_execution(tmp_path: Path) -> None:
    reg: ToolRegistry = build_default_registry()
    spec_map = {s.name: s for s in reg.list_specs()}
    assert "export_digital_asset" in spec_map
    assert "export_walkthrough_html" in spec_map
    assert spec_map["export_digital_asset"].risk_level == "read"
    assert spec_map["export_walkthrough_html"].risk_level == "read"

    # Routing checks
    assert _should_include_tool(
        "export_digital_asset",
        {"has_model": False, "user_text": "你好"},
    ) is False
    assert _should_include_tool(
        "export_walkthrough_html",
        {"has_model": False, "user_text": "你好"},
    ) is False
    assert _should_include_tool(
        "export_digital_asset",
        {"has_model": True, "user_text": "查看模型"},
    ) is True
    assert _should_include_tool(
        "export_walkthrough_html",
        {"has_model": True, "user_text": "查看模型"},
    ) is True
    for kw_text in (
        "帮我导出 GLB 给 Blender 渲染",
        "生成一个离线漫游网页",
        "导出 IFC 模型给 Revit",
        "export walkthrough html",
    ):
        assert _should_include_tool(
            "export_digital_asset",
            {"has_model": False, "user_text": kw_text},
        ) is True
        assert _should_include_tool(
            "export_walkthrough_html",
            {"has_model": False, "user_text": kw_text},
        ) is True

    # Execution with mock CopilotHost
    model = _make_sample_frame_model(with_results=True)
    fake_usm = tmp_path / "demo_frame.usm"
    host = _MockCopilotHost(model, model_path=fake_usm)

    # GLB with default output_path -> <model_dir>/<stem>.glb
    res_glb = reg.execute("export_digital_asset", host, {"format": "glb"})
    assert res_glb.ok is True
    expected_glb = tmp_path / "demo_frame.glb"
    assert Path(res_glb.data["path"]) == expected_glb
    assert expected_glb.is_file() and expected_glb.read_bytes()[:4] == b"glTF"

    # OBJ with explicit output_path & y_up=True
    explicit_obj = tmp_path / "custom_out.obj"
    res_obj = reg.execute(
        "export_digital_asset",
        host,
        {"format": "obj", "output_path": str(explicit_obj), "y_up": True},
    )
    assert res_obj.ok is True
    assert explicit_obj.is_file()
    assert Path(res_obj.data["mtl_path"]).is_file()

    # IFC with default output_path -> <model_dir>/<stem>.ifc
    res_ifc = reg.execute("export_digital_asset", host, {"format": "ifc"})
    assert res_ifc.ok is True
    expected_ifc = tmp_path / "demo_frame.ifc"
    assert Path(res_ifc.data["path"]) == expected_ifc
    assert expected_ifc.is_file() and "IFC4" in expected_ifc.read_text(encoding="ascii")

    # Unsupported 3dm format fails cleanly
    res_bad = reg.execute("export_digital_asset", host, {"format": "3dm"})
    assert res_bad.ok is False

    # Walkthrough HTML with default output_path -> <model_dir>/<stem>_walkthrough.html
    res_html = reg.execute("export_walkthrough_html", host, {})
    assert res_html.ok is True
    expected_html = tmp_path / "demo_frame_walkthrough.html"
    assert Path(res_html.data["path"]) == expected_html
    assert expected_html.is_file()
    assert res_html.data["story_count"] >= 2
    assert res_html.data["inspection_target_count"] >= 1
