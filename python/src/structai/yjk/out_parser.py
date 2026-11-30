"""Parsers for YJK 8.1 ``设计结果\\*.out`` GBK output files and USM result merging."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from structai.usm.schema import (
    ConcreteDesignResult,
    MemberForceResult,
    ModalResult,
    ReactionResult,
    StoryDriftResult,
    UsmModel,
    UsmResults,
)

_RE_WZQ_MODE = re.compile(
    r"^\s*(\d+)\s+([0-9.]+)\s+([+-]?[0-9.]+)\s+[0-9.]+\(([0-9.]+)\+([0-9.]+)\)\s+([0-9.]+)\s*$"
)
_RE_WZQ_MASS_TOTAL_X = re.compile(r"X向平动振型参与质量系数总计[:：]\s*([0-9.]+)%")
_RE_WZQ_MASS_TOTAL_Y = re.compile(r"Y向平动振型参与质量系数总计[:：]\s*([0-9.]+)%")
_RE_WZQ_PERIOD_RATIO = re.compile(r"第1扭转周期\([^)]+\)/第1平动周期\([^)]+\)\s*=\s*([0-9.]+)")
_RE_WZQ_CQC_ROW = re.compile(
    r"^\s*(\d+)\s+(\d+)\s+([+-]?[0-9.]+)\s+([+-]?[0-9.]+)\(\s*([0-9.]+)%\)\s+([+-]?[0-9.]+)\s+([+-]?[0-9.]+)\s*$"
)
_RE_WZQ_MIN_SW_LIMIT = re.compile(r"按规范要求的([XY])向楼层最小剪重比\s*=\s*([0-9.]+)%")

_RE_WDISP_CASE = re.compile(r"===\s*工况\s*(\d+)\s*===\s*(.+)")
_RE_WDISP_ROW1 = re.compile(
    r"^\s*(\d+)\s+(\d+)\s+(\d+)\s+([+-]?[0-9.]+)\s+([+-]?[0-9.]+).*?\s+(\d+)\s*$"
)
_RE_WDISP_ROW2 = re.compile(
    r"^\s*(\d+)\s+([+-]?[0-9.]+)\s+([+-]?[0-9.]+).*?(?:1/\s*(\d+))"
)

_RE_WMASS_CONC_UNIT = re.compile(r"(?<!轻骨料)混凝土容重\s*\(kN/m3\)[:：]\s*([0-9.]+)")
_RE_WMASS_DEAD = re.compile(r"恒载总质量\s*\(t\)[:：]\s*([0-9.]+)")
_RE_WMASS_LIVE = re.compile(r"活载总质量\s*\(t\)[:：]\s*([0-9.]+)")
_RE_WMASS_TOTAL = re.compile(r"结构总质量\s*\(t\)[:：]\s*([0-9.]+)")
_RE_WMASS_AXIAL_ROW = re.compile(
    r"^\s*(\d+)\s+(\d+)\s+([+-]?[0-9.]+)\s+([+-]?[0-9.]+)\s+([+-]?[0-9.]+)\s+([+-]?[0-9.]+)\s*$"
)

_RE_WWNL_COL_HDR = re.compile(
    r"^\s*N-C\s*=\s*(\d+)\s+Node-i\s*=\s*(\d+)\s*,\s*Node-j\s*=\s*(\d+)\s*,\s*DL\s*=\s*([0-9.]+)\(m\)"
)
_RE_WWNL_BEAM_HDR = re.compile(
    r"^\s*N-B\s*=\s*(\d+)\s+Node-i\s*=\s*(\d+)\s*,\s*Node-j\s*=\s*(\d+)\s*,\s*Lb\s*=\s*([0-9.]+)\(m\)"
)
_RE_WWNL_CASE_ROW = re.compile(r"^(\*?)\s*\(\s*([^)]+?)\s*\)\s+(.+)$")

_RE_WPJ_COL_HDR = re.compile(r"^\s*N-C\s*=\s*(\d+)\b")
_RE_WPJ_BEAM_HDR = re.compile(r"^\s*N-B\s*=\s*(\d+)\b")
_RE_WPJ_UC = re.compile(r"\(\s*(\d+)\s*\)\s*Nu\s*=\s*[+-]?[0-9.]+\s+Uc\s*=\s*([0-9.]+)")


class YjkModalEntry(BaseModel):
    mode: int
    period_s: float
    frequency_hz: float
    angle_deg: float = 0.0
    trans_x: float = 0.0
    trans_y: float = 0.0
    torsion_z: float = 0.0


class YjkDesignSummary(BaseModel):
    story_no: int
    elem_no: int
    role: str
    governing_combo: str = ""
    pmm_ratio: float = 0.0
    as_top_cm2: float = 0.0
    as_bot_cm2: float = 0.0
    as_col_cm2: float = 0.0
    av_maj_cm2_per_m: float = 0.0
    warning_summary: str = ""


class YjkFloorCalcRow(BaseModel):
    """Per-floor text calculation-book summary aggregated from ``wmass.out`` and ``wzq.out``."""

    floor_no: int
    tower_no: int = 1
    mass_t: float = 0.0
    unit_mass_kg_m2: float = 0.0
    mass_ratio: float = 0.0
    eex: float = 0.0
    eey: float = 0.0
    ratx: float = 0.0
    raty: float = 0.0
    ratx1: float = 0.0
    raty1: float = 0.0
    rjx3_kn_m: float = 0.0
    rjy3_kn_m: float = 0.0
    seismic_vx_kn: float = 0.0
    seismic_vy_kn: float = 0.0
    shear_weight_x_pct: float = 0.0
    shear_weight_y_pct: float = 0.0
    stiff_weight_seismic_x: float = 0.0
    stiff_weight_seismic_y: float = 0.0
    stiff_weight_wind_x: float = 0.0
    stiff_weight_wind_y: float = 0.0
    shear_cap_x_kn: float = 0.0
    shear_cap_y_kn: float = 0.0
    shear_cap_ratio_x: float = 0.0
    shear_cap_ratio_y: float = 0.0


class YjkOverturningCheck(BaseModel):
    """Whole-building overturning moment check entry from ``wmass.out``."""

    case_label: str
    mr_knm: float
    mov_knm: float
    ratio: float
    zero_stress_pct: float = 0.0


class YjkParsedResults(BaseModel):
    concrete_unit_weight_kn_m3: float = 0.0
    dead_mass_t: float = 0.0
    live_mass_t: float = 0.0
    total_mass_t: float = 0.0
    modal_mass_x_pct: float = 0.0
    modal_mass_y_pct: float = 0.0
    torsion_period_ratio: float = 0.0
    shear_weight_limit_pct: float = 0.0
    min_shear_weight_x_pct: float = 0.0
    min_shear_weight_y_pct: float = 0.0
    min_stiffness_ratio_x: float = 0.0
    min_stiffness_ratio_y: float = 0.0
    min_stiff_weight_seismic_x: float = 0.0
    min_stiff_weight_seismic_y: float = 0.0
    min_stiff_weight_wind_x: float = 0.0
    min_stiff_weight_wind_y: float = 0.0
    modal: list[YjkModalEntry] = Field(default_factory=list)
    story_drifts: dict[str, list[StoryDriftResult]] = Field(default_factory=dict)
    base_reactions: dict[str, ReactionResult] = Field(default_factory=dict)
    floor_calc_rows: list[YjkFloorCalcRow] = Field(default_factory=list)
    overturning_checks: list[YjkOverturningCheck] = Field(default_factory=list)
    column_forces: dict[tuple[int, int], dict[str, MemberForceResult]] = Field(default_factory=dict)
    beam_forces: dict[tuple[int, int], dict[str, MemberForceResult]] = Field(default_factory=dict)
    design_checks: dict[tuple[str, int, int], YjkDesignSummary] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)


def _read_gbk(path: Path) -> str:
    return path.read_bytes().decode("gbk", errors="replace")


def _normalize_wdisp_case(case_num: int, title: str) -> str | None:
    t = title.strip()
    if "竖向恒载" in t:
        return "DL"
    if "竖向活载" in t:
        return "LL"
    if "X 方向地震" in t:
        return "EX"
    if "Y 方向地震" in t:
        return "EY"
    if "+X 方向风" in t:
        return "+WX"
    if "-X 方向风" in t:
        return "-WX"
    if "+Y 方向风" in t:
        return "+WY"
    if "-Y 方向风" in t:
        return "-WY"
    if "X 方向规定水平力" in t:
        return "EX_SPEC"
    if "Y 方向规定水平力" in t:
        return "EY_SPEC"
    return f"CASE_{case_num}"


def _story_drift_direction(case_name: str, title: str) -> str:
    if case_name.startswith("EX") or "WX" in case_name or "X 方向" in title:
        return "X"
    if case_name.startswith("EY") or "WY" in case_name or "Y 方向" in title:
        return "Y"
    return "X"


def parse_wzq_out(path: Path) -> tuple[list[YjkModalEntry], float, float, float]:
    """Parse ``wzq.out`` modal periods, directions, and mass participation percentages."""
    if not path.is_file():
        return [], 0.0, 0.0, 0.0
    text = _read_gbk(path)
    modes: list[YjkModalEntry] = []
    mass_x = 0.0
    mass_y = 0.0
    ratio = 0.0
    for line in text.splitlines():
        m = _RE_WZQ_MODE.match(line)
        if m:
            mode = int(m.group(1))
            period = float(m.group(2))
            freq = (1.0 / period) if period > 1e-9 else 0.0
            modes.append(
                YjkModalEntry(
                    mode=mode,
                    period_s=period,
                    frequency_hz=round(freq, 6),
                    angle_deg=float(m.group(3)),
                    trans_x=float(m.group(4)),
                    trans_y=float(m.group(5)),
                    torsion_z=float(m.group(6)),
                )
            )
            continue
        mx = _RE_WZQ_MASS_TOTAL_X.search(line)
        if mx:
            mass_x = float(mx.group(1))
            continue
        my = _RE_WZQ_MASS_TOTAL_Y.search(line)
        if my:
            mass_y = float(my.group(1))
            continue
        pr = _RE_WZQ_PERIOD_RATIO.search(line)
        if pr:
            ratio = float(pr.group(1))
    return modes, mass_x, mass_y, ratio


def parse_wdisp_out(
    path: Path,
    story_elevations: dict[int, float] | None = None,
) -> dict[str, list[StoryDriftResult]]:
    """Parse ``wdisp.out`` inter-story drift ratios by load case."""
    if not path.is_file():
        return {}
    lines = _read_gbk(path).splitlines()
    drifts: dict[str, list[StoryDriftResult]] = {}
    current_case: str | None = None
    current_title = ""
    i = 0
    while i < len(lines):
        line = lines[i]
        m_case = _RE_WDISP_CASE.search(line)
        if m_case:
            current_case = _normalize_wdisp_case(int(m_case.group(1)), m_case.group(2))
            current_title = m_case.group(2)
            i += 1
            continue
        if current_case and "竖向" not in current_title:
            m1 = _RE_WDISP_ROW1.match(line)
            if m1 and i + 1 < len(lines):
                m2 = _RE_WDISP_ROW2.match(lines[i + 1])
                if m2:
                    floor_no = int(m1.group(1))
                    h_mm = float(m1.group(6))
                    max_dx_mm = float(m2.group(2))
                    denom = int(m2.group(4))
                    if denom >= 9999 and h_mm > 0.0:
                        drift_val = max_dx_mm / h_mm
                    else:
                        drift_val = (1.0 / denom) if denom > 0 else 0.0
                    label = f"1/{denom}" if denom > 0 else f"{drift_val:.6f}"
                    z_m = (
                        float(story_elevations[floor_no])
                        if story_elevations and floor_no in story_elevations
                        else 0.0
                    )
                    drifts.setdefault(current_case, []).append(
                        StoryDriftResult(
                            story=f"{floor_no}F",
                            direction=_story_drift_direction(current_case, current_title),
                            drift=round(drift_val, 8),
                            label=label,
                            z=round(z_m, 4),
                        )
                    )
                    i += 2
                    continue
        i += 1

    # When no external story elevation map was passed, reconstruct cumulative top Z from story heights.
    if not story_elevations:
        # Derive floor heights by scanning first lateral case rows (floors are printed top-to-bottom).
        floor_heights_m: dict[int, float] = {}
        i = 0
        in_lat = False
        while i < len(lines):
            mc = _RE_WDISP_CASE.search(lines[i])
            if mc:
                in_lat = "竖向" not in mc.group(2)
                i += 1
                continue
            if in_lat:
                m1 = _RE_WDISP_ROW1.match(lines[i])
                if m1 and i + 1 < len(lines) and _RE_WDISP_ROW2.match(lines[i + 1]):
                    floor_heights_m.setdefault(int(m1.group(1)), float(m1.group(6)) / 1000.0)
                    i += 2
                    continue
            i += 1
        if floor_heights_m:
            cum_z: dict[int, float] = {}
            running = 0.0
            for fno in sorted(floor_heights_m):
                running += floor_heights_m[fno]
                cum_z[fno] = round(running, 4)
            for rows in drifts.values():
                for row in rows:
                    s = row.story.rstrip("Ff")
                    if s.isdigit() and int(s) in cum_z:
                        row.z = cum_z[int(s)]
    return drifts


def parse_wmass_out(path: Path) -> tuple[dict[str, float], dict[str, ReactionResult], list[str]]:
    """Parse ``wmass.out`` unit weight, floor mass, base balance reactions, and stability notes."""
    if not path.is_file():
        return {}, {}, []
    lines = _read_gbk(path).splitlines()
    metrics: dict[str, float] = {}
    reactions: dict[str, ReactionResult] = {}
    warnings: list[str] = []

    section = ""
    for line in lines:
        if m := _RE_WMASS_CONC_UNIT.search(line):
            metrics["concrete_unit_weight_kn_m3"] = float(m.group(1))
        elif m := _RE_WMASS_DEAD.search(line):
            metrics["dead_mass_t"] = float(m.group(1))
        elif m := _RE_WMASS_LIVE.search(line):
            metrics["live_mass_t"] = float(m.group(1))
        elif m := _RE_WMASS_TOTAL.search(line):
            metrics["total_mass_t"] = float(m.group(1))
        elif "恒、活荷载作用下轴力平衡验算" in line:
            section = "axial_balance"
            continue
        elif "风荷载作用下剪力平衡验算" in line:
            section = "wind_balance"
            continue
        elif "楼层抗剪承载力验算" in line:
            section = ""
        elif "未通过" in line or "未满足" in line:
            warnings.append(line.strip())

        if section in {"axial_balance", "wind_balance"}:
            mr = _RE_WMASS_AXIAL_ROW.match(line)
            if mr and int(mr.group(1)) == 1:
                v1, v2, v3, v4 = (float(mr.group(k)) for k in range(3, 7))
                if section == "axial_balance":
                    reactions["DL"] = ReactionResult(fx=0.0, fy=0.0, fz=v2, mx=0.0, my=0.0, mz=0.0)
                    reactions["LL"] = ReactionResult(fx=0.0, fy=0.0, fz=v4, mx=0.0, my=0.0, mz=0.0)
                else:
                    reactions["+WX"] = ReactionResult(fx=-v2, fy=0.0, fz=0.0, mx=0.0, my=0.0, mz=0.0)
                    reactions["+WY"] = ReactionResult(fx=0.0, fy=-v4, fz=0.0, mx=0.0, my=0.0, mz=0.0)
    return metrics, reactions, warnings


def _parse_floats(raw: str) -> list[float]:
    return [float(tok) for tok in raw.split()]


def parse_wwnl_out(
    path: Path,
    story_no: int,
) -> tuple[
    dict[tuple[int, int], dict[str, MemberForceResult]],
    dict[tuple[int, int], dict[str, MemberForceResult]],
]:
    """Parse one ``wwnl{story}.out`` file into per-member standard forces."""
    if not path.is_file():
        return {}, {}
    lines = _read_gbk(path).splitlines()
    col_forces: dict[tuple[int, int], dict[str, MemberForceResult]] = {}
    beam_forces: dict[tuple[int, int], dict[str, MemberForceResult]] = {}

    mode = ""
    cur_elem: int | None = None
    cur_len = 0.0
    i = 0
    while i < len(lines):
        line = lines[i]
        if "柱标准内力输出" in line:
            mode = "col"
            cur_elem = None
            i += 1
            continue
        if "梁标准内力输出" in line:
            mode = "beam"
            cur_elem = None
            i += 1
            continue
        if "调整前内力：" in line:
            mode = ""
            cur_elem = None
            i += 1
            continue

        if mode == "col":
            mc = _RE_WWNL_COL_HDR.match(line)
            if mc:
                cur_elem = int(mc.group(1))
                cur_len = float(mc.group(4))
                i += 1
                continue
            mrow = _RE_WWNL_CASE_ROW.match(line)
            if mrow and cur_elem is not None:
                is_star, case_name, rest = mrow.group(1), mrow.group(2).strip(), mrow.group(3)
                vals = _parse_floats(rest)
                if len(vals) >= 7:
                    sx, sy, axial, mx_b, my_b, mx_t, my_t = vals[:7]
                    target = col_forces.setdefault((story_no, cur_elem), {})
                    if not is_star or case_name not in target:
                        target[case_name] = MemberForceResult(
                            stations=[0.0, cur_len],
                            p=[axial, axial],
                            v2=[sx, sx],
                            v3=[sy, sy],
                            t=[0.0, 0.0],
                            m2=[my_b, -my_t],
                            m3=[mx_b, -mx_t],
                        )
        elif mode == "beam":
            mb = _RE_WWNL_BEAM_HDR.match(line)
            if mb:
                cur_elem = int(mb.group(1))
                cur_len = float(mb.group(4))
                i += 1
                continue
            mrow = _RE_WWNL_CASE_ROW.match(line)
            if mrow and cur_elem is not None:
                is_star, case_name, rest = mrow.group(1), mrow.group(2).strip(), mrow.group(3)
                vals = _parse_floats(rest)
                target = beam_forces.setdefault((story_no, cur_elem), {})
                if len(vals) == 10 and i + 1 < len(lines):
                    mrow2 = _RE_WWNL_CASE_ROW.match(lines[i + 1])
                    same_case = bool(mrow2 and mrow2.group(2).strip() == case_name)
                    vals2 = _parse_floats(mrow2.group(3)) if same_case else []
                    if len(vals2) == 10:
                        moments = vals[:9]
                        nmax = vals[9]
                        shears = vals2[:9]
                        tmax = vals2[9]
                        stations = [round(cur_len * k / 8.0, 6) for k in range(9)]
                        if not is_star or case_name not in target:
                            target[case_name] = MemberForceResult(
                                stations=stations,
                                p=[nmax] * 9,
                                v2=shears,
                                v3=[0.0] * 9,
                                t=[tmax] * 9,
                                m2=[0.0] * 9,
                                m3=moments,
                            )
                        i += 2
                        continue
                elif len(vals) == 8:
                    mi, mj, vmax, nmax, tmax, myi, myj, vymax = vals
                    if not is_star or case_name not in target:
                        target[case_name] = MemberForceResult(
                            stations=[0.0, cur_len],
                            p=[nmax, nmax],
                            v2=[vmax, vmax],
                            v3=[vymax, vymax],
                            t=[tmax, tmax],
                            m2=[myi, myj],
                            m3=[mi, mj],
                        )
        i += 1
    return col_forces, beam_forces


def parse_wpj_out(path: Path, story_no: int) -> dict[tuple[str, int, int], YjkDesignSummary]:
    """Parse one ``wpj{story}.out`` file into column and beam design summaries."""
    if not path.is_file():
        return {}
    lines = _read_gbk(path).splitlines()
    checks: dict[tuple[str, int, int], YjkDesignSummary] = {}
    mode = ""
    cur: YjkDesignSummary | None = None
    col_asc_mm2 = 0.0
    col_faces_mm2: dict[str, float] = {}

    def flush() -> None:
        nonlocal col_asc_mm2, col_faces_mm2
        if cur is not None:
            if cur.role == "column" and col_faces_mm2:
                if len(col_faces_mm2) == 4:
                    total_mm2 = sum(col_faces_mm2.values()) - 4.0 * col_asc_mm2
                    total_mm2 = max(total_mm2, max(col_faces_mm2.values()))
                    cur.as_col_cm2 = max(cur.as_col_cm2, round(total_mm2 / 100.0, 2))
                else:
                    cur.as_col_cm2 = max(cur.as_col_cm2, round(max(col_faces_mm2.values()) / 100.0, 2))
            checks[(cur.role, cur.story_no, cur.elem_no)] = cur
        col_asc_mm2 = 0.0
        col_faces_mm2 = {}

    for line in lines:
        if "柱配筋设计及验算" in line:
            flush()
            cur = None
            mode = "column"
            continue
        if "梁配筋设计及验算" in line:
            flush()
            cur = None
            mode = "beam"
            continue
        if "支撑配筋设计及验算" in line or "墙柱配筋设计及验算" in line:
            flush()
            cur = None
            mode = ""
            continue

        if mode == "column":
            mc = _RE_WPJ_COL_HDR.match(line)
            if mc:
                flush()
                cur = YjkDesignSummary(story_no=story_no, elem_no=int(mc.group(1)), role="column")
                continue
            if cur is None:
                continue
            if muc := _RE_WPJ_UC.search(line):
                cur.governing_combo = f"Combo {muc.group(1)}"
                cur.pmm_ratio = float(muc.group(2))
                if "Asc=" in line:
                    try:
                        col_asc_mm2 = float(line.split("Asc=", 1)[1].split()[0])
                    except (ValueError, IndexError):
                        pass
            elif line.lstrip().startswith("("):
                for key in ("Asxt=", "Asyt=", "Asxb=", "Asyb="):
                    if key in line:
                        try:
                            val = float(line.split(key, 1)[1].split()[0])
                            col_faces_mm2[key] = max(col_faces_mm2.get(key, 0.0), val)
                        except (ValueError, IndexError):
                            pass
                for key in ("Ast=", "Asb="):
                    if key in line:
                        try:
                            val = float(line.split(key, 1)[1].split()[0])
                            cur.as_col_cm2 = max(cur.as_col_cm2, round(val / 100.0, 2))
                        except (ValueError, IndexError):
                            pass
            elif line.lstrip().startswith("**"):
                msg = line.strip().lstrip("*").strip()
                cur.warning_summary = f"{cur.warning_summary}; {msg}".strip("; ")
        elif mode == "beam":
            mb = _RE_WPJ_BEAM_HDR.match(line)
            if mb:
                flush()
                cur = YjkDesignSummary(story_no=story_no, elem_no=int(mb.group(1)), role="beam")
                continue
            if cur is None:
                continue
            s = line.lstrip()
            if s.startswith("Top Ast"):
                vals = _parse_floats(s[len("Top Ast"):])
                if vals:
                    cur.as_top_cm2 = max(cur.as_top_cm2, round(max(vals) / 100.0, 2))
            elif s.startswith("Btm Ast"):
                vals = _parse_floats(s[len("Btm Ast"):])
                if vals:
                    cur.as_bot_cm2 = max(cur.as_bot_cm2, round(max(vals) / 100.0, 2))
            elif s.startswith("Asv"):
                vals = _parse_floats(s[len("Asv"):])
                if vals:
                    cur.av_maj_cm2_per_m = max(cur.av_maj_cm2_per_m, round(max(vals) / 100.0, 2))
            elif s.startswith("**"):
                msg = s.lstrip("*").strip()
                cur.warning_summary = f"{cur.warning_summary}; {msg}".strip("; ")

    flush()
    return checks


def _parse_wmass_floor_details(
    lines: list[str],
    rows_by_floor: dict[int, YjkFloorCalcRow],
) -> tuple[dict[str, float], list[YjkOverturningCheck]]:
    """Extract mass distribution, stiffness/eccentricity, overturning, stability, and shear capacity."""
    scalars: dict[str, float] = {}
    overturning: list[YjkOverturningCheck] = []
    section = ""
    stab_mode = ""
    cur_floor: int | None = None
    cur_tower = 1

    re_mass_row = re.compile(
        r"^\s*(\d+)\s+(\d+)\s+([+-]?[0-9.]+(?:[Ee][+-]?\d+)?)\s+([+-]?[0-9.]+)\s+([+-]?[0-9.]+)\s*$"
    )
    re_floor_hdr = re.compile(r"^\s*Floor\s+No\.\s*(\d+)\s+Tower\s+No\.\s*(\d+)")
    re_kv_pair = re.compile(r"([A-Za-z0-9_]+)\s*=\s*([+-]?[0-9.]+(?:[Ee][+-]?\d+)?)")
    re_min_stiff = re.compile(r"([XY])方向最小刚度比[:：]\s*([0-9.]+)")
    re_overturn = re.compile(
        r"^\s*([XY]向风|[XY]地震)\s+([+-]?[0-9.]+(?:[Ee][+-]?\d+)?)\s+([+-]?[0-9.]+(?:[Ee][+-]?\d+)?)\s+([+-]?[0-9.]+)\s+([+-]?[0-9.]+)\s*$"
    )
    re_stab_row = re.compile(
        r"^\s*(\d+)\s+(\d+)\s+([+-]?[0-9.]+(?:[Ee][+-]?\d+)?)\s+([+-]?[0-9.]+(?:[Ee][+-]?\d+)?)\s+([+-]?[0-9.]+)\s+([+-]?[0-9.]+)\s+([+-]?[0-9.]+)\s+([+-]?[0-9.]+)\s*$"
    )
    re_shear_cap = re.compile(
        r"^\s*(\d+)\s+(\d+)\s+([+-]?[0-9.]+(?:[Ee][+-]?\d+)?)\s+([+-]?[0-9.]+(?:[Ee][+-]?\d+)?)\s+([+-]?[0-9.]+)\s+([+-]?[0-9.]+)\s*$"
    )

    def get_row(fno: int, tno: int = 1) -> YjkFloorCalcRow:
        row = rows_by_floor.get(fno)
        if row is None:
            row = YjkFloorCalcRow(floor_no=fno, tower_no=tno)
            rows_by_floor[fno] = row
        return row

    for line in lines:
        if "各楼层质量、单位面积质量分布" in line:
            section = "mass_dist"
            continue
        if "各层刚心、偏心率、相邻层侧移刚度比等计算信息" in line:
            section = "stiffness"
            continue
        if "结构整体抗倾覆验算" in line:
            section = "overturn"
            continue
        if "结构整体稳定验算" in line:
            section = "stability"
            stab_mode = ""
            continue
        if (
            "二阶效应系数" in line
            or "结构抗震验算" in line
            or "风振舒适度验算" in line
            or "内外力平衡验算" in line
        ):
            section = ""
            continue
        if "楼层抗剪承载力验算" in line:
            section = "shear_cap"
            continue

        if section == "mass_dist":
            if m := re_mass_row.match(line):
                row = get_row(int(m.group(1)), int(m.group(2)))
                # wmass outputs mass in kg (1.32E+05 kg = 132.0 t)
                row.mass_t = round(float(m.group(3)) / 1000.0, 3)
                row.unit_mass_kg_m2 = float(m.group(4))
                row.mass_ratio = float(m.group(5))
        elif section == "stiffness":
            if m := re_floor_hdr.match(line):
                cur_floor = int(m.group(1))
                cur_tower = int(m.group(2))
                get_row(cur_floor, cur_tower)
                continue
            if m := re_min_stiff.search(line):
                scalars[f"min_stiffness_ratio_{m.group(1).lower()}"] = float(m.group(2))
                continue
            if cur_floor is not None:
                row = get_row(cur_floor, cur_tower)
                for k, v in re_kv_pair.findall(line):
                    val = float(v)
                    if k == "Eex":
                        row.eex = val
                    elif k == "Eey":
                        row.eey = val
                    elif k == "Ratx":
                        row.ratx = val
                    elif k == "Raty":
                        row.raty = val
                    elif k == "Ratx1":
                        row.ratx1 = val
                    elif k == "Raty1":
                        row.raty1 = val
                    elif k == "RJX3":
                        row.rjx3_kn_m = val
                    elif k == "RJY3":
                        row.rjy3_kn_m = val
        elif section == "overturn":
            if m := re_overturn.match(line):
                overturning.append(
                    YjkOverturningCheck(
                        case_label=m.group(1),
                        mr_knm=float(m.group(2)),
                        mov_knm=float(m.group(3)),
                        ratio=float(m.group(4)),
                        zero_stress_pct=float(m.group(5)),
                    )
                )
        elif section == "stability":
            s = line.strip()
            if s.startswith("地震"):
                stab_mode = "seismic"
                continue
            if s.startswith("风荷载"):
                stab_mode = "wind"
                continue
            if stab_mode and (m := re_stab_row.match(line)):
                row = get_row(int(m.group(1)), int(m.group(2)))
                sw_x, sw_y = float(m.group(7)), float(m.group(8))
                if stab_mode == "seismic":
                    row.stiff_weight_seismic_x = sw_x
                    row.stiff_weight_seismic_y = sw_y
                    scalars["min_stiff_weight_seismic_x"] = min(
                        scalars.get("min_stiff_weight_seismic_x", sw_x), sw_x
                    )
                    scalars["min_stiff_weight_seismic_y"] = min(
                        scalars.get("min_stiff_weight_seismic_y", sw_y), sw_y
                    )
                else:
                    row.stiff_weight_wind_x = sw_x
                    row.stiff_weight_wind_y = sw_y
                    scalars["min_stiff_weight_wind_x"] = min(
                        scalars.get("min_stiff_weight_wind_x", sw_x), sw_x
                    )
                    scalars["min_stiff_weight_wind_y"] = min(
                        scalars.get("min_stiff_weight_wind_y", sw_y), sw_y
                    )
        elif section == "shear_cap":
            if m := re_shear_cap.match(line):
                row = get_row(int(m.group(1)), int(m.group(2)))
                row.shear_cap_x_kn = float(m.group(3))
                row.shear_cap_y_kn = float(m.group(4))
                row.shear_cap_ratio_x = float(m.group(5))
                row.shear_cap_ratio_y = float(m.group(6))

    return scalars, overturning


def _parse_wzq_shear_weight(
    path: Path,
    rows_by_floor: dict[int, YjkFloorCalcRow],
) -> dict[str, float]:
    """Extract per-floor CQC seismic shear forces and shear-weight ratios from ``wzq.out``."""
    if not path.is_file():
        return {}
    lines = _read_gbk(path).splitlines()
    scalars: dict[str, float] = {}
    cur_dir = ""
    for line in lines:
        if "各层 X 方向的作用力" in line:
            cur_dir = "X"
            continue
        if "各层 Y 方向的作用力" in line:
            cur_dir = "Y"
            continue
        if m := _RE_WZQ_MIN_SW_LIMIT.search(line):
            scalars["shear_weight_limit_pct"] = max(
                scalars.get("shear_weight_limit_pct", 0.0), float(m.group(2))
            )
            continue
        if cur_dir and (m := _RE_WZQ_CQC_ROW.match(line)):
            fno, tno = int(m.group(1)), int(m.group(2))
            vx = float(m.group(4))
            sw_pct = float(m.group(5))
            row = rows_by_floor.get(fno)
            if row is None:
                row = YjkFloorCalcRow(floor_no=fno, tower_no=tno)
                rows_by_floor[fno] = row
            if cur_dir == "X":
                row.seismic_vx_kn = vx
                row.shear_weight_x_pct = sw_pct
                scalars["min_shear_weight_x_pct"] = min(
                    scalars.get("min_shear_weight_x_pct", sw_pct), sw_pct
                )
            else:
                row.seismic_vy_kn = vx
                row.shear_weight_y_pct = sw_pct
                scalars["min_shear_weight_y_pct"] = min(
                    scalars.get("min_shear_weight_y_pct", sw_pct), sw_pct
                )
    return scalars


def parse_yjk_output_dir(out_dir: str | Path) -> YjkParsedResults:
    """Parse all available ``*.out`` files under a YJK ``设计结果`` (or project) directory."""
    root = Path(out_dir)
    if (root / "设计结果").is_dir():
        root = root / "设计结果"

    modes, mass_x, mass_y, period_ratio = parse_wzq_out(root / "wzq.out")
    drifts = parse_wdisp_out(root / "wdisp.out")
    metrics, reactions, mass_warnings = parse_wmass_out(root / "wmass.out")

    rows_by_floor: dict[int, YjkFloorCalcRow] = {}
    wmass_scalars: dict[str, float] = {}
    overturning: list[YjkOverturningCheck] = []
    if (root / "wmass.out").is_file():
        wmass_scalars, overturning = _parse_wmass_floor_details(
            _read_gbk(root / "wmass.out").splitlines(), rows_by_floor
        )
    wzq_scalars = _parse_wzq_shear_weight(root / "wzq.out", rows_by_floor)

    col_forces: dict[tuple[int, int], dict[str, MemberForceResult]] = {}
    beam_forces: dict[tuple[int, int], dict[str, MemberForceResult]] = {}
    for fp in sorted(root.glob("wwnl*.out")):
        stem = fp.stem.lower()
        suffix = stem.removeprefix("wwnl")
        if suffix.isdigit():
            cf, bf = parse_wwnl_out(fp, int(suffix))
            col_forces.update(cf)
            beam_forces.update(bf)

    design_checks: dict[tuple[str, int, int], YjkDesignSummary] = {}
    for fp in sorted(root.glob("wpj*.out")):
        suffix = fp.stem.lower().removeprefix("wpj")
        if suffix.isdigit():
            design_checks.update(parse_wpj_out(fp, int(suffix)))

    warnings = list(mass_warnings)
    warn_file = root / "warnning.out"
    if warn_file.is_file():
        for ln in _read_gbk(warn_file).splitlines():
            s = ln.strip()
            if s and not s.startswith("*") and "警告信息输出文件" not in s:
                warnings.append(s)

    floor_calc_rows = [rows_by_floor[k] for k in sorted(rows_by_floor)]

    return YjkParsedResults(
        concrete_unit_weight_kn_m3=metrics.get("concrete_unit_weight_kn_m3", 0.0),
        dead_mass_t=metrics.get("dead_mass_t", 0.0),
        live_mass_t=metrics.get("live_mass_t", 0.0),
        total_mass_t=metrics.get("total_mass_t", 0.0),
        modal_mass_x_pct=mass_x,
        modal_mass_y_pct=mass_y,
        torsion_period_ratio=period_ratio,
        shear_weight_limit_pct=wzq_scalars.get("shear_weight_limit_pct", 0.0),
        min_shear_weight_x_pct=wzq_scalars.get("min_shear_weight_x_pct", 0.0),
        min_shear_weight_y_pct=wzq_scalars.get("min_shear_weight_y_pct", 0.0),
        min_stiffness_ratio_x=wmass_scalars.get("min_stiffness_ratio_x", 0.0),
        min_stiffness_ratio_y=wmass_scalars.get("min_stiffness_ratio_y", 0.0),
        min_stiff_weight_seismic_x=wmass_scalars.get("min_stiff_weight_seismic_x", 0.0),
        min_stiff_weight_seismic_y=wmass_scalars.get("min_stiff_weight_seismic_y", 0.0),
        min_stiff_weight_wind_x=wmass_scalars.get("min_stiff_weight_wind_x", 0.0),
        min_stiff_weight_wind_y=wmass_scalars.get("min_stiff_weight_wind_y", 0.0),
        modal=modes,
        story_drifts=drifts,
        base_reactions=reactions,
        floor_calc_rows=floor_calc_rows,
        overturning_checks=overturning,
        column_forces=col_forces,
        beam_forces=beam_forces,
        design_checks=design_checks,
        warnings=warnings,
    )


def _build_member_lookup(
    mapping_data: dict[str, Any] | None,
) -> dict[tuple[str, int, int], str]:
    if not mapping_data:
        return {}
    lookup: dict[tuple[str, int, int], str] = {}
    members = mapping_data.get("members", {})
    if isinstance(members, dict):
        for usm_id, entry in members.items():
            if not isinstance(entry, dict):
                continue
            kind = str(entry.get("kind", "")).lower()
            story_no = int(entry.get("story_no", 1))
            seq = int(entry.get("story_elem_no", 0))
            if kind and seq > 0:
                lookup[(kind, story_no, seq)] = str(usm_id)
    return lookup


def populate_usm_from_yjk_results(
    model: UsmModel,
    parsed: YjkParsedResults,
    mapping_path: str | Path | None = None,
) -> UsmModel:
    """Attach parsed YJK results onto a copy of ``model`` using ``mapping.json`` ID alignment."""
    mapping_data: dict[str, Any] | None = None
    if mapping_path is not None and Path(mapping_path).is_file():
        mapping_data = json.loads(Path(mapping_path).read_text(encoding="utf-8"))

    member_lookup = _build_member_lookup(mapping_data)
    member_forces: dict[str, dict[str, MemberForceResult]] = {}

    for (story_no, elem_no), case_map in parsed.column_forces.items():
        usm_id = member_lookup.get(("column", story_no, elem_no), f"YJK_C_{story_no}_{elem_no}")
        for case_name, mf in case_map.items():
            member_forces.setdefault(case_name, {})[usm_id] = mf

    for (story_no, elem_no), case_map in parsed.beam_forces.items():
        usm_id = member_lookup.get(("beam", story_no, elem_no), f"YJK_B_{story_no}_{elem_no}")
        for case_name, mf in case_map.items():
            member_forces.setdefault(case_name, {})[usm_id] = mf

    concrete_design: dict[str, ConcreteDesignResult] = {}
    for (role, story_no, elem_no), chk in parsed.design_checks.items():
        usm_id = member_lookup.get((role, story_no, elem_no), f"YJK_{role[0].upper()}_{story_no}_{elem_no}")
        concrete_design[usm_id] = ConcreteDesignResult(
            role=role,
            governing_combo=chk.governing_combo,
            as_top_cm2=chk.as_top_cm2,
            as_bot_cm2=chk.as_bot_cm2,
            as_col_cm2=chk.as_col_cm2,
            pmm_ratio=chk.pmm_ratio,
            av_maj_cm2_per_m=chk.av_maj_cm2_per_m,
            warning_summary=chk.warning_summary,
        )

    story_z_by_no: dict[int, float] = {}
    story_name_by_no: dict[int, str] = {}
    if mapping_data and isinstance(mapping_data.get("stories"), list):
        for st in mapping_data["stories"]:
            if isinstance(st, dict) and "story_no" in st and "top_m" in st:
                sno = int(st["story_no"])
                story_z_by_no[sno] = float(st["top_m"])
                if st.get("name"):
                    story_name_by_no[sno] = str(st["name"])

    story_drifts: dict[str, list[StoryDriftResult]] = {}
    for cname, rows in parsed.story_drifts.items():
        updated_rows: list[StoryDriftResult] = []
        for r in rows:
            s_tok = r.story.rstrip("Ff")
            sno = int(s_tok) if s_tok.isdigit() else 0
            z_val = story_z_by_no.get(sno, r.z)
            s_name = story_name_by_no.get(sno, r.story)
            updated_rows.append(
                r.model_copy(update={"story": s_name, "z": round(float(z_val), 4)})
            )
        story_drifts[cname] = updated_rows

    results = UsmResults(
        modal=[
            ModalResult(mode=m.mode, period_s=m.period_s, frequency_hz=m.frequency_hz)
            for m in parsed.modal
        ],
        base_reactions=dict(parsed.base_reactions),
        story_drifts=story_drifts,
        member_forces=member_forces,
        concrete_design=concrete_design,
    )
    return model.model_copy(update={"results": results})
