# Running the benchmark

The same model does the same tasks in the same product, and only the setup around it changes.

## What you need

Python 3.12 or later with uv, Node 22, Docker for setup D, and a key for one provider with a spending limit set there too.

```
uv sync
cd examples/floor-planner && npm ci && npm run build && cd ../..
cd benchmark/rivals/copilotkit && npm ci && cd ../../..
```

## The steps

Put the key in a `.env` file in the project folder, as in `.env.example`. Git ignores that file. Setting it in the terminal works too.

| Step | Command | Writes |
|---|---|---|
| 1. Setup E learns the product, once | `uv run python -m benchmark.learning --limit 25` | `results/building-claude/knowledge/` |
| 2. Trial: 10 tasks, setups A to E, 3 tries, 150 runs | `uv run python -m benchmark.runs trial --limit 25` | `results/building-claude/runs.jsonl` |
| 3. Report, and an estimate for the rest | `uv run python -m benchmark.report results/building-claude` | `results/building-claude/report.md` |
| 4. All 30 building tasks, 450 runs with the trial included | the command that step 3 prints, with the limit you approve | the same record |
| 5. Setup E without learning | `uv run python -m benchmark.runs building --setups E-learning --limit N` | the same record |
| 6. Final report | `uv run python -m benchmark.report results/building-claude` | `report.md` |

`--model openai`, `--model gemini`, `--model ollama` or `--model provider/model-id` choose another model, and `--effort` how much it thinks. Results are kept apart by model.

## The spending limit

Nothing starts without `--limit` or `HARNESS_SPEND_LIMIT`. It counts everything in the record, learning included. A run starts only when its full allowance of $1 (`--per-run`) still fits under the limit, and before each call the gateway works out the most that call could cost, from a high estimate of its input and the longest answer it allows. A call that is given up on is paid for as if it had been as long as possible. When the limit is near, the runner stops and says so. The same command with a higher limit goes on where it stopped. It also stops when three runs in a row fail because of the provider, for example when a daily allowance is used up.

`--tasks b16,b28` runs only some tasks, which is a cheap way to look at a new model or setup first. Give such runs a `--name` of their own.

## How the numbers come about

- **Scoring is code.** A task is correct when the product's rules pass, every requirement is met, and nothing else changed. `benchmark/scoring/score.mjs` does it, and its tests check every task's correct and wrong answers.
- **All calls go through one gateway** (`benchmark/gateway.py`). It sets the model, the effort and the answer length for every setup, measures tokens in one place, and keeps the key to itself.
- **A run is repeated** only when the provider or this machine failed: no connection, a busy server, a refused key, or Docker not starting. The gateway decides that, in the same way for every setup. A setup that stops by itself has given a wrong answer.
- **Runs with other settings are other runs.** The model, the effort, the limits for one run, the task and the setup's code, prompt and knowledge are part of a run's version. When one of them changes, its runs are done again.
- **When money or time runs out,** the design counts as it stands then. For setup E that is its draft if the draft breaks no rule, because a person would be offered it.
- **Ranges** are 95% and come from drawing whole tasks again, because several tries of one task are alike. When every task went the same way, the range is Wilson's.
- **The final tasks are out of reach.** An audit hook refuses every access to their folder, the product may read only its own program and the designs of the run, and the sandbox has no network and no shared folder. `tests/test_locked.py` tries all of it.

How each setup is configured, and what was done to keep the rivals strong, is in [benchmark/rivals/README.md](../benchmark/rivals/README.md).

## Parts of the harness, one at a time

`--setups E,E-learning,E-plan,E-picture,E-best,E-repair` runs the harness without one part. Each is a change to its config.

## Traces in LangSmith

`--langsmith` on steps 1, 2, 4 and 5 also sends a trace of every run to LangSmith, in the project `benchmark-building`. It needs `LANGSMITH_API_KEY`. The gateway writes the traces, so all setups look alike: one trace for a run, with its model calls, tokens, cost and whether the result was correct.

## Your own sketches

Photographs go in `benchmark/tasks/sketches/yours`, next to a `.nook` file with the correct home. The note there says how.
