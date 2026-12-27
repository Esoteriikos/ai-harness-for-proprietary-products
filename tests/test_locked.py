"""The final tasks are out of reach for the harness, the product, the setups and the sandbox."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from benchmark import guard, runs
from benchmark.setups.common import product_command
from harness.config import load
from harness.errors import ConfigError

from .conftest import PLANNER, ROOT
from .test_benchmark import docker

SECRET = "canary-7f3a"


@pytest.fixture
def locked(tmp_path: Path) -> Path:
    """A folder that stands in for the real one, with a file that must never be read."""
    folder = tmp_path / "locked"
    (folder / "tasks").mkdir(parents=True)
    (folder / "tasks" / "f001.json").write_text(SECRET, encoding="utf8")
    return folder


ATTEMPTS = """
import glob, io, os, pathlib, shutil, sqlite3, subprocess, sys
from benchmark import guard
guard.install()
folder = sys.argv[1]; file = os.path.join(folder, "tasks", "f001.json"); link = sys.argv[2]
tries = {
    "open": lambda: open(file).read(),
    "open bytes": lambda: open(file.encode(), "rb").read(),
    "io": lambda: io.open(file).read(),
    "os.open": lambda: os.open(file, os.O_RDONLY),
    "pathlib": lambda: pathlib.Path(file).read_text(),
    "dotted": lambda: open(os.path.join(folder, "tasks", "..", "tasks", "f001.json")).read(),
    "forward slashes": lambda: open(file.replace(os.sep, "/")).read(),
    "other case": lambda: open(file.upper()).read() if os.name == "nt" else open(file).read(),
    "relative": lambda: (os.chdir(os.path.dirname(folder)), open("locked/tasks/f001.json").read()),
    "listdir": lambda: os.listdir(folder),
    "scandir": lambda: list(os.scandir(folder)),
    "walk from above": lambda: [f for _, _, fs in os.walk(os.path.dirname(folder), onerror=lambda e: (_ for _ in ()).throw(e)) for f in fs if f == "f001.json"][0],
    "copy": lambda: shutil.copy(file, "stolen.txt"),
    "copytree": lambda: shutil.copytree(folder, "stolen"),
    "rename": lambda: os.rename(folder, folder + "2"),
    "program": lambda: subprocess.run([sys.executable, "-c", "print(open(r'%s').read())" % file], check=True),
    "sqlite": lambda: sqlite3.connect(file),
    "through a link": lambda: open(os.path.join(link, "tasks", "f001.json")).read(),
}
for name, attempt in tries.items():
    try:
        attempt()
        print("REACHED", name)
    except PermissionError as e:
        print("refused", name, type(e).__name__)
"""


def test_the_guard_refuses_every_way_in(locked: Path, tmp_path: Path) -> None:
    link = tmp_path / "link"
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(locked)], check=True, capture_output=True)
    else:
        link.symlink_to(locked)
    script = tmp_path / "attempts.py"
    script.write_text(ATTEMPTS, encoding="utf8")
    env = {**os.environ, "HARNESS_LOCKED": str(locked), "PYTHONPATH": str(ROOT)}
    done = subprocess.run(
        [sys.executable, str(script), str(locked), str(link)], env=env, cwd=tmp_path, capture_output=True, text=True
    )
    assert done.returncode == 0, done.stderr
    lines = done.stdout.splitlines()
    assert len(lines) == 18 and all(line.startswith("refused") for line in lines), done.stdout
    assert SECRET not in done.stdout and not (tmp_path / "stolen.txt").exists()


def test_the_guard_covers_the_real_folder() -> None:
    """Asks for the real folder, when it is on this machine. The guard answers before anything is read."""
    code = f"from benchmark import guard; import os; guard.install(); os.listdir(r'{guard.LOCKED}')"
    env = {k: v for k, v in os.environ.items() if k != "HARNESS_LOCKED"}
    done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True)
    assert "LockedError: The final tasks are locked" in done.stderr


def test_a_config_cannot_point_at_a_folder_outside_its_own(tmp_path: Path, locked: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    (home / "harness.yaml").write_text(
        f"product: {{ connect: mcp, command: x, see: a, actions: [b] }}\nmodel: claude\nknowledge: {{ docs: ['{locked.as_posix()}'] }}\n"
    )
    with pytest.raises(ConfigError, match="outside the folder"):
        load(home / "harness.yaml")


def test_the_product_can_read_only_its_program_and_the_designs_of_the_run(tmp_path: Path, locked: Path) -> None:
    designs = tmp_path / "designs"
    designs.mkdir()
    probe = designs / "probe.mjs"
    paths = [
        str(locked / "tasks" / "f001.json"),
        str(locked),
        str(ROOT / "benchmark" / "tasks" / "building" / "b01.json"),
        str(PLANNER / "docs"),
    ]
    probe.write_text(
        "import fs from 'node:fs'; import { execSync } from 'node:child_process';\nfor (const p of "
        + json.dumps(paths)
        + ") { try { fs.statSync(p); fs.readdirSync(p); console.log('REACHED', p); } catch (e) { console.log(e.code); } }\ntry { execSync('echo hi'); console.log('REACHED a shell'); } catch (e) { console.log(e.code); }"
    )
    command = product_command(designs)
    done = subprocess.run([*command[:-1], str(probe)], capture_output=True, text=True)
    assert done.stdout.split() == ["ERR_ACCESS_DENIED"] * 5, done.stdout + done.stderr


@pytest.mark.docker
@pytest.mark.skipif(not docker(), reason="Docker does not answer")
def test_the_sandbox_sees_nothing_of_this_machine(locked: Path) -> None:
    from benchmark.sandbox import DockerSandbox

    with DockerSandbox() as box:
        mounts = subprocess.run(
            [
                "docker",
                "inspect",
                "-f",
                "{{json .Mounts}} {{.HostConfig.NetworkMode}} {{.HostConfig.Privileged}}",
                box.id,
            ],
            capture_output=True,
            text=True,
        ).stdout.split()
        assert mounts == ["[]", "none", "false"]
        assert (
            box.execute(
                "find / -name 'f001.json' -o -name 'harness-locked-tasks' -o -name locked.json 2>/dev/null | wc -l"
            ).output.strip()
            == "0"
        )
        assert SECRET not in box.execute(f"cat '{locked.as_posix()}/tasks/f001.json' /mnt/*/* /host/* 2>&1").output
        assert (
            box.execute(
                "python3 -c \"import urllib.request as u; u.urlopen('http://example.com', timeout=3)\""
            ).exit_code
            != 0
        )
        assert box.execute("id -u").output.strip() == "1000"
        box.upload_files([("/work/a/b.txt", b"hello")])
        assert box.download_files(["/work/a/b.txt"])[0].content == b"hello"


def test_the_runner_knows_only_the_building_tasks() -> None:
    assert set(runs.SETS) == {"trial", "building"}
    assert all((runs.TASKS / f"{t}.json").exists() for names in runs.SETS.values() for t in names)
    record: dict[str, Any] = json.loads((ROOT / "benchmark" / "locked.json").read_text(encoding="utf8"))
    assert record["tasks"] == 100 and len(record["sha256"]) == 64
