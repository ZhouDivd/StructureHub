"""Tests for designated project directory resolution and non-Temp solver archiving."""

from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

import structai.yjk.runner as yjk_runner
from structai.abaqus import (
    AbaqusJointRunner,
    extract_joint_handoff,
    sanitize_ascii_job_name,
    write_ascii_vtu,
)
from structai.project_paths import (
    PROJECT_DIR_ENV,
    resolve_project_dir,
    resolve_solver_subdir,
)
from structai.runners.yjk_bridge import YdbExportReport
from structai.usm import (
    Combination,
    LoadPattern,
    Member,
    MemberForceResult,
    Meta,
    Node,
    UsmModel,
    UsmResults,
    compute_csi_axes,
    gb_steel,
    parse_section,
)
from structai.viewer.app import StructAIViewerWindow
from structai.yjk.runner import YjkRunner

_REPO_ROOT = Path(__file__).resolve().parents[3]
_SAMPLE_USM = _REPO_ROOT / "examples" / "frame_3story_usm.json"


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    return QApplication.instance() or QApplication([])


def _write_gbk(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("gbk", errors="replace"))


def _fake_export_and_exec(
    monkeypatch: pytest.MonkeyPatch,
    exec_work_dirs: list[Path],
) -> None:
    def _fake_export_ydb(
        usm_path: str | Path,
        ydb_path: str | Path,
        **kwargs: Any,
    ) -> YdbExportReport:
        ydb = Path(ydb_path)
        ydb.parent.mkdir(parents=True, exist_ok=True)
        ydb.write_bytes(b"SQLite-dummy-ydb")
        map_p = Path(kwargs.get("mapping_path") or ydb.with_suffix(".mapping.json"))
        map_p.write_text('{"members": {}, "nodes": {}, "areas": {}}', encoding="utf-8")
        return YdbExportReport(
            ok=True,
            input_usm=str(usm_path),
            output_ydb=str(ydb),
            mapping_path=str(map_p),
            story_count=3,
            joint_count=12,
            column_count=8,
            beam_count=12,
            section_count=2,
            load_count=0,
        )

    def _fake_exec(
        self: YjkRunner,
        scr_path: Path,
        ui_log_path: Path,
        work_dir: Path,
    ) -> None:
        _ = self
        exec_work_dirs.append(work_dir)
        scr_path.write_text("Exit;\r\n", encoding="mbcs")
        ui_log_path.write_bytes("Exit;\r\n------Ok\r\n----------------------------------------\r\n".encode("utf-16-le"))
        work_dir.mkdir(parents=True, exist_ok=True)
        (work_dir / "model.yjk").write_bytes(b"YJK-PROJECT-BINARY")
        design_dir = work_dir / "设计结果"
        _write_gbk(
            design_dir / "wmass.out",
            "混凝土容重 (kN/m3): 25.00\n恒载总质量 (t): 120.000\n"
            "活载总质量 (t): 20.000\n结构总质量 (t): 140.000\n",
        )
        _write_gbk(
            design_dir / "wzq.out",
            "   1     0.8500     0.00      1.00(1.00+0.00)      0.00\n"
            "   X向平动振型参与质量系数总计:   99.50%\n"
            "   Y向平动振型参与质量系数总计:   99.40%\n",
        )

    monkeypatch.setattr(yjk_runner, "export_ydb", _fake_export_ydb)
    monkeypatch.setattr(YjkRunner, "_execute_script", _fake_exec)


def test_resolve_project_dir_priority(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    model_file = tmp_path / "项目A" / "结构.usm"
    explicit = tmp_path / "指定工程目录"

    with monkeypatch.context() as mp:
        mp.delenv(PROJECT_DIR_ENV, raising=False)
        mp.setattr("structai.project_paths.get_configured_project_root", lambda: None)
        assert resolve_project_dir(model_path=model_file) == model_file.parent.resolve()
        assert resolve_project_dir(model_path=model_file, explicit_dir=explicit) == explicit.resolve()

    configured = tmp_path / "总工程库"
    monkeypatch.setenv(PROJECT_DIR_ENV, str(configured))
    assert resolve_project_dir(model_path=model_file) == (configured / "结构").resolve()

    same_name_root = tmp_path / "扩建模型"
    monkeypatch.setenv(PROJECT_DIR_ENV, str(same_name_root))
    assert resolve_project_dir(model_path=tmp_path / "其他" / "扩建模型.usm") == same_name_root.resolve()

    monkeypatch.setenv(PROJECT_DIR_ENV, str(configured))
    inside_model = configured / "项目B" / "模型B.usm"
    assert resolve_project_dir(model_path=inside_model) == inside_model.parent.resolve()

    sub = resolve_solver_subdir("yjk", model_path=inside_model, stem=inside_model.stem)
    assert sub == inside_model.parent.resolve()


def test_yjk_runner_direct_ascii_project_dir_skips_temp(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    ascii_stage = tmp_path / "ascii_stage_root"
    ascii_proj = tmp_path / "ascii_project"
    out_usm = tmp_path / "ascii_project" / "frame_yjk_results.usm"
    seen_work_dirs: list[Path] = []
    _fake_export_and_exec(monkeypatch, seen_work_dirs)

    runner = YjkRunner(stage_root=ascii_stage)
    _, summary = runner.run(_SAMPLE_USM, out_usm, project_dir=ascii_proj)

    assert summary.ok is True
    assert Path(summary.project_dir) == ascii_proj.resolve()
    assert seen_work_dirs == [ascii_proj.resolve()]
    assert not ascii_stage.exists()
    assert (ascii_proj / "model.ydb").is_file()
    assert (ascii_proj / "model.yjk").is_file()
    assert (ascii_proj / "设计结果" / "wmass.out").is_file()
    assert summary.total_mass_t == pytest.approx(140.0)


def test_yjk_runner_direct_chinese_project_dir_skips_temp(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    ascii_stage = tmp_path / "ascii_stage_root"
    zh_proj = tmp_path / "项目文件" / "扩建模型"
    out_usm = tmp_path / "项目文件" / "扩建模型" / "扩建模型_yjk_results.usm"
    seen_work_dirs: list[Path] = []
    _fake_export_and_exec(monkeypatch, seen_work_dirs)

    runner = YjkRunner(stage_root=ascii_stage)
    _, summary = runner.run(_SAMPLE_USM, out_usm, project_dir=zh_proj)

    assert summary.ok is True
    assert seen_work_dirs == [zh_proj.resolve()]
    assert not ascii_stage.exists()
    assert Path(summary.stage_dir) == zh_proj.resolve()
    assert Path(summary.project_dir) == zh_proj.resolve()
    assert Path(summary.ydb_path) == (zh_proj / "model.ydb").resolve()
    assert Path(summary.design_result_dir) == (zh_proj / "设计结果").resolve()
    assert (zh_proj / "model.ydb").is_file()
    assert (zh_proj / "model.ydb.mapping.json").is_file()
    assert (zh_proj / "uiscript.log").is_file()
    assert (zh_proj / "model.yjk").is_file()
    assert (zh_proj / "设计结果" / "wmass.out").is_file()
    assert (zh_proj / "设计结果" / "wzq.out").is_file()


def test_workbench_project_dir_controls_and_env(
    qapp: QApplication,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    proj_root = tmp_path / "我的工程目录"
    monkeypatch.setenv(PROJECT_DIR_ENV, str(proj_root))

    w = StructAIViewerWindow(model_path=_SAMPLE_USM, headless_test=True)
    try:
        wp = w.workbench_panel
        assert hasattr(wp, "project_dir_edit")
        assert hasattr(wp, "browse_project_dir_btn")
        assert hasattr(wp, "open_project_dir_btn")
        assert hasattr(w, "action_set_project_dir")
        expected = (proj_root / _SAMPLE_USM.stem).resolve()
        assert w.get_project_output_dir() == expected
        assert wp.project_dir_edit.text() == str(expected)
    finally:
        w.close()


def _install_mock_abaqus_subprocess(
    monkeypatch: pytest.MonkeyPatch,
    job_name: str,
    cwds: list[Path],
) -> None:
    def _fake_subproc(cmd: list[str], **kwargs: Any) -> SimpleNamespace:
        cwd = Path(kwargs["cwd"])
        cwds.append(cwd)
        if cmd[1] == "cae":
            (cwd / f"{job_name}.odb").write_bytes(b"ODB-BINARY")
            (cwd / f"{job_name}.cae").write_bytes(b"CAE-BINARY")
            (cwd / f"{job_name}.inp").write_text("*Heading\n", encoding="ascii")
            (cwd / f"{job_name}.sta").write_text(
                "THE ANALYSIS HAS COMPLETED SUCCESSFULLY\n", encoding="ascii"
            )
            (cwd / f"{job_name}.dat").write_text("DAT-OK\n", encoding="ascii")
            (cwd / f"{job_name}.msg").write_text("MSG-OK\n", encoding="ascii")
            return SimpleNamespace(returncode=0, stdout="OK", stderr="")
        if cmd[1] == "python":
            write_ascii_vtu(
                cwd / f"{job_name}.vtu",
                points=[(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (1.0, 1.0, 0.0), (0.0, 1.0, 0.0)],
                cells=[[0, 1, 2, 3]],
                cell_types=[9],
                cell_data={"Mises_MPa": [150.0]},
            )
            (cwd / f"{job_name}_summary.json").write_text(
                json.dumps(
                    {
                        "job_name": job_name,
                        "step_name": "Step-1",
                        "frame_index": 1,
                        "converged": True,
                        "node_count": 4,
                        "element_count": 1,
                        "max_mises_mpa": 150.0,
                        "max_peeq": 0.0,
                        "max_disp_mm": 0.2,
                        "yield_stress_mpa": 355.0,
                        "stress_utilization": 150.0 / 355.0,
                        "element_types": ["C3D8R"],
                    }
                ),
                encoding="utf-8",
            )
            return SimpleNamespace(returncode=0, stdout="VTU-OK", stderr="")
        raise AssertionError(f"Unexpected cmd: {cmd}")

    monkeypatch.setattr("structai.abaqus.runner.subprocess.run", _fake_subproc)


def _build_balanced_joint_spec() -> Any:
    mat = gb_steel("Q355")
    sec = parse_section("P89x6", mat.id).model_copy(update={"id": "P89x6"})
    nodes = [
        Node(id="N_C", xyz=(0.0, 0.0, 0.0)),
        Node(id="N1", xyz=(-3.0, 0.0, 0.0), restraint=(True, True, True, False, False, False)),
        Node(id="N2", xyz=(3.0, 0.0, 0.0), restraint=(True, True, True, False, False, False)),
    ]
    axes1 = compute_csi_axes((-3.0, 0.0, 0.0), (0.0, 0.0, 0.0))
    axes2 = compute_csi_axes((0.0, 0.0, 0.0), (3.0, 0.0, 0.0))
    members = [
        Member(id="M1", i_node="N1", j_node="N_C", section_id="P89x6", role="truss", local_axes=axes1),
        Member(id="M2", i_node="N_C", j_node="N2", section_id="P89x6", role="truss", local_axes=axes2),
    ]
    mf = {
        mid: MemberForceResult(
            stations=[0.0, 3.0],
            p=[100.0, 100.0],
            v2=[0.0, 0.0],
            v3=[0.0, 0.0],
            t=[0.0, 0.0],
            m2=[0.0, 0.0],
            m3=[0.0, 0.0],
        )
        for mid in ("M1", "M2")
    }
    model = UsmModel(
        meta=Meta(project="BalancedJointTest"),
        materials=[mat],
        sections=[sec],
        nodes=nodes,
        members=members,
        load_patterns=[LoadPattern(id="DEAD", type="dead", self_weight_factor=1.0)],
        combinations=[Combination(id="ULS", factors={"DEAD": 1.0})],
        results=UsmResults(member_forces={"ULS": mf}),
    )
    return extract_joint_handoff(model, "N_C", "ULS")


def test_abaqus_runner_chinese_output_dir_archives_full_project_and_cleans_staging(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    spec = _build_balanced_joint_spec()
    job = sanitize_ascii_job_name(f"{spec.node_id}_{spec.case_name}")

    fake_exe = tmp_path / "abq2025.bat"
    fake_exe.write_text("@echo off\n", encoding="ascii")
    ascii_stage = tmp_path / "abq_stage"
    zh_out = tmp_path / "项目文件" / "节点_工况"

    cwds: list[Path] = []
    _install_mock_abaqus_subprocess(monkeypatch, job, cwds)

    res = AbaqusJointRunner(abaqus_exe=fake_exe, staging_root=ascii_stage).run(spec, zh_out)
    assert res.converged is True
    assert cwds and all(str(c).isascii() for c in cwds)
    assert not (ascii_stage / job).exists()
    assert Path(res.odb_path) == (zh_out / f"{job}.odb").resolve()
    for fname in (
        f"{job}.odb",
        f"{job}.cae",
        f"{job}.inp",
        f"{job}.sta",
        f"{job}.dat",
        f"{job}.msg",
        f"{job}.vtu",
        f"{job}_summary.json",
        "handoff_spec.json",
        "run_joint.py",
        "export_odb.py",
    ):
        assert (zh_out / fname).is_file(), f"Missing archived file: {fname}"


def test_abaqus_runner_ascii_output_dir_runs_in_place_without_temp(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    spec = _build_balanced_joint_spec()
    job = sanitize_ascii_job_name(f"{spec.node_id}_{spec.case_name}")

    fake_exe = tmp_path / "abq2025.bat"
    fake_exe.write_text("@echo off\n", encoding="ascii")
    ascii_out = tmp_path / "ascii_abq_out"

    cwds: list[Path] = []
    _install_mock_abaqus_subprocess(monkeypatch, job, cwds)

    res = AbaqusJointRunner(abaqus_exe=fake_exe).run(spec, ascii_out)
    assert res.converged is True
    assert Path(res.staging_dir) == ascii_out.resolve()
    assert cwds == [ascii_out.resolve(), ascii_out.resolve()]
    assert (ascii_out / f"{job}.odb").is_file()
    assert (ascii_out / "run_joint.py").is_file()
