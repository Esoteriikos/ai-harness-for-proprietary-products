"""Setup D: Deep Agents with the same actions, docs and checker, plus the SDK's source, a sandbox for scripts and a grader."""

from __future__ import annotations

import asyncio
import base64
from typing import Any

from harness.connect import Result, Tool
from harness.connect.mcp import McpConnection

from ..sandbox import DockerSandbox
from .common import ANSWER, DESIGN, PLANNER, Answer, Job, docs, docs_text, product_config, read_result

SYSTEM = f"""You do work in Nook, a floor planner you have not seen before, for the person who asks. The design is `{DESIGN}`: pass that as `design_id`. Your actions change it directly.

- Read the design before you change it, and again after your changes, to see that they did what you expected. Trust what you see over the docs.
- Do exactly what was asked and leave everything else as it is.
- Work out positions before you act. Rooms that should share a door have to touch.
- Call `validate_design` after your changes. Repair every broken rule and check again. Do not finish while a rule is broken, unless the request is impossible.
- `/work/docs` holds the docs, which are also below. `/work/sdk` holds the planner's SDK: its source in `src`, and the built version in `dist`, which Node can import. When the docs and the source differ, the source is right.
- For harder layouts you can write a script and run it with `execute`. A script works on files in the sandbox. Take the design there with `save_design`, and put a finished file back with `restore_design`.

{ANSWER}

{docs_text()}"""

RUBRIC = """- `validate_design` reports no problem for the design `work`.
- The design meets every point of the person's request. Check each one in the data from `get_design`.
- Nothing that the request does not mention was changed, added or removed.
- If the agent says the request is impossible, a rule or the limit really prevents it, and the design was left as it was.
- The last message ends with a RESULT line."""


def _wrap(link: McpConnection, tool: Tool) -> Any:
    from langchain_core.tools import StructuredTool

    async def call(**args: Any) -> Any:
        r: Result = await link.call(tool.name, args)
        if r.images:
            return [
                {"type": "image", "base64": base64.b64encode(i).decode(), "mime_type": "image/png"} for i in r.images
            ]
        return f"Error: {r.text}" if r.error else r.text

    return StructuredTool(name=tool.name, description=tool.description, args_schema=tool.schema, coroutine=call)


def _model(job: Job) -> Any:
    wait = job.minutes * 60  # one slow answer may take all the time there is
    if job.dialect == "anthropic":
        from langchain_anthropic import ChatAnthropic

        return ChatAnthropic(
            model=job.model, base_url=job.address, api_key="gateway", max_retries=4, max_tokens=16000, timeout=wait
        )
    from langchain_openai import ChatOpenAI

    return ChatOpenAI(
        model=job.model,
        base_url=job.address,
        api_key="gateway",
        max_retries=4,
        timeout=wait,
        use_responses_api=job.dialect == "responses",
    )


def _files() -> list[tuple[str, bytes]]:
    sdk = [
        p
        for part in ("src/core", "dist/core")
        for p in sorted((PLANNER / part).glob("*.[tj]s"))
        if not p.name.endswith(".d.ts")
    ]
    package = [("/work/sdk/package.json", b'{ "type": "module" }')]
    return [
        *((f"/work/docs/{n}", t.encode()) for n, t in docs().items()),
        *((f"/work/sdk/{p.relative_to(PLANNER).as_posix()}", p.read_bytes()) for p in sdk),
        *package,
    ]


async def run(job: Job, images: tuple[bytes, ...]) -> Answer:
    from deepagents import RubricMiddleware, create_deep_agent
    from langchain.agents.middleware import TodoListMiddleware

    config = product_config(job.designs)
    link = McpConnection(config)
    model = _model(job)
    sandbox = DockerSandbox()
    await asyncio.to_thread(sandbox.__enter__)
    try:
        await asyncio.to_thread(sandbox.upload_files, _files())
        await link.open()
        try:
            names = [*config.offered, "get_design", "export_image", "validate_design", "save_design", "restore_design"]
            tools = {n: _wrap(link, link.tools[n]) for n in names}
            look = [tools[n] for n in ("get_design", "validate_design", "export_image")]
            agent = create_deep_agent(
                model=model, tools=list(tools.values()), system_prompt=SYSTEM, backend=sandbox,
                middleware=[TodoListMiddleware(), RubricMiddleware(model=model, tools=look, max_iterations=3)],
            )  # fmt: skip
            content = [
                *({"type": "image", "base64": base64.b64encode(i).decode(), "mime_type": "image/png"} for i in images),
                {"type": "text", "text": job.task["prompt"]},
            ]
            status, text, steps = "finished", "", 0
            try:
                state = {"messages": [{"role": "user", "content": content}], "rubric": RUBRIC}
                out = await asyncio.wait_for(agent.ainvoke(state, config={"recursion_limit": 400}), job.minutes * 60)
                status = str(out.get("_rubric_status") or status)
                for m in out["messages"]:
                    for c in getattr(m, "tool_calls", None) or []:
                        steps += 1
                        job.log.append(f"{c['name']} {c['args']}"[:600])
                    if m.type == "ai" and m.text:
                        text = m.text
            except TimeoutError:
                status = "out of time"
            return Answer(read_result(text), job.design(), text, {"status": status, "steps": steps})
        finally:
            await link.close()
    finally:
        await asyncio.to_thread(sandbox.__exit__)
