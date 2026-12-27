import { CATALOGUE, OUTSIDE, PlannerError, ROOM_KINDS, SIDES, type Design, type ItemKind, type RoomKind, type Side } from "./types.js";

const HEAD = "NOOK/2";
const quote = (s: string) => `"${s.replace(/[\\"]/g, "\\$&").replace(/\n/g, "\\n")}"`;
const unquote = (s: string) => s.replace(/\\(.)/g, (_, c: string) => (c === "n" ? "\n" : c));
const TEXT = String.raw`"((?:[^"\\]|\\.)*)"`;
const N = String.raw`(-?\d+)`;

export function write(d: Design): string {
  return [
    `${HEAD} ${quote(d.name)}`,
    `limit ${d.limit}`,
    ...d.rooms.map((r) => `room ${r.id} ${r.kind} ${quote(r.name)} @ ${r.x},${r.y} ${r.w}x${r.h}`),
    ...d.doors.map((o) => `door ${o.id} ${o.room}:${o.side}|${o.to} +${o.offset} ${o.width}`),
    ...d.windows.map((o) => `window ${o.id} ${o.room}:${o.side} +${o.offset} ${o.width}`),
    ...d.items.map((i) => `item ${i.id} ${i.room} ${i.kind} ${i.x},${i.y} turn ${i.turn}`),
    `next room=${d.next.room} door=${d.next.door} window=${d.next.window} item=${d.next.item}`,
    "",
  ].join("\n");
}

const RULES: Record<string, RegExp> = {
  limit: /^limit (\d+(?:\.\d+)?)$/,
  room: new RegExp(String.raw`^room (r\d+) (\w+) ${TEXT} @ ${N},${N} (\d+)x(\d+)$`),
  door: new RegExp(String.raw`^door (d\d+) (r\d+):([NESW])\|(r\d+|${OUTSIDE}) \+${N} (\d+)$`),
  window: new RegExp(String.raw`^window (w\d+) (r\d+):([NESW]) \+${N} (\d+)$`),
  item: new RegExp(String.raw`^item (i\d+) (r\d+) (\w+) ${N},${N} turn (0|90)$`),
  next: /^next room=(\d+) door=(\d+) window=(\d+) item=(\d+)$/,
};

/** Reads a .nook file. `next` may be left out when a file is written by hand. */
export function read(text: string): Design {
  const lines = text.replace(/\r\n/g, "\n").split("\n");
  const head = new RegExp(`^${HEAD} ${TEXT}$`).exec(lines[0]?.trim() ?? "");
  if (!head) throw new PlannerError(`Line 1: a design starts with ${HEAD} "name".`);
  const d: Design = { name: unquote(head[1]!), limit: 0, rooms: [], doors: [], windows: [], items: [], next: { room: 1, door: 1, window: 1, item: 1 } };
  const ids = new Set<string>();
  let next = false;
  lines.slice(1).forEach((raw, i) => {
    const line = raw.trim(), at = `Line ${i + 2}`;
    if (!line || line.startsWith("#")) return;
    const word = line.split(" ")[0]!;
    const m = RULES[word]?.exec(line);
    if (!m) throw new PlannerError(`${at}: cannot read "${line.slice(0, 80)}".`);
    const g = (n: number) => m[n]!, num = (n: number) => Number(m[n]);
    if (word !== "limit" && word !== "next") {
      if (ids.has(g(1))) throw new PlannerError(`${at}: ${g(1)} is used twice.`);
      ids.add(g(1));
    }
    if (word === "limit") d.limit = num(1);
    else if (word === "room") {
      if (!ROOM_KINDS.includes(g(2) as RoomKind)) throw new PlannerError(`${at}: "${g(2)}" is not a kind of room. Use ${ROOM_KINDS.join(", ")}.`);
      d.rooms.push({ id: g(1), kind: g(2) as RoomKind, name: unquote(g(3)), x: num(4), y: num(5), w: num(6), h: num(7) });
    } else if (word === "door") d.doors.push({ id: g(1), room: g(2), side: g(3) as Side, to: g(4), offset: num(5), width: num(6) });
    else if (word === "window") d.windows.push({ id: g(1), room: g(2), side: g(3) as Side, offset: num(4), width: num(5) });
    else if (word === "item") {
      if (!(g(3) in CATALOGUE)) throw new PlannerError(`${at}: "${g(3)}" is not in the catalogue.`);
      d.items.push({ id: g(1), room: g(2), kind: g(3) as ItemKind, x: num(4), y: num(5), turn: num(6) as 0 | 90 });
    } else { d.next = { room: num(1), door: num(2), window: num(3), item: num(4) }; next = true; }
  });
  if (!(d.limit > 0)) throw new PlannerError("The design has no limit line.");
  for (const o of [...d.doors, ...d.windows, ...d.items]) {
    for (const ref of "to" in o && o.to !== OUTSIDE ? [o.room, o.to] : [o.room]) if (!d.rooms.some((r) => r.id === ref)) throw new PlannerError(`${o.id} belongs to ${ref}, which does not exist.`);
  }
  const top = (list: { id: string }[]) => Math.max(0, ...list.map((o) => Number(o.id.slice(1)))) + 1;
  const least = { room: top(d.rooms), door: top(d.doors), window: top(d.windows), item: top(d.items) };
  if (!next) d.next = least;
  else for (const k of ["room", "door", "window", "item"] as const) d.next[k] = Math.max(d.next[k], least[k]);
  return d;
}

export const SIDE_NAMES: Record<Side, string> = { N: "north", E: "east", S: "south", W: "west" };
export { SIDES };
