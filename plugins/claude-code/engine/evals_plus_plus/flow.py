"""Where a Python tool's arguments go, and whether anything reads them on the way.

An argument is text the model writes. This follows it through the tool's own code, and through the
functions of the repo it is handed to, until it reaches a shell, eval or SQL text. There it is red
when no condition, match, try, loop filter, lookup, validator or stricter type has read it, and
orange when one has: whether that check is enough is for a person to say. Fixed text, a value from
a list the code spells out, a number and a bound SQL value are no flag.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterable
from typing import NamedTuple

from evals_plus_plus.source import Repo, Scope, Settled, kw, operands, pairs, quoted, said
from evals_plus_plus.suites import _dotted

SHELL_WHY = "puts an argument the model writes into a shell command"
EVAL_WHY = "runs an argument the model writes as Python code"
SQL_WHY = "puts an argument the model writes into SQL text"
WHOLE_WHY = "runs a whole SQL statement the model writes"
CHECKED = "a check is there, look whether it is enough"

# The places the text must not reach.

_SHELL = re.compile(
    r"^(os\.(system|popen)|subprocess\.(getoutput|getstatusoutput)|commands\.getoutput"
    r"|asyncio(\.subprocess)?\.create_subprocess_shell)$"
)
_PROCESS = re.compile(
    r"^(subprocess\.(run|call|check_call|check_output|Popen)|pty\.spawn"
    r"|(asyncio(\.subprocess)?|anyio|trio)\.(create_subprocess_exec|run_process|open_process)"
    r"|os\.(exec|spawn)[lv]p?e?)$"
)
_EVAL = re.compile(r"^(builtins\.)?(eval|exec)$")
_SHELLS = {"sh", "bash", "zsh", "dash", "ksh", "cmd", "cmd.exe", "powershell", "pwsh"}
_SHELL_FLAGS = {"-c", "-lc", "-ic", "/c", "/C", "/k", "-Command", "-command"}
# Methods that take SQL and little else, and ones a search or a table library has too.
_SQL_ONLY = {
    *("execute", "executemany", "executescript", "execute_sql", "read_sql", "read_sql_query"),
    *("fetchrow", "fetchval", "fetch_all", "fetch_one", "exec_driver_sql", "execute_query"),
}
_SQL_METHODS = {*_SQL_ONLY, "fetch", "query", "raw", "sql", "run", "exec", "run_query", "scalars"}
_STATEMENTS = {
    *("select", "insert", "update", "delete", "with", "create", "drop", "alter", "truncate"),
    *("replace", "pragma", "merge", "call", "exec", "execute", "explain", "describe", "show"),
    *("set", "grant", "revoke", "copy", "attach", "vacuum", "analyze", "values", "use", "load"),
}
_FIRST_WORD = re.compile(r"[\s(;]*(?:--[^\n]*\n[\s(;]*)*([A-Za-z]+)(?=[\s(*;]|$)")
_COLUMN = r"[\w.\"`*{}]+(?:\([^()]{0,80}\))?(?:\s+as\s+\w+)?"
_TABLE = r"[\w.\"`\[\]{}:%$]*"
# Text that can only be SQL, for a call that may take plain words as well: in capitals, or with
# the marks a sentence has not.
_SURE_SQL = re.compile(
    r"\bSELECT\s[^;]{0,2000}?\sFROM\s|\bUPDATE\s[^;]{0,300}?\sSET\s"
    r"|\b(?:DELETE\s+FROM|INSERT\s+INTO|ORDER\s+BY|GROUP\s+BY"
    r"|(?:DROP|CREATE|ALTER|TRUNCATE)\s+(?:TABLE|VIEW|INDEX|DATABASE|SCHEMA))\b"
    rf"|(?i:\bselect\s+(?:\*|{_COLUMN}\s*,[^;]{{0,2000}}?)\s*from\b"
    rf"|\binsert\s+into\s+{_TABLE}\s*(?:\(|values\b|select\b)"
    rf"|\bupdate\s+{_TABLE}\s+set\s+{_TABLE}\s*="
    rf"|\bwhere\s+{_TABLE}\s*(?:[=<>]|!=|like\s|in\s*\(|is\s+(?:not\s+)?null\b|between\s)"
    r"|\bpragma\s+\w+)"
)
# Text that goes on with a statement whose start is not known, for a database's own call.
_LIKELY_SQL = re.compile(
    r"\bselect\b[^;]{0,2000}?\bfrom\b|\binsert\s+into\b|\bdelete\s+from\b|\bwhere\b|\bvalues\s*\("
    r"|\border\s+by\b|\blimit\b|\b(?:drop|create|alter|truncate)\s+(?:table|view|index|schema)\b",
    re.IGNORECASE,
)
_DATABASE = re.compile(r"cur(sor)?$|conn(ection)?$|db$|database$|session$|engine$|pool$|sql\w*$")
_NO_DATABASE = re.compile(
    r"index|vector|search|chat|agent|graph|kb|retriev|llm|assistant|collection|rag|memory"
    r"|knowledge|docs|query_?engine|store$"
)
_DB_LIBRARY = re.compile(
    r"^(sqlite3|aiosqlite|psycopg2?|psycopg_pool|asyncpg|duckdb|pymysql|aiomysql|mysql|MySQLdb"
    r"|pyodbc|sqlalchemy|sqlmodel|snowflake|clickhouse_\w+|databricks|oracledb|cx_Oracle|pymssql"
    r"|django\.db|pyspark|google\.cloud\.bigquery|databases|records|trino)\b|\.SQLDatabase\b"
)
_OTHER_LIBRARY = re.compile(
    r"^(neo4j|llama_index|chromadb|pinecone|qdrant|elasticsearch|opensearch|weaviate|pymilvus"
    r"|lancedb|langchain|haystack)"
)

# What a call gives back, by its last name.

# Methods that give back the text, or a part of it, they are called on.
_TEXT_METHODS = {
    *("strip", "lstrip", "rstrip", "lower", "upper", "title", "capitalize", "casefold", "split"),
    *("rsplit", "splitlines", "removeprefix", "removesuffix", "encode", "decode", "expandtabs"),
    *("copy", "items", "values", "model_dump", "dict", "partition", "rpartition", "resolve"),
    *("expanduser", "absolute", "as_posix", "getvalue", "model_dump_json", "json", "center"),
    *("ljust", "rjust", "zfill", "swapcase", "format", "format_map", "group", "groups", "keys"),
    *("joinpath", "with_suffix", "with_name", "asdict", "_asdict", "tolist", "union"),
}
_SAME = {"strip", "lstrip", "rstrip", "lower", "upper", "casefold"}
# Methods that put their arguments into the text they are called on.
_FILLS = {"format", "format_map", "join", "substitute", "safe_substitute", "render", "joinpath"}
_TEXT_CALLS = {
    *("str", "repr", "ascii", "bytes", "bytearray", "list", "tuple", "dict", "set", "frozenset"),
    *("sorted", "reversed", "next", "iter", "enumerate", "zip", "min", "max", "vars", "format"),
    *("text", "Path", "PurePath", "Template", "from_string", "dumps", "loads", "dedent"),
    *("deepcopy", "asdict", "compile", "SQL", "b64decode", "unquote", "unescape", "indent"),
    *("cast", "Command", "StringIO", "TextClause", "fromkeys", "chain", "from_iterable"),
}
# Methods that keep their argument in what they are called on.
_KEEPS = {
    *("append", "extend", "insert", "add", "update", "write", "appendleft", "writelines"),
    *("setdefault", "extendleft"),
}
# Functions whose answer is a number, a yes or no, or a thing of its own: never the text.
_NO_TEXT = {
    *("len", "bool", "hash", "ord", "any", "all", "sum", "abs", "round", "isinstance", "open"),
    *("print", "hasattr", "callable", "range", "id", "type", "issubclass", "input"),
}
_NO_TEXT_FROM = re.compile(
    r"^(hashlib|requests|httpx|aiohttp|urllib\.request|time|random|secrets|uuid|logging|math"
    r"|os\.path\.(exists|is\w+|get\w+)|os\.(getenv|environ|listdir|stat)|shutil|zlib|hmac"
    r"|literal_eval|ast\.literal_eval|sqlalchemy\.(bindparam|column|select|insert|update|delete))\b"
)
# What makes a text safe to put where it goes, so that nothing of it is left to follow.
_QUOTES = re.compile(
    r"^((shlex|pipes)\.quote|shlex\.join|subprocess\.list2cmdline|psycopg2?\.sql\.(Identifier"
    r"|Literal|Placeholder)|sqlalchemy(\.\w+)*\.quoted_name)$"
)
# A call that raises on any text but a number, a date, an address or an id.
_PARSES = {
    *("int", "float", "complex", "UUID", "Decimal", "Fraction", "fromisoformat", "strptime"),
    *("ip_address", "ip_network", "IPv4Address", "IPv6Address"),
}
_CHECK = re.compile(
    r"valid|check|allow|safe|guard|sanit|ensure|verif|assert|confirm|approv|permit|deny|denied"
    r"|forbid|block|danger|malicious|banned|polic|enforce|authori|reject|clean|escape",
    re.IGNORECASE,
)
# A call on a line of its own that only tells or keeps what it is given. Any other such call has
# nothing to give but a refusal.
_TELLS = re.compile(
    r"log|print|trace|record|notif|emit|send|write|sav|stor|append|add|push|publish|track|audit"
    r"|progress|status|display|show|echo|updat|set|debug|info|warn|error|exception|critical|put"
    r"|report|event|span|metric|count|incr|sleep|open|close|run|exec|start|creat|insert|mkdir",
    re.IGNORECASE,
)

# Types.

_PLAIN_TYPES = {
    *("int", "float", "bool", "complex", "None", "NoneType", "date", "datetime", "time", "UUID"),
    *("timedelta", "UUID1", "UUID3", "UUID4", "UUID5", "Decimal", "Fraction", "PositiveInt"),
    *("NegativeInt", "NonNegativeInt", "NonPositiveInt", "PositiveFloat", "NegativeFloat"),
    *("NonNegativeFloat", "StrictInt", "StrictFloat", "StrictBool", "conint", "confloat"),
    *("condecimal", "conbool", "IPv4Address", "IPv6Address", "AwareDatetime", "NaiveDatetime"),
    *("PastDate", "FutureDate", "PastDatetime", "FutureDatetime", "FiniteFloat", "ByteSize"),
}
_FREE_TYPES = {
    *("str", "Any", "object", "Text", "AnyStr", "bytes", "LiteralString", "StrictStr", "Path"),
    *("BaseModel", "TypedDict", "SecretStr", "JsonValue", "Json", "dict", "Dict", "list", "List"),
    *("tuple", "Tuple", "set", "Set", "Mapping", "Sequence", "Iterable", "TypeVar", "Callable"),
    *("PurePath", "bytearray", "frozenset", "MutableMapping", "Hashable", "NamedTuple"),
}
_HOLDERS = {
    *("Optional", "Union", "list", "List", "tuple", "Tuple", "Sequence", "Iterable", "set", "Set"),
    *("frozenset", "FrozenSet", "dict", "Dict", "Mapping", "Final", "Required", "NotRequired"),
    *("ReadOnly", "Collection", "MutableMapping", "ClassVar", "conlist", "Unpack"),
}
# A pattern, held at both ends, that lets no quote, space or sign through.
TIGHT = re.compile(
    r"\^(?:(?:\[(?:[\w.:-]|\\[dw])+\]|\\[dw]|[\w:-])(?:[+*?]|\{\d+(?:,\d*)?\})?)+(?:\$|\\[zZ])"
)
_LIMITS = ("pattern", "regex", "max_length", "to_lower", "to_upper")
_VALIDATORS = {"field_validator", "validator", "model_validator", "root_validator"}
# What a library hands a tool itself: the model never writes it.
_GIVEN_TYPES = re.compile(
    r"RunContext|ToolContext|ToolRuntime|Injected|RunnableConfig|CallbackManager|InMemoryStore"
)
_GIVEN_NAMES = {"ctx", "context", "config", "run_manager", "callbacks", "runtime", "wrapper"}
PLAIN, LIMITED, FREE = 0, 1, 2

GAP = "{}"
MAX_TEXT, MAX_DEPTH = 4000, 12
_NONE: frozenset = frozenset()


class Val(NamedTuple):
    """What is known of a value: the arguments whose text it holds, the ones it was worked out
    from, its own words with a GAP for each part not known, whether it is a dict whose keys the
    code wrote, its class in this repo, and whether it is an argument just as it was given."""

    roots: frozenset = _NONE
    about: frozenset = _NONE
    text: str = GAP
    own: bool = False
    kind: Settled | None = None
    exact: bool = False

    def of(self) -> frozenset:
        """Every argument that reading this value reads."""
        return self.about | frozenset(r.lstrip("?") for r in self.roots)


NOTHING = Val()


def mix(vals: Iterable[Val], text: str | None = None, sep: str = "\n") -> Val:
    """Several values as one: any of them, or all put together."""
    vals = list(vals)
    if len(vals) == 1 and text is None:
        return vals[0]
    if text is None:
        text = sep.join(dict.fromkeys(v.text for v in vals) if sep == "\n" else map(_text, vals))
    kind = vals[0].kind if vals and all(v.kind == vals[0].kind for v in vals) else None
    return Val(
        _NONE.union(*[v.roots for v in vals]),
        _NONE.union(*[v.about for v in vals]),
        text[:MAX_TEXT],
        bool(vals) and all(v.own for v in vals),
        kind,
        bool(vals) and all(v.exact for v in vals),
    )


def _text(v: Val) -> str:
    return v.text


def _touch(a: str, b: str) -> bool:
    """Whether two roots are the same argument, or one is a part of the other."""
    return a == b or a.startswith(b + ".") or b.startswith(a + ".")


class _Env:
    """What is known at one point of a function: what each name holds, the arguments something has
    read, and the ones known to be a value the code spells out."""

    __slots__ = ("fixed", "names", "read")

    def __init__(self, names: dict | None = None, read: Iterable = (), fixed: Iterable = ()):
        self.names, self.read, self.fixed = dict(names or {}), set(read), set(fixed)

    def copy(self) -> _Env:
        return _Env(self.names, self.read, self.fixed)

    def become(self, sides: list[_Env]) -> None:
        """One of several ways here: what any of them holds or has read, and what all proved."""
        if not sides:
            return
        names: dict[str, list] = {}
        for side in sides:
            for name, v in side.names.items():
                names.setdefault(name, []).append(v)
        self.names = {n: vs[0] if len(vs) == 1 else mix(vs) for n, vs in names.items()}
        self.read = set().union(*[s.read for s in sides])
        self.fixed = set(sides[0].fixed).intersection(*[s.fixed for s in sides])

    def prove(self, proofs: dict) -> None:
        """Each name or argument in `proofs` is now a value the code spells out."""
        for name, v in proofs.items():
            if name in self.names:
                self.names[name] = Val(about=v.of())
            if v.exact:
                self.fixed |= v.roots

    def live(self, v: Val) -> Val:
        """A value without the arguments that are proved by now."""
        if not v.roots or not self.fixed:
            return v
        left = frozenset(r for r in v.roots if not any(_under(r, f) for f in self.fixed))
        return v if left == v.roots else v._replace(roots=left, about=v.of())


def _under(root: str, fixed: str) -> bool:
    root = root.lstrip("?")
    return root == fixed or root.startswith(fixed + ".")


class Flow:
    """Follows what the model writes through each tool. `add(rule, file, line, who, why,
    checked)` gets what it finds."""

    def __init__(self, repo: Repo, add):
        self.repo, self.add = repo, add
        self.who, self.loop, self.depth, self.trying, self.nested = "", False, 0, 0, 0
        self.memo: dict = {}
        self.kinds: dict[int, int] = {}
        self.types: dict[int, tuple] = {}  # each annotation read, kept so that its id stays its own
        self.texts: dict[int, Val] = {}
        self.given: dict[str, int] = {}  # the types a JSON schema gives a hand-made loop
        self.returns: list[tuple] = []
        self.breaks: list[_Env] = []
        self.done: set[int] = set()

    # Where to start.

    def tool(self, tool, scope: Scope, fn: ast.AST) -> None:
        """One tool's function: each argument the model fills in with text."""
        self.who, self.loop, self.given = tool.name, False, {}
        self.done.add(id(fn))
        self._schema(tool.schema)
        env, a = _Env(), fn.args
        loose = tool.library in ("OpenAI SDK", "Anthropic SDK")  # nothing holds the model to types
        for i, p in enumerate([*a.posonlyargs, *a.args, *a.kwonlyargs, a.vararg, a.kwarg]):
            if p is None or (i == 0 and p.arg in ("self", "cls")):
                continue
            if p.annotation is not None and _GIVEN_TYPES.search(ast.dump(p.annotation)):
                continue
            if p.annotation is None and p.arg in _GIVEN_NAMES and p.arg not in self.given:
                continue
            kind = self.kind(p.annotation, scope)
            kind = max(kind, LIMITED) if loose else kind
            kind = min(kind, self.given.get(p.arg, FREE))
            if kind:
                held = self._class(p.annotation, scope)
                env.names[p.arg] = Val(frozenset([p.arg]), kind=held, exact=True)
            if kind == LIMITED or tool.guarded or self._watched(fn):
                env.read.add(p.arg)
        if env.names:
            self._body(fn, scope, env)

    def by_hand(self, name: str, scope: Scope, fn: ast.AST, schemas: list) -> None:
        """A hand-made loop: what the model wrote comes from the tool call it reads."""
        if id(fn) in self.done:
            return
        self.who, self.loop, self.given = name, True, {}
        for schema in schemas:
            self._schema(schema)
        self._body(fn, scope, _Env())

    def _schema(self, schema: tuple | None) -> None:
        """The types a class or a JSON schema apart from the function gives its arguments."""
        if schema is None:
            return
        scope, node, strict = schema
        rows: dict[str, int] = {}
        if isinstance(node, ast.ClassDef):
            holder = scope.module.scopes[node]
            rows = {name: self._field(holder, name) for name in _fields(self.repo, holder)}
        else:
            held = pairs(node).get("properties")
            for name, part in pairs(held).items() if isinstance(held, ast.Dict) else []:
                rows[name] = _json_kind(part, strict)
        for name, kind in rows.items():
            self.given[name] = max(kind, self.given.get(name, PLAIN))

    def _watched(self, fn: ast.AST) -> bool:
        """Whether a decorator of the function speaks of a check."""
        named = (_dotted(d).split(".")[-1] for d in getattr(fn, "decorator_list", []))
        return any(_CHECK.search(n) for n in named)

    def _body(self, fn: ast.AST, scope: Scope, env: _Env) -> tuple[Val, _Env]:
        """Reads a function's body; what it gives back, and what is known once it has."""
        kept = self.returns, self.breaks, self.trying, self.nested
        self.returns, self.breaks, self.trying, self.nested = [], [], 0, 0
        try:
            if isinstance(fn, ast.Lambda):
                self.returns.append((self.ev(fn.body, env, scope), env))
            elif not self.block(fn.body, env, scope):
                self.returns.append((NOTHING, env))
            ends = self.returns
        finally:
            self.returns, self.breaks, self.trying, self.nested = kept
        out = _Env()
        out.become([e for _, e in ends])
        vals = [v for v, _ in ends if v is not NOTHING]
        return (mix(vals) if vals else NOTHING), out

    # Types: whether one leaves room for free text.

    def _class(self, node: ast.AST | None, scope: Scope) -> Settled | None:
        """The class of this repo an annotation names."""
        node = quoted(node) or node
        if isinstance(node, ast.Subscript):
            name = _dotted(node.value).split(".")[-1]
            parts = node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice]
            holds = name in ("Annotated", "Optional", "Unpack") and parts
            return self._class(parts[0], scope) if holds else None
        if isinstance(node, ast.BinOp):
            return next(filter(None, (self._class(o, scope) for o in operands(node))), None)
        if not isinstance(node, (ast.Name, ast.Attribute)):
            return None
        found = self.repo.settle(node, scope)
        return found if found.kind == "class" else None

    def kind(self, node: ast.AST | None, scope: Scope, hops: int = 0) -> int:
        """PLAIN for a type with no room for free text: a number, a date, an id, a choice from a
        fixed list, or only those. LIMITED for one that something checks. FREE for the rest."""
        if node is None or hops > 10:
            return FREE
        if id(node) not in self.types:
            self.types[id(node)] = (node, FREE)  # a type made of itself
            self.types[id(node)] = (node, self._type(node, scope, hops))
        return self.types[id(node)][1]

    def _type(self, node: ast.AST, scope: Scope, hops: int) -> int:
        if isinstance(node, ast.Constant):
            inner = quoted(node)
            if inner is not None:
                return self.kind(inner, scope, hops + 1)
            return PLAIN if node.value is None or node.value is ... else FREE
        if isinstance(node, ast.BinOp):
            return max(self.kind(k, scope, hops + 1) for k in operands(node))
        if isinstance(node, ast.Call):
            return self._called_type(node, scope, hops)
        if isinstance(node, ast.Subscript):
            name = _dotted(node.value).split(".")[-1]
            parts = node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice]
            if name == "Literal":
                return PLAIN
            if name == "Annotated" and parts:
                return self._limited(self.kind(parts[0], scope, hops + 1), parts[1:], scope)
            if name in _HOLDERS:
                return max((self.kind(p, scope, hops + 1) for p in parts), default=FREE)
            return FREE
        if not isinstance(node, (ast.Name, ast.Attribute)):
            return FREE
        found = self.repo.settle(node, scope)
        if found.whole is not None:
            return self.kind(*found.whole, hops + 1)
        if found.kind == "class":
            return self._class_kind(found)
        if found.kind == "value" and not isinstance(found.value, (ast.Name, ast.Attribute)):
            return self.kind(found.value, found.scope, hops + 1)
        name = (found.value if found.kind == "outside" else _dotted(node)).split(".")[-1]
        if found.kind not in ("outside", "unknown") or name in _FREE_TYPES:
            return FREE
        return PLAIN if name in _PLAIN_TYPES else LIMITED

    def _called_type(self, node: ast.Call, scope: Scope, hops: int) -> int:
        """conint(ge=1), constr(pattern=...), NewType("OrderId", int), Enum("Color", "a b")."""
        name = _dotted(node).split(".")[-1]
        if name in ("NewType", "TypeAliasType") and len(node.args) == 2:
            return self.kind(node.args[1], scope, hops + 1)
        if name in _PLAIN_TYPES or name.endswith("Enum"):
            return PLAIN
        return self._limited(FREE, [node], scope) if name in ("constr", "Field") else FREE

    def _limited(self, kind: int, by: list, scope: Scope) -> int:
        """A type with what Annotated or Field says beside it."""
        for part in by:
            made = self.repo.settle(part, scope).value
            if kind != FREE or not isinstance(made, ast.Call):
                continue
            pattern = self.repo.string(kw(made, "pattern", "regex"), scope)
            if pattern is not None and len(pattern) < 200 and TIGHT.fullmatch(pattern):
                return PLAIN
            if "Validator" in _dotted(made) or kw(made, *_LIMITS) is not None:
                kind = LIMITED
        return kind

    def _class_kind(self, found: Settled) -> int:
        key = id(found.value)
        if key not in self.kinds:
            self.kinds[key] = FREE  # a class that holds itself
            holder = found.scope.module.scopes[found.value]
            line = self.repo.lineage(holder)
            fields = _fields(self.repo, holder)
            if any(_dotted(b).split(".")[-1].endswith("Enum") for c in line for b in c.node.bases):
                self.kinds[key] = PLAIN
            elif fields:
                self.kinds[key] = max(self._field(holder, name) for name in fields)
        return self.kinds[key]

    def _field(self, holder: Scope, name: str) -> int:
        """The kind of one field of a class: its type, its Field(...) and its validators."""
        found = _fields(self.repo, holder).get(name)
        if found is None:
            return FREE
        node, value, at = found
        kind = self.kind(node, at)
        if isinstance(value, ast.Call):
            kind = self._limited(kind, [value], at)
        if kind == FREE and self._validated(holder, name):
            return LIMITED
        return kind

    def _validated(self, holder: Scope, name: str) -> bool:
        """Whether a class has a validator for a field, or for the whole of it."""
        for at in self.repo.lineage(holder):
            for s in at.node.body:
                if not isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                if s.name in ("__post_init__", "model_post_init"):
                    return True
                for dec in s.decorator_list:
                    if _dotted(dec).split(".")[-1] in _VALIDATORS:
                        names = [said(a) for a in dec.args] if isinstance(dec, ast.Call) else []
                        if not any(names) or name in names or "*" in names:
                            return True
        return False

    # Statements. Each says whether it leaves: nothing after it in its block is reached.

    def block(self, body: list, env: _Env, scope: Scope) -> bool:
        return any(self._stmt(s, env, scope) for s in body)

    def _stmt(self, s: ast.stmt, env: _Env, scope: Scope) -> bool:
        self.repo.clock.check()
        if isinstance(s, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            self._assign(s, env, scope)
        elif isinstance(s, ast.Expr):
            self.ev(s.value, env, scope, alone=True)
            return _dotted(s.value) in ("sys.exit", "exit", "quit", "os._exit")
        elif isinstance(s, ast.Return):
            v = self.ev(s.value, env, scope) if s.value is not None else NOTHING
            self.returns.append((v, env.copy()))
            return True
        elif isinstance(s, ast.If):
            return self._if(s, env, scope)
        elif isinstance(s, (ast.For, ast.AsyncFor, ast.While)):
            self._loop(s, env, scope)
        elif isinstance(s, (ast.With, ast.AsyncWith)):
            for item in s.items:
                v = self.ev(item.context_expr, env, scope)
                if item.optional_vars is not None:
                    self._set(item.optional_vars, v, env, scope)
            return self.block(s.body, env, scope)
        elif isinstance(s, ast.Try) or type(s).__name__ == "TryStar":
            return self._try(s, env, scope)
        elif type(s).__name__ == "Match":
            return self._match(s, env, scope)
        elif isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef)):
            # Read where it is, for one that is handed on; and again where it is called.
            if env.names and scope is not scope.module.top:
                self._body(s, scope.module.scopes[s], self._inner(s, env, {}))
        elif isinstance(s, ast.Assert):
            env.prove(self.ask(s.test, env, scope)[0])
        elif isinstance(s, (ast.Break, ast.Continue)):
            self.breaks.append(env.copy())
            return True
        elif not isinstance(s, ast.ClassDef):
            for child in ast.iter_child_nodes(s):
                if isinstance(child, ast.expr):
                    self.ev(child, env, scope)
            return isinstance(s, ast.Raise)
        return False

    def _if(self, s: ast.If, env: _Env, scope: Scope) -> bool:
        after = []
        while True:  # each `elif` in a row, however many there are
            holds, fails = self.ask(s.test, env, scope)
            yes = env.copy()
            yes.prove(holds)
            env.prove(fails)
            if not self.block(s.body, yes, scope):
                after.append(yes)
            if len(s.orelse) != 1 or not isinstance(s.orelse[0], ast.If):
                break
            s = s.orelse[0]
        if not self.block(s.orelse, env, scope):
            after.append(env.copy())
        env.become(after)
        return not after

    def _loop(self, s: ast.stmt, env: _Env, scope: Scope) -> None:
        over = None if isinstance(s, ast.While) else self.ev(s.iter, env, scope)
        # A name set late in a loop is read early the next time round. Loops deep inside others
        # are read once, so the work stays in step with the code.
        self.nested += 1
        for _ in range(2 if self.nested <= 3 else 1):
            inner, kept = env.copy(), self.breaks
            self.breaks = []
            if over is None:
                inner.prove(self.ask(s.test, inner, scope)[0])
            else:
                self._each(s.target, s.iter, over, inner, scope)
            self.block(s.body, inner, scope)
            env.become([env, inner, *self.breaks])
            self.breaks = kept
        self.nested -= 1
        self.block(s.orelse, env, scope)

    def _try(self, s: ast.Try, env: _Env, scope: Scope) -> bool:
        before = env.copy()
        self.trying += bool(s.handlers)
        left = self.block(s.body, env, scope)
        self.trying -= bool(s.handlers)
        sides = []
        for h in s.handlers:
            side = before.copy()
            side.become([side, env])
            if not self.block(h.body, side, scope):
                sides.append(side)
        if not left:
            left = self.block(s.orelse, env, scope)
        if not left:
            sides.append(env.copy())
        env.become(sides)
        return self.block(s.finalbody, env, scope) or not sides

    def _match(self, s: ast.AST, env: _Env, scope: Scope) -> bool:
        v = self.ev(s.subject, env, scope)
        env.read |= v.of()
        sides, every = [], False
        for case in s.cases:
            side, p = env.copy(), case.pattern
            if _fixed_pattern(p):
                side.prove(self._proof(s.subject, v))
            for n in ast.walk(p):
                name = getattr(n, "name", None) or getattr(n, "rest", None)
                if isinstance(name, str):
                    side.names[name] = v._replace(exact=False)
            if case.guard is not None:
                side.prove(self.ask(case.guard, side, scope)[0])
            every = every or (getattr(p, "pattern", 0) is None and case.guard is None)
            if not self.block(case.body, side, scope):
                sides.append(side)
        if not every:
            sides.append(env.copy())
        env.become(sides)
        return not sides

    def _assign(self, s: ast.stmt, env: _Env, scope: Scope) -> None:
        if s.value is None:
            return
        v = self.ev(s.value, env, scope)
        if isinstance(s, ast.AugAssign):
            old = self.ev(s.target, env, scope)
            text = old.text + v.text if isinstance(s.op, ast.Add) else old.text
            self._set(s.target, mix([old, v], text)._replace(exact=False), env, scope)
            return
        for target in s.targets if isinstance(s, ast.Assign) else [s.target]:
            if (
                isinstance(target, (ast.Tuple, ast.List))
                and isinstance(s.value, (ast.Tuple, ast.List))
                and len(target.elts) == len(s.value.elts)
            ):
                vals = [self.ev(e, env, scope) for e in s.value.elts]
                for i, one in enumerate(vals[: len(target.elts)]):
                    self._set(target.elts[i], one, env, scope)
                continue
            self._set(target, v, env, scope)

    def _set(self, target: ast.AST, v: Val, env: _Env, scope: Scope) -> None:
        if isinstance(target, (ast.Tuple, ast.List)):
            for t in target.elts:
                self._set(t, v._replace(exact=False, own=False, kind=None), env, scope)
        elif isinstance(target, ast.Starred):
            self._set(target.value, v, env, scope)
        elif isinstance(target, ast.Subscript):
            name, key = _dotted(target.value), self.ev(target.slice, env, scope)
            if name:
                old = env.names.get(name, Val(own=True))
                new = mix([old, v._replace(own=True), Val(key.roots, own=not key.roots)], old.text)
                env.names[name] = new._replace(exact=False)
        else:
            name = _dotted(target)
            if name:
                for held in [n for n in env.names if n.startswith(name + ".")]:
                    del env.names[held]
                env.names[name] = v

    def _each(self, target: ast.AST, node: ast.AST, over: Val, env: _Env, scope: Scope) -> None:
        """The names a loop sets. A dict the code wrote gives its own keys, and only its values
        may hold what the model wrote."""
        one = over._replace(exact=False, own=False, kind=None)
        part = node.func.attr if isinstance(node, ast.Call) and _is_method(node) else ""
        if over.own and part not in ("items", "values"):
            one = Val(about=over.of())
        elif over.own and part == "items" and len(getattr(target, "elts", [])) == 2:
            self._set(target.elts[0], Val(about=over.of()), env, scope)
            target = target.elts[1]
        elif (
            isinstance(node, ast.Call)
            and _dotted(node) == "enumerate"
            and len(getattr(target, "elts", [])) == 2
        ):
            self._set(target.elts[0], NOTHING, env, scope)
            target = target.elts[1]
        self._set(target, one, env, scope)

    # Tests. Each reads what is in it, and may prove a name to be a value the code spells out.

    def ask(self, e: ast.AST, env: _Env, scope: Scope) -> tuple[dict, dict]:
        """Reads a test. The names it proves when it holds, and when it does not."""
        if isinstance(e, ast.UnaryOp) and isinstance(e.op, ast.Not):
            yes, no = self.ask(e.operand, env, scope)
            return no, yes
        if isinstance(e, ast.BoolOp):
            inner, sides = env.copy(), []
            for part in e.values:
                sides.append(self.ask(part, inner, scope))
                inner.prove(sides[-1][isinstance(e.op, ast.Or)])
            env.read |= inner.read
            for name in inner.names.keys() - env.names.keys():
                env.names[name] = inner.names[name]
            each = [yes if isinstance(e.op, ast.And) else no for yes, no in sides]
            some = [no if isinstance(e.op, ast.And) else yes for yes, no in sides]
            both = {k: v for side in each for k, v in side.items()}
            same = {k: v for k, v in some[0].items() if all(k in side for side in some)}
            return (both, same) if isinstance(e.op, ast.And) else (same, both)
        v = self.ev(e, env, scope)
        env.read |= v.of()
        if isinstance(e, ast.Compare) and len(e.ops) == 1:
            op, right = e.ops[0], e.comparators[0]
            many = isinstance(op, (ast.In, ast.NotIn))
            if (many or isinstance(op, (ast.Eq, ast.NotEq))) and self._spelled(right, scope, many):
                proof = self._proof(e.left, self.ev(e.left, env, scope))
                return (proof, {}) if isinstance(op, (ast.In, ast.Eq)) else ({}, proof)
        if isinstance(e, ast.Call) and _dotted(e) == "isinstance" and len(e.args) == 2:
            kinds = e.args[1].elts if isinstance(e.args[1], ast.Tuple) else [e.args[1]]
            if all(self.kind(k, scope) == PLAIN for k in kinds):
                return self._proof(e.args[0], self.ev(e.args[0], env, scope)), {}
        return {}, {}

    def _proof(self, e: ast.AST, v: Val) -> dict:
        while isinstance(e, ast.Call) and _is_method(e) and e.func.attr in _SAME:
            e = e.func.value  # name.strip().lower() in ALLOWED
        e = e.target if isinstance(e, ast.NamedExpr) else e
        return {_dotted(e) or f"#{id(e)}": v} if v.roots else {}

    def _spelled(self, e: ast.AST, scope: Scope, many: bool, hops: int = 0) -> bool:
        """Whether the code writes out a value, or with `many` each item of a collection."""
        found = self.repo.settle(e, scope)
        node, scope = found.value, found.scope
        if isinstance(node, ast.Call) and hops < 4:
            tail = _dotted(node).split(".")[-1] or getattr(node.func, "attr", "")
            if tail in ("set", "frozenset", "tuple", "list", "sorted") and len(node.args) == 1:
                return self._spelled(node.args[0], scope, True, hops + 1)
            if tail in ("keys", "values", "split", "copy") and _is_method(node):
                return self._spelled(node.func.value, scope, True, hops + 1)
            return False
        if found.kind == "class":
            return self._class_kind(found) == PLAIN and _fields(self.repo, _held(found)) == {}
        if isinstance(node, ast.Constant):
            return found.kind == "value"
        if isinstance(node, ast.Attribute):  # Color.RED, Color.RED.value
            return self._of_enum(node, scope)
        if isinstance(node, ast.Dict):
            return bool(node.keys) and all(isinstance(k, ast.Constant) for k in node.keys)
        if isinstance(node, (ast.BinOp, ast.List, ast.Tuple, ast.Set)) and many and hops < 4:
            parts = operands(node) if isinstance(node, ast.BinOp) else node.elts
            return all(
                self._spelled(p.value if isinstance(p, ast.Starred) else p, scope, True, hops + 1)
                for p in parts
            )
        return False

    def _of_enum(self, node: ast.AST, scope: Scope) -> bool:
        while isinstance(node, ast.Attribute):
            found = self.repo.settle(node.value, scope)
            if found.kind == "class":
                return self._class_kind(found) == PLAIN
            node = node.value
        return False

    # Expressions.

    def ev(self, e: ast.AST | None, env: _Env, scope: Scope, alone: bool = False) -> Val:
        """What a value holds. Every call in it is looked at once, in order; `alone` is an
        expression on a line of its own."""
        self.repo.clock.check()
        if e is None or isinstance(e, ast.Constant):
            words = getattr(e, "value", None)
            return Val(text=words[:MAX_TEXT]) if isinstance(words, str) else NOTHING
        if isinstance(e, ast.Name):
            return env.live(env.names[e.id]) if e.id in env.names else self._elsewhere(e, scope)
        if isinstance(e, ast.Attribute):
            return self._part(e, e.value, e.attr, env, scope)
        if isinstance(e, ast.Subscript):
            return self._item(e, env, scope)
        if isinstance(e, ast.Call):
            return self._call(e, env, scope, alone)
        if isinstance(e, ast.JoinedStr):
            return mix([self.ev(v, env, scope) for v in e.values], sep="")._replace(exact=False)
        if isinstance(e, ast.FormattedValue):
            v = self.ev(e.value, env, scope)
            spec = e.format_spec.values if e.format_spec is not None else []
            if spec and said(spec[-1])[-1:] in ("d", "f", "x", "e", "%"):
                return Val(about=v.of())  # f"{n:d}" raises on text
            return v
        if isinstance(e, (ast.Await, ast.Starred)):
            return self.ev(e.value, env, scope, alone)
        if isinstance(e, ast.NamedExpr):
            v = self.ev(e.value, env, scope)
            self._set(e.target, v, env, scope)
            return v
        if isinstance(e, ast.BinOp):
            vals = [self.ev(v, env, scope) for v in operands(e)]
            text = "".join(map(_text, vals)) if isinstance(e.op, ast.Add) else vals[0].text
            return mix(vals, text)._replace(exact=False)
        if isinstance(e, ast.BoolOp):
            return self._either(e, env, scope)
        if isinstance(e, ast.IfExp):
            holds, fails = self.ask(e.test, env, scope)
            yes, no = env.copy(), env.copy()
            yes.prove(holds)
            no.prove(fails)
            out = mix([self.ev(e.body, yes, scope), self.ev(e.orelse, no, scope)])
            env.read |= yes.read | no.read
            return out
        if isinstance(e, (ast.List, ast.Tuple, ast.Set)):
            vals = [self.ev(v, env, scope) for v in e.elts]
            return mix(vals, sep=" ")._replace(exact=False, own=False, kind=None)
        if isinstance(e, ast.Dict):
            return self._dict(e, env, scope)
        if isinstance(e, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
            return self._comprehension(e, env, scope)
        if isinstance(e, ast.Lambda):
            self._body(e, scope.module.scopes.get(e, scope), self._inner(e, env, {}))
            return NOTHING
        if isinstance(e, (ast.Yield, ast.YieldFrom)):
            if e.value is not None:
                self.returns.append((self.ev(e.value, env, scope), env.copy()))
            return NOTHING
        # A comparison, a `not` or a slice: worked out from its parts, and none of their text.
        parts = [c for c in ast.iter_child_nodes(e) if isinstance(c, ast.expr)]
        return Val(about=_NONE.union(*[self.ev(c, env, scope).of() for c in parts]))

    def _elsewhere(self, e: ast.AST, scope: Scope) -> Val:
        """The text of a name set outside what is followed: a constant at the top of a file."""
        found = self.repo.settle(e, scope)
        node = found.value
        if found.kind != "value" or not isinstance(node, (ast.Constant, ast.JoinedStr, ast.BinOp)):
            return NOTHING
        if id(node) not in self.texts:
            self.texts[id(node)] = NOTHING
            self.texts[id(node)] = Val(text=self.ev(node, _Env(), found.scope).text)
        return self.texts[id(node)]

    def _either(self, e: ast.BoolOp, env: _Env, scope: Scope) -> Val:
        """`given or "ls"` is one of its values; `name in ALLOWED and run(name)` is a test."""
        inner, vals, last = env.copy(), [], isinstance(e.op, ast.Or)
        for part in e.values[:-1]:
            if not last or isinstance(part, (ast.Compare, ast.UnaryOp)):
                inner.prove(self.ask(part, inner, scope)[last])
                continue
            vals.append(self.ev(part, inner, scope))
            if not vals[-1].roots:  # is_fine(name) or stop()
                inner.read |= vals[-1].of()
        vals.append(self.ev(e.values[-1], inner, scope))
        env.read |= inner.read
        return mix(vals)._replace(exact=False)

    def _dict(self, e: ast.Dict, env: _Env, scope: Scope) -> Val:
        vals, own = [], True
        for i, value in enumerate(e.values):
            v = self.ev(value, env, scope)
            key = self.ev(e.keys[i], env, scope) if e.keys[i] is not None else None
            own = own and (v.own if key is None else not key.roots)
            vals += [v] if key is None else [v, key]
        return mix(vals, GAP)._replace(own=own, kind=None, exact=False)

    def _comprehension(self, e: ast.AST, env: _Env, scope: Scope) -> Val:
        inner = env.copy()
        scope = scope.module.scopes.get(e, scope)
        for gen in e.generators:
            self._each(gen.target, gen.iter, self.ev(gen.iter, inner, scope), inner, scope)
            for test in gen.ifs:
                inner.prove(self.ask(test, inner, scope)[0])
        if isinstance(e, ast.DictComp):
            key = self.ev(e.key, inner, scope)
            out = mix([key, self.ev(e.value, inner, scope)], GAP)._replace(own=not key.roots)
        else:
            out = self.ev(e.elt, inner, scope)._replace(own=False, kind=None)
        env.read |= inner.read
        return out._replace(exact=False)

    # A part of a value.

    def _part(self, e: ast.AST, on: ast.AST, name: str, env: _Env, scope: Scope) -> Val:
        """`order.note`, `args["note"]` and `args.get("note")`: a field, with its own type."""
        whole = _dotted(e)
        if whole in env.names:
            return env.live(env.names[whole])
        if self.loop and self._from_model(on, name, scope):
            return Val(frozenset(["input"]), exact=True)
        v = self.ev(on, env, scope)
        if not v.roots:
            return Val(about=v.about) if v.about else self._elsewhere(e, scope)
        roots = frozenset(r for r in v.roots if r[0] != "?")  # a part of an unknown thing
        kind, held = FREE, None
        if v.kind is not None:
            holder = _held(v.kind)
            kind = self._field(holder, name)
            field = _fields(self.repo, holder).get(name)
            held = self._class(field[0], field[2]) if field else None
        elif v.exact:
            kind = self.given.get(name, FREE)
        if v.exact and all(r.count(".") < 3 for r in roots):
            roots = frozenset(f"{r}.{name}" for r in roots)
        if kind == PLAIN:
            return Val(about=roots)
        if kind == LIMITED:
            env.read |= roots
        return env.live(Val(roots, v.about, kind=held, exact=v.exact))

    def _from_model(self, on: ast.AST, name: str, scope: Scope) -> bool:
        """Whether a hand-made loop reads a tool call's arguments here."""
        if name == "arguments":
            return True  # call.function.arguments, the JSON the model wrote
        if name == "input" and "tool_use" in scope.module.text:
            return isinstance(on, (ast.Name, ast.Subscript, ast.Attribute))
        return name in ("args", "input") and "call" in _dotted(on).lower()

    def _item(self, e: ast.Subscript, env: _Env, scope: Scope) -> Val:
        if said(e.slice):
            return self._part(e, e.value, e.slice.value, env, scope)
        v, key = self.ev(e.value, env, scope), self.ev(e.slice, env, scope)
        if not v.roots:  # COMMANDS[name]: what comes out is the code's own
            env.read |= key.of()
            return Val(about=v.about | key.of())
        roots = frozenset(r for r in v.roots if r[0] != "?")
        return Val(roots, v.about, v.text if isinstance(e.slice, ast.Slice) else GAP)

    # Calls.

    def _call(self, call: ast.Call, env: _Env, scope: Scope, alone: bool) -> Val:
        call, scope = self._unwrapped(call, scope)
        method = _is_method(call)
        on = self.ev(call.func.value, env, scope) if method else NOTHING
        args = [self.ev(a, env, scope) for a in call.args]
        named = [(k.arg, self.ev(k.value, env, scope)) for k in call.keywords]
        given = [*args, *[v for _, v in named]]
        about = _NONE.union(on.of(), *[v.of() for v in given])
        found = self.repo.settle(call.func, scope)
        origin = found.value if found.kind == "outside" else ""
        tail = origin.split(".")[-1] or getattr(call.func, "attr", "") or _dotted(call)
        if any(v.roots for v in given) and self._sink(
            call, found, origin, tail, args, dict(named), env, scope
        ):
            return Val(about=about)
        ours = self._ours(found, on, call)
        if ours is not None:
            return self._hand_on(*ours, call, on, args, named, env, scope)
        if not about:
            if method and tail in _FILLS:
                return Val(text=_filled(on, tail, args))
            text = on.text if method and tail in _TEXT_METHODS else GAP
            return Val(text=args[0].text if args and tail in _TEXT_CALLS else text)
        for i, a in enumerate(call.args[:-1]):  # to_thread(os.system, command)
            rest = [*args[i + 1 :], *[v for _, v in named]]
            if any(v.roots for v in rest) and self._runs(a, scope):
                inner = ast.Call(a, call.args[i + 1 :], call.keywords)
                return self._call(ast.copy_location(inner, call), env, scope, False)
        return self._answer(call, origin, tail, on, args, given, about, env, scope, alone)

    def _unwrapped(self, call: ast.Call, scope: Scope) -> tuple[ast.Call, Scope]:
        """`run(x)` after `run = partial(subprocess.run, shell=True)`, as the call it makes."""
        found = self.repo.settle(call.func, scope)
        made = found.value
        if found.kind != "value" or not isinstance(made, ast.Call) or not made.args:
            return call, scope
        origin = self.repo.origin(made.func, found.scope)
        if origin == "functools.partial":
            whole = [*made.args[1:], *call.args]
            inner = ast.Call(made.args[0], whole, [*made.keywords, *call.keywords])
        elif (
            _dotted(made) == "getattr" and len(made.args) > 1 and said(made.args[1]).isidentifier()
        ):
            func = ast.Attribute(made.args[0], said(made.args[1]), ast.Load())
            inner = ast.Call(ast.copy_location(func, call), call.args, call.keywords)
        else:
            return call, scope
        return ast.copy_location(inner, call), scope

    def _runs(self, e: ast.AST, scope: Scope) -> bool:
        """Whether an argument is itself a function to run: one here, or a shell's."""
        if not isinstance(e, (ast.Name, ast.Attribute)):
            return False
        found = self.repo.settle(e, scope)
        if found.kind == "outside":
            return any(p.search(found.value) for p in (_SHELL, _PROCESS, _EVAL))
        return found.kind == "def" or (found.kind == "unknown" and _dotted(e) in ("eval", "exec"))

    def _answer(
        self,
        call: ast.Call,
        origin: str,
        tail: str,
        on: Val,
        args: list[Val],
        given: list[Val],
        about: frozenset,
        env: _Env,
        scope: Scope,
        alone: bool,
    ) -> Val:
        """What a call of Python's own, or of a library, gives back and reads."""
        method, first = _is_method(call), args[0] if args else NOTHING
        plain = Val(about=about)
        if tail in _PARSES and args:
            env.prove(self._proof(call.args[0], first))
            return plain
        if _QUOTES.search(origin):
            return plain
        pattern = origin.startswith("re.") or (
            method and self.repo.library(call.func.value, scope).startswith("re.")
        )
        if pattern:
            env.read |= about
            return mix([NOTHING, *given])._replace(exact=False)
        if tail in ("get", "pop", "setdefault") and method and args:
            if on.roots and said(call.args[0]):
                got = self._part(call, call.func.value, said(call.args[0]), env, scope)
            else:  # ALIASES.get(name, name)
                env.read |= first.of()
                got = on if on.roots else plain
            return mix([got, *args[1:]])._replace(exact=got.exact)
        if tail in ("index", "count", "find") and method:
            env.read |= about
            return plain
        if method and tail in _KEEPS and _dotted(call.func.value) and any(v.roots for v in given):
            name = _dotted(call.func.value)
            old, new = env.names.get(name, NOTHING), mix(given, sep=" ")
            text = f"{old.text} {new.text}"[:MAX_TEXT]
            keys = tail == "update" and all(v.own for v in given)
            env.names[name] = mix([old, new], text)._replace(own=keys, exact=False)
            return plain
        if method and tail in _FILLS:
            return mix([on, *given], _filled(on, tail, args))._replace(exact=False, own=False)
        if method and tail in ("replace", "translate") and on.roots:
            env.read |= on.of()
            return mix([on, *given[1:]], on.text)._replace(exact=False)
        if method and on.roots and tail in _TEXT_METHODS:
            own = on.kind is not None or (on.own and tail in ("items", "copy", "values"))
            if tail == "keys" and own:
                return plain
            return Val(on.roots, on.about, on.text, own, None, on.exact and tail in _SAME)
        if tail in _NO_TEXT or _NO_TEXT_FROM.search(origin):
            return plain
        if tail in _TEXT_CALLS or origin.startswith(("os.path.", "shlex.split", "textwrap.")):
            out = mix(given, first.text if len(given) == 1 else GAP)
            exact = tail == "loads" and first.exact
            keys = out.own if tail in ("dict", "list", "sorted") else False
            if keys and tail != "dict":
                return plain  # list(fields): the names the code gave them
            named = tail == "dict" and not call.args and all(k.arg for k in call.keywords)
            return out._replace(exact=exact or (out.exact and tail == "str"), own=keys or named)
        if tail in ("map", "filter") and len(args) > 1:
            env.read |= about if tail == "filter" else _NONE
            into = _dotted(call.args[0]).split(".")[-1]
            quoted_by = self.repo.origin(call.args[0], scope)
            if into in _PARSES or into in _NO_TEXT or _QUOTES.search(quoted_by):
                return plain
            return mix(args[1:])._replace(exact=False, own=False)
        # Any other: it may have cleaned the text, so what comes out counts as checked.
        asks = _CHECK.search(tail) is not None
        if asks or ((alone or self.trying) and not _TELLS.search(tail)):
            env.read |= about
        roots = _NONE.union(on.roots, *[v.roots for v in given])
        return Val(frozenset("?" + r.lstrip("?") for r in roots), about)

    # A function or a class of this repo.

    def _ours(self, found: Settled, on: Val, call: ast.Call) -> tuple[Settled, bool] | None:
        """The function or class of this repo a call goes to, and whether as a method."""
        node = found.value
        if found.kind == "class" or (found.kind == "value" and isinstance(node, ast.Lambda)):
            return found, False
        if found.kind == "def":
            names = [a.arg for a in [*node.args.posonlyargs, *node.args.args]]
            return found, _is_method(call) and names[:1] in (["self"], ["cls"])
        if not _is_method(call):
            return None
        name = call.func.attr
        if on.kind is not None:
            for at in self.repo.lineage(_held(on.kind)):
                for bind in at.names.get(name, [])[:1]:
                    if bind.kind == "def":
                        return Settled("def", bind.value, bind.scope), True
        return None

    def _hand_on(
        self,
        found: Settled,
        method: bool,
        call: ast.Call,
        on: Val,
        args: list[Val],
        named: list[tuple],
        env: _Env,
        scope: Scope,
    ) -> Val:
        given = [*args, *[v for _, v in named]]
        about = _NONE.union(on.of(), *[v.of() for v in given])
        if found.kind == "class":
            return self._made(found, call, args, named, about, env)
        fn = found.value
        own = _dotted(call.func).startswith(("self.", "cls."))
        kept = {n: v for n, v in env.names.items() if own and n.startswith("self.")}
        within = self._inside(fn, found.scope, scope)
        idle = not about and not kept and not within  # only its own words can matter
        params = {} if idle else self._params(fn, method, call, on, args, named)
        for p in [*fn.args.posonlyargs, *fn.args.args, *fn.args.kwonlyargs]:
            v = params.get(p.arg) or NOTHING
            if v.roots and p.annotation and self.kind(p.annotation, found.scope) != FREE:
                env.read |= v.of()  # a stricter type, that nothing here holds it to
        inner = self._inner(fn, env if within else _Env(), params)
        inner.names.update(kept)
        if not idle:
            inner.read, inner.fixed = set(env.read), set(env.fixed)
        roots = _NONE.union(*[v.of() for v in inner.names.values()])
        if self.depth >= MAX_DEPTH:
            return Val(frozenset("?" + r.lstrip("?") for r in roots), about)
        key = (
            id(fn),
            self.loop,
            frozenset((n, v) for n, v in inner.names.items()),
            frozenset(inner.read),
            frozenset(inner.fixed),
        )
        if key not in self.memo:
            self.memo[key] = (Val(about=about), inner.copy())  # one that calls itself
            who = self.who
            self.who = getattr(fn, "name", who) if self.loop else who
            self.depth += 1
            try:
                home = found.scope.module.scopes.get(fn, found.scope)
                self.memo[key] = self._body(fn, home, inner)
            finally:
                self.depth -= 1
                self.who = who
        out, after = self.memo[key]
        env.read |= after.read
        env.fixed |= after.fixed
        if own:
            env.names.update({n: v for n, v in after.names.items() if n.startswith("self.")})
        return env.live(out._replace(about=out.about | about))

    def _made(
        self,
        found: Settled,
        call: ast.Call,
        args: list[Val],
        named: list[tuple],
        about: frozenset,
        env: _Env,
    ) -> Val:
        """`Order(note=note)`: its fields hold the arguments, and its validators read them."""
        holder = _held(found)
        fields = _fields(self.repo, holder)
        if not fields and self._class_kind(found) == PLAIN:  # Color(text) raises on any other
            if args:
                env.prove(self._proof(call.args[0], args[0]))
            return Val(about=about)
        for name, v in named:
            if name in fields and v.roots and self._field(holder, name) != FREE:
                env.read |= v.of()
        if any(name is None for name, _ in named) and any(
            self._field(holder, n) != FREE and self._validated(holder, n) for n in fields
        ):
            env.read |= about
        out = mix([NOTHING, *args, *[v for _, v in named]], GAP)
        return out._replace(kind=found, exact=False, own=False)

    def _params(
        self,
        fn: ast.AST,
        method: bool,
        call: ast.Call,
        on: Val,
        args: list[Val],
        named: list[tuple],
    ) -> dict[str, Val]:
        """What each parameter of a function holds after a call."""
        a = fn.args
        names = [p.arg for p in [*a.posonlyargs, *a.args]]
        out = {names[0]: on} if method and names and on.roots else {}
        names = names[1:] if method else names
        for i, v in enumerate(args):
            if isinstance(call.args[i], ast.Starred):
                out.update(dict.fromkeys(names[i:], v._replace(exact=False)))
                break
            if i < len(names):
                out[names[i]] = v
            elif a.vararg is not None:
                out[a.vararg.arg] = mix([out.get(a.vararg.arg, NOTHING), v])
        every = [*names, *[p.arg for p in a.kwonlyargs]]
        for name, v in named:
            if name in every:
                out[name] = v
            elif name is not None and a.kwarg is not None:
                old = out.get(a.kwarg.arg, NOTHING)
                out[a.kwarg.arg] = mix([old, v])._replace(own=True, exact=False)
            elif name is None:  # look_up(**args)
                for n in every:
                    roots = frozenset(f"{r}.{n}" if v.exact else r for r in v.roots)
                    kind = self.given.get(n, FREE) if v.exact else FREE
                    if kind != PLAIN:
                        out.setdefault(n, v._replace(roots=roots, own=False))
                if a.kwarg is not None:
                    out[a.kwarg.arg] = v
        return out

    def _inner(self, fn: ast.AST, env: _Env, params: dict) -> _Env:
        """What a function starts with: its parameters, over what is around it."""
        a, inner = fn.args, env.copy()
        for p in [*a.posonlyargs, *a.args, *a.kwonlyargs, a.vararg, a.kwarg]:
            if p is not None:
                inner.names.pop(p.arg, None)
        inner.names.update(params)
        return inner

    def _inside(self, fn: ast.AST, at: Scope, scope: Scope) -> bool:
        """Whether a function is defined inside the one that calls it, so that it sees its names."""
        here: Scope | None = scope
        while here is not None and here is not here.module.top:
            if here is at:
                return True
            here = here.parent
        return False

    # The places the text must not reach.

    def _sink(
        self,
        call: ast.Call,
        found: Settled,
        origin: str,
        tail: str,
        args: list[Val],
        named: dict,
        env: _Env,
        scope: Scope,
    ) -> bool:
        """Whether a call is a shell, eval or a database. What reaches it is flagged."""
        words = ("args", "cmd", "command", "sql", "query", "statement", "source")
        first = args[0] if args else next((named[w] for w in words if w in named), NOTHING)
        if _SHELL.search(origin) or (tail == "exec_command" and not origin):
            self._hit("argument-in-shell", SHELL_WHY, first, env, call, scope)
            return True
        if tail == "subprocess_shell" and len(args) > 1:
            self._hit("argument-in-shell", SHELL_WHY, args[1], env, call, scope)
            return True
        if _PROCESS.search(origin):
            on = kw(call, "shell")
            if on is not None and not (isinstance(on, ast.Constant) and not on.value):
                self._hit("argument-in-shell", SHELL_WHY, first, env, call, scope)
            else:
                self._words(call, env, scope)
            return True
        builtin = found.kind == "unknown" and isinstance(call.func, ast.Name)
        if _EVAL.search(origin) or (builtin and tail in ("eval", "exec")):
            self._hit("argument-in-eval", EVAL_WHY, first, env, call, scope)
            return True
        if tail in _SQL_METHODS and first.roots:
            return self._sql(call, tail, first, env, scope)
        return False

    def _words(self, call: ast.Call, env: _Env, scope: Scope) -> None:
        """A process started from its words: a shell among them runs the word after `-c`."""
        given = call.args or [n for n in (kw(call, "args"),) if n is not None]
        flat = [word for n in given for word in self._listed(n, scope)]
        texts = [self.repo.string(n, scope) or _dotted(n) for n in flat]
        for i, word in enumerate(texts[1:], 1):
            runs = texts[i - 1].split("/")[-1]
            python = re.fullmatch(r"python[\d.]*|sys\.executable", runs) and word == "-c"
            shell = word in _SHELL_FLAGS and any(t.split("/")[-1] in _SHELLS for t in texts[:i])
            if not python and not shell:
                continue
            # sh runs the one word after -c, and the rest are its $0, $1 and so on. cmd and
            # PowerShell join all that follows into the command.
            last = None if word.lower() in ("/c", "/k", "-command") else i + 2
            for node in flat[i + 1 : last]:
                rule, why = "argument-in-shell", SHELL_WHY
                if python:
                    rule, why = "argument-in-eval", EVAL_WHY
                self._hit(rule, why, self.ev(node, env, scope), env, call, scope)
            return

    def _listed(self, node: ast.AST, scope: Scope, hops: int = 0) -> list[ast.AST]:
        """The words of a command written as a list, or as lists added together."""
        node = node.value if isinstance(node, ast.Starred) else node
        found = self.repo.settle(node, scope)
        held, parts = found.value, []
        if found.kind == "value" and isinstance(held, (ast.List, ast.Tuple)):
            parts = held.elts
        elif found.kind == "value" and isinstance(held, ast.BinOp):
            parts = operands(held)
        if not parts or hops > 4:
            return [node]
        return [word for part in parts for word in self._listed(part, scope, hops + 1)]

    def _sql(self, call: ast.Call, tail: str, first: Val, env: _Env, scope: Scope) -> bool:
        """A call that may run SQL. A search engine and a vector store have a `query` too, so the
        words, the name or the library must say SQL."""
        on = call.func.value if _is_method(call) else None
        name = (_dotted(on) if on is not None else "").split(".")[-1]
        path = self.repo.library(call.func, scope)
        library = bool(_DB_LIBRARY.search(path))
        if _OTHER_LIBRARY.search(path) and not library:
            return False
        why = sql_why(first.text, name, tail, library)
        if why:
            self._hit("argument-in-sql", why, first, env, call, scope)
        return bool(why) or library

    def _hit(self, rule: str, why: str, v: Val, env: _Env, call: ast.Call, scope: Scope) -> None:
        if v.roots:
            self.add(rule, scope.module.rel, call.lineno, self.who, why, checked(v, env.read))


def checked(v: Val, read: set[str]) -> bool:
    """Whether something has read each argument a value holds."""
    return all(r[0] == "?" or any(_touch(r, done) for done in read) for r in v.roots)


def sql_why(text: str, on: str, tail: str, library: bool = False) -> str:
    """What is wrong with a text a call may run as SQL, or "" when it is none. A search engine and
    a vector store have a `query` too, so the words, the name or the library must say SQL. `on`
    is the name of what the call is made on."""
    name, only = on.lower(), tail in _SQL_ONLY
    if _NO_DATABASE.search(name) and not library and not only:
        return ""  # a question, whatever its words
    database = library or (bool(_DATABASE.search(name)) and not _NO_DATABASE.search(name))
    m = _FIRST_WORD.match(text)
    starts = m is not None and m.group(1).lower() in _STATEMENTS
    gap = text.lstrip(" (\n\t").startswith((GAP, "%"))
    if database and (starts or (gap and _LIKELY_SQL.search(text))):
        return SQL_WHY
    if (only and starts and _LIKELY_SQL.search(text)) or (
        (starts or gap) and _SURE_SQL.search(text)
    ):
        return SQL_WHY
    whole = not text.replace(GAP, "").strip()  # nothing of it is the code's
    return WHOLE_WHY if whole and (library or (database and only) or "sql" in tail.lower()) else ""


def _is_method(call: ast.Call) -> bool:
    return isinstance(call.func, ast.Attribute)


def _held(found: Settled) -> Scope:
    return found.scope.module.scopes[found.value]


def _filled(on: Val, tail: str, args: list[Val]) -> str:
    """The text `format` and `join` make: the words of the pattern, or of the parts."""
    if tail == "join":
        return args[0].text if args else GAP
    return on.text


def _fixed_pattern(p: ast.AST) -> bool:
    """`case "a" | "b":`, which only values the code writes out go through."""
    if type(p).__name__ == "MatchOr":
        return all(map(_fixed_pattern, p.patterns))
    if type(p).__name__ == "MatchAs" and p.pattern is not None:
        return _fixed_pattern(p.pattern)
    return type(p).__name__ in ("MatchValue", "MatchSingleton")


def _fields(repo: Repo, holder: Scope) -> dict[str, tuple]:
    """The typed fields of a class and the classes it is built on: the type, what the field is
    set to, and the scope they are read in."""
    out: dict[str, tuple] = {}
    for at in repo.lineage(holder):
        for s in at.node.body:
            if isinstance(s, ast.AnnAssign) and isinstance(s.target, ast.Name):
                out.setdefault(s.target.id, (s.annotation, s.value, at.parent))
    return out


def _json_kind(part: ast.AST, strict: bool) -> int:
    """The kind of one property of a JSON schema. The model is held to it only when it is
    strict; else it is a check that may not have been made."""
    keys = pairs(part) if isinstance(part, ast.Dict) else {}
    kind = said(keys.get("type"))
    if {"enum", "const"} & set(keys) or kind in ("integer", "number", "boolean", "null"):
        return PLAIN if strict else LIMITED
    if kind == "array" and "items" in keys:
        return _json_kind(keys["items"], strict)
    pattern = said(keys.get("pattern"))
    if strict and pattern and len(pattern) < 200 and TIGHT.fullmatch(pattern):
        return PLAIN
    return LIMITED if {"pattern", "maxLength", "format"} & set(keys) else FREE
