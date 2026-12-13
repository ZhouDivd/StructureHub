"""Pydantic schema, GB 50011 helpers, and JSON persistence for YJK 8.1 pre-processing parameters."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

YJK_STRUCTURE_SYSTEMS: list[tuple[int, str]] = [
    (10101, "框架结构 (10101)"),
    (10102, "框架-剪力墙结构 (10102)"),
    (10103, "框架-核心筒结构 (10103)"),
    (10104, "筒中筒结构 (10104)"),
    (10105, "剪力墙结构 (10105)"),
    (10106, "框支剪力墙结构 (10106)"),
    (10107, "板柱-剪力墙结构 (10107)"),
    (10108, "异形柱框架 (10108)"),
    (10109, "异形柱框剪 (10109)"),
    (10113, "钢框架-中心支撑 (10113)"),
    (10114, "钢框架-偏心支撑 (10114)"),
]

YJK_STRUCTURE_MATERIALS: list[tuple[int, str]] = [
    (10301, "钢筋混凝土 (10301)"),
    (10302, "钢与混凝土混合 (10302)"),
    (10303, "钢结构 (10303)"),
    (10304, "砌体结构 (10304)"),
]

YJK_CONSTRUCTION_SIMS: list[tuple[int, str]] = [
    (60103, "施工模拟一 (60103)"),
    (60104, "施工模拟二 (60104)"),
    (60105, "施工模拟三 (60105)"),
    (60102, "一次性加载 (60102)"),
    (60101, "不计算恒载 (60101)"),
]

YJK_SEISMIC_INTENSITIES: list[tuple[int, str]] = [
    (30201, "6度 (0.05g)"),
    (30202, "7度 (0.10g)"),
    (30203, "7度半 (0.15g)"),
    (30204, "8度 (0.20g)"),
    (30205, "8度半 (0.30g)"),
    (30206, "9度 (0.40g)"),
]

YJK_SITE_CLASSES: list[tuple[int, str]] = [
    (30301, "Ⅰ0 类 (30301)"),
    (30302, "Ⅰ1 类 (30302)"),
    (30303, "Ⅱ 类 (30303)"),
    (30304, "Ⅲ 类 (30304)"),
    (30305, "Ⅳ 类 (30305)"),
]

YJK_SEISMIC_GRADES: list[tuple[int, str]] = [
    (70101, "特一级 (70101)"),
    (70102, "一级 (70102)"),
    (70103, "二级 (70103)"),
    (70104, "三级 (70104)"),
    (70105, "四级 (70105)"),
    (70106, "非抗震 (70106)"),
]

YJK_WIND_ROUGHNESS: list[tuple[int, str]] = [
    (20101, "A 类 (20101)"),
    (20102, "B 类 (20102)"),
    (20103, "C 类 (20103)"),
    (20104, "D 类 (20104)"),
]

YJK_STEEL_GRADES: list[tuple[int, str]] = [
    (80201, "Q235 (80201)"),
    (80202, "Q345 (80202)"),
    (80215, "Q355 (80215)"),
    (80203, "Q390 (80203)"),
    (80204, "Q420 (80204)"),
    (80205, "Q460 (80205)"),
]

YJK_ELASTIC_SLAB_LOAD_METHODS: list[tuple[int, str]] = [
    (11801, "平面导荷 (11801)"),
    (11802, "有限元计算 (11802)"),
]

YJK_MEMBRANE_TYPES: list[tuple[int, str]] = [
    (65701, "经典膜元 QA4 (65701)"),
    (65702, "改进膜元 NQ6Star (65702)"),
]

YJK_RIGID_DIAPHRAGM_MODES: list[tuple[int, str]] = [
    (0, "不强制采用刚性楼板假定 (0)"),
    (1, "对所有楼层采用强制刚性楼板假定 (1)"),
    (2, "整体指标计算采用强刚，其它计算非强刚 (2)"),
]

YJK_DAMPING_MODES: list[tuple[int, str]] = [
    (32501, "全楼统一阻尼比 (32501)"),
    (32502, "按材料区分阻尼比 (32502)"),
]

YJK_ECCENTRICITY_METHODS: list[tuple[int, str]] = [
    (31801, "等效扭矩法（传统法）(31801)"),
    (31802, "瑞利-里兹投影反射谱法（新算法）(31802)"),
]

YJK_EIGEN_TYPES: list[tuple[int, str]] = [
    (32402, "Ritz 向量法 (32402)"),
    (32403, "子空间迭代法 (32403)"),
    (32401, "Lanczos 法 (32401)"),
]

YJK_DETAILING_GRADE_ADJUSTS: list[tuple[int, str]] = [
    (0, "不改变 (0)"),
    (1, "提高一级 (1)"),
]

# GB 50011-2010 Table 5.1.4-1 & 5.1.4-2 lookup tables
_TG_TABLE_BY_GROUP: dict[int, dict[int, float]] = {
    1: {30301: 0.20, 30302: 0.25, 30303: 0.35, 30304: 0.45, 30305: 0.65},
    2: {30301: 0.25, 30302: 0.30, 30303: 0.40, 30304: 0.55, 30305: 0.75},
    3: {30301: 0.30, 30302: 0.35, 30303: 0.45, 30304: 0.65, 30305: 0.90},
}

_ALPHA_MAX_BY_INTENSITY: dict[int, tuple[float, float]] = {
    30201: (0.04, 0.28),
    30202: (0.08, 0.50),
    30203: (0.12, 0.72),
    30204: (0.16, 0.90),
    30205: (0.24, 1.20),
    30206: (0.32, 1.40),
}


def compute_gb50011_seismic_params(
    intensity_code: int,
    seismic_group: int,
    site_class_code: int,
) -> tuple[float, float, float]:
    """Return ``(tg_s, alpha_max, alpha_max_rare)`` per GB 50011-2010."""
    group = max(1, min(3, int(seismic_group)))
    tg_s = _TG_TABLE_BY_GROUP[group].get(int(site_class_code), 0.35)
    alpha_max, alpha_rare = _ALPHA_MAX_BY_INTENSITY.get(int(intensity_code), (0.04, 0.28))
    return tg_s, alpha_max, alpha_rare


class YjkPreprocessParams(BaseModel):
    """Structured YJK 8.1 pre-processing parameters mapped to ``tblProjectPara`` & ``tblStdFlrPara``."""

    model_config = ConfigDict(extra="forbid")

    # 1. General & analysis controls
    structure_system: int = 10101
    structure_material: int = 10301
    construction_simulation: int = 60103
    construction_load_step: float = Field(default=1.0, ge=1.0, le=50.0)
    basement_floors: int = Field(default=0, ge=0, le=20)
    fixed_story_no: int = Field(default=0, ge=0, le=50)
    podium_floors: int = Field(default=0, ge=0, le=30)
    transfer_story_no: int = Field(default=0, ge=0, le=100)
    strengthened_story_no: int = Field(default=0, ge=0, le=100)
    base_connect_max_elev_m: float | None = None
    calc_wind_load: bool = True
    calc_seismic_action: bool = True
    rigid_diaphragm: bool = False
    rigid_diaphragm_mode: int = Field(default=2, ge=0, le=2)
    basement_rigid_diaphragm: bool = False
    use_general_code: bool = True
    use_gb50010_2024: bool = True
    horiz_force_angle_deg: float = Field(default=0.0, ge=-360.0, le=360.0)
    coupling_beam_span_height_ratio: float = Field(default=4.0, ge=1.0, le=12.0)
    coupling_beam_conc_same_as_wall: bool = True
    wall_mesh_size_m: float = Field(default=1.0, ge=0.2, le=10.0)
    slab_mesh_size_m: float = Field(default=1.0, ge=0.2, le=10.0)
    short_wall_auto_mesh: bool = True
    elastic_slab_load_method: int = 11801
    membrane_element_type: int = 65701
    beam_end_rigid_zone: bool = True
    col_end_rigid_zone: bool = True
    mid_span_node_slave: bool = False
    beam_elastic_slab_compat: bool = False
    elastic_slab_beam_offset: bool = False
    auto_multi_tower: bool = True
    multi_tower_ignore_basement: bool = False
    multi_tower_ref_story: int = Field(default=0, ge=0, le=200)
    calc_hollow_slab: bool = False
    calc_unreduced_coupling_disp: bool = False
    output_node_disp: bool = False
    deduct_beam_wall_col_overlap_wt: bool = True
    deduct_slab_beam_wall_overlap_wt: bool = False
    seismic_force_all_elastic_slab6: bool = False
    portal_frame_2d_calc: bool = False
    consider_p_delta: bool = False
    p_delta_dead_gamma: float = Field(default=1.30, ge=0.5, le=2.5)
    p_delta_live_gamma: float = Field(default=1.50, ge=0.5, le=2.5)
    consider_infill_wall_stiff: bool = False
    consider_stair_stiff: bool = False
    solver_load_steps: int = Field(default=10, ge=1, le=200)
    solver_max_iterations: int = Field(default=30, ge=1, le=200)
    solver_disp_tol: float = Field(default=0.001, ge=1e-6, le=0.1)
    solver_force_tol: float = Field(default=0.001, ge=1e-6, le=0.1)

    # 2. Seismic & seismic grades
    seismic_intensity: int = 30201
    seismic_group: int = Field(default=1, ge=1, le=3)
    site_class: int = 30302
    frame_seismic_grade: int = 70103
    steel_frame_seismic_grade: int = 70104
    wall_seismic_grade: int = 70104
    modal_count: int = Field(default=9, ge=3, le=200)
    eigen_analysis_type: int = 32402
    modal_count_auto: bool = False
    modal_mass_participation_pct: float = Field(default=90.0, ge=50.0, le=100.0)
    max_modal_count: int = Field(default=150, ge=3, le=500)
    live_load_mass_factor: float = Field(default=0.50, ge=0.0, le=1.0)
    period_reduction_factor: float = Field(default=1.00, ge=0.5, le=1.0)
    damping_mode: int = 32501
    damping_ratio_pct: float = Field(default=5.00, ge=0.5, le=15.0)
    steel_damping_pct: float = Field(default=2.00, ge=0.5, le=15.0)
    concrete_damping_pct: float = Field(default=5.00, ge=0.5, le=15.0)
    src_damping_pct: float = Field(default=5.00, ge=0.5, le=15.0)
    tg_s: float = Field(default=0.25, ge=0.10, le=1.50)
    alpha_max: float = Field(default=0.04, ge=0.01, le=1.50)
    alpha_max_rare: float = Field(default=0.28, ge=0.05, le=3.00)
    vertical_seismic_min_factor: float = Field(default=0.08, ge=0.0, le=1.00)
    accidental_eccentricity: bool = False
    eccentricity_x: float = Field(default=0.05, ge=0.0, le=0.50)
    eccentricity_y: float = Field(default=0.05, ge=0.0, le=0.50)
    eccentricity_method: int = 31801
    bidirectional_torsion: bool = False
    auto_most_unfavorable_seismic: bool = False
    oblique_seismic_angle_deg: float = Field(default=0.0, ge=0.0, le=90.0)
    oblique_seismic_count: int = Field(default=0, ge=0, le=12)
    detailing_seismic_grade_adjust: int = Field(default=0, ge=0, le=1)

    # 3. Wind & stiffness factors
    wind_roughness: int = 20101
    wind_pressure_kn_m2: float = Field(default=0.10, ge=0.0, le=3.0)
    wind_damping_ratio_pct: float = Field(default=5.00, ge=0.5, le=15.0)
    struct_period_x_s: float = Field(default=0.20, ge=0.01, le=20.0)
    struct_period_y_s: float = Field(default=0.20, ge=0.01, le=20.0)
    wind_bearing_amp_factor: float = Field(default=1.00, ge=0.5, le=2.0)
    comfort_wind_pressure_kn_m2: float = Field(default=0.10, ge=0.0, le=3.0)
    comfort_damping_ratio_pct: float = Field(default=2.00, ge=0.5, le=15.0)
    along_wind_vibration: bool = True
    auto_wind_width_depth: bool = True
    cross_wind_vibration: bool = False
    torsion_wind_vibration: bool = False
    beam_stiff_amp_by_code: bool = True
    mid_beam_stiff_amp_limit: float = Field(default=2.00, ge=1.0, le=5.0)
    edge_beam_stiff_amp_limit: float = Field(default=1.50, ge=1.0, le=5.0)
    wall_axial_creep_shrinkage: bool = False
    wall_axial_stiff_factor: float = Field(default=0.60, ge=0.1, le=2.0)
    coupling_beam_stiff_factor_seismic: float = Field(default=0.70, ge=0.1, le=2.0)
    coupling_beam_stiff_factor_wind: float = Field(default=1.00, ge=0.1, le=2.0)

    # 4. Design force adjustments & live load
    shear_weight_ratio_adjust: bool = True
    beam_moment_redistribution: float = Field(default=0.85, ge=0.50, le=1.00)
    beam_torsion_reduction: float = Field(default=0.40, ge=0.10, le=1.00)
    rebar_overstrength_factor: float = Field(default=1.15, ge=1.00, le=2.00)
    weak_story_amplification: float = Field(default=1.25, ge=1.00, le=2.00)
    transfer_member_seismic_amp: float = Field(default=1.00, ge=0.50, le=2.50)
    brace_as_col_angle_deg: float = Field(default=20.0, ge=0.0, le=89.0)
    v02_min_base_shear_ratio: float = Field(default=0.20, ge=0.0, le=1.0)
    v02_max_frame_shear_mult: float = Field(default=1.50, ge=1.0, le=3.0)
    frame_beam_min_mid_moment_ratio: float = Field(default=0.50, ge=0.1, le=1.0)
    non_frame_beam_min_mid_moment_ratio: float = Field(default=0.33, ge=0.1, le=1.0)
    drift_ratio_unit_threshold: float = Field(default=0.0002, ge=0.0, le=0.01)
    live_load_pattern_top_story: int = Field(default=0, ge=0, le=200)

    # 5. Material grades, unit weights & detailing
    col_concrete_grade: str = "C30"
    beam_concrete_grade: str = "C30"
    wall_concrete_grade: str = "C30"
    main_rebar_grade: str = "HRB400"
    stirrup_rebar_grade: str = "HRB400"
    steel_grade: int = 80202
    concrete_unit_weight_kn_m3: float = Field(default=25.0, ge=15.0, le=35.0)
    steel_unit_weight_kn_m3: float = Field(default=78.0, ge=50.0, le=90.0)
    masonry_unit_weight_kn_m3: float = Field(default=22.0, ge=10.0, le=30.0)
    lightweight_conc_unit_weight_kn_m3: float = Field(default=18.5, ge=10.0, le=25.0)
    steel_net_gross_area_ratio: float = Field(default=0.85, ge=0.50, le=1.00)
    beam_cover_mm: int = Field(default=30, ge=10, le=100)
    col_cover_mm: int = Field(default=40, ge=10, le=120)
    beam_stirrup_spacing_mm: int = Field(default=100, ge=50, le=500)
    col_stirrup_spacing_mm: int = Field(default=100, ge=50, le=500)
    wall_horiz_rebar_max_spacing_mm: int = Field(default=200, ge=50, le=500)
    wall_vert_min_rebar_ratio_pct: float = Field(default=0.30, ge=0.10, le=2.00)
    wall_horiz_min_rebar_ratio_pct: float = Field(default=0.20, ge=0.10, le=2.00)
    flexural_axial_ratio_limit: float = Field(default=0.40, ge=0.05, le=1.00)

    # 6. Load combination partial & combination factors
    importance_factor: float = Field(default=1.00, ge=0.80, le=1.50)
    dead_gamma: float = Field(default=1.30, ge=0.90, le=2.00)
    live_gamma: float = Field(default=1.50, ge=0.90, le=2.00)
    live_psi_c: float = Field(default=0.70, ge=0.0, le=1.00)
    live_psi_f: float = Field(default=0.60, ge=0.0, le=1.00)
    live_psi_q: float = Field(default=0.50, ge=0.0, le=1.00)
    live_service_life_factor: float = Field(default=1.00, ge=0.50, le=1.50)
    wind_gamma: float = Field(default=1.50, ge=0.50, le=2.00)
    wind_psi_c: float = Field(default=0.60, ge=0.0, le=1.00)
    wind_psi_f: float = Field(default=0.40, ge=0.0, le=1.00)
    wind_in_seismic_comb: bool = False
    seismic_horiz_gamma: float = Field(default=1.40, ge=0.50, le=2.00)
    gravity_gamma: float = Field(default=1.30, ge=0.50, le=2.00)

    # 7. Basement & soil interaction
    soil_m_coeff_mn_m4: float = Field(default=10.0, ge=0.0, le=500.0)
    basement_ext_wall_cover_mm: int = Field(default=35, ge=15, le=100)
    basement_no_soil_floors: int = Field(default=0, ge=0, le=20)
    backfill_unit_weight_kn_m3: float = Field(default=18.0, ge=10.0, le=25.0)
    backfill_lateral_coeff: float = Field(default=0.50, ge=0.0, le=1.50)
    outdoor_ground_elev_m: float = Field(default=-0.35, ge=-50.0, le=50.0)
    groundwater_elev_m: float = Field(default=-2.00, ge=-100.0, le=50.0)
    outdoor_surcharge_kn_m2: float = Field(default=10.0, ge=0.0, le=200.0)

    # 8. Advanced raw YDB overrides
    extra_project_paras: dict[int, str] = Field(default_factory=dict)
    extra_std_flr_paras: dict[int, str] = Field(default_factory=dict)

    @classmethod
    def from_input(cls, raw: YjkPreprocessParams | dict[str, Any] | str | Path) -> YjkPreprocessParams:
        """Coerce a dict, JSON string, or file path into ``YjkPreprocessParams``."""
        if isinstance(raw, cls):
            return raw
        if isinstance(raw, dict):
            return cls.model_validate(raw)
        if isinstance(raw, Path):
            return cls.model_validate_json(raw.read_text(encoding="utf-8"))
        text = str(raw).strip()
        if text.startswith("{"):
            return cls.model_validate_json(text)
        p = Path(text)
        return cls.model_validate_json(p.read_text(encoding="utf-8"))


def save_yjk_params(params: YjkPreprocessParams | dict[str, Any], path: str | Path) -> Path:
    """Serialize ``YjkPreprocessParams`` to UTF-8 JSON and return the resolved path."""
    obj = YjkPreprocessParams.from_input(params)
    out = Path(path).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(obj.model_dump(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return out


def load_yjk_params(path: str | Path) -> YjkPreprocessParams:
    """Load ``YjkPreprocessParams`` from a JSON file."""
    return YjkPreprocessParams.from_input(Path(path))


__all__ = [
    "YJK_CONSTRUCTION_SIMS",
    "YJK_SEISMIC_GRADES",
    "YJK_SEISMIC_INTENSITIES",
    "YJK_SITE_CLASSES",
    "YJK_STEEL_GRADES",
    "YJK_STRUCTURE_MATERIALS",
    "YJK_STRUCTURE_SYSTEMS",
    "YJK_WIND_ROUGHNESS",
    "YjkPreprocessParams",
    "compute_gb50011_seismic_params",
    "load_yjk_params",
    "save_yjk_params",
]
