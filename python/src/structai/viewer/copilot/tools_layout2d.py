"""2D underlay inspection and structural layout Copilot tools."""

from __future__ import annotations

from typing import Any

from structai.usm import StoryDef, UsmModel
from structai.viewer.copilot.tools import (
    CopilotHost,
    ToolOutcome,
    ToolRegistry,
    ToolSpec,
    _require_session,
)


def _require_underlay(host: CopilotHost) -> Any:
    getter = getattr(host, "get_underlay", None)
    ul = getter() if callable(getter) else None
    if ul is None:
        raise ValueError("No DXF/PDF underlay is currently loaded in the 2D Layout view.")
    return ul


def _resolve_working_plane(host: CopilotHost, model: UsmModel, story_z_m: float | None = None) -> Any:
    from structai.viewer.layout2d.working_plane import WorkingPlane, build_working_planes

    planes = build_working_planes(model)
    if story_z_m is not None:
        target_z = float(story_z_m)
        for p in planes:
            if p.kind in ("story_plan", "z_cut") and abs(p.z_top_m - target_z) <= 0.1:
                return p
        z_bot = round(max(0.0, target_z - 3.6) if target_z > 0.1 else target_z - 3.6, 4)
        return WorkingPlane(
            kind="story_plan",
            name=f"Z={target_z:.2f}m",
            origin_m=(0.0, 0.0, target_z),
            z_bot_m=z_bot,
            z_top_m=target_z,
        )
    getter = getattr(host, "get_layout2d_plane", None)
    active = getter() if callable(getter) else None
    if active is not None:
        return active
    return planes[0]


def _handle_underlay_list_layers(host: CopilotHost, _args: dict[str, Any]) -> ToolOutcome:
    ul = _require_underlay(host)
    layer_list = [
        {
            "name": name,
            "visible": bool(st.visible),
            "dimmed": bool(st.dimmed),
            "color": st.color,
            "segment_count": int(st.segment_count),
            "text_count": int(st.text_count),
        }
        for name, st in ul.layers.items()
    ]
    total_segs = sum(int(st.segment_count) for st in ul.layers.values())
    total_texts = len(getattr(ul, "texts", []) or [])
    return ToolOutcome(
        ok=True,
        summary=(
            f"Underlay `{ul.source_path}` ({ul.source_format}): "
            f"{len(layer_list)} layer(s), {total_segs} segment(s), {total_texts} text label(s)."
        ),
        data={
            "source_path": str(ul.source_path),
            "source_format": str(ul.source_format),
            "unit_scale_to_m": float(ul.unit_scale_to_m),
            "layers": layer_list,
            "total_segments": total_segs,
            "total_texts": total_texts,
        },
    )


def _handle_underlay_detect_grids(host: CopilotHost, args: dict[str, Any]) -> ToolOutcome:
    from structai.viewer.layout2d.underlay_detect import detect_grids_from_underlay

    ul = _require_underlay(host)
    raw_layers = args.get("layers")
    layers = [str(x) for x in raw_layers] if isinstance(raw_layers, list) and raw_layers else None
    xs, ys = detect_grids_from_underlay(
        ul,
        layers=layers,
        min_length_m=float(args.get("min_length_m", 2.0)),
        angle_tol_deg=float(args.get("angle_tol_deg", 1.5)),
    )
    return ToolOutcome(
        ok=True,
        summary=f"Detected {len(xs)} X-grid(s) and {len(ys)} Y-grid(s) from underlay.",
        data={"grid_xs_m": xs, "grid_ys_m": ys},
    )


def _in_range(val: float, rng: Any, tol: float = 0.05) -> bool:
    if not isinstance(rng, (list, tuple)) or len(rng) != 2:
        return True
    lo, hi = float(rng[0]), float(rng[1])
    if lo > hi:
        lo, hi = hi, lo
    return (lo - tol) <= val <= (hi + tol)


def _poly_centroid(poly: list[tuple[float, float]]) -> tuple[float, float]:
    if not poly:
        return (0.0, 0.0)
    return (
        sum(pt[0] for pt in poly) / len(poly),
        sum(pt[1] for pt in poly) / len(poly),
    )


def _handle_underlay_query_entities(host: CopilotHost, args: dict[str, Any]) -> ToolOutcome:
    ul = _require_underlay(host)
    raw_layers = args.get("layers")
    layer_filter = (
        {str(x).lower() for x in raw_layers}
        if isinstance(raw_layers, list) and raw_layers
        else None
    )
    text_filter = str(args.get("text_contains") or "").strip().lower()
    x_rng = args.get("x_range")
    y_rng = args.get("y_range")
    limit = max(1, min(200, int(args.get("limit", 60))))

    segs = ul.visible_segments_array()
    seg_layers = ul.visible_segment_layers()
    matched_segs: list[list[Any]] = []
    total_segs = 0
    bx0, by0, bx1, by1 = float("inf"), float("inf"), float("-inf"), float("-inf")
    for i in range(len(segs)):
        lyr = str(seg_layers[i])
        if layer_filter is not None and lyr.lower() not in layer_filter:
            continue
        x1, y1, x2, y2 = float(segs[i, 0]), float(segs[i, 1]), float(segs[i, 2]), float(segs[i, 3])
        mx, my = 0.5 * (x1 + x2), 0.5 * (y1 + y2)
        if not (_in_range(mx, x_rng) and _in_range(my, y_rng)):
            continue
        total_segs += 1
        bx0 = min(bx0, x1, x2)
        bx1 = max(bx1, x1, x2)
        by0 = min(by0, y1, y2)
        by1 = max(by1, y1, y2)
        if len(matched_segs) < limit:
            matched_segs.append([round(x1, 4), round(y1, 4), round(x2, 4), round(y2, 4), lyr])

    matched_texts: list[dict[str, Any]] = []
    total_texts = 0
    for txt in ul.visible_texts():
        lyr = str(getattr(txt, "layer", ""))
        if layer_filter is not None and lyr.lower() not in layer_filter:
            continue
        raw_t = str(getattr(txt, "text", ""))
        if text_filter and text_filter not in raw_t.lower():
            continue
        tx, ty = float(txt.position[0]), float(txt.position[1])
        if not (_in_range(tx, x_rng) and _in_range(ty, y_rng)):
            continue
        total_texts += 1
        if len(matched_texts) < limit:
            matched_texts.append({"text": raw_t, "xy": [round(tx, 4), round(ty, 4)], "layer": lyr})

    bounds = (
        [round(bx0, 3), round(by0, 3), round(bx1, 3), round(by1, 3)]
        if total_segs > 0
        else (list(ul.bounds()) if ul.bounds() is not None else None)
    )
    return ToolOutcome(
        ok=True,
        summary=(
            f"Queried underlay `{ul.source_path}`: {total_segs} segment(s) "
            f"(showing {len(matched_segs)}), {total_texts} text label(s) (showing {len(matched_texts)})."
        ),
        data={
            "source_path": str(ul.source_path),
            "unit_scale_to_m": float(ul.unit_scale_to_m),
            "bounds_xy": bounds,
            "total_segments": total_segs,
            "segments": matched_segs,
            "segments_truncated": total_segs > len(matched_segs),
            "total_texts": total_texts,
            "texts": matched_texts,
            "texts_truncated": total_texts > len(matched_texts),
        },
    )


def _handle_underlay_detect_columns_walls(host: CopilotHost, args: dict[str, Any]) -> ToolOutcome:
    from structai.viewer.layout2d.underlay_detect import detect_columns_and_walls_from_underlay

    ul = _require_underlay(host)
    col_layers = args.get("col_layers")
    wall_layers = args.get("wall_layers")
    limit = max(1, min(150, int(args.get("limit", 40))))
    proposal = detect_columns_and_walls_from_underlay(
        ul,
        col_layers=[str(x) for x in col_layers] if isinstance(col_layers, list) and col_layers else None,
        wall_layers=(
            [str(x) for x in wall_layers] if isinstance(wall_layers, list) and wall_layers else None
        ),
        min_col_size_m=float(args.get("min_col_size_m", args.get("min_col_dim_m", 0.20))),
        max_col_size_m=float(args.get("max_col_size_m", args.get("max_col_dim_m", 2.20))),
        min_wall_thick_m=float(args.get("min_wall_thick_m", 0.12)),
        max_wall_thick_m=float(args.get("max_wall_thick_m", 0.65)),
        min_wall_len_m=float(args.get("min_wall_len_m", 1.20)),
    )
    setter = getattr(host, "set_layout2d_candidates", None)
    if callable(setter):
        setter(proposal)

    col_sec_counts: dict[str, int] = {}
    cols_by_sec_bbox: dict[str, list[float]] = {}
    all_col_bbox: list[float] | None = None
    for c in proposal.columns:
        col_sec_counts[c.section_spec] = col_sec_counts.get(c.section_spec, 0) + 1
        cx, cy = round(float(c.xy[0]), 3), round(float(c.xy[1]), 3)
        if all_col_bbox is None:
            all_col_bbox = [cx, cy, cx, cy]
        else:
            all_col_bbox[0] = min(all_col_bbox[0], cx)
            all_col_bbox[1] = min(all_col_bbox[1], cy)
            all_col_bbox[2] = max(all_col_bbox[2], cx)
            all_col_bbox[3] = max(all_col_bbox[3], cy)
        sb = cols_by_sec_bbox.get(c.section_spec)
        if sb is None:
            cols_by_sec_bbox[c.section_spec] = [cx, cy, cx, cy]
        else:
            sb[0] = min(sb[0], cx)
            sb[1] = min(sb[1], cy)
            sb[2] = max(sb[2], cx)
            sb[3] = max(sb[3], cy)

    shown_cols = proposal.columns[:limit]
    shown_walls = proposal.walls[:limit]
    return ToolOutcome(
        ok=True,
        summary=(
            f"Detected {len(proposal.columns)} column candidate(s) and {len(proposal.walls)} shear-wall "
            "candidate(s) (previewed in cyan dashed lines on the 2D canvas; not yet committed)."
        ),
        data={
            "grid_xs_m": proposal.grid_xs,
            "grid_ys_m": proposal.grid_ys,
            "total_columns": len(proposal.columns),
            "total_walls": len(proposal.walls),
            "column_section_counts": col_sec_counts,
            "column_bbox_xy": all_col_bbox,
            "columns_by_section_bbox_xy": cols_by_sec_bbox,
            "columns_truncated": len(proposal.columns) > len(shown_cols),
            "walls_truncated": len(proposal.walls) > len(shown_walls),
            "columns": [
                {
                    "xy": [c.xy[0], c.xy[1]],
                    "width_m": c.width_m,
                    "depth_m": c.depth_m,
                    "section_spec": c.section_spec,
                    "layer": c.layer,
                }
                for c in shown_cols
            ],
            "walls": [
                {
                    "p1_xy": [w.p1_xy[0], w.p1_xy[1]],
                    "p2_xy": [w.p2_xy[0], w.p2_xy[1]],
                    "thickness_m": w.thickness_m,
                    "layer": w.layer,
                }
                for w in shown_walls
            ],
        },
    )


def _handle_layout2d_apply_detected_candidates(
    host: CopilotHost,
    args: dict[str, Any],
) -> ToolOutcome:
    from structai.viewer.layout2d.underlay_detect import (
        apply_detected_candidates,
        detect_columns_and_walls_from_underlay,
    )

    session = _require_session(host)
    getter = getattr(host, "get_layout2d_candidates", None)
    proposal = getter() if callable(getter) else None
    if proposal is None:
        ul_getter = getattr(host, "get_underlay", None)
        ul = ul_getter() if callable(ul_getter) else None
        if ul is None:
            raise ValueError(
                "No pending detected column/wall candidates and no underlay loaded. "
                "Call underlay_detect_columns_walls first."
            )
        proposal = detect_columns_and_walls_from_underlay(ul)

    story_z = args.get("story_z_m")
    plane = _resolve_working_plane(
        host,
        session.model,
        float(story_z) if story_z is not None else None,
    )
    res = apply_detected_candidates(
        session,
        plane,
        proposal,
        include_columns=bool(args.get("include_columns", True)),
        include_walls=bool(args.get("include_walls", True)),
        base_restraint=str(args.get("base_restraint", "FIXED")),
    )
    setter = getattr(host, "set_layout2d_candidates", None)
    if callable(setter):
        setter(None)
    note = f"AI 底图识别写入 {len(res['columns'])} 根柱、{len(res['walls'])} 段剪力墙"
    host.notify_model_edited(note, full_rebuild=False)
    return ToolOutcome(
        ok=True,
        summary=(
            f"Committed {len(res['columns'])} column(s) and {len(res['walls'])} shear wall(s) "
            f"onto working plane `{plane.name}`."
        ),
        data={
            "plane": plane.name,
            "created_columns": res["columns"],
            "created_walls": res["walls"],
        },
        undoable=True,
    )


def _handle_layout2d_infill_secondary_beams(
    host: CopilotHost,
    args: dict[str, Any],
) -> ToolOutcome:
    from structai.usm.sections import resolve_section_spec
    from structai.viewer.layout2d.topology_ops import batch_infill_secondary_beams
    from structai.viewer.layout2d.underlay_detect import auto_infill_secondary_beams_in_bay

    session = _require_session(host)
    story_z = args.get("story_z_m")
    plane = _resolve_working_plane(
        host,
        session.model,
        float(story_z) if story_z is not None else None,
    )
    existing_secs = [sec.id for sec in session.model.sections]
    section_spec = resolve_section_spec(
        str(args.get("section_spec", "H350x175x7x11")),
        existing_secs,
    )
    pin_ends = bool(args.get("pin_ends", True))

    if args.get("x_beam_count") is not None or args.get("y_beam_count") is not None:
        from structai.viewer.layout2d.topology_ops import find_closed_bays_on_plane

        nx = int(args.get("x_beam_count", 0))
        ny = int(args.get("y_beam_count", 0))
        raw_poly = args.get("bay_polygon_uv")
        x_rng = args.get("x_range")
        y_rng = args.get("y_range")
        bay_polys = (
            [[(float(pt[0]), float(pt[1])) for pt in raw_poly]]
            if isinstance(raw_poly, list) and len(raw_poly) >= 3
            else None
        )
        if bay_polys is None and (x_rng is not None or y_rng is not None):
            all_bays = find_closed_bays_on_plane(session.model, plane)
            filtered_bays = []
            for poly in all_bays:
                cx, cy = _poly_centroid(poly)
                if _in_range(cx, x_rng, tol=0.1) and _in_range(cy, y_rng, tol=0.1):
                    filtered_bays.append(poly)
            if not filtered_bays:
                raise ValueError(
                    f"No closed structural bays matched centroid filter x_range={x_rng}, y_range={y_rng}."
                )
            bay_polys = filtered_bays

        raw_aids = args.get("area_ids") or ([args["area_id"]] if args.get("area_id") else None)
        sel_aids = raw_aids or [
            oid for obj_type, oid in host.get_selection() if obj_type == "area" and oid
        ]
        sel_mids = [oid for obj_type, oid in host.get_selection() if obj_type == "member" and oid]
        res = batch_infill_secondary_beams(
            session,
            plane,
            bay_polygons_uv=bay_polys,
            area_ids=sel_aids or None,
            member_ids=sel_mids or None,
            x_beam_count=nx,
            y_beam_count=ny,
            section_spec=section_spec,
            pin_ends=pin_ends,
        )
        created = list(res["created_members"])  # type: ignore[arg-type]
        bay_cnt = int(res["bay_count"])  # type: ignore[arg-type]
        host.notify_model_edited(
            f"批量布置 {len(created)} 段次梁 (X={nx}道, Y={ny}道, {bay_cnt} 跨)",
            full_rebuild=False,
        )
        return ToolOutcome(
            ok=True,
            summary=(
                f"Batch created {len(created)} secondary beam segment(s) "
                f"(X={nx}, Y={ny}) across {bay_cnt} bay(s) on `{plane.name}`."
            ),
            data={
                "plane": plane.name,
                "section_spec": section_spec,
                "bay_count": bay_cnt,
                "x_beam_count": nx,
                "y_beam_count": ny,
                "created_members": created,
            },
            undoable=True,
        )

    poly_uv: list[tuple[float, float]] = []
    raw_poly = args.get("bay_polygon_uv")
    if isinstance(raw_poly, list) and len(raw_poly) >= 3:
        poly_uv = [(float(pt[0]), float(pt[1])) for pt in raw_poly]
    else:
        area_id = args.get("area_id")
        if not area_id:
            selected_areas = [
                obj_id for obj_type, obj_id in host.get_selection() if obj_type == "area" and obj_id
            ]
            area_id = selected_areas[0] if selected_areas else None
        if area_id:
            node_map = {n.id: n for n in session.model.nodes}
            area = next((a for a in session.model.areas if a.id == str(area_id)), None)
            if area is None:
                raise ValueError(f"Area '{area_id}' not found in USM model.")
            poly_uv = [plane.project_point(node_map[nid].xyz) for nid in area.node_ids if nid in node_map]

    if len(poly_uv) < 3:
        raise ValueError(
            "Provide bay_polygon_uv (>=3 [u, v] vertices), area_id, or x_beam_count/y_beam_count."
        )

    created = auto_infill_secondary_beams_in_bay(
        session,
        plane,
        poly_uv,
        max_spacing_m=float(args.get("max_spacing_m", 2.8)),
        n_divisions=args.get("n_divisions"),
        section_spec=section_spec,
        pin_ends=pin_ends,
        along_short_span=bool(args.get("along_short_span", True)),
    )
    host.notify_model_edited(f"自动布置 {len(created)} 段次梁 ({section_spec})", full_rebuild=False)
    return ToolOutcome(
        ok=True,
        summary=(
            f"Created {len(created)} secondary beam segment(s) ({section_spec}) "
            f"in bay on `{plane.name}`."
        ),
        data={
            "plane": plane.name,
            "section_spec": section_spec,
            "created_members": created,
            "bay_polygon_uv": [[u, v] for u, v in poly_uv],
        },
        undoable=True,
    )


def _handle_layout2d_draw_elements(host: CopilotHost, args: dict[str, Any]) -> ToolOutcome:
    from structai.usm.sections import resolve_section_spec
    from structai.viewer.layout2d.topology_ops import (
        auto_generate_slabs_on_plane,
        draw_beam,
        draw_column,
        draw_shear_wall,
        draw_slab,
        generate_orthogonal_frame_grid,
    )

    session = _require_session(host)
    existing_secs = [sec.id for sec in session.model.sections]
    created_cols: list[str] = []
    created_beams: list[str] = []
    created_walls: list[str] = []
    created_slabs: list[str] = []
    grid_stats: dict[str, int] | None = None

    ortho = args.get("orthogonal_grid")
    if isinstance(ortho, dict):
        x_spans = [float(v) for v in (ortho.get("x_spans") or [])]
        y_spans = [float(v) for v in (ortho.get("y_spans") or [])]
        story_heights = [float(v) for v in (ortho.get("story_heights") or [3.6])]
        ox_raw = ortho.get("origin_xy") or [0.0, 0.0]
        grid_stats = generate_orthogonal_frame_grid(
            session,
            origin_xy=(float(ox_raw[0]), float(ox_raw[1])),
            x_spans=x_spans,
            y_spans=y_spans,
            story_heights=story_heights,
            col_section=resolve_section_spec(
                str(ortho.get("col_section") or "COL500x500"),
                existing_secs,
            ),
            beam_section=resolve_section_spec(
                str(ortho.get("beam_section") or "BEAM300x600"),
                existing_secs,
            ),
            base_restraint=str(ortho.get("base_restraint") or "FIXED"),
        )

    story_z = args.get("story_z_m")
    plane = _resolve_working_plane(
        host,
        session.model,
        float(story_z) if story_z is not None else None,
    )

    for col in args.get("columns") or []:
        xy = col.get("xy") or []
        if len(xy) < 2:
            continue
        col_sec = resolve_section_spec(
            str(col.get("section_spec") or "COL500x500"),
            existing_secs,
        )
        cid = draw_column(
            session,
            plane,
            (float(xy[0]), float(xy[1])),
            section_spec=col_sec,
            restraint=col.get("restraint", "FIXED" if plane.z_bot_m <= 0.05 else None),
        )
        created_cols.append(cid)

    for bm in args.get("beams") or []:
        p1 = bm.get("p1") or []
        p2 = bm.get("p2") or []
        if len(p1) < 2 or len(p2) < 2:
            continue
        bm_sec = resolve_section_spec(
            str(bm.get("section_spec") or "BEAM300x600"),
            existing_secs,
        )
        mids = draw_beam(
            session,
            plane,
            (float(p1[0]), float(p1[1])),
            (float(p2[0]), float(p2[1])),
            section_spec=bm_sec,
            role=str(bm.get("role") or "beam"),
            auto_split=bool(bm.get("auto_split", True)),
            pin_ends=bool(bm.get("pin_ends", False)),
            cardinal_point=int(bm.get("cardinal_point", 8)),
        )
        created_beams.extend(mids)

    for wall in args.get("walls") or []:
        p1 = wall.get("p1") or []
        p2 = wall.get("p2") or []
        if len(p1) < 2 or len(p2) < 2:
            continue
        wid = draw_shear_wall(
            session,
            plane,
            (float(p1[0]), float(p1[1])),
            (float(p2[0]), float(p2[1])),
            thickness_m=float(wall.get("thickness_m", 0.25)),
        )
        created_walls.append(wid)

    for slab in args.get("slabs") or []:
        poly = [(float(pt[0]), float(pt[1])) for pt in (slab.get("polygon_uv") or []) if len(pt) >= 2]
        if len(poly) < 3:
            continue
        sid = draw_slab(
            session,
            plane,
            poly,
            thickness_m=float(slab.get("thickness_m", 0.12)),
        )
        created_slabs.append(sid)

    if args.get("auto_generate_slabs"):
        thick = float(args.get("slab_thickness_m", 0.12))
        created_slabs.extend(auto_generate_slabs_on_plane(session, plane, thickness_m=thick))

    if not any([grid_stats, created_cols, created_beams, created_walls, created_slabs]):
        raise ValueError("Provide orthogonal_grid, columns, beams, walls, slabs, or auto_generate_slabs.")

    host.notify_model_edited("AI 2D->3D 结构建模", full_rebuild=bool(grid_stats))
    return ToolOutcome(
        ok=True,
        summary=(
            f"Created 2D->3D elements on `{plane.name}`: "
            f"{len(created_cols)} col(s), {len(created_beams)} beam(s), "
            f"{len(created_walls)} wall(s), {len(created_slabs)} slab(s)"
            + (f", grid=+{grid_stats['members']} members." if grid_stats else ".")
        ),
        data={
            "plane": plane.name,
            "grid_stats": grid_stats,
            "created_columns": created_cols,
            "created_beams": created_beams,
            "created_walls": created_walls,
            "created_slabs": created_slabs,
        },
        undoable=True,
    )


def _story_to_dict(s: StoryDef) -> dict[str, Any]:
    return {
        "no": int(s.no),
        "name": str(s.name),
        "std_floor_no": int(s.std_floor_no),
        "bottom_z": float(s.bottom_z),
        "top_z": float(s.top_z),
        "height": float(s.height),
        "is_basement": bool(s.is_basement),
    }


def _handle_create_story(host: CopilotHost, args: dict[str, Any]) -> ToolOutcome:
    from structai.viewer.layout2d.story_ops import create_story

    session = _require_session(host)
    name = str(args.get("name") or "").strip()
    if not name:
        raise ValueError("name is required.")
    raw_height = args.get("height")
    height = float(3.6 if raw_height is None else raw_height)
    position = str(args.get("position") or "top").strip().lower()
    raw_ref = args.get("reference_story_no")
    reference_story_no = int(raw_ref) if raw_ref is not None else None
    copy_verticals = bool(args.get("copy_verticals", False))
    raw_std = args.get("std_floor_no")
    std_floor_no = int(raw_std) if raw_std is not None else None

    created = create_story(
        session,
        name=name,
        height=height,
        position=position,  # type: ignore[arg-type]
        reference_story_no=reference_story_no,
        copy_verticals=copy_verticals,
        std_floor_no=std_floor_no,
    )
    host.notify_model_edited(f"新增楼层 {created.name}", full_rebuild=True)
    stories = [_story_to_dict(s) for s in session.model.stories]
    return ToolOutcome(
        ok=True,
        summary=(
            f"Created story `{created.name}` (no={created.no}, Z=[{created.bottom_z:.2f}, "
            f"{created.top_z:.2f}] m, H={created.height:.2f} m, std_floor={created.std_floor_no}); "
            f"total {len(stories)} story(s)."
        ),
        data={
            "created_story": _story_to_dict(created),
            "stories": stories,
            "story_count": len(stories),
        },
        undoable=True,
    )


def _handle_copy_story(host: CopilotHost, args: dict[str, Any]) -> ToolOutcome:
    from structai.viewer.layout2d.story_ops import copy_story

    session = _require_session(host)
    raw_src = args.get("source_story_no")
    if raw_src is None:
        raise ValueError("source_story_no is required.")
    source_story_no = int(raw_src)

    raw_targets = args.get("target_story_nos")
    target_story_nos = (
        [int(x) for x in raw_targets]
        if isinstance(raw_targets, list) and raw_targets
        else None
    )
    create_new_count = int(0 if args.get("create_new_count") is None else args["create_new_count"])
    if target_story_nos is None and create_new_count <= 0:
        raise ValueError("Provide target_story_nos and/or create_new_count > 0.")

    raw_new_h = args.get("new_height")
    new_height = float(raw_new_h) if raw_new_h is not None else None
    raw_roles = args.get("include_roles")
    include_roles = (
        {str(r).strip() for r in raw_roles if str(r).strip()}
        if isinstance(raw_roles, list)
        else None
    )
    include_slabs = bool(args.get("include_slabs", True))
    include_walls = bool(args.get("include_walls", True))
    include_loads = bool(args.get("include_loads", True))
    clear_target = bool(args.get("clear_target", True))
    link_standard_floor = bool(args.get("link_standard_floor", False))

    copied = copy_story(
        session,
        source_story_no=source_story_no,
        target_story_nos=target_story_nos,
        create_new_count=create_new_count,
        new_height=new_height,
        include_roles=include_roles,
        include_slabs=include_slabs,
        include_walls=include_walls,
        include_loads=include_loads,
        clear_target=clear_target,
        link_standard_floor=link_standard_floor,
    )
    if not copied:
        return ToolOutcome(
            ok=False,
            summary="No target stories were modified (target matched source_story_no or was empty).",
        )

    host.notify_model_edited(
        f"复制楼层 (源={source_story_no} -> {len(copied)}层)",
        full_rebuild=True,
    )
    stories = [_story_to_dict(s) for s in session.model.stories]
    copied_dicts = [_story_to_dict(s) for s in copied]
    target_names = ", ".join(s.name for s in copied)
    return ToolOutcome(
        ok=True,
        summary=(
            f"Copied story no={source_story_no} to {len(copied)} story(s) [{target_names}]"
            f" (link_standard_floor={link_standard_floor}); total {len(stories)} story(s)."
        ),
        data={
            "source_story_no": source_story_no,
            "copied_stories": copied_dicts,
            "stories": stories,
            "story_count": len(stories),
            "link_standard_floor": link_standard_floor,
        },
        undoable=True,
    )


def _handle_assemble_stories(host: CopilotHost, args: dict[str, Any]) -> ToolOutcome:
    from structai.viewer.layout2d.story_ops import StoryAssemblyRow, assemble_stories

    session = _require_session(host)
    raw_base = args.get("base_elevation_m")
    base_elevation_m = float(0.0 if raw_base is None else raw_base)
    raw_rows = args.get("rows")
    if not isinstance(raw_rows, list) or not raw_rows:
        raise ValueError("rows must be a non-empty list of story assembly row dicts.")

    row_objs: list[StoryAssemblyRow] = []
    for idx, item in enumerate(raw_rows, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"rows[{idx}] must be an object.")
        nm = str(item.get("name") or "").strip()
        if not nm:
            raise ValueError(f"rows[{idx}].name must not be empty.")
        if item.get("std_floor_no") is None:
            raise ValueError(f"rows[{idx}].std_floor_no is required.")
        if item.get("height") is None:
            raise ValueError(f"rows[{idx}].height is required.")
        raw_rep = item.get("repeat_count")
        raw_src = item.get("source_story_no")
        row_objs.append(
            StoryAssemblyRow(
                name=nm,
                std_floor_no=int(item["std_floor_no"]),
                height=float(item["height"]),
                repeat_count=int(1 if raw_rep is None else raw_rep),
                is_basement=bool(item.get("is_basement", False)),
                source_story_no=int(raw_src) if raw_src is not None else None,
            )
        )

    include_loads = bool(args.get("include_loads", True))
    assembled = assemble_stories(
        session,
        base_elevation_m=base_elevation_m,
        rows=row_objs,
        include_loads=include_loads,
    )
    host.notify_model_edited(f"楼层组装 ({len(assembled)}层)", full_rebuild=True)
    stories = [_story_to_dict(s) for s in assembled]
    std_floor_count = len({s.std_floor_no for s in assembled})
    return ToolOutcome(
        ok=True,
        summary=(
            f"Assembled {len(assembled)} story(s) across {std_floor_count} standard floor "
            f"group(s) from base Z={base_elevation_m:.2f} m."
        ),
        data={
            "story_count": len(assembled),
            "std_floor_count": std_floor_count,
            "base_elevation_m": base_elevation_m,
            "stories": stories,
        },
        undoable=True,
    )


def _handle_layout2d_auto_assign_wall_loads(
    host: CopilotHost,
    args: dict[str, Any],
) -> ToolOutcome:
    from structai.viewer.layout2d.story_ops import sync_standard_floor
    from structai.viewer.layout2d.wall_load_assigner import (
        ArchWallLoadConfig,
        apply_arch_wall_load_plan,
        plan_arch_wall_loads,
        suggest_arch_wall_layers,
    )

    session = _require_session(host)
    ul = _require_underlay(host)
    story_z = args.get("story_z_m")
    plane = _resolve_working_plane(
        host,
        session.model,
        float(story_z) if story_z is not None else None,
    )
    raw_layers = args.get("layers")
    layers = (
        [str(x) for x in raw_layers if str(x).strip()]
        if isinstance(raw_layers, list) and raw_layers
        else suggest_arch_wall_layers(ul)
    )
    cfg = ArchWallLoadConfig(
        layers=layers,
        unit_weight_kn_m3=float(args.get("unit_weight_kn_m3", 7.5)),
        plaster_kn_m2=float(args.get("plaster_kn_m2", 0.35)),
        opening_factor=float(args.get("opening_factor", 0.85)),
        beam_snap_tol_m=float(args.get("beam_snap_tol_mm", 500.0)) * 0.001,
        parallel_angle_deg=float(args.get("parallel_angle_deg", 15.0)),
        min_wall_thick_m=float(args.get("min_wall_thick_mm", 80.0)) * 0.001,
        max_wall_thick_m=float(args.get("max_wall_thick_mm", 350.0)) * 0.001,
        deduct_beam_slab_height=bool(args.get("deduct_height", True)),
        pattern=str(args.get("pattern", "DEAD")).strip() or "DEAD",
        replace_existing_auto=bool(args.get("replace_existing", True)),
    )
    plan = plan_arch_wall_loads(session.model, ul, plane, cfg)
    preview_only = bool(args.get("preview_only", False))
    applied_beam, applied_slab = (plan.beam_count, plan.slab_count)
    synced_stories = 0
    if not preview_only:
        applied_beam, applied_slab = apply_arch_wall_load_plan(session, plane, plan, cfg)
        if (
            plane.story_no is not None
            and len(getattr(plane, "linked_story_names", ()) or ()) > 1
        ):
            synced_stories = sync_standard_floor(
                session,
                plane.story_no,
                coalesce_with_last_edit=True,
            )
        host.notify_model_edited(
            f"建筑墙自动导荷：梁上 {applied_beam} 段、板上 {applied_slab} 段",
            full_rebuild=False,
        )

    return ToolOutcome(
        ok=True,
        summary=(
            f"{'Preview' if preview_only else 'Applied'} architectural wall loads on "
            f"`{plane.name}`: {applied_beam} beam segment(s), {applied_slab} slab line load(s), "
            f"{plan.skipped_shear_wall_count} shear-wall skipped, {plan.unmatched_count} unmatched "
            f"(total {plan.total_weight_kn:.1f} kN)."
        ),
        data={
            "plane": plane.name,
            "preview_only": preview_only,
            "layers": layers,
            "beam_count": applied_beam,
            "slab_count": applied_slab,
            "skipped_shear_wall_count": plan.skipped_shear_wall_count,
            "unmatched_count": plan.unmatched_count,
            "total_weight_kn": plan.total_weight_kn,
            "synced_stories": synced_stories,
        },
        undoable=not preview_only,
    )


def register_layout2d_tools(reg: ToolRegistry) -> None:
    """Register the 2D underlay inspection, layout modeling, and story Copilot tools."""
    reg.register(
        ToolSpec(
            name="underlay_list_layers",
            description=(
                "List CAD/PDF underlay layers, visibility/dimmed flags, colors, segment counts, "
                "and text counts."
            ),
            parameters={"type": "object", "properties": {}, "additionalProperties": False},
            risk_level="read",
            handler=_handle_underlay_list_layers,
        )
    )
    reg.register(
        ToolSpec(
            name="underlay_query_entities",
            description=(
                "Query DXF/PDF underlay bounding box, unit scale, text labels, and line segments "
                "filtered by layer names, text substring, or x_range/y_range (m)."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "layers": {"type": "array", "items": {"type": "string"}},
                    "text_contains": {"type": "string"},
                    "x_range": {
                        "type": "array",
                        "items": {"type": "number"},
                        "minItems": 2,
                        "maxItems": 2,
                    },
                    "y_range": {
                        "type": "array",
                        "items": {"type": "number"},
                        "minItems": 2,
                        "maxItems": 2,
                    },
                    "limit": {"type": "integer", "minimum": 1, "maximum": 200},
                },
            },
            risk_level="read",
            handler=_handle_underlay_query_entities,
        )
    )
    reg.register(
        ToolSpec(
            name="underlay_detect_grids",
            description=(
                "Detect orthogonal X and Y structural axis coordinates (m) from the loaded "
                "DXF/PDF underlay."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "layers": {"type": "array", "items": {"type": "string"}},
                    "min_length_m": {"type": "number", "minimum": 0.2},
                    "angle_tol_deg": {"type": "number", "minimum": 0.1, "maximum": 15.0},
                },
            },
            risk_level="read",
            handler=_handle_underlay_detect_grids,
        )
    )
    reg.register(
        ToolSpec(
            name="underlay_detect_columns_walls",
            description=(
                "Detect rectangular columns and parallel double-line shear walls from the DXF/PDF "
                "underlay, returning section counts, regional bboxes, and sampled candidates."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "col_layers": {"type": "array", "items": {"type": "string"}},
                    "wall_layers": {"type": "array", "items": {"type": "string"}},
                    "min_col_size_m": {"type": "number"},
                    "max_col_size_m": {"type": "number"},
                    "min_wall_thick_m": {"type": "number"},
                    "max_wall_thick_m": {"type": "number"},
                    "min_wall_len_m": {"type": "number"},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 150},
                },
            },
            risk_level="read",
            handler=_handle_underlay_detect_columns_walls,
        )
    )
    reg.register(
        ToolSpec(
            name="layout2d_apply_detected_candidates",
            description=(
                "Commit detected underlay column and shear-wall candidates into the active USM "
                "working plane (undoable via ModelEditSession)."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "story_z_m": {"type": "number"},
                    "include_columns": {"type": "boolean"},
                    "include_walls": {"type": "boolean"},
                    "base_restraint": {"type": "string", "enum": ["FIXED", "PINNED", "ROLLER_Z", "FREE"]},
                },
            },
            risk_level="edit",
            handler=_handle_layout2d_apply_detected_candidates,
        )
    )
    reg.register(
        ToolSpec(
            name="layout2d_draw_elements",
            description=(
                "Directly create 3D USM structural grids, columns, beams (with auto-split and "
                "top-aligned cardinal_point=8), shear walls, and slabs on a story/working plane "
                "without Rhino."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "story_z_m": {"type": "number"},
                    "orthogonal_grid": {
                        "type": "object",
                        "properties": {
                            "origin_xy": {"type": "array", "items": {"type": "number"}},
                            "x_spans": {"type": "array", "items": {"type": "number"}},
                            "y_spans": {"type": "array", "items": {"type": "number"}},
                            "story_heights": {"type": "array", "items": {"type": "number"}},
                            "col_section": {"type": "string"},
                            "beam_section": {"type": "string"},
                            "base_restraint": {"type": "string"},
                        },
                    },
                    "columns": {"type": "array", "items": {"type": "object"}},
                    "beams": {"type": "array", "items": {"type": "object"}},
                    "walls": {"type": "array", "items": {"type": "object"}},
                    "slabs": {"type": "array", "items": {"type": "object"}},
                    "auto_generate_slabs": {"type": "boolean"},
                    "slab_thickness_m": {"type": "number"},
                },
            },
            risk_level="edit",
            handler=_handle_layout2d_draw_elements,
        )
    )
    reg.register(
        ToolSpec(
            name="layout2d_infill_secondary_beams",
            description=(
                "Batch-create pinned, top-aligned secondary beams inside closed girder bays on a "
                "working plane (works directly from frame beams even when areas == 0). Pass "
                "x_beam_count / y_beam_count and optional x_range / y_range for regional infill, "
                "with section_spec (supports shorthands like 'HN800') and auto-detected story_z_m."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "x_beam_count": {"type": "integer", "minimum": 0, "maximum": 20},
                    "y_beam_count": {"type": "integer", "minimum": 0, "maximum": 20},
                    "x_range": {
                        "type": "array",
                        "items": {"type": "number"},
                        "minItems": 2,
                        "maxItems": 2,
                    },
                    "y_range": {
                        "type": "array",
                        "items": {"type": "number"},
                        "minItems": 2,
                        "maxItems": 2,
                    },
                    "section_spec": {"type": "string"},
                    "story_z_m": {"type": "number"},
                    "pin_ends": {"type": "boolean"},
                    "n_divisions": {"type": "integer", "minimum": 2, "maximum": 20},
                    "max_spacing_m": {"type": "number", "minimum": 0.3},
                    "along_short_span": {"type": "boolean"},
                    "area_id": {"type": "string"},
                    "area_ids": {"type": "array", "items": {"type": "string"}},
                    "bay_polygon_uv": {
                        "type": "array",
                        "items": {
                            "type": "array",
                            "items": {"type": "number"},
                            "minItems": 2,
                            "maxItems": 2,
                        },
                        "minItems": 3,
                    },
                },
            },
            risk_level="edit",
            handler=_handle_layout2d_infill_secondary_beams,
        )
    )
    reg.register(
        ToolSpec(
            name="create_story",
            description=(
                "Create/insert a new building story at top, basement, or above/below a reference "
                "story, optionally copying vertical columns/walls (undoable)."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "height": {"type": "number", "exclusiveMinimum": 0.0, "default": 3.6},
                    "position": {
                        "type": "string",
                        "enum": ["top", "above", "below", "basement"],
                        "default": "top",
                    },
                    "reference_story_no": {"type": "integer", "minimum": 1},
                    "copy_verticals": {"type": "boolean", "default": False},
                    "std_floor_no": {"type": "integer", "minimum": 1},
                },
                "required": ["name"],
            },
            risk_level="edit",
            handler=_handle_create_story,
        )
    )
    reg.register(
        ToolSpec(
            name="copy_story",
            description=(
                "Copy a source story's layout and loads to existing target_story_nos and/or "
                "newly appended stories (create_new_count), with optional standard-floor linkage "
                "(link_standard_floor=true) (undoable)."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "source_story_no": {"type": "integer", "minimum": 1},
                    "target_story_nos": {
                        "type": "array",
                        "items": {"type": "integer", "minimum": 1},
                    },
                    "create_new_count": {"type": "integer", "minimum": 0, "default": 0},
                    "new_height": {"type": "number", "exclusiveMinimum": 0.0},
                    "include_roles": {"type": "array", "items": {"type": "string"}},
                    "include_slabs": {"type": "boolean", "default": True},
                    "include_walls": {"type": "boolean", "default": True},
                    "include_loads": {"type": "boolean", "default": True},
                    "clear_target": {"type": "boolean", "default": True},
                    "link_standard_floor": {"type": "boolean", "default": False},
                },
                "required": ["source_story_no"],
            },
            risk_level="edit",
            handler=_handle_copy_story,
        )
    )
    reg.register(
        ToolSpec(
            name="assemble_stories",
            description=(
                "Rebuild the building story stack and geometry from a bottom-to-top declarative "
                "story assembly schedule (rows with name, std_floor_no, height, repeat_count, "
                "is_basement, optional source_story_no) starting at base_elevation_m (undoable)."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "base_elevation_m": {"type": "number", "default": 0.0},
                    "rows": {
                        "type": "array",
                        "minItems": 1,
                        "items": {
                            "type": "object",
                            "properties": {
                                "name": {"type": "string"},
                                "std_floor_no": {"type": "integer", "minimum": 1},
                                "height": {"type": "number", "exclusiveMinimum": 0.0},
                                "repeat_count": {"type": "integer", "minimum": 1, "default": 1},
                                "is_basement": {"type": "boolean", "default": False},
                                "source_story_no": {"type": "integer", "minimum": 1},
                            },
                            "required": ["name", "std_floor_no", "height"],
                        },
                    },
                    "include_loads": {"type": "boolean", "default": True},
                },
                "required": ["rows"],
            },
            risk_level="edit",
            handler=_handle_assemble_stories,
        )
    )
    reg.register(
        ToolSpec(
            name="layout2d_auto_assign_wall_loads",
            description=(
                "Detect architectural partition walls from loaded DXF/PDF underlay and convert "
                "them into beam LineLoads (when parallel & distance <= beam_snap_tol_mm, default 500 mm) "
                "and slab-interior SlabLineLoads (> 500 mm or crossing beams) on a story plane (undoable)."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "layers": {"type": "array", "items": {"type": "string"}},
                    "unit_weight_kn_m3": {"type": "number", "exclusiveMinimum": 0.0, "default": 7.5},
                    "plaster_kn_m2": {"type": "number", "minimum": 0.0, "default": 0.35},
                    "opening_factor": {
                        "type": "number",
                        "exclusiveMinimum": 0.0,
                        "maximum": 1.0,
                        "default": 0.85,
                    },
                    "beam_snap_tol_mm": {"type": "number", "minimum": 0.0, "default": 500.0},
                    "parallel_angle_deg": {
                        "type": "number",
                        "exclusiveMinimum": 0.0,
                        "maximum": 45.0,
                        "default": 15.0,
                    },
                    "min_wall_thick_mm": {"type": "number", "exclusiveMinimum": 0.0, "default": 80.0},
                    "max_wall_thick_mm": {"type": "number", "exclusiveMinimum": 0.0, "default": 350.0},
                    "deduct_height": {"type": "boolean", "default": True},
                    "pattern": {"type": "string", "default": "DEAD"},
                    "replace_existing": {"type": "boolean", "default": True},
                    "story_z_m": {"type": "number"},
                    "preview_only": {"type": "boolean", "default": False},
                },
            },
            risk_level="edit",
            handler=_handle_layout2d_auto_assign_wall_loads,
        )
    )


__all__ = ["register_layout2d_tools"]
