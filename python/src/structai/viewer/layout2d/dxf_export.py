"""Export USM structural layout plans to AutoCAD/GstarCAD/ZWCAD-compatible DXF (M5)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import ezdxf

from structai.usm import Section, UsmModel
from structai.viewer.layout2d.working_plane import (
    WorkingPlane,
    build_working_planes,
    extract_plane_projection,
)

_DXF_LAYERS: tuple[tuple[str, int], ...] = (
    ("AXIS", 1),  # Red axis lines & bubbles
    ("COL", 3),  # Green column outlines & solid hatch
    ("WALL", 6),  # Magenta shear wall outlines
    ("BEAM", 2),  # Yellow beam double lines
    ("SLAB", 4),  # Cyan slab boundary polylines
    ("DIM", 8),  # Gray axis dimension annotations
    ("TEXT", 7),  # White/black engineering labels
)


@dataclass(frozen=True)
class DxfExportReport:
    """Summary returned after exporting a USM structural layout drawing to DXF."""

    output_dxf: Path
    plane_count: int
    column_count: int
    beam_count: int
    wall_count: int
    slab_count: int
    units_mm: bool


def _format_section_tag(role: str, section_id: str, sec: Section | None) -> str:
    sid = (section_id or "").strip()
    if sec is not None and sec.shape == "rect":
        b_mm = int(round(float(sec.dims.get("b", 0.3)) * 1000))
        h_mm = int(round(float(sec.dims.get("h", 0.5)) * 1000))
        prefix = "KZ" if role == "column" else "KL"
        return f"{prefix} {b_mm}x{h_mm}"
    if sid:
        return sid
    return "KZ" if role == "column" else "KL"


def _axis_bubble_label(index: int, *, alpha: bool) -> str:
    if not alpha:
        return str(index + 1)
    # Chinese drawing convention omits I and O to avoid confusion with 1 and 0
    letters = "ABCDEFGHJKLMNPQRSTUVWXYZ"
    if index < len(letters):
        return letters[index]
    return f"A{index + 1}"


def _draw_plan_onto_msp(
    msp: object,
    model: UsmModel,
    plane: WorkingPlane,
    *,
    offset_u_m: float,
    offset_v_m: float,
    scale: float,
    draw_title: bool,
    custom_grids: Any | None = None,
) -> tuple[int, int, int, int]:
    proj = extract_plane_projection(model, plane, show_below_ghost=False, custom_grids=custom_grids)
    sec_map = {s.id: s for s in model.sections}

    def _pt(u: float, v: float) -> tuple[float, float]:
        return ((u + offset_u_m) * scale, (v + offset_v_m) * scale)

    # Compute plan bounding box for clean axis extension
    xs = [n.uv[0] for n in proj.nodes] + list(proj.grid_xs)
    ys = [n.uv[1] for n in proj.nodes] + list(proj.grid_ys)
    for gl in getattr(proj, "custom_line_grids", []):
        xs.extend((float(gl.p1_uv[0]), float(gl.p2_uv[0])))
        ys.extend((float(gl.p1_uv[1]), float(gl.p2_uv[1])))
    for ga in getattr(proj, "custom_arc_grids", []):
        cx_g, cy_g = float(ga.center_uv[0]), float(ga.center_uv[1])
        r_g = float(ga.radius_m)
        xs.extend((cx_g - r_g, cx_g + r_g))
        ys.extend((cy_g - r_g, cy_g + r_g))
    if not xs or not ys:
        xs, ys = [0.0, 12.0], [0.0, 10.0]
    u_min, u_max = min(xs), max(xs)
    v_min, v_max = min(ys), max(ys)
    ext = max(1.5, 0.08 * max(u_max - u_min, v_max - v_min))
    bubble_r = 0.42 * scale
    text_h = 0.30 * scale

    # 1. Axis grids, bubbles, and spacing dimensions
    gxs = sorted(proj.grid_xs)
    gys = sorted(proj.grid_ys)
    for idx, gx in enumerate(gxs):
        p_bot = _pt(gx, v_min - ext)
        p_top = _pt(gx, v_max + ext)
        msp.add_line(p_bot, p_top, dxfattribs={"layer": "AXIS"})  # type: ignore[attr-defined]
        lbl = _axis_bubble_label(idx, alpha=False)
        bc = (p_bot[0], p_bot[1] - bubble_r)
        msp.add_circle(bc, radius=bubble_r, dxfattribs={"layer": "AXIS"})  # type: ignore[attr-defined]
        msp.add_text(
            lbl,
            dxfattribs={
                "layer": "TEXT",
                "height": text_h,
                "insert": (bc[0] - 0.3 * text_h, bc[1] - 0.45 * text_h),
            },
        )  # type: ignore[attr-defined]

    for idx, gy in enumerate(gys):
        p_left = _pt(u_min - ext, gy)
        p_right = _pt(u_max + ext, gy)
        msp.add_line(p_left, p_right, dxfattribs={"layer": "AXIS"})  # type: ignore[attr-defined]
        lbl = _axis_bubble_label(idx, alpha=True)
        bc = (p_left[0] - bubble_r, p_left[1])
        msp.add_circle(bc, radius=bubble_r, dxfattribs={"layer": "AXIS"})  # type: ignore[attr-defined]
        msp.add_text(
            lbl,
            dxfattribs={
                "layer": "TEXT",
                "height": text_h,
                "insert": (bc[0] - 0.35 * text_h, bc[1] - 0.45 * text_h),
            },
        )  # type: ignore[attr-defined]

    for i in range(len(gxs) - 1):
        span_m = gxs[i + 1] - gxs[i]
        dim_y = v_min - ext * 0.65
        p1 = _pt(gxs[i], dim_y)
        p2 = _pt(gxs[i + 1], dim_y)
        msp.add_line(p1, p2, dxfattribs={"layer": "DIM"})  # type: ignore[attr-defined]
        msp.add_text(
            f"{int(round(span_m * 1000))}",
            dxfattribs={
                "layer": "DIM",
                "height": text_h * 0.85,
                "insert": (0.5 * (p1[0] + p2[0]) - text_h, p1[1] + 0.12 * scale),
            },
        )  # type: ignore[attr-defined]

    for i in range(len(gys) - 1):
        span_m = gys[i + 1] - gys[i]
        dim_x = u_min - ext * 0.65
        p1 = _pt(dim_x, gys[i])
        p2 = _pt(dim_x, gys[i + 1])
        msp.add_line(p1, p2, dxfattribs={"layer": "DIM"})  # type: ignore[attr-defined]
        msp.add_text(
            f"{int(round(span_m * 1000))}",
            dxfattribs={
                "layer": "DIM",
                "height": text_h * 0.85,
                "rotation": 90.0,
                "insert": (p1[0] - 0.15 * scale, 0.5 * (p1[1] + p2[1]) - text_h),
            },
        )  # type: ignore[attr-defined]

    # 1b. Custom arbitrary-angle line grids & arc/polar grids
    for gl in getattr(proj, "custom_line_grids", []):
        gp1 = _pt(float(gl.p1_uv[0]), float(gl.p1_uv[1]))
        gp2 = _pt(float(gl.p2_uv[0]), float(gl.p2_uv[1]))
        msp.add_line(gp1, gp2, dxfattribs={"layer": "AXIS"})  # type: ignore[attr-defined]
        lbl = str(getattr(gl, "label", "") or "").strip()
        if lbl:
            dx, dy = gp2[0] - gp1[0], gp2[1] - gp1[1]
            length = math.hypot(dx, dy)
            if length > 1e-6:
                bc = (gp1[0] - (dx / length) * bubble_r, gp1[1] - (dy / length) * bubble_r)
            else:
                bc = (gp1[0], gp1[1] - bubble_r)
            msp.add_circle(bc, radius=bubble_r, dxfattribs={"layer": "AXIS"})  # type: ignore[attr-defined]
            msp.add_text(
                lbl,
                dxfattribs={
                    "layer": "TEXT",
                    "height": text_h,
                    "insert": (bc[0] - 0.3 * text_h, bc[1] - 0.45 * text_h),
                },
            )  # type: ignore[attr-defined]

    for ga in getattr(proj, "custom_arc_grids", []):
        gc = _pt(float(ga.center_uv[0]), float(ga.center_uv[1]))
        gr = float(ga.radius_m) * scale
        start_deg = float(ga.start_deg)
        sweep_deg = float(ga.sweep_deg)
        if abs(sweep_deg) >= 359.99:
            msp.add_circle(gc, radius=gr, dxfattribs={"layer": "AXIS"})  # type: ignore[attr-defined]
        else:
            s_ang = start_deg if sweep_deg >= 0.0 else start_deg + sweep_deg
            e_ang = start_deg + sweep_deg if sweep_deg >= 0.0 else start_deg
            msp.add_arc(
                center=gc,
                radius=gr,
                start_angle=s_ang,
                end_angle=e_ang,
                dxfattribs={"layer": "AXIS"},
            )  # type: ignore[attr-defined]
        lbl = str(getattr(ga, "label", "") or "").strip()
        if lbl:
            rad = math.radians(start_deg)
            ax = gc[0] + gr * math.cos(rad)
            ay = gc[1] + gr * math.sin(rad)
            bc = (ax + bubble_r * math.cos(rad), ay + bubble_r * math.sin(rad))
            msp.add_circle(bc, radius=bubble_r, dxfattribs={"layer": "AXIS"})  # type: ignore[attr-defined]
            msp.add_text(
                lbl,
                dxfattribs={
                    "layer": "TEXT",
                    "height": text_h,
                    "insert": (bc[0] - 0.3 * text_h, bc[1] - 0.45 * text_h),
                },
            )  # type: ignore[attr-defined]

    if draw_title:
        title_pt = _pt(0.5 * (u_min + u_max), v_max + ext + 0.8)
        msp.add_text(
            plane.name,
            dxfattribs={
                "layer": "TEXT",
                "height": text_h * 1.4,
                "insert": (title_pt[0] - 2.0 * scale, title_pt[1]),
            },
        )  # type: ignore[attr-defined]

    col_cnt = 0
    beam_cnt = 0
    wall_cnt = 0
    slab_cnt = 0

    # 2. Slabs & Shear Walls
    for a in proj.areas:
        if a.ghost:
            continue
        if a.area_type == "wall" and len(a.polygon_uv) >= 2:
            wall_cnt += 1
            p1, p2 = a.polygon_uv[0], a.polygon_uv[1]
            dx, dy = p2[0] - p1[0], p2[1] - p1[1]
            length = math.hypot(dx, dy)
            if length <= 1e-6:
                continue
            half_t = 0.5 * max(0.10, a.thickness)
            nx, ny = -dy / length * half_t, dx / length * half_t
            corners = [
                _pt(p1[0] + nx, p1[1] + ny),
                _pt(p2[0] + nx, p2[1] + ny),
                _pt(p2[0] - nx, p2[1] - ny),
                _pt(p1[0] - nx, p1[1] - ny),
            ]
            msp.add_lwpolyline(corners, close=True, dxfattribs={"layer": "WALL"})  # type: ignore[attr-defined]
            hatch = msp.add_hatch(color=6, dxfattribs={"layer": "WALL"})  # type: ignore[attr-defined]
            hatch.paths.add_polyline_path(corners, is_closed=True)
            mid = _pt(0.5 * (p1[0] + p2[0]), 0.5 * (p1[1] + p2[1]))
            msp.add_text(
                f"Q {int(round(a.thickness * 1000))}",
                dxfattribs={"layer": "TEXT", "height": text_h * 0.85, "insert": mid},
            )  # type: ignore[attr-defined]
        elif len(a.polygon_uv) >= 3:
            slab_cnt += 1
            pts = [_pt(u, v) for u, v in a.polygon_uv]
            msp.add_lwpolyline(pts, close=True, dxfattribs={"layer": "SLAB"})  # type: ignore[attr-defined]
            cx = sum(p[0] for p in pts) / len(pts)
            cy = sum(p[1] for p in pts) / len(pts)
            msp.add_text(
                f"H={int(round(a.thickness * 1000))}",
                dxfattribs={"layer": "TEXT", "height": text_h * 0.85, "insert": (cx, cy)},
            )  # type: ignore[attr-defined]

    # 3. Columns & Beams
    for m in proj.members:
        if m.ghost:
            continue
        sec = sec_map.get(m.section_id)
        if m.is_point_column:
            col_cnt += 1
            cx, cy = m.p1_uv
            hw = 0.5 * max(0.15, m.width_m)
            hd = 0.5 * max(0.15, m.depth_m)
            corners = [
                _pt(cx - hw, cy - hd),
                _pt(cx + hw, cy - hd),
                _pt(cx + hw, cy + hd),
                _pt(cx - hw, cy + hd),
            ]
            msp.add_lwpolyline(corners, close=True, dxfattribs={"layer": "COL"})  # type: ignore[attr-defined]
            hatch = msp.add_hatch(color=3, dxfattribs={"layer": "COL"})  # type: ignore[attr-defined]
            hatch.paths.add_polyline_path(corners, is_closed=True)
            lbl = _format_section_tag("column", m.section_id, sec)
            msp.add_text(
                lbl,
                dxfattribs={
                    "layer": "TEXT",
                    "height": text_h * 0.75,
                    "insert": _pt(cx + hw + 0.12, cy + hd + 0.10),
                },
            )  # type: ignore[attr-defined]
        else:
            beam_cnt += 1
            p1, p2 = m.p1_uv, m.p2_uv
            dx, dy = p2[0] - p1[0], p2[1] - p1[1]
            length = math.hypot(dx, dy)
            if length <= 1e-6:
                continue
            half_w = 0.5 * max(0.12, m.width_m)
            nx, ny = -dy / length * half_w, dx / length * half_w
            msp.add_line(
                _pt(p1[0] + nx, p1[1] + ny), _pt(p2[0] + nx, p2[1] + ny), dxfattribs={"layer": "BEAM"}
            )  # type: ignore[attr-defined]
            msp.add_line(
                _pt(p1[0] - nx, p1[1] - ny), _pt(p2[0] - nx, p2[1] - ny), dxfattribs={"layer": "BEAM"}
            )  # type: ignore[attr-defined]
            ang = math.degrees(math.atan2(dy, dx))
            if ang > 90.0 or ang <= -90.0:
                ang += 180.0
            lbl = _format_section_tag(m.role, m.section_id, sec)
            mid_x, mid_y = 0.5 * (p1[0] + p2[0]), 0.5 * (p1[1] + p2[1])
            msp.add_text(
                lbl,
                dxfattribs={
                    "layer": "TEXT",
                    "height": text_h * 0.85,
                    "rotation": ang,
                    "insert": _pt(mid_x + nx * 1.4, mid_y + ny * 1.4),
                },
            )  # type: ignore[attr-defined]

    return col_cnt, beam_cnt, wall_cnt, slab_cnt


def export_layout_dxf(
    model: UsmModel,
    output_path: str | Path,
    *,
    plane: WorkingPlane | None = None,
    export_all_plans: bool = False,
    units_mm: bool = True,
    custom_grids: Any | None = None,
) -> DxfExportReport:
    """Export structural plan view(s) of ``model`` to a CAD-standard layered DXF file."""
    out = Path(output_path).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)

    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 4 if units_mm else 6
    scale = 1000.0 if units_mm else 1.0
    for layer_name, color in _DXF_LAYERS:
        if layer_name not in doc.layers:
            doc.layers.add(layer_name, color=color)

    msp = doc.modelspace()
    planes_to_export: list[WorkingPlane]
    if export_all_plans:
        all_planes = build_working_planes(model)
        planes_to_export = [p for p in all_planes if p.kind in ("story_plan", "top_all")] or [all_planes[0]]
    elif plane is not None:
        planes_to_export = [plane]
    else:
        planes_to_export = [build_working_planes(model)[0]]

    xs_all = [float(n.xyz[0]) for n in model.nodes] or [0.0, 12.0]
    plan_span_u = max(12.0, max(xs_all) - min(xs_all)) + 10.0

    tot_col = tot_beam = tot_wall = tot_slab = 0
    for idx, pl in enumerate(planes_to_export):
        cc, bc, wc, sc = _draw_plan_onto_msp(
            msp,
            model,
            pl,
            offset_u_m=idx * plan_span_u,
            offset_v_m=0.0,
            scale=scale,
            draw_title=True,
            custom_grids=custom_grids,
        )
        tot_col += cc
        tot_beam += bc
        tot_wall += wc
        tot_slab += sc

    doc.saveas(str(out))
    return DxfExportReport(
        output_dxf=out,
        plane_count=len(planes_to_export),
        column_count=tot_col,
        beam_count=tot_beam,
        wall_count=tot_wall,
        slab_count=tot_slab,
        units_mm=units_mm,
    )


__all__ = ["DxfExportReport", "export_layout_dxf"]
