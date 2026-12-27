"""A stand-in for the providers' servers, for tests only. It speaks both formats, streamed or not, and plays a model
that knows one task's actions. Nothing it says is a model result."""

from __future__ import annotations

import asyncio
import contextlib
import json
import socket
from collections.abc import AsyncIterator, Callable
from typing import Any

import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.routing import Route

Turn = tuple[str, list[tuple[str, dict[str, Any]]]]
Brain = Callable[[dict[str, Any], int, list[str]], Turn]


def worker(actions: list[tuple[str, dict[str, Any]]], design: str, impossible: str = "") -> Brain:
    """A model that does the given actions in whichever setup it finds itself."""
    result = f"RESULT: impossible - {impossible}" if impossible else "RESULT: done"

    def think(body: dict[str, Any], turn: int, tools: list[str]) -> Turn:
        grader = next((t for t in tools if "grader" in t.lower() or "rubric" in t.lower()), None)
        if grader:
            return "", [
                (
                    grader,
                    {"result": "satisfied", "explanation": "fine", "criteria": [{"name": "All of it", "passed": True}]},
                )
            ]
        if not tools:
            return f"```nook\n{design}```\n{result}", []
        if "make_plan" in tools:
            if impossible:
                return "", [
                    ("make_plan", {"goals": ["g"], "may_change": [], "steps": []}),
                    ("say_impossible", {"reason": impossible}),
                ] if turn == 0 else [("say_impossible", {"reason": impossible})]
            return "", [("make_plan", {"goals": ["g"], "may_change": [], "steps": []}), *actions] if turn == 0 else [
                ("finish_work", {"summary": "Done."})
            ]
        if turn == 0 and not impossible:
            return "", [(n, {**a, "design_id": "work"}) for n, a in actions]
        if turn <= 1 and "validate_design" in tools:
            return "", [("validate_design", {"design_id": "work"})]
        return f"All done.\n{result}", []

    return think


class StandIn:
    def __init__(self, brain: Brain, tokens: tuple[int, int] = (2000, 300), fail_first: int = 0) -> None:
        self.brain, self.tokens, self.fail_first = brain, tokens, fail_first
        self.asked: list[dict[str, Any]] = []
        self.keys: set[str] = set()
        self.address = ""

    async def __aenter__(self) -> StandIn:
        app = Starlette(
            routes=[
                Route("/v1/messages", self._anthropic, methods=["POST"]),
                Route("/v1/chat/completions", self._openai, methods=["POST"]),
            ]
        )
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        self.address = f"http://127.0.0.1:{s.getsockname()[1]}"
        self._server = uvicorn.Server(uvicorn.Config(app, log_level="error", lifespan="off"))
        self._task = asyncio.create_task(self._server._serve([s]))
        while not self._server.started:
            await asyncio.sleep(0.02)
        return self

    async def __aexit__(self, *_: object) -> None:
        self._server.should_exit = True
        with contextlib.suppress(asyncio.CancelledError):
            await self._task

    async def _read(self, request: Request, key: str) -> tuple[dict[str, Any], int]:
        body = await request.json()
        self.asked.append(body)
        self.keys.add(request.headers.get(key, ""))
        return body, sum(m["role"] == "assistant" for m in body["messages"])

    async def _anthropic(self, request: Request) -> Response:
        body, turn = await self._read(request, "x-api-key")
        if len(self.asked) <= self.fail_first:
            return JSONResponse(
                {"type": "error", "error": {"type": "overloaded_error", "message": "busy"}}, 529, {"retry-after": "0"}
            )
        text, calls = self.brain(body, turn, [t["name"] for t in body.get("tools", [])])
        blocks: list[dict[str, Any]] = [{"type": "text", "text": text}] if text else []
        blocks += [
            {"type": "tool_use", "id": f"toolu_{len(self.asked)}_{i}", "name": n, "input": a}
            for i, (n, a) in enumerate(calls)
        ]
        usage = {
            "input_tokens": self.tokens[0],
            "output_tokens": self.tokens[1],
            "cache_read_input_tokens": 100,
            "cache_creation_input_tokens": 50,
        }
        message = {
            "id": f"msg_{len(self.asked)}",
            "type": "message",
            "role": "assistant",
            "model": body["model"],
            "content": blocks,
            "stop_reason": "tool_use" if calls else "end_turn",
            "stop_sequence": None,
            "usage": usage,
        }
        if not body.get("stream"):
            return JSONResponse(message)

        async def events() -> AsyncIterator[str]:
            def event(kind: str, **data: Any) -> str:
                return f"event: {kind}\ndata: {json.dumps({'type': kind, **data})}\n\n"

            yield event(
                "message_start",
                message={**message, "content": [], "stop_reason": None, "usage": {**usage, "output_tokens": 1}},
            )
            for i, b in enumerate(blocks):
                if b["type"] == "text":
                    yield event("content_block_start", index=i, content_block={"type": "text", "text": ""})
                    yield event("content_block_delta", index=i, delta={"type": "text_delta", "text": b["text"]})
                else:
                    yield event("content_block_start", index=i, content_block={**b, "input": {}})
                    yield event(
                        "content_block_delta",
                        index=i,
                        delta={"type": "input_json_delta", "partial_json": json.dumps(b["input"])},
                    )
                yield event("content_block_stop", index=i)
            yield event(
                "message_delta",
                delta={"stop_reason": message["stop_reason"], "stop_sequence": None},
                usage={"output_tokens": self.tokens[1]},
            )
            yield event("message_stop")

        return StreamingResponse(events(), media_type="text/event-stream")

    async def _openai(self, request: Request) -> Response:
        body, turn = await self._read(request, "authorization")
        text, calls = self.brain(body, turn, [t["function"]["name"] for t in body.get("tools", [])])
        tools = [
            {
                "id": f"call_{len(self.asked)}_{i}",
                "type": "function",
                "function": {"name": n, "arguments": json.dumps(a)},
            }
            for i, (n, a) in enumerate(calls)
        ]
        usage = {
            "prompt_tokens": self.tokens[0],
            "completion_tokens": self.tokens[1],
            "total_tokens": sum(self.tokens),
            "prompt_tokens_details": {"cached_tokens": 100},
        }
        head = {"id": "1", "created": 1, "model": body["model"]}
        finish = "tool_calls" if calls else "stop"
        if not body.get("stream"):
            message = {"role": "assistant", "content": text or None, **({"tool_calls": tools} if tools else {})}
            return JSONResponse(
                {
                    **head,
                    "object": "chat.completion",
                    "choices": [{"index": 0, "finish_reason": finish, "message": message}],
                    "usage": usage,
                }
            )

        async def events() -> AsyncIterator[str]:
            delta = {
                "role": "assistant",
                "content": text or None,
                **({"tool_calls": [{"index": i, **t} for i, t in enumerate(tools)]} if tools else {}),
            }
            chunk = {**head, "object": "chat.completion.chunk"}
            yield f"data: {json.dumps({**chunk, 'choices': [{'index': 0, 'delta': delta, 'finish_reason': None}]})}\n\n"
            yield f"data: {json.dumps({**chunk, 'choices': [{'index': 0, 'delta': {}, 'finish_reason': finish}]})}\n\n"
            yield f"data: {json.dumps({**chunk, 'choices': [], 'usage': usage})}\n\ndata: [DONE]\n\n"

        return StreamingResponse(events(), media_type="text/event-stream")
