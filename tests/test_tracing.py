from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

from harness import loop
from harness.draft import Draft
from harness.env import load_env
from harness.errors import HarnessError
from harness.loop import Worker
from harness.product import Product
from harness.store import Store
from harness.tracing import LangSmith

from .conftest import run
from .support.scripted import Scripted
from .test_loop import FINISH, PLAN, TALK


class Client:
    """Stands in for LangSmith's client and keeps what it is given."""

    def __init__(self, broken: bool = False) -> None:
        self.made: list[dict[str, Any]] = []
        self.ended: list[dict[str, Any]] = []
        self.scores: list[tuple[str, float]] = []
        self.broken, self.flushed = broken, 0

    def create_run(self, **run: Any) -> None:
        if self.broken:
            raise ConnectionError("LangSmith is away")
        self.made.append(run)

    def update_run(self, **run: Any) -> None:
        self.ended.append(run)

    def create_feedback(self, run_id: Any, key: str, score: float, **_: Any) -> None:
        self.scores.append((key, score))

    def flush(self) -> None:
        self.flushed += 1

    def tokens(self) -> int:
        about = [r["extra"]["metadata"].get("usage_metadata", {}) for r in self.ended]
        return sum(a.get("output_tokens", 0) for a in about)


def traced(config: Any, monkeypatch: Any, client: Client) -> Any:
    monkeypatch.setattr(loop, "tracer", lambda c: LangSmith("test", client=client))

    async def go() -> Any:
        s = Store(":memory:")
        async with Product(config) as p:
            draft = await Draft.open(p, s, "monday", "Add a talk")
            return await Worker(p, s, draft, Scripted([[PLAN, TALK], [FINISH], [FINISH]])).run("Add a talk")

    return run(go())


def test_a_request_becomes_one_trace_with_calls_actions_and_cost(radio: Any, monkeypatch: Any) -> None:
    client = Client()
    out = traced(radio, monkeypatch, client)
    assert out.status == "ready"
    assert [r["run_type"] for r in client.made] == ["chain", "llm", "tool", "llm", "llm"]
    assert len({r["trace_id"] for r in client.made}) == 1
    assert client.tokens() == out.usage.output
    costs = [r["extra"]["metadata"].get("usage_metadata", {}).get("total_cost", 0) for r in client.ended]
    assert sum(costs) == pytest.approx(out.cost)
    assert client.flushed == 1 and len(client.ended) == len(client.made)
    assert "Add a talk" in str(client.made[0]["inputs"])


def test_a_trace_that_cannot_be_sent_does_not_stop_the_work(radio: Any, monkeypatch: Any) -> None:
    assert traced(radio, monkeypatch, Client(broken=True)).status == "ready"


def test_tracing_is_off_by_default_and_needs_a_key(radio: Any, monkeypatch: Any) -> None:
    assert loop.tracer(radio) is None
    monkeypatch.delenv("LANGSMITH_API_KEY", raising=False)
    radio.observe.langsmith = True
    with pytest.raises(HarnessError, match="No key for LangSmith"):
        loop.tracer(radio)


def test_content_can_be_left_out(monkeypatch: Any) -> None:
    monkeypatch.setenv("LANGSMITH_API_KEY", "test")
    client = LangSmith("p", content=False).client
    assert client._hide_inputs({"request": "a secret"}) == {"request": "(8 letters)"}


def test_the_env_file_fills_in_what_is_not_set(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.delenv("HARNESS_NO_ENV_FILE")
    for name in ("T_ONE", "T_TWO", "T_THREE"):
        monkeypatch.setenv(name, "")
        monkeypatch.delenv(name)
    monkeypatch.setenv("T_TWO", "from the terminal")
    (tmp_path / ".env").write_text("# a comment\nT_ONE='one'\nexport T_TWO=two\nT_THREE=\n", encoding="utf8")
    load_env(tmp_path / "nowhere", tmp_path)
    assert (os.environ["T_ONE"], os.environ["T_TWO"], "T_THREE" in os.environ) == ("one", "from the terminal", False)
    monkeypatch.delenv("T_ONE")
