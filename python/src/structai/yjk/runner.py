"""Headless YJK 8.1 solver runner writing full project artifacts directly in the designated directory."""

from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from structai.run_manifest import (
    finalize_manifest,
    manifest_path_for,
    start_manifest,
    write_manifest,
)
from structai.runners.yjk_bridge import YdbExportReport, export_ydb
from structai.usm.schema import (
    ModalResult,
    ReactionResult,
    UsmModel,
    load_usm,
    save_usm,
)
from structai.usm.validate import assert_valid_usm
from structai.yjk.out_parser import (
    YjkParsedResults,
    parse_yjk_output_dir,
    populate_usm_from_yjk_results,
)

DEFAULT_YJK_STAGE_ROOT = Path(r"C:\Temp\structai_yjk_run")

_CANDIDATE_YJK_EXES: tuple[Path, ...] = (
    Path(r"C:\YJKS\YJKS_8_1_0\yjks.exe"),
    Path(r"C:\YJKS\YJKS_8_0_0\yjks.exe"),
)


def discover_yjk_exe() -> Path | None:
    """Locate the installed YJK main executable (`yjks.exe`)."""
    env_path = os.environ.get("STRUCTAI_YJK_EXE", "").strip()
    if env_path:
        p = Path(env_path)
        if p.is_file():
            return p
    for cand in _CANDIDATE_YJK_EXES:
        if cand.is_file():
            return cand
    return None


def is_yjk_launcher_running() -> bool:
    """Return True if ``YjkLauncher.exe`` is active on the current Windows session."""
    if os.name != "nt":
        return False
    proc = subprocess.run(
        ["tasklist", "/FI", "IMAGENAME eq YjkLauncher.exe", "/NH"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        stdin=subprocess.DEVNULL,
        timeout=10.0,
        check=False,
    )
    return "YjkLauncher.exe" in (proc.stdout or "")


def _is_process_admin() -> bool:
    if os.name != "nt":
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def build_yjk_headless_script(
    *,
    work_dir: str | Path,
    ydb_path: str | Path,
    proj_name: str = "structai_yjk",
    ui_log_path: str | Path,
    run_design: bool = True,
) -> str:
    """Build a YJK 8.1 raw inner ``.scr`` script using Windows CRLF line endings."""
    work_str = str(Path(work_dir))
    proj_path = str(Path(work_dir) / f"{proj_name}.yjk")
    ydb_str = str(Path(ydb_path))
    log_str = str(Path(ui_log_path))

    lines = [
        f'UISetLogFile, "{log_str}", 0;',
        f'UISetCurrentDirectory, "{work_str}";',
        f'yjk_opennew, "{proj_path}";',
        f'yjk_importydb, "{ydb_str}";',
        "yjk_repairex;",
        "yjk_gencaldata;",
        "yjk_movedatabase;",
        "yjkspre_enterspre;",
        "SetCurrentLabel, IDSPRE_ROOT;",
        "yjkSPre_GenData;",
    ]
    if run_design:
        lines.extend([
            "yjkdesign_dsncalculating_cal_design;",
            "SetCurrentLabel, IDDSN_DSP;",
        ])
    lines.append("Exit;")
    return "\r\n".join(lines) + "\r\n"


def _decode_yjk_log(raw: bytes) -> str:
    """Decode YJK ``uiscript.log`` supporting UTF-16 LE (YJK 8.1 default) and GBK/UTF-8."""
    if raw.startswith(b"\xff\xfe") or b"E\x00x\x00i\x00t\x00" in raw or raw.count(b"\x00") > len(raw) // 8:
        return raw.decode("utf-16-le", errors="replace").lstrip("\ufeff")
    return raw.decode("gbk", errors="replace")


def _is_uiscript_complete(log_path: Path) -> bool:
    """Return True once ``Exit;`` and the closing divider line have flushed to ``log_path``."""
    if not log_path.is_file():
        return False
    try:
        raw = log_path.read_bytes()
    except OSError:
        return False
    text = _decode_yjk_log(raw)
    exit_idx = text.find("Exit;")
    if exit_idx < 0:
        return False
    tail = text[exit_idx:]
    return "------Ok" in tail and "----------------------------------------" in tail


def _collect_yjk_solver_diagnostics(
    work_dir: Path,
    ui_log_path: Path,
) -> tuple[list[str], list[str]]:
    """Inspect YJK solver/check logs for ``[ERRO]`` failures and ``[WARN]`` summaries."""
    errors: list[str] = []
    warnings: list[str] = []
    seen_errors: set[str] = set()

    def _add_err(msg: str) -> None:
        cleaned = msg.strip()
        if cleaned and cleaned not in seen_errors:
            seen_errors.add(cleaned)
            errors.append(cleaned)

    fea_err_path = work_dir / "fea.dat-ERR.txt"
    has_restraint_err = False
    if fea_err_path.is_file():
        text = fea_err_path.read_bytes().decode("gb18030", errors="replace")
        for raw_line in text.splitlines():
            line = raw_line.strip()
            if "[ERRO]" in line:
                msg = line.split("[ERRO]", 1)[1].strip() or line
                if "缺少约束" in msg:
                    has_restraint_err = True
                _add_err(msg)
                if len(errors) >= 15:
                    break

    if not has_restraint_err:
        m0_err_path = work_dir / "中间数据" / "Yjkcombine_M0" / "M0.ERR.txt"
        if m0_err_path.is_file():
            m0_text = m0_err_path.read_bytes().decode("gb18030", errors="replace")
            m0_added = 0
            for raw_line in m0_text.splitlines():
                line = raw_line.strip()
                if not line or line.startswith("=") or line.startswith("自由度编号"):
                    continue
                _add_err(line)
                m0_added += 1
                if m0_added >= 10:
                    break

    if ui_log_path.is_file():
        ui_text = _decode_yjk_log(ui_log_path.read_bytes())
        for raw_line in ui_text.splitlines():
            line = raw_line.strip()
            if "整体模型计算时出错" in line or "计算失败" in line:
                if not errors:
                    _add_err(line)
                break

    check_path = work_dir / "设计结果" / "check.out"
    if check_path.is_file():
        check_text = _decode_yjk_log(check_path.read_bytes())
        warn_msgs: list[str] = []
        check_err_count = 0
        for raw_line in check_text.splitlines():
            line = raw_line.strip()
            if "[ERRO]" in line and check_err_count < 5:
                msg = line.split("[ERRO]", 1)[1].strip() or line
                _add_err(msg)
                check_err_count += 1
            elif "[WARN]" in line:
                warn_msgs.append(line.split("[WARN]", 1)[1].strip() or line)
        if warn_msgs:
            warnings.append(f"check.out: {len(warn_msgs)} 条警告（首条: {warn_msgs[0]}）")

    return errors, warnings


class YjkRunSummary(BaseModel):
    """Structured summary emitted by :class:`YjkRunner`."""

    model_config = ConfigDict(extra="ignore")

    ok: bool = True
    solver: str = "YJK 8.1.0"
    input_usm: str = ""
    output_usm: str = ""
    ydb_path: str = ""
    mapping_path: str = ""
    stage_dir: str = ""
    project_dir: str = ""
    design_result_dir: str = ""
    manifest_path: str = ""
    elapsed_s: float = 0.0
    export_report: dict[str, Any] = Field(default_factory=dict)
    concrete_unit_weight_kn_m3: float = 0.0
    dead_mass_t: float = 0.0
    live_mass_t: float = 0.0
    total_mass_t: float = 0.0
    modal_mass_x_pct: float = 0.0
    modal_mass_y_pct: float = 0.0
    torsion_period_ratio: float = 0.0
    modal: list[ModalResult] = Field(default_factory=list)
    base_reactions: dict[str, ReactionResult] = Field(default_factory=dict)
    drift_cases: dict[str, list[dict[str, Any]]] = Field(default_factory=dict)
    member_force_case_counts: dict[str, int] = Field(default_factory=dict)
    concrete_design_count: int = 0
    solver_errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class YjkRunner:
    """Orchestrates USM -> YDB -> YJK 8.1 headless solve -> ``.out`` parsing -> USM results."""

    def __init__(
        self,
        *,
        yjk_exe: str | Path | None = None,
        stage_root: str | Path = DEFAULT_YJK_STAGE_ROOT,
        timeout_s: float = 180.0,
        auth_grace_s: float = 40.0,
    ) -> None:
        self.yjk_exe = Path(yjk_exe) if yjk_exe else discover_yjk_exe()
        self.stage_root = Path(stage_root)
        self.timeout_s = float(timeout_s)
        self.auth_grace_s = float(auth_grace_s)

    def _spawn_yjks(self, scr_path: Path, yjk_dir: Path) -> int:
        exe_str = str(self.yjk_exe)
        args_str = f'-nosplash -invisible /nosplash /script "{scr_path}"'
        if _is_process_admin():
            proc = subprocess.Popen(
                [exe_str, "-nosplash", "-invisible", "/nosplash", "/script", str(scr_path)],
                cwd=str(yjk_dir),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return int(proc.pid)

        ps_cmd = (
            f'$p = Start-Process -FilePath "{exe_str}" '
            f'-ArgumentList \'{args_str}\' '
            f'-WorkingDirectory "{yjk_dir}" -Verb RunAs -PassThru; '
            "Write-Output $p.Id"
        )
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            stdin=subprocess.DEVNULL,
            timeout=20.0,
            check=False,
        )
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or f"exit={proc.returncode}").strip()
            raise RuntimeError(f"Failed to launch elevated yjks.exe via RunAs: {err}")
        pid_line = (proc.stdout or "").strip().splitlines()[-1].strip()
        if not pid_line.isdigit():
            raise RuntimeError(f"Unexpected RunAs PID output from PowerShell: {proc.stdout!r}")
        return int(pid_line)

    @staticmethod
    def _is_pid_alive(pid: int) -> bool:
        if pid <= 0:
            return False
        proc = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            stdin=subprocess.DEVNULL,
            timeout=10.0,
            check=False,
        )
        return str(pid) in (proc.stdout or "")

    @staticmethod
    def _terminate_pid(pid: int) -> None:
        if pid <= 0:
            return
        if _is_process_admin():
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/F"],
                capture_output=True,
                stdin=subprocess.DEVNULL,
                timeout=10.0,
                check=False,
            )
            return
        # Worker was launched via RunAs; close/stop gently if still alive.
        ps_stop = (
            f"$p = Get-Process -Id {pid} -ErrorAction SilentlyContinue; "
            "if ($p) { try { $p.CloseMainWindow() | Out-Null } catch {}; "
            "try { Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue } catch {} }"
        )
        subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_stop],
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=10.0,
            check=False,
        )

    def _execute_script(self, scr_path: Path, ui_log_path: Path, work_dir: Path) -> None:
        if self.yjk_exe is None or not self.yjk_exe.is_file():
            raise FileNotFoundError(
                "YJK 8.1 executable (yjks.exe) not found. "
                "Set STRUCTAI_YJK_EXE or install under C:\\YJKS\\YJKS_8_1_0."
            )
        yjk_dir = self.yjk_exe.parent
        pid = self._spawn_yjks(scr_path, yjk_dir)
        t0 = time.monotonic()
        completed = False
        try:
            while time.monotonic() - t0 < self.timeout_s:
                if _is_uiscript_complete(ui_log_path):
                    time.sleep(1.5)
                    completed = True
                    break
                elapsed = time.monotonic() - t0
                if not ui_log_path.is_file() and elapsed > self.auth_grace_s:
                    if is_yjk_launcher_running():
                        launcher_hint = (
                            "YjkLauncher.exe is running; "
                            "ensure account/dongle authorization succeeded."
                        )
                    else:
                        launcher_hint = (
                            "YjkLauncher.exe is not running; "
                            "open YJK 8.1 via desktop launcher once to refresh authorization."
                        )
                    raise RuntimeError(
                        f"YJK headless execution produced no uiscript log within {self.auth_grace_s:.0f}s "
                        f"(likely authorization check dialog). {launcher_hint}"
                    )
                if not self._is_pid_alive(pid) and elapsed > 5.0:
                    completed = _is_uiscript_complete(ui_log_path)
                    break
                time.sleep(2.0)
        finally:
            if self._is_pid_alive(pid):
                self._terminate_pid(pid)

        if not completed and not _is_uiscript_complete(ui_log_path):
            log_tail = ""
            if ui_log_path.is_file():
                log_tail = _decode_yjk_log(ui_log_path.read_bytes())[-1000:]
            raise TimeoutError(
                f"YJK headless calculation did not finish within {self.timeout_s:.0f}s in '{work_dir}'. "
                f"uiLog tail: {log_tail}"
            )

    def run(
        self,
        usm_path: str | Path,
        output_usm_path: str | Path,
        *,
        project_dir: str | Path | None = None,
        copy_design_dir: str | Path | None = None,
        cleanup_temp_stage: bool = True,
        run_design: bool = True,
        story_height_m: float | None = None,
        preprocess_params: Any = None,
        dry_run_existing_dir: str | Path | None = None,
    ) -> tuple[UsmModel, YjkRunSummary]:
        """Run full USM -> YDB -> YJK 8.1 solve -> result extraction back to ``output_usm_path``."""
        resolved_in = Path(usm_path).resolve()
        resolved_out = Path(output_usm_path).resolve()
        resolved_out.parent.mkdir(parents=True, exist_ok=True)

        model = load_usm(resolved_in)
        assert_valid_usm(model)

        if project_dir is not None and str(project_dir).strip():
            target_project_dir: Path | None = Path(project_dir).expanduser().resolve()
        elif dry_run_existing_dir is None:
            resolved_stage_root = self.stage_root.resolve()
            try:
                resolved_out.parent.relative_to(resolved_stage_root)
                out_in_stage = True
            except ValueError:
                out_in_stage = False
            target_project_dir = None if out_in_stage else resolved_out.parent
        else:
            target_project_dir = None

        run_id = uuid.uuid4().hex[:8]
        if dry_run_existing_dir is None and target_project_dir is not None:
            stage_dir = target_project_dir
            used_temp_stage = False
        else:
            stage_dir = (self.stage_root / f"run_{run_id}").resolve()
            used_temp_stage = True
        stage_dir.mkdir(parents=True, exist_ok=True)

        ydb_path = stage_dir / "model.ydb"
        map_path = stage_dir / "model.ydb.mapping.json"
        work_dir = stage_dir
        ui_log = stage_dir / "uiscript.log"
        scr_path = stage_dir / "run_yjk.scr"

        manifest = start_manifest(
            tool="structai-yjk",
            action="yjk_run_and_pull",
            solver="YJK 8.1.0",
            solver_version="8.1.0",
            unit_system=model.meta.units,
        )
        t_start = time.perf_counter()
        try:
            exp_report: YdbExportReport = export_ydb(
                resolved_in,
                ydb_path,
                story_height_m=story_height_m,
                mapping_path=map_path,
                preprocess_params=preprocess_params,
            )

            solver_errors: list[str] = []
            solver_warnings: list[str] = []
            if dry_run_existing_dir is not None:
                design_dir = Path(dry_run_existing_dir).resolve()
            else:
                scr_text = build_yjk_headless_script(
                    work_dir=work_dir,
                    ydb_path=ydb_path,
                    proj_name="model",
                    ui_log_path=ui_log,
                    run_design=run_design,
                )
                scr_path.write_bytes(scr_text.encode("mbcs", errors="replace"))
                self._execute_script(scr_path, ui_log, work_dir)
                solver_errors, solver_warnings = _collect_yjk_solver_diagnostics(work_dir, ui_log)
                design_dir = work_dir / "设计结果"
                if not design_dir.is_dir():
                    design_dir = work_dir
                if (
                    run_design
                    and not (design_dir / "wmass.out").is_file()
                    and not (design_dir / "wzq.out").is_file()
                    and not solver_errors
                ):
                    solver_errors.append(
                        "YJK 8.1 completed script without generating wmass.out/wzq.out in 设计结果."
                    )

            if copy_design_dir is not None:
                dest = Path(copy_design_dir).resolve()
                dest.mkdir(parents=True, exist_ok=True)
                if design_dir.is_dir() and design_dir != dest:
                    shutil.copytree(design_dir, dest, dirs_exist_ok=True)

            parsed: YjkParsedResults = parse_yjk_output_dir(design_dir)
            out_model = populate_usm_from_yjk_results(model, parsed, mapping_path=map_path)
            assert_valid_usm(out_model)
            save_usm(out_model, resolved_out)

            final_ydb_path = ydb_path
            final_map_path = map_path
            final_design_dir = design_dir
            if dry_run_existing_dir is None and used_temp_stage and target_project_dir is not None:
                target_project_dir.mkdir(parents=True, exist_ok=True)
                shutil.copytree(stage_dir, target_project_dir, dirs_exist_ok=True)
                archived_ydb = target_project_dir / ydb_path.name
                if archived_ydb.is_file():
                    final_ydb_path = archived_ydb
                archived_map = target_project_dir / map_path.name
                if archived_map.is_file():
                    final_map_path = archived_map
                archived_design = target_project_dir / "设计结果"
                if archived_design.is_dir():
                    final_design_dir = archived_design
                else:
                    final_design_dir = target_project_dir
                if cleanup_temp_stage:
                    shutil.rmtree(stage_dir, ignore_errors=True)

            final_project_dir = target_project_dir or stage_dir
            run_ok = len(solver_errors) == 0
            m_path = manifest_path_for(resolved_out)
            elapsed_s = round(time.perf_counter() - t_start, 2)
            finalize_manifest(
                manifest,
                inputs=[resolved_in],
                outputs=[resolved_out, final_ydb_path, final_map_path],
                model=out_model,
                status="succeeded" if run_ok else "failed",
                error="; ".join(solver_errors[:5]) if not run_ok else "",
                elapsed_s=elapsed_s,
                notes=f"project_dir={final_project_dir}; stage_dir={stage_dir}; run_design={run_design}",
            )
            write_manifest(manifest, m_path)

            summary = YjkRunSummary(
                ok=run_ok,
                input_usm=str(resolved_in),
                output_usm=str(resolved_out),
                ydb_path=str(final_ydb_path),
                mapping_path=str(final_map_path),
                stage_dir=str(stage_dir),
                project_dir=str(final_project_dir),
                design_result_dir=str(final_design_dir),
                manifest_path=str(m_path),
                elapsed_s=elapsed_s,
                export_report=exp_report.__dict__,
                concrete_unit_weight_kn_m3=parsed.concrete_unit_weight_kn_m3,
                dead_mass_t=parsed.dead_mass_t,
                live_mass_t=parsed.live_mass_t,
                total_mass_t=parsed.total_mass_t,
                modal_mass_x_pct=parsed.modal_mass_x_pct,
                modal_mass_y_pct=parsed.modal_mass_y_pct,
                torsion_period_ratio=parsed.torsion_period_ratio,
                modal=list(out_model.results.modal) if out_model.results else [],
                base_reactions=dict(out_model.results.base_reactions) if out_model.results else {},
                drift_cases={
                    k: [d.model_dump() for d in v]
                    for k, v in (out_model.results.story_drifts.items() if out_model.results else ())
                },
                member_force_case_counts={
                    k: len(v)
                    for k, v in (out_model.results.member_forces.items() if out_model.results else ())
                },
                concrete_design_count=len(out_model.results.concrete_design) if out_model.results else 0,
                solver_errors=solver_errors,
                warnings=[*exp_report.warnings, *solver_warnings, *parsed.warnings],
            )
            return out_model, summary
        except Exception as exc:
            finalize_manifest(
                manifest,
                inputs=[resolved_in],
                outputs=[resolved_out],
                status="failed",
                error=str(exc),
                elapsed_s=round(time.perf_counter() - t_start, 2),
            )
            write_manifest(manifest, manifest_path_for(resolved_out))
            raise
