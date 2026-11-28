"""Qt overlay that shows a draggable colour legend card on top of the VTK viewport.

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
    """Build a draggable legend card widget parented to ``parent``."""
    QtWidgets, QtGui, QtCore = _qt()

    class _LegendWidget(QtWidgets.QWidget):
        def __init__(self, host: Any) -> None:
            super().__init__(host)
            self._host = host
            self.setObjectName("legendOverlay")
            self.setAttribute(QtCore.Qt.WidgetAttribute.WA_NoSystemBackground, True)
            self.setAttribute(QtCore.Qt.WidgetAttribute.WA_TranslucentBackground, True)
            self.setStyleSheet("background: transparent;")
            self.setCursor(QtCore.Qt.CursorShape.OpenHandCursor)
            self.setToolTip("左键拖动移动图例位置，双击恢复右上角 / Drag to move, double-click to reset")
            self._spec: LegendSpec | None = None
            self._theme = "light"
            self._max_height: int | None = None
            self._pixmap: Any = None
            self._custom_pos: tuple[int, int] | None = None
            self._drag_offset: Any = None
            self._card_size: tuple[int, int] = (0, 0)
            self._top_offset: int = 12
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

        def set_top_offset(self, top_offset: int) -> None:
            self._top_offset = max(8, int(top_offset))
            if self._custom_pos is None:
                self.reposition_in_host()

        def reset_position(self) -> None:
            self._custom_pos = None
            self.reposition_in_host()

        def reposition_in_host(self) -> None:
            host = self.parentWidget() or self._host
            if host is None or self._card_size[0] <= 0:
                return
            hw, hh = max(1, int(host.width())), max(1, int(host.height()))
            w, h = self._card_size
            if self._custom_pos is None:
                x = max(8, hw - w - 12)
                y = max(8, min(int(self._top_offset), max(8, hh - h - 8)))
            else:
                x = max(4, min(int(self._custom_pos[0]), max(4, hw - w - 4)))
                y = max(4, min(int(self._custom_pos[1]), max(4, hh - h - 4)))
                self._custom_pos = (x, y)
            self.move(x, y)

        def refresh(self) -> None:
            if self._spec is None:
                return
            host = self.parentWidget() or self._host
            hw = max(200, int(host.width())) if host is not None else 1024
            hh = max(200, int(host.height())) if host is not None else 720
            rgba = render_legend_overlay(
                self._spec,
                (hw, hh),
                theme=self._theme,
                position="top-right",
                top_inset=12,
                bottom_inset=12,
                max_height=self._max_height,
            )
            alpha = rgba[:, :, 3]
            ys, xs = np.where(alpha > 0)
            if len(xs) == 0 or len(ys) == 0:
                card_w, card_h = legend_extent(self._spec, image_height=hh, theme=self._theme)
                cropped = np.zeros((max(2, card_h), max(2, card_w), 4), dtype=np.uint8)
            else:
                pad = 4
                y0 = max(0, int(ys.min()) - pad)
                y1 = min(hh, int(ys.max()) + pad + 1)
                x0 = max(0, int(xs.min()) - pad)
                x1 = min(hw, int(xs.max()) + pad + 1)
                cropped = np.ascontiguousarray(rgba[y0:y1, x0:x1, :])

            ch, cw = int(cropped.shape[0]), int(cropped.shape[1])
            self._card_size = (cw, ch)
            image = QtGui.QImage(
                cropped.data,
                cw,
                ch,
                cw * 4,
                QtGui.QImage.Format.Format_RGBA8888,
            ).copy()
            self._pixmap = QtGui.QPixmap.fromImage(image)
            self.resize(cw, ch)
            self.reposition_in_host()
            self.update()

        def legend_geometry(self) -> tuple[int, int, int, int] | None:
            """Return ``(x, y, w, h)`` of the card inside its host widget."""
            if self._spec is None or self._card_size[0] < 2:
                return None
            return (int(self.x()), int(self.y()), int(self.width()), int(self.height()))

        # -- Qt drag & paint hooks -------------------------------------------
        def mousePressEvent(self, event: Any) -> None:  # noqa: N802 - Qt naming
            if event.button() == QtCore.Qt.MouseButton.LeftButton:
                self._drag_offset = event.position().toPoint()
                self.setCursor(QtCore.Qt.CursorShape.ClosedHandCursor)
                event.accept()
                return
            super().mousePressEvent(event)

        def mouseMoveEvent(self, event: Any) -> None:  # noqa: N802 - Qt naming
            if self._drag_offset is not None and (event.buttons() & QtCore.Qt.MouseButton.LeftButton):
                delta = event.position().toPoint() - self._drag_offset
                new_x = self.x() + delta.x()
                new_y = self.y() + delta.y()
                self._custom_pos = (new_x, new_y)
                self.reposition_in_host()
                event.accept()
                return
            super().mouseMoveEvent(event)

        def mouseReleaseEvent(self, event: Any) -> None:  # noqa: N802 - Qt naming
            if event.button() == QtCore.Qt.MouseButton.LeftButton and self._drag_offset is not None:
                self._drag_offset = None
                self.setCursor(QtCore.Qt.CursorShape.OpenHandCursor)
                event.accept()
                return
            super().mouseReleaseEvent(event)

        def mouseDoubleClickEvent(self, event: Any) -> None:  # noqa: N802 - Qt naming
            if event.button() == QtCore.Qt.MouseButton.LeftButton:
                self.reset_position()
                event.accept()
                return
            super().mouseDoubleClickEvent(event)

        def paintEvent(self, event: Any) -> None:  # noqa: N802 - Qt naming
            if self._pixmap is None:
                return
            painter = QtGui.QPainter(self)
            painter.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform, True)
            painter.drawPixmap(0, 0, self._pixmap)
            painter.end()

    return _LegendWidget(parent)


def create_modal_info_overlay(parent: Any) -> Any:
    """Build a draggable floating card displaying modal period & translation/torsion factors."""
    QtWidgets, _QtGui, QtCore = _qt()

    class _ModalInfoWidget(QtWidgets.QFrame):
        def __init__(self, host: Any) -> None:
            super().__init__(host)
            self._host = host
            self.setObjectName("modalInfoOverlay")
            self.setCursor(QtCore.Qt.CursorShape.OpenHandCursor)
            self.setToolTip("左键拖动移动周期卡片，双击恢复默认位置 / Drag to move, double-click to reset")
            self._theme = "light"
            self._text = ""
            self._custom_pos: tuple[int, int] | None = None
            self._drag_offset: Any = None
            self._top_offset: int = 14

            layout = QtWidgets.QVBoxLayout(self)
            layout.setContentsMargins(12, 8, 12, 8)
            layout.setSpacing(2)
            self._title_lbl = QtWidgets.QLabel("", self)
            self._detail_lbl = QtWidgets.QLabel("", self)
            layout.addWidget(self._title_lbl)
            layout.addWidget(self._detail_lbl)
            self._apply_theme("light")
            self.hide()

        def _apply_theme(self, theme: str) -> None:
            self._theme = theme
            if theme == "light":
                self.setStyleSheet(
                    "QFrame#modalInfoOverlay {"
                    "  background-color: rgba(252, 253, 255, 240);"
                    "  border: 1px solid #cbd5e1;"
                    "  border-radius: 8px;"
                    "}"
                )
                self._title_lbl.setStyleSheet(
                    "background: transparent; color: #0f172a; font-weight: 700; font-size: 13px;"
                )
                self._detail_lbl.setStyleSheet(
                    "background: transparent; color: #334155; font-size: 12px;"
                )
            else:
                self.setStyleSheet(
                    "QFrame#modalInfoOverlay {"
                    "  background-color: rgba(17, 24, 39, 232);"
                    "  border: 1px solid #334155;"
                    "  border-radius: 8px;"
                    "}"
                )
                self._title_lbl.setStyleSheet(
                    "background: transparent; color: #f8fafc; font-weight: 700; font-size: 13px;"
                )
                self._detail_lbl.setStyleSheet(
                    "background: transparent; color: #93c5fd; font-size: 12px;"
                )

        def set_modal_text(self, text: str, theme: str = "light") -> None:
            self._text = (text or "").strip()
            if not self._text:
                self.hide()
                return
            self._apply_theme(theme)
            if "|" in self._text:
                head, tail = self._text.split("|", 1)
                self._title_lbl.setText(head.strip())
                self._detail_lbl.setText(tail.strip())
                self._detail_lbl.setVisible(True)
            else:
                self._title_lbl.setText(self._text)
                self._detail_lbl.setText("")
                self._detail_lbl.setVisible(False)
            self.adjustSize()
            self.reposition_in_host()
            self.show()
            self.raise_()

        def text(self) -> str:
            return self._text

        def set_top_offset(self, top_offset: int) -> None:
            self._top_offset = max(8, int(top_offset))
            if self._custom_pos is None:
                self.reposition_in_host()

        def reset_position(self) -> None:
            self._custom_pos = None
            self.reposition_in_host()

        def reposition_in_host(self) -> None:
            host = self.parentWidget() or self._host
            if host is None:
                return
            hw, hh = max(1, int(host.width())), max(1, int(host.height()))
            w, h = max(1, int(self.width())), max(1, int(self.height()))
            if self._custom_pos is None:
                # Top-left beside the orientation cube, clear of top HUD pill
                x = min(max(12, 118), max(12, hw - w - 12))
                y = max(8, min(int(self._top_offset), max(8, hh - h - 8)))
            else:
                x = max(4, min(int(self._custom_pos[0]), max(4, hw - w - 4)))
                y = max(4, min(int(self._custom_pos[1]), max(4, hh - h - 4)))
                self._custom_pos = (x, y)
            self.move(x, y)

        def mousePressEvent(self, event: Any) -> None:  # noqa: N802
            if event.button() == QtCore.Qt.MouseButton.LeftButton:
                self._drag_offset = event.position().toPoint()
                self.setCursor(QtCore.Qt.CursorShape.ClosedHandCursor)
                event.accept()
                return
            super().mousePressEvent(event)

        def mouseMoveEvent(self, event: Any) -> None:  # noqa: N802
            if self._drag_offset is not None and (event.buttons() & QtCore.Qt.MouseButton.LeftButton):
                delta = event.position().toPoint() - self._drag_offset
                self._custom_pos = (self.x() + delta.x(), self.y() + delta.y())
                self.reposition_in_host()
                event.accept()
                return
            super().mouseMoveEvent(event)

        def mouseReleaseEvent(self, event: Any) -> None:  # noqa: N802
            if event.button() == QtCore.Qt.MouseButton.LeftButton and self._drag_offset is not None:
                self._drag_offset = None
                self.setCursor(QtCore.Qt.CursorShape.OpenHandCursor)
                event.accept()
                return
            super().mouseReleaseEvent(event)

        def mouseDoubleClickEvent(self, event: Any) -> None:  # noqa: N802
            if event.button() == QtCore.Qt.MouseButton.LeftButton:
                self.reset_position()
                event.accept()
                return
            super().mouseDoubleClickEvent(event)

    return _ModalInfoWidget(parent)


__all__ = ["create_legend_overlay", "create_modal_info_overlay", "overlay_available"]
