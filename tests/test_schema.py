"""Schema tests: parsing, semantic constraints, scaffolding."""

import pytest
from pydantic import ValidationError

from lc.schema import SAMPLE_PROBLEM, Problem, scaffold_problem


def test_sample_problem_parses():
    p = Problem.model_validate(SAMPLE_PROBLEM)
    assert p.id == "two-sum"
    assert p.entry_point == "twoSum"
    assert len(p.examples) == 1
    assert len(p.hidden_tests) == 2
    assert p.all_tests == [*p.examples, *p.hidden_tests]


def test_id_must_be_kebab_case():
    bad = {**SAMPLE_PROBLEM, "id": "Two_Sum!"}
    with pytest.raises(ValidationError) as exc_info:
        Problem.model_validate(bad)
    assert "kebab-case" in str(exc_info.value)


def test_difficulty_is_constrained():
    bad = {**SAMPLE_PROBLEM, "difficulty": "impossible"}
    with pytest.raises(ValidationError):
        Problem.model_validate(bad)


def test_entry_point_must_be_identifier():
    bad = {**SAMPLE_PROBLEM, "entry_point": "not-an-identifier"}
    with pytest.raises(ValidationError):
        Problem.model_validate(bad)


def test_limits_defaults_and_bounds():
    p = Problem.model_validate({**SAMPLE_PROBLEM, "limits": {}})
    assert p.limits.time_seconds == 5.0
    assert p.limits.memory_mb is None

    with pytest.raises(ValidationError):
        Problem.model_validate({**SAMPLE_PROBLEM, "limits": {"time_seconds": -1}})
    with pytest.raises(ValidationError):
        Problem.model_validate({**SAMPLE_PROBLEM, "limits": {"memory_mb": 4}})


def test_scaffold_is_valid():
    scaffold = scaffold_problem("my-thing", title="My Thing", difficulty="easy")
    p = Problem.model_validate(scaffold)
    assert p.id == "my-thing"
    assert p.entry_point == "solve"
    assert "def solve(" in p.template