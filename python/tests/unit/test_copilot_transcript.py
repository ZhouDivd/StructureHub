"""Unit tests for full untruncated AI Copilot transcript logging and UI export."""

from __future__ import annotations

import ast
import json
import os
import time
from pathlib import Path
from typing import Any

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from structai.usm import LoadPattern, Member, Node, Section, UsmModel, compute_csi_axes, gb_steel
from structai.viewer.app import StructAIViewerWindow
from structai.viewer.copilot.controller import _MAX_HISTORY_MESSAGES, CopilotController
from structai.viewer.copilot.llm_client import LlmResponse, ToolCall
from structai.viewer.copilot.providers import CopilotConfig


def _qapp() -> QApplication:
    return QApplication.instance() or QApplication([])


def _wait_until(predicate: Any, timeout_ms: int = 2500) -> bool:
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
    sec1 = Section(
        id="H300x200x8x12",
        shape="i_section",
        dims={"h": 0.30, "bf": 0.20, "tw": 0.008, "tf": 0.012},
        material_id="Q355B",
    )
    sec2 = Section(id="P114x5", shape="pipe", dims={"od": 0.114, "tw": 0.005}, material_id="Q355B")
    nodes = [
        Node(id="N1", xyz=(0.0, 0.0, 0.0), restraint=(True, True, True, False, False, False)),
        Node(id="N2", xyz=(6.0, 0.0, 0.0), restraint=(True, True, True, False, False, False)),
        Node(id="N3", xyz=(0.0, 0.0, 4.0)),
        Node(id="N4", xyz=(6.0, 0.0, 4.0)),
    ]
    members = [
        Member(
            id="C1",
            i_node="N1",
            j_node="N3",
            section_id="H300x200x8x12",
            role="column",
            local_axes=compute_csi_axes((0.0, 0.0, 0.0), (0.0, 0.0, 4.0), beta_deg=0.0),
        ),
        Member(
            id="C2",
            i_node="N2",
            j_node="N4",
            section_id="H300x200x8x12",
            role="column",
            local_axes=compute_csi_axes((6.0, 0.0, 0.0), (6.0, 0.0, 4.0), beta_deg=0.0),
        ),
        Member(
            id="B1",
            i_node="N3",
            j_node="N4",
            section_id="P114x5",
            role="beam",
            local_axes=compute_csi_axes((0.0, 0.0, 4.0), (6.0, 0.0, 4.0), beta_deg=0.0),
        ),
    ]
    return UsmModel(
        meta={"project": "TranscriptTest", "units": "kN_m_C"},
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
        if not self._responses:
            return LlmResponse(content="Done.", finish_reason="stop")
        resp = self._responses.pop(0)
        if on_reasoning_delta is not None and resp.reasoning_content:
            on_reasoning_delta(resp.reasoning_content)
        if on_delta is not None and resp.content:
            on_delta(resp.content)
        return resp


def test_transcript_module_has_zero_pyside6_imports() -> None:
    transcript_path = (
        Path(__file__).resolve().parents[2]
        / "src"
        / "structai"
        / "viewer"
        / "copilot"
        / "transcript.py"
    )
    tree = ast.parse(transcript_path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert all(not alias.name.startswith("PySide6") for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert not (node.module or "").startswith("PySide6")


def test_full_transcript_records_reasoning_tools_errors_and_redacts_secrets(tmp_path: Path) -> None:
    _qapp()
    win = StructAIViewerWindow(model=_sample_portal_model(), headless_test=True)
    secret = "sk-super-secret-transcript-token-9999"
    long_tail_marker = "LONG_PROSE_END_MARKER_42"
    long_answer = ("这是一个非常详细的工程分析说明。\n" * 90) + long_tail_marker + f" (ref {secret})"
    try:
        client = _ScriptedClient(
            [
                LlmResponse(
                    reasoning_content="先查全部构件，再输出完整分析报告。",
                    tool_calls=[
                        ToolCall(
                            id="call_qm_1",
                            name="query_members",
                            arguments_json=json.dumps({"role": "beam"}),
                        )
                    ],
                    finish_reason="tool_calls",
                ),
                LlmResponse(
                    reasoning_content="已获取梁构件列表，整理详尽结论。",
                    content=long_answer,
                    finish_reason="stop",
                ),
            ]
        )
        cfg = CopilotConfig(provider="deepseek", model="deepseek-flash", api_key=secret)
        ctrl = CopilotController(
            win._copilot_host,
            config=cfg,
            client_factory=lambda _c: client,
            persist_config=False,
            log_dir=tmp_path,
        )

        ctrl.send_user_message("请分析所有梁构件并给出完整建议")
        assert _wait_until(lambda: not ctrl.is_busy)

        md_text = ctrl.export_full_transcript_markdown()
        assert "请分析所有梁构件并给出完整建议" in md_text
        assert "先查全部构件，再输出完整分析报告。" in md_text
        assert "query_members" in md_text
        assert '"role": "beam"' in md_text
        assert "call_qm_1" in md_text
        assert long_tail_marker in md_text
        assert secret not in md_text
        assert "***REDACTED***" in md_text

        json_raw = ctrl.export_full_transcript_json()
        assert secret not in json_raw
        parsed = json.loads(json_raw)
        assert parsed["schema_version"] == "copilot_transcript_v1"
        assert parsed["config"]["api_key"] == "***REDACTED***"
        kinds = [rec["kind"] for rec in parsed["records"]]
        assert kinds == ["user", "assistant", "tool_result", "assistant"]
        assert parsed["records"][1]["tool_calls"][0]["arguments"] == {"role": "beam"}
        assert long_tail_marker in parsed["records"][3]["content"]
    finally:
        win.close()


def test_transcript_survives_history_trim_and_rotates_on_clear(tmp_path: Path) -> None:
    _qapp()
    win = StructAIViewerWindow(model=_sample_portal_model(), headless_test=True)
    try:
        total_turns = _MAX_HISTORY_MESSAGES + 5
        responses = [
            LlmResponse(content=f"第 {idx} 轮完整回复。", finish_reason="stop")
            for idx in range(total_turns)
        ]
        client = _ScriptedClient(responses)
        cfg = CopilotConfig(provider="deepseek", model="deepseek-flash", api_key="sk-test-trim")
        ctrl = CopilotController(
            win._copilot_host,
            config=cfg,
            client_factory=lambda _c: client,
            persist_config=False,
            log_dir=tmp_path,
        )

        for idx in range(total_turns):
            ctrl.send_user_message(f"第 {idx} 轮工程提问")
            assert _wait_until(lambda: not ctrl.is_busy)

        # LLM context list was trimmed, while full session log preserved every turn
        assert len(ctrl._messages) <= _MAX_HISTORY_MESSAGES
        md_text = ctrl.export_full_transcript_markdown()
        assert "第 0 轮工程提问" in md_text
        assert "第 0 轮完整回复。" in md_text
        assert f"第 {total_turns - 1} 轮工程提问" in md_text
        assert f"第 {total_turns - 1} 轮完整回复。" in md_text

        old_session_id = ctrl.session_id
        session_md = tmp_path / f"session_{old_session_id}.md"
        session_json = tmp_path / f"session_{old_session_id}.json"
        latest_md = tmp_path / "latest_copilot_session.md"
        assert session_md.exists()
        assert session_json.exists()
        assert latest_md.exists()

        # Clearing history rotates to a new session without deleting prior logs
        ctrl.clear_history()
        new_session_id = ctrl.session_id
        assert new_session_id != old_session_id
        assert session_md.exists()

        client_next = _ScriptedClient([LlmResponse(content="新会话回复", finish_reason="stop")])
        ctrl._client_factory = lambda _c: client_next
        ctrl.send_user_message("新会话提问")
        assert _wait_until(lambda: not ctrl.is_busy)
        assert (tmp_path / f"session_{new_session_id}.md").exists()
        assert "第 0 轮工程提问" in session_md.read_text(encoding="utf-8")
        assert "新会话提问" in (tmp_path / f"session_{new_session_id}.md").read_text(encoding="utf-8")
    finally:
        win.close()


def test_panel_log_menu_copy_and_save(tmp_path: Path) -> None:
    app = _qapp()
    win = StructAIViewerWindow(model=_sample_portal_model(), headless_test=True)
    try:
        win.toggle_copilot_panel(True)
        client = _ScriptedClient([LlmResponse(content="面板导出校验回复。", finish_reason="stop")])
        cfg = CopilotConfig(provider="deepseek", model="deepseek-flash", api_key="sk-panel-test")
        ctrl = CopilotController(
            win._copilot_host,
            config=cfg,
            client_factory=lambda _c: client,
            persist_config=False,
            log_dir=tmp_path,
        )
        win._copilot_controller = ctrl
        win.copilot_panel.bind_controller(ctrl)

        ctrl.send_user_message("测试面板日志菜单")
        assert _wait_until(lambda: not ctrl.is_busy)

        panel = win.copilot_panel
        assert panel.log_btn is panel.diag_btn
        assert len(panel.log_menu.actions()) >= 5

        panel._copy_full_transcript()
        clipboard = QApplication.clipboard()
        assert clipboard is not None
        assert "面板导出校验回复。" in clipboard.text()
        assert "测试面板日志菜单" in clipboard.text()

        panel._copy_diagnostics()
        assert "# StructAI Copilot Diagnostic Report" in clipboard.text()
        assert f"session_{ctrl.session_id}.md" in clipboard.text()

        md_out = panel.save_transcript_to_path(tmp_path / "exported_chat.md")
        json_out = panel.save_transcript_to_path(tmp_path / "exported_chat.json")
        app.processEvents()
        assert md_out is not None and md_out.exists()
        assert json_out is not None and json_out.exists()
        assert "面板导出校验回复。" in md_out.read_text(encoding="utf-8")
        assert json.loads(json_out.read_text(encoding="utf-8"))["session"]["session_id"] == ctrl.session_id
    finally:
        win.close()
