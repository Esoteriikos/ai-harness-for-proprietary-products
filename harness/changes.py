"""What differs between two readings of a document, for any product that shows its document as data."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Literal


@dataclass(frozen=True)
class Change:
    """One object that was added, removed or changed."""

    what: Literal["added", "removed", "changed"]
    where: str
    key: str
    fields: dict[str, tuple[Any, Any]] = field(default_factory=dict)

    def __str__(self) -> str:
        name = f"{self.where} {self.key}".strip() or "the document"
        if self.what == "removed":
            return f"{name} removed"
        if self.what == "added":
            return f"{name} added: {', '.join(f'{k}={_short(new)}' for k, (_, new) in self.fields.items())}"
        return f"{name}: {', '.join(f'{k} {_short(old)} -> {_short(new)}' for k, (old, new) in self.fields.items())}"


def _short(v: Any) -> str:
    text = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, default=str)
    return text if len(text) <= 80 else f"{text[:77]}..."


def _have_ids(value: Any, id_key: str) -> bool:
    """Whether a list holds objects that can be told apart by their ids."""
    if not isinstance(value, list) or not value or not all(isinstance(v, dict) and id_key in v for v in value):
        return False
    return len({str(v[id_key]) for v in value}) == len(value)


Objects = dict[tuple[str, str], dict[str, Any]]


def _objects(doc: Any, id_key: str) -> tuple[Objects, dict[str, list[str]]]:
    """Every object by its place and id, and the order of the ids at each place. The place names the objects around it.
    What has no id belongs to the object around it."""
    found: Objects = {}
    sequences: dict[str, list[str]] = {}

    def walk(value: Any, place: str, owner: dict[str, Any], prefix: str) -> None:
        if isinstance(value, dict):
            for k, v in value.items():
                walk(v, f"{place}.{k}" if place else k, owner, f"{prefix}.{k}" if prefix else k)
        elif _have_ids(value, id_key):
            sequences[place] = [str(v[id_key]) for v in value]
            for v in value:
                mine: dict[str, Any] = {}
                found[(place, str(v[id_key]))] = mine
                for k, inner in v.items():
                    walk(inner, f"{place}[{v[id_key]}].{k}", mine, k)
        else:
            owner[prefix or "value"] = value

    top: dict[str, Any] = {}
    found[("", "")] = top
    walk(doc, "", top, "")
    return found, sequences


def compare(before: Any, after: Any, id_key: str = "id") -> list[Change]:
    (old, old_order), (new, new_order) = _objects(before, id_key), _objects(after, id_key)
    out = [Change("removed", *k, {f: (v, None) for f, v in old[k].items()}) for k in old if k not in new]
    out += [Change("added", *k, {f: (None, v) for f, v in new[k].items()}) for k in new if k not in old]
    for k in new:
        if k in old and old[k] != new[k]:
            pairs = {f: (old[k].get(f), new[k].get(f)) for f in dict.fromkeys([*old[k], *new[k]])}
            # A list with no objects left reads as an empty value, which says nothing new.
            fields = {f: (a, b) for f, (a, b) in pairs.items() if (None if a == [] else a) != (None if b == [] else b)}
            if fields:
                out.append(Change("changed", *k, fields))
    for place in old_order.keys() & new_order.keys():
        stayed = set(old_order[place]) & set(new_order[place])
        was, now = ([i for i in o[place] if i in stayed] for o in (old_order, new_order))
        if was != now:
            out.append(Change("changed", place, "", {"order": (was, now)}))
    return out


def describe(changes: list[Change], most: int = 40) -> str:
    lines = [f"- {c}" for c in changes[:most]]
    if len(changes) > most:
        lines.append(f"- and {len(changes) - most} more")
    return "\n".join(lines) or "Nothing changed."
