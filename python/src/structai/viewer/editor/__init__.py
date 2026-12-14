"""Pure-Python USM interactive editing session with Undo/Redo and validation.

History is stored as *incremental patches* (command objects that know how to
apply and revert themselves) instead of full-model deep copies. Every entry
therefore costs O(number of touched objects) memory rather than O(model), which
keeps large models (10^5 members) editable with a 40-step history.
"""

from __future__ import annotations

from .edits import (
    _AREA_THICK_SHORT_RE as _AREA_THICK_SHORT_RE,
)
from .edits import (
    _INITIAL_STATE as _INITIAL_STATE,
)
from .edits import (
    _VALID_ROLES as _VALID_ROLES,
)
from .edits import (
    RELEASE_PRESETS,
    RESTRAINT_PRESETS,
    Dof6,
)
from .edits import (
    _apply_model_snapshot as _apply_model_snapshot,
)
from .edits import (
    _AreaLoadEdit as _AreaLoadEdit,
)
from .edits import (
    _as_dof6 as _as_dof6,
)
from .edits import (
    _as_line_values as _as_line_values,
)
from .edits import (
    _as_vec6 as _as_vec6,
)
from .edits import (
    _copy_model_for_undo as _copy_model_for_undo,
)
from .edits import (
    _DeleteMembersEdit as _DeleteMembersEdit,
)
from .edits import (
    _Edit as _Edit,
)
from .edits import (
    _GeometryPatchEdit as _GeometryPatchEdit,
)
from .edits import (
    _IndexedSwap as _IndexedSwap,
)
from .edits import (
    _LineLoadEdit as _LineLoadEdit,
)
from .edits import (
    _LoadEdit as _LoadEdit,
)
from .edits import (
    _ModelSwapEdit as _ModelSwapEdit,
)
from .ops_geometry import EditorGeometryMixin as EditorGeometryMixin
from .ops_loads import EditorLoadsMixin as EditorLoadsMixin
from .session import ModelEditSession

__all__ = [
    "Dof6",
    "ModelEditSession",
    "RELEASE_PRESETS",
    "RESTRAINT_PRESETS",
]
