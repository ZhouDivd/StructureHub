"""Tabbed bottom result center: messages, results table, solver log, progress.

``ResultCenter`` extends :class:`~structai.viewer.chrome_widgets.CollapsibleBottomDrawer`
so existing callers keep the familiar ``append_log`` / ``clear_logs`` /
``log_view`` / ``latest_label`` / ``toggle`` / ``set_expanded`` /
``is_expanded`` / ``toggleViewAction`` compatibility surface, while the drawer
body becomes a four-tab notebook.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from structai.viewer.chrome_widgets import CollapsibleBottomDrawer

# Fixed tab indices.
_MESSAGES_TAB = 0
_RESULTS_TAB = 1
_SOLVER_LOG_TAB = 2
_PROGRESS_TAB = 3


class ResultCenter(CollapsibleBottomDrawer):
    """Collapsible bottom drawer with message / results / solver-log / progress tabs."""

    def __init__(
        self,
        results_widget: QWidget | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("resultCenter")
        self._results_widget = results_widget

        body_layout = self.body.layout()
        # Detach the base-class plain log view; it becomes the solver-log tab page
        # so the inherited ``log_view`` reference stays valid for old callers.
        body_layout.removeWidget(self.log_view)
        self.log_view.setMaximumHeight(16777215)

        self.tabs = QTabWidget(self.body)
        self.tabs.setDocumentMode(True)
        self.tabs.setTabsClosable(False)

        # Tab 1: free-form status messages.
        self.messages_view = QPlainTextEdit(self.tabs)
        self.messages_view.setReadOnly(True)
        self.messages_view.setPlaceholderText("暂无消息")
        self.tabs.addTab(self.messages_view, "消息")

        # Tab 2: caller-provided results table widget.
        if results_widget is not None:
            self.tabs.addTab(results_widget, "结果表")
        else:
            self._results_placeholder = QLabel("（未挂载结果表）", self.tabs)
            self._results_placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.tabs.addTab(self._results_placeholder, "结果表")

        # Tab 3: solver / kernel log (reuses inherited ``log_view``).
        self.log_view.setReadOnly(True)
        self.log_view.setPlaceholderText("暂无求解日志")
        self.tabs.addTab(self.log_view, "求解日志")

        # Tab 4: progress bar + status label.
        progress_page = QWidget(self.tabs)
        progress_layout = QVBoxLayout(progress_page)
        progress_layout.setContentsMargins(8, 8, 8, 8)
        progress_layout.setSpacing(6)
        self.progress_bar = QProgressBar(progress_page)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_label = QLabel("就绪", progress_page)
        progress_layout.addWidget(self.progress_bar)
        progress_layout.addWidget(self.progress_label)
        self.tabs.addTab(progress_page, "进度")

        body_layout.addWidget(self.tabs)
        self.tabs.tabBar().hide()
        self.header_buttons: list[QPushButton] = []
        header_layout = self.header_bar.layout()
        for index, title in enumerate(("消息", "结果表", "求解日志", "进度")):
            button = QPushButton(title, self.header_bar)
            button.setObjectName("resultCenterTabButton")
            button.setCheckable(True)
            button.setFixedHeight(22)
            button.clicked.connect(lambda _checked=False, i=index: self._show_tab(i))
            header_layout.insertWidget(1 + index, button)
            self.header_buttons.append(button)
        self.tabs.currentChanged.connect(self._sync_header_buttons)
        self._sync_header_buttons(self.tabs.currentIndex())
        self.toggle_btn.setText("▸ 结果中心")

    def _sync_header_buttons(self, index: int) -> None:
        for idx, button in enumerate(self.header_buttons):
            button.setChecked(idx == index)

    def set_expanded(self, expanded: bool) -> None:
        super().set_expanded(expanded)
        self.toggle_btn.setText("▾ 结果中心" if expanded else "▸ 结果中心")

    # ------------------------------------------------------------------
    # Compatibility with the legacy single-log drawer
    # ------------------------------------------------------------------
    def _refresh_latest_label(self, text: str) -> None:
        """Update the single-line header preview from ``text``."""
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        if lines:
            self._latest_full_text = " ".join(lines[-1].split())
        self._update_latest_elide()

    def append_log(self, message: str) -> None:
        """Append a message to both the messages and solver-log tabs.

        Kept for backwards compatibility: legacy callers push every status
        line through :meth:`append_log`.
        """
        text = str(message).rstrip("\r\n")
        self.messages_view.appendPlainText(text)
        self.log_view.appendPlainText(text)
        self._refresh_latest_label(text)

    def clear_logs(self) -> None:
        """Clear messages, solver log, and reset the header preview."""
        self.messages_view.clear()
        self.log_view.clear()
        self._latest_full_text = "就绪"
        self._update_latest_elide()

    # ------------------------------------------------------------------
    # New tab-specific API
    # ------------------------------------------------------------------
    def append_message(self, message: str) -> None:
        """Append a free-form status message to the 消息 tab."""
        text = str(message).rstrip("\r\n")
        self.messages_view.appendPlainText(text)
        self._refresh_latest_label(text)

    def append_solver_log(self, message: str) -> None:
        """Append a solver / kernel line to the 求解日志 tab."""
        text = str(message).rstrip("\r\n")
        self.log_view.appendPlainText(text)
        self._refresh_latest_label(text)

    def set_progress(self, value: int | None, text: str = "") -> None:
        """Update the progress tab.

        ``value`` is ``None`` for an indeterminate (busy) bar, otherwise an
        integer 0..100 percentage. ``text`` updates the status label when given.
        """
        if value is None:
            self.progress_bar.setRange(0, 0)
        else:
            percent = int(max(0, min(100, value)))
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(percent)
        if text:
            self.progress_label.setText(str(text))

    def _show_tab(self, index: int) -> None:
        if 0 <= index < self.tabs.count():
            self.tabs.setCurrentIndex(index)
        self.set_expanded(True)

    def show_results(self) -> None:
        """Switch to the 结果表 tab and expand the drawer."""
        self._show_tab(_RESULTS_TAB)

    def show_messages(self) -> None:
        """Switch to the 消息 tab and expand the drawer."""
        self._show_tab(_MESSAGES_TAB)

    def show_solver_log(self) -> None:
        """Switch to the 求解日志 tab and expand the drawer."""
        self._show_tab(_SOLVER_LOG_TAB)

    def show_progress(self) -> None:
        """Switch to the 进度 tab and expand the drawer."""
        self._show_tab(_PROGRESS_TAB)

    @property
    def results_widget(self) -> QWidget | None:
        """The results table widget mounted in the 结果表 tab, if any."""
        return self._results_widget

    def set_results_widget(self, widget: QWidget) -> None:
        """Mount or replace the results page while preserving the four-tab order."""
        old_page = self.tabs.widget(_RESULTS_TAB)
        self.tabs.removeTab(_RESULTS_TAB)
        if old_page is not None and old_page is not widget:
            old_page.hide()
        self.tabs.insertTab(_RESULTS_TAB, widget, "结果表")
        self._results_widget = widget
        self.tabs.setCurrentIndex(_RESULTS_TAB)


__all__ = ["ResultCenter"]
