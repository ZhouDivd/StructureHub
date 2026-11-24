"""Tests for run-traceability manifests and their calculation-book linkage."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from structai.abaqus import JointHandoffSpec, JointType
from structai.abaqus.runner import _write_abaqus_manifest
from structai.report import generate_calculation_book
from structai.run_manifest import (
    RunManifest,
    finalize_manifest,
    find_manifest_for_usm,
    fingerprint,
    load_manifest,
    manifest_markdown_lines,
    manifest_path_for,
    sha256_file,
    start_manifest,
    utc_now_iso,
    write_manifest,
)
from structai.runners.etabs_cli import (
    EquilibriumCaseSummary,
    EquilibriumSummary,
    EtabsCliRunner,
    EtabsRunSummary,
)
from structai.usm import save_usm
from structai.usm.schema import (
    LoadPattern,
    LocalAxes,
    Material,
    Member,
    Meta,
    Node,
    Section,
    UsmModel,
)


def _minimal_model() -> UsmModel:
    return UsmModel(
        meta=Meta(project="ManifestDemo"),
        materials=[
            Material(id="C30", type="concrete", grade="C30", e=3.0e7, nu=0.2, density=25.0)
        ],
        sections=[
            Section(id="S1", shape="rect", dims={"b": 0.5, "h": 0.5}, material_id="C30")
        ],
        nodes=[
            Node(id="N1", xyz=(0.0, 0.0, 0.0), restraint=(True,) * 6),
            Node(id="N2", xyz=(0.0, 0.0, 3.0)),
        ],
        members=[
            Member(
                id="M1",
                i_node="N1",
                j_node="N2",
                section_id="S1",
                role="column",
                local_axes=LocalAxes(e1=(0.0, 0.0, 1.0), e2=(1.0, 0.0, 0.0), e3=(0.0, 1.0, 0.0)),
            )
        ],
        load_patterns=[LoadPattern(id="DEAD", type="dead", self_weight_factor=1.0)],
    )


def test_fingerprint_matches_known_content(tmp_path: Path) -> None:
    target = tmp_path / "a.json"
    target.write_text('{"x": 1}', encoding="utf-8")
    import hashlib

    assert sha256_file(target) == hashlib.sha256(b'{"x": 1}').hexdigest()
    fp = fingerprint(target)
    assert fp.size_bytes == 8
    assert fp.exists


def test_fingerprint_marks_missing_file(tmp_path: Path) -> None:
    fp = fingerprint(tmp_path / "missing.edb")
    assert not fp.exists
    assert fp.sha256 == ""


def test_manifest_roundtrip_preserves_fields(tmp_path: Path) -> None:
    model = _minimal_model()
    usm = tmp_path / "demo_results.json"
    save_usm(model, usm)
    manifest = start_manifest("structai-etabs", "run", "ETABS 22", "kN_m_C")
    finalize_manifest(
        manifest,
        inputs=[usm],
        outputs=[usm],
        model=model,
        equilibrium={"kind": "etabs_static_equilibrium", "all_passed": True,
                     "max_relative_error": 1e-6, "case_count": 3},
        elapsed_s=1.25,
    )
    path = write_manifest(manifest, manifest_path_for(usm))
    loaded = load_manifest(path)
    assert loaded.run_id == manifest.run_id
    assert loaded.status == "succeeded"
    assert loaded.model_stats["members"] == 1
    assert loaded.inputs[0].sha256 == sha256_file(usm)
    assert loaded.unit_system == "kN_m_C"
    assert find_manifest_for_usm(usm).run_id == manifest.run_id


def test_find_manifest_returns_none_when_absent(tmp_path: Path) -> None:
    assert find_manifest_for_usm(tmp_path / "nothing_results.json") is None


def test_markdown_appendix_covers_equilibrium_variants() -> None:
    base = start_manifest("structai-abaqus", "joint_run", "Abaqus 2025", "N-mm-MPa")
    finalize_manifest(base, equilibrium={"kind": "free_joint_equilibrium", "gate": "exempt",
                                         "exemption_reason": "attached_areas",
                                         "residual_force_ratio": 0.2})
    text = "\n".join(manifest_markdown_lines(base))
    assert "附录 A 运行溯源" in text
    assert "豁免" in text
    assert "不构成自由节点平衡验证" in text

    other = start_manifest("structai-etabs", "run", "ETABS 22", "kN_m_C")
    finalize_manifest(other, equilibrium={"kind": "etabs_static_equilibrium",
                                          "all_passed": True, "max_relative_error": 2e-6,
                                          "case_count": 4})
    text2 = "\n".join(manifest_markdown_lines(other))
    assert "全部通过" in text2
    assert "sha256" in text2 or "指纹" in text2


def test_calculation_book_embeds_manifest_in_md_and_docx(tmp_path: Path) -> None:
    model = _minimal_model()
    usm = tmp_path / "demo_results.json"
    save_usm(model, usm)
    manifest = start_manifest("structai-etabs", "run", "ETABS 22", "kN_m_C")
    finalize_manifest(manifest, inputs=[usm], outputs=[usm], model=model, elapsed_s=0.5)

    bundle = generate_calculation_book(
        model,
        tmp_path / "book",
        auto_render=False,
        run_manifest=manifest,
    )
    md_text = Path(bundle.markdown_path).read_text(encoding="utf-8")
    assert "附录 A 运行溯源（Run Traceability）" in md_text
    assert manifest.run_id in md_text
    assert sha256_file(usm)[:16] in md_text

    with zipfile.ZipFile(bundle.docx_path) as archive:
        xml = archive.read("word/document.xml").decode("utf-8")
    assert manifest.run_id in xml
    assert "运行溯源" in xml


def test_report_accepts_manifest_path(tmp_path: Path) -> None:
    model = _minimal_model()
    usm = tmp_path / "demo_results.json"
    save_usm(model, usm)
    manifest = start_manifest("structai-etabs", "run", "ETABS 22", "kN_m_C")
    finalize_manifest(manifest, inputs=[usm])
    manifest_file = write_manifest(manifest, manifest_path_for(usm))
    bundle = generate_calculation_book(
        model, tmp_path / "book2", auto_render=False, run_manifest=manifest_file
    )
    assert manifest.run_id in Path(bundle.markdown_path).read_text(encoding="utf-8")


def _etabs_summary() -> EtabsRunSummary:
    case = EquilibriumCaseSummary(
        pattern_id="DEAD",
        has_self_weight=True,
        expected_applied_fx=0.0,
        expected_applied_fy=0.0,
        expected_applied_fz=0.0,
        expected_self_weight_fz=10.0,
        actual_reaction_fx=0.0,
        actual_reaction_fy=0.0,
        actual_reaction_fz=10.0,
        residual_fx=0.0,
        residual_fy=0.0,
        residual_fz=0.0,
        max_relative_error=1e-8,
        tolerance=0.005,
        passed=True,
    )
    return EtabsRunSummary(
        ok=True,
        command="run",
        equilibrium=EquilibriumSummary(all_passed=True, summary="ok", cases=[case]),
    )


def test_etabs_success_writes_manifest_with_equilibrium(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    model = _minimal_model()
    input_usm = tmp_path / "demo.json"
    output_usm = tmp_path / "demo_results.json"
    save_usm(model, input_usm)
    save_usm(model, output_usm)

    runner = EtabsCliRunner(exe_path=__file__)
    monkeypatch.setattr(runner, "_invoke", lambda cmd, timeout_s: _etabs_summary())
    _, summary = runner.run(input_usm, output_usm)
    assert summary.ok

    manifest = load_manifest(manifest_path_for(output_usm))
    assert manifest.status == "succeeded"
    assert manifest.equilibrium["all_passed"] is True
    assert manifest.equilibrium["case_count"] == 1
    assert manifest.outputs[0].sha256 == sha256_file(output_usm)
    assert manifest.solver == "ETABS 22"
    assert manifest.unit_system == "kN_m_C"


def test_etabs_failure_still_writes_failed_manifest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    input_usm = tmp_path / "demo.json"
    save_usm(_minimal_model(), input_usm)
    output_usm = tmp_path / "demo_results.json"

    def _boom(cmd: list[str], timeout_s: float) -> EtabsRunSummary:
        raise RuntimeError("ETABS COM unavailable")

    runner = EtabsCliRunner(exe_path=__file__)
    monkeypatch.setattr(runner, "_invoke", _boom)
    with pytest.raises(RuntimeError, match="ETABS COM unavailable"):
        runner.run(input_usm, output_usm)

    manifest = load_manifest(manifest_path_for(output_usm))
    assert manifest.status == "failed"
    assert "ETABS COM unavailable" in manifest.error
    assert manifest.inputs[0].sha256 == sha256_file(input_usm)


def test_abaqus_manifest_records_gate_and_notes(tmp_path: Path) -> None:
    from structai.abaqus import EquilibriumCheck

    eq = EquilibriumCheck(
        sum_member_force_N=(0.0, 0.0, 0.0),
        external_point_load_N=(0.0, 0.0, 0.0),
        residual_force_N=(0.0, 0.0, 0.0),
        residual_force_ratio=0.0001,
        sum_member_moment_Nmm=(0.0, 0.0, 0.0),
        external_point_moment_Nmm=(0.0, 0.0, 0.0),
        residual_moment_Nmm=(0.0, 0.0, 0.0),
        residual_moment_ratio=0.0002,
        has_attached_areas=False,
        is_balanced=True,
    )
    spec = JointHandoffSpec(
        project="ManifestDemo",
        node_id="N_9",
        joint_type=JointType.WELDED_HOLLOW_SPHERE,
        case_name="ULS",
        node_xyz_m=(0.0, 0.0, 0.0),
        node_xyz_mm=(0.0, 0.0, 0.0),
        material_e_mpa=206000.0,
        material_nu=0.3,
        material_fy_mpa=355.0,
        material_fu_mpa=470.0,
        equilibrium=eq,
        anchor_stub_member_id="M1",
        external_point_load_N=(0.0, 0.0, 0.0),
    )
    anchor = tmp_path / "N_9_ULS_summary.json"
    anchor.write_text("{}", encoding="utf-8")
    path = _write_abaqus_manifest(
        spec=spec,
        started_utc=utc_now_iso(),
        elapsed_s=2.0,
        inputs=[],
        outputs=[anchor],
        anchor=anchor,
        equilibrium_info={"kind": "free_joint_equilibrium", "gate": "passed",
                          "residual_force_ratio": 0.0001, "tolerance": 0.005},
    )
    manifest = load_manifest(path)
    assert manifest.solver == "Abaqus 2025"
    assert manifest.unit_system == "N-mm-MPa"
    assert "node=N_9" in manifest.notes
    assert manifest.equilibrium["gate"] == "passed"
    assert path.name == "N_9_ULS_summary_run_manifest.json"
    assert json.loads(path.read_text(encoding="utf-8"))["manifest_version"] == "1.0"


def test_run_manifest_type_is_exported() -> None:
    assert RunManifest.model_fields["manifest_version"].default == "1.0"
