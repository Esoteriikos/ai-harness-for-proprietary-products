"""Setups B and C: CopilotKit's built-in agent with the product's actions. C also has the rule checker."""

from __future__ import annotations

import asyncio
import base64
import json
import os

from ..guard import ROOT
from .common import ANSWER, DESIGN, Answer, Job, SetupError, docs_text, product_command, product_config, read_result

AGENT = ROOT / "benchmark" / "rivals" / "copilotkit"

SYSTEM = """You do work in Nook, a floor planner you have not seen before, for the person who asks. The design is `{design}`: pass that as `design_id`. Your actions change it directly.

- Read the design before you change it, and again after your changes, to see that they did what you expected. Trust what you see over the docs.
- Do exactly what was asked and leave everything else as it is.
- Work out positions before you act. Rooms that should share a door have to touch.
{check}
{answer}

{docs}"""
CHECK = "- Call `validate_design` after your changes. Repair every broken rule and check again. Do not finish while a rule is broken, unless the request is impossible.\n"


async def run(job: Job, images: tuple[bytes, ...], checker: bool) -> Answer:
    config = product_config(job.designs)
    tools = [*config.offered, "get_design", "export_image", *(["validate_design"] if checker else [])]
    order = {
        "system": SYSTEM.format(design=DESIGN, check=CHECK if checker else "", answer=ANSWER, docs=docs_text()),
        "prompt": job.task["prompt"],
        "images": [base64.b64encode(i).decode() for i in images],
        "tools": tools,
        "product": {"command": product_command(job.designs), "env": config.product.env},
        "model": {"dialect": job.dialect, "address": job.address, "name": job.model},
        "maxSteps": 60,
    }
    # The agent's own process gets no key and none of this machine's variables beyond what Node needs.
    env = {
        k: v for k, v in os.environ.items() if k.upper() in ("PATH", "SYSTEMROOT", "TEMP", "TMP", "HOME", "USERPROFILE")
    }
    process = await asyncio.create_subprocess_exec(
        "node", "agent.mjs", cwd=AGENT, env={**env, "COPILOTKIT_TELEMETRY_DISABLED": "true", "DO_NOT_TRACK": "1"},
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )  # fmt: skip
    try:
        out, err = await asyncio.wait_for(process.communicate(json.dumps(order).encode()), job.minutes * 60)
    except TimeoutError:
        process.kill()
        await process.wait()
        return Answer("done", job.design(), "", {"status": "out of time"})
    finally:
        if process.returncode is None:
            process.kill()
    lines = out.decode(errors="replace").strip().splitlines()
    try:
        said = json.loads(lines[-1])
    except (IndexError, ValueError):
        raise SetupError(f"CopilotKit's agent stopped: {err.decode(errors='replace')[-800:]}") from None
    job.log += said["events"]
    return Answer(
        read_result(said["text"]), job.design(), said["text"], {"status": said["status"], "steps": said["steps"]}
    )
