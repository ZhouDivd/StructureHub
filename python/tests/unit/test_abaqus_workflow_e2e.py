"""End-to-end tests for Model -> Abaqus workflow fixes (GOVERNING case, selection, GUI, Copilot)."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtWidgets import QApplication

from structai.abaqus.handoff import (
    extract_joint_handoff,
    resolve_target_node_from_selection,
    select_critical_joint,
)
from structai.usm import (
    Material,
    Member,
    MemberForceResult,
    Meta,
    Node,
    Section,
    UsmModel,
    UsmResults,
    compute_csi_axes,
    gb_steel,
)
from structai.viewer.app import StructAIViewerWindow, _ViewerCopilotHost
from structai.viewer.copilot.controller import _SYSTEM_PROMPT
from structai.viewer.copilot.tools import build_default_registry
from structai.viewer.state import GOVERNING_CASE_KEY
from structai.yjk.dtlcalc_reader import attach_dtlcalc_results


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def _make_balanced_frame_joint_model(*, case_name: str = "+WX", with_results: bool = True) -> UsmModel:
    mat = gb_steel("Q355")
    sec_col = Section(
        id="BOX500x500x20",
        shape="box",
        dims={"h": 0.5, "b": 0.5, "tw": 0.02, "tf": 0.02},
        material_id=mat.id,
    )
    sec_bm = Section(
        id="HN600x250",
        shape="i_section",
        dims={"h": 0.6, "b": 0.25, "tw": 0.012, "tf": 0.02},
        material_id=mat.id,
    )
    nodes = [
        Node(id="N_BOT", xyz=(0.0, 0.0, 0.0), restraint=(True,) * 6),
        Node(id="N_TOP", xyz=(0.0, 0.0, 4.0)),
        Node(id="N_R", xyz=(6.0, 0.0, 4.0)),
    ]
    members = [
        Member(
            id="C1",
            i_node="N_BOT",
            j_node="N_TOP",
            section_id=sec_col.id,
            role="column",
            local_axes=compute_csi_axes((0.0, 0.0, 0.0), (0.0, 0.0, 4.0)),
        ),
        Member(
            id="B1",
            i_node="N_TOP",
            j_node="N_R",
            section_id=sec_bm.id,
            role="beam",
            local_axes=compute_csi_axes((0.0, 0.0, 4.0), (6.0, 0.0, 4.0)),
        ),
    ]
    results = None
    if with_results:
        # Balanced axial/shear/moment transfer at N_TOP:
        # C1 j-end (dir -Z): V2 = +100 kN along e2=(+1,0,0) -> force ON joint = -100 e2
        # B1 i-end (dir +X): P = +100 kN along e1=(+1,0,0) -> force ON joint = +100 e1 (= +100 X)
        mf = {
            case_name: {
                "C1": MemberForceResult(
                    stations=[0.0, 4.0],
                    p=[-50.0, -50.0],
                    v2=[100.0, 100.0],
                    v3=[0.0, 0.0],
                    t=[0.0, 0.0],
                    m2=[0.0, 0.0],
                    m3=[0.0, 120.0],
                ),
                "B1": MemberForceResult(
                    stations=[0.0, 6.0],
                    p=[100.0, 100.0],
                    v2=[-50.0, 20.0],
                    v3=[0.0, 0.0],
                    t=[0.0, 0.0],
                    m2=[0.0, 0.0],
                    m3=[-120.0, 0.0],
                ),
            }
        }
        results = UsmResults(member_forces=mf)
    return UsmModel(
        meta=Meta(project="abaqus_e2e", units="kN_m_C"),
        materials=[mat],
        sections=[sec_col, sec_bm],
        nodes=nodes,
        members=members,
        results=results,
    )


def test_handoff_resolves_governing_case_and_selection() -> None:
    model = _make_balanced_frame_joint_model(case_name="+WX")
    assert select_critical_joint(model, GOVERNING_CASE_KEY) == "N_TOP"

    spec = extract_joint_handoff(model, "N_TOP", GOVERNING_CASE_KEY)
    assert spec.case_name == "+WX"
    assert spec.equilibrium.is_balanced is True
    assert spec.equilibrium.residual_force_ratio == pytest.approx(0.0, abs=1e-6)

    assert (
        resolve_target_node_from_selection(model, [("member", "C1"), ("member", "B1")]) == "N_TOP"
    )
    assert resolve_target_node_from_selection(model, [("member", "C1")]) == "N_TOP"
    assert resolve_target_node_from_selection(model, [], last_pick=("node", "N_BOT")) == "N_BOT"


def test_dtlcalc_stations_are_in_meters(tmp_path: Path) -> None:
    dtl_path = tmp_path / "dtlCalc.ydb"
    conn = sqlite3.connect(str(dtl_path))
    conn.executescript(
        """
        CREATE TABLE tblLoadCaseDef (ID INTEGER PRIMARY KEY, Kind INTEGER, SubKind INTEGER,
                                     Name BLOB, Desc BLOB);
        CREATE TABLE tblBeamSeg (ID INTEGER PRIMARY KEY, FlrNo INTEGER, MdlFlr INTEGER, MdlNo INTEGER);
        CREATE TABLE tblColSeg (ID INTEGER PRIMARY KEY, FlrNo INTEGER, MdlFlr INTEGER, MdlNo INTEGER);
        CREATE TABLE tblBeamForce (ID INTEGER, LoadCase INTEGER, Val TEXT, ValAdjusted TEXT);
        CREATE TABLE tblColForce (ID INTEGER, LoadCase INTEGER, Val TEXT, ValAdjusted TEXT);
        """
    )
    conn.execute("INSERT INTO tblLoadCaseDef VALUES (1, 1, 0, ?, '')", ("恒载".encode("gbk"),))
    conn.execute("INSERT INTO tblBeamSeg VALUES (10, 1, 1, 1)")
    conn.execute("INSERT INTO tblColSeg VALUES (20, 1, 1, 1)")
    conn.execute("INSERT INTO tblBeamForce VALUES (10, 1, '0,10,20;0,0,0;0,0,0;5,0,-5;0,0,0;0,0,0', '')")
    conn.execute("INSERT INTO tblColForce VALUES (20, 1, '1,2,3,4,-100,0;5,6,7,8,-90,0', '')")
    conn.commit()
    conn.close()

    model = UsmModel(
        meta=Meta(project="station_test", units="kN_m_C"),
        materials=[
            Material(id="C40", type="concrete", grade="C40", e=3.25e7, nu=0.2, density=25.0)
        ],
        sections=[Section(id="S1", shape="rect", dims={"b": 0.4, "h": 0.6}, material_id="C40")],
        nodes=[
            Node(id="N1", xyz=(0.0, 0.0, 0.0), restraint=(True,) * 6),
            Node(id="N2", xyz=(0.0, 0.0, 4.5)),
            Node(id="N3", xyz=(6.0, 0.0, 4.5)),
        ],
        members=[
            Member(
                id="C1",
                role="column",
                i_node="N1",
                j_node="N2",
                section_id="S1",
                local_axes=compute_csi_axes((0.0, 0.0, 0.0), (0.0, 0.0, 4.5)),
                group="1",
            ),
            Member(
                id="B1",
                role="beam",
                i_node="N2",
                j_node="N3",
                section_id="S1",
                local_axes=compute_csi_axes((0.0, 0.0, 4.5), (6.0, 0.0, 4.5)),
                group="1",
            ),
        ],
    )
    updated, stats = attach_dtlcalc_results(
        model,
        dtl_path,
        member_by_story_kind_no={(1, "column", 1): "C1", (1, "beam", 1): "B1"},
    )
    assert stats.beam_force_rows == 1
    assert stats.column_force_rows == 1
    assert updated.results is not None
    assert updated.results.member_forces["DEAD"]["C1"].stations == [0.0, 4.5]
    assert updated.results.member_forces["DEAD"]["B1"].stations == [0.0, 3.0, 6.0]


def test_viewer_handoff_context_menu_and_error_reporting(
    tmp_path: Path, monkeypatch: Any
) -> None:
    _ensure_qapp()
    win = StructAIViewerWindow(headless_test=True)
    try:
        model_path = tmp_path / "中文工程" / "demo.usm"
        model_path.parent.mkdir(parents=True, exist_ok=True)
        model = _make_balanced_frame_joint_model(case_name="+WX")
        win.load_model(model, path=model_path)
        win._options.case_name = GOVERNING_CASE_KEY
        win.set_selection([("node", "N_TOP")])

        res = win._on_handoff_clicked()
        assert res is not None
        spec, handoff_path = res
        assert spec.node_id == "N_TOP"
        assert spec.case_name == "+WX"
        assert handoff_path.is_file()

        menu = win._show_viewport_context_menu(None)
        texts = [act.text() for act in menu.actions()]
        assert any("节点下传" in t for t in texts)
        assert any("Abaqus 2025" in t for t in texts)

        # Verify no-results failure is cleanly logged and does not raise an unhandled exception.
        win.load_model(_make_balanced_frame_joint_model(with_results=False), path=model_path)
        assert win._on_handoff_clicked() is None
        assert "Abaqus 节点下传失败" in win.statusBar().currentMessage()

        monkeypatch.setattr("structai.abaqus.runner.find_abaqus_executable", lambda: Path("abq.bat"))
        assert win._on_run_abaqus_clicked() is None
        assert "Abaqus 2025 求解未启动" in win.statusBar().currentMessage()
    finally:
        win.close()


def test_copilot_abaqus_tools_routing_and_execution(tmp_path: Path, monkeypatch: Any) -> None:
    assert "abaqus_node_handoff" in _SYSTEM_PROMPT
    assert "abaqus_node_run" in _SYSTEM_PROMPT

    reg = build_default_registry()
    routed_names = {
        t["function"]["name"]
        for t in reg.to_openai_tools(
            context={
                "has_model": True,
                "has_results": True,
                "has_underlay": False,
                "web_search_enabled": False,
                "user_text": "将所选节点发送至abaqus求解",
            }
        )
    }
    assert "abaqus_node_handoff" in routed_names
    assert "abaqus_node_run" in routed_names

    _ensure_qapp()
    win = StructAIViewerWindow(headless_test=True)
    try:
        model_path = tmp_path / "copilot_abq.usm"
        win.load_model(_make_balanced_frame_joint_model(case_name="+WX"), path=model_path)
        win._options.case_name = GOVERNING_CASE_KEY
        win.set_selection([("node", "N_TOP")])
        host = _ViewerCopilotHost(win)

        out = reg.execute("abaqus_node_handoff", host, {})
        assert out.ok is True
        assert out.data["node_id"] == "N_TOP"
        assert out.data["case_name"] == "+WX"
        assert out.data["solvable"] is True
        assert Path(out.data["handoff_path"]).is_file()

        dispatched: dict[str, Any] = {}

        def _fake_trigger(**kwargs: Any) -> str:
            dispatched.update(kwargs)
            return "dispatched ok"

        monkeypatch.setattr("structai.abaqus.runner.find_abaqus_executable", lambda: Path("abq.bat"))
        monkeypatch.setattr(host, "trigger_abaqus_solve", _fake_trigger)
        out_run = reg.execute("abaqus_node_run", host, {"use_solid_elements": True})
        assert out_run.ok is True
        assert dispatched["node_id"] == "N_TOP"
        assert dispatched["case_name"] == "+WX"
        assert dispatched["use_solid_elements"] is True
    finally:
        win.close()
