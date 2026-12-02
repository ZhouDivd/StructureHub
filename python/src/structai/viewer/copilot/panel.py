"""PySide6 UI panel and settings dialog for the StructAI Viewer AI Copilot."""

from __future__ import annotations

import math
import threading
from typing import Any

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QKeyEvent, QResizeEvent
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QTextBrowser,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from structai.viewer.copilot.controller import CopilotController, PendingApproval
from structai.viewer.copilot.llm_client import OpenAICompatClient
from structai.viewer.copilot.markdown_render import render_markdown_to_html
from structai.viewer.copilot.providers import (
    PROVIDER_PRESETS,
    CopilotConfig,
    load_provider_profile,
    switch_provider_config,
)
from structai.viewer.copilot.skills import BUILTIN_SKILLS, EngineeringSkill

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


def _build_panel_qss(light: bool) -> str:
    """Return scoped QSS rules for CopilotPanel in light or dark mode."""
    if light:
        t = {
            "panel_bg": "#f8fafc",
            "panel_border": "#cbd5e1",
            "header_bg": "#ffffff",
            "context_bg": "#f1f5f9",
            "text": "#0f172a",
            "muted": "#475569",
            "accent": "#0284c7",
            "accent_soft": "#e0f2fe",
            "user_bg": "#e0f2fe",
            "user_border": "#7dd3fc",
            "assistant_bg": "#ffffff",
            "assistant_border": "#e2e8f0",
            "tool_bg": "#f1f5f9",
            "tool_border": "#cbd5e1",
            "approval_bg": "#fffbeb",
            "approval_border": "#f59e0b",
            "error_bg": "#fef2f2",
            "error_border": "#ef4444",
            "error_text": "#b91c1c",
            "chip_bg": "#ffffff",
            "chip_border": "#cbd5e1",
            "input_bg": "#ffffff",
        }
    else:
        t = {
            "panel_bg": "#0f141c",
            "panel_border": "#1c2636",
            "header_bg": "#131924",
            "context_bg": "#161e2b",
            "text": "#e6edf3",
            "muted": "#94a3b8",
            "accent": "#38bdf8",
            "accent_soft": "#1e3a5f",
            "user_bg": "#17324d",
            "user_border": "#2563eb",
            "assistant_bg": "#131924",
            "assistant_border": "#283548",
            "tool_bg": "#161e2b",
            "tool_border": "#283548",
            "approval_bg": "#241d12",
            "approval_border": "#d97706",
            "error_bg": "#2b1418",
            "error_border": "#dc2626",
            "error_text": "#fca5a5",
            "chip_bg": "#1c2636",
            "chip_border": "#283548",
            "input_bg": "#0f141c",
        }

    return f"""
QFrame#copilotPanel {{
    background-color: {t["panel_bg"]};
    border-left: 1px solid {t["panel_border"]};
    color: {t["text"]};
}}
QFrame#copilotHeader {{
    background-color: {t["header_bg"]};
    border-bottom: 1px solid {t["panel_border"]};
}}
QFrame#copilotContextBar {{
    background-color: {t["context_bg"]};
    border-bottom: 1px solid {t["panel_border"]};
}}
QLabel#copilotTitleLabel {{
    font-weight: 700;
    font-size: 13px;
    color: {t["accent"]};
}}
QLabel#copilotContextLabel {{
    color: {t["muted"]};
    font-size: 11px;
}}
QScrollArea#copilotFeedScroll, QWidget#copilotFeedContainer {{
    background-color: {t["panel_bg"]};
    border: none;
}}
QFrame#copilotBubbleUser {{
    background-color: {t["user_bg"]};
    border: 1px solid {t["user_border"]};
    border-radius: 10px;
}}
QFrame#copilotBubbleAssistant {{
    background-color: {t["assistant_bg"]};
    border: 1px solid {t["assistant_border"]};
    border-radius: 10px;
}}
QFrame#copilotToolCard {{
    background-color: {t["tool_bg"]};
    border: 1px solid {t["tool_border"]};
    border-radius: 8px;
}}
QFrame#copilotApprovalCard {{
    background-color: {t["approval_bg"]};
    border: 1px solid {t["approval_border"]};
    border-radius: 8px;
}}
QFrame#copilotErrorCard {{
    background-color: {t["error_bg"]};
    border: 1px solid {t["error_border"]};
    border-radius: 8px;
}}
QLabel#copilotErrorText {{
    color: {t["error_text"]};
}}
QPushButton#copilotChipBtn, QPushButton#copilotQuickChip {{
    background-color: {t["chip_bg"]};
    color: {t["text"]};
    border: 1px solid {t["chip_border"]};
    border-radius: 11px;
    padding: 3px 9px;
    font-size: 11px;
}}
QPushButton#copilotChipBtn:hover, QPushButton#copilotQuickChip:hover {{
    border-color: {t["accent"]};
    background-color: {t["accent_soft"]};
}}
QPlainTextEdit#copilotComposerInput {{
    background-color: {t["input_bg"]};
    border: 1px solid {t["chip_border"]};
    border-radius: 8px;
    padding: 5px 8px;
    color: {t["text"]};
}}
QPlainTextEdit#copilotComposerInput:focus {{
    border-color: {t["accent"]};
}}
QTextBrowser#copilotMarkdownBrowser {{
    background-color: transparent;
    border: none;
    color: {t["text"]};
}}
QPushButton#copilotReasoningToggle {{
    background-color: {t["tool_bg"]};
    border: 1px solid {t["tool_border"]};
    border-radius: 5px;
    color: {t["muted"]};
    font-size: 11px;
    padding: 3px 8px;
    text-align: left;
}}
QPushButton#copilotReasoningToggle:hover {{
    border-color: {t["accent"]};
    color: {t["text"]};
}}
QLabel#copilotReasoningLabel {{
    background-color: {t["tool_bg"]};
    border-left: 2px solid {t["accent"]};
    border-radius: 4px;
    color: {t["muted"]};
    font-family: Consolas, "Courier New", monospace;
    font-size: 11px;
    padding: 6px 8px;
}}
QLabel#copilotSkillBadge {{
    background-color: {t["accent_soft"]};
    border: 1px solid {t["accent"]};
    border-radius: 10px;
    color: {t["text"]};
    font-size: 10px;
    font-weight: 600;
    padding: 2px 7px;
}}
"""


class CopilotSettingsDialog(QDialog):
    """Configuration dialog for LLM provider, endpoint, model, API key, and limits."""

    _testFinished = Signal(bool, str)
    _modelsFetched = Signal(bool, list, str)

    def __init__(
        self,
        config: CopilotConfig,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("AI Copilot 设置")
        self.setMinimumWidth(460)
        self._base_config = config
        self._last_preset_url = ""
        self._current_provider = config.provider
        self._draft_profiles: dict[str, dict[str, str]] = {
            config.provider: {
                "base_url": config.base_url,
                "model": config.model,
                "api_key": config.api_key,
            }
        }

        root = QVBoxLayout(self)
        root.setSpacing(10)

        form = QFormLayout()
        form.setSpacing(8)

        self.provider_combo = QComboBox(self)
        for key, preset in PROVIDER_PRESETS.items():
            self.provider_combo.addItem(preset.label, key)
        form.addRow("模型供应商:", self.provider_combo)

        self.base_url_edit = QLineEdit(self)
        self.base_url_edit.setPlaceholderText("https://api.openai.com/v1")
        form.addRow("Base URL:", self.base_url_edit)

        model_row = QHBoxLayout()
        model_row.setSpacing(6)
        self.model_combo = QComboBox(self)
        self.model_combo.setEditable(True)
        self.refresh_models_btn = QToolButton(self)
        self.refresh_models_btn.setText("↻")
        self.refresh_models_btn.setToolTip("从当前 API 端点拉取最新在线模型列表 (/models)")
        self.refresh_models_btn.clicked.connect(self._on_refresh_models_clicked)
        model_row.addWidget(self.model_combo, 1)
        model_row.addWidget(self.refresh_models_btn)
        form.addRow("模型名称:", model_row)

        key_row = QHBoxLayout()
        key_row.setSpacing(6)
        self.api_key_edit = QLineEdit(self)
        self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.toggle_key_btn = QToolButton(self)
        self.toggle_key_btn.setText("显示")
        self.toggle_key_btn.setCheckable(True)
        self.toggle_key_btn.toggled.connect(self._on_toggle_api_key)
        key_row.addWidget(self.api_key_edit, 1)
        key_row.addWidget(self.toggle_key_btn)
        form.addRow("API Key:", key_row)

        self.temperature_spin = QDoubleSpinBox(self)
        self.temperature_spin.setRange(0.0, 2.0)
        self.temperature_spin.setSingleStep(0.1)
        self.temperature_spin.setDecimals(2)
        self.temperature_spin.setValue(float(config.temperature))
        form.addRow("Temperature:", self.temperature_spin)

        self.max_steps_spin = QSpinBox(self)
        self.max_steps_spin.setRange(1, 200)
        self.max_steps_spin.setValue(int(config.max_steps))
        form.addRow("最大推理步数:", self.max_steps_spin)

        self.auto_approve_check = QCheckBox("建模/求解工具自动执行（免逐次手动确认）", self)
        self.auto_approve_check.setChecked(bool(getattr(config, "auto_approve_heavy", True)))
        form.addRow("执行权限:", self.auto_approve_check)

        self.web_search_check = QCheckBox("开启联网搜索与网页抓取（web_search / web_fetch）", self)
        self.web_search_check.setChecked(bool(getattr(config, "web_search_enabled", True)))
        form.addRow("联网搜索:", self.web_search_check)

        root.addLayout(form)

        test_row = QHBoxLayout()
        self.test_btn = QPushButton("测试连接", self)
        self.test_btn.clicked.connect(self._on_test_connection)
        self.test_status_label = QLabel("", self)
        self.test_status_label.setWordWrap(True)
        test_row.addWidget(self.test_btn)
        test_row.addWidget(self.test_status_label, 1)
        root.addLayout(test_row)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.cancel_btn = QPushButton("取消", self)
        self.cancel_btn.clicked.connect(self.reject)
        self.save_btn = QPushButton("保存", self)
        self.save_btn.setDefault(True)
        self.save_btn.clicked.connect(self.accept)
        btn_row.addWidget(self.cancel_btn)
        btn_row.addWidget(self.save_btn)
        root.addLayout(btn_row)

        self._testFinished.connect(self._on_test_finished, Qt.ConnectionType.QueuedConnection)
        self._modelsFetched.connect(self._on_models_fetched, Qt.ConnectionType.QueuedConnection)
        self.provider_combo.currentIndexChanged.connect(self._on_provider_changed)

        self._populate_from_config(config)

    def _populate_from_config(self, config: CopilotConfig) -> None:
        self.provider_combo.blockSignals(True)
        idx = self.provider_combo.findData(config.provider)
        if idx < 0:
            idx = self.provider_combo.findData("custom")
        if idx >= 0:
            self.provider_combo.setCurrentIndex(idx)
        self.provider_combo.blockSignals(False)

        preset = PROVIDER_PRESETS.get(config.provider)
        self._current_provider = config.provider
        self._last_preset_url = preset.base_url if preset else ""

        self.base_url_edit.setText(config.base_url or (preset.base_url if preset else ""))
        self._refresh_model_options(preset, current_model=config.model)
        self.api_key_edit.setText(config.api_key)
        self.web_search_check.setChecked(bool(getattr(config, "web_search_enabled", True)))
        self._update_key_placeholder(preset)
        self._update_temperature_enabled(preset)

    def _on_provider_changed(self) -> None:
        if self._current_provider:
            self._draft_profiles[self._current_provider] = {
                "base_url": self.base_url_edit.text().strip(),
                "model": self.model_combo.currentText().strip(),
                "api_key": self.api_key_edit.text().strip(),
            }

        key = str(self.provider_combo.currentData() or "custom")
        preset = PROVIDER_PRESETS.get(key)
        if preset is None:
            return
        self._current_provider = key

        profile = self._draft_profiles.get(key) or load_provider_profile(key)
        self._last_preset_url = preset.base_url
        self.base_url_edit.setText(profile.get("base_url") or preset.base_url)
        self.api_key_edit.setText(profile.get("api_key", ""))
        self._refresh_model_options(preset, current_model=profile.get("model") or None)
        self._update_key_placeholder(preset)
        self._update_temperature_enabled(preset)

    def _refresh_model_options(self, preset: Any, *, current_model: str | None) -> None:
        models = list(preset.models) if preset and getattr(preset, "models", None) else []
        target = (current_model or "").strip()
        if not target and models:
            target = models[0]

        self.model_combo.blockSignals(True)
        self.model_combo.clear()
        for m in models:
            self.model_combo.addItem(m)
        if target and self.model_combo.findText(target) < 0:
            self.model_combo.insertItem(0, target)
        if target:
            self.model_combo.setCurrentText(target)
        self.model_combo.blockSignals(False)

    def _update_key_placeholder(self, preset: Any) -> None:
        env_var = getattr(preset, "env_var", "") if preset else ""
        if env_var:
            self.api_key_edit.setPlaceholderText(f"留空则尝试读取环境变量 {env_var}")
        else:
            self.api_key_edit.setPlaceholderText("输入 API Key")

    def _update_temperature_enabled(self, preset: Any) -> None:
        supports = bool(getattr(preset, "supports_temperature", True)) if preset else True
        self.temperature_spin.setEnabled(supports)
        if not supports:
            self.temperature_spin.setToolTip("当前预设模型不支持自定义 temperature")
        else:
            self.temperature_spin.setToolTip("")

    def _on_toggle_api_key(self, checked: bool) -> None:
        self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password)
        self.toggle_key_btn.setText("隐藏" if checked else "显示")

    def _on_test_connection(self) -> None:
        cfg = self.build_config()
        self.test_btn.setEnabled(False)
        self.test_status_label.setText("正在测试连接...")

        def _run_test() -> None:
            try:
                ok, msg = OpenAICompatClient(cfg).test_connection()
            except Exception as exc:
                ok, msg = False, str(exc)
            try:
                self._testFinished.emit(ok, msg)
            except RuntimeError:
                pass

        threading.Thread(
            target=_run_test,
            name="structai-copilot-test-conn",
            daemon=True,
        ).start()

    def _on_test_finished(self, ok: bool, msg: str) -> None:
        self.test_btn.setEnabled(True)
        prefix = "连接成功: " if ok else "连接失败: "
        self.test_status_label.setText(f"{prefix}{msg}")
        color = "#16a34a" if ok else "#dc2626"
        self.test_status_label.setStyleSheet(f"color: {color};")

    def _on_refresh_models_clicked(self) -> None:
        cfg = self.build_config()
        self.refresh_models_btn.setEnabled(False)
        self.test_status_label.setText("正在拉取在线模型列表...")

        def _fetch() -> None:
            try:
                models = OpenAICompatClient(cfg).list_models()
                ok, err = True, ""
            except Exception as exc:
                models, ok, err = [], False, str(exc)
            try:
                self._modelsFetched.emit(ok, models, err)
            except RuntimeError:
                pass

        threading.Thread(
            target=_fetch,
            name="structai-copilot-list-models",
            daemon=True,
        ).start()

    def _on_models_fetched(self, ok: bool, models: list[str], err: str) -> None:
        self.refresh_models_btn.setEnabled(True)
        if not ok:
            self.test_status_label.setText(f"拉取模型失败: {err}")
            self.test_status_label.setStyleSheet("color: #dc2626;")
            return
        if not models:
            self.test_status_label.setText("端点未返回模型列表，可手动输入模型 ID")
            self.test_status_label.setStyleSheet("color: #d97706;")
            return
        current = self.model_combo.currentText().strip()
        self.model_combo.blockSignals(True)
        self.model_combo.clear()
        for m in models:
            self.model_combo.addItem(m)
        if current:
            if self.model_combo.findText(current) < 0:
                self.model_combo.insertItem(0, current)
            self.model_combo.setCurrentText(current)
        self.model_combo.blockSignals(False)
        self.test_status_label.setText(f"已获取 {len(models)} 个在线模型")
        self.test_status_label.setStyleSheet("color: #16a34a;")

    def build_config(self) -> CopilotConfig:
        """Build a CopilotConfig instance from the current dialog inputs."""
        provider = str(self.provider_combo.currentData() or "openai")
        model = self.model_combo.currentText().strip()
        if not model:
            preset = PROVIDER_PRESETS.get(provider)
            model = preset.models[0] if preset and preset.models else self._base_config.model

        return self._base_config.model_copy(
            update={
                "provider": provider,
                "model": model,
                "base_url": self.base_url_edit.text().strip(),
                "api_key": self.api_key_edit.text().strip(),
                "temperature": float(self.temperature_spin.value()),
                "max_steps": int(self.max_steps_spin.value()),
                "auto_approve_heavy": bool(self.auto_approve_check.isChecked()),
                "web_search_enabled": bool(self.web_search_check.isChecked()),
            }
        )

    def get_config(self) -> CopilotConfig:
        """Alias for `build_config()`."""
        return self.build_config()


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
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(4)

        self.label = QLabel(text, self)
        self.label.setWordWrap(True)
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


class _MarkdownBrowser(QTextBrowser):
    """Auto-sizing HTML/Markdown browser embedded cleanly inside assistant bubbles."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("copilotMarkdownBrowser")
        self.setOpenExternalLinks(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.document().setDocumentMargin(2)
        self._raw_text = ""
        self._light = False
        self._last_html = ""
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
        avail_w = self.viewport().width() if self.viewport() is not None else 0
        if avail_w <= 20:
            avail_w = max(220, self.width() or 260)
        doc = self.document()
        doc.setTextWidth(float(avail_w))
        h = int(math.ceil(doc.size().height())) + 6
        self.setFixedHeight(max(22 if self._raw_text.strip() else 0, h))

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt naming
        super().resizeEvent(event)
        self._sync_height()


class _AssistantBubbleCard(QFrame):
    """Assistant bubble supporting collapsible reasoning and styled Markdown output."""

    def __init__(self, text: str = "", *, light: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("copilotBubbleAssistant")
        self._text = ""
        self._reasoning = ""
        self._light = light

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(6)

        self.reasoning_toggle_btn = QPushButton("思考过程 ▸", self)
        self.reasoning_toggle_btn.setObjectName("copilotReasoningToggle")
        self.reasoning_toggle_btn.setCheckable(True)
        self.reasoning_toggle_btn.setChecked(False)
        self.reasoning_toggle_btn.setVisible(False)
        self.reasoning_toggle_btn.toggled.connect(self._on_reasoning_toggled)
        layout.addWidget(self.reasoning_toggle_btn)

        self.reasoning_label = QLabel("", self)
        self.reasoning_label.setObjectName("copilotReasoningLabel")
        self.reasoning_label.setWordWrap(True)
        self.reasoning_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.reasoning_label.setVisible(False)
        layout.addWidget(self.reasoning_label)

        self.browser = _MarkdownBrowser(self)
        layout.addWidget(self.browser)

        if text:
            self.set_text(text)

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


class _ToolStatusCard(QFrame):
    """Compact tool execution status card updated in place."""

    def __init__(self, tool_name: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("copilotToolCard")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(9, 6, 9, 6)
        layout.setSpacing(3)

        top = QHBoxLayout()
        top.setSpacing(6)
        self.name_label = QLabel(f"工具 · {tool_name}", self)
        self.name_label.setStyleSheet("font-weight: 600; font-size: 11px;")
        self.status_label = QLabel("执行中...", self)
        self.status_label.setStyleSheet("font-size: 11px; color: #38bdf8;")
        top.addWidget(self.name_label, 1)
        top.addWidget(self.status_label)
        layout.addLayout(top)

        self.summary_label = QLabel("", self)
        self.summary_label.setWordWrap(True)
        self.summary_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.summary_label.setStyleSheet("font-size: 11px;")
        self.summary_label.setVisible(False)
        layout.addWidget(self.summary_label)

    def update_status(self, status: str, summary: str = "") -> None:
        badge_map = {
            "running": ("执行中...", "#38bdf8"),
            "done": ("完成", "#16a34a"),
            "error": ("失败", "#dc2626"),
            "rejected": ("已取消", "#d97706"),
        }
        text, color = badge_map.get(status, (status, "#94a3b8"))
        self.status_label.setText(text)
        self.status_label.setStyleSheet(f"font-size: 11px; font-weight: 600; color: {color};")
        if summary:
            self.summary_label.setText(summary)
            self.summary_label.setVisible(True)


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
        self._resolved = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(6)

        header = QLabel(f"待确认高风险操作: {pending.tool_name}", self)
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
        self.setMaximumWidth(560)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)

        self._controller: CopilotController | None = None
        self._busy = False
        self._light_theme = False
        self._active_assistant_bubble: _AssistantBubbleCard | None = None
        self._assistant_bubbles: list[_AssistantBubbleCard] = []
        self._tool_cards: dict[str, _ToolStatusCard] = {}
        self._pending_approval_cards: list[_ApprovalCard] = []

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

        self.diag_btn = QPushButton("诊断", header)
        self.diag_btn.setToolTip("复制脱敏诊断报告到剪贴板")
        self.diag_btn.clicked.connect(self._copy_diagnostics)
        row1.addWidget(self.diag_btn)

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
        ctx_layout.addWidget(self.context_label)
        root.addWidget(context_bar)

        # 3. Scrollable message feed
        self.feed_scroll = QScrollArea(self)
        self.feed_scroll.setObjectName("copilotFeedScroll")
        self.feed_scroll.setWidgetResizable(True)
        self.feed_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self.feed_container = QWidget(self.feed_scroll)
        self.feed_container.setObjectName("copilotFeedContainer")
        self.feed_layout = QVBoxLayout(self.feed_container)
        self.feed_layout.setContentsMargins(10, 10, 10, 10)
        self.feed_layout.setSpacing(8)

        self.empty_hint = QLabel(
            "向 AI Copilot 提问，例如查询最不利构件、运行 GB 规范校核、检查模型连接或生成参数化杆件。",
            self.feed_container,
        )
        self.empty_hint.setWordWrap(True)
        self.empty_hint.setStyleSheet("color: #94a3b8; font-size: 11px; padding: 8px;")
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
        self.setStyleSheet(_build_panel_qss(self._light_theme))
        alive: list[_AssistantBubbleCard] = []
        for bubble in self._assistant_bubbles:
            try:
                bubble.apply_theme(self._light_theme)
                alive.append(bubble)
            except RuntimeError:
                pass
        self._assistant_bubbles = alive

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

    def _copy_diagnostics(self) -> None:
        if self._controller is None:
            return
        text = self._controller.export_diagnostic_text()
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(text)
        self.diag_btn.setText("已复制")
        QTimer.singleShot(1800, lambda: self.diag_btn.setText("诊断"))

    def _on_clear_clicked(self) -> None:
        if self._controller is not None:
            self._controller.clear_history()
        self._clear_feed_widgets()

    def _on_quick_prompt(self, text: str) -> None:
        if self._controller is not None and not self._busy and not self.composer_input.toPlainText().strip():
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
        bubble = _BubbleCard("copilotBubbleUser", text, self.feed_container)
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
                bubble = _AssistantBubbleCard(final_text, light=self._light_theme, parent=self.feed_container)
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
            self._schedule_scroll_to_bottom()

    def _on_tool_status_changed(self, tool_name: str, status: str, data: dict[str, Any]) -> None:
        call_id = str(data.get("call_id") or f"{tool_name}_{len(self._tool_cards)}")
        card = self._tool_cards.get(call_id)
        if card is None:
            card = _ToolStatusCard(tool_name, self.feed_container)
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
        self._schedule_scroll_to_bottom()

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
]
