"""`evals++ report --write` and `--commit`: the canvas's five files in `evals/`, then, on
--commit, `evals/` on its own branch. Every file is rendered from the canvas dict, so none holds
an agent's answer, an input's text or a check's seen text."""

from __future__ import annotations

import contextlib
import errno
import json
import os
import sys
import tempfile
from pathlib import Path

from evals_plus_plus import gitreport, pages, report, screens
from evals_plus_plus.engine import say
from evals_plus_plus.look import Look

FOLDER = "evals"
ENTRY = "AGENTS.md"
OWN_ENTRY = "EVALS_PLUS_PLUS.md"
WHAT = {
    "canvas.json": "the data, schema 2",
    "report.html": "the report, one page: open it in a browser",
    "badge.svg": "the pass-rate badge",
    "coverage.svg": "the coverage badge",
    ENTRY: "the entry file an agent with no memory starts from",
    OWN_ENTRY: f"the entry file; the {ENTRY} here is someone else's",
}
RAW = "Raw answers stay in .evals-plus-plus/runs/ and are in none of these files."


class Unsaved(Exception):
    """The report was not written: `message` is one plain line."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def _marked(data: bytes, at: int) -> bool:
    """Whether line `at`, counted from 0, of a file's text is report.MARKER."""
    lines = data.split(b"\n", at + 1)
    return len(lines) > at and lines[at].decode("utf-8", "replace").rstrip("\r") == report.MARKER


def _tool_is_ours(data: bytes) -> bool:
    try:
        said = json.loads(data.decode("utf-8"))
    except (ValueError, RecursionError):
        return False
    return isinstance(said, dict) and said.get("tool") == "evals-plus-plus"


# How each file Evals++ rewrites shows it is Evals++'s: a JSON file has no comment to hold MARKER.
OURS = {
    "canvas.json": _tool_is_ours,
    "report.html": lambda data: _marked(data, 1),
    "badge.svg": lambda data: _marked(data, 0),
    "coverage.svg": lambda data: _marked(data, 0),
}
# Every name Evals++ writes in evals/, its cases aside.
WRITES = (*OURS, ENTRY, OWN_ENTRY)


def wrote(name: str, data: bytes) -> bool:
    """Whether a file of this name in evals/, one of WRITES, with this text is Evals++'s own."""
    return OURS.get(name, lambda text: _marked(text, 0))(data)


def _is_ours(path: Path) -> bool:
    try:
        return wrote(path.name, path.read_bytes())
    except OSError:
        return False


def theirs(evals: Path) -> list[str]:
    """The names in OURS that are in `evals` and that Evals++ did not write: a link, a pipe, or a
    file without its mark. A folder in their place is left for the write to refuse."""
    found = []
    for name in OURS:
        path = evals / name
        if path.is_symlink() or (
            path.exists() and not path.is_dir() and not (path.is_file() and _is_ours(path))
        ):
            found.append(name)
    return found


def not_ours_line(names: list[str]) -> str:
    """The one line that refuses the save, naming each file Evals++ did not write."""
    paths = [f"{FOLDER}/{name}" for name in names]
    listed = paths[0] if len(paths) == 1 else ", ".join(paths[:-1]) + " and " + paths[-1]
    was, it, its = ("was", "It is", "it") if len(paths) == 1 else ("were", "They are", "them")
    return (
        f"{listed} {was} not written by Evals++. {it} left alone and nothing was saved: "
        f"move or rename {its}, then save again."
    )


def entry_name(evals: Path) -> str:
    """AGENTS.md, unless one is there that Evals++ did not write: then EVALS_PLUS_PLUS.md, and
    theirs is left alone."""
    path = evals / ENTRY
    if not path.exists() and not path.is_symlink():
        return ENTRY
    if path.is_symlink() or not path.is_file():
        return OWN_ENTRY
    return ENTRY if _is_ours(path) else OWN_ENTRY


def _beside(path: Path, data: bytes) -> str:
    """Write `data` to a new file beside `path` and return its name."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        # mkstemp makes the file private; a report is shared like any file in the repo.
        mask = os.umask(0)
        os.umask(mask)
        os.chmod(tmp, 0o666 & ~mask)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise
    return tmp


def _utf8(text: str) -> bytes:
    # An answer cut mid-emoji holds a lone surrogate, which strict UTF-8 refuses: it goes in as "?".
    return text.encode("utf-8", "replace")


def _put_all(folder: Path, files: dict[str, bytes]) -> None:
    """Write every file beside its place, then swap them all in: a link is replaced, never
    written through, and a write that fails or stops before the swap leaves the last set whole."""
    for name in files:
        if (folder / name).is_dir() and not (folder / name).is_symlink():
            raise IsADirectoryError(errno.EISDIR, f"{name} is a folder")
    written: dict[str, str] = {}
    try:
        for name, data in files.items():
            written[name] = _beside(folder / name, data)
        for name in files:
            os.replace(written.pop(name), folder / name)
    finally:
        for tmp in written.values():
            with contextlib.suppress(OSError):
                os.unlink(tmp)


def write_report(folder: Path, canvas: dict) -> list[str]:
    """Write canvas.json, report.html, badge.svg, coverage.svg and the entry file into
    `<folder>/evals/`, all or none: each is rendered and written beside its place before any is
    swapped in, and none is when one of the first four is there and is not Evals++'s. Returns
    their names. Raises Unsaved."""
    evals = folder / FOLDER
    if evals.is_symlink():
        raise Unsaved("evals/ here is a link, so the report is not written through it.")
    if evals.exists() and not evals.is_dir():
        raise Unsaved("evals here is a file, not a folder, so the report has nowhere to go.")
    others = theirs(evals) if evals.is_dir() else []
    if others:
        raise Unsaved(not_ours_line(others))
    files = {
        "canvas.json": json.dumps(canvas, indent=2) + "\n",
        "report.html": report.html_report(canvas),
        "badge.svg": report.badge_svg(canvas),
        "coverage.svg": report.coverage_svg(canvas),
    }
    try:
        evals.mkdir(exist_ok=True)
        files[entry_name(evals)] = report.entry_file(canvas)
        _put_all(evals, {name: _utf8(text) for name, text in files.items()})
    except OSError as e:
        raise Unsaved(f"The report could not be written in evals/: {e.strerror or e}.") from None
    return list(files)


def write_local(folder: Path, files: dict[str, str]) -> list[str]:
    """Write the local page and the card into `<folder>/.evals-plus-plus/`, all or none, and
    keep git out of it as a run does. Returns their names. Raises Unsaved."""
    home = folder / pages.HOME
    if home.is_symlink():
        raise Unsaved(".evals-plus-plus/ here is a link, so the local report is not written.")
    if home.exists() and not home.is_dir():
        raise Unsaved(".evals-plus-plus here is a file, so the local report has nowhere to go.")
    try:
        home.mkdir(exist_ok=True)
        ignore = home / ".gitignore"
        if not ignore.exists() and not ignore.is_symlink():
            ignore.write_text("*\n")
        _put_all(home, {name: _utf8(text) for name, text in files.items()})
    except OSError as e:
        said = f"The local report could not be written in .evals-plus-plus/: {e.strerror or e}."
        raise Unsaved(said) from None
    return list(files)


def local_lines(look: Look, names: list[str]) -> list[str]:
    """What went in .evals-plus-plus/: the page with inputs and answers, and the card."""
    where = "in .evals-plus-plus/, which git ignores"
    out = [look.paint("strong", "On this machine only") + look.g("sep") + where]
    w = max(len(n) for n in names) + 3
    for name in names:
        out += look.prose("  " + name.ljust(w), pages.WHAT_LOCAL[name], 2 + w)
    return out


def saved_lines(look: Look, names: list[str], says: dict[str, str]) -> list[str]:
    """What --write wrote, the line that keeps raw answers out, and the README lines. `says` is
    each badge's own words: passed both runs, or not run yet; the coverage, or not tested yet."""
    out = [look.paint("strong", "Saved in evals/") + look.g("sep") + f"{len(names)} files"]
    w = max(len(n) for n in names) + 3
    for name in names:
        what = WHAT[name] + (f", {says[name]}" if name in says else "")
        out += look.prose("  " + name.ljust(w), what, 2 + w)
    out += [look.paint("dim", line) for line in look.prose("", RAW, 0)]
    lead = "For your README:  "
    out += ["", lead + report.README_LINE, " " * len(lead) + report.COVERAGE_LINE]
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


def write_and_commit(
    look: Look, drawn: str, canvas: dict, commit: bool, no_color: bool, card: dict | None = None
) -> int:
    """Write evals/ and, from the scorecard's `card`, the local page and the share card in
    .evals-plus-plus/; then on `commit` put evals/ on the branch. Prints the drawn canvas, what
    was saved, the branch, then `Evals++ sent nothing.` A refusal is one line on stderr and exit
    2; a refused commit or local page leaves evals/ saved, and stdout says what was saved first."""
    local: dict[str, str] = {}
    if card is not None:
        canvas, local = pages.build(Path("."), canvas, card)
    try:
        names = write_report(Path("."), canvas)
    except Unsaved as e:
        return refuse(e.message, no_color)
    refused = None
    local_names: list[str] = []
    if local:
        try:
            local_names = write_local(Path("."), local)
        except Unsaved as e:
            refused = e.message
    body = drawn.rstrip("\n")
    if body.endswith(screens.SENT_NOTHING):
        body = body[: -len(screens.SENT_NOTHING)].rstrip("\n")
    rate = canvas.get("pass_rate") or {}
    said = (
        f"{rate.get('passed_both')} of {rate.get('cases')} passed both runs"
        if rate
        else "not run yet"
    )
    covered, block = report.coverage_badge(canvas)[0], canvas["coverage"]
    if covered.endswith(report.OUT_OF_DATE):
        covered += f": {block['out_of_date_why']}"
    lines = [body, "", *saved_lines(look, names, {"badge.svg": said, "coverage.svg": covered})]
    if local_names:
        lines += ["", *local_lines(look, local_names)]
    elif refused:
        lines += ["", "The local report was not written: the last line says why."]
    if commit:
        try:
            done = gitreport.commit_report(gitreport.report_message(canvas))
            lines += ["", *committed_lines(look, done)]
        except gitreport.NotCommitted as e:
            refused = refused or e.message
            lines += ["", f"Not put on the branch {gitreport.BRANCH}: the next line says why."]
    say("\n".join([*lines, "", screens.SENT_NOTHING]))
    return refuse(refused, no_color) if refused else 0
