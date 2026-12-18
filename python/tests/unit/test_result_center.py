"""Unit tests for the tabbed ResultCenter bottom drawer and results table readability."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QApplication,
    QLabel,
    QPlainTextEdit,
    QTableWidgetItem,
)

from structai.usm import (
    Member,
    Meta,
    Node,
    UsmModel,
    compute_csi_axes,
    gb_concrete,
    gb_steel,
    parse_section,
)
from structai.viewer.result_center import ResultCenter
from structai.viewer.themes import get_theme_tokens
from structai.viewer.widgets.results_table_panel import (
    _ROLE_DC,
    _ROLE_STEEL,
    ResultsTablePanel,
)


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    return QApplication.instance() or QApplication([])


def _minimal_model() -> UsmModel:
    mat_s = gb_steel("Q355")
    mat_c = gb_concrete("C35")
    sec_s = parse_section("HN300x150x6.5x9", mat_s.id).model_copy(update={"id": "HN300"})
    sec_c = parse_section("500x500", mat_c.id).model_copy(update={"id": "C500"})
    coords = {
        "N1": (0.0, 0.0, 0.0),
        "N2": (5.0, 0.0, 3.0),
        "N3": (0.0, 0.0, 3.0),
    }
    nodes = [
        Node(
            id=nid,
            xyz=xyz,
            restraint=(True, True, True, True, True, True) if nid == "N1" else (False,) * 6,
        )
        for nid, xyz in coords.items()
    ]
    members = [
        Member(
            id="S1",
            i_node="N1",
            j_node="N2",
            section_id=sec_s.id,
            role="beam",
            local_axes=compute_csi_axes(coords["N1"], coords["N2"]),
        ),
        Member(
            id="C1",
            i_node="N1",
            j_node="N3",
            section_id=sec_c.id,
            role="column",
            local_axes=compute_csi_axes(coords["N1"], coords["N3"]),
        ),
    ]
    return UsmModel(
        meta=Meta(project="ResultCenterTest"),
        materials=[mat_s, mat_c],
        sections=[sec_s, sec_c],
        nodes=nodes,
        members=members,
    )


# ---------------------------------------------------------------------------
# ResultCenter
# ---------------------------------------------------------------------------
def test_result_center_has_four_tabs_and_compat(qapp: QApplication) -> None:
    table_widget = QLabel("results-table")
    center = ResultCenter(results_widget=table_widget)

    try:
        assert center.tabs.count() == 4
        assert [center.tabs.tabText(i) for i in range(center.tabs.count())] == [
            "消息",
            "结果表",
            "求解日志",
            "进度",
        ]
        assert center.results_widget is table_widget

        # Legacy compatibility surface.
        assert isinstance(center.log_view, QPlainTextEdit)
        assert center.log_view.isReadOnly()
        assert center.messages_view.isReadOnly()
        assert center.latest_label is not None
        assert center.is_expanded() is False
        assert center.body.isVisible() is False

        action = center.toggleViewAction()
        assert action.isCheckable()
    finally:
        center.close()


def test_append_log_dual_writes_and_clear(qapp: QApplication) -> None:
    center = ResultCenter()
    try:
        center.append_log("首条日志")
        assert "首条日志" in center.messages_view.toPlainText()
        assert "首条日志" in center.log_view.toPlainText()
        assert "首条日志" in center.latest_label.toolTip()

        center.append_message("仅进入消息")
        assert "仅进入消息" in center.messages_view.toPlainText()
        assert "仅进入消息" not in center.log_view.toPlainText()

        center.append_solver_log("仅进入求解日志")
        assert "仅进入求解日志" in center.log_view.toPlainText()
        assert "仅进入求解日志" not in center.messages_view.toPlainText()

        center.clear_logs()
        assert center.messages_view.toPlainText() == ""
        assert center.log_view.toPlainText() == ""
        assert center.latest_label.toolTip() == "就绪"
    finally:
        center.close()


def test_progress_determinate_and_indeterminate(qapp: QApplication) -> None:
    center = ResultCenter()
    try:
        center.set_progress(None, "求解中…")
        assert center.progress_bar.minimum() == 0
        assert center.progress_bar.maximum() == 0
        assert "求解中" in center.progress_label.text()

        center.set_progress(42, "分析完成 42%")
        assert center.progress_bar.minimum() == 0
        assert center.progress_bar.maximum() == 100
        assert center.progress_bar.value() == 42
        assert "42%" in center.progress_label.text()
    finally:
        center.close()


def test_show_tab_switches_and_expands(qapp: QApplication) -> None:
    center = ResultCenter()
    try:
        center.show_results()
        assert center.tabs.currentIndex() == 1
        assert center.is_expanded() is True

        center.show_messages()
        assert center.tabs.currentIndex() == 0
        center.show_solver_log()
        assert center.tabs.currentIndex() == 2
        center.show_progress()
        assert center.tabs.currentIndex() == 3

        center.set_expanded(False)
        assert center.is_expanded() is False
        center.toggle()
        assert center.is_expanded() is True
    finally:
        center.close()


# ---------------------------------------------------------------------------
# ResultsTablePanel readability / theming
# ---------------------------------------------------------------------------
def _fill_row(
    panel: ResultsTablePanel,
    row: int,
    *,
    member_id: str,
    steel: bool,
    dc: float,
    n: float,
    m3: float,
) -> None:
    panel.table.setItem(row, 0, QTableWidgetItem(member_id))
    panel.table.setItem(row, 1, QTableWidgetItem("beam"))
    panel.table.setItem(row, 2, QTableWidgetItem("Story1"))
    panel.table.setItem(row, 3, QTableWidgetItem("SEC"))
    panel.table.setItem(row, 4, panel._make_numeric_item(n, f"{n:.2f}"))
    panel.table.setItem(row, 5, panel._make_numeric_item(0.0, "0.00"))
    panel.table.setItem(row, 6, panel._make_numeric_item(m3, f"{m3:.2f}"))
    panel.table.setItem(row, 7, panel._make_numeric_item(0.0, "0.00"))
    dc_item = panel._make_numeric_item(dc if steel else -1.0, f"{dc:.3f}" if steel else "-")
    dc_item.setData(_ROLE_STEEL, steel)
    dc_item.setData(_ROLE_DC, dc if steel else None)
    panel.table.setItem(row, 8, dc_item)


def _row_bg(panel: ResultsTablePanel, row: int) -> list[str | None]:
    colors: list[str | None] = []
    for col in range(panel.table.columnCount()):
        item = panel.table.item(row, col)
        brush = item.data(Qt.ItemDataRole.BackgroundRole) if item is not None else None
        colors.append(brush.color().name() if brush is not None else None)
    return colors


def test_n_header_and_numeric_cells_right_aligned_monospace(qapp: QApplication) -> None:
    panel = ResultsTablePanel()
    try:
        assert panel._HEADERS[4] == "N (kN)"
        assert panel.table.horizontalHeaderItem(4).text() == "N (kN)"

        panel.populate(_minimal_model(), "")
        assert panel.table.rowCount() == 2

        for row in range(panel.table.rowCount()):
            for col in (4, 5, 6, 7, 8):
                item = panel.table.item(row, col)
                assert item is not None
                assert item.textAlignment() & Qt.AlignmentFlag.AlignRight
                assert item.font().styleHint() == QFont.StyleHint.Monospace
    finally:
        panel.close()


def test_row_tone_whole_row_for_err_warn_and_dc_cell_for_ok(qapp: QApplication) -> None:
    panel = ResultsTablePanel()
    try:
        panel.table.setSortingEnabled(False)
        panel.table.setRowCount(4)
        _fill_row(panel, 0, member_id="ERR", steel=True, dc=1.25, n=30.0, m3=1.0)
        _fill_row(panel, 1, member_id="WARN", steel=True, dc=0.91, n=20.0, m3=9.0)
        _fill_row(panel, 2, member_id="OK", steel=True, dc=0.55, n=10.0, m3=5.0)
        _fill_row(panel, 3, member_id="RC", steel=False, dc=-1.0, n=5.0, m3=2.0)

        for light in (False, True):
            panel.apply_theme(light)
            tokens = get_theme_tokens(light)

            # Err: whole row painted with error background + foreground.
            err_bgs = _row_bg(panel, 0)
            assert set(err_bgs) == {tokens["status_err_bg"]}
            for col in range(panel.table.columnCount()):
                cell = panel.table.item(0, col)
                assert cell.foreground().color().name() == tokens["status_err_fg"]

            # Warn: whole row painted with warning background.
            warn_bgs = _row_bg(panel, 1)
            assert set(warn_bgs) == {tokens["status_warn_bg"]}

            # Ok: only the D/C cell carries the OK tint; other cells stay default.
            ok_bgs = _row_bg(panel, 2)
            assert ok_bgs[8] == tokens["status_ok_bg"]
            assert ok_bgs[:8] == [None] * 8

            # Non-steel: never colour-coded.
            rc_bgs = _row_bg(panel, 3)
            assert set(rc_bgs) == {None}
    finally:
        panel.close()


def test_dc_boundary_bands(qapp: QApplication) -> None:
    panel = ResultsTablePanel()
    try:
        panel.table.setSortingEnabled(False)
        panel.table.setRowCount(2)
        # dc == 1.0 belongs to the warning band; dc == 0.8 belongs to the OK band.
        _fill_row(panel, 0, member_id="BW", steel=True, dc=1.0, n=1.0, m3=1.0)
        _fill_row(panel, 1, member_id="BO", steel=True, dc=0.8, n=2.0, m3=2.0)

        panel.apply_theme(False)
        tokens = get_theme_tokens(False)
        assert _row_bg(panel, 0)[8] == tokens["status_warn_bg"]
        assert _row_bg(panel, 1)[8] == tokens["status_ok_bg"]
    finally:
        panel.close()


def test_sorting_by_n_m3_and_dc(qapp: QApplication) -> None:
    panel = ResultsTablePanel()
    try:
        panel.table.setSortingEnabled(False)
        panel.table.setRowCount(3)
        _fill_row(panel, 0, member_id="A", steel=True, dc=0.50, n=10.0, m3=5.0)
        _fill_row(panel, 1, member_id="B", steel=True, dc=1.20, n=30.0, m3=1.0)
        _fill_row(panel, 2, member_id="C", steel=True, dc=0.90, n=20.0, m3=9.0)
        panel.table.setSortingEnabled(True)

        def order() -> list[str]:
            return [panel.table.item(r, 0).text() for r in range(panel.table.rowCount())]

        panel.table.sortItems(4, Qt.SortOrder.DescendingOrder)
        assert order() == ["B", "C", "A"]

        panel.table.sortItems(6, Qt.SortOrder.DescendingOrder)
        assert order() == ["C", "A", "B"]

        panel.table.sortItems(8, Qt.SortOrder.DescendingOrder)
        assert order() == ["B", "C", "A"]
    finally:
        panel.close()


def test_apply_theme_recolors_existing_rows(qapp: QApplication) -> None:
    panel = ResultsTablePanel()
    try:
        panel.populate(_minimal_model(), "")
        steel_row, concrete_row = 0, 1

        panel.apply_theme(False)
        dark_tokens = get_theme_tokens(False)
        steel_dark = panel.table.item(steel_row, 8)
        assert steel_dark.background().color().name() == dark_tokens["status_ok_bg"]
        assert panel.table.item(concrete_row, 8).data(Qt.ItemDataRole.BackgroundRole) is None

        panel.apply_theme(True)
        light_tokens = get_theme_tokens(True)
        steel_light = panel.table.item(steel_row, 8)
        assert steel_light.background().color().name() == light_tokens["status_ok_bg"]
        assert panel.table.item(concrete_row, 8).data(Qt.ItemDataRole.BackgroundRole) is None
    finally:
        panel.close()
