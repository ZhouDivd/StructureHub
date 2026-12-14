"""3D geometry, BIM, and walkthrough exporters for StructAI-Hub USM models."""

from __future__ import annotations

from structai.export.env import (
    CUSTOM_ELEMENT_KINDS,
    SURROUNDING_SCENE_PRESETS,
    add_custom_scene_elements_to_usm,
    compute_site_footprint_usm,
    generate_surrounding_scene_for_usm,
)
from structai.export.export_glb import export_usm_to_glb
from structai.export.export_ifc import export_usm_to_ifc
from structai.export.export_obj import export_usm_to_obj
from structai.export.scene_assets import (
    convert_scene_file_to_glb,
    extract_scene_asset_walkthrough_physics,
    find_structai_cad_exe,
    import_scene_asset_to_usm,
    resolve_scene_asset_path,
)
from structai.export.scene_mesh_io import (
    inspect_glb_metadata,
    read_glb_triangles_and_colors_yup,
    read_glb_triangles_yup,
)
from structai.export.walkthrough_payload import build_walkthrough_payload

__all__ = [
    "CUSTOM_ELEMENT_KINDS",
    "SURROUNDING_SCENE_PRESETS",
    "add_custom_scene_elements_to_usm",
    "build_walkthrough_payload",
    "compute_site_footprint_usm",
    "convert_scene_file_to_glb",
    "export_usm_to_glb",
    "export_usm_to_ifc",
    "export_usm_to_obj",
    "extract_scene_asset_walkthrough_physics",
    "find_structai_cad_exe",
    "generate_surrounding_scene_for_usm",
    "import_scene_asset_to_usm",
    "inspect_glb_metadata",
    "read_glb_triangles_and_colors_yup",
    "read_glb_triangles_yup",
    "resolve_scene_asset_path",
]
