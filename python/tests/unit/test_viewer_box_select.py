"""Regression tests for 3D viewport Window/Crossing box selection in SceneDragMixin."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from typing import Any

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication, QFrame, QWidget

from structai.viewer.interaction.scene_drag import SceneDragMixin


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


class _DummyViewportHost(SceneDragMixin):
    def __init__(self, widget: QWidget) -> None:
        self._model = None
        self._box_start_qt: tuple[float, float] | None = None
        self._box_dragging = False
        self.plotter = type("_Plotter", (), {"interactor": widget})()
        overlay = QFrame(widget)
        overlay.hide()
        self._box_overlay = overlay
        self.box_calls: list[tuple[float, float, float, float, bool, bool]] = []
        self.pick_calls: list[tuple[float, float, bool]] = []

    def _box_select_display_rect(
        self,
        x0: float,
        y0: float,
        x1: float,
        y1: float,
        *,
        crossing: bool = False,
        multi: bool = False,
    ) -> list[tuple[str, str]]:
        self.box_calls.append((x0, y0, x1, y1, crossing, multi))
        return []

    def _pick_at_display_pos(self, x: float, y: float, *, multi: bool = False) -> Any:
        self.pick_calls.append((x, y, multi))
        return None


def _mouse_event(
    etype: QEvent.Type,
    x: float,
    y: float,
    *,
    button: Qt.MouseButton = Qt.MouseButton.LeftButton,
    buttons: Qt.MouseButton = Qt.MouseButton.LeftButton,
) -> QMouseEvent:
    pt = QPointF(x, y)
    return QMouseEvent(etype, pt, pt, button, buttons, Qt.KeyboardModifier.NoModifier)


def test_box_select_window_and_crossing_and_click_fallback() -> None:
    _ensure_qapp()
    widget = QWidget()
    widget.resize(400, 300)
    widget.show()
    host = _DummyViewportHost(widget)

    # 1. Left-to-right drag -> Window select (blue solid)
    assert host._handle_viewport_mouse_event(
        widget, _mouse_event(QEvent.Type.MouseButtonPress, 20.0, 30.0)
    )
    assert host._handle_viewport_mouse_event(
        widget, _mouse_event(QEvent.Type.MouseMove, 120.0, 130.0)
    )
    assert host._box_dragging is True
    assert host._box_overlay.isVisible() is True
    assert "#38bdf8" in host._box_overlay.styleSheet()

    assert host._handle_viewport_mouse_event(
        widget,
        _mouse_event(
            QEvent.Type.MouseButtonRelease, 120.0, 130.0, buttons=Qt.MouseButton.NoButton
        ),
    )
    assert host._box_overlay.isVisible() is False
    assert host._box_dragging is False
    assert len(host.box_calls) == 1
    assert host.box_calls[0][4] is False  # crossing=False
    assert host.box_calls[0][5] is False  # multi=False
    assert host.pick_calls == []

    # 2. Right-to-left drag -> Crossing select (green dashed)
    assert host._handle_viewport_mouse_event(
        widget, _mouse_event(QEvent.Type.MouseButtonPress, 150.0, 150.0)
    )
    assert host._handle_viewport_mouse_event(
        widget, _mouse_event(QEvent.Type.MouseMove, 60.0, 80.0)
    )
    assert host._box_dragging is True
    assert host._box_overlay.isVisible() is True
    assert "#22c55e" in host._box_overlay.styleSheet()

    assert host._handle_viewport_mouse_event(
        widget,
        _mouse_event(
            QEvent.Type.MouseButtonRelease, 60.0, 80.0, buttons=Qt.MouseButton.NoButton
        ),
    )
    assert host._box_overlay.isVisible() is False
    assert len(host.box_calls) == 2
    assert host.box_calls[1][4] is True  # crossing=True
    assert host.pick_calls == []

    # 3. Tiny movement (<= 5 px) -> single-click pick instead of box select
    assert host._handle_viewport_mouse_event(
        widget, _mouse_event(QEvent.Type.MouseButtonPress, 90.0, 90.0)
    )
    assert host._handle_viewport_mouse_event(
        widget, _mouse_event(QEvent.Type.MouseMove, 92.0, 93.0)
    )
    assert host._box_dragging is False
    assert host._box_overlay.isVisible() is False

    assert host._handle_viewport_mouse_event(
        widget,
        _mouse_event(
            QEvent.Type.MouseButtonRelease, 92.0, 93.0, buttons=Qt.MouseButton.NoButton
        ),
    )
    assert len(host.box_calls) == 2
    assert len(host.pick_calls) == 1
