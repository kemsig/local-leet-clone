"""Store tests: problems, solutions, state persistence."""

from lc.schema import Problem
from lc.store import Store


def make_problem(pid="test-prob", **kw):
    return Problem.model_validate({
        "id": pid,
        "title": "Test Problem",
        "difficulty": "easy",
        "entry_point": "solve",
        "template": "def solve() -> int:\n    pass\n",
        **kw,
    })


def test_save_and_get_problem(tmp_path):
    store = Store(tmp_path)
    p = make_problem()
    store.save_problem(p)
    assert store.problem_ids() == {"test-prob"}
    loaded = store.get_problem("test-prob")
    assert loaded == p
    assert store.get_problem("nope") is None


def test_list_problems_sorted_and_skips_corrupt(tmp_path):
    store = Store(tmp_path)
    store.save_problem(make_problem("b-prob"))
    store.save_problem(make_problem("a-prob"))
    (store.problems_dir / "broken.json").write_text("{not json", "utf-8")
    ids = [p.id for p in store.list_problems()]
    assert ids == ["a-prob", "b-prob"]  # corrupt file skipped, no crash


def test_solution_roundtrip(tmp_path):
    store = Store(tmp_path)
    assert store.get_solution("x") is None
    store.save_solution("x", "def solve():\n    return 1\n")
    assert store.get_solution("x") == "def solve():\n    return 1\n"


def test_delete_removes_everything(tmp_path):
    store = Store(tmp_path)
    store.save_problem(make_problem())
    store.save_solution("test-prob", "code")
    store.record_attempt("test-prob")
    assert store.delete_problem("test-prob") is True
    assert store.get_problem("test-prob") is None
    assert store.get_solution("test-prob") is None
    assert store.get_state("test-prob").attempts == 0
    assert store.delete_problem("test-prob") is False


def test_state_progression(tmp_path):
    store = Store(tmp_path)
    st = store.get_state("p1")
    assert not st.solved and st.attempts == 0

    st = store.record_attempt("p1")
    assert st.attempts == 1
    assert st.first_attempt_at is not None

    st = store.record_attempt("p1")
    assert st.attempts == 2

    st = store.record_solve("p1", total_ms=42.0)
    assert st.solved
    assert st.best_time_ms == 42.0
    assert st.solved_at is not None

    st = store.record_solve("p1", total_ms=99.0)
    assert st.best_time_ms == 42.0  # keeps the best

    st = store.record_solve("p1", total_ms=10.0)
    assert st.best_time_ms == 10.0


def test_state_persists_across_instances(tmp_path):
    store = Store(tmp_path)
    store.record_attempt("p1")
    store.record_solve("p1", 5.0)
    fresh = Store(tmp_path)
    st = fresh.get_state("p1")
    assert st.solved and st.attempts == 1 and st.best_time_ms == 5.0


def test_corrupt_state_file_is_tolerated(tmp_path):
    store = Store(tmp_path)
    store.state_path.write_text("{{{", "utf-8")
    st = store.get_state("anything")
    assert st.attempts == 0