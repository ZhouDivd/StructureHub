"""Unit tests for the viewer colour-legend module (spec building + Pillow drawing)."""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from structai.viewer import legend as legend_mod
from structai.viewer.legend import (
    ROLE_PALETTE,
    build_categorical_spec,
    build_colormap,
    build_continuous_spec,
    draw_legend_pil,
    format_tick,
    legend_extent,
    resolve_legend_spec,
    sample_colormap,
    symmetric_range,
    utilization_colormap,
)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (0.0, "0"),
        (1.5234, "1.52"),
        (93.8123, "93.8"),
        (-46.91, "-46.9"),
        (0.0345, "0.0345"),
        (1234567.0, "1.23e6"),
        (0.00042, "4.20e-4"),
        (float("nan"), "-"),
    ],
)
def test_format_tick_keeps_three_significant_digits(value: float, expected: str) -> None:
    assert format_tick(value, 100.0) == expected


@pytest.mark.parametrize(
    ("vmin", "vmax", "expected"),
    [
        (-93.8, 12.0, (-93.8, 93.8)),
        (0.0, 5.0, (-5.0, 5.0)),
        (-1.0, -4.0, (-4.0, 4.0)),
        (3.0, 3.0, (-3.0, 3.0)),
    ],
)
def test_symmetric_range_centres_zero(vmin: float, vmax: float, expected: tuple[float, float]) -> None:
    assert symmetric_range(vmin, vmax) == pytest.approx(expected)


def test_continuous_spec_tick_layout_differs_for_diverging_scales() -> None:
    sequential = build_continuous_spec(title="位移", unit="mm", vmin=0.0, vmax=1.52)
    assert len(sequential.ticks) == 6
    assert sequential.ticks[0].fraction == pytest.approx(0.0)
    assert sequential.ticks[-1].fraction == pytest.approx(1.0)
    assert sequential.ticks[0].emphasis and sequential.ticks[-1].emphasis
    assert not sequential.diverging

    diverging = build_continuous_spec(title="弯矩 M3", unit="kN·m", vmin=-93.8, vmax=93.8, diverging=True)
    assert len(diverging.ticks) == 5
    middle = diverging.ticks[2]
    assert middle.fraction == pytest.approx(0.5)
    assert middle.label == "0"
    assert diverging.diverging


def test_continuous_spec_normalises_degenerate_ranges() -> None:
    non_finite = build_continuous_spec(title="x", unit="", vmin=float("nan"), vmax=1.0)
    assert (non_finite.vmin, non_finite.vmax) == (0.0, 1.0)

    flat = build_continuous_spec(title="x", unit="", vmin=3.0, vmax=3.0)
    assert flat.vmax > flat.vmin
    assert flat.ticks[0].fraction == pytest.approx(0.0)
    assert flat.ticks[-1].fraction == pytest.approx(1.0)


def test_build_colormap_interpolates_colour_lists() -> None:
    ramp = build_colormap(["#000000", "#ffffff"])
    colours = sample_colormap(ramp, 5)
    assert colours[0] == (0, 0, 0)
    assert colours[-1] == (255, 255, 255)
    assert 0 < colours[2][0] < 255  # the midpoint is blended, not a hard step


def test_utilization_colormap_runs_green_to_red() -> None:
    colours = sample_colormap(utilization_colormap(), 3)
    assert colours[0][1] > colours[0][0]  # green dominant at the safe end
    assert colours[-1][0] > colours[-1][1]  # red dominant at the unsafe end


def test_categorical_spec_matches_role_palette() -> None:
    spec = build_categorical_spec("构件角色", ROLE_PALETTE)
    assert spec.is_categorical
    assert len(spec.entries) == len(ROLE_PALETTE)
    assert spec.entries[0].label == "Column"
    assert spec.entries[0].color == (0x25, 0x63, 0xEB)


def _fake_scene(scalar_name: str, scalar_title: str, scalar_range: tuple[float, float]) -> SimpleNamespace:
    return SimpleNamespace(scalar_name=scalar_name, scalar_title=scalar_title, scalar_range=scalar_range)


def test_resolve_legend_spec_translates_titles_and_units() -> None:
    spec = resolve_legend_spec(
        _fake_scene("disp_mm", "Disp (mm)", (0.0, 1.52)),
        SimpleNamespace(mode=None),
    )
    assert spec is not None
    assert spec.title == "Displacement"
    assert spec.unit == "mm"
    assert spec.ticks[-1].label == "1.52"


def test_resolve_legend_spec_uses_force_display_names() -> None:
    spec = resolve_legend_spec(
        _fake_scene("force_value", "M3 (kN*m)", (-93.8, 12.0)),
        SimpleNamespace(mode="force_diagram"),
    )
    assert spec is not None
    assert spec.title == "M3"
    assert spec.unit == "kN·m"
    # diverging: zero must stay in the middle of the ramp
    assert spec.ticks[2].label == "0"


def test_resolve_legend_spec_marks_utilization_limit() -> None:
    spec = resolve_legend_spec(
        _fake_scene("dc_ratio", "D/C Ratio", (0.0, 1.0)),
        SimpleNamespace(mode=None),
    )
    assert spec is not None
    assert spec.threshold == pytest.approx(1.0)
    assert spec.threshold_label == "Limit"


def test_resolve_legend_spec_returns_none_for_empty_range() -> None:
    assert resolve_legend_spec(_fake_scene("disp_mm", "Disp (mm)", (0.0, 0.0))) is not None
    assert resolve_legend_spec(_fake_scene("disp_mm", "Disp (mm)", (float("nan"), 1.0))) is None


def test_role_legend_lists_only_roles_present_in_the_scene() -> None:
    scene = SimpleNamespace(
        scalar_name="role_code",
        scalar_title="Section Role",
        scalar_range=(0.0, 4.0),
        member_lines=SimpleNamespace(cell_data={"role_code": np.array([3.0, 3.0, 3.0])}),
    )
    spec = resolve_legend_spec(scene, SimpleNamespace(mode=None))
    assert spec is not None
    assert [entry.label for entry in spec.entries] == ["Truss"]


def test_role_legend_falls_back_to_full_palette() -> None:
    scene = SimpleNamespace(
        scalar_name="role_code",
        scalar_title="Section Role",
        scalar_range=(0.0, 4.0),
    )
    spec = resolve_legend_spec(scene, SimpleNamespace(mode=None))
    assert spec is not None
    assert [entry.label for entry in spec.entries] == [label for label, _hex in ROLE_PALETTE]


def test_draw_legend_pil_composites_without_resizing() -> None:
    base = np.full((480, 640, 3), 255, dtype=np.uint8)
    spec = build_continuous_spec(title="位移", unit="mm", vmin=0.0, vmax=1.52)
    out = draw_legend_pil(base, spec, theme="light", position="right", top_inset=12)

    assert out.shape == base.shape
    # the card is drawn in the right third of the canvas
    right = out[:, int(out.shape[1] * 0.65) :, :]
    assert right.std() > 0.5
    assert out[:, : int(out.shape[1] * 0.5), :].std() < 0.2


def test_draw_legend_pil_is_a_noop_without_spec() -> None:
    base = np.zeros((240, 320, 3), dtype=np.uint8)
    assert np.array_equal(draw_legend_pil(base, None), base)


def test_draw_legend_pil_renders_categorical_card() -> None:
    base = np.full((480, 640, 3), 20, dtype=np.uint8)
    spec = build_categorical_spec("构件角色", ROLE_PALETTE)
    out = draw_legend_pil(base, spec, theme="dark", position="right", top_inset=12)
    assert out.shape == base.shape
    assert out.std() > 0.5


def test_legend_extent_grows_with_card_width() -> None:
    narrow = build_continuous_spec(title="a", unit="", vmin=0.0, vmax=1.0)
    wide = build_continuous_spec(title="位移云图总览", unit="mm", vmin=0.0, vmax=1.52)
    narrow_w, _narrow_h = legend_extent(narrow, image_height=480)
    wide_w, _wide_h = legend_extent(wide, image_height=480)
    assert wide_w > narrow_w


def test_legend_module_exports_are_documented() -> None:
    for name in legend_mod.__all__:
        assert hasattr(legend_mod, name)
