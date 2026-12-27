from pathlib import Path

import pytest

from harness.config import load
from harness.errors import ConfigError

GOOD = """product:
  connect: mcp
  command: node server.js
  see: get_thing
  actions: [add, move]
  check: validate
model: claude
"""


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "harness.yaml"
    path.write_text(text, encoding="utf8")
    return path


def test_the_smallest_config_gets_sensible_defaults(tmp_path: Path) -> None:
    c = load(write(tmp_path, GOOD))
    assert c.product.command == ["node", "server.js"]
    assert [(k.run, k.must_pass) for k in c.checks] == [("validate", True)]
    assert (c.work.max_repairs, c.work.look_at_result, c.work.keep_best, c.limits.per_request) == (5, True, True, 1.0)
    assert c.models["default"].use == "claude"


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        ("see: get_thing", "sea: get_thing", ["line 4", "product.sea", "did you mean `see`?"]),
        ("  see: get_thing\n", "", ["line 1", "product.see", "missing"]),
        ("connect: mcp", "connect: ftp", ["line 2", "`ftp` is not possible here", "'mcp' or 'python_sdk'"]),
        ("[add, move]", "[]", ["line 5", "product.actions"]),
        ("  command: node server.js\n", "", ["product", "needs a `command`"]),
        ("model: claude", "models: { fast: openai }", ["no AI model is chosen"]),
        ("model: claude", "model: claude\nwork: { max_repairs: lots }", ["line 8", "work.max_repairs", "`lots`"]),
        ("model: claude", "model: { use: claude, efort: high }", ["line 7", "model.efort", "did you mean `effort`?"]),
        (
            "model: claude",
            "models: { default: { use: claude, uri: x } }",
            ["models.default.uri", "did you mean `url`?"],
        ),
        ("model: claude", "model: claude\nknowledge: { docs: [guide/] }", ["line 8", "there is no `guide/`"]),
        ("model: claude", "model: claude\nknowledge: { docs: [../secret] }", ["outside the folder"]),
        ("model: claude", "model: claude\nchecks: [{ run: cost }]", ["line 8", "must_pass"]),
        ("actions: [add, move]", "actions: [add, move", ["not valid YAML"]),
    ],
)
def test_a_mistake_is_named_with_its_line_and_a_fix(tmp_path: Path, old: str, new: str, expected: list[str]) -> None:
    with pytest.raises(ConfigError) as e:
        load(write(tmp_path, GOOD.replace(old, new)))
    for part in expected:
        assert part in str(e.value)


def test_every_mistake_is_reported_at_once(tmp_path: Path) -> None:
    with pytest.raises(ConfigError) as e:
        load(write(tmp_path, GOOD.replace("see:", "sea:").replace("connect: mcp", "connect: ftp")))
    assert str(e.value).count("harness.yaml line") == 3


def test_a_missing_or_empty_file_says_so(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="Cannot read"):
        load(tmp_path / "none.yaml")
    with pytest.raises(ConfigError, match="empty"):
        load(write(tmp_path, ""))
