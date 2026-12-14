# Problem schema reference

The machine-readable schema is always available via `lc schema` (or
`GET /api/schema`). This document is the prose version — the contract between
you, the CLI, the web UI, and any AI agent authoring problems.

## File format

A problem is a JSON object. A *pack* file may contain:

- a single problem object
- a bare array of problem objects
- `{"kind": "leetcode-local-pack", "version": 1, "problems": [...], "solutions": {"<id>": "<code>"}}`

`lc import` and `lc validate` accept all three shapes.

## Fields

| Field | Type | Required | Notes |
|---|---|---|---|
| `id` | string | yes | kebab-case (`^[a-z0-9]+(-[a-z0-9]+)*$`), unique across the library, used as the filename |
| `title` | string | yes | display title |
| `kind` | `"function" \| "class"` | no | default `"function"`. `"class"` = stateful design problems (see below) |
| `difficulty` | `"easy" \| "medium" \| "hard"` | yes | |
| `tags` | string[] | no | free-form; used for filtering |
| `statement` | string | no | **markdown** (rendered with marked.js) |
| `constraints` | string | no | plain text, shown verbatim |
| `entry_point` | string | yes | `kind=function`: valid Python identifier, the function tests call. `kind=class`: the **class** to instantiate |
| `template` | string | yes | starter code shown in the editor; must define `def <entry_point>(` (function) or `class <entry_point>:` (class) |
| `methods` | MethodSpec[] | no | `kind=class` only: UI documentation for the constructor/methods |
| `examples` | TestCase[] | no | visible tests — what **Run** executes |
| `hidden_tests` | TestCase[] | no | what **Submit** adds on top of examples |
| `hints` | string[] | no | shown in a collapsible section |
| `editorial` | string \| null | no | markdown; revealed in the UI only after solving |
| `reference_solution` | string \| null | no | known-good solution; see self-check below |
| `limits.time_seconds` | number | no | per-test wall time (default 5, max 120) |
| `limits.memory_mb` | number \| null | no | best-effort memory cap (default null = off; see caveats) |

### TestCase

| Field | Type | Notes |
|---|---|---|
| `input` | object | `kind=function`: JSON object of **keyword arguments** passed to `entry_point`. `kind=class`: `{"operations": [...], "arguments": [[...], ...]}` — see below |
| `output` | any JSON value | expected return value; for class tests, a list parallel to `operations` |
| `explanation` | string \| null | optional, shown under examples |

### MethodSpec (`kind=class` only)

| Field | Type | Notes |
|---|---|---|
| `name` | string | method name; use the **class name** for a constructor row |
| `signature` | string | e.g. `"add(start: int, end: int) -> None"` |
| `description` | string | shown in the UI's Interface section |

Declared methods (other than the constructor row) are checked against the
template via AST: a name missing from the class is a validation error.

## Class-based (design) problems

`kind: "class"` problems exercise stateful objects — caches, streams, custom
data structures — via **sequential operation sequences** (LeetCode's design-
problem format). A test case:

```json
{
  "input": {
    "operations": ["IntervalStream", "add", "add", "getIntervals"],
    "arguments": [[], [5, 8], [1, 3], []]
  },
  "output": [null, null, null, [[1, 3], [5, 8]]]
}
```

Rules:

- `operations[0]` must be the constructor (`entry_point` class name); its
  arguments are the constructor args. The constructor may only appear first.
- Each later operation calls that method **on the same instance**, in order.
  `arguments[i]` is the positional-arg list for `operations[i]`; `output[i]`
  is the expected return (`null` for constructor/void calls).
- Operations beginning with `_` cannot be dispatched — the harness only
  reaches public methods, and the solution never sees the operations array
  (online semantics are enforced structurally).
- **Fresh instance per test case**: state persists between invocations
  within a test, never across tests.
- **Mutable results are snapshotted**: list/dict/set returns are deep-copied
  immediately after each call, so an implementation that returns an internal
  container can't have earlier captured results corrupted by later mutations.
- Comparison is per-operation strict JSON equality (same semantics as
  function mode); failures report the **first differing operation index**
  (`failed_at`) with expected vs actual for that op.

### Generator (performance) tests

A test case whose `input` contains `"generator"` instead of operations is
**performance-only**: the harness expands a deterministic operation sequence
and checks it completes within `limits` — there is no expected output
(`output` must be `null`). This is how stress tests distinguish efficient
solutions from quadratic ones without embedding megabytes of operations in
the problem file.

```json
{
  "input": {
    "generator": {
      "seed": 20261214,
      "phases": [
        {"method": "add", "count": 60000,
         "args": [{"pair": [0, 200000], "width": 1}]},
        {"method": "getIntervals", "count": 3, "args": []}
      ]
    }
  },
  "output": null
}
```

- Phases run sequentially; the constructor is inserted automatically first.
- The sequence is `random.Random(seed)` — **identical seeds give identical
  sequences** across runs and platforms (deterministic stress tests).
- Arg spec forms per parameter:
  - `[lo, hi]` — uniform random int
  - `{"pair": [lo, hi]}` — ordered pair `lo <= a <= b <= hi`
  - `{"pair": [lo, hi], "width": w}` — ordered pair with `b - a <= w`
    (small width + wide range forces many disjoint items: the insertion
    stress pattern)
  - `{"const": v}` — fixed value
- Caps: `count` ≤ 500,000 per phase, ≤ 1,000,000 total generated calls.
- A generator test passes when the run finishes within the time limit;
  exceeding it is a TLE (that's the point — a quadratic reference-free
  solution fails here while an efficient one passes).

Starter skeleton for LLM authoring: `templates/class-problem.json`
(structurally valid as-is; fill the TODOs). Complete worked example:
`examples/interval-stream.json` (treap reference + two generator stress
tests, verified so that a naive re-merge-per-add solution TLEs).

## Test semantics

- The runner calls `entry_point(**input)` and compares the return value to
  `output` using **structural JSON equality**:
  - lists are ordered and element-wise compared
  - dicts ignore key order
  - **booleans are not numbers**: `true != 1`, recursively (`[true] != [1]`)
- Results must be JSON-serializable. Returning a `set` or custom object
  yields a `not_serializable` status (with a `repr` for debugging) instead of
  a silent pass.
- Solution `print` output is captured per test and displayed, never mixed
  into the result protocol.
- Per-test timeout is `limits.time_seconds` (SIGALRM inside the harness);
  exceeding it marks the test `tle`. A wall-clock backstop covers the whole
  run.

## Pre-imported modules (the prelude)

Every solution runs with this prelude exec'd into its namespace first, so
these names are available **without explicit imports** (in the editor, in
`lc solve`, `lc expect`, and under the Docker executor alike):

```python
import bisect, collections, heapq, itertools, math, re, string, sys
from collections import Counter, OrderedDict, defaultdict, deque, namedtuple
from functools import cache, cmp_to_key, lru_cache, partial, reduce
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple, Union
```

Notes:

- Explicit imports (`from collections import defaultdict`) still work — and
  are more portable if a solution gets copied to another judge. Both styles
  are fine; the UI lists the prelude under "Pre-imported in the execution
  environment" on each problem page.
- The prelude does **not** raise the recursion limit. For deep recursive
  solutions, call `sys.setrecursionlimit(...)` yourself (`sys` is imported).
- The prelude is defined in `lc/harness.py` (`PRELUDE`) and exposed via
  `GET /api/schema` (`prelude` field) — one source of truth.

## Resource limits — caveats

- **Time** limits are reliably enforced (per-test alarm + wall-clock backstop).
- **Memory** limits use `RLIMIT_AS`, which **macOS does not enforce** (the
  syscall fails there). The harness tries anyway and degrades gracefully;
  inside the optional Docker executor (`--executor docker` /
  `LC_EXECUTOR=docker`) the container's `--memory` cap *is* enforced.
  For local use, treat memory_mb as documentation, not a guarantee.

## The reference-solution self-check

`reference_solution` is optional but strongly recommended — especially for
problems authored by an LLM. `lc validate` (and the authoring UI's **Verify
test cases** button) runs it against *every* example and hidden test. If the
reference disagrees with an expected output, validation fails with the exact
location. This catches the most common authoring bug: hand- or
model-written expected outputs that don't match reality.

If a problem legitimately has multiple valid answers (e.g., "return *any*
index pair"), don't encode a single expected output — pick a canonical
problem variant, or wait for custom-validator support (planned, v2).

## Authoring workflow with an agent

See `AGENTS.md` in the repo root. Short version:

1. `lc schema` → paste into a chatbot, or let an agent read it
2. draft the JSON (solution-first: write the reference solution, derive
   expected outputs with `lc expect`)
3. `lc validate your-file.json` → fix reported errors → repeat
4. `lc import your-file.json`