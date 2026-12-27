"""What the harness tells the AI about the product: the company's docs, and what was learned by trying."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .config import Config

DOCS_IN_FULL = 60_000
SUFFIXES = {".md", ".txt", ".rst", ".mdx", ".yaml", ".yml", ".json"}


def doc_files(config: Config) -> dict[str, str]:
    """The company's docs by path. A link that leads out of the config's folder is not followed."""
    root, out = config.folder.resolve(), {}
    for entry in config.knowledge.docs:
        path = config.inside(entry)
        for f in sorted(path.rglob("*")) if path.is_dir() else [path]:
            if f.is_file() and f.suffix.lower() in SUFFIXES and f.resolve().is_relative_to(root):
                out[f.relative_to(root).as_posix()] = f.read_text(encoding="utf8", errors="replace")
    return out


def facts_file(config: Config) -> Path:
    return config.inside(config.knowledge.learned) / "facts.json"


def learned(config: Config) -> dict[str, Any]:
    path = facts_file(config)
    if not config.knowledge.use_learned or not path.exists():
        return {}
    return dict(json.loads(path.read_text(encoding="utf8")))


def render_learned(known: dict[str, Any]) -> str:
    """The learned facts as the AI reads them: where the docs are wrong first, then what is confirmed, then real calls."""
    facts = known.get("facts", [])
    wrong = [f for f in facts if f["truth"] and f["source"] == "docs"]
    new = [f for f in facts if f["source"] != "docs" and (f["status"] == "confirmed" or f["truth"])]
    unsure = [f for f in facts if f["status"] == "unknown" or (f["status"] == "contradicted" and not f["truth"])]
    parts = []
    if wrong:
        lines = [f"- {f['about']}: {f['truth']} (The docs say: {f['claim']})" for f in wrong]
        parts.append("The docs are wrong here. Trying it showed:\n" + "\n".join(lines))
    if new:
        parts.append(
            "Not in the docs, but seen when trying:\n"
            + "\n".join(f"- {f['about']}: {f['truth'] or f['claim']}" for f in new)
        )
    if unsure:
        parts.append(
            "Not settled, so look at what happens:\n" + "\n".join(f"- {f['about']}: {f['claim']}" for f in unsure)
        )
    calls = known.get("calls", {})
    if calls:
        parts.append(
            "One real call of each action, and what it did:\n"
            + "\n".join(
                f"- {name} {json.dumps(c['args'])}\n  {'; '.join(c['changes'][:4]) or c['answer'][:300]}"
                for name, c in calls.items()
            )
        )
    return "\n\n".join(parts)
