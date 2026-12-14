"""Compatibility shim re-exporting ``EditActionsMixin`` from ``structai.viewer.actions``."""

from __future__ import annotations

from structai.usm.naming import area_section_label
from structai.viewer.actions import EditActionsMixin

__all__ = ["EditActionsMixin", "area_section_label"]
