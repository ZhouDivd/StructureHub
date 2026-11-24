"""Headless Abaqus 2025 submodel execution runner."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from pydantic import BaseModel

from structai.abaqus.handoff import JointHandoffSpec, JointType, save_handoff_spec
from structai.abaqus.jgj7 import Jgj7ComparisonReport, compare_abaqus_vs_jgj7
from structai.abaqus.odb_export import (
    AbaqusResultSummary,
    generate_odb_export_script,
    load_abaqus_result_summary,
)

_ABAQUS_SUCCESS_MARKER = "THE ANALYSIS HAS COMPLETED SUCCESSFULLY"
_STALE_EXTENSIONS = (
    ".lck",
    ".odb",
    ".sta",
    ".msg",
    ".dat",
    ".inp",
    ".com",
    ".prt",
    ".sim",
    ".stt",
    ".mdl",
    ".res",
    ".log",
    ".vtu",
)


class AbaqusRunResult(BaseModel):
    """Complete result bundle returned by :class:`AbaqusJointRunner`."""

    job_name: str
    joint_type: JointType
    node_id: str
    case_name: str
    staging_dir: str
    output_dir: str
    vtu_path: str
    summary_path: str
    odb_path: str
    handoff_path: str
    summary: AbaqusResultSummary
    jgj7_report: Jgj7ComparisonReport | None = None
    elapsed_s: float
    converged: bool
    log_tail: str = ""


def find_abaqus_executable(explicit_path: str | Path | None = None) -> Path:
    """Locate the Abaqus 2025 CLI launcher (``abq2025.bat`` / ``abaqus``)."""
    if explicit_path is not None:
        cand = Path(explicit_path)
        if cand.is_file():
            return cand
        raise FileNotFoundError(f"Explicit Abaqus executable not found: {cand}")

    env_exe = os.environ.get("STRUCTAI_ABAQUS_EXE")
    if env_exe:
        cand = Path(env_exe)
        if cand.is_file():
            return cand

    for default_str in (
        r"C:\SIMULIA\Commands\abq2025.bat",
        r"C:\SIMULIA\Commands\abaqus.bat",
    ):
        cand = Path(default_str)
        if cand.is_file():
            return cand

    for cmd_name in ("abq2025", "abaqus"):
        which_path = shutil.which(cmd_name)
        if which_path:
            cand = Path(which_path)
            if cand.is_file():
                return cand

    raise FileNotFoundError(
        "Could not locate Abaqus executable. Set STRUCTAI_ABAQUS_EXE or pass abaqus_exe."
    )


def sanitize_ascii_job_name(raw: str) -> str:
    """Convert ``raw`` to a safe ``[A-Za-z0-9_]`` ASCII Abaqus job name (<= 38 chars)."""
    ascii_only = raw.encode("ascii", errors="ignore").decode("ascii")
    cleaned = re.sub(r"[^A-Za-z0-9_]+", "_", ascii_only)
    cleaned = re.sub(r"_+", "_", cleaned).strip("_")
    if not cleaned:
        cleaned = "structai_joint"
    if len(cleaned) > 38:
        cleaned = cleaned[:38].rstrip("_") or "structai_joint"
    return cleaned


def _tail_text(path: Path, max_lines: int = 25) -> str:
    if not path.is_file():
        return ""
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    return "\n".join(lines[-max_lines:])


def _collect_diagnostics(
    staging_dir: Path,
    safe_job: str,
    stdout: str,
    stderr: str,
) -> str:
    sections: list[str] = []
    for ext in (".sta", ".msg", ".dat"):
        tail = _tail_text(staging_dir / f"{safe_job}{ext}", max_lines=20)
        if tail:
            sections.append(f"--- {safe_job}{ext} ---\n{tail}")
    if stdout.strip():
        out_tail = "\n".join(stdout.splitlines()[-20:])
        sections.append(f"--- stdout ---\n{out_tail}")
    if stderr.strip():
        err_tail = "\n".join(stderr.splitlines()[-20:])
        sections.append(f"--- stderr ---\n{err_tail}")
    return "\n".join(sections)


def _clean_stale_job_files(staging_dir: Path, safe_job: str) -> None:
    for ext in _STALE_EXTENSIONS:
        target = staging_dir / f"{safe_job}{ext}"
        if target.is_file():
            target.unlink()
    summary_target = staging_dir / f"{safe_job}_summary.json"
    if summary_target.is_file():
        summary_target.unlink()


class AbaqusJointRunner:
    """Headless Abaqus 2025 submodel builder, solver, and ODB->VTU exporter."""

    def __init__(
        self,
        abaqus_exe: str | Path | None = None,
        staging_root: str | Path = r"C:\Temp\structai_abaqus",
        num_cpus: int = 2,
        timeout_s: int = 300,
        keep_odb: bool = False,
    ) -> None:
        self._explicit_exe = abaqus_exe
        self.staging_root = Path(staging_root)
        self.num_cpus = max(1, int(num_cpus))
        self.timeout_s = max(1, int(timeout_s))
        self.keep_odb = bool(keep_odb)

    def run(
        self,
        spec: JointHandoffSpec,
        output_dir: str | Path,
        *,
        job_name: str | None = None,
    ) -> AbaqusRunResult:
        """Stage, solve, export, and collect Abaqus 2025 results for ``spec``."""
        t0 = time.perf_counter()
        exe = find_abaqus_executable(self._explicit_exe)

        try:
            from structai.abaqus.templates import get_template_generator
        except ImportError as exc:
            raise ImportError(
                "structai.abaqus.templates is required to generate Abaqus joint scripts."
            ) from exc

        raw_job = job_name if job_name is not None else f"{spec.node_id}_{spec.case_name}"
        safe_job = sanitize_ascii_job_name(raw_job)

        staging_dir = self.staging_root / safe_job
        staging_dir.mkdir(parents=True, exist_ok=True)
        _clean_stale_job_files(staging_dir, safe_job)

        stage_handoff = staging_dir / "handoff_spec.json"
        stage_run_script = staging_dir / "run_joint.py"
        stage_export_script = staging_dir / "export_odb.py"
        stage_odb = staging_dir / f"{safe_job}.odb"
        stage_sta = staging_dir / f"{safe_job}.sta"
        stage_vtu = staging_dir / f"{safe_job}.vtu"
        stage_summary = staging_dir / f"{safe_job}_summary.json"

        save_handoff_spec(spec, stage_handoff)

        spec_arg = str(stage_handoff) if str(stage_handoff).isascii() else stage_handoff.name
        gen_fn = get_template_generator(spec.joint_type)
        run_script_text = gen_fn(spec_arg, job_name=safe_job, num_cpus=self.num_cpus)
        stage_run_script.write_text(run_script_text, encoding="ascii")

        odb_arg = str(stage_odb) if str(stage_odb).isascii() else stage_odb.name
        vtu_arg = str(stage_vtu) if str(stage_vtu).isascii() else stage_vtu.name
        summary_arg = str(stage_summary) if str(stage_summary).isascii() else stage_summary.name
        export_script_text = generate_odb_export_script(
            odb_arg,
            vtu_arg,
            summary_arg,
            fy_mpa=spec.material_fy_mpa,
        )
        stage_export_script.write_text(export_script_text, encoding="ascii")

        cae_proc = subprocess.run(
            [str(exe), "cae", f"noGUI={stage_run_script.name}"],
            cwd=str(staging_dir),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=self.timeout_s,
            check=False,
        )

        sta_text = stage_sta.read_text(encoding="utf-8", errors="replace") if stage_sta.is_file() else ""
        if (
            cae_proc.returncode != 0
            or not stage_odb.is_file()
            or _ABAQUS_SUCCESS_MARKER not in sta_text
        ):
            diag = _collect_diagnostics(staging_dir, safe_job, cae_proc.stdout, cae_proc.stderr)
            raise RuntimeError(
                f"Abaqus CAE job '{safe_job}' failed (returncode={cae_proc.returncode}).\n{diag}"
            )

        exp_proc = subprocess.run(
            [str(exe), "python", stage_export_script.name],
            cwd=str(staging_dir),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=self.timeout_s,
            check=False,
        )
        if exp_proc.returncode != 0 or not stage_vtu.is_file() or not stage_summary.is_file():
            diag = _collect_diagnostics(staging_dir, safe_job, exp_proc.stdout, exp_proc.stderr)
            raise RuntimeError(
                f"Abaqus ODB export failed for '{safe_job}' (returncode={exp_proc.returncode}).\n{diag}"
            )

        summary = load_abaqus_result_summary(stage_summary)

        out_dir = Path(output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        out_handoff = out_dir / "handoff_spec.json"
        out_vtu = out_dir / f"{safe_job}.vtu"
        out_summary = out_dir / f"{safe_job}_summary.json"
        out_sta = out_dir / f"{safe_job}.sta"

        shutil.copy2(stage_handoff, out_handoff)
        shutil.copy2(stage_vtu, out_vtu)
        shutil.copy2(stage_summary, out_summary)
        if stage_sta.is_file():
            shutil.copy2(stage_sta, out_sta)

        final_odb_path = stage_odb
        if self.keep_odb:
            out_odb = out_dir / f"{safe_job}.odb"
            shutil.copy2(stage_odb, out_odb)
            final_odb_path = out_odb

        jgj7_report: Jgj7ComparisonReport | None = None
        if spec.joint_type == JointType.WELDED_HOLLOW_SPHERE:
            jgj7_report = compare_abaqus_vs_jgj7(spec, summary.model_dump())

        log_tail = _tail_text(stage_sta, max_lines=15) or "\n".join(
            cae_proc.stdout.splitlines()[-15:]
        )
        elapsed_s = time.perf_counter() - t0

        return AbaqusRunResult(
            job_name=safe_job,
            joint_type=spec.joint_type,
            node_id=spec.node_id,
            case_name=spec.case_name,
            staging_dir=str(staging_dir),
            output_dir=str(out_dir),
            vtu_path=str(out_vtu),
            summary_path=str(out_summary),
            odb_path=str(final_odb_path),
            handoff_path=str(out_handoff),
            summary=summary,
            jgj7_report=jgj7_report,
            elapsed_s=elapsed_s,
            converged=summary.converged,
            log_tail=log_tail,
        )


__all__ = [
    "AbaqusJointRunner",
    "AbaqusRunResult",
    "find_abaqus_executable",
    "sanitize_ascii_job_name",
]
