"""Unit tests for Copilot Markdown-to-HTML renderer and reasoning delta streaming."""

from __future__ import annotations

import json
import re
import threading
from typing import Any

import httpx
import pytest

from structai.viewer.copilot.llm_client import (
    CopilotCancelledError,
    OpenAICompatClient,
)
from structai.viewer.copilot.markdown_render import render_markdown_to_html
from structai.viewer.copilot.providers import CopilotConfig


@pytest.mark.parametrize("text", ["", "   ", "\n\t\r\n"])
@pytest.mark.parametrize("light", [False, True])
def test_empty_and_whitespace_return_empty_string(text: str, light: bool) -> None:
    assert render_markdown_to_html(text, light=light) == ""


def test_html_escaping_prevents_script_injection() -> None:
    md = (
        "# Title <script>alert('h')</script>\n\n"
        "Prose <script>alert('p')</script> and `<script>alert('ic')</script>`\n\n"
        "| Col <script>1</script> | Col 2 |\n"
        "| --- | --- |\n"
        "| <script>alert('td')</script> | safe |\n\n"
        "```python\n"
        "html = '<script>alert(\"code\")</script>'\n"
        "```\n"
    )
    rendered = render_markdown_to_html(md)
    assert "<script>" not in rendered.lower()
    assert rendered.count("&lt;script&gt;") == 6
    assert rendered.count("&lt;/script&gt;") == 6


@pytest.mark.parametrize(
    ("light", "expected_text", "expected_header", "expected_border"),
    [
        (False, "#e6edf3", "#1e293b", "#283548"),
        (True, "#0f172a", "#e2e8f0", "#cbd5e1"),
    ],
)
def test_markdown_table_rendering_themes_alignment_and_inline_cells(
    light: bool,
    expected_text: str,
    expected_header: str,
    expected_border: str,
) -> None:
    md = (
        "| Member | **Ratio** | `Status` |\n"
        "| :--- | :---: | ---: |\n"
        "| B1 | **0.82** | `OK` |\n"
        "| C1 | *0.95* | `WARN` |\n"
    )
    rendered = render_markdown_to_html(md, light=light)

    assert '<table width="100%" cellspacing="0" cellpadding="5"' in rendered
    assert "<thead>" in rendered
    assert "<tbody>" in rendered
    assert expected_text in rendered
    assert expected_header in rendered
    assert expected_border in rendered

    # Verify alignments on headers and cells
    assert 'align="left"' in rendered
    assert 'align="center"' in rendered
    assert 'align="right"' in rendered
    assert "text-align: left;" in rendered
    assert "text-align: center;" in rendered
    assert "text-align: right;" in rendered

    # Verify inline formatting inside header and body cells
    assert "<strong>Ratio</strong>" in rendered
    assert "<strong>0.82</strong>" in rendered
    assert "<em>0.95</em>" in rendered
    assert ">Status</code>" in rendered
    assert ">OK</code>" in rendered

    # Verify alternating row shading on tbody rows
    tr_matches = re.findall(r'<tr style="background-color: ([^;]+);">', rendered)
    assert len(tr_matches) == 2
    assert tr_matches[0] != tr_matches[1]


def test_fenced_code_block_and_inline_code_protect_asterisks() -> None:
    md = (
        "Compute `a*b` and `**not_bold**`, then apply **bold** and *italic*.\n\n"
        "```python\n"
        "def calc(x, y):\n"
        "    # keep *asterisks* and <tags>\n"
        "    return x * y\n"
        "```\n"
    )
    dark_html = render_markdown_to_html(md, light=False)
    light_html = render_markdown_to_html(md, light=True)

    assert "#0b1018" in dark_html
    assert "#f1f5f9" in light_html

    for rendered in (dark_html, light_html):
        assert ">python</div>" in rendered
        assert "<pre " in rendered
        assert "white-space: pre-wrap;" in rendered
        assert "Consolas" in rendered
        assert "    # keep *asterisks* and &lt;tags&gt;" in rendered
        assert ">a*b</code>" in rendered
        assert ">**not_bold**</code>" in rendered
        assert "<strong>bold</strong>" in rendered
        assert "<em>italic</em>" in rendered
        assert "<em>asterisks</em>" not in rendered
        assert "<em>b</em>" not in rendered
        assert "<strong>not_bold</strong>" not in rendered


def test_headings_lists_blockquotes_hr_and_paragraph_line_breaks() -> None:
    md = (
        "# Heading 1\n"
        "## Heading 2\n"
        "### Heading 3\n\n"
        "---\n\n"
        "> Quoted *note* line 1\n"
        "> Quoted line 2\n\n"
        "- First item\n"
        "* Second item\n\n"
        "1. Step one\n"
        "2. Step two\n\n"
        "Line one\n"
        "Line two\n\n"
        "***\n"
    )
    rendered = render_markdown_to_html(md)
    assert "<h1 " in rendered and "Heading 1</h1>" in rendered
    assert "<h2 " in rendered and "Heading 2</h2>" in rendered
    assert "<h3 " in rendered and "Heading 3</h3>" in rendered
    assert rendered.count("<hr ") == 2
    assert "<blockquote " in rendered and "<em>note</em>" in rendered
    assert "<ul " in rendered
    assert "<li>First item</li>" in rendered
    assert "<li>Second item</li>" in rendered
    assert "<ol " in rendered
    assert "<li>Step one</li>" in rendered
    assert "<li>Step two</li>" in rendered
    assert "Line one<br/>Line two" in rendered


def test_chat_sse_invokes_on_reasoning_delta_for_reasoner_model() -> None:
    sse_body = (
        'data: {"choices":[{"delta":{"reasoning_content":"Think 1. "}}]}\n'
        'data: {"choices":[{"delta":{"reasoning_content":"Think 2."}}]}\n'
        'data: {"choices":[{"delta":{"content":"Final "}}]}\n'
        'data: {"choices":[{"delta":{"content":"answer."},"finish_reason":"stop"}]}\n'
        "data: [DONE]\n"
    ).encode("utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"Content-Type": "text/event-stream"},
            content=sse_body,
        )

    cfg = CopilotConfig(provider="deepseek", model="deepseek-reasoner", api_key="sk-ds")
    client = OpenAICompatClient(cfg, transport=httpx.MockTransport(handler))

    reasoning_deltas: list[str] = []
    content_deltas: list[str] = []
    resp = client.chat(
        [{"role": "user", "content": "Check beam"}],
        stream=True,
        on_delta=content_deltas.append,
        on_reasoning_delta=reasoning_deltas.append,
    )

    assert reasoning_deltas == ["Think 1. ", "Think 2."]
    assert content_deltas == ["Final ", "answer."]
    assert resp.reasoning_content == "Think 1. Think 2."
    assert resp.content == "Final answer."
    assert resp.finish_reason == "stop"

    # Backward compatibility: omitting on_reasoning_delta still succeeds
    resp_omitted = client.chat([{"role": "user", "content": "Check beam"}], stream=True)
    assert resp_omitted.reasoning_content == "Think 1. Think 2."
    assert resp_omitted.content == "Final answer."


def test_chat_sse_cancel_event_inside_on_reasoning_delta() -> None:
    sse_body = (
        'data: {"choices":[{"delta":{"reasoning_content":"R1"}}]}\n'
        'data: {"choices":[{"delta":{"reasoning_content":"R2"}}]}\n'
        "data: [DONE]\n"
    ).encode("utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"Content-Type": "text/event-stream"},
            content=sse_body,
        )

    cfg = CopilotConfig(provider="deepseek", model="deepseek-reasoner", api_key="sk-ds")
    client = OpenAICompatClient(cfg, transport=httpx.MockTransport(handler))

    cancel = threading.Event()
    seen: list[str] = []

    def on_reasoning(chunk: str) -> None:
        seen.append(chunk)
        cancel.set()

    with pytest.raises(CopilotCancelledError):
        client.chat(
            [{"role": "user", "content": "Check"}],
            stream=True,
            on_reasoning_delta=on_reasoning,
            cancel_event=cancel,
        )
    assert seen == ["R1"]


@pytest.mark.parametrize("stream_flag", [False, True])
def test_chat_json_response_invokes_on_reasoning_delta_and_backward_compat(
    stream_flag: bool,
) -> None:
    payload: dict[str, Any] = {
        "choices": [
            {
                "finish_reason": "stop",
                "message": {
                    "role": "assistant",
                    "reasoning_content": "Non-stream thought",
                    "content": "Non-stream reply",
                },
            }
        ]
    }

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    cfg = CopilotConfig(provider="deepseek", model="deepseek-reasoner", api_key="sk-ds")
    client = OpenAICompatClient(cfg, transport=httpx.MockTransport(handler))

    reasoning_deltas: list[str] = []
    content_deltas: list[str] = []
    resp = client.chat(
        [{"role": "user", "content": "Hi"}],
        stream=stream_flag,
        on_delta=content_deltas.append,
        on_reasoning_delta=reasoning_deltas.append,
    )

    assert reasoning_deltas == ["Non-stream thought"]
    assert content_deltas == ["Non-stream reply"]
    assert resp.reasoning_content == "Non-stream thought"
    assert resp.content == "Non-stream reply"

    # Omitting on_reasoning_delta remains fully backward compatible
    resp_compat = client.chat([{"role": "user", "content": "Hi"}], stream=stream_flag)
    assert resp_compat.reasoning_content == "Non-stream thought"
    assert resp_compat.content == "Non-stream reply"
