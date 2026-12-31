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
from collections.abc import Iterable, Iterator

from evals_plus_plus.look import clean

PROMPTFOO = "promptfoo results"
LANGSMITH = "LangSmith runs"
OPENINFERENCE = "OpenInference spans"
GENAI = "OpenTelemetry GenAI spans"
# In this order: a promptfoo file may hold spans too, and one span may follow both conventions.
FORMATS = (PROMPTFOO, LANGSMITH, OPENINFERENCE, GENAI)

_SPACE = re.compile(r"\s*")
# What an answer's text is split by, as promptfoo's own check splits it: a fence in either of
# Markdown's two marks, an item of a list, and the brackets that stand outside a string.
_FENCE = re.compile(r"[ \t]*(`{3,}|~{3,})(.*)")
_ITEM = re.compile(r"[ \t]*(?:[-+*]|[0-9]+[.)])[ \t]+")
_MARK = re.compile(r'"[^"\\]*(?:\\.[^"\\]*)*("?)|[\[\]{}]')
MAX_OPEN = 65_536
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
# The attributes a span is read for, `#` a place in a list. No other is followed or kept.
_KIND, _DOES = "openinference.span.kind", "gen_ai.operation.name"
_OPENINFERENCE_ASKED = (
    "llm.output_messages.#.message.tool_calls.#.tool_call.function.name",
    "llm.output_messages.#.message.function_call_name",
)
# The same calls again, where a message keeps its parts in order.
_OPENINFERENCE_PART = "llm.output_messages.#.message.contents.#.tool_call.function.name"
_GENAI_TYPE = "gen_ai.output.messages.#.parts.#.type"
_GENAI_NAME = "gen_ai.output.messages.#.parts.#.name"
_TOOLS = ("gen_ai.tool.name", "ai.toolCall.name", "tool.name", "function.name")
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


def _tree(paths: tuple) -> dict:
    """The paths as one tree, a level for each part, with the whole path at its end."""
    tree: dict = {}
    for path in paths:
        *lead, last = path.split(".")
        at = tree
        for part in lead:
            at = at.setdefault(part, {})
        at[last] = path
    return tree


_READ = _tree(
    (_KIND, _DOES, *_TOOLS, *_OPENINFERENCE_ASKED, _OPENINFERENCE_PART, _GENAI_TYPE, _GENAI_NAME)
)
# What promptfoo writes for an answer under PROMPTFOO_STRIP_RESPONSE_OUTPUT.
STRIPPED = "[output stripped]"
# The log record that may hold a model's messages apart from its span. It is named, not read.
EVENT = "gen_ai.client.inference.operation.details"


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


def _dicts(value: object) -> list[dict]:
    """The objects in a list, and none when it is no list."""
    return [held for held in value if isinstance(held, dict)] if isinstance(value, list) else []


def _one(value: object) -> Counter:
    name = _name(value)
    return Counter({name: 1}) if name else Counter()


def _sum(counts: Iterable[Counter]) -> Counter:
    total = Counter()
    for count in counts:
        total.update(count)
    return total


def _asked(value: object) -> Counter:
    """The tool calls a model's answer holds. A message may give the same call in two places, as
    LangChain does, so within one message the larger count of the two stands, not their sum."""
    if isinstance(value, list):
        return _sum(_asked(v) for v in value)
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
    held = [(call, call.get("function")) for call in _dicts(calls)]
    return _sum(_one((c if isinstance(c, dict) else call).get("name")) for call, c in held)


def _raw(value: object) -> Counter:
    """The calls in what a model's API gave back, which some tools keep as a string of JSON."""
    return _asked(_loads(value) if isinstance(value, str) else value)


def _blocks(text: str) -> list[tuple]:
    """The JSON blocks of a text that end their line, each as its start, its end, whether it
    starts its line too, and the blocks inside it. This is promptfoo's own rule for a call in an
    answer's text (`tool-call-f1`, src/assertions/toolCallF1.ts): what a fence holds is an example,
    and no block runs over a fence, over a string its line leaves open or over a wrong bracket."""
    found: list[tuple] = []
    opened: list[tuple] = []
    lists: list[int] = []
    fence, inside, after = "", 0, 0
    for line in text.split("\n"):
        at, after = after, after + len(line) + 1
        line = line.rstrip()
        lead = len(line) - len(line.lstrip())
        indent = len(line[:lead].expandtabs(4))
        if fence and line and indent < inside:
            # The list item that held the fence is over, and its fence with it.
            fence = ""
            opened.clear()
        if fence:
            shut = _FENCE.match(line)
            if shut and indent <= inside + 3 and shut[1].startswith(fence) and not shut[2].strip():
                fence = ""
            continue
        while line and lists and indent < lists[-1]:
            lists.pop()
        item = _ITEM.match(line)
        if item:
            lists.append(len(item[0].expandtabs(4)))
        room = lists[-1] if lists else 0
        starts = _FENCE.match(line, item.end() if item else 0)
        if starts and (item or indent <= room + 3) and not ("`" in starts[1] and "`" in starts[2]):
            fence, inside = starts[1], room
            opened.clear()
            continue
        for mark in _MARK.finditer(line):
            if mark[0][0] == '"':
                if not mark[1]:
                    opened.clear()
            elif mark[0] in "[{":
                opened.append((at + mark.start(), mark.start() == lead))
                if len(opened) > MAX_OPEN:
                    return []
            elif opened and text[opened[-1][0]] + mark[0] in ("[]", "{}"):
                start, first = opened.pop()
                i = len(found)
                while i and found[i - 1][0] > start:
                    i -= 1
                held = found[i:]
                del found[i:]
                if mark.end() == len(line) and (first or held):
                    found.append((start, at + mark.end(), first, held))
            else:
                opened.clear()
    return found


def _block_calls(block: object, listed: bool = False) -> Counter:
    """The calls of one block of a text, in the shapes promptfoo's own check takes for a call
    there. Any other shape is left out: a mention must never count as a call."""
    if isinstance(block, list) and not listed:
        return _sum(_block_calls(held, True) for held in block)
    if not isinstance(block, dict):
        return Counter()
    bedrock = "type" not in block and _name(block.get("toolUseId")) and "input" in block
    if block.get("type") in ("tool_use", "function_call") or bedrock:
        return _one(block.get("name"))
    called, live = block.get("functionCall"), block.get("toolCall")
    if isinstance(called, dict):
        return _one(called.get("name"))
    if listed:
        called = block.get("function")
        given = isinstance(called, dict) and "arguments" in called
        return _one(called.get("name")) if given else Counter()
    if isinstance(block.get("tool_calls"), list):
        return _named(block["tool_calls"])
    return _named(live.get("functionCalls")) if isinstance(live, dict) else Counter()


def _asked_in_text(text: str) -> Counter:
    """The calls in an answer that is text: the whole of it, or JSON that starts and ends on its
    own line, as promptfoo writes a call between the lines of an answer."""
    whole = _loads(text)
    if whole is not None:
        return _block_calls(whole)
    found, blocks, left = Counter(), _blocks(text), 4 * len(text)
    while blocks:
        start, end, first, held = blocks.pop()
        left -= end - start
        if left < 0:
            # Brackets in brackets that never parse: promptfoo gives up here as well.
            return Counter()
        block = _loads(text[start:end])
        if block is None:
            blocks += held
        elif first:
            found.update(_block_calls(block))
    return found


def _answer(value: object) -> Counter:
    """The calls in a promptfoo row's `output`."""
    if isinstance(value, str):
        return _asked_in_text(value)
    if isinstance(value, dict) and value.keys() == {"name", "arguments"}:
        # OpenAI's old function call, which promptfoo keeps with nothing around it.
        return _one(value["name"]) if isinstance(value["arguments"], str) else Counter()
    return _asked(value)


def _any(value: object) -> object:
    """An OTLP AnyValue as a plain value; its keys in either of the two spellings files use. None
    for one that is empty, or whose value is not of the type its key names."""
    if not isinstance(value, dict):
        return value
    for key, held in value.items():
        if held is None:
            continue
        kind = key.replace("_", "").lower()
        if kind not in ("arrayvalue", "kvlistvalue"):
            return held if isinstance(held, (str, int, float)) else None
        inner = held.get("values", []) if isinstance(held, dict) else None
        if not isinstance(inner, list):
            return None
        return [_any(v) for v in inner] if kind == "arrayvalue" else _pairs(inner)
    return None


def _pairs(entries: object) -> dict:
    """OTLP's list of keys and values as an object, without the ones that hold no value."""
    held = [(e["key"], _any(e.get("value"))) for e in _dicts(entries) if "key" in e]
    return {key: value for key, value in held if isinstance(key, str) and value is not None}


def _follow(at: object, value: object, place: tuple, said: dict) -> None:
    """Keep the text at the end of each path in `at`, by its place in the lists on the way. A file
    may nest a path any way: `llm.output_messages.0.message...` is a list of objects in one export
    and one long key in another. A key on no path ends there, however much it holds."""
    if isinstance(at, str):
        if isinstance(value, str):
            said.setdefault(at, {})[place] = value
        return
    if isinstance(value, str) and "#" in at and not place:
        # The messages, which some tools keep as a string of JSON.
        value = _loads(value)
    if isinstance(value, list) and "#" in at:
        for i, held in enumerate(value):
            _follow(at["#"], held, (*place, str(i)), said)
    elif isinstance(value, dict):
        for key, held in value.items():
            here, to = place, at
            # One more part than the longest path has is on none.
            for part in key.split(".", 9):
                if isinstance(to, dict) and part != "#" and part in to:
                    to = to[part]
                elif isinstance(to, dict) and "#" in to and part.isdigit():
                    here, to = (*here, part), to["#"]
                else:
                    break
            else:
                _follow(to, held, here, said)


def _attributes(span: dict) -> dict | None:
    """A span's attributes: OTLP's list of pairs, an object, or a data frame's `attributes.`
    columns. None when it has none of the three."""
    held = span.get("attributes")
    if isinstance(held, list):
        return _pairs(held)
    if isinstance(held, dict):
        return held
    lead = "attributes."
    held = {k[len(lead) :]: v for k, v in span.items() if k.startswith(lead)}
    return held if held or "span_kind" in span or "attributes" in span else None


def _is_event(record: dict) -> bool:
    """A log record or a span's event that is EVENT, by each name the exports give one."""
    names = [
        record.get(key) for key in ("eventName", "event_name", "name", "attributes.event.name")
    ]
    said = record.get("attributes")
    if isinstance(said, list):
        names += [_any(e.get("value")) for e in _dicts(said) if e.get("key") == "event.name"]
    return EVENT in names or (isinstance(said, dict) and said.get("event.name") == EVENT)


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
        self.events = 0

    def ask(self, trace: object, calls: Counter) -> None:
        self.asked.setdefault(trace, Counter()).update(calls)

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
        for trace, own, parent, tool in self.ran:
            # An MCP call is a span on each side of the wire, one right under the other. A span
            # that names itself as its parent has none.
            if parent == own or tool_of.get((trace, parent)) != tool:
                ran.setdefault(trace, Counter())[tool] += 1
        traces = {**self.asked, **ran}
        none = Counter()
        return _sum(ran.get(t, none) | self.asked.get(t, none) for t in traces)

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
            for row in _dicts(rows):
                self.row(row)
            self.walk(value.get("traces"))
        elif "testIdx" in value and "promptIdx" in value:
            self.row(value)
        elif isinstance(value.get("run_type"), str):
            self.run(value, trace)
        elif "resourceSpans" in value or "resource_spans" in value:
            for span in self.otlp(value, "Spans", "spans", "spans"):
                self.span(span, None)
        elif "resourceLogs" in value or "resource_logs" in value:
            for record in self.otlp(value, "Logs", "logRecords", "log_records"):
                self.events += _is_event(record)
        elif _is_event(value):
            self.events += 1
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
        calls = _answer(response.get("output")) | _raw(response.get("raw"))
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
                self.ask(trace, _raw(run.get("outputs")))
        self.walk(run.get("child_runs"), trace)

    def otlp(self, file: dict, signal: str, *records: str) -> Iterator[dict]:
        """The spans or log records of an OTLP file, in either of its two spellings."""
        snake = "_" + signal.lower()
        for resource in _dicts(file.get("resource" + signal, file.get("resource" + snake))):
            for scope in _dicts(resource.get("scope" + signal, resource.get("scope" + snake))):
                yield from _dicts(scope.get(records[0], scope.get(records[1])))

    def span(self, span: dict, trace: object) -> None:
        held, said = _attributes(span) or {}, {}
        _follow(_READ, held, (), said)
        one = {path: at[()] for path, at in said.items() if () in at}
        kind = one.get(_KIND) or span.get("span_kind") or span.get("kind")
        kind = kind.upper() if isinstance(kind, str) else None
        kind = kind if kind in _OPENINFERENCE_KINDS else None
        does = one.get(_DOES)
        listed = [name for path in _OPENINFERENCE_ASKED for name in said.get(path, {}).values()]
        parts = said.get(_OPENINFERENCE_PART, {}).values()
        if kind or listed or parts:
            self.formats.add(OPENINFERENCE)
        elif (
            isinstance(held.get("gen_ai"), dict)
            or "ai.toolCall.name" in one
            or any(key.startswith(("gen_ai.", "ai.toolCall.")) for key in held)
        ):
            self.formats.add(GENAI)
        own = _first(span, "spanId", "span_id", "context.span_id")
        trace = _first(span, "traceId", "trace_id", "context.trace_id") or trace
        if self.again(trace, own):
            return
        self.events += sum(_is_event(event) for event in _dicts(span.get("events")))
        title = span.get("name") if isinstance(span.get("name"), str) else ""
        tool = None
        if does == "execute_tool" or kind == "TOOL":
            tool = one.get("gen_ai.tool.name") or one.get("tool.name")
            # A tool's span with no name attribute is named by its title, when that is one word.
            bare = title[len("execute_tool ") :] if title.startswith("execute_tool ") else title
            tool = tool or (bare if _WORD.fullmatch(bare) else None)
        elif does is None and kind is None:
            # The looser names promptfoo reads in its own traces mean anything elsewhere.
            keys = _TOOLS if PROMPTFOO in self.formats else _TOOLS[:2]
            tool = next((one[k] for k in keys if one.get(k)), None)
        if _name(tool):
            parent = _first(span, "parentSpanId", "parent_span_id", "parent_id", "parentId")
            self.ran.append((trace, own, parent, _name(tool)))
        names = said.get(_GENAI_NAME, {})
        genai = [names.get(p) for p, v in said.get(_GENAI_TYPE, {}).items() if v in _CALL_TYPES]
        # One span may give the same calls in all three places.
        calls = Counter()
        for given in (listed, parts, genai):
            calls |= _sum(_one(name) for name in given)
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
    """The file's `format`, its tool `calls`, a count for each name, how many answers were
    `stripped` from it, whose calls nobody can count, and how many `events` it holds that may
    hold calls and are not read. Raises Unread, one line, for a file that cannot be read or holds
    none of the formats."""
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
    if not found.formats and found.events:
        raise Unread(f"{shown} holds no tool call --results can read: {EVENT} events are not read.")
    if not found.formats:
        raise Unread(
            f"{shown} is in no format --results reads: promptfoo's output JSON, LangSmith runs, "
            "OpenInference spans or OpenTelemetry GenAI spans."
        )
    return {
        "format": next(f for f in FORMATS if f in found.formats),
        "calls": dict(sorted(calls.items())),
        "stripped": len(found.stripped - {trace for trace, *_ in found.ran}),
        "events": found.events,
    }
