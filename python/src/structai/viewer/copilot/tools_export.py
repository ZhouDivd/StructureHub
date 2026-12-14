"""Digital asset (GLB / OBJ / IFC) and offline HTML walkthrough Copilot tools (zero PySide6)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from structai.project_paths import resolve_project_dir
from structai.usm import SceneAsset
from structai.viewer.copilot.tools import (
    CopilotHost,
    ToolOutcome,
    ToolRegistry,
    ToolSpec,
    _require_model,
)
from structai.viewer.state import GOVERNING_CASE_KEY

_SUPPORTED_ASSET_FORMATS = ("glb", "obj", "ifc")
_SCENE_CATEGORIES = (
    "facade",
    "curtain_wall",
    "interior",
    "terrain",
    "stairs",
    "prop",
    "custom",
)
_SCENE_COLLISIONS = ("none", "solid", "floor")


def _safe_model_stem(host: CopilotHost, model: Any) -> str:
    model_path = host.get_model_path()
    raw = (
        Path(model_path).stem
        if model_path is not None
        else (getattr(getattr(model, "meta", None), "project", None) or "structai_model")
    )
    cleaned = re.sub(r'[<>:"/\\|?*]+', "_", str(raw)).strip()
    return cleaned or "structai_model"


def _resolve_default_export_dir(host: CopilotHost, stem: str) -> Path:
    model_path = host.get_model_path()
    if model_path is not None:
        return Path(model_path).resolve().parent
    get_dir_fn = getattr(host, "get_project_output_dir", None)
    explicit_dir = get_dir_fn() if callable(get_dir_fn) else None
    if explicit_dir is not None and str(explicit_dir).strip():
        return Path(explicit_dir).resolve()
    return resolve_project_dir(model_path=None, explicit_dir=None, fallback_name=stem)


def _handle_export_digital_asset(host: CopilotHost, args: dict[str, Any]) -> ToolOutcome:
    from structai.export import export_usm_to_glb, export_usm_to_ifc, export_usm_to_obj

    model = _require_model(host)
    fmt = str(args.get("format") or "").strip().lower().lstrip(".")
    if fmt not in _SUPPORTED_ASSET_FORMATS:
        raise ValueError(
            f"Unsupported digital asset format '{fmt}'. Supported formats: glb, obj, ifc."
        )

    stem = _safe_model_stem(host, model)
    raw_out = str(args.get("output_path") or "").strip()
    if raw_out:
        out_path = Path(raw_out).resolve()
    else:
        out_path = _resolve_default_export_dir(host, stem) / f"{stem}.{fmt}"

    case_name = str(args.get("case_name") or "").strip() or GOVERNING_CASE_KEY
    y_up = bool(args.get("y_up", False))

    if fmt == "glb":
        report = export_usm_to_glb(model, out_path, case_name=case_name)
        size_kb = float(report.get("file_size_bytes", 0)) / 1024.0
        summary = (
            f"已导出 glTF 2.0 数字资产 (.glb) -> `{report.get('path', out_path)}` "
            f"(大小={size_kb:.1f} KB, 网格={report.get('mesh_count', 0)}, "
            f"三角形={report.get('triangle_count', 0)})."
        )
    elif fmt == "obj":
        report = export_usm_to_obj(model, out_path, y_up=y_up)
        summary = (
            f"已导出 Wavefront OBJ 数字资产 -> `{report.get('obj_path', out_path)}` "
            f"(材质库=`{Path(str(report.get('mtl_path', ''))).name}`, "
            f"分组={report.get('group_count', 0)}, 三角形={report.get('triangle_count', 0)})."
        )
    else:
        report = export_usm_to_ifc(model, out_path, case_name=case_name)
        size_kb = float(report.get("file_size_bytes", 0)) / 1024.0
        summary = (
            f"已导出 IFC4 BIM 模型 (.ifc) -> `{report.get('path', out_path)}` "
            f"(大小={size_kb:.1f} KB, 楼层={report.get('storey_count', 0)}, "
            f"柱={report.get('column_count', 0)}, 梁={report.get('beam_count', 0)}, "
            f"板={report.get('slab_count', 0)}, 墙={report.get('wall_count', 0)})."
        )

    data = {k: v for k, v in report.items() if k != "tri_ranges"}
    return ToolOutcome(ok=True, summary=summary, data=data, undoable=False)


def _handle_export_walkthrough_html(host: CopilotHost, args: dict[str, Any]) -> ToolOutcome:
    from structai.viewer.walkthrough.exporter import export_walkthrough_html

    model = _require_model(host)
    stem = _safe_model_stem(host, model)
    raw_out = str(args.get("output_path") or "").strip()
    if raw_out:
        out_path = Path(raw_out).resolve()
    else:
        out_path = _resolve_default_export_dir(host, stem) / f"{stem}_walkthrough.html"

    case_name = str(args.get("case_name") or "").strip() or GOVERNING_CASE_KEY
    model_path = host.get_model_path()
    base_dir = (
        Path(model_path).resolve().parent
        if model_path is not None
        else _resolve_default_export_dir(host, stem)
    )
    report = export_walkthrough_html(model, out_path, case_name=case_name, base_dir=base_dir)
    size_kb = float(report.get("file_size_bytes", 0)) / 1024.0
    summary = (
        f"已导出离线 3D 交互漫游网页 (.html) -> `{report.get('path', out_path)}` "
        f"(大小={size_kb:.1f} KB, 楼层数={report.get('story_count', 0)}, "
        f"巡检信标数={report.get('inspection_target_count', 0)})."
    )
    data = {k: v for k, v in report.items() if k != "tri_ranges"}
    return ToolOutcome(ok=True, summary=summary, data=data, undoable=False)


def _coerce_offset_xyz(raw: Any) -> tuple[float, float, float]:
    if raw is None:
        return (0.0, 0.0, 0.0)
    if not isinstance(raw, (list, tuple)) or len(raw) != 3:
        raise ValueError("offset_xyz must be a 3-number array [dx, dy, dz].")
    return (float(raw[0]), float(raw[1]), float(raw[2]))


def _resolve_target_model_for_scene_mutation(host: CopilotHost) -> tuple[Any, Any | None, Any]:
    """Return ``(primary_model, edit_session, host_model)`` so mutations survive ``notify_model_edited``."""
    host_model = _require_model(host)
    session = host.get_edit_session()
    if session is not None and getattr(session, "model", None) is not None:
        return session.model, session, host_model
    return host_model, None, host_model


def _sync_scene_mutation_state(primary_model: Any, session: Any | None, host_model: Any) -> None:
    if host_model is not primary_model:
        host_model.scene_assets = [a.model_copy(deep=True) for a in primary_model.scene_assets]
    if session is not None:
        session._saved_evicted = True


def _handle_import_scene_asset(host: CopilotHost, args: dict[str, Any]) -> ToolOutcome:
    from structai.export import import_scene_asset_to_usm

    primary_model, session, host_model = _resolve_target_model_for_scene_mutation(host)
    raw_input = str(args.get("input_path") or "").strip()
    if not raw_input:
        raise ValueError("input_path is required.")

    stem = _safe_model_stem(host, primary_model)
    base_dir = _resolve_default_export_dir(host, stem)
    assets_dir = base_dir / f"{stem}_assets"

    name = str(args["name"]).strip() if args.get("name") is not None else None
    if name == "":
        name = None
    category = str(args.get("category") or "facade").strip()
    collision = str(args.get("collision") or "none").strip()
    offset_xyz = _coerce_offset_xyz(args.get("offset_xyz"))
    rotation_z_deg = float(args.get("rotation_z_deg", 0.0))
    scale = float(args.get("scale", 1.0))
    opacity = float(args.get("opacity", 1.0))
    z_up = bool(args.get("z_up", True))

    asset, report = import_scene_asset_to_usm(
        primary_model,
        raw_input,
        assets_dir=assets_dir,
        base_dir=base_dir,
        name=name,
        category=category,
        collision=collision,
        offset_xyz=offset_xyz,
        rotation_z_deg=rotation_z_deg,
        scale=scale,
        opacity=opacity,
        z_up=z_up,
    )
    _sync_scene_mutation_state(primary_model, session, host_model)
    host.notify_model_edited(f"Import scene asset {asset.name}", full_rebuild=False)

    warnings: list[str] = []
    raw_warnings = report.get("warnings")
    if isinstance(raw_warnings, list):
        warnings.extend(str(w) for w in raw_warnings if str(w).strip())
    missing = int(report.get("breps_missing_render_mesh", 0) or 0)
    if missing > 0:
        warnings.append(
            f"{missing} Brep(s) lacked cached render meshes; "
            "re-save in Rhino Shaded view or use live Rhino export."
        )

    summary = (
        f"已导入建筑场景资产 '{asset.name}' ({asset.id}) "
        f"[格式={asset.source_format.upper()}, 分类={asset.category}, "
        f"碰撞={asset.collision}, 三角面={asset.triangle_count}]."
    )
    if warnings:
        summary += f" 警告: {'; '.join(warnings)}"

    return ToolOutcome(
        ok=True,
        summary=summary,
        data={
            "asset": asset.model_dump(),
            "triangle_count": asset.triangle_count,
            "file_size_bytes": int(report.get("file_size_bytes", 0) or 0),
            "breps_missing_render_mesh": missing,
            "warnings": warnings,
        },
        undoable=False,
    )


def _handle_manage_scene_assets(host: CopilotHost, args: dict[str, Any]) -> ToolOutcome:
    primary_model, session, host_model = _resolve_target_model_for_scene_mutation(host)
    action = str(args.get("action") or "").strip().lower()
    if action not in ("list", "update", "remove"):
        raise ValueError("action must be one of: 'list', 'update', 'remove'.")

    if action == "list":
        assets = [a.model_dump() for a in primary_model.scene_assets]
        if not assets:
            return ToolOutcome(
                ok=True,
                summary="当前模型未挂载任何建筑场景资产。",
                data={"count": 0, "scene_assets": []},
                undoable=False,
            )
        brief = ", ".join(
            f"{a['id']}:{a['name']}({a['category']},{a['collision']},vis={a['visible']})"
            for a in assets
        )
        return ToolOutcome(
            ok=True,
            summary=f"当前模型共有 {len(assets)} 个建筑场景资产: {brief}。",
            data={"count": len(assets), "scene_assets": assets},
            undoable=False,
        )

    asset_id = str(args.get("asset_id") or "").strip()
    if not asset_id:
        raise ValueError(f"asset_id is required for action '{action}'.")

    match_idx = next(
        (idx for idx, a in enumerate(primary_model.scene_assets) if a.id == asset_id),
        None,
    )
    if match_idx is None:
        raise ValueError(f"Scene asset '{asset_id}' not found in model.")

    if action == "remove":
        removed = primary_model.scene_assets.pop(match_idx)
        _sync_scene_mutation_state(primary_model, session, host_model)
        host.notify_model_edited(f"Remove scene asset {removed.name}", full_rebuild=False)
        return ToolOutcome(
            ok=True,
            summary=(
                f"已删除建筑场景资产 '{removed.name}' ({removed.id})，"
                f"剩余 {len(primary_model.scene_assets)} 个。"
            ),
            data={
                "removed_id": removed.id,
                "remaining_count": len(primary_model.scene_assets),
            },
            undoable=False,
        )

    existing = primary_model.scene_assets[match_idx]
    updates: dict[str, Any] = {}
    if "visible" in args and args["visible"] is not None:
        updates["visible"] = bool(args["visible"])
    if "collision" in args and args["collision"] is not None:
        updates["collision"] = str(args["collision"]).strip()
    if "opacity" in args and args["opacity"] is not None:
        updates["opacity"] = float(args["opacity"])
    if "offset_xyz" in args and args["offset_xyz"] is not None:
        updates["offset_xyz"] = _coerce_offset_xyz(args["offset_xyz"])
    if "rotation_z_deg" in args and args["rotation_z_deg"] is not None:
        updates["rotation_z_deg"] = float(args["rotation_z_deg"])
    if "scale" in args and args["scale"] is not None:
        updates["scale"] = float(args["scale"])
    if "category" in args and args["category"] is not None:
        updates["category"] = str(args["category"]).strip()
    if "name" in args and args["name"] is not None:
        cleaned_name = str(args["name"]).strip()
        if cleaned_name:
            updates["name"] = cleaned_name

    if not updates:
        raise ValueError("No updatable fields provided for action 'update'.")

    merged = existing.model_dump()
    merged.update(updates)
    updated = SceneAsset.model_validate(merged)
    primary_model.scene_assets[match_idx] = updated
    _sync_scene_mutation_state(primary_model, session, host_model)
    host.notify_model_edited(f"Update scene asset {updated.name}", full_rebuild=False)
    return ToolOutcome(
        ok=True,
        summary=(
            f"已更新建筑场景资产 '{updated.name}' ({updated.id}): "
            f"{', '.join(sorted(updates.keys()))}."
        ),
        data={"asset": updated.model_dump(), "updated_fields": sorted(updates.keys())},
        undoable=False,
    )


def _resolve_scene_assets_dirs(host: CopilotHost, model: Any) -> tuple[Path, Path]:
    stem = _safe_model_stem(host, model)
    base_dir = _resolve_default_export_dir(host, stem)
    return base_dir, base_dir / f"{stem}_assets"


def _handle_generate_surrounding_scene(host: CopilotHost, args: dict[str, Any]) -> ToolOutcome:
    from structai.export import generate_surrounding_scene_for_usm

    primary_model, session, host_model = _resolve_target_model_for_scene_mutation(host)
    base_dir, assets_dir = _resolve_scene_assets_dirs(host, primary_model)

    preset = str(args.get("preset") or "city_plaza").strip()
    radius_m = float(args["radius_m"]) if args.get("radius_m") is not None else None
    tree_density = str(args.get("tree_density") or "medium").strip()
    building_density = (
        str(args["building_density"]).strip()
        if args.get("building_density") is not None
        else None
    )
    include_roads = (
        bool(args["include_roads"]) if args.get("include_roads") is not None else None
    )
    include_water = (
        bool(args["include_water"]) if args.get("include_water") is not None else None
    )
    water_side = str(args.get("water_side") or "south").strip()
    include_lamps = bool(args.get("include_lamps", True))
    include_cars = bool(args["include_cars"]) if args.get("include_cars") is not None else None
    seed = int(args.get("seed", 42))
    replace_existing = bool(args.get("replace_existing", True))

    created, rep = generate_surrounding_scene_for_usm(
        primary_model,
        assets_dir=assets_dir,
        base_dir=base_dir,
        preset=preset,
        radius_m=radius_m,
        tree_density=tree_density,
        building_density=building_density,
        include_roads=include_roads,
        include_water=include_water,
        water_side=water_side,
        include_lamps=include_lamps,
        include_cars=include_cars,
        seed=seed,
        replace_existing=replace_existing,
    )
    _sync_scene_mutation_state(primary_model, session, host_model)
    host.notify_model_edited(f"Generate surrounding scene ({preset})", full_rebuild=False)

    summary = (
        f"已围绕主体生成 '{rep['preset']}' 周边场景"
        f"（共 {len(created)} 个图层，ID={', '.join(rep['asset_ids'])}，"
        f"树木={rep['trees']}、配楼={rep['buildings']}、路灯={rep['lamps']}、"
        f"长椅={rep['benches']}、车辆={rep['cars']}、总三角面={rep['total_triangles']}），"
        "已在 3D 视口叠加并同步至游戏漫游。"
    )
    return ToolOutcome(
        ok=True,
        summary=summary,
        data={
            **rep,
            "assets": [a.model_dump() for a in created],
        },
        undoable=False,
    )


def _handle_add_scene_elements(host: CopilotHost, args: dict[str, Any]) -> ToolOutcome:
    from structai.export import add_custom_scene_elements_to_usm

    primary_model, session, host_model = _resolve_target_model_for_scene_mutation(host)
    elements = args.get("elements")
    if not isinstance(elements, list) or not elements:
        raise ValueError("elements must be a non-empty list of element specs.")

    base_dir, assets_dir = _resolve_scene_assets_dirs(host, primary_model)
    name = str(args["name"]).strip() if args.get("name") is not None else None
    seed = int(args.get("seed", 42))

    created, rep = add_custom_scene_elements_to_usm(
        primary_model,
        elements,
        assets_dir=assets_dir,
        base_dir=base_dir,
        name=name,
        seed=seed,
    )
    _sync_scene_mutation_state(primary_model, session, host_model)
    host.notify_model_edited(f"Add custom scene elements ({len(elements)})", full_rebuild=False)

    summary = (
        f"已添加自定义周边场景元素（图层 {', '.join(rep['asset_ids'])}，"
        f"三角面={rep['total_triangles']}），已同步至 3D 视口与游戏漫游。"
    )
    return ToolOutcome(
        ok=True,
        summary=summary,
        data={
            **rep,
            "assets": [a.model_dump() for a in created],
        },
        undoable=False,
    )


def register_export_tools(reg: ToolRegistry) -> None:
    """Register digital asset (GLB / OBJ / IFC) and offline HTML walkthrough export tools."""
    reg.register(
        ToolSpec(
            name="export_digital_asset",
            description=(
                "Export the active USM structural model to a 3D digital asset or BIM file: "
                "glTF 2.0 binary (`glb`), Wavefront OBJ+MTL (`obj`), or IFC4 STEP (`ifc`)."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "format": {
                        "type": "string",
                        "enum": ["glb", "obj", "ifc"],
                        "description": "导出格式：glb (glTF 2.0)、obj (Wavefront OBJ+MTL) 或 ifc (IFC4 BIM)",
                    },
                    "output_path": {
                        "type": "string",
                        "description": "可选输出文件路径；留空时默认保存到模型所在目录或工程输出目录",
                    },
                    "y_up": {
                        "type": "boolean",
                        "description": (
                            "仅 OBJ 格式生效：True 使用 Y-up (Blender/Maya)，"
                            "默认 False 为 Z-up (Rhino/CAD)"
                        ),
                    },
                    "case_name": {
                        "type": "string",
                        "description": (
                            "可选工况名称，用于 GLB 应力比热力图或 IFC 属性集，"
                            "默认取最不利包络工况"
                        ),
                    },
                },
                "required": ["format"],
            },
            risk_level="read",
            handler=_handle_export_digital_asset,
        )
    )
    reg.register(
        ToolSpec(
            name="export_walkthrough_html",
            description=(
                "Export the active USM structural model as a single self-contained offline HTML5 "
                "3D game-style walkthrough web page (.html) with embedded Three.js, GLB geometry, "
                "D/C heatmap, story teleportation, and inspection beacons."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "output_path": {
                        "type": "string",
                        "description": "可选输出 .html 文件路径；留空时默认保存为 <模型名>_walkthrough.html",
                    },
                    "case_name": {
                        "type": "string",
                        "description": "可选工况名称，用于漫游应力比热力图与巡检目标，默认取最不利包络工况",
                    },
                },
            },
            risk_level="read",
            handler=_handle_export_walkthrough_html,
        )
    )
    reg.register(
        ToolSpec(
            name="import_scene_asset",
            description=(
                "Import an architectural 3D scene asset (.3dm, .glb, .obj, or .stl) into the "
                "active USM model for VTK architectural overlay and 3D walkthrough rendering/physics."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "input_path": {
                        "type": "string",
                        "description": "源 3D 场景文件路径（支持 .3dm / .glb / .obj / .stl）",
                    },
                    "name": {
                        "type": "string",
                        "description": "可选场景资产显示名称；留空时默认取源文件名",
                    },
                    "category": {
                        "type": "string",
                        "enum": list(_SCENE_CATEGORIES),
                        "description": "建筑配景分类，默认 facade",
                    },
                    "collision": {
                        "type": "string",
                        "enum": list(_SCENE_COLLISIONS),
                        "description": (
                            "漫游物理碰撞属性：none (可穿透) / solid (阻挡碰撞) / floor (可踩踏地面)"
                        ),
                    },
                    "offset_xyz": {
                        "type": "array",
                        "items": {"type": "number"},
                        "minItems": 3,
                        "maxItems": 3,
                        "description": "USM Z-up 全局平移偏移 [dx, dy, dz]（单位 m）",
                    },
                    "rotation_z_deg": {
                        "type": "number",
                        "description": "绕 USM +Z 轴逆时针旋转角度（度）",
                    },
                    "scale": {
                        "type": "number",
                        "description": "统一缩放比例（> 0），默认 1.0",
                    },
                    "opacity": {
                        "type": "number",
                        "description": "不透明度（0.05 ~ 1.0），默认 1.0",
                    },
                    "z_up": {
                        "type": "boolean",
                        "description": "源 OBJ/STL 是否为 Z-up 坐标系，默认 True",
                    },
                },
                "required": ["input_path"],
            },
            risk_level="edit",
            handler=_handle_import_scene_asset,
        )
    )
    reg.register(
        ToolSpec(
            name="manage_scene_assets",
            description=(
                "List, update properties (visibility, collision, opacity, transform, category, name), "
                "or remove mounted architectural scene assets on the active USM model."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["list", "update", "remove"],
                        "description": "操作类型：list（列出）、update（更新属性）或 remove（删除）",
                    },
                    "asset_id": {
                        "type": "string",
                        "description": "目标场景资产 ID（如 SA1）；update 与 remove 必填",
                    },
                    "visible": {
                        "type": "boolean",
                        "description": "是否在 3D 视口和漫游中显示",
                    },
                    "collision": {
                        "type": "string",
                        "enum": list(_SCENE_COLLISIONS),
                        "description": "漫游物理碰撞属性：none / solid / floor",
                    },
                    "opacity": {
                        "type": "number",
                        "description": "不透明度（0.05 ~ 1.0）",
                    },
                    "offset_xyz": {
                        "type": "array",
                        "items": {"type": "number"},
                        "minItems": 3,
                        "maxItems": 3,
                        "description": "USM Z-up 全局平移偏移 [dx, dy, dz]（单位 m）",
                    },
                    "rotation_z_deg": {
                        "type": "number",
                        "description": "绕 USM +Z 轴逆时针旋转角度（度）",
                    },
                    "scale": {
                        "type": "number",
                        "description": "统一缩放比例（> 0）",
                    },
                    "category": {
                        "type": "string",
                        "enum": list(_SCENE_CATEGORIES),
                        "description": "建筑配景分类",
                    },
                    "name": {
                        "type": "string",
                        "description": "场景资产显示名称",
                    },
                },
                "required": ["action"],
            },
            risk_level="edit",
            handler=_handle_manage_scene_assets,
        )
    )
    reg.register(
        ToolSpec(
            name="generate_surrounding_scene",
            description=(
                "Procedurally generate a complete surrounding game/architectural environment "
                "(grounds, roads, plaza, optional water basin, context buildings, trees/sakura, "
                "streetlamps, benches, cars) around the active structural or Rhino model."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "preset": {
                        "type": "string",
                        "enum": [
                            "city_plaza",
                            "campus_park",
                            "industrial_park",
                            "waterfront",
                            "sakura_garden",
                        ],
                        "description": (
                            "场景预设：city_plaza（城市广场+道路+周边建筑）、campus_park（校园公园）、"
                            "industrial_park（工业园区）、waterfront（滨水景观）、sakura_garden（樱花庭院）"
                        ),
                    },
                    "radius_m": {
                        "type": "number",
                        "description": "场地半径 (m)，留空时按主体建筑尺寸自适应",
                    },
                    "tree_density": {
                        "type": "string",
                        "enum": ["low", "medium", "high"],
                        "description": "绿化树木密度：low / medium / high，默认 medium",
                    },
                    "building_density": {
                        "type": "string",
                        "enum": ["none", "sparse", "medium", "dense"],
                        "description": "周边参考配楼密度：none / sparse / medium / dense",
                    },
                    "include_roads": {
                        "type": "boolean",
                        "description": "是否生成周边市政道路与车道线",
                    },
                    "include_water": {
                        "type": "boolean",
                        "description": "是否生成滨水湖池/景观水体",
                    },
                    "water_side": {
                        "type": "string",
                        "enum": ["south", "north", "east", "west"],
                        "description": "水体方位：south / north / east / west，默认 south",
                    },
                    "include_lamps": {
                        "type": "boolean",
                        "description": "是否布置路灯，默认 True",
                    },
                    "include_cars": {
                        "type": "boolean",
                        "description": "是否在道路上布置车辆配景",
                    },
                    "seed": {
                        "type": "integer",
                        "description": "随机种子，用于可复现的配楼与树木形态",
                    },
                    "replace_existing": {
                        "type": "boolean",
                        "description": "是否替换此前生成的 '[环境]' 图层（保留手动导入的模型），默认 True",
                    },
                },
            },
            risk_level="edit",
            handler=_handle_generate_surrounding_scene,
        )
    )
    reg.register(
        ToolSpec(
            name="add_scene_elements",
            description=(
                "Add custom surrounding scene elements (buildings, trees, sakura_tree, pine_tree, "
                "roads, plazas, lawns, water basins, streetlamps, benches, cars, walls) using either "
                "relative side placement or explicit USM coordinates."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "elements": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "kind": {
                                    "type": "string",
                                    "enum": [
                                        "building",
                                        "tree",
                                        "sakura_tree",
                                        "pine_tree",
                                        "road",
                                        "plaza",
                                        "water",
                                        "lawn",
                                        "streetlamp",
                                        "bench",
                                        "car",
                                        "wall",
                                    ],
                                    "description": "元素类型",
                                },
                                "side": {
                                    "type": "string",
                                    "enum": ["south", "north", "east", "west", "around"],
                                    "description": "相对主体建筑方位（未给具体坐标时使用），默认 south",
                                },
                                "distance_m": {
                                    "type": "number",
                                    "description": "距离主体建筑外缘的距离 (m)，默认 12",
                                },
                                "x": {"type": "number", "description": "中心点 X (m)"},
                                "y": {"type": "number", "description": "中心点 Y (m)"},
                                "z": {"type": "number", "description": "地面标高 Z (m)"},
                                "x0": {"type": "number"},
                                "y0": {"type": "number"},
                                "x1": {"type": "number"},
                                "y1": {"type": "number"},
                                "width_m": {"type": "number", "description": "X 向宽度 (m)"},
                                "depth_m": {"type": "number", "description": "Y 向进深 (m)"},
                                "height_m": {"type": "number", "description": "高度 (m)"},
                                "yaw_deg": {"type": "number", "description": "朝向角度（度）"},
                                "count": {
                                    "type": "integer",
                                    "description": "成排数量（如一排樱花树/路灯）",
                                },
                                "spacing_m": {"type": "number", "description": "成排间距 (m)"},
                            },
                            "required": ["kind"],
                        },
                        "description": "要添加的周边场景元素列表",
                    },
                    "name": {
                        "type": "string",
                        "description": "可选图层显示名称",
                    },
                    "seed": {
                        "type": "integer",
                        "description": "随机种子",
                    },
                },
                "required": ["elements"],
            },
            risk_level="edit",
            handler=_handle_add_scene_elements,
        )
    )


__all__ = ["register_export_tools"]
