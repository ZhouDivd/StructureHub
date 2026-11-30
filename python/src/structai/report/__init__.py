"""Unified Markdown & Word structural engineering calculation book generator."""

from __future__ import annotations

import re
from pathlib import Path

from pydantic import BaseModel, Field

from structai.abaqus.jgj7 import Jgj7ComparisonReport
from structai.codes.models import CodeCheckReport, StructureSystem
from structai.report.docx_report import build_docx_report
from structai.report.markdown_report import build_markdown_report, resolve_report_title
from structai.run_manifest import RunManifest, load_manifest
from structai.usm import UsmModel
from structai.yjk.out_parser import YjkParsedResults, parse_yjk_output_dir

_UNSAFE_FILENAME_RE = re.compile(r'[<>:"/\\|?*\s]+')


class ReportBundle(BaseModel):
    """Artifacts and summary metadata returned by ``generate_calculation_book``."""

    project: str
    title: str
    markdown_path: str
    docx_path: str
    embedded_images: dict[str, str] = Field(default_factory=dict)
    overall_status: str
    exceedance_count: int


def _sanitize_stem(name: str) -> str:
    cleaned = _UNSAFE_FILENAME_RE.sub("_", (name or "").strip()).strip("_.")
    return cleaned or "calculation_book"


def _render_default_figures(
    model: UsmModel,
    code_report: CodeCheckReport,
    figures_dir: Path,
    stem: str,
    background_color: str,
) -> dict[str, Path]:
    """Render standard white-background 3D engineering figures into ``figures_dir``."""
    from structai.viewer import (
        DisplayOptions,
        ForceComponent,
        ViewerMode,
        render_multiview_grid,
        render_snapshot,
        resolve_default_case,
    )

    figures_dir.mkdir(parents=True, exist_ok=True)
    project = code_report.project or model.meta.project

    if model.results is not None:
        default_case = resolve_default_case(model)
    elif model.combinations:
        default_case = model.combinations[0].id
    else:
        default_case = ""

    force_comp = (
        ForceComponent.P
        if code_report.structure_system == StructureSystem.SPACE_GRID
        else ForceComponent.M3
    )

    multiview_path = render_multiview_grid(
        model,
        figures_dir / f"{stem}_multiview.png",
        options=DisplayOptions(
            mode=ViewerMode.MODEL,
            background_color=background_color,
        ),
        title=f"{project} — 结构三维多视图",
    )

    deformed_title = f"{project} — 结构变形图 ({default_case})" if default_case else f"{project} — 结构变形图"
    deformed_path = render_snapshot(
        model,
        figures_dir / f"{stem}_deformed.png",
        options=DisplayOptions(
            mode=ViewerMode.DEFORMED,
            case_name=default_case,
            background_color=background_color,
        ),
        title=deformed_title,
    )

    force_label = force_comp.name
    force_title = (
        f"{project} — 内力图 ({force_label}, {default_case})"
        if default_case
        else f"{project} — 内力图 ({force_label})"
    )
    force_path = render_snapshot(
        model,
        figures_dir / f"{stem}_force_diagram.png",
        options=DisplayOptions(
            mode=ViewerMode.FORCE_DIAGRAM,
            case_name=default_case,
            force_component=force_comp,
            background_color=background_color,
        ),
        title=force_title,
    )

    return {
        "multiview": multiview_path,
        "deformed": deformed_path,
        "force_diagram": force_path,
    }


def generate_calculation_book(
    model: UsmModel,
    output_dir: str | Path,
    *,
    basename: str | None = None,
    code_report: CodeCheckReport | None = None,
    jgj7_report: Jgj7ComparisonReport | None = None,
    extra_images: dict[str, str | Path] | None = None,
    auto_render: bool = True,
    background_color: str = "white",
    title: str = "",
    run_manifest: RunManifest | str | Path | None = None,
    yjk_results: YjkParsedResults | None = None,
    yjk_design_dir: str | Path | None = None,
) -> ReportBundle:
    """Run code checks (if omitted), render figures, and export both .md and .docx books.

    ``run_manifest`` optionally links the book to a specific solver run; pass either a
    :class:`RunManifest` or a path to a ``*_run_manifest.json`` file.
    """
    if code_report is None:
        from structai.codes import run_code_checks

        code_report = run_code_checks(model)

    resolved_yjk = yjk_results
    if resolved_yjk is None and yjk_design_dir is not None:
        d_path = Path(yjk_design_dir)
        if d_path.is_dir():
            resolved_yjk = parse_yjk_output_dir(d_path)

    resolved_manifest: RunManifest | None
    if run_manifest is None or isinstance(run_manifest, RunManifest):
        resolved_manifest = run_manifest
    else:
        resolved_manifest = load_manifest(run_manifest)

    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    project_name = code_report.project or model.meta.project
    stem = _sanitize_stem(basename if basename is not None else project_name)
    resolved_title = resolve_report_title(model, code_report, title)

    image_paths: dict[str, Path] = {}
    if auto_render:
        image_paths.update(
            _render_default_figures(
                model,
                code_report,
                out_dir / "figures",
                stem,
                background_color,
            )
        )
    if extra_images:
        for key, raw_path in extra_images.items():
            image_paths[key] = Path(raw_path)

    md_path = build_markdown_report(
        model,
        code_report,
        out_dir / f"{stem}.md",
        image_paths=image_paths or None,
        jgj7_report=jgj7_report,
        title=resolved_title,
        run_manifest=resolved_manifest,
        yjk_results=resolved_yjk,
    )
    docx_path = build_docx_report(
        model,
        code_report,
        out_dir / f"{stem}.docx",
        image_paths=image_paths or None,
        jgj7_report=jgj7_report,
        title=resolved_title,
        run_manifest=resolved_manifest,
        yjk_results=resolved_yjk,
    )

    return ReportBundle(
        project=project_name,
        title=resolved_title,
        markdown_path=str(md_path),
        docx_path=str(docx_path),
        embedded_images={k: str(v) for k, v in image_paths.items()},
        overall_status=code_report.overall_status.value,
        exceedance_count=len(code_report.exceedances),
    )


__all__ = [
    "ReportBundle",
    "build_docx_report",
    "build_markdown_report",
    "generate_calculation_book",
]
