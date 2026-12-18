"""The YAML a promptfoo config is written in: block maps and lists, quoted and plain scalars,
flow lists and maps, block scalars. Standard library only, so the engine installs nothing.

`load` reads the first document and refuses what it does not know (anchors, tags, tabs), so a
count is never made from a file read wrong. `dump` writes block YAML with every string in double
quotes, which js-yaml and PyYAML both read as the same text.
"""

from __future__ import annotations

import re


class YamlError(ValueError):
    """A file this reader does not read: the message names the line."""


_INT = re.compile(r"[-+]?(0|[1-9][0-9]*)\Z")
_FLOAT = re.compile(r"[-+]?(\.[0-9]+|[0-9]+(\.[0-9]*)?)([eE][-+]?[0-9]+)?\Z")
_KEY = re.compile(r"""(?:"(?:[^"\\]|\\.)*"|'(?:[^']|'')*'|[^\s#'"\[\]{},:][^:#]*?)\s*:(?:\s|\Z)""")
_ESCAPES = {
    "0": "\0",
    "a": "\a",
    "b": "\b",
    "t": "\t",
    "\t": "\t",
    "n": "\n",
    "v": "\v",
    "f": "\f",
    "r": "\r",
    "e": "\x1b",
    " ": " ",
    '"': '"',
    "/": "/",
    "\\": "\\",
    "N": "\x85",
    "_": "\xa0",
    "L": "\u2028",
    "P": "\u2029",
}
_HEX = {"x": 2, "u": 4, "U": 8}


def _plain(text: str) -> object:
    if text in ("", "~", "null", "Null", "NULL"):
        return None
    if text in ("true", "True", "TRUE"):
        return True
    if text in ("false", "False", "FALSE"):
        return False
    if _INT.match(text):
        return int(text)
    if _FLOAT.match(text) and any(c.isdigit() for c in text):
        return float(text)
    return text


def _double(text: str, i: int, where: str) -> tuple[str, int]:
    """The double-quoted scalar starting at text[i]; returns it and the index after it."""
    out, i = [], i + 1
    while i < len(text):
        ch = text[i]
        if ch == '"':
            return "".join(out), i + 1
        if ch == "\\":
            i += 1
            if i >= len(text):
                break
            e = text[i]
            if e in _HEX:
                n = _HEX[e]
                code = text[i + 1 : i + 1 + n]
                if len(code) != n or not all(c in "0123456789abcdefABCDEF" for c in code):
                    raise YamlError(f"{where}: a bad \\{e} escape")
                out.append(chr(int(code, 16)))
                i += n
            elif e in _ESCAPES:
                out.append(_ESCAPES[e])
            else:
                raise YamlError(f"{where}: an unknown escape \\{e}")
        else:
            out.append(ch)
        i += 1
    raise YamlError(f"{where}: a quote that never closes")


def _single(text: str, i: int, where: str) -> tuple[str, int]:
    out, i = [], i + 1
    while i < len(text):
        if text[i] == "'":
            if text[i + 1 : i + 2] == "'":
                out.append("'")
                i += 2
                continue
            return "".join(out), i + 1
        out.append(text[i])
        i += 1
    raise YamlError(f"{where}: a quote that never closes")


def _uncomment(text: str) -> str:
    """The text before a ` #` comment, quotes respected."""
    quote, i = "", 0
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == "\\" and quote == '"':
                i += 1
            elif ch == quote:
                quote = ""
        elif ch in "\"'" and (i == 0 or text[i - 1] in " \t[{,:"):
            quote = ch
        elif ch == "#" and (i == 0 or text[i - 1] in " \t"):
            return text[:i].rstrip()
        i += 1
    return text.rstrip()


class _Flow:
    """A `[...]` or `{...}` value, on one line or joined from several."""

    def __init__(self, text: str, where: str):
        self.text, self.i, self.where = text, 0, where

    def _space(self) -> None:
        while self.i < len(self.text) and self.text[self.i] in " \t":
            self.i += 1

    def value(self) -> object:
        self._space()
        t = self.text
        if self.i >= len(t):
            raise YamlError(f"{self.where}: a flow value that never closes")
        ch = t[self.i]
        if ch == "[":
            return self._seq()
        if ch == "{":
            return self._map()
        if ch == '"':
            s, self.i = _double(t, self.i, self.where)
            return s
        if ch == "'":
            s, self.i = _single(t, self.i, self.where)
            return s
        if ch in "&*!":
            raise YamlError(f"{self.where}: anchors, aliases and tags are not read")
        start = self.i
        while self.i < len(t) and t[self.i] not in ",]}":
            if t[self.i] == ":" and (self.i + 1 >= len(t) or t[self.i + 1] in " ,]}"):
                break
            self.i += 1
        return _plain(t[start : self.i].strip())

    def _seq(self) -> list:
        self.i += 1
        out: list = []
        while True:
            self._space()
            if self.text[self.i : self.i + 1] == "]":
                self.i += 1
                return out
            out.append(self.value())
            self._space()
            ch = self.text[self.i : self.i + 1]
            if ch == ",":
                self.i += 1
            elif ch != "]":
                raise YamlError(f"{self.where}: a flow list that never closes")

    def _map(self) -> dict:
        self.i += 1
        out: dict = {}
        while True:
            self._space()
            if self.text[self.i : self.i + 1] == "}":
                self.i += 1
                return out
            key = self.value()
            self._space()
            value = None
            if self.text[self.i : self.i + 1] == ":":
                self.i += 1
                self._space()
                if self.text[self.i : self.i + 1] not in (",", "}"):
                    value = self.value()
            out[key] = value
            self._space()
            ch = self.text[self.i : self.i + 1]
            if ch == ",":
                self.i += 1
            elif ch != "}":
                raise YamlError(f"{self.where}: a flow map that never closes")


def _balanced(text: str) -> bool:
    depth, quote, i = 0, "", 0
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == "\\" and quote == '"':
                i += 1
            elif ch == quote:
                quote = ""
        elif ch in "\"'":
            quote = ch
        elif ch in "[{":
            depth += 1
        elif ch in "]}":
            depth -= 1
        i += 1
    return depth <= 0 and not quote


class _Parser:
    def __init__(self, text: str):
        lines = text.splitlines()
        self.lines, self.i = lines, 0
        while self.i < len(lines) and self._blank(lines[self.i]):
            self.i += 1
        if self.i < len(lines) and lines[self.i].rstrip() == "---":
            self.i += 1
        for j in range(self.i, len(lines)):
            if lines[j].rstrip() in ("---", "..."):
                self.lines = lines[:j]
                break

    @staticmethod
    def _blank(line: str) -> bool:
        s = line.strip()
        return not s or s.startswith("#")

    def where(self) -> str:
        return f"line {self.i + 1}"

    def skip(self) -> None:
        while self.i < len(self.lines) and self._blank(self.lines[self.i]):
            self.i += 1

    def done(self) -> bool:
        self.skip()
        return self.i >= len(self.lines)

    def indent(self) -> int:
        line = self.lines[self.i]
        n = len(line) - len(line.lstrip(" "))
        if line[n : n + 1] == "\t":
            raise YamlError(f"{self.where()}: a tab in the indent")
        return n

    def content(self) -> str:
        return _uncomment(self.lines[self.i].strip())

    def node(self, ind: int) -> object:
        text = self.content()
        if text == "-" or text.startswith("- "):
            return self.seq(ind)
        if _KEY.match(text):
            return self.map(ind)
        value = self.scalar(text, ind)
        return value

    def scalar(self, text: str, ind: int) -> object:
        """The value on the current line, with any lines it runs on to; moves past them."""
        where = self.where()
        if text[:1] in "&*!":
            raise YamlError(f"{where}: anchors, aliases and tags are not read")
        if text[:1] in "|>":
            return self.block(text, ind)
        if text[:1] in "[{":
            joined = text
            while not _balanced(joined):
                self.i += 1
                if self.i >= len(self.lines):
                    raise YamlError(f"{where}: a flow value that never closes")
                joined += " " + self.content()
            self.i += 1
            flow = _Flow(joined, where)
            value = flow.value()
            if joined[flow.i :].strip():
                raise YamlError(f"{where}: text after a flow value")
            return value
        if text[:1] in "\"'":
            joined = text
            while True:
                try:
                    s, end = (_double if text[0] == '"' else _single)(joined, 0, where)
                    break
                except YamlError:
                    self.i += 1
                    if self.i >= len(self.lines) or self._blank(self.lines[self.i]):
                        raise
                    joined += " " + self.lines[self.i].strip()
            if _uncomment(joined[end:]).strip():
                raise YamlError(f"{where}: text after a quoted value")
            self.i += 1
            return s
        parts = [text]
        self.i += 1
        while not self.done() and self.indent() > ind:
            nxt = self.content()
            if _KEY.match(nxt) or nxt.startswith("- "):
                raise YamlError(f"{self.where()}: a value where a key was expected")
            parts.append(nxt)
            self.i += 1
        return _plain(" ".join(parts))

    def block(self, head: str, ind: int) -> str:
        m = re.match(r"([|>])([-+]?)([1-9]?)([-+]?)\s*\Z", head)
        if not m:
            raise YamlError(f"{self.where()}: a block scalar head this reader does not know")
        style, chomp = m.group(1), m.group(2) or m.group(4)
        self.i += 1
        body: list[str] = []
        width = None
        while self.i < len(self.lines):
            line = self.lines[self.i]
            if not line.strip():
                body.append("")
                self.i += 1
                continue
            n = len(line) - len(line.lstrip(" "))
            if n <= ind:
                break
            width = n if width is None else width
            if n < width:
                break
            body.append(line[width:])
            self.i += 1
        while body and body[-1] == "" and chomp != "+":
            body.pop()
        if style == "|":
            text = "\n".join(body)
        else:
            # Folded: the lines of a paragraph join with a space, paragraphs with a newline.
            paragraphs, run = [], []
            for line in body:
                if line:
                    run.append(line)
                else:
                    paragraphs.append(" ".join(run))
                    run = []
            paragraphs.append(" ".join(run))
            text = "\n".join(paragraphs)
        if chomp == "-" or not body:
            return text
        return text + "\n"

    def seq(self, ind: int) -> list:
        out: list = []
        while not self.done() and self.indent() == ind:
            text = self.content()
            if not (text == "-" or text.startswith("- ")):
                break
            rest = text[1:].lstrip(" ")
            if not rest:
                self.i += 1
                if self.done() or self.indent() <= ind:
                    out.append(None)
                else:
                    out.append(self.node(self.indent()))
                continue
            col = ind + (len(text) - len(rest))
            if rest == "-" or rest.startswith("- ") or _KEY.match(rest):
                # The item's own block starts on the dash line: read it as if it began there.
                self.lines[self.i] = " " * col + rest
                out.append(self.node(col))
            else:
                out.append(self.scalar(rest, ind))
        return out

    def map(self, ind: int) -> dict:
        out: dict = {}
        while not self.done() and self.indent() == ind:
            text = self.content()
            m = _KEY.match(text)
            if not m:
                break
            raw = text[: m.end()].rstrip()[:-1].rstrip()
            where = self.where()
            if raw[:1] == '"':
                key: object = _double(raw, 0, where)[0]
            elif raw[:1] == "'":
                key = _single(raw, 0, where)[0]
            else:
                key = _plain(raw)
            rest = text[m.end() :].strip()
            if rest:
                out[key] = self.scalar(rest, ind)
                continue
            self.i += 1
            if self.done():
                out[key] = None
            elif self.indent() > ind:
                out[key] = self.node(self.indent())
            elif self.indent() == ind and self.content().startswith("-"):
                out[key] = self.seq(ind)
            else:
                out[key] = None
        return out


def load(text: str) -> object:
    """The first document of a YAML text, as dicts, lists, strings, numbers, booleans and None."""
    p = _Parser(text)
    if p.done():
        return None
    value = p.node(p.indent())
    if not p.done():
        raise YamlError(f"{p.where()}: text this reader could not place")
    return value


def _printable(ch: str) -> bool:
    c = ord(ch)
    return (
        0x20 <= c <= 0x7E
        or c == 0x85
        or 0xA0 <= c <= 0xD7FF
        or 0xE000 <= c <= 0xFFFD
        or 0x10000 <= c <= 0x10FFFF
    )


def quoted(text: str) -> str:
    """A string in YAML double quotes: anything a reader might not keep as it is, escaped."""
    out = ['"']
    for ch in text:
        if ch == '"':
            out.append('\\"')
        elif ch == "\\":
            out.append("\\\\")
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\t":
            out.append("\\t")
        elif ch in "\ufeff\x85\u2028\u2029" or not _printable(ch):
            c = ord(ch)
            out.append(f"\\u{c:04x}" if c <= 0xFFFF else f"\\U{c:08x}")
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def _scalar(value: object) -> str:
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, str):
        return quoted(value)
    raise TypeError(f"not a YAML scalar: {type(value).__name__}")


def _key(key: object) -> str:
    text = str(key)
    return text if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", text) else quoted(text)


def _lines(value: object, ind: int) -> list[str]:
    pad = " " * ind
    if isinstance(value, dict):
        if not value:
            return [pad + "{}"]
        out = []
        for k, v in value.items():
            if isinstance(v, (dict, list)) and v:
                out.append(f"{pad}{_key(k)}:")
                out.extend(_lines(v, ind + 2))
            else:
                out.append(f"{pad}{_key(k)}: {_inline(v)}")
        return out
    if isinstance(value, list):
        if not value:
            return [pad + "[]"]
        out = []
        for item in value:
            sub = _lines(item, ind + 2)
            out.append(pad + "- " + sub[0][ind + 2 :])
            out.extend(sub[1:])
        return out
    return [pad + _scalar(value)]


def _inline(value: object) -> str:
    if isinstance(value, dict):
        return "{}"
    if isinstance(value, list):
        return "[]"
    return _scalar(value)


def dump(value: object) -> str:
    """Block YAML for dicts, lists and scalars, two spaces a level, ending in a newline."""
    return "\n".join(_lines(value, 0)) + "\n"
