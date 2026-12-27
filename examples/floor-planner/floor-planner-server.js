// Starts the planner's MCP server on standard input and output.
import { existsSync } from "node:fs";

const built = new URL("./dist/server.js", import.meta.url);
if (!existsSync(built)) {
  console.error("The floor planner is not built yet. Run: npm install && npm run build");
  process.exit(1);
}
await import(built.href);
