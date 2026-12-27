"""`harness check`: finds mistakes in the setup before a person using the product does."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

from .connect import Tool
from .errors import HarnessError
from .knowledge import doc_files
from .models import Message, Purse, connect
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
    draft = await p.copy(document, f"{document}-check")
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


async def check_model(product: Product, name: str = "default") -> AsyncIterator[Line]:
    """Asks the AI model for one small action and one look at a picture. This costs a little money."""
    if name not in product.config.models:
        yield Line(False, f"models.{name} is not in the config")
        return
    try:
        model = connect(product.config.models[name])
        purse = Purse(0.25)
        ping = Tool(
            "report_word",
            "Report a word.",
            {"type": "object", "properties": {"word": {"type": "string"}}, "required": ["word"]},
        )
        reply = await model.ask(
            "You test a connection.", [Message("user", "Call report_word with the word ready.")], [ping], purse
        )
        yield Line(
            bool(reply.message.calls) and reply.message.calls[0].args.get("word") == "ready",
            f"{model.name} answers and calls tools",
            f"${purse.spent:.4f}",
        )
        if model.sees_images:
            from struct import pack
            from zlib import compress, crc32

            def part(kind: bytes, data: bytes) -> bytes:
                return pack(">I", len(data)) + kind + data + pack(">I", crc32(kind + data))

            red = (
                b"\x89PNG\r\n\x1a\n"
                + part(b"IHDR", pack(">IIBBBBB", 64, 64, 8, 2, 0, 0, 0))
                + part(b"IDAT", compress((b"\0" + b"\xff\0\0" * 64) * 64))
                + part(b"IEND", b"")
            )
            reply = await model.ask(
                "You test a connection.",
                [Message("user", "Which colour is this picture? Answer with one word.", (red,))],
                [],
                purse,
            )
            yield Line(
                "red" in reply.message.text.lower(), f"{model.name} sees pictures", f"${purse.spent:.4f} in total"
            )
        else:
            yield Line(None, f"{model.name} is set to work without pictures", "it gets written descriptions")
    except HarnessError as e:
        yield Line(False, f"models.{name}", str(e))
