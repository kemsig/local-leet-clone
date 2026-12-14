# AGENTS.md — authoring problems as an AI agent

You are helping author problems for **leetcode-local**, a local offline
LeetCode clone. Problems are JSON files; the CLI validates, imports, and runs
them. This file is the contract — follow the workflow below.

## Ground rules

- **Do not hand-edit `data/state.json`** (user progress) or existing problems
  unless asked. New problems go in a scratch file, then get imported.
- Never fabricate expected outputs. Derive them by **running** the reference
  solution (`lc expect`) — see Workflow B.
- All commands work as `python -m lc ...` from the repo root (no install
  needed) or `lc ...` if installed.
- Full field reference: `docs/PROBLEM_SCHEMA.md`. Machine-readable schema:
  `python -m lc schema`.

## Authoring rules (what validation enforces)

- `id`: kebab-case, unique (`^[a-z0-9]+(-[a-z0-9]+)*$`)
- `entry_point` must be a valid identifier and appear as `def <entry_point>(`
  in `template`
- `examples[].input` / `hidden_tests[].input`: JSON **objects** of keyword
  arguments matching the function signature
- Comparison is strict JSON equality; `true != 1` (recursively). Results must
  be JSON-serializable.
- Always include a `reference_solution` when you can write one — the validator
  runs it against every test case and flags disagreements.
- The execution environment pre-imports common modules (`defaultdict`,
  `deque`, `Counter`, `heapq`, `bisect`, `itertools`, `math`, `re`,
  `lru_cache`, `reduce`, typing names, …) — see the "prelude" section of
  `docs/PROBLEM_SCHEMA.md`. You may rely on them, but writing explicit
  imports is harmless and keeps solutions portable.
- Test suites should cover: the happy path, empty/degenerate inputs,
  duplicates or repeated elements, boundary values from the constraints, and
  at least one case that fails a naive-but-plausible solution.
- `statement` is markdown. Include the function signature/semantics explicitly
  (what to return, in what order, for which inputs).

## Workflow A — user pastes a fully-specified problem (+ usually a solution)

1. Read `docs/PROBLEM_SCHEMA.md` (and `examples/two-sum.json` as a model).
2. Draft `<kebab-id>.json`: split statement/constraints, set `entry_point` +
   `template`, paste the given solution as `reference_solution`.
3. Derive test cases: at least the user's examples plus the edge cases listed
   above. For any expected output you are not 100% sure of, verify with
   `lc expect` against the reference solution.
4. Loop: `python -m lc validate <file>.json` → fix every reported error
   (errors include JSON paths) → repeat until clean.
5. `python -m lc import <file>.json` (refuses on any error; `--force` to
   overwrite an existing id).
6. Optional sanity check: write your own independent solution and run
   `python -m lc solve <id> --code <your-solution.py>` — must exit 0.

## Workflow B — vague idea; workshop it with the user

1. Interview first (ask, don't assume): target difficulty? core concept
   (arrays/hashing/DP/graphs/strings/two-pointers…)? input/output shape?
   can there be multiple valid answers? (if yes, say so — single-expected-
   output problems can't express that yet)
2. **Solution-first authoring**: write the reference solution *before* the
   test cases.
3. Generate candidate inputs (happy path + edges), then derive each expected
   output by running:
   ```
   python -m lc expect --solution ref.py --entry <fn> --input '{"...": ...}'
   ```
   Whatever `lc expect` prints is exactly what the runner will compute.
4. Assemble the problem JSON, then the same validate → import loop as
   Workflow A steps 4–5.

## Class-based (design) problems

Prefer `kind: "class"` when the core challenge involves any of:

- persistent mutable state across calls
- online algorithms / streaming data (each call sees only past state)
- dynamic queries and updates
- cache implementations (LRU, TTL, rate limiters)
- custom data structures
- stateful object-oriented design

Schema, operation-sequence format, dispatch rules, and generator stress
tests: `docs/PROBLEM_SCHEMA.md` ("Class-based (design) problems"). Skeleton
for filling in: `templates/class-problem.json`. Worked example:
`examples/interval-stream.json`.

Authoring rules (in addition to the general rules above):

- `entry_point` is the class name; `template` must contain
  `class <entry_point>:`; declare `methods` rows for the UI (constructor row
  uses the class name).
- Test cases: `operations[0]` is the constructor; every operation is a
  public method (no `_` names); `arguments`/`output` parallel to
  `operations`; `null` for constructor/void returns.
- Derive expected outputs with `lc expect` — it auto-detects class input:
  ```
  python -m lc expect --solution ref.py --entry MyClass \
      --input '{"operations": ["MyClass", "add", "get"], "arguments": [[], [5], []]}'
  ```
- **Stress tests**: use `generator` test cases (deterministic seeds, no
  expected output — pass = finishes in time) for anything with a complexity
  requirement. Pattern for insertion stress: `{"pair": [lo, hi], "width": 1}`
  over a wide range forces many disjoint items. Where practical, verify the
  stress test actually discriminates: run a naive/quadratic solution through
  `lc solve` and confirm it TLEs while the reference passes.
- State semantics to respect when writing tests: fresh instance per test
  case; mutable returns are snapshotted per call; solutions never see the
  operations array.

## Definition of done

- [ ] `python -m lc validate <file>.json` exits 0 (including the reference
      self-check passing all tests)
- [ ] `python -m lc import <file>.json` succeeds
- [ ] (recommended) an independently written solution passes
      `python -m lc solve <id>` with exit code 0

## Useful commands

```
python -m lc schema                      # JSON schema + sample problem
python -m lc new <id>                    # scaffold a template file
python -m lc validate <file...> [--json] # errors with JSON paths; exit 0/1
python -m lc import <file...> [--force]  # atomic: nothing written if any error
python -m lc list [--json]               # what's in the library
python -m lc show <id> --json            # full problem + progress state
python -m lc solve <id> --code f.py      # run all tests headlessly (no state change)
python -m lc expect --solution f.py --entry fn --input '{...}'   # print result JSON
python -m lc submissions <id> [--json]   # past Submits (verdict, code, per-test)
python -m lc export --out pack.json      # bundle problems (add --include-solutions)
```

`--json` variants exist on `validate`, `list`, `show`, `solve` for
machine-readable output. Errors go to stderr; exit code 0 = success.