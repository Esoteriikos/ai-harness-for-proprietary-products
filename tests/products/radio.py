"""A second made-up product for the tests: the evening programme of a radio station. A plain Python package with pure functions."""

import copy
import itertools
from typing import Any, Literal

SHELF: dict[str, dict[str, Any]] = {}


def fresh() -> dict[str, Any]:
    return {
        "title": "Monday",
        "next": 4,
        "slots": [
            {"id": "s1", "name": "News", "start": 0, "length": 15},
            {"id": "s2", "name": "Jazz hour", "start": 15, "length": 60},
            {"id": "s3", "name": "Weather", "start": 90, "length": 5},
        ],
    }


def load(id: str) -> dict[str, Any]:
    return copy.deepcopy(SHELF.setdefault(id, fresh()))


def store(id: str, document: dict[str, Any]) -> None:
    SHELF[id] = copy.deepcopy(document)


def _find(p: dict[str, Any], slot: str) -> dict[str, Any]:
    for s in p["slots"]:
        if s["id"] == slot:
            return s
    raise ValueError(f"no slot {slot}")


def get_programme(p: dict[str, Any]) -> dict[str, Any]:
    """Read a programme."""
    return p


def add_slot(p: dict[str, Any], name: str, start: int, length: int = 30) -> dict[str, Any]:
    """Add a slot."""
    if start < 0 or length <= 0:
        raise ValueError("start and length must be positive")
    p["slots"].append({"id": f"s{p['next']}", "name": name, "start": start, "length": length})
    p["next"] += 1
    return p


def move_slot(p: dict[str, Any], slot: str, by: int) -> dict[str, Any]:
    """Move a slot."""
    s = _find(p, slot)
    if s["start"] + by < 0:
        raise ValueError("a slot cannot start before the programme")
    s["start"] += by
    return p


def drop_slot(p: dict[str, Any], slot: str) -> dict[str, Any]:
    """Remove a slot."""
    p["slots"].remove(_find(p, slot))
    return p


def shift_edge(p: dict[str, Any], slot: str, edge: Literal["start", "end"], by: int) -> dict[str, Any]:
    """Move one edge of a slot."""
    s = _find(p, slot)
    if edge == "start":
        s["start"] -= by
    s["length"] += by
    return p


def rename_slot(p: dict[str, Any], slot: str, name: str, case: Literal["as_is", "upper"] = "as_is") -> dict[str, Any]:
    """Rename a slot."""
    _find(p, slot)["name"] = name.upper() if case == "upper" else name
    return p


def check_programme(p: dict[str, Any]) -> list[dict[str, str]]:
    """Check the rules."""
    out, slots = [], sorted(p["slots"], key=lambda s: s["start"])
    for a, b in itertools.pairwise(slots):
        if a["start"] + a["length"] > b["start"]:
            out.append({"rule": "OVERLAP", "message": f"{a['id']} runs into {b['id']}"})
    if sum(s["length"] for s in slots) > 120:
        out.append(
            {"rule": "TOO_LONG", "message": f"{sum(s['length'] for s in slots)} minutes are planned, 120 are allowed"}
        )
    return out


def airtime(p: dict[str, Any]) -> int:
    """Minutes on air."""
    return sum(s["length"] for s in p["slots"])
