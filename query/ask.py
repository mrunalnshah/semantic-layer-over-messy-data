"""ask(question) -> Answer: the one entry point for query time.

The chat UI, pytest and promptfoo call only this, so any step below can be rewritten
without touching them. The steps run in the diagram's order.

Try it from the project root:
    uv run python -m query.ask "How many complaints are there?"
"""

import sys

from query import answer_composer, context_builder, executor, llm, router, sql_checker, sql_compiler
from query.answer_composer import Answer


def ask(question: str) -> Answer:
    """Answers `question`.

    Unusable SQL (doesn't parse, isn't a read query, fails in DuckDB) comes back as an
    Answer with `error` set: for an LLM system that's a normal outcome, and the evals
    count it as wrong. Infrastructure failures (Ollama down, no database) raise, because
    nothing works until they're fixed and a low score shouldn't hide them.
    """
    route = router.route(question)
    context = context_builder.build_context(question, route)
    reply = llm.generate(question, context)
    sql = sql_compiler.compile_sql(reply)
    try:
        sql = sql_checker.check_sql(sql)
        columns, rows = executor.run(sql)
    except Exception as error:
        return Answer(
            text=f"Couldn't answer: {error}",
            sql=sql,
            error=f"{type(error).__name__}: {error}",
        )
    return answer_composer.compose(question, sql, columns, rows)


if __name__ == "__main__":
    answer = ask(" ".join(sys.argv[1:]) or "How many complaints are there?")
    print(f"SQL:    {answer.sql or '(none)'}\nAnswer: {answer.text}")