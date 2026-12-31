"""Common mistakes in how an agent is built, each found by reading one place in its code.

Every rule is cautious: it speaks when the code spells the mistake out and stays quiet when only a
run could tell. So no flag is not a pass, and nothing here says an agent is safe or ready. An
argument that reaches a shell, eval or SQL is red when nothing reads it on the way, and orange when
something does. Nothing is imported, run or sent, no model is called, and a secret's value is never
kept or printed.
"""

from __future__ import annotations

import ast
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from evals_plus_plus import __version__ as VERSION
from evals_plus_plus import keys, screens, steps
from evals_plus_plus.flow import CHECKED, WHOLE_WHY, Flow
from evals_plus_plus.jsflow import JsFlow
from evals_plus_plus.look import Look
from evals_plus_plus.source import (
    FUNCTIONS,
    Module,
    Repo,
    Scope,
    Settled,
    Unread,
    arg,
    kw,
    operands,
    pairs,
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
    """One mistake at one line: the rule, and one plain sentence. `checked` is an argument that
    something read on its way, so whether that is enough is for a person to say."""

    rule: str
    file: str
    line: int
    says: str
    checked: bool = False

    @property
    def severity(self) -> str:
        return ORANGE if self.checked else RULES[self.rule][0]

    @property
    def fix(self) -> str:
        return RULES[self.rule][1]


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
        module.clock.check()
        yield node, scope
        inner = module.scopes.get(node, scope)
        todo += [(c, inner) for c in ast.iter_child_nodes(node)]


_PROMPT_FILE = (".md", ".txt", ".prompt", ".j2", ".jinja", ".jinja2", ".yaml", ".yml", ".json")


class _Mask:
    """Keeps every secret off the screen and out of `--json`. A text with a key of this repo in it,
    or anything like a key, is not shown at all: a part of a key is still a part of one."""

    def __init__(self, values: set[str]):
        known = sorted(values, key=len, reverse=True)
        self.known = re.compile("|".join(map(re.escape, known))) if known else None

    def data(self, value: object) -> object:
        if isinstance(value, str):
            hides = self.known is not None and self.known.search(value)
            return keys.HIDDEN if hides else keys.shown(value)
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


def _js_flags(repo: Repo, script, tools: list, add, reached) -> None:
    mask, rel = script.mask, script.rel
    for tool in tools:
        where, span = tool.code
        if span is None or where is not script:
            continue
        JsFlow(repo, tool.name, reached).tool(script, span, tool.schema)
        a, b = script.trim(*span)
        at = next((at for at in map(_js_hides(script), _JS_CATCH.finditer(mask, a, b)) if at), 0)
        if at and len([1 for x, _ in script.around(at) if x >= a]) <= 1:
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
    with them, the files of this repo they import and each one that imports an agent library."""
    repo = found.repo
    own = {a.file for a in found.agents} | {c.file for c in found.plain_calls}
    own |= {t.file for a in found.agents for t in a.tools} | {t.file for t in found.unlisted}
    own |= {u.file for u in found.unread}
    near = own | {u.file for u in found.silent}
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


def _timed(module: Module, node: ast.AST) -> bool:
    """Whether a call or a loop is inside something that already sets a time limit:
    `asyncio.wait_for(...)`, a `with timeout(...)`, or a function whose decorator names one."""
    parent = module.index().parent
    while node is not None:
        module.clock.check()
        if isinstance(node, ast.Call) and _dotted(node).split(".")[-1] == "wait_for":
            return True
        up, limits = parent.get(node), []
        if isinstance(up, (ast.With, ast.AsyncWith)) and not isinstance(node, ast.withitem):
            limits = [_dotted(i.context_expr) for i in up.items]
        elif isinstance(up, FUNCTIONS) and node not in up.decorator_list:
            limits = [ast.dump(d) for d in up.decorator_list if "timeout" in ast.dump(d).lower()]
        if any(map(_LIMITS_TIME.search, limits)):
            return True
        node = up
    return False


_LIMITS_TIME = re.compile(r"timeout|fail_after|move_on_after", re.IGNORECASE)


def _python_flags(repo: Repo, module: Module, add) -> None:
    rel = module.rel
    for call, scope, _ in module.calls:
        what = _untimed(repo, call, scope)
        if what and not _timed(module, call):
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
        if isinstance(node, ast.While) and not _timed(module, node):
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

    def reached(rule: str, file: str, line: int, who: str, why: str, checked: bool) -> None:
        if why == WHOLE_WHY and not checked:
            says, checked = f"{who} {why}.", True
        else:
            says = f"{who} {why}; {CHECKED}." if checked else f"{who} {why}."
        old = flags.get((rule, file, line))
        if old is None or (old.checked and not checked):
            flags[rule, file, line] = Flag(rule, file, line, says, checked)

    tools: dict = {}
    for tool in [*[t for a in found.agents for t in a.tools], *found.unlisted]:
        tools.setdefault((tool.file, tool.line, tool.name), tool)
    flow = Flow(repo, reached)
    scripts: dict[str, list] = {}
    schemas: dict[str, list] = {}
    for tool in tools.values():
        if tool.described is False:
            add("no-description", tool.file, tool.line, _undescribed(tool))
        if tool.schema is not None and isinstance(tool.schema[0], Scope):
            schemas.setdefault(tool.file, []).append(tool.schema)
        if tool.code is None:
            continue
        scope, node = tool.code
        if not isinstance(scope, Scope):
            scripts.setdefault(scope.rel, []).append(tool)
            continue
        with repo.reading(scope.module.rel, tool.line):
            flow.tool(tool, scope, node)
            handler = _hidden(node)
            if handler is not None:
                said = f"{tool.name} catches every error and gives back nothing that says so."
                add("hides-errors", scope.module.rel, handler.lineno, said)
    own, near = _near(found)
    by_hand = {steps.OPENAI, steps.ANTHROPIC, steps.LANGCHAIN}
    loops = {a.file for a in found.agents if a.library in by_hand}
    for rel in own:
        if rel.endswith(".py"):
            module = repo.module(rel)
            if module is None:
                continue
            with repo.reading(rel):
                _python_flags(repo, module, add)
            if rel in loops:
                held = schemas.get(rel, [])
                for fn, outer in module.functions:
                    with repo.reading(rel, fn.lineno):
                        flow.by_hand(fn.name, outer.module.scopes[fn], fn, held)
                with repo.reading(rel):
                    flow.by_hand(steps.file_name(rel), module.top, module.tree, held)
        else:
            script = repo.script(rel)
            if script is not None and not script.broken:
                with repo.reading(rel):
                    _js_flags(repo, script, scripts.get(rel, []), add, reached)
    prompts = [
        rel
        for rel in repo.paths
        if found.agents
        and rel.lower().endswith(_PROMPT_FILE)
        and "prompt" in rel.lower()
        and not steps.is_test(rel)
    ]
    for rel in dict.fromkeys([*near, *prompts]):
        with repo.reading(rel):
            repo.clock.check()
            for line, kind, value in keys.found(repo.text(rel) or ""):
                found.secrets.add(value)
                place = "a prompt file" if rel in prompts else "agent code"
                what = f"{kind[0].upper()}{kind[1:]}"
                said = f"{what} is written in {place}. Its value is not shown here."
                add("secret-in-code", rel, line, said)
    steps.touched(found)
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
        "cannot_read": [_place(u) for u in [*found.unread, *found.repo.failed, *found.silent]],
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
