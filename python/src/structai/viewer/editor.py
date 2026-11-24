"""Pure-Python USM interactive editing session with Undo/Redo and validation.

History is stored as *incremental patches* (command objects that know how to
apply and revert themselves) instead of full-model deep copies.  Every entry
therefore costs O(number of touched objects) memory rather than O(model), which
keeps large models (10^5 members) editable with a 40-step history.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from structai.usm import (
    LoadPattern,
    PointLoad,
    Section,
    UsmModel,
    parse_section,
    save_usm,
    validate_usm,
)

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
        return model.members if self.collection == "members" else model.nodes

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


class ModelEditSession:
    """Transactional in-memory editor for a ``UsmModel`` with Undo/Redo history."""

    def __init__(self, model: UsmModel, *, max_history: int = 40) -> None:
        self.model: UsmModel = model.model_copy(deep=True)
        self.max_history = max(1, int(max_history))
        self.undo_stack: list[_Edit] = []
        self.redo_stack: list[_Edit] = []
        self.history_labels: list[str] = []
        self.dirty: bool = False
        self._last_undo_label: str | None = None
        self._last_redo_label: str | None = None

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
        if len(self.undo_stack) > self.max_history:
            self.undo_stack.pop(0)
        self.redo_stack.clear()
        self.history_labels.append(edit.label)
        if len(self.history_labels) > self.max_history:
            self.history_labels.pop(0)
        self.dirty = True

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
        self.dirty = True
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
        self.dirty = True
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
        pat_clean = pattern.strip() or "DEAD"
        vec6 = _as_vec6(forces)

        new_pattern: LoadPattern | None = None
        if not any(lp.id == pat_clean for lp in self.model.load_patterns):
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
            new_pattern = LoadPattern(id=pat_clean, type=ptype, self_weight_factor=0.0)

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

    # ------------------------------------------------------------------
    # Validation / persistence
    # ------------------------------------------------------------------
    def validate(self) -> list[str]:
        """Run full schema and topology consistency checks on the edited model."""
        return validate_usm(self.model)

    def save(self, path: str | Path) -> Path:
        """Persist the current edited ``UsmModel`` to JSON and reset ``dirty``."""
        out = Path(path)
        save_usm(self.model, out)
        self.dirty = False
        return out


__all__ = [
    "Dof6",
    "ModelEditSession",
    "RELEASE_PRESETS",
    "RESTRAINT_PRESETS",
]
