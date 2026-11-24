import math

import numpy as np
import pytest

from structai.usm.axes import compute_csi_axes


def _assert_orthonormal_right_handed(axes) -> None:
    e1 = np.array(axes.e1)
    e2 = np.array(axes.e2)
    e3 = np.array(axes.e3)
    assert np.linalg.norm(e1) == pytest.approx(1.0, abs=1e-12)
    assert np.linalg.norm(e2) == pytest.approx(1.0, abs=1e-12)
    assert np.linalg.norm(e3) == pytest.approx(1.0, abs=1e-12)
    assert float(np.dot(e1, e2)) == pytest.approx(0.0, abs=1e-12)
    assert np.allclose(np.cross(e1, e2), e3, atol=1e-12)


def test_vertical_upward_column() -> None:
    ax = compute_csi_axes((0.0, 0.0, 0.0), (0.0, 0.0, 3.6))
    assert ax.e1 == pytest.approx((0.0, 0.0, 1.0), abs=1e-12)
    assert ax.e2 == pytest.approx((1.0, 0.0, 0.0), abs=1e-12)
    assert ax.e3 == pytest.approx((0.0, 1.0, 0.0), abs=1e-12)
    _assert_orthonormal_right_handed(ax)


def test_vertical_downward_member() -> None:
    ax = compute_csi_axes((0.0, 0.0, 3.6), (0.0, 0.0, 0.0))
    assert ax.e1 == pytest.approx((0.0, 0.0, -1.0), abs=1e-12)
    assert ax.e2 == pytest.approx((-1.0, 0.0, 0.0), abs=1e-12)
    assert ax.e3 == pytest.approx((0.0, 1.0, 0.0), abs=1e-12)
    _assert_orthonormal_right_handed(ax)


def test_horizontal_x_beam() -> None:
    ax = compute_csi_axes((0.0, 0.0, 3.6), (6.0, 0.0, 3.6))
    assert ax.e1 == pytest.approx((1.0, 0.0, 0.0), abs=1e-12)
    assert ax.e2 == pytest.approx((0.0, 0.0, 1.0), abs=1e-12)
    assert ax.e3 == pytest.approx((0.0, -1.0, 0.0), abs=1e-12)
    _assert_orthonormal_right_handed(ax)


def test_horizontal_y_beam() -> None:
    ax = compute_csi_axes((0.0, 0.0, 3.6), (0.0, 6.0, 3.6))
    assert ax.e1 == pytest.approx((0.0, 1.0, 0.0), abs=1e-12)
    assert ax.e2 == pytest.approx((0.0, 0.0, 1.0), abs=1e-12)
    assert ax.e3 == pytest.approx((1.0, 0.0, 0.0), abs=1e-12)
    _assert_orthonormal_right_handed(ax)


def test_diagonal_brace_orthonormal() -> None:
    ax = compute_csi_axes((0.0, 0.0, 0.0), (3.0, 4.0, 5.0))
    _assert_orthonormal_right_handed(ax)
    assert ax.e2[2] > 0.0
    assert ax.e3[2] == pytest.approx(0.0, abs=1e-12)


def test_beta_roll_90_degrees() -> None:
    ax0 = compute_csi_axes((0.0, 0.0, 0.0), (6.0, 0.0, 0.0), beta_deg=0.0)
    ax90 = compute_csi_axes((0.0, 0.0, 0.0), (6.0, 0.0, 0.0), beta_deg=90.0)
    assert ax90.e1 == pytest.approx(ax0.e1, abs=1e-12)
    assert ax90.e2 == pytest.approx(ax0.e3, abs=1e-12)
    assert ax90.e3 == pytest.approx(tuple(-v for v in ax0.e2), abs=1e-12)
    _assert_orthonormal_right_handed(ax90)


def test_beta_arbitrary_angle() -> None:
    ax = compute_csi_axes((1.0, 2.0, 0.0), (5.0, -1.0, 2.5), beta_deg=37.5)
    _assert_orthonormal_right_handed(ax)
    assert math.isfinite(ax.e2[0])


def test_zero_length_raises() -> None:
    with pytest.raises(ValueError, match="Zero-length"):
        compute_csi_axes((1.0, 2.0, 3.0), (1.0, 2.0, 3.0))


def test_bad_shape_raises() -> None:
    with pytest.raises(ValueError):
        compute_csi_axes((1.0, 2.0), (1.0, 2.0, 3.0))
