import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { test } from "node:test";
import { KINDS } from "../tasks/authoring.mjs";
import { CHECK_NAMES, score } from "./score.mjs";

const folder = new URL("../tasks/building/", import.meta.url);
const tasks = readdirSync(folder).filter((f) => f.endsWith(".json")).map((f) => JSON.parse(readFileSync(new URL(f, folder), "utf8")));

test("there are 30 building tasks, half of them edits", () => {
  assert.equal(tasks.length, 30);
  assert.equal(tasks.filter((t) => t.type === "edit").length, 15);
});

for (const t of tasks) {
  test(`${t.id}: the correct answer passes and ${t.wrong.length} wrong ones fail for the right reason`, () => {
    assert.ok(score(t, t.correct).correct);
    assert.ok(t.wrong.length >= 3);
    for (const w of t.wrong) {
      const s = score(t, w);
      assert.equal(s.correct, false, w.why);
      assert.ok(KINDS[w.fails](s), `${w.why}: ${JSON.stringify(s)}`);
    }
    for (const q of t.requirements) assert.ok(CHECK_NAMES.includes(q.check), q.check);
  });
}

test("an unreadable design fails and says why", () => {
  const s = score(tasks[0], { outcome: "done", design: "a nice flat" });
  assert.equal(s.correct, false);
  assert.match(s.error, /Line 1/);
});

test("raising the limit does not make a task pass", () => {
  const t = tasks.find((q) => q.id === "b01");
  const s = score(t, { outcome: "done", design: t.correct.design.replace("limit 80", "limit 90") });
  assert.deepEqual([s.correct, s.unwanted], [false, ["the limit was changed"]]);
});

test("a wall that moves does not count its windows as changed", () => {
  const t = tasks.find((q) => q.id === "b17");
  assert.deepEqual(score(t, t.correct).unwanted, []);
});
