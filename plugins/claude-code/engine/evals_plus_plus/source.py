"""A repo's source files, and what each name in them stands for, for the scan.

Python is parsed with `ast` and never imported. A name is followed through assignments, imports
and classes of this repo until it is something the code spells out, or until only a run could
say: then the answer is that, and never a guess. What is done for one file is done inside
`Repo.reading`, which holds it to a time and turns whatever goes wrong into one line about it.
"""

from __future__ import annotations

import ast
import builtins
import re
import sys
import time
import warnings
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from evals_plus_plus import keys, suites
from evals_plus_plus.jstext import NO_LIMIT, Script
from evals_plus_plus.suites import _dotted, _rel

JS = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs")
# A decorator, or a call around a function, that makes it a tool.
TOOL_MAKERS = re.compile(
    r"^(langchain(_core|_classic)?(\.\w+)*\.tool|agents(\.\w+)*\.(function_tool|tool)"
    r"|crewai(_tools)?(\.\w+)*\.tool|anthropic(\.\w+)*\.beta(_async)?_tool)$"
)
# A name that says nothing of what the agent is for: the function or the file names it instead.
GENERIC = {
    *("agent", "agents", "agent_executor", "answer", "app", "bot", "chain", "chat", "client"),
    *("completion", "data", "executor", "final", "graph", "handler", "index", "kwargs", "llm"),
    *("llm_with_tools", "main", "message", "model", "model_with_tools", "msg", "out", "output"),
    *("r", "reply", "res", "resp", "response", "result", "route", "run", "runner", "stream"),
    *("text", "tool_node", "tools_node", "workflow", "__init__", "__main__", "__call__", "get"),
    *("post", "ask", "call", "call_model", "invoke", "loop", "page", "build", "create", "self"),
    *("build_agent", "create_agent", "get_agent", "make_agent", "agent_loop", "run_agent"),
}
MAX_HOPS = 12
# The names an agent library gives to `from it import *`, when a file has several such imports.
_STARRED = {
    "agents": {"Agent", "Runner", "function_tool", "handoff", "FunctionTool"},
    "crewai": {"Agent", "Task", "Crew", "LLM", "Process"},
    "pydantic_ai": {"Agent", "RunContext", "Tool", "FunctionToolset"},
}
TOO_DEEP = "it is nested too deep to read here"
TOO_MUCH = "too much to read in one file"
# Processor time, in seconds, so a busy computer reads as much as a quiet one. A file that needs
# more is said to be too much to read, and so is what is left of a repo when the scan's own is up.
FILE_SECONDS, SCAN_SECONDS = 3, 60
_JS_FROM = re.compile(r"""(?:\bfrom|\bimport|\brequire\()\s{0,9}["']([.@~][^"'\n]{1,300})["']""")
_PY_FROM = re.compile(
    r"^[ \t]*from[ \t]+(\.{0,20})([\w.]*)[ \t]+import[ \t]+(\([^()]{0,9000}|[^\n(]+)", re.MULTILINE
)
_PY_IMPORT = re.compile(r"^[ \t]*import[ \t]+([\w., \t]+)", re.MULTILINE)
_WORDS = re.compile(r"[A-Za-z_]\w*")
TEST_FOLDERS = {"tests", "test", "__tests__", "__mocks__"}
_TEST_FILE = re.compile(r"^(test_.*|.*_test|conftest)\.py$|\.(test|spec)(-d)?\.[cm]?[jt]sx?$")
# A file may use syntax newer than the Python that reads it, so the line names the version.
PYTHON = f"{sys.version_info[0]}.{sys.version_info[1]}"


class TooMuch(Exception):
    """A file, or the whole scan, has had the time it is given."""


def file_name(rel: str) -> str:
    """What a file is called when nothing in it names the agent: its folder for `route.ts`."""
    parts = rel.split("/")
    stem = parts[-1].split(".")[0]
    if stem.lower() in GENERIC and stem != "agent" and len(parts) > 1:
        return parts[-2].strip("[]().") or stem
    return stem


@dataclass
class Tool:
    """One tool an agent can call. `described` is None when the code cannot tell. `code` is the
    function that runs, for the rules in flags.py: a (scope, node) in Python, a span in a
    Script. `schema` is what names its arguments apart from it: a (scope, node, strict), or a
    span. `guarded` is a tool whose decorator names a check or an approval."""

    name: str
    file: str
    line: int
    described: bool | None = None
    code: tuple | None = None
    library: str = ""
    schema: tuple | None = None
    guarded: bool = False


@dataclass
class Agent:
    """One agent: where it is made, its tools, and what of its list could not be read."""

    name: str
    library: str
    file: str
    line: int
    tools: list = field(default_factory=list)
    unread: list = field(default_factory=list)
    handoffs: list = field(default_factory=list)
    node: object = None

    def add(self, tools: list, unread: list) -> None:
        """A tool or an unread part listed twice counts once."""
        seen = {(t.name, t.file, t.line) for t in self.tools}
        for t in tools:
            if (t.name, t.file, t.line) not in seen:
                seen.add((t.name, t.file, t.line))
                self.tools.append(t)
        said = set(self.unread)
        self.unread += [u for u in dict.fromkeys(unread) if u not in said]


@dataclass
class Found:
    """All a scan read: the agents, the tools none of them lists, and what was left out."""

    agents: list = field(default_factory=list)
    unlisted: list = field(default_factory=list)
    plain_calls: list = field(default_factory=list)
    unread: list = field(default_factory=list)
    silent: list = field(default_factory=list)  # files that use a framework and hold no agent
    others: list = field(default_factory=list)
    counts: dict = field(default_factory=dict)
    secrets: set = field(default_factory=set)  # so that none is ever printed
    repo: object = None


class Clock:
    """The time a file and a scan may take. Every reader here asks it as it goes, so no code can
    make a scan run on. A file read for another one has a time of its own."""

    def __init__(self) -> None:
        self.end = time.process_time() + SCAN_SECONDS
        self.spent: dict[str, float] = {}
        self.open: list[str] = []
        self.since = time.process_time()
        self.over, self.count = False, 0

    def _turn(self) -> None:
        now = time.process_time()
        if self.open:
            self.spent[self.open[-1]] = self.spent.get(self.open[-1], 0) + now - self.since
        self.since = now

    def enter(self, rel: str) -> None:
        self._turn()
        self.open.append(rel)
        self.count = 100  # the first check in a file looks at the time, whatever came before

    def leave(self) -> None:
        self._turn()
        self.open.pop()

    def check(self, work: int = 1) -> None:
        """Asked with how much was just read: about one for each name, call or few characters."""
        self.count += work
        if self.count < 100 and not self.over:
            return
        self.count = 0
        self._turn()
        self.over = self.over or self.since > self.end
        if self.over or (self.open and self.spent[self.open[-1]] > FILE_SECONDS):
            raise TooMuch


@dataclass(frozen=True)
class Unread:
    """A part of the code that could not be read, and why."""

    file: str
    line: int
    why: str


@dataclass
class Bind:
    """One thing a name is set to: an expression, a def, a class, an import, or `other` when
    only a run could say."""

    kind: str
    value: object
    scope: Scope


class Scope:
    """A module, class or function body: its names, and what is added to its lists."""

    def __init__(self, node: ast.AST, parent: Scope | None, module: Module):
        self.node, self.parent, self.module = node, parent, module
        self.names: dict[str, list[Bind]] = {}
        self.outer: dict[str, Scope] = {}  # each `global` and `nonlocal` name, and its home

    def bind(self, name: str, kind: str, value: object, scope: Scope | None = None) -> None:
        at = self.outer.get(name, self)
        at.names.setdefault(name, []).append(Bind(kind, value, scope or self))

    def owner(self, name: str) -> Scope | None:
        """The scope a name is read from: this one, then each function around it, then the
        module. A class body is seen only from itself, as in Python."""
        if name in self.outer:
            return self.outer[name] if name in self.outer[name].names else None
        scope: Scope | None = self
        while scope is not None:
            if name in scope.names and (scope is self or not isinstance(scope.node, ast.ClassDef)):
                return scope
            scope = scope.parent
        return None

    def holder(self) -> Scope | None:
        """The class this code is a method of."""
        scope: Scope | None = self
        while scope is not None and not isinstance(scope.node, ast.ClassDef):
            scope = scope.parent
        return scope

    def function(self) -> str:
        """The function this code is in, or its class when the function says nothing."""
        scope: Scope | None = self
        while scope is not None:
            name = getattr(scope.node, "name", "")
            if name and name.strip("_").lower() not in GENERIC and name not in GENERIC:
                return name
            scope = scope.parent
        return ""


FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
COMPS = (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)


def parse(text: str, mode: str = "exec") -> ast.AST:
    """`ast.parse`, less the warnings Python prints about the code it reads."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return ast.parse(text, mode=mode)


class Module:
    """One Python file, parsed: its scopes, its calls and its functions, each with its scope."""

    def __init__(self, rel: str, text: str, clock: object = NO_LIMIT):
        self.rel, self.text, self.clock = rel, text, clock
        self.tree = parse(text)
        self.calls: list[tuple[ast.Call, Scope, str]] = []
        self.functions: list[tuple[ast.AST, Scope]] = []
        self.named: dict[str, tuple] | None = None  # the first function of each name
        self.scopes: dict[ast.AST, Scope] = {}
        self.stars: list[tuple[str, int]] = []
        self.imports: list[tuple[str, Scope, tuple]] = []  # each name an import sets
        self.sources: list[tuple] = []  # and each line it came from
        # Each dict entry that holds a function, by its key: how many loops look a tool up.
        self.handlers: dict[str, list[tuple[ast.AST, Scope]]] = {}
        self._index: Index | None = None
        self.top = Scope(self.tree, None, self)
        for stmt in self.tree.body:
            self._visit(stmt, self.top)

    def _target(self, target: ast.AST, kind: str, value: object, scope: Scope) -> None:
        if isinstance(target, ast.Name):
            scope.bind(target.id, kind, value)
        elif isinstance(target, ast.Attribute):
            # self.tools = [...] is the class's; agent.tools = [...] is read beside its agent.
            name = _dotted(target)
            owner = scope.holder() if name.startswith("self.") else scope
            if owner is not None:
                owner.bind(name, kind, value, scope)
        elif isinstance(target, ast.Subscript):
            # kwargs["tools"] = tools
            key = target.slice
            if isinstance(target.value, ast.Name) and said(key):
                scope.bind(f"{target.value.id}[{said(key)}]", kind, value)
        elif isinstance(target, (ast.Tuple, ast.List)):
            same = isinstance(value, (ast.Tuple, ast.List)) and len(value.elts) == len(target.elts)
            for i, part in enumerate(target.elts):
                if same and kind == "value":
                    self._target(part, kind, value.elts[i], scope)
                else:
                    self._target(part, "other", None, scope)
        elif isinstance(target, ast.Starred):
            self._target(target.value, "other", None, scope)

    def _visit(self, node: ast.AST, scope: Scope, name: str = "") -> None:
        self.clock.check()
        if isinstance(node, (*FUNCTIONS, ast.Lambda)):
            args = node.args
            for part in [*args.defaults, *[d for d in args.kw_defaults if d is not None]]:
                self._visit(part, scope)
            inner = Scope(node, scope, self)
            self.scopes[node] = inner
            for a in [*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg]:
                if a is not None:
                    inner.bind(a.arg, "param", a)
            if isinstance(node, ast.Lambda):
                self._visit(node.body, inner)
                return
            scope.bind(node.name, "def", node)
            self.functions.append((node, scope))
            for dec in node.decorator_list:
                self._visit(dec, scope)
            for stmt in node.body:
                self._visit(stmt, inner)
        elif isinstance(node, ast.ClassDef):
            scope.bind(node.name, "class", node)
            inner = Scope(node, scope, self)
            self.scopes[node] = inner
            for part in [*node.bases, *node.keywords, *node.decorator_list]:
                self._visit(part, scope)
            for stmt in node.body:
                self._visit(stmt, inner)
        elif isinstance(node, COMPS):
            inner = self.scopes[node] = Scope(node, scope, self)
            for gen in node.generators:
                self._target(gen.target, "other", None, inner)
            for child in ast.iter_child_nodes(node):
                self._visit(child, inner)
        elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if node.value is not None:
                for target in targets:
                    self._target(target, "value", node.value, scope)
                self._visit(node.value, scope, _dotted(targets[0]))
        elif type(node).__name__ == "TypeAlias":  # type Unit = Literal[...], from Python 3.12
            self._target(node.name, "value", node.value, scope)
        elif isinstance(node, ast.Global):
            scope.outer.update(dict.fromkeys(node.names, scope.module.top))
        elif isinstance(node, ast.Nonlocal):
            for name in node.names:
                at = scope.parent
                while at.parent is not None and name not in at.names:
                    at = at.parent
                scope.outer[name] = at
        elif isinstance(node, (ast.For, ast.AsyncFor)):
            self._target(node.target, "other", None, scope)
            for child in [node.iter, *node.body, *node.orelse]:
                self._visit(child, scope)
        elif isinstance(node, (ast.With, ast.AsyncWith)):
            for item in node.items:
                called = _dotted(item.optional_vars) if item.optional_vars else ""
                if item.optional_vars is not None:
                    self._target(item.optional_vars, "with", item.context_expr, scope)
                self._visit(item.context_expr, scope, called)
            for stmt in node.body:
                self._visit(stmt, scope)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            self._import(node, scope)
        elif isinstance(node, ast.If):
            # Each `elif` sits inside the one before it: read in a row, so a long one is no
            # deeper than a short one.
            while True:
                for child in [node.test, *node.body]:
                    self._visit(child, scope)
                if len(node.orelse) != 1 or not isinstance(node.orelse[0], ast.If):
                    break
                node = node.orelse[0]
            for child in node.orelse:
                self._visit(child, scope)
        elif isinstance(node, ast.BinOp):
            for child in operands(node):
                self._visit(child, scope)
        else:
            if isinstance(node, ast.Dict):
                for key, value in pairs(node).items():
                    if isinstance(key, str) and isinstance(value, (ast.Lambda, ast.Name)):
                        self.handlers.setdefault(key, []).append((value, scope))
            if isinstance(node, ast.Call):
                self.calls.append((node, scope, name))
            elif isinstance(getattr(node, "name", None), str):  # except E as x, case str() as x
                scope.bind(node.name, "other", None)
            # A call wrapped in another keeps the name it is set to: x = await f(...).
            keep = isinstance(node, (ast.Await, ast.Return, ast.Expr, ast.Call, ast.Attribute))
            for child in ast.iter_child_nodes(node):
                self._visit(child, scope, name if keep else "")

    def _import(self, node: ast.Import | ast.ImportFrom, scope: Scope) -> None:
        rows = []
        if isinstance(node, ast.Import):
            self.sources += [(a.name, None, 0, node.lineno) for a in node.names]
            for a in node.names:
                name = a.name if a.asname else a.name.split(".")[0]
                rows.append((a.asname or name, (name, None, 0)))
        else:
            self.sources.append((node.module or "", "", node.level, node.lineno))
            for a in node.names:
                if a.name == "*":
                    self.stars.append((node.module or "", node.level))
                else:
                    rows.append((a.asname or a.name, (node.module or "", a.name, node.level)))
        for name, what in rows:
            scope.bind(name, "import", what)
            self.imports.append((name, scope, what))

    def index(self) -> Index:
        """Where each name and attribute is used, made when first asked for."""
        if self._index is None:
            self._index = Index(self)
        return self._index


class Index:
    """Every use of a name or an attribute in one file, by its word and with its scope, and what
    each node is a part of."""

    def __init__(self, module: Module):
        self.names: dict[str, list[tuple[ast.Name, Scope]]] = {}
        self.attributes: dict[str, list[tuple[ast.Attribute, Scope]]] = {}
        self.parent: dict[ast.AST, ast.AST] = {}
        todo: list[tuple[ast.AST, Scope]] = [(module.tree, module.top)]
        while todo:
            node, scope = todo.pop()
            module.clock.check()
            if isinstance(node, ast.Name):
                self.names.setdefault(node.id, []).append((node, scope))
            elif isinstance(node, ast.Attribute):
                self.attributes.setdefault(node.attr, []).append((node, scope))
            inner = module.scopes.get(node, scope)
            # A decorator, a default and a base class are read where the def or the class stands.
            outside = {id(n) for n in getattr(node, "decorator_list", [])}
            outside |= {id(n) for n in getattr(node, "bases", [])}
            for child in ast.iter_child_nodes(node):
                self.parent[child] = node
                todo.append((child, scope if id(child) in outside else inner))


def said(node: ast.AST | None) -> str:
    """The text of a string constant, or ""."""
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else ""


def quoted(node: ast.AST | None) -> ast.AST | None:
    """The type inside a quoted annotation."""
    if not said(node):
        return None
    try:
        return parse(node.value, "eval").body
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None


def operands(node: ast.AST) -> list[ast.AST]:
    """What `a + b + c` joins, in order, however long it is: the tree nests one level for each."""
    out = []
    while isinstance(node, ast.BinOp):
        out.append(node.right)
        node = node.left
    return [node, *reversed(out)]


@dataclass(frozen=True)
class Settled:
    """What an expression comes to once its names are followed: `kind` is `value`, `def`,
    `class`, `module`, `outside` (a dotted name from a library), or, when no one thing is
    known, `param`, `with`, `other`, `many` or `unknown`. `whole` is the `Literal["a"]` that a
    name for `typing.Literal` was reached through, with its scope."""

    kind: str
    value: object = None
    scope: Scope | None = None
    whole: tuple | None = None


def empty(node: object) -> bool:
    if isinstance(node, ast.Constant):
        return node.value is None
    return isinstance(node, (ast.List, ast.Tuple)) and not node.elts


def kw(call: ast.Call, *names: str) -> ast.AST | None:
    for k in call.keywords:
        if k.arg in names:
            return k.value
    return None


def arg(call: ast.Call, index: int, *names: str) -> ast.AST | None:
    """An argument by its name, else by its place."""
    found = kw(call, *names)
    if found is None and len(call.args) > index and not isinstance(call.args[index], ast.Starred):
        return call.args[index]
    return found


def splat(call: ast.Call) -> ast.AST | None:
    """The dict a call spreads with `**`, which may hold any argument."""
    for k in call.keywords:
        if k.arg is None:
            return k.value
    return None


def pairs(node: ast.Dict) -> dict:
    """A dict literal's constant keys, each with its value's node."""
    return {k.value: node.values[i] for i, k in enumerate(node.keys) if isinstance(k, ast.Constant)}


def code(node: ast.AST) -> str:
    """A callee as the code writes it, cut, for a sentence about it."""
    name = keys.shown(_dotted(node))
    return (name if len(name) <= 40 else "…" + name[-39:]) or "a call"


def is_test(rel: str) -> bool:
    parts = rel.split("/")
    return bool(_TEST_FILE.search(parts[-1])) or any(p in TEST_FOLDERS for p in parts[:-1])


class Repo:
    """Every file a scan may read, and the names in them, parsed when first asked for."""

    def __init__(self, root: Path):
        self.root = root
        self.failed: list[Unread] = []
        files = suites._walk(root, self._unopened)
        self.capped = len(files) >= suites.MAX_FILES
        self.paths = {_rel(p, root): p for p in files}
        self.modules: dict[str, Module | None] = {}
        self.scripts: dict[str, Script | None] = {}
        self.big: list[str] = []
        self.missed: set[str] = set()
        self.clock = Clock()
        self.partial: dict[str, None] = {}  # the files not read to their end, in order
        self.unfinished: dict[str, None] = {}  # of those, the ones the scan had no time left for
        self._importers: dict[str, list[str]] | None = None
        self.claimed: set[int] = set()  # the calls that bring tools to an agent already found
        self.kinds: dict[int, tuple] = {}  # each call seen, with the library whose agent it makes
        self._known: dict[tuple[str, str], Settled] = {}
        self._trail: dict[tuple[str, str], Settled] | None = None
        self._reached: dict[str, tuple[list[Module], list[str]]] = {}
        self._holders: dict[tuple[str, str], list[Module]] = {}
        self._lines: dict[int, list[Scope]] = {}

    @contextmanager
    def reading(self, rel: str, line: int = 1) -> Iterator[None]:
        """Whatever is read for one file is read in here: its time is counted, and anything that
        goes wrong is one line about that file, and never the end of the scan."""
        self.clock.enter(rel)
        why = ""
        try:
            yield
        except TooMuch:
            why, line = TOO_MUCH, 1
        except (RecursionError, MemoryError):
            why = TOO_DEEP
        except Exception as e:  # whatever it is, the other files are still read
            why = f"the scan could not read it: {type(e).__name__}"
        finally:
            self.clock.leave()
        if self.clock.over and why == TOO_MUCH:
            self.unfinished[rel] = None
        elif why:
            self.fail(rel, line, why)

    def spent(self, rel: str) -> bool:
        """Whether the time for a file, or for the scan, is over."""
        return self.clock.over or self.clock.spent.get(rel, 0) > FILE_SECONDS

    def fail(self, rel: str, line: int, why: str) -> None:
        """Say once that a file was not read to its end."""
        if rel not in self.partial:
            self.partial[rel] = None
            self.failed.append(Unread(rel, line, why))

    def _unopened(self, error: OSError) -> None:
        folder = _rel(Path(error.filename), self.root)
        self.failed.append(Unread(f"{folder}/", 1, "the folder could not be opened"))

    def text(self, rel: str) -> str | None:
        """A file's text; None when it is no plain file, is not UTF-8 text, cannot be opened, or
        is over the size `suites` reads. Each is said once."""
        path = self.paths[rel]
        text = suites._read(path) if path.is_file() else None
        if text is not None and "\0" not in text:
            return text[1:] if text.startswith("\ufeff") else text
        if rel not in self.missed:
            self.missed.add(rel)
            try:
                big = path.stat().st_size > suites.MAX_BYTES
            except OSError:
                big = False
            if big:
                self.big.append(rel)
            else:
                why = "the file could not be opened" if text is None else "it is not UTF-8 text"
                self.failed.append(Unread(rel, 1, why))
        return None

    def module(self, rel: str) -> Module | None:
        if rel not in self.modules:
            self.modules[rel] = None
            with self.reading(rel):
                self.clock.check()
                text = self.text(rel)
                try:
                    if text is not None:
                        self.modules[rel] = Module(rel, text, self.clock)
                except SyntaxError as e:
                    self.fail(rel, e.lineno or 1, f"Python {PYTHON} cannot parse it: {e.msg}")
                except ValueError:
                    self.fail(rel, 1, f"Python {PYTHON} cannot parse it")
        return self.modules[rel]

    def script(self, rel: str) -> Script | None:
        if rel not in self.scripts:
            self.scripts[rel] = None
            with self.reading(rel):
                text = self.text(rel)
                script = Script(rel, text, self.clock) if text is not None else None
                if script is not None and script.broken:
                    line = script.line(script.broken - 1)
                    self.fail(rel, line, "its brackets do not pair up as read here")
                self.scripts[rel] = script
        return self.scripts[rel]

    def importers(self, rel: str) -> list[str]:
        """The files of this repo, tests apart, with an import that may lead to this one."""
        if self._importers is None:
            self._importers = {}
            for here in self.paths:
                if here.endswith((".py", *JS)) and not is_test(here):
                    with self.reading(here):
                        for there in dict.fromkeys(self._imported(here, self.text(here) or "")):
                            self.clock.check()
                            self._importers.setdefault(there, []).append(here)
        return self._importers.get(rel, [])

    def _imported(self, here: str, text: str) -> Iterator[str]:
        """Each file of this repo that an import line in a text names."""
        if not here.endswith(".py"):
            for m in _JS_FROM.finditer(text):
                there = self.js_local(m.group(1), here)
                if there:
                    yield there
            return
        for m in _PY_FROM.finditer(text):
            level = len(m.group(1))
            base = m.group(2)
            for name in ("", *_WORDS.findall(m.group(3))):
                there = self.local(f"{base}.{name}".strip("."), level, here)
                if there:
                    yield there
        for m in _PY_IMPORT.finditer(text):
            for name in m.group(1).split(","):
                there = self.local(name.split()[0], 0, here) if name.strip() else None
                if there:
                    yield there

    def js_local(self, module: str, here: str) -> str | None:
        """The file of this repo a JavaScript import names: a relative path, or `@/x` and `~/x`
        from a folder above the file or its `src`, as most projects set them up."""
        folders = here.split("/")[:-1]
        if module.startswith("."):
            starts, tail = [folders], module.split("/")
        elif module[:2] in ("@/", "~/"):
            above = [folders[:n] for n in range(len(folders), -1, -1)]
            starts, tail = [s for f in above for s in (f, [*f, "src"])], module[2:].split("/")
        else:
            return None
        for start in starts:
            path = list(start)
            for part in tail:
                if part == ".." and path:
                    path.pop()
                elif part not in (".", ".."):
                    path.append(part)
            base = "/".join(path)
            plain = re.sub(r"\.[cm]?jsx?$", "", base)
            names = [base, *[plain + s for s in JS], *[f"{base}/index{s}" for s in JS]]
            for name in names:
                if name in self.paths and name.endswith(JS):
                    return name
        return None

    def local(self, module: str, level: int, here: str) -> str | None:
        """The file of this repo an import names: from the importing file's folder and each one
        above it, or from the dots of a relative import."""
        folders = here.split("/")[:-1]
        if level:
            if level - 1 > len(folders):
                return None
            starts = [folders[: len(folders) - level + 1]]
        else:
            starts = [folders[:n] for n in range(len(folders), -1, -1)]
        tail = module.split(".") if module else []
        for start in starts:
            base = "/".join([*start, *tail])
            for name in (f"{base}.py", f"{base}/__init__.py" if base else "__init__.py"):
                if name in self.paths and name != here:
                    return name
        return None

    # Following a name.

    def _import(self, bind: Bind, hops: int) -> Settled:
        module, name, level = bind.value
        here = bind.scope.module.rel
        if name is None:
            rel = self.local(module, level, here)
            return Settled("module", rel) if rel else Settled("outside", module)
        # `from agents import x` is the repo's own folder when it holds that name.
        rel = self.local(module, level, here)
        if rel:
            found = self.member(rel, name, hops + 1)
            if found.kind != "unknown":
                return found
        sub = self.local(f"{module}.{name}" if module else name, level, here)
        if sub:
            return Settled("module", sub)
        return Settled("unknown") if rel or level else Settled("outside", f"{module}.{name}")

    def member(self, rel: str, name: str, hops: int) -> Settled:
        """A name at the top of another file of this repo. Files that import each other lead back
        here, so one question looks at each file's name once, and its answer is kept."""
        key = (rel, name)
        if key in self._known:
            return self._known[key]
        first = self._trail is None
        if first:
            self._trail = {}
        elif key in self._trail:
            return self._trail[key]
        self._trail[key] = Settled("unknown")
        try:
            module = self.module(rel)
            found = self.name(name, module.top, hops) if module else Settled("unknown")
            self._trail[key] = found
        finally:
            if first:
                self._trail = None
        if first and hops <= 1:
            self._known[key] = found
        return found

    def reach(self, module: Module) -> tuple[list[Module], list[str]]:
        """The files of this repo a file's `from x import *` lines lead to, each once and in
        order, and the libraries they star-import."""
        if module.rel not in self._reached:
            files, outside, seen = [], [], {module.rel}
            todo = [(module, s) for s in reversed(module.stars)]
            while todo:
                at, (name, level) = todo.pop()
                rel = self.local(name, level, at.rel)
                if rel is None:
                    if not level and name not in outside:
                        outside.append(name)
                    continue
                found = self.module(rel) if rel not in seen else None
                seen.add(rel)
                if found is not None:
                    files.append(found)
                    todo += [(found, s) for s in reversed(found.stars)]
            self._reached[module.rel] = (files, outside)
        return self._reached[module.rel]

    def _starred(self, name: str, module: Module, hops: int) -> Settled:
        """A name this file does not set, looked for in what it star-imports."""
        if not module.stars:
            return Settled("unknown")
        files, outside = self.reach(module)
        key = (module.rel, name)
        if key not in self._holders:
            self._holders[key] = [m for m in files if name in m.top.names]
        for held in self._holders[key]:
            found = self.member(held.rel, name, hops + 1)
            if found.kind != "unknown":
                return found
        if not outside or self._holders[key] or hasattr(builtins, name):
            return Settled("unknown")
        for library in outside:
            if name in _STARRED.get(library.split(".")[0], ()):
                return Settled("outside", f"{library}.{name}")
        chain = [m for m in outside if m.startswith(("langchain", "langgraph"))]
        if len(outside) == 1 or len(chain) == len(outside):
            return Settled("outside", f"{outside[0]}.{name}")
        return Settled("unknown")

    def _bound(self, binds: list[Bind], hops: int) -> Settled:
        if len(binds) > 1:
            # `tools = None` or `tools = []` first, then the real one.
            binds = [b for b in binds if not (b.kind == "value" and empty(b.value))] or binds[:1]
        if len(binds) > 1 and all(b.kind == "import" for b in binds):
            binds = binds[:1]  # try: import a, except ImportError: import b
        if len(binds) > 1:
            return Settled("many", len(binds))
        bind = binds[0]
        if bind.kind == "import":
            return self._import(bind, hops)
        if bind.kind == "value":
            return self.settle(bind.value, bind.scope, hops + 1)
        return Settled(bind.kind, bind.value, bind.scope)

    def name(self, name: str, scope: Scope, hops: int = 0) -> Settled:
        if hops > MAX_HOPS:
            return Settled("unknown")
        owner = scope.owner(name)
        if owner is not None:
            return self._bound(owner.names[name], hops)
        return self._starred(name, scope.module, hops)

    def lineage(self, holder: Scope) -> list[Scope]:
        """A class and the classes of this repo it is built on, each once."""
        if id(holder) in self._lines:
            return self._lines[id(holder)]
        out, todo, seen = [], [holder], set()
        self._lines[id(holder)] = out
        while todo:
            at = todo.pop()
            if id(at) in seen:
                continue
            seen.add(id(at))
            out.append(at)
            for base in reversed(at.node.bases):
                up = self.settle(base, at.parent, MAX_HOPS // 2)
                if up.kind == "class":
                    todo.append(up.scope.module.scopes[up.value])
        return out

    def attribute(self, holder: Scope, name: str, hops: int = 0) -> Settled:
        """`self.x` or `Class.x`: set in a method, in the class body, or in a base class here."""
        if hops > MAX_HOPS:
            return Settled("unknown")
        keys = (f"self.{name}", name)
        # Most names are the class's own, so what it is built on is read only when needed.
        for at in [holder] if any(k in holder.names for k in keys) else self.lineage(holder):
            for key in keys:
                if key in at.names:
                    return self._bound(at.names[key], hops)
        return Settled("unknown")

    def settle(self, expr: ast.AST, scope: Scope, hops: int = 0) -> Settled:
        """Follow names, imports and attributes until something that is not a name."""
        self.clock.check()
        if hops > MAX_HOPS:
            return Settled("unknown")
        if isinstance(expr, ast.Name):
            return self.name(expr.id, scope, hops)
        if isinstance(expr, ast.Subscript) and not isinstance(expr.value, ast.Subscript):
            # Agent[Deps](...) is Agent(...); a list's item is not known.
            base = self.settle(expr.value, scope, hops + 1)
            if base.kind in ("class", "outside"):
                return Settled(base.kind, base.value, base.scope, (expr, scope))
            return Settled("value", expr, scope)
        if isinstance(expr, ast.Attribute):
            if isinstance(expr.value, ast.Name) and expr.value.id in ("self", "cls"):
                holder = scope.holder()
                return self.attribute(holder, expr.attr, hops) if holder else Settled("unknown")
            base = self.settle(expr.value, scope, hops + 1)
            if base.kind == "outside":
                return Settled("outside", f"{base.value}.{expr.attr}")
            if base.kind == "module":
                found = self.member(base.value, expr.attr, hops + 1)
                if found.kind == "unknown":
                    folder = base.value.rsplit("/", 1)[0] if "/" in base.value else ""
                    for sub in (f"{folder}/{expr.attr}.py", f"{folder}/{expr.attr}/__init__.py"):
                        if base.value.endswith("__init__.py") and sub in self.paths:
                            return Settled("module", sub)
                return found
            if base.kind == "value" and isinstance(base.value, ast.Call):
                made = self.settle(base.value.func, base.scope, hops + 1)
                base = made if made.kind == "class" else base
            if base.kind == "class":
                inner = base.scope.module.scopes[base.value]
                return self.attribute(inner, expr.attr, hops + 1)
            return Settled("value", expr, scope)
        return Settled("value", expr, scope)

    def origin(self, func: ast.AST, scope: Scope) -> str:
        """A name's dotted path in the library it comes from, or "" when it is not one's."""
        found = self.settle(func, scope)
        return found.value if found.kind == "outside" else ""

    def library(self, e: ast.AST, scope: Scope) -> str:
        """The library path a value comes from, through its calls, its methods, a `with` and the
        type an argument names, or "": `sqlite3.connect(...).cursor()` is from sqlite3."""
        for _ in range(MAX_HOPS):
            found = self.settle(e, scope)
            if found.kind == "outside":
                return found.value
            e, scope = found.value, found.scope
            if found.kind == "param" and getattr(e, "annotation", None) is not None:
                e, scope = quoted(e.annotation) or e.annotation, scope.parent or scope
            elif found.kind not in ("value", "with"):
                return ""
            elif isinstance(e, ast.Call):
                e = e.func
            elif isinstance(e, (ast.Attribute, ast.Await, ast.Subscript)):
                e = e.value
            else:
                return ""
        return ""

    def made(self, expr: ast.AST | None, scope: Scope) -> tuple[ast.Call, Scope] | None:
        """The call that makes what an expression stands for, through any function here that does
        nothing but give it back."""
        for _ in range(MAX_HOPS):
            found = self.settle(expr, scope) if expr is not None else Settled("unknown")
            expr, scope = found.value, found.scope
            if found.kind == "value" and isinstance(expr, ast.Await):
                expr = expr.value
            if found.kind != "value" or not isinstance(expr, ast.Call):
                return None
            maker = self.settle(expr.func, scope)
            if maker.kind != "def":
                return expr, scope
            back = [n.value for n in ast.walk(maker.value) if isinstance(n, ast.Return) and n.value]
            if len(back) != 1:
                return None
            expr, scope = back[0], maker.scope.module.scopes[maker.value]
        return None

    def string(self, expr: ast.AST | None, scope: Scope) -> str | None:
        """The text an expression comes to, when the code spells it out."""
        if expr is None:
            return None
        found = self.settle(expr, scope)
        if found.kind == "value" and isinstance(found.value, ast.Constant):
            return found.value.value if isinstance(found.value.value, str) else None
        return None

    def named_function(self, name: str, *modules: Module) -> tuple | None:
        """The function that runs a schema's tool, in the files that hold the schema and the
        call: the one that shares its name, or the one a dict of handlers keeps under it."""
        for module in modules:
            if module.named is None:
                module.named = {}
                for fn, scope in module.functions:
                    module.named.setdefault(fn.name, (scope.module.scopes[fn], fn))
            if name in module.named:
                return module.named[name]
        for module in modules:
            for value, scope in module.handlers.get(name, []):
                if isinstance(value, ast.Lambda):
                    return (module.scopes[value], value)
                found = self.settle(value, scope)
                if found.kind == "def":
                    return (found.scope.module.scopes[found.value], found.value)
        return None

    def makes_tool(self, dec: ast.AST, scope: Scope) -> str:
        """The library whose decorator makes a function a tool here, or ""."""
        func = dec.func if isinstance(dec, ast.Call) else dec
        origin = self.origin(func, scope)
        return origin.split(".")[0] if TOOL_MAKERS.search(origin) else ""
