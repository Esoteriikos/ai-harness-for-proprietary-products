import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import demo from "../../designs/demo.nook?raw";
import { read, write } from "../core/format";
import { area } from "../core/geometry";
import { newDesign, Planner } from "../core/planner";
import { totalArea, validate } from "../core/rules";
import { ITEM_KINDS, OUTSIDE, PlannerError, ROOM_KINDS, SIDES, type Design, type RoomKind } from "../core/types";
import { Plan, type Tool } from "./Plan";

const KEY = "nook-design";
interface History { past: Design[]; now: Design; future: Design[] }

function start(): Design {
  try { const saved = localStorage.getItem(KEY); if (saved) return read(saved); } catch { /* an unreadable saved design falls back to the demo */ }
  return read(demo);
}

export function App() {
  const [history, setHistory] = useState<History>(() => ({ past: [], now: start(), future: [] }));
  const [selected, setSelected] = useState<string | null>(null);
  const [tool, setTool] = useState<Tool>({ type: "select" });
  const [note, setNote] = useState("");
  const picker = useRef<HTMLInputElement>(null);
  const design = history.now;
  const problems = useMemo(() => validate(design), [design]);
  const bad = useMemo(() => new Set(problems.flatMap((p) => p.objects)), [problems]);

  useEffect(() => { localStorage.setItem(KEY, write(design)); }, [design]);

  const put = useCallback((next: Design) => setHistory((h) => ({ past: [...h.past.slice(-199), h.now], now: next, future: [] })), []);
  /** Runs one SDK action. A refusal is shown and changes nothing. */
  const act = useCallback((work: (p: Planner) => { id: string } | unknown): void => {
    const p = new Planner(design);
    try {
      const made = work(p);
      put(p.design);
      setNote("");
      if (made && typeof made === "object" && "id" in made) setSelected(String(made.id));
    } catch (e) { if (!(e instanceof PlannerError)) throw e; setNote(e.message); }
  }, [design, put]);
  const undo = () => setHistory((h) => h.past.length ? { past: h.past.slice(0, -1), now: h.past.at(-1)!, future: [h.now, ...h.future] } : h);
  const redo = () => setHistory((h) => h.future[0] ? { past: [...h.past, h.now], now: h.future[0], future: h.future.slice(1) } : h);
  const remove = (id: string) => {
    act((p) => id[0] === "r" ? p.removeRoom({ room: id }) : id[0] === "d" ? p.removeDoor({ door: id }) : id[0] === "w" ? p.removeWindow({ window: id }) : p.removeFurniture({ item: id }));
    setSelected(null);
  };

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement).closest("input, select, textarea")) return;
      const mod = e.ctrlKey || e.metaKey, key = e.key.toLowerCase();
      if (mod && key === "z") { e.preventDefault(); if (e.shiftKey) redo(); else undo(); }
      else if (mod && key === "y") { e.preventDefault(); redo(); }
      else if (key === "escape") { setTool({ type: "select" }); setSelected(null); }
      else if (selected && (key === "delete" || key === "backspace")) { e.preventDefault(); remove(selected); }
      else if (selected && key.startsWith("arrow")) {
        const [dx, dy] = ({ arrowleft: [-10, 0], arrowright: [10, 0], arrowup: [0, -10], arrowdown: [0, 10] } as Record<string, [number, number]>)[key]!;
        const o = design.rooms.find((r) => r.id === selected) ?? design.items.find((i) => i.id === selected);
        if (!o) return;
        e.preventDefault();
        act((p) => selected[0] === "r" ? p.moveRoom({ room: selected, x: o.x + dx, y: o.y + dy }) : p.moveFurniture({ item: selected, x: o.x + dx, y: o.y + dy }));
      }
    };
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  });

  const download = (name: string, blob: Blob) => {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = name;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  };
  const file = design.name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "design";
  const open = async (f: File | undefined) => {
    if (!f) return;
    try { put(read(await f.text())); setSelected(null); setNote(""); } catch (e) { setNote(`${f.name}: ${e instanceof Error ? e.message : "cannot be read"}`); }
  };
  const picture = () => {
    const svg = document.querySelector<SVGSVGElement>("svg.plan")!.cloneNode(true) as SVGSVGElement;
    const [, , w, h] = svg.getAttribute("viewBox")!.split(" ").map(Number) as [number, number, number, number];
    svg.setAttribute("width", String(w)); svg.setAttribute("height", String(h));
    svg.querySelectorAll(".handle, .grid").forEach((n) => n.remove());
    const img = new Image();
    img.onload = () => {
      const c = document.createElement("canvas");
      c.width = w; c.height = h;
      const g = c.getContext("2d")!;
      g.fillStyle = "#fff"; g.fillRect(0, 0, w, h); g.drawImage(img, 0, 0);
      c.toBlob((b) => b && download(`${file}.png`, b));
    };
    img.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(new XMLSerializer().serializeToString(svg))}`;
  };

  const total = totalArea(design);
  const pick = (t: Tool, label: string) => (
    <button type="button" aria-pressed={JSON.stringify(t) === JSON.stringify(tool)} onClick={() => setTool(t)}>{label}</button>
  );
  return (
    <div className="app">
      <header>
        <h1>Nook</h1>
        <label>Design <input value={design.name} onChange={(e) => put({ ...design, name: e.target.value })} /></label>
        <label>Limit <input type="number" min={1} value={design.limit} onChange={(e) => Number(e.target.value) > 0 && put({ ...design, limit: Number(e.target.value) })} /> m²</label>
        <span className={total > design.limit ? "total over" : "total"}>{total} of {design.limit} m² used</span>
        <span className="gap" />
        <button type="button" onClick={undo} disabled={!history.past.length}>Undo</button>
        <button type="button" onClick={redo} disabled={!history.future.length}>Redo</button>
        <button type="button" onClick={() => { put(newDesign("New design", design.limit)); setSelected(null); }}>New</button>
        <button type="button" onClick={() => picker.current!.click()}>Open</button>
        <input ref={picker} type="file" accept=".nook" hidden onChange={(e) => { void open(e.target.files?.[0]); e.target.value = ""; }} />
        <button type="button" onClick={() => download(`${file}.nook`, new Blob([write(design)], { type: "text/plain" }))}>Save</button>
        <button type="button" onClick={picture}>Picture</button>
      </header>
      <div className="tools" role="toolbar" aria-label="Tools">
        {pick({ type: "select" }, "Select")}
        <span className="group">Draw a room</span>
        {ROOM_KINDS.map((k) => <span key={k} className={`swatch ${k}`}>{pick({ type: "room", kind: k }, k)}</span>)}
        <span className="group">Click a wall</span>
        {pick({ type: "door" }, "door")}
        {pick({ type: "window" }, "window")}
        <label className="group">Click a room
          <select value={tool.type === "item" ? tool.kind : ""} onChange={(e) => setTool(e.target.value ? { type: "item", kind: e.target.value as (typeof ITEM_KINDS)[number] } : { type: "select" })}>
            <option value="">furniture…</option>
            {ITEM_KINDS.map((k) => <option key={k} value={k}>{k.replace("_", " ")}</option>)}
          </select>
        </label>
      </div>
      <main>
        <Plan design={design} selected={selected} bad={bad} tool={tool} act={act} select={setSelected} done={() => setTool({ type: "select" })} />
        {note && <p className="note" role="alert">{note} <button type="button" onClick={() => setNote("")}>Close</button></p>}
      </main>
      <aside>
        <section aria-labelledby="rules">
          <h2 id="rules">Rules <span className={problems.length ? "count bad" : "count"}>{problems.length ? `${problems.length} broken` : "all met"}</span></h2>
          <ul className="problems">
            {problems.map((p, i) => <li key={i}><button type="button" onClick={() => setSelected(p.objects[0] ?? null)}>{p.message}</button></li>)}
          </ul>
        </section>
        {selected && <Details key={selected} design={design} id={selected} act={act} remove={() => remove(selected)} />}
        <section aria-labelledby="objects">
          <h2 id="objects">Rooms</h2>
          {design.rooms.length ? (
            <table>
              <thead><tr><th>Id</th><th>Name</th><th>Size, cm</th><th>m²</th><th>Doors</th><th>Win.</th></tr></thead>
              <tbody>{design.rooms.map((r) => (
                <tr key={r.id} aria-selected={r.id === selected} className={bad.has(r.id) ? "bad" : ""}>
                  <td><button type="button" onClick={() => setSelected(r.id)}>{r.id}</button></td>
                  <td>{r.name}</td><td>{r.w} × {r.h}</td><td>{area(r)}</td>
                  <td>{design.doors.filter((o) => o.room === r.id || o.to === r.id).map((o) => <button type="button" key={o.id} onClick={() => setSelected(o.id)}>{o.id}</button>)}</td>
                  <td>{design.windows.filter((o) => o.room === r.id).map((o) => <button type="button" key={o.id} onClick={() => setSelected(o.id)}>{o.id}</button>)}</td>
                </tr>
              ))}</tbody>
            </table>
          ) : <p>Pick a kind of room, then drag on the plan.</p>}
          <AddRoom act={act} />
        </section>
      </aside>
    </div>
  );
}

type Act = (work: (p: Planner) => unknown) => void;

/** Adds a room without a mouse. */
function AddRoom({ act }: { act: Act }) {
  return (
    <form className="row" onSubmit={(e) => {
      e.preventDefault();
      const f = new FormData(e.currentTarget), n = (k: string) => Number(f.get(k));
      act((p) => { const spot = p.findFreeSpace({ width: n("w"), height: n("h") })[0]!; return p.addRoom({ kind: String(f.get("kind")), x: spot.x, y: spot.y, width: n("w"), height: n("h") }); });
    }}>
      <select name="kind" aria-label="Kind of room to add">{ROOM_KINDS.map((k: RoomKind) => <option key={k}>{k}</option>)}</select>
      <input name="w" type="number" step={10} min={80} defaultValue={300} aria-label="Width in cm" />
      <input name="h" type="number" step={10} min={80} defaultValue={300} aria-label="Height in cm" />
      <button>Add room</button>
    </form>
  );
}

function Num({ label, value, set }: { label: string; value: number; set: (v: number) => void }) {
  return <label>{label} <input type="number" step={10} value={value} onChange={(e) => e.target.value !== "" && set(Number(e.target.value))} /></label>;
}

function Details({ design, id, act, remove }: { design: Design; id: string; act: Act; remove: () => void }) {
  const room = design.rooms.find((r) => r.id === id), door = design.doors.find((r) => r.id === id);
  const win = design.windows.find((r) => r.id === id), item = design.items.find((r) => r.id === id);
  const [other, setOther] = useState("");
  let body: ReactNode = null;
  if (room) body = <>
    <label>Name <input value={room.name} onChange={(e) => act((p) => p.changeRoom({ room: id, name: e.target.value }))} /></label>
    <label>Kind <select value={room.kind} onChange={(e) => act((p) => p.changeRoom({ room: id, kind: e.target.value }))}>{ROOM_KINDS.map((k) => <option key={k}>{k}</option>)}</select></label>
    <Num label="x" value={room.x} set={(x) => act((p) => p.moveRoom({ room: id, x, y: room.y }))} />
    <Num label="y" value={room.y} set={(y) => act((p) => p.moveRoom({ room: id, x: room.x, y }))} />
    <Num label="Width" value={room.w} set={(width) => act((p) => p.resizeRoom({ room: id, width }))} />
    <Num label="Height" value={room.h} set={(height) => act((p) => p.resizeRoom({ room: id, height }))} />
    <label>Door to <select value={other} onChange={(e) => {
      const v = e.target.value;
      setOther("");
      act((p) => v.startsWith(OUTSIDE) ? p.addDoor({ room: id, to: OUTSIDE, side: v.slice(-1), width: 90 }) : p.addDoor({ room: id, to: v, width: 80 }));
    }}>
      <option value="">add…</option>
      {design.rooms.filter((r) => r.id !== id).map((r) => <option key={r.id} value={r.id}>{r.id} {r.name}</option>)}
      {SIDES.map((s) => <option key={s} value={`${OUTSIDE}-${s}`}>outside, {s}</option>)}
    </select></label>
    <label>Window <select value="" onChange={(e) => act((p) => p.addWindow({ room: id, side: e.target.value }))}>
      <option value="">add…</option>{SIDES.map((s) => <option key={s}>{s}</option>)}
    </select></label>
  </>;
  else if (door) body = <>
    <p>{door.room} {door.side} to {door.to === OUTSIDE ? "outside" : door.to}</p>
    <Num label="Offset" value={door.offset} set={(offset) => act((p) => p.changeDoor({ door: id, offset }))} />
    <Num label="Width" value={door.width} set={(width) => act((p) => p.changeDoor({ door: id, width }))} />
  </>;
  else if (win) body = <>
    <p>{win.room} {win.side}</p>
    <Num label="Offset" value={win.offset} set={(offset) => act((p) => p.changeWindow({ window: id, offset }))} />
    <Num label="Width" value={win.width} set={(width) => act((p) => p.changeWindow({ window: id, width }))} />
  </>;
  else if (item) body = <>
    <p>{item.kind.replace("_", " ")} in {item.room}</p>
    <Num label="x" value={item.x} set={(x) => act((p) => p.moveFurniture({ item: id, x }))} />
    <Num label="y" value={item.y} set={(y) => act((p) => p.moveFurniture({ item: id, y }))} />
    <button type="button" onClick={() => act((p) => p.moveFurniture({ item: id, turn: item.turn ? 0 : 90 }))}>Turn</button>
  </>;
  if (!body) return null;
  return (
    <section aria-labelledby="details">
      <h2 id="details">{id}</h2>
      <div className="fields">{body}<button type="button" onClick={remove}>Remove {id}</button></div>
    </section>
  );
}
