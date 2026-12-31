"""The agents a repo holds and the tools each can call, read from its code.

Python is read with `ast`, TypeScript and JavaScript as text: nothing is imported, run or sent.
What the code does not spell out, such as a list made at run time or an MCP server's tools, is
never guessed: it is an `Unread`, with its line and why, and the agent's count is "at least N".
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

from evals_plus_plus import jsagents, keys
from evals_plus_plus.source import (
    COMPS,
    GENERIC,
    JS,
    MAX_HOPS,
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
    code,
    empty,
    file_name,
    is_test,
    kw,
    operands,
    pairs,
    said,
    splat,
)
from evals_plus_plus.suites import _dotted
from evals_plus_plus.uses import (
    AGENT,
    BRANCH_WHY,
    DICT,
    LIST,
    MADE,
    MCP_WHY,
    RUNS,
    TOOL_WORDS,
    TOOLSET,
    Uses,
    known,
)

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
# What a call must come to, to make one agent of a library with a class for it.
_AGENTS = {
    OPENAI_AGENTS: re.compile(r"^agents(\.\w+)*\.(Realtime|Sandbox)?Agent$"),
    PYDANTIC: re.compile(r"^pydantic_ai(\.\w+)*\.Agent$"),
    CREWAI: re.compile(r"^crewai(\.\w+)*\.(Lite)?Agent$"),
}
# Agent.from_file("agent.yaml") and its like: made by the class, from what is not in the code.
_FROM_CLASS = re.compile(r"\bAgent\.(from|load|create|parse)\w*$")
_COPIED = "a copy"
_COPY_WORDS = ("tools", "instructions", "handoffs", "model", "name", "mcp_servers")
_CREW_ADDS = {
    "allow_delegation": "adds tools that hand work to other agents",
    "allow_code_execution": "adds a tool that runs code",
    "multimodal": "adds a tool that looks at images",
}
_CREW_CONFIG = re.compile(
    r"^[ \t]+(tools|mcps|apps|" + "|".join(_CREW_ADDS) + r")[ \t]*:(?![ \t]*(?:false|\[\])\b)",
    re.MULTILINE,
)
_GUARDS = re.compile(r"guardrail|validat|approv", re.IGNORECASE)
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
RUNTIME_WHY = "the list is built at run time"


def _is_super_init(func: ast.AST) -> bool:
    """`super().__init__`, however the class names itself in it."""
    return (
        isinstance(func, ast.Attribute)
        and func.attr == "__init__"
        and isinstance(func.value, ast.Call)
        and _dotted(func.value.func) == "super"
    )


class _List:
    """Reads all the tools one agent is given, where it is made and later, into tools and unread
    parts. `uses` finds the places after the first."""

    def __init__(self, repo: Repo, library: str, scope: Scope, line: int):
        self.repo, self.library = repo, library
        self.scope, self.line = scope, line
        self.tools: list[Tool] = []
        self.unread: list[Unread] = []
        self.handed: list[tuple] = []  # what is added to its handoffs later
        self.depth = 0
        self.seen: dict[tuple, object] = {}
        self.open: set[tuple[int, int]] = set()
        self.uses = Uses(self)

    def no(
        self, why: str, node: object = None, scope: Scope | None = None, once: bool = False
    ) -> None:
        """A part that cannot be read. With `once`, a reason is given once for a file."""
        rel = (scope or self.scope).module.rel
        if not (once and any(u.why == why and u.file == rel for u in self.unread)):
            self.unread.append(Unread(rel, getattr(node, "lineno", 0) or self.line, why))

    def _mcp(self, call: ast.Call, scope: Scope) -> bool:
        """A call on, or to, something named for MCP."""
        if _MCP.search(_dotted(call.func)):
            return True
        return bool(_MCP.search(self.repo.library(call.func, scope)))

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
                if not isinstance(expr, (ast.Name, ast.Attribute)):
                    self.uses.follow(expr, scope, LIST)  # what is added to it later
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
            self._either(expr, scope, [v for v in expr.values if not empty(v)])
        elif isinstance(expr, ast.IfExp):
            self.all(expr.body, scope)
            self.all(expr.orelse, scope)
            self._either(expr, scope, [expr.body, expr.orelse])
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

    def _either(self, expr: ast.AST, scope: Scope, sides: list) -> None:
        if len(sides) > 1 or isinstance(expr, ast.IfExp):
            self.no(BRANCH_WHY, expr, scope, once=True)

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
        holder = scope.holder() if isinstance(expr, ast.Attribute) else None
        if isinstance(expr, ast.Name) and scope.owner(expr.id) is not None:
            self.uses.name(scope.owner(expr.id), expr.id, LIST)
        elif holder is not None and _dotted(expr.value) in ("self", "cls"):
            self.uses.attribute(holder, expr.attr, LIST)

    def _of_agent(self, expr: ast.AST, scope: Scope) -> bool:
        """`other.tools`, where `other` is an agent this repo makes: the tools it was given."""
        if not isinstance(expr, ast.Attribute) or expr.attr != "tools":
            return False
        made = self.repo.made(expr.value, scope)
        return made is not None and self.agent(*made)

    def spread(self, e: ast.AST | None, scope: Scope) -> None:
        """The tools in a dict of arguments: one the call spreads with `**`, or merged into it."""
        if e is None or ("spread", id(e)) in self.seen:
            return
        self.seen["spread", id(e)] = e
        found = self.repo.settle(e, scope)
        value, at = found.value, found.scope
        rows: list[tuple] = []
        if found.kind == "value" and isinstance(value, ast.Dict):
            rows = [(k, value.values[i]) for i, k in enumerate(value.keys)]
        elif found.kind == "value" and isinstance(value, ast.Call) and _dotted(value) == "dict":
            rows = [(None, a) for a in value.args]
            rows += [(ast.Constant(k.arg) if k.arg else None, k.value) for k in value.keywords]
        elif found.kind == "value" and isinstance(value, (ast.BinOp, ast.BoolOp, ast.IfExp)):
            if isinstance(value, ast.IfExp):
                sides = [value.body, value.orelse]
            else:
                sides = operands(value) if isinstance(value, ast.BinOp) else value.values
            rows = [(None, side) for side in sides]
        else:
            self.no(f"its arguments come from **{code(e)}", e, scope)
        for key, given in reversed(rows):
            if key is None:
                self.spread(given, at)
            elif said(key) in TOOL_WORDS:
                self.all(given, at)
                break  # what is spread before it is replaced by it
            elif not isinstance(key, ast.Constant):
                self.no("a key of its arguments is made at run time", key, at)
        if rows:
            self.uses.own.add(id(value))
            self.uses.follow(value, at, DICT)
        if isinstance(e, ast.Name) and scope.owner(e.id) is not None:
            self.uses.name(scope.owner(e.id), e.id, DICT)

    # An agent of each library: all that its call gives it, and then each use of it.

    def agent(self, call: ast.Call, scope: Scope) -> bool:
        """Every tool of the agent a call makes. False when it is none this module reads."""
        library = self.kind(call, scope)
        if library and ("agent", id(call)) not in self.seen:
            self.seen["agent", id(call)] = call
            {
                OPENAI_AGENTS: self.openai,
                PYDANTIC: self.pydantic,
                CREWAI: self.crew,
                _COPIED: self.copy,
            }[library](call, scope)
            self.uses.follow(call, scope, AGENT)
        return bool(library)

    def kind(self, call: ast.Call, scope: Scope) -> str:
        """The library whose agent a call makes, or _COPIED for a copy of one."""
        if id(call) not in self.repo.kinds:
            self.repo.kinds[id(call)] = (call, "")  # x = replace(x): a copy of itself is none
            self.repo.kinds[id(call)] = (call, self._kind(call, scope))
        return self.repo.kinds[id(call)][1]

    def _kind(self, call: ast.Call, scope: Scope) -> str:
        found = self.repo.settle(call.func, scope)
        path = found.value if found.kind == "outside" else ""
        path = "" if path.endswith(".clone") and not known(path) else path
        if found.kind == "class":
            path, sets = self.built_on(found.scope.module.scopes[found.value])
            path = "" if sets else path
        if path == "dataclasses.replace" and call.args:
            made = self.repo.made(call.args[0], scope)
            return _COPIED if made and self.kind(*made) in (OPENAI_AGENTS, _COPIED) else ""
        if not path and isinstance(call.func, ast.Attribute) and call.func.attr == "clone":
            made = self.repo.made(call.func.value, scope)
            if made:
                return _COPIED if self.kind(*made) in (OPENAI_AGENTS, _COPIED) else ""
            ours = "agents" in frameworks(self.repo, scope.module)
            return _COPIED if ours and kw(call, *_COPY_WORDS) is not None else ""
        return next((name for name, like in _AGENTS.items() if like.search(path)), "")

    def built_on(self, holder: Scope) -> tuple[str, bool]:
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

    def of_class(self, holder: Scope) -> None:
        """What a class built on an agent does to its own tools."""
        self.uses.attribute(holder, "tools", LIST)
        for at in self.repo.lineage(holder):
            for name in ("tools", "toolsets", "get_all_tools", "get_mcp_tools"):
                if name in at.names or f"self.{name}" in at.names:
                    self.no(f"the class {at.node.name} sets its {name} itself", at.node, at, True)

    def openai(self, call: ast.Call, scope: Scope) -> None:
        self.all(kw(call, "tools"), scope)
        self.servers(call, scope, "mcp_servers")
        given = kw(call, "capabilities")
        self.extras(given, "capability", scope)
        if given is None and _dotted(call).endswith("SandboxAgent"):
            self.no(SANDBOX_WHY, call, scope)
        self._rest(call, scope)

    def copy(self, call: ast.Call, scope: Scope) -> None:
        """`agent.clone(...)`, or `dataclasses.replace(agent, ...)`: an OpenAI Agents agent with
        the first one's tools or its own."""
        first = call.func.value if _dotted(call).endswith("clone") else call.args[0]
        made = self.repo.made(first, scope)
        base = _List(self.repo, self.library, scope, call.lineno)
        if made is None or ("agent", id(made[0])) in self.seen or not base.agent(*made):
            self.no(f"it is a copy of {code(first)}, which was not found", call, scope)
        servers = kw(call, "mcp_servers")
        if kw(call, "tools") is not None:
            self.all(kw(call, "tools"), scope)
            if servers is None:
                self.unread += [u for u in base.unread if u.why == MCP_WHY]
        else:
            self.tools += base.tools
            self.unread += [u for u in base.unread if servers is None or u.why != MCP_WHY]
        self.servers(call, scope, "mcp_servers")
        self._rest(call, scope)

    def pydantic(self, call: ast.Call, scope: Scope) -> None:
        for name in ("tools", "builtin_tools", "native_tools"):
            self.all(kw(call, name), scope)
        self.servers(call, scope, "mcp_servers")
        self.toolsets(kw(call, "toolsets"), scope)
        self.extras(kw(call, "capabilities"), "capability", scope)
        self._rest(call, scope)

    def crew(self, call: ast.Call, scope: Scope) -> None:
        self.all(kw(call, "tools"), scope)
        self.servers(call, scope, "mcps", "apps")
        for name, why in _CREW_ADDS.items():
            on = kw(call, name)
            if on is not None and not (isinstance(on, ast.Constant) and not on.value):
                self.no(f"{name} {why}", on, scope)
        self._config(kw(call, "config"), scope)
        self._rest(call, scope)

    def _config(self, given: ast.AST | None, scope: Scope) -> None:
        """A CrewAI agent's `config=self.agents_config["name"]`: that file may name tools."""
        if given is None:
            return
        found, holder = self.repo.settle(given, scope), scope.holder()
        if found.kind == "value" and isinstance(found.value, ast.Dict):
            words = {said(k) for k in found.value.keys}
            if None not in found.value.keys and not words & {"tools", "mcps", "apps", *_CREW_ADDS}:
                return
        path = "config/agents.yaml"
        if holder is not None and "agents_config" in holder.names:
            path = self.repo.string(ast.Name("agents_config", ast.Load()), holder) or ""
        folder = scope.module.rel.rpartition("/")[0]
        rel = f"{folder}/{path}".strip("/")
        text = self.repo.text(rel) if rel in self.repo.paths else None
        ours = isinstance(given, ast.Subscript) or _dotted(given).endswith("agents_config")
        if text is None or not ours:
            self.no("its config comes from elsewhere, and may name tools", given, scope)
            return
        m = _CREW_CONFIG.search(text)
        if m is not None:
            line = text.count("\n", 0, m.start(1)) + 1
            self.unread.append(Unread(rel, line, f"its config file sets {m.group(1)}"))

    def servers(self, call: ast.Call, scope: Scope, *names: str) -> None:
        given = kw(call, *names)
        if given is not None and not empty(given):
            self.no(MCP_WHY, given, scope)

    def _rest(self, call: ast.Call, scope: Scope) -> None:
        """Arguments that come from a dict: tools may be in there."""
        if kw(call, "tools") is None:
            self.spread(splat(call), scope)

    def extras(self, given: ast.AST | None, what: str, scope: Scope) -> None:
        """Middleware and capabilities: each may bring tools that only a run would show."""
        if given is None:
            return
        found = self.repo.settle(given, scope)
        if found.kind != "value" or not isinstance(found.value, (ast.List, ast.Tuple)):
            self.no(f"its {what} may add tools of its own", given, scope)
            return
        for item in found.value.elts:
            made = self.repo.settle(item, found.scope)
            name = _dotted(made.value).split(".")[-1] if isinstance(made.value, ast.Call) else ""
            if name in ("Compaction", "Memory") and self.library == OPENAI_AGENTS:
                continue  # a sandbox's own, with no tools
            if name == "NativeTool" and made.value.args:
                self.one(made.value.args[0], made.scope)
            elif name not in _NO_TOOLS:
                called = name or code(item)
                which = f"the {what} {called}" if called else f"a {what} set at run time"
                self.no(f"{which} may add tools of its own", item, found.scope)

    def toolsets(self, given: ast.AST | None, scope: Scope) -> None:
        """pydantic-ai's `toolsets=[...]`."""
        if given is None:
            return
        found = self.repo.settle(given, scope)
        if not isinstance(found.value, (ast.List, ast.Tuple)):
            self.no("its toolsets are set at run time", given, scope)
            return
        self.uses.follow(found.value, found.scope, LIST)
        for item in getattr(found.value, "elts", []):
            made = self.repo.settle(item, found.scope)
            made_by = made.value if isinstance(made.value, ast.Call) else None
            origin = self.repo.origin(made_by.func, made.scope) if made_by else ""
            if origin.endswith(".FunctionToolset"):
                self.all(arg(made_by, 0, "tools"), made.scope)
                self.uses.follow(made_by, made.scope, TOOLSET)
            elif _MCP.search(origin) or _MCP.search(code(item)):
                self.no(MCP_WHY, item, found.scope)
            else:
                why = f"the tools of the toolset {code(item)} are not listed"
                self.no(why, item, found.scope)

    def add(self, name: str, node: object, scope: Scope, **more) -> None:
        line = getattr(node, "lineno", 0) or self.line
        tool = Tool(keys.shown(name), scope.module.rel, line, library=self.library, **more)
        self.tools.append(tool)

    def _held(self, given: ast.AST | None, scope: Scope, strict: bool = True) -> tuple | None:
        """The class or the JSON schema that names a tool's arguments apart from its function."""
        found = self.repo.settle(given, scope) if given is not None else Settled("unknown")
        if found.kind == "class" or isinstance(found.value, ast.Dict):
            return found.scope, found.value, strict
        return None

    def one(self, expr: ast.AST, scope: Scope) -> None:
        """One tool of a list."""
        if isinstance(expr, ast.Dict):
            self._schema(expr, scope)
            return
        if isinstance(expr, ast.IfExp):
            self.one(expr.body, scope)
            self.one(expr.orelse, scope)
            self._either(expr, scope, [expr.body, expr.orelse])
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
        given = words = schema = None
        unsure = guarded = False
        wraps = [(call, at or scope)] if call is not None else []
        wraps += [(d, scope) for d in fn.decorator_list if self.repo.makes_tool(d, scope)]
        for made, where in wraps:
            if isinstance(made, ast.Call):
                given = given or kw(made, "name", "name_override", "tool_name")
                first = made.args[0] if made.args else None
                if given is None and self.repo.string(first, where) is not None:
                    given = first
                words = words or kw(made, "description", "description_override")
                schema = schema or self._held(kw(made, "args_schema"), where)
                unsure = unsure or kw(made, "args_schema") is not None or splat(made) is not None
                guarded = guarded or any(_GUARDS.search(k.arg or "") for k in made.keywords)
                off = kw(made, "use_docstring_info")
                unsure = unsure or off is not None
        name = self._named(given, fn.name, scope, fn)
        if not name:
            return
        described = self._says(words, scope)
        if described is None:
            described = bool((ast.get_docstring(fn) or "").strip()) or (None if unsure else False)
        inner = scope.module.scopes[fn]
        more = {"described": described, "code": (inner, fn), "schema": schema, "guarded": guarded}
        self.add(name, fn, scope, **more)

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
        held = inner.names.get("args_schema", [])
        schema = self._held(held[0].value, held[0].scope) if held else None
        self.add(name, cls, scope, described=described, code=body, schema=schema)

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
        schema = self._held(kw(call, "args_schema"), scope)
        self.add(name, call, scope, described=described, code=body, schema=schema)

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
            strict = getattr(keys.get("strict"), "value", None) is True
            schema = self._held(keys.get("parameters") or keys.get("input_schema"), scope, strict)
            self.add(name, node, scope, described=described, code=body, schema=schema)


# Python: the agents.


class _PyAgents:
    """Every agent one Python file makes."""

    def __init__(self, repo: Repo, module: Module, out: Found, later: list):
        self.repo, self.module, self.out, self.later = repo, module, out, later
        self.keys: set[tuple] = set()  # each agent's library and list
        self.plain: list[tuple[ast.Call, Scope]] = []
        self.with_tools: set[int] = set()  # the scopes that hold a call with tools

    def read(self) -> None:
        for call, scope, var in self.module.calls:
            if self.repo.spent(self.module.rel):
                break
            with self.repo.reading(self.module.rel, call.lineno):
                self._call(call, scope, var, call)
        for call, scope in self.plain:
            # The last call of a loop, which asks for the answer with no tools, is the same agent.
            if id(scope) not in self.with_tools:
                self.out.plain_calls.append(
                    Unread(self.module.rel, call.lineno, "a model call with no tools")
                )

    def _unread(self, call: ast.Call, why: str) -> None:
        """A part of the file, and of no agent, that could not be read."""
        self.out.unread.append(Unread(self.module.rel, call.lineno, why))

    def _name(self, given: str | None, var: str, scope: Scope) -> str:
        if given and given.strip():
            return keys.shown(" ".join(given.split()))
        var = var.split(".")[-1]
        if var and var.lower() not in GENERIC:
            return keys.shown(var)
        return keys.shown(scope.function() or file_name(self.module.rel))

    def _keep(self, call: ast.Call, name: str, reader: _List, part: bool = False) -> None:
        agent = Agent(name, reader.library, self.module.rel, call.lineno, node=call)
        agent.add(reader.tools, reader.unread)
        key = (
            agent.library,
            tuple((t.name, t.file, t.line) for t in agent.tools),
            tuple((u.file, u.why) for u in agent.unread),
        )
        if part and key in self.keys:
            return  # the same list given again: a loop's second call, a graph's ToolNode
        self.keys.add(key)
        agent.handoffs = self._handoffs(kw(call, "handoffs"), reader.scope)
        for item, one, at in reader.handed:
            whole = ast.List(elts=[item], ctx=ast.Load()) if one else item
            agent.handoffs += self._handoffs(whole, at)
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

    def _call(self, call: ast.Call, scope: Scope, var: str, place: ast.Call) -> None:
        """One call. `place` is the call itself, or the `functools.partial` that holds it."""
        found, dotted = self._path(call.func, scope)
        origin = found.value if found.kind == "outside" else ""
        tail = origin.split(".")[-1] or dotted.split(".")[-1]
        if origin == "functools.partial" and call.args:
            # The call it will make, with the arguments given here.
            made = ast.Call(func=call.args[0], args=call.args[1:], keywords=call.keywords)
            self._call(ast.copy_location(made, call), scope, var, call)
            return
        reader = _List(self.repo, "", scope, call.lineno)
        own = scope.holder() if _is_super_init(call.func) else None
        kind = "" if own else reader.kind(call, scope)
        if own is not None:
            path = reader.built_on(own)[0]
            kind = next((name for name, like in _AGENTS.items() if like.search(path)), "")
            var = own.node.name
        if kind:
            self._agent(call, scope, var, place, kind, reader, own)
        elif origin.startswith("crewai.") and tail in ("Task", "Crew"):
            self._crew_part(call, scope, tail == "Task")
        elif known(origin) and _FROM_CLASS.search(origin):
            reader.library = next(v for k, v in _LIBRARY.items() if origin.startswith(k))
            reader.no(f"{code(call.func)}() reads it from elsewhere", call, scope)
            reader.uses.follow(place, scope, AGENT)
            self._keep(call, self._name(None, var, scope), reader)
        elif (
            origin.startswith(("langchain", "langgraph"))
            or tail in ("bind_tools", "bind_functions")
            or (tail == "bind" and kw(call, "tools", "functions") is not None)
        ):
            if not self._langchain(call, scope, var, tail, place):
                self._other(call, found, dotted)
        elif _OPENAI_CALL.search(dotted):
            self._sdk(call, scope, var, OPENAI)
        elif _ANTHROPIC_CALL.search(dotted):
            self._sdk(call, scope, var, ANTHROPIC)
        elif tail in RUNS and isinstance(call.func, ast.Attribute):
            for word in ("toolsets", "tools", "builtin_tools"):
                given = kw(call, word)
                if given is not None and not empty(given) and "pydantic_ai" in self.module.text:
                    self.later.append((scope, word, given, call, PYDANTIC))
        else:
            self._other(call, found, dotted)

    def _agent(
        self,
        call: ast.Call,
        scope: Scope,
        var: str,
        place: ast.Call,
        kind: str,
        reader: _List,
        own: Scope | None,
    ) -> None:
        """An agent of a library that has a class for one."""
        reader.library = OPENAI_AGENTS if kind == _COPIED else kind
        given = arg(call, 0, "name") if kind == OPENAI_AGENTS else kw(call, "name")
        name = self.repo.string(given, scope)
        if kind == CREWAI:
            role = self.repo.string(kw(call, "role"), scope)
            name = role if role and len(role.strip()) <= 40 else None
        if own is not None:
            read = {OPENAI_AGENTS: reader.openai, PYDANTIC: reader.pydantic, CREWAI: reader.crew}
            read[kind](call, scope)
            reader.uses.instances(own)
        else:
            reader.agent(call, scope)
        made = self.repo.settle(call.func, scope)
        if own is not None or made.kind == "class":
            reader.of_class(own or made.scope.module.scopes[made.value])
        if place is not call:
            reader.uses.follow(place, scope, MADE + AGENT)
        self._keep(call, self._name(name, var, scope), reader)

    def _other(self, call: ast.Call, found: Settled, dotted: str) -> None:
        """A library's call that is given tools and is none this module knows: said, not passed
        over."""
        given = kw(call, *TOOL_WORDS)
        session = kw(call, "session", "response", "config")  # a voice session's settings
        if isinstance(session, ast.Dict) and "tools" in pairs(session):
            given = given or pairs(session)["tools"]
        if given is None or empty(given):
            return
        if found.kind == "outside":
            if not known(found.value) or found.value.split(".")[-1] in _NO_AGENT:
                return
        elif found.kind == "value" and isinstance(found.value, ast.Attribute):
            path = self.repo.library(found.value, found.scope)
            if not path.startswith(("openai.", "anthropic.")) or not _SDK_OTHER.search(dotted):
                return
        else:
            return
        self._unread(call, f"{code(call.func)}() is given tools, and this scan does not read it")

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
            names.append(keys.shown(name) if name else code(item))
        return names

    def _crew_part(self, call: ast.Call, scope: Scope, task: bool) -> None:
        """A Task may bring tools for its agent, and a Crew a manager with tools of its own."""
        given = kw(call, "tools")
        if task and given is not None and not empty(given):
            self.later.append((scope, "tools", given, call, CREWAI))
        elif not task and kw(call, "manager_llm") is not None:
            self._unread(call, "the crew's manager gets tools that hand work to its agents")

    def _langchain(
        self, call: ast.Call, scope: Scope, var: str, tail: str, place: ast.Call
    ) -> bool:
        """An agent, or a part of one, that LangChain or LangGraph makes. False for neither. The
        graph it gives back keeps the tools it is made with, whatever is done with it later: only
        an executor has a list that can change."""
        reader = _List(self.repo, LANGCHAIN, scope, call.lineno)
        supervisor = tail == "create_supervisor"
        if tail in _LC_MAKERS or supervisor or _LC_OWN.search(tail):
            named = self.repo.string(kw(call, "name", "supervisor_name"), scope)
            reader.all(arg(call, _LC_MAKERS.get(tail, len(call.args)), "tools"), scope)
            reader.all(kw(call, "extra_tools"), scope)
            if supervisor:
                reader.no("create_supervisor adds a tool that hands work to each agent")
            elif tail not in _LC_MAKERS:
                reader.no(f"{tail} makes tools of its own at run time")
            reader.extras(kw(call, "middleware"), "middleware", scope)
            if kw(call, "tools") is None:
                reader.spread(splat(call), scope)
            if tail == "initialize_agent":
                reader.uses.follow(place, scope, AGENT)
            self._keep(call, self._name(named, var, scope), reader)
            if supervisor:
                self.out.agents[-1].handoffs = self._handoffs(arg(call, 0, "agents"), scope)
        elif tail in _LC_PARTS and (call.args or call.keywords):
            given = arg(call, _LC_PARTS[tail], "tools", "functions")
            reader.all(given, scope)
            if given is None and tail in ("AgentExecutor", "from_agent_and_tools"):
                reader.spread(splat(call), scope)
            if tail in ("AgentExecutor", "from_agent_and_tools"):
                reader.uses.follow(place, scope, AGENT)
            if given is None and not (reader.tools or reader.unread):
                return True
            # bind_tools is set to a model's name, so the function around it says more.
            bound = tail.startswith("bind") or tail == "ToolNode"
            name = keys.shown(scope.function()) if bound else ""
            self._keep(call, name or self._name(None, var, scope), reader, part=True)
        else:
            return False
        return True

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
        for word in ("tools", "functions"):
            reader.all(kw(call, word), scope)
        body = kw(call, "extra_body")  # sent as it is, so it may hold tools too
        for more in (body, spread if given is None else None):
            reader.spread(more, scope)
        if library == OPENAI and kw(call, "prompt") is not None:
            reader.no(
                "a prompt kept at OpenAI may name tools of its own", kw(call, "prompt"), scope
            )
        reader.servers(call, scope, "mcp_servers")
        if not (reader.tools or reader.unread):
            self.plain.append((call, scope))
        elif not reader.tools and given is None and kw(call, "mcp_servers", "prompt") is None:
            # A thin wrapper around the API: no tools are known, so it is no agent yet.
            self._unread(call, f"a model call takes its arguments from **{code(spread or body)}")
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


_LIBRARY = {
    "langchain": LANGCHAIN,
    "langgraph": LANGCHAIN,
    "agents": OPENAI_AGENTS,
    "pydantic": PYDANTIC,
    "crewai": CREWAI,
    "openai": OPENAI,
    "anthropic": ANTHROPIC,
}


def _loose(repo: Repo, module: Module) -> list[tuple]:
    """The file's functions that a decorator makes a tool. One that no agent lists is named
    apart: an agent the scan could not tell may have it."""
    out = []
    for fn, scope in module.functions:
        for dec in fn.decorator_list:
            func = dec.func if isinstance(dec, ast.Call) else dec
            library = repo.makes_tool(dec, scope).split("_")[0]
            if not library and getattr(func, "attr", "") in ("tool", "tool_plain"):
                path = repo.library(func, scope)
                ours = "pydantic_ai" in module.text and (not path or path.startswith("pydantic_ai"))
                library = "pydantic" if ours else ""
            if library:
                call = dec if isinstance(dec, ast.Call) else None
                out.append((fn, scope, _LIBRARY.get(library, ""), call))
                break
    return out


def _brought(repo: Repo, out: Found, later: list) -> None:
    """The tools a run or a task brings for an agent that was not found."""
    for scope, word, given, call, library in later:
        if id(call) in repo.claimed:
            continue
        with repo.reading(scope.module.rel, call.lineno):
            reader = _List(repo, library, scope, call.lineno)
            (reader.toolsets if word == "toolsets" else reader.all)(given, scope)
            why = f"{code(call.func)}() brings tools for an agent this scan could not tell"
            out.unlisted += reader.tools
            out.unread.append(Unread(scope.module.rel, call.lineno, why))


def frameworks(repo: Repo, module: Module) -> dict[str, int]:
    """The agent libraries a file imports, each by its root and with a line."""
    out: dict[str, int] = {}
    for path, _, level, line in module.sources:
        if not level and known(path) and repo.local(path, 0, module.rel) is None:
            root = next((k for k in _LIBRARY if path.startswith(k)), "")
            out.setdefault(root, line)
    return out


def _silent(repo: Repo, modules: list[Module], scripts: list[str], out: Found) -> None:
    """Each file that uses an agent library and in which no agent, and no reason for it, was
    found: an agent may be there in a shape this does not know."""
    told = {x.file for x in [*out.agents, *out.plain_calls, *out.unread, *repo.failed]}
    uses = [(m.rel, *next(iter(frameworks(repo, m).items()), ("", 1))) for m in modules]
    for rel in scripts:
        script = repo.scripts.get(rel)
        uses.append((rel, *(jsagents.framework(script) if script is not None else ("", 1))))
    for rel, library, line in uses:
        if library and rel not in told:
            why = f"imports {_LIBRARY.get(library, library)}, {_NO_SHAPE}"
            out.silent.append(Unread(rel, line, why))


_NO_SHAPE = "and no agent was found in a shape this reads"
_IMPORT_LINE = re.compile(r"^.*\b(?:import|from|require)\b.*$", re.MULTILINE)


def touched(out: Found) -> None:
    """An agent whose file is imported by one that was not read to its end may have more tools
    than were found; so may every agent once the scan is out of time. Asked once all is read."""
    repo = out.repo
    failed = {u.file for u in repo.failed} | set(repo.unfinished)
    out.silent = [u for u in out.silent if u.file not in failed]  # one line a file
    if repo.clock.over:
        why = "the scan was out of time before it had read every use of this agent"
        repo.failed = [u for u in repo.failed if "the scan was out of time" not in u.why]
        left = [rel for rel in repo.unfinished if rel not in {u.file for u in repo.failed}]
        if left:
            first, more = left[0], len(left) - 1
            also = f", and so were {more} more files" if more else ""
            line = Unread(first, 1, f"the scan was out of time before this file was read{also}")
            repo.failed.append(line)
        for agent in out.agents:
            agent.add([], [Unread(agent.file, agent.line, why)])
        return
    for rel in repo.partial:
        text = repo.text(rel) if rel in repo.paths else None
        names = set(re.findall(r"[\w-]+", " ".join(_IMPORT_LINE.findall(text or ""))))
        for agent in out.agents:
            homes = {agent.file, *(t.file for t in agent.tools)}
            stems = {Path(f).stem for f in homes} | {Path(f).parent.name for f in homes} - {""}
            if rel == agent.file or (rel not in homes and stems & names):
                why = "this file was not read to its end, and may give this agent more tools"
                agent.add([], [Unread(rel, 1, why)])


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
    later: list = []
    for module in modules:
        _PyAgents(repo, module, out, later).read()
    _brought(repo, out, later)
    for rel in scripts:
        script = repo.script(rel)
        if script is not None and not script.broken:
            with repo.reading(rel):
                jsagents.read(repo, script, out)
    every = [*[t for a in out.agents for t in a.tools], *out.unlisted]
    listed = {id(t.code[1]) for t in every if t.code and t.code[1]}
    for module in modules:
        with repo.reading(module.rel):
            for fn, scope, library, call in _loose(repo, module):
                if id(fn) not in listed:
                    reader = _List(repo, library, scope, fn.lineno)
                    reader.function(fn, scope, call, scope)
                    out.unlisted += reader.tools
    _silent(repo, modules, scripts, out)
    for agent in out.agents:
        agent.unread.sort(key=lambda u: (u.file, u.line))
    out.agents.sort(key=lambda a: (a.file, a.line))
    counts["capped"] = repo.capped
    counts["big"] = repo.big
    out.counts = counts
    out.unread = list(dict.fromkeys(out.unread))
    out.repo = repo
    touched(out)
    return out
