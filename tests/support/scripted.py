"""A stand-in for an AI model, for tests only: it plays back turns that a test wrote."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from harness.connect import Tool
from harness.models import Call, Message, Price, Purse, Reply, Usage, rough_tokens

Turn = str | list[tuple[str, dict[str, Any]]]


class Scripted:
    def __init__(
        self,
        turns: list[Turn | Callable[[list[Message]], Turn]],
        name: str = "scripted",
        sees_images: bool = True,
        tokens: int = 200,
    ) -> None:
        self.name, self.sees_images, self._turns, self._tokens = name, sees_images, list(turns), tokens
        self.heard: list[list[Message]] = []
        self.system = ""

    async def close(self) -> None:
        pass

    async def ask(self, system: str, messages: list[Message], tools: list[Tool], purse: Purse) -> Reply:
        price = Price(1, 5, 0.1, 1.25)
        size = rough_tokens(system, messages, tools)
        most = purse.allow(price, size, 4096)
        self.system = system
        self.heard.append(list(messages))
        if not self._turns:
            raise AssertionError("the script has no more turns")
        turn = self._turns.pop(0)
        if callable(turn):
            turn = turn(messages)
        usage = Usage(min(1000, size), min(self._tokens, most))
        purse.pay(usage, usage.cost(price))
        n = len(self.heard)
        if isinstance(turn, str):
            return Reply(Message("assistant", turn), usage, usage.cost(price), 0)
        return Reply(
            Message("assistant", calls=tuple(Call(f"c{n}_{i}", k, a) for i, (k, a) in enumerate(turn))),
            usage,
            usage.cost(price),
            0,
        )
