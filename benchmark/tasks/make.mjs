// Writes finished tasks from a source file: node benchmark/tasks/make.mjs [source.mjs] [output folder]
import { mkdirSync, writeFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";
import { finish } from "./authoring.mjs";

const [source = "benchmark/tasks/building.source.mjs", out = "benchmark/tasks/building"] = process.argv.slice(2);
const list = (await import(pathToFileURL(resolve(source)).href)).default;
if (new Set(list.map((t) => t.id)).size !== list.length) throw new Error("two tasks share an id");
if (new Set(list.map((t) => t.prompt + (t.sketch ? t.id : ""))).size !== list.length) throw new Error("two tasks share a prompt");
mkdirSync(out, { recursive: true });
const tasks = list.map((t, i) => finish(t, i + 1));
for (const t of tasks) writeFileSync(join(out, `${t.id}.json`), JSON.stringify(t, null, 1) + "\n");
const n = (test) => tasks.filter(test).length;
console.log(`${tasks.length} tasks: ${n((t) => t.type === "new")} new, ${n((t) => t.type === "edit")} edits, ${n((t) => t.sketch)} with a sketch, ${n((t) => t.expect === "impossible")} impossible, ${tasks.reduce((s, t) => s + t.wrong.length, 0)} wrong answers`);
