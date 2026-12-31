"""Where a Python tool's own argument stands in a call that runs a shell, code or SQL.

The calls looked for are the tables below, and no others: README.md shows the same ones. One
function is read, the tool's own, and nothing around it. A flag is red when all of this can be
seen: the argument is plain text, the function does nothing with it but put it into a text, give
that text a name or return it, and nothing before the call may stop it. Whatever else the function
does with the argument may be a check, so the flag is orange.
"""

from __future__ import annotations

import ast
import builtins
import re
from collections.abc import Callable, Iterator
from itertools import zip_longest

from evals_plus_plus.source import FUNCTIONS, Repo, Scope, kw, operands, quoted, said
from evals_plus_plus.suites import _dotted

SHELL, EVAL, SQL = "argument-in-shell", "argument-in-eval", "argument-in-sql"
WHY = {
    SHELL: "puts an argument the model writes into a shell command",
    EVAL: "runs an argument the model writes as code",
    SQL: "puts an argument the model writes into SQL text",
}
WHOLE_WHY = "runs a whole SQL statement the model writes"
MAYBE = "; look whether something checks it first"
UNSEEN_WHY = "puts an argument into a command; the scan cannot tell whether this runs in a shell"

# The tables. Each library and the names of its calls, on the module or on what it makes.
_RUNS = ("run", "call", "check_call", "check_output", "Popen")
LINE = {  # the first argument is a line for a shell
    "os": ("system", "popen"),
    "subprocess": ("getoutput", "getstatusoutput"),
    "asyncio": ("create_subprocess_shell",),
    "fabric": ("run", "sudo", "local"),
    "invoke": ("run", "sudo"),
}
WITH_SHELL = {"subprocess": _RUNS}  # and so it is here, with shell=True
STARTS = {  # these start a program: a shell, when it is given as ["sh", "-c", line]
    "subprocess": _RUNS,
    "asyncio": ("create_subprocess_exec",),
    "docker": ("exec_run",),
    "os": ("execl", "execlp", "execv", "execvp", "spawnl", "spawnlp", "spawnv", "spawnvp"),
    "pty": ("spawn",),
}
SHELLS = ("sh", "bash", "zsh", "dash", "ksh", "su", "cmd", "powershell", "pwsh")
CODE = {"builtins": ("eval", "exec")}
LATER = {  # these run a function of LINE or CODE that they are given
    "threading": ("Thread",),
    "multiprocessing": ("Process",),
    "asyncio": ("to_thread",),
}
_CURSOR = ("execute", "executemany", "executescript")
DATABASE = {
    **dict.fromkeys(("sqlite3", "aiosqlite", "psycopg", "psycopg2", "pymysql", "MySQLdb"), _CURSOR),
    **dict.fromkeys(("mysql", "pyodbc", "oracledb", "pymssql", "trino", "django.db"), _CURSOR),
    "asyncpg": ("execute", "fetch", "fetchrow", "fetchval", "prepare"),
    "databases": ("execute", "fetch_all", "fetch_one", "fetch_val"),
    "duckdb": ("execute", "query", "sql"),
    "sqlalchemy": ("text", "execute", "exec_driver_sql"),
    "sqlmodel": ("text", "execute", "exec"),
    "pandas": ("read_sql", "read_sql_query"),
    "polars": ("read_database", "read_database_uri"),
    "google.cloud.bigquery": ("query", "query_and_wait"),
    "snowflake": ("execute", "execute_async", "execute_string"),
    "clickhouse_connect": ("query", "command"),
    "databricks": ("execute",),
    "pyspark": ("sql",),
    "boto3": ("start_query_execution",),
    "langchain_community.utilities": ("run",),
}
# These are a database's own words, so SQL in one is said even where the library is not seen.
ANYWHERE = {*_CURSOR, "exec_driver_sql", "fetchrow", "fetchval", "fetch_all", "fetch_one"}
ANYWHERE |= {"fetch_val", "execute_async", "start_query_execution"}
_SQL_WORDS = ("sql", "query", "statement", "operation", "command", "cmd", "text")
_SQL_WORDS += ("QueryString", "sql_text", "sqlQuery")

LINE_FLAG = re.compile(r"-[a-z]*c|--?command|/[ck]", re.IGNORECASE)
STATEMENT = re.compile(
    r"\s*(?:--[^\n]*\n\s*)*(?:select\b.*\bfrom\b|with\b.*\bselect\b|insert\s+into\b"
    r"|update\b.*\bset\b|delete\s+from\b|(?:create|drop|alter|truncate)\s+\w|(?:replace|merge)\s+"
    r"into\b|(?:pragma|call|execute|explain|copy|attach|grant|revoke)\s)",
    re.IGNORECASE | re.DOTALL,
)
GAP = "{}"  # a part of a text that is not known
# What gives back the text it is given, or puts it into another one.
_THROUGH = {
    *("format", "format_map", "join", "replace", "substitute", "safe_substitute", "Template"),
    *("str", "list", "tuple", "dict", "dedent", "loads", "cast"),
}
_KEEPS = {"append", "extend", "insert", "add", "update", "write"}
# What a library hands a tool itself: the model never writes it.
_GIVEN = re.compile(r"RunContext|ToolContext|ToolRuntime|Injected|RunnableConfig|CallbackManager")
_GIVEN_NAMES = {"self", "cls", "ctx", "context", "config", "run_manager", "callbacks", "runtime"}
_FIELD_WORDS = {"description", "title", "examples", "default"}
_CUTS = re.compile(r"\{[^{}]*[\[.:!]")  # "{0[0]}", "{:.3}": not the text as it is
_NONE: frozenset = frozenset()
_TESTS = (ast.If, ast.IfExp, ast.While, ast.Assert, ast.BoolOp, ast.Raise)
# A call of these before the one that is flagged stops nothing. Any other may be the check.
_TABLES = (LINE, STARTS, LATER, DATABASE)
_QUIET = {"logging", "string", "time", *(k.split(".")[0] for table in _TABLES for k in table)}
_ASKS = {"input", "exit", "quit"}


def listed(table: dict, library: str, name: str) -> bool:
    """Whether a table has a call: its name, on the library or on a part of it."""
    return any(
        name in table[k] and (library == k or library.startswith((f"{k}.", f"{k}/"))) for k in table
    )


def _is_text(note: ast.AST | None, default: ast.AST | None) -> bool:
    """Whether an argument is plain text: `str`, or no type. A type or a field that this does not
    know may check what the model writes."""
    if isinstance(default, ast.Call) and not _describes(default):
        return False
    note = quoted(note) or note
    if isinstance(note, ast.BinOp):
        return all(_is_text(n, None) for n in operands(note))
    if isinstance(note, ast.Subscript):
        parts = note.slice.elts if isinstance(note.slice, ast.Tuple) else [note.slice]
        kind = _dotted(note.value).split(".")[-1]
        if kind == "Annotated":
            return _is_text(parts[0], None) and all(map(_describes, parts[1:]))
        return kind == "Optional" and _is_text(parts[0], None)
    return note is None or _dotted(note) == "str" or getattr(note, "value", 0) is None


def _describes(e: ast.AST) -> bool:
    """A text, or a `Field(description="...")` that says nothing of what is allowed."""
    if isinstance(e, ast.Call) and _dotted(e.func).split(".")[-1] == "Field":
        return all(k.arg in _FIELD_WORDS for k in e.keywords)
    return bool(said(e))


class _Read:
    """One tool's function: which names hold each argument's text, and where else one is read."""

    def __init__(self, repo: Repo, tool, add: Callable):
        self.repo, self.tool, self.add = repo, tool, add
        self.scope, self.fn = tool.code
        a = self.fn.args
        every = [*a.posonlyargs, *a.args]
        defaults = dict(zip_longest(reversed(every), reversed(a.defaults)))
        defaults.update(zip_longest(a.kwonlyargs, a.kw_defaults))
        self.text: set[str] = set()  # the arguments that are plain text
        self.held: dict[str, frozenset] = {}  # each name, with the arguments it may hold
        params = [p for p in (*every, *a.kwonlyargs, a.vararg, a.kwarg) if p is not None]
        self.params = {p.arg for p in params}
        for p in params:
            kind = ast.dump(p.annotation) if p.annotation is not None else ""
            if _GIVEN.search(kind) or (not kind and p.arg in _GIVEN_NAMES):
                continue
            self.held[p.arg] = frozenset([p.arg])
            plain = p not in (a.vararg, a.kwarg) and self.scope.owner("str") is None
            if plain and _is_text(p.annotation, defaults.get(p)):
                self.text.add(p.arg)
        # Each node with its scope, in order, and whether it is in a function inside this one.
        self.nodes: list[tuple[ast.AST, Scope, bool]] = []
        body = self.fn.body if isinstance(self.fn.body, list) else [self.fn.body]
        todo = [(n, self.scope, False) for n in reversed(body)]
        while todo:
            node, scope, within = todo.pop()
            self.nodes.append((node, scope, within))
            scope = scope.module.scopes.get(node, scope)
            within = within or isinstance(node, (*FUNCTIONS, ast.Lambda))
            todo += [(c, scope, within) for c in reversed(list(ast.iter_child_nodes(node)))]
        self.sets = [(*row, within) for n, _, within in self.nodes for row in _sets(n)]

    def read(self) -> None:
        grown = True
        while grown:
            grown = False
            for name, value, _, _ in self.sets:
                now = self.held.get(name, _NONE) | self.carry(value)
                if now and now != self.held.get(name):
                    self.held[name], grown = now, True
        found = [
            (call, within, *sink)
            for call, scope, within in self.nodes
            if isinstance(call, ast.Call)
            for sink in self.sinks(call, scope)
            if self.carry(sink[1])
        ]
        if not found:
            return
        plain = [value for _, value, passes, within in self.sets if passes and not within]
        plain += [
            n.value for n, _, within in self.nodes if isinstance(n, ast.Return) and not within
        ]
        plain += [value for _, within, _, value, _, _ in found if not within]
        passed = {id(n) for e in plain for n in _names(e)}
        names = [n for n, _, _ in self.nodes if isinstance(n, ast.Name)]
        # A name that is read in another way, or set again, may be checked or changed there.
        other = {n.id for n in names if isinstance(n.ctx, ast.Load) and id(n) not in passed}
        stored = [n.id for n in names if not isinstance(n.ctx, ast.Load)]
        added = [n.target.id for n, _, _ in self.nodes if _adds(n)]
        for n, _, _ in self.nodes:  # import x, def x, except E as x, nonlocal x
            stored += getattr(n, "names", ()) if isinstance(n, (ast.Global, ast.Nonlocal)) else ()
            if isinstance(n, (ast.alias, ast.ExceptHandler, ast.ClassDef, *FUNCTIONS)):
                stored.append(getattr(n, "asname", None) or n.name)
        for name in self.held:
            if stored.count(name) - added.count(name) > (name not in self.params):
                other.add(name)
        loose = {arg for name in other for arg in self.held.get(name, ())}
        for call, within, rule, value, why, sure in found:
            args = self.carry(value) & self.text
            red = sure and self.tool.sure and not within and bool(args - loose)
            red = red and not self.stopped(call)
            says = why if red or why in (WHOLE_WHY, UNSEEN_WHY) else why + MAYBE
            self.add(rule, self.scope.module.rel, call.lineno, f"{self.tool.name} {says}.", red)

    def carry(self, e: ast.AST | None) -> frozenset:
        """The arguments whose text an expression may hold."""
        parts: list = []
        if isinstance(e, ast.Name):
            return self.held.get(e.id, _NONE)
        if isinstance(e, ast.BinOp):
            parts = operands(e)
        elif isinstance(e, ast.IfExp):
            parts = [e.body, e.orelse]
        elif isinstance(e, (ast.JoinedStr, ast.BoolOp, ast.Dict)):
            parts = e.values
        elif isinstance(e, (ast.List, ast.Tuple, ast.Set)):
            parts = e.elts
        elif isinstance(e, (ast.ListComp, ast.SetComp, ast.GeneratorExp)):
            parts = [e.elt]
        elif isinstance(e, ast.Call):
            name = getattr(e.func, "attr", "") or getattr(e.func, "id", "")
            parts = [e.func.value] if isinstance(e.func, ast.Attribute) else []
            parts += [*e.args, *(k.value for k in e.keywords)] if name in _THROUGH else []
        elif isinstance(
            e,
            (
                ast.Attribute,
                ast.Subscript,
                ast.Starred,
                ast.Await,
                ast.NamedExpr,
                ast.FormattedValue,
            ),
        ):
            parts = [e.value]
        return _NONE.union(*map(self.carry, parts))

    def value(self, e: ast.AST | None) -> ast.AST | None:
        """What a name of this function is set to, when that is one thing."""
        if isinstance(e, ast.Name):
            values = [value for name, value, _, _ in self.sets if name == e.id]
            return values[0] if len(values) == 1 else e
        return e

    def words(self, e: ast.AST | None, scope: Scope, deep: int = 0) -> str:
        """The text an expression comes to, with a GAP for each part that is not known."""
        if deep > 12 or e is None:
            return GAP
        if isinstance(e, ast.Constant):
            return str(e.value)
        parts: list = []
        if isinstance(e, ast.JoinedStr):
            parts = e.values
        elif isinstance(e, ast.BinOp):
            parts = operands(e) if isinstance(e.op, ast.Add) else [e.left]
        elif isinstance(e, ast.Call) and isinstance(e.func, ast.Attribute):
            joins = (
                e.func.attr == "join" and e.args and isinstance(e.args[0], (ast.List, ast.Tuple))
            )
            parts = e.args[0].elts if joins else [e.func.value]
        elif isinstance(e, ast.Call):
            parts = e.args[:1]
        elif isinstance(e, ast.Name) and e.id not in self.params:
            parts = [value for name, value, _, _ in self.sets if name == e.id]
            if not parts:
                return self.repo.string(e, scope) or GAP
        elif isinstance(e, (ast.FormattedValue, ast.Await)):
            parts = [e.value]
        return "".join(self.words(p, scope, deep + 1) for p in parts) or GAP

    def _where(self, func: ast.AST, scope: Scope) -> tuple[str, str]:
        """The library a function or a method is from, and its name."""
        path = self.repo.origin(func, scope)
        if path:
            return path.rpartition(".")[0], path.rpartition(".")[2]
        if isinstance(func, ast.Attribute):
            return self.repo.library(func.value, scope), func.attr
        own = isinstance(func, ast.Name) and scope.owner(func.id) is None
        return ("builtins", func.id) if own else ("", "")

    def sinks(self, call: ast.Call, scope: Scope) -> Iterator[tuple]:
        """Each argument of a call that a shell, eval or a database would read: its rule, itself,
        what to say, and whether all of it can be seen."""
        library, name = self._where(call.func, scope)
        first = next(iter(call.args), None)
        if listed(LINE, library, name):
            yield SHELL, first or kw(call, "command", "cmd"), WHY[SHELL], True
        if listed(CODE, library, name):
            yield EVAL, first, WHY[EVAL], True
        if listed(LATER, library, name):
            target = kw(call, "target") or (first if name == "to_thread" else None)
            inner = self._where(target, scope) if target is not None else ("", "")
            given = kw(call, "args") or ast.Tuple(elts=call.args[1:], ctx=ast.Load())
            for rule, table in ((SHELL, LINE), (EVAL, CODE)):
                if listed(table, *inner):
                    yield rule, given, WHY[rule], True
        if listed(STARTS, library, name) or name == "exec_run":
            given = [self.value(e) for e in (*call.args, *(k.value for k in call.keywords))]
            lists = [e.elts for e in given if isinstance(e, (ast.List, ast.Tuple))]
            for items in (call.args, *lists):
                rule, line = _shell_line(items)
                if line is not None:
                    sure = rule == SHELL or bool(STATEMENT.match(self.words(line, scope)))
                    yield rule, line, WHY[rule], sure and library != ""
        if listed(WITH_SHELL, library, name):
            line, shell = first or kw(call, "args"), kw(call, "shell")
            spread = shell is None and any(k.arg is None for k in call.keywords)
            parts = isinstance(self.value(line), (ast.List, ast.Tuple))
            if isinstance(shell, ast.Constant) and shell.value:
                yield SHELL, line, WHY[SHELL], not parts
            elif (spread or not isinstance(shell, (ast.Constant, type(None)))) and not parts:
                yield SHELL, line, UNSEEN_WHY, False
        known = listed(DATABASE, library, name)
        if known and library.startswith("langchain") and "SQLDatabase" not in library:
            known = False
        if known or name in ANYWHERE:
            text = first or kw(call, *_SQL_WORDS)
            words = self.words(text, scope)
            whole = not words.replace(GAP, "").strip()
            seen = bool(STATEMENT.match(words)) and not whole
            if known or seen:
                yield SQL, text, WHOLE_WHY if whole else WHY[SQL], known and seen

    def stopped(self, call: ast.Call) -> bool:
        """Whether anything before a call may stop it: a test, a `with`, or a call that is not one
        of a few libraries', which may refuse."""
        start, end = (call.lineno, call.col_offset), (call.end_lineno, call.end_col_offset)
        for node, scope, _ in self.nodes:
            held = getattr(node, "context_expr", None)  # with held:
            at = held or node
            if getattr(at, "lineno", end[0] + 1) > end[0]:
                continue
            if isinstance(node, _TESTS) or type(node).__name__ == "Match":
                return True
            round_it = (at.lineno, at.col_offset) <= start and (
                at.end_lineno,
                at.end_col_offset,
            ) >= end
            if held is not None and not isinstance(held, ast.Call):
                if self.repo.library(held, scope).split(".")[0] not in _QUIET:
                    return True
            elif isinstance(node, ast.Call) and not round_it:
                library, name = self._where(node.func, scope)
                own = library == "builtins" and hasattr(builtins, name) and name not in _ASKS
                if not (own or library.split(".")[0] in _QUIET or name in _THROUGH | _KEEPS):
                    return True
        return False


def _sets(node: ast.AST) -> Iterator[tuple[str, ast.AST, bool]]:
    """Each name a statement sets, what it is set to, and whether that is all it does."""
    rows: list[tuple] = []
    if isinstance(node, ast.Assign):
        rows = [(t, node.value) for t in node.targets]
    elif isinstance(node, (ast.AnnAssign, ast.AugAssign)) and node.value is not None:
        rows = [(node.target, node.value)]
    elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
        rows = [(node.target, node.iter)]
    elif isinstance(node, ast.NamedExpr):
        rows = [(node.target, node.value)]
    elif isinstance(node, ast.withitem) and node.optional_vars is not None:
        rows = [(node.optional_vars, node.context_expr)]
    elif isinstance(node, ast.Call) and getattr(node.func, "attr", "") in _KEEPS:
        rows = [(node.func.value, e) for e in node.args]
    passes = isinstance(node, (ast.Assign, ast.AnnAssign)) or _adds(node)
    for target, value in rows:
        if isinstance(target, ast.Name):
            yield target.id, value, passes
        else:
            yield from ((n.id, value, False) for n in ast.walk(target) if isinstance(n, ast.Name))


def _adds(node: ast.AST) -> bool:
    """`line += more`."""
    return (
        isinstance(node, ast.AugAssign)
        and isinstance(node.op, ast.Add)
        and isinstance(node.target, ast.Name)
    )


def _names(e: ast.AST | None) -> list[ast.Name]:
    """The names an expression does nothing with but put into a text or a list: an f-string, `+`,
    `%`, `.format(...)`, a `Template`."""
    parts: list = []
    if isinstance(e, ast.Name):
        return [e]
    if isinstance(e, ast.JoinedStr):
        held = [v for v in e.values if isinstance(v, ast.FormattedValue)]
        parts = [v.value for v in held if v.conversion == -1 and v.format_spec is None]
    elif isinstance(e, (ast.List, ast.Tuple)):
        parts = e.elts
    elif isinstance(e, ast.Dict):
        parts = e.values
    elif isinstance(e, ast.Call) and isinstance(e.func, ast.Attribute):
        on = e.func.value
        made = isinstance(on, ast.Call) and _dotted(on).split(".")[-1] == "Template"
        fills = e.func.attr in ("substitute", "safe_substitute") and made
        cut = _CUTS.search(said(on))
        if fills or (e.func.attr == "format" and not isinstance(on, ast.Call) and not cut):
            parts = [on, *e.args, *(k.value for k in e.keywords)]
    while isinstance(e, ast.BinOp) and isinstance(e.op, (ast.Add, ast.Mod)):
        parts.append(e.right)
        e = e.left
        if not isinstance(e, ast.BinOp):
            parts.append(e)
    return [n for p in parts for n in _names(p)]


def _shell_line(items: list) -> tuple[str, ast.AST | None]:
    """In a program's words, the line a shell is given, `["sh", "-c", line]`, or psql its SQL."""
    program = ""
    for i, item in enumerate(items):
        word = said(item)
        if program and LINE_FLAG.fullmatch(word):
            line = items[i + 1] if i + 1 < len(items) else None
            return (SQL if program == "psql" else SHELL), line
        name = word.rsplit("/", 1)[-1].removesuffix(".exe")
        if name in SHELLS or name == "psql":
            program = name
    return SHELL, None


def read(repo: Repo, tool, add: Callable) -> None:
    """Each flag in the function that runs a tool, as `add(rule, file, line, says, red)`."""
    _Read(repo, tool, add).read()
