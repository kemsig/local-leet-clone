"""Child-process test harness for leetcode-local.

Executed by :mod:`lc.runner` in a sandboxed subprocess (plain ``sys.executable``
+ this file — no package import needed). Reads one JSON request on stdin, runs
the solution against every test case, and writes a single JSON response.

Robustness details:

* The real stdout fd is duplicated before anything runs and fd 1 is redirected
  to /dev/null, so stray ``print``/``os.write(1, ...)`` from solution code
  cannot corrupt the protocol. ``sys.stdout``/``sys.stderr`` are additionally
  captured per test via ``redirect_stdout`` and returned truncated.
* Per-test timeouts use ``SIGALRM`` + ``setitimer`` (sub-second granularity).
* ``RLIMIT_CPU`` is set best-effort; ``RLIMIT_AS`` is attempted only when a
  memory limit is configured and is *not* enforceable on macOS (the call
  fails there), so time limits are the real guard.

Request::

    {
      "solution_src": str,
      "entry_point": str,
      "test_cases": [{"input": {...}}, ...],
      "time_seconds": float,
      "memory_mb": int | null
    }

Response (fatal)::

    {"ok": false, "phase": "compile"|"exec"|"entry_point",
     "error": str, "traceback": str|null}

Response (ran)::

    {"ok": true, "results": [
       {"status": "ok"|"error"|"tle"|"not_serializable",
        "runtime_ms": float|null, "result": <json>|null,
        "result_repr": str|null, "stdout": str|null,
        "error": str|null, "traceback": str|null},
       ...]}
"""

from __future__ import annotations

import contextlib
import copy
import io
import json
import math
import os
import random
import signal
import sys
import time
import traceback

#: Names available to every solution without an explicit import (the
#: "prelude"). Solutions may still import explicitly — that's harmless and
#: more portable if a solution is copied elsewhere. Exposed to the UI via
#: GET /api/schema ("prelude").
PRELUDE = """\
import bisect
import collections
import heapq
import itertools
import math
import re
import string
import sys
from collections import Counter, OrderedDict, defaultdict, deque, namedtuple
from functools import cache, cmp_to_key, lru_cache, partial, reduce
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple, Union
"""

TRUNCATE_LIMIT = 4000
STDOUT_LIMIT = 2000


class _Timeout(Exception):
    pass


def _alarm(_signum, _frame):
    raise _Timeout()


def _truncate(text: str | None, limit: int = TRUNCATE_LIMIT) -> str | None:
    if text is None:
        return None
    if len(text) > limit:
        return text[:limit] + f"\n... [truncated, {len(text) - limit} chars omitted]"
    return text


def _write_all(fd: int, data: bytes) -> None:
    while data:
        written = os.write(fd, data)
        data = data[written:]


def _respond(fd: int, response: dict) -> None:
    _write_all(fd, json.dumps(response, default=repr).encode("utf-8"))


def _apply_limits(time_seconds: float, n_tests: int, memory_mb: int | None) -> None:
    try:
        import resource

        cpu = math.ceil(time_seconds * max(n_tests, 1)) + 5
        resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
    except Exception:  # noqa: BLE001 - best effort
        pass
    if memory_mb:
        try:
            import resource

            limit = int(memory_mb) * 1024 * 1024
            # NOTE: raises on macOS (RLIMIT_AS not enforceable) — that's fine,
            # we degrade to time limits only.
            resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
        except Exception:  # noqa: BLE001 - best effort
            pass


def main() -> None:
    # Preserve the real stdout for the protocol, silence fd 1 for the child.
    proto_fd = os.dup(1)
    try:
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, 1)
        os.close(devnull)
    except OSError:
        proto_fd = 1  # fallback: hope nobody writes to fd 1 directly

    request = json.loads(sys.stdin.read())
    solution_src: str = request["solution_src"]
    entry_point: str = request["entry_point"]
    test_cases: list[dict] = request["test_cases"]
    time_seconds: float = float(request.get("time_seconds", 5.0))
    memory_mb = request.get("memory_mb")

    _apply_limits(time_seconds, len(test_cases), memory_mb)
    signal.signal(signal.SIGALRM, _alarm)

    fatal: dict = {"ok": False, "phase": "compile", "error": "", "traceback": None}

    try:
        code = compile(solution_src, "<solution>", "exec")
    except SyntaxError:
        fatal["error"] = "solution has a syntax error"
        fatal["traceback"] = _truncate(traceback.format_exc())
        _respond(proto_fd, fatal)
        return

    namespace: dict = {"__name__": "__solution__"}
    try:
        with contextlib.redirect_stdout(io.StringIO()) as buf, contextlib.redirect_stderr(
            io.StringIO()
        ):
            # Prelude first (stdlib pre-imports), then the solution in the
            # same namespace. Compiled separately so solution tracebacks keep
            # their own line numbers.
            exec(PRELUDE, namespace)  # noqa: S102 - static stdlib prelude
            exec(code, namespace)  # noqa: S102 - the solution *is* the program
    except BaseException:  # noqa: BLE001 - incl. SystemExit from solution code
        fatal["phase"] = "exec"
        fatal["error"] = "error while executing solution module"
        fatal["traceback"] = _truncate(traceback.format_exc())
        _respond(proto_fd, fatal)
        return

    kind = request.get("kind", "function")
    fn = namespace.get(entry_point)

    if kind == "class":
        if not isinstance(fn, type):
            fatal["phase"] = "entry_point"
            fatal["error"] = (
                f"entry_point '{entry_point}' is not a class in the solution "
                f"(found: "
                f"{', '.join(k for k in namespace if not k.startswith('_')) or 'nothing'})"
            )
            _respond(proto_fd, fatal)
            return
        results = _run_class_tests(request, fn, entry_point, time_seconds)
    else:
        if not callable(fn):
            fatal["phase"] = "entry_point"
            fatal["error"] = (
                f"entry_point '{entry_point}' is not defined as a function "
                f"in the solution (found: "
                f"{', '.join(k for k in namespace if not k.startswith('_')) or 'nothing'})"
            )
            _respond(proto_fd, fatal)
            return
        results = _run_function_tests(fn, test_cases, time_seconds)

    _respond(proto_fd, {"ok": True, "results": results})


def _run_function_tests(fn, test_cases, time_seconds):
    """Function-kind execution: one call per test case, fn(**input)."""
    results: list[dict] = []
    for tc in test_cases:
        entry: dict = {
            "status": "error",
            "runtime_ms": None,
            "result": None,
            "result_repr": None,
            "stdout": None,
            "error": None,
            "traceback": None,
            "op_index": None,
        }
        out_buf, err_buf = io.StringIO(), io.StringIO()
        start = time.perf_counter()
        signal.setitimer(signal.ITIMER_REAL, time_seconds)
        try:
            with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
                result = fn(**tc["input"])
            entry["runtime_ms"] = round((time.perf_counter() - start) * 1000, 3)
            entry["stdout"] = _truncate(out_buf.getvalue(), STDOUT_LIMIT) or None
            try:
                json.dumps(result)
                entry["status"] = "ok"
                entry["result"] = result
            except (TypeError, ValueError):
                entry["status"] = "not_serializable"
                entry["result_repr"] = _truncate(repr(result), STDOUT_LIMIT)
        except _Timeout:
            entry["status"] = "tle"
            entry["runtime_ms"] = round((time.perf_counter() - start) * 1000, 3)
            entry["error"] = f"timed out after {time_seconds:g}s"
            entry["stdout"] = _truncate(out_buf.getvalue(), STDOUT_LIMIT) or None
        except BaseException:  # noqa: BLE001 - user code can raise anything
            entry["runtime_ms"] = round((time.perf_counter() - start) * 1000, 3)
            tb = traceback.format_exc()
            lines = [ln for ln in tb.strip().splitlines() if ln.strip()]
            entry["error"] = _truncate(lines[-1] if lines else tb, 500)
            entry["traceback"] = _truncate(tb)
            entry["stdout"] = _truncate(out_buf.getvalue(), STDOUT_LIMIT) or None
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
        results.append(entry)
    return results


class _OpFailure(Exception):
    """A dispatch-level failure at a known operation index."""

    def __init__(self, index: int, message: str):
        self.index = index
        self.message = message
        super().__init__(message)


def _expand_generator(gen: dict, class_name: str):
    """Deterministically expand a generator spec into (operations, arguments).

    The constructor is always operation #0. Phases run sequentially; each
    phase repeats its method ``count`` times with randomly drawn arguments
    from ``random.Random(seed)`` — identical seeds give identical sequences
    across runs and platforms.

    Arg spec forms:
      - [lo, hi]: uniform random int
      - {"pair": [lo, hi]}: ordered pair lo <= a <= b <= hi
      - {"pair": [lo, hi], "width": w}: ordered pair with b - a <= w
        (small width + wide range forces many disjoint intervals — a good
        insertion stress pattern)
      - {"const": v}: fixed value
    """
    rng = random.Random(gen.get("seed", 0))
    ops = [class_name]
    args: list[list] = [[]]
    for phase in gen["phases"]:
        method = phase["method"]
        aspecs = phase.get("args", [])
        for _ in range(phase["count"]):
            call: list = []
            for spec in aspecs:
                if isinstance(spec, dict):
                    if "pair" in spec:
                        lo, hi = spec["pair"]
                        width = spec.get("width", 0)
                        if width:
                            a = rng.randint(lo, max(lo, hi - width))
                            b = rng.randint(a, min(a + width, hi))
                        else:
                            a = rng.randint(lo, hi)
                            b = rng.randint(a, hi)
                        call += [a, b]
                    else:  # {"const": v}
                        call.append(spec["const"])
                else:  # [lo, hi] uniform int range
                    lo, hi = spec
                    call.append(rng.randint(lo, hi))
            ops.append(method)
            args.append(call)
    return ops, args


def _run_class_tests(request, cls, class_name, time_seconds):
    """Class-kind execution: sequential operations on one instance per test.

    The solution never sees the operation sequence — the harness dispatches
    one call at a time through the object's public interface. Mutable return
    values are deep-copied immediately so later mutations cannot corrupt
    already-captured outputs. A fresh instance is created per test case.
    """
    results: list[dict] = []
    for tc in request["test_cases"]:
        entry: dict = {
            "status": "error",
            "runtime_ms": None,
            "result": None,
            "result_repr": None,
            "stdout": None,
            "error": None,
            "traceback": None,
            "op_index": None,
        }
        inp = tc.get("input") or {}
        out_buf, err_buf = io.StringIO(), io.StringIO()
        start = time.perf_counter()
        obj = None
        op_index = -1
        signal.setitimer(signal.ITIMER_REAL, time_seconds)
        try:
            with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
                if "generator" in inp:
                    ops, arguments = _expand_generator(inp["generator"], class_name)
                else:
                    ops = inp.get("operations") or []
                    arguments = inp.get("arguments") or []
                    if len(ops) != len(arguments):
                        raise ValueError(
                            f"operations ({len(ops)}) and arguments ({len(arguments)}) "
                            "must have equal length"
                        )
                captured: list = []
                unserializable = False
                for i, (op, op_args) in enumerate(zip(ops, arguments)):
                    op_index = i
                    if not isinstance(op, str) or not isinstance(op_args, list):
                        raise _OpFailure(i, f"operation #{i} is malformed (expected [str, list])")
                    if op == class_name:
                        if i != 0:
                            raise _OpFailure(i, "constructor may only be the first operation")
                        obj = cls(*op_args)
                        captured.append(None)
                        continue
                    if obj is None:
                        raise _OpFailure(i, "no instance yet — the constructor operation is missing")
                    if op.startswith("_"):
                        raise _OpFailure(
                            i, f"operation '{op}' is private/dunder and cannot be dispatched"
                        )
                    method = getattr(obj, op, None)
                    if not callable(method):
                        raise _OpFailure(i, f"unknown operation '{op}'")
                    out = method(*op_args)
                    # Snapshot mutable results immediately.
                    if isinstance(out, (list, dict, set)):
                        try:
                            out = copy.deepcopy(out)
                        except Exception:  # noqa: BLE001 - keep the reference
                            pass
                    try:
                        json.dumps(out)
                    except (TypeError, ValueError):
                        entry["status"] = "not_serializable"
                        entry["op_index"] = i
                        entry["result_repr"] = _truncate(repr(out), STDOUT_LIMIT)
                        unserializable = True
                        break
                    captured.append(out)
                if not unserializable:
                    entry["status"] = "ok"
                    entry["result"] = captured
                entry["runtime_ms"] = round((time.perf_counter() - start) * 1000, 3)
                entry["stdout"] = _truncate(out_buf.getvalue(), STDOUT_LIMIT) or None
        except _OpFailure as e:
            entry["status"] = "error"
            entry["op_index"] = e.index
            entry["error"] = f"operation #{e.index}: {e.message}"
            entry["runtime_ms"] = round((time.perf_counter() - start) * 1000, 3)
            entry["stdout"] = _truncate(out_buf.getvalue(), STDOUT_LIMIT) or None
        except _Timeout:
            entry["status"] = "tle"
            entry["op_index"] = None if op_index < 0 else op_index
            entry["error"] = (
                f"timed out after {time_seconds:g}s"
                + (f" (at operation #{op_index})" if op_index >= 0 else "")
            )
            entry["runtime_ms"] = round((time.perf_counter() - start) * 1000, 3)
            entry["stdout"] = _truncate(out_buf.getvalue(), STDOUT_LIMIT) or None
        except BaseException:  # noqa: BLE001 - user code can raise anything
            entry["status"] = "error"
            entry["op_index"] = None if op_index < 0 else op_index
            tb = traceback.format_exc()
            lines = [ln for ln in tb.strip().splitlines() if ln.strip()]
            entry["error"] = _truncate(lines[-1] if lines else tb, 500)
            entry["traceback"] = _truncate(tb)
            entry["runtime_ms"] = round((time.perf_counter() - start) * 1000, 3)
            entry["stdout"] = _truncate(out_buf.getvalue(), STDOUT_LIMIT) or None
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
        results.append(entry)
    return results


if __name__ == "__main__":
    main()