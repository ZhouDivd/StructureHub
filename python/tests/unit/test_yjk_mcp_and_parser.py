"""Unit and stdio JSON-RPC tests for ``structai.yjk`` and ``structai.yjk_mcp``."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from structai.runners.yjk_bridge import export_ydb, find_yjk_cli
from structai.usm import UsmResults, load_usm, validate_usm
from structai.yjk.out_parser import (
    parse_wdisp_out,
    parse_wmass_out,
    parse_wpj_out,
    parse_wwnl_out,
    parse_wzq_out,
)
from structai.yjk.runner import (
    YjkRunner,
    _collect_yjk_solver_diagnostics,
    _is_uiscript_complete,
    build_yjk_headless_script,
)
from structai.yjk_mcp import TOOL_NAMES, yjk_export_ydb, yjk_read_results, yjk_status

_REPO_ROOT = Path(__file__).resolve().parents[3]
_VENV_PY = _REPO_ROOT / "python" / ".venv" / "Scripts" / "python.exe"


def _write_gbk(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("gbk", errors="replace"))


def _create_synthetic_design_dir(design_dir: Path) -> None:
    _write_gbk(
        design_dir / "wzq.out",
        """
  考虑扭转耦联时的振动周期(秒)、X,Y 方向的平动系数、扭转系数

  振型号    周期      转角       平动系数(X+Y)     扭转系数(Z)
     1     1.4200    90.00      1.00(0.00+1.00)      0.00
     2     1.4100     0.00      1.00(1.00+0.00)      0.00
     3     1.2100    90.00      0.00(0.00+0.00)      1.00

   X向平动振型参与质量系数总计:   99.85%
   Y向平动振型参与质量系数总计:   99.90%
  第1扭转周期(1.2100)/第1平动周期(1.4200) = 0.852
""",
    )
    _write_gbk(
        design_dir / "wdisp.out",
        """
  === 工况9 === X 方向地震作用下的楼层最大位移

    2     1     2000001      5.50     5.50         3600
                2000001      2.50     2.50       1/1440     10.00%    1.00
    1     1     1000001      3.00     3.00         3600
                1000001      3.00     3.00       1/1200    100.00%    1.00

  === 工况3 === +X 方向风荷载作用下的楼层最大位移

    1     1     1000001      0.10     0.10        1.00         3600
                1000001      0.10     0.10        1.00       1/9999     50.00%    1.00
""",
    )
    _write_gbk(
        design_dir / "wmass.out",
        """
       混凝土容重 (kN/m3):                                    25.00
       轻骨料混凝土容重 (kN/m3):                              18.50
  活载总质量 (t):           288.000
  恒载总质量 (t):          2100.000
  结构总质量 (t):          2388.000
   1、恒、活荷载作用下轴力平衡验算(kN)：
   层号   塔号      恒载   恒载下轴力        活载   活载下轴力
    1      1     21000.0      21000.0      2880.0       2880.0
   2、风荷载作用下剪力平衡验算(kN)：
   层号   塔号    X向风荷载    X向楼层剪力    Y向风荷载    Y向楼层剪力
    1      1           28.9           28.9         28.9           28.9
   楼层抗剪承载力验算
""",
    )
    _write_gbk(
        design_dir / "wwnl1.out",
        """
 柱标准内力输出
   (iCase)   Shear-X   Shear-Y     Axial    Mx-Btm    My-Btm    Mx-Top    My-Top
 ----------------------------------------------------------------------------
 N-C =1  Node-i=1000001,Node-j=1,DL= 3.600(m),Angle= 0.000
 *(    EX)      20.0       0.0      50.0       0.0      40.0       0.0     -32.0
  (    EX)      20.0       0.0      50.0       0.0      40.0       0.0     -32.0
  (    DL)       0.0       0.0    -900.0       0.0       0.0       0.0       0.0

 梁标准内力输出
 ----------------------------------------------------------------------------
 N-B =1  Node-i=1000001,Node-j=1000004,Lb= 6.000(m)
  (    EX)      60.0    -55.0    -19.2      0.0     0.0      0.0      0.0      0.0
  (    DL)    -120.0   -40.0     20.0     60.0    80.0     60.0     20.0    -40.0   -120.0     0.0
  (    DL)     140.0   105.0     70.0     35.0     0.0    -35.0    -70.0   -105.0   -140.0     0.0
""",
    )
    _write_gbk(
        design_dir / "wpj1.out",
        """
                                  柱配筋设计及验算
  ---------------------------------------------------------
  N-C=1  (I=1000001, J=1)(1)B*H(mm)=500*500
  ( 28)Nu=   -1200.0  Uc= 0.42  Rs=1.20(%)  Rsv= 0.80(%)  Asc=   201
  (  6)N=   -1100.0 Mx=     -50.0 My=      50.0 Asxt=      1200 Asxt0=      1200
                                  梁配筋设计及验算
  ---------------------------------------------------------
  N-B=1 (I=1000001, J=1000004)(1)B*H(mm)=300*600
  Top Ast    1200     800     400     400     400     400     400     800    1400
  Btm Ast     600     600     900    1100    1250    1100     900     600     600
  Asv         250     200     150     100      80     100     150     200     250
""",
    )


def test_build_script_uses_crlf_and_detects_exit_completion(tmp_path: Path) -> None:
    scr = build_yjk_headless_script(
        work_dir=tmp_path / "proj",
        ydb_path=tmp_path / "in.ydb",
        ui_log_path=tmp_path / "ui.log",
    )
    assert "\r\n" in scr
    assert scr.replace("\r\n", "").find("\n") == -1
    assert "Exit;\r\n" in scr

    log_path = tmp_path / "ui.log"
    _write_gbk(log_path, "UISetCurrentDirectory;\r\n------Ok\r\nExit;\r\n")
    assert _is_uiscript_complete(log_path) is False

    _write_gbk(
        log_path,
        "UISetCurrentDirectory;\r\n------Ok\r\nExit;\r\n\t\t\t------Ok\r\n"
        + "-" * 80
        + "[2026.11.28 23:19:22]\r\n",
    )
    assert _is_uiscript_complete(log_path) is True

    # Real YJK 8.1 writes UTF-16 LE uiscript.log
    utf16_log = tmp_path / "ui_utf16.log"
    utf16_log.write_bytes(
        (
            "UISetCurrentDirectory;\r\n\t\t\t------Ok\r\nExit;\r\n\t\t\t------Ok\r\n"
            + "-" * 80
            + "[2026.11.28 23:36:22]\r\n"
        ).encode("utf-16")
    )
    assert _is_uiscript_complete(utf16_log) is True


def test_out_parsers_and_populate_usm_with_mapping(tmp_path: Path) -> None:
    design_dir = tmp_path / "设计结果"
    _create_synthetic_design_dir(design_dir)

    modes, mx, my, pr = parse_wzq_out(design_dir / "wzq.out")
    assert len(modes) == 3
    assert modes[0].period_s == 1.42
    assert mx == 99.85
    assert my == 99.90
    assert pr == 0.852

    drifts = parse_wdisp_out(design_dir / "wdisp.out")
    assert "EX" in drifts
    assert drifts["EX"][0].story == "2F"
    assert drifts["EX"][0].z == pytest.approx(7.2)
    assert drifts["EX"][1].z == pytest.approx(3.6)
    assert drifts["EX"][1].label == "1/1200"
    assert "+WX" in drifts

    metrics, reactions, _warns = parse_wmass_out(design_dir / "wmass.out")
    assert metrics["concrete_unit_weight_kn_m3"] == 25.0
    assert reactions["DL"].fz == 21000.0
    assert reactions["LL"].fz == 2880.0
    assert reactions["+WX"].fx == -28.9

    cols, beams = parse_wwnl_out(design_dir / "wwnl1.out", story_no=1)
    assert cols[(1, 1)]["DL"].p == [-900.0, -900.0]
    assert len(beams[(1, 1)]["DL"].stations) == 9
    assert beams[(1, 1)]["DL"].m3[4] == 80.0

    wpj = parse_wpj_out(design_dir / "wpj1.out", story_no=1)
    assert wpj[("column", 1, 1)].pmm_ratio == 0.42
    assert wpj[("column", 1, 1)].as_col_cm2 == 12.0
    assert wpj[("beam", 1, 1)].as_top_cm2 == 14.0
    assert wpj[("beam", 1, 1)].as_bot_cm2 == 12.5

    exe = find_yjk_cli()
    if exe is None:
        return

    sample_usm = _REPO_ROOT / "examples" / "frame_3story_usm.json"
    ydb_out = tmp_path / "f3.ydb"
    rep = export_ydb(sample_usm, ydb_out, cli_path=exe)
    assert rep.concrete_unit_weight_kn_m3 == 25.0
    assert rep.load_count > 0
    assert Path(rep.mapping_path).is_file()

    out_usm = tmp_path / "f3_results.usm"
    runner = YjkRunner()
    updated_model, summary = runner.run(
        sample_usm,
        out_usm,
        dry_run_existing_dir=design_dir,
    )
    assert summary.ok is True
    assert summary.concrete_unit_weight_kn_m3 == 25.0
    assert out_usm.is_file()
    assert Path(summary.manifest_path).is_file()
    assert validate_usm(load_usm(out_usm)) == []
    assert "DL" in (updated_model.results.member_forces if updated_model.results else {})


def test_yjk_mcp_tools_and_stdio_roundtrip(tmp_path: Path) -> None:
    assert set(TOOL_NAMES) == {
        "yjk_status",
        "yjk_configure_params",
        "yjk_export_ydb",
        "yjk_run_and_pull",
        "yjk_read_results",
    }
    st = yjk_status()
    assert st["ok"] is True
    assert "yjk_launcher_running" in st

    design_dir = tmp_path / "设计结果"
    _create_synthetic_design_dir(design_dir)
    sample_usm = _REPO_ROOT / "examples" / "frame_3story_usm.json"
    exp = yjk_export_ydb(str(sample_usm), str(tmp_path / "mcp_test.ydb"))
    if find_yjk_cli() is not None:
        assert exp["ok"] is True
        res = yjk_read_results(
            str(design_dir),
            usm_path=str(sample_usm),
            mapping_path=exp["mapping_path"],
            output_usm_path=str(tmp_path / "mcp_out.usm"),
        )
        assert res["ok"] is True
        assert res["concrete_unit_weight_kn_m3"] == 25.0
        assert Path(res["output_usm_path"]).is_file()

    py_exe = str(_VENV_PY) if _VENV_PY.is_file() else "python"
    list_proc = subprocess.run(
        [py_exe, "-m", "structai.yjk_mcp", "--list-tools"],
        cwd=str(_REPO_ROOT / "python"),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15.0,
        check=False,
    )
    assert list_proc.returncode == 0
    listed = json.loads(list_proc.stdout)
    assert listed == list(TOOL_NAMES)

    # Full stdio JSON-RPC initialize + tools/list handshake
    reqs = "\n".join([
        json.dumps({
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "pytest", "version": "1.0"},
            },
        }),
        json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
        json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}),
    ]) + "\n"
    rpc = subprocess.run(
        [py_exe, "-m", "structai.yjk_mcp"],
        cwd=str(_REPO_ROOT / "python"),
        input=reqs,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=20.0,
        check=False,
    )
    assert rpc.returncode == 0
    responses = [json.loads(ln) for ln in rpc.stdout.splitlines() if ln.strip()]
    tools_resp = next(r for r in responses if r.get("id") == 2)
    tool_names = [t["name"] for t in tools_resp["result"]["tools"]]
    assert tool_names == list(TOOL_NAMES)


def test_wpj_full_column_rebar_and_viewer_story_z_fallback(tmp_path: Path) -> None:
    from structai.usm import StoryDriftResult, load_usm
    from structai.viewer.state import extract_story_elevations

    wpj_file = tmp_path / "wpj1.out"
    wpj_file.write_text(
        "\n".join([
            " *               第 1 层(标准层1)构件配筋设计及验算                *",
            "                                  柱配筋设计及验算",
            "  N-C=1  (I=1000001, J=1)(1)B*H(mm)=500*500",
            "  ( 28)Nu=    -392.8  Uc= 0.08  Rs= 0.90(%)  Rsv= 0.60(%)  Asc=   201",
            "  (  1)N=    -414.6 Mx=     -22.3 My=      22.3 Asxt=       764 Asxt0=         0",
            "  (  1)N=    -414.6 Mx=     -22.3 My=      22.3 Asyt=       764 Asyt0=         0",
            "  ( 34)N=    -307.1 Mx=      57.0 My=     -10.6 Asxb=       764 Asxb0=        37",
            "  ( 32)N=    -307.1 Mx=      10.6 My=     -57.0 Asyb=       764 Asyb0=        37",
        ]),
        encoding="gbk",
    )
    wpj = parse_wpj_out(wpj_file, story_no=1)
    assert wpj[("column", 1, 1)].as_col_cm2 == pytest.approx(22.52)

    base = load_usm(_REPO_ROOT / "examples" / "frame_3story_usm.json")
    zero_drift_model = base.model_copy(
        update={
            "results": UsmResults(
                story_drifts={
                    "EX": [
                        StoryDriftResult(story="3F", direction="X", drift=1e-4, z=0.0),
                        StoryDriftResult(story="2F", direction="X", drift=1e-4, z=0.0),
                        StoryDriftResult(story="1F", direction="X", drift=1e-4, z=0.0),
                    ]
                }
            )
        }
    )
    elevs = extract_story_elevations(zero_drift_model)
    assert [z for _, z in elevs] == pytest.approx([3.6, 7.2, 10.8])


def test_yjk_calc_book_tables_code_check_and_report_bundle(tmp_path: Path) -> None:
    from docx import Document

    from structai.codes import StructureSystem, run_code_checks
    from structai.report import generate_calculation_book
    from structai.usm import ConcreteDesignResult, load_usm
    from structai.yjk.out_parser import parse_yjk_output_dir

    design_dir = tmp_path / "设计结果"
    _create_synthetic_design_dir(design_dir)

    _write_gbk(
        design_dir / "wzq.out",
        (design_dir / "wzq.out").read_bytes().decode("gbk")
        + "\n"
        + "\n".join([
            "   各层 X 方向的作用力(CQC)",
            "     2         1         37.58        79.84( 3.028%)       456.57         31.09",
            "     1         1         27.20        96.72( 2.445%)       793.11         15.54",
            "       按规范要求的X向楼层最小剪重比 =   0.80%",
            "   各层 Y 方向的作用力(CQC)",
            "     2         1         37.58        79.84( 3.028%)       456.57         31.09",
            "     1         1         27.20        96.72( 2.445%)       793.11         15.54",
            "       按规范要求的Y向楼层最小剪重比 =   0.80%",
        ]),
    )
    _write_gbk(
        design_dir / "wmass.out",
        (design_dir / "wmass.out").read_bytes().decode("gbk")
        + "\n"
        + "\n".join([
            "          各楼层质量、单位面积质量分布(单位:kg/m**2)",
            "   2      1      1.32E+05       915.63                1.00",
            "   1      1      1.32E+05       915.63                1.00",
            "             各层刚心、偏心率、相邻层侧移刚度比等计算信息",
            "  Floor No. 1     Tower No. 1",
            "  Eex  =     0.0000        Eey  =     0.0000",
            "  Ratx =     1.0000        Raty =     1.0000",
            "  Ratx1=     1.8643        Raty1=     1.8643",
            "  RJX3 = 2.2971E+05(kN/m)  RJY3 = 2.2971E+05(kN/m)  RJZ3 = 1.3180E+07(kN*m/Rad)",
            "  Floor No. 2     Tower No. 1",
            "  Eex  =     0.0000        Eey  =     0.0000",
            "  Ratx =     1.0000        Raty =     1.0000",
            "  X方向最小刚度比:  1.0000(2层1塔)",
            "  Y方向最小刚度比:  1.0000(2层1塔)",
            "                       结构整体抗倾覆验算",
            "  X向风         2.477E+04        2.081E+02        119.06         0.00",
            "  X地震         2.373E+04        6.964E+02         34.08         0.00",
            "                       结构整体稳定验算",
            "  地震:",
            "        1  1  2.297E+05  2.297E+05  3.600  5438  152.072  152.072",
            "        2  1  1.581E+05  1.581E+05  3.600  3625  157.050  157.050",
            "  风荷载:",
            "        1  1  2.337E+05  2.337E+05  3.600  5438  154.686  154.686",
            "        2  1  1.545E+05  1.545E+05  3.600  3625  153.466  153.466",
            "                       楼层抗剪承载力验算",
            "    2     1     1.0809E+03  1.0809E+03    1.23       1.23",
            "    1     1     1.2752E+03  1.2752E+03    1.18       1.18",
        ]),
    )

    parsed = parse_yjk_output_dir(design_dir)
    assert parsed.shear_weight_limit_pct == pytest.approx(0.80)
    assert parsed.min_shear_weight_x_pct == pytest.approx(2.445)
    assert parsed.min_stiffness_ratio_x == pytest.approx(1.0)
    assert parsed.min_stiff_weight_seismic_x == pytest.approx(152.072)
    assert parsed.min_stiff_weight_wind_y == pytest.approx(153.466)
    assert len(parsed.floor_calc_rows) == 2
    assert parsed.floor_calc_rows[0].mass_t == pytest.approx(132.0)
    assert parsed.floor_calc_rows[1].shear_cap_ratio_x == pytest.approx(1.23)
    assert len(parsed.overturning_checks) == 2

    base = load_usm(_REPO_ROOT / "examples" / "frame_3story_usm.json")
    model_with_rc = base.model_copy(
        update={
            "results": UsmResults(
                modal=base.results.modal if base.results else [],
                concrete_design={
                    "C_1_0_0": ConcreteDesignResult(
                        role="column",
                        governing_combo="Combo 28",
                        as_col_cm2=22.52,
                        pmm_ratio=0.08,
                    )
                },
            )
        }
    )
    cc = run_code_checks(model_with_rc, system=StructureSystem.RC_FRAME)
    rc_map = {c.member_id: c for c in cc.rc_checks}
    assert rc_map["C_1_0_0"].source == "solver_concrete_design"
    assert rc_map["C_1_0_0"].as_req_mm2 == pytest.approx(2252.0)

    bundle = generate_calculation_book(
        model_with_rc,
        tmp_path / "report_out",
        basename="yjk_test_book",
        auto_render=False,
        yjk_design_dir=design_dir,
    )
    md_text = Path(bundle.markdown_path).read_text(encoding="utf-8")
    assert "2.6 YJK 文本计算书专项指标汇总" in md_text
    assert "最小楼层剪重比" in md_text
    assert "152.07" in md_text
    doc = Document(bundle.docx_path)
    doc_text = "\n".join(p.text for p in doc.paragraphs)
    assert "2.6 YJK 文本计算书专项指标汇总" in doc_text


def test_yjk_preprocess_params_dialog_and_mcp_export(tmp_path: Path) -> None:
    import sqlite3

    from PySide6.QtWidgets import QApplication

    from structai.viewer.yjk_params_dialog import YjkPreprocessDialog
    from structai.yjk import YjkPreprocessParams
    from structai.yjk_mcp import yjk_configure_params

    app = QApplication.instance() or QApplication([])
    assert app is not None

    dlg = YjkPreprocessDialog(
        YjkPreprocessParams(
            modal_count=12,
            tg_s=0.35,
            wind_pressure_kn_m2=0.40,
            extra_project_paras={549: "54902"},
        )
    )
    assert dlg.tabs.count() == 8
    assert dlg.modal_count_spin.value() == 12
    assert dlg.tg_spin.value() == pytest.approx(0.35)
    dlg.modal_count_spin.setValue(18)
    dlg.damping_mode_combo.setCurrentIndex(dlg.damping_mode_combo.findData(32502))
    dlg.steel_damp_spin.setValue(2.5)
    dlg.conc_damp_spin.setValue(4.5)
    dlg.src_damp_spin.setValue(5.5)
    dlg.eccentricity_check.setChecked(True)
    dlg.ecc_x_spin.setValue(0.06)
    dlg.ecc_y_spin.setValue(0.07)
    dlg.ecc_method_combo.setCurrentIndex(dlg.ecc_method_combo.findData(31802))
    dlg.auto_unfav_seis_check.setChecked(True)
    idx_c35 = dlg.col_conc_combo.findData("C35")
    assert idx_c35 >= 0
    dlg.col_conc_combo.setCurrentIndex(idx_c35)
    dlg.eccentricity_check.setChecked(True)
    dlg.seismic_intensity_combo.setCurrentIndex(dlg.seismic_intensity_combo.findData(30204))
    dlg.seismic_group_combo.setCurrentIndex(dlg.seismic_group_combo.findData(2))
    dlg.site_class_combo.setCurrentIndex(dlg.site_class_combo.findData(30303))
    dlg.auto_gb_seismic_btn.click()
    assert dlg.tg_spin.value() == pytest.approx(0.40)
    assert dlg.alpha_max_spin.value() == pytest.approx(0.16)
    assert dlg.alpha_rare_spin.value() == pytest.approx(0.90)
    dlg.structure_system_combo.setCurrentIndex(dlg.structure_system_combo.findData(10102))
    dlg.dead_gamma_spin.setValue(1.35)
    dlg.soil_m_spin.setValue(15.0)
    dlg.membrane_type_combo.setCurrentIndex(dlg.membrane_type_combo.findData(65702))
    dlg.elastic_slab_load_combo.setCurrentIndex(dlg.elastic_slab_load_combo.findData(11802))
    dlg.rigid_diaphragm_mode_combo.setCurrentIndex(dlg.rigid_diaphragm_mode_combo.findData(2))
    dlg.p_delta_check.setChecked(True)
    dlg.portal_frame_2d_check.setChecked(True)
    dlg.infill_wall_stiff_check.setChecked(True)
    dlg.stair_stiff_check.setChecked(True)
    collected = dlg.collect_params()
    assert collected.modal_count == 18
    assert collected.col_concrete_grade == "C35"
    assert collected.accidental_eccentricity is True
    assert collected.structure_system == 10102
    assert collected.seismic_intensity == 30204
    assert collected.site_class == 30303
    assert collected.dead_gamma == pytest.approx(1.35)
    assert collected.membrane_element_type == 65702
    assert collected.elastic_slab_load_method == 11802
    assert collected.rigid_diaphragm_mode == 2
    assert collected.consider_p_delta is True
    assert collected.portal_frame_2d_calc is True
    assert collected.consider_infill_wall_stiff is True
    assert collected.consider_stair_stiff is True
    assert collected.soil_m_coeff_mn_m4 == pytest.approx(15.0)
    assert collected.extra_project_paras == {549: "54902"}
    dlg.close()

    params_file = tmp_path / "pre_params.json"
    cfg = yjk_configure_params(
        initial_params_json=collected.model_dump_json(),
        output_json_path=str(params_file),
        interactive=False,
    )
    assert cfg["ok"] is True
    assert cfg["canceled"] is False
    assert params_file.is_file()
    assert cfg["params"]["modal_count"] == 18
    assert cfg["params"]["structure_system"] == 10102

    exe = find_yjk_cli()
    if exe is not None:
        ydb_out = tmp_path / "custom_pre.ydb"
        sample_usm = _REPO_ROOT / "examples" / "frame_3story_usm.json"
        rep = yjk_export_ydb(str(sample_usm), str(ydb_out), params_json=str(params_file))
        assert rep["ok"] is True
        conn = sqlite3.connect(ydb_out)
        val_101 = conn.execute("SELECT ParaVal FROM tblProjectPara WHERE ID = 101").fetchone()
        val_302 = conn.execute("SELECT ParaVal FROM tblProjectPara WHERE ID = 302").fetchone()
        val_303 = conn.execute("SELECT ParaVal FROM tblProjectPara WHERE ID = 303").fetchone()
        val_308 = conn.execute("SELECT ParaVal FROM tblProjectPara WHERE ID = 308").fetchone()
        val_315 = conn.execute("SELECT ParaVal FROM tblProjectPara WHERE ID = 315").fetchone()
        val_304 = conn.execute("SELECT ParaVal FROM tblProjectPara WHERE ID = 304").fetchone()
        val_305 = conn.execute("SELECT ParaVal FROM tblProjectPara WHERE ID = 305").fetchone()
        val_317 = conn.execute("SELECT ParaVal FROM tblProjectPara WHERE ID = 317").fetchone()
        val_318 = conn.execute("SELECT ParaVal FROM tblProjectPara WHERE ID = 318").fetchone()
        val_325 = conn.execute("SELECT ParaVal FROM tblProjectPara WHERE ID = 325").fetchone()
        val_330 = conn.execute("SELECT ParaVal FROM tblProjectPara WHERE ID = 330").fetchone()
        val_902 = conn.execute("SELECT ParaVal FROM tblProjectPara WHERE ID = 902").fetchone()
        val_1001 = conn.execute("SELECT ParaVal FROM tblProjectPara WHERE ID = 1001").fetchone()
        val_549 = conn.execute("SELECT ParaVal FROM tblProjectPara WHERE ID = 549").fetchone()
        val_col = conn.execute("SELECT ParaVal FROM tblStdFlrPara WHERE Kind = 4").fetchone()
        conn.close()
        assert val_101 is not None and str(val_101[0]) == "10102"
        assert val_302 is not None and str(val_302[0]) == "30204"
        assert val_303 is not None and str(val_303[0]) == "30303"
        assert val_308 is not None and str(val_308[0]) == "18"
        assert val_315 is not None and str(val_315[0]) == "0"
        assert val_304 is not None and str(val_304[0]) == "1"
        assert val_305 is not None and str(val_305[0]) == "0.06"
        assert val_317 is not None and str(val_317[0]) == "1"
        assert val_318 is not None and str(val_318[0]) == "31802"
        assert val_325 is not None and str(val_325[0]) == "32502"
        assert val_330 is not None and isinstance(val_330[0], (bytes, bytearray)) and len(val_330[0]) == 16
        assert val_902 is not None and str(val_902[0]) == "1.35"
        assert val_1001 is not None and str(val_1001[0]) == "15"
        assert val_549 is not None and str(val_549[0]) == "54902"
        assert val_col is not None and str(val_col[0]) == "350"

    from structai.viewer.app import StructAIViewerWindow

    viewer = StructAIViewerWindow()
    try:
        wp = viewer.workbench_panel
        assert wp.yjk_params_btn.text() == "YJK 前处理参数"
        assert wp.yjk_export_btn.text() == "YJK 导出 (.ydb)"
        assert wp.yjk_solve_btn.text() == "YJK 求解"
        export_menu = viewer.header_bar.export_menu_btn.menu()
        assert export_menu is not None
        assert viewer.action_yjk_params in export_menu.actions()
        assert viewer.action_export_yjk in export_menu.actions()
        pre_dlg = viewer.open_yjk_params_dialog(headless_test=True)
        assert pre_dlg is not None
        pre_dlg.modal_count_spin.setValue(24)
        pre_dlg.ok_btn.click()
        assert viewer._yjk_preprocess_params is not None
        assert viewer._yjk_preprocess_params.modal_count == 24
    finally:
        viewer.close()


def test_collect_yjk_solver_diagnostics_parses_fea_err_and_check_out(tmp_path: Path) -> None:
    work_dir = tmp_path / "proj"
    design_dir = work_dir / "设计结果"
    design_dir.mkdir(parents=True, exist_ok=True)
    ui_log = tmp_path / "uiscript.log"

    (work_dir / "fea.dat-ERR.txt").write_bytes(
        (
            " 0:00:00.44 [ERRO] 刚度矩阵不正定\n"
            " 0:00:00.44 [ERRO] 节点1000124(1层1塔) UZ 缺少约束,坐标(43.033,40.139,-0.050)\n"
        ).encode("gb18030")
    )
    ui_log.write_bytes(
        ("Message: , 整体模型计算时出错，是否打开日志文件？, 4\r\nExit;\r\n").encode("utf-16-le")
    )
    (design_dir / "check.out").write_bytes(
        (
            " 0:00:05.73 [WARN] 柱单元悬臂(1000762:1层1号)\r\n"
            " 0:00:05.73 [WARN] 柱单元悬臂(1000763:1层2号)\r\n"
        ).encode("utf-16-le")
    )

    errors, warnings = _collect_yjk_solver_diagnostics(work_dir, ui_log)
    assert any("刚度矩阵不正定" in err for err in errors)
    assert any("UZ 缺少约束" in err for err in errors)
    assert len(warnings) == 1
    assert "2 条警告" in warnings[0]
    assert "柱单元悬臂" in warnings[0]
