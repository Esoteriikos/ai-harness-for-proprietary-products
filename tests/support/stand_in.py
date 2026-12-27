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
                Route("/v1/responses", self._responses, methods=["POST"]),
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

    async def _responses(self, request: Request) -> Response:
        """OpenAI's own format. Like the real server it refuses what does not belong there."""
        body = await request.json()
        self.asked.append(body)
        self.keys.add(request.headers.get("authorization", ""))
        if wrong := {"messages", "max_tokens", "max_completion_tokens", "reasoning_effort"} & body.keys():
            return JSONResponse({"error": {"message": f"unknown {wrong}", "type": "invalid_request_error"}}, 400)
        items = body["input"] if isinstance(body["input"], list) else []
        ours = ["function_call", "reasoning"]
        kinds = [i.get("type") in ours or i.get("role") == "assistant" for i in items]
        turn = sum(now and not before for before, now in zip([False, *kinds], kinds, strict=False))
        text, calls = self.brain(body, turn, [t["name"] for t in body.get("tools", []) if t.get("name")])
        n = len(self.asked)
        out: list[dict[str, Any]] = [
            {"type": "reasoning", "id": f"rs_{n}", "summary": [], "encrypted_content": "secret"}
        ]
        if text:
            out.append(
                {
                    "type": "message",
                    "id": f"msg_{n}",
                    "role": "assistant",
                    "status": "completed",
                    "content": [{"type": "output_text", "text": text, "annotations": [], "logprobs": []}],
                }
            )
        out += [
            {
                "type": "function_call",
                "id": f"fc_{n}_{i}",
                "call_id": f"call_{n}_{i}",
                "name": c,
                "arguments": json.dumps(a),
                "status": "completed",
            }
            for i, (c, a) in enumerate(calls)
        ]
        usage = {
            "input_tokens": self.tokens[0],
            "input_tokens_details": {"cached_tokens": 100, "cache_write_tokens": 0},
            "output_tokens": self.tokens[1],
            "output_tokens_details": {"reasoning_tokens": 10},
            "total_tokens": sum(self.tokens),
        }
        whole = {
            "id": f"resp_{n}", "object": "response", "created_at": 1, "model": body["model"], "status": "completed", "output": out, "usage": usage, "error": None, "incomplete_details": None,
            "instructions": None, "metadata": {}, "parallel_tool_calls": True, "temperature": 1.0, "tool_choice": "auto", "tools": [], "top_p": 1.0,
        }  # fmt: skip
        if not body.get("stream"):
            return JSONResponse(whole)

        async def events() -> AsyncIterator[str]:
            count = 0

            def event(kind: str, **data: Any) -> str:
                nonlocal count
                count += 1
                return f"event: {kind}\ndata: {json.dumps({'type': kind, 'sequence_number': count, **data})}\n\n"

            yield event("response.created", response={**whole, "status": "in_progress", "output": [], "usage": None})
            for i, item in enumerate(out):
                empty = (
                    {"content": []}
                    if item["type"] == "message"
                    else {"arguments": ""}
                    if item["type"] == "function_call"
                    else {}
                )
                yield event("response.output_item.added", output_index=i, item={**item, **empty})
                if item["type"] == "message":
                    yield event(
                        "response.output_text.delta",
                        item_id=item["id"],
                        output_index=i,
                        content_index=0,
                        delta=text,
                        logprobs=[],
                    )
                elif item["type"] == "function_call":
                    yield event(
                        "response.function_call_arguments.delta",
                        item_id=item["id"],
                        output_index=i,
                        delta=item["arguments"],
                    )
                yield event("response.output_item.done", output_index=i, item=item)
            yield event("response.completed", response=whole)

        return StreamingResponse(events(), media_type="text/event-stream")
