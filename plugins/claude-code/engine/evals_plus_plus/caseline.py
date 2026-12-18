"""One line per case as it finishes, on stdout while a run goes: its number, a mark per run, its
failure mode, its input cut to fit, and passed, failed, flipped or error.

Standard library only. Under --json nothing here is printed.
"""

from __future__ import annotations

import json
import os
import sys

from evals_plus_plus.look import MIN_WIDTH, Look, Progress, cells, clean, progress_on

# Claude Code draws a command's output 5 columns in, so 72 keeps a line on one row at 80.
LINE_MAX = 72
MODE_MAX = 18
INDENT = "  "
WORDS = {"passed": "ok", "failed": "bad", "flipped": "flip", "error": "err"}
WORD_CELLS = max(map(len, WORDS))


def cut(text: str, room: int, mark: str) -> str:
    """Text cut to `room` cells, by whole characters, with the cut mark; whole when it fits."""
    if cells(text) <= room:
        return text
    keep, used = [], 0
    for ch in text:
        w = cells(ch)
        if used + w > room - cells(mark):
            break
        keep.append(ch)
        used += w
    return "".join(keep) + mark


def one_line(text: object) -> str:
    """Case text on one line, control characters and runs of space as one space. An input may
    be any JSON value: one that is not text is shown as JSON."""
    return " ".join(clean(text if isinstance(text, str) else json.dumps(text)).split())


def word(item: dict) -> str:
    if item["error"]:
        return "error"
    if item["verdict"] == "FAIL" or item["broke_in_one_run"]:
        return "failed"
    return "flipped" if item["verdict"] == "FLIP" else "passed"


def mark(run: dict) -> str:
    """How one run went: passed, failed a check, or the agent gave no answer."""
    if run["passed"]:
        return "ok"
    return "bad" if run["checks"][0]["passed"] else "err"


class CaseLines:
    """The lines of one run. Columns are set from every case before the first call, so each line
    lines up with the ones before it, however the cases finish."""

    def __init__(self, look: Look, cases: list[tuple], entries: list[dict], stream=None):
        self.look, self.stream, self.total = look, stream, len(cases)
        names = {e["key"]: e["name"] for e in entries}
        self.modes = {
            key: one_line(names.get(case.get("catalogue_entry"), key)) for key, _, case, _ in cases
        }
        self.mode_cells = min(MODE_MAX, max([cells(m) for m in self.modes.values()] + [4]))

    def width(self) -> int:
        """LINE_MAX, or the terminal's width when it is narrower, read again at each line."""
        if not self.look.fit:
            return LINE_MAX
        try:
            cols = os.get_terminal_size(self.stream.fileno()).columns
        except (AttributeError, ValueError, OSError):
            cols = self.look.width
        return max(MIN_WIDTH, min(LINE_MAX, cols))

    def line(self, key: str, case: dict, number: int, item: dict, runs: list[dict]) -> str:
        look, width = self.look, self.width()
        num = f"{number:>{len(str(self.total))}}/{self.total}"
        marks = "".join(look.paint(t, look.g(t)) for t in map(mark, runs))
        lead = f"{INDENT}{num}  {marks}  "
        lead_cells = cells(INDENT + num) + 2 + len(runs) * cells(look.g("ok")) + 2
        # The input keeps at least 12 cells: in a narrow window the mode gives way first.
        mode_cells = min(self.mode_cells, max(6, width - lead_cells - 2 - 12 - 2 - WORD_CELLS))
        room = width - lead_cells - mode_cells - 2 - 2 - WORD_CELLS
        mode = cut(self.modes[key], mode_cells, look.g("cut"))
        said = '"' + cut(one_line(case["input"]), room - 2, look.g("cut")) + '"'
        said += " " * (room - cells(said))
        mode += " " * (mode_cells - cells(mode))
        w = word(item)
        return lead + mode + "  " + said + "  " + look.paint(WORDS[w], w)


def live_on(env, as_json: bool) -> bool:
    """The live line on stderr, only when stdout is a terminal too: the case lines go to stdout,
    and on a pipe to a terminal (`| tee`) they would land on the live line's row."""
    try:
        tty = sys.stdout.isatty()
    except (AttributeError, ValueError):
        tty = False
    return tty and progress_on(sys.stderr, env, as_json)


class Live(Progress):
    """The live line, with room for a case line above it."""

    def above(self, write, *args) -> None:
        """Call `write(*args)` with the live line taken off the screen, then draw the live line
        again, under one lock, so a redraw never lands in the middle of the line written."""
        with self._lock:
            if self._shown:
                self.stream.write("\r\x1b[2K")
                self.stream.flush()
                self._shown = False
            write(*args)
            self._draw()
