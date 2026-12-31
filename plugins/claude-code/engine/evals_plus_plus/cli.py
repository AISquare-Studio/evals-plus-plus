"""The `evals++` and `evals-plus-plus` commands."""

from __future__ import annotations

import contextlib
import os
import re
import sys
from pathlib import Path

from evals_plus_plus import __version__ as VERSION
from evals_plus_plus import coverage, fix, save, screens
from evals_plus_plus.canvas import report
from evals_plus_plus.engine import agent_command, catalogue, remove_drafts, run, say
from evals_plus_plus.look import Look

FLAGS = {
    "run": {
        "--cases",
        "--json",
        "--no-color",
        "--exit-zero",
        "--base",
        "--max-calls",
        "--changed",
    },
    "changed": {"--base", "--json", "--no-color"},
    "catalogue": {"--json", "--no-color"},
    "report": {"--json", "--no-color", "--write", "--commit", "--run", "--badge"},
    "coverage": {"--json", "--no-color", "--results", "--check", "--min"},
}


def _refuse(message: str, no_color: bool) -> int:
    look = Look.for_stream(sys.stderr, no_color=no_color)
    hint = "evals++ --help lists what it takes. Exit 2."
    say(screens.error(look, message + " Nothing ran.", hint), sys.stderr)
    return 2


def _keep(args: list[str], no_color: bool) -> int:
    """`evals++ keep <drafts file> <case> ... [--to <kind> | --new <kind>] [--write]`."""
    from evals_plus_plus import suites, theirs

    kinds = ", ".join(suites.KINDS)
    write, to, new, words = False, None, None, []
    while args:
        word = args.pop(0)
        if word == "--write":
            write = True
        elif word == "--to":
            if not args or args[0] not in suites.KINDS:
                return _refuse(f"--to needs one of: {kinds}.", no_color)
            to = args.pop(0)
        elif word == "--new":
            # One framework: a second name right after it is a second choice, not a case.
            named = args[:1] + [a for a in args[1:2] if a in suites.KINDS]
            if new or len(named) != 1 or named[0] not in suites.KINDS:
                return save.refuse(f"--new takes one of: {kinds}. Nothing ran.", no_color)
            new = args.pop(0)
        elif word.startswith("--"):
            return _refuse(f"evals++ keep does not take {word!r}.", no_color)
        else:
            words.append(word)
    if new and to:
        return save.refuse("--new and --to do not go together. Nothing ran.", no_color)
    if len(words) < 2:
        said = "evals++ keep takes a drafts file, or evals/cases, and the cases to keep."
        return _refuse(said, no_color)
    return theirs.keep(words[0], words[1:], to, write, no_color, new)


def main() -> int:
    """Ctrl-C outside a run, or a reader that closes the pipe, ends quietly: never a traceback."""
    try:
        return _main()
    except KeyboardInterrupt:
        say(screens.stopped(Look.for_stream(sys.stderr), None, None), sys.stderr)
        return 130
    except BrokenPipeError:
        # Every print goes through `say`, which keeps the real exit code; this is a last resort.
        for stream in (sys.stdout, sys.stderr):
            with contextlib.suppress(OSError, ValueError):
                os.dup2(os.open(os.devnull, os.O_WRONLY), stream.fileno())
        return 141


def _main() -> int:
    for stream in (sys.stdout, sys.stderr):
        # Agent text a stream cannot encode prints as a mark, never as a traceback.
        with contextlib.suppress(AttributeError, ValueError):
            stream.reconfigure(errors="replace")
    args = sys.argv[1:]
    no_color = "--no-color" in args
    if not args or args == ["--no-color"]:
        look = Look.for_stream(sys.stderr, no_color=no_color)
        say(screens.help_screen(look, VERSION), sys.stderr)
        return 2
    if args[0] in ("--help", "-h"):
        say(screens.help_screen(Look.for_stream(sys.stdout, no_color=no_color), VERSION))
        return 0
    if args[0] == "--version":
        say(f"Evals++ {VERSION}")
        return 0
    command, rest = args[0], args[1:]
    if command == "remove-drafts":
        # The skill's own step, so it is not on the help screen.
        files = [a for a in rest if a != "--no-color"]
        if len(files) != 1 or files[0].startswith("--"):
            return _refuse("evals++ remove-drafts takes one drafts file.", no_color)
        return remove_drafts(files[0], no_color)
    if command == "agent":
        # The skill's own step before its Go question, so it is not on the help screen either.
        if [a for a in rest if a != "--no-color"]:
            return _refuse("evals++ agent takes nothing after it.", no_color)
        return agent_command(no_color)
    if command == "first":
        # The first round's one question, so it is not on the help screen.
        from evals_plus_plus.first import first

        return first([a for a in rest if a != "--no-color"], no_color)
    if command == "wire":
        # The first round's write of evals-plus-plus.json, on its one Go.
        from evals_plus_plus.first import wire

        return wire([a for a in rest if a != "--no-color"], no_color)
    if command == "test-call":
        # The first round's one call before its round, on the same Go.
        from evals_plus_plus.first import test_call

        return test_call([a for a in rest if a != "--no-color"], no_color)
    if command == "round-card":
        # The first round's scorecard, before its save question.
        from evals_plus_plus.first import round_card

        return round_card([a for a in rest if a != "--no-color"], no_color)
    if command == "keep":
        # The skill's save step for a repo with evals of its own, so not on the help screen.
        return _keep([a for a in rest if a != "--no-color"], no_color)
    if command == "fix":
        return _fix(rest, no_color)
    if command == "hold-back":
        # The break round's helper's own step, so it is not on the help screen.
        return _hold_back(rest, no_color)
    if command == "complaint":
        # The skill's complaint round's own steps, so not on the help screen.
        return _complaint(rest, no_color)
    if command not in FLAGS:
        return _refuse(f"evals++ has no command {command!r}.", no_color)
    case_dir, as_json, exit_zero = Path("evals/cases"), False, False
    write = commit = only_changed = check_saved = False
    run_file = badge = None
    results: list[str] = []
    base, max_calls, least = None, None, None
    while rest:
        flag = rest.pop(0)
        if flag not in FLAGS[command]:
            return _refuse(f"evals++ {command} does not take {flag!r}.", no_color)
        if flag == "--json":
            as_json = True
        elif flag == "--exit-zero":
            exit_zero = True
        elif flag == "--write":
            write = True
        elif flag == "--commit":
            commit = True
        elif flag == "--cases":
            if not rest or rest[0].startswith("--"):
                return _refuse("--cases needs a drafts file or a folder after it.", no_color)
            case_dir = Path(rest.pop(0))
        elif flag == "--run":
            if not rest or rest[0].startswith("--"):
                return _refuse("--run needs a result file after it.", no_color)
            run_file = rest.pop(0)
        elif flag == "--badge":
            if not rest or rest[0] not in (coverage.PERCENT, coverage.COUNT):
                said = f"--badge needs {coverage.PERCENT} or {coverage.COUNT} after it."
                return _refuse(said, no_color)
            badge = rest.pop(0)
        elif flag == "--changed":
            only_changed = True
        elif flag == "--base" and command == "changed":
            if not rest or not rest[0] or rest[0].startswith("-"):
                said = "--base needs a commit after it: a branch, a tag or a sha."
                return _refuse(said, no_color)
            base = rest.pop(0)
        elif flag == "--check":
            check_saved = True
        elif flag == "--min":
            if not rest or not re.fullmatch("[0-9]{1,3}", rest[0]) or int(rest[0]) > 100:
                return _refuse("--min needs a whole number from 0 to 100 after it.", no_color)
            least = int(rest.pop(0))
        elif flag == "--results":
            if not rest or not rest[0] or rest[0].startswith("--"):
                return _refuse("--results needs an exported file after it.", no_color)
            results.append(rest.pop(0))
        elif flag == "--base":
            if not rest or not rest[0] or rest[0].startswith("--"):
                said = (
                    "--base needs a file after it: the --json output of a run on the base branch."
                )
                return _refuse(said, no_color)
            base = rest.pop(0)
        elif flag == "--max-calls":
            if not rest or not re.fullmatch("[0-9]+", rest[0]):
                return _refuse("--max-calls needs a whole number of calls after it.", no_color)
            max_calls = int(rest.pop(0))
    if command == "catalogue":
        return catalogue(as_json, no_color)
    if command == "coverage":
        if check_saved and results:
            said = "--check reads the saved coverage, which counts no --results file."
            return _refuse(said, no_color)
        if check_saved:
            from evals_plus_plus import check

            return check.command(least, as_json, no_color)
        if least is not None:
            return _refuse("--min goes with --check.", no_color)
        return coverage.command(as_json, no_color, results)
    if command == "report":
        if as_json and (write or commit):
            # One line, as every other refusal of a report that is not written.
            said = "evals++ report --json does not go with --write or --commit. Nothing ran."
            return save.refuse(said, no_color)
        if run_file is not None and (as_json or write or commit):
            said = "evals++ report --run goes alone: it only prints. Nothing ran."
            return save.refuse(said, no_color)
        if badge is not None and not (write or commit):
            said = (
                "evals++ report --badge goes with --write or --commit: it is what the saved "
                "coverage badge says. Nothing ran."
            )
            return save.refuse(said, no_color)
        return report(as_json, no_color, write, commit, run_file, badge)
    if command == "changed":
        if base is None:
            return _refuse("evals++ changed needs --base and a commit to compare with.", no_color)
        from evals_plus_plus import changed

        return changed.command(base, as_json, no_color)
    if only_changed and base is not None:
        said = (
            "--changed and --base do not go together: --changed can leave cases out, and the "
            "gate compares every case with the base."
        )
        return _refuse(said, no_color)
    return run(case_dir, as_json, no_color, exit_zero, base, max_calls, only_changed)


# `evals++ fix` takes one step at a time: the skill runs them in this order, around its questions.
# `--count` and `--prove` take one saved case's name, for `fix <n>`.
FIX_STEPS = {
    "--count": fix.count,
    "--copy": fix.copy,
    "--prove": fix.prove,
    "--apply": fix.apply,
}
TAKES_A_CASE = ("--count", "--prove")


def _fix(rest: list[str], no_color: bool) -> int:
    words = [a for a in rest if a != "--no-color"]
    if not words or words[0] not in FIX_STEPS:
        return _refuse("evals++ fix takes one of --count, --copy, --prove or --apply.", no_color)
    step, more = words[0], words[1:]
    if step in TAKES_A_CASE and len(more) == 1 and not more[0].startswith("-"):
        return FIX_STEPS[step](no_color, more[0])
    if more:
        said = f"evals++ fix {step} takes one saved case's name or nothing after it."
        if step not in TAKES_A_CASE:
            said = f"evals++ fix {step} takes nothing after it."
        return _refuse(said, no_color)
    return FIX_STEPS[step](no_color)


HOLD_BACK_STEPS = {"--brief": fix.hold_back_brief, "--keep": fix.hold_back_keep}


def _hold_back(rest: list[str], no_color: bool) -> int:
    words = [a for a in rest if a != "--no-color"]
    if len(words) != 2 or words[0] not in HOLD_BACK_STEPS:
        return _refuse("evals++ hold-back takes --brief or --keep, then a round number.", no_color)
    return HOLD_BACK_STEPS[words[0]](words[1])


COMPLAINT_STEPS = {"--check": "check", "--result": "result"}


def _complaint(rest: list[str], no_color: bool) -> int:
    from evals_plus_plus import complaint

    words = [a for a in rest if a != "--no-color"]
    # The reads before Go, so they write nothing.
    if words == ["--agent"]:
        return complaint.agent_name(no_color)
    if words == ["--modes"]:
        return complaint.modes(no_color)
    if len(words) == 2 and words[0] == "--mode" and not words[1].startswith("-"):
        return complaint.mode(words[1], no_color)
    # Before anything can refuse, so a user's words never sit in a folder git sees.
    complaint.ignore_home()
    if words == ["--home"]:
        return complaint.home(no_color)
    if len(words) != 2 or words[0] not in COMPLAINT_STEPS or words[1].startswith("-"):
        said = (
            "evals++ complaint takes --agent, --modes, --mode and a key, --home, --check and a "
            "drafts file, or --result and a result file."
        )
        return _refuse(said, no_color)
    return getattr(complaint, COMPLAINT_STEPS[words[0]])(words[1], no_color)
