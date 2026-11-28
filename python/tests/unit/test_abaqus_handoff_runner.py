"""Unit tests for Abaqus M3 handoff, JGJ 7 checks, ODB->VTU exporter, and runner."""

from __future__ import annotations

import ast
import math
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import pyvista as pv

from structai.abaqus import (
    AbaqusJointRunner,
    AbaqusResultSummary,
    AbaqusRunResult,
    JointType,
    compare_abaqus_vs_jgj7,
    csi_end_forces_on_joint,
    extract_joint_handoff,
    find_abaqus_executable,
    format_jgj7_markdown,
    generate_odb_export_script,
    jgj7_sphere_capacity,
    load_abaqus_result_summary,
    load_handoff_spec,
    sanitize_ascii_job_name,
    save_handoff_spec,
    select_critical_joint,
    write_ascii_vtu,
)
from structai.usm import (
    Combination,
    LoadPattern,
    Loads,
    Material,
    Member,
    MemberForceResult,
    Meta,
    Node,
    PointLoad,
    Section,
    UsmModel,
    UsmResults,
    compute_csi_axes,
)


def _build_space_truss_usm() -> UsmModel:
    """Build a 3D 5-member welded-hollow-sphere joint with exact Combo equilibrium."""
    p_c = (2.0, 3.0, 4.0)
    nodes = [
        Node(id="N_C", xyz=p_c),
        Node(id="N1", xyz=(5.0, 3.0, 4.0), restraint=(True, True, True, False, False, False)),
        Node(id="N2", xyz=(-1.0, 3.0, 4.0), restraint=(True, True, True, False, False, False)),
        Node(id="N3", xyz=(2.0, 6.0, 4.0), restraint=(True, True, True, False, False, False)),
        Node(id="N4", xyz=(4.0, 5.0, 6.0), restraint=(True, True, True, False, False, False)),
        Node(id="N5", xyz=(0.0, 1.0, 7.0), restraint=(True, True, True, False, False, False)),
    ]
    node_xyz = {n.id: n.xyz for n in nodes}

    member_specs = [
        ("M1", "N_C", "N1", 120.0),
        ("M2", "N2", "N_C", -80.0),
        ("M3", "N_C", "N3", 50.0),
        ("M4", "N_C", "N4", -150.0),
        ("M5", "N5", "N_C", 90.0),
    ]

    members: list[Member] = []
    mf_uls: dict[str, MemberForceResult] = {}
    sum_f_on_joint_kn = np.zeros(3, dtype=np.float64)

    for mid, ni, nj, p_kn in member_specs:
        pi = np.asarray(node_xyz[ni], dtype=np.float64)
        pj = np.asarray(node_xyz[nj], dtype=np.float64)
        axes = compute_csi_axes(tuple(pi), tuple(pj))
        members.append(
            Member(
                id=mid,
                i_node=ni,
                j_node=nj,
                section_id="PIPE_89x6",
                role="truss",
                local_axes=axes,
            )
        )
        length = float(np.linalg.norm(pj - pi))
        mf_uls[mid] = MemberForceResult(
            stations=[0.0, length],
            p=[p_kn, p_kn],
            v2=[0.0, 0.0],
            v3=[0.0, 0.0],
            t=[0.0, 0.0],
            m2=[0.0, 0.0],
            m3=[0.0, 0.0],
        )
        e1 = np.asarray(axes.e1, dtype=np.float64)
        dir_out = e1 if ni == "N_C" else -e1
        sum_f_on_joint_kn += p_kn * dir_out

    # External point load balances member forces under ULS = 1.3*DEAD + 1.5*LIVE
    f_ext_kn = -sum_f_on_joint_kn
    f_dead_kn = 0.5 * f_ext_kn / 1.3
    f_live_kn = 0.5 * f_ext_kn / 1.5

    return UsmModel(
        meta=Meta(project="SpaceTrussTest", source="pytest"),
        materials=[
            Material(id="Q355", type="steel", grade="Q355B", e=2.06e8, nu=0.3, density=78.5, fy=355000.0)
        ],
        sections=[
            Section(
                id="PIPE_89x6",
                shape="pipe",
                dims={"od": 0.089, "tw": 0.006},
                material_id="Q355",
            )
        ],
        nodes=nodes,
        members=members,
        load_patterns=[
            LoadPattern(id="DEAD", type="dead", self_weight_factor=0.0),
            LoadPattern(id="LIVE", type="live", self_weight_factor=0.0),
        ],
        loads=Loads(
            point=[
                PointLoad(
                    node_id="N_C",
                    pattern="DEAD",
                    forces=(float(f_dead_kn[0]), float(f_dead_kn[1]), float(f_dead_kn[2]), 0.0, 0.0, 0.0),
                ),
                PointLoad(
                    node_id="N_C",
                    pattern="LIVE",
                    forces=(float(f_live_kn[0]), float(f_live_kn[1]), float(f_live_kn[2]), 0.0, 0.0, 0.0),
                ),
            ]
        ),
        combinations=[Combination(id="ULS_1.3D_1.5L", factors={"DEAD": 1.3, "LIVE": 1.5})],
        results=UsmResults(member_forces={"ULS_1.3D_1.5L": mf_uls}),
    )


def _build_frame_joint_with_offsets_usm() -> UsmModel:
    """Build a 3D beam-column joint with rigid end offsets and dM3/dx=-V2 gradient."""
    nodes = [
        Node(id="N_BOT", xyz=(0.0, 0.0, 0.0), restraint=(True, True, True, True, True, True)),
        Node(id="J0", xyz=(0.0, 0.0, 3.6)),
        Node(id="N_TOP", xyz=(0.0, 0.0, 7.2), restraint=(True, True, True, True, True, True)),
        Node(id="N_RIGHT", xyz=(6.0, 0.0, 3.6), restraint=(True, True, True, True, True, True)),
    ]
    axes_c1 = compute_csi_axes((0.0, 0.0, 0.0), (0.0, 0.0, 3.6))
    axes_c2 = compute_csi_axes((0.0, 0.0, 3.6), (0.0, 0.0, 7.2))
    axes_b1 = compute_csi_axes((0.0, 0.0, 3.6), (6.0, 0.0, 3.6))

    # Beam B1 (6.0 m) has rigid offsets: stations = [0.25, 5.75]
    b1_p = -30.0
    b1_v2 = -40.0
    b1_v3 = 15.0
    b1_t = 8.0
    b1_m2_i = 10.0
    b1_m3_i = 120.0
    dx = 5.75 - 0.25
    b1_m2_j = b1_m2_i - b1_v3 * dx
    b1_m3_j = b1_m3_i - b1_v2 * dx

    # Lower column C1 (j-end at J0 with 0.20 m offset -> station 3.40 m)
    c1_p, c1_v2, c1_v3, c1_t, c1_m2, c1_m3 = -450.0, 22.0, -14.0, 3.0, 18.0, -45.0

    # Compute joint forces/moments contributed by B1 and C1 at J0
    f_b1_n, m_b1_nmm = csi_end_forces_on_joint(
        b1_p,
        b1_v2,
        b1_v3,
        b1_t,
        b1_m2_i,
        b1_m3_i,
        "i",
        np.asarray(axes_b1.e1),
        np.asarray(axes_b1.e2),
        np.asarray(axes_b1.e3),
        station_offset_m=0.25 * np.asarray(axes_b1.e1),
    )
    f_c1_n, m_c1_nmm = csi_end_forces_on_joint(
        c1_p,
        c1_v2,
        c1_v3,
        c1_t,
        c1_m2,
        c1_m3,
        "j",
        np.asarray(axes_c1.e1),
        np.asarray(axes_c1.e2),
        np.asarray(axes_c1.e3),
        station_offset_m=-0.20 * np.asarray(axes_c1.e1),
    )

    # Upper column C2 (i-end at J0 with 0.20 m offset -> station 0.20 m) must balance C1 + B1
    f_c2_req_kn = -(f_b1_n + f_c1_n) / 1000.0
    m_c2_req_at_j0_knm = -(m_b1_nmm + m_c1_nmm) / 1.0e6
    e1_c2 = np.asarray(axes_c2.e1)
    e2_c2 = np.asarray(axes_c2.e2)
    e3_c2 = np.asarray(axes_c2.e3)
    # m_joint = m_sta + r_offset x f -> m_sta = m_joint - r_offset x f
    m_c2_sta_knm = m_c2_req_at_j0_knm - np.cross(0.20 * e1_c2, f_c2_req_kn)

    c2_p = float(np.dot(f_c2_req_kn, e1_c2))
    c2_v2 = float(np.dot(f_c2_req_kn, e2_c2))
    c2_v3 = float(np.dot(f_c2_req_kn, e3_c2))
    c2_t = float(np.dot(m_c2_sta_knm, e1_c2))
    c2_m2 = -float(np.dot(m_c2_sta_knm, e2_c2))
    c2_m3 = float(np.dot(m_c2_sta_knm, e3_c2))

    mf_uls = {
        "B1": MemberForceResult(
            stations=[0.25, 5.75],
            p=[b1_p, b1_p],
            v2=[b1_v2, b1_v2],
            v3=[b1_v3, b1_v3],
            t=[b1_t, b1_t],
            m2=[b1_m2_i, b1_m2_j],
            m3=[b1_m3_i, b1_m3_j],
        ),
        "C1": MemberForceResult(
            stations=[0.0, 3.40],
            p=[c1_p, c1_p],
            v2=[c1_v2, c1_v2],
            v3=[c1_v3, c1_v3],
            t=[c1_t, c1_t],
            m2=[c1_m2, c1_m2],
            m3=[c1_m3, c1_m3],
        ),
        "C2": MemberForceResult(
            stations=[0.20, 3.60],
            p=[c2_p, c2_p],
            v2=[c2_v2, c2_v2],
            v3=[c2_v3, c2_v3],
            t=[c2_t, c2_t],
            m2=[c2_m2, c2_m2],
            m3=[c2_m3, c2_m3],
        ),
    }

    return UsmModel(
        meta=Meta(project="FrameOffsetTest", source="pytest"),
        materials=[
            Material(id="Q355", type="steel", grade="Q355B", e=2.06e8, nu=0.3, density=78.5, fy=355000.0)
        ],
        sections=[
            Section(
                id="BOX_400x400x16",
                shape="box",
                dims={"b": 0.40, "h": 0.40, "tf": 0.016, "tw": 0.016},
                material_id="Q355",
            ),
            Section(
                id="H_500x200x10x16",
                shape="i_section",
                dims={"h": 0.50, "bf": 0.20, "tw": 0.010, "tf": 0.016},
                material_id="Q355",
            ),
        ],
        nodes=nodes,
        members=[
            Member(
                id="C1",
                i_node="N_BOT",
                j_node="J0",
                section_id="BOX_400x400x16",
                role="column",
                local_axes=axes_c1,
            ),
            Member(
                id="C2",
                i_node="J0",
                j_node="N_TOP",
                section_id="BOX_400x400x16",
                role="column",
                local_axes=axes_c2,
            ),
            Member(
                id="B1",
                i_node="J0",
                j_node="N_RIGHT",
                section_id="H_500x200x10x16",
                role="beam",
                local_axes=axes_b1,
            ),
        ],
        load_patterns=[LoadPattern(id="DEAD", type="dead", self_weight_factor=0.0)],
        combinations=[Combination(id="ULS_1.3D_1.5L", factors={"DEAD": 1.3})],
        results=UsmResults(member_forces={"ULS_1.3D_1.5L": mf_uls}),
    )


def test_space_truss_handoff_equilibrium_and_roundtrip(tmp_path: Path) -> None:
    model = _build_space_truss_usm()
    spec = extract_joint_handoff(model, "N_C", "ULS_1.3D_1.5L")

    assert spec.joint_type == JointType.WELDED_HOLLOW_SPHERE
    assert spec.unit_system == "N-mm-MPa"
    assert spec.equilibrium.is_balanced is True
    assert spec.equilibrium.residual_force_ratio < 1e-12
    assert spec.equilibrium.residual_moment_ratio < 1e-12
    assert len(spec.stubs) == 5

    # Statically equivalent stub-end loads must transfer back to the exact joint load
    for stub in spec.stubs:
        r_rp = stub.stub_length_mm * np.asarray(stub.direction_global, dtype=np.float64)
        f_rp = np.asarray(stub.force_at_stub_end_N, dtype=np.float64)
        m_rp = np.asarray(stub.moment_at_stub_end_Nmm, dtype=np.float64)
        m_reconstructed = m_rp + np.cross(r_rp, f_rp)
        np.testing.assert_allclose(
            m_reconstructed,
            np.asarray(stub.moment_on_joint_global_Nmm, dtype=np.float64),
            atol=1e-7,
        )

    json_path = tmp_path / "handoff_spec.json"
    save_handoff_spec(spec, json_path)
    reloaded = load_handoff_spec(json_path)
    assert reloaded == spec


def test_frame_joint_rigid_offsets_and_shear_moment_gradient() -> None:
    model = _build_frame_joint_with_offsets_usm()

    # Verify dM3/dx = -V2 and dM2/dx = -V3 along the 6.0 m beam with stations=[0.25, 5.75]
    b1_mf = model.results.member_forces["ULS_1.3D_1.5L"]["B1"]
    axes_b1 = compute_csi_axes((0.0, 0.0, 3.6), (6.0, 0.0, 3.6))
    e1 = np.asarray(axes_b1.e1)
    e2 = np.asarray(axes_b1.e2)
    e3 = np.asarray(axes_b1.e3)
    f_i, m_i = csi_end_forces_on_joint(
        b1_mf.p[0], b1_mf.v2[0], b1_mf.v3[0], b1_mf.t[0], b1_mf.m2[0], b1_mf.m3[0],
        "i", e1, e2, e3, station_offset_m=0.25 * e1,
    )
    f_j, m_j = csi_end_forces_on_joint(
        b1_mf.p[1], b1_mf.v2[1], b1_mf.v3[1], b1_mf.t[1], b1_mf.m2[1], b1_mf.m3[1],
        "j", e1, e2, e3, station_offset_m=5.75 * e1,
    )
    np.testing.assert_allclose(f_i + f_j, np.zeros(3), atol=1e-9)
    np.testing.assert_allclose(m_i + m_j, np.zeros(3), atol=1e-6)

    spec = extract_joint_handoff(model, "J0", "ULS_1.3D_1.5L")
    assert spec.joint_type == JointType.BEAM_COLUMN_BOX
    assert spec.anchor_stub_member_id == "C1"
    assert spec.equilibrium.is_balanced is True
    assert spec.equilibrium.residual_force_ratio < 1e-12
    assert spec.equilibrium.residual_moment_ratio < 1e-12


def test_select_critical_joint_prefers_unrestrained() -> None:
    truss = _build_space_truss_usm()
    assert select_critical_joint(truss, "ULS_1.3D_1.5L", prefer_unrestrained=True) == "N_C"

    frame = _build_frame_joint_with_offsets_usm()
    assert select_critical_joint(frame, "ULS_1.3D_1.5L", prefer_unrestrained=True) == "J0"

    # Without prefer_unrestrained, restrained degree-1 nodes aren't picked over degree-3 J0
    assert select_critical_joint(frame, "ULS_1.3D_1.5L", prefer_unrestrained=False) == "J0"


def test_jgj7_sphere_capacity_and_comparison() -> None:
    d_mm = 400.0
    t_mm = 12.0
    od_mm = 114.0
    tw_mm = 6.0
    f_mpa = 305.0

    cap_unrib = jgj7_sphere_capacity(
        d_mm, t_mm, od_mm, pipe_tw_mm=tw_mm, f_design_mpa=f_mpa, has_rib=False
    )
    expected_nc = (0.29 + 0.54 * od_mm / d_mm) * math.pi * t_mm * od_mm * f_mpa / 1000.0
    expected_nt = 0.60 * math.pi * t_mm * od_mm * f_mpa / 1000.0

    assert cap_unrib.eta_c == 1.0
    assert cap_unrib.eta_t == 1.0
    assert cap_unrib.nc_kn == pytest.approx(expected_nc, rel=1e-12)
    assert cap_unrib.nt_kn == pytest.approx(expected_nt, rel=1e-12)
    assert cap_unrib.geometry_ok is True
    assert cap_unrib.geometry_warnings == []

    cap_rib = jgj7_sphere_capacity(
        d_mm, t_mm, od_mm, pipe_tw_mm=tw_mm, f_design_mpa=f_mpa, has_rib=True
    )
    assert cap_rib.eta_c == 1.4
    assert cap_rib.eta_t == 1.1
    assert cap_rib.nc_kn == pytest.approx(1.4 * expected_nc, rel=1e-12)
    assert cap_rib.nt_kn == pytest.approx(1.1 * expected_nt, rel=1e-12)

    cap_bad = jgj7_sphere_capacity(100.0, 5.0, 60.0, pipe_tw_mm=4.0, f_design_mpa=305.0)
    assert cap_bad.geometry_ok is False
    assert len(cap_bad.geometry_warnings) == 4

    model = _build_space_truss_usm()
    spec = extract_joint_handoff(model, "N_C", "ULS_1.3D_1.5L")
    report = compare_abaqus_vs_jgj7(
        spec,
        {
            "max_mises_mpa": 213.0,
            "max_peeq": 0.0012,
            "max_disp_mm": 0.48,
            "converged": True,
        },
    )
    assert report.controlling_member_id == "M4"
    assert report.abaqus_max_mises_mpa == pytest.approx(213.0)
    assert report.abaqus_stress_ratio == pytest.approx(213.0 / 355.0, rel=1e-9)
    assert report.converged is True
    md = format_jgj7_markdown(report)
    assert "M4" in md
    assert "213.00 MPa" in md


def test_write_ascii_vtu_pyvista_roundtrip(tmp_path: Path) -> None:
    points = [
        (0.0, 0.0, 0.0),
        (10.0, 0.0, 0.0),
        (10.0, 10.0, 0.0),
        (0.0, 10.0, 0.0),
        (20.0, 0.0, 0.0),
        (20.0, 10.0, 0.0),
    ]
    cells = [
        [0, 1, 2, 3],
        [1, 4, 5, 2],
    ]
    cell_types = [9, 9]
    u_mm = [
        (0.0, 0.0, 0.0),
        (0.1, -0.2, 0.3),
        (0.2, -0.4, 0.6),
        (0.0, 0.0, 0.1),
        (0.5, -0.1, 0.2),
        (0.6, -0.3, 0.4),
    ]
    pt_mises = [10.0, 120.0, 150.0, 40.0, 180.0, 200.0]
    cell_mises = [80.0, 162.5]
    cell_peeq = [0.0, 0.0025]

    vtu_path = write_ascii_vtu(
        tmp_path / "test_mesh.vtu",
        points=points,
        cells=cells,
        cell_types=cell_types,
        point_data={"U_mm": u_mm, "Mises_MPa": pt_mises},
        cell_data={"Mises_MPa": cell_mises, "PEEQ": cell_peeq},
    )

    grid = pv.read(str(vtu_path))
    assert grid.n_points == 6
    assert grid.n_cells == 2
    np.testing.assert_allclose(grid.points, np.asarray(points), atol=1e-9)
    np.testing.assert_array_equal(grid.celltypes, np.asarray(cell_types))
    np.testing.assert_allclose(grid.point_data["U_mm"], np.asarray(u_mm), atol=1e-9)
    np.testing.assert_allclose(grid.point_data["Mises_MPa"], np.asarray(pt_mises), atol=1e-9)
    np.testing.assert_allclose(grid.cell_data["Mises_MPa"], np.asarray(cell_mises), atol=1e-9)
    np.testing.assert_allclose(grid.cell_data["PEEQ"], np.asarray(cell_peeq), atol=1e-9)
    assert grid.get_cell(0).point_ids == [0, 1, 2, 3]
    assert grid.get_cell(1).point_ids == [1, 4, 5, 2]


def test_generate_odb_export_script_is_valid_ascii_python310() -> None:
    script = generate_odb_export_script(
        r"C:\Temp\structai_abaqus\N_C\N_C.odb",
        r"C:\Temp\structai_abaqus\N_C\N_C.vtu",
        r"C:\Temp\structai_abaqus\N_C\N_C_summary.json",
        fy_mpa=355.0,
    )
    assert script.isascii()
    tree = ast.parse(script)

    imported_modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported_modules.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported_modules.add(node.module.split(".")[0])

    assert "odbAccess" in imported_modules
    assert "structai" not in imported_modules
    assert "numpy" not in imported_modules


def test_sanitize_job_name_and_find_executable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    long_raw = "节点-N_C/ULS 1.3D+1.5L#extra_long_suffix_1234567890"
    safe = sanitize_ascii_job_name(long_raw)
    assert safe.isascii()
    assert len(safe) <= 38
    assert all(ch.isalnum() or ch == "_" for ch in safe)

    assert sanitize_ascii_job_name("中文名称") == "structai_joint"

    fake_exe = tmp_path / "abq2025.bat"
    fake_exe.write_text("@echo off\n", encoding="ascii")
    assert find_abaqus_executable(fake_exe) == fake_exe

    monkeypatch.setenv("STRUCTAI_ABAQUS_EXE", str(fake_exe))
    assert find_abaqus_executable() == fake_exe

    with pytest.raises(FileNotFoundError):
        find_abaqus_executable(tmp_path / "nonexistent_abq.bat")


def test_abaqus_joint_runner_mocked_execution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    model = _build_space_truss_usm()
    spec = extract_joint_handoff(model, "N_C", "ULS_1.3D_1.5L")

    fake_exe = tmp_path / "abq2025.bat"
    fake_exe.write_text("@echo off\n", encoding="ascii")
    staging_root = tmp_path / "staging"
    output_dir = tmp_path / "out"

    recorded_cmds: list[list[str]] = []

    def fake_subprocess_run(cmd: list[str], **kwargs) -> SimpleNamespace:
        recorded_cmds.append(list(cmd))
        cwd = Path(kwargs["cwd"])
        assert kwargs.get("stdin") is not None

        if len(cmd) >= 2 and cmd[1] == "cae":
            # Verify generated Abaqus CAE script is valid ASCII Python
            run_py = cwd / "run_joint.py"
            assert run_py.is_file()
            txt = run_py.read_text(encoding="ascii")
            ast.parse(txt)

            job = sanitize_ascii_job_name("N_C_ULS_1.3D_1.5L")
            (cwd / f"{job}.odb").write_bytes(b"FAKE_ODB")
            (cwd / f"{job}.sta").write_text(
                " 1 1 1 0 1 1 1.000 1.000 1.000\n"
                " THE ANALYSIS HAS COMPLETED SUCCESSFULLY\n",
                encoding="ascii",
            )
            return SimpleNamespace(returncode=0, stdout="Abaqus CAE OK\n", stderr="")

        if len(cmd) >= 2 and cmd[1] == "python":
            exp_py = cwd / "export_odb.py"
            assert exp_py.is_file()
            ast.parse(exp_py.read_text(encoding="ascii"))

            job = sanitize_ascii_job_name("N_C_ULS_1.3D_1.5L")
            write_ascii_vtu(
                cwd / f"{job}.vtu",
                points=[(0.0, 0.0, 0.0), (100.0, 0.0, 0.0), (100.0, 100.0, 0.0), (0.0, 100.0, 0.0)],
                cells=[[0, 1, 2, 3]],
                cell_types=[9],
                point_data={
                    "U_mm": [(0.0, 0.0, 0.0), (0.2, 0.0, 0.0), (0.2, 0.1, 0.0), (0.0, 0.1, 0.0)],
                    "Mises_MPa": [120.0, 185.0, 185.0, 120.0],
                },
                cell_data={"Mises_MPa": [185.0], "PEEQ": [0.0005]},
            )
            summary = AbaqusResultSummary(
                job_name=job,
                step_name="LoadStep",
                frame_index=1,
                converged=True,
                node_count=4,
                element_count=1,
                max_mises_mpa=185.0,
                max_peeq=0.0005,
                max_disp_mm=0.2236,
                yield_stress_mpa=355.0,
                stress_utilization=185.0 / 355.0,
                element_types=["S4R"],
            )
            (cwd / f"{job}_summary.json").write_text(
                summary.model_dump_json(indent=2), encoding="utf-8"
            )
            return SimpleNamespace(returncode=0, stdout="Export OK\n", stderr="")

        raise AssertionError(f"Unexpected subprocess command: {cmd}")

    monkeypatch.setattr("structai.abaqus.runner.subprocess.run", fake_subprocess_run)

    runner = AbaqusJointRunner(
        abaqus_exe=fake_exe,
        staging_root=staging_root,
        num_cpus=2,
        timeout_s=120,
        keep_odb=False,
    )
    result = runner.run(spec, output_dir)

    assert isinstance(result, AbaqusRunResult)
    assert len(recorded_cmds) == 2
    assert recorded_cmds[0][1:] == ["cae", "noGUI=run_joint.py"]
    assert recorded_cmds[1][1:] == ["python", "export_odb.py"]
    assert Path(result.staging_dir).name.isascii()
    assert Path(result.vtu_path).is_file()
    assert Path(result.summary_path).is_file()
    assert Path(result.handoff_path).is_file()
    assert result.converged is True
    assert result.jgj7_report is not None
    assert result.jgj7_report.abaqus_max_mises_mpa == pytest.approx(185.0)
    assert load_abaqus_result_summary(result.summary_path).max_mises_mpa == pytest.approx(185.0)

    # Read back output VTU via PyVista
    grid = pv.read(result.vtu_path)
    assert grid.n_cells == 1
    assert float(np.max(grid.cell_data["Mises_MPa"])) == pytest.approx(185.0)

    # Verify failure diagnostics when Abaqus solver fails
    def failing_run(cmd: list[str], **kwargs) -> SimpleNamespace:
        cwd = Path(kwargs["cwd"])
        job = sanitize_ascii_job_name("FailJob")
        (cwd / f"{job}.msg").write_text("***ERROR: TOO MANY ATTEMPTS MADE\n", encoding="ascii")
        return SimpleNamespace(returncode=1, stdout="Solver aborted\n", stderr="")

    monkeypatch.setattr("structai.abaqus.runner.subprocess.run", failing_run)
    with pytest.raises(RuntimeError, match="TOO MANY ATTEMPTS MADE"):
        runner.run(spec, tmp_path / "out_fail", job_name="FailJob")


def test_generated_odb_export_script_executes_with_mock_odb_access(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import sys

    odb_path = tmp_path / "MockJob.odb"
    vtu_path = tmp_path / "MockJob.vtu"
    sum_path = tmp_path / "MockJob_summary.json"
    script = generate_odb_export_script(str(odb_path), str(vtu_path), str(sum_path), fy_mpa=355.0)

    inst_main = SimpleNamespace(
        name="PART-1-1",
        nodes=[
            SimpleNamespace(label=1, coordinates=(0.0, 0.0, 0.0)),
            SimpleNamespace(label=2, coordinates=(100.0, 0.0, 0.0)),
            SimpleNamespace(label=3, coordinates=(100.0, 100.0, 0.0)),
            SimpleNamespace(label=4, coordinates=(0.0, 100.0, 0.0)),
            SimpleNamespace(label=5, coordinates=(200.0, 0.0, 0.0)),
        ],
        elements=[
            SimpleNamespace(label=10, type="S4R", connectivity=(1, 2, 3, 4)),
            SimpleNamespace(label=11, type="S3R", connectivity=(2, 5, 3)),
        ],
    )
    inst_empty = SimpleNamespace(
        name="RP_ONLY",
        nodes=[SimpleNamespace(label=1, coordinates=(0.0, 0.0, 0.0))],
        elements=[],
    )

    u_vals = [
        SimpleNamespace(instance=inst_main, nodeLabel=1, data=(0.0, 0.0, 0.0)),
        SimpleNamespace(instance=inst_main, nodeLabel=2, data=(0.3, 0.4, 0.0)),
        SimpleNamespace(instance=inst_main, nodeLabel=5, data=(0.6, 0.8, 0.0)),
    ]
    s_vals = [
        SimpleNamespace(instance=inst_main, elementLabel=10, mises=100.0, data=()),
        SimpleNamespace(instance=inst_main, elementLabel=10, mises=140.0, data=()),
        SimpleNamespace(instance=inst_main, elementLabel=11, mises=210.0, data=()),
    ]
    peeq_vals = [
        SimpleNamespace(instance=inst_main, elementLabel=10, data=(0.0,)),
        SimpleNamespace(instance=inst_main, elementLabel=11, data=(0.002,)),
    ]
    frame = SimpleNamespace(
        fieldOutputs={
            "U": SimpleNamespace(values=u_vals),
            "S": SimpleNamespace(values=s_vals),
            "PEEQ": SimpleNamespace(values=peeq_vals),
        }
    )
    step = SimpleNamespace(name="LoadStep", frames=[frame])
    fake_odb = SimpleNamespace(
        jobData=SimpleNamespace(name="MockJob"),
        rootAssembly=SimpleNamespace(instances={"PART-1-1": inst_main, "RP_ONLY": inst_empty}),
        steps={"LoadStep": step},
        close=lambda: None,
    )
    fake_odb_access = SimpleNamespace(openOdb=lambda path, readOnly=True: fake_odb)
    monkeypatch.setitem(sys.modules, "odbAccess", fake_odb_access)

    ns: dict[str, object] = {}
    exec(compile(script, str(tmp_path / "export_odb.py"), "exec"), ns, ns)
    ns["main"]()  # type: ignore[operator]

    summary = load_abaqus_result_summary(sum_path)
    assert summary.job_name == "MockJob"
    assert summary.step_name == "LoadStep"
    assert summary.node_count == 5
    assert summary.element_count == 2
    assert summary.max_mises_mpa == pytest.approx(210.0)
    assert summary.max_peeq == pytest.approx(0.002)
    assert summary.max_disp_mm == pytest.approx(1.0)
    assert summary.element_types == ["S4R", "S3R"]

    grid = pv.read(str(vtu_path))
    assert grid.n_points == 5
    assert grid.n_cells == 2
    np.testing.assert_array_equal(grid.celltypes, np.array([9, 5]))
    np.testing.assert_allclose(grid.cell_data["Mises_MPa"], np.array([120.0, 210.0]))
    np.testing.assert_allclose(grid.cell_data["PEEQ"], np.array([0.0, 0.002]))
    assert "Mises_MPa" in grid.point_data
    assert "U_mag_mm" in grid.point_data


def test_odb_export_takes_envelope_across_shell_section_points(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import sys

    odb_path = tmp_path / "ShellBend.odb"
    vtu_path = tmp_path / "ShellBend.vtu"
    sum_path = tmp_path / "ShellBend_summary.json"
    script = generate_odb_export_script(str(odb_path), str(vtu_path), str(sum_path), fy_mpa=355.0)

    inst = SimpleNamespace(
        name="SPHERE",
        nodes=[
            SimpleNamespace(label=1, coordinates=(0.0, 0.0, 0.0)),
            SimpleNamespace(label=2, coordinates=(10.0, 0.0, 0.0)),
            SimpleNamespace(label=3, coordinates=(10.0, 10.0, 0.0)),
            SimpleNamespace(label=4, coordinates=(0.0, 10.0, 0.0)),
        ],
        elements=[SimpleNamespace(label=10, type="S4R", connectivity=(1, 2, 3, 4))],
    )
    sp_neg = SimpleNamespace(number=1, description="SNEG, (fraction = -1.0)")
    sp_pos = SimpleNamespace(number=5, description="SPOS, (fraction = 1.0)")
    s_vals = [
        SimpleNamespace(instance=inst, elementLabel=10, integrationPoint=1, sectionPoint=sp_neg, mises=28.0, data=()),
        SimpleNamespace(instance=inst, elementLabel=10, integrationPoint=1, sectionPoint=sp_pos, mises=6.0, data=()),
    ]
    frame = SimpleNamespace(
        fieldOutputs={
            "U": SimpleNamespace(values=[SimpleNamespace(instance=inst, nodeLabel=1, data=(0.0, 0.0, 0.0))]),
            "S": SimpleNamespace(values=s_vals),
            "PEEQ": SimpleNamespace(values=[]),
        }
    )
    fake_odb = SimpleNamespace(
        jobData=SimpleNamespace(name="ShellBend"),
        rootAssembly=SimpleNamespace(instances={"SPHERE": inst}),
        steps={"LoadStep": SimpleNamespace(name="LoadStep", frames=[frame])},
        close=lambda: None,
    )
    monkeypatch.setitem(sys.modules, "odbAccess", SimpleNamespace(openOdb=lambda path, readOnly=True: fake_odb))

    ns: dict[str, object] = {}
    exec(compile(script, str(tmp_path / "export_odb.py"), "exec"), ns, ns)
    ns["main"]()  # type: ignore[operator]

    summary = load_abaqus_result_summary(sum_path)
    assert summary.max_mises_mpa == pytest.approx(28.0)

    grid = pv.read(str(vtu_path))
    np.testing.assert_allclose(grid.cell_data["Mises_MPa"], np.array([28.0]))
    np.testing.assert_allclose(grid.cell_data["Mises_SNEG_MPa"], np.array([28.0]))
    np.testing.assert_allclose(grid.cell_data["Mises_SPOS_MPa"], np.array([6.0]))


