from pathlib import Path

import pytest

from structai.runners import (
    GH_GUID_AREA,
    GH_GUID_ASSEMBLE,
    GH_GUID_BAKE,
    GH_GUID_MEMBER,
    GH_GUID_PARA_FRAME,
    GH_GUID_PARA_GRID,
    GH_GUID_RUN_ETABS,
    GH_GUID_SUPPORT,
    EquilibriumSummary,
    EtabsRunSummary,
    ParametricSweepPoint,
    build_gh_set_input_and_save_script,
    build_parametric_frame_graph_spec,
    build_parametric_grid_graph_spec,
    get_gh_libraries_dir,
    install_gh_plugin,
    summarize_etabs_sweep,
    verify_gh_plugin_installed,
)
from structai.usm import (
    DisplacementResult,
    MemberForceResult,
    Meta,
    ModalResult,
    ReactionResult,
    UsmModel,
    UsmResults,
)


def _sample_usm_with_results(
    live_u3_list: list[float] | None = None,
    member_forces: dict[str, dict[str, MemberForceResult]] | None = None,
    t1_s: float | None = 0.42,
    live_fz: float | None = 120.0,
    dead_fz: float | None = 350.0,
) -> UsmModel:
    node_displacements = {}
    if live_u3_list is not None:
        node_displacements["LIVE"] = {
            f"N{idx}": DisplacementResult(u1=0.0, u2=0.0, u3=u3_val, r1=0.0, r2=0.0, r3=0.0)
            for idx, u3_val in enumerate(live_u3_list, start=1)
        }

    base_reactions = {}
    if live_fz is not None:
        base_reactions["LIVE"] = ReactionResult(fx=0.0, fy=0.0, fz=live_fz, mx=0.0, my=0.0, mz=0.0)
    if dead_fz is not None:
        base_reactions["DEAD"] = ReactionResult(fx=0.0, fy=0.0, fz=dead_fz, mx=0.0, my=0.0, mz=0.0)

    modal = [ModalResult(mode=1, period_s=t1_s, frequency_hz=1.0 / t1_s)] if t1_s is not None else []
    return UsmModel(
        meta=Meta(project="SweepTest", source="pytest"),
        results=UsmResults(
            modal=modal,
            base_reactions=base_reactions,
            node_displacements=node_displacements,
            member_forces=member_forces or {},
        ),
    )


def test_gh_guid_constants_match_expected_values() -> None:
    assert GH_GUID_MEMBER == "7F3B5D91-2E6A-4A84-9C12-0A4D81F9B101"
    assert GH_GUID_AREA == "7F3B5D91-2E6A-4A84-9C12-0A4D81F9B102"
    assert GH_GUID_SUPPORT == "7F3B5D91-2E6A-4A84-9C12-0A4D81F9B103"
    assert GH_GUID_PARA_FRAME == "7F3B5D91-2E6A-4A84-9C12-0A4D81F9B201"
    assert GH_GUID_PARA_GRID == "7F3B5D91-2E6A-4A84-9C12-0A4D81F9B202"
    assert GH_GUID_ASSEMBLE == "7F3B5D91-2E6A-4A84-9C12-0A4D81F9B301"
    assert GH_GUID_BAKE == "7F3B5D91-2E6A-4A84-9C12-0A4D81F9B302"
    assert GH_GUID_RUN_ETABS == "7F3B5D91-2E6A-4A84-9C12-0A4D81F9B303"


def test_get_gh_libraries_dir_uses_appdata_and_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    assert get_gh_libraries_dir() == tmp_path / "Roaming" / "Grasshopper" / "Libraries" / "StructAI"

    monkeypatch.delenv("APPDATA", raising=False)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path / "UserHome"))
    assert (
        get_gh_libraries_dir()
        == tmp_path / "UserHome" / "AppData" / "Roaming" / "Grasshopper" / "Libraries" / "StructAI"
    )


def test_install_gh_plugin_copies_required_and_pdb_files(tmp_path: Path) -> None:
    src_dir = tmp_path / "gh_bin"
    src_dir.mkdir()
    (src_dir / "StructAI.Grasshopper.gha").write_bytes(b"gha-bytes")
    (src_dir / "StructAI.Core.dll").write_bytes(b"core-bytes")
    (src_dir / "StructAI.Rhino.dll").write_bytes(b"rhino-bytes")
    (src_dir / "StructAI.Grasshopper.pdb").write_bytes(b"pdb-bytes")
    (src_dir / "unrelated.txt").write_text("ignore", encoding="utf-8")

    target_dir = tmp_path / "gh_libs" / "StructAI"
    installed_dir = install_gh_plugin(source_bin_dir=src_dir, target_dir=target_dir)

    assert installed_dir == target_dir
    assert (target_dir / "StructAI.Grasshopper.gha").read_bytes() == b"gha-bytes"
    assert (target_dir / "StructAI.Core.dll").read_bytes() == b"core-bytes"
    assert (target_dir / "StructAI.Rhino.dll").read_bytes() == b"rhino-bytes"
    assert (target_dir / "StructAI.Grasshopper.pdb").read_bytes() == b"pdb-bytes"
    assert not (target_dir / "unrelated.txt").exists()


def test_install_gh_plugin_raises_when_required_file_missing(tmp_path: Path) -> None:
    src_dir = tmp_path / "incomplete_bin"
    src_dir.mkdir()
    (src_dir / "StructAI.Grasshopper.gha").write_bytes(b"gha-only")
    (src_dir / "StructAI.Core.dll").write_bytes(b"core-only")

    with pytest.raises(FileNotFoundError, match="StructAI.Rhino.dll"):
        install_gh_plugin(source_bin_dir=src_dir, target_dir=tmp_path / "target")


def test_verify_gh_plugin_installed_requires_all_three_files(tmp_path: Path) -> None:
    target_dir = tmp_path / "Libraries" / "StructAI"
    assert verify_gh_plugin_installed(target_dir) is False

    target_dir.mkdir(parents=True)
    (target_dir / "StructAI.Grasshopper.gha").write_bytes(b"gha")
    (target_dir / "StructAI.Core.dll").write_bytes(b"core")
    assert verify_gh_plugin_installed(target_dir) is False

    (target_dir / "StructAI.Rhino.dll").write_bytes(b"rhino")
    assert verify_gh_plugin_installed(target_dir) is True


def test_build_parametric_grid_graph_spec_schema_and_wires() -> None:
    spec = build_parametric_grid_graph_spec(
        span_x=24.0,
        span_y=18.0,
        nx=12,
        ny=8,
        depth=1.8,
        live_load=3.5,
    )

    assert spec["replace"] is True
    assert spec["solve"] is True

    sliders = spec["sliders"]
    assert len(sliders) == 6
    expected_keys = {"Key", "Name", "Min", "Value", "Max", "Type", "X", "Y"}
    for slider in sliders:
        assert set(slider.keys()) == expected_keys

    by_key = {s["Key"]: s for s in sliders}
    assert by_key["s_span_x"] == {
        "Key": "s_span_x",
        "Name": "SpanX",
        "Min": 5.0,
        "Value": 24.0,
        "Max": 60.0,
        "Type": "float",
        "X": 0,
        "Y": 0,
    }
    assert by_key["s_nx"]["Type"] == "int"
    assert by_key["s_nx"]["Value"] == 12
    assert by_key["s_ny"]["Value"] == 8
    assert by_key["s_depth"]["Value"] == 1.8
    assert by_key["s_live"]["Value"] == 3.5

    assert spec["components"] == [
        {"Key": "para_grid", "Selector": GH_GUID_PARA_GRID, "X": 260, "Y": 120},
        {"Key": "assemble", "Selector": GH_GUID_ASSEMBLE, "X": 560, "Y": 120},
    ]

    expected_wires = [
        {"SrcKey": "s_span_x", "Src": "", "DstKey": "para_grid", "Dst": "SpanX"},
        {"SrcKey": "s_span_y", "Src": "", "DstKey": "para_grid", "Dst": "SpanY"},
        {"SrcKey": "s_nx", "Src": "", "DstKey": "para_grid", "Dst": "Nx"},
        {"SrcKey": "s_ny", "Src": "", "DstKey": "para_grid", "Dst": "Ny"},
        {"SrcKey": "s_depth", "Src": "", "DstKey": "para_grid", "Dst": "Depth"},
        {"SrcKey": "s_live", "Src": "", "DstKey": "para_grid", "Dst": "LiveLoad"},
        {"SrcKey": "para_grid", "Src": "Elements", "DstKey": "assemble", "Dst": "Elements"},
    ]
    assert spec["wires"] == expected_wires


def test_build_parametric_frame_graph_spec_schema_and_wires() -> None:
    spec = build_parametric_frame_graph_spec(
        bay_x=7.2,
        bay_y=6.5,
        count_x=3,
        count_y=4,
        stories=5,
        story_height=4.0,
        live_load=2.5,
        wind_x=35.0,
    )

    assert spec["replace"] is True
    assert spec["solve"] is True

    sliders = spec["sliders"]
    assert len(sliders) == 8
    assert [s["Name"] for s in sliders] == [
        "BayX",
        "BayY",
        "CountX",
        "CountY",
        "Stories",
        "StoryHeight",
        "LiveLoad",
        "WindX",
    ]
    by_name = {s["Name"]: s for s in sliders}
    assert by_name["BayX"]["Value"] == 7.2
    assert by_name["CountX"]["Type"] == "int"
    assert by_name["CountX"]["Value"] == 3
    assert by_name["Stories"]["Value"] == 5
    assert by_name["WindX"]["Value"] == 35.0

    assert spec["components"] == [
        {"Key": "para_frame", "Selector": GH_GUID_PARA_FRAME, "X": 260, "Y": 160},
        {"Key": "assemble", "Selector": GH_GUID_ASSEMBLE, "X": 560, "Y": 160},
    ]
    assert spec["wires"][-1] == {
        "SrcKey": "para_frame",
        "Src": "Elements",
        "DstKey": "assemble",
        "Dst": "Elements",
    }
    assert len(spec["wires"]) == 9


def test_build_gh_set_input_and_save_script_with_updates_and_save(tmp_path: Path) -> None:
    save_path = tmp_path / "gh_out" / "parametric_grid.gh"
    script = build_gh_set_input_and_save_script(
        save_gh_path=save_path,
        slider_values={"SpanX": 30.0, "Nx": 14},
        assemble_inputs={"ProjectName": "Grid_30m", "OutputPath": str(tmp_path / "grid.usm.json")},
    )

    assert "#r " not in script
    for line in script.splitlines():
        assert not line.lstrip().startswith("using ")

    assert "System.AppDomain.CurrentDomain.GetAssemblies()" in script
    assert "Grasshopper.Instances" in script
    assert "ActiveCanvas" in script
    assert "GH_NumberSlider" in script
    assert "SetSliderValue" in script
    assert "StructAI Assemble USM" in script
    assert GH_GUID_ASSEMBLE in script
    assert "Script_ClearPersistentData" in script
    assert "PersistentData" in script
    assert "SetPersistentData" in script
    assert "NewSolution" in script
    assert "GH_IO.Serialization.GH_Archive" in script
    assert "AppendObject" in script
    assert "WriteToFile" in script
    assert str(save_path.resolve()) in script
    assert '"Nodes"' in script
    assert '"Members"' in script
    assert '"Areas"' in script
    assert "VolatileData" in script
    assert "STRUCTAI_GH_JSON:" in script
    assert "System.Text.Json.JsonSerializer.Serialize" in script


def test_build_gh_set_input_and_save_script_without_save_path() -> None:
    script = build_gh_set_input_and_save_script(
        save_gh_path=None,
        slider_values={"Depth": 2.2},
        assemble_inputs=None,
    )

    assert "#r " not in script
    assert "System.AppDomain.CurrentDomain.GetAssemblies()" in script
    assert "NewSolution" in script
    assert "string? savedGhPath = null;" in script
    assert "GH_Archive" not in script
    assert "WriteToFile" not in script
    assert "STRUCTAI_GH_JSON:" in script


def test_build_gh_set_input_and_save_script_escapes_quotes_and_paths(tmp_path: Path) -> None:
    quoted_gh = tmp_path / 'model "A".gh'
    script = build_gh_set_input_and_save_script(
        save_gh_path=quoted_gh,
        slider_values={"SpanX": 18.5},
        assemble_inputs={"ProjectName": 'Tower "Alpha"'},
    )

    assert 'model ""A"".gh' in script
    assert r'"Tower \"Alpha\""' in script


def test_summarize_etabs_sweep_extracts_all_metrics() -> None:
    model_1 = _sample_usm_with_results(
        live_u3_list=[-0.0125, -0.024, 0.005],
        member_forces={
            "SLS": {
                "M1": MemberForceResult(
                    stations=[0.0, 1.0],
                    p=[-500.0, -520.0],
                    v2=[0.0, 0.0],
                    v3=[0.0, 0.0],
                    t=[0.0, 0.0],
                    m2=[0.0, 0.0],
                    m3=[0.0, 0.0],
                )
            },
            "ULS": {
                "M1": MemberForceResult(
                    stations=[0.0, 1.0],
                    p=[-180.0, -210.5],
                    v2=[0.0, 0.0],
                    v3=[0.0, 0.0],
                    t=[0.0, 0.0],
                    m2=[0.0, 0.0],
                    m3=[0.0, 0.0],
                )
            },
        },
        t1_s=0.38,
        live_fz=95.0,
        dead_fz=280.0,
    )
    summary_1 = EtabsRunSummary(
        ok=True,
        command="run",
        equilibrium=EquilibriumSummary(all_passed=True, summary="PASS", cases=[]),
    )

    points = summarize_etabs_sweep([({"SpanX": 20.0, "Depth": 1.5}, model_1, summary_1)])

    assert len(points) == 1
    pt = points[0]
    assert isinstance(pt, ParametricSweepPoint)
    assert pt.params == {"SpanX": 20.0, "Depth": 1.5}
    assert pt.max_live_u3_mm == pytest.approx(24.0)
    assert pt.max_uls_axial_kn == pytest.approx(210.5)
    assert pt.t1_s == pytest.approx(0.38)
    assert pt.live_fz_kn == pytest.approx(95.0)
    assert pt.dead_fz_kn == pytest.approx(280.0)
    assert pt.equilibrium_ok is True


def test_summarize_etabs_sweep_handles_fallbacks_and_missing_results() -> None:
    model_no_uls = _sample_usm_with_results(
        live_u3_list=None,
        member_forces={
            "COMBO_A": {
                "M1": MemberForceResult(
                    stations=[0.0],
                    p=[-75.0],
                    v2=[0.0],
                    v3=[0.0],
                    t=[0.0],
                    m2=[0.0],
                    m3=[0.0],
                )
            },
            "COMBO_B": {
                "M2": MemberForceResult(
                    stations=[0.0],
                    p=[140.0],
                    v2=[0.0],
                    v3=[0.0],
                    t=[0.0],
                    m2=[0.0],
                    m3=[0.0],
                )
            },
        },
        t1_s=None,
        live_fz=None,
        dead_fz=None,
    )
    summary_fallback = EtabsRunSummary(
        ok=True,
        command="run",
        modal=[ModalResult(mode=1, period_s=0.55, frequency_hz=1.818)],
        base_reactions={
            "LIVE": ReactionResult(fx=0.0, fy=0.0, fz=50.0, mx=0.0, my=0.0, mz=0.0),
            "DEAD": ReactionResult(fx=0.0, fy=0.0, fz=110.0, mx=0.0, my=0.0, mz=0.0),
        },
        equilibrium=EquilibriumSummary(all_passed=False, summary="FAIL", cases=[]),
    )

    model_empty = UsmModel(meta=Meta(project="Empty", source="pytest"), results=None)
    summary_empty = EtabsRunSummary(ok=True, command="run", equilibrium=None)

    points = summarize_etabs_sweep(
        [
            ({"case": "fallback"}, model_no_uls, summary_fallback),
            ({"case": "empty"}, model_empty, summary_empty),
        ]
    )

    assert points[0].max_live_u3_mm is None
    assert points[0].max_uls_axial_kn == pytest.approx(140.0)
    assert points[0].t1_s == pytest.approx(0.55)
    assert points[0].live_fz_kn == pytest.approx(50.0)
    assert points[0].dead_fz_kn == pytest.approx(110.0)
    assert points[0].equilibrium_ok is False

    assert points[1].max_live_u3_mm is None
    assert points[1].max_uls_axial_kn is None
    assert points[1].t1_s is None
    assert points[1].live_fz_kn is None
    assert points[1].dead_fz_kn is None
    assert points[1].equilibrium_ok is False
