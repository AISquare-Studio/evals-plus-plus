"""Exported result files, made up from each format's public docs. PLANTED words stand where an
input, an argument or an answer sits: none may come back out.

promptfoo: https://www.promptfoo.dev/docs/configuration/outputs/ and .../reference/ (traces)
LangSmith: https://docs.langchain.com/langsmith/run-data-format and .../log-llm-trace
OpenInference: https://github.com/Arize-ai/openinference/tree/main/spec
Phoenix: https://github.com/Arize-ai/phoenix/blob/main/schemas/openapi.json (Span, OtlpSpan)
GenAI: https://github.com/open-telemetry/semantic-conventions-genai/tree/main/docs/gen-ai
OTLP JSON: https://opentelemetry.io/docs/specs/otlp/#json-protobuf-encoding
"""

from __future__ import annotations

import json

ASKED, ARGS, SAID = "PLANTED-question", "PLANTED-argument", "PLANTED-answer"
PLANTED = (ASKED, ARGS, SAID)
ARGUMENTS = json.dumps({"order": ARGS})


# ----- promptfoo -------------------------------------------------------------------------------


def chat_call(name: str) -> dict:
    """OpenAI Chat Completions."""
    return {"id": "c1", "type": "function", "function": {"name": name, "arguments": ARGUMENTS}}


def tool_use(name: str) -> dict:
    """An Anthropic content block."""
    return {"type": "tool_use", "id": "t1", "name": name, "input": {"order": ARGS}}


def row(output: object, i: int = 0, **more) -> dict:
    response = {"output": output, **more.pop("response", {})}
    return {
        "testIdx": i,
        "promptIdx": 0,
        "success": True,
        "score": 1,
        "vars": {"question": ASKED},
        "prompt": {"raw": ASKED, "label": "p"},
        "response": response,
        **more,
    }


def promptfoo(rows: list, **more) -> dict:
    results = {"version": 3, "timestamp": "2026-12-01T10:00:00Z", "results": rows, "stats": {}}
    return {"evalId": "eval-abc", "results": results, "config": {}, "shareableUrl": None, **more}


PROMPTFOO = promptfoo(
    [
        row([chat_call("refund")], 0),
        # A provider joins an answer's text and its calls, each call as JSON on its own line.
        row(f"{SAID}\n\n{json.dumps(tool_use('refund'))}", 1),
        row(SAID, 2),
        row(SAID, 3, response={"metadata": {"toolCalls": [{"id": "x", "name": "search_docs"}]}}),
        {"testIdx": 4, "promptIdx": 0, "success": False, "error": SAID},
    ]
)


# ----- LangSmith -------------------------------------------------------------------------------


def run(rid: str, kind: str, name: str, parent: str | None = None, outputs=None, **more) -> dict:
    return {
        "id": rid,
        "name": name,
        "run_type": kind,
        "trace_id": "r1",
        "parent_run_id": parent,
        "inputs": {"messages": [{"role": "user", "content": ASKED}]},
        "outputs": outputs or {"output": SAID},
        **more,
    }


LANGSMITH_CALL = {"type": "tool_call", "name": "refund", "args": {"order": ARGS}, "id": "call_1"}
LANGSMITH = [
    run("r1", "chain", "agent"),
    # The model asks for the call, and the tool runs it: one call.
    run(
        "r2",
        "llm",
        "ChatModel",
        "r1",
        {"messages": [{"role": "assistant", "content": [LANGSMITH_CALL]}]},
    ),
    run("r3", "tool", "refund", "r1"),
    run("r4", "tool", "search_docs", "r1"),
]


# ----- spans -----------------------------------------------------------------------------------


def span(sid: str, name: str, attributes: dict, parent: str | None = None, **more) -> dict:
    """A span as Phoenix's REST answer and command line give it: attributes one flat object."""
    return {
        "name": name,
        "context": {"trace_id": "t1", "span_id": sid},
        "parent_id": parent,
        "start_time": "2026-12-01T10:00:00Z",
        "end_time": "2026-12-01T10:00:01Z",
        "status_code": "OK",
        "attributes": attributes,
        **more,
    }


ASKS_REFUND = "llm.output_messages.0.message.tool_calls.0.tool_call.function."
OPENINFERENCE = [
    span("s1", "agent", {"openinference.span.kind": "AGENT", "input.value": ASKED}),
    span(
        "s2",
        "ChatCompletion",
        {
            "openinference.span.kind": "LLM",
            "llm.input_messages.0.message.content": ASKED,
            # An earlier turn's call, given back to the model: not a new one.
            "llm.input_messages.1.message.tool_calls.0.tool_call.function.name": "create_ticket",
            "llm.tools.0.tool.name": "create_ticket",
            ASKS_REFUND + "name": "refund",
            ASKS_REFUND + "arguments": ARGUMENTS,
        },
        "s1",
    ),
    span(
        "s3",
        "refund",
        {"openinference.span.kind": "TOOL", "tool.name": "refund", "output.value": SAID},
        "s1",
    ),
    span(
        "s4",
        "search_docs",
        {"openinference.span.kind": "TOOL", "tool.name": "search_docs", "input.value": ARGS},
        "s1",
    ),
]


def _otlp_value(value: object, snake: bool) -> dict:
    keys = ("string_value", "array_value", "kvlist_value") if snake else None
    text, array, pairs = keys or ("stringValue", "arrayValue", "kvlistValue")
    if isinstance(value, list):
        return {array: {"values": [_otlp_value(v, snake) for v in value]}}
    if isinstance(value, dict):
        return {pairs: {"values": otlp_attributes(value, snake)}}
    return {text: value}


def otlp_attributes(attributes: dict, snake: bool = False) -> list:
    return [{"key": k, "value": _otlp_value(v, snake)} for k, v in attributes.items()]


def otlp(spans: list) -> dict:
    """The same spans as OTLP JSON, as a collector's file exporter writes them."""
    out = []
    for s in spans:
        made = {
            "traceId": s["context"]["trace_id"],
            "spanId": s["context"]["span_id"],
            "name": s["name"],
            "kind": 1,
            "attributes": otlp_attributes(s["attributes"]),
        }
        if s["parent_id"]:
            made["parentSpanId"] = s["parent_id"]
        out.append(made)
    scope = {"scope": {"name": "made-up"}, "spans": out}
    return {"resourceSpans": [{"resource": {"attributes": []}, "scopeSpans": [scope]}]}


GENAI_ASKS = [
    {
        "role": "assistant",
        "parts": [
            {"type": "text", "content": SAID},
            {"type": "tool_call", "id": "c1", "name": "refund", "arguments": {"order": ARGS}},
        ],
    }
]


def executes(tool: str) -> dict:
    return {"gen_ai.operation.name": "execute_tool", "gen_ai.tool.name": tool}


GENAI = [
    span("s1", "invoke_agent shop", {"gen_ai.operation.name": "invoke_agent"}),
    span(
        "s2",
        "chat a-model",
        {
            "gen_ai.operation.name": "chat",
            "gen_ai.input.messages": [{"role": "user", "parts": [{"type": "text"}]}],
            "gen_ai.output.messages": GENAI_ASKS,
        },
        "s1",
    ),
    span("s3", "execute_tool refund", executes("refund"), "s1"),
    span("s4", "execute_tool search_docs", executes("search_docs"), "s1"),
    # The tool sits behind MCP: its client and server spans are the same call again.
    span("s5", "tools/call search_docs", executes("search_docs"), "s4"),
    span("s6", "tools/call search_docs", executes("search_docs"), "s5"),
]


# The log record that may hold a model's messages apart from its span:
# https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/gen-ai/registry/events/
EVENT = "gen_ai.client.inference.operation.details"


def event_logs(n: int, snake: bool = False) -> dict:
    """OTLP JSON logs, as a collector's file exporter writes them, with `n` such events."""
    names = ("resource_logs", "scope_logs", "log_records", "event_name") if snake else None
    logs, scopes, records, name = names or ("resourceLogs", "scopeLogs", "logRecords", "eventName")
    said = otlp_attributes({"gen_ai.output.messages": GENAI_ASKS}, snake)
    held = [{name: EVENT, "attributes": said} for _ in range(n)]
    return {logs: [{scopes: [{records: [*held, {name: "another.event", "attributes": []}]}]}]}


def lines(values: list) -> str:
    return "".join(json.dumps(v) + "\n" for v in values)
