"""Compatibility shim re-exporting ``MenusDocksMixin`` from ``structai.viewer.actions``."""

from __future__ import annotations

from structai.viewer.actions import MenusDocksMixin
from structai.viewer.actions.docks_panels import _RAIL_PAGE_ORDER
from structai.viewer.actions.menus_toolbar import _ARCH_DISPLAY_TOGGLES

__all__ = ["MenusDocksMixin", "_ARCH_DISPLAY_TOGGLES", "_RAIL_PAGE_ORDER"]
