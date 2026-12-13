"""Import YJK 8.1 (盈建科) ``.ydb`` SQLite models into StructAI USM (``kN_m_C``)."""

from __future__ import annotations

import contextlib
import math
import re
import sqlite3
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from structai.usm.axes import compute_csi_axes
from structai.usm.materials_gb import gb_concrete, gb_steel
from structai.usm.schema import (
    Area,
    AreaLoad,
    LineLoad,
    LoadPattern,
    Loads,
    Material,
    Member,
    Meta,
    Node,
    PointLoad,
    Section,
    UsmModel,
)
from structai.yjk.sqlite_utils import (
    decode_sqlite_text,
    fetch_rows_dict,
    list_tables,
    open_ydb_readonly,
)

_MM_TO_M = 0.001
_MIN_DIM_M = 0.001
_MIN_LEN_M = 1.0e-4
_MIN_SLAB_AREA_M2 = 1.0e-4
_BASE_Z_TOL_M = 0.05
_FULL_RESTRAINT = (True, True, True, True, True, True)
_PINNED_END_RELEASE = (False, False, False, False, True, True)

_PROJECT_PARA_INT_MAP: dict[int, str] = {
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
    no: int
    std_flr_id: int
    name: str
    bot_m: float
    height_m: float
    top_m: float


@dataclass(frozen=True)
class _YdbJoint:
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


def _parse_concrete_grade(raw: object) -> str | None:
    """Parse a YJK concrete grade from ``#C40``, ``C40``, or numeric values like ``-50.0``."""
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
    match = re.fullmatch(r"[Cc]\s*(\d+(?:\.\d+)?)", token)
    if match:
        val = float(match.group(1))
    else:
        try:
            val = abs(float(token))
        except ValueError:
            return None
    if val == 9999 or not (15.0 <= val <= 80.0):
        return None
    return f"C{int(round(val))}"


def _parse_steel_grade(raw: object) -> str | None:
    """Parse a YJK steel grade from ``#Q355``, ``Q355``, or numeric values like ``355``."""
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
    match = re.fullmatch(r"[Qq]\s*(\d+(?:\.\d+)?)", token)
    if match:
        val = float(match.group(1))
    else:
        try:
            val = abs(float(token))
        except ValueError:
            return None
    if val == 9999 or not (200.0 <= val <= 550.0):
        return None
    return f"Q{int(round(val))}"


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


def _parse_frame_section(
    role: str,
    row: dict[str, Any],
    used_ids: set[str],
) -> Section:
    mat_code = _as_int(row.get("mat"), 6)
    material_id = "Q355" if mat_code == 5 else "C35"
    kind = _as_int(row.get("kind"), 1)
    tokens = _parse_csv_floats(row.get("shapeval"))
    if tokens and kind == 0:
        kind = _as_int(tokens[0], 1)

    col_b_m = _as_float(row.get("b")) * _MM_TO_M
    col_h_m = _as_float(row.get("h")) * _MM_TO_M
    raw_name = str(row.get("name") or "").strip()

    shape = "rect"
    dims: dict[str, float] = {"b": 0.4, "h": 0.6}
    default_id = "SEC_400x600"

    if kind == 1:
        b_m = tokens[1] * _MM_TO_M if len(tokens) > 2 else col_b_m
        h_m = tokens[2] * _MM_TO_M if len(tokens) > 2 else col_h_m
        if b_m <= _MIN_DIM_M or h_m <= _MIN_DIM_M:
            b_m, h_m = (0.4, 0.6)
        dims = {"b": b_m, "h": h_m}
        prefix = {"col": "COL", "beam": "BM", "brace": "BR"}.get(role, "RECT")
        default_id = f"{prefix}{_mm_label(b_m)}x{_mm_label(h_m)}"
    elif kind == 2:
        tw = tokens[1] * _MM_TO_M if len(tokens) > 4 else 0.0
        h = tokens[2] * _MM_TO_M if len(tokens) > 4 else 0.0
        bf = tokens[3] * _MM_TO_M if len(tokens) > 4 else 0.0
        tf = tokens[4] * _MM_TO_M if len(tokens) > 4 else 0.0
        if min(tw, h, bf, tf) > _MIN_DIM_M:
            shape = "i_section"
            dims = {"h": h, "bf": bf, "tw": tw, "tf": tf}
            default_id = (
                f"H{_mm_label(h)}x{_mm_label(bf)}x{_mm_label(tw)}x{_mm_label(tf)}"
            )
    elif kind == 3:
        d_m = tokens[1] * _MM_TO_M if len(tokens) > 1 else col_b_m
        if d_m > _MIN_DIM_M:
            # USM Section.shape permits "pipe" (solid circular rod via tw=0.5*od).
            shape = "pipe"
            dims = {"od": d_m, "tw": 0.5 * d_m}
            default_id = f"CIR{_mm_label(d_m)}"
    elif kind == 7:
        b = tokens[1] * _MM_TO_M if len(tokens) > 4 else 0.0
        h = tokens[2] * _MM_TO_M if len(tokens) > 4 else 0.0
        tf = tokens[3] * _MM_TO_M if len(tokens) > 4 else 0.0
        tw = tokens[4] * _MM_TO_M if len(tokens) > 4 else 0.0
        if min(b, h, tf, tw) > _MIN_DIM_M:
            shape = "box"
            dims = {"b": b, "h": h, "tw": tw, "tf": tf}
            default_id = f"BOX{_mm_label(b)}x{_mm_label(h)}x{_mm_label(tw)}"
    elif kind == 8:
        od = tokens[1] * _MM_TO_M if len(tokens) > 1 else col_b_m
        id_m = tokens[2] * _MM_TO_M if len(tokens) > 2 else 0.0
        tw = max(0.002, 0.5 * (od - id_m)) if od > id_m else 0.002
        if od > _MIN_DIM_M and tw > _MIN_DIM_M:
            shape = "pipe"
            dims = {"od": od, "tw": tw}
            default_id = f"PIPE{_mm_label(od)}x{_mm_label(tw)}"
    elif col_b_m > _MIN_DIM_M and col_h_m > _MIN_DIM_M:
        dims = {"b": col_b_m, "h": col_h_m}
        prefix = {"col": "COL", "beam": "BM", "brace": "BR"}.get(role, "RECT")
        default_id = f"{prefix}{_mm_label(col_b_m)}x{_mm_label(col_h_m)}"

    dims = {k: round(v, 6) for k, v in dims.items()}
    sec_id = _unique_id(raw_name or default_id, used_ids)
    return Section(id=sec_id, shape=shape, dims=dims, material_id=material_id)


def _parse_wall_section(row: dict[str, Any], used_ids: set[str]) -> Section:
    mat_code = _as_int(row.get("mat"), 6)
    material_id = "Q355" if mat_code == 5 else "C35"
    t_m = max(0.05, _as_float(row.get("b"), 250.0) * _MM_TO_M)
    raw_name = str(row.get("name") or "").strip()
    default_id = f"WALL_{_mm_label(t_m)}"
    sec_id = _unique_id(raw_name or default_id, used_ids)
    return Section(
        id=sec_id,
        shape="wall",
        dims={"thickness": t_m},
        material_id=material_id,
    )


def _read_stories(conn: sqlite3.Connection) -> list[_NaturalFloor]:
    std_heights: dict[int, float] = {}
    for row in fetch_rows_dict(conn, "tblStdFlr", ("ID", "Height")):
        std_heights[_as_int(row.get("id"))] = _as_float(row.get("height"))

    floor_rows = fetch_rows_dict(
        conn,
        "tblFloor",
        ("ID", "No_", "Name", "StdFlrID", "LevelB", "Height"),
        order_by_sql="No_, ID",
    )
    floors: list[_NaturalFloor] = []
    for idx, row in enumerate(floor_rows, start=1):
        no = _as_int(row.get("no_"), idx)
        std_flr_id = _as_int(row.get("stdflrid"))
        raw_h = _as_float(row.get("height"))
        if raw_h <= 0.0:
            raw_h = std_heights.get(std_flr_id, 0.0)
        bot_m = _as_float(row.get("levelb")) * _MM_TO_M
        height_m = raw_h * _MM_TO_M
        name = str(row.get("name") or "").strip() or f"Story{no}"
        floors.append(
            _NaturalFloor(
                no=no,
                std_flr_id=std_flr_id,
                name=name,
                bot_m=bot_m,
                height_m=height_m,
                top_m=bot_m + height_m,
            )
        )
    return floors


def _read_spbeam_releases(conn: sqlite3.Connection) -> dict[int, tuple[bool, bool]]:
    rows = fetch_rows_dict(
        conn,
        "tblProperty",
        ("ID", "ShapeVal"),
        where_sql="Name = 'SpBeam'",
    )
    releases: dict[int, tuple[bool, bool]] = {}
    for row in rows:
        seg_id = _as_int(row.get("id"))
        tokens = _parse_csv_tokens(row.get("shapeval"))
        rel_i = len(tokens) > 1 and tokens[1] == "1"
        rel_j = len(tokens) > 2 and tokens[2] == "1"
        if rel_i or rel_j:
            releases[seg_id] = (rel_i, rel_j)
    return releases


def _read_preprocess_params(conn: sqlite3.Connection) -> dict[str, Any]:
    params: dict[str, Any] = {}
    rows = fetch_rows_dict(conn, "tblProjectPara", ("ID", "ParaVal"))
    for row in rows:
        pid = _as_int(row.get("id"), -1)
        raw_val = row.get("paraval")
        if raw_val is None:
            continue
        if pid == 330:
            if isinstance(raw_val, (bytes, bytearray)) and len(raw_val) >= 16:
                vals = struct.unpack("<4f", raw_val[:16])
                params["steel_damping_pct"] = round(float(vals[1]), 6)
                params["concrete_damping_pct"] = round(float(vals[2]), 6)
                params["src_damping_pct"] = round(float(vals[3]), 6)
            continue
        if pid in _PROJECT_PARA_INT_MAP:
            params[_PROJECT_PARA_INT_MAP[pid]] = _as_int(raw_val)
        elif pid in _PROJECT_PARA_BOOL_MAP:
            params[_PROJECT_PARA_BOOL_MAP[pid]] = bool(_as_int(raw_val))
        elif pid in _PROJECT_PARA_FLOAT_MAP:
            params[_PROJECT_PARA_FLOAT_MAP[pid]] = _as_float(raw_val)
    return params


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


def _resolve_load_type_map(load_segs: list[dict[str, Any]]) -> dict[int, str]:
    types = {_as_int(row.get("type"), -1) for row in load_segs}
    if 2 in types:
        return {1: "DEAD", 2: "LIVE"}
    return {0: "DEAD", 1: "LIVE"}


def import_ydb_model(
    model_ydb_path: str | Path,
) -> tuple[UsmModel, YdbImportReport, YdbImportIndex]:
    """Import a YJK ``.ydb`` SQLite model into a ``(UsmModel, YdbImportReport, YdbImportIndex)`` tuple."""
    ydb_path = Path(model_ydb_path).resolve()
    report = YdbImportReport(model_ydb_path=str(ydb_path))
    index = YdbImportIndex()

    c35_mat = Material(
        id="C35",
        grade="C35",
        type="concrete",
        e=3.15e7,
        nu=0.2,
        density=25.0,
        fc=16.7,
    )
    q355_mat = Material(
        id="Q355",
        grade="Q355",
        type="steel",
        e=2.06e8,
        nu=0.3,
        density=78.5,
        fy=355000.0,
    )
    materials: list[Material] = [c35_mat, q355_mat]
    material_map: dict[str, Material] = {m.id: m for m in materials}

    sections: list[Section] = []
    used_section_ids: set[str] = set()
    section_by_key: dict[tuple[str, int], Section] = {}
    resolved_section_cache: dict[tuple[str, str], Section] = {}
    slab_section_by_key: dict[tuple[int, str], str] = {}
    fallback_section: Section | None = None

    def _ensure_material(grade: str, mat_type: str) -> Material:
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

    def _get_fallback_section() -> Section:
        nonlocal fallback_section
        if fallback_section is None:
            sec_id = _unique_id("SEC_400x600", used_section_ids)
            fallback_section = Section(
                id=sec_id,
                shape="rect",
                dims={"b": 0.4, "h": 0.6},
                material_id="C35",
            )
            sections.append(fallback_section)
        return fallback_section

    nodes: list[Node] = []
    node_by_key: dict[tuple[int, int, int], str] = {}
    node_map: dict[str, Node] = {}
    vertical_bot_node_ids: set[str] = set()
    explicit_support_node_ids: set[str] = set()

    def _get_or_create_node(x_m: float, y_m: float, z_m: float) -> str:
        key = (int(round(x_m * 1000.0)), int(round(y_m * 1000.0)), int(round(z_m * 1000.0)))
        existing = node_by_key.get(key)
        if existing is not None:
            return existing
        nid = f"N{len(nodes) + 1}"
        node = Node(
            id=nid,
            xyz=(round(x_m, 6), round(y_m, 6), round(z_m, 6)),
        )
        nodes.append(node)
        node_by_key[key] = nid
        node_map[nid] = node
        return nid

    members: list[Member] = []
    member_lengths: dict[str, float] = {}
    used_member_ids: set[str] = set()
    areas: list[Area] = []
    used_area_ids: set[str] = set()
    point_loads: list[PointLoad] = []
    line_loads: list[LineLoad] = []
    area_loads: list[AreaLoad] = []

    with contextlib.closing(open_ydb_readonly(ydb_path)) as conn:
        tables = list_tables(conn)
        floors = _read_stories(conn)
        if not floors:
            report.warnings.append("No stories found in tblFloor.")

        for role, table in (
            ("col", "tblColSect"),
            ("beam", "tblBeamSect"),
            ("brace", "tblBraceSect"),
        ):
            for row in fetch_rows_dict(
                conn,
                table,
                ("ID", "Name", "Mat", "Kind", "ShapeVal", "b", "h"),
                order_by_sql="ID",
            ):
                sec = _parse_frame_section(role, row, used_section_ids)
                sections.append(sec)
                section_by_key[(role, _as_int(row.get("id")))] = sec

        for row in fetch_rows_dict(
            conn,
            "tblWallSect",
            ("ID", "Name", "Mat", "Kind", "B", "H"),
            order_by_sql="ID",
        ):
            sec = _parse_wall_section(row, used_section_ids)
            sections.append(sec)
            section_by_key[("wall", _as_int(row.get("id")))] = sec

        hntdj_by_seg: dict[int, str] = {}
        gangh_by_seg: dict[int, str] = {}
        for row in fetch_rows_dict(
            conn,
            "tblProperty",
            ("ID", "Name", "ShapeVal"),
            where_sql="UPPER(Name) IN ('HNTDJ', 'GANGH')",
        ):
            prop_id = _as_int(row.get("id"))
            prop_name = str(row.get("name") or "").strip().upper()
            if prop_name == "HNTDJ":
                grade = _parse_concrete_grade(row.get("shapeval"))
                if grade is not None:
                    hntdj_by_seg[prop_id] = grade
            elif prop_name == "GANGH":
                grade = _parse_steel_grade(row.get("shapeval"))
                if grade is not None:
                    gangh_by_seg[prop_id] = grade

        supported_jt_ids: set[int] = set()
        for row in fetch_rows_dict(
            conn,
            "tblProperty",
            ("ID", "ShapeVal"),
            where_sql="LOWER(Name) = 'support'",
        ):
            raw_sv = row.get("shapeval")
            sv = (
                decode_sqlite_text(raw_sv)
                if isinstance(raw_sv, (bytes, bytearray))
                else str(raw_sv or "")
            ).strip()
            if sv and sv != "0":
                supported_jt_ids.add(_as_int(row.get("id")))

        std_flr_conc_grade: dict[int, str] = {}
        std_flr_slab_thick_mm: dict[int, float] = {}
        std_flr_dead_kpa: dict[int, float] = {}
        std_flr_live_kpa: dict[int, float] = {}

        for row in fetch_rows_dict(conn, "tblStdFlr", ("ID", "Dead", "Live", "Para")):
            sf_id = _as_int(row.get("id"))
            if sf_id <= 0:
                continue
            dead_std = _as_float(row.get("dead"), 9999.0)
            if not _is_yjk_inherit_sentinel(dead_std):
                std_flr_dead_kpa[sf_id] = dead_std
            live_std = _as_float(row.get("live"), 9999.0)
            if not _is_yjk_inherit_sentinel(live_std):
                std_flr_live_kpa[sf_id] = live_std
            para_toks = _parse_csv_tokens(row.get("para"))
            if len(para_toks) > 1:
                slab_para = _as_float(para_toks[1], 0.0)
                if 0.0 < slab_para < 9000.0:
                    std_flr_slab_thick_mm[sf_id] = slab_para

        for row in fetch_rows_dict(
            conn,
            "tblStdFlrPara",
            ("StdFlrID", "Kind", "ParaVal"),
            where_sql="Kind IN (0, 1, 2, 3, 4, 24, 25)",
        ):
            sf_id = _as_int(row.get("stdflrid"))
            kind = _as_int(row.get("kind"), -1)
            if kind == 0:
                grade = _parse_concrete_grade(row.get("paraval"))
                if grade is not None:
                    std_flr_conc_grade[sf_id] = grade
            elif kind == 1:
                thick_val = _as_float(row.get("paraval"), 0.0)
                if 0.0 < thick_val < 9000.0:
                    std_flr_slab_thick_mm[sf_id] = thick_val
            elif kind == 24:
                dead_val = _as_float(row.get("paraval"), 9999.0)
                if not _is_yjk_inherit_sentinel(dead_val):
                    std_flr_dead_kpa[sf_id] = dead_val
            elif kind == 25:
                live_val = _as_float(row.get("paraval"), 9999.0)
                if not _is_yjk_inherit_sentinel(live_val):
                    std_flr_live_kpa[sf_id] = live_val

        joints: dict[int, _YdbJoint] = {}
        for row in fetch_rows_dict(
            conn,
            "tblJoint",
            ("ID", "No_", "StdFlrID", "X", "Y", "HDiff"),
        ):
            jid = _as_int(row.get("id"))
            joints[jid] = _YdbJoint(
                id=jid,
                no=_as_int(row.get("no_"), jid),
                std_flr_id=_as_int(row.get("stdflrid")),
                x_mm=_as_float(row.get("x")),
                y_mm=_as_float(row.get("y")),
                hdiff_mm=_as_float(row.get("hdiff")),
            )

        grids: dict[int, tuple[int, int]] = {}
        for row in fetch_rows_dict(conn, "tblGrid", ("ID", "Jt1ID", "Jt2ID")):
            grids[_as_int(row.get("id"))] = (
                _as_int(row.get("jt1id")),
                _as_int(row.get("jt2id")),
            )

        spbeam_releases = _read_spbeam_releases(conn)
        report.preprocess_params = _read_preprocess_params(conn)

        col_segs_by_std: dict[int, list[dict[str, Any]]] = {}
        for row in fetch_rows_dict(
            conn,
            "tblColSeg",
            ("ID", "No_", "StdFlrID", "SectID", "JtID", "Rotation", "HDiffB"),
            order_by_sql="No_, ID",
        ):
            col_segs_by_std.setdefault(_as_int(row.get("stdflrid")), []).append(row)

        beam_segs_by_std: dict[int, list[dict[str, Any]]] = {}
        for row in fetch_rows_dict(
            conn,
            "tblBeamSeg",
            ("ID", "No_", "StdFlrID", "SectID", "GridID", "Ecc", "HDiff1", "HDiff2", "Rotation"),
            order_by_sql="No_, ID",
        ):
            beam_segs_by_std.setdefault(_as_int(row.get("stdflrid")), []).append(row)

        sub_beams_by_std: dict[int, list[dict[str, Any]]] = {}
        if "tblSubBeam" in tables:
            for row in fetch_rows_dict(
                conn,
                "tblSubBeam",
                ("ID", "No_", "StdFlrID", "SectID", "X1", "Y1", "Z1", "X2", "Y2", "Z2"),
                order_by_sql="No_, ID",
            ):
                sub_beams_by_std.setdefault(_as_int(row.get("stdflrid")), []).append(row)

        brace_segs_by_std: dict[int, list[dict[str, Any]]] = {}
        for row in fetch_rows_dict(
            conn,
            "tblBraceSeg",
            ("ID", "No_", "StdFlrID", "SectID", "Jt1ID", "Jt2ID", "HDiff1", "HDiff2", "Rotation"),
            order_by_sql="No_, ID",
        ):
            brace_segs_by_std.setdefault(_as_int(row.get("stdflrid")), []).append(row)

        wall_segs_by_std: dict[int, list[dict[str, Any]]] = {}
        for row in fetch_rows_dict(
            conn,
            "tblWallSeg",
            ("ID", "No_", "StdFlrID", "SectID", "GridID", "HDiff1", "HDiff2", "HDiffB"),
            order_by_sql="No_, ID",
        ):
            wall_segs_by_std.setdefault(_as_int(row.get("stdflrid")), []).append(row)

        slabs_by_std: dict[int, list[dict[str, Any]]] = {}
        for row in fetch_rows_dict(
            conn,
            "tblSlab",
            (
                "ID",
                "No_",
                "StdFlrID",
                "VertexX",
                "VertexY",
                "VertexZ",
                "RoomIsHole",
                "Thickness",
                "dead",
                "live",
            ),
            order_by_sql="No_, ID",
        ):
            if _as_int(row.get("roomishole")) != 0:
                report.hole_count += 1
                continue
            slabs_by_std.setdefault(_as_int(row.get("stdflrid")), []).append(row)

        if "tblSlabHole" in tables:
            report.hole_count += len(fetch_rows_dict(conn, "tblSlabHole", ("ID",)))

        load_sects: dict[int, tuple[int, str]] = {}
        for row in fetch_rows_dict(
            conn,
            "tblLoadSect",
            ("ID", "ElementKind", "ShapeVal"),
        ):
            load_sects[_as_int(row.get("id"))] = (
                _as_int(row.get("elementkind"), -1),
                str(row.get("shapeval") or ""),
            )

        all_load_segs = fetch_rows_dict(
            conn,
            "tblLoadSeg",
            ("ID", "SectID", "Type", "ElementID", "StdFlrID"),
            order_by_sql="ID",
        )

    def _resolve_member_section(
        base_sec: Section,
        seg_id: int,
        flr_conc_grade: str | None,
    ) -> Section:
        is_steel = base_sec.material_id == "Q355" or base_sec.shape in (
            "i_section",
            "box",
            "pipe",
        )
        if is_steel:
            desired_grade = gangh_by_seg.get(seg_id) or base_sec.material_id
            mat_type = "steel"
        else:
            desired_grade = (
                hntdj_by_seg.get(seg_id) or flr_conc_grade or base_sec.material_id
            )
            mat_type = "concrete"
        if desired_grade == base_sec.material_id:
            return base_sec
        cache_key = (base_sec.id, desired_grade)
        cached = resolved_section_cache.get(cache_key)
        if cached is not None:
            return cached
        _ensure_material(desired_grade, mat_type)
        new_id = _unique_id(f"{base_sec.id}_{desired_grade}", used_section_ids)
        cloned = base_sec.model_copy(
            update={"id": new_id, "material_id": desired_grade}
        )
        sections.append(cloned)
        resolved_section_cache[cache_key] = cloned
        return cloned

    load_segs_by_std: dict[int, list[dict[str, Any]]] = {}
    for row in all_load_segs:
        load_segs_by_std.setdefault(_as_int(row.get("stdflrid")), []).append(row)
    load_type_map = _resolve_load_type_map(all_load_segs)

    for flr in floors:
        index.story_top_m_by_no[flr.no] = flr.top_m
        index.story_name_by_no[flr.no] = flr.name
        flr_conc_grade = std_flr_conc_grade.get(flr.std_flr_id)
        # 1. Columns
        for seq, row in enumerate(col_segs_by_std.get(flr.std_flr_id, []), start=1):
            seg_id = _as_int(row.get("id"))
            seg_no = _as_int(row.get("no_"), seq) or seq
            jt = joints.get(_as_int(row.get("jtid")))
            if jt is None:
                continue
            x_m = jt.x_mm * _MM_TO_M
            y_m = jt.y_mm * _MM_TO_M
            z_bot = flr.bot_m + _as_float(row.get("hdiffb")) * _MM_TO_M
            z_top = flr.top_m + jt.hdiff_mm * _MM_TO_M
            p_bot = (x_m, y_m, z_bot)
            p_top = (x_m, y_m, z_top)
            length = math.dist(p_bot, p_top)
            if length < _MIN_LEN_M:
                continue
            n_bot = _get_or_create_node(*p_bot)
            n_top = _get_or_create_node(*p_top)
            vertical_bot_node_ids.add(n_bot)
            if jt.id in supported_jt_ids:
                explicit_support_node_ids.add(n_top)
            base_sec = section_by_key.get(("col", _as_int(row.get("sectid")))) or _get_fallback_section()
            sec = _resolve_member_section(base_sec, seg_id, flr_conc_grade)
            beta = _as_float(row.get("rotation"))
            mid = _unique_id(f"C_F{flr.no}_{seg_no}", used_member_ids)
            members.append(
                Member(
                    id=mid,
                    i_node=n_bot,
                    j_node=n_top,
                    section_id=sec.id,
                    role="column",
                    local_axes=compute_csi_axes(p_bot, p_top, beta),
                    beta=beta,
                    group=flr.name,
                )
            )
            member_lengths[mid] = length
            report.column_count += 1
            index.member_by_story_kind_no[(flr.no, "column", seg_no)] = mid
            index.member_by_stdflr_segid[(flr.no, seg_id)] = mid
            index.node_by_stdflr_jtid[(flr.no, jt.id)] = n_top
            index.node_by_story_joint_no[(flr.no, jt.no)] = n_top

        # 2. Beams
        for seq, row in enumerate(beam_segs_by_std.get(flr.std_flr_id, []), start=1):
            seg_id = _as_int(row.get("id"))
            seg_no = _as_int(row.get("no_"), seq) or seq
            grid = grids.get(_as_int(row.get("gridid")))
            if grid is None:
                continue
            jt1 = joints.get(grid[0])
            jt2 = joints.get(grid[1])
            if jt1 is None or jt2 is None:
                continue
            p1 = (
                jt1.x_mm * _MM_TO_M,
                jt1.y_mm * _MM_TO_M,
                flr.top_m + (jt1.hdiff_mm + _as_float(row.get("hdiff1"))) * _MM_TO_M,
            )
            p2 = (
                jt2.x_mm * _MM_TO_M,
                jt2.y_mm * _MM_TO_M,
                flr.top_m + (jt2.hdiff_mm + _as_float(row.get("hdiff2"))) * _MM_TO_M,
            )
            length = math.dist(p1, p2)
            if length < _MIN_LEN_M:
                continue
            n1 = _get_or_create_node(*p1)
            n2 = _get_or_create_node(*p2)
            if jt1.id in supported_jt_ids:
                explicit_support_node_ids.add(n1)
            if jt2.id in supported_jt_ids:
                explicit_support_node_ids.add(n2)
            index.node_by_stdflr_jtid.setdefault((flr.no, jt1.id), n1)
            index.node_by_stdflr_jtid.setdefault((flr.no, jt2.id), n2)
            index.node_by_story_joint_no.setdefault((flr.no, jt1.no), n1)
            index.node_by_story_joint_no.setdefault((flr.no, jt2.no), n2)

            base_sec = section_by_key.get(("beam", _as_int(row.get("sectid")))) or _get_fallback_section()
            sec = _resolve_member_section(base_sec, seg_id, flr_conc_grade)
            beta = _as_float(row.get("rotation"))
            ecc_m = _as_float(row.get("ecc")) * _MM_TO_M
            rel_i_flag, rel_j_flag = spbeam_releases.get(seg_id, (False, False))
            releases_i = _PINNED_END_RELEASE if rel_i_flag else (False,) * 6
            releases_j = _PINNED_END_RELEASE if rel_j_flag else (False,) * 6
            if rel_i_flag or rel_j_flag:
                report.release_count += 1

            mid = _unique_id(f"B_F{flr.no}_{seg_no}", used_member_ids)
            members.append(
                Member(
                    id=mid,
                    i_node=n1,
                    j_node=n2,
                    section_id=sec.id,
                    role="beam",
                    local_axes=compute_csi_axes(p1, p2, beta),
                    beta=beta,
                    releases_i=releases_i,
                    releases_j=releases_j,
                    cardinal_point=8,
                    offset_local=(0.0, 0.0, ecc_m),
                    group=flr.name,
                )
            )
            member_lengths[mid] = length
            report.beam_count += 1
            index.member_by_story_kind_no[(flr.no, "beam", seg_no)] = mid
            index.member_by_stdflr_segid[(flr.no, seg_id)] = mid

        # 2b. Secondary beams (tblSubBeam)
        for seq, row in enumerate(sub_beams_by_std.get(flr.std_flr_id, []), start=1):
            seg_id = _as_int(row.get("id"))
            seg_no = _as_int(row.get("no_"), seq) or seq
            p1 = (
                _as_float(row.get("x1")) * _MM_TO_M,
                _as_float(row.get("y1")) * _MM_TO_M,
                flr.top_m + _as_float(row.get("z1")) * _MM_TO_M,
            )
            p2 = (
                _as_float(row.get("x2")) * _MM_TO_M,
                _as_float(row.get("y2")) * _MM_TO_M,
                flr.top_m + _as_float(row.get("z2")) * _MM_TO_M,
            )
            length = math.dist(p1, p2)
            if length < _MIN_LEN_M:
                continue
            n1 = _get_or_create_node(*p1)
            n2 = _get_or_create_node(*p2)
            base_sec = section_by_key.get(("beam", _as_int(row.get("sectid")))) or _get_fallback_section()
            sec = _resolve_member_section(base_sec, seg_id, flr_conc_grade)
            mid = _unique_id(f"SB_F{flr.no}_{seg_no}", used_member_ids)
            members.append(
                Member(
                    id=mid,
                    i_node=n1,
                    j_node=n2,
                    section_id=sec.id,
                    role="beam",
                    local_axes=compute_csi_axes(p1, p2, 0.0),
                    releases_i=_PINNED_END_RELEASE,
                    releases_j=_PINNED_END_RELEASE,
                    cardinal_point=8,
                    group=flr.name,
                )
            )
            member_lengths[mid] = length
            report.beam_count += 1
            index.member_by_stdflr_segid[(flr.no, seg_id)] = mid

        # 3. Braces
        for seq, row in enumerate(brace_segs_by_std.get(flr.std_flr_id, []), start=1):
            seg_id = _as_int(row.get("id"))
            seg_no = _as_int(row.get("no_"), seq) or seq
            jt1 = joints.get(_as_int(row.get("jt1id")))
            jt2 = joints.get(_as_int(row.get("jt2id")))
            if jt1 is None or jt2 is None:
                continue
            p1 = (
                jt1.x_mm * _MM_TO_M,
                jt1.y_mm * _MM_TO_M,
                flr.top_m + (jt1.hdiff_mm + _as_float(row.get("hdiff1"))) * _MM_TO_M,
            )
            p2 = (
                jt2.x_mm * _MM_TO_M,
                jt2.y_mm * _MM_TO_M,
                flr.top_m + (jt2.hdiff_mm + _as_float(row.get("hdiff2"))) * _MM_TO_M,
            )
            length = math.dist(p1, p2)
            if length < _MIN_LEN_M:
                continue
            n1 = _get_or_create_node(*p1)
            n2 = _get_or_create_node(*p2)
            if jt1.id in supported_jt_ids:
                explicit_support_node_ids.add(n1)
            if jt2.id in supported_jt_ids:
                explicit_support_node_ids.add(n2)
            index.node_by_stdflr_jtid.setdefault((flr.no, jt1.id), n1)
            index.node_by_stdflr_jtid.setdefault((flr.no, jt2.id), n2)
            index.node_by_story_joint_no.setdefault((flr.no, jt1.no), n1)
            index.node_by_story_joint_no.setdefault((flr.no, jt2.no), n2)

            base_sec = section_by_key.get(("brace", _as_int(row.get("sectid")))) or _get_fallback_section()
            sec = _resolve_member_section(base_sec, seg_id, flr_conc_grade)
            beta = _as_float(row.get("rotation"))
            mid = _unique_id(f"BR_F{flr.no}_{seg_no}", used_member_ids)
            members.append(
                Member(
                    id=mid,
                    i_node=n1,
                    j_node=n2,
                    section_id=sec.id,
                    role="brace",
                    local_axes=compute_csi_axes(p1, p2, beta),
                    beta=beta,
                    group=flr.name,
                )
            )
            member_lengths[mid] = length
            report.brace_count += 1
            index.member_by_story_kind_no[(flr.no, "brace", seg_no)] = mid
            index.member_by_stdflr_segid[(flr.no, seg_id)] = mid

        # 4. Walls
        for seq, row in enumerate(wall_segs_by_std.get(flr.std_flr_id, []), start=1):
            seg_id = _as_int(row.get("id"))
            seg_no = _as_int(row.get("no_"), seq) or seq
            grid = grids.get(_as_int(row.get("gridid")))
            if grid is None:
                continue
            jt1 = joints.get(grid[0])
            jt2 = joints.get(grid[1])
            if jt1 is None or jt2 is None:
                continue
            z_bot = flr.bot_m + _as_float(row.get("hdiffb")) * _MM_TO_M
            z_top1 = flr.top_m + (jt1.hdiff_mm + _as_float(row.get("hdiff1"))) * _MM_TO_M
            z_top2 = flr.top_m + (jt2.hdiff_mm + _as_float(row.get("hdiff2"))) * _MM_TO_M
            x1, y1 = jt1.x_mm * _MM_TO_M, jt1.y_mm * _MM_TO_M
            x2, y2 = jt2.x_mm * _MM_TO_M, jt2.y_mm * _MM_TO_M
            if math.hypot(x2 - x1, y2 - y1) < _MIN_LEN_M:
                continue
            if min(abs(z_top1 - z_bot), abs(z_top2 - z_bot)) < _MIN_LEN_M:
                continue

            nb1 = _get_or_create_node(x1, y1, z_bot)
            nb2 = _get_or_create_node(x2, y2, z_bot)
            nt2 = _get_or_create_node(x2, y2, z_top2)
            nt1 = _get_or_create_node(x1, y1, z_top1)
            vertical_bot_node_ids.add(nb1)
            vertical_bot_node_ids.add(nb2)
            if jt1.id in supported_jt_ids:
                explicit_support_node_ids.add(nt1)
            if jt2.id in supported_jt_ids:
                explicit_support_node_ids.add(nt2)

            base_wall_sec = section_by_key.get(("wall", _as_int(row.get("sectid"))))
            if base_wall_sec is None:
                wall_t_m = 0.25
                wall_sec_id = _unique_id("WALL_250", used_section_ids)
                base_wall_sec = Section(
                    id=wall_sec_id,
                    shape="wall",
                    dims={"thickness": wall_t_m},
                    material_id="C35",
                )
                sections.append(base_wall_sec)
                section_by_key[("wall", _as_int(row.get("sectid")))] = base_wall_sec
            wall_sec = _resolve_member_section(base_wall_sec, seg_id, flr_conc_grade)
            wall_t_m = float(wall_sec.dims.get("thickness", 0.25))

            aid = _unique_id(f"W_F{flr.no}_{seg_no}", used_area_ids)
            areas.append(
                Area(
                    id=aid,
                    node_ids=[nb1, nb2, nt2, nt1],
                    type="wall",
                    thickness=wall_t_m,
                    material_id=wall_sec.material_id,
                    section_id=wall_sec.id,
                )
            )
            report.wall_count += 1

        # 5. Slabs
        for seq, row in enumerate(slabs_by_std.get(flr.std_flr_id, []), start=1):
            slab_id = _as_int(row.get("id"))
            slab_no = _as_int(row.get("no_"), seq) or seq
            vx = _parse_csv_floats(row.get("vertexx"))
            vy = _parse_csv_floats(row.get("vertexy"))
            vz = _parse_csv_floats(row.get("vertexz"))
            count = min(len(vx), len(vy))
            if count < 3:
                continue
            raw_pts = [
                (
                    vx[i] * _MM_TO_M,
                    vy[i] * _MM_TO_M,
                    flr.top_m + (vz[i] if i < len(vz) else 0.0) * _MM_TO_M,
                )
                for i in range(count)
            ]
            pts = _dedupe_consecutive_pts(raw_pts)
            if len(pts) < 3 or _polygon_area_xy(pts) <= _MIN_SLAB_AREA_M2:
                continue

            node_ids: list[str] = []
            for pt in pts:
                nid = _get_or_create_node(*pt)
                if not node_ids or node_ids[-1] != nid:
                    node_ids.append(nid)
            if len(node_ids) > 1 and node_ids[0] == node_ids[-1]:
                node_ids.pop()
            if len(node_ids) < 3:
                continue

            slab_grade = hntdj_by_seg.get(slab_id) or flr_conc_grade or "C35"
            _ensure_material(slab_grade, "concrete")
            raw_thick = _as_float(row.get("thickness"), 120.0)
            if _is_yjk_inherit_sentinel(raw_thick):
                resolved_thick_mm = std_flr_slab_thick_mm.get(flr.std_flr_id, 120.0)
            elif raw_thick > 0.0:
                resolved_thick_mm = raw_thick
            else:
                resolved_thick_mm = 120.0
            thick_m = max(0.04, resolved_thick_mm * _MM_TO_M)
            thick_mm = int(round(thick_m * 1000.0))
            slab_sec_id = slab_section_by_key.get((thick_mm, slab_grade))
            if slab_sec_id is None:
                base_slab_id = (
                    f"SLAB_{thick_mm}"
                    if slab_grade == "C35"
                    else f"SLAB_{thick_mm}_{slab_grade}"
                )
                slab_sec_id = _unique_id(base_slab_id, used_section_ids)
                sections.append(
                    Section(
                        id=slab_sec_id,
                        shape="slab",
                        dims={"thickness": thick_m},
                        material_id=slab_grade,
                    )
                )
                slab_section_by_key[(thick_mm, slab_grade)] = slab_sec_id

            aid = _unique_id(f"S_F{flr.no}_{slab_no}", used_area_ids)
            areas.append(
                Area(
                    id=aid,
                    node_ids=node_ids,
                    type="slab",
                    thickness=thick_m,
                    material_id=slab_grade,
                    section_id=slab_sec_id,
                )
            )
            report.slab_count += 1

            dead_val = _as_float(row.get("dead"))
            if _is_yjk_inherit_sentinel(dead_val):
                dead_val = std_flr_dead_kpa.get(flr.std_flr_id, 0.0)
            if abs(dead_val) > 1.0e-9:
                area_loads.append(
                    AreaLoad(area_id=aid, pattern="DEAD", direction="gravity", value=dead_val)
                )
            live_val = _as_float(row.get("live"))
            if _is_yjk_inherit_sentinel(live_val):
                live_val = std_flr_live_kpa.get(flr.std_flr_id, 0.0)
            if abs(live_val) > 1.0e-9:
                area_loads.append(
                    AreaLoad(area_id=aid, pattern="LIVE", direction="gravity", value=live_val)
                )

    # 6. Line & Point loads (instantiated per natural floor)
    skipped_unsupported_loads = 0
    for flr in floors:
        for row in load_segs_by_std.get(flr.std_flr_id, []):
            load_type = _as_int(row.get("type"), -1)
            pattern = load_type_map.get(load_type)
            if pattern is None:
                skipped_unsupported_loads += 1
                continue
            sect_info = load_sects.get(_as_int(row.get("sectid")))
            if sect_info is None:
                skipped_unsupported_loads += 1
                continue
            elem_kind, shape_val = sect_info
            tok = _parse_csv_floats(shape_val)
            elem_id = _as_int(row.get("elementid"))

            if elem_kind in (5, 12):
                mid = index.member_by_stdflr_segid.get((flr.no, elem_id))
                if mid is None or mid not in member_lengths or len(tok) < 2:
                    skipped_unsupported_loads += 1
                    continue
                kind_code = _as_int(tok[0])
                if kind_code == 1:
                    line_loads.append(
                        LineLoad(
                            member_id=mid,
                            pattern=pattern,
                            direction="gravity",
                            val_i=tok[1],
                            val_j=tok[1],
                        )
                    )
                elif kind_code == 11:
                    mem_len = member_lengths[mid]
                    val_i = tok[1]
                    val_j = tok[2] if len(tok) > 2 else tok[1]
                    a_m = tok[3] if len(tok) > 3 else 0.0
                    span_m = tok[4] if len(tok) > 4 else mem_len
                    dist_i = max(0.0, min(1.0, a_m / mem_len))
                    dist_j = max(dist_i, min(1.0, (a_m + span_m) / mem_len))
                    line_loads.append(
                        LineLoad(
                            member_id=mid,
                            pattern=pattern,
                            direction="gravity",
                            val_i=val_i,
                            val_j=val_j,
                            dist_i=dist_i,
                            dist_j=dist_j,
                        )
                    )
                elif kind_code == 21:
                    line_loads.append(
                        LineLoad(
                            member_id=mid,
                            pattern=pattern,
                            direction="local_2",
                            val_i=tok[1],
                            val_j=tok[1],
                        )
                    )
                else:
                    skipped_unsupported_loads += 1
            elif elem_kind == 0:
                nid = index.node_by_stdflr_jtid.get((flr.no, elem_id))
                if nid is None:
                    jt = joints.get(elem_id)
                    if jt is not None:
                        nid = _get_or_create_node(
                            jt.x_mm * _MM_TO_M,
                            jt.y_mm * _MM_TO_M,
                            flr.top_m + jt.hdiff_mm * _MM_TO_M,
                        )
                        if jt.id in supported_jt_ids:
                            explicit_support_node_ids.add(nid)
                        index.node_by_stdflr_jtid[(flr.no, jt.id)] = nid
                        index.node_by_story_joint_no[(flr.no, jt.no)] = nid
                if nid is None:
                    skipped_unsupported_loads += 1
                    continue
                vals = (tok + [0.0, 0.0, 0.0, 0.0, 0.0])[:5]
                fz, mx, my, fx, fy = vals
                point_loads.append(
                    PointLoad(
                        node_id=nid,
                        pattern=pattern,
                        forces=(fx, fy, fz, mx, my, 0.0),
                    )
                )
            else:
                skipped_unsupported_loads += 1

    if skipped_unsupported_loads > 0:
        report.warnings.append(
            f"Skipped {skipped_unsupported_loads} unsupported load kind(s)."
        )

    # 7. Auto base restraints & explicit supports from tblProperty
    for nid in explicit_support_node_ids:
        node = node_map.get(nid)
        if node is not None:
            node.restraint = _FULL_RESTRAINT
    if nodes and vertical_bot_node_ids:
        min_z = min(n.xyz[2] for n in nodes)
        for nid in vertical_bot_node_ids:
            node = node_map.get(nid)
            if node is not None and abs(node.xyz[2] - min_z) <= _BASE_Z_TOL_M:
                node.restraint = _FULL_RESTRAINT

    load_patterns: list[LoadPattern] = []
    if point_loads or line_loads or area_loads:
        load_patterns = [
            LoadPattern(id="DEAD", type="dead", self_weight_factor=1.0),
            LoadPattern(id="LIVE", type="live", self_weight_factor=0.0),
        ]

    model = UsmModel(
        meta=Meta(
            project=ydb_path.stem or "yjk_model",
            units="kN_m_C",
            source="yjk_ydb",
        ),
        materials=materials,
        sections=sections,
        nodes=nodes,
        members=members,
        areas=areas,
        load_patterns=load_patterns,
        loads=Loads(point=point_loads, line=line_loads, area=area_loads),
    )

    report.story_count = len(floors)
    report.node_count = len(nodes)
    report.member_count = len(members)
    report.section_count = len(sections)
    report.load_count = len(point_loads) + len(line_loads) + len(area_loads)

    return model, report, index


def _attach_out_dir_results(
    model: UsmModel,
    design_dir: Path,
    index: YdbImportIndex,
    report: YdbImportReport,
    *,
    forces_already_attached: bool,
) -> UsmModel:
    """Attach modal/drift/base-reaction results (and forces if no dtlCalc) from ``设计结果``."""
    from structai.usm import ConcreteDesignResult, UsmResults
    from structai.yjk.out_parser import parse_yjk_output_dir

    parsed = parse_yjk_output_dir(design_dir)
    report.warnings.extend(parsed.warnings)
    if (
        not parsed.modal
        and not parsed.story_drifts
        and not parsed.base_reactions
        and not parsed.design_checks
    ):
        if forces_already_attached or (not parsed.column_forces and not parsed.beam_forces):
            return model

    res = model.results.model_copy(deep=True) if model.results is not None else UsmResults()
    if parsed.modal and not res.modal:
        res.modal = list(parsed.modal)
    if parsed.story_drifts:
        for cname, rows in parsed.story_drifts.items():
            remapped = []
            for row in rows:
                match = re.search(r"(\d+)", str(row.story or ""))
                sno = int(match.group(1)) if match else None
                if sno is not None and sno in index.story_top_m_by_no:
                    remapped.append(
                        row.model_copy(
                            update={
                                "z": round(index.story_top_m_by_no[sno], 6),
                                "story": index.story_name_by_no.get(sno, row.story),
                            }
                        )
                    )
                else:
                    remapped.append(row)
            res.story_drifts.setdefault(cname, remapped)
    if parsed.base_reactions:
        for cname, br in parsed.base_reactions.items():
            res.base_reactions.setdefault(cname, br)

    if not forces_already_attached:
        matched_ids: set[str] = set()
        for (story_no, elem_no), case_map in parsed.column_forces.items():
            mid = index.member_by_story_kind_no.get((story_no, "column", elem_no))
            if mid is None:
                continue
            matched_ids.add(mid)
            for cname, mf in case_map.items():
                res.member_forces.setdefault(cname, {})[mid] = mf
        for (story_no, elem_no), case_map in parsed.beam_forces.items():
            mid = index.member_by_story_kind_no.get((story_no, "beam", elem_no))
            if mid is None:
                continue
            matched_ids.add(mid)
            for cname, mf in case_map.items():
                res.member_forces.setdefault(cname, {})[mid] = mf
        if matched_ids or parsed.modal or parsed.story_drifts:
            report.result_source = "out_dir"
            report.result_cases = sorted(res.member_forces.keys() or res.story_drifts.keys())
            report.result_member_count = max(report.result_member_count, len(matched_ids))

    for (role, story_no, elem_no), chk in parsed.design_checks.items():
        mid = index.member_by_story_kind_no.get((story_no, role, elem_no))
        if mid is None:
            continue
        res.concrete_design.setdefault(
            mid,
            ConcreteDesignResult(
                role=role,
                governing_combo=chk.governing_combo,
                as_top_cm2=chk.as_top_cm2,
                as_bot_cm2=chk.as_bot_cm2,
                as_col_cm2=chk.as_col_cm2,
                pmm_ratio=chk.pmm_ratio,
                av_maj_cm2_per_m=chk.av_maj_cm2_per_m,
                warning_summary=chk.warning_summary,
            ),
        )

    return model.model_copy(update={"results": res})


def import_yjk_project_to_usm(
    ydb_or_dir: str | Path,
    *,
    calc_ydb_path: str | Path | None = None,
    design_dir: str | Path | None = None,
    output_usm_path: str | Path | None = None,
    cases: list[str] | None = None,
    primary_cases_only: bool = True,
) -> tuple[UsmModel, YdbImportReport]:
    """Reverse-import a YJK ``.ydb`` project (+ optional ``dtlCalc.ydb`` / ``设计结果``) to USM."""
    from structai.usm import save_usm
    from structai.yjk.dtlcalc_reader import attach_dtlcalc_results, discover_yjk_companion_files

    comp = discover_yjk_companion_files(ydb_or_dir)
    resolved_model_ydb = comp["model_ydb"]
    if resolved_model_ydb is None or not resolved_model_ydb.is_file():
        raise FileNotFoundError(
            f"Could not locate a YJK modeling .ydb (dtlmodel.ydb / model.ydb) from '{ydb_or_dir}'."
        )

    resolved_calc_ydb = Path(calc_ydb_path).resolve() if calc_ydb_path else comp["calc_ydb"]
    resolved_design_dir = Path(design_dir).resolve() if design_dir else comp["design_dir"]

    model, report, index = import_ydb_model(resolved_model_ydb)
    forces_attached = False

    if resolved_calc_ydb is not None and resolved_calc_ydb.is_file():
        report.calc_ydb_path = str(resolved_calc_ydb)
        model, calc_summary = attach_dtlcalc_results(
            model,
            resolved_calc_ydb,
            index.member_by_story_kind_no,
            cases=cases,
            primary_cases_only=primary_cases_only,
        )
        report.result_source = "dtlCalc.ydb"
        report.result_cases = list(calc_summary.imported_cases)
        report.result_member_count = calc_summary.matched_members
        report.warnings.extend(calc_summary.warnings)
        forces_attached = True

    if resolved_design_dir is not None and resolved_design_dir.is_dir():
        report.design_dir = str(resolved_design_dir)
        model = _attach_out_dir_results(
            model,
            resolved_design_dir,
            index,
            report,
            forces_already_attached=forces_attached,
        )

    report.combination_count = len(model.combinations)
    if model.results is not None:
        report.design_result_count = (
            len(model.results.concrete_design) + len(model.results.steel_design)
        )

    if output_usm_path is not None:
        save_usm(model, Path(output_usm_path))

    return model, report


__all__ = [
    "YdbImportIndex",
    "YdbImportReport",
    "import_ydb_model",
    "import_yjk_project_to_usm",
]
