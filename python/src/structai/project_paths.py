"""Central project output directory resolution and ASCII-safe solver staging helpers."""

from __future__ import annotations

import os
import re
from pathlib import Path

PROJECT_DIR_ENV = "STRUCTAI_PROJECT_DIR"
QSETTINGS_ORG = "StructAI"
QSETTINGS_APP = "Workbench"
QSETTINGS_PROJECT_DIR_KEY = "project/output_dir"


def is_pure_ascii_path(path: str | Path) -> bool:
    """Return True when ``path`` contains only 7-bit ASCII characters."""
    return all(ord(ch) < 128 for ch in str(path))


def sanitize_ascii_stem(raw: str, fallback: str = "structai_model") -> str:
    """Strip non-ASCII / unsafe path characters while preserving readable ASCII tokens."""
    ascii_only = raw.encode("ascii", errors="ignore").decode("ascii")
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", ascii_only).strip("_")
    return cleaned or fallback


def get_configured_project_root() -> Path | None:
    """Return user-configured project root from env var ``STRUCTAI_PROJECT_DIR`` or QSettings."""
    env_raw = os.environ.get(PROJECT_DIR_ENV, "").strip()
    if env_raw:
        return Path(env_raw).expanduser().resolve()
    try:
        from PySide6.QtCore import QSettings

        val = QSettings(QSETTINGS_ORG, QSETTINGS_APP).value(QSETTINGS_PROJECT_DIR_KEY, "")
        raw = str(val or "").strip()
        if raw:
            return Path(raw).expanduser().resolve()
    except Exception:
        pass
    return None


def set_configured_project_root(path: str | Path | None) -> Path | None:
    """Persist (or clear) the default project root directory in QSettings."""
    resolved: Path | None = None
    if path is not None and str(path).strip():
        resolved = Path(path).expanduser().resolve()
    try:
        from PySide6.QtCore import QSettings

        settings = QSettings(QSETTINGS_ORG, QSETTINGS_APP)
        if resolved is not None:
            settings.setValue(QSETTINGS_PROJECT_DIR_KEY, str(resolved))
        else:
            settings.remove(QSETTINGS_PROJECT_DIR_KEY)
        settings.sync()
    except Exception:
        pass
    return resolved


def resolve_project_dir(
    *,
    model_path: str | Path | None = None,
    explicit_dir: str | Path | None = None,
    fallback_name: str = "structai_project",
) -> Path:
    """Resolve the designated project directory (never defaulting to ``C:\\Temp``).

    Priority:
    1. ``explicit_dir`` if provided.
    2. Configured root (``STRUCTAI_PROJECT_DIR`` or QSettings ``project/output_dir``):
       uses ``model_path.parent`` if the model already lives inside that root, otherwise
       creates ``<configured>/<model_stem_or_fallback>``.
    3. ``model_path.parent`` if a saved model path is known.
    4. ``<cwd>/output/<fallback_name>``.
    """
    if explicit_dir is not None and str(explicit_dir).strip():
        return Path(explicit_dir).expanduser().resolve()

    resolved_model = Path(model_path).expanduser().resolve() if model_path else None
    configured = get_configured_project_root()
    if configured is not None:
        if resolved_model is not None:
            try:
                resolved_model.relative_to(configured)
                return resolved_model.parent
            except ValueError:
                slug = resolved_model.stem or fallback_name
        else:
            slug = fallback_name
        if configured.name.lower() == slug.lower():
            return configured
        return (configured / slug).resolve()

    if resolved_model is not None:
        return resolved_model.parent
    return (Path.cwd() / "output" / fallback_name).resolve()


def resolve_solver_subdir(
    solver: str,
    *,
    model_path: str | Path | None = None,
    explicit_project_dir: str | Path | None = None,
    stem: str = "model",
) -> Path:
    """Return the designated flat project directory directly (no deep per-solver nesting)."""
    _ = solver
    return resolve_project_dir(
        model_path=model_path,
        explicit_dir=explicit_project_dir,
        fallback_name=stem,
    )


__all__ = [
    "PROJECT_DIR_ENV",
    "QSETTINGS_APP",
    "QSETTINGS_ORG",
    "QSETTINGS_PROJECT_DIR_KEY",
    "get_configured_project_root",
    "is_pure_ascii_path",
    "resolve_project_dir",
    "resolve_solver_subdir",
    "sanitize_ascii_stem",
    "set_configured_project_root",
]
