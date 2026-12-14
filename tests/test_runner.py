"""Runner tests — these spawn real subprocesses (the honest way)."""

import textwrap

from lc.runner import TestSpec, json_equal, run_once, run_tests

TWO_SUM = textwrap.dedent("""
    def twoSum(nums, target):
        seen = {}
        for i, n in enumerate(nums):
            if target - n in seen:
                return [seen[target - n], i]
            seen[n] = i
        return []
""")


def spec(inp, out, phase="example", number=1):
    return TestSpec(phase, number, inp, out)


def run(src, entry, specs, **kw):
    return run_tests(src, entry, specs, **kw)


def test_passing_solution():
    report = run(TWO_SUM, "twoSum", [
        spec({"nums": [2, 7, 11, 15], "target": 9}, [0, 1]),
        spec({"nums": [3, 3], "target": 6}, [0, 1], phase="hidden", number=1),
    ])
    assert report.all_passed
    assert all(r.status == "passed" for r in report.results)
    assert report.total_ms > 0


def test_wrong_answer():
    report = run(TWO_SUM, "twoSum", [spec({"nums": [1, 2], "target": 99}, [0, 1])])
    assert not report.all_passed
    assert report.results[0].status == "failed"
    assert report.results[0].actual == []


def test_exception_becomes_error_with_traceback():
    src = "def boom(x):\n    raise ValueError('kaboom')\n"
    report = run(src, "boom", [spec({"x": 1}, None)])
    assert report.results[0].status == "error"
    assert "kaboom" in report.results[0].error
    assert "ValueError" in report.results[0].traceback


def test_syntax_error_is_fatal():
    report = run("def broken(:\n", "broken", [spec({}, None)])
    assert report.fatal is not None
    assert "syntax error" in report.fatal
    assert all(r.status == "error" for r in report.results)


def test_missing_entry_point_is_fatal():
    report = run("x = 1\n", "solve", [spec({}, None)])
    assert report.fatal is not None
    assert "entry_point" in report.fatal


def test_module_level_error_is_fatal():
    src = "import sys\nsys.exit(1)\ndef solve(): pass\n"
    report = run(src, "solve", [spec({}, None)])
    assert report.fatal is not None
    assert report.fatal_traceback


def test_timeout_is_tle():
    src = "import time\ndef slow():\n    time.sleep(30)\n"
    report = run(src, "slow", [spec({}, None)], time_seconds=1)
    assert report.results[0].status == "tle"
    assert report.results[0].runtime_ms is not None


def test_print_output_is_captured_not_corrupting():
    src = textwrap.dedent("""
        def solve():
            print("hello from solution")
            print("to stderr", file=__import__("sys").stderr)
            return 42
    """)
    report = run(src, "solve", [spec({}, 42)])
    assert report.all_passed
    assert "hello from solution" in report.results[0].stdout


def test_non_serializable_result():
    src = "def solve():\n    return {1, 2, 3}\n"
    report = run(src, "solve", [spec({}, None)])
    assert report.results[0].status == "not_serializable"
    assert "1" in report.results[0].actual_repr or "set" in report.results[0].actual_repr


def test_bool_is_not_number():
    src_true = "def solve():\n    return True\n"
    src_int = "def solve():\n    return 1\n"
    report = run(src_true, "solve", [spec({}, 1)])
    assert report.results[0].status == "failed"
    report = run(src_int, "solve", [spec({}, True)])
    assert report.results[0].status == "failed"
    report = run(src_true, "solve", [spec({}, True)])
    assert report.all_passed


def test_json_equal_semantics():
    assert json_equal([1, [2, {"a": 1}]], [1, [2, {"a": 1}]])
    assert not json_equal([1, 2], [2, 1])
    assert not json_equal({"a": 1, "b": 2}, {"a": 1})
    assert not json_equal(True, 1)
    assert not json_equal([True], [1])
    assert json_equal(None, None)
    assert not json_equal(None, 0)


def test_run_once():
    payload = run_once(TWO_SUM, "twoSum", {"nums": [2, 7], "target": 9})
    assert payload["ok"]
    assert payload["result"] == [0, 1]

    payload = run_once("def solve(:\n", "solve", {})
    assert not payload["ok"]
    assert payload["fatal"]


def test_run_once_error():
    payload = run_once("def solve():\n    raise RuntimeError('x')\n", "solve", {})
    assert not payload["ok"]
    assert payload["status"] == "error"
    assert "RuntimeError" in payload["error"]


def test_unknown_executor():
    report = run_tests(TWO_SUM, "twoSum", [spec({"nums": [], "target": 0}, [])],
                       executor="quantum")
    assert report.fatal and "unknown executor" in report.fatal


def test_empty_specs():
    report = run(TWO_SUM, "twoSum", [])
    assert report.results == []
    assert not report.all_passed


# ---------------------------------------------------------------- prelude


def test_prelude_imports_available_without_explicit_imports():
    src = textwrap.dedent("""
        def solve():
            d = defaultdict(int)
            d["x"] += 1
            h = []
            heapq.heappush(h, 3)
            heapq.heappush(h, 1)
            q = deque([1, 2])
            q.append(3)
            return [
                h[0],
                d["x"],
                math.gcd(12, 18),
                reduce(lambda a, b: a + b, [1, 2, 3]),
                Counter("aab").most_common(1)[0][1],
                bisect.bisect_left([1, 3, 5], 4),
                len(list(itertools.permutations([1, 2]))),
                lru_cache(maxsize=None)(lambda n: n)(7),
                re.fullmatch(r"\\d+", "123") is not None,
                string.ascii_lowercase[0],
                list(q),
                sys.version_info >= (3, 11),
            ]
    """)
    report = run(src, "solve", [spec({}, [1, 1, 6, 6, 2, 2, 2, 7, True, "a", [1, 2, 3], True])])
    assert report.all_passed, report.results[0].error or report.results[0].traceback


def test_prelude_typing_names_available():
    src = "def solve() -> List[int]:\n    return [1, 2]\n"
    report = run(src, "solve", [spec({}, [1, 2])])
    assert report.all_passed, report.results[0].error


def test_explicit_imports_still_work_alongside_prelude():
    src = textwrap.dedent("""
        from collections import defaultdict
        import heapq
        def solve():
            d = defaultdict(list)
            d["a"].append(1)
            h = [2, 1]
            heapq.heapify(h)
            return [dict(d), h]
    """)
    report = run(src, "solve", [spec({}, [{"a": [1]}, [1, 2]])])
    assert report.all_passed


def test_prelude_does_not_shift_solution_traceback_lines():
    # the raise is on line 3 of the solution source; a concatenated prelude
    # would report a different line number
    src = "def solve():\n    x = 1\n    raise ValueError('boom')\n"
    report = run(src, "solve", [spec({}, None)])
    assert report.results[0].status == "error"
    assert "line 3" in report.results[0].traceback


def test_fatal_phase_is_reported():
    r = run("def broken(:\n", "broken", [spec({}, None)])
    assert r.fatal_phase == "compile"

    r = run("1/0\ndef solve():\n    pass\n", "solve", [spec({}, None)])
    assert r.fatal_phase == "exec"

    r = run("x = 1\n", "solve", [spec({}, None)])
    assert r.fatal_phase == "entry_point"