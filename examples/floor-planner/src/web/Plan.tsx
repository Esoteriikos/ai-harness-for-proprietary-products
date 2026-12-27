import { useMemo, useRef, useState, type PointerEvent } from "react";
import { area, itemRect, opening, touchingSide, type Rect } from "../core/geometry";
import type { Planner } from "../core/planner";
import { OUTSIDE, SIDES, type Design, type ItemKind, type RoomKind, type Side } from "../core/types";

export type Tool = { type: "select" } | { type: "room"; kind: RoomKind } | { type: "door" } | { type: "window" } | { type: "item"; kind: ItemKind };
type Drag = { type: "draw"; x: number; y: number; x2: number; y2: number } | { type: "move"; id: string; x: number; y: number; dx: number; dy: number } | { type: "wall"; id: string; side: Side; x: number; y: number; by: number };

const snap = (v: number) => Math.round(v / 10) * 10;
const box = (d: { x: number; y: number; x2: number; y2: number }): Rect => ({ x: Math.min(d.x, d.x2), y: Math.min(d.y, d.y2), w: Math.abs(d.x2 - d.x), h: Math.abs(d.y2 - d.y) });

export function Plan({ design, selected, bad, tool, act, select, done }: {
  design: Design; selected: string | null; bad: Set<string>; tool: Tool;
  act: (work: (p: Planner) => unknown) => void; select: (id: string | null) => void; done: () => void;
}) {
  const svg = useRef<SVGSVGElement>(null);
  const [drag, setDrag] = useState<Drag | null>(null);
  const view = useMemo(() => {
    const r = design.rooms;
    const x0 = Math.min(0, ...r.map((o) => o.x)) - 100, y0 = Math.min(0, ...r.map((o) => o.y)) - 100;
    const x1 = Math.max(1000, ...r.map((o) => o.x + o.w)) + 100, y1 = Math.max(700, ...r.map((o) => o.y + o.h)) + 100;
    return { x: x0, y: y0, w: x1 - x0, h: y1 - y0 };
  }, [design]);

  const at = (e: PointerEvent) => {
    const p = new DOMPoint(e.clientX, e.clientY).matrixTransform(svg.current!.getScreenCTM()!.inverse());
    return { x: p.x, y: p.y };
  };
  const roomAt = (p: { x: number; y: number }) => design.rooms.findLast((r) => p.x >= r.x && p.x <= r.x + r.w && p.y >= r.y && p.y <= r.y + r.h);

  function down(e: PointerEvent, hit?: { id: string } | { wall: Side; id: string }) {
    if (e.button !== 0) return;
    e.stopPropagation();
    const p = at(e);
    if (tool.type === "room") setDrag({ type: "draw", x: snap(p.x), y: snap(p.y), x2: snap(p.x), y2: snap(p.y) });
    else if (tool.type === "item") {
      const room = roomAt(p);
      if (room) { act((s) => s.addFurniture({ room: room.id, kind: tool.kind, x: snap(p.x - room.x), y: snap(p.y - room.y) })); done(); }
    } else if (tool.type === "door" || tool.type === "window") {
      const room = roomAt(p) ?? design.rooms.find((r) => p.x > r.x - 20 && p.x < r.x + r.w + 20 && p.y > r.y - 20 && p.y < r.y + r.h + 20);
      if (!room) return;
      const gaps = { N: p.y - room.y, S: room.y + room.h - p.y, W: p.x - room.x, E: room.x + room.w - p.x };
      const side = [...SIDES].sort((a, b) => Math.abs(gaps[a]) - Math.abs(gaps[b]))[0]!, flat = side === "N" || side === "S";
      const along = flat ? p.x - room.x : p.y - room.y, spot = flat ? p.x : p.y;
      act((s) => {
        if (tool.type === "window") return s.addWindow({ room: room.id, side, offset: snap(along - 60), width: 120 });
        const next = design.rooms.find((r) => r.id !== room.id && touchingSide(room, r) === side && spot >= (flat ? r.x : r.y) && spot <= (flat ? r.x + r.w : r.y + r.h));
        const width = next ? 80 : 90;
        return s.addDoor({ room: room.id, to: next?.id ?? OUTSIDE, side, offset: snap(along - width / 2), width });
      });
      done();
    } else if (hit && "wall" in hit) setDrag({ type: "wall", id: hit.id, side: hit.wall, ...p, by: 0 });
    else if (hit) { select(hit.id); if (hit.id[0] === "r" || hit.id[0] === "i") setDrag({ type: "move", id: hit.id, ...p, dx: 0, dy: 0 }); }
    else select(null);
    svg.current!.setPointerCapture(e.pointerId);
  }
  function move(e: PointerEvent) {
    if (!drag) return;
    const p = at(e);
    if (drag.type === "draw") setDrag({ ...drag, x2: snap(p.x), y2: snap(p.y) });
    else if (drag.type === "move") setDrag({ ...drag, dx: snap(p.x - drag.x), dy: snap(p.y - drag.y) });
    else setDrag({ ...drag, by: snap({ N: drag.y - p.y, S: p.y - drag.y, W: drag.x - p.x, E: p.x - drag.x }[drag.side]) });
  }
  function up() {
    if (!drag) return;
    setDrag(null);
    if (drag.type === "draw") {
      const r = box(drag);
      if (tool.type === "room" && r.w && r.h) { act((s) => s.addRoom({ kind: tool.kind, x: r.x, y: r.y, width: r.w, height: r.h })); done(); }
    } else if (drag.type === "wall") { if (drag.by) act((s) => s.moveWall({ room: drag.id, side: drag.side, by: drag.by })); }
    else if (drag.dx || drag.dy) {
      const o = [...design.rooms, ...design.items].find((q) => q.id === drag.id)!, to = { x: o.x + drag.dx, y: o.y + drag.dy };
      act((s) => drag.id[0] === "r" ? s.moveRoom({ room: drag.id, ...to }) : s.moveFurniture({ item: drag.id, ...to }));
    }
  }

  const shift = (id: string) => drag?.type === "move" && drag.id === id ? `translate(${drag.dx} ${drag.dy})` : undefined;
  const chosen = design.rooms.find((r) => r.id === selected);
  const mark = (id: string) => `${id === selected ? " selected" : ""}${bad.has(id) ? " bad" : ""}`;
  const FILL: Record<RoomKind, string> = { bed: "#dee8fa", living: "#fdf0d5", kitchen: "#fce0d6", bath: "#d4f0f0", hall: "#eeeeee", study: "#e8e0f6", store: "#e2ecda" };
  return (
    <svg ref={svg} className={`plan tool-${tool.type}`} viewBox={`${view.x} ${view.y} ${view.w} ${view.h}`} role="group" aria-label={`Plan of ${design.name}. The table of rooms lists the same objects.`} onPointerDown={(e) => down(e)} onPointerMove={move} onPointerUp={up} onPointerCancel={() => setDrag(null)} fontFamily="system-ui, sans-serif">
      <defs><pattern id="grid" width="100" height="100" patternUnits="userSpaceOnUse"><path d="M100 0H0V100" fill="none" stroke="#d9d9de" strokeWidth="1" /></pattern></defs>
      <rect className="grid" x={view.x} y={view.y} width={view.w} height={view.h} fill="url(#grid)" />
      {design.rooms.map((r) => (
        <g key={r.id} transform={shift(r.id)} className={`room${mark(r.id)}`} onPointerDown={(e) => down(e, { id: r.id })}>
          <rect x={r.x} y={r.y} width={r.w} height={r.h} fill={FILL[r.kind]} stroke="#28282e" strokeWidth={8} />
          {design.items.filter((i) => i.room === r.id).map((i) => {
            const q = itemRect(r, i);
            return <g key={i.id} transform={shift(i.id)} className={`item${mark(i.id)}`} onPointerDown={(e) => down(e, { id: i.id })}>
              <rect x={q.x} y={q.y} width={q.w} height={q.h} fill="#fff" fillOpacity={0.7} stroke="#85858e" strokeWidth={2} />
              <text x={q.x + 5} y={q.y + 16} fontSize={12} fill="#55555e">{i.kind.replace("_", " ")}</text>
            </g>;
          })}
          <text x={r.x + r.w / 2} y={r.y + r.h / 2} textAnchor="middle" fontSize={20} fill="#1e1e24" stroke="#fff" strokeWidth={4} paintOrder="stroke">{r.name}<tspan x={r.x + r.w / 2} dy={20} fontSize={15}>{area(r)} m²</tspan></text>
        </g>
      ))}
      {[...design.doors.map((o) => ({ o, ink: "#b05c14" })), ...design.windows.map((o) => ({ o, ink: "#1e6edc" }))].map(({ o, ink }) => {
        const r = design.rooms.find((q) => q.id === o.room)!, g = opening(r, o), flat = o.side === "N" || o.side === "S";
        const line = flat ? { x1: g.from, x2: g.to, y1: g.at, y2: g.at } : { x1: g.at, x2: g.at, y1: g.from, y2: g.to };
        return <g key={o.id} transform={shift(r.id)} className={`opening${mark(o.id)}`} onPointerDown={(e) => down(e, { id: o.id })}>
          <line {...line} stroke="transparent" strokeWidth={30} /><line {...line} stroke="#fff" strokeWidth={10} /><line {...line} className="ink" stroke={ink} strokeWidth={5} />
        </g>;
      })}
      {chosen && tool.type === "select" && !drag && SIDES.map((s) => (
        <circle key={s} className="handle" r={9} cx={s === "W" ? chosen.x : s === "E" ? chosen.x + chosen.w : chosen.x + chosen.w / 2} cy={s === "N" ? chosen.y : s === "S" ? chosen.y + chosen.h : chosen.y + chosen.h / 2} onPointerDown={(e) => down(e, { id: chosen.id, wall: s })} />
      ))}
      {drag?.type === "draw" && (() => { const b = box(drag); return <g><rect x={b.x} y={b.y} width={b.w} height={b.h} fill="#1e6edc22" stroke="#1e6edc" strokeWidth={3} /><text x={b.x + 8} y={b.y + 24} fontSize={18}>{b.w} × {b.h} cm, {area(b)} m²</text></g>; })()}
      {drag?.type === "wall" && chosen && <text x={chosen.x + 10} y={chosen.y - 14} fontSize={18}>{drag.side} wall {drag.by >= 0 ? "out" : "in"} {Math.abs(drag.by)} cm</text>}
    </svg>
  );
}
