"""Ways to reach a product."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from ..config import Config


@dataclass(frozen=True)
class Tool:
    """Something the product can do."""

    name: str
    description: str
    schema: dict[str, Any]

    @property
    def params(self) -> dict[str, Any]:
        return self.schema.get("properties", {})

    @property
    def required(self) -> list[str]:
        return self.schema.get("required", [])


@dataclass(frozen=True)
class Result:
    """What the product answered. `error` means that it refused."""

    text: str = ""
    images: tuple[bytes, ...] = ()
    error: bool = False
    data: Any = field(default=None)

    @classmethod
    def of(cls, text: str, images: tuple[bytes, ...] = (), error: bool = False, data: Any = None) -> Result:
        if data is None:
            try:
                data = json.loads(text)
            except ValueError:
                data = None
        return cls(text, images, error, data)


class Connection(Protocol):
    """An open connection to a product."""

    tools: dict[str, Tool]

    async def open(self) -> None: ...
    async def close(self) -> None: ...
    async def call(self, name: str, args: dict[str, Any]) -> Result: ...


def connection(config: Config) -> Connection:
    if config.product.connect == "mcp":
        from .mcp import McpConnection

        return McpConnection(config)
    from .python_sdk import PythonConnection

    return PythonConnection(config)
