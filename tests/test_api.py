"""API tests via FastAPI TestClient."""

import pytest
from fastapi.testclient import TestClient

from lc.server import create_app

from conftest import CLASS_PROBLEM, COUNTER_SOLVED

SOLVED_CODE = """\
def twoSum(nums, target):
    seen = {}
    for i, n in enumerate(nums):
        if target - n in seen:
            return [seen[target - n], i]
        seen[n] = i
    return []
"""

PROBLEM = {
    "id": "two-sum",
    "title": "Two Sum",
    "difficulty": "easy",
    "tags": ["array", "hash-map"],
    "statement": "Find the pair that adds to target.",
    "constraints": "2 <= len(nums)",
    "entry_point": "twoSum",
    "template": "def twoSum(nums: list[int], target: int) -> list[int]:\n    pass\n",
    "examples": [{"input": {"nums": [2, 7, 11, 15], "target": 9}, "output": [0, 1]}],
    "hidden_tests": [{"input": {"nums": [3, 3], "target": 6}, "output": [0, 1]}],
    "hints": ["hash map"],
    "editorial": "One pass, value -> index.",
    "reference_solution": SOLVED_CODE,
    "limits": {"time_seconds": 5, "memory_mb": None},
}


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(tmp_path / "data"))


def test_create_and_get_problem(client):
    res = client.post("/api/problems", json=PROBLEM)
    assert res.status_code == 201
    assert res.json()["problem"]["id"] == "two-sum"

    res = client.get("/api/problems/two-sum")
    assert res.status_code == 200
    body = res.json()
    assert body["problem"]["title"] == "Two Sum"
    assert body["state"]["attempts"] == 0
    assert body["has_solution"] is False


def test_create_rejects_invalid(client):
    bad = {**PROBLEM, "id": "NOT-KEBAB", "difficulty": "extreme"}
    res = client.post("/api/problems", json=bad)
    assert res.status_code == 422
    paths = [e["path"] for e in res.json()["detail"]["errors"]]
    assert "id" in paths and "difficulty" in paths


def test_create_rejects_duplicate(client):
    client.post("/api/problems", json=PROBLEM)
    res = client.post("/api/problems", json=PROBLEM)
    assert res.status_code == 422
    assert any(e["path"] == "id" for e in res.json()["detail"]["errors"])


def test_list_with_filters(client):
    client.post("/api/problems", json=PROBLEM)
    assert len(client.get("/api/problems").json()["problems"]) == 1
    assert len(client.get("/api/problems", params={"difficulty": "hard"}).json()["problems"]) == 0
    assert len(client.get("/api/problems", params={"tag": "hash-map"}).json()["problems"]) == 1
    assert len(client.get("/api/problems", params={"status": "solved"}).json()["problems"]) == 0


def test_update_problem(client):
    client.post("/api/problems", json=PROBLEM)
    updated = {**PROBLEM, "title": "Two Sum!", "tags": ["array"]}
    res = client.put("/api/problems/two-sum", json=updated)
    assert res.status_code == 200
    assert res.json()["problem"]["title"] == "Two Sum!"
    # id change rejected
    res = client.put("/api/problems/two-sum", json={**updated, "id": "renamed"})
    assert res.status_code == 400


def test_delete_problem(client):
    client.post("/api/problems", json=PROBLEM)
    assert client.delete("/api/problems/two-sum").status_code == 200
    assert client.get("/api/problems/two-sum").status_code == 404
    assert client.delete("/api/problems/two-sum").status_code == 404


def test_run_and_submit_auto_save_solution(client):
    """Run/Submit persist the executed code as the problem's saved solution."""
    client.post("/api/problems", json=PROBLEM)
    client.post("/api/problems/two-sum/run", json={"code": SOLVED_CODE})
    sol = client.get("/api/problems/two-sum/solution").json()
    assert sol["exists"] is True
    assert sol["code"] == SOLVED_CODE

    # a later run overwrites with whatever was actually executed
    wrong = "def twoSum(nums, target):\n    return []\n"
    client.post("/api/problems/two-sum/submit", json={"code": wrong})
    assert client.get("/api/problems/two-sum/solution").json()["code"] == wrong


def test_submit_records_submission_history(client):
    client.post("/api/problems", json=PROBLEM)

    # Run does NOT record a submission (LeetCode semantics)
    client.post("/api/problems/two-sum/run", json={"code": SOLVED_CODE})
    assert client.get("/api/problems/two-sum/submissions").json()["submissions"] == []

    # Submit records one
    res = client.post("/api/problems/two-sum/submit", json={"code": SOLVED_CODE})
    assert res.json()["all_passed"] is True
    subs = client.get("/api/problems/two-sum/submissions").json()["submissions"]
    assert len(subs) == 1
    s = subs[0]
    assert s["number"] == 1
    assert s["status"] == "Accepted"
    assert s["passed"] == 2 and s["total"] == 2
    assert s["code"] == SOLVED_CODE
    assert len(s["tests"]) == 2
    assert s["tests"][0]["label"] == "Example 1"

    # a wrong submit appends, newest first
    client.post("/api/problems/two-sum/submit",
                json={"code": "def twoSum(nums, target):\n    return [0, 0]\n"})
    subs = client.get("/api/problems/two-sum/submissions").json()["submissions"]
    assert [s["number"] for s in subs] == [2, 1]
    assert subs[0]["status"] == "Wrong Answer"
    failed = [t for t in subs[0]["tests"] if t["status"] == "failed"]
    assert failed and failed[0]["expected"] == [0, 1]

    # clearing empties the history
    assert client.delete("/api/problems/two-sum/submissions").status_code == 200
    assert client.get("/api/problems/two-sum/submissions").json()["submissions"] == []


def test_compile_error_submit_recorded(client):
    client.post("/api/problems", json=PROBLEM)
    client.post("/api/problems/two-sum/submit", json={"code": "def twoSum(:\n"})
    subs = client.get("/api/problems/two-sum/submissions").json()["submissions"]
    assert len(subs) == 1
    assert subs[0]["status"] == "Compile Error"
    assert subs[0]["fatal"]
    assert subs[0]["tests"] == []
    assert subs[0]["passed"] == 0 and subs[0]["total"] == 2


def test_notes_endpoint(client):
    client.post("/api/problems", json=PROBLEM)
    res = client.put("/api/problems/two-sum/notes", json={"notes": "hash map, O(n)"})
    assert res.json() == {"notes": "hash map, O(n)"}
    state = client.get("/api/problems/two-sum").json()["state"]
    assert state["notes"] == "hash map, O(n)"
    # notes on a missing problem → 404
    assert client.put("/api/problems/ghost/notes", json={"notes": "x"}).status_code == 404


# ------------------------------------------------------------- class mode


def test_class_problem_end_to_end(client):
    client.post("/api/problems", json=CLASS_PROBLEM)
    res = client.post("/api/problems/counter-design/submit",
                      json={"code": COUNTER_SOLVED})
    body = res.json()
    assert body["all_passed"] is True
    assert body["solved"] is True
    assert len(body["results"]) == 2  # example + hidden

    subs = client.get("/api/problems/counter-design/submissions").json()["submissions"]
    assert subs[0]["status"] == "Accepted"
    assert subs[0]["passed"] == 2 and subs[0]["total"] == 2


def test_class_failed_submit_records_failed_at(client):
    client.post("/api/problems", json=CLASS_PROBLEM)
    wrong = (
        "class Counter:\n"
        "    def __init__(self):\n"
        "        self.n = 0\n"
        "\n"
        "    def add(self, k):\n"
        "        self.n += k\n"
        "\n"
        "    def get(self):\n"
        "        return self.n + 1\n"
    )
    res = client.post("/api/problems/counter-design/submit", json={"code": wrong})
    body = res.json()
    assert body["all_passed"] is False
    failed = [t for t in body["results"] if t["status"] == "failed"]
    assert failed and failed[0]["failed_at"] is not None

    subs = client.get("/api/problems/counter-design/submissions").json()["submissions"]
    assert subs[0]["status"] == "Wrong Answer"
    assert any(t.get("failed_at") is not None for t in subs[0]["tests"])


def test_class_compile_error_submit(client):
    client.post("/api/problems", json=CLASS_PROBLEM)
    res = client.post("/api/problems/counter-design/submit",
                      json={"code": "class Counter(:\n"})
    assert res.json()["fatal"]
    subs = client.get("/api/problems/counter-design/submissions").json()["submissions"]
    assert subs[0]["status"] == "Compile Error"


def test_adhoc_operations(client):
    client.post("/api/problems", json=CLASS_PROBLEM)
    res = client.post("/api/problems/counter-design/adhoc", json={
        "code": COUNTER_SOLVED,
        "operations": ["Counter", "add", "add", "get"],
        "arguments": [[], [2], [3], []],
    })
    body = res.json()
    assert body["ok"] is True
    assert body["result"] == [None, None, None, 5]


def test_adhoc_unknown_operation(client):
    client.post("/api/problems", json=CLASS_PROBLEM)
    res = client.post("/api/problems/counter-design/adhoc", json={
        "code": COUNTER_SOLVED,
        "operations": ["Counter", "nope"],
        "arguments": [[], []],
    })
    body = res.json()
    assert body["ok"] is False
    assert body["status"] == "error"
    assert body["op_index"] == 1


def test_adhoc_rejects_function_problem(client):
    client.post("/api/problems", json=PROBLEM)
    res = client.post("/api/problems/two-sum/adhoc", json={
        "code": "def twoSum(nums, target):\n    return []\n",
        "operations": ["twoSum"],
        "arguments": [[]],
    })
    assert res.status_code == 400


def test_adhoc_does_not_record_state(client):
    client.post("/api/problems", json=CLASS_PROBLEM)
    client.post("/api/problems/counter-design/adhoc", json={
        "code": COUNTER_SOLVED,
        "operations": ["Counter"],
        "arguments": [[]],
    })
    state = client.get("/api/problems/counter-design").json()["state"]
    assert state["attempts"] == 0
    assert client.get("/api/problems/counter-design/solution").json()["exists"] is False


def test_scaffold_class(client):
    res = client.get("/api/scaffold",
                     params={"id": "x", "kind": "class", "class_name": "MyThing"})
    body = res.json()
    assert body["kind"] == "class"
    assert body["entry_point"] == "MyThing"
    assert "class MyThing:" in body["template"]

    res = client.get("/api/scaffold",
                     params={"id": "x", "kind": "class", "class_name": "not valid"})
    assert res.status_code == 400


def test_solution_endpoints(client):
    client.post("/api/problems", json=PROBLEM)
    res = client.get("/api/problems/two-sum/solution")
    assert res.json() == {"code": None, "exists": False}

    client.put("/api/problems/two-sum/solution", json={"code": SOLVED_CODE})
    res = client.get("/api/problems/two-sum/solution")
    assert res.json()["exists"] is True
    assert res.json()["code"] == SOLVED_CODE

    detail = client.get("/api/problems/two-sum").json()
    assert detail["has_solution"] is True


def test_run_and_submit_flow(client):
    client.post("/api/problems", json=PROBLEM)

    # run: wrong code fails examples
    res = client.post("/api/problems/two-sum/run",
                      json={"code": "def twoSum(nums, target):\n    return [9, 9]\n"})
    body = res.json()
    assert body["all_passed"] is False
    assert body["results"][0]["status"] == "failed"
    assert body["solved"] is False

    # attempt recorded
    state = client.get("/api/problems/two-sum").json()["state"]
    assert state["attempts"] == 1

    # run: correct code passes examples only
    res = client.post("/api/problems/two-sum/run", json={"code": SOLVED_CODE})
    assert res.json()["all_passed"] is True

    # submit: all tests (example + hidden) pass → solved
    res = client.post("/api/problems/two-sum/submit", json={"code": SOLVED_CODE})
    body = res.json()
    assert len(body["results"]) == 2
    assert body["all_passed"] is True
    assert body["solved"] is True

    state = client.get("/api/problems/two-sum").json()["state"]
    assert state["solved"] is True
    assert state["best_time_ms"] is not None

    # status filter now sees it
    assert len(client.get("/api/problems", params={"status": "solved"}).json()["problems"]) == 1


def test_run_on_problem_without_tests(client):
    client.post("/api/problems", json={**PROBLEM, "id": "no-tests",
                                       "examples": [], "hidden_tests": []})
    res = client.post("/api/problems/no-tests/run", json={"code": "def f(): pass"})
    assert res.status_code == 400


def test_run_404(client):
    assert client.post("/api/problems/ghost/run", json={"code": ""}).status_code == 404


def test_validate_endpoint(client):
    res = client.post("/api/validate", json=PROBLEM)
    assert res.json() == {"valid": True, "errors": []}

    bad = {**PROBLEM, "template": "def other():\n    pass\n"}
    res = client.post("/api/validate", json=bad)
    assert res.json()["valid"] is False
    assert res.json()["errors"][0]["path"] == "template"


def test_verify_endpoint_detects_bad_reference(client):
    bad = {**PROBLEM,
           "examples": [{"input": {"nums": [2, 7], "target": 9}, "output": [99, 99]}]}
    res = client.post("/api/verify", json=bad)
    body = res.json()
    assert body["valid"] is False
    assert "reference solution fails" in body["errors"][0]["message"]

    res = client.post("/api/verify", json=PROBLEM)
    assert res.json()["valid"] is True


def test_verify_without_reference(client):
    no_ref = {k: v for k, v in PROBLEM.items() if k != "reference_solution"}
    res = client.post("/api/verify", json=no_ref)
    assert res.json() == {"valid": True, "errors": []}


def test_scaffold_and_schema(client):
    res = client.get("/api/scaffold", params={"id": "fresh-thing"})
    body = res.json()
    assert body["id"] == "fresh-thing"
    assert "def solve(" in body["template"]

    res = client.get("/api/schema")
    body = res.json()
    assert "schema" in body and "sample" in body
    # prelude is exposed so the UI (and agents) can discover it
    assert "defaultdict" in body["prelude"]
    assert "heapq" in body["prelude"]


def test_static_spa_served(client):
    res = client.get("/")
    assert res.status_code == 200
    assert "leetcode-local" in res.text