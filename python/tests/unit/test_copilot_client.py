"""Unit tests for Copilot provider presets, config store, and OpenAI-compatible client."""

from __future__ import annotations

import json
import threading
from typing import Any

import httpx
import pytest

from structai.viewer.copilot import (
    PROVIDER_PRESETS,
    CopilotCancelledError,
    CopilotClientError,
    CopilotConfig,
    LlmResponse,
    OpenAICompatClient,
    ToolCall,
    load_copilot_config,
    load_provider_profile,
    save_copilot_config,
    switch_provider_config,
)


class MockQSettings:
    """In-memory mock mimicking PySide6 QSettings value/setValue semantics."""

    def __init__(self, initial: dict[str, Any] | None = None) -> None:
        self.data: dict[str, Any] = dict(initial or {})
        self.synced = False

    def value(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, default)

    def setValue(self, key: str, val: Any) -> None:
        self.data[key] = val

    def sync(self) -> None:
        self.synced = True


def test_provider_presets_and_with_provider() -> None:
    expected = {
        "openai": ("GPT (OpenAI)", "https://api.openai.com/v1", "OPENAI_API_KEY", "gpt-6.2-astra"),
        "deepseek": ("DeepSeek", "https://api.deepseek.com/v1", "DEEPSEEK_API_KEY", "deepseek-flash"),
        "kimi": ("Kimi (Moonshot)", "https://api.moonshot.cn/v1", "MOONSHOT_API_KEY", "kimi-k3.1-pro"),
        "glm": ("GLM (智谱)", "https://open.bigmodel.cn/api/paas/v4", "ZHIPU_API_KEY", "glm-5.4"),
        "custom": ("Custom (OpenAI 兼容)", "http://127.0.0.1:11434/v1", "", "qwen3:14b"),
    }
    assert set(PROVIDER_PRESETS.keys()) == set(expected.keys())

    for key, (label, base_url, env_var, default_model) in expected.items():
        preset = PROVIDER_PRESETS[key]
        assert preset.key == key
        assert preset.label == label
        assert preset.base_url == base_url
        assert preset.env_var == env_var
        assert default_model in preset.models

        cfg = CopilotConfig.with_provider(key)
        assert cfg.provider == key
        assert cfg.model == default_model
        assert cfg.base_url == base_url
        assert cfg.effective_base_url() == base_url

    with pytest.raises(ValueError, match="Unknown copilot provider"):
        CopilotConfig.with_provider("nonexistent")


def test_resolve_api_key_explicit_and_env_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "  sk-env-ds  ")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-env-oa")

    cfg_env = CopilotConfig(provider="deepseek", api_key="   ")
    assert cfg_env.resolve_api_key() == "sk-env-ds"

    cfg_explicit = CopilotConfig(provider="openai", api_key=" sk-explicit-oa ")
    assert cfg_explicit.resolve_api_key() == "sk-explicit-oa"

    cfg_custom = CopilotConfig.with_provider("custom")
    assert cfg_custom.resolve_api_key() == ""

    cfg_blank_url = CopilotConfig(provider="glm", base_url="  ")
    assert cfg_blank_url.effective_base_url() == "https://open.bigmodel.cn/api/paas/v4"


def test_load_and_save_copilot_config_with_mock_qsettings() -> None:
    store = MockQSettings()
    cfg = CopilotConfig(
        provider="kimi",
        model="moonshot-v1-128k",
        base_url="https://api.moonshot.cn/v1",
        api_key="sk-kimi-123",
        temperature=0.45,
        timeout_s=120.0,
        max_steps=60,
        auto_approve_heavy=False,
    )
    save_copilot_config(cfg, store)

    assert store.synced is True
    assert store.data["copilot/provider"] == "kimi"
    assert store.data["copilot/model"] == "moonshot-v1-128k"
    assert store.data["copilot/base_url"] == "https://api.moonshot.cn/v1"
    assert store.data["copilot/api_key"] == "sk-kimi-123"
    assert store.data["copilot/temperature"] == 0.45
    assert store.data["copilot/timeout_s"] == 120.0
    assert store.data["copilot/max_steps"] == 60
    assert store.data["copilot/auto_approve_heavy"] is False

    loaded = load_copilot_config(store)
    assert loaded == cfg

    # Verify stringified numeric values (as returned by native QSettings on some platforms)
    str_store = MockQSettings(
        {
            "copilot/provider": "glm",
            "copilot/model": "glm-4.5",
            "copilot/base_url": "https://open.bigmodel.cn/api/paas/v4",
            "copilot/api_key": "sk-glm",
            "copilot/temperature": "0.15",
            "copilot/timeout_s": "45.5",
            "copilot/max_steps": "5",
        }
    )
    loaded_str = load_copilot_config(str_store)
    assert loaded_str.provider == "glm"
    assert loaded_str.model == "glm-4.5"
    assert loaded_str.temperature == pytest.approx(0.15)
    assert loaded_str.timeout_s == pytest.approx(45.5)
    assert loaded_str.max_steps == 5


def test_sse_streaming_text_deltas_and_tool_calls() -> None:
    captured_request: dict[str, Any] = {}

    def sse_data(payload: dict[str, Any]) -> str:
        return f"data: {json.dumps(payload)}"

    sse_lines = [
        sse_data({"id": "1", "choices": [{"delta": {"content": "Hello "}}]}),
        "",
        sse_data({"id": "1", "choices": [{"delta": {"content": "StructAI!"}}]}),
        sse_data(
            {
                "id": "1",
                "choices": [
                    {
                        "delta": {
                            "tool_calls": [
                                {
                                    "index": 0,
                                    "id": "call_a",
                                    "function": {"name": "get_summary", "arguments": '{"case":'},
                                }
                            ]
                        }
                    }
                ],
            }
        ),
        sse_data(
            {
                "id": "1",
                "choices": [
                    {
                        "delta": {
                            "tool_calls": [
                                {
                                    "index": 1,
                                    "id": "call_b",
                                    "function": {"name": "list_stories", "arguments": "{}"},
                                }
                            ]
                        }
                    }
                ],
            }
        ),
        sse_data(
            {
                "id": "1",
                "choices": [
                    {
                        "delta": {
                            "tool_calls": [
                                {"index": 0, "function": {"arguments": '"DEAD"}'}}
                            ]
                        },
                        "finish_reason": "tool_calls",
                    }
                ],
            }
        ),
        sse_data(
            {
                "id": "1",
                "choices": [],
                "usage": {"prompt_tokens": 10, "completion_tokens": 20},
            }
        ),
        "data: [DONE]",
    ]
    body = ("\n".join(sse_lines) + "\n").encode("utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        captured_request["url"] = str(request.url)
        captured_request["auth"] = request.headers.get("authorization")
        captured_request["json"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            headers={"Content-Type": "text/event-stream; charset=utf-8"},
            content=body,
        )

    cfg = CopilotConfig(provider="openai", model="gpt-4o", api_key="sk-test", temperature=0.3)
    client = OpenAICompatClient(cfg, transport=httpx.MockTransport(handler))
    tools = [{"type": "function", "function": {"name": "get_summary", "parameters": {"type": "object"}}}]

    deltas: list[str] = []
    resp = client.chat(
        [{"role": "user", "content": "Inspect model"}],
        tools=tools,
        stream=True,
        on_delta=deltas.append,
    )

    assert isinstance(resp, LlmResponse)
    assert captured_request["url"] == "https://api.openai.com/v1/chat/completions"
    assert captured_request["auth"] == "Bearer sk-test"
    assert captured_request["json"]["temperature"] == 0.3
    assert captured_request["json"]["tool_choice"] == "auto"
    assert captured_request["json"]["stream"] is True

    assert deltas == ["Hello ", "StructAI!"]
    assert resp.content == "Hello StructAI!"
    assert resp.finish_reason == "tool_calls"
    assert resp.usage == {"prompt_tokens": 10, "completion_tokens": 20}
    assert len(resp.tool_calls) == 2

    tc0, tc1 = resp.tool_calls
    assert tc0 == ToolCall(id="call_a", name="get_summary", arguments_json='{"case":"DEAD"}')
    assert tc0.parsed_arguments() == {"case": "DEAD"}
    assert tc1 == ToolCall(id="call_b", name="list_stories", arguments_json="{}")
    assert tc1.parsed_arguments() == {}


def test_reasoner_omits_temperature_and_captures_reasoning_content() -> None:
    captured_payload: dict[str, Any] = {}
    sse_body = (
        'data: {"choices":[{"delta":{"reasoning_content":"Step 1. "}}]}\n'
        'data: {"choices":[{"delta":{"reasoning_content":"Step 2.","content":"Answer"}}]}\n'
        'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n'
        "data: [DONE]\n"
    ).encode("utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        captured_payload.update(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, content=sse_body)

    cfg = CopilotConfig(provider="deepseek", model="deepseek-reasoner", api_key="sk-ds")
    client = OpenAICompatClient(cfg, transport=httpx.MockTransport(handler))
    resp = client.chat([{"role": "user", "content": "Why?"}], stream=True)

    assert "temperature" not in captured_payload
    assert resp.reasoning_content == "Step 1. Step 2."
    assert resp.content == "Answer"
    assert resp.finish_reason == "stop"


def test_non_stream_json_response() -> None:
    payload = {
        "choices": [
            {
                "finish_reason": "stop",
                "message": {
                    "role": "assistant",
                    "content": "Non-stream reply",
                    "reasoning_content": "Thought",
                    "tool_calls": [
                        {
                            "id": "call_1",
                            "type": "function",
                            "function": {"name": "ping", "arguments": ""},
                        }
                    ],
                },
            }
        ],
        "usage": {"total_tokens": 42},
    }

    def handler(request: httpx.Request) -> httpx.Response:
        req_json = json.loads(request.content.decode("utf-8"))
        assert req_json["stream"] is False
        return httpx.Response(200, json=payload)

    cfg = CopilotConfig(provider="custom", model="qwen2.5:14b", base_url="http://127.0.0.1:11434/v1")
    client = OpenAICompatClient(cfg, transport=httpx.MockTransport(handler))
    resp = client.chat([{"role": "user", "content": "Hi"}], stream=False)

    assert resp.content == "Non-stream reply"
    assert resp.reasoning_content == "Thought"
    assert resp.finish_reason == "stop"
    assert resp.usage == {"total_tokens": 42}
    assert len(resp.tool_calls) == 1
    assert resp.tool_calls[0].parsed_arguments() == {}


def test_cancel_event_raises_cancelled_error() -> None:
    sse_body = (
        'data: {"choices":[{"delta":{"content":"Part 1"}}]}\n'
        'data: {"choices":[{"delta":{"content":"Part 2"}}]}\n'
        "data: [DONE]\n"
    ).encode("utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, content=sse_body)

    cfg = CopilotConfig(provider="deepseek", api_key="sk-ds")
    client = OpenAICompatClient(cfg, transport=httpx.MockTransport(handler))

    # Pre-cancelled before request
    pre_cancel = threading.Event()
    pre_cancel.set()
    with pytest.raises(CopilotCancelledError):
        client.chat([{"role": "user", "content": "hi"}], cancel_event=pre_cancel)

    # Cancelled mid-stream inside on_delta
    mid_cancel = threading.Event()
    seen: list[str] = []

    def on_delta(chunk: str) -> None:
        seen.append(chunk)
        mid_cancel.set()

    with pytest.raises(CopilotCancelledError):
        client.chat(
            [{"role": "user", "content": "hi"}],
            stream=True,
            on_delta=on_delta,
            cancel_event=mid_cancel,
        )
    assert seen == ["Part 1"]


@pytest.mark.parametrize(
    ("status_code", "body", "expected_fragment"),
    [
        (401, {"error": {"message": "Incorrect API key provided"}}, "HTTP 401: Incorrect API key provided"),
        (500, {"message": "Internal server error"}, "HTTP 500: Internal server error"),
    ],
)
def test_http_errors_raise_copilot_client_error(
    status_code: int,
    body: dict[str, Any],
    expected_fragment: str,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, json=body)

    cfg = CopilotConfig(provider="openai", api_key="bad-key")
    client = OpenAICompatClient(cfg, transport=httpx.MockTransport(handler))

    with pytest.raises(CopilotClientError, match=expected_fragment):
        client.chat([{"role": "user", "content": "test"}], stream=True)


def test_test_connection_success_and_failure() -> None:
    seen_body: dict[str, Any] = {}

    def ok_handler(request: httpx.Request) -> httpx.Response:
        seen_body.update(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    cfg = CopilotConfig(provider="deepseek", model="deepseek-chat", api_key="sk-ok")
    client_ok = OpenAICompatClient(cfg, transport=httpx.MockTransport(ok_handler))
    ok, msg = client_ok.test_connection()
    assert ok is True
    assert msg == "Connected (deepseek-chat)"
    assert seen_body["max_tokens"] == 1
    assert seen_body["stream"] is False
    assert seen_body["messages"] == [{"role": "user", "content": "ping"}]

    def fail_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": "Unauthorized"}})

    client_fail = OpenAICompatClient(cfg, transport=httpx.MockTransport(fail_handler))
    ok_fail, msg_fail = client_fail.test_connection()
    assert ok_fail is False
    assert "401" in msg_fail
    assert "Unauthorized" in msg_fail


def test_list_models_success_and_http_error() -> None:
    def ok_handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert str(request.url) == "https://api.deepseek.com/v1/models"
        return httpx.Response(
            200,
            json={
                "object": "list",
                "data": [
                    {"id": "deepseek-v4-pro"},
                    {"id": "deepseek-flash"},
                    {"id": "deepseek-flash"},
                ],
            },
        )

    cfg = CopilotConfig(provider="deepseek", api_key="sk-ok")
    client_ok = OpenAICompatClient(cfg, transport=httpx.MockTransport(ok_handler))
    assert client_ok.list_models() == ["deepseek-flash", "deepseek-v4-pro"]

    def err_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": "Invalid API Key"}})

    client_err = OpenAICompatClient(cfg, transport=httpx.MockTransport(err_handler))
    with pytest.raises(CopilotClientError, match="401"):
        client_err.list_models()


def test_per_provider_api_key_memory_and_legacy_migration() -> None:
    store = MockQSettings()

    # Save DeepSeek key
    ds_cfg = CopilotConfig(provider="deepseek", model="deepseek-flash", api_key="sk-ds-111")
    save_copilot_config(ds_cfg, settings=store)

    # Save OpenAI key
    oa_cfg = CopilotConfig(provider="openai", model="gpt-6.2-astra", api_key="sk-oa-222")
    save_copilot_config(oa_cfg, settings=store)

    # Switching back to DeepSeek restores DeepSeek's key without losing OpenAI's key
    switched_ds = switch_provider_config(oa_cfg, "deepseek", settings=store)
    assert switched_ds.provider == "deepseek"
    assert switched_ds.api_key == "sk-ds-111"
    assert switched_ds.model == "deepseek-flash"

    # Switching back to OpenAI still has OpenAI's key
    oa_prof = load_provider_profile("openai", settings=store)
    assert oa_prof["api_key"] == "sk-oa-222"
    assert oa_prof["model"] == "gpt-6.2-astra"

    # Legacy single-slot QSettings migration fallback
    legacy_store = MockQSettings(
        {
            "copilot/provider": "glm",
            "copilot/model": "glm-5.4",
            "copilot/base_url": "https://open.bigmodel.cn/api/paas/v4",
            "copilot/api_key": "sk-glm-legacy",
        }
    )
    loaded_legacy = load_copilot_config(settings=legacy_store)
    assert loaded_legacy.provider == "glm"
    assert loaded_legacy.api_key == "sk-glm-legacy"
    assert loaded_legacy.model == "glm-5.4"
