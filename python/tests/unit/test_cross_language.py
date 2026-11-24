from pathlib import Path

import numpy as np
import pytest

from structai.usm import assert_valid_usm, compute_csi_axes, load_usm, save_usm

REPO_ROOT = Path(__file__).resolve().parents[3]
FIXTURE_PATH = REPO_ROOT / "examples" / "frame_3story_usm.json"


def test_csharp_generated_fixture_validates_against_schema_and_axes(tmp_path: Path) -> None:
    if not FIXTURE_PATH.exists():
        pytest.skip(f"C# fixture not generated yet at {FIXTURE_PATH}")

    model = load_usm(FIXTURE_PATH)
    assert_valid_usm(model)

    assert len(model.nodes) == 36
    assert len(model.members) == 63
    assert len(model.areas) == 12

    node_xyz = {n.id: n.xyz for n in model.nodes}
    for m in model.members:
        py_ax = compute_csi_axes(node_xyz[m.i_node], node_xyz[m.j_node], beta_deg=m.beta)
        assert np.allclose(py_ax.e1, m.local_axes.e1, atol=1e-12)
        assert np.allclose(py_ax.e2, m.local_axes.e2, atol=1e-12)
        assert np.allclose(py_ax.e3, m.local_axes.e3, atol=1e-12)

    roundtrip_file = tmp_path / "rt.json"
    save_usm(model, roundtrip_file)
    rt = load_usm(roundtrip_file)
    assert len(rt.members) == len(model.members)
    assert len(rt.nodes) == len(model.nodes)
