"""The agents a repo holds and the tools each can call, read from its code.

Python is read with `ast`, TypeScript and JavaScript as text: nothing is imported, run or sent.
What the code does not spell out, such as a list made at run time or an MCP server's tools, is
never guessed: it is an `Unread`, with its line and why, and the agent's count is "at least N".
"""

from __future__ import annotations

import ast
import re
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from evals_plus_plus.jstext import Script
from evals_plus_plus.source import (
    COMPS,
    GENERIC,
    JS,
    MAX_HOPS,
    TOO_DEEP,
    TOOL_MAKERS,
    Module,
    Repo,
    Scope,
    Settled,
    Unread,
    arg,
    code,
    empty,
    kw,
    operands,
    pairs,
    splat,
)
from evals_plus_plus.suites import _dotted

TEST_FOLDERS = {"tests", "test", "__tests__", "__mocks__"}
_TEST_FILE = re.compile(r"^(test_.*|.*_test|conftest)\.py$|\.(test|spec)(-d)?\.[cm]?[jt]sx?$")
_BUILT_FILE = re.compile(r"\.d\.[cm]?ts$|\.min\.[cm]?js$")
# Only a file that names one of these is parsed, so a big repo costs a read of its text.
_PY_AGENT = re.compile(
    r"^[ \t]*(from|import)[ \t]+(langchain|langgraph|agents|pydantic_ai|crewai|openai|anthropic)"
    r"|\.(messages|completions|responses|assistants)\.\w+\(",
    re.MULTILINE,
)
_JS_AGENT = re.compile(
    r"""["'](ai(/rsc)?|@ai-sdk/rsc|@openai/agents(-core|-realtime)?(/[\w/-]+)?)["']"""
)
# Libraries that hold agents or tools of their own, which this module does not read.
OTHERS = {
    "agno": "Agno",
    "autogen": "AutoGen",
    "autogen_agentchat": "AutoGen",
    "claude_agent_sdk": "the Claude Agent SDK",
    "deepagents": "Deep Agents",
    "dspy": "DSPy",
    "google.adk": "Google ADK",
    "google.genai": "Google GenAI",
    "google.generativeai": "Google GenAI",
    "haystack": "Haystack",
    "litellm": "LiteLLM",
    "llama_index": "LlamaIndex",
    "mistralai": "Mistral",
    "ollama": "Ollama",
    "semantic_kernel": "Semantic Kernel",
    "smolagents": "smolagents",
    "strands": "Strands Agents",
    "swarm": "Swarm",
}
JS_OTHERS = {
    "@anthropic-ai/claude-agent-sdk": "the Claude Agent SDK",
    "@anthropic-ai/sdk": "the Anthropic SDK",
    "@google/genai": "Google GenAI",
    "@langchain/core": "LangChain",
    "@langchain/langgraph": "LangGraph",
    "@mastra/core": "Mastra",
    "langchain": "LangChain",
    "llamaindex": "LlamaIndex",
    "openai": "the OpenAI SDK",
}
_PY_OTHER = re.compile(
    r"^[ \t]*(?:from|import)[ \t]+("
    + "|".join(re.escape(k) for k in sorted(OTHERS, key=len, reverse=True))
    + r")\b",
    re.MULTILINE,
)
_JS_OTHER = re.compile(
    r"""(?:\bfrom\s*|\brequire\(\s*|\bimport\s*)["']("""
    + "|".join(re.escape(k) for k in sorted(JS_OTHERS, key=len, reverse=True))
    + r""")(?:/[^"']*)?["']"""
)
LANGCHAIN, OPENAI_AGENTS = "LangChain", "OpenAI Agents"
PYDANTIC, CREWAI = "pydantic-ai", "CrewAI"
OPENAI, ANTHROPIC, VERCEL = "OpenAI SDK", "Anthropic SDK", "Vercel AI SDK"

# Each LangChain or LangGraph call that takes an agent's tools, and where its list sits.
_LC_MAKERS = {
    "create_agent": 1,
    "create_react_agent": 1,
    "create_tool_calling_agent": 1,
    "create_openai_tools_agent": 1,
    "create_openai_functions_agent": 1,
    "create_structured_chat_agent": 1,
    "create_json_chat_agent": 1,
    "create_xml_agent": 1,
    "initialize_agent": 0,
}
# These take the same list again beside the call above, or stand alone in a hand-made graph.
_LC_PARTS = {
    **{"AgentExecutor": 9, "from_agent_and_tools": 1, "ToolNode": 0, "bind_tools": 0},
    **{"bind_functions": 0, "bind": 9},
}
# create_sql_agent and its like, which make their own tools from a database or a file.
_LC_OWN = re.compile(r"^create_\w*agent(_executor)?$")
# LangChain's middleware and pydantic-ai's capabilities that add no tool. Any other may add some.
_NO_TOOLS = {
    *("ContextEditingMiddleware", "HumanInTheLoopMiddleware", "LLMToolSelectorMiddleware"),
    *("ModelCallLimitMiddleware", "ModelFallbackMiddleware", "ModelRetryMiddleware"),
    *("PIIMiddleware", "SummarizationMiddleware", "ToolCallLimitMiddleware"),
    "ToolRetryMiddleware",
    *("Caching", "Citations", "CompactionThreshold", "HandleDeferredToolCalls", "Hooks"),
    *("Instrumentation", "ModelFallback", "NativeCompaction", "PrepareTools", "ProcessHistory"),
    *("ProcessEventStream", "ReinjectSystemPrompt", "RetryOnModelErrors", "Thinking"),
}
_OPENAI_CALL = re.compile(
    r"(^|\.)((chat\.completions|responses)\.(with_(raw|streaming)_response\.)?(create|parse|stream)"
    r"|beta\.assistants\.create|ChatCompletion\.a?create)$"
)
_ANTHROPIC_CALL = re.compile(
    r"(^|\.)messages\.(with_(raw|streaming)_response\.)?(create|stream|parse|tool_runner)$"
)
# Other calls of the two SDKs that take tools, which this module does not read.
_SDK_OTHER = re.compile(r"\.(create\w*|run|stream|connect|update)$")
# A pydantic-ai agent's or toolset's own ways to be given a tool later.
_ADDS = ("tool", "tool_plain", "add_function", "add_tool", "toolset")
_RUNS = {"run", "run_sync", "run_stream", "run_stream_events", "iter", "override"}
_TOOL_WORDS = ("tools", "functions", "toolsets", "extra_tools")
# A library's own parts that take tools and are no agent: read where an agent lists them.
_NO_AGENT = {
    "FunctionToolset",
    "tool_namespace",
    "ToolNode",
    "FunctionTool",
    "Tool",
    "ToolCallLimit",
}
_NOT_GIVEN = re.compile(r"\.(NOT_GIVEN|NotGiven|omit|Omit)$")
_VERSIONED = re.compile(r"_\d{8}$")
_MCP = re.compile(r"mcp", re.IGNORECASE)
# Parsed files stay in memory, about 0.6 MB each, so a very big repo is read up to here.
MAX_PARSED = 2000
SANDBOX_WHY = "a sandbox agent gets tools for files and a shell unless capabilities says otherwise"
MCP_WHY = "an MCP server's tools, known only when it answers"
RUNTIME_WHY = "the list is built at run time"


@dataclass
class Tool:
    """One tool an agent can call. `described` is None when the code cannot tell. `code` is the
    function that runs, for the rules in flags.py: a (scope, node) in Python, a span in a
    Script, with `schema` the span that names its arguments."""

    name: str
    file: str
    line: int
    described: bool | None = None
    code: tuple | None = None
    library: str = ""
    schema: tuple | None = None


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
    later: list = field(default_factory=list)
    others: list = field(default_factory=list)
    counts: dict = field(default_factory=dict)
    secrets: set = field(default_factory=set)  # so that none is ever printed
    repo: object = None


def is_test(rel: str) -> bool:
    parts = rel.split("/")
    return bool(_TEST_FILE.search(parts[-1])) or any(p in TEST_FOLDERS for p in parts[:-1])


class _List:
    """Reads one agent's tools expression into tools and unread parts."""

    def __init__(self, repo: Repo, library: str, scope: Scope, line: int):
        self.repo, self.library = repo, library
        self.scope, self.line = scope, line
        self.tools: list[Tool] = []
        self.unread: list[Unread] = []
        self.depth = 0
        self.seen: dict[tuple[int, int], ast.AST] = {}
        self.open: set[tuple[int, int]] = set()

    def no(self, why: str, node: object = None, scope: Scope | None = None) -> None:
        scope = scope or self.scope
        line = getattr(node, "lineno", 0) or self.line
        self.unread.append(Unread(scope.module.rel, line, why))

    def _mcp(self, call: ast.Call, scope: Scope) -> bool:
        """A call on, or to, something named for MCP."""
        if _MCP.search(_dotted(call.func)):
            return True
        base = call.func
        while isinstance(base, ast.Attribute):
            base = base.value
        found = self.repo.settle(base, scope)
        if found.kind == "with" and isinstance(found.value, ast.Call):
            found = Settled("value", found.value, found.scope)
        if found.kind == "value" and isinstance(found.value, ast.Call):
            return bool(_MCP.search(_dotted(found.value.func)))
        return found.kind == "outside" and bool(_MCP.search(found.value))

    def _unknown(self, found: Settled, expr: ast.AST, scope: Scope) -> None:
        """Say why a name could not be followed to a list or a tool."""
        name = code(expr)
        if found.kind == "param":
            why = f"{name} is handed in as an argument"
        elif found.kind == "with":
            call = found.value
            mcp = isinstance(call, ast.Call) and self._mcp(call, found.scope)
            why = MCP_WHY if mcp else f"{name} is opened at run time"
        elif found.kind == "many":
            why = f"{name} is set in {found.value} places"
        elif found.kind == "outside":
            why = f"{name} comes from {found.value.split('.')[0]}, outside this repo"
        elif found.kind == "unknown":
            why = f"where {name} is set was not found"
        else:
            why = f"{name} is set at run time"
        self.no(why, expr, scope)

    def all(self, expr: ast.AST | None, scope: Scope) -> None:
        """Each tool of a list expression. A list met twice is read once: it adds nothing new."""
        key = (id(expr), id(scope))
        if expr is None:
            return
        if key in self.seen:
            if key in self.open:  # a list made from itself
                self.no(RUNTIME_WHY, expr, scope)
            return
        self.seen[key] = expr
        self.open.add(key)
        self.depth += 1
        try:
            if self.depth > MAX_HOPS:
                self.no(RUNTIME_WHY, expr, scope)
            else:
                self._all(expr, scope)
        finally:
            self.depth -= 1
            self.open.discard(key)

    def _all(self, expr: ast.AST, scope: Scope) -> None:
        if isinstance(expr, ast.Constant) and not expr.value:
            return
        if isinstance(expr, (ast.List, ast.Tuple, ast.Set)):
            for item in expr.elts:
                if isinstance(item, ast.Starred):
                    self.all(item.value, scope)
                else:
                    self.one(item, scope)
        elif isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
            for part in operands(expr):
                self.all(part, scope)
        elif isinstance(expr, ast.BoolOp):
            for value in expr.values:
                self.all(value, scope)
        elif isinstance(expr, ast.IfExp):
            self.all(expr.body, scope)
            self.all(expr.orelse, scope)
        elif isinstance(expr, ast.Await):
            self.all(expr.value, scope)
        elif isinstance(expr, ast.Call):
            self._from_call(expr, scope)
        elif isinstance(expr, (ast.Name, ast.Attribute)):
            self._from_name(expr, scope)
        elif isinstance(expr, COMPS):
            self.no(RUNTIME_WHY, expr, scope)
        elif isinstance(expr, ast.Subscript):
            self.no("it is picked from a list or a dict at run time", expr, scope)
        else:
            self.no("it is not a list this scan can read", expr, scope)

    def _from_call(self, call: ast.Call, scope: Scope) -> None:
        plain = isinstance(call.func, ast.Name) and call.func.id in ("list", "tuple", "sorted")
        if plain and len(call.args) == 1 and scope.owner(call.func.id) is None:
            self.all(call.args[0], scope)
        elif plain and not call.args:
            return
        elif self._mcp(call, scope):
            self.no(MCP_WHY, call, scope)
        elif not _NOT_GIVEN.search(self.repo.origin(call.func, scope)):
            self.no(f"the list comes from a call to {code(call.func)}()", call, scope)

    def _from_name(self, expr: ast.AST, scope: Scope) -> None:
        found = self.repo.settle(expr, scope)
        if found.kind == "outside" and _NOT_GIVEN.search("." + found.value):
            return
        if found.kind == "value" and not isinstance(found.value, (ast.Name, ast.Attribute)):
            self.all(found.value, found.scope)
        elif found.kind == "value":
            if not self._of_agent(found.value, found.scope):
                self.no(f"{code(expr)} is set at run time", expr, scope)
        else:
            self._unknown(found, expr, scope)
        for row in self._added(expr, scope):
            self.put(*row)

    def _of_agent(self, expr: ast.AST, scope: Scope) -> bool:
        """`other.tools`, where `other` is an agent this repo makes: the tools it was given."""
        if not isinstance(expr, ast.Attribute) or expr.attr != "tools":
            return False
        made = self.repo.settle(expr.value, scope)
        if made.kind != "value" or not isinstance(made.value, ast.Call):
            return False
        origin = self.repo.origin(made.value.func, made.scope)
        if not re.search(r"^(agents|crewai|pydantic_ai)\..*\bAgent$", origin):
            return False
        if splat(made.value) is not None:
            return False
        self.all(kw(made.value, "tools"), made.scope)
        return True

    def _added(self, expr: ast.AST, scope: Scope) -> list[tuple]:
        """What the repo appends to a list, wherever the list's name was first set."""
        out, seen, todo = [], set(), [(_dotted(expr), scope)]
        while todo:
            name, scope = todo.pop()
            owner = scope.holder() if name.startswith("self.") else scope.owner(name)
            if owner is None or (id(owner), name) in seen:
                continue
            seen.add((id(owner), name))
            out += owner.added.get(name, [])
            for bind in owner.names.get(name, []):
                if bind.kind == "value" and isinstance(bind.value, (ast.Name, ast.Attribute)):
                    todo.append((_dotted(bind.value), bind.scope))
                elif bind.kind == "import":
                    module, inner, level = bind.value
                    rel = self.repo.local(module, level, bind.scope.module.rel)
                    other = self.repo.module(rel) if rel and inner else None
                    if other is not None:
                        todo.append((inner, other.top))
        return out

    def put(self, item: ast.AST, one: bool | None, scope: Scope) -> None:
        """What the code does to a list after it is set: a tool added, a list added, or a tool
        taken out, which only a run could follow."""
        if one is None:
            self.no("the list has a tool taken out or replaced at run time", item, scope)
        else:
            (self.one if one else self.all)(item, scope)

    def later(self, entries: list[tuple]) -> None:
        """What is added to a pydantic-ai agent or toolset after it is made."""
        for how, *rest in entries:
            {"fn": self.function, "one": self.one, "no": self.no}[how](*rest)

    def toolsets(self, given: ast.AST | None, scope: Scope) -> None:
        """pydantic-ai's `toolsets=[...]`."""
        found = self.repo.settle(given, scope) if given is not None else Settled("value")
        if given is not None and not isinstance(found.value, (ast.List, ast.Tuple)):
            self.no("its toolsets are set at run time", given, scope)
            return
        for item in getattr(found.value, "elts", []):
            made = self.repo.settle(item, found.scope)
            made_by = made.value if isinstance(made.value, ast.Call) else None
            origin = self.repo.origin(made_by.func, made.scope) if made_by else ""
            if origin.endswith(".FunctionToolset"):
                self.all(arg(made_by, 0, "tools"), made.scope)
                self.later(self.repo.decorated.get(id(made_by), []))
            elif _MCP.search(origin) or _MCP.search(code(item)):
                self.no(MCP_WHY, item, found.scope)
            else:
                why = f"the tools of the toolset {code(item)} are not listed"
                self.no(why, item, found.scope)

    def add(self, name: str, node: object, scope: Scope, **more) -> None:
        line = getattr(node, "lineno", 0) or self.line
        tool = Tool(name, scope.module.rel, line, library=self.library, **more)
        self.tools.append(tool)

    def one(self, expr: ast.AST, scope: Scope) -> None:
        """One tool of a list."""
        if isinstance(expr, ast.Dict):
            self._schema(expr, scope)
            return
        if isinstance(expr, ast.IfExp):
            self.one(expr.body, scope)
            self.one(expr.orelse, scope)
            return
        if isinstance(expr, ast.Constant) and expr.value is None:
            return
        if isinstance(expr, ast.Call):
            self._made(expr, scope)
            return
        if not isinstance(expr, (ast.Name, ast.Attribute)):
            self.no("a tool in the list is made at run time", expr, scope)
            return
        found = self.repo.settle(expr, scope)
        if found.kind == "def":
            self.function(found.value, found.scope)
        elif found.kind == "class":
            self._class(found.value, found.scope, None, scope)
        elif found.kind == "outside":
            if _MCP.search(found.value):
                self.no(MCP_WHY, expr, scope)
            else:
                self.add(found.value.split(".")[-1], expr, scope)
        elif found.kind == "value" and isinstance(found.value, ast.Dict):
            self._schema(found.value, found.scope)
        elif found.kind == "value" and isinstance(found.value, ast.Call):
            self._made(found.value, found.scope)
        elif found.kind == "value":
            self.no(f"{code(expr)} is set at run time", expr, scope)
        else:
            self._unknown(found, expr, scope)

    def _named(self, given: ast.AST | None, default: str, scope: Scope, node: ast.AST) -> str:
        """The name the model sees; "" and an unread part when only a run could say."""
        if given is None:
            return default
        name = self.repo.string(given, scope)
        if name is None:
            self.no("a tool's name is made at run time", node, scope)
        return name or ""

    def _says(self, given: ast.AST | None, scope: Scope) -> bool | None:
        """Whether a description is there. One made at run time counts as there."""
        if given is None:
            return None
        text = self.repo.string(given, scope)
        found = self.repo.settle(given, scope)
        if text is not None:
            return bool(text.strip())
        return not (found.kind == "value" and empty(found.value))

    def function(
        self,
        fn: ast.AST,
        scope: Scope,
        call: ast.Call | None = None,
        at: Scope | None = None,
    ) -> None:
        """A function given as a tool, with the name and words its decorator or wrapper sets."""
        given = words = None
        unsure = False
        wraps = [(call, at or scope)] if call is not None else []
        wraps += [(d, scope) for d in fn.decorator_list if self.repo.makes_tool(d, scope)]
        for made, where in wraps:
            if isinstance(made, ast.Call):
                given = given or kw(made, "name", "name_override", "tool_name")
                first = made.args[0] if made.args else None
                if given is None and self.repo.string(first, where) is not None:
                    given = first
                words = words or kw(made, "description", "description_override")
                unsure = unsure or kw(made, "args_schema") is not None or splat(made) is not None
                off = kw(made, "use_docstring_info")
                unsure = unsure or off is not None
        name = self._named(given, fn.name, scope, fn)
        if not name:
            return
        described = self._says(words, scope)
        if described is None:
            described = bool((ast.get_docstring(fn) or "").strip()) or (None if unsure else False)
        inner = scope.module.scopes[fn]
        self.add(name, fn, scope, described=described, code=(inner, fn))

    def _class(self, cls: ast.ClassDef, scope: Scope, call: ast.Call | None, where: Scope) -> None:
        """A tool class of this repo, or a pydantic model given as a schema."""
        inner = scope.module.scopes[cls]
        given = kw(call, "name") if call is not None else None
        at = where
        if given is None:
            for key in ("name", "self.name"):
                binds = inner.names.get(key, [])
                if len(binds) == 1 and binds[0].kind == "value":
                    given, at = binds[0].value, binds[0].scope
        name = self._named(given, cls.name, at, cls)
        if not name:
            return
        words = kw(call, "description") if call is not None else None
        described = self._says(words, where)
        if described is None:
            binds = inner.names.get("description") or inner.names.get("self.description") or []
            described = self._says(binds[0].value, binds[0].scope) if binds else None
        if described is None and (ast.get_docstring(cls) or "").strip():
            described = True
        body = None
        for key in ("_run", "_arun", "run", "forward", "__call__", "invoke"):
            binds = inner.names.get(key, [])
            if binds and binds[0].kind == "def":
                body = (inner.module.scopes[binds[0].value], binds[0].value)
                break
        self.add(name, cls, scope, described=described, code=body)

    def _made(self, call: ast.Call, scope: Scope) -> None:
        """A tool made by a call: a wrapper around a function, a tool class, or a library's."""
        repo, tail = self.repo, _dotted(call.func).split(".")[-1]
        found = repo.settle(call.func, scope)
        origin = found.value if found.kind == "outside" else ""
        if _MCP.search(tail) or _MCP.search(origin):
            self.no(MCP_WHY, call, scope)
        elif found.kind == "class":
            self._class(found.value, found.scope, call, scope)
        elif tail == "as_tool":
            given = kw(call, "tool_name", "name")
            words = kw(call, "tool_description", "description")
            name = self._named(given, "", scope, call)
            if name:
                self.add(name, call, scope, described=self._says(words, scope))
            elif given is None:
                self.no("an agent used as a tool is named at run time", call, scope)
        elif tail == "pydantic_function_tool":
            model = _dotted(call.args[0]) if call.args else ""
            name = self._named(kw(call, "name"), model.split(".")[-1], scope, call)
            if name:
                self.add(name, call, scope)
        elif tail == "create_retriever_tool":
            name = self._named(arg(call, 1, "name"), "", scope, call)
            words = arg(call, 2, "description")
            if name:
                self.add(name, call, scope, described=self._says(words, scope))
        elif TOOL_MAKERS.search(origin) or tail in ("Tool", "StructuredTool", "from_function"):
            self._wrapped(call, scope, origin)
        elif tail == "FunctionTool" and origin.startswith("agents."):
            name = self._named(arg(call, 0, "name"), "", scope, call)
            words = arg(call, 1, "description")
            if name:
                self.add(name, call, scope, described=self._says(words, scope))
        elif origin and tail[:1].isupper():
            if tail.endswith("Toolkit"):
                self.no(f"{tail} makes its tools at run time", call, scope)
                return
            # A library's own tool: hosted ones by the name their maker gives them, else its class.
            hosted = origin.startswith(("agents.", "pydantic_ai.")) and tail.endswith("Tool")
            name = re.sub(r"(?<=[a-z])(?=[A-Z])", "_", tail[:-4]).lower() if hosted else tail
            given = repo.string(kw(call, "name"), scope)
            self.add(given or name, call, scope)
        else:
            self.no(f"a tool in the list comes from a call to {code(call.func)}()", call, scope)

    def _wrapped(self, call: ast.Call, scope: Scope, origin: str) -> None:
        """Tool(...), StructuredTool.from_function(...), tool(fn), function_tool(fn)."""
        fn = kw(call, "func", "function", "coroutine", "fn")
        langchain = _dotted(call.func).split(".")[-1] == "Tool" and "pydantic_ai" not in origin
        given, words = kw(call, "name", "name_override"), kw(call, "description")
        if langchain:
            given, words = given or arg(call, 0, "name"), words or arg(call, 2, "description")
            fn = fn or arg(call, 1, "func")
        elif fn is None and call.args:
            fn = call.args[0]
        target = self.repo.settle(fn, scope) if fn is not None else Settled("unknown")
        if target.kind == "def" and given is None:
            self.function(target.value, target.scope, call, scope)
            return
        name = self._named(given, "", scope, call)
        if not name:
            if given is None:
                self.no("a tool in the list is made at run time", call, scope)
            return
        described, body = self._says(words, scope), None
        if target.kind == "def":
            body = (target.scope.module.scopes[target.value], target.value)
            if described is None:
                described = bool((ast.get_docstring(target.value) or "").strip())
        self.add(name, call, scope, described=described, code=body)

    def _schema(self, node: ast.Dict, scope: Scope) -> None:
        """A tool written as the dict the OpenAI and Anthropic APIs take."""
        if any(k is None for k in node.keys):
            self.no("a tool in the list spreads a dict set elsewhere", node, scope)
            return
        keys = pairs(node)
        kind = self.repo.string(keys.get("type"), scope) or ""
        if _MCP.search(kind):
            self.no(MCP_WHY, node, scope)
            return
        inner = keys.get("function")
        if inner is not None:
            found = self.repo.settle(inner, scope)
            if found.kind == "value" and isinstance(found.value, ast.Dict):
                self._schema(found.value, found.scope)
            else:
                self.no("a tool in the list is made at run time", node, scope)
            return
        hosted = bool(kind) and kind not in ("function", "custom")
        if "name" not in keys and hosted:
            self.add(_VERSIONED.sub("", kind), node, scope, described=True)
            return
        if "name" not in keys:
            self.no("a tool in the list has no name this scan can read", node, scope)
            return
        name = self._named(keys["name"], "", scope, node)
        if name:
            described = True if hosted else self._says(keys.get("description"), scope) or False
            body = self.repo.named_function(name, scope.module, self.scope.module)
            self.add(name, node, scope, described=described, code=body)


# Python: the agents.


class _PyAgents:
    """Every agent one Python file makes."""

    def __init__(self, repo: Repo, module: Module, out: Found):
        self.repo, self.module, self.out = repo, module, out
        self.made: list[Agent] = []
        self.keys: set[tuple] = set()  # each agent's library and list
        self.plain: list[tuple[ast.Call, Scope]] = []
        self.with_tools: set[int] = set()  # the scopes that hold a call with tools

    def read(self) -> None:
        for call, scope, var in self.module.calls:
            try:
                self._call(call, scope, var)
            except RecursionError:
                self._unread(call, TOO_DEEP)
        for call, scope in self.plain:
            # The last call of a loop, which asks for the answer with no tools, is the same agent.
            if id(scope) not in self.with_tools:
                self.out.plain_calls.append(
                    Unread(self.module.rel, call.lineno, "a model call with no tools")
                )
        self.out.agents += self.made

    def _unread(self, call: ast.Call, why: str) -> None:
        """A part of the file, and of no agent, that could not be read."""
        self.out.unread.append(Unread(self.module.rel, call.lineno, why))

    def _name(self, given: str | None, var: str, scope: Scope) -> str:
        if given and given.strip():
            return " ".join(given.split())
        var = var.split(".")[-1]
        if var and var.lower() not in GENERIC:
            return var
        return scope.function() or file_name(self.module.rel)

    def _start(self, call: ast.Call, scope: Scope, library: str) -> tuple[Agent, _List]:
        agent = Agent("", library, self.module.rel, call.lineno, node=call)
        return agent, _List(self.repo, library, scope, call.lineno)

    def _keep(self, agent: Agent, reader: _List, part: bool = False) -> None:
        agent.add(reader.tools, reader.unread)
        key = (
            agent.library,
            tuple((t.name, t.file, t.line) for t in agent.tools),
            tuple((u.file, u.why) for u in agent.unread),
        )
        if part and key in self.keys:
            return  # the same list given again: a loop's second call, a graph's ToolNode
        self.keys.add(key)
        self.made.append(agent)

    def _path(self, func: ast.AST, scope: Scope) -> tuple[Settled, str]:
        """What a callee comes to, and its dotted path: `create`, set to
        `client.chat.completions.create`, has that path."""
        found = self.repo.settle(func, scope)
        aliased = found.kind == "value" and isinstance(found.value, ast.Attribute)
        return found, (_dotted(found.value) if aliased else "") or _dotted(func)

    def _call(self, call: ast.Call, scope: Scope, var: str) -> None:
        found, dotted = self._path(call.func, scope)
        origin = found.value if found.kind == "outside" else ""
        tail, root = dotted.split(".")[-1], origin.split(".")[0]
        if origin == "functools.partial" and call.args:
            # The call it will make, with the arguments given here.
            made = ast.Call(func=call.args[0], args=call.args[1:], keywords=call.keywords)
            self._call(ast.copy_location(made, call), scope, var)
            return
        if origin == "dataclasses.replace" and call.args:
            self._clone(call, call.args[0], scope, var)
            return
        holder = scope.holder() if _is_super_init(call.func) else None
        if found.kind == "class" or holder is not None:
            holder = holder or found.scope.module.scopes[found.value]
            origin, sets = self._built_on(holder)
            if origin and sets != (found.kind != "class"):
                return  # a class with an __init__ of its own says its tools there
            var = var if found.kind == "class" else holder.node.name
            tail, root = origin.split(".")[-1], origin.split(".")[0]
        if re.search(r"^agents(\.\w+)*\.(Realtime|Sandbox)?Agent$", origin):
            self._openai_agent(call, scope, var)
        elif root == "pydantic_ai" and origin.endswith(".Agent"):
            self._pydantic(call, scope, var)
        elif root == "crewai" and origin.endswith((".Agent", ".LiteAgent")):
            self._crew(call, scope, var)
        elif root == "crewai" and origin.endswith((".Task", ".Crew")):
            self._crew_part(call, scope, origin.endswith(".Task"))
        elif (
            root.startswith(("langchain", "langgraph"))
            or tail in ("bind_tools", "bind_functions")
            or (tail == "bind" and kw(call, "tools", "functions") is not None)
        ):
            if not self._langchain(call, scope, var, origin.split(".")[-1] or tail):
                self._other(call, found, dotted)
        elif _OPENAI_CALL.search(dotted):
            self._sdk(call, scope, var, OPENAI)
        elif _ANTHROPIC_CALL.search(dotted):
            self._sdk(call, scope, var, ANTHROPIC)
        elif tail == "clone" and isinstance(call.func, ast.Attribute):
            self._clone(call, call.func.value, scope, var)
        elif tail in _RUNS and isinstance(call.func, ast.Attribute):
            self._run(call, scope)
        else:
            self._other(call, found, dotted)

    def _built_on(self, holder: Scope) -> tuple[str, bool]:
        """The library's agent class that a class of this repo is built on, or "", and whether
        the repo's own class has an `__init__`."""
        line = self.repo.lineage(holder)
        sets = any("__init__" in at.names for at in line)
        for at in line:
            for base in at.node.bases:
                origin = self.repo.origin(base, at.parent)
                if re.search(r"^(agents|pydantic_ai|crewai)\..*\b\w*Agent$", origin):
                    return origin, sets
        return "", sets

    def _run(self, call: ast.Call, scope: Scope) -> None:
        """`agent.run(..., toolsets=[...])` and its like: tools for one run of an agent."""
        for word in ("toolsets", "tools", "builtin_tools"):
            given = kw(call, word)
            if given is not None and not empty(given) and "pydantic_ai" in self.module.text:
                self.out.later.append((call.func.value, scope, word, given, call, PYDANTIC))

    def _other(self, call: ast.Call, found: Settled, dotted: str) -> None:
        """A library's call that is given tools and is none this module knows: said, not passed
        over."""
        given = kw(call, *_TOOL_WORDS)
        if given is None or empty(given):
            return
        if found.kind == "outside":
            root, tail = found.value.split(".")[0], found.value.split(".")[-1]
            known = (
                "langchain",
                "langgraph",
                "agents",
                "pydantic_ai",
                "crewai",
                "openai",
                "anthropic",
            )
            if not root.startswith(known) or tail in _NO_AGENT:
                return
        elif found.kind == "value" and isinstance(found.value, ast.Attribute):
            base = found.value
            while isinstance(base, ast.Attribute):
                base = base.value
            client = self.repo.settle(base, found.scope)
            made = client.value.func if isinstance(client.value, ast.Call) else None
            origin = self.repo.origin(made, client.scope) if made is not None else ""
            if not origin.startswith(("openai.", "anthropic.")) or not _SDK_OTHER.search(dotted):
                return
        else:
            return
        self._unread(call, f"{code(call.func)}() is given tools, and this scan does not read it")

    def _beside(self, reader: _List, scope: Scope, var: str) -> None:
        """`agent.tools = [...]` and `agent.tools.append(x)`, after the agent is made."""
        if not var:
            return
        key, servers = f"{var}.tools", f"{var}.mcp_servers"
        for where in {id(s): s for s in (scope, scope.holder()) if s is not None}.values():
            for bind in where.names.get(key, []):
                if bind.kind == "value":
                    reader.all(bind.value, bind.scope)
                else:
                    reader.no(RUNTIME_WHY)
            for row in where.added.get(key, []):
                reader.put(*row)
            for bind in where.names.get(servers, []):
                if not (bind.kind == "value" and empty(bind.value)):
                    reader.no(MCP_WHY, bind.value, bind.scope)
            for item, one, at in where.added.get(servers, []):
                if one is not None:
                    reader.no(MCP_WHY, item, at)

    def _spread(self, call: ast.Call, reader: _List, scope: Scope) -> None:
        """An agent whose arguments come from a dict: its tools may be in there."""
        spread = splat(call)
        if spread is not None and kw(call, "tools") is None:
            self._from_dict(spread, reader, scope)

    def _from_dict(self, spread: ast.AST, reader: _List, scope: Scope) -> bool:
        """The `tools` of a spread dict the code spells out. False when there are none in it."""
        found = self.repo.settle(spread, scope)
        name = spread.id if isinstance(spread, ast.Name) else ""
        owner = scope.owner(name) if name else None
        later = owner.names.get(f"{name}[tools]", []) if owner is not None else []
        given = None
        known = found.kind == "value"
        if known and isinstance(found.value, ast.Dict):
            given = pairs(found.value).get("tools")
            known = all(k is not None for k in found.value.keys)
        elif known and isinstance(found.value, ast.Call) and _dotted(found.value) == "dict":
            given = kw(found.value, "tools")
            known = splat(found.value) is None and not found.value.args
        else:
            known = False
        reader.all(given, found.scope or scope)
        for bind in later:
            reader.all(bind.value, bind.scope)
        if not known and given is None and not later:
            reader.no(f"its arguments come from **{code(spread)}", spread, scope)
        return given is not None or bool(later) or not known

    def _servers(self, call: ast.Call, reader: _List, scope: Scope, *names: str) -> None:
        servers = kw(call, *names)
        if servers is not None and not empty(servers):
            reader.no(MCP_WHY, servers, scope)

    def _openai_agent(self, call: ast.Call, scope: Scope, var: str) -> None:
        agent, reader = self._start(call, scope, OPENAI_AGENTS)
        agent.name = self._name(self.repo.string(arg(call, 0, "name"), scope), var, scope)
        reader.all(kw(call, "tools"), scope)
        self._beside(reader, scope, var)
        self._servers(call, reader, scope, "mcp_servers")
        given = kw(call, "capabilities")
        self._extras(given, "capability", reader, scope)
        if given is None and _dotted(call).endswith("SandboxAgent"):
            reader.no(SANDBOX_WHY, call, scope)
        self._spread(call, reader, scope)
        agent.handoffs = self._handoffs(kw(call, "handoffs"), scope)
        for item, one, at in scope.added.get(f"{var}.handoffs", []) if var else []:
            whole = ast.List(elts=[item], ctx=ast.Load()) if one else item
            agent.handoffs += self._handoffs(whole, at) if one is not None else []
        self._keep(agent, reader)

    def _handoffs(self, given: ast.AST | None, scope: Scope) -> list[str]:
        found = self.repo.settle(given, scope) if given is not None else Settled("unknown")
        names = []
        for item in getattr(found.value, "elts", []) if found.kind == "value" else []:
            if isinstance(item, ast.Call) and _dotted(item).split(".")[-1] == "handoff":
                item = arg(item, 0, "agent") or item
            to = self.repo.settle(item, found.scope)
            called = to.value if to.kind == "value" and isinstance(to.value, ast.Call) else None
            ours = called and self.repo.origin(called.func, to.scope).startswith("agents.")
            given = (arg(called, 0, "name") if ours else kw(called, "name")) if called else None
            name = self.repo.string(given, to.scope)
            names.append(name or code(item))
        return names

    def _clone(self, call: ast.Call, first: ast.AST, scope: Scope, var: str) -> None:
        """`agent.clone(name=...)`, or `dataclasses.replace(agent, name=...)`: an OpenAI Agents
        agent with the first one's tools or its own."""
        base = self.repo.settle(first, scope)
        if base.kind != "value" or not isinstance(base.value, ast.Call):
            return
        if not re.search(r"^agents\..*\bAgent$", self.repo.origin(base.value.func, base.scope)):
            return
        agent, reader = self._start(call, scope, OPENAI_AGENTS)
        agent.name = self._name(self.repo.string(kw(call, "name"), scope), var, scope)
        for made, where in ((call, scope), (base.value, base.scope)):
            if kw(made, "tools") is not None:
                reader.all(kw(made, "tools"), where)
                break
        for made, where in ((call, scope), (base.value, base.scope)):
            if kw(made, "mcp_servers") is not None:
                self._servers(made, reader, where, "mcp_servers")
                break
        self._keep(agent, reader)

    def _pydantic(self, call: ast.Call, scope: Scope, var: str) -> None:
        agent, reader = self._start(call, scope, PYDANTIC)
        agent.name = self._name(self.repo.string(kw(call, "name"), scope), var, scope)
        for name in ("tools", "builtin_tools", "native_tools"):
            reader.all(kw(call, name), scope)
        self._servers(call, reader, scope, "mcp_servers")
        reader.toolsets(kw(call, "toolsets"), scope)
        self._extras(kw(call, "capabilities"), "capability", reader, scope)
        self._spread(call, reader, scope)
        self._keep(agent, reader)

    def _crew(self, call: ast.Call, scope: Scope, var: str) -> None:
        agent, reader = self._start(call, scope, CREWAI)
        role = self.repo.string(kw(call, "role"), scope)
        agent.name = self._name(role if role and len(role.strip()) <= 40 else None, var, scope)
        reader.all(kw(call, "tools"), scope)
        self._servers(call, reader, scope, "mcps", "apps")
        for name, why in (
            ("allow_delegation", "allow_delegation adds tools that hand work to other agents"),
            ("allow_code_execution", "allow_code_execution adds a tool that runs code"),
            ("multimodal", "multimodal adds a tool that looks at images"),
        ):
            on = kw(call, name)
            if on is not None and not (isinstance(on, ast.Constant) and not on.value):
                reader.no(why, on, scope)
        self._beside(reader, scope, var)
        self._spread(call, reader, scope)
        self._keep(agent, reader)

    def _crew_part(self, call: ast.Call, scope: Scope, task: bool) -> None:
        """A Task may bring tools for its agent, and a Crew a manager with tools of its own."""
        given = kw(call, "tools")
        if task and given is not None and not empty(given):
            self.out.later.append((kw(call, "agent"), scope, "tools", given, call, CREWAI))
        elif not task and kw(call, "manager_llm") is not None:
            self._unread(call, "the crew's manager gets tools that hand work to its agents")

    def _langchain(self, call: ast.Call, scope: Scope, var: str, tail: str) -> bool:
        """An agent, or a part of one, that LangChain or LangGraph makes. False for neither."""
        supervisor = tail == "create_supervisor"
        if tail in _LC_MAKERS or supervisor or _LC_OWN.search(tail):
            agent, reader = self._start(call, scope, LANGCHAIN)
            named = self.repo.string(kw(call, "name", "supervisor_name"), scope)
            agent.name = self._name(named, var, scope)
            at = _LC_MAKERS.get(tail, len(call.args))
            reader.all(arg(call, at, "tools"), scope)
            reader.all(kw(call, "extra_tools"), scope)
            if supervisor:
                agent.handoffs = self._handoffs(arg(call, 0, "agents"), scope)
                reader.no("create_supervisor adds a tool that hands work to each agent")
            elif tail not in _LC_MAKERS:
                reader.no(f"{tail} makes tools of its own at run time")
            self._extras(kw(call, "middleware"), "middleware", reader, scope)
            self._beside(reader, scope, var)
            self._spread(call, reader, scope)
            self._keep(agent, reader)
        elif tail in _LC_PARTS and (call.args or call.keywords):
            given = arg(call, _LC_PARTS[tail], "tools", "functions")
            if given is None:
                return True
            agent, reader = self._start(call, scope, LANGCHAIN)
            # bind_tools is set to a model's name, so the function around it says more.
            bound = tail.startswith("bind") or tail == "ToolNode"
            agent.name = (scope.function() if bound else "") or self._name(None, var, scope)
            reader.all(given, scope)
            self._keep(agent, reader, part=True)
        else:
            return False
        return True

    def _extras(self, given: ast.AST | None, what: str, reader: _List, scope: Scope) -> None:
        """Middleware and capabilities: each may bring tools that only a run would show."""
        if given is None:
            return
        found = self.repo.settle(given, scope)
        if found.kind != "value" or not isinstance(found.value, (ast.List, ast.Tuple)):
            reader.no(f"its {what} may add tools of its own", given, scope)
            return
        for item in found.value.elts:
            made = self.repo.settle(item, found.scope)
            name = _dotted(made.value).split(".")[-1] if isinstance(made.value, ast.Call) else ""
            if name in ("Compaction", "Memory") and reader.library == OPENAI_AGENTS:
                continue  # a sandbox's own, with no tools
            if name == "NativeTool" and made.value.args:
                reader.one(made.value.args[0], made.scope)
            elif name not in _NO_TOOLS:
                called = name or _dotted(item)
                which = f"the {what} {called}" if called else f"a {what} set at run time"
                reader.no(f"{which} may add tools of its own", item, found.scope)

    def _sdk(self, call: ast.Call, scope: Scope, var: str, library: str) -> None:
        """A call to a model's API. Twilio, among others, has a `messages.create` too, so the
        call must name a model or tools, or spread its arguments in a file that uses the SDK."""
        spread = splat(call)
        named = any(k.arg in ("model", "tools", "functions") for k in call.keywords)
        root = "anthropic" if library == ANTHROPIC else "openai"
        if not named and (spread is None or root not in self.module.text.lower()):
            return
        agent, reader = self._start(call, scope, library)
        given = kw(call, "tools") or kw(call, "functions")  # `functions` is the API's older word
        for word in ("tools", "functions"):
            reader.all(kw(call, word), scope)
        has = given is not None and not isinstance(given, ast.Constant)
        if given is None and spread is not None:
            has = self._from_dict(spread, reader, scope)
            if has and not reader.tools and kw(call, "tools") is None and reader.unread:
                # A thin wrapper around the API: no tools are known, so it is no agent yet.
                why = f"a model call takes its arguments from **{code(spread)}"
                self.out.unread.append(Unread(self.module.rel, call.lineno, why))
                return
        if kw(call, "mcp_servers") is not None:
            has = True
            self._servers(call, reader, scope, "mcp_servers")
        if not has or not (reader.tools or reader.unread):
            self.plain.append((call, scope))
            return
        self.with_tools.add(id(scope))
        agent.name = self._name(None, var, scope)
        self._keep(agent, reader, part=True)


def file_name(rel: str) -> str:
    """What a file is called when nothing in it names the agent: its folder for `route.ts`."""
    parts = rel.split("/")
    stem = parts[-1].split(".")[0]
    if stem.lower() in GENERIC and stem != "agent" and len(parts) > 1:
        return parts[-2].strip("[]().") or stem
    return stem


# TypeScript and JavaScript: the agents.


class _JsList:
    """Reads one agent's tools value in a Script into tools and unread parts."""

    def __init__(self, repo: Repo, library: str, script: Script, at: int):
        self.repo, self.library, self.script, self.at = repo, library, script, at
        self.tools: list[Tool] = []
        self.unread: list[Unread] = []
        self.seen: set[tuple] = set()
        self.open: set[tuple] = set()

    def no(self, why: str, script: Script, at: int) -> None:
        self.unread.append(Unread(script.rel, script.line(at), why))

    def add(self, name: str, script: Script, at: int, **more) -> None:
        tool = Tool(name, script.rel, script.line(at), library=self.library, **more)
        self.tools.append(tool)

    def follow(
        self, script: Script, a: int, b: int, hops: int = 0, via: list | None = None
    ) -> tuple | None:
        """A name's value, in this file or the file it is imported from: (script, a, b), or None
        when it was not found. Not a name: the span itself. `via` gets each name passed."""
        a, b = script.trim(a, b)
        name = script.name(a, b)
        if not name:
            return script, a, b
        if hops > MAX_HOPS:
            return None
        if via is not None:
            via.append((script, name, a))
        spans = script.declared(name, a)
        if spans is None:
            return None
        if len(spans) == 1 and spans[0][0] < spans[0][1]:
            return self.follow(script, *spans[0], hops + 1, via)
        if spans or name not in script.imports:
            return None
        module, inner = script.imports[name]
        rel = self.repo.js_local(module, script.rel)
        other = self.repo.script(rel) if rel else None
        if other is None or inner in ("*", "default"):
            return None
        end = len(other.mask)
        if via is not None:
            via.append((other, inner, end))
        spans = other.declared(inner, end) or []
        if len(spans) != 1 or spans[0][0] >= spans[0][1]:
            return None
        return self.follow(other, *spans[0], hops + 1, via)

    def called(self, script: Script, a: int, b: int) -> tuple[str, int] | None:
        """The callee's dotted name and its opening bracket, when a span is one call."""
        m = re.match(r"(?:await\s+)?(?:new\s+)?([\w$.]+)\s*(?:<[^()]*>)?\s*\(", script.mask[a:b])
        if m is None:
            return None
        paren = a + m.end() - 1
        return (m.group(1), paren) if script.pairs.get(paren) == b - 1 else None

    def _why(self, script: Script, a: int, b: int) -> str:
        """Why a span that is no object, list or tool cannot be read."""
        text = " ".join(script.mask[a:b].split())
        call = self.called(script, a, b)
        name = script.name(a, b)
        if name:
            if script.declared(name, a) is None:
                return f"{name} is handed in as an argument"
            home = re.split(r"[?#]", script.imports.get(name, ("", ""))[0])[0]
            if home:
                home = re.sub(r"//[^/]*@", "//", home)
                return f"{name} comes from {home}, not followed from here"
            return f"where {name} is set was not found, or it is set at run time"
        if _MCP.search(text):
            return MCP_WHY
        if call:
            callee = call[0]
            base = callee.split(".")[0]
            if self._is_mcp(script, base, a):
                return MCP_WHY
            return f"the list comes from a call to {callee}()"
        return RUNTIME_WHY

    def _is_mcp(self, script: Script, base: str, at: int) -> bool:
        spans = script.declared(base, at) or []
        texts = [script.mask[a:b] for a, b in spans] + [script.imports.get(base, ("", ""))[0]]
        return any(_MCP.search(t) for t in texts)

    def all(self, script: Script, a: int, b: int) -> None:
        """Each tool of a list or an object, and what the file adds to it by name later."""
        via: list[tuple] = []
        found = self.follow(script, a, b, via=via)
        if found is None:
            self.no(self._why(script, *script.trim(a, b)), script, a)
        else:
            key = (found[0].rel, *found[1:])
            if key in self.open:  # a list made from itself
                self.no(RUNTIME_WHY, script, a)
            elif key not in self.seen:
                self.seen.add(key)
                self.open.add(key)
                self._all(*found)
                self.open.discard(key)
        for where, name, at in via:
            self.changes(where, name, at)

    def _all(self, where: Script, a: int, b: int) -> None:
        text = where.mask[a : min(b, a + 20)]
        if text in ("undefined", "null", ""):
            return
        if text[0] == "{" and where.pairs.get(a) == b - 1:
            self._object(where, a)
        elif text[0] == "[" and where.pairs.get(a) == b - 1:
            for x, y in where.split(a + 1, b - 1):
                self._item(where, x, y)
        else:
            self.no(self._why(where, a, b), where, a)

    def _item(self, script: Script, a: int, b: int) -> None:
        a, b = script.trim(a, b)
        if script.mask.startswith("...", a):
            self.all(script, a + 3, b)
        else:
            self.one(script, a, b, "")

    def changes(self, script: Script, name: str, at: int) -> None:
        """`tools.search = tool({...})`, `tools.push(x)`, `Object.assign(tools, more)` and
        `tools = {...}`, after the name is first set."""
        for how, key, a, b in script.changed(name, at):
            mark = (script.rel, how, key, a)
            if mark in self.seen:
                continue
            self.seen.add(mark)
            if how == "key":
                self.one(script, a, b, key)
            elif how == "item":
                self._item(script, a, b)
            elif how == "all":
                self.all(script, a, b)
            else:
                self.no(f"{name} is changed at run time", script, a)

    def _object(self, script: Script, brace: int) -> None:
        """The Vercel AI SDK's tools object: each key is the name the model sees."""
        keys, spreads = script.props(brace)
        for name, (a, b) in keys.items():
            self.one(script, a, b, name)
        for a, b in spreads:
            if script.mask[a] == "[":
                self.no("a tool's name is made at run time", script, a)
            else:
                self.all(script, a, b)

    def one(self, script: Script, a: int, b: int, key: str) -> None:
        """One tool: `tool({...})`, a name set to one, or, under a key, whatever it holds."""
        at = script.trim(a, b)[0]
        found = self.follow(script, a, b)
        call = self.called(*found) if found else None
        if call is None and key and found and found[0].mask[found[1] : found[1] + 1] == "{":
            # The AI SDK takes the plain object too: tool() only gives it a type.
            keys, spreads = found[0].props(found[1])
            if {"description", "inputSchema", "parameters", "execute", "generate"} & set(keys):
                self._tool(found[0], found[1], keys, spreads, key)
                return
        if call is None:
            if key:
                self.add(key, script, at)
            else:
                self.no(self._why(script, *script.trim(a, b)), script, at)
            return
        where, a, b = found
        callee, paren = call
        module, real = where.imports.get(callee.split(".")[0], ("", ""))
        real = callee.split(".")[-1] if "." in callee else real
        args = where.args(paren)
        given = where.trim(*args[0])[0] if args else -1
        is_object = given >= 0 and where.mask[given] == "{"
        ours = module in ("ai", "@ai-sdk/provider-utils") or module.startswith("@openai/agents")
        if ours and real in ("tool", "dynamicTool") and is_object:
            self._tool(where, a, *where.props(given), key)
        elif _MCP.search(callee):
            self.no(MCP_WHY, where, a)
        elif real == "asTool" and not key:
            keys = where.props(given)[0] if is_object else {}
            name = self._text(where, keys.get("toolName"))
            if name:
                self.add(name, where, a)
            else:
                self.no("an agent used as a tool is named at run time", where, a)
        elif key:
            self.add(key, script, at)
        elif ours and real.endswith("Tool"):
            name = re.sub(r"(?<=[a-z])(?=[A-Z])", "_", real[: -len("Tool")]).lower()
            self.add(name, where, a)
        else:
            self.no(f"a tool in the list comes from a call to {callee}()", where, a)

    def _tool(self, script: Script, at: int, keys: dict, spreads: list, key: str) -> None:
        """A tool from its object: its name, whether it is described, what it runs, its schema."""
        described = None if spreads else False
        if "description" in keys:
            x, y = script.trim(*keys["description"])
            described = script.string(x) != "" if y - x == 2 else True
        run = keys.get("execute") or keys.get("generate")
        name = key or self._text(script, keys.get("name"))
        if not name and run:
            name = script.name(*run)
        if not name:
            self.no("a tool's name is made at run time", script, at)
            return
        schema = keys.get("inputSchema") or keys.get("parameters")
        self.add(name, script, at, described=described, code=(script, run), schema=schema)

    def _text(self, script: Script, span: tuple | None) -> str:
        found = self.follow(script, *span) if span else None
        return (found[0].string(found[1]) or "") if found else ""


_VERCEL_CALLS = {"generateText", "streamText", "generateObject", "streamObject", "streamUI"}
_VERCEL_AGENTS = {"ToolLoopAgent", "Experimental_Agent", "Agent"}
_VERCEL_HOMES = {"ai", "ai/rsc", "@ai-sdk/rsc"}
# Calls of these libraries that check, list or name tools, and hand them to no model.
_JS_NO_AGENT = re.compile(r"(experimental_)?(get|validate|safeValidate|convert|toolNamespace)")
_PATH = re.compile(r"(?<![\w$.])[A-Za-z_$][\w$.]*")
_LOADS = re.compile(r"\bimport\(\s*(?=['\"`])")


def _js_agents(repo: Repo, script: Script, out: Found) -> None:
    """Every agent one TypeScript or JavaScript file makes with the two libraries read here."""
    names, other = {}, set()
    for name, (module, real) in script.imports.items():
        if module in _VERCEL_HOMES:
            library, known = VERCEL, _VERCEL_CALLS | _VERCEL_AGENTS
        elif module.startswith("@openai/agents"):
            library, known = OPENAI_AGENTS, {"Agent", "RealtimeAgent", "SandboxAgent"}
        else:
            continue
        if real == "*":
            names.update({f"{name}.{r}": (library, r) for r in known})
        elif real in known:
            names[name] = (library, real)
        elif not _JS_NO_AGENT.match(real):
            other.add(name)
    _js_aliases(script, names)
    classes = _js_classes(script, names)
    homes = {module for module, _ in script.imports.values()}
    for m in _LOADS.finditer(script.mask):
        module = script.string(m.end()) or ""
        if (module in _VERCEL_HOMES or module.startswith("@openai/agents")) and module not in homes:
            why = f"{module} is loaded at run time, and what is made with it is not followed"
            out.unread.append(Unread(script.rel, script.line(m.start()), why))
    if not (names or other):
        return
    for m in _PATH.finditer(script.mask):
        made = m.group().endswith(".create")
        called = m.group()[: -len(".create")] if made else m.group()
        if called == "super":
            inside = [c for c in classes if c[0] < m.start() < c[1]]
            called, made = (inside[-1][2], True) if inside else (called, made)
        if called not in names and called not in other:
            continue
        paren = script.opening(m.end())
        args = script.args(paren) if paren >= 0 else []
        at = m.start()
        if called in other:
            a = script.trim(*args[0])[0] if args else -1
            if a >= 0 and script.mask[a] == "{" and "tools" in script.props(a)[0]:
                why = f"{called}() is given tools, and this scan does not read it"
                out.unread.append(Unread(script.rel, script.line(at), why))
            continue
        library, real = names[called]
        if real[:1].isupper() and not (
            made or re.search(r"\bnew\s*$", script.mask[max(0, at - 20) : at])
        ):
            continue
        if not args:
            continue
        a, b = script.trim(*args[0])
        reader = _JsList(repo, library, script, at)
        via: list[tuple] = []
        found = reader.follow(script, a, b, via=via)
        if found is None or found[0].mask[found[1]] != "{":
            why = "its options come from elsewhere"
            out.unread.append(Unread(script.rel, script.line(at), f"{called}: {why}"))
            continue
        where, brace, _ = found
        keys, spreads = where.props(brace)
        if "tools" in keys:
            reader.all(where, *keys["tools"])
        for a, b in spreads:
            # What is spread before `tools` is set is replaced by it.
            if "tools" not in keys or a > keys["tools"][0]:
                _spread_tools(reader, where, a, b)
        for options, name, x in via:
            _late_options(reader, options, name, x)
        if real == "SandboxAgent":
            a, b = where.trim(*keys.get("capabilities", (0, 0)))
            if where.mask[a:b].replace(" ", "") != "[]":
                why = "its capabilities may add tools of their own"
                reader.no(why if a else SANDBOX_WHY, where, a or brace)
        var = _js_var(script, at)
        if var and real not in _VERCEL_CALLS:
            reader.changes(script, f"{var}.tools", at)
        if "mcpServers" in keys:
            a, b = where.trim(*keys["mcpServers"])
            if where.mask[a:b].replace(" ", "") != "[]":
                reader.no(MCP_WHY, where, a)
        if real in _VERCEL_CALLS and not (reader.tools or reader.unread):
            out.plain_calls.append(
                Unread(script.rel, script.line(at), "a model call with no tools")
            )
            continue
        name = reader._text(where, keys.get("name") or keys.get("id"))
        agent = Agent(name or _js_name(script, at), library, script.rel, script.line(at))
        agent.add(reader.tools, reader.unread)
        if "handoffs" in keys:
            a, b = where.trim(*keys["handoffs"])
            parts = where.split(a + 1, b - 1) if where.mask[a : a + 1] == "[" else []
            agent.handoffs = [n for n in (where.name(*p) for p in parts) if n]
        agent.node = (where, brace)
        out.agents.append(agent)


def _is_super_init(func: ast.AST) -> bool:
    """`super().__init__`, however the class names itself in it."""
    return (
        isinstance(func, ast.Attribute)
        and func.attr == "__init__"
        and isinstance(func.value, ast.Call)
        and _dotted(func.value.func) == "super"
    )


def _spread_tools(reader: _JsList, script: Script, a: int, b: int) -> None:
    """`...options`: its tools when it is an object set in the code, else an unread part."""
    found = reader.follow(script, a, b)
    if found is not None and found[0].mask[found[1]] == "{":
        keys, more = found[0].props(found[1])
        if "tools" in keys:
            reader.all(found[0], *keys["tools"])
        if not more:
            return
    reader.no("its options are spread from elsewhere", script, a)


def _late_options(reader: _JsList, script: Script, name: str, at: int) -> None:
    """`options.tools = {...}` and its like, after the options were first set."""
    for how, key, a, b in script.changed(name, at):
        if how == "key" and key == "tools":
            reader.all(script, a, b)
        elif how == "all":
            _spread_tools(reader, script, a, b)
        elif how == "unknown":
            reader.no(f"{name} is changed at run time", script, a)


_ALIAS = re.compile(r"\b(?:const|let|var)\s+([\w$]+)\s*=\s*([\w$.]+)\s*(?=[;\n])")
# wrapAISDK(ai) and its like give back the same module with each call logged.
_WRAPPED = re.compile(
    r"\b(?:const|let|var)\s+(\{[^{}]{0,500}\}|[\w$]+)\s*=\s*[\w$.]+\(\s*([\w$]+)\s*[,)]"
)
_EXTENDS = re.compile(
    r"\bclass\s+([\w$]+)\s*(?:<[^{}()]{0,200}>\s*)?extends\s+([\w$.]+)[^{}()]{0,300}\{"
)


def _js_aliases(script: Script, names: dict) -> None:
    """Other names a file gives the libraries' calls: `const ask = generateText`, or a module
    passed through a wrapper."""
    for m in _WRAPPED.finditer(script.mask):
        module = f"{m.group(2)}."
        whole = {n[len(module) :]: v for n, v in names.items() if n.startswith(module)}
        if not whole:
            continue
        if m.group(1)[0] != "{":
            names.update({f"{m.group(1)}.{real}": v for real, v in whole.items()})
            continue
        for part in m.group(1)[1:-1].split(","):
            real, _, ours = (p.strip() for p in part.partition(":"))
            if real in whole:
                names[ours or real] = whole[real]
    for m in _ALIAS.finditer(script.mask):
        if m.group(2) in names:
            names[m.group(1)] = names[m.group(2)]


def _js_classes(script: Script, names: dict) -> list[tuple[int, int, str]]:
    """The file's own classes built on a library's agent, each with where its body starts and
    ends. One with no `super(...)` of its own is made with the library's options."""
    out = []
    for m in _EXTENDS.finditer(script.mask):
        if m.group(2) in names:
            a = m.end() - 1
            b = script.pairs.get(a, a)
            out.append((a, b, m.group(2)))
            if not re.compile(r"\bsuper\s*\(").search(script.mask, a, b):
                names[m.group(1)] = names[m.group(2)]
    return out


def _js_var(script: Script, at: int) -> str:
    """The name the value made at `at` is set to, or ""."""
    before = script.mask[max(0, at - 200) : at]
    m = re.search(r"\b(?:const|let|var)\s+([\w$]+)\s*(?::[^=;]+)?=\s*(?:await\s+|new\s+)*$", before)
    return m.group(1) if m else ""


def _js_name(script: Script, at: int) -> str:
    var = _js_var(script, at)
    if var and var.lower() not in GENERIC:
        return var
    name = script.function(at)
    return name if name and name.lower() not in GENERIC else file_name(script.rel)


# The whole read.


def _others(repo: Repo, rel: str, text: str, out: Found) -> None:
    """The libraries this file uses that the scan does not read, each named once per repo."""
    js = not rel.endswith(".py")
    known = JS_OTHERS if js else OTHERS
    for m in (_JS_OTHER if js else _PY_OTHER).finditer(text):
        name = known[m.group(1)] + (" in JavaScript or TypeScript" if js else "")
        if name not in {o.why for o in out.others}:
            line = text.count("\n", 0, m.start(1)) + 1
            out.others.append(Unread(rel, line, name))


_LIBRARY = {
    "langchain": LANGCHAIN,
    "agents": OPENAI_AGENTS,
    "crewai": CREWAI,
    "anthropic": ANTHROPIC,
}


def _decorated(repo: Repo, module: Module, by_call: dict, loose: list) -> None:
    """The file's tool functions: those of a pydantic-ai agent or toolset go to it, the rest
    may be in some agent's list."""
    for fn, scope in module.functions:
        for dec in fn.decorator_list:
            func = dec.func if isinstance(dec, ast.Call) else dec
            owner = repo.owner_of(func, scope, "toolset")
            if owner is not None:
                why = f"the toolset that {fn.name}() makes is known only at run time"
                by_call.setdefault(id(owner), []).append(("no", why, fn, scope))
                break
            owner = repo.tool_of(dec, scope)
            if owner is not None:
                by_call.setdefault(id(owner), []).append(("fn", fn, scope))
                break
            maker = repo.makes_tool(dec, scope)
            if maker:
                loose.append((fn, scope, _LIBRARY.get(maker.split("_")[0], "")))
                break
    for call, scope, _ in module.calls:
        # agent.tool(fn) and toolset.add_function(fn), as a call and not a decorator.
        given = arg(call, 0, "func", "function", "tool")
        # agent.tool(retries=2)(fn) too: there the first call has the name and the words.
        by = call.func if isinstance(call.func, ast.Call) else call
        owner = repo.owner_of(by.func, scope, *_ADDS) if given is not None else None
        if owner is None:
            continue
        found = repo.settle(given, scope)
        if by.func.attr == "add_tool":
            row = ("one", given, scope)
        elif by.func.attr != "toolset" and found.kind == "def":
            row = ("fn", found.value, found.scope, by, scope)
        else:
            row = ("no", f"{code(by.func)}() adds what is known only at run time", call, scope)
        by_call.setdefault(id(owner), []).append(row)


def _agent_made(repo: Repo, expr: ast.AST | None, scope: Scope) -> ast.Call | None:
    """The call that makes the agent an expression stands for, through a function that does
    nothing but return it."""
    found = repo.settle(expr, scope) if expr is not None else Settled("unknown")
    for _ in range(3):
        if found.kind != "value" or not isinstance(found.value, ast.Call):
            return None
        made = repo.settle(found.value.func, found.scope)
        if made.kind != "def":
            return found.value
        back = [n.value for n in ast.walk(made.value) if isinstance(n, ast.Return) and n.value]
        if len(back) != 1:
            return None
        found = repo.settle(back[0], made.scope.module.scopes[made.value])
    return None


def _given_later(repo: Repo, out: Found) -> None:
    """The tools a run or a task brings, put with the agent they are for."""
    agents = {id(a.node): a for a in out.agents}
    for owner, scope, word, given, call, library in out.later:
        agent = agents.get(id(_agent_made(repo, owner, scope)))
        reader = _List(repo, library, scope, call.lineno)
        if word == "toolsets":
            reader.toolsets(given, scope)
        else:
            reader.all(given, scope)
        if agent is not None:
            agent.add(reader.tools, reader.unread)
            continue
        why = f"{code(call.func)}() brings tools for an agent this scan could not tell"
        out.unlisted += reader.tools
        out.unread.append(Unread(scope.module.rel, call.lineno, why))


@contextmanager
def _shallow(out: Found, rel: str, line: int = 1):
    """Code nested deeper than Python can follow is one line that says so, never a crash."""
    try:
        yield
    except RecursionError:
        out.unread.append(Unread(rel, line, TOO_DEEP))


def find(root: Path) -> Found:
    """Every agent under `root` with its tools, and all that could not be read."""
    repo, out = Repo(root), Found()
    counts = {"python": 0, "javascript": 0, "tests": 0, "notebooks": 0}
    python, scripts = [], []
    for rel, path in repo.paths.items():
        suffix = path.suffix.lower()
        if suffix == ".ipynb":
            counts["notebooks"] += 1
        if (suffix != ".py" and suffix not in JS) or _BUILT_FILE.search(path.name):
            continue
        if is_test(rel):
            counts["tests"] += 1
            continue
        text = repo.text(rel)
        if text is None:
            continue
        counts["python" if suffix == ".py" else "javascript"] += 1
        _others(repo, rel, text, out)
        if suffix == ".py" and _PY_AGENT.search(text):
            python.append(rel)
        elif suffix in JS and _JS_AGENT.search(text):
            scripts.append(rel)
    counts["unparsed"] = max(0, len(python) + len(scripts) - MAX_PARSED)
    python = python[:MAX_PARSED]
    scripts = scripts[: MAX_PARSED - len(python)]
    modules = [m for m in map(repo.module, python) if m is not None]
    loose: list = []
    for module in modules:
        with _shallow(out, module.rel):
            _decorated(repo, module, repo.decorated, loose)
    for module in modules:
        _PyAgents(repo, module, out).read()
    for agent in out.agents:
        entries = repo.decorated.get(id(agent.node), [])
        if entries:
            reader = _List(repo, agent.library, entries[0][2], agent.line)
            reader.later(entries)
            agent.add(reader.tools, reader.unread)
    _given_later(repo, out)
    for rel in scripts:
        script = repo.script(rel)
        if script is not None and not script.broken:
            with _shallow(out, rel):
                _js_agents(repo, script, out)
    every = [*[t for a in out.agents for t in a.tools], *out.unlisted]
    listed = {id(t.code[1]) for t in every if t.code and t.code[1]}
    for fn, scope, library in loose:
        if id(fn) not in listed:
            reader = _List(repo, library, scope, fn.lineno)
            reader.function(fn, scope)
            out.unlisted += reader.tools
    for agent in out.agents:
        agent.unread.sort(key=lambda u: (u.file, u.line))
    out.agents.sort(key=lambda a: (a.file, a.line))
    counts["capped"] = repo.capped
    counts["big"] = repo.big
    out.counts = counts
    out.unread = list(dict.fromkeys([*out.unread, *repo.failed]))
    out.repo = repo
    return out
