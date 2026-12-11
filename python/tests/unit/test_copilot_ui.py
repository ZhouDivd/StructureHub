"""Headless PySide6 integration tests for the AI Copilot panel inside StructAIViewerWindow."""

from __future__ import annotations

import json
import os
from typing import Any

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from structai.usm import LoadPattern, Member, Node, Section, UsmModel, compute_csi_axes, gb_steel
from structai.viewer.app import StructAIViewerWindow
from structai.viewer.copilot.controller import CopilotController, PendingApproval
from structai.viewer.copilot.llm_client import LlmResponse, ToolCall
from structai.viewer.copilot.providers import CopilotConfig


def _qapp() -> QApplication:
    return QApplication.instance() or QApplication([])


def _wait_until(predicate: Any, timeout_ms: int = 2000) -> bool:
    import time

    app = _qapp()
    deadline = time.monotonic() + timeout_ms / 1000.0
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    app.processEvents()
    return bool(predicate())


def _sample_portal_model() -> UsmModel:
    mat = gb_steel("Q355", material_id="Q355B")
    sec1 = Section(id="H300x200x8x12", shape="i_section", dims={"h": 0.30, "bf": 0.20, "tw": 0.008, "tf": 0.012}, material_id="Q355B")
    sec2 = Section(id="P114x5", shape="pipe", dims={"od": 0.114, "tw": 0.005}, material_id="Q355B")
    nodes = [
        Node(id="N1", xyz=(0.0, 0.0, 0.0), restraint=(True, True, True, False, False, False)),
        Node(id="N2", xyz=(6.0, 0.0, 0.0), restraint=(True, True, True, False, False, False)),
        Node(id="N3", xyz=(0.0, 0.0, 4.0)),
        Node(id="N4", xyz=(6.0, 0.0, 4.0)),
    ]
    members = [
        Member(id="C1", i_node="N1", j_node="N3", section_id="H300x200x8x12", role="column", local_axes=compute_csi_axes((0.0, 0.0, 0.0), (0.0, 0.0, 4.0), beta_deg=0.0)),
        Member(id="C2", i_node="N2", j_node="N4", section_id="H300x200x8x12", role="column", local_axes=compute_csi_axes((6.0, 0.0, 0.0), (6.0, 0.0, 4.0), beta_deg=0.0)),
        Member(id="B1", i_node="N3", j_node="N4", section_id="P114x5", role="beam", local_axes=compute_csi_axes((0.0, 0.0, 4.0), (6.0, 0.0, 4.0), beta_deg=0.0)),
    ]
    return UsmModel(
        meta={"project": "PortalTest", "units": "kN_m_C"},
        materials=[mat],
        sections=[sec1, sec2],
        nodes=nodes,
        members=members,
        load_patterns=[LoadPattern(id="DEAD", type="dead", self_weight_factor=1.0)],
    )


class _ScriptedClient:
    """Mock OpenAI-compatible client replaying scripted LlmResponse objects."""

    def __init__(self, responses: list[LlmResponse]) -> None:
        self._responses = list(responses)
        self.calls: list[list[dict[str, Any]]] = []

    def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        *,
        stream: bool = True,
        on_delta: Any = None,
        on_reasoning_delta: Any = None,
        cancel_event: Any = None,
    ) -> LlmResponse:
        self.calls.append(messages)
        if not self._responses:
            return LlmResponse(content="Done.", finish_reason="stop")
        resp = self._responses.pop(0)
        if on_reasoning_delta is not None and resp.reasoning_content:
            on_reasoning_delta(resp.reasoning_content)
        if on_delta is not None and resp.content:
            on_delta(resp.content)
        return resp


def test_copilot_panel_toggle_and_provider_switch() -> None:
    _qapp()
    win = StructAIViewerWindow(model=_sample_portal_model(), headless_test=True)
    try:
        assert hasattr(win, "copilot_panel")
        assert win.copilot_panel.isHidden() is True
        assert win.activity_rail.copilot_btn.isChecked() is False

        assert win.toggle_copilot_panel(True) is True
        assert win.copilot_panel.isHidden() is False
        assert win.activity_rail.copilot_btn.isChecked() is True
        assert win.main_splitter.sizes()[2] > 0

        for provider_key in ("openai", "deepseek", "kimi", "glm"):
            idx = win.copilot_panel.provider_combo.findData(provider_key)
            assert idx >= 0
            win.copilot_panel.provider_combo.setCurrentIndex(idx)
            assert win._copilot_controller.config.provider == provider_key

        # Light/dark theme toggle updates copilot panel cleanly
        win.set_background_color("#ffffff")
        assert win.copilot_panel._light_theme is True
        win.set_background_color("#11161f")
        assert win.copilot_panel._light_theme is False

        assert win.toggle_copilot_panel(False) is False
        assert win.copilot_panel.isHidden() is True
        assert win.main_splitter.sizes()[2] == 0
    finally:
        win.close()


def test_copilot_end_to_end_read_edit_undo_heavy_and_redaction() -> None:
    _qapp()
    win = StructAIViewerWindow(model=_sample_portal_model(), headless_test=True)
    try:
        secret = "sk-live-super-secret-token-9999"
        responses = [
            # Turn 1: auto read + auto edit + stop
            LlmResponse(
                tool_calls=[
                    ToolCall(id="call_read", name="get_model_summary", arguments_json="{}"),
                    ToolCall(
                        id="call_edit",
                        name="edit_member_section",
                        arguments_json=json.dumps({"member_ids": ["B1"], "section_id": "P140x5"}),
                    ),
                ],
                finish_reason="tool_calls",
            ),
            LlmResponse(content="已汇总模型并将 B1 截面改为 P140x5。", finish_reason="stop"),
            # Turn 2: heavy tool (run_modeling_script)
            LlmResponse(
                tool_calls=[
                    ToolCall(
                        id="call_script",
                        name="run_modeling_script",
                        arguments_json=json.dumps(
                            {
                                "description": "Add diagonal brace BR1",
                                "code": (
                                    "axes = compute_csi_axes((0.0, 0.0, 0.0), (6.0, 0.0, 4.0), beta_deg=0.0)\n"
                                    "model.members.append(Member(id='BR1', i_node='N1', j_node='N4', "
                                    "section_id='P114x5', role='brace', local_axes=axes))\n"
                                    "result_model = model\n"
                                ),
                            }
                        ),
                    )
                ],
                finish_reason="tool_calls",
            ),
            LlmResponse(content="已完成参数化脚本加撑，新增 BR1。", finish_reason="stop"),
        ]
        client = _ScriptedClient(responses)
        cfg = CopilotConfig(
            provider="kimi",
            model="kimi-k3.1-pro",
            api_key=secret,
            auto_approve_heavy=False,
        )
        ctrl = CopilotController(win._copilot_host, config=cfg, client_factory=lambda _c: client)
        win._copilot_controller = ctrl
        win.copilot_panel.bind_controller(ctrl)

        finished_msgs: list[str] = []
        approvals: list[PendingApproval] = []
        ctrl.assistantMessageFinished.connect(finished_msgs.append)
        ctrl.approvalRequested.connect(approvals.append)

        # Turn 1: Read + Edit run automatically
        ctrl.send_user_message("把 B1 改成 P140x5")
        assert _wait_until(lambda: not ctrl.is_busy)
        assert any("P140x5" in msg for msg in finished_msgs)
        b1 = next(m for m in win._model.members if m.id == "B1")
        assert b1.section_id == "P140x5"

        # Undo via StructAIViewerWindow
        assert win.undo_edit() is True
        b1_reverted = next(m for m in win._model.members if m.id == "B1")
        assert b1_reverted.section_id == "P114x5"

        # Turn 2: Heavy tool pauses for confirmation
        ctrl.send_user_message("在 N1-N4 加一根斜撑 BR1")
        assert _wait_until(lambda: len(approvals) == 1)
        assert approvals[0].tool_name == "run_modeling_script"
        assert len(win._model.members) == 3  # Blocked until approved

        ctrl.approve_pending()
        assert _wait_until(lambda: not ctrl.is_busy)
        assert any("BR1" in msg for msg in finished_msgs)
        assert any(m.id == "BR1" for m in win._model.members)

        # Even scripted model swaps undo cleanly
        assert win.undo_edit() is True
        assert all(m.id != "BR1" for m in win._model.members)

        # Diagnostic bundle strictly redacts API key
        diag = ctrl.export_diagnostic_text()
        assert "kimi" in diag
        assert secret not in diag

        # Auto-approve heavy mode runs run_modeling_script immediately without blocking, still undoable
        ctrl.set_config(cfg.model_copy(update={"auto_approve_heavy": True}), persist=False)
        auto_client = _ScriptedClient(
            [
                LlmResponse(
                    tool_calls=[
                        ToolCall(
                            id="call_script_auto",
                            name="run_modeling_script",
                            arguments_json=json.dumps(
                                {
                                    "description": "Auto brace BR2",
                                    "code": (
                                        "axes = compute_csi_axes((0.0, 0.0, 0.0), (6.0, 0.0, 4.0), beta_deg=0.0)\n"
                                        "model.members.append(Member(id='BR2', i_node='N1', j_node='N4', "
                                        "section_id='P114x5', role='brace', local_axes=axes))\n"
                                        "result_model = model\n"
                                    ),
                                }
                            ),
                        )
                    ],
                    finish_reason="tool_calls",
                ),
                LlmResponse(content="自动完成 BR2 建模。", finish_reason="stop"),
            ]
        )
        ctrl_auto = CopilotController(
            win._copilot_host,
            config=cfg.model_copy(update={"auto_approve_heavy": True, "max_steps": 60}),
            client_factory=lambda _c: auto_client,
            persist_config=False,
        )
        ctrl_auto.send_user_message("自动添加斜撑 BR2")
        assert _wait_until(lambda: not ctrl_auto.is_busy)
        assert ctrl_auto.pending_approval is None
        assert any(m.id == "BR2" for m in win._model.members)
        assert win.undo_edit() is True
        assert all(m.id != "BR2" for m in win._model.members)
    finally:
        win.close()


def test_copilot_markdown_reasoning_and_skills() -> None:
    _qapp()
    win = StructAIViewerWindow(model=_sample_portal_model(), headless_test=True)
    try:
        win.toggle_copilot_panel(True)
        md_reply = (
            "### 校核结论\n\n"
            "| 构件 | 截面 | 应力比 |\n"
            "| :--- | :--- | ---: |\n"
            "| **C1** | `H300x200x8x12` | 0.42 |\n\n"
            "```python\nsec = 'P140x5'\n```"
        )
        client = _ScriptedClient(
            [
                LlmResponse(
                    reasoning_content="先按 GB 50017 分组统计上弦与腹杆极值。",
                    content=md_reply,
                    finish_reason="stop",
                ),
                LlmResponse(content="Pinned skill reply.", finish_reason="stop"),
            ]
        )
        cfg = CopilotConfig(provider="deepseek", model="deepseek-flash", api_key="sk-test-1234")
        ctrl = CopilotController(win._copilot_host, config=cfg, client_factory=lambda _c: client)
        win._copilot_controller = ctrl
        win.copilot_panel.bind_controller(ctrl)

        ctrl.send_user_message("帮我把曲面网架截面分级优化")
        assert _wait_until(lambda: not ctrl.is_busy)

        # Skill auto-routed & injected into system prompt
        assert ctrl.active_skill is not None
        assert ctrl.active_skill.skill_id == "space_grid_section_opt"
        assert "space_grid_section_opt" in client.calls[0][0]["content"]
        assert win.copilot_panel.skill_badge.isHidden() is False

        # Assistant bubble renders Markdown table + code block & collapsed reasoning
        assert len(win.copilot_panel._assistant_bubbles) == 1
        bubble = win.copilot_panel._assistant_bubbles[0]
        assert "先按 GB 50017" in bubble.reasoning_text()
        assert bubble.reasoning_toggle_btn.isHidden() is False
        assert bubble.reasoning_label.isHidden() is True  # collapsed by default
        bubble.reasoning_toggle_btn.setChecked(True)
        assert bubble.reasoning_label.isHidden() is False

        html_out = bubble.rendered_html()
        assert "<table" in html_out
        assert "<pre" in html_out
        assert "H300x200x8x12" in html_out

        # Re-theme triggers clean re-render of existing assistant bubbles
        win.set_background_color("#ffffff")
        assert "#e2e8f0" in bubble.rendered_html() or "#f1f5f9" in bubble.rendered_html()

        # Manual skill pinning via combo box
        idx = win.copilot_panel.skill_combo.findData("model_qa_and_results_audit")
        assert idx >= 0
        win.copilot_panel.skill_combo.setCurrentIndex(idx)
        ctrl.send_user_message("总结模型情况")
        assert _wait_until(lambda: not ctrl.is_busy)
        assert ctrl.active_skill is not None
        assert ctrl.active_skill.skill_id == "model_qa_and_results_audit"
    finally:
        win.close()


def test_copilot_panel_wrapping_and_width_clamping() -> None:
    app = _qapp()
    win = StructAIViewerWindow(model=_sample_portal_model(), headless_test=True)
    try:
        win.resize(1280, 760)
        win.toggle_copilot_panel(True)
        panel = win.copilot_panel
        assert panel.maximumWidth() >= 1000
        panel.resize(420, 720)
        app.processEvents()

        wide_md = (
            "| 类别 | 原截面 | 新截面 | 数量与说明 |\n"
            "| :--- | :--- | :--- | :--- |\n"
            "| X向主梁 | `BM450x1000` | `HN1100x300x20x36` | "
            "`super_long_identifier_without_spaces_for_wrapping_verification_1234567890` |\n"
        )
        panel._on_user_message_added("super_long_token_" + "x" * 120)
        panel._on_assistant_stream_started()
        panel._on_assistant_delta(wide_md)
        panel._on_assistant_finished(wide_md)
        panel._sync_feed_widths()
        app.processEvents()

        vp = panel.feed_scroll.viewport()
        assert vp is not None
        assert panel.feed_container.width() <= vp.width() + 2
        bubble = panel._assistant_bubbles[-1]
        assert "table-layout: fixed" in bubble.rendered_html()
        assert bubble.browser.document().textWidth() <= vp.width()
        assert bubble.browser.sizeHint().width() >= 120
        assert bubble.browser.minimumSizeHint().width() == 0
    finally:
        win.close()
