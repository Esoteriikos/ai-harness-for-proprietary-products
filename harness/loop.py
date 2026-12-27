"""The harness's own loop: plan, work on a draft, run the checks, repair, look at the picture, hand over a finished draft."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

import jsonschema

from .changes import Change, describe
from .config import Config
from .connect import Tool
from .draft import Draft
from .errors import LimitReached, ModelError
from .knowledge import DOCS_IN_FULL, doc_files, learned, render_learned
from .models import Answer, Message, Model, Purse, Usage, ask_in_time, connect
from .product import Finding, Product
from .store import Store
from .tracing import LangSmith, Off, Span, Traced

BIG_DOCUMENT = 30_000

SYSTEM = """You do work inside a product for the person who asks. You have never seen this product before, so rely on what is written below and on what you observe, not on what similar products do.

You change a draft, never the real document. After each round of actions you are told what changed and which rules are broken. A rule may be broken while you work, but not when you finish.

How to work:
- {plan}Do exactly what was asked, and leave everything else as it is.
- Read each answer. If an action did something else than you expected, trust what you see over the docs.
- Call several actions at once when none needs the result of another.
- If the rules make the request impossible, say so with `say_impossible` instead of delivering something else. First make sure that it is a rule that prevents it, not one attempt that failed.
- When everything is done, call `finish_work`."""


def _tool(name: str, description: str, required: list[str], **props: Any) -> Tool:
    return Tool(
        name, description, {"type": "object", "properties": props, "required": required, "additionalProperties": False}
    )


TEXT = {"type": "string"}
TEXTS = {"type": "array", "items": TEXT}
PLAN = _tool(
    "make_plan", "Write down the plan before the first action.", ["goals", "may_change", "steps"],
    goals={**TEXTS, "description": "Everything the person asked for, each as one statement that can be checked on the result"},
    may_change={**TEXTS, "description": "Ids of existing objects that have to change or go. Leave empty when only new ones are added"},
    steps={**TEXTS, "description": "The steps, with the numbers worked out"},
)  # fmt: skip
FINISH = _tool(
    "finish_work",
    "Say that the work is done.",
    ["summary"],
    summary={**TEXT, "description": "What was done, for the person who asked, in one or two sentences"},
)
IMPOSSIBLE = _tool(
    "say_impossible",
    "Say that the request cannot be met.",
    ["reason"],
    reason={**TEXT, "description": "The rule or limit that prevents it, with the numbers"},
)
READ = _tool(
    "read_document",
    "Read objects of the draft in full.",
    ["ids"],
    ids={**TEXTS, "description": "Object ids. An empty list reads the whole draft"},
)
VIEW = _tool("view_picture", "Look at a picture of the draft.", [])
DOCS = _tool("read_docs", "Read one of the product's docs.", ["file"], file=TEXT)


@dataclass
class Outcome:
    """How a request ended. `ready` and `incomplete` leave a draft to accept or reject."""

    status: str  # ready, impossible, incomplete, stopped
    summary: str
    session: str
    changes: list[Change] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    not_asked: list[str] = field(default_factory=list)
    cost: float = 0
    usage: Usage = field(default_factory=Usage)
    seconds: float = 0
    model_calls: int = 0


@dataclass
class State:
    """What a restart needs besides the conversation and the draft."""

    plan: dict[str, Any] = field(default_factory=dict)
    best: str = ""
    best_problems: int = -1
    repairs: int = 0
    looks: int = 0
    doubts: int = 0
    summary: str = ""
    spent: float = 0


Report = Callable[[str, str], None]


class Worker:
    """Runs one request on one draft."""

    def __init__(
        self, product: Product, store: Store, draft: Draft, model: Model | None = None, report: Report | None = None
    ) -> None:
        self.product, self.store, self.draft = product, store, draft
        self.config: Config = product.config
        self.model = model or connect(self.config.models["default"])
        self.trace: Span = Off()
        self._traces = tracer(self.config)
        self.report = report or (lambda kind, text: None)
        self.purse = Purse(self.config.limits.per_request)
        self.state = State()
        self.messages: list[Message] = []
        self._docs = doc_files(self.config)
        self._known = render_learned(learned(self.config))
        self._start = time.monotonic()
        self._resumed = False

    # What the AI is told

    def tools(self) -> list[Tool]:
        own = [*([PLAN] if self.config.work.plan else []), FINISH, IMPOSSIBLE, READ]
        if self.product.picture_with and self.model.sees_images:
            own.append(VIEW)
        if self._big_docs:
            own.append(DOCS)
        return [*self.product.offered_tools(), *own]

    @property
    def _big_docs(self) -> bool:
        return sum(map(len, self._docs.values())) > DOCS_IN_FULL

    def system(self) -> str:
        parts = [SYSTEM.format(plan="Call `make_plan` first. " if self.config.work.plan else "")]
        if self._big_docs:
            heads = {f: [line for line in t.splitlines() if line.startswith("#")][:12] for f, t in self._docs.items()}
            parts.append(
                "The product's docs. Read what you need with `read_docs`:\n"
                + "\n".join(f"- {f}: {'; '.join(h)}" for f, h in heads.items())
            )
        elif self._docs:
            parts.append(
                "The product's docs:\n\n"
                + "\n\n".join(f'<doc file="{f}">\n{t.strip()}\n</doc>' for f, t in self._docs.items())
            )
        if self._known:
            parts.append(
                f"What was learned by trying the product:\n\n{self._known}\n\nWhere this and the docs differ, this is right."
            )
        return "\n\n".join(parts)

    async def _opening(self, request: str, images: tuple[bytes, ...]) -> Message:
        doc = await self.product.see(self.draft.copy)
        text = f"{request}\n\nThe document now:\n{outline(doc, self.config.product.id_key)}\n\n{self._rules(await self.product.check(self.draft.copy))}"
        if images and not self.model.sees_images:
            text += "\n\n(The person added a picture, but you cannot see pictures. Say so if it is needed.)"
        return Message("user", text, images)

    @staticmethod
    def _rules(findings: list[Finding]) -> str:
        if not findings:
            return "The product has no rule checker."
        broken = [f"- {p}" for f in findings for p in f.problems]
        return "Broken rules:\n" + "\n".join(broken) if broken else "No rule is broken."

    # The run

    async def run(self, request: str, images: tuple[bytes, ...] = ()) -> Outcome:
        self.messages = [await self._opening(request, images)]
        self._keep(self.messages)
        return await self._go()

    async def go_on(self) -> Outcome:
        """Carries on after a stop, with the same or another model."""
        self._resumed = True
        row = self.store.session(self.draft.session) or {}
        self.state = State(**row.get("state", {}))
        self.purse.spent = self.state.spent
        self.messages = [
            Message.load(m) for s in self.store.steps(self.draft.session) if s["kind"] == "turn" for m in s["data"]
        ]
        if not self.messages:
            self.messages = [await self._opening(row.get("request", ""), ())]
        else:
            doc = outline(await self.product.see(self.draft.copy), self.config.product.id_key)
            note = f"The work was interrupted here and now goes on. The draft now:\n{doc}\n\n{self._rules(await self.product.check(self.draft.copy))}"
            self.messages.append(Message("user", note))
        self._keep(self.messages[-1:])
        self.store.update(self.draft.session, status="working")
        return await self._go()

    def _keep(self, turn: list[Message], draft: str | None = None) -> None:
        self.state.spent = self.purse.spent
        self.store.step(self.draft.session, "turn", [m.dump() for m in turn], draft)
        self.store.update(self.draft.session, state=self.state.__dict__)

    async def _go(self) -> Outcome:
        """Runs the loop, inside a trace if the config asks for one."""
        if not self._traces:
            return await self._loop()
        row = self.store.session(self.draft.session) or {}
        about = {"session": self.draft.session, "document": self.draft.document}
        self.trace = self._traces.start("request", {"request": row.get("request", "")}, about)
        self.model = Traced(self.model, self.trace)
        try:
            out = await self._loop()
            changes = [str(c) for c in out.changes]
            self.trace.end({"status": out.status, "summary": out.summary, "changes": changes}, about={"cost": out.cost})
            return out
        except BaseException as e:
            self.trace.end(error=f"{type(e).__name__}: {e}")
            raise
        finally:
            await asyncio.to_thread(self._traces.flush)

    async def _loop(self) -> Outcome:
        system, tools = self.system(), self.tools()
        status, reason = "", ""
        try:
            for _ in range(self.config.work.max_steps):
                left = self.config.limits.minutes * 60 - (time.monotonic() - self._start)
                if left <= 0:
                    raise LimitReached("The time for this request is used up.", "raise limits.minutes")
                reply = await ask_in_time(self.model, left, system, self.messages, tools, self.purse)
                if reply.message.text:
                    self.report("says", reply.message.text)
                turn = [reply.message]
                if reply.cut_off:
                    turn.append(
                        Message(
                            "user",
                            "That answer was too long and was cut off. Nothing in it was run. Take a smaller step.",
                        )
                    )
                elif reply.message.calls:
                    answers, status, reason = await self._run_calls(reply.message)
                    turn.append(answers)
                else:
                    turn.append(
                        Message(
                            "user",
                            "Go on with the actions. Call `finish_work` when everything is done, or `say_impossible`.",
                        )
                    )
                self.messages += turn
                self._keep(turn)
                if status:
                    break
            else:
                status, reason = "stopped", f"The work took more than {self.config.work.max_steps} steps."
        except LimitReached as e:
            status, reason = "stopped", e.message
        except ModelError as e:
            if self.purse.calls or self._resumed:
                self.store.update(self.draft.session, status="stopped", state=self.state.__dict__)
                raise ModelError(
                    e.message, f"{e.fix + ', then ' if e.fix else ''}go on with `harness resume {self.draft.session}`"
                ) from e
            await self.draft.reject()  # nothing was done yet, so nothing is left behind
            raise
        return await self._end(status, reason)

    async def _end(self, status: str, reason: str) -> Outcome:
        if status in ("stopped", "incomplete") and self.state.best and self.config.work.keep_best:
            now = await self.product.check(self.draft.copy)
            if _count(now) > self.state.best_problems:
                await self.draft.go_back(self.state.best)
        if status == "impossible":
            await self.draft.go_back(self.draft.base)
        out = Outcome(
            status,
            reason,
            self.draft.session,
            cost=self.purse.spent,
            usage=self.purse.usage,
            model_calls=self.purse.calls,
        )
        out.changes = await self.draft.changes()
        out.findings = await self.product.check(self.draft.copy)
        out.not_asked = self._not_asked(out.changes)
        out.seconds = time.monotonic() - self._start
        await self.model.close()
        self.state.summary = out.summary
        self.state.spent = self.purse.spent
        self.store.update(
            self.draft.session,
            status={"ready": "ready", "incomplete": "ready", "stopped": "stopped"}.get(status, status),
            state=self.state.__dict__,
        )
        return out

    def _not_asked(self, changes: list[Change]) -> list[str]:
        """Existing objects that changed although the plan did not name them."""
        if not self.state.plan:
            return []
        planned = {str(i) for i in self.state.plan.get("may_change", [])}
        return [str(c) for c in changes if c.what != "added" and c.key and c.key not in planned]

    async def _run_calls(self, message: Message) -> tuple[Message, str, str]:
        answers: list[Answer] = []
        status = reason = ""
        acted = False
        for call in message.calls:
            if status:
                answers.append(Answer(call.id, "Not run, because the work has ended.", error=True))
                continue
            if wrong := bad_input(OWN, call.name, call.args):
                answers.append(Answer(call.id, wrong, error=True))
            elif call.name == PLAN.name and self.config.work.plan:
                self.state.plan = call.args
                self.report("plan", "; ".join(map(str, call.args.get("goals", []))))
                answers.append(Answer(call.id, "Noted. Start with the first step."))
            elif call.name == READ.name:
                answers.append(Answer(call.id, await self._read(call.args.get("ids") or [])))
            elif call.name == VIEW.name and self.product.picture_with:
                picture = await self.product.picture(self.draft.copy)
                answers.append(Answer(call.id, "The draft now:", (picture,) if picture else ()))
            elif call.name == DOCS.name and self._big_docs:
                text = self._docs.get(str(call.args.get("file")))
                answers.append(
                    Answer(
                        call.id,
                        text or f"There is no such file. There are: {', '.join(self._docs)}.",
                        error=text is None,
                    )
                )
            elif call.name == IMPOSSIBLE.name:
                reason = str(call.args.get("reason", ""))
                if self.state.doubts or not self.config.checks:
                    status = "impossible"
                    self.report("impossible", reason)
                    answers.append(Answer(call.id, "Noted."))
                else:
                    self.state.doubts += 1
                    answers.append(
                        Answer(
                            call.id,
                            "Before this is final: which rule or limit is it, and did you see the product apply it, or only read about it? Try the closest version in the draft if you have not. If you are sure, call `say_impossible` again.",
                        )
                    )
            elif call.name == FINISH.name:
                self.state.summary = str(call.args.get("summary", ""))
                answer, status, reason = await self._finish(call.id)
                answers.append(answer)
            elif self.config.work.plan and not self.state.plan:
                answers.append(Answer(call.id, "Not run. Call `make_plan` first.", error=True))
            else:
                span = self.trace.child(call.name, "tool", call.args)
                step = await self.draft.act(call.name, call.args)
                did = {"answer": step.result.text, "changes": [str(c) for c in step.changes]}
                span.end(did, error=step.result.text if step.result.error else None)
                self.report(
                    "refused" if step.result.error else "action",
                    f"{call.name} {json.dumps(call.args)}" + (f": {step.result.text}" if step.result.error else ""),
                )
                acted = True
                did = "" if step.result.error and not step.changes else f"\nWhat changed:\n{describe(step.changes)}"
                answers.append(Answer(call.id, f"{step.result.text}{did}", step.result.images, step.result.error))
        note = ""
        if acted and not status:
            findings = await self.product.check(self.draft.copy)
            note = self._rules(findings)
            self.report("rules", note)
        return Message("tool", note, answers=tuple(answers)), status, reason

    async def _read(self, ids: list[str]) -> str:
        doc = await self.product.see(self.draft.copy)
        if not ids:
            return json.dumps(doc, ensure_ascii=False)
        found = [
            o
            for o in _with_id(doc, self.config.product.id_key)
            if str(o[self.config.product.id_key]) in set(map(str, ids))
        ]
        return json.dumps(found, ensure_ascii=False) if found else "No object has one of these ids."

    async def _finish(self, call: str) -> tuple[Answer, str, str]:
        """Decides whether the work is really done. If not, says what to repair."""
        findings = await self.product.check(self.draft.copy)
        problems, now = _count(findings), await self.draft.save()
        if self.config.work.keep_best and self.state.best and problems > self.state.best_problems:
            await self.draft.go_back(self.state.best)
            self.state.repairs += 1
            if self.state.repairs > self.config.work.max_repairs:
                return (
                    Answer(call, "Noted."),
                    "ready" if self.state.best_problems == 0 else "incomplete",
                    self.state.summary,
                )
            self._switch()
            doc = outline(await self.product.see(self.draft.copy), self.config.product.id_key)
            rules = self._rules(await self.product.check(self.draft.copy))
            return (
                Answer(
                    call,
                    f"That repair broke more rules than before: {problems} instead of {self.state.best_problems}. The draft is back to the better version:\n{doc}\n\n{rules}\n\nTry another way.",
                    error=True,
                ),
                "",
                "",
            )
        self.state.best, self.state.best_problems = now, problems
        if problems:
            self.state.repairs += 1
            if self.state.repairs > self.config.work.max_repairs:
                return Answer(call, "Noted."), "incomplete", self.state.summary
            self._switch()
            return (
                Answer(
                    call,
                    f"Not finished yet. {self._rules(findings)}\n\nRepair this without breaking what already works, then call `finish_work` again.",
                    error=True,
                ),
                "",
                "",
            )
        if self.config.work.look_at_result and self.state.looks == 0:
            self.state.looks = 1
            return await self._look(call), "", ""
        self.report("done", self.state.summary)
        return Answer(call, "Done."), "ready", self.state.summary

    async def _look(self, call: str) -> Answer:
        """Shows the AI its own result next to the request, once, before the draft goes to the person."""
        changes = await self.draft.changes()
        goals = "\n".join(f"- {g}" for g in self.state.plan.get("goals", []))
        parts = ["No rule is broken. Compare the result with the request before it goes to the person."]
        if goals:
            parts.append(f"What was asked:\n{goals}")
        parts.append(f"Everything that differs from the real document:\n{describe(changes, 80)}")
        if extra := self._not_asked(changes):
            parts.append(
                "These changes were not in your plan. Put them back unless the request needs them:\n"
                + "\n".join(f"- {e}" for e in extra[:20])
            )
        picture = (
            await self.product.picture(self.draft.copy)
            if self.product.picture_with and self.model.sees_images
            else None
        )
        if picture:
            parts.append("The picture shows the draft.")
        else:
            parts.append(
                f"The draft now:\n{outline(await self.product.see(self.draft.copy), self.config.product.id_key)}"
            )
        parts.append("If something is missing or wrong, repair it. Then call `finish_work` again.")
        self.report("looks", "compares the result with the request")
        return Answer(call, "\n\n".join(parts), (picture,) if picture else ())

    def _switch(self) -> None:
        """Hands over to another model after two repairs that did not work, if the config names one. The first count is
        the work itself, so the third one follows the second failed repair."""
        other = self.config.models.get("on_repeated_failure")
        if other and self.state.repairs == 3:
            self.model = Traced(connect(other), self.trace) if self._traces else connect(other)
            self.report("model", f"{self.model.name} takes over")


OWN = (PLAN, FINISH, IMPOSSIBLE, READ, VIEW, DOCS)


def bad_input(tools: Iterable[Tool], name: str, args: dict[str, Any]) -> str:
    """What is wrong with the input of one of the harness's own tools, for the AI to put right. Small models often send
    text where a number belongs. The product's own tools are checked where they run."""
    tool = next((t for t in tools if t.name == name), None)
    wrong = (
        [
            f"{'.'.join(map(str, e.absolute_path)) or 'the input'}: {e.message[:200]}"
            for e in jsonschema.Draft202012Validator(tool.schema).iter_errors(args)
        ]
        if tool
        else []
    )
    return f"`{name}` was not run: {'; '.join(wrong[:3])}." if wrong else ""


def tracer(config: Config) -> LangSmith | None:
    o = config.observe
    return LangSmith(o.project, o.content) if o.langsmith else None


def _count(findings: list[Finding]) -> int:
    return sum(len(f.problems) for f in findings if f.must_pass)


def _with_id(doc: Any, id_key: str) -> list[dict[str, Any]]:
    if isinstance(doc, dict):
        return ([doc] if id_key in doc else []) + [o for v in doc.values() for o in _with_id(v, id_key)]
    return [o for v in doc for o in _with_id(v, id_key)] if isinstance(doc, list) else []


def outline(doc: Any, id_key: str = "id") -> str:
    """The document as text. A big one is cut down to ids and names, and the AI reads the parts it needs."""
    text = doc if isinstance(doc, str) else json.dumps(doc, ensure_ascii=False)
    if len(text) <= BIG_DOCUMENT:
        return text

    def small(v: Any, deep: int) -> Any:
        if isinstance(v, dict):
            if id_key in v and deep:
                return {k: x for k, x in v.items() if k in (id_key, "name", "title", "kind", "type", "label")}
            return {k: small(x, deep + 1) for k, x in v.items()}
        if isinstance(v, list):
            return [small(x, deep + 1) for x in v]
        return v if not isinstance(v, str) or len(v) < 200 else f"{v[:200]}..."

    short = text if isinstance(doc, str) else json.dumps(small(doc, 0), ensure_ascii=False)
    cut = short if len(short) <= BIG_DOCUMENT else f"{short[:BIG_DOCUMENT]}..."
    return f"{cut}\n(This is an outline. Read objects in full with `read_document`.)"
