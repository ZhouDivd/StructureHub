"""Unit tests for YJK 8.1 / .ydb Copilot tools in StructAI Workbench."""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

import pytest

from structai.runners.yjk_bridge import YdbExportReport
from structai.usm import Member, Node, UsmModel, compute_csi_axes, gb_steel, parse_section, save_usm
from structai.viewer.copilot.tools import build_default_registry
from structai.yjk.out_parser import YjkParsedResults
from structai.yjk.runner import YjkRunSummary


def _make_zero_load_frame_model() -> UsmModel:
    mat = gb_steel("Q355")
    sec_col = parse_section("H400x200x8x12", mat.id).model_copy(update={"id": "COL1100x1100"})
    sec_beam = parse_section("H350x175x7x11", mat.id).model_copy(update={"id": "HN1100x300x20x36"})
    nodes = [
        Node(id="N1", xyz=(0.0, 0.0, -0.05), restraint=(True, True, True, True, True, True)),
        Node(id="N2", xyz=(6.0, 0.0, -0.05), restraint=(True, True, True, True, True, True)),
        Node(id="N3", xyz=(0.0, 0.0, 9.0)),
        Node(id="N4", xyz=(6.0, 0.0, 9.0)),
    ]
    members = [
        Member(
            id="C1",
            i_node="N1",
            j_node="N3",
            section_id="COL1100x1100",
            role="column",
            local_axes=compute_csi_axes((0.0, 0.0, -0.05), (0.0, 0.0, 9.0)),
        ),
        Member(
            id="C2",
            i_node="N2",
            j_node="N4",
            section_id="COL1100x1100",
            role="column",
            local_axes=compute_csi_axes((6.0, 0.0, -0.05), (6.0, 0.0, 9.0)),
        ),
        Member(
            id="B1",
            i_node="N3",
            j_node="N4",
            section_id="HN1100x300x20x36",
            role="beam",
            local_axes=compute_csi_axes((0.0, 0.0, 9.0), (6.0, 0.0, 9.0)),
        ),
    ]
    return UsmModel(
        meta={"project": "扩建模型", "units": "kN_m_C"},
        materials=[mat],
        sections=[sec_col, sec_beam],
        nodes=nodes,
        members=members,
    )


class _DummyHost:
    def __init__(self, model: UsmModel | None, model_path: Path | None = None) -> None:
        self._model = model
        self._model_path = model_path
        self.loaded_paths: list[Path] = []

    def get_model(self) -> UsmModel | None:
        return self._model

    def get_model_path(self) -> Path | None:
        return self._model_path

    def get_edit_session(self) -> Any:
        return None

    def get_selection(self) -> list[tuple[str, str]]:
        return []

    def get_display_state(self) -> dict[str, Any]:
        return {}

    def get_last_code_report(self) -> Any | None:
        return None

    def set_last_code_report(self, report: Any) -> None:
        _ = report

    def apply_viewport_focus(self, **_kwargs: Any) -> None:
        pass

    def notify_model_edited(self, _label: str, *, full_rebuild: bool = False) -> None:
        _ = full_rebuild

    def trigger_etabs_solve(self) -> str:
        return ""

    def trigger_report_build(self, _output_dir: str | None = None) -> str:
        return ""

    def load_usm_file(self, path: str | Path) -> None:
        self.loaded_paths.append(Path(path))


def test_tools_yjk_has_zero_pyside6_imports() -> None:
    yjk_tools_path = (
        Path(__file__).resolve().parents[2]
        / "src"
        / "structai"
        / "viewer"
        / "copilot"
        / "tools_yjk.py"
    )
    tree = ast.parse(yjk_tools_path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert all(not alias.name.startswith("PySide6") for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert not (node.module or "").startswith("PySide6")


def test_yjk_status_tool(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import structai.runners.yjk_bridge as yjk_bridge
    import structai.yjk.runner as yjk_runner

    fake_cli = tmp_path / "structai-yjk.exe"
    fake_exe = tmp_path / "yjks.exe"
    fake_cli.write_text("", encoding="utf-8")
    fake_exe.write_text("", encoding="utf-8")

    monkeypatch.setattr(yjk_bridge, "find_yjk_cli", lambda: fake_cli)
    monkeypatch.setattr(yjk_runner, "discover_yjk_exe", lambda: fake_exe)
    monkeypatch.setattr(yjk_runner, "is_yjk_launcher_running", lambda: True)

    reg = build_default_registry()
    host = _DummyHost(_make_zero_load_frame_model())
    out = reg.execute("yjk_status", host, {})
    assert out.ok is True
    assert out.data["structai_yjk_cli_available"] is True
    assert out.data["yjk_available"] is True
    assert out.data["yjk_launcher_running"] is True


def test_yjk_export_ydb_exports_directly_to_chinese_target_without_temp(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    import structai.runners.yjk_bridge as yjk_bridge
    import structai.yjk.runner as yjk_runner

    stage_root = tmp_path / "unused_temp_stage"
    monkeypatch.setattr(yjk_runner, "DEFAULT_YJK_STAGE_ROOT", stage_root)

    captured: dict[str, Any] = {}

    def _fake_export_ydb(
        usm_path: str | Path,
        ydb_path: str | Path,
        **kwargs: Any,
    ) -> YdbExportReport:
        captured["usm_path"] = Path(usm_path)
        captured["ydb_path"] = Path(ydb_path)
        captured["kwargs"] = kwargs
        Path(ydb_path).parent.mkdir(parents=True, exist_ok=True)
        Path(ydb_path).write_bytes(b"SQLite-dummy-ydb")
        map_p = Path(ydb_path).with_suffix(".mapping.json")
        map_p.write_text('{"members": {}}', encoding="utf-8")
        return YdbExportReport(
            ok=True,
            input_usm=str(usm_path),
            output_ydb=str(ydb_path),
            mapping_path=str(map_p),
            story_count=2,
            joint_count=4,
            column_count=2,
            beam_count=1,
            section_count=2,
            load_count=0,
        )

    monkeypatch.setattr(yjk_bridge, "export_ydb", _fake_export_ydb)

    reg = build_default_registry()
    model_file = tmp_path / "扩建模型.usm"
    host = _DummyHost(
        _make_zero_load_frame_model(),
        model_path=model_file,
    )
    target_ydb = tmp_path / "输出" / "扩建模型.ydb"
    out = reg.execute(
        "yjk_export_ydb",
        host,
        {
            "ydb_path": str(target_ydb),
            "write_loads": True,
            "params": {
                "seismic_intensity": 30204,
                "site_class": 30303,
                "wind_pressure_kn_m2": 0.45,
            },
        },
    )
    assert out.ok is True
    assert captured["usm_path"] == model_file.resolve()
    assert captured["ydb_path"] == target_ydb.resolve()
    assert not stage_root.exists()
    assert captured["usm_path"].exists()
    pre = captured["kwargs"]["preprocess_params"]
    assert pre.seismic_intensity == 30204
    assert pre.site_class == 30303
    assert pre.wind_pressure_kn_m2 == pytest.approx(0.45)

    assert target_ydb.exists()
    assert target_ydb.with_suffix(".mapping.json").exists()
    assert out.data["output_ydb"] == str(target_ydb.resolve())
    assert out.data["column_count"] == 2
    assert out.data["load_count"] == 0


def test_yjk_run_and_pull_reloads_solved_usm(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    import structai.yjk.runner as yjk_runner

    stage_root = tmp_path / "ascii_stage"
    monkeypatch.setattr(yjk_runner, "DEFAULT_YJK_STAGE_ROOT", stage_root)

    model = _make_zero_load_frame_model()

    def _fake_run(
        self: Any,
        usm_path: str | Path,
        output_usm_path: str | Path,
        **_kwargs: Any,
    ) -> tuple[UsmModel, YjkRunSummary]:
        _ = (self, usm_path)
        save_usm(model, output_usm_path)
        return model, YjkRunSummary(
            ok=True,
            input_usm=str(usm_path),
            output_usm=str(output_usm_path),
            elapsed_s=12.5,
        )

    monkeypatch.setattr(yjk_runner.YjkRunner, "run", _fake_run)

    reg = build_default_registry()
    host = _DummyHost(model, model_path=tmp_path / "test_model.usm")
    out = reg.execute("yjk_run_and_pull", host, {"run_design": True})
    assert out.ok is True
    expected_out = tmp_path / "test_model_yjk_results.usm"
    assert expected_out.exists()
    assert host.loaded_paths == [expected_out.resolve()]


def test_yjk_read_results_parses_design_dir(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    import structai.yjk.out_parser as out_parser

    design_dir = tmp_path / "设计结果"
    design_dir.mkdir()

    def _fake_parse(_dir: Path) -> YjkParsedResults:
        return YjkParsedResults(
            concrete_unit_weight_kn_m3=25.0,
            dead_mass_t=120.5,
            live_mass_t=18.2,
            total_mass_t=138.7,
            modal_mass_x_pct=96.4,
            modal_mass_y_pct=95.8,
            torsion_period_ratio=0.78,
        )

    monkeypatch.setattr(out_parser, "parse_yjk_output_dir", _fake_parse)

    reg = build_default_registry()
    host = _DummyHost(_make_zero_load_frame_model())
    out = reg.execute("yjk_read_results", host, {"design_dir": str(design_dir)})
    assert out.ok is True
    assert out.data["dead_mass_t"] == pytest.approx(120.5)
    assert out.data["torsion_period_ratio"] == pytest.approx(0.78)
