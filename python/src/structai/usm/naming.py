"""Shared naming and label helpers for USM entities."""

from __future__ import annotations

from typing import Any


def area_section_label(area: Any) -> str:
    """Return the canonical section label for a USM ``Area`` (e.g. ``SLAB_120``, ``WALL_250``)."""
    sec_id = (getattr(area, "section_id", None) or "").strip()
    if sec_id:
        return sec_id
    prefix = (getattr(area, "type", None) or "slab").strip().upper()
    thick_mm = int(round(float(getattr(area, "thickness", 0.0) or 0.0) * 1000.0))
    return f"{prefix}_{thick_mm}"
