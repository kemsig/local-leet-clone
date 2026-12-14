"""CLI tests: new → validate → import → list → show → solve → expect → export."""

import json

import pytest

from lc.cli import main

from conftest import CLASS_PROBLEM, COUNTER_SOLVED

TWO_SUM_SOLVED = """\
def twoSum(nums, target):
    seen = {}
    for i, n in enumerate(nums):
        if target - n in seen:
            return [seen[target - n], i]
        seen[n] = i
    return []
"""


@pytest.fixture
def sample_file(tmp_path):
    path = tmp_path / "two-sum.json"
    path.write_text(json.dumps({
        "id": "two-sum",
        "title": "Two Sum",
        "difficulty": "easy",
        "tags": ["array"],
        "statement": "Find the pair.",
        "entry_point": "twoSum",
        "template": "def twoSum(nums: list[int], target: int) -> list[int]:\n    pass\n",
        "examples": [{"input": {"nums": [2, 7, 11], "target": 9}, "output": [0, 1]}],
        "hidden_tests": [{"input": {"nums": [3, 3], "target": 6}, "output": [0, 1]}],
        "reference_solution": TWO_SUM_SOLVED,
    }), "utf-8")
    return path


def test_validate_ok(sample_file, capsys):
    assert main(["validate", str(sample_file)]) == 0
    out = capsys.readouterr().out
    assert "OK" in out


def test_validate_detects_bad_reference(tmp_path, capsys):
    problem = {
        "id": "wrong-ref",
        "title": "Wrong Ref",
        "difficulty": "easy",
        "entry_point": "solve",
        "template": "def solve(x: int) -> int:\n    pass\n",
        "examples": [{"input": {"x": 2}, "output": 999}],  # reference says 4
        "reference_solution": "def solve(x):\n    return x * x\n",
    }
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(problem), "utf-8")
    assert main(["validate", str(path)]) == 1
    err = capsys.readouterr().err
    assert "reference solution fails" in err


def test_validate_json_output(sample_file, capsys):
    assert main(["validate", str(sample_file), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["valid"] is True
    assert payload["files"][0]["problems"] == 1


def test_new_then_validate(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert main(["new", "my-problem", "--title", "My Problem"]) == 0
    assert (tmp_path / "my-problem.json").exists()
    assert main(["validate", "my-problem.json"]) == 0
    # refuses to overwrite without --force
    assert main(["new", "my-problem"]) == 1
    assert main(["new", "my-problem", "--force"]) == 0


def test_import_list_show_solve(tmp_path, sample_file, capsys):
    data_dir = str(tmp_path / "data")

    assert main(["import", str(sample_file), "--data-dir", data_dir]) == 0
    out = capsys.readouterr().out
    assert "imported 1 problem" in out

    assert main(["list", "--data-dir", data_dir]) == 0
    out = capsys.readouterr().out
    assert "two-sum" in out and "new" in out

    # duplicate import refused
    assert main(["import", str(sample_file), "--data-dir", data_dir]) == 1
    capsys.readouterr()
    # --force allows it
    assert main(["import", str(sample_file), "--data-dir", data_dir, "--force"]) == 0
    capsys.readouterr()

    assert main(["show", "two-sum", "--data-dir", data_dir, "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["problem"]["id"] == "two-sum"
    assert payload["state"]["attempts"] == 0

    sol = tmp_path / "sol.py"
    sol.write_text(TWO_SUM_SOLVED, "utf-8")
    assert main(["solve", "two-sum", "--code", str(sol), "--data-dir", data_dir]) == 0
    out = capsys.readouterr().out
    assert "Accepted" in out and "2/2" in out

    # CLI solve must NOT record progress
    assert main(["show", "two-sum", "--data-dir", data_dir, "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["state"]["attempts"] == 0


def test_solve_wrong_solution_fails(tmp_path, sample_file, capsys):
    data_dir = str(tmp_path / "data")
    main(["import", str(sample_file), "--data-dir", data_dir])
    capsys.readouterr()
    sol = tmp_path / "wrong.py"
    sol.write_text("def twoSum(nums, target):\n    return [0, 0]\n", "utf-8")
    assert main(["solve", "two-sum", "--code", str(sol), "--data-dir", data_dir]) == 1
    assert "Wrong Answer" in capsys.readouterr().out


def test_expect_prints_result_json(tmp_path, capsys):
    sol = tmp_path / "sol.py"
    sol.write_text(TWO_SUM_SOLVED, "utf-8")
    assert main(["expect", "--solution", str(sol), "--entry", "twoSum",
                 "--input", '{"nums": [2, 7, 11], "target": 9}']) == 0
    assert json.loads(capsys.readouterr().out) == [0, 1]


def test_expect_error_exits_1(tmp_path, capsys):
    sol = tmp_path / "sol.py"
    sol.write_text("def solve():\n    raise ValueError('nope')\n", "utf-8")
    assert main(["expect", "--solution", str(sol), "--entry", "solve",
                 "--input", "{}"]) == 1
    assert "nope" in capsys.readouterr().err


def test_expect_bad_input_json(tmp_path, capsys):
    sol = tmp_path / "sol.py"
    sol.write_text("def solve():\n    pass\n", "utf-8")
    assert main(["expect", "--solution", str(sol), "--entry", "solve",
                 "--input", "not json"]) == 1


def test_export_roundtrip(tmp_path, sample_file, capsys):
    data_dir = str(tmp_path / "data")
    main(["import", str(sample_file), "--data-dir", data_dir])
    capsys.readouterr()

    # seed a saved solution (the web app's PUT /solution does this in real use)
    from lc.store import Store

    Store(data_dir).save_solution("two-sum", TWO_SUM_SOLVED)

    out_path = tmp_path / "pack.json"
    assert main(["export", "--data-dir", data_dir, "--out", str(out_path),
                 "--include-solutions"]) == 0
    pack = json.loads(out_path.read_text("utf-8"))
    assert pack["kind"] == "leetcode-local-pack"
    assert len(pack["problems"]) == 1
    assert pack["solutions"]["two-sum"] == TWO_SUM_SOLVED

    # re-import the pack into a fresh library
    data_dir2 = str(tmp_path / "data2")
    assert main(["import", str(out_path), "--data-dir", data_dir2]) == 0
    capsys.readouterr()
    assert main(["list", "--data-dir", data_dir2, "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload[0]["id"] == "two-sum"


def test_import_pack_array(tmp_path, capsys):
    pack = [
        json.loads((tmp_path / "a.json").read_text()) if False else {
            "id": "p-one", "title": "One", "difficulty": "easy",
            "entry_point": "solve", "template": "def solve():\n    pass\n",
        },
        {
            "id": "p-two", "title": "Two", "difficulty": "medium",
            "entry_point": "solve", "template": "def solve():\n    pass\n",
        },
    ]
    path = tmp_path / "array-pack.json"
    path.write_text(json.dumps(pack), "utf-8")
    data_dir = str(tmp_path / "data")
    assert main(["import", str(path), "--data-dir", data_dir]) == 0
    assert "imported 2 problem(s)" in capsys.readouterr().out


def test_import_atomic_on_error(tmp_path, sample_file, capsys):
    data_dir = str(tmp_path / "data")
    bad = tmp_path / "bad.json"
    bad.write_text('{"id": "!!BAD!!", "title": "x", "difficulty": "easy",'
                   ' "entry_point": "solve", "template": "def solve(): pass"}', "utf-8")
    assert main(["import", str(sample_file), str(bad), "--data-dir", data_dir]) == 1
    assert "aborted" in capsys.readouterr().err
    # nothing was written — not even the valid file
    assert main(["list", "--data-dir", data_dir, "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == []


def test_submissions_command(tmp_path, sample_file, capsys):
    from lc.store import Store

    data_dir = str(tmp_path / "data")
    main(["import", str(sample_file), "--data-dir", data_dir])
    capsys.readouterr()

    store = Store(data_dir)
    store.add_submission("two-sum", {
        "status": "Accepted", "passed": 1, "total": 1, "total_ms": 3.0, "code": "x",
    })
    store.add_submission("two-sum", {
        "status": "Wrong Answer", "passed": 0, "total": 1, "total_ms": 4.0, "code": "y",
    })

    assert main(["submissions", "two-sum", "--data-dir", data_dir]) == 0
    out = capsys.readouterr().out
    assert "#2" in out and "Wrong Answer" in out  # newest first
    assert out.index("#2") < out.index("#1")

    assert main(["submissions", "two-sum", "--data-dir", data_dir, "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload[0]["number"] == 2

    # empty history and unknown problem
    store.clear_submissions("two-sum")
    assert main(["submissions", "two-sum", "--data-dir", data_dir]) == 0
    assert "no submissions" in capsys.readouterr().out
    assert main(["submissions", "ghost", "--data-dir", data_dir]) == 1


def test_schema_command(capsys):
    assert main(["schema"]) == 0
    out = capsys.readouterr().out
    assert "two-sum" in out  # sample problem included
    assert "entry_point" in out
    assert "recent-counter" in out  # class sample included


# ------------------------------------------------------------- class mode


def test_new_class_scaffold(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert main(["new", "my-design", "--kind", "class", "--class-name", "MyDesign"]) == 0
    data = json.loads((tmp_path / "my-design.json").read_text())
    assert data["kind"] == "class"
    assert data["entry_point"] == "MyDesign"
    assert "class MyDesign:" in data["template"]
    # the scaffold validates as-is
    assert main(["validate", "my-design.json"]) == 0


def test_new_class_bad_name(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert main(["new", "x", "--kind", "class", "--class-name", "bad name"]) == 1
    assert "identifier" in capsys.readouterr().err


def test_expect_class_autodetect(tmp_path, capsys):
    sol = tmp_path / "counter.py"
    sol.write_text(COUNTER_SOLVED, "utf-8")
    assert main([
        "expect", "--solution", str(sol), "--entry", "Counter",
        "--input", '{"operations": ["Counter", "add", "add", "get"],'
                   ' "arguments": [[], [5], [3], []]}',
    ]) == 0
    assert json.loads(capsys.readouterr().out) == [None, None, None, 8]


def test_solve_class_problem(tmp_path, capsys):
    data_dir = str(tmp_path / "data")
    path = tmp_path / "cp.json"
    path.write_text(json.dumps(CLASS_PROBLEM), "utf-8")
    assert main(["import", str(path), "--data-dir", data_dir]) == 0
    capsys.readouterr()

    sol = tmp_path / "sol.py"
    sol.write_text(COUNTER_SOLVED, "utf-8")
    assert main(["solve", "counter-design", "--code", str(sol), "--data-dir", data_dir]) == 0
    out = capsys.readouterr().out
    assert "Accepted" in out and "2/2" in out