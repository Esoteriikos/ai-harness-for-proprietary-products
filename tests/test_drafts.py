"""Drafts and undo under thousands of random edits, crashes and late changes."""

from __future__ import annotations

import random
from collections.abc import Callable
from typing import Any

import pytest

from harness.draft import Draft, recover, undo
from harness.errors import ConflictError, HarnessError, ProductError
from harness.product import Product
from harness.store import Store

from .conftest import run


def random_radio(rng: random.Random, doc: Any) -> tuple[str, dict[str, Any]]:
    ids = [s["id"] for s in doc["slots"]] + ["s99"]
    return rng.choice(
        [
            (
                "add_slot",
                {
                    "name": rng.choice(["Talk", 'Quote " \\ é', "雨"]),
                    "start": rng.randint(-5, 200),
                    "length": rng.randint(0, 40),
                },
            ),
            ("move_slot", {"slot": rng.choice(ids), "by": rng.randint(-60, 60)}),
            ("drop_slot", {"slot": rng.choice(ids)}),
            ("rename_slot", {"slot": rng.choice(ids), "name": rng.choice(["A", "b\nc", ""])}),
            ("move_slot", {"slot": rng.choice(ids), "by": "far"}),
        ]
    )


def random_plan(rng: random.Random, doc: Any) -> tuple[str, dict[str, Any]]:
    def one(kind: str) -> str:
        return rng.choice([o["id"] for o in doc[kind]] or ["x1"])

    def step(low: int, high: int) -> int:
        return rng.randint(low, high) * 10

    side = rng.choice("NESW")
    return rng.choice(
        [
            (
                "add_room",
                {
                    "kind": rng.choice(["bed", "bath", "hall"]),
                    "x": step(-50, 100),
                    "y": step(-50, 100),
                    "width": step(5, 50),
                    "height": step(5, 50),
                    "name": rng.choice(["A", 'B "c"', "é"]),
                },
            ),
            ("move_room", {"room": one("rooms"), "x": step(-50, 100), "y": step(-50, 100)}),
            ("resize_room", {"room": one("rooms"), "width": step(5, 60)}),
            ("move_wall", {"room": one("rooms"), "side": side, "by": step(-20, 20)}),
            ("remove_room", {"room": one("rooms")}),
            ("add_door", {"room": one("rooms"), "to": rng.choice([one("rooms"), "out"]), "side": side}),
            ("change_door", {"door": one("doors"), "offset": step(-10, 40)}),
            ("add_window", {"room": one("rooms"), "side": side}),
            ("remove_window", {"window": one("windows")}),
            ("add_furniture", {"room": one("rooms"), "kind": "table", "x": step(-5, 40), "y": step(-5, 40)}),
            ("move_furniture", {"item": one("furniture"), "turn": rng.choice([0, 90, 45])}),
            ("place_next_to", {"next_to": one("rooms"), "side": side, "kind": "study", "width": 200, "height": 300}),
        ]
    )


async def many_edits(
    config: Any, choose: Callable[[random.Random, Any], tuple[str, dict[str, Any]]], rounds: int, edits: int, seed: int
) -> int:
    """Edits drafts at random, accepts some of them, and undoes everything. Returns how many edits took effect."""
    rng, store, effective = random.Random(seed), Store(":memory:"), 0
    async with Product(config) as p:
        doc = config.product.document
        history = [await p.save(doc)]
        for n in range(rounds):
            draft = await Draft.open(p, store, doc, f"round {n}")
            states = [await draft.save()]
            for _ in range(edits):
                before = states[-1]
                step = await draft.act(*choose(rng, await p.see(draft.copy)))
                now = await draft.save()
                assert bool(step.changes) or now == before, "a change went unreported"
                if step.result.error:
                    assert now == before, "a refused action changed the draft"
                effective += now != before
                states.append(now)
                if rng.random() < 0.05:
                    states.append(rng.choice(states))
                    await draft.go_back(states[-1])
                    assert await draft.save() == states[-1]
            assert await p.save(doc) == history[-1], "work on a draft reached the real document"
            if rng.random() < 0.6:
                await draft.accept()
                history.append(states[-1])
                assert await p.save(doc) == states[-1]
            else:
                await draft.reject()
            if len(history) > 1 and rng.random() < 0.3:
                await undo(p, store, doc)
                history.pop()
                assert await p.save(doc) == history[-1], "undo was not exact"
        while len(history) > 1:
            await undo(p, store, doc)
            history.pop()
            assert await p.save(doc) == history[-1], "undo was not exact"
        with pytest.raises(HarnessError, match="no accepted change"):
            await undo(p, store, doc)
        left = await p.documents()
        assert left in ([], ["demo"]), "drafts were left behind"
    return effective


@pytest.mark.parametrize("seed", range(4))
def test_thousands_of_random_edits_to_a_python_product(radio: Any, seed: int) -> None:
    assert run(many_edits(radio, random_radio, rounds=25, edits=40, seed=seed)) > 400


@pytest.mark.parametrize("seed", range(4))
def test_thousands_of_random_edits_to_an_mcp_product(planner: Any, seed: int) -> None:
    assert run(many_edits(planner(), random_plan, rounds=10, edits=50, seed=seed)) > 150


def test_accepting_refuses_when_the_real_document_changed(radio: Any) -> None:
    async def go() -> None:
        store = Store(":memory:")
        async with Product(radio) as p:
            draft = await Draft.open(p, store, "monday", "x")
            await draft.act("drop_slot", {"slot": "s1"})
            await p.act("monday", "rename_slot", {"slot": "s2", "name": "Changed by a person"})
            theirs = await p.save("monday")
            with pytest.raises(ConflictError, match="was changed after this draft"):
                await draft.accept()
            assert await p.save("monday") == theirs

    run(go())


def test_undo_refuses_when_someone_changed_the_result(radio: Any) -> None:
    async def go() -> None:
        store = Store(":memory:")
        async with Product(radio) as p:
            draft = await Draft.open(p, store, "monday", "x")
            await draft.act("drop_slot", {"slot": "s1"})
            await draft.accept()
            await p.act("monday", "rename_slot", {"slot": "s2", "name": "Later"})
            with pytest.raises(ConflictError, match="undoing would lose"):
                await undo(p, store, "monday")

    run(go())


@pytest.mark.parametrize("when", ["before", "after"])
@pytest.mark.parametrize("what", ["accept", "undo"])
def test_a_crash_during_a_write_leaves_the_old_or_the_new_document(radio: Any, what: str, when: str) -> None:
    class Crash(BaseException):
        pass

    async def go() -> None:
        store = Store(":memory:")
        async with Product(radio) as p:
            old = await p.save("monday")
            draft = await Draft.open(p, store, "monday", "x")
            await draft.act("drop_slot", {"slot": "s1"})
            new = await draft.save()
            if what == "undo":
                await draft.accept()
            real = p.restore

            async def crash(doc: str, text: str) -> None:
                if when == "after":
                    await real(doc, text)
                raise Crash

            p.restore = crash  # type: ignore[method-assign]
            with pytest.raises(Crash):
                await (draft.accept() if what == "accept" else undo(p, store, "monday"))
            p.restore = real  # type: ignore[method-assign]
            await recover(p, store)
            assert await p.save("monday") in (old, new)
            assert store.accepted()[0]["status"] in ("done", "undone")
            assert (await p.save("monday") == new) == (store.accepted()[0]["status"] == "done")

    run(go())


def test_an_edit_after_a_crash_is_not_erased(radio: Any) -> None:
    """After a cut-off write the document may hold a person's work. It stays, and the old version can still be had."""

    async def go() -> None:
        store = Store(":memory:")
        async with Product(radio) as p:
            old = await p.save("monday")
            draft = await Draft.open(p, store, "monday", "x")
            await draft.act("drop_slot", {"slot": "s1"})
            store.accept(draft.session, "monday", old, await draft.save())  # the crash came right after this
            await p.act("monday", "rename_slot", {"slot": "s2", "name": "A person's work"})
            theirs = await p.save("monday")
            with pytest.raises(ConflictError, match="left as it is"):
                await Draft.open(p, store, "monday", "y")
            assert await p.save("monday") == theirs
            await (await Draft.open(p, store, "monday", "z")).reject()  # said once, then work can go on
            assert await p.save("monday") == theirs
            await undo(p, store, "monday", interrupted=True)
            assert await p.save("monday") == old

    run(go())


def test_drafts_never_touch_documents_with_similar_names(planner: Any, radio: Any) -> None:
    from harness.config import DraftTools

    async def go(config: Any, doc: str, names: list[str], action: tuple[str, dict[str, Any]]) -> None:
        store = Store(":memory:")
        async with Product(config) as p:
            text = await p.save(doc)
            for n in names:
                await p.restore(n, text)
            drafts = [await Draft.open(p, store, doc, "x") for _ in range(3)]
            assert len({d.copy for d in drafts} | set(names)) == 3 + len(names)
            for d in drafts:
                await d.reject()
            for n in names:
                assert await p.save(n) == text
                draft = await Draft.open(p, store, n, "x")
                await draft.act(*action)
                changed = await draft.save()
                await draft.accept()
                assert await p.save(n) == changed != text

    config = planner()
    config.product.draft = DraftTools(how="snapshot")
    run(go(config, "demo", ["demo-draft-1", "demo-draft-2"], ("remove_furniture", {"item": "i1"})))
    run(go(radio, "monday", ["winter-draft-plan"], ("drop_slot", {"slot": "s1"})))


def test_a_product_that_stores_something_else_is_caught(radio: Any) -> None:
    async def go() -> None:
        store = Store(":memory:")
        async with Product(radio) as p:
            old = await p.save("monday")
            draft = await Draft.open(p, store, "monday", "x")
            await draft.act("drop_slot", {"slot": "s1"})
            real = p.restore
            new = await draft.save()

            async def lossy(doc: str, text: str) -> None:
                await real(doc, text.replace("Jazz", "Jaz") if text == new else text)

            p.restore = lossy  # type: ignore[method-assign]
            with pytest.raises(ProductError, match="was not changed"):
                await draft.accept()
            assert await p.save("monday") == old

    run(go())


def test_a_draft_can_be_made_by_saving_and_restoring(planner: Any) -> None:
    from harness.config import DraftTools

    config = planner()
    config.product.draft = DraftTools(how="snapshot")
    assert run(many_edits(config, random_plan, rounds=3, edits=10, seed=9)) > 5


def test_a_draft_can_be_resumed_after_a_restart(planner: Any, tmp_path: Any) -> None:
    async def go() -> None:
        config, path = planner(), tmp_path / "work.db"
        async with Product(config) as p:
            draft = await Draft.open(p, Store(path), "demo", "x")
            await draft.act("remove_furniture", {"item": "i1"})
            text, key = await draft.save(), draft.session
            await p.discard(draft.copy)
        async with Product(config) as p:
            again = await Draft.resume(p, Store(path), key)
            assert await again.save() == text
            await again.accept()
            assert await p.save("demo") == text

    run(go())


def test_only_listed_actions_with_valid_input_reach_the_product(planner: Any) -> None:
    async def go() -> None:
        async with Product(planner("harness-smallest.yaml")) as p:
            for name, args, reason in [
                ("remove_room", {"room": "r1"}, "There is no action"),
                ("delete_design", {}, "There is no action"),
                ("add_door", {"room": "r1", "to": "r2", "design_id": "other"}, "Leave out"),
                ("add_door", {"room": "r1"}, "'to' is a required property"),
                ("move_wall", {"room": "r1", "side": "N", "by": "ten"}, "is not of type"),
            ]:
                r = await p.act("demo", name, args)
                assert r.error and reason in r.text

    run(go())
