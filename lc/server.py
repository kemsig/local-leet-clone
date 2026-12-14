"""FastAPI app: REST API + static single-page authoring/solving UI.

Endpoints are intentionally synchronous (``def``, not ``async def``) so
subprocess-heavy run/submit calls execute in Starlette's threadpool and never
block the event loop.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .harness import PRELUDE
from .runner import run_once, run_tests, specs_from_problem
from .schema import CLASS_SAMPLE_PROBLEM, SAMPLE_PROBLEM, Problem, scaffold_problem
from .store import ProblemState, Store
from .validation import ValidationError, validate_problem, verify_reference

STATIC_DIR = Path(__file__).resolve().parent / "static"


class CodeBody(BaseModel):
    code: str


class NotesBody(BaseModel):
    notes: str


class AdhocBody(BaseModel):
    code: str
    operations: list[str]
    arguments: list[list[Any]]


#: per-test status → LeetCode-style submission verdict
_SUBMISSION_STATUS = {
    "failed": "Wrong Answer",
    "tle": "Time Limit Exceeded",
    "timeout": "Time Limit Exceeded",
    "error": "Runtime Error",
    "not_serializable": "Non-serializable Return",
}


def _submission_status(report) -> str:
    """Verdict for a submission record: first non-passed test decides."""
    if report.fatal:
        return "Compile Error" if report.fatal_phase == "compile" else "Runtime Error"
    for r in report.results:
        if not r.passed:
            return _SUBMISSION_STATUS.get(r.status, "Error")
    return "Accepted"


def _compact_test(result) -> dict[str, Any]:
    """Trim a TestResult down to what's useful for reviewing history."""
    return {
        "label": result.spec.label,
        "phase": result.spec.phase,
        "number": result.spec.number,
        "status": result.status,
        "runtime_ms": result.runtime_ms,
        "input": result.spec.input,
        "expected": result.spec.output,
        "actual": result.actual,
        "actual_repr": result.actual_repr,
        "error": result.error,
        "failed_at": result.failed_at,
        "op_index": result.op_index,
    }


def _errors_http(errors: list[ValidationError]) -> HTTPException:
    return HTTPException(status_code=422, detail={"errors": [e.to_dict() for e in errors]})


def _get_problem_or_404(store: Store, pid: str) -> Problem:
    problem = store.get_problem(pid)
    if problem is None:
        raise HTTPException(status_code=404, detail=f"no problem with id '{pid}'")
    return problem


def create_app(data_dir: str | Path) -> FastAPI:
    store = Store(data_dir)
    app = FastAPI(title="leetcode-local", version="0.1.0")

    # ------------------------------------------------------------------ problems

    @app.get("/api/problems")
    def list_problems(
        difficulty: str | None = None,
        tag: str | None = None,
        status: str | None = None,
    ) -> dict[str, Any]:
        out = []
        for p in store.list_problems():
            if difficulty and p.difficulty != difficulty:
                continue
            if tag and tag not in p.tags:
                continue
            st = store.get_state(p.id)
            if status == "solved" and not st.solved:
                continue
            if status == "unsolved" and st.solved:
                continue
            if status == "attempted" and (st.solved or st.attempts == 0):
                continue
            out.append({
                "id": p.id,
                "title": p.title,
                "difficulty": p.difficulty,
                "tags": p.tags,
                "n_examples": len(p.examples),
                "n_hidden": len(p.hidden_tests),
                "state": st.model_dump(),
            })
        return {"problems": out}

    @app.get("/api/problems/{pid}")
    def get_problem(pid: str) -> dict[str, Any]:
        problem = _get_problem_or_404(store, pid)
        return {
            "problem": problem.model_dump(mode="json"),
            "state": store.get_state(pid).model_dump(),
            "has_solution": store.get_solution(pid) is not None,
        }

    @app.post("/api/problems", status_code=201)
    def create_problem(payload: dict[str, Any]) -> dict[str, Any]:
        problem, errors = validate_problem(payload, known_ids=store.problem_ids())
        if errors:
            raise _errors_http(errors)
        store.save_problem(problem)
        return {
            "problem": problem.model_dump(mode="json"),
            "state": ProblemState().model_dump(),
        }

    @app.put("/api/problems/{pid}")
    def update_problem(pid: str, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("id") != pid:
            raise HTTPException(
                status_code=400,
                detail="changing a problem id is not supported; delete and recreate",
            )
        problem, errors = validate_problem(
            payload, known_ids=store.problem_ids(), exclude_id=pid
        )
        if errors:
            raise _errors_http(errors)
        store.save_problem(problem)
        return {"problem": problem.model_dump(mode="json")}

    @app.delete("/api/problems/{pid}")
    def delete_problem(pid: str) -> dict[str, str]:
        if not store.delete_problem(pid):
            raise HTTPException(status_code=404, detail=f"no problem with id '{pid}'")
        return {"deleted": pid}

    # ----------------------------------------------------------------- solutions

    @app.get("/api/problems/{pid}/solution")
    def get_solution(pid: str) -> dict[str, Any]:
        _get_problem_or_404(store, pid)
        code = store.get_solution(pid)
        return {"code": code, "exists": code is not None}

    @app.put("/api/problems/{pid}/solution")
    def put_solution(pid: str, body: CodeBody) -> dict[str, bool]:
        _get_problem_or_404(store, pid)
        store.save_solution(pid, body.code)
        return {"saved": True}

    @app.put("/api/problems/{pid}/notes")
    def put_notes(pid: str, body: NotesBody) -> dict[str, str]:
        _get_problem_or_404(store, pid)
        return {"notes": store.update_notes(pid, body.notes).notes}

    @app.post("/api/problems/{pid}/adhoc")
    def adhoc_operations(pid: str, body: AdhocBody) -> dict[str, Any]:
        """Run a custom operation sequence (class problems only).

        No attempt/solution state is recorded — this is an exploration tool.
        """
        problem = _get_problem_or_404(store, pid)
        if problem.kind != "class":
            raise HTTPException(
                status_code=400,
                detail="ad-hoc operations are only for class problems",
            )
        return run_once(
            body.code,
            problem.entry_point,
            {"operations": body.operations, "arguments": body.arguments},
            time_seconds=problem.limits.time_seconds,
            memory_mb=problem.limits.memory_mb,
            kind="class",
        )

    # ------------------------------------------------------------- submissions

    @app.get("/api/problems/{pid}/submissions")
    def get_submissions(pid: str) -> dict[str, Any]:
        _get_problem_or_404(store, pid)
        return {
            "submissions": [
                s.model_dump(mode="json") for s in store.list_submissions(pid)
            ]
        }

    @app.delete("/api/problems/{pid}/submissions")
    def clear_submissions(pid: str) -> dict[str, str]:
        _get_problem_or_404(store, pid)
        store.clear_submissions(pid)
        return {"cleared": pid}

    # --------------------------------------------------------------- run/submit

    def _execute(pid: str, code: str, *, hidden: bool) -> dict[str, Any]:
        problem = _get_problem_or_404(store, pid)
        phases = ("example", "hidden") if hidden else ("example",)
        specs = specs_from_problem(problem, phases=phases)
        if not specs:
            raise HTTPException(
                status_code=400,
                detail="problem has no test cases to run",
            )
        store.record_attempt(pid)
        store.save_solution(pid, code)  # auto-save what was run/submitted
        report = run_tests(
            code,
            problem.entry_point,
            specs,
            time_seconds=problem.limits.time_seconds,
            memory_mb=problem.limits.memory_mb,
            kind=problem.kind,
        )
        if hidden:
            # LeetCode-style: every Submit is recorded in the history
            store.add_submission(
                pid,
                {
                    "status": _submission_status(report),
                    "passed": sum(1 for r in report.results if r.passed),
                    "total": len(report.results),
                    "total_ms": round(report.total_ms, 3),
                    "code": code,
                    "fatal": report.fatal,
                    "tests": [] if report.fatal else [_compact_test(r) for r in report.results],
                },
            )
        solved = store.get_state(pid).solved
        if report.all_passed:
            store.record_solve(pid, report.total_ms)
            solved = True
        return {**report.to_dict(), "solved": solved}

    @app.post("/api/problems/{pid}/run")
    def run_examples(pid: str, body: CodeBody) -> dict[str, Any]:
        """Run against visible examples only; records an attempt."""
        return _execute(pid, body.code, hidden=False)

    @app.post("/api/problems/{pid}/submit")
    def submit(pid: str, body: CodeBody) -> dict[str, Any]:
        """Run against examples + hidden tests; marks solved when all pass."""
        return _execute(pid, body.code, hidden=True)

    # ------------------------------------------------------- authoring helpers

    @app.post("/api/validate")
    def validate(payload: dict[str, Any]) -> dict[str, Any]:
        """Schema + semantic validation (fast; no reference run)."""
        _, errors = validate_problem(payload)
        return {"valid": not errors, "errors": [e.to_dict() for e in errors]}

    @app.post("/api/verify")
    def verify(payload: dict[str, Any]) -> dict[str, Any]:
        """Validate, then run the reference solution against all test cases."""
        problem, errors = validate_problem(payload)
        if errors:
            return {"valid": False, "errors": [e.to_dict() for e in errors]}
        ref_errors = verify_reference(problem)
        return {"valid": not ref_errors, "errors": [e.to_dict() for e in ref_errors]}

    @app.get("/api/scaffold")
    def scaffold(
        id: str,
        title: str | None = None,
        difficulty: str = "medium",
        kind: str = "function",
        class_name: str | None = None,
    ) -> dict[str, Any]:
        try:
            return scaffold_problem(
                id,
                title=title,
                difficulty=difficulty,  # type: ignore[arg-type]
                kind=kind,  # type: ignore[arg-type]
                class_name=class_name,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.get("/api/schema")
    def schema() -> dict[str, Any]:
        return {
            "schema": Problem.model_json_schema(),
            "sample": SAMPLE_PROBLEM,
            "class_sample": CLASS_SAMPLE_PROBLEM,
            "prelude": PRELUDE,
        }

    # ------------------------------------------------- static SPA (mounted last)

    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
    return app