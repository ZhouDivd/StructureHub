"""Restricted AST-validated Python sandbox for parametric USM modeling scripts."""

from __future__ import annotations

import ast
import io
import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from structai.codes import CheckStatus, run_code_checks
from structai.usm import (
    AnalysisOptions,
    Area,
    AreaLoad,
    Combination,
    LineLoad,
    LoadPattern,
    Loads,
    LocalAxes,
    Material,
    Member,
    Meta,
    Node,
    PointLoad,
    Section,
    TemperatureLoad,
    UsmModel,
    UsmResults,
    compute_csi_axes,
    gb_concrete,
    gb_steel,
    parse_section,
    validate_usm,
)


class SandboxViolationError(ValueError):
    """Raised when a user/Copilot script violates AST or runtime sandbox rules."""


@dataclass
class ScriptRunResult:
    """Output of running a validated parametric USM modeling script."""

    model: UsmModel
    stdout: str
    summary: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


_ALLOWED_SIMPLE_MODULES: frozenset[str] = frozenset(
    {
        "math",
        "numpy",
        "itertools",
        "statistics",
        "collections",
        "dataclasses",
        "typing",
    }
)

_FORBIDDEN_CALLS: frozenset[str] = frozenset(
    {
        "open",
        "eval",
        "exec",
        "compile",
        "__import__",
        "globals",
        "locals",
        "vars",
        "getattr",
        "setattr",
        "delattr",
        "breakpoint",
        "input",
        "dir",
    }
)


_ALLOWED_STRUCTAI_CODES_SYMBOLS: frozenset[str] = frozenset(
    {
        "run_code_checks",
        "CheckStatus",
    }
)


def _is_allowed_module(module_name: str) -> bool:
    name = (module_name or "").strip()
    if not name:
        return False
    if name in ("structai", "structai.usm", "structai.codes") or name.startswith("structai.usm."):
        return True
    top = name.split(".", 1)[0]
    return top in _ALLOWED_SIMPLE_MODULES


def validate_script_ast(code: str) -> ast.Module:
    """Parse ``code`` and verify it only uses allow-listed imports and safe operations."""
    tree = ast.parse(code, mode="exec")

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if not _is_allowed_module(alias.name):
                    raise SandboxViolationError(
                        f"Import of '{alias.name}' is not allowed in the USM sandbox."
                    )
        elif isinstance(node, ast.ImportFrom):
            if node.level != 0 or not node.module:
                raise SandboxViolationError("Relative imports are not allowed in the USM sandbox.")
            if not _is_allowed_module(node.module):
                raise SandboxViolationError(f"Import from '{node.module}' is not allowed in the USM sandbox.")
            if node.module == "structai":
                for alias in node.names:
                    if alias.name not in ("usm", "codes"):
                        raise SandboxViolationError(
                            f"Import 'from structai import {alias.name}' is not allowed; "
                            "only 'structai.usm' and 'structai.codes' may be imported."
                        )
            elif node.module == "structai.codes":
                for alias in node.names:
                    if alias.name not in _ALLOWED_STRUCTAI_CODES_SYMBOLS:
                        raise SandboxViolationError(
                            f"Import 'from structai.codes import {alias.name}' is not allowed; "
                            "only 'run_code_checks' and 'CheckStatus' may be imported."
                        )
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in _FORBIDDEN_CALLS:
                raise SandboxViolationError(f"Call to '{node.func.id}()' is not allowed in the USM sandbox.")
            if isinstance(node.func, ast.Attribute) and node.func.attr in _FORBIDDEN_CALLS:
                raise SandboxViolationError(
                    f"Call to '.{node.func.attr}()' is not allowed in the USM sandbox."
                )
        elif isinstance(node, ast.Attribute):
            if node.attr.startswith("__") or node.attr.endswith("__"):
                raise SandboxViolationError(
                    f"Dunder attribute access '.{node.attr}' is forbidden in the USM sandbox."
                )
        elif isinstance(node, ast.Name):
            if node.id == "__builtins__":
                raise SandboxViolationError("Access to '__builtins__' is forbidden in the USM sandbox.")

    return tree


def _safe_import(
    name: str,
    globals_dict: dict[str, Any] | None = None,
    locals_dict: dict[str, Any] | None = None,
    fromlist: tuple[str, ...] | list[str] = (),
    level: int = 0,
) -> Any:
    if level != 0 or not _is_allowed_module(name):
        raise SandboxViolationError(f"Import of '{name}' is not allowed in the USM sandbox.")
    if name == "structai" and fromlist:
        for item in fromlist:
            if item not in ("usm", "codes"):
                raise SandboxViolationError(
                    f"Import 'from structai import {item}' is not allowed in the USM sandbox."
                )
    elif name == "structai.codes" and fromlist:
        for item in fromlist:
            if item not in _ALLOWED_STRUCTAI_CODES_SYMBOLS:
                raise SandboxViolationError(
                    f"Import 'from structai.codes import {item}' is not allowed in the USM sandbox."
                )
    return __import__(name, globals_dict, locals_dict, fromlist, level)


class _ReadOnlyUnderlayView:
    """Read-only proxy exposing loaded DXF/PDF underlay geometry and text inside the USM sandbox."""

    def __init__(self, doc: Any) -> None:
        self._doc = doc

    @property
    def source_path(self) -> str:
        return str(getattr(self._doc, "source_path", "") or "")

    @property
    def source_format(self) -> str:
        return str(getattr(self._doc, "source_format", "") or "")

    @property
    def unit_scale_to_m(self) -> float:
        return float(getattr(self._doc, "unit_scale_to_m", 1.0) or 1.0)

    @property
    def layers(self) -> dict[str, dict[str, Any]]:
        raw = getattr(self._doc, "layers", {}) or {}
        return {
            str(name): {
                "visible": bool(getattr(st, "visible", True)),
                "segment_count": int(getattr(st, "segment_count", 0)),
                "text_count": int(getattr(st, "text_count", 0)),
            }
            for name, st in raw.items()
        }

    def bounds(self) -> tuple[float, float, float, float] | None:
        fn = getattr(self._doc, "bounds", None)
        return tuple(fn()) if callable(fn) else None  # type: ignore[return-value]

    def segments(
        self, layers: list[str] | tuple[str, ...] | None = None
    ) -> list[tuple[float, float, float, float, str]]:
        segs = self._doc.visible_segments_array()
        seg_layers = self._doc.visible_segment_layers()
        wanted = {str(x).lower() for x in layers} if layers else None
        out: list[tuple[float, float, float, float, str]] = []
        for i in range(len(segs)):
            lyr = str(seg_layers[i])
            if wanted is not None and lyr.lower() not in wanted:
                continue
            out.append(
                (
                    float(segs[i, 0]),
                    float(segs[i, 1]),
                    float(segs[i, 2]),
                    float(segs[i, 3]),
                    lyr,
                )
            )
        return out

    def texts(self, layers: list[str] | tuple[str, ...] | None = None) -> list[dict[str, Any]]:
        wanted = {str(x).lower() for x in layers} if layers else None
        out: list[dict[str, Any]] = []
        for t in self._doc.visible_texts():
            lyr = str(getattr(t, "layer", ""))
            if wanted is not None and lyr.lower() not in wanted:
                continue
            out.append(
                {
                    "text": str(getattr(t, "text", "")),
                    "xy": [float(t.position[0]), float(t.position[1])],
                    "layer": lyr,
                }
            )
        return out


def run_usm_script(
    code: str,
    current_model: UsmModel | None = None,
    *,
    underlay: Any | None = None,
) -> ScriptRunResult:
    """Validate and execute a parametric USM modeling script in a restricted namespace."""
    tree = validate_script_ast(code)
    compiled = compile(tree, filename="<copilot_usm_script>", mode="exec")

    stdout_buf = io.StringIO()

    def _safe_print(*args: Any, sep: str = " ", end: str = "\n", **kwargs: Any) -> None:
        if "file" in kwargs and kwargs["file"] is not None:
            raise SandboxViolationError("Redirecting print(file=...) is not allowed in sandbox.")
        print(*args, sep=sep, end=end, file=stdout_buf)

    safe_builtins: dict[str, Any] = {
        "abs": abs,
        "all": all,
        "any": any,
        "bool": bool,
        "dict": dict,
        "enumerate": enumerate,
        "filter": filter,
        "float": float,
        "int": int,
        "isinstance": isinstance,
        "iter": iter,
        "len": len,
        "list": list,
        "map": map,
        "max": max,
        "min": min,
        "next": next,
        "pow": pow,
        "print": _safe_print,
        "range": range,
        "reversed": reversed,
        "round": round,
        "set": set,
        "slice": slice,
        "sorted": sorted,
        "str": str,
        "sum": sum,
        "tuple": tuple,
        "zip": zip,
        "ValueError": ValueError,
        "RuntimeError": RuntimeError,
        "TypeError": TypeError,
        "KeyError": KeyError,
        "IndexError": IndexError,
        "Exception": Exception,
        "__build_class__": __build_class__,
        "__import__": _safe_import,
    }

    ns: dict[str, Any] = {
        "__builtins__": safe_builtins,
        "__name__": "__copilot_sandbox__",
        "math": math,
        "np": np,
        "UsmModel": UsmModel,
        "Node": Node,
        "Member": Member,
        "Area": Area,
        "Material": Material,
        "Section": Section,
        "LoadPattern": LoadPattern,
        "Loads": Loads,
        "LoadsContainer": Loads,
        "LocalAxes": LocalAxes,
        "PointLoad": PointLoad,
        "LineLoad": LineLoad,
        "AreaLoad": AreaLoad,
        "TemperatureLoad": TemperatureLoad,
        "Combination": Combination,
        "Meta": Meta,
        "ProjectMeta": Meta,
        "AnalysisOptions": AnalysisOptions,
        "UsmResults": UsmResults,
        "compute_csi_axes": compute_csi_axes,
        "gb_steel": gb_steel,
        "gb_concrete": gb_concrete,
        "parse_section": parse_section,
        "validate_usm": validate_usm,
        "run_code_checks": run_code_checks,
        "CheckStatus": CheckStatus,
        "model": current_model.model_copy(deep=True) if current_model is not None else None,
        "underlay": _ReadOnlyUnderlayView(underlay) if underlay is not None else None,
    }

    exec(compiled, ns, ns)

    out_model = ns.get("result_model")
    if out_model is None:
        out_model = ns.get("model")
    if not isinstance(out_model, UsmModel):
        raise ValueError("Script must define a valid UsmModel in 'result_model' or 'model'.")

    issues = validate_usm(out_model)
    if issues:
        raise ValueError("Script produced an invalid USM model:\n- " + "\n- ".join(issues))

    warnings: list[str] = []
    if not out_model.nodes:
        warnings.append("Model contains 0 nodes.")
    if not out_model.members and not out_model.areas:
        warnings.append("Model contains 0 members and 0 areas.")
    if out_model.nodes and not any(any(n.restraint) for n in out_model.nodes):
        warnings.append("Model has no restrained support nodes.")

    summary: dict[str, Any] = {
        "project": out_model.meta.project,
        "nodes": len(out_model.nodes),
        "members": len(out_model.members),
        "areas": len(out_model.areas),
        "sections": len(out_model.sections),
        "materials": len(out_model.materials),
        "load_patterns": len(out_model.load_patterns),
        "point_loads": len(out_model.loads.point),
        "line_loads": len(out_model.loads.line),
        "slab_line_loads": len(out_model.loads.slab_line),
    }

    return ScriptRunResult(
        model=out_model,
        stdout=stdout_buf.getvalue(),
        summary=summary,
        warnings=warnings,
    )


__all__ = [
    "SandboxViolationError",
    "ScriptRunResult",
    "run_usm_script",
    "validate_script_ast",
]
