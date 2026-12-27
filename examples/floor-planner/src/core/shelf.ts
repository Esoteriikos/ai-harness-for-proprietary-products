import { existsSync, mkdirSync, readFileSync, readdirSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { read, write } from "./format.js";
import { Planner } from "./planner.js";
import { PlannerError, type Design } from "./types.js";

const ID = /^[a-z0-9][a-z0-9_-]{0,79}$/;

/** A folder of .nook files. Each design is read from disk when it is used and written back after every change. */
export class Shelf {
  constructor(private readonly dir: string) { mkdirSync(dir, { recursive: true }); }

  private path(id: string): string {
    if (!ID.test(id)) throw new PlannerError(`"${id}" is not a design id. Ids use small letters, digits, - and _.`);
    return join(this.dir, `${id}.nook`);
  }
  list(): string[] { return readdirSync(this.dir).filter((f) => f.endsWith(".nook")).map((f) => f.slice(0, -5)).sort(); }
  text(id: string): string {
    const path = this.path(id);
    if (!existsSync(path)) throw new PlannerError(`There is no design "${id}". There are: ${this.list().join(", ") || "none"}.`);
    return readFileSync(path, "utf8");
  }
  get(id: string): Design { return read(this.text(id)); }
  put(id: string, design: Design): void {
    const path = this.path(id), temp = `${path}.${process.pid}.tmp`;
    writeFileSync(temp, write(design));
    renameSync(temp, path);
  }
  edit<T>(id: string, work: (p: Planner) => T): T {
    const p = new Planner(this.get(id)), result = work(p);
    this.put(id, p.design);
    return result;
  }
  copy(id: string): string {
    const design = this.get(id);
    let n = 1;
    while (existsSync(this.path(`${id}-copy-${n}`))) n++;
    this.put(`${id}-copy-${n}`, design);
    return `${id}-copy-${n}`;
  }
  remove(id: string): void { this.text(id); rmSync(this.path(id)); }
}
