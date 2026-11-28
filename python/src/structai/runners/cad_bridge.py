"""Lightweight subprocess bridge to ``structai-cad.exe`` (ACadSharp + Rhino3dm)."""

from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from structai.usm.schema import UsmModel, load_usm

_REPO_ROOT = Path(__file__).resolve().parents[4]
_REL_CAD_EXE_CANDIDATES = (
    Path("dotnet") / "StructAI.Cad" / "bin" / "Release" / "net8.0-windows" / "structai-cad.exe",
    Path("dotnet") / "StructAI.Cad" / "bin" / "Debug" / "net8.0-windows" / "structai-cad.exe",
)


def find_cad_cli(explicit_exe: Path | str | None = None) -> Path:
    """Locate ``structai-cad.exe`` built from ``dotnet/StructAI.Cad``."""
    if explicit_exe is not None:
        exe = Path(explicit_exe)
        if not exe.is_file():
            raise FileNotFoundError(f"structai-cad.exe not found at '{exe}'.")
        return exe

    for rel in _REL_CAD_EXE_CANDIDATES:
        candidate = _REPO_ROOT / rel
        if candidate.is_file():
            return candidate

    raise FileNotFoundError(
        "structai-cad.exe not found under dotnet/StructAI.Cad/bin/. "
        "Run `dotnet build StructAI.sln --configuration Release` first."
    )


def _run_cad_cli(args: list[str], exe_path: Path | str | None = None) -> dict[str, Any]:
    exe = find_cad_cli(exe_path)
    proc = subprocess.run(
        [str(exe), *args],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if proc.returncode != 0:
        msg = (proc.stderr or proc.stdout or f"exit code {proc.returncode}").strip()
        raise RuntimeError(f"structai-cad failed: {msg}")
    return json.loads(proc.stdout)


def inspect_cad(
    cad_path: Path | str,
    *,
    unit: str = "auto",
    include_hidden: bool = False,
    out_json: Path | str | None = None,
    exe_path: Path | str | None = None,
) -> dict[str, Any]:
    """Inspect a DWG/DXF file via ACadSharp and return layers, vectors, polygons, and texts."""
    src = Path(cad_path).resolve()
    args = ["inspect", str(src), "--unit", unit, "--json"]
    if include_hidden:
        args.append("--include-hidden")
    if out_json is not None:
        args.extend(["--out", str(Path(out_json).resolve())])
    return _run_cad_cli(args, exe_path=exe_path)


def convert_cad(
    cad_path: Path | str,
    *,
    out_3dm: Path | str | None = None,
    out_usm: Path | str | None = None,
    mapping: dict[str, Any] | Path | str | None = None,
    unit: str = "auto",
    elevation_m: float = 0.0,
    story_height_m: float = 3.6,
    project_name: str | None = None,
    split_intersections: bool = False,
    detect_column_polygons: bool = True,
    match_text: bool = True,
    text_radius_m: float = 1.5,
    include_hidden: bool = False,
    exe_path: Path | str | None = None,
) -> dict[str, Any]:
    """Convert a DWG/DXF drawing into a Rhino ``.3dm`` file and/or validated USM JSON."""
    if out_3dm is None and out_usm is None:
        raise ValueError("Specify at least one of out_3dm or out_usm.")

    src = Path(cad_path).resolve()
    args = [
        "convert",
        str(src),
        "--unit",
        unit,
        "--elevation",
        str(elevation_m),
        "--story-height",
        str(story_height_m),
        "--text-radius",
        str(text_radius_m),
        "--json",
    ]
    if out_3dm is not None:
        args.extend(["--out-3dm", str(Path(out_3dm).resolve())])
    if out_usm is not None:
        args.extend(["--out-usm", str(Path(out_usm).resolve())])
    if project_name:
        args.extend(["--project", project_name])
    if split_intersections:
        args.append("--split-intersections")
    if not detect_column_polygons:
        args.append("--no-column-polygons")
    if not match_text:
        args.append("--no-match-text")
    if include_hidden:
        args.append("--include-hidden")

    tmp_map_path: Path | None = None
    try:
        if isinstance(mapping, dict):
            with tempfile.NamedTemporaryFile(
                mode="w", suffix=".json", encoding="utf-8", delete=False
            ) as fh:
                json.dump(mapping, fh, ensure_ascii=False, indent=2)
                tmp_map_path = Path(fh.name)
            args.extend(["--map", str(tmp_map_path)])
        elif mapping is not None:
            args.extend(["--map", str(Path(mapping).resolve())])

        return _run_cad_cli(args, exe_path=exe_path)
    finally:
        if tmp_map_path is not None and tmp_map_path.exists():
            tmp_map_path.unlink(missing_ok=True)


def cad_to_usm_model(
    cad_path: Path | str,
    *,
    out_usm: Path | str,
    out_3dm: Path | str | None = None,
    **kwargs: Any,
) -> tuple[UsmModel, dict[str, Any]]:
    """Convert DWG/DXF to USM JSON (and optionally ``.3dm``) and return the loaded ``UsmModel``."""
    summary = convert_cad(cad_path, out_3dm=out_3dm, out_usm=out_usm, **kwargs)
    return load_usm(out_usm), summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="StructAI CAD (DWG/DXF) -> .3dm / USM bridge")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_ins = sub.add_parser("inspect", help="Inspect DWG/DXF layers, lines, polygons, and texts")
    p_ins.add_argument("input", help="Input .dwg or .dxf path")
    p_ins.add_argument("--unit", default="auto")
    p_ins.add_argument("--out", default=None)

    p_conv = sub.add_parser("convert", help="Convert DWG/DXF to .3dm and/or USM JSON")
    p_conv.add_argument("input", help="Input .dwg or .dxf path")
    p_conv.add_argument("--out-3dm", default=None)
    p_conv.add_argument("--out-usm", default=None)
    p_conv.add_argument("--map", default=None)
    p_conv.add_argument("--unit", default="auto")
    p_conv.add_argument("--elevation", type=float, default=0.0)
    p_conv.add_argument("--story-height", type=float, default=3.6)
    p_conv.add_argument("--project", default=None)
    p_conv.add_argument("--split-intersections", action="store_true")

    args = parser.parse_args(argv)
    if args.cmd == "inspect":
        res = inspect_cad(args.input, unit=args.unit, out_json=args.out)
    else:
        res = convert_cad(
            args.input,
            out_3dm=args.out_3dm,
            out_usm=args.out_usm,
            mapping=args.map,
            unit=args.unit,
            elevation_m=args.elevation,
            story_height_m=args.story_height,
            project_name=args.project,
            split_intersections=args.split_intersections,
        )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
