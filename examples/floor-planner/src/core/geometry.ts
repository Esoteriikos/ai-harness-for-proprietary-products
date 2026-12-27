import { CATALOGUE, OUTSIDE, type Design, type Door, type Item, type Room, type Side } from "./types.js";

export interface Rect { x: number; y: number; w: number; h: number }
/** A stretch of wall: `at` is the fixed coordinate, `from`..`to` runs along it. */
export interface Stretch { at: number; from: number; to: number }

export const overlaps = (a: Rect, b: Rect): boolean =>
  a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;

export const contains = (outer: Rect, inner: Rect): boolean =>
  inner.x >= outer.x && inner.y >= outer.y &&
  inner.x + inner.w <= outer.x + outer.w && inner.y + inner.h <= outer.y + outer.h;

export const opposite: Record<Side, Side> = { N: "S", S: "N", E: "W", W: "E" };

export function wall(r: Rect, side: Side): Stretch {
  switch (side) {
    case "N": return { at: r.y, from: r.x, to: r.x + r.w };
    case "S": return { at: r.y + r.h, from: r.x, to: r.x + r.w };
    case "W": return { at: r.x, from: r.y, to: r.y + r.h };
    case "E": return { at: r.x + r.w, from: r.y, to: r.y + r.h };
  }
}

/** The part of `a`'s wall on `side` that `b` also touches, or null. */
export function shared(a: Rect, side: Side, b: Rect): Stretch | null {
  const mine = wall(a, side), theirs = wall(b, opposite[side]);
  if (mine.at !== theirs.at) return null;
  const from = Math.max(mine.from, theirs.from), to = Math.min(mine.to, theirs.to);
  return to > from ? { at: mine.at, from, to } : null;
}

export const touchingSide = (a: Rect, b: Rect): Side | null =>
  (["N", "E", "S", "W"] as const).find((side) => shared(a, side, b)) ?? null;

/** The parts of a room's wall that no other room touches. */
export function outerParts(design: Design, room: Room, side: Side): Stretch[] {
  const whole = wall(room, side);
  let free: Stretch[] = [whole];
  for (const other of design.rooms) {
    if (other.id === room.id) continue;
    const s = shared(room, side, other);
    if (!s) continue;
    free = free.flatMap((f) => [
      { at: f.at, from: f.from, to: Math.min(f.to, s.from) },
      { at: f.at, from: Math.max(f.from, s.to), to: f.to },
    ].filter((p) => p.to > p.from));
  }
  return free;
}

export function opening(room: Room, o: { side: Side; offset: number; width: number }): Stretch {
  const w = wall(room, o.side);
  return { at: w.at, from: w.from + o.offset, to: w.from + o.offset + o.width };
}

export const within = (inner: Stretch, outer: Stretch): boolean =>
  inner.at === outer.at && inner.from >= outer.from && inner.to <= outer.to;

export function doorFits(design: Design, door: Door): boolean {
  const room = design.rooms.find((r) => r.id === door.room);
  if (!room) return false;
  const gap = opening(room, door);
  if (door.to === OUTSIDE) return outerParts(design, room, door.side).some((p) => within(gap, p));
  const other = design.rooms.find((r) => r.id === door.to);
  const s = other && shared(room, door.side, other);
  return !!s && within(gap, s);
}

export function itemRect(room: Rect, item: Item): Rect {
  const [w, d] = CATALOGUE[item.kind];
  return { x: room.x + item.x, y: room.y + item.y, w: item.turn ? d : w, h: item.turn ? w : d };
}

/** The floor that must stay clear on both sides of a door. */
export function doorClearance(room: Room, door: Door): Rect {
  const g = opening(room, door), depth = 60, len = g.to - g.from;
  return door.side === "N" || door.side === "S"
    ? { x: g.from, y: g.at - depth, w: len, h: depth * 2 }
    : { x: g.at - depth, y: g.from, w: depth * 2, h: len };
}

export const area = (r: Rect): number => Math.round(r.w * r.h / 100) / 100;
