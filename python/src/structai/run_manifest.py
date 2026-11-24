"""Run traceability manifests: bind every solver run to its exact inputs and outputs.

Each ETABS/Abaqus execution writes a ``*_run_manifest.json`` next to its results, so a
calculation book can always be traced back to the precise model file (sha256), solver,
unit system, equilibrium evidence and wall-clock time that produced it.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from structai.usm.schema import UsmModel

MANIFEST_SUFFIX = "_run_manifest.json"


class ArtifactFingerprint(BaseModel):
    """Content fingerprint of one input/output file participating in a run."""

    path: str
    sha256: str = ""
    size_bytes: int = 0
    exists: bool = True


def sha256_file(path: str | Path, chunk_size: int = 1024 * 1024) -> str:
    """Stream a file's SHA-256 hex digest (safe for multi-GB solver outputs)."""
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


def fingerprint(path: str | Path) -> ArtifactFingerprint:
    """Fingerprint ``path``; missing files are recorded explicitly instead of raising."""
    target = Path(path)
    if not target.is_file():
        return ArtifactFingerprint(path=str(target), exists=False)
    return ArtifactFingerprint(
        path=str(target),
        sha256=sha256_file(target),
        size_bytes=target.stat().st_size,
    )


def utc_now_iso() -> str:
    """Current UTC timestamp in ISO-8601 with explicit offset."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def model_statistics(model: UsmModel) -> dict[str, int]:
    """Compact model-size counters stored in the manifest."""
    return {
        "nodes": len(model.nodes),
        "members": len(model.members),
        "areas": len(model.areas),
        "materials": len(model.materials),
        "sections": len(model.sections),
        "load_patterns": len(model.load_patterns),
        "combinations": len(model.combinations),
        "modal_modes": len(model.results.modal) if model.results is not None else 0,
    }


class RunManifest(BaseModel):
    """Traceability record for one solver/post-processing run."""

    manifest_version: Literal["1.0"] = "1.0"
    run_id: str = Field(default_factory=lambda: uuid.uuid4().hex[:12])
    tool: str
    action: str
    solver: str
    solver_version: str = ""
    unit_system: str
    started_utc: str
    finished_utc: str = ""
    elapsed_s: float = 0.0
    status: Literal["succeeded", "failed"] = "succeeded"
    error: str = ""
    inputs: list[ArtifactFingerprint] = Field(default_factory=list)
    outputs: list[ArtifactFingerprint] = Field(default_factory=list)
    model_stats: dict[str, int] = Field(default_factory=dict)
    equilibrium: dict[str, Any] = Field(default_factory=dict)
    notes: str = ""


def start_manifest(
    tool: str,
    action: str,
    solver: str,
    unit_system: str,
    *,
    solver_version: str = "",
    started_utc: str | None = None,
) -> RunManifest:
    """Create a manifest stamped with the run start time."""
    return RunManifest(
        tool=tool,
        action=action,
        solver=solver,
        solver_version=solver_version,
        unit_system=unit_system,
        started_utc=started_utc or utc_now_iso(),
    )


def finalize_manifest(
    manifest: RunManifest,
    *,
    inputs: list[str | Path] | None = None,
    outputs: list[str | Path] | None = None,
    model: UsmModel | None = None,
    equilibrium: dict[str, Any] | None = None,
    status: Literal["succeeded", "failed"] = "succeeded",
    error: str = "",
    elapsed_s: float = 0.0,
    notes: str = "",
) -> RunManifest:
    """Fill in results/fingerprints and stamp the finish time."""
    if inputs is not None:
        manifest.inputs = [fingerprint(p) for p in inputs]
    if outputs is not None:
        manifest.outputs = [fingerprint(p) for p in outputs]
    if model is not None:
        manifest.model_stats = model_statistics(model)
    if equilibrium is not None:
        manifest.equilibrium = equilibrium
    manifest.status = status
    manifest.error = error
    manifest.elapsed_s = round(float(elapsed_s), 3)
    manifest.notes = notes
    manifest.finished_utc = utc_now_iso()
    return manifest


def manifest_path_for(output_path: str | Path) -> Path:
    """Manifest location next to a run's primary output (e.g. results USM or .vtu)."""
    target = Path(output_path)
    return target.with_name(f"{target.stem}{MANIFEST_SUFFIX}")


def write_manifest(manifest: RunManifest, path: str | Path) -> Path:
    """Persist the manifest as UTF-8 JSON, creating parent directories."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(manifest.model_dump_json(indent=2), encoding="utf-8")
    return target


def load_manifest(path: str | Path) -> RunManifest:
    """Read a manifest from disk."""
    return RunManifest.model_validate_json(Path(path).read_text(encoding="utf-8"))


def find_manifest_for_usm(usm_path: str | Path) -> RunManifest | None:
    """Locate the manifest written beside a results USM file, if any."""
    candidate = manifest_path_for(usm_path)
    if not candidate.is_file():
        return None
    try:
        return load_manifest(candidate)
    except Exception:
        return None


def _format_equilibrium_line(equilibrium: dict[str, Any]) -> str:
    if not equilibrium:
        return "未记录"
    kind = equilibrium.get("kind", "")
    if kind == "etabs_static_equilibrium":
        passed = equilibrium.get("all_passed")
        verdict = "全部通过" if passed else "未通过"
        return (
            f"ETABS 静力平衡：{verdict}；最大相对误差 "
            f"{equilibrium.get('max_relative_error', float('nan')):.3e}；"
            f"校核工况数 {equilibrium.get('case_count', 0)}"
        )
    if kind == "free_joint_equilibrium":
        gate = equilibrium.get("gate", "")
        if gate == "exempt":
            return (
                f"自由节点平衡：豁免（原因 {equilibrium.get('exemption_reason', '')}），"
                f"残差比 {equilibrium.get('residual_force_ratio', 0.0):.3e} 仅为记录值，"
                "不构成自由节点平衡验证"
            )
        return (
            f"自由节点平衡：通过；残差力比 {equilibrium.get('residual_force_ratio', 0.0):.3e}、"
            f"残差矩比 {equilibrium.get('residual_moment_ratio', 0.0):.3e}，"
            f"容差 {equilibrium.get('tolerance', 0.005):.3f}"
        )
    return str(equilibrium)


def manifest_markdown_lines(manifest: RunManifest) -> list[str]:
    """Render the traceability appendix shared by Markdown and Word books."""
    lines = [
        "## 附录 A 运行溯源（Run Traceability）",
        "",
        f"- **Run ID**: `{manifest.run_id}`（清单版本 {manifest.manifest_version}）",
        f"- **求解工具**: {manifest.solver}（action=`{manifest.action}`，工具 `{manifest.tool}`）",
        f"- **单位制**: `{manifest.unit_system}`",
        f"- **开始时间 (UTC)**: {manifest.started_utc}",
        f"- **完成时间 (UTC)**: {manifest.finished_utc}",
        f"- **耗时**: {manifest.elapsed_s:.3f} s；**运行状态**: {manifest.status}",
        f"- **平衡校核**: {_format_equilibrium_line(manifest.equilibrium)}",
    ]
    if manifest.error:
        lines.append(f"- **错误信息**: {manifest.error}")
    if manifest.model_stats:
        stats = ", ".join(f"{k}={v}" for k, v in manifest.model_stats.items())
        lines.append(f"- **模型规模**: {stats}")
    for label, artifacts in (("输入", manifest.inputs), ("输出", manifest.outputs)):
        for art in artifacts:
            digest = art.sha256[:16] + "…" if art.sha256 else "文件缺失"
            lines.append(f"- **{label}指纹**: `{art.path}`；sha256=`{digest}`；{art.size_bytes} B")
    lines.extend(
        [
            "",
            "> 本附录将本计算书与一次具体求解运行一一对应；模型内容以 sha256 指纹为准，"
            "指纹不一致即表示计算书与当前模型不再匹配。",
            "",
        ]
    )
    return lines


def manifest_table_rows(manifest: RunManifest) -> list[list[str]]:
    """Two-column rows for the Word traceability appendix."""
    rows = [
        ["Run ID", f"{manifest.run_id}（清单版本 {manifest.manifest_version}）"],
        ["求解工具", f"{manifest.solver}（action={manifest.action}，工具 {manifest.tool}）"],
        ["单位制", manifest.unit_system],
        ["开始时间 (UTC)", manifest.started_utc],
        ["完成时间 (UTC)", manifest.finished_utc],
        ["耗时 / 状态", f"{manifest.elapsed_s:.3f} s / {manifest.status}"],
        ["平衡校核", _format_equilibrium_line(manifest.equilibrium)],
    ]
    if manifest.error:
        rows.append(["错误信息", manifest.error])
    if manifest.model_stats:
        rows.append(["模型规模", ", ".join(f"{k}={v}" for k, v in manifest.model_stats.items())])
    for label, artifacts in (("输入", manifest.inputs), ("输出", manifest.outputs)):
        for art in artifacts:
            digest = art.sha256[:16] + "…" if art.sha256 else "文件缺失"
            rows.append([f"{label}指纹", f"{art.path} | sha256={digest} | {art.size_bytes} B"])
    return rows


__all__ = [
    "ArtifactFingerprint",
    "MANIFEST_SUFFIX",
    "RunManifest",
    "finalize_manifest",
    "find_manifest_for_usm",
    "fingerprint",
    "load_manifest",
    "manifest_markdown_lines",
    "manifest_path_for",
    "manifest_table_rows",
    "model_statistics",
    "sha256_file",
    "start_manifest",
    "utc_now_iso",
    "write_manifest",
]
