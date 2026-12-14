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
import io
import json
import math
import os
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

    fn = namespace.get(entry_point)
    if not callable(fn):
        fatal["phase"] = "entry_point"
        fatal["error"] = (
            f"entry_point '{entry_point}' is not defined as a function "
            f"in the solution (found: "
            f"{', '.join(k for k in namespace if not k.startswith('_')) or 'nothing'})"
        )
        _respond(proto_fd, fatal)
        return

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
        }
        out_buf, err_buf = io.StringIO(), io.StringIO()
        start = time.perf_counter()
        signal.setitimer(signal.ITIMER_REAL, time_seconds)
        try:
            with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
                result = fn(**tc["input"])
            entry["runtime_ms"] = round((time.perf_counter() - start) * 1000, 3)
            captured = out_buf.getvalue()
            entry["stdout"] = _truncate(captured, STDOUT_LIMIT) or None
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

    _respond(proto_fd, {"ok": True, "results": results})


if __name__ == "__main__":
    main()