"""Unit tests for Rhino 9 MCP bridge discovery and Copilot Rhino tool handlers."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

from structai.viewer.copilot import rhino_bridge
from structai.viewer.copilot.rhino_bridge import (
    RhinoBridgeError,
    RhinoMcpBridge,
    discover_rhino_mcp_server,
)
from structai.viewer.copilot.tools import build_default_registry


class _FakeHost:
    def __init__(self) -> None:
        self.loaded_usm_paths: list[Path] = []

    def get_model(self) -> Any:
        return None

    def get_model_path(self) -> Path | None:
        return None

    def get_edit_session(self) -> Any:
        return None

    def get_selection(self) -> list[tuple[str, str]]:
        return []

    def get_display_state(self) -> dict[str, Any]:
        return {"mode": "model", "case_name": ""}

    def get_last_code_report(self) -> Any:
        return None

    def set_last_code_report(self, report: Any) -> None:
        pass

    def apply_viewport_focus(self, **_kwargs: Any) -> None:
        pass

    def notify_model_edited(self, _label: str, *, full_rebuild: bool = False) -> None:
        pass

    def trigger_etabs_solve(self) -> str:
        return "ok"

    def trigger_report_build(self, output_dir: str | None = None) -> str:
        return str(output_dir or "")

    def load_usm_file(self, path: str | Path) -> None:
        self.loaded_usm_paths.append(Path(path))


class _FakeRhinoBridge:
    def __init__(self, responses: dict[str, dict[str, Any]] | None = None) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.responses = responses or {}

    def call_tool(
        self,
        tool_name: str,
        arguments: dict[str, Any] | None = None,
        *,
        timeout_s: float = 90.0,
    ) -> dict[str, Any]:
        self.calls.append((tool_name, dict(arguments or {})))
        resp = self.responses.get(tool_name)
        if isinstance(resp, Exception):
            raise resp
        return resp or {"ok": True, "text": f"{tool_name} ok", "data": {"status": "ok"}}


def test_discover_rhino_mcp_server_from_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_exe = tmp_path / "rhino-mcp-router.exe"
    fake_exe.write_text("stub", encoding="utf-8")
    monkeypatch.setenv("RHINO_MCP_ROUTER_EXE", str(fake_exe))

    spec = discover_rhino_mcp_server()
    assert spec == (str(fake_exe), [], {})


def test_rhino_tools_registered_and_risk_levels() -> None:
    reg = build_default_registry()
    assert reg.get("rhino_get_context").risk_level == "read"
    assert reg.get("rhino_run_python").risk_level == "heavy"
    assert reg.get("rhino_export_usm").risk_level == "heavy"


def test_rhino_get_context_and_run_python_mocked(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeRhinoBridge(
        {
            "get_context": {
                "ok": True,
                "text": json.dumps({"doc": "Panda.3dm", "objects": 12}),
                "data": {"doc": "Panda.3dm", "objects": 12},
            },
            "run_python": {
                "ok": True,
                "text": "Created NURBS torso",
                "data": {"created": 1},
            },
        }
    )
    monkeypatch.setattr(rhino_bridge, "get_rhino_bridge", lambda: fake)

    reg = build_default_registry()
    host = _FakeHost()

    ctx_out = reg.execute("rhino_get_context", host, {})
    assert ctx_out.ok is True
    assert ctx_out.data["context"]["doc"] == "Panda.3dm"

    py_out = reg.execute(
        "rhino_run_python",
        host,
        {
            "description": "Create sphere surface in Rhino",
            "code": "import Rhino\n__rhino_doc__.Objects.AddSphere(Rhino.Geometry.Sphere(Rhino.Geometry.Point3d.Origin, 1.0))",
        },
    )
    assert py_out.ok is True
    assert "Created NURBS torso" in py_out.summary
    assert fake.calls[1][0] == "run_python"
    assert "__rhino_doc__" in fake.calls[1][1]["script"]


def test_rhino_export_usm_and_unavailable_graceful(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeRhinoBridge(
        {"run_csharp": {"ok": True, "text": "Exported", "data": {"node_count": 4, "member_count": 3}}}
    )
    monkeypatch.setattr(rhino_bridge, "get_rhino_bridge", lambda: fake)
    import structai.runners.rhino_bridge as runner_rhino

    monkeypatch.setattr(runner_rhino, "stage_rhino_assemblies", lambda: tmp_path / "staged")
    monkeypatch.setattr(
        runner_rhino,
        "build_export_csharp_script",
        lambda out, **_kw: f"// export to {out}",
    )

    out_usm = tmp_path / "panda.usm"
    out_usm.write_text("{}", encoding="utf-8")

    # Verify build_export_csharp_script preserves explicit unit_scale_to_meters override
    fake_stage = tmp_path / "staged"
    fake_stage.mkdir(exist_ok=True)
    for dll in ("StructAI.Core.dll", "StructAI.Rhino.dll"):
        (fake_stage / dll).write_bytes(b"")
    # Also test real script builder directly before monkeypatch
    monkeypatch.undo()
    cs_with_scale = runner_rhino.build_export_csharp_script(
        out_usm,
        tolerance_m=0.01,
        unit_scale_to_meters=1.0,
        staged_bin_dir=fake_stage,
    )
    assert "ExplicitUnitScaleToMeters" in cs_with_scale
    assert "(double?)1" in cs_with_scale

    # Restore monkeypatches for Copilot registry test
    monkeypatch.setattr(rhino_bridge, "get_rhino_bridge", lambda: fake)
    monkeypatch.setattr(runner_rhino, "stage_rhino_assemblies", lambda: tmp_path / "staged")
    monkeypatch.setattr(
        runner_rhino,
        "build_export_csharp_script",
        lambda out, **_kw: f"// export to {out}",
    )

    reg = build_default_registry()
    host = _FakeHost()
    res = reg.execute("rhino_export_usm", host, {"output_usm_path": str(out_usm)})
    assert res.ok is True
    assert host.loaded_usm_paths == [out_usm]
    assert fake.calls[0][0] == "run_csharp"

    # Unavailable Rhino MCP returns clean ok=False outcome
    class _DownBridge:
        def call_tool(self, *_args: Any, **_kwargs: Any) -> dict[str, Any]:
            raise RhinoBridgeError("Rhino 9 MCP unavailable")

    monkeypatch.setattr(rhino_bridge, "get_rhino_bridge", lambda: _DownBridge())
    fail_out = reg.execute("rhino_get_context", host, {})
    assert fail_out.ok is False
    assert "Rhino 9 MCP unavailable" in fail_out.summary


def test_rhino_mcp_bridge_real_stdio_transport_without_job_lock(tmp_path: Path) -> None:
    stub_py = tmp_path / "stub_rhino_mcp.py"
    stub_py.write_text(
        """
import json, sys
while True:
    line = sys.stdin.readline()
    if not line:
        break
    line = line.strip()
    if not line:
        continue
    req = json.loads(line)
    rid = req.get("id")
    method = req.get("method")
    if method == "initialize":
        resp = {
            "jsonrpc": "2.0",
            "id": rid,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "stub-rhino", "version": "1.0"},
            },
        }
        sys.stdout.write(json.dumps(resp) + "\\n")
        sys.stdout.flush()
    elif method == "tools/call":
        name = (req.get("params") or {}).get("name", "")
        resp = {
            "jsonrpc": "2.0",
            "id": rid,
            "result": {
                "content": [{"type": "text", "text": json.dumps({"tool": name, "slots": ["default"]})}],
                "isError": False,
            },
        }
        sys.stdout.write(json.dumps(resp) + "\\n")
        sys.stdout.flush()
    elif method == "tools/list":
        resp = {"jsonrpc": "2.0", "id": rid, "result": {"tools": []}}
        sys.stdout.write(json.dumps(resp) + "\\n")
        sys.stdout.flush()
""",
        encoding="utf-8",
    )

    bridge = RhinoMcpBridge(server_spec=(sys.executable, ["-u", str(stub_py)], {}))
    try:
        res = bridge.call_tool("list_slots", {}, timeout_s=15.0)
        assert res["ok"] is True
        assert res["data"]["tool"] == "list_slots"
        assert res["data"]["slots"] == ["default"]
    finally:
        bridge.close()
