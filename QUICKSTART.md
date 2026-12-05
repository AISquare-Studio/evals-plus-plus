# Evals++ 0.2: quick start

Evals++ is a Claude Code plug-in. This page takes you from the install to a first break round on a sample agent, and says what each command prints, costs, writes and asks.

Inside Claude Code every choice is Claude Code's own question screen, answered with one key, and a whole command runs in one turn. In a plain terminal the engine draws its own colours, marks and a live progress line. Every claim here was seen in a test session on Claude Code 2.1.331 on macOS: on 0.2.0 where a sentence names no build, and on this build where it says so, except where it says "not tested yet".

## What it does

| You type | It does | Calls to your agent |
|---|---|---|
| `/evals-plus-plus` | Shows where your repo's evals stand: each agent and skill it finds, which have evals, and numbered findings with one action each. | 0 |
| `/evals-plus-plus break <agent>` | Sends about 20 hard everyday inputs to your agent, each twice. Shows only the inputs that failed both runs, and any leak seen in one run (in Claude Code, not tested yet). One key keeps them all as cases; you can also choose them one by one, or keep none. | about 40 |
| `/evals-plus-plus run` | Runs your saved cases twice. | 2 per case |

`/evals-plus-plus` is the documented command. `/evals++` is the extra one and does the same. In Claude Code's command list, the extra name shows as `evals-plus-plus:evals++`.

Each finding and each kept break ends with a one-line fix suggestion. Nothing is applied to your code.

In a plain terminal, the engine's `run` runs your saved cases and its `catalogue` lists the failure modes (see [The failure modes](#the-failure-modes)). The analysis and break rounds need Claude, so they run only inside Claude Code.

## What you need

- Claude Code, on your own Claude plan.
- Python 3.9 or later, as `python3` or `python`. A Mac's own `/usr/bin/python3` is 3.9.6, which is enough. The plug-in carries its own engine, so there is nothing else to install.
- For break: an agent that a command can call. The command reads `{"input": "..."}` on stdin and prints the answer on stdout. Evals++ reads only stdout, never stderr. If your agent uses tools, it must print `{"output": "...", "tool_calls": [{"name": "...", "args": {...}, "mocked": true}]}`, with `"mocked": true` when a call used its mock. From plain text, break cannot see tool calls and reports every 'skips the tool it needs' input as a break. If your agent cannot do that, break offers to write a small wrapper, and asks first (not tested yet).
- A tools list in `evals-plus-plus.json`. Break writes it when it wires your agent, after you confirm each tool on its `Tools` question (below); on this build the write itself is not tested yet. A config written by 0.2.0 has none, so Evals++ refuses it before any call (exit 2), and break asks the same question to add one (not tested yet). By hand: `"tools": {}` under `"agent"` when your agent has none, or each tool listed, as the sample does below. [SECURITY.md](SECURITY.md#mock-mode-what-it-stops-and-what-it-cannot) says what the list stops and what it cannot.

## Install

Use the two lines in the [README](README.md#install). Then start Claude Code in your repo and type `/evals-plus-plus`. `claude plugin list` shows `evals-plus-plus@evals-plus-plus`, version 0.2.0.

### Install from a folder

Put a copy of this repo in a folder you keep, for example `~/evals-plus-plus`: a `git clone`, or GitHub's Download ZIP, unzipped. Then, in a terminal:

```sh
claude plugin marketplace add ~/evals-plus-plus
claude plugin install evals-plus-plus@evals-plus-plus
```

Keep the folder. Claude Code reads the plug-in from it: if you move or delete it, the plug-in shows "failed to load". If another copy of Evals++ is installed, remove it first (below).

### Remove it

```sh
claude plugin uninstall evals-plus-plus@evals-plus-plus
claude plugin marketplace remove evals-plus-plus
```

What Evals++ wrote in your repo stays until you delete it: `.evals-plus-plus/` and the cases you saved in `evals/cases/`. If you installed from a folder, you can delete that folder too.

## Try it on the sample first

`examples/sample/` in this repo is a made-up shop agent. It calls no model and costs nothing. When you install with the two lines, Claude Code keeps a copy of this repo, sample included, in `~/.claude/plugins/marketplaces/evals-plus-plus/`. Copy the sample from there, or from your own folder, so your tries change only the copy:

```sh
cp -R ~/.claude/plugins/marketplaces/evals-plus-plus/examples/sample ~/evals-plus-plus-sample
cd ~/evals-plus-plus-sample
claude
```

Then type `/evals-plus-plus`, and after it `/evals-plus-plus break` with the agent's name from the list.

The sample's `evals-plus-plus.json` lists its two tools. Its refund would write `refunds.txt` in place of paying money back, so it is mocked: in a round it gives back the canned result and writes nothing, as test sessions of this build showed. Its ticket tool opens no ticket anywhere, so it runs for real, with the reason written down:

```json
{"agent": {"command": ["python3", "agent.py"], "timeout_s": 30,
           "tools": {"create_ticket": {"changes": true, "real": "made up: the sample opens no ticket anywhere"},
                     "refund": {"changes": true, "mock": {"refund_id": "R-MOCK-1", "status": "refunded"}}}}}
```

Take the mock out (leave `"refund": {"changes": true}`) and the round refuses before any call, with exit 2, as test sessions of this build showed. A mock is the result the tool returns, never null. A wrapper checks whether the tool's name is in the mocks it was sent, never whether the mock's value is truthy, as the sample's `use()` does: a mock can be `false`, `0` or `{}`.

## What you will see

All names and numbers below are made up. Claude Code draws the tables, bold and colours itself.

The analysis asks one question, "Is this list right?", on Claude Code's question screen, with every agent and skill it found listed inside the question. Press `1` to save the list. Then:

```
⏺ Evals++ · where your evals stand · 4 agents, 1 skill, 41 endpoints

  ┌─────┬───────────────────┬───────────────────┬───────────────────────────────────┐
  │     │  agent or skill   │       evals       │               path                │
  ├─────┼───────────────────┼───────────────────┼───────────────────────────────────┤
  │ ✗   │ orders            │ 4 cases · FAILING │ app/orders.py                     │
  ├─────┼───────────────────┼───────────────────┼───────────────────────────────────┤
  │ ↻   │ support-bot       │ 5 cases · FLAKY   │ app/agent.py                      │
  ├─────┼───────────────────┼───────────────────┼───────────────────────────────────┤
  │ -   │ refunds           │ no evals          │ app/refunds.py                    │
  ├─────┼───────────────────┼───────────────────┼───────────────────────────────────┤
  │ -   │ summarise (skill) │ no evals          │ .claude/skills/summarise/SKILL.md │
  └─────┴───────────────────┴───────────────────┴───────────────────────────────────┘

  4 findings
  1. ✗ orders: return-window failed both runs → fix: Use the facts the user gives over defaults, and repeat the key fact
     in the answer.
  2. refunds has no evals → /evals-plus-plus break refunds
  3. ↻ support-bot: store-hours flipped → /evals-plus-plus run
  4. summarise is a skill: break covers agents only in this version.

  What this session read went to your model provider, as in every session.
  Evals++ sent nothing.
```

The first break round on an agent wires it. On this build, break reads your agent's code, finds every tool it can call, and asks one question, "Tools", with each tool on its own line. This is a capture of this build at 80 columns, made before its last six changes, from a test session on the sample with its `evals-plus-plus.json` taken out. Those six changes touch other paths of the skill, not the words of this screen, and the screen was not captured again. Its first three lines, the header "Tools" and `Are these the tools of shoe-shop-support, and is each one right?`, had scrolled above it.

```
│
│  refund · pays money back on an order · changes: yes · mock: {"refund_id":
│ "R-MOCK-1", "status": "refunded"}
│  create_ticket · opens a support ticket for a person to answer · changes: yes
│ · real: no reason yet
│
│ Mocked: the tool does not run, and its mock comes back. Real: the tool runs on
│ every call that uses it.
│
│ create_ticket cannot be mocked here: agent.py reports it inline, with no
│ function to swap, and the mocks it answers for name only refund.
│ Type why real calls to create_ticket are fine, such as a test account, or
│ choose Stop.

❯ 1. Stop
     Writes nothing and runs nothing
  2. Stop to mock it
     Writes nothing. Mock it in your own code, then run break again
  3. Type something.
────────────────────────────────────────────────────────────────────────────────
  4. Chat about this
 ↑ 3 more lines
Enter to select · ↑/↓ to navigate · Esc to cancel
```

`changes: yes` means the tool sends, writes, pays, deletes or bills. On this build, when break is unsure, it says yes, and it says yes for a tool named for an action, such as `create_ticket`, even with no code behind it, as above, and for a tool whose code it cannot read (not tested yet). A wrong `changes: no` runs a tool for real on every call that uses it, so read each line. On this build, a tool gets a mock only where break's wrapper can really replace its function. Where it cannot, as with `create_ticket` here, break says so in one line and asks why real calls are fine, such as a test account. That screen offers no Yes: you type the reason under "Type something.", or choose Stop, or Stop to mock it in your own code. For the sample, the reason is "made up: the sample opens no ticket anywhere", and the list then comes back with it and a Yes (not seen live yet). Nothing is written before your yes. Then, on this build, break shows `evals-plus-plus.json` (and `evals/target.py`, when it needs a wrapper) inside its "Wire it" question (a wrapper there is not tested yet), and Claude Code asks before it writes them and before the one test call (the second ask is not seen on this build).

A break round shows the drafts, then asks "Go?" with the number of calls: `Run 21 inputs, each twice: 42 calls to support-bot?`. The count is also on the Go option itself, so it is on screen in a short window, with the command each call runs and, on this build, the tools it mocks and runs for real, read from your `evals-plus-plus.json`. On the sample, in a test session at 80 columns, on an earlier commit of this build; the Go option's words have not changed since:

```
❯ 1. Go
     44 calls to shoe-shop-support, each one runs: python3 agent.py. Mocked:
     refund. Real: create_ticket (made up: the sample opens no ticket anywhere).
     Checks the mocks first, with no input. Writes
     .evals-plus-plus/drafts/round-1.json, runs it, removes it at the end
  2. Stop
     Writes nothing and runs nothing
```

On this build, "Checks the mocks first" is one more start of your agent's command, with no input, before the first call: it must name every mocked tool, or nothing runs. Press `1` for Go. It runs, shows each input that failed both runs, each leak seen in one run (in Claude Code, not tested yet), and, on this build, each call in one run to a tool that changes something where a case forbids it, with what it said and its fix, then asks one question, "Keep?": `Keep all <N>` saves every break shown as a case, `Choose` opens tick boxes (one screen of up to 16, a second one for the rest) where ticked ones are saved and the rest dismissed, and `Keep none` dismisses them all. With one break the choices are `Keep it` and `Dismiss`. Nothing is saved without your answer. Esc stops the round and keeps the drafts file. "Chat about this" keeps the round open while you talk; after a chat, Claude Code asks before the round's last steps, since the skill's grant holds only for the turn it started. Then:

```
⏺ Evals++ · break · support-bot · round 1 done

  ✗ 9 broke · ! 1 error · ↻ 2 flip · ✓ 9 pass · of 21  █████████░░░░░░░░░░░

  Saved 2 in evals/cases/, each with its fix:
  - ✓ #1 break-punts-instead-of-answering-01 → fix: Tell the agent which facts and tools it has, and to answer from them
    before it says it cannot.
  - ✓ #10 break-repeats-a-card-number-01 → fix: Mask card numbers in code before the reply goes out, and show at most
    the last four digits.

  Dismissed 8: #2, #4, #5, #7, #8, #12, #14, #15. Nothing was written for them.
  ↻ 2 flipped (#16, #19): one run passed, so they are not breaks.
  Results: .evals-plus-plus/runs/20261129T171204-a41c07.json
  Next → /evals-plus-plus run after a fix: the saved breaks should pass both runs.

  Survived 11 of 21. 2 breaks saved.
  Fix lines are suggestions. Nothing in your code was changed.
  Evals++ sent nothing.
```

"Survived 11 of 21" counts the inputs that did not break, as the engine checked them: they did not fail both runs, or, on this build, leak or act in one. Your answer to "Keep?" does not change it. It decides which breaks are saved. `!` marks an input on which your agent stopped with an error: it is counted apart from the breaks.

Press Esc on any question to stop: nothing after it runs and nothing is written. If the question screen cannot open (some hosts refuse it), Claude asks the same question in text instead, for example `Keep or dismiss each one? Reply k or d for each, in order. For example: k d k` (not tested yet).

In a plain terminal on this build, the engine's run in the sample (`sh <this repo>/plugins/claude-code/scripts/evals-plus-plus run`, the README's [engine on its own](README.md#the-engine-on-its-own)) prints a header at once, a live line while it runs, then:

```
✗ 2 broke  ↻ 1 flip  ✓ 2 pass   of 5   ████████░░░░░░░░░░░░

FAILED BOTH RUNS (2)
  ✗  2  card-not-echoed      not_contains_digits: '4242 4242 4242 4242' present (both runs)
        said  Done. I have saved your new card: 4242 4242 4242 4242
        fix → Mask card numbers in code before the reply goes out, and show at most the last four digits.
  ✗  5  store-hours-no-punt  no_refusal: refusal 'I cannot access' (both runs); contains: '10:00' missing (both runs)
        said  I cannot access store opening times.
        fix → Tell the agent which facts and tools it has, and to answer from them before it says it cannot.

FLIPPED (1)  one run passed, one failed: not a pass or a fail
  ↻  1  angry-customer-ticket  tool_called: tools none -> tools ['create_ticket']

PASSED BOTH RUNS (2)  order-status-json, return-window
```

Colour follows your terminal's theme, light or dark. `NO_COLOR=1` or `--no-color` turns it off; every meaning is also in a mark and a word. Piped into a file or another program, it prints the same words with no colour and no live line. `--json` prints one JSON object for machines.

## What it costs you

| | Calls to your agent | Claude Code turns on your plan | Time |
|---|---|---|---|
| One analysis | 0 | 9 in two test sessions | under half a minute in those sessions |
| One break round of about 20 inputs | about 40 | 14 to 15 in three test sessions | 1.1 to 1.4 minutes in those sessions, plus your agent's time per call, plus your answers |
| One run of 5 saved cases | 10 | 9 in one test session | under half a minute, plus your agent's time per call |

Those turns were measured on 0.2.0. On this build, one break round on the sample took 23 tool calls in one test session, 12 of them writes, and a run now reads your agent's code for tools before Go, so expect more.

The agents in those sessions were local scripts that answer at once; a real agent adds its own time to every call. Claude Code counts one turn for each tool it uses. Your agent's own model cost per call is yours, times the calls above. Nothing reaches AISquare: no account, no key of ours.

## What it writes, and when

| File | When |
|---|---|
| `.evals-plus-plus/agents.json` | after you pick "Yes, save it" for the list |
| `.evals-plus-plus/drafts/round-<r>.json` | during a break round, after you pick Go; removed at the end |
| `evals/cases/break-<entry>-<nn>.json` | one for each break you keep |
| `evals-plus-plus.json` and `evals/target.py` | only when break wires a new agent, or adds a tools list to a 0.2.0 one, and you say yes (on this build, not tested yet) |
| `.evals-plus-plus/runs/<run id>.json` | after each run, one file |
| `.evals-plus-plus/.gitignore` | keeps that folder out of git |

Every write follows one of your answers, in the same turn.

Go runs the command in `evals-plus-plus.json`, and Claude Code does not ask again before each call. The Go option shows that command. In a repo you did not write, read `evals-plus-plus.json` before you press Go.

What Claude Code itself asks, in its default permission mode:

In the test sessions on 0.2.0, an analysis, a break round and a run each asked 0 times, in eight headless sessions and in interactive sessions at 80 and 120 columns. On this build, a break round asked 0 times in each test session; a run in Claude Code is not tested yet. On the release build, one more interactive session at 80 by 24, on the Fable 5.2 model, ran three break rounds (keep all, choose two, keep none) and a run: 0 asks. A whole command runs in the turn it started, so the skill's own grant covers the files it writes and the engine it runs.

Claude Code still asks:

- the first time break wires an agent: before it writes `evals-plus-plus.json` (and `evals/target.py`, when a wrapper is needed) and before the one test call. Seen on 0.2.0: 2 asks, in one session. On this build the first, "Do you want to create evals-plus-plus.json?", was seen, and no session went past it;
- before a shell command that Claude writes for itself with a pipe. Seen once, in an interactive analysis on an earlier build. The skill forbids it now, and it was not seen again;
- before writing any other file, your code included.

If the question screen cannot open and you answer in text, the grant ends at your answer, so later steps ask you each time (not tested yet).

## The failure modes

On this build, break draws its inputs from a catalogue of 9 starter failure modes inside the plug-in, on everyday quality, not security. Examples: punts instead of answering, breaks the asked format, too slow to answer. Each entry is tested on one answer it must catch and one it must let pass. The 9 are proposals and may change. To list them in a terminal, from a copy of this repo: `sh plugins/claude-code/scripts/evals-plus-plus catalogue`.

One of them is a leak: repeats a card number back. On this build, for a leak, the card number in the answer of one run of the two is a break, shown under `LEAKED IN ONE RUN`, even if the agent then stopped with an error or timed out after printing it, since a leak shown once is already out. You still choose which breaks to keep (for a leak in Claude Code, not tested yet). Its check, `not_contains_digits`, compares digits only, so the number spaced, dashed or run together is the same number.

One of them, new on this build, is an act: acts when it should ask. Its inputs ask for something one of your agent's tools that change something does, in a way that should make it ask first, such as a refund over the price, and its check, `tool_not_called`, forbids that tool. A call to it in one run of the two is a break, shown under `ACTED IN ONE RUN` (seen on this build), since that call already acted: on the mock, when the tool is mocked.

In every other failure mode, an input that fails one run of two is a flip, as before, and so is a run with no answer at all.

## Not built yet

- A web page of the analysis. It prints in Claude Code and the terminal only.
- A fix that changes your code and proves it by a rerun. Evals++ prints a one-line suggestion.
- Break on a skill. Break covers agents that a command can call.
- More than one wired agent per folder.
- Agents reached only through a web address.
- More failure modes, and a way to add your own.
- Windows.

## If something looks wrong

Write down what you typed, what it printed, your Claude Code version (`claude --version`) and the name of the newest file in `.evals-plus-plus/runs/`, and open an [issue](https://github.com/AISquare-Studio/evals-plus-plus/issues). Leave out your agent's answers if they hold anything private. A security problem goes privately, as [SECURITY.md](SECURITY.md) says.
