"""GLB binary reader/inspector, single-mesh GLB packer, and OBJ/STL mesh parsers."""

from __future__ import annotations

import base64
import math
from pathlib import Path
from typing import Any

import numpy as np
import pyvista as pv

from structai.export.glb_io import (
    GLTF_COMPONENT_DTYPES,
    GLTF_MODE_TRIANGLE_FAN,
    GLTF_MODE_TRIANGLE_STRIP,
    GLTF_MODE_TRIANGLES,
    GLTF_TYPE_COUNTS,
    GlbAccessorPacker,
    hex_to_linear_rgba,
    linear_to_srgb_u8,
    pack_glb_bytes,
    parse_glb_chunks,
    usm_to_yup_points,
)


def _resolve_gltf_buffer(
    gltf: dict[str, Any],
    buffer_idx: int,
    bin_chunk: bytes,
) -> bytes:
    buffers = gltf.get("buffers") or []
    if buffer_idx < 0 or buffer_idx >= len(buffers):
        raise ValueError(f"glTF buffer index {buffer_idx} out of range.")
    buf_def = buffers[buffer_idx]
    uri = buf_def.get("uri")
    if uri is None:
        if buffer_idx == 0:
            return bin_chunk
        raise ValueError(f"glTF buffer {buffer_idx} has no uri and is not the primary BIN chunk.")
    if isinstance(uri, str) and uri.startswith("data:"):
        comma = uri.find(",")
        if comma < 0:
            raise ValueError("Malformed data URI in glTF buffer.")
        return base64.b64decode(uri[comma + 1 :])
    raise ValueError(f"External glTF buffer URI '{uri}' is not supported in self-contained GLB.")


def _decode_accessor(
    gltf: dict[str, Any],
    accessor_idx: int,
    bin_chunk: bytes,
) -> np.ndarray:
    accessors = gltf.get("accessors") or []
    if accessor_idx < 0 or accessor_idx >= len(accessors):
        raise ValueError(f"glTF accessor index {accessor_idx} out of range.")
    acc = accessors[accessor_idx]

    comp_type = int(acc["componentType"])
    if comp_type not in GLTF_COMPONENT_DTYPES:
        raise ValueError(f"Unsupported glTF componentType: {comp_type}.")
    dtype = GLTF_COMPONENT_DTYPES[comp_type]

    acc_type = str(acc["type"])
    if acc_type not in GLTF_TYPE_COUNTS:
        raise ValueError(f"Unsupported glTF accessor type: {acc_type}.")
    num_comp = GLTF_TYPE_COUNTS[acc_type]
    count = int(acc.get("count", 0))

    shape = (count,) if num_comp == 1 else (count, num_comp)
    if count == 0:
        return np.empty(shape, dtype=dtype)

    if "bufferView" not in acc:
        return np.zeros(shape, dtype=dtype)

    buffer_views = gltf.get("bufferViews") or []
    bv_idx = int(acc["bufferView"])
    if bv_idx < 0 or bv_idx >= len(buffer_views):
        raise ValueError(f"glTF bufferView index {bv_idx} out of range.")
    bv = buffer_views[bv_idx]

    buf_bytes = _resolve_gltf_buffer(gltf, int(bv.get("buffer", 0)), bin_chunk)
    byte_offset = int(bv.get("byteOffset", 0)) + int(acc.get("byteOffset", 0))
    elem_bytes = dtype.itemsize * num_comp
    byte_stride = int(bv.get("byteStride") or elem_bytes)

    if byte_stride < elem_bytes:
        raise ValueError(f"Invalid glTF byteStride {byte_stride} < element size {elem_bytes}.")

    needed_end = byte_offset + (count - 1) * byte_stride + elem_bytes
    if byte_offset < 0 or needed_end > len(buf_bytes):
        raise ValueError(
            f"glTF accessor {accessor_idx} reads [{byte_offset}, {needed_end}] "
            f"beyond buffer length {len(buf_bytes)}."
        )

    if byte_stride == elem_bytes:
        arr = np.frombuffer(buf_bytes, dtype=dtype, count=count * num_comp, offset=byte_offset)
        return arr.reshape(shape).copy()

    raw_slice = np.frombuffer(
        buf_bytes,
        dtype=np.uint8,
        count=(count - 1) * byte_stride + elem_bytes,
        offset=byte_offset,
    )
    strided = np.lib.stride_tricks.as_strided(
        raw_slice,
        shape=(count, elem_bytes),
        strides=(byte_stride, 1),
    )
    packed = np.ascontiguousarray(strided).view(dtype)
    return packed.reshape(shape)


def _node_local_matrix(node: dict[str, Any]) -> np.ndarray:
    """Compute a glTF node's 4x4 local transform matrix."""
    if "matrix" in node:
        mat = np.asarray(node["matrix"], dtype=np.float64)
        if mat.size == 16:
            return mat.reshape((4, 4), order="F")

    t_mat = np.eye(4, dtype=np.float64)
    if "translation" in node:
        tx, ty, tz = node["translation"]
        t_mat[0, 3] = float(tx)
        t_mat[1, 3] = float(ty)
        t_mat[2, 3] = float(tz)

    r_mat = np.eye(4, dtype=np.float64)
    if "rotation" in node:
        qx, qy, qz, qw = [float(v) for v in node["rotation"]]
        norm = math.sqrt(qx * qx + qy * qy + qz * qz + qw * qw)
        if norm > 1e-12:
            qx, qy, qz, qw = qx / norm, qy / norm, qz / norm, qw / norm
        r_mat[:3, :3] = np.array(
            [
                [1.0 - 2.0 * (qy * qy + qz * qz), 2.0 * (qx * qy - qz * qw), 2.0 * (qx * qz + qy * qw)],
                [2.0 * (qx * qy + qz * qw), 1.0 - 2.0 * (qx * qx + qz * qz), 2.0 * (qy * qz - qx * qw)],
                [2.0 * (qx * qz - qy * qw), 2.0 * (qy * qz + qx * qw), 1.0 - 2.0 * (qx * qx + qy * qy)],
            ],
            dtype=np.float64,
        )

    s_mat = np.eye(4, dtype=np.float64)
    if "scale" in node:
        sx, sy, sz = node["scale"]
        s_mat[0, 0] = float(sx)
        s_mat[1, 1] = float(sy)
        s_mat[2, 2] = float(sz)

    return t_mat @ r_mat @ s_mat


def _primitive_to_triangles(
    gltf: dict[str, Any],
    prim: dict[str, Any],
    bin_chunk: bytes,
    world_matrix: np.ndarray,
) -> tuple[np.ndarray, np.ndarray] | None:
    mode = int(prim.get("mode", GLTF_MODE_TRIANGLES))
    if mode not in (GLTF_MODE_TRIANGLES, GLTF_MODE_TRIANGLE_STRIP, GLTF_MODE_TRIANGLE_FAN):
        return None

    attrs = prim.get("attributes") or {}
    if "POSITION" not in attrs:
        return None

    pos = _decode_accessor(gltf, int(attrs["POSITION"]), bin_chunk).astype(np.float64)
    if pos.ndim != 2 or pos.shape[1] != 3 or pos.shape[0] == 0:
        return None

    rot_scale = world_matrix[:3, :3]
    trans = world_matrix[:3, 3]
    verts_world = (pos @ rot_scale.T + trans).astype(np.float32)

    if "indices" in prim:
        idx = _decode_accessor(gltf, int(prim["indices"]), bin_chunk).astype(np.int32).reshape(-1)
    else:
        idx = np.arange(verts_world.shape[0], dtype=np.int32)

    if mode == GLTF_MODE_TRIANGLES:
        n_tris = len(idx) // 3
        if n_tris == 0:
            return None
        tris = idx[: n_tris * 3].reshape(n_tris, 3)
    elif mode == GLTF_MODE_TRIANGLE_STRIP:
        if len(idx) < 3:
            return None
        n_tris = len(idx) - 2
        tris = np.empty((n_tris, 3), dtype=np.int32)
        tris[0::2, 0] = idx[0 : n_tris : 2]
        tris[0::2, 1] = idx[1 : n_tris + 1 : 2]
        tris[0::2, 2] = idx[2 : n_tris + 2 : 2]
        if n_tris > 1:
            tris[1::2, 0] = idx[2 : n_tris + 1 : 2]
            tris[1::2, 1] = idx[1 : n_tris : 2]
            tris[1::2, 2] = idx[3 : n_tris + 2 : 2]
    else:  # TRIANGLE_FAN
        if len(idx) < 3:
            return None
        n_tris = len(idx) - 2
        tris = np.column_stack((np.full(n_tris, idx[0], dtype=np.int32), idx[1:-1], idx[2:]))

    if float(np.linalg.det(rot_scale)) < 0.0:
        tris = tris[:, [0, 2, 1]]

    return verts_world, np.ascontiguousarray(tris, dtype=np.int32)


def _decode_color0_linear_rgba(
    gltf: dict[str, Any],
    acc_idx: int,
    bin_chunk: bytes,
    vert_count: int,
) -> np.ndarray | None:
    """Decode a glTF COLOR_0 accessor (VEC3/VEC4, FLOAT/UBYTE/USHORT) into linear float32 RGBA."""
    accessors = gltf.get("accessors") or []
    if acc_idx < 0 or acc_idx >= len(accessors):
        return None
    acc = accessors[acc_idx]
    comp_type = int(acc.get("componentType", 0))
    raw = _decode_accessor(gltf, acc_idx, bin_chunk).astype(np.float64)
    if raw.ndim != 2 or raw.shape[0] != vert_count or raw.shape[1] not in (3, 4):
        return None

    if comp_type == 5121:  # UNSIGNED_BYTE normalized
        raw = raw / 255.0
    elif comp_type == 5123:  # UNSIGNED_SHORT normalized
        raw = raw / 65535.0
    elif comp_type in (5120, 5122):  # signed byte/short fallback
        denom = 127.0 if comp_type == 5120 else 32767.0
        raw = np.maximum(raw / denom, 0.0)

    if raw.shape[1] == 3:
        rgba = np.ones((vert_count, 4), dtype=np.float32)
        rgba[:, :3] = np.clip(raw, 0.0, 1.0).astype(np.float32)
        return rgba
    return np.clip(raw, 0.0, 1.0).astype(np.float32)


def _primitive_base_color_linear(gltf: dict[str, Any], prim: dict[str, Any]) -> np.ndarray:
    """Read a primitive material's PBR ``baseColorFactor`` in linear RGBA [0, 1]."""
    mat_idx = prim.get("material")
    materials = gltf.get("materials") or []
    if isinstance(mat_idx, int) and 0 <= mat_idx < len(materials):
        mat = materials[mat_idx]
        if isinstance(mat, dict):
            pbr = mat.get("pbrMetallicRoughness") or {}
            factor = pbr.get("baseColorFactor")
            if isinstance(factor, list) and len(factor) >= 4:
                try:
                    return np.clip(
                        np.asarray([float(v) for v in factor[:4]], dtype=np.float64),
                        0.0,
                        1.0,
                    )
                except (TypeError, ValueError):
                    pass
    return np.array([1.0, 1.0, 1.0, 1.0], dtype=np.float64)


def _extract_triangles_from_parsed_glb(
    gltf: dict[str, Any],
    bin_chunk: bytes,
    *,
    with_colors: bool = False,
) -> tuple[np.ndarray, np.ndarray, np.ndarray | None]:
    meshes = gltf.get("meshes") or []
    nodes = gltf.get("nodes") or []
    scenes = gltf.get("scenes") or []

    vert_chunks: list[np.ndarray] = []
    tri_chunks: list[np.ndarray] = []
    color_chunks: list[np.ndarray] = []
    vert_offset = 0

    def _emit_mesh(mesh_idx: int, world_mat: np.ndarray) -> None:
        nonlocal vert_offset
        if mesh_idx < 0 or mesh_idx >= len(meshes):
            return
        mesh = meshes[mesh_idx]
        for prim in mesh.get("primitives") or []:
            res = _primitive_to_triangles(gltf, prim, bin_chunk, world_mat)
            if res is None:
                continue
            v_arr, t_arr = res
            n_tris = int(t_arr.shape[0])
            vert_chunks.append(v_arr)
            tri_chunks.append(t_arr + vert_offset)

            if with_colors:
                base_lin = _primitive_base_color_linear(gltf, prim)
                attrs = prim.get("attributes") or {}
                vcol_rgba = None
                if "COLOR_0" in attrs:
                    vcol_rgba = _decode_color0_linear_rgba(
                        gltf,
                        int(attrs["COLOR_0"]),
                        bin_chunk,
                        int(v_arr.shape[0]),
                    )
                if vcol_rgba is not None:
                    tri_lin = vcol_rgba[t_arr].mean(axis=1).astype(np.float64) * base_lin[None, :]
                    face_rgba = np.empty((n_tris, 4), dtype=np.uint8)
                    face_rgba[:, :3] = linear_to_srgb_u8(tri_lin[:, :3])
                    face_rgba[:, 3] = np.clip(np.round(tri_lin[:, 3] * 255.0), 0.0, 255.0).astype(
                        np.uint8
                    )
                else:
                    srgb_rgb = linear_to_srgb_u8(base_lin[:3])
                    alpha_u8 = int(np.clip(round(float(base_lin[3]) * 255.0), 0, 255))
                    one_rgba = np.array(
                        [int(srgb_rgb[0]), int(srgb_rgb[1]), int(srgb_rgb[2]), alpha_u8],
                        dtype=np.uint8,
                    )
                    face_rgba = np.broadcast_to(one_rgba, (n_tris, 4)).copy()
                color_chunks.append(face_rgba)

            vert_offset += int(v_arr.shape[0])

    def _visit_node(node_idx: int, parent_mat: np.ndarray, stack: set[int]) -> None:
        if node_idx in stack or node_idx < 0 or node_idx >= len(nodes):
            return
        stack.add(node_idx)
        try:
            node = nodes[node_idx]
            world_mat = parent_mat @ _node_local_matrix(node)
            if "mesh" in node:
                _emit_mesh(int(node["mesh"]), world_mat)
            for child_idx in node.get("children") or []:
                _visit_node(int(child_idx), world_mat, stack)
        finally:
            stack.remove(node_idx)

    identity = np.eye(4, dtype=np.float64)
    if nodes:
        root_nodes: list[int] = []
        if scenes:
            scene_idx = int(gltf.get("scene", 0))
            if 0 <= scene_idx < len(scenes):
                root_nodes = [int(i) for i in (scenes[scene_idx].get("nodes") or [])]
        if not root_nodes:
            child_set: set[int] = set()
            for nd in nodes:
                for ch in nd.get("children") or []:
                    child_set.add(int(ch))
            root_nodes = [i for i in range(len(nodes)) if i not in child_set]
        for r_idx in root_nodes:
            _visit_node(r_idx, identity, set())
    else:
        for m_idx in range(len(meshes)):
            _emit_mesh(m_idx, identity)

    if not vert_chunks:
        empty_c = np.empty((0, 4), dtype=np.uint8) if with_colors else None
        return (
            np.empty((0, 3), dtype=np.float32),
            np.empty((0, 3), dtype=np.int32),
            empty_c,
        )

    all_verts = np.ascontiguousarray(np.vstack(vert_chunks), dtype=np.float32)
    all_tris = np.ascontiguousarray(np.vstack(tri_chunks), dtype=np.int32)
    all_colors = np.ascontiguousarray(np.vstack(color_chunks), dtype=np.uint8) if with_colors else None
    return all_verts, all_tris, all_colors


def read_glb_triangles_yup(glb_path: str | Path) -> tuple[np.ndarray, np.ndarray]:
    """Read a ``.glb`` file into transformed Y-up ``(vertices (N,3) float32, triangles (M,3) int32)``."""
    path = Path(glb_path)
    if not path.is_file():
        raise FileNotFoundError(f"GLB file not found: '{path}'.")
    gltf, bin_chunk = parse_glb_chunks(path.read_bytes())
    verts, tris, _ = _extract_triangles_from_parsed_glb(gltf, bin_chunk, with_colors=False)
    return verts, tris


def read_glb_triangles_and_colors_yup(
    glb_path: str | Path,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Read a ``.glb`` into Y-up vertices, triangles, and per-face sRGB ``uint8`` RGBA."""
    path = Path(glb_path)
    if not path.is_file():
        raise FileNotFoundError(f"GLB file not found: '{path}'.")
    gltf, bin_chunk = parse_glb_chunks(path.read_bytes())
    verts, tris, colors = _extract_triangles_from_parsed_glb(gltf, bin_chunk, with_colors=True)
    assert colors is not None
    return verts, tris, colors


def inspect_glb_metadata(glb_path: str | Path) -> dict[str, Any]:
    """Inspect a glTF 2.0 binary ``.glb`` and return counts, Y-up/USM Z-up bounds, and node names."""
    path = Path(glb_path)
    if not path.is_file():
        raise FileNotFoundError(f"GLB file not found: '{path}'.")

    raw = path.read_bytes()
    gltf, bin_chunk = parse_glb_chunks(raw)
    verts_yup, tris, _ = _extract_triangles_from_parsed_glb(gltf, bin_chunk, with_colors=False)

    nodes = gltf.get("nodes") or []
    node_names = [str(nd.get("name") or f"Node_{idx}") for idx, nd in enumerate(nodes)]

    if verts_yup.shape[0] > 0:
        mn = np.min(verts_yup, axis=0)
        mx = np.max(verts_yup, axis=0)
        bounds_yup = {
            "min": [round(float(v), 4) for v in mn],
            "max": [round(float(v), 4) for v in mx],
        }
        # glTF Y-up -> USM Z-up: x_usm = x_yup, y_usm = -z_yup, z_usm = y_yup
        bounds_usm = [
            round(float(mn[0]), 4),
            round(float(-mx[2]), 4),
            round(float(mn[1]), 4),
            round(float(mx[0]), 4),
            round(float(-mn[2]), 4),
            round(float(mx[1]), 4),
        ]
    else:
        bounds_yup = {"min": [0.0, 0.0, 0.0], "max": [0.0, 0.0, 0.0]}
        bounds_usm = [0.0, 0.0, 0.0, 0.0, 0.0, 0.0]

    return {
        "file_size_bytes": len(raw),
        "mesh_count": len(gltf.get("meshes") or []),
        "triangle_count": int(tris.shape[0]),
        "vertex_count": int(verts_yup.shape[0]),
        "bounds_yup": bounds_yup,
        "bounds_usm": bounds_usm,
        "node_names": node_names,
    }


def pack_single_mesh_glb(
    node_name: str,
    positions_yup: np.ndarray,
    normals_yup: np.ndarray,
    *,
    color_hex: str = "#cbd5e1",
    opacity: float = 1.0,
) -> bytes:
    """Pack flat-shaded Y-up vertex arrays into a glTF 2.0 binary ``.glb``."""
    pos_c = np.ascontiguousarray(positions_yup, dtype="<f4")
    nrm_c = np.ascontiguousarray(normals_yup, dtype="<f4")

    packer = GlbAccessorPacker()
    nodes: list[dict[str, Any]] = []
    meshes: list[dict[str, Any]] = []
    materials: list[dict[str, Any]] = []

    if pos_c.shape[0] > 0:
        pos_acc = packer.append_vec3_float(pos_c)
        nrm_acc = packer.append_vec3_float(nrm_c)

        clamped_opacity = min(max(float(opacity), 0.05), 1.0)
        mat_entry: dict[str, Any] = {
            "name": f"{node_name}_Mat",
            "pbrMetallicRoughness": {
                "baseColorFactor": hex_to_linear_rgba(color_hex, clamped_opacity),
                "metallicFactor": 0.05,
                "roughnessFactor": 0.75,
            },
            "doubleSided": True,
        }
        if clamped_opacity < 0.99:
            mat_entry["alphaMode"] = "BLEND"
        materials.append(mat_entry)

        meshes.append(
            {
                "name": node_name,
                "primitives": [
                    {
                        "attributes": {"POSITION": pos_acc, "NORMAL": nrm_acc},
                        "material": 0,
                        "mode": GLTF_MODE_TRIANGLES,
                    }
                ],
            }
        )
        nodes.append({"name": node_name, "mesh": 0})

    bin_bytes = packer.finish_bin()
    gltf: dict[str, Any] = {
        "asset": {
            "version": "2.0",
            "generator": "StructAI-Hub Scene Asset Converter",
        },
        "scene": 0,
        "scenes": [{"name": node_name, "nodes": list(range(len(nodes)))}],
    }
    if nodes:
        gltf["nodes"] = nodes
        gltf["meshes"] = meshes
        gltf["materials"] = materials
        gltf["accessors"] = packer.accessors
        gltf["bufferViews"] = packer.buffer_views
        gltf["buffers"] = [{"byteLength": len(bin_bytes)}]

    return pack_glb_bytes(gltf, bin_bytes)


def _parse_obj_fallback(obj_path: Path) -> tuple[np.ndarray, np.ndarray]:
    """Pure-Python fallback parser for Wavefront ``.obj`` vertex/face geometry."""
    verts: list[tuple[float, float, float]] = []
    tris: list[tuple[int, int, int]] = []

    with obj_path.open("r", encoding="utf-8", errors="replace") as fh:
        for raw_line in fh:
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split()
            head = parts[0]
            if head == "v" and len(parts) >= 4:
                verts.append((float(parts[1]), float(parts[2]), float(parts[3])))
            elif head == "f" and len(parts) >= 4:
                n_v = len(verts)
                face_indices: list[int] = []
                for token in parts[1:]:
                    v_tok = token.split("/")[0]
                    if not v_tok:
                        continue
                    idx = int(v_tok)
                    idx = idx - 1 if idx > 0 else n_v + idx
                    if 0 <= idx < n_v:
                        face_indices.append(idx)
                for k in range(1, len(face_indices) - 1):
                    tris.append((face_indices[0], face_indices[k], face_indices[k + 1]))

    if not verts or not tris:
        return np.empty((0, 3), dtype=np.float64), np.empty((0, 3), dtype=np.int64)
    return np.asarray(verts, dtype=np.float64), np.asarray(tris, dtype=np.int64)


def read_mesh_triangles_via_pyvista(mesh_path: Path) -> tuple[np.ndarray, np.ndarray]:
    """Load an ``.obj`` or ``.stl`` file into ``(points (N,3) float64, triangles (M,3) int64)``."""
    try:
        loaded = pv.read(str(mesh_path))
        if isinstance(loaded, pv.MultiBlock):
            combined = loaded.combine()
            poly = combined.extract_surface() if not isinstance(combined, pv.PolyData) else combined
        elif isinstance(loaded, pv.PolyData):
            poly = loaded
        else:
            poly = loaded.extract_surface()

        tri_poly = poly.triangulate()
        n_cells = int(tri_poly.n_cells)
        polys = tri_poly.GetPolys()
        if n_cells > 0 and polys is not None and polys.GetNumberOfCells() > 0:
            offs = np.asarray(polys.GetOffsetsArray(), dtype=np.int64)
            conn = np.asarray(polys.GetConnectivityArray(), dtype=np.int64)
            sizes = np.diff(offs)
            tri_cells = np.flatnonzero(sizes == 3)
            if len(tri_cells) > 0:
                if len(tri_cells) == len(sizes):
                    tris = conn.reshape(-1, 3)
                else:
                    starts = offs[:-1][tri_cells]
                    tris = np.column_stack((conn[starts], conn[starts + 1], conn[starts + 2]))
                pts = np.asarray(tri_poly.points, dtype=np.float64)
                return pts, np.ascontiguousarray(tris, dtype=np.int64)
    except Exception:
        if mesh_path.suffix.lower() != ".obj":
            raise

    if mesh_path.suffix.lower() == ".obj":
        return _parse_obj_fallback(mesh_path)
    return np.empty((0, 3), dtype=np.float64), np.empty((0, 3), dtype=np.int64)


def mesh_to_flat_yup_arrays(
    points: np.ndarray,
    tris: np.ndarray,
    *,
    z_up: bool = True,
) -> tuple[np.ndarray, np.ndarray]:
    """Convert indexed mesh triangles to flat-shaded Y-up ``(positions, normals)`` float32 arrays."""
    if len(points) == 0 or len(tris) == 0:
        empty = np.empty((0, 3), dtype=np.float32)
        return empty, empty

    if z_up:
        pts_yup = usm_to_yup_points(points, dtype=np.float64)
    else:
        pts_yup = np.asarray(points, dtype=np.float64)

    tri_verts = pts_yup[tris]  # (M, 3, 3)
    v0 = tri_verts[:, 0, :]
    v1 = tri_verts[:, 1, :]
    v2 = tri_verts[:, 2, :]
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
    return positions, normals


__all__ = [
    "inspect_glb_metadata",
    "mesh_to_flat_yup_arrays",
    "pack_single_mesh_glb",
    "read_glb_triangles_and_colors_yup",
    "read_glb_triangles_yup",
    "read_mesh_triangles_via_pyvista",
]
