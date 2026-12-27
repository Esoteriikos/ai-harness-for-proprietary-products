# ai-harness-for-proprietary-products

Connect your own product with one config file, so an AI model can do work inside a product it has never seen. The question it answers: how reliably can an AI model work in such a product, when a harness teaches it the product and checks every change?

AI models know public tools. They know nothing about a company's own SDK, file format and rules, so they guess. This harness sits between the model and the product. It learns how the product really behaves by trying it, lets the model work on a draft, runs the product's own checks after every round, repairs what is broken, and changes the real document only when a person accepts. An accepted change can be undone exactly.

```yaml
product:
  connect: mcp
  command: node floor-planner-server.js
  see: get_design
  actions: [add_room, move_wall, add_door]
  check: validate_design

model: claude
```

This is a complete config. How to copy, save, restore and draw a document is found by name, and drafts, repair, undo and saved progress are always on.

## Quickstart

You need Python 3.12 or later with [uv](https://docs.astral.sh/uv/), and Node 22.

```
git clone https://github.com/Esoteriikos/ai-harness-for-proprietary-products
cd ai-harness-for-proprietary-products
uv sync
cd examples/floor-planner
npm ci && npm run build
```

Check the setup. This needs no key and prints one line for each thing the harness relies on:

```
uv run harness check -c harness-smallest.yaml
```

Set `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY` or `OLLAMA_API_KEY` in your terminal or in a `.env` file, and name the model in the config. Then teach the harness the product and ask for something:

```
uv run harness learn -c harness.yaml
uv run harness try -c harness.yaml "Make the kitchen 60 cm wider and add a window to the bathroom"
uv run harness undo -c harness.yaml
```

`try` shows the plan, every action, the rules after each round, and what would change. It asks before it touches the real design. A request may cost at most $1 unless the config says otherwise.

![The floor planner's editor with a flat of five rooms. The bedroom has been moved, and the panel on the right says that its door is no longer on a shared wall.](docs/floor-planner.png)

The floor planner is a made-up product with its own SDK, file format, words and rules, in TypeScript. People can use it by hand: `npm start` in `examples/floor-planner`, then http://127.0.0.1:5174. The picture shows its sample flat after the bedroom was moved by 10 cm. The rules on the right are the ones the harness runs.

## Commands

| Command | What it does |
|---|---|
| `harness check` | Tries out drafts, restoring, the picture, the rule checker and bad input, and names what does not work. `--model` tests the AI model too |
| `harness learn` | Tests what the docs say, and what they leave out, with experiments on throwaway copies |
| `harness try "..."` | Runs one request on a draft. `--image` adds a sketch or photo |
| `harness resume ID` | Carries on after a stop, with another model if you like |
| `harness accept ID`, `reject ID` | Decides about a finished draft |
| `harness undo` | Takes back the last accepted change, byte for byte. `--interrupted` puts back the version from before a write that a crash cut off |

All settings are in [docs/config.md](docs/config.md). To keep everything on your own machine, see [docs/local-models.md](docs/local-models.md).

## Design

**The AI never touches the real document.** It works on a copy. Accepting writes the draft and reads it back. If the product stored anything else, the old document returns. If a person changed the document in the meantime, the draft is refused instead of overwriting their work, and that also holds after a crash in the middle of a write. The tests make 6,000 random edits to two unrelated products, and every undo returns exactly the document from before.

**Learning is an experiment, not an opinion.** The model proposes a statement, the actions to try and what to expect. Code runs them on a throwaway copy and compares. When a statement from the docs fails, a correction is kept only if a second experiment on other numbers shows it, and every fact names the experiments behind it.

**A repair can make things worse, so the best draft is kept.** When a repair breaks more rules than before, the draft goes back and the model is told why.

**The result is compared with the request before a person sees it.** The model gets its own list of goals, everything that differs from the real document, and a picture of the draft. Changes outside the plan are listed for the model and for the person.

**The conversation belongs to the harness.** It is stored in the harness's own form, so another model can take over halfway.

**Nothing in the harness knows the example.** A test fails when its code contains a word like room, wall or shop. A second product, a small Python package, runs through the same tests.

Why these choices were made, and what was rejected, is in [docs/writeup.md](docs/writeup.md).

## Benchmark

`benchmark/` compares this harness with four other ways to put the same model into the same product: answering in one go, CopilotKit's built-in agent, the same agent with the rule checker, and Deep Agents with the SDK's source and a sandbox. There are 30 building tasks, each with a correct answer that passes and at least three wrong ones that fail. 100 final tasks were frozen before the harness was written, and [benchmark/locked.json](benchmark/locked.json) holds their fingerprint.

[docs/benchmark.md](docs/benchmark.md) says how to run it and how the spending limit works.

## Licence

MIT. The floor planner and all tasks are original.
