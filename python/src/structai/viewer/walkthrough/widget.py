"""In-app Qt WebEngine 3D walkthrough widget backed by an in-memory local HTTP asset server."""

from __future__ import annotations

import os
import threading
import urllib.parse
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Literal

from PySide6.QtCore import QMetaMethod, Qt, QUrl, Signal
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from structai.export.export_glb import build_walkthrough_payload
from structai.usm import UsmModel
from structai.viewer.state import GOVERNING_CASE_KEY
from structai.viewer.walkthrough.exporter import (
    collect_walkthrough_scene_assets,
    export_walkthrough_html,
    merge_scene_assets_into_payload,
    read_walkthrough_bundle,
    render_walkthrough_html_document,
)

_WALKTHROUGH_DIR = Path(__file__).resolve().parent

_BUNDLE_ROUTES: dict[str, tuple[Literal["css", "js"], str]] = {
    "/hud.css": ("css", "text/css; charset=utf-8"),
    "/engine.js": ("js", "application/javascript; charset=utf-8"),
}

_STATIC_ROUTES: dict[str, tuple[str, str]] = {
    "/assets/three.min.js": ("assets/three.min.js", "application/javascript; charset=utf-8"),
    "/assets/GLTFLoader.js": ("assets/GLTFLoader.js", "application/javascript; charset=utf-8"),
}


class _QuietThreadingHTTPServer(ThreadingHTTPServer):
    """Loopback HTTP server with daemon worker threads for clean, non-blocking shutdown."""

    daemon_threads = True
    allow_reuse_address = True


class _WalkthroughAssetServer:
    """Lightweight in-memory localhost HTTP server for serving walkthrough HTML, GLB, and JS/CSS."""

    def __init__(self, *, assets_dir: Path | None = None) -> None:
        self._assets_dir = Path(assets_dir) if assets_dir is not None else _WALKTHROUGH_DIR
        self._lock = threading.Lock()
        self._html_bytes: bytes = b""
        self._glb_bytes: bytes = b""
        self._extra_files: dict[str, bytes] = {}
        self._revision: int = 0
        self._server: _QuietThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def is_running(self) -> bool:
        return self._server is not None and self._thread is not None and self._thread.is_alive()

    @property
    def port(self) -> int:
        if self._server is None:
            raise RuntimeError("Walkthrough asset server is not running.")
        return int(self._server.server_address[1])

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/"

    @property
    def revision(self) -> int:
        with self._lock:
            return self._revision

    def start(self) -> None:
        """Start the loopback server on an ephemeral port if not already running."""
        if self.is_running:
            return

        owner = self

        class _Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

            def _send_bytes(
                self,
                status: HTTPStatus,
                body: bytes,
                content_type: str,
                *,
                head_only: bool,
                no_cache: bool = True,
            ) -> None:
                self.send_response(int(status))
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                if no_cache:
                    self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
                self.send_header("Connection", "close")
                self.end_headers()
                if not head_only and body:
                    try:
                        self.wfile.write(body)
                    except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                        pass

            def _handle(self, *, head_only: bool) -> None:
                req_path = urllib.parse.urlsplit(self.path).path

                if req_path in ("/", "/index.html"):
                    html_bytes = owner._get_html_bytes()
                    if not html_bytes:
                        self._send_bytes(
                            HTTPStatus.SERVICE_UNAVAILABLE,
                            b"Walkthrough scene not initialized.",
                            "text/plain; charset=utf-8",
                            head_only=head_only,
                        )
                        return
                    self._send_bytes(
                        HTTPStatus.OK,
                        html_bytes,
                        "text/html; charset=utf-8",
                        head_only=head_only,
                    )
                    return

                if req_path == "/model.glb":
                    glb_bytes = owner._get_glb_bytes()
                    if not glb_bytes:
                        self._send_bytes(
                            HTTPStatus.NOT_FOUND,
                            b"Model GLB not available.",
                            "text/plain; charset=utf-8",
                            head_only=head_only,
                        )
                        return
                    self._send_bytes(
                        HTTPStatus.OK,
                        glb_bytes,
                        "model/gltf-binary",
                        head_only=head_only,
                    )
                    return

                extra_bytes = owner._get_extra_file(req_path)
                if extra_bytes is None:
                    decoded_path = urllib.parse.unquote(req_path)
                    if decoded_path != req_path:
                        extra_bytes = owner._get_extra_file(decoded_path)
                if extra_bytes is not None:
                    mime_type = (
                        "model/gltf-binary"
                        if req_path.lower().endswith(".glb")
                        else "application/octet-stream"
                    )
                    self._send_bytes(
                        HTTPStatus.OK,
                        extra_bytes,
                        mime_type,
                        head_only=head_only,
                    )
                    return

                if req_path.startswith("/scene_assets/"):
                    self._send_bytes(
                        HTTPStatus.NOT_FOUND,
                        b"Scene asset not available.",
                        "text/plain; charset=utf-8",
                        head_only=head_only,
                    )
                    return

                bundle_entry = _BUNDLE_ROUTES.get(req_path)
                if bundle_entry is not None:
                    kind, mime_type = bundle_entry
                    try:
                        body = read_walkthrough_bundle(owner._assets_dir, kind).encode("utf-8")
                    except FileNotFoundError as exc:
                        self._send_bytes(
                            HTTPStatus.NOT_FOUND,
                            str(exc).encode("utf-8"),
                            "text/plain; charset=utf-8",
                            head_only=head_only,
                        )
                        return
                    self._send_bytes(
                        HTTPStatus.OK,
                        body,
                        mime_type,
                        head_only=head_only,
                        no_cache=False,
                    )
                    return

                static_entry = _STATIC_ROUTES.get(req_path)
                if static_entry is not None:
                    rel_path, mime_type = static_entry
                    file_path = owner._assets_dir / rel_path
                    if not file_path.is_file():
                        self._send_bytes(
                            HTTPStatus.NOT_FOUND,
                            f"Asset not found: {rel_path}".encode("utf-8"),
                            "text/plain; charset=utf-8",
                            head_only=head_only,
                        )
                        return
                    self._send_bytes(
                        HTTPStatus.OK,
                        file_path.read_bytes(),
                        mime_type,
                        head_only=head_only,
                        no_cache=False,
                    )
                    return

                if req_path == "/favicon.ico":
                    self.send_response(int(HTTPStatus.NO_CONTENT))
                    self.send_header("Content-Length", "0")
                    self.send_header("Connection", "close")
                    self.end_headers()
                    return

                self._send_bytes(
                    HTTPStatus.NOT_FOUND,
                    b"Not Found",
                    "text/plain; charset=utf-8",
                    head_only=head_only,
                )

            def do_GET(self) -> None:
                self._handle(head_only=False)

            def do_HEAD(self) -> None:
                self._handle(head_only=True)

        self._server = _QuietThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self._thread = threading.Thread(
            target=self._server.serve_forever,
            kwargs={"poll_interval": 0.1},
            name="structai-walkthrough-http",
            daemon=True,
        )
        self._thread.start()

    def _get_html_bytes(self) -> bytes:
        with self._lock:
            return self._html_bytes

    def _get_glb_bytes(self) -> bytes:
        with self._lock:
            return self._glb_bytes

    def _get_extra_file(self, path: str) -> bytes | None:
        with self._lock:
            return self._extra_files.get(path)

    def update_scene(
        self,
        html_bytes: bytes,
        glb_bytes: bytes,
        extra_files: dict[str, bytes] | None = None,
    ) -> int:
        """Atomically replace served HTML, GLB, and optional scene asset buffers and bump revision."""
        normalized_extra: dict[str, bytes] = {}
        if extra_files:
            for route, data in extra_files.items():
                key = route if route.startswith("/") else f"/{route}"
                normalized_extra[key] = bytes(data)
        with self._lock:
            self._html_bytes = bytes(html_bytes)
            self._glb_bytes = bytes(glb_bytes)
            self._extra_files = normalized_extra
            self._revision += 1
            return self._revision

    def clear_scene(self) -> None:
        """Release cached in-memory HTML, GLB, and scene asset buffers without stopping server."""
        with self._lock:
            self._html_bytes = b""
            self._glb_bytes = b""
            self._extra_files = {}

    def stop(self) -> None:
        """Stop the HTTP server, join its thread, and free cached in-memory bytes."""
        server = self._server
        thread = self._thread
        self._server = None
        self._thread = None

        if server is not None:
            try:
                server.shutdown()
            finally:
                server.server_close()

        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)

        self.clear_scene()


class WalkthroughWidget(QWidget):
    """Lazy-initialized Qt WebEngine 3D structural walkthrough viewport widget."""

    exportHtmlRequested = Signal()
    sceneLoaded = Signal(dict)

    def __init__(
        self,
        *,
        headless_test: bool = False,
        assets_dir: str | Path | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("WalkthroughWidget")
        self._headless = (
            headless_test or os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen"
        )
        self._assets_dir = Path(assets_dir) if assets_dir is not None else _WALKTHROUGH_DIR

        self._model: UsmModel | None = None
        self._case_name: str = GOVERNING_CASE_KEY
        self._detail_level: str = "auto"
        self._base_dir: Path | None = None
        self._dirty: bool = False
        self._loaded: bool = False
        self._revision: int = 0
        self._last_summary: dict[str, Any] | None = None
        self._server: _WalkthroughAssetServer | None = None
        self._popup_window: QWidget | None = None
        self._popup_status_label: QLabel | None = None
        self._web_view: Any | None = None
        self._fallback_label: QLabel | None = None

        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # Compact top action bar
        self.top_bar = QFrame(self)
        self.top_bar.setObjectName("walkthroughSubBar")
        bar_layout = QHBoxLayout(self.top_bar)
        bar_layout.setContentsMargins(8, 4, 8, 4)
        bar_layout.setSpacing(8)

        self.status_label = QLabel("模型: 未加载 | 楼层数: 0 | 巡检目标数: 0", self.top_bar)
        self.status_label.setObjectName("walkthroughStatusLabel")
        bar_layout.addWidget(self.status_label, stretch=1)

        self.refresh_btn = QPushButton("刷新模型", self.top_bar)
        self.refresh_btn.clicked.connect(self.refresh_now)
        bar_layout.addWidget(self.refresh_btn)

        self.open_window_top_btn = QPushButton("独立窗口漫游", self.top_bar)
        self.open_window_top_btn.clicked.connect(self.open_walkthrough_window)
        bar_layout.addWidget(self.open_window_top_btn)

        self.open_browser_btn = QPushButton("在浏览器打开", self.top_bar)
        self.open_browser_btn.clicked.connect(self.open_in_browser)
        bar_layout.addWidget(self.open_browser_btn)

        self.export_html_btn = QPushButton("导出离线漫游网页 (.html)...", self.top_bar)
        self.export_html_btn.clicked.connect(self._on_export_html_clicked)
        bar_layout.addWidget(self.export_html_btn)

        root_layout.addWidget(self.top_bar)

        # Isolated launcher dashboard (never embeds QWebEngineView inside main VTK window)
        self.canvas_host = QWidget(self)
        self._canvas_layout = QVBoxLayout(self.canvas_host)
        self._canvas_layout.setContentsMargins(24, 24, 24, 24)
        self._canvas_layout.setSpacing(12)
        self._canvas_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        dashboard_card = QFrame(self.canvas_host)
        dashboard_card.setObjectName("walkthroughDashboardCard")
        dashboard_card.setMaximumWidth(660)
        dashboard_card.setStyleSheet(
            "#walkthroughDashboardCard {"
            "  background-color: #161d29;"
            "  border: 1px solid #2b384b;"
            "  border-radius: 12px;"
            "}"
        )
        card_layout = QVBoxLayout(dashboard_card)
        card_layout.setContentsMargins(26, 24, 26, 24)
        card_layout.setSpacing(14)

        title_lbl = QLabel("StructAI 3D 游戏漫游与实景巡检", dashboard_card)
        title_lbl.setStyleSheet("font-size: 18px; font-weight: 700; color: #f1f5f9;")
        card_layout.addWidget(title_lbl)

        self.dashboard_subtitle_label = QLabel(
            "为避免 Qt WebEngine 与 VTK 3D 视口共享窗口引发画面冲突，"
            "游戏漫游在独立顶层窗口或系统浏览器中流畅运行。",
            dashboard_card,
        )
        self.dashboard_subtitle_label.setWordWrap(True)
        self.dashboard_subtitle_label.setStyleSheet("font-size: 12px; color: #94a3b8;")
        card_layout.addWidget(self.dashboard_subtitle_label)

        self._fallback_label = QLabel(
            "切换到“游戏漫游”标签页时自动初始化 3D 漫游服务…",
            dashboard_card,
        )
        self._fallback_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self._fallback_label.setWordWrap(True)
        self._fallback_label.setStyleSheet(
            "padding: 12px; border-radius: 8px; background: #0f172a; "
            "border: 1px solid #253247; color: #cbd5e1; font-size: 12px;"
        )
        card_layout.addWidget(self._fallback_label)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)

        self.launch_window_btn = QPushButton("启动独立 3D 游戏漫游窗口 (推荐)", dashboard_card)
        self.launch_window_btn.setStyleSheet(
            "QPushButton { background: #2563eb; color: #ffffff; border: none; "
            "border-radius: 6px; padding: 10px 18px; font-weight: 600; font-size: 13px; }"
            "QPushButton:hover { background: #1d4ed8; }"
        )
        self.launch_window_btn.clicked.connect(self.open_walkthrough_window)
        btn_row.addWidget(self.launch_window_btn)

        self.launch_browser_btn = QPushButton("在系统浏览器打开 (Chrome / Edge)", dashboard_card)
        self.launch_browser_btn.setStyleSheet(
            "QPushButton { background: #1e293b; color: #e2e8f0; border: 1px solid #334155; "
            "border-radius: 6px; padding: 10px 14px; font-size: 12px; }"
            "QPushButton:hover { background: #273549; }"
        )
        self.launch_browser_btn.clicked.connect(self.open_in_browser)
        btn_row.addWidget(self.launch_browser_btn)

        self.launch_export_btn = QPushButton("导出离线漫游网页 (.html)...", dashboard_card)
        self.launch_export_btn.setStyleSheet(
            "QPushButton { background: #1e293b; color: #e2e8f0; border: 1px solid #334155; "
            "border-radius: 6px; padding: 10px 14px; font-size: 12px; }"
            "QPushButton:hover { background: #273549; }"
        )
        self.launch_export_btn.clicked.connect(self._on_export_html_clicked)
        btn_row.addWidget(self.launch_export_btn)
        card_layout.addLayout(btn_row)

        controls_hint = QLabel(
            "操控说明: WASD 移动 | 鼠标视角 | Shift 冲刺 | Space 跳跃/上升 | C 下蹲/下降 | "
            "F 贴地行走/自由飞行 | V 第一/第三人称 (双马尾少女) | "
            "B 切换建筑表皮 (实景/半透/纯结构) | 1/2/3 渲染模式 | G 隐患巡检",
            dashboard_card,
        )
        controls_hint.setWordWrap(True)
        controls_hint.setStyleSheet("font-size: 11px; color: #64748b; padding-top: 4px;")
        card_layout.addWidget(controls_hint)

        self._canvas_layout.addWidget(dashboard_card)
        root_layout.addWidget(self.canvas_host, stretch=1)

    @property
    def is_loaded(self) -> bool:
        return self._loaded

    @property
    def is_server_running(self) -> bool:
        return self._server is not None and self._server.is_running

    @property
    def server_url(self) -> str | None:
        if self._server is None or not self._server.is_running:
            return None
        return self._server.url

    @property
    def last_summary(self) -> dict[str, Any] | None:
        return dict(self._last_summary) if self._last_summary is not None else None

    def _ensure_popup_web_view(self) -> Any | None:
        """Create an isolated top-level WebEngine window so VTK WGL rendering is never disturbed."""
        if self._headless:
            if self._fallback_label is not None:
                self._fallback_label.setText("无头测试模式 (Headless): 已跳过独立 WebEngine 窗口初始化。")
            return None

        if self._popup_window is not None and self._web_view is not None:
            return self._web_view

        try:
            from PySide6.QtWebEngineCore import QWebEngineSettings
            from PySide6.QtWebEngineWidgets import QWebEngineView
        except Exception as exc:  # pragma: no cover - environment dependent
            if self._fallback_label is not None:
                self._fallback_label.setText(
                    f"内置 Qt WebEngine 不可用 ({exc})。\n"
                    "可点击“在系统浏览器打开”或“导出离线漫游网页 (.html)...”进行 3D 漫游。"
                )
            return None

        popup = QWidget(None, Qt.WindowType.Window)
        popup.setObjectName("StructAIWalkthroughPopupWindow")
        popup.setWindowTitle("StructAI 3D 游戏漫游")
        popup.resize(1280, 800)

        popup_layout = QVBoxLayout(popup)
        popup_layout.setContentsMargins(0, 0, 0, 0)
        popup_layout.setSpacing(0)

        popup_bar = QFrame(popup)
        popup_bar.setObjectName("walkthroughPopupBar")
        popup_bar.setStyleSheet(
            "#walkthroughPopupBar { background: #111827; border-bottom: 1px solid #243044; }"
        )
        bar_layout = QHBoxLayout(popup_bar)
        bar_layout.setContentsMargins(10, 6, 10, 6)
        bar_layout.setSpacing(8)

        popup_status = QLabel("StructAI 3D 游戏漫游", popup_bar)
        popup_status.setStyleSheet("color: #cbd5e1; font-size: 12px;")
        bar_layout.addWidget(popup_status, stretch=1)

        btn_refresh = QPushButton("刷新模型", popup_bar)
        btn_refresh.clicked.connect(self.refresh_now)
        bar_layout.addWidget(btn_refresh)

        btn_browser = QPushButton("在浏览器打开", popup_bar)
        btn_browser.clicked.connect(self.open_in_browser)
        bar_layout.addWidget(btn_browser)

        btn_export = QPushButton("导出离线 HTML...", popup_bar)
        btn_export.clicked.connect(self._on_export_html_clicked)
        bar_layout.addWidget(btn_export)

        popup_layout.addWidget(popup_bar)

        view = QWebEngineView(popup)
        settings = view.settings()
        wa = QWebEngineSettings.WebAttribute
        settings.setAttribute(wa.WebGLEnabled, True)
        settings.setAttribute(wa.Accelerated2dCanvasEnabled, True)
        settings.setAttribute(wa.JavascriptEnabled, True)
        popup_layout.addWidget(view, stretch=1)

        self._popup_window = popup
        self._popup_status_label = popup_status
        self._web_view = view
        return self._web_view

    def open_walkthrough_window(self) -> bool:
        """Ensure the walkthrough scene is ready and open it in an isolated top-level window."""
        if not self.ensure_loaded():
            return False
        if self._headless:
            return True

        web_view = self._ensure_popup_web_view()
        if web_view is None or self._popup_window is None:
            return self.open_in_browser()

        assert self._server is not None
        page_url = f"{self._server.url}?v={self._revision}"
        web_view.setUrl(QUrl(page_url))
        if self._popup_status_label is not None:
            self._popup_status_label.setText(self.status_label.text())
        self._popup_window.show()
        self._popup_window.raise_()
        self._popup_window.activateWindow()
        return True

    def set_model(
        self,
        model: UsmModel | None,
        *,
        case_name: str = GOVERNING_CASE_KEY,
        detail_level: str = "auto",
        base_dir: str | Path | None = None,
        auto_load: bool = False,
    ) -> None:
        """Bind a USM model without eagerly building GLB unless ``auto_load`` or visible."""
        self._model = model
        self._case_name = case_name
        self._detail_level = detail_level
        self._base_dir = Path(base_dir) if base_dir is not None else None
        self._dirty = True

        if model is None:
            self._loaded = False
            self._last_summary = None
            self.status_label.setText("模型: 未加载 | 楼层数: 0 | 巡检目标数: 0")
            if self._server is not None:
                self._server.clear_scene()
            if self._web_view is not None:
                self._web_view.setUrl(QUrl("about:blank"))
            return

        project_name = (model.meta.project or "").strip() or "未命名模型"
        self.status_label.setText(f"模型: {project_name} | 待刷新")

        if auto_load or self.isVisible():
            self.ensure_loaded()

    def refresh_from_model(
        self,
        model: UsmModel,
        *,
        case_name: str = GOVERNING_CASE_KEY,
        detail_level: str = "auto",
        base_dir: str | Path | None = None,
    ) -> bool:
        """Bind ``model`` and immediately build and load the walkthrough scene."""
        self._model = model
        self._case_name = case_name
        self._detail_level = detail_level
        if base_dir is not None:
            self._base_dir = Path(base_dir)
        self._dirty = True
        return self.ensure_loaded(force=True)

    def refresh_now(self) -> bool:
        """Force a fresh GLB build and reload for the currently bound model."""
        return self.ensure_loaded(force=True)

    def ensure_loaded(self, *, force: bool = False) -> bool:
        """Build GLB + HTML payload, start/update the local server, and load in WebEngine."""
        if self._model is None:
            self.status_label.setText("模型: 未加载 | 请先打开结构模型")
            return False

        if (
            self._loaded
            and not self._dirty
            and not force
            and self._server is not None
            and self._server.is_running
        ):
            return True

        glb_bytes, payload = build_walkthrough_payload(
            self._model,
            case_name=self._case_name,
            detail_level=self._detail_level,
        )
        scene_asset_entries, extra_files, extra_colliders, extra_floors = (
            collect_walkthrough_scene_assets(
                self._model,
                base_dir=self._base_dir,
                inline_base64=False,
            )
        )
        merge_scene_assets_into_payload(
            payload,
            scene_asset_entries,
            extra_colliders,
            extra_floors,
        )
        html_text = render_walkthrough_html_document(
            payload,
            glb_base64=None,
            glb_url="/model.glb",
            scene_assets=scene_asset_entries,
            inline_assets=False,
            assets_dir=self._assets_dir,
        )

        if self._server is None:
            self._server = _WalkthroughAssetServer(assets_dir=self._assets_dir)
        if not self._server.is_running:
            self._server.start()

        self._revision = self._server.update_scene(
            html_text.encode("utf-8"),
            glb_bytes,
            extra_files=extra_files,
        )
        self._dirty = False
        self._loaded = True

        project_name = (payload.get("project") or self._model.meta.project or "").strip() or "未命名模型"
        story_count = len(payload.get("stories", []))
        target_count = len(payload.get("inspection_targets", []))
        scene_asset_count = len(scene_asset_entries)
        scene_suffix = f" | 建筑场景: {scene_asset_count}" if scene_asset_count > 0 else ""
        self.status_label.setText(
            f"模型: {project_name} | 楼层数: {story_count} | 巡检目标数: {target_count}{scene_suffix}"
        )

        page_url = f"{self._server.url}?v={self._revision}"
        summary: dict[str, Any] = {
            "project": project_name,
            "url": page_url,
            "revision": self._revision,
            "glb_size_bytes": len(glb_bytes),
            "story_count": story_count,
            "inspection_target_count": target_count,
            "scene_asset_count": scene_asset_count,
        }
        self._last_summary = summary

        if (
            self._popup_window is not None
            and self._popup_window.isVisible()
            and self._web_view is not None
        ):
            self._web_view.setUrl(QUrl(page_url))
            if self._popup_status_label is not None:
                self._popup_status_label.setText(self.status_label.text())

        if self._fallback_label is not None:
            self._fallback_label.setText(
                f"漫游服务已就绪: {page_url}\n"
                f"模型: {project_name} | 楼层数: {story_count} | "
                f"巡检目标数: {target_count}{scene_suffix}\n"
                "点击下方“启动独立 3D 游戏漫游窗口”或在浏览器中打开。"
            )

        self.sceneLoaded.emit(dict(summary))
        return True

    def open_in_browser(self) -> bool:
        """Ensure the walkthrough scene is served and open it in the system browser."""
        if not self.ensure_loaded():
            return False
        assert self._server is not None
        url = f"{self._server.url}?v={self._revision}"
        webbrowser.open(url)
        return True

    def export_html_dialog(self) -> dict[str, Any] | None:
        """Prompt for a destination ``.html`` file and write a self-contained offline walkthrough."""
        if self._model is None:
            QMessageBox.information(self, "导出离线漫游网页", "当前未加载结构模型。")
            return None

        default_stem = (self._model.meta.project or "walkthrough").strip() or "walkthrough"
        default_name = f"{default_stem}_walkthrough.html"
        out_path, _ = QFileDialog.getSaveFileName(
            self,
            "导出离线漫游网页 (.html)",
            default_name,
            "HTML Walkthrough (*.html)",
        )
        if not out_path:
            return None

        try:
            summary = export_walkthrough_html(
                self._model,
                out_path,
                case_name=self._case_name,
                detail_level=self._detail_level,
                base_dir=self._base_dir,
            )
        except Exception as exc:
            QMessageBox.critical(self, "导出失败", f"导出离线漫游网页失败:\n{exc}")
            return None

        self.status_label.setText(
            f"已导出离线漫游网页: {Path(summary['path']).name} "
            f"({summary['file_size_bytes'] / 1024:.1f} KB)"
        )
        return summary

    def _on_export_html_clicked(self) -> None:
        if self.isSignalConnected(QMetaMethod.fromSignal(self.exportHtmlRequested)):
            self.exportHtmlRequested.emit()
            return
        self.export_html_dialog()

    def cleanup(self) -> None:
        """Stop the local asset server, release GLB memory, and close the popup WebEngine window."""
        if self._web_view is not None:
            try:
                self._web_view.setUrl(QUrl("about:blank"))
                self._web_view.deleteLater()
            except RuntimeError:
                pass
            self._web_view = None

        if self._popup_window is not None:
            try:
                self._popup_window.close()
                self._popup_window.deleteLater()
            except RuntimeError:
                pass
            self._popup_window = None
            self._popup_status_label = None

        if self._server is not None:
            self._server.stop()
            self._server = None

        self._loaded = False
        self._dirty = self._model is not None
        self._last_summary = None

    def closeEvent(self, event: QCloseEvent) -> None:
        self.cleanup()
        super().closeEvent(event)


__all__ = [
    "WalkthroughWidget",
    "_WalkthroughAssetServer",
]
