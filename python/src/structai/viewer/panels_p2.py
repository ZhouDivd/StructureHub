"""Compatibility shim re-exporting viewer dialogs and P2 engineering panels."""

from __future__ import annotations

from structai.usm.naming import area_section_label
from structai.viewer.dialogs.replace_section_dialog import ReplaceSectionDialog
from structai.viewer.widgets.model_tree_panel import _AREA_ROLES, _ROLE_ZH, ModelTreePanel
from structai.viewer.widgets.plan_elevation_panel import PlanElevationPanel
from structai.viewer.widgets.results_table_panel import ResultsTablePanel, _NumericTableItem

__all__ = [
    "ModelTreePanel",
    "PlanElevationPanel",
    "ReplaceSectionDialog",
    "ResultsTablePanel",
    "_AREA_ROLES",
    "_NumericTableItem",
    "_ROLE_ZH",
    "area_section_label",
]
