"""Pure-Python USM interactive editing session with Undo/Redo and validation.

History is stored as *incremental patches* (command objects that know how to
apply and revert themselves) instead of full-model deep copies.  Every entry
therefore costs O(number of touched objects) memory rather than O(model), which
keeps large models (10^5 members) editable with a 40-step history.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from structai.usm import (
    Area,
    AreaLoad,
    LineLoad,
    LoadPattern,
    LocalAxes,
    Material,
    Member,
    Node,
    PointLoad,
    Section,
    UsmModel,
    compute_csi_axes,
    parse_section,
    resolve_section_spec,
    save_usm,
    validate_usm,
)

_AREA_THICK_SHORT_RE = re.compile(r"^(\d+(?:\.\d+)?)\s*(mm|m)?$", re.IGNORECASE)

Dof6 = tuple[bool, bool, bool, bool, bool, bool]

RESTRAINT_PRESETS: dict[str, Dof6] = {
    "FIXED": (True, True, True, True, True, True),
    "PINNED": (True, True, True, False, False, False),
    "ROLLER_Z": (False, False, True, False, False, False),
    "FREE": (False, False, False, False, False, False),
}

RELEASE_PRESETS: dict[str, tuple[Dof6, Dof6]] = {
    "FIXED_FIXED": (
        (False, False, False, False, False, False),
        (False, False, False, False, False, False),
    ),
    "PIN_PIN": (
        (False, False, False, False, True, True),
        (False, False, False, False, True, True),
    ),
    "PIN_I": (
        (False, False, False, False, True, True),
        (False, False, False, False, False, False),
    ),
    "PIN_J": (
        (False, False, False, False, False, False),
        (False, False, False, False, True, True),
    ),
}

_VALID_ROLES = {"column", "beam", "brace", "truss", "other"}
_INITIAL_STATE = object()


def _copy_model_for_undo(model: UsmModel) -> UsmModel:
    """Deep-copy structural definition while sharing heavy ``results``."""
    copied = model.model_copy(update={"results": None}).model_copy(deep=True)
    return copied.model_copy(update={"results": model.results})


def _as_dof6(values: tuple[bool, ...] | list[bool]) -> Dof6:
    if len(values) != 6:
        raise ValueError(f"Expected 6 DOF flags, got {len(values)}")
    return (
        bool(values[0]),
        bool(values[1]),
        bool(values[2]),
        bool(values[3]),
        bool(values[4]),
        bool(values[5]),
    )


def _as_vec6(values: tuple[float, ...] | list[float]) -> tuple[float, float, float, float, float, float]:
    if len(values) == 3:
        return (float(values[0]), float(values[1]), float(values[2]), 0.0, 0.0, 0.0)
    if len(values) == 6:
        return tuple(float(v) for v in values)  # type: ignore[return-value]
    raise ValueError(f"Expected 3 or 6 force components, got {len(values)}")


def _as_line_values(values: tuple[float, ...] | list[float] | float | int) -> tuple[float, float]:
    if isinstance(values, (int, float)) and not isinstance(values, bool):
        val = float(values)
        return (val, val)
    if len(values) == 1:
        val = float(values[0])
        return (val, val)
    if len(values) == 2:
        return (float(values[0]), float(values[1]))
    raise ValueError(f"Expected 1 or 2 line-load values, got {len(values)}")


def _apply_model_snapshot(target: UsmModel, source: UsmModel) -> None:
    """Mutate ``target`` fields in-place from a deep copy of ``source``."""
    snap = source.model_copy(deep=True)
    target.meta = snap.meta
    target.materials = snap.materials
    target.sections = snap.sections
    target.nodes = snap.nodes
    target.members = snap.members
    target.areas = snap.areas
    target.load_patterns = snap.load_patterns
    target.loads = snap.loads
    target.combinations = snap.combinations
    target.analysis_options = snap.analysis_options
    target.results = snap.results


# ----------------------------------------------------------------------
# Incremental edit commands
# ----------------------------------------------------------------------
@dataclass
class _Edit:
    """Base command: holds only the objects it actually touched."""

    label: str

    def apply(self, model: UsmModel) -> None:  # pragma: no cover - overridden
        raise NotImplementedError

    def revert(self, model: UsmModel) -> None:  # pragma: no cover - overridden
        raise NotImplementedError

    @property
    def weight(self) -> int:
        """Approximate number of touched objects (used by history statistics)."""
        return 1


@dataclass
class _IndexedSwap(_Edit):
    """Replace objects at fixed list indices (used for members / nodes)."""

    collection: str = "members"
    items: list[tuple[int, Any, Any]] = field(default_factory=list)
    added_section: Section | None = None
    removed_section: Section | None = None

    def _target(self, model: UsmModel) -> list[Any]:
        if self.collection == "members":
            return model.members
        if self.collection == "areas":
            return model.areas
        return model.nodes

    def apply(self, model: UsmModel) -> None:
        target = self._target(model)
        for index, _old, new in self.items:
            target[index] = new
        if self.added_section is not None:
            model.sections.append(self.added_section)

    def revert(self, model: UsmModel) -> None:
        target = self._target(model)
        for index, old, _new in self.items:
            target[index] = old
        if self.added_section is not None:
            model.sections = [
                s for s in model.sections if s.id != self.added_section.id
            ]
        if self.removed_section is not None:
            model.sections.append(self.removed_section)

    @property
    def weight(self) -> int:
        return len(self.items) + (1 if self.added_section is not None else 0)


@dataclass
class _LoadEdit(_Edit):
    """Add/remove nodal point loads (and optionally a freshly created pattern)."""

    removed: list[tuple[int, PointLoad]] = field(default_factory=list)
    added: list[PointLoad] = field(default_factory=list)
    added_pattern: LoadPattern | None = None

    def apply(self, model: UsmModel) -> None:
        if self.added_pattern is not None:
            model.load_patterns.append(self.added_pattern)
        if self.removed:
            drop = {id(pl) for _index, pl in self.removed}
            model.loads.point = [pl for pl in model.loads.point if id(pl) not in drop]
        model.loads.point.extend(self.added)

    def revert(self, model: UsmModel) -> None:
        if self.added:
            drop = {id(pl) for pl in self.added}
            model.loads.point = [pl for pl in model.loads.point if id(pl) not in drop]
        for index, load in sorted(self.removed, key=lambda item: item[0]):
            model.loads.point.insert(min(index, len(model.loads.point)), load)
        if self.added_pattern is not None:
            model.load_patterns = [
                lp for lp in model.load_patterns if lp.id != self.added_pattern.id
            ]

    @property
    def weight(self) -> int:
        return len(self.removed) + len(self.added) + (1 if self.added_pattern else 0)


@dataclass
class _LineLoadEdit(_Edit):
    """Add/remove member line loads (and optionally a freshly created pattern)."""

    removed: list[tuple[int, LineLoad]] = field(default_factory=list)
    added: list[LineLoad] = field(default_factory=list)
    added_pattern: LoadPattern | None = None

    def apply(self, model: UsmModel) -> None:
        if self.added_pattern is not None:
            model.load_patterns.append(self.added_pattern)
        if self.removed:
            drop = {id(ll) for _index, ll in self.removed}
            model.loads.line = [ll for ll in model.loads.line if id(ll) not in drop]
        model.loads.line.extend(self.added)

    def revert(self, model: UsmModel) -> None:
        if self.added:
            drop = {id(ll) for ll in self.added}
            model.loads.line = [ll for ll in model.loads.line if id(ll) not in drop]
        for index, load in sorted(self.removed, key=lambda item: item[0]):
            model.loads.line.insert(min(index, len(model.loads.line)), load)
        if self.added_pattern is not None:
            model.load_patterns = [
                lp for lp in model.load_patterns if lp.id != self.added_pattern.id
            ]

    @property
    def weight(self) -> int:
        return len(self.removed) + len(self.added) + (1 if self.added_pattern else 0)


@dataclass
class _AreaLoadEdit(_Edit):
    """Add/remove slab/wall area loads (and optionally a freshly created pattern)."""

    removed: list[tuple[int, AreaLoad]] = field(default_factory=list)
    added: list[AreaLoad] = field(default_factory=list)
    added_pattern: LoadPattern | None = None

    def apply(self, model: UsmModel) -> None:
        if self.added_pattern is not None:
            model.load_patterns.append(self.added_pattern)
        if self.removed:
            drop = {id(al) for _index, al in self.removed}
            model.loads.area = [al for al in model.loads.area if id(al) not in drop]
        model.loads.area.extend(self.added)

    def revert(self, model: UsmModel) -> None:
        if self.added:
            drop = {id(al) for al in self.added}
            model.loads.area = [al for al in model.loads.area if id(al) not in drop]
        for index, load in sorted(self.removed, key=lambda item: item[0]):
            model.loads.area.insert(min(index, len(model.loads.area)), load)
        if self.added_pattern is not None:
            model.load_patterns = [
                lp for lp in model.load_patterns if lp.id != self.added_pattern.id
            ]

    @property
    def weight(self) -> int:
        return len(self.removed) + len(self.added) + (1 if self.added_pattern else 0)


@dataclass
class _ModelSwapEdit(_Edit):
    """Whole-model replacement that mutates ``session.model`` fields in-place."""

    old_model: UsmModel
    new_model: UsmModel

    def apply(self, model: UsmModel) -> None:
        _apply_model_snapshot(model, self.new_model)

    def revert(self, model: UsmModel) -> None:
        _apply_model_snapshot(model, self.old_model)

    @property
    def weight(self) -> int:
        return max(
            1,
            len(self.old_model.nodes)
            + len(self.old_model.members)
            + len(self.new_model.nodes)
            + len(self.new_model.members),
        )


@dataclass
class _DeleteMembersEdit(_Edit):
    """Member deletion together with the line loads that died with them."""

    members: list[tuple[int, Any]] = field(default_factory=list)
    line_loads: list[tuple[int, Any]] = field(default_factory=list)
    member_ids: set[str] = field(default_factory=set)

    def apply(self, model: UsmModel) -> None:
        model.members = [m for m in model.members if m.id not in self.member_ids]
        model.loads.line = [
            ll for ll in model.loads.line if ll.member_id not in self.member_ids
        ]

    def revert(self, model: UsmModel) -> None:
        for index, member in sorted(self.members, key=lambda item: item[0]):
            model.members.insert(min(index, len(model.members)), member)
        for index, load in sorted(self.line_loads, key=lambda item: item[0]):
            model.loads.line.insert(min(index, len(model.loads.line)), load)

    @property
    def weight(self) -> int:
        return len(self.members) + len(self.line_loads)


@dataclass
class _GeometryPatchEdit(_Edit):
    """Incremental patch for node/member/area geometry edits (move, add, split, delete)."""

    node_swaps: list[tuple[int, Node, Node]] = field(default_factory=list)
    member_swaps: list[tuple[int, Member, Member]] = field(default_factory=list)
    area_swaps: list[tuple[int, Area, Area]] = field(default_factory=list)
    added_nodes: list[Node] = field(default_factory=list)
    removed_nodes: list[tuple[int, Node]] = field(default_factory=list)
    added_members: list[Member] = field(default_factory=list)
    removed_members: list[tuple[int, Member]] = field(default_factory=list)
    added_areas: list[Area] = field(default_factory=list)
    removed_areas: list[tuple[int, Area]] = field(default_factory=list)
    removed_point_loads: list[tuple[int, PointLoad]] = field(default_factory=list)
    removed_line_loads: list[tuple[int, Any]] = field(default_factory=list)
    added_section: Section | None = None
    added_sections: list[Section] = field(default_factory=list)
    added_materials: list[Material] = field(default_factory=list)

    def apply(self, model: UsmModel) -> None:
        model.materials.extend(self.added_materials)
        if self.added_section is not None:
            model.sections.append(self.added_section)
        model.sections.extend(self.added_sections)
        for index, _old, new in self.node_swaps:
            model.nodes[index] = new
        for index, _old, new in self.member_swaps:
            model.members[index] = new
        for index, _old, new in self.area_swaps:
            model.areas[index] = new
        if self.removed_nodes:
            drop_n = {n.id for _i, n in self.removed_nodes}
            model.nodes = [n for n in model.nodes if n.id not in drop_n]
        if self.removed_members:
            drop_m = {m.id for _i, m in self.removed_members}
            model.members = [m for m in model.members if m.id not in drop_m]
        if self.removed_areas:
            drop_a = {a.id for _i, a in self.removed_areas}
            model.areas = [a for a in model.areas if a.id not in drop_a]
        if self.removed_point_loads:
            drop_pl = {id(pl) for _i, pl in self.removed_point_loads}
            model.loads.point = [pl for pl in model.loads.point if id(pl) not in drop_pl]
        if self.removed_line_loads:
            drop_ll = {id(ll) for _i, ll in self.removed_line_loads}
            model.loads.line = [ll for ll in model.loads.line if id(ll) not in drop_ll]
        model.nodes.extend(self.added_nodes)
        model.members.extend(self.added_members)
        model.areas.extend(self.added_areas)

    def revert(self, model: UsmModel) -> None:
        if self.added_areas:
            drop_a = {a.id for a in self.added_areas}
            model.areas = [a for a in model.areas if a.id not in drop_a]
        if self.added_members:
            drop_m = {m.id for m in self.added_members}
            model.members = [m for m in model.members if m.id not in drop_m]
        if self.added_nodes:
            drop_n = {n.id for n in self.added_nodes}
            model.nodes = [n for n in model.nodes if n.id not in drop_n]
        for index, load in sorted(self.removed_line_loads, key=lambda item: item[0]):
            model.loads.line.insert(min(index, len(model.loads.line)), load)
        for index, load in sorted(self.removed_point_loads, key=lambda item: item[0]):
            model.loads.point.insert(min(index, len(model.loads.point)), load)
        for index, area in sorted(self.removed_areas, key=lambda item: item[0]):
            model.areas.insert(min(index, len(model.areas)), area)
        for index, member in sorted(self.removed_members, key=lambda item: item[0]):
            model.members.insert(min(index, len(model.members)), member)
        for index, node in sorted(self.removed_nodes, key=lambda item: item[0]):
            model.nodes.insert(min(index, len(model.nodes)), node)
        for index, old, _new in self.area_swaps:
            model.areas[index] = old
        for index, old, _new in self.member_swaps:
            model.members[index] = old
        for index, old, _new in self.node_swaps:
            model.nodes[index] = old
        if self.added_sections:
            drop_s = {s.id for s in self.added_sections}
            model.sections = [s for s in model.sections if s.id not in drop_s]
        if self.added_section is not None:
            model.sections = [s for s in model.sections if s.id != self.added_section.id]
        if self.added_materials:
            drop_mat = {mt.id for mt in self.added_materials}
            model.materials = [mt for mt in model.materials if mt.id not in drop_mat]

    @property
    def weight(self) -> int:
        return (
            len(self.node_swaps)
            + len(self.member_swaps)
            + len(self.area_swaps)
            + len(self.added_nodes)
            + len(self.removed_nodes)
            + len(self.added_members)
            + len(self.removed_members)
            + len(self.added_areas)
            + len(self.removed_areas)
            + len(self.removed_point_loads)
            + len(self.removed_line_loads)
            + len(self.added_sections)
            + len(self.added_materials)
            + (1 if self.added_section is not None else 0)
        )


class ModelEditSession:
    """Transactional in-memory editor for a ``UsmModel`` with Undo/Redo history."""

    def __init__(
        self,
        model: UsmModel,
        *,
        max_history: int = 40,
        max_model_swaps: int = 6,
    ) -> None:
        self.model: UsmModel = model.model_copy(deep=True)
        self.max_history = max(1, int(max_history))
        self.max_model_swaps = max(1, int(max_model_swaps))
        self.undo_stack: list[_Edit] = []
        self.redo_stack: list[_Edit] = []
        self.history_labels: list[str] = []
        self._saved_edit_marker: object = _INITIAL_STATE
        self._saved_evicted: bool = False
        self._last_undo_label: str | None = None
        self._last_redo_label: str | None = None

    def mark_saved(self) -> None:
        """Record the current edit stack tip as the clean saved state."""
        self._saved_edit_marker = self.undo_stack[-1] if self.undo_stack else _INITIAL_STATE
        self._saved_evicted = False

    @property
    def is_dirty(self) -> bool:
        """Return ``True`` when the model differs from the last saved marker."""
        if self._saved_evicted:
            return True
        current_marker: object = self.undo_stack[-1] if self.undo_stack else _INITIAL_STATE
        return current_marker is not self._saved_edit_marker

    @property
    def dirty(self) -> bool:
        """Backwards-compatible alias for :attr:`is_dirty`."""
        return self.is_dirty

    # ------------------------------------------------------------------
    # History
    # ------------------------------------------------------------------
    @property
    def can_undo(self) -> bool:
        return len(self.undo_stack) > 0

    @property
    def can_redo(self) -> bool:
        return len(self.redo_stack) > 0

    @property
    def undo_label(self) -> str | None:
        """Label of the edit that :meth:`undo` would revert."""
        return self.undo_stack[-1].label if self.undo_stack else None

    @property
    def redo_label(self) -> str | None:
        """Label of the edit that :meth:`redo` would re-apply."""
        return self.redo_stack[-1].label if self.redo_stack else None

    def history_stats(self) -> dict[str, int]:
        """Report entry counts and touched-object budget (no model copies involved)."""
        return {
            "undo_entries": len(self.undo_stack),
            "redo_entries": len(self.redo_stack),
            "touched_objects": sum(e.weight for e in self.undo_stack)
            + sum(e.weight for e in self.redo_stack),
            "max_history": self.max_history,
        }

    def _record(self, edit: _Edit) -> None:
        edit.apply(self.model)
        self.undo_stack.append(edit)
        self.history_labels.append(edit.label)
        if len(self.undo_stack) > self.max_history:
            evicted = self.undo_stack.pop(0)
            if self.history_labels:
                self.history_labels.pop(0)
            if evicted is self._saved_edit_marker or self._saved_edit_marker is _INITIAL_STATE:
                self._saved_evicted = True
        while (
            sum(1 for item in self.undo_stack if isinstance(item, _ModelSwapEdit))
            > self.max_model_swaps
        ):
            for idx, item in enumerate(self.undo_stack):
                if isinstance(item, _ModelSwapEdit):
                    evicted = self.undo_stack.pop(idx)
                    if idx < len(self.history_labels):
                        self.history_labels.pop(idx)
                    if (
                        evicted is self._saved_edit_marker
                        or self._saved_edit_marker is _INITIAL_STATE
                    ):
                        self._saved_evicted = True
                    break
        self.redo_stack.clear()

    def undo(self) -> bool:
        """Revert the most recent edit; returns ``True`` if history changed."""
        if not self.undo_stack:
            return False
        edit = self.undo_stack.pop()
        edit.revert(self.model)
        self.redo_stack.append(edit)
        self._last_undo_label = edit.label
        if self.history_labels:
            self.history_labels.pop()
        return True

    def redo(self) -> bool:
        """Re-apply the most recently undone edit; returns ``True`` if history changed."""
        if not self.redo_stack:
            return False
        edit = self.redo_stack.pop()
        edit.apply(self.model)
        self.undo_stack.append(edit)
        self.history_labels.append(edit.label)
        self._last_redo_label = edit.label
        return True

    # ------------------------------------------------------------------
    # Editing commands
    # ------------------------------------------------------------------
    def _swap_members(
        self,
        label: str,
        targets: set[str],
        **updates: Any,
    ) -> int:
        items: list[tuple[int, Any, Any]] = []
        for index, member in enumerate(self.model.members):
            if member.id in targets:
                items.append((index, member, member.model_copy(update=updates)))
        if not items:
            return 0
        self._record(_IndexedSwap(label=label, collection="members", items=items))
        return len(items)

    def assign_member_section(
        self,
        member_ids: list[str],
        section_spec: str,
        *,
        material_id: str | None = None,
    ) -> int:
        """Assign an existing section ID or newly parsed GB section spec to ``member_ids``."""
        targets = set(member_ids)
        if not targets:
            return 0
        spec_clean = section_spec.strip()
        if not spec_clean:
            raise ValueError("Section specification cannot be empty.")
        spec_clean = resolve_section_spec(spec_clean, [s.id for s in self.model.sections])

        matched_existing = any(s.id == spec_clean for s in self.model.sections)
        if matched_existing:
            new_sec = None
            target_sec_id = spec_clean
        else:
            default_mat = material_id or (
                self.model.materials[0].id if self.model.materials else "Q355"
            )
            parsed = parse_section(spec_clean, default_mat)
            if not any(s.id == parsed.id for s in self.model.sections):
                new_sec = parsed
            else:
                new_sec = None
            target_sec_id = parsed.id

        items: list[tuple[int, Any, Any]] = []
        for index, member in enumerate(self.model.members):
            if member.id in targets:
                items.append((index, member, member.model_copy(update={"section_id": target_sec_id})))
        if not items:
            return 0
        self._record(
            _IndexedSwap(
                label=f"Assign section {target_sec_id} ({len(items)} members)",
                collection="members",
                items=items,
                added_section=new_sec,
            )
        )
        return len(items)

    def assign_area_section(
        self,
        area_ids: list[str],
        section_spec: str,
        *,
        thickness_m: float | None = None,
        material_id: str | None = None,
    ) -> int:
        """Assign a slab/wall section (or numeric thickness shorthand) to ``area_ids``."""
        targets = set(area_ids)
        if not targets:
            return 0
        spec_clean = section_spec.strip()
        if not spec_clean:
            raise ValueError("Section specification cannot be empty.")

        matched_areas = [
            (index, area) for index, area in enumerate(self.model.areas) if area.id in targets
        ]
        if not matched_areas:
            return 0

        dominant_type = (matched_areas[0][1].type or "slab").strip().lower()
        default_mat = material_id or (
            matched_areas[0][1].material_id
            or (self.model.materials[0].id if self.model.materials else "C30")
        )

        new_sec: Section | None = None
        resolved_thick = float(thickness_m) if thickness_m is not None else None
        resolved_mat = material_id

        existing = next(
            (s for s in self.model.sections if s.id.strip().lower() == spec_clean.lower()),
            None,
        )
        if existing is not None:
            target_sec_id = existing.id
            if resolved_thick is None:
                dim_t = float(existing.dims.get("thickness") or existing.dims.get("t") or 0.0)
                if dim_t > 0.0:
                    resolved_thick = dim_t
            if resolved_mat is None and existing.material_id:
                resolved_mat = existing.material_id
        else:
            parse_token = spec_clean
            num_m = _AREA_THICK_SHORT_RE.match(spec_clean)
            if num_m:
                val = float(num_m.group(1))
                unit = (num_m.group(2) or "").lower()
                t_m = val / 1000.0 if (unit == "mm" or (not unit and val > 5.0)) else val
                prefix = "WALL" if dominant_type == "wall" else "SLAB"
                parse_token = f"{prefix}_{int(round(t_m * 1000))}"
            parsed = parse_section(parse_token, default_mat)
            if resolved_thick is None:
                dim_t = float(parsed.dims.get("thickness") or parsed.dims.get("t") or 0.0)
                if dim_t > 0.0:
                    resolved_thick = dim_t
            dup = next((s for s in self.model.sections if s.id == parsed.id), None)
            if dup is None:
                new_sec = parsed
            target_sec_id = parsed.id

        items: list[tuple[int, Any, Any]] = []
        for index, area in matched_areas:
            updates: dict[str, Any] = {"section_id": target_sec_id}
            if resolved_thick is not None and resolved_thick > 0.0:
                updates["thickness"] = resolved_thick
            if resolved_mat:
                updates["material_id"] = resolved_mat
            items.append((index, area, area.model_copy(update=updates)))

        self._record(
            _IndexedSwap(
                label=f"Assign area section {target_sec_id} ({len(items)} areas)",
                collection="areas",
                items=items,
                added_section=new_sec,
            )
        )
        return len(items)

    def assign_member_role(
        self,
        member_ids: list[str],
        role: Literal["column", "beam", "brace", "truss", "other"] | str,
    ) -> int:
        """Assign structural role to ``member_ids``."""
        role_norm = role.strip().lower()
        if role_norm not in _VALID_ROLES:
            raise ValueError(f"Unsupported member role '{role}'. Expected one of {sorted(_VALID_ROLES)}")
        targets = set(member_ids)
        return self._swap_members(f"Assign role {role_norm}", targets, role=role_norm)

    def assign_member_releases(
        self,
        member_ids: list[str],
        releases_i: tuple[bool, ...] | list[bool],
        releases_j: tuple[bool, ...] | list[bool],
    ) -> int:
        """Assign 6-DOF end releases ``[U1,U2,U3,R1,R2,R3]`` to ``member_ids``."""
        ri = _as_dof6(releases_i)
        rj = _as_dof6(releases_j)
        targets = set(member_ids)
        return self._swap_members(
            "Assign releases", targets, releases_i=ri, releases_j=rj
        )

    def set_member_alignment(
        self,
        member_ids: list[str],
        *,
        cardinal_point: int | None = None,
        beta: float | None = None,
        offset_local: tuple[float, float, float] | None = None,
    ) -> int:
        """Assign cardinal point, roll angle ``beta`` (deg), and/or offset to ``member_ids``."""
        targets = set(member_ids)
        if not targets or (
            cardinal_point is None and beta is None and offset_local is None
        ):
            return 0
        if cardinal_point is not None and not (1 <= int(cardinal_point) <= 11):
            raise ValueError(f"cardinal_point must be in 1..11, got {cardinal_point}")
        node_pos = {n.id: n.xyz for n in self.model.nodes} if beta is not None else {}
        items: list[tuple[int, Any, Any]] = []
        for index, member in enumerate(self.model.members):
            if member.id not in targets:
                continue
            updates: dict[str, Any] = {}
            if cardinal_point is not None:
                updates["cardinal_point"] = int(cardinal_point)
            if beta is not None:
                beta_val = float(beta)
                updates["beta"] = beta_val
                p_i = node_pos.get(member.i_node)
                p_j = node_pos.get(member.j_node)
                if p_i is not None and p_j is not None:
                    updates["local_axes"] = self._compute_axes_for_endpoints(
                        p_i, p_j, beta=beta_val
                    )
            if offset_local is not None:
                updates["offset_local"] = (
                    float(offset_local[0]),
                    float(offset_local[1]),
                    float(offset_local[2]),
                )
            items.append((index, member, member.model_copy(update=updates)))
        if not items:
            return 0
        self._record(
            _IndexedSwap(
                label=f"Set alignment ({len(items)} members)",
                collection="members",
                items=items,
            )
        )
        return len(items)

    def assign_node_restraint(
        self,
        node_ids: list[str],
        restraint: tuple[bool, ...] | list[bool],
    ) -> int:
        """Assign 6-DOF support restraints ``[U1,U2,U3,R1,R2,R3]`` to ``node_ids``."""
        rest = _as_dof6(restraint)
        targets = set(node_ids)
        items: list[tuple[int, Any, Any]] = []
        for index, node in enumerate(self.model.nodes):
            if node.id in targets:
                items.append((index, node, node.model_copy(update={"restraint": rest})))
        if not items:
            return 0
        self._record(
            _IndexedSwap(
                label=f"Assign restraint ({len(items)} nodes)",
                collection="nodes",
                items=items,
            )
        )
        return len(items)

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

    def replace_model(
        self,
        new_model: UsmModel,
        label: str = "Scripted model update",
    ) -> None:
        """Replace ``self.model`` contents in-place so references stay valid and Undo reverts."""
        self._record(
            _ModelSwapEdit(
                label=label,
                old_model=_copy_model_for_undo(self.model),
                new_model=_copy_model_for_undo(new_model),
            )
        )

    def delete_members(self, member_ids: list[str]) -> int:
        """Delete ``member_ids`` and associated line loads."""
        targets = set(member_ids)
        members = [
            (index, m) for index, m in enumerate(self.model.members) if m.id in targets
        ]
        if not members:
            return 0
        line_loads = [
            (index, ll)
            for index, ll in enumerate(self.model.loads.line)
            if ll.member_id in targets
        ]
        self._record(
            _DeleteMembersEdit(
                label=f"Delete {len(members)} member(s)",
                members=members,
                line_loads=line_loads,
                member_ids=targets,
            )
        )
        return len(members)

    def delete_areas(self, area_ids: list[str], *, prune_orphan_nodes: bool = True) -> int:
        """Delete ``area_ids`` (walls/slabs) and optionally prune orphaned corner nodes."""
        targets = set(area_ids)
        removed_areas = [(i, a) for i, a in enumerate(self.model.areas) if a.id in targets]
        if not removed_areas:
            return 0
        removed_nodes: list[tuple[int, Node]] = []
        removed_point_loads: list[tuple[int, PointLoad]] = []
        if prune_orphan_nodes:
            cand_nids: set[str] = {
                nid for _i, area in removed_areas for nid in area.node_ids
            }
            still_used: set[str] = set()
            for m in self.model.members:
                still_used.add(m.i_node)
                still_used.add(m.j_node)
            for a in self.model.areas:
                if a.id not in targets:
                    still_used.update(a.node_ids)
            for pl in self.model.loads.point:
                still_used.add(pl.node_id)
            orphan_nids = cand_nids - still_used
            if orphan_nids:
                removed_nodes = [
                    (i, n) for i, n in enumerate(self.model.nodes) if n.id in orphan_nids
                ]
        self.commit_geometry_patch(
            label=f"Delete {len(removed_areas)} area(s)",
            removed_areas=removed_areas,
            removed_nodes=removed_nodes,
            removed_point_loads=removed_point_loads,
        )
        return len(removed_areas)

    # ------------------------------------------------------------------
    # Geometry edits (nodes & members)
    # ------------------------------------------------------------------
    def _next_unique_id(self, prefix: str, existing: set[str]) -> str:
        idx = len(existing) + 1
        while f"{prefix}{idx}" in existing:
            idx += 1
        return f"{prefix}{idx}"

    def _compute_axes_for_endpoints(
        self,
        p_i: tuple[float, float, float],
        p_j: tuple[float, float, float],
        beta: float = 0.0,
    ) -> LocalAxes:
        axes = compute_csi_axes(p_i, p_j, beta_deg=beta)
        if isinstance(axes, LocalAxes):
            return axes
        if isinstance(axes, dict):
            return LocalAxes(**axes)
        e1, e2, e3 = axes
        return LocalAxes(
            e1=(float(e1[0]), float(e1[1]), float(e1[2])),
            e2=(float(e2[0]), float(e2[1]), float(e2[2])),
            e3=(float(e3[0]), float(e3[1]), float(e3[2])),
        )

    def move_node(
        self,
        node_id: str,
        xyz: tuple[float, float, float],
    ) -> bool:
        """Move ``node_id`` to ``xyz`` (m) and recompute incident members' CSI local axes."""
        new_xyz = (float(xyz[0]), float(xyz[1]), float(xyz[2]))
        node_idx = next((i for i, n in enumerate(self.model.nodes) if n.id == node_id), -1)
        if node_idx < 0:
            raise ValueError(f"Node '{node_id}' does not exist in model.")
        old_node = self.model.nodes[node_idx]
        new_node = old_node.model_copy(update={"xyz": new_xyz})

        node_pos = {n.id: n.xyz for n in self.model.nodes}
        node_pos[node_id] = new_xyz

        member_swaps: list[tuple[int, Member, Member]] = []
        for idx, mem in enumerate(self.model.members):
            if mem.i_node == node_id or mem.j_node == node_id:
                p_i = node_pos.get(mem.i_node)
                p_j = node_pos.get(mem.j_node)
                if p_i is None or p_j is None:
                    continue
                axes = self._compute_axes_for_endpoints(p_i, p_j, beta=mem.beta)
                member_swaps.append((idx, mem, mem.model_copy(update={"local_axes": axes})))

        self._record(
            _GeometryPatchEdit(
                label=f"Move node {node_id} -> ({new_xyz[0]:.2f}, {new_xyz[1]:.2f}, {new_xyz[2]:.2f})",
                node_swaps=[(node_idx, old_node, new_node)],
                member_swaps=member_swaps,
            )
        )
        return True

    def add_node(
        self,
        xyz: tuple[float, float, float],
        *,
        node_id: str | None = None,
        restraint: tuple[bool, ...] | list[bool] | None = None,
    ) -> str:
        """Add a new structural ``Node`` at ``xyz`` (m) and return its ID."""
        existing = {n.id for n in self.model.nodes}
        nid = (node_id or "").strip() or self._next_unique_id("N_G", existing)
        if nid in existing:
            raise ValueError(f"Node '{nid}' already exists.")
        rest = _as_dof6(restraint) if restraint is not None else RESTRAINT_PRESETS["FREE"]
        node = Node(id=nid, xyz=(float(xyz[0]), float(xyz[1]), float(xyz[2])), restraint=rest)
        self._record(
            _GeometryPatchEdit(
                label=f"Add node {nid}",
                added_nodes=[node],
            )
        )
        return nid

    def add_member(
        self,
        i_node: str,
        j_node: str,
        section_spec: str = "",
        role: str = "beam",
        *,
        beta: float = 0.0,
        cardinal_point: int | None = None,
        member_id: str | None = None,
    ) -> str:
        """Create a new frame ``Member`` connecting ``i_node`` and ``j_node``."""
        i_id = i_node.strip()
        j_id = j_node.strip()
        if not i_id or not j_id or i_id == j_id:
            raise ValueError("Start and end nodes must be distinct non-empty node IDs.")
        node_map = {n.id: n for n in self.model.nodes}
        if i_id not in node_map or j_id not in node_map:
            raise ValueError(f"Both nodes '{i_id}' and '{j_id}' must exist in model.")

        role_clean = role.strip().lower() if role else "beam"
        if role_clean not in _VALID_ROLES:
            role_clean = "beam"

        sec_clean = section_spec.strip()
        added_section: Section | None = None
        existing_secs = {s.id: s for s in self.model.sections}
        if not sec_clean:
            if not self.model.sections:
                raise ValueError("Specify a section spec (model has no existing sections).")
            sec_clean = self.model.sections[0].id
        elif sec_clean not in existing_secs:
            default_mat = self.model.materials[0].id if self.model.materials else "Q355B"
            parsed = parse_section(sec_clean, default_mat)
            if parsed.id not in existing_secs:
                added_section = parsed
            sec_clean = parsed.id

        existing_mids = {m.id for m in self.model.members}
        mid = (member_id or "").strip() or self._next_unique_id("M_G", existing_mids)
        if mid in existing_mids:
            raise ValueError(f"Member '{mid}' already exists.")

        axes = self._compute_axes_for_endpoints(node_map[i_id].xyz, node_map[j_id].xyz, beta=beta)
        cp_val = (8 if role_clean == "beam" else 10) if cardinal_point is None else int(cardinal_point)
        member = Member(
            id=mid,
            i_node=i_id,
            j_node=j_id,
            section_id=sec_clean,
            role=role_clean,  # type: ignore[arg-type]
            local_axes=axes,
            beta=float(beta),
            cardinal_point=cp_val,
        )
        self._record(
            _GeometryPatchEdit(
                label=f"Add member {mid} ({i_id}->{j_id})",
                added_members=[member],
                added_section=added_section,
            )
        )
        return mid

    def split_member(self, member_id: str, segments: int = 2) -> list[str]:
        """Split ``member_id`` into ``segments`` equal segments with new intermediate nodes."""
        n_seg = int(segments)
        if n_seg < 2:
            raise ValueError("segments must be >= 2.")
        mem_idx = next((i for i, m in enumerate(self.model.members) if m.id == member_id), -1)
        if mem_idx < 0:
            raise ValueError(f"Member '{member_id}' does not exist in model.")
        orig = self.model.members[mem_idx]
        node_map = {n.id: n for n in self.model.nodes}
        p_i = node_map[orig.i_node].xyz
        p_j = node_map[orig.j_node].xyz

        existing_nids = {n.id for n in self.model.nodes}
        existing_mids = {m.id for m in self.model.members}
        new_nodes: list[Node] = []
        chain_ids: list[str] = [orig.i_node]
        for k in range(1, n_seg):
            t = k / n_seg
            pt = (
                p_i[0] + t * (p_j[0] - p_i[0]),
                p_i[1] + t * (p_j[1] - p_i[1]),
                p_i[2] + t * (p_j[2] - p_i[2]),
            )
            nid = self._next_unique_id("N_S", existing_nids)
            existing_nids.add(nid)
            new_nodes.append(Node(id=nid, xyz=pt))
            chain_ids.append(nid)
        chain_ids.append(orig.j_node)

        pos_lookup = {n.id: n.xyz for n in self.model.nodes}
        for n in new_nodes:
            pos_lookup[n.id] = n.xyz

        new_members: list[Member] = []
        free_rel = (False, False, False, False, False, False)
        for seg_idx in range(n_seg):
            ni = chain_ids[seg_idx]
            nj = chain_ids[seg_idx + 1]
            mid = self._next_unique_id(f"{orig.id}_S", existing_mids)
            existing_mids.add(mid)
            axes = self._compute_axes_for_endpoints(pos_lookup[ni], pos_lookup[nj], beta=orig.beta)
            new_members.append(
                Member(
                    id=mid,
                    i_node=ni,
                    j_node=nj,
                    section_id=orig.section_id,
                    role=orig.role,
                    local_axes=axes,
                    beta=orig.beta,
                    releases_i=orig.releases_i if seg_idx == 0 else free_rel,
                    releases_j=orig.releases_j if seg_idx == n_seg - 1 else free_rel,
                    group=orig.group,
                )
            )

        removed_line_loads = [
            (i, ll) for i, ll in enumerate(self.model.loads.line) if ll.member_id == member_id
        ]
        self._record(
            _GeometryPatchEdit(
                label=f"Split {member_id} into {n_seg} segments",
                added_nodes=new_nodes,
                removed_members=[(mem_idx, orig)],
                added_members=new_members,
                removed_line_loads=removed_line_loads,
            )
        )
        return [m.id for m in new_members]

    def delete_nodes(self, node_ids: list[str]) -> int:
        """Delete ``node_ids`` together with incident members, areas, and loads."""
        targets = set(node_ids)
        removed_nodes = [(i, n) for i, n in enumerate(self.model.nodes) if n.id in targets]
        if not removed_nodes:
            return 0
        removed_members = [
            (i, m)
            for i, m in enumerate(self.model.members)
            if m.i_node in targets or m.j_node in targets
        ]
        dead_mids = {m.id for _i, m in removed_members}
        removed_areas = [
            (i, a)
            for i, a in enumerate(self.model.areas)
            if any(nid in targets for nid in a.node_ids)
        ]
        removed_point_loads = [
            (i, pl) for i, pl in enumerate(self.model.loads.point) if pl.node_id in targets
        ]
        removed_line_loads = [
            (i, ll) for i, ll in enumerate(self.model.loads.line) if ll.member_id in dead_mids
        ]
        self._record(
            _GeometryPatchEdit(
                label=f"Delete {len(removed_nodes)} node(s) (+{len(removed_members)} member(s))",
                removed_nodes=removed_nodes,
                removed_members=removed_members,
                removed_areas=removed_areas,
                removed_point_loads=removed_point_loads,
                removed_line_loads=removed_line_loads,
            )
        )
        return len(removed_nodes)

    # ------------------------------------------------------------------
    # Validation / persistence
    # ------------------------------------------------------------------
    def commit_geometry_patch(
        self,
        *,
        label: str,
        node_swaps: list[tuple[int, Node, Node]] | None = None,
        member_swaps: list[tuple[int, Member, Member]] | None = None,
        area_swaps: list[tuple[int, Area, Area]] | None = None,
        added_nodes: list[Node] | None = None,
        removed_nodes: list[tuple[int, Node]] | None = None,
        added_members: list[Member] | None = None,
        removed_members: list[tuple[int, Member]] | None = None,
        added_areas: list[Area] | None = None,
        removed_areas: list[tuple[int, Area]] | None = None,
        removed_point_loads: list[tuple[int, PointLoad]] | None = None,
        removed_line_loads: list[tuple[int, Any]] | None = None,
        added_sections: list[Section] | None = None,
        added_materials: list[Material] | None = None,
    ) -> None:
        """Record an atomic geometry patch into the Undo/Redo stack."""
        self._record(
            _GeometryPatchEdit(
                label=label,
                node_swaps=list(node_swaps or []),
                member_swaps=list(member_swaps or []),
                area_swaps=list(area_swaps or []),
                added_nodes=list(added_nodes or []),
                removed_nodes=list(removed_nodes or []),
                added_members=list(added_members or []),
                removed_members=list(removed_members or []),
                added_areas=list(added_areas or []),
                removed_areas=list(removed_areas or []),
                removed_point_loads=list(removed_point_loads or []),
                removed_line_loads=list(removed_line_loads or []),
                added_sections=list(added_sections or []),
                added_materials=list(added_materials or []),
            )
        )

    def validate(self) -> list[str]:
        """Run full schema and topology consistency checks on the edited model."""
        return validate_usm(self.model)

    def save(self, path: str | Path) -> Path:
        """Persist the current edited ``UsmModel`` to JSON and reset ``is_dirty``."""
        out = Path(path)
        save_usm(self.model, out)
        self.mark_saved()
        return out


__all__ = [
    "Dof6",
    "ModelEditSession",
    "RELEASE_PRESETS",
    "RESTRAINT_PRESETS",
]
