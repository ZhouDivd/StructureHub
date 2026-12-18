"""Unified 1.5px linear SVG icon provider and HiDPI cache for StructAI Workbench."""

from __future__ import annotations

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

ICON_PATHS: dict[str, str] = {
    # --- Brand & Header / Menus (1.5px 24x24 linear engineering style) ---
    "menu": "M4 6h16M4 12h16M4 18h16",
    "logo": "M4 20V8l8-4 8 4v12M4 12h16M8 20V10M16 20V10",
    "new_file": "M14 3H6a1 1 0 0 0-1 1v16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V8zM14 3v5h5M12 11v6M9 14h6",
    "open": "M3 7a1 1 0 0 1 1-1h5l2 2h9a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1z",
    "save": "M5 3h11l3 3v15H5zM8 3v5h7V3M8 14h8v7H8z",
    "close": "M18 6L6 18M6 6l12 12",
    "x_close": "M18 6L6 18M6 6l12 12",
    "undo": "M8 5 3 10l5 5M3 10h11a6 6 0 0 1 0 12",
    "redo": "M16 5l5 5-5 5M21 10H10a6 6 0 0 0 0 12",
    "panel_left": "M3 4h18a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2zM9 4v16",
    "panel_right": "M3 4h18a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2zM15 4v16",
    "viewport_split": "M3 4h18v16H3zM12 4v16M3 12h18",
    "export": "M12 3v12m0 0 4-4m-4 4-4-4M4 17v3h16v-3",
    "import_model": "M12 3v12m0 0 4-4m-4 4-4-4M4 17v3h16v-3",
    "theme_dark": "M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z",
    "theme_light": (
        "M12 2v2M12 20v2M2 12h2M20 12h2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4"
        "M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8z"
    ),
    "theme": (
        "M12 2v2M12 20v2M2 12h2M20 12h2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4"
        "M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8z"
    ),
    "chevron_down": "m6 9 6 6 6-6",
    "chevron_up": "m6 15 6-6 6 6",
    "chevron_left": "m15 6-6 6 6 6",
    "chevron_right": "m9 6 6 6-6 6",
    "search": "M11 5a6 6 0 1 0 0 12 6 6 0 0 0 0-12zM20 20l-3.5-3.5",
    "check": "m5 13 4 4L19 7",
    "session": "M4 5h16v14H4zM8 9h8M8 13h5",
    # --- Activity Rail (matching HTML design ICONS / NX_ICONS) ---
    "pipeline": "M4 5h16M4 12h10M4 19h16M17 10l3 2-3 2",
    "rail_pipeline": "M4 5h16M4 12h10M4 19h16M17 10l3 2-3 2",
    "filter": "M4 5h16l-6 7v6l-4 2v-8z",
    "rail_filter": "M4 5h16l-6 7v6l-4 2v-8z",
    "edit": "M4 20h4L20 8l-4-4L4 16zM14 6l4 4",
    "rail_edit": "M4 20h4L20 8l-4-4L4 16zM14 6l4 4",
    "vtu": "M12 3v6m0 6v6M3 12h6m6 0h6M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z",
    "rail_vtu": "M12 3v6m0 6v6M3 12h6m6 0h6M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z",
    "solve": "M5 4l14 8-14 8z",
    "rail_solve": "M5 4l14 8-14 8z",
    "style": "M12 3a9 9 0 1 0 0 18c1.5 0 2-1 1.5-2S12 17 13 16h3a5 5 0 0 0 5-5c0-4-4-8-9-8z",
    "rail_style": "M12 3a9 9 0 1 0 0 18c1.5 0 2-1 1.5-2S12 17 13 16h3a5 5 0 0 0 5-5c0-4-4-8-9-8z",
    "scene": "m12 3 9 5-9 5-9-5zM3 13l9 5 9-5M3 17l9 5 9-5",
    "rail_scene": "m12 3 9 5-9 5-9-5zM3 13l9 5 9-5M3 17l9 5 9-5",
    "copilot": "m12 3 2.2 5.8L20 11l-5.8 2.2L12 19l-2.2-5.8L4 11l5.8-2.2z",
    "preferences": (
        "M4 7h10M18 7h2M4 17h4M12 17h8M16 5a2 2 0 1 0 0 4 2 2 0 0 0 0-4z"
        "M10 15a2 2 0 1 0 0 4 2 2 0 0 0 0-4z"
    ),
    "settings": (
        "M4 7h10M18 7h2M4 17h4M12 17h8M16 5a2 2 0 1 0 0 4 2 2 0 0 0 0-4z"
        "M10 15a2 2 0 1 0 0 4 2 2 0 0 0 0-4z"
    ),
    # --- Ribbon & Post-processing Actions ---
    "new": "M14 3H6a1 1 0 0 0-1 1v16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V8zM14 3v5h5M12 11v6M9 14h6",
    "node": "M12 4a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7zM12 11v9M5 12h4",
    "grid": "M4 4h16v16H4zM4 10h16M4 15h16M10 4v16M15 4v16",
    "section": "M6 4h12v16H6zM9 8h6M9 12h6M9 16h6",
    "material": "M12 3l8 4v10l-8 4-8-4V7zM4 7l8 4 8-4M12 11v10",
    "layout2d": "M4 4h16v16H4zM4 11h16M11 4v16",
    "load": "M12 3v13m0 0-5-5m5 5 5-5M4 20h16",
    "load_pattern": "M4 6h16M4 12h10M4 18h16M17 10l3 2-3 2",
    "load_apply": "M12 3v13m0 0-5-5m5 5 5-5M4 20h16",
    "load_clear": "M12 3v10M4 20h16M9 15l6 4M15 15l-6 4",
    "combo": "M4 6h16M4 12h10M4 18h16M17 10l3 2-3 2",
    "run_etabs": "M5 4l14 8-14 8z",
    "run_yjk": "M5 4l14 8-14 8z",
    "yjk_params": (
        "M4 7h10M18 7h2M4 17h4M12 17h8M16 5a2 2 0 1 0 0 4 2 2 0 0 0 0-4z"
        "M10 15a2 2 0 1 0 0 4 2 2 0 0 0 0-4z"
    ),
    "page": "M4 5h16M4 12h10M4 19h16",
    "model_mode": "m12 3 9 5-9 5-9-5zM3 13l9 5 9-5",
    "deformed": "M4 18c4 0 4-12 8-12s4 12 8 12M4 21h16",
    "force_diagram": "M5 4v16M5 8c6-6 8 14 14 8M12 4v16",
    "contour": "M4 18V6m0 12h16M7 14l4-5 3 3 5-7",
    "modal": "M3 12h3l3-8 4 16 3-8h5",
    "style_page": "M12 3a9 9 0 1 0 0 18c1.5 0 2-1 1.5-2S12 17 13 16h3a5 5 0 0 0 5-5c0-4-4-8-9-8z",
    "screenshot": (
        "M4 7h3l2-3h6l2 3h3a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V9a2 2 0 0 1 2-2z"
        "M12 10a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7z"
    ),
    "camera": (
        "M4 7h3l2-3h6l2 3h3a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V9a2 2 0 0 1 2-2z"
        "M12 10a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7z"
    ),
    "open_vtu": "M3 7a1 1 0 0 1 1-1h5l2 2h9a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1z",
    "handoff": "M12 3l8 5v8l-8 5-8-5V8zM4 8l8 5 8-5M12 13v8",
    "run_abaqus": "M5 4l14 8-14 8z",
    "run_check": "M12 3l8 3v6c0 5-8 9-8 9s-8-4-8-9V6zM8.5 12l2.5 2.5 4.5-5",
    "report": "M7 3h7l4 4v14H7zM14 3v4h4M10 12h5M10 16h5",
    "table": "M4 5h16v14H4zM4 10h16M4 15h16M10 5v14",
    "walkthrough": "M3 20h18M5 20V8l7-4 7 4v12M9 20v-6h6v6",
    "play": "M5 4l14 8-14 8z",
    "pause": "M6 4h4v16H6zM14 4h4v16h-4z",
    "eye": "M2 12s3.5-6 10-6 10 6 10 6-3.5 6-10 6-10-6-10-6zM12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z",
    "eye_off": "M2 12s3.5-6 10-6 10 6 10 6-3.5 6-10 6-10-6-10-6zM3 3l18 18",
    "split": "M16 3h5v5M4 20L20 4M21 16v5h-5M15 15l6 6M4 4l5 5",
    "messages": "M4 5h16v11H4zM8 20h8",
    "solver_log": "M4 6h16M4 11h12M4 16h8",
    "progress": "M4 12h16M4 12a8 8 0 0 1 16 0",
    # --- 2D CAD Structural Layout Tools (1.5px linear) ---
    "select": "M4 3l7 17 2.5-6.5L20 11 4 3z",
    "column": "M6 6h12v12H6zM6 6l12 12M18 6L6 18",
    "beam": "M4 8h16v8H4zM4 8l2-3h12l2 3",
    "sec_beam": "M4 5v14M20 5v14M7 12h10",
    "wall": "M4 9h16M4 15h16M7 9l-2 6M13 9l-2 6M19 9l-2 6",
    "slab": "M3 14l9-5 9 5-9 5zM3 18l9 5 9-5",
    "opening": "M3 4h18v16H3zM8 8h8v8H8zM8 8l8 8M16 8l-8 8",
    "brace": "M5 20V5M19 20V5M5 5h14M5 19L19 5",
    "support": "M12 4v6M6 17l6-7 6 7H6zM4 20h16",
    "grid_line": "M3 12h11M14 12a3.5 3.5 0 1 0 7 0 3.5 3.5 0 1 0-7 0",
    "grid_arc": "M4 18A12 12 0 0 1 16 6M16 6a2.5 2.5 0 1 0 5 0 2.5 2.5 0 1 0-5 0",
    "arc_beam": "M4 17A11 11 0 0 1 20 17M4 14v6M20 14v6",
    "arc_wall": "M4 18A11 11 0 0 1 20 18M7 18A8 8 0 0 1 17 18",
    "move": (
        "M12 2v20M2 12h20M12 2l-3 3M12 2l3 3M12 22l-3-3M12 22l3-3"
        "M2 12l3-3M2 12l3 3M22 12l-3-3M22 12l-3 3"
    ),
    "copy": "M9 9h11v11H9zM5 15H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v1",
    "mirror": "M12 3v18M4 17l5-5-5-5v10zM20 17l-5-5 5-5v10z",
    "offset": "M4 7h16M4 17h16M12 10v4M10 12l2 2 2-2",
    "extend": "M19 4v16M4 12h10M11 9l3 3-3 3",
    "trim": "M12 3v18M4 12h6M16 12h4M15 9l4 6M19 9l-4 6",
    "match": "M18 3l3 3-9 9-4 1 1-4 9-9zM4 20h7",
    "infill": "M3 5h18v14H3zM9 5v14M15 5v14",
    "align_top": "M3 6h18M6 6v10M12 6v6M18 6v12",
    "grid_gen": "M3 8h18M3 16h18M8 3v18M16 3v18",
    "slab_auto": "M4 4h16v16H4zM12 4v16M4 12h16",
    "fit": "M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5",
}

_ICON_CACHE: dict[tuple[str, str, int, int], QIcon] = {}
_PIXMAP_CACHE: dict[tuple[str, str, int, int], QPixmap] = {}


def _render_svg_pixmap(svg_markup: str, size: int) -> QPixmap:
    scale = 2
    px_size = max(8, int(size) * scale)
    renderer = QSvgRenderer(QByteArray(svg_markup.encode("utf-8")))
    pixmap = QPixmap(px_size, px_size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    renderer.render(painter)
    painter.end()
    pixmap.setDevicePixelRatio(float(scale))
    return pixmap


def svg_icon(
    name: str,
    color: str = "#4b5b6c",
    size: int = 18,
    stroke_width: float = 1.5,
) -> QIcon:
    """Generate a crisp 1.5px linear QIcon from SVG path data with caching."""
    sw_key = int(round(float(stroke_width) * 10))
    cache_key = (name, color, int(size), sw_key)
    cached = _ICON_CACHE.get(cache_key)
    if cached is not None:
        return cached

    path_data = ICON_PATHS.get(name)
    if not path_data:
        return QIcon()
    svg_content = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" '
        f'viewBox="0 0 24 24"><path d="{path_data}" stroke="{color}" '
        f'stroke-width="{stroke_width:.2f}" stroke-linecap="round" '
        f'stroke-linejoin="round" fill="none"/></svg>'
    )
    icon = QIcon(_render_svg_pixmap(svg_content, size))
    _ICON_CACHE[cache_key] = icon
    return icon


def stateful_svg_icon(
    name: str,
    *,
    light: bool,
    accent_override: str | None = None,
    size: int = 18,
    stroke_width: float = 1.5,
) -> QIcon:
    """Build a QIcon with theme-aware normal and checked/active brand states."""
    path_data = ICON_PATHS.get(name)
    if not path_data:
        return QIcon()
    off_color = accent_override or ("#4b5b6c" if light else "#a9b8c8")
    on_color = accent_override or ("#2463d4" if light else "#5b9dff")
    sw_key = int(round(float(stroke_width) * 10))

    def _pm(col: str) -> QPixmap:
        pk = (name, col, int(size), sw_key)
        cached_pm = _PIXMAP_CACHE.get(pk)
        if cached_pm is not None:
            return cached_pm
        svg_content = (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" '
            f'viewBox="0 0 24 24"><path d="{path_data}" stroke="{col}" '
            f'stroke-width="{stroke_width:.2f}" stroke-linecap="round" '
            f'stroke-linejoin="round" fill="none"/></svg>'
        )
        pm = _render_svg_pixmap(svg_content, size)
        _PIXMAP_CACHE[pk] = pm
        return pm

    icon = QIcon()
    pm_off = _pm(off_color)
    pm_on = _pm(on_color)
    icon.addPixmap(pm_off, QIcon.Mode.Normal, QIcon.State.Off)
    icon.addPixmap(pm_on, QIcon.Mode.Normal, QIcon.State.On)
    icon.addPixmap(pm_on, QIcon.Mode.Active, QIcon.State.On)
    icon.addPixmap(pm_on, QIcon.Mode.Active, QIcon.State.Off)
    return icon


def brand_logo_pixmap(size: int = 24) -> QPixmap:
    """Return the light-porcelain squircle brand logo with cobalt S-truss & AI joint spark."""
    pk = ("__brand_logo__", "brand_light_v3", int(size), 18)
    cached_pm = _PIXMAP_CACHE.get(pk)
    if cached_pm is not None:
        return cached_pm
    svg_content = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24">'
        '<defs>'
        '<linearGradient id="tileBg" x1="0%" y1="0%" x2="0%" y2="100%">'
        '<stop offset="0%" stop-color="#f8faff"/>'
        '<stop offset="100%" stop-color="#e3edfc"/>'
        '</linearGradient>'
        '<linearGradient id="trussBlue" x1="0%" y1="0%" x2="100%" y2="100%">'
        '<stop offset="0%" stop-color="#2563eb"/>'
        '<stop offset="100%" stop-color="#1d4ed8"/>'
        '</linearGradient>'
        '</defs>'
        '<rect x="1" y="1" width="22" height="22" rx="6" '
        'fill="url(#tileBg)" stroke="#c7d8f5" stroke-width="1"/>'
        '<path d="M18 8V6.2H6.5V11l11 3v4.2H6V16.2" '
        'stroke="url(#trussBlue)" stroke-width="1.75" '
        'stroke-linecap="round" stroke-linejoin="round" fill="none"/>'
        '<path d="M6.8 6.5L12 10l5.5-3.5M12 10v8M6.5 18L12 14.5 17.5 18" '
        'stroke="url(#trussBlue)" stroke-width="1.2" '
        'stroke-linecap="round" stroke-linejoin="round" fill="none"/>'
        '<circle cx="12" cy="9.6" r="2.2" fill="#06b6d4"/>'
        '<path d="M12 7.2l.65 1.75 1.75.65-1.75.65L12 12l-.65-1.75L9.6 9.6l1.75-.65z" '
        'fill="#fbbf24"/>'
        '</svg>'
    )
    pm = _render_svg_pixmap(svg_content, size)
    _PIXMAP_CACHE[pk] = pm
    return pm


def brand_logo_icon(size: int = 24) -> QIcon:
    """Return the finalized brand logo as a QIcon."""
    return QIcon(brand_logo_pixmap(size=size))


def get_icon(name: str, color: str = "#4b5b6c", size: int = 18) -> QIcon:
    """Alias for svg_icon."""
    return svg_icon(name, color=color, size=size)


__all__ = [
    "ICON_PATHS",
    "brand_logo_icon",
    "brand_logo_pixmap",
    "get_icon",
    "stateful_svg_icon",
    "svg_icon",
]
