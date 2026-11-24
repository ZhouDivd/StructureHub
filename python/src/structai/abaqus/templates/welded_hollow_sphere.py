"""Abaqus 2025 Python 3.10 template generator for welded hollow sphere joints."""

from __future__ import annotations

from structai.abaqus.templates import build_abaqus_script

_BODY = '''from abaqusConstants import CLOCKWISE, SPECIFIED


def build_welded_hollow_sphere():
    with open(SPEC_JSON_PATH, 'r', encoding='utf-8') as f:
        spec = json.load(f)

    m = _create_base_model(spec)
    a = m.rootAssembly
    geom = spec.get('geometry_params_mm', {})

    d_mm = float(geom.get('D_mm', 400.0))
    t_mm = float(geom.get('t_mm', 12.0))
    has_rib = float(geom.get('has_rib', 0.0))
    rib_t_mm = float(geom.get('rib_t_mm', t_mm))
    r_mid = 0.5 * (d_mm - t_mm)
    sph_mesh = max(8.0, min(25.0, d_mm / 18.0))

    p_sphere = m.Part(name='Sphere', dimensionality=THREE_D, type=DEFORMABLE_BODY)
    sk_sph = m.ConstrainedSketch(name='Sketch_Sphere', sheetSize=max(2000.0, d_mm * 4.0))
    cline = sk_sph.ConstructionLine(point1=(0.0, 0.0), point2=(0.0, 1.0))
    sk_sph.assignCenterline(line=cline)
    sk_sph.ArcByCenterEnds(
        center=(0.0, 0.0),
        point1=(0.0, r_mid),
        point2=(0.0, -r_mid),
        direction=CLOCKWISE,
    )
    p_sphere.BaseShellRevolve(sketch=sk_sph, angle=360.0)
    _make_shell_section(m, 'Sec_Sphere', t_mm)
    _assign_shell_section(p_sphere, p_sphere.faces, 'Sec_Sphere', set_name='SphereFaces')
    p_sphere.Surface(side1Faces=p_sphere.faces, name='SphereSurf')
    _mesh_shell_part(p_sphere, sph_mesh)
    sphere_inst = a.Instance(name='SphereInst', part=p_sphere, dependent=ON)

    if has_rib >= 0.5:
        r_in = 0.22 * d_mm
        r_out = r_mid
        p_rib = m.Part(name='SphereRib', dimensionality=THREE_D, type=DEFORMABLE_BODY)
        sk_rib = m.ConstrainedSketch(name='Sketch_Rib', sheetSize=max(2000.0, d_mm * 4.0))
        sk_rib.CircleByCenterPerimeter(center=(0.0, 0.0), point1=(r_out, 0.0))
        sk_rib.CircleByCenterPerimeter(center=(0.0, 0.0), point1=(r_in, 0.0))
        p_rib.BaseShell(sketch=sk_rib)
        _make_shell_section(m, 'Sec_Rib', rib_t_mm)
        _assign_shell_section(p_rib, p_rib.faces, 'Sec_Rib', set_name='RibFaces')
        outer_pts = tuple(
            (e.pointOn[0],)
            for e in p_rib.edges
            if abs(math.hypot(e.pointOn[0][0], e.pointOn[0][1]) - r_out) < 0.5 * (r_out - r_in)
        )
        p_rib.Set(edges=p_rib.edges.findAt(*outer_pts), name='RibOuterEdgeSet')
        _mesh_shell_part(p_rib, sph_mesh)
        rib_inst = a.Instance(name='SphereRibInst', part=p_rib, dependent=ON)
        m.Tie(
            name='Tie_SphereRib',
            main=sphere_inst.surfaces['SphereSurf'],
            secondary=rib_inst.sets['RibOuterEdgeSet'],
            positionToleranceMethod=SPECIFIED,
            positionTolerance=max(15.0, t_mm * 1.5),
            adjust=ON,
            tieRotations=ON,
        )

    rp_bindings = []
    stubs = spec.get('stubs', [])
    for idx, stub in enumerate(stubs):
        dims = stub.get('dims_mm', {})
        od_mm = float(dims.get('od', 89.0))
        tw_mm = float(dims.get('tw', 6.0))
        r_stub = 0.5 * max(1.0, od_mm - tw_mm)
        l_stub = float(stub.get('stub_length_mm', geom.get('stub_length_mm', 400.0)))
        stub_mesh = max(6.0, min(20.0, od_mm / 8.0))
        # Exact sphere-cylinder intersection offset so inner stub edge sits on r_mid
        r_start = math.sqrt(max(1.0, r_mid * r_mid - r_stub * r_stub))

        p_stub = _make_pipe_part(
            m,
            part_name='Stub_%d' % idx,
            sec_name='Sec_Stub_%d' % idx,
            radius_mm=r_stub,
            length_mm=l_stub,
            thickness_mm=tw_mm,
            mesh_size=stub_mesh,
        )
        inst = a.Instance(name='StubInst_%d' % idx, part=p_stub, dependent=ON)
        d_vec = _normalize(stub['direction_global'])
        t_vec = (r_start * d_vec[0], r_start * d_vec[1], r_start * d_vec[2])
        _orient_and_translate_z_part(a, inst, d_vec, t_vec)

        m.Tie(
            name='Tie_Stub_%d' % idx,
            main=sphere_inst.surfaces['SphereSurf'],
            secondary=inst.sets['InnerEdgeSet'],
            positionToleranceMethod=SPECIFIED,
            positionTolerance=max(15.0, t_mm * 1.5),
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

    _apply_bc_and_loads(m, a, spec, rp_bindings, sphere_inst.surfaces['SphereSurf'])
    _submit_job(JOB_NAME, NUM_CPUS)


build_welded_hollow_sphere()
'''


def generate_abaqus_script(spec_json_path: str, job_name: str, num_cpus: int = 2) -> str:
    """Generate a self-contained Abaqus 2025 Python 3.10 script for a welded hollow sphere joint."""
    return build_abaqus_script(
        spec_json_path=spec_json_path,
        job_name=job_name,
        num_cpus=num_cpus,
        body_code=_BODY,
    )
