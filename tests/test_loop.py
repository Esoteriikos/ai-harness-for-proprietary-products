"""The loop's decisions, with an AI model that plays back written turns."""

from __future__ import annotations

import contextlib
from typing import Any

from harness.draft import Draft
from harness.loop import Outcome, Worker
from harness.models import Message
from harness.product import Product
from harness.store import Store

from .conftest import run
from .support.scripted import Scripted

PLAN = ("make_plan", {"goals": ["a talk is added"], "may_change": [], "steps": ["add it"]})
FINISH = ("finish_work", {"summary": "Added a talk."})
TALK = ("add_slot", {"name": "Talk", "start": 95, "length": 20})


def play(
    config: Any, turns: list[Any], store: Store | None = None, **model: Any
) -> tuple[Outcome, Scripted, dict[str, Any], str]:
    async def go() -> tuple[Outcome, Scripted, dict[str, Any], str]:
        s, m = store or Store(":memory:"), Scripted(turns, **model)
        async with Product(config) as p:
            draft = await Draft.open(p, s, "monday", "Add a talk")
            out = await Worker(p, s, draft, m).run("Add a talk")
            return out, m, await p.see(draft.copy), (await p.save("monday") == draft.base and "same") or "changed"

    return run(go())


def last(m: Scripted) -> Message:
    return m.heard[-1][-1]


def test_a_request_ends_with_a_checked_draft_and_an_unchanged_document(radio: Any) -> None:
    out, m, doc, real = play(radio, [[PLAN, TALK], [FINISH], [FINISH]])
    assert (out.status, out.summary, real) == ("ready", "Added a talk.", "same")
    assert [str(c) for c in out.changes if c.what == "added"] == [
        "slots s4 added: id=s4, name=Talk, start=95, length=20"
    ]
    assert [s["id"] for s in doc["slots"]] == ["s1", "s2", "s3", "s4"]
    assert out.model_calls == 3 and out.cost > 0
    assert "No rule is broken" in m.heard[1][-1].text
    assert "Compare the result with the request" in last(m).answers[0].text
    assert "a talk is added" in last(m).answers[0].text


def test_actions_wait_for_a_plan(radio: Any) -> None:
    out, m, _, _ = play(radio, [[TALK], [PLAN], [TALK], [FINISH], [FINISH]])
    assert out.status == "ready"
    assert m.heard[1][-1].answers[0].error and "make_plan" in m.heard[1][-1].answers[0].text


def test_a_broken_rule_is_repaired_before_the_draft_is_handed_over(radio: Any) -> None:
    wrong = ("add_slot", {"name": "Talk", "start": 80, "length": 20})
    out, m, _, _ = play(radio, [[PLAN, wrong], [FINISH], [("move_slot", {"slot": "s4", "by": 15})], [FINISH], [FINISH]])
    assert out.status == "ready"
    assert "OVERLAP: s4 runs into s3" in m.heard[1][-1].text
    assert "Not finished yet" in m.heard[2][-1].answers[0].text


def test_a_repair_that_makes_things_worse_goes_back_to_the_best_draft(radio: Any) -> None:
    one_wrong = ("add_slot", {"name": "Talk", "start": 80, "length": 20})
    worse = [("move_slot", {"slot": "s1", "by": 10}), ("add_slot", {"name": "X", "start": 95, "length": 90})]
    out, m, doc, _ = play(
        radio,
        [[PLAN, one_wrong], [FINISH], worse, [FINISH], [("move_slot", {"slot": "s4", "by": 15})], [FINISH], [FINISH]],
    )
    said = m.heard[4][-1].answers[0].text
    assert "broke more rules than before" in said and "Try another way" in said
    assert out.status == "ready"
    assert [s["start"] for s in doc["slots"]] == [0, 15, 90, 95]


def test_repairs_stop_after_the_set_number_and_keep_the_best_draft(radio: Any) -> None:
    radio.work.max_repairs = 2
    wrong = ("add_slot", {"name": "Talk", "start": 80, "length": 20})
    out, _, doc, _ = play(radio, [[PLAN, wrong], [FINISH], [FINISH], [("move_slot", {"slot": "s1", "by": 5}), FINISH]])
    assert out.status == "incomplete"
    assert [p for f in out.findings for p in f.problems] == ["OVERLAP: s4 runs into s3"]
    assert doc["slots"][0]["start"] == 0


def test_a_change_outside_the_plan_is_pointed_out(radio: Any) -> None:
    out, m, _, _ = play(radio, [[PLAN, TALK, ("rename_slot", {"slot": "s1", "name": "Headlines"})], [FINISH], [FINISH]])
    assert "not in your plan" in last(m).answers[0].text
    assert out.not_asked == ["slots s1: name News -> Headlines"]


def test_impossible_is_asked_once_more_and_leaves_no_change(radio: Any) -> None:
    no = ("say_impossible", {"reason": "Only 120 minutes are allowed."})
    out, m, doc, _ = play(radio, [[PLAN, TALK, no], [no]])
    assert (out.status, out.summary, out.changes) == ("impossible", "Only 120 minutes are allowed.", [])
    assert "did you see the product apply it" in m.heard[1][-1].answers[-1].text
    assert len(doc["slots"]) == 3


def test_the_spending_limit_stops_the_work_and_keeps_the_draft(radio: Any) -> None:
    radio.limits.per_request = 0.05
    out, _, doc, real = play(
        radio, [[PLAN, TALK], *[[("rename_slot", {"slot": "s4", "name": f"Talk {i}"})] for i in range(50)]], tokens=1500
    )
    assert out.status == "stopped" and "limit" in out.summary
    assert out.cost <= 0.05
    assert (len(doc["slots"]), real) == (4, "same")


def test_a_model_without_eyes_gets_the_data_instead_of_a_picture(radio: Any) -> None:
    _, m, _, _ = play(radio, [[PLAN, TALK], [FINISH], [FINISH]], sees_images=False)
    assert '"name": "Talk"' in last(m).answers[0].text and not last(m).answers[0].images


def test_the_picture_check_shows_the_draft(planner: Any) -> None:
    async def go() -> tuple[Outcome, Scripted, bytes | None]:
        config, s = planner(), Store(":memory:")
        plan = ("make_plan", {"goals": ["g"], "may_change": ["i2"], "steps": []})
        m = Scripted([[plan, ("move_furniture", {"item": "i2", "y": 200})], [FINISH], [FINISH]])
        async with Product(config) as p:
            draft = await Draft.open(p, s, "demo", "x")
            out = await Worker(p, s, draft, m).run("x")
            return out, m, await p.picture(draft.copy)

    out, m, picture = run(go())
    assert out.status == "ready" and out.not_asked == []
    assert last(m).answers[0].images == (picture,)
    assert "add_room" in m.system


def test_work_goes_on_after_a_crash_with_another_model(radio: Any, tmp_path: Any) -> None:
    """The first model dies in the middle. A second one takes over from the saved conversation and draft."""

    class Dies(Scripted):
        async def ask(self, *a: Any) -> Any:
            if not self._turns:
                raise KeyboardInterrupt
            return await super().ask(*a)

    async def go() -> None:
        path = tmp_path / "work.db"
        async with Product(radio) as p:
            s = Store(path)
            draft = await Draft.open(p, s, "monday", "Add a talk")
            try:
                await Worker(p, s, draft, Dies([[PLAN, TALK]], name="first")).run("Add a talk")
                raise AssertionError("it should have died")
            except KeyboardInterrupt:
                pass
            s = Store(path)
            second = Scripted([[FINISH], [FINISH]], name="second")
            again = await Draft.resume(p, s, draft.session)
            out = await Worker(p, s, again, second).go_on()
            assert out.status == "ready"
            assert "The work was interrupted" in second.heard[0][-1].text
            assert [c.name for m in second.heard[0] for c in m.calls] == ["make_plan", "add_slot"]
            assert len((await p.see(again.copy))["slots"]) == 4

    run(go())


def test_a_second_model_takes_over_after_two_failed_repairs(radio: Any, monkeypatch: Any) -> None:
    from harness import loop
    from harness.config import ModelChoice

    helper = Scripted([[("move_slot", {"slot": "s4", "by": 15}), FINISH], [FINISH]], name="helper")
    monkeypatch.setattr(loop, "connect", lambda choice: helper)
    radio.models["on_repeated_failure"] = ModelChoice(use="claude")
    wrong = ("add_slot", {"name": "Talk", "start": 80, "length": 20})
    out, first, _, _ = play(radio, [[PLAN, wrong], [FINISH], [FINISH], [FINISH]])
    assert out.status == "ready"
    assert (len(first.heard), len(helper.heard)) == (4, 2)


def test_a_model_that_fails_leaves_nothing_behind_or_something_to_go_on_with(radio: Any) -> None:
    from harness.errors import ModelError

    class Fails(Scripted):
        async def ask(self, *a: Any) -> Any:
            if not self._turns:
                raise ModelError("It does not answer.")
            return await super().ask(*a)

    async def go(turns: list[Any]) -> tuple[str, str]:
        s = Store(":memory:")
        async with Product(radio) as p:
            draft = await Draft.open(p, s, "monday", "x")
            try:
                await Worker(p, s, draft, Fails(turns)).run("x")
            except ModelError as e:
                return s.sessions()[0]["status"], e.fix
        raise AssertionError("it should have failed")

    async def fails_again() -> str:
        s = Store(":memory:")
        async with Product(radio) as p:
            draft = await Draft.open(p, s, "monday", "x")
            for work in (lambda w: w.run("x"), lambda w: w.go_on()):
                with contextlib.suppress(ModelError):
                    await work(
                        Worker(p, s, await Draft.resume(p, s, draft.session), Fails([[PLAN, TALK]] if draft else []))
                    )
                draft = draft if s.sessions()[0]["status"] == "stopped" else None
            return s.sessions()[0]["status"]

    assert run(go([])) == ("rejected", "")
    assert run(fails_again()) == "stopped", "a failed resume must leave the session as it was"
    status, fix = run(go([[PLAN, TALK]]))
    assert status == "stopped" and "harness resume" in fix


def test_bad_input_for_the_harnesss_own_tools_is_answered(radio: Any) -> None:
    out, m, _, _ = play(
        radio, [[("make_plan", {"goals": ["g"], "may_change": None, "steps": []})], [PLAN, TALK], [FINISH], [FINISH]]
    )
    assert out.status == "ready"
    assert "was not run" in m.heard[1][-1].answers[0].text
