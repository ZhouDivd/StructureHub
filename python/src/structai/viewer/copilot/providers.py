"""LLM provider presets, configuration schema, and QSettings persistence."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, MutableMapping

from pydantic import BaseModel, model_validator


@dataclass(frozen=True)
class ProviderPreset:
    """Metadata and defaults for an OpenAI-compatible LLM provider."""

    key: str
    label: str
    base_url: str
    models: tuple[str, ...]
    env_var: str
    supports_temperature: bool = True


PROVIDER_PRESETS: dict[str, ProviderPreset] = {
    "openai": ProviderPreset(
        key="openai",
        label="GPT (OpenAI)",
        base_url="https://api.openai.com/v1",
        models=("gpt-6.2-astra", "gpt-5.4", "gpt-4.1"),
        env_var="OPENAI_API_KEY",
    ),
    "deepseek": ProviderPreset(
        key="deepseek",
        label="DeepSeek",
        base_url="https://api.deepseek.com/v1",
        models=("deepseek-flash", "deepseek-v4-pro", "deepseek-chat", "deepseek-reasoner"),
        env_var="DEEPSEEK_API_KEY",
    ),
    "kimi": ProviderPreset(
        key="kimi",
        label="Kimi (Moonshot)",
        base_url="https://api.moonshot.cn/v1",
        models=("kimi-k3.1-pro", "kimi-k3.1-pro-highspeed", "kimi-k3", "kimi-k2.7-code"),
        env_var="MOONSHOT_API_KEY",
    ),
    "glm": ProviderPreset(
        key="glm",
        label="GLM (智谱)",
        base_url="https://open.bigmodel.cn/api/paas/v4",
        models=("glm-5.4", "glm-5.3", "glm-5.3-flash", "glm-4.7"),
        env_var="ZHIPU_API_KEY",
    ),
    "custom": ProviderPreset(
        key="custom",
        label="Custom (OpenAI 兼容)",
        base_url="http://127.0.0.1:11434/v1",
        models=("qwen3:14b",),
        env_var="",
    ),
}


class CopilotConfig(BaseModel):
    """Runtime configuration for the Copilot OpenAI-compatible client."""

    provider: str = "deepseek"
    model: str = "deepseek-flash"
    base_url: str = "https://api.deepseek.com/v1"
    api_key: str = ""
    temperature: float = 0.2
    timeout_s: float = 90.0
    max_steps: int = 30
    auto_approve_heavy: bool = True
    web_search_enabled: bool = True

    @model_validator(mode="after")
    def _sync_unspecified_provider_defaults(self) -> CopilotConfig:
        preset = PROVIDER_PRESETS.get(self.provider)
        if preset is not None:
            if "base_url" not in self.model_fields_set:
                self.base_url = preset.base_url
            if "model" not in self.model_fields_set and preset.models:
                self.model = preset.models[0]
        return self

    def resolve_api_key(self) -> str:
        """Return explicit API key or fall back to the preset environment variable."""
        explicit = self.api_key.strip()
        if explicit:
            return explicit
        preset = PROVIDER_PRESETS.get(self.provider)
        if preset is not None and preset.env_var:
            return os.environ.get(preset.env_var, "").strip()
        return ""

    def effective_base_url(self) -> str:
        """Return configured base URL or fall back to the provider preset URL."""
        configured = self.base_url.strip()
        if configured:
            return configured
        preset = PROVIDER_PRESETS.get(self.provider)
        if preset is not None:
            return preset.base_url
        return ""

    @classmethod
    def with_provider(cls, provider_key: str) -> CopilotConfig:
        """Build a CopilotConfig initialized with defaults for ``provider_key``."""
        preset = PROVIDER_PRESETS.get(provider_key)
        if preset is None:
            raise ValueError(f"Unknown copilot provider: {provider_key!r}")
        default_model = preset.models[0] if preset.models else ""
        return cls(
            provider=preset.key,
            model=default_model,
            base_url=preset.base_url,
        )


_SETTINGS_KEYS: tuple[str, ...] = (
    "provider",
    "model",
    "base_url",
    "api_key",
    "temperature",
    "timeout_s",
    "max_steps",
    "auto_approve_heavy",
    "web_search_enabled",
)

_PYTEST_MEMORY_STORE: dict[str, Any] = {}


def _default_qsettings() -> Any | None:
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return _PYTEST_MEMORY_STORE
    try:
        from PySide6.QtCore import QSettings

        return QSettings("StructAI", "Workbench")
    except Exception:
        return None


def _read_setting(store: Any, key: str, default: Any) -> Any:
    if hasattr(store, "value"):
        val = store.value(key, default)
    elif isinstance(store, MutableMapping) or hasattr(store, "get"):
        val = store.get(key, default)
    else:
        val = default
    return default if val is None else val


def _write_setting(store: Any, key: str, value: Any) -> None:
    if hasattr(store, "setValue"):
        store.setValue(key, value)
    elif isinstance(store, MutableMapping) or hasattr(store, "__setitem__"):
        store[key] = value


def load_provider_profile(
    provider_key: str,
    settings: Any | None = None,
) -> dict[str, str]:
    """Load saved per-provider credentials/url/model without mutating active config."""
    preset = PROVIDER_PRESETS.get(provider_key)
    default_model = preset.models[0] if preset and preset.models else ""
    default_url = preset.base_url if preset else ""

    store = settings if settings is not None else _default_qsettings()
    if store is None:
        return {"provider": provider_key, "model": default_model, "base_url": default_url, "api_key": ""}

    prefix = f"copilot/providers/{provider_key}"
    saved_model = str(_read_setting(store, f"{prefix}/model", "")).strip()
    saved_url = str(_read_setting(store, f"{prefix}/base_url", "")).strip()
    saved_key = str(_read_setting(store, f"{prefix}/api_key", "")).strip()

    # Legacy single-slot migration fallback when matching active provider
    legacy_provider = str(_read_setting(store, "copilot/provider", "")).strip()
    if not saved_key and legacy_provider == provider_key:
        saved_key = str(_read_setting(store, "copilot/api_key", "")).strip()
    if not saved_model and legacy_provider == provider_key:
        saved_model = str(_read_setting(store, "copilot/model", "")).strip()
    if not saved_url and legacy_provider == provider_key:
        saved_url = str(_read_setting(store, "copilot/base_url", "")).strip()

    return {
        "provider": provider_key,
        "model": saved_model or default_model,
        "base_url": saved_url or default_url,
        "api_key": saved_key,
    }


def switch_provider_config(
    current: CopilotConfig,
    new_provider: str,
    settings: Any | None = None,
) -> CopilotConfig:
    """Switch to ``new_provider`` while restoring its own saved key/url/model."""
    profile = load_provider_profile(new_provider, settings=settings)
    return current.model_copy(
        update={
            "provider": new_provider,
            "model": profile["model"],
            "base_url": profile["base_url"],
            "api_key": profile["api_key"],
        }
    )


def load_copilot_config(settings: Any | None = None) -> CopilotConfig:
    """Load CopilotConfig from QSettings (or a compatible store)."""
    store = settings if settings is not None else _default_qsettings()
    defaults = CopilotConfig()
    if store is None:
        return defaults

    raw_provider = str(_read_setting(store, "copilot/provider", defaults.provider))
    profile = load_provider_profile(raw_provider, settings=store)

    try:
        raw_temp = float(_read_setting(store, "copilot/temperature", defaults.temperature))
    except (TypeError, ValueError):
        raw_temp = defaults.temperature

    try:
        raw_timeout = float(_read_setting(store, "copilot/timeout_s", defaults.timeout_s))
    except (TypeError, ValueError):
        raw_timeout = defaults.timeout_s

    try:
        raw_max_steps = int(_read_setting(store, "copilot/max_steps", defaults.max_steps))
    except (TypeError, ValueError):
        raw_max_steps = defaults.max_steps

    def _parse_bool(raw_val: Any, default: bool) -> bool:
        if isinstance(raw_val, bool):
            return raw_val
        if isinstance(raw_val, str):
            return raw_val.strip().lower() not in ("false", "0", "no", "off")
        if raw_val is None:
            return default
        return bool(raw_val)

    auto_approve = _parse_bool(
        _read_setting(store, "copilot/auto_approve_heavy", defaults.auto_approve_heavy),
        defaults.auto_approve_heavy,
    )
    web_search_enabled = _parse_bool(
        _read_setting(store, "copilot/web_search_enabled", defaults.web_search_enabled),
        defaults.web_search_enabled,
    )

    return CopilotConfig(
        provider=raw_provider,
        model=profile["model"],
        base_url=profile["base_url"],
        api_key=profile["api_key"],
        temperature=raw_temp,
        timeout_s=raw_timeout,
        max_steps=raw_max_steps,
        auto_approve_heavy=auto_approve,
        web_search_enabled=web_search_enabled,
    )


def save_copilot_config(config: CopilotConfig, settings: Any | None = None) -> None:
    """Persist active CopilotConfig and per-provider credentials to QSettings (or a compatible store)."""
    store = settings if settings is not None else _default_qsettings()
    if store is None:
        return

    for field_name in _SETTINGS_KEYS:
        _write_setting(store, f"copilot/{field_name}", getattr(config, field_name))

    prefix = f"copilot/providers/{config.provider}"
    _write_setting(store, f"{prefix}/model", config.model)
    _write_setting(store, f"{prefix}/base_url", config.base_url)
    _write_setting(store, f"{prefix}/api_key", config.api_key)

    if hasattr(store, "sync"):
        store.sync()
