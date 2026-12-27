"""Products that run as an MCP server."""

from __future__ import annotations

import base64
import os
import shutil
import tempfile
from typing import Any

from mcp import Client, StdioServerParameters
from mcp.client.stdio import stdio_client

from ..config import Config
from ..errors import ProductError
from . import Result, Tool


class McpConnection:
    def __init__(self, config: Config) -> None:
        command = config.product.command or []
        program = shutil.which(command[0], path=os.environ.get("PATH")) or command[0]
        # Only the variables named in the config reach the product, so model keys stay here.
        self._params = StdioServerParameters(
            command=program, args=command[1:], env=config.product.env or None, cwd=str(config.folder)
        )
        self._command = " ".join(command)
        self._client: Client | None = None
        self.tools: dict[str, Tool] = {}

    async def open(self) -> None:
        # What the product prints is kept aside, and shown only when it does not start.
        self._log = tempfile.TemporaryFile("w+", encoding="utf8", errors="replace")  # noqa: SIM115
        client = Client(stdio_client(self._params, errlog=self._log), read_timeout_seconds=60)
        try:
            await client.__aenter__()
        except Exception as e:
            raise ProductError(
                f"The product did not start with `{self._command}`: {self._said() or _reason(e)}.",
                "run that command yourself in the config file's folder to see what it says",
            ) from e
        self._client = client
        cursor = None
        while True:
            page = await client.list_tools(cursor=cursor)
            for t in page.tools:
                self.tools[t.name] = Tool(t.name, t.description or "", dict(t.input_schema))
            cursor = page.next_cursor
            if not cursor:
                break

    def _said(self) -> str:
        self._log.seek(0)
        return self._log.read()[-600:].strip().rstrip(".")

    async def close(self) -> None:
        if self._client:
            client, self._client = self._client, None
            await client.__aexit__(None, None, None)
            self._log.close()

    async def call(self, name: str, args: dict[str, Any]) -> Result:
        if not self._client:
            raise ProductError("The connection to the product is closed.")
        try:
            r = await self._client.call_tool(name, args)
        except Exception as e:
            if type(e).__name__ == "MCPError":  # the server refused the input before the tool ran
                return Result.of(_reason(e), error=True)
            raise ProductError(f"The product stopped while running `{name}`: {_reason(e)}.") from e
        text = "\n".join(c.text for c in r.content if c.type == "text")
        images = tuple(base64.b64decode(c.data) for c in r.content if c.type == "image")
        return Result.of(text, images, bool(r.is_error), r.structured_content)


def _reason(e: BaseException) -> str:
    while isinstance(e, BaseExceptionGroup) and e.exceptions:
        e = e.exceptions[0]
    return (str(e) or type(e).__name__).rstrip(".")
