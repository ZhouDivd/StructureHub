"""Pure-Python allow-listed Copilot tool registry and public facade (zero PySide6)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Literal, Protocol

from structai.usm import UsmModel
from structai.usm.naming import area_section_label as _area_section_label
from structai.viewer.editor import ModelEditSession
from structai.viewer.state import (
    extract_story_elevations,
    infer_area_story,
    infer_member_story,
)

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

    def select_objects(
        self,
        *,
        member_ids: list[str] | None = None,
        area_ids: list[str] | None = None,
        node_ids: list[str] | None = None,
        append: bool = False,
    ) -> list[tuple[str, str]]: ...

    def set_view_filter(
        self,
        *,
        stories: list[str] | None = None,
        roles: list[str] | None = None,
        section_id: str | None = None,
        plan_story: str | None = None,
        elevation_axis: str | None = None,
        reset: bool = False,
    ) -> dict[str, Any]: ...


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


_UNDERLAY_KEYWORDS = (
    "dxf",
    "pdf",
    "cad",
    "底图",
    "轴网",
    "识别",
    "图纸",
    "underlay",
    "导入图",
)
_RHINO_KEYWORDS = ("rhino", "犀牛", "grasshopper", "gh", "3dm")
_WEB_KEYWORDS = ("搜索", "联网", "规范", "查一下", "http://", "https://", "web", "search")
_RESULTS_TOOLS = frozenset(
    {
        "query_results",
        "run_gb_code_check",
        "run_code_check",
        "build_calculation_report",
        "export_abaqus_node",
        "abaqus_node_handoff",
        "abaqus_node_run",
    }
)
_RESULTS_KEYWORDS = (
    "结果",
    "内力",
    "位移",
    "周期",
    "振型",
    "应力比",
    "校核",
    "规范",
    "计算书",
    "报告",
    "abaqus",
    "节点",
    "下传",
    "细部",
    "有限元",
    "result",
    "report",
    "check",
    "yjk",
    "etabs",
    "分析",
    "求解",
    "dtlcalc",
)
_SOLVER_TOOLS = frozenset(
    {
        "run_etabs_analysis",
        "yjk_run_and_pull",
        "yjk_export_ydb",
        "yjk_configure_params",
    }
)
_SOLVER_KEYWORDS = (
    "yjk",
    "ydb",
    "etabs",
    "分析",
    "计算",
    "求解",
    "导入",
    "导出",
    "工况",
    "阻尼",
)
_YJK_IMPORT_KEYWORDS = ("yjk", "ydb", "dtlcalc", "导入", "模型")
_EXPORT_TOOLS = frozenset(
    {
        "export_digital_asset",
        "export_walkthrough_html",
        "import_scene_asset",
        "manage_scene_assets",
        "generate_surrounding_scene",
        "add_scene_elements",
    }
)
_EXPORT_KEYWORDS = (
    "glb",
    "gltf",
    "obj",
    "ifc",
    "bim",
    "blender",
    "漫游",
    "数字资产",
    "网页",
    "html",
    "导出",
    "export",
    "walkthrough",
    "巡检",
    "3dm",
    "brep",
    "mesh",
    "stl",
    "场景",
    "配景",
    "幕墙",
    "表皮",
    "地形",
    "楼梯",
    "碰撞",
    "周围",
    "周边",
    "环境",
    "绿化",
    "树",
    "樱花",
    "道路",
    "马路",
    "广场",
    "公园",
    "草坪",
    "草地",
    "路灯",
    "配楼",
    "建筑群",
    "滨水",
    "水池",
    "湖",
    "园区",
    "停车",
    "城市",
    "长椅",
    "park",
    "city",
    "tree",
    "road",
    "environment",
    "surrounding",
)


def _should_include_tool(name: str, context: dict[str, Any]) -> bool:
    """Return whether a tool should be exposed for the given workspace context and intent."""
    user_text_lower = str(context.get("user_text", "") or "").lower()
    has_model = bool(context.get("has_model"))
    has_results = bool(context.get("has_results"))
    has_underlay = bool(context.get("has_underlay"))
    web_search_enabled = bool(context.get("web_search_enabled"))

    if name.startswith("underlay_") or name == "layout2d_apply_detected_candidates":
        return has_underlay or any(kw in user_text_lower for kw in _UNDERLAY_KEYWORDS)

    if name.startswith("rhino_"):
        return any(kw in user_text_lower for kw in _RHINO_KEYWORDS)

    if name in ("web_search", "web_fetch"):
        return web_search_enabled or any(kw in user_text_lower for kw in _WEB_KEYWORDS)

    if name in _RESULTS_TOOLS:
        return has_results or any(kw in user_text_lower for kw in _RESULTS_KEYWORDS)

    if name == "yjk_import_ydb":
        return (not has_model) or any(kw in user_text_lower for kw in _YJK_IMPORT_KEYWORDS)

    if name in _SOLVER_TOOLS:
        return has_model or any(kw in user_text_lower for kw in _SOLVER_KEYWORDS)

    if name in _EXPORT_TOOLS:
        return has_model or any(kw in user_text_lower for kw in _EXPORT_KEYWORDS)

    return True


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

    def to_openai_tools(
        self,
        *,
        context: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Serialize registered tools into OpenAI schemas, optionally filtered by context."""
        if context is None:
            return [spec.to_openai_schema() for spec in self._specs.values()]
        return [
            spec.to_openai_schema()
            for spec in self._specs.values()
            if _should_include_tool(spec.name, context)
        ]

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


def _resolve_area_ids(host: CopilotHost, args: dict[str, Any]) -> list[str]:
    """Resolve target area IDs from explicit list, scoped filters, or current selection."""
    model = _require_model(host)
    valid_ids = {a.id for a in model.areas}
    raw_ids = args.get("area_ids")
    if isinstance(raw_ids, list) and raw_ids:
        targets = [str(aid).strip() for aid in raw_ids if str(aid).strip() in valid_ids]
        if not targets:
            raise ValueError("None of the specified area_ids exist in the model.")
        return targets

    story = str(args.get("story") or "").strip().lower()
    section_id = str(args.get("section_id") or "").strip().lower()
    area_type = str(args.get("area_type") or "").strip().lower()
    apply_to_all = bool(args.get("apply_to_all", False))

    if story or section_id or area_type or apply_to_all:
        node_map = {n.id: n for n in model.nodes} if story else {}
        story_elevs = extract_story_elevations(model) if story else []
        targets: list[str] = []
        for area in model.areas:
            if story and infer_area_story(area, node_map, story_elevs).strip().lower() != story:
                continue
            if area_type and (area.type or "slab").strip().lower() != area_type:
                continue
            if section_id and _area_section_label(area).lower() != section_id:
                continue
            targets.append(area.id)
        if not targets:
            raise ValueError("No matching areas exist in the model.")
        return targets

    selected = [obj_id for obj_type, obj_id in host.get_selection() if obj_type == "area" and obj_id]
    if not selected:
        raise ValueError(
            "No area_ids provided and no areas are currently selected. "
            "Pass area_ids, story/section_id/area_type, or set apply_to_all=true."
        )
    return selected


def _resolve_member_ids(
    host: CopilotHost,
    args: dict[str, Any],
    *,
    allow_filters: bool = True,
) -> list[str]:
    """Resolve target member IDs from explicit list, scoped filters, or current selection."""
    raw = args.get("member_ids")
    if isinstance(raw, list) and raw:
        return [str(mid) for mid in raw if str(mid).strip()]

    if allow_filters:
        story = str(args.get("story") or "").strip().lower()
        role = str(args.get("role") or "").strip().lower()
        section_id = str(args.get("section_id") or "").strip().lower()
        apply_to_all = bool(args.get("apply_to_all", False))

        if story or section_id or apply_to_all:
            model = _require_model(host)
            node_map = {n.id: n for n in model.nodes} if story else {}
            story_elevs = extract_story_elevations(model) if story else []
            targets: list[str] = []
            for member in model.members:
                if (
                    story
                    and infer_member_story(member, node_map, story_elevs).strip().lower() != story
                ):
                    continue
                if role and (member.role or "").strip().lower() != role:
                    continue
                if section_id and (member.section_id or "").strip().lower() != section_id:
                    continue
                targets.append(member.id)
            if not targets:
                raise ValueError("No matching members exist in the model.")
            return targets

        selected = [
            obj_id for obj_type, obj_id in host.get_selection() if obj_type == "member" and obj_id
        ]
        if not selected:
            raise ValueError("No member_ids provided and no members are currently selected.")
        if role:
            model = _require_model(host)
            role_map = {m.id: (m.role or "").strip().lower() for m in model.members}
            selected = [mid for mid in selected if role_map.get(mid) == role]
            if not selected:
                raise ValueError(f"No selected members match role '{role}'.")
        return selected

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
    """Build and return the default registry of 47 allow-listed Copilot tools."""
    from structai.viewer.copilot.tools_abaqus import register_abaqus_tools
    from structai.viewer.copilot.tools_edit import register_edit_tools
    from structai.viewer.copilot.tools_export import register_export_tools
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
    register_abaqus_tools(reg)
    register_export_tools(reg)
    return reg


__all__ = [
    "CopilotHost",
    "RiskLevel",
    "ToolOutcome",
    "ToolRegistry",
    "ToolSpec",
    "_area_section_label",
    "_collect_member_ratios",
    "_require_model",
    "_require_session",
    "_resolve_area_ids",
    "_resolve_member_ids",
    "_resolve_node_ids",
    "build_default_registry",
]
