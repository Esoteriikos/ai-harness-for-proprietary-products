"""Input that an AI model gives to a tool: tidied where its meaning is clear, refused with a reason where it is not.

Small models often send a list as text, a number in quotes or one thing where a list belongs."""

from __future__ import annotations

import json
from collections.abc import Iterable
from typing import Any

import jsonschema

from .connect import Tool


def tidy(value: Any, schema: dict[str, Any]) -> Any:
    """The same value in the form the schema asks for. What does not fit in an obvious way stays as it is."""
    kinds = schema.get("type")
    if not isinstance(kinds, str) or jsonschema.Draft202012Validator(schema).is_valid(value):
        return value
    if isinstance(value, str) and kinds in ("array", "object", "integer", "number", "boolean"):
        try:
            read = json.loads(value)
        except ValueError:
            return value
        if isinstance(read, str) or (kinds in ("integer", "number") and isinstance(read, bool)):
            return value
        value = read
    if kinds == "integer" and isinstance(value, float) and value.is_integer():
        return int(value)
    if kinds == "array":
        items = schema.get("items", {})
        if isinstance(value, dict) and items.get("type") == "object":
            value = [value]
        return [tidy(v, items) for v in value] if isinstance(value, list) else value
    if kinds == "object" and isinstance(value, dict):
        parts = schema.get("properties", {})
        return {k: tidy(v, parts.get(k, {})) for k, v in value.items()}
    return value


def tidy_for(tools: Iterable[Tool], name: str, args: dict[str, Any]) -> dict[str, Any]:
    tool = next((t for t in tools if t.name == name), None)
    done = tidy(args, tool.schema) if tool else args
    return done if isinstance(done, dict) else args


def bad_input(tools: Iterable[Tool], name: str, args: dict[str, Any]) -> str:
    """What is wrong with the input of one of the harness's own tools, for the AI to put right."""
    tool = next((t for t in tools if t.name == name), None)
    if not tool:
        return ""
    errors = jsonschema.Draft202012Validator(tool.schema).iter_errors(args)
    wrong = [f"{'.'.join(map(str, e.absolute_path)) or 'the input'}: {e.message[:200]}" for e in errors]
    return f"`{name}` was not run: {'; '.join(wrong[:3])}." if wrong else ""
