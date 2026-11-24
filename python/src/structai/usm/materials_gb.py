"""Chinese GB 50010 / GB 50017 structural material presets in USM units (kN-m-C)."""

from __future__ import annotations

from structai.usm.schema import Material

# GB 50010 Concrete: (E in kN/m^2, fc design in kN/m^2)
_GB_CONCRETE: dict[str, tuple[float, float]] = {
    "C20": (2.55e7, 9.6e3),
    "C25": (2.80e7, 11.9e3),
    "C30": (3.00e7, 14.3e3),
    "C35": (3.15e7, 16.7e3),
    "C40": (3.25e7, 19.1e3),
    "C45": (3.35e7, 21.1e3),
    "C50": (3.45e7, 23.1e3),
    "C55": (3.55e7, 25.3e3),
    "C60": (3.60e7, 27.5e3),
}

# GB 50017 Steel: fy nominal yield in kN/m^2 (<=16mm thickness plate baseline)
_GB_STEEL: dict[str, float] = {
    "Q235": 235.0e3,
    "Q355": 355.0e3,
    "Q390": 390.0e3,
    "Q420": 420.0e3,
    "Q460": 460.0e3,
}


def gb_concrete(grade: str, material_id: str | None = None) -> Material:
    """Return a GB 50010 concrete Material in kN-m-C."""
    key = grade.strip().upper()
    if key not in _GB_CONCRETE:
        raise ValueError(f"Unsupported GB concrete grade: {grade}")
    e_knm2, fc_knm2 = _GB_CONCRETE[key]
    return Material(
        id=material_id or key,
        type="concrete",
        grade=key,
        e=e_knm2,
        nu=0.2,
        density=25.0,
        fc=fc_knm2,
    )


def gb_steel(grade: str, material_id: str | None = None) -> Material:
    """Return a GB 50017 structural steel Material in kN-m-C."""
    key = grade.strip().upper()
    if key not in _GB_STEEL:
        raise ValueError(f"Unsupported GB steel grade: {grade}")
    return Material(
        id=material_id or key,
        type="steel",
        grade=key,
        e=2.06e8,
        nu=0.3,
        density=78.5,
        fy=_GB_STEEL[key],
    )
