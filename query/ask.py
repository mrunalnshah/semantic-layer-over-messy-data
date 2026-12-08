"""ask(question) -> Answer: the one entry point for query time.

The chat UI and the benchmark call only this, so any step below can be rewritten without
touching them. The steps run in the diagram's order:

    router ─┬─ "sql":          context (the architecture's) -> LLM -> SQL compiler
            │                  -> SQL checker -> executor -> answer composer
            │                  repair (if the architecture switches it on): when the SQL
            │                  is unusable, the LLM sees the error and tries again
            └─ "out_of_scope": LLM writes a short "that's out of scope" reply

Which architecture answers (what the LLM is told, which tables it queries, its prompt) is
the `architecture` argument, else $ARCHITECTURE, else architecture.DEFAULT. Which data it
runs on is `dataset`, else $CFPB_DATASET, else "full". The benchmark skips the router:
its questions are all about the data, so a router mistake must not change a score.

Try it from the project root:
    uv run python -m query.ask "How many complaints are there?"
    uv run python -m query.ask "Hi"
    uv run python -m query.ask --architecture s0_raw_schema --dataset sample "How many complaints are there?"
"""

import time

import duckdb

import architecture
from architecture import Architecture
from pipeline import datasets
from query import answer_composer, llm, router, sql_checker, sql_compiler
from query.answer_composer import Answer, Trace
from query.executor import QueryTimeout

# Most rows ask() fetches for the chat. The benchmark passes its own limit.
ANSWER_MAX_ROWS = 10_000


def ask(
    question: str,
    architecture_name: str | Architecture | None = None,
    dataset: str | None = None,
    *,
    model: str | None = None,
    use_router: bool = True,
    max_rows: int | None = ANSWER_MAX_ROWS,
    timeout_s: float | None = None,
) -> Answer:
    """Answers `question` with one architecture on one dataset.

    Unusable SQL (none in the reply, doesn't parse, isn't a read query, names a missing
    table or column, fails or times out in DuckDB) comes back as an Answer with `error`
    and `error_type` set: for an LLM system that's a normal outcome, and the benchmark
    counts it as wrong. Infrastructure failures (Ollama down, database not built, an
    unknown architecture) raise, because nothing works until they're fixed and a low
    score shouldn't hide them.
    """
    arch = (architecture_name if isinstance(architecture_name, Architecture)
            else architecture.load(architecture_name) if architecture_name else architecture.current())
    db = arch.database(datasets.get(dataset))
    if use_router and router.route(question, model) == router.OUT_OF_SCOPE:
        answer = answer_composer.out_of_scope(llm.decline(question, model))
        answer.architecture = arch.name
        return answer

    if arch.pipeline.plan:
        from query import plan  # plan imports this module
        answer = plan.answer(question, arch, db, model=model, max_rows=max_rows, timeout_s=timeout_s)
        answer.architecture = arch.name
        return answer
    return answer_by_sql(question, arch, db, model=model, max_rows=max_rows, timeout_s=timeout_s)


def answer_by_sql(question: str, arch: Architecture, db, *, model: str | None = None,
                  max_rows: int | None = ANSWER_MAX_ROWS, timeout_s: float | None = None, note: str = "") -> Answer:
    """The plain path: the architecture's context, the LLM's SQL, and repair if it is on.
    `note` goes at the end of the context, e.g. why a first answer looked wrong (checks)."""
    context = arch.build_context(question, db)  # raises if the database isn't built
    if note:
        context += f"\n\n{note}"
    reply = llm.generate(question, context, template=arch.prompt_template, model=model)
    trace = Trace(model=reply.model, prompt=reply.prompt)
    tries_left = arch.pipeline.repair
    while True:
        trace.reply = reply.text
        trace.prompt_tokens += reply.prompt_tokens
        trace.reply_tokens += reply.reply_tokens
        trace.llm_seconds += reply.seconds
        sql, result, failure = _run_reply(reply.text, db, max_rows, timeout_s, trace)
        if failure is None or tries_left == 0:
            break
        trace.attempts.append({"reply": reply.text, "sql": sql, "error_type": failure.kind, "error": str(failure)})
        reply = llm.repair(reply, str(failure))
        tries_left -= 1
    if failure is not None:
        return Answer(text=f"Couldn't answer: {failure}", sql=sql, error=f"{failure.cause}: {failure}",
                      error_type=failure.kind, architecture=arch.name, trace=trace)
    columns, rows = result
    answer = answer_composer.compose(question, sql, columns, rows, db, arch.assumptions(sql), max_rows=max_rows)
    answer.architecture, answer.trace = arch.name, trace
    return answer


class _Unusable(Exception):
    """Why a reply's SQL couldn't be used: `kind` is its failure type, `cause` the name of
    the original error (SQLRejected, QueryTimeout or DuckDB's), and str() its message."""

    def __init__(self, kind: str, error: Exception):
        super().__init__(str(error))
        self.kind, self.cause = kind, type(error).__name__


def _run_reply(reply: str, db, max_rows: int | None, timeout_s: float | None, trace: Trace):
    """Pulls the SQL out of `reply`, checks it and runs it.

    Returns (sql, (columns, rows), None) when it runs, else (sql, None, _Unusable): SQL
    that can't be used is an outcome to report or repair, not a crash. Adds the time
    spent to trace.sql_seconds.
    """
    sql = sql_compiler.compile_sql(reply)
    started = time.perf_counter()
    try:
        if not sql:
            raise sql_checker.SQLRejected("no_sql", "the reply contains no SQL")
        sql = sql_checker.check_sql(sql, db)
        return sql, db.run(sql, max_rows=max_rows, timeout_s=timeout_s), None
    except (sql_checker.SQLRejected, QueryTimeout, duckdb.Error) as error:
        kind = (error.kind if isinstance(error, sql_checker.SQLRejected)
                else "timeout" if isinstance(error, QueryTimeout) else "execution_error")
        return sql, None, _Unusable(kind, error)
    finally:
        trace.sql_seconds += time.perf_counter() - started


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Ask one question.")
    parser.add_argument("question", nargs="*")
    parser.add_argument("--architecture", "-a", choices=architecture.names(), help="default: $ARCHITECTURE or " + architecture.DEFAULT)
    parser.add_argument("--dataset", choices=list(datasets.DATASETS), help="default: $CFPB_DATASET or full")
    parser.add_argument("--model", help=f"Ollama model (default: {llm.MODEL})")
    args = parser.parse_args()
    result = ask(" ".join(args.question) or "How many complaints are there?", args.architecture, args.dataset, model=args.model)
    print(f"Architecture: {result.architecture}   Route: {result.route}")
    print(f"SQL:    {result.sql or '(none)'}\nAnswer: {result.text}")
    for assumption in result.assumptions:
        print(f"  - {assumption}")
