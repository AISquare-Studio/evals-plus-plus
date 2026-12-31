"""Where a TypeScript tool's own argument stands in a call that runs a shell, code or SQL.

The same narrow rule as flow.py, for text that is not parsed: the tool's own `execute` is read,
the calls looked for are the tables below, and a flag is red only when all of it can be seen.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator

from evals_plus_plus.flow import (
    EVAL,
    GAP,
    LINE_FLAG,
    MAYBE,
    SHELL,
    SHELLS,
    SQL,
    STATEMENT,
    UNSEEN_WHY,
    WHOLE_WHY,
    WHY,
    listed,
)
from evals_plus_plus.jsagents import JsList
from evals_plus_plus.jstext import Script
from evals_plus_plus.source import Repo

# The tables, as in flow.py.
LINE = {"child_process": ("exec", "execSync"), "shelljs": ("exec",)}
STARTS = {  # a shell with `shell: true`, or when it is given as ("sh", ["-c", line])
    "child_process": ("spawn", "spawnSync", "execFile", "execFileSync"),
    "execa": ("execa", "execaSync"),
}
CODE = {
    "": ("eval", "globalThis.eval", "Function"),
    "vm": ("runInNewContext", "runInThisContext", "runInContext"),
}
DATABASE = {
    "pg": ("query",),
    "mysql": ("query",),
    "mysql2": ("query", "execute"),
    "better-sqlite3": ("prepare", "exec"),
    "sqlite3": ("all", "each", "exec", "get", "run"),
    "postgres": ("unsafe",),
    "knex": ("raw",),
    "drizzle-orm": ("raw",),
    "@prisma/client": ("$queryRawUnsafe", "$executeRawUnsafe"),
    "@neondatabase/serverless": ("query",),
    "sequelize": ("query",),
}
ANYWHERE = {"$queryRawUnsafe", "$executeRawUnsafe", "execute"}

_NAME = r"[A-Za-z_$][\w$]*"
_CALL = re.compile(
    rf"(?:(?<![\w$.])(?P<name>{_NAME}(?:\s*\??\.\s*{_NAME})*)|\)\s*\.\s*(?P<then>{_NAME}))"
    r"\s*(?:<[^()]{0,200}>\s*)?(?=\()"
)
_FUNCTION = re.compile(rf"(?:async\s*)?(?:function\b\s*\*?)?\s*(?:{_NAME})?\s*(?=\()")
_ARROW = re.compile(rf"(?:async\s+)?({_NAME})\s*=>")
_INTO = re.compile(r"\s*(?::[^={}]{0,300})?=>")
_SET = re.compile(rf"\b(?:const|let|var)\s+({_NAME})\s*(?::[^=;{{}}()]{{1,200}})?=(?![=>])")
_APART = re.compile(rf"\b(?:const|let|var)\s+(?=\{{([^{{}}]{{0,900}})\}}\s*=\s*({_NAME})\s*[;\n])")
_AGAIN = re.compile(rf"(?<![\w$.])({_NAME})\s*(\+?=)(?![=>])")
_RETURN = re.compile(r"\breturn\b")
_PROMISED = re.compile(rf"\b(?:const|let|var)\s+({_NAME})\s*=\s*(?:\w+\.)?promisify\(\s*([\w$.]+)")
_MADE = re.compile(rf"(?:await\s+|new\s+)*({_NAME}(?:\.{_NAME})*)")
# What may stand in a text that is only put together: strings, `${name}`, `+`, lists and names.
_TOKEN = re.compile(rf"\s+|['\"`,\[\](){{}}]|\+(?!\+)|\d+|{_NAME}(?:\.{_NAME})*")
_NUMBER = re.compile(r"(?:^|[(\[{,+])\s*\+")  # +x makes a number of it
_TEST = re.compile(r"\b(?:if|while|switch|throw)\b|&&|\|\||\?(?![.:])")
# A call of these before the one that is flagged stops nothing. Any other may be the check.
_KNOWN = {*LINE, *STARTS, *DATABASE, "vm"}
_QUIET = {"console", "JSON", "String", "promisify", "util", "require", "import"}
_QUIET |= {"return", "await", "async", "function", "catch", "for", "typeof", "void"}
_Z_TEXT = re.compile(r"(\w+)\s*\.\s*string\(\s*\)")
_Z_SAYS = re.compile(r"\s*\.\s*(?:describe|optional|nullable|nullish|default|meta)\s*(?=\()")


class _Read:
    def __init__(self, repo: Repo, tool, add: Callable):
        self.repo, self.tool, self.add = repo, tool, add
        self.held: dict[str, frozenset] = {}  # each name, with the arguments it may hold
        self.whole = ""  # the name that holds all the arguments, as in `args.command`

    def read(self) -> None:
        script, span = self.tool.code
        found = self._function(script, *span)
        if found is None:
            return
        self.s, first, (self.a, self.b) = found
        self.text = self._text_fields(script)
        a, b = self.s.trim(*first)
        if self.s.mask[a : a + 1] == "{":
            for key, name in self._apart(a + 1, self.s.pairs.get(a, a + 1)):
                self.held[name] = frozenset([key])
        else:
            name = re.match(_NAME, self.s.mask[a:b])
            self.whole = name.group() if name else ""
        self._body()

    def _function(self, script: Script, a: int, b: int) -> tuple | None:
        """A function's file, the span of its first parameter, and the span of its body."""
        found = JsList(self.repo, "", script, a).follow(script, a, b)
        if found is None:
            named = re.compile(rf"\bfunction\s+{re.escape(script.name(a, b))}\s*(?=\()")
            m = named.search(script.mask) if script.name(a, b) else None
            found = (script, m.start(), len(script.mask)) if m else None
        if found is None:
            return None
        s, a, b = found
        m = _ARROW.match(s.mask, a, b)
        if m is not None:
            return s, m.span(1), (m.end(), b)
        m = _FUNCTION.match(s.mask, a, b)
        if m is None or not s.args(m.end()):
            return None
        end = s.pairs[m.end()] + 1
        arrow = _INTO.match(s.mask, end, b)
        body = arrow.end() if arrow else s.mask.find("{", end)
        return s, s.args(m.end())[0], (body, b if arrow else s.pairs.get(body, b))

    def _apart(self, a: int, b: int) -> Iterator[tuple[str, str]]:
        """Each key and name of `{ city, state: where = "x" }`."""
        for x, y in self.s.split(a, b):
            words = re.findall(r"[\w$]+", self.s.mask[x:y].split("=")[0])
            if words:
                yield words[0], words[-1]

    def _text_fields(self, script: Script) -> set[str]:
        """The arguments a zod schema makes plain text: `z.string()`, with words about it."""
        span = self.tool.schema
        found = JsList(self.repo, "", script, 0).follow(script, *span) if span else None
        called = JsList(self.repo, "", script, 0).called(*found) if found else None
        if called is None or not called[0].endswith(".object"):
            return set()
        s, z = found[0], called[0][: -len(".object")]
        if not s.imports.get(z, ("", ""))[0].startswith("zod") or not s.args(called[1]):
            return set()
        out = set()
        for key, (a, b) in s.props(s.trim(*s.args(called[1])[0])[0])[0].items():
            a, b = s.trim(a, b)
            m = _Z_TEXT.match(s.mask, a, b)
            at = m.end() if m and m.group(1) == z else -1
            while 0 <= at < b:
                says = _Z_SAYS.match(s.mask, at, b)
                at = s.pairs.get(says.end(), -2) + 1 if says else -1
            if at == b:
                out.add(key)
        return out

    def uses(self, a: int, b: int) -> Iterator[tuple[int, frozenset, bool]]:
        """Each place in a span that reads an argument: where, the arguments it may hold, and
        whether it is read just as it is."""
        for m in re.finditer(rf"(?<![\w$.]){_NAME}", self.s.mask[a:b]):
            name, at, end = m.group(), a + m.start(), a + m.end()
            after = self.s.mask[end : end + 200]
            if after.lstrip()[:1] == ":" and self.s.mask[a:at].rstrip()[-1:] in ("{", ",", ""):
                continue  # a key
            if name == self.whole and name not in self.held:
                part = re.match(rf"\s*\.\s*({_NAME})(?!\s*(?:[(\[.]|\?\.))", after)
                deep = re.match(rf"\s*\??\.\s*({_NAME})", after)
                key = part or deep
                args = frozenset([key.group(1)]) if key else self.text | {"*"}
                yield at, args, part is not None
            elif name in self.held:
                yield at, self.held[name], not re.match(r"\s*(?:[(\[.!]|\?\.)", after)

    def carry(self, a: int, b: int) -> frozenset:
        """The arguments whose text an expression may hold: not those a call in it is given."""
        out = frozenset()
        for at, args, _ in self.uses(a, b):
            given = [i for i in self.s.inside(at) if i >= a and self.s.mask[i] == "("]
            if not any(re.search(r"[\w$>]\s*$", self.s.mask[max(a, i - 80) : i]) for i in given):
                out |= args
        return out

    def _composed(self, a: int, b: int) -> bool:
        """Whether an expression does nothing but put texts and names together."""
        at = a
        while at < b:
            m = _TOKEN.match(self.s.mask, at, b)
            if m is None:
                return False
            called = self.s.mask[m.end() : b].lstrip()[:1] in ("(", "[")
            if called and re.match(_NAME, m.group()):
                return False
            at = m.end()
        return not _NUMBER.search(self.s.mask, a, b)

    def _body(self) -> None:
        s, a, b = self.s, self.a, self.b
        plain: list[tuple[int, int]] = []
        setting: set[int] = set()  # where a name is set, and not read
        for m in _APART.finditer(s.mask, a, b):
            if m.group(2) == self.whole:  # const { command } = args;
                self.held.update((name, frozenset([key])) for key, name in self._apart(*m.span(1)))
                setting.add(m.start(2))
        params, sets = set(self.held), []
        for pattern in (_SET, _AGAIN):
            for m in pattern.finditer(s.mask, a, b):
                if m.start(1) not in setting:
                    setting.add(m.start(1))
                    adds = pattern is _AGAIN and m.group(2) == "+="
                    sets.append((m.group(1), m.end(), s._stop(m.end()), adds))
        grown = True
        while grown:
            grown = False
            for name, x, y, _ in sets:
                now = self.held.get(name, frozenset()) | self.carry(x, y)
                if now and now != self.held.get(name):
                    self.held[name], grown = now, True
        found = [(m, *sink) for m in _CALL.finditer(s.mask, a, b) for sink in self.sinks(m)]
        found = [row for row in found if self.carry(*row[2])]
        if not found:
            return
        plain += [(x, y) for _, x, y, _ in sets if self._composed(x, y)]
        given = [(m.end(), s._stop(m.end())) for m in _RETURN.finditer(s.mask, a, b)]
        given += [(a, b)] if s.mask[a:b].lstrip()[:1] != "{" else []
        for x, _ in [s.trim(*span) for span in given]:  # return { command, output }
            given += s.props(x)[0].values() if s.mask[x : x + 1] == "{" else []
        plain += [span for span in (*given, *(row[2] for row in found)) if self._composed(*span)]
        names = [name for name, _, _, adds in sets if not adds]
        loose = {
            arg
            for name in names
            if names.count(name) > 1 or name in params
            for arg in self.held.get(name, ())
        }
        for at, args, exact in self.uses(a, b):
            if at not in setting and not (exact and any(x <= at < y for x, y in plain)):
                loose |= args
        for m, rule, span, why, sure in found:
            red = sure and self.tool.sure and not self.stopped(m.start())
            red = red and bool((self.carry(*span) & self.text) - loose)
            says = why if red or why in (WHOLE_WHY, UNSEEN_WHY) else why + MAYBE
            self.add(rule, s.rel, s.line(m.start()), f"{self.tool.name} {says}.", red)

    def stopped(self, at: int) -> bool:
        """Whether anything before a call may stop it: a test, or a call that is not one of a few
        libraries', which may refuse."""
        for m in _CALL.finditer(self.s.mask, self.a, at):
            name = re.split(r"\W", m.group("name") or "return")[0]
            if name not in _QUIET and not any(
                listed({k: ("",)}, self._where(m.group("name"), m.start())[0], "") for k in _KNOWN
            ):
                return True
        return bool(_TEST.search(self.s.mask, self.a, at))

    def _where(self, name: str, at: int, hops: int = 0) -> tuple[str, str]:
        """The package a function or a method is from, and its name there."""
        s = self.s
        name = s.once(_promised).get(name, name)
        first, _, tail = re.sub(r"[\s?]", "", name).rpartition(".")
        base = first.split(".")[0] or tail
        if base in s.imports:
            module, real = s.imports[base]
            if not module.startswith((".", "@/", "~/")):
                return module, tail if first or real in ("*", "default") else real
        if not first or first == "globalThis":
            return "", re.sub(r"\s", "", name)
        if hops > 3:
            return "?", tail
        # const pool = new Pool(); await pool.query(...)
        a = at
        found = JsList(self.repo, "", s, at).follow(s, a, a + len(base))
        m = _MADE.match(found[0].mask, found[1], found[2]) if found else None
        if m is None:
            return "?", tail  # an object that is not known: math.eval(x) is no eval
        if found[0] is s:
            return self._where(m.group(1), m.start(1), hops + 1)[0], tail
        module = found[0].imports.get(m.group(1).split(".")[0], ("?", ""))[0]
        return module, tail

    def _words(self, a: int, b: int) -> str:
        """The text an expression comes to, with a GAP for each part that is not known."""
        a, b = self.s.trim(a, b)
        name = self.s.name(a, b)
        if name:
            found = JsList(self.repo, "", self.s, a).follow(self.s, a, b)
            if found is None or found[0].name(*found[1:]):
                return GAP
            s, a, b = found
        else:
            s = self.s
        out, at = [], a
        while at < b:
            quote = s.mask[at]
            if quote in "'\"`":
                at += 1
                while at < b and s.mask[at] != quote:
                    hole = s.mask.startswith("${", at)
                    out.append(GAP if hole else s.text[at])
                    at = s.pairs.get(at + 1, at) + 1 if hole else at + 1
            elif re.match(_NAME, s.mask[at:b]):
                out.append(GAP)
                at += len(re.match(_NAME, s.mask[at:b]).group()) - 1
            at += 1
        return "".join(out)

    def sinks(self, m: re.Match) -> Iterator[tuple]:
        """Each argument of a call that a shell, eval or a database would read."""
        s, args = self.s, self.s.args(m.end())
        if not args:
            return
        if m.group("name"):
            module, name = self._where(m.group("name"), m.start())
        else:  # require("child_process").execSync(...)
            opens = s.closes.get(m.start(), 0)
            called = s.mask[max(0, opens - 40) : opens].rstrip()
            held = s.string(opens + 1) if called.endswith("require") else None
            module, name = (held or "?").replace("node:", ""), m.group("then")
        shell = {"shell": "", **self._options(args[1:])}["shell"] if len(args) > 1 else ""
        if listed(LINE, module, name):
            yield SHELL, args[0], WHY[SHELL], True
        elif listed(CODE, module, name):
            yield EVAL, args[-1] if name == "Function" else args[0], WHY[EVAL], True
        elif listed(STARTS, module, name):
            program = (s.string(s.trim(*args[0])[0]) or "").rsplit("/", 1)[-1]
            a, b = s.trim(*args[1]) if len(args) > 1 else (0, 0)
            items = s.split(a + 1, b - 1) if s.mask[a : a + 1] == "[" else []
            flags = [s.string(s.trim(*i)[0]) or "" for i in items]
            at = next((i for i, f in enumerate(flags) if LINE_FLAG.fullmatch(f)), -1)
            if program.removesuffix(".exe") in SHELLS and 0 <= at < len(items) - 1:
                yield SHELL, items[at + 1], WHY[SHELL], True
            elif shell == "yes":
                yield (
                    SHELL,
                    (args[0][0], args[min(1, len(args) - 1)][1]),
                    WHY[SHELL],
                    len(args) == 2,
                )
            elif shell == "unseen":
                yield SHELL, args[0], UNSEEN_WHY, False
        known = listed(DATABASE, module, name)
        if known or name in ANYWHERE:
            words = self._words(*args[0])
            whole = not words.replace(GAP, "").strip()
            seen = bool(STATEMENT.match(words)) and not whole
            if known or seen:
                yield SQL, args[0], WHOLE_WHY if whole else WHY[SQL], known and seen

    def _options(self, args: list) -> dict[str, str]:
        """Whether a call's options ask for a shell: "yes", or "unseen" when they are elsewhere."""
        s = self.s
        for a, b in (s.trim(*x) for x in args):
            if s.mask[a : a + 1] == "{":
                keys, spreads = s.props(a)
                value = s.mask[slice(*keys["shell"])].strip() if "shell" in keys else "false"
                known = {"false": "", "true": "yes"}.get(
                    value, "yes" if value[:1] in "'\"" else "unseen"
                )
                return {"shell": "unseen" if spreads and "shell" not in keys else known}
            if s.name(a, b):
                return {"shell": "unseen"}
        return {}


def _promised(script: Script) -> dict[str, str]:
    """`const run = promisify(exec)`: another name for exec."""
    return {m.group(1): m.group(2) for m in _PROMISED.finditer(script.mask)}


def read(repo: Repo, tool, add: Callable) -> None:
    """Each flag in the function that runs a tool, as `add(rule, file, line, says, red)`."""
    _Read(repo, tool, add).read()
