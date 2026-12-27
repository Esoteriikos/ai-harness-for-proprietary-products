"""Lets setup E learn the floor planner once, within the same spending limit, and records what that cost.

uv run python -m benchmark.learning --limit 20
"""

from __future__ import annotations

import argparse
import asyncio
import shutil
import sys
import time
import uuid
from pathlib import Path

from harness.env import load_env
from harness.errors import HarnessError
from harness.learn import Learned, learn
from harness.models import Purse, connect
from harness.product import Product
from harness.tracing import LangSmith

from . import guard
from .gateway import Gateway, Meter, Settings
from .runs import ROOT, Record, add_model_options, choice, langsmith, record_path, spending_limit, versions
from .setups.common import PLANNER, product_config


async def teach(
    settings: Settings,
    record: Record,
    limit: float,
    budget: float,
    minutes: float,
    traces: LangSmith | None = None,
    statements: int = 100,
) -> Learned:
    left = limit - record.spent
    if left < budget:
        raise HarnessError(
            f"Only ${left:.2f} is left under the limit, and learning may cost ${budget:.2f}.",
            "raise --limit or lower --budget",
        )
    key = uuid.uuid4().hex
    folder = ROOT / ".tmp" / "runs" / key[:12]
    shutil.copytree(PLANNER / "designs", folder / "designs")
    config = product_config(folder / "designs")
    config.product.document = "demo"
    config.knowledge.statements = statements
    config.knowledge.learned = f".harness/learning-{key[:12]}"
    here = config.inside(config.knowledge.learned)
    try:
        async with Gateway(settings) as gateway, Product(config) as product:
            meter = gateway.meters[key] = Meter(Purse(budget))
            if traces:
                meter.trace = traces.start("learning", {"document": "demo"})
            result = await learn(
                product,
                connect(gateway.choice(key)),
                "demo",
                Purse(1000),
                minutes,
                lambda k, t: print(f"  {k:>8}  {t}", flush=True),
            )
            await meter.settle(settings.price)
            meter.trace.end({"facts": [f.__dict__ for f in result.facts]}, about={"cost": meter.purse.spent})
            if traces:
                await asyncio.to_thread(traces.flush)
        to = record.path.parent / "knowledge"
        to.mkdir(parents=True, exist_ok=True)
        for f in here.iterdir():
            shutil.copy(f, to / f.name)
    finally:
        spent = meter.purse.spent if "meter" in locals() else 0.0  # the gateway has settled every call by now
        if spent:
            count = (
                {s: sum(f.status == s for f in result.facts) for s in ("contradicted", "confirmed", "unknown")}
                if "result" in locals()
                else {}
            )
            record.add(
                {
                    "kind": "learning",
                    "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                    "model": settings.model,
                    "effort": settings.choice.effort,
                    "cost": round(spent, 6),
                    "usage": meter.purse.usage.__dict__,
                    "facts": count,
                    "experiments": len(result.experiments) if "result" in locals() else 0,
                    "seconds": round(result.seconds, 1) if "result" in locals() else 0,
                    "versions": versions(),
                }
            )
        shutil.rmtree(folder, ignore_errors=True)
        shutil.rmtree(here, ignore_errors=True)
    return result


def main(argv: list[str] | None = None) -> int:
    guard.install()
    load_env(ROOT)
    sys.stdout.reconfigure(encoding="utf8")  # type: ignore[union-attr]
    p = argparse.ArgumentParser(prog="benchmark.learning", description="Lets setup E learn the floor planner.")
    p.add_argument("--budget", type=float, default=3.0, help="the most learning may cost (default: 3)")
    p.add_argument("--minutes", type=float, default=45)
    p.add_argument("--statements", type=int, default=100, help="the most statements to test (default: 100)")
    p.add_argument("--name", default="building")
    add_model_options(p)
    args = p.parse_args(argv)
    try:
        c = choice(args)
        path: Path = record_path(args.name, c)
        result = asyncio.run(
            teach(
                Settings.of(c),
                Record(path),
                spending_limit(args.limit),
                args.budget,
                args.minutes,
                langsmith(args),
                args.statements,
            )
        )
    except HarnessError as e:
        print(e, file=sys.stderr)
        return 2
    print(
        f"\n{sum(f.status == 'contradicted' for f in result.facts)} statements were wrong, {sum(f.status == 'confirmed' for f in result.facts)} were confirmed.\nRead them in {(path.parent / 'knowledge' / 'facts.md').relative_to(ROOT)}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
