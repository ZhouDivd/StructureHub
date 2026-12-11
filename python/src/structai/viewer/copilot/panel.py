"""PySide6 UI panel for the StructAI Viewer AI Copilot."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QResizeEvent
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from structai.viewer.copilot.controller import CopilotController, PendingApproval
from structai.viewer.copilot.providers import (
    PROVIDER_PRESETS,
    CopilotConfig,
    switch_provider_config,
)
from structai.viewer.copilot.settings_dialog import CopilotSettingsDialog
from structai.viewer.copilot.skills import BUILTIN_SKILLS, EngineeringSkill
from structai.viewer.copilot.styles import _build_panel_qss, build_panel_qss
from structai.viewer.copilot.widgets import (
    _ApprovalCard,
    _AssistantBubbleCard,
    _BubbleCard,
    _ComposerInput,
    _MarkdownBrowser,
    _ToolCallCard,
    _ToolStatusCard,
    _UserBubbleCard,
)

_MAX_FEED_WIDGETS = 80

_SHORT_PROVIDER_LABELS: dict[str, str] = {
    "openai": "GPT",
    "deepseek": "DeepSeek",
    "kimi": "Kimi",
    "glm": "GLM",
    "custom": "Custom",
}

_QUICK_PROMPTS: tuple[str, ...] = (
    "查最不利构件",
    "GB规范校核",
    "检查当前模型",
    "优化截面并重算",
)


class CopilotPanel(QFrame):
    """Dockable AI Copilot sidebar panel for the StructAI VTK Workbench."""

    closeRequested = Signal()
    actionTriggered = Signal(dict)

    def __init__(
        self,
        controller: CopilotController | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("copilotPanel")
        self.setMinimumWidth(300)
        self.setMaximumWidth(1200)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)

        self._controller: CopilotController | None = None
        self._busy = False
        self._light_theme = False
        self._active_assistant_bubble: _AssistantBubbleCard | None = None
        self._assistant_bubbles: list[_AssistantBubbleCard] = []
        self._tool_cards: dict[str, _ToolCallCard] = {}
        self._pending_approval_cards: list[_ApprovalCard] = []
        self.last_exported_log_path: Path | None = None

        self._build_ui()
        self.apply_theme(False)

        if controller is not None:
            self.bind_controller(controller)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # 1. Header bar
        header = QFrame(self)
        header.setObjectName("copilotHeader")
        header_layout = QVBoxLayout(header)
        header_layout.setContentsMargins(10, 8, 10, 8)
        header_layout.setSpacing(6)

        row1 = QHBoxLayout()
        row1.setSpacing(4)
        self.title_label = QLabel("AI Copilot", header)
        self.title_label.setObjectName("copilotTitleLabel")
        row1.addWidget(self.title_label, 1)

        self.settings_btn = QToolButton(header)
        self.settings_btn.setText("⚙")
        self.settings_btn.setToolTip("模型与 API 设置")
        self.settings_btn.clicked.connect(self._open_settings_dialog)
        row1.addWidget(self.settings_btn)

        self.log_btn = QPushButton("日志", header)
        self.log_btn.setToolTip("导出或复制完整对话日志（自动保存至 output/copilot_logs/）")
        self.log_menu = QMenu(self.log_btn)
        self.action_save_md_log = self.log_menu.addAction("保存完整对话日志 (.md)...")
        self.action_save_md_log.triggered.connect(lambda: self._save_full_transcript_dialog("md"))
        self.action_save_json_log = self.log_menu.addAction("保存结构化对话日志 (.json)...")
        self.action_save_json_log.triggered.connect(lambda: self._save_full_transcript_dialog("json"))
        self.action_copy_full_log = self.log_menu.addAction("复制完整对话内容 (Markdown)")
        self.action_copy_full_log.triggered.connect(self._copy_full_transcript)
        self.action_copy_diag = self.log_menu.addAction("复制精简诊断报告")
        self.action_copy_diag.triggered.connect(self._copy_diagnostics)
        self.log_menu.addSeparator()
        self.action_open_log_dir = self.log_menu.addAction("打开日志目录")
        self.action_open_log_dir.triggered.connect(self._open_log_directory)
        self.log_btn.setMenu(self.log_menu)
        self.diag_btn = self.log_btn
        row1.addWidget(self.log_btn)

        self.clear_btn = QPushButton("清空", header)
        self.clear_btn.setToolTip("清空对话历史")
        self.clear_btn.clicked.connect(self._on_clear_clicked)
        row1.addWidget(self.clear_btn)

        self.close_btn = QToolButton(header)
        self.close_btn.setText("×")
        self.close_btn.setToolTip("关闭 AI Copilot 面板")
        self.close_btn.clicked.connect(self.closeRequested.emit)
        row1.addWidget(self.close_btn)
        header_layout.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(6)
        self.provider_combo = QComboBox(header)
        for key, preset in PROVIDER_PRESETS.items():
            short = _SHORT_PROVIDER_LABELS.get(key, preset.label)
            self.provider_combo.addItem(short, key)
        self.provider_combo.currentIndexChanged.connect(self._on_quick_provider_changed)

        self.model_combo = QComboBox(header)
        self.model_combo.setEditable(True)
        self.model_combo.currentTextChanged.connect(self._on_quick_model_changed)

        row2.addWidget(self.provider_combo, 2)
        row2.addWidget(self.model_combo, 3)
        header_layout.addLayout(row2)

        row3 = QHBoxLayout()
        row3.setSpacing(6)
        self.skill_combo = QComboBox(header)
        self.skill_combo.setToolTip("选择工程 Skill 模板（默认按提问自动匹配）")
        self.skill_combo.addItem("技能: 自动匹配", "")
        for sk in BUILTIN_SKILLS:
            self.skill_combo.addItem(f"{sk.name} ({sk.level})", sk.skill_id)
        self.skill_combo.currentIndexChanged.connect(self._on_skill_combo_changed)

        self.skill_badge = QLabel("自动", header)
        self.skill_badge.setObjectName("copilotSkillBadge")
        self.skill_badge.setVisible(False)
        self.auto_approve_check = QCheckBox("免确认", header)
        self.auto_approve_check.setToolTip(
            "开启后建模脚本、Rhino 与分析工具自动连续执行（仍支持 Ctrl+Z 撤销）"
        )
        self.auto_approve_check.toggled.connect(self._on_auto_approve_toggled)
        self.web_search_check = QCheckBox("联网", header)
        self.web_search_check.setToolTip(
            "开启后 DeepSeek 等助手可调用 web_search / web_fetch 联网检索规范条文与工程资料"
        )
        self.web_search_check.toggled.connect(self._on_web_search_toggled)
        row3.addWidget(self.skill_combo, 1)
        row3.addWidget(self.skill_badge)
        row3.addWidget(self.web_search_check)
        row3.addWidget(self.auto_approve_check)
        header_layout.addLayout(row3)
        root.addWidget(header)

        # 2. Context strip
        context_bar = QFrame(self)
        context_bar.setObjectName("copilotContextBar")
        ctx_layout = QHBoxLayout(context_bar)
        ctx_layout.setContentsMargins(10, 5, 10, 5)
        self.context_label = QLabel("未加载模型 | 选中: 0 | model", context_bar)
        self.context_label.setObjectName("copilotContextLabel")
        self.context_label.setWordWrap(True)
        self.context_label.setMinimumWidth(0)
        ctx_layout.addWidget(self.context_label)
        root.addWidget(context_bar)

        # 3. Scrollable message feed
        self.feed_scroll = QScrollArea(self)
        self.feed_scroll.setObjectName("copilotFeedScroll")
        self.feed_scroll.setWidgetResizable(True)
        self.feed_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        if self.feed_scroll.viewport() is not None:
            self.feed_scroll.viewport().installEventFilter(self)

        self.feed_container = QWidget(self.feed_scroll)
        self.feed_container.setObjectName("copilotFeedContainer")
        self.feed_container.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.feed_container.setMinimumWidth(0)
        self.feed_layout = QVBoxLayout(self.feed_container)
        self.feed_layout.setContentsMargins(10, 10, 10, 10)
        self.feed_layout.setSpacing(8)

        self.empty_hint = QLabel(
            "向 AI Copilot 提问，例如查询最不利构件、运行 GB 规范校核、检查模型连接或生成参数化杆件。",
            self.feed_container,
        )
        self.empty_hint.setObjectName("copilotEmptyHint")
        self.empty_hint.setWordWrap(True)
        self.empty_hint.setMinimumWidth(0)
        self.feed_layout.addWidget(self.empty_hint)
        self.feed_layout.addStretch(1)

        self.feed_scroll.setWidget(self.feed_container)
        root.addWidget(self.feed_scroll, 1)

        # 4. Bottom composer
        composer = QWidget(self)
        comp_layout = QVBoxLayout(composer)
        comp_layout.setContentsMargins(10, 6, 10, 10)
        comp_layout.setSpacing(6)

        quick_row_1 = QHBoxLayout()
        quick_row_1.setSpacing(4)
        quick_row_2 = QHBoxLayout()
        quick_row_2.setSpacing(4)
        self.quick_prompt_buttons: list[QPushButton] = []
        for idx, prompt_text in enumerate(_QUICK_PROMPTS):
            btn = QPushButton(prompt_text, composer)
            btn.setObjectName("copilotQuickChip")
            btn.setProperty("chip", True)
            btn.clicked.connect(lambda _=False, t=prompt_text: self._on_quick_prompt(t))
            self.quick_prompt_buttons.append(btn)
            if idx < 2:
                quick_row_1.addWidget(btn)
            else:
                quick_row_2.addWidget(btn)
        quick_row_1.addStretch(1)
        quick_row_2.addStretch(1)
        comp_layout.addLayout(quick_row_1)
        comp_layout.addLayout(quick_row_2)

        input_row = QHBoxLayout()
        input_row.setSpacing(6)
        self.composer_input = _ComposerInput(composer)
        self.composer_input.submitRequested.connect(self._on_send_or_stop)
        self.send_btn = QPushButton("发送", composer)
        self.send_btn.setFixedHeight(60)
        self.send_btn.setMinimumWidth(58)
        self.send_btn.clicked.connect(self._on_send_or_stop)

        input_row.addWidget(self.composer_input, 1)
        input_row.addWidget(self.send_btn)
        comp_layout.addLayout(input_row)

        root.addWidget(composer)

    def bind_controller(self, controller: CopilotController) -> None:
        """Attach a CopilotController and connect all streaming/tool/approval signals."""
        if self._controller is controller:
            self._sync_from_controller()
            return

        if self._controller is not None:
            self._disconnect_controller(self._controller)

        self._controller = controller
        controller.userMessageAdded.connect(self._on_user_message_added)
        controller.assistantStreamStarted.connect(self._on_assistant_stream_started)
        controller.assistantDelta.connect(self._on_assistant_delta)
        controller.assistantReasoningDelta.connect(self._on_assistant_reasoning_delta)
        controller.assistantMessageFinished.connect(self._on_assistant_finished)
        controller.toolStatusChanged.connect(self._on_tool_status_changed)
        controller.approvalRequested.connect(self._on_approval_requested)
        controller.actionChipsReady.connect(self._on_action_chips_ready)
        controller.skillActivated.connect(self._on_skill_activated)
        controller.errorOccurred.connect(self._on_error_occurred)
        controller.busyChanged.connect(self._on_busy_changed)
        controller.contextUpdated.connect(self._on_context_updated)

        self._sync_from_controller()

    def _disconnect_controller(self, controller: CopilotController) -> None:
        signals = (
            (controller.userMessageAdded, self._on_user_message_added),
            (controller.assistantStreamStarted, self._on_assistant_stream_started),
            (controller.assistantDelta, self._on_assistant_delta),
            (controller.assistantReasoningDelta, self._on_assistant_reasoning_delta),
            (controller.assistantMessageFinished, self._on_assistant_finished),
            (controller.toolStatusChanged, self._on_tool_status_changed),
            (controller.approvalRequested, self._on_approval_requested),
            (controller.actionChipsReady, self._on_action_chips_ready),
            (controller.skillActivated, self._on_skill_activated),
            (controller.errorOccurred, self._on_error_occurred),
            (controller.busyChanged, self._on_busy_changed),
            (controller.contextUpdated, self._on_context_updated),
        )
        for sig, slot in signals:
            try:
                sig.disconnect(slot)
            except (RuntimeError, TypeError):
                pass

    def _sync_from_controller(self) -> None:
        if self._controller is None:
            return
        self._sync_header_combos(self._controller.config)
        self._on_busy_changed(self._controller.is_busy)
        self._controller.get_context_snapshot()

    def _sync_header_combos(self, config: CopilotConfig) -> None:
        self.provider_combo.blockSignals(True)
        idx = self.provider_combo.findData(config.provider)
        if idx >= 0:
            self.provider_combo.setCurrentIndex(idx)
        self.provider_combo.blockSignals(False)

        preset = PROVIDER_PRESETS.get(config.provider)
        models = list(preset.models) if preset else []
        self.model_combo.blockSignals(True)
        self.model_combo.clear()
        for m in models:
            self.model_combo.addItem(m)
        if config.model and self.model_combo.findText(config.model) < 0:
            self.model_combo.insertItem(0, config.model)
        if config.model:
            self.model_combo.setCurrentText(config.model)
        self.model_combo.blockSignals(False)

        if hasattr(self, "auto_approve_check"):
            self.auto_approve_check.blockSignals(True)
            self.auto_approve_check.setChecked(bool(getattr(config, "auto_approve_heavy", True)))
            self.auto_approve_check.blockSignals(False)
        if hasattr(self, "web_search_check"):
            self.web_search_check.blockSignals(True)
            self.web_search_check.setChecked(bool(getattr(config, "web_search_enabled", True)))
            self.web_search_check.blockSignals(False)

    def apply_theme(self, light: bool) -> None:
        """Apply light or dark styling consistent with themes.py."""
        self._light_theme = bool(light)
        self.setStyleSheet(build_panel_qss(self._light_theme))
        alive: list[_AssistantBubbleCard] = []
        for bubble in self._assistant_bubbles:
            try:
                bubble.apply_theme(self._light_theme)
                alive.append(bubble)
            except RuntimeError:
                pass
        self._assistant_bubbles = alive
        for key, card in list(self._tool_cards.items()):
            try:
                card.apply_theme(self._light_theme)
            except RuntimeError:
                del self._tool_cards[key]

    def _on_skill_combo_changed(self) -> None:
        if self._controller is None:
            return
        sid = str(self.skill_combo.currentData() or "")
        self._controller.set_pinned_skill(sid or None)

    def _on_skill_activated(self, skill: object) -> None:
        if isinstance(skill, EngineeringSkill):
            self.skill_badge.setText(f"{skill.level} · {skill.name[:10]}")
            self.skill_badge.setToolTip(f"{skill.name}\n{skill.description}")
            self.skill_badge.setVisible(True)
        else:
            self.skill_badge.setVisible(False)

    # ------------------------------------------------------------------
    # UI event handlers
    # ------------------------------------------------------------------

    def _on_quick_provider_changed(self) -> None:
        if self._controller is None:
            return
        old = self._controller.config
        key = str(self.provider_combo.currentData() or "openai")
        updated = switch_provider_config(old, key)
        self._controller.set_config(updated, persist=self._controller.persist_config)
        self._sync_header_combos(updated)

    def _on_auto_approve_toggled(self, checked: bool) -> None:
        if self._controller is None:
            return
        updated = self._controller.config.model_copy(update={"auto_approve_heavy": bool(checked)})
        self._controller.set_config(updated, persist=self._controller.persist_config)

    def _on_web_search_toggled(self, checked: bool) -> None:
        if self._controller is None:
            return
        updated = self._controller.config.model_copy(update={"web_search_enabled": bool(checked)})
        self._controller.set_config(updated, persist=self._controller.persist_config)

    def _on_quick_model_changed(self, text: str) -> None:
        if self._controller is None:
            return
        model_name = text.strip()
        if not model_name or model_name == self._controller.config.model:
            return
        updated = self._controller.config.model_copy(update={"model": model_name})
        self._controller.set_config(updated, persist=self._controller.persist_config)
        self._sync_header_combos(updated)

    def _open_settings_dialog(self) -> None:
        base_cfg = self._controller.config if self._controller is not None else CopilotConfig()
        dlg = CopilotSettingsDialog(base_cfg, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            new_cfg = dlg.build_config()
            if self._controller is not None:
                self._controller.set_config(new_cfg, persist=self._controller.persist_config)
            self._sync_header_combos(new_cfg)

    def _flash_log_button(self, label: str) -> None:
        self.log_btn.setText(label)

        def _restore() -> None:
            try:
                self.log_btn.setText("日志")
            except RuntimeError:
                pass

        QTimer.singleShot(1800, _restore)

    def save_transcript_to_path(self, target_path: str | Path, *, fmt: str | None = None) -> Path | None:
        """Export the full redacted Copilot transcript to an explicit file path."""
        if self._controller is None:
            return None
        saved = self._controller.save_full_transcript(target_path, fmt=fmt)
        self.last_exported_log_path = saved
        self.log_btn.setToolTip(f"最近导出日志: {saved}")
        self._flash_log_button("已保存")
        return saved

    def _save_full_transcript_dialog(self, default_fmt: str = "md") -> None:
        if self._controller is None:
            return
        log_dir = self._controller.get_log_directory()
        log_dir.mkdir(parents=True, exist_ok=True)
        default_name = f"copilot_log_{self._controller.session_id}.{default_fmt}"
        filters = (
            "JSON 结构化日志 (*.json);;Markdown 对话日志 (*.md)"
            if default_fmt == "json"
            else "Markdown 对话日志 (*.md);;JSON 结构化日志 (*.json)"
        )
        chosen, _ = QFileDialog.getSaveFileName(
            self,
            "保存完整 AI Copilot 对话日志",
            str(log_dir / default_name),
            filters,
        )
        if chosen:
            self.save_transcript_to_path(chosen)

    def _copy_full_transcript(self) -> None:
        if self._controller is None:
            return
        text = self._controller.export_full_transcript_markdown()
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(text)
        self._flash_log_button("已复制")

    def _copy_diagnostics(self) -> None:
        if self._controller is None:
            return
        text = self._controller.export_diagnostic_text()
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(text)
        self._flash_log_button("已复制")

    def _open_log_directory(self) -> None:
        if self._controller is None:
            return
        log_dir = self._controller.get_log_directory()
        log_dir.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(log_dir.resolve())))

    def _on_clear_clicked(self) -> None:
        if self._controller is not None:
            self._controller.clear_history()
        self._clear_feed_widgets()

    def _on_quick_prompt(self, text: str) -> None:
        if (
            self._controller is not None
            and not self._busy
            and not self.composer_input.toPlainText().strip()
        ):
            self._controller.send_user_message(text)
            return
        self.composer_input.setPlainText(text)
        self.composer_input.setFocus()

    def _on_send_or_stop(self) -> None:
        if self._controller is None:
            return
        if self._busy:
            self._controller.cancel()
            return
        text = self.composer_input.toPlainText().strip()
        if not text:
            return
        self.composer_input.clear()
        self._controller.send_user_message(text)

    # ------------------------------------------------------------------
    # Controller signal slots
    # ------------------------------------------------------------------

    def _on_user_message_added(self, text: str) -> None:
        bubble = _UserBubbleCard(text, self.feed_container)
        self._append_feed_widget(bubble)

    def _on_assistant_stream_started(self) -> None:
        bubble = _AssistantBubbleCard("", light=self._light_theme, parent=self.feed_container)
        self._active_assistant_bubble = bubble
        self._assistant_bubbles.append(bubble)
        self._append_feed_widget(bubble)

    def _on_assistant_delta(self, delta: str) -> None:
        if self._active_assistant_bubble is None:
            self._on_assistant_stream_started()
        if self._active_assistant_bubble is not None:
            self._active_assistant_bubble.append_text(delta)
            self._schedule_scroll_to_bottom()

    def _on_assistant_reasoning_delta(self, delta: str) -> None:
        if not delta:
            return
        if self._active_assistant_bubble is None:
            self._on_assistant_stream_started()
        if self._active_assistant_bubble is not None:
            self._active_assistant_bubble.append_reasoning(delta)
            self._schedule_scroll_to_bottom()

    def _on_assistant_finished(self, final_text: str) -> None:
        bubble = self._active_assistant_bubble
        self._active_assistant_bubble = None
        if bubble is None:
            if final_text.strip():
                bubble = _AssistantBubbleCard(
                    final_text, light=self._light_theme, parent=self.feed_container
                )
                self._assistant_bubbles.append(bubble)
                self._append_feed_widget(bubble)
            return

        if not final_text.strip() and not bubble.reasoning_text().strip():
            if bubble in self._assistant_bubbles:
                self._assistant_bubbles.remove(bubble)
            self.feed_layout.removeWidget(bubble)
            bubble.deleteLater()
        else:
            if final_text.strip():
                bubble.set_text(final_text)
            QTimer.singleShot(0, self._sync_feed_widths)
            self._schedule_scroll_to_bottom()

    def _on_tool_status_changed(self, tool_name: str, status: str, data: dict[str, Any]) -> None:
        call_id = str(data.get("call_id") or f"{tool_name}_{len(self._tool_cards)}")
        card = self._tool_cards.get(call_id)
        if card is None:
            card = _ToolCallCard(tool_name, self.feed_container, light=self._light_theme)
            self._tool_cards[call_id] = card
            self._append_feed_widget(card)
        summary = str(data.get("summary") or "")
        card.update_status(status, summary)
        self._schedule_scroll_to_bottom()

    def _on_approval_requested(self, pending: object) -> None:
        if not isinstance(pending, PendingApproval) or self._controller is None:
            return
        card = _ApprovalCard(
            pending,
            on_approve=self._controller.approve_pending,
            on_reject=self._controller.reject_pending,
            parent=self.feed_container,
        )
        self._pending_approval_cards.append(card)
        self._append_feed_widget(card)

    def _on_action_chips_ready(self, chips: list[dict[str, Any]]) -> None:
        if not chips:
            return
        row_widget = QWidget(self.feed_container)
        row_layout = QHBoxLayout(row_widget)
        row_layout.setContentsMargins(0, 2, 0, 2)
        row_layout.setSpacing(6)

        for chip in chips:
            label = str(chip.get("label") or chip.get("type") or "操作")
            btn = QPushButton(label, row_widget)
            btn.setObjectName("copilotChipBtn")
            btn.setProperty("chip", True)
            payload = dict(chip)
            btn.clicked.connect(lambda _=False, c=payload: self.actionTriggered.emit(c))
            row_layout.addWidget(btn)

        row_layout.addStretch(1)
        self._append_feed_widget(row_widget)

    def _on_error_occurred(self, message: str) -> None:
        card = QFrame(self.feed_container)
        card.setObjectName("copilotErrorCard")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(10, 8, 10, 8)
        lbl = QLabel(message, card)
        lbl.setObjectName("copilotErrorText")
        lbl.setWordWrap(True)
        lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(lbl)
        self._append_feed_widget(card)

    def _on_busy_changed(self, busy: bool) -> None:
        self._busy = busy
        self.send_btn.setText("停止" if busy else "发送")
        if not busy:
            for card in self._pending_approval_cards:
                card.mark_resolved("已结束")
            self._pending_approval_cards.clear()

    def _on_context_updated(self, snapshot: dict[str, Any]) -> None:
        model_label = snapshot.get("model_filename") or snapshot.get("model_name") or "未加载模型"
        sel_count = snapshot.get("selection_count", 0)
        mode = snapshot.get("mode", "model")
        case = snapshot.get("active_case") or ""
        mode_part = f"{mode}/{case}" if case else f"{mode}"
        self.context_label.setText(f"{model_label} | 选中: {sel_count} | {mode_part}")

    # ------------------------------------------------------------------
    # Feed helpers
    # ------------------------------------------------------------------

    def _append_feed_widget(self, widget: QWidget) -> None:
        self.empty_hint.setVisible(False)
        insert_idx = max(0, self.feed_layout.count() - 1)
        self.feed_layout.insertWidget(insert_idx, widget)
        self._prune_feed_widgets()
        self._sync_feed_widths()
        self._schedule_scroll_to_bottom()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt naming
        vp = self.feed_scroll.viewport() if hasattr(self, "feed_scroll") else None
        if watched is vp and event.type() == QEvent.Type.Resize:
            self._sync_feed_widths()
        return super().eventFilter(watched, event)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt naming
        super().resizeEvent(event)
        self._sync_feed_widths()

    def _sync_feed_widths(self) -> None:
        vp = self.feed_scroll.viewport() if hasattr(self, "feed_scroll") else None
        vp_w = vp.width() if vp is not None else 0
        if vp_w <= 20:
            vp_w = max(240, self.width() - 4)
        self.feed_container.setMaximumWidth(vp_w)
        card_w = max(180, vp_w - 20)
        for idx in range(self.feed_layout.count()):
            item = self.feed_layout.itemAt(idx)
            w = item.widget() if item is not None else None
            if isinstance(w, _AssistantBubbleCard):
                w.sync_width(card_w)

    def _prune_feed_widgets(self) -> None:
        """Keep at most _MAX_FEED_WIDGETS cards in the feed layout."""
        card_indices = [
            idx
            for idx in range(self.feed_layout.count())
            if (it := self.feed_layout.itemAt(idx)) is not None
            and it.widget() is not None
            and it.widget() is not self.empty_hint
        ]
        excess = len(card_indices) - _MAX_FEED_WIDGETS
        for _ in range(max(0, excess)):
            target_idx = next(
                (
                    idx
                    for idx in range(self.feed_layout.count())
                    if (it := self.feed_layout.itemAt(idx)) is not None
                    and it.widget() is not None
                    and it.widget() is not self.empty_hint
                ),
                None,
            )
            if target_idx is None:
                break
            item = self.feed_layout.takeAt(target_idx)
            w = item.widget() if item is not None else None
            if w is None:
                continue
            if isinstance(w, _AssistantBubbleCard) and w in self._assistant_bubbles:
                self._assistant_bubbles.remove(w)
            if w is self._active_assistant_bubble:
                self._active_assistant_bubble = None
            for key, card in list(self._tool_cards.items()):
                if card is w:
                    del self._tool_cards[key]
            if w in self._pending_approval_cards:
                self._pending_approval_cards.remove(w)  # type: ignore[arg-type]
            w.deleteLater()

    def _clear_feed_widgets(self) -> None:
        self._active_assistant_bubble = None
        self._assistant_bubbles.clear()
        self._tool_cards.clear()
        self._pending_approval_cards.clear()

        # Preserve empty_hint (index 0) and trailing stretch (last item)
        for idx in reversed(range(self.feed_layout.count())):
            item = self.feed_layout.itemAt(idx)
            w = item.widget() if item is not None else None
            if w is not None and w is not self.empty_hint:
                self.feed_layout.takeAt(idx)
                w.deleteLater()

        self.empty_hint.setVisible(True)

    def _schedule_scroll_to_bottom(self) -> None:
        QTimer.singleShot(0, self._scroll_to_bottom)

    def _scroll_to_bottom(self) -> None:
        bar = self.feed_scroll.verticalScrollBar()
        if bar is not None:
            bar.setValue(bar.maximum())


__all__ = [
    "CopilotPanel",
    "CopilotSettingsDialog",
    "_ApprovalCard",
    "_AssistantBubbleCard",
    "_BubbleCard",
    "_ComposerInput",
    "_MarkdownBrowser",
    "_ToolCallCard",
    "_ToolStatusCard",
    "_UserBubbleCard",
    "_build_panel_qss",
    "build_panel_qss",
]
