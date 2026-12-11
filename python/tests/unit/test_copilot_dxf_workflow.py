"""Regression tests for DXF-without-Rhino & multi-zone Copilot USM workflows."""

from __future__ import annotations

import json
from pathlib import Path

import ezdxf
import pytest
from PySide6.QtWidgets import QApplication

from structai.usm import Material, Section, UsmModel
from structai.viewer.app import StructAIViewerWindow
from structai.viewer.copilot.controller import _serialize_tool_payload
from structai.viewer.copilot.sandbox import run_usm_script
from structai.viewer.copilot.tools import build_default_registry
from structai.viewer.editor import ModelEditSession
from structai.viewer.layout2d import load_underlay, make_blank_usm_model
from structai.viewer.layout2d.topology_ops import generate_orthogonal_frame_grid


def _get_qapp() -> QApplication:
    return QApplication.instance() or QApplication([])


def _write_sample_dxf(path: Path) -> Path:
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    doc.layers.add("S-COLUMN")
    doc.layers.add("S-TEXT")
    # Two rectangular columns (600x600 in mm -> 0.6x0.6m)
    for cx, cy in ((0.0, 0.0), (8000.0, 0.0), (0.0, 6000.0), (8000.0, 6000.0)):
        pts = [
            (cx - 300, cy - 300),
            (cx + 300, cy - 300),
            (cx + 300, cy + 300),
            (cx - 300, cy + 300),
        ]
        msp.add_lwpolyline(pts, close=True, dxfattribs={"layer": "S-COLUMN"})
    msp.add_text("KZ1 600x25", dxfattribs={"layer": "S-TEXT", "insert": (200.0, 200.0), "height": 300.0})
    doc.saveas(path)
    return path


def _make_two_zone_model() -> UsmModel:
    """Left zone x=[0,12] has COL1000x1000; right zone x=[12,24] has P600x25."""
    base = make_blank_usm_model("two_zone_plant")
    sess = ModelEditSession(base)
    generate_orthogonal_frame_grid(
        sess,
        x_spans=[6.0, 6.0, 6.0, 6.0],
        y_spans=[6.0, 6.0],
        story_heights=[9.0],
        col_section="COL1000x1000",
        beam_section="BEAM450x1000",
    )
    model = sess.model
    node_map = {n.id: n for n in model.nodes}
    pipe_sec = Section(
        id="P600x25",
        shape="pipe",
        dims={"od": 0.60, "tw": 0.025},
        material_id="Q355",
    )
    mat_q355 = Material(
        id="Q355",
        type="steel",
        grade="Q355",
        e=2.06e8,
        nu=0.3,
        density=78.5,
        fy=355000.0,
    )
    new_members = []
    for m in model.members:
        if m.role == "column":
            cx = float(node_map[m.i_node].xyz[0])
            if cx >= 12.0 - 1e-4:
                new_members.append(m.model_copy(update={"section_id": "P600x25"}))
                continue
        new_members.append(m)
    return model.model_copy(
        update={
            "materials": [*model.materials, mat_q355],
            "sections": [*model.sections, pipe_sec],
            "members": new_members,
        }
    )


def test_real_host_summary_no_component_error_and_dxf_session_auto_init(tmp_path: Path) -> None:
    _get_qapp()
    dxf_path = _write_sample_dxf(tmp_path / "COLUMN.dxf")
    reg = build_default_registry()

    # 1. DXF loaded on blank viewer without prior .usm: edit_session auto-initializes & context shows DXF
    win = StructAIViewerWindow(headless_test=True)
    try:
        ul = load_underlay(dxf_path)
        win.layout2d_panel.set_underlay(ul, fit_view=True)
        host = win._copilot_host
        assert host is not None
        assert host.get_edit_session() is not None

        snap = win._copilot_controller.get_context_snapshot()
        assert snap["has_underlay"] is True
        assert "COLUMN.dxf" in snap["summary"]

        # New underlay_query_entities reads text + segments cleanly
        res_ent = reg.execute("underlay_query_entities", host, {"text_contains": "600x25"})
        assert res_ent.ok is True
        assert res_ent.data["total_texts"] == 1
        assert "600x25" in res_ent.data["texts"][0]["text"]

        # New layout2d_draw_elements creates beams directly from Copilot without Rhino
        res_draw = reg.execute(
            "layout2d_draw_elements",
            host,
            {
                "columns": [{"xy": [0.0, 0.0], "section_spec": "P600x25"}],
                "beams": [
                    {
                        "p1": [0.0, 0.0],
                        "p2": [8.0, 0.0],
                        "section_spec": "HN1100x350x16x28",
                    }
                ],
            },
        )
        assert res_draw.ok is True
        assert len(res_draw.data["created_columns"]) == 1
        assert len(res_draw.data["created_beams"]) == 1

        # Sandbox run_usm_script has read-only access to loaded DXF underlay
        script_res = run_usm_script(
            "\n".join(
                [
                    "segs = underlay.segments(layers=['S-COLUMN'])",
                    "texts = underlay.texts()",
                    "assert len(segs) == 16 and len(texts) == 1",
                    "p1 = (0.0, 0.0, 0.0)",
                    "p2 = (0.0, 0.0, 6.0)",
                    "result_model = UsmModel(",
                    "    meta=Meta(project='from_dxf'),",
                    "    materials=[Material(id='Q355', type='steel', grade='Q355', "
                    "e=2.06e8, nu=0.3, density=78.5, fy=355000.0)],",
                    "    sections=[Section(id='P600x25', shape='pipe', "
                    "dims={'od':0.6,'tw':0.025}, material_id='Q355')],",
                    "    nodes=[Node(id='N1', xyz=p1, restraint=(True,True,True,True,True,True)), "
                    "Node(id='N2', xyz=p2)],",
                    "    members=[Member(id='C1', i_node='N1', j_node='N2', section_id='P600x25', "
                    "role='column', local_axes=compute_csi_axes(p1, p2))],",
                    ")",
                ]
            ),
            underlay=ul,
        )
        assert script_res.summary["members"] == 1
    finally:
        win.close()


def test_serialize_tool_payload_preserves_summary_and_two_zone_beam_infill() -> None:
    _get_qapp()
    # 1. Oversized payload (>8000 chars) keeps summary dicts & trimmed list instead of dropping data
    big_payload = {
        "ok": True,
        "summary": "Detected 155 column candidates.",
        "data": {
            "grid_xs_m": [0.0, 6.0, 12.0],
            "column_section_counts": {"P600x25": 40, "COL1000x1000": 115},
            "columns_by_section_bbox_xy": {"P600x25": [12.0, 0.0, 24.0, 12.0]},
            "columns": [{"xy": [float(i), 0.0], "section_spec": "P600x25"} for i in range(400)],
        },
    }
    compacted = json.loads(_serialize_tool_payload(big_payload, limit=2500))
    assert compacted["truncated"] is True
    assert compacted["data"]["column_section_counts"]["P600x25"] == 40
    assert compacted["data"]["columns_by_section_bbox_xy"]["P600x25"] == [12.0, 0.0, 24.0, 12.0]
    assert compacted["data"]["columns_total"] == 400
    assert len(compacted["data"]["columns"]) <= 25

    # 2. Full two-zone workflow matching user prompt:
    # "600x25钢柱区域，X向主梁HN1100,Y向主梁HN800,Y向3道次梁HN800"
    win = StructAIViewerWindow(model=_make_two_zone_model(), headless_test=True)
    try:
        host = win._copilot_host
        assert host is not None
        reg = build_default_registry()

        res_sum = reg.execute("get_model_summary", host, {})
        assert res_sum.ok is True
        assert res_sum.data["display_state"]["mode"] == "model"
        p600_bbox = res_sum.data["section_bboxes_xy"]["P600x25"]
        assert p600_bbox == pytest.approx([12.0, 0.0, 24.0, 12.0], abs=1e-3)

        # Query X-beams strictly inside the P600x25 region and update to HN1100
        res_qx = reg.execute(
            "query_members",
            host,
            {
                "role": "beam",
                "orientation": "x",
                "x_range": [p600_bbox[0], p600_bbox[2]],
                "y_range": [p600_bbox[1], p600_bbox[3]],
            },
        )
        assert res_qx.ok is True
        x_ids = res_qx.data["matched_ids"]
        assert len(x_ids) == 6  # 2 spans * 3 Y grid lines in [12, 24]
        res_ex = reg.execute(
            "edit_member_section",
            host,
            {"member_ids": x_ids, "section_id": "HN1100x350x16x28"},
        )
        assert res_ex.ok is True

        # Query Y-beams inside the P600x25 region and update to HN800
        res_qy = reg.execute(
            "query_members",
            host,
            {
                "role": "beam",
                "orientation": "y",
                "x_range": [p600_bbox[0], p600_bbox[2]],
                "y_range": [p600_bbox[1], p600_bbox[3]],
            },
        )
        assert res_qy.ok is True
        y_ids = res_qy.data["matched_ids"]
        assert len(y_ids) == 6  # 3 X grid lines (x=12,18,24) * 2 Y spans

        # Only change right-zone Y-beams (x >= 12) -> verify boundary beam filter & edit
        res_ey = reg.execute(
            "edit_member_section",
            host,
            {"member_ids": y_ids, "section_id": "HN800x300x14x26"},
        )
        assert res_ey.ok is True

        # Infill 3 Y-direction secondary beams ONLY in bays inside P600x25 x_range=[12, 24]
        res_infill = reg.execute(
            "layout2d_infill_secondary_beams",
            host,
            {
                "x_range": [p600_bbox[0], p600_bbox[2]],
                "y_range": [p600_bbox[1], p600_bbox[3]],
                "x_beam_count": 0,
                "y_beam_count": 3,
                "section_spec": "HN800x300x14x26",
            },
        )
        assert res_infill.ok is True
        assert res_infill.data["bay_count"] == 4
        assert len(res_infill.data["created_members"]) == 12

        # Confirm left zone x < 12 beams remain BEAM450x1000
        n_map = {n.id: n for n in win._model.nodes}
        left_beams = [
            m
            for m in win._model.members
            if m.role == "beam"
            and 0.5 * (n_map[m.i_node].xyz[0] + n_map[m.j_node].xyz[0]) < 12.0
        ]
        assert left_beams and all(m.section_id == "BEAM450x1000" for m in left_beams)

        # Verify section shorthands ('HN1100', 'HN800') resolve cleanly in tools
        res_shorthand_edit = reg.execute(
            "edit_member_section",
            host,
            {"member_ids": [left_beams[0].id], "section_id": "HN1100"},
        )
        assert res_shorthand_edit.ok is True
        assert res_shorthand_edit.data["section_id"] == "HN1100x350x16x28"

        res_shorthand_infill = reg.execute(
            "layout2d_infill_secondary_beams",
            host,
            {
                "x_range": [0.0, 12.0],
                "y_range": [0.0, 6.0],
                "x_beam_count": 0,
                "y_beam_count": 2,
                "section_spec": "HN800",
            },
        )
        assert res_shorthand_infill.ok is True
        assert res_shorthand_infill.data["section_spec"] == "HN800x300x14x26"
    finally:
        win.close()
