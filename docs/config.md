# Config reference

The config is one YAML file, `harness.yaml` by default. Paths in it start at its own folder and cannot leave it. A mistake is reported with its line and a fix.

## `product`

| Setting | Meaning | When left out |
|---|---|---|
| `connect` | `mcp` or `python_sdk` | needed |
| `command` | Starts the product's MCP server. It runs in the config's folder and sees only the variables in `env` | needed for `mcp` |
| `package` | The Python package to import. Each public function is one action | needed for `python_sdk` |
| `env` | Variables for the product | none |
| `see` | The tool that returns a document as data | needed |
| `actions` | The tools the AI may use. Nothing else can be called | needed |
| `helpers` | More tools for the AI, such as ones that work out positions | none |
| `check` | The rule checker. Short for one entry in `checks` with `must_pass: true` | the harness compares the result with the request only |
| `picture` | The tool that draws a document | looked for by name, such as `export_image` |
| `document` | The document to use when a command names none | the only one there is |
| `document_param` | The input that names the document | the input that `see` and the actions share |
| `id_key` | The key that identifies an object in the data | `id` |
| `draft` | How to work on a copy, see below | looked for by name |

`draft` takes the name of a copying tool, or one of these words:

- `copy_design`, or any other tool: makes a copy and answers with its id.
- `snapshot`: the draft is made by saving the document and restoring it under a new id.
- `pure`: for Python packages whose functions take a document and return a new version. The package then has `load(id)` and `store(id, document)`.

All tools can be named: `draft: { copy: copy_design, save: save_design, restore: restore_design, discard: delete_design }`. Names that are left out are derived from `see`: with `see: get_design`, the harness looks for `copy_design`, `save_design`, `restore_design` and `delete_design`, and for common other verbs.

## `model` and `models`

`model: claude` is enough. `claude`, `openai`, `gemini` and `ollama` stand for a current model of each provider. Any other is written `provider/model-id`, with `anthropic`, `openai`, `gemini`, `openrouter` or `ollama` as the provider. `ollama` means the models that Ollama hosts, such as `ollama/deepseek-v4.1-flash`. A model on your own machine is a private one: `{ use: "qwen3.5:4b", url: http://localhost:11434/v1, effort: none }`. Give Ollama room for the docs with `OLLAMA_CONTEXT_LENGTH=24576`.

```yaml
models:
  default: claude
  on_repeated_failure: { use: openai, effort: high }
  private: { url: http://our-server/v1, use: our-model, key_env: OUR_KEY, sees_images: true }
```

| Setting | Meaning |
|---|---|
| `use` | A short name or `provider/model-id` |
| `url` | A private server that speaks one of OpenAI's formats |
| `format` | `chat` or `responses`. OpenAI itself is reached with `responses`, every other server with `chat` |
| `key_env` | The variable that holds the key. The defaults are `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY` and `OLLAMA_API_KEY`. A `.env` file in the current folder or next to the config is read too |
| `effort` | `low` to `max`, for models that have it. `none` turns thinking off for models outside Anthropic, which helps on a slow machine |
| `sees_images` | `false` sends written descriptions instead of pictures |
| `price` | `[in, out]` in US dollars per million tokens, for a model whose price the harness does not know |

`on_repeated_failure` takes over after two repairs that did not work. Any name under `models` can be used with `harness resume --model NAME`.

## `checks`

```yaml
checks:
  - { run: validate_design, must_pass: true }
  - { run: estimate_cost, warn_above: 50000 }
```

A checker may answer with a list of problems, with an object that holds such a list, with `{ ok: true }`, or with plain text. A check with `warn_above` answers with a number.

## `work`

| Setting | Default | Meaning |
|---|---|---|
| `plan` | `true` | The model writes down goals and what may change before it acts |
| `max_repairs` | `5` | Repairs before the best draft is handed over as it is |
| `keep_best` | `true` | A repair that breaks more rules is taken back |
| `look_at_result` | `true` | The model compares the picture and the changes with the request |
| `max_steps` | `60` | Answers of the model for one request |

## `knowledge`

| Setting | Default | Meaning |
|---|---|---|
| `docs` | none | Files or folders with the product's docs |
| `learned` | `.harness/knowledge` | Where `harness learn` writes: `facts.md` to read, `facts.json` for the AI, `experiments.json` as evidence |
| `use_learned` | `true` | Give the learned facts to the AI |
| `budget`, `minutes` | `2.00`, `30` | The most `harness learn` may spend |
| `statements` | `100` | The most statements it tests. The ones that matter most come first. Lower it for a slow model |

## `limits`

| Setting | Default | Meaning |
|---|---|---|
| `per_request` | `1.00` | US dollars for one request. Before each call the harness works out the most it could cost, and does not make a call that might go over |
| `minutes` | `15` | The time for one request |

## `observe`

```yaml
observe: { langsmith: true, project: my-product, content: false }
```

| Setting | Default | Meaning |
|---|---|---|
| `langsmith` | `false` | Sends a trace of each request to LangSmith: every model call with its tokens and cost, and every action with what it changed. Needs `LANGSMITH_API_KEY` and `uv sync --extra langsmith` |
| `project` | `harness` | The LangSmith project |
| `content` | `true` | `false` sends sizes, tokens, cost and times, and none of the text. Pictures are never sent |

LangSmith is an outside service, so tracing stays off until the config asks for it. A trace that cannot be sent does not stop the work. `LANGSMITH_ENDPOINT` chooses another region.

Progress and accepted changes are kept in `.harness/work.db` next to the config.
