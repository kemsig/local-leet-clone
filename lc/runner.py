"""Parent-side test execution: spawn the harness, enforce wall-clock limits,
compare results against expected outputs.

Comparison semantics (documented in docs/PROBLEM_SCHEMA.md):

* Structural JSON equality: lists are ordered, dicts ignore key order.
* Booleans are *not* numbers: ``true != 1`` (stricter than Python ``==``),
  applied recursively so ``[true] != [1]``.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

HARNESS_PATH = Path(__file__).resolve().parent / "harness.py"

#: Execution backends. "subprocess" (default) is dependency-free and works
#: offline; "docker" adds real isolation (network cut, cap drop, enforced
#: memory limits) but requires Docker running *and* the image pre-pulled —
#: important if you plan to use it on a flight.
DEFAULT_EXECUTOR = "subprocess"
DEFAULT_DOCKER_IMAGE = "python:3.12-slim"


def _resolve_executor(executor: str | None) -> str:
    return executor or os.environ.get("LC_EXECUTOR", DEFAULT_EXECUTOR)


def _docker_image() -> str:
    return os.environ.get("LC_DOCKER_IMAGE", DEFAULT_DOCKER_IMAGE)


def _build_docker_command(memory_mb: int | None) -> list[str]:
    """Isolated container: no network, no caps, no new privileges, pid cap,
    read-only rootfs with tmpfs scratch space, memory (+swap) capped."""
    image = _docker_image()
    mem = f"{memory_mb or 512}m"
    return [
        "docker", "run", "--rm", "-i",
        "--network=none",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--pids-limit=256",
        f"--memory={mem}",
        f"--memory-swap={mem}",
        "--read-only",
        "--tmpfs", "/tmp",
        "--tmpfs", "/work",
        "-w", "/work",
        "-v", f"{HARNESS_PATH}:/harness.py:ro",
        image,
        "python", "/harness.py",
    ]

#: statuses: passed | failed | error | tle | timeout | not_serializable
PASS_STATUSES = {"passed"}


def json_equal(a: Any, b: Any) -> bool:
    """Strict JSON equality (bool != number, recursive)."""
    if isinstance(a, bool) != isinstance(b, bool):
        return False
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(json_equal(x, y) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(json_equal(a[k], b[k]) for k in a)
    if isinstance(a, (list, dict)) or isinstance(b, (list, dict)):
        return False
    return a == b


@dataclass
class TestSpec:
    """One test case with reporting metadata."""

    __test__ = False  # pytest: don't try to collect this as a test class

    phase: str  # "example" | "hidden"
    number: int  # 1-based within its phase
    input: dict[str, Any]
    output: Any

    @property
    def label(self) -> str:
        name = "Example" if self.phase == "example" else "Hidden"
        return f"{name} {self.number}"


@dataclass
class TestResult:
    spec: TestSpec
    status: str
    runtime_ms: float | None = None
    actual: Any = None
    actual_repr: str | None = None
    stdout: str | None = None
    error: str | None = None
    traceback: str | None = None
    #: class-kind: index of the first operation whose output mismatched
    failed_at: int | None = None
    #: class-kind: operation index where a harness-side error/TLE occurred
    op_index: int | None = None

    @property
    def passed(self) -> bool:
        return self.status == "passed"

    def to_dict(self) -> dict[str, Any]:
        return {
            "label": self.spec.label,
            "phase": self.spec.phase,
            "number": self.spec.number,
            "status": self.status,
            "runtime_ms": self.runtime_ms,
            "input": self.spec.input,
            "expected": self.spec.output,
            "actual": self.actual,
            "actual_repr": self.actual_repr,
            "stdout": self.stdout,
            "error": self.error,
            "traceback": self.traceback,
            "failed_at": self.failed_at,
            "op_index": self.op_index,
        }


@dataclass
class RunReport:
    results: list[TestResult]
    total_ms: float = 0.0
    fatal: str | None = None
    fatal_traceback: str | None = None
    #: "compile" | "exec" | "entry_point" when the solution failed to load
    fatal_phase: str | None = None

    @property
    def all_passed(self) -> bool:
        return bool(self.results) and all(r.passed for r in self.results)

    def to_dict(self) -> dict[str, Any]:
        return {
            "results": [r.to_dict() for r in self.results],
            "total_ms": round(self.total_ms, 3),
            "all_passed": self.all_passed,
            "fatal": self.fatal,
            "fatal_traceback": self.fatal_traceback,
            "fatal_phase": self.fatal_phase,
        }


def _unresponsive_report(
    specs: list[TestSpec], fatal: str, stderr: str | None = None
) -> RunReport:
    results = [TestResult(spec=spec, status="timeout") for spec in specs]
    return RunReport(
        results=results,
        total_ms=0.0,
        fatal=fatal,
        fatal_traceback=(stderr or None),
    )


def run_tests(
    solution_src: str,
    entry_point: str,
    specs: list[TestSpec],
    *,
    time_seconds: float = 5.0,
    memory_mb: int | None = None,
    wall_extra: float = 15.0,
    executor: str | None = None,
    kind: str = "function",
) -> RunReport:
    """Run ``solution_src`` against every spec in one harness subprocess.

    Each test gets ``time_seconds`` (SIGALRM inside the harness); the whole
    subprocess gets a generous wall-clock backstop on top. ``executor`` is
    "subprocess" (default) or "docker"; falls back to ``LC_EXECUTOR``.
    ``kind`` is "function" or "class" (operation-sequence execution).
    """
    if not specs:
        return RunReport(results=[])

    executor = _resolve_executor(executor)
    if executor == "docker":
        if not shutil.which("docker"):
            return _unresponsive_report(
                specs,
                "docker executor requested but the 'docker' CLI was not found "
                "(install Docker, or unset LC_EXECUTOR / pass --executor subprocess)",
            )
        command = _build_docker_command(memory_mb)
    elif executor == "subprocess":
        command = [sys.executable, str(HARNESS_PATH)]
    else:
        return _unresponsive_report(
            specs,
            f"unknown executor '{executor}' (use 'subprocess' or 'docker')",
        )

    request = {
        "solution_src": solution_src,
        "entry_point": entry_point,
        "test_cases": [{"input": spec.input} for spec in specs],
        "time_seconds": time_seconds,
        "memory_mb": memory_mb,
        "kind": kind,
    }
    wall = time_seconds * len(specs) + wall_extra
    start = time.perf_counter()
    try:
        proc = subprocess.run(  # noqa: S603 - fixed command built above
            command,
            input=json.dumps(request),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=wall,
        )
    except subprocess.TimeoutExpired:
        return _unresponsive_report(
            specs, f"run exceeded the wall-clock limit ({wall:g}s)"
        )
    except OSError as exc:
        return _unresponsive_report(specs, f"failed to start executor '{executor}': {exc}")
    total_ms = (time.perf_counter() - start) * 1000

    try:
        response = json.loads(proc.stdout)
    except (json.JSONDecodeError, TypeError):
        fatal = (
            "harness produced no valid response "
            "(crash, CPU/memory kill, or wall-clock timeout)"
        )
        if executor == "docker":
            fatal += (
                f" — is Docker running, and is '{_docker_image()}' pulled locally?"
                " Offline use requires pulling the image before you travel:"
                f" docker pull {_docker_image()}"
            )
        return _unresponsive_report(specs, fatal, proc.stderr)

    if not response.get("ok"):
        results = [TestResult(spec=spec, status="error", error=response.get("error")) for spec in specs]
        return RunReport(
            results=results,
            total_ms=total_ms,
            fatal=response.get("error") or "solution failed to load",
            fatal_traceback=response.get("traceback"),
            fatal_phase=response.get("phase"),
        )

    results: list[TestResult] = []
    for spec, raw in zip(specs, response.get("results", [])):
        status = raw.get("status", "error")
        actual = raw.get("result")
        failed_at: int | None = None
        if status == "ok":
            if kind == "class":
                captured = actual if isinstance(actual, list) else []
                if spec.output is None:
                    # generator/performance-only test: no expected output
                    status = "passed"
                else:
                    expected = spec.output if isinstance(spec.output, list) else []
                    n = min(len(captured), len(expected))
                    for i in range(n):
                        if not json_equal(captured[i], expected[i]):
                            failed_at = i
                            break
                    if failed_at is None and len(captured) != len(expected):
                        failed_at = n
                    status = "failed" if failed_at is not None else "passed"
                actual = captured
            else:
                status = "passed" if json_equal(actual, spec.output) else "failed"
        else:
            actual = None
        results.append(
            TestResult(
                spec=spec,
                status=status,
                runtime_ms=raw.get("runtime_ms"),
                actual=actual,
                actual_repr=raw.get("result_repr"),
                stdout=raw.get("stdout"),
                error=raw.get("error"),
                traceback=raw.get("traceback"),
                failed_at=failed_at,
                op_index=raw.get("op_index"),
            )
        )
    return RunReport(results=results, total_ms=total_ms)


def specs_from_problem(problem, *, phases: tuple[str, ...] = ("example", "hidden")) -> list[TestSpec]:
    """Build test specs from a Problem, in examples-then-hidden order."""
    specs: list[TestSpec] = []
    if "example" in phases:
        specs += [
            TestSpec("example", i + 1, tc.input, tc.output)
            for i, tc in enumerate(problem.examples)
        ]
    if "hidden" in phases:
        specs += [
            TestSpec("hidden", i + 1, tc.input, tc.output)
            for i, tc in enumerate(problem.hidden_tests)
        ]
    return specs


def run_once(
    solution_src: str,
    entry_point: str,
    input_kwargs: dict[str, Any],
    *,
    time_seconds: float = 5.0,
    memory_mb: int | None = None,
    executor: str | None = None,
    kind: str = "function",
) -> dict[str, Any]:
    """Single ad-hoc call (used by ``lc expect`` and the UI's operation tester).

    For ``kind="class"``, ``input_kwargs`` is
    ``{"operations": [...], "arguments": [[...], ...]}`` and ``result`` is the
    list of captured operation outputs. No expected value — just the result.

    Returns {"ok": bool, "result"|"result_repr", "stdout", "error", "traceback",
    "runtime_ms", "op_index", "fatal", "fatal_traceback"}.
    """
    spec = TestSpec("example", 1, input_kwargs, None)
    report = run_tests(
        solution_src,
        entry_point,
        [spec],
        time_seconds=time_seconds,
        memory_mb=memory_mb,
        executor=executor,
        kind=kind,
    )
    if report.fatal:
        return {
            "ok": False,
            "fatal": report.fatal,
            "fatal_traceback": report.fatal_traceback,
        }
    raw = report.results[0]
    payload = {
        "ok": raw.status in ("passed", "failed"),  # comparison vs None is meaningless here
        "status": raw.status,
        "result": raw.actual,
        "result_repr": raw.actual_repr,
        "stdout": raw.stdout,
        "error": raw.error,
        "traceback": raw.traceback,
        "runtime_ms": raw.runtime_ms,
        "op_index": raw.op_index,
    }
    return payload