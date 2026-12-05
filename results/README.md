# Results

Benchmark results, committed so that every tweak's effect stays on record. How the benchmark works: [eval/README.md](../eval/README.md).

| Path | What it is |
|---|---|
| [REPORT.md](REPORT.md) | the report: leaderboards, accuracy by category, failures, every question, tweaks over time, run history. `eval/run.py` regenerates it after every run; don't edit it by hand |
| [runs/](runs/) | one JSON file per architecture per run, named `<UTC start>_<dataset>_<model>__<architecture>.json`. Each holds everything needed to rebuild the report or audit an answer: settings, code versions and fingerprints, the prompt template and contexts, and per question the SQL, the LLM's reply, the verdict, tokens and timings |

- **Commit a run file together with the change it measures**, and give the run a `--note` saying what changed.
- CI runs are never committed: CI uploads its own run and report as a build artifact.
- Delete a run file only if the run itself was broken (for example, Ollama crashed midway). Then rebuild the report: `uv run python eval/report.py`.
- To see the exact prompt, reply and SQL behind one answer: `uv run python eval/report.py --show results/runs/<file>.json q001`.
