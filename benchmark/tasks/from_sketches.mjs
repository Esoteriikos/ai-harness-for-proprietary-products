// Turns photographs in sketches/yours into tasks. Each needs a .nook file of the same name with the correct home.
import { copyFileSync, existsSync, mkdirSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { read, validate } from "../../examples/floor-planner/dist/core/index.js";
import { blank, finish, fromSketch } from "./authoring.mjs";

const from = new URL("./sketches/yours/", import.meta.url), to = new URL("./yours/", import.meta.url);
let made = 0;
for (const file of readdirSync(from).filter((f) => /\.(jpe?g|png)$/i.test(f)).sort()) {
  const id = file.replace(/\.\w+$/, ""), nook = new URL(`${id}.nook`, from);
  if (!existsSync(nook)) { console.log(`${file}: no ${id}.nook, skipped`); continue; }
  const solution = read(readFileSync(nook, "utf8")), broken = validate(solution);
  if (broken.length) { console.log(`${id}.nook breaks a rule: ${broken[0].message}`); continue; }
  const prompt = `Build the home in this sketch. Each room shows its name and its width by its height in metres. North is up. Use the names on the sketch. The limit is ${solution.limit} m².`;
  mkdirSync(to, { recursive: true });
  const task = { ...finish({ id, type: "new", start: blank(solution.limit), prompt, solution, requirements: fromSketch(solution) }, ++made), sketch: file };
  copyFileSync(new URL(file, from), new URL(file, to));
  writeFileSync(new URL(`${id}.json`, to), JSON.stringify(task, null, 1) + "\n");
}
console.log(`${made} tasks written to benchmark/tasks/yours`);
