"""The config file: what it may hold, its defaults, and errors that name the line."""

from __future__ import annotations

import difflib
import os
import shlex
from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, ValidationError, field_validator, model_validator

from .errors import ConfigError


class Part(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ModelChoice(Part):
    """One AI model. `use` is a short name such as `claude`, or `provider/model-id`."""

    use: str = ""
    url: str | None = Field(None, description="Base address of a server that speaks the OpenAI chat format")
    format: Literal["chat", "responses"] | None = Field(
        None, description="Which of OpenAI's two formats a server speaks"
    )
    key_env: str | None = Field(None, description="Name of the environment variable that holds the key")
    effort: Literal["none", "low", "medium", "high", "xhigh", "max"] | None = None
    max_output_tokens: Annotated[int, Field(ge=256)] = 16000
    sees_images: bool | None = None
    price: tuple[float, float] | None = Field(None, description="US dollars per million tokens, in and out")

    @model_validator(mode="after")
    def _named(self) -> ModelChoice:
        if not self.use and not self.url:
            raise ValueError("a model needs `use`, or a `url` for a private server")
        return self


class DraftTools(Part):
    """The product's own ways to copy, save and restore a document."""

    how: Literal["copy", "snapshot", "pure"] = "copy"
    copy_with: str | None = Field(None, alias="copy")
    save: str | None = None
    restore: str | None = None
    discard: str | None = None
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class ProductPart(Part):
    connect: Literal["mcp", "python_sdk"]
    command: list[str] | None = None
    package: str | None = None
    env: dict[str, str] = {}
    document: str | None = Field(None, description="The document to use when none is named")
    document_param: str | None = Field(
        None, description="The input that names the document. Found by itself if left out"
    )
    see: str
    actions: Annotated[list[str], Field(min_length=1)]
    check: str | None = None
    picture: str | None = None
    draft: DraftTools | None = None
    helpers: list[str] = []
    id_key: str = "id"

    @field_validator("command", mode="before")
    @classmethod
    def _split(cls, v: Any) -> Any:
        if not isinstance(v, str):
            return v
        # Where paths have backslashes, these must not be read as escapes.
        return shlex.split(v) if os.name != "nt" else [part.strip("\"'") for part in shlex.split(v, posix=False)]

    @field_validator("draft", mode="before")
    @classmethod
    def _short(cls, v: Any) -> Any:
        if isinstance(v, str):
            return {"how": v} if v in ("copy", "snapshot", "pure") else {"how": "copy", "copy": v}
        return v

    @model_validator(mode="after")
    def _way_in(self) -> ProductPart:
        if self.connect == "mcp" and not self.command:
            raise ValueError("`connect: mcp` needs a `command` that starts the product's MCP server")
        if self.connect == "python_sdk" and not self.package:
            raise ValueError("`connect: python_sdk` needs the `package` to import")
        return self


class Check(Part):
    run: str
    must_pass: bool = False
    warn_above: float | None = None

    @model_validator(mode="after")
    def _purpose(self) -> Check:
        if self.must_pass == (self.warn_above is not None):
            raise ValueError("a check needs either `must_pass: true` or a number in `warn_above`")
        return self


class Work(Part):
    plan: bool = True
    max_repairs: Annotated[int, Field(ge=0, le=50)] = 5
    max_steps: Annotated[int, Field(ge=1, le=500)] = 60
    look_at_result: bool = True
    keep_best: bool = True


class Knowledge(Part):
    docs: list[str] = []
    learned: str = ".harness/knowledge"
    use_learned: bool = True
    budget: Annotated[float, Field(gt=0, description="US dollars that `harness learn` may spend")] = 2.0
    minutes: Annotated[float, Field(gt=0)] = 30
    statements: Annotated[int, Field(ge=1, le=300, description="The most statements `harness learn` tests")] = 100


class Observe(Part):
    langsmith: bool = Field(False, description="Send a trace of every request to LangSmith")
    project: str = "harness"
    content: bool = Field(True, description="false sends only sizes, tokens, cost and times")


class Limits(Part):
    per_request: Annotated[float, Field(gt=0, description="US dollars")] = 1.0
    minutes: Annotated[float, Field(gt=0)] = 15


class Config(Part):
    product: ProductPart
    model: ModelChoice | None = None
    models: dict[str, ModelChoice] = {}
    checks: list[Check] = []
    work: Work = Work()
    knowledge: Knowledge = Knowledge()
    limits: Limits = Limits()
    observe: Observe = Observe()
    _folder: Path = PrivateAttr(default=Path("."))

    @field_validator("model", mode="before")
    @classmethod
    def _one(cls, v: Any) -> Any:
        return {"use": v} if isinstance(v, str) else v

    @field_validator("models", mode="before")
    @classmethod
    def _many(cls, v: Any) -> Any:
        return {k: {"use": m} if isinstance(m, str) else m for k, m in v.items()} if isinstance(v, dict) else v

    @model_validator(mode="after")
    def _some_model(self) -> Config:
        if self.model and "default" in self.models:
            raise ValueError("use either `model` or `models: default`, not both")
        if self.model:
            self.models = {"default": self.model, **self.models}
        if "default" not in self.models:
            raise ValueError("no AI model is chosen. Add `model: claude`, for example")
        if self.product.check and not any(c.run == self.product.check for c in self.checks):
            self.checks = [Check(run=self.product.check, must_pass=True), *self.checks]
        return self

    @property
    def folder(self) -> Path:
        return self._folder

    @property
    def state_folder(self) -> Path:
        return self._folder / ".harness"

    @property
    def offered(self) -> list[str]:
        """The product's actions the AI may use, in the order of the config."""
        return list(dict.fromkeys([*self.product.actions, *self.product.helpers]))

    def inside(self, path: str) -> Path:
        """A path from the config, which may not lead out of the config's folder."""
        full = (self._folder / path).resolve()
        if not full.is_relative_to(self._folder.resolve()):
            raise ConfigError(f"`{path}` is outside the folder of the config file.", "move it next to the config file")
        return full


def _lines(node: yaml.Node | None, path: tuple = ()) -> dict[tuple, int]:
    """The line of every key and list item."""
    found = {path: node.start_mark.line + 1} if node else {}
    if isinstance(node, yaml.MappingNode):
        for key, value in node.value:
            found |= _lines(value, (*path, key.value)) | {(*path, key.value): key.start_mark.line + 1}
    elif isinstance(node, yaml.SequenceNode):
        for i, value in enumerate(node.value):
            found |= _lines(value, (*path, i))
    return found


def _known(path: tuple) -> list[str]:
    """The keys that are allowed at a place in the config."""
    here: Any = Config
    for step in path:
        if step == "models" or isinstance(step, int):
            continue
        field = here.model_fields.get(step) if isinstance(here, type) and issubclass(here, BaseModel) else None
        here = (
            ModelChoice
            if path[0] == "models"
            else next((t for t in _types(field.annotation) if isinstance(t, type) and issubclass(t, BaseModel)), None)
            if field
            else here
        )
    if not (isinstance(here, type) and issubclass(here, BaseModel)):
        return []
    return [f.alias or name for name, f in here.model_fields.items()]


def _types(annotation: Any) -> list[Any]:
    args = getattr(annotation, "__args__", ())
    return [annotation, *(t for a in args for t in _types(a))]


def load(path: str | Path) -> Config:
    """Reads a config file. Raises ConfigError with one entry for each mistake."""
    path = Path(path)
    if path.is_dir():
        path = path / "harness.yaml"
    try:
        text = path.read_text(encoding="utf8")
    except OSError as e:
        raise ConfigError(f"Cannot read {path}: {e.strerror}.", "name the config file with --config") from e
    try:
        data, node = yaml.safe_load(text), yaml.compose(text, Loader=yaml.SafeLoader)
    except yaml.YAMLError as e:
        mark = getattr(e, "problem_mark", None)
        where = f"{path.name} line {mark.line + 1}" if mark else path.name
        raise ConfigError(
            f"{where}: this is not valid YAML: {getattr(e, 'problem', e)}.", "check the indentation and the colons"
        ) from e
    if not isinstance(data, dict):
        raise ConfigError(f"{path.name}: the file is empty.", "start with `product:` and `model:`")
    lines = _lines(node)
    try:
        config = Config.model_validate(data)
    except ValidationError as e:
        raise ConfigError("\n".join(_explain(path.name, lines, err) for err in e.errors())) from None
    config._folder = path.resolve().parent
    for doc in config.knowledge.docs:
        if not config.inside(doc).exists():
            line = lines.get(("knowledge", "docs", config.knowledge.docs.index(doc)), "?")
            raise ConfigError(
                f"{path.name} line {line}: knowledge.docs: there is no `{doc}`.",
                "paths start at the config file's folder",
            )
    return config


def _explain(file: str, lines: dict[tuple, int], err: Any) -> str:
    loc = tuple(p for p in err["loc"] if not (isinstance(p, str) and p.startswith("function-")))
    line = next((lines[loc[:n]] for n in range(len(loc), -1, -1) if loc[:n] in lines), 1)
    name = ".".join(str(p + 1) if isinstance(p, int) else p for p in loc) or "the config"
    kind, fix = err["type"], ""
    if kind == "extra_forbidden":
        known = _known(loc[:-1])
        close = difflib.get_close_matches(str(loc[-1]), known, 1)
        what, fix = (
            "this setting is not known",
            f"did you mean `{close[0]}`?" if close else f"use one of: {', '.join(known)}",
        )
    elif kind == "missing":
        what, fix = "this setting is missing", f"add `{loc[-1]}:`"
    elif kind == "literal_error":
        what, fix = f"`{err['input']}` is not possible here", f"use {err['ctx']['expected']}"
    elif kind == "value_error":
        what = str(err["ctx"]["error"])
    else:
        what = f"{err['msg'][0].lower()}{err['msg'][1:]}, but it is `{err['input']}`"
    return f"{file} line {line}: {name}: {what}." + (f"\n  Fix: {fix}" if fix else "")
