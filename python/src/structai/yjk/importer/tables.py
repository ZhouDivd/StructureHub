"""SQLite table readers and section/parameter decoders for YJK ``.ydb`` files."""

from __future__ import annotations

import re
import sqlite3
import struct
from dataclasses import dataclass
from typing import Any

from structai.usm.schema import Section
from structai.yjk.importer.models import (
    _MIN_DIM_M,
    _MM_TO_M,
    _PROJECT_PARA_BOOL_MAP,
    _PROJECT_PARA_FLOAT_MAP,
    _PROJECT_PARA_INT_MAP,
    _as_float,
    _as_int,
    _is_yjk_inherit_sentinel,
    _mm_label,
    _NaturalFloor,
    _parse_concrete_grade,
    _parse_csv_floats,
    _parse_csv_tokens,
    _parse_steel_grade,
    _unique_id,
    _YdbJoint,
)
from structai.yjk.sqlite_utils import decode_sqlite_text, fetch_rows_dict, list_tables


@dataclass
class _YdbTablesData:
    """Snapshot of parsed SQLite tables needed to assemble USM geometry and loads."""

    floors: list[_NaturalFloor]
    sections: list[Section]
    used_section_ids: set[str]
    section_by_key: dict[tuple[str, int], Section]
    hntdj_by_seg: dict[int, str]
    gangh_by_seg: dict[int, str]
    supported_jt_ids: set[int]
    std_flr_conc_grade: dict[int, str]
    std_flr_slab_thick_mm: dict[int, float]
    std_flr_dead_kpa: dict[int, float]
    std_flr_live_kpa: dict[int, float]
    joints: dict[int, _YdbJoint]
    grids: dict[int, tuple[int, int]]
    spbeam_releases: dict[int, tuple[bool, bool]]
    preprocess_params: dict[str, Any]
    col_segs_by_std: dict[int, list[dict[str, Any]]]
    beam_segs_by_std: dict[int, list[dict[str, Any]]]
    sub_beams_by_std: dict[int, list[dict[str, Any]]]
    brace_segs_by_std: dict[int, list[dict[str, Any]]]
    wall_segs_by_std: dict[int, list[dict[str, Any]]]
    slabs_by_std: dict[int, list[dict[str, Any]]]
    hole_count: int
    load_sects: dict[int, tuple[int, str]]
    all_load_segs: list[dict[str, Any]]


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
    elif kind == 26:
        # YJK steel library / welded H-section:
        # explicit dims when tokens[2] < 0: [26, lib, -1, h, r, bf, tf, tw, ...]
        if (
            len(tokens) > 7
            and tokens[2] < 0
            and min(tokens[3], tokens[5], tokens[6], tokens[7]) > 1.0
        ):
            h = tokens[3] * _MM_TO_M
            bf = tokens[5] * _MM_TO_M
            tf = tokens[6] * _MM_TO_M
            tw = tokens[7] * _MM_TO_M
            shape = "i_section"
            dims = {"h": h, "bf": bf, "tw": tw, "tf": tf}
            default_id = (
                f"H{_mm_label(h)}x{_mm_label(bf)}x{_mm_label(tw)}x{_mm_label(tf)}"
            )
        else:
            m_hb = re.match(
                r"^H[NMWBT]?\s*(\d+(?:\.\d+)?)\s*[xX×]\s*(\d+(?:\.\d+)?)",
                raw_name,
                re.IGNORECASE,
            )
            if m_hb:
                h = float(m_hb.group(1)) * _MM_TO_M
                bf = float(m_hb.group(2)) * _MM_TO_M
                tw = min(max(0.006, round(h / 55.0, 3)), 0.4 * bf)
                tf = min(max(0.010, round(h / 35.0, 3)), 0.35 * h)
                if min(h, bf, tw, tf) > _MIN_DIM_M:
                    shape = "i_section"
                    dims = {"h": h, "bf": bf, "tw": tw, "tf": tf}
                    default_id = (
                        f"H{_mm_label(h)}x{_mm_label(bf)}x{_mm_label(tw)}x{_mm_label(tf)}"
                    )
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
    std_nos: dict[int, int] = {}
    for idx, row in enumerate(
        fetch_rows_dict(conn, "tblStdFlr", ("ID", "No_", "Height"), order_by_sql="ID"),
        start=1,
    ):
        sf_id = _as_int(row.get("id"))
        std_heights[sf_id] = _as_float(row.get("height"))
        raw_std_no = _as_int(row.get("no_"), 0)
        std_nos[sf_id] = raw_std_no if raw_std_no > 0 else idx

    basement_count = 0
    for row in fetch_rows_dict(
        conn,
        "tblProjectPara",
        ("ID", "ParaVal"),
        where_sql="ID = 104",
    ):
        basement_count = max(0, _as_int(row.get("paraval"), 0))

    floor_rows = fetch_rows_dict(
        conn,
        "tblFloor",
        ("ID", "No_", "Name", "StdFlrID", "LevelB", "Height"),
        order_by_sql="No_, ID",
    )
    floors: list[_NaturalFloor] = []
    for idx, row in enumerate(floor_rows, start=1):
        no = _as_int(row.get("no_"), idx)
        if no <= 0:
            no = idx
        std_flr_id = _as_int(row.get("stdflrid"))
        raw_h = _as_float(row.get("height"))
        if raw_h <= 0.0:
            raw_h = std_heights.get(std_flr_id, 0.0)
        level_b_mm = _as_float(row.get("levelb"))
        bot_m = level_b_mm * _MM_TO_M
        height_m = raw_h * _MM_TO_M
        name = str(row.get("name") or "").strip() or f"Story{no}"
        std_floor_no = std_nos.get(std_flr_id)
        if std_floor_no is None or std_floor_no <= 0:
            std_floor_no = std_flr_id if std_flr_id > 0 else no
        is_basement = (level_b_mm < -500.0) or (basement_count > 0 and no <= basement_count)
        floors.append(
            _NaturalFloor(
                no=no,
                std_flr_id=std_flr_id,
                name=name,
                bot_m=bot_m,
                height_m=height_m,
                top_m=bot_m + height_m,
                std_floor_no=std_floor_no,
                is_basement=is_basement,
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


def _resolve_load_type_map(load_segs: list[dict[str, Any]]) -> dict[int, str]:
    types = {_as_int(row.get("type"), -1) for row in load_segs}
    if 2 in types:
        return {1: "DEAD", 2: "LIVE"}
    return {0: "DEAD", 1: "LIVE"}


def _group_rows_by_std(
    conn: sqlite3.Connection,
    table: str,
    columns: tuple[str, ...],
) -> dict[int, list[dict[str, Any]]]:
    grouped: dict[int, list[dict[str, Any]]] = {}
    for row in fetch_rows_dict(conn, table, columns, order_by_sql="No_, ID"):
        grouped.setdefault(_as_int(row.get("stdflrid")), []).append(row)
    return grouped


def _read_ydb_tables(conn: sqlite3.Connection) -> _YdbTablesData:
    """Read all required modeling, section, property, and load tables from ``conn``."""
    tables = list_tables(conn)
    floors = _read_stories(conn)

    sections: list[Section] = []
    used_section_ids: set[str] = set()
    section_by_key: dict[tuple[str, int], Section] = {}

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
    preprocess_params = _read_preprocess_params(conn)

    col_segs_by_std = _group_rows_by_std(
        conn,
        "tblColSeg",
        ("ID", "No_", "StdFlrID", "SectID", "JtID", "Rotation", "HDiffB"),
    )
    beam_segs_by_std = _group_rows_by_std(
        conn,
        "tblBeamSeg",
        ("ID", "No_", "StdFlrID", "SectID", "GridID", "Ecc", "HDiff1", "HDiff2", "Rotation"),
    )
    sub_beams_by_std: dict[int, list[dict[str, Any]]] = {}
    if "tblSubBeam" in tables:
        sub_beams_by_std = _group_rows_by_std(
            conn,
            "tblSubBeam",
            ("ID", "No_", "StdFlrID", "SectID", "X1", "Y1", "Z1", "X2", "Y2", "Z2"),
        )
    brace_segs_by_std = _group_rows_by_std(
        conn,
        "tblBraceSeg",
        ("ID", "No_", "StdFlrID", "SectID", "Jt1ID", "Jt2ID", "HDiff1", "HDiff2", "Rotation"),
    )
    wall_segs_by_std = _group_rows_by_std(
        conn,
        "tblWallSeg",
        ("ID", "No_", "StdFlrID", "SectID", "GridID", "HDiff1", "HDiff2", "HDiffB"),
    )

    slabs_by_std: dict[int, list[dict[str, Any]]] = {}
    hole_count = 0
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
            hole_count += 1
            continue
        slabs_by_std.setdefault(_as_int(row.get("stdflrid")), []).append(row)

    if "tblSlabHole" in tables:
        hole_count += len(fetch_rows_dict(conn, "tblSlabHole", ("ID",)))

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
        ("ID", "SectID", "Type", "ElementID", "strParas1", "StdFlrID"),
        order_by_sql="ID",
    )

    return _YdbTablesData(
        floors=floors,
        sections=sections,
        used_section_ids=used_section_ids,
        section_by_key=section_by_key,
        hntdj_by_seg=hntdj_by_seg,
        gangh_by_seg=gangh_by_seg,
        supported_jt_ids=supported_jt_ids,
        std_flr_conc_grade=std_flr_conc_grade,
        std_flr_slab_thick_mm=std_flr_slab_thick_mm,
        std_flr_dead_kpa=std_flr_dead_kpa,
        std_flr_live_kpa=std_flr_live_kpa,
        joints=joints,
        grids=grids,
        spbeam_releases=spbeam_releases,
        preprocess_params=preprocess_params,
        col_segs_by_std=col_segs_by_std,
        beam_segs_by_std=beam_segs_by_std,
        sub_beams_by_std=sub_beams_by_std,
        brace_segs_by_std=brace_segs_by_std,
        wall_segs_by_std=wall_segs_by_std,
        slabs_by_std=slabs_by_std,
        hole_count=hole_count,
        load_sects=load_sects,
        all_load_segs=all_load_segs,
    )
