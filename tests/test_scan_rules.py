"""The scan's rules, on shapes of code that no rule names: how long a file may take, when a count of
tools is exact, when an argument is red, what is never printed, and what one bad file does to the
rest."""

from __future__ import annotations

import json
import re
import sys
import time

import pytest

from evals_plus_plus import flags, keys, source, steps
from scan_fixtures import AWS, KEY, PEM
from scan_shapes import AGENTS, ARGUMENTS, DESK, JS_ARGUMENTS, TOOLS, VERCEL
from suite_fixtures import build
from test_engine import run_cli

SHAPES = {f"{name}.py": v for name, v in ARGUMENTS.items()}
SHAPES |= {f"{name}.ts": v for name, v in JS_ARGUMENTS.items()}


def scanned(folder, files) -> dict:
    found = steps.find(build(folder, files))
    return flags.report(found, flags.find(found))


# How long a file, and the scan, may take.

MANY = 12_000
HEAVY = {
    "ifs.py": AGENTS
    + "@function_tool\ndef act(q: str):\n    'Acts.'\n"
    + "".join(f"    if q == a{i}:\n        x{i} = q\n" for i in range(MANY))
    + "p = Agent(name='P', tools=[act])\n",
    "helpers.py": AGENTS
    + "".join(
        f"def h{i}(a, b):\n    h{i + 1}(a, b + a)\n    h{i + 1}(b, a)\n    h{i + 2}(a + b, a)\n"
        for i in range(MANY // 3)
    )
    + "@function_tool\ndef act(q: str):\n    'Acts.'\n    return h0(q, q)\n"
    + "p = Agent(name='P', tools=[act])\n",
    "clones.py": AGENTS
    + "a0 = Agent(name='P', tools=[])\n"
    + "".join(f"a{i + 1} = a{i}.clone(name='q')\n" for i in range(MANY)),
    "one list, many agents.py": AGENTS
    + "tools = []\n"
    + "".join(f"tools.append(t{i})\n" for i in range(800))
    + "Agent(name='P', tools=tools)\n" * 800,
    "braces.ts": VERCEL
    + "const tools = {};\n"
    + "{" * MANY
    + "generateText({ model, tools });\n" * MANY
    + "}" * MANY,
    "names.ts": VERCEL
    + "".join(f"const a{i} = a{i + 1};\n" for i in range(MANY))
    + "generateText({ model, tools: a0 });\n" * MANY,
    "templates.ts": VERCEL
    + "const t = tool({ execute: async ({ x }) => db.query("
    + "`select a from b ${db.query(" * MANY
    + "x"
    + ")}`" * MANY
    + ") });\ngenerateText({ model, tools: { t } });\n",
}


@pytest.mark.parametrize("name", list(HEAVY))
def test_a_file_that_takes_too_long_is_one_line_and_its_agents_say_at_least(
    tmp_path, monkeypatch, name
):
    monkeypatch.setattr(source, "FILE_SECONDS", 0.3)
    fine = AGENTS + DESK.replace("P", "Fine")
    began = time.process_time()
    data = scanned(tmp_path, {name: HEAVY[name], "z.py": fine})
    assert time.process_time() - began < 10  # under two on a laptop, and minutes with no limit
    said = [u for u in data["cannot_read"] if u["file"] == name]
    assert said == [{"file": name, "line": 1, "why": "too much to read in one file"}]
    exact = {a["name"]: not a["at_least"] for a in data["agents"]}
    assert exact.pop("Fine") and not any(exact.values())


def test_an_agent_whose_file_is_used_by_one_not_read_to_its_end_says_at_least(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(source, "FILE_SECONDS", 0.3)
    files = {"desk.py": AGENTS + DESK, "main.py": "from desk import p\n" + HEAVY["ifs.py"]}
    data = scanned(tmp_path, files)
    assert [a["at_least"] for a in data["agents"] if a["file"] == "desk.py"] == [True]


def test_a_scan_out_of_time_ends_and_says_so_for_every_file_and_agent(tmp_path, monkeypatch):
    monkeypatch.setattr(source, "FILE_SECONDS", 0.2)
    monkeypatch.setattr(source, "SCAN_SECONDS", 1)
    files = {f"a{i:02}.py": HEAVY["ifs.py"] for i in range(20)}
    began = time.process_time()
    data = scanned(tmp_path, {"a.py": AGENTS + DESK, **files})
    assert time.process_time() - began < 10
    assert all(a["at_least"] for a in data["agents"])
    *cut, rest = [u for u in data["cannot_read"] if "agent" not in u["why"]]
    assert {u["why"] for u in cut} <= {"too much to read in one file"}
    more = re.fullmatch(
        r"the scan was out of time before this file was read, and so were (\d+) more files",
        rest["why"],
    )
    assert len({u["file"] for u in cut}) + 1 + int(more.group(1)) >= len(files)


# A count is exact only when each use of the agent and of its list is understood.


@pytest.mark.parametrize("name", list(TOOLS))
def test_a_count_is_exact_only_when_every_use_is_understood(tmp_path, name):
    code, want, exact = TOOLS[name]
    files = code
    if isinstance(code, str):
        files = {"a.ts" if name.startswith(("ts ", "js ")) else "a.py": code}
    data = scanned(tmp_path, files)
    listed = {t["name"] for a in data["agents"] for t in a["tools"]}
    assert not set(want or []) - listed
    unread = [u for a in data["agents"] for u in a["cannot_read"]]
    unread += [u for u in data["cannot_read"] if "no agent was found" not in u["why"]]
    assert exact is None or bool(unread) is not exact
    assert all(a["at_least"] == bool(a["cannot_read"]) for a in data["agents"])


NO_AGENT = {
    "flow.py": "from crewai.flow.flow import Flow\nclass Desk(Flow):\n    pass\n",
    "graph.py": "from langgraph.graph import StateGraph\ng = StateGraph(dict)\n",
    "own.py": "import agents\nmake = agents.magic\n",
    "embed.ts": 'import { embed } from "ai";\nembed({ model, value });\n',
    "desk.ts": 'import { run } from "@openai/agents";\nrun(make(), "hi");\n',
}


@pytest.mark.parametrize("name", list(NO_AGENT))
def test_a_file_that_uses_an_agent_library_and_shows_no_agent_is_named_once(tmp_path, name):
    said = scanned(tmp_path, {name: NO_AGENT[name]})["cannot_read"]
    assert [(u["file"], u["line"]) for u in said] == [(name, 1)]
    assert said[0]["why"].startswith("imports ")
    assert said[0]["why"].endswith(", and no agent was found in a shape this reads")


def test_a_type_alone_is_no_use_of_a_library(tmp_path):
    code = 'import type { Tool } from "ai";\nexport const a: Tool = b;\n'
    assert scanned(tmp_path, {"a.ts": code})["cannot_read"] == []


def test_the_screen_puts_a_reason_many_files_share_on_one_row(tmp_path, monkeypatch, capsys):
    files = {f"f{i:02}.py": NO_AGENT["graph.py"] for i in range(30)}
    monkeypatch.chdir(build(tmp_path, {**files, "own.py": NO_AGENT["own.py"]}))
    assert run_cli(monkeypatch, "scan") == 0
    screen = " ".join(capsys.readouterr().out.split())
    assert "CANNOT READ (31) f00.py:1 and 29 more places: imports LangChain" in screen
    assert "own.py:1: imports OpenAI Agents" in screen
    assert "evals++ scan --json lists every place" in screen


# Red means that nothing checks it.


@pytest.mark.parametrize("name", list(SHAPES))
def test_an_argument_is_red_only_when_nothing_reads_it(tmp_path, name):
    want, code = SHAPES[name]
    found = steps.find(build(tmp_path, {"a" + name[-3:]: code}))
    if name.startswith("match ") and sys.version_info < (3, 10):  # it parses with its own Python
        assert ["cannot parse it" in u.why for u in found.repo.failed] == [True]
        return
    raised = [f for f in flags.find(found) if f.rule.startswith("argument-in")]
    assert (found.agents or found.plain_calls) and not found.repo.failed
    assert {f.severity for f in raised} == ({want} if want != "quiet" else set())
    if want == "orange" and name != "whole statement.py":
        assert all("a check is there, look whether it is enough" in f.says for f in raised)


def test_strict_passes_on_an_argument_that_something_checks(tmp_path, monkeypatch):
    monkeypatch.chdir(build(tmp_path, {"a.py": ARGUMENTS["startswith"][1]}))
    assert run_cli(monkeypatch, "scan", "--strict") == 0
    (tmp_path / "b.py").write_text(ARGUMENTS["percent"][1])
    assert run_cli(monkeypatch, "scan", "--strict") == 1


# Nothing like a key is printed, not even a part of one.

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
    assert len([u for u in data["cannot_read"] if u["file"] == f"bad.{ext}"]) <= 1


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
    assert [u["file"] for u in data["cannot_read"]] == ["bad.py"]
    good = [a for a in data["agents"] if a["file"] == "good.py"]
    assert [(len(a["tools"]), a["at_least"]) for a in good] == [(1, False)]
