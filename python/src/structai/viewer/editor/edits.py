"""Incremental edit commands, presets, and snapshot helpers for ``ModelEditSession``."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from structai.usm import (
    Area,
    AreaLoad,
    LineLoad,
    LoadPattern,
    Material,
    Member,
    Node,
    PointLoad,
    Section,
    SlabLineLoad,
    UsmModel,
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
    target.scene_assets = snap.scene_assets
    target.stories = snap.stories


def _apply_load_list(
    model: UsmModel,
    loads: list[Any],
    removed: list[tuple[int, Any]],
    added: list[Any],
    added_pattern: LoadPattern | None,
) -> None:
    if added_pattern is not None:
        model.load_patterns.append(added_pattern)
    if removed:
        drop = {id(item) for _index, item in removed}
        loads[:] = [item for item in loads if id(item) not in drop]
    loads.extend(added)


def _revert_load_list(
    model: UsmModel,
    loads: list[Any],
    removed: list[tuple[int, Any]],
    added: list[Any],
    added_pattern: LoadPattern | None,
) -> None:
    if added:
        drop = {id(item) for item in added}
        loads[:] = [item for item in loads if id(item) not in drop]
    for index, load in sorted(removed, key=lambda item: item[0]):
        loads.insert(min(index, len(loads)), load)
    if added_pattern is not None:
        model.load_patterns = [
            lp for lp in model.load_patterns if lp.id != added_pattern.id
        ]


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
    """Replace objects at fixed list indices (used for members / nodes / areas)."""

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
        _apply_load_list(model, model.loads.point, self.removed, self.added, self.added_pattern)

    def revert(self, model: UsmModel) -> None:
        _revert_load_list(model, model.loads.point, self.removed, self.added, self.added_pattern)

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
        _apply_load_list(model, model.loads.line, self.removed, self.added, self.added_pattern)

    def revert(self, model: UsmModel) -> None:
        _revert_load_list(model, model.loads.line, self.removed, self.added, self.added_pattern)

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
        _apply_load_list(model, model.loads.area, self.removed, self.added, self.added_pattern)

    def revert(self, model: UsmModel) -> None:
        _revert_load_list(model, model.loads.area, self.removed, self.added, self.added_pattern)

    @property
    def weight(self) -> int:
        return len(self.removed) + len(self.added) + (1 if self.added_pattern else 0)


@dataclass
class _SlabLineLoadEdit(_Edit):
    """Add/remove slab-interior line loads (and optionally a freshly created pattern)."""

    removed: list[tuple[int, SlabLineLoad]] = field(default_factory=list)
    added: list[SlabLineLoad] = field(default_factory=list)
    added_pattern: LoadPattern | None = None

    def apply(self, model: UsmModel) -> None:
        _apply_load_list(model, model.loads.slab_line, self.removed, self.added, self.added_pattern)

    def revert(self, model: UsmModel) -> None:
        _revert_load_list(model, model.loads.slab_line, self.removed, self.added, self.added_pattern)

    @property
    def weight(self) -> int:
        return len(self.removed) + len(self.added) + (1 if self.added_pattern else 0)


@dataclass
class _WallLoadsBatchEdit(_Edit):
    """Atomic undoable update combining beam LineLoads and slab SlabLineLoads."""

    removed_line: list[tuple[int, LineLoad]] = field(default_factory=list)
    added_line: list[LineLoad] = field(default_factory=list)
    removed_slab_line: list[tuple[int, SlabLineLoad]] = field(default_factory=list)
    added_slab_line: list[SlabLineLoad] = field(default_factory=list)
    added_pattern: LoadPattern | None = None

    def apply(self, model: UsmModel) -> None:
        _apply_load_list(model, model.loads.line, self.removed_line, self.added_line, self.added_pattern)
        _apply_load_list(model, model.loads.slab_line, self.removed_slab_line, self.added_slab_line, None)

    def revert(self, model: UsmModel) -> None:
        _revert_load_list(model, model.loads.slab_line, self.removed_slab_line, self.added_slab_line, None)
        _revert_load_list(model, model.loads.line, self.removed_line, self.added_line, self.added_pattern)

    @property
    def weight(self) -> int:
        return (
            len(self.removed_line)
            + len(self.added_line)
            + len(self.removed_slab_line)
            + len(self.added_slab_line)
            + (1 if self.added_pattern else 0)
        )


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
    removed_area_loads: list[tuple[int, Any]] = field(default_factory=list)
    removed_slab_line_loads: list[tuple[int, Any]] = field(default_factory=list)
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
        if self.removed_area_loads:
            drop_al = {id(al) for _i, al in self.removed_area_loads}
            model.loads.area = [al for al in model.loads.area if id(al) not in drop_al]
        if self.removed_slab_line_loads:
            drop_sl = {id(sl) for _i, sl in self.removed_slab_line_loads}
            model.loads.slab_line = [
                sl for sl in model.loads.slab_line if id(sl) not in drop_sl
            ]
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
        for index, load in sorted(self.removed_slab_line_loads, key=lambda item: item[0]):
            model.loads.slab_line.insert(min(index, len(model.loads.slab_line)), load)
        for index, load in sorted(self.removed_area_loads, key=lambda item: item[0]):
            model.loads.area.insert(min(index, len(model.loads.area)), load)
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
            + len(self.removed_area_loads)
            + len(self.removed_slab_line_loads)
            + len(self.added_sections)
            + len(self.added_materials)
            + (1 if self.added_section is not None else 0)
        )
