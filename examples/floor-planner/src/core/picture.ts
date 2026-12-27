import { deflateSync } from "node:zlib";
import { area, itemRect, opening } from "./geometry.js";
import { totalArea } from "./rules.js";
import { type Design, type RoomKind } from "./types.js";

// A 5x7 letter shape per character from space to Z, one number per column. Drawing letters here keeps the
// picture the same on every machine, with no fonts to install.
const FONT = "0000000000,00005f0000,0007000700,147f147f14,242a7f2a12,2313086462,3649552250,0005030000,001c224100,0041221c00,14083e0814,08083e0808,0050300000,0808080808,0060600000,2010080402,3e5149453e,00427f4000,4261514946,2141454b31,1814127f10,2745454539,3c4a494930,0171090503,3649494936,064949291e,0036360000,0056360000,0814224100,1414141414,0041221408,0201510906,324979413e,7e1111117e,7f49494936,3e41414122,7f4141221c,7f49494941,7f09090901,3e4149497a,7f0808087f,00417f4100,2040413f01,7f08142241,7f40404040,7f020c027f,7f0408107f,3e4141413e,7f09090906,3e4151215e,7f09192946,4649494931,01017f0101,3f4040403f,1f2040201f,3f4038403f,6314081463,0708700807,6151494543"
  .split(",").map((c) => c.match(/../g)!.map((h) => parseInt(h, 16)));

type Ink = readonly [number, number, number];
const FILL: Record<RoomKind, Ink> = { bed: [222, 232, 250], living: [253, 240, 213], kitchen: [252, 224, 214], bath: [212, 240, 240], hall: [238, 238, 238], study: [232, 224, 246], store: [226, 236, 218] };
const WALL: Ink = [40, 40, 48], TEXT: Ink = [30, 30, 36], DOOR: Ink = [176, 92, 20], GLASS: Ink = [30, 110, 220], ITEM: Ink = [150, 150, 158], WHITE: Ink = [255, 255, 255];

class Canvas {
  readonly data: Uint8Array;
  constructor(readonly w: number, readonly h: number) { this.data = new Uint8Array(w * h * 3).fill(255); }
  fill(x0: number, y0: number, x1: number, y1: number, c: Ink): void {
    for (let y = Math.max(0, Math.round(y0)); y < Math.min(this.h, Math.round(y1)); y++)
      for (let x = Math.max(0, Math.round(x0)); x < Math.min(this.w, Math.round(x1)); x++) this.data.set(c, (y * this.w + x) * 3);
  }
  box(x0: number, y0: number, x1: number, y1: number, c: Ink, t: number): void {
    this.fill(x0 - t, y0 - t, x1 + t, y0 + t, c); this.fill(x0 - t, y1 - t, x1 + t, y1 + t, c);
    this.fill(x0 - t, y0 - t, x0 + t, y1 + t, c); this.fill(x1 - t, y0 - t, x1 + t, y1 + t, c);
  }
  text(s: string, x: number, y: number, size: number, c: Ink = TEXT): void {
    [...s.toUpperCase()].forEach((ch, i) => (FONT[ch.charCodeAt(0) - 32] ?? FONT[31]!).forEach((bits, col) => {
      for (let row = 0; row < 7; row++) if (bits >> row & 1) {
        const px = Math.round(x) + (i * 6 + col) * size, py = Math.round(y) + row * size;
        this.fill(px, py, px + size, py + size, c);
      }
    }));
  }
  png(): Buffer {
    const rows = Buffer.alloc(this.h * (this.w * 3 + 1));
    for (let y = 0; y < this.h; y++) rows.set(this.data.subarray(y * this.w * 3, (y + 1) * this.w * 3), y * (this.w * 3 + 1) + 1);
    const head = Buffer.alloc(13);
    head.writeUInt32BE(this.w, 0); head.writeUInt32BE(this.h, 4); head.set([8, 2, 0, 0, 0], 8);
    return Buffer.concat([Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]), chunk("IHDR", head), chunk("IDAT", deflateSync(rows)), chunk("IEND", Buffer.alloc(0))]);
  }
}

function chunk(type: string, body: Buffer): Buffer {
  const out = Buffer.alloc(body.length + 12);
  out.writeUInt32BE(body.length, 0); out.write(type, 4, "latin1"); out.set(body, 8);
  let crc = 0xffffffff;
  for (const b of out.subarray(4, body.length + 8)) { crc ^= b; for (let k = 0; k < 8; k++) crc = crc >>> 1 ^ (crc & 1 ? 0xedb88320 : 0); }
  out.writeUInt32BE((crc ^ 0xffffffff) >>> 0, body.length + 8);
  return out;
}

/** The design as a PNG, with every object labelled by its id. North is up. */
export function draw(d: Design, longest = 900): Buffer {
  const rects = [...d.rooms, ...d.items.map((i) => itemRect(d.rooms.find((r) => r.id === i.room)!, i))];
  const x0 = Math.min(0, ...rects.map((r) => r.x)), y0 = Math.min(0, ...rects.map((r) => r.y));
  const x1 = Math.max(400, ...rects.map((r) => r.x + r.w)), y1 = Math.max(300, ...rects.map((r) => r.y + r.h));
  const k = longest / Math.max(x1 - x0, y1 - y0), pad = 40, foot = 26;
  const X = (x: number) => pad + (x - x0) * k, Y = (y: number) => pad + (y - y0) * k;
  const c = new Canvas(Math.round((x1 - x0) * k) + pad * 2, Math.round((y1 - y0) * k) + pad * 2 + foot);
  c.text("N", c.w / 2 - 5, 12, 2);
  for (const r of d.rooms) c.fill(X(r.x), Y(r.y), X(r.x + r.w), Y(r.y + r.h), FILL[r.kind]);
  for (const i of d.items) {
    const r = itemRect(d.rooms.find((o) => o.id === i.room)!, i);
    c.box(X(r.x), Y(r.y), X(r.x + r.w), Y(r.y + r.h), ITEM, 1);
    c.text(i.id, X(r.x) + 4, Y(r.y) + 4, 1);
    c.text(i.kind.replace("_", " "), X(r.x) + 4, Y(r.y) + 14, 1);
  }
  for (const r of d.rooms) c.box(X(r.x), Y(r.y), X(r.x + r.w), Y(r.y + r.h), WALL, 3);
  for (const [list, ink] of [[d.doors, DOOR], [d.windows, GLASS]] as const) for (const o of list) {
    const r = d.rooms.find((q) => q.id === o.room)!, g = opening(r, o), flat = o.side === "N" || o.side === "S";
    const [ax, ay, bx, by] = flat ? [X(g.from), Y(g.at), X(g.to), Y(g.at)] : [X(g.at), Y(g.from), X(g.at), Y(g.to)];
    if (flat) { c.fill(ax, ay - 4, bx, by + 4, WHITE); c.fill(ax, ay - 2, bx, by + 2, ink); }
    else { c.fill(ax - 4, ay, bx + 4, by, WHITE); c.fill(ax - 2, ay, bx + 2, by, ink); }
    const inward = { N: [0, 8], S: [0, -16], W: [8, 0], E: [-20, 0] }[o.side] as [number, number];
    c.text(o.id, (ax + bx) / 2 - 6 + inward[0], (ay + by) / 2 - 3 + inward[1], 1, ink);
  }
  for (const r of d.rooms) {
    const lines = [`${r.id} ${r.name}`, `${r.w}X${r.h} CM`, `${area(r)} M2`];
    const size = Math.max(...lines.map((s) => s.length)) * 12 < r.w * k - 16 && r.h * k > 90 ? 2 : 1;
    const wide = Math.max(...lines.map((s) => s.length)) * 6 * size, tall = 27 * size, mid = X(r.x + r.w / 2), items = d.items.filter((i) => i.room === r.id).map((i) => itemRect(r, i));
    // The first height at which the label covers no furniture, or the middle when there is none.
    const tops = [0.5, 0.35, 0.65, 0.2, 0.8, 0.1, 0.9].map((f) => Math.min(Math.max(Y(r.y + r.h * f) - tall / 2, Y(r.y) + 12), Y(r.y + r.h) - tall - 8));
    const top = tops.find((y) => !items.some((i) => X(i.x) < mid + wide / 2 && X(i.x + i.w) > mid - wide / 2 && Y(i.y) < y + tall && Y(i.y + i.h) > y)) ?? tops[0]!;
    lines.forEach((s, n) => c.text(s, mid - s.length * 3 * size, top + n * 9 * size, size));
  }
  c.text(`${d.name}   ${totalArea(d)} OF ${d.limit} M2`, pad, c.h - foot, 2);
  return c.png();
}
