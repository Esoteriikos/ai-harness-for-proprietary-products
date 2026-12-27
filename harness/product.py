"""A connected product: reading, changing, checking, picturing, copying and restoring its documents."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from typing import Any

import jsonschema

from .changes import Change, compare
from .config import Check, Config
from .connect import Connection, Result, Tool, connection
from .errors import ProductError

COPY = ("copy", "duplicate", "clone", "fork")
SAVE = ("save", "export", "dump", "serialize", "snapshot")
RESTORE = ("restore", "load", "import", "replace", "revert")
DISCARD = ("discard", "delete", "remove", "drop")
LIST = ("list", "all")
PICTURE = ("export_image", "render_image", "get_image", "screenshot", "render", "draw", "picture", "preview")


@dataclass(frozen=True)
class Finding:
    """What one check said about a document."""

    check: str
    ok: bool
    must_pass: bool
    problems: tuple[str, ...]

    def __str__(self) -> str:
        return f"{self.check}: " + ("fine" if self.ok else "; ".join(self.problems))


class Product:
    """The product behind a config. Use it with `async with`."""

    def __init__(self, config: Config, link: Connection | None = None) -> None:
        self.config = config
        self.link = link or connection(config)
        self.param = ""
        self.copy_with = self.save_with = self.restore_with = self.discard_with = self.list_with = self.picture_with = (
            ""
        )
        self._restore_text = ""

    async def __aenter__(self) -> Product:
        await self.link.open()
        try:
            self._resolve()
        except BaseException:
            await self.link.close()
            raise
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.link.close()

    # What the config leaves out is found by name.

    def tool(self, name: str, setting: str) -> Tool:
        if name not in self.link.tools:
            raise ProductError(
                f"product.{setting}: the product has no `{name}`.", f"it has: {', '.join(sorted(self.link.tools))}"
            )
        return self.link.tools[name]

    def _resolve(self) -> None:
        p = self.config.product
        see = self.tool(p.see, "see")
        for name in p.actions:
            self.tool(name, "actions")
        for name in p.helpers:
            self.tool(name, "helpers")
        for c in self.config.checks:
            self.tool(c.run, "check")
        self.param = p.document_param or self._find_param(see)
        for name in [p.see, *self.config.offered, *(c.run for c in self.config.checks)]:
            if self.param not in self.link.tools[name].params:
                raise ProductError(
                    f"`{name}` has no input `{self.param}`, so it cannot be pointed at a draft.",
                    "set product.document_param to the input that names the document",
                )
        d = p.draft
        self.copy_with = self._role(d and d.copy_with, "draft.copy", COPY)
        self.save_with = self._role(d and d.save, "draft.save", SAVE)
        self.restore_with = self._role(d and d.restore, "draft.restore", RESTORE)
        self.discard_with = self._role(d and d.discard, "draft.discard", DISCARD)
        self.list_with = self._role(None, "", LIST)
        self.picture_with = self.tool(p.picture, "picture").name if p.picture else self._picture()
        if d and d.how == "snapshot":
            self.copy_with = ""
        if not (self.save_with and self.restore_with):
            raise ProductError(
                "The product offers no way to save and restore a document that the harness could find.",
                "name both in the config, as `draft: { save: ..., restore: ... }`",
            )
        rest = [k for k in self.link.tools[self.restore_with].required if k != self.param]
        if len(rest) != 1:
            raise ProductError(
                f"`{self.restore_with}` should take the document and its saved text, but it needs {', '.join(rest) or 'nothing else'}."
            )
        self._restore_text = rest[0]

    def _find_param(self, see: Tool) -> str:
        both = [k for k in see.params if all(k in self.link.tools[a].params for a in self.config.product.actions)]
        if not both:
            raise ProductError(
                f"`{see.name}` and the actions share no input that names the document.", "set product.document_param"
            )
        return next((k for k in both if k in see.required), both[0])

    def _role(self, named: str | None, setting: str, verbs: tuple[str, ...]) -> str:
        """The tool named in the config, or the one called like `see` with another verb: get_x -> copy_x."""
        if named:
            return self.tool(named, setting).name
        words = _words(self.config.product.see)
        nouns = {"_".join(words[1:]) or words[0], "document"}
        by_words = {"_".join(_words(n)): n for n in self.link.tools}
        for verb in verbs:
            for noun in sorted(nouns):
                for guess in (f"{verb}_{noun}", f"{noun}_{verb}", f"{verb}_{noun}s"):
                    if guess in by_words and by_words[guess] not in self.config.offered:
                        return by_words[guess]
        return ""

    def _picture(self) -> str:
        noun = "_".join(_words(self.config.product.see)[1:])
        by_words = {"_".join(_words(n)): n for n in self.link.tools}
        return next((by_words[g] for v in PICTURE for g in (v, f"{v}_{noun}", f"{noun}_{v}") if g in by_words), "")

    # What the harness does with a document.

    async def _need(self, name: str, args: dict[str, Any]) -> Result:
        r = await self.link.call(name, args)
        if r.error:
            raise ProductError(f"`{name}` failed: {r.text}")
        return r

    async def documents(self) -> list[str]:
        if not self.list_with:
            return []
        data = (await self._need(self.list_with, {})).data
        items = (
            data
            if isinstance(data, list)
            else next((v for v in data.values() if isinstance(v, list)), [])
            if isinstance(data, dict)
            else []
        )
        return [
            str(i.get(self.param) or i.get(self.config.product.id_key)) if isinstance(i, dict) else str(i)
            for i in items
        ]

    async def default_document(self) -> str:
        if self.config.product.document:
            return self.config.product.document
        known = await self.documents()
        if len(known) == 1:
            return known[0]
        raise ProductError(
            "Which document should be used?",
            f"add `document:` under `product:`, or --document{'. There are: ' + ', '.join(known[:20]) if known else ''}",
        )

    async def see(self, doc: str) -> Any:
        r = await self._need(self.config.product.see, {self.param: doc})
        return r.data if r.data is not None else r.text

    async def picture(self, doc: str) -> bytes | None:
        if not self.picture_with:
            return None
        r = await self._need(self.picture_with, {self.param: doc})
        if not r.images:
            raise ProductError(f"`{self.picture_with}` returned no picture.")
        return r.images[0]

    async def save(self, doc: str) -> str:
        return (await self._need(self.save_with, {self.param: doc})).text

    async def restore(self, doc: str, text: str) -> None:
        await self._need(self.restore_with, {self.param: doc, self._restore_text: text})

    async def copy(self, doc: str, purpose: str) -> str:
        """A separate copy of a document. Returns its id, which no other document has."""
        if not self.copy_with:
            name = f"{doc[:40]}-{purpose}-{uuid.uuid4().hex[:10]}"
            await self.restore(name, await self.save(doc))
            return name
        r = await self._need(self.copy_with, {self.param: doc})
        d = r.data
        new = (
            d
            if isinstance(d, str)
            else d.get(self.param) or d.get(self.config.product.id_key)
            if isinstance(d, dict)
            else r.text.strip()
        )
        if not isinstance(new, str) or not new or new == doc:
            raise ProductError(f"`{self.copy_with}` did not answer with the id of a new copy: {r.text[:200]}")
        return new

    async def discard(self, doc: str) -> None:
        if self.discard_with:
            await self.link.call(self.discard_with, {self.param: doc})

    async def act(self, doc: str, name: str, args: dict[str, Any]) -> Result:
        """Runs one action on a document. Refuses what the config does not list or the product does not describe."""
        if name not in self.config.offered:
            return Result.of(f"There is no action `{name}`. There are: {', '.join(self.config.offered)}.", error=True)
        if self.param in args:
            return Result.of(f"Leave out `{self.param}`. Every action works on the draft.", error=True)
        full = {**args, self.param: doc}
        wrong = [_plain(e) for e in jsonschema.Draft202012Validator(self.link.tools[name].schema).iter_errors(full)]
        if wrong:
            return Result.of(f"`{name}` was not run: {'; '.join(wrong[:5])}.", error=True)
        return await self.link.call(name, full)

    async def check(self, doc: str) -> list[Finding]:
        return [self._finding(c, await self._need(c.run, {self.param: doc})) for c in self.config.checks]

    def _finding(self, c: Check, r: Result) -> Finding:
        if c.warn_above is not None:
            value = next((v for v in _numbers(r.data if r.data is not None else r.text)), None)
            if value is None:
                raise ProductError(f"`{c.run}` should answer with a number, but it said: {r.text[:200]}")
            high = value > c.warn_above
            return Finding(c.run, not high, False, (f"{value:g} is above {c.warn_above:g}",) if high else ())
        problems = read_problems(r)
        return Finding(c.run, not problems, True, tuple(problems))

    def offered_tools(self) -> list[Tool]:
        """The actions as the AI sees them, without the input that names the document."""
        out = []
        for name in self.config.offered:
            t = self.link.tools[name]
            schema = {**t.schema, "properties": {k: v for k, v in t.params.items() if k != self.param}}
            schema["required"] = [k for k in t.required if k != self.param]
            schema.pop("$schema", None)
            out.append(Tool(name, t.description, schema))
        return out

    def compare(self, before: Any, after: Any) -> list[Change]:
        return compare(before, after, self.config.product.id_key)


def _words(name: str) -> list[str]:
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name).lower().replace("-", "_").replace(".", "_").split("_")


def _plain(e: jsonschema.ValidationError) -> str:
    where = ".".join(str(p) for p in e.absolute_path)
    return f"{where}: {e.message}" if where else e.message


def _numbers(data: Any) -> list[float]:
    if isinstance(data, bool):
        return []
    if isinstance(data, int | float):
        return [float(data)]
    if isinstance(data, dict):
        return [n for v in data.values() for n in _numbers(v)]
    if isinstance(data, list):
        return [n for v in data for n in _numbers(v)]
    return [float(m) for m in re.findall(r"-?\d+(?:\.\d+)?", data)] if isinstance(data, str) else []


def read_problems(r: Result) -> list[str]:
    """The problems in a checker's answer. An empty list means that the document passed.

    Understands a list of problems, an object that holds one, and a plain yes or no.
    """
    data = r.data
    if isinstance(data, dict):
        lists = [v for v in data.values() if isinstance(v, list)]
        found = [_problem(p) for v in lists for p in v]
        said = next((data[k] for k in ("ok", "valid", "passed", "success") if isinstance(data.get(k), bool)), None)
        if said is None and not lists:
            raise ProductError(
                f"The answer of the checker cannot be read: {r.text[:200]}",
                "let it answer with a list of problems, or with { ok: true }",
            )
        return found or ([] if said is not False else [r.text])
    if isinstance(data, list):
        return [_problem(p) for p in data]
    if isinstance(data, bool):
        return [] if data else ["the check failed"]
    text = r.text.strip()
    return [] if not text or text.lower() in ("ok", "valid", "pass", "passed", "none") else [text]


def _problem(p: Any) -> str:
    if isinstance(p, dict):
        message = next((str(p[k]) for k in ("message", "text", "description", "detail") if p.get(k)), "")
        code = next((str(p[k]) for k in ("rule", "code", "id", "name", "type") if p.get(k)), "")
        return f"{code}: {message}" if code and message else message or code or str(p)
    return str(p)
