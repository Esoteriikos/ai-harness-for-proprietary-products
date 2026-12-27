"""`harness learn`: finds out how the product really behaves, by trying it on throwaway copies.

The AI model proposes what to test and what to expect. Code runs the experiment and compares. So the model never
decides by itself that something is true, and every fact points to the experiments that show it.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import jmespath
import jsonschema

from .changes import describe
from .config import Config
from .connect import Tool
from .errors import LimitReached, ModelError, ProductError
from .inputs import bad_input, tidy_for
from .knowledge import doc_files, facts_file
from .loop import _tool, outline, tracer
from .models import Answer, Message, Model, Purse, ask_in_time
from .product import Product
from .tracing import Traced

SYSTEM = """You find out how a product really behaves, so that others can rely on it. You have never seen this product. Its docs may be wrong, out of date or silent.

You test statements with experiments on a throwaway copy. An experiment is a list of actions and a list of expectations. Code runs the actions and checks the expectations; you see what happened.

An expectation is a JMESPath query, a comparison and a value. The query runs on this data:
- `before` and `after`: the document before the first and after the last action, as `{see}` returns it
- `answers`: what each action said, in order, as {{"ok": true or false, "text": "...", "data": ...}}
- `problems`: the broken rules after the last action, as a list of texts
- `new_problems`: those that were not there before the first action
Comparisons: `==`, `!=`, `<`, `<=`, `>`, `>=`, `contains`, `not contains`. JMESPath writes text as 'text' and numbers as `12`.
The document is read before and after by itself, so the actions hold only what changes it. In the input of an action, "$1" stands for the first new id that the first action made, "$2" for that of the second action, and so on.

A good experiment
- changes one thing, so that its result can mean only one thing,
- has an expectation that is true if the statement is true and false if it is not,
- uses numbers for which the possible meanings give different results. For a direction, a unit, a default or a starting point, compare the exact numbers in `before` and `after`,
- tries every choice when an input has only a few, such as each direction. What holds for one may be wrong for another. Several actions fit in one experiment,
- asks for something that is in the data, because a query that finds nothing settles nothing,
- starts from objects that exist in the document, or makes its own first."""

STATEMENTS = _tool(
    "write_statements", "List the statements to test.", ["statements"],
    statements={
        "type": "array",
        "items": {
            "type": "object", "additionalProperties": False, "required": ["about", "statement", "source", "matters"],
            "properties": {
                "about": {"type": "string", "description": "The action, input or rule it is about"},
                "statement": {"type": "string", "description": "One statement that an experiment can show to be true or false"},
                "source": {"type": "string", "enum": ["docs", "guess"], "description": "docs: the docs say it. guess: the docs are silent and you want to know"},
                "matters": {"type": "integer", "minimum": 1, "maximum": 5, "description": "5: a mistake here would spoil most work. 1: it hardly matters"},
            },
        },
    },
)  # fmt: skip
EXPECT = {
    "type": "array", "minItems": 1,
    "items": {
        "type": "object", "additionalProperties": False, "required": ["query", "is", "value"],
        "properties": {
            "query": {"type": "string"},
            "is": {"type": "string", "enum": ["==", "!=", "<", "<=", ">", ">=", "contains", "not contains"]},
            "value": {"type": ["string", "number", "boolean", "null", "array", "object"], "items": {}},
        },
    },
}  # fmt: skip
ACTIONS = {
    "type": "array", "minItems": 1,
    "items": {"type": "object", "additionalProperties": False, "required": ["name", "input"], "properties": {"name": {"type": "string"}, "input": {"type": "object"}}},
}  # fmt: skip
TRY = _tool(
    "try_it", "Run an experiment for one statement.", ["statement", "actions", "expect"],
    statement={"type": "integer", "description": "The number of the statement"},
    actions=ACTIONS,
    expect={**EXPECT, "description": "What must hold if the statement is true. Test the statement itself, not only that the action worked"},
)  # fmt: skip
CORRECT = _tool(
    "correct_it", "After an experiment spoke against a statement: write what is true instead, with an experiment that shows it.",
    ["statement", "truth", "actions", "expect"],
    statement={"type": "integer"},
    truth={"type": "string", "description": "What is true instead, in one sentence that someone can act on, with units and directions"},
    actions={**ACTIONS, "description": "Other numbers or objects than in the first experiment"},
    expect={**EXPECT, "description": "What must hold if the new sentence is true"},
)  # fmt: skip
GIVE_UP = _tool(
    "give_up",
    "Leave a statement open, because no experiment can settle it.",
    ["statement", "why"],
    statement={"type": "integer"},
    why={"type": "string"},
)

FEW = 4  # an input with at most this many choices is tried with each of them
Report = Callable[[str, str], None]


@dataclass
class Fact:
    """A statement and what the experiments say about it."""

    about: str
    claim: str
    source: str
    matters: int
    status: str = "unknown"  # confirmed, contradicted or unknown
    truth: str = ""
    evidence: list[str] = field(default_factory=list)
    why: str = ""
    tried: dict[str, list[Any]] = field(default_factory=dict)  # the choices that experiments in its favour have used
    held_since_failing: int = 0


@dataclass
class Learned:
    facts: list[Fact]
    experiments: list[dict[str, Any]]
    calls: dict[str, dict[str, Any]]
    cost: float
    seconds: float
    model: str
    stopped: str = ""


class Learner:
    def __init__(
        self,
        product: Product,
        model: Model,
        document: str,
        purse: Purse,
        minutes: float = 30,
        report: Report | None = None,
        at_a_time: int = 8,
    ) -> None:
        self.product, self.model, self.document, self.purse = product, model, document, purse
        self.config: Config = product.config
        self.report = report or (lambda kind, text: None)
        self.facts: list[Fact] = []
        self.experiments: list[dict[str, Any]] = []
        self.calls: dict[str, dict[str, Any]] = {}
        self._start, self._minutes, self._at_a_time = time.monotonic(), minutes, at_a_time

    async def run(self) -> Learned:
        """Learns, inside a trace if the config asks for one."""
        traces = tracer(self.config)
        if not traces:
            return await self._run()
        trace = traces.start("learn", {"document": self.document})
        self.model = Traced(self.model, trace)
        try:
            result = await self._run()
            facts = [{"about": f.about, "claim": f.claim, "status": f.status, "truth": f.truth} for f in result.facts]
            trace.end({"facts": facts}, about={"cost": result.cost, "experiments": len(result.experiments)})
            return result
        except BaseException as e:
            trace.end(error=f"{type(e).__name__}: {e}")
            raise
        finally:
            await asyncio.to_thread(traces.flush)

    async def _run(self) -> Learned:
        stopped = ""
        try:
            await self._propose()
            order = sorted(
                range(len(self.facts)), key=lambda i: (-self.facts[i].matters, self.facts[i].source != "docs")
            )
            for n in range(0, len(order), self._at_a_time):
                await self._settle(order[n : n + self._at_a_time])
            await self._try_the_rest()
        except LimitReached as e:
            if not self.experiments:
                raise LimitReached(
                    f"Nothing was learned. {e.message}",
                    "raise knowledge.minutes or knowledge.budget, or lower knowledge.statements",
                ) from e
            stopped = e.message
            self.report("stopped", e.message)
        except ModelError as e:
            if not self.experiments:
                raise
            stopped = e.message  # what is known so far was paid for, so it is kept
            self.report("stopped", e.message)
        await self.model.close()
        return Learned(
            self.facts,
            self.experiments,
            self.calls,
            self.purse.spent,
            time.monotonic() - self._start,
            self.model.name,
            stopped,
        )

    # Talking with the model

    def _system(self) -> str:
        docs = "\n\n".join(f'<doc file="{f}">\n{t.strip()}\n</doc>' for f, t in doc_files(self.config).items())
        tools = "\n".join(
            f"- {t.name}: {t.description} Input: {json.dumps(t.params)}, needed: {', '.join(t.required) or 'none'}"
            for t in self.product.offered_tools()
        )
        return f"{SYSTEM.format(see=self.config.product.see)}\n\nThe actions:\n{tools}\n\nThe product's docs:\n\n{docs or '(There are none.)'}"

    async def _ask(self, messages: list[Message], tools: list[Tool]) -> Message:
        left = self._minutes * 60 - (time.monotonic() - self._start)
        reply = await ask_in_time(self.model, left, self._system(), messages, tools, self.purse)
        return reply.message

    async def _propose(self) -> None:
        doc = outline(await self.product.see(self.document), self.config.product.id_key)
        actions = ", ".join(t.name for t in self.product.offered_tools())
        messages = [
            Message("user", f"This is the document the experiments start from:\n{doc}\n\nCall `write_statements` with everything worth testing. Cover every action ({actions}) and every rule that the docs give a number or a condition for. "
                    f"For each action, include every statement in the docs about units, directions, starting points, defaults and side effects, one by one. Where the docs are silent on one of these, add a guess. Leave out what is obvious from the names. Write at most {self.config.knowledge.statements}, the ones that matter most first.")
        ]  # fmt: skip
        shape = STATEMENTS.params["statements"]["items"]
        one, known = jsonschema.Draft202012Validator(shape), shape["properties"]
        for _ in range(3):
            reply = await self._ask(messages, [STATEMENTS])
            for call in reply.calls:
                given = tidy_for([STATEMENTS], call.name, call.args).get("statements")
                for entry in given if isinstance(given, list) else []:
                    # Some models number the entries or leave a field empty. Neither changes what they say.
                    fields = entry.items() if isinstance(entry, dict) else ()
                    said = {k: v for k, v in fields if v is not None and k in known}
                    s = {"about": "the product", "source": "guess", "matters": 3, **said}
                    if not one.is_valid(s) or s["statement"] in {f.claim for f in self.facts}:
                        continue  # one careless entry does not spoil the others
                    if len(self.facts) < self.config.knowledge.statements:
                        self.facts.append(Fact(s["about"], s["statement"], s["source"], s["matters"]))
            if self.facts:
                break
            messages += [
                reply,
                *(
                    [
                        Message(
                            "tool",
                            answers=tuple(
                                Answer(
                                    c.id,
                                    bad_input([STATEMENTS], c.name, c.args) or "No statement was in there.",
                                    error=True,
                                )
                                for c in reply.calls
                            ),
                        )
                    ]
                    if reply.calls
                    else [Message("user", "Call `write_statements`.")]
                ),
            ]
        if not self.facts:
            raise ModelError(
                f"`{self.model.name}` wrote no statement that could be tested, so nothing was learned.",
                "use a stronger model for learning. What it learns also helps a small one",
            )
        self.report("learn", f"{len(self.facts)} statements to test")

    async def _settle(self, batch: list[int]) -> None:
        """Lets the model test a few statements until each is settled or its tries are used up."""
        names = "\n".join(f"{i + 1}. [{self.facts[i].about}] {self.facts[i].claim}" for i in batch)
        doc = outline(await self.product.see(self.document), self.config.product.id_key)
        messages = [
            Message(
                "user",
                f"The document every experiment starts from:\n{doc}\n\nTest these statements with `try_it`, several at once:\n{names}",
            )
        ]
        tries, tools = dict.fromkeys(batch, 0), [TRY, CORRECT, GIVE_UP]
        for _ in range(8):
            reply = await self._ask(messages, tools)
            if not reply.calls:
                open_now = self._open(batch)
                if not open_now:
                    return
                messages += [
                    reply,
                    Message(
                        "user",
                        f"Still open: {', '.join(str(i + 1) for i in open_now)}. Use `try_it`, `correct_it` or `give_up`.",
                    ),
                ]
                continue
            answers = []
            for c in reply.calls:
                args = tidy_for(tools, c.name, c.args)
                wrong = bad_input(tools, c.name, args)
                said = (wrong, (b"!",)) if wrong else await self._handle(c.name, args, batch, tries)
                answers.append(Answer(c.id, *said))
            open_now = self._open(batch)
            messages += [
                reply,
                Message(
                    "tool",
                    f"Still open: {', '.join(str(i + 1) for i in open_now)}." if open_now else "",
                    answers=tuple(Answer(a.call, a.text, error=bool(a.images)) for a in answers),
                ),
            ]
            if not open_now:
                return

    def _open(self, batch: list[int]) -> list[int]:
        return [
            i
            for i in batch
            if (self.facts[i].status == "unknown" and not self.facts[i].why)
            or (self.facts[i].status == "contradicted" and not self.facts[i].truth and not self.facts[i].why)
        ]

    async def _handle(
        self, name: str, args: dict[str, Any], batch: list[int], tries: dict[int, int]
    ) -> tuple[str, tuple[bytes, ...]]:
        """The answer to one call. A second value that is not empty marks an error."""
        wrong = (b"!",)
        i = int(args.get("statement") or 0) - 1
        if i not in batch:
            return "There is no such statement in this group.", wrong
        fact = self.facts[i]
        if name == GIVE_UP.name:
            fact.why = str(args.get("why") or "no reason given")
            return "Left open.", ()
        if name == CORRECT.name and fact.status != "contradicted":
            return "No experiment has spoken against this statement yet. Use `try_it` first.", wrong
        if tries[i] >= 5:
            fact.why = fact.why or "five experiments did not settle it"
            return "This statement had its five tries. It stays open.", wrong
        tries[i] += 1
        try:
            e = await self.experiment(args.get("actions") or [], args.get("expect") or [])
        except ValueError as problem:
            return f"The experiment was not run: {problem}", wrong
        shown = f"What changed:\n{describe([], 1) if not e['changes'] else chr(10).join('- ' + c for c in e['changes'][:25])}\nAnswers: {'; '.join(a['text'][:300] for a in e['answers'])}\nNew broken rules: {'; '.join(e['new_problems']) or 'none'}"
        held = "\n".join(
            f"- {x['query']} {x['is']} {json.dumps(x['value'])}: {'holds' if x['holds'] else 'does NOT hold, it is ' + json.dumps(x['found'], default=str)[:300]}"
            for x in e["expect"]
        )
        if not e["ran"]:
            return f"An action was refused, so this says nothing yet.\n{shown}\n{held}", wrong
        if lost := [x["query"] for x in e["expect"] if x["lost"]]:
            return (
                f"This says nothing yet, because these queries found nothing: {'; '.join(lost)}. Check them against the data. To show that something is gone, compare a `length(...)`.\n{shown}\n{held}",
                wrong,
            )
        fact.evidence.append(e["id"])
        if name == CORRECT.name:
            if e["held"]:
                fact.truth = str(args.get("truth") or "")
                self.report("wrong", f"{fact.about}: {fact.claim} -> {fact.truth}")
                return f"Shown. The correction is kept.\n{held}", ()
            return f"The correction does not hold either.\n{shown}\n{held}", ()
        if fact.status == "contradicted":
            fact.held_since_failing = fact.held_since_failing + 1 if e["held"] else 0
            if fact.held_since_failing < 2:
                return (
                    f"Noted. This statement failed an experiment, so correct it with `correct_it`. If that experiment expected the wrong thing, show it with two others that hold.\n{shown}\n{held}",
                    (),
                )
        if e["held"] and (open_choices := self._untried(fact, e["actions"])):
            return (
                f"It holds so far, but not every choice was tried: {open_choices}. Try these too, several in one experiment if you like.\n{held}",
                (),
            )
        fact.status = "confirmed" if e["held"] else "contradicted"
        if e["held"]:
            self.report("right", f"{fact.about}: {fact.claim}")
            return f"Confirmed.\n{held}", ()
        return (
            f"This speaks against the statement.\n{shown}\n{held}\nIf the experiment tested the wrong thing, say what is true all the same. Call `correct_it` with what is true and a new experiment that shows it.",
            (),
        )

    def _untried(self, fact: Fact, actions: list[Any]) -> str:
        """Choices that no experiment for this statement has used yet, where an action has to be given one of a few."""
        if fact.matters < 4:
            return ""
        tools, missing = {t.name: t for t in self.product.offered_tools()}, []
        for a in actions:
            tool = tools.get(str(a.get("name")))
            for name in tool.required if tool else []:
                options = tool.params[name].get("enum", []) if tool else []
                if 1 < len(options) <= FEW and name in a.get("input", {}):
                    used = fact.tried.setdefault(f"{a['name']}.{name}", [])
                    used += [v for v in [a["input"][name]] if v not in used]
        for key, used in fact.tried.items():
            action, name = key.split(".", 1)
            missing += [f"{key} = {o}" for o in tools[action].params[name]["enum"] if o not in used]
        return ", ".join(missing)

    # Running experiments

    async def experiment(self, actions: list[Any], expect: list[Any]) -> dict[str, Any]:
        """Runs actions on a fresh copy and checks the expectations. The copy is thrown away."""
        queries = []
        for x in expect:
            try:
                queries.append((jmespath.compile(str(x["query"])), x))
            except Exception as e:
                raise ValueError(
                    f"the query `{x.get('query') if isinstance(x, dict) else x}` is not JMESPath ({str(e).splitlines()[0]})"
                ) from None
        if not queries or not actions:
            raise ValueError("it needs at least one action and one expectation")
        p, copy = (
            self.product,
            await self.product.copy(self.document, "learn"),
        )
        try:
            before, old = await p.see(copy), await self._problems(copy)
            now, made, answers = before, [], []
            for a in actions:
                name, given = str(a.get("name")), a.get("input") if isinstance(a.get("input"), dict) else {}
                r = await p.act(copy, name, _fill(given, made))
                then = await p.see(copy)
                changes = p.compare(now, then)
                made.append(next((c.key for c in changes if c.what == "added"), ""))
                answers.append({"ok": not r.error, "text": r.text, "data": r.data})
                if not r.error and name not in self.calls:
                    self.calls[name] = {
                        "args": _fill(given, made[:-1]),
                        "changes": [str(c) for c in changes],
                        "answer": r.text,
                    }
                now = then
            problems = await self._problems(copy)
        finally:
            await p.discard(copy)
        data = {
            "before": before,
            "after": now,
            "answers": answers,
            "problems": problems,
            "new_problems": [x for x in problems if x not in old],
        }
        data["data"] = dict(data)  # so that `data.after` means the same as `after`
        checked = []
        for q, x in queries:
            how, value = x.get("is", "=="), x.get("value")
            try:
                found = q.search(data)
                lost = found is None and value is not None
                holds = not lost and _compare(found, how, value)
            except Exception as e:  # a query that does not fit the data
                found, holds, lost = f"error: {e}", False, True
            checked.append(
                {"query": x["query"], "is": how, "value": value, "found": found, "holds": holds, "lost": lost}
            )
        # Refusal can be the point of an experiment. Then an expectation asks about `answers` or about nothing changing.
        ran = all(a["ok"] for a in answers) or any("answers" in str(x["query"]) for x in checked)
        e = {
            "id": f"e{len(self.experiments) + 1}",
            "actions": actions,
            "expect": checked,
            "held": all(x["holds"] for x in checked),
            "ran": ran,
            "changes": [str(c) for c in p.compare(before, now)],
            "answers": answers,
            "new_problems": data["new_problems"],
        }
        self.experiments.append(e)
        return e

    async def _problems(self, doc: str) -> list[str]:
        return [p for f in await self.product.check(doc) for p in f.problems]

    async def _try_the_rest(self) -> None:
        """Gets at least one real call of every action, because a wide look is worth more than a deep one."""
        missing = [t.name for t in self.product.offered_tools() if t.name not in self.calls]
        if not missing:
            return
        doc = outline(await self.product.see(self.document), self.config.product.id_key)
        messages = [
            Message(
                "user",
                f"The document:\n{doc}\n\nThese actions have not worked yet: {', '.join(missing)}. Call `try_it` once for each, with statement 0, input that should work, and the expectation that `answers[-1].ok` is true.",
            )
        ]
        for _ in range(2):
            reply = await self._ask(messages, [TRY])
            if not reply.calls:
                return
            answers = []
            for c in reply.calls:
                args = tidy_for([TRY], c.name, c.args)
                if wrong := bad_input([TRY], c.name, args):
                    answers.append(Answer(c.id, wrong, error=True))
                    continue
                try:
                    e = await self.experiment(args.get("actions") or [], args.get("expect") or [])
                    answers.append(Answer(c.id, "; ".join(a["text"][:300] for a in e["answers"])))
                except ValueError as problem:
                    answers.append(Answer(c.id, str(problem), error=True))
            missing = [m for m in missing if m not in self.calls]
            if not missing:
                return
            messages += [reply, Message("tool", f"Still missing: {', '.join(missing)}.", answers=tuple(answers))]


def _fill(value: Any, made: list[str]) -> Any:
    """Puts the ids that earlier actions made in the place of $1, $2 and so on."""
    if isinstance(value, dict):
        return {k: _fill(v, made) for k, v in value.items()}
    if isinstance(value, list):
        return [_fill(v, made) for v in value]
    if isinstance(value, str) and value[:1] == "$" and value[1:].isdigit() and 0 < int(value[1:]) <= len(made):
        return made[int(value[1:]) - 1]
    return value


def _compare(found: Any, how: str, value: Any) -> bool:
    if (
        isinstance(found, int | float)
        and isinstance(value, int | float)
        and not isinstance(found, bool)
        and not isinstance(value, bool)
    ):
        near = abs(found - value) < 1e-9 * max(1, abs(found), abs(value))
        return {
            "==": near,
            "!=": not near,
            "<": found < value and not near,
            "<=": found < value or near,
            ">": found > value and not near,
            ">=": found > value or near,
        }.get(how, False)
    if how in ("contains", "not contains"):
        inside = found is not None and (
            any(str(value) in str(x) for x in found) if isinstance(found, list) else str(value) in str(found)
        )
        return inside == (how == "contains")
    return found == value if how == "==" else found != value if how == "!=" else False


def fingerprint(product: Product) -> str:
    """Changes when the product's actions or docs change, so that old facts can be told from current ones."""
    parts = [[t.name, t.description, t.schema] for t in product.offered_tools()], doc_files(product.config)
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:16]


def save(product: Product, result: Learned) -> str:
    """Writes what was learned: facts.json for the AI, experiments.json as the evidence, and facts.md for people."""
    path = facts_file(product.config)
    path.parent.mkdir(parents=True, exist_ok=True)
    facts = [f.__dict__ for f in result.facts]
    head = {
        "product": fingerprint(product),
        "model": result.model,
        "cost": round(result.cost, 6),
        "seconds": round(result.seconds, 1),
        "experiments": len(result.experiments),
        "stopped": result.stopped or None,
    }
    path.write_text(
        json.dumps({**head, "facts": facts, "calls": result.calls}, ensure_ascii=False, indent=1), encoding="utf8"
    )
    (path.parent / "experiments.json").write_text(
        json.dumps(result.experiments, ensure_ascii=False, indent=1), encoding="utf8"
    )
    path.with_suffix(".md").write_text(readable(result), encoding="utf8")
    return str(path)


def readable(result: Learned) -> str:
    out = [
        "# What was learned about the product",
        "",
        f"{len(result.experiments)} experiments with {result.model}, ${result.cost:.2f}. Each fact names the experiments in `experiments.json` that show it.",
        "",
    ]
    for status, title in (
        ("contradicted", "The docs or the guess were wrong"),
        ("confirmed", "Confirmed"),
        ("unknown", "Open"),
    ):
        rows = [f for f in result.facts if f.status == status]
        if rows:
            out += [f"## {title}", ""]
            for f in rows:
                tail = f" ({', '.join(f.evidence)})" if f.evidence else ""
                said = "The docs say" if f.source == "docs" else "Guess"
                out.append(
                    f"- **{f.about}**: {f.truth or '(no correction found)'} {said}: {f.claim}{tail}"
                    if status == "contradicted"
                    else f"- **{f.about}**: {f.claim}{tail}" + (f" Open because {f.why}." if f.why else "")
                )
            out.append("")
    return "\n".join(out)


async def learn(
    product: Product, model: Model, document: str, purse: Purse, minutes: float = 30, report: Report | None = None
) -> Learned:
    """Learns the product and saves the facts. The real document is only copied."""
    before = await product.save(document)
    result = await Learner(product, model, document, purse, minutes, report).run()
    if await product.save(document) != before:
        raise ProductError("The real document changed while learning.", "run `harness check`")
    save(product, result)
    return result
