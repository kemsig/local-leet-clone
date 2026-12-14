"""Bundled example problems must stay valid, and their reference solutions
must pass every test (including the class-mode generator stress tests)."""

import json
from pathlib import Path

from lc.schema import CLASS_SAMPLE_PROBLEM
from lc.validation import validate_problem, verify_reference

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


def _load(name):
    return json.loads((EXAMPLES / name).read_text("utf-8"))


def test_two_sum_example():
    problem, errors = validate_problem(_load("two-sum.json"))
    assert errors == []
    assert verify_reference(problem) == []


def test_valid_palindrome_example():
    problem, errors = validate_problem(_load("valid-palindrome.json"))
    assert errors == []
    assert verify_reference(problem) == []


def test_class_sample_validates():
    problem, errors = validate_problem(CLASS_SAMPLE_PROBLEM)
    assert errors == []
    assert verify_reference(problem) == []


def test_interval_stream_validates_and_reference_passes():
    problem, errors = validate_problem(_load("interval-stream.json"))
    assert errors == []
    assert problem.kind == "class"
    # runs the treap reference against all tests, including the two
    # generator-based performance tests (~1s)
    assert verify_reference(problem) == []