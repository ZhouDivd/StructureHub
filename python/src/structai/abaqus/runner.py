"""Headless Abaqus 2025 submodel execution runner."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from structai.abaqus.handoff import (
    JointHandoffSpec,
    JointType,
    assert_handoff_solvable,
    equilibrium_exemption,
    save_handoff_spec,
)
from structai.abaqus.jgj7 import Jgj7ComparisonReport, compare_abaqus_vs_jgj7
from structai.abaqus.odb_export import (
    AbaqusResultSummary,
    generate_odb_export_script,
    load_abaqus_result_summary,
)
from structai.run_manifest import (
    finalize_manifest,
    manifest_path_for,
    start_manifest,
    utc_now_iso,
    write_manifest,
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
    ".cae",
    ".jnl",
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
    cae_path: str = ""
    inp_path: str = ""
    summary: AbaqusResultSummary
    jgj7_report: Jgj7ComparisonReport | None = None
    elapsed_s: float
    converged: bool
    log_tail: str = ""
    equilibrium_note: str = ""
    manifest_path: str = ""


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


def _equilibrium_info(spec: JointHandoffSpec, exemption: str | None) -> dict[str, Any]:
    eq = spec.equilibrium
    return {
        "kind": "free_joint_equilibrium",
        "gate": "exempt" if exemption is not None else "passed",
        "residual_force_ratio": eq.residual_force_ratio,
        "residual_moment_ratio": eq.residual_moment_ratio,
        "tolerance": eq.tolerance,
        "exemption_reason": exemption,
        "is_balanced": eq.is_balanced,
    }


def _write_abaqus_manifest(
    *,
    spec: JointHandoffSpec,
    started_utc: str,
    elapsed_s: float,
    inputs: list[str | Path],
    outputs: list[str | Path],
    anchor: str | Path,
    equilibrium_info: dict[str, Any],
    status: Literal["succeeded", "failed"] = "succeeded",
    error: str = "",
) -> Path:
    """Write the traceability manifest for an Abaqus joint run (success or failure)."""
    manifest = start_manifest(
        "structai-abaqus",
        "joint_run",
        "Abaqus 2025",
        "N-mm-MPa",
        started_utc=started_utc,
    )
    finalize_manifest(
        manifest,
        inputs=inputs,
        outputs=outputs,
        equilibrium=equilibrium_info,
        status=status,
        error=error,
        elapsed_s=elapsed_s,
        notes=f"node={spec.node_id}; case={spec.case_name}; joint={spec.joint_type.value}",
    )
    return write_manifest(manifest, manifest_path_for(anchor))


class AbaqusJointRunner:
    """Headless Abaqus 2025 submodel builder, solver, and ODB->VTU exporter."""

    def __init__(
        self,
        abaqus_exe: str | Path | None = None,
        staging_root: str | Path | None = None,
        num_cpus: int = 2,
        timeout_s: int = 300,
        keep_odb: bool = True,
        cleanup_staging: bool = True,
    ) -> None:
        self._explicit_staging_root = staging_root
        self._explicit_exe = abaqus_exe
        self.staging_root = (
            Path(staging_root) if staging_root is not None else Path(r"C:\Temp\structai_abaqus")
        )
        self.num_cpus = max(1, int(num_cpus))
        self.timeout_s = max(1, int(timeout_s))
        self.keep_odb = bool(keep_odb)
        self.cleanup_staging = bool(cleanup_staging)

    def run(
        self,
        spec: JointHandoffSpec,
        output_dir: str | Path,
        *,
        job_name: str | None = None,
    ) -> AbaqusRunResult:
        """Stage, solve, export, and collect Abaqus 2025 results for ``spec``.

        Hard gates applied before any solver launch: free-joint equilibrium residual
        must be within tolerance, and the staging directory must be pure ASCII.
        """
        t0 = time.perf_counter()
        started_utc = utc_now_iso()
        assert_handoff_solvable(spec)
        exemption = equilibrium_exemption(spec.equilibrium)
        equilibrium_info = _equilibrium_info(spec, exemption)
        exe = find_abaqus_executable(self._explicit_exe)

        try:
            from structai.abaqus.templates import get_template_generator
        except ImportError as exc:
            raise ImportError(
                "structai.abaqus.templates is required to generate Abaqus joint scripts."
            ) from exc

        out_dir = Path(output_dir).resolve()
        out_dir.mkdir(parents=True, exist_ok=True)
        raw_job = job_name if job_name is not None else f"{spec.node_id}_{spec.case_name}"
        safe_job = sanitize_ascii_job_name(raw_job)

        if self._explicit_staging_root is None and str(out_dir).isascii():
            staging_dir = out_dir
        else:
            if not str(self.staging_root).isascii():
                raise ValueError(
                    f"Abaqus staging root must be a pure-ASCII path, got '{self.staging_root}'. "
                    "Use e.g. C:\\Temp\\structai_abaqus; never pass a Chinese/non-ASCII path "
                    "to the Abaqus 2025 solver."
                )
            staging_dir = (self.staging_root / safe_job).resolve()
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

        run_kwargs: dict[str, Any] = {
            "cwd": str(staging_dir),
            "stdin": subprocess.DEVNULL,
            "capture_output": True,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "timeout": self.timeout_s,
            "check": False,
        }
        if os.name == "nt":
            # Isolate abq2025.bat from parent console Ctrl+C / window signals (0xC000013A).
            run_kwargs["creationflags"] = (
                getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                | getattr(subprocess, "CREATE_NO_WINDOW", 0)
            )

        cae_proc = subprocess.run(
            [str(exe), "cae", f"noGUI={stage_run_script.name}"],
            **run_kwargs,
        )

        sta_text = stage_sta.read_text(encoding="utf-8", errors="replace") if stage_sta.is_file() else ""
        if (
            cae_proc.returncode != 0
            or not stage_odb.is_file()
            or _ABAQUS_SUCCESS_MARKER not in sta_text
        ):
            diag = _collect_diagnostics(staging_dir, safe_job, cae_proc.stdout, cae_proc.stderr)
            _write_abaqus_manifest(
                spec=spec,
                started_utc=started_utc,
                elapsed_s=time.perf_counter() - t0,
                inputs=[stage_handoff],
                outputs=[],
                anchor=stage_summary,
                equilibrium_info=equilibrium_info,
                status="failed",
                error=f"Abaqus CAE returncode={cae_proc.returncode}",
            )
            raise RuntimeError(
                f"Abaqus CAE job '{safe_job}' failed (returncode={cae_proc.returncode}).\n{diag}"
            )

        exp_proc = subprocess.run(
            [str(exe), "python", stage_export_script.name],
            **run_kwargs,
        )
        if exp_proc.returncode != 0 or not stage_vtu.is_file() or not stage_summary.is_file():
            diag = _collect_diagnostics(staging_dir, safe_job, exp_proc.stdout, exp_proc.stderr)
            _write_abaqus_manifest(
                spec=spec,
                started_utc=started_utc,
                elapsed_s=time.perf_counter() - t0,
                inputs=[stage_handoff],
                outputs=[],
                anchor=stage_summary,
                equilibrium_info=equilibrium_info,
                status="failed",
                error=f"ODB export returncode={exp_proc.returncode}",
            )
            raise RuntimeError(
                f"Abaqus ODB export failed for '{safe_job}' (returncode={exp_proc.returncode}).\n{diag}"
            )

        summary = load_abaqus_result_summary(stage_summary)

        def _copy_if_different(src: Path, dst: Path) -> None:
            if src.is_file() and src.resolve() != dst.resolve():
                shutil.copy2(src, dst)

        out_handoff = out_dir / "handoff_spec.json"
        out_vtu = out_dir / f"{safe_job}.vtu"
        out_summary = out_dir / f"{safe_job}_summary.json"
        out_sta = out_dir / f"{safe_job}.sta"
        out_dat = out_dir / f"{safe_job}.dat"
        out_msg = out_dir / f"{safe_job}.msg"
        out_cae = out_dir / f"{safe_job}.cae"
        out_inp = out_dir / f"{safe_job}.inp"
        out_odb = out_dir / f"{safe_job}.odb"
        stage_dat = staging_dir / f"{safe_job}.dat"
        stage_msg = staging_dir / f"{safe_job}.msg"
        stage_cae = staging_dir / f"{safe_job}.cae"
        stage_inp = staging_dir / f"{safe_job}.inp"

        _copy_if_different(stage_handoff, out_handoff)
        _copy_if_different(stage_vtu, out_vtu)
        _copy_if_different(stage_summary, out_summary)
        _copy_if_different(stage_sta, out_sta)
        _copy_if_different(stage_dat, out_dat)
        _copy_if_different(stage_msg, out_msg)
        _copy_if_different(stage_run_script, out_dir / stage_run_script.name)
        _copy_if_different(stage_export_script, out_dir / stage_export_script.name)

        final_cae_path = ""
        if stage_cae.is_file():
            _copy_if_different(stage_cae, out_cae)
            final_cae_path = str(out_cae)
        final_inp_path = ""
        if stage_inp.is_file():
            _copy_if_different(stage_inp, out_inp)
            final_inp_path = str(out_inp)

        final_odb_path = stage_odb
        if self.keep_odb and stage_odb.is_file():
            _copy_if_different(stage_odb, out_odb)
            final_odb_path = out_odb

        jgj7_report: Jgj7ComparisonReport | None = None
        if spec.joint_type == JointType.WELDED_HOLLOW_SPHERE:
            jgj7_report = compare_abaqus_vs_jgj7(spec, summary.model_dump())

        log_tail = _tail_text(out_sta if out_sta.is_file() else stage_sta, max_lines=15) or "\n".join(
            cae_proc.stdout.splitlines()[-15:]
        )
        elapsed_s = time.perf_counter() - t0

        equilibrium_note = (
            f"Equilibrium gate EXEMPT ({exemption}): residual force ratio "
            f"{spec.equilibrium.residual_force_ratio:.3e} is recorded but not a verified "
            "free-joint balance."
            if exemption is not None
            else f"Equilibrium gate PASSED: free-joint residual force ratio "
            f"{spec.equilibrium.residual_force_ratio:.3e} <= {spec.equilibrium.tolerance:.3f}."
        )

        manifest_outputs = [out_vtu, out_summary]
        if out_sta.is_file():
            manifest_outputs.append(out_sta)
        if final_cae_path:
            manifest_outputs.append(out_cae)
        if final_inp_path:
            manifest_outputs.append(out_inp)
        if self.keep_odb and out_odb.is_file():
            manifest_outputs.append(out_odb)
        manifest_path = _write_abaqus_manifest(
            spec=spec,
            started_utc=started_utc,
            elapsed_s=time.perf_counter() - t0,
            inputs=[out_handoff],
            outputs=manifest_outputs,
            anchor=out_summary,
            equilibrium_info=equilibrium_info,
        )

        if (
            self.cleanup_staging
            and self.keep_odb
            and staging_dir.resolve() != out_dir.resolve()
        ):
            shutil.rmtree(staging_dir, ignore_errors=True)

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
            cae_path=final_cae_path,
            inp_path=final_inp_path,
            summary=summary,
            jgj7_report=jgj7_report,
            elapsed_s=elapsed_s,
            converged=summary.converged,
            log_tail=log_tail,
            equilibrium_note=equilibrium_note,
            manifest_path=str(manifest_path),
        )


__all__ = [
    "AbaqusJointRunner",
    "AbaqusRunResult",
    "find_abaqus_executable",
    "sanitize_ascii_job_name",
]
