"""Chinese GB 50009 basic ULS and SLS load combination generators."""

from __future__ import annotations

from structai.usm.schema import Combination


def generate_gb50009_combos(
    dead_id: str = "DEAD",
    live_id: str = "LIVE",
    wind_id: str | None = None,
) -> list[Combination]:
    """Generate GB 50009 (2012/GB55001-2021) ULS and SLS combinations."""
    combos = [
        Combination(
            id="ULS_1.3D_1.5L",
            factors={dead_id: 1.3, live_id: 1.5},
            code="GB50009",
        ),
        Combination(
            id="SLS_1.0D_1.0L",
            factors={dead_id: 1.0, live_id: 1.0},
            code="GB50009",
        ),
    ]
    if wind_id:
        combos.extend([
            Combination(
                id="ULS_1.3D_1.5W",
                factors={dead_id: 1.3, wind_id: 1.5},
                code="GB50009",
            ),
            Combination(
                id="ULS_1.3D_1.5L_0.9W",
                factors={dead_id: 1.3, live_id: 1.5, wind_id: 0.9},
                code="GB50009",
            ),
            Combination(
                id="ULS_1.3D_1.05L_1.5W",
                factors={dead_id: 1.3, live_id: 1.05, wind_id: 1.5},
                code="GB50009",
            ),
            Combination(
                id="SLS_1.0D_1.0W",
                factors={dead_id: 1.0, wind_id: 1.0},
                code="GB50009",
            ),
            Combination(
                id="SLS_1.0D_1.0L_0.6W",
                factors={dead_id: 1.0, live_id: 1.0, wind_id: 0.6},
                code="GB50009",
            ),
        ])
    return combos
