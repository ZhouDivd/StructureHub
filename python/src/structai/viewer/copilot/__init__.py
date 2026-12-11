"""StructAI Workbench Copilot subpackage (LLM providers, HTTP client, tools, and UI)."""

from __future__ import annotations

import importlib
from typing import Any

_SUBMODULE_EXPORTS: dict[str, str] = {
    "PROVIDER_PRESETS": "structai.viewer.copilot.providers",
    "ProviderPreset": "structai.viewer.copilot.providers",
    "CopilotConfig": "structai.viewer.copilot.providers",
    "load_copilot_config": "structai.viewer.copilot.providers",
    "load_provider_profile": "structai.viewer.copilot.providers",
    "save_copilot_config": "structai.viewer.copilot.providers",
    "switch_provider_config": "structai.viewer.copilot.providers",
    "CopilotClientError": "structai.viewer.copilot.llm_client",
    "CopilotCancelledError": "structai.viewer.copilot.llm_client",
    "ToolCall": "structai.viewer.copilot.llm_client",
    "LlmResponse": "structai.viewer.copilot.llm_client",
    "OpenAICompatClient": "structai.viewer.copilot.llm_client",
    "BUILTIN_SKILLS": "structai.viewer.copilot.skills",
    "EngineeringSkill": "structai.viewer.copilot.skills",
    "SkillRouter": "structai.viewer.copilot.skills",
    "render_markdown_to_html": "structai.viewer.copilot.markdown_render",
    "format_transcript_json": "structai.viewer.copilot.transcript",
    "format_transcript_markdown": "structai.viewer.copilot.transcript",
    "RhinoBridgeError": "structai.viewer.copilot.rhino_bridge",
    "RhinoMcpBridge": "structai.viewer.copilot.rhino_bridge",
    "close_rhino_bridge": "structai.viewer.copilot.rhino_bridge",
    "discover_rhino_mcp_server": "structai.viewer.copilot.rhino_bridge",
    "get_rhino_bridge": "structai.viewer.copilot.rhino_bridge",
}

_SUBMODULES: tuple[str, ...] = (
    "providers",
    "llm_client",
    "skills",
    "markdown_render",
    "transcript",
    "rhino_bridge",
    "tools",
    "sandbox",
    "controller",
    "panel",
)

_OPTIONAL_SUBMODULES: tuple[str, ...] = (
    "skills",
    "markdown_render",
    "transcript",
    "rhino_bridge",
    "tools",
    "sandbox",
    "controller",
    "panel",
)


def __getattr__(name: str) -> Any:
    if name in _SUBMODULE_EXPORTS:
        module = importlib.import_module(_SUBMODULE_EXPORTS[name])
        return getattr(module, name)
    if name in _SUBMODULES:
        return importlib.import_module(f"structai.viewer.copilot.{name}")
    for submod in _OPTIONAL_SUBMODULES:
        try:
            module = importlib.import_module(f"structai.viewer.copilot.{submod}")
        except ImportError:
            continue
        if hasattr(module, name):
            return getattr(module, name)
    raise AttributeError(f"module 'structai.viewer.copilot' has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(__all__) | set(_SUBMODULES))


__all__ = [
    "BUILTIN_SKILLS",
    "CopilotCancelledError",
    "CopilotClientError",
    "CopilotConfig",
    "EngineeringSkill",
    "LlmResponse",
    "OpenAICompatClient",
    "PROVIDER_PRESETS",
    "ProviderPreset",
    "SkillRouter",
    "ToolCall",
    "format_transcript_json",
    "format_transcript_markdown",
    "load_copilot_config",
    "load_provider_profile",
    "render_markdown_to_html",
    "save_copilot_config",
    "switch_provider_config",
]
