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
             -> with checks on: each part's result is checked (the architecture's
                check_part). A suspicious one goes to the model once more, with the
                warning; still suspicious, the first result stays, with a caveat
             -> with verify on: the model is asked once whether the SQL and result answer
                the whole question; a "no" gets one more try, else a caveat
             -> with rag on: a part may be answered from the complaint profiles in the
                RAG index instead (query/rag.py): every part with rag: always, the parts
                the part router picks with rag: routed (query/part_router.py)
             -> code builds the answer: one result per part, the reasons, the
                architecture's notes (such as a name it matched), and the vague words
                the plan had to guess, labeled as guesses

This module owns the order of work and the answer; the architecture's context.py owns
what is planned and how a part's SQL is written:
    plan_parts(question, db, model) -> (Plan, llm.Reply)
    part_sql(part, earlier) -> str | None    (earlier: the answers of the parts before it)
    check_part(part, answer, source, db) -> list[Warning]   (only with checks on)
"""

import json
import time
from dataclasses import asdict, dataclass, field

import duckdb

from query import answer_composer, llm, sql_checker
from query.answer_composer import Answer, Trace
from query.executor import QueryTimeout


@dataclass
class Part:
    ask: str                       # the part as a question of its own
    spec: dict = field(default_factory=dict)  # what the architecture's planner read from it
    out_of_scope: str = ""         # why the data can't answer it ("" = it can)


@dataclass
class Warning:
    """Why a part's result looks wrong. A tie only gets a caveat; anything else is retried."""
    kind: str   # "no_rows", "size", "tie", "condition_left_out"
    text: str   # for the model's retry and the answer's caveat


@dataclass
class Plan:
    parts: list[Part]
    guesses: list[dict] = field(default_factory=list)  # vague words with no approved meaning: {"word", "guess"}
    notes: list[str] = field(default_factory=list)      # what else the answer should say it assumed, e.g. a matched name


def answer(question: str, arch, db, *, model: str | None, max_rows: int | None, timeout_s: float | None) -> Answer:
    """Answers `question` part by part, as its plan says."""
    plan, reply = arch.module.plan_parts(question, db, model)
    trace = Trace(model=reply.model, prompt=reply.prompt, reply=reply.text, prompt_tokens=reply.prompt_tokens,
                  reply_tokens=reply.reply_tokens, llm_seconds=reply.seconds,
                  plan={"parts": [asdict(p) for p in plan.parts], "guesses": plan.guesses,
                        **({"notes": plan.notes} if plan.notes else {})})
    answers: list[Answer] = []
    routes = _routes(question, plan, arch, model, trace)
    for part, route in zip(plan.parts, routes):
        if route == "rag":
            from query import rag
            part_answer, entry = rag.answer_part(part.ask, part.spec, arch, db, model, trace)
            if not part_answer.error_type:
                trace.parts.append(entry)
                answers.append(part_answer)
                continue
            if part.out_of_scope or arch.pipeline.rag == "always":
                trace.parts.append(entry)
                answers.append(_out_of_scope(part) if part.out_of_scope else part_answer)
                continue
            # routed, in scope, and the profiles don't answer it: the SQL path below, as before
            rag_tried = {k: v for k, v in entry.items() if k != "prompt"}
        else:
            rag_tried = None
        if part.out_of_scope:
            answers.append(_out_of_scope(part))
            trace.parts.append({"ask": part.ask, "source": "out_of_scope", "reason": part.out_of_scope})
            continue
        sql = arch.module.part_sql(part, answers)
        part_answer, entry = None, None
        if sql:
            part_answer, failure = _run_code_sql(part.ask, sql, db, arch, max_rows, timeout_s, trace)
            if part_answer is not None:
                entry = {"ask": part.ask, "source": "code", "sql": sql}
        else:
            failure = None
        if part_answer is None:
            part_answer = _by_model(part.ask, arch, db, model, max_rows, timeout_s, trace)
            sub = part_answer.trace
            entry = {"ask": part.ask, "source": "llm", "sql": part_answer.sql, "prompt": sub.prompt,
                     "reply": sub.reply, "error_type": part_answer.error_type,
                     **({"code_sql": sql, "code_error": failure} if failure else {})}
        if arch.pipeline.checks:
            part_answer = _check(part, part_answer, entry, answers, arch, db, model, max_rows, timeout_s, trace)
        if arch.pipeline.verify:
            part_answer = _verify(part, part_answer, entry, arch, db, model, max_rows, timeout_s, trace)
        if rag_tried:
            entry["rag_tried"] = rag_tried
        trace.parts.append(entry)
        answers.append(part_answer)
    return _combine(question, plan, answers, trace)


def _routes(question: str, plan: Plan, arch, model, trace: Trace) -> list[str]:
    """Each part's path: "sql" (and out-of-scope parts their reason) unless the RAG step is on.
    rag: always sends every part to RAG; rag: routed asks the part router (query/part_router.py)."""
    mode = arch.pipeline.rag
    if mode == "always":
        routes = ["rag"] * len(plan.parts)
    elif mode == "routed":
        from query import part_router
        routes, reply = part_router.route_parts(question, plan.parts, model)
        if reply is not None:
            trace.prompt_tokens += reply.prompt_tokens
            trace.reply_tokens += reply.reply_tokens
            trace.llm_seconds += reply.seconds
            trace.plan["router_reply"] = reply.text
    else:
        return ["none" if p.out_of_scope else "sql" for p in plan.parts]
    trace.plan["routes"] = routes
    return routes


def _out_of_scope(part) -> Answer:
    return Answer(text=f"Can't answer from this data: {part.out_of_scope}", route="out_of_scope")


def _by_model(ask: str, arch, db, model, max_rows, timeout_s, trace: Trace, note: str = "") -> Answer:
    """The plain path for one part, its cost added to the whole answer's."""
    from query.ask import answer_by_sql  # ask imports this module

    part_answer = answer_by_sql(ask, arch, db, model=model, max_rows=max_rows, timeout_s=timeout_s, note=note)
    sub = part_answer.trace
    trace.prompt_tokens += sub.prompt_tokens
    trace.reply_tokens += sub.reply_tokens
    trace.llm_seconds += sub.llm_seconds
    trace.sql_seconds += sub.sql_seconds
    trace.attempts += sub.attempts
    return part_answer


RETRY_NOTE = ("-- A first answer to this question looked wrong: {warnings} "
              "Write SQL that answers the whole question, with every condition it states.")


def _check(part, first: Answer, entry: dict, earlier: list, arch, db, model, max_rows, timeout_s, trace: Trace) -> Answer:
    """Checks a part's result: a suspicious one is tried once more by the model, with the
    warning. The retry is kept if it passes; else the first result stays, with a caveat."""
    if first.error_type:
        return first
    warnings = arch.module.check_part(part, first, entry["source"], db)
    entry["checks"] = [w.text for w in warnings]
    to_retry = [w for w in warnings if w.kind != "tie"]
    if to_retry:
        note = RETRY_NOTE.format(warnings=" ".join(w.text for w in to_retry))
        retry = _by_model(part.ask, arch, db, model, max_rows, timeout_s, trace, note=note)
        still = [] if retry.error_type else [w for w in arch.module.check_part(part, retry, "llm", db) if w.kind != "tie"]
        entry["retry"] = {"sql": retry.sql, "prompt": retry.trace.prompt, "reply": retry.trace.reply,
                          "error_type": retry.error_type, "checks": [w.text for w in still]}
        if not retry.error_type and not still:
            entry["kept"] = "retry"
            return retry
        entry["kept"] = "first"
    caveats = [f"Check: {w.text}" for w in warnings]
    if caveats:
        first.text = " ".join([first.text, *caveats])
        first.assumptions = [*first.assumptions, *caveats]
    return first


VERIFY_PROMPT = """You check an answer from a database against the question that was asked.

Question: {question}

SQL that was run:
{sql}

Its result ({n} row(s); columns: {columns}):
{rows}

Does this SQL and result answer the WHOLE question: every condition it states (product, \
company, place, time, kind of response), the thing it asks for (a count, a share, a list, \
a ranking), and the grouping or the number of rows it asks for? Say matches=false only if \
you can name something specific the SQL leaves out or gets wrong. If unsure, say true. \
Reply as JSON: {{"matches": true or false, "problem": "what is missing or wrong, or empty"}}"""
VERIFY_FORMAT = {"type": "object", "required": ["matches", "problem"], "additionalProperties": False,
                 "properties": {"matches": {"type": "boolean"}, "problem": {"type": "string"}}}
VERIFY_ROWS = 8  # rows of the result shown to the model

VERIFY_NOTE = ("-- A first answer to this question was checked and judged not to match it: {problem} "
               "Write SQL that answers the whole question, with every condition it states.")


def _verify(part, current: Answer, entry: dict, arch, db, model, max_rows, timeout_s, trace: Trace) -> Answer:
    """Asks the model once whether the part's SQL and result answer its question. On "no",
    the model gets one more try with its reason. The retry is kept if it runs and passes
    the architecture's checks (when on); otherwise the current result stays, with a caveat."""
    if current.error_type or current.route == "out_of_scope" or not current.sql:
        return current
    shown = "\n".join(str(tuple(r)) for r in current.rows[:VERIFY_ROWS]) or "(no rows)"
    prompt = VERIFY_PROMPT.format(question=part.ask, sql=current.sql, n=len(current.rows),
                                  columns=", ".join(current.columns), rows=shown)
    reply = llm.structured(prompt, VERIFY_FORMAT, model)
    trace.prompt_tokens += reply.prompt_tokens
    trace.reply_tokens += reply.reply_tokens
    trace.llm_seconds += reply.seconds
    try:
        verdict = json.loads(reply.text)
        matches, problem = bool(verdict.get("matches", True)), str(verdict.get("problem", "")).strip()
    except (ValueError, AttributeError):
        matches, problem = True, ""  # an unreadable verdict is not a reason to change the answer
    entry["verify"] = {"matches": matches, "problem": problem}
    if matches or not problem:
        return current
    retry = _by_model(part.ask, arch, db, model, max_rows, timeout_s, trace, note=VERIFY_NOTE.format(problem=problem))
    still = []
    if not retry.error_type and arch.pipeline.checks:
        still = [w for w in arch.module.check_part(part, retry, "llm", db) if w.kind != "tie"]
    entry["verify"]["retry"] = {"sql": retry.sql, "prompt": retry.trace.prompt, "reply": retry.trace.reply,
                                "error_type": retry.error_type, "checks": [w.text for w in still]}
    if not retry.error_type and not still:
        entry["verify"]["kept"] = "retry"
        entry["sql"] = retry.sql
        return retry
    entry["verify"]["kept"] = "first"
    caveat = f"Check: the model judged this may not match the question: {problem}"
    current.text = f"{current.text} {caveat}"
    current.assumptions = [*current.assumptions, caveat]
    return current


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
