"""Validation: schema errors with JSON paths, semantic checks, pack loading,
and the reference-solution self-check.

Error objects carry a ``path`` like ``hidden_tests[2].output`` so agents (and
humans) can iterate against the validator without guessing what broke.
"""

from __future__ import annotations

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

    # Semantic: template must define the entry point.
    if not problem.template.strip():
        errors.append(ValidationError("template", "template must not be empty"))
    elif not re.search(
        rf"def\s+{re.escape(problem.entry_point)}\s*\(", problem.template
    ):
        errors.append(
            ValidationError(
                "template",
                f"template must define entry_point '{problem.entry_point}' "
                f"(expected 'def {problem.entry_point}(...)' in the template)",
            )
        )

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