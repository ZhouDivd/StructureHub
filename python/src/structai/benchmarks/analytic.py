"""Closed-form reference solutions (strength-of-materials) in USM units ``kN-m-C``.

These formulas provide *known answers* that are independent of any solver, used to
verify ETABS/Abaqus results instead of merely checking internal self-consistency.
"""

from __future__ import annotations


def cantilever_tip_deflection(p_kn: float, length_m: float, e_kpa: float, i_m4: float) -> float:
    """Free-end deflection of a tip-loaded cantilever: ``P*L^3 / (3*E*I)`` [m]."""
    return p_kn * length_m**3 / (3.0 * e_kpa * i_m4)


def cantilever_tip_rotation(p_kn: float, length_m: float, e_kpa: float, i_m4: float) -> float:
    """Free-end rotation of a tip-loaded cantilever: ``P*L^2 / (2*E*I)`` [rad]."""
    return p_kn * length_m**2 / (2.0 * e_kpa * i_m4)


def cantilever_base_moment(p_kn: float, length_m: float) -> float:
    """Fixed-end bending moment magnitude of a tip-loaded cantilever: ``P*L`` [kN*m]."""
    return p_kn * length_m


def cantilever_base_shear(p_kn: float) -> float:
    """Fixed-end shear magnitude of a tip-loaded cantilever: ``P`` [kN]."""
    return p_kn


def axial_bar_shortening(p_kn: float, length_m: float, e_kpa: float, area_m2: float) -> float:
    """Axial deformation of a prismatic bar: ``P*L / (E*A)`` [m]."""
    return p_kn * length_m / (e_kpa * area_m2)


def simply_supported_point_midspan_deflection(
    p_kn: float, length_m: float, e_kpa: float, i_m4: float
) -> float:
    """Midspan deflection under a midspan point load: ``P*L^3 / (48*E*I)`` [m]."""
    return p_kn * length_m**3 / (48.0 * e_kpa * i_m4)


def simply_supported_udl_midspan_deflection(
    w_kn_per_m: float, length_m: float, e_kpa: float, i_m4: float
) -> float:
    """Midspan deflection under a uniform load: ``5*w*L^4 / (384*E*I)`` [m]."""
    return 5.0 * w_kn_per_m * length_m**4 / (384.0 * e_kpa * i_m4)


def simply_supported_udl_midspan_moment(w_kn_per_m: float, length_m: float) -> float:
    """Midspan sagging moment under a uniform load: ``w*L^2 / 8`` [kN*m]."""
    return w_kn_per_m * length_m**2 / 8.0


def simply_supported_udl_reaction(w_kn_per_m: float, length_m: float) -> float:
    """Each support reaction under a uniform load: ``w*L / 2`` [kN]."""
    return w_kn_per_m * length_m / 2.0


__all__ = [
    "axial_bar_shortening",
    "cantilever_base_moment",
    "cantilever_base_shear",
    "cantilever_tip_deflection",
    "cantilever_tip_rotation",
    "simply_supported_point_midspan_deflection",
    "simply_supported_udl_midspan_deflection",
    "simply_supported_udl_midspan_moment",
    "simply_supported_udl_reaction",
]
