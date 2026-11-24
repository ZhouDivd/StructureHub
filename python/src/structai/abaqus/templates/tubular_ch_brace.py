"""Abaqus 2025 Python 3.10 template generator for tubular chord-brace joints."""

from __future__ import annotations

from structai.abaqus.templates import build_abaqus_script

_BODY = '''def _find_chord_pair(stubs):
    best_pair = None
    best_score = (-1, -1.0)
    n = len(stubs)
    for i in range(n):
        d_i = _normalize(stubs[i]['direction_global'])
        od_i = float(stubs[i].get('dims_mm', {}).get('od', 0.0))
        role_i = str(stubs[i].get('role', '')).lower()
        for j in range(i + 1, n):
            d_j = _normalize(stubs[j]['direction_global'])
            if _dot(d_i, d_j) < -0.95:
                od_j = float(stubs[j].get('dims_mm', {}).get('od', 0.0))
                role_j = str(stubs[j].get('role', '')).lower()
                role_score = 1 if ('chord' in (role_i, role_j) or 'beam' in (role_i, role_j)) else 0
                score = (role_score, od_i + od_j)
                if score > best_score:
                    best_score = score
                    best_pair = (i, j)
    return best_pair


def _brace_basis_and_saddle_morph(p_stub, u_chord, d_vec, r_chord, r_start, l_stub):
    """Orient brace local axes and morph mesh along Z so InnerEdgeSet sits on chord cylinder."""
    sin_theta = _norm(_cross(u_chord, d_vec))
    if sin_theta <= 0.2:
        return (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), d_vec

    u_z = d_vec
    u_x = _normalize(_cross(u_chord, u_z))
    u_y = _normalize(_cross(u_z, u_x))
    u_perp = _normalize(_cross(u_chord, u_x))
    if _dot(u_z, u_perp) < 0.0:
        u_perp = (-u_perp[0], -u_perp[1], -u_perp[2])

    dz_perp = _dot(u_z, u_perp)
    dy_perp = _dot(u_y, u_perp)

    for nd in p_stub.nodes:
        x, y, z = nd.coordinates
        p_perp_target = math.sqrt(max(0.0, r_chord * r_chord - x * x))
        z_total_target = (p_perp_target - y * dy_perp) / dz_perp
        z_offset = max(-0.4 * l_stub, min(0.4 * l_stub, z_total_target - r_start))
        w = max(0.0, 1.0 - z / l_stub)
        z_new = z + z_offset * w
        p_stub.editNode(nodes=(nd,), coordinate3=z_new)

    return u_x, u_y, u_z


def build_tubular_ch_brace():
    with open(SPEC_JSON_PATH, 'r', encoding='utf-8') as f:
        spec = json.load(f)

    m = _create_base_model(spec)
    a = m.rootAssembly
    geom = spec.get('geometry_params_mm', {})
    stubs = spec.get('stubs', [])

    chord_od = float(geom.get('chord_od_mm', 168.0))
    chord_tw = float(geom.get('chord_tw_mm', 8.0))
    chord_half_len = float(geom.get('chord_half_length_mm', 600.0))
    r_chord = 0.5 * max(1.0, chord_od - chord_tw)
    chord_len = 2.0 * chord_half_len
    chord_mesh = max(10.0, min(30.0, chord_od / 12.0))

    pair = _find_chord_pair(stubs)
    chord_indices = set()
    pos_chord_idx = None
    neg_chord_idx = None

    if pair is not None:
        i, j = pair
        d_i = _normalize(stubs[i]['direction_global'])
        d_j = _normalize(stubs[j]['direction_global'])
        u_chord = _normalize((d_i[0] - d_j[0], d_i[1] - d_j[1], d_i[2] - d_j[2]))
        pos_chord_idx = i
        neg_chord_idx = j
        chord_indices = set([i, j])
    else:
        u_chord = (1.0, 0.0, 0.0)
        for idx, stub in enumerate(stubs):
            if str(stub.get('role', '')).lower() == 'chord':
                u_chord = _normalize(stub['direction_global'])
                pos_chord_idx = idx
                chord_indices = set([idx])
                break

    p_chord = _make_pipe_part(
        m,
        part_name='MainChord',
        sec_name='Sec_MainChord',
        radius_mm=r_chord,
        length_mm=chord_len,
        thickness_mm=chord_tw,
        mesh_size=chord_mesh,
    )
    chord_inst = a.Instance(name='MainChordInst', part=p_chord, dependent=ON)
    neg_shift = (
        -chord_half_len * u_chord[0],
        -chord_half_len * u_chord[1],
        -chord_half_len * u_chord[2],
    )
    _orient_and_translate_z_part(a, chord_inst, u_chord, neg_shift)

    rp_bindings = []
    if pos_chord_idx is not None:
        rp_bindings.append({
            'stub_index': pos_chord_idx,
            'stub': stubs[pos_chord_idx],
            'rp_point': (
                chord_half_len * u_chord[0],
                chord_half_len * u_chord[1],
                chord_half_len * u_chord[2],
            ),
            'edge_set': chord_inst.sets['OuterEdgeSet'],
            'actual_arm_mm': chord_half_len,
        })
    if neg_chord_idx is not None:
        rp_bindings.append({
            'stub_index': neg_chord_idx,
            'stub': stubs[neg_chord_idx],
            'rp_point': neg_shift,
            'edge_set': chord_inst.sets['InnerEdgeSet'],
            'actual_arm_mm': chord_half_len,
        })

    for idx, stub in enumerate(stubs):
        if idx in chord_indices:
            continue
        dims = stub.get('dims_mm', {})
        od_mm = float(dims.get('od', 114.0))
        tw_mm = float(dims.get('tw', 6.0))
        r_stub = 0.5 * max(1.0, od_mm - tw_mm)
        l_stub = float(stub.get('stub_length_mm', geom.get('stub_length_mm', 400.0)))
        stub_mesh = max(6.0, min(20.0, od_mm / 8.0))

        p_stub = _make_pipe_part(
            m,
            part_name='BraceStub_%d' % idx,
            sec_name='Sec_Brace_%d' % idx,
            radius_mm=r_stub,
            length_mm=l_stub,
            thickness_mm=tw_mm,
            mesh_size=stub_mesh,
        )
        d_vec = _normalize(stub['direction_global'])
        sin_theta = _norm(_cross(d_vec, u_chord))
        r_start = r_chord / max(0.35, sin_theta) if sin_theta > 0.2 else r_chord
        u_x, u_y, u_z = _brace_basis_and_saddle_morph(
            p_stub, u_chord, d_vec, r_chord, r_start, l_stub
        )

        inst = a.Instance(name='BraceInst_%d' % idx, part=p_stub, dependent=ON)
        if sin_theta > 0.2:
            axis, angle_deg = _rot_matrix_to_axis_angle(u_x, u_y, u_z)
            if angle_deg > 1e-4:
                a.rotate(
                    instanceList=(inst.name,),
                    axisPoint=(0.0, 0.0, 0.0),
                    axisDirection=axis,
                    angle=angle_deg,
                )
            a.translate(
                instanceList=(inst.name,),
                vector=(r_start * d_vec[0], r_start * d_vec[1], r_start * d_vec[2]),
            )
        else:
            t_vec = (r_start * d_vec[0], r_start * d_vec[1], r_start * d_vec[2])
            _orient_and_translate_z_part(a, inst, d_vec, t_vec)

        m.Tie(
            name='Tie_Brace_%d' % idx,
            main=chord_inst.surfaces['PartSurf'],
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
    _apply_bc_and_loads(m, a, spec, rp_bindings, chord_inst.surfaces['PartSurf'])
    _submit_job(JOB_NAME, NUM_CPUS)


build_tubular_ch_brace()
'''


def generate_abaqus_script(spec_json_path: str, job_name: str, num_cpus: int = 2) -> str:
    """Generate a self-contained Abaqus 2025 Python 3.10 script for a tubular chord-brace joint."""
    return build_abaqus_script(
        spec_json_path=spec_json_path,
        job_name=job_name,
        num_cpus=num_cpus,
        body_code=_BODY,
    )
