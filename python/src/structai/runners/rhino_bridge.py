"""Bridge helpers for staging ``StructAI.Rhino`` assemblies and generating Rhino 9 C# scripts."""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[4]
_REL_RHINO_BIN_CANDIDATES = (
    Path("dotnet") / "StructAI.Rhino" / "bin" / "Release" / "net10.0-windows",
    Path("dotnet") / "StructAI.Rhino" / "bin" / "Debug" / "net10.0-windows",
)
_REQUIRED_ASSEMBLIES = ("StructAI.Core.dll", "StructAI.Rhino.dll")
DEFAULT_STAGE_ROOT = Path(r"C:\Temp\structai_run\rhino_bin")


def _discover_rhino_bin_dir() -> Path:
    for rel_dir in _REL_RHINO_BIN_CANDIDATES:
        candidate = _REPO_ROOT / rel_dir
        if all((candidate / name).is_file() for name in _REQUIRED_ASSEMBLIES):
            return candidate
    return _REPO_ROOT / _REL_RHINO_BIN_CANDIDATES[0]


def _escape_verbatim(value: str) -> str:
    return value.replace('"', '""')


def _resolve_path_str(path: Path | str) -> str:
    return str(Path(path).resolve())


def stage_rhino_assemblies(
    source_bin_dir: Path | str | None = None,
    stage_root: Path | str = DEFAULT_STAGE_ROOT,
) -> Path:
    """Copy ``StructAI.Core.dll`` and ``StructAI.Rhino.dll`` into a content-hashed directory.

    Using a SHA-256 content-hash subdirectory prevents overwriting assemblies that are
    currently loaded and locked by a running Rhino 9 process.
    """
    src_dir = Path(source_bin_dir) if source_bin_dir is not None else _discover_rhino_bin_dir()

    for required_name in _REQUIRED_ASSEMBLIES:
        if not (src_dir / required_name).is_file():
            raise FileNotFoundError(
                f"Required Rhino assembly '{required_name}' not found in '{src_dir}'. "
                "Build dotnet/StructAI.Rhino first or pass source_bin_dir explicitly."
            )

    dll_files = sorted(src_dir.glob("*.dll"), key=lambda p: p.name.lower())
    deps_files = sorted(src_dir.glob("*.deps.json"), key=lambda p: p.name.lower())
    files_to_hash = [*dll_files, *deps_files]

    hasher = hashlib.sha256()
    for file_path in files_to_hash:
        hasher.update(file_path.name.encode("utf-8"))
        hasher.update(b"\0")
        hasher.update(file_path.read_bytes())
        hasher.update(b"\0")
    digest = hasher.hexdigest()[:12]

    staged_dir = Path(stage_root) / digest
    already_staged = all((staged_dir / file_path.name).is_file() for file_path in files_to_hash)
    if already_staged:
        return staged_dir

    staged_dir.mkdir(parents=True, exist_ok=True)
    pdb_files = sorted(src_dir.glob("*.pdb"), key=lambda p: p.name.lower())
    for src_file in [*files_to_hash, *pdb_files]:
        dst_file = staged_dir / src_file.name
        if not dst_file.exists():
            shutil.copy2(src_file, dst_file)

    return staged_dir


def _resolve_staged_dir(staged_bin_dir: Path | str | None) -> Path:
    if staged_bin_dir is None:
        return stage_rhino_assemblies()
    return Path(staged_bin_dir).resolve()


def _count_expr(prop_name: str) -> str:
    return (
        f'((System.Collections.ICollection)modelType.GetProperty("{prop_name}")!.GetValue(modelObj)!).Count'
    )


def build_export_csharp_script(
    output_usm_path: Path | str,
    project_name: str | None = None,
    tolerance_m: float = 1e-3,
    split_intersections: bool = False,
    unit_scale_to_meters: float | None = None,
    staged_bin_dir: Path | str | None = None,
) -> str:
    """Emit a reflection C# script for Rhino 9 ``run_csharp`` exporting ``__rhino_doc__``."""
    staged_dir = _resolve_staged_dir(staged_bin_dir)
    core_dll = _escape_verbatim(str(staged_dir / "StructAI.Core.dll"))
    rhino_dll = _escape_verbatim(str(staged_dir / "StructAI.Rhino.dll"))
    output_literal = _escape_verbatim(_resolve_path_str(output_usm_path))

    project_line = (
        f'optionsType.GetProperty("ProjectName")!.SetValue(options, @"{_escape_verbatim(project_name)}");\n'
        if project_name is not None
        else ""
    )
    explicit_scale_line = (
        'optionsType.GetProperty("ExplicitUnitScaleToMeters")!.SetValue(options, '
        f"(double?){float(unit_scale_to_meters):.12g});\n"
        if unit_scale_to_meters is not None and float(unit_scale_to_meters) > 0.0
        else ""
    )
    split_literal = "true" if split_intersections else "false"
    tol_literal = f"{float(tolerance_m):.12g}"

    return (
        f'var coreAsm = System.Reflection.Assembly.LoadFrom(@"{core_dll}");\n'
        f'var rhinoAsm = System.Reflection.Assembly.LoadFrom(@"{rhino_dll}");\n'
        f'string outputPath = @"{output_literal}";\n'
        'var optionsType = coreAsm.GetType("StructAI.Core.TopologyBuildOptions", true)!;\n'
        "var options = System.Activator.CreateInstance(optionsType)!;\n"
        f"{project_line}"
        f"{explicit_scale_line}"
        f'optionsType.GetProperty("NodeMergeToleranceM")!.SetValue(options, {tol_literal});\n'
        f'optionsType.GetProperty("SplitIntersections")!.SetValue(options, {split_literal});\n'
        'var exporterType = rhinoAsm.GetType("StructAI.Rhino.RhinoUsmExporter", true)!;\n'
        'var exportResult = exporterType.GetMethod("ExportToFile")!.Invoke(\n'
        "    null,\n"
        "    new object[] { __rhino_doc__, outputPath, options }\n"
        ")!;\n"
        'var modelObj = exportResult.GetType().GetProperty("Model")!.GetValue(exportResult)!;\n'
        'var metaObj = modelObj.GetType().GetProperty("Meta")!.GetValue(modelObj)!;\n'
        'var diagObj = exportResult.GetType().GetProperty("Diagnostics")!.GetValue(exportResult);\n'
        "var modelType = modelObj.GetType();\n"
        'var proj = (string)(metaObj.GetType().GetProperty("Project")!.GetValue(metaObj) ?? "");\n'
        f"int nNodes = {_count_expr('Nodes')};\n"
        f"int nMems = {_count_expr('Members')};\n"
        f"int nAreas = {_count_expr('Areas')};\n"
        f"int nMats = {_count_expr('Materials')};\n"
        f"int nSecs = {_count_expr('Sections')};\n"
        "var summary = new\n"
        "{\n"
        "    output_usm = outputPath,\n"
        "    project = proj,\n"
        "    node_count = nNodes,\n"
        "    member_count = nMems,\n"
        "    area_count = nAreas,\n"
        "    material_count = nMats,\n"
        "    section_count = nSecs,\n"
        "    diagnostics = diagObj,\n"
        "};\n"
        "var jsonText = System.Text.Json.JsonSerializer.Serialize(summary);\n"
        'System.Console.WriteLine("STRUCTAI_EXPORT_JSON:" + jsonText);\n'
    )


def build_import_csharp_script(
    input_usm_path: Path | str,
    clear_existing: bool = True,
    save_3dm_path: Path | str | None = None,
    staged_bin_dir: Path | str | None = None,
) -> str:
    """Emit a reflection C# script for Rhino 9 ``run_csharp`` importing USM into ``__rhino_doc__``."""
    staged_dir = _resolve_staged_dir(staged_bin_dir)
    core_dll = _escape_verbatim(str(staged_dir / "StructAI.Core.dll"))
    rhino_dll = _escape_verbatim(str(staged_dir / "StructAI.Rhino.dll"))
    input_literal = _escape_verbatim(_resolve_path_str(input_usm_path))
    clear_literal = "true" if clear_existing else "false"

    if save_3dm_path is not None:
        save_literal = _escape_verbatim(_resolve_path_str(save_3dm_path))
        save_block = (
            f'string? save3dmPath = @"{save_literal}";\n'
            'importerType.GetMethod("Save3dm")!.Invoke(\n'
            "    null,\n"
            "    new object[] { __rhino_doc__, save3dmPath }\n"
            ");\n"
        )
    else:
        save_block = "string? save3dmPath = null;\n"

    return (
        f'var coreAsm = System.Reflection.Assembly.LoadFrom(@"{core_dll}");\n'
        f'var rhinoAsm = System.Reflection.Assembly.LoadFrom(@"{rhino_dll}");\n'
        f'string inputPath = @"{input_literal}";\n'
        'var serializerType = coreAsm.GetType("StructAI.Core.UsmSerializer", true)!;\n'
        'var modelObj = serializerType.GetMethod("Load")!.Invoke(\n'
        "    null,\n"
        "    new object[] { inputPath }\n"
        ")!;\n"
        'var importerType = rhinoAsm.GetType("StructAI.Rhino.RhinoUsmImporter", true)!;\n'
        'importerType.GetMethod("BuildInDoc")!.Invoke(\n'
        "    null,\n"
        f"    new object[] {{ __rhino_doc__, modelObj, {clear_literal} }}\n"
        ");\n"
        f"{save_block}"
        'var metaObj = modelObj.GetType().GetProperty("Meta")!.GetValue(modelObj)!;\n'
        "var modelType = modelObj.GetType();\n"
        'var proj = (string)(metaObj.GetType().GetProperty("Project")!.GetValue(metaObj) ?? "");\n'
        f"int nNodes = {_count_expr('Nodes')};\n"
        f"int nMems = {_count_expr('Members')};\n"
        f"int nAreas = {_count_expr('Areas')};\n"
        "var summary = new\n"
        "{\n"
        "    input_usm = inputPath,\n"
        "    project = proj,\n"
        "    node_count = nNodes,\n"
        "    member_count = nMems,\n"
        "    area_count = nAreas,\n"
        f"    clear_existing = {clear_literal},\n"
        "    saved_3dm = save3dmPath,\n"
        "};\n"
        "var jsonText = System.Text.Json.JsonSerializer.Serialize(summary);\n"
        'System.Console.WriteLine("STRUCTAI_IMPORT_JSON:" + jsonText);\n'
    )


def build_export_scene_asset_csharp_script(
    output_glb_path: Path | str,
    *,
    selected_only: bool = False,
    quality: str = "standard",
    staged_bin_dir: Path | str | None = None,
) -> str:
    """Emit a reflection C# script for Rhino 9 ``run_csharp`` exporting ``__rhino_doc__`` to GLB."""
    staged_dir = _resolve_staged_dir(staged_bin_dir)
    core_dll = _escape_verbatim(str(staged_dir / "StructAI.Core.dll"))
    rhino_dll = _escape_verbatim(str(staged_dir / "StructAI.Rhino.dll"))
    output_literal = _escape_verbatim(_resolve_path_str(output_glb_path))
    selected_literal = "true" if selected_only else "false"

    normalized_quality = (quality or "standard").strip().lower()
    if normalized_quality not in {"coarse", "standard", "fine"}:
        raise ValueError(
            f"Unsupported meshing quality '{quality}'; expected 'coarse', 'standard', or 'fine'."
        )
    quality_literal = _escape_verbatim(normalized_quality)

    return (
        f'var coreAsm = System.Reflection.Assembly.LoadFrom(@"{core_dll}");\n'
        f'var rhinoAsm = System.Reflection.Assembly.LoadFrom(@"{rhino_dll}");\n'
        f'string outputPath = @"{output_literal}";\n'
        'var exporterType = rhinoAsm.GetType("StructAI.Rhino.RhinoSceneAssetExporter", true)!;\n'
        'var jsonText = (string)exporterType.GetMethod("ExportSceneToGlb")!.Invoke(\n'
        "    null,\n"
        f'    new object[] {{ __rhino_doc__, outputPath, {selected_literal}, @"{quality_literal}" }}\n'
        ")!;\n"
        'System.Console.WriteLine("STRUCTAI_SCENE_EXPORT_JSON:" + jsonText);\n'
    )
