"""3D USM geometry, section, restraint, and load assembly from YJK ``.ydb`` models."""

from __future__ import annotations

import contextlib
import math
from pathlib import Path

from structai.usm.axes import compute_csi_axes
from structai.usm.schema import (
    Area,
    AreaLoad,
    LoadPattern,
    Loads,
    Material,
    Member,
    Meta,
    Node,
    Section,
    StoryDef,
    UsmModel,
)
from structai.yjk.importer.loads import decode_slab_area_loads, decode_ydb_loads
from structai.yjk.importer.models import (
    _BASE_Z_TOL_M,
    _FULL_RESTRAINT,
    _MIN_LEN_M,
    _MIN_SLAB_AREA_M2,
    _MM_TO_M,
    _PINNED_END_RELEASE,
    YdbImportIndex,
    YdbImportReport,
    _as_float,
    _as_int,
    _dedupe_consecutive_pts,
    _ensure_material,
    _is_yjk_inherit_sentinel,
    _NaturalFloor,
    _parse_csv_floats,
    _polygon_area_xy,
    _unique_id,
    _YdbJoint,
)
from structai.yjk.importer.tables import _read_ydb_tables, _YdbTablesData
from structai.yjk.sqlite_utils import open_ydb_readonly


class _YdbGeometryBuilder:
    """Stateful builder translating parsed YDB tables into USM entities."""

    def __init__(self, data: _YdbTablesData, report: YdbImportReport) -> None:
        self.data = data
        self.report = report
        self.index = YdbImportIndex()

        c35_mat = Material(
            id="C35",
            grade="C35",
            type="concrete",
            e=3.15e7,
            nu=0.2,
            density=25.0,
            fc=16.7,
        )
        q355_mat = Material(
            id="Q355",
            grade="Q355",
            type="steel",
            e=2.06e8,
            nu=0.3,
            density=78.5,
            fy=355000.0,
        )
        self.materials: list[Material] = [c35_mat, q355_mat]
        self.material_map: dict[str, Material] = {m.id: m for m in self.materials}

        self.sections: list[Section] = data.sections
        self.used_section_ids: set[str] = data.used_section_ids
        self.section_by_key: dict[tuple[str, int], Section] = data.section_by_key
        self.resolved_section_cache: dict[tuple[str, str], Section] = {}
        self.slab_section_by_key: dict[tuple[int, str], str] = {}
        self.fallback_section: Section | None = None

        self.nodes: list[Node] = []
        self.node_by_key: dict[tuple[int, int, int], str] = {}
        self.node_map: dict[str, Node] = {}
        self.vertical_bot_node_ids: set[str] = set()
        self.vertical_top_node_ids: set[str] = set()
        self.explicit_support_node_ids: set[str] = set()
        self.floor_vertical_jt_ids: set[tuple[int, int]] = set()
        self.beam_support_candidates: list[tuple[int, int, str]] = []

        self.members: list[Member] = []
        self.member_lengths: dict[str, float] = {}
        self.used_member_ids: set[str] = set()
        self.areas: list[Area] = []
        self.used_area_ids: set[str] = set()
        self.area_loads: list[AreaLoad] = []

    def get_fallback_section(self) -> Section:
        if self.fallback_section is None:
            sec_id = _unique_id("SEC_400x600", self.used_section_ids)
            self.fallback_section = Section(
                id=sec_id,
                shape="rect",
                dims={"b": 0.4, "h": 0.6},
                material_id="C35",
            )
            self.sections.append(self.fallback_section)
        return self.fallback_section

    def get_or_create_node(self, x_m: float, y_m: float, z_m: float) -> str:
        key = (
            int(round(x_m * 1000.0)),
            int(round(y_m * 1000.0)),
            int(round(z_m * 1000.0)),
        )
        existing = self.node_by_key.get(key)
        if existing is not None:
            return existing
        nid = f"N{len(self.nodes) + 1}"
        node = Node(
            id=nid,
            xyz=(round(x_m, 6), round(y_m, 6), round(z_m, 6)),
        )
        self.nodes.append(node)
        self.node_by_key[key] = nid
        self.node_map[nid] = node
        return nid

    def resolve_member_section(
        self,
        base_sec: Section,
        seg_id: int,
        flr_conc_grade: str | None,
    ) -> Section:
        is_steel = base_sec.material_id == "Q355" or base_sec.shape in (
            "i_section",
            "box",
            "pipe",
        )
        if is_steel:
            desired_grade = self.data.gangh_by_seg.get(seg_id) or base_sec.material_id
            mat_type = "steel"
        else:
            desired_grade = (
                self.data.hntdj_by_seg.get(seg_id)
                or flr_conc_grade
                or base_sec.material_id
            )
            mat_type = "concrete"
        if desired_grade == base_sec.material_id:
            return base_sec
        cache_key = (base_sec.id, desired_grade)
        cached = self.resolved_section_cache.get(cache_key)
        if cached is not None:
            return cached
        _ensure_material(desired_grade, mat_type, self.materials, self.material_map)
        new_id = _unique_id(f"{base_sec.id}_{desired_grade}", self.used_section_ids)
        cloned = base_sec.model_copy(
            update={"id": new_id, "material_id": desired_grade}
        )
        self.sections.append(cloned)
        self.resolved_section_cache[cache_key] = cloned
        return cloned

    def _resolve_two_joint_span(
        self,
        flr: _NaturalFloor,
        jt1: _YdbJoint | None,
        jt2: _YdbJoint | None,
        hdiff1: float,
        hdiff2: float,
    ) -> tuple[
        tuple[float, float, float],
        tuple[float, float, float],
        float,
        str,
        str,
    ] | None:
        if jt1 is None or jt2 is None:
            return None
        p1 = (
            jt1.x_mm * _MM_TO_M,
            jt1.y_mm * _MM_TO_M,
            flr.top_m + (jt1.hdiff_mm + hdiff1) * _MM_TO_M,
        )
        p2 = (
            jt2.x_mm * _MM_TO_M,
            jt2.y_mm * _MM_TO_M,
            flr.top_m + (jt2.hdiff_mm + hdiff2) * _MM_TO_M,
        )
        length = math.dist(p1, p2)
        if length < _MIN_LEN_M:
            return None
        n1 = self.get_or_create_node(*p1)
        n2 = self.get_or_create_node(*p2)
        for jt, nid in ((jt1, n1), (jt2, n2)):
            if jt.id in self.data.supported_jt_ids:
                self.beam_support_candidates.append((flr.no, jt.id, nid))
            self.index.node_by_stdflr_jtid.setdefault((flr.no, jt.id), nid)
            self.index.node_by_story_joint_no.setdefault((flr.no, jt.no), nid)
        return p1, p2, length, n1, n2

    def add_columns(self, flr: _NaturalFloor, flr_conc_grade: str | None) -> None:
        for seq, row in enumerate(
            self.data.col_segs_by_std.get(flr.std_flr_id, []), start=1
        ):
            seg_id = _as_int(row.get("id"))
            seg_no = _as_int(row.get("no_"), seq) or seq
            jt = self.data.joints.get(_as_int(row.get("jtid")))
            if jt is None:
                continue
            x_m = jt.x_mm * _MM_TO_M
            y_m = jt.y_mm * _MM_TO_M
            z_bot = flr.bot_m + _as_float(row.get("hdiffb")) * _MM_TO_M
            z_top = flr.top_m + jt.hdiff_mm * _MM_TO_M
            p_bot = (x_m, y_m, z_bot)
            p_top = (x_m, y_m, z_top)
            length = math.dist(p_bot, p_top)
            if length < _MIN_LEN_M:
                continue
            n_bot = self.get_or_create_node(*p_bot)
            n_top = self.get_or_create_node(*p_top)
            self.vertical_bot_node_ids.add(n_bot)
            self.vertical_top_node_ids.add(n_top)
            self.floor_vertical_jt_ids.add((flr.no, jt.id))
            if jt.id in self.data.supported_jt_ids:
                self.explicit_support_node_ids.add(n_bot)
            base_sec = (
                self.section_by_key.get(("col", _as_int(row.get("sectid"))))
                or self.get_fallback_section()
            )
            sec = self.resolve_member_section(base_sec, seg_id, flr_conc_grade)
            beta = _as_float(row.get("rotation"))
            mid = _unique_id(f"C_F{flr.no}_{seg_no}", self.used_member_ids)
            self.members.append(
                Member(
                    id=mid,
                    i_node=n_bot,
                    j_node=n_top,
                    section_id=sec.id,
                    role="column",
                    local_axes=compute_csi_axes(p_bot, p_top, beta),
                    beta=beta,
                    group=flr.name,
                )
            )
            self.member_lengths[mid] = length
            self.report.column_count += 1
            self.index.member_by_story_kind_no[(flr.no, "column", seg_no)] = mid
            self.index.member_by_stdflr_segid[(flr.no, seg_id)] = mid
            self.index.node_by_stdflr_jtid[(flr.no, jt.id)] = n_top
            self.index.node_by_story_joint_no[(flr.no, jt.no)] = n_top

    def add_beams(self, flr: _NaturalFloor, flr_conc_grade: str | None) -> None:
        for seq, row in enumerate(
            self.data.beam_segs_by_std.get(flr.std_flr_id, []), start=1
        ):
            seg_id = _as_int(row.get("id"))
            seg_no = _as_int(row.get("no_"), seq) or seq
            grid = self.data.grids.get(_as_int(row.get("gridid")))
            if grid is None:
                continue
            span = self._resolve_two_joint_span(
                flr,
                self.data.joints.get(grid[0]),
                self.data.joints.get(grid[1]),
                _as_float(row.get("hdiff1")),
                _as_float(row.get("hdiff2")),
            )
            if span is None:
                continue
            p1, p2, length, n1, n2 = span
            base_sec = (
                self.section_by_key.get(("beam", _as_int(row.get("sectid"))))
                or self.get_fallback_section()
            )
            sec = self.resolve_member_section(base_sec, seg_id, flr_conc_grade)
            beta = _as_float(row.get("rotation"))
            ecc_m = _as_float(row.get("ecc")) * _MM_TO_M
            rel_i_flag, rel_j_flag = self.data.spbeam_releases.get(seg_id, (False, False))
            releases_i = _PINNED_END_RELEASE if rel_i_flag else (False,) * 6
            releases_j = _PINNED_END_RELEASE if rel_j_flag else (False,) * 6
            if rel_i_flag or rel_j_flag:
                self.report.release_count += 1

            mid = _unique_id(f"B_F{flr.no}_{seg_no}", self.used_member_ids)
            self.members.append(
                Member(
                    id=mid,
                    i_node=n1,
                    j_node=n2,
                    section_id=sec.id,
                    role="beam",
                    local_axes=compute_csi_axes(p1, p2, beta),
                    beta=beta,
                    releases_i=releases_i,
                    releases_j=releases_j,
                    cardinal_point=8,
                    offset_local=(0.0, 0.0, ecc_m),
                    group=flr.name,
                )
            )
            self.member_lengths[mid] = length
            self.report.beam_count += 1
            self.index.member_by_story_kind_no[(flr.no, "beam", seg_no)] = mid
            self.index.member_by_stdflr_segid[(flr.no, seg_id)] = mid

    def add_sub_beams(self, flr: _NaturalFloor, flr_conc_grade: str | None) -> None:
        for seq, row in enumerate(
            self.data.sub_beams_by_std.get(flr.std_flr_id, []), start=1
        ):
            seg_id = _as_int(row.get("id"))
            seg_no = _as_int(row.get("no_"), seq) or seq
            p1 = (
                _as_float(row.get("x1")) * _MM_TO_M,
                _as_float(row.get("y1")) * _MM_TO_M,
                flr.top_m + _as_float(row.get("z1")) * _MM_TO_M,
            )
            p2 = (
                _as_float(row.get("x2")) * _MM_TO_M,
                _as_float(row.get("y2")) * _MM_TO_M,
                flr.top_m + _as_float(row.get("z2")) * _MM_TO_M,
            )
            length = math.dist(p1, p2)
            if length < _MIN_LEN_M:
                continue
            n1 = self.get_or_create_node(*p1)
            n2 = self.get_or_create_node(*p2)
            base_sec = (
                self.section_by_key.get(("beam", _as_int(row.get("sectid"))))
                or self.get_fallback_section()
            )
            sec = self.resolve_member_section(base_sec, seg_id, flr_conc_grade)
            mid = _unique_id(f"SB_F{flr.no}_{seg_no}", self.used_member_ids)
            self.members.append(
                Member(
                    id=mid,
                    i_node=n1,
                    j_node=n2,
                    section_id=sec.id,
                    role="beam",
                    local_axes=compute_csi_axes(p1, p2, 0.0),
                    releases_i=_PINNED_END_RELEASE,
                    releases_j=_PINNED_END_RELEASE,
                    cardinal_point=8,
                    group=flr.name,
                )
            )
            self.member_lengths[mid] = length
            self.report.beam_count += 1
            self.index.member_by_stdflr_segid[(flr.no, seg_id)] = mid

    def add_braces(self, flr: _NaturalFloor, flr_conc_grade: str | None) -> None:
        for seq, row in enumerate(
            self.data.brace_segs_by_std.get(flr.std_flr_id, []), start=1
        ):
            seg_id = _as_int(row.get("id"))
            seg_no = _as_int(row.get("no_"), seq) or seq
            span = self._resolve_two_joint_span(
                flr,
                self.data.joints.get(_as_int(row.get("jt1id"))),
                self.data.joints.get(_as_int(row.get("jt2id"))),
                _as_float(row.get("hdiff1")),
                _as_float(row.get("hdiff2")),
            )
            if span is None:
                continue
            p1, p2, length, n1, n2 = span
            base_sec = (
                self.section_by_key.get(("brace", _as_int(row.get("sectid"))))
                or self.get_fallback_section()
            )
            sec = self.resolve_member_section(base_sec, seg_id, flr_conc_grade)
            beta = _as_float(row.get("rotation"))
            mid = _unique_id(f"BR_F{flr.no}_{seg_no}", self.used_member_ids)
            self.members.append(
                Member(
                    id=mid,
                    i_node=n1,
                    j_node=n2,
                    section_id=sec.id,
                    role="brace",
                    local_axes=compute_csi_axes(p1, p2, beta),
                    beta=beta,
                    group=flr.name,
                )
            )
            self.member_lengths[mid] = length
            self.report.brace_count += 1
            self.index.member_by_story_kind_no[(flr.no, "brace", seg_no)] = mid
            self.index.member_by_stdflr_segid[(flr.no, seg_id)] = mid

    def add_walls(self, flr: _NaturalFloor, flr_conc_grade: str | None) -> None:
        for seq, row in enumerate(
            self.data.wall_segs_by_std.get(flr.std_flr_id, []), start=1
        ):
            seg_id = _as_int(row.get("id"))
            seg_no = _as_int(row.get("no_"), seq) or seq
            grid = self.data.grids.get(_as_int(row.get("gridid")))
            if grid is None:
                continue
            jt1 = self.data.joints.get(grid[0])
            jt2 = self.data.joints.get(grid[1])
            if jt1 is None or jt2 is None:
                continue
            z_bot = flr.bot_m + _as_float(row.get("hdiffb")) * _MM_TO_M
            z_top1 = flr.top_m + (jt1.hdiff_mm + _as_float(row.get("hdiff1"))) * _MM_TO_M
            z_top2 = flr.top_m + (jt2.hdiff_mm + _as_float(row.get("hdiff2"))) * _MM_TO_M
            x1, y1 = jt1.x_mm * _MM_TO_M, jt1.y_mm * _MM_TO_M
            x2, y2 = jt2.x_mm * _MM_TO_M, jt2.y_mm * _MM_TO_M
            if math.hypot(x2 - x1, y2 - y1) < _MIN_LEN_M:
                continue
            if min(abs(z_top1 - z_bot), abs(z_top2 - z_bot)) < _MIN_LEN_M:
                continue

            nb1 = self.get_or_create_node(x1, y1, z_bot)
            nb2 = self.get_or_create_node(x2, y2, z_bot)
            nt2 = self.get_or_create_node(x2, y2, z_top2)
            nt1 = self.get_or_create_node(x1, y1, z_top1)
            self.vertical_bot_node_ids.add(nb1)
            self.vertical_bot_node_ids.add(nb2)
            self.vertical_top_node_ids.add(nt1)
            self.vertical_top_node_ids.add(nt2)
            self.floor_vertical_jt_ids.add((flr.no, jt1.id))
            self.floor_vertical_jt_ids.add((flr.no, jt2.id))
            if jt1.id in self.data.supported_jt_ids:
                self.explicit_support_node_ids.add(nb1)
            if jt2.id in self.data.supported_jt_ids:
                self.explicit_support_node_ids.add(nb2)

            base_wall_sec = self.section_by_key.get(("wall", _as_int(row.get("sectid"))))
            if base_wall_sec is None:
                wall_t_m = 0.25
                wall_sec_id = _unique_id("WALL_250", self.used_section_ids)
                base_wall_sec = Section(
                    id=wall_sec_id,
                    shape="wall",
                    dims={"thickness": wall_t_m},
                    material_id="C35",
                )
                self.sections.append(base_wall_sec)
                self.section_by_key[("wall", _as_int(row.get("sectid")))] = base_wall_sec
            wall_sec = self.resolve_member_section(base_wall_sec, seg_id, flr_conc_grade)
            wall_t_m = float(wall_sec.dims.get("thickness", 0.25))

            aid = _unique_id(f"W_F{flr.no}_{seg_no}", self.used_area_ids)
            self.areas.append(
                Area(
                    id=aid,
                    node_ids=[nb1, nb2, nt2, nt1],
                    type="wall",
                    thickness=wall_t_m,
                    material_id=wall_sec.material_id,
                    section_id=wall_sec.id,
                )
            )
            self.report.wall_count += 1

    def add_slabs(self, flr: _NaturalFloor, flr_conc_grade: str | None) -> None:
        for seq, row in enumerate(
            self.data.slabs_by_std.get(flr.std_flr_id, []), start=1
        ):
            slab_id = _as_int(row.get("id"))
            slab_no = _as_int(row.get("no_"), seq) or seq
            vx = _parse_csv_floats(row.get("vertexx"))
            vy = _parse_csv_floats(row.get("vertexy"))
            vz = _parse_csv_floats(row.get("vertexz"))
            count = min(len(vx), len(vy))
            if count < 3:
                continue
            raw_pts = [
                (
                    vx[i] * _MM_TO_M,
                    vy[i] * _MM_TO_M,
                    flr.top_m + (vz[i] if i < len(vz) else 0.0) * _MM_TO_M,
                )
                for i in range(count)
            ]
            pts = _dedupe_consecutive_pts(raw_pts)
            if len(pts) < 3 or _polygon_area_xy(pts) <= _MIN_SLAB_AREA_M2:
                continue

            node_ids: list[str] = []
            for pt in pts:
                nid = self.get_or_create_node(*pt)
                if not node_ids or node_ids[-1] != nid:
                    node_ids.append(nid)
            if len(node_ids) > 1 and node_ids[0] == node_ids[-1]:
                node_ids.pop()
            if len(node_ids) < 3:
                continue

            slab_grade = self.data.hntdj_by_seg.get(slab_id) or flr_conc_grade or "C35"
            _ensure_material(slab_grade, "concrete", self.materials, self.material_map)
            raw_thick = _as_float(row.get("thickness"), 120.0)
            if _is_yjk_inherit_sentinel(raw_thick):
                resolved_thick_mm = self.data.std_flr_slab_thick_mm.get(
                    flr.std_flr_id, 120.0
                )
            elif raw_thick > 0.0:
                resolved_thick_mm = raw_thick
            else:
                resolved_thick_mm = 120.0
            thick_m = max(0.04, resolved_thick_mm * _MM_TO_M)
            thick_mm = int(round(thick_m * 1000.0))
            slab_sec_id = self.slab_section_by_key.get((thick_mm, slab_grade))
            if slab_sec_id is None:
                base_slab_id = (
                    f"SLAB_{thick_mm}"
                    if slab_grade == "C35"
                    else f"SLAB_{thick_mm}_{slab_grade}"
                )
                slab_sec_id = _unique_id(base_slab_id, self.used_section_ids)
                self.sections.append(
                    Section(
                        id=slab_sec_id,
                        shape="slab",
                        dims={"thickness": thick_m},
                        material_id=slab_grade,
                    )
                )
                self.slab_section_by_key[(thick_mm, slab_grade)] = slab_sec_id

            aid = _unique_id(f"S_F{flr.no}_{slab_no}", self.used_area_ids)
            self.areas.append(
                Area(
                    id=aid,
                    node_ids=node_ids,
                    type="slab",
                    thickness=thick_m,
                    material_id=slab_grade,
                    section_id=slab_sec_id,
                )
            )
            self.index.area_by_stdflr_slabid[(flr.no, slab_id)] = aid
            self.report.slab_count += 1

            decode_slab_area_loads(
                aid,
                row,
                flr.std_flr_id,
                self.data.std_flr_dead_kpa,
                self.data.std_flr_live_kpa,
                self.area_loads,
            )

    def apply_restraints(self) -> None:
        for flr_no, jt_id, nid in self.beam_support_candidates:
            if (flr_no, jt_id) not in self.floor_vertical_jt_ids:
                self.explicit_support_node_ids.add(nid)
        for nid in self.explicit_support_node_ids:
            if nid in self.vertical_top_node_ids:
                continue
            node = self.node_map.get(nid)
            if node is not None:
                node.restraint = _FULL_RESTRAINT
        if self.nodes and self.vertical_bot_node_ids:
            min_z = min(n.xyz[2] for n in self.nodes)
            for nid in self.vertical_bot_node_ids:
                node = self.node_map.get(nid)
                if node is not None and abs(node.xyz[2] - min_z) <= _BASE_Z_TOL_M:
                    node.restraint = _FULL_RESTRAINT


def import_ydb_model(
    model_ydb_path: str | Path,
) -> tuple[UsmModel, YdbImportReport, YdbImportIndex]:
    """Import a YJK ``.ydb`` SQLite model into a ``(UsmModel, YdbImportReport, YdbImportIndex)`` tuple."""
    ydb_path = Path(model_ydb_path).resolve()
    report = YdbImportReport(model_ydb_path=str(ydb_path))

    with contextlib.closing(open_ydb_readonly(ydb_path)) as conn:
        data = _read_ydb_tables(conn)

    if not data.floors:
        report.warnings.append("No stories found in tblFloor.")
    report.hole_count = data.hole_count
    report.preprocess_params = data.preprocess_params

    builder = _YdbGeometryBuilder(data, report)
    for flr in data.floors:
        builder.index.story_top_m_by_no[flr.no] = flr.top_m
        builder.index.story_name_by_no[flr.no] = flr.name
        flr_conc_grade = data.std_flr_conc_grade.get(flr.std_flr_id)
        builder.add_columns(flr, flr_conc_grade)
        builder.add_beams(flr, flr_conc_grade)
        builder.add_sub_beams(flr, flr_conc_grade)
        builder.add_braces(flr, flr_conc_grade)
        builder.add_walls(flr, flr_conc_grade)
        builder.add_slabs(flr, flr_conc_grade)

    point_loads, line_loads, slab_line_loads, skipped_unsupported_loads = decode_ydb_loads(
        data.floors,
        data.all_load_segs,
        data.load_sects,
        builder.index,
        builder.member_lengths,
        data.joints,
        data.supported_jt_ids,
        builder.get_or_create_node,
        builder.beam_support_candidates,
    )
    if skipped_unsupported_loads > 0:
        report.warnings.append(
            f"Skipped {skipped_unsupported_loads} unsupported load kind(s)."
        )

    builder.apply_restraints()

    load_patterns: list[LoadPattern] = []
    if point_loads or line_loads or slab_line_loads or builder.area_loads:
        load_patterns = [
            LoadPattern(id="DEAD", type="dead", self_weight_factor=1.0),
            LoadPattern(id="LIVE", type="live", self_weight_factor=0.0),
        ]

    stories: list[StoryDef] = []
    for idx, flr in enumerate(
        sorted(data.floors, key=lambda f: (f.bot_m, f.no)),
        start=1,
    ):
        if flr.height_m <= 0.0:
            continue
        stories.append(
            StoryDef(
                no=flr.no if flr.no >= 1 else idx,
                name=flr.name,
                std_floor_no=max(1, int(flr.std_floor_no)),
                bottom_z=round(flr.bot_m, 6),
                height=round(flr.height_m, 6),
                is_basement=bool(flr.is_basement),
            )
        )

    model = UsmModel(
        meta=Meta(
            project=ydb_path.stem or "yjk_model",
            units="kN_m_C",
            source="yjk_ydb",
        ),
        materials=builder.materials,
        sections=builder.sections,
        nodes=builder.nodes,
        members=builder.members,
        areas=builder.areas,
        load_patterns=load_patterns,
        loads=Loads(
            point=point_loads,
            line=line_loads,
            slab_line=slab_line_loads,
            area=builder.area_loads,
        ),
        stories=stories,
    )

    report.story_count = len(data.floors)
    report.node_count = len(builder.nodes)
    report.member_count = len(builder.members)
    report.section_count = len(builder.sections)
    report.load_count = (
        len(point_loads) + len(line_loads) + len(slab_line_loads) + len(builder.area_loads)
    )

    return model, report, builder.index
