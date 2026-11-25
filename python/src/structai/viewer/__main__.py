"""CLI entrypoint for ``python -m structai.viewer``."""

from __future__ import annotations

import argparse
import inspect
import os
import sys
from pathlib import Path
from typing import Any


def build_parser() -> argparse.ArgumentParser:
    """Create the argument parser for the StructAI 3D viewer CLI."""
    parser = argparse.ArgumentParser(
        prog="python -m structai.viewer",
        description="StructAI 3D structural viewer and headless post-processing renderer.",
    )
    parser.add_argument(
        "usm_json",
        nargs="?",
        help="Path to a USM v0.1 JSON model file.",
    )
    parser.add_argument(
        "--mode",
        choices=["model", "deformed", "force_diagram", "modal", "utilization"],
        default="model",
        help="Viewer display mode (default: model).",
    )
    parser.add_argument(
        "--case",
        default="",
        help="Result/load case or combination name.",
    )
    parser.add_argument(
        "--component",
        choices=["p", "v2", "v3", "t", "m2", "m3"],
        default="m3",
        help="Internal force component for force_diagram mode (default: m3).",
    )
    parser.add_argument(
        "--camera",
        choices=["iso", "top", "front", "right"],
        default="iso",
        help="Camera preset (default: iso).",
    )
    parser.add_argument(
        "--scale",
        type=float,
        default=None,
        help="Displacement/mode scale factor (<=0 or omitted uses auto scaling).",
    )
    parser.add_argument(
        "--modal-index",
        type=int,
        default=1,
        help="1-based modal mode index for modal mode (default: 1).",
    )
    style_group = parser.add_mutually_exclusive_group()
    style_group.add_argument(
        "--single-line",
        action="store_true",
        help="Render frame members as single-line sticks in all modes.",
    )
    style_group.add_argument(
        "--extruded",
        action="store_true",
        help="Render extruded 3D sections even in contour/deformed modes.",
    )
    parser.add_argument(
        "--no-areas",
        action="store_true",
        help="Hide slabs and walls for pure stick-model rendering.",
    )
    parser.add_argument(
        "--line-width",
        type=float,
        default=4.5,
        help="Line width in pixels for single-line contour rendering (default: 4.5).",
    )
    parser.add_argument(
        "--bg",
        "--background",
        dest="background",
        default="#11161f",
        help="Background color preset (dark, white, light, slate, black, cad_blue) or hex (#rrggbb).",
    )
    parser.add_argument(
        "--screenshot",
        default=None,
        metavar="PATH",
        help="Export a single PNG screenshot headlessly and exit.",
    )
    parser.add_argument(
        "--multiview",
        default=None,
        metavar="PATH",
        help="Export a 2x2 multiview engineering PNG headlessly and exit.",
    )
    parser.add_argument(
        "--animate",
        default=None,
        metavar="PATH",
        help="Export a deformed/modal MP4 animation headlessly and exit.",
    )
    parser.add_argument(
        "--title",
        default=None,
        help="Optional title for the window or rendered exports.",
    )
    parser.add_argument(
        "--offscreen",
        action="store_true",
        help="Force headless offscreen mode.",
    )
    parser.add_argument(
        "--ipc",
        action="store_true",
        help="Enable ViewerIpcBridge command/event polling.",
    )
    return parser


def _call_render_helper(fn: Any, model: Any, output_path: str, **kwargs: Any) -> Any:
    try:
        sig = inspect.signature(fn)
        params = sig.parameters
        if not any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
            filtered = {k: v for k, v in kwargs.items() if k in params}
            if "filter" in params and "flt" in kwargs and "filter" not in filtered:
                filtered["filter"] = kwargs["flt"]
            return fn(model, output_path, **filtered)
    except (TypeError, ValueError):
        pass
    return fn(model, output_path, **kwargs)


def main(argv: list[str] | None = None) -> int:
    """Parse CLI arguments and run headless export or interactive viewer."""
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    parser = build_parser()
    args = parser.parse_args(argv)

    has_export = bool(args.screenshot or args.multiview or args.animate)
    if args.offscreen or has_export:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    if has_export and not args.usm_json:
        parser.error("usm_json is required when --screenshot, --multiview, or --animate is used.")

    from structai.usm import load_usm
    from structai.viewer.state import (
        CameraPreset,
        DisplayOptions,
        ForceComponent,
        ViewerFilter,
        ViewerMode,
        resolve_background_color,
        resolve_default_case,
    )

    scale_factor = args.scale if (args.scale is not None and args.scale > 0.0) else None
    show_extruded = True
    single_line_contours = True
    if args.single_line:
        show_extruded = False
        single_line_contours = True
    elif args.extruded:
        show_extruded = True
        single_line_contours = False

    options = DisplayOptions(
        mode=ViewerMode(args.mode),
        case_name=args.case,
        modal_index=max(1, int(args.modal_index)),
        force_component=ForceComponent(args.component),
        scale_factor=scale_factor,
        show_extruded_sections=show_extruded,
        single_line_contours=single_line_contours,
        line_width=max(1.0, min(12.0, float(args.line_width))),
        show_areas=not args.no_areas,
        background_color=resolve_background_color(args.background),
        camera_preset=CameraPreset(args.camera),
    )

    if has_export:
        model = load_usm(Path(args.usm_json))
        if not options.case_name and model.results is not None:
            try:
                options.case_name = resolve_default_case(model, "")
            except AttributeError:
                pass
        flt = ViewerFilter()

        from structai.viewer.render import (
            render_deformed_animation,
            render_multiview_grid,
            render_snapshot,
        )

        if args.screenshot:
            _call_render_helper(
                render_snapshot,
                model,
                args.screenshot,
                options=options,
                flt=flt,
                title=args.title,
            )
        if args.multiview:
            _call_render_helper(
                render_multiview_grid,
                model,
                args.multiview,
                options=options,
                flt=flt,
                title=args.title,
            )
        if args.animate:
            _call_render_helper(
                render_deformed_animation,
                model,
                args.animate,
                options=options,
                flt=flt,
                title=args.title,
            )
        return 0

    from structai.viewer.app import launch_viewer

    return launch_viewer(
        model_path=args.usm_json,
        initial_options=options,
        enable_ipc=args.ipc,
        headless_test=args.offscreen,
        title=args.title,
        argv=[sys.argv[0]],
    )


if __name__ == "__main__":
    raise SystemExit(main())
