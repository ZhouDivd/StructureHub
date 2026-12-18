"""Pydantic v2 models matching schemas/usm.schema.json (USM v0.1)."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Meta(_StrictModel):
    usm_version: Literal["0.1"] = "0.1"
    project: str
    units: Literal["kN_m_C"] = "kN_m_C"
    source: str = "structai"
    created_by: str = "structai-hub"


class Material(_StrictModel):
    id: str
    type: Literal["concrete", "steel", "other"]
    grade: str
    e: float = Field(gt=0.0)
    nu: float = Field(ge=0.0, le=0.5)
    density: float = Field(ge=0.0)
    fy: float | None = None
    fc: float | None = None


class Section(_StrictModel):
    id: str
    shape: Literal["rect", "i_section", "pipe", "box", "slab", "wall", "tapered", "user"]
    dims: dict[str, float]
    material_id: str


class Node(_StrictModel):
    id: str
    xyz: tuple[float, float, float]
    restraint: tuple[bool, bool, bool, bool, bool, bool] = (
        False,
        False,
        False,
        False,
        False,
        False,
    )
    tags: list[str] = Field(default_factory=list)


class LocalAxes(_StrictModel):
    e1: tuple[float, float, float]
    e2: tuple[float, float, float]
    e3: tuple[float, float, float]


class Member(_StrictModel):
    id: str
    i_node: str
    j_node: str
    section_id: str
    role: Literal["column", "beam", "brace", "truss", "other"]
    local_axes: LocalAxes
    beta: float = 0.0
    releases_i: tuple[bool, bool, bool, bool, bool, bool] = (
        False,
        False,
        False,
        False,
        False,
        False,
    )
    releases_j: tuple[bool, bool, bool, bool, bool, bool] = (
        False,
        False,
        False,
        False,
        False,
        False,
    )
    cardinal_point: int = Field(default=10, ge=1, le=11)
    offset_local: tuple[float, float, float] = (0.0, 0.0, 0.0)
    group: str | None = None


class Area(_StrictModel):
    id: str
    node_ids: list[str] = Field(min_length=3)
    type: Literal["slab", "wall", "membrane"]
    thickness: float = Field(gt=0.0)
    material_id: str
    section_id: str | None = None


class LoadPattern(_StrictModel):
    id: str
    type: Literal["dead", "live", "wind", "seismic", "temperature", "other"]
    self_weight_factor: float = Field(ge=0.0)


class PointLoad(_StrictModel):
    node_id: str
    pattern: str
    forces: tuple[float, float, float, float, float, float]


class LineLoad(_StrictModel):
    member_id: str
    pattern: str
    direction: str = "gravity"
    val_i: float
    val_j: float
    dist_i: float = Field(default=0.0, ge=0.0, le=1.0)
    dist_j: float = Field(default=1.0, ge=0.0, le=1.0)
    source_tag: str = ""


class SlabLineLoad(_StrictModel):
    area_id: str
    pattern: str
    direction: str = "gravity"
    p1: tuple[float, float]
    p2: tuple[float, float]
    val_i: float
    val_j: float
    width: float = Field(default=0.2, gt=0.0)
    source_tag: str = ""


class AreaLoad(_StrictModel):
    area_id: str
    pattern: str
    direction: str = "gravity"
    value: float


class TemperatureLoad(_StrictModel):
    target_type: Literal["member", "area"]
    target_id: str
    pattern: str
    delta_t_c: float
    load_type: Literal["uniform", "grad_2", "grad_3"] = "uniform"


class Loads(_StrictModel):
    point: list[PointLoad] = Field(default_factory=list)
    line: list[LineLoad] = Field(default_factory=list)
    slab_line: list[SlabLineLoad] = Field(default_factory=list)
    area: list[AreaLoad] = Field(default_factory=list)
    temperature: list[TemperatureLoad] = Field(default_factory=list)


class Combination(_StrictModel):
    id: str
    factors: dict[str, float]
    code: str | None = None
    is_envelope: bool = False


class ModalResult(_StrictModel):
    mode: int = Field(ge=1)
    period_s: float = Field(ge=0.0)
    frequency_hz: float = Field(ge=0.0)


class ReactionResult(_StrictModel):
    fx: float
    fy: float
    fz: float
    mx: float
    my: float
    mz: float


class DisplacementResult(_StrictModel):
    u1: float
    u2: float
    u3: float
    r1: float
    r2: float
    r3: float


class MemberForceResult(_StrictModel):
    stations: list[float]
    p: list[float]
    v2: list[float]
    v3: list[float]
    t: list[float]
    m2: list[float]
    m3: list[float]


class StoryDriftResult(_StrictModel):
    story: str
    direction: str
    drift: float
    label: str = ""
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0


class BucklingResult(_StrictModel):
    case_name: str
    mode: int = Field(ge=1)
    factor: float


class SteelDesignResult(_StrictModel):
    design_section: str = ""
    status: str = ""
    pmm_combo: str = ""
    pmm_ratio: float = 0.0
    p_ratio: float = 0.0
    m_maj_ratio: float = 0.0
    m_min_ratio: float = 0.0
    v_maj_combo: str = ""
    v_maj_ratio: float = 0.0
    v_min_combo: str = ""
    v_min_ratio: float = 0.0


class ConcreteDesignResult(_StrictModel):
    role: str = ""
    governing_combo: str = ""
    as_top_cm2: float = 0.0
    as_bot_cm2: float = 0.0
    as_col_cm2: float = 0.0
    pmm_ratio: float = 0.0
    av_maj_cm2_per_m: float = 0.0
    error_summary: str = ""
    warning_summary: str = ""


class AnalysisOptions(_StrictModel):
    p_delta: bool = False
    p_delta_factors: dict[str, float] = Field(
        default_factory=lambda: {"DEAD": 1.2, "LIVE": 0.5}
    )
    p_delta_large_disp: bool = False
    buckling: bool = False
    buckling_modes: int = Field(default=6, ge=1)
    buckling_factors: dict[str, float] = Field(
        default_factory=lambda: {"DEAD": 1.0, "LIVE": 1.0}
    )
    run_steel_design: bool = False
    steel_design_code: str = ""
    run_concrete_design: bool = False
    concrete_design_code: str = ""


class UsmResults(_StrictModel):
    modal: list[ModalResult] = Field(default_factory=list)
    base_reactions: dict[str, ReactionResult] = Field(default_factory=dict)
    node_displacements: dict[str, dict[str, DisplacementResult]] = Field(default_factory=dict)
    member_forces: dict[str, dict[str, MemberForceResult]] = Field(default_factory=dict)
    story_drifts: dict[str, list[StoryDriftResult]] = Field(default_factory=dict)
    buckling: list[BucklingResult] = Field(default_factory=list)
    steel_design: dict[str, SteelDesignResult] = Field(default_factory=dict)
    concrete_design: dict[str, ConcreteDesignResult] = Field(default_factory=dict)


class StoryDef(_StrictModel):
    no: int = Field(ge=1)
    name: str = Field(min_length=1)
    std_floor_no: int = Field(ge=1)
    bottom_z: float
    height: float = Field(gt=0.0)
    is_basement: bool = False

    @property
    def top_z(self) -> float:
        return round(self.bottom_z + self.height, 6)


class SceneAsset(_StrictModel):
    id: str
    name: str
    source_format: Literal["3dm", "rhino_live", "glb", "gltf", "obj", "stl", "other"] = "glb"
    asset_path: str
    category: Literal[
        "facade", "curtain_wall", "interior", "terrain", "stairs", "prop", "custom"
    ] = "facade"
    offset_xyz: tuple[float, float, float] = (0.0, 0.0, 0.0)
    rotation_z_deg: float = 0.0
    scale: float = Field(default=1.0, gt=0.0)
    opacity: float = Field(default=1.0, ge=0.05, le=1.0)
    visible: bool = True
    collision: Literal["none", "solid", "floor"] = "none"
    triangle_count: int = Field(default=0, ge=0)
    bounds_m: list[float] | None = None


class UsmModel(_StrictModel):
    meta: Meta
    materials: list[Material] = Field(default_factory=list)
    sections: list[Section] = Field(default_factory=list)
    nodes: list[Node] = Field(default_factory=list)
    members: list[Member] = Field(default_factory=list)
    areas: list[Area] = Field(default_factory=list)
    load_patterns: list[LoadPattern] = Field(default_factory=list)
    loads: Loads = Field(default_factory=Loads)
    combinations: list[Combination] = Field(default_factory=list)
    analysis_options: AnalysisOptions | None = None
    results: UsmResults | None = None
    scene_assets: list[SceneAsset] = Field(default_factory=list)
    stories: list[StoryDef] = Field(default_factory=list)


def load_usm(path: Path | str) -> UsmModel:
    """Read and parse a USM JSON file."""
    return UsmModel.model_validate_json(Path(path).read_text(encoding="utf-8"))


def save_usm(model: UsmModel, path: Path | str) -> None:
    """Serialize a USM model to formatted UTF-8 JSON."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(model.model_dump_json(indent=2), encoding="utf-8")
