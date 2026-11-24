"""Bridge helpers for Grasshopper plugin installation, GH1 graph specs, and sweep summaries."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from structai.runners.etabs_cli import EtabsRunSummary
from structai.usm.schema import UsmModel

GH_GUID_MEMBER = "7F3B5D91-2E6A-4A84-9C12-0A4D81F9B101"
GH_GUID_AREA = "7F3B5D91-2E6A-4A84-9C12-0A4D81F9B102"
GH_GUID_SUPPORT = "7F3B5D91-2E6A-4A84-9C12-0A4D81F9B103"
GH_GUID_PARA_FRAME = "7F3B5D91-2E6A-4A84-9C12-0A4D81F9B201"
GH_GUID_PARA_GRID = "7F3B5D91-2E6A-4A84-9C12-0A4D81F9B202"
GH_GUID_ASSEMBLE = "7F3B5D91-2E6A-4A84-9C12-0A4D81F9B301"
GH_GUID_BAKE = "7F3B5D91-2E6A-4A84-9C12-0A4D81F9B302"
GH_GUID_RUN_ETABS = "7F3B5D91-2E6A-4A84-9C12-0A4D81F9B303"

_REPO_ROOT = Path(__file__).resolve().parents[4]
_REL_GH_BIN_CANDIDATES = (
    Path("dotnet") / "StructAI.Grasshopper" / "bin" / "Release" / "net10.0-windows",
    Path("dotnet") / "StructAI.Grasshopper" / "bin" / "Debug" / "net10.0-windows",
)
_REQUIRED_GH_FILES = (
    "StructAI.Grasshopper.gha",
    "StructAI.Core.dll",
    "StructAI.Rhino.dll",
)


def get_gh_libraries_dir() -> Path:
    """Return the Grasshopper user Libraries\\StructAI installation directory."""
    appdata = os.environ.get("APPDATA")
    base_dir = Path(appdata) if appdata else (Path.home() / "AppData" / "Roaming")
    return base_dir / "Grasshopper" / "Libraries" / "StructAI"


def _discover_gh_bin_dir() -> Path:
    for rel_dir in _REL_GH_BIN_CANDIDATES:
        candidate = _REPO_ROOT / rel_dir
        if all((candidate / name).is_file() for name in _REQUIRED_GH_FILES):
            return candidate
    return _REPO_ROOT / _REL_GH_BIN_CANDIDATES[0]


def install_gh_plugin(
    source_bin_dir: Path | str | None = None,
    target_dir: Path | str | None = None,
) -> Path:
    """Copy ``StructAI.Grasshopper.gha`` and dependent DLLs into Grasshopper Libraries."""
    src_dir = Path(source_bin_dir) if source_bin_dir is not None else _discover_gh_bin_dir()
    for required_name in _REQUIRED_GH_FILES:
        if not (src_dir / required_name).is_file():
            raise FileNotFoundError(
                f"Required Grasshopper plugin file '{required_name}' not found in '{src_dir}'. "
                "Build dotnet/StructAI.Grasshopper first or pass source_bin_dir explicitly."
            )

    dst_dir = Path(target_dir) if target_dir is not None else get_gh_libraries_dir()
    dst_dir.mkdir(parents=True, exist_ok=True)

    pdb_files = sorted(src_dir.glob("*.pdb"), key=lambda p: p.name.lower())
    files_to_copy = [*(src_dir / name for name in _REQUIRED_GH_FILES), *pdb_files]
    for src_file in files_to_copy:
        shutil.copy2(src_file, dst_dir / src_file.name)

    return dst_dir


def verify_gh_plugin_installed(target_dir: Path | str | None = None) -> bool:
    """Return ``True`` iff all required StructAI Grasshopper plugin files exist in ``target_dir``."""
    dst_dir = Path(target_dir) if target_dir is not None else get_gh_libraries_dir()
    return all((dst_dir / name).is_file() for name in _REQUIRED_GH_FILES)


def _slider_spec(
    key: str,
    name: str,
    min_val: float | int,
    value: float | int,
    max_val: float | int,
    slider_type: str,
    x: int,
    y: int,
) -> dict[str, object]:
    return {
        "Key": key,
        "Name": name,
        "Min": min_val,
        "Value": value,
        "Max": max_val,
        "Type": slider_type,
        "X": x,
        "Y": y,
    }


def build_parametric_grid_graph_spec(
    span_x: float = 20.0,
    span_y: float = 20.0,
    nx: int = 10,
    ny: int = 10,
    depth: float = 1.5,
    live_load: float = 2.0,
) -> dict:
    """Build a ``g1_apply_graph`` specification for a parametric space grid wired to USM assembly."""
    sliders = [
        _slider_spec("s_span_x", "SpanX", 5.0, float(span_x), 60.0, "float", 0, 0),
        _slider_spec("s_span_y", "SpanY", 5.0, float(span_y), 60.0, "float", 0, 60),
        _slider_spec("s_nx", "Nx", 2, int(nx), 24, "int", 0, 120),
        _slider_spec("s_ny", "Ny", 2, int(ny), 24, "int", 0, 180),
        _slider_spec("s_depth", "Depth", 0.5, float(depth), 5.0, "float", 0, 240),
        _slider_spec("s_live", "LiveLoad", 0.0, float(live_load), 20.0, "float", 0, 300),
    ]
    components = [
        {"Key": "para_grid", "Selector": GH_GUID_PARA_GRID, "X": 260, "Y": 120},
        {"Key": "assemble", "Selector": GH_GUID_ASSEMBLE, "X": 560, "Y": 120},
    ]
    wires = [
        {"SrcKey": slider["Key"], "Src": "", "DstKey": "para_grid", "Dst": slider["Name"]}
        for slider in sliders
    ]
    wires.append({"SrcKey": "para_grid", "Src": "Elements", "DstKey": "assemble", "Dst": "Elements"})
    return {
        "sliders": sliders,
        "components": components,
        "wires": wires,
        "replace": True,
        "solve": True,
    }


def build_parametric_frame_graph_spec(
    bay_x: float = 6.0,
    bay_y: float = 6.0,
    count_x: int = 2,
    count_y: int = 2,
    stories: int = 3,
    story_height: float = 3.6,
    live_load: float = 2.0,
    wind_x: float = 20.0,
) -> dict:
    """Build a ``g1_apply_graph`` specification for a parametric 3D frame wired to USM assembly."""
    sliders = [
        _slider_spec("s_bay_x", "BayX", 2.0, float(bay_x), 20.0, "float", 0, 0),
        _slider_spec("s_bay_y", "BayY", 2.0, float(bay_y), 20.0, "float", 0, 60),
        _slider_spec("s_count_x", "CountX", 1, int(count_x), 12, "int", 0, 120),
        _slider_spec("s_count_y", "CountY", 1, int(count_y), 12, "int", 0, 180),
        _slider_spec("s_stories", "Stories", 1, int(stories), 30, "int", 0, 240),
        _slider_spec("s_story_height", "StoryHeight", 2.5, float(story_height), 8.0, "float", 0, 300),
        _slider_spec("s_live", "LiveLoad", 0.0, float(live_load), 20.0, "float", 0, 360),
        _slider_spec("s_wind_x", "WindX", 0.0, float(wind_x), 200.0, "float", 0, 420),
    ]
    components = [
        {"Key": "para_frame", "Selector": GH_GUID_PARA_FRAME, "X": 260, "Y": 160},
        {"Key": "assemble", "Selector": GH_GUID_ASSEMBLE, "X": 560, "Y": 160},
    ]
    wires = [
        {"SrcKey": slider["Key"], "Src": "", "DstKey": "para_frame", "Dst": slider["Name"]}
        for slider in sliders
    ]
    wires.append({"SrcKey": "para_frame", "Src": "Elements", "DstKey": "assemble", "Dst": "Elements"})
    return {
        "sliders": sliders,
        "components": components,
        "wires": wires,
        "replace": True,
        "solve": True,
    }


def _escape_verbatim(value: str) -> str:
    return value.replace('"', '""')


def _cs_string(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def build_gh_set_input_and_save_script(
    save_gh_path: Path | str | None = None,
    slider_values: dict[str, float] | None = None,
    assemble_inputs: dict[str, str] | None = None,
) -> str:
    """Emit a reflection C# script for Rhino 9 ``run_csharp`` updating GH inputs, solving, and saving."""
    slider_lines = "\n".join(
        f"    [{_cs_string(str(key))}] = {float(val):.12g},"
        for key, val in (slider_values or {}).items()
    )
    input_lines = "\n".join(
        f"    [{_cs_string(str(key))}] = {_cs_string(str(val))},"
        for key, val in (assemble_inputs or {}).items()
    )

    if save_gh_path is not None:
        save_literal = _escape_verbatim(str(Path(save_gh_path).resolve()))
        save_block = (
            f'string? savedGhPath = @"{save_literal}";\n'
            "if (ghIoAsm == null)\n"
            '    throw new System.InvalidOperationException("GH_IO assembly is not loaded.");\n'
            "var parentDir = System.IO.Path.GetDirectoryName(savedGhPath);\n"
            "if (!string.IsNullOrEmpty(parentDir))\n"
            "    System.IO.Directory.CreateDirectory(parentDir);\n"
            'var archiveType = ghIoAsm.GetType("GH_IO.Serialization.GH_Archive", true)!;\n'
            "var archive = System.Activator.CreateInstance(archiveType)!;\n"
            'archiveType.GetMethod("AppendObject")!.Invoke(archive, new object[] { doc, "Definition" });\n'
            'archiveType.GetMethod("WriteToFile", '
            "new System.Type[] { typeof(string), typeof(bool), typeof(bool) })!\n"
            "    .Invoke(archive, new object[] { savedGhPath, true, true });\n"
        )
    else:
        save_block = "string? savedGhPath = null;\n"

    return (
        "System.Reflection.Assembly? ghAsm = null;\n"
        "System.Reflection.Assembly? ghIoAsm = null;\n"
        "foreach (var asm in System.AppDomain.CurrentDomain.GetAssemblies())\n"
        "{\n"
        "    var asmName = asm.GetName().Name;\n"
        '    if (string.Equals(asmName, "Grasshopper", System.StringComparison.OrdinalIgnoreCase))\n'
        "        ghAsm = asm;\n"
        '    else if (string.Equals(asmName, "GH_IO", System.StringComparison.OrdinalIgnoreCase))\n'
        "        ghIoAsm = asm;\n"
        "}\n"
        "if (ghAsm == null)\n"
        '    throw new System.InvalidOperationException("Grasshopper assembly is not loaded.");\n'
        'var instancesType = ghAsm.GetType("Grasshopper.Instances", true)!;\n'
        'var activeCanvas = instancesType.GetProperty("ActiveCanvas", '
        "System.Reflection.BindingFlags.Public | System.Reflection.BindingFlags.Static)?.GetValue(null);\n"
        'var doc = activeCanvas?.GetType().GetProperty("Document")?.GetValue(activeCanvas);\n'
        "if (doc == null)\n"
        '    throw new System.InvalidOperationException("No active Grasshopper document found.");\n'
        "var sliderUpdates = new System.Collections.Generic.Dictionary<string, double>("
        "System.StringComparer.OrdinalIgnoreCase)\n"
        "{\n"
        f"{slider_lines}\n"
        "};\n"
        "var assembleInputs = new System.Collections.Generic.Dictionary<string, string>("
        "System.StringComparer.OrdinalIgnoreCase)\n"
        "{\n"
        f"{input_lines}\n"
        "};\n"
        "var docType = doc.GetType();\n"
        'var docObjects = (System.Collections.IEnumerable)docType.GetProperty("Objects")!.GetValue(doc)!;\n'
        'var sliderType = ghAsm.GetType("Grasshopper.Kernel.Special.GH_NumberSlider", false);\n'
        f'var assembleGuid = new System.Guid("{GH_GUID_ASSEMBLE}");\n'
        "int updatedSliders = 0;\n"
        "int updatedInputs = 0;\n"
        "object? assembleComp = null;\n"
        "var sliderList = new System.Collections.Generic.List<object>();\n"
        "foreach (var obj in docObjects)\n"
        "{\n"
        "    if (obj == null) continue;\n"
        "    var objType = obj.GetType();\n"
        "    if (sliderType != null && sliderType.IsInstanceOfType(obj))\n"
        "        sliderList.Add(obj);\n"
        '    var guidVal = objType.GetProperty("ComponentGuid")?.GetValue(obj);\n'
        '    var compName = (string?)objType.GetProperty("Name")?.GetValue(obj);\n'
        "    if ((guidVal is System.Guid g && g == assembleGuid) || "
        'string.Equals(compName, "StructAI Assemble USM", System.StringComparison.Ordinal))\n'
        "    {\n"
        "        assembleComp = obj;\n"
        "    }\n"
        "}\n"
        'var enabledProp = docType.GetProperty("Enabled");\n'
        "bool prevEnabled = enabledProp != null && enabledProp.GetValue(doc) is bool b ? b : true;\n"
        "enabledProp?.SetValue(doc, false);\n"
        "try\n"
        "{\n"
        "    if (assembleInputs.Count > 0)\n"
        "    {\n"
        "        if (assembleComp == null)\n"
        '            throw new System.InvalidOperationException("Assemble component not found.");\n'
        '        var paramsObj = assembleComp.GetType().GetProperty("Params")!.GetValue(assembleComp)!;\n'
        '        var inputParams = (System.Collections.IEnumerable)paramsObj.GetType().GetProperty("Input")!'
        ".GetValue(paramsObj)!;\n"
        "        foreach (var kv in assembleInputs)\n"
        "        {\n"
        "            foreach (var param in inputParams)\n"
        "            {\n"
        "                if (param == null) continue;\n"
        "                var pType = param.GetType();\n"
        '                var pName = (string?)pType.GetProperty("Name")?.GetValue(param) ?? "";\n'
        '                var pNick = (string?)pType.GetProperty("NickName")?.GetValue(param) ?? "";\n'
        "                if (string.Equals(pName, kv.Key, System.StringComparison.OrdinalIgnoreCase) || "
        "string.Equals(pNick, kv.Key, System.StringComparison.OrdinalIgnoreCase))\n"
        "                {\n"
        '                    pType.GetMethod("Script_ClearPersistentData", System.Type.EmptyTypes)'
        "?.Invoke(param, null);\n"
        '                    var pd = pType.GetProperty("PersistentData")?.GetValue(param);\n'
        '                    pd?.GetType().GetMethod("Clear", System.Type.EmptyTypes)'
        "?.Invoke(pd, null);\n"
        '                    pType.GetMethod("SetPersistentData", new System.Type[] { typeof(object[]) })!'
        ".Invoke(param, new object[] { new object[] { kv.Value } });\n"
        '                    pType.GetMethod("ExpireSolution", new System.Type[] { typeof(bool) })'
        "?.Invoke(param, new object[] { false });\n"
        "                    updatedInputs++;\n"
        "                    break;\n"
        "                }\n"
        "            }\n"
        "        }\n"
        '        assembleComp.GetType().GetMethod("ExpireSolution", new System.Type[] { typeof(bool) })'
        "?.Invoke(assembleComp, new object[] { false });\n"
        "    }\n"
        "    foreach (var obj in sliderList)\n"
        "    {\n"
        "        var objType = obj.GetType();\n"
        '        var nick = (string?)objType.GetProperty("NickName")?.GetValue(obj) ?? "";\n'
        '        var name = (string?)objType.GetProperty("Name")?.GetValue(obj) ?? "";\n'
        "        double val;\n"
        "        if (sliderUpdates.TryGetValue(nick, out val) || sliderUpdates.TryGetValue(name, out val))\n"
        "        {\n"
        '            sliderType!.GetMethod("SetSliderValue", new System.Type[] { typeof(decimal) })'
        "?.Invoke(obj, new object[] { (decimal)val });\n"
        '            objType.GetMethod("ExpireSolution", new System.Type[] { typeof(bool) })'
        "?.Invoke(obj, new object[] { false });\n"
        "            updatedSliders++;\n"
        "        }\n"
        "    }\n"
        "}\n"
        "finally\n"
        "{\n"
        "    enabledProp?.SetValue(doc, prevEnabled);\n"
        "}\n"
        'docType.GetMethod("NewSolution", new System.Type[] { typeof(bool) })!'
        ".Invoke(doc, new object[] { false });\n"
        f"{save_block}"
        "int? nodesCount = null;\n"
        "int? membersCount = null;\n"
        "int? areasCount = null;\n"
        "if (assembleComp != null)\n"
        "{\n"
        '    var paramsObj = assembleComp.GetType().GetProperty("Params")!.GetValue(assembleComp)!;\n'
        '    var outputParams = (System.Collections.IEnumerable)paramsObj.GetType().GetProperty("Output")!'
        ".GetValue(paramsObj)!;\n"
        "    foreach (var outParam in outputParams)\n"
        "    {\n"
        "        if (outParam == null) continue;\n"
        "        var oType = outParam.GetType();\n"
        '        var oName = (string?)oType.GetProperty("Name")?.GetValue(outParam) ?? "";\n'
        '        var oNick = (string?)oType.GetProperty("NickName")?.GetValue(outParam) ?? "";\n'
        "        string target = string.Empty;\n"
        '        if (string.Equals(oName, "Nodes", System.StringComparison.OrdinalIgnoreCase) || '
        'string.Equals(oNick, "Nodes", System.StringComparison.OrdinalIgnoreCase)) target = "Nodes";\n'
        '        else if (string.Equals(oName, "Members", System.StringComparison.OrdinalIgnoreCase) || '
        'string.Equals(oNick, "Members", System.StringComparison.OrdinalIgnoreCase)) target = "Members";\n'
        '        else if (string.Equals(oName, "Areas", System.StringComparison.OrdinalIgnoreCase) || '
        'string.Equals(oNick, "Areas", System.StringComparison.OrdinalIgnoreCase)) target = "Areas";\n'
        "        if (target.Length == 0) continue;\n"
        '        var volatileData = oType.GetProperty("VolatileData")?.GetValue(outParam);\n'
        "        if (volatileData == null) continue;\n"
        '        var allData = volatileData.GetType()'
        '.GetMethod("AllData", new System.Type[] { typeof(bool) })'
        "?.Invoke(volatileData, new object[] { true }) as System.Collections.IEnumerable;\n"
        "        if (allData == null) continue;\n"
        "        foreach (var item in allData)\n"
        "        {\n"
        "            if (item == null) continue;\n"
        '            var valProp = item.GetType().GetProperty("Value");\n'
        "            int parsed;\n"
        "            if (valProp != null && valProp.GetValue(item) is object rawVal)\n"
        "                parsed = System.Convert.ToInt32(rawVal);\n"
        "            else if (!int.TryParse(item.ToString(), out parsed))\n"
        "                break;\n"
        '            if (target == "Nodes") nodesCount = parsed;\n'
        '            else if (target == "Members") membersCount = parsed;\n'
        '            else if (target == "Areas") areasCount = parsed;\n'
        "            break;\n"
        "        }\n"
        "    }\n"
        "}\n"
        "var summary = new\n"
        "{\n"
        "    updated_sliders = updatedSliders,\n"
        "    updated_inputs = updatedInputs,\n"
        "    saved_gh = savedGhPath,\n"
        "    nodes = nodesCount,\n"
        "    members = membersCount,\n"
        "    areas = areasCount,\n"
        "};\n"
        "var jsonText = System.Text.Json.JsonSerializer.Serialize(summary);\n"
        'System.Console.WriteLine("STRUCTAI_GH_JSON:" + jsonText);\n'
    )


class ParametricSweepPoint(BaseModel):
    """Single design point metrics extracted from an ETABS parametric sweep run."""

    model_config = ConfigDict(extra="ignore")

    params: dict[str, float | int | str]
    max_live_u3_mm: float | None = None
    max_uls_axial_kn: float | None = None
    t1_s: float | None = None
    live_fz_kn: float | None = None
    dead_fz_kn: float | None = None
    equilibrium_ok: bool


def summarize_etabs_sweep(
    results: list[tuple[dict[str, float | int | str], UsmModel, EtabsRunSummary]],
) -> list[ParametricSweepPoint]:
    """Summarize parametric sweep ETABS results into typed ``ParametricSweepPoint`` records."""
    points: list[ParametricSweepPoint] = []
    for params, model, summary in results:
        usm_results = model.results

        max_live_u3_mm: float | None = None
        if usm_results is not None:
            live_disps = usm_results.node_displacements.get("LIVE")
            if live_disps:
                max_live_u3_mm = max(abs(disp.u3) * 1000.0 for disp in live_disps.values())

        max_uls_axial_kn: float | None = None
        if usm_results is not None and usm_results.member_forces:
            member_forces = usm_results.member_forces
            if "ULS" in member_forces:
                selected_combos = ["ULS"]
            else:
                uls_keys = [key for key in member_forces if "uls" in key.lower()]
                selected_combos = [uls_keys[0]] if uls_keys else list(member_forces.keys())

            axial_values = [
                abs(p_val)
                for combo_key in selected_combos
                for mf in member_forces[combo_key].values()
                for p_val in mf.p
            ]
            if axial_values:
                max_uls_axial_kn = max(axial_values)

        modal_list = usm_results.modal if (usm_results is not None and usm_results.modal) else summary.modal
        t1_s: float | None = None
        if modal_list:
            mode_one = next((m for m in modal_list if m.mode == 1), modal_list[0])
            t1_s = mode_one.period_s

        reactions = (
            usm_results.base_reactions
            if (usm_results is not None and usm_results.base_reactions)
            else summary.base_reactions
        )
        live_fz_kn = reactions["LIVE"].fz if "LIVE" in reactions else None
        dead_fz_kn = reactions["DEAD"].fz if "DEAD" in reactions else None
        equilibrium_ok = bool(summary.equilibrium.all_passed) if summary.equilibrium is not None else False

        points.append(
            ParametricSweepPoint(
                params=dict(params),
                max_live_u3_mm=max_live_u3_mm,
                max_uls_axial_kn=max_uls_axial_kn,
                t1_s=t1_s,
                live_fz_kn=live_fz_kn,
                dead_fz_kn=dead_fz_kn,
                equilibrium_ok=equilibrium_ok,
            )
        )
    return points
