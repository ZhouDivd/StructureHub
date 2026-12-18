"""Unit & integration tests for the interactive 3D Chinese ViewCube overlay."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from structai.usm import Material, Member, Meta, Node, Section, UsmModel, compute_csi_axes
from structai.viewer.app import StructAIViewerWindow
from structai.viewer.state import CameraPreset
from structai.viewer.viewport_viewcube import ViewCubeWidget


def _qapp() -> QApplication:
    return QApplication.instance() or QApplication([])


def _sample_model() -> UsmModel:
    p1 = (0.0, 0.0, 0.0)
    p2 = (6.0, 0.0, 0.0)
    p3 = (6.0, 4.0, 3.6)
    return UsmModel(
        meta=Meta(project="ViewCubeTest"),
        materials=[
            Material(id="M", type="steel", grade="Q355", e=2.06e8, nu=0.3, density=78.5)
        ],
        sections=[Section(id="S", shape="rect", dims={"b": 0.2, "h": 0.4}, material_id="M")],
        nodes=[Node(id="N1", xyz=p1), Node(id="N2", xyz=p2), Node(id="N3", xyz=p3)],
        members=[
            Member(
                id="B1",
                i_node="N1",
                j_node="N2",
                section_id="S",
                role="beam",
                local_axes=compute_csi_axes(p1, p2),
            ),
            Member(
                id="C1",
                i_node="N2",
                j_node="N3",
                section_id="S",
                role="column",
                local_axes=compute_csi_axes(p2, p3),
            ),
        ],
    )


def _click_widget(widget: ViewCubeWidget, pos: QPointF) -> None:
    press = QMouseEvent(
        QMouseEvent.Type.MouseButtonPress,
        pos,
        QPointF(widget.mapToGlobal(pos.toPoint())),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    release = QMouseEvent(
        QMouseEvent.Type.MouseButtonRelease,
        pos,
        QPointF(widget.mapToGlobal(pos.toPoint())),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    widget.mousePressEvent(press)
    widget.mouseReleaseEvent(release)


def test_viewcube_default_iso_faces_and_click_signals() -> None:
    _qapp()
    vc = ViewCubeWidget()
    try:
        assert vc.width() == 92 and vc.height() == 92
        assert set(vc.visible_face_names()) == {"top", "front", "right"}

        clicked: list[str] = []
        vc.faceClicked.connect(clicked.append)

        for face in ("top", "front", "right"):
            poly = vc.face_polygon(face)
            assert poly is not None and not poly.isEmpty()
            center = QPointF(
                sum(pt.x() for pt in poly) / len(poly),
                sum(pt.y() for pt in poly) / len(poly),
            )
            _click_widget(vc, center)

        assert clicked == ["top", "front", "right"]

        iso_hits: list[bool] = []
        vc.isoRequested.connect(lambda: iso_hits.append(True))
        dbl = QMouseEvent(
            QMouseEvent.Type.MouseButtonDblClick,
            QPointF(46.0, 46.0),
            QPointF(vc.mapToGlobal(QPointF(46.0, 46.0).toPoint())),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        vc.mouseDoubleClickEvent(dbl)
        assert iso_hits == [True]
    finally:
        vc.close()


def test_viewcube_drag_orbit_and_viewer_camera_integration() -> None:
    _qapp()
    win = StructAIViewerWindow(model=_sample_model(), headless_test=True)
    win.resize(1440, 900)
    win.show()
    try:
        vc = win.view_cube
        assert not vc.isHidden()
        assert win._orient_widget is None

        # Clicking "top" aligns camera overhead (+Z) and syncs ViewCube to ["top"]
        top_poly = vc.face_polygon("top")
        assert top_poly is not None
        top_center = QPointF(
            sum(pt.x() for pt in top_poly) / len(top_poly),
            sum(pt.y() for pt in top_poly) / len(top_poly),
        )
        _click_widget(vc, top_center)
        assert vc.visible_face_names() == ["top"]
        assert win._options.camera_preset == CameraPreset.TOP

        # Restore ISO via double-click
        dbl = QMouseEvent(
            QMouseEvent.Type.MouseButtonDblClick,
            QPointF(46.0, 46.0),
            QPointF(vc.mapToGlobal(QPointF(46.0, 46.0).toPoint())),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        vc.mouseDoubleClickEvent(dbl)
        assert set(vc.visible_face_names()) == {"top", "front", "right"}

        # Dragging on ViewCube orbits the VTK camera
        pos_before = tuple(win.plotter.camera.GetPosition())
        p0 = QPointF(40.0, 45.0)
        p1 = QPointF(68.0, 32.0)
        vc.mousePressEvent(
            QMouseEvent(
                QMouseEvent.Type.MouseButtonPress,
                p0,
                QPointF(vc.mapToGlobal(p0.toPoint())),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        vc.mouseMoveEvent(
            QMouseEvent(
                QMouseEvent.Type.MouseMove,
                p1,
                QPointF(vc.mapToGlobal(p1.toPoint())),
                Qt.MouseButton.NoButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        vc.mouseReleaseEvent(
            QMouseEvent(
                QMouseEvent.Type.MouseButtonRelease,
                p1,
                QPointF(vc.mapToGlobal(p1.toPoint())),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        pos_after = tuple(win.plotter.camera.GetPosition())
        assert pos_after != pos_before

        # Theme toggle adapts ViewCube cleanly
        win.header_bar.theme_toggle_btn.click()
        assert vc._light_theme is False
        win.header_bar.theme_toggle_btn.click()
        assert vc._light_theme is True
    finally:
        win.close()
