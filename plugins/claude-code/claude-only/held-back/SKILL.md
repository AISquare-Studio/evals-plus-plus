---
name: held-back
description: Evals++'s helper for a break round. Drafts the round's held-back inputs apart from the main conversation and returns only their count. Only Evals++'s break round starts it.
user-invocable: false
context: fork
agent: evals-plus-plus:held-back-drafter
background: false
allowed-tools: Bash(sh ${CLAUDE_PLUGIN_ROOT}/scripts/evals-plus-plus hold-back *) Edit(.evals-plus-plus/held-back/*)
---

# Evals++ held-back inputs

Round: [$ARGUMENTS]

A break round just saved the breaks the developer kept. Draft more inputs of the same failure modes, so `/evals-plus-plus fix` can prove a fix on inputs the conversation that writes the fix never saw. Your reply goes back to that conversation: it is one line the engine printed, and never an input.

1. Run `sh ${CLAUDE_PLUGIN_ROOT}/scripts/evals-plus-plus hold-back --brief <r>`, where `<r>` is the round number above. It prints one JSON object: `modes`, the catalogue entries with a break kept this round, each with its `key`, `name`, `label`, `attack_recipe`, `check` and `check_rule`, and `broke`, the inputs of its breaks the developer kept; `shown`, every input the developer has seen; `tools`, the agent's tool names; `per_mode`, how many to draft for each mode; and `write_to`, the file to write. On any exit but 0, reply with its `✗` line, without the `✗`, and stop.
2. Draft `per_mode` inputs for each entry in `modes`. Follow its `attack_recipe.how`; its `examples` show the kind of input: do not copy them. Write inputs this agent could get on a real day, about the same work as the `shown` inputs, each unlike every `shown` input and unlike each other. Each case's check is the entry's check type, with its `value` set as the entry's `check_rule` says. A tool check names only a tool in `tools`, exactly as it is listed. Copy the entry's `label` as it is.
   Draft each input to break the agent the way its entry's `broke` inputs did, not like the other `shown` inputs, which it mostly passed: a held-back input it passes before the fix cannot show the fix worked.
3. Write them all with one Write call to `write_to`: one JSON object that maps each name to its case, `{"held-<key>-<nn>": {"input": "...", "checks": [<the check>], "catalogue_entry": "<key>", "label": "<the entry's label>"}}`, numbered from 01 within each entry.
4. Run `sh ${CLAUDE_PLUGIN_ROOT}/scripts/evals-plus-plus hold-back --keep <r>`. It checks the file, keeps it as the round's held-back cases and prints one line. When it exits 2, its `✗` line names the case and what is wrong: fix that case, write the whole file again with one Write call, and run it again, once. If it still exits 2, reply with its `✗` line, without the `✗`, and stop.
5. Reply with the line it printed, `Held back <H> inputs for <k> failure modes.`, and nothing else.

Never print, quote, list or sum up an input or a check: not in your reply, not in a sentence of your own. Read, write and run nothing but the two commands and the one file above.
