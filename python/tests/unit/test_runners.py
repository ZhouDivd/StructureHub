import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from structai.runners import (
    EquilibriumCaseSummary,
    EquilibriumSummary,
    EtabsCliRunner,
    EtabsRunSummary,
    build_export_csharp_script,
    build_import_csharp_script,
    stage_rhino_assemblies,
)
from structai.usm import (
    Combination,
    LoadPattern,
    Loads,
    Material,
    Member,
    Meta,
    ModalResult,
    Node,
    ReactionResult,
    Section,
    UsmModel,
    UsmResults,
    compute_csi_axes,
    save_usm,
)


def _sample_valid_usm(with_results: bool = False) -> UsmModel:
    axes = compute_csi_axes((0.0, 0.0, 0.0), (0.0, 0.0, 3.6))
    results = None
    if with_results:
        results = UsmResults(
            modal=[ModalResult(mode=1, period_s=0.35, frequency_hz=2.857)],
            base_reactions={
                "DEAD": ReactionResult(fx=0.0, fy=0.0, fz=22.5, mx=0.0, my=0.0, mz=0.0)
            },
        )
    return UsmModel(
        meta=Meta(project="RunnerSample", source="pytest"),
        materials=[Material(id="C30", type="concrete", grade="C30", e=3.0e7, nu=0.2, density=25.0)],
        sections=[Section(id="COL_500x500", shape="rect", dims={"b": 0.5, "h": 0.5}, material_id="C30")],
        nodes=[
            Node(id="N1", xyz=(0.0, 0.0, 0.0), restraint=(True, True, True, True, True, True)),
            Node(id="N2", xyz=(0.0, 0.0, 3.6)),
        ],
        members=[
            Member(
                id="M1",
                i_node="N1",
                j_node="N2",
                section_id="COL_500x500",
                role="column",
                local_axes=axes,
            )
        ],
        load_patterns=[LoadPattern(id="DEAD", type="dead", self_weight_factor=1.0)],
        loads=Loads(),
        combinations=[Combination(id="ULS", factors={"DEAD": 1.3})],
        results=results,
    )


def _sample_summary_payload(
    command: str,
    input_usm: Path | None = None,
    output_usm: Path | None = None,
    edb: Path | None = None,
) -> dict:
    return {
        "ok": True,
        "command": command,
        "input_usm": str(input_usm) if input_usm else None,
        "output_usm": str(output_usm) if output_usm else None,
        "edb": str(edb) if edb else None,
        "modal": [{"mode": 1, "period_s": 0.35, "frequency_hz": 2.857}],
        "base_reactions": {
            "DEAD": {"fx": 0.0, "fy": 0.0, "fz": 22.5, "mx": 0.0, "my": 0.0, "mz": 0.0}
        },
        "equilibrium": {
            "all_passed": True,
            "summary": "DEAD: err=0.000% (tol=5.0%) [PASS]",
            "cases": [
                {
                    "pattern_id": "DEAD",
                    "has_self_weight": True,
                    "expected_applied_fx": 0.0,
                    "expected_applied_fy": 0.0,
                    "expected_applied_fz": 0.0,
                    "expected_self_weight_fz": -22.5,
                    "actual_reaction_fx": 0.0,
                    "actual_reaction_fy": 0.0,
                    "actual_reaction_fz": 22.5,
                    "residual_fx": 0.0,
                    "residual_fy": 0.0,
                    "residual_fz": 0.0,
                    "max_relative_error": 0.0,
                    "tolerance": 0.05,
                    "passed": True,
                }
            ],
        },
    }


def test_etabs_runner_push_uses_devnull_and_parses_summary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_exe = tmp_path / "structai-etabs.exe"
    fake_exe.write_bytes(b"exe")
    in_usm = tmp_path / "in.usm.json"
    out_edb = tmp_path / "model.edb"
    in_usm.write_text("{}", encoding="utf-8")

    captured: dict = {}

    def fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        captured["kwargs"] = kwargs
        payload = {
            "ok": True,
            "command": "push",
            "input_usm": str(in_usm),
            "edb": str(out_edb),
        }
        return SimpleNamespace(returncode=0, stdout=json.dumps(payload), stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)

    runner = EtabsCliRunner(exe_path=fake_exe)
    summary = runner.push(in_usm, out_edb, keep_open=True, timeout_s=120.0)

    assert isinstance(summary, EtabsRunSummary)
    assert summary.ok is True
    assert summary.command == "push"
    assert summary.edb == str(out_edb)
    assert captured["cmd"] == [
        str(fake_exe),
        "push",
        str(in_usm),
        "--edb",
        str(out_edb),
        "--keep-open",
        "--json",
    ]
    assert captured["kwargs"]["stdin"] is subprocess.DEVNULL
    assert captured["kwargs"]["capture_output"] is True
    assert captured["kwargs"]["text"] is True
    assert captured["kwargs"]["encoding"] == "utf-8"
    assert captured["kwargs"]["check"] is False
    assert captured["kwargs"]["timeout"] == pytest.approx(120.0)


def test_etabs_runner_run_validates_usm_and_parses_equilibrium(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_exe = tmp_path / "structai-etabs.exe"
    fake_exe.write_bytes(b"exe")
    in_usm = tmp_path / "in.usm.json"
    out_usm = tmp_path / "out.usm.json"
    out_edb = tmp_path / "out.edb"
    save_usm(_sample_valid_usm(with_results=False), in_usm)

    captured: dict = {}

    def fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        captured["kwargs"] = kwargs
        save_usm(_sample_valid_usm(with_results=True), out_usm)
        payload = _sample_summary_payload("run", in_usm, out_usm, out_edb)
        return SimpleNamespace(returncode=0, stdout=json.dumps(payload), stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)

    runner = EtabsCliRunner(exe_path=fake_exe)
    model, summary = runner.run(in_usm, out_usm, edb_path=out_edb)

    assert captured["cmd"] == [
        str(fake_exe),
        "run",
        str(in_usm),
        str(out_usm),
        "--edb",
        str(out_edb),
        "--assert-equilibrium",
        "--json",
    ]
    assert captured["kwargs"]["stdin"] is subprocess.DEVNULL
    assert model.results is not None
    assert model.results.base_reactions["DEAD"].fz == pytest.approx(22.5)
    assert isinstance(summary.equilibrium, EquilibriumSummary)
    assert summary.equilibrium.all_passed is True
    assert isinstance(summary.equilibrium.cases[0], EquilibriumCaseSummary)
    assert summary.equilibrium.cases[0].pattern_id == "DEAD"


def test_etabs_runner_pull_passes_expected_flags_and_validates_usm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_exe = tmp_path / "structai-etabs.exe"
    fake_exe.write_bytes(b"exe")
    base_usm = tmp_path / "base.usm.json"
    in_edb = tmp_path / "solved.edb"
    out_usm = tmp_path / "pulled.usm.json"
    save_usm(_sample_valid_usm(with_results=False), base_usm)

    captured: dict = {}

    def fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        captured["kwargs"] = kwargs
        save_usm(_sample_valid_usm(with_results=True), out_usm)
        payload = _sample_summary_payload("pull", base_usm, out_usm, in_edb)
        return SimpleNamespace(returncode=0, stdout="Log line\n" + json.dumps(payload), stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)

    runner = EtabsCliRunner(exe_path=fake_exe)
    model, summary = runner.pull(base_usm, in_edb, out_usm, assert_equilibrium=True)

    assert captured["cmd"] == [
        str(fake_exe),
        "pull",
        str(base_usm),
        str(in_edb),
        str(out_usm),
        "--assert-equilibrium",
        "--json",
    ]
    assert captured["kwargs"]["stdin"] is subprocess.DEVNULL
    assert summary.command == "pull"
    assert model.results is not None


def test_etabs_runner_raises_runtime_error_on_nonzero_exit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_exe = tmp_path / "structai-etabs.exe"
    fake_exe.write_bytes(b"exe")

    def fake_run(cmd, **kwargs):
        return SimpleNamespace(returncode=2, stdout="partial out", stderr="equilibrium failed")

    monkeypatch.setattr(subprocess, "run", fake_run)

    runner = EtabsCliRunner(exe_path=fake_exe)
    with pytest.raises(RuntimeError, match="exit code 2"):
        runner.run(tmp_path / "in.json", tmp_path / "out.json")


def test_etabs_runner_missing_exe_raises_on_invoke(tmp_path: Path) -> None:
    missing_exe = tmp_path / "does_not_exist.exe"
    runner = EtabsCliRunner(exe_path=missing_exe)
    with pytest.raises(FileNotFoundError, match="structai-etabs executable not found"):
        runner.push(tmp_path / "in.json", tmp_path / "out.edb")


def test_etabs_runner_rejects_invalid_output_usm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_exe = tmp_path / "structai-etabs.exe"
    fake_exe.write_bytes(b"exe")
    in_usm = tmp_path / "in.usm.json"
    out_usm = tmp_path / "invalid_out.usm.json"

    bad_model = _sample_valid_usm()
    bad_model.members[0].j_node = "MISSING_NODE"
    save_usm(bad_model, out_usm)

    def fake_run(cmd, **kwargs):
        payload = _sample_summary_payload("run", in_usm, out_usm, None)
        return SimpleNamespace(returncode=0, stdout=json.dumps(payload), stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)

    runner = EtabsCliRunner(exe_path=fake_exe)
    with pytest.raises(ValueError, match="unknown j_node MISSING_NODE"):
        runner.run(in_usm, out_usm, assert_equilibrium=False)


def test_etabs_runner_omits_optional_flags_and_autodiscovers_repo_exe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    default_runner = EtabsCliRunner()
    assert default_runner.exe_path.name == "structai-etabs.exe"
    assert "StructAI.Etabs" in str(default_runner.exe_path)

    fake_exe = tmp_path / "structai-etabs.exe"
    fake_exe.write_bytes(b"exe")
    in_usm = tmp_path / "in.usm.json"
    out_usm = tmp_path / "out.usm.json"
    save_usm(_sample_valid_usm(with_results=False), in_usm)

    captured: dict = {}

    def fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        save_usm(_sample_valid_usm(with_results=True), out_usm)
        payload = _sample_summary_payload("run", in_usm, out_usm, None)
        return SimpleNamespace(returncode=0, stdout=json.dumps(payload), stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)

    runner = EtabsCliRunner(exe_path=fake_exe)
    runner.run(in_usm, out_usm, edb_path=None, keep_open=False, assert_equilibrium=False)
    assert captured["cmd"] == [str(fake_exe), "run", str(in_usm), str(out_usm), "--json"]
    assert "--edb" not in captured["cmd"]
    assert "--assert-equilibrium" not in captured["cmd"]
    assert "--keep-open" not in captured["cmd"]


def test_stage_rhino_assemblies_deterministic_and_no_overwrite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src_dir = tmp_path / "src_bin"
    src_dir.mkdir()
    (src_dir / "StructAI.Core.dll").write_bytes(b"core-dll-v1")
    (src_dir / "StructAI.Rhino.dll").write_bytes(b"rhino-dll-v1")
    (src_dir / "StructAI.Rhino.deps.json").write_text('{"runtimeTarget": {}}', encoding="utf-8")

    stage_root = tmp_path / "stage_root"
    staged1 = stage_rhino_assemblies(source_bin_dir=src_dir, stage_root=stage_root)
    assert staged1.parent == stage_root
    assert len(staged1.name) == 12
    assert (staged1 / "StructAI.Core.dll").read_bytes() == b"core-dll-v1"
    assert (staged1 / "StructAI.Rhino.dll").read_bytes() == b"rhino-dll-v1"
    assert (staged1 / "StructAI.Rhino.deps.json").is_file()

    def forbid_copy(*args, **kwargs):
        raise AssertionError("shutil.copy2 must not be called when already staged")

    monkeypatch.setattr(shutil, "copy2", forbid_copy)
    staged2 = stage_rhino_assemblies(source_bin_dir=src_dir, stage_root=stage_root)
    assert staged2 == staged1

    monkeypatch.undo()
    (src_dir / "StructAI.Rhino.dll").write_bytes(b"rhino-dll-v2")
    staged3 = stage_rhino_assemblies(source_bin_dir=src_dir, stage_root=stage_root)
    assert staged3 != staged1
    assert staged3.parent == stage_root
    assert (staged3 / "StructAI.Rhino.dll").read_bytes() == b"rhino-dll-v2"


def test_stage_rhino_assemblies_missing_dll_raises(tmp_path: Path) -> None:
    empty_dir = tmp_path / "empty_bin"
    empty_dir.mkdir()
    (empty_dir / "StructAI.Core.dll").write_bytes(b"core-only")

    with pytest.raises(FileNotFoundError, match="StructAI.Rhino.dll"):
        stage_rhino_assemblies(source_bin_dir=empty_dir, stage_root=tmp_path / "stage")


def test_build_export_csharp_script_contents_and_options(tmp_path: Path) -> None:
    staged = tmp_path / "staged"
    out_usm = tmp_path / "exports" / 'model "quoted".usm.json'

    script = build_export_csharp_script(
        output_usm_path=out_usm,
        project_name="Tower_A",
        tolerance_m=0.0025,
        split_intersections=True,
        staged_bin_dir=staged,
    )

    assert "#r " not in script
    assert "System.Reflection.Assembly.LoadFrom" in script
    assert str(staged / "StructAI.Core.dll") in script
    assert str(staged / "StructAI.Rhino.dll") in script
    assert "__rhino_doc__" in script
    assert "RhinoDoc.ActiveDoc" not in script
    assert "StructAI.Rhino.RhinoUsmExporter" in script
    assert '"ExportToFile"' in script
    assert '"ProjectName"' in script
    assert '@"Tower_A"' in script
    assert "0.0025" in script
    assert "true" in script
    assert 'model ""quoted"".usm.json' in script
    assert "STRUCTAI_EXPORT_JSON:" in script


def test_build_import_csharp_script_with_and_without_save_3dm(tmp_path: Path) -> None:
    staged = tmp_path / "staged"
    in_usm = tmp_path / "in.usm.json"
    out_3dm = tmp_path / "out.3dm"

    script_with_save = build_import_csharp_script(
        input_usm_path=in_usm,
        clear_existing=False,
        save_3dm_path=out_3dm,
        staged_bin_dir=staged,
    )
    assert "#r " not in script_with_save
    assert "System.Reflection.Assembly.LoadFrom" in script_with_save
    assert str(staged / "StructAI.Core.dll") in script_with_save
    assert str(staged / "StructAI.Rhino.dll") in script_with_save
    assert "__rhino_doc__" in script_with_save
    assert "RhinoDoc.ActiveDoc" not in script_with_save
    assert "StructAI.Core.UsmSerializer" in script_with_save
    assert '"Load"' in script_with_save
    assert "StructAI.Rhino.RhinoUsmImporter" in script_with_save
    assert '"BuildInDoc"' in script_with_save
    assert "__rhino_doc__, modelObj, false" in script_with_save
    assert '"Save3dm"' in script_with_save
    assert "STRUCTAI_IMPORT_JSON:" in script_with_save

    script_no_save = build_import_csharp_script(
        input_usm_path=in_usm,
        clear_existing=True,
        save_3dm_path=None,
        staged_bin_dir=staged,
    )
    assert "__rhino_doc__, modelObj, true" in script_no_save
    assert "Save3dm" not in script_no_save
