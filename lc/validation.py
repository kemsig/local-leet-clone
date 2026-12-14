"""Validation: schema errors with JSON paths, semantic checks, pack loading,
and the reference-solution self-check.

Error objects carry a ``path`` like ``hidden_tests[2].output`` so agents (and
humans) can iterate against the validator without guessing what broke.
"""

from __future__ import annotations

import ast
import json
import re
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError as PydanticValidationError

from .runner import run_tests, specs_from_problem
from .schema import Problem


@dataclass
class ValidationError:
    path: str  # "" for top-level; e.g. "hidden_tests[2].output"
    message: str

    def to_dict(self) -> dict[str, str]:
        return {"path": self.path, "message": self.message}

    def __str__(self) -> str:
        return f"{self.path or '<root>'}: {self.message}" if self.path else f"<root>: {self.message}"


def _format_loc(loc: tuple[Any, ...]) -> str:
    parts: list[str] = []
    for item in loc:
        if isinstance(item, int):
            parts.append(f"[{item}]")
        else:
            parts.append(f".{item}" if parts else str(item))
    return "".join(parts)


def _clean_msg(msg: str) -> str:
    """Strip pydantic's 'Value error, ' prefix from validator messages."""
    return msg.removeprefix("Value error, ")


def validate_problem(
    data: Any,
    *,
    known_ids: set[str] | None = None,
    exclude_id: str | None = None,
) -> tuple[Problem | None, list[ValidationError]]:
    """Validate a raw problem dict.

    Returns ``(problem, errors)``. ``problem`` is returned whenever the data
    parsed (even with semantic errors), so callers can still inspect it or run
    the reference check; treat the input as valid only when ``errors`` is empty.
    """
    errors: list[ValidationError] = []
    try:
        problem = Problem.model_validate(data)
    except PydanticValidationError as exc:
        for err in exc.errors():
            errors.append(ValidationError(_format_loc(err["loc"]), _clean_msg(err["msg"])))
        return None, errors

    # Semantic: template must define the entry point (function or class).
    if not problem.template.strip():
        errors.append(ValidationError("template", "template must not be empty"))
    elif problem.kind == "class":
        if not re.search(rf"class\s+{re.escape(problem.entry_point)}\b", problem.template):
            errors.append(
                ValidationError(
                    "template",
                    f"template must define class '{problem.entry_point}' "
                    f"(expected 'class {problem.entry_point}:' in the template)",
                )
            )
    elif not re.search(rf"def\s+{re.escape(problem.entry_point)}\s*\(", problem.template):
        errors.append(
            ValidationError(
                "template",
                f"template must define entry_point '{problem.entry_point}' "
                f"(expected 'def {problem.entry_point}(...)' in the template)",
            )
        )

    # Semantic: declared methods must exist on the class in the template.
    if problem.kind == "class" and problem.methods and problem.template.strip():
        errors.extend(_check_methods_against_template(problem))

    # Semantic: class-kind test cases must have a valid operation sequence.
    if problem.kind == "class":
        errors.extend(_check_class_tests(problem))

    # Semantic: no clashing ids with the existing library (at import time).
    if known_ids is not None and problem.id in known_ids and problem.id != exclude_id:
        errors.append(
            ValidationError(
                "id",
                f"a problem with id '{problem.id}' already exists "
                "(use import --force to overwrite)",
            )
        )

    return problem, errors


def _check_methods_against_template(problem: Problem) -> list[ValidationError]:
    """Every declared method (except a constructor row named after the class)
    must exist on the class in the template."""
    errors: list[ValidationError] = []
    try:
        tree = ast.parse(problem.template)
    except SyntaxError:
        return errors  # template syntax is the solution's problem, not ours
    cls = None
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == problem.entry_point:
            cls = node
            break
    if cls is None:
        return errors  # regex check already reported the missing class
    defined = {
        n.name for n in cls.body
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    for i, m in enumerate(problem.methods):
        if m.name == problem.entry_point:
            continue  # constructor row
        if m.name not in defined:
            errors.append(
                ValidationError(
                    f"methods[{i}].name",
                    f"'{m.name}' is not defined on class "
                    f"'{problem.entry_point}' in the template",
                )
            )
    return errors


_MAX_GEN_TOTAL = 1_000_000


def _validate_generator(gen: Any, path: str, class_name: str) -> list[ValidationError]:
    errors: list[ValidationError] = []
    if not isinstance(gen, dict):
        return [ValidationError(path, "generator must be an object")]
    seed = gen.get("seed")
    if not isinstance(seed, int) or isinstance(seed, bool):
        errors.append(ValidationError(f"{path}.seed", "seed must be an integer"))
    phases = gen.get("phases")
    if not isinstance(phases, list) or not phases:
        errors.append(ValidationError(f"{path}.phases", "phases must be a non-empty list"))
        return errors
    total = 0
    for pi, phase in enumerate(phases):
        ppath = f"{path}.phases[{pi}]"
        if not isinstance(phase, dict):
            errors.append(ValidationError(ppath, "phase must be an object"))
            continue
        method = phase.get("method")
        if not isinstance(method, str) or not method.isidentifier() or method.startswith("_"):
            errors.append(
                ValidationError(f"{ppath}.method", "method must be a public identifier")
            )
        elif method == class_name:
            errors.append(
                ValidationError(f"{ppath}.method", "constructor is inserted automatically; do not list it")
            )
        count = phase.get("count")
        if not isinstance(count, int) or isinstance(count, bool) or not (1 <= count <= 500_000):
            errors.append(
                ValidationError(f"{ppath}.count", "count must be an integer in [1, 500000]")
            )
            count = 0
        total += count if isinstance(count, int) and count > 0 else 0
        args = phase.get("args", [])
        if not isinstance(args, list):
            errors.append(ValidationError(f"{ppath}.args", "args must be a list"))
            continue
        for ai, arg in enumerate(args):
            apath = f"{ppath}.args[{ai}]"
            if isinstance(arg, dict):
                if "pair" in arg:
                    pair = arg["pair"]
                    ok = (isinstance(pair, list) and len(pair) == 2
                          and all(isinstance(x, int) and not isinstance(x, bool) for x in pair)
                          and pair[0] <= pair[1])
                    if not ok:
                        errors.append(
                            ValidationError(apath, "pair must be [lo, hi] with lo <= hi (ints)")
                        )
                    elif "width" in arg:
                        w = arg["width"]
                        if not (isinstance(w, int) and not isinstance(w, bool)
                                and 0 <= w <= pair[1] - pair[0]):
                            errors.append(
                                ValidationError(apath, "width must be an int in [0, hi - lo]")
                            )
                elif "const" not in arg:
                    errors.append(
                        ValidationError(apath, "arg spec must be [lo, hi], {'pair': [lo, hi]} (optionally with 'width') or {'const': v}")
                    )
            elif (isinstance(arg, list) and len(arg) == 2
                  and all(isinstance(x, int) and not isinstance(x, bool) for x in arg)
                  and arg[0] <= arg[1]):
                pass  # uniform int range [lo, hi]
            else:
                errors.append(
                    ValidationError(apath, "arg spec must be [lo, hi], {'pair': [lo, hi]} (optionally with 'width') or {'const': v}")
                )
    if total > _MAX_GEN_TOTAL:
        errors.append(ValidationError(f"{path}.phases", f"total generated calls ({total}) exceed {_MAX_GEN_TOTAL}"))
    return errors


def _validate_class_test_case(
    raw: Any, path: str, class_name: str
) -> list[ValidationError]:
    """Validate one operation-sequence test case of a class problem."""
    if not isinstance(raw, dict):
        return [ValidationError(path, "test case must be an object")]
    errors: list[ValidationError] = []
    inp = raw.get("input")
    out = raw.get("output")
    if not isinstance(inp, dict):
        return [ValidationError(f"{path}.input", "input must be an object")]

    if "generator" in inp:
        errors.extend(_validate_generator(inp["generator"], f"{path}.input.generator", class_name))
        if out is not None:
            errors.append(
                ValidationError(f"{path}.output", "generator tests are performance-only; output must be null")
            )
        return errors

    ops = inp.get("operations")
    args = inp.get("arguments")
    if not isinstance(ops, list) or not ops:
        errors.append(ValidationError(f"{path}.input.operations", "operations must be a non-empty list of strings"))
        ops = []
    if not isinstance(args, list):
        errors.append(ValidationError(f"{path}.input.arguments", "arguments must be a list of argument lists"))
        args = []
    if not isinstance(out, list):
        errors.append(ValidationError(f"{path}.output", "output must be a list parallel to operations"))
        out = []
    if len(ops) != len(args):
        errors.append(ValidationError(f"{path}.input", f"operations ({len(ops)}) and arguments ({len(args)}) must have equal length"))
    if len(ops) != len(out):
        errors.append(ValidationError(f"{path}.output", f"output ({len(out)}) must have equal length to operations ({len(ops)})"))

    seen_constructor = False
    if ops and isinstance(ops[0], str) and ops[0] != class_name:
        errors.append(
            ValidationError(
                f"{path}.input.operations[0]",
                f"first operation must be the constructor '{class_name}'",
            )
        )
    for i, (op, arg) in enumerate(zip(ops, args)):
        ipath = f"{path}.input"
        if not isinstance(op, str):
            errors.append(ValidationError(f"{ipath}.operations[{i}]", "operation must be a string"))
            continue
        if not isinstance(arg, list):
            errors.append(ValidationError(f"{ipath}.arguments[{i}]", "each arguments entry must be a list"))
        if op.startswith("_"):
            errors.append(
                ValidationError(f"{ipath}.operations[{i}]", f"operation '{op}' is private/dunder and cannot be dispatched")
            )
        if op == class_name:
            if i != 0:
                errors.append(
                    ValidationError(f"{ipath}.operations[{i}]", "constructor may only be the first operation")
                )
            seen_constructor = True
    return errors


def _check_class_tests(problem: Problem) -> list[ValidationError]:
    """Validate every example/hidden test of a class problem against the raw
    input data (pydantic only guarantees input is an object)."""
    errors: list[ValidationError] = []
    # re-read raw test dicts from the serialized form to keep exact values
    data = problem.model_dump(mode="json")
    for phase in ("examples", "hidden_tests"):
        for i, raw in enumerate(data.get(phase) or []):
            errors.extend(
                _validate_class_test_case(raw, f"{phase}[{i}]", problem.entry_point)
            )
    return errors


def load_pack(data: Any) -> tuple[list[Any], list[ValidationError]]:
    """Normalize an imported file into a list of raw problem dicts.

    Accepts: a single problem object, a bare array of problems, or a pack
    object ``{"kind": "leetcode-local-pack", "problems": [...]}`` (also
    accepted: any object with a "problems" list).
    """
    errors: list[ValidationError] = []
    if isinstance(data, list):
        return data, errors
    if isinstance(data, dict):
        if data.get("kind") == "leetcode-local-pack" or "problems" in data:
            problems = data.get("problems")
            if isinstance(problems, list):
                return problems, errors
            errors.append(
                ValidationError("problems", "pack 'problems' field must be a list")
            )
            return [], errors
        return [data], errors
    errors.append(ValidationError("", "file must contain a JSON object or array"))
    return [], errors


def find_duplicate_ids(raw_problems: list[Any]) -> list[ValidationError]:
    """Intra-file duplicate id check (used by validate/import before store check)."""
    errors: list[ValidationError] = []
    seen: dict[str, int] = {}
    for i, raw in enumerate(raw_problems):
        pid = raw.get("id") if isinstance(raw, dict) else None
        if not isinstance(pid, str):
            continue
        if pid in seen:
            errors.append(
                ValidationError(
                    f"[{i}].id",
                    f"duplicate id '{pid}' (first seen at [{seen[pid]}])",
                )
            )
        else:
            seen[pid] = i
    return errors


def verify_reference(
    problem: Problem, *, time_seconds: float | None = None
) -> list[ValidationError]:
    """Run the reference solution against all test cases; return mismatches.

    This is the self-check that catches LLM/hand-written expected outputs that
    disagree with a known-good solution. Returns [] when there is no reference
    solution or everything passes.
    """
    if not problem.reference_solution:
        return []
    specs = specs_from_problem(problem)
    if not specs:
        return []
    report = run_tests(
        problem.reference_solution,
        problem.entry_point,
        specs,
        time_seconds=time_seconds or problem.limits.time_seconds,
        memory_mb=problem.limits.memory_mb,
        kind=problem.kind,
    )
    errors: list[ValidationError] = []
    if report.fatal:
        errors.append(
            ValidationError(
                "reference_solution",
                f"reference solution failed to run: {report.fatal}",
            )
        )
        return errors
    for result in report.results:
        if result.passed:
            continue
        field = (
            "examples" if result.spec.phase == "example" else "hidden_tests"
        )
        path = f"reference_solution ({field}[{result.spec.number - 1}])"
        if result.status == "failed":
            detail = (
                f"expected {json.dumps(result.spec.output)}, "
                f"got {json.dumps(result.actual)}"
            )
            if result.failed_at is not None:
                detail = f"first difference at operation #{result.failed_at}; {detail}"
        elif result.status == "tle":
            detail = result.error or "timed out"
        elif result.status == "not_serializable":
            detail = f"result not JSON-serializable: {result.actual_repr}"
        else:
            detail = result.error or result.status
        errors.append(
            ValidationError(path, f"reference solution fails {result.spec.label}: {detail}")
        )
    return errors