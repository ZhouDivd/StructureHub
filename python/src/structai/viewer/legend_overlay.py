"""Qt overlay that shows the colour legend on top of the VTK viewport.

The card itself is drawn with the same Pillow renderer used by the exported
images (``structai.viewer.legend``), so the desktop workbench and the report
figures can never drift apart.  PySide6 is imported lazily so the module stays
importable on headless machines.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from structai.viewer.legend import LegendSpec, legend_extent, render_legend_overlay


def _qt() -> tuple[Any, Any, Any]:
    from PySide6 import QtCore, QtGui, QtWidgets

    return QtWidgets, QtGui, QtCore


def overlay_available() -> bool:
    """True when PySide6 is importable (i.e. a GUI overlay can be built)."""
    try:
        from PySide6 import QtWidgets  # noqa: F401
    except Exception:  # pragma: no cover - PySide6 missing on headless hosts
        return False
    return True


def create_legend_overlay(parent: Any) -> Any:
    """Build a transparent, click-through legend widget parented to ``parent``."""
    QtWidgets, QtGui, QtCore = _qt()

    class _LegendWidget(QtWidgets.QWidget):
        def __init__(self, host: Any) -> None:
            super().__init__(host)
            self.setObjectName("legendOverlay")
            self.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            self.setAttribute(QtCore.Qt.WidgetAttribute.WA_NoSystemBackground, True)
            self.setStyleSheet("background: transparent;")
            self._spec: LegendSpec | None = None
            self._theme = "light"
            self._max_height: int | None = None
            self._pixmap: Any = None
            self.hide()

        # -- public API ------------------------------------------------------
        def set_legend(
            self,
            spec: LegendSpec | None,
            theme: str = "light",
            max_height: int | None = None,
        ) -> None:
            self._spec = spec
            self._theme = theme
            self._max_height = max_height
            if spec is None or not (spec.entries or spec.ticks):
                self._pixmap = None
                self.hide()
                return
            self.refresh()
            self.show()
            self.raise_()

        def spec(self) -> LegendSpec | None:
            return self._spec

        def refresh(self) -> None:
            if self._spec is None:
                return
            width, height = int(self.width()), int(self.height())
            if width < 2 or height < 2:
                return
            rgba = render_legend_overlay(
                self._spec,
                (width, height),
                theme=self._theme,
                position="top-right",
                top_inset=12,
                bottom_inset=12,
                max_height=self._max_height,
            )
            image = QtGui.QImage(
                np.ascontiguousarray(rgba).data,
                width,
                height,
                width * 4,
                QtGui.QImage.Format.Format_RGBA8888,
            ).copy()
            self._pixmap = QtGui.QPixmap.fromImage(image)
            self.update()

        def legend_geometry(self) -> tuple[int, int, int, int] | None:
            """Return ``(x, y, w, h)`` of the card inside this widget."""
            if self._spec is None or self.width() < 2:
                return None
            card_w, card_h = legend_extent(
                self._spec,
                image_height=int(self.height()),
                theme=self._theme,
            )
            scale = max(0.8, min(1.5, self.height() / 900.0))
            margin = int(round(30 * scale))
            return (int(self.width()) - margin - card_w, 12, card_w, card_h)

        # -- Qt hooks --------------------------------------------------------
        def paintEvent(self, event: Any) -> None:  # noqa: N802 - Qt naming
            if self._pixmap is None:
                return
            painter = QtGui.QPainter(self)
            painter.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform, True)
            painter.drawPixmap(0, 0, self._pixmap)
            painter.end()

        def resizeEvent(self, event: Any) -> None:  # noqa: N802 - Qt naming
            super().resizeEvent(event)
            self.refresh()

    return _LegendWidget(parent)
