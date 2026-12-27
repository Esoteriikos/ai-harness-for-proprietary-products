# Letting an AI work inside a product it has never seen

## The question

AI models write good code for public libraries because they were trained on them. A company's own product is different: its SDK, file format and rules are private, and its docs are written for people who already know it. How reliably can a model work there, and what does it take?

A chat box is the easy part. The hard part is behind it: knowing how the product behaves, making changes that are correct, and never spoiling someone's work.

## What already exists

[Deep Agents](https://github.com/langchain-ai/deepagents) is a strong general harness with files, memory, sandboxes, approvals for single actions and a grader that sends work back. [CopilotKit](https://github.com/CopilotKit/CopilotKit) puts a chat and an agent into an app. [Rigger](https://github.com/rigger-ai/rigger) wraps a coding agent with checks and retries, and [Armature](https://github.com/bryansparks/armature) runs multi-step workflows from YAML. None of them learns a private product, or knows what a draft of its documents is.

Learning tools by trying them is an active field. [DRAFT](https://arxiv.org/abs/2410.08197) rewrites a tool's description after each trial call. [OpaqueToolsBench](https://arxiv.org/abs/2602.15197) writes descriptions from whole task runs. [Lightweight Tool Probing](https://arxiv.org/abs/2611.36974) keeps raw calls and answers and shows the model the few that fit. This project takes over two of their findings: raw records of real calls are worth handing to the model, and a little coverage of every tool beats a lot of a few.

What is added here is the combination: test what the docs claim, keep the evidence, and use the knowledge for edits that are drafted, checked, repaired and reversible.

## The design

### Drafts and undo

A draft is a copy that the product itself makes. The harness needs only four things from a product: read, copy, save and restore. With them it can promise that the real document changes in one step or not at all.

Accepting records the old and the new text first, then writes, then reads back. After a crash the next start compares the document with both texts and settles the record. If the document is neither, someone may have worked on it since, so it stays as it is, the harness says so, and the old version can still be put back. Undo is the same step in the other direction. Both refuse when a person changed the document in between.

*Rejected: undoing by running opposite actions.* It needs an opposite for every action, and products have side effects that no one listed. Saved text needs neither.

*Rejected: letting the model work on the real document with a backup.* The person would see half-done work, and a crash would leave it there.

### Learning

The model reads the docs and writes down statements: about units, directions, defaults, starting points and side effects. For each it designs an experiment and says what must hold if the statement is true. Code runs the experiment on a throwaway copy and evaluates the expectation, which is a query on the data before and after.

*Rejected: letting the model judge the outcome.* A model that expects metres tends to see metres. With the expectation fixed before the experiment, code can decide.

*Rejected: keeping only rewritten docs.* A rewritten text cannot be checked later. Facts with their experiments can, and they can be tested again when the product changes.

A statement that fails is not simply marked as wrong. The model has to say what is true instead and show it with a second experiment on other numbers, because a correction that fits one case may be an accident. Without such a correction the AI is told only that the point is not settled. An action often has an input with a few choices, such as a direction, and a statement can be right for one and wrong for another. So a statement that matters counts as confirmed only after every choice was tried. This rule came from the first run with a real model, which tested one direction and believed the docs about all of them.

An experiment whose query finds nothing settles nothing either: it is more likely a slip in the query than news about the product.

### The loop

Plan, act, check, repair, compare, hand over. Three decisions matter.

The best draft counts only from the first time the model says it is finished. Before that, an empty document would be the "best" one, since it breaks no rule.

Going back is visible. The model is told that its repair broke more than it fixed, and sees the state it is back to. The conversation is only ever added to, never rewritten, which also keeps the provider's prompt cache and the model's own reasoning valid.

"Impossible" is asked twice. The first time, the model has to name the rule and say whether it saw the product apply it. Docs that are wrong about a limit would otherwise produce confident refusals.

### Models

A conversation is stored in the harness's own form. The provider's form of an answer is kept beside it and used only when the same model reads it again. Two official SDKs cover Anthropic, OpenAI, Gemini, OpenRouter, Ollama's hosted models and any private server with the OpenAI chat format. OpenAI itself is reached through its Responses format, because some of its models accept tools together with a reasoning effort only there.

*Rejected: a library that covers every provider.* The one tried took 50 seconds for its first import on the development machine and had no price for the current Claude models. The adapters here are three small classes.

### One config for unrelated products

The harness finds the document's input, the copying tool and the picture by comparing tool descriptions and names. That is a guess, so `harness check` tests each one. Changes are described by comparing two readings of the document, object by object, which works for any product whose data has ids.

A test keeps product words out of the code. The second product in the tests, a radio programme in a Python package, shares nothing with the first.

## The benchmark

The floor planner exists only here, so no model has seen it. Its docs contain ten deliberate mistakes of the kinds real docs have. The list is kept with the 100 final tasks, which were frozen before the first line of the harness.

Every setup talks to the model through one gateway that fixes the settings, measures the cost and holds the key. The strongest rival gets more than this harness does: the SDK's source, with a note that the source is right where the docs are not.

[benchmark.md](benchmark.md) has the steps and the rules for the numbers.
