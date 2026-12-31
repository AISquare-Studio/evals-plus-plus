"""Where a TypeScript tool's arguments go, and whether anything reads them on the way.

The same rule as flow.py, for text that is not parsed: the tool's `execute` is read once from top
to bottom, each name it sets, each test and each call in order, and so is any function of the repo
it hands an argument to. What this cannot tell apart, such as the two sides of an `if`, counts as
read, so it is orange and not red.
"""

from __future__ import annotations

import re

from evals_plus_plus.flow import (
    EVAL_WHY,
    FREE,
    GAP,
    LIMITED,
    NOTHING,
    PLAIN,
    SHELL_WHY,
    TIGHT,
    Val,
    checked,
    mix,
    sql_why,
)
from evals_plus_plus.jsagents import JsList
from evals_plus_plus.jstext import Script
from evals_plus_plus.source import Repo

_NAME = r"[A-Za-z_$][\w$]*"
# What happens in a body, in order: a name is set, a loop takes one, a test, a callback, a call.
_EVENT = re.compile(
    rf"\b(?P<declares>const|let|var)\s+(?P<to>{_NAME}|\{{[^{{}}]{{0,900}}\}}|\[[^\[\]]{{0,900}}\])"
    r"(?P<how>\s+of\b|\s*(?::[^=;{}()]{1,200})?=(?![=>]))"
    rf"|(?<![\w$.])(?P<name>{_NAME}(?:\.{_NAME}){{0,4}})\s*(?P<sets>(?:\+|\?\?|\|\||&&)?=(?![=>]))"
    r"|\b(?P<test>if|while|switch)\s*(?=\()"
    r"|(?P<guard>&&|(?<!\?)\?(?![.?:]))"
    rf"|(?<![\w$.])(?P<call>(?:new\s+)?{_NAME}(?:\s{{0,40}}\??\.\s{{0,40}}{_NAME}){{0,6}})\s*"
    r"(?:<[^()]{0,200}>\s*)?(?=\()"
    rf"|\)\s{{0,40}}\??\.\s{{0,40}}(?P<then>{_NAME})\s*(?=\()"
)
_FUNCTION = re.compile(rf"(?:async\s*)?(?:function\b\s*\*?)?\s*(?:{_NAME})?\s*(?=\()")
_ARROW = re.compile(rf"(?:async\s+)?({_NAME})\s*=>")
_INTO = re.compile(r"\s*(?::[^={}]{0,300})?=>")
_PART = re.compile(rf"\s*(?:\?\.|\.)\s*({_NAME})|\s*(?:\?\.)?\s*(?=[(\[])|\s*!(?!=)")
_BASE = re.compile(rf"(?:await\s+|new\s+|void\s+)*({_NAME})")
_MODULES = {
    "child_process": {"exec", "execSync", "spawn", "spawnSync", "execFile", "execFileSync"},
    "vm": {"runInNewContext", "runInThisContext", "runInContext", "Script", "compileFunction"},
    "shelljs": {"exec"},
    "execa": {"execa", "execaSync", "execaCommand", "execaCommandSync"},
}
_LINES = {"exec", "execSync"}  # each takes a line for a shell
_PROMISED = re.compile(rf"\b(?:const|let|var)\s+({_NAME})\s*=\s*(?:\w+\.)?promisify\(\s*([\w$.]+)")
_SHELL_ON = re.compile(r"\bshell\s*:\s*(?!false\b)")
_SHELLS = re.compile(r"(?:.*/)?(?:sh|bash|zsh|dash|cmd(?:\.exe)?|powershell|pwsh)")
_FLAGS = {"-c", "-lc", "-ic", "/c", "/C", "-Command", "-command"}
_SQL_CALLS = {
    *("query", "execute", "exec", "raw", "unsafe", "prepare", "all", "run", "get", "sql"),
    *("$queryRawUnsafe", "$executeRawUnsafe", "queryRaw", "executeSql", "runSql", "each", "none"),
    *("one", "many", "any", "oneOrNone", "manyOrNone", "executeQuery", "runQuery"),
}
_SQL_SURE = {"$queryRawUnsafe": "execute", "$executeRawUnsafe": "execute", "execute": "execute"}
# Methods that give back the text, or a part of it, they are called on.
_TEXT = {
    *("trim", "trimStart", "trimEnd", "toLowerCase", "toUpperCase", "slice", "substring", "substr"),
    *("split", "join", "toString", "concat", "padStart", "padEnd", "normalize", "at", "charAt"),
    *("valueOf", "repeat", "reverse", "flat", "values", "entries", "pop", "shift", "get", "sort"),
}
_EACH = {"map", "forEach", "flatMap", "filter", "some", "every", "find"}
_CLEANS = {"replace", "replaceAll", "match", "matchAll", "filter", "find"}
_ANSWERS = {
    *("includes", "indexOf", "startsWith", "endsWith", "length", "test", "has", "some", "every"),
    *("search", "charCodeAt", "codePointAt", "localeCompare", "findIndex", "size", "lastIndexOf"),
}
_NO_TEXT = re.compile(
    r"(?:Number|parseInt|parseFloat|BigInt|Boolean|Date|URL|isNaN|fetch|console)(?:\.\w+)?"
    r"|(?:\w+\.)*(?:quote|escape\w*|shellescape|shellEscape|param|identifier|encodeURIComponent)"
)
_CARRIES = re.compile(
    r"(?:String|Array\.from|Object\.(?:values|entries|fromEntries|assign)|JSON\.(?:stringify|parse)"
    r"|Buffer\.from|structuredClone|(?:path\.)?(?:join|resolve|normalize)|(?:\w+\.)*raw|text"
    r"|\w+\.unsafe|Promise\.(?:all|resolve))"
)
_CHECK = re.compile(
    r"valid|check|allow|safe|guard|sanit|ensure|verif|assert|confirm|approv|permit|deny|forbid"
    r"|block|enforce|reject|invariant|clean|parse",
    re.IGNORECASE,
)
_TELLS = re.compile(r"console|log|print|push|send|emit|write|save|track|fetch|set|add|append|res\.")

# zod's types that leave no room for free text, the ones that hold others, and what holds a
# string to a shape.
_ZOD = re.compile(r"\bz\s*\.\s*(?:coerce\s*\.\s*)?(\w+)")
_ZOD_PLAIN = re.compile(
    r"(u?int|float)(32|64)?|number|bigint|boolean|stringbool|enum|nativeEnum|literal|date|iso|guid"
    r"|uuid(v\d)?|nanoid|cuid2?|ulid|ksuid|xid|ipv[46]|hex|null|undefined"
)
_ZOD_HOLDS = {"array", "optional", "nullable", "nullish", "union", "tuple", "set", "readonly"}
_ZOD_SHAPED = re.compile(
    r"\.\s*(uuid|guid|nanoid|cuid2?|ulid|datetime|date|time|ip|hex)\s*\(\s*(?:\{[^{}]*\}\s*)?\)"
)
_ZOD_PATTERN = re.compile(r"\.\s*regex\s*\(")
_ZOD_LIMITED = re.compile(
    r"\.\s*(regex|refine|superRefine|transform|check|pipe|max|length|startsWith|endsWith|email"
    r"|url|includes|overwrite)\s*\("
)
MAX_DEPTH = 6


class JsFlow:
    """Follows a tool's arguments through a Script. `add(rule, file, line, who, why, checked)`
    gets what it finds."""

    def __init__(self, repo: Repo, who: str, add):
        self.repo, self.who, self.add = repo, who, add
        self.names: dict[str, Val] = {}
        self.read: set[str] = set()
        self.kinds: dict[str, int] = {}
        self.depth = 0
        self.seen: set[tuple] = set()

    def tool(self, script: Script, span: tuple[int, int], schema: tuple | None) -> None:
        reader = JsList(self.repo, "", script, span[0])
        found = self._function(script, *span)
        if found is None:
            return
        where, params, body = found
        self.kinds = _schema_kinds(reader, script, schema)
        if params:
            whole = Val(frozenset(["args"]), exact=True)
            self._bind(where, *params[0], whole)
        if self.names:
            self._body(where, *body)

    # The function that runs.

    def _function(self, script: Script, a: int, b: int, hops: int = 0) -> tuple | None:
        """A function's file, the spans of its parameters, and the span of its body."""
        reader = JsList(self.repo, "", script, a)
        found = reader.follow(script, a, b)
        if found is None:
            name = script.name(a, b)
            return self._named(script, name) if name and hops < 3 else None
        s, a, b = found
        m = _ARROW.match(s.mask, a, b)
        if m is not None:
            return s, [m.span(1)], (m.end(), b)
        m = _FUNCTION.match(s.mask, a, b)
        if m is None or s.pairs.get(m.end()) is None:
            return None
        end = s.pairs[m.end()] + 1
        arrow = _INTO.match(s.mask, end, b)
        body = arrow.end() if arrow else end
        return (s, s.args(m.end()), (body, b)) if body < b else None

    def _named(self, script: Script, name: str) -> tuple | None:
        """`function name(...) { ... }`, here or in the file it is imported from."""
        module, real = script.imports.get(name, ("", ""))
        if module:
            rel = self.repo.js_local(module, script.rel)
            script, name = (self.repo.script(rel) if rel else None), real
        if script is None or script.broken:
            return None
        paren = script.once(_functions).get(name)
        if paren is not None:
            close = script.pairs.get(paren, -1)
            brace = script.mask.find("{", close) if close > 0 else -1
            stop = script.pairs.get(brace)
            return (script, script.args(paren), (brace, stop + 1)) if stop else None
        spans = script.declared(name, len(script.mask)) or []
        if len(spans) == 1 and spans[0][0] < spans[0][1]:
            return self._function(script, *spans[0], hops=3)
        return None

    def _bind(self, s: Script, a: int, b: int, v: Val) -> None:
        """Set a name, or each name of `{ city, state: where }` and `[first]`, to a value."""
        a, b = s.trim(a, b)
        if s.mask[a : a + 1] not in ("{", "["):
            m = re.compile(_NAME).match(s.mask, a, b)
            if m is not None:
                self.names[m.group()] = v
            return
        if s.mask[a] == "[":
            for x, y in s.args(a):
                self._bind(s, x, y, v._replace(exact=False))
            return
        for key, (x, y) in s.props(a)[0].items():
            inner = s.mask[slice(*s.trim(x, y))]
            part = self._field(v, key)
            if inner[:1] in ("{", "["):
                self._bind(s, x, y, part)
            else:
                self.names[re.split(r"[=:\s]", inner)[0] or key] = part
        for x, y in s.props(a)[1]:
            self._bind(s, x, y, v._replace(exact=False))

    def _field(self, v: Val, key: str) -> Val:
        """One field of a value, with the type its schema gives it."""
        roots = frozenset(r for r in v.roots if r[0] != "?")
        if not roots:
            return Val(about=v.of())
        if not v.exact:
            return Val(roots, v.about)
        kind = self.kinds.get(key, FREE) if roots == {"args"} else FREE
        roots = frozenset(f"{r}.{key}" for r in roots)
        if kind == PLAIN:
            return Val(about=roots)
        if kind == LIMITED:
            self.read |= roots
        return Val(roots, v.about, exact=roots == {f"args.{key}"} and key not in self.kinds)

    # A body, in order.

    def _body(self, s: Script, a: int, b: int) -> None:
        commands = s.once(_commands)
        kept = set(self.read)
        for _ in range(2):  # a name set late in a loop is read early the next time round
            self.read = set(kept)
            for m in _EVENT.finditer(s.mask, a, b):
                self.repo.clock.check()
                self._event(s, m, commands, b)

    def _event(self, s: Script, m: re.Match, commands: dict, end: int) -> None:
        if m.group("declares") or m.group("sets"):
            stop = s._stop(m.end())
            if (m.group("how") or "").strip() == "of":
                stop = s.pairs.get(next(s.inside(m.start()), -1), m.end())
            v = self.value(s, m.end(), min(stop, end))
            if m.group("declares"):
                if (m.group("how") or "").strip() == "of":
                    v = v._replace(exact=False)
                self._bind(s, *m.span("to"), v)
            else:
                name = m.group("name")
                old = self.names.get(name, NOTHING)
                text = old.text + v.text if m.group("sets") == "+=" else None
                self.names[name] = mix([old, v], text)._replace(exact=False)
        elif m.group("test"):
            self._reads(s, m.end(), s.pairs.get(m.end(), m.end()))
        elif m.group("guard"):  # ok(line) && run(line)
            self._reads(s, _start(s, m.start(), " \t\n=!<>+-*/'\"&|"), m.start())
        elif m.group("call"):
            called = re.sub(r"\s|\?", "", re.sub(r"^new\s+", "", m.group("call")))
            self._call(s, called, m.start(), m.end(), commands)
        else:
            self._on(s, m.group("then"), m.start() + 1, m.end())
            self._database(s, m.group("then"), "", m.end())

    def _reads(self, s: Script, a: int, b: int) -> None:
        for m in re.compile(rf"(?<![\w$.]){_NAME}").finditer(s.mask, a, b):
            if m.group() in self.names:
                self.read |= self.names[m.group()].of()

    def _call(self, s: Script, called: str, at: int, paren: int, commands: dict) -> None:
        args, tail = s.args(paren), called.split(".")[-1]
        base = called.split(".")[0]
        if not args or called in ("if", "for", "while", "switch", "catch", "function", "return"):
            return
        if tail != called:
            self._on(s, tail, at + len(s.mask[at:paren].rstrip()) - len(tail), paren)
        module, real = commands.get(called) or commands.get(base) or ("", "")
        real = tail if real == "*" else real
        spans = s.pairs.get(paren, paren)
        if called in ("eval", "Function") or (module == "vm" and real in _MODULES["vm"]):
            v = mix([self.value(s, *x) for x in args])
            self._hit("argument-in-eval", EVAL_WHY.replace("Python", "JavaScript"), v, s, at)
        elif module and real in _MODULES[module]:
            on = _SHELL_ON.search(s.mask, paren, spans) is not None
            if module != "execa" and real in _LINES:
                self._hit("argument-in-shell", SHELL_WHY, self.value(s, *args[0]), s, at)
            elif on:
                v = mix([self.value(s, *x) for x in args[:2]])
                self._hit("argument-in-shell", SHELL_WHY, v, s, at)
            else:
                self._words(s, args, at)
        elif self._words(s, args, at) or self._database(s, tail, called.rpartition(".")[0], paren):
            return
        elif called == base and called not in self.names:
            self._hand_on(s, called, args)
        given = [self.value(s, *x) for x in args]
        alone = s.mask[max(0, at - 80) : at].rstrip()[-1:] in (";", "{", "}", "")
        if _CHECK.search(tail) or (alone and not module and not _TELLS.search(called)):
            self.read |= frozenset().union(*[v.of() for v in given])

    def _on(self, s: Script, word: str, at: int, paren: int) -> None:
        """A method that hands each item on, `files.map((f) => ...)`, or that keeps what it is
        given, `parts.push(line)`."""
        args = s.args(paren)
        if word in _EACH and args:
            found = self._function(s, *args[0])
            if found is not None and found[0] is s and found[1]:
                v = self.value(s, _start(s, at), s.mask.rfind(".", 0, at + 1))
                self._bind(s, *found[1][0], v._replace(exact=False))
        elif word in ("push", "unshift", "add", "append"):
            m = re.compile(rf"({_NAME})\s*\??\.\s*$").search(s.mask, max(0, at - 200), at)
            v = mix([NOTHING, *[self.value(s, *x) for x in args]], sep=" ")
            if m is not None and v.roots:
                old = self.names.get(m.group(1), NOTHING)
                self.names[m.group(1)] = mix([old, v])._replace(exact=False)

    def _hand_on(self, s: Script, called: str, args: list) -> Val | None:
        """A function of this repo that is given an argument: what it gives back."""
        given = [self.value(s, *x) for x in args]
        if not any(v.roots for v in given) or self.depth >= MAX_DEPTH:
            return None
        found = self._named(s, called)
        if found is None:
            return None
        where, params, body = found
        key = (where.rel, body, tuple(given), frozenset(self.read))
        names, kinds = self.names, self.kinds
        self.names, self.depth = {}, self.depth + 1
        try:
            for i, (x, y) in enumerate(params[: len(given)]):
                self._bind(where, x, y, given[i])
            if key not in self.seen:
                self.seen.add(key)
                self._body(where, *body)
            backs = []
            if where.mask[body[0] : body[1]].lstrip()[:1] != "{":
                backs.append(self.value(where, *body))
            for m in re.compile(r"\breturn\b(?=\s*\S)").finditer(where.mask, *body):
                backs.append(self.value(where, m.end(), min(body[1], where._stop(m.end()))))
            return mix(backs)._replace(exact=False) if backs else NOTHING
        finally:
            self.names, self.kinds, self.depth = names, kinds, self.depth - 1

    # The places the text must not reach.

    def _words(self, s: Script, args: list, at: int) -> bool:
        """`spawn("sh", ["-c", line])`: a shell among the words runs the one after `-c`."""
        words: list[tuple[int, int]] = []
        for x, y in args[:2]:
            x, y = s.trim(x, y)
            inner = s.args(x) if s.mask[x : x + 1] == "[" else [(x, y)]
            words += [s.trim(*w) for w in inner]
        texts = [s.string(x) or "" for x, _ in words]
        for i, word in enumerate(texts[:-1]):
            if word in _FLAGS and any(_SHELLS.fullmatch(t) for t in texts[:i]):
                self._hit("argument-in-shell", SHELL_WHY, self.value(s, *words[i + 1]), s, at)
                return True
        return False

    def _database(self, s: Script, tail: str, on: str, paren: int) -> bool:
        args = s.args(paren) if tail in _SQL_CALLS else []
        if not args:
            return False
        a, b = s.trim(*args[0])
        if s.mask[a : a + 1] == "{":  # client.query({ text: `SELECT ...`, values })
            keys = s.props(a)[0]
            a, b = next((s.trim(*keys[k]) for k in ("text", "sql") if k in keys), (b, b))
        v = self.value(s, a, b)
        if not v.roots:
            return False
        name = on.split(".")[-1] or ("db" if tail in _SQL_SURE or tail == "unsafe" else "")
        why = sql_why(v.text, name, _SQL_SURE.get(tail, tail), tail.startswith("$"))
        if why:
            self._hit("argument-in-sql", why, v, s, a)
        return bool(why)

    def _hit(self, rule: str, why: str, v: Val, s: Script, at: int) -> None:
        if v.roots:
            self.add(rule, s.rel, s.line(at), self.who, why, checked(v, self.read))

    # What a span holds.

    def value(self, s: Script, a: int, b: int, hops: int = 0) -> Val:
        """The arguments whose text is in an expression, and its own words."""
        self.repo.clock.check()
        a, b = s.trim(a, b)
        if a >= b or hops > 40:
            return NOTHING
        first = s.mask[a]
        if first in "'\"":
            words = s.string(a)
            if words is not None and a + len(words) + 2 >= b:
                return Val(text=words[:4000])
        cuts = _cuts(s, a, b, self.repo.clock)
        if "=>" in cuts:
            return NOTHING
        if "?" in cuts:
            q, colon = cuts["?"][0], cuts.get(":", [b])[-1]
            self._reads(s, a, q)
            return mix(
                [self.value(s, q + 1, colon, hops + 1), self.value(s, colon + 1, b, hops + 1)]
            )
        for op in ("||", "??", "&&"):
            if op in cuts:
                spans = _between(a, b, cuts[op], 2)
                if op == "&&":
                    self._reads(s, a, spans[-1][0])
                    spans = spans[-1:]
                return mix([self.value(s, *x, hops + 1) for x in spans])._replace(exact=False)
        if "=" in cuts:
            self._reads(s, a, b)
            return NOTHING  # a comparison
        if "+" in cuts:
            vals = [self.value(s, *x, hops + 1) for x in _between(a, b, cuts["+"], 1)]
            return mix(vals, sep="")._replace(exact=False)
        if first == "`":
            return self._template(s, a, hops)
        if first in "[{":
            inner = s.args(a) if first == "[" else [*s.props(a)[0].values(), *s.props(a)[1]]
            vals = [
                self.value(s, x + 3 * s.mask.startswith("...", x), y, hops + 1) for x, y in inner
            ]
            out = mix([NOTHING, *vals], " ".join(v.text for v in vals) or GAP)._replace(exact=False)
            return self._chain(s, s.pairs.get(a, b) + 1, b, out, hops)
        return self._primary(s, a, b, hops)

    def _template(self, s: Script, a: int, hops: int) -> Val:
        """A template's words, with a gap for each part, and what the parts hold."""
        vals, words, i = [NOTHING], [], a + 1
        start = i
        while i < len(s.mask) and s.mask[i] != "`":
            self.repo.clock.check()
            if s.mask.startswith("${", i) and i + 1 in s.pairs:
                words.append(s.text[start:i])
                vals.append(self.value(s, i + 2, s.pairs[i + 1], hops + 1))
                words.append(vals[-1].text)
                i = start = s.pairs[i + 1] + 1
            else:
                i += 1
        words.append(s.text[start:i])
        return mix(vals, "".join(words))._replace(exact=False)

    def _primary(self, s: Script, a: int, b: int, hops: int) -> Val:
        m = _BASE.match(s.mask, a, b)
        if m is None:
            return NOTHING
        name, at = m.group(1), m.end()
        dotted = re.compile(rf"(?:\??\.{_NAME})*").match(s.mask, at, b).group().replace("?", "")
        whole = name + dotted
        if name in self.names or whole in self.names:
            known = whole if whole in self.names else name
            return self._chain(
                s, a + len(m.group()) + len(known) - len(name), b, self.names[known], hops
            )
        end = at + len(re.compile(rf"(?:\??\.{_NAME})*").match(s.mask, at, b).group())
        paren = s.opening(end)
        if s.mask[end : end + 1] == "`":  # sql`...` binds each part; String.raw does not
            return self._template(s, end, hops) if whole.endswith(".raw") else NOTHING
        if paren < 0 or paren >= b:
            if not dotted:
                spans = s.declared(name, a) or []
                texts = [t for t in (self._fixed(s, *x, hops) for x in spans) if t != GAP]
                return Val(text=texts[0]) if len(texts) == 1 else NOTHING
            return NOTHING
        args = s.args(paren)
        vals = [self.value(s, *x, hops + 1) for x in args]
        close = s.pairs.get(paren, b) + 1
        about = frozenset().union(*[v.of() for v in vals])
        if _CARRIES.fullmatch(whole):
            out = mix([NOTHING, *vals], vals[0].text if vals else GAP)
            keep = vals[0].exact if len(vals) == 1 else False
            return self._chain(s, close, b, out._replace(exact=keep), hops)
        if not any(v.roots for v in vals) or _NO_TEXT.fullmatch(whole):
            return Val(about=about)
        out = self._hand_on(s, name, args) if whole == name else None
        if out is None:
            roots = frozenset("?" + r.lstrip("?") for v in vals for r in v.roots)
            out = Val(roots, about)
        return self._chain(s, close, b, out, hops)

    def _fixed(self, s: Script, a: int, b: int, hops: int) -> str:
        return self.value(s, a, b, hops + 1).text if a < b else GAP

    def _chain(self, s: Script, at: int, b: int, v: Val, hops: int) -> Val:
        """What `.trim()`, `.note` and `[0]` after a value leave of it."""
        while at < b and v.roots:
            m = _PART.match(s.mask, at, b)
            if m is None:
                break
            at, word = m.end(), m.group(1)
            if word is None:
                if s.mask[at : at + 1] == "[":
                    key = s.string(s.trim(at + 1, s.pairs.get(at, at))[0])
                    v = self._field(v, key) if key else v._replace(exact=False)
                if s.mask[at : at + 1] in ("(", "["):
                    at = s.pairs.get(at, b) + 1
                continue
            paren = s.opening(at)
            if paren < 0 or paren >= b:
                v = Val(about=v.of()) if word in _ANSWERS else self._field(v, word)
                continue
            args = s.args(paren)
            at = s.pairs.get(paren, b) + 1
            if word in _ANSWERS:
                return Val(about=v.of())
            if word in ("map", "flatMap") and args:
                v = self._mapped(s, *args[0], v, hops)
            elif word in _TEXT or word == "concat":
                more = [self.value(s, *x, hops + 1) for x in args]
                v = mix([v, *more], v.text)._replace(exact=False)
            else:
                if word in _CLEANS:
                    self.read |= v.of()
                    v = v._replace(exact=False)
                else:
                    v = Val(frozenset("?" + r.lstrip("?") for r in v.roots), v.of())
        return v

    def _mapped(self, s: Script, a: int, b: int, v: Val, hops: int) -> Val:
        """`ids.map(() => "?")` keeps nothing of the ids; `ids.map((id) => `'${id}'`)` does."""
        found = self._function(s, a, b)
        if found is None:
            word = s.mask[slice(*s.trim(a, b))]
            return Val(about=v.of()) if _NO_TEXT.fullmatch(word) else v._replace(exact=False)
        where, params, body = found
        kept = dict(self.names)
        if params:
            self._bind(where, *params[0], v._replace(exact=False))
        for x, y in params[1:]:
            self._bind(where, x, y, NOTHING)
        start = where.trim(*body)[0]
        if where.mask[start : start + 1] == "{":
            backs = re.compile(r"\breturn\b(?=\s*\S)").finditer(where.mask, *body)
            spans = [(m.end(), min(body[1], where._stop(m.end()))) for m in backs]
        else:
            spans = [body]
        out = mix([NOTHING, *[self.value(where, *x, hops + 1) for x in spans]], GAP)
        self.names = kept
        return out._replace(exact=False)


def _start(s: Script, at: int, more: str = "") -> int:
    """Where the value whose method is called at `at` starts: `rows.slice(1)` before `.map(`. With
    `more`, where the expression made with those signs too does."""
    i = at
    while i > 0:
        ch = s.mask[i - 1]
        if ch in ")]" and i - 1 in s.closes:
            i = s.closes[i - 1]
        elif ch.isalnum() or ch in "_$.?" or ch in more:
            i -= 1
        else:
            break
    return i


def _cuts(s: Script, a: int, b: int, clock) -> dict[str, list[int]]:
    """Where an expression is cut by an operator of its own, outside every bracket."""
    out: dict[str, list[int]] = {}
    i, deep = a, 0
    while i < b:
        clock.check()
        ch, two = s.mask[i], s.mask[i : i + 2]
        if ch in "([{" and i in s.pairs:
            i = s.pairs[i]
        elif ch == "`":
            i += 1
            while i < b and s.mask[i] != "`":
                i = s.pairs[i] if s.mask[i] == "{" and i in s.pairs else i
                i += 1
        elif two == "=>":
            out.setdefault("=>", []).append(i)
            i += 1
        elif two in ("||", "&&", "??"):
            out.setdefault(two, []).append(i)
            i += 1
        elif two == "?.":
            i += 1
        elif ch == "?":
            deep += 1
            out.setdefault("?", []).append(i)
        elif ch == ":" and deep:
            deep -= 1
            if not deep:
                out.setdefault(":", []).append(i)
        elif ch in "=<>" or two == "!=":
            out.setdefault("=", []).append(i)
        elif ch == "+" and two != "++":
            out.setdefault("+", []).append(i)
        elif ch == "i" and re.compile(r"(?<=\s)(in|instanceof)\s").match(s.mask, i):
            out.setdefault("=", []).append(i)
        i += 1
    return out


def _between(a: int, b: int, cuts: list[int], width: int) -> list[tuple[int, int]]:
    ends = [*cuts, b]
    starts = [a, *[c + width for c in cuts]]
    return [(x, ends[i]) for i, x in enumerate(starts) if x < ends[i]]


def _functions(s: Script) -> dict[str, int]:
    """Each `function name(` of a file, the first of a name, with where its bracket is."""
    found = re.finditer(r"\bfunction\s+([\w$]+)\s*(?:<[^()]{0,200}>\s*)?\(", s.mask)
    return {m.group(1): m.end() - 1 for m in reversed(list(found))}


def _commands(s: Script) -> dict[str, tuple[str, str]]:
    """What a file calls the functions that start a process or run code, each with its module."""
    out = {}
    for name, (module, real) in s.imports.items():
        module = module.replace("node:", "")
        if module in _MODULES:
            out[name] = (module, "*" if real == "default" and module != "execa" else real)
    for m in _PROMISED.finditer(s.mask):
        base, _, tail = m.group(2).partition(".")
        if base in out:
            module, real = out[base]
            out[m.group(1)] = (module, tail or real)
    return out


# What a schema lets through.


def _schema_kinds(reader: JsList, script: Script, schema: tuple | None) -> dict[str, int]:
    """Each argument a schema names, PLAIN, LIMITED or FREE: z.object({...}), a JSON schema, or a
    name set to one."""
    found = reader.follow(script, *schema) if schema else None
    for _ in range(3):
        if found is None:
            return {}
        s, a, b = found
        if s.mask[a : a + 1] == "{":
            keys = s.props(a)[0]
            found = reader.follow(s, *keys["properties"]) if "properties" in keys else None
            if found is None or found[0].mask[found[1] : found[1] + 1] != "{":
                return {}
            return {k: _kind(reader, found[0], *v) for k, v in found[0].props(found[1])[0].items()}
        m = re.compile(r"[\w$.\s]{1,100}\(").match(s.mask, a, b)
        args = s.args(m.end() - 1) if m else []
        if not args:
            return {}
        called = m.group()[:-1].split(".")[-1].strip()
        found = reader.follow(s, *args[0])
        if called in ("object", "strictObject", "looseObject") and found is not None:
            s, a, _ = found
            keys = s.props(a)[0] if s.mask[a : a + 1] == "{" else {}
            return {k: _kind(reader, s, *v) for k, v in keys.items()}
    return {}


def _kind(reader: JsList, script: Script, a: int, b: int) -> int:
    found = reader.follow(script, a, b)
    if found is None:
        return FREE
    s, a, b = found
    if s.mask[a : a + 1] == "{":  # a JSON schema's
        keys = s.props(a)[0]
        kind = s.string(s.trim(*keys["type"])[0]) if "type" in keys else ""
        if {"enum", "const"} & set(keys) or kind in ("number", "integer", "boolean"):
            return PLAIN
        return LIMITED if {"pattern", "maxLength", "format"} & set(keys) else FREE
    kinds = [k for k in _ZOD.findall(s.mask, a, b) if k not in _ZOD_HOLDS]
    if kinds and all(_ZOD_PLAIN.fullmatch(k) for k in kinds):
        return PLAIN
    texts = all(k == "string" or _ZOD_PLAIN.fullmatch(k) for k in kinds)
    if kinds and texts and _ZOD_SHAPED.search(s.mask, a, b):
        return PLAIN
    m = _ZOD_PATTERN.search(s.mask, a, b)
    if m is not None and texts:
        literal = s.text[m.end() : m.end() + 200].strip()
        if literal[:1] == "/" and TIGHT.fullmatch(literal[1 : literal.find("/", 1)]):
            return PLAIN
    return LIMITED if _ZOD_LIMITED.search(s.mask, a, b) else FREE
