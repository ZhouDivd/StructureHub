"""Tabbed bottom result center: messages, results table, solver log, progress.

``ResultCenter`` extends :class:`~structai.viewer.chrome_widgets.CollapsibleBottomDrawer`
so existing callers keep the familiar ``append_log`` / ``clear_logs`` /
``log_view`` / ``latest_label`` / ``toggle`` / ``set_expanded`` /
``is_expanded`` / ``toggleViewAction`` compatibility surface, while the drawer
body becomes a four-tab notebook with Light Modern Engineering UI styling.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QSize, Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from structai.viewer.chrome_widgets import CollapsibleBottomDrawer
from structai.viewer.svg_icons import stateful_svg_icon, svg_icon
from structai.viewer.themes import get_theme_tokens

# Fixed tab indices.
_MESSAGES_TAB = 0
_RESULTS_TAB = 1
_SOLVER_LOG_TAB = 2
_PROGRESS_TAB = 3

_TAB_SPECS: tuple[tuple[str, str], ...] = (
    ("消息", "messages"),
    ("结果表", "table"),
    ("求解日志", "solver_log"),
    ("进度", "progress"),
)


class ResultCenter(CollapsibleBottomDrawer):
    """Collapsible bottom drawer with message / results / solver-log / progress tabs."""

    def __init__(
        self,
        results_widget: QWidget | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("bottomDrawer")
        self._results_widget = results_widget
        self._light_theme: bool = False
        self._applying_theme: bool = False
        self._message_count: int = 0

        body_layout = self.body.layout()
        # Detach the base-class plain log view; it becomes the solver-log tab page
        # so the inherited ``log_view`` reference stays valid for old callers.
        body_layout.removeWidget(self.log_view)
        self.log_view.setMaximumHeight(16777215)

        self.tabs = QTabWidget(self.body)
        self.tabs.setDocumentMode(True)
        self.tabs.setTabsClosable(False)
        self.stack = self.tabs  # compatibility alias

        # Tab 1: free-form status messages.
        self.messages_view = QPlainTextEdit(self.tabs)
        self.messages_view.setReadOnly(True)
        self.messages_view.setPlaceholderText("暂无消息")
        self.messages_panel = self.messages_view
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
        self.log_panel = self.log_view
        self.tabs.addTab(self.log_view, "求解日志")

        # Tab 4: progress bar + status label.
        self.progress_panel = QWidget(self.tabs)
        progress_layout = QVBoxLayout(self.progress_panel)
        progress_layout.setContentsMargins(8, 8, 8, 8)
        progress_layout.setSpacing(6)
        self.progress_bar = QProgressBar(self.progress_panel)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_label = QLabel("就绪", self.progress_panel)
        progress_layout.addWidget(self.progress_bar)
        progress_layout.addWidget(self.progress_label)
        self.tabs.addTab(self.progress_panel, "进度")

        body_layout.addWidget(self.tabs)
        self.tabs.tabBar().hide()

        # Header bar (32px) with SVG tab buttons, message count badge, and expand button.
        self.header_bar.setFixedHeight(32)
        header_layout = self.header_bar.layout()
        if isinstance(header_layout, QHBoxLayout):
            header_layout.setContentsMargins(8, 0, 8, 0)
            header_layout.setSpacing(4)

        self.header_buttons: list[QPushButton] = []
        self.msg_count_badge = QLabel("0", self.header_bar)
        self.msg_count_badge.setObjectName("resultMsgCountBadge")
        self.msg_count_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)

        insert_pos = 1
        for index, (title, _icon_name) in enumerate(_TAB_SPECS):
            button = QPushButton(title, self.header_bar)
            button.setObjectName("resultCenterTabButton")
            button.setCheckable(True)
            button.setFixedHeight(30)
            button.setIconSize(QSize(14, 14))
            button.clicked.connect(lambda _checked=False, i=index: self._show_tab(i))
            header_layout.insertWidget(insert_pos, button)
            insert_pos += 1
            self.header_buttons.append(button)
            if index == _MESSAGES_TAB:
                header_layout.insertWidget(insert_pos, self.msg_count_badge)
                insert_pos += 1

        self.expand_btn = QToolButton(self.header_bar)
        self.expand_btn.setObjectName("resultExpandBtn")
        self.expand_btn.setFixedSize(24, 24)
        self.expand_btn.setIconSize(QSize(14, 14))
        self.expand_btn.setAutoRaise(True)
        self.expand_btn.setToolTip("展开 / 收起结果中心 (Alt+2)")
        self.expand_btn.clicked.connect(self.toggle)
        header_layout.addWidget(self.expand_btn)

        self.tabs.currentChanged.connect(self._sync_header_buttons)
        self._sync_header_buttons(self.tabs.currentIndex())
        self.apply_icon_theme(False)

    # ------------------------------------------------------------------
    # Internal state & theming
    # ------------------------------------------------------------------
    def _sync_header_buttons(self, index: int) -> None:
        for idx, button in enumerate(self.header_buttons):
            button.setChecked(idx == index)

    def _update_expand_visual(self) -> None:
        tokens = get_theme_tokens(self._light_theme)
        expanded = self.is_expanded()
        self.toggle_btn.setText("▾ 结果中心" if expanded else "▸ 结果中心")
        icon_name = "chevron_down" if expanded else "chevron_up"
        self.expand_btn.setIcon(svg_icon(icon_name, color=tokens["text3"], size=14))

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt naming
        super().changeEvent(event)
        if event.type() == QEvent.Type.StyleChange and not self._applying_theme:
            win = self.window()
            qss = win.styleSheet() if win is not None else ""
            light = "#eef1f6" in qss
            if light != self._light_theme:
                self.apply_icon_theme(light)

    def apply_icon_theme(self, light: bool) -> None:
        """Refresh tab and expand SVG icons for light/dark themes."""
        self._applying_theme = True
        try:
            self._light_theme = bool(light)
            tokens = get_theme_tokens(self._light_theme)
            for button, (_title, icon_name) in zip(self.header_buttons, _TAB_SPECS):
                button.setIcon(stateful_svg_icon(icon_name, light=self._light_theme, size=14))
                button.setIconSize(QSize(14, 14))
            self.latest_label.setStyleSheet(
                f"color: {tokens['text3']}; background: transparent;"
            )
            self._update_expand_visual()
        finally:
            self._applying_theme = False

    def set_expanded(self, expanded: bool) -> None:
        super().set_expanded(expanded)
        self._update_expand_visual()

    def toggle_expanded(self) -> None:
        """Alias for :meth:`toggle`."""
        self.toggle()

    def body_height(self) -> int:
        """Return the current visible body height (0 when collapsed)."""
        if not self.is_expanded():
            return 0
        return self.body.height() or self.body.sizeHint().height()

    # ------------------------------------------------------------------
    # Message counter helpers
    # ------------------------------------------------------------------
    def set_message_count(self, count: int) -> None:
        """Set the numeric badge shown beside the 消息 tab."""
        self._message_count = max(0, int(count))
        self.msg_count_badge.setText(str(self._message_count))

    def increment_message_count(self) -> None:
        """Increment the numeric badge shown beside the 消息 tab by one."""
        self.set_message_count(self._message_count + 1)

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
        self.increment_message_count()
        self._refresh_latest_label(text)

    def clear_logs(self) -> None:
        """Clear messages, solver log, and reset the header preview and count."""
        self.messages_view.clear()
        self.log_view.clear()
        self.set_message_count(0)
        self._latest_full_text = "就绪"
        self._update_latest_elide()

    # ------------------------------------------------------------------
    # Tab-specific API
    # ------------------------------------------------------------------
    def append_message(self, message: str) -> None:
        """Append a free-form status message to the 消息 tab."""
        text = str(message).rstrip("\r\n")
        self.messages_view.appendPlainText(text)
        self.increment_message_count()
        self._refresh_latest_label(text)

    def add_message(self, message: str) -> None:
        """Alias for :meth:`append_message`."""
        self.append_message(message)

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

    def set_tab(self, index: int, *, expand: bool = True) -> None:
        """Select a tab by index and optionally expand the drawer."""
        if 0 <= index < self.tabs.count():
            self.tabs.setCurrentIndex(index)
        if expand:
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

    def attach_table_widget(self, widget: QWidget) -> None:
        """Alias for :meth:`set_results_widget`."""
        self.set_results_widget(widget)


__all__ = ["ResultCenter"]
