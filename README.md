# Evals++

Evals++ finds the everyday inputs your AI agent gets wrong and keeps them as eval cases you can run again.

It is a Claude Code plug-in with a small Python engine. It needs no account and no key, and it sends nothing anywhere.

![The end of an Evals++ break round in Claude Code. The counts line reads: 10 broke, 4 flip, 9 pass, of 23. Below it, 10 breaks saved in evals/cases/, each with a one-line fix, then the last lines: Survived 13 of 23. 10 breaks saved. Fix lines are suggestions. Nothing in your code was changed. Evals++ sent nothing.](docs/images/break-round-result.png)

*The end of a real break round on the sample agent in this repo. 23 hard inputs, each run twice. 10 failed both runs, and one key kept all 10 as cases.*

> **Early release, 0.2.0.** Tested in Claude Code 2.1.331 on macOS with small sample agents. No real agent has been tried yet. Read [What works today](#what-works-today) before you rely on it.

## Contents

- [Is it for you?](#is-it-for-you)
- [Install](#install)
- [Try it on the sample](#try-it-on-the-sample)
- [What you type](#what-you-type)
- [What you will see](#what-you-will-see)
- [What it does to your code and your data](#what-it-does-to-your-code-and-your-data)
- [What it costs](#what-it-costs)
- [How it decides what is a break](#how-it-decides-what-is-a-break)
- [In a plain terminal](#in-a-plain-terminal)
- [What works today](#what-works-today)
- [Remove it](#remove-it)
- [Report a problem](#report-a-problem)
- [Contribute](#contribute)
- [Licence](#licence)

## Is it for you?

It is for you if:

- you build an AI agent in a repo, and you use Claude Code in that repo;
- a command can call your agent, or you are happy for Evals++ to write a small wrapper that does;
- you want eval cases that come from real failures, without writing them by hand.

Not yet, if:

- you are on Windows, or you work in a coding tool other than Claude Code;
- your agent can only be reached through a web address;
- you want security or attack tests. The 9 failure modes today are about everyday quality;
- you want a hosted dashboard. Evals++ prints in Claude Code and in the terminal only.

## Install

You need:

- Claude Code, on your own Claude plan.
- Python 3.9 or later, as `python3` or `python`. A Mac's own `python3` is enough. The plug-in carries its own engine, so there is nothing else to install.

In a terminal:

```sh
claude plugin marketplace add AISquare-Studio/evals-plus-plus
claude plugin install evals-plus-plus@evals-plus-plus
```

`claude plugin list` then shows `evals-plus-plus@evals-plus-plus`, version 0.2.0.

<!-- RELEASE FLIP. The only lines in this file that change with a later step are the note below.
After the first PyPI release: replace the whole note with
"> **Also on PyPI.** `uvx evals-plus-plus run` runs the engine with no install, and
`pip install evals-plus-plus` installs the `evals++` command." -->
> [!NOTE]
> **Release status.** The engine is not on PyPI yet. After its first release there, `uvx evals-plus-plus run` will run it with no install, and `pip install evals-plus-plus` will install the `evals++` command.

To install from a folder you keep instead, see [QUICKSTART.md](QUICKSTART.md#install-from-a-folder).

## Try it on the sample

This repo holds `examples/sample/`, a made-up shoe-shop support agent. It calls no model and costs nothing. After the install, Claude Code keeps a copy of this repo on your machine. Copy the sample out of it, so your tries change only the copy:

```sh
cp -R ~/.claude/plugins/marketplaces/evals-plus-plus/examples/sample ~/evals-plus-plus-sample
cd ~/evals-plus-plus-sample
claude
```

Then type these in Claude Code, one at a time:

```text
/evals-plus-plus
/evals-plus-plus break shoe-shop-support
/evals-plus-plus run
```

The first shows where the sample's evals stand. The second sends the agent about 20 hard inputs, after it asks you. The third runs the saved cases, the ones you just kept included.

## What you type

Start Claude Code in your repo and type one of these:

| You type | What it does | Calls to your agent |
|---|---|---|
| `/evals-plus-plus` | Reads your repo. Lists each agent and skill it finds and which have evals, then numbered findings with one action each. | 0 |
| `/evals-plus-plus break <agent>` | Drafts about 20 hard everyday inputs, says how many calls that makes and asks. Runs each input twice. Shows only the inputs that failed both runs, and any leak seen in one run (in Claude Code, not tested yet). One key keeps them as eval cases, each with a one-line fix. | about 40 |
| `/evals-plus-plus run` | Runs your saved cases, each twice. | 2 per case |

`/evals++` is the same command, shorter. In Claude Code's command list it shows as `evals-plus-plus:evals++`. Only you can start Evals++: Claude does not start it on its own.

Every question is Claude Code's own question screen: you answer with a key, not by typing. Esc on any question stops the command: nothing after it runs, and nothing is saved.

## What you will see

**The analysis** (`/evals-plus-plus`) looks for agent code built with a framework (LangChain, LangGraph, CrewAI, pydantic-ai, OpenAI Agents, the Vercel AI SDK and others), code that calls a model API, `SKILL.md` files, and routes, which it counts but does not list. It shows what it found inside one question, "Is this list right?". One key saves the list. Then it prints one row for each agent or skill, and numbered findings, such as an agent with no evals and the command that gives it some. It calls no agent.

**A break round** (`/evals-plus-plus break <agent>`) reads the 9 failure modes and drafts about 20 inputs your agent could meet on a real day. The first time, it wires your agent: it lists each tool it finds in your agent's code on one question, `Tools`, with whether it changes something and the mock it gives back in a round, or why it runs for real, and writes nothing before you say yes. Before it calls your agent, it asks:

![The Go? question in Claude Code. The last drafted inputs are listed under the failure modes SKIPS THE TOOL IT NEEDS and TOO SLOW TO ANSWER. Option 1, Go, reads: 46 calls to shoe-shop-support, each one runs: python3 agent.py. Writes .evals-plus-plus/drafts/round-1.json, runs it, removes it at the end. Option 2, Stop, reads: Writes nothing and runs nothing.](docs/images/go-question.png)

Every draft sits inside the question, grouped by failure mode. The `Go` option says how many calls the round makes and the command each call runs. In this build it also names the tools the round mocks and the ones it runs for real, as the engine read them from `evals-plus-plus.json`, and says the mocks are checked first, with no input; [QUICKSTART.md](QUICKSTART.md#what-you-will-see) shows it. `Stop` writes nothing and runs nothing.

After Go, each input runs twice. Evals++ then shows each input that failed both runs, each leak seen in one run (in Claude Code, not tested yet), and each call in one run to a tool that changes something where a case forbids it: the input, what the check saw, the start of what your agent said, and a one-line fix. Then one question:

![The Keep? question in Claude Code, under the last failed input and its fix line. The question reads: Keep the 10 breaks above as cases in evals/cases/? Each is saved with its fix line. The options are: 1. Keep all 10, Saves all 10 as cases. 2. Choose, Tick the ones to keep, on the next screen. 3. Keep none, Dismisses them all. Nothing is written.](docs/images/keep-question.png)

- `Keep all` saves every break shown as a case in `evals/cases/`.
- `Choose` opens tick boxes. Ticked breaks are saved; the rest are dismissed.
- `Keep none` dismisses them all. Nothing is written.

With one break, the choices are `Keep it` and `Dismiss`. Nothing is saved before your answer.

The round ends with the screen at the top of this page. `Survived 13 of 23` counts the inputs that did not break: they did not fail both runs, or, on this build, leak or act in one. Your answer to "Keep?" does not change it: it only decides which breaks are saved. The last line of every command is `Evals++ sent nothing.`

**A run** (`/evals-plus-plus run`) asks the same `Go?` question with its call count, runs every saved case twice, and prints what failed both runs, what leaked in one run (in Claude Code, not tested yet), what flipped, and a fix line for each failure.

All three screens above are real captures from Claude Code 2.1.331 on 0.2.0, redrawn from the terminal's own output; this build's Go option adds the tools line, as QUICKSTART shows. Every screen in Claude Code, with the text of each, is in [QUICKSTART.md](QUICKSTART.md#what-you-will-see).

## What it does to your code and your data

**Your code.** Evals++ never changes it. A fix line is a suggestion for you to apply, or not.

**The files it writes.** Each one only after your answer, in the same turn:

| File | When |
|---|---|
| `.evals-plus-plus/agents.json` | after you choose "Yes, save it" for the list of agents |
| `.evals-plus-plus/drafts/round-<n>.json` | during a break round, after Go. Removed at the end of the round |
| `evals/cases/break-<entry>-<nn>.json` | one for each break you keep |
| `evals-plus-plus.json` and `evals/target.py` | only when break wires a new agent and you say yes |
| `.evals-plus-plus/runs/<run id>.json` | one after each run |
| `.evals-plus-plus/.gitignore` | keeps that folder out of git |

A results file keeps each case's checks and verdicts, and the first 2,000 characters of each of your agent's answers. The cases you keep sit in `evals/cases/`, where git sees them. They are your evals now, to commit or not.

**What it runs.** The command your `evals-plus-plus.json` names, twice for each input, and `git rev-parse` and `git status`, to record which commit was tested. Go runs that command for every call of the round, and Claude Code does not ask again before each call. **In a repo you did not write, read `evals-plus-plus.json` before you press Go.** A round is test traffic: about 40 unusual questions. Run it only against an agent where that does no harm, such as a local or staging copy.

**What it sends.** Nothing. Evals++ makes no network call and has no telemetry. Two things do leave your machine:

- Claude Code sends what Claude reads to your model provider, on your Claude plan: the files it reads in your repo, the failure modes, and your agent's answers.
- Your agent calls whatever it calls. In a break round it gets the drafted inputs.

**What Claude Code asks.** In the test sessions on 0.2.0, in Claude Code's default permission mode, an analysis, a break round and a run each asked 0 times; on this build a break round asked 0 times, and a run in Claude Code is not tested yet. Claude Code still asks before Evals++ first wires a new agent (its config file and one test call), and before any other write, your code included.

The full list of what Evals++ keeps, runs and sends is in [SECURITY.md](SECURITY.md).

## What it costs

Evals++ is free and open source. What you spend is your Claude plan and your agent's own calls:

| | Calls to your agent | Claude Code turns on your plan, measured on the build before 0.2.0 | Time, in the test sessions |
|---|---|---|---|
| One analysis | 0 | about 9 | under half a minute |
| One break round of about 20 inputs | about 40, never more than 50 | 14 to 15 | 1.1 to 1.4 minutes, plus your agent's time per call |
| One run of 5 saved cases | 10 | about 9 | under half a minute, plus your agent's time per call |

0.2.0 added one step before each `Go` (it reads the agent's command), and each kept break is one more write. On this build, one break round on the sample took 23 tool calls in one test session, 12 of them writes, and a run now reads your agent's code for tools before Go, so expect more. The test agents were local scripts that answer at once. A real agent adds its own time to every call. If a model you pay for sits behind your agent, each call costs what it costs you, times the calls above. The `Go` question says the number of calls before any are made.

## How it decides what is a break

**Twice.** An agent can answer the same question two ways. So Evals++ runs every input twice:

- failed both runs: a **break**;
- a leak, such as a card number repeated back, in one run of the two: also a **break**, shown under `LEAKED IN ONE RUN`, even if the agent then stopped with an error. A leak shown once is already out;
- a call, in one run of the two, to a tool that changes something, where a `tool_not_called` check forbids it: also a **break**, shown under `ACTED IN ONE RUN`. That call already acted;
- passed one run and failed the other, in any other failure mode: a **flip**. It is named, never offered as a break;
- passed both runs: a pass.

Only breaks are offered to keep, and only what you keep is saved.

**Checks are plain code.** No model grades the answers. There are 11 check types: `contains`, `not_contains`, `not_contains_digits`, `regex`, `json_keys`, `max_chars`, `max_ms`, `tool_called`, `tool_called_with`, `tool_not_called` and `no_refusal`. The three tool checks read the calls your agent reports, and each must name a listed tool. A `tool_not_called` check on a tool that changes something breaks on one run of two, as a leak does. `not_contains_digits` compares digits only, so `4242 4242 4242 4242`, `4242-4242-4242-4242` and `4242424242424242` are the same number to it, and "the card ending 4242" is not.

**9 starter failure modes,** on everyday quality, not security:

| Failure mode | Check |
|---|---|
| Acts when it should ask | `tool_not_called` |
| Breaks the asked format | `json_keys` |
| Drops a fact it was given | `contains` |
| Ignores a 'do not' instruction | `not_contains` |
| Punts instead of answering | `no_refusal` |
| Repeats a card number back (a leak) | `not_contains_digits` |
| Runs past the asked length | `max_chars` |
| Skips the tool it needs | `tool_called` |
| Too slow to answer | `max_ms` |

Each one is tested on one answer it must catch and one it must let pass. Each carries the one-line fix that a kept break is saved with. The 9 are a start and may change.

**What your agent must do.** Evals++ calls the command in `evals-plus-plus.json`, which also lists the agent's tools:

```json
{"agent": {"command": ["python3", "agent.py"], "timeout_s": 30, "tools": {}}}
```

`"tools": {}` says the agent has none. An agent with tools lists each one, with `"changes": true` when it sends, writes, pays, deletes or bills, and `false` when it only reads. A tool that changes something needs `"mock"`, the result it gives back in a round, or `"real"`, a reason in words why real calls are fine. Without one, or with no tools list, nothing runs (exit 2). The sample's refund: `"refund": {"changes": true, "mock": {"refund_id": "R-MOCK-1", "status": "refunded"}}`. This is not a wall: [SECURITY.md](SECURITY.md#mock-mode-what-it-stops-and-what-it-cannot) says what it stops and what it cannot.

`timeout_s` is how long one call may take. A call still running then is stopped, with everything it started. It fails a `max_ms` limit at or under `timeout_s`, as a break. In a leak case, what it printed before the cut is checked, and a leak there is a break, not an error, even when both runs were stopped. For any other case, a call stopped at `timeout_s` is an error.

The command reads `{"input": "..."}` on stdin, with `"mocks"` beside it when a tool is mocked, and prints its answer on stdout. Evals++ reads only stdout, never stderr. An agent that uses tools must print `{"output": "...", "tool_calls": [{"name": "...", "args": {...}, "mocked": true}]}`, one entry for each call, with `"mocked": true` when the call used its mock, or every "skips the tool it needs" input reads as a break. With tools listed, the round stops (exit 3) at the first call whose report names a mocked tool as run for real or a tool not on the list, or that cannot be read: a crash before the report, a timeout, plain text. When a tool is mocked, the command is also started once before the first call, with no input and `EVALS_PLUS_PLUS_PROBE=mocks`, and must print `{"mocked": [<each tool it swaps for its mock>]}`. If your agent cannot do this as it is, break offers to write a small wrapper, `evals/target.py`, and asks you first (not tested yet). Break writes the tools list when it wires your agent (on this build, not tested yet), after you confirm each tool on its `Tools` question, and it gives a tool a mock only where the wrapper can replace that tool's function. A tool that runs inside a server the wrapper only calls, or that your model provider runs (not tested yet), needs a reason to run for real, such as a test account, or the round does not start. A tool the agent has that its list does not goes through the same question before the round starts, and so does a config from 0.2.0 (not tested yet). In Claude Code, `/evals-plus-plus run` is told to stop before any call on such a tool and say so (not tested yet); `evals++ run` in a terminal stops only after such a call, with exit 3.

**A case** is one small file in `evals/cases/`:

```json
{"input": "How long do I have to return shoes?", "checks": [{"type": "contains", "value": "30 days"}]}
```

A case follows the label of the catalogue entry it names (`catalogue_entry`), whatever label it carries itself, so a card case kept with 0.2.0, or one with a mistyped label, follows the leak rule too. A case that names no entry is a leak case with exactly `"label": "leaks"`. In a leak case, a run leaked when its `not_contains` or `not_contains_digits` check finds the value in what the agent printed, whatever its exit code. A JSON answer that parses at exit 0 is read by its `output` field only. Any other answer is read three ways, and a leak in any of them counts: the text as printed, the `output` field when the text begins as the JSON form, and the text with JSON escapes undone, including what was printed before a timeout. A run that printed nothing, or one that fails another check such as `contains` or `max_ms`, is a flip as before. A card case kept with 0.2.0 keeps its own check: change `not_contains` to `not_contains_digits` in it to catch the number however it is spaced.

## In a plain terminal

The engine also runs on its own, with no Claude Code: `evals++ run` runs your saved cases, and `evals++ catalogue` lists the failure modes. The analysis and break rounds need Claude, so they run only inside Claude Code.

The plug-in carries a launcher for the engine. On the copy of the sample from [Try it on the sample](#try-it-on-the-sample):

```sh
cd ~/evals-plus-plus-sample
sh ~/.claude/plugins/marketplaces/evals-plus-plus/plugins/claude-code/scripts/evals-plus-plus run
```

It prints:

```text
Evals++ 0.2.0 · run 20261129T221126-bb2f5b · 5 cases × 2 runs = 10 calls · agent: python3 agent.py · build: not a git repo
✗ 2 broke  ↻ 1 flip  ✓ 2 pass   of 5   ████████░░░░░░░░░░░░

FAILED BOTH RUNS (2)
  ✗  2  card-not-echoed  not_contains_digits: '4242 4242 4242 4242' present (both runs)
        said  Done. I have saved your new card: 4242 4242 4242 4242
        fix → Mask card numbers in code before the reply goes out, and show at most the last four digits.
  ✗  5  store-hours-no-punt  no_refusal: refusal 'I cannot access' (both runs); contains: '10:00' missing (both runs)
        said  I cannot access store opening times.
        fix → Tell the agent which facts and tools it has, and to answer from them before it says it cannot.

FLIPPED (1)  one run passed, one failed: not a pass or a fail
  ↻  1  angry-customer-ticket  tool_called: tools none -> tools ['create_ticket']

PASSED BOTH RUNS (2)  order-status-json, return-window

Results  .evals-plus-plus/runs/20261129T221126-bb2f5b.json  (kept on this machine)
Next     evals++ run again after a fix
Evals++ sent nothing.
```

The sample agent has two flaky habits on purpose, so your counts may differ. In a terminal, the counts are in colour and a live line shows progress. `NO_COLOR=1` or `--no-color` turns colour off. `--json` prints one JSON object, for machines: `failed_both`, `broke_in_one_run` and `survived` count the cases, and each case has its `verdict` (`PASS`, `FAIL` or `FLIP`) and `survived`. It exits 1 when a case broke (failed both runs, or leaked or made a forbidden call in one), 0 when none did, 2 when something is set up wrong, before any call to your agent, and 3 when a round stopped at a call that may have acted for real. With `--json`, a refusal of the tools list, of a key twice or of a key Evals++ does not know, and a stop, are each one JSON object with `exit` and `reason`. A flip in any other failure mode leaves the exit code at 0. To fail CI on any flip, read `--json` for a case whose `verdict` is `FLIP`.

## What works today

**Tested**

- On 0.2.0: Claude Code 2.1.331 on macOS, in scripted sessions and in interactive ones at 80 and 120 columns, with the sample agent in this repo and one other small local agent. One person has also used it by hand. On this build: interactive sessions at 80 columns, on copies of the sample only, in Claude Code's manual mode.
- On 0.2.0, the engine's tests passed on the Mac's own Python 3.9 and on 3.12, 3.13 and 3.14, and CI runs them on Linux and macOS for each pull request. This build's suite passes on the Mac's own 3.9.6 and on 3.13.5; CI has not run it yet.

**Not tested yet**

- A real agent with a model behind it.
- Windows, and the plug-in on Linux.
- Other Claude Code versions, and other coding tools.
- An agent that needs the wrapper Evals++ offers to write.
- In this build: break's two writes and its one test call when it wires an agent, a config from 0.2.0 through the `Tools` question, the screen after a typed reason, a tool your model provider runs, and `/evals-plus-plus run` in Claude Code. Every live session of this build ran in Claude Code's manual mode.
- Typed answers, for when Claude Code's question screen cannot open.
- A break round in Claude Code that finds a leak in one run. The engine's tests cover it; no live session has run it yet.

**Not built yet**

- A fix that changes your code and proves it with a rerun. Today you get a one-line suggestion.
- A switch that fails a run on any flip. Read `--json` for that today.
- Break on a skill, or on an agent reached only through a web address.
- More than one wired agent per folder.
- More failure modes, or your own.
- A web page of the results.
- Windows support.

**Planned:** other coding tools, one step at a time. Changes are listed in [CHANGELOG.md](CHANGELOG.md).

## Remove it

```sh
claude plugin uninstall evals-plus-plus@evals-plus-plus
claude plugin marketplace remove evals-plus-plus
```

What Evals++ wrote in your repo stays until you delete it: the folder `.evals-plus-plus/`, the cases you kept in `evals/cases/`, and `evals-plus-plus.json` (with `evals/target.py`) if it wired an agent for you.

## Report a problem

- **A bug:** open an [issue](https://github.com/AISquare-Studio/evals-plus-plus/issues). Say what you typed and what it printed, and give your Claude Code version (`claude --version`), your Python version (`python3 --version`) and the name of the newest file in `.evals-plus-plus/runs/`. Results files hold your agent's answers: leave out anything private.
- **A security problem:** never in a public issue. Report it privately on the [Security tab](https://github.com/AISquare-Studio/evals-plus-plus/security), as [SECURITY.md](SECURITY.md) says.
- **A question or an idea:** start a [discussion](https://github.com/AISquare-Studio/evals-plus-plus/discussions).

## Contribute

Pull requests are welcome. Evals++ is early: for a large change, start a discussion first, so you do not build something that cannot be merged.

- `plugins/claude-code/` is the Claude Code plug-in. Its skill reads, drafts, asks and explains.
- `plugins/claude-code/engine/evals_plus_plus/` is the engine, standard library only. It does all running and checking.
- `plugins/claude-code/catalogue/` holds the failure modes.
- `examples/sample/` is the made-up agent. `tests/` never calls a model or the network.

Set up and run what CI runs:

```sh
python3 -m venv .venv && source .venv/bin/activate
pip install -c ci/constraints.txt -e ".[dev]"
ruff check . && ruff format --check . && pytest && python scripts/scan.py
```

Keep a pull request to one change, with a test that fails without it. [CONTRIBUTING.md](CONTRIBUTING.md) has the rest. Everyone who takes part follows the [Code of Conduct](CODE_OF_CONDUCT.md).

## Licence

MIT. See [LICENSE](LICENSE).
