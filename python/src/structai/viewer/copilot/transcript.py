"""Pure-Python full conversation transcript formatting and atomic persistence for AI Copilot."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4


def new_session_id() -> str:
    """Return a timestamped unique session identifier for Copilot transcripts."""
    return f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid4().hex[:6]}"


def now_timestamp() -> str:
    """Return a readable local timestamp string for transcript entries."""
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def safe_json_text(data: Any, *, max_chars: int = 32_000) -> str:
    """Serialize arbitrary payload to UTF-8 JSON with a generous safety cap."""
    raw = json.dumps(data, ensure_ascii=False, indent=2, default=str)
    if len(raw) <= max_chars:
        return raw
    return raw[:max_chars] + f"\n... [truncated, total {len(raw)} chars]"


def write_text_atomic(path: Path, content: str) -> Path:
    """Write UTF-8 text atomically via a sibling temporary file."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_suffix(target.suffix + ".tmp")
    tmp_path.write_text(content, encoding="utf-8")
    tmp_path.replace(target)
    return target


def format_transcript_markdown(
    session_meta: dict[str, Any],
    config_summary: dict[str, Any],
    context_snapshot: dict[str, Any],
    records: list[dict[str, Any]],
    last_error: str = "",
) -> str:
    """Format a complete, untruncated Markdown log of a Copilot conversation."""
    exported_at = now_timestamp()
    lines: list[str] = [
        "# StructAI Copilot 完整对话日志",
        "",
        "## 会话信息",
        f"- Session ID: `{session_meta.get('session_id', 'unknown')}`",
        f"- Started At: `{session_meta.get('started_at', '')}`",
        f"- Exported At: `{exported_at}`",
        f"- Provider: `{config_summary.get('provider', '')}`",
        f"- Model: `{config_summary.get('model', '')}`",
        f"- Base URL: `{config_summary.get('base_url', '')}`",
        f"- Temperature: `{config_summary.get('temperature', '')}`",
        f"- Max Steps: `{config_summary.get('max_steps', '')}`",
        f"- Web Search: `{config_summary.get('web_search_enabled', '')}`",
        f"- Auto Approve Heavy: `{config_summary.get('auto_approve_heavy', '')}`",
        f"- Active Skill: `{session_meta.get('active_skill') or 'None'}`",
        "- API Key: `***REDACTED***`",
        "",
        "## 当前工作台上下文",
        f"- Has Model: `{context_snapshot.get('has_model', False)}`",
        f"- Model Name: `{context_snapshot.get('model_name', 'N/A')}`",
        (
            f"- Counts: nodes={context_snapshot.get('node_count', 0)}, "
            f"members={context_snapshot.get('member_count', 0)}, "
            f"areas={context_snapshot.get('area_count', 0)}, "
            f"load_cases={context_snapshot.get('load_case_count', 0)}"
        ),
    ]

    if context_snapshot.get("has_underlay"):
        layers = ", ".join(str(x) for x in (context_snapshot.get("underlay_layers") or []))
        lines.append(
            f"- Underlay: `{context_snapshot.get('underlay_path', '')}`"
            + (f" (layers: {layers})" if layers else "")
        )

    lines.extend(
        [
            f"- Selection Count: `{context_snapshot.get('selection_count', 0)}`",
            (
                f"- Mode: `{context_snapshot.get('mode', 'model')}` | "
                f"Active Case: `{context_snapshot.get('active_case') or 'N/A'}`"
            ),
            "",
            f"## 完整对话记录 (共 {len(records)} 条事件)",
        ]
    )

    if not records:
        lines.extend(["", "_暂无对话记录。_"])
    else:
        for rec in records:
            kind = str(rec.get("kind", "unknown"))
            ts = str(rec.get("timestamp", ""))
            lines.append("")

            if kind == "user":
                turn = rec.get("turn", "?")
                lines.append(f"### [Turn {turn}] 用户 · {ts}")
                ctx_summary = str(rec.get("context_summary") or "").strip()
                if ctx_summary:
                    lines.append(f"- 上下文: `{ctx_summary}`")
                skill_name = str(rec.get("skill_name") or "").strip()
                skill_id = str(rec.get("skill_id") or "").strip()
                if skill_name or skill_id:
                    label = (
                        f"{skill_name} ({skill_id})"
                        if skill_name and skill_id
                        else (skill_name or skill_id)
                    )
                    lines.append(f"- 匹配技能: `{label}`")
                lines.append("")
                lines.append(str(rec.get("text") or ""))

            elif kind == "assistant":
                step = rec.get("step", "?")
                lines.append(f"### 助手 (Step {step}) · {ts}")
                reasoning = str(rec.get("reasoning") or "").strip()
                if reasoning:
                    lines.extend(
                        [
                            "",
                            f"<details><summary>思考过程 ({len(reasoning)} 字)</summary>",
                            "",
                            reasoning,
                            "",
                            "</details>",
                        ]
                    )
                content = str(rec.get("content") or "")
                if content.strip():
                    lines.extend(["", content])

                tool_calls = rec.get("tool_calls") or []
                if tool_calls:
                    lines.append("")
                    lines.append("**发起工具调用:**")
                    for tc in tool_calls:
                        tc_name = str(tc.get("name", "?"))
                        tc_id = str(tc.get("id", ""))
                        tc_args = tc.get("arguments")
                        lines.append(f"- `{tc_name}` (`{tc_id}`)")
                        lines.extend(
                            [
                                "```json",
                                safe_json_text(tc_args),
                                "```",
                            ]
                        )

            elif kind == "tool_result":
                tool_name = str(rec.get("tool_name", "tool"))
                status = str(rec.get("status", "done"))
                lines.append(f"#### 工具返回 · {tool_name} [{status}] · {ts}")
                lines.append(f"- Call ID: `{rec.get('call_id', '')}`")
                lines.append(f"- Summary: {rec.get('summary', '')}")
                data = rec.get("data")
                if data:
                    lines.extend(
                        [
                            "```json",
                            safe_json_text(data),
                            "```",
                        ]
                    )

            elif kind == "error":
                step = rec.get("step", "?")
                lines.append(f"### 错误 (Step {step}) · {ts}")
                lines.extend(["```text", str(rec.get("message") or ""), "```"])

            elif kind == "cancelled":
                lines.append(f"### 操作取消 · {ts}")
                lines.append(str(rec.get("reason") or "操作已取消"))

            else:
                lines.append(f"### 事件 `{kind}` · {ts}")
                lines.extend(["```json", safe_json_text(rec), "```"])

    lines.extend(["", "## 最近错误", "```text", last_error or "None", "```"])
    return "\n".join(lines)


def format_transcript_json(
    session_meta: dict[str, Any],
    config_summary: dict[str, Any],
    context_snapshot: dict[str, Any],
    records: list[dict[str, Any]],
    last_error: str = "",
) -> str:
    """Serialize the complete Copilot conversation log as structured UTF-8 JSON."""
    payload = {
        "schema_version": "copilot_transcript_v1",
        "exported_at": now_timestamp(),
        "session": session_meta,
        "config": {**config_summary, "api_key": "***REDACTED***"},
        "context": context_snapshot,
        "last_error": last_error or None,
        "records": records,
    }
    return json.dumps(payload, ensure_ascii=False, indent=2, default=str)


__all__ = [
    "format_transcript_json",
    "format_transcript_markdown",
    "new_session_id",
    "now_timestamp",
    "safe_json_text",
    "write_text_atomic",
]
