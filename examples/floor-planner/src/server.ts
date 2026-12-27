import { fileURLToPath } from "node:url";
import { McpServer } from "@modelcontextprotocol/server";
import { serveStdio } from "@modelcontextprotocol/server/stdio";
import * as z from "zod/v4";
import { describe, ITEM_KINDS, newDesign, Planner, PlannerError, read, ROOM_KINDS, SIDES, validate } from "./core/index.js";
import { draw } from "./core/picture.js";
import { Shelf } from "./core/shelf.js";

const shelf = new Shelf(process.env.NOOK_DESIGNS ?? fileURLToPath(new URL("../designs", import.meta.url)));
const design_id = z.string().describe("The design");
const int = (text: string) => z.number().describe(text);
const side = z.enum(SIDES), kind = z.enum(ROOM_KINDS);

type Result = { content: ({ type: "text"; text: string } | { type: "image"; data: string; mimeType: string })[]; isError?: boolean };
const say = (value: unknown): Result => ({ content: [{ type: "text", text: typeof value === "string" ? value : JSON.stringify(value) }] });

function build(): McpServer {
  const server = new McpServer({ name: "nook-floor-planner", version: "1.0.0" });

  function tool<S extends z.ZodRawShape>(name: string, description: string, shape: S, readOnly: boolean, run: (a: z.output<z.ZodObject<S>>) => Result): void {
    const inputSchema = z.strictObject(shape);
    server.registerTool(name, { description, inputSchema, annotations: { readOnlyHint: readOnly } }, async (args: unknown) => {
      try { return run(args as z.output<z.ZodObject<S>>); }
      catch (e) { if (e instanceof PlannerError) return { ...say(e.message), isError: true }; throw e; }
    });
  }
  /** An action answers with the ids it touched. */
  function action<S extends z.ZodRawShape>(name: string, description: string, shape: S, work: (p: Planner, a: z.output<z.ZodObject<S>>) => { id: string } | { id: string }[] | string | string[]): void {
    tool(name, description, { design_id, ...shape }, false, (a) => {
      const args = a as z.output<z.ZodObject<S>> & { design_id: string };
      const touched = [shelf.edit(args.design_id, (p) => work(p, args))].flat() as (string | { id: string })[];
      return say({ ok: true, ids: touched.map((t) => typeof t === "string" ? t : t.id) });
    });
  }

  tool("list_designs", "List the designs.", {}, true, () => say(shelf.list()));
  tool("get_design", "Read a design.", { design_id }, true, (a) => say(describe(shelf.get(a.design_id))));
  tool("validate_design", "Check a design against the rules.", { design_id }, true, (a) => { const problems = validate(shelf.get(a.design_id)); return say({ ok: !problems.length, problems }); });
  tool("export_image", "Draw a design as a picture.", { design_id }, true, (a) => ({ content: [{ type: "image", data: draw(shelf.get(a.design_id)).toString("base64"), mimeType: "image/png" }] }));
  tool("new_design", "Start an empty design.", { design_id, name: z.string(), limit_m2: z.number().positive() }, false, (a) => { if (shelf.list().includes(a.design_id)) throw new PlannerError(`There is already a design "${a.design_id}".`); shelf.put(a.design_id, newDesign(a.name, a.limit_m2)); return say({ ok: true, ids: [a.design_id] }); });
  tool("copy_design", "Make a separate copy of a design.", { design_id }, false, (a) => say({ design_id: shelf.copy(a.design_id) }));
  tool("save_design", "Get a design as .nook file text.", { design_id }, true, (a) => say(shelf.text(a.design_id)));
  tool("restore_design", "Replace a design with .nook file text.", { design_id, text: z.string() }, false, (a) => { shelf.put(a.design_id, read(a.text)); return say({ ok: true, ids: [a.design_id] }); });
  tool("delete_design", "Delete a design.", { design_id }, false, (a) => { shelf.remove(a.design_id); return say({ ok: true, ids: [a.design_id] }); });

  const room = z.string().describe("Room id"), name = z.string().optional();
  action("add_room", "Add a room.", { kind, x: int("Position"), y: int("Position"), width: int("Width"), height: int("Height"), name }, (p, a) => p.addRoom(a));
  action("change_room", "Change a room's name or kind.", { room, name, kind: kind.optional() }, (p, a) => p.changeRoom(a));
  action("move_room", "Move a room.", { room, x: int("Position"), y: int("Position") }, (p, a) => p.moveRoom(a));
  action("resize_room", "Change a room's size.", { room, width: int("Width").optional(), height: int("Height").optional() }, (p, a) => p.resizeRoom(a));
  action("move_wall", "Move one wall of a room.", { room, side, by: int("Distance"), alone: z.boolean().optional().describe("Leave the rooms behind the wall as they are") }, (p, a) => p.moveWall(a));
  action("remove_room", "Remove a room.", { room }, (p, a) => p.removeRoom(a));
  action("add_door", "Add a door.", { room, to: z.string().describe('Room id, or "out"'), side: side.optional(), offset: int("Position on the wall").optional(), width: int("Width").optional() }, (p, a) => p.addDoor(a));
  action("change_door", "Change a door.", { door: z.string(), offset: int("Position on the wall").optional(), width: int("Width").optional() }, (p, a) => p.changeDoor(a));
  action("remove_door", "Remove a door.", { door: z.string() }, (p, a) => p.removeDoor(a));
  action("add_window", "Add a window.", { room, side, offset: int("Position on the wall").optional(), width: int("Width").optional() }, (p, a) => p.addWindow(a));
  action("change_window", "Change a window.", { window: z.string(), offset: int("Position on the wall").optional(), width: int("Width").optional() }, (p, a) => p.changeWindow(a));
  action("remove_window", "Remove a window.", { window: z.string() }, (p, a) => p.removeWindow(a));
  const turn = z.number().optional().describe("0 or 90");
  action("add_furniture", "Add a piece of furniture.", { room, kind: z.enum(ITEM_KINDS as [string, ...string[]]), x: int("Position"), y: int("Position"), turn }, (p, a) => p.addFurniture(a));
  action("move_furniture", "Move or turn a piece of furniture.", { item: z.string(), room: room.optional(), x: int("Position").optional(), y: int("Position").optional(), turn }, (p, a) => p.moveFurniture(a));
  action("remove_furniture", "Remove a piece of furniture.", { item: z.string() }, (p, a) => p.removeFurniture(a));
  action("place_next_to", "Add a room that touches another room.", { next_to: room, side, kind, width: int("Width"), height: int("Height"), line_up: z.enum(["start", "centre", "end"]).optional(), name }, (p, a) => p.placeNextTo(a));
  action("align", "Line a room up with a side of another room.", { room, with: room, side }, (p, a) => p.align(a));
  tool("find_free_space", "Find places where a room of a given size would touch the home without overlapping.", { design_id, width: int("Width"), height: int("Height"), next_to: room.optional() }, true, (a) => say(new Planner(shelf.get(a.design_id)).findFreeSpace(a)));
  return server;
}

serveStdio(build);
