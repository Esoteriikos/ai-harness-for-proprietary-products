"""What every setup gets: the same task, docs, actions and way to answer."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from harness.config import Config, load
from harness.errors import HarnessError

from ..guard import ROOT

PLANNER = ROOT / "examples" / "floor-planner"
DESIGN = "work"

ANSWER = """When you are done, end your last message with one line:
RESULT: done
If the rules or the limit make the request impossible, leave the design as it was and end with this line instead:
RESULT: impossible - the reason"""


class SetupError(Exception):
    """A setup stopped by itself. That counts as its answer."""


class NoSandbox(HarnessError):
    """Docker did not do its part, which says nothing about the setup."""


@dataclass
class Job:
    """One run of one setup on one task."""

    task: dict[str, Any]
    folder: Path  # holds the product's designs, and nothing else a setup needs
    address: str
    dialect: str
    model: str
    minutes: float
    knowledge: Path | None = None
    choice: Any = None
    log: list[str] = field(default_factory=list)

    @property
    def designs(self) -> Path:
        return self.folder / "designs"

    def design(self) -> str:
        return (self.designs / f"{DESIGN}.nook").read_text(encoding="utf8")


@dataclass
class Answer:
    outcome: str  # done or impossible
    design: str
    said: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


def product_command(designs: Path) -> list[str]:
    """Starts the product so that it can read its own program and the designs of this run, and nothing else."""
    own = [PLANNER / "dist", PLANNER / "node_modules", PLANNER / "package.json", PLANNER / "floor-planner-server.js"]
    reads = [f"--allow-fs-read={p.as_posix()}{'/*' if p.is_dir() else ''}" for p in (*own, designs, designs.resolve())]
    folder = designs.resolve().as_posix()
    return [
        "node", "--permission", *reads, f"--allow-fs-read={folder}", f"--allow-fs-write={folder}", f"--allow-fs-write={folder}/*", own[-1].as_posix(),
    ]  # fmt: skip


def product_config(designs: Path) -> Config:
    config = load(PLANNER / "harness.yaml")
    config.product.command = product_command(designs)
    config.product.env = {"NOOK_DESIGNS": str(designs)}
    config.product.document = DESIGN
    return config


def docs() -> dict[str, str]:
    return {p.name: p.read_text(encoding="utf8") for p in sorted((PLANNER / "docs").glob("*.md"))}


def docs_text() -> str:
    return "\n\n".join(f'<doc file="{n}">\n{t.strip()}\n</doc>' for n, t in docs().items())


def sketch(task: dict[str, Any], folder: Path) -> bytes | None:
    return (folder / task["sketch"]).read_bytes() if task.get("sketch") else None


def read_result(text: str) -> str:
    """`done` unless the last RESULT line says impossible."""
    found = re.findall(r"RESULT:\W*(done|impossible)", text, re.IGNORECASE)
    return found[-1].lower() if found else "done"


def dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)
