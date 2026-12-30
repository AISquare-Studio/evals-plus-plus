"""TypeScript and JavaScript read as text, for the scan: no parser, so a cautious read.

Comments and string contents are blanked first, so a bracket or a word inside one never counts.
What is left is read by its brackets: an object's keys, a call's arguments, where a name is set.
"""

from __future__ import annotations

import re
from bisect import bisect_left, bisect_right
from collections.abc import Iterator

_STOP = re.compile(r"//|/\*|[/'\"`{}()\[\]]")
_LINE_STRING = {q: re.compile(rf"(?:\\.|[^{q}\\\n])*{q}", re.DOTALL) for q in "'\""}
_REGEX = re.compile(r"/(?![/*])(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\n\[])+/[a-z]*")
# A slash after one of these starts a regular expression; after anything else it divides, or
# closes a JSX tag.
_BEFORE_REGEX = re.compile(r"(^|[=(,:;!&|?{\[+\-*%~^]|=>|\b(return|typeof|case|in|of|await))\s*$")
_TEMPLATE = re.compile(r"\\.|`|\$\{", re.DOTALL)
_KEY = re.compile(
    r"\s*(?:(?:async|get)\s+)?(?:\*\s*)?([A-Za-z_$][\w$]*|'[^']*'|\"[^\"]*\")\s*(\??[:(]|$)"
)
_NAME = re.compile(r"[A-Za-z_$][\w$]*$")
# A blanked comment can be a very long run of spaces, so no pattern here may start again at each
# space of one.
_CAST = re.compile(r"(?<!\s)\s+(?:as|satisfies)\s[\w$.<>,\s\[\]|]+$")
_IMPORT = re.compile(r"\bimport\s+(?!type\b)([^;'\"()]*?)\bfrom\s*(['\"])")
_DECLARED = re.compile(
    r"\b(?:const|let|var)\s+(?:([A-Za-z_$][\w$]*)|(\{[^{}]*\}))"
    r"(?:\s*:(?:(?!\b(?:const|let|var|function|class|export|import)\b)[^=;])*|\s*)=(?![=>])\s*"
)
_TAKEN = re.compile(r"\b([\w$]+)\b(?!\s*:)")
_REQUIRE = re.compile(r"\b(?:const|let|var)\s+([\w$]+|\{[^{}]*\})\s*=\s*require\(\s*(['\"])")
_FUNCTION = re.compile(
    r"(?:\bfunction\s*\*?\s*([\w$]+)\s*(?:<[^{}]*?>)?\s*\([^{}]*$"
    r"|\b(?:const|let|var)\s+([\w$]+)\s*(?::[^={}]+)?=\s*(?:async\s*)?\([^{}]*$"
    r"|(?:^|\n)\s*(?:(?:public|private|protected|static|async)\s+)*([\w$]+)\s*\([^{}()]*\)[^{}]*$)"
)
_NOT_FUNCTIONS = {"if", "for", "while", "switch", "catch", "with", "function"}
_PAIR = {")": "(", "]": "[", "}": "{"}


class Script:
    """One file: `text` as written, `mask` with comments and string contents as spaces, and
    `pairs`, each opening bracket's closing one. `broken` is 1 + the first bracket that does not
    pair up, or 0."""

    def __init__(self, rel: str, text: str):
        self.rel, self.text = rel, text
        self.pairs: dict[int, int] = {}
        self.broken = 0
        self.mask = self._mask()
        self.starts = [0] + [m.end() for m in re.finditer("\n", text)]
        self.opens = sorted(self.pairs)
        self.parent: dict[int, int] = {}  # each opening bracket's nearest one around it, or -1
        stack: list[int] = []
        for at in self.opens:
            while stack and self.pairs[stack[-1]] < at:
                stack.pop()
            self.parent[at] = stack[-1] if stack else -1
            stack.append(at)
        self.imports = self._imports()
        self._names: dict[tuple[str, int], list[tuple[int, bool]]] | None = None

    def line(self, at: int) -> int:
        return bisect_right(self.starts, max(at, 0))

    def _mask(self) -> str:
        text, out, at = self.text, [], 0
        stack: list[tuple[str, int]] = []
        end = len(text)

        def blank(a: int, b: int) -> None:
            out.append(re.sub(r"[^\n]", " ", text[a:b]))

        def template(i: int) -> int:
            """From inside a template literal to its end, or to the code of a `${`."""
            start = i
            while True:
                m = _TEMPLATE.search(text, i)
                if m is None:
                    blank(start, end)
                    return end
                if m.group() == "`":
                    blank(start, m.start())
                    out.append("`")
                    return m.end()
                if m.group() == "${":
                    blank(start, m.start())
                    out.append("${")
                    stack.append(("`", m.end() - 1))
                    return m.end()
                i = m.end()

        while at < end:
            m = _STOP.search(text, at)
            if m is None:
                out.append(text[at:])
                break
            i, what = m.start(), m.group()
            out.append(text[at:i])
            at = m.end()
            if what == "//":
                stop = text.find("\n", i)
                at = end if stop < 0 else stop
                blank(i, at)
            elif what == "/*":
                stop = text.find("*/", at)
                at = end if stop < 0 else stop + 2
                blank(i, at)
            elif what in "'\"":
                s = _LINE_STRING[what].match(text, at)
                if s is None:
                    out.append(" ")  # an apostrophe in JSX text, not a string
                    continue
                out.append(what)
                blank(at, s.end() - 1)
                out.append(what)
                at = s.end()
            elif what == "`":
                out.append("`")
                at = template(at)
            elif what == "/":
                near = max(0, i - 80)  # enough to see what a slash follows, on a line of any length
                before = text[max(near, text.rfind("\n", near, i) + 1) : i]
                r = _REGEX.match(text, i) if _BEFORE_REGEX.search(before) else None
                at = r.end() if r else at
                if r:
                    blank(i, at)
                else:
                    out.append("/")
            elif what in "([{":
                stack.append((what, i))
                out.append(what)
            else:
                out.append(what)
                want = _PAIR[what]
                if stack and what == "}" and stack[-1][0] == "`":
                    self.pairs[stack.pop()[1]] = i
                    at = template(at)
                elif stack and stack[-1][0] == want:
                    self.pairs[stack.pop()[1]] = i
                elif not self.broken:
                    self.broken = i + 1
        if stack and not self.broken:
            self.broken = stack[-1][1] + 1
        return "".join(out)

    def _imports(self) -> dict[str, tuple[str, str]]:
        """Each imported name: the module it comes from and its name there, `*` for all of it."""
        found: dict[str, tuple[str, str]] = {}
        for pattern in (_IMPORT, _REQUIRE):
            for m in pattern.finditer(self.mask):
                quote = m.end() - 1
                module = self.string(quote)
                if module is None:
                    continue
                names = " ".join(m.group(1).split())
                inner = re.search(r"\{([^{}]*)\}", names)
                for part in (inner.group(1) if inner else "").split(","):
                    words = re.split(r"\s+as\s+|\s*:\s*", re.sub(r"^\s*type\s+", "", part).strip())
                    if words[0]:
                        found[words[-1].strip()] = (module, words[0].strip())
                outside = re.sub(r"\{[^{}]*\}", "", names)
                for part in outside.split(","):
                    star = re.match(r"\s*\*\s*as\s+([\w$]+)", part)
                    if star:
                        found[star.group(1)] = (module, "*")
                    elif re.fullmatch(r"\s*[\w$]+\s*", part):
                        found[part.strip()] = (module, "default" if pattern is _IMPORT else "*")
        return found

    def string(self, at: int) -> str | None:
        """The string literal that starts at `at`; None for a template with code in it."""
        quote = self.mask[at : at + 1]
        if quote not in ("'", '"', "`") or not quote:
            return None
        stop = self.mask.find(quote, at + 1)
        if stop < 0 or (quote == "`" and "${" in self.mask[at:stop]):
            return None
        return self.text[at + 1 : stop]

    def trim(self, a: int, b: int) -> tuple[int, int]:
        """A span without the space, brackets-for-grouping or type cast around it."""
        while True:
            while a < b and self.mask[a].isspace():
                a += 1
            while a < b and self.mask[b - 1].isspace():
                b -= 1
            if a < b and self.mask[a] == "(" and self.pairs.get(a) == b - 1:
                a, b = a + 1, b - 1
                continue
            cast = _CAST.search(self.mask, a, b)
            if cast and cast.start() > a and self._level(a, cast.start()):
                b = cast.start()
                continue
            return a, max(a, b)

    def _level(self, a: int, b: int) -> bool:
        """Whether `b` is outside every bracket opened since `a`."""
        while a < b:
            if self.mask[a] in "([{" and a in self.pairs:
                a = self.pairs[a]
                if a >= b:
                    return False
            a += 1
        return True

    def split(self, a: int, b: int) -> list[tuple[int, int]]:
        """The parts of a span between its own commas."""
        parts, start = [], a
        while a < b:
            ch = self.mask[a]
            if ch in "([{" and a in self.pairs:
                a = self.pairs[a]
            elif ch == ",":
                parts.append((start, a))
                start = a + 1
            a += 1
        parts.append((start, b))
        return [p for p in parts if self.mask[p[0] : p[1]].strip()]

    def args(self, paren: int) -> list[tuple[int, int]]:
        return self.split(paren + 1, self.pairs.get(paren, paren + 1))

    def props(self, brace: int) -> tuple[dict[str, tuple[int, int]], list[tuple[int, int]]]:
        """An object literal's keys, each with its value's span, and what it spreads. A
        shorthand key's value is the key; a method's is all of it."""
        keys: dict[str, tuple[int, int]] = {}
        spreads = []
        for a, b in self.split(brace + 1, self.pairs.get(brace, brace + 1)):
            start = a + len(self.mask[a:b]) - len(self.mask[a:b].lstrip())
            if self.mask.startswith("...", start):
                spreads.append((start + 3, b))
                continue
            m = _KEY.match(self.mask[start:b].rstrip())
            if m is None:
                if self.mask[start] == "[":
                    spreads.append((start, b))  # a computed key: its name is not known
                continue
            name = self.text[start + m.start(1) : start + m.end(1)].strip("'\"")
            if m.group(2) == ":" or m.group(2) == "?:":
                keys[name] = (start + m.end(), b)
            else:
                keys[name] = (start, b)
        return keys, spreads

    def name(self, a: int, b: int) -> str:
        """The span as one plain name, or ""."""
        a, b = self.trim(a, b)
        return self.mask[a:b] if _NAME.match(self.mask[a:b]) else ""

    def inside(self, at: int) -> Iterator[int]:
        """Each opening bracket whose pair holds `at`, from the inside out."""
        i = bisect_left(self.opens, at) - 1
        a = self.opens[i] if i >= 0 else -1
        while a >= 0:
            if self.pairs[a] > at:
                yield a
            a = self.parent[a]

    def around(self, at: int) -> list[tuple[int, int]]:
        """Each `{}` block that holds `at`, from the inside out."""
        return [(a, self.pairs[a]) for a in self.inside(at) if self.mask[a] == "{"]

    def declared(self, name: str, at: int) -> list[tuple[int, int]]:
        """The value of each `const name = ...` seen from `at`, the innermost block's first. A
        name taken apart from a call's answer has an empty span."""
        if self._names is None:
            self._names = {}
            for m in _DECLARED.finditer(self.mask):
                block = next((a for a in self.inside(m.start()) if self.mask[a] == "{"), -1)
                taken = m.group(2) is not None
                for word in _TAKEN.findall(m.group(2)) if taken else [m.group(1)]:
                    self._names.setdefault((word, block), []).append((m.end(), taken))
        for block in [*(a for a, _ in self.around(at)), -1]:
            found = self._names.get((name, block))
            if found:
                return [(a, a if taken else self._stop(a)) for a, taken in found]
        return []

    def _stop(self, a: int) -> int:
        """Where an expression ends: a `;`, or a line end outside every bracket that the next
        line does not go on from."""
        i, end, begun = a, len(self.mask), False
        while i < end:
            ch = self.mask[i]
            begun = begun or not ch.isspace()
            if ch in "([{" and i in self.pairs:
                i = self.pairs[i]
            elif ch in ";)]}":
                return i
            elif ch == "\n" and begun:
                rest = self.mask[i : i + 200].lstrip()
                if not rest.startswith((".", "?", ":", "&", "|", "+", "as ", "satisfies ")):
                    return i
            i += 1
        return end

    def function(self, at: int) -> str:
        """The name of the function around `at`, or ""."""
        for a, _ in self.around(at):
            before = self.mask[max(0, a - 400) : a]
            m = _FUNCTION.search(before)
            if m:
                name = next(g for g in m.groups() if g)
                if name not in _NOT_FUNCTIONS:
                    return name
        return ""
