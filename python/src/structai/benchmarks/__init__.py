"""Known-answer verification: closed-form benchmarks and solver-independent audits."""

from __future__ import annotations

from structai.benchmarks.cases import (
    BenchmarkCase,
    BenchmarkExpectation,
    all_cases,
    make_axial_case,
    make_cantilever_case,
    make_simply_supported_case,
)
from structai.benchmarks.equilibrium import (
    PatternAudit,
    audit_load_pattern,
    audit_model,
    polygon_area_m2,
)
from structai.benchmarks.runner import (
    BenchmarkReport,
    BenchmarkResult,
    audit_result_files,
    evaluate_case,
    run_etabs_benchmarks,
    write_audit_report,
    write_offline_pack,
)

__all__ = [
    "BenchmarkCase",
    "BenchmarkExpectation",
    "BenchmarkReport",
    "BenchmarkResult",
    "PatternAudit",
    "all_cases",
    "audit_load_pattern",
    "audit_model",
    "audit_result_files",
    "evaluate_case",
    "make_axial_case",
    "make_cantilever_case",
    "make_simply_supported_case",
    "polygon_area_m2",
    "run_etabs_benchmarks",
    "write_audit_report",
    "write_offline_pack",
]
