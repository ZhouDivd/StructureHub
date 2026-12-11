"""Unit tests for Copilot EngineeringSkill router and sandboxed SDK validation/code-check helpers."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from structai.codes import CheckStatus
from structai.viewer.copilot.sandbox import (
    SandboxViolationError,
    run_usm_script,
    validate_script_ast,
)
from structai.viewer.copilot.skills import (
    BUILTIN_SKILLS,
    EngineeringSkill,
    SkillRouter,
)


def test_skills_module_has_zero_pyside6_imports() -> None:
    skills_path = (
        Path(__file__).resolve().parents[2]
        / "src"
        / "structai"
        / "viewer"
        / "copilot"
        / "skills.py"
    )
    tree = ast.parse(skills_path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert all(not alias.name.startswith("PySide6") for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert not (node.module or "").startswith("PySide6")


def test_builtin_skills_catalog_and_router_lookup() -> None:
    router = SkillRouter()
    skills = router.list_skills()
    assert len(skills) == 5
    assert [s.skill_id for s in skills] == [
        "space_grid_section_opt",
        "gb_code_exceedance_fix",
        "parametric_modeling_macro",
        "model_qa_and_results_audit",
        "zonal_beam_layout_and_dxf",
    ]
    assert tuple(skills) == BUILTIN_SKILLS

    opt = router.get("space_grid_section_opt")
    assert isinstance(opt, EngineeringSkill)
    assert opt.level == "L2"
    assert "mutate_sections" in opt.side_effects
    assert "trigger_etabs_solve" in opt.side_effects
    assert "TC_" in opt.instructions and "BC_" in opt.instructions and "WD_" in opt.instructions
    assert "L/250" in opt.instructions

    audit = router.get("model_qa_and_results_audit")
    assert audit is not None
    assert audit.level == "L1"
    assert audit.side_effects == ()
    assert router.get("nonexistent_skill") is None


@pytest.mark.parametrize(
    ("query", "expected_skill_id"),
    [
        ("帮我把曲面网架截面分级优化", "space_grid_section_opt"),
        ("查一下超限杆件并给出整改建议", "gb_code_exceedance_fix"),
        ("参数化建模生成曲面网壳", "parametric_modeling_macro"),
        ("帮我做一下模型体检和模态审计", "model_qa_and_results_audit"),
        ("600x25钢柱区域，X向主梁HN1100，Y向3道次梁HN800", "zonal_beam_layout_and_dxf"),
    ],
)
def test_skill_router_match_four_builtin_skills(query: str, expected_skill_id: str) -> None:
    router = SkillRouter()
    matched = router.match(query)
    assert matched is not None
    assert matched.skill_id == expected_skill_id


def test_skill_router_do_not_trigger_and_unmatched_queries() -> None:
    router = SkillRouter()

    # do_not_trigger guard blocks conceptual question from matching space_grid_section_opt
    matched_concept = router.match("空间网架截面优化原理是什么")
    assert matched_concept is None or matched_concept.skill_id != "space_grid_section_opt"
    assert matched_concept is None

    # Additional do_not_trigger guards across other skills
    assert router.match("规范条文是什么导致应力比计算这样") is None
    assert router.match("帮我手改一根曲面网壳杆件") is None
    assert router.match("检查模型后帮我删除并修改构件") is None

    # Completely unmatched or blank queries return None
    assert router.match("今天北京天气怎么样") is None
    assert router.match("   ") is None


def test_sandbox_allows_validate_usm_and_run_code_checks_inside_script() -> None:
    script = """
from structai.usm import validate_usm
from structai.codes import CheckStatus, run_code_checks

mat = gb_steel("Q355")
sec = parse_section("PIPE114x5", mat.id).model_copy(update={"id": "P114x5"})
n1 = Node(id="N1", xyz=(0.0, 0.0, 0.0), restraint=(True, True, True, False, False, False))
n2 = Node(id="N2", xyz=(4.0, 0.0, 0.0), restraint=(False, True, True, False, False, False))
m1 = Member(
    id="TC_1",
    i_node="N1",
    j_node="N2",
    section_id="P114x5",
    role="truss",
    local_axes=compute_csi_axes(n1.xyz, n2.xyz),
)
from structai.usm import MemberForceResult
results = UsmResults(
    member_forces={
        "DEAD": {
            "TC_1": MemberForceResult(
                stations=[0.0, 2.0, 4.0],
                p=[-120.0, -120.0, -120.0],
                v2=[0.0, 0.0, 0.0],
                v3=[0.0, 0.0, 0.0],
                t=[0.0, 0.0, 0.0],
                m2=[0.0, 0.0, 0.0],
                m3=[0.0, 0.0, 0.0],
            )
        }
    }
)
result_model = UsmModel(
    meta=ProjectMeta(project="SandboxCodeCheck"),
    materials=[mat],
    sections=[sec],
    nodes=[n1, n2],
    members=[m1],
    load_patterns=[LoadPattern(id="DEAD", type="dead", self_weight_factor=1.0)],
    results=results,
)
issues = validate_usm(result_model)
assert issues == []
report = run_code_checks(result_model)
assert report.counts["steel_total"] == 1
assert report.overall_status in (CheckStatus.PASS, CheckStatus.WARN, CheckStatus.FAIL)
print(f"code_status={report.overall_status.value},steel={report.counts['steel_total']}")
"""
    res = run_usm_script(script)
    assert res.model.meta.project == "SandboxCodeCheck"
    assert "steel=1" in res.stdout
    assert "code_status=" in res.stdout


def test_sandbox_injected_globals_validate_usm_and_run_code_checks_without_import() -> None:
    script = """
mat = gb_steel("Q355")
sec = parse_section("PIPE140x5", mat.id).model_copy(update={"id": "P140x5"})
n1 = Node(id="N1", xyz=(0.0, 0.0, 0.0), restraint=(True, True, True, False, False, False))
n2 = Node(id="N2", xyz=(3.0, 0.0, 0.0), restraint=(False, True, True, False, False, False))
m1 = Member(
    id="BC_1",
    i_node="N1",
    j_node="N2",
    section_id="P140x5",
    role="truss",
    local_axes=compute_csi_axes(n1.xyz, n2.xyz),
)
result_model = UsmModel(
    meta=Meta(project="InjectedSelfCheck"),
    materials=[mat],
    sections=[sec],
    nodes=[n1, n2],
    members=[m1],
)
assert validate_usm(result_model) == []
report = run_code_checks(result_model)
assert report.overall_status == CheckStatus.PASS
print(f"injected_status={report.overall_status.value}")
"""
    res = run_usm_script(script)
    assert res.model.meta.project == "InjectedSelfCheck"
    assert f"injected_status={CheckStatus.PASS.value}" in res.stdout


@pytest.mark.parametrize(
    "bad_code",
    [
        "import os\nx = os.getcwd()",
        "import sys",
        "import subprocess",
        "import pathlib",
        "import shutil",
        "import socket",
        "f = open('secret.txt', 'w')",
        "eval('1 + 1')",
        "exec('x = 1')",
        "x = ().__class__.__bases__[0].__subclasses__()",
        "from structai.codes import *",
        "from structai.codes.gb50017 import check_all_steel_members",
        "from structai import mcp_server",
    ],
)
def test_sandbox_still_blocks_unsafe_imports_and_builtins(bad_code: str) -> None:
    with pytest.raises(SandboxViolationError):
        validate_script_ast(bad_code)
    with pytest.raises(SandboxViolationError):
        run_usm_script(bad_code)
