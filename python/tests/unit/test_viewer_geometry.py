"""Unit tests for StructAI viewer geometry, glyphs, diagrams, and scene assembly."""

from __future__ import annotations

import time

import numpy as np

from structai.usm import (
    Area,
    AreaLoad,
    DisplacementResult,
    LineLoad,
    Loads,
    Member,
    MemberForceResult,
    Meta,
    Node,
    PointLoad,
    StoryDriftResult,
    UsmModel,
    UsmResults,
    compute_csi_axes,
    gb_concrete,
    gb_steel,
    parse_section,
)
from structai.viewer.diagrams import (
    FORCE_UNITS,
    build_force_diagrams,
    compute_member_utilization,
    is_steel_member,
)
from structai.viewer.glyphs import (
    build_loads_glyphs,
    build_local_axes_glyphs,
    build_nodes_cloud,
    build_supports_glyphs,
)
from structai.viewer.scene import build_scene, hermite_deformed_curve
from structai.viewer.state import ColorBy, DisplayOptions, ForceComponent, ViewerFilter, ViewerMode


def _make_two_story_frame() -> UsmModel:
    mat_c = gb_concrete("C30")
    mat_s = gb_steel("Q355")
    sec_col = parse_section("500x500", mat_c.id)
    sec_col = sec_col.model_copy(update={"id": "COL_500x500"})
    sec_beam = parse_section("H400x200x8x12", mat_s.id)
    sec_beam = sec_beam.model_copy(update={"id": "BEAM_H400"})

    # 2x1 bay, 2 stories (z = 0, 3.6, 7.2)
    coords = {
        "N1": (0.0, 0.0, 0.0),
        "N2": (6.0, 0.0, 0.0),
        "N3": (0.0, 5.0, 0.0),
        "N4": (6.0, 5.0, 0.0),
        "N5": (0.0, 0.0, 3.6),
        "N6": (6.0, 0.0, 3.6),
        "N7": (0.0, 5.0, 3.6),
        "N8": (6.0, 5.0, 3.6),
        "N9": (0.0, 0.0, 7.2),
        "N10": (6.0, 0.0, 7.2),
        "N11": (0.0, 5.0, 7.2),
        "N12": (6.0, 5.0, 7.2),
    }
    nodes = [
        Node(
            id=nid,
            xyz=xyz,
            restraint=(True, True, True, True, True, True) if xyz[2] == 0.0 else (False,) * 6,
        )
        for nid, xyz in coords.items()
    ]

    def _mem(mid: str, i_id: str, j_id: str, sec_id: str, role: str) -> Member:
        return Member(
            id=mid,
            i_node=i_id,
            j_node=j_id,
            section_id=sec_id,
            role=role,  # type: ignore[arg-type]
            local_axes=compute_csi_axes(coords[i_id], coords[j_id]),
        )

    members = [
        # Story1 columns
        _mem("C1_1", "N1", "N5", sec_col.id, "column"),
        _mem("C1_2", "N2", "N6", sec_col.id, "column"),
        _mem("C1_3", "N3", "N7", sec_col.id, "column"),
        _mem("C1_4", "N4", "N8", sec_col.id, "column"),
        # Story1 beams
        _mem("B1_1", "N5", "N6", sec_beam.id, "beam"),
        _mem("B1_2", "N7", "N8", sec_beam.id, "beam"),
        _mem("B1_3", "N5", "N7", sec_beam.id, "beam"),
        _mem("B1_4", "N6", "N8", sec_beam.id, "beam"),
        # Story2 columns
        _mem("C2_1", "N5", "N9", sec_col.id, "column"),
        _mem("C2_2", "N6", "N10", sec_col.id, "column"),
        _mem("C2_3", "N7", "N11", sec_col.id, "column"),
        _mem("C2_4", "N8", "N12", sec_col.id, "column"),
        # Story2 beams
        _mem("B2_1", "N9", "N10", sec_beam.id, "beam"),
        _mem("B2_2", "N11", "N12", sec_beam.id, "beam"),
        _mem("B2_3", "N9", "N11", sec_beam.id, "beam"),
        _mem("B2_4", "N10", "N12", sec_beam.id, "beam"),
    ]

    areas = [
        Area(
            id="SLAB_1",
            node_ids=["N5", "N6", "N8", "N7"],
            type="slab",
            thickness=0.15,
            material_id=mat_c.id,
        ),
        Area(
            id="SLAB_2",
            node_ids=["N9", "N10", "N12", "N11"],
            type="slab",
            thickness=0.15,
            material_id=mat_c.id,
        ),
    ]

    loads = Loads(
        point=[PointLoad(node_id="N9", pattern="WIND_X", forces=(25.0, 0.0, 0.0, 0.0, 0.0, 0.0))],
        line=[LineLoad(member_id="B2_1", pattern="DEAD", direction="gravity", val_i=12.0, val_j=12.0)],
        area=[AreaLoad(area_id="SLAB_2", pattern="LIVE", direction="gravity", value=4.0)],
    )

    disp_wind = {}
    disp_mode1 = {}
    for nid, (_, _, z) in coords.items():
        ux = 0.004 * (z / 3.6) ** 1.2
        ry = 0.0012 if z > 0 else 0.0
        disp_wind[nid] = DisplacementResult(u1=ux, u2=0.0, u3=0.0, r1=0.0, r2=ry, r3=0.0)
        disp_mode1[nid] = DisplacementResult(
            u1=float(np.sin(0.5 * np.pi * z / 7.2)),
            u2=0.0,
            u3=0.0,
            r1=0.0,
            r2=0.0,
            r3=0.0,
        )

    forces_wind = {
        "B1_1": MemberForceResult(
            stations=[0.0, 3.0, 6.0],
            p=[-20.0, -20.0, -20.0],
            v2=[35.0, 0.0, -35.0],
            v3=[0.0, 0.0, 0.0],
            t=[0.0, 0.0, 0.0],
            m2=[0.0, 0.0, 0.0],
            m3=[-45.0, 30.0, -45.0],  # sign crossing twice
        ),
        "C1_1": MemberForceResult(
            stations=[0.0, 1.8, 3.6],
            p=[-650.0, -640.0, -630.0],
            v2=[22.0, 22.0, 22.0],
            v3=[0.0, 0.0, 0.0],
            t=[0.0, 0.0, 0.0],
            m2=[5.0, 0.0, -5.0],
            m3=[-40.0, 0.0, 40.0],
        ),
    }

    results = UsmResults(
        node_displacements={"WIND_X": disp_wind, "MODE_1": disp_mode1},
        member_forces={"WIND_X": forces_wind},
        story_drifts={
            "WIND_X": [
                StoryDriftResult(story="Story1", direction="X", drift=0.0011, z=3.6),
                StoryDriftResult(story="Story2", direction="X", drift=0.0014, z=7.2),
            ]
        },
    )

    return UsmModel(
        meta=Meta(project="TwoStoryTest"),
        materials=[mat_c, mat_s],
        sections=[sec_col, sec_beam],
        nodes=nodes,
        members=members,
        areas=areas,
        loads=loads,
        results=results,
    )


def test_hermite_deformed_curve_cantilever() -> None:
    length = 4.0
    p1 = np.array([0.0, 0.0, 0.0])
    p2 = np.array([length, 0.0, 0.0])
    d1 = np.array([0.0, 0.0, 0.0])
    r1 = np.array([0.0, 0.0, 0.0])
    tip_w = 0.02
    tip_slope = 0.0075
    d2 = np.array([0.0, 0.0, tip_w])
    # Right-hand rule around Y: r_y = -dw/dx so cross(r2, e1) = +dw/dx * e_z
    r2 = np.array([0.0, -tip_slope, 0.0])

    pts = hermite_deformed_curve(p1, p2, d1, r1, d2, r2, n_pts=41, scale=1.0)
    assert pts.shape == (41, 3)
    np.testing.assert_allclose(pts[0], p1, atol=1e-12)
    np.testing.assert_allclose(pts[-1], p2 + d2, atol=1e-12)

    # Exact midpoint analytical value: u(0.5) = 0.5*d2 - 0.125*L*tip_slope
    expected_mid_z = 0.5 * tip_w - 0.125 * length * tip_slope
    np.testing.assert_allclose(pts[20, 2], expected_mid_z, atol=1e-12)

    # Tip slope dw/dx matches tip_slope
    dx = pts[-1, 0] - pts[-2, 0]
    dz = pts[-1, 2] - pts[-2, 2]
    np.testing.assert_allclose(dz / dx, tip_slope, atol=1e-3)


def test_build_scene_all_five_modes() -> None:
    model = _make_two_story_frame()

    # 1. MODEL mode with all glyphs
    res_model = build_scene(
        model,
        DisplayOptions(
            mode=ViewerMode.MODEL,
            show_nodes=True,
            show_supports=True,
            show_loads=True,
            show_local_axes=True,
            show_extruded_sections=True,
            show_areas=True,
        ),
    )
    assert res_model.scalar_title == "Section Role"
    assert res_model.scalar_title.isascii()
    assert res_model.member_lines is not None and res_model.member_lines.n_cells == 16
    assert res_model.member_solids is not None and res_model.member_solids.n_cells == 8 * 6 + 8 * 18
    assert res_model.area_surface is not None and res_model.area_surface.n_cells == 2 * 6
    assert res_model.nodes_cloud is not None and res_model.nodes_cloud.n_points == 12
    assert res_model.supports_glyphs is not None and "node_index" in res_model.supports_glyphs.cell_data
    assert res_model.loads_glyphs is not None and "load_mag" in res_model.loads_glyphs.cell_data
    assert res_model.local_axes_glyphs is not None and res_model.local_axes_glyphs.n_cells == 16 * 3

    # 2. DEFORMED mode (default: single-line contour)
    res_def = build_scene(model, DisplayOptions(mode=ViewerMode.DEFORMED, case_name="WIND_X"))
    assert res_def.scalar_title == "Disp (mm)"
    assert res_def.scalar_title.isascii()
    assert res_def.max_displacement_mm > 0.0
    assert res_def.ghost_lines is not None
    assert res_def.member_solids is None
    assert res_def.stats["single_line_contours"] is True
    assert res_def.member_lines is not None and "disp_mm" in res_def.member_lines.point_data
    assert res_def.area_surface is not None and "disp_mm" in res_def.area_surface.point_data

    # 3. FORCE_DIAGRAM mode (including sign-crossing ribbon verification)
    res_force = build_scene(
        model,
        DisplayOptions(mode=ViewerMode.FORCE_DIAGRAM, case_name="WIND_X", force_component=ForceComponent.M3),
    )
    label, unit = FORCE_UNITS[ForceComponent.M3]
    assert res_force.scalar_title == f"{label} ({unit})"
    assert res_force.scalar_title.isascii()
    assert res_force.diagram_mesh is not None
    assert res_force.diagram_outline is not None
    assert "force_value" in res_force.diagram_mesh.point_data
    assert "member_index" in res_force.diagram_mesh.cell_data
    assert res_force.scalar_range == (-45.0, 40.0)
    assert 0.0 in res_force.diagram_mesh.point_data["force_value"]

    # 4. MODAL mode: explicit MODE_1 and synthetic fallback MODE 3 (torsion), single-line by default
    res_modal_1 = build_scene(model, DisplayOptions(mode=ViewerMode.MODAL, modal_index=1))
    assert res_modal_1.scalar_title == "Mode 1 Amp"
    assert res_modal_1.scalar_range == (0.0, 1.0)
    assert res_modal_1.member_solids is None
    assert res_modal_1.member_lines is not None and "mode_amp" in res_modal_1.member_lines.point_data

    res_modal_3 = build_scene(model, DisplayOptions(mode=ViewerMode.MODAL, modal_index=3))
    assert res_modal_3.scalar_title == "Mode 3 Amp"
    assert res_modal_3.member_solids is None
    assert res_modal_3.member_lines is not None and "mode_amp" in res_modal_3.member_lines.point_data

    # 5. UTILIZATION mode: default single-line and opt-in extruded sections
    # Concrete members do not run steel stress-ratio (D/C) checks; steel beams do.
    res_util = build_scene(model, DisplayOptions(mode=ViewerMode.UTILIZATION, case_name="WIND_X"))
    assert res_util.scalar_title == "D/C Ratio"
    assert res_util.scalar_title.isascii()
    assert res_util.member_solids is None
    assert res_util.member_lines is not None and "dc_ratio" in res_util.member_lines.cell_data
    col_member = next(m for m in model.members if m.role == "column")
    steel_beam = next(m for m in model.members if m.role == "beam")
    assert compute_member_utilization(model, col_member, "WIND_X") == 0.0
    assert compute_member_utilization(model, steel_beam, "WIND_X") > 0.0

    sec_map = {s.id: s for s in model.sections}
    mat_map = {m.id: m for m in model.materials}
    assert is_steel_member(col_member, sec_map, mat_map) is False
    assert is_steel_member(steel_beam, sec_map, mat_map) is True
    dc_arr = res_util.member_lines.cell_data["dc_ratio"]
    col_idx = res_util.member_ids_rendered.index(col_member.id)
    beam_idx = res_util.member_ids_rendered.index(steel_beam.id)
    assert np.isnan(dc_arr[col_idx])
    assert np.isfinite(dc_arr[beam_idx]) and dc_arr[beam_idx] > 0.0

    res_dc_band = build_scene(
        model,
        DisplayOptions(mode=ViewerMode.MODEL, color_by=ColorBy.DC_BAND, case_name="WIND_X"),
    )
    assert any("混凝土" in lbl for lbl, _ in res_dc_band.categorical_entries)

    res_util_extruded = build_scene(
        model,
        DisplayOptions(mode=ViewerMode.UTILIZATION, case_name="WIND_X", single_line_contours=False),
    )
    assert res_util_extruded.member_solids is not None
    assert "dc_ratio" in res_util_extruded.member_solids.cell_data


def test_viewer_filter_story_and_role() -> None:
    model = _make_two_story_frame()

    res_story2 = build_scene(model, flt=ViewerFilter(stories=["Story2"]))
    assert len(res_story2.member_ids_rendered) == 8
    assert all(mid.startswith(("C2_", "B2_")) for mid in res_story2.member_ids_rendered)
    assert res_story2.area_ids_rendered == ["SLAB_2"]

    res_cols = build_scene(model, flt=ViewerFilter(roles=["column"]))
    assert len(res_cols.member_ids_rendered) == 8
    assert all(mid.startswith("C") for mid in res_cols.member_ids_rendered)
    assert res_cols.area_ids_rendered == []


def test_glyph_and_diagram_edge_cases() -> None:
    model = _make_two_story_frame()
    assert build_nodes_cloud([]) is None
    assert build_supports_glyphs([], 10.0) is None
    node_map = {n.id: n for n in model.nodes}
    axes_capped = build_local_axes_glyphs(model.members, node_map, span=10.0, max_members=5)
    assert axes_capped is not None and axes_capped.n_cells == 5 * 3

    loads_mesh = build_loads_glyphs(model, span=10.0)
    assert loads_mesh is not None and loads_mesh.n_cells == 5 * 12

    dm, do, rng, sc = build_force_diagrams(
        model,
        model.members,
        {m.id: i for i, m in enumerate(model.members)},
        "MISSING_CASE",
        ForceComponent.M3,
    )
    assert dm is None and do is None and rng == (0.0, 0.0) and sc == 1.0


def test_5000_members_extruded_performance() -> None:
    mat = gb_steel("Q355")
    sec = parse_section("H300x200x8x12", mat.id).model_copy(update={"id": "SEC_H300"})

    # 10x10x25 grid -> > 5000 members (columns + X beams + Y beams)
    nx, ny, nz = 10, 10, 25
    nodes: list[Node] = []
    node_xyz: dict[str, tuple[float, float, float]] = {}
    for k in range(nz):
        for j in range(ny):
            for i in range(nx):
                nid = f"N_{i}_{j}_{k}"
                xyz = (i * 5.0, j * 5.0, k * 3.5)
                node_xyz[nid] = xyz
                nodes.append(
                    Node(
                        id=nid,
                        xyz=xyz,
                        restraint=(True,) * 6 if k == 0 else (False,) * 6,
                    )
                )

    members: list[Member] = []
    col_axes = compute_csi_axes((0.0, 0.0, 0.0), (0.0, 0.0, 3.5))
    bx_axes = compute_csi_axes((0.0, 0.0, 0.0), (5.0, 0.0, 0.0))
    by_axes = compute_csi_axes((0.0, 0.0, 0.0), (0.0, 5.0, 0.0))

    idx = 0
    for k in range(nz - 1):
        for j in range(ny):
            for i in range(nx):
                if len(members) >= 5000:
                    break
                members.append(
                    Member(
                        id=f"M{idx}",
                        i_node=f"N_{i}_{j}_{k}",
                        j_node=f"N_{i}_{j}_{k + 1}",
                        section_id=sec.id,
                        role="column",
                        local_axes=col_axes,
                    )
                )
                idx += 1
                if i + 1 < nx and len(members) < 5000:
                    members.append(
                        Member(
                            id=f"M{idx}",
                            i_node=f"N_{i}_{j}_{k + 1}",
                            j_node=f"N_{i + 1}_{j}_{k + 1}",
                            section_id=sec.id,
                            role="beam",
                            local_axes=bx_axes,
                        )
                    )
                    idx += 1
                if j + 1 < ny and len(members) < 5000:
                    members.append(
                        Member(
                            id=f"M{idx}",
                            i_node=f"N_{i}_{j}_{k + 1}",
                            j_node=f"N_{i}_{j + 1}_{k + 1}",
                            section_id=sec.id,
                            role="beam",
                            local_axes=by_axes,
                        )
                    )
                    idx += 1

    assert len(members) == 5000
    model = UsmModel(
        meta=Meta(project="Grid5000"),
        materials=[mat],
        sections=[sec],
        nodes=nodes,
        members=members,
    )

    t0 = time.perf_counter()
    res = build_scene(model, DisplayOptions(mode=ViewerMode.MODEL, show_extruded_sections=True))
    elapsed = time.perf_counter() - t0

    assert elapsed < 3.0, f"5,000-member build_scene took {elapsed:.3f}s"
    assert res.member_solids is not None
    assert len(res.member_ids_rendered) == 5000
    member_idx = res.member_solids.cell_data["member_index"]
    assert len(member_idx) == 5000 * 18
    assert int(member_idx[0]) == 0
    assert int(member_idx[-1]) == 4999


def test_large_span_load_glyphs_and_labels_are_bounded() -> None:
    """Large-span models (e.g. 180 m factories) must cap load arrow lengths and thin labels."""
    from structai.usm import LineLoad, Loads
    from structai.viewer.glyphs import build_load_labels, build_loads_glyphs

    mat = gb_steel("Q355")
    sec = parse_section("H400x300x10x16", mat.id).model_copy(update={"id": "HM400"})
    nodes: list[Node] = []
    members: list[Member] = []
    line_loads: list[LineLoad] = []
    # 20 x 10 bay grid spanning 180 m x 90 m at Z = 9.0 m
    for iy in range(11):
        for ix in range(21):
            nodes.append(Node(id=f"N_{ix}_{iy}", xyz=(ix * 9.0, iy * 9.0, 9.0)))
    bx_axes = compute_csi_axes((0.0, 0.0, 0.0), (9.0, 0.0, 0.0))
    for iy in range(11):
        for ix in range(20):
            mid = f"B_{ix}_{iy}"
            members.append(
                Member(
                    id=mid,
                    i_node=f"N_{ix}_{iy}",
                    j_node=f"N_{ix + 1}_{iy}",
                    section_id="HM400",
                    role="beam",
                    local_axes=bx_axes,
                )
            )
            line_loads.append(
                LineLoad(
                    member_id=mid,
                    pattern="DEAD",
                    direction="global_z",
                    val_i=-2.0,
                    val_j=-2.0,
                )
            )
            line_loads.append(
                LineLoad(
                    member_id=mid,
                    pattern="LIVE",
                    direction="global_z",
                    val_i=-35.0 if ix % 2 == 0 else -3.5,
                    val_j=-35.0 if ix % 2 == 0 else -3.5,
                )
            )

    model = UsmModel(
        meta=Meta(project="LargeSpanLoadTest"),
        materials=[mat],
        sections=[sec],
        nodes=nodes,
        members=members,
        loads=Loads(line=line_loads),
    )

    glyphs = build_loads_glyphs(model, span=180.0)
    assert glyphs is not None
    # Arrows point downward (-Z) onto Z=9.0 m; tail Z must stay within <= 1.25 m above 9.0 m.
    z_min, z_max = float(glyphs.bounds[4]), float(glyphs.bounds[5])
    assert abs(z_min - 9.0) < 1e-4
    assert z_max - z_min <= 1.26

    positions, texts = build_load_labels(model)
    assert len(positions) == len(texts)
    assert len(texts) <= 80


def test_force_diagram_governing_envelope_combines_yjk_combinations() -> None:
    """FORCE_DIAGRAM under GOVERNING_CASE_KEY must superpose combinations and envelope per station."""
    from structai.usm import Combination, MemberForceResult, UsmResults
    from structai.viewer.diagrams import resolve_case_member_forces
    from structai.viewer.state import GOVERNING_CASE_KEY

    mat = gb_steel("Q355")
    sec = parse_section("H400x300x10x16", mat.id).model_copy(update={"id": "HM400"})
    n1 = Node(id="N1", xyz=(0.0, 0.0, 3.0))
    n2 = Node(id="N2", xyz=(6.0, 0.0, 3.0))
    mem = Member(
        id="B1",
        i_node="N1",
        j_node="N2",
        section_id="HM400",
        role="beam",
        local_axes=compute_csi_axes((0.0, 0.0, 3.0), (6.0, 0.0, 3.0)),
    )
    results = UsmResults(
        member_forces={
            "DEAD": {
                "B1": MemberForceResult(
                    stations=[0.0, 3.0, 6.0],
                    p=[0.0, 0.0, 0.0],
                    v2=[0.0, 0.0, 0.0],
                    v3=[0.0, 0.0, 0.0],
                    t=[0.0, 0.0, 0.0],
                    m2=[0.0, 0.0, 0.0],
                    m3=[-200.0, 400.0, -200.0],
                )
            },
            "LIVE": {
                "B1": MemberForceResult(
                    stations=[0.0, 3.0, 6.0],
                    p=[0.0, 0.0, 0.0],
                    v2=[0.0, 0.0, 0.0],
                    v3=[0.0, 0.0, 0.0],
                    t=[0.0, 0.0, 0.0],
                    m2=[0.0, 0.0, 0.0],
                    m3=[-120.0, 260.0, -140.0],
                )
            },
        }
    )
    model = UsmModel(
        meta=Meta(project="EnvTest"),
        materials=[mat],
        sections=[sec],
        nodes=[n1, n2],
        members=[mem],
        combinations=[
            Combination(id="YJK_C1", factors={"DEAD": 1.3, "LIVE": 1.5}, code="YJK"),
            Combination(id="YJK_C2", factors={"DEAD": 1.0, "LIVE": 0.5}, code="YJK"),
        ],
        results=results,
    )

    c1_map = resolve_case_member_forces(model, "YJK_C1")
    assert abs(c1_map["B1"].m3[0] - (-440.0)) < 1e-4
    assert abs(c1_map["B1"].m3[1] - 910.0) < 1e-4
    assert abs(c1_map["B1"].m3[2] - (-470.0)) < 1e-4

    scene_res = build_scene(
        model,
        DisplayOptions(
            mode=ViewerMode.FORCE_DIAGRAM,
            case_name=GOVERNING_CASE_KEY,
            force_component=ForceComponent.M3,
        ),
    )
    assert scene_res.case_used == GOVERNING_CASE_KEY
    assert abs(scene_res.scalar_range[0] - (-470.0)) < 1e-4
    assert abs(scene_res.scalar_range[1] - 910.0) < 1e-4


def test_3d_member_label_orientation_and_rc_beam_rebar_formatting() -> None:
    """Y-direction beams rotate 3D labels to 90 deg; RC beam T/B round to integers & stirrup to 1 decimal."""
    from structai.usm import ConcreteDesignResult, UsmResults, gb_concrete
    from structai.viewer.diagrams import compute_rc_member_rebar_cm2
    from structai.viewer.render import _member_label_orientation_deg

    assert _member_label_orientation_deg((0.0, 0.0, 3.0), (6.0, 0.0, 3.0)) == 0.0
    assert _member_label_orientation_deg((6.0, 0.0, 3.0), (0.0, 0.0, 3.0)) == 0.0
    assert _member_label_orientation_deg((0.0, 0.0, 3.0), (0.0, 6.0, 3.0)) == 90.0
    assert _member_label_orientation_deg((0.0, 6.0, 3.0), (0.0, 0.0, 3.0)) == 90.0
    assert _member_label_orientation_deg((0.0, 0.0, 0.0), (0.0, 0.0, 4.0)) == 0.0
    assert _member_label_orientation_deg((0.0, 0.0, 3.0), (5.0, 5.0, 3.0)) == 45.0

    mat = gb_concrete("C30")
    sec = parse_section("RECT300x600", mat.id).model_copy(update={"id": "BM300x600"})
    n1 = Node(id="N1", xyz=(0.0, 0.0, 3.0))
    n2 = Node(id="N2", xyz=(0.0, 6.0, 3.0))
    beam = Member(
        id="B1",
        i_node="N1",
        j_node="N2",
        section_id="BM300x600",
        role="beam",
        local_axes=compute_csi_axes((0.0, 0.0, 3.0), (0.0, 6.0, 3.0)),
    )
    model = UsmModel(
        meta=Meta(project="RcLabelTest"),
        materials=[mat],
        sections=[sec],
        nodes=[n1, n2],
        members=[beam],
        results=UsmResults(
            concrete_design={
                "B1": ConcreteDesignResult(
                    role="beam",
                    governing_combo="YJK_ENV",
                    as_top_cm2=31.1,
                    as_bot_cm2=32.6,
                    av_maj_cm2_per_m=3.8,
                )
            }
        ),
    )
    info = compute_rc_member_rebar_cm2(model, beam, "")
    assert info is not None
    assert info["label"] == "T:31/B:33 G:0.4"
