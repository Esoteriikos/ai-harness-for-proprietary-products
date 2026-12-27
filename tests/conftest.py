from __future__ import annotations

import asyncio
import os
import shutil
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest

# No test may use a real key, not even by mistake.
os.environ["HARNESS_NO_ENV_FILE"] = "1"
for name in [n for n in os.environ if n.endswith("_API_KEY")]:
    del os.environ[name]

ROOT = Path(__file__).parent.parent
PLANNER = ROOT / "examples" / "floor-planner"
PRODUCTS = Path(__file__).parent / "products"
sys.path.insert(0, str(PRODUCTS))


def run[T](work: Awaitable[T]) -> T:
    async def go() -> T:
        return await work

    return asyncio.run(go())


@pytest.fixture
def radio(tmp_path: Path) -> Any:
    """A fresh copy of the radio product's config, with an empty shelf."""
    import radio as product

    from harness.config import load

    product.SHELF.clear()
    shutil.copy(PRODUCTS / "radio.yaml", tmp_path)
    shutil.copytree(PRODUCTS / "radio_docs", tmp_path / "radio_docs")
    return load(tmp_path / "radio.yaml")


@pytest.fixture
def planner(tmp_path: Path) -> Callable[[], Any]:
    """The floor planner's config, working on a copy of the designs."""
    if not (PLANNER / "dist" / "server.js").exists():
        pytest.skip("the floor planner is not built: npm ci && npm run build in examples/floor-planner")

    def make(name: str = "harness.yaml") -> Any:
        from harness.config import load

        config = load(PLANNER / name)
        shutil.copytree(PLANNER / "designs", tmp_path / "designs", dirs_exist_ok=True)
        config.product.env = {"NOOK_DESIGNS": str(tmp_path / "designs")}
        config.knowledge.learned = ".harness/none"
        return config

    return make
