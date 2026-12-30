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
from bisect import bisect_right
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
    operands,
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
# Methods that take SQL and little else, and ones a search or a table library has too.
_SQL_ONLY = {
    *("execute", "executemany", "executescript", "execute_sql", "read_sql", "read_sql_query"),
    *("fetchrow", "fetchval", "fetch_all", "fetch_one"),
}
_SQL_METHODS = {*_SQL_ONLY, "fetch", "query", "raw", "sql"}
_COLUMN = r"[\w.\"`*]+(?:\([^()]{0,80}\))?(?:\s+as\s+\w+)?"
_TABLE = r"[\w.\"`\[\]]*"
# Text that can only be SQL, for a call that may take plain words as well.
_SURE_SQL = re.compile(
    # The names may be a part the code fills in: a gap in an f-string, ${...} in a template.
    rf"(?i:\bselect\s+(?:distinct\s+)?(?:{_COLUMN}(?:\s*,\s*{_COLUMN}){{0,40}}\s+"
    r"|\$\{[^{}]{0,200}\}\s+|\s)from\b"
    rf"|\binsert\s+into\s+{_TABLE}\s*(?:\(|values\b|select\b)"
    rf"|\bupdate\s+{_TABLE}\s+set\s+{_TABLE}\s*="
    rf"|\bdelete\s+from\s+{_TABLE}\s*where\b"
    rf"|\bwhere\s+{_TABLE}\s*(?:[=<>]|!=|like\s|in\s*\(|is\s+(?:not\s+)?null\b|between\s)"
    r"|\bpragma\s+\w+)"
    r"|\b(?:DELETE\s+FROM|INSERT\s+INTO|ORDER\s+BY|GROUP\s+BY"
    r"|(?:DROP|CREATE|ALTER|TRUNCATE)\s+(?:TABLE|VIEW|INDEX|DATABASE|SCHEMA))\b"
)
# Text that is SQL when it goes to a database's `execute`.
_LIKELY_SQL = re.compile(
    r"\binsert\s+into\b|\bdelete\s+from\b|\bwhere\b|\border\s+by\b|\bpragma\b"
    r"|\b(?:drop|create|alter|truncate)\s+(?:table|view|index|database|schema)\b",
    re.IGNORECASE,
)
_PAIRS = (("SELECT", "FROM"), ("UPDATE", "SET"))
_DATABASE = re.compile(
    r"cur(sor)?$|conn(ection)?$|(?<!vector)(?<!vector_)(?<!graph)(?<!graph_)db$|database$|session$"
    r"|(?<!query)(?<!query_)(?<!search)(?<!search_)(?<!chat)(?<!chat_)engine$|pool$"
)
_DB_LIBRARY = re.compile(
    r"^(sqlite3|aiosqlite|psycopg2?|asyncpg|duckdb|pymysql|aiomysql|mysql|MySQLdb|pyodbc|sqlalchemy"
    r"|snowflake|clickhouse_\w+|databricks|oracledb|cx_Oracle|google\.cloud\.bigquery)\b"
)


def _follows(text: str, first: str, then: str, flags: int = 0) -> bool:
    """Whether one word comes before another, wherever they are."""
    m = re.search(rf"\b{first}\b", text, flags)
    return bool(m and re.compile(rf"\b{then}\b", flags).search(text, m.end()))


def _sure_sql(text: str) -> bool:
    return any(_follows(text, *p) for p in _PAIRS) or bool(_SURE_SQL.search(text))


def _likely_sql(text: str) -> bool:
    return any(_follows(text, *p, re.IGNORECASE) for p in _PAIRS) or bool(_LIKELY_SQL.search(text))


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
# Types whose value cannot be free text, and the ones that hold others.
_PLAIN_TYPES = {
    *("int", "float", "bool", "complex", "None", "date", "datetime", "time", "timedelta", "UUID"),
    *("UUID1", "UUID3", "UUID4", "UUID5", "Decimal", "Fraction", "PositiveInt", "NegativeInt"),
    *("NonNegativeInt", "PositiveFloat", "NonNegativeFloat", "StrictInt", "StrictFloat"),
    *("StrictBool", "conint", "confloat", "condecimal", "IPv4Address", "IPv6Address"),
}
_HOLDERS = {
    *("Optional", "Union", "list", "List", "tuple", "Tuple", "Sequence", "Iterable", "set", "Set"),
    *("frozenset", "FrozenSet", "dict", "Dict", "Mapping", "Final", "Required", "NotRequired"),
}
# A call that raises on any text but a number, a date, an address or an id.
_PARSES = {
    *("int", "float", "complex", "UUID", "Decimal", "Fraction", "fromisoformat", "strptime"),
    *("ip_address", "ip_network", "IPv4Address", "IPv6Address"),
}
# What a library hands a tool itself: the model never writes it.
_GIVEN_TYPES = re.compile(
    r"RunContext|ToolContext|ToolRuntime|Injected|RunnableConfig|CallbackManager|InMemoryStore"
)
_GIVEN_NAMES = {"self", "cls", "ctx", "context", "config", "run_manager", "callbacks", "runtime"}


class _Env:
    """What is known at one point of a function: the names that hold text the model wrote, the
    ones that hold SQL, for sure or likely, the dicts whose keys the code wrote itself, and the
    names whose class is known."""

    _SETS = ("hot", "sql", "likely", "keyed")

    def __init__(self, hot: set | None = None, types: dict | None = None):
        self.hot, self.types = set(hot or ()), dict(types or {})
        self.sql: set = set()
        self.likely: set = set()
        self.keyed: set = set()

    def copy(self) -> _Env:
        new = _Env(self.hot, self.types)
        new.sql, new.likely, new.keyed = set(self.sql), set(self.likely), set(self.keyed)
        return new

    def clear(self) -> None:
        for name in self._SETS:
            setattr(self, name, set())

    def join(self, *others: _Env) -> None:
        for o in others:
            for name in self._SETS:
                getattr(self, name).update(getattr(o, name))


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


def _quoted(node: ast.AST | None) -> ast.AST | None:
    """The type inside a quoted annotation."""
    if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
        return None
    try:
        return parse(node.value, "eval").body
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None


def _annotated(node: ast.AST | None) -> ast.AST | None:
    """A parameter's own type: the first part of Annotated, or the code in a quoted one."""
    node = _quoted(node) or node
    if isinstance(node, ast.Subscript) and _dotted(node.value).split(".")[-1] == "Annotated":
        inner = node.slice
        return inner.elts[0] if isinstance(inner, ast.Tuple) and inner.elts else inner
    return node


def _fields(line: list[Scope]) -> dict[str, tuple]:
    """The typed fields of a class and the classes it is built on, each with its scope."""
    out: dict[str, tuple] = {}
    for holder in line:
        for s in holder.node.body:
            if isinstance(s, ast.AnnAssign) and isinstance(s.target, ast.Name):
                out.setdefault(s.target.id, (_field_type(s), holder.parent))
    return out


def _field_type(s: ast.AnnAssign) -> ast.AST:
    """A field's type; `Field(pattern=...)` beside it holds its text to a shape."""
    if isinstance(s.value, ast.Call) and kw(s.value, "pattern", "regex") is not None:
        return ast.Constant(value=None)
    return s.annotation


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
            if not self._plain(p.annotation, scope):
                hot.add(p.arg)
        return hot

    def _plain(self, kind: ast.AST | None, scope: Scope, hops: int = 0) -> bool:
        """Whether a type leaves no room for free text: a number, a date, an id, a choice from a
        fixed list, or a list or a class of only those."""
        if kind is None or hops > 8:
            return False
        if isinstance(kind, ast.Constant):
            if kind.value is None:
                return True
            quoted = _quoted(kind)
            return quoted is not None and self._plain(quoted, scope, hops + 1)
        if isinstance(kind, ast.BinOp):
            return all(self._plain(k, scope, hops + 1) for k in operands(kind))
        if isinstance(kind, ast.Call):
            # conint(ge=1), constr(pattern=...), NewType("OrderId", int)
            name = _dotted(kind).split(".")[-1]
            if name == "NewType" and len(kind.args) == 2:
                return self._plain(kind.args[1], scope, hops + 1)
            return name in _PLAIN_TYPES or kw(kind, "pattern", "regex") is not None
        if isinstance(kind, ast.Subscript):
            name = _dotted(kind.value).split(".")[-1]
            parts = kind.slice.elts if isinstance(kind.slice, ast.Tuple) else [kind.slice]
            if name == "Literal":
                return True
            if name == "Annotated":
                shaped = [p for p in parts[1:] if isinstance(p, ast.Call)]
                if any(kw(p, "pattern", "regex") is not None for p in shaped):
                    return True
                return self._plain(parts[0], scope, hops + 1)
            parts = [p for p in parts if not (isinstance(p, ast.Constant) and p.value is ...)]
            return name in _HOLDERS and all(self._plain(p, scope, hops + 1) for p in parts)
        if not isinstance(kind, (ast.Name, ast.Attribute)):
            return False
        found = self.repo.settle(kind, scope)
        if found.whole is not None:
            return self._plain(*found.whole, hops + 1)
        if found.kind == "class":
            return self._plain_class(found, hops)
        if found.kind == "value" and not isinstance(found.value, (ast.Name, ast.Attribute)):
            return self._plain(found.value, found.scope, hops + 1)
        name = found.value if found.kind == "outside" else _dotted(kind)
        return found.kind in ("outside", "unknown") and name.split(".")[-1] in _PLAIN_TYPES

    def _plain_class(self, found: Settled, hops: int) -> bool:
        """An Enum of this repo, or a class whose every field is plain."""
        holder = found.scope.module.scopes[found.value]
        line = self.repo.lineage(holder)
        if any(_dotted(b).split(".")[-1].endswith("Enum") for c in line for b in c.node.bases):
            return True
        fields = _fields(line)
        return bool(fields) and all(self._plain(k, at, hops + 1) for k, at in fields.values())

    def _class_of(self, e: ast.AST, env: _Env) -> Settled | None:
        """The class of this repo a value is of, from the types its function and fields name."""
        if isinstance(e, ast.Name):
            return env.types.get(e.id)
        if isinstance(e, ast.Attribute):
            field = self._field(e.value, e.attr, env)
            found = self.repo.settle(*field) if field else None
            return found if found is not None and found.kind == "class" else None
        return None

    def _field(self, on: ast.AST, name: str, env: _Env) -> tuple | None:
        """The type a class of this repo names for one of its fields, with its scope."""
        kind = self._class_of(on, env)
        if kind is None:
            return None
        return _fields(self.repo.lineage(kind.scope.module.scopes[kind.value])).get(name)

    def _types(self, scope: Scope, fn: ast.AST) -> dict:
        """The arguments whose type is a class of this repo."""
        out, a = {}, fn.args
        for p in [*a.posonlyargs, *a.args, *a.kwonlyargs]:
            kind = _annotated(p.annotation)
            if isinstance(kind, (ast.Name, ast.Attribute)):
                found = self.repo.settle(kind, scope)
                if found.kind == "class":
                    out[p.arg] = found
        return out

    def function(self, scope: Scope, fn: ast.AST, hot: set[str], depth: int) -> None:
        key = (id(fn), frozenset(hot))
        if hot and depth <= 3 and key not in self.seen:
            self.seen.add(key)
            env = _Env(hot, self._types(scope, fn))
            if isinstance(fn, ast.Lambda):
                self._look(fn.body, env, scope, depth)
            else:
                self.block(fn.body, env, scope, depth)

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
            after, no = [], env.copy()
            while True:  # each `elif` in a row, however many there are
                self._look(s.test, no, scope, depth)
                when, unless = self._checked(s.test, no, scope)
                yes = no.copy()
                yes.hot -= when
                no.hot -= unless
                self.block(s.body, yes, scope, depth)
                if not _leaves(s.body):
                    after.append(yes)
                if len(s.orelse) != 1 or not isinstance(s.orelse[0], ast.If):
                    break
                s = s.orelse[0]
            self.block(s.orelse, no, scope, depth)
            if not _leaves(s.orelse):
                after.append(no)
            env.clear()
            env.join(*after)
        elif isinstance(s, (ast.For, ast.AsyncFor, ast.While)):
            if isinstance(s, ast.While):
                self._look(s.test, env, scope, depth)
            else:
                self._look(s.iter, env, scope, depth)
                self._each(s.target, s.iter, env, scope, True)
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
                    self._set(item.optional_vars, False, env, True)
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
            hot, texts = self.carries(s.value, env, scope), self._texts(s.value, env)
            keyed = isinstance(s.value, ast.Dict) and not any(
                k is None or self.carries(k, env, scope) for k in s.value.keys
            )
            for target in s.targets if isinstance(s, ast.Assign) else [s.target]:
                more = isinstance(s, ast.AugAssign)
                self._set(target, hot, env, more, texts, keyed)
                if isinstance(target, ast.Subscript) and self.carries(target.slice, env, scope):
                    env.keyed -= {_dotted(target.value)}
            env.hot -= self._parsed(s.value, scope)
        else:
            for child in ast.iter_child_nodes(s):
                if isinstance(child, ast.expr):
                    self._look(child, env, scope, depth)
            if isinstance(s, ast.Expr) and isinstance(s.value, (ast.Call, ast.Await)):
                call = s.value.value if isinstance(s.value, ast.Await) else s.value
                # validate(command) on its own line raises when the value is wrong.
                if isinstance(call, ast.Call) and _CHECK.search(_dotted(call).split(".")[-1]):
                    env.hot -= {a.id for a in call.args if isinstance(a, ast.Name)}
                env.hot -= self._parsed(call, scope)
            elif isinstance(s, ast.Assert):
                env.hot -= self._checked(s.test, env, scope)[0]

    def _parsed(self, call: ast.AST, scope: Scope) -> set:
        """The names a call reads as a number, a date, an id or an Enum: it raises on any other."""
        if (
            not isinstance(call, ast.Call)
            or not call.args
            or not isinstance(call.args[0], ast.Name)
        ):
            return set()
        known = _dotted(call).split(".")[-1] in _PARSES
        if not known:
            found = self.repo.settle(call.func, scope)
            known = found.kind == "class" and any(
                _dotted(b).split(".")[-1].endswith("Enum") for b in found.value.bases
            )
        return {call.args[0].id} if known else set()

    def _each(self, target: ast.AST, over: ast.AST, env: _Env, scope: Scope, more: bool) -> None:
        """The names a loop sets. A dict the code wrote gives its own keys, and only its values
        may hold what the model wrote."""
        hot = self.carries(over, env, scope)
        on, part = over, ""
        if isinstance(over, ast.Call) and isinstance(over.func, ast.Attribute):
            on, part = over.func.value, over.func.attr
        written = (isinstance(on, ast.Name) and on.id in env.keyed) or (
            isinstance(on, ast.Dict) and not any(self.carries(k, env, scope) for k in on.keys)
        )
        if hot and written and part in ("", "keys"):
            hot = False
        elif hot and written and part == "items" and len(getattr(target, "elts", [])) == 2:
            self._set(target.elts[0], False, env, more)
            target = target.elts[1]
        self._set(target, hot, env, more)

    def _set(
        self,
        target: ast.AST,
        hot: bool,
        env: _Env,
        more: bool,
        texts: tuple = (False, False),
        keyed: bool = False,
    ) -> None:
        """A name set to a value; with `more`, one that keeps what it held too."""
        if isinstance(target, (ast.Tuple, ast.List)):
            for t in target.elts:
                self._set(t, hot, env, more, texts)
        elif isinstance(target, ast.Starred):
            self._set(target.value, hot, env, more, texts)
        elif isinstance(target, ast.Subscript):
            on = isinstance(target.value, ast.Name) and target.value.id in env.keyed
            self._set(target.value, hot, env, True, texts, on)
        elif isinstance(target, ast.Name):
            rows = ((hot, env.hot), (texts[0], env.sql), (texts[1], env.likely), (keyed, env.keyed))
            for on, names in rows:
                if on:
                    names.add(target.id)
                elif not more:
                    names.discard(target.id)
            if not more:
                env.types.pop(target.id, None)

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
            field = self._field(e.value, e.attr, env)
            if field is not None and self._plain(*field):
                return False
            if self.loop and e.attr == "input" and "tool_use" in scope.module.text:
                return isinstance(e.value, ast.Name)
            if self.loop and e.attr == "arguments":
                return True  # call.function.arguments, the JSON the model wrote
            return self.carries(e.value, env, scope)
        if isinstance(e, ast.Subscript):
            key = e.slice.value if isinstance(e.slice, ast.Constant) else ""
            if self.loop and key == "args" and "call" in _dotted(e.value).lower():
                return True  # tool_call["args"], as LangChain hands it over
            field = self._field(e.value, key, env) if isinstance(key, str) and key else None
            if field is not None and self._plain(*field):
                return False
            return self.carries(e.value, env, scope)
        if isinstance(e, ast.JoinedStr):
            return any(self.carries(v, env, scope) for v in e.values)
        if isinstance(e, (ast.FormattedValue, ast.Await, ast.Starred, ast.NamedExpr)):
            return self.carries(e.value, env, scope)
        if isinstance(e, ast.BinOp):
            return any(self.carries(v, env, scope) for v in operands(e))
        if isinstance(e, ast.BoolOp):
            return any(self.carries(v, env, scope) for v in e.values)
        if isinstance(e, ast.IfExp):
            when, unless = self._checked(e.test, env, scope)
            yes, no = env.copy(), env.copy()
            yes.hot -= when
            no.hot -= unless
            return self.carries(e.body, yes, scope) or self.carries(e.orelse, no, scope)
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
            self._each(gen.target, gen.iter, inner, scope, False)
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

    def _texts(self, e: ast.AST, env: _Env) -> tuple[bool, bool]:
        """Whether an expression's own text is SQL for sure, and whether it likely is."""
        words, names = [], set()
        for n in ast.walk(e):
            if isinstance(n, ast.Constant) and isinstance(n.value, str):
                words.append(n.value)
            elif isinstance(n, ast.Name):
                names.add(n.id)
        text = " ".join(words)
        sure = bool(names & env.sql) or _sure_sql(text)
        return sure, sure or bool(names & env.likely) or _likely_sql(text)

    def _to_sql(self, call: ast.Call, tail: str, first: ast.AST, env: _Env, scope: Scope) -> bool:
        """Whether a call sends its first argument to a database as SQL. A search engine and a
        vector store have a `query` too, so the text, the name or the library must say SQL."""
        on = call.func.value if isinstance(call.func, ast.Attribute) else None
        sure, likely = self._texts(first, env)
        if sure:
            return True
        database = on is not None and bool(_DATABASE.search(_dotted(on).lower()))
        library = on is not None and not database and self._of_database(on, scope)
        if likely and tail in _SQL_ONLY and (database or library):
            return True
        if isinstance(first, ast.Call) and _dotted(first).split(".")[-1] == "text" and first.args:
            first = first.args[0]  # SQLAlchemy's text(query)
        if isinstance(first, ast.Name) and "sql" in tail:
            return True  # pd.read_sql(query, connection)
        if not isinstance(first, ast.Name) or not (database or library):
            return False
        # The whole statement is the model's: cursor.execute(query)
        named = first.id.lower()
        vague = named in ("query", "statement", "stmt")
        sent = library or self._of_database(on, scope) or tail in _SQL_ONLY
        return "sql" in named or (vague and sent)

    def _of_database(self, on: ast.AST, scope: Scope) -> bool:
        """Whether a value comes from a database library: `sqlite3.connect(...).cursor()`."""
        for _ in range(6):
            found = self.repo.settle(on, scope)
            if found.kind == "outside":
                return bool(_DB_LIBRARY.search(found.value))
            on, scope = found.value, found.scope
            if found.kind not in ("value", "with") or not isinstance(on, (ast.Call, ast.Attribute)):
                return False
            on = on.func if isinstance(on, ast.Call) else on.value
        return False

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
            if self._to_sql(call, tail, first, env, scope):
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
        if at is None:
            return False
        # sh runs the one word after -c, and the rest are its $0, $1 and so on. cmd and
        # PowerShell join all that follows into the command.
        last = None if said[at].lower() in ("/c", "-command") else at + 2
        return any(self.carries(w, env, scope) for w in words[at + 1 : last])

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
    counted = _counted(_within(loop.body, _DEFS))
    for n in ast.walk(loop.test):
        if isinstance(n, ast.Call) or (isinstance(n, ast.Compare) and _orders(n)):
            return True
        if isinstance(n, (ast.Name, ast.Attribute)) and _dotted(n) in counted:
            return True  # while turn != 10, while left: left.pop()
    for n in [*body, *ast.walk(loop.test)]:
        if id(n) in own:
            continue
        if isinstance(n, (ast.If, ast.Assert)):
            counts = any(
                (isinstance(t, ast.Compare) and _orders(t))
                or (isinstance(t, (ast.Name, ast.Attribute)) and _dotted(t) in counted)
                for t in ast.walk(n.test)
            )
            if counts and (isinstance(n, ast.Assert) or _ends(n, loop)):
                return True
        if isinstance(n, (ast.Name, ast.Attribute)):
            if _LIMIT.search(n.id if isinstance(n, ast.Name) else n.attr):
                return True
        elif isinstance(n, ast.Call) and _PERSON.search(_dotted(n).split(".")[-1]):
            return True  # a chat: a person speaks each time round
    return False


def _counted(body: list[ast.AST]) -> set[str]:
    """The names a loop counts with: `turn += 1`, `left = left - 1`, or a list it only takes
    from, `left.pop()`."""
    out, grown = set(), set()
    for n in body:
        if isinstance(n, ast.AugAssign) and isinstance(n.op, (ast.Add, ast.Sub)):
            if isinstance(n.value, ast.Constant) and type(n.value.value) in (int, float):
                out.add(_dotted(n.target))
        elif isinstance(n, ast.Assign) and isinstance(n.value, ast.BinOp):
            sides = [n.value.left, n.value.right]
            if any(isinstance(s, ast.Constant) and type(s.value) in (int, float) for s in sides):
                held = {_dotted(s) for s in sides}
                out |= {_dotted(t) for t in n.targets if _dotted(t) and _dotted(t) in held}
        elif isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute):
            if n.func.attr in ("pop", "popleft"):
                out.add(_dotted(n.func.value))
            elif n.func.attr in ("append", "extend", "insert", "appendleft"):
                grown.add(_dotted(n.func.value))
    return out - grown - {""}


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


def _user_text(
    repo: Repo, e: ast.AST | None, scope: Scope, hops: int = 0, seen: dict | None = None
) -> str:
    """The name of the user's words inside a prompt, or "". Only a name that says so, or one set
    from `input()`, counts: any other name may be the app's own text. `seen` holds each value
    read already, so a text used many times is read once."""
    if e is None or hops > 12:
        return ""
    seen = {} if seen is None else seen

    def first(parts: list) -> str:
        found = (_user_text(repo, p, scope, hops + 1, seen) for p in parts)
        return next((n for n in found if n), "")

    if isinstance(e, ast.JoinedStr):
        return first([v.value for v in e.values if isinstance(v, ast.FormattedValue)])
    if isinstance(e, ast.BinOp):
        return first(operands(e))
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
        key = id(found.value)
        if key not in seen:
            seen[key] = ""
            seen[key] = _user_text(repo, found.value, found.scope, hops + 1, seen)
        inner = seen[key]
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
# A key with no prefix of its own is known by what it is set to: api_key="...", "api_key": "...",
# OPENAI_API_KEY = "...", getenv("API_KEY", "...") and "Bearer ...".
_KEY_ARG = re.compile(
    r"(?:api[_-]?key|auth[_-]?token|access[_-]?token|secret[_-]?key|client[_-]?secret)\w{0,20}"
    r"[\"']?\]?\s{0,20}(?::\s{0,20}\w{1,20}\s{0,20}=|[:=,])\s{0,20}"
    r"[\"']([\w\-./+=]{20,500})[\"']"
    r"|[\"'`]Bearer ([\w\-./+=~]{20,2000})[\"'`]",
    re.IGNORECASE,
)
_MADE_UP = re.compile(
    r"your|example|placeholder|x{4}|\*{3}|\.{3}|dummy|fake|sample|redacted|change.?me|not-a-"
    r"|1234567|abcdef|test-?key|insert|replace|todo",
    re.IGNORECASE,
)
_PROMPT_FILE = (".md", ".txt", ".prompt", ".j2", ".jinja", ".jinja2", ".yaml", ".yml", ".json")


HIDDEN = "[secret not shown]"


def _real(value: str, prefixed: bool = True) -> bool:
    """Whether a match looks like a key and not a stand-in for one: letters and digits mixed, few
    repeats, and none of the words a stand-in uses. With no prefix that only one vendor uses, it
    must hold long runs of both, which a path, a class name or a variable's name does not."""
    body = value.split("-", 1)[-1] if value.startswith("sk-") else value
    varied = len(set(body)) >= 10 and sum(ch.isdigit() for ch in body) >= 2
    if not varied or not any(ch.isalpha() for ch in body) or _MADE_UP.search(value):
        return False
    parts = re.split(r"[^A-Za-z0-9]+", body)
    mixed = [p for p in parts if re.search(r"[A-Za-z]", p) and re.search(r"\d", p)]
    return prefixed or sum(map(len, mixed)) >= 16


def _secrets(text: str) -> list[tuple[int, str, str]]:
    """Each secret in a text: its line, its kind, and its value, which is only ever used to keep
    it off the screen."""
    starts = [0, *(m.end() for m in re.finditer("\n", text))]
    out = []
    for kind, pattern in _SECRETS:
        for m in pattern.finditer(text):
            if kind == "a private key" or _real(m.group(), kind != "an sk- API key"):
                out.append((bisect_right(starts, m.start()), kind, m.group()))
    for m in _KEY_ARG.finditer(text):
        line, value = bisect_right(starts, m.start()), m.group(1) or m.group(2)
        if _real(value, False):
            out.append((line, "an API key", value))
    return out


class _Mask:
    """Keeps every secret off the screen and out of `--json`: a key may be written as an agent's
    name, a tool's name or a part of an import's address."""

    def __init__(self, values: set[str]):
        known = sorted(values, key=len, reverse=True)
        self.known = re.compile("|".join(map(re.escape, known))) if known else None

    def text(self, text: str) -> str:
        if self.known is not None:
            text = self.known.sub(HIDDEN, text)
        if len(text) >= 16:
            for _, pattern in _SECRETS:
                text = pattern.sub(HIDDEN, text)
        return text

    def data(self, value: object) -> object:
        if isinstance(value, str):
            return self.text(value)
        if isinstance(value, dict):
            return {k: self.data(v) for k, v in value.items()}
        return [self.data(v) for v in value] if isinstance(value, list) else value


# TypeScript and JavaScript, where the text is plain enough to read.

_JS_USER = re.compile(
    r"\$\{\s*(?:[\w$]+\??\.)*(user(?:Input|Message|Query|Question|Text|Prompt|Request)|question"
    r"|query|customerMessage)\s*(?:\.trim\(\)\s*)?\}"
)
_JS_CATCH = re.compile(r"\bcatch\s*(?=[({])")
_JS_NOTHING = re.compile(r"(return\s?(null|undefined|false|''|\"\"|``|\[\s?\]|\{\s?\})?\s?;?)?")
_JS_SQL_CALL = re.compile(
    r"\.\s*(query|execute|exec|raw|unsafe|prepare|all|run|\$queryRawUnsafe|\$executeRawUnsafe)"
    r"\s*(?:<[^()]{0,200}>\s*)?\("
)
_JS_CHECK = re.compile(
    r"\b(?:includes|has|test|match|indexOf|isValid\w*|validate\w*|assert\w*|check\w*)"
    r"\(\s*([A-Za-z_$][\w$]*)"
)
# zod's types that leave no room for free text, the ones that hold others, and what holds a
# string to a shape.
_ZOD = re.compile(r"\bz\s*\.\s*(?:coerce\s*\.\s*)?(\w+)")
_ZOD_PLAIN = re.compile(
    r"(u?int|float)(32|64)?|number|bigint|boolean|stringbool|enum|nativeEnum|literal|date|iso|guid"
    r"|uuid(v\d)?|nanoid|cuid2?|ulid|ksuid|xid|ipv[46]|hex|null|undefined"
)
_ZOD_HOLDS = {"array", "optional", "nullable", "nullish", "union", "tuple", "set", "readonly"}
_ZOD_SHAPED = re.compile(
    r"\.\s*(uuid|guid|nanoid|cuid2?|ulid|regex|datetime|date|time|ip|hex)\s*\("
)
_JS_NAME = re.compile(r"(?<![\w$.])[A-Za-z_$][\w$]*|[(\[{]")


class _JsTool:
    """One tool's `execute`: its argument names, and where they go."""

    def __init__(self, repo: Repo, script, span: tuple[int, int], schema: tuple | None):
        self.script = script
        self.reader = steps._JsList(repo, "", script, span[0])
        a, b = script.trim(*span)
        self.a, self.b = a, b
        self.names = self._arguments(a, b, schema)

    def _arguments(self, a: int, b: int, schema: tuple | None) -> set[str]:
        """The names the model fills in, less a number, a choice from a fixed list, or one the
        tool checks."""
        s = self.script
        m = re.compile(r"(?:async\s*)?(?:function\b)?\s*[\w$]*\s*\(").match(s.mask, a, b)
        if m is None:
            return set()
        paren = m.end() - 1
        parts = s.args(paren)
        self.a = s.pairs.get(paren, paren)
        if not parts:
            return set()
        x, y = s.trim(*parts[0])
        if s.mask[x] != "{":
            names = {re.compile(r"[\w$]*").match(s.mask, x, y).group(): ""}
        else:
            keys, _ = s.props(x)
            # {city}, {city: place} and {city = "Oslo"}, each by the name the code uses.
            names = {
                s.name(*v) or re.split(r"[=:\s]", s.mask[slice(*v)].strip())[0] or k: k
                for k, v in keys.items()
            }
        fields = self._fields(schema)
        checked = set(_JS_CHECK.findall(s.mask, self.a, b))
        return {
            n
            for n, key in names.items()
            if n and n not in checked and not (key in fields and self._plain(*fields[key]))
        }

    def _fields(self, schema: tuple | None) -> dict[str, tuple]:
        """The arguments a schema names, each with its type: z.object({...}), a JSON schema, or a
        name set to one."""
        found = self.reader.follow(self.script, *schema) if schema else None
        for _ in range(3):
            if found is None:
                return {}
            s, a, b = found
            if s.mask[a : a + 1] == "{":
                keys = s.props(a)[0]
                found = self.reader.follow(s, *keys["properties"]) if "properties" in keys else None
                if found is None or found[0].mask[found[1] : found[1] + 1] != "{":
                    return {}
                return {k: (found[0], *v) for k, v in found[0].props(found[1])[0].items()}
            m = re.compile(r"[\w$.\s]{1,100}\(").match(s.mask, a, b)
            args = s.args(m.end() - 1) if m else []
            if not args:
                return {}
            called = m.group()[:-1].split(".")[-1].strip()
            found = self.reader.follow(s, *args[0])
            if called in ("object", "strictObject", "looseObject") and found is not None:
                s, a, b = found
                keys = s.props(a)[0] if s.mask[a : a + 1] == "{" else {}
                return {k: (s, *v) for k, v in keys.items()}
        return {}

    def _plain(self, script, a: int, b: int) -> bool:
        """Whether an argument's type leaves no room for free text."""
        found = self.reader.follow(script, a, b)
        if found is None:
            return False
        s, a, b = found
        if s.mask[a : a + 1] == "{":  # a JSON schema's
            keys = s.props(a)[0]
            kind = s.string(s.trim(*keys["type"])[0]) if "type" in keys else ""
            shaped = {"enum", "const", "pattern"} & set(keys)
            return bool(shaped) or kind in ("number", "integer", "boolean")
        kinds = [k for k in _ZOD.findall(s.mask, a, b) if k not in _ZOD_HOLDS]
        if "string" in kinds and not _ZOD_SHAPED.search(s.mask, a, b):
            return False
        return bool(kinds) and all(k == "string" or _ZOD_PLAIN.fullmatch(k) for k in kinds)

    def holds(self, a: int, b: int, hops: int = 0) -> bool:
        """Whether a span holds an argument as it was given: in a template, joined with `+`, or
        alone. Inside another call it may have been cleaned, so that does not count."""
        s = self.script
        a, b = s.trim(a, b)
        at = a
        while at < b:
            m = _JS_NAME.search(s.mask, at, b)
            if m is None:
                return False
            at, found = m.end(), m.group()
            if found in ("(", "[", "{"):
                if s.mask[m.start() - 1 : m.end()] != "${":
                    at = s.pairs.get(m.start(), b) + 1
            elif found in self.names:
                return True
            elif hops < 2 and (m.start(), at) == (a, b):
                spans = [d for d in s.declared(found, a) or [] if self.a < d[0] < self.b]
                return any(self.holds(*d, hops + 1) for d in spans)
        return False


_JS_CALL = re.compile(r"(?<![\w$.])([A-Za-z_$][\w$.]*)\s*\(")
_JS_SHELL = re.compile(r"\bshell\s*:\s*true\b")


def _js_hides(script):
    """Where a `catch` with nothing in it, or that gives back an empty answer, starts; else 0."""

    def at(m: re.Match) -> int:
        brace = m.end()
        if script.mask[brace] == "(":
            brace = script.pairs.get(brace, brace) + 1
            while script.mask[brace : brace + 1].isspace():
                brace += 1
        if script.mask[brace : brace + 1] != "{":
            return 0
        body = " ".join(script.mask[brace + 1 : script.pairs.get(brace, brace + 1)].split())
        return m.start() if _JS_NOTHING.fullmatch(body) else 0

    return at


def _js_flags(repo: Repo, script, tools: list, add) -> None:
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
        t = _JsTool(repo, script, span, tool.schema)
        for m in _JS_CALL.finditer(mask, t.a, t.b):
            at, paren = m.start(), m.end() - 1
            callee = m.group(1)
            real = commands.get(callee) or commands.get(callee.split(".")[0], "")
            real = callee.split(".")[-1] if real == "*" else real
            runs = callee in ("eval", "Function")
            if not runs and real not in ("exec", "execSync", "spawn", "spawnSync"):
                continue
            args = script.args(paren)
            if not args or not t.holds(*args[0]):
                continue
            line = script.line(at)
            if runs:
                said = EVAL_WHY.replace("Python", "JavaScript")
                add("argument-in-eval", rel, line, f"{tool.name} {said}.")
            elif real in ("exec", "execSync") or _JS_SHELL.search(mask, paren, script.pairs[paren]):
                add("argument-in-shell", rel, line, f"{tool.name} {SHELL_WHY}.")
        for m in _JS_SQL_CALL.finditer(mask, t.a, t.b):
            args = script.args(m.end() - 1)
            a, b = script.trim(*args[0]) if args else (0, 0)
            if mask[a : a + 1] == "`" and _sure_sql(script.text[a:b]) and t.holds(a, b):
                add("argument-in-sql", rel, script.line(m.start()), f"{tool.name} {SQL_WHY}.")
        at = next(
            (at for at in map(_js_hides(script), _JS_CATCH.finditer(mask, t.a, t.b)) if at), 0
        )
        if at and len([1 for a, b in script.around(at) if a >= t.a]) <= 1:
            said = f"{tool.name} catches every error and gives back nothing that says so."
            add("hides-errors", rel, script.line(at), said)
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
        verbs = "|".join(sorted(_VERBS))
        for name in [n for n, (module, _) in script.imports.items() if module == "axios"]:
            for m in re.finditer(rf"(?<![\w$.]){re.escape(name)}\.({verbs})\b", mask):
                if script.opening(m.end()) >= 0:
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
        with steps._shallow(found, scope.module.rel, tool.line):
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
            with steps._shallow(found, rel):
                _python_flags(repo, module, add)
            if rel in by_hand:
                for fn, outer in module.functions:
                    with steps._shallow(found, rel, fn.lineno):
                        flow.by_hand(fn.name, outer.module.scopes[fn], fn.body)
                with steps._shallow(found, rel):
                    flow.by_hand(steps.file_name(rel), module.top, module.tree.body)
        else:
            script = repo.script(rel)
            if script is not None and not script.broken:
                with steps._shallow(found, rel):
                    _js_flags(repo, script, scripts.get(rel, []), add)
    prompts = [
        rel
        for rel in repo.paths
        if found.agents
        and rel.lower().endswith(_PROMPT_FILE)
        and "prompt" in rel.lower()
        and not steps.is_test(rel)
    ]
    for rel in dict.fromkeys([*near, *prompts]):
        for line, kind, value in _secrets(repo.text(rel) or ""):
            found.secrets.add(value)
            place = "a prompt file" if rel in prompts else "agent code"
            said = (
                f"{kind[0].upper()}{kind[1:]} is written in {place}. Its value is not shown here."
            )
            add("secret-in-code", rel, line, said)
    found.unread = list(dict.fromkeys(found.unread))
    order = {RED: 0, ORANGE: 1}
    return sorted(flags.values(), key=lambda f: (order[f.severity], f.file, f.line, f.rule))


def _undescribed(tool: steps.Tool) -> str:
    if tool.code is not None and tool.library in (steps.LANGCHAIN, steps.CREWAI):
        return f"{tool.name} has no description, and {tool.library} raises an error without one."
    return f"{tool.name} has no description, so the model has only its name and arguments to go on."


def _place(u: Unread) -> dict:
    return {"file": u.file, "line": u.line, "why": u.why}


def report(found: steps.Found, flags: list[Flag]) -> dict:
    """The scan as plain data: what `--json` prints and what the screen draws. Every text in it
    has any secret taken out."""

    def tool(t: steps.Tool) -> dict:
        return {"name": t.name, "file": t.file, "line": t.line}

    counts = found.counts
    data = {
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
    return _Mask(found.secrets).data(data)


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
