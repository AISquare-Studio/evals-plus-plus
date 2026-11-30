"""The live line fits the terminal at every redraw: no stale row in a narrow window, every redraw
after a shrink fits the new width, and plain lines when the window is too narrow to redraw."""

from __future__ import annotations

import os
import re
import select
import time

import pytest

from evals_plus_plus.look import cells
from test_terminal import CLEAN_ENV, LAUNCHER, sample

pty = pytest.importorskip("pty")
import fcntl  # noqa: E402
import struct  # noqa: E402
import termios  # noqa: E402

SLOW = "import json, sys, time\njson.load(sys.stdin)\ntime.sleep(0.3)\nprint('ok')\n"
CODE = re.compile(r"\x1b\[([0-9;]*)([A-Za-z])")


def run_resized(work, sizes: list[tuple[float, int]]) -> tuple[str, list[tuple[int, int]]]:
    """Every character drawn; the window takes each (after seconds, columns) in turn. Returns
    the text and (offset, columns) marks for the emulator."""
    pid, fd = pty.fork()
    if pid == 0:
        fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", 40, sizes[0][1], 0, 0))
        os.chdir(work)
        env = {**CLEAN_ENV, "TERM": "xterm-256color", "SAMPLE_AGENT_SEED": "2"}
        env.pop("COLUMNS", None)
        os.execvpe("sh", ["sh", str(LAUNCHER), "run"], env)
    t0, data, marks, todo = time.monotonic(), b"", [(0, sizes[0][1])], list(sizes[1:])
    while True:
        if todo and time.monotonic() - t0 >= todo[0][0]:
            _, cols = todo.pop(0)
            fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 40, cols, 0, 0))
            marks.append((len(data.decode(errors="replace")), cols))
        ready, _, _ = select.select([fd], [], [], 0.05)
        if not ready:
            continue
        try:
            chunk = os.read(fd, 65536)
        except OSError:
            break
        if not chunk:
            break
        data += chunk
    os.waitpid(pid, 0)
    return data.decode(), marks


def emulate(text: str, marks: list[tuple[int, int]]) -> tuple[list[str], int]:
    """The rows a terminal would show (no reflow on resize), and how many times it wrapped."""
    rows, r, c, wraps, i = [[]], 0, 0, 0, 0
    widths = dict(marks)
    width = marks[0][1]
    while i < len(text):
        width = widths.get(i, width)
        ch = text[i]
        if ch == "\x1b":
            m = CODE.match(text, i)
            if m and m.group(2) == "K":
                rows[r] = []
            i = m.end() if m else i + 1
            continue
        if ch == "\r":
            c = 0
        elif ch == "\n":
            r, c = r + 1, 0
            rows.append([]) if r == len(rows) else None
        else:
            if c >= width:
                r, c, wraps = r + 1, 0, wraps + 1
                rows.append([]) if r == len(rows) else None
            row = rows[r]
            row.extend(" " * (c - len(row)))
            row[c : c + 1] = [ch]
            c += 1
        i += 1
    return ["".join(row).rstrip() for row in rows], wraps


def live_rows(rows: list[str]) -> list[str]:
    return [row for row in rows if "▸" in row]


def drawn(text: str) -> list[str]:
    """Each live line as it was written, in order, without its colour codes."""
    lines = (CODE.sub("", part).split("\n")[0] for part in text.split("\r\x1b[2K")[1:])
    return [line for line in lines if "▸" in line]


@pytest.mark.parametrize("cols", [50, 44])
def test_a_narrow_window_leaves_no_stale_live_row(tmp_path, cols):
    text, marks = run_resized(sample(tmp_path, SLOW), [(0, cols)])
    rows, _ = emulate(text, marks)
    assert live_rows(rows) == []
    assert any(row.strip().startswith("Ran 10 calls in ") for row in rows)


def test_every_redraw_after_a_shrink_fits_the_new_width(tmp_path):
    text, marks = run_resized(sample(tmp_path, SLOW), [(0, 120), (1.2, 60)])
    assert len(marks) == 2, "the resize came after the run ended"
    after = drawn(text[marks[1][0] :])
    wide = [line for line in after if cells(line) > 60]
    # A redraw that read the size just before the shrink can be written just after it.
    assert len(wide) <= 2 and after[: len(wide)] == wide
    assert len(after) - len(wide) >= 3


def test_too_narrow_to_redraw_prints_one_plain_line_a_call(tmp_path):
    text, marks = run_resized(sample(tmp_path, SLOW), [(0, 28)])
    rows, _ = emulate(text, marks)
    assert [row.strip() for row in live_rows(rows)] == [f"▸ {n} of 10 calls" for n in range(1, 11)]
    assert "\r\x1b[2K  ▸" not in text
    assert any(row.strip().startswith("Ran 10 calls in ") for row in rows)
