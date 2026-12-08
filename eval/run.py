"""Runs the benchmark: every case through ask() for each architecture, scored against the
frozen answers, with everything needed for a report saved in results/runs/.

Run from the project root, after `python -m pipeline` and `eval/freeze.py`:
    uv run python eval/run.py                                  # all architectures, dataset full, llama3.2
    uv run python eval/run.py -a s0_raw_schema        # one architecture (repeatable)
    uv run python eval/run.py --note "s2: glossary reworded"   # say what you changed; the report shows it
    uv run python eval/run.py --model llama3.1:8b              # another Ollama model
    uv run python eval/run.py --dataset sample --limit 10      # quick check (CI does this)

Every run of one architecture writes one JSON file, results/runs/<run id>__<architecture>.json:
its settings (dataset and fingerprint, definitions fingerprint, model, options, code
version, architecture fingerprint and pipeline switches), the context and prompt template
it used, and per question: the verdict, error type, the verdict on each of its parts, its
question set (suite) and the definitions it needs, the SQL, the LLM's raw reply, tokens,
timings, the first rows of the result, and every failed try before the last when the
repair step is on.
The file is rewritten after every question, so an interrupted run keeps what it did
(marked incomplete; reports skip it). Then results/REPORT.md is regenerated.

What is fixed for a fair comparison: the dataset (frozen answers refuse other data), the
model and its options, the router (skipped: every case is a data question), the SQL
checker, the code of every pipeline step (an architecture only switches steps on), the
time limit, and the scoring rule. Each architecture starts with the model freshly loaded,
so Ollama's prompt cache can't carry the previous architecture's prompts into its replies.
"""

import argparse
import dataclasses
import hashlib
import json
import platform
import statistics
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import benchmark
import report
import score

import architecture
from pipeline import build, datasets
from query import llm
from query.ask import ask
from query.sql_compiler import REPLY_FORMAT

ROOT = Path(__file__).resolve().parents[1]
RESULTS_DIR = ROOT / "results"
SCHEMA_VERSION = 3  # 2: architecture.pipeline and .builds_on, results[].attempts, summary.repair
#                     3: dataset.definitions_fingerprint, results[].suite, .needs, .parts, .parts_passed,
#                        summary.by_suite, .by_definitions, .by_parts, .parts, error type missing_parts
DEFAULT_TIMEOUT_S = 120.0  # per query; a few honest queries on 19M rows take seconds, runaway joins take hours
SAMPLE_ROWS_KEPT = 5       # first rows of each actual result stored, to see what a wrong answer looked like
CHARS_PER_TOKEN = 3.5      # rough, for warning when a prompt may not fit the model's context window
WRITE_ATTEMPTS = 10        # tries to replace the run file (about 9 s in all) before giving up
SHARED_CODE = (            # every file on the path from question to verdict that no architecture owns
    "architecture/__init__.py",
    "query/ask.py", "query/llm.py", "query/sql_compiler.py", "query/sql_checker.py",
    "query/executor.py", "query/answer_composer.py", "query/plan.py", "query/rag.py", "query/part_router.py",
    "eval/run.py", "eval/score.py",
)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the benchmark and save the results.")
    parser.add_argument("--dataset", choices=list(datasets.DATASETS), help="default: $CFPB_DATASET or full")
    parser.add_argument("--architecture", "-a", action="append", choices=architecture.names(),
                        help="architecture to run (repeatable; default: all)")
    parser.add_argument("--model", default=llm.MODEL, help=f"Ollama model (default: {llm.MODEL})")
    parser.add_argument("--cases", help="comma-separated case ids to run (default: all)")
    parser.add_argument("--limit", type=int, help="run only the first N cases")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_S, help="seconds per query (default: %(default)s)")
    parser.add_argument("--note", default="", help="what changed in this run, for the report's history")
    parser.add_argument("--results-dir", type=Path, default=RESULTS_DIR, help="where runs/ and REPORT.md go")
    args = parser.parse_args()

    dataset = datasets.get(args.dataset)
    all_cases = benchmark.load_cases()
    try:
        answers = benchmark.load_answers(dataset, all_cases)
    except benchmark.BenchmarkError as error:
        print(error)
        return 1
    cases = _select(all_cases, args.cases, args.limit)
    archs = [architecture.load(name) for name in (args.architecture or architecture.names())]
    for arch in archs:
        if build.ensure_built(arch, dataset):  # current tables, or a fresh build if the dbt project changed
            print(f"Built {arch.table_owner.name}")
        if arch.pipeline.rag != "off":
            from query import rag
            if rag.ensure_index(arch, dataset):  # the complaint profiles, rebuilt if their code or the data changed
                print(f"Built RAG index {rag.collection(arch, dataset.db_path)}")

    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + f"_{dataset.name}_{_slug(args.model)}"
    runs_dir = args.results_dir / "runs"
    runs_dir.mkdir(parents=True, exist_ok=True)
    common = {
        "schema_version": SCHEMA_VERSION,
        "run_id": run_id,
        "note": args.note,
        "dataset": {"name": dataset.name, "fingerprint": answers.dataset_fingerprint,
                    "definitions_fingerprint": answers.definitions_fingerprint, "answers_frozen_at": answers.frozen_at},
        "model": {"name": args.model, "options": llm.OPTIONS, **llm.runtime(args.model)},
        "settings": {
            "router": "bypassed",
            "query_timeout_s": args.timeout,
            "cases_sha": benchmark.cases_sha(all_cases),
            "cases_total": len(all_cases),
            "cases_run": [c.id for c in cases],
            "subset": len(cases) < len(all_cases),
        },
        "code": _code_versions(),
    }
    for arch in archs:
        _run_architecture(arch, dataset, cases, answers, args, common, runs_dir / f"{run_id}__{arch.name}.json")
    path = report.write(args.results_dir)
    print(f"\nReport: {path}")
    return 0


def _run_architecture(arch, dataset, cases, answers, args, common, path: Path) -> None:
    print(f"\n=== {arch.name}: {arch.title} ({len(cases)} cases)", flush=True)
    # A freshly loaded model for every architecture, so the one that ran before can't
    # change this one's replies through Ollama's prompt cache (see llm.fresh_start).
    llm.fresh_start(args.model)
    record = {
        **common,
        "status": "incomplete",
        "started_at": _now(),
        "finished_at": None,
        "architecture": {"name": arch.name, "title": arch.title, "author": arch.author, "summary": arch.summary,
                         "tables": arch.tables, "fingerprint": arch.fingerprint(),
                         "pipeline": dataclasses.asdict(arch.pipeline), "builds_on": arch.builds_on,
                         **({"rag_index": _rag_index(arch, dataset)} if arch.pipeline.rag != "off" else {})},
        "prompt_template": arch.prompt_template or llm.PROMPT,
        "reply_format": REPLY_FORMAT,
        "contexts": {},
        "warnings": [],
        "summary": {},
        "results": [],
    }
    num_ctx = llm.OPTIONS.get("num_ctx", 0)
    for i, case in enumerate(cases, 1):
        expected = [answers.by_part[part.key] for part in case.parts]
        largest = max(len(e.rows) for e in expected)
        started = time.perf_counter()
        answer = ask(case.question, arch, dataset.name, model=args.model, use_router=False,
                     max_rows=max(largest, 1), timeout_s=args.timeout)
        total_s = time.perf_counter() - started
        trace = answer.trace
        context = _context_of(trace.prompt, case.question, record["prompt_template"])
        context_sha = hashlib.sha256(context.encode()).hexdigest()[:12]
        record["contexts"].setdefault(context_sha, context)
        if num_ctx and len(trace.prompt) / CHARS_PER_TOKEN > 0.9 * num_ctx:
            warning = f"{case.id}: prompt ~{len(trace.prompt) / CHARS_PER_TOKEN:,.0f} tokens may not fit num_ctx {num_ctx}"
            if warning not in record["warnings"]:
                record["warnings"].append(warning)
        passed, error_type, detail, parts = verdict(case, expected, answer)
        record["results"].append({
            "id": case.id,
            "question": case.question,
            "categories": list(case.categories),
            "suite": case.suite,
            "needs": list(case.needs),
            "passed": passed,
            "error_type": error_type,
            "detail": detail,
            "parts": parts,
            "parts_passed": sum(p["passed"] for p in parts),
            "sql": answer.sql,
            "reply": trace.reply,
            "context_sha": context_sha,
            "columns": answer.columns,
            "row_count": len(answer.rows) if not answer.error_type else None,
            "rows_head": [[score.to_json_value(v) for v in row] for row in answer.rows[:SAMPLE_ROWS_KEPT]],
            "expected_row_count": largest,  # the largest part's, when there are several
            "prompt_chars": len(trace.prompt),
            "prompt_tokens": trace.prompt_tokens,
            "reply_tokens": trace.reply_tokens,
            "llm_seconds": round(trace.llm_seconds, 3),
            "sql_seconds": round(trace.sql_seconds, 3),
            "total_seconds": round(total_s, 3),
            "attempts": trace.attempts,
            **({"plan": trace.plan, "plan_parts": [_stored(p, record) for p in trace.parts]} if trace.plan else {}),
        })
        repaired = f" after {len(trace.attempts)} repair(s)" if trace.attempts else ""
        of_parts = f" {sum(p['passed'] for p in parts)}/{len(parts)} parts" if case.multi_part else ""
        print(f"  [{i:3d}/{len(cases)}] {case.id} {'PASS' if passed else 'FAIL'}"
              f"{'' if passed else ' ' + error_type:<20} {total_s:5.1f}s{of_parts}{repaired}", flush=True)
        record["summary"] = summarize(record["results"])
        _write(path, record)
    record["status"], record["finished_at"] = "complete", _now()
    _write(path, record)
    s = record["summary"]
    repair = s["repair"]
    repaired = (f", repair: {repair['ran']} of {repair['tried']} unusable SQL fixed to run, {repair['passed']} then passed"
                if repair["tried"] else "")
    suites = "".join(f", {name} {entry['accuracy']:.1%} ({entry['passed']}/{entry['total']})"
                     for name, entry in s["by_suite"].items()) if len(s["by_suite"]) > 1 else ""
    print(f"  accuracy {s['accuracy']:.1%} ({s['passed']}/{s['total']}){suites}, "
          f"parts {s['parts']['passed']}/{s['parts']['total']}, valid SQL {s['valid_sql_rate']:.1%}, "
          f"median {s['median_seconds']:.1f}s/question{repaired} -> {path.name}")


def verdict(case, expected: list, answer) -> tuple[bool, str | None, str | None, list[dict]]:
    """Scores one answer: (passed, error type, detail, one entry per part of the question).

    Unusable SQL fails every part with its error type. Otherwise each part's frozen answer
    is matched against the answer's result (score.compare_parts). The question passes when
    every part is answered, fails as missing_parts when only some are, else as wrong_result.
    """
    results = [a for a in (answer.parts or [answer]) if not a.error_type and a.route != "out_of_scope"]
    complete = [(a.columns, a.rows) for a in results if not a.truncated]  # a cut result can't match
    if answer.error_type:
        matches = [score.Match(False, answer.error_type) for _ in expected]
    elif not complete:  # more rows than any part's frozen answer has
        matches = [score.Match(False, f"row count: expected {len(e.rows)}, got more") for e in expected]
    else:  # with the plan step, each part's result is one more to match against
        matches = score.compare_parts([(e.columns, e.rows, p.ordered) for p, e in zip(case.parts, expected)], complete)
    parts = [{"key": p.key, "ask": p.ask, "passed": m.passed, "detail": m.detail, "expected_row_count": len(e.rows)}
             for p, e, m in zip(case.parts, expected, matches)]
    if answer.error_type:
        return False, answer.error_type, answer.error, parts
    answered = sum(m.passed for m in matches)
    detail = matches[0].detail if len(matches) == 1 else "; ".join(
        f"part {n}: {m.detail}" for n, m in enumerate(matches, 1))
    if answered == len(matches):
        return True, None, detail, parts
    return False, ("missing_parts" if answered else "wrong_result"), detail, parts


def summarize(results: list[dict]) -> dict:
    """The headline numbers of one architecture's run (also recomputed by the report)."""
    total = len(results)
    passed = sum(r["passed"] for r in results)
    executed = [r for r in results if r["error_type"] in (None, "wrong_result", "missing_parts")]
    errors: dict[str, int] = {}
    for r in results:
        if r["error_type"]:
            errors[r["error_type"]] = errors.get(r["error_type"], 0) + 1
    seconds = [r["total_seconds"] for r in results] or [0.0]
    repaired = [r for r in results if r.get("attempts")]
    parts_passed = sum(r.get("parts_passed", int(r["passed"])) for r in results)
    parts_total = sum(len(r.get("parts") or [None]) for r in results)
    return {
        "total": total,
        "passed": passed,
        "accuracy": passed / total if total else 0.0,
        "valid_sql_rate": len(executed) / total if total else 0.0,
        "by_category": _tally(results, lambda r: r["categories"]),
        # The question sets: each suite, questions that need a written-down definition
        # (`needs` in cases.yaml) or not, and questions with one part or several.
        "by_suite": _tally(results, lambda r: [r.get("suite", "messy_data")]),
        "by_definitions": _tally(results, lambda r: ["needs_definitions" if r.get("needs") else "no_definitions"]),
        "by_parts": _tally(results, lambda r: ["several_parts" if len(r.get("parts") or [None]) > 1 else "one_part"]),
        # Every part of every question, each counted on its own.
        "parts": {"passed": parts_passed, "total": parts_total, "accuracy": parts_passed / parts_total if parts_total else 0.0},
        "by_error_type": errors,
        # Questions whose first SQL was unusable and went to the repair step: how many
        # ended with SQL that ran, and how many of those were right.
        "repair": {
            "tried": len(repaired),
            "ran": sum(r["error_type"] in (None, "wrong_result", "missing_parts") for r in repaired),
            "passed": sum(r["passed"] for r in repaired),
        },
        "mean_seconds": statistics.fmean(seconds),
        "median_seconds": statistics.median(seconds),
        "mean_llm_seconds": statistics.fmean([r["llm_seconds"] for r in results] or [0.0]),
        "mean_prompt_chars": statistics.fmean([r["prompt_chars"] for r in results] or [0.0]),
        "mean_prompt_tokens": statistics.fmean([r["prompt_tokens"] for r in results] or [0.0]),
        "mean_reply_tokens": statistics.fmean([r["reply_tokens"] for r in results] or [0.0]),
    }


def _tally(results: list[dict], groups_of) -> dict[str, dict]:
    """{group: {passed, total, accuracy}}, a question counting in every group it is in."""
    tally: dict[str, dict] = {}
    for r in results:
        for group in groups_of(r):
            entry = tally.setdefault(group, {"passed": 0, "total": 0})
            entry["passed"] += r["passed"]
            entry["total"] += 1
    for entry in tally.values():
        entry["accuracy"] = entry["passed"] / entry["total"]
    return dict(sorted(tally.items()))


def _rag_index(arch, dataset) -> dict:
    from query import rag
    return rag.index_info(arch, dataset.db_path)


def _stored(part: dict, record: dict) -> dict:
    """A planned part as the run file keeps it: a prompt becomes its context's sha, with
    the context stored once in record["contexts"]."""
    part = dict(part)
    if "prompt" in part:
        context = _context_of(part.pop("prompt"), part["ask"], record["prompt_template"])
        part["context_sha"] = hashlib.sha256(context.encode()).hexdigest()[:12]
        record["contexts"].setdefault(part["context_sha"], context)
    if isinstance(part.get("retry"), dict) and "prompt" in part["retry"]:  # the checks' retry (s8)
        part["retry"] = _stored({**part["retry"], "ask": part["ask"]}, record)
        del part["retry"]["ask"]
    return part


def _context_of(prompt: str, question: str, template: str) -> str:
    """Recovers the context from the full prompt, so each distinct context is stored once."""
    before, _, after = template.partition("{context}")
    head = before.format(question=question, reply_format=REPLY_FORMAT) if "{" in before else before
    tail = after.format(question=question, reply_format=REPLY_FORMAT)
    if prompt.startswith(head) and prompt.endswith(tail):
        return prompt[len(head):len(prompt) - len(tail)]
    return prompt  # an unusual template: keep the whole prompt


def _select(cases, ids: str | None, limit: int | None):
    if ids:
        wanted = [i.strip() for i in ids.split(",") if i.strip()]
        unknown = set(wanted) - {c.id for c in cases}
        if unknown:
            sys.exit(f"unknown case ids: {', '.join(sorted(unknown))}")
        cases = [c for c in cases if c.id in wanted]
    return cases[:limit] if limit else cases


def _code_versions() -> dict:
    import duckdb
    import sqlglot

    def git(*cmd: str) -> str:
        try:
            return subprocess.run(["git", *cmd], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
        except (OSError, subprocess.CalledProcessError):
            return ""

    return {
        "git_commit": git("rev-parse", "--short", "HEAD"),
        "git_branch": git("rev-parse", "--abbrev-ref", "HEAD"),
        "git_dirty": bool(git("status", "--porcelain")),
        "shared_code": shared_code_fingerprint(),
        "python": platform.python_version(),
        "duckdb": duckdb.__version__,
        "sqlglot": sqlglot.__version__,
    }


def shared_code_fingerprint() -> str:
    """Hash of the code every architecture shares on the way from question to verdict.

    A tweak is usually run before it is committed, so git_commit alone can't say which
    shared code a run used; this can. The report warns when compared runs differ in it.
    """
    digest = hashlib.sha256()
    for name in SHARED_CODE:
        path = ROOT / name
        digest.update(name.encode() + b"\0" + path.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return digest.hexdigest()[:12]


def _slug(text: str) -> str:
    return "".join(ch if ch.isalnum() or ch in ".-" else "-" for ch in text)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _write(path: Path, record: dict) -> None:
    """Replaces the run file in one step, so a reader never sees half a file.

    On Windows the swap is refused while another process (a virus scanner, an indexer, an
    editor watching the folder) has the file open for a moment, so it is retried.
    """
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(record, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    for attempt in range(1, WRITE_ATTEMPTS + 1):
        try:
            tmp.replace(path)
            return
        except PermissionError:
            if attempt == WRITE_ATTEMPTS:
                raise
            time.sleep(0.2 * attempt)


if __name__ == "__main__":
    sys.exit(main())
