import math

import pytest

from structai.usm import (
    Section,
    parse_section,
    resolve_section_spec,
    section_area_m2,
    section_inertias_m4,
)


def test_parse_rect_sections() -> None:
    col = parse_section("COL_500x500", "C30")
    assert col.shape == "rect"
    assert col.material_id == "C30"
    assert col.dims == pytest.approx({"b": 0.5, "h": 0.5})

    beam = parse_section("BEAM_300x600", "C30")
    assert beam.shape == "rect"
    assert beam.dims == pytest.approx({"b": 0.3, "h": 0.6})

    rect = parse_section("RECT_350x700", "C30")
    assert rect.shape == "rect"
    assert rect.dims == pytest.approx({"b": 0.35, "h": 0.7})

    bare_mm = parse_section("300×600", "C30")
    assert bare_mm.shape == "rect"
    assert bare_mm.dims == pytest.approx({"b": 0.3, "h": 0.6})

    bare_m = parse_section("0.3x0.6", "C30")
    assert bare_m.shape == "rect"
    assert bare_m.dims == pytest.approx({"b": 0.3, "h": 0.6})


def test_parse_i_sections() -> None:
    for name in ("H400x200x8x13", "I400x200x8x13", "HN400x200x8x13"):
        sec = parse_section(name, "Q355")
        assert sec.shape == "i_section"
        assert sec.material_id == "Q355"
        assert sec.dims == pytest.approx({"h": 0.4, "bf": 0.2, "tw": 0.008, "tf": 0.013})

    hw = parse_section("HW400x400x13x21", "Q355")
    assert hw.shape == "i_section"
    assert hw.dims == pytest.approx({"h": 0.4, "bf": 0.4, "tw": 0.013, "tf": 0.021})

    hm = parse_section("HM0.4x0.2x0.008x0.013", "Q355")
    assert hm.shape == "i_section"
    assert hm.dims == pytest.approx({"h": 0.4, "bf": 0.2, "tw": 0.008, "tf": 0.013})


def test_parse_pipe_sections() -> None:
    for name in ("P108x8", "PIPE_108x8", "D108x8", "CHS108x8"):
        sec = parse_section(name, "Q355")
        assert sec.shape == "pipe"
        assert sec.dims == pytest.approx({"od": 0.108, "tw": 0.008})

    sec_m = parse_section("P0.108x0.008", "Q355")
    assert sec_m.shape == "pipe"
    assert sec_m.dims == pytest.approx({"od": 0.108, "tw": 0.008})


def test_parse_box_sections() -> None:
    box3 = parse_section("B400x400x16", "Q355")
    assert box3.shape == "box"
    assert box3.dims == pytest.approx({"h": 0.4, "b": 0.4, "tw": 0.016, "tf": 0.016})

    box3_alt = parse_section("BOX_400x400x16", "Q355")
    assert box3_alt.shape == "box"
    assert box3_alt.dims == pytest.approx({"h": 0.4, "b": 0.4, "tw": 0.016, "tf": 0.016})

    shs = parse_section("SHS300x300x12", "Q355")
    assert shs.shape == "box"
    assert shs.dims == pytest.approx({"h": 0.3, "b": 0.3, "tw": 0.012, "tf": 0.012})

    box4 = parse_section("B400x300x12x16", "Q355")
    assert box4.shape == "box"
    assert box4.dims == pytest.approx({"h": 0.4, "b": 0.3, "tw": 0.012, "tf": 0.016})

    rhs = parse_section("RHS400x300x12x16", "Q355")
    assert rhs.shape == "box"
    assert rhs.dims == pytest.approx({"h": 0.4, "b": 0.3, "tw": 0.012, "tf": 0.016})


def test_parse_slab_and_wall_sections() -> None:
    slab = parse_section("SLAB_120", "C30")
    assert slab.shape == "slab"
    assert slab.dims == pytest.approx({"thickness": 0.12})

    slab_m = parse_section("SLAB_0.15", "C30")
    assert slab_m.shape == "slab"
    assert slab_m.dims == pytest.approx({"thickness": 0.15})

    wall = parse_section("WALL_250", "C35")
    assert wall.shape == "wall"
    assert wall.dims == pytest.approx({"thickness": 0.25})

    wall_m = parse_section("WALL_0.3", "C35")
    assert wall_m.shape == "wall"
    assert wall_m.dims == pytest.approx({"thickness": 0.3})


@pytest.mark.parametrize("bad", ["", "   ", "UNKNOWN", "H400x200", "SLAB_abc", "B400x300x10x12x14"])
def test_parse_invalid_section_raises(bad: str) -> None:
    with pytest.raises(ValueError, match="Unsupported or unrecognized"):
        parse_section(bad, "C30")


def test_section_areas_match_hand_calculations() -> None:
    col = parse_section("COL_500x500", "C30")
    assert section_area_m2(col) == pytest.approx(0.25, rel=1e-12)

    beam = parse_section("BEAM_300x600", "C30")
    assert section_area_m2(beam) == pytest.approx(0.18, rel=1e-12)

    i_sec = parse_section("H400x200x8x13", "Q355")
    expected_i_area = 2.0 * 0.2 * 0.013 + (0.4 - 2.0 * 0.013) * 0.008
    assert section_area_m2(i_sec) == pytest.approx(expected_i_area, rel=1e-12)

    pipe = parse_section("P108x8", "Q355")
    expected_pipe_area = math.pi * 0.25 * (0.108**2 - 0.092**2)
    assert section_area_m2(pipe) == pytest.approx(expected_pipe_area, rel=1e-12)

    box_eq = parse_section("B400x400x16", "Q355")
    assert section_area_m2(box_eq) == pytest.approx(0.4 * 0.4 - 0.368 * 0.368, rel=1e-12)

    box_rect = parse_section("B400x300x12x16", "Q355")
    assert section_area_m2(box_rect) == pytest.approx(0.3 * 0.4 - 0.276 * 0.368, rel=1e-12)

    slab = parse_section("SLAB_120", "C30")
    assert section_area_m2(slab) == pytest.approx(0.0, abs=1e-12)

    wall = parse_section("WALL_250", "C35")
    assert section_area_m2(wall) == pytest.approx(0.0, abs=1e-12)


def test_section_inertias_rect_and_pipe() -> None:
    col = parse_section("COL_500x500", "C30")
    i3, i2 = section_inertias_m4(col)
    expected_col = 0.5**4 / 12.0
    assert i3 == pytest.approx(expected_col, rel=1e-12)
    assert i2 == pytest.approx(expected_col, rel=1e-12)

    beam = parse_section("BEAM_300x600", "C30")
    i3_b, i2_b = section_inertias_m4(beam)
    assert i3_b == pytest.approx(0.3 * (0.6**3) / 12.0, rel=1e-12)
    assert i2_b == pytest.approx(0.6 * (0.3**3) / 12.0, rel=1e-12)
    assert i3_b > i2_b

    pipe = parse_section("P108x8", "Q355")
    i3_p, i2_p = section_inertias_m4(pipe)
    expected_pipe_i = math.pi / 64.0 * (0.108**4 - 0.092**4)
    assert i3_p == pytest.approx(expected_pipe_i, rel=1e-12)
    assert i2_p == pytest.approx(expected_pipe_i, rel=1e-12)


def test_section_inertias_i_section_symmetric_and_unequal_flanges() -> None:
    sym = parse_section("H400x200x8x13", "Q355")
    i3, i2 = section_inertias_m4(sym)
    expected_i3 = (0.2 * (0.4**3) - (0.2 - 0.008) * ((0.4 - 0.026) ** 3)) / 12.0
    expected_i2 = (2.0 * 0.013 * (0.2**3) + (0.4 - 0.026) * (0.008**3)) / 12.0
    assert i3 == pytest.approx(expected_i3, rel=1e-12)
    assert i2 == pytest.approx(expected_i2, rel=1e-12)

    asym = Section(
        id="H_ASYM",
        shape="i_section",
        dims={"h": 0.40, "bf": 0.20, "tf": 0.014, "tw": 0.008, "bfb": 0.15, "tfb": 0.010},
        material_id="Q355",
    )
    a_bot = 0.15 * 0.010
    a_web = 0.376 * 0.008
    a_top = 0.20 * 0.014
    y_bot, y_web, y_top = 0.005, 0.010 + 0.188, 0.40 - 0.007
    y_c = (a_bot * y_bot + a_web * y_web + a_top * y_top) / (a_bot + a_web + a_top)
    exp_asym_i3 = (
        (0.15 * 0.010**3 / 12.0 + a_bot * (y_bot - y_c) ** 2)
        + (0.008 * 0.376**3 / 12.0 + a_web * (y_web - y_c) ** 2)
        + (0.20 * 0.014**3 / 12.0 + a_top * (y_top - y_c) ** 2)
    )
    exp_asym_i2 = (0.014 * 0.20**3 + 0.010 * 0.15**3 + 0.376 * 0.008**3) / 12.0

    asym_i3, asym_i2 = section_inertias_m4(asym)
    assert asym_i3 == pytest.approx(exp_asym_i3, rel=1e-12)
    assert asym_i2 == pytest.approx(exp_asym_i2, rel=1e-12)


def test_section_inertias_box() -> None:
    box_sq = parse_section("B400x400x16", "Q355")
    i3_sq, i2_sq = section_inertias_m4(box_sq)
    exp_sq = (0.4**4 - 0.368**4) / 12.0
    assert i3_sq == pytest.approx(exp_sq, rel=1e-12)
    assert i2_sq == pytest.approx(exp_sq, rel=1e-12)

    box_rect = parse_section("B400x300x12x16", "Q355")
    i3_r, i2_r = section_inertias_m4(box_rect)
    exp_i3 = (0.3 * (0.4**3) - 0.276 * (0.368**3)) / 12.0
    exp_i2 = (0.4 * (0.3**3) - 0.368 * (0.276**3)) / 12.0
    assert i3_r == pytest.approx(exp_i3, rel=1e-12)
    assert i2_r == pytest.approx(exp_i2, rel=1e-12)


def test_section_inertias_unsupported_shapes_raise() -> None:
    slab = parse_section("SLAB_120", "C30")
    wall = parse_section("WALL_250", "C35")
    user = Section(id="U1", shape="user", dims={"area": 0.02}, material_id="Q355")

    for sec in (slab, wall, user):
        with pytest.raises(ValueError, match="Cannot compute bending inertias"):
            section_inertias_m4(sec)


def test_parse_chinese_rect_prefixes_and_resolve_section_shorthands() -> None:
    bm = parse_section("BM450x1000", "C35")
    assert bm.shape == "rect"
    assert bm.dims == pytest.approx({"b": 0.45, "h": 1.0})

    kl = parse_section("KL300x700", "C35")
    assert kl.dims == pytest.approx({"b": 0.3, "h": 0.7})

    kz = parse_section("KZ600x600", "C40")
    assert kz.dims == pytest.approx({"b": 0.6, "h": 0.6})

    existing = ["BM450x1000", "HN800x300x14x26", "HN1100x350x16x28"]
    assert resolve_section_spec("hn800", existing) == "HN800x300x14x26"
    assert resolve_section_spec("HN1100", existing) == "HN1100x350x16x28"
    assert resolve_section_spec("bm450x1000", existing) == "BM450x1000"

    default_hn1100 = resolve_section_spec("HN1100", ())
    assert parse_section(default_hn1100, "Q355").dims["h"] == pytest.approx(1.1)
    assert parse_section(resolve_section_spec("HN800", ()), "Q355").dims["h"] == pytest.approx(0.8)
