"""Standardized Chinese GB and parametric structural section parser and properties (SI: m)."""

from __future__ import annotations

import math
import re

from structai.usm.schema import Section

_TAPERED_H_RE = re.compile(
    r"^(?:TH|H[WMN]?|I)[_\-]?\(?(\d+(?:\.\d+)?)[~\-](\d+(?:\.\d+)?)\)?[xX×](\d+(?:\.\d+)?)[xX×](\d+(?:\.\d+)?)[xX×](\d+(?:\.\d+)?)$",
    re.IGNORECASE,
)
_TAPERED_RECT_RE = re.compile(
    r"^(?:TB|TRECT|RECT|BEAM)[_\-]?(\d+(?:\.\d+)?)[xX×]\(?(\d+(?:\.\d+)?)[~\-](\d+(?:\.\d+)?)\)?$",
    re.IGNORECASE,
)
_H_SECTION_RE = re.compile(
    r"^(?:H[WMN]?|I)[_\-]?(\d+(?:\.\d+)?)[xX×](\d+(?:\.\d+)?)[xX×](\d+(?:\.\d+)?)[xX×](\d+(?:\.\d+)?)$",
    re.IGNORECASE,
)
_PIPE_RE = re.compile(
    r"^(?:PIPE|CHS|P|D)[_\-]?(\d+(?:\.\d+)?)[xX×](\d+(?:\.\d+)?)$",
    re.IGNORECASE,
)
_BOX4_RE = re.compile(
    r"^(?:BOX|RHS|SHS|B)[_\-]?(\d+(?:\.\d+)?)[xX×](\d+(?:\.\d+)?)[xX×](\d+(?:\.\d+)?)[xX×](\d+(?:\.\d+)?)$",
    re.IGNORECASE,
)
_BOX3_RE = re.compile(
    r"^(?:BOX|RHS|SHS|B)[_\-]?(\d+(?:\.\d+)?)[xX×](\d+(?:\.\d+)?)[xX×](\d+(?:\.\d+)?)$",
    re.IGNORECASE,
)
_SLAB_RE = re.compile(r"^SLAB[_\-]?(\d+(?:\.\d+)?)$", re.IGNORECASE)
_WALL_RE = re.compile(r"^WALL[_\-]?(\d+(?:\.\d+)?)$", re.IGNORECASE)
_RECT_RE = re.compile(
    r"^(?:(?:COL|COLUMN|BEAM|RECT)[_\-]?)?(\d+(?:\.\d+)?)[xX×](\d+(?:\.\d+)?)$",
    re.IGNORECASE,
)


def parse_section(section_id: str, material_id: str) -> Section:
    """Parse a section specification string into a USM Section with dimensions in meters.

    Mirrors ``StructAI.Core.SectionCatalog.ParseSection`` identically.
    """
    if not section_id or not section_id.strip():
        raise ValueError(f"Unsupported or unrecognized section specification: '{section_id}'.")

    trimmed = section_id.strip()

    if match := _TAPERED_H_RE.match(trimmed):
        raw_hi = float(match.group(1))
        raw_hj = float(match.group(2))
        scale = 0.001 if max(raw_hi, raw_hj) > 10.0 else 1.0
        return Section(
            id=trimmed,
            shape="tapered",
            dims={
                "h_i": raw_hi * scale,
                "h_j": raw_hj * scale,
                "bf": float(match.group(3)) * scale,
                "tw": float(match.group(4)) * scale,
                "tf": float(match.group(5)) * scale,
                "ei33_var": 3.0,
                "ei22_var": 1.0,
            },
            material_id=material_id,
        )

    if match := _TAPERED_RECT_RE.match(trimmed):
        raw_b = float(match.group(1))
        raw_hi = float(match.group(2))
        raw_hj = float(match.group(3))
        scale = 0.001 if max(raw_b, raw_hi, raw_hj) > 10.0 else 1.0
        return Section(
            id=trimmed,
            shape="tapered",
            dims={
                "b": raw_b * scale,
                "h_i": raw_hi * scale,
                "h_j": raw_hj * scale,
                "ei33_var": 3.0,
                "ei22_var": 1.0,
            },
            material_id=material_id,
        )

    if match := _H_SECTION_RE.match(trimmed):
        raw_h = float(match.group(1))
        scale = 0.001 if raw_h > 10.0 else 1.0
        return Section(
            id=trimmed,
            shape="i_section",
            dims={
                "h": raw_h * scale,
                "bf": float(match.group(2)) * scale,
                "tw": float(match.group(3)) * scale,
                "tf": float(match.group(4)) * scale,
            },
            material_id=material_id,
        )

    if match := _PIPE_RE.match(trimmed):
        raw_od = float(match.group(1))
        scale = 0.001 if raw_od > 10.0 else 1.0
        return Section(
            id=trimmed,
            shape="pipe",
            dims={
                "od": raw_od * scale,
                "tw": float(match.group(2)) * scale,
            },
            material_id=material_id,
        )

    if match := _BOX4_RE.match(trimmed):
        raw_h = float(match.group(1))
        scale = 0.001 if raw_h > 10.0 else 1.0
        return Section(
            id=trimmed,
            shape="box",
            dims={
                "h": raw_h * scale,
                "b": float(match.group(2)) * scale,
                "tw": float(match.group(3)) * scale,
                "tf": float(match.group(4)) * scale,
            },
            material_id=material_id,
        )

    if match := _BOX3_RE.match(trimmed):
        raw_h = float(match.group(1))
        scale = 0.001 if raw_h > 10.0 else 1.0
        t = float(match.group(3)) * scale
        return Section(
            id=trimmed,
            shape="box",
            dims={
                "h": raw_h * scale,
                "b": float(match.group(2)) * scale,
                "tf": t,
                "tw": t,
            },
            material_id=material_id,
        )

    if match := _SLAB_RE.match(trimmed):
        raw_t = float(match.group(1))
        t = raw_t * 0.001 if raw_t > 5.0 else raw_t
        return Section(
            id=trimmed,
            shape="slab",
            dims={"thickness": t},
            material_id=material_id,
        )

    if match := _WALL_RE.match(trimmed):
        raw_t = float(match.group(1))
        t = raw_t * 0.001 if raw_t > 5.0 else raw_t
        return Section(
            id=trimmed,
            shape="wall",
            dims={"thickness": t},
            material_id=material_id,
        )

    if match := _RECT_RE.match(trimmed):
        raw_b = float(match.group(1))
        raw_h = float(match.group(2))
        scale = 0.001 if max(raw_b, raw_h) > 10.0 else 1.0
        return Section(
            id=trimmed,
            shape="rect",
            dims={
                "b": raw_b * scale,
                "h": raw_h * scale,
            },
            material_id=material_id,
        )

    raise ValueError(f"Unsupported or unrecognized section specification: '{section_id}'.")


def section_area_m2(section: Section) -> float:
    """Compute cross-sectional area in m^2 matching ``SectionCatalog.ComputeAreaM2``."""
    shape = section.shape.strip().lower()
    dims = section.dims

    if shape == "rect":
        h = float(dims["h"] if "h" in dims else dims.get("t3", 0.0))
        b = float(dims["b"] if "b" in dims else dims.get("t2", 0.0))
        return b * h

    if shape == "i_section":
        h = float(dims.get("h", 0.0))
        bf = float(dims.get("bf", 0.0))
        tf = float(dims.get("tf", 0.0))
        tw = float(dims.get("tw", 0.0))
        bfb = float(dims.get("bfb", bf))
        tfb = float(dims.get("tfb", tf))
        web_h = max(0.0, h - tf - tfb)
        return bf * tf + bfb * tfb + web_h * tw

    if shape == "pipe":
        od = float(dims.get("od", dims.get("d", 0.0)))
        tw = float(dims.get("tw", dims.get("t", 0.0)))
        inner_d = max(0.0, od - 2.0 * tw)
        return math.pi * 0.25 * (od * od - inner_d * inner_d)

    if shape == "box":
        h = float(dims.get("h", 0.0))
        b = float(dims.get("b", 0.0))
        tf = float(dims.get("tf", 0.0))
        tw = float(dims.get("tw", tf))
        inner_w = max(0.0, b - 2.0 * tw)
        inner_h = max(0.0, h - 2.0 * tf)
        return b * h - inner_w * inner_h

    if shape == "tapered":
        h_i = float(dims.get("h_i", dims.get("h", 0.0)))
        h_j = float(dims.get("h_j", h_i))
        h_mid = 0.5 * (h_i + h_j)
        tf = float(dims.get("tf", 0.0))
        tw = float(dims.get("tw", 0.0))
        if tf > 0.0 and tw > 0.0:
            bf_i = float(dims.get("bf_i", dims.get("bf", dims.get("b", 0.0))))
            bf_j = float(dims.get("bf_j", bf_i))
            bf_mid = 0.5 * (bf_i + bf_j)
            bfb = float(dims.get("bfb", bf_mid))
            tfb = float(dims.get("tfb", tf))
            web_h = max(0.0, h_mid - tf - tfb)
            return bf_mid * tf + bfb * tfb + web_h * tw
        b_i = float(dims.get("b_i", dims.get("b", dims.get("bf", 0.0))))
        b_j = float(dims.get("b_j", b_i))
        return 0.5 * (b_i + b_j) * h_mid

    if shape in ("slab", "wall", "user"):
        return float(dims.get("area", 0.0))

    raise ValueError(f"Cannot compute cross-sectional area for shape '{section.shape}'.")


def section_inertias_m4(section: Section) -> tuple[float, float]:
    """Return ``(I3, I2)`` second moments of area in m^4 in CSI local axes.

    ``I3`` is bending inertia about the local 3-axis (depth ``h`` along local 2-axis),
    and ``I2`` is bending inertia about the local 2-axis (width ``b`` along local 3-axis).
    """
    shape = section.shape.strip().lower()
    dims = section.dims

    if shape == "rect":
        h = float(dims["h"] if "h" in dims else dims.get("t3", 0.0))
        b = float(dims["b"] if "b" in dims else dims.get("t2", 0.0))
        i3 = b * (h**3) / 12.0
        i2 = h * (b**3) / 12.0
        return i3, i2

    if shape == "i_section":
        h = float(dims.get("h", 0.0))
        bf = float(dims.get("bf", 0.0))
        tf = float(dims.get("tf", 0.0))
        tw = float(dims.get("tw", 0.0))
        bfb = float(dims.get("bfb", bf))
        tfb = float(dims.get("tfb", tf))
        web_h = max(0.0, h - tf - tfb)

        area_bot = bfb * tfb
        area_web = web_h * tw
        area_top = bf * tf
        total_area = area_bot + area_web + area_top
        if total_area <= 0.0:
            return 0.0, 0.0

        y_bot = tfb * 0.5
        y_web = tfb + web_h * 0.5
        y_top = h - tf * 0.5
        y_c = (area_bot * y_bot + area_web * y_web + area_top * y_top) / total_area

        i3 = (
            (bfb * (tfb**3) / 12.0 + area_bot * (y_bot - y_c) ** 2)
            + (tw * (web_h**3) / 12.0 + area_web * (y_web - y_c) ** 2)
            + (bf * (tf**3) / 12.0 + area_top * (y_top - y_c) ** 2)
        )
        i2 = (tf * (bf**3) + tfb * (bfb**3) + web_h * (tw**3)) / 12.0
        return i3, i2

    if shape == "pipe":
        od = float(dims.get("od", dims.get("d", 0.0)))
        tw = float(dims.get("tw", dims.get("t", 0.0)))
        inner_d = max(0.0, od - 2.0 * tw)
        inertia = math.pi / 64.0 * (od**4 - inner_d**4)
        return inertia, inertia

    if shape == "box":
        h = float(dims.get("h", 0.0))
        b = float(dims.get("b", 0.0))
        tf = float(dims.get("tf", 0.0))
        tw = float(dims.get("tw", tf))
        b_in = max(0.0, b - 2.0 * tw)
        h_in = max(0.0, h - 2.0 * tf)
        i3 = (b * (h**3) - b_in * (h_in**3)) / 12.0
        i2 = (h * (b**3) - h_in * (b_in**3)) / 12.0
        return i3, i2

    if shape == "tapered":
        h_i = float(dims.get("h_i", dims.get("h", 0.0)))
        h_j = float(dims.get("h_j", h_i))
        h_mid = 0.5 * (h_i + h_j)
        tf = float(dims.get("tf", 0.0))
        tw = float(dims.get("tw", 0.0))
        if tf > 0.0 and tw > 0.0:
            bf_i = float(dims.get("bf_i", dims.get("bf", dims.get("b", 0.0))))
            bf_j = float(dims.get("bf_j", bf_i))
            bf_mid = 0.5 * (bf_i + bf_j)
            bfb = float(dims.get("bfb", bf_mid))
            tfb = float(dims.get("tfb", tf))
            mid_sec = Section(
                id=section.id,
                shape="i_section",
                dims={"h": h_mid, "bf": bf_mid, "tf": tf, "tw": tw, "bfb": bfb, "tfb": tfb},
                material_id=section.material_id,
            )
            return section_inertias_m4(mid_sec)
        b_i = float(dims.get("b_i", dims.get("b", dims.get("bf", 0.0))))
        b_j = float(dims.get("b_j", b_i))
        b_mid = 0.5 * (b_i + b_j)
        return b_mid * (h_mid**3) / 12.0, h_mid * (b_mid**3) / 12.0

    raise ValueError(f"Cannot compute bending inertias for shape '{section.shape}'.")
