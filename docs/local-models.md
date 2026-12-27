# Using a model on your own machine

Nothing leaves the machine: the harness, the product and the model all run on it. Any server that speaks the OpenAI chat format works. These steps use [Ollama](https://ollama.com).

1. Install Ollama and get a model that has tools, such as `ollama pull qwen3.5:4b`.
2. Start it with room for the docs of your product. Ollama's default can be too small, and it then cuts the prompt without saying so.

   PowerShell:

   ```
   $env:OLLAMA_CONTEXT_LENGTH = "24576"; $env:OLLAMA_NUM_PARALLEL = "1"; ollama serve
   ```

   Unix shell:

   ```
   OLLAMA_CONTEXT_LENGTH=24576 OLLAMA_NUM_PARALLEL=1 ollama serve
   ```

   If Ollama already runs in the background, quit it first, or give this one its own address with `OLLAMA_HOST=127.0.0.1:11435`.
3. Name it in the config, as in [harness-local.yaml](../examples/floor-planner/harness-local.yaml):

   ```yaml
   models:
     default: { use: "qwen3.5:4b", url: http://127.0.0.1:11434/v1, effort: none, sees_images: true }
   limits: { minutes: 60 }
   ```

4. Test it:

   ```
   uv run harness check --model -c examples/floor-planner/harness-local.yaml
   ```

   This asks the model for what the harness needs: a tool call, going on from a tool's answer, a prompt as long as the real one, and a look at a picture. It names what does not work and how to fix it.

| Setting | Why |
|---|---|
| `effort: none` | Turns off long thinking, which takes most of the time on a machine without a graphics card |
| `sees_images: true` | For models that read pictures. Without it, the model gets a written description |
| `limits: { minutes: 60 }` | A local model needs more time for one request |
| `max_output_tokens` | Keep it well below the context length, because both share it |

## Small models

Small models often send a number in quotes, or a list as text. Where the meaning is clear, the harness puts that right, for its own tools and for the product's actions. Everything else is refused with a reason that the model can act on. Drafts, checks, repair and undo work the same with every model, so a weak one can waste time but not harm a document.

`harness learn` asks the most of a model. For a slow one, set `knowledge: { statements: 10, minutes: 60 }`. Let a stronger one learn the product once: the facts are kept in files and help a small model in every later request.

## Memory

The model, the product and, for the benchmark's setup D, Docker have to fit into memory together. When they do not, nothing fails, but the model slows down many times over. On a laptop with 16 GB and no graphics card, `qwen3.5:4b` works with the harness by itself. Next to Docker, use a smaller one such as `qwen3.5:0.8b`, or run the model on another machine and put its address in `url`.

A graphics card with 24 GB or more runs models of about 30 billion parameters, which handle longer tasks better than small ones.

The benchmark takes the same model with `--model qwen3.5:4b --url http://127.0.0.1:11434/v1 --pictures --effort none --minutes 40 --at-once 1`.
