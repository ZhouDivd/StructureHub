"""Unit tests for the StructAI.Yjk subprocess bridge and UTF-8 path roundtrip."""

from __future__ import annotations

from pathlib import Path

import pytest

from structai.runners.yjk_bridge import export_ydb, find_yjk_cli
from structai.usm import Material, Member, Meta, Node, Section, UsmModel, compute_csi_axes, save_usm


def test_export_ydb_preserves_utf8_paths(tmp_path: Path) -> None:
    exe = find_yjk_cli()
    if exe is None:
        pytest.skip("structai-yjk.exe not built")

    cjk_dir = tmp_path / "中文项目"
    cjk_dir.mkdir(parents=True, exist_ok=True)
    usm_path = cjk_dir / "model.json"
    ydb_path = cjk_dir / "out.ydb"

    p1 = (0.0, 0.0, 0.0)
    p2 = (0.0, 0.0, 3.6)
    model = UsmModel(
        meta=Meta(project="UTF8_YJK_Test"),
        materials=[Material(id="C30", type="concrete", grade="C30", e=3.0e7, nu=0.2, density=25.0)],
        sections=[Section(id="C400x400", shape="rect", dims={"b": 0.4, "h": 0.4}, material_id="C30")],
        nodes=[
            Node(id="N1", xyz=p1, restraint=(True, True, True, True, True, True)),
            Node(id="N2", xyz=p2),
        ],
        members=[
            Member(
                id="C1",
                i_node="N1",
                j_node="N2",
                section_id="C400x400",
                role="column",
                local_axes=compute_csi_axes(p1, p2),
            )
        ],
    )
    save_usm(model, usm_path)

    report = export_ydb(usm_path, ydb_path, cli_path=exe)
    assert report.ok is True
    assert "\ufffd" not in report.output_ydb
    assert "中文项目" in report.output_ydb
    assert Path(report.output_ydb).is_file()
