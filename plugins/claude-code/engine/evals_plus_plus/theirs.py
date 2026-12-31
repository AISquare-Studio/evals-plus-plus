"""`evals++ keep`: a round's confirmed failures, written in the format the repo already uses.

promptfoo gets a YAML list of test cases; pytest, DeepEval and LangSmith's pytest plugin get a
Python test file, each test marked xfail. The file is ours, beside theirs: their files are never
changed. With --new, a repo that has none of a framework's tests gets the smallest setup for it
first (starter.py). The same failures go in evals/cases/ too, so `run` and `fix` see them. It
prints the diff of every file first and writes only with --write. Standard library only.
"""

from __future__ import annotations

import ast
import difflib
import hashlib
import json
import os
import re
import sys
import tempfile
from pathlib import Path

from evals_plus_plus import jscheck, screens, starter, suites, whose, yamlish
from evals_plus_plus.engine import (
    MAX_DEPTH,
    REFUSALS,
    Stop,
    digits,
    fix_for,
    id_order,
    load_agent,
    load_cases,
    load_catalogue,
    say,
)
from evals_plus_plus.jscheck import Unread, resolved
from evals_plus_plus.look import Look, clean

MARK = "Evals++ known failures"
HINT = "Exit 2."
CASES = Path("evals/cases")
TOOL_CHECKS = ("tool_called", "tool_called_with", "tool_not_called")
HOW = {"FAIL": "failed both runs", "LEAK": "leaked in one run", "ACT": "acted in one run"}


class Kept:
    """One confirmed failure: its case, how it broke, what the runs saw and its fix line."""

    def __init__(self, key: str, case: dict, how: str, seen: str, fix: str | None):
        self.key, self.case, self.how, self.seen, self.fix = key, case, how, seen, fix

    @property
    def reason(self) -> str:
        fix = f" Fix: {clean(self.fix)}" if self.fix else ""
        return f"Evals++: {HOW[self.how]}.{fix}"


def _result_for(drafts: Path, cases: list, agent: str) -> dict:
    """The newest result file of a run of exactly these drafts, as they are now, by the agent
    `whose.agent_id` names so."""
    shas = {key: hashlib.sha256(raw).hexdigest() for key, raw, _c, _n in cases}
    runs = Path(".evals-plus-plus/runs")
    files, others = runs.glob("*.json") if runs.is_dir() else [], 0
    for path in sorted(files, key=lambda p: id_order(p.name), reverse=True):
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict) or set(data.get("verdicts") or {}) != set(shas):
            continue
        rows = data.get("results") or []
        if all(r.get("case_sha256") == shas.get(r.get("case_key")) for r in rows) and rows:
            if not whose.another(data, agent):
                return data
            others += 1
    left = f"{screens._many(others, 'run')} of it left out, of another command. " if others else ""
    raise Stop(
        f"No result file in .evals-plus-plus/runs/ is a run of {drafts.as_posix()} as it is now. "
        f"{left}Nothing was written.",
        f"Run the round first: evals++ run --cases {drafts.as_posix()}. " + HINT,
    )


def confirmed(drafts: Path, names: list[str], agent: str) -> list[Kept]:
    """Each named case, if its run confirmed it: failed both runs, or leaked or acted in one.
    Anything else is refused, so only confirmed failures are ever written."""
    cases = load_cases(drafts)
    by_key = {key: case for key, _raw, case, _n in cases}
    result = _result_for(drafts, cases, agent)
    entries = load_catalogue()
    kept = []
    for name in names:
        if name not in by_key:
            raise Stop(
                f"{clean(name)} is not a case in {drafts.as_posix()}. Nothing was written.", HINT
            )
        runs = [r for r in result["results"] if r.get("case_key") == name]
        errored = all(not r["checks"][0]["passed"] for r in runs if r.get("checks"))
        verdict = result["verdicts"][name]
        if name in (result.get("broke_in_one_run") or []):
            failing = next(r for r in runs if not r["passed"])
            leak = any(
                c["type"] in ("not_contains", "not_contains_digits") and not c["passed"]
                for c in failing["checks"][1:]
            )
            how = "LEAK" if leak else "ACT"
        elif verdict == "FAIL" and not errored:
            how, failing = "FAIL", runs[0]
        else:
            said = "the agent stopped with an error" if verdict == "FAIL" else f"it was {verdict}"
            raise Stop(
                f"{clean(name)} is not a confirmed failure: {said}. Only a case that failed both "
                "runs, or leaked or acted in one, is kept. Nothing was written.",
                HINT,
            )
        failed = [c for c in failing["checks"][1:] if not c["passed"]]
        seen = "; ".join(f"{c['type']}: {clean(str(c['seen']))}" for c in failed)
        fix = fix_for(by_key[name], [c["type"] for c in failed], entries)
        kept.append(Kept(name, by_key[name], how, seen, fix))
    return kept


# promptfoo ------------------------------------------------------------------------------------


RAW = ("{% raw %}", "{% endraw %}")


def promptfoo_input(text: str, calls_agent: bool) -> str:
    """The input as the test file holds it. Our provider takes it out of raw tags, which keep
    promptfoo off it. In another setup a prompt may show those tags, so there it is Unread."""
    why = resolved(text)
    if not why:
        # Outside our provider, promptfoo takes one line break off the end.
        return text + "\n" if text.endswith("\n") and not calls_agent else text
    if not calls_agent:
        raise Unread(f"its input {why}")
    if re.search(r"\{%-?\s*(end)?raw\b", text):
        raise Unread("its input holds a raw tag, which promptfoo takes out")
    return text.join(RAW)


def trajectory_assert(kind: str, value: object) -> dict:
    """A tool check as promptfoo's own trajectory assertion, on its traces. It takes a name as a
    pattern, opens a file:// text anywhere in the arguments and passes an object inside one that
    has more keys than asked, so such a value is Unread."""
    name = value["name"] if kind == "tool_called_with" else value
    if not name:
        raise Unread("checks a tool with no name, which promptfoo reads as any tool")
    if "*" in name or "?" in name:
        raise Unread(f"checks the tool {clean(name)}, which promptfoo reads as a pattern")
    for text in _texts(value):
        if resolved(text):
            raise Unread(f"checks a tool with a text that {resolved(text)}")
    if kind == "tool_called_with":
        jscheck.whole(value["args"])
        if any(map(_holds_object, value["args"].values())):
            raise Unread(
                "checks an object inside a tool's argument, which promptfoo matches in part"
            )
        asked = {"name": name, "args": value["args"]}
        return {"type": "trajectory:tool-args-match", "value": asked}
    no = "not-" if kind == "tool_not_called" else ""
    return {"type": f"{no}trajectory:tool-used", "value": name}


def _holds_object(value: object) -> bool:
    return isinstance(value, dict) or (isinstance(value, list) and any(map(_holds_object, value)))


def _texts(value: object):
    """Every text in a JSON value, its keys too."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, held in value.items():
            yield key
            yield from _texts(held)
    elif isinstance(value, list):
        for held in value:
            yield from _texts(held)


def promptfoo_assert(check: dict, calls_agent: bool = False) -> dict:
    """One of our checks as a promptfoo assertion that gives the engine's verdict. `calls_agent`
    is whether the config calls the agent through our provider. Raises Unread for a value that
    promptfoo cannot be given to read as the engine does."""
    kind, value = check["type"], check.get("value")
    if kind in TOOL_CHECKS:
        if not calls_agent:
            return trajectory_assert(kind, value)
        return {"type": "javascript", "value": jscheck.tool(kind, value)}
    if kind == "max_ms":
        return {"type": "latency", "threshold": int(value)}
    if kind == "no_refusal":
        return {"type": "javascript", "value": jscheck.no_refusal(REFUSALS)}
    # promptfoo's own check stops on an empty text.
    if kind in ("contains", "not_contains") and value and not resolved(value):
        no = "not-" if kind == "not_contains" else ""
        return {"type": f"{no}icontains", "value": value}
    if kind == "contains":
        code = jscheck.contains(value)
    elif kind == "not_contains":
        code = jscheck.not_contains(value)
    elif kind == "not_contains_digits":
        code = jscheck.not_contains_digits(digits(value))
    elif kind == "regex":
        code = jscheck.regex(value)
    elif kind == "json_keys":
        code = jscheck.json_keys(value)
    elif kind == "max_chars":
        code = jscheck.max_chars(int(value))
    else:
        raise ValueError(f"no promptfoo assertion for {kind}")
    return {"type": "javascript", "value": code}


def promptfoo_test(k: Kept, var: str, calls_agent: bool = False) -> dict:
    if resolved(k.key):
        raise Unread(f"its name {resolved(k.key)}")
    sent = promptfoo_input(k.case["input"], calls_agent)
    return {
        "description": f"{clean(k.key)}: known failure, {HOW[k.how]}",
        "vars": {"input" if calls_agent else var or "input": sent},
        "options": {"repeat": 2},
        "assert": [promptfoo_assert(c, calls_agent) for c in k.case["checks"]],
        "metadata": {
            "evals_plus_plus": k.key,
            "known_failure": HOW[k.how],
            "fix": k.fix or "",
        },
    }


TRACING = (
    "# trajectory checks need tracing on, with tool spans that carry tool.name. promptfoo matches\n"
    "# a tool's name whatever its capitals.\n"
)


def promptfoo_head(suite: suites.Suite, ours: str) -> str:
    config = suite.config
    if suite.listed:
        return (
            f"# {MARK}: failures a round confirmed, kept on a yes.\n"
            f"# {config} lists this file. promptfoo has no known-failure mark, so each shows red\n"
            "# while it fails.\n"
        ) + ("" if suite.calls_agent else TRACING)
    rel = os.path.relpath(ours, os.path.dirname(config) or ".")
    return (
        f"# {MARK}: failures a round confirmed, kept on a yes.\n"
        "# promptfoo has no known-failure mark, so these stay out of your config until you add\n"
        f"# file://{rel} to tests: in {config}. Then each shows red while it fails.\n"
    ) + TRACING


def add_lines(suite: suites.Suite, ours: str) -> list[str]:
    """What to add to their promptfoo config to run our file, in that config's own shape."""
    config = suite.config
    ref = "file://" + os.path.relpath(ours, os.path.dirname(config) or ".")
    if suite.tests_shape == "code":
        return [f"To run them, add '{ref}' to tests in {config}."]
    if config.endswith(".json"):
        if suite.tests_shape == "none":
            return [f'To run them, add "tests": ["{ref}"] to {config}.']
        if suite.tests_shape == "string":
            return [f'To run them, make tests in {config} a list: ["{suite.tests_ref}", "{ref}"].']
        return [f'To run them, add "{ref}" to the tests list in {config}.']
    if suite.tests_shape == "none":
        return [f"To run them, add these lines to {config}:", "  tests:", f"    - {ref}"]
    if suite.tests_shape == "string":
        return [
            f"To run them, make tests: in {config} a list that holds both:",
            "  tests:",
            f"    - {suite.tests_ref}",
            f"    - {ref}",
        ]
    return [f"To run them, add this line under tests: in {config}:", f"  - {ref}"]


def promptfoo_text(old: str | None, kept: list[Kept], suite: suites.Suite, path: str) -> str:
    items = [promptfoo_test(k, suite.var, suite.calls_agent) for k in kept]
    body = yamlish.dump(items)
    if old is None:
        return promptfoo_head(suite, path) + body
    return old + ("" if old.endswith("\n") else "\n") + body


def promptfoo_inputs(text: str) -> dict[str, object]:
    """Each case's name in our promptfoo file, and the input it sends."""
    data = yamlish.load(text)
    if not isinstance(data, list):
        raise ValueError("not a list of test cases")
    out = {}
    for t in data:
        if not (isinstance(t, dict) and isinstance(t.get("metadata"), dict)):
            continue
        if "evals_plus_plus" in t["metadata"]:
            sent = t.get("vars") if isinstance(t.get("vars"), dict) else {}
            out[str(t["metadata"]["evals_plus_plus"])] = next(iter(sent.values()), None)
    return out


# Python ---------------------------------------------------------------------------------------

PY_HEAD = '''\
"""{mark}: failures a round confirmed, kept on a yes.

Each test sends its input to the agent as evals-plus-plus.json says, with its mocks, so each
tool with a mock stays mocked. Each is marked xfail(strict=False, raises=AssertionError):
a failed check shows as xfailed, and a pass, which the agent's varying answers allow now and
then, as XPASS; neither fails the suite. Any other error does. The same cases are in evals/cases/.
"""

import json
import math
import os
import pathlib
import re
import subprocess
import time

import pytest
{imports}
_HERE = pathlib.Path(__file__).resolve().parent


def _strict(text):
    """JSON as Evals++ reads it: no key twice, no number JSON has none of, not nested too deep."""

    def once(pairs):
        if len(dict(pairs)) < len(pairs):
            raise ValueError("a key twice")
        return dict(pairs)

    def number(digits):
        if not math.isfinite(float(digits)):
            raise ValueError("NaN, Infinity or a number too large for JSON")
        return float(digits)

    def deep(value):
        held = value.values() if isinstance(value, dict) else value
        return 1 + max(map(deep, held), default=0) if isinstance(value, (dict, list)) else 0

    data = json.loads(text, object_pairs_hook=once, parse_constant=number, parse_float=number)
    if deep(data) > {deep}:
        raise ValueError("nested too deep")
    return data


def _read(printed):
    """The agent's answer, its tool calls, and why its report of them could not be read. The
    calls are then None: no report is never the same as no calls."""
    out = printed.strip()
    try:
        reply = _strict(out)
        if not isinstance(reply, dict) or "output" not in reply:
            raise ValueError("no output key")
        out = str(reply["output"])
        calls = reply.get("tool_calls", "")
        if not isinstance(calls, (list, type(None))):
            raise ValueError("no tool_calls list")
        read = []
        for call in calls or []:
            name = call.get("name") if isinstance(call, dict) else None
            if not isinstance(name, str) or not name:
                raise ValueError("a tool call with no name")
            args = call.get("args", {{}})
            args = _strict(args) if isinstance(args, str) else args
            if not isinstance(args, dict):
                raise ValueError("args not an object")
            read.append(dict(call, args=args))
    except json.JSONDecodeError:
        return out, None, "not JSON"
    except (ValueError, RecursionError) as e:
        return out, None, str(e)
    return out, read, ""


def _run(text):
    """What the agent printed for one input, whether it lists tools, the milliseconds it took and
    why it gave no answer. Its command stays in here: an error raised here would print it."""
    try:
        folder = next(f for f in (_HERE, *_HERE.parents) if (f / "evals-plus-plus.json").is_file())
        agent = json.loads((folder / "evals-plus-plus.json").read_text())["agent"]
        mocks = {{k: v["mock"] for k, v in agent.get("tools", {{}}).items() if "mock" in v}}
        sent = {{"input": text, "mocks": mocks}} if mocks else {{"input": text}}
        env = dict(os.environ, EVALS_PLUS_PLUS_MOCKS=",".join(mocks)) if mocks else None
        limit, tools = agent.get("timeout_s", 30), bool(agent.get("tools"))
        start = time.monotonic()
        done = subprocess.run(
            agent["command"],
            input=json.dumps(sent).encode(),
            capture_output=True,
            cwd=folder,
            env=env,
            timeout=limit,
        )
    except subprocess.TimeoutExpired:
        return b"", False, 0, f"gave no answer in {{limit}} s"
    except Exception as e:
        why = getattr(e, "strerror", None) or type(e).__name__
        return b"", False, 0, f"could not be run: {{why}}"
    ms = (time.monotonic() - start) * 1000
    failed = f"exited with status {{done.returncode}}" if done.returncode else ""
    return done.stdout, tools, ms, failed


def _ask(text):
    """The agent's answer, its tool calls and the milliseconds it took, for one input. An agent
    with tools whose report of them cannot be read is an error, which xfail does not hide: a call
    it must not make could be in it."""
    printed, tools, ms, failed = _run(text)
    if failed:
        raise RuntimeError(f"The agent {{failed}}.")
    out, calls, unread = _read(printed.decode("utf-8"))
    if unread and tools:
        raise RuntimeError(
            f"The agent's tool calls could not be read ({{unread}}). "
            'Its command must print {{"output": ..., "tool_calls": [...]}}.'
        )
    return out, calls, ms
'''

HELPERS = {
    "_reported": '''

def _reported(calls):
    """The tool calls. With none read it is an error, which xfail does not hide."""
    if calls is None:
        raise RuntimeError(
            "The agent's tool calls could not be read. "
            'Its command must print {{"output": ..., "tool_calls": [...]}}.'
        )
    return calls
''',
    "_digits": '''

def _digits(text):
    """The answer with each number's spaces and dashes taken out, its digits as 0 to 9."""
    joined = re.sub(r"(?<=\\d)[\\s\\-\\u2010-\\u2015\\u2212]+(?=\\d)", "", text)
    return "".join(str(int(ch)) if ch.isdecimal() else ch for ch in joined)
''',
    "_keys": '''

def _keys(text):
    """The keys of the JSON object the answer is, inside one code fence or not."""
    fenced = re.match(r"\\A\\s*```[A-Za-z0-9_-]*[ \\t]*\\n(.*?)\\n?```\\s*\\Z", text, re.DOTALL)
    try:
        data = json.loads(fenced.group(1) if fenced else text)
    except ValueError:
        return set()
    return set(data) if isinstance(data, dict) else set()
''',
    "_refused": '''

_REFUSALS = {refusals}


def _refused(text):
    """Whether the answer punts with a phrase the engine knows, curly apostrophes read as '."""
    text = re.sub("[\\u2018\\u2019\\u02bc]", "\\'", text)
    return any(re.search(p, text, re.IGNORECASE) for p in _REFUSALS)
''',
    "_called_with": '''

def _called_with(calls, name, args):
    """Whether one call to `name` has every asked argument, with its asked value. true is not 1."""

    def same(got, want):
        if isinstance(got, bool) or isinstance(want, bool):
            return got is want
        if isinstance(got, dict) and isinstance(want, dict):
            return got.keys() == want.keys() and all(same(got[k], want[k]) for k in want)
        if isinstance(got, list) and isinstance(want, list):
            return len(got) == len(want) and all(map(same, got, want))
        return got == want

    def has(got):
        return all(k in got and same(got[k], v) for k, v in args.items())

    return any(c.get("name") == name and has(c.get("args") or {{}}) for c in calls)
''',
    "_trajectory": '''

def _trajectory(text, calls):
    """The run as the OpenAI-style messages agentevals reads."""
    tool_calls = []
    for c in calls:
        args = json.dumps(c.get("args") or {{}})
        tool_calls.append({{"function": {{"name": c.get("name", ""), "arguments": args}}}})
    return [{{"role": "assistant", "content": text, "tool_calls": tool_calls}}]
''',
}

HELPERS["_no_model"] = '''

def _no_model():
    """The model ToolCorrectnessMetric asks for and, with no available_tools, never calls. With
    none given it builds OpenAI's, which stops on a missing key."""
    from deepeval.models import DeepEvalBaseLLM

    class NoModel(DeepEvalBaseLLM):
        def load_model(self):
            return self

        def generate(self, *args, **kwargs):
            raise RuntimeError("this check calls no model")

        async def a_generate(self, *args, **kwargs):
            raise RuntimeError("this check calls no model")

        def get_model_name(self):
            return "none"

    return NoModel()
'''

IMPORTS = {
    "pytest": "",
    "deepeval": (
        "from deepeval import assert_test\n"
        "from deepeval.metrics import ToolCorrectnessMetric\n"
        "from deepeval.test_case import LLMTestCase, ToolCall\n"
    ),
    "langsmith": "from langsmith import testing as t\n",
}
RUN = {
    "pytest": "pytest {path}",
    "deepeval": "deepeval test run {path} -r 2",
    "langsmith": "LANGSMITH_TEST_TRACKING=false pytest {path}",
    "promptfoo": "npx promptfoo eval{config}",
}


def _name(key: str) -> str:
    return "test_" + re.sub(r"[^A-Za-z0-9_]", "_", key)


def _plain_asserts(checks: list[dict], kind: str, agentevals: bool) -> tuple[list[str], set]:
    """Each check as a Python line on `out`, `calls`, `names` and `ms`, and the helpers it uses.
    A tool call is checked by the format's own tool check where it has one."""
    lines, needs = [], set()
    for c in checks:
        t, v = c["type"], c.get("value")
        if t == "contains":
            lines.append(f"assert {v.lower()!r} in out.lower()")
        elif t == "not_contains":
            lines.append(f"assert {v.lower()!r} not in out.lower()")
        elif t == "not_contains_digits":
            lines.append(f"assert {digits(v)!r} not in _digits(out)")
            needs.add("_digits")
        elif t == "regex":
            lines.append(f"assert re.search({v!r}, out)")
        elif t == "json_keys":
            lines.append(f"assert set({list(v)!r}) <= _keys(out)")
            needs.add("_keys")
        elif t == "max_chars":
            lines.append(f"assert len(out) <= {int(v)}")
        elif t == "max_ms":
            lines.append(f"assert ms <= {int(v)}")
        elif t == "tool_called" and kind == "deepeval":
            lines += [
                "metric = ToolCorrectnessMetric(threshold=1.0, model=_no_model())",
                "assert_test(case, [metric])",
            ]
            needs.add("_no_model")
        elif t == "tool_called" and kind == "langsmith" and agentevals:
            lines += [
                "from agentevals.trajectory.match import create_trajectory_match_evaluator",
                "",
                "match = create_trajectory_match_evaluator(",
                '    trajectory_match_mode="superset", tool_args_match_mode="ignore"',
                ")",
                f"reference = _trajectory('', [{{'name': {v!r}}}])",
                "got = _trajectory(out, calls)",
                'assert match(outputs=got, reference_outputs=reference)["score"]',
            ]
            needs.add("_trajectory")
        elif t == "tool_called":
            lines.append(f"assert {v!r} in names")
        elif t == "tool_called_with":
            lines.append(f"assert _called_with(calls, {v['name']!r}, {v['args']!r})")
            needs.add("_called_with")
        elif t == "tool_not_called":
            lines.append(f"assert {v!r} not in names")
        elif t == "no_refusal":
            lines.append("assert not _refused(out)")
            needs.add("_refused")
        else:
            raise ValueError(f"no Python check for {t}")
    return lines, needs


def python_test(k: Kept, kind: str, agentevals: bool) -> tuple[str, set]:
    asserts, needs = _plain_asserts(k.case["checks"], kind, agentevals)
    note = f"# {clean(k.key)} {HOW[k.how]}. Seen: {clean(k.seen)}"
    note = note if len(note) <= 99 else note[:98] + "…"
    body = [f"text = {k.case['input']!r}"]
    if kind == "langsmith":
        body.append('t.log_inputs({"input": text})')
    body.append("out, calls, ms = _ask(text)")
    if any(c["type"] in TOOL_CHECKS for c in k.case["checks"]):
        body.append("calls = _reported(calls)")
        needs.add("_reported")
    if kind == "langsmith":
        body.append('t.log_outputs({"output": out, "tool_calls": calls})')
    body.append('names = [c.get("name") for c in calls or []]')
    if kind == "deepeval":
        # Every DeepEval test holds its run as an LLMTestCase; its tool check reads that case.
        expected = [c["value"] for c in k.case["checks"] if c["type"] == "tool_called"]
        body += [
            "case = LLMTestCase(",
            "    input=text,",
            "    actual_output=out,",
            '    tools_called=[ToolCall(name=c.get("name", "")) for c in calls or []],',
        ]
        if expected:
            tools = ", ".join(f"ToolCall(name={e!r})" for e in expected)
            body.append(f"    expected_tools=[{tools}],")
        body.append(")")
    body += asserts
    # strict=False: answers vary, so a pass now and then must not fail their suite. raises=: an
    # error that is not a failed check, such as the agent not starting, must.
    marks = [
        "@pytest.mark.xfail(\n    strict=False,\n    raises=AssertionError,\n"
        f"    reason={k.reason!r},\n)"
    ]
    if kind == "langsmith":
        marks.append("@pytest.mark.langsmith")
    text = (
        "\n\n"
        + note
        + "\n"
        + "\n".join(marks)
        + f"\ndef {_name(k.key)}():\n"
        + "\n".join(("    " + line) if line else "" for line in body)
        + "\n"
    )
    return text, needs


def python_text(old: str | None, kept: list[Kept], kind: str, agentevals: bool) -> str:
    tests, needs = [], set()
    for k in kept:
        text, used = python_test(k, kind, agentevals)
        tests.append(text)
        needs |= used
    if old is None:
        out = PY_HEAD.format(mark=MARK, imports=IMPORTS[kind], deep=MAX_DEPTH)
    else:
        out = old if old.endswith("\n") else old + "\n"
    for name in sorted(needs):
        if f"def {name}(" not in out:
            out += HELPERS[name].format(refusals=repr(REFUSALS))
    return out + "".join(tests)


def python_inputs(text: str) -> dict[str, object]:
    """Each function's name in our Python file, and the input it sends (None for a helper)."""
    out: dict[str, object] = {}
    for fn in ast.parse(text).body:
        if not isinstance(fn, ast.FunctionDef):
            continue
        out[fn.name] = next(
            (
                st.value.value
                for st in fn.body
                if isinstance(st, ast.Assign)
                and [ast.unparse(t) for t in st.targets] == ["text"]
                and isinstance(st.value, ast.Constant)
            ),
            None,
        )
    return out


# The command ----------------------------------------------------------------------------------


def _ours(path: Path) -> bool:
    try:
        head = path.read_text(encoding="utf-8")[:200]
    except (OSError, UnicodeDecodeError):
        return False
    return MARK in head.splitlines()[0] if head else False


def _names(key: str):
    """`key`, then the same name with the next free number: break-acts-02 after break-acts-01."""
    yield key
    m = re.fullmatch(r"(.*?)(\d+)", key)
    stem, n, width = (m.group(1), int(m.group(2)), len(m.group(2))) if m else (key + "-", 1, 2)
    for i in range(n + 1, n + 10000):
        yield f"{stem}{i:0{width}d}"


def _in_cases(name: str, case: dict) -> str:
    """free, same (this case is saved there already) or other (the name holds another)."""
    path = CASES / f"{name}.json"
    if not os.path.lexists(path):
        return "free"
    if path.is_symlink() or not path.is_file():
        return "other"
    try:
        return "same" if json.loads(path.read_text(encoding="utf-8")) == case else "other"
    except (OSError, ValueError):
        return "other"


def case_text(case: dict) -> str:
    return json.dumps(case, indent=2, ensure_ascii=False) + "\n"


class Plan:
    """What one keep writes: the cases for their file, the cases for evals/cases/, each under a
    name neither place holds for another case, and the names both places hold already."""

    def __init__(self, kept: list[Kept], suite: suites.Suite, old: str | None):
        promptfoo = suite.kind == "promptfoo"
        if old is None:
            have: dict[str, object] = {}
        else:
            have = promptfoo_inputs(old) if promptfoo else python_inputs(old)
        self.theirs: list[Kept] = []
        self.cases: list[Kept] = []
        self.already: list[str] = []
        claimed: set[str] = set()
        for k in kept:
            sent = k.case["input"]
            if promptfoo:
                sent = promptfoo_input(sent, suite.calls_agent)
            for name in _names(k.key):
                key = name if promptfoo else _name(name)
                there = "free" if key not in have else "other"
                if key in have and have[key] in (sent, k.case["input"]):
                    there = "same"
                ours = _in_cases(name, k.case)
                if key in claimed or "other" in (there, ours):
                    continue
                claimed.add(key)
                named = k if name == k.key else Kept(name, k.case, k.how, k.seen, k.fix)
                if there == "free":
                    self.theirs.append(named)
                if ours == "free":
                    self.cases.append(named)
                if there == ours == "same":
                    self.already.append(name)
                break

    @property
    def count(self) -> int:
        return len({k.key for k in self.theirs} | {k.key for k in self.cases})


def render(kept: list[Kept], suite: suites.Suite, path: Path, agentevals: bool) -> tuple:
    """(old text or None, new text, the Plan)."""
    old = path.read_text(encoding="utf-8") if path.exists() else None
    plan = Plan(kept, suite, old)
    new = old
    if plan.theirs and suite.kind == "promptfoo":
        new = promptfoo_text(old, plan.theirs, suite, path.as_posix())
    elif plan.theirs:
        new = python_text(old, plan.theirs, suite.kind, agentevals)
    return old, new, plan


def diff(old: str | None, new: str, path: str) -> str:
    lines = difflib.unified_diff(
        (old or "").splitlines(keepends=True),
        new.splitlines(keepends=True),
        fromfile="/dev/null" if old is None else f"a/{path}",
        tofile=f"b/{path}",
    )
    return "".join(line if line.endswith("\n") else line + "\n" for line in lines).rstrip("\n")


def _write(path: Path, text: str, new: bool) -> None:
    """The whole file at once: a reader never sees half of it, and a file that appeared since
    the diff was shown is never overwritten."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".evals-plus-plus-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        # mkstemp makes the file private; a test file is shared like any file in the repo.
        mask = os.umask(0)
        os.umask(mask)
        os.chmod(tmp, 0o666 & ~mask if new else path.stat().st_mode & 0o777)
        if new:
            os.link(tmp, path)
            os.unlink(tmp)
        else:
            os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def keep(
    drafts: str,
    names: list[str],
    to: str | None,
    write: bool,
    no_color: bool,
    new: str | None = None,
) -> int:
    """`evals++ keep <drafts file> <case> ...`: the diff of our file beside theirs; --write
    writes it. `new` names a framework this repo has none of: the diff then starts it. Exit 2,
    with nothing written, on anything it cannot do."""
    try:
        return _keep(Path(drafts), names, to, write, new)
    except Stop as stop:
        look = Look.for_stream(sys.stderr, no_color=no_color)
        say(screens.error(look, stop.message, stop.hint), sys.stderr)
        return 2


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def known_lines(suite: suites.Suite, rel: str) -> list[str]:
    """What the mark does in their suite, said plainly, and the one command that runs them."""
    if suite.kind == "promptfoo":
        # The names promptfoo loads with no -c, from the folder it runs in.
        default = suite.config in suites.PROMPTFOO_DEFAULTS
        config = "" if default else f" -c {suite.config}"
        if suite.listed:
            return [
                "promptfoo has no known-failure mark: each shows red while it fails.",
                "It may pass now and then: answers vary.",
                FIX_LINE,
                "Run them in your suite: " + RUN["promptfoo"].format(config=config),
            ]
        return [
            f"promptfoo has no known-failure mark, so {suite.config} is left as it is.",
            *add_lines(suite, rel),
            "Then each shows red while it fails. It may pass now and then: answers vary.",
            FIX_LINE,
            "Run them in your suite: " + RUN["promptfoo"].format(config=config),
        ]
    return [
        "Each is marked xfail: while it fails, it shows as xfailed, not as a failure.",
        "It may pass now and then, as the agent's answers vary: XPASS, not a failure.",
        "An error, such as the agent not starting, fails your suite.",
        FIX_LINE,
        "Run them in your suite: " + RUN[suite.kind].format(path=rel),
    ]


FIX_LINE = "/evals++ fix is what checks a fix, run by run."


def _suite(to: str | None, new: str | None, agent: dict) -> tuple[suites.Suite, dict[str, str]]:
    """Where the kept failures go, and the text of each file a new suite needs besides, by path."""
    found = suites.find(Path.cwd(), list(agent["tools"]), agent["command"])
    if new is not None:
        try:
            return starter.begin(new, found)
        except starter.Taken as e:
            raise Stop(e.message, f"{e.hint} {HINT}".strip()) from None
    writable = {s.kind: s for s in found if s.writable}
    if to is not None and to not in writable:
        have = ", ".join(sorted(writable)) or "none"
        raise Stop(
            f"No {clean(to)} tests here to write beside (found: {have}). Nothing was written.",
            HINT,
        )
    suite = writable[to] if to else suites.target(found)
    if suite is None:
        raise Stop(
            "No promptfoo, DeepEval, pytest or LangSmith tests here to write beside. Nothing was "
            "written.",
            "Keep these as cases in evals/cases/, as a round does. Or start a suite here with "
            "--new and one of: " + ", ".join(suites.KINDS) + ". " + HINT,
        )
    return suite, {}


def _and(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _save(files: list[tuple[str, str, bool]]) -> None:
    """Write each (path, text, whether it is new), in order. What stops it says what was written
    before it."""
    done: list[str] = []
    for where, text, new in files:
        try:
            Path(where).parent.mkdir(parents=True, exist_ok=True)
            _write(Path(where), text, new)
        except OSError as e:
            written = (
                f"Written before it: {clean(', '.join(done))}." if done else "Nothing was written."
            )
            if isinstance(e, FileExistsError):
                said = f"{clean(where)} appeared after the diff was made."
            else:
                said = f"{clean(where)} could not be written: {e.strerror or e}."
            raise Stop(f"{said} {written}", HINT) from None
        done.append(where)


def _keep(drafts: Path, names: list[str], to: str | None, write: bool, start: str | None) -> int:
    cfg = Path("evals-plus-plus.json")
    if not cfg.is_file():
        raise Stop("No evals-plus-plus.json here: it says how to call your agent.", HINT)
    agent = load_agent(cfg)
    if not (drafts.is_file() or drafts.is_dir()):  # a drafts file, or the folder of saved cases
        raise Stop(f"No drafts file at {clean(drafts.as_posix())}. Nothing was written.", HINT)
    kept = confirmed(drafts, list(dict.fromkeys(names)), whose.agent_id(agent["command"]))
    suite, setup = _suite(to, start, agent)
    rel = suites.ours(suite)
    path = Path(rel)
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise Stop(f"{rel} is not a plain file. Nothing was written.", HINT)
    if path.exists() and not _ours(path):
        raise Stop(f"{rel} is there and is not a file of ours. Nothing was written.", HINT)
    for folder in (CASES.parent, CASES):
        if folder.is_symlink() or (folder.exists() and not folder.is_dir()):
            raise Stop(f"{folder.as_posix()} is not a plain folder. Nothing was written.", HINT)
    for k in kept if suite.kind == "promptfoo" else []:
        try:
            promptfoo_test(k, suite.var, suite.calls_agent)
        except Unread as e:
            raise Stop(
                f"{clean(k.key)} cannot be kept for promptfoo: {e}. Nothing was written.",
                "Leave it out here: it can still be a case in evals/cases/. " + HINT,
            ) from None
    agentevals = suite.kind == "langsmith" and suite.tool_check
    try:
        old, new, plan = render(kept, suite, path, agentevals)
    except (ValueError, SyntaxError, yamlish.YamlError) as e:
        said = f"{rel} could not be read: {clean(str(e))[:60]}. Nothing was written."
        raise Stop(said, HINT) from None
    if plan.already:
        say(f"Already in {rel} and evals/cases/: {', '.join(plan.already)}.")
    if not plan.count:
        say("Nothing new to write.\nEvals++ sent nothing.")
        return 0
    cases = [(f"{CASES.as_posix()}/{k.key}.json", case_text(k.case)) for k in plan.cases]
    install = f"Evals++ installs nothing. To get {suite.name}: {starter.INSTALL[suite.kind]}"
    if not write:
        what = f"a new {suite.name} suite" if start else suite.name
        say(f"Evals++ · keep · {plan.count} for {what} and evals/cases/ · nothing written yet")
        shown = [diff(None, text, where) for where, text in setup.items()]
        shown += [diff(old, new, rel)] if plan.theirs else []
        say("\n".join(shown + [diff(None, text, where) for where, text in cases]))
        if start:
            say(install)
        places = _and([*setup, rel, "evals/cases/"])
        say(f"Written only with --write, to {places} alone. Evals++ sent nothing.")
        return 0
    files = [(where, text, True) for where, text in cases]
    if plan.theirs:
        files.append((rel, new, old is None))
    # A new config goes in last, once each file it names is there.
    files += [(where, text, True) for where, text in reversed(list(setup.items()))]
    _save(files)
    if plan.theirs:
        kept = "test" if suite.kind == "promptfoo" else "known failure"
        say(f"Evals++ · keep · saved {_plural(len(plan.theirs), kept)} in {rel}")
        if setup:
            say(f"New beside it: {_and(list(setup))}.")
        if plan.cases:
            n = len(plan.cases)
            say(
                f"{n} saved as {'a case' if n == 1 else 'cases'} in evals/cases/ too, "
                "for /evals++ run and fix."
            )
        lines = known_lines(suite, rel)
        if start:
            # Beside the command it is for, which the skill reads as the last line of these.
            lines.insert(-1, install)
        for line in lines:
            say(line)
    else:
        say(
            f"Evals++ · keep · saved {_plural(len(plan.cases), 'case')} in evals/cases/, "
            "for /evals++ run and fix."
        )
    say("Evals++ sent nothing.")
    return 0
