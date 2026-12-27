from __future__ import annotations

import json
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from harness.config import ModelChoice
from harness.connect import Tool
from harness.errors import LimitReached, ModelError
from harness.models import PRICES, Answer, Anthropic, Call, Message, OpenAI, Price, Purse, Usage, connect, split

TALK = [
    Message("user", "Draw it", (b"\x89PNG1",)),
    Message(
        "assistant",
        "Yes.",
        calls=(Call("c1", "add", {"x": 1}),),
        raw={"model-a": [{"type": "text", "text": "kept as it was"}]},
    ),
    Message("tool", "No rule is broken.", answers=(Answer("c1", "ok", (b"\x89PNG2",)), Answer("c2", "no", error=True))),
]


@pytest.fixture(autouse=True)
def keys(monkeypatch: pytest.MonkeyPatch) -> None:
    for k in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "OPENROUTER_API_KEY"):
        monkeypatch.setenv(k, "test")


def test_a_conversation_survives_being_saved() -> None:
    assert [Message.load(json.loads(json.dumps(m.dump()))) for m in TALK] == TALK


def test_the_same_conversation_in_both_formats() -> None:
    a = Anthropic("model-b", ModelChoice(use="x"), PRICES["claude-opus-5-6"], "k")
    blocks = [a._content(m) for m in TALK]
    assert [b["type"] for b in blocks[0]] == ["image", "text"]
    assert [b["type"] for b in blocks[1]] == ["text", "tool_use"]
    assert [b["type"] for b in blocks[2]] == ["tool_result", "tool_result", "text"]
    assert [b["type"] for b in blocks[2][0]["content"]] == ["text", "image"]
    o = OpenAI("model-b", ModelChoice(use="x"), PRICES["gpt-6-luna"], "k", None, "openai")
    out = o._messages("system", TALK)
    assert [m["role"] for m in out] == ["system", "user", "assistant", "tool", "tool", "user"]
    assert out[4]["content"] == "Error: no"
    assert [p["type"] for p in out[5]["content"]] == ["image_url", "text"]


def test_a_models_own_form_is_used_only_for_the_same_model() -> None:
    same = Anthropic("model-a", ModelChoice(use="x"), PRICES["claude-opus-5-6"], "k")._content(TALK[1])
    assert same == [{"type": "text", "text": "kept as it was"}]


def test_a_model_without_eyes_gets_no_pictures() -> None:
    o = OpenAI("m", ModelChoice(url="http://x/v1"), Price(0, 0, 0, 0), "k", "http://x/v1", "private")
    assert "image" not in json.dumps(o._messages("s", TALK))


@pytest.mark.parametrize(
    ("use", "expected"),
    [
        ("claude", ("anthropic", "claude-opus-5-6")),
        ("openrouter/openai/gpt-5.2", ("openrouter", "openai/gpt-5.2")),
        ("gemini", ("gemini", "gemini-3.8-flash")),
    ],
)
def test_names_of_models(use: str, expected: tuple[str, str]) -> None:
    assert split(ModelChoice(use=use)) == expected


def test_what_is_missing_is_named(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ModelError, match="is not known"):
        connect(ModelChoice(use="clade"))
    with pytest.raises(ModelError, match="add `price"):
        connect(ModelChoice(use="openai/brand-new"))
    monkeypatch.delenv("OPENAI_API_KEY")
    with pytest.raises(ModelError, match="OPENAI_API_KEY"):
        connect(ModelChoice(use="openai"))
    with pytest.raises(ModelError, match="MY_KEY"):
        connect(ModelChoice(url="http://x/v1", key_env="MY_KEY"))


@given(
    st.floats(0.01, 2),
    st.lists(st.tuples(st.integers(0, 50_000), st.floats(0, 1)), max_size=40),
    st.sampled_from(sorted(PRICES)),
)
def test_the_limit_holds_even_when_every_answer_is_as_long_as_allowed(
    limit: float, calls: list[tuple[int, float]], model: str
) -> None:
    purse, price = Purse(limit), PRICES[model]
    for tokens, share in calls:
        try:
            most = purse.allow(price, tokens, 16000)
        except LimitReached:
            break
        usage = Usage(cache_write=int(tokens * share), input=tokens - int(tokens * share), output=most)
        purse.pay(usage, usage.cost(price))
        assert purse.spent <= limit + 1e-9


class Server:
    """A stand-in for a server that speaks the OpenAI chat format."""

    def __init__(self, *answers: dict[str, Any]) -> None:
        self.answers, self.asked = list(answers), []

    async def create(self, **body: Any) -> Any:
        from openai.types.chat import ChatCompletion

        self.asked.append(body)
        return ChatCompletion.model_validate(
            {"id": "1", "created": 0, "model": "m", "object": "chat.completion", **self.answers.pop(0)}
        )


def ask(answer: dict[str, Any]) -> tuple[Any, Purse, Server]:
    from .conftest import run

    model = OpenAI("gpt-6-luna", ModelChoice(use="openai", effort="low"), PRICES["gpt-6-luna"], "k", None, "openai")
    server, purse = Server(answer), Purse(1)
    model._client = type("C", (), {"chat": type("D", (), {"completions": server})})()
    return run(model.ask("s", [Message("user", "hi")], [Tool("add", "Add", {"type": "object"})], purse)), purse, server


USAGE = {
    "prompt_tokens": 1000,
    "completion_tokens": 100,
    "total_tokens": 1100,
    "prompt_tokens_details": {"cached_tokens": 400},
}


def test_an_answer_with_a_tool_call_is_read_and_paid() -> None:
    call = {"id": "c", "type": "function", "function": {"name": "add", "arguments": '{"x": 1}'}}
    reply, purse, server = ask(
        {
            "choices": [
                {
                    "index": 0,
                    "finish_reason": "tool_calls",
                    "message": {"role": "assistant", "content": None, "tool_calls": [call]},
                }
            ],
            "usage": USAGE,
        }
    )
    assert reply.message.calls == (Call("c", "add", {"x": 1}),)
    assert purse.usage == Usage(600, 100, 400)
    assert purse.spent == pytest.approx((600 * 0.1 + 100 * 0.5 + 400 * 0.01) / 1e6)
    assert server.asked[0]["reasoning_effort"] == "low"


@pytest.mark.parametrize(("finish", "arguments"), [("length", '{"x": 1}'), ("tool_calls", '{"x": ')])
def test_a_cut_off_answer_runs_nothing(finish: str, arguments: str) -> None:
    call = {"id": "c", "type": "function", "function": {"name": "add", "arguments": arguments}}
    reply, _, _ = ask(
        {
            "choices": [
                {
                    "index": 0,
                    "finish_reason": finish,
                    "message": {"role": "assistant", "content": None, "tool_calls": [call]},
                }
            ],
            "usage": USAGE,
        }
    )
    assert reply.cut_off and reply.message.calls == () and reply.message.raw == {}


def test_an_answer_that_is_given_up_on_is_paid_for() -> None:
    import asyncio

    from harness.models import ask_in_time

    from .conftest import run

    class Slow:
        async def create(self, **body: Any) -> Any:
            await asyncio.sleep(30)

    model, purse = OpenAI("gpt-6-luna", ModelChoice(use="openai"), PRICES["gpt-6-luna"], "k", None, "openai"), Purse(1)
    model._client = type("C", (), {"chat": type("D", (), {"completions": Slow()})})()
    with pytest.raises(LimitReached, match="time"):
        run(ask_in_time(model, 0, "s", [Message("user", "hi")], [], purse))
    assert purse.spent >= 16000 * 0.5 / 1e6


def test_long_input_costs_more_where_the_provider_says_so() -> None:
    haiku = PRICES["claude-haiku-5-5"]
    assert Usage(input=200_000).cost(haiku) == pytest.approx(5 * Usage(input=100_000).cost(haiku) * 2)
