"""Subprocess runner and typed JSON contract for the C# ``structai-etabs.exe`` CLI."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from structai.usm.schema import ModalResult, ReactionResult, UsmModel, load_usm
from structai.usm.validate import assert_valid_usm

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
        return self._invoke(cmd, timeout_s=timeout_s)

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

        summary = self._invoke(cmd, timeout_s=timeout_s)
        model = load_usm(output_usm_path)
        assert_valid_usm(model)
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

        summary = self._invoke(cmd, timeout_s=timeout_s)
        model = load_usm(output_usm_path)
        assert_valid_usm(model)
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
