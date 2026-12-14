"""Problem format — the single source of truth.

The Pydantic models in this module are used by the REST API, the authoring
UI, and the CLI validator, so those three can never drift apart.

Prose documentation lives in ``docs/PROBLEM_SCHEMA.md``; ``lc schema``
prints the machine-readable version (``Problem.model_json_schema()``).
"""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

Difficulty = Literal["easy", "medium", "hard"]

#: kebab-case: lowercase letters, digits, single hyphens between segments
ID_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


class Limits(BaseModel):
    """Per-problem execution limits enforced by the runner."""

    time_seconds: float = Field(default=5.0, gt=0, le=120)
    #: ``None`` means "no memory rlimit" (see docs: RLIMIT_AS is flaky on macOS)
    memory_mb: int | None = Field(default=None, ge=32, le=8192)


class TestCase(BaseModel):
    """One test case: JSON keyword args in, JSON-comparable return value out.

    ``input`` keys are passed to the entry point as keyword arguments, so
    they must match the function signature in ``template``.
    """

    input: dict[str, Any]
    output: Any
    explanation: str | None = None


class Problem(BaseModel):
    """A single problem, as stored in ``data/problems/<id>.json``."""

    id: str = Field(description="kebab-case unique identifier, e.g. 'two-sum'")
    title: str
    difficulty: Difficulty
    tags: list[str] = Field(default_factory=list)
    statement: str = Field(default="", description="markdown")
    constraints: str = ""
    entry_point: str = Field(description="name of the function the tests call")
    template: str = Field(description="starter code; must define entry_point")
    examples: list[TestCase] = Field(
        default_factory=list, description="visible tests, run by 'Run'"
    )
    hidden_tests: list[TestCase] = Field(
        default_factory=list, description="run only on 'Submit'"
    )
    hints: list[str] = Field(default_factory=list)
    editorial: str | None = None
    reference_solution: str | None = Field(
        default=None,
        description=(
            "optional known-good solution; the validator runs it against all "
            "test cases to catch inconsistent expected outputs"
        ),
    )
    limits: Limits = Field(default_factory=Limits)

    @field_validator("id")
    @classmethod
    def _id_kebab_case(cls, v: str) -> str:
        if not ID_PATTERN.match(v):
            raise ValueError(
                "id must be kebab-case (lowercase letters, digits and "
                "hyphens, e.g. 'two-sum')"
            )
        return v

    @field_validator("entry_point")
    @classmethod
    def _entry_point_identifier(cls, v: str) -> str:
        if not v.isidentifier():
            raise ValueError("entry_point must be a valid Python identifier")
        return v

    @property
    def all_tests(self) -> list[TestCase]:
        """Examples first, then hidden tests (order matters for reporting)."""
        return [*self.examples, *self.hidden_tests]


class SubmissionTest(BaseModel):
    """Compact per-test record stored with a submission."""

    label: str
    phase: str
    number: int
    status: str
    runtime_ms: float | None = None
    input: Any = None
    expected: Any = None
    actual: Any = None
    actual_repr: str | None = None
    error: str | None = None


class Submission(BaseModel):
    """One recorded Submit, stored in ``data/submissions/<id>.json``.

    Only Submits are recorded (like LeetCode); Runs are not. Entries are
    appended by the store, which assigns ``number`` (per problem, starting
    at 1) and ``created_at``.
    """

    number: int
    created_at: str
    status: str
    passed: int
    total: int
    total_ms: float
    code: str
    fatal: str | None = None
    tests: list[SubmissionTest] = Field(default_factory=list)


SAMPLE_PROBLEM: dict[str, Any] = {
    "id": "two-sum",
    "title": "Two Sum",
    "difficulty": "easy",
    "tags": ["array", "hash-map"],
    "statement": (
        "Given an array of integers `nums` and an integer `target`, return the "
        "indices of the two numbers such that they add up to `target`.\n\n"
        "Each input has exactly one solution, and you may not use the same "
        "element twice. You may return the answer in any order."
    ),
    "constraints": "2 <= len(nums) <= 10^4\n0 <= nums[i], target <= 10^9",
    "entry_point": "twoSum",
    "template": "def twoSum(nums: list[int], target: int) -> list[int]:\n    pass\n",
    "examples": [
        {
            "input": {"nums": [2, 7, 11, 15], "target": 9},
            "output": [0, 1],
            "explanation": "nums[0] + nums[1] == 9",
        }
    ],
    "hidden_tests": [
        {"input": {"nums": [3, 3], "target": 6}, "output": [0, 1]},
        {"input": {"nums": [3, 2, 4], "target": 6}, "output": [1, 2]},
    ],
    "hints": ["What do you need to look up while scanning the array once?"],
    "editorial": "One pass with a hash map from value to index.",
    "reference_solution": (
        "def twoSum(nums: list[int], target: int) -> list[int]:\n"
        "    seen: dict[int, int] = {}\n"
        "    for i, n in enumerate(nums):\n"
        "        if target - n in seen:\n"
        "            return [seen[target - n], i]\n"
        "        seen[n] = i\n"
        "    return []\n"
    ),
    "limits": {"time_seconds": 5.0, "memory_mb": None},
}


def scaffold_problem(
    problem_id: str,
    *,
    title: str | None = None,
    difficulty: Difficulty = "medium",
) -> dict[str, Any]:
    """Minimal valid problem skeleton (used by ``lc new`` and the authoring UI)."""
    return {
        "id": problem_id,
        "title": title or problem_id.replace("-", " ").title(),
        "difficulty": difficulty,
        "tags": [],
        "statement": "TODO: describe the problem here (markdown is supported).",
        "constraints": "",
        "entry_point": "solve",
        "template": "def solve() -> None:\n    pass\n",
        "examples": [],
        "hidden_tests": [],
        "hints": [],
        "editorial": None,
        "reference_solution": None,
        "limits": {"time_seconds": 5.0, "memory_mb": None},
    }