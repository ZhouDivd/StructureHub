"""Unit tests for the Qt colour-legend overlay (renders the shared Pillow card)."""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from structai.viewer.legend import (  # noqa: E402
    ROLE_PALETTE,
    build_categorical_spec,
    build_continuous_spec,
)
from structai.viewer.legend_overlay import create_legend_overlay  # noqa: E402


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


@pytest.fixture()
def host() -> QWidget:
    _ensure_qapp()
    widget = QWidget()
    widget.resize(1200, 800)
    widget.setStyleSheet("background: #ffffff;")
    widget.show()
    yield widget
    widget.close()
    widget.deleteLater()


def test_overlay_hidden_until_a_spec_is_set(host: QWidget) -> None:
    overlay = create_legend_overlay(host)
    overlay.setGeometry(host.rect())
    assert not overlay.isVisible()
    overlay.set_legend(None)
    assert not overlay.isVisible()


def test_overlay_paints_continuous_card(host: QWidget) -> None:
    overlay = create_legend_overlay(host)
    overlay.setGeometry(host.rect())
    spec = build_continuous_spec(title="位移", unit="mm", vmin=0.0, vmax=1.52)
    overlay.set_legend(spec, theme="light")
    QApplication.processEvents()

    assert overlay.isVisible()
    assert overlay.spec() is spec
    geometry = overlay.legend_geometry()
    assert geometry is not None
    x, y, width, height = geometry
    assert width > 40 and height > 80
    assert x > host.width() * 0.5  # card sits on the right side
    assert y >= 0

    pixmap = overlay.grab()
    assert not pixmap.isNull()
    image = pixmap.toImage()
    assert image.width() == overlay.width()


def test_overlay_switches_to_categorical_card(host: QWidget) -> None:
    overlay = create_legend_overlay(host)
    overlay.setGeometry(host.rect())
    categorical = build_categorical_spec("构件角色", ROLE_PALETTE)
    overlay.set_legend(categorical, theme="dark")
    QApplication.processEvents()

    geometry = overlay.legend_geometry()
    assert geometry is not None
    assert geometry[3] > 40
    assert not overlay.spec().ticks
