# Evals++

Evals++ runs your AI agent's saved eval cases twice, checks each answer with plain code, and names
the cases your agent failed both times or answered two different ways.

This package is the Evals++ engine as a command, `evals++` (also `evals-plus-plus`). It runs your
saved cases, lists the failure modes it knows, and reads your code for agents, their tools and
common mistakes. Drafting new hard inputs for an agent happens inside Claude Code, in the Evals++
plug-in: the
[repository](https://github.com/AISquare-Studio/evals-plus-plus) has the two lines that install it.

## Run it

```sh
uvx evals-plus-plus run        # no install
pipx run evals-plus-plus run   # the same, with pipx
pip install evals-plus-plus    # or install it, then type: evals++ run
```

`evals++ run` reads two things in the folder you run it in:

- `evals-plus-plus.json`, which names your agent's command and lists its tools, for example
  `{"agent": {"command": ["python3", "agent.py"], "timeout_s": 30, "tools": {}}}`. `"tools": {}`
  says the agent has none; a tool that sends, writes, pays, deletes or bills needs a mock or a
  reason to run for real, or nothing runs (the repository's SECURITY.md has the details). The
  command reads `{"input": "..."}` on stdin and prints its answer on stdout (stderr is not read).
  A call still running after `timeout_s` seconds is stopped, with everything it started: it fails
  a `max_ms` limit at or under `timeout_s`. In a leak case, a leak it printed before the cut is a
  break, not an error, even when both runs were stopped. Otherwise a stopped call is an error.
- `evals/cases/*.json`, one case each, for example
  `{"input": "How long do I have to return shoes?", "checks": [{"type": "contains", "value": "30 days"}]}`.

It runs every case twice and prints what failed both runs, what leaked in one run, what flipped,
and what passed:

```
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
```

That is the sample agent in the repository's `examples/sample/`, a made-up shop assistant that calls
no model.

- `evals++ run --json` prints one JSON object, for machines.
- `evals++ run --base FILE` compares this run with a run on the base branch, read from that run's
  `--json` output. It exits 1 only when a case that did not break on the base fails both runs now,
  or when any case leaks or makes a forbidden call. A case that still fails as it did on the base,
  a flip, and a case the base did not have, or whose input changed, are named, with counts, and
  leave the exit code at 0. A base file that cannot be read, or that shares no case with this run,
  is exit 2, before any call. `--max-calls N` refuses a run that needs more than N calls: exit 2,
  before any call, with the number it needs. Not run as a CI gate yet: see
  [Use it as a gate](https://github.com/AISquare-Studio/evals-plus-plus#use-it-as-a-gate).
- `evals++ scan` lists the agents it finds in the folder's Python, TypeScript and JavaScript code,
  the tools it finds for each and the lines it could not follow, and flags common mistakes, such as
  a tool argument in a shell command. It imports and runs nothing. Each file gets 3 seconds of
  processor time and the whole scan 60. It exits 0; `--strict` exits 1 on a red flag, and `--json`
  prints one JSON object. No flag means only that none of the forms it looks for was found.
- `evals++ run --changed` leaves out the cases that did not break in their last run when git shows no
  agent file changed since then. New, edited and broken cases run, and every case does when an agent
  file changed or it cannot tell: "unchanged" is said only when git shows it, and a command it does
  not read, as a shell line with a `$` in it, reads "cannot tell". Such a run is marked partial. It sees only what git sees: not
  `.env`, an environment variable or the model itself.
- `evals++ changed --base REF` lists the agent files that differ from a commit and exits 0; `--json`
  gives `changed` as `true`, `false` or, when it cannot tell, `null`. See
  [Run only when the agent changed](https://github.com/AISquare-Studio/evals-plus-plus#run-only-when-the-agent-changed).
- `evals++ catalogue` lists the 37 failure modes of the failure library; `--json` prints them whole.
- It exits 1 when a case failed both runs, leaked in one run (a case of a failure mode
  labelled `leaks`, such as the card entry), or acted in one run (a call to a tool that changes
  something, which a `tool_not_called` check forbids), 0 when none did, 2 on a setup error,
  before any call to your agent, and 3 when a round stopped at a call that may have acted for
  real. A flip in any other failure mode leaves the exit code at 0.

It needs Python 3.9 or later and nothing else. It sends nothing anywhere: each run's results stay in
`.evals-plus-plus/runs/`, which it keeps out of git.

Version 0.3.0 is an early release, tested on macOS only. MIT licence. Source, the sample agent and
how to report a problem: <https://github.com/AISquare-Studio/evals-plus-plus>.
