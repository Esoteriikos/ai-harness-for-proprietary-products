"""A small model sends all kinds of nonsense. It gets an answer it can learn from, and nothing crashes."""

from __future__ import annotations

import contextlib
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from harness.draft import Draft
from harness.errors import ModelError
from harness.inputs import tidy
from harness.learn import CORRECT, GIVE_UP, STATEMENTS, TRY, Learner
from harness.loop import OWN, Worker
from harness.models import Purse
from harness.product import Product
from harness.store import Store

from .conftest import run
from .support.scripted import Scripted
from .test_learn import STATEMENTS as GOOD
from .test_learn import learn_with
from .test_loop import FINISH, PLAN, play

junk = st.recursive(
    st.none()
    | st.booleans()
    | st.integers()
    | st.floats(allow_nan=False)
    | st.text(max_size=20)
    | st.sampled_from(["s1", "$1", "25. A sentence."]),
    lambda inner: (
        st.lists(inner, max_size=3)
        | st.dictionaries(
            st.sampled_from(["name", "input", "query", "is", "value", "about", "statement", "matters"]),
            inner,
            max_size=4,
        )
    ),
    max_leaves=8,
)
often = settings(max_examples=150, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])


def calls(tools: Any) -> Any:
    """Calls of these tools with inputs of the right names and any content."""
    return st.lists(
        st.sampled_from(list(tools)).flatmap(
            lambda t: st.fixed_dictionaries({}, optional=dict.fromkeys([*t.params, "extra"], junk)).map(
                lambda a: (t.name, a)
            )
        ),
        min_size=1,
        max_size=4,
    )


def test_a_sentence_in_place_of_a_number_is_answered(radio: Any) -> None:
    """What a local model with 0.8 billion parameters really sent."""
    bad = ("give_up", {"statement": "25. The function returns up to 8 places.", "why": "x"})
    result, model = learn_with(
        radio,
        [[("write_statements", {"statements": GOOD[:1]})], [bad], [("give_up", {"statement": 1, "why": "x"})], ""],
    )
    said = model.heard[2][-1].answers[0]
    assert said.error and "is not of type 'integer'" in said.text
    assert result.facts[0].status == "unknown"


def test_careless_statements_are_left_out_and_good_ones_kept(radio: Any) -> None:
    given_ = [{"about": "x"}, "nonsense", {**GOOD[0], "matters": "very"}, GOOD[1]]
    result, _ = learn_with(
        radio, [[("write_statements", {"statements": given_})], [("give_up", {"statement": 1, "why": "x"})], ""]
    )
    assert [f.claim for f in result.facts] == [GOOD[1]["statement"]]


@pytest.mark.parametrize(
    ("value", "schema", "tidied"),
    [
        ("90", {"type": "number"}, 90),
        ("9.0", {"type": "integer"}, 9),
        ('["a"]', {"type": "array", "items": {"type": "string"}}, ["a"]),
        (
            '{"x": "1"}',
            {"type": "array", "items": {"type": "object", "properties": {"x": {"type": "integer"}}}},
            [{"x": 1}],
        ),
        ("true", {"type": "boolean"}, True),
        ("90", {"type": "string"}, "90"),
        ("ninety", {"type": "number"}, "ninety"),
        ("true", {"type": "integer"}, "true"),
        (None, {"type": "number"}, None),
    ],
)
def test_only_clear_slips_are_tidied(value: Any, schema: dict[str, Any], tidied: Any) -> None:
    done = tidy(value, schema)
    assert done == tidied and type(done) is type(tidied)


def test_a_list_sent_as_text_is_understood(radio: Any) -> None:
    """Also from the small local model: the list as text, and null in place of words."""
    text = '{"about": null, "matters": 5, "source": "docs", "statement": "The gap stays"}'
    result, _ = learn_with(
        radio, [[("write_statements", {"statements": text})], [("give_up", {"statement": "1", "why": "x"})], ""]
    )
    assert [(f.about, f.claim, f.matters) for f in result.facts] == [("the product", "The gap stays", 5)]


def test_numbered_statements_are_accepted(radio: Any) -> None:
    """A local model with 4 billion parameters added a number to every statement."""
    numbered = [{"id": n, **s} for n, s in enumerate(GOOD[:2], 1)]
    done = [("give_up", {"statement": n, "why": "x"}) for n in (1, 2)]
    result, _ = learn_with(radio, [[("write_statements", {"statements": numbered})], done, ""])
    assert len(result.facts) == 2


def test_queries_may_name_the_data_they_run_on(radio: Any) -> None:
    query = [{"query": "data.after.slots[?name=='T'].length | [0]", "is": "==", "value": 30}]
    test = (
        "try_it",
        {"statement": 1, "actions": [{"name": "add_slot", "input": {"name": "T", "start": 100}}], "expect": query},
    )
    result, _ = learn_with(radio, [[("write_statements", {"statements": GOOD[:1]})], [test], "", ""])
    assert result.facts[0].status == "confirmed"


def test_a_model_that_writes_nothing_usable_is_named(radio: Any) -> None:
    with pytest.raises(ModelError, match="nothing was learned"):
        learn_with(radio, ["I cannot.", "No.", "Sorry."])


def test_a_number_in_quotes_reaches_the_product_as_a_number(radio: Any) -> None:
    out, _, doc, _ = play(
        radio, [[PLAN, ("add_slot", {"name": "Talk", "start": "95", "length": "20"})], [FINISH], [FINISH]]
    )
    assert out.status == "ready" and doc["slots"][-1]["start"] == 95


@often
@given(calls([STATEMENTS]), st.lists(calls([TRY, CORRECT, GIVE_UP]), min_size=8, max_size=8))
def test_learning_survives_anything(radio: Any, first: Any, later: Any) -> None:
    async def go() -> None:
        start = [
            first,
            [("write_statements", {"statements": GOOD[:2]})],
            [("write_statements", {"statements": GOOD[:2]})],
        ]
        async with Product(radio) as p:
            learner = Learner(p, Scripted([*start, *later, *[""] * 20]), "monday", Purse(50))
            with contextlib.suppress(ModelError):
                await learner._propose()
            learner.model._turns = [*later, *[""] * 20]  # type: ignore[attr-defined]
            await learner._settle(list(range(len(learner.facts))))
            await learner._try_the_rest()
            assert await p.documents() == []

    run(go())


@often
@given(st.lists(calls([*OWN]), min_size=1, max_size=6))
def test_the_loop_survives_anything(radio: Any, turns: Any) -> None:
    async def go() -> None:
        store = Store(":memory:")
        async with Product(radio) as p:
            before = await p.save("monday")
            draft = await Draft.open(p, store, "monday", "x")
            radio.work.max_steps = len(turns)
            out = await Worker(p, store, draft, Scripted(turns)).run("x")
            assert out.status in ("ready", "impossible", "incomplete", "stopped")
            assert await p.save("monday") == before

    run(go())


@pytest.mark.parametrize("args", [{"slot": 5, "by": "far"}, {"slot": None}, {}, {"slot": "s1", "by": [1]}])
def test_the_products_actions_refuse_nonsense(radio: Any, args: dict[str, Any]) -> None:
    async def go() -> None:
        async with Product(radio) as p:
            assert (await p.act("monday", "move_slot", args)).error

    run(go())
