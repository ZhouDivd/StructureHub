"""YDB slab area load, member line load, and joint point load decoders."""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

from structai.usm.schema import AreaLoad, LineLoad, PointLoad, SlabLineLoad
from structai.yjk.importer.models import (
    _MM_TO_M,
    YdbImportIndex,
    _as_float,
    _as_int,
    _is_yjk_inherit_sentinel,
    _NaturalFloor,
    _parse_csv_floats,
    _YdbJoint,
)
from structai.yjk.importer.tables import _resolve_load_type_map


def decode_slab_area_loads(
    area_id: str,
    slab_row: dict[str, Any],
    std_flr_id: int,
    std_flr_dead_kpa: dict[int, float],
    std_flr_live_kpa: dict[int, float],
    area_loads: list[AreaLoad],
) -> None:
    """Append DEAD/LIVE gravity :class:`AreaLoad` items for one slab, resolving ``9999`` inheritance."""
    for field_name, pattern, default_map in (
        ("dead", "DEAD", std_flr_dead_kpa),
        ("live", "LIVE", std_flr_live_kpa),
    ):
        val = _as_float(slab_row.get(field_name))
        if _is_yjk_inherit_sentinel(val):
            val = default_map.get(std_flr_id, 0.0)
        if abs(val) > 1.0e-9:
            area_loads.append(
                AreaLoad(area_id=area_id, pattern=pattern, direction="gravity", value=val)
            )


def _decode_line_load(
    mid: str,
    pattern: str,
    tok: list[float],
    mem_len: float,
) -> LineLoad | None:
    kind_code = _as_int(tok[0])
    if kind_code == 1:
        return LineLoad(
            member_id=mid,
            pattern=pattern,
            direction="gravity",
            val_i=tok[1],
            val_j=tok[1],
        )
    if kind_code == 11:
        val_i = tok[1]
        val_j = tok[2] if len(tok) > 2 else tok[1]
        a_m = tok[3] if len(tok) > 3 else 0.0
        span_m = tok[4] if len(tok) > 4 else mem_len
        dist_i = max(0.0, min(1.0, a_m / mem_len))
        dist_j = max(dist_i, min(1.0, (a_m + span_m) / mem_len))
        return LineLoad(
            member_id=mid,
            pattern=pattern,
            direction="gravity",
            val_i=val_i,
            val_j=val_j,
            dist_i=dist_i,
            dist_j=dist_j,
        )
    if kind_code == 21:
        return LineLoad(
            member_id=mid,
            pattern=pattern,
            direction="local_2",
            val_i=tok[1],
            val_j=tok[1],
        )
    return None


def decode_ydb_loads(
    floors: list[_NaturalFloor],
    all_load_segs: list[dict[str, Any]],
    load_sects: dict[int, tuple[int, str]],
    index: YdbImportIndex,
    member_lengths: dict[str, float],
    joints: dict[int, _YdbJoint],
    supported_jt_ids: set[int],
    get_or_create_node: Callable[[float, float, float], str],
    beam_support_candidates: list[tuple[int, int, str]],
) -> tuple[list[PointLoad], list[LineLoad], list[SlabLineLoad], int]:
    """Decode YDB ``tblLoadSeg`` + ``tblLoadSect`` records across all natural floors."""
    load_segs_by_std: dict[int, list[dict[str, Any]]] = {}
    for row in all_load_segs:
        load_segs_by_std.setdefault(_as_int(row.get("stdflrid")), []).append(row)
    load_type_map = _resolve_load_type_map(all_load_segs)

    point_loads: list[PointLoad] = []
    line_loads: list[LineLoad] = []
    slab_line_loads: list[SlabLineLoad] = []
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
                ll = _decode_line_load(mid, pattern, tok, member_lengths[mid])
                if ll is None:
                    skipped_unsupported_loads += 1
                else:
                    line_loads.append(ll)
            elif elem_kind == 0:
                nid = index.node_by_stdflr_jtid.get((flr.no, elem_id))
                if nid is None:
                    jt = joints.get(elem_id)
                    if jt is not None:
                        nid = get_or_create_node(
                            jt.x_mm * _MM_TO_M,
                            jt.y_mm * _MM_TO_M,
                            flr.top_m + jt.hdiff_mm * _MM_TO_M,
                        )
                        if jt.id in supported_jt_ids:
                            beam_support_candidates.append((flr.no, jt.id, nid))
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
            elif elem_kind == 65:
                aid = index.area_by_stdflr_slabid.get((flr.no, elem_id))
                paras = _parse_csv_floats(row.get("strparas1"))
                if aid is None or len(tok) < 2 or _as_int(tok[0]) != 71 or len(paras) < 5:
                    skipped_unsupported_loads += 1
                    continue
                ref_jt = joints.get(int(round(paras[0])))
                if ref_jt is None:
                    skipped_unsupported_loads += 1
                    continue
                p1 = (
                    round((ref_jt.x_mm + paras[1]) * _MM_TO_M, 4),
                    round((ref_jt.y_mm + paras[2]) * _MM_TO_M, 4),
                )
                p2 = (
                    round((ref_jt.x_mm + paras[3]) * _MM_TO_M, 4),
                    round((ref_jt.y_mm + paras[4]) * _MM_TO_M, 4),
                )
                if math.hypot(p2[0] - p1[0], p2[1] - p1[1]) < 1.0e-3:
                    continue
                val = tok[1]
                width = tok[2] if len(tok) > 2 and tok[2] > 1.0e-4 else 0.2
                slab_line_loads.append(
                    SlabLineLoad(
                        area_id=aid,
                        pattern=pattern,
                        direction="gravity",
                        p1=p1,
                        p2=p2,
                        val_i=val,
                        val_j=val,
                        width=width,
                    )
                )
            else:
                skipped_unsupported_loads += 1

    return point_loads, line_loads, slab_line_loads, skipped_unsupported_loads
