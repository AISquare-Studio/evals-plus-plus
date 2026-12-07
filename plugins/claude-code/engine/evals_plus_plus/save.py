"""`evals++ report --write` and `--commit`: the canvas's four files in `evals/`, then, on
--commit, `evals/` on its own branch. Every file is rendered from the canvas dict, so none holds
an agent's answer, an input's text or a check's seen text."""

from __future__ import annotations

import contextlib
import json
import os
import sys
import tempfile
from pathlib import Path

from evals_plus_plus import gitreport, report, screens
from evals_plus_plus.engine import say
from evals_plus_plus.look import Look

FOLDER = "evals"
ENTRY = "AGENTS.md"
OWN_ENTRY = "EVALS_PLUS_PLUS.md"
WHAT = {
    "canvas.json": "the data, schema 1",
    "report.html": "the report, one page: open it in a browser",
    "badge.svg": "the coverage badge",
    ENTRY: "the entry file an agent with no memory starts from",
    OWN_ENTRY: f"the entry file; the {ENTRY} here is someone else's",
}
RAW = "Raw answers stay in .evals-plus-plus/runs/ and are in none of these files."


class Unsaved(Exception):
    """The report was not written: `message` is one plain line."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def entry_name(evals: Path) -> str:
    """AGENTS.md, unless one is there that Evals++ did not write: then EVALS_PLUS_PLUS.md, and
    theirs is left alone."""
    path = evals / ENTRY
    if not path.exists() and not path.is_symlink():
        return ENTRY
    if path.is_symlink() or not path.is_file():
        return OWN_ENTRY
    try:
        with path.open("rb") as f:
            first = f.readline(4096)
    except OSError:
        return OWN_ENTRY
    ours = first.decode("utf-8", "replace").rstrip("\r\n") == report.MARKER
    return ENTRY if ours else OWN_ENTRY


def _put(path: Path, data: bytes) -> None:
    """Write beside the file, then swap it in: a link is replaced, never written through, and a
    stop mid-write leaves the old file whole."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        # mkstemp makes the file private; a report is shared like any file in the repo.
        mask = os.umask(0)
        os.umask(mask)
        os.chmod(tmp, 0o666 & ~mask)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def write_report(folder: Path, canvas: dict) -> list[str]:
    """Write canvas.json, report.html, badge.svg and the entry file into `<folder>/evals/`, each
    rendered before any is written. Returns their names. Raises Unsaved."""
    evals = folder / FOLDER
    if evals.is_symlink():
        raise Unsaved("evals/ here is a link, so the report is not written through it.")
    if evals.exists() and not evals.is_dir():
        raise Unsaved("evals here is a file, not a folder, so the report has nowhere to go.")
    files = {
        "canvas.json": json.dumps(canvas, indent=2) + "\n",
        "report.html": report.html_report(canvas),
        "badge.svg": report.badge_svg(canvas),
    }
    try:
        evals.mkdir(exist_ok=True)
        files[entry_name(evals)] = report.entry_file(canvas)
        for name, text in files.items():
            _put(evals / name, text.encode("utf-8"))
    except OSError as e:
        raise Unsaved(f"The report could not be written in evals/: {e.strerror or e}.") from None
    return list(files)


def saved_lines(look: Look, names: list[str], percent: object) -> list[str]:
    """What --write wrote, the line that keeps raw answers out, and the README line."""
    out = [look.paint("strong", "Saved in evals/") + look.g("sep") + f"{len(names)} files"]
    w = max(len(n) for n in names) + 3
    for name in names:
        what = WHAT[name] + (f", {percent}%" if name == "badge.svg" else "")
        out += look.prose("  " + name.ljust(w), what, 2 + w)
    out += [look.paint("dim", line) for line in look.prose("", RAW, 0)]
    out += ["", "For your README:  " + report.README_LINE]
    return out


def committed_lines(look: Look, done: gitreport.Committed) -> list[str]:
    """The branch, the new commit on HEAD, and the push command the person may run."""
    if done.remote is None:
        push = ["Nothing was pushed. This repo has no remote yet.", "Once you add one, to push it:"]
    else:
        push = ["Nothing was pushed. To push it:"]
    return [
        look.paint("strong", "On the branch " + done.branch)
        + look.g("sep")
        + f"commit {done.sha[:7]} on HEAD {done.parent[:7]}",
        *push,
        "  " + done.push,
    ]


def refuse(message: str, no_color: bool) -> int:
    """One plain line on stderr, exit 2."""
    look = Look.for_stream(sys.stderr, no_color=no_color)
    say(look.paint("bad", look.g("bad")) + " " + message, sys.stderr)
    return 2


def write_and_commit(look: Look, drawn: str, canvas: dict, commit: bool, no_color: bool) -> int:
    """Write evals/, then on `commit` put it on the branch. Prints the drawn canvas, what was
    saved, the branch, then `Evals++ sent nothing.` A refusal is one line on stderr and exit 2;
    a refused commit leaves the report saved, and stdout says what was saved first."""
    try:
        names = write_report(Path("."), canvas)
    except Unsaved as e:
        return refuse(e.message, no_color)
    body = drawn.rstrip("\n")
    if body.endswith(screens.SENT_NOTHING):
        body = body[: -len(screens.SENT_NOTHING)].rstrip("\n")
    percent = (canvas.get("coverage") or {}).get("percent")
    lines = [body, "", *saved_lines(look, names, percent)]
    refused = None
    if commit:
        try:
            done = gitreport.commit_report(gitreport.report_message(canvas))
            lines += ["", *committed_lines(look, done)]
        except gitreport.NotCommitted as e:
            refused = e.message
            lines += ["", f"Not put on the branch {gitreport.BRANCH}: the next line says why."]
    say("\n".join([*lines, "", screens.SENT_NOTHING]))
    return refuse(refused, no_color) if refused else 0
