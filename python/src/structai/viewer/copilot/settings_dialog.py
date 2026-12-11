"""Settings dialog for StructAI Viewer AI Copilot providers and limits."""

from __future__ import annotations

import threading
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from structai.viewer.copilot.llm_client import OpenAICompatClient
from structai.viewer.copilot.providers import (
    PROVIDER_PRESETS,
    CopilotConfig,
    load_provider_profile,
)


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
        self._cancel_event = threading.Event()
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

    def accept(self) -> None:
        self._cancel_event.set()
        super().accept()

    def reject(self) -> None:
        self._cancel_event.set()
        super().reject()

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt naming
        self._cancel_event.set()
        super().closeEvent(event)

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
        mode = QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
        self.api_key_edit.setEchoMode(mode)
        self.toggle_key_btn.setText("隐藏" if checked else "显示")

    def _on_test_connection(self) -> None:
        if self._cancel_event.is_set():
            return
        cfg = self.build_config()
        self.test_btn.setEnabled(False)
        self.test_status_label.setText("正在测试连接...")
        cancel_event = self._cancel_event

        def _run_test() -> None:
            try:
                ok, msg = OpenAICompatClient(cfg).test_connection()
            except Exception as exc:
                ok, msg = False, str(exc)
            if cancel_event.is_set():
                return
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
        if self._cancel_event.is_set():
            return
        self.test_btn.setEnabled(True)
        prefix = "连接成功: " if ok else "连接失败: "
        self.test_status_label.setText(f"{prefix}{msg}")
        color = "#16a34a" if ok else "#dc2626"
        self.test_status_label.setStyleSheet(f"color: {color};")

    def _on_refresh_models_clicked(self) -> None:
        if self._cancel_event.is_set():
            return
        cfg = self.build_config()
        self.refresh_models_btn.setEnabled(False)
        self.test_status_label.setText("正在拉取在线模型列表...")
        cancel_event = self._cancel_event

        def _fetch() -> None:
            try:
                models = OpenAICompatClient(cfg).list_models()
                ok, err = True, ""
            except Exception as exc:
                models, ok, err = [], False, str(exc)
            if cancel_event.is_set():
                return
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
        if self._cancel_event.is_set():
            return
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


__all__ = ["CopilotSettingsDialog"]
