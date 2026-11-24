"""Abaqus 2025 ODB to ASCII VTU (.vtu) and JSON result summary exporter."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from pydantic import BaseModel, Field


class AbaqusResultSummary(BaseModel):
    """Summary of key Abaqus 2025 FEA outputs for a single joint submodel."""

    job_name: str
    step_name: str
    frame_index: int
    converged: bool
    node_count: int
    element_count: int
    max_mises_mpa: float
    max_peeq: float
    max_disp_mm: float
    yield_stress_mpa: float
    stress_utilization: float
    element_types: list[str] = Field(default_factory=list)


def _format_data_array(name: str, values: list[Any], expected_len: int) -> list[str]:
    if len(values) != expected_len:
        raise ValueError(
            f"Array '{name}' length {len(values)} does not match expected count {expected_len}."
        )
    safe_name = escape(name, {'"': "&quot;"})
    if not values:
        return [
            f'        <DataArray type="Float64" Name="{safe_name}" '
            f'NumberOfComponents="1" format="ascii"/>'
        ]

    first = values[0]
    if isinstance(first, (tuple, list)):
        n_comp = len(first)
        if n_comp <= 0:
            raise ValueError(f"Vector array '{name}' has empty component tuple.")
        flat = " ".join(f"{float(c):.10g}" for row in values for c in row)
    else:
        n_comp = 1
        flat = " ".join(f"{float(v):.10g}" for v in values)

    return [
        f'        <DataArray type="Float64" Name="{safe_name}" '
        f'NumberOfComponents="{n_comp}" format="ascii">',
        f"          {flat}",
        "        </DataArray>",
    ]


def write_ascii_vtu(
    output_path: str | Path,
    points: list[tuple[float, float, float]],
    cells: list[list[int]],
    cell_types: list[int],
    point_data: dict[str, list[Any]] | None = None,
    cell_data: dict[str, list[Any]] | None = None,
) -> Path:
    """Write a VTK XML UnstructuredGrid (``.vtu``, ASCII) readable by ``pyvista.read``."""
    if len(cells) != len(cell_types):
        raise ValueError(
            f"cells length ({len(cells)}) must match cell_types length ({len(cell_types)})."
        )

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    n_pts = len(points)
    n_cells = len(cells)

    lines: list[str] = [
        '<?xml version="1.0" encoding="utf-8"?>',
        '<VTKFile type="UnstructuredGrid" version="0.1" byte_order="LittleEndian">',
        "  <UnstructuredGrid>",
        f'    <Piece NumberOfPoints="{n_pts}" NumberOfCells="{n_cells}">',
    ]

    if point_data:
        lines.append("      <PointData>")
        for arr_name, arr_vals in point_data.items():
            lines.extend(_format_data_array(arr_name, arr_vals, n_pts))
        lines.append("      </PointData>")
    else:
        lines.append("      <PointData/>")

    if cell_data:
        lines.append("      <CellData>")
        for arr_name, arr_vals in cell_data.items():
            lines.extend(_format_data_array(arr_name, arr_vals, n_cells))
        lines.append("      </CellData>")
    else:
        lines.append("      <CellData/>")

    pts_str = " ".join(f"{float(x):.10g} {float(y):.10g} {float(z):.10g}" for x, y, z in points)
    lines.extend(
        [
            "      <Points>",
            '        <DataArray type="Float64" NumberOfComponents="3" format="ascii">',
            f"          {pts_str}",
            "        </DataArray>",
            "      </Points>",
        ]
    )

    conn_list: list[str] = []
    offsets_list: list[str] = []
    running_offset = 0
    for cell in cells:
        for idx in cell:
            conn_list.append(str(int(idx)))
        running_offset += len(cell)
        offsets_list.append(str(running_offset))

    types_str = " ".join(str(int(t)) for t in cell_types)
    lines.extend(
        [
            "      <Cells>",
            '        <DataArray type="Int32" Name="connectivity" format="ascii">',
            f"          {' '.join(conn_list)}",
            "        </DataArray>",
            '        <DataArray type="Int32" Name="offsets" format="ascii">',
            f"          {' '.join(offsets_list)}",
            "        </DataArray>",
            '        <DataArray type="UInt8" Name="types" format="ascii">',
            f"          {types_str}",
            "        </DataArray>",
            "      </Cells>",
            "    </Piece>",
            "  </UnstructuredGrid>",
            "</VTKFile>",
        ]
    )

    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out


def generate_odb_export_script(
    odb_path: str | Path,
    vtu_path: str | Path,
    summary_path: str | Path,
    fy_mpa: float,
) -> str:
    """Generate a self-contained Python 3.10.5 script for ``abq2025 python`` ODB export."""
    odb_lit = json.dumps(str(odb_path), ensure_ascii=True)
    vtu_lit = json.dumps(str(vtu_path), ensure_ascii=True)
    summary_lit = json.dumps(str(summary_path), ensure_ascii=True)
    fy_val = float(fy_mpa)

    return f'''# Auto-generated Abaqus 2025 ODB -> VTU & JSON exporter (Python 3.10.5, stdlib + odbAccess)
import json
import math
import os
from xml.sax.saxutils import escape

from odbAccess import openOdb

ODB_PATH = {odb_lit}
VTU_PATH = {vtu_lit}
SUMMARY_PATH = {summary_lit}
YIELD_STRESS_MPA = {fy_val!r}

ELEMENT_VTK_MAP = {{
    "S4": 9,
    "S4R": 9,
    "S4RT": 9,
    "S4R5": 9,
    "CPE4": 9,
    "CPE4R": 9,
    "CPS4": 9,
    "CPS4R": 9,
    "S3": 5,
    "S3R": 5,
    "S3RS": 5,
    "STRI3": 5,
    "C3D8": 12,
    "C3D8R": 12,
    "C3D8I": 12,
    "C3D8H": 12,
    "C3D8T": 12,
    "C3D4": 10,
    "C3D4H": 10,
    "C3D6": 13,
    "C3D10": 24,
    "C3D10M": 24,
    "C3D20": 25,
    "C3D20R": 25,
    "B31": 3,
    "B31H": 3,
    "T3D2": 3,
}}


def _fallback_vtk_type(n_verts):
    if n_verts == 2:
        return 3
    if n_verts == 3:
        return 5
    if n_verts == 4:
        return 9
    if n_verts == 8:
        return 12
    if n_verts > 4:
        return 7
    return 1


def _extract_mises(val):
    mises_val = getattr(val, "mises", None)
    if mises_val is not None:
        return float(mises_val)
    data = val.data
    if len(data) >= 6:
        s11 = float(data[0])
        s22 = float(data[1])
        s33 = float(data[2])
        s12 = float(data[3])
        s13 = float(data[4])
        s23 = float(data[5])
        return math.sqrt(
            0.5
            * (
                (s11 - s22) ** 2
                + (s22 - s33) ** 2
                + (s33 - s11) ** 2
                + 6.0 * (s12 ** 2 + s13 ** 2 + s23 ** 2)
            )
        )
    if len(data) >= 4:
        s11 = float(data[0])
        s22 = float(data[1])
        s33 = float(data[2])
        s12 = float(data[3])
        return math.sqrt(
            0.5
            * ((s11 - s22) ** 2 + (s22 - s33) ** 2 + (s33 - s11) ** 2 + 6.0 * (s12 ** 2))
        )
    return 0.0


def _format_data_array(name, values):
    safe_name = escape(name, {{'"': "&quot;"}})
    if not values:
        return [
            '        <DataArray type="Float64" Name="'
            + safe_name
            + '" NumberOfComponents="1" format="ascii"/>'
        ]
    first = values[0]
    if isinstance(first, (tuple, list)):
        n_comp = len(first)
        flat = " ".join("{{:.10g}}".format(float(c)) for row in values for c in row)
    else:
        n_comp = 1
        flat = " ".join("{{:.10g}}".format(float(v)) for v in values)
    return [
        '        <DataArray type="Float64" Name="'
        + safe_name
        + '" NumberOfComponents="'
        + str(n_comp)
        + '" format="ascii">',
        "          " + flat,
        "        </DataArray>",
    ]


def _write_vtu(out_path, points, cells, cell_types, point_data, cell_data):
    out_dir = os.path.dirname(os.path.abspath(out_path))
    if out_dir and not os.path.exists(out_dir):
        os.makedirs(out_dir, exist_ok=True)
    n_pts = len(points)
    n_cells = len(cells)
    lines = [
        '<?xml version="1.0" encoding="utf-8"?>',
        '<VTKFile type="UnstructuredGrid" version="0.1" byte_order="LittleEndian">',
        "  <UnstructuredGrid>",
        '    <Piece NumberOfPoints="{{}}" NumberOfCells="{{}}">'.format(n_pts, n_cells),
    ]
    if point_data:
        lines.append("      <PointData>")
        for arr_name, arr_vals in point_data.items():
            lines.extend(_format_data_array(arr_name, arr_vals))
        lines.append("      </PointData>")
    else:
        lines.append("      <PointData/>")

    if cell_data:
        lines.append("      <CellData>")
        for arr_name, arr_vals in cell_data.items():
            lines.extend(_format_data_array(arr_name, arr_vals))
        lines.append("      </CellData>")
    else:
        lines.append("      <CellData/>")

    pts_str = " ".join(
        "{{:.10g}} {{:.10g}} {{:.10g}}".format(float(p[0]), float(p[1]), float(p[2]))
        for p in points
    )
    lines.extend(
        [
            "      <Points>",
            '        <DataArray type="Float64" NumberOfComponents="3" format="ascii">',
            "          " + pts_str,
            "        </DataArray>",
            "      </Points>",
        ]
    )

    conn_list = []
    offsets_list = []
    running = 0
    for cell in cells:
        for idx in cell:
            conn_list.append(str(int(idx)))
        running += len(cell)
        offsets_list.append(str(running))
    types_str = " ".join(str(int(t)) for t in cell_types)
    lines.extend(
        [
            "      <Cells>",
            '        <DataArray type="Int32" Name="connectivity" format="ascii">',
            "          " + " ".join(conn_list),
            "        </DataArray>",
            '        <DataArray type="Int32" Name="offsets" format="ascii">',
            "          " + " ".join(offsets_list),
            "        </DataArray>",
            '        <DataArray type="UInt8" Name="types" format="ascii">',
            "          " + types_str,
            "        </DataArray>",
            "      </Cells>",
            "    </Piece>",
            "  </UnstructuredGrid>",
            "</VTKFile>",
        ]
    )
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write("\\n".join(lines) + "\\n")


def main():
    odb = openOdb(path=ODB_PATH, readOnly=True)
    try:
        points = []
        cells = []
        cell_types = []
        node_map = {{}}
        node_label_only = {{}}
        elem_map = {{}}
        elem_label_only = {{}}
        element_types = []
        seen_etypes = set()

        for inst_name, inst in odb.rootAssembly.instances.items():
            if len(inst.elements) == 0:
                continue
            for node in inst.nodes:
                n_lbl = int(node.label)
                coords = node.coordinates
                pt_idx = len(points)
                points.append((float(coords[0]), float(coords[1]), float(coords[2])))
                node_map[(inst_name, n_lbl)] = pt_idx
                if n_lbl not in node_label_only:
                    node_label_only[n_lbl] = pt_idx
            for elem in inst.elements:
                e_lbl = int(elem.label)
                e_type = str(elem.type).strip().upper()
                if e_type and e_type not in seen_etypes:
                    seen_etypes.add(e_type)
                    element_types.append(e_type)
                conn = []
                for n_lbl in elem.connectivity:
                    idx = node_map.get((inst_name, int(n_lbl)))
                    if idx is None:
                        idx = node_label_only.get(int(n_lbl))
                    if idx is not None:
                        conn.append(idx)
                if not conn:
                    continue
                vtk_t = ELEMENT_VTK_MAP.get(e_type)
                if vtk_t is None:
                    vtk_t = _fallback_vtk_type(len(conn))
                c_idx = len(cells)
                cells.append(conn)
                cell_types.append(vtk_t)
                elem_map[(inst_name, e_lbl)] = c_idx
                if e_lbl not in elem_label_only:
                    elem_label_only[e_lbl] = c_idx

        steps = list(odb.steps.values())
        if not steps:
            raise RuntimeError("ODB contains no analysis steps.")
        step = steps[-1]
        step_name = str(step.name)
        frames = step.frames
        if not frames:
            raise RuntimeError("Last ODB step contains no frames.")
        frame_index = len(frames) - 1
        frame = frames[-1]

        n_pts = len(points)
        n_cells = len(cells)

        u_vec = [(0.0, 0.0, 0.0)] * n_pts
        u_mag = [0.0] * n_pts
        if "U" in frame.fieldOutputs:
            for val in frame.fieldOutputs["U"].values:
                inst_obj = getattr(val, "instance", None)
                inst_name = inst_obj.name if inst_obj is not None else ""
                n_lbl = int(getattr(val, "nodeLabel", -1))
                pt_idx = node_map.get((inst_name, n_lbl))
                if pt_idx is None:
                    pt_idx = node_label_only.get(n_lbl)
                if pt_idx is None:
                    continue
                data = val.data
                ux = float(data[0]) if len(data) > 0 else 0.0
                uy = float(data[1]) if len(data) > 1 else 0.0
                uz = float(data[2]) if len(data) > 2 else 0.0
                u_vec[pt_idx] = (ux, uy, uz)
                u_mag[pt_idx] = math.sqrt(ux * ux + uy * uy + uz * uz)

        mises_sum = [0.0] * n_cells
        mises_cnt = [0] * n_cells
        if "S" in frame.fieldOutputs:
            for val in frame.fieldOutputs["S"].values:
                inst_obj = getattr(val, "instance", None)
                inst_name = inst_obj.name if inst_obj is not None else ""
                e_lbl = int(getattr(val, "elementLabel", -1))
                c_idx = elem_map.get((inst_name, e_lbl))
                if c_idx is None:
                    c_idx = elem_label_only.get(e_lbl)
                if c_idx is None:
                    continue
                mises_sum[c_idx] += _extract_mises(val)
                mises_cnt[c_idx] += 1

        cell_mises = [
            mises_sum[i] / mises_cnt[i] if mises_cnt[i] > 0 else 0.0
            for i in range(n_cells)
        ]

        pt_mises_sum = [0.0] * n_pts
        pt_mises_cnt = [0] * n_pts
        for c_idx, conn in enumerate(cells):
            if mises_cnt[c_idx] == 0:
                continue
            m_val = cell_mises[c_idx]
            for pt_idx in conn:
                pt_mises_sum[pt_idx] += m_val
                pt_mises_cnt[pt_idx] += 1
        point_mises = [
            pt_mises_sum[i] / pt_mises_cnt[i] if pt_mises_cnt[i] > 0 else 0.0
            for i in range(n_pts)
        ]

        peeq_sum = [0.0] * n_cells
        peeq_cnt = [0] * n_cells
        if "PEEQ" in frame.fieldOutputs:
            for val in frame.fieldOutputs["PEEQ"].values:
                inst_obj = getattr(val, "instance", None)
                inst_name = inst_obj.name if inst_obj is not None else ""
                e_lbl = int(getattr(val, "elementLabel", -1))
                c_idx = elem_map.get((inst_name, e_lbl))
                if c_idx is None:
                    c_idx = elem_label_only.get(e_lbl)
                if c_idx is None:
                    continue
                d = val.data
                p_val = float(d[0]) if hasattr(d, "__len__") else float(d)
                peeq_sum[c_idx] += p_val
                peeq_cnt[c_idx] += 1

        cell_peeq = [
            peeq_sum[i] / peeq_cnt[i] if peeq_cnt[i] > 0 else 0.0
            for i in range(n_cells)
        ]

        point_data = {{
            "U_mm": u_vec,
            "U_mag_mm": u_mag,
            "Mises_MPa": point_mises,
        }}
        cell_data = {{
            "Mises_MPa": cell_mises,
            "PEEQ": cell_peeq,
        }}
        _write_vtu(VTU_PATH, points, cells, cell_types, point_data, cell_data)

        job_data = getattr(odb, "jobData", None)
        job_name = str(getattr(job_data, "name", "") or "")
        if not job_name:
            job_name = os.path.splitext(os.path.basename(ODB_PATH))[0]

        max_mises = max(cell_mises) if cell_mises else 0.0
        max_peeq = max(cell_peeq) if cell_peeq else 0.0
        max_disp = max(u_mag) if u_mag else 0.0
        converged = len(frames) > 0 and n_cells > 0
        fy = float(YIELD_STRESS_MPA)

        summary = {{
            "job_name": job_name,
            "step_name": step_name,
            "frame_index": frame_index,
            "converged": converged,
            "node_count": n_pts,
            "element_count": n_cells,
            "max_mises_mpa": max_mises,
            "max_peeq": max_peeq,
            "max_disp_mm": max_disp,
            "yield_stress_mpa": fy,
            "stress_utilization": max_mises / max(fy, 1e-6),
            "element_types": element_types,
        }}

        sum_dir = os.path.dirname(os.path.abspath(SUMMARY_PATH))
        if sum_dir and not os.path.exists(sum_dir):
            os.makedirs(sum_dir, exist_ok=True)
        with open(SUMMARY_PATH, "w", encoding="utf-8") as fh:
            json.dump(summary, fh, indent=2)
    finally:
        odb.close()


if __name__ == "__main__":
    main()
'''


def load_abaqus_result_summary(path: str | Path) -> AbaqusResultSummary:
    """Load and validate an ``AbaqusResultSummary`` JSON file."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return AbaqusResultSummary.model_validate(data)


__all__ = [
    "AbaqusResultSummary",
    "generate_odb_export_script",
    "load_abaqus_result_summary",
    "write_ascii_vtu",
]
