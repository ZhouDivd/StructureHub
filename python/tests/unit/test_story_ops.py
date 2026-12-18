"""Unit tests for story management, standard-floor linkage, and working-plane grouping."""

from __future__ import annotations

import pytest

from structai.usm import (
    AreaLoad,
    LineLoad,
    LoadPattern,
    PointLoad,
    StoryDef,
    TemperatureLoad,
    assert_valid_usm,
)
from structai.viewer.editor import ModelEditSession
from structai.viewer.layout2d import (
    StoryAssemblyRow,
    assemble_stories,
    build_working_planes,
    copy_story,
    create_story,
    draw_beam,
    draw_column,
    draw_shear_wall,
    draw_slab,
    ensure_stories,
    extract_plane_projection,
    generate_orthogonal_frame_grid,
    get_story_by_plane_z,
    list_standard_floor_groups,
    make_blank_usm_model,
    sync_standard_floor,
)
from structai.viewer.state import extract_story_elevations, has_story_concept


def _make_two_story_session() -> ModelEditSession:
    model = make_blank_usm_model("story_ops_test")
    sess = ModelEditSession(model)
    generate_orthogonal_frame_grid(
        sess,
        x_spans=[6.0],
        y_spans=[5.0],
        story_heights=[4.2, 3.3],
    )
    return sess


def test_state_and_session_snapshot_coalesce_invariants() -> None:
    # 1. Explicit stories on empty geometry still give story concept and elevations
    blank = make_blank_usm_model("stories_only")
    assert has_story_concept(blank) is False
    blank.stories = [
        StoryDef(no=2, name="2F", std_floor_no=2, bottom_z=4.2, height=3.3),
        StoryDef(no=1, name="1F", std_floor_no=1, bottom_z=0.0, height=4.2),
    ]
    assert has_story_concept(blank) is True
    assert extract_story_elevations(blank) == [("1F", 4.2), ("2F", 7.5)]

    # 2. apply_model_snapshot preserves stories across undo/redo
    sess = ModelEditSession(make_blank_usm_model("snap"))
    assert sess.coalesce_last_edit_with_snapshot(sess.model) is False
    next_m = sess.model.model_copy(deep=True)
    next_m.stories = [StoryDef(no=1, name="1F", std_floor_no=1, bottom_z=0.0, height=3.6)]
    sess.apply_model_snapshot(next_m, "Set stories")
    assert len(sess.model.stories) == 1
    assert sess.undo() is True
    assert sess.model.stories == []
    assert sess.redo() is True
    assert [s.name for s in sess.model.stories] == ["1F"]

    # 3. Coalescing _ModelSwapEdit + new snapshot keeps single undo step
    sess.mark_saved()
    swap2 = sess.model.model_copy(deep=True)
    swap2.stories.append(StoryDef(no=2, name="2F", std_floor_no=2, bottom_z=3.6, height=3.6))
    sess.apply_model_snapshot(swap2, "Add 2F")
    swap3 = sess.model.model_copy(deep=True)
    swap3.stories.append(StoryDef(no=3, name="3F", std_floor_no=2, bottom_z=7.2, height=3.6))
    assert sess.coalesce_last_edit_with_snapshot(swap3, suffix=" (+sync)") is True
    assert sess.undo_label == "Add 2F (+sync)"
    assert len(sess.model.stories) == 3
    assert sess.is_dirty is True
    assert sess.undo() is True
    assert len(sess.model.stories) == 1
    assert sess.is_dirty is False

    # 4. Coalescing _LoadEdit (which uses id()-based revert) + snapshot
    sess2 = _make_two_story_session()
    sess2.model.stories = ensure_stories(sess2.model)
    top_node = next(n for n in sess2.model.nodes if abs(n.xyz[2] - 4.2) < 1e-4)
    sess2.mark_saved()
    sess2.add_point_load(top_node.id, pattern="DEAD", forces=(0.0, 0.0, -25.0, 0.0, 0.0, 0.0))
    assert len(sess2.model.loads.point) == 1
    synced_copy = sess2.model.model_copy(deep=True)
    synced_copy.loads.point.append(
        PointLoad(node_id=top_node.id, pattern="DEAD", forces=(0.0, 0.0, -10.0, 0.0, 0.0, 0.0))
    )
    assert sess2.coalesce_last_edit_with_snapshot(synced_copy, suffix=" (+sync)") is True
    assert len(sess2.model.loads.point) == 2
    assert sess2.undo() is True
    assert len(sess2.model.loads.point) == 0
    assert sess2.is_dirty is False

    # 5. Coalescing when _saved_edit_marker was on old_top marks _saved_evicted=True
    sess2.add_point_load(top_node.id, pattern="DEAD", forces=(0.0, 0.0, -15.0, 0.0, 0.0, 0.0))
    sess2.mark_saved()
    assert sess2.is_dirty is False
    synced_copy2 = sess2.model.model_copy(deep=True)
    synced_copy2.stories.append(StoryDef(no=3, name="3F", std_floor_no=3, bottom_z=7.5, height=3.3))
    assert sess2.coalesce_last_edit_with_snapshot(synced_copy2, suffix=" (+sync)") is True
    assert sess2.is_dirty is True


def test_ensure_stories_groups_and_plane_lookup() -> None:
    sess = _make_two_story_session()
    stories = ensure_stories(sess.model)
    assert len(stories) == 2
    assert stories[0].bottom_z == pytest.approx(0.0)
    assert stories[0].height == pytest.approx(4.2)
    assert stories[1].bottom_z == pytest.approx(4.2)
    assert stories[1].height == pytest.approx(3.3)
    assert [s.std_floor_no for s in stories] == [1, 2]

    found = get_story_by_plane_z(stories, 7.45, tol=0.15)
    assert found is not None and found.no == 2
    assert get_story_by_plane_z(stories, 12.0, tol=0.15) is None

    groups = list_standard_floor_groups(
        [
            StoryDef(no=3, name="3F", std_floor_no=2, bottom_z=7.5, height=3.3),
            stories[0],
            stories[1],
        ]
    )
    assert list(groups.keys()) == [1, 2]
    assert [s.no for s in groups[2]] == [2, 3]


def test_create_story_all_four_positions_and_copy_verticals() -> None:
    sess = _make_two_story_session()
    sess.model.stories = ensure_stories(sess.model)
    # Add a shear wall on 1F to verify wall copying as well
    planes = build_working_planes(sess.model)
    plan_1f = planes[0]
    draw_shear_wall(sess, plan_1f, (0.0, 0.0), (6.0, 0.0), thickness_m=0.25)

    # 1. top (with copy_verticals=True)
    rf = create_story(sess, name="RF", height=3.0, position="top", copy_verticals=True)
    assert rf.no == 3
    assert rf.bottom_z == pytest.approx(7.5)
    assert rf.top_z == pytest.approx(10.5)
    rf_cols = [
        m for m in sess.model.members
        if m.role == "column"
        and abs(
            0.5 * (
                next(n.xyz[2] for n in sess.model.nodes if n.id == m.i_node)
                + next(n.xyz[2] for n in sess.model.nodes if n.id == m.j_node)
            ) - 9.0
        ) < 0.2
    ]
    assert len(rf_cols) == 4
    # Top story nodes must not be restrained
    rf_nodes = [n for n in sess.model.nodes if abs(n.xyz[2] - 10.5) < 0.05]
    assert len(rf_nodes) == 4 and all(not any(n.restraint) for n in rf_nodes)
    assert_valid_usm(sess.model)

    # 2. basement with copy_verticals=False keeps 1F supports intact
    b1_empty = create_story(sess, name="B1", height=3.6, position="basement", copy_verticals=False)
    assert b1_empty.no == 1
    assert b1_empty.is_basement is True
    assert b1_empty.bottom_z == pytest.approx(-3.6)
    assert b1_empty.top_z == pytest.approx(0.0)
    z0_restrained = [n for n in sess.model.nodes if abs(n.xyz[2]) < 1e-4 and any(n.restraint)]
    assert len(z0_restrained) == 4
    assert sess.undo() is True  # undo empty B1

    # 3. basement with copy_verticals=True moves supports down to -3.6m and copies columns + wall
    b1 = create_story(sess, name="B1", height=3.6, position="basement", copy_verticals=True)
    assert b1.no == 1
    assert b1.bottom_z == pytest.approx(-3.6)
    assert [s.no for s in sess.model.stories] == [1, 2, 3, 4]
    b1_bot_nodes = [n for n in sess.model.nodes if abs(n.xyz[2] + 3.6) < 1e-4]
    z0_nodes = [n for n in sess.model.nodes if abs(n.xyz[2]) < 1e-4]
    assert len(b1_bot_nodes) == 4 and all(any(n.restraint) for n in b1_bot_nodes)
    assert len(z0_nodes) == 4 and all(not any(n.restraint) for n in z0_nodes)
    b1_walls = [
        a for a in sess.model.areas
        if a.type == "wall"
        and min(next(n.xyz[2] for n in sess.model.nodes if n.id == nid) for nid in a.node_ids) < -3.0
    ]
    assert len(b1_walls) == 1
    assert_valid_usm(sess.model)

    # 4. above (insert 1.5F of height 3.0m above 1F (no=2, [0.0, 4.2]))
    mid = create_story(
        sess,
        name="1.5F",
        height=3.0,
        position="above",
        reference_story_no=2,
        copy_verticals=True,
    )
    assert mid.no == 3
    assert mid.bottom_z == pytest.approx(4.2)
    assert mid.top_z == pytest.approx(7.2)
    # Stories shifted upward above 4.2m: 2F becomes [7.2, 10.5], RF becomes [10.5, 13.5]
    assert [(s.name, s.bottom_z, s.top_z) for s in sess.model.stories] == [
        ("B1", -3.6, 0.0),
        ("Story1", 0.0, 4.2),
        ("1.5F", 4.2, 7.2),
        ("Story2", 7.2, 10.5),
        ("RF", 10.5, 13.5),
    ]
    node_map = {n.id: n for n in sess.model.nodes}
    for m in sess.model.members:
        dz = abs(node_map[m.i_node].xyz[2] - node_map[m.j_node].xyz[2])
        if m.role == "column":
            assert dz <= 4.2 + 1e-4  # No stretched columns!
    assert_valid_usm(sess.model)

    # 5. below (insert below 2F (now no=4, [7.2, 10.5]) with copy_verticals=False)
    gap = create_story(
        sess,
        name="M2",
        height=2.5,
        position="below",
        reference_story_no=4,
        copy_verticals=False,
    )
    assert gap.no == 4
    assert gap.bottom_z == pytest.approx(7.2)
    assert gap.top_z == pytest.approx(9.7)
    assert sess.model.stories[-1].top_z == pytest.approx(16.0)
    assert_valid_usm(sess.model)


def test_copy_story_mismatched_height_loads_and_restraint_stripping() -> None:
    sess = _make_two_story_session()
    sess.model.stories = [
        StoryDef(no=1, name="1F", std_floor_no=1, bottom_z=0.0, height=4.2),
        StoryDef(no=2, name="2F", std_floor_no=2, bottom_z=4.2, height=3.3),
    ]
    planes = build_working_planes(sess.model)
    plan_1f = planes[0]
    draw_shear_wall(sess, plan_1f, (0.0, 0.0), (0.0, 5.0), thickness_m=0.25)
    draw_slab(sess, plan_1f, [(0.0, 0.0), (6.0, 0.0), (6.0, 5.0), (0.0, 5.0)], thickness_m=0.14)

    # Attach point, line, area, and temperature loads to 1F
    sess.model.load_patterns.append(LoadPattern(id="DEAD", type="dead", self_weight_factor=1.0))
    n_1f_top = next(n for n in sess.model.nodes if abs(n.xyz[2] - 4.2) < 1e-4)
    b_1f = next(
        m for m in sess.model.members
        if m.role == "beam"
        and abs(next(n.xyz[2] for n in sess.model.nodes if n.id == m.i_node) - 4.2) < 1e-4
    )
    slab_1f = next(a for a in sess.model.areas if a.type == "slab")
    sess.model.loads.point.append(
        PointLoad(node_id=n_1f_top.id, pattern="DEAD", forces=(0.0, 0.0, -30.0, 0.0, 0.0, 0.0))
    )
    sess.model.loads.line.append(
        LineLoad(member_id=b_1f.id, pattern="DEAD", val_i=12.0, val_j=12.0)
    )
    sess.model.loads.area.append(
        AreaLoad(area_id=slab_1f.id, pattern="DEAD", value=4.5)
    )
    sess.model.loads.temperature.append(
        TemperatureLoad(target_type="member", target_id=b_1f.id, pattern="DEAD", delta_t_c=20.0)
    )

    # Copy 1F (4.2m) onto 2F (3.3m) + create 1 new 3.0m story, linked as standard floor 1
    targets = copy_story(
        sess,
        source_story_no=1,
        target_story_nos=[2],
        create_new_count=1,
        new_height=3.0,
        include_loads=True,
        clear_target=True,
        link_standard_floor=True,
    )
    assert len(targets) == 2
    assert all(t.std_floor_no == 1 for t in targets)
    assert targets[1].bottom_z == pytest.approx(7.5)
    assert targets[1].top_z == pytest.approx(10.5)

    # Non-bottom stories (4.2m, 7.5m, 10.5m) must have NO restraints
    for n in sess.model.nodes:
        if n.xyz[2] > 0.1:
            assert not any(n.restraint)
        else:
            assert any(n.restraint)

    # Check copied loads exist on all 3 stories
    assert len(sess.model.loads.point) == 3
    assert len(sess.model.loads.line) == 3
    assert len(sess.model.loads.area) == 3
    assert len(sess.model.loads.temperature) == 3
    # Verify slabs & walls copied to 2F and 3F
    assert len([a for a in sess.model.areas if a.type == "wall"]) == 3
    assert len([a for a in sess.model.areas if a.type == "slab"]) == 3
    assert_valid_usm(sess.model)

    # Unlinked copy with role filter
    targets2 = copy_story(
        sess,
        source_story_no=1,
        create_new_count=1,
        new_height=3.2,
        include_roles={"column"},
        include_slabs=False,
        include_walls=False,
        include_loads=False,
        link_standard_floor=False,
    )
    assert len(targets2) == 1
    assert targets2[0].std_floor_no != 1
    assert len([a for a in sess.model.areas if a.type == "slab"]) == 3  # unchanged
    assert_valid_usm(sess.model)


def test_assemble_stories_b1_1f_2f_to_6f_rf() -> None:
    sess = _make_two_story_session()
    sess.model.stories = [
        StoryDef(no=1, name="1F", std_floor_no=1, bottom_z=0.0, height=4.2),
        StoryDef(no=2, name="2F", std_floor_no=2, bottom_z=4.2, height=3.3),
    ]
    # Add a slab on 2F so std_floor_no=2 has distinct layout from 1F
    planes = build_working_planes(sess.model)
    plan_2f = [p for p in planes if p.kind == "story_plan"][1]
    draw_slab(sess, plan_2f, [(0.0, 0.0), (6.0, 0.0), (6.0, 5.0), (0.0, 5.0)], thickness_m=0.12)

    assembled = assemble_stories(
        sess,
        base_elevation_m=-3.6,
        rows=[
            StoryAssemblyRow(name="B1", std_floor_no=1, height=3.6, is_basement=True, source_story_no=1),
            StoryAssemblyRow(name="1F", std_floor_no=1, height=4.2, source_story_no=1),
            StoryAssemblyRow(name="2F", std_floor_no=2, height=3.3, repeat_count=5, source_story_no=2),
            StoryAssemblyRow(name="RF", std_floor_no=3, height=3.0, source_story_no=None),
        ],
    )
    assert [s.name for s in assembled] == ["B1", "1F", "2F", "3F", "4F", "5F", "6F", "RF"]
    assert assembled[0].bottom_z == pytest.approx(-3.6)
    assert assembled[0].is_basement is True
    assert assembled[-1].bottom_z == pytest.approx(20.7)
    assert assembled[-1].top_z == pytest.approx(23.7)

    # Fixed supports ONLY at B1 bottom (-3.6m), nowhere above
    for n in sess.model.nodes:
        if abs(n.xyz[2] + 3.6) < 1e-4:
            assert any(n.restraint)
        else:
            assert not any(n.restraint)

    # Inter-story nodes merged (no duplicate nodes at same XYZ):
    # B1, 1F, 2F..6F = 7 populated stories -> 8 elevation levels (z=-3.6 .. 17.1) * 4 nodes = 32 nodes!
    assert len(sess.model.nodes) == 32
    assert len([a for a in sess.model.areas if a.type == "slab"]) == 5  # 2F..6F
    assert_valid_usm(sess.model)

    # Single undo restores original 2-story model
    assert sess.undo() is True
    assert [s.name for s in sess.model.stories] == ["1F", "2F"]
    assert len(sess.model.nodes) == 12
    assert_valid_usm(sess.model)


def test_sync_standard_floor_draw_modify_delete_and_single_undo() -> None:
    sess = _make_two_story_session()
    sess.model.stories = [
        StoryDef(no=1, name="1F", std_floor_no=1, bottom_z=0.0, height=4.2),
        StoryDef(no=2, name="2F", std_floor_no=2, bottom_z=4.2, height=3.3),
    ]
    assemble_stories(
        sess,
        base_elevation_m=0.0,
        rows=[
            StoryAssemblyRow(name="1F", std_floor_no=1, height=4.2, source_story_no=1),
            StoryAssemblyRow(name="2F", std_floor_no=2, height=3.3, source_story_no=2),
            StoryAssemblyRow(name="3F", std_floor_no=2, height=3.6, source_story_no=2),
            StoryAssemblyRow(name="4F", std_floor_no=2, height=4.0, source_story_no=2),
        ],
    )
    planes = build_working_planes(sess.model)
    plan_2f = next(p for p in planes if p.kind == "story_plan" and p.std_floor_no == 2)
    assert plan_2f.story_no == 2
    assert plan_2f.linked_story_names == ("2F", "3F", "4F")

    # 1. Draw secondary beam on 2F -> sync propagates to 3F and 4F -> single undo reverts all 3!
    m_before = len(sess.model.members)
    draw_beam(sess, plan_2f, (3.0, 0.0), (3.0, 5.0), section_spec="BEAM250x500", auto_split=False)
    synced = sync_standard_floor(sess, 2, coalesce_with_last_edit=True)
    assert synced == 2
    assert len(sess.model.members) == m_before + 3
    assert_valid_usm(sess.model)
    assert sess.undo() is True
    assert len(sess.model.members) == m_before
    assert sess.redo() is True
    assert len(sess.model.members) == m_before + 3

    # 2. Modify column section on 2F -> sync propagates to 3F and 4F -> single undo reverts all 3!
    col_2f = next(
        m for m in sess.model.members
        if m.role == "column"
        and abs(next(n.xyz[2] for n in sess.model.nodes if n.id == m.i_node) - 4.2) < 1e-4
    )
    sess.assign_member_section([col_2f.id], "550x550", material_id="C30")
    new_col_sec = next(m.section_id for m in sess.model.members if m.id == col_2f.id)
    assert sync_standard_floor(sess, 2, coalesce_with_last_edit=True) == 2
    cols_new = [m for m in sess.model.members if m.section_id == new_col_sec]
    assert len(cols_new) == 3
    assert sess.undo() is True
    assert [m for m in sess.model.members if m.section_id == new_col_sec] == []

    # 3. Delete beam on 2F -> sync removes on 3F and 4F -> single undo restores all 3!
    sec_beam_2f = next(
        m for m in sess.model.members
        if m.section_id == "BEAM250x500"
        and abs(next(n.xyz[2] for n in sess.model.nodes if n.id == m.i_node) - 7.5) < 1e-4
    )
    sess.delete_members([sec_beam_2f.id])
    assert sync_standard_floor(sess, 2, coalesce_with_last_edit=True) == 2
    assert [m for m in sess.model.members if m.section_id == "BEAM250x500"] == []
    assert sess.undo() is True
    assert len([m for m in sess.model.members if m.section_id == "BEAM250x500"]) == 3
    assert_valid_usm(sess.model)


def test_working_planes_grouping_and_empty_floor_ghosting() -> None:
    # 1. Completely empty geometry with explicit stories still builds story planes
    empty_model = make_blank_usm_model("empty_stories")
    empty_model.stories = [
        StoryDef(no=1, name="1F", std_floor_no=1, bottom_z=0.0, height=4.2),
        StoryDef(no=2, name="2F", std_floor_no=2, bottom_z=4.2, height=3.6),
        StoryDef(no=3, name="3F", std_floor_no=2, bottom_z=7.8, height=3.6),
    ]
    planes = build_working_planes(empty_model)
    story_planes = [p for p in planes if p.kind == "story_plan"]
    assert len(story_planes) == 2
    assert story_planes[0].name == "1F (标准层 1, Z=4.20m)"
    assert story_planes[0].linked_story_names == ("1F",)
    assert story_planes[1].name == "[标准层 2] 2F~3F (共2层, Z=7.80m)"
    assert story_planes[1].story_no == 2
    assert story_planes[1].std_floor_no == 2
    assert story_planes[1].linked_story_names == ("2F", "3F")

    # Projection on empty floor produces no errors
    proj_empty = extract_plane_projection(empty_model, story_planes[1])
    assert proj_empty.nodes == [] and proj_empty.members == []

    # 2. Newly created empty upper floor above B1 + 1F: ghost columns/walls from 1F ONLY (not B1!)
    sess = ModelEditSession(make_blank_usm_model("ghost_test"))
    sess.model.stories = [
        StoryDef(no=1, name="B1", std_floor_no=1, bottom_z=-3.6, height=3.6, is_basement=True),
        StoryDef(no=2, name="1F", std_floor_no=2, bottom_z=0.0, height=3.6),
        StoryDef(no=3, name="2F", std_floor_no=3, bottom_z=3.6, height=6.4),
    ]
    planes = build_working_planes(sess.model)
    p_b1 = next(p for p in planes if p.story_no == 1)
    p_1f = next(p for p in planes if p.story_no == 2)
    p_2f = next(p for p in planes if p.story_no == 3)
    draw_column(sess, p_b1, (0.0, 0.0))
    draw_column(sess, p_1f, (6.0, 0.0))
    draw_shear_wall(sess, p_1f, (0.0, 5.0), (6.0, 5.0), thickness_m=0.25)

    proj_2f = extract_plane_projection(sess.model, p_2f)
    # 2F has no nodes at Z=10.0m, and must ghost 1F's column at (6,0) and wall, NOT B1's column at (0,0)!
    assert proj_2f.nodes == []
    assert len(proj_2f.members) == 1
    assert proj_2f.members[0].ghost is True
    assert proj_2f.members[0].p1_uv == pytest.approx((6.0, 0.0))
    assert len(proj_2f.areas) == 1
    assert proj_2f.areas[0].ghost is True
