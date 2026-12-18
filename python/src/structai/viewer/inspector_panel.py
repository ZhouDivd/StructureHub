"""Persistent model/object inspector for the Light Modern Engineering workbench."""

from __future__ import annotations

import math
from typing import Any

from PySide6.QtCore import QEvent, QSize, Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from structai.usm import UsmModel, section_area_m2
from structai.viewer.state import SceneBuildResult, available_cases, extract_story_elevations
from structai.viewer.svg_icons import svg_icon
from structai.viewer.themes import get_theme_tokens


class InspectorPanel(QFrame):
    """260..320px right inspector with a 2x3 model-summary grid and object details."""

    collapseRequested = Signal()
    clearSelectionRequested = Signal()

    _CARD_SPECS: tuple[tuple[str, str], ...] = (
        ("objects", "构件 / 节点"),
        ("floors", "楼层"),
        ("cases", "荷载工况"),
        ("weight", "总重力"),
        ("displacement", "最大位移"),
        ("period", "基本周期"),
    )

    _CHECK_SPECS: tuple[tuple[str, str], ...] = (
        ("drift", "最大层间位移角"),
        ("max_dc", "最大 D/C"),
        ("alerts", "超限 / 预警"),
    )

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("inspectorPanel")
        self.setMinimumWidth(260)
        self.setMaximumWidth(320)

        self._light_theme: bool = False
        self._applying_theme: bool = False
        self._in_details: bool = False
        self.details_widget: QWidget | None = None
        self._card_title_labels: list[QLabel] = []
        self._card_value_labels: list[QLabel] = []
        self._muted_labels: list[QLabel] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # --- Header bar (36px) ---
        self.header_bar = QFrame(self)
        self.header_bar.setObjectName("inspectorHeaderBar")
        self.header_bar.setFixedHeight(36)
        header_layout = QHBoxLayout(self.header_bar)
        header_layout.setContentsMargins(10, 4, 6, 4)
        header_layout.setSpacing(6)

        self.header_icon_label = QLabel(self.header_bar)
        self.header_icon_label.setFixedSize(16, 16)
        self.header_icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        header_layout.addWidget(self.header_icon_label)

        self.title_label = QLabel("模型摘要", self.header_bar)
        self.title_label.setObjectName("inspectorTitle")
        self.header_title = self.title_label  # compatibility alias
        header_layout.addWidget(self.title_label)

        self.subtitle_label = QLabel("", self.header_bar)
        self.subtitle_label.setObjectName("inspectorSubtitle")
        self.subtitle_label.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        self.subtitle_label.hide()
        header_layout.addWidget(self.subtitle_label)

        header_layout.addStretch(1)

        self.clear_btn = QToolButton(self.header_bar)
        self.clear_btn.setObjectName("inspectorClearButton")
        self.clear_btn.setFixedSize(22, 22)
        self.clear_btn.setIconSize(QSize(14, 14))
        self.clear_btn.setAutoRaise(True)
        self.clear_btn.setToolTip("清除选择")
        self.clear_btn.clicked.connect(self._on_clear_clicked)
        self.clear_btn.hide()
        header_layout.addWidget(self.clear_btn)

        self.collapse_btn = QToolButton(self.header_bar)
        self.collapse_btn.setObjectName("inspectorCollapseButton")
        self.collapse_btn.setFixedSize(22, 22)
        self.collapse_btn.setIconSize(QSize(14, 14))
        self.collapse_btn.setToolTip("收起检查器 (Alt+3)")
        self.collapse_btn.setAutoRaise(True)
        self.collapse_btn.clicked.connect(self.collapseRequested.emit)
        header_layout.addWidget(self.collapse_btn)
        root.addWidget(self.header_bar)

        # --- Stacked body ---
        self.stack = QStackedWidget(self)
        root.addWidget(self.stack, 1)

        # --- Page 0: Summary (2x3 metric card grid) ---
        self.summary_page = QScrollArea(self.stack)
        self.summary_page.setObjectName("inspectorSummaryPage")
        self.summary_page.setWidgetResizable(True)
        self.summary_page.setFrameShape(QFrame.Shape.NoFrame)
        self._summary_content = QWidget(self.summary_page)
        summary_layout = QVBoxLayout(self._summary_content)
        summary_layout.setContentsMargins(12, 12, 12, 12)
        summary_layout.setSpacing(10)

        hero_row = QHBoxLayout()
        hero_row.setContentsMargins(0, 0, 0, 0)
        hero_row.setSpacing(6)
        self.hero_icon_label = QLabel(self._summary_content)
        self.hero_icon_label.setFixedSize(16, 16)
        self.hero_icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hero_row.addWidget(self.hero_icon_label)

        self.empty_title = QLabel("工程概览", self._summary_content)
        self.empty_title.setObjectName("inspectorEmptyTitle")
        hero_row.addWidget(self.empty_title)
        hero_row.addStretch(1)
        summary_layout.addLayout(hero_row)

        self.project_label = QLabel("未加载模型", self._summary_content)
        self.project_label.setObjectName("inspectorProjectName")
        self.project_label.setWordWrap(True)
        summary_layout.addWidget(self.project_label)

        self.empty_hint = QLabel(
            "未选择对象。点击模型中的节点或构件，可在此查看属性与分析指标。",
            self._summary_content,
        )
        self.empty_hint.setObjectName("inspectorEmptyHint")
        self.empty_hint.setWordWrap(True)
        self._muted_labels.append(self.empty_hint)
        summary_layout.addWidget(self.empty_hint)

        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(8)
        self.summary_labels: dict[str, QLabel] = {}

        for idx, (key, title) in enumerate(self._CARD_SPECS):
            card = QFrame(self._summary_content)
            card.setObjectName("inspectorSummaryCard")
            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(10, 8, 10, 8)
            card_layout.setSpacing(2)

            name_lbl = QLabel(title, card)
            name_lbl.setObjectName("inspectorMetricName")
            self._card_title_labels.append(name_lbl)
            card_layout.addWidget(name_lbl)

            value_lbl = QLabel("-", card)
            value_lbl.setObjectName("inspectorMetricValue")
            self._card_value_labels.append(value_lbl)
            card_layout.addWidget(value_lbl)
            self.summary_labels[key] = value_lbl

            if key == "objects":
                nodes_lbl = QLabel("-", card)
                nodes_lbl.setObjectName("inspectorNodesBadge")
                self._muted_labels.append(nodes_lbl)
                card_layout.addWidget(nodes_lbl)
                self.summary_labels["nodes"] = nodes_lbl

            grid.addWidget(card, idx // 2, idx % 2)

        # Keep legacy key alias pointing to the displacement QLabel.
        self.summary_labels["max_disp"] = self.summary_labels["displacement"]
        summary_layout.addLayout(grid)

        # Secondary compact analysis / code-check card (preserves drift, max_dc, alerts).
        check_card = QFrame(self._summary_content)
        check_card.setObjectName("inspectorSummaryCard")
        check_grid = QGridLayout(check_card)
        check_grid.setContentsMargins(10, 8, 10, 8)
        check_grid.setHorizontalSpacing(8)
        check_grid.setVerticalSpacing(6)
        for row, (key, title) in enumerate(self._CHECK_SPECS):
            name_lbl = QLabel(title, check_card)
            name_lbl.setObjectName("inspectorMetricName")
            self._card_title_labels.append(name_lbl)
            val_lbl = QLabel("-", check_card)
            val_lbl.setObjectName("inspectorMetricValue")
            val_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self._card_value_labels.append(val_lbl)
            check_grid.addWidget(name_lbl, row, 0)
            check_grid.addWidget(val_lbl, row, 1)
            self.summary_labels[key] = val_lbl
        summary_layout.addWidget(check_card)

        summary_layout.addStretch(1)
        self.summary_page.setWidget(self._summary_content)
        self.stack.addWidget(self.summary_page)

        # --- Page 1: Selection details (verdict card + details scroll) ---
        self.details_page = QWidget(self.stack)
        self.details_page.setObjectName("inspectorDetailsPage")
        details_page_layout = QVBoxLayout(self.details_page)
        details_page_layout.setContentsMargins(8, 8, 8, 8)
        details_page_layout.setSpacing(8)

        self.verdict_card = QFrame(self.details_page)
        self.verdict_card.setObjectName("inspectorVerdictCard")
        self.verdict_card.setProperty("status", "neutral")
        verdict_layout = QVBoxLayout(self.verdict_card)
        verdict_layout.setContentsMargins(10, 8, 10, 8)
        verdict_layout.setSpacing(5)

        verdict_top = QHBoxLayout()
        verdict_top.setContentsMargins(0, 0, 0, 0)
        verdict_top.setSpacing(6)
        self.verdict_icon_label = QLabel(self.verdict_card)
        self.verdict_icon_label.setFixedSize(14, 14)
        self.verdict_icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        verdict_top.addWidget(self.verdict_icon_label)

        self.verdict_title = QLabel("规范校核", self.verdict_card)
        self.verdict_title.setObjectName("inspectorVerdictTitle")
        verdict_top.addWidget(self.verdict_title, 1)

        self.verdict_ratio_label = QLabel("", self.verdict_card)
        self.verdict_ratio_label.setObjectName("inspectorVerdictRatio")
        verdict_top.addWidget(self.verdict_ratio_label)
        verdict_layout.addLayout(verdict_top)

        self.dc_progress_bar = QProgressBar(self.verdict_card)
        self.dc_progress_bar.setObjectName("inspectorDcBar")
        self.dc_progress_bar.setRange(0, 100)
        self.dc_progress_bar.setValue(0)
        self.dc_progress_bar.setTextVisible(False)
        verdict_layout.addWidget(self.dc_progress_bar)

        self.verdict_sub = QLabel("", self.verdict_card)
        self.verdict_sub.setObjectName("inspectorVerdictSub")
        self.verdict_sub.setWordWrap(True)
        self.verdict_sub.hide()
        verdict_layout.addWidget(self.verdict_sub)

        self.verdict_card.hide()
        details_page_layout.addWidget(self.verdict_card)

        self.details_scroll = QScrollArea(self.details_page)
        self.details_scroll.setObjectName("inspectorDetailsScroll")
        self.details_scroll.setWidgetResizable(True)
        self.details_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.details_host = QWidget(self.details_scroll)
        self.details_layout = QVBoxLayout(self.details_host)
        self.details_layout.setContentsMargins(0, 0, 0, 0)
        self.details_layout.setSpacing(6)

        self.empty_details_label = QLabel(
            "未选择对象，请在视口中点击节点或构件。",
            self.details_host,
        )
        self.empty_details_label.setObjectName("inspectorEmptyDetails")
        self.empty_details_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_details_label.setWordWrap(True)
        self._muted_labels.append(self.empty_details_label)
        self.details_layout.addWidget(self.empty_details_label)

        self.details_scroll.setWidget(self.details_host)
        details_page_layout.addWidget(self.details_scroll, 1)
        self.stack.addWidget(self.details_page)

        self.stack.setCurrentWidget(self.summary_page)
        self.apply_icon_theme(False)

    # ------------------------------------------------------------------
    # Internal helpers & events
    # ------------------------------------------------------------------
    def _on_clear_clicked(self) -> None:
        self.clearSelectionRequested.emit()
        self.clear_selection()

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt naming
        super().changeEvent(event)
        if event.type() == QEvent.Type.StyleChange and not self._applying_theme:
            win = self.window()
            qss = win.styleSheet() if win is not None else ""
            light = "#eef1f6" in qss
            if light != self._light_theme:
                self.apply_icon_theme(light)

    def _refresh_header_icon(self) -> None:
        tokens = get_theme_tokens(self._light_theme)
        icon_name = "filter" if self._in_details else "scene"
        color = tokens["brand"] if self._in_details else tokens["text2"]
        self.header_icon_label.setPixmap(svg_icon(icon_name, color=color, size=16).pixmap(16, 16))

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def set_details_widget(self, widget: QWidget) -> None:
        """Embed the existing pick card without replacing its controls or signals."""
        self.details_widget = widget
        widget.setParent(self.details_host)
        widget.setProperty("embedded", True)
        widget.style().unpolish(widget)
        widget.style().polish(widget)
        widget.setMinimumWidth(0)
        widget.setMaximumWidth(320)
        self.empty_details_label.hide()
        self.details_layout.addWidget(widget)
        self.details_layout.addStretch(1)
        self.stack.setCurrentWidget(self.summary_page)

    def show_details(self, visible: bool) -> None:
        """Toggle between the summary view and selection details view."""
        show = bool(visible) and (self.details_widget is not None or self._in_details)
        target = self.details_page if show else self.summary_page
        self.stack.setCurrentWidget(target)
        self._in_details = target is self.details_page
        self.clear_btn.setVisible(self._in_details)
        if self._in_details:
            if self.title_label.text() in ("", "模型摘要", "检查器"):
                self.title_label.setText("对象属性")
            self.empty_details_label.setVisible(self.details_widget is None)
        else:
            self.title_label.setText("模型摘要")
            self.subtitle_label.clear()
            self.subtitle_label.hide()
            self.verdict_card.hide()
        self._refresh_header_icon()

    def show_summary(self, stats: dict[str, Any] | None = None) -> None:
        """Switch to the model-summary view and optionally refresh summary stats."""
        if stats is not None:
            self.update_summary(stats)
        self._in_details = False
        self.show_details(False)

    def show_selection(self, header: str, subtitle: str = "") -> None:
        """Switch to the selection details view with a header and optional badge."""
        self._in_details = True
        self.stack.setCurrentWidget(self.details_page)
        self.title_label.setText(str(header or "对象属性"))
        sub = str(subtitle or "").strip()
        self.subtitle_label.setText(sub)
        self.subtitle_label.setVisible(bool(sub))
        self.clear_btn.setVisible(True)
        self.empty_details_label.setVisible(self.details_widget is None)
        self._refresh_header_icon()

    def clear_selection(self) -> None:
        """Reset verdict card and return the inspector to the model summary view."""
        self.dc_progress_bar.setValue(0)
        self.verdict_card.hide()
        self.show_summary()

    def update_summary(self, stats: dict[str, Any] | None) -> None:
        """Populate summary card labels from a statistics dictionary."""
        if stats is None:
            self.project_label.setText("未加载模型")
            for label in self.summary_labels.values():
                label.setText("-")
            return
        if "project" in stats:
            self.project_label.setText(str(stats["project"] or "未命名模型"))
        for key, value in stats.items():
            target = self.summary_labels.get(key)
            if target is not None:
                target.setText(str(value))
        if "displacement" in stats and "max_disp" not in stats:
            self.summary_labels["max_disp"].setText(str(stats["displacement"]))
        elif "max_disp" in stats and "displacement" not in stats:
            self.summary_labels["displacement"].setText(str(stats["max_disp"]))

    def update_selection_metrics(
        self,
        dc_ratio: float | None = None,
        verdict: str = "",
        code_ref: str = "",
    ) -> None:
        """Update or hide the pinned D/C progress & GB verdict card."""
        verdict_txt = str(verdict or "").strip()
        ref_txt = str(code_ref or "").strip()
        if dc_ratio is None and not verdict_txt and not ref_txt:
            self.verdict_card.hide()
            return

        status = "neutral"
        if dc_ratio is not None:
            ratio = float(dc_ratio)
            pct = max(0, min(100, int(round(ratio * 100.0))))
            self.dc_progress_bar.setValue(pct)
            self.dc_progress_bar.setVisible(True)
            self.verdict_ratio_label.setText(f"D/C = {ratio:.3f}")
            status = "fail" if ratio > 1.0 else "pass"
        else:
            self.dc_progress_bar.setValue(0)
            self.dc_progress_bar.setVisible(False)
            self.verdict_ratio_label.setText("")

        lowered = verdict_txt.lower()
        if any(tok in lowered for tok in ("fail", "ng", "超限", "不满足", "不合格")):
            status = "fail"
        elif any(tok in lowered for tok in ("pass", "ok", "满足", "合格")) and (
            dc_ratio is None or dc_ratio <= 1.0
        ):
            status = "pass"

        self.verdict_card.setProperty("status", status)
        self.verdict_card.style().unpolish(self.verdict_card)
        self.verdict_card.style().polish(self.verdict_card)

        default_title = (
            "不满足规范限值"
            if status == "fail"
            else ("满足规范限值" if status == "pass" else "规范校核指标")
        )
        self.verdict_title.setText(verdict_txt or default_title)
        self.verdict_sub.setText(ref_txt)
        self.verdict_sub.setVisible(bool(ref_txt))
        self._apply_verdict_colors(status)
        self.verdict_card.show()

    def _apply_verdict_colors(self, status: str) -> None:
        tokens = get_theme_tokens(self._light_theme)
        if status == "fail":
            fg = tokens["err"]
        elif status == "pass":
            fg = tokens["ok"]
        else:
            fg = tokens["text"]
        self.verdict_icon_label.setPixmap(svg_icon("run_check", color=fg, size=14).pixmap(14, 14))
        self.verdict_title.setStyleSheet(
            f"background: transparent; color: {fg}; font-weight: 600; font-size: 12px;"
        )
        self.verdict_ratio_label.setStyleSheet(
            f"background: transparent; color: {fg}; font-weight: 700; font-size: 12px;"
        )
        self.verdict_sub.setStyleSheet(
            f"background: transparent; color: {tokens['text2']}; font-size: 11px;"
        )

    def apply_icon_theme(self, light: bool) -> None:
        """Refresh SVG icons and typography tokens for light/dark themes."""
        self._applying_theme = True
        try:
            self._light_theme = bool(light)
            tokens = get_theme_tokens(self._light_theme)

            self._summary_content.setStyleSheet("background-color: transparent;")
            self.details_page.setStyleSheet("background-color: transparent;")
            self.details_host.setStyleSheet("background-color: transparent;")
            self.summary_page.viewport().setStyleSheet("background-color: transparent;")
            self.details_scroll.viewport().setStyleSheet("background-color: transparent;")

            self._refresh_header_icon()
            self.hero_icon_label.setPixmap(
                svg_icon("scene", color=tokens["brand"], size=16).pixmap(16, 16)
            )
            self.clear_btn.setIcon(svg_icon("x_close", color=tokens["text2"], size=14))
            self.collapse_btn.setIcon(svg_icon("chevron_right", color=tokens["text2"], size=14))

            self.title_label.setStyleSheet(
                f"background: transparent; color: {tokens['text']}; font-weight: 600; font-size: 12px;"
            )
            self.subtitle_label.setStyleSheet(
                f"background-color: {tokens['brand_soft']}; color: {tokens['brand']}; "
                "border-radius: 6px; padding: 1px 6px; font-size: 10px; font-weight: 600;"
            )
            self.empty_title.setStyleSheet(
                f"background: transparent; color: {tokens['text']}; font-weight: 600; font-size: 13px;"
            )
            self.project_label.setStyleSheet(
                f"background-color: {tokens['surface3']}; color: {tokens['brand_strong']}; "
                f"border: 1px solid {tokens['border']}; border-radius: 6px; "
                "padding: 4px 8px; font-size: 11px; font-weight: 600;"
            )
            for lbl in self._muted_labels:
                lbl.setStyleSheet(
                    f"background: transparent; color: {tokens['text3']}; font-size: 11px;"
                )
            for lbl in self._card_title_labels:
                lbl.setStyleSheet(
                    f"background: transparent; color: {tokens['text3']}; font-size: 11px;"
                )
            for lbl in self._card_value_labels:
                lbl.setStyleSheet(
                    f"background: transparent; color: {tokens['text']}; "
                    "font-size: 13px; font-weight: 600;"
                )

            status = str(self.verdict_card.property("status") or "neutral")
            self._apply_verdict_colors(status)
        finally:
            self._applying_theme = False

    def sync_from_model(
        self,
        model: UsmModel | None,
        scene: SceneBuildResult | None = None,
        code_report: object | None = None,
    ) -> None:
        """Refresh the no-selection model summary."""
        if model is None:
            self.update_summary(None)
            return

        project = str(getattr(model.meta, "project", "") or "未命名模型")
        self.project_label.setText(project)
        self.summary_labels["objects"].setText(f"{len(model.nodes)} / {len(model.members)}")
        self.summary_labels["nodes"].setText(f"节点 {len(model.nodes)}")

        stories = extract_story_elevations(model)
        self.summary_labels["floors"].setText(str(len(stories)) if stories else "-")
        cases = available_cases(model)
        self.summary_labels["cases"].setText(str(len(cases)))
        self.summary_labels["weight"].setText(f"{self._model_weight_kn(model):,.2f} kN")

        results = model.results
        max_disp = 0.0
        max_drift = 0.0
        ratios: list[float] = []
        period_text = "-"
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
            if results.modal:
                first_mode = min(results.modal, key=lambda m: m.mode)
                period_text = f"{first_mode.period_s:.3f} s"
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
        self.summary_labels["displacement"].setText(f"{max_disp:.3f} mm" if results else "-")
        self.summary_labels["period"].setText(period_text)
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
