"""Topology-protected 2D->3D semantic drawing & CAD modify operations over ``ModelEditSession``.

Backward-compatible facade re-exporting symbols from :mod:`ops_common`,
:mod:`ops_draw`, :mod:`ops_modify`, and :mod:`ops_grid_infill`.
"""

from __future__ import annotations

from structai.viewer.layout2d.ops_common import (
    _VALID_SECTION_SHAPES as _VALID_SECTION_SHAPES,
)
from structai.viewer.layout2d.ops_common import (
    DEFAULT_NODE_TOL_M,
)
from structai.viewer.layout2d.ops_common import (
    _clip_scanline_to_polygon as _clip_scanline_to_polygon,
)
from structai.viewer.layout2d.ops_common import (
    _commit_beam_segments_atomic as _commit_beam_segments_atomic,
)
from structai.viewer.layout2d.ops_common import (
    _compute_axes_safe as _compute_axes_safe,
)
from structai.viewer.layout2d.ops_common import (
    _ensure_material as _ensure_material,
)
from structai.viewer.layout2d.ops_common import (
    _ensure_section as _ensure_section,
)
from structai.viewer.layout2d.ops_common import (
    _ensure_section_with_material as _ensure_section_with_material,
)
from structai.viewer.layout2d.ops_common import (
    _find_node_near as _find_node_near,
)
from structai.viewer.layout2d.ops_common import (
    _point_in_polygon as _point_in_polygon,
)
from structai.viewer.layout2d.ops_common import (
    _point_to_segment_param_2d as _point_to_segment_param_2d,
)
from structai.viewer.layout2d.ops_common import (
    _polygon_signed_area_and_centroid as _polygon_signed_area_and_centroid,
)
from structai.viewer.layout2d.ops_common import (
    _segment_intersect_2d as _segment_intersect_2d,
)
from structai.viewer.layout2d.ops_common import (
    _split_existing_beams_at_segment as _split_existing_beams_at_segment,
)
from structai.viewer.layout2d.ops_common import (
    _unique_id as _unique_id,
)
from structai.viewer.layout2d.ops_draw import (
    add_custom_section,
    cut_rectangular_slab_opening,
    draw_arc_beam,
    draw_arc_beam_by_center,
    draw_arc_shear_wall,
    draw_beam,
    draw_brace,
    draw_column,
    draw_shear_wall,
    draw_slab,
)
from structai.viewer.layout2d.ops_grid_infill import (
    auto_generate_slabs_on_plane,
    batch_infill_secondary_beams,
    find_closed_bays_on_plane,
    generate_orthogonal_frame_grid,
    infill_secondary_beams_between_members,
)
from structai.viewer.layout2d.ops_modify import (
    align_beams_cardinal_point,
    copy_or_array_members,
    match_member_properties,
    mirror_members,
    move_2d_selection,
    offset_area_2d,
    offset_member_2d,
    trim_or_extend_member_2d,
)

__all__ = [
    "DEFAULT_NODE_TOL_M",
    "add_custom_section",
    "align_beams_cardinal_point",
    "auto_generate_slabs_on_plane",
    "batch_infill_secondary_beams",
    "copy_or_array_members",
    "cut_rectangular_slab_opening",
    "draw_arc_beam",
    "draw_arc_beam_by_center",
    "draw_arc_shear_wall",
    "draw_beam",
    "draw_brace",
    "draw_column",
    "draw_shear_wall",
    "draw_slab",
    "find_closed_bays_on_plane",
    "generate_orthogonal_frame_grid",
    "infill_secondary_beams_between_members",
    "match_member_properties",
    "mirror_members",
    "move_2d_selection",
    "offset_area_2d",
    "offset_member_2d",
    "trim_or_extend_member_2d",
]
