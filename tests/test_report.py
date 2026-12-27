from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from benchmark import report
from benchmark.runs import SETS


def row(setup: str, task: str, n: int, ok: bool, cost: float = 0.1, **more: Any) -> dict[str, Any]:
    score = {"correct": ok, "unwanted": [] if ok else ["x"], "broken_rules": [], "unmet": [], "error": None}
    base = {
        "kind": "run",
        "setup": setup,
        "task": task,
        "try": n,
        "version": "v1",
        "task_version": "t1",
        "options": "--model openai --effort low",
        "model": "m",
        "effort": "medium",
        "score": score,
        "broken": None,
        "seconds": 10,
        "cost": cost,
        "model_calls": 3,
    }
    return {**base, "versions": {"commit": "c", "deepagents": "1", "copilotkit": "1"}, **more}


def write(folder: Path, rows: list[dict[str, Any]]) -> Path:
    folder.mkdir(exist_ok=True)
    (folder / "runs.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf8")
    return folder


def test_the_numbers_of_a_setup(tmp_path: Path) -> None:
    rows = [row("E", t, n, t != "b01" or n == 1) for t in SETS["trial"] for n in (1, 2, 3)]
    s = report.summary(report.load(write(tmp_path, rows))[0])["E"]
    assert s["correct"][0] == pytest.approx((9 + 1 / 3) / 10)
    assert s["correct"][1] < s["correct"][0] < s["correct"][2] or s["correct"][2] == 1
    assert (s["always"], s["always_of"], s["ever"]) == (9, 10, 10)
    assert s["cost_per_correct"] == pytest.approx(3.0 / 28)


def test_old_versions_broken_runs_and_repeats_are_left_out(tmp_path: Path) -> None:
    rows = [
        row("E", "b01", 1, False, version="v0"),
        row("E", "b01", 1, False, broken="crash"),
        row("E", "b01", 1, True),
    ]
    assert [r["score"]["correct"] for r in report.load(write(tmp_path, rows))[0]] == [True]


def test_differences_compare_the_same_tasks(tmp_path: Path) -> None:
    a = {"b01": [1.0, 1.0], "b02": [1.0], "b03": [0.0]}
    assert report.difference(a, {"b01": [0.0], "b02": [0.0], "b09": [1.0]})[0::3] == (1.0, 2)
    same = report.difference(a, a)
    assert same[:3] == (0, 0, 0)


def test_the_estimate_counts_only_what_is_missing(tmp_path: Path) -> None:
    rows = [row(s, t, n, True, c) for s, c in (("A", 0.01), ("E", 0.2)) for t in SETS["trial"] for n in (1, 2, 3)]
    middle, low, high, missing = report.estimate(rows, ["A", "E"])
    assert missing == 120 and middle == pytest.approx(60 * 0.21)
    assert low <= middle <= high


def test_the_report_reads_well_and_names_the_next_command(tmp_path: Path, capsys: Any) -> None:
    rows = [row(s, t, n, s == "E" or n == 1) for s in "CDE" for t in SETS["trial"] for n in (1, 2, 3)]
    rows.append({"kind": "learning", "cost": 1.25, "seconds": 300, "experiments": 40})
    assert report.main([str(write(tmp_path, rows))]) == 0
    out = capsys.readouterr().out
    assert "| E. This harness | 30 | 100% (72% to 100%) | 10 of 10 tasks |" in out
    assert "E against D: +67 points (+67 to +67) on 10 tasks, clear" in out
    assert "Learning the product once cost $1.25" in out
    assert "benchmark.runs building --model openai --effort low --setups C,D,E --limit" in out
