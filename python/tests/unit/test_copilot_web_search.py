"""Unit tests for AI Copilot live web search & fetch tools (DeepSeek compatible)."""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Any

import httpx
import pytest

from structai.viewer.copilot.controller import CopilotController
from structai.viewer.copilot.llm_client import LlmResponse
from structai.viewer.copilot.panel import CopilotPanel, CopilotSettingsDialog
from structai.viewer.copilot.providers import (
    CopilotConfig,
    load_copilot_config,
    save_copilot_config,
)
from structai.viewer.copilot.tools import build_default_registry
from structai.viewer.copilot.web_tools import perform_web_fetch, perform_web_search


class _DummyHost:
    def get_model(self) -> Any:
        return None

    def get_model_path(self) -> Path | None:
        return None

    def get_edit_session(self) -> Any:
        return None

    def get_selection(self) -> list[tuple[str, str]]:
        return []

    def get_display_state(self) -> dict[str, Any]:
        return {"mode": "undeformed"}

    def get_last_code_report(self) -> Any:
        return None

    def set_last_code_report(self, report: Any) -> None:
        _ = report

    def apply_viewport_focus(self, **_kwargs: Any) -> None:
        pass

    def notify_model_edited(self, label: str, *, full_rebuild: bool = False) -> None:
        _ = (label, full_rebuild)

    def trigger_etabs_solve(self) -> str:
        return ""

    def trigger_report_build(self, output_dir: str | None = None) -> str:
        _ = output_dir
        return ""

    def load_usm_file(self, path: str | Path) -> None:
        _ = path


def test_perform_web_search_bing_decode_and_ddg_fallback() -> None:
    target = "https://www.mohurd.gov.cn/gb50017.html"
    encoded = "a1" + base64.urlsafe_b64encode(target.encode("utf-8")).decode("ascii").rstrip("=")
    bing_html = (
        f'<html><body><ul><li class="b_algo"><h2>'
        f'<a href="https://cn.bing.com/ck/a?!&&u={encoded}">GB 50017-2017 Steel Standard</a>'
        f"</h2><p>Steel design code provisions for flexural-torsional buckling.</p></li></ul></body></html>"
    )

    def _bing_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=bing_html, headers={"content-type": "text/html"})

    res = perform_web_search(
        "GB 50017 steel",
        max_results=3,
        transport=httpx.MockTransport(_bing_handler),
    )
    assert res["count"] == 1
    assert res["engine"] == "bing_cn"
    assert res["results"][0]["url"] == target
    assert "GB 50017" in res["results"][0]["title"]
    assert "buckling" in res["results"][0]["snippet"]

    # When Bing fails/returns empty, fallback automatically tries DuckDuckGo HTML
    ddg_html = (
        '<html><body><div class="result">'
        '<a class="result__a" href="https://example.org/jgj99">JGJ 99 High-Rise Steel</a>'
        '<a class="result__snippet">Tall steel code summary.</a>'
        "</div></body></html>"
    )

    def _fallback_handler(req: httpx.Request) -> httpx.Response:
        if "duckduckgo.com" in str(req.url):
            return httpx.Response(200, text=ddg_html, headers={"content-type": "text/html"})
        return httpx.Response(503, text="busy")

    res_ddg = perform_web_search(
        "JGJ 99",
        max_results=3,
        transport=httpx.MockTransport(_fallback_handler),
    )
    assert res_ddg["count"] == 1
    assert res_ddg["engine"] == "duckduckgo_html"
    assert res_ddg["results"][0]["url"] == "https://example.org/jgj99"


def test_perform_web_fetch_extracts_text_and_blocks_private_hosts() -> None:
    with pytest.raises(ValueError, match="local/internal|non-public"):
        perform_web_fetch("http://127.0.0.1:8080/secret")
    with pytest.raises(ValueError, match="local/internal|non-public"):
        perform_web_fetch("http://localhost/admin")

    sample_html = (
        "<html><head><title>Struct Code Note</title><style>.x{}</style></head>"
        "<body><h1>Clause 6.1</h1><script>alert(1)</script>"
        "<p>Steel strength Q355 fy=305 MPa.</p></body></html>"
    )

    def _fetch_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=sample_html, headers={"content-type": "text/html; charset=utf-8"})

    fetched = perform_web_fetch(
        "https://example.org/code.html",
        max_chars=500,
        transport=httpx.MockTransport(_fetch_handler),
    )
    assert fetched["title"] == "Struct Code Note"
    assert "Clause 6.1" in fetched["text"]
    assert "Q355" in fetched["text"]
    assert "alert(1)" not in fetched["text"]


def test_config_controller_and_panel_toggle_web_search() -> None:
    store: dict[str, Any] = {}
    cfg_default = CopilotConfig(provider="deepseek", model="deepseek-chat", api_key="sk-test")
    assert cfg_default.web_search_enabled is True
    save_copilot_config(cfg_default.model_copy(update={"web_search_enabled": False}), settings=store)
    loaded = load_copilot_config(settings=store)
    assert loaded.web_search_enabled is False

    seen_tool_names: list[set[str]] = []

    class _CapturingClient:
        def chat(self, _msgs: Any, tools: list[dict[str, Any]] | None = None, **_kw: Any) -> LlmResponse:
            seen_tool_names.append({str(t["function"]["name"]) for t in (tools or [])})
            return LlmResponse(content="OK", finish_reason="stop")

    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    ctrl = CopilotController(
        _DummyHost(),
        config=cfg_default,
        registry=build_default_registry(),
        client_factory=lambda _c: _CapturingClient(),
        persist_config=False,
    )
    panel = CopilotPanel(ctrl)
    assert panel.web_search_check.isChecked() is True

    # With web_search_enabled=True -> web_search & web_fetch included
    ctrl.send_user_message("查一下最新钢结构规范")
    for _ in range(30):
        app.processEvents()
        if not ctrl.is_busy:
            break
    assert {"web_search", "web_fetch"}.issubset(seen_tool_names[-1])

    # Toggle web_search_check off -> excluded from tools sent to DeepSeek
    panel.web_search_check.setChecked(False)
    app.processEvents()
    assert ctrl.config.web_search_enabled is False

    ctrl.send_user_message("只查当前模型")
    for _ in range(30):
        app.processEvents()
        if not ctrl.is_busy:
            break
    assert "web_search" not in seen_tool_names[-1]
    assert "web_fetch" not in seen_tool_names[-1]

    dlg = CopilotSettingsDialog(ctrl.config)
    assert dlg.web_search_check.isChecked() is False
    dlg.web_search_check.setChecked(True)
    assert dlg.build_config().web_search_enabled is True
