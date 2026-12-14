"""Data models, constants, and equilibrium gate helpers for Abaqus joint handoff."""

from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field

BALANCE_TOLERANCE = 0.005
"""Maximum allowed free-joint residual force ratio before a handoff may be solved."""

# Reasons a joint is exempt from the free-joint residual gate.
EXEMPTION_ATTACHED_AREAS = "attached_areas"
EXEMPTION_RESTRAINED_NODE = "restrained_node"

_GOVERNING_ALIASES = frozenset({"", "__governing__", "governing"})
_DEFAULT_CASE_PRIORITY = (
    "ULS_1.3D_1.5L",
    "ULS_1.3D_1.5W",
    "WIND_X",
    "EX",
    "EY",
    "SLS_1.0D_1.0L",
    "LIVE",
    "LL",
    "DEAD",
    "DL",
)


class JointType(str, Enum):
    """Supported Abaqus local structural joint templates."""

    WELDED_HOLLOW_SPHERE = "welded_hollow_sphere"
    TUBULAR_CH_BRACE = "tubular_ch_brace"
    BEAM_COLUMN_BOX = "beam_column_box"
    CONCRETE_SOLID = "concrete_solid"


class StubLoad(BaseModel):
    """Statically equivalent loads and local orientation for one connected member stub."""

    member_id: str
    end: Literal["i", "j"]
    role: str
    section_id: str
    shape: str
    dims_mm: dict[str, float]
    material_id: str
    direction_global: tuple[float, float, float]
    local_e1: tuple[float, float, float]
    local_e2: tuple[float, float, float]
    local_e3: tuple[float, float, float]
    station_m: float
    stub_length_mm: float
    forces_local_kN_kNm: dict[str, float]
    force_on_joint_global_N: tuple[float, float, float]
    moment_on_joint_global_Nmm: tuple[float, float, float]
    force_at_stub_end_N: tuple[float, float, float]
    moment_at_stub_end_Nmm: tuple[float, float, float]


class EquilibriumCheck(BaseModel):
    """Force and moment equilibrium residual summary at the extracted joint center."""

    sum_member_force_N: tuple[float, float, float]
    external_point_load_N: tuple[float, float, float]
    residual_force_N: tuple[float, float, float]
    residual_force_ratio: float
    sum_member_moment_Nmm: tuple[float, float, float]
    external_point_moment_Nmm: tuple[float, float, float]
    residual_moment_Nmm: tuple[float, float, float]
    residual_moment_ratio: float
    has_attached_areas: bool
    is_balanced: bool
    is_restrained: bool = False
    exemption_reason: str | None = None
    tolerance: float = BALANCE_TOLERANCE


class JointHandoffSpec(BaseModel):
    """Complete submodel handoff package in Abaqus ``N-mm-MPa`` engineering units."""

    project: str
    node_id: str
    joint_type: JointType
    case_name: str
    node_xyz_m: tuple[float, float, float]
    node_xyz_mm: tuple[float, float, float]
    unit_system: Literal["N-mm-MPa"] = "N-mm-MPa"
    material_e_mpa: float
    material_nu: float
    material_fy_mpa: float
    material_fu_mpa: float
    geometry_params_mm: dict[str, float] = Field(default_factory=dict)
    stubs: list[StubLoad] = Field(default_factory=list)
    equilibrium: EquilibriumCheck
    anchor_stub_member_id: str
    external_point_load_N: tuple[float, float, float]
    external_point_moment_Nmm: tuple[float, float, float] = (0.0, 0.0, 0.0)


def equilibrium_exemption(eq: EquilibriumCheck) -> str | None:
    """Return the exemption reason for a joint, including legacy specs without the field."""
    if eq.exemption_reason:
        return eq.exemption_reason
    if eq.has_attached_areas:
        return EXEMPTION_ATTACHED_AREAS
    if eq.is_restrained:
        return EXEMPTION_RESTRAINED_NODE
    return None


def equilibrium_blocker(spec: JointHandoffSpec) -> str | None:
    """Return why ``spec`` must not be sent to Abaqus, or ``None`` when it is solvable.

    Free joints (no attached areas, no support restraint) must close their 6-component
    force balance to within ``EquilibriumCheck.tolerance`` (default 0.5%). Joints with
    attached areas are exempt because slab/wall forces are not part of the member-force
    summation; restrained joints are exempt because support reactions close the balance.
    """
    eq = spec.equilibrium
    if equilibrium_exemption(eq) is not None:
        return None
    if eq.residual_force_ratio <= eq.tolerance:
        return None
    return (
        f"Joint handoff '{spec.node_id}' (case '{spec.case_name}') is NOT in equilibrium: "
        f"free-joint residual force ratio {eq.residual_force_ratio:.4%} exceeds the "
        f"{eq.tolerance:.2%} tolerance (residual moment ratio {eq.residual_moment_ratio:.4%}). "
        "Solve aborted before Abaqus launch. Check the global model results, member releases, "
        "rigid-end offsets and the selected load case, then re-extract the handoff."
    )


def assert_handoff_solvable(spec: JointHandoffSpec) -> None:
    """Raise ``ValueError`` if the handoff violates the free-joint equilibrium invariant."""
    reason = equilibrium_blocker(spec)
    if reason is not None:
        raise ValueError(reason)
