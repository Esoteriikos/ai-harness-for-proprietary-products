"""The commands, against both products."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from harness import cli

from .support.scripted import Scripted
from .test_loop import FINISH, PLAN, TALK


def test_check_passes_for_a_python_product(radio: Any, capsys: Any) -> None:
    assert cli.main(["check", "-c", str(radio.folder / "radio.yaml")]) == 0
    out = capsys.readouterr().out
    assert "FAIL" not in out and "Restoring brings back exactly what was there" in out


def test_the_smallest_config_works_with_the_floor_planner(planner: Any, capsys: Any, monkeypatch: Any) -> None:
    config = planner("harness-smallest.yaml")
    monkeypatch.setattr(cli, "load", lambda path: config)
    assert cli.main(["check"]) == 0
    assert "3 offered to the AI" in capsys.readouterr().out


def test_try_accept_and_undo(radio: Any, capsys: Any, monkeypatch: Any) -> None:
    import radio as product

    path = ["-c", str(radio.folder / "radio.yaml")]
    monkeypatch.setattr(cli, "connect", lambda choice: Scripted([[PLAN, TALK], [FINISH], [FINISH]]))
    assert cli.main(["try", "Add a talk", "--accept", *path]) == 0
    out = capsys.readouterr().out
    assert "slots s4 added" in out and "Accepted" in out
    assert len(product.SHELF["monday"]["slots"]) == 4
    assert cli.main(["undo", *path]) == 0
    assert product.SHELF["monday"] == product.fresh()
    assert cli.main(["sessions", *path]) == 0
    assert "undone" in capsys.readouterr().out


def test_check_finds_a_checker_that_changes_its_mind(radio: Any, capsys: Any, monkeypatch: Any) -> None:
    import radio as product

    turns = iter(range(100))
    monkeypatch.setattr(
        product, "check_programme", _named(lambda p: [f"problem {next(turns)}"], product, "check_programme")
    )
    assert cli.main(["check", "-c", str(radio.folder / "radio.yaml")]) == 1
    assert "FAIL  The rule checker gives the same answer twice" in capsys.readouterr().out


def _named(fn: Any, module: Any, name: str) -> Any:
    fn.__module__, fn.__name__ = module.__name__, name
    return fn


def test_errors_are_short_and_say_what_to_do(tmp_path: Path, capsys: Any) -> None:
    (tmp_path / "harness.yaml").write_text(
        "product: { connect: mcp, command: no-such-program, see: a, actions: [b] }\nmodel: claude\n"
    )
    assert cli.main(["check", "-c", str(tmp_path / "harness.yaml")]) == 2
    err = capsys.readouterr().err
    assert "did not start with `no-such-program`" in err and "Fix:" in err and "Traceback" not in err


@pytest.mark.parametrize("name", ["harness.yaml", "harness-smallest.yaml"])
def test_the_example_configs_are_valid(planner: Any, name: str) -> None:
    assert planner(name).models["default"].use == "claude"
