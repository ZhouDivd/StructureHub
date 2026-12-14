"""Procedural multi-material glTF 2.0 binary (.glb) mesh primitives for surrounding scenes."""

from __future__ import annotations

import math
import random
from pathlib import Path
from typing import Any

import numpy as np

from structai.export.env.materials import (
    _CAR_BODY_MATS,
    _CONTEXT_BODY_MATS,
    _MAT_ASPHALT,
    _MAT_GLASS_BAND,
    _MAT_LAMP_GLOW,
    _MAT_LAMP_POLE,
    _MAT_LANE_MARK,
    _MAT_LEAF_GREEN_1,
    _MAT_LEAF_GREEN_2,
    _MAT_LEAF_PINE,
    _MAT_PARAPET,
    _MAT_QUAY_STONE,
    _MAT_SAKURA_1,
    _MAT_SAKURA_2,
    _MAT_TIRE,
    _MAT_TRUNK,
    _MAT_WATER,
    _MAT_WOOD_BENCH,
    MatSpec,
)
from structai.export.glb_io import (
    GLTF_MODE_TRIANGLES,
    GlbAccessorPacker,
    hex_to_linear_rgba,
    pack_glb_bytes,
    usm_to_yup_points,
)


class _SceneMeshBuilder:
    """Multi-material glTF 2.0 binary (.glb) triangle builder operating in USM Z-up meters."""

    def __init__(self, scene_name: str = "SurroundingScene") -> None:
        self.scene_name = scene_name
        self._batches: dict[MatSpec, list[tuple[np.ndarray, np.ndarray, np.ndarray]]] = {}
        self.triangle_count = 0

    def _bucket(self, mat: MatSpec) -> list[tuple[np.ndarray, np.ndarray, np.ndarray]]:
        bucket = self._batches.get(mat)
        if bucket is None:
            bucket = []
            self._batches[mat] = bucket
        return bucket

    def add_triangle_usm(
        self,
        p0: tuple[float, float, float],
        p1: tuple[float, float, float],
        p2: tuple[float, float, float],
        mat: MatSpec,
    ) -> None:
        v0 = np.asarray(p0, dtype=np.float64)
        v1 = np.asarray(p1, dtype=np.float64)
        v2 = np.asarray(p2, dtype=np.float64)
        n = np.cross(v1 - v0, v2 - v0)
        if float(np.dot(n, n)) < 1e-18:
            return
        self._bucket(mat).append((v0, v1, v2))
        self.triangle_count += 1

    def add_quad_usm(
        self,
        p0: tuple[float, float, float],
        p1: tuple[float, float, float],
        p2: tuple[float, float, float],
        p3: tuple[float, float, float],
        mat: MatSpec,
    ) -> None:
        self.add_triangle_usm(p0, p1, p2, mat)
        self.add_triangle_usm(p0, p2, p3, mat)

    def add_box(
        self,
        x0: float,
        x1: float,
        y0: float,
        y1: float,
        z0: float,
        z1: float,
        mat: MatSpec,
        *,
        skip_bottom: bool = False,
        yaw_rad: float = 0.0,
        pivot_xy: tuple[float, float] | None = None,
    ) -> None:
        if x1 <= x0 + 1e-5 or y1 <= y0 + 1e-5 or z1 <= z0 + 1e-5:
            return

        corners = [
            (x0, y0, z0),
            (x1, y0, z0),
            (x1, y1, z0),
            (x0, y1, z0),
            (x0, y0, z1),
            (x1, y0, z1),
            (x1, y1, z1),
            (x0, y1, z1),
        ]
        if abs(yaw_rad) > 1e-8:
            px, py = pivot_xy if pivot_xy is not None else (0.5 * (x0 + x1), 0.5 * (y0 + y1))
            c = math.cos(yaw_rad)
            s = math.sin(yaw_rad)
            corners = [
                (px + (vx - px) * c - (vy - py) * s, py + (vx - px) * s + (vy - py) * c, vz)
                for vx, vy, vz in corners
            ]

        c0, c1, c2, c3, c4, c5, c6, c7 = corners
        self.add_quad_usm(c4, c5, c6, c7, mat)  # +Z top
        if not skip_bottom:
            self.add_quad_usm(c0, c3, c2, c1, mat)  # -Z bottom
        self.add_quad_usm(c0, c1, c5, c4, mat)  # -Y front
        self.add_quad_usm(c2, c3, c7, c6, mat)  # +Y back
        self.add_quad_usm(c0, c4, c7, c3, mat)  # -X left
        self.add_quad_usm(c1, c2, c6, c5, mat)  # +X right

    def add_cylinder(
        self,
        cx: float,
        cy: float,
        z0: float,
        z1: float,
        r_bot: float,
        r_top: float,
        mat: MatSpec,
        *,
        segments: int = 8,
    ) -> None:
        if z1 <= z0 + 1e-5:
            return
        pts_bot: list[tuple[float, float, float]] = []
        pts_top: list[tuple[float, float, float]] = []
        for i in range(segments):
            ang = 2.0 * math.pi * i / segments
            ca, sa = math.cos(ang), math.sin(ang)
            pts_bot.append((cx + r_bot * ca, cy + r_bot * sa, z0))
            pts_top.append((cx + r_top * ca, cy + r_top * sa, z1))

        top_center = (cx, cy, z1)
        for i in range(segments):
            ni = (i + 1) % segments
            self.add_quad_usm(pts_bot[i], pts_bot[ni], pts_top[ni], pts_top[i], mat)
            if r_top > 1e-4:
                self.add_triangle_usm(top_center, pts_top[i], pts_top[ni], mat)

    def add_cone(
        self,
        cx: float,
        cy: float,
        z0: float,
        z1: float,
        radius: float,
        mat: MatSpec,
        *,
        segments: int = 8,
    ) -> None:
        if z1 <= z0 + 1e-5 or radius <= 1e-4:
            return
        ring: list[tuple[float, float, float]] = []
        for i in range(segments):
            ang = 2.0 * math.pi * i / segments
            ring.append((cx + radius * math.cos(ang), cy + radius * math.sin(ang), z0))
        apex = (cx, cy, z1)
        bot_center = (cx, cy, z0)
        for i in range(segments):
            ni = (i + 1) % segments
            self.add_triangle_usm(ring[i], ring[ni], apex, mat)
            self.add_triangle_usm(bot_center, ring[ni], ring[i], mat)

    def add_sphere(
        self,
        cx: float,
        cy: float,
        cz: float,
        rx: float,
        ry: float,
        rz: float,
        mat: MatSpec,
        *,
        lon_seg: int = 9,
        lat_seg: int = 5,
    ) -> None:
        rings: list[list[tuple[float, float, float]]] = []
        for lat in range(1, lat_seg):
            theta = math.pi * lat / lat_seg
            st, ct = math.sin(theta), math.cos(theta)
            ring: list[tuple[float, float, float]] = []
            for lon in range(lon_seg):
                phi = 2.0 * math.pi * lon / lon_seg
                ring.append(
                    (
                        cx + rx * st * math.cos(phi),
                        cy + ry * st * math.sin(phi),
                        cz + rz * ct,
                    )
                )
            rings.append(ring)

        top_pole = (cx, cy, cz + rz)
        bot_pole = (cx, cy, cz - rz)
        for lon in range(lon_seg):
            nlon = (lon + 1) % lon_seg
            self.add_triangle_usm(top_pole, rings[0][lon], rings[0][nlon], mat)
            self.add_triangle_usm(bot_pole, rings[-1][nlon], rings[-1][lon], mat)

        for r_idx in range(len(rings) - 1):
            r_up = rings[r_idx]
            r_dn = rings[r_idx + 1]
            for lon in range(lon_seg):
                nlon = (lon + 1) % lon_seg
                self.add_quad_usm(r_dn[lon], r_dn[nlon], r_up[nlon], r_up[lon], mat)

    def add_tree(
        self,
        cx: float,
        cy: float,
        z0: float,
        *,
        kind: str = "deciduous",
        height_m: float = 6.0,
        rng: random.Random | None = None,
    ) -> None:
        r = rng or random.Random(0)
        h = max(2.8, float(height_m))
        if kind == "pine":
            trunk_h = h * 0.34
            self.add_cylinder(cx, cy, z0, z0 + trunk_h, 0.20, 0.12, _MAT_TRUNK, segments=7)
            for tier, (zf0, zf1, rad) in enumerate(
                (
                    (0.28, 0.62, h * 0.30),
                    (0.48, 0.82, h * 0.24),
                    (0.68, 1.00, h * 0.16),
                )
            ):
                mat = _MAT_LEAF_PINE if tier % 2 == 0 else _MAT_LEAF_GREEN_1
                self.add_cone(cx, cy, z0 + h * zf0, z0 + h * zf1, rad, mat, segments=8)
            return

        primary_mat = _MAT_SAKURA_1 if kind == "sakura" else _MAT_LEAF_GREEN_1
        accent_mat = _MAT_SAKURA_2 if kind == "sakura" else _MAT_LEAF_GREEN_2
        trunk_h = h * 0.45
        self.add_cylinder(cx, cy, z0, z0 + trunk_h, 0.22, 0.14, _MAT_TRUNK, segments=7)

        crown_r = h * (0.34 if kind == "sakura" else 0.31)
        crown_z = z0 + trunk_h + crown_r * 0.52
        self.add_sphere(cx, cy, crown_z, crown_r, crown_r, crown_r * 0.82, primary_mat)
        for _ in range(2):
            dx = r.uniform(-crown_r * 0.42, crown_r * 0.42)
            dy = r.uniform(-crown_r * 0.42, crown_r * 0.42)
            dz = r.uniform(-crown_r * 0.15, crown_r * 0.32)
            sr = crown_r * r.uniform(0.55, 0.72)
            self.add_sphere(cx + dx, cy + dy, crown_z + dz, sr, sr, sr * 0.82, accent_mat)

    def add_streetlamp(
        self,
        cx: float,
        cy: float,
        z0: float,
        *,
        facing_rad: float = 0.0,
        height_m: float = 5.4,
    ) -> None:
        h = max(3.2, float(height_m))
        self.add_cylinder(cx, cy, z0, z0 + 0.35, 0.16, 0.11, _MAT_LAMP_POLE, segments=8)
        self.add_cylinder(cx, cy, z0 + 0.35, z0 + h, 0.075, 0.055, _MAT_LAMP_POLE, segments=8)
        arm_len = 0.95
        ex = cx + math.cos(facing_rad) * arm_len
        ey = cy + math.sin(facing_rad) * arm_len
        mx = 0.5 * (cx + ex)
        my = 0.5 * (cy + ey)
        self.add_box(
            mx - arm_len * 0.5,
            mx + arm_len * 0.5,
            my - 0.04,
            my + 0.04,
            z0 + h - 0.08,
            z0 + h,
            _MAT_LAMP_POLE,
            yaw_rad=facing_rad,
            pivot_xy=(mx, my),
        )
        self.add_box(
            ex - 0.16,
            ex + 0.16,
            ey - 0.10,
            ey + 0.10,
            z0 + h - 0.14,
            z0 + h - 0.04,
            _MAT_LAMP_GLOW,
            yaw_rad=facing_rad,
            pivot_xy=(ex, ey),
        )

    def add_bench(self, cx: float, cy: float, z0: float, *, yaw_rad: float = 0.0) -> None:
        self.add_box(
            cx - 0.85,
            cx + 0.85,
            cy - 0.24,
            cy + 0.24,
            z0 + 0.42,
            z0 + 0.48,
            _MAT_WOOD_BENCH,
            yaw_rad=yaw_rad,
            pivot_xy=(cx, cy),
        )
        self.add_box(
            cx - 0.85,
            cx + 0.85,
            cy + 0.16,
            cy + 0.23,
            z0 + 0.50,
            z0 + 0.82,
            _MAT_WOOD_BENCH,
            yaw_rad=yaw_rad,
            pivot_xy=(cx, cy),
        )
        for lx in (-0.70, 0.70):
            c = math.cos(yaw_rad)
            s = math.sin(yaw_rad)
            px = cx + lx * c
            py = cy + lx * s
            self.add_box(
                px - 0.06,
                px + 0.06,
                py - 0.20,
                py + 0.20,
                z0,
                z0 + 0.42,
                _MAT_LAMP_POLE,
                yaw_rad=yaw_rad,
                pivot_xy=(px, py),
            )

    def add_car(
        self,
        cx: float,
        cy: float,
        z0: float,
        *,
        yaw_rad: float = 0.0,
        body_mat: MatSpec | None = None,
    ) -> None:
        mat = body_mat or _CAR_BODY_MATS[0]
        self.add_box(
            cx - 2.25,
            cx + 2.25,
            cy - 0.92,
            cy + 0.92,
            z0 + 0.24,
            z0 + 0.84,
            mat,
            yaw_rad=yaw_rad,
            pivot_xy=(cx, cy),
        )
        self.add_box(
            cx - 1.15,
            cx + 0.95,
            cy - 0.78,
            cy + 0.78,
            z0 + 0.84,
            z0 + 1.42,
            mat,
            yaw_rad=yaw_rad,
            pivot_xy=(cx, cy),
        )
        self.add_box(
            cx - 1.20,
            cx + 1.00,
            cy - 0.80,
            cy + 0.80,
            z0 + 0.90,
            z0 + 1.32,
            _MAT_GLASS_BAND,
            yaw_rad=yaw_rad,
            pivot_xy=(cx, cy),
        )
        c = math.cos(yaw_rad)
        s = math.sin(yaw_rad)
        for wx_loc in (-1.38, 1.38):
            for wy_loc in (-0.86, 0.86):
                wx = cx + wx_loc * c - wy_loc * s
                wy = cy + wx_loc * s + wy_loc * c
                self.add_box(
                    wx - 0.30,
                    wx + 0.30,
                    wy - 0.12,
                    wy + 0.12,
                    z0,
                    z0 + 0.56,
                    _MAT_TIRE,
                    yaw_rad=yaw_rad,
                    pivot_xy=(wx, wy),
                )

    def add_context_building(
        self,
        x0: float,
        x1: float,
        y0: float,
        y1: float,
        z0: float,
        height_m: float,
        *,
        body_mat: MatSpec | None = None,
    ) -> None:
        h = max(4.0, float(height_m))
        mat = body_mat or _CONTEXT_BODY_MATS[0]
        self.add_box(x0, x1, y0, y1, z0, z0 + h, mat, skip_bottom=True)
        # Parapet crown
        self.add_box(
            x0 - 0.18,
            x1 + 0.18,
            y0 - 0.18,
            y1 + 0.18,
            z0 + h,
            z0 + h + 0.55,
            _MAT_PARAPET,
        )
        # Architectural glass floor bands (slightly proud of facade to prevent Z-fighting)
        story_h = 3.8
        n_bands = max(1, min(8, int(h // story_h)))
        step = h / (n_bands + 0.6)
        for b in range(n_bands):
            bz0 = z0 + (b + 0.65) * step
            bz1 = min(z0 + h - 0.45, bz0 + min(1.5, step * 0.48))
            if bz1 > bz0 + 0.25:
                self.add_box(
                    x0 - 0.04,
                    x1 + 0.04,
                    y0 - 0.04,
                    y1 + 0.04,
                    bz0,
                    bz1,
                    _MAT_GLASS_BAND,
                    skip_bottom=True,
                )

    def add_road_strip(
        self,
        x0: float,
        x1: float,
        y0: float,
        y1: float,
        z0: float,
        *,
        along: str = "x",
        with_markings: bool = True,
    ) -> None:
        self.add_box(x0, x1, y0, y1, z0 - 0.18, z0, _MAT_ASPHALT, skip_bottom=True)
        if not with_markings:
            return
        if along == "x":
            cy = 0.5 * (y0 + y1)
            cur = x0 + 1.5
            while cur + 2.8 < x1 - 1.0:
                self.add_box(
                    cur,
                    cur + 2.8,
                    cy - 0.08,
                    cy + 0.08,
                    z0,
                    z0 + 0.015,
                    _MAT_LANE_MARK,
                    skip_bottom=True,
                )
                cur += 6.0
        else:
            cx = 0.5 * (x0 + x1)
            cur = y0 + 1.5
            while cur + 2.8 < y1 - 1.0:
                self.add_box(
                    cx - 0.08,
                    cx + 0.08,
                    cur,
                    cur + 2.8,
                    z0,
                    z0 + 0.015,
                    _MAT_LANE_MARK,
                    skip_bottom=True,
                )
                cur += 6.0

    def add_water_basin(
        self,
        x0: float,
        x1: float,
        y0: float,
        y1: float,
        z0: float,
    ) -> None:
        # Stone embankment perimeter
        rim = 0.45
        self.add_box(x0, x1, y0, y0 + rim, z0 - 0.2, z0 + 0.18, _MAT_QUAY_STONE, skip_bottom=True)
        self.add_box(x0, x1, y1 - rim, y1, z0 - 0.2, z0 + 0.18, _MAT_QUAY_STONE, skip_bottom=True)
        self.add_box(x0, x0 + rim, y0, y1, z0 - 0.2, z0 + 0.18, _MAT_QUAY_STONE, skip_bottom=True)
        self.add_box(x1 - rim, x1, y0, y1, z0 - 0.2, z0 + 0.18, _MAT_QUAY_STONE, skip_bottom=True)
        self.add_box(
            x0 + rim,
            x1 - rim,
            y0 + rim,
            y1 - rim,
            z0 - 0.35,
            z0 - 0.03,
            _MAT_WATER,
            skip_bottom=True,
        )

    def write_glb(self, output_path: Path) -> dict[str, Any]:
        """Serialize accumulated multi-material triangles to glTF 2.0 binary ``.glb``."""
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        packer = GlbAccessorPacker()
        nodes: list[dict[str, Any]] = []
        meshes: list[dict[str, Any]] = []
        materials: list[dict[str, Any]] = []

        all_mins = [math.inf, math.inf, math.inf]
        all_maxs = [-math.inf, -math.inf, -math.inf]
        total_tris = 0
        total_verts = 0

        for mat_idx, (mat, tri_list) in enumerate(self._batches.items()):
            if not tri_list:
                continue
            mat_name, hex_color, alpha, metallic, roughness, double_sided = mat
            n_t = len(tri_list)
            verts_usm = np.empty((n_t * 3, 3), dtype=np.float64)
            norms_usm = np.empty((n_t * 3, 3), dtype=np.float64)
            for idx, (v0, v1, v2) in enumerate(tri_list):
                base = idx * 3
                verts_usm[base] = v0
                verts_usm[base + 1] = v1
                verts_usm[base + 2] = v2
                nvec = np.cross(v1 - v0, v2 - v0)
                nlen = float(np.linalg.norm(nvec))
                unit_n = nvec / nlen if nlen > 1e-12 else np.array([0.0, 0.0, 1.0])
                norms_usm[base : base + 3] = unit_n

            verts_yup = usm_to_yup_points(verts_usm, dtype=np.float64)
            norms_yup = usm_to_yup_points(norms_usm, dtype=np.float64)

            mn = np.min(verts_yup, axis=0)
            mx = np.max(verts_yup, axis=0)
            for k in range(3):
                all_mins[k] = min(all_mins[k], float(mn[k]))
                all_maxs[k] = max(all_maxs[k], float(mx[k]))

            pos_acc = packer.append_vec3_float(verts_yup)
            nrm_acc = packer.append_vec3_float(norms_yup)

            m_idx = len(materials)
            mat_json: dict[str, Any] = {
                "name": mat_name,
                "pbrMetallicRoughness": {
                    "baseColorFactor": hex_to_linear_rgba(hex_color, float(alpha)),
                    "metallicFactor": float(metallic),
                    "roughnessFactor": float(roughness),
                },
                "doubleSided": bool(double_sided),
            }
            if alpha < 0.99:
                mat_json["alphaMode"] = "BLEND"
            materials.append(mat_json)

            mesh_idx = len(meshes)
            meshes.append(
                {
                    "name": f"{mat_name}_{mat_idx}",
                    "primitives": [
                        {
                            "attributes": {"POSITION": pos_acc, "NORMAL": nrm_acc},
                            "material": m_idx,
                            "mode": GLTF_MODE_TRIANGLES,
                        }
                    ],
                }
            )
            nodes.append({"name": mat_name, "mesh": mesh_idx})
            total_tris += n_t
            total_verts += n_t * 3

        bin_bytes = packer.finish_bin()
        gltf: dict[str, Any] = {
            "asset": {"version": "2.0", "generator": "StructAI-Hub Procedural Scene Generator"},
            "scene": 0,
            "scenes": [{"name": self.scene_name, "nodes": list(range(len(nodes)))}],
        }
        if nodes:
            gltf["nodes"] = nodes
            gltf["meshes"] = meshes
            gltf["materials"] = materials
            gltf["accessors"] = packer.accessors
            gltf["bufferViews"] = packer.buffer_views
            gltf["buffers"] = [{"byteLength": len(bin_bytes)}]

        raw_glb = pack_glb_bytes(gltf, bin_bytes)
        output_path.write_bytes(raw_glb)

        bounds_usm = (
            [
                round(all_mins[0], 4),
                round(-all_maxs[2], 4),
                round(all_mins[1], 4),
                round(all_maxs[0], 4),
                round(-all_mins[2], 4),
                round(all_maxs[1], 4),
            ]
            if total_tris > 0
            else [0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
        )
        return {
            "path": str(output_path),
            "file_size_bytes": len(raw_glb),
            "mesh_count": len(meshes),
            "triangle_count": total_tris,
            "vertex_count": total_verts,
            "bounds_usm": bounds_usm,
        }


__all__ = ["_SceneMeshBuilder"]
