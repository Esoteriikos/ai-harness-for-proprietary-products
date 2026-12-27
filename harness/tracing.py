"""Traces of a request for LangSmith: every model call with its tokens and cost, and every action.

Off unless the config asks for it, because it sends what the AI reads and writes to an outside service. A trace that
cannot be sent never stops the work.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from typing import Any, Protocol

from .connect import Tool
from .errors import HarnessError
from .models import Message, Model, Purse, Reply, Usage

log = logging.getLogger(__name__)


class Span(Protocol):
    """One step in a trace. Steps can hold other steps."""

    def child(self, name: str, kind: str, inputs: dict[str, Any], about: dict[str, Any] | None = None) -> Span: ...
    def end(
        self, outputs: dict[str, Any] | None = None, error: str | None = None, about: dict[str, Any] | None = None
    ) -> None: ...
    def score(self, name: str, value: float) -> None: ...


class Off:
    """No tracing."""

    def child(self, name: str, kind: str, inputs: dict[str, Any], about: dict[str, Any] | None = None) -> Span:
        return self

    def end(
        self, outputs: dict[str, Any] | None = None, error: str | None = None, about: dict[str, Any] | None = None
    ) -> None:
        pass

    def score(self, name: str, value: float) -> None:
        pass


def _calm(work: Callable[[], Any]) -> Any:
    try:
        return work()
    except Exception as e:
        log.warning("The trace was not sent: %s", e)
        return None


class LangSmithSpan:
    def __init__(self, run: Any) -> None:
        self._run = run
        _calm(run.post)

    def child(self, name: str, kind: str, inputs: dict[str, Any], about: dict[str, Any] | None = None) -> Span:
        run = _calm(
            lambda: self._run.create_child(name=name, run_type=kind, inputs=inputs, extra={"metadata": about or {}})
        )
        return LangSmithSpan(run) if run is not None else Off()

    def end(
        self, outputs: dict[str, Any] | None = None, error: str | None = None, about: dict[str, Any] | None = None
    ) -> None:
        def finish() -> None:
            self._run.end(outputs=outputs or {}, error=error, metadata=about or {})
            self._run.patch()

        _calm(finish)

    def score(self, name: str, value: float) -> None:
        _calm(
            lambda: self._run.client.create_feedback(self._run.id, key=name, score=value, trace_id=self._run.trace_id)
        )


class LangSmith:
    """Sends traces to one LangSmith project. With `content` off, only sizes, tokens, cost and times are sent."""

    def __init__(self, project: str, content: bool = True, client: Any = None) -> None:
        if client is None:
            if not os.environ.get("LANGSMITH_API_KEY"):
                raise HarnessError(
                    "No key for LangSmith.", "set the environment variable LANGSMITH_API_KEY, or turn tracing off"
                )
            try:
                from langsmith import Client
            except ImportError as e:
                raise HarnessError(
                    "LangSmith's package is not installed.", "install it with: uv sync --extra langsmith"
                ) from e

            def sizes(values: dict[str, Any]) -> dict[str, Any]:
                return {k: f"({len(str(v))} letters)" for k, v in values.items()}

            hide = {} if content else {"hide_inputs": sizes, "hide_outputs": sizes}
            client = Client(**hide)
        self.client, self.project = client, project

    def start(self, name: str, inputs: dict[str, Any], about: dict[str, Any] | None = None) -> Span:
        from langsmith.run_trees import RunTree

        run = _calm(
            lambda: RunTree(
                name=name,
                run_type="chain",
                inputs=inputs,
                project_name=self.project,
                client=self.client,
                extra={"metadata": about or {}},
            )
        )
        return LangSmithSpan(run) if run is not None else Off()

    def flush(self) -> None:
        _calm(self.client.flush)


def usage_about(provider: str, model: str, usage: Usage, cost: float) -> dict[str, Any]:
    """Tokens and cost in the form LangSmith adds up."""
    whole = usage.input + usage.cache_read + usage.cache_write
    return {
        "ls_provider": provider,
        "ls_model_name": model,
        "usage_metadata": {
            "input_tokens": whole,
            "output_tokens": usage.output,
            "total_tokens": whole + usage.output,
            "input_token_details": {"cache_read": usage.cache_read, "cache_creation": usage.cache_write},
            "total_cost": cost,
        },
    }


def readable(m: Message) -> dict[str, Any]:
    """A turn as LangSmith shows it. Pictures are named, not sent."""
    text = [m.text, *(f"[{a.call}] {a.text}" for a in m.answers)]
    pictures = len(m.images) + sum(len(a.images) for a in m.answers)
    text += [f"({pictures} pictures)"] if pictures else []
    calls = [{"id": c.id, "name": c.name, "args": c.args} for c in m.calls]
    return {"role": m.role, "content": "\n".join(t for t in text if t), **({"tool_calls": calls} if calls else {})}


class Traced:
    """A model whose calls appear in a trace. Each shows what is new since the last one, not the whole conversation."""

    def __init__(self, model: Model, span: Span) -> None:
        self._model, self._span, self._seen = model, span, 0
        self.name, self.sees_images = model.name, model.sees_images

    async def ask(self, system: str, messages: list[Message], tools: list[Tool], purse: Purse) -> Reply:
        new = messages[self._seen :] if self._seen < len(messages) else messages
        first = [{"role": "system", "content": system}] if not self._seen else []
        span = self._span.child(
            self.name, "llm", {"messages": [*first, *map(readable, new)], "earlier_messages": len(messages) - len(new)}
        )
        self._seen = len(messages) + 1
        try:
            reply = await self._model.ask(system, messages, tools, purse)
        except BaseException as e:
            span.end(error=f"{type(e).__name__}: {e}")
            raise
        span.end(
            {"messages": [readable(reply.message)]},
            about=usage_about(type(self._model).__name__.lower(), self.name, reply.usage, reply.cost),
        )
        return reply

    async def close(self) -> None:
        await self._model.close()
