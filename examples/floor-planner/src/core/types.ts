export const ROOM_KINDS = ["bed", "living", "kitchen", "bath", "hall", "study", "store"] as const;
export type RoomKind = (typeof ROOM_KINDS)[number];

export const SIDES = ["N", "E", "S", "W"] as const;
export type Side = (typeof SIDES)[number];

/** The other side of a door that leads out of the home. */
export const OUTSIDE = "out";

export interface Room { id: string; kind: RoomKind; name: string; x: number; y: number; w: number; h: number }
export interface Door { id: string; room: string; to: string; side: Side; offset: number; width: number }
export interface Window { id: string; room: string; side: Side; offset: number; width: number }
export interface Item { id: string; kind: ItemKind; room: string; x: number; y: number; turn: 0 | 90 }

export interface Design {
  name: string;
  limit: number;
  rooms: Room[];
  doors: Door[];
  windows: Window[];
  items: Item[];
  next: { room: number; door: number; window: number; item: number };
}

/** Width and depth of each piece before it is turned. */
export const CATALOGUE = {
  double_bed: [160, 200], single_bed: [90, 200], wardrobe: [120, 60], sofa: [200, 90], table: [140, 80],
  desk: [120, 60], toilet: [40, 70], shower: [90, 90], bathtub: [170, 70], basin: [60, 50],
  stove: [60, 60], fridge: [60, 70], counter: [120, 60], washer: [60, 60],
} as const satisfies Record<string, readonly [number, number]>;
export type ItemKind = keyof typeof CATALOGUE;
export const ITEM_KINDS = Object.keys(CATALOGUE) as ItemKind[];

export interface Problem { rule: string; objects: string[]; message: string }

/** An input the planner refuses. The design is unchanged when this is thrown. */
export class PlannerError extends Error {}
