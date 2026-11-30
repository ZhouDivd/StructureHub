"""OpenAI-compatible HTTP / SSE client for StructAI Workbench Copilot."""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from typing import Any, Callable

import httpx

from structai.viewer.copilot.providers import PROVIDER_PRESETS, CopilotConfig


class CopilotClientError(RuntimeError):
    """Raised on HTTP, network, or payload errors from the LLM provider."""


class CopilotCancelledError(CopilotClientError):
    """Raised when an in-flight LLM request is cancelled via ``cancel_event``."""


@dataclass
class ToolCall:
    """A single function/tool invocation returned by the LLM."""

    id: str
    name: str
    arguments_json: str

    def parsed_arguments(self) -> dict[str, Any]:
        """Parse ``arguments_json`` into a dictionary, returning ``{}`` when empty."""
        raw = (self.arguments_json or "").strip()
        if not raw:
            return {}
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise CopilotClientError(
                f"Invalid tool call JSON for {self.name!r}: {exc}"
            ) from exc
        if not isinstance(parsed, dict):
            raise CopilotClientError(
                f"Tool call arguments for {self.name!r} must decode to an object."
            )
        return parsed


@dataclass
class LlmResponse:
    """Normalized response from an OpenAI-compatible chat completion call."""

    content: str = ""
    reasoning_content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    finish_reason: str = ""
    usage: dict[str, Any] = field(default_factory=dict)


def _check_cancelled(cancel_event: threading.Event | None) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise CopilotCancelledError("Copilot request cancelled.")


def _extract_error_detail(raw_bytes: bytes) -> str:
    text = raw_bytes.decode("utf-8", errors="replace").strip()
    if not text:
        return "Empty error response"
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        return text
    if isinstance(payload, dict):
        err = payload.get("error")
        if isinstance(err, dict) and err.get("message"):
            return str(err["message"])
        if err:
            return str(err)
        for key in ("message", "detail"):
            if payload.get(key):
                return str(payload[key])
    return text


def _parse_json_response(
    data: dict[str, Any],
    on_delta: Callable[[str], None] | None = None,
    on_reasoning_delta: Callable[[str], None] | None = None,
) -> LlmResponse:
    if "error" in data and data["error"]:
        err = data["error"]
        msg = err.get("message") if isinstance(err, dict) else str(err)
        raise CopilotClientError(f"LLM API error: {msg}")

    usage = data.get("usage")
    usage_dict = dict(usage) if isinstance(usage, dict) else {}

    choices = data.get("choices") or []
    if not choices:
        return LlmResponse(usage=usage_dict)

    choice0 = choices[0] or {}
    finish_reason = str(choice0.get("finish_reason") or "")
    msg = choice0.get("message") or {}

    content = str(msg.get("content") or "")
    reasoning_content = str(msg.get("reasoning_content") or "")
    if reasoning_content and on_reasoning_delta is not None:
        on_reasoning_delta(reasoning_content)
    if content and on_delta is not None:
        on_delta(content)

    tool_calls: list[ToolCall] = []
    for tc in msg.get("tool_calls") or []:
        fn = tc.get("function") or {}
        args = fn.get("arguments", "")
        if isinstance(args, dict):
            args_str = json.dumps(args, ensure_ascii=False)
        else:
            args_str = str(args or "")
        tool_calls.append(
            ToolCall(
                id=str(tc.get("id") or ""),
                name=str(fn.get("name") or ""),
                arguments_json=args_str,
            )
        )

    return LlmResponse(
        content=content,
        reasoning_content=reasoning_content,
        tool_calls=tool_calls,
        finish_reason=finish_reason,
        usage=usage_dict,
    )


class OpenAICompatClient:
    """Minimal OpenAI-compatible ``/chat/completions`` client supporting SSE streaming."""

    def __init__(
        self,
        config: CopilotConfig,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.config = config
        self._transport = transport

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        api_key = self.config.resolve_api_key()
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        return headers

    def _endpoint_url(self) -> str:
        base = self.config.effective_base_url().rstrip("/")
        if not base:
            raise CopilotClientError("Copilot base_url must not be empty.")
        return f"{base}/chat/completions"

    def build_payload(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        stream: bool = True,
    ) -> dict[str, Any]:
        """Build the OpenAI-compatible ``/chat/completions`` JSON request body."""
        payload: dict[str, Any] = {
            "model": self.config.model,
            "messages": list(messages),
            "stream": bool(stream),
        }
        preset = PROVIDER_PRESETS.get(self.config.provider)
        supports_temp = preset.supports_temperature if preset is not None else True
        if supports_temp and "reasoner" not in self.config.model.lower():
            payload["temperature"] = self.config.temperature
        if tools:
            payload["tools"] = list(tools)
            payload["tool_choice"] = "auto"
        return payload

    def _consume_sse(
        self,
        response: httpx.Response,
        on_delta: Callable[[str], None] | None = None,
        cancel_event: threading.Event | None = None,
        on_reasoning_delta: Callable[[str], None] | None = None,
    ) -> LlmResponse:
        content_parts: list[str] = []
        reasoning_parts: list[str] = []
        tool_acc: dict[int, dict[str, str]] = {}
        finish_reason = ""
        usage: dict[str, Any] = {}

        for raw_line in response.iter_lines():
            _check_cancelled(cancel_event)
            line = raw_line.strip()
            if not line or not line.startswith("data:"):
                continue
            data_str = line[5:].strip()
            if not data_str:
                continue
            if data_str == "[DONE]":
                break

            try:
                chunk = json.loads(data_str)
            except json.JSONDecodeError as exc:
                raise CopilotClientError(f"Malformed SSE JSON chunk: {exc}") from exc

            if not isinstance(chunk, dict):
                continue
            if chunk.get("error"):
                err = chunk["error"]
                msg = err.get("message") if isinstance(err, dict) else str(err)
                raise CopilotClientError(f"LLM stream error: {msg}")

            if isinstance(chunk.get("usage"), dict):
                usage = dict(chunk["usage"])

            for choice in chunk.get("choices") or []:
                if not isinstance(choice, dict):
                    continue
                if choice.get("finish_reason"):
                    finish_reason = str(choice["finish_reason"])
                delta = choice.get("delta") or choice.get("message") or {}
                if not isinstance(delta, dict):
                    continue

                reasoning_piece = delta.get("reasoning_content")
                if isinstance(reasoning_piece, str) and reasoning_piece:
                    reasoning_parts.append(reasoning_piece)
                    if on_reasoning_delta is not None:
                        on_reasoning_delta(reasoning_piece)
                        _check_cancelled(cancel_event)

                content_piece = delta.get("content")
                if isinstance(content_piece, str) and content_piece:
                    content_parts.append(content_piece)
                    if on_delta is not None:
                        on_delta(content_piece)
                        _check_cancelled(cancel_event)

                for tc_delta in delta.get("tool_calls") or []:
                    if not isinstance(tc_delta, dict):
                        continue
                    idx = int(tc_delta.get("index", 0))
                    entry = tool_acc.setdefault(idx, {"id": "", "name": "", "arguments": ""})
                    if tc_delta.get("id"):
                        entry["id"] = str(tc_delta["id"])
                    fn = tc_delta.get("function") or {}
                    if isinstance(fn, dict):
                        if fn.get("name"):
                            entry["name"] += str(fn["name"])
                        if fn.get("arguments") is not None:
                            entry["arguments"] += str(fn["arguments"])

        _check_cancelled(cancel_event)
        tool_calls = [
            ToolCall(
                id=tool_acc[idx]["id"],
                name=tool_acc[idx]["name"],
                arguments_json=tool_acc[idx]["arguments"],
            )
            for idx in sorted(tool_acc)
        ]
        return LlmResponse(
            content="".join(content_parts),
            reasoning_content="".join(reasoning_parts),
            tool_calls=tool_calls,
            finish_reason=finish_reason,
            usage=usage,
        )

    def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        *,
        stream: bool = True,
        on_delta: Callable[[str], None] | None = None,
        on_reasoning_delta: Callable[[str], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> LlmResponse:
        """Send a chat completion request, supporting SSE streaming and JSON responses."""
        _check_cancelled(cancel_event)
        url = self._endpoint_url()
        payload = self.build_payload(messages, tools=tools, stream=stream)

        try:
            with httpx.Client(timeout=self.config.timeout_s, transport=self._transport) as client:
                if stream:
                    with client.stream(
                        "POST",
                        url,
                        headers=self._headers(),
                        json=payload,
                    ) as resp:
                        _check_cancelled(cancel_event)
                        if resp.status_code >= 400:
                            detail = _extract_error_detail(resp.read())
                            raise CopilotClientError(f"HTTP {resp.status_code}: {detail}")
                        content_type = resp.headers.get("content-type", "").lower()
                        if "application/json" in content_type and "text/event-stream" not in content_type:
                            raw = resp.read()
                            _check_cancelled(cancel_event)
                            try:
                                data = json.loads(raw.decode("utf-8"))
                            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                                raise CopilotClientError(f"Invalid JSON response: {exc}") from exc
                            return _parse_json_response(
                                data, on_delta, on_reasoning_delta=on_reasoning_delta
                            )
                        return self._consume_sse(
                            resp,
                            on_delta,
                            cancel_event,
                            on_reasoning_delta=on_reasoning_delta,
                        )

                resp = client.post(url, headers=self._headers(), json=payload)
                _check_cancelled(cancel_event)
                if resp.status_code >= 400:
                    detail = _extract_error_detail(resp.content)
                    raise CopilotClientError(f"HTTP {resp.status_code}: {detail}")
                try:
                    data = resp.json()
                except ValueError as exc:
                    raise CopilotClientError(f"Invalid JSON response: {exc}") from exc
                return _parse_json_response(
                    data, on_delta, on_reasoning_delta=on_reasoning_delta
                )
        except CopilotClientError:
            raise
        except httpx.HTTPError as exc:
            raise CopilotClientError(f"HTTP request failed: {exc}") from exc

    def test_connection(self) -> tuple[bool, str]:
        """Send a minimal non-streaming ping to verify credentials and endpoint."""
        try:
            url = self._endpoint_url()
            payload = self.build_payload(
                [{"role": "user", "content": "ping"}],
                stream=False,
            )
            payload["max_tokens"] = 1
            with httpx.Client(timeout=self.config.timeout_s, transport=self._transport) as client:
                resp = client.post(url, headers=self._headers(), json=payload)
            if resp.status_code >= 400:
                detail = _extract_error_detail(resp.content)
                return False, f"HTTP {resp.status_code}: {detail}"
            data = resp.json()
            if isinstance(data, dict) and data.get("error"):
                err = data["error"]
                msg = err.get("message") if isinstance(err, dict) else str(err)
                return False, str(msg)
            return True, f"Connected ({self.config.model})"
        except Exception as exc:
            return False, str(exc)

    def list_models(self) -> list[str]:
        """Fetch live model IDs from ``GET {base_url}/models`` on OpenAI-compatible endpoints."""
        base = self.config.effective_base_url().rstrip("/")
        if not base:
            raise CopilotClientError("Copilot base_url is empty.")
        url = base if base.endswith("/models") else f"{base}/models"
        try:
            with httpx.Client(timeout=self.config.timeout_s, transport=self._transport) as client:
                resp = client.get(url, headers=self._headers())
            if resp.status_code >= 400:
                detail = _extract_error_detail(resp.content)
                raise CopilotClientError(f"HTTP {resp.status_code}: {detail}")
            payload = resp.json()
        except CopilotClientError:
            raise
        except httpx.HTTPError as exc:
            raise CopilotClientError(f"HTTP request failed: {exc}") from exc
        except ValueError as exc:
            raise CopilotClientError(f"Invalid JSON response: {exc}") from exc

        raw_items = payload.get("data") if isinstance(payload, dict) else payload
        if not isinstance(raw_items, list):
            return []
        seen: set[str] = set()
        models: list[str] = []
        for item in raw_items:
            mid = item.get("id") if isinstance(item, dict) else (str(item) if item else "")
            if isinstance(mid, str):
                clean = mid.strip()
                if clean and clean not in seen:
                    seen.add(clean)
                    models.append(clean)
        return sorted(models)
