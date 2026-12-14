"""SVG Icon provider and cache for StructAI Workbench using PySide6 QtSvg."""

from __future__ import annotations

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

ICON_PATHS: dict[str, str] = {
    "menu": "M3 12h18M3 6h18M3 18h18",
    "logo": "M12 2L2 7l10 5 10-5-10-5zM2 17l10 5 10-5M2 12l10 5 10-5",
    "new_file": "M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8zM14 2v6h6M12 18v-6M9 15h6",
    "open": "M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z",
    "save": (
        "M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2z"
        "M17 21v-8H7v8M7 3v5h8"
    ),
    "undo": "M3 7v6h6M21 17a9 9 0 0 0-9-9 9 9 0 0 0-6.36 2.64L3 13",
    "redo": "M21 7v6h-6M3 17a9 9 0 0 1 9-9 9 9 0 0 1 6.36 2.64L21 13",
    "pipeline": "M22 12h-4l-3 9L9 3l-3 9H2",
    "filter": "M22 3H2l8 9.46V19l4 2v-8.54L22 3z",
    "edit": (
        "M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"
        "M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z"
    ),
    "vtu": (
        "M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8"
        "a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z"
    ),
    "solve": "M5 3l14 9-14 9V3z",
    "style": "M12 2.69l5.66 5.66a8 8 0 1 1-11.31 0z",
    "scene": "M3 20h18M5 20V8l7-4 7 4v12M9 20v-6h6v6M9 10h.01M15 10h.01",
    "settings": (
        "M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z"
        "M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1 0 2.83"
        " 2 2 0 0 1-2.83 0l-.06-.06a1.65 1.65 0 0 0-1.82-.33"
        " 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-2 2 2 2 0 0 1-2-2v-.09"
        "A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06"
        "a2 2 0 0 1-2.83 0 2 2 0 0 1 0-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82"
        " 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1-2-2 2 2 0 0 1 2-2h.09"
        "A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06"
        "a2 2 0 0 1 0-2.83 2 2 0 0 1 2.83 0l.06.06a1.65 1.65 0 0 0 1.82.33H9"
        "a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 2-2 2 2 0 0 1 2 2v.09"
        "a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06"
        "a2 2 0 0 1 2.83 0 2 2 0 0 1 0 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9"
        "a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 2 2 2 2 0 0 1-2 2h-.09"
        "a1.65 1.65 0 0 0-1.51 1z"
    ),
    "camera": (
        "M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4"
        "a2 2 0 0 1 2 2zM12 13a4 4 0 1 0 0-8 4 4 0 0 0 0 8z"
    ),
    "split": "M16 3h5v5M4 20L20 4M21 16v5h-5M15 15l6 6M4 4l5 5",
    "export": "M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M7 10l5 5 5-5M12 15V3",
    "theme_dark": "M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z",
    "theme_light": (
        "M12 1v2M12 21v2M4.22 4.22l1.42 1.42M18.36 18.36l1.42 1.42"
        "M1 12h2M21 12h2M4.22 19.78l1.42-1.42M18.36 5.64l1.42-1.42"
        "M12 6a6 6 0 1 0 0 12 6 6 0 0 0 0-12z"
    ),
    "theme": (
        "M12 1v2M12 21v2M4.22 4.22l1.42 1.42M18.36 18.36l1.42 1.42"
        "M1 12h2M21 12h2M4.22 19.78l1.42-1.42M18.36 5.64l1.42-1.42"
        "M12 6a6 6 0 1 0 0 12 6 6 0 0 0 0-12z"
    ),
    "close": "M18 6L6 18M6 6l12 12",
    "chevron_down": "M6 9l6 6 6-6",
    "chevron_right": "M9 18l6-6-6-6",
    "play": "M5 3l14 9-14 9V3z",
    "pause": "M6 4h4v16H6zM14 4h4v16h-4z",
    "eye": "M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8zM12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z",
    "copilot": "M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2zM12 7v4M10 9h4",
    # 2D CAD structural layout tools (24x24 stroke-only)
    "select": "M4 3l7 17 2.5-6.5L20 11 4 3z",
    "column": "M6 6h12v12H6zM6 6l12 12M18 6L6 18",
    "beam": "M3 12h18M3 8v8M21 8v8",
    "sec_beam": "M4 5v14M20 5v14M7 12h10",
    "wall": "M4 9h16M4 15h16M7 9l-2 6M13 9l-2 6M19 9l-2 6",
    "slab": "M4 5h16v14H4zM4 19L19 5M11 19l9-8",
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
    "copy": (
        "M9 9h11v11H9zM5 15H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v1"
    ),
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

_ICON_CACHE: dict[tuple[str, str, int], QIcon] = {}


def svg_icon(name: str, color: str = "#cbd5e1", size: int = 18) -> QIcon:
    """Generate a QIcon from SVG path data with caching."""
    cache_key = (name, color, size)
    if cache_key in _ICON_CACHE:
        return _ICON_CACHE[cache_key]

    path_data = ICON_PATHS.get(name)
    if not path_data:
        return QIcon()
    svg_content = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" '
        f'viewBox="0 0 24 24"><path d="{path_data}" stroke="{color}" '
        f'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" fill="none"/></svg>'
    )

    renderer = QSvgRenderer(QByteArray(svg_content.encode("utf-8")))
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    renderer.render(painter)
    painter.end()

    icon = QIcon(pixmap)
    _ICON_CACHE[cache_key] = icon
    return icon

def get_icon(name: str, color: str = "#cbd5e1", size: int = 18) -> QIcon:
    """Alias for svg_icon."""
    return svg_icon(name, color=color, size=size)

__all__ = ["ICON_PATHS", "svg_icon", "get_icon"]
