// Runs CopilotKit's built-in agent once, without a browser. Reads the order from standard input and prints one line of JSON.
import { createAnthropic } from "@ai-sdk/anthropic";
import { createMCPClient } from "@ai-sdk/mcp";
import { Experimental_StdioMCPTransport as Stdio } from "@ai-sdk/mcp/mcp-stdio";
import { createOpenAI } from "@ai-sdk/openai";
import { BuiltInAgent } from "@copilotkit/runtime/v2";
import { Agent, setGlobalDispatcher } from "undici";

// Node gives up on an answer after five minutes. A model on this machine can need longer, and the runner keeps the time.
setGlobalDispatcher(new Agent({ headersTimeout: 0, bodyTimeout: 0 }));

let text = "";
for await (const part of process.stdin) text += part;
const order = JSON.parse(text);
const { dialect, address, name } = order.model;

const [command, ...args] = order.product.command;
const product = await createMCPClient({ transport: new Stdio({ command, args, env: order.product.env }) });
const listed = {
  // Only the actions this setup may use.
  async tools() { return Object.fromEntries(Object.entries(await product.tools()).filter(([k]) => order.tools.includes(k))); },
};
const agent = new BuiltInAgent({
  model: dialect === "anthropic" ? createAnthropic({ baseURL: `${address}/v1`, apiKey: "gateway" })(name) : createOpenAI({ baseURL: address, apiKey: "gateway" })[dialect](name),
  prompt: order.system,
  mcpClients: [listed],
  maxSteps: order.maxSteps,
  maxRetries: 4,
});

const content = [...order.images.map((value) => ({ type: "image", source: { type: "data", value, mimeType: "image/png" } })), { type: "text", text: order.prompt }];
const input = { threadId: "t", runId: "r", state: {}, tools: [], context: [], forwardedProps: {}, messages: [{ id: "1", role: "user", content }] };
let last = "", message = null, status = "finished", steps = 0;
const events = [], calls = new Map();
await new Promise((resolve) => {
  agent.run(input).subscribe({
    next(e) {
      if (e.type.startsWith("TEXT_MESSAGE") && e.delta) { if (e.messageId !== message) { message = e.messageId; last = ""; } last += e.delta; }
      else if (e.type === "TOOL_CALL_START") { calls.set(e.toolCallId, { name: e.toolCallName, args: "" }); steps++; last = ""; }
      else if (e.type === "TOOL_CALL_ARGS") calls.get(e.toolCallId).args += e.delta;
      else if (e.type === "TOOL_CALL_RESULT") { const c = calls.get(e.toolCallId); events.push(`${c?.name} ${c?.args} -> ${String(e.content).slice(0, 400)}`); }
      else if (e.type === "RUN_ERROR") status = `error: ${e.message}`;
    },
    error(e) { status = `error: ${e?.message ?? e}`; resolve(); },
    complete: resolve,
  });
});
await product.close();
console.log(JSON.stringify({ text: last, status, steps, events }));
process.exit(0);
