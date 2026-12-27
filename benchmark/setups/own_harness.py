"""Setup E: this harness, through its config file, with the switches a company has."""

from __future__ import annotations

import os
import shutil
from typing import Any

from harness.draft import Draft
from harness.loop import Worker
from harness.models import connect
from harness.product import Product
from harness.store import Store

from .common import DESIGN, Answer, Job, product_config

# One part turned off at a time. Each is a change to the config and nothing else.
WITHOUT: dict[str, dict[str, Any]] = {
    "learning": {"knowledge": {"use_learned": False}},
    "plan": {"work": {"plan": False}},
    "picture": {"work": {"look_at_result": False}},
    "best": {"work": {"keep_best": False}},
    "repair": {"work": {"max_repairs": 0}},
}


async def run(job: Job, images: tuple[bytes, ...], without: str = "") -> Answer:
    config = product_config(job.designs)
    config.models = {"default": job.choice}
    config.limits.per_request = 1000  # the gateway keeps the limit, as for every setup
    config.limits.minutes = job.minutes
    if job.knowledge and without != "learning":
        here = config.state_folder / "runs" / f"{job.folder.name}-{os.getpid()}"
        here.mkdir(parents=True, exist_ok=True)
        shutil.copy(job.knowledge, here / "facts.json")
        config.knowledge.learned = here.relative_to(config.folder).as_posix()
    else:
        config.knowledge.use_learned = False
    for part, values in WITHOUT.get(without, {}).items():
        for name, value in values.items():
            setattr(getattr(config, part), name, value)
    store = Store(job.folder / "work.db")
    try:
        async with Product(config) as product:
            draft = await Draft.open(product, store, DESIGN, job.task["prompt"])
            out = await Worker(
                product, store, draft, connect(job.choice), lambda k, t: job.log.append(f"{k}: {t}")
            ).run(job.task["prompt"], images)
            extra = {"status": out.status, "not_asked": out.not_asked, "steps": len(store.steps(draft.session))}
            # A person would be offered a draft that breaks no rule, also when the money or the time ran out.
            whole = not any(f.problems for f in out.findings if f.must_pass)
            if out.status == "ready" or (out.status == "stopped" and whole and out.changes):
                await draft.accept()
            elif out.status != "impossible":
                extra["draft"] = await draft.save()
            return Answer("impossible" if out.status == "impossible" else "done", job.design(), out.summary, extra)
    finally:
        store.close()
        if job.knowledge and without != "learning":
            shutil.rmtree(here, ignore_errors=True)
