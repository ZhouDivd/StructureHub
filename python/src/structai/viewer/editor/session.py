"""Transactional USM edit session with Undo/Redo, dirty tracking, and validation."""

from __future__ import annotations

from pathlib import Path

from structai.usm import UsmModel, save_usm, validate_usm

from .edits import (
    _INITIAL_STATE,
    _copy_model_for_undo,
    _Edit,
    _ModelSwapEdit,
)
from .ops_geometry import EditorGeometryMixin
from .ops_loads import EditorLoadsMixin


class ModelEditSession(EditorGeometryMixin, EditorLoadsMixin):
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

    def apply_model_snapshot(
        self,
        new_model: UsmModel,
        label: str,
    ) -> None:
        """Record a full-model snapshot as a single undoable ``_ModelSwapEdit``."""
        self._record(
            _ModelSwapEdit(
                label=label,
                old_model=_copy_model_for_undo(self.model),
                new_model=_copy_model_for_undo(new_model),
            )
        )

    def coalesce_last_edit_with_snapshot(
        self,
        new_model: UsmModel,
        *,
        suffix: str = "",
    ) -> bool:
        """Merge the top undo entry with ``new_model`` into one atomic ``_ModelSwapEdit``.

        Reverts the top edit on ``self.model`` to reconstruct the exact pre-edit state,
        then replaces that entry with a ``_ModelSwapEdit`` transitioning directly to
        ``new_model``. Returns ``False`` if ``undo_stack`` is empty.
        """
        if not self.undo_stack:
            return False
        after_copy = _copy_model_for_undo(new_model)
        old_top = self.undo_stack.pop()
        if self.history_labels:
            self.history_labels.pop()
        if old_top is self._saved_edit_marker:
            self._saved_evicted = True
        old_top.revert(self.model)
        before_copy = _copy_model_for_undo(self.model)
        label = f"{old_top.label}{suffix}" if suffix else old_top.label
        self._record(
            _ModelSwapEdit(
                label=label,
                old_model=before_copy,
                new_model=after_copy,
            )
        )
        return True

    def replace_model(
        self,
        new_model: UsmModel,
        label: str = "Scripted model update",
    ) -> None:
        """Replace ``self.model`` contents in-place so references stay valid and Undo reverts."""
        self.apply_model_snapshot(new_model, label)

    # ------------------------------------------------------------------
    # Validation / persistence
    # ------------------------------------------------------------------
    def validate(self) -> list[str]:
        """Run full schema and topology consistency checks on the edited model."""
        return validate_usm(self.model)

    def save(self, path: str | Path) -> Path:
        """Persist the current edited ``UsmModel`` to JSON and reset ``is_dirty``."""
        out = Path(path)
        save_usm(self.model, out)
        self.mark_saved()
        return out
