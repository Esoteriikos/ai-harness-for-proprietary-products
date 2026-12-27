"""Products that are a Python package.

Each public function is one action. In most products the functions take the id of a document. With `draft: pure`
they take the document itself and return a new version, and the package has `load(id)` and `store(id, document)`.
"""

from __future__ import annotations

import asyncio
import copy
import importlib
import inspect
import json
import sys
from collections.abc import Callable
from typing import Any

from pydantic import ConfigDict, ValidationError, create_model

from ..config import Config
from ..errors import ProductError
from . import Result, Tool

ID = "document_id"


class PythonConnection:
    def __init__(self, config: Config) -> None:
        self._config = config
        self._pure = bool(config.product.draft and config.product.draft.how == "pure")
        self._drafts: dict[str, Any] = {}
        self._functions: dict[str, Callable[..., Any]] = {}
        self._inputs: dict[str, Any] = {}
        self._module: Any = None
        self.tools: dict[str, Tool] = {}

    async def open(self) -> None:
        name = self._config.product.package or ""
        folder = str(self._config.folder)
        if folder not in sys.path:
            sys.path.insert(0, folder)
        try:
            self._module = importlib.import_module(name)
        except ImportError as e:
            raise ProductError(
                f"Cannot import `{name}`: {e}.", "install the package, or put it next to the config file"
            ) from e
        for key, fn in inspect.getmembers(self._module, inspect.isfunction):
            if not key.startswith("_") and fn.__module__.split(".")[0] == name.split(".")[0]:
                self._add(key, fn)
        if self._pure:
            for need in ("load", "store"):
                if need not in self._functions:
                    raise ProductError(f"`draft: pure` needs a function `{need}` in `{name}`.")
            self._add("copy_document", self._copy)
            self._add("save_document", self._save)
            self._add("restore_document", self._restore)
            self._add("discard_document", self._discard)

    def _add(self, name: str, fn: Callable[..., Any]) -> None:
        fields: dict[str, Any] = {}
        for i, (key, p) in enumerate(inspect.signature(fn, eval_str=True).parameters.items()):
            hint = Any if p.annotation is p.empty else p.annotation
            if self._pure and i == 0 and name not in ("load", "store") and not name.endswith("_document"):
                key, hint = ID, str
            fields[key] = (hint, ... if p.default is p.empty else p.default)
        model = create_model(name, __config__=ConfigDict(extra="forbid"), **fields)
        self._functions[name], self._inputs[name] = fn, model
        self.tools[name] = Tool(name, inspect.getdoc(fn) or "", model.model_json_schema())

    async def close(self) -> None:
        self._drafts.clear()

    async def call(self, name: str, args: dict[str, Any]) -> Result:
        try:
            checked = self._inputs[name].model_validate(args)
        except ValidationError as e:
            return Result.of("; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()), error=True)
        values = {k: getattr(checked, k) for k in type(checked).model_fields}
        fn = self._functions[name]
        try:
            if self._pure and ID in values and not name.endswith("_document"):
                doc_id = values.pop(ID)
                answer = await asyncio.to_thread(fn, copy.deepcopy(self._get(doc_id)), **values)
                if name in self._config.offered:
                    self._put(doc_id, answer)
                    answer = {"ok": True}
            else:
                answer = await asyncio.to_thread(fn, **values)
        except Exception as e:
            return Result.of(f"{type(e).__name__}: {e}", error=True)
        if isinstance(answer, bytes):
            return Result.of("", (answer,))
        return Result.of(answer if isinstance(answer, str) else json.dumps(answer, default=str), data=answer)

    def _get(self, doc_id: str) -> Any:
        return self._drafts[doc_id] if doc_id in self._drafts else self._module.load(doc_id)

    def _put(self, doc_id: str, value: Any) -> None:
        if doc_id in self._drafts:
            self._drafts[doc_id] = value
        else:
            self._module.store(doc_id, value)

    def _copy(self, document_id: str) -> str:
        new = f"{document_id}-draft-{len(self._drafts) + 1}"
        self._drafts[new] = copy.deepcopy(self._get(document_id))
        return new

    def _save(self, document_id: str) -> str:
        return json.dumps(self._get(document_id), sort_keys=True)

    def _restore(self, document_id: str, text: str) -> None:
        if "-draft-" in document_id:
            self._drafts[document_id] = json.loads(text)
        else:
            self._put(document_id, json.loads(text))

    def _discard(self, document_id: str) -> None:
        self._drafts.pop(document_id, None)
