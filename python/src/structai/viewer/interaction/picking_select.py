"""Picking, Window/Crossing box selection, pick masks, and multi-selection state."""

from __future__ import annotations

from typing import Any

import numpy as np

from structai.usm.naming import area_section_label
from structai.viewer.state import PickEvent


def _infer_actor_kind(actor_name: str) -> str:
    lowered = actor_name.lower()
    if lowered.startswith("scene_asset_"):
        return "scene_asset"
    if "node" in lowered:
        return "node"
    if "member" in lowered or "solid" in lowered or "line" in lowered or "diagram" in lowered:
        return "member"
    if "area" in lowered:
        return "area"
    return actor_name


def _point_in_polygon_2d(px: float, py: float, poly: list[tuple[float, float]]) -> bool:
    """Ray-casting 2D point-in-polygon test."""
    n = len(poly)
    if n < 3:
        return False
    inside = False
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > py) != (yj > py):
            denom = yj - yi
            if abs(denom) > 1e-12:
                x_hit = xi + (py - yi) * (xj - xi) / denom
                if px < x_hit:
                    inside = not inside
        j = i
    return inside


def _role_str(val: Any) -> str:
    raw = getattr(val, "value", val)
    return str(raw or "").strip().lower()


def _import_optional(module_name: str) -> Any | None:
    try:
        return __import__(module_name, fromlist=["*"])
    except ImportError:
        return None


class PickingSelectMixin:
    """Pick masks, VTK cell/node picking, Window/Crossing box selection, and selection queries."""

    _VALID_PICK_MASKS = frozenset(
        {
            "all",
            "node",
            "member",
            "area",
            "column",
            "beam",
            "brace",
            "truss",
            "slab",
            "wall",
            "scene_asset",
        }
    )
    _point_in_polygon_2d = staticmethod(_point_in_polygon_2d)

    def set_pick_mask(self, mask: str) -> None:
        """Set active viewport pick/box-select mask filter."""
        normalized = str(mask or "").strip().lower()
        resolved = normalized if normalized in self._VALID_PICK_MASKS else "all"
        self._pick_mask = resolved
        if hasattr(self, "log_message"):
            self.log_message(f"Pick mask set to '{resolved}'.")

    def get_pick_mask(self) -> str:
        """Return active viewport pick/box-select mask filter."""
        return str(getattr(self, "_pick_mask", "all")).lower()

    def _pick_scene_asset_at_display_pos(
        self, x: float, y: float
    ) -> tuple[Any, tuple[float, float, float]] | None:
        model = getattr(self, "_model", None)
        renderer = getattr(getattr(self, "plotter", None), "renderer", None)
        if model is None or renderer is None or not getattr(model, "scene_assets", None):
            return None
        actors = getattr(renderer, "actors", {}) or {}
        candidates: list[tuple[str, Any, Any]] = []
        for asset in model.scene_assets:
            if not asset.visible:
                continue
            aname = f"scene_asset_{asset.id}"
            act = actors.get(aname)
            if act is not None:
                candidates.append((aname, act, asset))
        if not candidates:
            return None

        from vtkmodules.vtkRenderingCore import vtkCellPicker

        picker = vtkCellPicker()
        picker.SetTolerance(0.01)
        picker.PickFromListOn()
        for _name, act, _asset in candidates:
            picker.AddPickList(act)
        if not picker.Pick(float(x), float(y), 0.0, renderer):
            return None
        hit_actor = picker.GetActor()
        if hit_actor is None:
            return None
        for _name, act, asset in candidates:
            if act is hit_actor or act == hit_actor:
                world_pt = tuple(float(v) for v in picker.GetPickPosition())
                return asset, (world_pt[0], world_pt[1], world_pt[2])
        return None

    def _build_scene_asset_pick_event(
        self, asset: Any, world_point: tuple[float, float, float] | None = None
    ) -> PickEvent:
        if world_point is None:
            b = self._scene_asset_world_bounds(asset.id)
            if b is not None:
                world_point = (0.5 * (b[0] + b[1]), 0.5 * (b[2] + b[3]), 0.5 * (b[4] + b[5]))
        return PickEvent(
            object_type="scene_asset",
            object_id=asset.id,
            label=asset.name,
            role=str(asset.category),
            section_id=str(asset.collision),
            material_id=str(asset.source_format or "glb").upper(),
            story="场景配景",
            world_point=world_point,
            metrics={
                "triangles": int(asset.triangle_count),
                "offset_x_m": round(float(asset.offset_xyz[0]), 3),
                "offset_y_m": round(float(asset.offset_xyz[1]), 3),
                "offset_z_m": round(float(asset.offset_xyz[2]), 3),
                "rot_z_deg": round(float(asset.rotation_z_deg), 2),
                "scale": round(float(asset.scale), 3),
            },
        )

    @staticmethod
    def _seg_intersects_rect(
        x0: float,
        y0: float,
        x1: float,
        y1: float,
        xmin: float,
        ymin: float,
        xmax: float,
        ymax: float,
    ) -> bool:
        """Liang-Barsky 2D segment-vs-rectangle intersection test (exact for Crossing select)."""
        dx = x1 - x0
        dy = y1 - y0
        t0, t1 = 0.0, 1.0
        for p, q in (
            (-dx, x0 - xmin),
            (dx, xmax - x0),
            (-dy, y0 - ymin),
            (dy, ymax - y0),
        ):
            if abs(p) < 1e-12:
                if q < 0.0:
                    return False
            else:
                t = q / p
                if p < 0.0:
                    if t > t1:
                        return False
                    if t > t0:
                        t0 = t
                else:
                    if t < t0:
                        return False
                    if t < t1:
                        t1 = t
        return t0 <= t1

    def _box_select_display_rect(
        self,
        x0: float,
        y0: float,
        x1: float,
        y1: float,
        *,
        crossing: bool = False,
        multi: bool = False,
    ) -> list[tuple[str, str]]:
        """Window (left->right) or Crossing (right->left) box selection in VTK display coords."""
        if self._model is None:
            return []
        xmin, xmax = min(float(x0), float(x1)), max(float(x0), float(x1))
        ymin, ymax = min(float(y0), float(y1)), max(float(y0), float(y1))
        renderer = self.plotter.renderer

        node_screen: dict[str, tuple[float, float, float]] = {}
        for n in self._model.nodes:
            renderer.SetWorldPoint(float(n.xyz[0]), float(n.xyz[1]), float(n.xyz[2]), 1.0)
            renderer.WorldToDisplay()
            dp = renderer.GetDisplayPoint()
            node_screen[n.id] = (float(dp[0]), float(dp[1]), float(dp[2]))

        def _in_rect(pt: tuple[float, float, float]) -> bool:
            return xmin <= pt[0] <= xmax and ymin <= pt[1] <= ymax and 0.0 <= pt[2] <= 1.0

        mask = str(getattr(self, "_pick_mask", "all")).lower()
        hits: list[tuple[str, str]] = []
        if self._scene is not None:
            if mask in {"all", "node"} and getattr(self._options, "show_nodes", False):
                for nid, pt in node_screen.items():
                    if _in_rect(pt):
                        hits.append(("node", nid))

            if mask in {"all", "member", "column", "beam", "brace", "truss"}:
                rendered_mids = set(getattr(self._scene, "member_ids_rendered", ()))
                for m in self._model.members:
                    if m.id not in rendered_mids:
                        continue
                    if mask in {"column", "beam", "brace", "truss"}:
                        if _role_str(getattr(m, "role", "")) != mask:
                            continue
                    p1 = node_screen.get(m.i_node)
                    p2 = node_screen.get(m.j_node)
                    if p1 is None or p2 is None:
                        continue
                    in1, in2 = _in_rect(p1), _in_rect(p2)
                    if crossing:
                        if in1 or in2 or self._seg_intersects_rect(
                            p1[0], p1[1], p2[0], p2[1], xmin, ymin, xmax, ymax
                        ):
                            hits.append(("member", m.id))
                    else:
                        if in1 and in2:
                            hits.append(("member", m.id))

            if mask in {"all", "area", "slab", "wall"}:
                rendered_aids = set(getattr(self._scene, "area_ids_rendered", ()))
                cx, cy = 0.5 * (xmin + xmax), 0.5 * (ymin + ymax)
                for a in self._model.areas:
                    if a.id not in rendered_aids:
                        continue
                    atype = _role_str(getattr(a, "type", "slab")) or "slab"
                    if mask in {"slab", "wall"} and atype != mask:
                        continue
                    poly = [node_screen[nid] for nid in a.node_ids if nid in node_screen]
                    if len(poly) < 3:
                        continue
                    if crossing:
                        poly_2d = [(p[0], p[1]) for p in poly]
                        n_pts = len(poly)
                        edge_hit = any(
                            self._seg_intersects_rect(
                                poly[k][0],
                                poly[k][1],
                                poly[(k + 1) % n_pts][0],
                                poly[(k + 1) % n_pts][1],
                                xmin,
                                ymin,
                                xmax,
                                ymax,
                            )
                            for k in range(n_pts)
                        )
                        if any(_in_rect(p) for p in poly) or edge_hit or _point_in_polygon_2d(
                            cx, cy, poly_2d
                        ):
                            hits.append(("area", a.id))
                    else:
                        if all(_in_rect(p) for p in poly):
                            hits.append(("area", a.id))

        if (mask == "scene_asset" or (mask == "all" and not hits)) and getattr(
            self, "_show_scene_assets_overlay", True
        ):
            for asset in getattr(self._model, "scene_assets", []):
                if not asset.visible:
                    continue
                if mask == "all" and str(asset.category) == "terrain":
                    continue
                b = self._scene_asset_world_bounds(asset.id)
                if b is None:
                    continue
                corners_disp: list[tuple[float, float, float]] = []
                for wx in (b[0], b[1]):
                    for wy in (b[2], b[3]):
                        for wz in (b[4], b[5]):
                            renderer.SetWorldPoint(wx, wy, wz, 1.0)
                            renderer.WorldToDisplay()
                            dp = renderer.GetDisplayPoint()
                            corners_disp.append((float(dp[0]), float(dp[1]), float(dp[2])))
                if crossing:
                    c_xs = [p[0] for p in corners_disp]
                    c_ys = [p[1] for p in corners_disp]
                    overlaps_box = not (
                        max(c_xs) < xmin or min(c_xs) > xmax or max(c_ys) < ymin or min(c_ys) > ymax
                    )
                    if any(_in_rect(p) for p in corners_disp) or overlaps_box:
                        hits.append(("scene_asset", asset.id))
                else:
                    if all(_in_rect(p) for p in corners_disp):
                        hits.append(("scene_asset", asset.id))

        if hits:
            result = self.set_selection(hits, append=multi)
            mode_zh = "窗交(绿框)" if crossing else "窗选(蓝框)"
            self.log_message(f"{mode_zh}选中 {len(hits)} 个对象，当前共选 {len(result)} 个。")
            return result
        if not multi:
            self.clear_selection()
        return []

    def _pick_at_display_pos(self, x: float, y: float, *, multi: bool = False) -> PickEvent | None:
        """Priority-pick node (screen-accurate) -> member -> area -> scene_asset at ``(x, y)``."""
        if self._model is None:
            return None
        picking_mod = _import_optional("structai.viewer.picking")

        from vtkmodules.vtkRenderingCore import vtkCellPicker

        renderer = self.plotter.renderer
        actors = getattr(renderer, "actors", {}) or {}

        def _try_pick_cell(
            actor_names: tuple[str, ...],
            *,
            tolerance: float = 0.012,
        ) -> tuple[str, int, tuple[float, float, float], float] | None:
            candidates = [(name, actors[name]) for name in actor_names if name in actors]
            if not candidates:
                return None
            picker = vtkCellPicker()
            picker.SetTolerance(tolerance)
            picker.PickFromListOn()
            for _name, act in candidates:
                picker.AddPickList(act)
            if not picker.Pick(float(x), float(y), 0.0, renderer):
                return None
            hit_actor = picker.GetActor()
            if hit_actor is None:
                return None
            matched_name = ""
            for name, act in candidates:
                if act is hit_actor or act == hit_actor:
                    matched_name = name
                    break
            if not matched_name:
                matched_name = candidates[0][0]
            kind = _infer_actor_kind(matched_name)
            idx = picker.GetCellId()
            if idx is None or int(idx) < 0:
                return None
            if matched_name in ("member_concrete", "member_steel", "member_other"):
                mat_key = matched_name.split("_", 1)[1]
                batches = getattr(self._scene, "member_solids_by_material", None) or {}
                batch_ds = batches.get(mat_key)
                if batch_ds is not None and "member_index" in getattr(batch_ds, "cell_data", {}):
                    arr = batch_ds.cell_data["member_index"]
                    if 0 <= int(idx) < len(arr):
                        mem_idx = int(arr[int(idx)])
                        ms = getattr(self._scene, "member_solids", None)
                        if ms is not None and "member_index" in getattr(ms, "cell_data", {}):
                            ms_arr = np.asarray(ms.cell_data["member_index"])
                            pos = int(np.argmax(ms_arr == mem_idx))
                            if len(ms_arr) > 0 and int(ms_arr[pos]) == mem_idx:
                                idx = pos
            world_pt = tuple(float(v) for v in picker.GetPickPosition())
            renderer.SetWorldPoint(world_pt[0], world_pt[1], world_pt[2], 1.0)
            renderer.WorldToDisplay()
            hit_z = float(renderer.GetDisplayPoint()[2])
            return kind, int(idx), world_pt, hit_z

        mask = str(getattr(self, "_pick_mask", "all")).lower()
        allow_node = mask in {"all", "node"}
        allow_member = mask in {"all", "member", "column", "beam", "brace", "truss"}
        allow_area = mask in {"all", "area", "slab", "wall"}
        allow_scene = mask in {"all", "scene_asset"}

        hit: tuple[str, int, tuple[float, float, float]] | None = None
        if (
            self._scene is not None
            and picking_mod is not None
            and hasattr(picking_mod, "resolve_pick_from_cell")
        ):
            cell_hit: tuple[str, int, tuple[float, float, float], float] | None = None
            if allow_member:
                cand = _try_pick_cell(
                    ("member_primary", "member_concrete", "member_steel", "member_other", "diagram_mesh"),
                    tolerance=0.012,
                )
                if cand is not None:
                    if mask in {"column", "beam", "brace", "truss"}:
                        evt_chk = picking_mod.resolve_pick_from_cell(
                            self._model,
                            self._scene,
                            cand[0],
                            cand[1],
                            world_point=cand[2],
                            case_name=self._options.case_name,
                        )
                        mem = next(
                            (m for m in self._model.members if m.id == evt_chk.object_id),
                            None,
                        )
                        if mem is not None and _role_str(getattr(mem, "role", "")) == mask:
                            cell_hit = cand
                    else:
                        cell_hit = cand
            if cell_hit is None and allow_area:
                cand = _try_pick_cell(("area_surface",), tolerance=0.008)
                if cand is not None:
                    if mask in {"slab", "wall"}:
                        evt_chk = picking_mod.resolve_pick_from_cell(
                            self._model,
                            self._scene,
                            cand[0],
                            cand[1],
                            world_point=cand[2],
                            case_name=self._options.case_name,
                        )
                        area = next(
                            (a for a in self._model.areas if a.id == evt_chk.object_id),
                            None,
                        )
                        atype = (_role_str(getattr(area, "type", "slab")) or "slab") if area else ""
                        if area is not None and atype == mask:
                            cell_hit = cand
                    else:
                        cell_hit = cand

            # Screen-pixel node pick: works with show_nodes=True (11.5px) or False (8.5px)
            show_nodes = bool(getattr(self._options, "show_nodes", False))
            interactor_w = getattr(self.plotter, "interactor", None)
            has_dpr = interactor_w is not None and hasattr(interactor_w, "devicePixelRatioF")
            dpr = float(interactor_w.devicePixelRatioF()) if has_dpr else 1.0
            node_px_tol = (11.5 if show_nodes else 8.5) * max(1.0, dpr)

            best_node_idx: int | None = None
            best_node_dist = node_px_tol
            best_node_xyz: tuple[float, float, float] | None = None
            best_node_z = 1.0

            if allow_node:
                node_ids_rendered = self._scene.node_ids_rendered
                node_map = {n.id: n for n in self._model.nodes}
                for idx, nid in enumerate(node_ids_rendered):
                    node = node_map.get(nid)
                    if node is None:
                        continue
                    nx, ny, nz = float(node.xyz[0]), float(node.xyz[1]), float(node.xyz[2])
                    renderer.SetWorldPoint(nx, ny, nz, 1.0)
                    renderer.WorldToDisplay()
                    dp = renderer.GetDisplayPoint()
                    sx, sy, sz = float(dp[0]), float(dp[1]), float(dp[2])
                    if not (0.0 <= sz <= 1.0):
                        continue
                    dist = float(np.hypot(sx - float(x), sy - float(y)))
                    if dist <= best_node_dist:
                        if (
                            best_node_idx is None
                            or dist < best_node_dist - 1.5
                            or sz < best_node_z
                        ):
                            best_node_idx = idx
                            best_node_dist = dist
                            best_node_xyz = (nx, ny, nz)
                            best_node_z = sz

            use_node = False
            if best_node_idx is not None and best_node_xyz is not None:
                if cell_hit is None:
                    use_node = True
                else:
                    cell_kind, _cell_idx, cell_world, cell_z = cell_hit
                    not_occluded = best_node_z <= (cell_z + 0.02)
                    if show_nodes:
                        use_node = not_occluded
                    elif cell_kind == "member":
                        d3 = float(
                            np.linalg.norm(
                                np.asarray(cell_world, dtype=float)
                                - np.asarray(best_node_xyz, dtype=float)
                            )
                        )
                        use_node = not_occluded and d3 <= 0.40
                    else:
                        use_node = not_occluded and best_node_dist <= 6.5 * max(1.0, dpr)

            if use_node and best_node_idx is not None and best_node_xyz is not None:
                hit = ("node", best_node_idx, best_node_xyz)
            elif cell_hit is not None:
                hit = (cell_hit[0], cell_hit[1], cell_hit[2])

        if hit is not None and picking_mod is not None and self._scene is not None:
            actor_kind, cell_or_point, world_pt = hit
            evt = picking_mod.resolve_pick_from_cell(
                self._model,
                self._scene,
                actor_kind,
                cell_or_point,
                world_point=world_pt,
                case_name=self._options.case_name,
            )
        elif allow_scene and getattr(self, "_show_scene_assets_overlay", True):
            sa_hit = self._pick_scene_asset_at_display_pos(x, y)
            if sa_hit is None:
                if not multi:
                    self.clear_selection()
                return None
            hit_asset, world_pt = sa_hit
            evt = self._build_scene_asset_pick_event(hit_asset, world_pt)
        else:
            if not multi:
                self.clear_selection()
            return None

        self.handle_pick_event(evt, multi=multi)
        if len(self._selected_objects) > 1:
            self.set_selection(self._selected_objects, append=False)
        elif self._selected_objects:
            self._render_selection_highlights()
        else:
            try:
                self.plotter.remove_actor("focus_highlight")
                self.plotter.render()
            except Exception:
                pass
        return evt

    def _update_selection_badge(self) -> None:
        n = len(self._selected_objects)
        if hasattr(self, "workbench_panel") and hasattr(self.workbench_panel, "selection_count_label"):
            self.workbench_panel.selection_count_label.setText(f"已选: {n}")
        if hasattr(self, "status_selection_label"):
            self.status_selection_label.setText(f"已选 {n} 项" if n else "未选择")
        if hasattr(self, "hud_selection_chip"):
            if n > 0:
                self.hud_selection_chip.setText(f"已选 {n} 项")
                self.hud_selection_chip.show()
            else:
                self.hud_selection_chip.hide()
            if hasattr(self, "_reposition_overlays"):
                self._reposition_overlays()

    def clear_selection(self) -> None:
        """Clear all selected structural objects and remove 3D highlight."""
        self._selected_objects = []
        self._selected_object = None
        self._last_pick = PickEvent()
        for lbl in self.pick_labels.values():
            lbl.setText("-")
        self._update_selection_badge()
        if hasattr(self, "floating_inspector"):
            self.floating_inspector.set_context_kind("none")
            self.floating_inspector.hide_card()
        if hasattr(self, "inspector_panel"):
            self.inspector_panel.clear_selection()
        if hasattr(self, "_reposition_overlays"):
            self._reposition_overlays()
        if hasattr(self, "results_table_panel"):
            self.results_table_panel.select_members([])
        try:
            self.plotter.remove_actor("focus_highlight")
            self.plotter.render()
        except Exception:
            pass
        self.statusBar().showMessage("已清空选择 / Selection cleared")
        if hasattr(self, "_sync_selection_filter_bar"):
            self._sync_selection_filter_bar()

    def get_selection_breakdown(self) -> dict[str, Any]:
        """Return role counts and section breakdown for currently selected objects."""
        sel = list(getattr(self, "_selected_objects", []) or [])
        counts: dict[str, int] = {
            "column": 0,
            "beam": 0,
            "brace": 0,
            "slab": 0,
            "wall": 0,
            "node": 0,
            "other": 0,
        }
        sections: dict[str, int] = {}
        model = getattr(self, "_model", None)
        member_map = {m.id: m for m in model.members} if model is not None else {}
        area_map = {a.id: a for a in model.areas} if model is not None else {}

        for otype, oid in sel:
            if otype == "node":
                counts["node"] += 1
            elif otype == "member":
                mem = member_map.get(oid)
                if mem is not None:
                    role = _role_str(getattr(mem, "role", ""))
                    bucket = role if role in {"column", "beam", "brace"} else "other"
                    counts[bucket] += 1
                    sec = str(getattr(mem, "section_id", "") or "").strip()
                    if sec:
                        sections[sec] = sections.get(sec, 0) + 1
                else:
                    counts["other"] += 1
            elif otype == "area":
                area = area_map.get(oid)
                if area is not None:
                    atype = _role_str(getattr(area, "type", "slab")) or "slab"
                    bucket = atype if atype in {"slab", "wall"} else "other"
                    counts[bucket] += 1
                    sec = area_section_label(area)
                    if sec:
                        sections[sec] = sections.get(sec, 0) + 1
                else:
                    counts["other"] += 1
            else:
                counts["other"] += 1

        return {"total": len(sel), "counts": counts, "sections": sections}

    def filter_selection(
        self,
        *,
        roles: set[str] | None = None,
        section_id: str | None = None,
    ) -> list[tuple[str, str]]:
        """Narrow current selection by role bucket(s) and/or section label."""
        sel = list(getattr(self, "_selected_objects", []) or [])
        norm_roles = {str(r).strip().lower() for r in roles if str(r).strip()} if roles is not None else None
        target_sec = section_id.strip() if section_id is not None else None

        model = getattr(self, "_model", None)
        member_map = {m.id: m for m in model.members} if model is not None else {}
        area_map = {a.id: a for a in model.areas} if model is not None else {}

        filtered: list[tuple[str, str]] = []
        for otype, oid in sel:
            raw_role = ""
            item_role = "other"
            item_sec = ""
            if otype == "node":
                item_role = "node"
            elif otype == "member":
                mem = member_map.get(oid)
                if mem is not None:
                    raw_role = _role_str(getattr(mem, "role", ""))
                    item_role = raw_role if raw_role in {"column", "beam", "brace"} else "other"
                    item_sec = str(getattr(mem, "section_id", "") or "").strip()
            elif otype == "area":
                area = area_map.get(oid)
                if area is not None:
                    atype = _role_str(getattr(area, "type", "slab")) or "slab"
                    raw_role = atype
                    item_role = atype if atype in {"slab", "wall"} else "other"
                    item_sec = area_section_label(area)

            if norm_roles is not None and item_role not in norm_roles and raw_role not in norm_roles:
                continue
            if target_sec and item_sec != target_sec:
                continue
            filtered.append((otype, oid))

        return self.set_selection(filtered, append=False)

    def select_same_section(self) -> list[tuple[str, str]]:
        """Select all members and areas sharing section ID(s) with the current selection."""
        model = getattr(self, "_model", None)
        sel = list(getattr(self, "_selected_objects", []) or [])
        if model is None or not sel:
            if hasattr(self, "log_message"):
                self.log_message("请先选中构件后再按同截面全选。")
            return []

        member_map = {m.id: m for m in model.members}
        area_map = {a.id: a for a in model.areas}
        target_secs: set[str] = set()
        for otype, oid in sel:
            if otype == "member":
                mem = member_map.get(oid)
                if mem is not None:
                    sec = str(getattr(mem, "section_id", "") or "").strip()
                    if sec:
                        target_secs.add(sec)
            elif otype == "area":
                area = area_map.get(oid)
                if area is not None:
                    sec = area_section_label(area)
                    if sec:
                        target_secs.add(sec)

        if not target_secs:
            if hasattr(self, "log_message"):
                self.log_message("请先选中构件后再按同截面全选。")
            return []

        matches: list[tuple[str, str]] = []
        for m in model.members:
            if str(getattr(m, "section_id", "") or "").strip() in target_secs:
                matches.append(("member", m.id))
        for a in model.areas:
            if area_section_label(a) in target_secs:
                matches.append(("area", a.id))

        result = self.set_selection(matches, append=False) if matches else []
        if hasattr(self, "log_message"):
            secs_txt = ", ".join(sorted(target_secs))
            self.log_message(f"按同截面全选：共选中 {len(result)} 个构件 ({secs_txt})。")
        return result

    def set_selection(
        self,
        items: list[tuple[str, str]],
        *,
        append: bool = False,
        toggle: bool = False,
    ) -> list[tuple[str, str]]:
        """Update the active multi-selection set, 3D highlight, inspector, and table."""
        current: list[tuple[str, str]] = list(self._selected_objects) if (append or toggle) else []
        for pair in items:
            otype, oid = str(pair[0]), str(pair[1])
            if not otype or not oid or otype == "none":
                continue
            key = (otype, oid)
            if toggle and key in current:
                current.remove(key)
            elif key not in current:
                current.append(key)

        self._selected_objects = current
        self._selected_object = current[-1] if current else None
        self._update_selection_badge()

        if not current:
            self.clear_selection()
            return []

        mids = [oid for otype, oid in current if otype == "member"]
        if hasattr(self, "results_table_panel"):
            self.results_table_panel.select_members(mids)

        sa_ids = [oid for otype, oid in current if otype == "scene_asset"]
        if (
            sa_ids
            and hasattr(self, "scene_assets_panel")
            and self.scene_assets_panel is not None
        ):
            self.scene_assets_panel.select_asset(sa_ids[-1], emit_signal=False)

        if len(current) > 1:
            n_m = sum(1 for t, _ in current if t == "member")
            n_n = sum(1 for t, _ in current if t == "node")
            n_a = sum(1 for t, _ in current if t == "area")
            n_sa = len(sa_ids)
            parts = []
            if n_m:
                parts.append(f"{n_m} 杆件")
            if n_n:
                parts.append(f"{n_n} 节点")
            if n_a:
                parts.append(f"{n_a} 面")
            if n_sa:
                parts.append(f"{n_sa} 场景体块")
            summary = f"已多选 {len(current)} 个对象 ({', '.join(parts)})"
            self.pick_labels["id"].setText(summary)
            self.pick_labels["role"].setText("Multi-Selection")
            self.pick_labels["story"].setText("-")
            self.pick_labels["section"].setText("-")
            self.pick_labels["material"].setText("-")
            self.pick_labels["coords"].setText("-")
            preview = ", ".join(oid for _, oid in current[:8])
            if len(current) > 8:
                preview += f" ... (+{len(current) - 8})"
            self.pick_labels["metrics"].setText(preview)
            self.statusBar().showMessage(summary)
        elif sa_ids and self._model is not None:
            asset = next((a for a in self._model.scene_assets if a.id == sa_ids[0]), None)
            if asset is not None:
                self.pick_labels["id"].setText(f"{asset.id} ({asset.name})")
                self.pick_labels["role"].setText(str(asset.category))
                self.pick_labels["story"].setText("场景配景")
                self.pick_labels["section"].setText(str(asset.collision))
                self.pick_labels["material"].setText(str(asset.source_format or "glb").upper())
                ox, oy, oz = asset.offset_xyz
                self.pick_labels["coords"].setText(f"偏移 ({ox:.2f}, {oy:.2f}, {oz:.2f}) m")
                self.pick_labels["metrics"].setText(
                    f"triangles: {asset.triangle_count}\nrot_z_deg: {asset.rotation_z_deg:.1f}"
                )

        self._render_selection_highlights()
        if hasattr(self, "_sync_selection_filter_bar"):
            self._sync_selection_filter_bar()
        return list(self._selected_objects)
