"""JSON serialization and loading helpers for Abaqus ``JointHandoffSpec``."""

from __future__ import annotations

import json
from pathlib import Path

from structai.abaqus.handoff.models import JointHandoffSpec


def save_handoff_spec(spec: JointHandoffSpec, path: str | Path) -> Path:
    """Serialize ``JointHandoffSpec`` cleanly as UTF-8 JSON."""
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(spec.model_dump_json(indent=2), encoding="utf-8")
    return out


def load_handoff_spec(path: str | Path) -> JointHandoffSpec:
    """Load and validate a ``JointHandoffSpec`` from JSON."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return JointHandoffSpec.model_validate(data)
