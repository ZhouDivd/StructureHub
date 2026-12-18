"""Unit tests for ModelEditSession extensions, IPC reload_model, USM sandbox, and Copilot tools."""

from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from structai.usm import (
    DisplacementResult,
    LineLoad,
    LoadPattern,
    Loads,
    Member,
    MemberForceResult,
    Meta,
    ModalResult,
    Node,
    ReactionResult,
    StoryDriftResult,
    UsmModel,
    UsmResults,
    compute_csi_axes,
    gb_steel,
    parse_section,
    save_usm,
    validate_usm,
)
from structai.viewer.copilot.sandbox import SandboxViolationError, run_usm_script, validate_script_ast
from structai.viewer.copilot.tools import ToolRegistry, build_default_registry
from structai.viewer.editor import ModelEditSession
from structai.viewer.ipc_actions import IpcActionsMixin


def _make_frame_model(*, with_results: bool = True) -> UsmModel:
    mat = gb_steel("Q355")
    sec_col = parse_section("H400x200x8x12", mat.id).model_copy(update={"id": "COL_H400"})
    sec_beam = parse_section("H350x175x7x11", mat.id).model_copy(update={"id": "BM_H350"})
    nodes = [
        Node(id="N1", xyz=(0.0, 0.0, 0.0), restraint=(True, True, True, True, True, True)),
        Node(id="N2", xyz=(6.0, 0.0, 0.0), restraint=(True, True, True, True, True, True)),
        Node(id="N3", xyz=(0.0, 0.0, 3.6)),
        Node(id="N4", xyz=(6.0, 0.0, 3.6)),
    ]
    members = [
        Member(
            id="C1",
            i_node="N1",
            j_node="N3",
            section_id="COL_H400",
            role="column",
            local_axes=compute_csi_axes((0.0, 0.0, 0.0), (0.0, 0.0, 3.6)),
            group="Story1",
        ),
        Member(
            id="C2",
            i_node="N2",
            j_node="N4",
            section_id="COL_H400",
            role="column",
            local_axes=compute_csi_axes((6.0, 0.0, 0.0), (6.0, 0.0, 3.6)),
            group="Story1",
        ),
        Member(
            id="B1",
            i_node="N3",
            j_node="N4",
            section_id="BM_H350",
            role="beam",
            local_axes=compute_csi_axes((0.0, 0.0, 3.6), (6.0, 0.0, 3.6)),
            group="Story1",
        ),
    ]
    results = None
    if with_results:
        results = UsmResults(
            modal=[ModalResult(mode=1, period_s=0.45, frequency_hz=2.22)],
            base_reactions={"DEAD": ReactionResult(fx=0.0, fy=0.0, fz=120.0, mx=0.0, my=0.0, mz=0.0)},
            story_drifts={"WIND_X": [StoryDriftResult(story="Story1", direction="X", drift=0.001, z=3.6)]},
            node_displacements={
                "WIND_X": {
                    "N3": DisplacementResult(u1=0.012, u2=0.0, u3=-0.001, r1=0.0, r2=0.0, r3=0.0),
                    "N4": DisplacementResult(u1=0.015, u2=0.0, u3=-0.002, r1=0.0, r2=0.0, r3=0.0),
                }
            },
            member_forces={
                "WIND_X": {
                    "C1": MemberForceResult(
                        stations=[0.0, 1.8, 3.6],
                        p=[-180.0, -175.0, -170.0],
                        v2=[30.0, 30.0, 30.0],
                        v3=[0.0, 0.0, 0.0],
                        t=[0.0, 0.0, 0.0],
                        m2=[0.0, 0.0, 0.0],
                        m3=[55.0, 0.0, -55.0],
                    ),
                    "C2": MemberForceResult(
                        stations=[0.0, 1.8, 3.6],
                        p=[-190.0, -185.0, -180.0],
                        v2=[35.0, 35.0, 35.0],
                        v3=[0.0, 0.0, 0.0],
                        t=[0.0, 0.0, 0.0],
                        m2=[0.0, 0.0, 0.0],
                        m3=[60.0, 0.0, -60.0],
                    ),
                    "B1": MemberForceResult(
                        stations=[0.0, 3.0, 6.0],
                        p=[-10.0, -10.0, -10.0],
                        v2=[40.0, 0.0, -40.0],
                        v3=[0.0, 0.0, 0.0],
                        t=[0.0, 0.0, 0.0],
                        m2=[0.0, 0.0, 0.0],
                        m3=[-120.0, 90.0, -120.0],
                    ),
                }
            },
        )
    return UsmModel(
        meta=Meta(project="CopilotTestFrame"),
        materials=[mat],
        sections=[sec_col, sec_beam],
        nodes=nodes,
        members=members,
        load_patterns=[LoadPattern(id="DEAD", type="dead", self_weight_factor=1.0)],
        loads=Loads(
            line=[LineLoad(member_id="B1", pattern="DEAD", direction="global_z", val_i=-10.0, val_j=-10.0)]
        ),
        results=results,
    )


class _FakeCopilotHost:
    def __init__(self, model: UsmModel | None, *, selection: list[tuple[str, str]] | None = None) -> None:
        self.session: ModelEditSession | None = ModelEditSession(model) if model is not None else None
        self.model_path: Path | None = Path("C:/Temp/fake_model.usm")
        self.selection: list[tuple[str, str]] = list(selection or [])
        self.display_state: dict[str, Any] = {"mode": "model", "case_name": "WIND_X"}
        self.last_report: Any | None = None
        self.focus_calls: list[dict[str, Any]] = []
        self.edited_notifications: list[tuple[str, bool]] = []
        self.etabs_calls: int = 0
        self.report_calls: list[str | None] = []

    def get_model(self) -> UsmModel | None:
        return self.session.model if self.session is not None else None

    def get_model_path(self) -> Path | None:
        return self.model_path

    def get_edit_session(self) -> ModelEditSession | None:
        return self.session

    def get_selection(self) -> list[tuple[str, str]]:
        return list(self.selection)

    def get_display_state(self) -> dict[str, Any]:
        return dict(self.display_state)

    def get_last_code_report(self) -> Any | None:
        return self.last_report

    def set_last_code_report(self, report: Any) -> None:
        self.last_report = report

    def apply_viewport_focus(
        self,
        *,
        mode: str | None = None,
        case_name: str | None = None,
        component: str | None = None,
        member_ids: list[str] | None = None,
        node_ids: list[str] | None = None,
        isolate: bool = False,
    ) -> None:
        self.focus_calls.append(
            {
                "mode": mode,
                "case_name": case_name,
                "component": component,
                "member_ids": member_ids,
                "node_ids": node_ids,
                "isolate": isolate,
            }
        )

    def notify_model_edited(self, label: str, *, full_rebuild: bool = False) -> None:
        self.edited_notifications.append((label, full_rebuild))

    def trigger_etabs_solve(self) -> str:
        self.etabs_calls += 1
        return "ETABS solve completed."

    def trigger_report_build(self, output_dir: str | None = None) -> str:
        self.report_calls.append(output_dir)
        return str(Path(output_dir or "output") / "calc_report.docx")


# ----------------------------------------------------------------------
# 1. ModelEditSession: line loads & replace_model
# ----------------------------------------------------------------------
def test_editor_line_load_add_replace_clear_and_undo_redo() -> None:
    session = ModelEditSession(_make_frame_model(with_results=False))
    assert len(session.model.loads.line) == 1

    # Single float / 1-element normalization + auto-creating LoadPattern
    total = session.add_line_load("B1", "LIVE", values=[-15.0], direction="global_z")
    assert total == 2
    assert any(lp.id == "LIVE" and lp.type == "live" for lp in session.model.load_patterns)
    added = session.model.loads.line[-1]
    assert added.val_i == pytest.approx(-15.0)
    assert added.val_j == pytest.approx(-15.0)

    # Undo rolls back both the line load and the newly created LIVE pattern
    assert session.undo() is True
    assert len(session.model.loads.line) == 1
    assert not any(lp.id == "LIVE" for lp in session.model.load_patterns)

    assert session.redo() is True
    assert len(session.model.loads.line) == 2
    assert any(lp.id == "LIVE" for lp in session.model.load_patterns)

    # Replace existing DEAD line load on B1 with trapezoidal load
    session.add_line_load(
        "B1",
        "DEAD",
        values=(-5.0, -25.0),
        start_ratio=0.1,
        end_ratio=0.9,
        replace_existing=True,
    )
    dead_b1 = [ll for ll in session.model.loads.line if ll.member_id == "B1" and ll.pattern == "DEAD"]
    assert len(dead_b1) == 1
    assert (dead_b1[0].val_i, dead_b1[0].val_j) == pytest.approx((-5.0, -25.0))
    assert (dead_b1[0].dist_i, dead_b1[0].dist_j) == pytest.approx((0.1, 0.9))

    # Clear member loads and undo back
    cleared = session.clear_member_loads("B1", "DEAD")
    assert cleared == 1
    assert not any(ll.member_id == "B1" and ll.pattern == "DEAD" for ll in session.model.loads.line)
    assert session.undo() is True
    assert any(ll.member_id == "B1" and ll.pattern == "DEAD" for ll in session.model.loads.line)


def test_editor_replace_model_preserves_reference_and_undoes_cleanly() -> None:
    orig = _make_frame_model(with_results=True)
    session = ModelEditSession(orig)
    model_ref = session.model
    assert model_ref.results is not None

    replacement = UsmModel(
        meta=Meta(project="ReplacedTruss"),
        materials=[gb_steel("Q235")],
        sections=[parse_section("PIPE100x5", "Q235").model_copy(update={"id": "P100"})],
        nodes=[
            Node(id="TN1", xyz=(0.0, 0.0, 0.0), restraint=(True, True, True, False, False, False)),
            Node(id="TN2", xyz=(4.0, 0.0, 0.0), restraint=(False, True, True, False, False, False)),
        ],
        members=[
            Member(
                id="TM1",
                i_node="TN1",
                j_node="TN2",
                section_id="P100",
                role="truss",
                local_axes=compute_csi_axes((0.0, 0.0, 0.0), (4.0, 0.0, 0.0)),
            )
        ],
        results=None,
    )

    session.replace_model(replacement, label="Swap to truss")
    assert session.model is model_ref
    assert session.model.meta.project == "ReplacedTruss"
    assert [m.id for m in session.model.members] == ["TM1"]
    assert session.model.results is None

    # Subsequent edit on new model followed by 2 undos restores old model & results completely
    session.assign_member_role(["TM1"], "brace")
    assert session.model.members[0].role == "brace"

    assert session.undo() is True
    assert session.model.members[0].role == "truss"

    assert session.undo() is True
    assert session.model is model_ref
    assert session.model.meta.project == "CopilotTestFrame"
    assert [m.id for m in session.model.members] == ["C1", "C2", "B1"]
    assert session.model.results is not None
    assert session.model.results.modal[0].period_s == pytest.approx(0.45)

    assert session.redo() is True
    assert session.model is model_ref
    assert session.model.meta.project == "ReplacedTruss"
    assert session.model.results is None


# ----------------------------------------------------------------------
# 2. IPC reload_model
# ----------------------------------------------------------------------
def test_ipc_actions_reload_model_preserves_camera(tmp_path: Path) -> None:
    class _DummyPlotter:
        def __init__(self, cam: Any) -> None:
            self.camera_position = cam

    class _DummyViewer(IpcActionsMixin):
        def __init__(self) -> None:
            self.plotter = _DummyPlotter(cam=("pos0", "foc0", "up0"))
            self.calls: list[tuple[UsmModel, str, bool]] = []

        def load_model(
            self, model: UsmModel, path: str | Path | None = None, *, reset_filter: bool = True
        ) -> None:
            self.calls.append((model, str(path), reset_filter))
            self.plotter.camera_position = ("reset_pos", "reset_foc", "reset_up")

    usm_file = tmp_path / "reloaded.usm"
    save_usm(_make_frame_model(with_results=False), usm_file)

    viewer = _DummyViewer()
    viewer._apply_ipc_command(
        SimpleNamespace(
            action="reload_model",
            payload={"usm_path": str(usm_file)},
        )
    )
    assert len(viewer.calls) == 1
    loaded_model, loaded_path, reset_flt = viewer.calls[0]
    assert loaded_model.meta.project == "CopilotTestFrame"
    assert loaded_path == str(usm_file)
    assert reset_flt is False
    assert viewer.plotter.camera_position == ("pos0", "foc0", "up0")

    viewer._apply_ipc_command(
        SimpleNamespace(
            action="reload_model",
            payload={"usm_path": str(usm_file), "preserve_camera": False, "reset_filter": True},
        )
    )
    assert len(viewer.calls) == 2
    assert viewer.calls[1][2] is True
    assert viewer.plotter.camera_position == ("reset_pos", "reset_foc", "reset_up")


# ----------------------------------------------------------------------
# 3. Sandboxed USM script runner
# ----------------------------------------------------------------------
@pytest.mark.parametrize(
    "bad_code",
    [
        "import os\nx = os.getcwd()",
        "from sys import exit\nexit(0)",
        "from structai.runners import etabs_runner",
        "from structai import mcp_server",
        "f = open('secret.txt', 'w')",
        "eval('1 + 1')",
        "x = ().__class__.__bases__[0].__subclasses__()",
        "x = __builtins__",
    ],
)
def test_sandbox_rejects_unsafe_code(bad_code: str) -> None:
    with pytest.raises(SandboxViolationError):
        validate_script_ast(bad_code)
    with pytest.raises(SandboxViolationError):
        run_usm_script(bad_code)


def test_sandbox_executes_parametric_two_bay_truss_script() -> None:
    script = """
import math
from structai.usm import validate_usm

mat = gb_steel("Q355")
sec_chord = parse_section("H200x200x8x12", mat.id)
sec_web = parse_section("PIPE89x4", mat.id)

bay = 4.0
h = 2.0
nodes = []
for i in range(3):
    x = i * bay
    rest = (True, True, True, False, False, False) if i == 0 else (
        (False, True, True, False, False, False) if i == 2 else (False, False, False, False, False, False)
    )
    nodes.append(Node(id=f"B{i}", xyz=(x, 0.0, 0.0), restraint=rest))
for i in range(2):
    nodes.append(Node(id=f"T{i}", xyz=((i + 0.5) * bay, 0.0, h)))

members = []
def add_mem(mid, ni, nj, sec_id):
    p1 = next(n.xyz for n in nodes if n.id == ni)
    p2 = next(n.xyz for n in nodes if n.id == nj)
    members.append(Member(
        id=mid,
        i_node=ni,
        j_node=nj,
        section_id=sec_id,
        role="truss",
        local_axes=compute_csi_axes(p1, p2),
    ))

add_mem("BC0", "B0", "B1", sec_chord.id)
add_mem("BC1", "B1", "B2", sec_chord.id)
add_mem("TC0", "T0", "T1", sec_chord.id)
add_mem("W0", "B0", "T0", sec_web.id)
add_mem("W1", "T0", "B1", sec_web.id)
add_mem("W2", "B1", "T1", sec_web.id)
add_mem("W3", "T1", "B2", sec_web.id)

diag_len = math.hypot(0.5 * bay, h)
print(f"Built 2-bay truss with diag_len={diag_len:.3f} m")

result_model = UsmModel(
    meta=ProjectMeta(project="TwoBayTruss"),
    materials=[mat],
    sections=[sec_chord, sec_web],
    nodes=nodes,
    members=members,
    load_patterns=[LoadPattern(id="DEAD", type="dead", self_weight_factor=1.0)],
    loads=LoadsContainer(
        point=[PointLoad(node_id="T0", pattern="DEAD", forces=(0.0, 0.0, -25.0, 0.0, 0.0, 0.0))]
    ),
)
assert validate_usm(result_model) == []
"""
    res = run_usm_script(script)
    assert res.model.meta.project == "TwoBayTruss"
    assert res.summary["nodes"] == 5
    assert res.summary["members"] == 7
    assert "diag_len=2.828 m" in res.stdout
    assert validate_usm(res.model) == []


# ----------------------------------------------------------------------
# 4. Copilot 16 allow-listed tools
# ----------------------------------------------------------------------
def test_tools_module_has_zero_pyside6_imports() -> None:
    copilot_dir = Path(__file__).resolve().parents[2] / "src" / "structai" / "viewer" / "copilot"
    for tools_path in sorted(copilot_dir.glob("tools*.py")):
        tree = ast.parse(tools_path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                assert all(not alias.name.startswith("PySide6") for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                assert not (node.module or "").startswith("PySide6")


def test_registry_contains_16_tools_and_openai_schemas() -> None:
    reg: ToolRegistry = build_default_registry()
    specs = reg.list_specs()
    assert len(specs) == 47
    names = {s.name for s in specs}
    assert names == {
        "get_model_summary",
        "query_members",
        "query_results",
        "focus_viewport",
        "select_and_filter_objects",
        "set_story_view_filter",
        "validate_usm",
        "run_gb_code_check",
        "edit_member_section",
        "edit_member_releases",
        "edit_member_role",
        "edit_node_restraint",
        "edit_point_loads",
        "edit_line_loads",
        "edit_area_loads",
        "delete_members",
        "run_modeling_script",
        "run_etabs_analysis",
        "build_calculation_report",
        "rhino_get_context",
        "rhino_run_python",
        "rhino_export_usm",
        "underlay_list_layers",
        "underlay_query_entities",
        "underlay_detect_grids",
        "underlay_detect_columns_walls",
        "layout2d_apply_detected_candidates",
        "layout2d_draw_elements",
        "layout2d_infill_secondary_beams",
        "create_story",
        "copy_story",
        "assemble_stories",
        "yjk_status",
        "yjk_export_ydb",
        "yjk_import_ydb",
        "yjk_run_and_pull",
        "yjk_read_results",
        "abaqus_node_handoff",
        "abaqus_node_run",
        "web_search",
        "web_fetch",
        "export_digital_asset",
        "export_walkthrough_html",
        "import_scene_asset",
        "manage_scene_assets",
        "generate_surrounding_scene",
        "add_scene_elements",
    }
    openai_tools = reg.to_openai_tools()
    assert len(openai_tools) == 47
    assert all(t["type"] == "function" and "name" in t["function"] for t in openai_tools)


def test_copilot_read_tools() -> None:
    reg = build_default_registry()
    host = _FakeCopilotHost(_make_frame_model(with_results=True))

    res_summary = reg.execute("get_model_summary", host, {})
    assert res_summary.ok is True
    assert res_summary.data["counts"]["members"] == 3
    assert res_summary.data["has_results"] is True

    res_query = reg.execute("query_members", host, {"role": "column"})
    assert res_query.ok is True
    assert res_query.data["total_matched"] == 2
    assert res_query.action_chips[0]["type"] == "focus_members"
    assert set(res_query.action_chips[0]["member_ids"]) == {"C1", "C2"}

    res_results = reg.execute("query_results", host, {"kind": "all", "top_k": 2})
    assert res_results.ok is True
    assert res_results.data["modal"][0]["period_s"] == pytest.approx(0.45)
    assert res_results.data["deflection"][0]["node_id"] == "N4"
    assert res_results.data["forces"][0]["member_id"] == "B1"

    res_val = reg.execute("validate_usm", host, {})
    assert res_val.ok is True
    assert res_val.data["valid"] is True

    res_code = reg.execute("run_gb_code_check", host, {"seismic_grade": 3})
    assert res_code.ok is True
    assert host.get_last_code_report() is not None
    assert res_code.data["counts"]["steel_total"] == 3
    assert any(chip["label"] == "高亮超限/最不利构件" for chip in res_code.action_chips)

    res_focus = reg.execute(
        "focus_viewport", host, {"mode": "deformed", "member_ids": ["B1"], "isolate": True}
    )
    assert res_focus.ok is True
    assert host.focus_calls[-1]["member_ids"] == ["B1"]


def test_copilot_edit_and_heavy_tools() -> None:
    reg = build_default_registry()
    host = _FakeCopilotHost(_make_frame_model(with_results=True), selection=[("member", "B1")])
    assert host.session is not None

    # 1. edit_member_section using implicit selection
    out_sec = reg.execute("edit_member_section", host, {"section_id": "H500x250x10x16"})
    assert out_sec.ok is True and out_sec.undoable is True
    assert next(m for m in host.session.model.members if m.id == "B1").section_id == "H500x250x10x16"

    # 2. edit_member_releases
    out_rel = reg.execute("edit_member_releases", host, {"member_ids": ["B1"], "preset": "PIN_PIN"})
    assert out_rel.ok is True and out_rel.undoable is True
    assert next(m for m in host.session.model.members if m.id == "B1").releases_i[4] is True

    # 3. edit_member_role
    out_role = reg.execute("edit_member_role", host, {"member_ids": ["C1"], "role": "brace"})
    assert out_role.ok is True and out_role.undoable is True
    assert next(m for m in host.session.model.members if m.id == "C1").role == "brace"

    # 4. edit_node_restraint
    out_rest = reg.execute("edit_node_restraint", host, {"node_ids": ["N1"], "preset": "PINNED"})
    assert out_rest.ok is True and out_rest.undoable is True
    assert next(n for n in host.session.model.nodes if n.id == "N1").restraint == (
        True,
        True,
        True,
        False,
        False,
        False,
    )

    # 5. edit_point_loads
    out_pl = reg.execute(
        "edit_point_loads",
        host,
        {"node_ids": ["N3"], "pattern": "LIVE", "forces": [0.0, 0.0, -30.0], "action": "add"},
    )
    assert out_pl.ok is True and out_pl.undoable is True
    assert any(pl.node_id == "N3" and pl.pattern == "LIVE" for pl in host.session.model.loads.point)

    # 6. edit_line_loads (add, replace, clear)
    out_ll = reg.execute(
        "edit_line_loads",
        host,
        {"member_ids": ["B1"], "pattern": "LIVE", "values": -18.0, "action": "add"},
    )
    assert out_ll.ok is True and out_ll.undoable is True
    assert any(ll.member_id == "B1" and ll.pattern == "LIVE" for ll in host.session.model.loads.line)

    out_ll_clr = reg.execute(
        "edit_line_loads",
        host,
        {"member_ids": ["B1"], "pattern": "LIVE", "action": "clear"},
    )
    assert out_ll_clr.ok is True and out_ll_clr.undoable is True
    assert not any(ll.member_id == "B1" and ll.pattern == "LIVE" for ll in host.session.model.loads.line)

    # 7. delete_members
    out_del = reg.execute("delete_members", host, {"member_ids": ["C2"]})
    assert out_del.ok is True and out_del.undoable is True
    assert len(host.session.model.members) == 2

    # 8. run_modeling_script (heavy, undoable!)
    script = """
model.meta.project = "ScriptedFrame"
result_model = model
"""
    out_script = reg.execute("run_modeling_script", host, {"code": script, "description": "Rename project"})
    assert out_script.ok is True and out_script.undoable is True
    assert host.session.model.meta.project == "ScriptedFrame"
    assert host.edited_notifications[-1] == ("Rename project", True)

    assert host.session.undo() is True
    assert host.session.model.meta.project == "CopilotTestFrame"

    # 9. run_etabs_analysis & build_calculation_report
    out_etabs = reg.execute("run_etabs_analysis", host, {})
    assert out_etabs.ok is True and out_etabs.undoable is False
    assert host.etabs_calls == 1

    out_rep = reg.execute("build_calculation_report", host, {"output_dir": "out_rep"})
    assert out_rep.ok is True and out_rep.undoable is False
    assert host.report_calls == ["out_rep"]


def test_copilot_selection_filter_story_and_area_loads() -> None:
    from structai.usm import Area

    reg = build_default_registry()
    base = _make_frame_model(with_results=False)
    nodes = list(base.nodes) + [
        Node(id="N5", xyz=(0.0, 6.0, 3.6)),
        Node(id="N6", xyz=(6.0, 6.0, 3.6)),
    ]
    mat_id = base.materials[0].id
    areas = [
        Area(
            id="S1",
            type="slab",
            node_ids=["N3", "N4", "N6", "N5"],
            section_id="SLAB120",
            material_id=mat_id,
            thickness=0.12,
        ),
        Area(
            id="W1",
            type="wall",
            node_ids=["N1", "N2", "N4", "N3"],
            section_id="WALL250",
            material_id=mat_id,
            thickness=0.25,
        ),
    ]
    model = base.model_copy(update={"nodes": nodes, "areas": areas})
    mixed_sel = [("member", "C1"), ("member", "B1"), ("area", "S1"), ("node", "N3")]
    host = _FakeCopilotHost(model, selection=mixed_sel)

    class _InteractiveFakeHost(_FakeCopilotHost):
        def __init__(self, m: UsmModel, selection: list[tuple[str, str]]) -> None:
            super().__init__(m, selection=selection)
            self.view_filters: list[dict[str, Any]] = []

        def select_objects(
            self,
            *,
            member_ids: list[str] | None = None,
            area_ids: list[str] | None = None,
            node_ids: list[str] | None = None,
            append: bool = False,
        ) -> list[tuple[str, str]]:
            items = (
                [("member", m) for m in (member_ids or [])]
                + [("area", a) for a in (area_ids or [])]
                + [("node", n) for n in (node_ids or [])]
            )
            self.selection = list(self.selection) + items if append else items
            return self.selection

        def set_view_filter(self, **kwargs: Any) -> dict[str, Any]:
            self.view_filters.append(kwargs)
            return kwargs

    ihost = _InteractiveFakeHost(model, mixed_sel)

    # 1. Mixed selection -> edit_area_loads auto-filters slab area S1
    out_al = reg.execute(
        "edit_area_loads",
        ihost,
        {"pattern": "LIVE", "value": 2.5, "action": "add"},
    )
    assert out_al.ok is True and out_al.undoable is True
    assert out_al.data["area_ids"] == ["S1"]
    assert any(al.area_id == "S1" and al.value == pytest.approx(2.5) for al in ihost.session.model.loads.area)

    # 2. select_and_filter_objects filters mixed selection down to slabs
    out_sel = reg.execute(
        "select_and_filter_objects",
        ihost,
        {"within_selection": True, "roles": ["slab"]},
    )
    assert out_sel.ok is True
    assert out_sel.data["area_count"] == 1
    assert ihost.get_selection() == [("area", "S1")]

    # 3. edit_area_loads by story & apply_to_all
    out_story_al = reg.execute(
        "edit_area_loads",
        ihost,
        {"story": "Story1", "area_type": "slab", "pattern": "DEAD", "value": 1.8, "action": "add"},
    )
    assert out_story_al.ok is True
    assert out_story_al.data["area_ids"] == ["S1"]

    # 4. set_story_view_filter
    out_view = reg.execute(
        "set_story_view_filter",
        ihost,
        {"plan_story": "Story1", "roles": ["slab", "beam"]},
    )
    assert out_view.ok is True
    assert ihost.view_filters[-1]["plan_story"] == "Story1"
    assert host.get_model() is not None
