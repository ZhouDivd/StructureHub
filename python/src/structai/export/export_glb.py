"""Zero-dependency glTF 2.0 binary (.glb) exporter for USM models."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np
import pyvista as pv

from structai.export.glb_io import (
    GLTF_MODE_TRIANGLES,
    GlbAccessorPacker,
    hex_to_linear_rgba,
    pack_glb_bytes,
    srgb_to_linear_array,
    usm_to_yup_points,
)
from structai.export.walkthrough_payload import build_walkthrough_payload
from structai.usm import Material, Node, Section, UsmModel
from structai.viewer.diagrams import (
    compute_member_utilization,
    is_steel_member,
)
from structai.viewer.mesh_builders import (
    build_areas_mesh,
    build_extruded_members_mesh,
    split_extruded_mesh_by_material,
)
from structai.viewer.state import (
    GOVERNING_CASE_KEY,
    compute_model_bounds,
)

_MATERIAL_SPECS: dict[str, dict[str, Any]] = {
    "Steel_Members": {
        "hex": "#7c8fa6",
        "metallic": 0.78,
        "roughness": 0.32,
        "double_sided": False,
    },
    "Concrete_Members": {
        "hex": "#cbd5e1",
        "metallic": 0.02,
        "roughness": 0.85,
        "double_sided": False,
    },
    "Other_Members": {
        "hex": "#94a3b8",
        "metallic": 0.15,
        "roughness": 0.65,
        "double_sided": False,
    },
    "Concrete_Slabs": {
        "hex": "#d6dbe2",
        "metallic": 0.0,
        "roughness": 0.88,
        "double_sided": True,
    },
    "Concrete_Walls": {
        "hex": "#bcc6d4",
        "metallic": 0.0,
        "roughness": 0.86,
        "double_sided": True,
    },
    "DC_Heatmap": {
        "hex": "#ffffff",
        "metallic": 0.15,
        "roughness": 0.55,
        "double_sided": False,
    },
}

_MATERIAL_GROUP_TO_NODE: tuple[tuple[str, str], ...] = (
    ("steel", "Steel_Members"),
    ("concrete", "Concrete_Members"),
    ("other", "Other_Members"),
)

_DC_COLOR_STOPS_X = np.array([0.0, 0.55, 0.85, 1.0, 1.2], dtype=np.float64)
_DC_COLOR_STOPS_R = np.array([34, 234, 249, 239, 185], dtype=np.float64) / 255.0
_DC_COLOR_STOPS_G = np.array([197, 179, 115, 68, 28], dtype=np.float64) / 255.0
_DC_COLOR_STOPS_B = np.array([94, 8, 22, 68, 28], dtype=np.float64) / 255.0
_NEUTRAL_CONCRETE_SRGB = np.array([148, 163, 184], dtype=np.float64) / 255.0


def _dc_values_to_linear_rgb(dc_values: np.ndarray, is_steel_mask: np.ndarray) -> np.ndarray:
    """Map per-member D/C utilization values to linear RGB float32 colors."""
    n = len(dc_values)
    srgb = np.tile(_NEUTRAL_CONCRETE_SRGB, (n, 1))
    if np.any(is_steel_mask):
        dc_clean = np.nan_to_num(dc_values[is_steel_mask], nan=0.0, posinf=1.2, neginf=0.0)
        dc_clipped = np.clip(dc_clean, 0.0, 1.2)
        srgb[is_steel_mask, 0] = np.interp(dc_clipped, _DC_COLOR_STOPS_X, _DC_COLOR_STOPS_R)
        srgb[is_steel_mask, 1] = np.interp(dc_clipped, _DC_COLOR_STOPS_X, _DC_COLOR_STOPS_G)
        srgb[is_steel_mask, 2] = np.interp(dc_clipped, _DC_COLOR_STOPS_X, _DC_COLOR_STOPS_B)
    return srgb_to_linear_array(srgb)


def _triangulate_polydata_flat(
    mesh: pv.PolyData,
    entity_index_key: str,
    entity_ids: list[str],
    entity_type: str,
    *,
    per_entity_rgb: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray | None, list[list[Any]]]:
    """Triangulate a PyVista PolyData into flat-shaded Y-up vertex arrays and RLE triangle ranges.

    Returns ``(positions, normals, colors_or_none, tri_ranges)`` where each entry in
    ``tri_ranges`` is ``[start_tri, tri_count, entity_type, entity_id]``.
    """
    n_cells = int(mesh.n_cells)
    if n_cells == 0:
        empty = np.empty((0, 3), dtype=np.float32)
        return empty, empty, (empty if per_entity_rgb is not None else None), []

    polys = mesh.GetPolys()
    if polys is None or polys.GetNumberOfCells() != n_cells:
        empty = np.empty((0, 3), dtype=np.float32)
        return empty, empty, (empty if per_entity_rgb is not None else None), []

    offs = np.asarray(polys.GetOffsetsArray(), dtype=np.int64)
    conn = np.asarray(polys.GetConnectivityArray(), dtype=np.int64)
    if len(offs) != n_cells + 1 or len(conn) == 0:
        empty = np.empty((0, 3), dtype=np.float32)
        return empty, empty, (empty if per_entity_rgb is not None else None), []

    sizes = np.diff(offs)
    valid_cells = np.flatnonzero(sizes >= 3)
    if len(valid_cells) == 0:
        empty = np.empty((0, 3), dtype=np.float32)
        return empty, empty, (empty if per_entity_rgb is not None else None), []

    cell_entity_indices = np.asarray(mesh.cell_data[entity_index_key], dtype=np.int64)

    if len(valid_cells) == n_cells and int(sizes.min()) == 4 and int(sizes.max()) == 4:
        quads = conn.reshape(n_cells, 4)
        tri_idx = np.empty((n_cells * 2, 3), dtype=np.int64)
        tri_idx[0::2] = quads[:, (0, 1, 2)]
        tri_idx[1::2] = quads[:, (0, 2, 3)]
        tri_entity_idx = np.repeat(cell_entity_indices, 2)
    else:
        valid_sizes = sizes[valid_cells]
        valid_starts = offs[:-1][valid_cells]
        n_tris_per_cell = valid_sizes - 2
        total_tris = int(n_tris_per_cell.sum())

        cum = np.cumsum(n_tris_per_cell)
        cell_tri_starts = np.empty_like(cum)
        cell_tri_starts[0] = 0
        cell_tri_starts[1:] = cum[:-1]

        local_k = np.arange(total_tris, dtype=np.int64) - np.repeat(cell_tri_starts, n_tris_per_cell)
        base_off = np.repeat(valid_starts, n_tris_per_cell)

        tri_idx = np.column_stack(
            (
                conn[base_off],
                conn[base_off + local_k + 1],
                conn[base_off + local_k + 2],
            )
        )
        tri_entity_idx = np.repeat(cell_entity_indices[valid_cells], n_tris_per_cell)

    # Sort triangles stably by entity index so every entity gets one contiguous triangle range.
    order = np.argsort(tri_entity_idx, kind="stable")
    tri_idx = tri_idx[order]
    tri_entity_idx = tri_entity_idx[order]

    pts_yup = usm_to_yup_points(np.asarray(mesh.points, dtype=np.float32))
    tri_verts = pts_yup[tri_idx]  # (T, 3, 3)

    v0 = tri_verts[:, 0, :].astype(np.float64)
    v1 = tri_verts[:, 1, :].astype(np.float64)
    v2 = tri_verts[:, 2, :].astype(np.float64)
    cross = np.cross(v1 - v0, v2 - v0)
    norms = np.linalg.norm(cross, axis=1, keepdims=True)
    safe_norms = np.where(norms > 1e-12, norms, 1.0)
    unit_normals = np.where(
        norms > 1e-12,
        cross / safe_norms,
        np.array([[0.0, 1.0, 0.0]], dtype=np.float64),
    ).astype(np.float32)

    positions = np.ascontiguousarray(tri_verts.reshape(-1, 3), dtype=np.float32)
    normals = np.ascontiguousarray(np.repeat(unit_normals, 3, axis=0), dtype=np.float32)

    colors: np.ndarray | None = None
    if per_entity_rgb is not None:
        tri_rgb = per_entity_rgb[tri_entity_idx]
        colors = np.ascontiguousarray(np.repeat(tri_rgb, 3, axis=0), dtype=np.float32)

    # Run-length encode contiguous triangle ranges per entity.
    change = np.empty(len(tri_entity_idx), dtype=bool)
    change[0] = True
    change[1:] = tri_entity_idx[1:] != tri_entity_idx[:-1]
    starts = np.flatnonzero(change)
    counts = np.diff(np.append(starts, len(tri_entity_idx)))
    unique_eidx = tri_entity_idx[starts]

    tri_ranges: list[list[Any]] = [
        [int(s), int(c), entity_type, entity_ids[int(e)]]
        for s, c, e in zip(starts, counts, unique_eidx)
    ]

    return positions, normals, colors, tri_ranges


def _pack_glb(
    scene_name: str,
    mesh_payloads: list[tuple[str, np.ndarray, np.ndarray, np.ndarray | None]],
) -> bytes:
    """Serialize batched flat-shaded meshes into a standards-compliant glTF 2.0 binary (.glb)."""
    packer = GlbAccessorPacker()
    materials: list[dict[str, Any]] = []
    meshes: list[dict[str, Any]] = []
    nodes: list[dict[str, Any]] = []

    for node_name, positions, normals, colors in mesh_payloads:
        if len(positions) == 0:
            continue

        pos_acc = packer.append_vec3_float(positions)
        nrm_acc = packer.append_vec3_float(normals)
        attributes: dict[str, int] = {
            "POSITION": pos_acc,
            "NORMAL": nrm_acc,
        }
        if colors is not None:
            attributes["COLOR_0"] = packer.append_vec3_float(colors)

        spec = _MATERIAL_SPECS.get(node_name, _MATERIAL_SPECS["Other_Members"])
        mat_idx = len(materials)
        mat_entry: dict[str, Any] = {
            "name": f"{node_name}_Mat",
            "pbrMetallicRoughness": {
                "baseColorFactor": hex_to_linear_rgba(spec["hex"], 1.0),
                "metallicFactor": float(spec["metallic"]),
                "roughnessFactor": float(spec["roughness"]),
            },
        }
        if spec.get("double_sided", False):
            mat_entry["doubleSided"] = True
        materials.append(mat_entry)

        mesh_idx = len(meshes)
        meshes.append(
            {
                "name": node_name,
                "primitives": [
                    {
                        "attributes": attributes,
                        "material": mat_idx,
                        "mode": GLTF_MODE_TRIANGLES,
                    }
                ],
            }
        )
        nodes.append({"name": node_name, "mesh": mesh_idx})

    bin_bytes = packer.finish_bin()
    gltf: dict[str, Any] = {
        "asset": {
            "version": "2.0",
            "generator": "StructAI-Hub glTF 2.0 Exporter",
        },
        "scene": 0,
        "scenes": [
            {
                "name": scene_name or "StructAI",
                "nodes": list(range(len(nodes))),
            }
        ],
    }
    if nodes:
        gltf["nodes"] = nodes
        gltf["meshes"] = meshes
        gltf["materials"] = materials
        gltf["accessors"] = packer.accessors
        gltf["bufferViews"] = packer.buffer_views
        gltf["buffers"] = [{"byteLength": len(bin_bytes)}]

    return pack_glb_bytes(gltf, bin_bytes)


def _compute_member_dc_and_steel_arrays(
    model: UsmModel,
    case_name: str,
    section_map: dict[str, Section],
    material_map: dict[str, Material],
) -> tuple[np.ndarray, np.ndarray]:
    """Compute per-member D/C ratios and steel flags aligned with ``model.members``."""
    n = len(model.members)
    dc_arr = np.zeros(n, dtype=np.float64)
    steel_arr = np.zeros(n, dtype=bool)
    has_results = model.results is not None

    for idx, mem in enumerate(model.members):
        is_st = is_steel_member(mem, section_map, material_map)
        steel_arr[idx] = is_st
        if is_st and has_results:
            dc_arr[idx] = compute_member_utilization(
                model,
                mem,
                case_name,
                section_map=section_map,
                material_map=material_map,
            )
    return dc_arr, steel_arr


def _build_glb_data(
    model: UsmModel,
    *,
    include_slabs: bool = True,
    include_walls: bool = True,
    include_dc_colors: bool = True,
    case_name: str = GOVERNING_CASE_KEY,
    detail_level: str = "auto",
) -> tuple[bytes, dict[str, Any], dict[str, Any]]:
    """Build GLB bytes, export stats, and precomputed lookup context for ``model``."""
    node_map: dict[str, Node] = {n.id: n for n in model.nodes}
    section_map: dict[str, Section] = {s.id: s for s in model.sections}
    material_map: dict[str, Material] = {m.id: m for m in model.materials}

    member_ids = [m.id for m in model.members]
    dc_arr, steel_arr = _compute_member_dc_and_steel_arrays(
        model, case_name, section_map, material_map
    )

    mesh_payloads: list[tuple[str, np.ndarray, np.ndarray, np.ndarray | None]] = []
    tri_ranges_by_node: dict[str, list[list[Any]]] = {}

    global_min = np.array([math.inf, math.inf, math.inf], dtype=np.float64)
    global_max = np.array([-math.inf, -math.inf, -math.inf], dtype=np.float64)
    total_triangles = 0
    total_vertices = 0

    def _register_mesh(
        node_name: str,
        positions: np.ndarray,
        normals: np.ndarray,
        colors: np.ndarray | None,
        ranges: list[list[Any]],
    ) -> None:
        nonlocal global_min, global_max, total_triangles, total_vertices
        if len(positions) == 0:
            return
        mesh_payloads.append((node_name, positions, normals, colors))
        tri_ranges_by_node[node_name] = ranges
        v_count = int(positions.shape[0])
        total_vertices += v_count
        total_triangles += v_count // 3
        p_min = np.min(positions, axis=0).astype(np.float64)
        p_max = np.max(positions, axis=0).astype(np.float64)
        global_min = np.minimum(global_min, p_min)
        global_max = np.maximum(global_max, p_max)

    member_mesh = build_extruded_members_mesh(
        model.members,
        node_map,
        section_map,
        material_map=material_map,
        detail_level=detail_level,
    )
    if member_mesh is not None and member_mesh.n_cells > 0:
        by_mat = split_extruded_mesh_by_material(member_mesh)
        for mat_key, node_name in _MATERIAL_GROUP_TO_NODE:
            sub = by_mat.get(mat_key)
            if sub is None or sub.n_cells == 0:
                continue
            pos, nrm, _, ranges = _triangulate_polydata_flat(
                sub, "member_index", member_ids, "member"
            )
            _register_mesh(node_name, pos, nrm, None, ranges)

    if include_slabs and model.areas:
        slab_areas = [a for a in model.areas if (a.type or "").lower() != "wall"]
        if slab_areas:
            slab_mesh = build_areas_mesh(slab_areas, node_map, extrude_thickness=True)
            if slab_mesh is not None and slab_mesh.n_cells > 0:
                slab_ids = [a.id for a in slab_areas]
                pos, nrm, _, ranges = _triangulate_polydata_flat(
                    slab_mesh, "area_index", slab_ids, "area"
                )
                _register_mesh("Concrete_Slabs", pos, nrm, None, ranges)

    if include_walls and model.areas:
        wall_areas = [a for a in model.areas if (a.type or "").lower() == "wall"]
        if wall_areas:
            wall_mesh = build_areas_mesh(wall_areas, node_map, extrude_thickness=True)
            if wall_mesh is not None and wall_mesh.n_cells > 0:
                wall_ids = [a.id for a in wall_areas]
                pos, nrm, _, ranges = _triangulate_polydata_flat(
                    wall_mesh, "area_index", wall_ids, "area"
                )
                _register_mesh("Concrete_Walls", pos, nrm, None, ranges)

    if (
        include_dc_colors
        and model.results is not None
        and member_mesh is not None
        and member_mesh.n_cells > 0
    ):
        member_rgb = _dc_values_to_linear_rgb(dc_arr, steel_arr)
        pos, nrm, col, ranges = _triangulate_polydata_flat(
            member_mesh,
            "member_index",
            member_ids,
            "member",
            per_entity_rgb=member_rgb,
        )
        _register_mesh("DC_Heatmap", pos, nrm, col, ranges)

    glb_bytes = _pack_glb(model.meta.project, mesh_payloads)

    if not np.all(np.isfinite(global_min)):
        xmin, xmax, ymin, ymax, zmin, zmax = compute_model_bounds(model)
        bounds_yup = {
            "min": [float(xmin), float(zmin), float(-ymax)],
            "max": [float(xmax), float(zmax), float(-ymin)],
        }
    else:
        bounds_yup = {
            "min": [round(float(v), 4) for v in global_min],
            "max": [round(float(v), 4) for v in global_max],
        }

    stats: dict[str, Any] = {
        "file_size_bytes": len(glb_bytes),
        "mesh_count": len(mesh_payloads),
        "triangle_count": total_triangles,
        "vertex_count": total_vertices,
        "nodes": [name for name, _, _, _ in mesh_payloads],
        "tri_ranges": tri_ranges_by_node,
    }
    context: dict[str, Any] = {
        "node_map": node_map,
        "section_map": section_map,
        "material_map": material_map,
        "dc_arr": dc_arr,
        "steel_arr": steel_arr,
        "bounds_yup": bounds_yup,
    }
    return glb_bytes, stats, context


def export_usm_to_glb(
    model: UsmModel,
    output_path: str | Path,
    *,
    include_slabs: bool = True,
    include_walls: bool = True,
    include_dc_colors: bool = True,
    case_name: str = GOVERNING_CASE_KEY,
    detail_level: str = "auto",
) -> dict[str, Any]:
    """Export a ``UsmModel`` to a glTF 2.0 binary (``.glb``) file and return a summary dict."""
    out_path = Path(output_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    glb_bytes, stats, _ = _build_glb_data(
        model,
        include_slabs=include_slabs,
        include_walls=include_walls,
        include_dc_colors=include_dc_colors,
        case_name=case_name,
        detail_level=detail_level,
    )
    out_path.write_bytes(glb_bytes)

    return {
        "path": str(out_path),
        **stats,
    }


__all__ = [
    "build_walkthrough_payload",
    "export_usm_to_glb",
]
