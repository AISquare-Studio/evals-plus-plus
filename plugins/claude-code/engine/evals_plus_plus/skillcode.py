"""Python and JavaScript read as strings, names, calls and imports.

Nothing is parsed by the language's own reader, imported or run, so a file made to break a parser
is read like any other. One pass over the text, in time that grows with its size.
"""

from __future__ import annotations

import re

from evals_plus_plus.skillshell import Command, command_of, lex
from evals_plus_plus.skilltext import Doc, names

PYTHON = {".py", ".pyi", ".pyw"}
SCRIPT = {".js", ".mjs", ".cjs", ".ts", ".mts", ".cts", ".jsx", ".tsx"}
PY_LANGS = names("python py python3")
JS_LANGS = names("js javascript ts typescript mjs jsx tsx node")

_TOKEN = re.compile(
    r"(?P<space>[ \t\r\f]+)|(?P<name>[^\W\d][\w$]*|\$[\w$]*)|(?P<dot>\??\.)|(?P<number>\d[\w.]*)|"
    r"(?P<mark>\"\"\"|'''|[\"'`])|(?P<comment>#|//|/\*)|(?P<open>[(\[{])|(?P<shut>[)\]}])|"
    r"(?P<line>\n)|(?P<other>[^\w\s])"
)


_PY_RUNS = names("run call check_call check_output Popen getoutput getstatusoutput")
_PY_STARTS = names(
    "os.system os.popen os.posix_spawn pty.spawn pexpect.spawn pexpect.run "
    "asyncio.create_subprocess_exec asyncio.create_subprocess_shell create_subprocess_exec "
    "create_subprocess_shell"
)
_JS_RUNS = names("exec execSync spawn spawnSync execFile execFileSync fork")
_JS_BEGINS = names("const let var import { ;")
_JS_STARTS = names(
    "Bun.$ Bun.spawn Bun.spawnSync Deno.run Deno.Command execa execa.execa execSync spawnSync "
    "execFileSync"
)


class Token:
    """A name with its dots (`os.path.join`), a string, or one mark. `pair` is the offset where
    the bracket a call opens is shut."""

    __slots__ = ("at", "end", "kind", "text")

    def __init__(self, kind: str, text: str, at: int, end: int):
        self.kind, self.text, self.at, self.end = kind, text, at, end


class Code:
    """The tokens of one stretch of code, its calls and the modules it imports."""

    def __init__(self, doc: Doc, text: str, base: int, lang: str):
        self.doc, self.text, self.base, self.lang = doc, text, base, lang
        self.tokens: list[Token] = []
        self._read()
        # Each call as (name, index of its bracket, index of the token that shuts it).
        self.calls: list[tuple[str, int, int]] = []
        self._pair()
        # Each module it brings in, with the index of its token, and what its names stand for:
        # `o` for `import os as o` is `os`, `system` for `from os import system` is `os.system`.
        self.names: dict[str, str] = {}
        # The bracket of a call made right on a module: `require("child_process").exec(`.
        self.direct: dict[int, str] = {}
        self.imports = self._py_imports() if lang == "py" else self._js_imports()
        self.heads = {name.replace("node:", "").split(".")[0] for name, _ in self.imports}
        if self.names or self.direct:
            self.calls = [
                (self.direct.get(k) or self.whole(name), k, last) for name, k, last in self.calls
            ]

    def _read(self) -> None:
        t, i, n, python = self.text, 0, len(self.text), self.lang == "py"
        ahead: dict[str, int] = {}
        out = self.tokens
        dotted = False

        def find(mark: str, at: int) -> int:
            got = ahead.get(mark, -1)
            if got < at:
                got = t.find(mark, at)
                got = ahead[mark] = n if got < 0 else got
            return got

        while i < n:
            m = _TOKEN.match(t, i)
            if not m:
                i += 1
                continue
            kind, text, start = m.lastgroup or "", m.group(), i
            i = m.end()
            if kind == "space":
                continue
            if kind == "line":
                self.doc.clock.check()
            if kind == "comment":
                if text == ("//" if python else "#"):
                    kind = "other"
                elif text == "/*" and not python:
                    i = min(n, find("*/", i) + 2)
                    continue
                elif text != "/*":
                    i = find("\n", i)
                    continue
            if kind == "mark":
                if len(text) == 3 and not python:
                    text, i = text[0], start + 1
                stop = n if len(text) == 3 or text == "`" else find("\n", i)
                shut = self._shut(text, i, stop, find)
                if shut < 0:
                    # Never closed: the mark stands alone, and what follows it is read as code.
                    continue
                kind, i = "string", shut + len(text)
                held = t[start + len(text) : shut]
                out.append(Token(kind, held, self.base + start, self.base + i))
                dotted = False
                continue
            if kind == "name" and dotted and out and out[-1].kind == "name":
                out[-1].text += "." + text
                out[-1].end = self.base + i
                dotted = False
                continue
            if kind == "dot":
                dotted = bool(out) and out[-1].kind == "name" and len(out[-1].text) < 200
                if dotted:
                    continue
                kind = "other"
            dotted = False
            out.append(Token(kind, text, self.base + start, self.base + i))

    def _shut(self, mark: str, i: int, stop: int, find) -> int:
        """Where a string that starts at `i` ends, before `stop`; -1 when it does not."""
        t = self.text
        while True:
            at = find(mark, i)
            if at >= stop:
                return -1
            back = at
            while back > i and t[back - 1] == "\\":
                back -= 1
            if (at - back) % 2 == 0:
                return at
            i = at + 1

    def _pair(self) -> None:
        open_: list[int] = []
        shut: dict[int, int] = {}
        for k, token in enumerate(self.tokens):
            if token.kind == "open":
                open_.append(k)
            elif token.kind == "shut" and open_:
                shut[open_.pop()] = k
        last = len(self.tokens) - 1
        for k, token in enumerate(self.tokens[1:], 1):
            before = self.tokens[k - 1]
            if token.text != "(" or token.kind != "open":
                continue
            if before.kind == "name":
                self.calls.append((before.text, k, shut.get(k, last)))
            elif before.kind == "shut" and self.lang == "js":
                self.calls.append(("()", k, shut.get(k, last)))

    def line(self, k: int) -> int:
        return self.doc.line(self.tokens[k].at)

    def whole(self, name: str) -> str:
        """A name as its module has it: `os.system` for `o.system` after `import os as o`."""
        head, dot, rest = name.partition(".")
        return self.names[head] + dot + rest if head in self.names else name

    def strings(self, first: int, last: int) -> list[Token]:
        return [t for t in self.tokens[first : last + 1] if t.kind == "string"]

    def brings(self, *modules: str) -> bool:
        """Whether it imports one of these modules."""
        return any(m in self.heads for m in modules)

    def stands(self, name: str, for_: str) -> None:
        if len(self.names) < 10_000:
            self.names[name] = for_

    def _py_imports(self) -> list[tuple[str, int]]:
        out, tokens, n = [], self.tokens, len(self.tokens)
        for k, token in enumerate(tokens):
            if token.kind != "name" or token.text not in ("import", "from"):
                continue
            starts = k == 0 or tokens[k - 1].kind == "line" or tokens[k - 1].text in (";", ":")
            if not starts or k + 1 >= n:
                continue
            base, j, opened = "", k + 1, False
            if token.text == "from":
                if tokens[j].kind == "name":
                    base, j = tokens[j].text + ".", j + 1
                while j < n and tokens[j].text in (".", "import"):
                    j += 1
                if not base:
                    continue
            wanted, last = True, ""
            while j < n and tokens[j].text != ";" and (opened or tokens[j].kind != "line"):
                now = tokens[j]
                if now.text == "(":
                    opened = True
                elif now.text == ")":
                    break
                elif now.text == ",":
                    wanted = True
                elif now.text == "\\":
                    j += 1
                elif now.kind == "name" and wanted:
                    last, wanted = base + now.text, False
                    out.append((last, j))
                    if base:
                        self.stands(now.text, last)
                elif now.kind == "name" and tokens[j - 1].text == "as":
                    self.stands(now.text, last)
                j += 1
            if not last and base:
                out.append((base[:-1], k + 1))
        for name, k, _ in self.calls:
            if name in ("__import__", "importlib.import_module", "import_module"):
                arg = tokens[k + 1] if k + 1 < n else None
                out.append((arg.text if arg and arg.kind == "string" else "?", k))
        return out

    def _js_imports(self) -> list[tuple[str, int]]:
        out, tokens, n = [], self.tokens, len(self.tokens)
        for k, token in enumerate(tokens):
            if token.kind != "name" or k + 1 >= n:
                continue
            nxt, module = tokens[k + 1], ""
            if token.text in ("from", "import") and nxt.kind == "string":
                module = nxt.text
                out.append((module, k + 1))
            elif token.text in ("require", "import", "require.resolve") and nxt.text == "(":
                arg = tokens[k + 2] if k + 2 < n else None
                module = arg.text if arg and arg.kind == "string" else "?"
                out.append((module, k))
                rest = tokens[k + 3 : k + 7]
                if [t.text for t in rest[:2]] == [")", "."] and rest[-1].text == "(":
                    self.direct[k + 6] = f"{module.replace('node:', '')}.{rest[2].text}"
            if module and k and (token.text == "from" or tokens[k - 1].text in ("=", "await")):
                self._js_names(k - 1, module.replace("node:", ""))
        return out

    def _js_names(self, k: int, module: str) -> None:
        """The names that `const { exec: e } = require(...)` or `import * as e from` gives."""
        low, inside = max(-1, k - 200), False
        while k > low and self.tokens[k].text in ("=", "await"):
            k -= 1
        while k > low:
            token = self.tokens[k]
            if token.text == "}":
                inside = True
            elif token.text in _JS_BEGINS or (token.kind in ("shut", "line") and not inside):
                return
            elif token.kind == "name" and token.text not in ("as", "type", "default"):
                before = self.tokens[k - 1].text if k else ""
                own = token.text
                if inside and before in (":", "as") and k > 1:
                    own, k = self.tokens[k - 2].text, k - 2
                self.stands(token.text, f"{module}.{own}" if inside else module)
                if not inside and before not in (",", "as", "*"):
                    return
            k -= 1

    def starts(self, name: str) -> bool:
        """Whether a call starts a program."""
        owner, _, method = name.rpartition(".")
        if self.lang == "py":
            if owner == "subprocess" and method in _PY_RUNS:
                return True
            return name in _PY_STARTS or name.startswith(("os.exec", "os.spawn"))
        # A pattern has an `exec` of its own, so only one of the module's is a program.
        return name in _JS_STARTS or (method in _JS_RUNS and owner == "child_process")

    def started(self, first: int, last: int) -> tuple[list[Command], set[str]]:
        """The commands a call starts, from the brackets it opens and shuts, when it names them
        in plain text; none when it does not."""
        tokens, k = self.tokens, first + 1
        while k < last and tokens[k].kind == "name" and len(tokens[k].text) <= 2:
            k += 1
        words: list[str] = []
        if k < last and tokens[k].kind == "string":
            rest = tokens[k + 1 : k + 3]
            if not (len(rest) > 1 and rest[0].text == "," and rest[1].text in ("[", "(")):
                return lex(tokens[k].text, tokens[k].at + 1, clock=self.doc.clock)
            words, k = [tokens[k].text], k + 2
        if k < last and tokens[k].text in ("[", "("):
            wanted = True
            for token in tokens[k + 1 : min(last, k + 60)]:
                if token.kind == "shut":
                    break
                if token.text == ",":
                    wanted = True
                elif wanted and token.text not in ("f", "r"):
                    known = "python3" if token.text == "sys.executable" else "$x"
                    words.append(token.text if token.kind == "string" else known)
                    wanted = False
        return ([command_of(words, tokens[first - 1].at)] if words else []), set()


def codes(doc: Doc) -> list[Code]:
    """Every stretch of Python or JavaScript in a file, read once and kept on the file."""
    kept = getattr(doc, "codes", None)
    if kept is None:
        kept = doc.codes = _codes(doc)
    return kept


def _codes(doc: Doc) -> list[Code]:
    if doc.suffix in PYTHON or "python" in doc.shebang:
        return [Code(doc, doc.text, 0, "py")]
    if doc.suffix in SCRIPT or any(x in doc.shebang for x in ("node", "deno", "bun")):
        return [Code(doc, doc.text, 0, "js")]
    out = []
    for block in doc.fences:
        lang = "py" if block.lang in PY_LANGS else "js" if block.lang in JS_LANGS else ""
        if lang and block.last >= block.first:
            at = doc.starts[block.first - 1]
            end = doc.starts[block.last - 1] + len(doc.lines[block.last - 1])
            out.append(Code(doc, doc.text[at:end], at, lang))
    if doc.suffix in (".html", ".htm", ".svg", ".xhtml") and "<script" in doc.text.lower():
        out.append(Code(doc, doc.text, 0, "js"))
    return out
