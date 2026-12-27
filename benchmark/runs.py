"""Runs setups on tasks, records every run with its cost, and goes on where it stopped.

uv run python -m benchmark.runs trial --limit 20
uv run python -m benchmark.runs building --limit 60
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
from collections.abc import Awaitable, Callable
from importlib import metadata
from pathlib import Path
from typing import Any

from harness.config import ModelChoice
from harness.env import load_env
from harness.errors import HarnessError
from harness.models import Purse
from harness.tracing import LangSmith

from . import guard
from .gateway import Gateway, Meter, Settings
from .setups import copilotkit, one_go, own_harness
from .setups.common import DESIGN, PLANNER, Answer, Job, NoSandbox, sketch

ROOT = guard.ROOT
TASKS = ROOT / "benchmark" / "tasks" / "building"
SCORER = ROOT / "benchmark" / "scoring" / "cli.mjs"

# Five new homes and five edits, with one sketch and two that cannot be done.
TRIAL = ["b01", "b05", "b07", "b10", "b14", "b16", "b20", "b23", "b27", "b29"]
SETS = {"trial": TRIAL, "building": [f"b{n:02}" for n in range(1, 31)]}


async def deep(job: Job, images: tuple[bytes, ...]) -> Answer:
    from .setups import deep_agent

    return await deep_agent.run(job, images)


Setup = Callable[[Job, tuple[bytes, ...]], Awaitable[Answer]]
SETUPS: dict[str, tuple[str, Setup]] = {
    "A": ("Model with docs, one go", one_go.run),
    "B": ("CopilotKit agent", lambda j, i: copilotkit.run(j, i, checker=False)),
    "C": ("CopilotKit agent + checker", lambda j, i: copilotkit.run(j, i, checker=True)),
    "D": ("Deep Agents, tuned", deep),
    "E": ("This harness", own_harness.run),
    **{
        f"E-{part}": (f"This harness without {part}", lambda j, i, part=part: own_harness.run(j, i, part))
        for part in own_harness.WITHOUT
    },
}


class Record:
    """The file with every run. One line is added when a run ends, and no line is ever changed."""

    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self.rows = [json.loads(line) for line in path.read_text(encoding="utf8").splitlines()] if path.exists() else []

    def add(self, row: dict[str, Any]) -> None:
        self.rows.append(row)
        with self.path.open("a", encoding="utf8", newline="\n") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())

    @property
    def spent(self) -> float:
        return sum(r["cost"] for r in self.rows)

    def done(self) -> set[tuple[str, str, int, str, str]]:
        """Runs that need no repeat. A run that broke for a reason outside the setup is tried again, and so is
        every run of a setup or task that changed since."""
        return {
            (r["setup"], r["task"], r["try"], r["version"], r["task_version"])
            for r in self.rows
            if r["kind"] == "run" and not r["broken"]
        }


def score(task: dict[str, Any], answer: Answer) -> dict[str, Any]:
    order = json.dumps({"task": task, "answer": {"outcome": answer.outcome, "design": answer.design}})
    done = subprocess.run(
        ["node", str(SCORER)], input=order, capture_output=True, text=True, encoding="utf8", timeout=60
    )
    if done.returncode:
        raise HarnessError(
            f"The scorer stopped: {done.stderr[-500:]}",
            "build the floor planner: npm ci && npm run build in examples/floor-planner",
        )
    return dict(json.loads(done.stdout))


def setup_version(setup: str, knowledge: Path | None, settings: str = "") -> str:
    """Changes when anything changes that could change how the setup behaves."""
    here = ROOT / "benchmark" / "setups"
    files = [
        here / "common.py",
        ROOT / "benchmark" / "gateway.py",
        ROOT / "harness" / "models.py",
        PLANNER / "harness.yaml",
        PLANNER / "package-lock.json",
        *sorted((PLANNER / "docs").glob("*.md")),
        *sorted((PLANNER / "src" / "core").glob("*.ts")),
    ]
    if setup == "A":
        files += [here / "one_go.py"]
    elif setup in "BC":
        files += [here / "copilotkit.py", copilotkit.AGENT / "agent.mjs", copilotkit.AGENT / "package-lock.json"]
    elif setup == "D":
        files += [here / "deep_agent.py", ROOT / "benchmark/sandbox/Dockerfile", ROOT / "benchmark/sandbox/__init__.py"]
    else:
        files += [here / "own_harness.py", PLANNER / "harness.yaml", *sorted((ROOT / "harness").rglob("*.py"))]
        files += [knowledge] if knowledge and setup != "E-learning" else []
    digest = hashlib.sha256(settings.encode())
    for f in files:
        digest.update(f.read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()[:12]


def task_version(task: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(task, sort_keys=True).encode()).hexdigest()[:12]


def versions() -> dict[str, str]:
    commit = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True
    ).stdout.strip()
    lock = json.loads((ROOT / "benchmark/rivals/copilotkit/package-lock.json").read_text(encoding="utf8"))
    return {
        "commit": commit,
        "deepagents": metadata.version("deepagents"),
        "copilotkit": lock["packages"]["node_modules/@copilotkit/runtime"]["version"],
    }


class Runner:
    def __init__(
        self,
        record: Record,
        settings: Settings,
        limit: float,
        per_run: float,
        minutes: float,
        at_once: int,
        knowledge: Path | None,
        options: str = "",
        traces: LangSmith | None = None,
    ) -> None:
        self.record, self.settings, self.limit, self.per_run = record, settings, limit, per_run
        self.minutes, self.at_once, self.knowledge = minutes, at_once, knowledge
        self.versions, self.options, self.traces = versions(), options, traces
        self.reserved = 0.0
        self.stopped = False
        self.failures = 0  # runs in a row that the provider or this machine spoiled

    async def run(self, setups: list[str], tasks: list[dict[str, Any]], tries: int) -> None:
        # Every setup does a task before the next task starts, so a stop leaves a fair comparison.
        plan = [(s, t, n) for n in range(1, tries + 1) for t in tasks for s in setups]
        done = self.record.done()
        c = self.settings.choice
        same = f"{self.settings.model} {c.effort} {c.max_output_tokens} {self.per_run} {self.minutes}"
        self.setup_versions = {s: setup_version(s, self.knowledge, same) for s in setups}
        left = [p for p in plan if (p[0], p[1]["id"], p[2], self.setup_versions[p[0]], task_version(p[1])) not in done]
        print(
            f"{len(plan)} runs, {len(plan) - len(left)} already done, ${self.record.spent:.2f} of ${self.limit:.2f} spent",
            flush=True,
        )
        turns = asyncio.Semaphore(self.at_once)
        async with Gateway(self.settings) as gateway:

            async def one(setup: str, task: dict[str, Any], n: int) -> None:
                async with turns:
                    # A run starts only if even its full allowance fits under the limit.
                    if self.failures >= 3:
                        return
                    if self.stopped or self.record.spent + self.reserved + self.per_run > self.limit:
                        self.stopped = True
                        return
                    self.reserved += self.per_run
                    try:
                        row = await self.single(gateway, setup, task, n)
                    finally:
                        self.reserved -= self.per_run
                    self.failures = self.failures + 1 if row["broken"] else 0
                    mark = "broken " if row["broken"] else "correct" if row["score"]["correct"] else "wrong  "
                    print(
                        f"  {setup:<11} {task['id']}  try {n}  {mark}  ${row['cost']:.4f}  {row['seconds']:.0f} s  {row['broken'] or ''}",
                        flush=True,
                    )

            await asyncio.gather(*(one(*p) for p in left))
        if self.failures >= 3:
            print(
                "\nStopped, because three runs in a row were spoiled from outside. The reason is above. The same command goes on from here."
            )
        elif self.stopped:
            print(
                f"\nStopped at the spending limit: ${self.record.spent:.2f} of ${self.limit:.2f} is spent, and another run may cost ${self.per_run:.2f}.\nRun the same command with a higher --limit to go on."
            )

    async def single(self, gateway: Gateway, setup: str, task: dict[str, Any], n: int) -> dict[str, Any]:
        key = uuid.uuid4().hex
        folder = ROOT / ".tmp" / "runs" / key[:12]
        (folder / "designs").mkdir(parents=True)
        (folder / "designs" / f"{DESIGN}.nook").write_text(task["start"], encoding="utf8", newline="\n")
        meter = gateway.meters[key] = Meter(Purse(self.per_run))
        s = self.settings
        if self.traces:
            about = {"setup": setup, "task": task["id"], "try": n, "version": self.setup_versions[setup]}
            meter.trace = self.traces.start(f"{setup} {task['id']}", {"prompt": task["prompt"]}, about)
        job = Job(task, folder, gateway.url(key), s.dialect, s.model, self.minutes, self.knowledge, gateway.choice(key))
        picture = sketch(task, TASKS)
        start, answer, broken = time.monotonic(), Answer("done", task["start"]), None
        try:
            async with asyncio.timeout(self.minutes * 60 + 60):
                answer = await SETUPS[setup][1](job, (picture,) if picture else ())
        except asyncio.CancelledError:
            # The person stopped the runner. What this run has cost is still written down.
            if meter.open_call:
                meter.purse.pay_for_lost(s.price, *meter.open_call)
            self.record.add(self._row(setup, task, n, meter, answer, "interrupted", time.monotonic() - start, None))
            raise
        except Exception as e:
            # A setup that stops, runs out of money or runs out of time is judged on the design as it stands then.
            answer = Answer("done", job.design(), extra={"status": meter.stopped or f"{type(e).__name__}: {e}"[:500]})
            if isinstance(e, NoSandbox) or "The product did not start" in str(e):
                broken = str(e)[:500]
        seconds = time.monotonic() - start
        await meter.settle(s.price)
        gateway.meters.pop(key)
        # Whether a run has to be repeated depends only on the provider and this machine, for every setup alike.
        broken = broken or meter.failed or None
        try:
            result = await asyncio.to_thread(score, task, answer)
        except Exception as e:
            result, broken = None, f"scoring: {e}"[:500]
        self._keep(setup, task, n, job, meter, answer)
        shutil.rmtree(folder, ignore_errors=True)
        row = self._row(setup, task, n, meter, answer, broken, seconds, result)
        self.record.add(row)
        if self.traces:
            if result and not broken:
                meter.trace.score("correct", float(result["correct"]))
            said = {"outcome": answer.outcome, "score": result, "said": answer.said}
            meter.trace.end(said, broken, {"cost": row["cost"]})
            await asyncio.to_thread(self.traces.flush)
        return row

    def _row(
        self,
        setup: str,
        task: dict[str, Any],
        n: int,
        meter: Meter,
        answer: Answer,
        broken: str | None,
        seconds: float,
        result: dict[str, Any] | None,
    ) -> dict[str, Any]:
        s = self.settings
        return {
            "kind": "run", "setup": setup, "task": task["id"], "try": n, "version": self.setup_versions[setup], "task_version": task_version(task), "options": self.options, "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "model": s.model, "effort": s.choice.effort,
            "score": result, "outcome": answer.outcome, "broken": broken, "stopped": meter.stopped or None, "seconds": round(seconds, 1),
            "cost": round(meter.purse.spent, 6), "usage": meter.purse.usage.__dict__, "model_calls": meter.purse.calls, "extra": answer.extra, "design": answer.design, "versions": self.versions,
        }  # fmt: skip

    def _keep(self, setup: str, task: dict[str, Any], n: int, job: Job, meter: Meter, answer: Answer) -> None:
        """The full course of a run, for reading later. It stays on this machine."""
        folder = ROOT / "results" / "raw" / self.record.path.parent.name
        folder.mkdir(parents=True, exist_ok=True)
        course = {"prompt": task["prompt"], "said": answer.said, "actions": job.log, "calls": meter.log}
        (folder / f"{task['id']}-{setup}-{n}-{time.strftime('%H%M%S')}.json").write_text(
            json.dumps(course, ensure_ascii=False, indent=1), encoding="utf8"
        )


def choice(args: argparse.Namespace) -> ModelChoice:
    price = tuple(args.price) if args.price else None
    return ModelChoice(
        use=args.model,
        url=args.url,
        key_env=args.key_env,
        effort=args.effort,
        price=price,
        max_output_tokens=args.max_output_tokens,
        sees_images=True if args.pictures else None,
    )


def model_options(args: argparse.Namespace) -> str:
    """The options that name the model and its settings, for the next command."""
    out = [f"--model {args.model}", f"--effort {args.effort}"]
    out += [f"--url {args.url}"] if args.url else []
    out += ["--pictures"] if args.pictures else []
    out += [f"--key-env {args.key_env}"] if args.key_env else []
    out += [f"--price {args.price[0]:g} {args.price[1]:g}"] if args.price else []
    out += [f"--max-output-tokens {args.max_output_tokens}"] if args.max_output_tokens != 16000 else []
    out += [f"--name {args.name}"] if args.name != "building" else []
    return " ".join(out)


def langsmith(args: argparse.Namespace) -> LangSmith | None:
    """Traces of every setup, taken at the gateway, so that all of them look alike."""
    return LangSmith(f"benchmark-{args.name}") if args.langsmith else None


def spending_limit(given: float | None) -> float:
    text = os.environ.get("HARNESS_SPEND_LIMIT", "")
    try:
        limit = given if given is not None else float(text) if text else 0
    except ValueError:
        raise HarnessError(f"HARNESS_SPEND_LIMIT is not a number: `{text}`.") from None
    if limit <= 0:
        raise HarnessError(
            "No spending limit is set, so nothing was started.", "add --limit DOLLARS, or set HARNESS_SPEND_LIMIT"
        )
    return limit


def record_path(name: str, c: ModelChoice) -> Path:
    model = re.sub(r"[^\w.-]", "-", c.use.split("/")[-1]) or "private"  # some names have a colon, which Windows refuses
    return ROOT / "results" / f"{name}-{model}" / "runs.jsonl"


def add_model_options(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--model", default="claude", help="claude, openai, gemini, ollama, or provider/model-id (default: claude)"
    )
    p.add_argument("--url", help="address of a private server that speaks the OpenAI chat format")
    p.add_argument("--key-env", help="name of the environment variable with the key")
    p.add_argument("--effort", default="medium", choices=["none", "low", "medium", "high", "xhigh", "max"])
    p.add_argument(
        "--price",
        nargs=2,
        type=float,
        metavar=("IN", "OUT"),
        help="US dollars per million tokens, for a model whose price is not known",
    )
    p.add_argument("--pictures", action="store_true", help="the model on a private server can see pictures")
    p.add_argument("--langsmith", action="store_true", help="also send a trace of every run to LangSmith")
    p.add_argument("--max-output-tokens", type=int, default=16000)
    p.add_argument(
        "--limit", type=float, help="the most to spend in total, in US dollars, with what earlier runs cost included"
    )


def main(argv: list[str] | None = None) -> int:
    guard.install()
    load_env(ROOT)
    sys.stdout.reconfigure(encoding="utf8")  # type: ignore[union-attr]
    p = argparse.ArgumentParser(prog="benchmark.runs", description="Runs setups on tasks and records every run.")
    p.add_argument("set", choices=sorted(SETS), help="which tasks")
    p.add_argument("--setups", default="A,B,C,D,E", help=f"any of {', '.join(SETUPS)}")
    p.add_argument("--tasks", help="only these tasks of the set, such as b16,b28")
    p.add_argument("--tries", type=int, default=3)
    p.add_argument("--per-run", type=float, default=1.0, help="the most one run may cost (default: 1)")
    p.add_argument("--minutes", type=float, default=15, help="the longest one run may take")
    p.add_argument("--at-once", type=int, default=2)
    p.add_argument("--name", default="building", help="name of the results; trial and building runs share one record")
    p.add_argument(
        "--knowledge",
        type=Path,
        help="facts.json for setup E (default: the one `benchmark.learning` wrote for this model)",
    )
    add_model_options(p)
    args = p.parse_args(argv)
    try:
        c, setups = choice(args), args.setups.split(",")
        if unknown := [s for s in setups if s not in SETUPS]:
            raise HarnessError(f"There is no setup {', '.join(unknown)}.", f"use {', '.join(SETUPS)}")
        chosen = [t for t in SETS[args.set] if not args.tasks or t in args.tasks.split(",")]
        if not chosen:
            raise HarnessError(f"None of these tasks is in the set `{args.set}`.", f"use {', '.join(SETS[args.set])}")
        limit, settings, path = spending_limit(args.limit), Settings.of(c), record_path(args.name, c)
        knowledge = args.knowledge or path.parent / "knowledge" / "facts.json"
        needs = [s for s in setups if s.startswith("E") and s != "E-learning"]
        if needs and not knowledge.exists():
            raise HarnessError(
                "Setup E has not learned the product yet.",
                f"first run: uv run python -m benchmark.learning --limit {limit:g} --model {args.model}",
            )
        if "D" in setups:
            from .sandbox import build_image

            build_image()
        tasks = [json.loads((TASKS / f"{t}.json").read_text(encoding="utf8")) for t in chosen]
        record = Record(path)
        asyncio.run(
            Runner(
                record,
                settings,
                limit,
                args.per_run,
                args.minutes,
                args.at_once,
                knowledge if needs else None,
                model_options(args),
                langsmith(args),
            ).run(setups, tasks, args.tries)
        )
        print(
            f"\n{path.relative_to(ROOT)}\nNext: uv run python -m benchmark.report {path.parent.relative_to(ROOT).as_posix()}"
        )
    except HarnessError as e:
        print(e, file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\nStopped. The same command goes on from here.", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
