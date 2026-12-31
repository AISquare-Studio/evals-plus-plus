"""The steps of the GitHub Action in action.yml, which runs `evals++ coverage --check` in CI.

`check` reads the saved coverage and says what it found in the log, the job summary and the step's
outputs; `run` runs the saved cases, when the workflow asks for it; `verdict` fails the job when the
check failed. The engine comes from the same checkout as this file. Standard library only.

Every name here can come from a pull request: a tool, a case, a file. So a name reaches the summary
only through `code`, the log only through `flat` and `quoted`, and an output never: those hold
whole numbers and words from the lists below.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import subprocess
import sys
import unicodedata
from pathlib import Path

LAUNCHER = Path(__file__).resolve().parent.parent / "plugins/claude-code/scripts/evals-plus-plus"
# The files a step talks to the runner through. The agent is not told of them.
RUNNER_FILES = (
    "GITHUB_ENV",
    "GITHUB_OUTPUT",
    "GITHUB_PATH",
    "GITHUB_STATE",
    "GITHUB_STEP_SUMMARY",
)
# The `state` output, worst first: the first that holds is the one it says.
STATES = {"broken": "a step broke", "out-of-date": "out of date", "below-min": "below the minimum"}
OK, NOTHING = "ok", "nothing-to-read"
RAN = {
    0: "The saved cases were run, and none broke.",
    1: "The saved cases were run, and one or more broke: the step's log names them.",
    2: "The saved cases were not run: the step's log says why.",
    3: "The run stopped at a call that may have acted for real: the step's log names it.",
}
# The summary lists at most this many names of a kind, each cut to this many characters.
NAMED, LONGEST = 20, 120


class Wrong(Exception):
    """An input the action does not take."""


def flat(text: object) -> str:
    """`text` on one line, with nothing in it that moves the cursor or turns the text around."""
    odd = ("Cc", "Cf", "Cs", "Zl", "Zp")
    return "".join(" " if unicodedata.category(c) in odd else c for c in str(text)).strip()


def code(text: object, most: int = LONGEST) -> str:
    """`text` as Markdown code, whatever is in it: on one line, inside more backticks than it holds
    in a row, so that none of it is read as Markdown, HTML, a link or a mention."""
    line = flat(text)
    line = line[:most] + "..." if len(line) > most else line
    fence = "`" * (max(map(len, re.findall("`+", line)), default=0) + 1)
    return f"{fence} {line} {fence}" if line else "(no name)"


def listed(names: list) -> str:
    more = f" and {len(names) - NAMED} more" if len(names) > NAMED else ""
    return ", ".join(map(code, names[:NAMED])) + more


def quoted(show) -> None:
    """Whatever `show` prints, with the runner told to read no command in it."""
    token = secrets.token_hex(16)
    print(f"::stop-commands::{token}", flush=True)
    try:
        show()
    finally:
        print(f"\n::{token}::", flush=True)


def engine(*args: str) -> tuple[int, dict]:
    """An engine command's exit code and the JSON it printed, {} when it printed none."""
    done = subprocess.run(
        ["sh", str(LAUNCHER), *args, "--json"], cwd=folder(), capture_output=True, text=True
    )
    try:
        said = json.loads(done.stdout)
    except ValueError:
        said = None
    if not isinstance(said, dict):
        said = {"reason": done.stderr.strip()}
    return done.returncode, said


def folder() -> str:
    return os.environ.get("EVALS_FOLDER") or "."


def _number(name: str, value: str, most: int | None = None) -> str:
    if not re.fullmatch("[0-9]{1,9}", value) or (most is not None and int(value) > most):
        upto = "" if most is None else f" from 0 to {most}"
        raise Wrong(f"{name} takes a whole number{upto}")
    return str(int(value))


def inputs() -> dict:
    """The action's inputs, refused before anything runs when one is not what it takes."""
    env = os.environ
    least, calls = (env.get(k, "").strip() for k in ("EVALS_MIN", "EVALS_MAX_CALLS"))
    # As it is given: the step that runs the cases starts on the word "true" alone.
    run = env.get("EVALS_RUN", "")
    if not os.path.isfile(os.path.join(folder(), "evals-plus-plus.json")):
        raise Wrong("folder needs the folder that holds evals-plus-plus.json")
    if run not in ("", "true", "false"):
        raise Wrong("run takes true or false")
    if run == "true" and not calls:
        raise Wrong("run: true needs max-calls, the most calls to your agent that it may make")
    return {
        "min": _number("min", least, 100) if least else "",
        "max_calls": _number("max-calls", calls) if calls else "",
        "run": run == "true",
        "base": env.get("EVALS_BASE", "").strip(),
    }


def write(name: str, text: str) -> None:
    """Add `text` to one of the runner's files; outside a runner there is none."""
    if os.environ.get(name):
        with open(os.environ[name], "a", encoding="utf-8", errors="replace") as f:
            f.write(text)


def changed(base: str) -> tuple[str, list, str]:
    """Whether an agent file differs from `base`: true, false or unknown, then the files and why."""
    if not base:
        return "unknown", [], "there is no base commit to compare with"
    _, said = engine("changed", "--base", base)
    files = said.get("files") if isinstance(said.get("files"), list) else []
    word = {True: "true", False: "false"}.get(said.get("changed"), "unknown")
    return word, files, str(said.get("why") or said.get("reason") or "")


def summary(exit_code: int, said: dict, given: dict, since: tuple[str, list, str]) -> str:
    """The job summary: the figure, what is stale or broken, the steps not covered, then what
    changed in the agent."""
    out = []
    if exit_code not in (0, 1):
        out += ["### Eval coverage: nothing to check", "", code(said.get("reason", ""), 400)]
    else:
        figure = f"{int(said['covered'])} of {int(said['steps'])} steps ({int(said['percent'])}%)"
        kinds = [r["kind"] for r in said["reasons"]]
        verdict = ", ".join(words for kind, words in STATES.items() if kind in kinds)
        out += [
            f"### Eval coverage: {figure}",
            "",
            f"**Fails:** {verdict}." if verdict else "Holds.",
        ]
        if said["reasons"] or said["not_covered"]:
            out.append("")
        for reason in said["reasons"][:NAMED]:
            out.append(f"- {STATES[reason['kind']].capitalize()}: {code(reason['text'], 400)}")
        if len(said["reasons"]) > NAMED:
            out.append(f"- and {len(said['reasons']) - NAMED} more, in the step's log")
        gaps = said["not_covered"]
        if gaps:
            out.append(f"- Not covered ({len(gaps)}): {listed(gaps)}")
    word, files, why = since
    out.append("")
    if word == "true":
        out.append(f"Agent files changed since the base ({len(files)}): {listed(files)}.")
    elif word == "false":
        out.append("No agent file changed since the base.")
    else:
        out.append(f"Whether an agent file changed since the base is not known: {code(why, 400)}.")
    if given["run"] and word == "false":
        out.append("So the saved cases were not run.")
    if exit_code in (0, 1):
        out += [
            "",
            "The figure is read from the committed `evals/canvas.json`, with no call to the agent.",
        ]
    out.append("")
    return "\n".join(out)


def check() -> int:
    given = inputs()
    exit_code, said = engine(
        "coverage", "--check", *(["--min", given["min"]] if given["min"] else [])
    )
    read = exit_code in (0, 1)
    kinds = [r["kind"] for r in said["reasons"]] if read else []
    state = next((s for s in STATES if s in kinds), OK) if read else NOTHING
    since = changed(given["base"])
    outputs = {k: int(said[k]) if read else "" for k in ("percent", "covered", "steps")}
    outputs.update(state=state, changed=since[0], exit=exit_code if read else 2)
    write("GITHUB_OUTPUT", "".join(f"{k}={v}\n" for k, v in outputs.items()))
    write("GITHUB_STEP_SUMMARY", summary(exit_code, said, given, since))

    def show() -> None:
        if not read:
            print(flat(said.get("reason", "")))
            return
        print(f"Eval coverage: {said['covered']} of {said['steps']} steps ({said['percent']}%)")
        for reason in said["reasons"]:
            print(f"  {reason['kind']}: {flat(reason['text'])}")
        for name in said["not_covered"]:
            print(f"  not covered: {flat(name)}")
        print(f"Agent files changed since the base: {since[0]}. {flat(since[2])}")

    quoted(show)
    return 0


def run() -> int:
    """Run the saved cases, each twice, with no more calls than the workflow allows."""
    given = inputs()
    env = {k: v for k, v in os.environ.items() if k not in RUNNER_FILES}
    args = ["sh", str(LAUNCHER), "run", "--no-color", "--max-calls", given["max_calls"]]
    codes = []
    quoted(lambda: codes.append(subprocess.run(args, cwd=folder(), env=env).returncode))
    said = RAN.get(
        codes[0], "The run of the saved cases did not end as it should: the step's log says more."
    )
    write("GITHUB_STEP_SUMMARY", f"\n{said}\n")
    return codes[0]


def verdict() -> int:
    """The check's own exit code, once the saved cases have had their run."""
    exit_code, state = os.environ.get("EVALS_EXIT"), os.environ.get("EVALS_STATE")
    if exit_code == "0" and state == OK:
        return 0
    said = STATES.get(state or "", "nothing to check")
    print(f"::error title=Eval coverage::{said}. The job summary says more.")
    return 1 if exit_code == "1" else 2


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")
    try:
        sys.exit({"check": check, "run": run, "verdict": verdict}[sys.argv[1]]())
    except Wrong as wrong:
        print(f"::error title=Eval coverage::{wrong}.")
        sys.exit(2)
