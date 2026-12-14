"""Validation tests: error paths, semantic checks, pack loading."""

from lc.schema import SAMPLE_PROBLEM
from lc.validation import (
    find_duplicate_ids,
    load_pack,
    validate_problem,
)


def test_valid_problem_has_no_errors():
    problem, errors = validate_problem(SAMPLE_PROBLEM)
    assert errors == []
    assert problem is not None
    assert problem.id == "two-sum"


def test_schema_errors_carry_json_paths():
    bad = {
        **SAMPLE_PROBLEM,
        "hidden_tests": [{"input": {"nums": [1], "target": 1}, "output": "not-a-list-ok"}],
        "difficulty": "extreme",
    }
    # output is Any, so only difficulty should fail
    _, errors = validate_problem(bad)
    paths = [e.path for e in errors]
    assert "difficulty" in paths


def test_nested_path_formatting():
    bad = {"id": "x", "examples": [{"input": "not-a-dict", "output": 1}]}
    _, errors = validate_problem(bad)
    paths = [e.path for e in errors]
    assert any(p.startswith("examples[0]") for p in paths)


def test_template_must_define_entry_point():
    bad = {**SAMPLE_PROBLEM, "template": "def other_fn():\n    pass\n"}
    problem, errors = validate_problem(bad)
    assert problem is not None  # parsed, but semantically invalid
    assert any(e.path == "template" and "entry_point" in e.message for e in errors)


def test_empty_template_rejected():
    bad = {**SAMPLE_PROBLEM, "template": "   "}
    _, errors = validate_problem(bad)
    assert any(e.path == "template" for e in errors)


def test_known_id_conflict():
    _, errors = validate_problem(SAMPLE_PROBLEM, known_ids={"two-sum", "other"})
    assert any(e.path == "id" and "already exists" in e.message for e in errors)

    # excluded (editing the same problem) → no conflict
    _, errors = validate_problem(
        SAMPLE_PROBLEM, known_ids={"two-sum"}, exclude_id="two-sum"
    )
    assert errors == []


def test_load_pack_shapes():
    single, errors = load_pack(SAMPLE_PROBLEM)
    assert errors == [] and single == [SAMPLE_PROBLEM]

    pack_list, errors = load_pack([SAMPLE_PROBLEM, SAMPLE_PROBLEM])
    assert errors == [] and len(pack_list) == 2

    pack_obj, errors = load_pack(
        {"kind": "leetcode-local-pack", "version": 1, "problems": [SAMPLE_PROBLEM]}
    )
    assert errors == [] and pack_obj == [SAMPLE_PROBLEM]

    bad, errors = load_pack(42)
    assert bad == [] and len(errors) == 1


def test_duplicate_ids_detected():
    errors = find_duplicate_ids([SAMPLE_PROBLEM, {**SAMPLE_PROBLEM, "title": "Copy"}])
    assert len(errors) == 1
    assert "duplicate id" in errors[0].message