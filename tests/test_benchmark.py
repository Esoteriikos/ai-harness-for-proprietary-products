"""The runner and every setup, from start to score, against a stand-in for the providers."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from benchmark import runs
from benchmark.gateway import Settings, read_usage
from harness.config import ModelChoice
from harness.models import PRICES, Usage

from .conftest import PLANNER, ROOT, run
from .support.stand_in import StandIn, worker

pytestmark = pytest.mark.skipif(not (PLANNER / "dist" / "server.js").exists(), reason="the floor planner is not built")

BACK_DOOR = [("add_door", {"room": "r1", "to": "out", "side": "E", "width": 90})]
COPILOT = pytest.mark.skipif(
    not (runs.copilotkit.AGENT / "node_modules").exists(),
    reason="CopilotKit is not installed: npm ci in benchmark/rivals/copilotkit",
)


def docker() -> bool:
    """Whether Docker answers and runs Linux containers."""
    try:
        # Docker on Windows can also be set to run Windows containers, which cannot use the sandbox's image.
        kind = subprocess.run(["docker", "info", "--format", "{{.OSType}}"], capture_output=True, text=True, timeout=20)
        return kind.stdout.strip() == "linux"
    except (OSError, subprocess.TimeoutExpired):
        return False


SETUPS = [
    "A",
    pytest.param("B", marks=COPILOT),
    pytest.param("C", marks=COPILOT),
    pytest.param("D", marks=[pytest.mark.docker, pytest.mark.skipif(not docker(), reason="Docker does not answer")]),
    "E",
    "E-learning",
]


def task(name: str) -> dict[str, Any]:
    return dict(json.loads((runs.TASKS / f"{name}.json").read_text(encoding="utf8")))


def place(tmp_path: Path) -> Path:
    """Where a test keeps its runs. The name also names a folder for raw logs, which tests in parallel must not share."""
    return tmp_path / f"stand-in-{hashlib.sha256(str(tmp_path).encode()).hexdigest()[:12]}"


def play(
    tmp_path: Path,
    setups: list[str],
    tasks: list[dict[str, Any]],
    brain: Any,
    provider: str = "anthropic",
    limit: float = 10,
    per_run: float = 1,
    tries: int = 1,
    **server: Any,
) -> tuple[runs.Record, StandIn]:
    async def go() -> tuple[runs.Record, StandIn]:
        async with StandIn(brain, **server) as s:
            settings = Settings(
                ModelChoice(use="claude", effort="medium"),
                provider,
                "test-model",
                PRICES["claude-opus-5-6"],
                "the-real-key",
                s.address + ("" if provider == "anthropic" else "/v1"),
            )
            record = runs.Record(place(tmp_path) / "runs.jsonl")
            await runs.Runner(record, settings, limit, per_run, 2, 2, None).run(setups, tasks, tries)
            return record, s

    try:
        return run(go())
    finally:
        shutil.rmtree(ROOT / "results" / "raw" / place(tmp_path).name, ignore_errors=True)


@pytest.mark.parametrize("provider", ["anthropic", "openai", "ollama"])
@pytest.mark.parametrize("setup", SETUPS)
def test_a_good_answer_scores_in_every_setup(tmp_path: Path, setup: str, provider: str) -> None:
    t = task("b28")
    record, server = play(tmp_path, [setup], [t], worker(BACK_DOOR, t["correct"]["design"]), provider)
    row = record.rows[0]
    assert row["broken"] is None and row["score"]["correct"], (row["broken"], row["score"], row["extra"])
    assert row["model_calls"] == len(server.asked) and row["cost"] > 0
    assert {b["model"] for b in server.asked} == {"test-model"}
    assert all("temperature" not in b for b in server.asked)
    if provider == "openai":
        assert {b["reasoning"]["effort"] for b in server.asked} == {"medium"}
        assert all(b["max_output_tokens"] for b in server.asked)
    if provider == "anthropic":
        assert {b["output_config"]["effort"] for b in server.asked} == {"medium"}
        assert server.keys == {"the-real-key"}
        assert all("cache_control" in json.dumps(b) for b in server.asked)
    assert "the-real-key" not in json.dumps(record.rows)


@pytest.mark.parametrize("setup", SETUPS[:-1])
def test_every_setup_gets_the_sketch(tmp_path: Path, setup: str) -> None:
    t = task("b07")
    _, server = play(tmp_path, [setup], [t], worker([], t["correct"]["design"]))
    first = next(m for m in server.asked[0]["messages"] if m["role"] == "user")
    assert [p["type"] for p in first["content"] if p["type"] == "image"] == ["image"]


@pytest.mark.parametrize("setup", SETUPS[:-1])
def test_every_setup_can_say_impossible(tmp_path: Path, setup: str) -> None:
    t = task("b29")
    record, _ = play(tmp_path, [setup], [t], worker([], "", impossible="4 m² is the least"))
    assert record.rows[0]["outcome"] == "impossible" and record.rows[0]["score"]["correct"], record.rows[0]


@pytest.mark.parametrize("provider", ["anthropic", "openai", "ollama"])
@pytest.mark.parametrize("setup", SETUPS[1:4])
def test_a_picture_from_the_product_arrives_as_a_picture(tmp_path: Path, setup: str, provider: str) -> None:
    good = {"result": "satisfied", "explanation": "x", "criteria": [{"name": "a", "passed": True}]}

    def look(body: dict[str, Any], turn: int, tools: list[str]) -> Any:
        if "GraderResponse" in tools:
            return "", [("GraderResponse", good)]
        return ("", [("export_image", {"design_id": "work"})]) if turn == 0 else ("RESULT: done", [])

    _, server = play(tmp_path, [setup], [task("b28")], look, provider)
    second = next(b for b in server.asked if len(b.get("messages") or b["input"]) > 2)
    seen = json.dumps((second.get("messages") or second["input"])[-1])
    assert any(kind in seen for kind in ('"image_url"', '"type": "image"', '"input_image"')), seen[:300]
    assert '"image-data' not in json.dumps(second) and "image-data" not in seen


def test_unwanted_changes_are_scored(tmp_path: Path) -> None:
    record, _ = play(
        tmp_path,
        ["E"],
        [task("b28")],
        worker([*BACK_DOOR, ("remove_window", {"window": "w1"}), ("add_window", {"room": "r2", "side": "W"})], ""),
    )
    assert record.rows[0]["score"]["unwanted"] == ["w1 was removed", "1 windows were added: w6"]


def test_the_spending_limit_stops_the_runner_and_a_higher_one_goes_on(tmp_path: Path, capsys: Any) -> None:
    t = [task("b28"), task("b16")]
    brain = worker(BACK_DOOR, t[0]["correct"]["design"])
    record, _ = play(tmp_path, ["A"], t, brain, limit=0.05, per_run=0.04, tries=2, tokens=(1000, 900))
    first = len(record.rows)
    assert 0 < first < 4 and record.spent <= 0.05
    assert "Stopped at the spending limit" in capsys.readouterr().out
    record, _ = play(tmp_path, ["A"], t, brain, limit=1, per_run=0.04, tries=2, tokens=(1000, 900))
    assert len(record.rows) == 4 and len({(r["task"], r["try"]) for r in record.rows}) == 4


def test_one_run_cannot_spend_more_than_its_share(tmp_path: Path) -> None:
    record, _ = play(
        tmp_path,
        ["E"],
        [task("b28")],
        lambda body, turn, tools: ("", [("read_document", {"ids": []})]),
        per_run=0.2,
        tokens=(1000, 3000),
    )
    row = record.rows[0]
    assert row["cost"] <= 0.2 and row["stopped"] and not row["score"]["correct"] and row["broken"] is None


def test_a_busy_provider_is_tried_again_and_a_dead_one_is_marked_broken(tmp_path: Path) -> None:
    t = task("b28")
    record, _ = play(tmp_path, ["A"], [t], worker(BACK_DOOR, t["correct"]["design"]), fail_first=2)
    assert record.rows[0]["score"]["correct"]
    record, _ = play(tmp_path / "dead", ["A"], [t], worker([], ""), fail_first=99)
    assert record.rows[0]["broken"] and record.done() == set()


@pytest.mark.parametrize("setup", SETUPS[:-1])
def test_a_provider_that_fails_is_never_counted_against_a_setup(tmp_path: Path, setup: str) -> None:
    record, _ = play(tmp_path, [setup], [task("b28")], worker([], ""), fail_first=999)
    assert "529" in record.rows[0]["broken"]


def test_the_runner_stops_when_the_provider_stays_away(tmp_path: Path, capsys: Any) -> None:
    t = [task(n) for n in ("b16", "b17", "b18", "b19", "b20", "b21", "b28")]
    record, _ = play(tmp_path, ["A"], t, worker([], ""), fail_first=9999)
    assert 3 <= len(record.rows) <= 4, "two runs go at once, so one more may end"
    assert "three runs in a row" in capsys.readouterr().out


def test_a_setup_that_breaks_by_itself_is_a_wrong_answer(tmp_path: Path, monkeypatch: Any) -> None:
    async def breaks(job: Any, images: Any) -> Any:
        raise TypeError("a bug in the setup")

    monkeypatch.setitem(runs.SETUPS, "E", ("This harness", breaks))
    row = play(tmp_path, ["E"], [task("b28")], worker([], ""))[0].rows[0]
    assert row["broken"] is None and not row["score"]["correct"] and "a bug" in row["extra"]["status"]


def test_other_settings_are_other_runs(tmp_path: Path) -> None:
    assert runs.setup_version("A", None, "m low") != runs.setup_version("A", None, "m max")
    t = task("b28")
    assert runs.task_version(t) != runs.task_version({**t, "prompt": "something else"})


def test_a_finished_draft_counts_when_the_money_runs_out(tmp_path: Path) -> None:
    def brain(body: dict[str, Any], turn: int, tools: list[str]) -> Any:
        return "", [("make_plan", {"goals": ["g"], "may_change": [], "steps": []}), *BACK_DOOR] if turn == 0 else [
            ("read_document", {"ids": []})
        ]

    row = play(tmp_path, ["E"], [task("b28")], brain, per_run=0.3, tokens=(1000, 3000))[0].rows[0]
    assert row["extra"]["status"] == "stopped" and row["score"]["correct"] and row["cost"] <= 0.3


def test_an_answer_nobody_waits_for_is_stopped_at_the_provider(tmp_path: Path) -> None:
    """A local model would go on writing for an hour, and the runner would wait for it."""
    import asyncio
    import time

    from benchmark.gateway import Gateway, Meter
    from harness.errors import LimitReached
    from harness.models import Message, Purse, ask_in_time, connect

    stopped = []

    class Endless(StandIn):
        async def _openai(self, request: Any) -> Any:
            for _ in range(600):
                await asyncio.sleep(0.1)
                if await request.is_disconnected():
                    stopped.append(True)
                    break
            return await super()._openai(request)

    async def go() -> float:
        async with Endless(worker([], "")) as s:
            settings = Settings(ModelChoice(use="m", url="x"), "private", "m", PRICES["gemma4"], "", s.address + "/v1")
            start = time.monotonic()
            async with Gateway(settings) as gateway:
                meter = gateway.meters["a"] = Meter(Purse(1))
                model = connect(gateway.choice("a"))
                with pytest.raises(LimitReached, match="time"):
                    await ask_in_time(model, 1, "s", [Message("user", "hi")], [], Purse(1))
                await meter.settle(settings.price)
                assert meter.purse.spent > 0, "an answer that was given up on may still be billed"
                assert not meter.failed, "giving up is not the provider's fault"
            for _ in range(30):
                await asyncio.sleep(0.1)
                if stopped:
                    break
            return time.monotonic() - start

    assert run(go()) < 15 and stopped


def test_nothing_starts_without_a_limit_or_a_key(monkeypatch: Any, capsys: Any) -> None:
    monkeypatch.setattr(runs.guard, "install", lambda: None)
    for name in ("HARNESS_SPEND_LIMIT", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    assert runs.main(["trial"]) == 2
    assert "No spending limit is set" in capsys.readouterr().err
    assert runs.main(["trial", "--limit", "5"]) == 2
    assert "ANTHROPIC_API_KEY" in capsys.readouterr().err


def test_a_changed_setup_runs_again(tmp_path: Path, monkeypatch: Any) -> None:
    t = task("b28")
    brain = worker(BACK_DOOR, t["correct"]["design"])
    play(tmp_path, ["A"], [t], brain)
    monkeypatch.setattr(runs, "setup_version", lambda *a: "newer")
    record, _ = play(tmp_path, ["A"], [t], brain)
    assert [r["version"] == "newer" for r in record.rows] == [False, True]


def test_learning_runs_within_the_limit_and_feeds_setup_e(tmp_path: Path) -> None:
    from benchmark.learning import teach

    statement = {"about": "add_window", "statement": "It makes one window", "source": "docs", "matters": 3}
    action = {"name": "add_window", "input": {"room": "r3", "side": "S"}}
    expect = [{"query": "length(after.windows)", "is": "==", "value": 4}]

    def brain(body: dict[str, Any], turn: int, tools: list[str]) -> Any:
        if "write_statements" in tools:
            return "", [("write_statements", {"statements": [statement]})]
        if "correct_it" in tools:
            return "", [("try_it", {"statement": 1, "actions": [action], "expect": expect})]
        return "That is all.", []

    async def go() -> None:
        async with StandIn(brain) as s:
            settings = Settings(
                ModelChoice(use="claude", effort="medium"),
                "anthropic",
                "test-model",
                PRICES["claude-opus-5-6"],
                "k",
                s.address,
            )
            record = runs.Record(place(tmp_path) / "runs.jsonl")
            result = await teach(settings, record, 5, 1, 2, None, 7)
            assert "Write at most 7, the ones" in json.dumps(s.asked[0])
            assert [f.status for f in result.facts] == ["confirmed"]
            assert record.rows[0]["kind"] == "learning" and 0 < record.spent < 1
        t = task("b28")
        async with StandIn(worker(BACK_DOOR, "")) as s:
            settings.upstream = s.address
            facts = place(tmp_path) / "knowledge" / "facts.json"
            await runs.Runner(record, settings, 5, 1, 2, 1, facts).run(["E", "E-learning"], [t], 1)
            assert [r["score"]["correct"] for r in record.rows[1:]] == [True, True]
            told = [
                "What was learned by trying the product" in b["system"] for b in s.asked if isinstance(b["system"], str)
            ]
            assert told.count(True) == told.count(False) == 3

    run(go())
    shutil.rmtree(ROOT / "results" / "raw" / place(tmp_path).name, ignore_errors=True)


def test_usage_is_read_from_whole_and_streamed_answers() -> None:
    whole = b'{"usage": {"input_tokens": 5, "output_tokens": 7, "cache_read_input_tokens": 3, "cache_creation_input_tokens": 2}}'
    stream = b'data: {"type":"message_start","message":{"usage":{"input_tokens":5,"output_tokens":1,"cache_read_input_tokens":3,"cache_creation_input_tokens":2}}}\n\ndata: {"type":"message_delta","usage":{"output_tokens":7}}\n\n'
    assert read_usage(whole, "anthropic") == read_usage(stream, "anthropic") == Usage(5, 7, 3, 2)
    chat = b'data: {"choices":[]}\n\ndata: {"usage":{"prompt_tokens":9,"completion_tokens":4,"prompt_tokens_details":{"cached_tokens":6}}}\n\ndata: [DONE]\n\n'
    assert read_usage(chat, "chat") == Usage(3, 4, 6)
    own = b'data: {"type":"response.completed","response":{"usage":{"input_tokens":9,"output_tokens":4,"input_tokens_details":{"cached_tokens":6}}}}\n\n'
    assert read_usage(own, "responses") == Usage(3, 4, 6)
    assert read_usage(b"data: {", "chat") is None


def test_every_run_can_be_traced_with_its_score(tmp_path: Path, monkeypatch: Any) -> None:
    from harness.tracing import LangSmith

    from .test_tracing import Client

    client, t = Client(), task("b28")
    monkeypatch.setattr(runs.Runner, "traces", None, raising=False)
    original = runs.Runner.__init__

    def with_traces(self: Any, *a: Any) -> None:
        original(self, *a)
        self.traces = LangSmith("p", client=client)

    monkeypatch.setattr(runs.Runner, "__init__", with_traces)
    record, _ = play(tmp_path, ["A"], [t], worker(BACK_DOOR, t["correct"]["design"]))
    assert [r["run_type"] for r in client.made] == ["chain", "llm"]
    assert client.scores == [("correct", 1.0)]
    assert client.tokens() == record.rows[0]["usage"]["output"]
    assert "the-real-key" not in repr(client.made) + repr(client.ended)


def test_every_model_name_makes_a_usable_folder() -> None:
    names = {
        use: runs.record_path("x", ModelChoice(use=use)).parent.name
        for use in ("qwen3.5:4b", "openrouter/a/b:free", "claude")
    }
    assert names == {"qwen3.5:4b": "x-qwen3.5-4b", "openrouter/a/b:free": "x-b-free", "claude": "x-claude"}
