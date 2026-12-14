"""Self-contained HTML walkthrough renderer and offline exporter for USM models."""

from __future__ import annotations

import base64
import inspect
import json
import math
import re
import struct
from pathlib import Path
from typing import Any, Literal

from structai.export.export_glb import build_walkthrough_payload
from structai.usm import UsmModel
from structai.viewer.state import GOVERNING_CASE_KEY

_WALKTHROUGH_DIR = Path(__file__).resolve().parent

_PLACEHOLDER_HUD_CSS = "/*__INLINE_HUD_CSS__*/"
_PLACEHOLDER_CONFIG_JSON = "__WALKTHROUGH_CONFIG_JSON__"
_PLACEHOLDER_THREE_JS = "/*__INLINE_THREE_JS__*/"
_PLACEHOLDER_GLTF_LOADER_JS = "/*__INLINE_GLTF_LOADER_JS__*/"
_PLACEHOLDER_ENGINE_JS = "/*__INLINE_ENGINE_JS__*/"

_EXTERNAL_TAG_REPLACEMENTS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"<style\b[^>]*>\s*/\*__INLINE_HUD_CSS__\*/\s*</style>", re.IGNORECASE),
        '<link rel="stylesheet" href="/hud.css">',
    ),
    (
        re.compile(r"<script\b[^>]*>\s*/\*__INLINE_THREE_JS__\*/\s*</script>", re.IGNORECASE),
        '<script src="/assets/three.min.js"></script>',
    ),
    (
        re.compile(r"<script\b[^>]*>\s*/\*__INLINE_GLTF_LOADER_JS__\*/\s*</script>", re.IGNORECASE),
        '<script src="/assets/GLTFLoader.js"></script>',
    ),
    (
        re.compile(r"<script\b[^>]*>\s*/\*__INLINE_ENGINE_JS__\*/\s*</script>", re.IGNORECASE),
        '<script src="/engine.js"></script>',
    ),
)


def _read_asset_text(base_dir: Path, relative_path: str) -> str:
    """Read a UTF-8 walkthrough asset file or raise a clear ``FileNotFoundError``."""
    asset_path = base_dir / relative_path
    if not asset_path.is_file():
        raise FileNotFoundError(
            f"Missing walkthrough frontend asset '{relative_path}' at: {asset_path}"
        )
    return asset_path.read_text(encoding="utf-8")


def read_walkthrough_bundle(base_dir: Path, kind: Literal["js", "css"]) -> str:
    """Read modular ``js/*.js`` or ``css/*.css`` assets, falling back to monolithic files."""
    if kind == "js":
        subdir = base_dir / "js"
        pattern = "*.js"
        fallback_name = "engine.js"
    elif kind == "css":
        subdir = base_dir / "css"
        pattern = "*.css"
        fallback_name = "hud.css"
    else:
        raise ValueError(f"Unsupported walkthrough bundle kind: {kind!r}")

    if subdir.is_dir():
        part_files = sorted(p for p in subdir.glob(pattern) if p.is_file())
        if part_files:
            return "\n\n".join(p.read_text(encoding="utf-8") for p in part_files)

    return _read_asset_text(base_dir, fallback_name)


def _serialize_inline_json(data: Any) -> str:
    """Serialize JSON safely for embedding inside an HTML ``<script>`` block."""
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return (
        raw.replace("</", r"<\/")
        .replace("<!--", r"\u003c!--")
        .replace("\u2028", r"\u2028")
        .replace("\u2029", r"\u2029")
    )


_GLB_MAGIC = b"glTF"
_GLB_CHUNK_JSON = 0x4E4F534A
_SAFE_ID_RE = re.compile(r"[^A-Za-z0-9._-]+")


def _attr(obj: Any, name: str, default: Any = None) -> Any:
    """Read ``name`` from either an object attribute or a mapping."""
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _sanitize_asset_id(raw_id: Any, index: int) -> str:
    text = str(raw_id or "").strip()
    cleaned = _SAFE_ID_RE.sub("_", text).strip("._-")
    return cleaned or f"asset_{index}"


def _resolve_scene_asset_path(raw_path: Any, base_dir: str | Path | None) -> Path | None:
    if not raw_path:
        return None
    candidate = Path(str(raw_path))
    if candidate.is_absolute():
        return candidate if candidate.is_file() else None
    if base_dir is not None:
        under_base = Path(base_dir) / candidate
        if under_base.is_file():
            return under_base
    if candidate.is_file():
        return candidate
    return None


def _coerce_offset_xyz(raw: Any) -> tuple[float, float, float]:
    if isinstance(raw, (list, tuple)) and len(raw) >= 3:
        try:
            return (float(raw[0]), float(raw[1]), float(raw[2]))
        except (TypeError, ValueError):
            pass
    return (0.0, 0.0, 0.0)


def _transform_usm_bounds_to_yup(
    bounds_m: Any,
    offset_xyz: tuple[float, float, float],
    rotation_z_deg: float,
    scale: float,
) -> list[float] | None:
    """Transform a USM Z-up 6-float AABB into a glTF Y-up ``[x0, x1, y0, y1, z0, z1]`` AABB."""
    if not isinstance(bounds_m, (list, tuple)) or len(bounds_m) != 6:
        return None
    try:
        xmin, ymin, zmin, xmax, ymax, zmax = (float(v) for v in bounds_m)
    except (TypeError, ValueError):
        return None
    if not all(math.isfinite(v) for v in (xmin, ymin, zmin, xmax, ymax, zmax)):
        return None

    ox, oy, oz = offset_xyz
    rad = math.radians(rotation_z_deg)
    cos_r = math.cos(rad)
    sin_r = math.sin(rad)

    xs: list[float] = []
    ys: list[float] = []
    zs: list[float] = []
    for lx in (xmin, xmax):
        sx = lx * scale
        for ly in (ymin, ymax):
            sy = ly * scale
            wx = sx * cos_r - sy * sin_r + ox
            wy = sx * sin_r + sy * cos_r + oy
            for lz in (zmin, zmax):
                wz = lz * scale + oz
                xs.append(wx)
                ys.append(wz)
                zs.append(-wy)

    return [
        round(min(xs), 4),
        round(max(xs), 4),
        round(min(ys), 4),
        round(max(ys), 4),
        round(min(zs), 4),
        round(max(zs), 4),
    ]


def _extract_glb_local_bounds_yup(
    glb_bytes: bytes,
) -> tuple[float, float, float, float, float, float] | None:
    """Read local Y-up POSITION accessor min/max from a binary glTF 2.0 JSON chunk."""
    if len(glb_bytes) < 20 or glb_bytes[:4] != _GLB_MAGIC:
        return None
    try:
        chunk_len, chunk_type = struct.unpack_from("<II", glb_bytes, 12)
        if chunk_type != _GLB_CHUNK_JSON or 20 + chunk_len > len(glb_bytes):
            return None
        gltf_json = json.loads(glb_bytes[20 : 20 + chunk_len].decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError, struct.error):
        return None

    accessors = gltf_json.get("accessors")
    meshes = gltf_json.get("meshes")
    if not isinstance(accessors, list) or not isinstance(meshes, list):
        return None

    pos_indices: set[int] = set()
    for mesh in meshes:
        if not isinstance(mesh, dict):
            continue
        for prim in mesh.get("primitives") or []:
            if not isinstance(prim, dict):
                continue
            attrs = prim.get("attributes")
            if isinstance(attrs, dict) and isinstance(attrs.get("POSITION"), int):
                pos_indices.add(attrs["POSITION"])

    mins_x: list[float] = []
    maxs_x: list[float] = []
    mins_y: list[float] = []
    maxs_y: list[float] = []
    mins_z: list[float] = []
    maxs_z: list[float] = []
    for idx in pos_indices:
        if idx < 0 or idx >= len(accessors):
            continue
        acc = accessors[idx]
        if not isinstance(acc, dict):
            continue
        mn = acc.get("min")
        mx = acc.get("max")
        if (
            isinstance(mn, list)
            and isinstance(mx, list)
            and len(mn) >= 3
            and len(mx) >= 3
        ):
            try:
                mins_x.append(float(mn[0]))
                mins_y.append(float(mn[1]))
                mins_z.append(float(mn[2]))
                maxs_x.append(float(mx[0]))
                maxs_y.append(float(mx[1]))
                maxs_z.append(float(mx[2]))
            except (TypeError, ValueError):
                continue

    if not mins_x:
        return None
    return (
        min(mins_x),
        max(maxs_x),
        min(mins_y),
        max(maxs_y),
        min(mins_z),
        max(maxs_z),
    )


def _transform_local_yup_bounds(
    local_bounds: tuple[float, float, float, float, float, float],
    offset_xyz: tuple[float, float, float],
    rotation_z_deg: float,
    scale: float,
) -> list[float]:
    """Transform a local glTF Y-up AABB by ``(scale, rotation_z_deg, offset_xyz)``."""
    lx0, lx1, ly0, ly1, lz0, lz1 = local_bounds
    ox, oy, oz = offset_xyz
    rad = math.radians(rotation_z_deg)
    cos_r = math.cos(rad)
    sin_r = math.sin(rad)

    xs: list[float] = []
    ys: list[float] = []
    zs: list[float] = []
    for lx in (lx0, lx1):
        sx = lx * scale
        for lz in (lz0, lz1):
            sz = lz * scale
            gx = sx * cos_r + sz * sin_r + ox
            gz = -sx * sin_r + sz * cos_r - oy
            for ly in (ly0, ly1):
                gy = ly * scale + oz
                xs.append(gx)
                ys.append(gy)
                zs.append(gz)

    return [
        round(min(xs), 4),
        round(max(xs), 4),
        round(min(ys), 4),
        round(max(ys), 4),
        round(min(zs), 4),
        round(max(zs), 4),
    ]


def _normalize_physics_lists(
    raw_result: Any,
) -> tuple[list[list[float]], list[list[float]]] | None:
    """Normalize return value of ``extract_scene_asset_walkthrough_physics``."""
    raw_colliders: Any = None
    raw_floors: Any = None
    if isinstance(raw_result, tuple) and len(raw_result) == 2:
        raw_colliders, raw_floors = raw_result
    elif isinstance(raw_result, dict):
        raw_colliders = raw_result.get("colliders", [])
        raw_floors = raw_result.get("slab_floors", raw_result.get("floors", []))
    else:
        return None

    colliders: list[list[float]] = []
    for item in raw_colliders or []:
        if isinstance(item, (list, tuple)) and len(item) == 6:
            try:
                vals = [round(float(v), 4) for v in item]
                if all(math.isfinite(v) for v in vals):
                    colliders.append(vals)
            except (TypeError, ValueError):
                continue

    floors: list[list[float]] = []
    for item in raw_floors or []:
        if isinstance(item, (list, tuple)) and len(item) == 5:
            try:
                vals = [round(float(v), 4) for v in item]
                if all(math.isfinite(v) for v in vals):
                    floors.append(vals)
            except (TypeError, ValueError):
                continue

    return colliders, floors


def _try_extract_scene_asset_physics(
    asset: Any,
    resolved_path: Path,
    *,
    base_dir: str | Path | None,
    offset_xyz: tuple[float, float, float],
    rotation_z_deg: float,
    scale: float,
    collision: str,
) -> tuple[list[list[float]], list[list[float]]] | None:
    """Call ``structai.export.scene_assets.extract_scene_asset_walkthrough_physics`` if available."""
    try:
        from structai.export.scene_assets import (  # type: ignore[import-not-found]
            extract_scene_asset_walkthrough_physics,
        )
    except Exception:
        return None

    try:
        sig = inspect.signature(extract_scene_asset_walkthrough_physics)
        params = list(sig.parameters.values())
        param_names = [p.name for p in params]
        kwargs: dict[str, Any] = {}
        if "base_dir" in param_names:
            kwargs["base_dir"] = base_dir
        if "collision" in param_names:
            kwargs["collision"] = collision
        if "offset_xyz" in param_names:
            kwargs["offset_xyz"] = offset_xyz
        if "rotation_z_deg" in param_names:
            kwargs["rotation_z_deg"] = rotation_z_deg
        if "scale" in param_names:
            kwargs["scale"] = scale

        if params and params[0].name in ("asset", "scene_asset"):
            kwargs.pop(params[0].name, None)
            result = extract_scene_asset_walkthrough_physics(asset, **kwargs)
        elif params and params[0].name in ("glb_path", "path", "asset_path", "file_path"):
            kwargs.pop(params[0].name, None)
            result = extract_scene_asset_walkthrough_physics(resolved_path, **kwargs)
        else:
            result = extract_scene_asset_walkthrough_physics(asset, **kwargs)
        return _normalize_physics_lists(result)
    except Exception:
        return None


def collect_walkthrough_scene_assets(
    model: UsmModel,
    *,
    base_dir: str | Path | None = None,
    inline_base64: bool = True,
) -> tuple[list[dict[str, Any]], dict[str, bytes], list[list[float]], list[list[float]]]:
    """Collect visible ``model.scene_assets`` for walkthrough embedding or HTTP serving.

    Returns
    -------
    tuple
        ``(scene_asset_entries, extra_files, extra_colliders, extra_floors)`` where:
        - ``scene_asset_entries`` is injected into ``CONFIG.sceneAssets``.
        - ``extra_files`` maps ``"/scene_assets/<safe_id>.glb"`` to raw GLB bytes when
          ``inline_base64=False`` (empty dict when ``inline_base64=True``).
        - ``extra_colliders`` contains Y-up 6-float AABBs ``[x0, x1, y0, y1, z0, z1]``.
        - ``extra_floors`` contains Y-up 5-float floor patches ``[x0, x1, z0, z1, y_top]``.
    """
    raw_assets = getattr(model, "scene_assets", None) or []
    scene_asset_entries: list[dict[str, Any]] = []
    extra_files: dict[str, bytes] = {}
    extra_colliders: list[list[float]] = []
    extra_floors: list[list[float]] = []
    used_routes: set[str] = set()

    for idx, asset in enumerate(raw_assets):
        if not bool(_attr(asset, "visible", True)):
            continue

        resolved_path = _resolve_scene_asset_path(_attr(asset, "asset_path", None), base_dir)
        if resolved_path is None:
            continue

        try:
            glb_bytes = resolved_path.read_bytes()
        except OSError:
            continue
        if not glb_bytes:
            continue

        asset_id = str(_attr(asset, "id", None) or f"asset_{idx}")
        name = str(_attr(asset, "name", None) or asset_id)
        source_format = str(_attr(asset, "source_format", None) or "glb")
        category = str(_attr(asset, "category", None) or "architecture")
        offset_xyz = _coerce_offset_xyz(_attr(asset, "offset_xyz", (0.0, 0.0, 0.0)))
        try:
            rotation_z_deg = float(_attr(asset, "rotation_z_deg", 0.0) or 0.0)
        except (TypeError, ValueError):
            rotation_z_deg = 0.0
        try:
            scale = float(_attr(asset, "scale", 1.0) or 1.0)
        except (TypeError, ValueError):
            scale = 1.0
        if not math.isfinite(scale) or scale <= 0.0:
            scale = 1.0
        try:
            opacity = float(_attr(asset, "opacity", 1.0))
        except (TypeError, ValueError):
            opacity = 1.0
        opacity = max(0.05, min(1.0, opacity))
        collision = str(_attr(asset, "collision", None) or "none").strip().lower()
        if collision not in ("none", "solid", "floor"):
            collision = "none"
        try:
            triangle_count = int(_attr(asset, "triangle_count", 0) or 0)
        except (TypeError, ValueError):
            triangle_count = 0

        bounds_yup = _transform_usm_bounds_to_yup(
            _attr(asset, "bounds_m", None),
            offset_xyz,
            rotation_z_deg,
            scale,
        )
        if bounds_yup is None:
            local_yup = _extract_glb_local_bounds_yup(glb_bytes)
            if local_yup is not None:
                bounds_yup = _transform_local_yup_bounds(
                    local_yup,
                    offset_xyz,
                    rotation_z_deg,
                    scale,
                )

        if collision in ("solid", "floor"):
            extracted = _try_extract_scene_asset_physics(
                asset,
                resolved_path,
                base_dir=base_dir,
                offset_xyz=offset_xyz,
                rotation_z_deg=rotation_z_deg,
                scale=scale,
                collision=collision,
            )
            if extracted is not None:
                extra_colliders.extend(extracted[0])
                extra_floors.extend(extracted[1])
            elif bounds_yup is not None:
                gx0, gx1, gy0, gy1, gz0, gz1 = bounds_yup
                if collision == "solid":
                    extra_colliders.append([gx0, gx1, gy0, gy1, gz0, gz1])
                elif collision == "floor":
                    extra_floors.append([gx0, gx1, gz0, gz1, gy1])

        if inline_base64:
            glb_b64: str | None = base64.b64encode(glb_bytes).decode("ascii")
            glb_url: str | None = None
        else:
            safe_id = _sanitize_asset_id(asset_id, idx)
            route = f"/scene_assets/{safe_id}.glb"
            if route in used_routes:
                route = f"/scene_assets/{safe_id}_{idx}.glb"
            used_routes.add(route)
            extra_files[route] = glb_bytes
            glb_b64 = None
            glb_url = route

        entry: dict[str, Any] = {
            "id": asset_id,
            "name": name,
            "source_format": source_format,
            "category": category,
            "glbBase64": glb_b64,
            "glbUrl": glb_url,
            "offset_xyz": [
                round(offset_xyz[0], 4),
                round(offset_xyz[1], 4),
                round(offset_xyz[2], 4),
            ],
            "rotation_z_deg": round(rotation_z_deg, 4),
            "scale": round(scale, 6),
            "opacity": round(opacity, 4),
            "visible": True,
            "collision": collision,
            "triangle_count": triangle_count,
        }
        if bounds_yup is not None:
            entry["bounds_yup"] = bounds_yup
        scene_asset_entries.append(entry)

    return scene_asset_entries, extra_files, extra_colliders, extra_floors


def merge_scene_assets_into_payload(
    payload: dict[str, Any],
    scene_asset_entries: list[dict[str, Any]],
    extra_colliders: list[list[float]],
    extra_floors: list[list[float]],
) -> dict[str, Any]:
    """Merge scene asset colliders, walkable floors, and expanded ``bounds_yup`` into ``payload``."""
    if extra_colliders:
        colliders = payload.setdefault("colliders", [])
        if isinstance(colliders, list):
            colliders.extend(extra_colliders)

    if extra_floors:
        slab_floors = payload.setdefault("slab_floors", [])
        if isinstance(slab_floors, list):
            slab_floors.extend(extra_floors)

    structural_empty = not payload.get("entities") and not payload.get("tri_ranges")
    bounds_yup = payload.get("bounds_yup")
    if (
        isinstance(bounds_yup, dict)
        and isinstance(bounds_yup.get("min"), list)
        and isinstance(bounds_yup.get("max"), list)
        and len(bounds_yup["min"]) == 3
        and len(bounds_yup["max"]) == 3
    ):
        bmin = (
            [math.inf, math.inf, math.inf]
            if structural_empty
            else [float(v) for v in bounds_yup["min"]]
        )
        bmax = (
            [-math.inf, -math.inf, -math.inf]
            if structural_empty
            else [float(v) for v in bounds_yup["max"]]
        )
        changed = False

        for entry in scene_asset_entries:
            eb = entry.get("bounds_yup")
            if isinstance(eb, list) and len(eb) == 6:
                bmin[0] = min(bmin[0], float(eb[0]))
                bmax[0] = max(bmax[0], float(eb[1]))
                bmin[1] = min(bmin[1], float(eb[2]))
                bmax[1] = max(bmax[1], float(eb[3]))
                bmin[2] = min(bmin[2], float(eb[4]))
                bmax[2] = max(bmax[2], float(eb[5]))
                changed = True

        for col in extra_colliders:
            if len(col) == 6:
                bmin[0] = min(bmin[0], float(col[0]))
                bmax[0] = max(bmax[0], float(col[1]))
                bmin[1] = min(bmin[1], float(col[2]))
                bmax[1] = max(bmax[1], float(col[3]))
                bmin[2] = min(bmin[2], float(col[4]))
                bmax[2] = max(bmax[2], float(col[5]))
                changed = True

        for flr in extra_floors:
            if len(flr) == 5:
                bmin[0] = min(bmin[0], float(flr[0]))
                bmax[0] = max(bmax[0], float(flr[1]))
                bmin[2] = min(bmin[2], float(flr[2]))
                bmax[2] = max(bmax[2], float(flr[3]))
                bmin[1] = min(bmin[1], float(flr[4]))
                bmax[1] = max(bmax[1], float(flr[4]))
                changed = True

        if changed and all(math.isfinite(v) for v in (*bmin, *bmax)):
            bounds_yup["min"] = [round(v, 4) for v in bmin]
            bounds_yup["max"] = [round(v, 4) for v in bmax]

            span = max(bmax[0] - bmin[0], bmax[1] - bmin[1], bmax[2] - bmin[2], 0.0)
            if structural_empty and span > 0.01:
                x0, y0, z0 = bmin
                x1, y1, z1 = bmax
                cx = 0.5 * (x0 + x1)
                spawn_z = z1 + min(max(max(span, 4.0) * 0.35, 3.0), 25.0)
                spawn_y = y0 + 1.65
                st_name = "地面 0.0m" if abs(y0) < 0.05 else f"底层 {y0:.1f}m"
                payload["stories"] = [
                    {
                        "name": st_name,
                        "z_m": round(y0, 4),
                        "spawn_yup": [round(cx, 4), round(spawn_y, 4), round(spawn_z, 4)],
                    }
                ]
                payload["minimap"] = {
                    "stories": {
                        st_name: {
                            "lines": [],
                            "cols": [],
                            "bounds": [
                                round(x0, 4),
                                round(x1, 4),
                                round(-z1, 4),
                                round(-z0, 4),
                            ],
                        }
                    }
                }

    return payload


def render_walkthrough_html_document(
    payload: dict[str, Any],
    *,
    glb_base64: str | None = None,
    glb_url: str | None = None,
    scene_assets: list[dict[str, Any]] | None = None,
    inline_assets: bool = True,
    assets_dir: str | Path | None = None,
) -> str:
    """Render the walkthrough HTML page either fully inlined (offline) or HTTP-backed (in-app).

    Parameters
    ----------
    payload:
        Metadata dictionary produced by ``build_walkthrough_payload``.
    glb_base64:
        Base64-encoded GLB payload for offline self-contained HTML export.
    glb_url:
        Relative or absolute URL to fetch the GLB when served via HTTP (defaults to
        ``"/model.glb"`` when ``inline_assets=False``).
    scene_assets:
        Optional list of serialized architectural scene asset descriptors embedded into
        ``window.__STRUCTAI_WALKTHROUGH_CONFIG__.sceneAssets``.
    inline_assets:
        When ``True``, embeds CSS, Three.js, GLTFLoader, and ``engine.js`` directly
        into the HTML document. When ``False``, replaces the inline ``<style>`` /
        ``<script>`` blocks with external ``/hud.css``, ``/assets/three.min.js``,
        ``/assets/GLTFLoader.js``, and ``/engine.js`` references and omits base64 data.
    assets_dir:
        Optional directory overriding the default ``walkthrough/`` static assets root.
    """
    base_dir = Path(assets_dir) if assets_dir is not None else _WALKTHROUGH_DIR
    html = _read_asset_text(base_dir, "template.html")
    scene_assets_list = list(scene_assets) if scene_assets else []

    if inline_assets:
        hud_css = read_walkthrough_bundle(base_dir, "css")
        three_js = _read_asset_text(base_dir, "assets/three.min.js")
        gltf_loader_js = _read_asset_text(base_dir, "assets/GLTFLoader.js")
        engine_js = read_walkthrough_bundle(base_dir, "js")

        config_obj: dict[str, Any] = {
            "glbBase64": glb_base64,
            "glbUrl": glb_url,
            "sceneAssets": scene_assets_list,
            "payload": payload,
        }
        config_json = _serialize_inline_json(config_obj)

        html = html.replace(_PLACEHOLDER_HUD_CSS, hud_css, 1)
        html = html.replace(_PLACEHOLDER_CONFIG_JSON, config_json, 1)
        html = html.replace(_PLACEHOLDER_THREE_JS, three_js, 1)
        html = html.replace(_PLACEHOLDER_GLTF_LOADER_JS, gltf_loader_js, 1)
        html = html.replace(_PLACEHOLDER_ENGINE_JS, engine_js, 1)
        return html

    effective_glb_url = glb_url if glb_url is not None else "/model.glb"
    config_obj = {
        "glbBase64": None,
        "glbUrl": effective_glb_url,
        "sceneAssets": scene_assets_list,
        "payload": payload,
    }
    config_json = _serialize_inline_json(config_obj)
    html = html.replace(_PLACEHOLDER_CONFIG_JSON, config_json, 1)

    for pattern, replacement in _EXTERNAL_TAG_REPLACEMENTS:
        html = pattern.sub(replacement, html, count=1)

    return html


def export_walkthrough_html(
    model: UsmModel,
    output_path: str | Path,
    *,
    case_name: str = GOVERNING_CASE_KEY,
    detail_level: str = "auto",
    base_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Export a ``UsmModel`` to a single self-contained offline HTML5 3D walkthrough file."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    glb_bytes, payload = build_walkthrough_payload(
        model,
        case_name=case_name,
        detail_level=detail_level,
    )
    scene_asset_entries, _, extra_colliders, extra_floors = collect_walkthrough_scene_assets(
        model,
        base_dir=base_dir,
        inline_base64=True,
    )
    merge_scene_assets_into_payload(payload, scene_asset_entries, extra_colliders, extra_floors)

    glb_b64 = base64.b64encode(glb_bytes).decode("ascii")
    html_text = render_walkthrough_html_document(
        payload,
        glb_base64=glb_b64,
        glb_url=None,
        scene_assets=scene_asset_entries,
        inline_assets=True,
    )
    out.write_text(html_text, encoding="utf-8", newline="\n")

    return {
        "path": str(out),
        "file_size_bytes": out.stat().st_size,
        "glb_size_bytes": len(glb_bytes),
        "story_count": len(payload["stories"]),
        "inspection_target_count": len(payload["inspection_targets"]),
        "scene_asset_count": len(scene_asset_entries),
    }


__all__ = [
    "collect_walkthrough_scene_assets",
    "export_walkthrough_html",
    "merge_scene_assets_into_payload",
    "read_walkthrough_bundle",
    "render_walkthrough_html_document",
]
