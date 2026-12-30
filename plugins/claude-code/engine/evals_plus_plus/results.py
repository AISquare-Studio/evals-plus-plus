"""`evals++ coverage --results FILE`: a result file another tool exported, read for the tool calls
in it. It knows promptfoo's output JSON, LangSmith runs, OpenInference spans (Phoenix, Arize) and
OpenTelemetry GenAI spans, each by its documented shape, as JSON, JSON Lines or JSON objects one
after another.

It gives back tool names and counts only: no input, argument or answer leaves `read`, and no
error quotes the file. It opens the one file it is given. Standard library only.
"""

from __future__ import annotations

import json
import re
from collections import Counter

from evals_plus_plus.look import clean

PROMPTFOO = "promptfoo results"
LANGSMITH = "LangSmith runs"
OPENINFERENCE = "OpenInference spans"
GENAI = "OpenTelemetry GenAI spans"
# In this order: a promptfoo file may hold spans too, and one span may follow both conventions.
FORMATS = (PROMPTFOO, LANGSMITH, OPENINFERENCE, GENAI)

_SPACE = re.compile(r"\s*")
_FENCED = re.compile(r"^[ \t]*```.*?(?:^[ \t]*```|\Z)", re.S | re.M)
_BLOCK = re.compile(r"^[ \t]*(?=[\[{])", re.M)
# Lines of one answer tried as JSON before the rest is left as text.
MAX_TRIES = 50
MAX_NAME = 128
_WORD = re.compile(r"[\w.:/-]+")
# A part of a model's message that is a tool call, in OpenAI's, Anthropic's and LangSmith's words.
_CALL_TYPES = (
    "function_call",
    "custom_tool_call",
    "mcp_call",
    "tool_use",
    "server_tool_use",
    "mcp_tool_use",
    "tool_call",
    "server_tool_call",
)
# Where a model's answer holds its messages, and a message its parts.
_HOLDERS = (
    "message",
    "messages",
    "content",
    "output",
    "choices",
    "generations",
    "candidates",
    "parts",
    "kwargs",
    "additional_kwargs",
)
_NOT_THE_MODEL = ("user", "human", "system", "developer", "tool", "function")
# Attributes that hold what the model was given: earlier calls and tool lists, not new calls.
_GIVEN = ("llm.input_messages", "llm.tools", "gen_ai.input", "gen_ai.tool.definitions", "input")
_OPENINFERENCE_ASKED = re.compile(
    r"llm\.output_messages\.\d+\.message\."
    r"(?:tool_calls\.\d+\.tool_call\.function\.name|function_call_name)"
)
# The same calls again, where a message keeps its parts in order.
_OPENINFERENCE_PART = re.compile(
    r"llm\.output_messages\.\d+\.message\.contents\.\d+\.tool_call\.function\.name"
)
_GENAI_PART = re.compile(r"(gen_ai\.output\.messages\.\d+\.parts\.\d+\.)type")
_OPENINFERENCE_KINDS = (
    "LLM",
    "CHAIN",
    "TOOL",
    "RETRIEVER",
    "RERANKER",
    "EMBEDDING",
    "AGENT",
    "GUARDRAIL",
    "EVALUATOR",
    "PROMPT",
    "DECISION",
)


# What promptfoo writes for an answer under PROMPTFOO_STRIP_RESPONSE_OUTPUT.
STRIPPED = "[output stripped]"


class Unread(Exception):
    """A file that cannot be counted: one line that names it and never quotes it."""


def _name(value: object) -> str | None:
    """A tool's name, or None for what cannot be one: text that long may be somebody's words."""
    if not isinstance(value, str):
        return None
    name = value.strip()
    return name if name and len(name) <= MAX_NAME and "\n" not in name else None


def _loads(text: str) -> object:
    try:
        return json.loads(text)
    except (ValueError, RecursionError):
        return None


def _one(value: object) -> Counter:
    name = _name(value)
    return Counter({name: 1}) if name else Counter()


def _asked(value: object) -> Counter:
    """The tool calls a model's answer holds. A message may give the same call in two places, as
    LangChain does, so within one message the larger count of the two stands, not their sum."""
    if isinstance(value, list):
        return sum((_asked(v) for v in value), Counter())
    if not isinstance(value, dict) or value.get("role") in _NOT_THE_MODEL:
        return Counter()
    called = value.get("function")
    if value.get("type") in _CALL_TYPES or ("toolUseId" in value and "input" in value):
        return _one(value.get("name"))
    # With its parameters and no arguments it is a tool's definition, not a call.
    if isinstance(called, dict) and "arguments" in called:
        return _one(called.get("name"))
    found = Counter()
    for key in ("functionCall", "function_call", "toolUse"):
        if isinstance(value.get(key), dict):
            found |= _one(value[key].get("name"))
    live = value.get("toolCall")
    listed = [value.get("tool_calls"), live.get("functionCalls") if isinstance(live, dict) else 0]
    for calls in listed:
        found |= _named(calls)
    for key in _HOLDERS:
        found |= _asked(value.get(key))
    return found


def _named(calls: object) -> Counter:
    """The names in a list that holds nothing but calls: each its own, or its `function`'s."""
    found = Counter()
    for call in calls if isinstance(calls, list) else []:
        if isinstance(call, dict):
            inner = call.get("function")
            found += _one(inner.get("name") if isinstance(inner, dict) else call.get("name"))
    return found


def _asked_in_text(text: str) -> Counter:
    """promptfoo writes a call as JSON on a line of its own, between lines of the answer's text.
    A block the answer fences is an example of a call, not one."""
    whole = _loads(text)
    if whole is not None:
        return _asked(whole)
    text = _FENCED.sub("", text)
    found, at, tries, decoder = Counter(), 0, 0, json.JSONDecoder()
    while tries < MAX_TRIES:
        start = _BLOCK.search(text, at)
        if not start:
            break
        try:
            value, at = decoder.raw_decode(text, start.end())
            found += _asked(value)
        except (ValueError, RecursionError):
            tries, at = tries + 1, start.end() + 1
    return found


def _answer(value: object) -> Counter:
    return _asked_in_text(value) if isinstance(value, str) else _asked(value)


def _any(value: object) -> object:
    """An OTLP AnyValue as a plain value; its keys in either of the two spellings files use."""
    if not isinstance(value, dict):
        return value
    for key, held in value.items():
        if held is None:
            continue
        kind = key.replace("_", "").lower()
        inner = held.get("values") if isinstance(held, dict) else None
        if kind == "arrayvalue":
            return [_any(v) for v in inner or []]
        if kind == "kvlistvalue":
            return _pairs(inner)
        return held
    return None


def _pairs(entries: object) -> dict:
    return {
        e["key"]: _any(e.get("value"))
        for e in (entries if isinstance(entries, list) else [])
        if isinstance(e, dict) and isinstance(e.get("key"), str)
    }


def _flatten(path: str, value: object, out: dict) -> None:
    """Attributes as dotted paths, however the file nests them: `llm.output_messages.0.message...`
    is a list of objects in one export and one long key in another."""
    if any(path == given or path.startswith(given + ".") for given in _GIVEN):
        return
    if path in ("gen_ai.output.messages", "llm.output_messages") and isinstance(value, str):
        value = _loads(value)
    if isinstance(value, dict):
        for key, held in value.items():
            _flatten(f"{path}.{key}" if path else str(key), held, out)
    elif isinstance(value, list):
        for i, held in enumerate(value):
            _flatten(f"{path}.{i}", held, out)
    else:
        out[path] = value


def _attributes(span: dict) -> dict | None:
    """A span's attributes: OTLP's list of pairs, an object, or a data frame's `attributes.`
    columns. None when it has none of the three."""
    held = span.get("attributes")
    if isinstance(held, list):
        held = _pairs(held)
    elif not isinstance(held, dict):
        lead = "attributes."
        held = {k[len(lead) :]: v for k, v in span.items() if k.startswith(lead)}
        if not held and "span_kind" not in span and "attributes" not in span:
            return None
    out: dict = {}
    _flatten("", held, out)
    return out


def _first(record: dict, *keys: str) -> object:
    context = record.get("context")
    for key in keys:
        for value in (record.get(key), context.get(key) if isinstance(context, dict) else None):
            if isinstance(value, str) and value:
                return value
    return None


class _File:
    """The calls of one file. A call shows twice in a trace, where the model asks for it and where
    the tool runs, so each trace counts, for each tool, the larger of the two."""

    def __init__(self):
        self.formats: set[str] = set()
        self.ran: list[tuple] = []  # (trace, span, parent, tool)
        self.asked: dict = {}
        self.seen: set[tuple] = set()
        self.stripped: set = set()

    def ask(self, trace: object, calls: Counter) -> None:
        self.asked[trace] = self.asked.get(trace, Counter()) + calls

    def again(self, trace: object, own: object) -> bool:
        """The file already gave this run or span, as a page read twice does."""
        if own is None:
            return False
        if (trace, own) in self.seen:
            return True
        self.seen.add((trace, own))
        return False

    def calls(self) -> Counter:
        tool_of = {(trace, own): tool for trace, own, _, tool in self.ran if own is not None}
        ran: dict = {}
        for trace, _, parent, tool in self.ran:
            # An MCP call is a span on each side of the wire, one right under the other.
            if tool_of.get((trace, parent)) != tool:
                ran.setdefault(trace, Counter())[tool] += 1
        traces = {**self.asked, **ran}
        none = Counter()
        return sum((ran.get(t, none) | self.asked.get(t, none) for t in traces), Counter())

    def walk(self, value: object, trace: object = None) -> None:
        if isinstance(value, list):
            for held in value:
                self.walk(held, trace)
            return
        if not isinstance(value, dict):
            return
        results = value.get("results")
        inner = results if isinstance(results, dict) else value
        rows = inner.get("results")
        if isinstance(rows, list) and (inner is results or "stats" in value or "table" in value):
            self.formats.add(PROMPTFOO)
            for row in rows:
                if isinstance(row, dict):
                    self.row(row)
            self.walk(value.get("traces"))
        elif "testIdx" in value and "promptIdx" in value:
            self.row(value)
        elif isinstance(value.get("run_type"), str):
            self.run(value, trace)
        elif "resourceSpans" in value or "resource_spans" in value:
            self.otlp(value.get("resourceSpans", value.get("resource_spans")))
        elif _attributes(value) is not None:
            self.span(value, trace)
        else:
            # A page of an API's answer, or a tool's list of traces, each with its spans.
            trace = _first(value, "traceId", "trace_id") or trace
            for key in ("runs", "traces", "spans", "data", "items"):
                self.walk(value.get(key), trace)

    def row(self, row: dict) -> None:
        self.formats.add(PROMPTFOO)
        response = row.get("response")
        if not isinstance(response, dict):
            return
        calls = _answer(response.get("output")) | _answer(response.get("raw"))
        metadata = response.get("metadata")
        if isinstance(metadata, dict):
            calls |= _named(metadata.get("toolCalls"))
        trace = _first(row, "traceId") or ("row", id(row))
        if response.get("output") == STRIPPED and not calls:
            self.stripped.add(trace)
        self.ask(trace, calls)

    def run(self, run: dict, trace: object) -> None:
        self.formats.add(LANGSMITH)
        own = _first(run, "id", "run_id")
        trace = _first(run, "trace_id") or trace or own or ("run", id(run))
        if not self.again(trace, own):
            kind = run["run_type"].lower()
            if kind == "tool" and _name(run.get("name")):
                parent = _first(run, "parent_run_id")
                self.ran.append((trace, own, parent, _name(run["name"])))
            elif kind == "llm":
                self.ask(trace, _answer(run.get("outputs")))
        self.walk(run.get("child_runs"), trace)

    def otlp(self, resources: object) -> None:
        for resource in resources if isinstance(resources, list) else []:
            scopes = []
            if isinstance(resource, dict):
                scopes = resource.get("scopeSpans", resource.get("scope_spans"))
            for scope in scopes if isinstance(scopes, list) else []:
                spans = scope.get("spans") if isinstance(scope, dict) else None
                for span in spans if isinstance(spans, list) else []:
                    if isinstance(span, dict):
                        self.span(span, None)

    def span(self, span: dict, trace: object) -> None:
        said = _attributes(span) or {}
        kind = said.get("openinference.span.kind") or span.get("span_kind") or span.get("kind")
        kind = kind.upper() if isinstance(kind, str) else None
        kind = kind if kind in _OPENINFERENCE_KINDS else None
        does = said.get("gen_ai.operation.name")
        listed = [v for k, v in said.items() if _OPENINFERENCE_ASKED.fullmatch(k)]
        parts = [v for k, v in said.items() if _OPENINFERENCE_PART.fullmatch(k)]
        if kind or listed or parts:
            self.formats.add(OPENINFERENCE)
        elif any(k.startswith(("gen_ai.", "ai.toolCall.")) for k in said):
            self.formats.add(GENAI)
        own = _first(span, "spanId", "span_id", "context.span_id")
        trace = _first(span, "traceId", "trace_id", "context.trace_id") or trace
        if self.again(trace, own):
            return
        title = span.get("name") if isinstance(span.get("name"), str) else ""
        tool = None
        if does == "execute_tool" or kind == "TOOL":
            tool = said.get("gen_ai.tool.name") or said.get("tool.name")
            # A tool's span with no name attribute is named by its title, when that is one word.
            bare = title[len("execute_tool ") :] if title.startswith("execute_tool ") else title
            tool = tool or (bare if _WORD.fullmatch(bare) else None)
        elif does is None and kind is None:
            keys = ("gen_ai.tool.name", "ai.toolCall.name")
            # The looser names promptfoo reads in its own traces mean anything elsewhere.
            keys += ("tool.name", "function.name") if PROMPTFOO in self.formats else ()
            tool = next((said[k] for k in keys if said.get(k)), None)
        if _name(tool):
            parent = _first(span, "parentSpanId", "parent_span_id", "parent_id", "parentId")
            self.ran.append((trace, own, parent, _name(tool)))
        found = [(_GENAI_PART.fullmatch(k), v) for k, v in said.items()]
        genai = [said.get(part.group(1) + "name") for part, v in found if part and v in _CALL_TYPES]
        # One span may give the same calls in all three places.
        calls = Counter()
        for names in (listed, parts, genai):
            calls |= sum((_one(name) for name in names), Counter())
        self.ask(trace, calls)


def _values(text: str, shown: str) -> list:
    """Every JSON value in the text: one, one a line, or one after another as a console exporter
    prints them."""
    values, at, decoder = [], _SPACE.match(text).end(), json.JSONDecoder()
    while at < len(text):
        try:
            value, at = decoder.raw_decode(text, at)
        except ValueError as e:
            line = text.count("\n", 0, getattr(e, "pos", at)) + 1
            raise Unread(f"{shown} is not JSON or JSON Lines: line {line} does not parse.") from e
        values.append(value)
        at = _SPACE.match(text, at).end()
    return values


def read(path: str) -> dict:
    """The file's `format`, its tool `calls`, a count for each name, and how many answers were
    `stripped` from it, whose calls nobody can count. Raises Unread, one line, for a file that
    cannot be read or holds none of the formats."""
    shown = clean(path)
    try:
        with open(path, "rb") as f:
            text = f.read().decode("utf-8-sig")
    except IsADirectoryError as e:
        raise Unread(f"{shown} is a folder: --results takes one exported file.") from e
    except FileNotFoundError as e:
        raise Unread(f"{shown} is not there: --results takes an exported file.") from e
    except UnicodeDecodeError as e:
        raise Unread(f"{shown} is not JSON or JSON Lines: it is not UTF-8 text.") from e
    except (OSError, ValueError) as e:
        why = getattr(e, "strerror", None) or "it cannot be opened"
        raise Unread(f"{shown} cannot be read: {why}.") from e
    found = _File()
    try:
        values = _values(text, shown)
        found.walk(values)
        calls = found.calls()
    except RecursionError as e:
        raise Unread(f"{shown} cannot be read: it is nested too deep.") from e
    if not any(values):
        raise Unread(f"{shown} is empty: it holds no run, span or result to count.")
    if not found.formats:
        raise Unread(
            f"{shown} is in no format --results reads: promptfoo's output JSON, LangSmith runs, "
            "OpenInference spans or OpenTelemetry GenAI spans."
        )
    return {
        "format": next(f for f in FORMATS if f in found.formats),
        "calls": dict(sorted(calls.items())),
        "stripped": len(found.stripped - {trace for trace, *_ in found.ran}),
    }
