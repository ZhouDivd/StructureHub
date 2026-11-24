"""CSI-convention member local axes computation shared across C# and Python."""

from __future__ import annotations

import math
from typing import Sequence

import numpy as np

from structai.usm.schema import LocalAxes


def compute_csi_axes(
    p1: Sequence[float],
    p2: Sequence[float],
    beta_deg: float = 0.0,
) -> LocalAxes:
    """Compute CSI right-handed local axes {e1, e2, e3} from member endpoints and roll angle beta."""
    v1 = np.asarray(p1, dtype=float)
    v2 = np.asarray(p2, dtype=float)
    if v1.shape != (3,) or v2.shape != (3,):
        raise ValueError("Endpoints p1 and p2 must each have 3 coordinates")

    diff = v2 - v1
    length = float(np.linalg.norm(diff))
    if length < 1.0e-9:
        raise ValueError("Zero-length member cannot define local axes")

    e1 = diff / length
    horiz = math.hypot(float(e1[0]), float(e1[1]))

    if horiz < 1.0e-6:
        e2_0 = np.array([1.0, 0.0, 0.0] if e1[2] >= 0.0 else [-1.0, 0.0, 0.0], dtype=float)
    else:
        z_global = np.array([0.0, 0.0, 1.0], dtype=float)
        proj = z_global - float(np.dot(z_global, e1)) * e1
        e2_0 = proj / float(np.linalg.norm(proj))

    e3_0 = np.cross(e1, e2_0)
    e3_0 = e3_0 / float(np.linalg.norm(e3_0))

    if abs(beta_deg) > 1.0e-12:
        rad = math.radians(float(beta_deg))
        c = math.cos(rad)
        s = math.sin(rad)
        e2 = c * e2_0 + s * e3_0
        e3 = -s * e2_0 + c * e3_0
    else:
        e2 = e2_0
        e3 = e3_0

    return LocalAxes(
        e1=(float(e1[0]), float(e1[1]), float(e1[2])),
        e2=(float(e2[0]), float(e2[1]), float(e2[2])),
        e3=(float(e3[0]), float(e3[1]), float(e3[2])),
    )
