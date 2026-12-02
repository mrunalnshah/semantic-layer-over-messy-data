"""ask(question) -> Answer: the one entry point for query time.

The chat UI, pytest and promptfoo call only this, so any step below can be rewritten
without touching them. The steps run in the diagram's order:

    router ─┬─ "sql":          context builder -> LLM -> SQL compiler -> SQL checker
            │                  -> executor -> answer composer
            └─ "out_of_scope": LLM writes a short "that's out of scope" reply

Which context the LLM gets (raw / clean / semantic) is set by the SETUP environment
variable and handled entirely inside the context builder.

Try it from the project root:
    uv run python -m query.ask "How many complaints are there?"
    uv run python -m query.ask "Hi"
    SETUP=raw uv run python -m query.ask "How many complaints are there?"
"""

import sys

from query import answer_composer, context_builder, executor, llm, router, sql_checker, sql_compiler
from query.answer_composer import Answer

# Most rows ask() fetches. Display only (the chat shows 20); scoring runs the SQL itself.
ANSWER_MAX_ROWS = 10_000


def ask(question: str) -> Answer:
    """Answers `question`.

    Unusable SQL (doesn't parse, isn't a read query, names a missing table or column,
    fails in DuckDB) comes back as an Answer with `error` set: for an LLM system that's a
    normal outcome, and the evals count it as wrong. Infrastructure failures (Ollama
    down, no database) raise, because nothing works until they're fixed and a low score
    shouldn't hide them.
    """
    route = router.route(question)
    if route == router.OUT_OF_SCOPE:
        return answer_composer.out_of_scope(llm.decline(question))

    context = context_builder.build_context(question, route)
    reply = llm.generate(question, context)
    sql = sql_compiler.compile_sql(reply)
    try:
        sql = sql_checker.check_sql(sql)
        columns, rows = executor.run(sql, max_rows=ANSWER_MAX_ROWS)
    except Exception as error:
        return Answer(
            text=f"Couldn't answer: {error}",
            sql=sql,
            error=f"{type(error).__name__}: {error}",
        )
    return answer_composer.compose(question, sql, columns, rows, max_rows=ANSWER_MAX_ROWS)


if __name__ == "__main__":
    answer = ask(" ".join(sys.argv[1:]) or "How many complaints are there?")
    print(f"Setup:  {context_builder.current_setup()}   Route: {answer.route}")
    print(f"SQL:    {answer.sql or '(none)'}\nAnswer: {answer.text}")
    for assumption in answer.assumptions:
        print(f"  - {assumption}")
