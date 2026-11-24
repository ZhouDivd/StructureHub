"""Hard-gate tests for the Abaqus free-joint equilibrium invariant and ASCII staging."""

from __future__ import annotations

from pathlib import Path

import pytest

from structai.abaqus import (
    AbaqusJointRunner,
    EquilibriumCheck,
    JointHandoffSpec,
    JointType,
    assert_handoff_solvable,
    equilibrium_blocker,
    equilibrium_exemption,
    load_handoff_spec,
)

_REPO_ROOT = Path(__file__).resolve().parents[3]


def _equilibrium(
    ratio: float,
    *,
    has_areas: bool = False,
    is_restrained: bool = False,
    exemption: str | None = None,
) -> EquilibriumCheck:
    return EquilibriumCheck(
        sum_member_force_N=(0.0, 0.0, 0.0),
        external_point_load_N=(0.0, 0.0, 0.0),
        residual_force_N=(0.0, 0.0, 0.0),
        residual_force_ratio=ratio,
        sum_member_moment_Nmm=(0.0, 0.0, 0.0),
        external_point_moment_Nmm=(0.0, 0.0, 0.0),
        residual_moment_Nmm=(0.0, 0.0, 0.0),
        residual_moment_ratio=ratio,
        has_attached_areas=has_areas,
        is_balanced=True,
        is_restrained=is_restrained,
        exemption_reason=exemption,
    )


def _spec(eq: EquilibriumCheck) -> JointHandoffSpec:
    return JointHandoffSpec(
        project="GateTest",
        node_id="N_1",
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


def test_free_joint_within_tolerance_is_solvable() -> None:
    spec = _spec(_equilibrium(0.004))
    assert equilibrium_blocker(spec) is None
    assert_handoff_solvable(spec)


def test_free_joint_exactly_at_tolerance_is_solvable() -> None:
    assert_handoff_solvable(_spec(_equilibrium(0.005)))


def test_free_joint_above_tolerance_is_blocked_with_detail() -> None:
    spec = _spec(_equilibrium(0.02))
    with pytest.raises(ValueError) as excinfo:
        assert_handoff_solvable(spec)
    message = str(excinfo.value)
    assert "N_1" in message
    assert "2.0000%" in message
    assert "Solve aborted before Abaqus launch" in message


def test_attached_areas_are_exempt_and_reason_recorded() -> None:
    spec = _spec(_equilibrium(0.5, has_areas=True, exemption="attached_areas"))
    assert_handoff_solvable(spec)
    assert equilibrium_exemption(spec.equilibrium) == "attached_areas"


def test_restrained_node_is_exempt() -> None:
    spec = _spec(_equilibrium(0.5, is_restrained=True, exemption="restrained_node"))
    assert_handoff_solvable(spec)
    assert equilibrium_exemption(spec.equilibrium) == "restrained_node"


def test_legacy_spec_without_exemption_field_still_exempt_by_areas() -> None:
    eq = _equilibrium(0.5, has_areas=True)
    eq.exemption_reason = None
    assert_handoff_solvable(_spec(eq))
    assert equilibrium_exemption(eq) == "attached_areas"


def test_runner_rejects_unbalanced_spec_before_locating_solver(tmp_path: Path) -> None:
    runner = AbaqusJointRunner(abaqus_exe=r"D:\does\not\exist\abq2025.bat", staging_root=tmp_path)
    with pytest.raises(ValueError, match="NOT in equilibrium"):
        runner.run(_spec(_equilibrium(0.03)), tmp_path / "out")


def test_runner_rejects_non_ascii_staging_root(tmp_path: Path) -> None:
    runner = AbaqusJointRunner(staging_root=tmp_path / "中文暂存")
    with pytest.raises(ValueError, match="pure-ASCII"):
        runner.run(_spec(_equilibrium(0.001)), tmp_path / "out")


def test_shipped_real_handoff_passes_gate() -> None:
    path = _REPO_ROOT / "output" / "abaqus" / "grid_10x10_ws_joint" / "handoff_spec.json"
    if not path.is_file():
        pytest.skip("Real Abaqus handoff artifact not present")
    spec = load_handoff_spec(path)
    assert_handoff_solvable(spec)
    assert equilibrium_exemption(spec.equilibrium) is None
    assert spec.equilibrium.residual_force_ratio < 0.005
