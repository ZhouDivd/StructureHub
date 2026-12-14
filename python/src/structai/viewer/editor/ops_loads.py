"""Point, line, and area load editing mixin for ``ModelEditSession``."""

from __future__ import annotations

from typing import Literal

from structai.usm import AreaLoad, LineLoad, LoadPattern, PointLoad

from .edits import (
    _AreaLoadEdit,
    _as_line_values,
    _as_vec6,
    _LineLoadEdit,
    _LoadEdit,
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
        return pat_clean, LoadPattern(id=pat_clean, type=ptype, self_weight_factor=0.0)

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
