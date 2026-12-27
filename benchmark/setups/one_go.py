"""Setup A: the model with the product's docs, answering in one go with a finished file."""

from __future__ import annotations

import re

from harness.models import Message, Purse, connect

from .common import ANSWER, Answer, Job, docs_text

SYSTEM = f"""You do work in Nook, a floor planner you have not seen before. You have no tools. Its docs are below.

Answer with the complete finished design as a .nook file in one ```nook block, also when only a small part of it changes. Keep the name, the limit and every object the request does not mention exactly as they are. Work out the positions before you write the file, and check it against the rules.

{ANSWER}

{docs_text()}"""


async def run(job: Job, images: tuple[bytes, ...]) -> Answer:
    model = connect(job.choice)
    prompt = f"{job.task['prompt']}\n\nThe design now:\n```nook\n{job.task['start'].strip()}\n```"
    # The gateway keeps the limit. This purse only has to stay out of its way.
    try:
        reply = await model.ask(SYSTEM, [Message("user", prompt, images)], [], Purse(1000))
    finally:
        await model.close()
    text = reply.message.text
    blocks = re.findall(r"```(?:nook)?\s*\n(NOOK/.*?)```", text, re.DOTALL)
    outcome = "impossible" if re.search(r"RESULT:\W*impossible", text, re.IGNORECASE) else "done"
    return Answer(outcome, job.task["start"] if outcome == "impossible" else blocks[-1] if blocks else "", text)
