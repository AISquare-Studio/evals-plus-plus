"""A repo's source files, and what each name in them stands for, for the scan.

Python is parsed with `ast` and never imported. A name is followed through assignments, imports
and classes of this repo until it is something the code spells out, or until only a run could
say: then the answer is that, and never a guess.
"""

from __future__ import annotations

import ast
import re
import sys
import warnings
from dataclasses import dataclass
from pathlib import Path

from evals_plus_plus import suites
from evals_plus_plus.jstext import Script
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
# A file may use syntax newer than the Python that reads it, so the line names the version.
PYTHON = f"{sys.version_info[0]}.{sys.version_info[1]}"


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
        self.added: dict[str, list[tuple]] = {}

    def bind(self, name: str, kind: str, value: object, scope: Scope | None = None) -> None:
        self.names.setdefault(name, []).append(Bind(kind, value, scope or self))

    def owner(self, name: str) -> Scope | None:
        """The scope a name is read from: this one, then each function around it, then the
        module. A class body is seen only from itself, as in Python."""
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

    def __init__(self, path: Path, rel: str, text: str):
        self.path, self.rel, self.text = path, rel, text
        self.tree = parse(text)
        self.calls: list[tuple[ast.Call, Scope, str]] = []
        self.functions: list[tuple[ast.AST, Scope]] = []
        self.scopes: dict[ast.AST, Scope] = {}
        self.stars: list[tuple[str, int]] = []
        # Each dict entry that holds a function, by its key: how many loops look a tool up.
        self.handlers: dict[str, list[tuple[ast.AST, Scope]]] = {}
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
            if isinstance(target.value, ast.Name) and isinstance(key, ast.Constant):
                scope.bind(f"{target.value.id}[{key.value}]", kind, value)
        elif isinstance(target, (ast.Tuple, ast.List)):
            same = isinstance(value, (ast.Tuple, ast.List)) and len(value.elts) == len(target.elts)
            for i, part in enumerate(target.elts):
                if same and kind == "value":
                    self._target(part, kind, value.elts[i], scope)
                else:
                    self._target(part, "other", None, scope)
        elif isinstance(target, ast.Starred):
            self._target(target.value, "other", None, scope)

    def _add(self, target: ast.AST, expr: ast.AST, one: bool, scope: Scope) -> None:
        """`x.append(y)`, `x.extend(ys)` and `x += ys`, on the scope that owns x."""
        name = _dotted(target)
        owner = scope.holder() if name.startswith("self.") else scope.owner(name) or scope
        if name and owner is not None:
            owner.added.setdefault(name, []).append((expr, one, scope))

    def _visit(self, node: ast.AST, scope: Scope, name: str = "") -> None:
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
            inner = Scope(node, scope, self)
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
        elif isinstance(node, ast.AugAssign):
            self._add(node.target, node.value, False, scope)
            self._visit(node.value, scope)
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
        else:
            if isinstance(node, ast.Dict):
                for key, value in pairs(node).items():
                    if isinstance(key, str) and isinstance(value, (ast.Lambda, ast.Name)):
                        self.handlers.setdefault(key, []).append((value, scope))
            if isinstance(node, ast.Call):
                self.calls.append((node, scope, name))
                if isinstance(node.func, ast.Attribute) and node.args:
                    if node.func.attr in ("append", "extend"):
                        one = node.func.attr == "append"
                        self._add(node.func.value, node.args[0], one, scope)
                    elif node.func.attr == "insert" and len(node.args) == 2:
                        self._add(node.func.value, node.args[1], True, scope)
            # A call wrapped in another keeps the name it is set to: x = await f(...).
            keep = isinstance(node, (ast.Await, ast.Return, ast.Expr, ast.Call, ast.Attribute))
            for child in ast.iter_child_nodes(node):
                self._visit(child, scope, name if keep else "")

    def _import(self, node: ast.Import | ast.ImportFrom, scope: Scope) -> None:
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.asname:
                    scope.bind(a.asname, "import", (a.name, None, 0))
                else:
                    scope.bind(a.name.split(".")[0], "import", (a.name.split(".")[0], None, 0))
            return
        for a in node.names:
            if a.name == "*":
                self.stars.append((node.module or "", node.level))
            else:
                scope.bind(a.asname or a.name, "import", (node.module or "", a.name, node.level))


@dataclass
class Settled:
    """What an expression comes to once its names are followed: `kind` is `value`, `def`,
    `class`, `module`, `outside` (a dotted name from a library), or, when no one thing is
    known, `param`, `with`, `other`, `many` or `unknown`."""

    kind: str
    value: object = None
    scope: Scope | None = None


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
    name = _dotted(node)
    return (name if len(name) <= 40 else "…" + name[-39:]) or "a call"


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
        # Each pydantic-ai agent or toolset, by its call's id: the functions decorated onto it.
        self.decorated: dict[int, list[tuple]] = {}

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
            text = self.text(rel)
            if text is not None:
                try:
                    self.modules[rel] = Module(self.paths[rel], rel, text)
                except SyntaxError as e:
                    why = f"Python {PYTHON} cannot parse it: {e.msg}"
                    self.failed.append(Unread(rel, e.lineno or 1, why))
                except (ValueError, RecursionError, MemoryError):
                    self.failed.append(Unread(rel, 1, f"Python {PYTHON} cannot parse it"))
        return self.modules[rel]

    def script(self, rel: str) -> Script | None:
        if rel not in self.scripts:
            self.scripts[rel] = None
            text = self.text(rel)
            if text is not None:
                script = Script(rel, text)
                if script.broken:
                    why = "its brackets do not pair up as read here"
                    self.failed.append(Unread(rel, script.line(script.broken - 1), why))
                self.scripts[rel] = script
        return self.scripts[rel]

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
        """A name at the top of another file of this repo."""
        module = self.module(rel)
        if module is None:
            return Settled("unknown")
        return self.name(name, module.top, hops)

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
        for module, level in scope.module.stars:
            rel = self.local(module, level, scope.module.rel)
            found = self.member(rel, name, hops + 1) if rel else Settled("unknown")
            if found.kind != "unknown":
                return found
        return Settled("unknown")

    def attribute(self, holder: Scope, name: str, hops: int = 0) -> Settled:
        """`self.x` or `Class.x`: set in a method, in the class body, or in a base class here."""
        if hops > MAX_HOPS:
            return Settled("unknown")
        for key in (f"self.{name}", name):
            if key in holder.names:
                return self._bound(holder.names[key], hops)
        for base in holder.node.bases:
            up = self.settle(base, holder.parent, hops + 1)
            if up.kind == "class":
                found = self.attribute(up.scope.module.scopes[up.value], name, hops + 1)
                if found.kind != "unknown":
                    return found
        return Settled("unknown")

    def settle(self, expr: ast.AST, scope: Scope, hops: int = 0) -> Settled:
        """Follow names, imports and attributes until something that is not a name."""
        if hops > MAX_HOPS:
            return Settled("unknown")
        if isinstance(expr, ast.Name):
            return self.name(expr.id, scope, hops)
        if isinstance(expr, ast.Subscript) and not isinstance(expr.value, ast.Subscript):
            # Agent[Deps](...) is Agent(...); a list's item is not known.
            base = self.settle(expr.value, scope, hops + 1)
            return base if base.kind in ("class", "outside") else Settled("value", expr, scope)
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
            for fn, scope in module.functions:
                if fn.name == name:
                    return (scope.module.scopes[fn], fn)
        for module in modules:
            for value, scope in module.handlers.get(name, []):
                if isinstance(value, ast.Lambda):
                    return (module.scopes[value], value)
                found = self.settle(value, scope)
                if found.kind == "def":
                    return (found.scope.module.scopes[found.value], found.value)
        return None

    def tool_of(self, dec: ast.AST, scope: Scope) -> ast.Call | None:
        """The pydantic-ai Agent or FunctionToolset an `@agent.tool` decorator belongs to."""
        func = dec.func if isinstance(dec, ast.Call) else dec
        if not isinstance(func, ast.Attribute) or func.attr not in ("tool", "tool_plain"):
            return None
        found = self.settle(func.value, scope)
        if found.kind == "value" and isinstance(found.value, ast.Call):
            origin = self.origin(found.value.func, found.scope)
            if re.search(r"^pydantic_ai\..*\b(Agent|FunctionToolset)$", origin):
                return found.value
        return None

    def makes_tool(self, dec: ast.AST, scope: Scope) -> str:
        """The library whose decorator makes a function a tool here, or ""."""
        func = dec.func if isinstance(dec, ast.Call) else dec
        origin = self.origin(func, scope)
        if TOOL_MAKERS.search(origin):
            return origin.split(".")[0]
        return "pydantic_ai" if self.tool_of(dec, scope) else ""
