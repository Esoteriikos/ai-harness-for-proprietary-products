"""Drafts. The AI only ever changes a draft. The real document changes when a draft is accepted, and that can be undone."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .changes import Change
from .connect import Result
from .errors import ConflictError, HarnessError, ProductError
from .product import Product
from .store import Store


@dataclass(frozen=True)
class Step:
    """One action on a draft and what it did."""

    result: Result
    changes: list[Change]


class Draft:
    def __init__(self, product: Product, store: Store, session: str, document: str, copy: str, base: str) -> None:
        self.product, self.store, self.session = product, store, session
        self.document, self.copy, self.base = document, copy, base

    @classmethod
    async def open(cls, product: Product, store: Store, document: str, request: str) -> Draft:
        await recover(product, store)
        base = await product.save(document)
        copy = await product.copy(document, "draft")
        if await product.save(copy) != base:
            await product.discard(copy)
            raise ProductError("A new copy differs from the document it was made from.", "run `harness check`")
        return cls(product, store, store.start(document, copy, request, base), document, copy, base)

    @classmethod
    async def resume(cls, product: Product, store: Store, session: str) -> Draft:
        """Opens a draft again after a stop. The draft goes back to the last finished step."""
        await recover(product, store)
        row = store.session(session)
        if not row:
            raise HarnessError(f"There is no session `{session}`.", "list them with `harness sessions`")
        if row["status"] not in ("working", "ready", "stopped"):
            raise HarnessError(f"Session `{session}` is {row['status']}, so there is nothing to go on with.")
        text = store.last_draft(session) or row["base"]
        try:
            await product.restore(row["draft"], text)
            copy = row["draft"]
        except ProductError:  # the copy is gone, for example because the product was restarted
            copy = await product.copy(row["document"], "draft")
            await product.restore(copy, text)
            store.update(session, draft=copy)
        return cls(product, store, session, row["document"], copy, row["base"])

    async def act(self, name: str, args: dict[str, Any]) -> Step:
        before = await self.product.see(self.copy)
        result = await self.product.act(self.copy, name, args)
        changes = self.product.compare(before, await self.product.see(self.copy))
        self.store.step(
            self.session,
            "action",
            {
                "name": name,
                "args": args,
                "answer": result.text,
                "error": result.error,
                "changes": [str(c) for c in changes],
            },
            await self.save(),
        )
        return Step(result, changes)

    async def save(self) -> str:
        return await self.product.save(self.copy)

    async def go_back(self, text: str) -> None:
        """Puts the draft back to an earlier state."""
        await self.product.restore(self.copy, text)
        self.store.step(self.session, "went back", {}, text)

    async def changes(self) -> list[Change]:
        """Everything that differs from the real document as it was when the draft was made."""
        probe = await self.product.copy(self.document, "base")
        try:
            await self.product.restore(probe, self.base)
            return self.product.compare(await self.product.see(probe), await self.product.see(self.copy))
        finally:
            await self.product.discard(probe)

    async def accept(self) -> str:
        """Writes the draft into the real document. Returns the id that `undo` takes."""
        after = await self.save()
        if await self.product.save(self.document) != self.base:
            raise ConflictError(
                f"`{self.document}` was changed after this draft was made, so accepting would lose that change.",
                "ask again, so that a new draft starts from the new version",
            )
        key = self.store.accept(self.session, self.document, self.base, after)
        await _write(self.product, self.store, key, self.document, after, self.base, "done")
        self.store.update(self.session, status="accepted")
        await self.product.discard(self.copy)
        return key

    async def reject(self) -> None:
        """Throws the draft away. The real document was never touched."""
        await self.product.discard(self.copy)
        self.store.update(self.session, status="rejected")


async def undo(product: Product, store: Store, document: str, interrupted: bool = False) -> str:
    """Takes back the newest accepted change that is still in place, exactly. Returns its id.

    With `interrupted`, puts back the version from before a write that was cut off, whatever the document holds now.
    """
    if interrupted:
        cut = next((r for r in store.accepted(document) if r["status"] == "unsure"), None)
        if not cut:
            raise HarnessError(f"No write to `{document}` was cut off.")
        await _write(product, store, cut["id"], document, cut["before"], await product.save(document), "undone")
        return str(cut["id"])
    await recover(product, store)
    row = next((r for r in store.accepted(document) if r["status"] == "done"), None)
    if not row:
        raise HarnessError(f"There is no accepted change to undo in `{document}`.")
    if await product.save(document) != row["after"]:
        raise ConflictError(
            f"`{document}` was changed after the harness changed it, so undoing would lose that later change.",
            "undo the later change first",
        )
    store.mark(row["id"], "undoing")
    await _write(product, store, row["id"], document, row["before"], row["after"], "undone")
    store.update(row["session"], status="undone")
    return str(row["id"])


async def _write(product: Product, store: Store, key: str, document: str, text: str, old: str, status: str) -> None:
    """Writes a document and reads it back. When it is not exactly the same, the old one returns."""
    problem = ""
    try:
        await product.restore(document, text)
        if await product.save(document) == text:
            store.mark(key, status)
            return
        problem = "the product did not store exactly what it was given"
    except ProductError as e:
        problem = e.message
    await product.restore(document, old)
    store.mark(key, "undone" if status == "done" else "done")
    raise ProductError(f"`{document}` was not changed: {problem}.", "run `harness check`")


async def recover(product: Product, store: Store) -> None:
    """Settles a write that was cut off by a crash. A document that holds neither the old nor the new version may have
    been edited by a person since, so it is left as it is and the person decides."""
    for row in store.accepted():
        if row["status"] not in ("writing", "undoing"):
            continue
        now = await product.save(row["document"])
        if now == row["after"]:
            store.mark(row["id"], "done")
        elif now == row["before"]:
            store.mark(row["id"], "undone")
        else:
            store.mark(row["id"], "unsure")
            raise ConflictError(
                f"The harness stopped while it was writing `{row['document']}`, and the document is now neither the old nor the new version. It was left as it is.",
                f"look at it. To put back the version from before that change: harness undo --interrupted --document {row['document']}",
            )
