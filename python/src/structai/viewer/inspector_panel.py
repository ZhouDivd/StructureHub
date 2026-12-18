"""Persistent model/object inspector for the Light Modern Engineering workbench."""

from __future__ import annotations

import math
from typing import Any

from PySide6.QtCore import QEvent, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPaintEvent
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from structai.usm import UsmModel, section_area_m2
from structai.viewer.state import (
    PickEvent,
    SceneBuildResult,
    available_cases,
    extract_story_elevations,
    infer_area_story,
    infer_member_group,
    infer_member_story,
)
from structai.viewer.svg_icons import svg_icon
from structai.viewer.themes import get_theme_tokens

_ROLE_ZH_MAP: dict[str, str] = {
    "column": "柱",
    "beam": "梁",
    "brace": "斜撑",
    "truss": "桁架",
    "slab": "楼板",
    "wall": "剪力墙",
    "membrane": "膜",
    "node": "节点",
    "joint": "节点",
    "scene_asset": "配景",
    "other": "构件",
}


def _signed_abs_max(values: list[float] | tuple[float, ...] | Any) -> float | None:
    """Return the element with largest absolute magnitude, preserving its sign."""
    if not values:
        return None
    best: float | None = None
    best_abs = -1.0
    for raw in values:
        try:
            val = float(raw)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(val):
            continue
        aval = abs(val)
        if aval > best_abs:
            best_abs = aval
            best = val
    return best


def _fmt_num(val: float, decimals: int = 1) -> str:
    """Format engineering numbers with narrow spaces for thousands (e.g. ``-1 842.6``)."""
    txt = f"{val:,.{decimals}f}"
    return txt.replace(",", " ")


def _fmt_modulus_mpa(e_kpa: float | None) -> str:
    """Convert USM Young's modulus (kPa) to MPa formatted cleanly (e.g. ``3.25e4``)."""
    if e_kpa is None or not math.isfinite(e_kpa) or e_kpa <= 0.0:
        return "-"
    e_mpa = float(e_kpa) * 1e-3
    if e_mpa >= 1000.0:
        exp = int(math.floor(math.log10(e_mpa)))
        mant = e_mpa / (10.0**exp)
        return f"{mant:.2f}e{exp}"
    return f"{e_mpa:.0f}"


class _ThermalDcBar(QWidget):
    """6px thermal gradient D/C bar matching the finalized engineering inspector design."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("inspectorDcBar")
        self.setFixedHeight(6)
        self._value: int = 0
        self._light_theme: bool = True

    def value(self) -> int:
        return self._value

    def setValue(self, value: int) -> None:  # noqa: N802 - QProgressBar compat
        clamped = max(0, min(100, int(value)))
        if clamped != self._value:
            self._value = clamped
            self.update()

    def set_ratio(self, ratio: float | None) -> None:
        if ratio is None or not math.isfinite(ratio):
            self.setValue(0)
        else:
            self.setValue(int(round(max(0.0, min(1.0, float(ratio))) * 100.0)))

    def apply_theme(self, light: bool) -> None:
        self._light_theme = bool(light)
        self.update()

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 - Qt naming
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w = float(self.width())
        h = float(self.height())
        if w <= 2.0 or h <= 1.0:
            painter.end()
            return

        rect = QRectF(0.0, 0.0, w, h)
        track = QColor("#e2e7ef" if self._light_theme else "#232e3f")
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(track)
        painter.drawRoundedRect(rect, 3.0, 3.0)

        if self._value > 0:
            fill_w = max(6.0, w * (float(self._value) / 100.0))
            clip_path = QPainterPath()
            clip_path.addRoundedRect(QRectF(0.0, 0.0, fill_w, h), 3.0, 3.0)
            painter.setClipPath(clip_path)

            grad = QLinearGradient(0.0, 0.0, w, 0.0)
            grad.setColorAt(0.0, QColor("#15803d"))
            grad.setColorAt(0.55, QColor("#eab308"))
            grad.setColorAt(1.0, QColor("#dc2626"))
            painter.fillRect(QRectF(0.0, 0.0, fill_w, h), grad)

        painter.end()


class _PropertyGroup(QFrame):
    """Collapsible engineering property section with aligned key/value/unit rows."""

    def __init__(self, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("inspectorPropGroup")
        self._title = title
        self._expanded = True
        self._light_theme = True
        self._rows: list[tuple[QLabel, QLabel, QLabel, str | None]] = []
        self._custom_widgets: list[QWidget] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(6)

        self.head_btn = QPushButton(self)
        self.head_btn.setObjectName("inspectorPropGroupHead")
        self.head_btn.setFlat(True)
        self.head_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.head_btn.clicked.connect(self._toggle)

        head_layout = QHBoxLayout(self.head_btn)
        head_layout.setContentsMargins(0, 0, 0, 0)
        head_layout.setSpacing(5)

        self.chevron_lbl = QLabel(self.head_btn)
        self.chevron_lbl.setFixedSize(12, 12)
        head_layout.addWidget(self.chevron_lbl)

        self.title_lbl = QLabel(title, self.head_btn)
        head_layout.addWidget(self.title_lbl)
        head_layout.addStretch(1)

        self.right_lbl = QLabel("", self.head_btn)
        self.right_lbl.hide()
        head_layout.addWidget(self.right_lbl)

        self.head_btn.setFixedHeight(20)
        root.addWidget(self.head_btn)

        self.body = QWidget(self)
        self.body_layout = QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(0, 2, 0, 0)
        self.body_layout.setSpacing(6)
        root.addWidget(self.body)

    def _toggle(self) -> None:
        self._expanded = not self._expanded
        self.body.setVisible(self._expanded)
        self._refresh_theme()

    def clear_rows(self) -> None:
        while self.body_layout.count():
            item = self.body_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        self._rows.clear()
        self._custom_widgets.clear()

    def set_header(self, title: str, right_text: str = "") -> None:
        self._title = title
        self.title_lbl.setText(title)
        rtxt = (right_text or "").strip()
        self.right_lbl.setText(rtxt)
        self.right_lbl.setVisible(bool(rtxt))

    def add_row(
        self,
        key_text: str,
        val_text: str,
        unit_text: str = "",
        *,
        value_tone: str | None = None,
    ) -> QLabel:
        row = QWidget(self.body)
        hl = QHBoxLayout(row)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(4)

        k_lbl = QLabel(key_text, row)
        hl.addWidget(k_lbl, 1)

        v_lbl = QLabel(val_text, row)
        v_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        v_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        hl.addWidget(v_lbl)

        u_lbl = QLabel(unit_text, row)
        u_lbl.setVisible(bool(unit_text))
        hl.addWidget(u_lbl)

        self.body_layout.addWidget(row)
        self._rows.append((k_lbl, v_lbl, u_lbl, value_tone))
        self._apply_row_colors(k_lbl, v_lbl, u_lbl, value_tone)
        return v_lbl

    def add_widget(self, widget: QWidget) -> None:
        widget.setParent(self.body)
        self.body_layout.addWidget(widget)
        self._custom_widgets.append(widget)

    def apply_theme(self, light: bool) -> None:
        self._light_theme = bool(light)
        self._refresh_theme()

    def _apply_row_colors(
        self,
        k_lbl: QLabel,
        v_lbl: QLabel,
        u_lbl: QLabel,
        value_tone: str | None,
    ) -> None:
        tokens = get_theme_tokens(self._light_theme)
        k_lbl.setStyleSheet(
            f"background: transparent; color: {tokens['text2']}; font-size: 12px;"
        )
        fg = tokens.get(value_tone, tokens["text"]) if value_tone else tokens["text"]
        weight = "700" if value_tone else "500"
        v_lbl.setStyleSheet(
            f"background: transparent; color: {fg}; font-weight: {weight}; "
            'font-family: "Consolas", "Cascadia Mono", monospace; font-size: 12px;'
        )
        u_lbl.setStyleSheet(
            f"background: transparent; color: {tokens['text3']}; "
            'font-family: "Consolas", "Cascadia Mono", monospace; font-size: 10.5px;'
        )

    def _refresh_theme(self) -> None:
        tokens = get_theme_tokens(self._light_theme)
        self.setStyleSheet(
            f"QFrame#inspectorPropGroup {{ background: transparent; border: none; "
            f"border-bottom: 1px solid {tokens['border']}; }}"
        )
        self.head_btn.setStyleSheet("QPushButton { background: transparent; border: none; padding: 0; }")
        chev_name = "chevron_down" if self._expanded else "chevron_right"
        self.chevron_lbl.setPixmap(svg_icon(chev_name, color=tokens["brand"], size=12).pixmap(12, 12))
        self.title_lbl.setStyleSheet(
            f"background: transparent; color: {tokens['text']}; font-weight: 600; font-size: 12px;"
        )
        self.right_lbl.setStyleSheet(
            f"background: transparent; color: {tokens['text3']}; "
            'font-family: "Consolas", "Cascadia Mono", monospace; font-size: 10.5px;'
        )
        for k_lbl, v_lbl, u_lbl, tone in self._rows:
            self._apply_row_colors(k_lbl, v_lbl, u_lbl, tone)
        for cw in self._custom_widgets:
            if hasattr(cw, "apply_theme"):
                cw.apply_theme(self._light_theme)


class InspectorPanel(QFrame):
    """260..320px right inspector with 2x3 model summary and 圖-2 structured details."""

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
        self._active_role_key: str = "other"
        self.details_widget: QWidget | None = None
        self._card_title_labels: list[QLabel] = []
        self._card_value_labels: list[QLabel] = []
        self._muted_labels: list[QLabel] = []
        self._dc_chip_tone: str = "neutral"

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # --- Header bar (38px) ---
        self.header_bar = QFrame(self)
        self.header_bar.setObjectName("inspectorHeaderBar")
        self.header_bar.setFixedHeight(38)
        header_layout = QHBoxLayout(self.header_bar)
        header_layout.setContentsMargins(10, 4, 6, 4)
        header_layout.setSpacing(6)

        self.header_icon_label = QLabel(self.header_bar)
        self.header_icon_label.setFixedSize(16, 16)
        self.header_icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        header_layout.addWidget(self.header_icon_label)

        self.title_label = QLabel("模型摘要", self.header_bar)
        self.title_label.setObjectName("inspectorTitle")
        self.header_title = self.title_label
        header_layout.addWidget(self.title_label)

        self.subtitle_label = QLabel("", self.header_bar)
        self.subtitle_label.setObjectName("inspectorSubtitle")
        self.subtitle_label.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        self.subtitle_label.hide()
        header_layout.addWidget(self.subtitle_label)

        header_layout.addStretch(1)

        self.dc_chip = QLabel("", self.header_bar)
        self.dc_chip.setObjectName("inspectorDcChip")
        self.dc_chip.hide()
        header_layout.addWidget(self.dc_chip)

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

        self.summary_labels["max_disp"] = self.summary_labels["displacement"]
        summary_layout.addLayout(grid)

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

        # --- Page 1: Selection Details (图 2 structured engineering groups) ---
        self.details_page = QWidget(self.stack)
        self.details_page.setObjectName("inspectorDetailsPage")
        details_page_layout = QVBoxLayout(self.details_page)
        details_page_layout.setContentsMargins(0, 0, 0, 0)
        details_page_layout.setSpacing(0)

        self.crumb_bar = QFrame(self.details_page)
        crumb_layout = QHBoxLayout(self.crumb_bar)
        crumb_layout.setContentsMargins(12, 6, 12, 6)
        self.crumb_label = QLabel("模型树 / 构件", self.crumb_bar)
        self._muted_labels.append(self.crumb_label)
        crumb_layout.addWidget(self.crumb_label)
        details_page_layout.addWidget(self.crumb_bar)

        self.details_scroll = QScrollArea(self.details_page)
        self.details_scroll.setObjectName("inspectorDetailsScroll")
        self.details_scroll.setWidgetResizable(True)
        self.details_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.details_host = QWidget(self.details_scroll)
        self.details_layout = QVBoxLayout(self.details_host)
        self.details_layout.setContentsMargins(0, 0, 0, 10)
        self.details_layout.setSpacing(0)

        self.section_group = _PropertyGroup("截面与材料", self.details_host)
        self.force_group = _PropertyGroup("控制内力", self.details_host)
        self.dc_group = _PropertyGroup("应力比", self.details_host)
        self.details_layout.addWidget(self.section_group)
        self.details_layout.addWidget(self.force_group)
        self.details_layout.addWidget(self.dc_group)

        self.dc_progress_bar = _ThermalDcBar(self.details_host)

        # Verdict box below groups
        verdict_wrap = QWidget(self.details_host)
        verdict_wrap_layout = QVBoxLayout(verdict_wrap)
        verdict_wrap_layout.setContentsMargins(12, 10, 12, 4)
        self.verdict_card = QFrame(verdict_wrap)
        self.verdict_card.setObjectName("inspectorVerdictCard")
        self.verdict_card.setProperty("status", "neutral")
        verdict_layout = QVBoxLayout(self.verdict_card)
        verdict_layout.setContentsMargins(10, 8, 10, 8)
        verdict_layout.setSpacing(4)

        verdict_top = QHBoxLayout()
        verdict_top.setContentsMargins(0, 0, 0, 0)
        verdict_top.setSpacing(6)
        self.verdict_icon_label = QLabel(self.verdict_card)
        self.verdict_icon_label.setFixedSize(14, 14)
        self.verdict_icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        verdict_top.addWidget(self.verdict_icon_label)

        self.verdict_title = QLabel("校核通过", self.verdict_card)
        self.verdict_title.setObjectName("inspectorVerdictTitle")
        verdict_top.addWidget(self.verdict_title, 1)

        self.verdict_ratio_label = QLabel("", self.verdict_card)
        self.verdict_ratio_label.setObjectName("inspectorVerdictRatio")
        verdict_top.addWidget(self.verdict_ratio_label)
        verdict_layout.addLayout(verdict_top)

        self.verdict_sub = QLabel("", self.verdict_card)
        self.verdict_sub.setObjectName("inspectorVerdictSub")
        self.verdict_sub.setWordWrap(True)
        self.verdict_sub.hide()
        verdict_layout.addWidget(self.verdict_sub)

        self.verdict_card.hide()
        verdict_wrap_layout.addWidget(self.verdict_card)
        self.details_layout.addWidget(verdict_wrap)

        self.empty_details_label = QLabel(
            "未选择对象，请在视口中点击节点或构件。",
            self.details_host,
        )
        self.empty_details_label.setObjectName("inspectorEmptyDetails")
        self.empty_details_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_details_label.setWordWrap(True)
        self._muted_labels.append(self.empty_details_label)
        self.empty_details_label.hide()
        self.details_layout.addWidget(self.empty_details_label)
        self.details_layout.addStretch(1)

        self.details_scroll.setWidget(self.details_host)
        details_page_layout.addWidget(self.details_scroll, 1)

        # Pinned footer action buttons
        self.action_footer = QFrame(self.details_page)
        self.action_footer.setObjectName("inspectorActionFooter")
        footer_layout = QHBoxLayout(self.action_footer)
        footer_layout.setContentsMargins(12, 8, 12, 10)
        footer_layout.setSpacing(8)

        self.secondary_action_btn = QPushButton("内力图", self.action_footer)
        self.primary_action_btn = QPushButton("PMM 曲线", self.action_footer)
        self.secondary_action_btn.clicked.connect(self._on_secondary_action)
        self.primary_action_btn.clicked.connect(self._on_primary_action)
        footer_layout.addWidget(self.secondary_action_btn, 1)
        footer_layout.addWidget(self.primary_action_btn, 1)
        self.action_footer.hide()
        details_page_layout.addWidget(self.action_footer)

        # Legacy hidden sink preserving FloatingInspectorCard without raw form clutter
        self._legacy_details_sink = QWidget(self.details_page)
        self._legacy_details_sink.hide()
        self._legacy_sink_layout = QVBoxLayout(self._legacy_details_sink)

        self.stack.addWidget(self.details_page)
        self.stack.setCurrentWidget(self.summary_page)
        self.apply_icon_theme(False)

    # ------------------------------------------------------------------
    # Internal helpers & actions
    # ------------------------------------------------------------------
    def _on_clear_clicked(self) -> None:
        self.clearSelectionRequested.emit()
        self.clear_selection()

    def _on_secondary_action(self) -> None:
        w = self.details_widget
        if w is None:
            return
        btn_name = "handoff_quick_btn" if self._active_role_key == "node" else "inspect_force_btn"
        target = getattr(w, btn_name, None)
        if target is not None:
            target.click()

    def _on_primary_action(self) -> None:
        w = self.details_widget
        if w is None:
            return
        btn_name = "abaqus_quick_btn" if self._active_role_key == "node" else "pmm_btn"
        target = getattr(w, btn_name, None)
        if target is not None:
            target.click()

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
        """Retain the legacy pick card in a hidden sink so signals & tests remain intact."""
        self.details_widget = widget
        widget.setParent(self._legacy_details_sink)
        widget.setProperty("embedded", True)
        widget.style().unpolish(widget)
        widget.style().polish(widget)
        self._legacy_sink_layout.addWidget(widget)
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
        else:
            self.title_label.setText("模型摘要")
            self.subtitle_label.clear()
            self.subtitle_label.hide()
            self.dc_chip.clear()
            self.dc_chip.hide()
            self.verdict_card.hide()
        self._refresh_header_icon()

    def show_summary(self, stats: dict[str, Any] | None = None) -> None:
        if stats is not None:
            self.update_summary(stats)
        self._in_details = False
        self.show_details(False)

    def show_selection(self, header: str, subtitle: str = "") -> None:
        """Switch to the selection details view with clean ID and role pill."""
        self._in_details = True
        self.stack.setCurrentWidget(self.details_page)
        self.title_label.setText(str(header or "对象属性"))
        sub_raw = str(subtitle or "").strip()
        sub = _ROLE_ZH_MAP.get(sub_raw.lower(), sub_raw)
        self.subtitle_label.setText(sub)
        self.subtitle_label.setVisible(bool(sub))
        self.clear_btn.setVisible(True)
        self._refresh_header_icon()

    def clear_selection(self) -> None:
        self.dc_progress_bar.setValue(0)
        self.dc_chip.hide()
        self.verdict_card.hide()
        self.action_footer.hide()
        self.show_summary()

    def update_summary(self, stats: dict[str, Any] | None) -> None:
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

    def sync_selection(
        self,
        event: PickEvent,
        *,
        model: UsmModel | None = None,
        active_case: str = "",
        code_report: object | None = None,
    ) -> None:
        """Populate structured 图-2 engineering property groups from a ``PickEvent``."""
        oid = str(event.object_id or "-").strip()
        otype = str(event.object_type or "").strip().lower()
        role_raw = str(event.role or otype or "other").strip().lower()
        role_zh = _ROLE_ZH_MAP.get(role_raw, _ROLE_ZH_MAP.get(otype, role_raw))
        self._active_role_key = "node" if otype == "node" else ("member" if otype == "member" else otype)

        self.show_selection(oid, subtitle=role_zh)

        # Breadcrumb
        loc = event.story or event.group or "全局模型"
        self.crumb_label.setText(f"模型树 / {loc} / {role_zh}")

        self.section_group.clear_rows()
        self.force_group.clear_rows()
        self.dc_group.clear_rows()

        metrics = dict(event.metrics or {})
        case_used = str(metrics.get("case") or active_case or "").strip()

        if otype == "member":
            self._populate_member_selection(
                oid=oid,
                event=event,
                model=model,
                case_used=case_used,
                metrics=metrics,
                code_report=code_report,
            )
        elif otype == "node":
            self._populate_node_selection(
                oid=oid,
                event=event,
                model=model,
                case_used=case_used,
                metrics=metrics,
            )
        elif otype == "area":
            self._populate_area_selection(
                oid=oid,
                event=event,
                model=model,
                case_used=case_used,
                metrics=metrics,
            )
        else:
            self.section_group.set_header("对象属性")
            self.section_group.add_row("ID", oid)
            self.section_group.add_row("类型", role_zh)
            self.force_group.hide()
            self.dc_group.hide()
            self.verdict_card.hide()
            self.dc_chip.hide()
            self.action_footer.hide()

        self.apply_icon_theme(self._light_theme)

    def _populate_member_selection(
        self,
        *,
        oid: str,
        event: PickEvent,
        model: UsmModel | None,
        case_used: str,
        metrics: dict[str, Any],
        code_report: object | None,
    ) -> None:
        node_map = {n.id: n for n in model.nodes} if model is not None else {}
        sec_map = {s.id: s for s in model.sections} if model is not None else {}
        mat_map = {m.id: m for m in model.materials} if model is not None else {}
        member = (
            next((m for m in model.members if m.id == oid), None) if model is not None else None
        )

        sec_id = (member.section_id if member else None) or event.section_id or "-"
        sec_obj = sec_map.get(sec_id)
        mat_id = (sec_obj.material_id if sec_obj is not None else "") or event.material_id or "-"
        mat_obj = mat_map.get(mat_id)
        mat_label = (mat_obj.grade if mat_obj is not None and mat_obj.grade else mat_id) or "-"
        e_text = _fmt_modulus_mpa(mat_obj.e if mat_obj is not None else None)

        length_m: float | None = None
        if member is not None and member.i_node in node_map and member.j_node in node_map:
            length_m = math.dist(node_map[member.i_node].xyz, node_map[member.j_node].xyz)
        elif "length_m" in metrics:
            try:
                length_m = float(metrics["length_m"])
            except (TypeError, ValueError):
                length_m = None
        len_text = f"{length_m:.3f}" if length_m is not None else "-"

        story_text = event.story or event.group or "-"
        if story_text == "-" and model is not None and member is not None:
            elevs = extract_story_elevations(model)
            story_text = (
                infer_member_story(member, node_map, elevs) if elevs else infer_member_group(member)
            ) or "-"

        self.section_group.set_header("截面与材料")
        self.section_group.add_row("截面", sec_id)
        self.section_group.add_row("材料", mat_label)
        self.section_group.add_row("弹性模量 E", e_text, "MPa" if e_text != "-" else "")
        self.section_group.add_row("构件长度", len_text, "m" if len_text != "-" else "")
        self.section_group.add_row("所属楼层", story_text)
        self.section_group.show()

        # Forces (prefer signed controlling values from model.results.member_forces)
        p_val: float | None = None
        m2_val: float | None = None
        m3_val: float | None = None
        v2_val: float | None = None
        if model is not None and model.results is not None:
            c_map = model.results.member_forces.get(case_used or "", {})
            if not c_map and model.results.member_forces:
                first_case = next(iter(model.results.member_forces))
                c_map = model.results.member_forces[first_case]
                if not case_used:
                    case_used = first_case
            mforce = c_map.get(oid)
            if mforce is not None:
                p_val = _signed_abs_max(mforce.p)
                m2_val = _signed_abs_max(mforce.m2)
                m3_val = _signed_abs_max(mforce.m3)
                v2_val = _signed_abs_max(mforce.v2)

        if p_val is None and "P_kN" in metrics:
            p_val = float(metrics["P_kN"])
        if m2_val is None and "M2_kNm" in metrics:
            m2_val = float(metrics["M2_kNm"])
        if m3_val is None and "M3_kNm" in metrics:
            m3_val = float(metrics["M3_kNm"])
        if v2_val is None and "V2_kN" in metrics:
            v2_val = float(metrics["V2_kN"])

        self.force_group.set_header("控制内力", case_used)
        if any(v is not None for v in (p_val, m2_val, m3_val, v2_val)):
            self.force_group.add_row("轴力 N", _fmt_num(p_val, 1) if p_val is not None else "-", "kN")
            self.force_group.add_row(
                "弯矩 M2", _fmt_num(m2_val, 1) if m2_val is not None else "-", "kN·m"
            )
            self.force_group.add_row(
                "弯矩 M3", _fmt_num(m3_val, 1) if m3_val is not None else "-", "kN·m"
            )
            self.force_group.add_row("剪力 V2", _fmt_num(v2_val, 1) if v2_val is not None else "-", "kN")
            self.force_group.show()
        else:
            self.force_group.add_row("轴力 N", "-")
            self.force_group.add_row("弯矩 M3", "-")
            self.force_group.add_row("剪力 V2", "-")
            self.force_group.show()

        # Stress ratios / Code Check / D/C section
        strength_ratio, stability_ratio, slenderness_ratio, governing_ratio, verdict, code_ref = (
            self._extract_member_code_metrics(oid, model, metrics, code_report)
        )
        main_dc = governing_ratio if governing_ratio is not None else strength_ratio
        if main_dc is not None or stability_ratio is not None:
            dc_disp = main_dc if main_dc is not None else 0.0
            tone = "err" if dc_disp > 1.0 else ("warn" if dc_disp > 0.85 else "ok")
            self.dc_group.set_header("应力比")
            self.dc_group.add_row(
                "D/C（强度）",
                f"{(strength_ratio if strength_ratio is not None else dc_disp):.2f}",
                value_tone=tone,
            )
            self.dc_progress_bar.set_ratio(dc_disp)
            self.dc_group.add_widget(self.dc_progress_bar)
            self.dc_group.add_row(
                "稳定性",
                f"{stability_ratio:.2f}" if stability_ratio is not None else "-",
            )
            if slenderness_ratio is not None:
                self.dc_group.add_row("长细比比值", f"{slenderness_ratio:.2f}")
            else:
                self.dc_group.add_row("挠跨比", "-")
            self.dc_group.show()
        else:
            self.dc_group.hide()

        self.update_selection_metrics(dc_ratio=main_dc, verdict=verdict, code_ref=code_ref)

        self.secondary_action_btn.setText("内力图")
        self.primary_action_btn.setText("PMM 曲线")
        self.action_footer.show()

    def _populate_node_selection(
        self,
        *,
        oid: str,
        event: PickEvent,
        model: UsmModel | None,
        case_used: str,
        metrics: dict[str, Any],
    ) -> None:
        node = next((n for n in model.nodes if n.id == oid), None) if model is not None else None
        xyz = node.xyz if node is not None else event.world_point

        restraint_str = "自由"
        if node is not None and any(node.restraint):
            r = tuple(bool(v) for v in node.restraint)
            if all(r):
                restraint_str = "刚接 (6-DOF)"
            elif r[:3] == (True, True, True) and not any(r[3:]):
                restraint_str = "铰接 (Ux,Uy,Uz)"
            else:
                labels = ("Ux", "Uy", "Uz", "Rx", "Ry", "Rz")
                restraint_str = ",".join(lbl for lbl, flag in zip(labels, r) if flag)

        conn_count = 0
        if model is not None:
            conn_count = sum(1 for m in model.members if m.i_node == oid or m.j_node == oid)

        self.section_group.set_header("节点几何与约束")
        if xyz is not None:
            self.section_group.add_row("坐标 X", f"{xyz[0]:.3f}", "m")
            self.section_group.add_row("坐标 Y", f"{xyz[1]:.3f}", "m")
            self.section_group.add_row("坐标 Z", f"{xyz[2]:.3f}", "m")
        self.section_group.add_row("支座约束", restraint_str)
        self.section_group.add_row("关联杆件", f"{conn_count} 根")
        self.section_group.show()

        self.force_group.set_header("节点位移", case_used)
        if any(k in metrics for k in ("u1_mm", "u2_mm", "u3_mm", "disp_mm")):
            for lbl, key in (("Ux", "u1_mm"), ("Uy", "u2_mm"), ("Uz", "u3_mm"), ("合位移", "disp_mm")):
                val = metrics.get(key)
                self.force_group.add_row(
                    lbl, f"{float(val):.3f}" if val is not None else "-", "mm"
                )
        else:
            self.force_group.add_row("合位移", "-")
        self.force_group.show()

        self.dc_group.hide()
        self.update_selection_metrics(None, "", "")

        self.secondary_action_btn.setText("节点下传")
        self.primary_action_btn.setText("Abaqus 求解")
        self.action_footer.show()

    def _populate_area_selection(
        self,
        *,
        oid: str,
        event: PickEvent,
        model: UsmModel | None,
        case_used: str,
        metrics: dict[str, Any],
    ) -> None:
        area = next((a for a in model.areas if a.id == oid), None) if model is not None else None
        mat_map = {m.id: m for m in model.materials} if model is not None else {}
        node_map = {n.id: n for n in model.nodes} if model is not None else {}

        mat_id = (area.material_id if area is not None else None) or event.material_id or "-"
        mat_obj = mat_map.get(mat_id)
        mat_label = (mat_obj.grade if mat_obj is not None and mat_obj.grade else mat_id) or "-"
        e_text = _fmt_modulus_mpa(mat_obj.e if mat_obj is not None else None)

        thick_mm = (
            f"{float(area.thickness) * 1000.0:.0f}"
            if area is not None
            else (
                f"{float(metrics['thickness_m']) * 1000.0:.0f}"
                if "thickness_m" in metrics
                else "-"
            )
        )
        area_m2_txt = f"{float(metrics['area_m2']):.2f}" if "area_m2" in metrics else "-"
        story_text = event.story or event.group or "-"
        if story_text == "-" and model is not None and area is not None:
            elevs = extract_story_elevations(model)
            story_text = infer_area_story(area, node_map, elevs) if elevs else "-"

        self.section_group.set_header("板壳截面与材料")
        self.section_group.add_row("板/墙厚", thick_mm, "mm" if thick_mm != "-" else "")
        self.section_group.add_row("材料", mat_label)
        self.section_group.add_row("弹性模量 E", e_text, "MPa" if e_text != "-" else "")
        self.section_group.add_row("表面积", area_m2_txt, "m²" if area_m2_txt != "-" else "")
        self.section_group.add_row("所属楼层", story_text)
        self.section_group.show()

        self.force_group.set_header("分析响应", case_used)
        if "max_disp_mm" in metrics:
            self.force_group.add_row("最大位移", f"{float(metrics['max_disp_mm']):.3f}", "mm")
        else:
            self.force_group.add_row("最大位移", "-")
        self.force_group.show()

        self.dc_group.hide()
        self.update_selection_metrics(None, "", "")
        self.action_footer.hide()

    @staticmethod
    def _extract_member_code_metrics(
        oid: str,
        model: UsmModel | None,
        metrics: dict[str, Any],
        code_report: object | None,
    ) -> tuple[float | None, float | None, float | None, float | None, str, str]:
        strength_ratio: float | None = None
        stability_ratio: float | None = None
        slenderness_ratio: float | None = None
        governing_ratio: float | None = None
        verdict = str(metrics.get("verdict") or metrics.get("status") or "").strip()
        code_ref = str(metrics.get("code_ref") or metrics.get("clause") or "").strip()

        for key in ("max_dc", "dc_ratio", "ratio", "stress_ratio"):
            raw = metrics.get(key)
            if raw is not None and not isinstance(raw, bool):
                try:
                    val = float(raw)
                    if math.isfinite(val):
                        governing_ratio = val
                        break
                except (TypeError, ValueError):
                    pass
        if "stability" in metrics:
            try:
                stability_ratio = float(metrics["stability"])
            except (TypeError, ValueError):
                pass

        if code_report is not None:
            for chk in getattr(code_report, "steel_checks", ()) or ():
                if getattr(chk, "member_id", None) != oid:
                    continue
                strength_ratio = float(getattr(chk, "strength_ratio", 0.0))
                stability_ratio = float(getattr(chk, "stability_ratio", 0.0))
                slenderness_ratio = float(getattr(chk, "slenderness_ratio", 0.0))
                governing_ratio = float(getattr(chk, "governing_ratio", 0.0))
                st = getattr(chk, "status", None)
                verdict = str(getattr(st, "value", st) or verdict)
                notes = str(getattr(chk, "notes", "") or "").strip()
                code_ref = f"GB 50017-2017 · {notes}" if notes else "GB 50017-2017"
                break

        if governing_ratio is None and model is not None and model.results is not None:
            design = model.results.steel_design.get(oid)
            if design is not None:
                governing_ratio = float(design.pmm_ratio)
                verdict = "校核通过" if governing_ratio <= 1.0 else "超限告警"
                code_ref = f"主导工况：{design.controlling_case or '-'}"

        return (strength_ratio, stability_ratio, slenderness_ratio, governing_ratio, verdict, code_ref)

    def update_selection_metrics(
        self,
        dc_ratio: float | None = None,
        verdict: str = "",
        code_ref: str = "",
    ) -> None:
        """Update header D/C chip, thermal gradient bar, and verdict card."""
        verdict_txt = str(verdict or "").strip()
        ref_txt = str(code_ref or "").strip()
        if dc_ratio is None and not verdict_txt and not ref_txt:
            self.dc_chip.hide()
            self.verdict_card.hide()
            return

        status = "neutral"
        if dc_ratio is not None:
            ratio = float(dc_ratio)
            self.dc_progress_bar.set_ratio(ratio)
            self.dc_chip.setText(f"D/C {ratio:.2f}")
            self.dc_chip.show()
            self.verdict_ratio_label.setText(f"D/C = {ratio:.2f}")
            status = "fail" if ratio > 1.0 else "pass"
        else:
            self.dc_progress_bar.setValue(0)
            self.dc_chip.hide()
            self.verdict_ratio_label.setText("")

        lowered = verdict_txt.lower()
        if any(tok in lowered for tok in ("fail", "ng", "超限", "不满足", "不合格")):
            status = "fail"
        elif any(tok in lowered for tok in ("pass", "ok", "满足", "合格", "通过")) and (
            dc_ratio is None or dc_ratio <= 1.0
        ):
            status = "pass"

        self._dc_chip_tone = status
        self.verdict_card.setProperty("status", status)
        self.verdict_card.style().unpolish(self.verdict_card)
        self.verdict_card.style().polish(self.verdict_card)

        default_title = (
            "超限告警"
            if status == "fail"
            else ("校核通过" if status == "pass" else "规范校核指标")
        )
        self.verdict_title.setText(verdict_txt if verdict_txt not in ("PASS", "FAIL") else default_title)
        self.verdict_sub.setText(ref_txt)
        self.verdict_sub.setVisible(bool(ref_txt))
        self._apply_verdict_colors(status)
        self.verdict_card.show()

    def _apply_verdict_colors(self, status: str) -> None:
        tokens = get_theme_tokens(self._light_theme)
        if status == "fail":
            fg, bg = tokens["err"], tokens["err_bg"]
        elif status == "pass":
            fg, bg = tokens["ok"], tokens["ok_bg"]
        else:
            fg, bg = tokens["text"], tokens["surface3"]

        self.dc_chip.setStyleSheet(
            f"background-color: {bg}; color: {fg}; border-radius: 9px; "
            'padding: 2px 7px; font-family: "Consolas", monospace; '
            "font-size: 11px; font-weight: 700;"
        )
        self.verdict_icon_label.setPixmap(svg_icon("run_check", color=fg, size=14).pixmap(14, 14))
        self.verdict_title.setStyleSheet(
            f"background: transparent; color: {fg}; font-weight: 600; font-size: 12px;"
        )
        self.verdict_ratio_label.setStyleSheet(
            f"background: transparent; color: {fg}; font-weight: 700; font-size: 11.5px;"
        )
        self.verdict_sub.setStyleSheet(
            f"background: transparent; color: {tokens['text2']}; font-size: 11px;"
        )

    def apply_icon_theme(self, light: bool) -> None:
        """Refresh SVG icons, property groups, thermal bar, and footer actions."""
        self._applying_theme = True
        try:
            self._light_theme = bool(light)
            tokens = get_theme_tokens(self._light_theme)

            self._summary_content.setStyleSheet("background-color: transparent;")
            self.details_page.setStyleSheet("background-color: transparent;")
            self.details_host.setStyleSheet("background-color: transparent;")
            self.summary_page.viewport().setStyleSheet("background-color: transparent;")
            self.details_scroll.viewport().setStyleSheet("background-color: transparent;")
            self.crumb_bar.setStyleSheet(
                f"background: transparent; border-bottom: 1px solid {tokens['border']};"
            )
            self.action_footer.setStyleSheet(
                f"QFrame#inspectorActionFooter {{ background: {tokens['surface']}; "
                f"border-top: 1px solid {tokens['border']}; }}"
            )
            self.secondary_action_btn.setStyleSheet(
                f"QPushButton {{ background: {tokens['surface2']}; color: {tokens['text']}; "
                f"border: 1px solid {tokens['border']}; border-radius: 6px; padding: 6px 8px; "
                f"font-weight: 500; }}"
                f"QPushButton:hover {{ border-color: {tokens['brand']}; color: {tokens['brand']}; }}"
            )
            btn_fg = "#ffffff" if self._light_theme else "#0e131b"
            self.primary_action_btn.setStyleSheet(
                f"QPushButton {{ background: {tokens['brand']}; color: {btn_fg}; "
                f"border: none; border-radius: 6px; padding: 6px 8px; font-weight: 600; }}"
                f"QPushButton:hover {{ background: {tokens['brand_strong']}; }}"
            )

            self._refresh_header_icon()
            self.hero_icon_label.setPixmap(
                svg_icon("scene", color=tokens["brand"], size=16).pixmap(16, 16)
            )
            self.clear_btn.setIcon(svg_icon("x_close", color=tokens["text2"], size=14))
            self.collapse_btn.setIcon(svg_icon("chevron_right", color=tokens["text2"], size=14))

            self.title_label.setStyleSheet(
                f"background: transparent; color: {tokens['text']}; font-weight: 700; font-size: 13px;"
            )
            self.subtitle_label.setStyleSheet(
                f"background-color: {tokens['surface3']}; color: {tokens['text2']}; "
                "border-radius: 4px; padding: 2px 6px; font-size: 10.5px; font-weight: 600;"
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

            for grp in (self.section_group, self.force_group, self.dc_group):
                grp.apply_theme(self._light_theme)
            self.dc_progress_bar.apply_theme(self._light_theme)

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
