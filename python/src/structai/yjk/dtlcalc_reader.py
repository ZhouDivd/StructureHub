"""Read YJK 8.1 ``dtlCalc.ydb`` SQLite results and attach them onto a USM model."""

from __future__ import annotations

import contextlib
import math
import re
import sqlite3
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from structai.usm.schema import (
    Combination,
    ConcreteDesignResult,
    LoadPattern,
    MemberForceResult,
    UsmModel,
    UsmResults,
)
from structai.yjk.sqlite_utils import (
    as_text,
    fetch_rows_dict,
    list_tables,
    open_ydb_readonly,
    table_columns,
)

_YJK_CASE_NAME_MAP: dict[str, str] = {
    "恒载": "DEAD",
    "活载": "LIVE",
    "+X风": "WIND_+X",
    "-X风": "WIND_-X",
    "+Y风": "WIND_+Y",
    "-Y风": "WIND_-Y",
    "X地震": "SEIS_X",
    "Y地震": "SEIS_Y",
}
_COMB_COL_TO_PATTERN: dict[str, str] = {
    "D": "DEAD",
    "L": "LIVE",
    "WXP": "WIND_+X",
    "WXN": "WIND_-X",
    "WYP": "WIND_+Y",
    "WYN": "WIND_-Y",
    "EX": "SEIS_X",
    "EY": "SEIS_Y",
    "EZ": "SEIS_Z",
    "TEM": "TEMP",
}
_PRIMARY_CASES: frozenset[str] = frozenset(_YJK_CASE_NAME_MAP.values())
_KNOWN_LOAD_PATTERNS: frozenset[str] = (
    frozenset(_COMB_COL_TO_PATTERN.values()) | _PRIMARY_CASES
)
_RE_FLOAT = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")


class DtlCalcImportSummary(BaseModel):
    """Summary metrics produced while importing ``dtlCalc.ydb`` into USM."""

    calc_ydb_path: str
    available_cases: list[str] = Field(default_factory=list)
    imported_cases: list[str] = Field(default_factory=list)
    beam_force_rows: int = 0
    column_force_rows: int = 0
    matched_members: int = 0
    combination_count: int = 0
    rc_column_design_count: int = 0
    rc_beam_design_count: int = 0
    max_column_axial_ratio: float | None = None
    warnings: list[str] = Field(default_factory=list)


def _first_file(candidates: list[Path]) -> Path | None:
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def _first_dir(candidates: list[Path]) -> Path | None:
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return None


def _sibling_ydbs(directory: Path, prefix_lower: str) -> list[Path]:
    if not directory.is_dir():
        return []
    matches = [
        entry
        for entry in sorted(directory.iterdir())
        if entry.is_file()
        and entry.suffix.lower() == ".ydb"
        and entry.stem.lower().startswith(prefix_lower)
    ]
    return matches


def discover_yjk_companion_files(input_path: str | Path) -> dict[str, Path | None]:
    """Discover companion YJK ``model_ydb``, ``calc_ydb``, and ``design_dir`` paths."""
    p = Path(input_path).resolve()

    if p.is_dir():
        model_ydb = _first_file(
            [p / "施工图" / "dtlmodel.ydb", p / "dtlmodel.ydb", p / "model.ydb"]
        )
        calc_ydb = _first_file([p / "施工图" / "dtlCalc.ydb", p / "dtlCalc.ydb"])
        if calc_ydb is None:
            calc_ydb = _first_file(
                _sibling_ydbs(p / "施工图", "dtlcalc") + _sibling_ydbs(p, "dtlcalc")
            )
        design_dir = _first_dir([p / "设计结果", p.parent / "设计结果"])
        return {"model_ydb": model_ydb, "calc_ydb": calc_ydb, "design_dir": design_dir}

    if p.suffix.lower() != ".ydb":
        return {"model_ydb": None, "calc_ydb": None, "design_dir": None}

    stem_lower = p.stem.lower()
    if stem_lower.startswith("dtlmodel"):
        if "_eb" in stem_lower:
            calc_candidates = [p.parent / "dtlCalc_EB.ydb", p.parent / "dtlCalc.ydb"]
        else:
            calc_candidates = [p.parent / "dtlCalc.ydb", *_sibling_ydbs(p.parent, "dtlcalc")]
        calc_ydb = _first_file(calc_candidates)
        design_dir = _first_dir([p.parent / "设计结果", p.parent.parent / "设计结果"])
        return {"model_ydb": p, "calc_ydb": calc_ydb, "design_dir": design_dir}

    if stem_lower.startswith("dtlcalc"):
        if "_eb" in stem_lower:
            model_candidates = [
                p.parent / "dtlmodel_EB.ydb",
                p.parent / "dtlmodel.ydb",
                p.parent.parent / "model.ydb",
            ]
        else:
            model_candidates = [
                p.parent / "dtlmodel.ydb",
                p.parent / "dtlmodel_EB.ydb",
                p.parent.parent / "model.ydb",
            ]
        model_ydb = _first_file(model_candidates)
        if model_ydb is None:
            model_ydb = _first_file(_sibling_ydbs(p.parent, "dtlmodel"))
        design_dir = _first_dir([p.parent / "设计结果", p.parent.parent / "设计结果"])
        return {"model_ydb": model_ydb, "calc_ydb": p, "design_dir": design_dir}

    calc_ydb = _first_file([p.parent / "施工图" / "dtlCalc.ydb", p.parent / "dtlCalc.ydb"])
    design_dir = _first_dir([p.parent / "设计结果"])
    return {"model_ydb": p, "calc_ydb": calc_ydb, "design_dir": design_dir}


def _load_case_definitions(
    conn: sqlite3.Connection,
) -> tuple[dict[int, tuple[str, str]], list[str]]:
    case_by_id: dict[int, tuple[str, str]] = {}
    available_cases: list[str] = []
    used_names: set[str] = set()

    rows = conn.execute("SELECT ID, Name FROM tblLoadCaseDef ORDER BY ID").fetchall()
    for lc_id_raw, name_raw in rows:
        if lc_id_raw is None:
            continue
        lc_id = int(lc_id_raw)
        raw_name = as_text(name_raw).strip()
        norm_name = _YJK_CASE_NAME_MAP.get(raw_name, raw_name or f"CASE_{lc_id}")
        if norm_name in used_names:
            norm_name = f"{norm_name}_{lc_id}"
        used_names.add(norm_name)
        case_by_id[lc_id] = (norm_name, raw_name)
        available_cases.append(norm_name)

    return case_by_id, available_cases


def _select_case_ids(
    case_by_id: dict[int, tuple[str, str]],
    cases: list[str] | None,
    primary_cases_only: bool,
) -> list[int]:
    if cases is not None:
        wanted = {c.strip().lower() for c in cases if c.strip()}
        return [
            lc_id
            for lc_id, (norm_name, raw_name) in case_by_id.items()
            if norm_name.lower() in wanted or raw_name.lower() in wanted
        ]

    if primary_cases_only:
        selected = [
            lc_id for lc_id, (norm_name, _) in case_by_id.items() if norm_name in _PRIMARY_CASES
        ]
        if selected:
            return selected
        return list(case_by_id.keys())[:8]

    return list(case_by_id.keys())


def _load_element_mappings(
    conn: sqlite3.Connection,
    tables: set[str],
    member_by_story_kind_no: dict[tuple[int, str, int], str],
) -> tuple[dict[int, str], dict[int, str]]:
    calc_beam_to_usm: dict[int, str] = {}
    if "tblBeamSeg" in tables:
        rows = conn.execute("SELECT ID, FlrNo, MdlFlr, MdlNo FROM tblBeamSeg").fetchall()
        for seg_id, flr_no, mdl_flr, mdl_no in rows:
            if seg_id is None or mdl_no is None:
                continue
            no_int = int(mdl_no)
            usm_id = None
            if mdl_flr is not None:
                usm_id = member_by_story_kind_no.get((int(mdl_flr), "beam", no_int))
            if usm_id is None and flr_no is not None:
                usm_id = member_by_story_kind_no.get((int(flr_no), "beam", no_int))
            if usm_id is not None:
                calc_beam_to_usm[int(seg_id)] = usm_id

    calc_col_to_usm: dict[int, str] = {}
    if "tblColSeg" in tables:
        rows = conn.execute("SELECT ID, FlrNo, MdlFlr, MdlNo FROM tblColSeg").fetchall()
        for seg_id, flr_no, mdl_flr, mdl_no in rows:
            if seg_id is None or mdl_no is None:
                continue
            no_int = int(mdl_no)
            usm_id = None
            if mdl_flr is not None:
                usm_id = member_by_story_kind_no.get((int(mdl_flr), "column", no_int))
            if usm_id is None and flr_no is not None:
                usm_id = member_by_story_kind_no.get((int(flr_no), "column", no_int))
            if usm_id is not None:
                calc_col_to_usm[int(seg_id)] = usm_id

    return calc_beam_to_usm, calc_col_to_usm


def _parse_float_group(text: str) -> list[float]:
    values: list[float] = []
    for tok in text.split(","):
        cleaned = tok.strip()
        if not cleaned:
            continue
        try:
            values.append(float(cleaned))
        except ValueError:
            continue
    return values


def _parse_beam_force(raw_val: str, length_m: float = 1.0) -> MemberForceResult | None:
    parts = [part.strip() for part in raw_val.strip().split(";")]
    while len(parts) > 6 and not parts[-1]:
        parts.pop()
    if len(parts) < 6:
        return None
    groups = [_parse_float_group(parts[idx]) for idx in range(6)]
    n = max((len(g) for g in groups), default=0)
    if n == 0:
        return None
    padded = [(g + [0.0] * (n - len(g)))[:n] for g in groups]
    stations = [round(length_m * i / (n - 1), 6) for i in range(n)] if n >= 2 else [0.0]
    return MemberForceResult(
        stations=stations,
        p=padded[4],
        v2=padded[3],
        v3=padded[2],
        t=padded[5],
        m2=padded[1],
        m3=padded[0],
    )


def _parse_col_force(raw_val: str, length_m: float = 1.0) -> MemberForceResult | None:
    parts = [part.strip() for part in raw_val.strip().split(";")]
    while len(parts) > 2 and not parts[-1]:
        parts.pop()
    if len(parts) < 2:
        return None
    bot = _parse_float_group(parts[0])
    top = _parse_float_group(parts[1])
    if not bot or not top:
        return None
    b = (bot + [0.0] * 6)[:6]
    t = (top + [0.0] * 6)[:6]
    return MemberForceResult(
        stations=[0.0, round(length_m, 6)],
        p=[b[4], t[4]],
        v2=[b[3], t[3]],
        v3=[b[2], t[2]],
        t=[b[5], t[5]],
        m2=[b[1], t[1]],
        m3=[b[0], t[0]],
    )


def _parse_csv_floats(raw: object) -> list[float]:
    if raw is None:
        return []
    if isinstance(raw, (int, float)):
        return [float(raw)]
    text = as_text(raw).strip()
    if not text:
        return []
    values: list[float] = []
    for match in _RE_FLOAT.finditer(text):
        try:
            values.append(float(match.group(0)))
        except ValueError:
            continue
    return values


def _cell_float(val: object) -> float | None:
    if val is None:
        return None
    if isinstance(val, (int, float)):
        return float(val)
    vals = _parse_csv_floats(val)
    return vals[0] if vals else None


def _make_load_pattern(pat_id: str) -> LoadPattern:
    if pat_id == "DEAD":
        return LoadPattern(id=pat_id, type="dead", self_weight_factor=1.0)
    if pat_id == "LIVE":
        return LoadPattern(id=pat_id, type="live", self_weight_factor=0.0)
    if pat_id.startswith("WIND"):
        return LoadPattern(id=pat_id, type="wind", self_weight_factor=0.0)
    if pat_id.startswith("SEIS"):
        return LoadPattern(id=pat_id, type="seismic", self_weight_factor=0.0)
    if pat_id == "TEMP":
        return LoadPattern(id=pat_id, type="temperature", self_weight_factor=0.0)
    return LoadPattern(id=pat_id, type="other", self_weight_factor=0.0)


def _load_combinations(
    conn: sqlite3.Connection,
    existing_ids: set[str],
) -> list[Combination]:
    avail_cols = table_columns(conn, "tblLoadCombine")
    if not avail_cols:
        return []
    col_by_lower = {c.lower(): c for c in avail_cols}
    id_col = col_by_lower.get("id") or col_by_lower.get("no_")
    factor_cols = [
        (col_by_lower[col_key.lower()], pat_name)
        for col_key, pat_name in _COMB_COL_TO_PATTERN.items()
        if col_key.lower() in col_by_lower
    ]
    if not factor_cols:
        return []

    select_cols = ([id_col] if id_col is not None else []) + [col for col, _ in factor_cols]
    cols_sql = ", ".join(f'"{c.replace(chr(34), chr(34) * 2)}"' for c in select_cols)
    order_sql = f' ORDER BY "{id_col}"' if id_col is not None else ""
    rows = conn.execute(f"SELECT {cols_sql} FROM tblLoadCombine{order_sql}").fetchall()

    imported: list[Combination] = []
    seen_factor_sigs: set[tuple[tuple[str, float], ...]] = set()
    used_ids = set(existing_ids)

    for row_idx, row in enumerate(rows, start=1):
        if id_col is not None:
            raw_id = row[0]
            if isinstance(raw_id, (int, float)):
                comb_id = str(int(raw_id))
            else:
                comb_id = as_text(raw_id).strip() or str(row_idx)
            val_cells = row[1:]
        else:
            comb_id = str(row_idx)
            val_cells = row

        factors: dict[str, float] = {}
        for (_, pat_name), cell in zip(factor_cols, val_cells):
            fval = _cell_float(cell)
            if fval is not None and abs(fval) > 1e-6:
                factors[pat_name] = round(fval, 4)

        if not factors:
            continue
        sig = tuple(sorted(factors.items()))
        if sig in seen_factor_sigs:
            continue
        seen_factor_sigs.add(sig)

        base_cid = f"YJK_C{comb_id}"
        cid = base_cid
        suffix = 2
        while cid in used_ids:
            cid = f"{base_cid}_{suffix}"
            suffix += 1
        used_ids.add(cid)

        imported.append(Combination(id=cid, factors=factors, code="YJK"))

    return imported


def _import_rc_beam_design(
    conn: sqlite3.Connection,
    calc_beam_to_usm: dict[int, str],
) -> tuple[dict[str, ConcreteDesignResult], int]:
    rows: list[dict[str, Any]] = fetch_rows_dict(
        conn, "tblRCBeamDsn", ("ID", "AsTop", "AsBtm", "Asv")
    )
    results: dict[str, ConcreteDesignResult] = {}
    count = 0
    for row in rows:
        raw_id = row.get("id")
        if raw_id is None:
            continue
        usm_mid = calc_beam_to_usm.get(int(raw_id))
        if usm_mid is None:
            continue
        as_top_vals = _parse_csv_floats(row.get("astop"))
        as_btm_vals = _parse_csv_floats(row.get("asbtm"))
        asv_vals = _parse_csv_floats(row.get("asv"))
        results[usm_mid] = ConcreteDesignResult(
            role="beam",
            governing_combo="YJK_ENV",
            as_top_cm2=round(max(as_top_vals, default=0.0) / 100.0, 2),
            as_bot_cm2=round(max(as_btm_vals, default=0.0) / 100.0, 2),
            av_maj_cm2_per_m=round(max(asv_vals, default=0.0) / 10.0, 2),
        )
        count += 1
    return results, count


def _import_rc_col_design(
    conn: sqlite3.Connection,
    calc_col_to_usm: dict[int, str],
) -> tuple[dict[str, ConcreteDesignResult], int, float | None]:
    rows: list[dict[str, Any]] = fetch_rows_dict(
        conn, "tblRCColDsn", ("ID", "AsDsnT", "AsDsnB", "ZYB")
    )
    results: dict[str, ConcreteDesignResult] = {}
    count = 0
    max_axial_ratio: float | None = None
    for row in rows:
        raw_id = row.get("id")
        if raw_id is None:
            continue
        usm_mid = calc_col_to_usm.get(int(raw_id))
        if usm_mid is None:
            continue
        zyb_vals = _parse_csv_floats(row.get("zyb"))
        uc = zyb_vals[0] if zyb_vals else 0.0
        lim = zyb_vals[1] if len(zyb_vals) >= 2 else 0.0
        if zyb_vals:
            if max_axial_ratio is None or uc > max_axial_ratio:
                max_axial_ratio = uc
        warning = f"轴压比 {uc:.3f} > {lim:.2f}" if lim > 0.0 and uc > lim else ""

        top_vals = [v for v in _parse_csv_floats(row.get("asdsnt"))[:3] if v > 0.0]
        btm_vals = [v for v in _parse_csv_floats(row.get("asdsnb"))[:3] if v > 0.0]
        as_col_cm2 = round(max(sum(top_vals), sum(btm_vals)) / 100.0, 2)

        results[usm_mid] = ConcreteDesignResult(
            role="column",
            governing_combo="YJK_ENV",
            as_col_cm2=as_col_cm2,
            pmm_ratio=round(uc, 4),
            warning_summary=warning,
        )
        count += 1
    return results, count, max_axial_ratio


def attach_dtlcalc_results(
    model: UsmModel,
    calc_ydb_path: str | Path,
    member_by_story_kind_no: dict[tuple[int, str, int], str],
    *,
    cases: list[str] | None = None,
    primary_cases_only: bool = True,
) -> tuple[UsmModel, DtlCalcImportSummary]:
    """Import member forces, combos & RC design stats from ``dtlCalc.ydb`` onto ``model``."""
    calc_path = Path(calc_ydb_path)
    if not calc_path.is_file():
        raise FileNotFoundError(f"dtlCalc database not found: {calc_path}")

    node_xyz = {n.id: n.xyz for n in model.nodes}
    member_lengths: dict[str, float] = {}
    for mem in model.members:
        p_i = node_xyz.get(mem.i_node)
        p_j = node_xyz.get(mem.j_node)
        if p_i is not None and p_j is not None:
            length = math.dist(p_i, p_j)
            if length > 1e-6:
                member_lengths[mem.id] = length

    warnings: list[str] = []
    available_cases: list[str] = []
    imported_cases: list[str] = []
    beam_force_rows = 0
    column_force_rows = 0
    matched_members_set: set[str] = set()
    rc_column_design_count = 0
    rc_beam_design_count = 0
    max_column_axial_ratio: float | None = None
    new_member_forces: dict[str, dict[str, MemberForceResult]] = {}
    new_concrete_design: dict[str, ConcreteDesignResult] = {}
    new_combinations: list[Combination] = []

    with contextlib.closing(open_ydb_readonly(calc_path)) as conn:
        tables = list_tables(conn)

        if "tblLoadCaseDef" in tables:
            case_by_id, available_cases = _load_case_definitions(conn)
        else:
            case_by_id = {}
            warnings.append("Missing table tblLoadCaseDef in dtlCalc.ydb")

        if "tblLoadCombine" in tables:
            try:
                existing_comb_ids = {c.id for c in model.combinations}
                new_combinations = _load_combinations(conn, existing_comb_ids)
            except sqlite3.OperationalError as exc:
                warnings.append(f"Failed to query tblLoadCombine: {exc}")

        selected_ids = _select_case_ids(case_by_id, cases, primary_cases_only)
        calc_beam_to_usm, calc_col_to_usm = _load_element_mappings(
            conn, tables, member_by_story_kind_no
        )

        populated_case_names: set[str] = set()
        if selected_ids:
            placeholders = ",".join("?" for _ in selected_ids)

            if "tblBeamForce" in tables and calc_beam_to_usm:
                sql = (
                    "SELECT ID, LoadCase, Val, ValAdjusted "
                    f"FROM tblBeamForce WHERE LoadCase IN ({placeholders})"
                )
                for elem_id, lc_id, val, val_adj in conn.execute(sql, selected_ids):
                    if elem_id is None or lc_id is None:
                        continue
                    usm_mid = calc_beam_to_usm.get(int(elem_id))
                    case_entry = case_by_id.get(int(lc_id))
                    if usm_mid is None or case_entry is None:
                        continue
                    val_text = as_text(val).strip()
                    val_adj_text = as_text(val_adj).strip()
                    raw_val = val_text if val_text else val_adj_text
                    if not raw_val:
                        continue
                    mf = _parse_beam_force(raw_val, length_m=member_lengths.get(usm_mid, 1.0))
                    if mf is None:
                        continue
                    case_name = case_entry[0]
                    new_member_forces.setdefault(case_name, {})[usm_mid] = mf
                    populated_case_names.add(case_name)
                    matched_members_set.add(usm_mid)
                    beam_force_rows += 1
            elif "tblBeamForce" not in tables:
                warnings.append("Missing table tblBeamForce in dtlCalc.ydb")

            if "tblColForce" in tables and calc_col_to_usm:
                sql = (
                    "SELECT ID, LoadCase, Val, ValAdjusted "
                    f"FROM tblColForce WHERE LoadCase IN ({placeholders})"
                )
                for elem_id, lc_id, val, val_adj in conn.execute(sql, selected_ids):
                    if elem_id is None or lc_id is None:
                        continue
                    usm_mid = calc_col_to_usm.get(int(elem_id))
                    case_entry = case_by_id.get(int(lc_id))
                    if usm_mid is None or case_entry is None:
                        continue
                    val_text = as_text(val).strip()
                    val_adj_text = as_text(val_adj).strip()
                    raw_val = val_text if val_text else val_adj_text
                    if not raw_val:
                        continue
                    mf = _parse_col_force(raw_val, length_m=member_lengths.get(usm_mid, 1.0))
                    if mf is None:
                        continue
                    case_name = case_entry[0]
                    new_member_forces.setdefault(case_name, {})[usm_mid] = mf
                    populated_case_names.add(case_name)
                    matched_members_set.add(usm_mid)
                    column_force_rows += 1
            elif "tblColForce" not in tables:
                warnings.append("Missing table tblColForce in dtlCalc.ydb")

            imported_cases = [
                case_by_id[lc_id][0]
                for lc_id in selected_ids
                if case_by_id[lc_id][0] in populated_case_names
            ]

        if "tblRCColDsn" in tables and calc_col_to_usm:
            try:
                col_design, rc_column_design_count, max_column_axial_ratio = (
                    _import_rc_col_design(conn, calc_col_to_usm)
                )
                new_concrete_design.update(col_design)
            except sqlite3.OperationalError as exc:
                warnings.append(f"Failed to query tblRCColDsn: {exc}")

        if "tblRCBeamDsn" in tables and calc_beam_to_usm:
            try:
                beam_design, rc_beam_design_count = _import_rc_beam_design(
                    conn, calc_beam_to_usm
                )
                new_concrete_design.update(beam_design)
            except sqlite3.OperationalError as exc:
                warnings.append(f"Failed to query tblRCBeamDsn: {exc}")

    merged_combinations = list(model.combinations) + new_combinations
    merged_load_patterns = list(model.load_patterns)
    existing_pat_ids = {lp.id for lp in merged_load_patterns}
    for comb in merged_combinations:
        for pat in comb.factors:
            if pat not in existing_pat_ids:
                existing_pat_ids.add(pat)
                merged_load_patterns.append(_make_load_pattern(pat))
    for case_name in imported_cases:
        if case_name in _KNOWN_LOAD_PATTERNS and case_name not in existing_pat_ids:
            existing_pat_ids.add(case_name)
            merged_load_patterns.append(_make_load_pattern(case_name))

    if model.results is not None:
        merged_forces = {k: dict(v) for k, v in model.results.member_forces.items()}
        for case_name, mmap in new_member_forces.items():
            merged_forces.setdefault(case_name, {}).update(mmap)
        merged_concrete = dict(model.results.concrete_design)
        merged_concrete.update(new_concrete_design)
        updated_results = model.results.model_copy(
            update={
                "member_forces": merged_forces,
                "concrete_design": merged_concrete,
            }
        )
    else:
        updated_results = UsmResults(
            member_forces=new_member_forces,
            concrete_design=new_concrete_design,
        )

    updated_model = model.model_copy(
        update={
            "load_patterns": merged_load_patterns,
            "combinations": merged_combinations,
            "results": updated_results,
        }
    )
    summary = DtlCalcImportSummary(
        calc_ydb_path=str(calc_path),
        available_cases=available_cases,
        imported_cases=imported_cases,
        beam_force_rows=beam_force_rows,
        column_force_rows=column_force_rows,
        matched_members=len(matched_members_set),
        combination_count=len(new_combinations),
        rc_column_design_count=rc_column_design_count,
        rc_beam_design_count=rc_beam_design_count,
        max_column_axial_ratio=max_column_axial_ratio,
        warnings=warnings,
    )
    return updated_model, summary
