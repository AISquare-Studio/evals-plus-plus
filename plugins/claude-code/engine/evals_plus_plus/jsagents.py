"""The agents of TypeScript and JavaScript files, read from their text.

As in Python, an exact count needs every use of the agent, of its tools and of its options to be
one known here. Any other, such as a function they are handed to, is said with its line.
"""

from __future__ import annotations

import re

from evals_plus_plus import keys as secret
from evals_plus_plus.jstext import Script
from evals_plus_plus.source import (
    GENERIC,
    MAX_HOPS,
    Agent,
    Found,
    Repo,
    Tool,
    Unread,
    file_name,
)
from evals_plus_plus.uses import BRANCH_WHY, MCP_WHY

VERCEL, OPENAI_AGENTS = "Vercel AI SDK", "OpenAI Agents"
RUNTIME_WHY = "the list is built at run time"
SANDBOX_WHY = "a sandbox agent gets tools for files and a shell unless capabilities says otherwise"
_MCP = re.compile(r"mcp", re.IGNORECASE)
_VERCEL_CALLS = {"generateText", "streamText", "generateObject", "streamObject", "streamUI"}
_VERCEL_AGENTS = {"ToolLoopAgent", "Experimental_Agent", "Agent"}
_VERCEL_HOMES = {"ai", "ai/rsc", "@ai-sdk/rsc"}
_JS_AGENTS = {"Agent", "RealtimeAgent", "SandboxAgent"}
# Calls of these libraries that check, list or name tools, and hand them to no model.
_JS_NO_AGENT = re.compile(r"(experimental_)?(get|validate|safeValidate|convert|toolNamespace)")
_PATH = re.compile(r"(?<![\w$.])[A-Za-z_$][\w$.]*")
_LOADS = re.compile(r"\bimport\(\s*(?=['\"`])")
# What reads a list, an object of tools or an agent and leaves it as it is.
_READS = {
    *("length", "map", "filter", "slice", "concat", "find", "findIndex", "some", "every", "at"),
    *("forEach", "includes", "indexOf", "join", "entries", "keys", "values", "reduce", "flatMap"),
    *("flat", "toString", "hasOwnProperty"),
}
_SETS = {"push", "unshift", "splice"}  # read by `changes`
_AGENT_WORDS = {
    *("name", "instructions", "model", "modelSettings", "handoffs", "handoffDescription", "prompt"),
    *("outputType", "inputGuardrails", "outputGuardrails", "toolUseBehavior", "clone", "asTool"),
    *("on", "off", "once", "emit", "getSystemPrompt", "getPrompt", "getAllTools", "generate"),
    *("stream", "respond", "id", "version", "tools", "mcpServers", "getEnabledHandoffs", "toJSON"),
}
_JS_LOOKS = re.compile(
    r"(console\.\w+|Object\.(keys|values|entries|freeze|assign|fromEntries)|JSON\.stringify"
    r"|Array\.(isArray|from)|structuredClone|String|Boolean|\w+(\.\w+)*\.(concat|run|runStreamed))"
)
_KEYWORDS = {"if", "while", "switch", "for", "catch"}
_CALLEE = re.compile(r"([\w$.]+)\s*(?:<[^()]{0,200}>)?\s*$")
_CAST = re.compile(r"\s*(?:as|satisfies)\s+[\w$.<>\[\]| ]{1,200}")
_MEMBER = re.compile(r"\??\.\s*([\w$]+)\s*(\(|(?:\?\?|\|\||&&)?=(?![=>]))?")
_NAMED = re.compile(r"\b(const|let|var)\s+([\w$]+)\s*(?::[^=;]{1,200})?=\s*(?:await\s+|new\s+)*$")
_KEPT = "is kept in "
_AGAIN = re.compile(r"\bexport\s*(\*|\{[^{}]{0,2000}\})\s*from\s*(?=['\"])")


class JsList:
    """Reads one agent's tools value in a Script into tools and unread parts."""

    def __init__(self, repo: Repo, library: str, script: Script, at: int):
        self.repo, self.library, self.script, self.at = repo, library, script, at
        self.tools: list[Tool] = []
        self.unread: list[Unread] = []
        self.seen: set[tuple] = set()
        self.open: set[tuple] = set()

    def no(self, why: str, script: Script, at: int, once: bool = False) -> None:
        if not (once and any(u.why == why and u.file == script.rel for u in self.unread)):
            self.unread.append(Unread(script.rel, script.line(at), why))

    def add(self, name: str, script: Script, at: int, **more) -> None:
        line = script.line(at)
        tool = Tool(secret.shown(name), script.rel, line, library=self.library, **more)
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
            self.used(where, name, at)

    def _all(self, where: Script, a: int, b: int) -> None:
        text = where.mask[a : min(b, a + 20)]
        if text in ("undefined", "null", ""):
            return
        if text[0] == "{" and where.pairs.get(a) == b - 1:
            self._object(where, a)
        elif text[0] == "[" and where.pairs.get(a) == b - 1:
            for x, y in where.split(a + 1, b - 1):
                self._item(where, x, y)
        elif where.mask.endswith(".tools", a, b) and self._of_agent(where, a, b - len(".tools")):
            return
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
            if how != "unknown" and script.conditional(a, at):
                self.no(BRANCH_WHY, script, a, once=True)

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
            name = script.name(a, b)
            self.changes(script, f"{name}.tools", a)
        return True

    # Every other use of a name.

    def used(self, script: Script, name: str, at: int, agent: bool = False) -> None:
        """Say each use of a name, here and where it is imported, that may change what it holds."""
        home = script.home(name, at)
        mark = ("used", script.rel, name, home)
        if mark in self.seen:
            return
        self.seen.add(mark)
        for i in script.places(name, at):
            does = self._use(script, i, i + len(name), agent)
            if does:
                self.no(f"{name} {does}", script, i, once=True)
        if home in (None, -1):
            self._exported(script, name, agent)

    def _exported(self, script: Script, name: str, agent: bool) -> None:
        for rel in self.repo.importers(script.rel):
            text = self.repo.text(rel) or ""
            if name not in text and "*" not in text and "default" not in script.mask:
                continue
            other = self.repo.script(rel)
            if other is None or other.broken or ("from", rel, name) in self.seen:
                continue
            self.seen.add(("from", rel, name))
            end = len(other.mask)
            for local, (module, real) in list(other.imports.items()):
                if self.repo.js_local(module, rel) != script.rel:
                    continue
                default = real == "default" and re.search(
                    rf"\bexport\s+default\s+{re.escape(name)}\b", script.mask
                )
                if real == name or default:
                    self.changes(other, f"{local}.tools" if agent else local, end)
                    self.used(other, local, end, agent)
                elif real == "*":
                    self.changes(other, f"{local}.{name}", end)
                    for i in other.places(local, end):
                        stop = i + len(local) + 1 + len(name)
                        if other.mask[i:stop] == f"{local}.{name}":
                            does = self._use(other, i, stop, agent)
                            if does:
                                self.no(f"{name} {does}", other, i, once=True)
            for m in _AGAIN.finditer(other.mask):
                again = m.group(1) == "*" or re.search(rf"\b{re.escape(name)}\b", m.group(1))
                module = other.string(m.end()) or ""
                if again and self.repo.js_local(module, rel) == script.rel:
                    self._exported(other, name, agent)

    def _use(self, script: Script, i: int, j: int, agent: bool) -> str:
        """What a use of a name does to it that a scan cannot follow, or ""."""
        self.repo.clock.check()
        key = (i, j, agent)
        if key not in script.uses:
            script.uses[key] = self._plain_use(script, i, j, agent)
        does = script.uses[key]
        if does is None:
            does = self._own_use(script, i, j, agent)
        held = does[len(_KEPT) :] if does.startswith(_KEPT) else ""
        # An object whose own uses are read is no place to lose sight of it.
        return "" if held and any(s[:3] == ("used", script.rel, held) for s in self.seen) else does

    def _plain_use(self, script: Script, i: int, j: int, agent: bool) -> str | None:
        """The same for every agent; None when there is more to read for each."""
        mask = script.mask
        cast = _CAST.match(mask, j)
        j = cast.end() if cast else j
        after = mask[j : j + 300].lstrip()
        before = mask[max(0, i - 300) : i].rstrip()
        word = re.search(r"[\w$]*$", before).group()
        if word in ("const", "let", "var", "typeof", "function", "class", "of", "in", "import"):
            return ""
        if after.startswith("from") or word == "instanceof" or before.endswith("..."):
            return ""
        if after.startswith((".", "?.")):
            return None if agent else self._member(script, i, j, agent)
        if after.startswith("[") or re.match(r"(\?\?|\|\||&&)?=(?![=>])", after):
            return "is set in more than one place" if agent and after[0] != "[" else ""
        if re.match(r"[=!]==?|&&|[<>]|\?(?!\?)", after) or before.endswith("!"):
            return ""  # only a test
        if re.match(r"\?\?|\|\|", after) or before.endswith(("?", "||", "??")):
            return "is one of several, picked at run time"
        if word in ("return", "yield") or before.endswith("=>"):
            return "is given back by a function"
        if before.endswith("="):
            return None
        return self._inside(script, i)

    def _own_use(self, script: Script, i: int, j: int, agent: bool) -> str:
        """A use that adds to this agent's tools, or gives them another name."""
        if _MEMBER.match(script.mask, j + _spaces(script.mask, j)):
            return self._member(script, i, j, agent)
        return self._again(script, i, agent)

    def _member(self, script: Script, i: int, j: int, agent: bool) -> str:
        m = _MEMBER.match(script.mask, j + _spaces(script.mask, j))
        if m is None:
            return ""
        word, then = m.group(1), m.group(2) or ""
        if agent and word == "tools" and not then:
            end = m.end(1)
            follows = re.match(r"\??\.\s*([\w$]+)", script.mask[end : end + 80].lstrip())
            if follows and follows.group(1) in _SETS:
                return ""
            does = self._use(script, i, end, False)
            return f"has its tools read, and that {does}" if does else ""
        if agent and word == "mcpServers" and (then or ".push(" in script.mask[j : j + 40]):
            self.no(MCP_WHY, script, i)
            return ""
        if word in (_AGENT_WORDS if agent else _READS | _SETS) or (not agent and then != "("):
            return ""
        return (
            f"has {word}() called, which this scan does not know"
            if then == "("
            else (f"has its {word} {'set' if then else 'used'}")
        )

    def _again(self, script: Script, i: int, agent: bool) -> str:
        """`const more = tools`: another name for the same thing, with uses of its own."""
        m = _NAMED.search(script.mask, max(0, i - 300), i)
        if m is None:
            return "is kept under another name"
        self.changes(script, f"{m.group(2)}.tools" if agent else m.group(2), i)
        self.used(script, m.group(2), i, agent)
        return ""

    def _inside(self, script: Script, i: int) -> str:
        """A use as a call's argument, or in an object or a list the code writes out."""
        mask, boxed = script.mask, False
        for at in script.inside(i):
            before = mask[max(0, at - 300) : at].rstrip()
            word = re.search(r"[\w$]*$", before).group()
            if mask[at] == "(":
                m = _CALLEE.search(before)
                callee = m.group(1) if m else ""
                if not callee or callee in ("return", "await"):
                    if before.endswith("=>"):
                        return "is given back by a function"
                    continue  # brackets that only group
                if callee in _KEYWORDS or _JS_LOOKS.fullmatch(callee):
                    return ""
                home = script.imports.get(callee.split(".")[0], ("", ""))[0]
                if home in _VERCEL_HOMES or home.startswith("@openai/agents"):
                    return ""
                if callee in script.once(known_names)[0]:
                    return ""
                shown = secret.shown(callee[-40:])
                return f"is handed to {shown}(), which may change it"
            block = before.endswith((")", "=>", ";", "{", "}")) or word in ("else", "try", "do")
            if mask[at] == "{" and (block or not before):
                break
            if mask[at] == "{" and script.mask[script.pairs[at] + 1 :][:20].split()[:1] == ["from"]:
                return ""  # import { tools } from, export { tools } from
            if word == "export":
                return ""
            if mask[at] == "[" and re.search(r"[\w$)\]]$", before) and word != "return":
                return ""  # x[name]
            if word == "return":
                return "is given back by a function"
            boxed = True
            if before.endswith("="):
                m = _NAMED.search(mask, max(0, at - 300), at)
                return _KEPT + (m.group(2) if m else "another object")
        return "is kept in another object" if boxed else ""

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

    def options(
        self, library: str, real: str, script: Script, at: int, args: list
    ) -> tuple[Script, int, dict] | None:
        """Read the options an agent or a model call is given: its tools and what may add more.
        None when they are no object the code spells out."""
        via: list[tuple] = []
        found = self.follow(script, *script.trim(*args[0]), via=via) if args else None
        if found is None or found[0].mask[found[1]] != "{":
            return None
        where, brace, _ = found
        keys, spreads = where.props(brace)
        self.seen |= {("used", s.rel, name, "options") for s, name, _ in via}
        if "tools" in keys:
            self.all(where, *keys["tools"])
        for a, b in spreads:
            # What is spread before `tools` is set is replaced by it.
            if "tools" not in keys or a > keys["tools"][0]:
                _spread_tools(self, where, a, b)
        for options, name, x in via:
            _late_options(self, options, name, x)
            self.used(options, name, x)
        if real == "SandboxAgent":
            a, b = where.trim(*keys.get("capabilities", (0, 0)))
            if where.mask[a:b].replace(" ", "") != "[]":
                why = "its capabilities may add tools of their own"
                self.no(why if a else SANDBOX_WHY, where, a or brace)
        if "mcpServers" in keys:
            a, b = where.trim(*keys["mcpServers"])
            if where.mask[a:b].replace(" ", "") != "[]":
                self.no(MCP_WHY, where, a)
        if "prepareCall" in keys:
            self.no(
                "prepareCall may give it other tools at run time", where, keys["prepareCall"][0]
            )
        return where, brace, keys

    def _text(self, script: Script, span: tuple | None) -> str:
        found = self.follow(script, *span) if span else None
        return (found[0].string(found[1]) or "") if found else ""


def _spaces(text: str, at: int) -> int:
    part = text[at : at + 300]
    return len(part) - len(part.lstrip())


def known_names(script: Script) -> tuple[dict, set]:
    """What a file calls the agents and model calls of the two libraries read here, each with
    its library and real name; and the names of their other calls."""
    names, other = {}, set()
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
        elif not _JS_NO_AGENT.match(real):
            other.add(name)
    _js_aliases(script, names)
    return names, other


def framework(script: Script) -> tuple[str, int]:
    """The agent library a file imports, and the line, or "". A type is not there at run time."""
    for module, _ in script.imports.values():
        library = VERCEL if module in _VERCEL_HOMES else ""
        library = OPENAI_AGENTS if module.startswith("@openai/agents") else library
        if library:
            return library, script.line(max(0, script.text.find(module)))
    return "", 1


def made_by(reader: JsList, script: Script, a: int, b: int) -> tuple | None:
    """What `JsList.options` takes, when a span is a call that makes an agent."""
    called = reader.called(script, a, b)
    if called is None:
        return None
    name = called[0][: -len(".create")] if called[0].endswith(".create") else called[0]
    library, real = script.once(known_names)[0].get(name, ("", ""))
    return (library, real, script, a, script.args(called[1])) if real[:1].isupper() else None


def read(repo: Repo, script: Script, out: Found) -> None:
    """Every agent one TypeScript or JavaScript file makes with the two libraries read here."""
    names, other = script.once(known_names)
    classes = _js_classes(script, names)
    homes = {module for module, _ in script.imports.values()}
    for m in _LOADS.finditer(script.mask):
        module = script.string(m.end()) or ""
        if (module in _VERCEL_HOMES or module.startswith("@openai/agents")) and module not in homes:
            why = f"{module} is loaded at run time, and what is made with it is not followed"
            out.unread.append(Unread(script.rel, script.line(m.start()), why))
    ours = any(h.startswith("@openai/agents") for h in homes)
    if not (names or other):
        return
    for m in _PATH.finditer(script.mask):
        repo.clock.check()
        path, at = m.group(), m.start()
        if ours and path.endswith(".clone"):
            _clone(repo, script, m, out)
            continue
        made = path.endswith(".create")
        called = path[: -len(".create")] if made else path
        if called == "super":
            inside = [c for c in classes if c[0] < at < c[1]]
            called, made = (inside[-1][2], True) if inside else (called, made)
        if called not in names and called not in other:
            continue
        paren = script.opening(m.end())
        args = script.args(paren) if paren >= 0 else []
        if called in other:
            a = script.trim(*args[0])[0] if args else -1
            if a >= 0 and script.mask[a] == "{" and "tools" in script.props(a)[0]:
                why = f"{called}() is given tools, and this scan does not read it"
                out.unread.append(Unread(script.rel, script.line(at), why))
            continue
        library, real = names[called]
        new = re.search(r"\bnew\s*$", script.mask[max(0, at - 20) : at])
        if not args or (real[:1].isupper() and not (made or new)):
            continue
        reader = JsList(repo, library, script, at)
        options = reader.options(library, real, script, at, args)
        if options is None:
            why = f"{called}: its options come from elsewhere"
            out.unread.append(Unread(script.rel, script.line(at), why))
            continue
        if library == OPENAI_AGENTS:
            _agent_uses(reader, script, at)
        if real in _VERCEL_CALLS and not (reader.tools or reader.unread):
            line = script.line(at)
            out.plain_calls.append(Unread(script.rel, line, "a model call with no tools"))
            continue
        _keep(reader, script, at, options, out)


def _agent_uses(reader: JsList, script: Script, at: int) -> None:
    """What is done with an OpenAI Agents agent after it is made: its list can change."""
    var = _js_var(script, at)
    if var:
        reader.changes(script, f"{var}.tools", at)
        reader.used(script, var, at, agent=True)
        return
    start = at - len(re.search(r"(?:\bnew\s*)?$", script.mask[max(0, at - 20) : at]).group())
    stop = script.pairs.get(script.opening(at + len(_PATH.match(script.mask, at).group())), at)
    does = reader._use(script, start, stop + 1, True)
    if does:
        reader.no(f"the agent {does}", script, at)


def _keep(reader: JsList, script: Script, at: int, options: tuple, out: Found) -> None:
    where, brace, keys = options
    name = reader._text(where, keys.get("name") or keys.get("id"))
    named = secret.shown(name or _js_name(script, at))
    agent = Agent(named, reader.library, script.rel, script.line(at))
    agent.add(reader.tools, reader.unread)
    if "handoffs" in keys:
        a, b = where.trim(*keys["handoffs"])
        parts = where.split(a + 1, b - 1) if where.mask[a : a + 1] == "[" else []
        agent.handoffs = [secret.shown(n) for n in (where.name(*p) for p in parts) if n]
    agent.node = (where, brace)
    out.agents.append(agent)


def _clone(repo: Repo, script: Script, m: re.Match, out: Found) -> None:
    """`agent.clone({ ... })`: an OpenAI Agents agent with the first one's tools or its own."""
    paren, base = script.opening(m.end()), m.group()[: -len(".clone")]
    args = script.args(paren) if paren >= 0 else []
    at = m.start()
    reader = JsList(repo, OPENAI_AGENTS, script, at)
    options = reader.options(OPENAI_AGENTS, "Agent", script, at, args)
    found = reader.follow(script, at, at + len(base))
    made = made_by(reader, *found) if found else None
    keys = options[2] if options else {}
    if made is None and not {"tools", "instructions", "handoffs"} & set(keys):
        return
    if "tools" not in keys and not reader._of_agent(script, at, at + len(base)):
        reader.no(f"it is a copy of {secret.shown(base)}, which was not found", script, at)
    _agent_uses(reader, script, at)
    _keep(reader, script, at, options or (script, at, {}), out)


def _spread_tools(reader: JsList, script: Script, a: int, b: int) -> None:
    """`...options`: its tools when it is an object set in the code, else an unread part."""
    found = reader.follow(script, a, b)
    if found is not None and found[0].mask[found[1]] == "{":
        keys, more = found[0].props(found[1])
        if "tools" in keys:
            reader.all(found[0], *keys["tools"])
        if not more:
            return
    reader.no("its options are spread from elsewhere", script, a)


def _late_options(reader: JsList, script: Script, name: str, at: int) -> None:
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
