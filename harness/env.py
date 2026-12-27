"""Keys from a `.env` file, so that they need not be typed into every terminal."""

from __future__ import annotations

import os
import re
from pathlib import Path


def load_env(*folders: Path) -> None:
    """Reads `.env` from the first of these folders that has one. What is already set stays as it is.
    With HARNESS_NO_ENV_FILE set, no file is read."""
    if os.environ.get("HARNESS_NO_ENV_FILE"):
        return
    for folder in folders:
        path = folder / ".env"
        if not path.is_file():
            continue
        for line in path.read_text(encoding="utf8", errors="replace").splitlines():
            m = re.match(r"\s*(?:export\s+)?([A-Za-z_]\w*)\s*=\s*(.*?)\s*$", line)
            if m and (value := m[2].strip("\"'")):
                os.environ.setdefault(m[1], value)
        return
