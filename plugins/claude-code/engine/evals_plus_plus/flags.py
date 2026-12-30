"""Common mistakes in how an agent is built, each found by reading one place in its code.

Every rule is cautious: it speaks when the code spells the mistake out and stays quiet when only a
run could tell. So no flag is not a pass, and nothing here says an agent is safe or ready. Nothing
is imported, run or sent, no model is called, and a secret's value is never kept or printed.
"""

from __future__ import annotations

import ast
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from evals_plus_plus import __version__ as VERSION
from evals_plus_plus import screens, steps
from evals_plus_plus.look import Look
from evals_plus_plus.source import (
    Module,
    Repo,
    Scope,
    Settled,
    Unread,
    arg,
    kw,
    pairs,
    parse,
    splat,
)
from evals_plus_plus.suites import MAX_FILES, _dotted

RED, ORANGE = "red", "orange"
# Each rule: its severity and its one fix line.
RULES = {
    "argument-in-shell": (
        RED,
        "Pass the command as a list with no shell, and allow only the commands you expect.",
    ),
    "argument-in-eval": (
        RED,
        "Parse the value with ast.literal_eval or json.loads, or offer fixed operations instead.",
    ),
    "argument-in-sql": (
        RED,
        "Keep the SQL text fixed and pass each value as a query parameter.",
    ),
    "secret-in-code": (
        RED,
        "Read it from the environment, and replace the key: git history keeps the old one.",
    ),
    "user-text-in-system-prompt": (
        ORANGE,
        "Keep the system prompt fixed and send the user's words as a user message.",
    ),
    "no-step-limit": (
        ORANGE,
        "Count the turns and stop at a number you choose, with an answer that says it stopped.",
    ),
    "no-description": (
        ORANGE,
        "Say in a sentence or two what the tool does and when to use it.",
    ),
    "hides-errors": (
        ORANGE,
        "Return a short message that says what failed, so the model does not take it as done.",
    ),
    "no-timeout": (
        ORANGE,
        "Set a timeout in seconds that a user would still wait for.",
    ),
}


@dataclass(frozen=True)
class Flag:
    """One mistake at one line: the rule, and one plain sentence."""

    rule: str
    file: str
    line: int
    says: str

    @property
    def severity(self) -> str:
        return RULES[self.rule][0]

    @property
    def fix(self) -> str:
        return RULES[self.rule][1]


# A tool argument that reaches a shell, eval or SQL text.

SHELL_WHY = "puts an argument the model writes into a shell command"
EVAL_WHY = "runs an argument the model writes as Python code"
SQL_WHY = "puts an argument the model writes into SQL text"
_SHELL = re.compile(
    r"^(os\.(system|popen)|subprocess\.(getoutput|getstatusoutput)"
    r"|asyncio(\.subprocess)?\.create_subprocess_shell)$"
)
_PROCESS = re.compile(r"^subprocess\.(run|call|check_call|check_output|Popen)$")
_SHELLS = {"sh", "bash", "zsh", "dash", "cmd", "cmd.exe", "powershell", "pwsh"}
_SHELL_FLAGS = {"-c", "-lc", "-ic", "/c", "/C", "-Command", "-command"}
_SQL_METHODS = {
    *("execute", "executemany", "executescript", "execute_sql", "read_sql", "read_sql_query"),
    *("fetch", "fetchrow", "fetchval", "fetch_all", "fetch_one", "query", "raw", "sql"),
}
_SQL = re.compile(
    r"\bselect\b.*\bfrom\b|\binsert\s+into\b|\bupdate\b.*\bset\b|\bdelete\s+from\b|\bwhere\b"
    r"|\b(drop|create|alter|truncate)\s+(table|view|index|database|schema)\b|\border\s+by\b"
    r"|\bpragma\b",
    re.IGNORECASE | re.DOTALL,
)
_SQL_NAME = re.compile(r"sql|^(query|statement|stmt)$", re.IGNORECASE)
_DATABASE = re.compile(r"cur(sor)?$|conn(ection)?$|db$|database$|session$|engine$|pool$", re.I)
# Methods that give back the text, or a part of it, they are called on.
_TEXT_METHODS = {
    *("strip", "lstrip", "rstrip", "lower", "upper", "title", "capitalize", "casefold", "split"),
    *("splitlines", "removeprefix", "removesuffix", "encode", "decode", "expandtabs", "copy"),
    *("replace", "get", "pop", "items", "values", "model_dump", "dict"),
}
_TEXT_CALLS = {
    *("str", "repr", "list", "tuple", "dict", "text", "Path", "dumps", "loads", "join"),
    *("parse_raw", "model_validate_json", "model_validate"),
}
_CHECK = re.compile(
    r"valid|check|allow|safe|guard|sanit|ensure|verif|assert|confirm|approv|permit", re.IGNORECASE
)
_BAN = re.compile(r"danger|unsafe|block|forbid|deny|denied|malicious|banned|disallow", re.I)
_CHARSET = {"isidentifier", "isalnum", "isdigit", "isalpha", "isnumeric", "isdecimal"}
_PLAIN_TYPES = {
    *("int", "float", "bool", "None", "Optional", "Union", "Literal", "Annotated", "list"),
    *("List", "tuple", "Tuple", "Sequence", "set", "Set", "date", "datetime", "time", "timedelta"),
    *("UUID", "Decimal", "typing", "uuid", "decimal", "typing_extensions", "t"),
}
# What a library hands a tool itself: the model never writes it.
_GIVEN_TYPES = re.compile(
    r"RunContext|ToolContext|ToolRuntime|Injected|RunnableConfig|CallbackManager|InMemoryStore"
)
_GIVEN_NAMES = {"self", "cls", "ctx", "context", "config", "run_manager", "callbacks", "runtime"}


class _Env:
    """What is known at one point of a function: the names that hold text the model wrote, and
    the ones that hold SQL."""

    def __init__(self, hot: set | None = None, sql: set | None = None):
        self.hot, self.sql = set(hot or ()), set(sql or ())

    def copy(self) -> _Env:
        return _Env(self.hot, self.sql)

    def join(self, *others: _Env) -> None:
        for o in others:
            self.hot |= o.hot
            self.sql |= o.sql


def _leaves(body: list) -> bool:
    """Whether a block never falls through to what follows it."""
    if not body:
        return False
    last = body[-1]
    if isinstance(last, (ast.Return, ast.Raise, ast.Continue, ast.Break)):
        return True
    return (
        isinstance(last, ast.Expr)
        and isinstance(last.value, ast.Call)
        and _dotted(last.value) in ("sys.exit", "exit", "quit")
    )


def _annotated(node: ast.AST | None) -> ast.AST | None:
    """A parameter's own type: the first part of Annotated, or the code in a quoted one."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        try:
            return _annotated(parse(node.value, "eval").body)
        except (SyntaxError, ValueError):
            return None
    if isinstance(node, ast.Subscript) and _dotted(node.value).split(".")[-1] == "Annotated":
        inner = node.slice
        return _annotated(inner.elts[0]) if isinstance(inner, ast.Tuple) and inner.elts else inner
    return node


class _Flow:
    """Follows a tool's arguments through its function, and through the functions of this repo it
    hands them to, to a shell, eval or SQL text. A check on the value ends the trail."""

    def __init__(self, repo: Repo, add):
        self.repo, self.add = repo, add
        self.seen: set = set()
        self.who, self.loop, self.nested = "", False, 0

    def tool(self, name: str, scope: Scope, fn: ast.AST) -> None:
        self.who, self.loop = name, False
        self.function(scope, fn, self.arguments(scope, fn), 0)

    def by_hand(self, name: str, scope: Scope, body: list) -> None:
        """A hand-made loop: what the model wrote comes from the tool call it reads."""
        self.who, self.loop = name, True
        self.block(body, _Env(), scope, 0)

    def arguments(self, scope: Scope, fn: ast.AST) -> set[str]:
        """The arguments that hold text the model wrote: not a number, a choice from a fixed
        list, or what the library passes in."""
        a = fn.args
        hot = set()
        for p in [*a.posonlyargs, *a.args, *a.kwonlyargs, a.vararg, a.kwarg]:
            if p is None or p.arg in _GIVEN_NAMES:
                continue
            if p.annotation is not None and _GIVEN_TYPES.search(ast.dump(p.annotation)):
                continue
            if not self._plain(_annotated(p.annotation), scope):
                hot.add(p.arg)
        return hot

    def _plain(self, kind: ast.AST | None, scope: Scope) -> bool:
        if kind is None:
            return False
        for n in ast.walk(kind):
            if isinstance(n, ast.Name) and n.id not in _PLAIN_TYPES:
                found = self.repo.settle(n, scope)
                bases = found.value.bases if found.kind == "class" else []
                if not any(_dotted(b).split(".")[-1].endswith("Enum") for b in bases):
                    return False
        return True

    def function(self, scope: Scope, fn: ast.AST, hot: set[str], depth: int) -> None:
        key = (id(fn), frozenset(hot))
        if hot and depth <= 3 and key not in self.seen:
            self.seen.add(key)
            if isinstance(fn, ast.Lambda):
                self._look(fn.body, _Env(hot), scope, depth)
            else:
                self.block(fn.body, _Env(hot), scope, depth)

    # Statements.

    def block(self, body: list, env: _Env, scope: Scope, depth: int) -> None:
        for stmt in body:
            self._stmt(stmt, env, scope, depth)

    def _stmt(self, s: ast.stmt, env: _Env, scope: Scope, depth: int) -> None:
        if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if env.hot:
                inner = env.copy()
                names = {a.arg for a in [*s.args.args, *s.args.kwonlyargs, *s.args.posonlyargs]}
                inner.hot -= names
                self.block(s.body, inner, scope.module.scopes[s], depth)
        elif isinstance(s, ast.ClassDef):
            return
        elif isinstance(s, ast.If):
            self._look(s.test, env, scope, depth)
            when, unless = self._checked(s.test, env, scope)
            yes, no = env.copy(), env.copy()
            yes.hot -= when
            no.hot -= unless
            self.block(s.body, yes, scope, depth)
            self.block(s.orelse, no, scope, depth)
            after = [e for e, b in ((yes, s.body), (no, s.orelse)) if not _leaves(b)]
            env.hot, env.sql = set(), set()
            env.join(*after)
        elif isinstance(s, (ast.For, ast.AsyncFor, ast.While)):
            if isinstance(s, ast.While):
                self._look(s.test, env, scope, depth)
            else:
                self._look(s.iter, env, scope, depth)
                self._set(s.target, self.carries(s.iter, env, scope), False, env, True)
            # A name set late in a loop is read early the next time round. Loops deep inside
            # others are read once, so the work stays in step with the code.
            self.nested += 1
            for _ in range(2 if self.nested <= 3 else 1):
                inner = env.copy()
                self.block(s.body, inner, scope, depth)
                env.join(inner)
            self.nested -= 1
            self.block(s.orelse, env, scope, depth)
        elif isinstance(s, (ast.With, ast.AsyncWith)):
            for item in s.items:
                self._look(item.context_expr, env, scope, depth)
                if item.optional_vars is not None:
                    self._set(item.optional_vars, False, False, env, True)
            self.block(s.body, env, scope, depth)
        elif isinstance(s, ast.Try) or type(s).__name__ == "TryStar":
            self.block(s.body, env, scope, depth)
            sides = []
            for h in s.handlers:
                side = env.copy()
                self.block(h.body, side, scope, depth)
                if not _leaves(h.body):
                    sides.append(side)
            env.join(*sides)
            self.block(s.orelse, env, scope, depth)
            self.block(s.finalbody, env, scope, depth)
        elif type(s).__name__ == "Match":
            self._look(s.subject, env, scope, depth)
            sides = []
            for case in s.cases:
                side = env.copy()
                self.block(case.body, side, scope, depth)
                sides.append(side)
            env.join(*sides)
        elif isinstance(s, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            if s.value is None:
                return
            self._look(s.value, env, scope, depth)
            hot, sql = self.carries(s.value, env, scope), self._is_sql(s.value, env)
            for target in s.targets if isinstance(s, ast.Assign) else [s.target]:
                self._set(target, hot, sql, env, isinstance(s, ast.AugAssign))
        else:
            for child in ast.iter_child_nodes(s):
                if isinstance(child, ast.expr):
                    self._look(child, env, scope, depth)
            if isinstance(s, ast.Expr) and isinstance(s.value, (ast.Call, ast.Await)):
                call = s.value.value if isinstance(s.value, ast.Await) else s.value
                # validate(command) on its own line raises when the value is wrong.
                if isinstance(call, ast.Call) and _CHECK.search(_dotted(call).split(".")[-1]):
                    env.hot -= {a.id for a in call.args if isinstance(a, ast.Name)}
            elif isinstance(s, ast.Assert):
                env.hot -= self._checked(s.test, env, scope)[0]

    def _set(self, target: ast.AST, hot: bool, sql: bool, env: _Env, more: bool) -> None:
        """A name set to a value; with `more`, one that keeps what it held too."""
        if isinstance(target, (ast.Tuple, ast.List)):
            for t in target.elts:
                self._set(t, hot, sql, env, more)
        elif isinstance(target, ast.Starred):
            self._set(target.value, hot, sql, env, more)
        elif isinstance(target, ast.Subscript):
            self._set(target.value, hot, sql, env, True)
        elif isinstance(target, ast.Name):
            for on, names in ((hot, env.hot), (sql, env.sql)):
                if on:
                    names.add(target.id)
                elif not more:
                    names.discard(target.id)

    def _checked(self, test: ast.AST, env: _Env, scope: Scope) -> tuple[set, set]:
        """The names a test clears: when it holds, and when it does not."""
        none: set = set()
        if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
            yes, no = self._checked(test.operand, env, scope)
            return no, yes
        if isinstance(test, ast.BoolOp):
            sides = [self._checked(v, env, scope) for v in test.values]
            if isinstance(test.op, ast.And):
                return set().union(*[yes for yes, _ in sides]), none
            return none, set().union(*[no for _, no in sides])
        if isinstance(test, ast.Compare) and len(test.ops) == 1:
            left, op, right = test.left, test.ops[0], test.comparators[0]
            if isinstance(left, ast.Name) and not self.carries(right, env, scope):
                if isinstance(op, (ast.In, ast.Eq)):
                    return {left.id}, none
                if isinstance(op, (ast.NotIn, ast.NotEq)):
                    return none, {left.id}
            if isinstance(op, (ast.Is, ast.IsNot)) and isinstance(left, ast.Call):
                yes, no = self._checked(left, env, scope)  # re.match(...) is None
                return (no, yes) if isinstance(op, ast.Is) else (yes, no)
            return none, none
        if isinstance(test, ast.NamedExpr):
            return self._checked(test.value, env, scope)
        if isinstance(test, ast.Await):
            return self._checked(test.value, env, scope)
        if isinstance(test, ast.Call):
            tail = _dotted(test).split(".")[-1]
            names = {a.id for a in test.args if isinstance(a, ast.Name)}
            if tail in _CHARSET and isinstance(test.func, ast.Attribute):
                on = test.func.value
                return ({on.id} if isinstance(on, ast.Name) else none), none
            if _BAN.search(tail):
                return none, names
            if tail in ("match", "fullmatch") or _CHECK.search(tail):
                return names, none
        return none, none

    # Expressions.

    def carries(self, e: ast.AST | None, env: _Env, scope: Scope) -> bool:
        """Whether an expression holds text the model wrote. What an unknown function gives back
        does not: it may have cleaned it."""
        if e is None or isinstance(e, ast.Constant):
            return False
        if isinstance(e, ast.Name):
            return e.id in env.hot
        if isinstance(e, ast.Attribute):
            if self.loop and e.attr == "input" and "tool_use" in scope.module.text:
                return isinstance(e.value, ast.Name)
            if self.loop and e.attr == "arguments":
                return True  # call.function.arguments, the JSON the model wrote
            return self.carries(e.value, env, scope)
        if isinstance(e, ast.Subscript):
            key = e.slice.value if isinstance(e.slice, ast.Constant) else ""
            if self.loop and key == "args" and "call" in _dotted(e.value).lower():
                return True  # tool_call["args"], as LangChain hands it over
            return self.carries(e.value, env, scope)
        if isinstance(e, ast.JoinedStr):
            return any(self.carries(v, env, scope) for v in e.values)
        if isinstance(e, (ast.FormattedValue, ast.Await, ast.Starred, ast.NamedExpr)):
            return self.carries(e.value, env, scope)
        if isinstance(e, ast.BinOp):
            return self.carries(e.left, env, scope) or self.carries(e.right, env, scope)
        if isinstance(e, ast.BoolOp):
            return any(self.carries(v, env, scope) for v in e.values)
        if isinstance(e, ast.IfExp):
            return self.carries(e.body, env, scope) or self.carries(e.orelse, env, scope)
        if isinstance(e, (ast.List, ast.Tuple, ast.Set)):
            return any(self.carries(v, env, scope) for v in e.elts)
        if isinstance(e, ast.Dict):
            return any(self.carries(v, env, scope) for v in e.values)
        if isinstance(e, (ast.ListComp, ast.SetComp, ast.GeneratorExp)):
            return self.carries(e.elt, self._inside(e, env, scope), scope)
        if isinstance(e, ast.Call):
            return self._call_carries(e, env, scope)
        return False

    def _inside(self, comp: ast.AST, env: _Env, scope: Scope) -> _Env:
        inner = env.copy()
        for gen in comp.generators:
            self._set(gen.target, self.carries(gen.iter, inner, scope), False, inner, False)
            for test in gen.ifs:
                inner.hot -= self._checked(test, inner, scope)[0]
        return inner

    def _call_carries(self, e: ast.Call, env: _Env, scope: Scope) -> bool:
        tail = _dotted(e).split(".")[-1] if _dotted(e) else getattr(e.func, "attr", "")
        given = [*e.args, *[k.value for k in e.keywords]]
        if isinstance(e.func, ast.Attribute):
            if tail in _TEXT_METHODS and self.carries(e.func.value, env, scope):
                return True
            if tail in ("format", "format_map", "join", "replace"):
                return any(self.carries(a, env, scope) for a in given)
        if tail in _TEXT_CALLS:
            return any(self.carries(a, env, scope) for a in given)
        return False

    def _is_sql(self, e: ast.AST, env: _Env) -> bool:
        words = []
        for n in ast.walk(e):
            if isinstance(n, ast.Constant) and isinstance(n.value, str):
                words.append(n.value)
            elif isinstance(n, ast.Name) and n.id in env.sql:
                return True
        return bool(_SQL.search(" ".join(words)))

    def _look(self, e: ast.AST, env: _Env, scope: Scope, depth: int) -> None:
        """Every call in an expression: a place the text must not reach, or a function of this
        repo it is handed to."""
        if isinstance(e, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
            env = self._inside(e, env, scope)
        if isinstance(e, ast.Call):
            self._call(e, env, scope, depth)
        for child in ast.iter_child_nodes(e):
            if isinstance(child, (ast.expr, ast.keyword, ast.comprehension)):
                self._look(child, env, scope, depth)

    def _call(self, call: ast.Call, env: _Env, scope: Scope, depth: int) -> None:
        origin = self.repo.origin(call.func, scope)
        tail = origin.split(".")[-1] or _dotted(call).split(".")[-1]
        first = arg(call, 0, "args", "cmd", "command", "sql", "query", "statement")
        rel, line = scope.module.rel, call.lineno
        if self._to_shell(call, origin, tail, first, env, scope):
            self.add("argument-in-shell", rel, line, f"{self.who} {SHELL_WHY}.")
        elif isinstance(call.func, ast.Name) and tail in ("eval", "exec"):
            if scope.owner(tail) is None and self.carries(first, env, scope):
                self.add("argument-in-eval", rel, line, f"{self.who} {EVAL_WHY}.")
        elif tail in _SQL_METHODS and self.carries(first, env, scope):
            on = _dotted(call.func.value) if isinstance(call.func, ast.Attribute) else ""
            whole = isinstance(first, ast.Name) and _SQL_NAME.search(first.id)
            if self._is_sql(first, env) or (whole and _DATABASE.search(on.lower())):
                self.add("argument-in-sql", rel, line, f"{self.who} {SQL_WHY}.")
        else:
            self._hand_on(call, env, scope, depth)

    def _to_shell(
        self,
        call: ast.Call,
        origin: str,
        tail: str,
        first: ast.AST | None,
        env: _Env,
        scope: Scope,
    ) -> bool:
        if _SHELL.search(origin) or (tail == "exec_command" and not origin):
            return self.carries(first, env, scope)
        if _PROCESS.search(origin):
            on = kw(call, "shell")
            if on is not None and not (isinstance(on, ast.Constant) and not on.value):
                return self.carries(first, env, scope)
            found = self.repo.settle(first, scope) if first is not None else None
            words = getattr(found.value, "elts", []) if found else []
        elif origin.endswith("create_subprocess_exec"):
            words = call.args
        else:
            return False
        said = [w.value if isinstance(w, ast.Constant) else None for w in words]
        shell = bool(said) and str(said[0]).split("/")[-1] in _SHELLS
        at = next((i for i, w in enumerate(said) if w in _SHELL_FLAGS), None) if shell else None
        return at is not None and any(self.carries(w, env, scope) for w in words[at + 1 :])

    def _hand_on(self, call: ast.Call, env: _Env, scope: Scope, depth: int) -> None:
        given = [*call.args, *[k.value for k in call.keywords]]
        if not any(self.carries(a, env, scope) for a in given):
            return
        found = self.repo.settle(call.func, scope)
        if found.kind != "def":
            return
        fn = found.value
        names = [a.arg for a in [*fn.args.posonlyargs, *fn.args.args]]
        if names[:1] in (["self"], ["cls"]) and isinstance(call.func, ast.Attribute):
            names = names[1:]
        hot = {
            names[i]
            for i, a in enumerate(call.args)
            if i < len(names) and self.carries(a, env, scope)
        }
        hot |= {k.arg for k in call.keywords if k.arg and self.carries(k.value, env, scope)}
        # A number or a fixed choice in the helper's own signature is still what it says.
        hot &= self.arguments(found.scope, fn) | (hot & _GIVEN_NAMES)
        who = self.who
        self.who = fn.name if self.loop else who  # the helper is the tool in a hand-made loop
        self.function(found.scope.module.scopes[fn], fn, hot, depth + 1)
        self.who = who


# A tool that hides every error.

_BROAD = {"Exception", "BaseException"}


def _says_nothing(value: ast.AST | None) -> bool:
    """A value that tells the model nothing went wrong: None, "", 0, False or an empty list."""
    if value is None:
        return True
    if isinstance(value, ast.Constant):
        return not value.value
    if isinstance(value, (ast.List, ast.Tuple, ast.Set)):
        return not value.elts
    return isinstance(value, ast.Dict) and not value.keys


def _broad(handler: ast.ExceptHandler) -> bool:
    kinds = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
    return any(k is None or _dotted(k) in _BROAD for k in kinds)


def _silent(handler: ast.ExceptHandler) -> bool:
    """A handler that does nothing but give back an empty answer: no raise, no log, no word."""
    for s in handler.body:
        if isinstance(s, ast.Pass):
            continue
        if isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant):
            continue
        if isinstance(s, ast.Return) and _says_nothing(s.value):
            continue
        if isinstance(s, ast.Assign) and _says_nothing(s.value):
            continue
        return False
    return True


def _hidden(fn: ast.AST) -> ast.ExceptHandler | None:
    """The handler that swallows whatever goes wrong in the tool's own work: the `try` its answer
    comes from. A `try` around a side step, whose answer is not used, is left alone."""
    if isinstance(fn, ast.Lambda):
        return None
    body = [s for s in fn.body if not isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef))]
    while len(body) == 1 and isinstance(body[0], (ast.With, ast.AsyncWith)):
        body = body[0].body
    for i, s in enumerate(body):
        if not isinstance(s, ast.Try):
            continue
        rest = body[i + 1 :]
        inside = [n for part in s.body for n in ast.walk(part)]
        answers = any(isinstance(n, ast.Return) and n.value is not None for n in inside)
        made = {n.id for n in inside if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
        for later in [*s.orelse, *rest]:
            for n in ast.walk(later):
                if isinstance(n, ast.Return) and n.value is not None:
                    used = {m.id for m in ast.walk(n.value) if isinstance(m, ast.Name)}
                    answers = answers or bool(used & made)
        if not answers and rest:
            continue
        for h in s.handlers:
            if _broad(h) and _silent(h):
                return h
    return None


# An agent loop with no step limit.

_PERSON = re.compile(
    r"^(input|receive\w*|recv|readline|prompt|ask\w*|listen\w*|user_input|get_user_\w+"
    r"|get_input|get_message|next_message|wait_for_\w+|poll|anext|next)$"
)
_LIMIT = re.compile(r"limit|budget|max_|_max|deadline|timeout|remaining|quota", re.IGNORECASE)
_ORDER = (ast.Lt, ast.LtE, ast.Gt, ast.GtE)
_LOOPS = (ast.While, ast.For, ast.AsyncFor)


def _within(body: list, stop: tuple) -> list[ast.AST]:
    """Every node of a block, but for what is inside a node of a kind in `stop`."""
    out, todo = [], list(body)
    while todo:
        n = todo.pop()
        out.append(n)
        if not isinstance(n, stop):
            todo += list(ast.iter_child_nodes(n))
    return out


_DEFS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)


def _history(repo: Repo, call: ast.Call, scope: Scope, hops: int = 0) -> list:
    """The names that hold the conversation a call sends to a model with tools, or [] when the
    call is no such thing. A helper of this repo that makes the call counts as one."""
    dotted = _dotted(call)
    sdk = steps._OPENAI_CALL.search(dotted) or steps._ANTHROPIC_CALL.search(dotted)
    if sdk and kw(call, "tools") is not None:
        sent = kw(call, "messages", "input")
        return [n.id for n in ast.walk(sent) if isinstance(n, ast.Name)] if sent else []
    if isinstance(call.func, ast.Attribute) and call.func.attr in ("invoke", "ainvoke"):
        found = repo.settle(call.func.value, scope)
        made = found.value if isinstance(found.value, ast.Call) else None
        if made is not None and _dotted(made.func).split(".")[-1] == "bind_tools" and call.args:
            return [n.id for n in ast.walk(call.args[0]) if isinstance(n, ast.Name)]
        return []
    if hops or sdk:
        return []
    found = repo.settle(call.func, scope)
    if found.kind != "def":
        return []
    inner = found.scope.module.scopes[found.value]
    for n in _within(found.value.body, (*_DEFS, *_LOOPS)):
        if isinstance(n, ast.Call) and _history(repo, n, inner, 1):
            return [a.id for a in call.args if isinstance(a, ast.Name)] + [
                k.value.id for k in call.keywords if isinstance(k.value, ast.Name)
            ]
    return []


def _grows(name: str, body: list[ast.AST]) -> bool:
    """Whether a loop adds to a list and never starts it afresh: one task that goes on, not a new
    one each time round."""
    grows = False
    for n in body:
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute):
            if n.func.attr in ("append", "extend") and _dotted(n.func.value) == name:
                grows = True
        elif isinstance(n, ast.AugAssign) and _dotted(n.target) == name:
            grows = True
        elif isinstance(n, ast.Assign) and any(_dotted(t) == name for t in n.targets):
            if name not in {m.id for m in ast.walk(n.value) if isinstance(m, ast.Name)}:
                return False
            grows = True
    return grows


def _ends(test: ast.If, loop: ast.While) -> bool:
    """Whether a count's `if` ends the loop: it leaves, or sets what the loop's test reads."""
    reads = {n.id for n in ast.walk(loop.test) if isinstance(n, ast.Name)}
    for n in _within([*test.body, *test.orelse], _DEFS):
        if isinstance(n, (ast.Break, ast.Return, ast.Raise)):
            return True
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store) and n.id in reads:
            return True
    return False


def _limited(loop: ast.While, body: list[ast.AST], asked: list[ast.Call]) -> bool:
    """Whether anything in a `while` could be its limit: a count or a clock that ends it, a test
    this scan cannot read, or a name that speaks of a limit. The model call's own arguments, such
    as `max_tokens=MAX_TOKENS`, limit one answer and not the loop."""
    own = {id(n) for call in asked for n in ast.walk(call)}
    for n in ast.walk(loop.test):
        if isinstance(n, ast.Call) or (isinstance(n, ast.Compare) and _orders(n)):
            return True
    for n in [*body, *ast.walk(loop.test)]:
        if id(n) in own:
            continue
        if isinstance(n, (ast.If, ast.Assert)):
            counts = any(isinstance(t, ast.Compare) and _orders(t) for t in ast.walk(n.test))
            if counts and (isinstance(n, ast.Assert) or _ends(n, loop)):
                return True
        if isinstance(n, (ast.Name, ast.Attribute)):
            if _LIMIT.search(n.id if isinstance(n, ast.Name) else n.attr):
                return True
        elif isinstance(n, ast.Call) and _PERSON.search(_dotted(n).split(".")[-1]):
            return True  # a chat: a person speaks each time round
    return False


def _orders(test: ast.Compare) -> bool:
    return any(isinstance(op, _ORDER) for op in test.ops)


# A model or HTTP call with no timeout. Each was checked on the library itself: these wait for
# ever unless told not to. The OpenAI and Anthropic clients stop at 600 seconds, httpx at 5 and
# aiohttp at 300, so a plain call to one of those is never flagged.

_REQUESTS = re.compile(r"^requests\.(api\.)?(get|post|put|patch|delete|head|options|request)$")
_VERBS = {"get", "post", "put", "patch", "delete", "head", "options", "request"}
_SESSION = re.compile(r"^requests\.(sessions\.)?[sS]ession$")
_FOREVER = {
    "langchain_openai.ChatOpenAI": ("timeout", "request_timeout", "http_client"),
    "langchain_openai.AzureChatOpenAI": ("timeout", "request_timeout", "http_client"),
    "langchain_anthropic.ChatAnthropic": ("timeout", "default_request_timeout"),
    "google.genai.Client": ("http_options",),
    "ollama.Client": ("timeout",),
    "ollama.AsyncClient": ("timeout",),
    "ollama.chat": (),
    "ollama.generate": (),
}
_HAS_ONE = re.compile(
    r"^(openai\.(Async)?(Azure)?OpenAI|anthropic\.(Async)?Anthropic"
    r"|httpx\.((Async)?Client|get|post|put|patch|delete|head|options|request|stream))$"
)


def _is_none(node: ast.AST | None) -> bool:
    return isinstance(node, ast.Constant) and node.value is None


def _untimed(repo: Repo, call: ast.Call, scope: Scope) -> str:
    """What waits for ever here, or ""."""
    if splat(call) is not None:
        return ""
    origin = repo.origin(call.func, scope)
    given = kw(call, "timeout")
    unset = given is None or _is_none(given)
    if _REQUESTS.search(origin):
        return origin.replace("api.", "") if unset else ""
    if origin == "urllib.request.urlopen":
        return "urlopen" if unset and len(call.args) < 3 else ""
    if origin in _FOREVER:
        names = _FOREVER[origin]
        value = kw(call, *names) if names else None
        return origin.split(".", 1)[-1] if value is None or _is_none(value) else ""
    if _HAS_ONE.search(origin):
        return f"{origin} with timeout=None" if _is_none(given) else ""
    if isinstance(call.func, ast.Attribute) and call.func.attr in _VERBS and unset:
        found = repo.settle(call.func.value, scope)
        if found.kind == "with":
            found = Settled("value", found.value, found.scope)
        if found.kind == "value" and isinstance(found.value, ast.Call):
            made = repo.origin(found.value.func, found.scope)
            # A session with an adapter of its own may set the timeout there.
            if _SESSION.search(made) and ".mount(" not in found.scope.module.text:
                return f"a requests session's {call.func.attr}"
    return ""


# User text in the system prompt.

_USER = re.compile(
    r"^(user_?(input|message|msg|query|question|text|prompt|request)"
    r"|customer_?(message|question|input|text)|question|query)$",
    re.IGNORECASE,
)
_SLOT = re.compile(r"(?<!\{)\{([A-Za-z_]\w*)\}(?!\})")


def _user_text(repo: Repo, e: ast.AST | None, scope: Scope, hops: int = 0) -> str:
    """The name of the user's words inside a prompt, or "". Only a name that says so, or one set
    from `input()`, counts: any other name may be the app's own text."""
    if e is None or hops > 6:
        return ""

    def first(parts: list) -> str:
        return next((n for n in (_user_text(repo, p, scope, hops + 1) for p in parts) if n), "")

    if isinstance(e, ast.JoinedStr):
        return first([v.value for v in e.values if isinstance(v, ast.FormattedValue)])
    if isinstance(e, ast.BinOp):
        return first([e.left, e.right])
    if isinstance(e, (ast.Tuple, ast.List)):
        return first(e.elts)
    if isinstance(e, ast.Dict):
        return first([v for v in e.values if v is not None])
    if isinstance(e, ast.IfExp):
        return first([e.body, e.orelse])
    if isinstance(e, ast.Call):
        tail = getattr(e.func, "attr", "") or getattr(e.func, "id", "")
        if tail == "input" and isinstance(e.func, ast.Name):
            return "input()"
        if tail in ("format", "replace", "join", "strip", "dedent", "str"):
            on = [e.func.value] if isinstance(e.func, ast.Attribute) else []
            return first([*on, *e.args, *[k.value for k in e.keywords]])
        return ""
    name = ""
    if isinstance(e, ast.Name):
        name = e.id
    elif isinstance(e, ast.Attribute):
        name = e.attr
    elif isinstance(e, ast.Subscript) and isinstance(e.slice, ast.Constant):
        name = str(e.slice.value)
        return name if _USER.search(name) or name == "input" else ""
    if not name:
        return ""
    found = repo.settle(e, scope)
    if found.kind == "value" and not isinstance(found.value, (ast.Name, ast.Attribute)):
        if isinstance(found.value, ast.Constant):
            return ""  # QUESTION = "...": the app's own words
        inner = _user_text(repo, found.value, found.scope, hops + 1)
        if inner:
            return name if inner == "input()" else inner
    if found.kind in ("def", "class", "module"):
        return ""
    return name if _USER.search(name) else ""


def _system_texts(module: Module, repo: Repo):
    """Each expression this file gives a model as a system prompt, with its scope, and whether
    it is a template whose {slots} are filled later."""
    for node, scope in _nodes(module):
        if isinstance(node, ast.Dict):
            keys = pairs(node)
            role = keys.get("role")
            if isinstance(role, ast.Constant) and role.value in ("system", "developer"):
                yield keys.get("content"), scope, False
        elif isinstance(node, ast.Call):
            tail = _dotted(node).split(".")[-1] or getattr(node.func, "attr", "")
            dotted = _dotted(node)
            if tail == "SystemMessage":
                yield arg(node, 0, "content"), scope, False
            elif tail == "from_messages" or tail == "ChatPromptTemplate":
                rows = node.args[0] if node.args else kw(node, "messages")
                for row in getattr(rows, "elts", []):
                    parts = getattr(row, "elts", [])
                    if len(parts) == 2 and _said(parts[0]) == "system":
                        yield parts[1], scope, True
                    elif isinstance(row, ast.Call) and "SystemMessagePrompt" in _dotted(row):
                        yield arg(row, 0, "template"), scope, True
            elif steps._ANTHROPIC_CALL.search(dotted):
                yield kw(node, "system"), scope, False
            elif steps._OPENAI_CALL.search(dotted):
                yield kw(node, "instructions"), scope, False
            elif tail in ("Agent", "RealtimeAgent", "create_agent", "create_react_agent"):
                for key in ("system_prompt", "instructions", "prompt"):
                    yield kw(node, key), scope, False


def _said(node: ast.AST) -> str:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else ""


def _nodes(module: Module):
    """Every node of a file with the scope it is in."""
    todo = [(s, module.top) for s in reversed(module.tree.body)]
    while todo:
        node, scope = todo.pop()
        yield node, scope
        inner = module.scopes.get(node, scope)
        todo += [(c, inner) for c in ast.iter_child_nodes(node)]


# A secret in agent code or a prompt.

_SECRETS = (
    ("a private key", re.compile(r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----(?:\\n|\s)*[\w+/=]{40}")),
    ("an sk- API key", re.compile(r"\bsk-[\w-]{20,}")),
    ("a Stripe live key", re.compile(r"\b[sr]k_live_\w{20,}")),
    ("a GitHub token", re.compile(r"\b(?:gh[oprsu]_\w{30,}|github_pat_\w{30,})")),
    ("a GitLab token", re.compile(r"\bglpat-[\w-]{20,}")),
    ("a Slack token", re.compile(r"\b(?:xox[abeprs]|xapp)-[\w-]{12,}")),
    ("an AWS key", re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")),
    ("a Google API key", re.compile(r"\bAIza[\w-]{35}")),
    ("a Hugging Face token", re.compile(r"\bhf_[A-Za-z0-9]{30,}")),
    ("a Groq key", re.compile(r"\bgsk_[A-Za-z0-9]{40,}")),
    ("a SendGrid key", re.compile(r"\bSG\.[\w-]{20,}\.[\w-]{20,}")),
)
_KEY_ARG = re.compile(
    r"\b(?:api_?key|auth_token|secret_key)\s*[:=]\s*([\"'])([\w\-./+=]{20,})\1", re.IGNORECASE
)
_MADE_UP = re.compile(
    r"your|example|placeholder|x{4}|\*{3}|\.{3}|dummy|fake|sample|redacted|change.?me|not-a-"
    r"|1234567|abcdef|test-?key|insert|replace|todo",
    re.IGNORECASE,
)
_PROMPT_FILE = (".md", ".txt", ".prompt", ".j2", ".jinja", ".jinja2", ".yaml", ".yml", ".json")


def _real(value: str) -> bool:
    """Whether a match looks like a key and not a stand-in for one: letters and digits mixed, few
    repeats, and none of the words a stand-in uses."""
    body = value.split("-", 1)[-1] if value.startswith("sk-") else value
    varied = len(set(body)) >= 10 and sum(ch.isdigit() for ch in body) >= 2
    return varied and any(ch.isalpha() for ch in body) and not _MADE_UP.search(value)


def _secrets(text: str) -> list[tuple[int, str]]:
    """Each line that holds a secret, and its kind. The value goes no further than here."""
    out = []
    for kind, pattern in _SECRETS:
        for m in pattern.finditer(text):
            if kind == "a private key" or _real(m.group()):
                out.append((text.count("\n", 0, m.start()) + 1, kind))
    lines = {line for line, _ in out}
    for m in _KEY_ARG.finditer(text):
        line = text.count("\n", 0, m.start()) + 1
        if line not in lines and _real(m.group(2)):
            out.append((line, "an API key"))
    return out


# TypeScript and JavaScript, where the text is plain enough to read.

_JS_USER = re.compile(
    r"\$\{\s*(?:[\w$]+\??\.)*(user(?:Input|Message|Query|Question|Text|Prompt|Request)|question"
    r"|query|customerMessage)\s*(?:\.trim\(\)\s*)?\}"
)
_JS_EMPTY_CATCH = re.compile(
    r"\bcatch\s*(?:\(\s*[\w$]+\s*(?::\s*\w+\s*)?\)\s*)?\{\s*"
    r"(?:return\s*(?:null|undefined|false|''|\"\"|``|\[\s*\]|\{\s*\})?\s*;?\s*)?\}"
)
_JS_SQL_CALL = re.compile(
    r"\.\s*(query|execute|exec|raw|unsafe|prepare|all|run|\$queryRawUnsafe|\$executeRawUnsafe)"
    r"\s*(?:<[^()]*>)?\s*\("
)
_JS_CHECK = r"(?:includes|has|test|match|indexOf|isValid\w*|validate\w*|assert\w*|check\w*)"


class _JsTool:
    """One tool's `execute`: its argument names, and where they go."""

    def __init__(self, script, span: tuple[int, int], schema: str):
        self.script = script
        a, b = script.trim(*span)
        self.a, self.b = a, b
        self.names = self._arguments(a, b, schema)

    def _arguments(self, a: int, b: int, schema: str) -> list[str]:
        """The names the model fills in, less a number or a choice from a fixed list."""
        s = self.script
        m = re.match(r"(?:async\s*)?(?:function\b)?\s*[\w$]*\s*(\()?", s.mask[a:b])
        if m is None or not m.group(1):
            return []
        paren = a + m.end() - 1
        parts = s.args(paren)
        self.a = s.pairs.get(paren, paren)
        if not parts:
            return []
        x, y = s.trim(*parts[0])
        names = [re.match(r"[\w$]*", s.mask[x:y]).group()]
        if s.mask[x] == "{":
            keys, _ = s.props(x)
            names = [
                s.name(*v) or re.split(r"[=:\s]", s.mask[slice(*v)].strip())[0] or k
                for k, v in keys.items()
            ]
        plain = r"\s*:\s*z\s*\.\s*(?:number|enum|boolean|literal|coerce\s*\.\s*number|nativeEnum)\b"
        body = s.mask[self.a : b]
        return [
            n
            for n in names
            if n
            and not re.search(rf"\b{re.escape(n)}{plain}", schema)
            and not re.search(rf"\b{_JS_CHECK}\(\s*{re.escape(n)}\b", body)
        ]

    def holds(self, a: int, b: int, hops: int = 0) -> bool:
        """Whether a span holds an argument as it was given: in a template, joined with `+`, or
        alone. Inside another call it may have been cleaned, so that does not count."""
        s = self.script
        for m in re.finditer(r"(?<![\w$.])([A-Za-z_$][\w$]*)", s.mask[a:b]):
            at = a + m.start()
            opened = [p for p in s.inside(at) if p >= a]
            if any(s.mask[p] != "{" or s.mask[p - 1] != "$" for p in opened):
                continue
            if m.group(1) in self.names:
                return True
            if hops < 2 and not opened and m.group(1) == s.mask[a:b].strip():
                spans = [d for d in s.declared(m.group(1), at) if self.a < d[0] < self.b]
                if any(self.holds(*d, hops + 1) for d in spans):
                    return True
        return False


def _js_flags(script, tools: list, add) -> None:
    mask, rel = script.mask, script.rel
    commands = {
        n: real
        for n, (module, real) in script.imports.items()
        if module.replace("node:", "") == "child_process"
    }
    for m in re.finditer(r"\bconst\s+([\w$]+)\s*=\s*(?:util\.)?promisify\(\s*(\w+)\s*\)", mask):
        if m.group(2) in commands:
            commands[m.group(1)] = commands[m.group(2)]
    for tool in tools:
        where, span = tool.code
        if span is None or where is not script:
            continue
        around = next(iter(script.around(span[0])), (span[0], span[1]))
        t = _JsTool(script, span, mask[around[0] : around[1]])
        for m in re.finditer(r"(?<![\w$])([\w$.]+)\s*\(", mask[t.a : t.b]):
            at, paren = t.a + m.start(), t.a + m.end() - 1
            callee, args = m.group(1), script.args(paren)
            if not args or not t.holds(*args[0]):
                continue
            real = commands.get(callee) or commands.get(callee.split(".")[0], "")
            real = callee.split(".")[-1] if real == "*" else real
            shell = real in ("exec", "execSync") or (
                real in ("spawn", "spawnSync")
                and re.search(r"\bshell\s*:\s*true\b", mask[paren : script.pairs[paren]])
            )
            line = script.line(at)
            if shell:
                add("argument-in-shell", rel, line, f"{tool.name} {SHELL_WHY}.")
            elif callee in ("eval", "Function"):
                said = EVAL_WHY.replace("Python", "JavaScript")
                add("argument-in-eval", rel, line, f"{tool.name} {said}.")
        for m in _JS_SQL_CALL.finditer(mask, t.a, t.b):
            args = script.args(m.end() - 1)
            a, b = script.trim(*args[0]) if args else (0, 0)
            if mask[a : a + 1] == "`" and _SQL.search(script.text[a:b]) and t.holds(a, b):
                add("argument-in-sql", rel, script.line(m.start()), f"{tool.name} {SQL_WHY}.")
        m = _JS_EMPTY_CATCH.search(mask, t.a, t.b)
        if m and len([1 for a, b in script.around(m.start()) if a >= t.a]) <= 1:
            said = f"{tool.name} catches every error and gives back nothing that says so."
            add("hides-errors", rel, script.line(m.start()), said)
    for m in re.finditer(r"\b(system|instructions)\s*:\s*`", mask):
        end = mask.find("`", m.end())
        user = _JS_USER.search(mask, m.end(), end) if end > 0 else None
        if user:
            add("user-text-in-system-prompt", rel, script.line(user.start()), _user(user.group(1)))
    for m in re.finditer(r"\brole\s*:\s*(['\"])\s*\1\s*(?:as const\s*)?,\s*content\s*:\s*`", mask):
        role = script.string(m.start(1))
        end = mask.find("`", m.end())
        user = _JS_USER.search(mask, m.end(), end) if end > 0 else None
        if role in ("system", "developer") and user:
            add("user-text-in-system-prompt", rel, script.line(user.start()), _user(user.group(1)))
    if "timeout" not in mask:
        for name, (module, _) in script.imports.items():
            verbs = "|".join(sorted(_VERBS))
            for m in re.finditer(
                rf"(?<![\w$.]){re.escape(name)}\.({verbs})\s*(?:<[^()]*>)?\(", mask
            ):
                if module == "axios":
                    said = _forever(f"axios.{m.group(1)}")
                    add("no-timeout", rel, script.line(m.start()), said)


# The whole read.


def _user(name: str) -> str:
    return f"The user's own words ({name}) are put into the system prompt."


def _forever(what: str) -> str:
    return f"{what} has no timeout, so it waits for ever on a server that never answers."


def _near(found: steps.Found) -> tuple[list[str], list[str]]:
    """The files that are agent code: those that hold an agent, a tool or a model call; and,
    with them, the files of this repo they import."""
    repo = found.repo
    own = {a.file for a in found.agents} | {c.file for c in found.plain_calls}
    own |= {t.file for a in found.agents for t in a.tools} | {t.file for t in found.unlisted}
    own |= {u.file for u in found.unread if u not in repo.failed}
    near = set(own)
    for rel in own:
        if rel.endswith(".py"):
            module = repo.module(rel)
            for scope in [module.top, *module.scopes.values()] if module else []:
                for bind in [b for binds in scope.names.values() for b in binds]:
                    if bind.kind == "import":
                        name, _, level = bind.value
                        near.add(repo.local(name, level, rel) or rel)
        else:
            script = repo.script(rel)
            for name, _ in script.imports.values() if script else []:
                near.add(repo.js_local(name, rel) or rel)
    return sorted(own), sorted(near)


def _timed(module: Module) -> set[int]:
    """The calls inside something that already sets a time limit: `asyncio.wait_for(...)`, a
    `with timeout(...)`, or a function whose decorator names one."""
    out: set[int] = set()
    for node in ast.walk(module.tree):
        inside: list = []
        if isinstance(node, ast.Call) and _dotted(node).split(".")[-1] == "wait_for":
            inside = [node]
        elif isinstance(node, (ast.With, ast.AsyncWith)):
            if any(_LIMITS_TIME.search(_dotted(i.context_expr)) for i in node.items):
                inside = node.body
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and any(
            "timeout" in ast.dump(d).lower() for d in node.decorator_list
        ):
            inside = node.body
        out |= {id(n) for part in inside for n in ast.walk(part)}
    return out


_LIMITS_TIME = re.compile(r"timeout|fail_after|move_on_after", re.IGNORECASE)


def _python_flags(repo: Repo, module: Module, add) -> None:
    rel = module.rel
    timed = _timed(module)
    for call, scope, _ in module.calls:
        what = "" if id(call) in timed else _untimed(repo, call, scope)
        if what:
            add("no-timeout", rel, call.lineno, _forever(what))
        said = _limit_off(repo, call, scope)
        if said:
            add("no-step-limit", rel, call.lineno, said)
    for e, scope, template in _system_texts(module, repo):
        if e is None:
            continue
        text = repo.string(e, scope)
        slots = _SLOT.findall(text) if template and text else []
        name = next((n for n in slots if _USER.search(n) or n == "input"), "")
        name = name or _user_text(repo, e, scope)
        if name:
            add("user-text-in-system-prompt", rel, e.lineno, _user(name))
    for node, scope in _nodes(module):
        if isinstance(node, ast.While) and id(node) not in timed:
            body = _within(node.body, (*_DEFS, *_LOOPS))
            sent = {n: _history(repo, n, scope) for n in body if isinstance(n, ast.Call)}
            asked = [call for call, names in sent.items() if names]
            names = {n for call in asked for n in sent[call]}
            whole = _within(node.body, _DEFS)
            if any(_grows(n, whole) for n in names) and not _limited(node, body, asked):
                said = "This loop calls the model until it stops asking for tools, with no limit."
                add("no-step-limit", rel, node.lineno, said)


def _limit_off(repo: Repo, call: ast.Call, scope: Scope) -> str:
    """A library's own limit, turned off by hand."""
    for name, libraries, other in (
        ("max_turns", ("agents.",), ()),
        ("max_iterations", ("langchain",), ("max_execution_time",)),
        (
            "request_limit",
            ("pydantic_ai.",),
            ("tool_calls_limit", "total_tokens_limit", "output_tokens_limit"),
        ),
    ):
        off = _is_none(kw(call, name)) and not any(kw(call, o) is not None for o in other)
        if off and repo.origin(call.func, scope).startswith(libraries):
            return f"{name}=None turns the library's own step limit off."
    return ""


def find(found: steps.Found) -> list[Flag]:
    """Every flag in the code of the agents `steps.find` found, red first."""
    repo, flags = found.repo, {}

    def add(rule: str, file: str, line: int, says: str) -> None:
        flags.setdefault((rule, file, line), Flag(rule, file, line, says))

    tools: dict = {}
    for tool in [*[t for a in found.agents for t in a.tools], *found.unlisted]:
        tools.setdefault((tool.file, tool.line, tool.name), tool)
    flow = _Flow(repo, add)
    scripts: dict[str, list] = {}
    for tool in tools.values():
        if tool.described is False:
            add("no-description", tool.file, tool.line, _undescribed(tool))
        if tool.code is None:
            continue
        scope, node = tool.code
        if not isinstance(scope, Scope):
            scripts.setdefault(scope.rel, []).append(tool)
            continue
        flow.tool(tool.name, scope, node)
        handler = _hidden(node)
        if handler is not None:
            said = f"{tool.name} catches every error and gives back nothing that says so."
            add("hides-errors", scope.module.rel, handler.lineno, said)
    own, near = _near(found)
    by_hand = {a.file for a in found.agents if a.library in (steps.OPENAI, steps.ANTHROPIC)}
    by_hand |= {a.file for a in found.agents if a.library == steps.LANGCHAIN}
    for rel in own:
        if rel.endswith(".py"):
            module = repo.module(rel)
            if module is None:
                continue
            _python_flags(repo, module, add)
            if rel in by_hand:
                for fn, outer in module.functions:
                    flow.by_hand(fn.name, outer.module.scopes[fn], fn.body)
                flow.by_hand(steps.file_name(rel), module.top, module.tree.body)
        else:
            script = repo.script(rel)
            if script is not None and not script.broken:
                _js_flags(script, scripts.get(rel, []), add)
    prompts = [
        rel
        for rel in repo.paths
        if found.agents
        and rel.lower().endswith(_PROMPT_FILE)
        and "prompt" in rel.lower()
        and not steps.is_test(rel)
    ]
    for rel in dict.fromkeys([*near, *prompts]):
        for line, kind in _secrets(repo.text(rel) or ""):
            place = "a prompt file" if rel in prompts else "agent code"
            said = (
                f"{kind[0].upper()}{kind[1:]} is written in {place}. Its value is not shown here."
            )
            add("secret-in-code", rel, line, said)
    order = {RED: 0, ORANGE: 1}
    return sorted(flags.values(), key=lambda f: (order[f.severity], f.file, f.line, f.rule))


def _undescribed(tool: steps.Tool) -> str:
    if tool.code is not None and tool.library in (steps.LANGCHAIN, steps.CREWAI):
        return f"{tool.name} has no description, and {tool.library} raises an error without one."
    return f"{tool.name} has no description, so the model has only its name and arguments to go on."


def _place(u: Unread) -> dict:
    return {"file": u.file, "line": u.line, "why": u.why}


def report(found: steps.Found, flags: list[Flag]) -> dict:
    """The scan as plain data: what `--json` prints and what the screen draws."""

    def tool(t: steps.Tool) -> dict:
        return {"name": t.name, "file": t.file, "line": t.line}

    counts = found.counts
    return {
        "tool": "evals-plus-plus",
        "version": VERSION,
        "read": {k: counts[k] for k in ("python", "javascript")},
        "left_out": {
            "test_files": counts["tests"],
            "notebooks": counts["notebooks"],
            "over_1_mb": counts["big"],
            "stopped_at": MAX_FILES if counts["capped"] else None,
            "agent_files_past_the_limit": counts["unparsed"],
        },
        "agents": [
            {
                "name": a.name,
                "library": a.library,
                "file": a.file,
                "line": a.line,
                "tool_count": len(a.tools),
                "at_least": bool(a.unread),
                "tools": [tool(t) for t in a.tools],
                "cannot_read": [_place(u) for u in a.unread],
                "hands_off_to": a.handoffs,
            }
            for a in found.agents
        ],
        "tools_no_agent_lists": [tool(t) for t in found.unlisted],
        "model_calls_with_no_tools": [{"file": c.file, "line": c.line} for c in found.plain_calls],
        "cannot_read": [_place(u) for u in found.unread],
        "libraries_not_read": [
            {"name": o.why, "file": o.file, "line": o.line} for o in found.others
        ],
        "flags": [
            {
                "rule": f.rule,
                "severity": f.severity,
                "file": f.file,
                "line": f.line,
                "says": f.says,
                "fix": f.fix,
            }
            for f in flags
        ],
        "sent": [],
    }


def scan(as_json: bool = False, no_color: bool = False, strict: bool = False) -> int:
    """`evals++ scan`: the agents here, their tools and the flags. Exit 0, or with `--strict` 1
    when a flag is red."""
    from evals_plus_plus.engine import say

    found = steps.find(Path.cwd())
    flags = find(found)
    data = report(found, flags)
    if as_json:
        say(json.dumps(data, indent=2))
    else:
        say(screens.scan(Look.for_stream(sys.stdout, False, no_color), data))
    return 1 if strict and any(f.severity == RED for f in flags) else 0
