"""Freezes the benchmark's answers: runs every gold SQL (each part's, for a question with
several parts) once on a dataset's raw table and its loaded definitions, and stores the
results in eval/answers/<dataset>.json (commit that file).

Run from the project root, after the dataset is loaded (python -m pipeline):
    uv run python eval/freeze.py --dataset full
    uv run python eval/freeze.py --dataset sample
    uv run python eval/freeze.py --dataset full --force   # the data or the definitions changed on purpose

Safe to rerun: answers for unchanged gold SQL on unchanged data and definitions must come
out identical, and if one doesn't (a nondeterministic gold SQL, e.g. a LIMIT without a
full ORDER BY), freezing stops and names it. Refuses to replace answers frozen on
different data or definitions unless --force, because that silently changes the truth
every earlier run was scored against.
"""

import argparse
import json
import sys

import benchmark
from score import compare, to_json_value

from pipeline import build, datasets, definitions

LARGE_RESULT_ROWS = 200  # a gold result this big is probably a question that's too broad


def main() -> int:
    parser = argparse.ArgumentParser(description="Freeze the gold SQL results for a dataset.")
    parser.add_argument("--dataset", choices=list(datasets.DATASETS), help="default: $CFPB_DATASET or full")
    parser.add_argument("--force", action="store_true", help="replace answers frozen on different data or definitions")
    args = parser.parse_args()
    dataset = datasets.get(args.dataset)
    fingerprint = build.dataset_fingerprint(dataset)
    if fingerprint is None:
        print(f"Dataset '{dataset.name}' isn't loaded. Run: uv run python -m pipeline --dataset {dataset.name}")
        return 1
    loaded_definitions = definitions.loaded_fingerprint(dataset)
    if loaded_definitions != definitions.fingerprint():
        print(f"The definitions loaded into {dataset.db_path.name} ({loaded_definitions or 'none'}) aren't the ones in "
              f"definitions/ ({definitions.fingerprint()}). Load them: uv run python -m pipeline --dataset {dataset.name}")
        return 1
    cases = benchmark.load_cases()
    previous = _previous(dataset)
    changed = []
    if previous and previous["dataset_fingerprint"] != fingerprint:
        changed.append(f"data {previous['dataset_fingerprint']} (now {fingerprint})")
    if previous and previous.get("definitions_fingerprint") != loaded_definitions:
        changed.append(f"definitions {previous.get('definitions_fingerprint') or 'none'} (now {loaded_definitions})")
    if changed and not args.force:
        print(f"{benchmark.answers_path(dataset).name} was frozen on {' and '.join(changed)}. "
              "Pass --force to refreeze, on purpose and for everyone.")
        return 1
    same_truth = previous is not None and not changed
    db = benchmark.raw_database(dataset)
    answers, problems = {}, []
    for part in benchmark.all_parts(cases):
        try:
            columns, rows = db.run(part.gold_sql)
        except Exception as error:  # a gold SQL that fails is a broken case
            problems.append(f"{part.key}: gold SQL fails: {error}")
            continue
        answer = benchmark.Answer(columns, [[to_json_value(v) for v in row] for row in rows], part.gold_sha, part.ordered)
        old = previous["answers"].get(part.key) if same_truth else None
        if old and old["gold_sha"] == part.gold_sha and not compare(old["columns"], old["rows"], columns, rows, part.ordered).passed:
            problems.append(f"{part.key}: same gold SQL on the same data gave a different result (nondeterministic?)")
        if len(rows) > LARGE_RESULT_ROWS:
            print(f"  note: {part.key} returns {len(rows)} rows")
        answers[part.key] = answer
    if problems:
        print("Not frozen:\n  " + "\n  ".join(problems))
        return 1
    path = benchmark.save_answers(dataset, fingerprint, loaded_definitions, answers)
    print(f"Froze {len(answers)} answers for {len(cases)} questions on dataset '{dataset.name}' "
          f"(data {fingerprint}, definitions {loaded_definitions}) in {path}")
    return 0


def _previous(dataset) -> dict | None:
    path = benchmark.answers_path(dataset)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


if __name__ == "__main__":
    sys.exit(main())
