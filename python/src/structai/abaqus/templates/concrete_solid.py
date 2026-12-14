"""Abaqus 2025 Python 3.10 template generator for reinforced-concrete solid (C3D8R) joints."""

from __future__ import annotations

from structai.abaqus.templates import build_abaqus_script

_BODY = '''def _faces_near_z(part, z_target, tol=2.0):
    pts = []
    for f in part.faces:
        pt = f.pointOn[0]
        if abs(pt[2] - z_target) <= tol:
            pts.append((pt,))
    if not pts:
        raise RuntimeError('No faces found near z=%.3f on part %s' % (z_target, part.name))
    return part.faces.findAt(*pts)


def _mesh_solid_part(p, mesh_size):
    p.seedPart(size=float(mesh_size), deviationFactor=0.1, minSizeFactor=0.15)
    try:
        p.setMeshControls(regions=p.cells, elemShape=HEX, technique=SWEEP, algorithm=MEDIAL_AXIS)
        p.setElementType(
            regions=(p.cells,),
            elemTypes=(
                mesh.ElemType(elemCode=C3D8R, elemLibrary=STANDARD),
                mesh.ElemType(elemCode=C3D6, elemLibrary=STANDARD),
            ),
        )
        p.generateMesh()
    except Exception:
        pass
    if len(p.elements) == 0:
        p.deleteMesh()
        p.setMeshControls(regions=p.cells, elemShape=TET, technique=FREE)
        p.setElementType(
            regions=(p.cells,),
            elemTypes=(mesh.ElemType(elemCode=C3D10, elemLibrary=STANDARD),),
        )
        p.generateMesh()


def _ensure_concrete_section(m, spec):
    if 'Concrete' not in m.materials:
        e_mpa = float(spec.get('material_e_mpa', 30000.0))
        nu = float(spec.get('material_nu', 0.2))
        mat = m.Material(name='Concrete')
        mat.Elastic(table=((e_mpa, nu),))
    sec_name = 'Sec_SolidConcrete'
    if sec_name not in m.sections:
        m.HomogeneousSolidSection(name=sec_name, material='Concrete', thickness=None)
    return sec_name


def _make_solid_column(m, spec, part_name, col_x_mm, col_y_mm, length_mm, mesh_size, is_circle=False):
    p = m.Part(name=part_name, dimensionality=THREE_D, type=DEFORMABLE_BODY)
    sk = m.ConstrainedSketch(
        name='Sketch_' + part_name,
        sheetSize=max(1000.0, max(col_x_mm, col_y_mm) * 4.0),
    )
    if is_circle:
        sk.CircleByCenterPerimeter(center=(0.0, 0.0), point1=(0.5 * float(col_x_mm), 0.0))
    else:
        hx = 0.5 * max(50.0, float(col_x_mm))
        hy = 0.5 * max(50.0, float(col_y_mm))
        sk.rectangle(point1=(-hx, -hy), point2=(hx, hy))
    p.BaseSolidExtrude(sketch=sk, depth=float(length_mm))

    sec_name = _ensure_concrete_section(m, spec)
    p.SectionAssignment(
        region=p.Set(cells=p.cells, name='AllCells'),
        sectionName=sec_name,
        offset=0.0,
        offsetType=MIDDLE_SURFACE,
        offsetField='',
        thicknessAssignment=FROM_SECTION,
    )
    p.Surface(side1Faces=p.faces, name='PartSurf')
    p.Surface(side1Faces=_faces_near_z(p, 0.0, tol=2.0), name='InnerFaceSurf')
    p.Surface(side1Faces=_faces_near_z(p, float(length_mm), tol=2.0), name='OuterFaceSurf')
    _mesh_solid_part(p, mesh_size)
    return p


def _make_solid_rect_beam(m, spec, part_name, b_mm, h_mm, length_mm, mesh_size):
    hx = 0.5 * max(40.0, float(b_mm))
    hy = 0.5 * max(40.0, float(h_mm))
    l_tot = float(length_mm)
    p = m.Part(name=part_name, dimensionality=THREE_D, type=DEFORMABLE_BODY)
    sk = m.ConstrainedSketch(
        name='Sketch_' + part_name,
        sheetSize=max(1000.0, max(b_mm, h_mm) * 4.0),
    )
    sk.rectangle(point1=(-hx, -hy), point2=(hx, hy))
    p.BaseSolidExtrude(sketch=sk, depth=l_tot)

    sec_name = _ensure_concrete_section(m, spec)
    p.SectionAssignment(
        region=p.Set(cells=p.cells, name='AllCells'),
        sectionName=sec_name,
        offset=0.0,
        offsetType=MIDDLE_SURFACE,
        offsetField='',
        thicknessAssignment=FROM_SECTION,
    )
    p.Surface(side1Faces=_faces_near_z(p, 0.0, tol=2.0), name='InnerFaceSurf')
    p.Surface(side1Faces=_faces_near_z(p, l_tot, tol=2.0), name='OuterFaceSurf')
    _mesh_solid_part(p, mesh_size)
    return p


def _orient_beam_part(a, inst, dir_vec, local_e2):
    u_z = _normalize(dir_vec)
    e2_raw = local_e2 if _norm(local_e2) > 1e-6 else (0.0, 0.0, 1.0)
    proj = (
        e2_raw[0] - _dot(e2_raw, u_z) * u_z[0],
        e2_raw[1] - _dot(e2_raw, u_z) * u_z[1],
        e2_raw[2] - _dot(e2_raw, u_z) * u_z[2],
    )
    if _norm(proj) < 1e-6:
        fallback = (0.0, 0.0, 1.0) if abs(u_z[2]) < 0.9 else (1.0, 0.0, 0.0)
        proj = _cross(fallback, u_z)
    u_y = _normalize(proj)
    u_x = _normalize(_cross(u_y, u_z))
    axis, angle_deg = _rot_matrix_to_axis_angle(u_x, u_y, u_z)
    if angle_deg > 1e-4:
        a.rotate(
            instanceList=(inst.name,),
            axisPoint=(0.0, 0.0, 0.0),
            axisDirection=axis,
            angle=angle_deg,
        )


def build_concrete_solid():
    with open(SPEC_JSON_PATH, 'r') as f:
        spec = json.load(f)

    m = _create_base_model(spec)
    a = m.rootAssembly

    geom = spec.get('geometry_params_mm', {})
    stubs = spec.get('stubs', [])
    col_half_h = float(geom.get('col_half_height_mm', 900.0))

    col_indices = [
        idx for idx, s in enumerate(stubs)
        if s.get('role') == 'column' or abs(s['direction_global'][2]) > 0.85
    ]
    bot_col_idx = None
    top_col_idx = None
    for idx in col_indices:
        if stubs[idx]['direction_global'][2] < 0.0:
            bot_col_idx = idx
        else:
            top_col_idx = idx

    col_h_mm = float(geom.get('col_h_mm', 500.0))
    col_b_mm = float(geom.get('col_b_mm', 500.0))
    col_shape = 'rect'
    if col_indices:
        c0 = stubs[col_indices[0]]
        c_dims = c0.get('dims_mm', {})
        col_shape = c0.get('shape', 'rect')
        col_h_mm = float(c_dims.get('h', c_dims.get('od', col_h_mm)))
        col_b_mm = float(c_dims.get('b', c_dims.get('bf', c_dims.get('od', col_b_mm))))
        e2 = c0.get('local_e2', (1.0, 0.0, 0.0))
        if abs(e2[0]) >= abs(e2[1]):
            col_x_mm, col_y_mm = col_h_mm, col_b_mm
        else:
            col_x_mm, col_y_mm = col_b_mm, col_h_mm
    else:
        col_x_mm, col_y_mm = col_b_mm, col_h_mm

    beam_indices = [idx for idx in range(len(stubs)) if idx not in col_indices]
    beam_h_list = [
        float(stubs[idx].get('dims_mm', {}).get('h', stubs[idx].get('dims_mm', {}).get('od', 500.0)))
        for idx in beam_indices
    ]
    max_h = max(beam_h_list, default=500.0)
    z_tos = 0.5 * max_h

    col_half_h = max(col_half_h, 0.5 * max_h + 200.0)
    col_bot_h = col_half_h
    col_top_h = col_half_h if top_col_idx is not None else z_tos
    col_total_h = col_bot_h + col_top_h

    col_mesh = max(35.0, min(80.0, min(col_x_mm, col_y_mm) / 6.0))
    p_col = _make_solid_column(
        m,
        spec,
        part_name='ConcreteColumn',
        col_x_mm=col_x_mm,
        col_y_mm=col_y_mm,
        length_mm=col_total_h,
        mesh_size=col_mesh,
        is_circle=(col_shape in ('circle', 'pipe')),
    )
    col_inst = a.Instance(name='ConcreteColInst', part=p_col, dependent=ON)
    a.translate(instanceList=(col_inst.name,), vector=(0.0, 0.0, -col_bot_h))

    rp_bindings = []
    if bot_col_idx is not None:
        rp_bindings.append({
            'stub_index': bot_col_idx,
            'stub': stubs[bot_col_idx],
            'rp_point': (0.0, 0.0, -col_bot_h),
            'edge_set': col_inst.surfaces['InnerFaceSurf'],
            'actual_arm_mm': col_bot_h,
        })
    if top_col_idx is not None:
        rp_bindings.append({
            'stub_index': top_col_idx,
            'stub': stubs[top_col_idx],
            'rp_point': (0.0, 0.0, col_top_h),
            'edge_set': col_inst.surfaces['OuterFaceSurf'],
            'actual_arm_mm': col_top_h,
        })

    for idx in beam_indices:
        stub = stubs[idx]
        dims = stub.get('dims_mm', {})
        l_stub = float(stub.get('stub_length_mm', geom.get('stub_length_mm', 600.0)))
        h_mm = float(dims.get('h', dims.get('od', 500.0)))
        b_mm = float(dims.get('b', dims.get('bf', dims.get('od', 300.0))))
        beam_mesh = max(30.0, min(70.0, min(h_mm, b_mm) / 6.0))

        p_beam = _make_solid_rect_beam(
            m,
            spec,
            part_name='ConcreteBeamStub_%d' % idx,
            b_mm=b_mm,
            h_mm=h_mm,
            length_mm=l_stub,
            mesh_size=beam_mesh,
        )
        inst = a.Instance(name='BeamInst_%d' % idx, part=p_beam, dependent=ON)
        d_vec = _normalize(stub['direction_global'])
        _orient_beam_part(a, inst, d_vec, stub.get('local_e2', (0.0, 0.0, 1.0)))

        tx = (0.5 * col_x_mm / abs(d_vec[0])) if abs(d_vec[0]) > 1e-6 else 1e9
        ty = (0.5 * col_y_mm / abs(d_vec[1])) if abs(d_vec[1]) > 1e-6 else 1e9
        r_start = min(tx, ty)
        if r_start > 1e6:
            r_start = 0.5 * min(col_x_mm, col_y_mm)

        dz_align = z_tos - 0.5 * h_mm if abs(d_vec[2]) < 0.35 else 0.0
        a.translate(
            instanceList=(inst.name,),
            vector=(r_start * d_vec[0], r_start * d_vec[1], r_start * d_vec[2] + dz_align),
        )

        slope_offset = 0.5 * h_mm * abs(d_vec[2]) + 0.5 * b_mm * abs(d_vec[2])
        beam_tie_tol = max(15.0, slope_offset + 10.0)
        m.Tie(
            name='Tie_Beam_%d' % idx,
            main=col_inst.surfaces['PartSurf'],
            secondary=inst.surfaces['InnerFaceSurf'],
            positionToleranceMethod=SPECIFIED,
            positionTolerance=beam_tie_tol,
            adjust=OFF,
            tieRotations=OFF,
        )

        end_dist = r_start + l_stub
        rp_bindings.append({
            'stub_index': idx,
            'stub': stub,
            'rp_point': (end_dist * d_vec[0], end_dist * d_vec[1], end_dist * d_vec[2] + dz_align),
            'edge_set': inst.surfaces['OuterFaceSurf'],
            'actual_arm_mm': end_dist,
        })

    rp_bindings.sort(key=lambda item: item['stub_index'])
    _apply_bc_and_loads(m, a, spec, rp_bindings, col_inst.surfaces['PartSurf'])
    _submit_job(JOB_NAME, NUM_CPUS)


build_concrete_solid()
'''


def generate_abaqus_script(spec_json_path: str, job_name: str, num_cpus: int = 2) -> str:
    """Generate a self-contained Abaqus 2025 Python 3.10 script for an RC solid joint."""
    return build_abaqus_script(
        spec_json_path=spec_json_path,
        job_name=job_name,
        num_cpus=num_cpus,
        body_code=_BODY,
    )
