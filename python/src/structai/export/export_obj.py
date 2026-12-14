"""Zero-external-dependency Wavefront OBJ/MTL exporter for USM structural models.

Exports extruded 3D structural frame members (I-sections, pipes, boxes, rectangles,
tapered members) and thick shell areas (slabs, walls, membranes) to Wavefront
``.obj`` + companion ``.mtl`` files suitable for Blender, Rhino, SketchUp,
3ds Max, and Maya.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import numpy as np

from structai.usm import Area, Member, UsmModel
from structai.viewer.mesh_builders import build_areas_mesh, build_extruded_members_mesh
from structai.viewer.state import (
    extract_story_elevations,
    infer_area_story,
    infer_member_story,
)

OBJ_MATERIALS: dict[str, dict[str, Any]] = {
    "Steel_Frame": {
        "Ka": (0.14, 0.18, 0.23),
        "Kd": (0.36, 0.46, 0.58),
        "Ks": (0.65, 0.70, 0.78),
        "Ns": 96.0,
        "d": 1.0,
        "illum": 2,
    },
    "Concrete_Frame": {
        "Ka": (0.22, 0.22, 0.22),
        "Kd": (0.68, 0.68, 0.66),
        "Ks": (0.08, 0.08, 0.08),
        "Ns": 16.0,
        "d": 1.0,
        "illum": 2,
    },
    "Other_Frame": {
        "Ka": (0.18, 0.20, 0.23),
        "Kd": (0.50, 0.54, 0.58),
        "Ks": (0.20, 0.22, 0.25),
        "Ns": 32.0,
        "d": 1.0,
        "illum": 2,
    },
    "Concrete_Slab": {
        "Ka": (0.26, 0.26, 0.26),
        "Kd": (0.78, 0.78, 0.76),
        "Ks": (0.06, 0.06, 0.06),
        "Ns": 12.0,
        "d": 1.0,
        "illum": 2,
    },
    "Concrete_Wall": {
        "Ka": (0.20, 0.20, 0.20),
        "Kd": (0.60, 0.60, 0.58),
        "Ks": (0.08, 0.08, 0.08),
        "Ns": 14.0,
        "d": 1.0,
        "illum": 2,
    },
}

_MATERIAL_ORDER: dict[str, int] = {name: idx for idx, name in enumerate(OBJ_MATERIALS)}

_MEMBER_MATERIAL_BY_CODE: dict[int, str] = {
    0: "Concrete_Frame",
    1: "Steel_Frame",
    2: "Other_Frame",
}

_ROLE_GROUP_NAMES: dict[str, str] = {
    "column": "Columns",
    "beam": "Beams",
    "brace": "Braces",
    "truss": "Trusses",
    "other": "Frames",
}

_GROUP_ORDER: dict[str, int] = {
    "Columns": 0,
    "Beams": 1,
    "Braces": 2,
    "Trusses": 3,
    "Frames": 4,
    "Slabs": 5,
    "Walls": 6,
    "Membranes": 7,
}

_STORY_ONLY_RE = re.compile(r"^(?:story\s*\d+|\d+\s*f|level\s*\d+)$", re.IGNORECASE)
_SANITIZE_RE = re.compile(r"[^\w\-]+")


def _sanitize_token(raw: str, fallback: str) -> str:
    """Convert an arbitrary label into a whitespace-free OBJ identifier token."""
    cleaned = _SANITIZE_RE.sub("_", (raw or "").strip()).strip("_")
    return cleaned or fallback


def _resolve_member_group_name(member: Member, story_label: str) -> str:
    """Determine a clean OBJ group suffix for a frame member."""
    raw_grp = (member.group or "").strip()
    if raw_grp and raw_grp.lower() != story_label.lower() and not _STORY_ONLY_RE.match(raw_grp):
        return _sanitize_token(raw_grp, "Frames")
    return _ROLE_GROUP_NAMES.get((member.role or "").strip().lower(), "Frames")


def _build_mtl_text() -> str:
    """Generate the companion Wavefront ``.mtl`` material library text."""
    lines: list[str] = [
        "# StructAI Hub Architectural Material Library",
        "",
    ]
    for name, props in OBJ_MATERIALS.items():
        ka = props["Ka"]
        kd = props["Kd"]
        ks = props["Ks"]
        lines.extend(
            [
                f"newmtl {name}",
                f"Ka {ka[0]:.4f} {ka[1]:.4f} {ka[2]:.4f}",
                f"Kd {kd[0]:.4f} {kd[1]:.4f} {kd[2]:.4f}",
                f"Ks {ks[0]:.4f} {ks[1]:.4f} {ks[2]:.4f}",
                f"Ns {props['Ns']:.1f}",
                f"d {props['d']:.2f}",
                f"illum {props['illum']}",
                "",
            ]
        )
    return "\n".join(lines)


def _project_polygon_2d(poly_pts: np.ndarray) -> np.ndarray | None:
    """Project a 3D polygon onto its Newell-normal plane as CCW 2D coordinates."""
    n = len(poly_pts)
    if n < 3:
        return None

    rel = poly_pts - poly_pts[0]
    nxt = np.roll(rel, -1, axis=0)
    normal = np.sum(np.cross(rel, nxt), axis=0)
    norm_len = float(np.linalg.norm(normal))
    if norm_len < 1e-12:
        return None

    n_hat = normal / norm_len
    ref = np.array([1.0, 0.0, 0.0], dtype=np.float64)
    if abs(float(np.dot(n_hat, ref))) > 0.9:
        ref = np.array([0.0, 1.0, 0.0], dtype=np.float64)
    u = np.cross(n_hat, ref)
    u /= float(np.linalg.norm(u))
    v = np.cross(n_hat, u)

    x2 = rel @ u
    y2 = rel @ v
    # Ensure positive signed area (CCW in 2D) so ear-clipping preserves original winding.
    area2 = float(np.sum(x2 * np.roll(y2, -1) - np.roll(x2, -1) * y2))
    if area2 < 0.0:
        v = -v
        y2 = -y2
    return np.column_stack((x2, y2))


def _point_in_triangle_2d(
    px: float,
    py: float,
    ax: float,
    ay: float,
    bx: float,
    by: float,
    cx: float,
    cy: float,
    eps: float = 1e-12,
) -> bool:
    """Return True if point ``(px, py)`` lies inside or on the edges of CCW triangle ``(a, b, c)``."""
    c1 = (bx - ax) * (py - ay) - (by - ay) * (px - ax)
    if c1 < -eps:
        return False
    c2 = (cx - bx) * (py - by) - (cy - by) * (px - bx)
    if c2 < -eps:
        return False
    c3 = (ax - cx) * (py - cy) - (ay - cy) * (px - cx)
    return c3 >= -eps


def _triangulate_polygon_ear_clip(
    vert_indices: np.ndarray,
    points_f64: np.ndarray,
) -> list[tuple[int, int, int]]:
    """Triangulate an arbitrary simple 3D polygon (convex or concave) preserving winding."""
    m = len(vert_indices)
    if m < 3:
        return []
    if m == 3:
        return [(int(vert_indices[0]), int(vert_indices[1]), int(vert_indices[2]))]

    poly_pts = points_f64[vert_indices]
    pts2d = _project_polygon_2d(poly_pts)
    if pts2d is None:
        v0 = int(vert_indices[0])
        return [(v0, int(vert_indices[k]), int(vert_indices[k + 1])) for k in range(1, m - 1)]

    # Fast convexity check: if all interior turns are non-negative, fan triangulation is exact.
    prev_p = np.roll(pts2d, 1, axis=0)
    next_p = np.roll(pts2d, -1, axis=0)
    e1 = pts2d - prev_p
    e2 = next_p - pts2d
    cross_z = e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]
    if np.all(cross_z >= -1e-10):
        v0 = int(vert_indices[0])
        return [(v0, int(vert_indices[k]), int(vert_indices[k + 1])) for k in range(1, m - 1)]

    # Special O(1) exact split for a concave quad along its unique reflex vertex.
    if m == 4:
        reflex = int(np.argmin(cross_z))
        r0 = int(vert_indices[reflex])
        r1 = int(vert_indices[(reflex + 1) % 4])
        r2 = int(vert_indices[(reflex + 2) % 4])
        r3 = int(vert_indices[(reflex + 3) % 4])
        return [(r0, r1, r2), (r0, r2, r3)]

    # General ear-clipping for concave n-gons (m >= 5).
    ring = list(range(m))
    tris: list[tuple[int, int, int]] = []
    max_iters = m * m
    iters = 0

    while len(ring) > 3 and iters < max_iters:
        iters += 1
        ear_found = False
        ring_len = len(ring)

        for pos in range(ring_len):
            i_prev = ring[(pos - 1) % ring_len]
            i_curr = ring[pos]
            i_next = ring[(pos + 1) % ring_len]

            ax, ay = float(pts2d[i_prev, 0]), float(pts2d[i_prev, 1])
            bx, by = float(pts2d[i_curr, 0]), float(pts2d[i_curr, 1])
            cx, cy = float(pts2d[i_next, 0]), float(pts2d[i_next, 1])

            cross = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)
            if cross <= 1e-12:
                continue

            contains_other = False
            for other_pos in range(ring_len):
                i_other = ring[other_pos]
                if i_other in (i_prev, i_curr, i_next):
                    continue
                px, py = float(pts2d[i_other, 0]), float(pts2d[i_other, 1])
                if _point_in_triangle_2d(px, py, ax, ay, bx, by, cx, cy):
                    contains_other = True
                    break

            if not contains_other:
                tris.append(
                    (
                        int(vert_indices[i_prev]),
                        int(vert_indices[i_curr]),
                        int(vert_indices[i_next]),
                    )
                )
                ring.pop(pos)
                ear_found = True
                break

        if not ear_found:
            # Fallback for nearly collinear / degenerate polygon vertices.
            best_pos = 0
            best_cross = -float("inf")
            for pos in range(ring_len):
                i_prev = ring[(pos - 1) % ring_len]
                i_curr = ring[pos]
                i_next = ring[(pos + 1) % ring_len]
                ax, ay = float(pts2d[i_prev, 0]), float(pts2d[i_prev, 1])
                bx, by = float(pts2d[i_curr, 0]), float(pts2d[i_curr, 1])
                cx, cy = float(pts2d[i_next, 0]), float(pts2d[i_next, 1])
                cross = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)
                if cross > best_cross:
                    best_cross = cross
                    best_pos = pos
            i_prev = ring[(best_pos - 1) % ring_len]
            i_curr = ring[best_pos]
            i_next = ring[(best_pos + 1) % ring_len]
            tris.append(
                (
                    int(vert_indices[i_prev]),
                    int(vert_indices[i_curr]),
                    int(vert_indices[i_next]),
                )
            )
            ring.pop(best_pos)

    if len(ring) == 3:
        tris.append(
            (
                int(vert_indices[ring[0]]),
                int(vert_indices[ring[1]]),
                int(vert_indices[ring[2]]),
            )
        )
    return tris


def _extract_triangles_from_polydata(
    mesh: Any,
    *,
    assume_convex: bool,
) -> tuple[np.ndarray, np.ndarray]:
    """Triangulate all polygon cells of a PyVista ``PolyData`` mesh.

    Returns ``(triangles, cell_indices)`` where ``triangles`` has shape ``(T, 3)``
    with 0-based vertex indices into ``mesh.points`` and ``cell_indices`` has shape
    ``(T,)`` mapping each triangle back to its source cell index.
    """
    polys = mesh.GetPolys()
    if polys is None or polys.GetNumberOfCells() == 0:
        return np.empty((0, 3), dtype=np.int64), np.empty(0, dtype=np.int64)

    offs = np.asarray(polys.GetOffsetsArray(), dtype=np.int64)
    conn = np.asarray(polys.GetConnectivityArray(), dtype=np.int64)
    if len(offs) < 2:
        return np.empty((0, 3), dtype=np.int64), np.empty(0, dtype=np.int64)

    sizes = np.diff(offs)
    starts = offs[:-1]

    tri_parts: list[np.ndarray] = []
    cell_parts: list[np.ndarray] = []

    # 1. Triangles (size == 3)
    mask3 = sizes == 3
    if np.any(mask3):
        c3 = np.flatnonzero(mask3)
        idx3 = starts[c3, None] + np.arange(3, dtype=np.int64)[None, :]
        tri_parts.append(conn[idx3])
        cell_parts.append(c3)

    # 2. Quads (size == 4)
    mask4 = sizes == 4
    if np.any(mask4):
        c4 = np.flatnonzero(mask4)
        idx4 = starts[c4, None] + np.arange(4, dtype=np.int64)[None, :]
        q = conn[idx4]
        if assume_convex:
            tri_parts.append(q[:, [0, 1, 2]])
            tri_parts.append(q[:, [0, 2, 3]])
            cell_parts.append(c4)
            cell_parts.append(c4)
        else:
            points_f64 = np.asarray(mesh.points, dtype=np.float64)
            quad_tris: list[tuple[int, int, int]] = []
            quad_cells: list[int] = []
            for local_i, cell_id in enumerate(c4.tolist()):
                poly_tris = _triangulate_polygon_ear_clip(q[local_i], points_f64)
                quad_tris.extend(poly_tris)
                quad_cells.extend([cell_id] * len(poly_tris))
            if quad_tris:
                tri_parts.append(np.asarray(quad_tris, dtype=np.int64))
                cell_parts.append(np.asarray(quad_cells, dtype=np.int64))

    # 3. General N-gons (size > 4)
    mask_n = sizes > 4
    if np.any(mask_n):
        cn = np.flatnonzero(mask_n)
        if assume_convex:
            # Vectorized fan triangulation grouped by polygon vertex count (e.g. 16-gon pipe caps).
            unique_ks = np.unique(sizes[cn])
            for k in unique_ks.tolist():
                ck = cn[sizes[cn] == k]
                idxk = starts[ck, None] + np.arange(k, dtype=np.int64)[None, :]
                poly_k = conn[idxk]  # (m, k)
                fan_count = k - 2
                v0 = np.broadcast_to(poly_k[:, 0:1], (len(ck), fan_count))
                v1 = poly_k[:, 1 : k - 1]
                v2 = poly_k[:, 2:k]
                fan_tris = np.stack((v0, v1, v2), axis=2).reshape(-1, 3)
                tri_parts.append(fan_tris)
                cell_parts.append(np.repeat(ck, fan_count))
        else:
            points_f64 = np.asarray(mesh.points, dtype=np.float64)
            ngon_tris: list[tuple[int, int, int]] = []
            ngon_cells: list[int] = []
            for cell_id in cn.tolist():
                st = int(starts[cell_id])
                sz = int(sizes[cell_id])
                poly_tris = _triangulate_polygon_ear_clip(conn[st : st + sz], points_f64)
                ngon_tris.extend(poly_tris)
                ngon_cells.extend([cell_id] * len(poly_tris))
            if ngon_tris:
                tri_parts.append(np.asarray(ngon_tris, dtype=np.int64))
                cell_parts.append(np.asarray(ngon_cells, dtype=np.int64))

    if not tri_parts:
        return np.empty((0, 3), dtype=np.int64), np.empty(0, dtype=np.int64)

    return np.vstack(tri_parts), np.concatenate(cell_parts)


def _compute_deduplicated_normals(
    pts: np.ndarray,
    tris: np.ndarray,
    *,
    y_up: bool,
) -> tuple[np.ndarray, np.ndarray]:
    """Compute unit face normals and deduplicate them with packed int64 keys.

    Returns ``(unique_normals, tri_normal_indices)`` where ``tri_normal_indices``
    contains 0-based indices into ``unique_normals``.
    """
    if len(tris) == 0:
        return np.empty((0, 3), dtype=np.float64), np.empty(0, dtype=np.int64)

    v0 = pts[tris[:, 0]]
    v1 = pts[tris[:, 1]]
    v2 = pts[tris[:, 2]]
    cross = np.cross(v1 - v0, v2 - v0)
    lengths = np.linalg.norm(cross, axis=1)
    valid = lengths > 1e-12

    normals = np.empty_like(cross)
    normals[valid] = cross[valid] / lengths[valid, None]
    if not np.all(valid):
        fallback = np.array([0.0, 1.0, 0.0] if y_up else [0.0, 0.0, 1.0], dtype=np.float64)
        normals[~valid] = fallback
    normals = np.where(np.abs(normals) < 1e-12, 0.0, normals)

    # Quantize to 1e-5 resolution and pack 3x18-bit unsigned offsets into one int64 key.
    nq = np.clip(np.rint(normals * 100000.0).astype(np.int64), -100000, 100000) + 100000
    keys = (nq[:, 0] << 36) | (nq[:, 1] << 18) | nq[:, 2]
    _, first_idx, inverse = np.unique(keys, return_index=True, return_inverse=True)
    return normals[first_idx], inverse.astype(np.int64, copy=False)


def export_usm_to_obj(
    model: UsmModel,
    output_path: str | Path,
    *,
    include_slabs: bool = True,
    include_walls: bool = True,
    detail_level: str = "auto",
    y_up: bool = False,
) -> dict[str, Any]:
    """Export a ``UsmModel`` to Wavefront ``.obj`` and companion ``.mtl`` files.

    Parameters
    ----------
    model:
        Unified Structural Model to export.
    output_path:
        Destination ``.obj`` file path. The companion material library is written
        next to it as ``output_path.with_suffix(".mtl")``.
    include_slabs:
        Whether to include extruded slab and membrane shell elements.
    include_walls:
        Whether to include extruded wall shell elements.
    detail_level:
        Member extrusion detail passed to ``build_extruded_members_mesh``
        (``"auto"``, ``"fine"``, or ``"coarse"``).
    y_up:
        When ``False`` (default), keeps USM right-handed Z-up ``(x, y, z)`` for
        Rhino/CAD. When ``True``, converts right-handed ``(x, y, z) -> (x, z, -y)``
        for Blender/Maya.

    Returns
    -------
    dict[str, Any]
        Export summary containing ``obj_path``, ``mtl_path``, ``vertex_count``,
        ``triangle_count``, ``group_count``, and ``materials``.
    """
    obj_path = Path(output_path)
    mtl_path = obj_path.with_suffix(".mtl")
    obj_path.parent.mkdir(parents=True, exist_ok=True)

    node_map = {n.id: n for n in model.nodes}
    section_map = {s.id: s for s in model.sections}
    material_map = {m.id: m for m in model.materials}
    story_elevations = extract_story_elevations(model)
    story_rank = {
        _sanitize_token(name, "Structure"): idx for idx, (name, _) in enumerate(story_elevations)
    }

    pts_parts: list[np.ndarray] = []
    tri_parts: list[np.ndarray] = []
    bucket_parts: list[np.ndarray] = []
    bucket_key_to_id: dict[tuple[str, str, str], int] = {}
    bucket_keys: list[tuple[str, str, str]] = []

    def _get_bucket_id(story: str, group: str, material: str) -> int:
        key = (story, group, material)
        bid = bucket_key_to_id.get(key)
        if bid is None:
            bid = len(bucket_keys)
            bucket_key_to_id[key] = bid
            bucket_keys.append(key)
        return bid

    vert_offset = 0

    # 1. Extruded frame members (I-sections, pipes, boxes, rects, tapered)
    member_mesh = build_extruded_members_mesh(
        model.members,
        node_map,
        section_map,
        material_map=material_map,
        detail_level=detail_level,
    )
    if member_mesh is not None and member_mesh.n_cells > 0:
        m_tris, m_cell_idx = _extract_triangles_from_polydata(member_mesh, assume_convex=True)
        if len(m_tris) > 0:
            m_pts = np.asarray(member_mesh.points, dtype=np.float64)
            cell_mem_idx = np.asarray(member_mesh.cell_data["member_index"], dtype=np.int64)
            cell_mat_code = np.asarray(member_mesh.cell_data["material_code"], dtype=np.int64)

            member_story_group: list[tuple[str, str]] = []
            for mem in model.members:
                raw_story = infer_member_story(mem, node_map, story_elevations)
                story_tok = _sanitize_token(raw_story, "Structure")
                group_tok = _resolve_member_group_name(mem, story_tok)
                member_story_group.append((story_tok, group_tok))

            # Map (member_index, material_code) -> bucket_id once per unique member.
            member_bucket_lut = np.empty((len(model.members), 3), dtype=np.int64)
            member_bucket_lut.fill(-1)

            # Determine unique (member, mat_code) pairs present in cell_data cleanly.
            pair_keys = cell_mem_idx * 4 + np.clip(cell_mat_code, 0, 2)
            for pk in np.unique(pair_keys).tolist():
                mi = pk // 4
                mc = pk % 4
                st_tok, grp_tok = member_story_group[mi]
                mtl_name = _MEMBER_MATERIAL_BY_CODE.get(mc, "Other_Frame")
                member_bucket_lut[mi, mc] = _get_bucket_id(st_tok, grp_tok, mtl_name)

            cell_buckets = member_bucket_lut[cell_mem_idx, np.clip(cell_mat_code, 0, 2)]
            tri_buckets = cell_buckets[m_cell_idx]

            pts_parts.append(m_pts)
            tri_parts.append(m_tris + vert_offset)
            bucket_parts.append(tri_buckets)
            vert_offset += len(m_pts)

    # 2. Extruded shell areas (slabs, walls, membranes)
    selected_areas: list[Area] = []
    for area in model.areas:
        atype = (area.type or "").strip().lower()
        if atype == "wall":
            if include_walls:
                selected_areas.append(area)
        elif include_slabs:
            selected_areas.append(area)

    if selected_areas:
        area_mesh = build_areas_mesh(selected_areas, node_map, extrude_thickness=True)
        if area_mesh is not None and area_mesh.n_cells > 0:
            a_tris, a_cell_idx = _extract_triangles_from_polydata(area_mesh, assume_convex=False)
            if len(a_tris) > 0:
                a_pts = np.asarray(area_mesh.points, dtype=np.float64)
                cell_area_idx = np.asarray(area_mesh.cell_data["area_index"], dtype=np.int64)

                area_bucket_lut = np.empty(len(selected_areas), dtype=np.int64)
                for idx, area in enumerate(selected_areas):
                    raw_story = infer_area_story(area, node_map, story_elevations)
                    story_tok = _sanitize_token(raw_story, "Structure")
                    atype = (area.type or "").strip().lower()
                    if atype == "wall":
                        group_tok = "Walls"
                        mtl_name = "Concrete_Wall"
                    elif atype == "membrane":
                        group_tok = "Membranes"
                        mtl_name = "Concrete_Slab"
                    else:
                        group_tok = "Slabs"
                        mtl_name = "Concrete_Slab"
                    area_bucket_lut[idx] = _get_bucket_id(story_tok, group_tok, mtl_name)

                cell_buckets = area_bucket_lut[cell_area_idx]
                tri_buckets = cell_buckets[a_cell_idx]

                pts_parts.append(a_pts)
                tri_parts.append(a_tris + vert_offset)
                bucket_parts.append(tri_buckets)
                vert_offset += len(a_pts)

    # Assemble combined geometry
    if pts_parts:
        raw_pts = np.vstack(pts_parts)
        if y_up:
            all_pts = np.empty_like(raw_pts)
            all_pts[:, 0] = raw_pts[:, 0]
            all_pts[:, 1] = raw_pts[:, 2]
            all_pts[:, 2] = -raw_pts[:, 1]
        else:
            all_pts = raw_pts
        all_pts = np.where(all_pts == 0.0, 0.0, all_pts)
        all_tris = np.vstack(tri_parts)
        all_buckets = np.concatenate(bucket_parts)
    else:
        all_pts = np.empty((0, 3), dtype=np.float64)
        all_tris = np.empty((0, 3), dtype=np.int64)
        all_buckets = np.empty(0, dtype=np.int64)

    unique_normals, tri_norm_idx = _compute_deduplicated_normals(all_pts, all_tris, y_up=y_up)

    # Write companion .mtl file
    mtl_path.write_text(_build_mtl_text(), encoding="utf-8")

    # Sort buckets deterministically by (story_order, group_order, material_order)
    def _bucket_sort_key(bid: int) -> tuple[int, str, int, str, int, str]:
        story_tok, group_tok, mtl_name = bucket_keys[bid]
        return (
            story_rank.get(story_tok, 1_000_000),
            story_tok,
            _GROUP_ORDER.get(group_tok, 1_000_000),
            group_tok,
            _MATERIAL_ORDER.get(mtl_name, 1_000_000),
            mtl_name,
        )

    # Partition triangles by bucket in O(T log T) pure NumPy without per-triangle Python loops.
    bucket_slices: dict[int, tuple[int, int]] = {}
    if len(all_tris) > 0:
        order = np.argsort(all_buckets, kind="stable")
        sorted_buckets = all_buckets[order]
        sorted_tris_1 = all_tris[order] + 1
        sorted_norms_1 = tri_norm_idx[order] + 1
        split_pts = np.flatnonzero(np.diff(sorted_buckets)) + 1
        starts = np.concatenate(([0], split_pts))
        ends = np.concatenate((split_pts, [len(sorted_buckets)]))
        for s_idx, e_idx in zip(starts.tolist(), ends.tolist()):
            bucket_slices[int(sorted_buckets[s_idx])] = (s_idx, e_idx)
    else:
        sorted_tris_1 = np.empty((0, 3), dtype=np.int64)
        sorted_norms_1 = np.empty(0, dtype=np.int64)

    active_bids = sorted(bucket_slices.keys(), key=_bucket_sort_key)

    # Assemble OBJ file text using fast list-comprehension formatting over native Python lists.
    project_name = getattr(model.meta, "project", "") or "StructAI"
    up_label = "Y-up (Blender/Maya)" if y_up else "Z-up (Rhino/CAD)"
    chunks: list[str] = [
        "\n".join(
            [
                "# StructAI Hub Wavefront OBJ Export",
                f"# Project: {project_name}",
                "# Units: meters (m)",
                f"# Coordinate System: {up_label}",
                f"mtllib {mtl_path.name}",
                "",
            ]
        )
    ]

    if len(all_pts) > 0:
        chunks.append(
            "\n".join(
                f"v {x:.6f} {y:.6f} {z:.6f}" for x, y, z in all_pts.tolist()
            )
            + "\n"
        )

    if len(unique_normals) > 0:
        chunks.append(
            "\n".join(
                f"vn {nx:.6f} {ny:.6f} {nz:.6f}" for nx, ny, nz in unique_normals.tolist()
            )
            + "\n"
        )

    # Group buckets under `o <Story>_<Group>` with one or more `usemtl <Material>` sections.
    emitted_objects: set[str] = set()
    used_materials: list[str] = []
    used_materials_set: set[str] = set()
    current_obj = ""

    # Pre-convert face index tuples once for fast slicing.
    if len(sorted_tris_1) > 0:
        face_rows = np.column_stack((sorted_tris_1, sorted_norms_1)).tolist()
    else:
        face_rows = []

    for bid in active_bids:
        story_tok, group_tok, mtl_name = bucket_keys[bid]
        obj_name = f"{story_tok}_{group_tok}"
        header_lines: list[str] = []
        if obj_name != current_obj:
            header_lines.append(f"o {obj_name}")
            current_obj = obj_name
            emitted_objects.add(obj_name)
        header_lines.append(f"usemtl {mtl_name}")
        if mtl_name not in used_materials_set:
            used_materials_set.add(mtl_name)
            used_materials.append(mtl_name)

        s_idx, e_idx = bucket_slices[bid]
        face_lines = [
            f"f {a}//{n} {b}//{n} {c}//{n}" for a, b, c, n in face_rows[s_idx:e_idx]
        ]
        chunks.append("\n".join(header_lines) + "\n" + "\n".join(face_lines) + "\n")

    obj_path.write_text("\n".join(chunks), encoding="utf-8")

    return {
        "obj_path": str(obj_path),
        "mtl_path": str(mtl_path),
        "vertex_count": int(len(all_pts)),
        "triangle_count": int(len(all_tris)),
        "group_count": int(len(emitted_objects)),
        "materials": used_materials,
    }


__all__ = [
    "OBJ_MATERIALS",
    "export_usm_to_obj",
]
