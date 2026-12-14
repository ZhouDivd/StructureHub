"""Chinese GB 50009 / GB 50011 ULS and SLS load combination generators."""

from __future__ import annotations

from structai.usm.schema import Combination


def generate_gb50009_combos(
    dead_id: str = "DEAD",
    live_id: str = "LIVE",
    wind_id: str | None = None,
    *,
    wind_y_id: str | None = None,
    seismic_x_id: str | None = None,
    seismic_y_id: str | None = None,
    temp_id: str | None = None,
    temp_neg_id: str | None = None,
) -> list[Combination]:
    """Generate GB 50009 / GB 50011 ULS and SLS combinations (Gravity, Wind, Seismic, Temperature)."""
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

    wind_entries: list[tuple[str, str]] = []
    if wind_id:
        wind_entries.append(("W" if wind_y_id is None else "WX", wind_id))
    if wind_y_id:
        wind_entries.append(("WY", wind_y_id))

    for w_tag, w_pat in wind_entries:
        combos.extend([
            Combination(
                id=f"ULS_1.3D_1.5{w_tag}",
                factors={dead_id: 1.3, w_pat: 1.5},
                code="GB50009",
            ),
            Combination(
                id=f"ULS_1.3D_1.5L_0.9{w_tag}",
                factors={dead_id: 1.3, live_id: 1.5, w_pat: 0.9},
                code="GB50009",
            ),
            Combination(
                id=f"ULS_1.3D_1.05L_1.5{w_tag}",
                factors={dead_id: 1.3, live_id: 1.05, w_pat: 1.5},
                code="GB50009",
            ),
            Combination(
                id=f"SLS_1.0D_1.0{w_tag}",
                factors={dead_id: 1.0, w_pat: 1.0},
                code="GB50009",
            ),
            Combination(
                id=f"SLS_1.0D_1.0L_0.6{w_tag}",
                factors={dead_id: 1.0, live_id: 1.0, w_pat: 0.6},
                code="GB50009",
            ),
        ])

    # Temperature combinations (GB 50009: gamma_T = 1.5, psi_c = 0.6, psi_q = 0.7 on live)
    temp_cases: list[tuple[str, str, float]] = []
    if temp_id:
        temp_cases.append(("Tpos", temp_id, 1.0))
        if temp_neg_id:
            temp_cases.append(("Tneg", temp_neg_id, 1.0))
        else:
            temp_cases.append(("Tneg", temp_id, -1.0))
    for t_tag, t_pat, sign in temp_cases:
        combos.extend([
            Combination(
                id=f"ULS_1.3D_1.5L_0.9{t_tag}",
                factors={dead_id: 1.3, live_id: 1.5, t_pat: 0.9 * sign},
                code="GB50009",
            ),
            Combination(
                id=f"ULS_1.3D_1.05L_1.5{t_tag}",
                factors={dead_id: 1.3, live_id: 1.05, t_pat: 1.5 * sign},
                code="GB50009",
            ),
            Combination(
                id=f"SLS_1.0D_1.0L_0.6{t_tag}",
                factors={dead_id: 1.0, live_id: 1.0, t_pat: 0.6 * sign},
                code="GB50009",
            ),
        ])
        for w_tag, w_pat in wind_entries:
            combos.append(
                Combination(
                    id=f"ULS_1.3D_1.05L_1.5{t_tag}_0.9{w_tag}",
                    factors={dead_id: 1.3, live_id: 1.05, t_pat: 1.5 * sign, w_pat: 0.9},
                    code="GB50009",
                )
            )

    # Seismic combinations (GB 50011 §5.4.1 / GB 55002:
    # gamma_G = 1.3, psi_E = 0.5 on live -> 0.65L, gamma_Eh = 1.4, psi_w = 0.2 on wind -> 0.3W)
    seis_entries: list[tuple[str, str]] = []
    if seismic_x_id:
        seis_entries.append(("EQX", seismic_x_id))
    if seismic_y_id:
        seis_entries.append(("EQY", seismic_y_id))

    for eq_tag, eq_pat in seis_entries:
        for sign_tag, sign in (("+", 1.0), ("-", -1.0)):
            sfx = "" if sign > 0 else "_NEG"
            combos.append(
                Combination(
                    id=f"ULS_1.3G_1.4{eq_tag}{sfx}",
                    factors={dead_id: 1.3, live_id: 0.65, eq_pat: 1.4 * sign},
                    code="GB50011",
                )
            )
            for w_tag, w_pat in wind_entries:
                combos.append(
                    Combination(
                        id=f"ULS_1.3G_1.4{eq_tag}{sfx}_0.3{w_tag}",
                        factors={dead_id: 1.3, live_id: 0.65, eq_pat: 1.4 * sign, w_pat: 0.3},
                        code="GB50011",
                    )
                )

    return combos
