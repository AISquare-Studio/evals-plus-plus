"""The agents of TypeScript and JavaScript files and the tools found for each, read from their text.

As in Python, what is found is said, and never that it is all.
"""

from __future__ import annotations

import re

from evals_plus_plus import keys as shape
from evals_plus_plus.jstext import Script
from evals_plus_plus.source import (
    GENERIC,
    MAX_HOPS,
    MCP,
    MCP_WHY,
    Agent,
    Found,
    Repo,
    Tool,
    Unread,
    file_name,
)

VERCEL, OPENAI_AGENTS = "Vercel AI SDK", "OpenAI Agents"
RUNTIME_WHY = "tools made at run time"
_VERCEL_CALLS = {"generateText", "streamText", "generateObject", "streamObject", "streamUI"}
_VERCEL_AGENTS = {"ToolLoopAgent", "Experimental_Agent", "Agent"}
_VERCEL_HOMES = {"ai", "ai/rsc", "@ai-sdk/rsc"}
_JS_AGENTS = {"Agent", "RealtimeAgent", "SandboxAgent"}
_PATH = re.compile(r"(?<![\w$.])[A-Za-z_$][\w$.]*")
# Options that may bring tools which only a run would show.
_MAY_ADD = {
    "mcpServers": MCP_WHY,
    "capabilities": "its capabilities may add tools",
    "prepareCall": "prepareCall may give it other tools",
}
# What a tool may be told that says nothing of a check or an approval.
_TELLS = {
    *("name", "title", "description", "inputSchema", "parameters", "execute", "generate", "type"),
    *("outputSchema", "strict", "toModelOutput", "providerOptions", "inputExamples"),
    "contextSchema",
}


class JsList:
    """Reads one agent's tools value in a Script into tools and unread parts."""

    def __init__(self, repo: Repo, library: str, script: Script, at: int):
        self.repo, self.library, self.script, self.at = repo, library, script, at
        self.tools: list[Tool] = []
        self.unread: list[Unread] = []
        self.seen: set[tuple] = set()

    def no(self, why: str, script: Script, at: int) -> None:
        self.unread.append(Unread(script.rel, script.line(at), why))

    def add(self, name: str, script: Script, at: int, **more) -> None:
        line = script.line(at)
        tool = Tool(shape.shown(name), script.rel, line, library=self.library, **more)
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
        name, call = script.name(a, b), self.called(script, a, b)
        if name and script.declared(name, a) is None:
            return "tools handed in as an argument"
        if name in script.imports:
            return "tools from another file or package"
        if name:
            return "tools set in a place that was not found, or at run time"
        base = call[0].split(".")[0] if call else ""
        texts = [script.mask[a:b], script.imports.get(base, ("", ""))[0]]
        texts += [script.mask[x:y] for x, y in script.declared(base, a) or []] if base else []
        if any(map(MCP.search, texts)):
            return MCP_WHY
        return "tools that come from a call" if call else RUNTIME_WHY

    def all(self, script: Script, a: int, b: int) -> None:
        """Each tool of a list or an object, and what the file adds to it by name later."""
        via: list[tuple] = []
        found = self.follow(script, a, b, via=via)
        if found is None:
            self.no(self._why(script, *script.trim(a, b)), script, a)
        elif (found[0].rel, *found[1:]) not in self.seen:
            self.seen.add((found[0].rel, *found[1:]))
            self._all(*found)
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
        elif not where.mask.endswith(".tools", a, b) or not self._of_agent(where, a, b - 6):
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
                self.no("tools changed at run time", script, a)

    def _of_agent(self, script: Script, a: int, b: int) -> bool:
        """`other.tools`, where `other` is an agent this repo makes: the tools it was given."""
        found = self.follow(script, a, b)
        made = made_by(self, *found) if found else None
        if made is None:
            return False
        mark = ("agent", found[0].rel, found[1])
        if mark not in self.seen:
            self.seen.add(mark)
            self.options(*made)
            self.changes(script, f"{script.name(a, b)}.tools", a)
        return True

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
        elif MCP.search(callee):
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
            self.no("tools that come from a call", where, a)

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
        code = (script, run) if run else None
        sure = not spreads and set(keys) <= _TELLS
        self.add(name, script, at, described=described, code=code, schema=schema, sure=sure)

    def options(self, script: Script, args: list) -> tuple[Script, dict] | None:
        """Read the options an agent or a model call is given: its tools and what may add more.
        None when they are no object the code spells out."""
        via: list[tuple] = []
        found = self.follow(script, *script.trim(*args[0]), via=via) if args else None
        if found is None or found[0].mask[found[1]] != "{":
            return None
        where, brace, _ = found
        keys, spreads = where.props(brace)
        if "tools" in keys:
            self.all(where, *keys["tools"])
        for a, b in spreads:
            self._spread(where, a, b)
        for late, name, at in via:  # options.tools = {...}, after they are first set
            for how, key, a, b in late.changed(name, at):
                if how == "key" and key == "tools":
                    self.all(late, a, b)
                elif how == "all":
                    self._spread(late, a, b)
        for word, why in _MAY_ADD.items():
            a, b = where.trim(*keys.get(word, (0, 0)))
            if a < b and where.mask[a:b].replace(" ", "") != "[]":
                self.no(why, where, a)
        return where, keys

    def _spread(self, script: Script, a: int, b: int) -> None:
        """`...options`: its tools when it is an object set in the code, else an unread part."""
        found = self.follow(script, a, b)
        if found is None or found[0].mask[found[1]] != "{":
            self.no("its options are spread from elsewhere", script, a)
        elif "tools" in found[0].props(found[1])[0]:
            self.all(found[0], *found[0].props(found[1])[0]["tools"])

    def _text(self, script: Script, span: tuple | None) -> str:
        found = self.follow(script, *span) if span else None
        return (found[0].string(found[1]) or "") if found else ""


def known_names(script: Script) -> dict[str, tuple[str, str]]:
    """What a file calls the agents and model calls of the two libraries read here, each with
    its library and real name."""
    names: dict = {}
    for name, (module, real) in script.imports.items():
        if module in _VERCEL_HOMES:
            library, known = VERCEL, _VERCEL_CALLS | _VERCEL_AGENTS
        elif module.startswith("@openai/agents"):
            library, known = OPENAI_AGENTS, _JS_AGENTS
        else:
            continue
        if real == "*":
            names.update({f"{name}.{r}": (library, r) for r in known})
        elif real in known:
            names[name] = (library, real)
    _js_aliases(script, names)
    return names


def framework(script: Script) -> tuple[str, int]:
    """The agent library a file imports, and the line, or "". A type is not there at run time."""
    for module, _ in script.imports.values():
        library = VERCEL if module in _VERCEL_HOMES else ""
        library = OPENAI_AGENTS if module.startswith("@openai/agents") else library
        if library:
            return library, script.line(max(0, script.text.find(module)))
    return "", 1


def made_by(reader: JsList, script: Script, a: int, b: int) -> tuple | None:
    """The call that makes an agent, as `JsList.options` takes it, or None."""
    called = reader.called(script, a, b)
    if called is None:
        return None
    name = called[0][: -len(".create")] if called[0].endswith(".create") else called[0]
    real = script.once(known_names).get(name, ("", ""))[1]
    return (script, script.args(called[1])) if real[:1].isupper() else None


def read(repo: Repo, script: Script, out: Found) -> None:
    """Every agent one TypeScript or JavaScript file makes with the two libraries read here."""
    names = script.once(known_names)
    classes = _js_classes(script, names)
    ours = any(library == OPENAI_AGENTS for library, _ in names.values())
    for m in _PATH.finditer(script.mask) if names else ():
        path, at = m.group(), m.start()
        if ours and path.endswith(".clone"):
            _clone(repo, script, m, out)
            continue
        made = path.endswith(".create")
        called = path[: -len(".create")] if made else path
        if called == "super":
            inside = [c for c in classes if c[0] < at < c[1]]
            called, made = (inside[-1][2], True) if inside else (called, made)
        if called not in names:
            continue
        paren = script.opening(m.end())
        args = script.args(paren) if paren >= 0 else []
        library, real = names[called]
        new = re.search(r"\bnew\s*$", script.mask[max(0, at - 20) : at])
        if not args or (real[:1].isupper() and not (made or new)):
            continue
        reader = JsList(repo, library, script, at)
        options = reader.options(script, args)
        if options is None:
            why = "the options of this call come from elsewhere"
            out.unread.append(Unread(script.rel, script.line(at), why))
            continue
        if library == OPENAI_AGENTS:
            reader.changes(script, f"{_js_var(script, at)}.tools", at)
        if real in _VERCEL_CALLS and not (reader.tools or reader.unread):
            out.plain_calls.append(Unread(script.rel, script.line(at), ""))
            continue
        _keep(reader, script, at, options, out)


def _keep(reader: JsList, script: Script, at: int, options: tuple, out: Found) -> None:
    where, keys = options
    name = reader._text(where, keys.get("name") or keys.get("id"))
    named = shape.shown(name or _js_name(script, at))
    agent = Agent(named, reader.library, script.rel, script.line(at))
    agent.add(reader.tools, reader.unread)
    if "handoffs" in keys:
        a, b = where.trim(*keys["handoffs"])
        parts = where.split(a + 1, b - 1) if where.mask[a : a + 1] == "[" else []
        agent.handoffs = [shape.shown(n) for n in (where.name(*p) for p in parts) if n]
    out.agents.append(agent)


def _clone(repo: Repo, script: Script, m: re.Match, out: Found) -> None:
    """`agent.clone({ ... })`: an OpenAI Agents agent with the first one's tools or its own."""
    paren, base = script.opening(m.end()), m.group()[: -len(".clone")]
    args = script.args(paren) if paren >= 0 else []
    at = m.start()
    reader = JsList(repo, OPENAI_AGENTS, script, at)
    options = reader.options(script, args) or (script, {})
    found = reader.follow(script, at, at + len(base))
    if not (found and made_by(reader, *found)):
        if not {"tools", "instructions", "handoffs"} & set(options[1]):
            return
        reader.no("it is a copy of an agent that was not found", script, at)
    elif "tools" not in options[1]:
        reader._of_agent(script, at, at + len(base))
    reader.changes(script, f"{_js_var(script, at)}.tools", at)
    _keep(reader, script, at, options, out)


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
