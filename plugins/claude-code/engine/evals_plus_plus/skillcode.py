"""Python and JavaScript read as strings, names, calls and imports.

Nothing is parsed by the language's own reader, imported or run, so a file made to break a parser
is read like any other. One pass over the text, in time that grows with its size.
"""

from __future__ import annotations

import re

from evals_plus_plus.skillshell import Command, command_of, lex
from evals_plus_plus.skilltext import Doc, names

PYTHON = {".py", ".pyi", ".pyw", ".ipynb"}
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
_JS_STARTS = names("Bun.$ Bun.spawn Bun.spawnSync Deno.run Deno.Command execa")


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
        self.heads: set[str] | None = None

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

    def after(self, k: int) -> str:
        """The method called on what the bracket at `k` shut: `read` in `open(x).read()`."""
        rest = self.tokens[k + 1 : k + 4]
        if len(rest) > 1 and rest[0].text.endswith(".") and rest[1].kind == "name":
            return rest[1].text
        return ""

    def strings(self, first: int, last: int) -> list[Token]:
        return [t for t in self.tokens[first : last + 1] if t.kind == "string"]

    def imports(self) -> list[tuple[str, int]]:
        """Every module it brings in, each with the index of its token: all of `import a, b`."""
        return self._py_imports() if self.lang == "py" else self._js_imports()

    def brings(self, *modules: str) -> bool:
        """Whether it imports one of these modules."""
        if self.heads is None:
            self.heads = {name.replace("node:", "").split(".")[0] for name, _ in self.imports()}
        return any(m in self.heads for m in modules)

    def _py_imports(self) -> list[tuple[str, int]]:
        out, tokens, n = [], self.tokens, len(self.tokens)
        for k, token in enumerate(tokens):
            if token.kind != "name" or token.text not in ("import", "from"):
                continue
            starts = k == 0 or tokens[k - 1].kind == "line" or tokens[k - 1].text in (";", ":")
            if not starts or k + 1 >= n:
                continue
            j = k + 1
            if token.text == "from":
                if tokens[j].text == ".":
                    out.append((".", j))
                elif tokens[j].kind == "name":
                    base, end = tokens[j].text, j + 2
                    named = 0
                    while end < n and tokens[end].kind != "line":
                        if tokens[end].kind == "name" and tokens[end - 1].text in (
                            "import",
                            ",",
                            "(",
                        ):
                            out.append((base + "." + tokens[end].text, j))
                            named += 1
                        end += 1
                    if not named:
                        out.append((base, j))
                continue
            wanted = True
            while j < n and tokens[j].kind != "line" and tokens[j].text != ";":
                if tokens[j].text == ",":
                    wanted = True
                elif tokens[j].text == "\\" and j + 1 < n:
                    j += 1
                elif tokens[j].kind == "name" and wanted:
                    out.append((tokens[j].text, j))
                    wanted = False
                j += 1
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
            nxt = tokens[k + 1]
            if token.text in ("from", "import") and nxt.kind == "string":
                out.append((nxt.text, k + 1))
            elif token.text in ("require", "import", "require.resolve") and nxt.text == "(":
                arg = tokens[k + 2] if k + 2 < n else None
                out.append((arg.text if arg and arg.kind == "string" else "?", k))
        return out

    def starts(self, name: str, runs: bool) -> bool:
        """Whether a call starts a program. `runs` is whether the file brings in the module for
        that, so that a plain `run(...)` is one."""
        owner, _, method = name.rpartition(".")
        if self.lang == "py":
            if owner == "subprocess" or (owner == "" and runs and method in _PY_RUNS):
                return True
            return name in _PY_STARTS or name.startswith(("os.exec", "os.spawn"))
        return name in _JS_STARTS or (method in _JS_RUNS and (runs or method != "exec"))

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
