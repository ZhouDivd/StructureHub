"""Abaqus 2025 Python 3.10 template generator for box-column to steel-beam joints."""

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


def _ensure_solid_section(m, sec_name='Sec_SolidSteel'):
    if sec_name not in m.sections:
        m.HomogeneousSolidSection(name=sec_name, material='Steel', thickness=None)
    return sec_name


def _make_solid_box_column(m, part_name, col_x_mm, col_y_mm, col_t_mm, length_mm, mesh_size):
    hx = 0.5 * max(20.0, col_x_mm)
    hy = 0.5 * max(20.0, col_y_mm)
    ix = max(4.0, hx - col_t_mm)
    iy = max(4.0, hy - col_t_mm)
    p = m.Part(name=part_name, dimensionality=THREE_D, type=DEFORMABLE_BODY)
    sk = m.ConstrainedSketch(name='Sketch_' + part_name, sheetSize=max(1000.0, max(col_x_mm, col_y_mm) * 4.0))
    sk.rectangle(point1=(-hx, -hy), point2=(hx, hy))
    sk.rectangle(point1=(-ix, -iy), point2=(ix, iy))
    p.BaseSolidExtrude(sketch=sk, depth=float(length_mm))
    sec_name = _ensure_solid_section(m)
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


def _make_solid_diaphragm(m, part_name, inner_x, inner_y, t_dia, mesh_size):
    hx = 0.5 * max(10.0, inner_x)
    hy = 0.5 * max(10.0, inner_y)
    p = m.Part(name=part_name, dimensionality=THREE_D, type=DEFORMABLE_BODY)
    sk = m.ConstrainedSketch(name='Sketch_' + part_name, sheetSize=max(1000.0, max(inner_x, inner_y) * 4.0))
    sk.rectangle(point1=(-hx, -hy), point2=(hx, hy))
    p.BaseSolidExtrude(sketch=sk, depth=float(t_dia))
    sec_name = _ensure_solid_section(m)
    p.SectionAssignment(
        region=p.Set(cells=p.cells, name='AllCells'),
        sectionName=sec_name,
        offset=0.0,
        offsetType=MIDDLE_SURFACE,
        offsetField='',
        thicknessAssignment=FROM_SECTION,
    )
    perim_pts = [
        (f.pointOn[0],)
        for f in p.faces
        if abs(f.pointOn[0][2] - 0.5 * t_dia) < 0.4 * t_dia
    ]
    p.Surface(side1Faces=p.faces.findAt(*perim_pts), name='DiaPerimSurf')
    _mesh_solid_part(p, mesh_size)
    return p


def _make_solid_i_beam_part(
    m, part_name, dims, length_mm, mesh_size, haunch_drop_mm=0.0, haunch_len_mm=500.0
):
    h_mm = float(dims.get('h', 400.0))
    bf_mm = float(dims.get('bf', dims.get('b', 200.0)))
    tw_mm = float(dims.get('tw', 10.0))
    tf_mm = float(dims.get('tf', 14.0))
    half_h = 0.5 * h_mm
    half_bf = 0.5 * bf_mm
    half_tw = 0.5 * tw_mm
    y_in = max(2.0, half_h - tf_mm)
    drop = max(0.0, float(haunch_drop_mm))
    l_tot = float(length_mm)
    l_haunch = min(float(haunch_len_mm), 0.75 * l_tot)

    p = m.Part(name=part_name, dimensionality=THREE_D, type=DEFORMABLE_BODY)
    if drop > 1.0 and l_haunch > 20.0:
        # Solid haunched I-beam (delta_h <= 100 mm): build web + top flange + sloped bottom flange in YZPLANE.
        dp_yz = p.DatumPlaneByPrincipalPlane(principalPlane=YZPLANE, offset=0.0)
        da_y = p.DatumAxisByPrincipalAxis(principalAxis=YAXIS)
        tr = p.MakeSketchTransform(
            sketchPlane=p.datums[dp_yz.id],
            sketchUpEdge=p.datums[da_y.id],
            sketchPlaneSide=SIDE1,
            origin=(0.0, 0.0, 0.0),
        )
        sheet = max(1000.0, max(l_tot, h_mm + drop) * 4.0)

        # 1. Web solid (+/- 0.5*tw along X)
        sk_web = m.ConstrainedSketch(name='SkWeb_' + part_name, sheetSize=sheet, transform=tr)
        sk_web.Line(point1=(0.0, y_in), point2=(-l_tot, y_in))
        sk_web.Line(point1=(-l_tot, y_in), point2=(-l_tot, -y_in))
        sk_web.Line(point1=(-l_tot, -y_in), point2=(-l_haunch, -y_in))
        sk_web.Line(point1=(-l_haunch, -y_in), point2=(0.0, -y_in - drop))
        sk_web.Line(point1=(0.0, -y_in - drop), point2=(0.0, y_in))
        p.BaseSolidExtrude(sketch=sk_web, depth=half_tw)
        p.SolidExtrude(
            sketchPlane=p.datums[dp_yz.id],
            sketchUpEdge=p.datums[da_y.id],
            sketchPlaneSide=SIDE1,
            sketch=sk_web,
            depth=half_tw,
            flipExtrudeDirection=ON,
        )

        # 2. Top flange solid (+/- 0.5*bf along X)
        sk_tf = m.ConstrainedSketch(name='SkTopFl_' + part_name, sheetSize=sheet, transform=tr)
        sk_tf.rectangle(point1=(0.0, y_in), point2=(-l_tot, half_h))
        p.SolidExtrude(
            sketchPlane=p.datums[dp_yz.id],
            sketchUpEdge=p.datums[da_y.id],
            sketchPlaneSide=SIDE1,
            sketch=sk_tf,
            depth=half_bf,
            flipExtrudeDirection=OFF,
        )
        p.SolidExtrude(
            sketchPlane=p.datums[dp_yz.id],
            sketchUpEdge=p.datums[da_y.id],
            sketchPlaneSide=SIDE1,
            sketch=sk_tf,
            depth=half_bf,
            flipExtrudeDirection=ON,
        )

        # 3. Sloped bottom flange solid (+/- 0.5*bf along X)
        sk_bf = m.ConstrainedSketch(name='SkBotFl_' + part_name, sheetSize=sheet, transform=tr)
        sk_bf.Line(point1=(0.0, -y_in - drop), point2=(-l_haunch, -y_in))
        sk_bf.Line(point1=(-l_haunch, -y_in), point2=(-l_tot, -y_in))
        sk_bf.Line(point1=(-l_tot, -y_in), point2=(-l_tot, -half_h))
        sk_bf.Line(point1=(-l_tot, -half_h), point2=(-l_haunch, -half_h))
        sk_bf.Line(point1=(-l_haunch, -half_h), point2=(0.0, -half_h - drop))
        sk_bf.Line(point1=(0.0, -half_h - drop), point2=(0.0, -y_in - drop))
        p.SolidExtrude(
            sketchPlane=p.datums[dp_yz.id],
            sketchUpEdge=p.datums[da_y.id],
            sketchPlaneSide=SIDE1,
            sketch=sk_bf,
            depth=half_bf,
            flipExtrudeDirection=OFF,
        )
        p.SolidExtrude(
            sketchPlane=p.datums[dp_yz.id],
            sketchUpEdge=p.datums[da_y.id],
            sketchPlaneSide=SIDE1,
            sketch=sk_bf,
            depth=half_bf,
            flipExtrudeDirection=ON,
        )
    else:
        sk = m.ConstrainedSketch(name='Sketch_' + part_name, sheetSize=max(1000.0, max(h_mm, bf_mm) * 4.0))
        pts_i = [
            (-half_bf, half_h),
            (half_bf, half_h),
            (half_bf, y_in),
            (half_tw, y_in),
            (half_tw, -y_in),
            (half_bf, -y_in),
            (half_bf, -half_h),
            (-half_bf, -half_h),
            (-half_bf, -y_in),
            (-half_tw, -y_in),
            (-half_tw, y_in),
            (-half_bf, y_in),
        ]
        for k in range(len(pts_i)):
            sk.Line(point1=pts_i[k], point2=pts_i[(k + 1) % len(pts_i)])
        p.BaseSolidExtrude(sketch=sk, depth=l_tot)

    sec_name = _ensure_solid_section(m)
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


def _make_i_beam_part(
    m,
    part_name,
    idx,
    dims,
    length_mm,
    mesh_size,
    haunch_drop_mm=0.0,
    haunch_len_mm=500.0,
    bevel_tan=0.0,
):
    h_mm = float(dims.get('h', 400.0))
    bf_mm = float(dims.get('bf', dims.get('b', 200.0)))
    tw_mm = float(dims.get('tw', 8.0))
    tf_mm = float(dims.get('tf', 12.0))
    y_f = 0.5 * max(4.0, h_mm - tf_mm)
    half_bf = 0.5 * max(10.0, bf_mm)
    drop = max(0.0, float(haunch_drop_mm))
    l_tot = float(length_mm)
    l_haunch = min(float(haunch_len_mm), 0.75 * l_tot)
    btan = float(bevel_tan)
    z_top_in = -y_f * btan
    z_bot_in = -(-y_f - drop) * btan

    p = m.Part(name=part_name, dimensionality=THREE_D, type=DEFORMABLE_BODY)
    use_yz_shell = (drop > 1.0 and l_haunch > 20.0) or (abs(btan) > 1e-4)
    if use_yz_shell:
        # Build web in YZ plane so sloped roof beams get a true vertical bevel-cut flush with
        # the box-column face (z_col(y) = -y * bevel_tan) and optional bottom-flange haunch.
        dp_yz = p.DatumPlaneByPrincipalPlane(principalPlane=YZPLANE, offset=0.0)
        da_y = p.DatumAxisByPrincipalAxis(principalAxis=YAXIS)
        tr = p.MakeSketchTransform(
            sketchPlane=p.datums[dp_yz.id],
            sketchUpEdge=p.datums[da_y.id],
            sketchPlaneSide=SIDE1,
            origin=(0.0, 0.0, 0.0),
        )
        sk_web = m.ConstrainedSketch(
            name='Sketch_Web_' + part_name,
            sheetSize=max(1000.0, max(l_tot, h_mm + drop) * 4.0),
            transform=tr,
        )
        # Note: on YZPLANE with up=YAXIS, sketch-X maps to -Z, so negate Z coordinates.
        sk_web.Line(point1=(-z_top_in, y_f), point2=(-l_tot, y_f))
        sk_web.Line(point1=(-l_tot, y_f), point2=(-l_tot, -y_f))
        if drop > 1.0 and l_haunch > 20.0:
            sk_web.Line(point1=(-l_tot, -y_f), point2=(-l_haunch, -y_f))
            sk_web.Line(point1=(-l_haunch, -y_f), point2=(-z_bot_in, -y_f - drop))
        else:
            sk_web.Line(point1=(-l_tot, -y_f), point2=(-z_bot_in, -y_f))
        sk_web.Line(point1=(-z_bot_in, -y_f - drop), point2=(-z_top_in, y_f))
        p.Shell(sketchPlane=p.datums[dp_yz.id], sketchUpEdge=p.datums[da_y.id], sketch=sk_web)

        # Extrude top flange and bottom flange along +X and -X from the web perimeter.
        sk_fl = m.ConstrainedSketch(
            name='Sketch_Flange_' + part_name,
            sheetSize=max(1000.0, max(l_tot, h_mm + drop) * 4.0),
            transform=tr,
        )
        sk_fl.Line(point1=(-z_top_in, y_f), point2=(-l_tot, y_f))
        if drop > 1.0 and l_haunch > 20.0:
            sk_fl.Line(point1=(-z_bot_in, -y_f - drop), point2=(-l_haunch, -y_f))
            sk_fl.Line(point1=(-l_haunch, -y_f), point2=(-l_tot, -y_f))
        else:
            sk_fl.Line(point1=(-z_bot_in, -y_f), point2=(-l_tot, -y_f))
        p.ShellExtrude(
            sketchPlane=p.datums[dp_yz.id],
            sketchUpEdge=p.datums[da_y.id],
            sketchPlaneSide=SIDE1,
            sketch=sk_fl,
            depth=half_bf,
            flipExtrudeDirection=OFF,
        )
        p.ShellExtrude(
            sketchPlane=p.datums[dp_yz.id],
            sketchUpEdge=p.datums[da_y.id],
            sketchPlaneSide=SIDE1,
            sketch=sk_fl,
            depth=half_bf,
            flipExtrudeDirection=ON,
        )
    else:
        sk = m.ConstrainedSketch(
            name='Sketch_' + part_name,
            sheetSize=max(1000.0, max(h_mm, bf_mm) * 4.0),
        )
        sk.Line(point1=(-half_bf, y_f), point2=(0.0, y_f))
        sk.Line(point1=(0.0, y_f), point2=(half_bf, y_f))
        sk.Line(point1=(-half_bf, -y_f), point2=(0.0, -y_f))
        sk.Line(point1=(0.0, -y_f), point2=(half_bf, -y_f))
        sk.Line(point1=(0.0, -y_f), point2=(0.0, y_f))
        p.BaseShellExtrude(sketch=sk, depth=l_tot)

    sec_flange = 'Sec_BeamFlange_%d' % idx
    sec_web = 'Sec_BeamWeb_%d' % idx
    _make_shell_section(m, sec_flange, tf_mm)
    _make_shell_section(m, sec_web, tw_mm)

    flange_pts = tuple(
        (face.pointOn[0],)
        for face in p.faces
        if abs(face.pointOn[0][0]) > 1.0
    )
    web_pts = tuple(
        (face.pointOn[0],)
        for face in p.faces
        if abs(face.pointOn[0][0]) <= 1.0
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
    if abs(btan) > 1e-4:
        inner_pts = []
        for edge in p.edges:
            pt = edge.pointOn[0]
            if abs(pt[2] - (-pt[1] * btan)) <= 2.0:
                inner_pts.append((pt,))
        inner_edges = p.edges.findAt(*inner_pts) if inner_pts else _edges_near_z(p, 0.0, tol=2.0)
        p.Set(edges=inner_edges, name='InnerEdgeSet')
    else:
        p.Set(edges=_edges_near_z(p, 0.0, tol=1.0), name='InnerEdgeSet')
    p.Set(edges=_edges_near_z(p, l_tot, tol=1.0), name='OuterEdgeSet')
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

    # Top-of-steel alignment rule (standard Chinese steel detailing):
    # All framing beams align their top flange top surface with the deepest beam (z_tos = +0.5*h_max).
    # For shallower beams:
    #   - 0 < delta_h <= 100 mm: taper bottom flange over 500 mm at column face to meet the
    #     shared bottom diaphragm.
    #   - delta_h > 100 mm: add a dedicated horizontal diaphragm inside the box column at the
    #     shallow beam's bottom flange.
    align_top = bool(geom.get('align_beam_tops', True))
    haunch_thresh_mm = float(geom.get('haunch_threshold_mm', 100.0))
    haunch_len_mm = float(geom.get('haunch_length_mm', 500.0))

    beam_depths = []
    beam_tf_max = dia_t_mm
    for idx, stub in enumerate(stubs):
        if idx in col_indices:
            continue
        dims = stub.get('dims_mm', {})
        b_h = float(dims.get('h', dims.get('od', 400.0)))
        b_tf = float(dims.get('tf', dims.get('tw', 12.0)))
        beam_depths.append((idx, b_h, b_tf))
        if b_tf > beam_tf_max:
            beam_tf_max = b_tf

    max_h = max((item[1] for item in beam_depths), default=400.0)
    max_tf_deep = max((item[2] for item in beam_depths if abs(item[1] - max_h) < 1.0), default=12.0)
    z_tos = 0.5 * max_h
    z_top_dia = z_tos - 0.5 * max_tf_deep
    z_bot_deep_dia = -0.5 * max_h + 0.5 * max_tf_deep

    beam_tf_only_max = max((item[2] for item in beam_depths), default=dia_t_mm)
    beam_dz_align = {}
    beam_haunch_drop = {}
    diaphragm_specs = []
    if top_col_idx is not None:
        diaphragm_specs.append(('Top', z_top_dia, max(dia_t_mm, beam_tf_max)))
    diaphragm_specs.append(('BotMain', z_bot_deep_dia, max(dia_t_mm, max_tf_deep)))

    for idx, b_h, b_tf in beam_depths:
        delta_h = max(0.0, max_h - b_h)
        if align_top and delta_h > 1.0:
            dz_align = 0.5 * delta_h
            beam_dz_align[idx] = dz_align
            if delta_h <= haunch_thresh_mm + 1e-6:
                # Taper bottom flange down by delta_h over 500 mm to meet the main bottom diaphragm
                beam_haunch_drop[idx] = delta_h
            else:
                # Add a dedicated internal diaphragm aligned with this shallow beam's bottom flange
                beam_haunch_drop[idx] = 0.0
                z_bot_shallow = dz_align - 0.5 * max(4.0, b_h - b_tf)
                if all(abs(z_bot_shallow - existing_z) > 20.0 for _, existing_z, _ in diaphragm_specs):
                    diaphragm_specs.append(('BotSub_%d' % idx, z_bot_shallow, max(dia_t_mm, b_tf)))
        else:
            beam_dz_align[idx] = 0.0
            beam_haunch_drop[idx] = 0.0

    use_solid = float(geom.get('use_solid_elements', 0.0)) >= 0.5
    col_half_h = max(col_half_h, 0.5 * max_h + 200.0)
    col_bot_h = col_half_h
    col_top_h = col_half_h if top_col_idx is not None else z_tos
    col_total_h = col_bot_h + col_top_h

    if use_solid:
        solid_col_mesh = max(18.0, min(35.0, min(col_x_mm, col_y_mm) / 12.0))
        p_col = _make_solid_box_column(
            m,
            part_name='BoxColumn',
            col_x_mm=col_x_mm,
            col_y_mm=col_y_mm,
            col_t_mm=col_t_mm,
            length_mm=col_total_h,
            mesh_size=solid_col_mesh,
        )
        col_inst = a.Instance(name='BoxColInst', part=p_col, dependent=ON)
        a.translate(instanceList=(col_inst.name,), vector=(0.0, 0.0, -col_bot_h))

        inner_x = max(10.0, col_x_mm - 2.0 * col_t_mm)
        inner_y = max(10.0, col_y_mm - 2.0 * col_t_mm)
        dia_tol = 4.0
        for tag, z_lvl, t_dia in diaphragm_specs:
            p_dia = _make_solid_diaphragm(m, 'Diaphragm_%s' % tag, inner_x, inner_y, t_dia, solid_col_mesh)
            d_inst = a.Instance(name='Dia%sInst' % tag, part=p_dia, dependent=ON)
            a.translate(instanceList=(d_inst.name,), vector=(0.0, 0.0, z_lvl - 0.5 * t_dia))
            m.Tie(
                name='Tie_Dia%s' % tag,
                main=col_inst.surfaces['PartSurf'],
                secondary=d_inst.surfaces['DiaPerimSurf'],
                positionToleranceMethod=SPECIFIED,
                positionTolerance=dia_tol,
                adjust=OFF,
                tieRotations=OFF,
            )

        if top_col_idx is None:
            p_cap = _make_solid_diaphragm(m, 'CapPlate', col_x_mm, col_y_mm, beam_tf_only_max, solid_col_mesh)
            p_cap.Surface(
                side1Faces=_faces_near_z(p_cap, 0.0, tol=max(1.0, 0.4 * beam_tf_only_max)),
                name='CapBotSurf',
            )
            cap_inst = a.Instance(name='CapPlateInst', part=p_cap, dependent=ON)
            a.translate(instanceList=(cap_inst.name,), vector=(0.0, 0.0, col_top_h))
            m.Tie(
                name='Tie_CapPlate',
                main=col_inst.surfaces['OuterFaceSurf'],
                secondary=cap_inst.surfaces['CapBotSurf'],
                positionToleranceMethod=SPECIFIED,
                positionTolerance=dia_tol,
                adjust=OFF,
                tieRotations=OFF,
            )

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

        for idx, stub in enumerate(stubs):
            if idx in col_indices:
                continue
            dims = stub.get('dims_mm', {})
            l_stub = float(stub.get('stub_length_mm', geom.get('stub_length_mm', 700.0)))
            h_mm = float(dims.get('h', 400.0))
            bf_mm = float(dims.get('bf', dims.get('b', 200.0)))
            beam_mesh = max(18.0, min(32.0, min(h_mm, bf_mm) / 8.0))
            p_beam = _make_solid_i_beam_part(
                m,
                'BeamStub_%d' % idx,
                dims,
                l_stub,
                beam_mesh,
                haunch_drop_mm=beam_haunch_drop.get(idx, 0.0),
                haunch_len_mm=haunch_len_mm,
            )
            inst = a.Instance(name='BeamInst_%d' % idx, part=p_beam, dependent=ON)
            d_vec = _normalize(stub['direction_global'])
            _orient_beam_part(a, inst, d_vec, stub.get('local_e2', (0.0, 0.0, 1.0)))

            tx = (0.5 * col_x_mm / abs(d_vec[0])) if abs(d_vec[0]) > 1e-6 else 1e9
            ty = (0.5 * col_y_mm / abs(d_vec[1])) if abs(d_vec[1]) > 1e-6 else 1e9
            r_start = min(tx, ty)
            if r_start > 1e6:
                r_start = 0.5 * min(col_x_mm, col_y_mm)

            dz_align = beam_dz_align.get(idx, 0.0)
            a.translate(
                instanceList=(inst.name,),
                vector=(r_start * d_vec[0], r_start * d_vec[1], r_start * d_vec[2] + dz_align),
            )
            beam_tie_tol = 4.0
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
        return

    p_col = _make_rect_shell_part(
        m,
        part_name='BoxColumn',
        sec_name='Sec_BoxColumn',
        x_mid=col_x_mid,
        y_mid=col_y_mid,
        length_mm=col_total_h,
        t_mm=col_t_mm,
        mesh_size=col_mesh,
    )
    col_inst = a.Instance(name='BoxColInst', part=p_col, dependent=ON)
    a.translate(instanceList=(col_inst.name,), vector=(0.0, 0.0, -col_bot_h))

    dia_tol = max(10.0, col_t_mm)
    for tag, z_lvl, t_dia in diaphragm_specs:
        p_dia = m.Part(name='Diaphragm_%s' % tag, dimensionality=THREE_D, type=DEFORMABLE_BODY)
        sk_dia = m.ConstrainedSketch(
            name='Sketch_Dia_%s' % tag,
            sheetSize=max(1000.0, max(col_x_mid, col_y_mid) * 4.0),
        )
        sk_dia.rectangle(
            point1=(-0.5 * col_x_mid, -0.5 * col_y_mid),
            point2=(0.5 * col_x_mid, 0.5 * col_y_mid),
        )
        p_dia.BaseShell(sketch=sk_dia)
        sec_dia_name = 'Sec_Dia_%s' % tag
        _make_shell_section(m, sec_dia_name, t_dia)
        _assign_shell_section(p_dia, p_dia.faces, sec_dia_name, set_name='DiaFaces')
        p_dia.Set(edges=p_dia.edges, name='DiaEdgeSet')
        _mesh_shell_part(p_dia, col_mesh)

        d_inst = a.Instance(name='Dia%sInst' % tag, part=p_dia, dependent=ON)
        a.translate(instanceList=(d_inst.name,), vector=(0.0, 0.0, z_lvl))
        m.Tie(
            name='Tie_Dia%s' % tag,
            main=col_inst.surfaces['PartSurf'],
            secondary=d_inst.sets['DiaEdgeSet'],
            positionToleranceMethod=SPECIFIED,
            positionTolerance=dia_tol,
            adjust=ON,
            tieRotations=ON,
        )

    if top_col_idx is None:
        p_cap = m.Part(name='CapPlate', dimensionality=THREE_D, type=DEFORMABLE_BODY)
        sk_cap = m.ConstrainedSketch(
            name='Sketch_CapPlate',
            sheetSize=max(1000.0, max(col_x_mm, col_y_mm) * 4.0),
        )
        sk_cap.rectangle(
            point1=(-0.5 * col_x_mm, -0.5 * col_y_mm),
            point2=(0.5 * col_x_mm, 0.5 * col_y_mm),
        )
        p_cap.BaseShell(sketch=sk_cap)
        _make_shell_section(m, 'Sec_CapPlate', beam_tf_only_max)
        _assign_shell_section(p_cap, p_cap.faces, 'Sec_CapPlate', set_name='CapFaces')
        p_cap.Set(edges=p_cap.edges, name='CapEdgeSet')
        _mesh_shell_part(p_cap, col_mesh)

        cap_inst = a.Instance(name='CapPlateInst', part=p_cap, dependent=ON)
        a.translate(instanceList=(cap_inst.name,), vector=(0.0, 0.0, col_top_h))
        m.Tie(
            name='Tie_CapPlate',
            main=col_inst.surfaces['PartSurf'],
            secondary=cap_inst.sets['CapEdgeSet'],
            positionToleranceMethod=SPECIFIED,
            positionTolerance=dia_tol,
            adjust=ON,
            tieRotations=ON,
        )

    rp_bindings = []
    if bot_col_idx is not None:
        rp_bindings.append({
            'stub_index': bot_col_idx,
            'stub': stubs[bot_col_idx],
            'rp_point': (0.0, 0.0, -col_bot_h),
            'edge_set': col_inst.sets['InnerEdgeSet'],
            'actual_arm_mm': col_bot_h,
        })
    if top_col_idx is not None:
        rp_bindings.append({
            'stub_index': top_col_idx,
            'stub': stubs[top_col_idx],
            'rp_point': (0.0, 0.0, col_top_h),
            'edge_set': col_inst.sets['OuterEdgeSet'],
            'actual_arm_mm': col_top_h,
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
            d_vec_pre = _normalize(stub['direction_global'])
            e2_pre = stub.get('local_e2', (0.0, 0.0, 1.0))
            e2_raw = e2_pre if _norm(e2_pre) > 1e-6 else (0.0, 0.0, 1.0)
            proj_y = (
                e2_raw[0] - _dot(e2_raw, d_vec_pre) * d_vec_pre[0],
                e2_raw[1] - _dot(e2_raw, d_vec_pre) * d_vec_pre[1],
                e2_raw[2] - _dot(e2_raw, d_vec_pre) * d_vec_pre[2],
            )
            u_y_pre = _normalize(proj_y) if _norm(proj_y) > 1e-6 else (0.0, 0.0, 1.0)
            horiz_norm = math.sqrt(d_vec_pre[0] ** 2 + d_vec_pre[1] ** 2)
            if horiz_norm > 1e-6:
                u_h = (d_vec_pre[0] / horiz_norm, d_vec_pre[1] / horiz_norm, 0.0)
                bevel_tan = _dot(u_y_pre, u_h) / max(1e-6, _dot(d_vec_pre, u_h))
            else:
                bevel_tan = 0.0
            p_beam = _make_i_beam_part(
                m,
                'BeamStub_%d' % idx,
                idx,
                dims,
                l_stub,
                beam_mesh,
                haunch_drop_mm=beam_haunch_drop.get(idx, 0.0),
                haunch_len_mm=haunch_len_mm,
                bevel_tan=bevel_tan,
            )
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

        dz_align = beam_dz_align.get(idx, 0.0)
        a.translate(
            instanceList=(inst.name,),
            vector=(r_start * d_vec[0], r_start * d_vec[1], r_start * d_vec[2] + dz_align),
        )

        # Account for sloped beams (e.g. roof rafters) whose end plane is perpendicular to
        # the sloped axis rather than vertical, creating a 0.5*h*sin(theta) flange offset.
        beam_h_for_tol = float(dims.get('h', dims.get('od', 400.0)))
        beam_b_for_tol = float(dims.get('bf', dims.get('b', dims.get('od', 200.0))))
        slope_offset = 0.5 * beam_h_for_tol * abs(d_vec[2]) + 0.5 * beam_b_for_tol * abs(d_vec[2])
        beam_tie_tol = max(25.0, slope_offset + col_t_mm + 20.0)

        m.Tie(
            name='Tie_Beam_%d' % idx,
            main=col_inst.surfaces['PartSurf'],
            secondary=inst.sets['InnerEdgeSet'],
            positionToleranceMethod=SPECIFIED,
            positionTolerance=beam_tie_tol,
            adjust=ON,
            tieRotations=ON,
        )

        end_dist = r_start + l_stub
        rp_bindings.append({
            'stub_index': idx,
            'stub': stub,
            'rp_point': (end_dist * d_vec[0], end_dist * d_vec[1], end_dist * d_vec[2] + dz_align),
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
