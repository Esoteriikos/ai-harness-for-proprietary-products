"""The harness is not built for one product, and does not carry the owner's secrets around."""

import re
from pathlib import Path

from .conftest import ROOT

# Words of the example products. The harness has to work without knowing any of them.
WORDS = [
    "room",
    "rooms",
    "wall",
    "walls",
    "door",
    "doors",
    "window",
    "windows",
    "bedroom",
    "bed",
    "bath",
    "bathroom",
    "kitchen",
    "hall",
    "hallway",
    "floor",
    "flat",
    "house",
    "home",
    "apartment",
    "furniture",
    "sofa",
    "wardrobe",
    "planner",
    "planners",
    "building",
    "architect",
    "architecture",
    "entrance",
    "nook",
    "square",
    "metre",
    "metres",
    "meter",
    "meters",
    "shop",
    "shops",
    "shopping",
    "product_catalogue",
    "catalogue",
    "catalog",
    "stock",
    "discount",
    "discounts",
    "promotion",
    "promotions",
    "price_change",
    "collection",
    "arrival",
    "arrivals",
    "winter",
    "jacket",
    "jackets",
    "customer",
    "customers",
    "checkout",
    "cart",
    "orders",
    "sku",
    "slot",
    "slots",
    "programme",
    "radio",
    "song",
    "songs",
]


def test_the_harness_mentions_no_product_idea() -> None:
    found = []
    for path in sorted((ROOT / "harness").rglob("*.py")):
        for n, line in enumerate(path.read_text(encoding="utf8").splitlines(), 1):
            words = set(re.split(r"[^a-z]+", re.sub(r"(?<=[a-z])(?=[A-Z])", "_", line).lower()))
            if hit := words & set(WORDS):
                found.append(f"{path.relative_to(ROOT)}:{n}: {', '.join(sorted(hit))}")
    assert not found, "\n".join(found)


def test_no_file_in_the_repo_holds_a_key() -> None:
    import subprocess

    files = subprocess.run(
        ["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.splitlines()
    pattern = re.compile(r"sk-(?:ant|proj|or)-[\w-]{20,}|AIza[\w-]{30,}|ghp_\w{30,}")
    for f in files:
        path = Path(ROOT / f)
        if path.exists() and path.suffix not in (".png", ".gif"):
            assert not pattern.search(path.read_text(encoding="utf8", errors="ignore")), f
