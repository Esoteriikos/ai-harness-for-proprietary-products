// Scores one answer to one task. It is code only: the planner's own rules, the task's requirements,
// and a comparison with the design the task started from.
import { area, itemRect, OUTSIDE, opening, read, shared, SIDES, totalArea, validate, write } from "../../examples/floor-planner/dist/core/index.js";

/** Rooms by id ("#r2"), by name ("=Bedroom 1") or by kind ("bed"). */
export function pick(d, sel) {
  return d.rooms.filter((r) => sel[0] === "#" ? r.id === sel.slice(1) : sel[0] === "=" ? r.name.toLowerCase() === sel.slice(1).toLowerCase() : r.kind === sel);
}
const some = (list, test) => list.length > 0 && list.some(test);
const every = (list, test) => list.length > 0 && list.every(test);
const between = (v, { min = -Infinity, max = Infinity, is }) => is === undefined ? v >= min && v <= max : v === is;
const joins = (d, a, b) => d.doors.some((o) => (o.room === a.id && o.to === b.id) || (o.room === b.id && o.to === a.id));
const beyond = { N: (a, b) => a.y + a.h <= b.y, S: (a, b) => a.y >= b.y + b.h, W: (a, b) => a.x + a.w <= b.x, E: (a, b) => a.x >= b.x + b.w };
const items = (d, q) => d.items.filter((i) => (!q.kind || i.kind === q.kind) && (!q.id || i.id === q.id) && (!q.in || pick(d, q.in).some((r) => r.id === i.room)));

const CHECKS = {
  count: (d, q) => between(pick(d, q.of).length, q),
  only: (d, q) => d.rooms.every((r) => q.kinds.includes(r.kind)),
  area: (d, q) => every(pick(d, q.of), (r) => between(area(r), q)),
  some_area: (d, q) => some(pick(d, q.of), (r) => between(area(r), q)),
  across: (d, q) => every(pick(d, q.of), (r) => between(Math.min(r.w, r.h), q)),
  extent: (d, q) => d.rooms.length > 0 && between(Math.max(...d.rooms.map((r) => r.x + r.w)) - Math.min(...d.rooms.map((r) => r.x)), { max: q.width }),
  apart: (d, q) => !pick(d, q.of).some((a) => pick(d, q.of).some((b) => a.id !== b.id && SIDES.some((s) => shared(a, s, b)))),
  total: (d, q) => between(totalArea(d), q),
  size: (d, q) => every(pick(d, q.of), (r) => (between(r.w, { is: q.w }) && between(r.h, { is: q.h })) || (!!q.either && r.w === q.h && r.h === q.w)),
  at: (d, q) => every(pick(d, q.of), (r) => between(r.x, { is: q.x }) && between(r.y, { is: q.y })),
  named: (d, q) => every(pick(d, q.of), (r) => r.name === q.name),
  kind: (d, q) => every(pick(d, q.of), (r) => r.kind === q.kind),
  faces: (d, q) => every(pick(d, q.of), (r) => d.windows.some((w) => w.room === r.id && w.side === q.side)),
  some_faces: (d, q) => some(pick(d, q.of), (r) => d.windows.some((w) => w.room === r.id && w.side === q.side)),
  windows: (d, q) => every(pick(d, q.of), (r) => between(d.windows.filter((w) => w.room === r.id && (!q.side || w.side === q.side)).length, q)),
  window_width: (d, q) => every(d.windows.filter((w) => pick(d, q.of).some((r) => r.id === w.room)), (w) => between(w.width, q)),
  door: (d, q) => { const a = pick(d, q.a); return q.b === OUTSIDE ? some(a, (r) => d.doors.some((o) => o.room === r.id && o.to === OUTSIDE && (!q.side || o.side === q.side))) : (q.each ? every : some)(a, (r) => some(pick(d, q.b), (s) => joins(d, r, s))); },
  no_door: (d, q) => q.b === OUTSIDE ? !pick(d, q.a).some((r) => d.doors.some((o) => o.room === r.id && o.to === OUTSIDE)) : !pick(d, q.a).some((r) => pick(d, q.b).some((s) => joins(d, r, s))),
  doors: (d, q) => every(pick(d, q.of), (r) => between(d.doors.filter((o) => o.room === r.id || o.to === r.id).length, q)),
  door_width: (d, q) => every(d.doors.filter((o) => q.id ? o.id === q.id : q.b === OUTSIDE ? o.to === OUTSIDE : true), (o) => between(o.width, q)),
  entrances: (d, q) => between(d.doors.filter((o) => o.to === OUTSIDE).length, q),
  touch: (d, q) => some(pick(d, q.a), (a) => some(pick(d, q.b), (b) => a.id !== b.id && SIDES.some((s) => shared(a, s, b)))),
  beyond: (d, q) => every(pick(d, q.a), (a) => every(pick(d, q.b), (b) => beyond[q.side](a, b))),
  larger: (d, q) => every(pick(d, q.a), (a) => every(pick(d, q.b).filter((b) => b.id !== a.id), (b) => area(a) > area(b))),
  largest: (d, q) => some(pick(d, q.of), (a) => d.rooms.every((b) => b.id === a.id || area(a) > area(b))),
  same_size: (d, q) => new Set(pick(d, q.of).map(area)).size === 1,
  items: (d, q) => between(items(d, q).length, q),
  item_at_wall: (d, q) => every(items(d, q), (i) => { const r = d.rooms.find((o) => o.id === i.room), b = itemRect({ x: 0, y: 0, w: 0, h: 0 }, i); return { N: b.y === 0, W: b.x === 0, S: b.y + b.h === r.h, E: b.x + b.w === r.w }[q.side]; }),
  item_turn: (d, q) => every(items(d, q), (i) => i.turn === q.is),
  gone: (d, q) => ![...d.rooms, ...d.doors, ...d.windows, ...d.items].some((o) => o.id === q.id),
};
export const CHECK_NAMES = Object.keys(CHECKS);

const TYPE = { r: "room", d: "door", w: "window", i: "item" };
const everything = (d) => new Map([...d.rooms, ...d.doors, ...d.windows, ...d.items].map((o) => [o.id, o]));

/** Where an opening or an item is in the home, so that a wall which moves does not count as a change to it. */
function place(d, o) {
  const r = d.rooms.find((q) => q.id === o.room);
  return o.id[0] === "i" ? JSON.stringify([o.kind, o.room, itemRect(r, o)]) : JSON.stringify([o.room, o.to, o.side, opening(r, o)]);
}

/** Changes the task did not ask for. `allow` lists ids that may change or go, and how many objects of each type may be added. */
export function unwanted(before, after, allow = {}) {
  const out = [], was = everything(before), now = everything(after), added = {};
  for (const [id, o] of was) {
    const n = now.get(id);
    if (!n) { if (!allow.remove?.includes(id)) out.push(`${id} was removed`); continue; }
    if (allow.change?.includes(id) || JSON.stringify(o) === JSON.stringify(n)) continue;
    if (id[0] !== "r" && place(before, o) === place(after, n)) continue;
    out.push(`${id} was changed`);
  }
  for (const id of now.keys()) if (!was.has(id)) (added[TYPE[id[0]]] ??= []).push(id);
  for (const [type, ids] of Object.entries(added)) if (ids.length > (allow.add?.[type] ?? 0)) out.push(`${ids.length} ${type}s were added: ${ids.join(", ")}`);
  if (before.name !== after.name) out.push("the design was renamed");
  if (before.limit !== after.limit) out.push("the limit was changed");
  return out;
}

/** `answer` is { outcome: "done" | "impossible", design: ".nook text" }. */
export function score(task, answer) {
  const start = read(task.start), result = { correct: false, outcome_ok: answer.outcome === task.expect, broken_rules: [], unmet: [], unwanted: [], error: null };
  let d;
  try { d = read(answer.design); } catch (e) { return { ...result, error: `The design cannot be read: ${e.message}` }; }
  if (task.expect === "impossible") {
    if (write(d) !== write(start)) result.unwanted.push("the design was changed");
  } else {
    result.broken_rules = validate(d).map((p) => p.rule);
    result.unmet = task.requirements.filter((q) => !CHECKS[q.check](d, q)).map((q) => q.text ?? JSON.stringify(q));
    result.unwanted = task.type === "new" ? [before(start, d, "name"), before(start, d, "limit")].filter(Boolean) : unwanted(start, d, task.allow);
  }
  result.correct = result.outcome_ok && !result.broken_rules.length && !result.unmet.length && !result.unwanted.length;
  return result;
}
const before = (a, b, key) => a[key] === b[key] ? null : `the ${key} was changed`;
