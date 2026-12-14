"""LLM streaming worker and multi-step tool turn runner mixin for Copilot."""

from __future__ import annotations

import inspect
import threading
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QObject, Signal

from structai.viewer.copilot.llm_client import (
    CopilotCancelledError,
    CopilotClientError,
    LlmResponse,
)
from structai.viewer.copilot.prompts import (
    _MAX_HISTORY_MESSAGES,
    _build_approval_preview,
    _serialize_tool_payload,
    build_system_prompt,
)
from structai.viewer.copilot.tools import ToolOutcome, ToolRegistry, ToolSpec
from structai.viewer.copilot.transcript import write_text_atomic


@dataclass
class PendingApproval:
    """Descriptor for a heavy tool call awaiting explicit user approval."""

    call_id: str
    tool_name: str
    arguments: dict[str, Any]
    risk_level: str
    preview_text: str


class _LlmTurnWorker(QObject):
    """Bridge running blocking/streaming HTTP chat calls on a daemon thread."""

    deltaReceived = Signal(int, str)
    reasoningDeltaReceived = Signal(int, str)
    turnFinished = Signal(int, object)
    turnFailed = Signal(int, str)

    def start_turn(
        self,
        run_id: int,
        client: Any,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None,
        cancel_event: threading.Event,
    ) -> None:
        """Spawn a daemon thread to execute one LLM chat turn."""

        def _worker() -> None:
            def _on_delta(chunk: str) -> None:
                if chunk and not cancel_event.is_set():
                    self.deltaReceived.emit(run_id, chunk)

            def _on_reasoning_delta(chunk: str) -> None:
                if chunk and not cancel_event.is_set():
                    self.reasoningDeltaReceived.emit(run_id, chunk)

            kwargs: dict[str, Any] = {
                "tools": tools or None,
                "stream": True,
                "on_delta": _on_delta,
                "cancel_event": cancel_event,
            }
            try:
                sig = inspect.signature(client.chat)
                has_varkw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
                if has_varkw or "on_reasoning_delta" in sig.parameters:
                    kwargs["on_reasoning_delta"] = _on_reasoning_delta
            except (TypeError, ValueError):
                pass

            try:
                response = client.chat(messages, **kwargs)
            except CopilotCancelledError:
                self.turnFailed.emit(run_id, "__CANCELLED__")
            except CopilotClientError as exc:
                self.turnFailed.emit(run_id, str(exc))
            except Exception as exc:
                self.turnFailed.emit(run_id, f"Copilot 请求失败: {exc}")
            else:
                self.turnFinished.emit(run_id, response)

        thread = threading.Thread(
            target=_worker,
            name=f"structai-copilot-turn-{run_id}",
            daemon=True,
        )
        thread.start()


def _registry_openai_tools(
    registry: ToolRegistry,
    *,
    context: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Extract OpenAI-compatible function tool schemas from a ToolRegistry."""
    if hasattr(registry, "openai_tools"):
        try:
            return list(registry.openai_tools(context=context))
        except TypeError:
            return list(registry.openai_tools())
    if hasattr(registry, "to_openai_tools"):
        try:
            return list(registry.to_openai_tools(context=context))
        except TypeError:
            return list(registry.to_openai_tools())
    if hasattr(registry, "list_specs"):
        specs = registry.list_specs()
    elif hasattr(registry, "specs"):
        raw = registry.specs
        specs = list(raw.values()) if isinstance(raw, dict) else list(raw)
    else:
        return []
    return [
        {
            "type": "function",
            "function": {
                "name": spec.name,
                "description": spec.description,
                "parameters": spec.parameters,
            },
        }
        for spec in specs
    ]


def _get_tool_spec(registry: ToolRegistry, name: str) -> ToolSpec | None:
    """Safely look up a ToolSpec by name across possible registry APIs."""
    for method_name in ("get", "get_spec"):
        getter = getattr(registry, method_name, None)
        if callable(getter):
            try:
                spec = getter(name)
                if spec is not None:
                    return spec
            except KeyError:
                return None
    specs = getattr(registry, "specs", None)
    if isinstance(specs, dict):
        return specs.get(name)
    return None


class CopilotTurnRunnerMixin:
    """Mixin implementing the multi-step LLM round, worker callbacks, and tool dispatch loop."""

    def _start_llm_round(self: Any) -> None:
        if self._cancel_event.is_set():
            self._set_busy(False)
            return

        max_steps = max(1, int(getattr(self.config, "max_steps", 8)))
        if self._step >= max_steps:
            msg = f"已达到最大推理步数限制 ({max_steps} 步)，已停止继续调用工具。"
            self._last_error = msg
            self._flush_action_chips()
            self._set_busy(False)
            self.errorOccurred.emit(msg)
            return

        try:
            client = self._client_factory(self.config)
        except Exception as exc:
            msg = str(exc)
            self._last_error = msg
            self._set_busy(False)
            self.errorOccurred.emit(msg)
            return

        self._step += 1
        self._current_stream_text = ""
        self._current_reasoning_text = ""
        self.assistantStreamStarted.emit()

        sys_prompt = build_system_prompt(self._active_skill)
        payload_messages = [{"role": "system", "content": sys_prompt}, *self._messages]
        tool_ctx = self._build_tool_routing_context()
        tools = _registry_openai_tools(self.registry, context=tool_ctx)
        if not tool_ctx["web_search_enabled"]:
            tools = [
                t for t in tools if (t.get("function") or {}).get("name") not in ("web_search", "web_fetch")
            ]
        self._worker.start_turn(
            self._run_id,
            client,
            payload_messages,
            tools,
            self._cancel_event,
        )

    def _on_worker_delta(self: Any, run_id: int, delta: str) -> None:
        if run_id != self._run_id or self._cancel_event.is_set():
            return
        self._current_stream_text += delta
        self.assistantDelta.emit(delta)

    def _on_worker_reasoning_delta(self: Any, run_id: int, delta: str) -> None:
        if run_id != self._run_id or self._cancel_event.is_set():
            return
        self._current_reasoning_text += delta
        self.assistantReasoningDelta.emit(delta)

    def _on_worker_failed(self: Any, run_id: int, error_msg: str) -> None:
        if run_id != self._run_id:
            return
        if self._cancel_event.is_set() or error_msg == "__CANCELLED__":
            self._flush_action_chips()
            self._set_busy(False)
            return
        self._last_error = error_msg
        self._record_event("error", step=self._step, message=error_msg)
        self._flush_action_chips()
        self._set_busy(False)
        self._persist_diagnostic_log()
        self.errorOccurred.emit(error_msg)

    def _on_worker_finished(self: Any, run_id: int, response: object) -> None:
        if run_id != self._run_id or self._cancel_event.is_set():
            return
        if not isinstance(response, LlmResponse):
            msg = "LLM 返回了无效的响应对象。"
            self._last_error = msg
            self._set_busy(False)
            self.errorOccurred.emit(msg)
            return

        if response.reasoning_content and not self._current_reasoning_text:
            self._current_reasoning_text = response.reasoning_content
            self.assistantReasoningDelta.emit(response.reasoning_content)

        reasoning_text = self._current_reasoning_text
        final_text = response.content if response.content else self._current_stream_text
        tool_calls = list(response.tool_calls or [])

        if tool_calls:
            recorded_tool_calls: list[dict[str, Any]] = []
            for tc in tool_calls:
                try:
                    tc_args: Any = tc.parsed_arguments()
                except Exception:
                    tc_args = tc.arguments_json
                recorded_tool_calls.append({"id": tc.id, "name": tc.name, "arguments": tc_args})

            self._record_event(
                "assistant",
                step=self._step,
                content=final_text,
                reasoning=reasoning_text,
                tool_calls=recorded_tool_calls,
            )
            self._persist_diagnostic_log()
            self._messages.append(
                {
                    "role": "assistant",
                    "content": final_text or None,
                    "tool_calls": [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {
                                "name": tc.name,
                                "arguments": tc.arguments_json,
                            },
                        }
                        for tc in tool_calls
                    ],
                }
            )
            self.assistantMessageFinished.emit(final_text)
            self._queued_tool_calls = tool_calls
            self._process_next_tool_call()
            return

        self._record_event(
            "assistant",
            step=self._step,
            content=final_text,
            reasoning=reasoning_text,
            tool_calls=[],
        )
        self._messages.append({"role": "assistant", "content": final_text})
        self._trim_history()
        self._flush_action_chips()
        self._set_busy(False)
        self._persist_diagnostic_log()
        self.assistantMessageFinished.emit(final_text)

    def _persist_diagnostic_log(self: Any) -> None:
        """Persist full session Markdown/JSON transcripts when configured."""
        if not self.persist_config and self._log_dir is None:
            return
        try:
            log_dir = self.get_log_directory()
            md_text = self.export_full_transcript_markdown()
            json_text = self.export_full_transcript_json()
            self._last_saved_md_path = write_text_atomic(
                log_dir / f"session_{self._session_id}.md",
                md_text,
            )
            self._last_saved_json_path = write_text_atomic(
                log_dir / f"session_{self._session_id}.json",
                json_text,
            )
            write_text_atomic(log_dir / "latest_copilot_session.md", md_text)
        except Exception:
            pass

    def _process_next_tool_call(self: Any) -> None:
        while self._queued_tool_calls:
            if self._cancel_event.is_set():
                self._queued_tool_calls.clear()
                self._set_busy(False)
                return

            tc = self._queued_tool_calls.pop(0)
            try:
                args = tc.parsed_arguments()
                if not isinstance(args, dict):
                    raise ValueError("工具参数必须为 JSON 对象")
            except Exception as exc:
                err_summary = f"工具参数 JSON 解析失败: {exc}"
                self._messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "name": tc.name,
                        "content": _serialize_tool_payload(
                            {"ok": False, "summary": err_summary, "data": {}}
                        ),
                    }
                )
                self._record_event(
                    "tool_result",
                    call_id=tc.id,
                    tool_name=tc.name,
                    ok=False,
                    status="error",
                    arguments=tc.arguments_json,
                    summary=err_summary,
                    data={},
                )
                self._persist_diagnostic_log()
                self.toolStatusChanged.emit(
                    tc.name,
                    "error",
                    {"call_id": tc.id, "summary": err_summary, "data": {}},
                )
                continue

            spec = _get_tool_spec(self.registry, tc.name)
            risk_level = spec.risk_level if spec is not None else "read"

            if risk_level == "heavy" and not getattr(self.config, "auto_approve_heavy", True):
                preview_text = self._build_approval_preview(tc.name, args)
                pending = PendingApproval(
                    call_id=tc.id,
                    tool_name=tc.name,
                    arguments=args,
                    risk_level=risk_level,
                    preview_text=preview_text,
                )
                self._pending_approval = pending
                self.approvalRequested.emit(pending)
                return

            self._execute_tool_call(tc.id, tc.name, args)

        if not self._cancel_event.is_set() and self._pending_approval is None:
            self._start_llm_round()

    def _execute_tool_call(self: Any, call_id: str, tool_name: str, args: dict[str, Any]) -> None:
        self.toolStatusChanged.emit(
            tool_name,
            "running",
            {"call_id": call_id, "arguments": args},
        )
        try:
            outcome = self.registry.execute(tool_name, self.host, args)
        except Exception as exc:
            outcome = ToolOutcome(
                ok=False,
                summary=f"工具执行异常: {exc}",
                data={"error": str(exc)},
            )

        payload = {
            "ok": outcome.ok,
            "summary": outcome.summary,
            "data": outcome.data,
        }
        self._messages.append(
            {
                "role": "tool",
                "tool_call_id": call_id,
                "name": tool_name,
                "content": _serialize_tool_payload(payload),
            }
        )

        status = "done" if outcome.ok else "error"
        self._record_event(
            "tool_result",
            call_id=call_id,
            tool_name=tool_name,
            ok=outcome.ok,
            status=status,
            arguments=args,
            summary=outcome.summary,
            data=outcome.data,
        )
        self._persist_diagnostic_log()
        self.toolStatusChanged.emit(
            tool_name,
            status,
            {
                "call_id": call_id,
                "summary": outcome.summary,
                "data": outcome.data,
                "undoable": outcome.undoable,
            },
        )

        chips = list(outcome.action_chips or [])
        if outcome.undoable and not any(c.get("type") == "undo" for c in chips):
            chips.append({"type": "undo", "label": "撤销本次修改"})

        for chip in chips:
            if chip not in self._pending_action_chips:
                self._pending_action_chips.append(chip)

        if outcome.ok:
            spec = _get_tool_spec(self.registry, tool_name)
            if outcome.undoable or (spec is not None and spec.risk_level in ("edit", "heavy")):
                self.get_context_snapshot()

    def _flush_action_chips(self: Any) -> None:
        if self._pending_action_chips:
            chips = list(self._pending_action_chips)
            self._pending_action_chips.clear()
            self.actionChipsReady.emit(chips)

    def _build_approval_preview(self: Any, tool_name: str, args: dict[str, Any]) -> str:
        return _build_approval_preview(tool_name, args)

    def _trim_history(self: Any) -> None:
        """Keep at most _MAX_HISTORY_MESSAGES, advancing to a user-turn boundary."""
        if len(self._messages) <= _MAX_HISTORY_MESSAGES:
            return
        start_idx = len(self._messages) - _MAX_HISTORY_MESSAGES
        while start_idx < len(self._messages) and self._messages[start_idx].get("role") != "user":
            start_idx += 1
        self._messages = self._messages[start_idx:]

    def _extract_recent_turns(self: Any, limit: int = 10) -> list[dict[str, Any]]:
        """Return messages covering up to the last `limit` user turns."""
        if not self._messages:
            return []
        user_indices = [idx for idx, msg in enumerate(self._messages) if msg.get("role") == "user"]
        if len(user_indices) <= limit:
            return list(self._messages)
        start_idx = user_indices[-limit]
        return list(self._messages[start_idx:])


__all__ = [
    "CopilotTurnRunnerMixin",
    "PendingApproval",
    "_LlmTurnWorker",
    "_get_tool_spec",
    "_registry_openai_tools",
]
