"""Command-line interface for leetcode-local.

Every command is available as ``lc ...`` (after ``pip install -e .``) or
``python -m lc ...`` (no install needed — agents prefer this).

Design notes for agent usage:
* ``--json`` flags emit machine-readable output on stdout.
* Errors go to stderr; exit codes are 0 (ok) / 1 (failure).
* ``lc expect`` derives expected outputs by actually running your reference
  solution — the same calling convention the test runner uses.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from .runner import run_once, run_tests, specs_from_problem
from .schema import CLASS_SAMPLE_PROBLEM, SAMPLE_PROBLEM, Problem, scaffold_problem
from .store import Store
from .validation import (
    ValidationError,
    find_duplicate_ids,
    load_pack,
    validate_problem,
    verify_reference,
)


# --------------------------------------------------------------------- helpers


def _resolve_data_dir(args: argparse.Namespace) -> Path:
    return Path(args.data_dir or os.environ.get("LC_DATA_DIR") or "data")


def _read_json_file(path: Path) -> tuple[Any, list[ValidationError]]:
    try:
        return json.loads(path.read_text("utf-8")), []
    except OSError as exc:
        return None, [ValidationError("", f"cannot read file: {exc}")]
    except json.JSONDecodeError as exc:
        return None, [ValidationError("", f"invalid JSON: {exc}")]


def _index_path(index: int, path: str) -> str:
    return f"[{index}]" + (f".{path}" if path else "")


def _status_label(solved: bool, attempts: int) -> str:
    if solved:
        return "solved"
    if attempts:
        return f"{attempts} attempt{'s' if attempts != 1 else ''}"
    return "new"


# --------------------------------------------------------------------- commands


def cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    from .server import create_app

    data_dir = _resolve_data_dir(args)
    app = create_app(data_dir)
    print(
        f"leetcode-local serving on http://{args.host}:{args.port} "
        f"(data: {data_dir.resolve()})",
        flush=True,
    )
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
    return 0


def cmd_schema(args: argparse.Namespace) -> int:
    print(json.dumps(Problem.model_json_schema(), indent=2))
    print("\n# Example problem (paste-friendly)\n")
    print(json.dumps(SAMPLE_PROBLEM, indent=2))
    print("\n# Example class-based (design) problem\n")
    print(json.dumps(CLASS_SAMPLE_PROBLEM, indent=2))
    return 0


def cmd_new(args: argparse.Namespace) -> int:
    out = Path(args.output) if args.output else Path(f"{args.id}.json")
    if out.exists() and not args.force:
        print(f"error: {out} already exists (use --force to overwrite)", file=sys.stderr)
        return 1
    try:
        problem = scaffold_problem(
            args.id,
            title=args.title,
            difficulty=args.difficulty,
            kind=args.kind,
            class_name=args.class_name,
        )
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    _, errors = validate_problem(problem)
    if errors:  # scaffold should always be valid; surface it if not
        for err in errors:
            print(f"error: {err}", file=sys.stderr)
        return 1
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(problem, indent=2, ensure_ascii=False) + "\n", "utf-8")
    print(f"wrote {out}")
    print("next: fill in statement/template/test cases, then run: lc validate " + str(out))
    return 0


def _validate_file(
    path: Path, *, check_reference: bool
) -> tuple[bool, list[ValidationError], int, bool]:
    """Validate one file. Returns (ok, errors, problem_count, had_reference)."""
    data, errors = _read_json_file(path)
    if errors:
        return False, errors, 0, False
    raw_problems, pack_errors = load_pack(data)
    errors = list(pack_errors) + find_duplicate_ids(raw_problems)
    multiple = len(raw_problems) > 1
    count = 0
    had_reference = False
    for i, raw in enumerate(raw_problems):
        problem, errs = validate_problem(raw)
        for err in errs:
            errors.append(
                ValidationError(_index_path(i, err.path) if multiple else err.path, err.message)
            )
        if problem is not None and not errs:
            count += 1
            if problem.reference_solution:
                had_reference = True
                if check_reference:
                    for err in verify_reference(problem):
                        errors.append(
                            ValidationError(
                                _index_path(i, err.path) if multiple else err.path,
                                err.message,
                            )
                        )
    return not errors, errors, count, had_reference


def cmd_validate(args: argparse.Namespace) -> int:
    all_errors: list[dict[str, str]] = []
    file_results: list[dict[str, Any]] = []
    for file in args.files:
        path = Path(file)
        ok, errors, count, had_reference = _validate_file(
            path, check_reference=not args.no_reference_check
        )
        file_results.append(
            {"file": str(path), "valid": ok, "problems": count,
             "errors": [e.to_dict() for e in errors]}
        )
        all_errors += [{"file": str(path), **e.to_dict()} for e in errors]
        if not args.json:
            if ok:
                note = ""
                if had_reference and not args.no_reference_check:
                    note = " (reference solution passes all tests)"
                print(f"{path}: OK — {count} problem(s){note}")
            else:
                print(f"{path}: {len(errors)} error(s)", file=sys.stderr)
                for err in errors:
                    print(f"  {err}", file=sys.stderr)

    if args.json:
        print(json.dumps({"valid": not all_errors, "errors": all_errors,
                          "files": file_results}, indent=2))
    return 1 if all_errors else 0


def cmd_import(args: argparse.Namespace) -> int:
    store = Store(_resolve_data_dir(args))
    known = set() if args.force else store.problem_ids()
    to_save: list[Problem] = []
    all_errors: list[str] = []
    for file in args.files:
        path = Path(file)
        data, errors = _read_json_file(path)
        if errors:
            all_errors += [f"{path}: {e}" for e in errors]
            continue
        raw_problems, pack_errors = load_pack(data)
        errors = list(pack_errors) + find_duplicate_ids(raw_problems)
        batch: list[Problem] = []
        for i, raw in enumerate(raw_problems):
            problem, errs = validate_problem(raw, known_ids=known)
            for err in errs:
                loc = _index_path(i, err.path) if len(raw_problems) > 1 else err.path
                errors.append(ValidationError(loc, err.message))
            if problem is not None and not errs:
                batch.append(problem)
                known.add(problem.id)  # catch duplicates later in the same batch
        if errors:
            all_errors += [f"{path}: {e}" for e in errors]
        else:
            to_save += batch
    if all_errors:
        for line in all_errors:
            print(line, file=sys.stderr)
        print(
            f"import aborted: nothing was written ({len(all_errors)} error(s))",
            file=sys.stderr,
        )
        return 1
    for problem in to_save:
        store.save_problem(problem)
    print(f"imported {len(to_save)} problem(s) into {store.problems_dir.resolve()}")
    return 0


def _filter_problems(
    store: Store, args: argparse.Namespace
) -> list[tuple[Problem, Any]]:
    rows = []
    for p in store.list_problems():
        if getattr(args, "difficulty", None) and p.difficulty != args.difficulty:
            continue
        if getattr(args, "tag", None) and args.tag not in p.tags:
            continue
        st = store.get_state(p.id)
        status = getattr(args, "status", None)
        if status == "solved" and not st.solved:
            continue
        if status == "unsolved" and st.solved:
            continue
        if status == "attempted" and (st.solved or st.attempts == 0):
            continue
        rows.append((p, st))
    return rows


def cmd_list(args: argparse.Namespace) -> int:
    store = Store(_resolve_data_dir(args))
    rows = _filter_problems(store, args)
    if args.json:
        print(json.dumps([
            {"id": p.id, "title": p.title, "difficulty": p.difficulty,
             "tags": p.tags, "state": st.model_dump()}
            for p, st in rows
        ], indent=2))
        return 0
    if not rows:
        print("no problems match (import one with: lc import <file.json>)")
        return 0
    headers = ("ID", "TITLE", "DIFF", "STATUS", "TAGS")
    table = [
        (p.id, p.title, p.difficulty, _status_label(st.solved, st.attempts),
         ", ".join(p.tags))
        for p, st in rows
    ]
    widths = [
        max(len(headers[i]), *(len(row[i]) for row in table))
        for i in range(len(headers))
    ]
    print("  ".join(h.ljust(widths[i]) for i, h in enumerate(headers)).rstrip())
    for row in table:
        print("  ".join(cell.ljust(widths[i]) for i, cell in enumerate(row)).rstrip())
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    store = Store(_resolve_data_dir(args))
    problem = store.get_problem(args.id)
    if problem is None:
        print(f"error: no problem with id '{args.id}'", file=sys.stderr)
        return 1
    state = store.get_state(args.id)
    if args.json:
        print(json.dumps({
            "problem": problem.model_dump(mode="json"),
            "state": state.model_dump(),
            "has_solution": store.get_solution(args.id) is not None,
        }, indent=2))
        return 0
    p = problem
    print(f"{p.title}  [{p.difficulty}]")
    print(f"id: {p.id}   tags: {', '.join(p.tags) or '-'}")
    print(f"status: {_status_label(state.solved, state.attempts)}"
          + (f" (solved {state.solved_at})" if state.solved_at else ""))
    print(f"entry_point: {p.entry_point}")
    print(f"\n--- statement ---\n{p.statement}")
    if p.constraints:
        print(f"\n--- constraints ---\n{p.constraints}")
    for i, tc in enumerate(p.examples, 1):
        print(f"\n--- example {i} ---")
        print(f"input:  {json.dumps(tc.input)}")
        print(f"output: {json.dumps(tc.output)}")
        if tc.explanation:
            print(f"why:    {tc.explanation}")
    print(f"\ntemplate:\n{p.template}")
    print(f"\n{len(p.hidden_tests)} hidden test(s), {len(p.hints)} hint(s)")
    if args.spoilers:
        if p.hints:
            print("\n--- hints ---")
            for h in p.hints:
                print(f"* {h}")
        if p.editorial:
            print(f"\n--- editorial ---\n{p.editorial}")
        if p.reference_solution:
            print(f"\n--- reference solution ---\n{p.reference_solution}")
    else:
        print("(use --spoilers to reveal hints/editorial/reference solution)")
    return 0


def cmd_solve(args: argparse.Namespace) -> int:
    store = Store(_resolve_data_dir(args))
    problem = store.get_problem(args.id)
    if problem is None:
        print(f"error: no problem with id '{args.id}'", file=sys.stderr)
        return 1
    if args.code:
        code = Path(args.code).read_text("utf-8")
    else:
        code = store.get_solution(args.id)
        if code is None:
            print(
                "error: no solution found — pass --code FILE or save one in the web app",
                file=sys.stderr,
            )
            return 1
    specs = specs_from_problem(problem)
    if not specs:
        print("error: problem has no test cases", file=sys.stderr)
        return 1
    report = run_tests(
        code,
        problem.entry_point,
        specs,
        time_seconds=problem.limits.time_seconds,
        memory_mb=problem.limits.memory_mb,
        executor=args.executor,
        kind=problem.kind,
    )
    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        if report.fatal:
            print(f"FATAL: {report.fatal}")
            if report.fatal_traceback:
                print(report.fatal_traceback)
        for r in report.results:
            mark = {"passed": "PASS", "failed": "FAIL"}.get(r.status, r.status.upper())
            line = f"  [{mark:>4}] {r.spec.label}"
            if r.runtime_ms is not None:
                line += f" ({r.runtime_ms:g} ms)"
            print(line)
            if r.status == "failed":
                print(f"         input:    {json.dumps(r.spec.input)}")
                print(f"         expected: {json.dumps(r.spec.output)}")
                print(f"         actual:   {json.dumps(r.actual)}")
            elif r.error:
                print(f"         {r.error}")
        verdict = "Accepted" if report.all_passed else "Wrong Answer"
        print(f"{verdict} — {sum(r.passed for r in report.results)}/{len(report.results)} "
              f"tests passed in {report.total_ms:.0f} ms")
    print("note: CLI solve does not record progress (web app does)", file=sys.stderr)
    return 0 if report.all_passed else 1


def cmd_expect(args: argparse.Namespace) -> int:
    """Run the entry point on one input and print the result as JSON.

    This is the agent workhorse for deriving expected outputs: whatever this
    prints is exactly what the test runner would compute.
    """
    try:
        code = Path(args.solution).read_text("utf-8")
    except OSError as exc:
        print(f"error: cannot read solution: {exc}", file=sys.stderr)
        return 1
    try:
        input_kwargs = json.loads(args.input)
    except json.JSONDecodeError as exc:
        print(f"error: --input is not valid JSON: {exc}", file=sys.stderr)
        return 1
    if not isinstance(input_kwargs, dict):
        print("error: --input must be a JSON object of keyword arguments", file=sys.stderr)
        return 1
    # class problems are auto-detected by an "operations" key:
    # {"operations": [...], "arguments": [[...], ...]}
    kind = "class" if "operations" in input_kwargs else "function"
    payload = run_once(
        code, args.entry, input_kwargs,
        time_seconds=args.time, executor=args.executor, kind=kind,
    )
    if payload.get("ok"):
        if payload.get("result_repr") is not None:
            print(json.dumps({"result_repr": payload["result_repr"]}))
        else:
            print(json.dumps(payload.get("result")))
        return 0
    detail = payload.get("fatal") or payload.get("error") or payload.get("status")
    print(f"error: {detail}", file=sys.stderr)
    if payload.get("traceback"):
        print(payload["traceback"], file=sys.stderr)
    elif payload.get("fatal_traceback"):
        print(payload["fatal_traceback"], file=sys.stderr)
    return 1


def cmd_submissions(args: argparse.Namespace) -> int:
    store = Store(_resolve_data_dir(args))
    if store.get_problem(args.id) is None:
        print(f"error: no problem with id '{args.id}'", file=sys.stderr)
        return 1
    subs = store.list_submissions(args.id)
    if args.json:
        print(json.dumps([s.model_dump(mode="json") for s in subs], indent=2))
        return 0
    if not subs:
        print("no submissions yet (Submits in the web app are recorded here)")
        return 0
    headers = ("#", "DATE (UTC)", "STATUS", "RESULT", "TIME")
    table = [
        (f"#{s.number}", s.created_at[:16].replace("T", " "), s.status,
         f"{s.passed}/{s.total}", f"{s.total_ms:.0f} ms")
        for s in subs
    ]
    widths = [
        max(len(headers[i]), *(len(row[i]) for row in table))
        for i in range(len(headers))
    ]
    print("  ".join(h.ljust(widths[i]) for i, h in enumerate(headers)).rstrip())
    for row in table:
        print("  ".join(cell.ljust(widths[i]) for i, cell in enumerate(row)).rstrip())
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    store = Store(_resolve_data_dir(args))
    rows = _filter_problems(store, args)
    pack: dict[str, Any] = {
        "kind": "leetcode-local-pack",
        "version": 1,
        "problems": [p.model_dump(mode="json") for p, _ in rows],
    }
    if args.include_solutions:
        solutions = {
            p.id: code for p, _ in rows if (code := store.get_solution(p.id))
        }
        if solutions:
            pack["solutions"] = solutions
    text = json.dumps(pack, indent=2, ensure_ascii=False) + "\n"
    if args.out:
        Path(args.out).write_text(text, "utf-8")
        print(f"exported {len(rows)} problem(s) to {args.out}")
    else:
        sys.stdout.write(text)
    return 0


# --------------------------------------------------------------------- parser


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--data-dir", default=None,
        help="data directory (env LC_DATA_DIR, default ./data)",
    )

    parser = argparse.ArgumentParser(
        prog="lc",
        description="leetcode-local: a local, offline LeetCode clone for Python 3",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("serve", parents=[common], help="start the web app")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8765)
    p.set_defaults(func=cmd_serve)

    p = sub.add_parser("schema", help="print the problem JSON schema + a sample")
    p.set_defaults(func=cmd_schema)

    p = sub.add_parser("new", help="scaffold a new problem JSON file")
    p.add_argument("id", help="kebab-case problem id, e.g. two-sum")
    p.add_argument("--title")
    p.add_argument("--difficulty", choices=("easy", "medium", "hard"), default="medium")
    p.add_argument("--kind", choices=("function", "class"), default="function",
                   help="'class' scaffolds a stateful design problem")
    p.add_argument("--class-name", help="class name for --kind class (default Solution)")
    p.add_argument("--output", help="output path (default <id>.json)")
    p.add_argument("--force", action="store_true", help="overwrite existing file")
    p.set_defaults(func=cmd_new)

    p = sub.add_parser("validate", parents=[common],
                       help="validate problem file(s); errors include JSON paths")
    p.add_argument("files", nargs="+")
    p.add_argument("--no-reference-check", action="store_true",
                   help="skip running the reference solution against tests")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.set_defaults(func=cmd_validate)

    p = sub.add_parser("import", parents=[common],
                       help="import problem file(s) or pack(s) into the library")
    p.add_argument("files", nargs="+")
    p.add_argument("--force", action="store_true",
                   help="overwrite problems with existing ids")
    p.set_defaults(func=cmd_import)

    p = sub.add_parser("list", parents=[common], help="list problems")
    p.add_argument("--difficulty", choices=("easy", "medium", "hard"))
    p.add_argument("--tag")
    p.add_argument("--status", choices=("solved", "unsolved", "attempted"))
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("show", parents=[common], help="show a problem")
    p.add_argument("id")
    p.add_argument("--json", action="store_true")
    p.add_argument("--spoilers", action="store_true",
                   help="reveal hints/editorial/reference solution")
    p.set_defaults(func=cmd_show)

    p = sub.add_parser("solve", parents=[common],
                       help="run tests headlessly (does not record progress)")
    p.add_argument("id")
    p.add_argument("--code", help="solution file (default: saved solution)")
    p.add_argument("--executor", choices=("subprocess", "docker"), default=None,
                   help="execution backend (env LC_EXECUTOR)")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_solve)

    p = sub.add_parser("expect",
                       help="run the entry point on one input; print result JSON "
                            "(for deriving expected test outputs)")
    p.add_argument("--solution", required=True, help="solution file")
    p.add_argument("--entry", required=True, help="function name")
    p.add_argument("--input", required=True, help="JSON object of keyword arguments")
    p.add_argument("--time", type=float, default=5.0, help="timeout seconds (default 5)")
    p.add_argument("--executor", choices=("subprocess", "docker"), default=None)
    p.set_defaults(func=cmd_expect)

    p = sub.add_parser("submissions", parents=[common],
                       help="show a problem's submission history (newest first)")
    p.add_argument("id")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_submissions)

    p = sub.add_parser("export", parents=[common], help="export problems as a pack")
    p.add_argument("--out", help="output file (default stdout)")
    p.add_argument("--include-solutions", action="store_true")
    p.add_argument("--difficulty", choices=("easy", "medium", "hard"))
    p.add_argument("--tag")
    p.set_defaults(func=cmd_export)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())