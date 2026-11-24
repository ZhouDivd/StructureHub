"""Pure-Python USM interactive editing session with Undo/Redo and validation."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from structai.usm import (
    LoadPattern,
    PointLoad,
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


class ModelEditSession:
    """Transactional in-memory editor for a ``UsmModel`` with Undo/Redo history."""

    def __init__(self, model: UsmModel, *, max_history: int = 40) -> None:
        self.model: UsmModel = model.model_copy(deep=True)
        self.max_history = max(1, int(max_history))
        self.undo_stack: list[UsmModel] = []
        self.redo_stack: list[UsmModel] = []
        self.history_labels: list[str] = []
        self.dirty: bool = False

    @property
    def can_undo(self) -> bool:
        return len(self.undo_stack) > 0

    @property
    def can_redo(self) -> bool:
        return len(self.redo_stack) > 0

    def _push_snapshot(self, label: str) -> None:
        self.undo_stack.append(self.model.model_copy(deep=True))
        if len(self.undo_stack) > self.max_history:
            self.undo_stack.pop(0)
        self.redo_stack.clear()
        self.history_labels.append(label)
        self.dirty = True

    def undo(self) -> bool:
        """Revert the most recent edit; returns ``True`` if history changed."""
        if not self.undo_stack:
            return False
        self.redo_stack.append(self.model.model_copy(deep=True))
        self.model = self.undo_stack.pop()
        self.dirty = True
        return True

    def redo(self) -> bool:
        """Re-apply the most recently undone edit; returns ``True`` if history changed."""
        if not self.redo_stack:
            return False
        self.undo_stack.append(self.model.model_copy(deep=True))
        self.model = self.redo_stack.pop()
        self.dirty = True
        return True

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

        count = sum(1 for m in self.model.members if m.id in targets)
        if count == 0:
            return 0

        self._push_snapshot(f"Assign section {target_sec_id} ({count} members)")
        if new_sec is not None:
            self.model.sections.append(new_sec)
        self.model.members = [
            m.model_copy(update={"section_id": target_sec_id}) if m.id in targets else m
            for m in self.model.members
        ]
        return count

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
        count = sum(1 for m in self.model.members if m.id in targets)
        if count == 0:
            return 0

        self._push_snapshot(f"Assign role {role_norm} ({count} members)")
        self.model.members = [
            m.model_copy(update={"role": role_norm}) if m.id in targets else m  # type: ignore[arg-type]
            for m in self.model.members
        ]
        return count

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
        count = sum(1 for m in self.model.members if m.id in targets)
        if count == 0:
            return 0

        self._push_snapshot(f"Assign releases ({count} members)")
        self.model.members = [
            m.model_copy(update={"releases_i": ri, "releases_j": rj}) if m.id in targets else m
            for m in self.model.members
        ]
        return count

    def assign_node_restraint(
        self,
        node_ids: list[str],
        restraint: tuple[bool, ...] | list[bool],
    ) -> int:
        """Assign 6-DOF support restraints ``[U1,U2,U3,R1,R2,R3]`` to ``node_ids``."""
        rest = _as_dof6(restraint)
        targets = set(node_ids)
        count = sum(1 for n in self.model.nodes if n.id in targets)
        if count == 0:
            return 0

        self._push_snapshot(f"Assign restraint ({count} nodes)")
        self.model.nodes = [
            n.model_copy(update={"restraint": rest}) if n.id in targets else n
            for n in self.model.nodes
        ]
        return count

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

        self._push_snapshot(f"Add point load on {node_id} ({pat_clean})")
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
            self.model.load_patterns.append(
                LoadPattern(id=pat_clean, type=ptype, self_weight_factor=0.0)
            )

        if replace_existing:
            self.model.loads.point = [
                pl
                for pl in self.model.loads.point
                if not (pl.node_id == node_id and pl.pattern == pat_clean)
            ]
        self.model.loads.point.append(PointLoad(node_id=node_id, pattern=pat_clean, forces=vec6))
        return len(self.model.loads.point)

    def clear_node_loads(self, node_id: str, pattern: str | None = None) -> int:
        """Remove point loads on ``node_id`` (optionally filtered by ``pattern``)."""
        before = len(self.model.loads.point)
        kept = [
            pl
            for pl in self.model.loads.point
            if not (pl.node_id == node_id and (pattern is None or pl.pattern == pattern))
        ]
        removed = before - len(kept)
        if removed == 0:
            return 0
        self._push_snapshot(f"Clear {removed} point load(s) on {node_id}")
        self.model.loads.point = kept
        return removed

    def delete_members(self, member_ids: list[str]) -> int:
        """Delete ``member_ids`` and associated line loads."""
        targets = set(member_ids)
        kept_members = [m for m in self.model.members if m.id not in targets]
        removed = len(self.model.members) - len(kept_members)
        if removed == 0:
            return 0
        self._push_snapshot(f"Delete {removed} member(s)")
        self.model.members = kept_members
        self.model.loads.line = [
            ll for ll in self.model.loads.line if ll.member_id not in targets
        ]
        return removed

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
