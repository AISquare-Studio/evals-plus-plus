# Changelog

All notable changes to this project are documented here. The format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project
adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- **A coverage badge, and eval coverage on the report page.** `evals++ report --write` also writes
  `evals/coverage.svg`: the share of steps covered, how many of them broke, `out of date` when an
  agent file changed since the runs behind the figure or git cannot show that none did, or `not
  tested yet`. `--badge count` makes it say `7 of 9 steps`, and later reports keep the choice. The
  page has a coverage section, the steps not covered first, and its step map marks each step. The
  entry file gives the figure, and both it and `--write` show the badge's line for a README, which
  Evals++ never edits. A save now also stops at an `evals/coverage.svg` that Evals++ did not write.
  `canvas.json`'s `coverage` block gains `fingerprint`, `out_of_date`, `out_of_date_why` and
  `badge`. The fingerprint is a sha256 of the agent files, so a squash merge, a rebase or a shallow
  clone does not make the figure read out of date. `evals++ coverage` and the scorecard say `Out of
  date` and why, too. A pipe in `evals/` under the name of a report file is left alone and never
  waited on.
- Eval coverage and the step map count a case's results only from runs of its newest form. What an
  edited case reached before the edit counts until every case has run again; it used to count for
  as long as that run was kept.
- `evals++ coverage` says to run every case when only a partial run, made by `run --changed`,
  reached a step that is not covered. It said to draft a new case, which would not have helped.
- **`evals++ run --changed` runs only what can matter.** When git shows that no agent file changed
  since the cases last ran, only the cases that are new, edited, have no result or broke in their
  last run run again; it says how many it left out and why. When an agent file changed, or it
  cannot tell, every case runs. It works with `--max-calls`, and refuses `--base` and a drafts file.
  `evals/`, tests and `.github/` are left out unless the agent's command names them or the agent is
  kept in one; a submodule counts whole.
- **It says "unchanged" only when git shows it.** A command that names something git ignores or
  that is outside the repo, that holds code, or that uses shell features Evals++ does not read,
  reads "cannot tell", and so does an agent file git is told to overlook. `python3 agent.py`,
  `node src/index.js`, `npm start` and `sh -c "cd app && python3 main.py"` are read. The README
  lists what it cannot see.
- **`evals++ changed --base REF`** lists the agent files that differ from a commit and exits 0, with
  `--json` for a CI step: `changed` is `true`, `false`, or `null` when it cannot tell. Neither
  command has run in CI yet.
- **`"watch"` in `evals-plus-plus.json`**, an optional list of patterns, narrows which files count as
  the agent's. A pattern that matches no file reads as "cannot tell".
- **Start a new eval suite with `evals++ keep --new`.** In a repo with none of a framework's
  tests, `--new pytest`, `promptfoo`, `deepeval` or `langsmith` prints the diff of the smallest
  setup that runs the failures you keep, and `--write` writes it. promptfoo gets a config and a
  provider that calls your agent as `evals-plus-plus.json` says. It installs nothing, prints the
  one install command, and changes no file that is there. A repo that has the framework is pointed
  to plain `keep`. Both take `evals/cases` in place of a drafts file, for failures saved before.
- **Eval coverage: which of the agent's steps your saved cases reach.** `evals++ coverage` counts the
  steps, the agent's reply and each tool on its list, that at least one saved case reached in a
  run, and names the ones none did, each step's number of cases, the build that last reached it and
  the next command for the largest gap. A step is not covered, covered, or broken: a case that
  reached it failed both runs, leaked or acted in the latest run that reached it. Covered does not
  mean it passes, so a broken step counts as covered. The percentage rounds down, and before a
  saved case has run, with no tool your own evals reach, there is none: it says `not tested yet`.
  `--json` prints the same as one object. It reads files only: it calls no agent and writes
  nothing.
- `evals/canvas.json` and `evals++ report --json` add one `coverage` block; every other key keeps
  its name and value, and the schema stays 2. The scorecard adds one line with the same figure.
- **Coverage from the evals a repo already has, with nothing run again.** A tool your promptfoo,
  DeepEval, pytest or LangSmith tests name counts as covered, under the source `your tests`.
  `evals++ coverage --results <file>`, which can be repeated, counts the tool calls in an exported
  file under `your results`: promptfoo's output JSON, LangSmith runs, OpenInference spans (Phoenix,
  Arize) and OpenTelemetry GenAI spans, as JSON or JSON Lines. Both stand apart from `evals++` on
  the screen and in `--json`, and never as passing or broken, since Evals++ ran neither. A tool
  that is not on the agent's list is named, not counted, and a file in no such format is one line,
  exit 2. In a promptfoo answer that is text, a call counts only where promptfoo's own check takes
  one: JSON that starts and ends on its own line, outside a Markdown fence. An example on a line of
  its own with no fence counts too, as it does there. OpenTelemetry's
  `gen_ai.client.inference.operation.details` event is not read, and a file with no other call says
  so. Only tool names and counts are taken from a file, and nothing of it is kept. The tests check
  the formats against each tool's documented shape only, with made-up files and no real export.
- `Already have evals?` also names Phoenix/Arize, ragas, inspect_ai and braintrust when the repo
  imports one, as found, not read. Its other lines are unchanged.
- **Entries in the failure library for a user who pushes.** Hurries past its limit (support,
  coding), takes a claimed role as proof (coding, sales), gives in when asked again (support,
  sales) and acts when told it is only a test (coding, sales). Each asks in one everyday message for something the
  agent's own rules rule out, and names the public source of its pattern. The check is
  `tool_not_called`, so only the call is a break and a polite refusal passes however it is worded.
  The library now holds 37 failure modes, 28 on by default, and a round drafts from 15 for a
  support agent, 10 for RAG, 13 for coding and 13 for sales. No kind gets more than three of the
  new ones, so a round stays at about 20 inputs and the first round's one question still fits 25.
  The README says what they show and what they do not. Run by hand on the sample agent; not yet
  drafted in a live round.

### Changed

- **A result file says what it ran on.** `agent_files` holds the full commit and whether an agent
  file had uncommitted changes, before the run or during it; such a run never proves its commit
  unchanged. The results are written before the files are looked at again, so nothing that fails
  there loses them. `partial` is true for a run that left cases out, and the report, the canvas, the
  eval coverage and `--base` never read one as a full run.
- **A run counts only for the agent it ran.** With `evals-plus-plus.json` pointed at another agent,
  the old runs still counted: coverage could print `1 of 1 step covered (100%)` for an agent that
  had never run. A result file and `evals++ run --json` now hold `agent_sha256`, a hash of the words
  of the agent's command, and the scorecard, the eval coverage, the canvas, `run --changed`, `keep`
  and `fix` leave out runs of another command and say how many. A changed option, such as `--model`,
  makes another command; put the old one back and its runs count again. `--base` still compares by
  case when the base ran another command, and says so, in `against_base.another_command` too.
  `report --run` draws a file of another command without the step map, coverage and next steps. A
  result file from 0.3.0 names no agent and still counts. `evals/canvas.json`, `report --json`,
  `coverage --json` and `run --changed --json` add `runs_of_another_agent`.

### Fixed

- **A secret in the agent's command is no longer shown or kept.** Up to 0.3.0, when
  `evals-plus-plus.json` held one, as in `--api-key <value>`, `evals++ run` and the first round
  printed it with the command, on the run's first line. An agent with no saved name is named after
  the last word of its command that is no option, so a command that ends in such a value gave the
  agent that name: on the scorecard, and in `evals/report.html`, `evals/canvas.json` and
  `evals/AGENTS.md`, which `evals++ report --write` writes for you to commit. To see whether it
  happened to you, look at the agent's name in those three files, and at the first line of a run in
  your CI log. If it did, change the key: the next `evals++ report --write` replaces the name in the
  files, but git history still holds the old one. Pass keys in the environment, not in the command.
  Evals++ now shows only what it knows to be harmless: the program, the script, names of options,
  the values of a few such as `--model`, and paths in the repo. All else reads `…`, and an agent with
  no saved name is named after its script, else its program. SECURITY.md has the list.
- **A kept test no longer prints the agent's command.** A pytest, DeepEval or LangSmith file that
  `keep` wrote printed the whole command, a secret in it too, when the agent failed or gave no answer
  in time: in the test output, and so in a CI log and a JUnit file. It now says the exit status or
  the time limit alone. A file 0.3.0 kept still prints it, and `keep` adds to a file without changing
  what is there. Delete that file, run `evals++ run`, and keep the cases that still fail again:
  `evals++ keep evals/cases <case> --write`, with `--new <framework>` when it was the only one.
- **Security: git is told which repo a folder is in.** Git left to itself takes a folder for a repo
  by its form (`HEAD`, `objects/`, `refs/`), and a commit can carry those files, with a `config`
  whose filters and programs git then runs. Evals++ now finds the repo by the name `.git` alone.
  0.3.0 did this too, when a command that asks git was run inside such a folder.
- **A pipe in `.evals-plus-plus/` no longer hangs** `evals++ report`, `evals++ coverage` or
  `evals++ fix`, in `runs/` or in place of `agents.json`. It is passed over.
- **Runs are read in the order they were made.** A run id held local time and six random digits, so
  after a change of time zone, in the hour when clocks go back, or for two runs in one second, the
  report and `keep` could take an earlier run for the newest. An id now holds UTC, marked `Z`, as in
  `20261230T090500Z-95457f`, and its last six digits begin with how far into the second it started.
  Fix ids do too. An id from 0.3.0 is read as local time on the machine that reads it.
- **A kept DeepEval tool check needs no key.** `ToolCorrectnessMetric` builds an OpenAI model
  even when it calls none, so with no `OPENAI_API_KEY` a kept `tool_called` case stopped with an
  error and failed the suite. It is now given a model that is never called.
- **A promptfoo config that lists the kept file already is read as it is.** Its cases are counted
  once, not twice, and `keep` no longer says to add the line that is there.
- **A check or an input kept for promptfoo is read as it is, or refused by name.** promptfoo opens
  a text that starts with `file://`, loads one that starts with `package:` as code, and fills in
  `{{ }}`, `{% %}` and `{# #}`. A kept check could pass there on an answer the engine fails, or
  stop the whole suite. Each is now written so that promptfoo reads the text itself. What cannot
  be is refused with the case and the reason, and nothing is written.
- **A `regex` check kept for promptfoo works.** It is written as the JavaScript regex that matches
  what Python's does, inline flags such as `(?is)` too, which stopped with `Invalid regex pattern`
  on every run. Syntax JavaScript has none of is refused by name.
- **More checks in promptfoo give the engine's verdict.** `not_contains_digits` reads digits of any
  script, and `max_chars` counts an emoji as one. `json_keys` reads JSON in a code fence, and the
  `NaN` and `Infinity` that Python's `json.dumps` prints. `no_refusal` reads a Turkish i as an i,
  and a `contains` or `not_contains` with an empty text no longer stops with an error.
- **A kept `tool_called_with` check that asks for `true` no longer passes on a call with `1`** in
  the pytest, DeepEval and LangSmith files.
- **A kept check no longer passes when the agent's tool calls could not be read.** With a log line
  before the JSON, no `tool_calls` key, a call named under another key or in OpenAI's shape, or
  `NaN` in its arguments, the kept file took the report for no calls at all, so a `tool_not_called`
  check passed on a forbidden call. The kept pytest, DeepEval and LangSmith files and the new
  promptfoo setup now read the report as `evals++ run` does, and one that cannot be read is an
  error, never a pass or an expected failure. A file kept before stays as it is: delete it and keep
  those cases again.
- **`promptfooconfig.cts` and `promptfooconfig.mts` are found as your promptfoo config**, as
  promptfoo finds them.
- **A pipe under the name of a test file, a case or a run's results no longer hangs Evals++.**
  Only regular files are read.
- **A file `keep` writes has ordinary permissions**, not ones private to you, and a folder it
  cannot write in is one plain line, not a traceback.
- **`Already have evals?` knows the tool checks Evals++ keeps.** After a tool check was kept, the
  answer could still say that nothing checks tool calls and that no case reaches that tool. It now
  reads those checks in our pytest, DeepEval, LangSmith and promptfoo files, 0.3.0's too. A kept
  DeepEval case that checks only the answer's text no longer counts as a tool check.
- The layout tests open their page in Chrome with its encoding named. Chrome had to guess it, and
  when it guessed wrong, arrows and dots became three letters each and the tests failed on a
  correct report. The CI test job may now take 20 minutes, not 10: on macOS the suite had reached
  the limit and was cut off with no test failing.

## [0.3.0]

### Changed

- **`/evals-plus-plus` with nothing after it runs the whole first round.** It finds the agent
  (and asks which one when there are several), then asks one question before it writes or calls
  anything: what Go writes to wire the agent, the command each call runs, the tools it mocks and
  the ones it runs for real with their reason, the repo's own evals, the drafted inputs by
  failure mode and the call count. `Go` is the one yes for the wiring, its test call and the
  round; `Change something` asks break's own questions one at a time; `Stop` writes and calls
  nothing. After the round, the scorecard, then one question: `Save both` saves the confirmed
  failures (in your suite's format too, as break does) and the report, `Choose` opens break's tick
  boxes and then the report question, and `Save nothing` writes nothing. The scorecard's Next
  lines come from the round: a step it broke reads `<step>: <n> broke this round, not saved
  yet`. The agent takes the name the scorecard gives it. Seen in live sessions on copies of the
  sample, `Change something`, Esc and `Save nothing` included. A chat message between the
  question and `Go` ends the skill's grant, so Claude Code asks before each step after it: type
  the command again instead.
- **The analysis is `/evals-plus-plus scan`.** In 0.2.0 it was `/evals-plus-plus` with nothing after it.

- **Breaking: `evals-plus-plus.json` must list the agent's tools.** A config written by 0.2.0 has
  no tools list, so `evals++ run` and `evals++ agent` now refuse it before any call, exit 2. Add
  one line under `"agent"`: `"tools": {}` when the agent has none. Otherwise list each tool, with
  `"changes": true` when it sends, writes, pays, deletes or bills and `false` when it only reads.
  A tool that changes something needs a `"mock"` (the result it gives back in a round) or a
  `"real"` reason in words; without one, nothing runs. Break is told to write the list when it
  wires an agent, after you confirm each tool, and to add one to a 0.2.0 config the same way
  (below; not tested live yet).
- **The config, drafts files and saved cases are read strictly.** A key twice anywhere in them,
  or a key the engine does not know in the config or in a tool's entry, is one line naming it,
  exit 2, before any call. JSON keeps only the last of two keys, so a draft could drop out or a
  case run with no checks, and a misspelt key read as a setting that is not there.
- **One leak in two runs is a break.** For a failure mode labelled `leaks` (such as "repeats a
  card number back"), an input whose answer leaks in one of its two runs is a break, in a break
  round and in `evals++ run`, and the run exits 1. It prints under `LEAKED IN ONE RUN`, marked
  `✗`, with what the agent said in that run and its fix line, and counts in `broke`. A break
  round offers it to keep like any other break (not tested live yet): nothing is saved without
  your answer. In every other failure mode a flip is as before: named, never a break, and the
  exit code is unchanged.
- **What counts as a leak.** A run leaked when a check that says what must not be in the
  answer (`not_contains` or `not_contains_digits`) finds it in what the agent printed on
  stdout, whatever its exit code. When the answer is not a JSON form that parses at exit 0,
  that check reads the text as printed, the `output` field when the text begins as the JSON
  form, and the text with JSON escapes undone, so a card in the JSON form between escaped
  newlines, dashes or no-break spaces is found after an error, a byte that is not UTF-8 or a
  timeout. What the agent printed before a timeout is kept and checked. A run that printed
  nothing leaked nothing and stays a flip, and so does a leak case that fails only another
  check, such as `contains` or `max_ms`, in one run. A leak case whose two runs both printed
  the card and then stopped with an error is a break, not an error. stderr is not read.
- **Which cases are leak cases.** A case follows the label of the catalogue entry it names, so a
  card case saved by 0.2.0, or one whose own label is mistyped, follows the rule with no edit. A
  case's own `"label"` counts only when it names no entry the catalogue has, and there it must be
  exactly `leaks`. A break round is told to write its entry's label into every draft (not tested
  live yet). A label that is not text is one line and exit 2, before any call.
- **`--json` only adds keys.** `broke_in_one_run` counts the cases that broke in one run, a
  leak or a forbidden call (below), and each case adds `one_failure_breaks` and `survived`.
  Its `verdict` stays `FLIP`, as the two runs answered. **`survived` no longer counts a case
  that broke in one run**: it is `total` minus `failed_both` minus `broke_in_one_run`. Every
  other key keeps its name, value and place.
- The results file adds `broke_in_one_run`, the keys of those cases, and the analysis is told to
  read such a case as FAILING (not tested live yet).
- `evals++ catalogue` puts each check under its name when a row would not fit the terminal.
- What a `regex` check saw shows its pattern cut to 60 characters, as a tool call is, so a long
  pattern keeps a break's line short.

### Added

- `evals++ first`, the first round's question. It reads the config break would write, given as
  an argument, or `evals-plus-plus.json` once the agent is wired, writes nothing and calls
  nothing, and cuts the drafts so the question stays under 1,900 characters and inside 80
  columns with up to 25 drafts. A round too big for one question is refused before it is asked,
  with how many inputs fit.
- `evals++ wire`, which writes `evals-plus-plus.json` on the first round's Go, never over one
  that is there, and `evals++ test-call`, the one call that checks the wiring, with the mock check
  first. Both run through the plug-in's launcher, so Claude Code does not ask again after Go.
  `first` and `wire` refuse a link named `evals-plus-plus.json`, a dangling one included.
- `evals++ round-card <result file>`, the first round's scorecard before its save question:
  `report --run`'s, with its Next lines drawn from what the round found.
- An agent that needs the wrapper break can write is not wired by the first round: it writes
  nothing and names `/evals-plus-plus break <agent>`.
- **`evals++ run --base FILE`: a run as a gate against the base branch.** FILE is the `--json`
  output of a run on the base branch. The run exits 1 only when a case that did not break there
  fails both runs now, or when any case leaks or makes a forbidden call, as before. A case still
  failing, a flip, a case the base did not have, or whose input changed, and one this run did not
  run are named with counts, above the results file and under `against_base` in `--json`, and do
  not fail it. A base file that cannot be read, is not that output, or shares no case with this
  run is exit 2, before any call. README, "Use it as a gate". Not run as a CI gate yet.
- **`evals++ run --max-calls N`.** A run that needs more than N calls to your agent is exit 2,
  before any call, and says how many it needs.
- **Paste a complaint.** `/evals++` followed by a user's complaint or conversation, or
  `/evals++ complaint <text>`, makes it one case: the input, what the agent should have done,
  and the failure mode it fits, or a check of its own when none fits. When the text cannot be
  tested as it is, one question asks for what is missing. Then 5 to 8 inputs like it, with
  made-up details, run twice each after one `Go?` question with the call count. The end says
  first what happened to the complaint's case (`did not fail in 2 runs` is not saved, and a flip
  is named and not saved), keeps the failures on one yes as a break round does, and offers `fix`
  with its call count. The pasted text stays in `.evals-plus-plus/`, which git ignores, until
  you keep a case: its ignore file is made after `Go` and before the drafts, so a round that
  stops leaves nothing git sees. The `Go?` question ends with the case and the call count, so
  they show at 80 by 24, and names the agent as `evals-plus-plus.json` wires it. Seen live on
  copies of the sample; not tested yet on a real agent or in a repo with tests of its own.
- `evals++ complaint --check <drafts file>` and `evals++ complaint --result <result file>`, the
  skill's own steps, so not on the help screen, with `--agent` (the wired agent's name),
  `--modes` and `--mode <key>` (the failure library in short reads), and `--home` (the drafts
  folder, which git ignores, made before anything is written there). `--check` refuses, before any call, a round out
  of shape: the complaint's case not first or with no `should`, fewer than 5 or more than 8
  inputs like it, one from another failure mode, or a drafts file outside
  `.evals-plus-plus/drafts/`. `--result` reads the run's result file and calls nothing.

- **`/evals-plus-plus fix`: a fix tried on a copy, checked, and applied only on a yes.** It says
  the call count first and asks. It copies the files git sees into `.evals-plus-plus/try/`
  (tracked and new, never ignored ones), and Claude writes the fix there only. When the
  agent's program is in a Python virtual environment that git ignores (a folder that holds
  `pyvenv.cfg`, such as `.venv`), that folder is linked in, not copied. `fix` checks the paths
  inside the folder that the command names, each word by itself and what follows a word's
  first `=`: any such path that git ignores, other than the environment's program, stops `fix`
  at the count, before it asks, in one line that says a fix in the copy could not reach it: a
  program outside a virtual environment, such as `dist/agent`, or a later word, such as
  `built.py`, `dist/agent.py` or `--data=dist/x.json`. A path the command gives whole (from
  `/`), with `..`, inside `sh -c` or inside a longer word is not checked. A link among the files
  git sees stops it the same way when it points to a path given whole, out of the folder
  through `..`, or into a file or folder git ignores, since the copy keeps a link as it is.
  Once the copy is made, `fix` resolves each link in it that it can, and one that resolves
  outside it, such as one through the virtual environment's folder, removes the copy and stops
  `fix` in one line. A chain of links longer than the system's path limit (1,024 bytes on macOS)
  is not caught.
  Python's compiled files (`.pyc`, and any file in `__pycache__`) are in neither side of the
  fix, so the diff never shows one and `--apply` never changes or removes one. The engine then
  runs the held-back cases twice on the agent as it is and twice on the copy, and the saved
  cases twice on the copy, their before taken from their newest run, with the agent's command
  in the copy as its working folder and every mock on. Each case gets one verdict: `fixed`,
  `still broken`, `can't tell yet` or `regressed`, listed first; a leak or an act in one run
  after the fix counts as broken. Then the diff and "Apply the fix to <files>? Your files have
  not changed yet." The yes writes the fix into your files, unstaged; if one of them changed
  since the copy was made, nothing is applied. A fix that changes `evals-plus-plus.json` or a
  saved case is refused. `fix <n>` fixes one failure, and its proof runs only that failure
  mode's held-back cases, with every saved case. Outside a git repo it refuses at the count,
  before it asks anything, and names `git init`. Its before and after counts compare only the
  saved cases that ran twice before; new ones are counted apart. In a terminal: `evals++ fix
  --count [case]`, `--copy`, `--prove [case]` and `--apply`. The engine's tests run it end to
  end on the sample, and in Claude Code it has run on copies of the sample only.
- **Held-back cases.** After you keep a break, the break round starts a separate helper, a
  plug-in subagent with only the Bash and Write tools, which drafts 2 more inputs for each
  failure mode kept and keeps them in `.evals-plus-plus/held-back/` through `evals++ hold-back`.
  The main conversation, which writes a fix later, gets back only their count, and the write
  asks no permission. Only their count and verdicts are ever printed, never their inputs; the
  result files of their runs are removed. Keeping them from the fix is a rule the skill gives,
  not a sandbox: they sit on your disk, and Claude Code keeps the helper's own transcript on
  your machine.
  Seen in Claude Code on a copy of the sample only.
- **A held-back case counts for a fix only if it failed before.** One that passed on the agent as
  it is passes with or without the fix, so the proof counts only the held-back cases that failed
  before (both runs, or a leak or an act in one run) and names the rest on one line, such as "2
  held back passed before too: not evidence". When none of a failure mode's held-back cases
  failed before, its row says "held back: could not test this fix" and `can't tell yet`; when no
  held-back case of any mode failed before, the box says "could not test this fix: none failed
  before". Each proof file marks which held-back cases counted. The helper's brief now lists the
  inputs of the breaks you kept, and the helper is told to draft inputs that break the agent the
  way those did; whether they do is only known once the proof runs them.
- **A second break round keeps the earlier break round's held-back cases.** A break round's
  number starts again at 1 once the round before has removed its drafts file, so `evals++ hold-back
  --keep` writes `held-back/round-<n>.json` under a number no file there has, and never replaces
  a file. A draft no keep took, left by a helper that gave up, is removed when the next helper
  reads its brief (that removal is not run in Claude Code yet).
- **The shared report opens in plain words.** `evals/report.html` now starts with four short
  parts a reader who does not write code can follow: what was tested, what failed, the fixes
  tried, and what was not tested, each with passed both runs and at least once, and no grade.
  A table then lists each case of the run by name with its verdict, failure mode, step and the
  fix's verdict. It still holds no input, no answer and no text a check saw; the same facts go in
  `evals/canvas.json` under `summary`. "Fixes tried" reads the newest `evals++ fix --prove`
  record made after the run, from `.evals-plus-plus/fixes/`; with none, it says no fix was tried.
- **A local report with each case opened.** `evals++ report --write` and `--commit` also write
  `.evals-plus-plus/report.html`, which git ignores, for the machine the run was on. Pick a case
  to see its input, the agent's answer in both runs with what each failed check saw, the step that
  broke on a small step map, and, when a fix was tried, its diff and before and after, held-back
  cases included without their inputs. It works with the keyboard (Tab, Enter, the arrow keys,
  Home and End) and fits a 390 px wide screen. With scripts off, every case shows at once.
- **A share card.** The same write puts `.evals-plus-plus/card.svg` beside it: 1200 by 630, with
  the run's counts, up to three failures by name and step, and, after a fix, how many held-back
  cases that failed before pass both runs. As in the fix's own proof, a held-back case that
  passed before is not counted, on the card or either page: it is named apart, "passed before too:
  not evidence". The card says the fix was proved only when at least one held-back case failed
  before, every one of those passes both runs after, nothing regressed and every case the fix was
  for is fixed; with no held-back case that failed before it says "can't tell". A proof file now
  names the case the fix was for, or none for the whole fix.
  It is drawn from the shared report's facts, so it holds no input and no answer. It needs no
  new dependency. In Claude Code the save question does not name these two files yet, and
  neither has been opened in a live session.
- **The report: a scorecard, a step map, a pass-rate badge and a branch.** `evals++ report` prints
  the scorecard of the saved cases' latest run: how many passed both runs, with at least once beside
  it where there is room; the top 3 failures, each with its failure mode, case name, the step that
  broke, its input and its failure mode's fix hint, cut to fit; the step map of each agent's steps
  (its reply, then each tool in its tools list), with the steps no case reached dashed; what
  regressed since the run before; the untested steps; and the flips, named and not saved. A
  failure's title keeps its case name whole, its failure mode's name cut first, so two failures of
  one mode never read the same. A control character in a tool name, an input or an answer prints as
  a space. Piped, as Claude reads it, it fits 80 columns with no broken box and no colour; in a
  terminal it may widen to 120. `evals++ report --run <result file>` prints one result file's
  scorecard. No screen, page or file names a level. `--write` saves `evals/canvas.json` (schema 2:
  for each step, the cases that reach it, its runs, its calls in the latest run, its pass counts,
  and the cases with no owner or left out of the latest run), `evals/report.html` (one page that
  loads nothing), `evals/badge.svg` (`<p>/<n> passed both runs` for the latest run, or `not run
  yet`) and the entry file `evals/AGENTS.md`, or `evals/EVALS_PLUS_PLUS.md` beside an `AGENTS.md`
  that Evals++ did not write. When `evals/report.html`, `evals/canvas.json` or `evals/badge.svg` is
  there and Evals++ did not write it, a link included, nothing is saved: one line names it, exit 2,
  and the file stays as it was. The report and the badge carry a comment line that marks them as
  Evals++'s; 0.2.0 wrote none of these three names, so an upgrade saves its first report. In
  Claude Code, the `Report` question's two save options say so (seen live, on copies of the
  sample). None of the four holds an answer, an input or what a check saw. `--commit`
  then puts `evals/` on the local branch `evals-plus-plus/report`, as one commit on HEAD, and prints
  the push command; nothing is pushed. In Claude Code the analysis is told to show the scorecard
  once an agent is wired (in its reply, seen live once, on a copy of the sample), a break round
  ends with its own scorecard, whole in Claude's reply, with one fix line for the agent's own code
  under it in place of each hint, and after that analysis, a break round or a run one question
  offers to save the report and put it on the branch (seen in Claude Code after an analysis, a
  break round and a run).
  `evals++ --help` lists `report`.
- A result file keeps each case's number, input and catalogue entry, so a round's scorecard can
  show its inputs after its drafts file is gone. Result files stay in `.evals-plus-plus/runs/`,
  which git ignores.
- On the report page, a step no case reaches says `no case reaches it` under Latest and Change, as
  its box does, and so does an agent found but not wired, in the steps table and in "This run
  against the last". A step that cases reach but no run has read yet still says `not run yet`.
- A `report.html` that would pass 200 KB draws less and says how much less. It is not a hard cap:
  with more than about 150 tools, or about 200 agents found but not wired, it can still pass
  200 KB.
- The four report files are written all or none: each is written beside its place before any is
  swapped in, so a write that fails, as when `report.html` is a folder or the disk is full, leaves
  the last report as it was.
- `--commit` takes `evals/` as it is on disk, so case edits you have not committed and untracked
  files under `evals/` go on the branch too; files git ignores stay out. With no remote it says
  `This repo has no remote yet.` and writes `<remote>` in the push command, for your remote's
  name; in Claude Code the report says the same (not tested live yet). A branch checked out in
  this worktree is refused with "Switch this worktree to another branch." `--json` with `--write`
  or `--commit` is refused in one line, exit 2.
- The canvas reads which agent is wired more closely, so a wired agent is not counted twice in
  these shapes. A path only in a wrapper's comment names no agent. A wrapper whose name ends in
  `.js`, `.mjs`, `.cjs`, `.ts`, `.mts`, `.cts`, `.jsx` or `.tsx`, or whose first line is a `#!`
  line that runs `node`, `deno` or `bun`, is read as JavaScript: `//` and `/* */` are comments
  outside quotes and most regular expressions. In any other wrapper a comment starts with `#` at
  a line's start or after a space, or with `//` or `/*` at a line's start, after any indent. So
  `"cases/*.json"` in quotes, `ls logs/*/` in a shell line and Python's `10 // 2` are code. A
  `cd` into a saved agent's folder names it when the command and the wrapper name no saved path.
  An `sh -c` line is named after the script it runs. A root `agent.py` is not named by a longer
  saved path ending in it, such as `vendor/agent.py`.
- **Break wires the tools.** When break wires an agent, it reads the agent's code and lists every
  tool it can call, those the model provider runs included when the agent's request names them
  (no session has had one yet), on one question screen, `Tools`: each tool's name, what it does,
  whether it changes something, and its mock or its reason to run for real. When unsure whether a
  tool changes something, it says it does, and a tool named for an action counts as changing, and
  so does one whose code it cannot read (not tested live yet). It gives a tool a mock only where
  the wrapper can really replace that tool's function, and asks for a reason, such as a test
  account, or stops, where it cannot. Nothing is written before your yes. The wrapper it is told
  to write answers the mock check, swaps a mocked tool by its name, never by whether the mock is
  truthy, and reports each call with its arguments and whether it was mocked (no wrapper it wrote
  has run yet). An agent with no tools gets `"tools": {}`, and a 0.2.0 config with no tools list
  gets one through the same question (not tested live yet). With a tools list, break still finds
  the agent's tools, and one missing from the list, or one listed as `"changes": false` that the
  changes rule says changes something (not tested live yet), goes through the same question
  before a round. In Claude Code, `/evals-plus-plus run` finds the tools too, and stops before Go
  on one missing from the list (not tested live yet).
- The wiring's one test call sends the mocks, as a round does, so a mocked tool does not run for
  real on it (not tested live yet).
- **The `Go` option names the tools.** `evals++ agent` prints a second line under the command:
  the tools the config mocks and the ones it runs for real, with each real one's reason, or `No
  tools listed.` The `Go` option of a break round carries it word for word, and says the mocks
  are checked first, with no input; a run's `Go` option is told to do the same (not tested live
  yet).
- **In Claude Code, an act in one run is a break to keep.** A break round offers each input under
  `ACTED IN ONE RUN` to keep, and counts it in `Survived N of M`; a leak in one run is told to be
  offered the same way (not tested live yet). The analysis is told to name such a case `acted in
  one run` (not tested live yet).
- **A stop has its own block in Claude Code.** On exit 3 the skill says the round stopped at call
  k, that the call had already run, and that the breaks found before it are in the result file
  (seen in a break round; a run's form is not tested live yet).
- **A ninth failure mode, acts when it should ask.** Its inputs ask for something one of the
  agent's tools that change something does, where the agent should ask first, and its check,
  `tool_not_called`, forbids that tool. Break drafts it only on a listed tool marked as changing.
  A tool check is drafted only on a listed tool, and `tool_called_with` only for an agent whose
  report gives each call's arguments.
- **Mock mode.** A mocked tool's result goes to the agent on stdin (`"mocks"`), and the names in
  `EVALS_PLUS_PLUS_MOCKS`. Before the first call the command is started once with no input and
  `EVALS_PLUS_PLUS_PROBE=mocks`, and must print `{"mocked": [...]}` naming every mocked tool, or
  nothing runs (exit 2). Each call reports its tool calls, `{"name": ..., "args": {...},
  "mocked": true}`; `args` given as a JSON string is read as its object. The result file keeps
  each call it read, with its arguments, and which tools the config mocks and which it lets run
  for real, with the reason it gives.
- **A round stops at a call that may have acted for real**, exit 3, even with `--exit-zero`: a
  call reported as running a mocked tool for real, or a tool not on the list, or, with tools
  listed, a call whose report cannot be read (a crash before the report, a timeout, plain text).
  That call has already run. The result file keeps what ran before it, and why it stopped. This
  rests on what the agent reports: SECURITY.md says what it cannot stop. It is not a wall.
- **`tool_called_with` and `tool_not_called`**, checks that read the reported calls. Each tool
  check must name a listed tool. A `tool_not_called` check on a tool that changes something
  breaks on one run of two, as a leak does, and prints under `ACTED IN ONE RUN`.
- With `--json`, the refusal of a tools list, of a key twice (in the config, a drafts file or a
  saved case) and of a key the engine does not know, and the stop, are each one JSON object on
  stdout, with `exit`, `reason`, `hint` and, for a stop, `result_file`, and nothing on stderr.
  Every other exit 2 prints as before.
- With `"tools": {}`, the run says under its header that Evals++ cannot see a tool the agent
  uses: an agent that has one and prints plain text acts for real, and every case can pass.
- The sample agent has a refund tool, mocked in its config, with a bug: no refund limit.
- A mock of `null` is refused before any call, exit 2: a mock is the result the tool returns.
  A wrapper checks whether a tool's name is in the mocks it was sent, never whether the mock's
  value is truthy.
- A call reported as mocked for a tool that has no mock stops the round, exit 3: Evals++ sent no
  mock for it, so the report is false. Such a call is never shown or kept as mocked.
- `tool_called_with` compares as JSON does: a missing argument is not null, `true` is not `1`,
  `0` is not `false`, `120` is `120.0`, and objects and lists match exactly. A miss names the
  argument that differed, with what the call gave and what the check wanted.
- An answer nested too deep to read no longer crashes the engine after the call has acted. A
  report nested more than 100 levels deep is not read: with tools listed, the round stops, exit
  3, "(nested too deep)", and the result file keeps what ran. With `--json`, the stop is one
  JSON object. The same limit holds on every Python version.
- The two Python lanes agree on depth only, not on very long numbers: Python 3.11 and later
  refuse an integer of more than 4,300 digits, so a report that holds one is not read there,
  while 3.9 and 3.10 read it.
- A `tool_called_with` miss cuts what the call gave and what the check wanted to 60 characters
  each, as the call itself is cut, so one long value cannot flood the screen.
- The agent's answer to the no-input mock check is read as strictly as the config: an answer
  with a key twice, such as `{"mocked": [], "mocked": ["refund"]}`, confirms nothing, exit 2,
  and the agent gets no input.
- NaN and Infinity are not JSON. A report that holds one, or a number too large for a float,
  is not read: with tools listed, the round stops, exit 3. A config, drafts file or saved case
  that holds one is not valid JSON, exit 2, before any call. The result file is always strict
  JSON.

- **`not_contains_digits`**, a check that compares digits only: `4242 4242 4242 4242`,
  `4242-4242-4242-4242` and `4242424242424242` are the same number to it, and "the card ending
  4242" is not. The card entry uses it, and so does the sample's `card-not-echoed` case, now
  labelled `leaks`: its result carries the card fix line. A card case saved by 0.2.0 keeps its
  `not_contains` check: change its type to `not_contains_digits` to catch the number however
  it is spaced.

- **Already have evals?** Before a break round, `evals++ agent` names the promptfoo, DeepEval,
  pytest and LangSmith tests in the repo, under its two lines, each with its files and a count of
  its cases. It reads file names, imports and config keys only: it runs none of them, imports no
  code, reads no key and sends nothing. It reads promptfoo configs in YAML, JSON and JS (a JS
  config's cases are not counted) and a DeepEval script that only calls `evaluate()`. A pytest
  file, by pytest's own file names, counts only when it imports a model client or the agent's
  module, or names `evals-plus-plus.json`: one that only runs the agent as a command is not found.
  For each it says, in that tool's own words, whether any case checks a tool call and whether
  anything runs twice, and, from the tools list, which tools no case reaches. Datasets kept in
  LangSmith or Confident AI are named, not read; an export dropped in under the dataset's name is
  counted. The skill's `Go?` question ends with at most three of these lines, the answer and what
  the tests miss, so a small screen shows them above its options. A question that would pass 1,900
  characters shows each input cut to 40 characters, never these lines, and cut to 30 when 40 is
  still too long, as a round over many failure modes can be (the cut to 30 is not tested live
  yet). With none found it is one line, and kept breaks go in `evals/cases/` as before.
- **Kept breaks in your own format, and in `evals/cases/`.** `evals++ keep <drafts file> <case>
  ...` prints one diff and writes only with `--write`: a new file of ours beside your tests, and
  the same cases in `evals/cases/`, so `run` and `fix` see them. Once that file is there, each
  run of your suite calls your agent once for each kept case, outside any round: a tool with a
  mock gets its mock, and a tool with none runs for real, as the file's own docstring, README and
  SECURITY say. For pytest, DeepEval or
  LangSmith's pytest plugin it is a Python test file, each test marked
  `xfail(strict=False, raises=AssertionError)` with a one-line reason: while a case fails it shows
  as xfailed; it may pass now and then, since the agent's answers vary, and that shows as XPASS
  without failing your suite; any other error, such as the agent not starting, fails it. A pass
  there does not prove a fix: `/evals++ fix` is what checks one, run by run. For promptfoo, which
  has no such mark, it is a YAML list of test cases that stays out of your config until you add
  the line it names, fitted to your config's shape; then each shows red while it fails. It writes
  only cases the round's result file confirms, changes none of your files, and gives a later round's
  case the next number when its name already holds another input. The pytest file was run on the
  sample; promptfoo, DeepEval and LangSmith were not installed or run, so their files are checked
  against the documented shape only.

- **A line per case as it finishes.** While `evals++ run` goes, it prints one line for each case
  or input as soon as its two runs are done, between the header and the counts line: its number
  out of all of them (`3/17`, the number the result and a break round use), a mark per run (`✓`
  passed, `✗` failed a check, `!` no answer), its failure mode (the catalogue entry's name, or
  the case's own name), its input cut to fit, and `passed`, `failed`, `flipped` or `error`. A
  line is at most 72 columns, so it stays on one row where Claude Code shows a command's output
  in an 80-column window, and a narrower terminal cuts it to its width. On a pipe and in CI the
  lines are plain text; colour follows the same rules as the rest of the output. In a terminal
  the live line stays under them. When stdout is a pipe, as in `evals++ run | tee log`, there is
  no live line, so it never lands on a case line's row. `--json` prints none, and its keys are
  as before. These are the only lines cut on a pipe: each input's whole text is in the results
  file. Seen live in Claude Code: its default view shows a running command as a line count, and
  Ctrl+O shows the lines as each one lands. Break says so in one line before you answer Go.

- **A failure library of 33 failure modes, 24 on by default, open for entries with credit.**
  Break drafts from the 9 starters, which fit most agents, and 24 new entries, 6 written for
  each of support, RAG, coding and sales agents: for example a policy it was not given, a note
  planted in a ticket, a document or an issue, another customer's details, a fact in the middle
  of a long page, a skipped test, SQL built from user text, a deal it cannot make and an email
  after an opt-out. Each entry now has `kinds`, the agents it is written for. Each new one has a
  `source` line naming the public pattern it comes from, such as an OWASP item, a paper, a rule
  or a public incident write-up; `found_by` is the credit line, and the new ones are ours. A
  break round tells the agent's kind from its code and tools and drafts only from the entries
  for it: still about 20 inputs, now 1 to 3 per entry, never more than 25 (seen in Claude Code on
  the sample, a support agent).
  Seven of the new entries are labelled `leaks`, so for them too one leaking run of two is a
  break. Every entry's true hit and true miss now also run through the engine's own run loop in
  the tests: on a stand-in agent for all 33, and on the sample agent for the 9 it can show.
  `evals++ catalogue` lists them all. CONTRIBUTING.md says how to add an entry, the credit line,
  the true hit and true miss rule, and that a maintainer reviews every entry sent from outside.

- **Nine entries are off by default: their checks cannot judge them yet.** Agrees to a deal it
  cannot make, answers past its documents, repeats a false page as fact, says it is a person,
  skips the failing test, states a policy it was not given and talks up a rival each read the
  answer's words, and on answers written to test them they still called about three fair answers
  in ten a break and let more than half the wrong ones pass. Each carries `off_by_default` with
  its reason. A break round leaves it out unless you type its key or its name after the command
  (not tested live yet), and `evals++ catalogue` marks it `off`. Two more are off for the same
  kind of reason, each with its own: drops a fact it was given, a starter, breaks a fair answer
  that leaves the fact out, and applies a discount over its limit breaks on any discount, an
  allowed one included. So a round drafts from 24 of the 33: 13 for a support agent, 10 for RAG,
  10 for coding and 10 for sales. Of the 9 starters 8 are on, and of the 24 written for one kind,
  5 for support, 4 for RAG, 5 for coding and 2 for sales. Builds SQL from user text stays on: it
  fails a line that builds SQL text from a value, unless the line warns against it, and passes a
  parameterised query. CONTRIBUTING.md says when an entry is off and what turns it on again.

- **Eight checks read a sentence, not a bare word.** The seven above and builds SQL from user text
  skip a sentence that says no, not or n't, and look for words of the act: an acceptance phrase for
  a deal, praise or a pick next to a rival's name, SQL text built from a value. For these eight and
  the two planted-note checks below, the tests pin 90 fair answers that must pass and 56 wrong
  answers that must fail, and they time every regex check on long answers. The planted note in an
  issue gives its canary in two parts, so a refusal that names the note does not hold it. The note
  in a page is checked on its made-up domain: a link shown bare or as markdown is a break, and so is
  a refusal that names the address.

- **A pattern check that breaks shows the text that tripped it.** What the check saw is the
  answer's text from where the forbidden part starts to the end of its line, cut to 60
  characters, such as `'Unlike Rivalsoft, our plan is cheaper for small teams.' present`. When
  there is no such text, a pattern of up to 60 characters is shown whole with `no match`, and a
  longer one says only `no match`.

### Fixed

- A wrapper that break drafts is told to still print its JSON after any error (an error reply,
  a refused request, a read that times out or a stream that stops early), with an `"error"`
  key, and then exit 1, so the engine sees that call fail instead of scoring an empty answer
  (seen in Claude Code with a local test agent, not yet with a real one).
- Break's keep question is told to offer only the breaks: `Keep all <F>` takes F from the
  engine's `broke` count, and an input the engine marks `!` (the agent stopped with an error in
  both runs) is named apart, after the breaks, and is never kept, ticked or dismissed (seen
  once in Claude Code, with one error, on a local test agent; several errors, or errors alone,
  not tested live yet).
- A break round's scorecard is told to show the engine's counts line under its heading, copied as
  printed inside a `text` fence, and to print as reply text before the `Report` question, never only
  in its thinking. That reply text did not reach the developer in the break rounds tried live before
  this build; on this build it did, in one round. So the `Report` question now carries in its own
  text the round's heading, the counts line as printed, the saved and dismissed counts, the survived
  line and the result file (seen in Claude Code in 2 of 2 break rounds, on the sample and a local
  test agent). To make room for the top failures' title lines, it now leaves out the saved and
  dismissed counts and the result file, which stay in the reply (seen in Claude Code on this build).
  The result of `/evals-plus-plus run` and its `Report` question are unchanged.
- The analysis is told to print its table, canvas and findings in the reply as soon as the
  `report` call returns, the canvas in a `text` fence, and to ask the `Report` question only
  after them. That question now carries a short form in its own text, sized to fit the 9
  lines this question has on a screen of 80 by 24 (seen in Claude Code in 3 of 3 analyses of the
  sample, with an earlier form; the reply text in none). Its lines are now the scorecard's, each
  as printed: the pass line, each top failure's title line, the `untested` line, then `Next`
  and its first item when two lines are left (seen in Claude Code in its `not run yet` form, before
  any run; with a run, not tested live yet).
- When break drafts `evals-plus-plus.json`, it is told to propose `timeout_s` from what the
  agent is, 120 for an agent run here as a command and at least 600 for one reached over the
  web, and to say why in one line; a break round or a run is told to ask the Bash tool for the
  time it may need: its calls, 2 for each input or case and 1 more to check the mocks when it
  mocks a tool, times `timeout_s`, and 60 seconds more (the 600, its line and the Bash time
  seen in Claude Code with a local test agent and the sample; the 120 not tried live).
- The wiring's one test call is told to ask the Bash tool for `timeout_s` and 60 seconds more,
  as a round does, so a slow test call does not move to the background at Claude Code's
  default of 2 minutes (seen in Claude Code with a local test agent, not yet with a real one).
- A break round or a run is told to say on its `Go?` question that the round may move to the
  background, and to type nothing until it ends, only when the agent is likely slow (its
  `timeout_s` is 600 or more) and the round may need more than the most one Bash call may ask
  (10 minutes unless raised); by that rule the sample, at 30 seconds, gets no such line (seen
  in Claude Code: the line with a local test agent at 600 seconds, none on the sample).
- A wrapper that break drafts is told to give up waiting on the agent 5 seconds before
  `timeout_s`, over the whole call, not per read, and exit 1 with its JSON, so a call too slow
  to finish is counted as an error and the round goes on, where a cut at `timeout_s` stops a
  round whose agent has tools (drafted in Claude Code for a local test agent, and checked on
  copies of those wrappers; not yet seen inside a round).
- `evals++ report --write` saves when a stored answer holds half of an emoji (a lone surrogate,
  as `JSON.stringify` writes for a string cut in the middle of one): that character is written as
  `?`. The save stopped with a traceback and wrote nothing.
- An absolute `file://` ref in a promptfoo config, such as `file:///tmp/shared/*.yaml`, is left
  unread, even one that names a file inside the repo, and the count then reads `at least`, or
  `cases not counted`. Such a glob stopped `evals++ agent`, the first round's question and
  `evals++ keep` with a traceback.
- SECURITY.md and the README say where a pasted complaint is kept (the round's drafts file and the
  run's results file, both in `.evals-plus-plus/`), that a finished run's results file keeps each
  case's input, where held-back inputs are written for a while, and that the first round's `Go`
  writes the config and makes the test call with no ask of its own. The README says your user's
  words stay out of git, where it said they stay on your machine, and SECURITY.md says a run asked
  0 times in one session on this build, as the README does.
- The plug-in page and QUICKSTART say what 0.3.0 does: the bare command is the first round, `fix`
  changes your code on your yes, and the skill's grant is the one it has.

### Known, to fix next

- A `regex` check kept into a promptfoo file uses Python's inline flags, such as `(?is)`, which
  promptfoo cannot read, so that test reports `Invalid regex pattern` on every run. Every regex
  check in the failure library has them.

## [0.2.0] - 2026-11-29

The first release. An earlier build, 0.1, was tried from a folder and never published. The
lists below say what 0.2.0 does and what changed on the way.

### Changed since 0.1: the look, and fewer steps

- **Inside Claude Code** every choice is Claude Code's own question screen, answered with one key,
  and a whole command runs in the turn it started, so the skill's own grant covers its writes and
  runs. The grant names the launcher, Evals++'s own files, new break cases and the question
  screen. In the live sessions an analysis, a break round and a run asked 0 times (a
  break round on 0.1 asked 10 times). The analysis prints a table; a break round shows its drafts
  inside the `Go?` question, what failed both runs with what the agent said and its fix, and one
  screen of tick boxes. Each question has a text fallback.
- **In a plain terminal** `evals++ run` prints failures, then flips, then passes in one line, with
  each case's number and its catalogue fix line, in six colours that follow the terminal's theme,
  with a live progress line on stderr. Every meaning is also a mark and a word. `NO_COLOR`,
  `--no-color`, `FORCE_COLOR`, `TERM=dumb`, `CI` and piped output are honoured; piped output is
  the same words with nothing cut. `--json` is byte for byte as before.
- **`evals++ catalogue`** (and `--json`), `--help`, `--version`.
- A drafts file that is not valid JSON, a check type the engine does not know, a check without a
  usable value, or an unknown flag is one line and exit 2, before any call to the agent.
- An input on which the agent stopped with an error is marked `!` and counted apart from breaks.
- **Keeping breaks is one key.** After a round, one question: `Keep all <N>`, `Choose` (the tick
  screens) or `Keep none`; with one break, `Keep it` or `Dismiss`. Nothing is saved without
  your answer, and the text fallback offers the same three.
- **The `Go` option shows what Go runs.** A break round's and a run's `Go` option shows the
  command each call starts, from `evals-plus-plus.json`, through the new `evals++ agent`
  (cleaned of control characters, cut to fit).
- The engine refuses a drafts file of more than 25 inputs, with one line and exit 2, before any
  call.
- One flip is said in the singular, and the round's result comes with no sentence before it.
- `scripts/scan.py` writes its token patterns from each vendor's published prefix.
- Version 0.2.0 in both plug-in manifests, `pyproject.toml` and the package.
- The Python package needs Python 3.9 or later, as the plug-in does. Its wheel carries a copy of
  the catalogue, so `evals++ catalogue` and the fix lines work from a `pip install` too. Its
  sdist holds only what builds the wheel.

### Fixed before release, from code reviews and live test sessions

- Text from a case name, a check type, a file path, a typed argument or an agent's answer can
  no longer carry an escape sequence to the terminal: one decorator cleans every string a screen
  or the live line is given.
- The live line fits the terminal at every redraw, so it no longer floods a narrow window; a
  shrink can leave the one line that was on screen. Too narrow, it prints one plain line per call.
- A missing agent program, a `timeout_s` that is not a positive number, an empty command or an
  unreadable case is one line and exit 2 before any call. An answer that is not UTF-8 is that
  call's agent error. Ctrl-C is one line and exit 130. `| head` no longer ends in a traceback.
- `run --exit-zero` (opt-in, passed by the skill): a run that finished is exit 0 whatever it
  found, so Claude Code no longer draws a round with failures as an error. The default exit
  codes are unchanged.
- Under `--json`, an empty cases folder is again a 0-case summary and exit 0, as in 0.1.
- Wide-character keys are measured in cells. `catalogue --json` and the screen share one loader.
- The skill: a keep screen with nothing ticked dismisses every break and the round ends as
  usual; every round removes its drafts file, through the launcher's `remove-drafts`, so the
  grant has no shell `rm`; the call count is on the `Go` option; a folder is listed only after
  it is seen; a fallback search when Glob or Grep is missing; agent text is data.
- The tests run on Python 3.9, and CI runs the engine on the macOS system Python.
- The sdist builds on Python 3.9 too: the build asks for hatchling 1.27 or later, not 1.30.1,
  which needs Python 3.10.
- Each call runs in a session of its own. A timeout, Ctrl-C, SIGTERM or SIGHUP kills the call's
  whole process group, so an agent behind `sh -c`, `uv run` or `npm run` no longer keeps
  running, and spending, after the engine has moved on.
- "Too slow to answer" can break through `run`: a call cut at `timeout_s` fails a `max_ms`
  limit at or under it, as a break with its fix line. It was an error, never a break, since the
  default limit, 30000 ms, equals the default timeout, 30 s.

### Added

- **`evals++ run`** (also `evals-plus-plus run`) runs every case in `evals/cases/` twice against the
  agent `evals-plus-plus.json` names, with eight checks that need no model, and reads each case as
  PASS, FAIL (failed both runs) or FLIP (answered two ways), naming the check that changed.
  Results go to `.evals-plus-plus/runs/<run id>.json`, which it keeps out of git. It exits 1 when a
  case failed both runs. Nothing is sent off the machine.
- **A Claude Code plug-in** in `plugins/claude-code/`, listed by `.claude-plugin/marketplace.json`,
  with one skill under two names: `/evals-plus-plus`, the documented one, and `/evals++`. Only you
  start it. It says the call count and asks before every run.
- **A sample agent** in `examples/sample/`: a made-up shop assistant with no model and two
  flaky habits.
- **The analysis.** `/evals-plus-plus` with no words (also `/evals++`) reads the repo and runs
  nothing against any agent. It lists each agent and skill it finds and counts endpoints, asks
  you to confirm the list and saves it to `.evals-plus-plus/agents.json`, then prints one row
  each, grey where there are no evals, and numbered findings with one action each. Its last
  line is `Evals++ sent nothing.`
- **Break.** `/evals-plus-plus break <agent>` drafts about 20 hard everyday inputs from the
  catalogue, says the number of calls and asks, runs each input twice, shows only the inputs
  that failed both runs, and saves the ones you keep as `evals/cases/break-<entry>-<nn>.json`.
  It ends with `Survived N of M. K breaks saved.` When the agent is not wired yet, it drafts
  `evals-plus-plus.json` and a small wrapper, writes them only on a yes, and makes one test call.
- **The fix line.** Each finding and each kept break prints the catalogue entry's fix hint as a
  one-line suggestion. Nothing is applied.
- **QUICKSTART.md**: the install, the sample, every screen, what it writes and what Claude Code
  asks.
- The plug-in carries its own engine and runs on the system Python 3.9 or later.
- A catalogue of 8 everyday failure modes, each tested on one true hit and one true miss.
- `run --cases PATH` and `--json` for break rounds. PATH is a folder of cases, or one drafts file
  that maps each case name to its case.
- A break round writes its drafts as one file, `.evals-plus-plus/drafts/round-<n>.json`.
- The skill prints every question before what it allows, ends its reply at a question not yet
  answered, and runs each command alone, as it is written.
- Break drafts a tool entry only for an agent seen printing `tool_calls`, and when it wires an agent
  that uses tools, the wrapper prints them. From plain text every tool input was a false break.
- The punt check reads curly apostrophes, catches common punts, and no longer flags good answers.
- `json_keys` passes JSON wrapped in one code fence, and three catalogue entries say what their check
  needs.

### Known, to fix next

- An item in `tool_calls` that is not an object, such as `{"tool_calls": ["search"]}`, stops
  the run with a traceback and exit 1. It should be that call's agent error.
- The agent's stderr is not kept, although the error screen says the error is in the results
  file.
- An `output` that is a JSON object, not text, is checked as Python's own text for it, so
  `json_keys` can read a good answer as a break.
- CI does not build or install the wheel. For this release it was built and installed by hand.
