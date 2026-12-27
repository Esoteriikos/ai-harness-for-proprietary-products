"""One door to the AI models for every setup.

Each setup gets its own address here instead of a key. All calls therefore use the same model with the same settings,
are measured in the same way, and stop at the same limits. The real key never reaches a setup or its sandbox.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import socket
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

import httpx
import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.routing import Route

from harness.config import ModelChoice
from harness.errors import LimitReached, ModelError
from harness.models import HOUR, KEYS, PICTURE, URLS, Price, Purse, Usage, price_of, split
from harness.tracing import Off, Span, usage_about

UPSTREAM = {
    "anthropic": "https://api.anthropic.com",
    "openai": "https://api.openai.com/v1",
    **{k: v.rstrip("/") for k, v in URLS.items()},
}
SAMPLING = ("temperature", "top_p", "top_k", "presence_penalty", "frequency_penalty", "seed")


@dataclass
class Settings:
    """What every setup shares."""

    choice: ModelChoice
    provider: str = ""
    model: str = ""
    price: Price = field(default_factory=lambda: Price(0, 0, 0, 0))
    key: str = ""
    upstream: str = ""

    @classmethod
    def of(cls, choice: ModelChoice) -> Settings:
        provider, model = split(choice)
        price = price_of(choice, provider, model)
        if price is None:
            raise ModelError(
                f"The price of `{model}` is not known.", "give it with --price IN OUT, in US dollars per million tokens"
            )
        name = choice.key_env or KEYS.get(provider, "")
        key = os.environ.get(name, "") if name else ""
        if not key and provider != "private":
            raise ModelError(f"No key for {provider}.", f"set the environment variable {name}")
        return cls(choice, provider, model, price, key, (choice.url or UPSTREAM.get(provider, "")).rstrip("/"))

    @property
    def dialect(self) -> str:
        """How the setups talk: Anthropic's format, OpenAI's Responses, or the chat format that all others speak."""
        if self.provider == "anthropic":
            return "anthropic"
        return self.choice.format or ("responses" if self.provider == "openai" else "chat")


@dataclass
class Meter:
    """The purse and the record of one run."""

    purse: Purse
    log: list[dict[str, Any]] = field(default_factory=list)
    stopped: str = ""
    failed: str = ""  # why the provider did not answer the latest call, or nothing when it did
    trace: Span = field(default_factory=Off)
    open_call: tuple[int, int] | None = None  # the size of a call that is still running
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def settle(self, price: Price, seconds: float = 60) -> None:
        """Waits for a call that its setup gave up on, so that its cost is known. If it takes too long, the most it can
        have cost is assumed."""
        try:
            await asyncio.wait_for(self.lock.acquire(), seconds)
            self.lock.release()
        except TimeoutError:
            if self.open_call:
                self.purse.pay_for_lost(price, *self.open_call)


class GaveUp(Exception):
    """The setup no longer waits for this answer."""


class Gateway:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.meters: dict[str, Meter] = {}
        self._server: uvicorn.Server | None = None
        self._task: asyncio.Task[None] | None = None
        self._http = httpx.AsyncClient(timeout=httpx.Timeout(HOUR, connect=30))
        self.address = ""

    async def __aenter__(self) -> Gateway:
        app = Starlette(routes=[Route("/{run}/{rest:path}", self._handle, methods=["POST"])])
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        self.address = f"http://127.0.0.1:{s.getsockname()[1]}"
        self._server = uvicorn.Server(uvicorn.Config(app, log_level="error", lifespan="off"))
        self._server.install_signal_handlers = lambda: None  # type: ignore[attr-defined]
        self._task = asyncio.create_task(self._server.serve(sockets=[s]))
        while not self._server.started:
            await asyncio.sleep(0.02)
        return self

    async def __aexit__(self, *_: object) -> None:
        if self._server and self._task:
            self._server.should_exit = self._server.force_exit = True
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
        await self._http.aclose()

    def url(self, run: str) -> str:
        """The base address for a client of the model's own SDK."""
        return f"{self.address}/{run}" + ("" if self.settings.dialect == "anthropic" else "/v1")

    def choice(self, run: str) -> ModelChoice:
        """The same model for the harness's own model connection."""
        s = self.settings
        use = f"anthropic/{s.model}" if s.dialect == "anthropic" else s.model
        return ModelChoice(
            use=use,
            url=self.url(run),
            format=None if s.dialect == "anthropic" else s.dialect,
            price=(s.price.input, s.price.output),
            effort=s.choice.effort,
            max_output_tokens=s.choice.max_output_tokens,
            sees_images=s.choice.sees_images is not False,
        )

    async def _handle(self, request: Request) -> Response:
        s, meter = self.settings, self.meters.get(request.path_params["run"])
        path = request.path_params["rest"].removeprefix("v1/")
        if meter is None or path != {"anthropic": "messages", "responses": "responses"}.get(
            s.dialect, "chat/completions"
        ):
            return _error(404, "unknown address")
        body = json.loads(await request.body())
        self._same_settings(body)
        size = _tokens(body)
        # One call at a time within a run, so that two answers cannot both use the last of the money.
        await meter.lock.acquire()
        try:
            try:
                most = meter.purse.allow(s.price, size, s.choice.max_output_tokens)
            except LimitReached as e:
                meter.stopped = e.message
                meter.lock.release()
                return _error(402, e.message)
            if s.dialect == "responses":
                body["max_output_tokens"] = most
            else:
                old = s.dialect == "anthropic" or s.provider == "private"
                body["max_tokens" if old else "max_completion_tokens"] = most
            if s.dialect == "anthropic":
                url = f"{s.upstream}/v1/messages"
                headers = {
                    "x-api-key": s.key,
                    "anthropic-version": request.headers.get("anthropic-version", "2023-06-01"),
                }
                if beta := request.headers.get("anthropic-beta"):
                    headers["anthropic-beta"] = beta
            else:
                url, headers = f"{s.upstream}/{path}", {"authorization": f"Bearer {s.key or 'none'}"}
            sent = self._http.build_request("POST", url, json=body, headers=headers)
            meter.open_call = (size, most)
            span = meter.trace.child(s.model, "llm", {"messages": readable_request(body)})
            answer = await self._answer(sent, request)
        except BaseException as e:
            if meter.open_call and not isinstance(e, httpx.ConnectError | httpx.ConnectTimeout):
                meter.purse.pay_for_lost(s.price, size, most)
            meter.open_call, meter.failed = None, f"no connection: {type(e).__name__}"
            meter.lock.release()
            meter.trace.child(s.model, "llm", {}).end(error=meter.failed)
            if isinstance(e, GaveUp):
                meter.failed = ""
                return _error(499, "the setup gave up on this answer")
            if isinstance(e, httpx.HTTPError):
                return _error(502, meter.failed)
            raise
        kind = answer.headers.get("content-type", "application/json")
        kept = {k: v for k, v in answer.headers.items() if k in ("retry-after", "request-id")}
        return StreamingResponse(self._pass_on(answer, meter, body, size, most, span), answer.status_code, kept, kind)

    async def _answer(self, sent: httpx.Request, request: Request) -> httpx.Response:
        """The provider's answer. When the setup has gone away meanwhile, the provider is told to stop."""
        work = asyncio.create_task(self._http.send(sent, stream=True))
        try:
            while not work.done():
                await asyncio.wait({work}, timeout=1)
                if not work.done() and await request.is_disconnected():
                    raise GaveUp
            return work.result()
        finally:
            if not work.done():
                work.cancel()

    async def _pass_on(
        self, answer: httpx.Response, meter: Meter, body: dict[str, Any], size: int, most: int, span: Span
    ) -> AsyncIterator[bytes]:
        parts: list[bytes] = []
        whole = False
        try:
            async for part in answer.aiter_bytes():
                parts.append(part)
                yield part
            whole = True
        finally:
            await answer.aclose()
            data = b"".join(parts)
            if answer.status_code < 400:
                usage = read_usage(data, self.settings.dialect)
                if usage is None or not whole:  # cut off before the numbers came
                    usage = Usage(input=size, output=most)
                    meter.purse.pay_for_lost(self.settings.price, size, most)
                else:
                    meter.purse.pay(usage, usage.cost(self.settings.price))
                meter.failed = ""
            else:
                usage = Usage()
                # A refused request is the setup's doing. These are not.
                outside = answer.status_code in (401, 403, 408, 429) or answer.status_code >= 500
                meter.failed = (
                    f"the provider answered {answer.status_code}: {data[:200].decode(errors='replace')}"
                    if outside
                    else ""
                )
            meter.log.append(
                {
                    "status": answer.status_code,
                    "usage": usage.__dict__,
                    "messages": len(body.get("messages", [])),
                    "answer": data.decode(errors="replace")[-20_000:],
                }
            )
            answered = {"answer": data.decode(errors="replace")[-20_000:]}
            error = None if answer.status_code < 400 else f"HTTP {answer.status_code}"
            cost = usage.cost(self.settings.price)
            span.end(answered, error, usage_about(self.settings.provider, self.settings.model, usage, cost))
            meter.open_call = None
            meter.lock.release()

    def _same_settings(self, body: dict[str, Any]) -> None:
        s = self.settings
        body["model"] = s.model
        for name in (*SAMPLING, "max_tokens", "max_completion_tokens", "max_output_tokens", "reasoning_effort"):
            body.pop(name, None)
        if s.dialect == "anthropic":
            body["output_config"] = {
                **(body.get("output_config") or {}),
                **({"effort": s.choice.effort} if s.choice.effort else {}),
            }
            if not body["output_config"]:
                del body["output_config"]
            # Not every library asks for prompt caching. Without it, a setup would look dearer than it has to be.
            if '"cache_control"' not in json.dumps(body):
                body["cache_control"] = {"type": "ephemeral"}
            # Current Claude models refuse a forced tool call, which some libraries send for structured answers.
            if (body.get("tool_choice") or {}).get("type") in ("any", "tool"):
                body["tool_choice"] = {"type": "auto"}
            if "haiku-4-5" not in s.model:
                body["thinking"] = {"type": "adaptive"}
        elif s.dialect == "responses":
            if s.choice.effort:
                body["reasoning"] = {**(body.get("reasoning") or {}), "effort": s.choice.effort}
        else:
            if s.provider == "ollama":
                body.pop("tool_choice", None)  # its server does not know it
            body["messages"] = pictures_as_messages(body.get("messages", []))
            if s.choice.effort:
                body["reasoning_effort"] = s.choice.effort
            if body.get("stream"):
                body["stream_options"] = {"include_usage": True}


def readable_request(body: dict[str, Any]) -> list[Any]:
    """The last messages of a request, for a trace. Pictures are named, not sent."""

    def short(v: Any) -> Any:
        if isinstance(v, str):
            return "(a picture)" if v.startswith(PICTURES) else v
        if isinstance(v, dict):
            return {k: short(x) for k, x in v.items()}
        return [short(x) for x in v] if isinstance(v, list) else v

    said = body.get("messages") or body.get("input") or []
    said = said if isinstance(said, list) else [{"role": "user", "content": said}]
    system = body.get("system") or body.get("instructions")
    first = [{"role": "system", "content": system}] if system and len(said) <= 2 else []
    return [short(m) for m in [*first, *said[-6:]]]


def _error(status: int, text: str) -> JSONResponse:
    return JSONResponse(
        {"type": "error", "error": {"type": "limit_reached" if status == 402 else "not_found", "message": text}}, status
    )


def pictures_as_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The chat format has no place for a picture in a tool's answer. One library sends it there all the same, and
    another as thousands of letters. Both become a message after the tools' answers, as this harness sends it."""
    out: list[dict[str, Any]] = []
    waiting: list[dict[str, Any]] = []
    for m in [*messages, {"role": ""}]:
        if m["role"] != "tool":
            if waiting:
                out.append({"role": "user", "content": waiting})
                waiting = []
            if m["role"]:
                out.append(m)
            continue
        parts = m.get("content")
        if isinstance(parts, str) and '"image-data"' in parts[:200]:
            with contextlib.suppress(ValueError):
                parts = json.loads(parts)
        if not isinstance(parts, list):
            out.append(m)
            continue
        words = []
        for p in parts:
            if p.get("type") == "image_url":
                waiting.append(p)
            elif p.get("type") == "image-data":
                kind = p.get("mediaType", "image/png")
                waiting.append({"type": "image_url", "image_url": {"url": f"data:{kind};base64,{p['data']}"}})
            else:
                words.append(p.get("text") or json.dumps(p))
        out.append({**m, "content": "\n".join(words) or "The picture follows."})
    return out


PICTURES = ("iVBOR", "/9j/", "UklGR", "R0lGOD", "data:image")  # how PNG, JPEG, WebP and GIF begin when sent as text


def _tokens(value: Any) -> int:
    """A high estimate of a request's size: two bytes to a token, and the most a picture can take."""
    if isinstance(value, str):
        return PICTURE if value.startswith(PICTURES) else len(value.encode()) // 2 + 1
    if isinstance(value, dict):
        return sum(_tokens(v) + len(k) // 2 + 1 for k, v in value.items())
    return sum(map(_tokens, value)) if isinstance(value, list) else 1


def read_usage(data: bytes, dialect: str) -> Usage | None:
    """The token counts in an answer, streamed or not."""
    text = data.decode(errors="replace")
    events: list[Any] = []
    if text.lstrip().startswith("{"):
        events = [json.loads(text)]
    else:
        for line in text.splitlines():
            if line.startswith("data:") and line[5:].strip() != "[DONE]":
                with contextlib.suppress(ValueError):
                    events.append(json.loads(line[5:]))
    seen: dict[str, int] = {}
    for e in events:
        for u in (
            (e.get("response") or {}).get("usage") if isinstance(e.get("response"), dict) else None,
            e.get("usage"),
            (e.get("message") or {}).get("usage") if isinstance(e.get("message"), dict) else None,
        ):
            if isinstance(u, dict):
                if details := u.get("prompt_tokens_details") or u.get("input_tokens_details"):
                    seen["cached"] = details.get("cached_tokens") or 0
                    seen["written"] = details.get("cache_write_tokens") or 0
                seen |= {k: v for k, v in u.items() if isinstance(v, int)}
    if dialect == "anthropic":
        if "output_tokens" not in seen:
            return None
        return Usage(
            seen.get("input_tokens", 0),
            seen["output_tokens"],
            seen.get("cache_read_input_tokens", 0),
            seen.get("cache_creation_input_tokens", 0),
        )
    into, out = ("input_tokens", "output_tokens") if dialect == "responses" else ("prompt_tokens", "completion_tokens")
    if out not in seen:
        return None
    cached, written = seen.get("cached", 0), seen.get("written", 0)
    return Usage(seen.get(into, 0) - cached - written, seen[out], cached, written)
