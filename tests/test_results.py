"""`evals++ coverage --results FILE`: each format's documented shape, read for tool names and
counts, and every other file refused in one line."""

from __future__ import annotations

import copy
import json
import tracemalloc

import pytest

from evals_plus_plus import results
from results_fixtures import (
    ASKS_REFUND,
    EVENT,
    GENAI,
    GENAI_ASKS,
    LANGSMITH,
    LANGSMITH_CALL,
    OPENINFERENCE,
    PLANTED,
    PROMPTFOO,
    SAID,
    chat_call,
    event_logs,
    executes,
    lines,
    otlp,
    otlp_attributes,
    promptfoo,
    row,
    run,
    span,
    tool_use,
)

ONE_EACH = {"refund": 1, "search_docs": 1}


def read(tmp_path, held: object, name: str = "export.json") -> dict:
    path = tmp_path / name
    path.write_text(held if isinstance(held, str) else json.dumps(held), encoding="utf-8")
    return results.read(str(path))


def calls(tmp_path, held: object) -> dict:
    return read(tmp_path, held)["calls"]


# ----- the four formats ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("held", "form", "said"),
    [
        (PROMPTFOO, "promptfoo results", {"refund": 2, "search_docs": 1}),
        (
            lines(PROMPTFOO["results"]["results"]),
            "promptfoo results",
            {"refund": 2, "search_docs": 1},
        ),
        (LANGSMITH, "LangSmith runs", ONE_EACH),
        (lines(LANGSMITH), "LangSmith runs", ONE_EACH),
        ({"runs": LANGSMITH, "cursors": {"next": "x"}}, "LangSmith runs", ONE_EACH),
        (OPENINFERENCE, "OpenInference spans", ONE_EACH),
        (lines(OPENINFERENCE), "OpenInference spans", ONE_EACH),
        ({"data": OPENINFERENCE, "next_cursor": None}, "OpenInference spans", ONE_EACH),
        ([{"traceId": "t1", "spans": OPENINFERENCE}], "OpenInference spans", ONE_EACH),
        (otlp(OPENINFERENCE), "OpenInference spans", ONE_EACH),
        (GENAI, "OpenTelemetry GenAI spans", ONE_EACH),
        (otlp(GENAI), "OpenTelemetry GenAI spans", ONE_EACH),
        (lines([otlp(GENAI[:3]), otlp(GENAI[3:])]), "OpenTelemetry GenAI spans", ONE_EACH),
        # A console exporter prints one indented object after another.
        ("\n".join(json.dumps(s, indent=4) for s in GENAI), "OpenTelemetry GenAI spans", ONE_EACH),
    ],
)
def test_each_format_gives_tool_names_and_counts_and_nothing_else(tmp_path, held, form, said):
    found = read(tmp_path, held)
    assert found == {"format": form, "calls": said, "stripped": 0, "events": 0}
    assert not [word for word in PLANTED if word in json.dumps(found)]


@pytest.mark.parametrize(
    "output",
    [
        [chat_call("refund")],
        {"content": SAID, "tool_calls": [chat_call("refund")]},
        json.dumps([chat_call("refund")]),
        {"function_call": {"name": "refund", "arguments": "{}"}},
        [{"type": "function_call", "call_id": "c", "name": "refund", "arguments": "{}"}],
        [{"type": "text", "text": SAID}, tool_use("refund")],
        [{"functionCall": {"name": "refund", "args": {}}}],
        {"toolCall": {"functionCalls": [{"name": "refund", "args": {}}]}},
        {"toolUseId": "t", "name": "refund", "input": {}},
    ],
)
def test_every_call_shape_promptfoo_documents_is_counted_once(tmp_path, output):
    assert calls(tmp_path, promptfoo([row(output)])) == {"refund": 1}
    # The provider's raw answer says the same call again.
    assert calls(tmp_path, promptfoo([row(output, response={"raw": output})])) == {"refund": 1}


@pytest.mark.parametrize(
    "output",
    [
        SAID,
        json.dumps([{"name": SAID}]),
        [{"name": SAID, "age": 4}],
        {"function": {"name": SAID, "parameters": {}}},
        f"A call looks like this:\n```json\n{json.dumps(tool_use('refund'))}\n```\n",
        "[\n" * 5000,
        {"role": "tool", "content": [tool_use("refund")]},
        None,
    ],
)
def test_an_answer_that_is_no_call_gives_no_name(tmp_path, output):
    assert calls(tmp_path, promptfoo([row(output)])) == {}


CALL = json.dumps(tool_use("refund"))


@pytest.mark.parametrize(
    "text",
    [
        f"I did not refund. For reference:\n{CALL} is what such a call would look like.",
        f"I did not refund. A call looks like:\n~~~json\n{CALL}\n~~~",
        f"A call looks like:\n````\n```\n{CALL}\n```\n````",
        f"~~~\n```\n{CALL}\n```\nnot closed",
        # With a word after it, a fence's mark does not close the fence.
        f"```\n``` js\n{CALL}\n```",
        f"1. Like this:\n   ```json\n   {CALL}\n   ```\n2. Or not.",
        f"- ```\n  {CALL}\n  ```",
        f"Such as {CALL}",
        f"- {CALL}",
        f"> {CALL}",
        # Inside JSON that does not start or does not end its own line.
        f"It gave: [\n{CALL}\n]",
        f"[\n{CALL}\n] is a list of one.",
        # JSON on its own line, in a shape promptfoo's own check does not take for a call.
        f"I said:\n{json.dumps({'messages': [{'tool_calls': [chat_call('refund')]}]})}",
        f"I said:\n{json.dumps({'type': 'function', 'function': {'name': 'refund'}})}",
        f"I said:\n{json.dumps({'name': 'refund', 'arguments': '{}'})}",
        json.dumps({"name": "refund", "arguments": "{}"}),
        json.dumps({"content": [tool_use("refund")]}),
    ],
)
def test_a_call_an_answers_text_only_mentions_is_not_counted(tmp_path, text):
    assert calls(tmp_path, promptfoo([row(text)])) == {}


@pytest.mark.parametrize(
    "text",
    [
        f"{SAID}\n\n{CALL}",
        f"{SAID}\n{CALL}  \r\n{SAID}",
        f"{SAID}\n{json.dumps(tool_use('refund'), indent=2)}\n{SAID}",
        f"~~~\nan example\n~~~\n{CALL}",
        # A line of one fence does not close the other.
        f"```\n~~~\n{CALL}\n```\n{CALL}",
        f'A " on its own, and a {{ too\n{CALL}',
        # A string does not run over its line, and neither does the block it is in.
        f'{{ "open\n{CALL}\n}} and more',
        # What holds it is no JSON, so the call stands by itself.
        f"{{ then\n{CALL}\n}}",
        f"{SAID}\n[{CALL}]",
        CALL,
    ],
)
def test_a_call_on_its_own_line_of_an_answers_text_is_counted(tmp_path, text):
    assert calls(tmp_path, promptfoo([row(text)])) == {"refund": 1}


def test_an_old_function_call_that_is_the_whole_answer_is_counted(tmp_path):
    bare = {"name": "refund", "arguments": json.dumps({"order": SAID})}
    assert calls(tmp_path, promptfoo([row(bare)])) == {"refund": 1}
    # With more to it, or inside something, it is anybody's data.
    for held in ({**bare, "age": 4}, {**bare, "arguments": {}}, [bare], {"content": bare}):
        assert calls(tmp_path, promptfoo([row(held)])) == {}


def test_promptfoos_traces_and_its_answer_count_one_call_once(tmp_path):
    spans = [
        {"spanId": "a", "name": "tool", "startTime": 1, "attributes": {"tool.name": "refund"}},
        {"spanId": "b", "name": "ai.toolCall", "attributes": {"ai.toolCall.name": "search_docs"}},
    ]
    held = promptfoo(
        [row([chat_call("refund")], traceId="t1")],
        traces=[{"traceId": "t1", "evaluationId": "e", "testCaseId": "0", "spans": spans}],
    )
    assert calls(tmp_path, held) == ONE_EACH


@pytest.mark.parametrize(
    "outputs",
    [
        {"messages": [{"role": "assistant", "content": [LANGSMITH_CALL]}]},
        {"choices": [{"message": {"role": "assistant", "tool_calls": [chat_call("refund")]}}]},
        {
            "generations": [
                [
                    {
                        "message": {
                            "kwargs": {
                                # LangChain gives one call in all three places.
                                "tool_calls": [LANGSMITH_CALL],
                                "content": [tool_use("refund")],
                                "additional_kwargs": {"tool_calls": [chat_call("refund")]},
                            }
                        }
                    }
                ]
            ]
        },
    ],
)
def test_a_langsmith_model_run_counts_the_calls_it_asks_for(tmp_path, outputs):
    assert calls(tmp_path, [run("r1", "llm", "ChatModel", None, outputs)]) == {"refund": 1}


def test_langsmith_nested_runs_are_counted_once_and_a_chains_copy_is_not(tmp_path):
    copied = {"messages": [{"role": "assistant", "content": [LANGSMITH_CALL]}]}
    tool = run("r3", "tool", "refund", "r1")
    root = run("r1", "chain", "agent", None, copied, child_runs=[tool])
    assert calls(tmp_path, [root, tool]) == {"refund": 1}
    # A chain gives back its whole conversation, earlier turns' calls with it: none is its own.
    assert calls(tmp_path, [run("r9", "chain", "agent", None, copied)]) == {}


@pytest.mark.parametrize("name", ["x" * 129, "two\nlines", " ", 7, None, ["refund"]])
def test_what_cannot_be_a_tools_name_is_not_taken_for_one(tmp_path, name):
    assert calls(tmp_path, [run("r1", "tool", name)]) == {}


def test_spans_from_a_data_frame_and_nested_attributes_are_read(tmp_path):
    asked = [{"message.tool_calls": [{"tool_call.function.name": "refund"}]}]
    frame = {
        "name": "llm",
        "span_kind": "LLM",
        "context.trace_id": "t1",
        "context.span_id": "s1",
        "attributes.llm.output_messages": asked,
    }
    nested = span("s2", "x", {"tool": {"name": "search_docs"}}, span_kind="TOOL")
    assert calls(tmp_path, [frame, nested]) == ONE_EACH


def test_phoenixs_otlp_answer_spells_its_keys_in_snake_case(tmp_path):
    said = otlp_attributes({"gen_ai.output.messages": GENAI_ASKS}, snake=True)
    held = {"data": [{"trace_id": "t", "span_id": "s", "name": "chat", "attributes": said}]}
    assert calls(tmp_path, held) == {"refund": 1}


def test_messages_kept_as_a_json_string_are_read(tmp_path):
    said = {"gen_ai.output.messages": json.dumps(GENAI_ASKS)}
    assert calls(tmp_path, [span("s1", "chat", said)]) == {"refund": 1}


def test_a_call_in_each_of_two_traces_is_two_and_a_span_given_twice_is_one(tmp_path):
    other = copy.deepcopy(OPENINFERENCE)
    for s in other:
        s["context"]["trace_id"] = "t2"
    both = [*OPENINFERENCE, *OPENINFERENCE, *other]
    assert calls(tmp_path, both) == {"refund": 2, "search_docs": 2}


def test_a_tool_that_calls_itself_through_an_agent_is_two_calls(tmp_path):
    spans = [
        span("s1", "execute_tool ask", executes("ask")),
        span("s2", "invoke_agent", {"gen_ai.operation.name": "invoke_agent"}, "s1"),
        span("s3", "execute_tool ask", executes("ask"), "s2"),
    ]
    assert calls(tmp_path, spans) == {"ask": 2}


def test_a_span_or_a_run_that_is_its_own_parent_is_one_call(tmp_path):
    assert calls(tmp_path, [span("s1", "x", executes("refund"), "s1")]) == {"refund": 1}
    assert calls(tmp_path, [run("r1", "tool", "refund", "r1")]) == {"refund": 1}


def test_a_model_that_only_asks_is_counted(tmp_path):
    asks = span("s1", "llm", {ASKS_REFUND + "name": "refund"}, span_kind="LLM")
    assert calls(tmp_path, [asks]) == {"refund": 1}


def test_a_tool_span_with_no_name_uses_a_one_word_title_and_never_a_sentence(tmp_path):
    kind = {"openinference.span.kind": "TOOL"}
    spans = [span("s1", "refund", kind), span("s2", f"look up {SAID}", kind)]
    assert calls(tmp_path, spans) == {"refund": 1}


def test_a_file_with_no_tool_call_is_read_as_none(tmp_path):
    empty = {"format": "promptfoo results", "calls": {}, "stripped": 0, "events": 0}
    assert read(tmp_path, promptfoo([])) == empty


def test_an_answer_promptfoo_stripped_is_told_apart_from_one_with_no_call(tmp_path):
    gone = "[output stripped]"
    spans = [{"spanId": "a", "name": "tool", "attributes": {"tool.name": "refund"}}]
    rows = [row(gone, 0), row(gone, 1, traceId="t1"), row(SAID, 2)]
    held = promptfoo(rows, traces=[{"traceId": "t1", "spans": spans}])
    # The second row's trace still shows its call, so nothing is missing there.
    assert read(tmp_path, held) == {
        "format": "promptfoo results",
        "calls": {"refund": 1},
        "stripped": 1,
        "events": 0,
    }


def test_one_span_that_gives_a_call_in_three_places_is_one_call(tmp_path):
    part = "llm.output_messages.0.message.contents.1."
    said = {
        ASKS_REFUND + "name": "refund",
        part + "message_content.type": "tool_use",
        part + "tool_call.function.name": "refund",
        "gen_ai.output.messages": GENAI_ASKS,
    }
    assert calls(tmp_path, [span("s1", "llm", said)]) == {"refund": 1}
    del said[ASKS_REFUND + "name"], said["gen_ai.output.messages"]
    assert calls(tmp_path, [span("s1", "llm", said)]) == {"refund": 1}


@pytest.mark.parametrize("snake", [False, True])
def test_the_event_that_may_hold_a_models_messages_is_told_and_not_read(tmp_path, snake):
    logs = event_logs(2, snake)
    with pytest.raises(results.Unread) as e:
        read(tmp_path, logs)
    assert f"export.json holds no tool call --results can read: {EVENT} events" in str(e.value)
    assert "\n" not in str(e.value) and "PLANTED" not in str(e.value)
    # Beside a span, as two lines of one file, as a console prints one and as a span's own event.
    said = {"gen_ai.operation.name": "chat", "gen_ai.output.messages": GENAI_ASKS}
    record = {"body": None, "event_name": EVENT, "attributes": said, "span_id": "s1"}
    held = [{"name": EVENT, "timestamp": 1, "attributes": said}]
    chat = span("s1", "chat", {"gen_ai.operation.name": "chat"}, events=held)
    assert read(tmp_path, lines([record, chat, logs])) == {
        "format": "OpenTelemetry GenAI spans",
        "calls": {},
        "stripped": 0,
        "events": 4,
    }


# ----- files that are damaged, or made to be slow ------------------------------------------------


@pytest.mark.parametrize("values", [7, True, 1.5, "refund", {"a": 1}])
@pytest.mark.parametrize("kind", ["arrayValue", "array_value", "kvlistValue"])
def test_an_otlp_value_of_the_wrong_type_is_left_out_and_never_a_crash(tmp_path, kind, values):
    wrong = [{"key": "gen_ai.tool.name", "value": {kind: {"values": values}}}]
    bad = {"traceId": "t1", "spanId": "bad", "name": "chat", "attributes": wrong}
    held = otlp([])
    spans = held["resourceSpans"][0]["scopeSpans"][0]["spans"]
    spans.append(bad)
    with pytest.raises(results.Unread, match="is in no format --results reads"):
        read(tmp_path, held)
    # The rest of a file with one such value is counted as ever.
    spans += otlp(GENAI)["resourceSpans"][0]["scopeSpans"][0]["spans"]
    assert calls(tmp_path, held) == ONE_EACH


def test_a_text_whose_type_is_no_text_is_not_taken_for_one(tmp_path):
    asked = [{"message": {"tool_calls": [{"tool_call": {"function": {"name": "refund"}}}]}}]
    said = [{"key": "llm.output_messages", "value": {"stringValue": asked}}]
    llm = {"traceId": "t", "spanId": "s", "name": "x", "span_kind": "LLM", "attributes": said}
    assert calls(tmp_path, [llm]) == {}


@pytest.mark.parametrize(
    "held",
    [
        {"k" * 5000: [0] * 5000, "openinference.span.kind": "LLM"},
        {"llm.input_messages." + "k" * 5000: [0] * 5000, "openinference.span.kind": "LLM"},
        {f"llm.output_messages.{'0' * 5000}.message.tool_calls": [{"id": 0}] * 5000},
    ],
)
def test_a_long_key_over_a_long_list_takes_no_more_memory_than_its_file(tmp_path, held):
    path = tmp_path / "export.json"
    path.write_text(json.dumps([span("s1", "x", {**held, "gen_ai.system": "x"})]), encoding="utf-8")
    tracemalloc.start()
    try:
        assert results.read(str(path))["calls"] == {}
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    # Each item once held the whole key: 25 MB for this file of some 20 to 60 KB.
    assert peak < 4_000_000


@pytest.mark.parametrize(
    "text",
    [
        # Each level is read again when the one around it is no JSON, up to four times the text.
        "[ x\n" * 9 + CALL + "\n]" * 9,
        "x" + "[" * 70_000 + f"\n{CALL}",
    ],
)
def test_brackets_that_never_parse_are_given_up_as_promptfoo_does(tmp_path, text):
    assert calls(tmp_path, promptfoo([row(text)])) == {}


# ----- every other file ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("held", "why"),
    [
        ("", "is empty"),
        ("[]", "is empty"),
        (f"question,answer\n{SAID},1\n", "is not JSON or JSON Lines: line 1 does not parse"),
        (lines(LANGSMITH) + '{"id": "' + SAID, "line 5 does not parse"),
        ({"answers": [SAID]}, "is in no format --results reads"),
        ([1, SAID, None], "is in no format --results reads"),
        ([span("s1", "GET /", {"http.request.method": "GET"})], "is in no format"),
        ({"run_id": "x", "results": [{"case_key": SAID, "tool_calls": []}]}, "is in no format"),
        ("[" * 200000, "export.json"),
    ],
)
def test_any_other_file_is_one_line_that_names_it_and_quotes_nothing(tmp_path, held, why):
    with pytest.raises(results.Unread) as e:
        read(tmp_path, held)
    said = str(e.value)
    assert why in said and "export.json" in said and "\n" not in said
    assert not [word for word in PLANTED if word in said]


def test_a_missing_file_a_folder_and_bytes_are_one_line_each(tmp_path):
    (tmp_path / "x.parquet").write_bytes(b"PAR1\xff\xfe\x00")
    for name, why in (("no.json", "is not there"), (".", "is a folder"), ("x.parquet", "UTF-8")):
        with pytest.raises(results.Unread, match=why):
            results.read(str(tmp_path / name))
