"""Constants, option tuples, widget builders, and search helpers for the YJK preprocess dialog."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QLabel,
    QLayout,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QWidget,
)

_CONCRETE_GRADES = ["C20", "C25", "C30", "C35", "C40", "C45", "C50", "C55", "C60", "C65", "C70", "C75", "C80"]
_REBAR_GRADES = ["HPB300", "HRB335", "HRB400", "HRB500"]

SEISMIC_GROUP_OPTIONS: list[tuple[int, str]] = [
    (1, "第一组"),
    (2, "第二组"),
    (3, "第三组"),
]
MODAL_MODE_OPTIONS: list[tuple[int, str]] = [
    (0, "用户定义振型数 (0)"),
    (1, "程序自动确定振型数 (1)"),
]


def _make_dspin(
    lo: float,
    hi: float,
    step: float,
    decimals: int = 2,
    suffix: str = "",
) -> QDoubleSpinBox:
    box = QDoubleSpinBox()
    box.setRange(lo, hi)
    box.setSingleStep(step)
    box.setDecimals(decimals)
    if suffix:
        box.setSuffix(suffix)
    return box


def _make_ispin(lo: int, hi: int, suffix: str = "") -> QSpinBox:
    box = QSpinBox()
    box.setRange(lo, hi)
    if suffix:
        box.setSuffix(suffix)
    return box


def _make_combo(items: list[tuple[Any, str]]) -> QComboBox:
    combo = QComboBox()
    for val, label in items:
        combo.addItem(label, val)
    return combo


def _select_combo_data(combo: QComboBox, target: Any) -> None:
    idx = combo.findData(target)
    if idx >= 0:
        combo.setCurrentIndex(idx)


def _scroll_tab(tab_widget: QTabWidget, title: str) -> QFormLayout:
    scroll = QScrollArea(tab_widget)
    scroll.setWidgetResizable(True)
    container = QWidget(scroll)
    form = QFormLayout(container)
    form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
    form.setVerticalSpacing(7)
    form.setHorizontalSpacing(12)
    scroll.setWidget(container)
    tab_widget.addTab(scroll, title)
    return form


def _populate_kv_table(table: QTableWidget, data: dict[int, str]) -> None:
    table.setRowCount(0)
    for k in sorted(data):
        row = table.rowCount()
        table.insertRow(row)
        table.setItem(row, 0, QTableWidgetItem(str(k)))
        table.setItem(row, 1, QTableWidgetItem(str(data[k])))


def _collect_kv_table(table: QTableWidget) -> dict[int, str]:
    out: dict[int, str] = {}
    for row in range(table.rowCount()):
        k_item = table.item(row, 0)
        v_item = table.item(row, 1)
        if k_item is None:
            continue
        k_txt = k_item.text().strip()
        if not k_txt:
            continue
        try:
            key = int(k_txt)
        except ValueError:
            continue
        val = v_item.text().strip() if v_item is not None else ""
        out[key] = val
    return out


def _collect_widget_search_text(widget: QWidget) -> str:
    """Gather searchable text from a widget and its descendants."""
    parts: list[str] = []
    for node in [widget, *widget.findChildren(QWidget)]:
        tip = node.toolTip().strip()
        if tip:
            parts.append(tip)
        if isinstance(node, (QLabel, QCheckBox, QPushButton)):
            txt = node.text().strip()
            if txt:
                parts.append(txt)
        elif isinstance(node, QGroupBox):
            title = node.title().strip()
            if title:
                parts.append(title)
        elif isinstance(node, QComboBox):
            for idx in range(node.count()):
                txt = node.itemText(idx).strip()
                if txt:
                    parts.append(txt)
        elif isinstance(node, (QSpinBox, QDoubleSpinBox)):
            for val in (node.prefix(), node.suffix(), node.specialValueText()):
                if val.strip():
                    parts.append(val.strip())
        elif isinstance(node, QTableWidget):
            for col in range(node.columnCount()):
                hdr = node.horizontalHeaderItem(col)
                if hdr is not None and hdr.text().strip():
                    parts.append(hdr.text().strip())
            for r in range(node.rowCount()):
                for c in range(node.columnCount()):
                    cell = node.item(r, c)
                    if cell is not None and cell.text().strip():
                        parts.append(cell.text().strip())
    return " ".join(parts).lower()


def _token_matches(token: str, haystack: str) -> bool:
    if token in haystack:
        return True
    if len(token) < 2:
        return False
    max_span = len(token) + 2
    start = 0
    first_ch = token[0]
    while True:
        first = haystack.find(first_ch, start)
        if first < 0:
            return False
        pos = first
        matched = True
        for ch in token[1:]:
            nxt = haystack.find(ch, pos + 1)
            if nxt < 0 or (nxt - first + 1) > max_span:
                matched = False
                break
            pos = nxt
        if matched:
            return True
        start = first + 1


def _matches_search(haystack: str, query: str) -> bool:
    tokens = [tok for tok in query.lower().split() if tok]
    return all(_token_matches(tok, haystack) for tok in tokens)


def _filter_layout(layout: QLayout, query: str) -> int:
    """Recursively filter form/box/grid layout rows and return match count."""
    if isinstance(layout, QFormLayout):
        matches = 0
        for row in range(layout.rowCount()):
            row_widgets: list[QWidget] = []
            for role in (
                QFormLayout.ItemRole.LabelRole,
                QFormLayout.ItemRole.FieldRole,
                QFormLayout.ItemRole.SpanningRole,
            ):
                item = layout.itemAt(row, role)
                if item is not None and item.widget() is not None:
                    row_widgets.append(item.widget())
            if not row_widgets:
                continue

            group_boxes = [w for w in row_widgets if isinstance(w, QGroupBox)]
            if group_boxes:
                sub_matches = sum(_filter_container(gb, query) for gb in group_boxes)
                visible = (not query) or (sub_matches > 0)
                for gb in group_boxes:
                    gb.setVisible(visible)
                layout.setRowVisible(row, visible)
                if query:
                    matches += sub_matches
                continue

            if not query:
                layout.setRowVisible(row, True)
                continue

            haystack = " ".join(_collect_widget_search_text(w) for w in row_widgets)
            matched = _matches_search(haystack, query)
            layout.setRowVisible(row, matched)
            if matched:
                matches += 1
        return matches

    matches = 0
    for idx in range(layout.count()):
        item = layout.itemAt(idx)
        if item is None:
            continue
        sub_layout = item.layout()
        if sub_layout is not None:
            matches += _filter_layout(sub_layout, query)
            continue
        w = item.widget()
        if w is None:
            continue
        if isinstance(w, QGroupBox):
            sub_matches = _filter_container(w, query)
            w.setVisible((not query) or (sub_matches > 0))
            if query:
                matches += sub_matches
        elif w.property("_search_unit"):
            if not query:
                w.setVisible(True)
            else:
                matched = _matches_search(_collect_widget_search_text(w), query)
                w.setVisible(matched)
                if matched:
                    matches += 1
        elif w.layout() is not None:
            matches += _filter_container(w, query)
        else:
            if not query:
                w.setVisible(True)
            else:
                matched = _matches_search(_collect_widget_search_text(w), query)
                w.setVisible(matched)
                if matched:
                    matches += 1
    return matches


def _filter_container(container: QWidget, query: str) -> int:
    """Filter a tab page or container widget by ``query`` and return match count."""
    target = container
    if isinstance(container, QScrollArea) and container.widget() is not None:
        target = container.widget()
    layout = target.layout()
    if layout is None:
        return 0
    return _filter_layout(layout, query)


__all__ = [
    "MODAL_MODE_OPTIONS",
    "SEISMIC_GROUP_OPTIONS",
    "_CONCRETE_GRADES",
    "_REBAR_GRADES",
    "_collect_kv_table",
    "_collect_widget_search_text",
    "_filter_container",
    "_filter_layout",
    "_make_combo",
    "_make_dspin",
    "_make_ispin",
    "_matches_search",
    "_populate_kv_table",
    "_scroll_tab",
    "_select_combo_data",
    "_token_matches",
]
