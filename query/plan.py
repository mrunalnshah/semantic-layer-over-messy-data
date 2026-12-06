"""The plan step (pipeline: plan: true): plan the question, answer each part, then code
builds the answer.

    question -> the architecture's plan_parts(): one LLM call splits it into standalone
                parts, in order, each in scope or not (with a one-line reason)
             -> each part, in order:
                  out of scope        -> its reason, no SQL
                  part_sql() gives SQL -> code wrote it: check and run it
                  else, or it fails   -> the plain path for the part's own question
                                         (context, LLM SQL, repair if on)
                  a part that needs an earlier part's answer gets it through part_sql()
             -> code builds the answer: one result per part, the reasons, the
                architecture's notes (such as a name it matched), and the vague words
                the plan had to guess, labeled as guesses

This module owns the order of work and the answer; the architecture's context.py owns
what is planned and how a part's SQL is written:
    plan_parts(question, db, model) -> (Plan, llm.Reply)
    part_sql(part, earlier) -> str | None    (earlier: the answers of the parts before it)
"""

import json
import time
from dataclasses import asdict, dataclass, field

import duckdb

from query import answer_composer, sql_checker
from query.answer_composer import Answer, Trace
from query.executor import QueryTimeout


@dataclass
class Part:
    ask: str                       # the part as a question of its own
    spec: dict = field(default_factory=dict)  # what the architecture's planner read from it
    out_of_scope: str = ""         # why the data can't answer it ("" = it can)


@dataclass
class Plan:
    parts: list[Part]
    guesses: list[dict] = field(default_factory=list)  # vague words with no approved meaning: {"word", "guess"}
    notes: list[str] = field(default_factory=list)      # what else the answer should say it assumed, e.g. a matched name


def answer(question: str, arch, db, *, model: str | None, max_rows: int | None, timeout_s: float | None) -> Answer:
    """Answers `question` part by part, as its plan says."""
    from query.ask import answer_by_sql  # ask imports this module

    plan, reply = arch.module.plan_parts(question, db, model)
    trace = Trace(model=reply.model, prompt=reply.prompt, reply=reply.text, prompt_tokens=reply.prompt_tokens,
                  reply_tokens=reply.reply_tokens, llm_seconds=reply.seconds,
                  plan={"parts": [asdict(p) for p in plan.parts], "guesses": plan.guesses,
                        **({"notes": plan.notes} if plan.notes else {})})
    answers: list[Answer] = []
    for part in plan.parts:
        if part.out_of_scope:
            answers.append(Answer(text=f"Can't answer from this data: {part.out_of_scope}", route="out_of_scope"))
            trace.parts.append({"ask": part.ask, "source": "out_of_scope", "reason": part.out_of_scope})
            continue
        sql = arch.module.part_sql(part, answers)
        if sql:
            part_answer, failure = _run_code_sql(part.ask, sql, db, arch, max_rows, timeout_s, trace)
            if part_answer is not None:
                answers.append(part_answer)
                trace.parts.append({"ask": part.ask, "source": "code", "sql": sql})
                continue
        else:
            failure = None
        part_answer = answer_by_sql(part.ask, arch, db, model=model, max_rows=max_rows, timeout_s=timeout_s)
        sub = part_answer.trace
        trace.prompt_tokens += sub.prompt_tokens
        trace.reply_tokens += sub.reply_tokens
        trace.llm_seconds += sub.llm_seconds
        trace.sql_seconds += sub.sql_seconds
        trace.attempts += sub.attempts
        trace.parts.append({"ask": part.ask, "source": "llm", "sql": part_answer.sql, "prompt": sub.prompt,
                            "reply": sub.reply, "error_type": part_answer.error_type,
                            **({"code_sql": sql, "code_error": failure} if failure else {})})
        answers.append(part_answer)
    return _combine(question, plan, answers, trace)


def _run_code_sql(ask: str, sql: str, db, arch, max_rows, timeout_s, trace: Trace):
    """Checks and runs SQL that code wrote. (Answer, None), or (None, why it failed)."""
    started = time.perf_counter()
    try:
        sql = sql_checker.check_sql(sql, db)
        columns, rows = db.run(sql, max_rows=max_rows, timeout_s=timeout_s)
    except (sql_checker.SQLRejected, QueryTimeout, duckdb.Error) as error:
        return None, f"{type(error).__name__}: {error}"
    finally:
        trace.sql_seconds += time.perf_counter() - started
    return answer_composer.compose(ask, sql, columns, rows, db, arch.assumptions(sql), max_rows=max_rows), None


def _combine(question: str, plan: Plan, answers: list[Answer], trace: Trace) -> Answer:
    """One answer from the parts': the first part with a result leads, every part's
    result rides along in `parts`, and the text lists them all."""
    lines = []
    for n, (part, part_answer) in enumerate(zip(plan.parts, answers), 1):
        lines.append(f"{n}. {part.ask} {part_answer.text}" if len(answers) > 1 else part_answer.text)
    lines += plan.notes
    for guess in plan.guesses:
        lines.append(f'Guessed, not an approved meaning: "{guess.get("word", "")}" taken as {guess.get("guess", "")}.')
    ran = [a for a in answers if not a.error_type and a.route != "out_of_scope"]
    lead = ran[0] if ran else next((a for a in answers if a.error_type), None)
    combined = Answer(
        text="\n".join(lines),
        sql="\n\n".join(f"-- part {n}\n{a.sql}" for n, a in enumerate(answers, 1) if a.sql),
        columns=lead.columns if lead else [], rows=lead.rows if lead else [],
        assumptions=[x for a in answers for x in a.assumptions],
        error=None if ran or lead is None else lead.error,
        error_type=None if ran else (lead.error_type if lead else "out_of_scope"),
        truncated=bool(lead and lead.truncated), trace=trace, parts=answers)
    trace.reply = trace.reply or json.dumps(trace.plan)
    return combined
