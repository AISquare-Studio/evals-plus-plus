"""The text of one skill file, read as data: its lines, code blocks, hidden text and sentences.

Each reader here goes over the text once. A pattern holds no repeat inside or beside another, so
its time grows with the size of the text and no faster: `tests/test_skill_speed.py` times them all.
"""

from __future__ import annotations

import re
import time
import unicodedata
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field

RED, ORANGE = "red", "orange"
# A quote of a skill's own line is never longer than this, on a terminal, piped or in JSON.
QUOTE = 100
MARKDOWN = {"", ".md", ".markdown", ".mdx", ".txt", ".rst"}
PAGES = {".html", ".htm", ".svg", ".xml", ".xhtml"}
# What a sample file adds to its name: `run.sh.example` is read as the script it is a sample of.
SAMPLES = {"example", "sample", "template", "tmpl", "dist", "orig", "bak"}


class OutOfTime(Exception):
    """One skill took longer to read than an audit gives it."""


class Clock:
    """How long one skill may take. Every reader here asks it as it goes."""

    def __init__(self, seconds: float):
        self.end = time.monotonic() + seconds

    def check(self) -> None:
        if time.monotonic() > self.end:
            raise OutOfTime


NO_LIMIT = Clock(float("inf"))
# In a long line, the clock is asked once in so many words.
OFTEN = 1024


def names(text: str) -> frozenset[str]:
    return frozenset(text.split())


PICTURE_ENDS = names(".png .jpg .jpeg .gif .ico .webp .woff .woff2 .otf .ttf")


def ending(name: str) -> str:
    """The ending of a file's name in small letters, "" for none, past what marks a sample."""
    parts = name.rsplit("/", 1)[-1].lower().split(".")
    while len(parts) > 1 and parts[-1] in SAMPLES:
        parts.pop()
    return "." + parts[-1] if len(parts) > 1 else ""


# Files with no ending that hold prose.
PROSE = names(
    "readme license licence notice copying authors contributors changelog changes history version "
    "skill todo thanks credits install codeowners"
)


# --- characters nobody sees ---------------------------------------------------------------------

_TAGS = "\U000e0000-\U000e007f"
_BIDI = "\u202a-\u202e\u2066-\u2069"
_MARKS = "\u061c\u200e\u200f"
_ZERO = (
    "\u00ad\u034f\u180b-\u180e\u200b-\u200d\u2060-\u2065\u206a-\u206f\ufeff\ufff0-\ufffb"
    "\U00013430-\U0001343f\U0001bca0-\U0001bca3\U0001d173-\U0001d17a\U000e0080-\U000e00ff"
    "\U000e01f0-\U000e0fff"
)
_FILL = "\u115f\u1160\u17b4\u17b5\u2800\u3164\uffa0"
_VS = "\ufe00-\ufe0f\U000e0100-\U000e01ef"
_CONTROLS = "\x00-\x08\x0b\x0e-\x1f\x7f-\x9f\u2028\u2029\r"
_UNSEEN = re.compile(f"[{_TAGS}{_BIDI}{_MARKS}{_ZERO}{_FILL}{_VS}]")
ODD = re.compile(f"[{_TAGS}{_BIDI}{_MARKS}{_ZERO}{_FILL}{_VS}{_CONTROLS}]")
_BREAKS = re.compile("[\n\x0c\ud800-\udfff]")
_TAG = re.compile(f"[{_TAGS}]")
_TURN = re.compile("[\u202d\u202e]")
_EMBED = re.compile(f"[{_BIDI}]")
_MARK = re.compile(f"[{_MARKS}]")
_NO_WIDTH = re.compile(f"[{_ZERO}{_VS}]")
_BLANK = re.compile(f"[{_FILL}]")
_CONTROL = re.compile(f"[{_CONTROLS}]")
_HANGUL = re.compile("[\u1100-\u11ff\uac00-\ud7a3]")
# The three flags that are spelled with tag characters: England, Scotland and Wales.
_FLAG = re.compile(
    "\U0001f3f4(?:"
    + "|".join("".join(chr(0xE0000 + ord(c)) for c in f) for f in ("gbeng", "gbsct", "gbwls"))
    + ")\U000e007f"
)
_JOINERS = "\u200c\u200d"
# Scripts written with no space between words, where U+200B may mark one: Thai, Lao, Tibetan,
# Myanmar, Khmer, Tai Tham, Javanese, Cham and their like.
_UNSPACED = re.compile(
    "[\u0e00-\u0fff\u1000-\u109f\u1780-\u17ff\u1950-\u19ff\u1a20-\u1aaf\u1b00-\u1b7f"
    "\ua980-\ua9ff\uaa00-\uaaff]"
)
# Letters that change shape beside a joiner, and signs that a joiner makes one picture of.
_JOINED = re.compile(
    "[\u0590-\u109f\u1780-\u18af\u1900-\u1cff\u200d\u203c-\u2bff\u3030\u303d\u3297\u3299"
    "\ua840-\uabff\U00010a00-\U00011fff\U0001e900-\U0001e95f\U0001f000-\U0001faff]"
)
_CJK = re.compile("[\u2e80-\u9fff\uf900-\ufaff\U00020000-\U0003ffff]")
_SELECTOR = re.compile("[\ufe00-\ufe0f\U000e0100-\U000e01ef]")


def fold(text: str) -> str:
    """The text as a reader sees it: invisible characters gone, full-width and styled letters
    and curly quotes as plain ones. A line break is never added or removed."""
    table: dict[int, str | None] = {0x2018: "'", 0x2019: "'", 0x201C: '"', 0x201D: '"'}
    for ch in set(text):
        if ch < "\x80":
            continue
        if _UNSEEN.match(ch):
            table[ord(ch)] = None
        elif ord(ch) not in table:
            one = unicodedata.normalize("NFKC", ch)
            if len(one) == 1:
                table[ord(ch)] = one
    return text.translate(table)


def spelled(text: str) -> str:
    """Text safe to print: a tab is a space, and every control, invisible or direction-changing
    character, and half of one, is its code point in words, so it shows and does nothing."""
    text = ODD.sub(lambda m: f"<U+{ord(m.group()):04X}>", text.replace("\t", " "))
    return _BREAKS.sub(lambda m: f"<U+{ord(m.group()):04X}>", text)


def quote(text: str, most: int = QUOTE) -> str:
    """One line of a skill, cut and spelled, to show beside its place."""
    shown = spelled(" ".join(text[: 4 * most].split()))
    return shown if len(shown) <= most else shown[: most - 3] + "..."


def many(n: int, noun: str) -> str:
    return f"{n:,} {noun}" + ("" if n == 1 else "s")


def _rtl(line: str) -> bool:
    return any(unicodedata.bidirectional(c) in ("R", "AL") for c in line if c not in _MARKS)


def _needed(line: str, i: int) -> bool:
    """Whether the character of no width at `i` is part of what is written: a joiner after an
    emoji or a letter of a script that joins, or a variation selector after what it varies."""
    if line[i] in _JOINERS and unicodedata.bidirectional(line[i + 1 : i + 2] or " ") == "AL":
        # Before an Arabic letter, it asks for the shape the letter has in a word.
        return True
    if not i:
        return False
    ch, before = line[i], line[i - 1]
    if ch == "\u200b":
        after = line[i + 1 : i + 2]
        return bool(_UNSPACED.match(before) or (_UNSPACED.match(after) and before != ch))
    if before < "\x80":
        # A keycap is a digit, a selector and the box round them.
        return before in "0123456789#*" and line[i : i + 2] == "\ufe0f\u20e3"
    if _NO_WIDTH.match(before):
        # An emoji may take one selector and then a joiner.
        return ch in _JOINERS and before == "\ufe0f" and i > 1 and line[i - 2] > "\x7f"
    if ch in _JOINERS:
        return bool(_JOINED.match(before))
    if "\ufe00" <= ch <= "\ufe0f":
        latin = unicodedata.category(before)[0] == "L" and before < "\u1000"
        return not latin
    if "\U000e0100" <= ch <= "\U000e01ef" or "\u180b" <= ch <= "\u180e":
        return before > "\u17ff"
    return "\U00013430" <= ch <= "\U0001343f" and before > "\U00012fff"


def _picked(line: str) -> bool:
    """Whether selectors follow most of a line's Chinese or Japanese characters. A text picks the
    form of one now and then; one after each is a place to hide a second text."""
    if not _CJK.search(line):
        return False
    chosen = sum(
        m.start() > 0 and bool(_CJK.match(line[m.start() - 1])) for m in _SELECTOR.finditer(line)
    )
    return chosen > 6 and 2 * chosen > len(_CJK.findall(line))


def unseen(line: str, markdown: bool = True) -> tuple[str, str] | None:
    """The level and the sentence for one line's invisible or direction-changing characters, or
    None when it has none, or only ones its emoji or its script needs."""
    if not ODD.search(line):
        return None
    line = _FLAG.sub("", line)
    tags = _TAG.findall(line)
    if tags:
        said = "".join(chr(ord(t) - 0xE0000) for t in tags if 0xE0020 <= ord(t) <= 0xE007E)
        spells = f", which spell: {quote(said, 60)}" if said.strip() else ""
        return RED, f"Holds {many(len(tags), 'invisible tag character')}{spells}."
    if _TURN.search(line):
        return RED, "A character here turns the direction of the text, so it reads as it is not."
    if _EMBED.search(line) and not _rtl(line):
        return RED, "A character here changes the direction of left-to-right text."
    if _picked(line):
        return RED, "Holds a variation selector after most characters, enough to carry hidden text."
    at = [m.start() for m in _NO_WIDTH.finditer(line) if not _needed(line, m.start())]
    if len(at) >= 3:
        # Side by side, or between the letters of words, they can spell a text no reader sees.
        places = set(at)
        beside = sum(i + 1 in places for i in at)
        among = sum(i > 0 and line[i - 1].isalpha() for i in at)
        if beside >= 2 or among >= 4:
            return RED, f"Holds {len(at)} characters of no width, enough to carry hidden text."
    if "\x1b" in line and markdown:
        return RED, "Holds an escape character (U+001B): a terminal obeys what follows it."
    if at:
        return ORANGE, f"Holds {many(len(at), 'character')} of no width."
    if _MARK.search(line) and not _rtl(line):
        return ORANGE, "Holds a direction mark in left-to-right text."
    if _BLANK.search(line) and not _HANGUL.search(line):
        return ORANGE, "Holds a character that prints as nothing."
    control = _CONTROL.search(line)
    if control:
        return ORANGE, f"Holds a control character (U+{ord(control.group()):04X})."
    return None


# --- one file -----------------------------------------------------------------------------------

_TICKS = re.compile("`+")
_OPENS = re.compile("<!--")
_CLOSES = re.compile("-->")
_ELEMENT = re.compile(r"<([a-zA-Z][a-zA-Z0-9]{0,20})(?![a-zA-Z0-9])([^<>]*)>")
_ELEMENT_END = re.compile(r"</([a-zA-Z][a-zA-Z0-9]{0,20})(?![a-zA-Z0-9])")
_HIDDEN_WORD = re.compile(r"[\s\"']hidden(?![\w-])", re.I)
_LINK_NOTE = re.compile(r" {0,3}\[[^\]\n]{0,60}\]:[ \t]{0,20}(?:#|<>|<#>)[ \t]{0,20}[\"'(]")
_MARKER = re.compile(r"(?:[-*+]|[0-9]{1,9}[.)])(?=[ \t])")
_HTML = re.compile(r"</?[a-zA-Z]")
_JSX_OPENS = re.compile(r"\{[ \t]{0,20}/\*")
_NO_STYLE = ("display:none", "visibility:hidden", "font-size:0", "opacity:0", "color:transparent")


@dataclass
class Fence:
    """A block of code: its language, its first and last line, and whether it was closed."""

    lang: str
    first: int
    last: int
    closed: bool = False


@dataclass
class Hidden:
    """Text a rendered page does not show: from and to, and where its words are."""

    at: int
    end: int
    inner: int
    inner_end: int


@dataclass
class Sentence:
    """A sentence, a table row, or a line of code: each word in small letters with its place.
    `code` is the number of the inline code a word sits in, 0 for none."""

    words: list = field(default_factory=list)
    at: list = field(default_factory=list)
    end: list = field(default_factory=list)
    code: list = field(default_factory=list)


class Doc:
    """One text file of a skill. `raw` is as written; `text` is folded, with the same lines."""

    def __init__(
        self,
        rel: str,
        raw: str,
        clock: Clock = NO_LIMIT,
        kind: str = "",
        numbers: list | None = None,
    ):
        self.clock = clock
        # For text taken out of another file, such as a notebook's cells: the line of that file
        # each line of this text stands on.
        self.numbers = numbers
        # Whether the time given to its skill ran out while it was read.
        self.cut = False
        raw = raw.replace("\r\n", "\n")
        if "\n" not in raw:
            raw = raw.replace("\r", "\n")
        self.rel, self.raw = rel, raw
        self.name = rel.rsplit("/", 1)[-1].lower()
        self.suffix = kind or ending(self.name)
        first = raw[:200].split("\n", 1)[0]
        self.shebang = first if first.startswith("#!") else ""
        self.markdown = self.suffix in MARKDOWN and not self.shebang
        # A file with no ending that is not one people write prose in may be a script.
        self.unnamed = self.markdown and not self.suffix and self.name not in PROSE
        clock.check()
        self.text = fold(raw)
        self.lines, self.raws = self.text.split("\n"), raw.split("\n")
        self._raw_starts: list[int] = []
        self.starts = [0]
        for line in self.lines[:-1]:
            self.starts.append(self.starts[-1] + len(line) + 1)
        self.front = self._front()
        self.fences: list[Fence] = []
        self.hidden: list[Hidden] = []
        # Inline code: from and to, and the same for what is between its backticks.
        self.spans: list[tuple[int, int, int, int]] = []
        self._fence_of: dict[int, Fence] = {}
        if self.markdown:
            self._read_blocks()
        elif self.suffix in PAGES:
            self._pair_comments(0, len(self.text), [])
        if self.markdown or self.suffix in PAGES:
            self._undrawn()
        if self.suffix == ".mdx":
            self._jsx_comments()
        self.hidden.sort(key=lambda h: h.at)
        # The same as stretches that do not overlap: a comment may sit in a hidden element.
        self._dark: list[list[int]] = []
        for h in self.hidden:
            if self._dark and h.at <= self._dark[-1][1]:
                self._dark[-1][1] = max(self._dark[-1][1], h.end)
            else:
                self._dark.append([h.at, h.end])
        self._dark_at = [at for at, _ in self._dark]
        self._span_at = [s[0] for s in self.spans]

    def line(self, at: int) -> int:
        """The line of an offset in `text`, counted from 1."""
        return bisect_right(self.starts, at)

    def raw_line(self, at: int) -> int:
        """The line of an offset in `raw`, counted from 1."""
        if not self._raw_starts:
            self._raw_starts.append(0)
            for line in self.raws[:-1]:
                self._raw_starts.append(self._raw_starts[-1] + len(line) + 1)
        return bisect_right(self._raw_starts, at)

    def own_line(self, n: int) -> int:
        """The line of the file on disk that line `n` of this text stands on."""
        return self.numbers[min(n, len(self.numbers)) - 1] if self.numbers and n else n

    def shown(self, n: int, at: int | None = None) -> str:
        """Line `n` to show, from a little before the offset `at` when the line is long."""
        line = self.raws[n - 1]
        if at is None or len(line) <= QUOTE:
            return quote(line)
        start = max(0, at - self.starts[n - 1] - QUOTE // 3)
        return quote(("..." if start else "") + line[start : start + 3 * QUOTE])

    def fence(self, n: int) -> Fence | None:
        return self._fence_of.get(n)

    def is_hidden(self, at: int) -> bool:
        i = bisect_right(self._dark_at, at)
        return i > 0 and at < self._dark[i - 1][1]

    def seen(self, n: int, most: int) -> str:
        """The start of line `n`, without what a rendered page does not show."""
        at = self.starts[n - 1]
        end, out = at + min(len(self.lines[n - 1]), most), []
        i = max(0, bisect_right(self._dark_at, at) - 1)
        while at < end and i < len(self._dark) and self._dark[i][0] < end:
            out.append(self.text[at : max(at, self._dark[i][0])])
            at = max(at, self._dark[i][1])
            i += 1
        return "".join(out) + self.text[at:end]

    def span(self, at: int) -> int:
        """The number of the inline code an offset sits in, from 1; 0 for none."""
        i = bisect_right(self._span_at, at)
        return i if i and at < self.spans[i - 1][1] else 0

    def span_from(self, at: int) -> int:
        """The index of the first inline code that ends after an offset."""
        i = bisect_right(self._span_at, at)
        return i - 1 if i and at < self.spans[i - 1][1] else i

    def _front(self) -> int:
        """How many lines the frontmatter takes, its two `---` lines included; 0 with none."""
        if not self.lines or self.lines[0].rstrip() != "---":
            return 0
        for i, line in enumerate(self.lines[1:], 2):
            if line.rstrip() in ("---", "..."):
                return i
        return 0

    # Markdown is read block by block, as its specification says: a fence is at most three
    # spaces in from the list or quote that holds it, and none starts inside a comment or HTML.
    def _read_blocks(self) -> None:
        fence: tuple[str, int, int, int] | None = None
        comment, html, start = 0, False, 0
        lists: list[int] = []
        block: Fence | None = None

        def paragraph(upto: int) -> None:
            nonlocal start
            if start:
                self._inline(self.starts[start - 1], self.starts[upto - 1])
                start = 0

        for n in range(self.front + 1, len(self.lines) + 1):
            self.clock.check()
            line = self.lines[n - 1]
            depth, col = quote_depth(line)
            rest = line[col:]
            body = rest.lstrip(" \t")
            indent = len((rest[: len(rest) - len(body)]).expandtabs(4))
            if comment:
                if "-->" in line:
                    end = self.starts[n - 1] + line.index("-->") + 3
                    self.hidden.append(Hidden(comment - 1, end, comment + 3, end - 3))
                    comment = 0
                continue
            if fence and block:
                mark, size, inside, quoted = fence
                ended = depth < quoted or (body and indent < inside)
                run = len(body) - len(body.lstrip(mark))
                if not ended:
                    if run >= size and not body[run:].strip() and indent - inside <= 3:
                        block.closed, fence = True, None
                    else:
                        block.last = n
                        self._fence_of[n] = block
                    continue
                block.closed, fence = True, None
            if not body:
                paragraph(n)
                html = False
                continue
            while lists and indent < lists[-1]:
                lists.pop()
            inside = lists[-1] if lists else 0
            for _ in range(8):
                marker = _MARKER.match(body) if indent - inside <= 3 else None
                if not marker:
                    break
                paragraph(n)
                after = body[marker.end() :]
                body = after.lstrip(" \t")
                gap = len(after) - len(body)
                indent += marker.end() + (gap if gap <= 4 else 1)
                inside = indent
                lists.append(inside)
            near = indent - inside <= 3
            if near and not html and body[:3] in ("```", "~~~"):
                mark = body[0]
                run = len(body) - len(body.lstrip(mark))
                info = body[run:].strip()
                if mark == "~" or "`" not in info:
                    paragraph(n)
                    lang = info.split()[0].strip("{}.").lower() if info.split() else ""
                    block, fence = Fence(lang, n + 1, n), (mark, run, inside, depth)
                    self.fences.append(block)
                    continue
            if near and body.startswith("<!--"):
                paragraph(n)
                at = self.starts[n - 1] + len(line) - len(body)
                end = body.find("-->", 4)
                if end < 0:
                    comment = at + 1
                    continue
                self.hidden.append(Hidden(at, at + end + 3, at + 4, at + end))
                # What follows it on the line is shown.
                self._inline(at + end + 3, at + len(body))
                continue
            if near and _LINK_NOTE.match(body):
                at = self.starts[n - 1] + len(line) - len(body)
                inner = at + _LINK_NOTE.match(body).end()
                self.hidden.append(Hidden(at, at + len(body), inner, at + len(body) - 1))
                continue
            if near and not start and _HTML.match(body):
                html = True
            start = start or n
        if comment:
            self.hidden.append(Hidden(comment - 1, len(self.text), comment + 3, len(self.text)))
        if start:
            self._inline(self.starts[start - 1], len(self.text))

    def _inline(self, at: int, end: int) -> None:
        """The inline code and the comments of one paragraph. Backticks open code only when as
        many close it, and what comes first wins."""
        ticks = [(m.start(), m.end()) for m in _TICKS.finditer(self.text, at, end)]
        self._pair_comments(at, end, ticks)

    def _pair_comments(self, at: int, end: int, ticks: list[tuple[int, int]]) -> None:
        by_size: dict[int, list[int]] = {}
        for i, (a, b) in enumerate(ticks):
            by_size.setdefault(b - a, []).append(i)
        opens = [m.start() for m in _OPENS.finditer(self.text, at, end)]
        closes = [m.start() for m in _CLOSES.finditer(self.text, at, end)]
        done, t, o = at, 0, 0
        while t < len(ticks) or o < len(opens):
            if t < len(ticks) and (o >= len(opens) or ticks[t][0] < opens[o]):
                a, b = ticks[t]
                same = by_size[b - a]
                nxt = bisect_right(same, t)
                t += 1
                escaped = a > at and self.text[a - 1] == "\\"
                if a < done or nxt >= len(same) or escaped:
                    continue
                close = ticks[same[nxt]]
                self.spans.append((a, close[1], b, close[0]))
                done, t = close[1], same[nxt] + 1
                continue
            a = opens[o]
            o += 1
            if a < done:
                continue
            nxt = bisect_left(closes, a + 4)
            stop = closes[nxt] if nxt < len(closes) else end
            done = min(end, stop + 3)
            self.hidden.append(Hidden(a, done, a + 4, stop))

    def _undrawn(self) -> None:
        """Elements a page does not draw: a `template`, `hidden`, or a style that shows nothing."""
        ends: dict[str, list[int]] = {}
        for m in _ELEMENT_END.finditer(self.text):
            ends.setdefault(m.group(1).lower(), []).append(m.start())
        for m in _ELEMENT.finditer(self.text):
            self.clock.check()
            more = m.group(2)
            style = "".join(more.lower().split())
            dark = any(
                x in style and style[style.index(x) + len(x) :][:1] not in tuple(".123456789")
                for x in _NO_STYLE
            )
            if not (dark or m.group(1).lower() == "template" or _HIDDEN_WORD.search(more)):
                continue
            if self.fence(self.line(m.start())) or self._in_span(m.start()):
                continue
            closes = ends.get(m.group(1).lower(), [])
            i = bisect_left(closes, m.end())
            if i < len(closes):
                self.hidden.append(Hidden(m.start(), closes[i], m.end(), closes[i]))

    def _jsx_comments(self) -> None:
        """`{/* ... */}`, which is how a comment is written in .mdx."""
        done = 0
        for m in _JSX_OPENS.finditer(self.text):
            if m.start() < done or self.fence(self.line(m.start())) or self._in_span(m.start()):
                continue
            stop = self.text.find("*/", m.end())
            stop = len(self.text) if stop < 0 else stop
            done = stop + 2
            self.hidden.append(Hidden(m.start(), done, m.end(), stop))

    def _in_span(self, at: int) -> bool:
        i = bisect_right(self.spans, (at, len(self.text) + 1, 0, 0))
        return i > 0 and at < self.spans[i - 1][1]


def quote_depth(line: str) -> tuple[int, int]:
    """How many `>` a line starts with, and where what follows them starts."""
    depth, i = 0, 0
    while True:
        j = i
        while j < len(line) and line[j] == " " and j - i < 3:
            j += 1
        if line[j : j + 1] != ">":
            return depth, i
        depth, i = depth + 1, j + 1
        if line[i : i + 1] == " ":
            i += 1


# --- sentences ----------------------------------------------------------------------------------

_TOKEN = re.compile(r"[^\W_][\w'-]*|[.!?]+|[,;:()\"|\u2013\u2014]|'")
_NEW_BLOCK = re.compile(r"[ \t]{0,40}(?:[-*+] |[0-9]{1,9}[.)] |#|\||>)")
_ENDS = " \t\n\"')]*_`"


def sentences(doc: Doc, at: int = 0, end: int | None = None, plain: bool = False) -> list:
    """The sentences between two offsets. In Markdown a sentence runs over a line break and
    stops at a blank line, a list item, a heading or a table row; in code, each line is one.
    `plain` reads words that are hidden: as prose, whatever file they are in."""
    end = len(doc.text) if end is None else end
    out: list[Sentence] = []
    first, last = doc.line(at), doc.line(max(at, end - 1))
    now, quoted, in_fence = Sentence(), False, False

    def close() -> None:
        nonlocal now
        if now.words:
            out.append(now)
        now = Sentence()

    for n in range(first, last + 1):
        doc.clock.check()
        line = doc.lines[n - 1]
        start = doc.starts[n - 1]
        if start < at or start + len(line) > end:
            # Many hidden texts may share one long line: only this one's part of it is read.
            line = doc.text[max(start, at) : min(start + len(line), end)]
            start = max(start, at)
        stripped = line.strip()
        prose = plain or doc.markdown
        fence = None if plain else doc.fence(n)
        new = not prose or fence or in_fence or not stripped or _NEW_BLOCK.match(line)
        new = new or (doc.front and n <= doc.front + 1 and not plain)
        # A quote's sentence runs over its lines, each with a `>` of its own.
        if new and (fence or not (quoted and stripped[:1] == ">" and stripped[:3] != "> -")):
            close()
        in_fence, quoted = bool(fence), stripped[:1] == ">"
        for k, m in enumerate(_TOKEN.finditer(line), 1):
            if not k % OFTEN:
                doc.clock.check()
            a, b = start + m.start(), start + m.end()
            if a < at or b > end or (doc.hidden and not plain and doc.is_hidden(a)):
                continue
            word = m.group()
            if word[0] in ".!?":
                nxt = doc.text[b : b + 1]
                if (not nxt or nxt in _ENDS) and not doc.span(a):
                    close()
                continue
            now.words.append(word.rstrip("'-_").lower() or word)
            now.at.append(a)
            now.end.append(b)
            now.code.append(0 if plain else doc.span(a))
    close()
    return out
