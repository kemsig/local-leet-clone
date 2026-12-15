# leetcode-local

A local, offline LeetCode clone for Python 3. Import problem packs (JSON),
write solutions in a browser editor, run them against test cases, track
progress — no network, no accounts, no build step. Built for doing problems on
a flight, and for authoring problems with an AI agent (see `AGENTS.md`).

> This is an independent project. It is not affiliated with, endorsed by, or
> sponsored by LeetCode.

## Quick start

```bash
cd leetcode-local
python3 -m venv .venv
.venv/bin/pip install -e .

# import the sample problems and go
.venv/bin/lc import examples/two-sum.json examples/valid-palindrome.json
.venv/bin/lc serve
# → http://127.0.0.1:8765
```

Everything the UI needs (CodeMirror, marked.js) is vendored under
`lc/static/vendor/` — the app makes zero network calls at runtime.

## Web app

- **Problems list** — filter by difficulty/tag/status; solved badges.
- **Solve page** — statement + editor. **Run** tests the visible examples,
  **Submit** adds the hidden tests. Your code is **saved automatically on
  every Run/Submit** (or via the Save button / Cmd-Ctrl+S) and reloaded the
  next time you open the problem. Editorial & reference solution unlock after
  solving.
- **Submissions history** — every Submit is recorded (verdict, runtime, the
  exact code, per-test results); expand entries on the problem page to review
  past attempts. `lc submissions <id>` shows the same from the CLI.
- **Notes** — per-problem notes (approach, complexity, links…) autosave as
  you type, stored with your progress.
- **Authoring** — the New/Edit problem page has a **Form** editor and a
  **JSON** mode: paste a problem object straight into the JSON editor and hit
  Save — it's validated against the schema on save.
- **Class (design) problems** — operation sequences rendered as tables,
  per-operation failure highlighting, method-spec display, and a "Try custom
  operations" panel for running ad-hoc sequences against your code.
- **Theme** — the ☀/☾ button in the header toggles light/dark; the choice is
  remembered.

## CLI

All commands work as `lc ...` (installed) or `python -m lc ...` (no install).
`--json` variants exist for agents; errors go to stderr; exit 0 = success.

| Command | What it does |
|---|---|
| `lc serve [--port 8765]` | start the web app |
| `lc schema` | print the problem JSON schema + a sample (paste into a chatbot) |
| `lc new <id>` | scaffold a problem JSON template (`--kind class` for design problems) |
| `lc validate <file...>` | validate problems; errors include JSON paths; runs the reference-solution self-check |
| `lc import <file...>` | import problem(s) or pack(s); atomic — nothing written if anything is invalid |
| `lc list` | list problems with progress (`--difficulty/--tag/--status`) |
| `lc show <id>` | show a problem (`--spoilers` reveals editorial/reference) |
| `lc solve <id> --code f.py` | run all tests headlessly (does not record progress) |
| `lc expect --solution f.py --entry fn --input '{...}'` | run one input, print the result JSON — for deriving expected outputs (auto-detects class input via an `operations` key) |
| `lc submissions <id>` | show a problem's submission history (newest first) |
| `lc export [--out pack.json]` | bundle problems (`--include-solutions`) |

Global: `--data-dir DIR` (or `LC_DATA_DIR`, default `./data`).

## Data layout

```
data/
  problems/<id>.json      one file per problem (git/USB friendly)
  solutions/<id>.py       saved solution (latest Run/Submit or Save button)
  submissions/<id>.json   submission history — one entry per Submit, with
                          code, verdict, per-test results (LeetCode-style)
  state.json              progress: solved, attempts, timestamps, notes
```

All writes are atomic; the folder is portable — copy it between machines or
keep it in a git repo.

## Execution model & safety

Solutions run in a child Python process (the same interpreter as the app) via
`lc/harness.py`:

- common modules are **pre-imported** for every solution (`defaultdict`,
  `deque`, `Counter`, `heapq`, `bisect`, `itertools`, `math`, `re`,
  `lru_cache`, `reduce`, typing names, …) — explicit imports still work;
  full list in `docs/PROBLEM_SCHEMA.md` and under the editor in the UI
- per-test timeout via `SIGALRM` + a wall-clock backstop for the whole run
- `RLIMIT_CPU` best-effort; `RLIMIT_AS` is attempted but **not enforceable on
  macOS** (degrades to time limits only)
- solution `print` output is captured per test, never mixed into the result
  protocol

This is **not a security sandbox** — it's fine for code you or your own agent
wrote. For stronger isolation, use the optional Docker executor:

```bash
docker pull python:3.12-slim        # do this BEFORE going offline
LC_EXECUTOR=docker lc serve         # or: lc solve <id> --executor docker
```

The container runs with `--network=none`, `--cap-drop=ALL`,
`--security-opt=no-new-privileges`, a pid cap, read-only rootfs, and an
enforced `--memory` limit. Custom image: `LC_DOCKER_IMAGE=...`.

## Comparison semantics

Structural JSON equality: lists ordered, dicts key-order-insensitive, and
**booleans are not numbers** (`true != 1`, recursively). Results must be
JSON-serializable; non-serializable returns are reported, not silently passed.

## Authoring with an agent

See `AGENTS.md` (workflow contract) and `docs/PROBLEM_SCHEMA.md` (field
reference). Short version: `lc schema` → draft JSON → `lc expect` to derive
expected outputs from a reference solution → `lc validate` loop → `lc import`.
The web UI also has a full authoring form with Validate / Verify buttons.

## Tests

```bash
.venv/bin/pip install -e ".[dev]"
.venv/bin/pytest
```

## Vendored assets

- CodeMirror 5.65.16 (MIT, see `lc/static/vendor/codemirror.LICENSE`) — editor
- marked 12.0.2 (MIT) — markdown rendering

## Out of scope (by design)

Accounts, contests, leaderboards, network features, multi-user support.

## License

MIT — see `LICENSE`.