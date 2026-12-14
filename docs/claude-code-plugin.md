# The Claude Code plug-in

The plug-in lives in `plugins/claude-code/`; the marketplace file at the repo root,
`.claude-plugin/marketplace.json`, lists it. The skill reads, drafts, asks and explains. The
plug-in's own copy of the engine, in `engine/`, does all running and checking. The catalogue in
`catalogue/` holds the failure modes that break draws its inputs from.

## One skill, two names

| Typed | Skill folder | Frontmatter `name` | Runs |
|---|---|---|---|
| `/evals-plus-plus` | `skills/evals-plus-plus/` | `evals-plus-plus` | `scripts/evals-plus-plus`, the launcher |
| `/evals++` | `claude-only/pp/` | `evals++` | `scripts/evals-plus-plus`, the launcher |

`/evals-plus-plus` is the documented command and `/evals++` the extra one.

Why two: a plug-in id and an Agent Skills name allow no `+`, and a skill folder named
`evals++` is read as `evals--`. A skill whose frontmatter says `name: evals++` does answer
to a typed `/evals++` in Claude Code 2.1.331, but no document says so, so a release may
change it. The `evals-plus-plus` skill keeps to the
[Agent Skills specification](https://agentskills.io/specification.md) (name equals folder,
and the standard's fields plus one, below), so other agents can load it. Only the Claude Code
skill adds `argument-hint`.

`/evals++` lives in `claude-only/`, which only Claude Code reads: `.claude-plugin/plugin.json`
adds it with `"skills": ["./claude-only/"]`. Tools that read the plug-in's `skills/` folder
load only the portable skill.

Both files carry the same body below their frontmatter, so the two names cannot drift.
`tests/test_plugin.py` fails when the bodies differ.

## What the skill does

The words after the command pick the path:

| Typed | Path | Calls to the agent |
|---|---|---|
| nothing | the first round: finds your agent, asks one question, then on your yes wires it (the engine writes `evals-plus-plus.json` and makes one test call), breaks it with about 20 hard inputs, each twice, and shows the scorecard. One more question saves the failures and the report. | about 40, and 1 test call when it wires |
| `scan` | the analysis, which was the bare command in 0.2.0: reads the repo, asks you to confirm the list of agents and skills, prints one row each and numbered findings. Last line: `Evals++ sent nothing.` | 0 |
| `break <agent>` | a break round: reads the catalogue with `catalogue --json`; the first time, wires the agent, with its tools on one `Tools` question to confirm (each tool's `changes`, and its mock or why it runs for real) before anything is written; drafts about 20 inputs, asks `Go?` with the call count, the drafts, and the tools it mocks and runs for real (the second line of `evals++ agent`) on Claude Code's question screen, writes them as one file and runs it with `run --cases .evals-plus-plus/drafts/round-<r>.json`, shows only the inputs that failed both runs and any leak (not tested live yet) or forbidden act seen in one run, and asks one question: `Keep all <N>`, `Choose` (tick boxes) or `Keep none`. Ends with `Survived N of M. K breaks saved.` | about 40 |
| `run` | says the call count and asks, then runs the saved cases | 2 per case |
| `fix [n]` | tries a fix on a copy of your repo, in `.evals-plus-plus/try/`, and checks it on your saved cases and on held-back ones. One yes applies it | 2 per saved case, 4 per held-back case |
| `<complaint>` | a user's complaint, pasted after the command, becomes one case, and 5 to 8 inputs like it run twice each after one `Go?`. One yes keeps what failed both runs | 2 per input, about 14 |

Each finding and each kept break prints a one-line fix from the catalogue, as a suggestion. Evals++
changes your code only when you answer yes to `Apply the fix` after `fix`.

## What the skill may do without asking

Both skills are user-run only (`disable-model-invocation: true`): a run calls your agent,
which can cost money, so only you start one. The field is not in the Agent Skills standard;
a tool that ignores it may let its model start the skill. `tests/test_plugin.py` fails if
either skill loses the line.

`allowed-tools` holds only for the turn that starts the skill, and the skill does a whole command
in that turn: every question is Claude Code's question screen (AskUserQuestion), whose answer comes
back in the same turn. The grant names the launcher, Evals++'s own files, new break cases, the
copy `fix` works in, the held-back helper's skill and the question screen:

```
Bash(sh ${CLAUDE_PLUGIN_ROOT}/scripts/evals-plus-plus *) Write(.evals-plus-plus/agents.json)
Edit(.evals-plus-plus/agents.json) Write(.evals-plus-plus/.gitignore) Edit(.evals-plus-plus/.gitignore)
Write(.evals-plus-plus/drafts/*) Edit(.evals-plus-plus/drafts/*) Write(evals/cases/break-*)
Edit(evals/cases/break-*) Write(.evals-plus-plus/try/**) Edit(.evals-plus-plus/try/**)
Skill(evals-plus-plus:held-back) Skill(evals-plus-plus:held-back *) AskUserQuestion
```

There is no shell `rm` in the grant. At the end of a round the launcher removes the drafts file
(`evals++ remove-drafts .evals-plus-plus/drafts/round-<r>.json`), and it refuses any path but a
round's drafts file in `.evals-plus-plus/drafts/`.

In the v0.2 live sessions, in the default permission mode, an analysis, a break round and a run
asked 0 times. Any other write, your code included, and break's first wiring of an agent (its
config file and one test call) still ask. The first round's `Go` is the yes for its own config and
test call, which the engine makes through the launcher. If the question screen cannot open, the skill asks in text and
ends its reply; the grant then ends at your typed answer and later steps ask you each time.

The catalogue sits outside your repo. A `Read(${CLAUDE_PLUGIN_ROOT}/...)` grant does not cover it,
so the skill reads it through the launcher: `evals++ catalogue --json`.

Claude Code may fold a long text written between tool calls into a one-line summary. So the drafts
of a break round go inside the `Go?` question, which Claude Code always shows in full.
`tests/test_skill.py` fails if the grant changes or a question loses its text fallback.

## Two manifests

`.claude-plugin/plugin.json` is Claude Code's. `plugin.json` at the plug-in root is the
[Agent Plugins](https://agent-plugins.org/specification) manifest other tools read. They
carry the same name and version; `tests/test_plugin.py` fails when they, the package and
`pyproject.toml` disagree.

## The launcher

`scripts/evals-plus-plus` runs the plug-in's own engine on the system `python3` or `python`,
3.9 or later, with `-I -B`. With no such Python it prints one line and exits 127. No part of
the plug-in downloads or installs anything.

## Try it from a checkout

Nothing to install: the plug-in carries its engine. Use a copy of the sample, so a try changes
only the copy:

```sh
claude plugin validate ./plugins/claude-code
claude plugin validate .
cp -R examples/sample /tmp/evals-plus-plus-sample && cd /tmp/evals-plus-plus-sample
claude --plugin-dir "$OLDPWD/plugins/claude-code"
```

Then type `/evals-plus-plus` (or `/evals++`). To install it, see the [README](../README.md#install)
and [QUICKSTART.md](../QUICKSTART.md).
