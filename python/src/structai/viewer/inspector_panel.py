"""Persistent model/object inspector for the redesigned viewer workbench."""

from __future__ import annotations

import math

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from structai.usm import UsmModel, section_area_m2
from structai.viewer.state import SceneBuildResult


class InspectorPanel(QFrame):
    """296px right inspector with a model-summary empty state and object details."""

    collapseRequested = Signal()

    _METRICS = (
        ("objects", "节点 / 杆件"),
        ("weight", "结构总重"),
        ("drift", "最大层间位移角"),
        ("max_disp", "最大节点位移"),
        ("max_dc", "最大 D/C"),
        ("alerts", "超限 / 预警"),
    )

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("inspectorPanel")
        self.setMinimumWidth(264)
        self.setMaximumWidth(360)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        header = QFrame(self)
        header.setObjectName("inspectorHeader")
        header.setFixedHeight(36)
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(12, 4, 6, 4)
        header_layout.setSpacing(6)
        self.header_title = QLabel("检查器", header)
        self.header_title.setObjectName("inspectorTitle")
        header_layout.addWidget(self.header_title, 1)
        self.collapse_btn = QToolButton(header)
        self.collapse_btn.setObjectName("inspectorCollapseButton")
        self.collapse_btn.setText("›")
        self.collapse_btn.setToolTip("收起检查器 (Alt+3)")
        self.collapse_btn.setAutoRaise(True)
        self.collapse_btn.clicked.connect(self.collapseRequested.emit)
        header_layout.addWidget(self.collapse_btn)
        root.addWidget(header)

        self.stack = QStackedWidget(self)
        root.addWidget(self.stack, 1)

        self.summary_page = QScrollArea(self.stack)
        self.summary_page.setObjectName("inspectorSummaryPage")
        self.summary_page.setWidgetResizable(True)
        self.summary_page.setFrameShape(QFrame.Shape.NoFrame)
        summary = QWidget(self.summary_page)
        summary_layout = QVBoxLayout(summary)
        summary_layout.setContentsMargins(14, 16, 14, 16)
        summary_layout.setSpacing(12)
        self.empty_title = QLabel("模型摘要", summary)
        self.empty_title.setObjectName("inspectorEmptyTitle")
        summary_layout.addWidget(self.empty_title)
        self.empty_hint = QLabel("未选择对象。点击模型中的节点或构件，可在此查看属性与分析指标。", summary)
        self.empty_hint.setObjectName("inspectorEmptyHint")
        self.empty_hint.setWordWrap(True)
        summary_layout.addWidget(self.empty_hint)
        self.project_label = QLabel("未加载模型", summary)
        self.project_label.setObjectName("inspectorProjectName")
        self.project_label.setWordWrap(True)
        summary_layout.addWidget(self.project_label)

        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(8)
        self.summary_labels: dict[str, QLabel] = {}
        for row, (key, title) in enumerate(self._METRICS):
            name = QLabel(title, summary)
            name.setObjectName("inspectorMetricName")
            value = QLabel("-", summary)
            value.setObjectName("inspectorMetricValue")
            value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            grid.addWidget(name, row, 0)
            grid.addWidget(value, row, 1)
            self.summary_labels[key] = value
        summary_layout.addLayout(grid)
        summary_layout.addStretch(1)
        self.summary_page.setWidget(summary)
        self.stack.addWidget(self.summary_page)

        self.details_page = QScrollArea(self.stack)
        self.details_page.setObjectName("inspectorDetailsPage")
        self.details_page.setWidgetResizable(True)
        self.details_page.setFrameShape(QFrame.Shape.NoFrame)
        self.details_host = QWidget(self.details_page)
        self.details_layout = QVBoxLayout(self.details_host)
        self.details_layout.setContentsMargins(0, 0, 0, 0)
        self.details_layout.setSpacing(0)
        self.details_page.setWidget(self.details_host)
        self.stack.addWidget(self.details_page)
        self.details_widget: QWidget | None = None
        self.stack.setCurrentWidget(self.summary_page)

    def set_details_widget(self, widget: QWidget) -> None:
        """Embed the existing pick card without replacing its controls or signals."""
        self.details_widget = widget
        widget.setParent(self.details_host)
        widget.setMinimumWidth(0)
        widget.setMaximumWidth(360)
        self.details_layout.addWidget(widget)
        self.stack.setCurrentWidget(self.summary_page)

    def show_details(self, visible: bool) -> None:
        target = self.details_page if visible and self.details_widget is not None else self.summary_page
        self.stack.setCurrentWidget(target)
        self.header_title.setText("对象属性" if target is self.details_page else "检查器")

    def sync_from_model(
        self,
        model: UsmModel | None,
        scene: SceneBuildResult | None = None,
        code_report: object | None = None,
    ) -> None:
        """Refresh the no-selection model summary."""
        if model is None:
            self.project_label.setText("未加载模型")
            for label in self.summary_labels.values():
                label.setText("-")
            return
        project = str(getattr(model.meta, "project", "") or "未命名模型")
        self.project_label.setText(project)
        self.summary_labels["objects"].setText(f"{len(model.nodes)} / {len(model.members)}")
        self.summary_labels["weight"].setText(f"{self._model_weight_kn(model):,.2f} kN")

        results = model.results
        max_disp = 0.0
        max_drift = 0.0
        ratios: list[float] = []
        if results is not None:
            for disp_map in results.node_displacements.values():
                for disp in disp_map.values():
                    max_disp = max(
                        max_disp,
                        math.sqrt(disp.u1**2 + disp.u2**2 + disp.u3**2) * 1000.0,
                    )
            for drift_rows in results.story_drifts.values():
                max_drift = max((abs(row.drift) for row in drift_rows), default=max_drift)
            ratios = [
                float(item.pmm_ratio)
                for item in (*results.steel_design.values(), *results.concrete_design.values())
            ]
        if code_report is not None:
            checks = (
                *getattr(code_report, "steel_checks", ()),
                *getattr(code_report, "rc_checks", ()),
            )
            ratios = [float(item.governing_ratio) for item in checks]
            summary = getattr(code_report, "global_summary", None)
            drift_checks = getattr(summary, "drift_checks", ()) if summary is not None else ()
            max_drift = max(
                max_drift,
                max((abs(float(item.max_drift)) for item in drift_checks), default=0.0),
            )
        if not max_disp and scene is not None:
            max_disp = scene.max_displacement_mm
        self.summary_labels["max_disp"].setText(f"{max_disp:.3f} mm" if results else "-")
        if max_drift > 0:
            self.summary_labels["drift"].setText(
                f"1 / {round(1.0 / max_drift):,}" if max_drift < 1 else f"{max_drift:.4g}"
            )
        else:
            self.summary_labels["drift"].setText("-")
        max_dc = max(ratios, default=0.0)
        self.summary_labels["max_dc"].setText(f"{max_dc:.3f}" if ratios else "-")
        exceeded = sum(value > 1.0 for value in ratios)
        warnings = sum(0.8 < value <= 1.0 for value in ratios)
        self.summary_labels["alerts"].setText(
            f"{exceeded} / {warnings}" if ratios else "-"
        )

    @staticmethod
    def _model_weight_kn(model: UsmModel) -> float:
        """Estimate member and area self-weight from geometry and kN/m³ density."""
        nodes = {node.id: node.xyz for node in model.nodes}
        materials = {material.id: material for material in model.materials}
        sections = {section.id: section for section in model.sections}
        total = 0.0
        for member in model.members:
            section = sections.get(member.section_id)
            p1, p2 = nodes.get(member.i_node), nodes.get(member.j_node)
            if section is None or p1 is None or p2 is None:
                continue
            material = materials.get(section.material_id)
            if material is not None:
                total += material.density * section_area_m2(section) * math.dist(p1, p2)
        for area in model.areas:
            points = [nodes.get(node_id) for node_id in area.node_ids]
            material = materials.get(area.material_id)
            if material is None or any(point is None for point in points):
                continue
            origin = points[0]
            surface_area = 0.0
            for idx in range(1, len(points) - 1):
                a = tuple(points[idx][axis] - origin[axis] for axis in range(3))
                b = tuple(points[idx + 1][axis] - origin[axis] for axis in range(3))
                cross = (
                    a[1] * b[2] - a[2] * b[1],
                    a[2] * b[0] - a[0] * b[2],
                    a[0] * b[1] - a[1] * b[0],
                )
                surface_area += 0.5 * math.sqrt(sum(value * value for value in cross))
            total += material.density * area.thickness * surface_area
        return total


__all__ = ["InspectorPanel"]
