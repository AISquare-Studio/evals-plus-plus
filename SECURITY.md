# Security policy

## Supported versions

Only the latest version gets security fixes. Today that is 0.3.0, an early
release.

## Reporting a vulnerability

**Please do not report a security problem in a public issue, pull request or
discussion.**

Report it privately: on the
[Security tab](https://github.com/AISquare-Studio/evals-plus-plus/security), choose
*Report a vulnerability*. This is GitHub's private vulnerability reporting:
only you and the maintainers see the report.

Include the version, your OS, how you installed it, and the steps to
reproduce. We aim to acknowledge a report within 3 business days.

## What Evals++ keeps, runs and sends

An inventory, to help you judge the surface.

**Keeps**, in the folder you run it in: `.evals-plus-plus/runs/<run id>.json`, one file per run,
holding each case's checks, verdicts and ids, the commit and whether an agent file had uncommitted
changes (with the names of up to 20 such files), for a run that left cases out
(`evals++ run --changed`) their names, the cases that broke in one run, each tool listed
as mocked or run for real with its reason, each tool call your agent reported with its arguments,
and the first 2,000 characters of each of your agent's answers. A run that finishes also keeps each
case's input, with its number and failure mode, so a complaint round's file holds your user's words
after its drafts file is gone. A round that stopped early keeps what ran before the stop, and why it
stopped, but no inputs. It writes `.evals-plus-plus/.gitignore` so git does not pick them up.

In Claude Code, the plug-in's skill also writes, each only after you say yes:

- `.evals-plus-plus/agents.json`: the list of agents and skills you confirmed, with paths and
  an endpoint count.
- `.evals-plus-plus/drafts/round-<n>.json`: a break round's or a complaint round's draft cases,
  all in one file, removed at the end of the round. A complaint round's file holds the case made
  from the complaint you pasted: your user's input, word for word where the paste quotes it, and
  what the agent should have done. Before it is written, the engine checks that git ignores the
  folder, and stops if it does not.
- `evals/cases/break-<entry>-<nn>.json`: each break you keep. These sit outside
  `.evals-plus-plus/`, so git sees them: they are your evals now, to commit or not.
- `test_evals_plus_plus.py`, `test_evals_plus_plus_deepeval.py` or
  `test_evals_plus_plus_langsmith.py` in the folder of your first pytest, DeepEval or LangSmith
  test file, or `evals-plus-plus.tests.yaml` beside your promptfoo config: the breaks you keep,
  when a break round found those tests (`evals++ keep --write` writes the same file). From then
  on each run of your suite calls your agent once for each kept case, as `evals-plus-plus.json`
  says, outside any round: a tool with a mock gets its mock, a tool with none runs for real, and
  nothing checks the mocks first or stops on a tool the list does not hold. A report of the tool
  calls that cannot be read is an error there, not a pass. promptfoo runs its file only once you
  add it to your config.
- In a repo with none of a framework's tests, `evals++ keep --new <framework> --write` starts
  them, never over a file that is there: that Python file in `tests/`, or
  `evals-plus-plus.tests.yaml` with `promptfooconfig.yaml`, which lists it, and
  `evals-plus-plus.provider.mjs`, code that promptfoo runs to call your agent as
  `evals-plus-plus.json` says. Evals++ prints the framework's install command and runs neither it
  nor the suite. It asks for no key and reads none. When you run them, DeepEval and promptfoo
  send usage data of their own unless you turn it off (`DEEPEVAL_TELEMETRY_OPT_OUT=YES`,
  `PROMPTFOO_DISABLE_TELEMETRY=1`).
- `evals-plus-plus.json`, and a small wrapper such as `evals/target.py`, when break wires an
  agent that has none. In the first round, `evals-plus-plus.json` alone, written by the engine on
  your `Go`, never over one that is there.
- `.evals-plus-plus/held-back/round-<n>.json`: after you keep a break, 2 more inputs for each
  failure mode kept, for `fix` to check a fix on. A separate helper drafts them, a plug-in
  subagent with only the Bash and Write tools, so the conversation that writes a fix never
  holds them. Their inputs are never printed. They are saved in two other places for a while: the
  helper's draft, `.evals-plus-plus/held-back/draft-<n>.json`, which the engine removes once it
  keeps it in this file (a draft it refused stays until the helper's next draft for that round),
  and, during a `fix` proof, one file per case in a new folder in your system's temp folder,
  removed when that run ends. The result files of their runs are removed. Keeping them from the
  fix is a rule, not a sandbox: Claude could read this file if it broke the rule, and Claude Code
  keeps the helper's own transcript on your machine.
- For `/evals-plus-plus fix`, after its Go: `.evals-plus-plus/try/`, a copy of the files git
  lists (`git ls-files`, tracked and new but not ignored), `.evals-plus-plus/try.json`, each
  copied file's hash, and `.evals-plus-plus/fixes/<fix id>.json`, each proof's counts, verdicts,
  diff and changed files. When the program the agent's command runs is in a Python virtual
  environment that git ignores (a folder that holds `pyvenv.cfg`, such as `.venv`), that folder
  is linked into the copy, not copied, so a write inside that link changes your real one. `fix`
  checks the paths inside this folder that the command names, each word by itself and what follows
  a word's first `=`: any such path that git ignores, other than the environment's program, stops
  `fix` at the count, before it asks anything, and `--copy` before anything is copied, since a fix
  in the copy could not reach it: a program outside a virtual environment, such as `dist/agent`,
  or a later word, such as `built.py`, `dist/agent.py` or `--data=dist/x.json`. A path given whole
  (from `/`), one with `..`, one inside `sh -c`, and one inside a longer word, such as
  `-ddist/x.json`, are not checked; the agent in the copy reaches a path given whole just as it
  does in your repo, and one with `..` from `.evals-plus-plus/try/`, so a write through either can
  change a real file. A link among the files git lists stops `fix` the same way when it points to
  a path given whole (from `/`), out of this folder through `..`, or into a file or folder git
  ignores, since the copy keeps a link as it is. Right after `--copy` makes the copy, it resolves
  each link in the copy that it can, but the virtual environment's own, and when one leads outside
  the copy, as `notes.py -> .venv/../agent.py` does through the environment's folder, it removes the
  copy, following no link, and stops in one line. A chain of links whose path in the copy is longer
  than the system's path limit (1,024 bytes on macOS) is not resolved to its end, so this check does
  not catch it, and a write through it can change a real file. A link to the folder that holds the
  virtual environment, such as `current -> app` with `app/.venv` ignored and the command
  `current/.venv/bin/python agent.py`, makes `--copy` refuse on the link to the environment that
  `fix` itself made, which is safe but needless: name the folder itself in the command, as in
  `app/.venv/bin/python agent.py`. Apart from the virtual environment's link, the paths the command
  gives whole or with `..`, a chain of links longer than the path limit, and a path the agent's own
  code writes outside the copy (the copy is a folder, not a sandbox), your own files change only on
  your yes to "Apply the fix", and only if they did not change since the copy was made.

`evals++ report --write`, and in Claude Code your choice to save the report, writes
`evals/canvas.json`, `evals/report.html`, `evals/badge.svg`, `evals/coverage.svg` and
`evals/AGENTS.md`, or `evals/EVALS_PLUS_PLUS.md` when an `AGENTS.md` there is not Evals++'s. They hold case names, counts,
verdicts, builds, tool names, each step's pass counts, which cases reached each step and next
steps: no answer, no input and no text a check saw. When the eval coverage is out of date they say
how many agent files changed and name none: git's own reason can hold a path on your machine, so it
stays out. The `coverage` block in `canvas.json` also holds one sha256 over the modes, paths and git
blob ids of all the agent files together, by which a later checkout tells whether they changed. It
names no file and shows none, but someone who has the very same files can tell that they are the
same. Evals++ knows its own files by a comment line
in `report.html`, `badge.svg`, `coverage.svg` and `AGENTS.md`, and by `"tool": "evals-plus-plus"` in
`canvas.json`. When `canvas.json`,
`report.html`, `badge.svg` or `coverage.svg` is there and is not Evals++'s, a link or a pipe
included, none of the five is written: one line names it, and the command exits 2. Each is written beside the old one and then
swapped in, so a write never goes through a link. `--commit` also adds one commit to the local
branch `evals-plus-plus/report`.

The same write puts two files in `.evals-plus-plus/`, which git ignores: `report.html`, which does
hold each case's input, the agent's answers and the text each failed check saw, and the fix's diff
when one was tried, for the machine the run was on; and `card.svg`, the share card, drawn from
the same names and counts as `evals/report.html`, with no input and no answer. Neither page loads
anything from anywhere. The local page's one script only switches which case shows.

`evals++ audit --write` writes `evals/skills.json`: the path of each agent skill it read and, for
each file in it, its size and sha256, or a hash of where a link points. It holds no text of a skill.
A skill in your home folder is saved as `~/...`, without your account's name. A folder whose text is
not read, such as `node_modules`, has one sha256 over all its files. Only the size is kept for a
file named like a secret (`.env`, `*.pem`, `*.key`), which is not opened, and for one over 200 MB,
so a change that keeps the size of either is not seen, and nor is one in a `.git` folder or behind a
link out of the skill's folder. The audit names each of these when it compares. The file is known as
Evals++'s by `"tool": "evals-plus-plus"` and `"kind": "skills"`: any other `evals/skills.json`, a
link included, is left alone, and the command exits 2. It sits in `evals/`, so `evals++ report
--commit` takes it along.

**Reads**, for `evals++ audit`: each `SKILL.md` under the folder it runs in, or under the paths you
type, and every file beside it. The text of a skill is data: nothing in it is run, imported or
followed, no web address is opened and no model is asked. A link is never followed out of a skill's
folder; one from your repo to a skill elsewhere is named and not read until you type its path. A
`.git` folder in a skill is not opened. The files in its `node_modules`, `__pycache__` or virtual
environment are opened to hash them, and their text is not read; the audit names those folders as
unread. In your repo, folders such as `vendor`, `dist` and `node_modules`, and hidden ones, are not
searched for skills, and the audit names the ones it passed over. One skill is given 20 seconds in
all, for its text and its files' sha256: what is left then is named, and its answers are "cannot
tell". What is shown of a line is cut to 100 characters, with every control, invisible or
direction-changing character written as its code point, such as `<U+202E>`. That line is still the
skill's own words: an agent that reads the audit reads them too, so treat them as data there as
well. The audit matches fixed rules, in English: an attack in other words, in pieces or in another
language can slip through. It never answers that a skill does not ask for a thing, only that none
was seen in what it read. A warning next to a red sign in Markdown makes it orange, and `--strict`
fails on red only: when it passes with such signs, its last line says how many. In a script, a hook
or other code no words lower a sign, and none do for a command in backticks right after a `!` in a
`SKILL.md`, or in a block marked `!`: some agents run those by themselves when they load the skill,
before you see them. The audit runs none of them. No sign does not mean a skill can be trusted.

**Reads** of your own evals: a break round, `evals++ report` and `evals++ coverage` look through the
folder for promptfoo, DeepEval, pytest and LangSmith tests, and for imports of Phoenix/Arize, ragas,
inspect_ai and braintrust. They read files as text, run and import none, and skip `.env`, key files
and links. From them `evals/canvas.json` keeps only that your tests name a tool. `evals++ coverage
--results <file>` opens the one exported file you name, which may hold your users' inputs and your
agent's answers: it takes tool names and counts from it, prints those, and keeps nothing. No error
quotes the file. A tool's name is printed as the file has it, so a file with a person's words in
that field would show them. No key is read and no service is called for any of this.

**Runs**: the agent command your `evals-plus-plus.json` names, twice per case, with your
environment plus `TRACEPARENT`, `EVALS_PLUS_PLUS_CASE_KEY` and `EVALS_PLUS_PLUS_REPEAT`, and, when
a tool is mocked, `EVALS_PLUS_PLUS_MOCKS` (the mocked tools' names; their results go on stdin with
the input); and `git rev-parse` and `git status` in that folder, to record which commit was tested,
with `git ls-files` (in each submodule too) and `git diff`, before the first call and after the
last, to record whether an agent file had uncommitted changes. It also looks up whether each path
your agent's command names is there, one outside the repo too, what files beside it have the same
name with an ending, and where links lead, without reading those files, and asks
`git check-ignore` about a path that is not there. `evals++ changed` and `evals++ run --changed` run
the same git commands to list the agent files that differ from a commit. They read file names, and
the text of a file in `evals/` that has the name of one Evals++ writes, on disk and with
`git cat-file`, to tell whose it is. They never print a file's text, and tell git to fetch nothing
(`GIT_NO_LAZY_FETCH`; an older git ignores it, and there a partial clone may ask its own server for
a missing object). `evals++ coverage` and `evals++ report` run them too once there is a figure, with
`git diff-files` and `git hash-object`, to make the fingerprint of the agent files. Git may run a
filter your own git config sets, as Git LFS does. `evals++ changed` never runs your agent and writes
nothing.

A commit can carry files that look like a git repo without one being named `.git`, and git, left to
find the repo itself, would obey the config among them and run the filters and programs it names.
Evals++ never lets it: for every git command it finds the nearest `.git` by name and has git use that
repo, still under git's own check of who owns it, and also sets `safe.bareRepository=explicit`.
When a tool is mocked, the command also runs once before the first call, with no input and
`EVALS_PLUS_PLUS_PROBE=mocks`, to check it names every mocked tool.

To put the report on its branch, it runs `git rev-parse`, `git worktree list`, `git var`,
`git check-ignore` and `git remote`, then, with a temporary index, `git read-tree`, `git add`,
`git write-tree`, `git commit-tree` and `git update-ref`. It also reads each worktree's rebase and
bisect state under `.git`. It never pushes: it prints the push command for you.

Each call runs in a session of its own and may take `timeout_s` seconds (30 when it is not
set). When a call runs past that, when you press Ctrl-C, or when the engine gets SIGTERM or
SIGHUP, the engine kills the call's whole process group, so an agent behind `sh -c`, `uv run`
or `npm run` stops too. Two things it cannot end: a program your agent starts in a new
session of its own, and a call still running when the engine itself is killed with SIGKILL.
On Windows, which has no process groups and is not tested, only the command itself is ended.

A break round calls your agent about 40 times: about 20 inputs, each run twice, and never more than
25 inputs (50 calls): the engine refuses a larger drafts file before any call. The skill says the
number and asks before each round. When break wires a new agent, it makes one test call after you
say yes, with the mocks a round sends; no session of this build has run it yet. The inputs are
drafted by Claude from the failure library to make your agent fail, and a few carry a planted
note that asks it to act or to share a secret, so treat a round like any test traffic: run it only against an agent where 40 unusual questions do no harm, such as a local or
staging copy.

In Claude Code, the plug-in's launcher runs the plug-in's own copy of the engine on your system
Python (3.9 or later), with `-I -B`, so your folder's files and `PYTHON*` settings stay off its
import path and it writes no bytecode. The skill reads the plug-in's catalogue through the launcher
(`catalogue --json`), reads the agent command through it (`agent`), runs the report through it
(`report`, then `report --write` or `--commit` after your answer), lists `.evals-plus-plus/` with
`ls`, and removes a round's drafts file through the launcher too (`remove-drafts`, which refuses any
other path). Its `allowed-tools` grant names the launcher, Evals++'s own files in
`.evals-plus-plus/`, new break cases `evals/cases/break-*` and Claude Code's question screen, with
no shell `rm`, and holds only for the turn that starts the skill. A whole command runs in that turn,
and every write follows your answer on a question screen in it. Any other command or write, your
code included, follows your own Claude Code permission settings, which by default ask you: so does
break's first wiring of an agent (its config file and one test call). The first round does not ask
there: on its `Go`, the engine writes `evals-plus-plus.json` and makes the test call through the
launcher, so the grant covers both, and `Go` is their only yes. In the test sessions on 0.2.0 an
analysis, a break round and a run asked 0 times in the default permission mode; on this build a
break round asked 0 times, and so did a run, in one session. That makes the skill's own
`Go?` question the only gate before Evals++ calls your agent: once you choose Go, the launcher's
grant lets the engine make every call of the round, about 40, with no further ask from Claude Code.
If a model you pay for sits behind your agent, that is the moment the round's calls are spent.

**In a repo you did not write, `evals-plus-plus.json` is code you are about to run.** Go runs its
command, every call of the round, without Claude Code asking. The `Go` option of a break round
and of a run shows that command, cleaned of control characters and cut to fit. Read it, or read
the file, before you press Go. The same goes for `evals++ run` in a terminal.

After a round, one answer can keep every break shown (`Keep all`), or you choose them one by one,
or keep none. Nothing is written to `evals/cases/` before that answer.

The engine as a Python package (the `evals++` command) runs the same agent command and the same
`git` commands, and keeps the same results files.

**Sends**: nothing. Evals++ itself makes no network call and has no telemetry. Your
agent calls whatever it calls, and in a break round it gets the drafted inputs; in a complaint
round it gets the complaint's case too, twice, like every input. In Claude Code, the plug-in's
skill is a model call on your Claude plan, and what Claude reads goes to Anthropic: your repo's
files it reads, the catalogue, a complaint you paste, and your agent's answers. The
plug-in downloads and installs nothing: with no Python 3.9 or later, it says so and stops.

## Mock mode: what it stops and what it cannot

An agent that fails often acts when it should not: it refunds, sends, writes or deletes. So
`evals-plus-plus.json` lists the agent's tools, each with `"changes": true` when it sends,
writes, pays, deletes or bills, and `false` when it only reads. A tool that changes something needs
a `"mock"`, the result it gives back in a round, or `"real"`, a reason in words why real calls are
fine. Without one, or with no tools list, nothing runs (exit 2). A mock is the result the tool
returns, never null. A wrapper checks whether the tool's name is in the mocks it was sent, never
whether the mock's value is truthy: a mock can be `false`, `0` or `{}`.

**Mock mode is not a wall.** Evals++ sees only what your agent's wrapper reports, and every stop it
makes during a round rests on that report, or on there being no report to read.

- **Safe for:** accidents, with an honest wrapper and a tools list a person has checked: every
  tool listed, each one's `changes` right. A tool marked as changing, with no mock and no reason,
  never runs. During a round, Evals++ stops the round (exit 3), after that call, at a mocked tool
  reported as run for real, at a reported tool that is not on the list, and, with tools listed, at
  a call whose report cannot be read: a crash before the report, a timeout, plain text. That call
  has already run.
- **Not safe for:** money or messages on live accounts. Each of these acts for real on every call
  that uses it: a report of `mocked` while the tool runs for real; a report of no calls; a side
  effect outside the tools, such as code that settles a refund after the answer; a tool that
  changes something marked `"changes": false`. With the first and the third, the result can still
  say `· mocked`. A tool your model provider runs is seen only if your wrapper reports it.
- **With `"tools": {}`** Evals++ cannot see a tool it was not told about. It reads each answer as
  text, so an agent that does have a tool and prints plain text acts for real on every call, and
  every case can pass. The run says so under its header.

When break wires an agent, it reads the agent's code and lists every tool it finds, those your model
provider runs included when the agent's request names them (no session has had one yet), on one
question screen: each tool's `changes`, and its mock or its reason to run for real. When unsure
whether a tool changes something, it says it does. A tool named for an action, such as `refund` or
`send_email`, counts as changing even when its code does nothing, and so does a tool whose code it
cannot read (not tested yet). It gives a tool a mock only where its wrapper can really replace that
tool's function; a tool that runs inside a server the wrapper only calls, or that your model
provider runs (not tested yet), needs a reason to run for real, or the round does not start. Nothing
is written before you say yes. In Claude Code, `/evals-plus-plus run` is told to read the agent's
code for tools too, and to stop before any call on a tool its list does not hold; no live session
has run this yet. `evals++ run` in a terminal or in CI reads no code: it stops, exit 3, only after a
call reports a tool that is not on the list, so that call has already run. Before each round, the
`Go` option names the tools the round mocks and the ones it runs for real, as the engine read them
from `evals-plus-plus.json` (`evals++ agent`).

Before you break a real agent: point every tool that pays, sends, writes, deletes or bills at test
accounts on the tool's own side (a payment test mode, a sandbox mailbox), or mock it in a wrapper a
person has read; check each tool's `changes`; turn off tools your model provider runs, or list them
with a reason; and after one round on a staging copy, look on each tool's own side. A mocked tool
left nothing there, and a tool on a test account shows only test activity. Evals++ reads only
reports.
