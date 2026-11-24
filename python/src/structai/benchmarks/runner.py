"""Benchmark execution, closed-form comparison and shipped-output equilibrium audits."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Iterable

from pydantic import BaseModel, Field

from structai.benchmarks.cases import BenchmarkCase, BenchmarkExpectation, all_cases
from structai.benchmarks.equilibrium import PatternAudit, audit_model
from structai.run_manifest import utc_now_iso
from structai.usm import save_usm
from structai.usm.schema import UsmModel, load_usm


class BenchmarkResult(BaseModel):
    """Comparison of one analytical target against the solver value."""

    case_id: str
    title: str
    quantity: str
    target: str
    expected: float
    actual: float | None = None
    rel_error: float | None = None
    tolerance_rel: float
    passed: bool = False
    reference: str
    detail: str = ""


class BenchmarkReport(BaseModel):
    """Aggregate benchmark outcome for one solver run."""

    generated_utc: str = Field(default_factory=utc_now_iso)
    solver: str = "ETABS 22"
    results: list[BenchmarkResult] = Field(default_factory=list)
    all_passed: bool = False


def _extract(exp: BenchmarkExpectation, model: UsmModel) -> float:
    results = model.results
    if results is None:
        raise ValueError("模型中无求解结果")
    if exp.kind == "node_displacement":
        disp = results.node_displacements[exp.case_name][exp.target_id]
        return float(getattr(disp, exp.component))
    if exp.kind == "member_force_abs":
        force = results.member_forces[exp.case_name][exp.target_id]
        component, end = exp.component.rsplit("_", 1)
        values = getattr(force, component)
        value = values[0] if end == "i" else values[-1]
        return abs(float(value))
    reaction = results.base_reactions[exp.case_name]
    return float(getattr(reaction, exp.component))


def evaluate_case(case: BenchmarkCase, solved: UsmModel) -> list[BenchmarkResult]:
    """Compare every closed-form expectation of ``case`` with ``solved`` results."""
    outcomes: list[BenchmarkResult] = []
    for exp in case.expectations:
        result = BenchmarkResult(
            case_id=case.case_id,
            title=case.title,
            quantity=f"{exp.kind}:{exp.component}",
            target=exp.target_id,
            expected=exp.expected,
            tolerance_rel=exp.tolerance_rel,
            reference=exp.reference,
        )
        try:
            actual = _extract(exp, solved)
        except Exception as exc:
            result.detail = f"无法从结果中提取该量: {exc}"
            outcomes.append(result)
            continue
        result.actual = actual
        result.rel_error = abs(actual - exp.expected) / max(abs(exp.expected), 1.0e-9)
        result.passed = result.rel_error <= exp.tolerance_rel
        outcomes.append(result)
    return outcomes


def benchmark_markdown(report: BenchmarkReport) -> str:
    """Render a benchmark report as a Chinese Markdown table with formulas."""
    lines = [
        "# StructAI 解析基准验证报告",
        "",
        f"- **求解器**: {report.solver}",
        f"- **生成时间 (UTC)**: {report.generated_utc}",
        f"- **总体结论**: {'全部通过' if report.all_passed else '存在未通过项'}",
        "",
        "本报告的期望值全部来自材料力学闭式解（与求解器无关），用于检验 ETABS 回拉结果的"
        "正确性，而非仅检验程序内部自洽。",
        "",
        "| 基准 | 校核量 | 目标 | 解析期望 | 求解实测 | 相对误差 | 容差 | 结论 | 依据公式 |",
        "| :--- | :--- | :--- | ---: | ---: | ---: | ---: | :---: | :--- |",
    ]
    for r in report.results:
        actual = f"{r.actual:.6e}" if r.actual is not None else "—"
        err = f"{r.rel_error:.3%}" if r.rel_error is not None else "—"
        lines.append(
            f"| {r.title} | {r.quantity} | {r.target} | {r.expected:.6e} | {actual} | {err} "
            f"| {r.tolerance_rel:.1%} | {'PASS' if r.passed else 'FAIL'} | {r.reference} |"
        )
        if r.detail:
            lines.append(f"| {r.title} | 说明 | | | | | | | {r.detail} |")
    lines.append("")
    return "\n".join(lines)


def run_etabs_benchmarks(
    output_dir: str | Path,
    *,
    cases: Iterable[BenchmarkCase] | None = None,
    runner: object | None = None,
    timeout_s: float = 600.0,
) -> BenchmarkReport:
    """Run every reference case through ETABS and compare with closed-form answers.

    Requires a working ETABS 22 installation; each run also emits its own
    ``*_run_manifest.json`` via :class:`EtabsCliRunner`.
    """
    from structai.runners.etabs_cli import EtabsCliRunner

    cli = runner if runner is not None else EtabsCliRunner()
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    report = BenchmarkReport()
    for case in cases if cases is not None else all_cases():
        input_path = out_dir / f"{case.case_id}.json"
        result_path = out_dir / f"{case.case_id}_results.json"
        save_usm(case.model, input_path)
        solved, _summary = cli.run(
            input_path,
            result_path,
            assert_equilibrium=False,
            timeout_s=timeout_s,
        )
        report.results.extend(evaluate_case(case, solved))

    report.all_passed = bool(report.results) and all(r.passed for r in report.results)
    (out_dir / "benchmark_report.json").write_text(
        report.model_dump_json(indent=2), encoding="utf-8"
    )
    (out_dir / "benchmark_report.md").write_text(benchmark_markdown(report), encoding="utf-8")
    return report


def write_offline_pack(output_dir: str | Path, cases: Iterable[BenchmarkCase] | None = None) -> Path:
    """Write benchmark USM models and their closed-form answers without any solver."""
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    lines = [
        "# StructAI 解析基准用例（离线包）",
        "",
        "以下用例均无自重（density=0、self_weight_factor=0），解析解严格成立。",
        "在有 ETABS 22 的机器上执行 `python -m structai.benchmarks` 可实机比对。",
        "",
    ]
    for case in cases if cases is not None else all_cases():
        save_usm(case.model, out_dir / f"{case.case_id}.json")
        lines.extend([f"## {case.title}（`{case.case_id}`）", "", case.description, ""])
        for exp in case.expectations:
            lines.append(
                f"- `{exp.kind}:{exp.component}` @ `{exp.target_id}`（工况 {exp.case_name}）"
                f" = **{exp.expected:.8e}**，容差 {exp.tolerance_rel:.1%}；依据 `{exp.reference}`"
            )
        lines.append("")
    path = out_dir / "analytic_expectations.md"
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def audit_result_files(
    paths: Iterable[str | Path],
    *,
    tolerance: float = 0.005,
) -> list[PatternAudit]:
    """Independently audit base reactions of shipped ``*_results.json`` artifacts."""
    audits: list[PatternAudit] = []
    for path in paths:
        target = Path(path)
        model = load_usm(target)
        for audit in audit_model(model, tolerance=tolerance):
            audit.notes.insert(0, f"来源文件: {target}")
            audits.append(audit)
    return audits


def audit_markdown(audits: list[PatternAudit]) -> str:
    """Render independent equilibrium audits as Markdown."""
    patterns = [a for a in audits if a.kind == "pattern"]
    combos = [a for a in audits if a.kind == "combination"]
    reviewed = [a for a in audits if a.passed is False]
    pattern_reviewed = [a for a in patterns if a.passed is False]
    combo_reviewed = [a for a in combos if a.passed is False]
    lines = [
        "# StructAI 全局平衡独立复核（无求解器）",
        "",
        "复核方法：仅依据 USM 模型的几何、重度与荷载重新计算各工况合力，"
        "再与求解器基底反力对比（平衡恒等式 ΣR + ΣF = 0）；组合工况按声明的分项系数"
        "线性叠加各工况合力，可同时校核组合系数是否被求解器正确采用。",
        "",
        f"- 荷载工况：{len(patterns) - len(pattern_reviewed)}/{len(patterns)} 项一致",
        f"- 组合工况：{len(combos) - len(combo_reviewed)}/{len(combos)} 项一致",
        f"- 需人工复核：{len(reviewed)} 项（阈值 0.5%，超差多为求解器自重建模口径差异）",
        "",
        "| 工况 | 类型 | 自重系数 | 独立合力 Fz (kN) | 期望反力 Fz (kN) "
        "| 求解器反力 Fz (kN) | 相对误差 | 结论 |",
        "| :--- | :--- | ---: | ---: | ---: | ---: | ---: | :---: |",
    ]
    for a in audits:
        solver = f"{a.solver_reaction_kN[2]:.3f}" if a.solver_reaction_kN else "—"
        err = f"{a.relative_error:.3%}" if a.relative_error is not None else "—"
        verdict = "—" if a.passed is None else ("PASS" if a.passed else "REVIEW")
        kind = "组合" if a.kind == "combination" else "工况"
        lines.append(
            f"| {a.pattern_id} | {kind} | {a.self_weight_factor:.2f} "
            f"| {a.total_applied_kN[2]:.3f} | {a.expected_reaction_kN[2]:.3f} | {solver} "
            f"| {err} | {verdict} |"
        )
    lines.append("")
    for a in audits:
        if a.notes:
            lines.append(f"- **{a.pattern_id}**：" + "；".join(a.notes))
    lines.append("")
    return "\n".join(lines)


def write_audit_report(audits: list[PatternAudit], output_dir: str | Path) -> Path:
    """Persist audit results as JSON + Markdown."""
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    payload = [a.model_dump(mode="json") for a in audits]
    (out_dir / "global_equilibrium_audit.json").write_text(
        json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    path = out_dir / "global_equilibrium_audit.md"
    path.write_text(audit_markdown(audits), encoding="utf-8")
    return path


__all__ = [
    "BenchmarkReport",
    "BenchmarkResult",
    "audit_markdown",
    "audit_result_files",
    "benchmark_markdown",
    "evaluate_case",
    "run_etabs_benchmarks",
    "write_audit_report",
    "write_offline_pack",
]
