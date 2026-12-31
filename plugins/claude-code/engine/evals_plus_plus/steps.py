"""The agents a repo holds and the tools found for each, read from its code.

Python is read with `ast`, TypeScript and JavaScript as text: nothing is imported, run or sent.
What is found is said, and never that it is all: a tool added while the program runs, or in a way
this does not read, is not there. A part this knows it could not follow is an `Unread`, with its
line and why.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

from evals_plus_plus import jsagents, keys
from evals_plus_plus.source import (
    GENERIC,
    JS,
    MCP,
    MCP_WHY,
    TOOL_MAKERS,
    Agent,
    Found,
    Module,
    Repo,
    Scope,
    Settled,
    Tool,
    Unread,
    arg,
    empty,
    file_name,
    is_test,
    kw,
    operands,
    pairs,
    splat,
)
from evals_plus_plus.suites import _dotted

_BUILT_FILE = re.compile(r"\.d\.[cm]?ts$|\.min\.[cm]?js$")
# Only a file that names one of these is parsed, so a big repo costs a read of its text.
_PY_AGENT = re.compile(
    r"\b(?:from|import)\b[^\n]{0,300}?"
    r"\b(?:langchain|langgraph|agents|pydantic_ai|crewai|openai|anthropic)"
    r"|\.(?:messages|completions|responses|assistants)\.\w+\("
)
_JS_AGENT = re.compile(
    r"""["'](?:npm:/?|https:/{2}esm\.sh/(?:v\d+/)?)?(?:ai|@ai-sdk/rsc|@openai/agents[\w-]{0,20})"""
    r"""(?:@[^"'/\n]{0,40})?(?:(?<=agents)/[\w/-]{1,60}|/rsc)?(?:\?[^"'\n]{0,200})?["']"""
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
# What a call must come to, to make one agent of a library with a class for it.
_AGENTS = {
    OPENAI_AGENTS: re.compile(r"^agents(\.\w+)*\.(Realtime|Sandbox)?Agent$"),
    PYDANTIC: re.compile(r"^pydantic_ai(\.\w+)*\.Agent$"),
    CREWAI: re.compile(r"^crewai(\.\w+)*\.(Lite)?Agent$"),
}
_LIBRARY = {
    "langchain": LANGCHAIN,
    "langgraph": LANGCHAIN,
    "agents": OPENAI_AGENTS,
    "pydantic_ai": PYDANTIC,
    "crewai": CREWAI,
    "openai": OPENAI,
    "anthropic": ANTHROPIC,
}
_MAKERS = {k.split("_")[0] for k in _LIBRARY}
_COPIED = "a copy"
_LC_OWN = re.compile(r"^create_\w*agent(_executor)?$")
_OPENAI_CALL = re.compile(
    r"(^|\.)((chat\.completions|responses)\.(with_(raw|streaming)_response\.)?(create|parse|stream)"
    r"|beta\.assistants\.create|ChatCompletion\.a?create)$"
)
_ANTHROPIC_CALL = re.compile(
    r"(^|\.)messages\.(with_(raw|streaming)_response\.)?(create|stream|parse|tool_runner)$"
)
# A library's own parts that take tools and are no agent: read where an agent lists them.
_NO_AGENT = {"FunctionToolset", "tool_namespace", "FunctionTool", "Tool", "ToolCallLimit"}
_NOT_GIVEN = re.compile(r"\.(NOT_GIVEN|NotGiven|omit|Omit)$")
_VERSIONED = re.compile(r"_\d{8}$")
# Arguments that may bring tools which only a run would show.
_MAY_ADD = {
    "mcp_servers": MCP_WHY,
    "mcps": MCP_WHY,
    "apps": "its apps may add tools",
    "middleware": "its middleware may add tools",
    "capabilities": "its capabilities may add tools",
    "allow_delegation": "it gets tools that hand work to other agents",
    "allow_code_execution": "it gets a tool that runs code",
    "multimodal": "it gets a tool that looks at images",
}
# What a decorator or a wrapper may be told that says nothing of a check or an approval.
_TELLS = {
    *("name", "name_override", "tool_name", "description", "description_override", "func"),
    *("function", "coroutine", "fn", "return_direct", "parse_docstring", "response_format"),
    *("infer_schema", "error_on_invalid_docstring", "strict", "strict_mode", "retries"),
    *("use_docstring_info", "docstring_style", "docstring_format", "takes_ctx", "sequential"),
    *("require_parameter_descriptions", "failure_error_function", "max_retries"),
}
# Parsed files stay in memory, about 0.6 MB each, so a very big repo is read up to here.
MAX_PARSED = 2000
RUNTIME_WHY = "tools made at run time"
_WHY = {
    "param": "tools handed in as an argument",
    "with": "tools opened at run time",
    "outside": "tools from outside this repo",
    "unknown": "tools set in a place that was not found",
}


def _off(given: ast.AST | None) -> bool:
    """Whether an argument is not given, or is None, False or an empty list."""
    return given is None or empty(given) or (isinstance(given, ast.Constant) and not given.value)


def _maker(dec: ast.AST) -> bool:
    """Whether a decorator is `@agent.tool` or `@agent.tool_plain`, called or not."""
    func = dec.func if isinstance(dec, ast.Call) else dec
    return isinstance(func, ast.Attribute) and func.attr in ("tool", "tool_plain")


class _List:
    """Reads the tools one agent is given into tools and parts that could not be followed."""

    def __init__(self, repo: Repo, library: str, scope: Scope, line: int):
        self.repo, self.library = repo, library
        self.scope, self.line = scope, line
        self.tools: list[Tool] = []
        self.unread: list[Unread] = []
        self.seen: set[int] = set()

    def no(self, why: str, node: object = None, scope: Scope | None = None) -> None:
        rel = (scope or self.scope).module.rel
        self.unread.append(Unread(rel, getattr(node, "lineno", 0) or self.line, why))

    def _mcp(self, call: ast.Call, scope: Scope) -> bool:
        """A call on, or to, something named for MCP."""
        return bool(MCP.search(_dotted(call.func) + self.repo.library(call.func, scope)))

    def _lost(self, found: Settled, expr: ast.AST, scope: Scope) -> None:
        """Say why a name could not be followed to a list or a tool."""
        opened = found.kind == "with" and isinstance(found.value, ast.Call)
        if opened and self._mcp(found.value, found.scope):
            self.no(MCP_WHY, expr, scope)
        else:
            self.no(_WHY.get(found.kind, "tools set at run time"), expr, scope)

    def all(self, expr: ast.AST | None, scope: Scope) -> None:
        """Each tool of a list expression. A list met twice is read once."""
        if expr is None or id(expr) in self.seen:
            return
        self.seen.add(id(expr))
        parts: list = []
        if isinstance(expr, (ast.List, ast.Tuple, ast.Set)):
            for item in expr.elts:
                (self.all if isinstance(item, ast.Starred) else self.one)(item, scope)
        elif isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
            parts = operands(expr)
        elif isinstance(expr, ast.BoolOp):
            parts = expr.values
        elif isinstance(expr, ast.IfExp):
            parts = [expr.body, expr.orelse]
        elif isinstance(expr, (ast.Await, ast.Starred, ast.NamedExpr)):
            parts = [expr.value]
        elif isinstance(expr, ast.Call):
            self._from_call(expr, scope)
        elif isinstance(expr, (ast.Name, ast.Attribute)):
            self._from_name(expr, scope)
        elif not _off(expr):
            self.no(RUNTIME_WHY, expr, scope)
        for each in parts:
            self.all(each, scope)

    def _from_call(self, call: ast.Call, scope: Scope) -> None:
        name = call.func.id if isinstance(call.func, ast.Name) else ""
        if name in ("list", "tuple", "sorted", "set") and scope.owner(name) is None:
            for given in call.args[:1]:
                self.all(given, scope)
        elif self._mcp(call, scope):
            self.no(MCP_WHY, call, scope)
        elif not _NOT_GIVEN.search(self.repo.origin(call.func, scope)):
            self.no("tools that come from a call", call, scope)

    def _from_name(self, expr: ast.AST, scope: Scope) -> None:
        found = self.repo.settle(expr, scope)
        if found.kind == "outside" and _NOT_GIVEN.search("." + found.value):
            return
        if found.kind == "many":
            for bind in found.value:
                if bind.kind == "value":
                    self.all(bind.value, bind.scope)
                else:
                    self._lost(Settled(bind.kind, bind.value, bind.scope), expr, scope)
        elif found.kind != "value":
            self._lost(found, expr, scope)
        elif not isinstance(found.value, (ast.Name, ast.Attribute)):
            self.all(found.value, found.scope)
        elif not self._of_agent(found.value, found.scope):
            self._lost(found, expr, scope)
        self.later(_dotted(expr), scope)

    def later(self, name: str, scope: Scope) -> None:
        """What is added to a name after it is set."""
        for how, what, at in self.repo.added(name, scope):
            if how == "def":
                self.function(what, at)
            else:
                (self.one if how == "item" else self.all)(what, at)

    def _of_agent(self, expr: ast.AST, scope: Scope) -> bool:
        """`other.tools`, where `other` is an agent this repo makes: the tools it was given."""
        if not isinstance(expr, ast.Attribute) or expr.attr != "tools":
            return False
        made = self.repo.made(expr.value, scope)
        return made is not None and self.agent(*made)

    def spread(self, e: ast.AST | None, scope: Scope) -> None:
        """The tools in the dict a call spreads with `**`."""
        if e is None:
            return
        found = self.repo.settle(e, scope)
        if isinstance(found.value, ast.Dict):
            held = pairs(found.value)
            self.all(held.get("tools") or held.get("functions"), found.scope)
        elif isinstance(found.value, ast.Call) and _dotted(found.value) == "dict":
            self.all(kw(found.value, "tools"), found.scope)
        else:
            self.no("its arguments come from a dict set elsewhere", e, scope)
        name = f"{_dotted(e)}[tools]"
        owner = scope.owner(name)
        for bind in owner.names[name] if owner is not None else []:
            self.all(bind.value, bind.scope)

    # An agent of a library with a class for one.

    def agent(self, call: ast.Call, scope: Scope) -> bool:
        """What the call that makes an agent gives it. False when it makes none this reads."""
        kind = self.kind(call, scope)
        if kind and id(call) not in self.seen:
            self.seen.add(id(call))
            if kind == _COPIED and kw(call, "tools") is None:
                first = call.func.value if _dotted(call).endswith("clone") else call.args[0]
                made = self.repo.made(first, scope)
                if made is None or not self.agent(*made):
                    self.no("it is a copy of an agent that was not found", call, scope)
                self.later(f"{_dotted(first)}.tools", scope)
                self.later(_dotted(first), scope)
            self.given(call, scope)
        return bool(kind)

    def given(self, call: ast.Call, scope: Scope) -> None:
        for word in ("tools", "builtin_tools", "native_tools"):
            self.all(kw(call, word), scope)
        self.toolsets(kw(call, "toolsets"), scope)
        self.may_add(call, scope)
        if kw(call, "tools") is None:
            self.spread(splat(call), scope)

    def may_add(self, call: ast.Call, scope: Scope) -> None:
        for word, why in _MAY_ADD.items():
            if not _off(kw(call, word)):
                self.no(why, kw(call, word), scope)

    def kind(self, call: ast.Call, scope: Scope) -> str:
        """The library whose agent a call makes, or _COPIED for a copy of one."""
        if id(call) not in self.repo.kinds:
            self.repo.kinds[id(call)] = (call, "")  # x = replace(x): a copy of itself is none
            self.repo.kinds[id(call)] = (call, self._kind(call, scope))
        return self.repo.kinds[id(call)][1]

    def _kind(self, call: ast.Call, scope: Scope) -> str:
        found = self.repo.settle(call.func, scope)
        path = found.value if found.kind == "outside" else ""
        if found.kind == "class":
            path = self.built_on(found.scope.module.scopes[found.value])
        first = None
        if path == "dataclasses.replace" and call.args:
            first = call.args[0]
        elif isinstance(call.func, ast.Attribute) and call.func.attr == "clone":
            first = call.func.value
        if first is not None:
            made = self.repo.made(first, scope)
            if made is not None:
                return _COPIED if self.kind(*made) in (OPENAI_AGENTS, _COPIED) else ""
            ours = OPENAI_AGENTS in frameworks(self.repo, scope.module)
            return _COPIED if ours and kw(call, "tools", "instructions", "handoffs") else ""
        return next((name for name, like in _AGENTS.items() if like.search(path)), "")

    def built_on(self, holder: Scope, own: bool = False) -> str:
        """The library's agent class that a class of this repo is built on, or "". One with an
        `__init__` of its own is read there, when `own` asks for it."""
        line = self.repo.lineage(holder)
        if not own and any("__init__" in at.names for at in line):
            return ""
        paths = [self.repo.origin(base, at.parent) for at in line for base in at.node.bases]
        return next((p for p in paths if any(k.search(p) for k in _AGENTS.values())), "")

    def toolsets(self, given: ast.AST | None, scope: Scope) -> None:
        """pydantic-ai's `toolsets=[...]`."""
        if given is None:
            return
        found = self.repo.settle(given, scope)
        if not isinstance(found.value, (ast.List, ast.Tuple)):
            self.no("its toolsets are set at run time", given, scope)
            return
        for item in found.value.elts:
            made = self.repo.settle(item, found.scope)
            call = made.value if isinstance(made.value, ast.Call) else None
            origin = self.repo.origin(call.func, made.scope) if call else ""
            if origin.endswith(".FunctionToolset"):
                self.all(arg(call, 0, "tools"), made.scope)
                self.later(_dotted(item), found.scope)
            else:
                mcp = MCP.search(origin + _dotted(item))
                self.no(MCP_WHY if mcp else "a toolset is not read", item, found.scope)

    # One tool.

    def add(self, name: str, node: object, scope: Scope, **more) -> None:
        line = getattr(node, "lineno", 0) or self.line
        tool = Tool(keys.shown(name), scope.module.rel, line, library=self.library, **more)
        self.tools.append(tool)

    def one(self, expr: ast.AST, scope: Scope) -> None:
        """One tool of a list."""
        if isinstance(expr, ast.IfExp):
            self.one(expr.body, scope)
            self.one(expr.orelse, scope)
            return
        found = self.repo.settle(expr, scope)
        value, at = found.value, found.scope
        if found.kind == "def":
            self.function(value, at)
        elif found.kind == "class":
            self._class(value, at, None, scope)
        elif found.kind == "outside" and MCP.search(value):
            self.no(MCP_WHY, expr, scope)
        elif found.kind == "outside":
            self.add(value.split(".")[-1], expr, scope)
        elif found.kind != "value":
            self._lost(found, expr, scope)
        elif isinstance(value, ast.Dict):
            self._schema(value, at)
        elif isinstance(value, ast.Call):
            self._made(value, at)
        elif not _off(value):
            self.no(RUNTIME_WHY, expr, scope)

    def _named(self, given: ast.AST | None, default: str, scope: Scope, node: ast.AST) -> str:
        """The name the model sees; "" and an unread part when only a run could say."""
        name = default if given is None else self.repo.string(given, scope)
        if not name:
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

    def function(self, fn: ast.AST, scope: Scope, call: ast.Call | None = None) -> None:
        """A function given as a tool, with the name and words its decorator or wrapper sets."""
        given = words = None
        unsure = False
        decs = fn.decorator_list
        made = [d for d in decs if self.repo.makes_tool(d, scope) or _maker(d)]
        wraps = [w for w in (call, *made) if isinstance(w, ast.Call)]
        for wrap in wraps:
            given = given or kw(wrap, "name", "name_override", "tool_name")
            first = wrap.args[0] if wrap.args else None
            if given is None and self.repo.string(first, scope) is not None:
                given = first
            words = words or kw(wrap, "description", "description_override")
            unsure = unsure or kw(wrap, "args_schema", "use_docstring_info") is not None
            unsure = unsure or splat(wrap) is not None
        name = self._named(given, fn.name, scope, fn)
        if not name:
            return
        described = self._says(words, scope)
        if described is None:
            described = bool((ast.get_docstring(fn) or "").strip()) or (None if unsure else False)
        sure = len(made) == len(decs) and all(k.arg in _TELLS for w in wraps for k in w.keywords)
        for func, at in scope.module.handed.get(fn.name, ()):  # guarded(act) may check first
            maker = self.repo.library(func, at).split(".")[0].split("_")[0]
            sure = sure and (maker in _MAKERS or getattr(func, "attr", "") == "append")
        code = (scope.module.scopes[fn], fn)
        self.add(name, fn, scope, described=described, code=code, sure=sure)

    def _class(self, cls: ast.ClassDef, scope: Scope, call: ast.Call | None, where: Scope) -> None:
        """A tool class of this repo, or a pydantic model given as a schema."""
        inner = scope.module.scopes[cls]

        def held(key: str) -> tuple:
            given = kw(call, key) if call is not None else None
            if given is not None:
                return given, where
            binds = inner.names.get(key) or inner.names.get(f"self.{key}") or []
            one = len(binds) == 1 and binds[0].kind == "value"
            return (binds[0].value, binds[0].scope) if one else (None, inner)

        given, at = held("name")
        name = self._named(given, cls.name, at, cls)
        if not name:
            return
        described = self._says(*held("description"))
        if described is None and (ast.get_docstring(cls) or "").strip():
            described = True
        code = None
        for key in ("_run", "_arun", "run", "forward", "__call__", "invoke"):
            binds = inner.names.get(key, [])
            if binds and binds[0].kind == "def":
                fn = binds[0].value
                code = (inner.module.scopes[fn], fn)
                break
        ours = [self.repo.origin(base, scope) for base in cls.bases]
        sure = all(ours) and held("args_schema")[0] is None
        sure = sure and not (code and code[1].decorator_list)
        self.add(name, cls, scope, described=described, code=code, sure=sure)

    def _made(self, call: ast.Call, scope: Scope) -> None:
        """A tool made by a call: a wrapper around a function, a tool class, or a library's."""
        tail = _dotted(call.func).split(".")[-1]
        found = self.repo.settle(call.func, scope)
        origin = found.value if found.kind == "outside" else ""
        given, words = kw(call, "name", "tool_name"), kw(call, "description", "tool_description")
        if MCP.search(tail) or MCP.search(origin):
            self.no(MCP_WHY, call, scope)
            return
        if found.kind == "class":
            self._class(found.value, found.scope, call, scope)
            return
        if tail in ("create_retriever_tool", "FunctionTool"):
            at = 1 if tail == "create_retriever_tool" else 0
            given, words = given or arg(call, at, "name"), words or arg(call, at + 1, "description")
        elif tail == "pydantic_function_tool" and given is None and call.args:
            self.add(_dotted(call.args[0]).split(".")[-1], call, scope)
            return
        elif TOOL_MAKERS.search(origin) or tail in ("Tool", "StructuredTool", "from_function"):
            self._wrapped(call, scope, origin)
            return
        elif origin and tail[:1].isupper():
            # A library's own tool: hosted ones by the name their maker gives them, else its class.
            hosted = origin.startswith(("agents.", "pydantic_ai.")) and tail.endswith("Tool")
            name = re.sub(r"(?<=[a-z])(?=[A-Z])", "_", tail[:-4]).lower() if hosted else tail
            self.add(self.repo.string(given, scope) or name, call, scope)
            return
        elif tail not in ("as_tool", "pydantic_function_tool"):
            self.no("tools that come from a call", call, scope)
            return
        name = self._named(given, "", scope, call)
        if name:
            self.add(name, call, scope, described=self._says(words, scope))

    def _wrapped(self, call: ast.Call, scope: Scope, origin: str) -> None:
        """Tool(...), StructuredTool.from_function(...), tool(fn), function_tool(fn)."""
        fn = kw(call, "func", "function", "coroutine", "fn")
        given, words = kw(call, "name", "name_override"), kw(call, "description")
        if _dotted(call.func).split(".")[-1] == "Tool" and "pydantic_ai" not in origin:
            given, words = given or arg(call, 0, "name"), words or arg(call, 2, "description")
            fn = fn or arg(call, 1, "func")
        elif fn is None and call.args:
            fn = call.args[0]
        target = self.repo.settle(fn, scope) if fn is not None else Settled("unknown")
        if target.kind == "def" and given is None:
            self.function(target.value, target.scope, call)
            return
        name = self._named(given, "", scope, call)
        if not name:
            return
        described, code, sure = self._says(words, scope), None, False
        if target.kind == "def" or isinstance(target.value, ast.Lambda):
            code = (target.scope.module.scopes[target.value], target.value)
            sure = all(k.arg in _TELLS for k in call.keywords)
        if target.kind == "def":
            sure = sure and not target.value.decorator_list
            if described is None:
                described = bool((ast.get_docstring(target.value) or "").strip())
        self.add(name, call, scope, described=described, code=code, sure=sure)

    def _schema(self, node: ast.Dict, scope: Scope) -> None:
        """A tool written as the dict the OpenAI and Anthropic APIs take. The function that runs
        it is only known by its name, so what stands around that is not."""
        held = pairs(node)
        kind = self.repo.string(held.get("type"), scope) or ""
        if MCP.search(kind):
            self.no(MCP_WHY, node, scope)
            return
        if "function" in held:
            self.one(held["function"], scope)
            return
        hosted = bool(kind) and kind not in ("function", "custom")
        if "name" not in held and hosted:
            self.add(_VERSIONED.sub("", kind), node, scope, described=True)
            return
        name = self._named(held.get("name"), "", scope, node)
        if name:
            described = True if hosted else self._says(held.get("description"), scope) or False
            code = None
            for module in (scope.module, self.scope.module):
                same = [(module.scopes[f], f) for f, _ in module.functions if f.name == name]
                code = code or next(iter(same), None)
            self.add(name, node, scope, described=described, code=code, sure=False)


# Python: the agents.


class _PyAgents:
    """Every agent one Python file makes."""

    def __init__(self, repo: Repo, module: Module, out: Found):
        self.repo, self.module, self.out = repo, module, out
        self.keys: set[tuple] = set()  # each agent's library and list
        self.plain: list[tuple[ast.Call, Scope]] = []
        self.with_tools: set[int] = set()  # the scopes that hold a call with tools

    def read(self) -> None:
        for call, scope, var in self.module.calls:
            self._call(call, scope, var)
        for call, scope in self.plain:
            # The last call of a loop, which asks for the answer with no tools, is the same agent.
            if id(scope) not in self.with_tools:
                self.out.plain_calls.append(Unread(self.module.rel, call.lineno, ""))

    def _unread(self, call: ast.Call, why: str) -> None:
        """A part of the file, and of no agent, that could not be followed."""
        self.out.unread.append(Unread(self.module.rel, call.lineno, why))

    def _name(self, given: str | None, var: str, scope: Scope) -> str:
        if given and given.strip():
            return keys.shown(" ".join(given.split()))
        var = var.split(".")[-1]
        if var and var.lower() not in GENERIC:
            return keys.shown(var)
        return keys.shown(scope.function() or file_name(self.module.rel))

    def _keep(self, call: ast.Call, name: str, reader: _List, part: bool = False) -> None:
        agent = Agent(name, reader.library, self.module.rel, call.lineno)
        agent.add(reader.tools, reader.unread)
        key = (agent.library, *((t.name, t.file, t.line) for t in agent.tools))
        key += tuple((u.file, u.why) for u in agent.unread)
        if part and key in self.keys:
            return  # the same list given again: a loop's second call, a graph's ToolNode
        self.keys.add(key)
        agent.handoffs = self._handoffs(kw(call, "handoffs"), reader.scope)
        self.out.agents.append(agent)

    def _path(self, func: ast.AST, scope: Scope) -> tuple[Settled, str]:
        """What a callee comes to, and its dotted path: `create`, set to
        `client.chat.completions.create`, has that path, and so has `client.chat.completions`."""
        found = self.repo.settle(func, scope)
        if found.kind == "value" and isinstance(found.value, ast.Attribute):
            on, tail = found.value, []
            while isinstance(on, ast.Attribute):
                tail.append(on.attr)
                on = on.value
            base = self.repo.settle(on, found.scope)
            if base.kind == "value" and isinstance(base.value, ast.Attribute):
                return found, ".".join([_dotted(base.value), *reversed(tail)])
            return found, _dotted(found.value) or ".".join(reversed(tail))
        return found, _dotted(func)

    def _call(self, call: ast.Call, scope: Scope, var: str) -> None:
        found, dotted = self._path(call.func, scope)
        origin = found.value if found.kind == "outside" else ""
        tail = origin.split(".")[-1] or dotted.split(".")[-1]
        if origin == "functools.partial" and call.args:
            # The call it will make, with the arguments given here.
            made = ast.Call(func=call.args[0], args=call.args[1:], keywords=call.keywords)
            self._call(ast.copy_location(made, call), scope, var)
            return
        reader = _List(self.repo, "", scope, call.lineno)
        holder = scope.holder()
        if dotted == "" and isinstance(call.func, ast.Attribute) and call.func.attr == "__init__":
            on = call.func.value  # super().__init__(tools=[...])
            supers = isinstance(on, ast.Call) and _dotted(on) == "super" and holder is not None
            path = reader.built_on(holder, own=True) if supers else ""
            kind = next((name for name, like in _AGENTS.items() if like.search(path)), "")
            if kind:
                self._agent(call, scope, holder.node.name, kind, reader)
            return
        kind = reader.kind(call, scope)
        if kind:
            self._agent(call, scope, var, OPENAI_AGENTS if kind == _COPIED else kind, reader)
        elif origin.startswith("crewai.") and tail == "Task":
            reader.library = CREWAI  # its agent is not told apart, so its tools are named alone
            reader.all(kw(call, "tools"), scope)
            self.out.unlisted += reader.tools
        elif (
            origin.startswith(("langchain", "langgraph"))
            or tail in ("bind_tools", "bind_functions")
            or (tail == "bind" and kw(call, "tools", "functions") is not None)
        ):
            self._langchain(call, scope, var, tail)
        elif _OPENAI_CALL.search(dotted):
            self._sdk(call, scope, var, OPENAI)
        elif _ANTHROPIC_CALL.search(dotted):
            self._sdk(call, scope, var, ANTHROPIC)
        elif origin.split(".")[0] in _LIBRARY:
            self._other(call, tail)

    def _other(self, call: ast.Call, tail: str) -> None:
        if not _off(kw(call, "tools")) and tail not in _NO_AGENT:
            self._unread(call, "this call is given tools, and the scan does not read it")

    def _agent(self, call: ast.Call, scope: Scope, var: str, kind: str, reader: _List) -> None:
        """An agent of a library that has a class for one."""
        reader.library = kind
        given = arg(call, 0, "name") if kind == OPENAI_AGENTS else kw(call, "name")
        name = self.repo.string(given, scope)
        if kind == CREWAI:
            role = self.repo.string(kw(call, "role"), scope)
            name = role if role and len(role.strip()) <= 40 else None
        if not reader.agent(call, scope):
            reader.given(call, scope)
        reader.later(f"{var}.tools", scope)
        reader.later(var, scope)
        self._keep(call, self._name(name, var, scope), reader)

    def _handoffs(self, given: ast.AST | None, scope: Scope) -> list[str]:
        found = self.repo.settle(given, scope) if given is not None else Settled("unknown")
        names = []
        for item in getattr(found.value, "elts", []) if found.kind == "value" else []:
            if isinstance(item, ast.Call) and _dotted(item).split(".")[-1] == "handoff":
                item = arg(item, 0, "agent") or item
            to = self.repo.settle(item, found.scope)
            made = to.value if to.kind == "value" and isinstance(to.value, ast.Call) else None
            name = self.repo.string(arg(made, 0, "name"), to.scope) if made else ""
            names.append(keys.shown(name or _dotted(item) or "an agent"))
        return names

    def _langchain(self, call: ast.Call, scope: Scope, var: str, tail: str) -> None:
        """An agent, or a part of one, that LangChain or LangGraph makes."""
        reader = _List(self.repo, LANGCHAIN, scope, call.lineno)
        if tail in _LC_MAKERS or _LC_OWN.search(tail) or tail == "create_supervisor":
            named = self.repo.string(kw(call, "name", "supervisor_name"), scope)
            reader.all(arg(call, _LC_MAKERS.get(tail, len(call.args)), "tools"), scope)
            reader.all(kw(call, "extra_tools"), scope)
            if tail not in _LC_MAKERS:
                reader.no("this call makes tools of its own")
            reader.may_add(call, scope)
            if kw(call, "tools") is None:
                reader.spread(splat(call), scope)
            self._keep(call, self._name(named, var, scope), reader)
        elif tail in _LC_PARTS and (call.args or call.keywords):
            given = arg(call, _LC_PARTS[tail], "tools", "functions")
            reader.all(given, scope)
            if given is None and tail in ("AgentExecutor", "from_agent_and_tools"):
                reader.spread(splat(call), scope)
            if given is None and not (reader.tools or reader.unread):
                return
            # bind_tools is set to a model's name, so the function around it says more.
            bound = scope.function() if tail.startswith("bind") or tail == "ToolNode" else ""
            self._keep(call, self._name(bound, var, scope), reader, part=True)
        else:
            self._other(call, tail)

    def _sdk(self, call: ast.Call, scope: Scope, var: str, library: str) -> None:
        """A call to a model's API. Twilio, among others, has a `messages.create` too, so the
        call must name a model or tools, or spread its arguments in a file that uses the SDK."""
        spread = splat(call)
        named = any(k.arg in ("model", "tools", "functions") for k in call.keywords)
        root = "anthropic" if library == ANTHROPIC else "openai"
        if not named and (spread is None or root not in self.module.text.lower()):
            return
        reader = _List(self.repo, library, scope, call.lineno)
        given = kw(call, "tools") or kw(call, "functions")  # `functions` is the API's older word
        reader.all(given, scope)
        reader.may_add(call, scope)
        reader.spread(spread if given is None else None, scope)
        if not (reader.tools or reader.unread):
            self.plain.append((call, scope))
        elif not reader.tools and given is None and spread is not None:
            # A thin wrapper around the API: no tools are known, so it is no agent yet.
            self._unread(call, "a model call takes its arguments from a dict set elsewhere")
        else:
            self.with_tools.add(id(scope))
            self._keep(call, self._name(None, var, scope), reader, part=True)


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


def frameworks(repo: Repo, module: Module) -> dict[str, int]:
    """The agent libraries a file imports, each with a line."""
    out: dict[str, int] = {}
    for path, level, line in module.sources:
        root = next((k for k in _LIBRARY if re.match(rf"{k}(\b|_)", path)), "")
        if root and not level and repo.local(path, 0, module.rel) is None:
            out.setdefault(_LIBRARY[root], line)
    return out


def _loose(repo: Repo, module: Module, listed: set[int], out: Found) -> None:
    """The file's functions that a decorator makes a tool and no agent lists: an agent the scan
    could not tell may have them."""
    for fn, scope in module.functions:
        for dec in fn.decorator_list if id(fn) not in listed else []:
            library = _LIBRARY.get(repo.makes_tool(dec, scope).split("_")[0], "")
            if not library and _maker(dec) and PYDANTIC in frameworks(repo, module):
                func = dec.func if isinstance(dec, ast.Call) else dec
                path = repo.library(func, scope)
                library = PYDANTIC if not path or path.startswith("pydantic_ai") else ""
            if library:
                reader = _List(repo, library, scope, fn.lineno)
                reader.function(fn, scope)
                out.unlisted += reader.tools
                break


def _silent(repo: Repo, rel: str, out: Found) -> None:
    """A file that uses an agent library and in which no agent was found."""
    if rel.endswith(".py"):
        module = repo.modules[rel]
        library, line = next(iter(frameworks(repo, module).items() if module else ()), ("", 1))
    else:
        script = repo.scripts.get(rel)
        library, line = jsagents.framework(script) if script is not None else ("", 1)
    if library:
        out.silent.append(Unread(rel, line, f"imports {library}, and no agent was found"))


def find(root: Path) -> Found:
    """Every agent found under `root` with the tools found for it."""
    repo, out = Repo(root), Found()
    counts = {"python": 0, "javascript": 0, "tests": 0, "notebooks": 0}
    python: list[str] = []
    scripts: list[str] = []

    def first(rel: str, py: bool) -> None:
        text = repo.text(rel)
        if text is None:
            return
        counts["python" if py else "javascript"] += 1
        _others(repo, rel, text, out)
        if (_PY_AGENT if py else _JS_AGENT).search(text):
            (python if py else scripts).append(rel)

    for rel, path in repo.paths.items():
        suffix = path.suffix.lower()
        counts["notebooks"] += suffix == ".ipynb"
        if (suffix != ".py" and suffix not in JS) or _BUILT_FILE.search(path.name):
            continue
        if is_test(rel):
            counts["tests"] += 1
        else:
            repo.guard(rel, first, rel, suffix == ".py")
    counts["unparsed"] = max(0, len(python) + len(scripts) - MAX_PARSED)
    python = python[:MAX_PARSED]
    scripts = scripts[: MAX_PARSED - len(python)]
    modules = [m for m in map(repo.module, python) if m is not None]
    for module in modules:
        repo.guard(module.rel, repo.gather, module)
    for module in modules:
        repo.guard(module.rel, _PyAgents(repo, module, out).read)
    for rel in scripts:
        script = repo.script(rel)
        if script is not None:
            repo.guard(rel, jsagents.read, repo, script, out)
    every = [*[t for a in out.agents for t in a.tools], *out.unlisted]
    listed = {id(t.code[1]) for t in every if t.code}
    for module in modules:
        repo.guard(module.rel, _loose, repo, module, listed, out)
    told = {x.file for x in [*out.agents, *out.plain_calls, *out.unread]} | set(repo.failed)
    for rel in [*python, *scripts]:
        if rel not in told:
            repo.guard(rel, _silent, repo, rel, out)
    out.agents.sort(key=lambda a: (a.file, a.line))
    counts["capped"], counts["big"] = repo.capped, repo.big
    out.counts, out.repo = counts, repo
    out.unread = list(dict.fromkeys(out.unread))
    return out
