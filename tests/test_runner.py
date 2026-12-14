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


# ------------------------------------------------------------- class mode

from conftest import CLASS_PROBLEM, COUNTER_SOLVED


def cspec(ops, args, out, phase="example", number=1):
    return TestSpec(phase, number, {"operations": ops, "arguments": args}, out)


def run_class(src, specs, **kw):
    return run_tests(src, "Counter", specs, kind="class", **kw)


def test_class_state_persists_between_invocations():
    report = run_class(COUNTER_SOLVED, [
        cspec(["Counter", "add", "add", "get"], [[], [5], [3], []],
              [None, None, None, 8]),
    ])
    assert report.all_passed, report.results[0].error


def test_class_state_isolated_across_test_cases():
    # each test case gets a fresh instance — the second starts from 0
    report = run_class(COUNTER_SOLVED, [
        cspec(["Counter", "add", "get"], [[], [10], []], [None, None, 10]),
        cspec(["Counter", "get"], [[], []], [None, 0], phase="hidden", number=1),
    ])
    assert report.all_passed


def test_class_wrong_answer_reports_first_failing_op():
    src = (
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
    report = run_class(src, [
        cspec(["Counter", "add", "add", "get"], [[], [5], [3], []],
              [None, None, None, 8]),
    ])
    r = report.results[0]
    assert r.status == "failed"
    assert r.failed_at == 3  # the get() call
    assert r.actual == [None, None, None, 9]


def test_class_mutable_results_are_snapshotted():
    # snapshot() returns the internal list directly; clear() then mutates it.
    # Without an immediate deep-copy, the first captured result would be
    # corrupted to [] by the later clear().
    src = (
        "class Counter:\n"
        "    def __init__(self):\n"
        "        self.items = []\n"
        "\n"
        "    def push(self, x):\n"
        "        self.items.append(x)\n"
        "\n"
        "    def snapshot(self):\n"
        "        return self.items\n"
        "\n"
        "    def clear(self):\n"
        "        self.items.clear()\n"
    )
    report = run_tests(src, "Counter", [
        cspec(["Counter", "push", "snapshot", "clear", "snapshot"],
              [[], [1], [], [], []], [None, None, [1], None, []]),
    ], kind="class")
    assert report.all_passed, report.results[0].error or report.results[0].actual


def test_class_unknown_operation():
    report = run_class(COUNTER_SOLVED, [
        cspec(["Counter", "nope"], [[], []], [None, None]),
    ])
    r = report.results[0]
    assert r.status == "error"
    assert r.op_index == 1
    assert "unknown operation" in r.error


def test_class_private_operation_blocked():
    src = (
        "class Counter:\n"
        "    def __init__(self):\n"
        "        self.n = 0\n"
        "\n"
        "    def _secret(self):\n"
        "        return self.n\n"
    )
    report = run_class(src, [cspec(["Counter", "_secret"], [[], []], [None, 0])])
    r = report.results[0]
    assert r.status == "error"
    assert "private/dunder" in r.error


def test_class_constructor_must_be_first():
    report = run_class(COUNTER_SOLVED, [
        cspec(["Counter", "add", "Counter", "get"], [[], [5], [], []],
              [None, None, None, 5]),
    ])
    r = report.results[0]
    assert r.status == "error"
    assert "constructor may only be the first" in r.error


def test_class_missing_constructor():
    report = run_class(COUNTER_SOLVED, [
        cspec(["add"], [[5]], None),
    ])
    r = report.results[0]
    assert r.status == "error"
    assert "constructor operation is missing" in r.error


def test_class_entry_point_not_a_class():
    report = run_tests("def Counter():\n    pass\n", "Counter",
                       [cspec(["Counter"], [[]], [None])], kind="class")
    assert report.fatal and "not a class" in report.fatal


def test_class_exception_in_method():
    src = (
        "class Counter:\n"
        "    def __init__(self):\n"
        "        self.n = 0\n"
        "\n"
        "    def add(self, k):\n"
        "        self.n += k\n"
        "\n"
        "    def get(self):\n"
        "        raise ValueError('nope')\n"
    )
    report = run_class(src, [cspec(["Counter", "get"], [[], []], [None, 0])])
    r = report.results[0]
    assert r.status == "error"
    assert r.op_index == 1
    assert "ValueError" in r.error


def test_class_timeout():
    src = (
        "import time\n"
        "class Counter:\n"
        "    def add(self, k):\n"
        "        time.sleep(30)\n"
    )
    report = run_class(src, [cspec(["Counter", "add"], [[], [1]], [None, None])],
                       time_seconds=1)
    r = report.results[0]
    assert r.status == "tle"
    assert r.op_index == 1


def test_class_operations_arguments_mismatch():
    report = run_class(COUNTER_SOLVED, [
        TestSpec("example", 1, {"operations": ["Counter", "add"], "arguments": [[]]}, None),
    ])
    r = report.results[0]
    assert r.status == "error"
    assert "equal length" in r.error


def test_class_generator_deterministic_and_perf_only():
    gen_input = {
        "generator": {
            "seed": 42,
            "phases": [
                {"method": "add", "count": 200, "args": [[-1000, 1000]]},
                {"method": "get", "count": 5, "args": []},
            ],
        }
    }
    spec = TestSpec("hidden", 1, gen_input, None)  # output None → perf-only
    r1 = run_class(COUNTER_SOLVED, [spec]).results[0]
    r2 = run_class(COUNTER_SOLVED, [spec]).results[0]
    assert r1.status == "passed", r1.error
    assert r1.actual == r2.actual  # same seed → identical captured outputs
    assert len(r1.actual) == 206  # constructor + 200 adds + 5 gets

    # different seed → different sequence (sanity that the seed matters)
    other = {**gen_input, "generator": {**gen_input["generator"], "seed": 43}}
    r3 = run_class(COUNTER_SOLVED, [TestSpec("hidden", 1, other, None)]).results[0]
    assert r3.status == "passed"
    assert r3.actual != r1.actual


def test_class_bool_vs_int_strict():
    src = "class Counter:\n    def get(self):\n        return 1\n"
    report = run_class(src, [cspec(["Counter", "get"], [[], []], [None, True])])
    r = report.results[0]
    assert r.status == "failed"
    assert r.failed_at == 1  # 1 != True under strict JSON equality


def test_class_length_mismatch_fails():
    report = run_class(COUNTER_SOLVED, [
        cspec(["Counter", "get"], [[], []], [None, 0, 99]),
    ])
    r = report.results[0]
    assert r.status == "failed"
    assert r.failed_at == 2