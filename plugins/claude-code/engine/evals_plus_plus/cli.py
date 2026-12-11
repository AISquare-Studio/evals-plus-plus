"""The `evals++` and `evals-plus-plus` commands."""

from __future__ import annotations

import contextlib
import os
import sys
from pathlib import Path

from evals_plus_plus import __version__ as VERSION
from evals_plus_plus import save, screens
from evals_plus_plus.canvas import report
from evals_plus_plus.engine import agent_command, catalogue, remove_drafts, run, say
from evals_plus_plus.look import Look

FLAGS = {
    "run": {"--cases", "--json", "--no-color", "--exit-zero"},
    "catalogue": {"--json", "--no-color"},
    "report": {"--json", "--no-color", "--write", "--commit", "--run"},
}


def _refuse(message: str, no_color: bool) -> int:
    look = Look.for_stream(sys.stderr, no_color=no_color)
    hint = "evals++ --help lists what it takes. Exit 2."
    say(screens.error(look, message + " Nothing ran.", hint), sys.stderr)
    return 2


def _keep(args: list[str], no_color: bool) -> int:
    """`evals++ keep <drafts file> <case> ... [--to <kind>] [--write]`."""
    from evals_plus_plus import suites, theirs

    write, to, words = False, None, []
    while args:
        word = args.pop(0)
        if word == "--write":
            write = True
        elif word == "--to":
            if not args or args[0] not in suites.KINDS:
                return _refuse("--to needs one of: " + ", ".join(suites.KINDS) + ".", no_color)
            to = args.pop(0)
        elif word.startswith("--"):
            return _refuse(f"evals++ keep does not take {word!r}.", no_color)
        else:
            words.append(word)
    if len(words) < 2:
        return _refuse("evals++ keep takes a drafts file and the cases to keep.", no_color)
    return theirs.keep(words[0], words[1:], to, write, no_color)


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
    if command == "keep":
        # The skill's save step for a repo with evals of its own, so not on the help screen.
        return _keep([a for a in rest if a != "--no-color"], no_color)
    if command not in FLAGS:
        return _refuse(f"evals++ has no command {command!r}.", no_color)
    case_dir, as_json, exit_zero = Path("evals/cases"), False, False
    write = commit = False
    run_file = None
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
    if command == "catalogue":
        return catalogue(as_json, no_color)
    if command == "report":
        if as_json and (write or commit):
            # One line, as every other refusal of a report that is not written.
            said = "evals++ report --json does not go with --write or --commit. Nothing ran."
            return save.refuse(said, no_color)
        if run_file is not None and (as_json or write or commit):
            said = "evals++ report --run goes alone: it only prints. Nothing ran."
            return save.refuse(said, no_color)
        return report(as_json, no_color, write, commit, run_file)
    return run(case_dir, as_json, no_color, exit_zero)
