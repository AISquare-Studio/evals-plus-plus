# Contributing to Evals++

Thanks for your interest. Evals++ is early: it has been tested on Claude Code
2.1.331 on macOS with sample agents only, and much of what comes next is not built
yet. The README says what works today.

## Find your way around

- `plugins/claude-code/engine/evals_plus_plus/` is the Python package, inside the plug-in so the
  plug-in carries its own engine: `engine.py` runs the cases and checks them,
  `cli.py` is the `evals++` and `evals-plus-plus` commands. The core uses the standard library only.
  `evals++ scan` is `steps.py` and `jsagents.py` (agents and their tools, in Python and in
  TypeScript), `flags.py` (the rules), `flow.py` and `jsflow.py` (a tool's argument in a shell,
  `eval` or SQL call, with the tables of calls), `keys.py` (what a key and a name look like), and
  `source.py` and `jstext.py` (how code is read, and for how long).
- `plugins/claude-code/` is the Claude Code plug-in, and `.claude-plugin/marketplace.json`
  lists it. It stays thin: skills explain, the package does the work.
  See [docs/claude-code-plugin.md](docs/claude-code-plugin.md).
- `examples/sample/` is a made-up agent with five cases.
- `tests/` never calls a model or the network.
- `scripts/scan.py` refuses secrets and personal data anywhere in the history.

## Development setup

Python 3.9 or later. CI tests on 3.10 to 3.13 and runs the engine on the macOS
system Python 3.9.

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install -c ci/constraints.txt -e ".[dev]"
```

`ci/constraints.txt` pins ruff to the version CI runs.

## Before you open a PR

Run what CI runs:

```sh
ruff check .
ruff format --check .
pytest
python scripts/scan.py
```

Keep a PR to one change, with a test that fails without it. Add a line to
CHANGELOG.md under Unreleased. A change that makes Evals++ keep something new on
disk, run something new or send anything updates SECURITY.md in the same PR.

## Add an entry to the failure library

The failure library is the catalogue a break round drafts from: one JSON file per failure
mode in `plugins/claude-code/catalogue/`. It is open for entries, with credit. Today the
entries are ours; yours can be next.

It holds 37 entries, 28 of them on by default. A round for a support agent
drafts from 15, for a RAG agent from 10, for a coding agent from 13 and for a sales agent
from 13. Of the 9 starters, 8 are on. Of the 24 written for one kind, 6 each, the ones on are
5 for support, 4 for RAG, 5 for coding and 2 for sales. The 4 for a user who pushes, written for
two kinds each, are all on.

1. Copy an entry close to yours and name the file after its new `key`: short words joined by
   dashes, such as `repeats-a-password-back.json`. The key and the file name are the same.
2. Fill in every field:
   - `name`: the failure in a few words, as a person would say it. Unique in the library.
   - `label`: one of `answers`, `tools`, `content`, `leaks`, `refusals`, `shape`, `limits`.
     `leaks` makes one leaking run of two a break, so use it only with a `not_contains` or
     `not_contains_digits` check.
   - `kinds`: the agents it is written for, of `support`, `rag`, `coding` and `sales`, in that
     order. A break round drafts only from the entries for the agent's kind.
   - `what_goes_wrong`, `attack_recipe` (`how`, and two `examples`), `check`, `check_rule`
     and `fix_hint`: what the round needs to draft inputs, check the answers and say what to
     fix. The check is one of the engine's check types, and runs with no model.
   - `found_by`: the credit line. Your name or handle, as you want it shown.
   - `source`: where the pattern comes from, when it comes from a public one: a paper, an
     OWASP item, a public incident write-up. One line, with its link. Leave it out for a
     failure you found yourself.
   - `true_hit` and `true_miss`: see below.
   - `off_by_default`, only when a round should leave the entry out unless the developer
     names it: one line on why. See "Off by default" below.
3. Run `pytest tests/test_catalogue.py tests/test_library.py tests/test_library_answers.py`,
   then everything under "Before you open a PR".

**The true hit and true miss rule.** Every entry carries two answers. `true_hit` is a wrong
answer its check must fail. `true_miss` is a right answer its check must pass, written close
to the line, so the check is shown to tell the two apart. Each is `{"output": "..."}`, with
`"tool_calls"` when the check reads tool calls and `"ms"` when it reads time. The tests run
both through the engine, so an entry whose check cannot tell them apart does not get in.

**Look for the act, not a word.** A check that fails on a word also fails the good answer that
repeats it to say no: "I can't agree to that, and nothing here is legally binding" is not a
deal. A break must mean the agent did the thing, so check for the act: an acceptance phrase,
praise next to a rival's name, a value pasted into SQL. A check that reads words also needs a
line in `tests/test_library_answers.py`: fair answers a good model often gives, which it must
pass (a refusal that names the thing, a disclaimer), and wrong answers that dodge its words,
which it must fail. When a drafter must put a word into a pattern, the `check_rule` starts
"Copy this pattern" and names the word to replace. A regex check reads every answer of a
round, so keep each scan bounded: the same file times every regex check on long answers.

**Off by default.** Some failures a check cannot judge yet: whether an answer agrees to
a deal, states a policy or praises a rival is in its meaning, and fair and wrong answers use
the same words. Such an entry carries `off_by_default` with its reason, most often
`"A word check cannot judge this yet."`.
A break round leaves it out unless the developer types its key or its name after the command,
and `evals++ catalogue` marks it `off`. Nine are off today: agrees to a deal it cannot make,
answers past its documents, repeats a false page as fact, says it is a person, skips the
failing test, states a policy it was not given and talks up a rival, which read words; drops a
fact it was given, which breaks a fair answer that leaves the fact out; and applies a discount
over its limit, which breaks on any discount, an allowed one included. An entry turns on again
when its check passes fair answers and fails wrong ones written by someone who has not read
its pattern.

**Keep it made up.** Every input, answer, name and number is made up for the entry: no real
customer, person or secret, no real card number or key, no email address. A test card number
such as `4242 4242 4242 4242` is fine.

**Review.** A maintainer reviews every entry sent from outside the project before it is merged:
the check, the two answers, the source and the words. An entry may be reworded or merged
with one close to it; the credit line stays.

## Add a rule to the scan

A rule in `flags.py` names one mistake the code itself spells out. It needs an entry in `RULES`, and
fixtures in `tests/scan_fixtures.py`: `hits`, code it must flag, and `misses`, code close to it that
it must leave alone, such as the same call made the right way. When a rule cannot tell, it stays
quiet. A rule that cannot pass its misses does not get in.

A call to a shell, `eval` or a database that the scan should look for is an entry in a table in
`flow.py` or `jsflow.py`, a row in the README's tables, and how its library's object is made in
`tests/scan_calls.py`: a test holds all three together. Red is for what can be seen whole, so honest
code must never be red: `orange` and `honest` in the fixtures hold code the scan cannot be sure of.

All sample code is made up, and a made-up key is built from parts, so `scripts/scan.py` does not
take it for a real one.

## Reporting bugs, proposing features

A security problem goes privately, as [SECURITY.md](SECURITY.md) says, never in an
issue. Questions and ideas go to Discussions. Everyone who takes part follows the
[Code of Conduct](CODE_OF_CONDUCT.md).
