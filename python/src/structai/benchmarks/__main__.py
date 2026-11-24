"""CLI: ``python -m structai.benchmarks`` — known-answer verification entry point."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from structai.benchmarks.runner import (
    audit_result_files,
    run_etabs_benchmarks,
    write_audit_report,
    write_offline_pack,
)


def main(argv: list[str] | None = None) -> int:
    """Run offline audits always; optionally run ETABS closed-form benchmarks."""
    parser = argparse.ArgumentParser(
        prog="structai-benchmarks",
        description="Closed-form structural benchmarks and solver-independent equilibrium audits.",
    )
    parser.add_argument("--repo-root", default=str(Path(__file__).resolve().parents[4]))
    parser.add_argument("--output", default="", help="默认 <repo-root>/output/benchmarks")
    parser.add_argument(
        "--offline",
        action="store_true",
        help="仅生成解析用例包并对已有 *_results.json 做独立平衡复核，不启动 ETABS。",
    )
    parser.add_argument("--audit-only", action="store_true", help="只做已有结果的独立平衡复核。")
    parser.add_argument(
        "--gate",
        action="store_true",
        help="CI 门禁：无自重工况（自重系数=0）必须与求解器反力一致（相对误差 0.005 以内），否则退出码 1。",
    )
    parser.add_argument("--timeout", type=float, default=600.0, help="单个基准 ETABS 超时（秒）。")
    args = parser.parse_args(argv)

    repo_root = Path(args.repo_root)
    out_dir = Path(args.output) if args.output else repo_root / "output" / "benchmarks"
    gate_failed: list[str] = []

    if not args.audit_only:
        pack = write_offline_pack(out_dir / "cases")
        print(f"[benchmarks] 解析用例包: {pack}")

    result_files = sorted(repo_root.glob("output/*_results.json"))
    if result_files:
        audits = audit_result_files(result_files)
        path = write_audit_report(audits, out_dir)
        review = [a for a in audits if a.passed is False]
        print(f"[benchmarks] 独立平衡复核: {path}（{len(audits)} 工况，{len(review)} 项需复核）")
        if args.gate:
            gate_failed = [
                f"{a.pattern_id}:{'缺反力' if a.passed is None else f'{a.relative_error:.3%}'}"
                for a in audits
                if a.self_weight_factor == 0.0 and a.passed is not True
            ]
            if gate_failed:
                print("[benchmarks] 门禁未通过（无自重工况应精确一致）: " + ", ".join(gate_failed))
    else:
        print("[benchmarks] 未找到 output/*_results.json，跳过独立平衡复核")
        if args.gate:
            gate_failed = ["未找到待复核的 output/*_results.json"]

    if args.offline or args.audit_only:
        return 1 if gate_failed else 0

    report = run_etabs_benchmarks(out_dir / "etabs", timeout_s=args.timeout)
    print(
        f"[benchmarks] ETABS 解析基准: {len(report.results)} 项，"
        f"all_passed={report.all_passed}，报告目录 {out_dir / 'etabs'}"
    )
    return 0 if report.all_passed else 1


if __name__ == "__main__":
    sys.exit(main())
