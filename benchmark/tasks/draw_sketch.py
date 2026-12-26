"""Draws a pencil-like sketch of a task's correct design: python benchmark/tasks/draw_sketch.py FOLDER

These drawings stand in for photographs of hand-drawn sketches. Photographs go in `sketches/yours`.
"""

import json
import math
import random
import re
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOM = re.compile(r'^room (r\d+) \w+ "(.*)" @ (-?\d+),(-?\d+) (\d+)x(\d+)$')
DOOR = re.compile(r"^door d\d+ (r\d+):(\w)\|(\S+) \+(-?\d+) (\d+)$")
WINDOW = re.compile(r"^window w\d+ (r\d+):(\w) \+(-?\d+) (\d+)$")
INK = (58, 58, 66)
PAPER = (247, 244, 236)
SCALE = 1.05


def draw(text: str, seed: int) -> Image.Image:
    rng = random.Random(seed)
    lines = text.splitlines()
    rooms = {m[1]: (m[2], *map(int, m.groups()[2:])) for m in map(ROOM.match, lines) if m}
    right = max(x + w for _, x, _, w, _ in rooms.values())
    low = max(y + h for _, _, y, _, h in rooms.values())
    pad = 70
    image = Image.new("RGB", (int(right * SCALE) + 2 * pad, int(low * SCALE) + 2 * pad), PAPER)
    pen = ImageDraw.Draw(image)

    def at(x: float, y: float) -> tuple[float, float]:
        return pad + x * SCALE, pad + y * SCALE

    def stroke(a: tuple[float, float], b: tuple[float, float], width: int = 3) -> None:
        length = math.dist(a, b)
        steps = max(2, int(length / 18))
        bend = rng.uniform(-2.5, 2.5)
        points = []
        for i in range(steps + 1):
            t = i / steps
            sway = bend * math.sin(math.pi * t)
            points.append(
                (
                    a[0] + (b[0] - a[0]) * t + sway * (b[1] - a[1]) / (length or 1) + rng.uniform(-0.8, 0.8),
                    a[1] + (b[1] - a[1]) * t - sway * (b[0] - a[0]) / (length or 1) + rng.uniform(-0.8, 0.8),
                )
            )
        pen.line(points, fill=INK, width=width, joint="curve")

    def ends(room: str, side: str, offset: int, width: int) -> tuple[tuple[float, float], tuple[float, float]]:
        _, x, y, w, h = rooms[room]
        if side in "NS":
            line = y if side == "N" else y + h
            return at(x + offset, line), at(x + offset + width, line)
        line = x if side == "W" else x + w
        return at(line, y + offset), at(line, y + offset + width)

    for _, x, y, w, h in rooms.values():
        corners = [at(x, y), at(x + w, y), at(x + w, y + h), at(x, y + h)]
        for a, b in zip(corners, corners[1:] + corners[:1], strict=True):
            stroke(a, b)
    openings = [(m, True) for m in map(DOOR.match, lines) if m] + [(m, False) for m in map(WINDOW.match, lines) if m]
    for m, is_door in openings:
        side, offset, width = m[2], int(m[4 if is_door else 3]), int(m[5 if is_door else 4])
        a, b = ends(m[1], side, offset, width)
        pen.line([a, b], fill=PAPER, width=12)
        flat = side in "NS"
        if is_door:
            swing = width * SCALE * 0.6
            stroke(a, (b[0] - 12, b[1] - swing) if flat else (b[0] - swing, b[1] - 12), 2)
        else:
            for shift in (-4, 4):
                move = (0, shift) if flat else (shift, 0)
                stroke((a[0] + move[0], a[1] + move[1]), (b[0] + move[0], b[1] + move[1]), 2)
    for name, x, y, w, h in rooms.values():
        size = f"{w / 100:g} x {h / 100:g}"
        tall = h > w and w < 200
        room = (h if tall else w) * SCALE - 50
        points = 30
        while max(ImageFont.load_default(points).getlength(s) for s in (name, size)) > room and points > 12:
            points -= 1
        font = ImageFont.load_default(points)
        label = Image.new("L", (int(room + 50), points * 3), 0)
        words = ImageDraw.Draw(label)
        for row, part in enumerate((name, size)):
            left = (label.width - font.getlength(part)) / 2 + rng.uniform(-4, 4)
            words.text((left, row * points * 1.3), part, font=font, fill=235)
        label = label.rotate((90 if tall else 0) + rng.uniform(-2.5, 2.5), expand=True)
        cx, cy = at(x + w / 2, y + h / 2)
        image.paste(INK, (int(cx - label.width / 2), int(cy - label.height / 2)), label)
    stroke((26, 62), (26, 34), 2)
    pen.text((17, 4), "N", font=ImageFont.load_default(26), fill=INK)
    return image.rotate(rng.uniform(-1.2, 1.2), expand=True, fillcolor=PAPER).filter(ImageFilter.GaussianBlur(0.6))


def main() -> None:
    folder = Path(sys.argv[1] if len(sys.argv) > 1 else "benchmark/tasks/building")
    drawn = 0
    for path in sorted(folder.glob("*.json")):
        task = json.loads(path.read_text(encoding="utf8"))
        if "sketch" in task:
            picture = draw(task["correct"]["design"], seed=len(task["prompt"]) + int(re.sub(r"\D", "", task["id"])))
            picture.quantize(32).save(folder / task["sketch"], optimize=True)
            drawn += 1
    print(f"{drawn} sketches drawn")


if __name__ == "__main__":
    main()
