"""Python subprocess bridge to StructAI.Yjk (`structai-yjk.exe`).

Exports Unified Structural Model (`usm.schema.json`) files to YJK `.ydb`
SQLite databases without requiring an interactive YJK session.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

_REPO_ROOT = Path(__file__).resolve().parents[4]


def _candidate_yjk_paths() -> list[Path]:
    env_path = os.environ.get("STRUCTAI_YJK_CLI")
    candidates: list[Path] = []
    if env_path:
        candidates.append(Path(env_path))

    for cfg in ("Release", "Debug"):
        candidates.extend([
            _REPO_ROOT / "dotnet" / "StructAI.Yjk" / "bin" / cfg / "net8.0-windows" / "structai-yjk.exe",
            _REPO_ROOT / "dotnet" / "StructAI.Yjk" / "bin" / "x64" / cfg / "net8.0-windows" / "structai-yjk.exe",
            _REPO_ROOT / "dotnet" / "StructAI.Yjk" / "bin" / cfg / "net8.0-windows" / "win-x64" / "structai-yjk.exe",
            _REPO_ROOT / "dotnet" / "StructAI.Yjk" / "bin" / cfg / "net8.0-windows" / "StructAI.Yjk.exe",
        ])

    which = shutil.which("structai-yjk")
    if which:
        candidates.append(Path(which))
    return candidates


def find_yjk_cli() -> Optional[Path]:
    """Locate compiled `structai-yjk.exe` if present."""
    for cand in _candidate_yjk_paths():
        if cand.is_file():
            return cand
    return None


@dataclass
class YdbExportReport:
    ok: bool = True
    input_usm: str = ""
    output_ydb: str = ""
    story_count: int = 0
    joint_count: int = 0
    column_count: int = 0
    beam_count: int = 0
    brace_count: int = 0
    wall_count: int = 0
    slab_count: int = 0
    section_count: int = 0
    release_count: int = 0
    warnings: list[str] = field(default_factory=list)


def export_ydb(
    usm_path: str | Path,
    ydb_path: str | Path,
    *,
    story_height_m: Optional[float] = None,
    cli_path: str | Path | None = None,
    timeout_s: float = 120.0,
) -> YdbExportReport:
    """Export a USM `.json` file into a YJK `.ydb` SQLite model."""
    exe = Path(cli_path) if cli_path else find_yjk_cli()
    if exe is None or not exe.is_file():
        raise FileNotFoundError(
            "structai-yjk CLI binary not found. Build StructAI.Yjk first (`dotnet build StructAI.sln -c Release`)."
        )

    usm_p = Path(usm_path).resolve()
    ydb_p = Path(ydb_path).resolve()
    ydb_p.parent.mkdir(parents=True, exist_ok=True)

    args = [
        str(exe),
        "export",
        str(usm_p),
        "--ydb",
        str(ydb_p),
        "--json",
    ]
    if story_height_m is not None:
        args.extend(["--story-height", f"{story_height_m:.4f}"])

    proc = subprocess.run(
        args,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        stdin=subprocess.DEVNULL,
        timeout=timeout_s,
        check=False,
    )
    if proc.returncode != 0:
        msg = (proc.stderr or proc.stdout or f"exit code {proc.returncode}").strip()
        raise RuntimeError(f"structai-yjk export failed: {msg}")

    payload = json.loads(proc.stdout.strip())
    return YdbExportReport(
        ok=bool(payload.get("ok", True)),
        input_usm=str(payload.get("input_usm", usm_p)),
        output_ydb=str(payload.get("output_ydb", ydb_p)),
        story_count=int(payload.get("story_count", 0)),
        joint_count=int(payload.get("joint_count", 0)),
        column_count=int(payload.get("column_count", 0)),
        beam_count=int(payload.get("beam_count", 0)),
        brace_count=int(payload.get("brace_count", 0)),
        wall_count=int(payload.get("wall_count", 0)),
        slab_count=int(payload.get("slab_count", 0)),
        section_count=int(payload.get("section_count", 0)),
        release_count=int(payload.get("release_count", 0)),
        warnings=[str(w) for w in payload.get("warnings", [])],
    )
