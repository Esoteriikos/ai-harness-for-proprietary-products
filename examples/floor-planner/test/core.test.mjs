import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { area, newDesign, Planner, PlannerError, read, validate, write } from "../dist/core/index.js";
import { draw } from "../dist/core/picture.js";

const demo = () => new Planner(read(readFileSync(new URL("../designs/demo.nook", import.meta.url), "utf8")));
const rules = (p) => validate(p.design).map((x) => x.rule);

test("the demo design is valid and survives a round trip through its file", () => {
  const text = readFileSync(new URL("../designs/demo.nook", import.meta.url), "utf8");
  assert.equal(write(read(text)), text);
  assert.deepEqual(rules(demo()), []);
});

test("names with quotes, slashes and line breaks survive the file", () => {
  const p = new Planner(newDesign('A "b" \\ c\nd', 50));
  p.addRoom({ kind: "hall", x: 0, y: 0, width: 200, height: 200, name: 'x\\"y' });
  assert.deepEqual(read(write(p.design)), p.design);
});

test("each rule fires on the smallest design that breaks it", () => {
  const cases = {
    ROOMS_OVERLAP: (p) => p.moveRoom({ room: "r5", x: 540, y: 370 }),
    ROOM_TOO_SMALL: (p) => p.resizeRoom({ room: "r5", width: 190 }),
    ROOM_TOO_NARROW: (p) => p.resizeRoom({ room: "r3", height: 170 }),
    BED_WITHOUT_WINDOW: (p) => p.removeWindow({ window: "w3" }),
    OVER_LIMIT: (p) => { p.design.limit = 55; },
    NO_ENTRANCE: (p) => p.removeDoor({ door: "d1" }),
    UNREACHABLE: (p) => p.removeDoor({ door: "d4" }),
    DOOR_OFF_WALL: (p) => p.changeDoor({ door: "d5", offset: 320 }),
    DOOR_TOO_NARROW: (p) => p.changeDoor({ door: "d2", width: 70 }),
    WINDOW_OFF_WALL: (p) => p.changeWindow({ window: "w3", offset: 300 }),
    OPENINGS_CLASH: (p) => p.addWindow({ room: "r4", side: "E", offset: 250, width: 100 }),
    ITEM_OUTSIDE_ROOM: (p) => p.moveFurniture({ item: "i1", x: 200 }),
    ITEMS_OVERLAP: (p) => p.moveFurniture({ item: "i4", x: 120 }),
    ITEM_BLOCKS_DOOR: (p) => p.moveFurniture({ item: "i1", x: 40, y: 60 }),
  };
  for (const [rule, change] of Object.entries(cases)) {
    const p = demo();
    change(p);
    assert.ok(rules(p).includes(rule), `${rule}: ${rules(p)}`);
  }
});

test("an entrance needs more width than an inside door", () => {
  const p = demo();
  p.changeDoor({ door: "d1", width: 80 });
  assert.deepEqual(rules(p), ["DOOR_TOO_NARROW"]);
  p.changeDoor({ door: "d1", width: 90 });
  assert.deepEqual(rules(p), []);
});

test("moving a wall keeps the rooms behind it in contact", () => {
  const p = demo();
  p.moveWall({ room: "r2", side: "S", by: 40 });
  const [living, kitchen] = ["r2", "r3"].map((id) => p.design.rooms.find((r) => r.id === id));
  assert.deepEqual([living.h, kitchen.y, kitchen.h], [460, 460, 240]);
  assert.equal(p.design.windows.find((w) => w.id === "w2").offset, 40);
  p.moveWall({ room: "r2", side: "S", by: -40 });
  assert.deepEqual(p.design, demo().design);
});

test("removing a room removes what belongs to it", () => {
  const p = demo();
  p.removeRoom({ room: "r5" });
  assert.deepEqual([p.design.doors.length, p.design.items.length, rules(p)], [4, 4, []]);
});

test("a refused action changes nothing", () => {
  const p = demo(), before = write(p.design);
  for (const bad of [
    () => p.addRoom({ kind: "attic", x: 0, y: 0, width: 200, height: 200 }),
    () => p.addRoom({ kind: "bed", x: 0, y: 0, width: 4, height: 3 }),
    () => p.moveWall({ room: "r5", side: "E", by: -200 }),
    () => p.addDoor({ room: "r2", to: "r4" }),
    () => p.addDoor({ room: "r1", to: "out" }),
    () => p.moveRoom({ room: "r9", x: 0, y: 0 }),
    () => p.moveRoom({ room: "r1", x: Number.NaN, y: 0 }),
  ]) assert.throws(bad, PlannerError);
  assert.equal(write(p.design), before);
});

test("free space touches the home and overlaps nothing", () => {
  const p = demo();
  const spots = p.findFreeSpace({ width: 300, height: 300 });
  assert.ok(spots.length > 2);
  for (const s of spots) {
    const q = demo();
    q.addRoom({ kind: "study", x: s.x, y: s.y, width: 300, height: 300 });
    assert.ok(!rules(q).includes("ROOMS_OVERLAP"));
  }
});

test("a room placed next to another shares a wall with it", () => {
  for (const side of ["N", "S"]) {
    const p = new Planner(newDesign());
    p.addRoom({ kind: "hall", x: 0, y: 0, width: 400, height: 200 });
    const r = p.placeNextTo({ next_to: "r1", side, kind: "bed", width: 300, height: 300, line_up: "centre" });
    p.addDoor({ room: "r1", to: r.id, width: 80 });
    assert.ok(!rules(p).includes("DOOR_OFF_WALL"));
    assert.equal(area(r), 9);
  }
});

test("the picture is the same for the same design and differs for another", () => {
  const p = demo(), one = draw(p.design);
  assert.ok(one.equals(draw(demo().design)));
  p.moveFurniture({ item: "i2", y: 200 });
  assert.ok(!one.equals(draw(p.design)));
  assert.equal(one.subarray(1, 4).toString(), "PNG");
});

test("a broken file is refused with its line number", () => {
  assert.throws(() => read("hello"), /Line 1/);
  assert.throws(() => read('NOOK/2 "a"\nlimit 50\nroom r1 bed Bedroom'), /Line 3/);
  assert.throws(() => read('NOOK/2 "a"\nlimit 50\ndoor d1 r1:S|out +0 90'), /does not exist/);
  assert.throws(() => read('NOOK/2 "a"\nlimit 50\nroom r1 bed "A" @ 0,0 300x300\nroom r1 bed "B" @ 0,0 300x300'), /used twice/);
});
