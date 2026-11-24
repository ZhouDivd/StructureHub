"""Subprocess runner and typed JSON contract for the C# ``structai-etabs.exe`` CLI."""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from structai.run_manifest import (
    finalize_manifest,
    manifest_path_for,
    start_manifest,
    utc_now_iso,
    write_manifest,
)
from structai.usm.schema import ModalResult, ReactionResult, UsmModel, load_usm
from structai.usm.validate import assert_valid_usm

_ETABS_SOLVER = "ETABS 22"

_REPO_ROOT = Path(__file__).resolve().parents[4]
_REL_EXE_CANDIDATES = (
    Path("dotnet") / "StructAI.Etabs" / "bin" / "Release" / "net8.0-windows" / "structai-etabs.exe",
    Path("dotnet") / "StructAI.Etabs" / "bin" / "Debug" / "net8.0-windows" / "structai-etabs.exe",
)


class EquilibriumCaseSummary(BaseModel):
    """Per-load-pattern global static equilibrium check result from ``structai-etabs``."""

    model_config = ConfigDict(extra="ignore")

    pattern_id: str
    has_self_weight: bool
    expected_applied_fx: float
    expected_applied_fy: float
    expected_applied_fz: float
    expected_self_weight_fz: float
    actual_reaction_fx: float
    actual_reaction_fy: float
    actual_reaction_fz: float
    residual_fx: float
    residual_fy: float
    residual_fz: float
    max_relative_error: float
    tolerance: float
    passed: bool


class EquilibriumSummary(BaseModel):
    """Aggregate equilibrium check report from ``structai-etabs``."""

    model_config = ConfigDict(extra="ignore")

    all_passed: bool
    summary: str
    cases: list[EquilibriumCaseSummary] = Field(default_factory=list)


class EtabsRunSummary(BaseModel):
    """Structured JSON summary emitted by ``structai-etabs.exe --json``."""

    model_config = ConfigDict(extra="ignore")

    ok: bool
    command: str
    input_usm: str | None = None
    output_usm: str | None = None
    edb: str | None = None
    modal: list[ModalResult] = Field(default_factory=list)
    base_reactions: dict[str, ReactionResult] = Field(default_factory=dict)
    equilibrium: EquilibriumSummary | None = None


def _discover_etabs_exe() -> Path:
    for rel_path in _REL_EXE_CANDIDATES:
        candidate = _REPO_ROOT / rel_path
        if candidate.is_file():
            return candidate
    return _REPO_ROOT / _REL_EXE_CANDIDATES[0]


def _parse_summary_json(stdout: str, cmd: list[str]) -> EtabsRunSummary:
    raw = (stdout or "").strip()
    if not raw:
        raise RuntimeError(
            "structai-etabs returned exit code 0 but produced empty stdout; expected --json output.\n"
            f"Command: {' '.join(cmd)}"
        )

    try:
        return EtabsRunSummary.model_validate_json(raw)
    except ValidationError:
        pass

    decoder = json.JSONDecoder()
    idx = raw.find("{")
    while idx != -1:
        try:
            obj, _ = decoder.raw_decode(raw, idx)
            if isinstance(obj, dict):
                return EtabsRunSummary.model_validate(obj)
        except (json.JSONDecodeError, ValidationError):
            pass
        idx = raw.find("{", idx + 1)

    raise RuntimeError(
        "Failed to parse structai-etabs --json output into EtabsRunSummary.\n"
        f"Command: {' '.join(cmd)}\n"
        f"Stdout: {raw}"
    )


def _equilibrium_dict(summary: EtabsRunSummary | None) -> dict[str, Any]:
    eq = summary.equilibrium if summary is not None else None
    if eq is None:
        return {}
    return {
        "kind": "etabs_static_equilibrium",
        "all_passed": bool(eq.all_passed),
        "max_relative_error": max((c.max_relative_error for c in eq.cases), default=0.0),
        "case_count": len(eq.cases),
        "tolerance": max((c.tolerance for c in eq.cases), default=0.0),
    }


def _emit_manifest(
    *,
    action: str,
    started_utc: str,
    elapsed_s: float,
    inputs: list[str | Path],
    outputs: list[str | Path],
    output_anchor: str | Path,
    model: UsmModel | None = None,
    summary: EtabsRunSummary | None = None,
    status: Literal["succeeded", "failed"] = "succeeded",
    error: str = "",
) -> Path:
    """Write the traceability manifest beside the run's primary output artifact."""
    manifest = start_manifest(
        "structai-etabs",
        action,
        _ETABS_SOLVER,
        "kN_m_C",
        started_utc=started_utc,
    )
    finalize_manifest(
        manifest,
        inputs=inputs,
        outputs=outputs,
        model=model,
        equilibrium=_equilibrium_dict(summary),
        status=status,
        error=error,
        elapsed_s=elapsed_s,
    )
    return write_manifest(manifest, manifest_path_for(output_anchor))


class EtabsCliRunner:
    """Invoke the compiled C# ``structai-etabs.exe`` CLI safely from Python."""

    def __init__(self, exe_path: Path | str | None = None) -> None:
        self.exe_path: Path = Path(exe_path) if exe_path is not None else _discover_etabs_exe()

    def push(
        self,
        usm_path: Path | str,
        edb_path: Path | str,
        keep_open: bool = False,
        timeout_s: float = 300.0,
    ) -> EtabsRunSummary:
        """Push a USM JSON model into ETABS and save an ``.edb`` file without running analysis."""
        cmd = [
            str(self.exe_path),
            "push",
            str(usm_path),
            "--edb",
            str(edb_path),
        ]
        if keep_open:
            cmd.append("--keep-open")
        cmd.append("--json")
        started_utc = utc_now_iso()
        t0 = time.perf_counter()
        try:
            summary = self._invoke(cmd, timeout_s=timeout_s)
        except Exception as exc:
            _emit_manifest(
                action="push",
                started_utc=started_utc,
                elapsed_s=time.perf_counter() - t0,
                inputs=[Path(usm_path)],
                outputs=[],
                output_anchor=Path(edb_path),
                status="failed",
                error=str(exc)[:800],
            )
            raise
        _emit_manifest(
            action="push",
            started_utc=started_utc,
            elapsed_s=time.perf_counter() - t0,
            inputs=[Path(usm_path)],
            outputs=[Path(edb_path)],
            output_anchor=Path(edb_path),
            summary=summary,
        )
        return summary

    def run(
        self,
        usm_path: Path | str,
        output_usm_path: Path | str,
        edb_path: Path | str | None = None,
        keep_open: bool = False,
        assert_equilibrium: bool = True,
        timeout_s: float = 600.0,
    ) -> tuple[UsmModel, EtabsRunSummary]:
        """Push a USM model to ETABS, run analysis, extract results, and validate output USM."""
        cmd = [
            str(self.exe_path),
            "run",
            str(usm_path),
            str(output_usm_path),
        ]
        if edb_path is not None:
            cmd.extend(["--edb", str(edb_path)])
        if keep_open:
            cmd.append("--keep-open")
        if assert_equilibrium:
            cmd.append("--assert-equilibrium")
        cmd.append("--json")

        started_utc = utc_now_iso()
        t0 = time.perf_counter()
        try:
            summary = self._invoke(cmd, timeout_s=timeout_s)
            model = load_usm(output_usm_path)
            assert_valid_usm(model)
        except Exception as exc:
            _emit_manifest(
                action="run",
                started_utc=started_utc,
                elapsed_s=time.perf_counter() - t0,
                inputs=[Path(usm_path)],
                outputs=[],
                output_anchor=Path(output_usm_path),
                status="failed",
                error=str(exc)[:800],
            )
            raise

        outputs = [Path(output_usm_path)]
        if edb_path is not None:
            outputs.append(Path(edb_path))
        _emit_manifest(
            action="run",
            started_utc=started_utc,
            elapsed_s=time.perf_counter() - t0,
            inputs=[Path(usm_path)],
            outputs=outputs,
            output_anchor=Path(output_usm_path),
            model=model,
            summary=summary,
        )
        return model, summary

    def pull(
        self,
        base_usm_path: Path | str,
        edb_path: Path | str,
        output_usm_path: Path | str,
        keep_open: bool = False,
        assert_equilibrium: bool = True,
        timeout_s: float = 300.0,
    ) -> tuple[UsmModel, EtabsRunSummary]:
        """Extract results from an analyzed ``.edb`` into ``output_usm_path`` and validate."""
        cmd = [
            str(self.exe_path),
            "pull",
            str(base_usm_path),
            str(edb_path),
            str(output_usm_path),
        ]
        if keep_open:
            cmd.append("--keep-open")
        if assert_equilibrium:
            cmd.append("--assert-equilibrium")
        cmd.append("--json")

        started_utc = utc_now_iso()
        t0 = time.perf_counter()
        try:
            summary = self._invoke(cmd, timeout_s=timeout_s)
            model = load_usm(output_usm_path)
            assert_valid_usm(model)
        except Exception as exc:
            _emit_manifest(
                action="pull",
                started_utc=started_utc,
                elapsed_s=time.perf_counter() - t0,
                inputs=[Path(base_usm_path), Path(edb_path)],
                outputs=[],
                output_anchor=Path(output_usm_path),
                status="failed",
                error=str(exc)[:800],
            )
            raise

        _emit_manifest(
            action="pull",
            started_utc=started_utc,
            elapsed_s=time.perf_counter() - t0,
            inputs=[Path(base_usm_path), Path(edb_path)],
            outputs=[Path(output_usm_path)],
            output_anchor=Path(output_usm_path),
            model=model,
            summary=summary,
        )
        return model, summary

    def _invoke(self, cmd: list[str], timeout_s: float) -> EtabsRunSummary:
        if not self.exe_path.is_file():
            raise FileNotFoundError(
                f"structai-etabs executable not found at '{self.exe_path}'. "
                "Build dotnet/StructAI.Etabs first or pass exe_path explicitly."
            )

        proc = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
            timeout=timeout_s,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"structai-etabs failed with exit code {proc.returncode}.\n"
                f"Command: {' '.join(cmd)}\n"
                f"Stderr: {proc.stderr.strip()}\n"
                f"Stdout: {proc.stdout.strip()}"
            )

        return _parse_summary_json(proc.stdout, cmd)
