"""How Evals++ draws in a plain terminal: colour or not, glyphs or ASCII, width, wrap, cut, the
live line. Standard library only, so it runs on the Mac's own Python 3.9 with no install.

The colours and glyphs themselves live in theme.py.
"""

from __future__ import annotations

import codecs
import functools
import os
import shutil
import threading
import time
import unicodedata

from evals_plus_plus import theme

# Below space, DEL, the C1 range a terminal may read as an escape, and the bidi controls that
# reorder what a line shows.
_CONTROL = {
    c: " "
    for c in [
        *range(0x20),
        0x7F,
        *range(0x80, 0xA0),
        *range(0x202A, 0x202F),
        *range(0x2066, 0x206A),
    ]
}
_ZERO_WIDTH = {"\u200b", "\u200c", "\u200d", "\u2060", "\ufeff"}
MIN_WIDTH = 40


def clean(text: str) -> str:
    """Agent text is data, never markup: every control character prints as a space."""
    return text.translate(_CONTROL)


def _scrub(value):
    if isinstance(value, str):
        return clean(value)
    if isinstance(value, dict):
        return {_scrub(k): _scrub(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return type(value)(_scrub(v) for v in value)
    return value


def shown(draw):
    """The one place data is cleaned before it is drawn: a case name, a check type, a path, an
    agent's answer. Every string, list and dict `draw` is given, a dict's keys too (a tool's
    name is one), has its control characters printed as spaces, so only Evals++'s own colour
    codes reach the terminal."""

    @functools.wraps(draw)
    def drawn(*args, **kwargs):
        return draw(*map(_scrub, args), **{k: _scrub(v) for k, v in kwargs.items()})

    return drawn


def cells(text: str) -> int:
    """Columns the text takes on a terminal: wide East Asian characters take two."""
    n = 0
    for ch in text:
        if ch in _ZERO_WIDTH or unicodedata.combining(ch):
            continue
        n += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
    return n


def _isatty(stream) -> bool:
    try:
        return stream.isatty()
    except (AttributeError, ValueError, OSError):
        return False


def colour_on(stream, env, as_json: bool = False, no_color: bool = False) -> bool:
    """Section 4's order: --json, --no-color, NO_COLOR, FORCE_COLOR, TERM=dumb, a terminal."""
    if as_json or no_color or env.get("NO_COLOR"):
        return False
    force = env.get("FORCE_COLOR")
    if force and force != "0":
        return True
    if env.get("TERM") == "dumb":
        return False
    return _isatty(stream)


def ascii_only(stream, env) -> bool:
    """ASCII twins when asked, or when the stream cannot encode UTF-8."""
    if env.get("EVALS_PLUS_PLUS_ASCII") == "1":
        return True
    try:
        return codecs.lookup(getattr(stream, "encoding", None) or "ascii").name != "utf-8"
    except LookupError:
        return True


def progress_on(stream, env, as_json: bool = False) -> bool:
    """The live line: a terminal on that stream only, never under --json, in CI or TERM=dumb."""
    ci = env.get("CI", "").lower() not in ("", "0", "false")
    return not as_json and not ci and env.get("TERM") != "dumb" and _isatty(stream)


def _width(stream, env) -> int:
    cols = env.get("COLUMNS", "")
    if cols.isdigit() and int(cols) > 0:
        return max(MIN_WIDTH, int(cols))
    try:
        return max(MIN_WIDTH, os.get_terminal_size(stream.fileno()).columns)
    except (AttributeError, ValueError, OSError):
        return max(MIN_WIDTH, shutil.get_terminal_size((80, 24)).columns)


class Look:
    """One stream's decisions. `fit` is a terminal: wrap and cut to `width`. Piped, nothing is
    cut or wrapped, so logs and Claude keep the full text."""

    def __init__(
        self, colour: bool = False, ascii: bool = False, fit: bool = False, width: int = 100
    ):
        self.colour, self.fit, self.width = colour, fit, width
        self.glyphs = theme.ASCII if ascii else theme.GLYPHS

    @classmethod
    def for_stream(cls, stream, as_json: bool = False, no_color: bool = False, env=None) -> Look:
        env = os.environ if env is None else env
        tty = _isatty(stream) and not as_json
        return cls(
            colour=colour_on(stream, env, as_json, no_color),
            ascii=ascii_only(stream, env),
            fit=tty,
            width=_width(stream, env) if tty else 100,
        )

    def g(self, name: str) -> str:
        return self.glyphs[name]

    def paint(self, token: str, text: str) -> str:
        if not self.colour or not text:
            return text
        return f"\x1b[{theme.COLOURS[token]}m{text}\x1b[0m"

    @property
    def bar_cells(self) -> int:
        return 20 if self.width >= 100 else 12

    def bar(self, part: int, whole: int, n: int) -> str:
        filled = int(part / whole * n + 0.5) if whole else 0
        return self.g("fill") * filled + self.g("track") * (n - filled)

    def cut(self, text: str, room: int) -> str:
        """Text cut to `room` columns with the cut mark; whole when piped or when it fits."""
        if not self.fit or cells(text) <= room:
            return text
        mark = self.g("cut")
        keep, used = [], 0
        for ch in text:
            w = cells(ch)
            if used + w > room - cells(mark):
                break
            keep.append(ch)
            used += w
        return "".join(keep) + mark

    def wrap(self, text: str, room: int, rest_room: int | None = None) -> list[str]:
        """Words to lines of at most `room` columns, then `rest_room`. A word is never split: a
        key or path longer than the room goes long instead. Piped: one line."""
        if not self.fit:
            return [text]
        lines, line, used = [], [], 0
        limit = room
        for word in text.split():
            w = cells(word)
            if line and used + 1 + w > limit:
                lines.append(" ".join(line))
                line, used, limit = [], 0, room if rest_room is None else rest_room
            used += w + (1 if line else 0)
            line.append(word)
        lines.append(" ".join(line))
        return lines

    def prose(self, prefix: str, text: str, indent: int) -> list[str]:
        """A sentence after `prefix`, wrapped with a hanging indent of `indent` spaces."""
        room = self.width - cells(plain(prefix))
        lines = self.wrap(text, room, self.width - indent)
        return [prefix + lines[0]] + [" " * indent + line for line in lines[1:]]


def plain(text: str) -> str:
    """The text without its colour codes, as a terminal with colour off shows it."""
    out, i = [], 0
    while i < len(text):
        if text[i] == "\x1b":
            end = text.find("m", i)
            i = len(text) if end < 0 else end + 1
            continue
        out.append(text[i])
        i += 1
    return "".join(out)


def clock(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 60}:{s % 60:02d}"


class Progress:
    """The live line on stderr: redrawn in place every 0.25 s and after each call, so a slow
    agent never freezes it, then replaced by one past-tense line. It is built to the terminal's
    width at each redraw and never wraps; too narrow for that, each call prints a plain line."""

    TICK = 0.25

    def __init__(self, stream, look: Look, total_calls: int):
        self.stream, self.look, self.total = stream, look, total_calls
        self.done, self.key, self.repeat = 0, "", 0
        self.t0 = self.call_t0 = time.monotonic()
        self._shown = False  # a live line is on screen, to be erased before anything else
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._tick, daemon=True)

    def start(self) -> None:
        self._thread.start()

    @shown
    def calling(self, key: str, repeat: int) -> None:
        with self._lock:
            self.key, self.repeat, self.call_t0 = key, repeat, time.monotonic()
            self._draw()

    def called(self) -> None:
        with self._lock:
            self.done += 1
            self._draw(plain=True)

    def line(self, now: float) -> str:
        return self.fit(now, self.look.width) or ""

    def fit(self, now: float, width: int) -> str | None:
        """The live line in `width` columns: the key is cut first, then the bar goes, then the
        call's seconds. None when even that does not fit."""
        look, g = self.look, self.look.g
        head = f"  {g('now')} {self.done} of {self.total} calls  "
        clk, run = clock(now - self.t0), f" run {self.repeat + 1}"
        secs = f"{g('sep')}{now - self.call_t0:.1f} s"
        bar = look.bar(self.done, self.total, 20 if width >= 100 else 10)
        for tail, after in (
            (f"  {bar}  {clk}", run + secs),
            (f"  {clk}", run + secs),
            (f"  {clk}", run),
        ):
            room = width - cells(head) - cells(tail) - cells(after)
            if room >= 4 or room >= cells(self.key):
                return head + look.paint("dim", look.cut(self.key, room) + after) + tail
        return None

    def _columns(self) -> int:
        try:
            return os.get_terminal_size(self.stream.fileno()).columns
        except (AttributeError, ValueError, OSError):
            return self.look.width

    def _draw(self, plain: bool = False) -> None:
        with self._lock:
            if not self.key:
                return
            text = self.fit(time.monotonic(), self._columns())
            if text is not None:
                self.stream.write("\r\x1b[2K" + text)
                self._shown = True
            else:
                if self._shown:
                    self.stream.write("\r\x1b[2K")
                    self._shown = False
                if plain:
                    self.stream.write(f"  {self.look.g('now')} {self.done} of {self.total} calls\n")
            self.stream.flush()

    def _tick(self) -> None:
        while not self._stop.wait(self.TICK):
            self._draw()

    def _halt(self) -> None:
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join()

    def finish(self) -> None:
        self._halt()
        with self._lock:
            spent = clock(time.monotonic() - self.t0)
            self.stream.write(f"\r\x1b[2K  Ran {self.done} calls in {spent}.\n")
            self.stream.flush()

    def clear(self) -> None:
        self._halt()
        with self._lock:
            self.stream.write("\r\x1b[2K")
            self.stream.flush()
