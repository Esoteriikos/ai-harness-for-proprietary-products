// Freezes the final tasks: node benchmark/tasks/freeze.mjs FOLDER [--verify]
// Only a fingerprint goes into the repo. --verify compares the folder with it and prints yes or no.
import { createHash } from "node:crypto";
import { existsSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { join, relative } from "node:path";

const [folder, flag] = process.argv.slice(2);
const sha = (data) => createHash("sha256").update(data).digest("hex");
const files = readdirSync(folder, { recursive: true, withFileTypes: true }).filter((f) => f.isFile() && f.name !== "MANIFEST").map((f) => relative(folder, join(f.parentPath, f.name)).replaceAll("\\", "/")).sort();
const manifest = files.map((f) => `${sha(readFileSync(join(folder, f)))}  ${f}\n`).join("");
const record = "benchmark/locked.json";
if (flag === "--verify") {
  const same = JSON.parse(readFileSync(record, "utf8")).sha256 === sha(manifest);
  console.log(same ? "The final tasks are unchanged." : "The final tasks were CHANGED after they were frozen.");
  process.exit(same ? 0 : 1);
}
if (existsSync(join(folder, "MANIFEST"))) throw new Error("These tasks are already frozen.");
writeFileSync(join(folder, "MANIFEST"), manifest);
writeFileSync(record, JSON.stringify({ what: "100 final floor-planner tasks and the list of mistakes planted in the planner's docs", frozen: new Date().toISOString().slice(0, 10), tasks: files.filter((f) => f.startsWith("tasks/") && f.endsWith(".json")).length, files: files.length, sha256: sha(manifest) }, null, 2) + "\n");
console.log(`Frozen: ${files.length} files.`);
