"""Keeps this process and its children away from the final tasks.

An audit hook sees every file that Python opens, lists, moves or hands to another program, and refuses those in the
locked folder before anything is read. It cannot be removed once it is installed.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOCKED = Path(os.environ.get("HARNESS_LOCKED", ROOT.parent.parent / "harness-locked-tasks"))
WATCHED = (
    "open",
    "os.",
    "shutil.",
    "subprocess.Popen",
    "sqlite3.connect",
    "glob.",
    "pathlib.",
    "mmap.",
    "ctypes.dlopen",
)


class LockedError(PermissionError):
    pass


def install(folder: Path | None = None) -> None:
    locked = os.path.normcase(os.path.realpath(folder or LOCKED))
    busy = False

    def hook(event: str, args: tuple[object, ...]) -> None:
        nonlocal busy
        if busy or not event.startswith(WATCHED):
            return
        busy = True
        try:
            for text in _texts(args):
                if locked in os.path.normcase(text).replace("/", os.sep) or _leads_to(text, locked):
                    raise LockedError(f"The final tasks are locked ({event}).")
        finally:
            busy = False

    sys.addaudithook(hook)


def _leads_to(text: str, locked: str) -> bool:
    if len(text) > 4000 or "\0" in text or "\n" in text:
        return False
    try:
        real = os.path.normcase(os.path.realpath(text))
    except (OSError, ValueError):
        return False
    return real == locked or real.startswith(locked + os.sep)


def _texts(value: object, deep: int = 0) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, bytes):
        return [value.decode(errors="replace")]
    if isinstance(value, os.PathLike):
        return _texts(os.fspath(value))
    if isinstance(value, list | tuple) and deep < 3:
        return [t for v in value for t in _texts(v, deep + 1)]
    return []
