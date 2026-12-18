"""Data models, constants, and scalar/geometry parsing helpers for YDB import."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field

from structai.usm.materials_gb import gb_concrete, gb_steel
from structai.usm.schema import Material
from structai.yjk.sqlite_utils import decode_sqlite_text

_MM_TO_M = 0.001
_MIN_DIM_M = 0.001
_MIN_LEN_M = 1.0e-4
_MIN_SLAB_AREA_M2 = 1.0e-4
_BASE_Z_TOL_M = 0.05
_FULL_RESTRAINT = (True, True, True, True, True, True)
_PINNED_END_RELEASE = (False, False, False, False, True, True)

_PROJECT_PARA_INT_MAP: dict[int, str] = {
    104: "basement_floors",
    301: "seismic_group",
    302: "intensity",
    303: "site_class",
    308: "modal_count",
    318: "eccentricity_method",
    323: "max_modal_count",
    324: "eigen_analysis_type",
    325: "damping_mode",
    701: "rc_frame_grade",
    702: "steel_frame_grade",
    703: "shear_wall_grade",
    704: "detailing_seismic_grade_adjust",
}

_PROJECT_PARA_BOOL_MAP: dict[int, str] = {
    304: "accidental_eccentricity",
    307: "bidirectional_torsion",
    317: "auto_most_unfavorable_seismic",
    319: "modal_count_auto",
}

_PROJECT_PARA_FLOAT_MAP: dict[int, str] = {
    305: "eccentricity_x",
    306: "eccentricity_y",
    309: "live_load_mass_factor",
    310: "period_reduction_factor",
    311: "damping_ratio_pct",
    312: "tg_s",
    313: "alpha_max",
    314: "alpha_max_rare",
    320: "vertical_seismic_min_factor",
    321: "modal_mass_participation_pct",
}


class YdbImportIndex(BaseModel):
    """Cross-reference index between YDB IDs/story numbers and imported USM IDs."""

    member_by_story_kind_no: dict[tuple[int, str, int], str] = Field(default_factory=dict)
    member_by_stdflr_segid: dict[tuple[int, int], str] = Field(default_factory=dict)
    area_by_stdflr_slabid: dict[tuple[int, int], str] = Field(default_factory=dict)
    node_by_story_joint_no: dict[tuple[int, int], str] = Field(default_factory=dict)
    node_by_stdflr_jtid: dict[tuple[int, int], str] = Field(default_factory=dict)
    story_top_m_by_no: dict[int, float] = Field(default_factory=dict)
    story_name_by_no: dict[int, str] = Field(default_factory=dict)


class YdbImportReport(BaseModel):
    """Summary report produced by :func:`import_ydb_model`."""

    ok: bool = True
    model_ydb_path: str
    calc_ydb_path: str | None = None
    design_dir: str | None = None
    story_count: int = 0
    node_count: int = 0
    member_count: int = 0
    column_count: int = 0
    beam_count: int = 0
    brace_count: int = 0
    wall_count: int = 0
    slab_count: int = 0
    hole_count: int = 0
    section_count: int = 0
    load_count: int = 0
    release_count: int = 0
    combination_count: int = 0
    design_result_count: int = 0
    result_source: str = "none"
    result_cases: list[str] = Field(default_factory=list)
    result_member_count: int = 0
    preprocess_params: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)


@dataclass(frozen=True)
class _NaturalFloor:
    """Resolved natural story floor record from ``tblFloor`` + ``tblStdFlr``."""

    no: int
    std_flr_id: int
    name: str
    bot_m: float
    height_m: float
    top_m: float
    std_floor_no: int = 1
    is_basement: bool = False


@dataclass(frozen=True)
class _YdbJoint:
    """Joint record from ``tblJoint`` in YJK millimeter coordinates."""

    id: int
    no: int
    std_flr_id: int
    x_mm: float
    y_mm: float
    hdiff_mm: float


def _as_int(val: Any, default: int = 0) -> int:
    if val is None or val == "":
        return default
    try:
        return int(round(float(val)))
    except (TypeError, ValueError):
        return default


def _as_float(val: Any, default: float = 0.0) -> float:
    if val is None or val == "":
        return default
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def _is_yjk_inherit_sentinel(value: float) -> bool:
    """Return True when a numeric YDB cell uses YJK's ``9999`` inherit-floor-default marker."""
    return value >= 9000.0


def _parse_csv_tokens(raw: Any) -> list[str]:
    if raw is None:
        return []
    text = decode_sqlite_text(raw) if isinstance(raw, (bytes, bytearray)) else str(raw)
    return [tok.strip() for tok in text.split(",") if tok.strip()]


def _parse_grade(
    raw: object,
    prefix: str,
    low: float,
    high: float,
) -> str | None:
    if raw is None:
        return None
    text = (
        decode_sqlite_text(raw) if isinstance(raw, (bytes, bytearray)) else str(raw)
    ).strip()
    if not text:
        return None
    token = text.split(",")[0].strip().lstrip("#").strip()
    if not token:
        return None
    match = re.fullmatch(rf"[{prefix.upper()}{prefix.lower()}]\s*(\d+(?:\.\d+)?)", token)
    if match:
        val = float(match.group(1))
    else:
        try:
            val = abs(float(token))
        except ValueError:
            return None
    if val == 9999 or not (low <= val <= high):
        return None
    return f"{prefix.upper()}{int(round(val))}"


def _parse_concrete_grade(raw: object) -> str | None:
    """Parse a YJK concrete grade from ``#C40``, ``C40``, or numeric values like ``-50.0``."""
    return _parse_grade(raw, "C", 15.0, 80.0)


def _parse_steel_grade(raw: object) -> str | None:
    """Parse a YJK steel grade from ``#Q355``, ``Q355``, or numeric values like ``355``."""
    return _parse_grade(raw, "Q", 200.0, 550.0)


def _parse_csv_floats(raw: Any) -> list[float]:
    values: list[float] = []
    for tok in _parse_csv_tokens(raw):
        try:
            values.append(float(tok))
        except ValueError:
            continue
    return values


def _unique_id(base: str, used: set[str]) -> str:
    candidate = base
    suffix = 2
    while candidate in used:
        candidate = f"{base}_{suffix}"
        suffix += 1
    used.add(candidate)
    return candidate


def _mm_label(val_m: float) -> str:
    return str(int(round(val_m * 1000.0)))


def _polygon_area_xy(pts: list[tuple[float, float, float]]) -> float:
    n = len(pts)
    if n < 3:
        return 0.0
    acc = 0.0
    for i in range(n):
        j = (i + 1) % n
        acc += pts[i][0] * pts[j][1] - pts[j][0] * pts[i][1]
    return 0.5 * abs(acc)


def _dedupe_consecutive_pts(
    pts: list[tuple[float, float, float]],
    tol: float = 1.0e-4,
) -> list[tuple[float, float, float]]:
    cleaned: list[tuple[float, float, float]] = []
    for pt in pts:
        if not cleaned or math.dist(cleaned[-1], pt) > tol:
            cleaned.append(pt)
    if len(cleaned) > 1 and math.dist(cleaned[0], cleaned[-1]) <= tol:
        cleaned.pop()
    return cleaned


def _ensure_material(
    grade: str,
    mat_type: str,
    materials: list[Material],
    material_map: dict[str, Material],
) -> Material:
    """Return an existing USM material or synthesize/lookup a GB grade material."""
    key = grade.strip().upper()
    existing = material_map.get(key)
    if existing is not None:
        return existing
    if mat_type == "concrete":
        try:
            mat = gb_concrete(key, material_id=key)
        except ValueError:
            num = _as_float(re.sub(r"[^0-9.]", "", key), 35.0)
            e_val = (100000.0 / (2.2 + 34.7 / max(num, 15.0))) * 1000.0
            fc_val = max(7.2, 0.48 * num) * 1000.0
            mat = Material(
                id=key,
                type="concrete",
                grade=key,
                e=round(e_val, 1),
                nu=0.2,
                density=25.0,
                fc=round(fc_val, 1),
            )
    else:
        try:
            mat = gb_steel(key, material_id=key)
        except ValueError:
            num = _as_float(re.sub(r"[^0-9.]", "", key), 355.0)
            mat = Material(
                id=key,
                type="steel",
                grade=key,
                e=2.06e8,
                nu=0.3,
                density=78.5,
                fy=num * 1000.0,
            )
    materials.append(mat)
    material_map[key] = mat
    return mat
