"""Unit and stdio JSON-RPC tests for the ``structai-mcp`` FastMCP orchestration server."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

import structai.mcp_server as mcp_pkg
import structai.mcp_server.server as server_mod
from structai.abaqus.handoff import extract_joint_handoff, save_handoff_spec
from structai.abaqus.jgj7 import compare_abaqus_vs_jgj7
from structai.abaqus.odb_export import AbaqusResultSummary, write_ascii_vtu
from structai.abaqus.runner import AbaqusRunResult
from structai.mcp_server.state import McpSessionState
from structai.runners.etabs_cli import EquilibriumSummary, EtabsRunSummary
from structai.usm import (
    Combination,
    DisplacementResult,
    LoadPattern,
    Loads,
    Material,
    Member,
    MemberForceResult,
    Meta,
    ModalResult,
    Node,
    PointLoad,
    ReactionResult,
    Section,
    StoryDriftResult,
    UsmModel,
    UsmResults,
    compute_csi_axes,
    save_usm,
)
from structai.viewer.ipc import ViewerIpcBridge
from structai.viewer.state import PickEvent

EXPECTED_TOOLS = [
    "project_status",
    "rhino_export_usm",
    "usm_validate",
    "etabs_push",
    "etabs_run_and_pull",
    "viewer_open",
    "viewer_render",
    "viewer_get_pick",
    "node_handoff",
    "abaqus_node_run",
    "code_check",
    "build_report",
]


def _build_synthetic_truss_usm(project: str = "McpSyntheticTruss") -> UsmModel:
    """Build a valid 5-member space-truss USM model with exact nodal equilibrium."""
    p_c = (2.0, 3.0, 4.0)
    nodes = [
        Node(id="N_C", xyz=p_c),
        Node(id="N1", xyz=(5.0, 3.0, 4.0), restraint=(True, True, True, False, False, False)),
        Node(id="N2", xyz=(-1.0, 3.0, 4.0), restraint=(True, True, True, False, False, False)),
        Node(id="N3", xyz=(2.0, 6.0, 4.0), restraint=(True, True, True, False, False, False)),
        Node(id="N4", xyz=(4.0, 5.0, 6.0), restraint=(True, True, True, False, False, False)),
        Node(id="N5", xyz=(0.0, 1.0, 7.0), restraint=(True, True, True, False, False, False)),
    ]
    node_xyz = {n.id: n.xyz for n in nodes}
    member_specs = [
        ("M1", "N_C", "N1", 120.0),
        ("M2", "N2", "N_C", -80.0),
        ("M3", "N_C", "N3", 50.0),
        ("M4", "N_C", "N4", -150.0),
        ("M5", "N5", "N_C", 90.0),
    ]

    members: list[Member] = []
    mf_uls: dict[str, MemberForceResult] = {}
    sum_f_on_joint_kn = np.zeros(3, dtype=np.float64)

    for mid, ni, nj, p_kn in member_specs:
        pi = np.asarray(node_xyz[ni], dtype=np.float64)
        pj = np.asarray(node_xyz[nj], dtype=np.float64)
        axes = compute_csi_axes(tuple(pi), tuple(pj))
        members.append(
            Member(
                id=mid,
                i_node=ni,
                j_node=nj,
                section_id="PIPE_89x6",
                role="truss",
                local_axes=axes,
            )
        )
        length = float(np.linalg.norm(pj - pi))
        mf_uls[mid] = MemberForceResult(
            stations=[0.0, length],
            p=[p_kn, p_kn],
            v2=[0.0, 0.0],
            v3=[0.0, 0.0],
            t=[0.0, 0.0],
            m2=[0.0, 0.0],
            m3=[0.0, 0.0],
        )
        e1 = np.asarray(axes.e1, dtype=np.float64)
        dir_out = e1 if ni == "N_C" else -e1
        sum_f_on_joint_kn += p_kn * dir_out

    f_ext_kn = -sum_f_on_joint_kn
    f_dead_kn = 0.5 * f_ext_kn / 1.3
    f_live_kn = 0.5 * f_ext_kn / 1.5

    disps_uls = {
        "N_C": DisplacementResult(u1=0.002, u2=-0.001, u3=-0.008, r1=0.0, r2=0.0, r3=0.0),
        "N1": DisplacementResult(u1=0.0, u2=0.0, u3=0.0, r1=0.0, r2=0.0, r3=0.0),
        "N2": DisplacementResult(u1=0.0, u2=0.0, u3=0.0, r1=0.0, r2=0.0, r3=0.0),
        "N3": DisplacementResult(u1=0.0, u2=0.0, u3=0.0, r1=0.0, r2=0.0, r3=0.0),
        "N4": DisplacementResult(u1=0.0, u2=0.0, u3=0.0, r1=0.0, r2=0.0, r3=0.0),
        "N5": DisplacementResult(u1=0.0, u2=0.0, u3=0.0, r1=0.0, r2=0.0, r3=0.0),
    }

    return UsmModel(
        meta=Meta(project=project, source="pytest", units="kN_m_C"),
        materials=[
            Material(
                id="Q355",
                type="steel",
                grade="Q355B",
                e=2.06e8,
                nu=0.3,
                density=78.5,
                fy=355000.0,
            )
        ],
        sections=[
            Section(
                id="PIPE_89x6",
                shape="pipe",
                dims={"od": 0.089, "tw": 0.006},
                material_id="Q355",
            )
        ],
        nodes=nodes,
        members=members,
        load_patterns=[
            LoadPattern(id="DEAD", type="dead", self_weight_factor=1.0),
            LoadPattern(id="LIVE", type="live", self_weight_factor=0.0),
        ],
        loads=Loads(
            point=[
                PointLoad(
                    node_id="N_C",
                    pattern="DEAD",
                    forces=[float(f_dead_kn[0]), float(f_dead_kn[1]), float(f_dead_kn[2]), 0.0, 0.0, 0.0],
                ),
                PointLoad(
                    node_id="N_C",
                    pattern="LIVE",
                    forces=[float(f_live_kn[0]), float(f_live_kn[1]), float(f_live_kn[2]), 0.0, 0.0, 0.0],
                ),
            ]
        ),
        combinations=[
            Combination(id="ULS_1.3D_1.5L", factors={"DEAD": 1.3, "LIVE": 1.5})
        ],
        results=UsmResults(
            modal=[
                ModalResult(mode=1, period_s=0.42, frequency_hz=2.38),
                ModalResult(mode=2, period_s=0.36, frequency_hz=2.78),
                ModalResult(mode=3, period_s=0.29, frequency_hz=3.45),
            ],
            base_reactions={
                "ULS_1.3D_1.5L": ReactionResult(fx=0.0, fy=0.0, fz=250.0, mx=0.0, my=0.0, mz=0.0)
            },
            node_displacements={"ULS_1.3D_1.5L": disps_uls},
            member_forces={"ULS_1.3D_1.5L": mf_uls},
            story_drifts={
                "ULS_1.3D_1.5L": [
                    StoryDriftResult(story="Roof", direction="X", drift=1.0 / 800.0, z=4.0)
                ]
            },
        ),
    )


def _write_minimal_vtu(vtu_path: Path) -> Path:
    points = [
        (0.0, 0.0, 0.0),
        (100.0, 0.0, 0.0),
        (100.0, 100.0, 0.0),
        (0.0, 100.0, 0.0),
        (0.0, 0.0, 100.0),
        (100.0, 0.0, 100.0),
        (100.0, 100.0, 100.0),
        (0.0, 100.0, 100.0),
    ]
    cells = [[0, 1, 2, 3, 4, 5, 6, 7]]
    cell_types = [12]  # VTK_HEXAHEDRON
    point_data = {
        "U_mm": [(0.0, 0.0, 0.0) if i < 4 else (0.1, 0.0, -0.25) for i in range(8)],
        "U_mag_mm": [0.0 if i < 4 else 0.27 for i in range(8)],
        "Mises_MPa": [110.0 + 15.0 * i for i in range(8)],
    }
    cell_data = {"Mises_MPa": [215.0], "PEEQ": [0.0002]}
    return write_ascii_vtu(
        vtu_path,
        points=points,
        cells=cells,
        cell_types=cell_types,
        point_data=point_data,
        cell_data=cell_data,
    )


def test_tool_registration_and_isolated_server() -> None:
    tools = asyncio.run(mcp_pkg.mcp.list_tools())
    names = [t.name for t in tools]
    assert len(names) == 12
    assert names == EXPECTED_TOOLS

    isolated_mcp, isolated_sess = mcp_pkg.create_server(McpSessionState(active_usm_path="custom.json"))
    iso_names = [t.name for t in asyncio.run(isolated_mcp.list_tools())]
    assert iso_names == EXPECTED_TOOLS
    assert isolated_sess.active_usm_path == "custom.json"
    assert mcp_pkg.SESSION.active_usm_path != "custom.json"


def test_project_status_and_usm_validate(tmp_path: Path) -> None:
    status = mcp_pkg.project_status(str(tmp_path))
    assert status["ok"] is True
    assert status["repo_root"] == str(tmp_path.resolve())
    assert "etabs_available" in status
    assert "abaqus_available" in status

    usm_path = tmp_path / "truss_model.json"
    save_usm(_build_synthetic_truss_usm(), usm_path)

    res = mcp_pkg.usm_validate(str(usm_path))
    assert res["ok"] is True
    assert res["project"] == "McpSyntheticTruss"
    assert res["counts"] == {
        "nodes": 6,
        "members": 5,
        "areas": 0,
        "materials": 1,
        "sections": 1,
        "load_patterns": 2,
        "combinations": 1,
    }
    assert res["result_cases"] == ["ULS_1.3D_1.5L"]
    assert res["modal_count"] == 3
    assert mcp_pkg.SESSION.active_usm_path == str(usm_path.resolve())


def test_end_to_end_render_handoff_code_check_and_report(tmp_path: Path) -> None:
    usm_path = tmp_path / "truss.json"
    save_usm(_build_synthetic_truss_usm(), usm_path)

    # 1. viewer_render (snapshot + multiview)
    snap_path = tmp_path / "render_snap.png"
    snap_res = mcp_pkg.viewer_render(
        str(usm_path),
        str(snap_path),
        mode="deformed",
        case_name="ULS_1.3D_1.5L",
        background_color="white",
        title="合成桁架变形图",
    )
    assert snap_res["ok"] is True
    assert snap_path.is_file()
    assert snap_res["size_bytes"] > 1000
    with Image.open(snap_path) as im:
        assert im.size[0] >= 800

    mv_path = tmp_path / "render_mv.png"
    mv_res = mcp_pkg.viewer_render(
        str(usm_path),
        str(mv_path),
        mode="force_diagram",
        component="p",
        multiview=True,
        background_color="white",
    )
    assert mv_res["ok"] is True
    assert mv_path.is_file()
    assert mv_res["size_bytes"] > 1000

    # 2. node_handoff
    spec_path = tmp_path / "custom_handoff.json"
    handoff_res = mcp_pkg.node_handoff(str(usm_path), output_spec_path=str(spec_path))
    assert handoff_res["ok"] is True
    assert handoff_res["node_id"] == "N_C"
    assert handoff_res["joint_type"] == "welded_hollow_sphere"
    assert handoff_res["equilibrium"]["is_balanced"] is True
    assert spec_path.is_file()
    assert mcp_pkg.SESSION.last_handoff_path == str(spec_path.resolve())

    # 3. code_check
    code_json = tmp_path / "code_report.json"
    cc_res = mcp_pkg.code_check(
        str(usm_path),
        structure_system="space_grid",
        seismic_grade=3,
        output_json_path=str(code_json),
    )
    assert cc_res["ok"] is True
    assert cc_res["structure_system"] == "space_grid"
    assert cc_res["overall_status"] in ("PASS", "WARN", "FAIL")
    assert cc_res["counts"]["steel_total"] == 5
    assert code_json.is_file()

    # 4. build_report with JGJ 7 linkage + extra_images_json
    spec = extract_joint_handoff(_build_synthetic_truss_usm(), "N_C", "ULS_1.3D_1.5L")
    abq_sum = AbaqusResultSummary(
        job_name="N_C_ULS",
        step_name="StaticStep",
        frame_index=1,
        converged=True,
        node_count=120,
        element_count=60,
        max_mises_mpa=210.5,
        max_peeq=0.0,
        max_disp_mm=0.35,
        yield_stress_mpa=355.0,
        stress_utilization=210.5 / 355.0,
        element_types=["C3D8R"],
    )
    sum_path = tmp_path / "abq_summary.json"
    sum_path.write_text(abq_sum.model_dump_json(indent=2), encoding="utf-8")

    report_dir = tmp_path / "report_out"
    rep_res = mcp_pkg.build_report(
        str(usm_path),
        str(report_dir),
        basename="truss_book",
        title="空间网架结构计算书",
        abaqus_summary_path=str(sum_path),
        handoff_spec_path=str(spec_path),
        extra_images_json=json.dumps({"ws_snapshot": str(snap_path)}),
        auto_render=True,
        background_color="white",
    )
    assert rep_res["ok"] is True
    assert Path(rep_res["markdown_path"]).is_file()
    assert Path(rep_res["docx_path"]).is_file()
    assert "ws_snapshot" in rep_res["embedded_images"]
    md_text = Path(rep_res["markdown_path"]).read_text(encoding="utf-8")
    assert "JGJ 7" in md_text or spec.node_id in md_text
    assert mcp_pkg.SESSION.last_report_dir == str(report_dir.resolve())
    assert mcp_pkg.SESSION.last_report_docx == rep_res["docx_path"]


def test_rhino_etabs_viewer_open_and_pick_monkeypatched(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # rhino_export_usm
    fake_stage = tmp_path / "staged_rhino"
    fake_stage.mkdir()
    monkeypatch.setattr(server_mod, "stage_rhino_assemblies", lambda stage_root=None: fake_stage)
    monkeypatch.setattr(
        server_mod,
        "build_export_csharp_script",
        lambda out, **kwargs: f"// script for {out} from {kwargs.get('staged_bin_dir')}",
    )
    out_usm = tmp_path / "rhino_out.json"
    rhino_res = mcp_pkg.rhino_export_usm(str(out_usm), project_name="RoofGrid")
    assert rhino_res["ok"] is True
    assert rhino_res["staged_dir"] == str(fake_stage)
    assert "run_csharp" in rhino_res["usage_hint"]
    assert str(out_usm.resolve()) in rhino_res["script"]
    assert mcp_pkg.SESSION.active_usm_path == str(out_usm.resolve())

    # Create a valid USM file for ETABS & Viewer tests
    in_usm = tmp_path / "model_in.json"
    model = _build_synthetic_truss_usm()
    save_usm(model, in_usm)

    calls: list[tuple[str, tuple[object, ...], dict[str, object]]] = []

    class FakeEtabsRunner:
        def push(self, usm_path: Path, edb_path: Path, keep_open: bool = False) -> EtabsRunSummary:
            calls.append(("push", (usm_path, edb_path), {"keep_open": keep_open}))
            return EtabsRunSummary(
                ok=True,
                command="push",
                input_usm=str(usm_path),
                edb=str(edb_path),
            )

        def run(
            self,
            usm_path: Path,
            output_usm_path: Path,
            edb_path: Path | None = None,
            keep_open: bool = False,
            assert_equilibrium: bool = True,
        ) -> tuple[UsmModel, EtabsRunSummary]:
            calls.append(
                (
                    "run",
                    (usm_path, output_usm_path),
                    {
                        "edb_path": edb_path,
                        "keep_open": keep_open,
                        "assert_equilibrium": assert_equilibrium,
                    },
                )
            )
            save_usm(model, output_usm_path)
            return model, EtabsRunSummary(
                ok=True,
                command="run",
                input_usm=str(usm_path),
                output_usm=str(output_usm_path),
                edb=str(edb_path) if edb_path else None,
                equilibrium=EquilibriumSummary(all_passed=True, summary="All passed"),
            )

    monkeypatch.setattr(server_mod, "EtabsCliRunner", FakeEtabsRunner)

    push_res = mcp_pkg.etabs_push(str(in_usm), keep_open=True)
    assert push_res["ok"] is True
    assert push_res["command"] == "push"
    assert str(calls[0][1][1]).endswith("model_in.edb")
    assert calls[0][2]["keep_open"] is True

    run_res = mcp_pkg.etabs_run_and_pull(str(in_usm), assert_equilibrium=True)
    assert run_res["ok"] is True
    expected_out = in_usm.with_name("model_in_results.json")
    assert run_res["output_usm_path"] == str(expected_out.resolve())
    assert mcp_pkg.SESSION.active_usm_path == str(expected_out.resolve())

    # viewer_open
    popen_calls: list[tuple[list[str], dict[str, object]]] = []

    def fake_popen(cmd: list[str], **kwargs: object) -> SimpleNamespace:
        popen_calls.append((cmd, kwargs))
        return SimpleNamespace(pid=43210)

    monkeypatch.setattr(server_mod.subprocess, "Popen", fake_popen)
    open_res = mcp_pkg.viewer_open(str(in_usm), mode="modal", case_name="ULS_1.3D_1.5L")
    assert open_res["ok"] is True
    assert open_res["pid"] == 43210
    assert mcp_pkg.SESSION.viewer_pid == 43210
    cmd_used, popen_kwargs = popen_calls[0]
    assert "-m" in cmd_used and "structai.viewer" in cmd_used
    assert "--ipc" in cmd_used
    assert popen_kwargs["stdin"] is subprocess.DEVNULL
    assert popen_kwargs["stdout"] is subprocess.DEVNULL
    assert popen_kwargs["stderr"] is subprocess.DEVNULL

    # viewer_get_pick: graceful empty -> pick_file -> live ViewerIpcBridge
    mcp_pkg.SESSION.pick_state_path = None
    empty_pick = mcp_pkg.viewer_get_pick()
    assert empty_pick == {"ok": True, "picked": False, "message": "No active pick event."}

    pick_json = tmp_path / "pick.json"
    pick_evt = PickEvent(
        object_type="node",
        object_id="N_C",
        label="Node N_C",
        world_point=(2.0, 3.0, 4.0),
    )
    pick_json.write_text(pick_evt.model_dump_json(indent=2), encoding="utf-8")
    file_pick = mcp_pkg.viewer_get_pick(pick_file=str(pick_json))
    assert file_pick["ok"] is True
    assert file_pick["picked"] is True
    assert file_pick["pick"]["object_id"] == "N_C"

    with ViewerIpcBridge() as bridge:
        bridge.register_handler(lambda cmd: {"status": "alive", "echo": cmd.action})
        ipc_pick = mcp_pkg.viewer_get_pick(ipc_port=bridge.bound_port)
        assert ipc_pick["ok"] is True
        assert ipc_pick["source"] == "ipc"
        assert ipc_pick["ipc_response"]["event"] == "pong"


def test_abaqus_node_run_from_usm_and_spec(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model = _build_synthetic_truss_usm()
    usm_path = tmp_path / "truss_for_abq.json"
    save_usm(model, usm_path)

    class FakeAbaqusRunner:
        def __init__(self, num_cpus: int = 2) -> None:
            self.num_cpus = num_cpus

        def run(self, spec, output_dir: str | Path) -> AbaqusRunResult:
            out_dir = Path(output_dir)
            out_dir.mkdir(parents=True, exist_ok=True)
            vtu_path = _write_minimal_vtu(out_dir / f"{spec.node_id}.vtu")
            handoff_path = save_handoff_spec(spec, out_dir / "handoff_spec.json")
            summary = AbaqusResultSummary(
                job_name=f"{spec.node_id}_{spec.case_name}",
                step_name="Step-1",
                frame_index=1,
                converged=True,
                node_count=8,
                element_count=1,
                max_mises_mpa=215.0,
                max_peeq=0.0002,
                max_disp_mm=0.27,
                yield_stress_mpa=spec.material_fy_mpa,
                stress_utilization=215.0 / spec.material_fy_mpa,
                element_types=["C3D8R"],
            )
            summary_path = out_dir / "summary.json"
            summary_path.write_text(summary.model_dump_json(indent=2), encoding="utf-8")
            jgj7 = compare_abaqus_vs_jgj7(spec, summary.model_dump())
            return AbaqusRunResult(
                job_name=summary.job_name,
                joint_type=spec.joint_type,
                node_id=spec.node_id,
                case_name=spec.case_name,
                staging_dir=str(out_dir),
                output_dir=str(out_dir),
                vtu_path=str(vtu_path),
                summary_path=str(summary_path),
                odb_path=str(out_dir / "fake.odb"),
                handoff_path=str(handoff_path),
                summary=summary,
                jgj7_report=jgj7,
                elapsed_s=0.1,
                converged=True,
            )

    monkeypatch.setattr(server_mod, "AbaqusJointRunner", FakeAbaqusRunner)

    out_dir_usm = tmp_path / "abq_from_usm"
    res1 = mcp_pkg.abaqus_node_run(
        str(usm_path),
        str(out_dir_usm),
        num_cpus=4,
        render_comparison=True,
        background_color="white",
    )
    assert res1["ok"] is True
    assert res1["node_id"] == "N_C"
    assert Path(res1["jgj7_report_md_path"]).is_file()
    assert Path(res1["mises_png_path"]).is_file()
    assert Path(res1["comparison_png_path"]).is_file()
    assert mcp_pkg.SESSION.last_vtu_path == res1["vtu_path"]
    assert mcp_pkg.SESSION.last_abaqus_summary_path == res1["summary_path"]

    # Also test passing a JointHandoffSpec JSON directly
    out_dir_spec = tmp_path / "abq_from_spec"
    res2 = mcp_pkg.abaqus_node_run(
        res1["handoff_path"],
        str(out_dir_spec),
        render_comparison=False,
    )
    assert res2["ok"] is True
    assert res2["mises_png_path"] is None
    assert Path(res2["jgj7_report_md_path"]).is_file()


def test_error_handling_never_raises(tmp_path: Path) -> None:
    missing = str(tmp_path / "does_not_exist.json")
    for fn, args in (
        (mcp_pkg.usm_validate, (missing,)),
        (mcp_pkg.etabs_push, (missing,)),
        (mcp_pkg.etabs_run_and_pull, (missing,)),
        (mcp_pkg.viewer_open, (missing,)),
        (mcp_pkg.viewer_render, (missing, str(tmp_path / "out.png"))),
        (mcp_pkg.node_handoff, (missing,)),
        (mcp_pkg.abaqus_node_run, (missing, str(tmp_path / "abq_err"))),
        (mcp_pkg.code_check, (missing,)),
        (mcp_pkg.build_report, (missing, str(tmp_path / "rep_err"))),
        (mcp_pkg.rhino_export_usm, ("",)),
    ):
        res = fn(*args)
        assert res["ok"] is False
        assert isinstance(res["error"], str) and res["error"]

    # Bad JSON content in usm_validate
    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{not valid json", encoding="utf-8")
    bad_res = mcp_pkg.usm_validate(str(bad_json))
    assert bad_res["ok"] is False
    assert bad_res["error"]


def test_cli_list_tools_and_stdio_jsonrpc_handshake() -> None:
    env = os.environ.copy()
    env.setdefault("QT_QPA_PLATFORM", "offscreen")

    list_proc = subprocess.run(
        [sys.executable, "-m", "structai.mcp_server", "--list-tools"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
        check=True,
        env=env,
    )
    assert json.loads(list_proc.stdout) == EXPECTED_TOOLS

    requests = "\n".join(
        [
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2024-11-05",
                        "capabilities": {},
                        "clientInfo": {"name": "pytest-stdio", "version": "1.0.0"},
                    },
                }
            ),
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}),
        ]
    ) + "\n"

    stdio_proc = subprocess.Popen(
        [sys.executable, "-m", "structai.mcp_server"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        env=env,
    )
    assert stdio_proc.stdin is not None and stdio_proc.stdout is not None
    lines: list[str] = []

    def _reader() -> None:
        for line in stdio_proc.stdout:
            if line.strip():
                lines.append(line)

    reader_thread = threading.Thread(target=_reader, daemon=True)
    reader_thread.start()
    stdio_proc.stdin.write(requests)
    stdio_proc.stdin.flush()

    # Keep stdin open until both replies arrive: FastMCP's stdio transport
    # stops on EOF, so closing stdin immediately can drop buffered requests.
    deadline = time.monotonic() + 15.0
    while time.monotonic() < deadline:
        ids = set()
        for line in lines:
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(msg, dict) and "id" in msg:
                ids.add(int(msg["id"]))
        if {1, 2} <= ids:
            break
        time.sleep(0.05)

    stdio_proc.stdin.close()
    stdio_proc.wait(timeout=15)
    stderr_text = stdio_proc.stderr.read() if stdio_proc.stderr is not None else ""
    assert stdio_proc.returncode == 0, stderr_text

    responses: dict[int, dict[str, object]] = {}
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        msg = json.loads(stripped)
        if isinstance(msg, dict) and "id" in msg:
            responses[int(msg["id"])] = msg

    assert 1 in responses and "result" in responses[1]
    assert 2 in responses and "result" in responses[2]
    tools_payload = responses[2]["result"]
    assert isinstance(tools_payload, dict)
    listed_names = [t["name"] for t in tools_payload["tools"]]
    assert listed_names == EXPECTED_TOOLS
