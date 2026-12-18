"""Point, line, and area load editing mixin for ``ModelEditSession``."""

from __future__ import annotations

from typing import Literal

from structai.usm import AreaLoad, LineLoad, LoadPattern, PointLoad, SlabLineLoad

from .edits import (
    _AreaLoadEdit,
    _as_line_values,
    _as_vec6,
    _LineLoadEdit,
    _LoadEdit,
    _SlabLineLoadEdit,
    _WallLoadsBatchEdit,
)


class EditorLoadsMixin:
    """Point, line, and area load assignment and clearing commands."""

    def _resolve_or_create_pattern(self, pattern: str) -> tuple[str, LoadPattern | None]:
        pat_clean = pattern.strip() or "DEAD"
        if any(lp.id == pat_clean for lp in self.model.load_patterns):
            return pat_clean, None
        low = pat_clean.lower()
        ptype: Literal["dead", "live", "wind", "seismic", "other"] = (
            "dead"
            if "dead" in low
            else "live"
            if "live" in low
            else "wind"
            if "wind" in low
            else "seismic"
            if ("eq" in low or "seis" in low)
            else "other"
        )
        sw = (
            1.0
            if ptype == "dead"
            and not any(lp.type == "dead" and lp.self_weight_factor > 0.0 for lp in self.model.load_patterns)
            else 0.0
        )
        return pat_clean, LoadPattern(id=pat_clean, type=ptype, self_weight_factor=sw)

    def add_point_load(
        self,
        node_id: str,
        pattern: str,
        forces: tuple[float, ...] | list[float],
        *,
        replace_existing: bool = False,
    ) -> int:
        """Add or update a nodal ``PointLoad`` (kN / kN*m), creating ``pattern`` if absent."""
        if not any(n.id == node_id for n in self.model.nodes):
            raise ValueError(f"Node '{node_id}' does not exist in model.")
        pat_clean, new_pattern = self._resolve_or_create_pattern(pattern)
        vec6 = _as_vec6(forces)

        removed: list[tuple[int, PointLoad]] = []
        if replace_existing:
            removed = [
                (index, pl)
                for index, pl in enumerate(self.model.loads.point)
                if pl.node_id == node_id and pl.pattern == pat_clean
            ]

        load = PointLoad(node_id=node_id, pattern=pat_clean, forces=vec6)
        self._record(
            _LoadEdit(
                label=f"Add point load on {node_id} ({pat_clean})",
                removed=removed,
                added=[load],
                added_pattern=new_pattern,
            )
        )
        return len(self.model.loads.point)

    def clear_node_loads(self, node_id: str, pattern: str | None = None) -> int:
        """Remove point loads on ``node_id`` (optionally filtered by ``pattern``)."""
        removed = [
            (index, pl)
            for index, pl in enumerate(self.model.loads.point)
            if pl.node_id == node_id and (pattern is None or pl.pattern == pattern)
        ]
        if not removed:
            return 0
        self._record(
            _LoadEdit(
                label=f"Clear {len(removed)} point load(s) on {node_id}",
                removed=removed,
            )
        )
        return len(removed)

    def add_line_load(
        self,
        member_id: str,
        pattern: str,
        *,
        load_type: str = "force",
        direction: str = "global_z",
        values: tuple[float, ...] | list[float] | float = (0.0, 0.0),
        start_ratio: float = 0.0,
        end_ratio: float = 1.0,
        replace_existing: bool = False,
    ) -> int:
        """Add or update a member ``LineLoad`` (kN/m), creating ``pattern`` if absent."""
        if not any(m.id == member_id for m in self.model.members):
            raise ValueError(f"Member '{member_id}' does not exist in model.")
        if load_type.strip().lower() not in {"force", "moment"}:
            raise ValueError(f"Unsupported line load_type '{load_type}'. Expected 'force' or 'moment'.")
        dist_i = float(start_ratio)
        dist_j = float(end_ratio)
        if not (0.0 <= dist_i <= dist_j <= 1.0):
            raise ValueError(f"Invalid line load ratios: start_ratio={dist_i}, end_ratio={dist_j}")

        pat_clean, new_pattern = self._resolve_or_create_pattern(pattern)
        val_i, val_j = _as_line_values(values)
        dir_clean = direction.strip() or "global_z"

        removed: list[tuple[int, LineLoad]] = []
        if replace_existing:
            removed = [
                (index, ll)
                for index, ll in enumerate(self.model.loads.line)
                if ll.member_id == member_id and ll.pattern == pat_clean
            ]

        load = LineLoad(
            member_id=member_id,
            pattern=pat_clean,
            direction=dir_clean,
            val_i=val_i,
            val_j=val_j,
            dist_i=dist_i,
            dist_j=dist_j,
        )
        self._record(
            _LineLoadEdit(
                label=f"Add line load on {member_id} ({pat_clean})",
                removed=removed,
                added=[load],
                added_pattern=new_pattern,
            )
        )
        return len(self.model.loads.line)

    def clear_member_loads(self, member_id: str, pattern: str | None = None) -> int:
        """Remove line loads on ``member_id`` (optionally filtered by ``pattern``)."""
        removed = [
            (index, ll)
            for index, ll in enumerate(self.model.loads.line)
            if ll.member_id == member_id and (pattern is None or ll.pattern == pattern)
        ]
        if not removed:
            return 0
        self._record(
            _LineLoadEdit(
                label=f"Clear {len(removed)} line load(s) on {member_id}",
                removed=removed,
            )
        )
        return len(removed)

    def add_area_load(
        self,
        area_id: str,
        pattern: str,
        *,
        direction: str = "gravity",
        value: float = 0.0,
        replace_existing: bool = False,
    ) -> int:
        """Add or update an ``AreaLoad`` (kN/m^2) on ``area_id``, creating ``pattern`` if absent."""
        if not any(a.id == area_id for a in self.model.areas):
            raise ValueError(f"Area '{area_id}' does not exist in model.")
        pat_clean, new_pattern = self._resolve_or_create_pattern(pattern)
        dir_clean = direction.strip() or "gravity"

        removed: list[tuple[int, AreaLoad]] = []
        if replace_existing:
            removed = [
                (index, al)
                for index, al in enumerate(self.model.loads.area)
                if al.area_id == area_id and al.pattern == pat_clean
            ]

        load = AreaLoad(
            area_id=area_id,
            pattern=pat_clean,
            direction=dir_clean,
            value=float(value),
        )
        self._record(
            _AreaLoadEdit(
                label=f"Add area load on {area_id} ({pat_clean})",
                removed=removed,
                added=[load],
                added_pattern=new_pattern,
            )
        )
        return len(self.model.loads.area)

    def clear_area_loads(self, area_id: str, pattern: str | None = None) -> int:
        """Remove area loads on ``area_id`` (optionally filtered by ``pattern``)."""
        removed = [
            (index, al)
            for index, al in enumerate(self.model.loads.area)
            if al.area_id == area_id and (pattern is None or al.pattern == pattern)
        ]
        if not removed:
            return 0
        self._record(
            _AreaLoadEdit(
                label=f"Clear {len(removed)} area load(s) on {area_id}",
                removed=removed,
            )
        )
        return len(removed)

    def add_slab_line_load(
        self,
        area_id: str,
        pattern: str,
        p1: tuple[float, float],
        p2: tuple[float, float],
        val_kn_m: float,
        *,
        width_m: float = 0.2,
        direction: str = "gravity",
        source_tag: str = "",
    ) -> int:
        """Add one ``SlabLineLoad`` (kN/m) on ``area_id``, creating ``pattern`` if absent."""
        if not any(a.id == area_id for a in self.model.areas):
            raise ValueError(f"Area '{area_id}' does not exist in model.")
        pat_clean, new_pattern = self._resolve_or_create_pattern(pattern)
        load = SlabLineLoad(
            area_id=area_id,
            pattern=pat_clean,
            direction=direction.strip() or "gravity",
            p1=(float(p1[0]), float(p1[1])),
            p2=(float(p2[0]), float(p2[1])),
            val_i=float(val_kn_m),
            val_j=float(val_kn_m),
            width=max(0.01, float(width_m)),
            source_tag=source_tag,
        )
        self._record(
            _SlabLineLoadEdit(
                label=f"Add slab line load on {area_id} ({pat_clean})",
                added=[load],
                added_pattern=new_pattern,
            )
        )
        return len(self.model.loads.slab_line)

    def apply_arch_wall_loads(
        self,
        line_loads: list[LineLoad],
        slab_line_loads: list[SlabLineLoad],
        *,
        pattern: str = "DEAD",
        replace_source_tag: str | None = "arch_wall_auto",
        scope_member_ids: set[str] | None = None,
        scope_area_ids: set[str] | None = None,
    ) -> tuple[int, int]:
        """Atomically replace/append auto wall loads on beams and slabs with single undo step."""
        pat_clean, new_pattern = self._resolve_or_create_pattern(pattern)
        removed_line: list[tuple[int, LineLoad]] = []
        removed_slab_line: list[tuple[int, SlabLineLoad]] = []
        if replace_source_tag:
            removed_line = [
                (i, ll)
                for i, ll in enumerate(self.model.loads.line)
                if ll.source_tag == replace_source_tag
                and (scope_member_ids is None or ll.member_id in scope_member_ids)
            ]
            removed_slab_line = [
                (i, sl)
                for i, sl in enumerate(self.model.loads.slab_line)
                if sl.source_tag == replace_source_tag
                and (scope_area_ids is None or sl.area_id in scope_area_ids)
            ]

        valid_mids = {m.id for m in self.model.members}
        valid_aids = {a.id for a in self.model.areas}
        clean_line = [
            ll.model_copy(update={"pattern": pat_clean})
            for ll in line_loads
            if ll.member_id in valid_mids
        ]
        clean_slab = [
            sl.model_copy(update={"pattern": pat_clean})
            for sl in slab_line_loads
            if sl.area_id in valid_aids
        ]
        if not removed_line and not removed_slab_line and not clean_line and not clean_slab:
            return (0, 0)

        self._record(
            _WallLoadsBatchEdit(
                label=f"建筑墙自动导荷: 梁{len(clean_line)}段, 板{len(clean_slab)}段",
                removed_line=removed_line,
                added_line=clean_line,
                removed_slab_line=removed_slab_line,
                added_slab_line=clean_slab,
                added_pattern=new_pattern,
            )
        )
        return (len(clean_line), len(clean_slab))
