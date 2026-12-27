"""The `harness` command."""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path
from typing import Any

from . import draft as drafts
from .changes import describe
from .checkup import check_model, checkup
from .config import Config, load
from .env import load_env
from .errors import HarnessError
from .knowledge import facts_file
from .learn import learn
from .loop import Outcome, Worker
from .models import Purse, connect
from .product import Product
from .store import Store


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf8", errors="replace")
    args = _parser().parse_args(argv)
    load_env(Path.cwd(), Path(args.config).resolve().parent)
    try:
        return asyncio.run(args.run(args))
    except HarnessError as e:
        print(e, file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\nStopped. `harness sessions` lists what can be continued.", file=sys.stderr)
        return 130


def _parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(
        prog="harness",
        description="Lets an AI model work inside your product, on drafts that are checked before anyone accepts them.",
    )
    sub = top.add_subparsers(required=True, metavar="command")

    def command(name: str, run: Any, text: str) -> argparse.ArgumentParser:
        p = sub.add_parser(name, help=text, description=text)
        p.add_argument("--config", "-c", default="harness.yaml", help="the config file (default: harness.yaml)")
        p.set_defaults(run=run)
        return p

    p = command("check", _check, "Find mistakes in the setup. With --model, also ask the AI model something small.")
    p.add_argument("--document", "-d")
    p.add_argument("--model", action="store_true", help="also test the AI models in the config (costs a little)")
    p = command("learn", _learn, "Find out how the product really behaves, by trying it on throwaway copies.")
    p.add_argument("--document", "-d", help="the document to try things on; only copies of it are changed")
    p.add_argument("--budget", type=float, help="the most to spend, in US dollars (default: knowledge.budget)")
    p = command("try", _try, "Run one request on a draft and show every step.")
    p.add_argument("request")
    p.add_argument("--document", "-d")
    p.add_argument("--image", "-i", action="append", default=[], help="a picture that goes with the request")
    p.add_argument("--accept", action="store_true", help="accept the draft without asking when every rule passes")
    p = command("resume", _resume, "Carry on with a request that was interrupted.")
    p.add_argument("session")
    p.add_argument("--model", help="carry on with another model from the config, by its name under `models`")
    p.add_argument("--accept", action="store_true")
    p = command("accept", _accept, "Write a finished draft into the real document.")
    p.add_argument("session")
    p = command("reject", _reject, "Throw a draft away.")
    p.add_argument("session")
    p = command("undo", _undo, "Take back the last accepted change to a document, exactly.")
    p.add_argument("--document", "-d")
    p.add_argument(
        "--interrupted", action="store_true", help="put back the version from before a write that was cut off"
    )
    command("sessions", _sessions, "List requests and what became of them.")
    return top


def _open(args: argparse.Namespace) -> tuple[Config, Store]:
    config = load(args.config)
    return config, Store(config.state_folder / "work.db")


async def _check(args: argparse.Namespace) -> int:
    config = load(args.config)
    print(f"{Path(args.config).name} is valid.")
    good = True
    async with Product(config) as product:
        lines = checkup(product, args.document or await product.default_document())
        async for line in lines:
            good &= _print(line)
        if args.model:
            for name in config.models:
                async for line in check_model(product, name):
                    good &= _print(line)
    print("Everything the harness needs works." if good else "Fix the lines marked with FAIL.")
    return 0 if good else 1


def _print(line: Any) -> bool:
    mark = {True: "ok  ", False: "FAIL", None: "note"}[line.ok]
    print(f"  {mark}  {line.what}{f': {line.detail}' if line.detail else ''}", flush=True)
    return line.ok is not False


def _say(kind: str, text: str) -> None:
    print(f"  {kind:>10}  " + text.strip().replace("\n", "\n" + " " * 14), flush=True)


async def _learn(args: argparse.Namespace) -> int:
    config = load(args.config)
    model = connect(config.models["default"])
    async with Product(config) as product:
        purse = Purse(args.budget or config.knowledge.budget)
        document = args.document or await product.default_document()
        result = await learn(product, model, document, purse, config.knowledge.minutes, _say)
    count = {s: sum(f.status == s for f in result.facts) for s in ("contradicted", "confirmed", "unknown")}
    print(
        f"\n{count['contradicted']} wrong, {count['confirmed']} confirmed, {count['unknown']} open, from {len(result.experiments)} experiments"
    )
    print(f"${result.cost:.4f}, {result.seconds:.0f} s. Read it in {facts_file(config).with_suffix('.md')}")
    return 0


async def _try(args: argparse.Namespace) -> int:
    config, store = _open(args)
    try:
        images = tuple(Path(i).read_bytes() for i in args.image)
    except OSError as e:
        raise HarnessError(f"Cannot read the picture: {e}") from e
    model = connect(config.models["default"])
    async with Product(config) as product:
        draft = await drafts.Draft.open(product, store, args.document or await product.default_document(), args.request)
        print(f"Session {draft.session}, on a draft of `{draft.document}`")
        return await _finish(
            draft, await Worker(product, store, draft, model, _say).run(args.request, images), args.accept
        )


async def _resume(args: argparse.Namespace) -> int:
    config, store = _open(args)
    if args.model and args.model not in config.models:
        raise HarnessError(
            f"There is no model `{args.model}` in the config.", f"use one of: {', '.join(config.models)}"
        )
    model = connect(config.models[args.model or "default"])
    async with Product(config) as product:
        draft = await drafts.Draft.resume(product, store, args.session)
        return await _finish(draft, await Worker(product, store, draft, model, _say).go_on(), args.accept)


async def _finish(draft: drafts.Draft, out: Outcome, accept: bool) -> int:
    print(
        f"\n{ {'ready': 'Ready', 'impossible': 'Not possible', 'incomplete': 'Rules are still broken', 'stopped': 'Stopped'}[out.status] }: {out.summary}"
    )
    print(f"{out.model_calls} model calls, {out.seconds:.0f} s, ${out.cost:.4f}")
    if out.status == "impossible":
        await draft.reject()
        return 0
    print(f"\nWhat would change in `{draft.document}`:\n{describe(out.changes)}")
    for f in out.findings:
        print(f"  {f}")
    if out.not_asked:
        print("These changes were not part of the plan:\n" + "\n".join(f"- {c}" for c in out.not_asked))
    if out.status == "ready" and (
        accept or (sys.stdin.isatty() and input("\nAccept? [y/N] ").strip().lower() in ("y", "yes"))
    ):
        await draft.accept()
        print(f"Accepted. Take it back with: harness undo --document {draft.document}")
    else:
        print(
            f"\nThe real document is unchanged. Next: harness accept {draft.session}, or harness reject {draft.session}"
        )
    return 0 if out.status == "ready" else 1


async def _accept(args: argparse.Namespace) -> int:
    config, store = _open(args)
    async with Product(config) as product:
        draft = await drafts.Draft.resume(product, store, args.session)
        broken = [p for f in await product.check(draft.copy) if f.must_pass for p in f.problems]
        if broken:
            raise HarnessError(
                "This draft breaks rules, so it is not accepted:\n" + "\n".join(f"- {b}" for b in broken),
                f"harness resume {args.session}",
            )
        await draft.accept()
    print(f"Accepted. Take it back with: harness undo --document {draft.document}")
    return 0


async def _reject(args: argparse.Namespace) -> int:
    config, store = _open(args)
    async with Product(config) as product:
        await (await drafts.Draft.resume(product, store, args.session)).reject()
    print("Rejected. The real document was never changed.")
    return 0


async def _undo(args: argparse.Namespace) -> int:
    config, store = _open(args)
    async with Product(config) as product:
        document = args.document or await product.default_document()
        await drafts.undo(product, store, document, args.interrupted)
    print(f"`{document}` is exactly as it was before the last accepted change.")
    return 0


async def _sessions(args: argparse.Namespace) -> int:
    _, store = _open(args)
    for s in store.sessions():
        print(f"{s['id']}  {s['status']:<10}  {s['document']}  {s['request'][:80]}")
    return 0
