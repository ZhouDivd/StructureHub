"""Reusable feed card and input widgets for the AI Copilot sidebar panel."""

from __future__ import annotations

import math
from typing import Any

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QKeyEvent, QResizeEvent, QTextOption
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from structai.viewer.copilot.controller import PendingApproval
from structai.viewer.copilot.markdown_render import render_markdown_to_html
from structai.viewer.themes import get_theme_tokens


class _ComposerInput(QPlainTextEdit):
    """Multi-line prompt editor that submits on Enter and inserts newline on Shift+Enter."""

    submitRequested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("copilotComposerInput")
        self.setPlaceholderText("输入工程问题或建模指令 (Enter 发送, Shift+Enter 换行)...")
        self.setFixedHeight(60)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            modifiers = event.modifiers()
            if not (
                modifiers
                & (
                    Qt.KeyboardModifier.ShiftModifier
                    | Qt.KeyboardModifier.ControlModifier
                    | Qt.KeyboardModifier.AltModifier
                )
            ):
                self.submitRequested.emit()
                event.accept()
                return
        super().keyPressEvent(event)


class _BubbleCard(QFrame):
    """Simple rounded chat message bubble with selectable, wrapped text."""

    def __init__(self, object_name: str, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName(object_name)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(0)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(4)

        self.label = QLabel(text, self)
        self.label.setWordWrap(True)
        self.label.setMinimumWidth(0)
        self.label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.label)
        self._text = text

    def append_text(self, delta: str) -> None:
        self._text += delta
        self.label.setText(self._text)

    def set_text(self, text: str) -> None:
        self._text = text
        self.label.setText(text)

    def text(self) -> str:
        return self._text


class _UserBubbleCard(_BubbleCard):
    """Rounded user message bubble styled as ``copilotBubbleUser``."""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__("copilotBubbleUser", text, parent)


class _MarkdownBrowser(QTextBrowser):
    """Auto-sizing HTML/Markdown browser embedded cleanly inside assistant bubbles."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("copilotMarkdownBrowser")
        self.setOpenExternalLinks(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(0)
        self.setLineWrapMode(QTextBrowser.LineWrapMode.WidgetWidth)
        self.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.document().setDocumentMargin(2)
        self._raw_text = ""
        self._light = False
        self._last_html = ""
        self._avail_width = 0
        self._sync_height()

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt naming
        return QSize(0, max(0, self.minimumHeight()))

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt naming
        w = max(120, self._avail_width or self.width() or 240)
        return QSize(w, max(0, self.height()))

    def sync_width(self, width_px: int) -> None:
        self._avail_width = max(120, int(width_px))
        self._sync_height()

    def set_markdown(self, text: str, *, light: bool) -> None:
        self._raw_text = text
        self._light = light
        rendered = render_markdown_to_html(text, light=light)
        self._last_html = rendered
        if rendered:
            self.setHtml(rendered)
        else:
            self.clear()
        self._sync_height()

    def html(self) -> str:
        return self._last_html

    def _sync_height(self) -> None:
        vp_w = self.viewport().width() if self.viewport() is not None else 0
        if vp_w > 20 and self._avail_width > 20:
            avail_w = min(vp_w, self._avail_width)
        elif vp_w > 20:
            avail_w = vp_w
        elif self._avail_width > 20:
            avail_w = self._avail_width
        else:
            avail_w = max(160, self.width() or 260)
        doc = self.document()
        doc.setTextWidth(float(avail_w))
        h = int(math.ceil(doc.size().height())) + 6
        self.setFixedHeight(max(22 if self._raw_text.strip() else 0, h))
        self.updateGeometry()

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt naming
        super().resizeEvent(event)
        self._sync_height()


class _AssistantBubbleCard(QFrame):
    """Assistant bubble supporting collapsible reasoning and styled Markdown output."""

    def __init__(self, text: str = "", *, light: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("copilotBubbleAssistant")
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(0)
        self._text = ""
        self._reasoning = ""
        self._light = light

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(6)

        self.reasoning_toggle_btn = QPushButton("思考过程 ▸", self)
        self.reasoning_toggle_btn.setObjectName("copilotReasoningToggle")
        self.reasoning_toggle_btn.setMinimumWidth(0)
        self.reasoning_toggle_btn.setCheckable(True)
        self.reasoning_toggle_btn.setChecked(False)
        self.reasoning_toggle_btn.setVisible(False)
        self.reasoning_toggle_btn.toggled.connect(self._on_reasoning_toggled)
        layout.addWidget(self.reasoning_toggle_btn)

        self.reasoning_label = QLabel("", self)
        self.reasoning_label.setObjectName("copilotReasoningLabel")
        self.reasoning_label.setWordWrap(True)
        self.reasoning_label.setMinimumWidth(0)
        self.reasoning_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.reasoning_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.reasoning_label.setVisible(False)
        layout.addWidget(self.reasoning_label)

        self.browser = _MarkdownBrowser(self)
        layout.addWidget(self.browser)

        if text:
            self.set_text(text)

    def sync_width(self, card_width: int) -> None:
        self.browser.sync_width(max(120, int(card_width) - 20))

    def _on_reasoning_toggled(self, expanded: bool) -> None:
        self.reasoning_label.setVisible(bool(expanded and self._reasoning))
        self._refresh_reasoning_toggle_text()

    def _refresh_reasoning_toggle_text(self) -> None:
        arrow = "▾" if self.reasoning_toggle_btn.isChecked() else "▸"
        n_chars = len(self._reasoning)
        self.reasoning_toggle_btn.setText(f"思考过程 ({n_chars} 字) {arrow}")

    def append_reasoning(self, delta: str) -> None:
        if not delta:
            return
        self._reasoning += delta
        self.reasoning_label.setText(self._reasoning)
        self.reasoning_toggle_btn.setVisible(True)
        self._refresh_reasoning_toggle_text()
        if self.reasoning_toggle_btn.isChecked():
            self.reasoning_label.setVisible(True)

    def append_text(self, delta: str) -> None:
        self._text += delta
        self.browser.set_markdown(self._text, light=self._light)

    def set_text(self, text: str) -> None:
        self._text = text
        self.browser.set_markdown(self._text, light=self._light)

    def apply_theme(self, light: bool) -> None:
        self._light = bool(light)
        self.browser.set_markdown(self._text, light=self._light)

    def text(self) -> str:
        return self._text

    def reasoning_text(self) -> str:
        return self._reasoning

    def rendered_html(self) -> str:
        return self.browser.html()


class _ToolCallCard(QFrame):
    """Compact tool execution status card updated in place."""

    def __init__(
        self,
        tool_name: str,
        parent: QWidget | None = None,
        *,
        light: bool = False,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("copilotToolCard")
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(0)
        self._light = bool(light)
        self._last_status = "running"

        layout = QVBoxLayout(self)
        layout.setContentsMargins(9, 6, 9, 6)
        layout.setSpacing(3)

        top = QHBoxLayout()
        top.setSpacing(6)
        self.name_label = QLabel(f"工具 · {tool_name}", self)
        self.name_label.setMinimumWidth(0)
        self.name_label.setStyleSheet("font-weight: 600; font-size: 11px;")
        self.status_label = QLabel("执行中...", self)
        accent = get_theme_tokens(self._light)["accent"]
        self.status_label.setStyleSheet(f"font-size: 11px; color: {accent};")
        top.addWidget(self.name_label, 1)
        top.addWidget(self.status_label)
        layout.addLayout(top)

        self.summary_label = QLabel("", self)
        self.summary_label.setWordWrap(True)
        self.summary_label.setMinimumWidth(0)
        self.summary_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.summary_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.summary_label.setStyleSheet("font-size: 11px;")
        self.summary_label.setVisible(False)
        layout.addWidget(self.summary_label)

    def apply_theme(self, light: bool) -> None:
        self._light = bool(light)
        self.update_status(self._last_status)

    def update_status(self, status: str, summary: str = "") -> None:
        self._last_status = status
        tokens = get_theme_tokens(self._light)
        badge_map = {
            "running": ("执行中...", tokens["accent"]),
            "done": ("完成", tokens["status_ok_fg"] if self._light else "#4ade80"),
            "error": ("失败", tokens["status_err_fg"] if self._light else "#f87171"),
            "rejected": ("已取消", tokens["status_warn_fg"] if self._light else "#fbbf24"),
        }
        text, color = badge_map.get(status, (status, tokens["text_muted"]))
        self.status_label.setText(text)
        self.status_label.setStyleSheet(f"font-size: 11px; font-weight: 600; color: {color};")
        if summary:
            self.summary_label.setText(summary)
            self.summary_label.setVisible(True)


_ToolStatusCard = _ToolCallCard


class _ApprovalCard(QFrame):
    """Inline approval prompt card for heavy tool executions."""

    def __init__(
        self,
        pending: PendingApproval,
        on_approve: Any,
        on_reject: Any,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("copilotApprovalCard")
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(0)
        self._resolved = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(6)

        header = QLabel(f"待确认高风险操作: {pending.tool_name}", self)
        header.setWordWrap(True)
        header.setMinimumWidth(0)
        header.setStyleSheet("font-weight: 700;")
        layout.addWidget(header)

        self.preview_edit = QPlainTextEdit(self)
        self.preview_edit.setReadOnly(True)
        self.preview_edit.setPlainText(pending.preview_text)
        self.preview_edit.setMaximumHeight(150)
        layout.addWidget(self.preview_edit)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)
        self.status_label = QLabel("", self)
        self.status_label.setVisible(False)

        self.approve_btn = QPushButton("确认执行", self)
        self.reject_btn = QPushButton("取消", self)
        self.approve_btn.clicked.connect(lambda: self._resolve(True, on_approve))
        self.reject_btn.clicked.connect(lambda: self._resolve(False, on_reject))

        btn_row.addWidget(self.status_label, 1)
        btn_row.addWidget(self.reject_btn)
        btn_row.addWidget(self.approve_btn)
        layout.addLayout(btn_row)

    def _resolve(self, approved: bool, callback: Any) -> None:
        if self._resolved:
            return
        self.mark_resolved("已确认执行" if approved else "已取消")
        callback()

    def mark_resolved(self, label: str) -> None:
        if self._resolved:
            return
        self._resolved = True
        self.approve_btn.setEnabled(False)
        self.reject_btn.setEnabled(False)
        self.status_label.setText(label)
        self.status_label.setVisible(True)


__all__ = [
    "_ApprovalCard",
    "_AssistantBubbleCard",
    "_BubbleCard",
    "_ComposerInput",
    "_MarkdownBrowser",
    "_ToolCallCard",
    "_ToolStatusCard",
    "_UserBubbleCard",
]
