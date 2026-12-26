# Nook, a small floor planner

Nook is a made-up product that shows what the harness connects to. It has its own SDK, file format, words and rules, and it knows nothing about the harness or about AI.

```
npm install
npm run build
npm start          # the editor, on http://127.0.0.1:5174
node floor-planner-server.js    # the same planner as an MCP server
```

| Part | Where |
|---|---|
| SDK, rules and file format | `src/core` |
| MCP server | `src/server.ts` |
| Browser editor | `src/web` |
| The docs a customer of Nook gets | `docs` |

In the editor, pick a kind of room and drag on the plan. Click a wall for a door or window. Broken rules are listed on the right as you work. Everything can also be done from the keyboard and the lists.

The rules are house rules for the demo, not a building code.
