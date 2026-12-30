"""The scan's finder: the agents of each library and their tools, what it says it cannot read,
and that it runs nothing, sends nothing and stays bounded."""

from __future__ import annotations

import json
import os
import socket
import sys
import time
from pathlib import Path

import pytest

from evals_plus_plus import flags, screens, source, steps, suites
from evals_plus_plus.jstext import Script
from evals_plus_plus.look import Look, cells
from scan_fixtures import SHOP, TRIPWIRE, ts
from suite_fixtures import build
from test_engine import run_cli

LANGGRAPH = """\
from langchain_core.tools import tool
from langgraph.prebuilt import create_react_agent
from langchain_community.tools import DuckDuckGoSearchRun
from shop.more import extra, look_up

@tool
def refund(order_id: str) -> str:
    "Pays an order back."

@tool("find_order", description="Finds an order.")
def _find(order_id: str): ...

tools = [refund, _find, DuckDuckGoSearchRun(), look_up] + extra
support = create_react_agent("openai:gpt-5", tools)
"""
MORE = """\
from langchain.tools import StructuredTool, tool

@tool
def look_up(word: str):
    "Looks a word up."

def _add(a: int, b: int):
    "Adds."

extra = [StructuredTool.from_function(func=_add, name="adder")]
"""
GRAPH = """\
from langgraph.graph import StateGraph
from langgraph.prebuilt import ToolNode
from langchain_core.tools import tool

@tool
def refund(order_id: str) -> str:
    "Pays an order back."

def billing_graph(llm):
    tools = [refund]
    llm_with_tools = llm.bind_tools(tools)
    graph = StateGraph(dict)
    graph.add_node("tools", ToolNode(tools))
"""
EXECUTOR = """\
from langchain.agents import AgentExecutor, create_tool_calling_agent
from langchain.tools import tool

@tool
def refund(order_id: str) -> str:
    "Pays an order back."

desk = create_tool_calling_agent(llm, [refund], prompt)
run = AgentExecutor(agent=desk, tools=[refund])
"""
OPENAI_AGENTS = """\
from agents import Agent, FunctionTool, WebSearchTool, function_tool

@function_tool
def charge(order: str):
    "Charges an order."

@function_tool(name_override="look")
def look_up(order: str):
    "Looks an order up."

billing = Agent(name="Billing", tools=[charge])
triage = Agent[dict](
    name="Triage",
    tools=[look_up, WebSearchTool(), FunctionTool(name="raw", description="x"),
           billing.as_tool(tool_name="ask_billing", tool_description="Asks billing.")],
    handoffs=[billing],
)
spanish = triage.clone(name="Spanish")
"""
PYDANTIC = """\
from pydantic_ai import Agent, FunctionToolset, RunContext, Tool, WebSearchTool

dice = FunctionToolset()

@dice.tool
def roll() -> int:
    "Rolls."

def coin() -> str:
    "Flips."

bank = Agent("openai:gpt-5", toolsets=[dice], tools=[coin, Tool(coin, name="coin_2")],
             builtin_tools=[WebSearchTool()])

@bank.tool
async def balance(ctx: RunContext[int], pending: bool) -> float:
    "The balance."

@bank.tool_plain(name="rate")
def _rate() -> float:
    "The rate."
"""
CREWAI = """\
from crewai import Agent
from crewai.project import CrewBase, agent
from crewai.tools import BaseTool, tool
from crewai_tools import SerperDevTool

class Weather(BaseTool):
    name: str = "weather_now"
    description: str = "The weather."

    def _run(self, city):
        return city

@tool("Order finder")
def find(order: str) -> str:
    "Finds an order."

@CrewBase
class Desk:
    @agent
    def researcher(self) -> Agent:
        return Agent(config=self.agents_config["researcher"],
                     tools=[SerperDevTool(), Weather(), find])

    @agent
    def writer(self):
        return Agent(role="Senior Writer", goal="g", backstory="b")
"""
OPENAI_SDK = """\
import openai
from pydantic import BaseModel

class Weather(BaseModel):
    "The weather."
    city: str

FIND = {"type": "function", "name": "find_order", "description": "Finds.", "parameters": {}}
TOOLS = [
    {"type": "function", "function": {"name": "refund", "description": "Pays.", "parameters": {}}},
    openai.pydantic_function_tool(Weather, name="weather"),
    {"type": "web_search"},
]
TOOLS.append(FIND)

def solve(client, messages):
    for _ in range(5):
        r = client.chat.completions.create(model="m", messages=messages, tools=TOOLS)
    return client.chat.completions.create(model="m", messages=messages)

def summarise(client, text):
    return client.chat.completions.create(model="m", messages=[text])
"""
ANTHROPIC = """\
import anthropic

class Desk:
    def __init__(self):
        self.client = anthropic.Anthropic()
        self.tools = [
            {"name": "get_weather", "description": "x", "input_schema": {}},
            {"type": "web_search_20250305", "name": "web_search"},
        ]

    def weather_desk(self, messages):
        options = {"model": "m", "max_tokens": 9, "messages": messages}
        options["tools"] = self.tools
        return self.client.messages.create(**options)
"""
VERCEL = """\
import { streamText, tool, ToolLoopAgent as Loop } from "ai";
import { shared } from "@/lib/tools";
import * as more from "ai";
export async function POST(req: Request) {
  const { messages } = await req.json();
  return streamText({
    model, messages,
    tools: {
      weather: tool({ description: "It's the {weather}", execute: async ({ city }) => city }),
      search: openai.tools.webSearch({}), // not: ghost: tool({})
      ...shared,
    },
  });
}
export const planner = new Loop({ model, tools: { plan: tool({ description: "p" }) } });
export const title = (t: string) => more.generateText({ model, prompt: t });
"""
VERCEL_LIB = """\
import { tool } from "ai";
export const shared = {
  alpha: tool({ description: `a`, execute }),
  "beta-2": beta,
} satisfies ToolSet;
"""
JS_AGENTS = """\
const { Agent, tool, webSearchTool } = require("@openai/agents");
const getWeather = tool({
  name: "get_weather", description: "x", parameters: z.object({}),
  async execute({ city }) { return city; },
});
const helper = new Agent({ name: "Helper", tools: [getWeather, webSearchTool()] });
const desk = Agent.create({
  name: "Desk", handoffs: [helper],
  tools: [helper.asTool({ toolName: "ask_helper", toolDescription: "x" })],
});
"""
WANT = {
    "langgraph": (
        {"shop/support.py": LANGGRAPH, "shop/more.py": MORE},
        [
            (
                "support",
                "LangChain",
                ["refund", "find_order", "DuckDuckGoSearchRun", "look_up", "adder"],
            )
        ],
    ),
    "a hand-made graph": ({"g.py": GRAPH}, [("billing_graph", "LangChain", ["refund"])]),
    "an executor": ({"e.py": EXECUTOR}, [("desk", "LangChain", ["refund"])]),
    "openai agents": (
        {"desk.py": OPENAI_AGENTS},
        [
            ("Billing", "OpenAI Agents", ["charge"]),
            ("Triage", "OpenAI Agents", ["look", "web_search", "raw", "ask_billing"]),
            ("Spanish", "OpenAI Agents", ["look", "web_search", "raw", "ask_billing"]),
        ],
    ),
    "pydantic-ai": (
        {"bank.py": PYDANTIC},
        [("bank", "pydantic-ai", ["coin", "coin_2", "web_search", "roll", "balance", "rate"])],
    ),
    "crewai": (
        {"crew.py": CREWAI},
        [
            ("researcher", "CrewAI", ["SerperDevTool", "weather_now", "Order finder"]),
            ("Senior Writer", "CrewAI", []),
        ],
    ),
    "openai sdk": (
        {"loop.py": OPENAI_SDK},
        [("solve", "OpenAI SDK", ["refund", "weather", "web_search", "find_order"])],
    ),
    "anthropic sdk": (
        {"desk.py": ANTHROPIC},
        [("weather_desk", "Anthropic SDK", ["get_weather", "web_search"])],
    ),
    "vercel ai sdk": (
        {"web/app/api/chat/route.ts": VERCEL, "web/lib/tools.ts": VERCEL_LIB},
        [
            ("chat", "Vercel AI SDK", ["weather", "search", "alpha", "beta-2"]),
            ("planner", "Vercel AI SDK", ["plan"]),
        ],
    ),
    "openai agents in javascript": (
        {"desk.js": JS_AGENTS},
        [
            ("Helper", "OpenAI Agents", ["get_weather", "web_search"]),
            ("Desk", "OpenAI Agents", ["ask_helper"]),
        ],
    ),
}


@pytest.mark.parametrize("name", list(WANT))
def test_each_library_s_agents_and_tools_are_read(tmp_path, name):
    files, want = WANT[name]
    found = steps.find(build(tmp_path, files))
    assert [(a.name, a.library, [t.name for t in a.tools]) for a in found.agents] == want
    assert [u for a in found.agents for u in a.unread] == [] and found.unread == []


def test_each_tool_and_agent_has_the_line_it_is_made_on(tmp_path):
    found = steps.find(build(tmp_path, {"desk.py": OPENAI_AGENTS}))
    lines = OPENAI_AGENTS.splitlines()
    billing, triage, _ = found.agents
    assert "billing = Agent(" in lines[billing.line - 1]
    assert "def charge" in lines[billing.tools[0].line - 1]
    assert "def look_up" in lines[triage.tools[0].line - 1]
    assert "as_tool" in lines[triage.tools[3].line - 1]
    assert triage.handoffs == ["Billing"]


def test_openai_agents_tool_decorator_has_two_names(tmp_path):
    text = (
        "from agents import Agent\nfrom agents.decorators import tool\n\n@tool\ndef act():\n"
        "    'Acts.'\n\n@tool(name_override='pay', description_override='Pays.')\n"
        "def _pay(): ...\n\n"
        "Agent(name='A', tools=[act, _pay])\n"
    )
    (agent,) = steps.find(build(tmp_path, {"desk.py": text})).agents
    assert [(t.name, t.described) for t in agent.tools] == [("act", True), ("pay", True)]
    assert agent.unread == []


def test_a_model_call_with_no_tools_is_named_apart_and_not_an_agent(tmp_path):
    found = steps.find(build(tmp_path, {"loop.py": OPENAI_SDK}))
    line = next(i for i, x in enumerate(OPENAI_SDK.splitlines(), 1) if "messages=[text]" in x)
    # The loop's own last call, made with no tools for the answer, is the same agent.
    assert [(c.file, c.line) for c in found.plain_calls] == [("loop.py", line)]


HEAD = "from agents import Agent, function_tool\n\n@function_tool\ndef act():\n    'Acts.'\n\n"
CANNOT = {
    "a list from a call": ("Agent(name='A', tools=load_tools())", 0, "a call to load_tools()"),
    "one tool from a call": ("Agent(name='A', tools=[act, make('x')])", 1, "a call to make()"),
    "built in a comprehension": (
        "Agent(name='A', tools=[act, *[wrap(f) for f in fns]])",
        1,
        "the list is built at run time",
    ),
    "an argument": ("def f(more):\n    Agent(name='A', tools=[act, *more])", 1, "handed in"),
    "a loop's": ("for t in some:\n    Agent(name='A', tools=[act, t])", 1, "set at run time"),
    "set twice": (
        "ts = [act]\nif x:\n    ts = other(1)\nAgent(name='A', tools=ts)",
        0,
        "ts is set in 2 places",
    ),
    "not found": ("Agent(name='A', tools=[act] + missing)", 1, "where missing is set"),
    "from another library": (
        "from kit import ready\nAgent(name='A', tools=ready)",
        0,
        "ready comes from kit, outside this repo",
    ),
    "a name made at run time": (
        "Agent(name='A', tools=[function_tool(act, name_override=f'a_{n}')])",
        0,
        "a tool's name is made at run time",
    ),
    "a registry": (
        "REG = [act]\ndef register(fn):\n    REG.append(fn)\nAgent(name='A', tools=REG)",
        1,
        "fn is handed in as an argument",
    ),
    "spread arguments": ("Agent(name='A', **options)", 0, "its arguments come from **options"),
    "an mcp server": (
        "async def f():\n    async with MCPServerStdio(params={}) as s:\n"
        "        Agent(name='A', tools=[act], mcp_servers=[s])",
        1,
        "an MCP server's tools",
    ),
    "a hosted mcp tool": (
        "from agents import HostedMCPTool\nAgent(name='A', tools=[HostedMCPTool(tool_config={})])",
        0,
        "an MCP server's tools",
    ),
}


@pytest.mark.parametrize("name", list(CANNOT))
def test_what_cannot_be_read_is_said_with_its_line_and_makes_the_count_a_floor(
    tmp_path, monkeypatch, capsys, name
):
    made, tools, why = CANNOT[name]
    monkeypatch.chdir(build(tmp_path, {"desk.py": HEAD + made + "\n"}))
    (agent,) = steps.find(tmp_path).agents
    assert len(agent.tools) == tools
    (unread,) = agent.unread
    assert why in unread.why and unread.file == "desk.py"
    assert HEAD.count("\n") < unread.line <= (HEAD + made).count("\n") + 1
    assert run_cli(monkeypatch, "scan") == 0
    out = capsys.readouterr().out
    assert f"at least {tools} tool" in out
    assert f"cannot read desk.py:{unread.line}: {unread.why}" in out
    assert run_cli(monkeypatch, "scan", "--json") == 0
    data = json.loads(capsys.readouterr().out)["agents"][0]
    assert (data["tool_count"], data["at_least"]) == (tools, True)
    assert data["cannot_read"] == [
        {"file": "desk.py", "line": unread.line, "why": unread.why},
    ]


OTHER_CANNOT = {
    "langchain-mcp": (
        "from langgraph.prebuilt import create_react_agent\n"
        "from langchain_mcp_adapters.client import MultiServerMCPClient\n"
        "async def desk():\n    client = MultiServerMCPClient({})\n"
        "    found = await client.get_tools()\n    return create_react_agent('m', found)\n",
        "an MCP server's tools",
    ),
    "anthropic-mcp": (
        "import anthropic\nanthropic.Anthropic().beta.messages.create(model='m', max_tokens=9,\n"
        "    messages=[], mcp_servers=[{'type': 'url', 'url': 'x', 'name': 'y'}])\n",
        "an MCP server's tools",
    ),
    "openai-mcp": (
        "import openai\nopenai.OpenAI().responses.create(model='m', input='x',\n"
        "    tools=[{'type': 'mcp', 'server_label': 'x'}])\n",
        "an MCP server's tools",
    ),
    "crewai-delegation": (
        "from crewai import Agent\nAgent(role='Lead', goal='g', allow_delegation=True)\n",
        "allow_delegation adds tools",
    ),
    "middleware": (
        "from langchain.agents import create_agent\n"
        "from langchain.agents.middleware import PIIMiddleware, TodoListMiddleware\n"
        "create_agent('m', [], middleware=[PIIMiddleware('x'), TodoListMiddleware()])\n",
        "the middleware TodoListMiddleware may add tools of its own",
    ),
    "capability": (
        "from pydantic_ai import Agent\nfrom pydantic_ai.capabilities import MCP, Thinking\n"
        "desk = Agent('m', capabilities=[Thinking(), MCP('x')])\n",
        "the capability MCP may add tools of its own",
    ),
}


@pytest.mark.parametrize("name", list(OTHER_CANNOT))
def test_a_library_s_own_ways_to_add_tools_at_run_time_are_said(tmp_path, name):
    text, why = OTHER_CANNOT[name]
    (agent,) = steps.find(build(tmp_path, {"desk.py": text})).agents
    assert agent.tools == [] and [why in u.why for u in agent.unread] == [True]


JS_CANNOT = {
    "an mcp client": (
        'import { createMCPClient } from "@ai-sdk/mcp";\nconst mcp = await createMCPClient({});\n'
        "const found = await mcp.tools();",
        "...found",
        "an MCP server's tools",
    ),
    "a call": ("", "...makeTools(session)", "the list comes from a call to makeTools()"),
    "a computed key": ("", "[name]: tool({ description: 'x' })", "a tool's name is made at run"),
    "a name from a package": (
        'import { kit } from "@acme/kit";',
        "...kit",
        "kit comes from @acme/kit",
    ),
}


@pytest.mark.parametrize("name", list(JS_CANNOT))
def test_what_cannot_be_read_in_typescript_is_said(tmp_path, name):
    head, part, why = JS_CANNOT[name]
    text = ts("execute: async () => 1", head).replace("tools: {\n", "tools: {\n" + part + ",\n")
    (agent,) = steps.find(build(tmp_path, {"a.ts": text})).agents
    assert [t.name for t in agent.tools] == ["act"]
    (unread,) = agent.unread
    assert why in unread.why and 1 <= unread.line <= text.count("\n")


def test_a_wrapper_around_the_api_is_said_and_is_no_agent(tmp_path):
    text = "import openai\ndef ask(client, **kw):\n    return client.responses.create(**kw)\n"
    found = steps.find(build(tmp_path, {"llm.py": text}))
    assert found.agents == []
    (unread,) = found.unread
    assert (unread.line, unread.why) == (3, "a model call takes its arguments from **kw")


def test_another_api_s_messages_create_is_not_a_model_call(tmp_path):
    text = (
        "from twilio.rest import Client\nClient().messages.create(body='hi', to='1', from_='2')\n"
    )
    found = steps.find(build(tmp_path, {"sms.py": text}))
    assert (found.agents, found.plain_calls, found.unread) == ([], [], [])


def test_the_repo_s_own_agents_folder_is_not_taken_for_the_library(tmp_path):
    files = {
        "agents/__init__.py": "class Agent:\n    def __init__(self, **kw): ...\n",
        "main.py": "from agents import Agent\nAgent(name='Mine', tools=[])\n",
    }
    assert steps.find(build(tmp_path, files)).agents == []


def test_a_file_that_cannot_be_parsed_is_one_line_and_the_rest_is_read(
    tmp_path, monkeypatch, capsys
):
    files = {
        "bad.py": "import openai\ndef (:\n",
        "null.py": "import openai\n\0\n",
        "deep.py": "import openai\nx = " + "(" * 400 + ")" * 400 + "\n",
        "odd.ts": 'import { tool } from "ai";\nconst x = {{{;\n',
        "desk.py": OPENAI_AGENTS,
    }
    monkeypatch.chdir(build(tmp_path, files))
    assert run_cli(monkeypatch, "scan", "--json") == 0
    captured = capsys.readouterr()
    data = json.loads(captured.out)
    assert captured.err == ""
    assert sorted(u["file"] for u in data["cannot_read"]) == [
        "bad.py",
        "deep.py",
        "null.py",
        "odd.ts",
    ]
    bad = next(u for u in data["cannot_read"] if u["file"] == "bad.py")
    assert bad["line"] == 2 and bad["why"].startswith(f"Python {source.PYTHON} cannot parse it: ")
    assert len(data["agents"]) == 3
    assert run_cli(monkeypatch, "scan") == 0
    out = capsys.readouterr().out
    assert "Traceback" not in out and out.count("bad.py") == 1


def test_libraries_the_scan_does_not_read_are_named(tmp_path):
    files = {
        "a.py": "from smolagents import CodeAgent\n",
        "b.py": "import os\nfrom google.adk.agents import Agent\n",
        "c.ts": 'import OpenAI from "openai";\n',
        "d.py": "import smolagents\n# from autogen import x\n",
    }
    found = steps.find(build(tmp_path, files))
    assert [(o.why, o.file, o.line) for o in found.others] == [
        ("smolagents", "a.py", 1),
        ("Google ADK", "b.py", 2),
        ("the OpenAI SDK in JavaScript or TypeScript", "c.ts", 1),
    ]


def test_test_files_and_installed_code_are_left_out_and_tests_are_counted(tmp_path):
    files = {
        "desk.py": OPENAI_AGENTS,
        "tests/test_desk.py": OPENAI_AGENTS,
        "src/desk.test.ts": ts("execute: async () => 1"),
        "node_modules/x/a.ts": ts("execute: async () => 1"),
        ".venv/lib/a.py": OPENAI_AGENTS,
        "types.d.ts": 'import { tool } from "ai";\n',
        "book.ipynb": "{}",
    }
    found = steps.find(build(tmp_path, files))
    assert {a.file for a in found.agents} == {"desk.py"}
    assert (found.counts["tests"], found.counts["notebooks"]) == (2, 1)


def test_the_scan_runs_nothing_imports_nothing_reads_no_key_file_writes_nothing_and_sends_nothing(
    tmp_path, monkeypatch, capsys
):
    files = {k: TRIPWIRE + v for k, v in {"desk.py": OPENAI_AGENTS, "crew.py": CREWAI}.items()}
    files[".env"] = "OPENAI_API_KEY=not-a-real-key\n"
    files["prod.env"] = files[".env"]
    files["package.json"] = '{"scripts": {"test": "touch RAN"}}'
    work = build(tmp_path, files)
    monkeypatch.chdir(work)
    before, modules = sorted(p.name for p in work.rglob("*")), set(sys.modules)
    read = []
    real = suites._read
    monkeypatch.setattr(suites, "_read", lambda p: read.append(p.name) or real(p))

    def no(*args, **kwargs):
        raise AssertionError("the scan opened a socket or started a program")

    monkeypatch.setattr(socket, "socket", no)
    monkeypatch.setattr("subprocess.Popen", no)
    assert run_cli(monkeypatch, "scan") == 0
    assert capsys.readouterr().out.endswith("Evals++ sent nothing.\n")
    assert sorted(p.name for p in work.rglob("*")) == before
    assert not {"desk", "crew", "agents", "crewai"} & (set(sys.modules) - modules)
    assert "desk.py" in read and not [n for n in read if n.endswith(".env")]


def test_a_big_repo_is_bounded_and_says_where_it_stopped(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(suites, "MAX_FILES", 30)
    monkeypatch.setattr("evals_plus_plus.flags.MAX_FILES", 30)
    monkeypatch.setattr(steps, "MAX_PARSED", 10)
    monkeypatch.chdir(build(tmp_path, {f"d{i:03}.py": OPENAI_AGENTS for i in range(40)}))
    began = time.monotonic()
    assert run_cli(monkeypatch, "scan") == 0
    assert time.monotonic() - began < 10
    out = capsys.readouterr().out
    assert "AGENTS (30)" in out  # three in each of the ten files read
    assert "Stopped at 30 files: the rest is not read." in out
    assert "20 more files that may hold an agent not read: too many for one scan." in out


def test_a_large_typescript_file_takes_time_in_step_with_its_size(tmp_path):
    one = (
        '  t%d: tool({ description: "d", execute: async ({ a }) => '
        "{ const q = `x ${a}`; return go(q, [a / 2]); } }),\n"
    )
    text = 'import { generateText, tool } from "ai";\nexport const tools = {\n'
    text += "".join(one % i for i in range(3000)) + f"/*{'x ' * 100_000}*/\n}};\n"
    text += "export const desk = () => generateText({ model, tools });\n"
    build(tmp_path, {"desk.ts": text})
    began = time.monotonic()
    found = steps.find(tmp_path)
    flags.find(found)
    assert time.monotonic() - began < 15  # under a second; minutes when each tool reads it all
    assert len(found.agents[0].tools) == 3000


def test_a_name_set_with_no_semicolon_does_not_hide_the_next_one():
    script = Script("a.ts", "let first: Foo\nconst second = [1]\nconst { third }: Bar = go()\n")
    end = len(script.mask) - 1
    assert script.declared("first", end) == []
    assert [script.text[a:b] for a, b in script.declared("second", end)] == ["[1]"]
    assert [a == b for a, b in script.declared("third", end)] == [True]


def test_a_file_over_1_mb_is_left_out_and_said(tmp_path, monkeypatch, capsys):
    big = OPENAI_AGENTS + "#" * suites.MAX_BYTES
    monkeypatch.chdir(build(tmp_path, {"big.py": big}))
    assert run_cli(monkeypatch, "scan", "--json") == 0
    data = json.loads(capsys.readouterr().out)
    assert data["agents"] == [] and data["left_out"]["over_1_mb"] == ["big.py"]


def test_a_pipe_and_a_file_that_cannot_be_opened_are_said_and_never_waited_on(tmp_path):
    build(tmp_path, {"desk.py": OPENAI_AGENTS, "shut.py": OPENAI_AGENTS})
    os.mkfifo(tmp_path / "pipe.py")
    (tmp_path / "shut.py").chmod(0)
    found = steps.find(tmp_path)
    assert len(found.agents) in (3, 6)  # root can open any file
    said = {u.file for u in found.unread if u.why == "the file could not be opened"}
    assert "pipe.py" in said and (len(found.agents) == 6 or "shut.py" in said)


def test_odd_encodings_are_read_or_said_and_python_s_own_warnings_are_not_printed(
    tmp_path, monkeypatch, capsys, recwarn
):
    desk = "from agents import Agent\nA = '\\d' is 'd'\nAgent(name='Desk', tools=[])\n"
    (tmp_path / "bom.py").write_bytes(b"\xef\xbb\xbf" + desk.encode())
    (tmp_path / "latin.py").write_bytes(b"# -*- coding: latin-1 -*-\n# caf\xe9\n" + desk.encode())
    (tmp_path / "wide.py").write_bytes(desk.encode("utf-16"))
    monkeypatch.chdir(tmp_path)
    assert run_cli(monkeypatch, "scan", "--json") == 0
    captured = capsys.readouterr()
    data = json.loads(captured.out)
    assert [a["file"] for a in data["agents"]] == ["bom.py", "latin.py"]
    assert [(u["file"], u["why"]) for u in data["cannot_read"]] == [
        ("wide.py", "it is not UTF-8 text")
    ]
    assert captured.err == "" and not [w for w in recwarn if w.category is SyntaxWarning]


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="any folder opens here")
def test_a_folder_that_cannot_be_opened_is_said(tmp_path):
    build(tmp_path, {"desk.py": OPENAI_AGENTS, "shut/desk.py": OPENAI_AGENTS})
    (tmp_path / "shut").chmod(0)
    try:
        found = steps.find(tmp_path)
    finally:
        (tmp_path / "shut").chmod(0o755)
    assert len(found.agents) == 3
    assert [(u.file, u.why) for u in found.unread] == [("shut/", "the folder could not be opened")]


def test_a_working_folder_that_is_gone_is_one_line_and_exit_2(tmp_path, monkeypatch, capsys):
    gone = tmp_path / "gone"
    gone.mkdir()
    monkeypatch.chdir(gone)
    gone.rmdir()
    assert run_cli(monkeypatch, "scan") == 2
    said = "✗ The folder evals++ scan would read is gone. Nothing ran."
    assert capsys.readouterr().err.startswith(said)


def test_an_empty_folder_says_no_agent_was_found(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert run_cli(monkeypatch, "scan", "--strict") == 0
    out = capsys.readouterr().out
    assert "0 agents" in out and "No agent found in the libraries this scan reads." in out


@pytest.mark.parametrize(
    ("args", "said"),
    [
        (("scan", "app/"), "evals++ scan does not take 'app/'."),
        (("scan", "--write"), "evals++ scan does not take '--write'."),
        (("run", "--strict"), "evals++ run does not take '--strict'."),
    ],
)
def test_anything_else_after_scan_is_one_line_and_exit_2(monkeypatch, capsys, args, said):
    assert run_cli(monkeypatch, *args) == 2
    assert capsys.readouterr().err.startswith(f"✗ {said} Nothing ran.\n")


def test_a_name_with_control_characters_reaches_no_terminal(tmp_path, monkeypatch, capsys):
    text = "from agents import Agent\nAgent(name='A\\x1b[31mred', tools=[])\n"
    monkeypatch.chdir(build(tmp_path, {"desk.py": text}))
    assert run_cli(monkeypatch, "scan") == 0
    assert "\x1b" not in capsys.readouterr().out


@pytest.mark.parametrize("width", [60, 80, 120])
def test_the_screen_fits_the_terminal_and_colour_adds_no_character(tmp_path, width):
    files = {**WANT["vercel ai sdk"][0], "desk.py": HEAD + "Agent(name='A', tools=load())\n"}
    files["bad.py"] = "import openai\ndef (:\n"
    files["s.py"] = "import smolagents\n"
    found = steps.find(build(tmp_path, files))
    data = flags.report(found, flags.find(found))
    plain = screens.scan(Look(fit=True, width=width), data)
    assert max(cells(line) for line in plain.splitlines()) <= width
    colour = screens.scan(Look(colour=True, fit=True, width=width), data)
    assert "\x1b[" in colour and screens.plain(colour) == plain
    ascii_only = screens.scan(Look(ascii=True, fit=True, width=width), data)
    assert all(ord(ch) < 128 for ch in ascii_only)


def test_javascript_is_read_past_strings_comments_templates_and_jsx():
    text = (
        "const re = /['\"{]/g; // it's {\n"
        "const a = `hello ${ name + `in ${b}` } }{`;\n"
        "const el = <p>Don't {x} </p>; /* } */\n"
        "const half = a / b / c;\n"
        "const o = { k: 'a, }b', 'q-r': [1, { z: 2 }], ...rest, async go(a) { return 1 } };\n"
    )
    script = Script("a.tsx", text)
    assert script.broken == 0 and len(script.mask) == len(text)
    keys, spreads = script.props(text.index("{ k:"))
    assert list(keys) == ["k", "q-r", "go"] and len(spreads) == 1
    assert Script("b.ts", "const x = {{{;").broken


def test_the_readme_s_example_is_what_the_scan_prints(tmp_path, monkeypatch, capsys):
    readme = (Path(__file__).resolve().parent.parent / "README.md").read_text()
    monkeypatch.chdir(build(tmp_path, {"app/desk.py": SHOP}))
    assert run_cli(monkeypatch, "scan") == 0
    assert "```text\n" + capsys.readouterr().out + "```\n" in readme
