"""AI models behind one small interface.

A conversation is kept in the harness's own form, so that another model can take it over at any point.
Two official SDKs cover the providers: `anthropic`, and `openai` for OpenAI and every server that speaks its chat format.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Protocol

from .config import ModelChoice
from .connect import Tool
from .errors import LimitReached, ModelError

SHORT = {
    "claude": "anthropic/claude-opus-5-6",
    "openai": "openai/gpt-6.1-terra",
    "gemini": "gemini/gemini-3.8-flash",
    "ollama": "ollama/gemma4:31b",
}
KEYS = {
    "anthropic": "ANTHROPIC_API_KEY",
    "openai": "OPENAI_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
    "ollama": "OLLAMA_API_KEY",
}
URLS = {
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/",
    "openrouter": "https://openrouter.ai/api/v1",
    "ollama": "https://ollama.com/v1",
}
BLIND = {
    "beam",
    "ergo",
    "gpt-oss",
    "glm-5.2",
    "glm-5.3",
    "kimi-k2.7-code",
    "nemotron-3-super",
    "nemotron-3-ultra",
}  # Ollama's hosted models without pictures


@dataclass(frozen=True)
class Price:
    """US dollars per million tokens."""

    input: float
    output: float
    cache_read: float
    cache_write: float
    long_from: int = 0  # some models cost more when the input is longer than this
    long_times: float = 1

    def times(self, input_tokens: int) -> float:
        return self.long_times if self.long_from and input_tokens > self.long_from else 1


# Read from the providers' price pages on 26 December 2026. Gemini's price is the one that applies from January 2027.
PRICES = {
    "claude-fable-5-2": Price(8, 40, 0.20, 10),
    "claude-opus-5-6": Price(4, 20, 0.20, 5),
    "claude-opus-5-5": Price(4, 20, 0.20, 5),
    "claude-sonnet-5-6": Price(2, 10, 0.10, 2.5),
    "claude-sonnet-5-5": Price(2, 10, 0.10, 2.5),
    "claude-haiku-5-5": Price(0.10, 0.50, 0.01, 0.125, 100_000, 5),
    "gpt-6.1-terra": Price(1, 5, 0.05, 1.25),
    "gpt-6-luna": Price(0.10, 0.50, 0.01, 0.125),
    "gpt-5.4-mini": Price(0.75, 4.50, 0.075, 0.75),
    "gemini-3.8-flash": Price(1.50, 7.50, 0.15, 1.50),
    # Ollama's hosted models, at the price of its busy hours
    "gemma4": Price(0.14, 0.40, 0.05, 0.14),
    "deepseek-v4.1-flash": Price(0.30, 1.20, 0.006, 0.30),
    "glm-5.3": Price(1.40, 4.40, 0.26, 1.40),
    "glm-5.3-flash": Price(0.15, 0.50, 0.03, 0.15),
    "glm-5.4": Price(1.40, 4.40, 0.26, 1.40),
    "gpt-oss:20b": Price(0.07, 0.30, 0.035, 0.07),
    "gpt-oss:120b": Price(0.15, 0.60, 0.014, 0.15),
    "kimi-k3": Price(3, 15, 0.30, 3),
    "kimi-k3.1-pro": Price(2, 10, 0.20, 2),
    "mimo-v2.6-flash": Price(0.14, 0.28, 0.0028, 0.14),
    "mimo-v2.6-pro": Price(0.435, 0.87, 0.0036, 0.435),
    "minimax-m3.1-flash": Price(0.15, 0.60, 0.015, 0.15),
    "mistral-large-4": Price(0.70, 2.10, 0.07, 0.70),
    "nemotron-3.5-super": Price(0.19, 0.63, 0.025, 0.19),
}


HOUR = 3600.0
PICTURE = 4784  # the most tokens a picture can take, on current Claude models


def price_of(choice: ModelChoice, provider: str, name: str) -> Price | None:
    """The price in the config, or the known one. None when neither is there."""
    if choice.price:
        into, out = choice.price
        return Price(into, out, into, into * (1.25 if provider == "anthropic" else 1))
    short = name.split("/")[-1]
    return (
        PRICES.get(short) or PRICES.get(short.split(":")[0]) or (Price(0, 0, 0, 0) if provider == "private" else None)
    )


@dataclass(frozen=True)
class Usage:
    input: int = 0  # without what was read from or written to the cache
    output: int = 0
    cache_read: int = 0
    cache_write: int = 0

    def __add__(self, o: Usage) -> Usage:
        return Usage(
            self.input + o.input,
            self.output + o.output,
            self.cache_read + o.cache_read,
            self.cache_write + o.cache_write,
        )

    def cost(self, p: Price) -> float:
        return (
            (
                self.input * p.input
                + self.output * p.output
                + self.cache_read * p.cache_read
                + self.cache_write * p.cache_write
            )
            * p.times(self.input + self.cache_read + self.cache_write)
            / 1e6
        )


@dataclass(frozen=True)
class Call:
    id: str
    name: str
    args: dict[str, Any]


@dataclass(frozen=True)
class Answer:
    """What a tool said to one call."""

    call: str
    text: str
    images: tuple[bytes, ...] = ()
    error: bool = False


@dataclass(frozen=True)
class Message:
    """One turn. `raw` is the provider's own form of an assistant turn, used only when the same model reads it again."""

    role: str  # user, assistant or tool
    text: str = ""
    images: tuple[bytes, ...] = ()
    calls: tuple[Call, ...] = ()
    answers: tuple[Answer, ...] = ()
    raw: dict[str, Any] = field(default_factory=dict)

    def dump(self) -> dict[str, Any]:
        d = asdict(self)
        d["images"] = [base64.b64encode(i).decode() for i in self.images]
        for a in d["answers"]:
            a["images"] = [base64.b64encode(i).decode() for i in a["images"]]
        return d

    @classmethod
    def load(cls, d: dict[str, Any]) -> Message:
        def pictures(v: list[str]) -> tuple[bytes, ...]:
            return tuple(base64.b64decode(i) for i in v)

        return cls(
            d["role"], d["text"], pictures(d["images"]), tuple(Call(**c) for c in d["calls"]),
            tuple(Answer(**{**a, "images": pictures(a["images"])}) for a in d["answers"]), d["raw"],
        )  # fmt: skip


@dataclass(frozen=True)
class Reply:
    message: Message
    usage: Usage
    cost: float
    seconds: float
    cut_off: bool = False


class Model(Protocol):
    name: str
    sees_images: bool

    async def ask(self, system: str, messages: list[Message], tools: list[Tool], purse: Purse) -> Reply: ...
    async def close(self) -> None: ...


class Purse:
    """What may still be spent. It is asked before every call, so the limit holds even for the most costly answer."""

    def __init__(self, limit: float) -> None:
        self.limit, self.spent, self.usage, self.calls = limit, 0.0, Usage(), 0

    def allow(self, price: Price, input_tokens: int, wanted: int) -> int:
        """How many tokens the next answer may have."""
        times = price.times(input_tokens)
        left = self.limit - self.spent - input_tokens * max(price.input, price.cache_write) * times / 1e6
        most = wanted if price.output == 0 else int(min(wanted, left * 1e6 / price.output / times))
        if left < 0 or most < min(wanted, 1024):
            raise LimitReached(
                f"The limit of ${self.limit:.2f} leaves too little for another answer (${self.spent:.2f} is spent).",
                "raise limits.per_request",
            )
        return most

    def pay_for_lost(self, price: Price, input_tokens: int, most: int) -> None:
        """Pays for an answer that never arrived in full. The provider may bill it, so the most it can be is assumed."""
        usage = Usage(output=most, **{"cache_write" if price.cache_write > price.input else "input": input_tokens})
        self.pay(usage, usage.cost(price))

    def pay(self, usage: Usage, cost: float) -> None:
        self.usage, self.spent, self.calls = self.usage + usage, self.spent + cost, self.calls + 1


def rough_tokens(system: str, messages: list[Message], tools: list[Tool]) -> int:
    """A high estimate of the input's size: two bytes to a token, and the most a picture can take."""
    letters = len(system) + sum(len(json.dumps(t.schema)) + len(t.description) + 60 for t in tools)
    pictures = 0
    for m in messages:
        letters += (
            len(m.text) + sum(len(json.dumps(c.args)) + 60 for c in m.calls) + sum(len(a.text) + 30 for a in m.answers)
        )
        letters += len(json.dumps(m.raw)) if m.raw else 0
        pictures += len(m.images) + sum(len(a.images) for a in m.answers)
    others = sum(len(t.encode()) - len(t) for m in messages for t in (m.text, *(a.text for a in m.answers)))
    return (letters + others) // 2 + pictures * PICTURE


def split(choice: ModelChoice) -> tuple[str, str]:
    """The provider and the model id behind a choice."""
    use = SHORT.get(choice.use, choice.use)
    if choice.url and not choice.use.startswith("anthropic/"):
        return "private", use
    provider, _, model = use.partition("/")
    if not model or provider not in KEYS:
        raise ModelError(
            f"The model `{choice.use}` is not known.",
            f"use {', '.join(SHORT)}, or provider/model-id with one of {', '.join(KEYS)}",
        )
    return provider, model


def connect(choice: ModelChoice) -> Model:
    provider, name = split(choice)
    key_name = choice.key_env or KEYS.get(provider, "")
    key = os.environ.get(key_name) if key_name else None
    price = price_of(choice, provider, name)
    if not price:
        raise ModelError(
            f"The price of `{name}` is not known, so the spending limit could not be kept.",
            "add `price: [in, out]` in US dollars per million tokens",
        )
    if not key and provider not in ("anthropic", "private"):
        raise ModelError(f"No key for {provider}.", f"set the environment variable {key_name}")
    if choice.key_env and not key:
        raise ModelError(f"The environment variable {choice.key_env} is not set.")
    if provider == "anthropic":
        if choice.effort == "none":
            raise ModelError("Claude models have no effort `none`.", "use `effort: low`")
        # A key that belongs to the provider is not sent to another address.
        return Anthropic(name, choice, price, (key if choice.key_env else "none") if choice.url else key)
    kind = Responses if (choice.format or ("responses" if provider == "openai" else "chat")) == "responses" else OpenAI
    return kind(name, choice, price, key or "none", choice.url or URLS.get(provider), provider)


def _image(data: bytes) -> tuple[str, str]:
    kind = (
        "image/jpeg"
        if data[:3] == b"\xff\xd8\xff"
        else "image/webp"
        if data[8:12] == b"WEBP"
        else "image/gif"
        if data[:3] == b"GIF"
        else "image/png"
    )
    return kind, base64.b64encode(data).decode()


def _settle(e: Exception, purse: Purse, price: Price, size: int, most: int) -> None:
    """After a failed call: stops at a limit that the server keeps, and pays for an answer that was cut off."""
    status = getattr(e, "status_code", None)
    if status == 402:
        raise LimitReached(f"The server says that the money is used up: {e}") from e
    never_sent = "ConnectError" in type(e.__cause__).__name__ or "ConnectTimeout" in type(e.__cause__).__name__
    if status is None and not isinstance(e, TypeError) and not never_sent:
        purse.pay_for_lost(price, size, most)


class Anthropic:
    def __init__(self, name: str, choice: ModelChoice, price: Price, key: str | None) -> None:
        from anthropic import AsyncAnthropic

        self.name, self._choice, self._price = name, choice, price
        self.sees_images = choice.sees_images is not False
        try:
            self._client = AsyncAnthropic(api_key=key, base_url=choice.url, max_retries=4)
        except Exception as e:
            raise ModelError(
                f"No way to sign in to Anthropic: {e}", "set the environment variable ANTHROPIC_API_KEY"
            ) from e

    async def close(self) -> None:
        await self._client.close()

    def _content(self, m: Message) -> list[dict[str, Any]]:
        def picture(i: bytes) -> dict[str, Any]:
            kind, data = _image(i)
            return {"type": "image", "source": {"type": "base64", "media_type": kind, "data": data}}

        if m.role == "assistant":
            if self.name in m.raw:
                return list(m.raw[self.name])
            text = [{"type": "text", "text": m.text}] if m.text else []
            return [*text, *({"type": "tool_use", "id": c.id, "name": c.name, "input": c.args} for c in m.calls)] or [
                {"type": "text", "text": "(no text)"}
            ]
        see = self.sees_images
        blocks = [
            {"type": "tool_result", "tool_use_id": a.call, "is_error": a.error, "content": [{"type": "text", "text": a.text or "done"}, *(picture(i) for i in a.images if see)]}
            for a in m.answers
        ]  # fmt: skip
        return [
            *blocks,
            *(picture(i) for i in m.images if see),
            *([{"type": "text", "text": m.text}] if m.text else []),
        ]

    async def ask(self, system: str, messages: list[Message], tools: list[Tool], purse: Purse) -> Reply:
        import anthropic

        size = rough_tokens(system, messages, tools)
        most = purse.allow(self._price, size, self._choice.max_output_tokens)
        extra: dict[str, Any] = {"output_config": {"effort": self._choice.effort}} if self._choice.effort else {}
        if "haiku-4-5" not in self.name:
            extra["thinking"] = {"type": "adaptive"}
        start = time.monotonic()
        try:
            async with self._client.messages.stream(
                model=self.name, max_tokens=most, system=system, cache_control={"type": "ephemeral"},
                messages=[{"role": "user" if m.role == "tool" else m.role, "content": self._content(m)} for m in messages],
                tools=[{"name": t.name, "description": t.description, "input_schema": t.schema} for t in tools], **extra,
            ) as stream:  # fmt: skip
                r = await stream.get_final_message()
        except asyncio.CancelledError:
            purse.pay_for_lost(self._price, size, most)
            raise
        except anthropic.AuthenticationError as e:
            raise ModelError("Anthropic refused the key.", "check the environment variable ANTHROPIC_API_KEY") from e
        except (anthropic.APIError, TypeError) as e:
            if "authentication method" in str(e):
                raise ModelError(
                    "No key for Anthropic.",
                    "set the environment variable ANTHROPIC_API_KEY, or sign in with `ant auth login`",
                ) from e
            _settle(e, purse, self._price, size, most)
            raise ModelError(f"`{self.name}` did not answer: {e}") from e
        u = r.usage
        usage = Usage(
            u.input_tokens, u.output_tokens, u.cache_read_input_tokens or 0, u.cache_creation_input_tokens or 0
        )
        cost = usage.cost(self._price)
        purse.pay(usage, cost)
        if r.stop_reason == "refusal":
            raise ModelError(f"`{self.name}` declined to answer this request.")
        text = "".join(b.text for b in r.content if b.type == "text")
        done = r.stop_reason in ("end_turn", "tool_use", "stop_sequence", "pause_turn")
        calls = (
            tuple(Call(b.id, b.name, dict(b.input)) for b in r.content if b.type == "tool_use")
            if r.stop_reason == "tool_use"
            else ()
        )
        raw = {self.name: [b.model_dump(mode="json", exclude_none=True) for b in r.content]} if done else {}
        return Reply(Message("assistant", text, calls=calls, raw=raw), usage, cost, time.monotonic() - start, not done)


class OpenAI:
    """Any server that speaks OpenAI's chat format."""

    def __init__(self, name: str, choice: ModelChoice, price: Price, key: str, url: str | None, provider: str) -> None:
        from openai import AsyncOpenAI

        self.name, self._choice, self._price, self._provider = name, choice, price, provider
        sees = provider != "private" and not (provider == "ollama" and name.split(":")[0] in BLIND)
        self.sees_images = choice.sees_images if choice.sees_images is not None else sees
        # A model on one's own machine can take very long for one answer. `limits.minutes` still ends the wait.
        wait = {"timeout": HOUR} if provider == "private" else {}
        self._client = AsyncOpenAI(api_key=key, base_url=url, max_retries=4, **wait)

    async def close(self) -> None:
        await self._client.close()

    def _messages(self, system: str, messages: list[Message]) -> list[dict[str, Any]]:
        def parts(text: str, images: list[bytes]) -> list[dict[str, Any]]:
            pictures = [
                {"type": "image_url", "image_url": {"url": "data:{};base64,{}".format(*_image(i))}} for i in images
            ]
            return [*pictures, *([{"type": "text", "text": text}] if text else [])]

        out: list[dict[str, Any]] = [{"role": "system", "content": system}]
        for m in messages:
            if m.role == "assistant":
                if self.name in m.raw:
                    out.append(m.raw[self.name])
                    continue
                calls = [
                    {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": json.dumps(c.args)}}
                    for c in m.calls
                ]
                out.append(
                    {"role": "assistant", "content": m.text or None, **({"tool_calls": calls} if calls else {})}
                    if m.text or calls
                    else {"role": "assistant", "content": "(no text)"}
                )
                continue
            out += [
                {"role": "tool", "tool_call_id": a.call, "content": f"Error: {a.text}" if a.error else a.text or "done"}
                for a in m.answers
            ]
            # The chat format has no place for pictures in a tool's answer, so they follow in a message of their own.
            images = [i for a in m.answers for i in a.images] + list(m.images) if self.sees_images else []
            if m.text or images:
                out.append({"role": "user", "content": parts(m.text, images) if images else m.text})
        return out

    async def _sent(self, call: Any, purse: Purse, size: int, most: int) -> Any:
        """The server's answer. A failure becomes an error a person can act on, and is paid for if it may be billed."""
        import openai

        try:
            return await call
        except asyncio.CancelledError:
            purse.pay_for_lost(self._price, size, most)
            raise
        except openai.AuthenticationError as e:
            raise ModelError(
                f"{self._provider} refused the key.",
                f"check the environment variable {self._choice.key_env or KEYS.get(self._provider, '')}",
            ) from e
        except openai.APIError as e:
            _settle(e, purse, self._price, size, most)
            raise ModelError(f"`{self.name}` did not answer: {e}") from e

    async def ask(self, system: str, messages: list[Message], tools: list[Tool], purse: Purse) -> Reply:
        size = rough_tokens(system, messages, tools)
        most = purse.allow(self._price, size, self._choice.max_output_tokens)
        extra: dict[str, Any] = {"max_tokens" if self._provider == "private" else "max_completion_tokens": most}
        if self._choice.effort:
            extra["reasoning_effort"] = self._choice.effort
        if tools:
            extra["tools"] = [
                {"type": "function", "function": {"name": t.name, "description": t.description, "parameters": t.schema}}
                for t in tools
            ]
        start = time.monotonic()
        chat = self._client.chat.completions.create(model=self.name, messages=self._messages(system, messages), **extra)
        r = await self._sent(chat, purse, size, most)
        if not r.choices:
            raise ModelError(f"`{self.name}` sent an empty answer.")
        c, u = r.choices[0], r.usage
        details = u.prompt_tokens_details if u else None
        read = (details.cached_tokens or 0) if details else 0
        written = getattr(details, "cache_write_tokens", None) or 0
        usage = Usage(u.prompt_tokens - read - written, u.completion_tokens, read, written) if u else Usage()
        cost = usage.cost(self._price)
        purse.pay(usage, cost)
        if c.finish_reason == "content_filter" or getattr(c.message, "refusal", None):
            raise ModelError(f"`{self.name}` declined to answer this request.")
        cut, calls = c.finish_reason == "length", []
        for t in c.message.tool_calls or []:
            try:
                args = json.loads(t.function.arguments or "{}")
            except ValueError:
                cut = True
                continue
            calls.append(Call(t.id, t.function.name, args if isinstance(args, dict) else {}))
        raw = {} if cut else {self.name: c.message.model_dump(mode="json", exclude_none=True)}
        message = Message("assistant", c.message.content or "", calls=() if cut else tuple(calls), raw=raw)
        return Reply(message, usage, cost, time.monotonic() - start, cut)


class Responses(OpenAI):
    """OpenAI itself. Its own format keeps the model's reasoning between tool calls, and some of its models take tools
    together with an effort only there. Nothing is stored at OpenAI: the reasoning travels along, encrypted."""

    def _items(self, messages: list[Message]) -> list[dict[str, Any]]:
        def parts(text: str, images: tuple[bytes, ...]) -> list[dict[str, Any]]:
            seen = images if self.sees_images else ()
            pictures = [{"type": "input_image", "image_url": "data:{};base64,{}".format(*_image(i))} for i in seen]
            return [*pictures, *([{"type": "input_text", "text": text}] if text else [])]

        out: list[dict[str, Any]] = []
        for m in messages:
            if m.role == "assistant":
                if self.name in m.raw:
                    out += m.raw[self.name]
                    continue
                if m.text or not m.calls:
                    out.append({"role": "assistant", "content": m.text or "(no text)"})
                out += [
                    {"type": "function_call", "call_id": c.id, "name": c.name, "arguments": json.dumps(c.args)}
                    for c in m.calls
                ]
                continue
            for a in m.answers:
                text = f"Error: {a.text}" if a.error else a.text or "done"
                said = parts(text, a.images) if a.images and self.sees_images else text
                out.append({"type": "function_call_output", "call_id": a.call, "output": said})
            if user := parts(m.text, m.images):
                out.append({"role": "user", "content": user})
        return out

    async def ask(self, system: str, messages: list[Message], tools: list[Tool], purse: Purse) -> Reply:
        size = rough_tokens(system, messages, tools)
        most = purse.allow(self._price, size, self._choice.max_output_tokens)
        extra: dict[str, Any] = {"reasoning": {"effort": self._choice.effort}} if self._choice.effort else {}
        if not self.name.startswith("gpt-4"):
            extra["include"] = ["reasoning.encrypted_content"]
        start = time.monotonic()
        call = self._client.responses.create(
            model=self.name, instructions=system, input=self._items(messages), max_output_tokens=most, store=False,
            tools=[{"type": "function", "name": t.name, "description": t.description, "parameters": t.schema, "strict": False} for t in tools], **extra,
        )  # fmt: skip
        r = await self._sent(call, purse, size, most)
        u = r.usage
        details = u.input_tokens_details if u else None
        read = (details.cached_tokens or 0) if details else 0
        written = getattr(details, "cache_write_tokens", None) or 0
        usage = Usage(u.input_tokens - read - written, u.output_tokens, read, written) if u else Usage()
        cost = usage.cost(self._price)
        purse.pay(usage, cost)
        if r.error:
            raise ModelError(f"`{self.name}` did not answer: {r.error.message}")
        reason = r.incomplete_details.reason if r.incomplete_details else None
        said = [c for item in r.output if item.type == "message" for c in item.content]
        if reason == "content_filter" or any(c.type == "refusal" for c in said):
            raise ModelError(f"`{self.name}` declined to answer this request.")
        cut, calls = r.status == "incomplete", []
        for item in r.output:
            if item.type == "function_call":
                try:
                    args = json.loads(item.arguments or "{}")
                except ValueError:
                    cut = True
                    continue
                calls.append(Call(item.call_id, item.name, args if isinstance(args, dict) else {}))
        raw = {} if cut else {self.name: [i.model_dump(mode="json", exclude_none=True) for i in r.output]}
        text = "".join(c.text for c in said if c.type == "output_text")
        return Reply(
            Message("assistant", text, calls=() if cut else tuple(calls), raw=raw),
            usage,
            cost,
            time.monotonic() - start,
            cut,
        )


async def ask_in_time(
    model: Model, seconds: float, system: str, messages: list[Message], tools: list[Tool], purse: Purse
) -> Reply:
    try:
        return await asyncio.wait_for(model.ask(system, messages, tools, purse), max(seconds, 1))
    except TimeoutError as e:
        raise LimitReached("The time for this request is used up.", "raise limits.minutes") from e
