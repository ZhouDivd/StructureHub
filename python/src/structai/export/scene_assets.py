"""Universal scene-asset (.3dm/.glb/.obj/.stl) converter, USM importer, and physics extractor."""

from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import numpy as np

from structai.export.glb_io import parse_glb_chunks
from structai.export.scene_mesh_io import (
    inspect_glb_metadata,
    mesh_to_flat_yup_arrays,
    pack_single_mesh_glb,
    read_glb_triangles_and_colors_yup,
    read_glb_triangles_yup,
    read_mesh_triangles_via_pyvista,
)
from structai.usm.schema import SceneAsset, UsmModel

_REPO_ROOT = Path(__file__).resolve().parents[4]
_REL_CAD_EXE_CANDIDATES = (
    Path("dotnet") / "StructAI.Cad" / "bin" / "Release" / "net8.0-windows" / "structai-cad.exe",
    Path("dotnet") / "StructAI.Cad" / "bin" / "Debug" / "net8.0-windows" / "structai-cad.exe",
)

_SOURCE_FORMAT_BY_EXT: dict[str, str] = {
    ".3dm": "3dm",
    ".glb": "glb",
    ".gltf": "gltf",
    ".obj": "obj",
    ".stl": "stl",
}


def resolve_scene_asset_path(
    asset_path: str | Path,
    base_dir: Path | None = None,
) -> Path:
    """Resolve a scene asset path directly if absolute, or relative to ``base_dir`` (or cwd)."""
    p = Path(asset_path)
    if p.is_absolute():
        return p
    root = Path(base_dir) if base_dir is not None else Path.cwd()
    return (root / p).resolve()


def find_structai_cad_exe() -> Path | None:
    """Locate ``structai-cad.exe`` in repo build outputs or on ``PATH``."""
    for rel in _REL_CAD_EXE_CANDIDATES:
        candidate = _REPO_ROOT / rel
        if candidate.is_file():
            return candidate
    for name in ("structai-cad", "structai-cad.exe"):
        found = shutil.which(name)
        if found:
            return Path(found)
    return None


def convert_scene_file_to_glb(
    input_path: str | Path,
    output_glb_path: str | Path,
    *,
    z_up: bool = True,
    color_hex: str = "#cbd5e1",
    opacity: float = 1.0,
    cad_exe: str | Path | None = None,
) -> dict[str, Any]:
    """Convert a ``.glb``, ``.obj``, ``.stl``, or ``.3dm`` scene asset into a companion ``.glb``."""
    src = Path(input_path)
    if not src.is_file():
        raise FileNotFoundError(f"Scene asset input file not found: '{src}'.")

    dst = Path(output_glb_path)
    dst.parent.mkdir(parents=True, exist_ok=True)
    ext = src.suffix.lower()

    if ext == ".glb":
        parse_glb_chunks(src.read_bytes())
        if src.resolve() != dst.resolve():
            shutil.copy2(src, dst)
        return inspect_glb_metadata(dst)

    if ext in (".obj", ".stl"):
        pts, tris = read_mesh_triangles_via_pyvista(src)
        positions, normals = mesh_to_flat_yup_arrays(pts, tris, z_up=z_up)
        node_name = src.stem or "SceneAsset"
        glb_bytes = pack_single_mesh_glb(
            node_name,
            positions,
            normals,
            color_hex=color_hex,
            opacity=opacity,
        )
        dst.write_bytes(glb_bytes)
        return inspect_glb_metadata(dst)

    if ext == ".3dm":
        if cad_exe is not None:
            exe_path = Path(cad_exe)
            if not exe_path.is_file():
                raise RuntimeError(f"structai-cad.exe not found at '{exe_path}'.")
        else:
            exe_path = find_structai_cad_exe()
            if exe_path is None:
                raise RuntimeError(
                    "structai-cad.exe not found under dotnet/StructAI.Cad/bin/ or PATH. "
                    "Build dotnet/StructAI.Cad first to import .3dm scene assets."
                )

        tmp_report_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", suffix=".json", encoding="utf-8", delete=False
            ) as fh:
                tmp_report_path = Path(fh.name)

            proc = subprocess.run(
                [
                    str(exe_path),
                    "extract-3dm",
                    "--in",
                    str(src.resolve()),
                    "--out",
                    str(dst.resolve()),
                    "--json",
                    str(tmp_report_path),
                ],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
            if proc.returncode != 0:
                msg = (proc.stderr or proc.stdout or f"exit code {proc.returncode}").strip()
                raise RuntimeError(
                    f"structai-cad extract-3dm failed (exit {proc.returncode}): {msg}"
                )

            report: dict[str, Any] = {}
            if tmp_report_path.is_file() and tmp_report_path.stat().st_size > 0:
                report = json.loads(tmp_report_path.read_text(encoding="utf-8"))
            elif proc.stdout and proc.stdout.strip():
                report = json.loads(proc.stdout)

            if dst.is_file() and dst.stat().st_size >= 20:
                glb_meta = inspect_glb_metadata(dst)
                for key, val in glb_meta.items():
                    report.setdefault(key, val)
            return report
        finally:
            if tmp_report_path is not None:
                tmp_report_path.unlink(missing_ok=True)

    raise ValueError(
        f"Unsupported scene asset format '{ext}' for '{src}'. "
        "Supported formats: .3dm, .glb, .obj, .stl."
    )


def _next_scene_asset_id(model: UsmModel) -> str:
    existing = {a.id for a in model.scene_assets}
    idx = 1
    while f"SA{idx}" in existing:
        idx += 1
    return f"SA{idx}"


def _sanitize_stem(stem: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", stem).strip("_")
    return cleaned or "asset"


def import_scene_asset_to_usm(
    model: UsmModel,
    input_path: str | Path,
    *,
    assets_dir: str | Path,
    base_dir: str | Path | None = None,
    name: str | None = None,
    category: str = "facade",
    collision: str = "none",
    offset_xyz: tuple[float, float, float] = (0.0, 0.0, 0.0),
    rotation_z_deg: float = 0.0,
    scale: float = 1.0,
    opacity: float = 1.0,
    z_up: bool = True,
    cad_exe: str | Path | None = None,
) -> tuple[SceneAsset, dict[str, Any]]:
    """Convert/copy an architectural mesh into ``assets_dir`` and register a ``SceneAsset`` on ``model``."""
    src = Path(input_path)
    asset_id = _next_scene_asset_id(model)
    safe_stem = _sanitize_stem(src.stem)

    assets_root = Path(assets_dir)
    assets_root.mkdir(parents=True, exist_ok=True)
    out_glb = assets_root / f"{asset_id}_{safe_stem}.glb"

    report = convert_scene_file_to_glb(
        src,
        out_glb,
        z_up=z_up,
        opacity=opacity,
        cad_exe=cad_exe,
    )

    out_resolved = out_glb.resolve()
    stored_path = str(out_resolved)
    if base_dir is not None:
        try:
            rel = out_resolved.relative_to(Path(base_dir).resolve())
            stored_path = rel.as_posix()
        except ValueError:
            stored_path = str(out_resolved)

    source_format = _SOURCE_FORMAT_BY_EXT.get(src.suffix.lower(), "other")
    raw_bounds = report.get("bounds_usm")
    bounds_m: list[float] | None = None
    if isinstance(raw_bounds, (list, tuple)) and len(raw_bounds) == 6:
        bounds_m = [round(float(v), 4) for v in raw_bounds]

    asset = SceneAsset(
        id=asset_id,
        name=name if name is not None else (src.stem or asset_id),
        source_format=source_format,  # type: ignore[arg-type]
        asset_path=stored_path,
        category=category,  # type: ignore[arg-type]
        offset_xyz=(float(offset_xyz[0]), float(offset_xyz[1]), float(offset_xyz[2])),
        rotation_z_deg=float(rotation_z_deg),
        scale=float(scale),
        opacity=float(opacity),
        visible=True,
        collision=collision,  # type: ignore[arg-type]
        triangle_count=int(report.get("triangle_count", 0)),
        bounds_m=bounds_m,
    )
    model.scene_assets.append(asset)
    return asset, report


def _apply_asset_transform_yup(
    verts_yup: np.ndarray,
    asset: SceneAsset,
) -> np.ndarray:
    """Apply ``scale``, CCW ``rotation_z_deg`` around USM +Z (= glTF +Y), and USM ``offset_xyz``."""
    pts = np.asarray(verts_yup, dtype=np.float64) * float(asset.scale)
    angle_rad = math.radians(float(asset.rotation_z_deg))
    if abs(angle_rad) > 1e-12:
        c = math.cos(angle_rad)
        s = math.sin(angle_rad)
        x = pts[:, 0] * c + pts[:, 2] * s
        z = -pts[:, 0] * s + pts[:, 2] * c
        pts = np.column_stack((x, pts[:, 1], z))
    ox, oy, oz = asset.offset_xyz
    pts[:, 0] += float(ox)
    pts[:, 1] += float(oz)
    pts[:, 2] += float(-oy)
    return pts


def _bucket_solid_colliders_yup(
    tri_verts: np.ndarray,
    max_colliders: int,
) -> list[list[float]]:
    """Cluster triangles spatially into ``[x0, x1, y0, y1, z0, z1]`` glTF Y-up AABBs."""
    if len(tri_verts) == 0 or max_colliders <= 0:
        return []

    centroids = np.mean(tri_verts, axis=1)  # (M, 3)
    tri_min = np.min(tri_verts, axis=1)
    tri_max = np.max(tri_verts, axis=1)

    cell_xz = 2.0
    cell_y = 3.0
    buckets: dict[tuple[int, int, int], list[int]] = {}

    for _ in range(16):
        ix = np.floor(centroids[:, 0] / cell_xz).astype(np.int64)
        iy = np.floor(centroids[:, 1] / cell_y).astype(np.int64)
        iz = np.floor(centroids[:, 2] / cell_xz).astype(np.int64)
        buckets = {}
        for t_idx in range(len(tri_verts)):
            key = (int(ix[t_idx]), int(iy[t_idx]), int(iz[t_idx]))
            buckets.setdefault(key, []).append(t_idx)
        if len(buckets) <= max_colliders:
            break
        cell_xz *= 1.5
        cell_y *= 1.5

    entries: list[tuple[int, list[float]]] = []
    for indices in buckets.values():
        idx_arr = np.asarray(indices, dtype=np.int64)
        mn = np.min(tri_min[idx_arr], axis=0)
        mx = np.max(tri_max[idx_arr], axis=0)
        aabb = [
            round(float(mn[0]), 4),
            round(float(mx[0]), 4),
            round(float(mn[1]), 4),
            round(float(mx[1]), 4),
            round(float(mn[2]), 4),
            round(float(mx[2]), 4),
        ]
        entries.append((len(indices), aabb))

    if len(entries) > max_colliders:
        entries.sort(key=lambda item: item[0], reverse=True)
        entries = entries[:max_colliders]

    return [box for _, box in entries]


def _bucket_walkable_floors_yup(
    tri_verts: np.ndarray,
    max_floors: int,
) -> list[list[float]]:
    """Extract upward-facing triangles (``normal.y >= 0.65``) into ``[x0, x1, z0, z1, y_top]`` patches."""
    if len(tri_verts) == 0 or max_floors <= 0:
        return []

    v0 = tri_verts[:, 0, :]
    v1 = tri_verts[:, 1, :]
    v2 = tri_verts[:, 2, :]
    cross = np.cross(v1 - v0, v2 - v0)
    norms = np.linalg.norm(cross, axis=1)
    valid = norms > 1e-9
    if not np.any(valid):
        return []

    ny = np.zeros(len(tri_verts), dtype=np.float64)
    ny[valid] = cross[valid, 1] / norms[valid]
    walkable_mask = valid & (ny >= 0.65)
    if not np.any(walkable_mask):
        return []

    w_tris = tri_verts[walkable_mask]
    centroids = np.mean(w_tris, axis=1)
    tri_min = np.min(w_tris, axis=1)
    tri_max = np.max(w_tris, axis=1)

    cell_xz = 2.0
    cell_y = 0.25
    buckets: dict[tuple[int, int, int], list[int]] = {}

    for _ in range(16):
        ix = np.floor(centroids[:, 0] / cell_xz).astype(np.int64)
        iy = np.floor(centroids[:, 1] / cell_y).astype(np.int64)
        iz = np.floor(centroids[:, 2] / cell_xz).astype(np.int64)
        buckets = {}
        for t_idx in range(len(w_tris)):
            key = (int(ix[t_idx]), int(iy[t_idx]), int(iz[t_idx]))
            buckets.setdefault(key, []).append(t_idx)
        if len(buckets) <= max_floors:
            break
        cell_xz *= 1.5
        cell_y *= 1.25

    entries: list[tuple[float, list[float]]] = []
    for indices in buckets.values():
        idx_arr = np.asarray(indices, dtype=np.int64)
        mn = np.min(tri_min[idx_arr], axis=0)
        mx = np.max(tri_max[idx_arr], axis=0)
        area_xz = max(float(mx[0] - mn[0]), 0.0) * max(float(mx[2] - mn[2]), 0.0)
        patch = [
            round(float(mn[0]), 4),
            round(float(mx[0]), 4),
            round(float(mn[2]), 4),
            round(float(mx[2]), 4),
            round(float(mx[1]), 4),
        ]
        entries.append((area_xz, patch))

    if len(entries) > max_floors:
        entries.sort(key=lambda item: item[0], reverse=True)
        entries = entries[:max_floors]

    return [patch for _, patch in entries]


def extract_scene_asset_walkthrough_physics(
    asset: SceneAsset,
    *,
    base_dir: Path | None = None,
    max_colliders: int = 256,
    max_floors: int = 512,
) -> tuple[list[list[float]], list[list[float]]]:
    """Extract walkthrough ``(colliders, slab_floors)`` in ``export_glb.py`` glTF Y-up list format.

    Format matches ``export_glb.build_walkthrough_payload`` and ``walkthrough/engine.js``:
    - ``colliders``: ``[x0, x1, y0, y1, z0, z1]``
    - ``slab_floors``: ``[x0, x1, z0, z1, y_top]``
    """
    if not asset.visible or asset.collision == "none":
        return [], []

    glb_path = resolve_scene_asset_path(asset.asset_path, base_dir=base_dir)
    if not glb_path.is_file():
        return [], []

    verts_yup, tris = read_glb_triangles_yup(glb_path)
    if len(verts_yup) == 0 or len(tris) == 0:
        return [], []

    transformed = _apply_asset_transform_yup(verts_yup, asset)
    tri_verts = transformed[tris]  # (M, 3, 3)

    if asset.collision == "solid":
        return _bucket_solid_colliders_yup(tri_verts, max_colliders), []
    if asset.collision == "floor":
        return [], _bucket_walkable_floors_yup(tri_verts, max_floors)
    return [], []


__all__ = [
    "convert_scene_file_to_glb",
    "extract_scene_asset_walkthrough_physics",
    "find_structai_cad_exe",
    "import_scene_asset_to_usm",
    "inspect_glb_metadata",
    "read_glb_triangles_and_colors_yup",
    "read_glb_triangles_yup",
    "resolve_scene_asset_path",
]
