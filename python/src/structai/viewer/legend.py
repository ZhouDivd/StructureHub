"""Engineering colour legend: spec computation plus Pillow/Qt renderers.

The legend replaces VTK's ``vtkScalarBarActor`` so the exported figures and the
interactive workbench share one typography/formatting source:

* continuous scales use a smooth colour ramp (ParaView / VisIt behaviour) that is
  sampled from the *same* lookup table the actors use, so legend colours cannot
  drift from the surface colours;
* band values are labelled with three significant digits and an adaptive
  fixed/scientific switch (Abaqus / ANSYS style), endpoints emphasised;
* diverging quantities (internal forces) are forced to a symmetric range so zero
  stays at the neutral midpoint of the ramp;
* a ``threshold`` marker (e.g. D/C = 1.0) is drawn as a dashed rule;
* role legends are categorical (column / beam / brace / truss / other).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Sequence

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

_CJK_FONT_CANDIDATES: tuple[tuple[bool, tuple[str, ...]], ...] = (
    (
        True,
        (
            r"C:\Windows\Fonts\msyhbd.ttc",
            r"C:\Windows\Fonts\msyhl.ttc",
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
            "/System/Library/Fonts/PingFang.ttc",
        ),
    ),
    (
        False,
        (
            r"C:\Windows\Fonts\msyh.ttc",
            r"C:\Windows\Fonts\simhei.ttf",
            r"C:\Windows\Fonts\Deng.ttf",
            r"C:\Windows\Fonts\simsun.ttc",
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
            "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
            "/System/Library/Fonts/PingFang.ttc",
        ),
    ),
)

LEGEND_THEMES: dict[str, dict[str, tuple[int, int, int, int]]] = {
    "light": {
        "surface": (252, 253, 255, 244),
        "border": (203, 213, 225, 255),
        "ink": (15, 23, 42, 255),
        "muted": (100, 116, 139, 255),
        "shadow": (15, 23, 42, 34),
        "accent": (220, 38, 38, 255),
        "ramp_edge": (148, 163, 184, 255),
    },
    "dark": {
        "surface": (17, 24, 39, 238),
        "border": (51, 65, 85, 255),
        "ink": (226, 232, 240, 255),
        "muted": (148, 163, 184, 255),
        "shadow": (0, 0, 0, 96),
        "accent": (248, 113, 113, 255),
        "ramp_edge": (71, 85, 105, 255),
    },
}

# Categorical palette for ``role_code`` models (distinct, colour-blind friendly).
ROLE_PALETTE: tuple[tuple[str, str], ...] = (
    ("Column", "#2563eb"),
    ("Beam", "#f59e0b"),
    ("Brace", "#10b981"),
    ("Truss", "#8b5cf6"),
    ("Other", "#94a3b8"),
)
ROLE_CODE_BY_SLUG: dict[str, int] = {
    "column": 0,
    "beam": 1,
    "brace": 2,
    "truss": 3,
    "other": 4,
}

# English display names keyed by scalar name for international engineering reports.
SCALAR_DISPLAY: dict[str, tuple[str, str]] = {
    "disp_mm": ("Displacement", "mm"),
    "dc_ratio": ("D/C Ratio", ""),
    "mode_amp": ("Mode Amp", ""),
    "role_code": ("Member Role", ""),
}
FORCE_DISPLAY: dict[str, tuple[str, str]] = {
    "P": ("P", "kN"),
    "V2": ("V2", "kN"),
    "V3": ("V3", "kN"),
    "T": ("T", "kN·m"),
    "M2": ("M2", "kN·m"),
    "M3": ("M3", "kN·m"),
}
DIVERGING_SCALARS: frozenset[str] = frozenset({"p", "v2", "v3", "t", "m2", "m3", "force", "force_value"})

# Sequential D/C ramp: green (safe) -> amber -> red (over limit).
UTILIZATION_CMAP: tuple[str, ...] = ("#15803d", "#65a30d", "#facc15", "#f97316", "#dc2626")


@dataclass(frozen=True, slots=True)
class LegendEntry:
    """One row of a categorical legend."""

    label: str
    color: tuple[int, int, int]


@dataclass(frozen=True, slots=True)
class LegendTick:
    """A labelled position on a continuous ramp."""

    value: float
    label: str
    fraction: float
    emphasis: bool = False


@dataclass(frozen=True, slots=True)
class LegendSpec:
    """Everything needed to draw one legend, independent of the renderer."""

    title: str = ""
    unit: str = ""
    vmin: float = 0.0
    vmax: float = 0.0
    cmap: Any = "turbo"
    ticks: tuple[LegendTick, ...] = ()
    entries: tuple[LegendEntry, ...] = ()
    diverging: bool = False
    threshold: float | None = None
    threshold_label: str = ""

    @property
    def is_categorical(self) -> bool:
        return bool(self.entries)

    @property
    def span(self) -> float:
        return float(self.vmax - self.vmin)


# --------------------------------------------------------------------------- #
# value formatting
# --------------------------------------------------------------------------- #


def format_tick(value: float, span: float) -> str:
    """Format a legend tick with three significant digits (engineering style)."""
    value = float(value)
    if not math.isfinite(value):
        return "-"
    if value == 0.0:
        return "0"
    magnitude = abs(value)
    if magnitude >= 1e5 or magnitude < 1e-3:
        mantissa, exponent = f"{value:.2e}".split("e")
        return f"{mantissa}e{int(exponent)}"
    digits = max(0, 3 - (math.floor(math.log10(magnitude)) + 1))
    text = f"{value:.{digits}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def symmetric_range(vmin: float, vmax: float) -> tuple[float, float]:
    """Expand an asymmetric range to a zero-centred one (diverging scales)."""
    lo, hi = float(vmin), float(vmax)
    if not (math.isfinite(lo) and math.isfinite(hi)):
        return lo, hi
    peak = max(abs(lo), abs(hi), 1e-9)
    return (-peak, peak)


# --------------------------------------------------------------------------- #
# colour sampling
# --------------------------------------------------------------------------- #


def _hex_to_rgb(hex_colour: str) -> tuple[float, float, float]:
    text = hex_colour.lstrip("#")
    if len(text) == 3:
        text = "".join(ch * 2 for ch in text)
    return (int(text[0:2], 16) / 255.0, int(text[2:4], 16) / 255.0, int(text[4:6], 16) / 255.0)


def build_colormap(cmap: str | Sequence[str]) -> Any:
    """Return a PyVista-compatible colormap for a name or a list of hex stops.

    A bare colour list handed to PyVista collapses to a handful of hard steps, so
    lists are turned into a proper interpolated matplotlib colormap. The *same*
    object drives the actors and the legend ramp, which keeps them in sync.
    """
    if isinstance(cmap, str) or callable(cmap):
        return cmap
    from matplotlib.colors import LinearSegmentedColormap

    stops = list(cmap)
    if len(stops) == 1:
        stops = stops * 2
    return LinearSegmentedColormap.from_list("structai_ramp", stops, N=256)


def role_colormap() -> Any:
    """Categorical colormap for ``role_code`` surfaces (matches ``ROLE_PALETTE``)."""
    from matplotlib.colors import ListedColormap

    return ListedColormap([hex_val for _label, hex_val in ROLE_PALETTE], name="structai_roles")


def utilization_colormap() -> Any:
    """Green-to-red ramp for demand/capacity ratios."""
    from matplotlib.colors import LinearSegmentedColormap

    return LinearSegmentedColormap.from_list("structai_utilization", list(UTILIZATION_CMAP), N=256)


def sample_colormap(cmap: str | Sequence[str] | Any, n: int = 32) -> list[tuple[int, int, int]]:
    """Sample ``n`` colours along a colormap name, hex stop list, or colormap object."""
    count = max(2, int(n))
    resolved = build_colormap(cmap)
    if isinstance(resolved, str):
        from pyvista import LookupTable

        lut = LookupTable(n_values=count, cmap=resolved)
        lut.scalar_range = (0.0, 1.0)
        colours = []
        for i in range(count):
            red, green, blue, _alpha = lut.GetTableValue(i)
            colours.append((round(red * 255), round(green * 255), round(blue * 255)))
        return colours

    positions = np.linspace(0.0, 1.0, count)
    rgba = np.asarray(resolved(positions))
    return [(round(r * 255), round(g * 255), round(b * 255)) for r, g, b, *_ in rgba]


# --------------------------------------------------------------------------- #
# spec builders
# --------------------------------------------------------------------------- #


def _continuous_ticks(vmin: float, vmax: float, *, diverging: bool) -> tuple[LegendTick, ...]:
    span = float(vmax - vmin)
    if diverging:
        fractions = (0.0, 0.25, 0.5, 0.75, 1.0)
    else:
        fractions = (0.0, 0.2, 0.4, 0.6, 0.8, 1.0)
    ticks = []
    for frac in fractions:
        value = vmin + span * frac
        if abs(value) < 1e-12 * max(abs(vmin), abs(vmax), 1.0):
            value = 0.0
        ticks.append(
            LegendTick(
                value=value,
                label=format_tick(value, span),
                fraction=frac,
                emphasis=frac in (0.0, 1.0),
            )
        )
    return tuple(ticks)


def build_continuous_spec(
    *,
    title: str,
    unit: str,
    vmin: float,
    vmax: float,
    cmap: str | Sequence[str] = "turbo",
    diverging: bool = False,
    threshold: float | None = None,
    threshold_label: str = "",
) -> LegendSpec:
    """Build a legend spec for a continuous scalar, normalising degenerate ranges."""
    lo, hi = float(vmin), float(vmax)
    if not (math.isfinite(lo) and math.isfinite(hi)):
        lo, hi = 0.0, 1.0
    if diverging:
        lo, hi = symmetric_range(lo, hi)
    if hi <= lo:
        hi = lo + max(abs(lo) * 1e-3, 1e-6)
    return LegendSpec(
        title=title,
        unit=unit,
        vmin=lo,
        vmax=hi,
        cmap=cmap,
        ticks=_continuous_ticks(lo, hi, diverging=diverging),
        diverging=diverging,
        threshold=threshold,
        threshold_label=threshold_label,
    )


def build_categorical_spec(title: str, entries: Iterable[tuple[str, str]]) -> LegendSpec:
    """Build a categorical legend from ``(label, hex colour)`` pairs."""
    rows = []
    for label, hex_colour in entries:
        text = hex_colour.lstrip("#")
        rows.append(
            LegendEntry(
                label=label,
                color=(int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16)),
            )
        )
    return LegendSpec(title=title, entries=tuple(rows))


_ROLE_SCENE_DATASETS: tuple[str, ...] = ("member_solids", "member_lines", "area_surface", "ghost_lines")


def present_role_codes(scene: Any) -> set[int] | None:
    """Role codes that actually appear in the built scene (``None`` if unknown).

    Keeping the categorical legend to the roles that are really drawn avoids
    listing empty rows (a pure truss grid should not advertise columns and beams).
    """
    codes: set[int] = set()
    found = False
    for attr in _ROLE_SCENE_DATASETS:
        dataset = getattr(scene, attr, None)
        if dataset is None:
            continue
        for container_name in ("cell_data", "point_data"):
            container = getattr(dataset, container_name, None)
            if container is None or "role_code" not in container:
                continue
            values = np.asarray(container["role_code"])
            if values.size == 0:
                continue
            found = True
            for value in np.unique(values):
                as_float = float(value)
                if math.isfinite(as_float):
                    codes.add(int(round(as_float)))
    return codes if found else None


def _split_title_unit(raw: str) -> tuple[str, str]:
    """Split ``"M3 (kN*m)"`` into ``("M3", "kN·m")``."""
    text = (raw or "").strip()
    if text.endswith(")") and "(" in text:
        name, _, unit = text.rpartition("(")
        unit = unit[:-1].strip().replace("*", "·")
        return name.strip(), unit
    return text, ""


def resolve_legend_spec(scene: Any, options: Any = None) -> LegendSpec | None:
    """Derive the legend spec for a built scene (``SceneBuildResult``)."""
    scalar_name = str(getattr(scene, "scalar_name", "") or "")
    raw_title = str(getattr(scene, "scalar_title", "") or "")
    scalar_range = getattr(scene, "scalar_range", (0.0, 0.0)) or (0.0, 0.0)
    mode = getattr(options, "mode", None)
    mode_value = getattr(mode, "value", mode)

    if scalar_name == "role_code":
        present = present_role_codes(scene)
        entries = [
            (label, hex_value)
            for index, (label, hex_value) in enumerate(ROLE_PALETTE)
            if not present or index in present
        ]
        return build_categorical_spec("Member Role", entries or ROLE_PALETTE)

    cat_entries = getattr(scene, "categorical_entries", None)
    if cat_entries:
        return build_categorical_spec(raw_title or "Category", cat_entries)

    if scalar_name in SCALAR_DISPLAY:
        title, unit = SCALAR_DISPLAY[scalar_name]
    elif scalar_name == "force_value":
        name, unit = _split_title_unit(raw_title)
        title, unit = FORCE_DISPLAY.get(name.upper(), (name or "Force", unit or ""))
    else:
        title, unit = _split_title_unit(raw_title)

    if scalar_name == "mode_amp":
        try:
            index = int(getattr(options, "modal_index", 1))
        except (TypeError, ValueError):
            index = 1
        title = f"Mode {index}"

    lo, hi = float(scalar_range[0]), float(scalar_range[1])
    if not (math.isfinite(lo) and math.isfinite(hi)):
        return None

    diverging = scalar_name.lower() in DIVERGING_SCALARS or mode_value == "force_diagram"
    cmap: Any = "coolwarm" if diverging else "turbo"
    threshold = None
    threshold_label = ""
    if scalar_name == "dc_ratio":
        cmap = utilization_colormap()
        threshold, threshold_label = 1.0, "Limit"

    cmap_override = str(getattr(options, "cmap_override", "") or "").strip()
    if cmap_override:
        cmap = cmap_override
    if getattr(options, "cmap_reverse", False):
        if isinstance(cmap, str):
            cmap = cmap[:-2] if cmap.endswith("_r") else f"{cmap}_r"
        elif hasattr(cmap, "reversed"):
            cmap = cmap.reversed()

    clim_locked = bool(getattr(options, "clim_locked", False))
    if clim_locked:
        c_lo = float(getattr(options, "clim_min", 0.0))
        c_hi = float(getattr(options, "clim_max", 1.0))
        if math.isfinite(c_lo) and math.isfinite(c_hi) and c_hi > c_lo:
            lo, hi = c_lo, c_hi
        else:
            clim_locked = False

    return build_continuous_spec(
        title=title,
        unit=unit,
        vmin=lo,
        vmax=hi,
        cmap=cmap,
        diverging=diverging and not clim_locked,
        threshold=threshold,
        threshold_label=threshold_label,
    )


# --------------------------------------------------------------------------- #
# Pillow renderer
# --------------------------------------------------------------------------- #


def _find_font(bold: bool) -> Path | None:
    for is_bold, candidates in _CJK_FONT_CANDIDATES:
        if is_bold != bold:
            continue
        for raw in candidates:
            candidate = Path(raw)
            if candidate.is_file():
                return candidate
    return None


def _load_font(bold: bool, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    path = _find_font(bold)
    if path is not None:
        try:
            return ImageFont.truetype(str(path), size=max(6, int(size)))
        except OSError:
            pass
    return ImageFont.load_default()


@dataclass(slots=True)
class LegendLayout:
    """Pixel geometry of a legend card, exposed for tests and Qt reuse."""

    x: int
    y: int
    width: int
    height: int
    pad: int
    bar_x: int
    bar_y: int
    bar_width: int
    bar_height: int
    title_y: int
    scale: float


def legend_layout(
    spec: LegendSpec,
    *,
    image_size: tuple[int, int],
    theme: str = "light",
    position: str = "right",
    margin: int = 0,
    top_inset: int = 12,
    bottom_inset: int = 12,
    max_height: int | None = None,
    scale: float | None = None,
) -> tuple[LegendLayout, dict[str, Any]]:
    """Compute card geometry; returns ``(layout, fonts)``."""
    width, height = int(image_size[0]), int(image_size[1])
    if scale is None:
        scale = max(0.8, min(1.5, height / 900.0))
    px = lambda value: int(round(value * scale))  # noqa: E731

    f_title = _load_font(True, px(18))
    f_unit = _load_font(False, px(12))
    f_label = _load_font(False, px(14))
    f_label_bold = _load_font(True, px(14))
    fonts = {
        "title": f_title,
        "unit": f_unit,
        "label": f_label,
        "label_bold": f_label_bold,
    }

    probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    if spec.is_categorical:
        label_width = max(
            (probe.textlength(entry.label, font=f_label) for entry in spec.entries), default=0
        )
    else:
        label_width = max(
            (
                probe.textlength(tick.label, font=(f_label_bold if tick.emphasis else f_label))
                for tick in spec.ticks
            ),
            default=0,
        )

    title_parts = title_width_parts(spec, fonts, probe)
    pad = px(20)
    bar_width = px(26)
    gap = px(14)
    tick_len = px(7)
    title_block = px(26) + px(13)

    available = height - top_inset - bottom_inset - px(16)
    if max_height is not None:
        available = min(available, int(max_height))
    bar_height = int(min(px(400), max(px(150), available * 0.62)))
    bar_height = int(min(bar_height, available - title_block - pad * 2))

    if spec.is_categorical:
        swatch = px(17)
        row_gap = px(13)
        content_height = len(spec.entries) * swatch + (len(spec.entries) - 1) * row_gap
        content_height = max(content_height, px(40))
    else:
        content_height = bar_height

    panel_width = int(max(pad * 2 + bar_width + gap + tick_len + label_width, title_parts[0] + pad * 2))
    panel_height = int(pad * 2 + title_block + content_height)

    if position in ("right", "top-right", "bottom-right"):
        x0 = width - px(30) - panel_width
    elif position in ("left", "top-left", "bottom-left"):
        x0 = margin + px(30)
    else:
        x0 = int((width - panel_width) / 2)

    if position in ("top-right", "top-left"):
        y0 = top_inset
    elif position in ("bottom-right", "bottom-left"):
        y0 = height - bottom_inset - panel_height
    else:
        free = height - top_inset - bottom_inset
        y0 = top_inset + max(0, int((free - panel_height) / 2))

    layout = LegendLayout(
        x=int(x0),
        y=int(y0),
        width=panel_width,
        height=panel_height,
        pad=pad,
        bar_x=int(x0) + pad,
        bar_y=int(y0) + pad + title_block,
        bar_width=bar_width,
        bar_height=bar_height if not spec.is_categorical else content_height,
        title_y=int(y0) + pad,
        scale=scale,
    )
    return layout, fonts


def title_width_parts(
    spec: LegendSpec,
    fonts: dict[str, Any],
    probe: ImageDraw.ImageDraw,
) -> tuple[int, list[tuple[str, Any]]]:
    """Return ``(total_width, parts)`` for the with-unit title layout."""
    if spec.unit:
        parts = [(spec.title, fonts["title"]), (f"  ({spec.unit})", fonts["unit"])]
    else:
        parts = [(spec.title, fonts["title"])]
    total = sum(probe.textlength(text, font=font) for text, font in parts)
    return int(total), parts


def legend_extent(
    spec: LegendSpec,
    *,
    image_height: int,
    theme: str = "light",
    scale: float | None = None,
) -> tuple[int, int]:
    """Return ``(width, height)`` of the legend card for a given image height."""
    layout, _fonts = legend_layout(
        spec,
        image_size=(10_000, int(image_height)),
        theme=theme,
        position="right",
        scale=scale,
    )
    return layout.width, layout.height


def draw_legend_pil(
    image: np.ndarray,
    spec: LegendSpec | None,
    *,
    theme: str = "light",
    position: str = "right",
    top_inset: int = 12,
    bottom_inset: int = 12,
    max_height: int | None = None,
) -> np.ndarray:
    """Composite the legend card onto an RGB/RGBA image array."""
    if spec is None or not (spec.entries or spec.ticks):
        return np.asarray(image)

    arr = np.asarray(image)
    has_alpha = arr.ndim == 3 and arr.shape[2] == 4
    img = Image.fromarray(arr, mode="RGBA" if has_alpha else "RGB").convert("RGBA")
    colours = LEGEND_THEMES.get(theme, LEGEND_THEMES["light"])
    layout, fonts = legend_layout(
        spec,
        image_size=img.size,
        theme=theme,
        position=position,
        top_inset=top_inset,
        bottom_inset=bottom_inset,
        max_height=max_height,
    )
    s = layout.scale

    # drop shadow ------------------------------------------------------------
    shadow = Image.new("RGBA", img.size, (0, 0, 0, 0))
    shadow_draw = ImageDraw.Draw(shadow)
    shadow_draw.rounded_rectangle(
        [
            layout.x + int(2 * s),
            layout.y + int(5 * s),
            layout.x + layout.width + int(2 * s),
            layout.y + layout.height + int(5 * s),
        ],
        radius=int(12 * s),
        fill=colours["shadow"],
    )
    img = Image.alpha_composite(img, shadow.filter(ImageFilter.GaussianBlur(int(6 * s))))

    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    d.rounded_rectangle(
        [layout.x, layout.y, layout.x + layout.width, layout.y + layout.height],
        radius=int(12 * s),
        fill=colours["surface"],
        outline=colours["border"],
        width=max(1, int(round(s))),
    )

    _total, parts = title_width_parts(spec, fonts, d)
    title_x = layout.x + int((layout.width - _total) / 2)
    for text, font in parts:
        d.text((title_x, layout.title_y), text, font=font, fill=colours["ink"], anchor="la")
        title_x += int(d.textlength(text, font=font))

    if spec.is_categorical:
        _draw_categorical(d, spec, layout, colours, fonts)
    else:
        _draw_ramp(d, spec, layout, colours, fonts)

    img = Image.alpha_composite(img, layer)
    return np.asarray(img if has_alpha else img.convert("RGB"))


def render_legend_overlay(
    spec: LegendSpec | None,
    size: tuple[int, int],
    *,
    theme: str = "light",
    position: str = "top-right",
    top_inset: int = 12,
    bottom_inset: int = 12,
    max_height: int | None = None,
) -> np.ndarray:
    """Draw only the legend card on a transparent RGBA canvas (GUI overlay use)."""
    width, height = max(1, int(size[0])), max(1, int(size[1]))
    canvas = np.zeros((height, width, 4), dtype=np.uint8)
    return draw_legend_pil(
        canvas,
        spec,
        theme=theme,
        position=position,
        top_inset=top_inset,
        bottom_inset=bottom_inset,
        max_height=max_height,
    )


def _draw_ramp(
    d: ImageDraw.ImageDraw,
    spec: LegendSpec,
    layout: LegendLayout,
    colours: dict[str, tuple[int, int, int, int]],
    fonts: dict[str, Any],
) -> None:
    steps = max(24, int(layout.bar_height) // 3)
    ramp = sample_colormap(spec.cmap, steps)
    slice_h = layout.bar_height / steps
    for i, colour in enumerate(ramp):
        y_bottom = layout.bar_y + layout.bar_height - (i + 1) * slice_h
        d.rectangle(
            [
                layout.bar_x,
                y_bottom - 0.5,
                layout.bar_x + layout.bar_width,
                y_bottom + slice_h + 0.5,
            ],
            fill=(*colour, 255),
        )
    d.rectangle(
        [
            layout.bar_x,
            layout.bar_y,
            layout.bar_x + layout.bar_width,
            layout.bar_y + layout.bar_height,
        ],
        outline=colours["ramp_edge"],
        width=max(1, int(round(layout.scale))),
    )

    label_x = layout.bar_x + layout.bar_width + int(14 * layout.scale)
    threshold_y = None
    threshold_at_edge = False
    if spec.threshold is not None and spec.span > 0:
        frac = (spec.threshold - spec.vmin) / spec.span
        if 0.0 <= frac <= 1.0:
            threshold_y = layout.bar_y + layout.bar_height - frac * layout.bar_height
            threshold_at_edge = frac >= 0.995 or frac <= 0.005
            if not threshold_at_edge:
                d.line(
                    [(layout.bar_x, threshold_y), (layout.bar_x + layout.bar_width, threshold_y)],
                    fill=colours["accent"],
                    width=max(2, int(round(2 * layout.scale))),
                )

    for tick in spec.ticks:
        y = layout.bar_y + layout.bar_height - tick.fraction * layout.bar_height
        d.line(
            [
                layout.bar_x + layout.bar_width,
                y,
                layout.bar_x + layout.bar_width + int(6 * layout.scale),
                y,
            ],
            fill=colours["muted"],
            width=max(1, int(round(layout.scale))),
        )
        near_threshold = (
            threshold_y is not None
            and not threshold_at_edge
            and abs(y - threshold_y) < 14 * layout.scale
        )
        if near_threshold:
            continue
        at_limit = threshold_at_edge and abs(tick.fraction - 1.0) < 1e-6 and spec.threshold_label
        if at_limit:
            d.text(
                (label_x, y),
                f"{tick.label} {spec.threshold_label}",
                font=fonts["label_bold"],
                fill=colours["accent"],
                anchor="lm",
            )
            continue
        font = fonts["label_bold"] if tick.emphasis else fonts["label"]
        ink = colours["ink"] if tick.emphasis else colours["muted"]
        d.text((label_x, y), tick.label, font=font, fill=ink, anchor="lm")

    if threshold_y is not None and spec.threshold_label and not threshold_at_edge:
        d.text(
            (label_x, threshold_y),
            f"{format_tick(spec.threshold, spec.span)} {spec.threshold_label}",
            font=fonts["label_bold"],
            fill=colours["accent"],
            anchor="lm",
        )


def _draw_categorical(
    d: ImageDraw.ImageDraw,
    spec: LegendSpec,
    layout: LegendLayout,
    colours: dict[str, tuple[int, int, int, int]],
    fonts: dict[str, Any],
) -> None:
    swatch_h = int(17 * layout.scale)
    gap = int(13 * layout.scale)
    y = layout.bar_y
    for entry in spec.entries:
        d.rounded_rectangle(
            [
                layout.bar_x,
                y,
                layout.bar_x + swatch_h,
                y + swatch_h,
            ],
            radius=int(3 * layout.scale),
            fill=(*entry.color, 255),
            outline=colours["ramp_edge"],
            width=max(1, int(round(0.6 * layout.scale))),
        )
        d.text(
            (layout.bar_x + swatch_h + int(10 * layout.scale), y + swatch_h / 2),
            entry.label,
            font=fonts["label"],
            fill=colours["ink"],
            anchor="lm",
        )
        y += swatch_h + gap


__all__ = [
    "DIVERGING_SCALARS",
    "LEGEND_THEMES",
    "ROLE_CODE_BY_SLUG",
    "ROLE_PALETTE",
    "SCALAR_DISPLAY",
    "UTILIZATION_CMAP",
    "LegendEntry",
    "LegendLayout",
    "LegendSpec",
    "LegendTick",
    "build_categorical_spec",
    "build_colormap",
    "build_continuous_spec",
    "draw_legend_pil",
    "format_tick",
    "legend_extent",
    "legend_layout",
    "present_role_codes",
    "resolve_legend_spec",
    "render_legend_overlay",
    "role_colormap",
    "sample_colormap",
    "symmetric_range",
    "utilization_colormap",
]
