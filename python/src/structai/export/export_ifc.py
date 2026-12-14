"""Pure-Python ISO 10303-21 IFC4 STEP exporter for StructAI-Hub USM models.

Exports parametric structural BIM elements (``IfcColumn``, ``IfcBeam``, ``IfcMember``,
``IfcSlab``, ``IfcWall``) with zero external IFC dependencies so it works natively on
Python 3.11-3.15 and opens directly in Revit, Tekla, ArchiCAD, BlenderBIM/Bonsai,
and BIMvision.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from structai.export.ifc_geometry import (
    build_area_geometry,
    build_member_geometry,
    vec_norm,
    vec_sub,
)
from structai.usm import (
    Material,
    Node,
    Section,
    UsmModel,
)
from structai.viewer.diagrams import (
    compute_member_utilization,
    compute_rc_member_rebar_cm2,
    is_steel_member,
)
from structai.viewer.state import (
    GOVERNING_CASE_KEY,
    extract_story_elevations,
    infer_area_story,
    infer_member_story,
)

_IFC_GUID_ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz_$"


def _new_ifc_guid() -> str:
    """Generate a valid 22-character compressed IFC GlobalId (buildingSMART base64)."""
    num = uuid.uuid4().int
    chars = [_IFC_GUID_ALPHABET[(num >> (6 * i)) & 63] for i in range(21, -1, -1)]
    return "".join(chars)


def _ifc_str(text: str) -> str:
    """Encode ``text`` as a pure-ASCII ISO 10303-21 STEP string literal.

    Escapes ``\\`` and ``'`` and encodes non-ASCII code points (such as CJK
    project or story names) using standard STEP ``\\X2\\XXXX\\X0\\`` (UCS-2) or
    ``\\X4\\XXXXXXXX\\X0\\`` (UCS-4) hexadecimal notation.
    """
    out: list[str] = ["'"]
    bmp_hex: list[str] = []

    def _flush_bmp() -> None:
        if bmp_hex:
            out.append("\\X2\\")
            out.extend(bmp_hex)
            out.append("\\X0\\")
            bmp_hex.clear()

    for ch in str(text):
        code = ord(ch)
        if ch in ("\r", "\n", "\t"):
            _flush_bmp()
            out.append(" ")
        elif 0x20 <= code <= 0x7E:
            _flush_bmp()
            if ch == "\\":
                out.append("\\\\")
            elif ch == "'":
                out.append("''")
            else:
                out.append(ch)
        elif code <= 0xFFFF:
            bmp_hex.append(f"{code:04X}")
        else:
            _flush_bmp()
            out.append(f"\\X4\\{code:08X}\\X0\\")

    _flush_bmp()
    out.append("'")
    return "".join(out)


def _ifc_real(val: float) -> str:
    """Format a floating-point number as a valid STEP REAL token (always contains '.')."""
    v = 0.0 if abs(val) < 1.0e-12 else float(val)
    if v != 0.0 and abs(v) < 1.0e-5:
        return f"{v:.6E}"
    text = f"{v:.6f}".rstrip("0")
    if text.endswith("."):
        text += "0"
    return text


class _StepWriter:
    """Sequential ISO 10303-21 STEP entity builder with strict `#id` tracking."""

    encode_str = staticmethod(_ifc_str)
    format_real = staticmethod(_ifc_real)

    def __init__(self) -> None:
        self._next_id = 1
        self._lines: list[str] = []

    @property
    def entity_count(self) -> int:
        return len(self._lines)

    def add(self, entity_type: str, *args: str) -> int:
        eid = self._next_id
        self._next_id += 1
        self._lines.append(f"#{eid}={entity_type.upper()}({','.join(args)});")
        return eid

    @staticmethod
    def ref(eid: int) -> str:
        return f"#{eid}"

    @staticmethod
    def ref_list(eids: Sequence[int]) -> str:
        return "(" + ",".join(f"#{e}" for e in eids) + ")"

    def point3d(self, x: float, y: float, z: float) -> int:
        return self.add(
            "IFCCARTESIANPOINT",
            f"({_ifc_real(x)},{_ifc_real(y)},{_ifc_real(z)})",
        )

    def point2d(self, x: float, y: float) -> int:
        return self.add(
            "IFCCARTESIANPOINT",
            f"({_ifc_real(x)},{_ifc_real(y)})",
        )

    def direction3d(self, dx: float, dy: float, dz: float) -> int:
        return self.add(
            "IFCDIRECTION",
            f"({_ifc_real(dx)},{_ifc_real(dy)},{_ifc_real(dz)})",
        )

    def axis2placement3d(
        self,
        location_id: int,
        axis_id: int | None = None,
        ref_dir_id: int | None = None,
    ) -> int:
        return self.add(
            "IFCAXIS2PLACEMENT3D",
            self.ref(location_id),
            self.ref(axis_id) if axis_id is not None else "$",
            self.ref(ref_dir_id) if ref_dir_id is not None else "$",
        )

    def local_placement(
        self,
        placement_rel_to: int | None,
        relative_placement: int,
    ) -> int:
        return self.add(
            "IFCLOCALPLACEMENT",
            self.ref(placement_rel_to) if placement_rel_to is not None else "$",
            self.ref(relative_placement),
        )

    def render(self, file_name: str) -> str:
        timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
        header = [
            "ISO-10303-21;",
            "HEADER;",
            "FILE_DESCRIPTION(('ViewDefinition [ReferenceView_V1.2]'),'2;1');",
            (
                f"FILE_NAME({_ifc_str(file_name)},'{timestamp}',"
                "('StructAI-Hub'),('StructAI-Hub'),"
                "'StructAI-Hub IFC4 Exporter','StructAI-Hub','');"
            ),
            "FILE_SCHEMA(('IFC4'));",
            "ENDSEC;",
            "DATA;",
        ]
        footer = [
            "ENDSEC;",
            "END-ISO-10303-21;",
            "",
        ]
        return "\n".join(header + self._lines + footer)


def _pick_storey_name(
    inferred: str,
    ref_z: float,
    story_elevations: list[tuple[str, float]],
    known_storeys: set[str],
) -> str:
    """Resolve an element's target storey name, falling back to nearest elevation."""
    if inferred and inferred in known_storeys:
        return inferred
    best_name = story_elevations[0][0]
    best_dist = abs(ref_z - story_elevations[0][1])
    for name, elev in story_elevations[1:]:
        dist = abs(ref_z - elev)
        if dist < best_dist:
            best_dist = dist
            best_name = name
    return best_name


def _attach_pset_structai(
    writer: _StepWriter,
    owner_history_id: int,
    element_id: int,
    properties: Sequence[tuple[str, str]],
) -> None:
    """Emit ``Pset_StructAI`` (`IfcPropertySet` + `IfcRelDefinesByProperties`) for ``element_id``."""
    prop_ids: list[int] = []
    for prop_name, typed_value in properties:
        pid = writer.add(
            "IFCPROPERTYSINGLEVALUE",
            _ifc_str(prop_name),
            "$",
            typed_value,
            "$",
        )
        prop_ids.append(pid)

    pset_id = writer.add(
        "IFCPROPERTYSET",
        _ifc_str(_new_ifc_guid()),
        writer.ref(owner_history_id),
        _ifc_str("Pset_StructAI"),
        "$",
        writer.ref_list(prop_ids),
    )
    writer.add(
        "IFCRELDEFINESBYPROPERTIES",
        _ifc_str(_new_ifc_guid()),
        writer.ref(owner_history_id),
        "$",
        "$",
        writer.ref_list([element_id]),
        writer.ref(pset_id),
    )


def export_usm_to_ifc(
    model: UsmModel,
    output_path: str | Path,
    *,
    case_name: str = GOVERNING_CASE_KEY,
) -> dict[str, Any]:
    """Export a StructAI-Hub ``UsmModel`` to a standards-compliant IFC4 STEP file.

    Returns a summary dictionary with path, file size, spatial/element counts,
    and total STEP entity count.
    """
    out_path = Path(output_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    writer = _StepWriter()

    # 1. OwnerHistory
    person_id = writer.add("IFCPERSON", "$", "$", "'StructAI'", "$", "$", "$", "$", "$")
    org_id = writer.add("IFCORGANIZATION", "$", "'StructAI-Hub'", "$", "$", "$")
    person_org_id = writer.add(
        "IFCPERSONANDORGANIZATION",
        writer.ref(person_id),
        writer.ref(org_id),
        "$",
    )
    app_id = writer.add(
        "IFCAPPLICATION",
        writer.ref(org_id),
        "'1.0'",
        "'StructAI-Hub'",
        "'StructAI'",
    )
    owner_history_id = writer.add(
        "IFCOWNERHISTORY",
        writer.ref(person_org_id),
        writer.ref(app_id),
        "$",
        ".NOCHANGE.",
        "$",
        "$",
        "$",
        str(int(time.time())),
    )

    # 2. SI Units
    u_len = writer.add("IFCSIUNIT", "*", ".LENGTHUNIT.", "$", ".METRE.")
    u_area = writer.add("IFCSIUNIT", "*", ".AREAUNIT.", "$", ".SQUARE_METRE.")
    u_vol = writer.add("IFCSIUNIT", "*", ".VOLUMEUNIT.", "$", ".CUBIC_METRE.")
    u_ang = writer.add("IFCSIUNIT", "*", ".PLANEANGLEUNIT.", "$", ".RADIAN.")
    u_mass = writer.add("IFCSIUNIT", "*", ".MASSUNIT.", ".KILO.", ".GRAM.")
    unit_assign_id = writer.add(
        "IFCUNITASSIGNMENT",
        writer.ref_list([u_len, u_area, u_vol, u_ang, u_mass]),
    )

    # 3. Shared origin, unit directions, and geometric representation contexts
    origin_id = writer.point3d(0.0, 0.0, 0.0)
    dir_pos_z_id = writer.direction3d(0.0, 0.0, 1.0)
    dir_neg_z_id = writer.direction3d(0.0, 0.0, -1.0)
    dir_pos_x_id = writer.direction3d(1.0, 0.0, 0.0)
    world_ax2p_id = writer.axis2placement3d(origin_id, dir_pos_z_id, dir_pos_x_id)

    geom_ctx_id = writer.add(
        "IFCGEOMETRICREPRESENTATIONCONTEXT",
        "$",
        "'Model'",
        "3",
        "1.0E-5",
        writer.ref(world_ax2p_id),
        "$",
    )
    body_subctx_id = writer.add(
        "IFCGEOMETRICREPRESENTATIONSUBCONTEXT",
        "'Body'",
        "'Model'",
        "*",
        "*",
        "*",
        "*",
        writer.ref(geom_ctx_id),
        "$",
        ".MODEL_VIEW.",
        "$",
    )

    # 4. Spatial Hierarchy: IfcProject -> IfcSite -> IfcBuilding -> IfcBuildingStorey
    project_name = (model.meta.project or "StructAI Model").strip() or "StructAI Model"
    project_id = writer.add(
        "IFCPROJECT",
        _ifc_str(_new_ifc_guid()),
        writer.ref(owner_history_id),
        _ifc_str(project_name),
        _ifc_str(f"Exported from StructAI-Hub ({model.meta.source})"),
        "$",
        "$",
        "$",
        writer.ref_list([geom_ctx_id]),
        writer.ref(unit_assign_id),
    )

    site_lp_id = writer.local_placement(None, world_ax2p_id)
    site_id = writer.add(
        "IFCSITE",
        _ifc_str(_new_ifc_guid()),
        writer.ref(owner_history_id),
        _ifc_str("Site"),
        "$",
        "$",
        writer.ref(site_lp_id),
        "$",
        "$",
        ".ELEMENT.",
        "$",
        "$",
        "$",
        "$",
        "$",
    )

    bldg_lp_id = writer.local_placement(site_lp_id, world_ax2p_id)
    bldg_id = writer.add(
        "IFCBUILDING",
        _ifc_str(_new_ifc_guid()),
        writer.ref(owner_history_id),
        _ifc_str(project_name),
        "$",
        "$",
        writer.ref(bldg_lp_id),
        "$",
        "$",
        ".ELEMENT.",
        "$",
        "$",
        "$",
    )

    story_elevations = extract_story_elevations(model)
    if not story_elevations:
        base_z = min((float(n.xyz[2]) for n in model.nodes), default=0.0)
        story_elevations = [("Base", base_z)]

    storey_ids: dict[str, int] = {}
    storey_lps: dict[str, int] = {}
    storey_elev_map: dict[str, float] = {}
    storey_elements: dict[str, list[int]] = {}
    ordered_storey_eids: list[int] = []

    for story_name, elev in story_elevations:
        st_pt = writer.point3d(0.0, 0.0, elev)
        st_ax2p = writer.axis2placement3d(st_pt, dir_pos_z_id, dir_pos_x_id)
        st_lp = writer.local_placement(bldg_lp_id, st_ax2p)
        st_eid = writer.add(
            "IFCBUILDINGSTOREY",
            _ifc_str(_new_ifc_guid()),
            writer.ref(owner_history_id),
            _ifc_str(story_name),
            "$",
            "$",
            writer.ref(st_lp),
            "$",
            "$",
            ".ELEMENT.",
            _ifc_real(elev),
        )
        storey_ids[story_name] = st_eid
        storey_lps[story_name] = st_lp
        storey_elev_map[story_name] = elev
        storey_elements[story_name] = []
        ordered_storey_eids.append(st_eid)

    writer.add(
        "IFCRELAGGREGATES",
        _ifc_str(_new_ifc_guid()),
        writer.ref(owner_history_id),
        "$",
        "$",
        writer.ref(project_id),
        writer.ref_list([site_id]),
    )
    writer.add(
        "IFCRELAGGREGATES",
        _ifc_str(_new_ifc_guid()),
        writer.ref(owner_history_id),
        "$",
        "$",
        writer.ref(site_id),
        writer.ref_list([bldg_id]),
    )
    writer.add(
        "IFCRELAGGREGATES",
        _ifc_str(_new_ifc_guid()),
        writer.ref(owner_history_id),
        "$",
        "$",
        writer.ref(bldg_id),
        writer.ref_list(ordered_storey_eids),
    )

    # 5. Lookup maps & element accumulators
    node_map: dict[str, Node] = {n.id: n for n in model.nodes}
    section_map: dict[str, Section] = {s.id: s for s in model.sections}
    material_map: dict[str, Material] = {m.id: m for m in model.materials}
    known_storeys = set(storey_ids.keys())

    profile_cache: dict[str, tuple[int, float, float, str]] = {}
    material_elements: dict[str, list[int]] = {}

    column_count = 0
    beam_count = 0
    member_count = 0
    slab_count = 0
    wall_count = 0

    # 6. Frame Members -> IfcColumn / IfcBeam / IfcMember
    for member in model.members:
        ni = node_map.get(member.i_node)
        nj = node_map.get(member.j_node)
        if ni is None or nj is None:
            continue

        p_i = (float(ni.xyz[0]), float(ni.xyz[1]), float(ni.xyz[2]))
        p_j = (float(nj.xyz[0]), float(nj.xyz[1]), float(nj.xyz[2]))
        length = vec_norm(vec_sub(p_j, p_i))
        if length < 1.0e-6:
            continue

        inferred_story = infer_member_story(member, node_map, story_elevations)
        target_story = _pick_storey_name(
            inferred_story,
            max(p_i[2], p_j[2]),
            story_elevations,
            known_storeys,
        )
        elem_lp_id, prod_shape_id, mat_id = build_member_geometry(
            writer,
            member,
            p_i,
            p_j,
            length,
            section_map,
            profile_cache,
            storey_lps[target_story],
            storey_elev_map[target_story],
            body_subctx_id,
            world_ax2p_id,
            dir_pos_z_id,
        )

        role = (member.role or "other").strip().lower()
        if role == "column":
            entity_type = "IFCCOLUMN"
            predef = ".COLUMN."
            column_count += 1
        elif role == "beam":
            entity_type = "IFCBEAM"
            predef = ".BEAM."
            beam_count += 1
        elif role == "brace":
            entity_type = "IFCMEMBER"
            predef = ".BRACE."
            member_count += 1
        else:
            entity_type = "IFCMEMBER"
            predef = ".MEMBER."
            member_count += 1

        elem_id = writer.add(
            entity_type,
            _ifc_str(_new_ifc_guid()),
            writer.ref(owner_history_id),
            _ifc_str(member.id),
            "$",
            _ifc_str(member.section_id),
            writer.ref(elem_lp_id),
            writer.ref(prod_shape_id),
            _ifc_str(member.id),
            predef,
        )

        storey_elements[target_story].append(elem_id)
        if mat_id:
            material_elements.setdefault(mat_id, []).append(elem_id)

        pset_props: list[tuple[str, str]] = [
            ("StructAI_ID", f"IFCLABEL({_ifc_str(member.id)})"),
            ("SectionID", f"IFCLABEL({_ifc_str(member.section_id)})"),
            ("Role", f"IFCLABEL({_ifc_str(member.role)})"),
            ("MaterialID", f"IFCLABEL({_ifc_str(mat_id)})"),
        ]
        if model.results is not None:
            if is_steel_member(member, section_map, material_map):
                dc = compute_member_utilization(
                    model,
                    member,
                    case_name,
                    section_map=section_map,
                    material_map=material_map,
                )
                pset_props.append(("Steel_DC_Ratio", f"IFCREAL({_ifc_real(round(dc, 4))})"))
            else:
                rc_info = compute_rc_member_rebar_cm2(
                    model,
                    member,
                    case_name,
                    section_map=section_map,
                    material_map=material_map,
                )
                if rc_info is not None:
                    rc_label = str(rc_info.get("label", ""))
                    pset_props.append(("RC_Rebar", f"IFCLABEL({_ifc_str(rc_label)})"))

        _attach_pset_structai(writer, owner_history_id, elem_id, pset_props)

    # 7. Area Elements -> IfcSlab / IfcWall
    for area in model.areas:
        if len(area.node_ids) < 3 or any(nid not in node_map for nid in area.node_ids):
            continue
        pts = [
            (
                float(node_map[nid].xyz[0]),
                float(node_map[nid].xyz[1]),
                float(node_map[nid].xyz[2]),
            )
            for nid in area.node_ids
        ]

        inferred_story = infer_area_story(area, node_map, story_elevations)
        target_story = _pick_storey_name(
            inferred_story,
            max(p[2] for p in pts),
            story_elevations,
            known_storeys,
        )
        geom = build_area_geometry(
            writer,
            area,
            pts,
            storey_lps[target_story],
            storey_elev_map[target_story],
            body_subctx_id,
            world_ax2p_id,
            dir_pos_z_id,
            dir_neg_z_id,
        )
        if geom is None:
            continue
        elem_lp_id, prod_shape_id = geom

        atype = (area.type or "slab").strip().lower()
        sec_label = area.section_id or f"{atype.upper()}_{int(round(area.thickness * 1000.0))}"
        if atype == "wall":
            entity_type = "IFCWALL"
            predef = ".STANDARD."
            wall_count += 1
        else:
            entity_type = "IFCSLAB"
            predef = ".FLOOR."
            slab_count += 1

        elem_id = writer.add(
            entity_type,
            _ifc_str(_new_ifc_guid()),
            writer.ref(owner_history_id),
            _ifc_str(area.id),
            "$",
            _ifc_str(sec_label),
            writer.ref(elem_lp_id),
            writer.ref(prod_shape_id),
            _ifc_str(area.id),
            predef,
        )

        storey_elements[target_story].append(elem_id)
        if area.material_id:
            material_elements.setdefault(area.material_id, []).append(elem_id)

        pset_props = [
            ("StructAI_ID", f"IFCLABEL({_ifc_str(area.id)})"),
            ("SectionID", f"IFCLABEL({_ifc_str(sec_label)})"),
            ("Role", f"IFCLABEL({_ifc_str(area.type)})"),
            ("MaterialID", f"IFCLABEL({_ifc_str(area.material_id)})"),
        ]
        _attach_pset_structai(writer, owner_history_id, elem_id, pset_props)

    # 8. Spatial containment per storey (IFC4 requires non-empty RelatedElements)
    for story_name, _ in story_elevations:
        elems = storey_elements[story_name]
        if not elems:
            continue
        writer.add(
            "IFCRELCONTAINEDINSPATIALSTRUCTURE",
            _ifc_str(_new_ifc_guid()),
            writer.ref(owner_history_id),
            "$",
            "$",
            writer.ref_list(elems),
            writer.ref(storey_ids[story_name]),
        )

    # 9. Materials grouped by material_id (one IfcRelAssociatesMaterial per material)
    for mat_id, elem_ids in material_elements.items():
        if not elem_ids:
            continue
        mat = material_map.get(mat_id)
        mat_name = mat.id if mat is not None else mat_id
        mat_desc = (
            _ifc_str(mat.grade) if (mat is not None and mat.grade and mat.grade != mat.id) else "$"
        )
        mat_cat = _ifc_str(mat.type) if mat is not None else "$"
        ifc_mat_id = writer.add("IFCMATERIAL", _ifc_str(mat_name), mat_desc, mat_cat)
        writer.add(
            "IFCRELASSOCIATESMATERIAL",
            _ifc_str(_new_ifc_guid()),
            writer.ref(owner_history_id),
            "$",
            "$",
            writer.ref_list(elem_ids),
            writer.ref(ifc_mat_id),
        )

    step_text = writer.render(out_path.name)
    out_path.write_text(step_text, encoding="ascii", newline="\n")

    return {
        "path": str(out_path),
        "file_size_bytes": out_path.stat().st_size,
        "storey_count": len(story_elevations),
        "column_count": column_count,
        "beam_count": beam_count,
        "member_count": member_count,
        "slab_count": slab_count,
        "wall_count": wall_count,
        "entity_count": writer.entity_count,
    }


__all__ = ["export_usm_to_ifc"]
