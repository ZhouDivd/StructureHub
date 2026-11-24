"""Unit conversion helpers between USM internal units (kN-m-C) and Abaqus (N-mm-MPa)."""

from __future__ import annotations

G_STD = 9.80665


class UnitConverter:
    """Convert structural quantities between kN-m-C (USM/ETABS) and N-mm-MPa (Abaqus)."""

    @staticmethod
    def kn_to_n(value_kn: float) -> float:
        return float(value_kn) * 1000.0

    @staticmethod
    def n_to_kn(value_n: float) -> float:
        return float(value_n) / 1000.0

    @staticmethod
    def m_to_mm(value_m: float) -> float:
        return float(value_m) * 1000.0

    @staticmethod
    def mm_to_m(value_mm: float) -> float:
        return float(value_mm) / 1000.0

    @staticmethod
    def knm_to_nmm(value_knm: float) -> float:
        return float(value_knm) * 1.0e6

    @staticmethod
    def nmm_to_knm(value_nmm: float) -> float:
        return float(value_nmm) / 1.0e6

    @staticmethod
    def kpa_to_mpa(value_kpa: float) -> float:
        return float(value_kpa) * 1.0e-3

    @staticmethod
    def mpa_to_kpa(value_mpa: float) -> float:
        return float(value_mpa) * 1000.0

    @staticmethod
    def gamma_knm3_to_tonne_mm3(gamma_knm3: float, g: float = G_STD) -> float:
        """Convert unit weight (kN/m^3) to Abaqus mass density (tonne/mm^3)."""
        return (float(gamma_knm3) / float(g)) * 1.0e-9

    @staticmethod
    def tonne_mm3_to_gamma_knm3(density_t_mm3: float, g: float = G_STD) -> float:
        """Convert Abaqus mass density (tonne/mm^3) to unit weight (kN/m^3)."""
        return float(density_t_mm3) * 1.0e9 * float(g)
