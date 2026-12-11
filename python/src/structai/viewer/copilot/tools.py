"""Pure-Python allow-listed Copilot tool registry and public facade (zero PySide6)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Literal, Protocol

from structai.usm import UsmModel
from structai.viewer.editor import ModelEditSession

RiskLevel = Literal["read", "edit", "heavy"]


@dataclass
class ToolOutcome:
    """Structured result returned by executing a Copilot tool."""

    ok: bool
    summary: str
    data: dict[str, Any] = field(default_factory=dict)
    action_chips: list[dict[str, Any]] = field(default_factory=list)
    undoable: bool = False


class CopilotHost(Protocol):
    """Abstract viewer/session bridge passed to Copilot tool handlers."""

    def get_model(self) -> UsmModel | None: ...

    def get_model_path(self) -> Path | None: ...

    def get_edit_session(self) -> ModelEditSession | None: ...

    def get_selection(self) -> list[tuple[str, str]]: ...

    def get_display_state(self) -> dict[str, Any]: ...

    def get_last_code_report(self) -> Any | None: ...

    def set_last_code_report(self, report: Any) -> None: ...

    def apply_viewport_focus(
        self,
        *,
        mode: str | None = None,
        case_name: str | None = None,
        component: str | None = None,
        member_ids: list[str] | None = None,
        node_ids: list[str] | None = None,
        isolate: bool = False,
    ) -> None: ...

    def notify_model_edited(self, label: str, *, full_rebuild: bool = False) -> None: ...

    def trigger_etabs_solve(self) -> str: ...

    def trigger_report_build(self, output_dir: str | None = None) -> str: ...

    def load_usm_file(self, path: str | Path) -> None: ...


@dataclass
class ToolSpec:
    """Schema + handler metadata for one allow-listed Copilot tool."""

    name: str
    description: str
    parameters: dict[str, Any]
    risk_level: RiskLevel
    handler: Callable[[CopilotHost, dict[str, Any]], ToolOutcome]

    def to_openai_schema(self) -> dict[str, Any]:
        """Serialize this tool spec into OpenAI chat-completions tool schema."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


class ToolRegistry:
    """Allow-listed registry of Copilot tools."""

    def __init__(self) -> None:
        self._specs: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        self._specs[spec.name] = spec

    def get(self, name: str) -> ToolSpec | None:
        return self._specs.get(name)

    def list_specs(self) -> list[ToolSpec]:
        return list(self._specs.values())

    def to_openai_tools(self) -> list[dict[str, Any]]:
        return [spec.to_openai_schema() for spec in self._specs.values()]

    def execute(
        self,
        name: str,
        host: CopilotHost,
        arguments: dict[str, Any] | None = None,
    ) -> ToolOutcome:
        spec = self.get(name)
        if spec is None:
            return ToolOutcome(ok=False, summary=f"Unknown or non-allowlisted tool '{name}'.")
        try:
            return spec.handler(host, arguments or {})
        except Exception as exc:
            return ToolOutcome(ok=False, summary=f"Tool '{name}' failed: {exc}")


# ----------------------------------------------------------------------
# Shared handler helpers
# ----------------------------------------------------------------------
def _require_model(host: CopilotHost) -> UsmModel:
    model = host.get_model()
    if model is None:
        raise ValueError("No active USM model is currently loaded.")
    return model


def _require_session(host: CopilotHost) -> ModelEditSession:
    session = host.get_edit_session()
    if session is None:
        raise ValueError("No active ModelEditSession is available.")
    return session


def _resolve_member_ids(host: CopilotHost, args: dict[str, Any]) -> list[str]:
    raw = args.get("member_ids")
    if isinstance(raw, list) and raw:
        return [str(mid) for mid in raw if str(mid).strip()]
    selected = [obj_id for obj_type, obj_id in host.get_selection() if obj_type == "member" and obj_id]
    if not selected:
        raise ValueError("No member_ids provided and no members are currently selected.")
    return selected


def _resolve_node_ids(host: CopilotHost, args: dict[str, Any]) -> list[str]:
    raw = args.get("node_ids")
    if isinstance(raw, list) and raw:
        return [str(nid) for nid in raw if str(nid).strip()]
    selected = [obj_id for obj_type, obj_id in host.get_selection() if obj_type == "node" and obj_id]
    if not selected:
        raise ValueError("No node_ids provided and no nodes are currently selected.")
    return selected


def _collect_member_ratios(
    model: UsmModel,
    last_report: Any | None,
) -> dict[str, tuple[float, str, str]]:
    """Return ``{member_id: (ratio, case_name, status)}`` from code report or ETABS results."""
    ratios: dict[str, tuple[float, str, str]] = {}
    if last_report is not None:
        for chk in getattr(last_report, "steel_checks", []) or []:
            status_val = chk.status.value if hasattr(chk.status, "value") else str(chk.status)
            ratios[chk.member_id] = (float(chk.governing_ratio), str(chk.governing_case), status_val)
        for chk in getattr(last_report, "rc_checks", []) or []:
            status_val = chk.status.value if hasattr(chk.status, "value") else str(chk.status)
            ratios[chk.member_id] = (float(chk.governing_ratio), str(chk.governing_case), status_val)
        if ratios:
            return ratios

    if model.results is not None:
        for mid, res in model.results.steel_design.items():
            ratios[mid] = (float(res.pmm_ratio), str(res.pmm_combo), str(res.status))
        for mid, res in model.results.concrete_design.items():
            ratios[mid] = (float(res.pmm_ratio), str(res.governing_combo), "")
    return ratios


def build_default_registry() -> ToolRegistry:
    """Build and return the default registry of 32 allow-listed Copilot tools."""
    from structai.viewer.copilot.tools_edit import register_edit_tools
    from structai.viewer.copilot.tools_external import register_external_tools
    from structai.viewer.copilot.tools_layout2d import register_layout2d_tools
    from structai.viewer.copilot.tools_query import register_query_tools
    from structai.viewer.copilot.tools_yjk import register_yjk_tools

    reg = ToolRegistry()
    register_query_tools(reg)
    register_edit_tools(reg)
    register_external_tools(reg)
    register_layout2d_tools(reg)
    register_yjk_tools(reg)
    return reg


__all__ = [
    "CopilotHost",
    "RiskLevel",
    "ToolOutcome",
    "ToolRegistry",
    "ToolSpec",
    "_collect_member_ratios",
    "_require_model",
    "_require_session",
    "_resolve_member_ids",
    "_resolve_node_ids",
    "build_default_registry",
]
