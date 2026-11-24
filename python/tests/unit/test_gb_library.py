import pytest

from structai.usm import gb_concrete, gb_steel, generate_gb50009_combos


def test_gb_concrete_c30() -> None:
    c30 = gb_concrete("c30")
    assert c30.id == "C30"
    assert c30.type == "concrete"
    assert c30.e == pytest.approx(3.0e7)
    assert c30.nu == pytest.approx(0.2)
    assert c30.density == pytest.approx(25.0)
    assert c30.fc == pytest.approx(14.3e3)


def test_gb_concrete_c50_and_invalid() -> None:
    c50 = gb_concrete("C50", material_id="MAT_C50")
    assert c50.id == "MAT_C50"
    assert c50.e == pytest.approx(3.45e7)
    with pytest.raises(ValueError):
        gb_concrete("C99")


def test_gb_steel_q355_and_invalid() -> None:
    q355 = gb_steel("q355")
    assert q355.id == "Q355"
    assert q355.type == "steel"
    assert q355.e == pytest.approx(2.06e8)
    assert q355.nu == pytest.approx(0.3)
    assert q355.density == pytest.approx(78.5)
    assert q355.fy == pytest.approx(355.0e3)
    with pytest.raises(ValueError):
        gb_steel("Q900")


def test_gb50009_combos_no_wind() -> None:
    combos = generate_gb50009_combos()
    assert len(combos) == 2
    ids = {c.id: c for c in combos}
    assert ids["ULS_1.3D_1.5L"].factors == {"DEAD": 1.3, "LIVE": 1.5}
    assert ids["SLS_1.0D_1.0L"].factors == {"DEAD": 1.0, "LIVE": 1.0}


def test_gb50009_combos_with_wind() -> None:
    combos = generate_gb50009_combos(wind_id="WIND_X")
    assert len(combos) == 7
    ids = {c.id: c for c in combos}
    assert ids["ULS_1.3D_1.5W"].factors == {"DEAD": 1.3, "WIND_X": 1.5}
    assert ids["ULS_1.3D_1.5L_0.9W"].factors == {"DEAD": 1.3, "LIVE": 1.5, "WIND_X": 0.9}
    assert ids["SLS_1.0D_1.0W"].factors == {"DEAD": 1.0, "WIND_X": 1.0}
