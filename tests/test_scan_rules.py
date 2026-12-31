"""The scan's rules, on shapes of code that no rule names: how long a file and a scan may take,
which tools are listed, which calls are looked for and when a flag is red, what is printed as a
name, and what one bad file does to the rest."""

from __future__ import annotations

import contextlib
import gc
import json
import random
import re
import signal
import string
import sys
import threading
import time
from pathlib import Path

import pytest

from evals_plus_plus import flags, flow, jsflow, keys, source, steps
from scan_calls import calls, js_calls
from scan_fixtures import AWS, KEY, PEM, tool
from scan_shapes import AGENTS, ARGUMENTS, DESK, JS_ARGUMENTS, TOOLS, VERCEL
from suite_fixtures import build
from test_engine import run_cli

CALLS = calls(flow.LINE, flow.WITH_SHELL, flow.STARTS, flow.CODE, flow.LATER, flow.DATABASE)
JS_CALLS = js_calls(jsflow.LINE, jsflow.STARTS, jsflow.CODE, jsflow.DATABASE)
SHAPES = {f"{name}.py": v for name, v in ARGUMENTS.items()}
SHAPES |= {f"{name}.ts": v for name, v in JS_ARGUMENTS.items()}


def scanned(folder, files) -> dict:
    found = steps.find(build(folder, files))
    return flags.report(found, flags.find(found))


# How long a file, and the scan, may take.

MANY = 12_000
SPACES = "'''\nfrom" + " " * 40_000 + "\n'''\n"
HEAVY = {
    "ifs.py": AGENTS
    + "@function_tool\ndef act(q: str):\n    'Acts.'\n"
    + "".join(f"    if q == a{i}:\n        x{i} = q\n" for i in range(MANY))
    + "p = Agent(name='P', tools=[act])\n",
    "clones.py": AGENTS
    + "a0 = Agent(name='P', tools=[])\n"
    + "".join(f"a{i + 1} = a{i}.clone(name='q')\n" for i in range(MANY)),
    "braces.ts": VERCEL
    + "const tools = {};\n"
    + "{" * MANY
    + "generateText({ model, tools });\n" * MANY
    + "}" * MANY,
    "names.ts": VERCEL
    + "".join(f"const a{i} = a{i + 1};\n" for i in range(MANY))
    + "generateText({ model, tools: a0 });\n" * MANY,
}


@pytest.mark.parametrize("name", list(HEAVY))
def test_a_file_that_takes_too_long_is_one_line_and_the_rest_is_read(tmp_path, monkeypatch, name):
    monkeypatch.setattr(source, "FILE_SECONDS", 0.2)
    began = time.process_time()
    data = scanned(tmp_path, {name: HEAVY[name], "z.py": AGENTS + DESK.replace("P", "Fine")})
    assert time.process_time() - began < 5
    said = [u for u in data["unread"] if u["file"] == name]
    assert said == [{"file": name, "line": 1, "why": "too much to read in one file"}]
    assert "Fine" in [a["name"] for a in data["agents"]]


def test_a_scan_out_of_time_ends_and_says_so_once(tmp_path, monkeypatch):
    monkeypatch.setattr(source, "FILE_SECONDS", 0.2)
    monkeypatch.setattr(source, "SCAN_SECONDS", 1)
    files = {f"a{i:02}.py": HEAVY["ifs.py"] for i in range(20)}
    began = time.process_time()
    data = scanned(tmp_path, files)
    assert time.process_time() - began < 6
    *cut, rest = [u for u in data["unread"] if "no agent was found" not in u["why"]]
    assert {u["why"] for u in cut} <= {"too much to read in one file"}
    more = re.fullmatch(
        r"the scan was out of time before this was read to its end, and so were (\d+) more",
        rest["why"],
    )
    assert len(cut) + 1 + int(more.group(1)) == len(files)


def test_the_garbage_collector_rests_while_the_scan_reads_and_not_after(tmp_path, monkeypatch):
    on, real = [], steps.find
    monkeypatch.setattr(steps, "find", lambda root: on.append(gc.isenabled()) or real(root))
    monkeypatch.chdir(build(tmp_path, {"a.py": AGENTS + DESK}))
    assert run_cli(monkeypatch, "scan") == 0
    assert (on, gc.isenabled()) == ([False], True)


def forever() -> None:
    while True:
        len("x")


def quiet() -> None:
    """A loop that takes any error it can for a mistake of the file."""
    while True:
        with contextlib.suppress(Exception):
            forever()


def slow_pattern() -> None:
    re.search(r"\s+x", " " * 100_000)


SYSTEM_TIMER = hasattr(signal, "setitimer")
# Before Python 3.11 a long search looks for a signal seldom, and is ended late.
RUNS_ON = [forever, quiet, *[slow_pattern] * (SYSTEM_TIMER and sys.version_info >= (3, 11))]


@pytest.mark.parametrize("work", RUNS_ON)
def test_the_timer_ends_a_loop_that_asks_no_clock(monkeypatch, work):
    monkeypatch.setattr(source, "FILE_SECONDS", 0.2)
    began = time.process_time()
    with pytest.raises(source.Over):
        source.Timer().run("a.py", work)
    assert 0.1 < time.process_time() - began < 2


def test_the_timer_ends_a_loop_in_another_thread_too(monkeypatch):
    monkeypatch.setattr(source, "FILE_SECONDS", 0.2)
    ended = []

    def work():
        try:
            source.Timer().run("a.py", quiet)
        except source.Over:
            ended.append(sys.getprofile())

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    thread.join(20)
    assert ended == [None]


@pytest.mark.skipif(not SYSTEM_TIMER, reason="this system has no such timer")
def test_a_handler_and_a_timer_that_were_set_before_are_put_back():
    def mine(*_):
        raise AssertionError("it was not to ring here")

    before = signal.signal(signal.SIGPROF, mine)
    try:
        signal.setitimer(signal.ITIMER_PROF, 50, 7)
        assert source.Timer().run("a.py", lambda: "read") == "read"
        assert signal.getsignal(signal.SIGPROF) is mine
        left, every = signal.setitimer(signal.ITIMER_PROF, 0)
        assert 40 < left <= 51 and every == pytest.approx(7, abs=0.1)
    finally:
        signal.setitimer(signal.ITIMER_PROF, 0)
        signal.signal(signal.SIGPROF, before)


def test_a_file_led_to_by_another_has_its_own_time_and_gives_the_first_back_its_own(monkeypatch):
    monkeypatch.setattr(source, "FILE_SECONDS", 0.2)
    timer = source.Timer()

    def outer():
        with pytest.raises(source.Over):
            timer.run("b.py", forever)
        return "read on"

    assert timer.run("a.py", outer) == "read on"
    assert timer.left["b.py"] <= 0 < timer.left["a.py"]


def test_a_line_of_many_spaces_is_read_in_step_with_its_length(tmp_path):
    began = time.process_time()
    data = scanned(tmp_path, {"a.py": SPACES + AGENTS + DESK})
    assert [a["name"] for a in data["agents"]] == ["P"] and data["unread"] == []
    assert time.process_time() - began < 2


LONG = {
    "minus": "-" * 300_000 + "1",
    "dots": "a" + ".b" * 200_000,
    "calls": "a" + "()" * 200_000,
    "plus": "a" + "+a" * 200_000,
}


@pytest.mark.parametrize("name", list(LONG))
def test_one_very_long_expression_does_not_end_the_program(tmp_path, monkeypatch, capsys, name):
    files = {"long.py": f"import agents\nx = {LONG[name]}\n", "z.py": AGENTS + DESK}
    monkeypatch.chdir(build(tmp_path, files))
    assert run_cli(monkeypatch, "scan", "--json") == 0
    data = json.loads(capsys.readouterr().out)
    assert [a["file"] for a in data["agents"]] == ["z.py"]


# What is found, and beside it what could not be followed. No count is claimed.


@pytest.mark.parametrize("name", list(TOOLS))
def test_the_tools_that_can_be_seen_are_listed_and_what_cannot_be_followed_is_said(tmp_path, name):
    code, want, why = TOOLS[name]
    data = scanned(tmp_path, {"a.ts" if name.startswith(("ts ", "js ")) else "a.py": code})
    assert [t["name"] for a in data["agents"] for t in a["found"]] == want
    said = [u["why"] for a in data["agents"] for u in a["unread"]]
    said += [u["why"] for u in data["unread"]]
    assert [why in u for u in said] == [True] * bool(why), said


def test_no_count_is_said_to_be_all(tmp_path, monkeypatch, capsys):
    files = {"a.py": AGENTS + DESK, "b.py": AGENTS + "Agent(name='Q', tools=[search, *load()])\n"}
    files["c.py"] = AGENTS + "Agent(name='R')\n"
    monkeypatch.chdir(build(tmp_path, files))
    assert run_cli(monkeypatch, "scan") == 0
    screen = " ".join(capsys.readouterr().out.split())
    assert screen.count("1 tool found: search (a.py:3)") == 1
    assert "1 tool found: search (b.py:3)" in screen and "could not follow b.py:14: " in screen
    assert "no tools found" in screen
    assert "A round shows what the agent really calls." in screen
    assert not re.search(r"at least|exactly|\ball (?:its|the) tools", screen)


NO_AGENT = {
    "flow.py": "from crewai.flow.flow import Flow\nclass Desk(Flow):\n    pass\n",
    "graph.py": "from langgraph.graph import StateGraph\ng = StateGraph(dict)\n",
    "own.py": "import agents\nmake = agents.magic\n",
    "embed.ts": 'import { embed } from "ai";\nembed({ model, value });\n',
    "desk.ts": 'import { run } from "@openai/agents";\nrun(make(), "hi");\n',
}


@pytest.mark.parametrize("name", list(NO_AGENT))
def test_a_file_that_uses_an_agent_library_and_shows_no_agent_is_named_once(tmp_path, name):
    said = scanned(tmp_path, {name: NO_AGENT[name]})["unread"]
    assert [(u["file"], u["line"]) for u in said] == [(name, 1)]
    assert re.fullmatch(r"imports [\w \-]+, and no agent was found", said[0]["why"])


def test_a_type_alone_is_no_use_of_a_library(tmp_path):
    code = 'import type { Tool } from "ai";\nexport const a: Tool = b;\n'
    assert scanned(tmp_path, {"a.ts": code})["unread"] == []


def test_the_screen_puts_a_reason_many_files_share_on_one_row(tmp_path, monkeypatch, capsys):
    files = {f"f{i:02}.py": NO_AGENT["graph.py"] for i in range(30)}
    monkeypatch.chdir(build(tmp_path, {**files, "own.py": NO_AGENT["own.py"]}))
    assert run_cli(monkeypatch, "scan") == 0
    screen = " ".join(capsys.readouterr().out.split())
    assert "f00.py:1 and 29 more places: imports LangChain" in screen
    assert "own.py:1: imports OpenAI Agents" in screen
    assert "evals++ scan --json lists every place" in screen


# The tables of calls, and when a flag is red.


@pytest.mark.parametrize("call", list(CALLS), ids=" ".join)
def test_each_call_in_the_tables_is_flagged_red_when_all_of_it_can_be_seen(tmp_path, call):
    data = scanned(tmp_path, {"a.py": CALLS[call]})
    found = [f for f in data["flags"] if f["rule"].startswith("argument-in")]
    assert [f["severity"] for f in found] == ["red"]


@pytest.mark.parametrize("call", list(JS_CALLS), ids=" ".join)
def test_each_typescript_call_in_the_tables_is_flagged_red_too(tmp_path, call):
    data = scanned(tmp_path, {"a.ts": JS_CALLS[call]})
    found = [f for f in data["flags"] if f["rule"].startswith("argument-in")]
    assert [f["severity"] for f in found] == ["red"]


def listed(*tables: dict) -> set[tuple[str, str]]:
    return {(k or "built in", name) for table in tables for k in table for name in table[k]}


def test_the_readme_s_tables_are_the_ones_in_the_code():
    readme = (Path(__file__).resolve().parent.parent / "README.md").read_text()
    python, script = (
        [[cell.strip() for cell in row.strip("|").split(" | ")] for row in part.splitlines()[2:]]
        for part in re.findall(r"^\| The argument stands in .*\n(?:\|.*\n)+", readme, re.M)
    )

    def said(rows: list, *kinds: str) -> set[tuple[str, str]]:
        rows = [row for row in rows if row[0] in kinds]
        assert {row[0] for row in rows} == set(kinds)
        libraries = [re.findall(r"`([^`]+)`", row[1]) or [row[1]] for row in rows]
        names = [re.findall(r"`([^`]+)`", row[2]) for row in rows]
        return {(k, n) for ks, ns in zip(libraries, names) for k in ks for n in ns}  # noqa: B905

    line, code, sql = "a shell command", "code", "SQL text"
    assert said(python, line) == listed(flow.LINE)
    assert said(python, f"{line}, with `shell=True`") == listed(flow.WITH_SHELL)
    assert said(python, "the line a started shell is given") == listed(flow.STARTS)
    assert said(python, code) == {("built in", n) for n in flow.CODE["builtins"]}
    later = "a call from the rows `a shell command` or `code`, run later"
    assert said(python, later) == listed(flow.LATER)
    assert said(python, sql) == listed(flow.DATABASE)
    assert len({row[0] for row in python}) == 6
    assert said(script, line) == listed(jsflow.LINE)
    starts = f"{line}, with `shell: true`, or the line a started shell is given"
    assert said(script, starts) == listed(jsflow.STARTS)
    assert said(script, code) == listed(jsflow.CODE)
    assert said(script, sql) == listed(jsflow.DATABASE)
    assert len({row[0] for row in script}) == 4
    for names in (flow.SHELLS, sorted(flow.ANYWHERE), sorted(jsflow.ANYWHERE)):
        assert ", ".join(f"`{name}`" for name in names) in readme


HANDED = [(k, n) for k, names in flow.LINE.items() for n in names if k in ("os", "subprocess")]


@pytest.mark.parametrize(
    "how", ["threading.Thread", "multiprocessing.Process", "asyncio.to_thread"]
)
@pytest.mark.parametrize("target", [*(f"{k}.{n}" for k, n in HANDED), "eval", "exec"])
def test_a_call_that_is_handed_on_to_run_later_is_flagged_too(tmp_path, how, target):
    given = (
        f"target={target}, args=(command,)" if how != "asyncio.to_thread" else f"{target}, command"
    )
    code = tool(f"return {how}({given})", head=f"import {how.split('.')[0]}\n")
    data = scanned(tmp_path, {"a.py": code})
    assert [f["severity"] for f in data["flags"]] == ["red"]


@pytest.mark.parametrize("shell", flow.SHELLS)
@pytest.mark.parametrize("ext", ["py", "ts"])
def test_each_shell_in_the_table_is_known_when_a_program_is_started(tmp_path, shell, ext):
    flag = {"cmd": "/c", "powershell": "-Command", "pwsh": "-Command"}.get(shell, "-c")
    old, new = '"bash", "-c"' if ext == "py" else '"bash", ["-c"', f'"{shell}", "{flag}"'
    table, name = (CALLS, "run") if ext == "py" else (JS_CALLS, "spawn")
    text = table["STARTS", "subprocess" if ext == "py" else "child_process", name]
    assert old in text
    text = text.replace(old, new if ext == "py" else new.replace(', "', ', ["'))
    data = scanned(tmp_path, {f"a.{ext}": text})
    assert [(f["rule"], f["severity"]) for f in data["flags"]] == [("argument-in-shell", "red")]


@pytest.mark.parametrize("name", list(SHAPES))
def test_red_is_one_narrow_form_and_honest_code_is_never_red(tmp_path, name):
    want, code = SHAPES[name]
    found = steps.find(build(tmp_path, {"a" + name[-3:]: code}))
    if name.startswith("match ") and sys.version_info < (3, 10):  # it parses with its own Python
        assert ["cannot parse it" in u.why for u in found.repo.unfinished()] == [True]
        return
    raised = [f for f in flags.find(found) if f.rule.startswith("argument-in")]
    assert (found.agents or found.plain_calls) and not found.repo.unfinished()
    said = {f.severity for f in raised}
    assert said <= {"orange"} if want == "honest" else said == {want}


def test_a_call_that_may_run_in_a_shell_says_that_it_cannot_tell(tmp_path):
    code = ARGUMENTS["percent"][1]
    code = code.replace('os.system("ls %s" % command)', "subprocess.run(command, **OPTS)")
    (flag,) = scanned(tmp_path, {"a.py": code})["flags"]
    assert flag["severity"] == "orange"
    assert flag["says"].endswith("the scan cannot tell whether this runs in a shell.")


def test_strict_passes_on_an_argument_that_something_checks(tmp_path, monkeypatch):
    monkeypatch.chdir(build(tmp_path, {"a.py": ARGUMENTS["startswith"][1]}))
    assert run_cli(monkeypatch, "scan", "--strict") == 0
    (tmp_path / "b.py").write_text(ARGUMENTS["percent"][1])
    assert run_cli(monkeypatch, "scan", "--strict") == 1


# A name is printed when it has the form of a name.

NAMES = [
    *("Desk", "Order desk", "billing_agent", "get-weather", "lookUpOrder", "HTTPServer", "gpt-5.2"),
    *("search_v2", "Réservations", "client.tools.search", "OAuthTokenRefresher", "a", "step 12"),
]
NO_NAMES = [
    *("", " ", "a" * 21, "word " * 14, "x9f3k", "2026123101", "a(b)", "a:b", "ls | sh"),
    *("AKIA" + "QWERTYUIOPASDFGH", "sk_" + "test_" + "abcdefghijklmnop", "hf_" + "a" * 15),
]


def test_a_name_is_printed_when_it_has_the_form_of_one_and_nothing_else_is():
    assert [n for n in NAMES if keys.shown(n) != n] == []
    assert [n for n in NO_NAMES if keys.shown(n) != keys.HIDDEN] == []


def test_a_path_is_printed_part_by_part():
    for path in ("app/(chat)/[id]/route.ts", "src/e2e/desk_v2.py", "runs/20261231/a.py", "a+b.py"):
        assert keys.place(path) == path
    assert keys.place(f"src/x{KEY}/desk.py") == f"src/{keys.HIDDEN}/desk.py"


LETTERS = string.ascii_letters
MIX, HEX, CAPITALS = LETTERS + string.digits, "0123456789abcdef", string.ascii_uppercase + "234567"
KINDS = {  # as each vendor makes them: what stands before, of which characters, how many
    "OpenAI": ("sk-" + "proj-", MIX + "-_", 48),
    "Anthropic": ("sk-" + "ant-api03-", MIX + "-_", 93),
    "GitHub": ("ghp" + "_", MIX, 36),
    "GitLab": ("glpat" + "-", MIX + "-_", 20),
    "Slack": ("xoxb" + "-", MIX, 24),
    "AWS id": ("AKIA", CAPITALS, 16),
    "AWS secret": ("", MIX + "+/", 40),
    "Google": ("AIza", MIX + "-_", 35),
    "Hugging Face, letters alone": ("hf" + "_", LETTERS, 34),
    "Groq": ("gsk" + "_", MIX, 52),
    "Stripe": ("sk_" + "live_", MIX, 24),
    "Stripe webhook": ("whsec" + "_", MIX, 32),
    "npm": ("npm" + "_", MIX, 36),
    "Mistral": ("", MIX, 32),
    "Cohere": ("", MIX, 40),
    "Azure": ("", HEX, 32),
}


@pytest.mark.parametrize("kind", list(KINDS))
def test_fewer_than_1_random_key_in_1000_of_each_kind_has_the_form_of_a_name(kind):
    start, of, length = KINDS[kind]
    rng = random.Random(kind)
    made = (start + "".join(rng.choices(of, k=length)) for _ in range(20_000))
    assert sum(keys.shown(key) != keys.HIDDEN for key in made) < 20


STRIPE = "sk_" + "live_" + KEY[-24:]
HIDES = {
    "an agent's name": f"Agent(name='desk {KEY} two', tools=[])\n",
    "a tool's name": f"@function_tool(name_override='{STRIPE}')\ndef act(q: str): return q\n"
    "Agent(name='P', tools=[act])\n",
    "a variable": f"{STRIPE} = [search]\nhand({STRIPE})\nAgent(name='P', tools={STRIPE})\n",
    "a function in a reason": f"Agent(name='P', tools=[{STRIPE}()])\n",
    "a module": f"from {STRIPE} import kit\nAgent(name='P', tools=[kit])\n",
    "a fallback": f"import os\nk = os.getenv('OPENAI_API_KEY', '{KEY}')\n",
    "a cloud key": f"KEY = '{AWS}'\n",
    "a key file": f"K = '''{PEM}'''\n",
}


@pytest.mark.parametrize("name", list(HIDES))
@pytest.mark.parametrize("how", [[], ["--json"], ["--strict"]], ids=str)
def test_no_part_of_a_key_is_printed(tmp_path, monkeypatch, capsys, name, how):
    folder = f"x{STRIPE}/desk.py"
    monkeypatch.chdir(build(tmp_path, {"a.py": AGENTS + HIDES[name], folder: AGENTS + DESK}))
    run_cli(monkeypatch, "scan", *how)
    said = capsys.readouterr()
    text = "".join((said.out + said.err).split())
    for secret in (KEY, STRIPE, AWS, PEM.split("\n")[1]):
        parts = [secret[i : i + 8] for i in range(8, len(secret) - 8)]
        assert not [p for p in parts if p in text]
    assert "".join(keys.HIDDEN.split()) in text


MIXED = "a8f2k9d3m7q1x5z0b4n6"
NO_SECRET = [
    f"api_key_{word} = '{MIXED}'" for word in ("id", "ref", "hash", "sha256", "name", "path", "url")
]


@pytest.mark.parametrize("line", [*NO_SECRET, "api_key = '3f2b8c1e-7d4a-4e9b-a1c6-5f0d9e8b7a63'"])
def test_an_id_a_digest_and_where_a_key_is_kept_are_no_secret(tmp_path, line):
    assert scanned(tmp_path, {"a.py": AGENTS + DESK + line + "\n"})["flags"] == []


def test_a_key_in_a_file_that_uses_an_agent_library_is_flagged_with_no_agent_there(tmp_path):
    data = scanned(tmp_path, {"a.py": f"from agents import Agent\nk = '{KEY}'\n"})
    assert [(f["rule"], f["line"]) for f in data["flags"]] == [("secret-in-code", 2)]


# One bad file is one line.

BAD = {
    "syntax": b"from agents import Agent\ndef (:\n",
    "bytes": b"from agents import Agent\n\xff\xfe\x00\x81\n",
    "a zero byte": b"from agents import Agent\nx = 1\x00\n",
    "utf-16": "from agents import Agent\nx = 1\n".encode("utf-16"),
    "brackets": b"from agents import Agent\nx = " + b"(" * 5000 + b")" * 5000 + b"\n",
    "dots": b"from agents import Agent\nx = a" + b".b" * 60_000 + b"\n",
    "a long number": b"from agents import Agent\nx = " + b"9" * 6000 + b"\n",
    "an unknown encoding": b"# -*- coding: nosuch -*-\nfrom agents import Agent\n",
    "half a character": b"from agents import Agent\nx = '\\ud800'\nAgent(name=x, tools=[])\n",
}


@pytest.mark.parametrize("name", list(BAD))
@pytest.mark.parametrize("ext", ["py", "ts"])
def test_a_file_that_cannot_be_read_is_at_most_one_line_and_the_rest_is_scanned(
    tmp_path, monkeypatch, capsys, name, ext
):
    monkeypatch.chdir(build(tmp_path, {"a.py": AGENTS + DESK, "z.py": AGENTS + DESK}))
    (tmp_path / f"bad.{ext}").write_bytes(BAD[name])
    assert run_cli(monkeypatch, "scan", "--json") == 0
    data = json.loads(capsys.readouterr().out)
    assert {"a.py", "z.py"} <= {a["file"] for a in data["agents"]}
    assert len([u for u in data["unread"] if u["file"] == f"bad.{ext}"]) <= 1


@pytest.mark.parametrize("where", ["find", "flags"])
def test_an_error_no_one_foresaw_is_one_line_about_its_file(tmp_path, monkeypatch, where):
    owner, name = (steps._PyAgents, "_call") if where == "find" else (flags, "_python_flags")
    real = getattr(owner, name)

    def breaks(*given):
        module = given[0].module if where == "find" else given[1]
        if module.rel == "bad.py":
            raise ZeroDivisionError("a slip in the scan itself")
        return real(*given)

    monkeypatch.setattr(owner, name, breaks)
    data = scanned(tmp_path, {"bad.py": AGENTS + DESK, "good.py": AGENTS + DESK})
    assert [u["file"] for u in data["unread"]] == ["bad.py"]
    assert [len(a["found"]) for a in data["agents"] if a["file"] == "good.py"] == [1]
