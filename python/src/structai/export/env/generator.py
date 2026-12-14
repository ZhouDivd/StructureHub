"""Procedural surrounding-scene (.glb) generator and custom element builder."""

from __future__ import annotations

import math
import random
from pathlib import Path
from typing import Any

from structai.export.env.materials import (
    _CAR_BODY_MATS,
    _CONTEXT_BODY_MATS,
    _MAT_LAWN,
    _MAT_LAWN_SAKURA,
    _MAT_PLAZA_STONE,
    _MAT_PLAZA_WARM,
    _MAT_WALL_STONE,
    CUSTOM_ELEMENT_KINDS,
    SURROUNDING_SCENE_PRESETS,
    clamp_radius,
)
from structai.export.env.primitives import _SceneMeshBuilder
from structai.export.glb_io import transform_bounds_usm
from structai.export.scene_assets import (
    inspect_glb_metadata,
    resolve_scene_asset_path,
)
from structai.usm.schema import SceneAsset, UsmModel


def _next_scene_asset_id(model: UsmModel) -> str:
    used = {a.id for a in model.scene_assets}
    idx = len(model.scene_assets) + 1
    while f"SA{idx}" in used:
        idx += 1
    return f"SA{idx}"


def _format_asset_ref(glb_path: Path, base_dir: Path | None) -> str:
    if base_dir is not None:
        try:
            return glb_path.resolve().relative_to(Path(base_dir).resolve()).as_posix()
        except ValueError:
            pass
    return str(glb_path.resolve())


def compute_site_footprint_usm(
    model: UsmModel,
    *,
    base_dir: Path | None = None,
) -> tuple[float, float, float, float, float]:
    """Return main building footprint ``(xmin, xmax, ymin, ymax, z_ground)`` in USM Z-up meters."""
    xs: list[float] = []
    ys: list[float] = []
    zs: list[float] = []

    for node in model.nodes:
        xs.append(float(node.xyz[0]))
        ys.append(float(node.xyz[1]))
        zs.append(float(node.xyz[2]))

    for asset in model.scene_assets:
        if not asset.visible:
            continue
        if asset.name.startswith("[环境]") or asset.name.startswith("[配景]"):
            continue
        b = asset.bounds_m
        if not (isinstance(b, list) and len(b) == 6):
            try:
                resolved = resolve_scene_asset_path(asset.asset_path, base_dir=base_dir)
                if resolved.is_file():
                    b = inspect_glb_metadata(resolved).get("bounds_usm")
            except Exception:
                b = None
        if isinstance(b, list) and len(b) == 6:
            tb = transform_bounds_usm(
                b,
                tuple(asset.offset_xyz),
                float(asset.rotation_z_deg),
                float(asset.scale),
            )
            xs.extend((tb[0], tb[3]))
            ys.extend((tb[1], tb[4]))
            zs.extend((tb[2], tb[5]))

    if not xs:
        return (-12.0, 12.0, -12.0, 12.0, 0.0)

    return (min(xs), max(xs), min(ys), max(ys), min(zs))


def _overlaps_footprint(
    x0: float,
    x1: float,
    y0: float,
    y1: float,
    fx0: float,
    fx1: float,
    fy0: float,
    fy1: float,
    pad: float = 4.0,
) -> bool:
    return not (x1 <= fx0 - pad or x0 >= fx1 + pad or y1 <= fy0 - pad or y0 >= fy1 + pad)


def generate_surrounding_scene_for_usm(
    model: UsmModel,
    *,
    assets_dir: str | Path,
    base_dir: str | Path | None = None,
    preset: str = "city_plaza",
    radius_m: float | None = None,
    tree_density: str = "medium",
    building_density: str | None = None,
    include_roads: bool | None = None,
    include_water: bool | None = None,
    water_side: str = "south",
    include_lamps: bool = True,
    include_cars: bool | None = None,
    seed: int = 42,
    replace_existing: bool = True,
) -> tuple[list[SceneAsset], dict[str, Any]]:
    """Procedurally generate surrounding grounds, roads, context buildings, trees, and props."""
    preset_key = preset.strip().lower()
    if preset_key not in SURROUNDING_SCENE_PRESETS:
        raise ValueError(
            f"Unsupported preset '{preset}'. Supported presets: {', '.join(SURROUNDING_SCENE_PRESETS)}."
        )

    density_key = tree_density.strip().lower()
    if density_key not in ("low", "medium", "high"):
        density_key = "medium"

    bldg_density = (
        building_density.strip().lower()
        if building_density is not None
        else (
            "dense"
            if preset_key == "city_plaza"
            else "sparse"
            if preset_key in ("campus_park", "sakura_garden")
            else "medium"
        )
    )
    use_roads = (
        bool(include_roads)
        if include_roads is not None
        else (preset_key != "sakura_garden")
    )
    use_water = (
        bool(include_water)
        if include_water is not None
        else (preset_key in ("waterfront", "sakura_garden"))
    )
    use_cars = (
        bool(include_cars)
        if include_cars is not None
        else (preset_key in ("city_plaza", "industrial_park"))
    )

    removed_count = 0
    if replace_existing:
        kept = [a for a in model.scene_assets if not a.name.startswith("[环境]")]
        removed_count = len(model.scene_assets) - len(kept)
        model.scene_assets = kept

    fx0, fx1, fy0, fy1, z0 = compute_site_footprint_usm(
        model,
        base_dir=Path(base_dir) if base_dir is not None else None,
    )
    span_x = max(fx1 - fx0, 12.0)
    span_y = max(fy1 - fy0, 12.0)
    cx = 0.5 * (fx0 + fx1)
    cy = 0.5 * (fy0 + fy1)

    rad = (
        max(18.0, float(radius_m))
        if radius_m is not None
        else clamp_radius(0.5 * max(span_x, span_y) + 28.0)
    )
    outer_x0 = cx - max(0.5 * span_x + 22.0, rad)
    outer_x1 = cx + max(0.5 * span_x + 22.0, rad)
    outer_y0 = cy - max(0.5 * span_y + 22.0, rad)
    outer_y1 = cy + max(0.5 * span_y + 22.0, rad)

    rng = random.Random(int(seed))
    floor_builder = _SceneMeshBuilder("EnvGround")
    building_builders: list[tuple[str, _SceneMeshBuilder]] = []
    prop_builder = _SceneMeshBuilder("EnvProps")

    # 1. Base outer ground & inner architectural plaza (walkable floor layer)
    base_mat = (
        _MAT_LAWN_SAKURA
        if preset_key == "sakura_garden"
        else _MAT_LAWN
        if preset_key in ("campus_park", "waterfront")
        else _MAT_PLAZA_STONE
    )
    floor_builder.add_box(
        outer_x0,
        outer_x1,
        outer_y0,
        outer_y1,
        z0 - 0.38,
        z0 - 0.08,
        base_mat,
        skip_bottom=True,
    )
    plaza_pad = 7.5
    plaza_mat = _MAT_PLAZA_WARM if preset_key in ("sakura_garden", "waterfront") else _MAT_PLAZA_STONE
    floor_builder.add_box(
        fx0 - plaza_pad,
        fx1 + plaza_pad,
        fy0 - plaza_pad,
        fy1 + plaza_pad,
        z0 - 0.14,
        z0 - 0.03,
        plaza_mat,
        skip_bottom=True,
    )

    # 2. Roads framing the site
    road_w = 7.5
    road_gap = 9.0
    south_ry0 = fy0 - road_gap - road_w
    south_ry1 = fy0 - road_gap
    north_ry0 = fy1 + road_gap
    north_ry1 = fy1 + road_gap + road_w
    west_rx0 = fx0 - road_gap - road_w
    west_rx1 = fx0 - road_gap
    east_rx0 = fx1 + road_gap
    east_rx1 = fx1 + road_gap + road_w

    if use_roads:
        floor_builder.add_road_strip(
            outer_x0,
            outer_x1,
            south_ry0,
            south_ry1,
            z0 - 0.02,
            along="x",
        )
        floor_builder.add_road_strip(
            outer_x0,
            outer_x1,
            north_ry0,
            north_ry1,
            z0 - 0.02,
            along="x",
        )
        floor_builder.add_road_strip(
            west_rx0,
            west_rx1,
            outer_y0,
            outer_y1,
            z0 - 0.02,
            along="y",
        )
        floor_builder.add_road_strip(
            east_rx0,
            east_rx1,
            outer_y0,
            outer_y1,
            z0 - 0.02,
            along="y",
        )

    # 3. Waterfront basin (never overlapping main building)
    w_side = water_side.strip().lower()
    if w_side not in ("south", "north", "east", "west"):
        w_side = "south"
    if use_water:
        if w_side == "south":
            floor_builder.add_water_basin(
                max(outer_x0 + 2.0, fx0 - 12.0),
                min(outer_x1 - 2.0, fx1 + 12.0),
                max(outer_y0 + 2.0, outer_y0 + 3.0),
                min(south_ry0 - 2.0 if use_roads else fy0 - 8.5, fy0 - 8.5),
                z0,
            )
        elif w_side == "north":
            floor_builder.add_water_basin(
                max(outer_x0 + 2.0, fx0 - 12.0),
                min(outer_x1 - 2.0, fx1 + 12.0),
                max(north_ry1 + 2.0 if use_roads else fy1 + 8.5, fy1 + 8.5),
                outer_y1 - 2.0,
                z0,
            )
        elif w_side == "east":
            floor_builder.add_water_basin(
                max(east_rx1 + 2.0 if use_roads else fx1 + 8.5, fx1 + 8.5),
                outer_x1 - 2.0,
                max(outer_y0 + 2.0, fy0 - 10.0),
                min(outer_y1 - 2.0, fy1 + 10.0),
                z0,
            )
        else:
            floor_builder.add_water_basin(
                outer_x0 + 2.0,
                min(west_rx0 - 2.0 if use_roads else fx0 - 8.5, fx0 - 8.5),
                max(outer_y0 + 2.0, fy0 - 10.0),
                min(outer_y1 - 2.0, fy1 + 10.0),
                z0,
            )

    # 4. Context buildings along outer blocks
    building_count = 0
    if bldg_density != "none":
        target_slots = (
            12 if bldg_density == "dense" else 4 if bldg_density == "sparse" else 8
        )
        candidate_boxes: list[tuple[float, float, float, float, float]] = [
            # North row
            (fx0 - 10.0, fx0 + 6.0, north_ry1 + 3.5, outer_y1 - 2.0, rng.uniform(14.0, 28.0)),
            (cx - 7.0, cx + 7.0, north_ry1 + 3.5, outer_y1 - 2.0, rng.uniform(18.0, 34.0)),
            (fx1 - 6.0, fx1 + 10.0, north_ry1 + 3.5, outer_y1 - 2.0, rng.uniform(14.0, 26.0)),
            # East column
            (east_rx1 + 3.5, outer_x1 - 2.0, fy0 - 6.0, cy - 2.0, rng.uniform(12.0, 24.0)),
            (east_rx1 + 3.5, outer_x1 - 2.0, cy + 2.0, fy1 + 6.0, rng.uniform(15.0, 28.0)),
            # West column
            (outer_x0 + 2.0, west_rx0 - 3.5, fy0 - 6.0, cy - 2.0, rng.uniform(12.0, 22.0)),
            (outer_x0 + 2.0, west_rx0 - 3.5, cy + 2.0, fy1 + 6.0, rng.uniform(16.0, 30.0)),
            # South corners
            (outer_x0 + 2.0, west_rx0 - 3.5, outer_y0 + 2.0, south_ry0 - 3.5, rng.uniform(10.0, 20.0)),
            (east_rx1 + 3.5, outer_x1 - 2.0, outer_y0 + 2.0, south_ry0 - 3.5, rng.uniform(12.0, 24.0)),
            (fx0 - 4.0, cx - 3.0, outer_y0 + 2.0, south_ry0 - 3.5, rng.uniform(12.0, 20.0)),
            (cx + 3.0, fx1 + 4.0, outer_y0 + 2.0, south_ry0 - 3.5, rng.uniform(12.0, 22.0)),
            (outer_x0 + 2.0, west_rx0 - 3.5, north_ry1 + 3.5, outer_y1 - 2.0, rng.uniform(14.0, 25.0)),
        ]
        if preset_key == "industrial_park":
            candidate_boxes = [
                (bx0, bx1, by0, by1, rng.uniform(7.5, 13.0))
                for bx0, bx1, by0, by1, _ in candidate_boxes
            ]

        for bx0, bx1, by0, by1, bh in candidate_boxes[:target_slots]:
            if bx1 - bx0 < 5.0 or by1 - by0 < 5.0:
                continue
            if _overlaps_footprint(bx0, bx1, by0, by1, fx0, fx1, fy0, fy1, pad=5.0):
                continue
            if use_water:
                if w_side == "south" and by0 < south_ry0 and fx0 - 12.0 <= 0.5 * (bx0 + bx1) <= fx1 + 12.0:
                    continue
                if w_side == "north" and by1 > north_ry1 and fx0 - 12.0 <= 0.5 * (bx0 + bx1) <= fx1 + 12.0:
                    continue
                if w_side == "east" and bx1 > east_rx1 and fy0 - 10.0 <= 0.5 * (by0 + by1) <= fy1 + 10.0:
                    continue
                if w_side == "west" and bx0 < west_rx0 and fy0 - 10.0 <= 0.5 * (by0 + by1) <= fy1 + 10.0:
                    continue

            body_mat = rng.choice(_CONTEXT_BODY_MATS)
            building_count += 1
            b_builder = _SceneMeshBuilder(f"EnvBuilding_{building_count}")
            b_builder.add_context_building(bx0, bx1, by0, by1, z0, bh, body_mat=body_mat)
            building_builders.append((f"[环境] 周边建筑 #{building_count}", b_builder))

    # 5. Trees, lamps, benches, and cars along plaza perimeter & roads
    tree_spacing = 12.0 if density_key == "low" else 5.5 if density_key == "high" else 8.0
    tree_kind = (
        "sakura"
        if preset_key == "sakura_garden"
        else "pine"
        if preset_key == "industrial_park"
        else "deciduous"
    )
    tree_count = 0
    lamp_count = 0
    bench_count = 0
    car_count = 0

    def _place_perimeter_line(
        p0: tuple[float, float],
        p1: tuple[float, float],
        facing_rad: float,
        add_benches: bool,
    ) -> None:
        nonlocal tree_count, lamp_count, bench_count
        dx = p1[0] - p0[0]
        dy = p1[1] - p0[1]
        length = math.hypot(dx, dy)
        steps = max(2, int(length // tree_spacing))
        for i in range(steps + 1):
            t = i / steps
            px = p0[0] + dx * t
            py = p0[1] + dy * t
            kind = (
                "sakura"
                if preset_key == "sakura_garden"
                else ("pine" if (preset_key == "campus_park" and i % 3 == 0) else tree_kind)
            )
            prop_builder.add_tree(
                px,
                py,
                z0,
                kind=kind,
                height_m=rng.uniform(4.8, 7.6),
                rng=rng,
            )
            tree_count += 1

            if include_lamps and i % 2 == 1:
                lx = px + math.cos(facing_rad) * 1.3
                ly = py + math.sin(facing_rad) * 1.3
                prop_builder.add_streetlamp(lx, ly, z0, facing_rad=facing_rad)
                lamp_count += 1

            if add_benches and i % 3 == 1 and i < steps:
                bx = px - math.cos(facing_rad) * 1.4
                by = py - math.sin(facing_rad) * 1.4
                prop_builder.add_bench(bx, by, z0, yaw_rad=facing_rad - 0.5 * math.pi)
                bench_count += 1

    ring_offset = plaza_pad - 0.8
    _place_perimeter_line(
        (fx0 - ring_offset, fy0 - ring_offset),
        (fx1 + ring_offset, fy0 - ring_offset),
        -0.5 * math.pi,
        True,
    )
    _place_perimeter_line(
        (fx0 - ring_offset, fy1 + ring_offset),
        (fx1 + ring_offset, fy1 + ring_offset),
        0.5 * math.pi,
        preset_key != "industrial_park",
    )
    _place_perimeter_line(
        (fx0 - ring_offset, fy0 - ring_offset + 4.0),
        (fx0 - ring_offset, fy1 + ring_offset - 4.0),
        math.pi,
        False,
    )
    _place_perimeter_line(
        (fx1 + ring_offset, fy0 - ring_offset + 4.0),
        (fx1 + ring_offset, fy1 + ring_offset - 4.0),
        0.0,
        False,
    )

    if use_cars and use_roads:
        car_slots = [
            (cx - 8.0, south_ry0 + 2.0, 0.0),
            (cx + 6.0, south_ry1 - 2.0, math.pi),
            (east_rx0 + 2.0, cy - 4.0, 0.5 * math.pi),
            (west_rx1 - 2.0, cy + 5.0, -0.5 * math.pi),
        ]
        for idx, (vx, vy, vyaw) in enumerate(car_slots):
            prop_builder.add_car(
                vx,
                vy,
                z0,
                yaw_rad=vyaw,
                body_mat=_CAR_BODY_MATS[idx % len(_CAR_BODY_MATS)],
            )
            car_count += 1

    assets_root = Path(assets_dir)
    assets_root.mkdir(parents=True, exist_ok=True)
    base_dir_path = Path(base_dir) if base_dir is not None else None

    specs: list[tuple[str, str, str, str, _SceneMeshBuilder]] = []
    if floor_builder.triangle_count > 0:
        specs.append(("[环境] 地面道路与广场", "terrain", "floor", "env_ground", floor_builder))
    for b_idx, (b_label, b_builder) in enumerate(building_builders, start=1):
        if b_builder.triangle_count > 0:
            specs.append((b_label, "facade", "solid", f"env_bldg_{b_idx:02d}", b_builder))
    if prop_builder.triangle_count > 0:
        specs.append(("[环境] 绿化树木与市政配景", "prop", "none", "env_props", prop_builder))

    created_assets: list[SceneAsset] = []
    total_tris = 0

    for label, category, collision, safe_slug, builder in specs:
        asset_id = _next_scene_asset_id(model)
        glb_path = assets_root / f"{asset_id}_{safe_slug}.glb"
        rep = builder.write_glb(glb_path)
        asset = SceneAsset(
            id=asset_id,
            name=label,
            source_format="glb",
            asset_path=_format_asset_ref(glb_path, base_dir_path),
            category=category,  # type: ignore[arg-type]
            collision=collision,  # type: ignore[arg-type]
            triangle_count=int(rep["triangle_count"]),
            bounds_m=rep["bounds_usm"],
        )
        model.scene_assets.append(asset)
        created_assets.append(asset)
        total_tris += int(rep["triangle_count"])

    summary = {
        "preset": preset_key,
        "footprint_usm": [round(fx0, 3), round(fx1, 3), round(fy0, 3), round(fy1, 3), round(z0, 3)],
        "removed_count": removed_count,
        "asset_ids": [a.id for a in created_assets],
        "trees": tree_count,
        "buildings": building_count,
        "lamps": lamp_count,
        "benches": bench_count,
        "cars": car_count,
        "total_triangles": total_tris,
    }
    return created_assets, summary


def add_custom_scene_elements_to_usm(
    model: UsmModel,
    elements: list[dict[str, Any]],
    *,
    assets_dir: str | Path,
    base_dir: str | Path | None = None,
    name: str | None = None,
    seed: int = 42,
) -> tuple[list[SceneAsset], dict[str, Any]]:
    """Generate and mount custom surrounding architectural/landscape elements onto ``model``."""
    if not elements:
        raise ValueError("elements list cannot be empty.")

    fx0, fx1, fy0, fy1, z_ground = compute_site_footprint_usm(
        model,
        base_dir=Path(base_dir) if base_dir is not None else None,
    )
    cx = 0.5 * (fx0 + fx1)
    cy = 0.5 * (fy0 + fy1)
    rng = random.Random(int(seed))

    prop_builder = _SceneMeshBuilder("CustomProps")
    individual_specs: list[tuple[str, str, str, str, _SceneMeshBuilder]] = []
    counts: dict[str, int] = {}
    total_by_kind: dict[str, int] = {}
    for elem in elements:
        k_raw = str(elem.get("kind") or "").strip().lower()
        if k_raw:
            total_by_kind[k_raw] = total_by_kind.get(k_raw, 0) + 1

    _kind_meta: dict[str, tuple[str, str, str]] = {
        "building": ("建筑体块", "facade", "solid"),
        "wall": ("围墙", "facade", "solid"),
        "plaza": ("广场", "terrain", "floor"),
        "lawn": ("草坪", "terrain", "floor"),
        "water": ("水景", "terrain", "floor"),
        "road": ("道路", "terrain", "floor"),
    }

    for elem in elements:
        kind = str(elem.get("kind") or "").strip().lower()
        if kind not in CUSTOM_ELEMENT_KINDS:
            raise ValueError(
                f"Unsupported element kind '{kind}'. Supported kinds: {', '.join(CUSTOM_ELEMENT_KINDS)}."
            )
        counts[kind] = counts.get(kind, 0) + 1

        z0 = float(elem.get("z", z_ground))
        yaw_rad = math.radians(float(elem.get("yaw_deg", 0.0)))
        width_m = float(elem.get("width_m", 14.0 if kind == "building" else 7.0))
        depth_m = float(elem.get("depth_m", 10.0 if kind == "building" else 7.0))
        default_h = (
            16.0
            if kind == "building"
            else 5.5
            if kind in ("tree", "sakura_tree", "pine_tree", "streetlamp")
            else 2.2
        )
        height_m = float(elem.get("height_m", default_h))

        side = str(elem.get("side") or "south").strip().lower()
        dist = float(elem.get("distance_m", 12.0))
        has_box = all(k in elem and elem[k] is not None for k in ("x0", "y0", "x1", "y1"))
        has_xy = ("x" in elem and elem["x"] is not None) and ("y" in elem and elem["y"] is not None)

        if has_box:
            bx0 = float(elem["x0"])
            by0 = float(elem["y0"])
            bx1 = float(elem["x1"])
            by1 = float(elem["y1"])
            px, py = 0.5 * (bx0 + bx1), 0.5 * (by0 + by1)
        elif has_xy:
            px = float(elem["x"])
            py = float(elem["y"])
            bx0, bx1 = px - 0.5 * width_m, px + 0.5 * width_m
            by0, by1 = py - 0.5 * depth_m, py + 0.5 * depth_m
        else:
            if side == "north":
                px, py = cx, fy1 + dist + 0.5 * depth_m
            elif side == "east":
                px, py = fx1 + dist + 0.5 * width_m, cy
            elif side == "west":
                px, py = fx0 - dist - 0.5 * width_m, cy
            else:  # south or around default
                px, py = cx, fy0 - dist - 0.5 * depth_m
            bx0, bx1 = px - 0.5 * width_m, px + 0.5 * width_m
            by0, by1 = py - 0.5 * depth_m, py + 0.5 * depth_m

        if kind in _kind_meta:
            zh_kind, cat, col_mode = _kind_meta[kind]
            idx_num = counts[kind]
            suffix = f" #{idx_num}" if total_by_kind.get(kind, 1) > 1 else ""
            elem_label = f"{zh_kind}{suffix}"
            elem_builder = _SceneMeshBuilder(f"Custom_{kind}_{idx_num}")
            if kind == "building":
                body_mat = rng.choice(_CONTEXT_BODY_MATS)
                elem_builder.add_context_building(bx0, bx1, by0, by1, z0, height_m, body_mat=body_mat)
            elif kind == "wall":
                elem_builder.add_box(
                    bx0,
                    bx1,
                    by0,
                    by1,
                    z0,
                    z0 + height_m,
                    _MAT_WALL_STONE,
                    yaw_rad=yaw_rad,
                    pivot_xy=(px, py),
                )
            elif kind == "plaza":
                elem_builder.add_box(
                    bx0, bx1, by0, by1, z0 - 0.14, z0 - 0.03, _MAT_PLAZA_STONE, skip_bottom=True
                )
            elif kind == "lawn":
                elem_builder.add_box(
                    bx0, bx1, by0, by1, z0 - 0.14, z0 - 0.04, _MAT_LAWN, skip_bottom=True
                )
            elif kind == "water":
                elem_builder.add_water_basin(bx0, bx1, by0, by1, z0)
            elif kind == "road":
                along = "y" if (side in ("east", "west") and not has_box) else "x"
                if not has_box and not has_xy:
                    if along == "x":
                        bx0, bx1 = fx0 - 24.0, fx1 + 24.0
                    else:
                        by0, by1 = fy0 - 24.0, fy1 + 24.0
                elem_builder.add_road_strip(bx0, bx1, by0, by1, z0 - 0.02, along=along)
            individual_specs.append((elem_label, cat, col_mode, f"custom_{kind}_{idx_num}", elem_builder))
        elif kind in ("tree", "sakura_tree", "pine_tree", "streetlamp", "bench", "car"):
            t_kind = "sakura" if kind == "sakura_tree" else "pine" if kind == "pine_tree" else "deciduous"
            count = max(1, int(elem.get("count", 1 if has_xy else 6)))
            spacing = float(elem.get("spacing_m", 6.5))
            points: list[tuple[float, float]] = []
            if has_xy or count == 1:
                points.append((px, py))
            else:
                if side in ("east", "west"):
                    y_start = py - 0.5 * (count - 1) * spacing
                    points = [(px, y_start + i * spacing) for i in range(count)]
                else:
                    x_start = px - 0.5 * (count - 1) * spacing
                    points = [(x_start + i * spacing, py) for i in range(count)]

            for pt_x, pt_y in points:
                if kind in ("tree", "sakura_tree", "pine_tree"):
                    prop_builder.add_tree(pt_x, pt_y, z0, kind=t_kind, height_m=height_m, rng=rng)
                elif kind == "streetlamp":
                    prop_builder.add_streetlamp(pt_x, pt_y, z0, facing_rad=yaw_rad, height_m=height_m)
                elif kind == "bench":
                    prop_builder.add_bench(pt_x, pt_y, z0, yaw_rad=yaw_rad)
                elif kind == "car":
                    prop_builder.add_car(
                        pt_x,
                        pt_y,
                        z0,
                        yaw_rad=yaw_rad,
                        body_mat=rng.choice(_CAR_BODY_MATS),
                    )

    assets_root = Path(assets_dir)
    assets_root.mkdir(parents=True, exist_ok=True)
    base_dir_path = Path(base_dir) if base_dir is not None else None

    label_base = (name or "").strip() or "自定义周边配景"
    created_assets: list[SceneAsset] = []
    total_tris = 0

    emit_list: list[tuple[str, str, str, str, _SceneMeshBuilder]] = [
        (f"[配景] {label_base} · {elem_label}", cat, col_mode, slug, bldr)
        for elem_label, cat, col_mode, slug, bldr in individual_specs
        if bldr.triangle_count > 0
    ]
    if prop_builder.triangle_count > 0:
        emit_list.append((f"[配景] {label_base} (景观/设施)", "prop", "none", "custom_props", prop_builder))

    for full_name, cat, collision_mode, slug, builder in emit_list:
        asset_id = _next_scene_asset_id(model)
        glb_path = assets_root / f"{asset_id}_{slug}.glb"
        rep = builder.write_glb(glb_path)
        asset = SceneAsset(
            id=asset_id,
            name=full_name,
            source_format="glb",
            asset_path=_format_asset_ref(glb_path, base_dir_path),
            category=cat,  # type: ignore[arg-type]
            collision=collision_mode,  # type: ignore[arg-type]
            triangle_count=int(rep["triangle_count"]),
            bounds_m=rep["bounds_usm"],
        )
        model.scene_assets.append(asset)
        created_assets.append(asset)
        total_tris += int(rep["triangle_count"])

    return created_assets, {
        "asset_ids": [a.id for a in created_assets],
        "element_counts": counts,
        "total_triangles": total_tris,
    }


__all__ = [
    "CUSTOM_ELEMENT_KINDS",
    "SURROUNDING_SCENE_PRESETS",
    "add_custom_scene_elements_to_usm",
    "compute_site_footprint_usm",
    "generate_surrounding_scene_for_usm",
]
