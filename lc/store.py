"""File-based storage.

Layout (``data_dir`` is configurable via ``--data-dir`` / ``LC_DATA_DIR``)::

    data/
      problems/<id>.json     one file per problem
      solutions/<id>.py      saved solutions (may be absent)
      state.json             progress: solved, attempts, timestamps

All writes are atomic (temp file + ``os.replace``) so a crash mid-write can
never corrupt the library or progress state.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from .schema import Problem, Submission


class ProblemState(BaseModel):
    """Per-problem progress, persisted in ``state.json``."""

    solved: bool = False
    attempts: int = 0
    first_attempt_at: str | None = None
    last_attempt_at: str | None = None
    solved_at: str | None = None
    best_time_ms: float | None = None
    notes: str = ""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _atomic_write_json(path: Path, data: Any) -> None:
    _atomic_write_text(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


class Store:
    """Reads/writes problems, solutions and progress under ``data_dir``."""

    def __init__(self, data_dir: str | Path):
        self.root = Path(data_dir)
        self.problems_dir = self.root / "problems"
        self.solutions_dir = self.root / "solutions"
        self.submissions_dir = self.root / "submissions"
        self.state_path = self.root / "state.json"
        self._state_lock = threading.Lock()

    # ------------------------------------------------------------------ problems

    def problem_path(self, problem_id: str) -> Path:
        return self.problems_dir / f"{problem_id}.json"

    def solution_path(self, problem_id: str) -> Path:
        return self.solutions_dir / f"{problem_id}.py"

    def problem_ids(self) -> set[str]:
        if not self.problems_dir.is_dir():
            return set()
        return {p.stem for p in self.problems_dir.glob("*.json")}

    def list_problems(self) -> list[Problem]:
        """All problems sorted by id. Unparseable files are skipped (warned)."""
        problems: list[Problem] = []
        if not self.problems_dir.is_dir():
            return problems
        for path in sorted(self.problems_dir.glob("*.json")):
            try:
                problems.append(Problem.model_validate_json(path.read_text("utf-8")))
            except Exception as exc:  # noqa: BLE001 - keep the library usable
                import sys

                print(
                    f"warning: skipping unreadable problem {path}: {exc}",
                    file=sys.stderr,
                )
        return problems

    def get_problem(self, problem_id: str) -> Problem | None:
        path = self.problem_path(problem_id)
        if not path.is_file():
            return None
        return Problem.model_validate_json(path.read_text("utf-8"))

    def save_problem(self, problem: Problem) -> Path:
        _atomic_write_json(
            self.problem_path(problem.id), problem.model_dump(mode="json")
        )
        return self.problem_path(problem.id)

    def delete_problem(self, problem_id: str) -> bool:
        """Delete problem + solution + submissions + state entry.

        Returns True if a problem file existed.
        """
        existed = False
        path = self.problem_path(problem_id)
        if path.is_file():
            path.unlink()
            existed = True
        for p in (self.solution_path(problem_id), self.submissions_path(problem_id)):
            if p.is_file():
                p.unlink()
        with self._state_lock:
            state = self._load_state()
            if problem_id in state.get("problems", {}):
                state["problems"].pop(problem_id)
                self._save_state(state)
        return existed

    # ------------------------------------------------------------------ solutions

    def get_solution(self, problem_id: str) -> str | None:
        path = self.solution_path(problem_id)
        if not path.is_file():
            return None
        return path.read_text("utf-8")

    def save_solution(self, problem_id: str, code: str) -> Path:
        _atomic_write_text(self.solution_path(problem_id), code)
        return self.solution_path(problem_id)

    # ------------------------------------------------------------------ state

    def _load_state(self) -> dict[str, Any]:
        if not self.state_path.is_file():
            return {"problems": {}}
        try:
            data = json.loads(self.state_path.read_text("utf-8"))
        except (json.JSONDecodeError, OSError):
            return {"problems": {}}
        if not isinstance(data, dict) or not isinstance(data.get("problems"), dict):
            return {"problems": {}}
        return data

    def _save_state(self, state: dict[str, Any]) -> None:
        _atomic_write_json(self.state_path, state)

    def get_state(self, problem_id: str) -> ProblemState:
        with self._state_lock:
            raw = self._load_state()["problems"].get(problem_id)
        if raw is None:
            return ProblemState()
        try:
            return ProblemState.model_validate(raw)
        except Exception:  # noqa: BLE001 - corrupt entry, start fresh
            return ProblemState()

    def record_attempt(self, problem_id: str) -> ProblemState:
        with self._state_lock:
            state = self._load_state()
            entry = state["problems"].setdefault(
                problem_id, ProblemState().model_dump()
            )
            now = _utc_now()
            entry["attempts"] = int(entry.get("attempts", 0)) + 1
            if entry.get("first_attempt_at") is None:
                entry["first_attempt_at"] = now
            entry["last_attempt_at"] = now
            self._save_state(state)
            return ProblemState.model_validate(entry)

    def record_solve(self, problem_id: str, total_ms: float) -> ProblemState:
        with self._state_lock:
            state = self._load_state()
            entry = state["problems"].setdefault(
                problem_id, ProblemState().model_dump()
            )
            now = _utc_now()
            entry["solved"] = True
            if entry.get("solved_at") is None:
                entry["solved_at"] = now
            entry["last_attempt_at"] = now
            if entry.get("first_attempt_at") is None:
                entry["first_attempt_at"] = now
            best = entry.get("best_time_ms")
            entry["best_time_ms"] = (
                total_ms if best is None else min(best, total_ms)
            )
            self._save_state(state)
            return ProblemState.model_validate(entry)

    def update_notes(self, problem_id: str, notes: str) -> ProblemState:
        with self._state_lock:
            state = self._load_state()
            entry = state["problems"].setdefault(
                problem_id, ProblemState().model_dump()
            )
            entry["notes"] = notes
            self._save_state(state)
            return ProblemState.model_validate(entry)

    # ------------------------------------------------------------------ submissions

    def submissions_path(self, problem_id: str) -> Path:
        return self.submissions_dir / f"{problem_id}.json"

    def _read_submissions_raw(self, problem_id: str) -> list[dict]:
        path = self.submissions_path(problem_id)
        if not path.is_file():
            return []
        try:
            raw = json.loads(path.read_text("utf-8"))
        except (json.JSONDecodeError, OSError):
            return []
        return [e for e in raw if isinstance(e, dict)] if isinstance(raw, list) else []

    def list_submissions(self, problem_id: str) -> list[Submission]:
        """All submissions for a problem, newest first. Corrupt entries skipped."""
        subs = []
        for raw in self._read_submissions_raw(problem_id):
            try:
                subs.append(Submission.model_validate(raw))
            except Exception:  # noqa: BLE001 - keep history usable
                continue
        subs.sort(key=lambda s: s.number)
        return list(reversed(subs))

    def add_submission(self, problem_id: str, data: dict) -> Submission:
        """Append a submission record; assigns number (1-based) and created_at."""
        with self._state_lock:
            existing = self._read_submissions_raw(problem_id)
            number = max(
                (int(e.get("number", 0)) for e in existing), default=0
            ) + 1
            record = {"number": number, "created_at": _utc_now(), **data}
            sub = Submission.model_validate(record)
            existing.append(sub.model_dump(mode="json"))
            _atomic_write_json(self.submissions_path(problem_id), existing)
            return sub

    def clear_submissions(self, problem_id: str) -> None:
        path = self.submissions_path(problem_id)
        if path.is_file():
            path.unlink()