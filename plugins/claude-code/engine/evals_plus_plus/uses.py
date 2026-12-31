"""Every use a repo makes of an agent, its tool list, its toolset or the dict of its arguments.

An agent's count is exact only when each of these uses is one known here: it only reads, or it
adds a tool the code spells out. Any other, such as a function of another library that takes the
list, a copy, or a method not known here, is said with its line, and the count is "at least N".
"""

from __future__ import annotations

import ast
from collections import deque

from evals_plus_plus.source import (
    FUNCTIONS,
    Module,
    Scope,
    arg,
    code,
    empty,
    kw,
    said,
)
from evals_plus_plus.suites import _dotted

AGENT, COPY, LIST, DICT, TOOLSET = "agent", "copy", "list", "dict", "toolset"
MADE = "made "  # before one of these: a function that gives it back
_WHAT = {
    AGENT: "the agent",
    COPY: "a copy of the agent",
    LIST: "the tool list",
    DICT: "the dict of its arguments",
    TOOLSET: "the toolset",
}
MCP_WHY = "an MCP server's tools, known only when it answers"
TAKEN_WHY = "the list has a tool taken out or replaced at run time"
BRANCH_WHY = "a tool is added here only when a condition holds"
TOOL_WORDS = ("tools", "functions", "toolsets", "extra_tools")
RUNS = {"run", "run_sync", "run_stream", "run_stream_sync", "run_stream_events", "iter", "override"}
# Others that only look at a value, and Python's own functions that do.
_LOOKS = {
    *("logging", "json", "pprint", "typing", "inspect", "rich", "structlog", "loguru", "itertools"),
}
_BUILTINS = {
    *("print", "len", "str", "repr", "isinstance", "type", "id", "hash", "bool", "list", "tuple"),
    *("sorted", "set", "frozenset", "enumerate", "zip", "map", "filter", "any", "all", "iter"),
    *("reversed", "next", "dict", "hasattr", "callable", "issubclass", "format", "sum", "max"),
}
_LOGS = {"debug", "info", "warning", "error", "exception", "critical", "log"}
# Methods of a model's client that take a tool list to send it.
_SENDS = {
    *("create", "parse", "stream", "bind", "bind_tools", "bind_functions", "invoke", "ainvoke"),
    *("count_tokens", "tool_runner", "with_structured_output", "generate", "agenerate"),
}
_ADDS = {"tool", "tool_plain", "toolset", "add_function", "add_tool"}
# What an agent of these libraries is read, run or set by that brings it no tool.
_AGENT_WORDS = {
    *("name", "instructions", "model", "model_settings", "handoffs", "handoff_description"),
    *("prompt", "output_type", "hooks", "input_guardrails", "output_guardrails", "as_tool"),
    *("tool_use_behavior", "reset_tool_choice", "mcp_config", "get_system_prompt", "get_prompt"),
    *("clone", "to_cli", "to_cli_sync", "to_a2a", "to_ag_ui", "to_web", "deps_type", "retries"),
    *("system_prompt", "output_validator", "instrument", "end_strategy", "event_stream_handler"),
    *("role", "goal", "backstory", "llm", "verbose", "kickoff", "kickoff_async", "akickoff"),
    *("execute_task", "allow_delegation", "max_iter", "max_rpm", "step_callback", "memory"),
    *("invoke", "ainvoke", "stream", "astream", "astream_events", "batch", "abatch", "arun"),
    *("max_iterations", "max_execution_time", "with_config", "get_graph", "id", "__name__"),
    *("get_all_tools", "return_intermediate_steps", "handle_parsing_errors", "description"),
    *("default_options", "history_processors", "output_json_schema", "knowledge", "crew"),
    *RUNS,
}
_LIST_WORDS = {"copy", "index", "count", "sort", "reverse", "__len__", "__contains__", "__iter__"}
_DICT_WORDS = {"get", "keys", "items", "values", "copy"}
_TOOLSET_WORDS = {
    *("tools", "filtered", "prefixed", "prepared", "renamed", "approval_required", "id"),
    *("get_tools", "label", "instructions", "with_metadata", "include_return_schemas"),
}
_WORDS = {AGENT: _AGENT_WORDS, COPY: _AGENT_WORDS, LIST: _LIST_WORDS, DICT: _DICT_WORDS}
_WORDS[TOOLSET] = _TOOLSET_WORDS
# Decorators under which a function still gives back what it returns.
_KEEPS = {
    *("cache", "lru_cache", "cached_property", "property", "staticmethod", "classmethod", "agent"),
    *("override", "cache_resource", "alru_cache", "overload", "abstractmethod"),
}


def known(path: str) -> bool:
    """Whether a path is in an agent library this scan reads. What such a library is handed it
    runs or wires, and gives no tool to."""
    root = path.split(".")[0]
    return root in ("agents", "pydantic_ai", "openai", "anthropic") or root.startswith(
        ("langchain", "langgraph", "crewai")
    )


class Uses:
    """Follows one agent's values from the place each is made to every place it is used. What it
    finds goes to `reader`, the `_List` that keeps the agent's tools and unread parts."""

    def __init__(self, reader):
        self.reader, self.repo = reader, reader.repo
        self.seen: set = set()
        self.todo: deque = deque()
        self.own: set[int] = set()  # dict nodes the reader reads by itself
        self.home: set[int] = set()  # the conditions the agent itself is made under
        self.busy = False

    def follow(self, node: ast.AST, scope: Scope, kind: str) -> None:
        if (id(node), kind) in self.seen:
            return
        self.seen.add((id(node), kind))
        if kind == AGENT:
            self.home |= {id(n) for n in self._conditions(node, scope.module)}
        self.todo.append((self._value, (node, scope, kind)))
        self._run()

    def _run(self) -> None:
        if self.busy:
            return  # asked from inside: the loop below comes to it
        self.busy = True
        try:
            while self.todo:
                self.repo.clock.check()
                do, given = self.todo.popleft()
                do(*given)
        finally:
            self.busy = False

    def _no(self, kind: str, does: str, node: ast.AST, scope: Scope) -> None:
        what = _WHAT[kind.split()[-1]]
        self.reader.no(f"{what} {does}", node, scope, once=True)

    def _conditions(self, node: ast.AST, module: Module) -> list[ast.AST]:
        """Each `if` and `match` around a node, inside its own function."""
        out, parent = [], module.index().parent
        while node is not None and not isinstance(node, (*FUNCTIONS, ast.Lambda)):
            up = parent.get(node)
            if isinstance(up, (ast.If, ast.IfExp)) and node is not up.test:
                out += [] if _always(up.test) else [up]
            elif type(up).__name__ == "Match":
                out.append(up)
            node = up
        return out

    def _put(self, node: ast.AST, scope: Scope, how, *given) -> None:
        """What a use adds; under a condition the agent is not under, it may not be there."""
        how(*given)
        if any(id(n) not in self.home for n in self._conditions(node, scope.module)):
            self.reader.no(BRANCH_WHY, node, scope, once=True)

    # Names, attributes and functions that hold a value.

    def name(self, owner: Scope, name: str, kind: str) -> None:
        """Each use of a name, where it is set and in every file that imports it."""
        self.todo.append((self._name, (owner, name, kind)))
        self._run()

    def _name(self, owner: Scope, name: str, kind: str) -> None:
        if (id(owner), name, kind) in self.seen:
            return
        self.seen.add((id(owner), name, kind))
        self._set_twice(owner, name, name)
        for node, scope in _in_order(owner.module.index().names.get(name, [])):
            if scope.owner(name) is owner:
                self._use(node, scope, kind)
        if isinstance(owner.node, ast.ClassDef):
            self.attribute(owner, name, kind)
        self._by_all_names(owner, kind)
        if owner is owner.module.top:
            self._exported(owner.module, name, kind)

    def _by_all_names(self, owner: Scope, kind: str) -> None:
        """Code that reaches every name around it at once, `globals()` or `exec(...)`, may reach
        this one."""
        index, top = owner.module.index(), owner is owner.module.top
        for word in ("globals", "locals", "vars", "exec"):
            for node, scope in index.names.get(word, []):
                call = index.parent.get(node)
                if not isinstance(call, ast.Call) or call.func is not node:
                    continue
                if (word in ("vars", "locals") and call.args) or (word == "globals" and not top):
                    continue
                if scope is owner or (top and word in ("globals", "exec")):
                    self._no(kind, f"may be reached by {word}()", call, scope)
        for node, scope in index.attributes.get("modules", []) if top else []:
            if _dotted(node) == "sys.modules":
                self._no(kind, "may be reached by sys.modules", node, scope)

    def _set_twice(self, owner: Scope, key: str, name: str) -> None:
        binds = [b for b in owner.names.get(key, []) if not (b.kind == "value" and empty(b.value))]
        if len(binds) > 1 and not all(b.kind == "import" for b in binds):
            node = binds[1].value if isinstance(binds[1].value, ast.AST) else None
            self.reader.no(f"{name} is set in {len(binds)} places", node, binds[1].scope, once=True)

    def _exported(self, module: Module, name: str, kind: str) -> None:
        for rel in self.repo.importers(module.rel):
            read = self.repo.modules.get(rel)
            if name not in (read.text if read else self.repo.text(rel) or ""):
                continue
            other = self.repo.module(rel)
            if other is None or other is module:
                continue
            for local, scope, (path, inner, level) in other.imports:
                if inner == name and self.repo.local(path, level, rel) == module.rel:
                    self._name(scope.owner(local) or scope, local, kind)
                elif inner != name:
                    self._whole(module, other, local, kind)
            for node, scope in other.index().attributes.get(name, []):
                on = self.repo.settle(node.value, scope)
                if on.kind == "module" and on.value == module.rel:
                    self._use(node, scope, kind)
            star = any(self.repo.local(*s, rel) == module.rel for s in other.stars)
            if star and (rel, name, kind) not in self.seen:
                self.seen.add((rel, name, kind))
                for node, scope in other.index().names.get(name, []):
                    if scope.owner(name) is None:
                        self._use(node, scope, kind)
                self._exported(other, name, kind)

    def _whole(self, module: Module, other: Module, local: str, kind: str) -> None:
        """`fill(desk)` after `import desk`: a use of every name in that file."""
        index = other.index()
        for node, scope in index.names.get(local, []):
            up = index.parent.get(node)
            if isinstance(up, ast.Attribute) or (id(node), kind) in self.seen:
                continue
            on = self.repo.settle(node, scope)
            if on.kind == "module" and on.value == module.rel:
                self.seen.add((id(node), kind))
                self._no(kind, f"is in {local}, which is used whole here", node, scope)

    def attribute(self, holder: Scope, name: str, kind: str) -> None:
        """Each use of `self.x` in a class, and of `x` on an object that may be one of it."""
        self.todo.append((self._attribute, (holder, name, kind)))
        self._run()

    def _attribute(self, holder: Scope, name: str, kind: str) -> None:
        if (id(holder), "." + name, kind) in self.seen:
            return
        self.seen.add((id(holder), "." + name, kind))
        self._set_twice(holder, f"self.{name}", f"self.{name}")
        for rel in (holder.module.rel, *self.repo.importers(holder.module.rel)):
            module = self.repo.modules.get(rel)
            if module is None and f".{name}" in (self.repo.text(rel) or ""):
                module = self.repo.module(rel)
            for node, scope in _in_order(module.index().attributes.get(name, []) if module else []):
                if self._may_be(node.value, scope, holder):
                    self._use(node, scope, kind)

    def _may_be(self, on: ast.AST, scope: Scope, holder: Scope) -> bool:
        """Whether a value may be an object of a class; one that no code here tells may be."""
        if isinstance(on, ast.Name) and on.id in ("self", "cls"):
            own = scope.holder()
            return own is not None and self._related(own, holder)
        found = self.repo.settle(on, scope)
        if found.kind == "param" and getattr(found.value, "annotation", None) is not None:
            found = self.repo.settle(found.value.annotation, found.scope.parent or found.scope)
        elif found.kind == "value" and isinstance(found.value, ast.Call):
            made = self.repo.settle(found.value.func, found.scope)
            found = made if made.kind in ("class", "outside") else found
        if found.kind == "class":
            return self._related(found.scope.module.scopes[found.value], holder)
        return found.kind not in ("outside", "module", "def")

    def _related(self, a: Scope, b: Scope) -> bool:
        return a is b or a in self.repo.lineage(b) or b in self.repo.lineage(a)

    def instances(self, holder: Scope) -> None:
        """The agents made of a class of this repo: `self` in it, and what calling it gives."""
        for name in ("tools", "mcp_servers"):
            self.attribute(holder, name, LIST if name == "tools" else COPY)
        self.name(holder.parent, holder.node.name, MADE + AGENT)

    # One use.

    def _use(self, node: ast.AST, scope: Scope, kind: str) -> None:
        if isinstance(node.ctx, ast.Load):
            self.follow(node, scope, kind)
            return
        up = scope.module.index().parent[node]
        if isinstance(up, ast.AugAssign):
            if kind == LIST and isinstance(up.op, ast.Add):
                self._put(up, scope, self.reader.all, up.value, scope)
            elif kind == DICT and isinstance(up.op, ast.BitOr):
                self._put(up, scope, self.reader.spread, up.value, scope)
            else:
                self._no(kind, "is changed in place", node, scope)

    def _value(self, node: ast.AST, scope: Scope, kind: str) -> None:
        up = scope.module.index().parent.get(node)
        if isinstance(up, (ast.Await, ast.NamedExpr)):
            if isinstance(up, ast.NamedExpr):
                self._kept(up.target, scope, kind)
            self.follow(up, scope, kind)
        elif isinstance(up, (ast.IfExp, ast.BoolOp)):
            if node is not getattr(up, "test", None):
                if kind == AGENT:
                    self._no(kind, "is one of several, picked at run time", up, scope)
                self.follow(up, scope, kind)
        elif isinstance(up, (ast.Assign, ast.AnnAssign)):
            for target in up.targets if isinstance(up, ast.Assign) else [up.target]:
                self._kept(target, scope, kind)
        elif isinstance(up, ast.Return):
            self._given_back(node, scope, kind)
        elif isinstance(up, ast.Attribute):
            self._member(up, scope, kind)
        elif isinstance(up, ast.Subscript) and node is up.value:
            self._item(up, scope, kind)
        elif isinstance(up, ast.Call):
            if up.func is not node:
                self._handed(up, node, None, scope, kind)
            elif kind.startswith(MADE):
                self.follow(up, scope, kind[len(MADE) :])
        elif isinstance(up, ast.keyword):
            call = scope.module.index().parent[up]
            if isinstance(call, ast.Call) and not (up.arg is None and kind == DICT):
                self._handed(call, node, up.arg, scope, kind)
        elif isinstance(up, (ast.List, ast.Tuple, ast.Set, ast.Dict)):
            self._boxed(up, node, scope, kind)
        elif isinstance(up, (ast.withitem, ast.For, ast.AsyncFor, ast.comprehension)):
            if isinstance(up, ast.withitem) and up.optional_vars is not None:
                self._kept(up.optional_vars, scope, kind)
            elif not isinstance(up, ast.withitem) and kind not in (LIST, DICT):
                self._no(kind, "is gone through at run time", node, scope)
        elif isinstance(up, (ast.Yield, ast.YieldFrom)):
            self._no(kind, "is given out by a generator", node, scope)
        elif isinstance(up, (ast.arguments, ast.Lambda)):
            self._no(kind, "is given to a function as its default or its answer", node, scope)
        # Else it is only looked at: a test, a comparison, a sum of lists, a text or an item.

    def _kept(self, target: ast.AST, scope: Scope, kind: str) -> None:
        """A value set to a name, an attribute or an item."""
        if isinstance(target, ast.Name):
            self._name(scope.owner(target.id) or scope, target.id, kind)
        elif isinstance(target, ast.Attribute) and id(target) not in self.own:
            holder = scope.holder()
            if holder is not None and _dotted(target.value) in ("self", "cls"):
                self._attribute(holder, target.attr, kind)
            else:
                self._no(kind, f"is kept as {code(target)}", target, scope)
        elif isinstance(target, ast.Subscript) and id(target) not in self.own:
            self._no(kind, f"is kept in {code(target.value)}", target, scope)
        elif isinstance(target, (ast.Tuple, ast.List)):
            self._no(kind, "is taken apart at run time", target, scope)

    def _boxed(self, box: ast.AST, node: ast.AST, scope: Scope, kind: str) -> None:
        """A value inside a list, a tuple or a dict the code writes out."""
        up = scope.module.index().parent.get(box)
        if id(box) in self.own or (isinstance(box, ast.Dict) and _spreads(box, node)):
            return
        if isinstance(up, ast.Assign) and isinstance(box, ast.Tuple):
            target = up.targets[0]
            if isinstance(target, ast.Tuple) and len(target.elts) == len(box.elts):
                self._kept(target.elts[box.elts.index(node)], scope, kind)
                return
        call = scope.module.index().parent.get(up) if isinstance(up, ast.keyword) else up
        if isinstance(call, ast.Call) and up is not getattr(call, "func", None):
            self._handed(call, box, getattr(up, "arg", None), scope, kind, boxed=True)
        elif not isinstance(up, ast.Compare):
            self._no(kind, "is kept in another list or dict", node, scope)

    def _given_back(self, node: ast.AST, scope: Scope, kind: str) -> None:
        """A function that returns the value: each call of it is the value again."""
        at: Scope | None = scope
        while at is not None and not isinstance(at.node, FUNCTIONS):
            at = at.parent
        if at is None or at.parent is None:
            return
        fn, outer = at.node, at.parent
        if kind.startswith(MADE + MADE):  # a function that may give back itself
            self._no(kind, f"is given back by {fn.name}() through others", node, scope)
            return
        names = [_dotted(d).split(".")[-1] for d in fn.decorator_list]
        odd = next((n for n in names if n not in _KEEPS), None)
        if odd is not None:
            self._no(kind, f"is given back by {fn.name}(), which @{odd} wraps", node, scope)
        elif isinstance(outer.node, ast.ClassDef):
            read = "property" in names or "cached_property" in names
            self._attribute(outer, fn.name, kind if read else MADE + kind)
        else:
            self._name(outer.owner(fn.name) or outer, fn.name, MADE + kind)

    # A method, an attribute or an item of it.

    def _member(self, at: ast.Attribute, scope: Scope, kind: str) -> None:
        up = scope.module.index().parent.get(at)
        call = up if isinstance(up, ast.Call) and up.func is at else None
        word = at.attr
        if kind.startswith(MADE):
            if word not in ("__name__", "cache_clear"):
                self._no(kind, f"is made by a function used as {code(at)}", at, scope)
        elif kind in (AGENT, COPY) and word in ("tools", "mcp_servers", "handoffs"):
            self._list_of(at, up, scope, kind)
        elif not isinstance(at.ctx, ast.Load):
            if kind != COPY and word not in _WORDS[kind]:
                self._no(kind, f"has its {word} set", at, scope)
        elif kind == LIST and word in ("append", "extend", "insert") and call is not None:
            item = call.args[-1] if call.args else None
            if item is not None:
                how = self.reader.all if word == "extend" else self.reader.one
                self._put(call, scope, how, item, scope)
        elif kind == LIST and word in ("remove", "pop", "clear"):
            self.reader.no(TAKEN_WHY, at, scope, once=True)
        elif kind == DICT and call is not None and word in ("update", "setdefault", "pop"):
            self._merged(call, word, scope)
        elif kind in (AGENT, TOOLSET) and word in _ADDS:
            self._added(at, call, scope)
        elif word not in _WORDS[kind]:
            what = f"has {word}() called, which this scan does not know"
            self._no(kind, what if call else f"has its {word} used", at, scope)
        elif call is not None and word in RUNS and kind == AGENT:
            self.repo.claimed.add(id(call))
            for name in ("tools", "builtin_tools"):
                self._put(call, scope, self.reader.all, kw(call, name), scope)
            self._put(call, scope, self.reader.toolsets, kw(call, "toolsets"), scope)
        elif call is not None and word == "clone" and kind == AGENT and kw(call, "tools") is None:
            self.follow(call, scope, COPY)  # the two share one list

    def _list_of(self, at: ast.Attribute, up: ast.AST, scope: Scope, kind: str) -> None:
        """`agent.tools`, `agent.mcp_servers` and `agent.handoffs`, read or set."""
        value = getattr(up, "value", None) if not isinstance(at.ctx, ast.Load) else None
        added = isinstance(up, ast.Attribute) and up.attr in ("append", "extend", "insert")
        if at.attr == "tools" and value is None:
            self.follow(at, scope, LIST)
        elif at.attr == "tools" and kind == AGENT:
            self.own.add(id(at))
            self._put(up, scope, self.reader.all, value, scope)
        elif at.attr == "mcp_servers" and (added or (value is not None and not empty(value))):
            self.reader.no(MCP_WHY, at, scope)
        elif at.attr == "handoffs" and added and kind == AGENT:
            call = scope.module.index().parent.get(up)
            if isinstance(call, ast.Call) and call.args:
                self.reader.handed.append((call.args[-1], up.attr != "extend", scope))

    def _item(self, at: ast.Subscript, scope: Scope, kind: str) -> None:
        key, up = said(at.slice), scope.module.index().parent.get(at)
        if kind == LIST:
            if not isinstance(at.ctx, ast.Load):
                self.reader.no(TAKEN_WHY, at, scope, once=True)
        elif kind != DICT:
            self._no(kind, "is read by a key", at, scope)
        elif isinstance(at.ctx, ast.Load):
            if key in TOOL_WORDS:
                self.follow(at, scope, LIST)
        elif isinstance(at.ctx, ast.Del) or not key:
            if not key or key in TOOL_WORDS:
                self._no(kind, "is changed by a key known only at run time", at, scope)
        elif key in TOOL_WORDS and isinstance(up, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
            self.own.add(id(at))
            self._put(up, scope, self.reader.all, up.value, scope)

    def _merged(self, call: ast.Call, word: str, scope: Scope) -> None:
        """`params.update(...)`, `params.setdefault("tools", ...)` and `params.pop("tools")`."""
        if word == "update":
            for k in call.keywords:
                if k.arg in TOOL_WORDS:
                    self._put(call, scope, self.reader.all, k.value, scope)
            for more in [*call.args, *[k.value for k in call.keywords if k.arg is None]]:
                self._put(call, scope, self.reader.spread, more, scope)
            return
        key = said(call.args[0]) if call.args else ""
        if word == "setdefault" and key in TOOL_WORDS and len(call.args) == 2:
            self._put(call, scope, self.reader.all, call.args[1], scope)
        elif not key or key in TOOL_WORDS:
            self._no(DICT, "is changed by a key known only at run time", call, scope)

    def _added(self, at: ast.Attribute, call: ast.Call | None, scope: Scope) -> None:
        """pydantic-ai's `@agent.tool`, `agent.tool(fn)`, `agent.tool(retries=2)(fn)`, and a
        toolset's `add_function(fn)` and `add_tool(tool)`."""
        parent, top = scope.module.index().parent, call or at
        over = parent.get(top)
        if isinstance(over, FUNCTIONS) and top in over.decorator_list:
            if at.attr == "toolset":
                why = f"the toolset that {over.name}() makes is known only at run time"
                self.reader.no(why, over, scope)
            else:
                self._put(over, scope, self.reader.function, over, scope, call, scope)
            return
        by = over if isinstance(over, ast.Call) and over.func is top else call
        given = arg(by, 0, "func", "function", "tool") if by is not None else None
        if given is None:
            if call is None:
                self._no(AGENT, f"has its {at.attr} handed on", at, scope)
            return
        found = self.repo.settle(given, scope)
        if at.attr == "add_tool":
            self._put(by, scope, self.reader.one, given, scope)
        elif found.kind == "def" and at.attr != "toolset":
            self._put(by, scope, self.reader.function, found.value, found.scope, call, scope)
        else:
            why = f"{code(at)}() adds what is known only at run time"
            self.reader.no(why, by, scope)

    # A call it is handed to.

    def _handed(
        self,
        call: ast.Call,
        node: ast.AST,
        word: str | None,
        scope: Scope,
        kind: str,
        boxed: bool = False,
    ) -> None:
        func, found = call.func, self.repo.settle(call.func, scope)
        if found.value == "functools.partial" and call.args and call.args[0] is not node:
            func = call.args[0]  # what it will be handed to
            found = self.repo.settle(func, scope)
            boxed = boxed or found.kind in ("def", "class")
        path = found.value if found.kind == "outside" else ""
        tail = path.split(".")[-1] or getattr(func, "attr", "") or _dotted(func)
        ours = found.kind in ("def", "class") and not boxed
        if ours and self._into(found, call, node, word, kind):
            return
        if not path and found.kind == "value":
            path = self.repo.library(func, scope)
        if known(path):
            if kind == AGENT and tail == "Crew" and word == "manager_agent":
                self._no(kind, "is a crew's manager, with tools to hand work on", call, scope)
            elif kind == AGENT and tail == "Task" and kw(call, "tools") is not None:
                self.repo.claimed.add(id(call))
                self._put(call, scope, self.reader.all, kw(call, "tools"), scope)
            return
        if path == "dataclasses.replace" or path.split(".")[0] in _LOOKS:
            return
        plain = isinstance(func, ast.Name) and scope.owner(tail) is None
        if plain and tail in ("getattr", "setattr") and len(call.args) > 1 and not boxed:
            self._by_name(call, tail, scope, kind)
            return
        if (plain and tail in _BUILTINS) or tail in _LOGS or _is_init(func, tail):
            return
        if kind == LIST and (tail in _SENDS or tail in ("extend", "update")) and not plain:
            return
        what = f"is handed to {code(func)}(), which may change it"
        self._no(kind, what, call, scope)

    def _into(self, found, call: ast.Call, node: ast.AST, word: str | None, kind: str) -> bool:
        """A function or a class of this repo it is handed to: the argument that holds it there."""
        fn, module, skip = found.value, found.scope.module, 0
        if found.kind == "class":
            holder = module.scopes[fn]
            if self.reader.built_on(holder)[0]:
                return True  # an agent of a library, which only reads what it is given
            line = self.repo.lineage(holder)
            binds = next((s.names["__init__"] for s in line if "__init__" in s.names), [])
            if not binds:
                if word is None:
                    return False
                self._attribute(holder, word, kind)
                return True
            if binds[0].kind != "def":
                return False
            fn, module, skip = binds[0].value, binds[0].scope.module, 1
        names = [a.arg for a in [*fn.args.posonlyargs, *fn.args.args]]
        if not skip and names[:1] in (["self"], ["cls"]) and isinstance(call.func, ast.Attribute):
            skip = 1
        if word is None and not any(isinstance(a, ast.Starred) for a in call.args):
            place = skip + next(i for i, a in enumerate(call.args) if a is node)
            word = names[place] if place < len(names) else None
        if word not in [*names, *[a.arg for a in fn.args.kwonlyargs]]:
            return False
        self._name(module.scopes[fn], word, kind)
        return True

    def _by_name(self, call: ast.Call, tail: str, scope: Scope, kind: str) -> None:
        """`getattr(agent, "tools")` and `setattr(agent, "tools", [...])`."""
        word = said(call.args[1])
        if tail == "getattr" and word == "tools" and kind in (AGENT, COPY):
            self.follow(call, scope, LIST)
        elif tail == "setattr" and word == "tools" and kind == AGENT and len(call.args) == 3:
            self._put(call, scope, self.reader.all, call.args[2], scope)
        elif word not in _WORDS.get(kind, ()):
            self._no(kind, f"is read or set by {tail}()", call, scope)


def _always(test: ast.AST) -> bool:
    """`if __name__ == "__main__":` and `if TYPE_CHECKING:`, which are no choice of a run."""
    return any(isinstance(n, ast.Name) and n.id == "__name__" for n in ast.walk(test)) or (
        _dotted(test).endswith("TYPE_CHECKING")
    )


def _spreads(box: ast.Dict, node: ast.AST) -> bool:
    """`{**params, ...}`: a new dict, which leaves the first one as it is."""
    return any(v is node and box.keys[i] is None for i, v in enumerate(box.values))


def _is_init(func: ast.AST, tail: str) -> bool:
    """`super().__init__(...)`: read with the class it is in."""
    return tail == "__init__" and isinstance(getattr(func, "value", None), ast.Call)


def _in_order(rows: list) -> list:
    return sorted(rows, key=lambda r: (r[0].lineno, r[0].col_offset))
