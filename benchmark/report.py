"""Compares the setups from the recorded runs, and estimates what the rest would cost.

uv run python -m benchmark.report results/building-claude
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .runs import ROOT, SETS, SETUPS, TASKS

Row = dict[str, Any]
DRAWS = 4000


def load(folder: Path) -> tuple[list[Row], list[Row]]:
    """The finished runs of each setup's newest version, and what learning cost."""
    rows = [json.loads(line) for line in (folder / "runs.jsonl").read_text(encoding="utf8").splitlines()]
    whole = [r for r in rows if r["kind"] == "run" and not r["broken"]]
    newest = {r["setup"]: r["version"] for r in whole}
    tasks = {r["task"]: r["task_version"] for r in whole}
    runs: dict[tuple[str, str, int], Row] = {}
    for r in whole:
        if r["version"] == newest[r["setup"]] and r["task_version"] == tasks[r["task"]]:
            runs[(r["setup"], r["task"], r["try"])] = r
    return list(runs.values()), [r for r in rows if r["kind"] == "learning"]


def by_task(rows: list[Row], value: Callable[[Row], float]) -> dict[str, list[float]]:
    out: dict[str, list[float]] = defaultdict(list)
    for r in rows:
        out[r["task"]].append(value(r))
    return dict(out)


def interval(samples: list[float]) -> tuple[float, float]:
    ordered = sorted(samples)
    return ordered[int(0.025 * len(ordered))], ordered[min(int(0.975 * len(ordered)), len(ordered) - 1)]


def share(tasks: dict[str, list[float]]) -> tuple[float, float, float]:
    """A mean over tasks with its 95% range. Whole tasks are drawn again, because tries of one task are alike."""
    rng, means = random.Random(7), [statistics.fmean(v) for v in tasks.values()]
    if len(set(means)) == 1 and means[0] in (0, 1):
        # Drawing again cannot show any doubt when every task went the same way. Wilson's range can.
        edge = 1.96**2 / (len(means) + 1.96**2)
        return (0.0, 0.0, edge) if means[0] == 0 else (1.0, 1 - edge, 1.0)
    draws = [statistics.fmean(rng.choices(means, k=len(means))) for _ in range(DRAWS)]
    return statistics.fmean(means), *interval(draws)


def difference(a: dict[str, list[float]], b: dict[str, list[float]]) -> tuple[float, float, float, int]:
    """How much `a` is above `b` on the tasks both did, with its 95% range."""
    both = sorted(a.keys() & b.keys())
    if not both:
        return 0, 0, 0, 0
    gaps, rng = [statistics.fmean(a[t]) - statistics.fmean(b[t]) for t in both], random.Random(11)
    return (
        statistics.fmean(gaps),
        *interval([statistics.fmean(rng.choices(gaps, k=len(gaps))) for _ in range(DRAWS)]),
        len(both),
    )


def correct(r: Row) -> float:
    return float(r["score"]["correct"])


def summary(rows: list[Row]) -> dict[str, dict[str, Any]]:
    out = {}
    for setup in [s for s in SETUPS if any(r["setup"] == s for r in rows)]:
        mine = [r for r in rows if r["setup"] == setup]
        tasks = by_task(mine, correct)
        most = max(len(v) for v in tasks.values())
        full = {t: v for t, v in tasks.items() if len(v) == most}
        cost, good = sum(r["cost"] for r in mine), sum(correct(r) for r in mine)
        out[setup] = {
            "name": SETUPS[setup][0], "runs": len(mine), "tasks": len(tasks), "tries": most,
            "correct": share(tasks), "always": sum(all(v) for v in full.values()), "always_of": len(full), "ever": sum(any(v) for v in tasks.values()),
            "unwanted": share(by_task(mine, lambda r: float(bool(r["score"]["unwanted"])))),
            "rules": share(by_task(mine, lambda r: float(bool(r["score"]["broken_rules"] or r["score"]["error"])))),
            "cost": cost, "cost_per_run": cost / len(mine), "cost_per_correct": cost / good if good else None,
            "seconds": statistics.median(r["seconds"] for r in mine), "seconds_per_correct": sum(r["seconds"] for r in mine) / good if good else None,
            "calls": statistics.median(r["model_calls"] for r in mine),
        }  # fmt: skip
    return out


def estimate(rows: list[Row], setups: list[str], tries: int = 3) -> tuple[float, float, float, int]:
    """What the building runs that are still missing would cost, from the runs so far. With a 95% range."""
    wanted = {(s, t, n) for s in setups for t in SETS["building"] for n in range(1, tries + 1)}
    missing = wanted - {(r["setup"], r["task"], r["try"]) for r in rows}
    rng, seen = (
        random.Random(3),
        {s: list(by_task([r for r in rows if r["setup"] == s], lambda r: r["cost"]).values()) for s in setups},
    )
    if any(not v for v in seen.values()):
        return 0, 0, 0, len(missing)
    need = {s: sum(m[0] == s for m in missing) for s in setups}
    middle = sum(need[s] * statistics.fmean(map(statistics.fmean, seen[s])) for s in setups)
    draws = [
        sum(
            need[s] * statistics.fmean([statistics.fmean(x) for x in rng.choices(seen[s], k=len(seen[s]))])
            for s in setups
        )
        for _ in range(DRAWS)
    ]
    return middle, *interval(draws), len(missing)


def percent(v: tuple[float, ...]) -> str:
    return f"{v[0]:.0%} ({v[1]:.0%} to {v[2]:.0%})"


def money(v: float | None) -> str:
    return "no correct run" if v is None else f"${v:.3f}"


def write(folder: Path) -> str:
    rows, lessons = load(folder)
    if not rows:
        return "No finished runs yet."
    table, first = summary(rows), rows[0]
    kinds = {t: json.loads((TASKS / f"{t}.json").read_text(encoding="utf8")) for t in {r["task"] for r in rows}}
    groups: dict[str, Callable[[str], bool]] = {
        "New homes": lambda t: kinds[t]["type"] == "new" and kinds[t]["expect"] == "done" and "sketch" not in kinds[t],
        "From a sketch": lambda t: "sketch" in kinds[t],
        "Edits": lambda t: kinds[t]["type"] == "edit" and kinds[t]["expect"] == "done",
        "Cannot be done": lambda t: kinds[t]["expect"] == "impossible",
    }
    v = first["versions"]
    out = [
        "# Setups compared on the building tasks", "",
        f"Model: {first['model']}, effort {first['effort']}. {len(rows)} runs. Floor planner tasks, scored by code. Deep Agents {v['deepagents']}, CopilotKit runtime {v['copilotkit']}. An answer that is not a readable design counts under broken rules. Ranges are 95% and come from drawing whole tasks again.", "",
        "| Setup | Runs | Fully correct | Correct every time | Unwanted changes | Broken rules | Cost per run | Cost per correct | Median time |",
        "|---|---|---|---|---|---|---|---|---|",
    ]  # fmt: skip
    for key, s in table.items():
        out.append(
            f"| {key}. {s['name']} | {s['runs']} | {percent(s['correct'])} | {s['always']} of {s['always_of']} tasks | {percent(s['unwanted'])} | {percent(s['rules'])} | {money(s['cost_per_run'])} | {money(s['cost_per_correct'])} | {s['seconds']:.0f} s |"
        )
    if lessons:
        last = lessons[-1]
        out += [
            "",
            f"Learning the product once cost ${last['cost']:.2f} and took {last['seconds'] / 60:.0f} minutes ({last['experiments']} experiments). It is not part of the costs above.",
        ]
    out += ["", "## By kind of task", "", "| Setup | " + " | ".join(groups) + " |", "|---|" + "---|" * len(groups)]
    for key in table:
        cells = []
        for test in groups.values():
            mine = by_task([r for r in rows if r["setup"] == key and test(r["task"])], correct)
            cells.append(f"{share(mine)[0]:.0%} of {len(mine)} tasks" if mine else "not run")
        out.append(f"| {key} | " + " | ".join(cells) + " |")
    pairs = [(a, b) for a, b in (("C", "B"), ("E", "C"), ("E", "D"), ("E", "E-learning")) if a in table and b in table]
    if pairs:
        out += ["", "## Differences on the same tasks", ""]
        for a, b in pairs:
            gap = difference(
                by_task([r for r in rows if r["setup"] == a], correct),
                by_task([r for r in rows if r["setup"] == b], correct),
            )
            clear = "clear" if gap[1] > 0 or gap[2] < 0 else "not clear"
            out.append(
                f"- {a} against {b}: {gap[0] * 100:+.0f} points ({gap[1] * 100:+.0f} to {gap[2] * 100:+.0f}) on {gap[3]} tasks, {clear}"
            )
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf8")  # type: ignore[union-attr]
    p = argparse.ArgumentParser(prog="benchmark.report", description="Compares the setups from the recorded runs.")
    p.add_argument("folder", type=Path)
    folder = p.parse_args(argv).folder
    if not (folder / "runs.jsonl").exists():
        print(f"There are no runs in {folder}.", file=sys.stderr)
        return 2
    text = write(folder)
    (folder / "report.md").write_text(text, encoding="utf8", newline="\n")
    print(text)
    rows, lessons = load(folder)
    everything = [json.loads(line)["cost"] for line in (folder / "runs.jsonl").read_text(encoding="utf8").splitlines()]
    setups = [s for s in ("A", "B", "C", "D", "E", "E-learning") if any(r["setup"] == s for r in rows)]
    middle, low, high, missing = estimate(rows, setups)
    print(f"Spent so far: ${sum(everything):.2f}, learning included (${sum(r['cost'] for r in lessons):.2f}).")
    if missing and middle:
        need = sum(everything) + high
        print(
            f"The {missing} building runs that are left would cost about ${middle:.2f} (${low:.2f} to ${high:.2f}).\nTo approve them: uv run python -m benchmark.runs building {rows[-1]['options']} --setups {','.join(setups)} --limit {need * 1.15 + 2:.0f}"
        )
    print(
        f"Written to {(folder / 'report.md').resolve().relative_to(ROOT).as_posix() if folder.resolve().is_relative_to(ROOT) else folder / 'report.md'}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
