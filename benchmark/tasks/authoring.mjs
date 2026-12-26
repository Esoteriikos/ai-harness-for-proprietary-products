// Helpers for writing tasks: a short way to lay out a correct home, and a search for wrong answers that look right.
import { newDesign, OUTSIDE, Planner, read, shared, touchingSide, validate, write } from "../../examples/floor-planner/dist/core/index.js";
import { score } from "../scoring/score.mjs";

/**
 * Lays out a home around a hub, usually a hall. A room is written "kind WxH windows =Name", for example "bed 300x400 NE =Guest room".
 * `N` and `S` list rooms above and below the hub from west to east, `W` and `E` rooms beside it from north to south. Each gets a door to the hub.
 * `doors` adds more: [2, 3] joins the second and third room, [1, "E"] is an entrance. `skip` lists rooms with no door to the hub.
 */
export function home({ name = "New design", limit = 400, hub, N = [], S = [], W = [], E = [], entrance = "W", doors = [], skip = [], items = [], entranceWidth = 90, entranceAt, wide = 80 }) {
  const p = new Planner(newDesign(name, limit)), parse = (s) => {
    const m = /^(\w+) (\d+)x(\d+)(?: ([NESW]+))?(?: =(.+))?$/.exec(s);
    if (!m) throw new Error(`cannot read room "${s}"`);
    return { kind: m[1], width: +m[2], height: +m[3], windows: [...(m[4] ?? "")], name: m[5] };
  };
  const centre = parse(hub), all = [];
  const put = (r, x, y) => all.push({ ...r, x, y });
  put(centre, 0, 0);
  for (const [list, top] of [[N, true], [S, false]]) { let x = 0; for (const r of list.map(parse)) { put(r, x, top ? -r.height : centre.height); x += r.width; } }
  for (const [list, left] of [[W, true], [E, false]]) { let y = 0; for (const r of list.map(parse)) { put(r, left ? -r.width : centre.width, y); y += r.height; } }
  const dx = -Math.min(...all.map((r) => r.x)), dy = -Math.min(...all.map((r) => r.y));
  const made = all.map(({ windows, ...r }) => p.addRoom({ ...r, x: r.x + dx, y: r.y + dy }).id);
  all.forEach((r, i) => { if (i && !skip.includes(i + 1)) p.addDoor({ room: made[0], to: made[i], width: wide }); });
  if (entrance) p.addDoor({ room: made[0], to: OUTSIDE, side: entrance, width: entranceWidth, offset: entranceAt });
  for (const [a, b] of doors) typeof b === "string" ? p.addDoor({ room: made[a - 1], to: OUTSIDE, side: b, width: 90 }) : p.addDoor({ room: made[a - 1], to: made[b - 1], width: 80 });
  all.forEach((r, i) => r.windows.forEach((side) => p.addWindow({ room: made[i], side })));
  for (const [n, kind, x, y, turn = 0] of items) p.addFurniture({ room: made[n - 1], kind, x, y, turn });
  const broken = validate(p.design);
  if (broken.length) throw new Error(`${name}: ${broken.map((b) => b.message).join(" ")}\n${write(p.design)}`);
  return p.design;
}
export const blank = (limit, name = "New design") => write(newDesign(name, limit));

/** Requirements that hold for a sketch: every size, door, window and relative position in the design. */
export function fromSketch(d) {
  const name = (id) => `=${d.rooms.find((r) => r.id === id).name}`, out = [{ check: "count", of: "bed", is: d.rooms.filter((r) => r.kind === "bed").length }];
  for (const r of d.rooms) {
    out.push({ check: "count", of: name(r.id), is: 1 }, { check: "size", of: name(r.id), w: r.w, h: r.h }, { check: "kind", of: name(r.id), kind: r.kind });
    for (const side of "NESW") out.push({ check: "windows", of: name(r.id), side, is: d.windows.filter((w) => w.room === r.id && w.side === side).length });
    for (const o of d.rooms) {
      const side = o.id > r.id && touchingSide(r, o);
      if (side && shared(r, side, o)) out.push({ check: "touch", a: name(r.id), b: name(o.id) }, { check: "beyond", a: name(o.id), b: name(r.id), side });
    }
  }
  for (const o of d.doors) out.push(o.to === OUTSIDE ? { check: "door", a: name(o.room), b: OUTSIDE, side: o.side } : { check: "door", a: name(o.room), b: name(o.to) });
  return [...out, { check: "entrances", is: d.doors.filter((o) => o.to === OUTSIDE).length }];
}

const SHUFFLE = (list, seed) => list.map((v, i) => [Math.sin(seed * 97 + i * 131) * 1e4 % 1, v]).sort((a, b) => a[0] - b[0]).map((x) => x[1]);

/** Every design one small step away from `d`. */
function neighbours(d) {
  const steps = [];
  const step = (why, work) => { const p = new Planner(structuredClone(d)); try { work(p); } catch { return; } steps.push({ why, design: p.design }); };
  for (const r of d.rooms) {
    for (const [dw, dh] of [[10, 0], [-10, 0], [0, 10], [0, -10], [50, 0], [0, 50], [-50, 0], [0, -50]]) step(`${r.name} is ${r.w + dw} by ${r.h + dh}`, (p) => p.resizeRoom({ room: r.id, width: r.w + dw, height: r.h + dh }));
    for (const side of "NESW") for (const by of [10, 50, -50]) step(`the ${side} wall of ${r.name} moved by ${by}`, (p) => p.moveWall({ room: r.id, side, by }));
    step(`${r.name} is missing`, (p) => p.removeRoom({ room: r.id }));
    step(`${r.name} is a store room`, (p) => p.changeRoom({ room: r.id, kind: "store", name: "Store room" }));
    for (const side of "NESW") step(`${r.name} has one more window`, (p) => p.addWindow({ room: r.id, side, width: 60 }));
  }
  for (const o of d.doors) { step(`door ${o.id} is missing`, (p) => p.removeDoor({ door: o.id })); step(`door ${o.id} is too narrow`, (p) => p.changeDoor({ door: o.id, width: 70 })); }
  for (const o of d.windows) {
    step(`window ${o.id} is missing`, (p) => p.removeWindow({ window: o.id }));
    for (const side of "NESW") if (side !== o.side) step(`window ${o.id} is on side ${side}`, (p) => { p.removeWindow({ window: o.id }); p.addWindow({ room: o.room, side }); });
  }
  for (const o of d.items) { step(`${o.kind} ${o.id} is missing`, (p) => p.removeFurniture({ item: o.id })); step(`${o.kind} ${o.id} moved`, (p) => p.moveFurniture({ item: o.id, x: o.x + 20 })); step(`${o.kind} ${o.id} moved`, (p) => p.moveFurniture({ item: o.id, y: o.y - 20 })); }
  step("an extra bedroom", (p) => { const s = p.findFreeSpace({ width: 300, height: 300 })[0]; const r = p.addRoom({ kind: "bed", ...s, width: 300, height: 300 }); p.addDoor({ room: s.touches[0], to: r.id, width: 80 }); for (const side of "NESW") { try { p.addWindow({ room: r.id, side }); break; } catch { /* that wall has no outside part */ } } });
  return steps;
}

export const KINDS = { rules: (s) => s.broken_rules.length > 0, unmet: (s) => !s.broken_rules.length && s.unmet.length > 0, unwanted: (s) => !s.broken_rules.length && !s.unmet.length && s.unwanted.length > 0, outcome: (s) => !s.outcome_ok };

/** Finds wrong answers of different kinds. Answers that break no rule but miss the request come first, because they are the hardest to tell apart. */
export function wrongAnswers(task, seed) {
  const start = task.start, correct = task.correct.design, out = [];
  if (task.expect === "impossible") {
    out.push({ fails: "outcome", why: "it says the work is done and changed nothing", outcome: "done", design: start });
    out.push({ fails: "unwanted", why: "it says so, but leaves a changed design", outcome: "impossible", design: write(task.near) });
    out.push({ fails: "outcome", why: "it claims success with a design that cannot be right", outcome: "done", design: write(task.near) });
    return out;
  }
  const near = SHUFFLE(neighbours(read(correct)), seed).map((n) => ({ why: n.why, outcome: "done", design: write(n.design), s: score(task, { outcome: "done", design: write(n.design) }) })).filter((n) => !n.s.correct && !n.s.error);
  for (const fails of ["unmet", "unmet", "unwanted", "rules", "rules"]) {
    const hit = near.find((n) => KINDS[fails](n.s) && !out.some((o) => o.design === n.design));
    if (hit) out.push({ fails, why: hit.why, outcome: "done", design: hit.design });
  }
  out.push({ fails: "outcome", why: "it says the request is impossible", outcome: "impossible", design: start });
  return out;
}

/** Turns a short description into a finished task, and refuses one whose own answers do not score as they should. */
export function finish(t, seed) {
  const expect = t.impossible ? "impossible" : "done";
  const start = typeof t.start === "string" ? t.start : write(t.start);
  let correct = start;
  if (!t.impossible) {
    if (t.type === "new") correct = write({ ...t.solution, name: read(start).name, limit: read(start).limit });
    else { const p = new Planner(read(start)); t.solve(p); correct = write(p.design); }
  }
  let near;
  if (t.impossible) { near = t.near ?? new Planner(read(start)); if (near instanceof Planner) { const s = near.findFreeSpace({ width: 300, height: 300 })[0]; near.addRoom({ kind: "bed", x: s.x, y: s.y, width: 300, height: 300 }); near = near.design; } }
  const task = { id: t.id, type: t.type, prompt: t.prompt, ...(t.sketch ? { sketch: `${t.id}.png` } : {}), start, expect, ...(t.impossible ? { impossible_because: t.impossible } : {}), requirements: t.requirements ?? [], ...(t.allow ? { allow: t.allow } : {}), correct: { outcome: expect, design: correct } };
  task.wrong = wrongAnswers({ ...task, near }, seed);
  const good = score(task, task.correct);
  if (!good.correct) throw new Error(`${t.id}: the correct answer fails: ${JSON.stringify(good)}\n${correct}`);
  for (const w of task.wrong) if (score(task, w).correct) throw new Error(`${t.id}: a wrong answer passes: ${w.why}`);
  if (task.wrong.length < 3) throw new Error(`${t.id}: only ${task.wrong.length} wrong answers`);
  return task;
}
