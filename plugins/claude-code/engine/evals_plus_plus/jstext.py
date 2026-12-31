"""TypeScript and JavaScript read as text, for the scan: no parser, so a cautious read.

Comments and string contents are blanked first, so a bracket or a word inside one never counts.
What is left is read by its brackets: an object's keys, a call's arguments, where a name is set,
where it is changed later and where else it is used. No pattern here can take longer than its text
is long, and every loop asks the scan's clock, so a file is read to its end or said to be too much.
"""

from __future__ import annotations

import re
from bisect import bisect_left, bisect_right
from collections.abc import Iterator

_STOP = re.compile(r"//|/\*|[/'\"`{}()\[\]]")
_IN_STRING = {q: re.compile(rf"(?:\\.|[^{q}\\\n])*", re.DOTALL) for q in "'\""}
_IN_REGEX = re.compile(r"(?:\\.|[^/\\\n\[])*")
_IN_SET = re.compile(r"(?:\\.|[^\]\\\n])*")
_WORD = re.compile(r"[a-z]*")
# A slash after one of these starts a regular expression; after anything else it divides, or
# closes a JSX tag.
_BEFORE_REGEX = re.compile(r"(^|[=(,:;!&|?{\[+\-*%~^]|=>|\b(return|typeof|case|in|of|await))\s*$")
_TEMPLATE = re.compile(r"\\.|`|\$\{", re.DOTALL)
_KEY = re.compile(
    r"\s*(?:(?:async|get)\s+)?(?:\*\s*)?([A-Za-z_$][\w$]*|'[^']*'|\"[^\"]*\")\s*(\??[:(]|$)"
)
_NAME = re.compile(r"[A-Za-z_$][\w$]*$")
# A blanked comment can be a very long run of spaces, so no pattern here may start again at each
# space of one, and none may read on to the end of the file from each place it could start.
_CAST = re.compile(r"(?<!\s)\s+(?:as|satisfies)\s[\w$.<>,\s\[\]|]+$")
_IMPORT = re.compile(r"\bimport\b")
_IMPORTED = re.compile(r"[^;'\"()]*")
_REQUIRE = re.compile(
    r"\b(?:const|let|var)\s+([\w$]+|\{[^{}]*\})\s*=\s*"
    r"(?:require|await\s+import)\(\s*(['\"])"
)
_APART = re.compile(r"\b(?:const|let|var)\s+\{([^{}]{0,2000})\}\s*=\s*([\w$]+)\s*(?=[;\n])")
_DECLARED = re.compile(
    r"\b(?:const|let|var)\s+(?:([A-Za-z_$][\w$]*)|(\{[^{}]*\}))"
    r"(?:\s*:(?:(?!\b(?:const|let|var|function|class|export|import)\b)[^=;])*|\s*)=(?![=>])\s*"
)
_TAKEN = re.compile(r"\b([\w$]+)\b(?!\s*:)")
# `name =`, `name.key =`, `name[` and `name.push(`: where a name set earlier may change.
_USED = re.compile(
    r"(?<![\w$.])([A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)*)\s*(\[|\(|(?:\?\?|\|\||&&)?=(?![=>]))"
)
_DELETES = re.compile(r"\bdelete\s+([A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)*)\s*(\[)?")
_SETS = re.compile(r"\s*(?:\?\?|\|\||&&)?=(?![=>])\s*")
_DECLARES = re.compile(r"\b(?:const|let|var)\s+$")
_FUNCTION = re.compile(
    r"(?:\bfunction\s*\*?\s*([\w$]+)\s*(?:<[^{}]*?>)?\s*\([^{}]*$"
    r"|\b(?:const|let|var)\s+([\w$]+)\s*(?::[^={}]+)?=\s*(?:async\s*)?\([^{}]*$"
    r"|(?:^|\n)\s*(?:(?:public|private|protected|static|async)\s+)*([\w$]+)\s*\([^{}()]*\)[^{}]*$)"
)
_NOT_FUNCTIONS = {"if", "for", "while", "switch", "catch", "with", "function"}
_BODY = re.compile(r"\)\s*(?::[^(){}=;]*)?$")
_LAST_WORD = re.compile(r"([A-Za-z_$][\w$]*)\s*$")
_IF = re.compile(r"[ \t}]*(?:else\s+)?if\s*\(")
_GOES_ON = (".", "?", ":", "&", "|", "+", "as ", "satisfies ")
_PAIR = {")": "(", "]": "[", "}": "{"}


class _NoLimit:
    def check(self, work: int = 1) -> None:
        """A file read on its own, outside a scan, may take what it takes."""


NO_LIMIT = _NoLimit()


class Script:
    """One file: `text` as written, `mask` with comments and string contents as spaces, and
    `pairs`, each opening bracket's closing one. `broken` is 1 + the first bracket that does not
    pair up, or 0."""

    def __init__(self, rel: str, text: str, clock: object = NO_LIMIT):
        self.rel, self.text, self.clock = rel, text, clock
        self.pairs: dict[int, int] = {}
        self.broken = 0
        # Up to here, no string of each quote, and no regular expression's `[`, is ever closed.
        self._open = {"'": 0, '"': 0, "[": 0}
        self.mask = self._mask()
        self.starts = [0] + [m.end() for m in re.finditer("\n", text)]
        self.opens = sorted(self.pairs)
        self.closes = {b: a for a, b in self.pairs.items()}
        self.parent: dict[int, int] = {}  # each opening bracket's nearest one around it, or -1
        stack: list[int] = []
        for at in self.opens:
            clock.check()
            while stack and self.pairs[stack[-1]] < at:
                stack.pop()
            self.parent[at] = stack[-1] if stack else -1
            stack.append(at)
        self.imports = self._imports()
        self._names: dict[tuple[str, int], list[tuple[int, bool]]] | None = None
        self._changes: dict[str, list[tuple]] | None = None
        self._stops: dict[int, int] = {}
        self._places: dict[str, list[int]] = {}
        self._once: dict = {}
        self.uses: dict[tuple, str | None] = {}  # what each use of a name does to it
        self._under: dict[int, list[tuple[int, int]]] = {}

    def line(self, at: int) -> int:
        return bisect_right(self.starts, max(at, 0))

    def _regex(self, i: int) -> int:
        """Where the regular expression that starts at `i` ends, or 0 when none does."""
        text, at = self.text, i + 1
        if text[at : at + 1] in ("/", "*", ""):
            return 0
        while True:
            self.clock.check()
            at = _IN_REGEX.match(text, at).end()
            if text[at : at + 1] == "/":
                return _WORD.match(text, at + 1).end()
            if text[at : at + 1] != "[" or at < self._open["["]:
                return 0
            stop = _IN_SET.match(text, at + 1).end()
            if text[stop : stop + 1] != "]":
                self._open["["] = stop
                return 0
            at = stop + 1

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
                self.clock.check()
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
            self.clock.check()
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
                stop = -1 if at < self._open[what] else _IN_STRING[what].match(text, at).end()
                if stop < 0 or text[stop : stop + 1] != what:
                    self._open[what] = max(self._open[what], stop)
                    out.append(" ")  # an apostrophe in JSX text, not a string
                    continue
                out.append(what)
                blank(at, stop)
                out.append(what)
                at = stop + 1
            elif what == "`":
                out.append("`")
                at = template(at)
            elif what == "/":
                near = max(0, i - 80)  # enough to see what a slash follows, on a line of any length
                before = text[max(near, text.rfind("\n", near, i) + 1) : i]
                stop = self._regex(i) if _BEFORE_REGEX.search(before) else 0
                if stop:
                    blank(i, stop)
                    at = stop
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
        mask, rows = self.mask, []
        starts = [m.end() for m in _IMPORT.finditer(mask)]
        for i, at in enumerate(starts):
            # An import runs to its quote, and never into the next one.
            stop = _IMPORTED.match(mask, at, starts[i + 1] if i + 1 < len(starts) else len(mask))
            names = stop.group().split()
            if names[-1:] == ["from"] and names[0] != "type":
                rows.append((" ".join(names[:-1]), stop.end(), "default"))
        rows += [(" ".join(m.group(1).split()), m.end() - 1, "*") for m in _REQUIRE.finditer(mask)]
        found: dict[str, tuple[str, str]] = {}
        for names, quote, whole in rows:
            self.clock.check()
            module = self.string(quote) if mask[quote : quote + 1] in ("'", '"') else None
            if module is None:
                continue
            inner = re.search(r"\{([^{}]*)\}", names)
            for part in (inner.group(1) if inner else "").split(","):
                words = re.split(r" as |:", part.strip())
                if words[0].strip() and not words[0].startswith("type "):
                    found[words[-1].strip()] = (module, words[0].strip())
            for part in re.sub(r"\{[^{}]*\}", "", names).split(","):
                star = re.match(r"\s*\* ?as ([\w$]+)", part)
                if star:
                    found[star.group(1)] = (module, "*")
                elif re.fullmatch(r"\s*[\w$]+\s*", part):
                    found[part.strip()] = (module, whole)
        for m in _APART.finditer(mask):  # import * as ai from "ai"; const { tool } = ai
            module, real = found.get(m.group(2), ("", ""))
            for part in m.group(1).split(",") if real == "*" else []:
                words = [w.strip() for w in part.split(":")]
                if words[0]:
                    found.setdefault(words[-1], (module, words[0]))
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
            self.clock.check()
            while a < b and self.mask[a].isspace():
                a += 1
            while a < b and self.mask[b - 1].isspace():
                b -= 1
            if a < b and self.mask[a] == "(" and self.pairs.get(a) == b - 1:
                a, b = a + 1, b - 1
                continue
            cast = _CAST.search(self.mask, max(a, b - 300), b)
            if cast and cast.start() > a and next(self.inside(cast.start()), -1) < a:
                b = cast.start()
                continue
            return a, max(a, b)

    def split(self, a: int, b: int) -> list[tuple[int, int]]:
        """The parts of a span between its own commas."""
        parts, start = [], a
        while a < b:
            self.clock.check()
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

    def opening(self, at: int) -> int:
        """The `(` of a call whose name ends at `at`, past its type arguments, or -1."""
        m = re.compile(r"\s*(?:<[^()]{0,1000}>\s*)?\(").match(self.mask, at)
        return m.end() - 1 if m else -1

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
        return self.mask[a:b] if b - a <= 200 and _NAME.match(self.mask[a:b]) else ""

    def once(self, make):
        """What `make` reads in the whole file, read one time."""
        if make not in self._once:
            self._once[make] = make(self)
        return self._once[make]

    def inside(self, at: int) -> Iterator[int]:
        """Each opening bracket whose pair holds `at`, from the inside out."""
        i = bisect_left(self.opens, at) - 1
        a = self.opens[i] if i >= 0 else -1
        while a >= 0:
            self.clock.check()
            if self.pairs[a] > at:
                yield a
            a = self.parent[a]

    def around(self, at: int) -> list[tuple[int, int]]:
        """Each `{}` block that holds `at`, from the inside out."""
        return [(a, self.pairs[a]) for a in self.inside(at) if self.mask[a] == "{"]

    # Where a name is set, and where it changes.

    def _statement(self, at: int, floor: int) -> Iterator[tuple[int, str]]:
        """Going back from `at` to `floor` or to where its statement starts: the parameters of
        each arrow function `at` is in the body of, with where they are."""
        i, end = at - 1, max(floor, at - 2000)
        while i > end:
            self.clock.check()
            ch = self.mask[i]
            if ch in ")]}" and i in self.closes:
                i = self.closes[i]
            elif ch in ",;":
                return
            elif ch == ">" and self.mask[i - 1] == "=":
                near = max(0, end, i - 300)
                before = self.mask[near : i - 1].rstrip()
                stop = near + len(before)
                if self.mask[stop - 1 : stop] == ")" and stop - 1 in self.closes:
                    i = self.closes[stop - 1]
                    yield i, self.mask[i + 1 : stop - 1]
                else:
                    word = _LAST_WORD.search(before[-200:])
                    i = stop - len(word.group()) if word else i - 1
                    if word:
                        yield i, word.group(1)
            elif ch == "\n":
                ahead = self.mask[i : min(at, i + 200)].lstrip()
                behind = self.mask[max(0, end, i - 200) : i].rstrip()[-1:]
                if ahead and not ahead.startswith(_GOES_ON) and behind not in (*"=>,(+-*/&|?:{[.",):
                    return
            i -= 1

    def _head(self, brace: int) -> str:
        """The parameters of the function whose body opens at `brace`, or "". An arrow function's
        are read by `_statement`."""
        near = max(0, brace - 300)
        m = _BODY.search(self.mask[near:brace].rstrip())
        start = self.closes.get(near + m.start()) if m else None
        if start is None:
            return ""
        word = _LAST_WORD.search(self.mask[max(0, start - 100) : start])
        if word and word.group(1) in _NOT_FUNCTIONS - {"function"}:
            return ""
        return self.mask[start + 1 : near + m.start()]

    def _home(self, name: str, at: int) -> tuple[int | None, list[tuple[int, bool]]]:
        """The block a name read at `at` belongs to, -1 for the file, and the places that set it.
        A function's parameter has no place; None when the name is not set in this file."""
        if self._names is None:
            self._names = {}
            for m in _DECLARED.finditer(self.mask):
                block = next((a for a in self.inside(m.start()) if self.mask[a] == "{"), -1)
                taken = m.group(2) is not None
                for word in _TAKEN.findall(m.group(2)) if taken else [m.group(1)]:
                    self._names.setdefault((word, block), []).append((m.end(), taken))
        given = re.compile(rf"(?<![\w$.]){re.escape(name)}(?![\w$])")
        for block in [*self.inside(at), -1]:
            for where, params in self._statement(at, block):
                if given.search(params):
                    return where, []
            if block < 0 or self.mask[block] == "{":
                found = self._names.get((name, block))
                if found:
                    return block, found
                if block >= 0 and given.search(self._head(block)):
                    return block, []
            at = block
        return None, []

    def declared(self, name: str, at: int) -> list[tuple[int, int]] | None:
        """The value of each `const name = ...` seen from `at`, the innermost block's first. A
        name taken apart from a call's answer has an empty span; None for a parameter, whose
        value only a run knows."""
        block, found = self._home(name, at)
        if block is None:
            return []
        return [(a, a if taken else self._stop(a)) for a, taken in found] or None

    def changed(self, path: str, at: int) -> list[tuple[str, str, int, int]]:
        """What the file does to a name after it is set, as (how, key, start, end): `key` sets one
        key, `all` sets or merges the whole, `item` adds to a list, and `unknown` is any other."""
        if self._changes is None:
            self._changes = {}
            for m in _USED.finditer(self.mask):
                self.clock.check()
                self._change(m)
            for m in _DELETES.finditer(self.mask):
                on = m.group(1) if m.group(2) else m.group(1).rpartition(".")[0]
                self._changes.setdefault(on, []).append(("unknown", "", m.start(), m.start()))
        rows = self._changes.get(path)
        if not rows:
            return []
        first = path.split(".")[0]
        home = self._home(first, at)[0]
        out = []
        for how, key, a, b in rows:
            if self._home(first, a if how != "unknown" else b)[0] == home:
                out.append((how, key, a, self._stop(a) if b < 0 else b))
        return out

    def home(self, name: str, at: int) -> int | None:
        return self._home(name, at)[0]

    def conditional(self, at: int, first: int) -> bool:
        """Whether a place is under an `if` or an `else` that `first` is not under."""
        if at not in self._under:
            self._under[at] = list(self._conditions(at))
        return any(not a < first < b for a, b in self._under[at])

    def _conditions(self, at: int) -> Iterator[tuple[int, int]]:
        """The span of each `if` and `else` around a place."""
        for a in [at, *(b for b in self.inside(at) if self.mask[b] == "{")]:
            before = self.mask[max(0, a - 2000) : a].rstrip()
            word = _LAST_WORD.search(before[-20:])
            start = self.mask.rfind("\n", 0, a) + 1
            if a == at:  # if (x) tools.search = search
                line = _IF.match(self.mask, start)
                close = self.pairs.get(line.end() - 1) if line else None
                if close is not None and close < at and "{" not in self.mask[close:at]:
                    yield close, self._stop(at)
            elif word and word.group(1) == "else":
                yield a, self.pairs[a]
            elif before.endswith(")"):
                paren = self.closes.get(max(0, a - 2000) + len(before) - 1, 0)
                if re.search(r"\b(?:if|switch)\s*$", self.mask[max(0, paren - 20) : paren]):
                    yield a, self.pairs[a]

    def places(self, name: str, at: int) -> list[int]:
        """Every place that reads or sets the name seen from `at`: not another block's name, a
        key of an object or a word after a dot."""
        if name not in self._places:
            word = re.compile(rf"(?<![\w$.]){re.escape(name)}(?![\w$])")
            found = [m.span() for m in word.finditer(self.mask)]
            self._places[name] = [a for a, b in found if not self._is_key(a, b)]
        home = self._home(name, at)[0]
        return [i for i in self._places[name] if self._home(name, i)[0] == home]

    def _is_key(self, a: int, b: int) -> bool:
        """Whether a word is an object's key, `tools: x`, and not a side of `x ? tools : y`."""
        after = self.mask[b : b + 40].lstrip().lstrip("?")
        return after[:1] == ":" and self.mask[max(0, a - 40) : a].rstrip()[-1:] != "?"

    def _change(self, m: re.Match) -> None:
        path, how = m.group(1), m.group(2)
        base, _, last = path.rpartition(".")

        def note(on: str, *row: object) -> None:
            self._changes.setdefault(on, []).append(row)

        if how == "[":
            close = self.pairs.get(m.end() - 1)
            sets = _SETS.match(self.mask, close + 1) if close is not None else None
            if sets:
                a, b = self.trim(m.end(), close)
                key = self.string(a) if self.mask.find(self.mask[a : a + 1], a + 1) == b - 1 else ""
                note(path, *(("key", key, sets.end(), -1) if key else ("unknown", "", a, a)))
        elif how == "(":
            args = self.args(m.end() - 1) if base and last in _MUTATES else []
            if path == "Object.assign" and args:
                target = self.mask[slice(*self.trim(*args[0]))]
                if len(target) <= 200:
                    for a, b in args[1:]:
                        note(target, "all", "", a, b)
            elif base and last in ("push", "unshift"):
                for a, b in args:
                    note(base, "item", "", a, b)
            elif base and last == "splice":
                note(base, "unknown", "", m.start(), m.start())
        elif not _DECLARES.search(self.mask, max(0, m.start() - 20), m.start()):
            note(path, "all", "", m.end(), -1)
            if base:
                note(base, "key", last, m.end(), -1)

    def _stop(self, a: int) -> int:
        """Where an expression ends: a `;`, or a line end outside every bracket that the next
        line does not go on from."""
        if a not in self._stops:
            self._stops[a] = self._end(a)
        return self._stops[a]

    def _end(self, a: int) -> int:
        i, end, begun = a, len(self.mask), False
        while i < end:
            self.clock.check()
            ch = self.mask[i]
            begun = begun or not ch.isspace()
            if ch in "([{" and i in self.pairs:
                i = self.pairs[i]
            elif ch in ";)]}":
                return i
            elif ch == "\n" and begun:
                rest = self.mask[i : i + 200].lstrip()
                if not rest.startswith(_GOES_ON):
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


_MUTATES = {"assign", "push", "unshift", "splice"}
