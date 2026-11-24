import pytest

from structai.usm.units import UnitConverter


def test_force_roundtrip() -> None:
    assert UnitConverter.kn_to_n(12.5) == pytest.approx(12500.0)
    assert UnitConverter.n_to_kn(12500.0) == pytest.approx(12.5)


def test_length_roundtrip() -> None:
    assert UnitConverter.m_to_mm(6.0) == pytest.approx(6000.0)
    assert UnitConverter.mm_to_m(6000.0) == pytest.approx(6.0)


def test_moment_roundtrip() -> None:
    assert UnitConverter.knm_to_nmm(180.0) == pytest.approx(1.8e8)
    assert UnitConverter.nmm_to_knm(1.8e8) == pytest.approx(180.0)


def test_stress_roundtrip() -> None:
    assert UnitConverter.kpa_to_mpa(3.0e7) == pytest.approx(30000.0)
    assert UnitConverter.mpa_to_kpa(355.0) == pytest.approx(355000.0)


def test_unit_weight_to_density() -> None:
    rho = UnitConverter.gamma_knm3_to_tonne_mm3(25.0)
    assert rho == pytest.approx(2.5492905e-9, rel=1e-5)
    assert UnitConverter.tonne_mm3_to_gamma_knm3(rho) == pytest.approx(25.0, rel=1e-9)
