"""Interactive 3D Chinese ViewCube overlay matching the Light Modern Engineering UI."""

from __future__ import annotations

import math
from typing import Sequence

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QMouseEvent, QPainter, QPaintEvent, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

from structai.viewer.svg_icons import svg_icon

_FACE_SPECS: tuple[
    tuple[str, str, tuple[float, float, float], tuple[tuple[float, float, float], ...]], ...
] = (
    (
        "top",
        "上",
        (0.0, 0.0, 1.0),
        ((-1.0, 1.0, 1.0), (1.0, 1.0, 1.0), (1.0, -1.0, 1.0), (-1.0, -1.0, 1.0)),
    ),
    (
        "bottom",
        "下",
        (0.0, 0.0, -1.0),
        ((-1.0, -1.0, -1.0), (1.0, -1.0, -1.0), (1.0, 1.0, -1.0), (-1.0, 1.0, -1.0)),
    ),
    (
        "front",
        "前",
        (0.0, -1.0, 0.0),
        ((-1.0, -1.0, 1.0), (1.0, -1.0, 1.0), (1.0, -1.0, -1.0), (-1.0, -1.0, -1.0)),
    ),
    (
        "back",
        "后",
        (0.0, 1.0, 0.0),
        ((1.0, 1.0, 1.0), (-1.0, 1.0, 1.0), (-1.0, 1.0, -1.0), (1.0, 1.0, -1.0)),
    ),
    (
        "right",
        "右",
        (1.0, 0.0, 0.0),
        ((1.0, -1.0, 1.0), (1.0, 1.0, 1.0), (1.0, 1.0, -1.0), (1.0, -1.0, -1.0)),
    ),
    (
        "left",
        "左",
        (-1.0, 0.0, 0.0),
        ((-1.0, 1.0, 1.0), (-1.0, -1.0, 1.0), (-1.0, -1.0, -1.0), (-1.0, 1.0, -1.0)),
    ),
)

_Vec3 = tuple[float, float, float]


def _normalize(v: _Vec3) -> _Vec3:
    length = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    if length < 1e-12:
        return (0.0, 0.0, 1.0)
    return (v[0] / length, v[1] / length, v[2] / length)


def _cross(a: _Vec3, b: _Vec3) -> _Vec3:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _dot(a: _Vec3, b: _Vec3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


class ViewCubeWidget(QWidget):
    """Interactive 3D Chinese ViewCube anchored in the bottom-right corner of the 3D viewport."""

    faceClicked = Signal(str)
    isoRequested = Signal()
    orbitDragged = Signal(float, float)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("viewportViewCube")
        self.setFixedSize(92, 92)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMouseTracking(True)
        self.setToolTip("点击视角面切换标准视角 · 双击恢复等轴测 · 拖拽旋转视图")

        self._light_theme: bool = True
        self._x_cam: _Vec3 = (1.0, 0.0, 0.0)
        self._y_cam: _Vec3 = (0.0, 1.0, 0.0)
        self._z_cam: _Vec3 = (0.0, 0.0, 1.0)

        self._visible_faces: list[tuple[str, QPolygonF, _Vec3, float]] = []
        self._hovered_face: str | None = None
        self._hovered_home: bool = False
        self._pointer_inside: bool = False
        self._pressed: bool = False
        self._dragging: bool = False
        self._press_pos: QPointF | None = None
        self._last_drag_pos: QPointF | None = None

        self._home_rect = QRectF(70.0, 4.0, 18.0, 18.0)

        # Initialize to CameraPreset.ISO (shows 上 / 前 / 右).
        self.sync_from_camera((1.0, -1.0, 0.75), (0.0, 0.0, 0.0), (0.0, 0.0, 1.0))

    # ------------------------------------------------------------------
    # Camera & Theme State
    # ------------------------------------------------------------------
    def apply_theme(self, light: bool) -> None:
        target = bool(light)
        if target != self._light_theme:
            self._light_theme = target
            self.update()

    def sync_from_camera(
        self,
        pos: Sequence[float],
        focal: Sequence[float],
        view_up: Sequence[float],
    ) -> None:
        """Align the 3D cube basis with the active VTK camera."""
        z_cam = _normalize(
            (
                float(pos[0]) - float(focal[0]),
                float(pos[1]) - float(focal[1]),
                float(pos[2]) - float(focal[2]),
            )
        )
        up = _normalize((float(view_up[0]), float(view_up[1]), float(view_up[2])))
        x_raw = _cross(up, z_cam)
        if _dot(x_raw, x_raw) < 1e-10:
            fallback: _Vec3 = (0.0, 1.0, 0.0) if abs(z_cam[1]) < 0.9 else (1.0, 0.0, 0.0)
            x_raw = _cross(fallback, z_cam)
        x_cam = _normalize(x_raw)
        y_cam = _normalize(_cross(z_cam, x_cam))

        diff = (
            abs(x_cam[0] - self._x_cam[0])
            + abs(x_cam[1] - self._x_cam[1])
            + abs(x_cam[2] - self._x_cam[2])
            + abs(y_cam[0] - self._y_cam[0])
            + abs(y_cam[1] - self._y_cam[1])
            + abs(y_cam[2] - self._y_cam[2])
            + abs(z_cam[0] - self._z_cam[0])
            + abs(z_cam[1] - self._z_cam[1])
            + abs(z_cam[2] - self._z_cam[2])
        )
        if diff < 1e-4 and self._visible_faces:
            return

        self._x_cam = x_cam
        self._y_cam = y_cam
        self._z_cam = z_cam
        self._rebuild_visible_faces()
        self.update()

    def visible_face_names(self) -> list[str]:
        """Return currently front-facing face names sorted back-to-front."""
        return [name for name, _poly, _center, _depth in self._visible_faces]

    def face_polygon(self, face_name: str) -> QPolygonF | None:
        """Return the projected polygon for ``face_name`` when visible."""
        for name, poly, _center, _depth in self._visible_faces:
            if name == face_name:
                return poly
        return None

    def _project(self, pt: _Vec3) -> tuple[float, float, float]:
        cx = self.width() * 0.5
        cy = self.height() * 0.52
        scale = 23.0
        px = _dot(pt, self._x_cam)
        py = _dot(pt, self._y_cam)
        pz = _dot(pt, self._z_cam)
        return (cx + px * scale, cy - py * scale, pz)

    def _rebuild_visible_faces(self) -> None:
        faces: list[tuple[str, QPolygonF, _Vec3, float]] = []
        for name, _label, normal, corners in _FACE_SPECS:
            nz = _dot(normal, self._z_cam)
            if nz <= 0.01:
                continue
            pts = [self._project(c) for c in corners]
            poly = QPolygonF([QPointF(p[0], p[1]) for p in pts])
            avg_depth = sum(p[2] for p in pts) * 0.25
            faces.append((name, poly, normal, avg_depth))
        faces.sort(key=lambda item: item[3])
        self._visible_faces = faces

    # ------------------------------------------------------------------
    # Painting
    # ------------------------------------------------------------------
    def _face_colors(self, name: str, normal: _Vec3) -> tuple[QColor, QColor, QColor]:
        hovered = name == self._hovered_face
        if self._light_theme:
            if hovered:
                return (QColor("#dbeafe"), QColor("#2463d4"), QColor("#1d4ed8"))
            # Directional soft ceramic shading matching #view-final SVG ViewCube:
            # top (#f1f5f9), mid/left (#e2e8f0), shaded/right (#cbd5e1).
            light_score = normal[2] * 0.70 - normal[1] * 0.15 - normal[0] * 0.40
            if light_score >= 0.35:
                fill = QColor("#f1f5f9")
            elif light_score >= -0.05:
                fill = QColor("#e2e8f0")
            else:
                fill = QColor("#cbd5e1")
            return (fill, QColor("#8c9db5"), QColor("#475569"))

        if hovered:
            return (QColor("#1d3a66"), QColor("#5b9dff"), QColor("#e6edf5"))
        light_score = normal[2] * 0.70 - normal[1] * 0.15 - normal[0] * 0.40
        if light_score >= 0.35:
            fill = QColor("#31405a")
        elif light_score >= -0.05:
            fill = QColor("#243146")
        else:
            fill = QColor("#1a2435")
        return (fill, QColor("#52647c"), QColor("#cbd5e1"))

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 - Qt naming
        if not self._visible_faces:
            self._rebuild_visible_faces()

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        label_map = {name: label for name, label, _n, _c in _FACE_SPECS}
        font = QFont("Microsoft YaHei UI", 9)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)

        # Draw faces back-to-front; hovered border drawn last for crisp outline.
        deferred_hover: tuple[str, QPolygonF, QColor, QColor, QColor] | None = None
        for name, poly, normal, _depth in self._visible_faces:
            fill, edge, text_col = self._face_colors(name, normal)
            if name == self._hovered_face:
                deferred_hover = (name, poly, fill, edge, text_col)
                continue
            painter.setBrush(fill)
            pen = QPen(edge, 1.2)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.drawPolygon(poly)
            self._draw_face_label(painter, poly, label_map.get(name, ""), text_col)

        if deferred_hover is not None:
            name, poly, fill, edge, text_col = deferred_hover
            painter.setBrush(fill)
            pen = QPen(edge, 1.5)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.drawPolygon(poly)
            self._draw_face_label(painter, poly, label_map.get(name, ""), text_col)

        if self._pointer_inside or self._hovered_home:
            bg = QColor("#e8f0fe" if self._light_theme else "#1d3050")
            if self._hovered_home:
                bg = QColor("#dbeafe" if self._light_theme else "#26426e")
            border = QColor("#2463d4" if self._light_theme else "#5b9dff")
            painter.setBrush(bg)
            painter.setPen(QPen(border, 1.0))
            painter.drawRoundedRect(self._home_rect, 5.0, 5.0)
            pm = svg_icon("walkthrough", color=border.name(), size=12).pixmap(12, 12)
            painter.drawPixmap(int(self._home_rect.x() + 3), int(self._home_rect.y() + 3), pm)

        painter.end()

    @staticmethod
    def _draw_face_label(painter: QPainter, poly: QPolygonF, label: str, color: QColor) -> None:
        if not label or poly.isEmpty():
            return
        cx = sum(pt.x() for pt in poly) / len(poly)
        cy = sum(pt.y() for pt in poly) / len(poly)
        rect = QRectF(cx - 14.0, cy - 10.0, 28.0, 20.0)
        painter.setPen(color)
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, label)

    # ------------------------------------------------------------------
    # Mouse & Layout Interaction
    # ------------------------------------------------------------------
    def _hit_test(self, pos: QPointF) -> tuple[bool, str | None]:
        if (self._pointer_inside or self._hovered_home) and self._home_rect.contains(pos):
            return (True, None)
        for name, poly, _normal, _depth in reversed(self._visible_faces):
            if poly.containsPoint(pos, Qt.FillRule.OddEvenFill):
                return (False, name)
        return (False, None)

    def enterEvent(self, event: object) -> None:  # noqa: N802 - Qt naming
        self._pointer_inside = True
        self.update()

    def leaveEvent(self, event: object) -> None:  # noqa: N802 - Qt naming
        self._pointer_inside = False
        self._hovered_face = None
        self._hovered_home = False
        self.unsetCursor()
        self.update()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt naming
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self._pressed = True
        self._dragging = False
        self._press_pos = event.position()
        self._last_drag_pos = event.position()
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt naming
        pos = event.position()
        if self._pressed and self._press_pos is not None:
            dx_total = pos.x() - self._press_pos.x()
            dy_total = pos.y() - self._press_pos.y()
            if not self._dragging and (dx_total * dx_total + dy_total * dy_total) > 16.0:
                self._dragging = True
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
            if self._dragging and self._last_drag_pos is not None:
                dx = pos.x() - self._last_drag_pos.x()
                dy = pos.y() - self._last_drag_pos.y()
                self._last_drag_pos = pos
                if abs(dx) > 0.0 or abs(dy) > 0.0:
                    self.orbitDragged.emit(dx * 0.55, dy * 0.55)
                event.accept()
                return

        home_hit, face_hit = self._hit_test(pos)
        changed = (home_hit != self._hovered_home) or (face_hit != self._hovered_face)
        self._hovered_home = home_hit
        self._hovered_face = face_hit
        if home_hit or face_hit is not None:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            self.unsetCursor()
        if changed:
            self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt naming
        if event.button() != Qt.MouseButton.LeftButton or not self._pressed:
            return
        was_dragging = self._dragging
        self._pressed = False
        self._dragging = False
        self._press_pos = None
        self._last_drag_pos = None
        self.unsetCursor()

        if not was_dragging:
            home_hit, face_hit = self._hit_test(event.position())
            if home_hit:
                self.isoRequested.emit()
            elif face_hit is not None:
                self.faceClicked.emit(face_hit)
        event.accept()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt naming
        if event.button() == Qt.MouseButton.LeftButton:
            self.isoRequested.emit()
            event.accept()

    def reposition_in_host(self) -> None:
        """Anchor inside the bottom-right corner of the 3D viewport container."""
        host = self.parentWidget()
        if host is None:
            return
        x = max(8, host.width() - self.width() - 14)
        y = max(8, host.height() - self.height() - 14)
        self.move(x, y)
        self.raise_()


__all__ = ["ViewCubeWidget"]
