import { area, outerParts, overlaps, shared, touchingSide, wall, type Rect } from "./geometry.js";
import { CATALOGUE, ITEM_KINDS, OUTSIDE, PlannerError, ROOM_KINDS, SIDES, type Design, type Door, type Item, type ItemKind, type Room, type RoomKind, type Side, type Window } from "./types.js";

const STEP = 10;
const LABEL: Record<RoomKind, string> = { bed: "Bedroom", living: "Living room", kitchen: "Kitchen", bath: "Bathroom", hall: "Hall", study: "Study", store: "Store room" };

export const newDesign = (name = "New design", limit = 100): Design =>
  ({ name, limit, rooms: [], doors: [], windows: [], items: [], next: { room: 1, door: 1, window: 1, item: 1 } });

function whole(name: string, v: number, min = -100000): number {
  if (typeof v !== "number" || !Number.isFinite(v) || v % STEP !== 0) throw new PlannerError(`${name} must be a multiple of ${STEP}. It is ${v}.`);
  if (v < min || v > 100000) throw new PlannerError(`${name} must be between ${min} and 100000. It is ${v}.`);
  return v;
}
function oneOf<T extends string>(name: string, v: string, all: readonly T[]): T {
  if (!all.includes(v as T)) throw new PlannerError(`${name} must be one of ${all.join(", ")}. It is "${v}".`);
  return v as T;
}
function find<T extends { id: string }>(list: T[], id: string, what: string): T {
  const hit = list.find((o) => o.id === id);
  if (!hit) throw new PlannerError(`There is no ${what} "${id}". ${list.length ? `There are ${list.map((o) => o.id).join(", ")}.` : `The design has no ${what}s.`}`);
  return hit;
}

/**
 * Edits one design. Each method either makes its whole change or throws a PlannerError and changes nothing.
 * A change may leave the design breaking a rule: `validate` says which.
 */
export class Planner {
  constructor(public design: Design) {}

  private edit<T>(work: (d: Design) => T): T {
    const next = structuredClone(this.design);
    const result = work(next);
    this.design = next;
    return result;
  }

  addRoom(a: { kind: string; x: number; y: number; width: number; height: number; name?: string }): Room {
    return this.edit((d) => {
      const kind = oneOf("kind", a.kind, ROOM_KINDS);
      const n = d.rooms.filter((r) => r.kind === kind).length;
      const room: Room = {
        id: `r${d.next.room++}`, kind, name: a.name ?? (n ? `${LABEL[kind]} ${n + 1}` : LABEL[kind]),
        x: whole("x", a.x), y: whole("y", a.y), w: whole("width", a.width, 80), h: whole("height", a.height, 80),
      };
      d.rooms.push(room);
      return room;
    });
  }

  changeRoom(a: { room: string; name?: string; kind?: string }): Room {
    return this.edit((d) => {
      const r = find(d.rooms, a.room, "room");
      if (a.name !== undefined) r.name = a.name;
      if (a.kind !== undefined) r.kind = oneOf("kind", a.kind, ROOM_KINDS);
      return r;
    });
  }

  /** Moves a room with its openings and everything in it. */
  moveRoom(a: { room: string; x: number; y: number }): Room {
    return this.edit((d) => Object.assign(find(d.rooms, a.room, "room"), { x: whole("x", a.x), y: whole("y", a.y) }));
  }

  /** Changes the size and keeps the north-west corner where it is. */
  resizeRoom(a: { room: string; width?: number; height?: number }): Room {
    return this.edit((d) => {
      const r = find(d.rooms, a.room, "room");
      r.w = whole("width", a.width ?? r.w, 80);
      r.h = whole("height", a.height ?? r.h, 80);
      return r;
    });
  }

  /** Moves one wall outwards, or inwards when `by` is negative. Rooms on the other side of it follow unless `alone`. */
  moveWall(a: { room: string; side: string; by: number; alone?: boolean }): Room[] {
    return this.edit((d) => {
      const r = find(d.rooms, a.room, "room"), side = oneOf("side", a.side, SIDES), by = whole("by", a.by);
      const others = a.alone ? [] : d.rooms.filter((o) => o.id !== r.id && shared(r, side, o));
      this.shift(d, r, side, by);
      for (const o of others) this.shift(d, o, ({ N: "S", S: "N", E: "W", W: "E" } as const)[side], -by);
      return [r, ...others];
    });
  }

  /** Moves one side of a room by `by` outwards. Openings and items stay where they are in the home. */
  private shift(d: Design, r: Room, side: Side, by: number): void {
    const size = side === "N" || side === "S" ? "h" : "w";
    if (r[size] + by < 80) throw new PlannerError(`That leaves ${r.name} (${r.id}) ${r[size] + by} across. A room needs at least 80.`);
    r[size] += by;
    if (side === "E" || side === "S") return;
    const axis = side === "W" ? "x" : "y";
    r[axis] -= by;
    for (const i of d.items) if (i.room === r.id) i[axis] += by;
    for (const o of [...d.doors, ...d.windows]) if (o.room === r.id && (side === "W") === (o.side === "N" || o.side === "S")) o.offset += by;
  }

  /** Removes a room with its doors, windows and items. */
  removeRoom(a: { room: string }): string[] {
    return this.edit((d) => {
      const r = find(d.rooms, a.room, "room");
      const gone = [...d.doors.filter((o) => o.room === r.id || o.to === r.id), ...d.windows.filter((o) => o.room === r.id), ...d.items.filter((o) => o.room === r.id)].map((o) => o.id);
      d.rooms = d.rooms.filter((o) => o.id !== r.id);
      for (const k of ["doors", "windows", "items"] as const) (d[k] as { id: string }[]) = d[k].filter((o) => !gone.includes(o.id));
      return [r.id, ...gone];
    });
  }

  addDoor(a: { room: string; to: string; side?: string; offset?: number; width?: number }): Door {
    return this.edit((d) => {
      const r = find(d.rooms, a.room, "room"), width = whole("width", a.width ?? 70, 40);
      let side: Side, stretch: { from: number; to: number };
      if (a.to === OUTSIDE) {
        if (!a.side) throw new PlannerError(`A door to the outside needs a side: ${SIDES.join(", ")}.`);
        side = oneOf("side", a.side, SIDES);
        const parts = outerParts(d, r, side).sort((p, q) => (q.to - q.from) - (p.to - p.from));
        if (!parts[0]) throw new PlannerError(`The ${side} wall of ${r.name} (${r.id}) has no outside part.`);
        stretch = parts[0];
      } else {
        const other = find(d.rooms, a.to, "room");
        const found = a.side ? oneOf("side", a.side, SIDES) : touchingSide(r, other);
        const s = found && shared(r, found, other);
        if (!s) throw new PlannerError(`${r.name} (${r.id}) and ${other.name} (${other.id}) do not share a wall${a.side ? ` on side ${a.side}` : ""}.`);
        side = found;
        stretch = s;
      }
      const start = wall(r, side).from;
      const offset = a.offset === undefined ? Math.round((stretch.from + (stretch.to - stretch.from - width) / 2 - start) / STEP) * STEP : whole("offset", a.offset);
      const door: Door = { id: `d${d.next.door++}`, room: r.id, to: a.to, side, offset, width };
      d.doors.push(door);
      return door;
    });
  }

  changeDoor(a: { door: string; offset?: number; width?: number }): Door {
    return this.edit((d) => this.reopen(find(d.doors, a.door, "door"), a));
  }

  removeDoor(a: { door: string }): string {
    return this.edit((d) => { const o = find(d.doors, a.door, "door"); d.doors = d.doors.filter((x) => x !== o); return o.id; });
  }

  addWindow(a: { room: string; side: string; offset?: number; width?: number }): Window {
    return this.edit((d) => {
      const r = find(d.rooms, a.room, "room"), side = oneOf("side", a.side, SIDES), width = whole("width", a.width ?? 120, 40);
      const parts = outerParts(d, r, side).sort((p, q) => (q.to - q.from) - (p.to - p.from));
      if (!parts[0]) throw new PlannerError(`The ${side} wall of ${r.name} (${r.id}) has no outside part.`);
      const offset = a.offset === undefined ? Math.round((parts[0].from + (parts[0].to - parts[0].from - width) / 2 - wall(r, side).from) / STEP) * STEP : whole("offset", a.offset);
      const win: Window = { id: `w${d.next.window++}`, room: r.id, side, offset, width };
      d.windows.push(win);
      return win;
    });
  }

  changeWindow(a: { window: string; offset?: number; width?: number }): Window {
    return this.edit((d) => this.reopen(find(d.windows, a.window, "window"), a));
  }

  removeWindow(a: { window: string }): string {
    return this.edit((d) => { const o = find(d.windows, a.window, "window"); d.windows = d.windows.filter((x) => x !== o); return o.id; });
  }

  private reopen<T extends Door | Window>(o: T, a: { offset?: number; width?: number }): T {
    if (a.offset !== undefined) o.offset = whole("offset", a.offset);
    if (a.width !== undefined) o.width = whole("width", a.width, 40);
    return o;
  }

  addFurniture(a: { room: string; kind: string; x: number; y: number; turn?: number }): Item {
    return this.edit((d) => {
      const item: Item = { id: `i${d.next.item++}`, kind: oneOf<ItemKind>("kind", a.kind, ITEM_KINDS), room: find(d.rooms, a.room, "room").id, x: whole("x", a.x), y: whole("y", a.y), turn: turned(a.turn ?? 0) };
      d.items.push(item);
      return item;
    });
  }

  moveFurniture(a: { item: string; x?: number; y?: number; room?: string; turn?: number }): Item {
    return this.edit((d) => {
      const i = find(d.items, a.item, "item");
      if (a.room !== undefined) i.room = find(d.rooms, a.room, "room").id;
      if (a.x !== undefined) i.x = whole("x", a.x);
      if (a.y !== undefined) i.y = whole("y", a.y);
      if (a.turn !== undefined) i.turn = turned(a.turn);
      return i;
    });
  }

  removeFurniture(a: { item: string }): string {
    return this.edit((d) => { const o = find(d.items, a.item, "item"); d.items = d.items.filter((x) => x !== o); return o.id; });
  }

  /** Adds a room that touches another one, lined up with its start, centre or end. */
  placeNextTo(a: { next_to: string; side: string; kind: string; width: number; height: number; line_up?: string; name?: string }): Room {
    const r = find(this.design.rooms, a.next_to, "room"), side = oneOf("side", a.side, SIDES), line = oneOf("line_up", a.line_up ?? "start", ["start", "centre", "end"] as const);
    const along = (from: number, mine: number, size: number) => line === "start" ? from : line === "end" ? from + mine - size : from + Math.round((mine - size) / 2 / STEP) * STEP;
    const x = side === "E" ? r.x + r.w : side === "W" ? r.x - a.width : along(r.x, r.w, a.width);
    const y = side === "S" ? r.y + r.h : side === "N" ? r.y - a.height : along(r.y, r.h, a.height);
    return this.addRoom({ ...a, x, y });
  }

  /** Moves a room so that one of its sides lines up with the same side of another room. */
  align(a: { room: string; with: string; side: string }): Room {
    const r = find(this.design.rooms, a.room, "room"), o = find(this.design.rooms, a.with, "room"), side = oneOf("side", a.side, SIDES);
    return this.moveRoom({
      room: r.id,
      x: side === "W" ? o.x : side === "E" ? o.x + o.w - r.w : r.x,
      y: side === "N" ? o.y : side === "S" ? o.y + o.h - r.h : r.y,
    });
  }

  /** Places where a room of this size touches the home without overlapping, longest shared wall first. */
  findFreeSpace(a: { width: number; height: number; next_to?: string }): { x: number; y: number; touches: string[]; shared_wall: number }[] {
    const w = whole("width", a.width, 80), h = whole("height", a.height, 80), rooms = this.design.rooms;
    if (!rooms.length) return [{ x: 0, y: 0, touches: [], shared_wall: 0 }];
    const near = a.next_to ? [find(rooms, a.next_to, "room")] : rooms;
    const spots = new Map<string, Rect>();
    for (const r of near) {
      const xs = [r.x, r.x + r.w - w, r.x + r.w, r.x - w], ys = [r.y, r.y + r.h - h, r.y + r.h, r.y - h];
      for (const x of xs) for (const y of ys) spots.set(`${x},${y}`, { x, y, w, h });
    }
    return [...spots.values()].filter((s) => !rooms.some((r) => overlaps(s, r))).map((s) => {
      const hits = rooms.flatMap((r) => { const side = touchingSide(s, r), t = side && shared(s, side, r); return t ? [{ id: r.id, len: t.to - t.from }] : []; });
      return { x: s.x, y: s.y, touches: hits.map((t) => t.id), shared_wall: hits.reduce((n, t) => n + t.len, 0) };
    }).filter((s) => s.touches.length && (!a.next_to || s.touches.includes(a.next_to))).sort((p, q) => q.shared_wall - p.shared_wall || p.y - q.y || p.x - q.x).slice(0, 8);
  }
}

function turned(v: number): 0 | 90 {
  if (v !== 0 && v !== 90) throw new PlannerError(`turn must be 0 or 90. It is ${v}.`);
  return v;
}

/** The design as plain data, the way the planner shows it to other programs. */
export function describe(d: Design) {
  return {
    name: d.name, limit_m2: d.limit,
    rooms: d.rooms.map((r) => ({ id: r.id, kind: r.kind, name: r.name, x: r.x, y: r.y, width: r.w, height: r.h, area_m2: area(r) })),
    doors: d.doors.map((o) => ({ ...o })),
    windows: d.windows.map((o) => ({ ...o })),
    furniture: d.items.map((i) => ({ ...i, size: [...CATALOGUE[i.kind]] })),
  };
}
