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
#: problem type discriminator; "function" keeps existing problems working
Kind = Literal["function", "class"]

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


class MethodSpec(BaseModel):
    """Documentation for one public method of a class-based problem.

    ``name`` may be the class name itself for a constructor row
    (e.g. ``{"name": "IntervalStream", "signature": "IntervalStream()"}``).
    """

    name: str
    signature: str = ""
    description: str = ""


class Problem(BaseModel):
    """A single problem, as stored in ``data/problems/<id>.json``."""

    id: str = Field(description="kebab-case unique identifier, e.g. 'two-sum'")
    title: str
    kind: Kind = Field(
        default="function",
        description="'function' (default) or 'class' for stateful design problems",
    )
    difficulty: Difficulty
    tags: list[str] = Field(default_factory=list)
    statement: str = Field(default="", description="markdown")
    constraints: str = ""
    entry_point: str = Field(
        description=(
            "for kind=function: the function tests call; for kind=class: "
            "the class to instantiate"
        )
    )
    template: str = Field(description="starter code; must define entry_point")
    methods: list[MethodSpec] = Field(
        default_factory=list,
        description="kind=class only: constructor/method documentation for the UI",
    )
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

    @field_validator("methods")
    @classmethod
    def _method_names(cls, v: list[MethodSpec]) -> list[MethodSpec]:
        for m in v:
            if not m.name.isidentifier():
                raise ValueError(f"methods[].name must be a valid identifier, got '{m.name}'")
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
    #: class-kind only: index of the first operation that mismatched
    failed_at: int | None = None
    #: class-kind only: operation index where a harness-side error occurred
    op_index: int | None = None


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


CLASS_SAMPLE_PROBLEM: dict[str, Any] = {
    "id": "recent-counter",
    "title": "Recent Counter",
    "kind": "class",
    "difficulty": "easy",
    "tags": ["design", "queue"],
    "statement": (
        "Design a class that counts ping requests received within a recent time "
        "window.\n\n"
        "- `RecentCounter()` initializes the counter.\n"
        "- `ping(t)` registers a ping at time `t` (in milliseconds) and returns "
        "the number of pings received in the last 3000 ms, inclusive: "
        "`[t - 3000, t]`."
    ),
    "constraints": "1 <= t <= 10^9; pings arrive in non-decreasing t order",
    "entry_point": "RecentCounter",
    "template": (
        "class RecentCounter:\n"
        "    def __init__(self):\n"
        "        pass\n"
        "\n"
        "    def ping(self, t: int) -> int:\n"
        "        pass\n"
    ),
    "methods": [
        {"name": "RecentCounter", "signature": "RecentCounter()",
         "description": "Initialize the counter object."},
        {"name": "ping", "signature": "ping(t: int) -> int",
         "description": "Register a ping at time t; return the number of pings "
                        "in [t - 3000, t]."},
    ],
    "examples": [
        {
            "input": {
                "operations": ["RecentCounter", "ping", "ping", "ping", "ping"],
                "arguments": [[], [1], [100], [3001], [3002]],
            },
            "output": [None, 1, 2, 3, 3],
            "explanation": "ping(3002) window is [2, 3002]: pings 100, 3001, 3002.",
        }
    ],
    "hidden_tests": [
        {"input": {"operations": ["RecentCounter", "ping", "ping"],
                   "arguments": [[], [1], [3001]]},
         "output": [None, 1, 2]},
    ],
    "hints": ["A sliding window — what structure discards old pings cheaply?"],
    "editorial": "A deque of ping times: append t, pop from the front while "
                 "front < t - 3000, answer len(deque). Amortized O(1) per ping.",
    "reference_solution": (
        "from collections import deque\n\n\n"
        "class RecentCounter:\n"
        "    def __init__(self):\n"
        "        self.pings = deque()\n"
        "\n"
        "    def ping(self, t: int) -> int:\n"
        "        self.pings.append(t)\n"
        "        while self.pings[0] < t - 3000:\n"
        "            self.pings.popleft()\n"
        "        return len(self.pings)\n"
    ),
    "limits": {"time_seconds": 5.0, "memory_mb": None},
}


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
    kind: Kind = "function",
    class_name: str | None = None,
) -> dict[str, Any]:
    """Minimal valid problem skeleton (used by ``lc new`` and the authoring UI)."""
    if kind == "class":
        entry = class_name or "Solution"
        if not entry.isidentifier():
            raise ValueError(f"class_name must be a valid identifier, got '{entry}'")
        template = (
            f"class {entry}:\n"
            "    def __init__(self):\n"
            "        pass\n"
        )
        methods = [
            {"name": entry, "signature": f"{entry}()", "description": "Constructor."}
        ]
    else:
        entry = "solve"
        template = "def solve() -> None:\n    pass\n"
        methods = []
    return {
        "id": problem_id,
        "title": title or problem_id.replace("-", " ").title(),
        "kind": kind,
        "difficulty": difficulty,
        "tags": [],
        "statement": "TODO: describe the problem here (markdown is supported).",
        "constraints": "",
        "entry_point": entry,
        "template": template,
        "methods": methods,
        "examples": [],
        "hidden_tests": [],
        "hints": [],
        "editorial": None,
        "reference_solution": None,
        "limits": {"time_seconds": 5.0, "memory_mb": None},
    }