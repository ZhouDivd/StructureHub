"""Validation of USM models against JSON Schema and structural consistency rules."""

from __future__ import annotations

import json
import math
from pathlib import Path

import jsonschema

from structai.usm.schema import UsmModel

DEFAULT_SCHEMA_PATH = Path(__file__).resolve().parents[4] / "schemas" / "usm.schema.json"


def _check_unique_ids(items: list, label: str, errors: list[str]) -> set[str]:
    seen: set[str] = set()
    for item in items:
        item_id = item.id
        if item_id in seen:
            errors.append(f"Duplicate {label} id: {item_id}")
        seen.add(item_id)
    return seen


def validate_usm(model: UsmModel, schema_path: Path | None = None) -> list[str]:
    """Return a list of validation error messages (empty list means valid)."""
    errors: list[str] = []

    target_schema = schema_path or DEFAULT_SCHEMA_PATH
    if target_schema.exists():
        schema_data = json.loads(target_schema.read_text(encoding="utf-8"))
        instance = model.model_dump(mode="json")
        validator = jsonschema.Draft202012Validator(schema_data)
        for err in validator.iter_errors(instance):
            errors.append(f"Schema error at {list(err.path)}: {err.message}")

    mat_ids = _check_unique_ids(model.materials, "material", errors)
    sec_ids = _check_unique_ids(model.sections, "section", errors)
    node_ids = _check_unique_ids(model.nodes, "node", errors)
    member_ids = _check_unique_ids(model.members, "member", errors)
    area_ids = _check_unique_ids(model.areas, "area", errors)
    pat_ids = _check_unique_ids(model.load_patterns, "load_pattern", errors)
    _check_unique_ids(model.combinations, "combination", errors)

    node_map = {n.id: n.xyz for n in model.nodes}

    for sec in model.sections:
        if sec.material_id not in mat_ids:
            errors.append(f"Section {sec.id} references unknown material {sec.material_id}")

    for m in model.members:
        if m.i_node not in node_ids:
            errors.append(f"Member {m.id} references unknown i_node {m.i_node}")
        if m.j_node not in node_ids:
            errors.append(f"Member {m.id} references unknown j_node {m.j_node}")
        if m.section_id not in sec_ids:
            errors.append(f"Member {m.id} references unknown section {m.section_id}")
        if m.i_node in node_map and m.j_node in node_map:
            p1, p2 = node_map[m.i_node], node_map[m.j_node]
            length = math.dist(p1, p2)
            if length < 1.0e-6:
                errors.append(f"Member {m.id} has zero length ({length:.2e} m)")

        e1 = m.local_axes.e1
        e2 = m.local_axes.e2
        e3 = m.local_axes.e3
        for axis_name, vec in (("e1", e1), ("e2", e2), ("e3", e3)):
            norm = math.sqrt(vec[0] ** 2 + vec[1] ** 2 + vec[2] ** 2)
            if abs(norm - 1.0) > 1.0e-4:
                errors.append(f"Member {m.id} local_axes.{axis_name} is not unit length ({norm})")
        cross = (
            e1[1] * e2[2] - e1[2] * e2[1],
            e1[2] * e2[0] - e1[0] * e2[2],
            e1[0] * e2[1] - e1[1] * e2[0],
        )
        dot_c = cross[0] * e3[0] + cross[1] * e3[1] + cross[2] * e3[2]
        if abs(dot_c - 1.0) > 1.0e-4:
            errors.append(
                f"Member {m.id} local_axes are not orthonormal right-handed "
                f"(e1 x e2 . e3 = {dot_c})"
            )

    for area in model.areas:
        if area.material_id not in mat_ids:
            errors.append(f"Area {area.id} references unknown material {area.material_id}")
        for nid in area.node_ids:
            if nid not in node_ids:
                errors.append(f"Area {area.id} references unknown node {nid}")

    for pl in model.loads.point:
        if pl.node_id not in node_ids:
            errors.append(f"PointLoad references unknown node {pl.node_id}")
        if pl.pattern not in pat_ids:
            errors.append(f"PointLoad references unknown pattern {pl.pattern}")

    for ll in model.loads.line:
        if ll.member_id not in member_ids:
            errors.append(f"LineLoad references unknown member {ll.member_id}")
        if ll.pattern not in pat_ids:
            errors.append(f"LineLoad references unknown pattern {ll.pattern}")

    for sl in model.loads.slab_line:
        if sl.area_id not in area_ids:
            errors.append(f"SlabLineLoad references unknown area {sl.area_id}")
        if sl.pattern not in pat_ids:
            errors.append(f"SlabLineLoad references unknown pattern {sl.pattern}")
        if math.hypot(sl.p2[0] - sl.p1[0], sl.p2[1] - sl.p1[1]) <= 1e-4:
            errors.append(f"SlabLineLoad on {sl.area_id} has near-zero length")

    for al in model.loads.area:
        if al.area_id not in area_ids:
            errors.append(f"AreaLoad references unknown area {al.area_id}")
        if al.pattern not in pat_ids:
            errors.append(f"AreaLoad references unknown pattern {al.pattern}")

    for tl in model.loads.temperature:
        if tl.target_type == "member" and tl.target_id not in member_ids:
            errors.append(f"TemperatureLoad references unknown member {tl.target_id}")
        elif tl.target_type == "area" and tl.target_id not in area_ids:
            errors.append(f"TemperatureLoad references unknown area {tl.target_id}")
        if tl.pattern not in pat_ids:
            errors.append(f"TemperatureLoad references unknown pattern {tl.pattern}")

    for comb in model.combinations:
        for pat in comb.factors:
            if pat not in pat_ids:
                errors.append(f"Combination {comb.id} references unknown pattern {pat}")

    return errors


def assert_valid_usm(model: UsmModel, schema_path: Path | None = None) -> None:
    """Raise ValueError if USM validation yields any errors."""
    errs = validate_usm(model, schema_path=schema_path)
    if errs:
        raise ValueError("Invalid USM model:\n- " + "\n- ".join(errs))
