"""Evals++'s checks as JavaScript for promptfoo: each gives the engine's own verdict, on values and
answers promptfoo would open, load, fill in, or read by JavaScript's rules in place of Python's."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from evals_plus_plus import jscheck, theirs
from evals_plus_plus.engine import REFUSALS, check

NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="needs Node, which promptfoo runs on")
CATALOGUE = Path(__file__).resolve().parent.parent / "plugins" / "claude-code" / "catalogue"
# Each is opened, loaded, filled in or cut short by promptfoo, or is code to JavaScript.
ODD = [
    "file:///etc/shells",
    "file://config/secret.txt",
    "package: my parcel",
    "Hello {{name}}",
    "{{",
    "{{customer_name}}",
    "{% if x %}",
    "{# note #}",
    "#}",
    "{{{",
    "\\{{x",
    "a;b",
    "return 1; x",
    "`${x}`",
    "'\"\\",
    "line\nbreak",
    "\u2028",
    "日本 İ ß Σς 😀",
]

# As promptfoo runs a javascript assertion of more than one line: the body of a function.
RUN = """\
const rows = JSON.parse(require('fs').readFileSync(0, 'utf8'));
console.log(JSON.stringify(rows.map(([code, output, calls]) => {
  const context = { providerResponse: { metadata: { tool_calls: calls } } };
  try {
    return new Function('output', 'context', code)(output, context);
  } catch (e) {
    return String(e);
  }
})));
"""


def in_node(rows: list) -> list:
    done = subprocess.run(
        [str(NODE), "-e", RUN], input=json.dumps(rows), capture_output=True, text=True, timeout=60
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def agrees(cases: list[tuple[dict, str, list]]) -> None:
    """Each (check, answer, tool calls) gives the same verdict in Node as in the engine."""
    rows, want = [], []
    for c, out, calls in cases:
        made = theirs.promptfoo_assert(c, calls_agent=True)
        if made["type"] != "javascript":  # promptfoo's own check: only on a value it reads as it is
            assert not jscheck.resolved(str(made["value"])), c
            continue
        # What promptfoo does before it runs the code finds nothing to do.
        assert not jscheck.resolved(made["value"]) and "\n" in made["value"], c
        rows.append([made["value"], out, calls])
        report = [dict(k, mocked=False) for k in calls]
        full = dict({"value": None}, **c)
        want.append(check(full, out, [k["name"] for k in calls], 5, report)[0])
    assert rows
    got = in_node(rows)
    assert len(got) == len(want)
    assert not [(rows[i], w, got[i]) for i, w in enumerate(want) if got[i] is not w]


@needs_node
@pytest.mark.parametrize("text", ODD)
def test_a_value_promptfoo_would_do_more_with_is_read_as_it_is(text):
    filled = re.sub(r"\{\{.*?\}\}", "", text)
    calls = [{"name": "send", "args": {"t": text, text: [text]}}]
    others = [{"name": "send", "args": {"t": filled + "_"}}]
    cases: list = []
    for out in (f"x {text.swapcase()} y", "nothing here", f"{filled} z"):
        cases += [({"type": k, "value": text}, out, []) for k in ("contains", "not_contains")]
        cases.append(({"type": "regex", "value": re.escape(text)}, out, []))
    for out in (json.dumps({text: 1}), '{"zz": 1}'):
        cases.append(({"type": "json_keys", "value": [text]}, out, []))
    for asked in ({"t": text}, {text: [text]}):
        c = {"type": "tool_called_with", "value": {"name": "send", "args": asked}}
        cases += [(c, "ok", calls), (c, "ok", others)]
    for kind in ("tool_called", "tool_not_called"):
        named = [{"name": text, "args": {}}]
        cases += [
            ({"type": kind, "value": text}, "ok", named),
            ({"type": kind, "value": text}, "ok", []),
        ]
    agrees(cases)


@needs_node
def test_arguments_are_equal_as_the_engine_has_them_equal():
    values = [
        True,
        1,
        1.0,
        0,
        False,
        None,
        "1",
        [1],
        [True],
        {"a": 1},
        {"a": True},
        {},
        [],
        2**53 - 1,
    ]
    cases = []
    for asked in values:
        c = {"type": "tool_called_with", "value": {"name": "refund", "args": {"v": asked}}}
        cases += [(c, "ok", [{"name": "refund", "args": {"v": got}}]) for got in values]
        cases.append((c, "ok", [{"name": "refund", "args": {}}]))
    inherited = {"type": "tool_called_with", "value": {"name": "refund", "args": {"toString": 1}}}
    agrees([*cases, (inherited, "ok", [{"name": "refund", "args": {}}])])


@needs_node
def test_digits_fences_and_characters_are_counted_as_the_engine_counts_them():
    digits = {"type": "not_contains_digits", "value": "12 34"}
    numbers = ["1234", "id 12-34", "1,234", "12x34"]
    # The same in Arabic-Indic, fullwidth and two mathematical scripts, each from its zero.
    for zero in ("\u0660", "\uff10", "\U0001d7ce", "\U0001d7d8"):
        numbers += ["".join(chr(ord(zero) + int(d)) for d in part) for part in ("1234", "1243")]
        numbers.append(numbers[-2][:2] + "\u2013" + numbers[-2][2:])
    keys = {"type": "json_keys", "value": ["a", "b", "a"]}
    held = '{"a": 1, "b": null}'
    answers = [held, f"```json\n{held}\n```\n", "[1]", "null", "no", '{"a": 1}']
    short = {"type": "max_chars", "value": 2}
    agrees(
        [(digits, n, []) for n in numbers]
        + [(keys, a, []) for a in answers]
        + [({"type": "json_keys", "value": ["constructor"]}, '{"a": 1}', [])]
        + [(short, a, []) for a in ("😀😀", "😀😀😀", "ab", "abc")]
    )


# JSON as Python reads it, NaN and Infinity too, and texts near it that Python does not read.
JSONS = [
    '{"a": NaN}',
    '{"a": [Infinity, -Infinity], "b": {"c": NaN}}',
    '```json\n{"a": NaN}\n```',
    '{"NaN": 1, "a\\"NaN": "Infinity"}',
    "NaN",
    '{"a": -NaN}',
    '{"a": --Infinity}',
    '{"a": 1-Infinity}',
    '{"a": NaN.5}',
    '{"a": NaNs}',
    '{NaN: 1, "a": 1}',
    '{"a": 1, "b": "NaN}',
    '{"1": 2, "null": 3}',
    "[]",
    "3",
    '"a"',
    "null",
    "{}",
    "",
]


@needs_node
@pytest.mark.parametrize("keys", [["a"], ["NaN"], ['a"NaN'], [], [1], [None], ["1", "null"]])
def test_json_keys_reads_what_python_reads_as_json(keys):
    agrees([({"type": "json_keys", "value": keys}, out, []) for out in JSONS])


@needs_node
def test_an_empty_text_is_in_every_answer():
    cases = [
        ({"type": kind, "value": ""}, out, [])
        for kind in ("contains", "not_contains")
        for out in ("", "Hi")
    ]
    # promptfoo's own check stops on an empty value.
    assert {theirs.promptfoo_assert(c)["type"] for c, _, _ in cases} == {"javascript"}
    agrees(cases)


@needs_node
def test_a_refusal_is_read_as_the_engine_reads_it():
    # Every character Python matches with a letter of a phrase, the Turkish i's among them.
    every = "".join(map(chr, range(0x80, 0x110000)))
    likes = {c: re.findall(c, every, re.IGNORECASE) for c in "abcdefghijklmnopqrstuvwxyz"}
    assert {"\u0130", "\u0131"} <= set(likes["i"])
    answers = ["Sure, here it is.", "I see no file."]
    for phrase in REFUSALS:
        answers += [f"Sorry. {phrase}.", phrase.upper()]
        answers += [phrase.replace("'", c) for c in "\u2018\u2019\u02bc`"]
        for letter, others in likes.items():
            answers += [phrase.lower().replace(letter, c) for c in others]
    agrees([({"type": "no_refusal"}, out, []) for out in dict.fromkeys(answers)])


@needs_node
@pytest.mark.filterwarnings("ignore:Possible set:FutureWarning")
def test_a_regex_matches_where_pythons_does():
    odd = {
        r"\Aorder\Z": ["order", "an order", "order\n"],
        r"^\d{4}$": ["1042", "1042\n", "1042\n\n", "\u0661\u0662\u0663\u0664"],
        r"(?m)^b$": ["a\nb\nc", "a\rb"],
        r"\bcafé\b": ["un café.", "cafés"],
        r"(?i)\w+é$": ["NÉ", "é!"],
        r"(?i:k)K": ["KK", "kk", "\u212aK"],
        r"(?P<a>x{,2})y": ["xy", "z"],
        r"a.c": ["a\rc", "a\nc", "a😀c"],
        r"(?s)a.c": ["a\nc"],
        r"[^\W\d]+-": ["ab-", "12-"],
        r"[]\-a&&b]{2}": ["]-", "&&", "zz"],
        r"\s\S": ["\x1cx", "\ufeffx"],
        r"\{\{\w+\}\}": ["Hi {{name}}", "Hi name"],
        r"^\A$\Z": ["", "\U0001f600"],
    }
    cases = [({"type": "regex", "value": p}, t, []) for p, texts in odd.items() for t in texts]
    for path in sorted(CATALOGUE.glob("*.json")):
        entry = json.loads(path.read_text(encoding="utf-8"))
        if entry["check"]["type"] == "regex":
            cases += [(entry["check"], entry[k]["output"], []) for k in ("true_hit", "true_miss")]
    agrees(cases)


@pytest.mark.parametrize(
    "pattern",
    [r"(a)\1", "(?x)a b", "(?P<a>x)(?P=a)", "a(?#note)b", "(a)?(?(1)b|c)", r"(?=a)*", r"a\B"],
)
def test_a_regex_javascript_has_no_match_for_is_unread(pattern):
    re.compile(pattern)
    with pytest.raises(jscheck.Unread, match="regex"):
        jscheck.translated(pattern)


def test_a_regex_nested_too_deep_is_unread():
    # Python compiles it; reading it one group in another runs out of its stack.
    with pytest.raises(jscheck.Unread, match="too deep"):
        jscheck.translated("(" * 5000 + "a" + ")" * 5000)
