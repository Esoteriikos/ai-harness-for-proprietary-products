// Reads { task, answer } from standard input and prints the score as JSON.
import { score } from "./score.mjs";

let text = "";
for await (const part of process.stdin) text += part;
const { task, answer } = JSON.parse(text);
console.log(JSON.stringify(score(task, answer)));
