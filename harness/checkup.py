"""`harness check`: finds mistakes in the setup before a person using the product does."""

from __future__ import annotations

import time
from collections.abc import AsyncIterator
from dataclasses import dataclass
from struct import pack
from typing import Any
from zlib import compress, crc32

from .connect import Tool
from .errors import HarnessError
from .knowledge import DOCS_IN_FULL, doc_files
from .models import Answer, Message, Purse, connect
from .product import Product


@dataclass(frozen=True)
class Line:
    ok: bool | None  # None: a note that needs no action
    what: str
    detail: str = ""


async def checkup(product: Product, document: str) -> AsyncIterator[Line]:
    """Tries out everything the harness relies on. The real document is only read."""
    p = product
    yield Line(True, "The product answers", f"{len(p.link.tools)} tools, {len(p.config.offered)} offered to the AI")
    yield Line(
        None,
        "Found in the product",
        ", ".join(
            f"{k}: {v}"
            for k, v in (
                ("copy", p.copy_with),
                ("save", p.save_with),
                ("restore", p.restore_with),
                ("discard", p.discard_with),
                ("picture", p.picture_with),
            )
            if v
        ),
    )
    original = await p.save(document)
    draft = await p.copy(document, "check")
    try:
        yield Line(await p.save(draft) == original, "A draft starts as an exact copy")
        seen, picture = await p.see(draft), await p.picture(draft)
        yield Line(
            not isinstance(seen, str),
            "The document can be read as data",
            "" if not isinstance(seen, str) else "it is plain text, so changes can only be shown as a whole",
        )
        changed, tried = await _change_something(p, draft, seen)
        if changed:
            yield Line(await p.save(document) == original, "Work on a draft leaves the real document alone")
            if picture:
                yield Line(await p.picture(draft) != picture, "The picture follows the data", f"after `{tried}`")
        else:
            yield Line(None, "No action could be tried without knowing the product", "`harness learn` tries them all")
        await p.restore(draft, original)
        yield Line(
            await p.save(draft) == original and await p.see(draft) == seen,
            "Restoring brings back exactly what was there",
        )
        if picture:
            yield Line(await p.picture(draft) == picture, "The same document gives the same picture")
        else:
            yield Line(None, "The product has no picture", "the harness will compare data only")
        if p.config.checks:
            yield Line(await p.check(draft) == await p.check(draft), "The rule checker gives the same answer twice")
        else:
            yield Line(None, "No rule checker is set", "the harness can then only compare the result with the request")
        silent = [t.name for t in p.offered_tools() if not (await p.act(draft, t.name, {"no_such_input": 1})).error]
        yield Line(not silent, "Bad input gives an error", f"not from: {', '.join(silent)}" if silent else "")
        yield Line(await p.save(draft) == original, "Refused input changes nothing")
    finally:
        await p.discard(draft)
    yield Line(await p.save(document) == original, "The real document is untouched")
    docs = doc_files(p.config)
    yield Line(
        None if not docs else True, "Docs", f"{len(docs)} files" if docs else "none are named under knowledge.docs"
    )


async def _change_something(p: Product, draft: str, seen: Any) -> tuple[bool, str]:
    """Tries simple input that fits an action's description until one changes the draft."""
    before, ids = await p.save(draft), _ids(seen, p.config.product.id_key)
    for tool in p.offered_tools():
        for value in ids[:6] or [""]:
            args = _guess(tool, value)
            if args is not None and not (await p.act(draft, tool.name, args)).error and await p.save(draft) != before:
                return True, tool.name
    return False, ""


def _guess(tool: Tool, object_id: str) -> dict[str, Any] | None:
    out: dict[str, Any] = {}
    for name in tool.required:
        spec = tool.params[name]
        if "enum" in spec:
            out[name] = spec["enum"][0]
        elif spec.get("type") in ("number", "integer"):
            out[name] = 100
        elif spec.get("type") == "boolean":
            out[name] = True
        elif spec.get("type") == "string" and object_id:
            out[name] = object_id
        else:
            return None
    return out


def _ids(doc: Any, key: str) -> list[str]:
    if isinstance(doc, dict):
        return ([str(doc[key])] if key in doc else []) + [i for v in doc.values() for i in _ids(v, key)]
    return [i for v in doc for i in _ids(v, key)] if isinstance(doc, list) else []


WORD = Tool(
    "report_word",
    "Report a word.",
    {"type": "object", "properties": {"word": {"type": "string"}}, "required": ["word"]},
)


async def check_model(product: Product, name: str = "default") -> AsyncIterator[Line]:
    """Asks the AI model for the things the harness needs from it: a tool call, going on from a tool's answer, a prompt as
    long as the real one, and a look at a picture. This costs a little money, or some time with a model on this machine."""
    if name not in product.config.models:
        yield Line(False, f"models.{name} is not in the config")
        return
    try:
        model = connect(product.config.models[name])
        purse, start = Purse(0.5), time.monotonic()

        def cost() -> str:
            return f"{time.monotonic() - start:.0f} s, ${purse.spent:.4f} so far"

        talk = [Message("user", "Call report_word with the word ready.")]
        reply = await model.ask("You test a connection.", talk, [WORD], purse)
        calls = reply.message.calls
        works = bool(calls) and calls[0].args.get("word") == "ready"
        yield Line(works, f"{model.name} answers and calls tools", cost())
        if works:
            talk += [
                reply.message,
                Message("tool", answers=tuple(Answer(c.id, "Noted. The receipt number is 7391.") for c in calls)),
            ]
            talk.append(Message("user", "What is the receipt number? Answer with the number only."))
            reply = await model.ask("You test a connection.", talk, [WORD], purse)
            yield Line("7391" in reply.message.text, "It goes on from a tool's answer", cost())

        docs = "\n\n".join(doc_files(product.config).values())[:DOCS_IN_FULL]
        system = f"The code word is MARIGOLD.\n\n{docs}"
        tools = [WORD, *product.offered_tools()]
        reply = await model.ask(
            system, [Message("user", "Call report_word with the code word from the first line.")], tools, purse
        )
        said = reply.message.text + "".join(str(c.args) for c in reply.message.calls)
        whole = "marigold" in said.lower()
        size = reply.usage.input + reply.usage.cache_read + reply.usage.cache_write
        fix = (
            ""
            if whole
            else ". The server may cut long prompts. For Ollama, start it with OLLAMA_CONTEXT_LENGTH=24576 or more"
        )
        yield Line(whole, "It keeps the start of a prompt with all docs and actions", f"{size} tokens, {cost()}{fix}")

        if model.sees_images:
            picture = Message("user", "Which colour is this picture? Answer with one word.", (_red(),))
            reply = await model.ask("You test a connection.", [picture], [], purse)
            yield Line("red" in reply.message.text.lower(), "It sees pictures", cost())
        else:
            yield Line(
                None,
                "It is set to work without pictures",
                "it gets written descriptions. `sees_images: true` changes that",
            )
        await model.close()
    except HarnessError as e:
        yield Line(False, f"models.{name}", str(e))


def _red() -> bytes:
    """A small red picture."""

    def part(kind: bytes, data: bytes) -> bytes:
        return pack(">I", len(data)) + kind + data + pack(">I", crc32(kind + data))

    head = part(b"IHDR", pack(">IIBBBBB", 64, 64, 8, 2, 0, 0, 0))
    return b"\x89PNG\r\n\x1a\n" + head + part(b"IDAT", compress((b"\0" + b"\xff\0\0" * 64) * 64)) + part(b"IEND", b"")
