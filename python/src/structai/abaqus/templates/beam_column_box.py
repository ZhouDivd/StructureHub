"""Abaqus 2025 Python 3.10 template generator for box-column to steel-beam joints."""

from __future__ import annotations

from structai.abaqus.templates import build_abaqus_script

_BODY = '''def _make_i_beam_part(m, part_name, idx, dims, length_mm, mesh_size):
    h_mm = float(dims.get('h', 400.0))
    bf_mm = float(dims.get('bf', dims.get('b', 200.0)))
    tw_mm = float(dims.get('tw', 8.0))
    tf_mm = float(dims.get('tf', 12.0))
    y_f = 0.5 * max(4.0, h_mm - tf_mm)
    half_bf = 0.5 * max(10.0, bf_mm)

    p = m.Part(name=part_name, dimensionality=THREE_D, type=DEFORMABLE_BODY)
    sk = m.ConstrainedSketch(
        name='Sketch_' + part_name,
        sheetSize=max(1000.0, max(h_mm, bf_mm) * 4.0),
    )
    sk.Line(point1=(-half_bf, y_f), point2=(0.0, y_f))
    sk.Line(point1=(0.0, y_f), point2=(half_bf, y_f))
    sk.Line(point1=(-half_bf, -y_f), point2=(0.0, -y_f))
    sk.Line(point1=(0.0, -y_f), point2=(half_bf, -y_f))
    sk.Line(point1=(0.0, -y_f), point2=(0.0, y_f))
    p.BaseShellExtrude(sketch=sk, depth=float(length_mm))

    sec_flange = 'Sec_BeamFlange_%d' % idx
    sec_web = 'Sec_BeamWeb_%d' % idx
    _make_shell_section(m, sec_flange, tf_mm)
    _make_shell_section(m, sec_web, tw_mm)

    flange_pts = tuple(
        (face.pointOn[0],)
        for face in p.faces
        if abs(face.pointOn[0][1]) > 0.25 * y_f
    )
    web_pts = tuple(
        (face.pointOn[0],)
        for face in p.faces
        if abs(face.pointOn[0][1]) <= 0.25 * y_f
    )
    if flange_pts:
        _assign_shell_section(
            p,
            p.faces.findAt(*flange_pts),
            sec_flange,
            set_name='FlangeFaces',
        )
    if web_pts:
        _assign_shell_section(
            p,
            p.faces.findAt(*web_pts),
            sec_web,
            set_name='WebFaces',
        )

    p.Surface(side1Faces=p.faces, name='PartSurf')
    p.Set(edges=_edges_near_z(p, 0.0, tol=1.0), name='InnerEdgeSet')
    p.Set(edges=_edges_near_z(p, float(length_mm), tol=1.0), name='OuterEdgeSet')
    _mesh_shell_part(p, mesh_size)
    return p


def _make_rect_shell_part(m, part_name, sec_name, x_mid, y_mid, length_mm, t_mm, mesh_size):
    hx = 0.5 * max(4.0, x_mid)
    hy = 0.5 * max(4.0, y_mid)
    p = m.Part(name=part_name, dimensionality=THREE_D, type=DEFORMABLE_BODY)
    sk = m.ConstrainedSketch(
        name='Sketch_' + part_name,
        sheetSize=max(1000.0, max(x_mid, y_mid) * 4.0),
    )
    sk.rectangle(point1=(-hx, -hy), point2=(hx, hy))
    p.BaseShellExtrude(sketch=sk, depth=float(length_mm))
    _make_shell_section(m, sec_name, t_mm)
    _assign_shell_section(p, p.faces, sec_name, set_name='AllFaces')
    p.Surface(side1Faces=p.faces, name='PartSurf')
    p.Set(edges=_edges_near_z(p, 0.0, tol=1.0), name='InnerEdgeSet')
    p.Set(edges=_edges_near_z(p, float(length_mm), tol=1.0), name='OuterEdgeSet')
    _mesh_shell_part(p, mesh_size)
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


def build_beam_column_box():
    with open(SPEC_JSON_PATH, 'r', encoding='utf-8') as f:
        spec = json.load(f)

    m = _create_base_model(spec)
    a = m.rootAssembly
    geom = spec.get('geometry_params_mm', {})
    stubs = spec.get('stubs', [])

    col_h_mm = float(geom.get('col_h_mm', 400.0))
    col_b_mm = float(geom.get('col_b_mm', 400.0))
    col_t_mm = float(geom.get('col_t_mm', 16.0))
    col_half_h = float(geom.get('col_half_height_mm', 900.0))
    dia_t_mm = float(geom.get('diaphragm_t_mm', 16.0))

    col_indices = set()
    bot_col_idx = None
    top_col_idx = None
    col_e2 = (1.0, 0.0, 0.0)
    for idx, stub in enumerate(stubs):
        d_vec = _normalize(stub['direction_global'])
        is_col = (str(stub.get('role', '')).lower() == 'column') or (abs(d_vec[2]) > 0.9)
        if is_col:
            col_indices.add(idx)
            if 'local_e2' in stub:
                col_e2 = stub['local_e2']
            if d_vec[2] < 0.0 and bot_col_idx is None:
                bot_col_idx = idx
            elif d_vec[2] >= 0.0 and top_col_idx is None:
                top_col_idx = idx

    if abs(col_e2[1]) > abs(col_e2[0]):
        col_x_mm, col_y_mm = col_b_mm, col_h_mm
    else:
        col_x_mm, col_y_mm = col_h_mm, col_b_mm

    col_x_mid = max(10.0, col_x_mm - col_t_mm)
    col_y_mid = max(10.0, col_y_mm - col_t_mm)
    col_mesh = max(12.0, min(35.0, min(col_x_mm, col_y_mm) / 14.0))

    p_col = _make_rect_shell_part(
        m,
        part_name='BoxColumn',
        sec_name='Sec_BoxColumn',
        x_mid=col_x_mid,
        y_mid=col_y_mid,
        length_mm=2.0 * col_half_h,
        t_mm=col_t_mm,
        mesh_size=col_mesh,
    )
    col_inst = a.Instance(name='BoxColInst', part=p_col, dependent=ON)
    a.translate(instanceList=(col_inst.name,), vector=(0.0, 0.0, -col_half_h))

    beam_flange_spans = []
    for idx, stub in enumerate(stubs):
        if idx in col_indices:
            continue
        dims = stub.get('dims_mm', {})
        b_h = float(dims.get('h', 400.0))
        b_tf = float(dims.get('tf', dims.get('tw', 12.0)))
        beam_flange_spans.append(max(20.0, b_h - b_tf))
    max_span = max(beam_flange_spans) if beam_flange_spans else 388.0
    z_top = min(col_half_h - 20.0, 0.5 * max_span)
    z_bot = -z_top

    p_dia = m.Part(name='Diaphragm', dimensionality=THREE_D, type=DEFORMABLE_BODY)
    sk_dia = m.ConstrainedSketch(
        name='Sketch_Diaphragm',
        sheetSize=max(1000.0, max(col_x_mid, col_y_mid) * 4.0),
    )
    sk_dia.rectangle(
        point1=(-0.5 * col_x_mid, -0.5 * col_y_mid),
        point2=(0.5 * col_x_mid, 0.5 * col_y_mid),
    )
    p_dia.BaseShell(sketch=sk_dia)
    _make_shell_section(m, 'Sec_Diaphragm', dia_t_mm)
    _assign_shell_section(p_dia, p_dia.faces, 'Sec_Diaphragm', set_name='DiaFaces')
    p_dia.Set(edges=p_dia.edges, name='DiaEdgeSet')
    _mesh_shell_part(p_dia, col_mesh)

    for tag, z_lvl in (('Top', z_top), ('Bot', z_bot)):
        d_inst = a.Instance(name='Dia%sInst' % tag, part=p_dia, dependent=ON)
        a.translate(instanceList=(d_inst.name,), vector=(0.0, 0.0, z_lvl))
        m.Tie(
            name='Tie_Dia%s' % tag,
            main=col_inst.surfaces['PartSurf'],
            secondary=d_inst.sets['DiaEdgeSet'],
            positionToleranceMethod=COMPUTED,
            adjust=ON,
            tieRotations=ON,
        )

    rp_bindings = []
    if bot_col_idx is not None:
        rp_bindings.append({
            'stub_index': bot_col_idx,
            'stub': stubs[bot_col_idx],
            'rp_point': (0.0, 0.0, -col_half_h),
            'edge_set': col_inst.sets['InnerEdgeSet'],
            'actual_arm_mm': col_half_h,
        })
    if top_col_idx is not None:
        rp_bindings.append({
            'stub_index': top_col_idx,
            'stub': stubs[top_col_idx],
            'rp_point': (0.0, 0.0, col_half_h),
            'edge_set': col_inst.sets['OuterEdgeSet'],
            'actual_arm_mm': col_half_h,
        })

    for idx, stub in enumerate(stubs):
        if idx in col_indices:
            continue
        dims = stub.get('dims_mm', {})
        shape = str(stub.get('shape', 'i_section')).lower()
        l_stub = float(stub.get('stub_length_mm', geom.get('stub_length_mm', 500.0)))

        if shape == 'pipe':
            od_mm = float(dims.get('od', 168.0))
            tw_mm = float(dims.get('tw', 8.0))
            beam_mesh = max(10.0, min(30.0, od_mm / 10.0))
            p_beam = _make_pipe_part(
                m,
                part_name='BeamStub_%d' % idx,
                sec_name='Sec_Beam_%d' % idx,
                radius_mm=0.5 * max(4.0, od_mm - tw_mm),
                length_mm=l_stub,
                thickness_mm=tw_mm,
                mesh_size=beam_mesh,
            )
        elif shape == 'i_section':
            h_mm = float(dims.get('h', 400.0))
            bf_mm = float(dims.get('bf', dims.get('b', 200.0)))
            beam_mesh = max(10.0, min(30.0, min(h_mm, bf_mm) / 8.0))
            p_beam = _make_i_beam_part(m, 'BeamStub_%d' % idx, idx, dims, l_stub, beam_mesh)
        else:
            h_mm = float(dims.get('h', 400.0))
            b_mm = float(dims.get('b', dims.get('bf', 200.0)))
            tw_mm = float(dims.get('tw', dims.get('tf', 12.0)))
            beam_mesh = max(10.0, min(30.0, min(h_mm, b_mm) / 8.0))
            p_beam = _make_rect_shell_part(
                m,
                part_name='BeamStub_%d' % idx,
                sec_name='Sec_Beam_%d' % idx,
                x_mid=max(10.0, b_mm - tw_mm),
                y_mid=max(10.0, h_mm - tw_mm),
                length_mm=l_stub,
                t_mm=tw_mm,
                mesh_size=beam_mesh,
            )

        inst = a.Instance(name='BeamInst_%d' % idx, part=p_beam, dependent=ON)
        d_vec = _normalize(stub['direction_global'])
        _orient_beam_part(a, inst, d_vec, stub.get('local_e2', (0.0, 0.0, 1.0)))

        tx = (0.5 * col_x_mid / abs(d_vec[0])) if abs(d_vec[0]) > 1e-6 else 1e9
        ty = (0.5 * col_y_mid / abs(d_vec[1])) if abs(d_vec[1]) > 1e-6 else 1e9
        r_start = min(tx, ty)
        if r_start > 1e6:
            r_start = 0.5 * min(col_x_mid, col_y_mid)

        a.translate(
            instanceList=(inst.name,),
            vector=(r_start * d_vec[0], r_start * d_vec[1], r_start * d_vec[2]),
        )

        m.Tie(
            name='Tie_Beam_%d' % idx,
            main=col_inst.surfaces['PartSurf'],
            secondary=inst.sets['InnerEdgeSet'],
            positionToleranceMethod=COMPUTED,
            adjust=ON,
            tieRotations=ON,
        )

        end_dist = r_start + l_stub
        rp_bindings.append({
            'stub_index': idx,
            'stub': stub,
            'rp_point': (end_dist * d_vec[0], end_dist * d_vec[1], end_dist * d_vec[2]),
            'edge_set': inst.sets['OuterEdgeSet'],
            'actual_arm_mm': end_dist,
        })

    rp_bindings.sort(key=lambda item: item['stub_index'])
    _apply_bc_and_loads(m, a, spec, rp_bindings, col_inst.surfaces['PartSurf'])
    _submit_job(JOB_NAME, NUM_CPUS)


build_beam_column_box()
'''


def generate_abaqus_script(spec_json_path: str, job_name: str, num_cpus: int = 2) -> str:
    """Generate a self-contained Abaqus 2025 Python 3.10 script for a box-column beam joint."""
    return build_abaqus_script(
        spec_json_path=spec_json_path,
        job_name=job_name,
        num_cpus=num_cpus,
        body_code=_BODY,
    )
