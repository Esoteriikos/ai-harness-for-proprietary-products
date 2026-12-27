# How the setups are configured

Every setup gets the same task text and sketch, the same docs, the same product actions (including the helpers for positions), the same model with the same effort, and the same limits for money and time. `benchmark/gateway.py` stands between the setups and the provider, so that settings and measurements cannot differ.

| Setup | What it gets | Where |
|---|---|---|
| A | The docs and the design. It answers once, with a finished file | `setups/one_go.py` |
| B | CopilotKit's built-in agent with the product's actions, a way to read the design, and a way to look at a picture of it | `setups/copilotkit.py`, `rivals/copilotkit/agent.mjs` |
| C | Setup B with the rule checker, and the instruction to repair until it passes | the same |
| D | Deep Agents with everything C has, the SDK's source and built version, a sandbox for scripts, saving and restoring the design as a file, a list of tasks, and a grader | `setups/deep_agent.py` |
| E | This harness, through its config file, with what it learned | `setups/own_harness.py` |

## Choices made to keep the rivals strong

| Choice | Setup | Why |
|---|---|---|
| `maxSteps: 60` | B, C | CopilotKit's agent stops after one step by default, which would end most tasks half done |
| Told to read the design again after a change, and to trust what it sees over the docs | B, C, D | An agent that never looks again cannot notice that the docs are wrong |
| `RubricMiddleware` with the checker, the design and the picture as its tools, up to three rounds | D | It is Deep Agents' own way to repeat work until it is right |
| The SDK's source, with the note that the source wins over the docs | D | It is the best knowledge about the product there is. Setup E does not get it |
| `save_design` and `restore_design` | D | Lets a script compute a whole layout and put it back in one step |
| Node and Python in the sandbox, with the built SDK | D | Scripts can check a layout with the product's own rules before it is used |
| `TodoListMiddleware` | D | Deep Agents' docs suggest it for longer work |
| Docs in the prompt and as files | D | No step is lost on finding them |
| Prompt caching is switched on for every setup | all | CopilotKit does not ask for it, and would pay several times as much for the same work |
| Forced tool calls become free ones, and sampling settings are dropped | all | Current Claude models refuse them. Libraries that still send them would fail for a reason that has nothing to do with the setup |

A setup's version is a fingerprint of its code, prompts, docs, knowledge and settings. When any of them changes, its runs are done again and the old ones are left out of the comparison.
