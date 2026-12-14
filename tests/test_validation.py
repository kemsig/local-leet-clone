"""Validation tests: error paths, semantic checks, pack loading."""

from lc.schema import SAMPLE_PROBLEM
from lc.validation import (
    find_duplicate_ids,
    load_pack,
    validate_problem,
    verify_reference,
)

from conftest import CLASS_PROBLEM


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


# ------------------------------------------------------------------ class kind


def test_class_problem_valid():
    problem, errors = validate_problem(CLASS_PROBLEM)
    assert errors == []
    assert problem is not None and problem.kind == "class"


def test_class_template_must_define_class():
    bad = {**CLASS_PROBLEM, "template": "def Counter():\n    pass\n"}
    _, errors = validate_problem(bad)
    assert any(e.path == "template" and "class 'Counter'" in e.message for e in errors)


def test_function_problem_still_needs_function_template():
    bad = {**SAMPLE_PROBLEM, "template": "class twoSum:\n    pass\n"}
    _, errors = validate_problem(bad)
    assert any(e.path == "template" and "def twoSum" in e.message for e in errors)


def test_methods_must_exist_on_template_class():
    bad = {
        **CLASS_PROBLEM,
        "methods": CLASS_PROBLEM["methods"] + [{"name": "nope", "signature": "nope()"}],
    }
    _, errors = validate_problem(bad)
    assert any(e.path == "methods[3].name" and "not defined on class" in e.message for e in errors)


def test_constructor_row_skips_ast_check():
    # a method row named after the class (constructor) is allowed even though
    # the template defines __init__, not a method named Counter
    good = {
        **CLASS_PROBLEM,
        "methods": [{"name": "Counter", "signature": "Counter()"}],
    }
    _, errors = validate_problem(good)
    assert errors == []


def _class_test_error_paths(problems_tests, expected_substrings):
    _, errors = validate_problem(problems_tests)
    msgs = " | ".join(e.message for e in errors)
    for sub in expected_substrings:
        assert sub in msgs, f"expected {sub!r} in: {msgs}"


def test_class_test_shape_errors():
    # output length mismatch
    bad = {**CLASS_PROBLEM, "examples": [
        {"input": {"operations": ["Counter", "get"], "arguments": [[], []]}, "output": [None]}
    ]}
    _class_test_error_paths(bad, ["equal length"])

    # missing constructor
    bad = {**CLASS_PROBLEM, "examples": [
        {"input": {"operations": ["get"], "arguments": [[]]}, "output": [0]}
    ]}
    _class_test_error_paths(bad, ["first operation must be the constructor"])

    # constructor not first
    bad = {**CLASS_PROBLEM, "examples": [
        {"input": {"operations": ["Counter", "get", "Counter"], "arguments": [[], [], []]},
         "output": [None, 0, None]}
    ]}
    _class_test_error_paths(bad, ["constructor may only be the first operation"])

    # private operation
    bad = {**CLASS_PROBLEM, "examples": [
        {"input": {"operations": ["Counter", "_reset"], "arguments": [[], []]},
         "output": [None, None]}
    ]}
    _class_test_error_paths(bad, ["private/dunder"])

    # operations/arguments length mismatch
    bad = {**CLASS_PROBLEM, "examples": [
        {"input": {"operations": ["Counter", "add"], "arguments": [[]]}, "output": [None, None]}
    ]}
    _class_test_error_paths(bad, ["equal length"])


def test_generator_test_validation():
    good_gen = {
        "input": {
            "generator": {
                "seed": 42,
                "phases": [
                    {"method": "add", "count": 10, "args": [{"pair": [0, 100], "width": 5}]},
                    {"method": "get", "count": 2, "args": []},
                ],
            }
        },
        "output": None,
    }
    problem = {**CLASS_PROBLEM, "examples": [good_gen], "hidden_tests": []}
    _, errors = validate_problem(problem)
    assert errors == [], errors

    # generator tests are performance-only: output must be null
    bad = {**CLASS_PROBLEM, "examples": [{**good_gen, "output": [1]}], "hidden_tests": []}
    _class_test_error_paths(bad, ["performance-only"])

    def gen_problem(phases, output=None):
        return {
            **CLASS_PROBLEM,
            "examples": [{
                "input": {"generator": {"seed": 1, "phases": phases}},
                "output": output,
            }],
            "hidden_tests": [],
        }

    # constructor listed as a phase method
    _class_test_error_paths(
        gen_problem([{"method": "Counter", "count": 1, "args": []}]),
        ["constructor is inserted automatically"],
    )
    # bad count
    _class_test_error_paths(
        gen_problem([{"method": "add", "count": 0, "args": [[0, 5]]}]),
        ["count must be an integer"],
    )
    # bad pair ordering
    _class_test_error_paths(
        gen_problem([{"method": "add", "count": 5, "args": [{"pair": [5, 1]}]}]),
        ["pair must be"],
    )
    # width wider than the range
    _class_test_error_paths(
        gen_problem([{"method": "add", "count": 5, "args": [{"pair": [0, 10], "width": 99}]}]),
        ["width must be"],
    )


def test_verify_reference_catches_class_mismatch():
    problem, errors = validate_problem(CLASS_PROBLEM)
    assert errors == []
    assert verify_reference(problem) == []

    bad = {
        **CLASS_PROBLEM,
        "examples": [{
            "input": {"operations": ["Counter", "add", "get"], "arguments": [[], [5], []]},
            "output": [None, None, 99],
        }],
        "hidden_tests": [],
    }
    problem, errors = validate_problem(bad)
    assert errors == []
    ref_errors = verify_reference(problem)
    assert ref_errors and "operation #2" in ref_errors[0].message