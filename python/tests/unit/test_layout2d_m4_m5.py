"""Unit and integration tests for M4 (Copilot underlay recognition & secondary beams) and M5 (DXF export)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import ezdxf
import pytest

from structai.usm import UsmModel, assert_valid_usm
from structai.viewer.copilot.tools import ToolRegistry, build_default_registry
from structai.viewer.editor import ModelEditSession
from structai.viewer.layout2d import (
    UnderlayDocument,
    WorkingPlane,
    apply_detected_candidates,
    auto_infill_secondary_beams_in_bay,
    build_working_planes,
    detect_columns_and_walls_from_underlay,
    detect_grids_from_underlay,
    draw_beam,
    draw_shear_wall,
    draw_slab,
    export_layout_dxf,
    generate_orthogonal_frame_grid,
    load_underlay,
    make_blank_usm_model,
)


def _create_sample_arch_dxf(path: Path) -> Path:
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 4  # mm
    msp = doc.modelspace()
    doc.layers.add("AXIS", color=1)
    doc.layers.add("COL", color=3)
    doc.layers.add("WALL", color=6)

    # 2x1 bay axes: X = 0, 6000, 12000; Y = 0, 5000 (mm)
    for gx in (0.0, 6000.0, 12000.0):
        msp.add_line((gx, -1000.0), (gx, 6000.0), dxfattribs={"layer": "AXIS"})
    for gy in (0.0, 5000.0):
        msp.add_line((-1000.0, gy), (13000.0, gy), dxfattribs={"layer": "AXIS"})

    # 6 rectangular 500x500 mm columns centered on grid intersections
    for gx in (0.0, 6000.0, 12000.0):
        for gy in (0.0, 5000.0):
            hw = 250.0
            pts = [
                (gx - hw, gy - hw),
                (gx + hw, gy - hw),
                (gx + hw, gy + hw),
                (gx - hw, gy + hw),
            ]
            msp.add_lwpolyline(pts, close=True, dxfattribs={"layer": "COL"})

    # Vertical shear wall segment (thickness 300 mm, length 4000 mm) along x = 12000 mm
    msp.add_line((11850.0, 500.0), (11850.0, 4500.0), dxfattribs={"layer": "WALL"})
    msp.add_line((12150.0, 500.0), (12150.0, 4500.0), dxfattribs={"layer": "WALL"})
    doc.saveas(path)
    return path


def test_m5_export_layout_dxf_layers_and_coordinates(tmp_path: Path) -> None:
    model = make_blank_usm_model("dxf_export_test")
    sess = ModelEditSession(model)
    generate_orthogonal_frame_grid(
        sess,
        x_spans=[6.0, 6.0],
        y_spans=[5.0],
        story_heights=[3.6, 3.6],
    )
    planes = build_working_planes(sess.model)
    plane_1f = planes[0]
    draw_shear_wall(sess, plane_1f, (12.0, 0.0), (12.0, 5.0), thickness_m=0.30)
    draw_slab(
        sess,
        plane_1f,
        [(0.0, 0.0), (6.0, 0.0), (6.0, 5.0), (0.0, 5.0)],
        thickness_m=0.14,
    )
    assert_valid_usm(sess.model)

    out_dxf = tmp_path / "layout_export.dxf"
    rep = export_layout_dxf(sess.model, out_dxf, export_all_plans=True, units_mm=True)
    assert rep.output_dxf.is_file()
    assert rep.units_mm is True
    assert rep.plane_count >= 2
    assert rep.column_count >= 12
    assert rep.beam_count >= 14
    assert rep.wall_count >= 1
    assert rep.slab_count >= 1

    doc = ezdxf.readfile(out_dxf)
    assert int(doc.header.get("$INSUNITS", 0)) == 4
    layer_names = {layer.dxf.name for layer in doc.layers}
    assert {"AXIS", "COL", "WALL", "BEAM", "SLAB", "DIM", "TEXT"}.issubset(layer_names)

    msp = doc.modelspace()
    hatches = list(msp.query("HATCH"))
    assert any(h.dxf.layer == "COL" for h in hatches)
    assert any(h.dxf.layer == "WALL" for h in hatches)
    circles = list(msp.query("CIRCLE"))
    assert any(c.dxf.layer == "AXIS" for c in circles)

    # Verify first plan X-axis lines match 0, 6000, 12000 mm cleanly (< 1 mm tolerance)
    axis_lines = [e for e in msp.query("LINE") if e.dxf.layer == "AXIS"]
    vert_xs = sorted(
        {
            round(e.dxf.start.x, 3)
            for e in axis_lines
            if abs(e.dxf.start.x - e.dxf.end.x) < 1e-3 and e.dxf.start.x <= 15000.0
        }
    )
    assert vert_xs[:3] == pytest.approx([0.0, 6000.0, 12000.0], abs=1.0)


def test_m4_underlay_heuristic_detect_apply_and_secondary_infill(tmp_path: Path) -> None:
    dxf_path = _create_sample_arch_dxf(tmp_path / "arch_plan.dxf")
    ul = load_underlay(dxf_path)

    xs, ys = detect_grids_from_underlay(ul)
    assert xs == pytest.approx([0.0, 6.0, 12.0], abs=0.05)
    assert ys == pytest.approx([0.0, 5.0], abs=0.05)

    proposal = detect_columns_and_walls_from_underlay(ul)
    assert len(proposal.columns) == 6
    assert len(proposal.walls) == 1
    assert proposal.walls[0].thickness_m == pytest.approx(0.30, abs=0.01)

    model = make_blank_usm_model("ai_detect_test")
    sess = ModelEditSession(model)
    plane = WorkingPlane(
        kind="story_plan",
        name="1F (Z=3.60m)",
        origin_m=(0.0, 0.0, 3.60),
        z_bot_m=0.0,
        z_top_m=3.60,
    )
    created = apply_detected_candidates(sess, plane, proposal)
    assert len(created["columns"]) == 6
    assert len(created["walls"]) == 1

    # Add perimeter girders around the 6m x 5m left bay
    draw_beam(sess, plane, (0.0, 0.0), (6.0, 0.0), section_spec="BEAM300x600")
    draw_beam(sess, plane, (6.0, 0.0), (6.0, 5.0), section_spec="BEAM300x600")
    draw_beam(sess, plane, (6.0, 5.0), (0.0, 5.0), section_spec="BEAM300x600")
    draw_beam(sess, plane, (0.0, 5.0), (0.0, 0.0), section_spec="BEAM300x600")

    # Infill secondary beams along short 5m span, max spacing 2.2 m -> 3 equal spaces => 2 beams
    sec_beams = auto_infill_secondary_beams_in_bay(
        sess,
        plane,
        [(0.0, 0.0), (6.0, 0.0), (6.0, 5.0), (0.0, 5.0)],
        max_spacing_m=2.2,
        section_spec="H350x175x7x11",
        pin_ends=True,
        along_short_span=True,
    )
    assert len(sec_beams) == 2

    # Boundary top/bottom girders should have auto-split into 3 segments each (at u=2.0, 4.0)
    node_map = {n.id: n for n in sess.model.nodes}
    beams = [m for m in sess.model.members if m.role == "beam"]
    assert len(beams) == 2 + 3 + 3 + 1 + 1
    assert_valid_usm(sess.model)
    assert any(abs(n.xyz[0] - 2.0) < 1e-3 for n in node_map.values())
    assert any(abs(n.xyz[0] - 4.0) < 1e-3 for n in node_map.values())


class _FakeLayoutCopilotHost:
    def __init__(self, session: ModelEditSession, underlay: UnderlayDocument, plane: WorkingPlane) -> None:
        self._session = session
        self._underlay = underlay
        self._plane = plane
        self._candidates: Any | None = None
        self.edited_notes: list[str] = []

    def get_model(self) -> UsmModel:
        return self._session.model

    def get_model_path(self) -> Path | None:
        return None

    def get_edit_session(self) -> ModelEditSession:
        return self._session

    def get_selection(self) -> list[tuple[str, str]]:
        return []

    def get_display_state(self) -> dict[str, Any]:
        return {"mode": "undeformed"}

    def get_last_code_report(self) -> Any | None:
        return None

    def set_last_code_report(self, report: Any) -> None:
        _ = report

    def apply_viewport_focus(self, **_kwargs: Any) -> None:
        pass

    def notify_model_edited(self, label: str, *, full_rebuild: bool = False) -> None:
        _ = full_rebuild
        self.edited_notes.append(label)

    def trigger_etabs_solve(self) -> str:
        return ""

    def trigger_report_build(self, output_dir: str | None = None) -> str:
        _ = output_dir
        return ""

    def load_usm_file(self, path: str | Path) -> None:
        _ = path

    def get_underlay(self) -> UnderlayDocument:
        return self._underlay

    def get_layout2d_plane(self) -> WorkingPlane:
        return self._plane

    def get_layout2d_candidates(self) -> Any | None:
        return self._candidates

    def set_layout2d_candidates(self, proposal: Any | None) -> None:
        self._candidates = proposal


def test_m4_copilot_tools_and_panel_workflow(tmp_path: Path) -> None:
    dxf_path = _create_sample_arch_dxf(tmp_path / "copilot_arch.dxf")
    ul = load_underlay(dxf_path)
    model = make_blank_usm_model("copilot_layout")
    sess = ModelEditSession(model)
    plane = WorkingPlane(
        kind="story_plan",
        name="1F (Z=3.60m)",
        origin_m=(0.0, 0.0, 3.60),
        z_bot_m=0.0,
        z_top_m=3.60,
    )
    host = _FakeLayoutCopilotHost(sess, ul, plane)
    reg: ToolRegistry = build_default_registry()

    out_layers = reg.execute("underlay_list_layers", host, {})
    assert out_layers.ok is True
    assert {row["name"] for row in out_layers.data["layers"]} >= {"AXIS", "COL", "WALL"}

    out_grids = reg.execute("underlay_detect_grids", host, {})
    assert out_grids.ok is True
    assert out_grids.data["grid_xs_m"] == pytest.approx([0.0, 6.0, 12.0], abs=0.05)

    out_detect = reg.execute("underlay_detect_columns_walls", host, {})
    assert out_detect.ok is True
    assert len(out_detect.data["columns"]) == 6
    assert len(out_detect.data["walls"]) == 1
    assert host.get_layout2d_candidates() is not None
    # Read tool must not mutate model
    assert len(sess.model.members) == 0

    out_apply = reg.execute("layout2d_apply_detected_candidates", host, {})
    assert out_apply.ok is True
    assert out_apply.undoable is True
    assert len(out_apply.data["created_columns"]) == 6
    assert len(out_apply.data["created_walls"]) == 1
    assert host.get_layout2d_candidates() is None

    out_infill = reg.execute(
        "layout2d_infill_secondary_beams",
        host,
        {
            "bay_polygon_uv": [[0.0, 0.0], [6.0, 0.0], [6.0, 5.0], [0.0, 5.0]],
            "max_spacing_m": 2.2,
            "section_spec": "H350x175x7x11",
        },
    )
    assert out_infill.ok is True
    assert out_infill.undoable is True
    assert len(out_infill.data["created_members"]) == 2
    assert_valid_usm(sess.model)

    # Also verify Qt Layout2DPanel workflow if PySide6 is usable
    from PySide6.QtWidgets import QApplication

    from structai.viewer.layout2d.panel import Layout2DPanel

    _app = QApplication.instance() or QApplication([])
    panel = Layout2DPanel()
    panel_model = make_blank_usm_model("panel_detect")
    panel_sess = ModelEditSession(panel_model)
    panel.sync_from_model(panel_model, panel_sess, fit_view=True)
    panel.set_underlay(ul, fit_view=True)
    prop = panel.detect_underlay_candidates()
    assert prop is not None
    assert len(prop.columns) == 6
    accepted = panel.accept_detected_candidates()
    assert len(accepted["columns"]) == 6
    assert len(accepted["walls"]) == 1
    assert_valid_usm(panel_sess.model)
