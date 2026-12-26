import { area, contains, doorClearance, doorFits, itemRect, opening, outerParts, overlaps, within } from "./geometry.js";
import { OUTSIDE, type Design, type Problem, type RoomKind } from "./types.js";

export const MIN_AREA: Record<RoomKind, number> = { bed: 9, living: 14, kitchen: 6, bath: 4, hall: 2, study: 6, store: 1 };
export const MIN_SIDE: Record<RoomKind, number> = { bed: 250, living: 300, kitchen: 180, bath: 150, hall: 100, study: 200, store: 80 };
export const MIN_DOOR = 80;
export const MIN_ENTRANCE = 90;

export const totalArea = (d: Design): number =>
  Math.round(d.rooms.reduce((sum, r) => sum + r.w * r.h, 0) / 100) / 100;

/** Every rule the design breaks, in a fixed order. An empty list means the design is valid. */
export function validate(d: Design): Problem[] {
  const out: Problem[] = [];
  const add = (rule: string, objects: string[], message: string) => out.push({ rule, objects, message });
  const room = new Map(d.rooms.map((r) => [r.id, r]));

  d.rooms.forEach((a, i) => d.rooms.slice(i + 1).forEach((b) => {
    if (overlaps(a, b)) add("ROOMS_OVERLAP", [a.id, b.id], `${a.name} (${a.id}) and ${b.name} (${b.id}) overlap.`);
  }));

  for (const r of d.rooms) {
    if (area(r) < MIN_AREA[r.kind]) add("ROOM_TOO_SMALL", [r.id], `${r.name} (${r.id}) is ${area(r)} m². A ${r.kind} needs at least ${MIN_AREA[r.kind]} m².`);
    if (Math.min(r.w, r.h) < MIN_SIDE[r.kind]) add("ROOM_TOO_NARROW", [r.id], `${r.name} (${r.id}) is ${Math.min(r.w, r.h)} cm across. A ${r.kind} needs at least ${MIN_SIDE[r.kind]} cm.`);
    if (r.kind === "bed" && !d.windows.some((w) => w.room === r.id)) add("BED_WITHOUT_WINDOW", [r.id], `${r.name} (${r.id}) has no window.`);
  }

  if (totalArea(d) > d.limit) add("OVER_LIMIT", [], `The rooms cover ${totalArea(d)} m². The limit is ${d.limit} m².`);

  for (const door of d.doors) {
    if (!doorFits(d, door)) add("DOOR_OFF_WALL", [door.id], `Door ${door.id} is not on a wall between ${door.room} and ${door.to === OUTSIDE ? "the outside" : door.to}.`);
    const min = door.to === OUTSIDE ? MIN_ENTRANCE : MIN_DOOR;
    if (door.width < min) add("DOOR_TOO_NARROW", [door.id], `Door ${door.id} is ${door.width} cm wide. It needs at least ${min} cm.`);
  }

  for (const w of d.windows) {
    const r = room.get(w.room)!;
    if (!outerParts(d, r, w.side).some((p) => within(opening(r, w), p))) add("WINDOW_OFF_WALL", [w.id], `Window ${w.id} is not on an outside wall of ${r.name} (${r.id}).`);
  }

  const gaps = [...d.doors, ...d.windows].map((o) => {
    const g = opening(room.get(o.room)!, o);
    return { id: o.id, axis: o.side === "N" || o.side === "S" ? "h" : "v", ...g };
  });
  gaps.forEach((a, i) => gaps.slice(i + 1).forEach((b) => {
    if (a.axis === b.axis && a.at === b.at && a.from < b.to && b.from < a.to) add("OPENINGS_CLASH", [a.id, b.id], `${a.id} and ${b.id} are in the same piece of wall.`);
  }));

  if (d.rooms.length) {
    const entrances = d.doors.filter((x) => x.to === OUTSIDE);
    if (!entrances.length) add("NO_ENTRANCE", [], "No door leads outside.");
    else {
      const seen = new Set(entrances.map((x) => x.room));
      for (let grew = true; grew;) {
        grew = false;
        for (const x of d.doors) {
          if (x.to === OUTSIDE || seen.has(x.room) === seen.has(x.to)) continue;
          seen.add(x.room).add(x.to);
          grew = true;
        }
      }
      for (const r of d.rooms) if (!seen.has(r.id)) add("UNREACHABLE", [r.id], `${r.name} (${r.id}) cannot be reached from the entrance.`);
    }
  }

  const placed = d.items.map((i) => ({ i, r: room.get(i.room)!, rect: itemRect(room.get(i.room)!, i) }));
  for (const { i, r, rect } of placed) {
    if (!contains(r, rect)) add("ITEM_OUTSIDE_ROOM", [i.id], `${i.kind} ${i.id} does not fit inside ${r.name} (${r.id}).`);
    for (const door of d.doors) {
      if ((door.room === r.id || door.to === r.id) && overlaps(rect, doorClearance(room.get(door.room)!, door))) add("ITEM_BLOCKS_DOOR", [i.id, door.id], `${i.kind} ${i.id} blocks door ${door.id}.`);
    }
  }
  placed.forEach((a, n) => placed.slice(n + 1).forEach((b) => {
    if (overlaps(a.rect, b.rect)) add("ITEMS_OVERLAP", [a.i.id, b.i.id], `${a.i.kind} ${a.i.id} and ${b.i.kind} ${b.i.id} overlap.`);
  }));
  return out;
}
