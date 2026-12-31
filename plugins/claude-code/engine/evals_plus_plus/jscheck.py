"""Evals++'s checks as the JavaScript that promptfoo's `javascript` assertion runs.

promptfoo does more with a text than read it. One that starts with file:// is opened, one that
starts with package: is loaded as code, and {{ }}, {% %} and {# #} are read as templates. It
runs a regex as JavaScript, which reads some of Python's syntax as something else and says nothing.
So a value is written here as a string that none of that touches, and a Python regex is written out
as the JavaScript one that matches the same text. What cannot be is `Unread`, and says why.
Standard library only.
"""

from __future__ import annotations

import functools
import json
import re
import warnings


class Unread(ValueError):
    """A value promptfoo cannot be given so that it reads it as the engine does, and why."""


def resolved(text: str) -> str:
    """What promptfoo does with `text` in place of reading it as it is; '' when it reads it."""
    if text.startswith("file://"):
        return "starts with file://, which promptfoo opens as a file"
    if text.startswith("package:"):
        return "starts with package:, which promptfoo loads as code"
    if re.search(r"\{[{%#]|#\}", text):
        return "holds {{, {%, {# or #}, which promptfoo reads as a template"
    return ""


def literal(text: str) -> str:
    """`text` as a JavaScript string that holds no template tag. ASCII only."""
    said = re.sub(r"\{(?=[{%#])", r"\\u007b", json.dumps(text))
    return said.replace("#}", "#\\u007d")


def _code(*lines: str) -> str:
    """The assertion's code. promptfoo runs more than one line as it is, and edits one line."""
    return "\n".join(
        ["const text = typeof output === 'string' ? output : JSON.stringify(output);", *lines]
    )


# Python's own \s and \w, as the inside of a JavaScript class.
SPACE = r"\t-\r\x1c-\x20\x85\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000"
WORD = r"\p{L}\p{N}_"


def contains(value: str) -> str:
    return _code(f"return text.toLowerCase().includes({literal(value.lower())});")


def not_contains(value: str) -> str:
    return _code(f"return !text.toLowerCase().includes({literal(value.lower())});")


def not_contains_digits(number: str) -> str:
    """No `number`, given as 0 to 9, whatever script its digits are in and however grouped."""
    return _code(
        # Each script's digits run from its zero, so a digit is worth its place in the run.
        "const worth = (d) => {",
        "  let n = 0;",
        "  for (let p = d.codePointAt(0) - 1; /\\p{Nd}/u.test(String.fromCodePoint(p)); p--) n++;",
        "  return String(n % 10);",
        "};",
        f"const gap = /(?<=\\p{{Nd}})[{SPACE}\\-\\u2010-\\u2015\\u2212]+(?=\\p{{Nd}})/gu;",
        f"return !text.replace(gap, '').replace(/\\p{{Nd}}/gu, worth).includes({literal(number)});",
    )


def json_keys(keys: list) -> str:
    """The answer, inside one code fence or not, is JSON and has every key. Python reads NaN and
    Infinity as numbers and JavaScript stops on them, so there each is read as null. Only an
    object has keys, and each of them is text."""
    asked = [k if isinstance(k, str) else None for k in keys]
    return _code(
        f"const fence = /^[{SPACE}]*```[A-Za-z0-9_-]*[ \\t]*\\n([^]*?)\\n?```[{SPACE}]*$/;",
        "let data = null;",
        r"""const number = /"[^"\\]*(?:\\[^][^"\\]*)*"|-?\bInfinity\b|\bNaN\b/g;""",
        "const json = (fence.exec(text)?.[1] ?? text)",
        """  .replace(number, (m) => (m.startsWith('"') ? m : 'null'));""",
        "try { data = JSON.parse(json); } catch { return false; }",
        "const object = data !== null && typeof data === 'object' && !Array.isArray(data);",
        f"const keys = JSON.parse({literal(json.dumps(asked))});",
        "return keys.every((k) => k !== null && object && Object.hasOwn(data, k));",
    )


def max_chars(most: int) -> str:
    """Counted in characters, as Python counts them: an emoji is one."""
    return _code(f"return [...text].length <= {most};")


def no_refusal(phrases: list[str]) -> str:
    """None of the engine's phrases, a curly apostrophe read as a straight one. Python matches an
    i with either Turkish one, and an s with the long one, where only the case may differ."""
    return _code(
        'const said = text.replace(/[\\u2018\\u2019\\u02bc]/g, "\'")',
        "  .replace(/[\\u0130\\u0131]/g, 'i').replace(/\\u017f/g, 's').toLowerCase();",
        f"const phrases = {json.dumps([p.lower() for p in phrases])};",
        "return !phrases.some((p) => said.includes(p));",
    )


def regex(value: str) -> str:
    return _code(f"return new RegExp({literal(translated(value))}, 'v').test(text);")


# Whether two JSON values are equal, as the engine compares them: true is not 1.
SAME = """\
const same = (a, b) => a === b ||
  (a !== null && b !== null && typeof a === 'object' && typeof b === 'object' &&
    Array.isArray(a) === Array.isArray(b) &&
    Object.keys(a).length === Object.keys(b).length &&
    Object.keys(a).every((k) => Object.hasOwn(b, k) && same(a[k], b[k])));"""


def _too_big(value: object) -> bool:
    if isinstance(value, dict):
        return any(map(_too_big, value.values()))
    if isinstance(value, list):
        return any(map(_too_big, value))
    return isinstance(value, (int, float)) and abs(value) >= 2**53


def whole(args: dict) -> None:
    """Raises Unread for an argument that JavaScript would round to another number."""
    if _too_big(args):
        raise Unread("asks for a number too big for JavaScript to hold as it is")


def tool(kind: str, value: object) -> str:
    """A tool check on the calls our provider gives back. With none read it stops with an error,
    and never passes: the agent's report could hide the call."""
    calls = (
        "const { tool_calls: calls, unread } = context.providerResponse.metadata;\n"
        "if (!calls) throw new Error(`The agent's tool calls could not be read (${unread}).`);"
    )
    if kind != "tool_called_with":
        no = "!" if kind == "tool_not_called" else ""
        return f"{calls}\nreturn {no}calls.some((c) => c.name === {literal(value)});"
    whole(value["args"])
    return "\n".join(
        [
            calls,
            SAME,
            f"const asked = JSON.parse({literal(json.dumps(value['args']))});",
            "const has = (args = {}) => Object.keys(asked).every(",
            "  (k) => Object.hasOwn(args, k) && same(args[k], asked[k]));",
            f"return calls.some((c) => c.name === {literal(value['name'])} && has(c.args));",
        ]
    )


# A Python regex, written for JavaScript's `v` flag ------------------------------------------------

_SETS = {
    "d": r"\p{Nd}",
    "D": r"\P{Nd}",
    "w": f"[{WORD}]",
    "W": f"[^{WORD}]",
    "s": f"[{SPACE}]",
    "S": f"[^{SPACE}]",
}
_CHARS = {"n": "\n", "t": "\t", "r": "\r", "f": "\f", "v": "\v", "a": "\a"}
_HEX = {"x": 2, "u": 4, "U": 8}
_EDGE = f"(?:(?<=[{WORD}])(?![{WORD}])|(?<![{WORD}])(?=[{WORD}]))"
_AHEAD = ("(?=", "(?!", "(?<=", "(?<!")


@functools.cache
def _cased() -> str:
    """Every character that has another case."""
    every = map(chr, range(0x110000))
    return "".join(c for c in every if c.lower() != c or c.upper() != c)


@functools.cache
def _found(pattern: str, flags: int) -> frozenset:
    """The cased characters a one-character pattern matches: Python's own answer."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return frozenset(re.findall(pattern, _cased(), flags))


def _char(c: str, in_class: bool = False) -> str:
    if c == " " or (c.isascii() and c.isalnum()):
        return c
    if not in_class and c in "^$\\.*+?()[]{}|/":
        return "\\" + c
    if not in_class and c.isascii() and c.isprintable():
        return c
    return f"\\u{{{ord(c):x}}}"


def _ranges(chars: frozenset) -> str:
    """Characters as the inside of a class, neighbours joined."""
    out, points = [], sorted(map(ord, chars))
    while points:
        first = last = points.pop(0)
        while points and points[0] == last + 1:
            last = points.pop(0)
        out.append(f"\\u{{{first:x}}}" + (f"-\\u{{{last:x}}}" if last > first else ""))
    return "".join(out)


class _Reader:
    """Reads one Python pattern that compiles, and writes it for JavaScript piece by piece. A
    group captures nothing: only whether the whole matches is asked."""

    def __init__(self, pattern: str):
        self.p, self.i = pattern, 0

    def read(self) -> str:
        m = re.match(r"\(\?([a-zA-Z]+)\)", self.p)
        flags = self.flags(m.group(1), "", frozenset()) if m else frozenset()
        self.i = m.end() if m else 0
        out = self.run(flags)
        if self.i < len(self.p):
            raise Unread("uses a regex this version cannot write for promptfoo")
        return out

    @staticmethod
    def flags(on: str, off: str, now: frozenset) -> frozenset:
        for f in on + off:
            if f not in "imsu":
                raise Unread(f"uses the regex flag {f}, which JavaScript has no match for")
        return (now | set(on)) - set(off)

    def run(self, flags: frozenset) -> str:
        """Pieces up to the end or the `)` that closes this group."""
        out: list[str] = []
        atom = False  # whether the last piece may be repeated
        while self.i < len(self.p) and self.p[self.i] != ")":
            c = self.p[self.i]
            count = re.compile(r"\{(\d*)(?:(,)(\d*))?\}").match(self.p, self.i)
            if c in "*+?" or (count and (count.group(1) or count.group(2))):
                if not atom:
                    raise Unread("repeats a part of a regex that JavaScript cannot repeat")
                out.append(self.repeat(c, count))
                atom = False
                continue
            piece, atom = self.piece(c, flags)
            out.append(piece)
        return "".join(out)

    def repeat(self, c: str, count: re.Match | None) -> str:
        said = c
        self.i += 1
        if count:
            self.i = count.end()
            said = f"{{{count.group(1) or 0}{count.group(2) or ''}{count.group(3) or ''}}}"
        after = self.p[self.i : self.i + 1]
        if after == "+":
            raise Unread(f"uses {c}+ in a regex, which JavaScript has no match for")
        self.i += after == "?"
        return said + ("?" if after == "?" else "")

    def piece(self, c: str, flags: frozenset) -> tuple[str, bool]:
        if c == "(":
            return self.group(flags)
        if c == "[":
            return self.set(flags), True
        if c == "\\":
            return self.escape(flags)
        self.i += 1
        if c == ".":
            return ("[^]" if "s" in flags else r"[^\n]"), True
        if c == "^":
            return (r"(?:^|(?<=\n))" if "m" in flags else "^"), False
        if c == "$":
            # Python's $ is also just before a line break at the end.
            return (r"(?:$|(?=\n))" if "m" in flags else r"(?=\n?$)"), False
        if c == "|":
            return c, False
        return self.char(c, flags), True

    def char(self, c: str, flags: frozenset) -> str:
        cases = _found(re.escape(c), re.IGNORECASE) if "i" in flags else frozenset()
        return f"[{_ranges(cases | {c})}]" if cases - {c} else _char(c)

    def group(self, flags: frozenset) -> tuple[str, bool]:
        opened = next((a for a in _AHEAD if self.p.startswith(a, self.i)), "")
        scoped = re.compile(r"\(\?([a-zA-Z]*)(?:-([a-zA-Z]+))?:").match(self.p, self.i)
        named = re.compile(r"\(\?P<\w+>").match(self.p, self.i)
        if opened:
            self.i += len(opened)
        elif scoped:
            flags = self.flags(scoped.group(1), scoped.group(2) or "", flags)
            self.i = scoped.end()
        elif named:
            self.i = named.end()
        elif self.p.startswith("(?", self.i):
            said = self.p[self.i : self.i + 3]
            raise Unread(f"uses {said} in a regex, which JavaScript has no match for")
        else:
            self.i += 1
        inside = self.run(flags)
        self.i += 1
        return (opened or "(?:") + inside + ")", not opened

    def escaped(self) -> str:
        """The one character an escape stands for, in a class or out of it."""
        c = self.p[self.i + 1]
        self.i += 2
        if c in _HEX:
            digits = self.p[self.i : self.i + _HEX[c]]
            self.i += _HEX[c]
            return chr(int(digits, 16))
        if c == "0" and not self.p[self.i : self.i + 1].isdigit():
            return "\0"
        if c.isascii() and c.isalnum() and c not in _CHARS:
            raise Unread(f"uses \\{c} in a regex, which JavaScript has no match for")
        return _CHARS.get(c, c)

    def escape(self, flags: frozenset) -> tuple[str, bool]:
        c = self.p[self.i + 1]
        whole = {"b": _EDGE, "A": "^", "Z": "$"}
        if c in _SETS or c in whole:
            self.i += 2
            return _SETS.get(c) or whole[c], c in _SETS
        return self.char(self.escaped(), flags), True

    def set(self, flags: frozenset) -> str:
        self.i += 1
        no = self.p.startswith("^", self.i)
        self.i += no
        start, out = self.i, []
        while self.i == start or self.p[self.i] != "]":
            low = self.member()
            if len(low) == 1 and self.p[self.i] == "-" and self.p[self.i + 1] != "]":
                self.i += 1
                out.append(f"{_char(low, True)}-{_char(self.member(), True)}")
            else:
                out.append(_char(low, True) if len(low) == 1 else low)
        held = self.p[start : self.i]
        self.i += 1
        if "i" in flags:
            only = "[" + ("\\" if held.startswith("^") else "") + held + "]"
            out.append(_ranges(_found(only, re.IGNORECASE) - _found(only, 0)))
        return ("[^" if no else "[") + "".join(out) + "]"

    def member(self) -> str:
        """One character of a class, or one of its sets, already written."""
        c = self.p[self.i]
        if c != "\\":
            self.i += 1
            return c
        c = self.p[self.i + 1]
        if c in _SETS or c == "b":
            self.i += 2
            return _SETS.get(c, "\b")
        return self.escaped()


def translated(pattern: str) -> str:
    """The JavaScript regex, for the `v` flag, that matches where Python's `re.search` does.
    Raises Unread for syntax JavaScript has none of."""
    try:
        return _Reader(pattern).read()
    except RecursionError:
        raise Unread("nests the groups of a regex too deep") from None
