"""Learning, with written experiments on the radio product, whose docs hold two mistakes."""

from __future__ import annotations

import json
from typing import Any

import pytest

from harness.errors import LimitReached
from harness.knowledge import facts_file, learned, render_learned
from harness.learn import Learned, Learner, _compare, learn
from harness.models import Message, Purse
from harness.product import Product

from .conftest import run
from .support.scripted import Scripted

STATEMENTS = [
    {
        "about": "add_slot length",
        "statement": "Without a length the slot takes 45 minutes",
        "source": "docs",
        "matters": 5,
    },
    {"about": "move_slot", "statement": "The slots after the moved one move along", "source": "docs", "matters": 4},
    {"about": "drop_slot", "statement": "The gap stays when a slot is dropped", "source": "docs", "matters": 3},
    {
        "about": "rename_slot case",
        "statement": "The case input changes the name to capitals with upper",
        "source": "guess",
        "matters": 1,
    },
]
ADD = [{"name": "add_slot", "input": {"name": "T", "start": 100}}]
LENGTH = "after.slots[?name=='T'].length | [0]"
MOVE = [{"name": "move_slot", "input": {"slot": "s1", "by": 5}}]


def step(
    name: str, statement: int, actions: list[Any], *expect: tuple[str, str, Any], **more: Any
) -> tuple[str, dict[str, Any]]:
    return name, {
        "statement": statement,
        "actions": actions,
        "expect": [{"query": q, "is": i, "value": v} for q, i, v in expect],
        **more,
    }


GOOD: list[Any] = [
    [("write_statements", {"statements": STATEMENTS})],
    [
        step("try_it", 1, ADD, (LENGTH, "==", 45)),
        step("try_it", 2, MOVE, ("after.slots[?id=='s2'].start | [0]", "==", 20)),
        step(
            "try_it",
            3,
            [{"name": "drop_slot", "input": {"slot": "s2"}}],
            ("after.slots[?id=='s3'].start | [0]", "==", 90),
        ),
        step(
            "try_it",
            4,
            [{"name": "rename_slot", "input": {"slot": "s1", "name": "abc", "case": "upper"}}],
            ("after.slots[0].name", "==", "ABC"),
        ),
    ],
    [
        step(
            "correct_it",
            1,
            [{"name": "add_slot", "input": {"name": "T", "start": 110}}],
            (LENGTH, "==", 30),
            truth="Without a length the slot takes 30 minutes.",
        ),
        step(
            "correct_it",
            2,
            [{"name": "move_slot", "input": {"slot": "s2", "by": 10}}],
            ("after.slots[?id=='s3'].start | [0]", "==", 90),
            truth="Only the named slot moves.",
        ),
    ],
]


def learn_with(config: Any, turns: list[Any], limit: float = 5) -> tuple[Learned, Scripted]:
    async def go() -> tuple[Learned, Scripted]:
        model = Scripted(turns)
        async with Product(config) as p:
            before = await p.save("monday")
            result = await learn(p, model, "monday", Purse(limit))
            assert await p.save("monday") == before
            return result, model

    return run(go())


def test_mistakes_in_the_docs_are_found_corrected_and_kept_with_evidence(radio: Any) -> None:
    result, _ = learn_with(radio, list(GOOD))
    assert [(f.status, f.truth) for f in result.facts] == [
        ("contradicted", "Without a length the slot takes 30 minutes."),
        ("contradicted", "Only the named slot moves."),
        ("confirmed", ""),
        ("confirmed", ""),
    ]
    evidence = {
        e["id"]: e for e in json.loads((facts_file(radio).parent / "experiments.json").read_text(encoding="utf8"))
    }
    for f in result.facts:
        assert f.evidence and all(e in evidence for e in f.evidence)
    assert evidence[result.facts[0].evidence[0]]["expect"][0]["found"] == 30
    assert set(result.calls) == {"add_slot", "move_slot", "drop_slot", "rename_slot"}


def test_the_facts_reach_the_ai_with_the_corrections_first(radio: Any) -> None:
    learn_with(radio, list(GOOD))
    text = render_learned(learned(radio))
    assert (
        text.index("The docs are wrong here")
        < text.index("Not in the docs")
        < text.index("One real call of each action")
    )
    assert (
        "Without a length the slot takes 30 minutes. (The docs say: Without a length the slot takes 45 minutes)" in text
    )
    assert "The gap stays" not in text, "what the docs already say right is not repeated"
    radio.knowledge.use_learned = False
    assert learned(radio) == {}


def test_the_model_cannot_declare_a_correction_that_does_not_hold(radio: Any) -> None:
    false = step("correct_it", 1, ADD, (LENGTH, "==", 60), truth="It takes 60 minutes.")
    turns = [
        [("write_statements", {"statements": STATEMENTS[:1]})],
        [step("try_it", 1, ADD, (LENGTH, "==", 45))],
        [false],
        [("give_up", {"statement": 1, "why": "tired"})],
    ]
    rest = [
        ("try_it", {"statement": 0, "actions": [a], "expect": [{"query": "answers[-1].ok", "is": "==", "value": True}]})
        for a in (
            MOVE[0],
            {"name": "drop_slot", "input": {"slot": "s1"}},
            {"name": "rename_slot", "input": {"slot": "s1", "name": "x"}},
        )
    ]
    result, model = learn_with(radio, [*turns, rest])
    assert (result.facts[0].status, result.facts[0].truth) == ("contradicted", "")
    assert "does not hold either" in model.heard[3][-1].answers[0].text
    assert len(result.calls) == 4


def test_a_correction_needs_an_experiment_against_the_statement_first(radio: Any) -> None:
    early = step("correct_it", 1, ADD, (LENGTH, "==", 30), truth="30")
    _, model = learn_with(
        radio,
        [
            [("write_statements", {"statements": STATEMENTS[:1]})],
            [early],
            [step("try_it", 1, ADD, (LENGTH, "==", 30))],
            "",
            "",
        ],
    )
    assert "Use `try_it` first" in model.heard[2][-1].answers[0].text


def test_the_budget_ends_learning_and_keeps_what_is_known(radio: Any) -> None:
    # Enough for two answers of this size and not for a third.
    result, _ = learn_with(radio, [*GOOD[:2], *([[step("try_it", 1, ADD, (LENGTH, "==", 45))]] * 60)], limit=0.012)
    assert result.stopped and result.cost <= 0.012
    assert facts_file(radio).exists()
    assert [f.status for f in result.facts][2:] == ["confirmed", "confirmed"]


def test_later_actions_can_use_ids_that_earlier_ones_made(radio: Any) -> None:
    async def go() -> dict[str, Any]:
        async with Product(radio) as p:
            return await Learner(p, Scripted([]), "monday", Purse(1)).experiment(
                [*ADD, {"name": "move_slot", "input": {"slot": "$1", "by": 7}}],
                [{"query": "after.slots[?name=='T'].start | [0]", "is": "==", "value": 107}],
            )

    e = run(go())
    assert e["held"] and e["ran"]


@pytest.mark.parametrize(
    ("found", "how", "value", "holds"),
    [
        (1, "==", 1.0, True),
        (0.1 + 0.2, "==", 0.3, True),
        (2, "<", 3, True),
        (3, ">=", 3, True),
        (None, "==", 3, False),
        (None, "contains", "x", False),
        (["ab"], "contains", "a", True),
        (["ab"], "not contains", "c", True),
        (True, "==", 1, True),
        ("a", "<", "b", False),
    ],
)
def test_comparisons(found: Any, how: str, value: Any, holds: bool) -> None:
    assert _compare(found, how, value) == holds


def test_a_refused_action_settles_nothing(radio: Any) -> None:
    bad = step("try_it", 1, [{"name": "add_slot", "input": {"name": "T", "start": "noon"}}], (LENGTH, "==", 45))
    _, model = learn_with(
        radio,
        [
            [("write_statements", {"statements": STATEMENTS[:1]})],
            [bad],
            [("give_up", {"statement": 1, "why": "x"})],
            "",
        ],
    )
    said: Message = model.heard[2][-1]
    assert said.answers[0].error and "says nothing yet" in said.answers[0].text


def test_a_query_that_finds_nothing_settles_nothing(radio: Any) -> None:
    lost = step("try_it", 1, ADD, ("after.slots[?title=='T'].length | [0]", "==", 45))
    result, model = learn_with(
        radio,
        [
            [("write_statements", {"statements": STATEMENTS[:1]})],
            [lost],
            [("give_up", {"statement": 1, "why": "x"})],
            "",
        ],
    )
    assert result.facts[0].status == "unknown"
    assert "found nothing" in model.heard[2][-1].answers[0].text


def test_a_failed_statement_without_a_correction_is_not_called_wrong(radio: Any) -> None:
    turns = [
        [("write_statements", {"statements": STATEMENTS[:1]})],
        [step("try_it", 1, ADD, (LENGTH, "==", 45))],
        [("give_up", {"statement": 1, "why": "x"})],
        "",
    ]
    learn_with(radio, turns)
    text = render_learned(learned(radio))
    assert "The docs are wrong" not in text and "Not settled" in text


EDGE = {"about": "shift_edge", "statement": "A positive by moves the edge later", "source": "docs", "matters": 5}
END = {"name": "shift_edge", "input": {"slot": "s1", "edge": "end", "by": 5}}
START = {"name": "shift_edge", "input": {"slot": "s2", "edge": "start", "by": 5}}


def test_a_statement_is_confirmed_only_after_every_choice_was_tried(radio: Any) -> None:
    """One edge fits the statement and the other does not, so a single experiment must not settle it."""
    radio.product.actions.append("shift_edge")
    turns = [
        [("write_statements", {"statements": [EDGE]})],
        [step("try_it", 1, [END], ("after.slots[0].length", "==", 20))],
        [step("try_it", 1, [START], ("after.slots[1].start", "==", 20))],
        [
            step(
                "correct_it",
                1,
                [{"name": "shift_edge", "input": {"slot": "s3", "edge": "start", "by": 3}}],
                ("after.slots[2].start", "==", 87),
                truth="A positive by makes the slot longer.",
            )
        ],
        "",
    ]
    result, model = learn_with(radio, turns)
    assert "not every choice was tried: shift_edge.edge = start" in model.heard[2][-1].answers[0].text
    assert (result.facts[0].status, result.facts[0].truth) == ("contradicted", "A positive by makes the slot longer.")


def test_a_careless_expectation_can_be_made_good_with_two_others(radio: Any) -> None:
    def drop(slot: str, left: int) -> Any:
        return step("try_it", 1, [{"name": "drop_slot", "input": {"slot": slot}}], ("length(after.slots)", "==", left))

    start = [("write_statements", {"statements": [{**STATEMENTS[2], "statement": "A dropped slot is gone"}]})]
    result, model = learn_with(radio, [start, [drop("s1", 3)], [drop("s1", 2)], [drop("s2", 2)], ""])
    assert result.facts[0].status == "confirmed" and len(result.facts[0].evidence) == 3
    assert "two others that hold" in model.heard[3][-1].answers[0].text


def test_the_number_of_statements_is_kept_and_told(radio: Any) -> None:
    radio.knowledge.statements = 1
    result, model = learn_with(
        radio, [[("write_statements", {"statements": STATEMENTS})], [("give_up", {"statement": 1, "why": "x"})], ""]
    )
    assert (
        "Write at most 1, the ones" in model.heard[0][0].text
        and "{" not in model.heard[0][0].text.split("Write at most")[1]
    )
    assert len(result.facts) == 1


def test_learning_that_ends_with_nothing_says_so(radio: Any) -> None:
    with pytest.raises(LimitReached, match="Nothing was learned"):
        learn_with(radio, list(GOOD), limit=0.001)
