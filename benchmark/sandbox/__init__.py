"""A Docker container for scripts that an AI model wrote. It has no network and sees nothing of this machine."""

from __future__ import annotations

import io
import subprocess
import tarfile
import uuid
from pathlib import Path

from deepagents.backends.protocol import ExecuteResponse, FileDownloadResponse, FileUploadResponse
from deepagents.backends.sandbox import BaseSandbox

from harness.errors import HarnessError

IMAGE = "ai-harness-sandbox:1"
LONGEST = 60_000


def build_image() -> None:
    """Builds the image once. Raises when Docker does not answer."""
    try:
        if subprocess.run(["docker", "image", "inspect", IMAGE], capture_output=True, timeout=60).returncode == 0:
            return
        done = subprocess.run(
            ["docker", "build", "-q", "-t", IMAGE, str(Path(__file__).parent)],
            capture_output=True,
            text=True,
            timeout=600,
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        raise HarnessError("Docker does not answer.", "start Docker, or leave setup D out") from e
    if done.returncode:
        raise HarnessError(f"The sandbox image could not be built: {done.stderr[-500:]}")


class DockerSandbox(BaseSandbox):
    """Use it with `with`. Nothing from this machine is mounted: files go in and out through `docker cp`."""

    def __init__(self) -> None:
        self._name = f"ai-harness-{uuid.uuid4().hex[:12]}"

    def __enter__(self) -> DockerSandbox:
        build_image()
        limits = [
            "--network",
            "none",
            "--memory",
            "512m",
            "--cpus",
            "1",
            "--pids-limit",
            "128",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
        ]
        done = subprocess.run(
            ["docker", "run", "-d", "--rm", "--init", "--name", self._name, *limits, IMAGE, "sleep", "7200"],
            capture_output=True,
            text=True,
            timeout=120,
        )
        if done.returncode:
            raise HarnessError(f"The sandbox did not start: {done.stderr[-500:]}")
        return self

    def __exit__(self, *_: object) -> None:
        subprocess.run(["docker", "rm", "-f", self._name], capture_output=True, timeout=120)

    @property
    def id(self) -> str:
        return self._name

    def execute(self, command: str, *, timeout: int | None = None) -> ExecuteResponse:
        seconds = min(timeout or 60, 120)
        full = ["docker", "exec", "-i", self._name, "timeout", "-k", "5", str(seconds), "sh", "-c", command]
        try:
            done = subprocess.run(full, capture_output=True, stdin=subprocess.DEVNULL, timeout=seconds + 30)
        except subprocess.TimeoutExpired:
            return ExecuteResponse("The command took too long.", 124)
        text = (done.stdout + done.stderr).decode(errors="replace")
        return ExecuteResponse(text[:LONGEST], done.returncode, len(text) > LONGEST)

    def upload_files(self, files: list[tuple[str, bytes]]) -> list[FileUploadResponse]:
        pack = io.BytesIO()
        with tarfile.open(fileobj=pack, mode="w") as tar:
            made: set[str] = set()
            for path, data in files:
                parts = path.strip("/").split("/")
                for n in range(1, len(parts)):
                    folder = "/".join(parts[:n])
                    if folder not in made and folder not in ("work", "tmp"):
                        made.add(folder)
                        info = tarfile.TarInfo(folder)
                        info.type, info.mode, info.uid, info.gid = tarfile.DIRTYPE, 0o755, 1000, 1000
                        tar.addfile(info)
                info = tarfile.TarInfo("/".join(parts))
                info.size, info.mode, info.uid, info.gid = len(data), 0o644, 1000, 1000
                tar.addfile(info, io.BytesIO(data))
        done = subprocess.run(
            ["docker", "cp", "-", f"{self._name}:/"], input=pack.getvalue(), capture_output=True, timeout=120
        )
        error = done.stderr.decode(errors="replace")[-300:] if done.returncode else None
        return [FileUploadResponse(path=p, error=error) for p, _ in files]

    def download_files(self, paths: list[str]) -> list[FileDownloadResponse]:
        out = []
        for path in paths:
            done = subprocess.run(["docker", "exec", self._name, "cat", "--", path], capture_output=True, timeout=120)
            out.append(
                FileDownloadResponse(path=path, error="file_not_found")
                if done.returncode
                else FileDownloadResponse(path=path, content=done.stdout)
            )
        return out
