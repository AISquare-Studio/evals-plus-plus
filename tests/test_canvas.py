"""The canvas: steps, levels A1 to A5, coverage, range and change, and `evals++ report`."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from evals_plus_plus import canvas, theme
from evals_plus_plus.canvas import build_canvas, case_range, draw, wilson
from evals_plus_plus.look import cells
from test_engine import run_cli, seeded_sample
from test_screens import SGR, look, tags

GOLDEN = Path(__file__).resolve().parent / "golden"
GOLDEN_JSON = GOLDEN / "canvas_fixture.json"
GOLDEN_SCREENS = GOLDEN / "canvas_screens.txt"
WHEN, BUILD = "2026-12-07T09:00:00+00:00", "2222222"
# Planted where a run file and a case file hold an agent's words: none may reach the canvas.
PLANTED = ("PLANTED-ANSWER-4242", "PLANTED-SEEN-1729", "PLANTED-ARG-0042", "PLANTED-INPUT-0099")
SHOP_TOOLS = {
    "refund": {"changes": True, "mock": {"status": "refunded"}},
    "create_ticket": {"changes": True, "real": "a test queue"},
    "lookup_order": {"changes": False},
}

# Spec section 5, key for key and in order.
SPEC = {
    "top": [
        "tool",
        "schema",
        "version",
        "generated_at",
        "repo",
        "build",
        "coverage",
        "levels_note",
        "agents",
        "next",
        "runs_read",
    ],
    "coverage": ["covered", "steps", "percent"],
    "agent": ["name", "wired", "level", "steps", "latest_run", "previous_run", "change"],
    "step": [
        "id",
        "kind",
        "name",
        "mode",
        "changes",
        "level",
        "why",
        "cases",
        "owners_missing",
        "latest",
        "previous",
        "change",
        "next",
    ],
    "step_run": ["run_id", "build", "passed_both", "failed_both", "flipped", "range"],
    "agent_run": ["run_id", "build", "cases", "passed_both", "failed_both", "flipped"],
    "change": ["passed_both", "improved", "regressed", "from_build", "to_build"],
    "step_next": ["text", "command"],
    "next": ["n", "text", "command"],
}


def make_folder(
    root: Path,
    tools: dict,
    cases: dict,
    runs: list | None = None,
    agents: list | None = None,
    command: list | None = None,
    name: str = "shoe-shop",
) -> Path:
    """A repo folder as Evals++ leaves it: the config, the cases, the result files and, when
    given, the analysis's agents list. `runs`: [(run_id, build, {case: (run 1, run 2, tools)})]."""
    folder = root / name
    (folder / "evals" / "cases").mkdir(parents=True)
    cfg = {"agent": {"command": command or ["python3", "agent.py"], "tools": tools}}
    (folder / "evals-plus-plus.json").write_text(json.dumps(cfg))
    for key, extra in cases.items():
        case = {"input": "PLANTED-INPUT-0099", "checks": [{"type": "contains", "value": "x"}]}
        (folder / "evals" / "cases" / f"{key}.json").write_text(json.dumps({**case, **extra}))
    for run_id, build, results in runs or []:
        write_run(folder, run_id, build, results)
    if agents is not None:
        rows = [{"kind": "agent", "name": n, "path": p} for n, p in agents]
        rows.append({"kind": "skill", "name": "refund-policy", "path": "skills/refund/SKILL.md"})
        data = {"version": 1, "endpoints": 3, "rows": rows}
        (folder / ".evals-plus-plus").mkdir(exist_ok=True)
        (folder / ".evals-plus-plus" / "agents.json").write_text(json.dumps(data))
    return folder


def write_run(folder: Path, run_id: str, build: str | None, results: dict) -> None:
    """A result file shaped as keep() writes it, its answers and seen text planted."""
    rows, verdicts = [], {}
    for key, (first, second, called) in results.items():
        for repeat, passed in enumerate((first, second)):
            if passed is None:
                continue
            check = {"type": "contains", "value": "x", "passed": passed}
            check["seen"] = "PLANTED-SEEN-1729"
            rows.append(
                {
                    "run_id": run_id,
                    "case_key": key,
                    "case_sha256": "0" * 64,
                    "repeat": repeat,
                    "trace_id": "1" * 32,
                    "span_id": "2" * 16,
                    "build": build,
                    "passed": passed,
                    "ms": 120,
                    "checks": [{"type": "agent_ran", "passed": True, "seen": "ok"}, check],
                    "tool_calls": [
                        {"name": t, "args": {"note": "PLANTED-ARG-0042"}, "mocked": False}
                        for t in called
                    ],
                    "output": "PLANTED-ANSWER-4242",
                }
            )
        if first is not None and second is not None:
            verdicts[key] = (
                "PASS" if first and second else "FAIL" if not (first or second) else "FLIP"
            )
    data = {
        "tool": "evals-plus-plus",
        "version": "0.2.0",
        "run_id": run_id,
        "build": build,
        "repeats": 2,
        "verdicts": verdicts,
        "broke_in_one_run": [],
        "tools": {"mocked": [], "real": {}},
        "results": rows,
        "sent": [],
    }
    runs = folder / ".evals-plus-plus" / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    (runs / f"{run_id}.json").write_text(json.dumps(data, indent=2))


P, F = True, False
RUN_1, RUN_2 = "20261205T100000-aaaaaa", "20261206T100000-bbbbbb"


def shop(root: Path) -> Path:
    """The golden fixture: a reply at A3, refund at A3, create_ticket at A4, lookup_order at
    A1, an agent found but not wired, and a break round whose drafts were not kept."""
    cases = {
        "angry-customer": {"owner": "support-team"},
        "order-status": {"owner": "web-team"},
        "refund-large": {},
        "refund-small": {"owner": "support-team"},
        "store-hours": {"owner": "web-team"},
    }
    drafts = ("20261204T090000-cccccc", "1111111", {"break-punts-01": (F, F, [])})
    first = {
        "angry-customer": (P, P, ["create_ticket"]),
        "order-status": (P, P, []),
        "refund-large": (P, P, ["refund"]),
        "refund-small": (F, F, ["refund"]),
        "store-hours": (P, F, []),
    }
    second = {
        "angry-customer": (P, P, ["create_ticket"]),
        "order-status": (P, P, []),
        "refund-large": (F, P, ["refund"]),
        "refund-small": (P, P, ["refund"]),
        "store-hours": (P, P, []),
    }
    runs = [drafts, (RUN_1, "1111111", first), (RUN_2, BUILD, second)]
    agents = [("shoe-shop-support", "agent.py"), ("billing-bot", "billing/agent.py")]
    return make_folder(root, SHOP_TOOLS, cases, runs, agents)


def seven(root: Path) -> Path:
    """Seven tools after one run: five reached, two not, so the boxes wrap to 3, 3 and 1."""
    tools = {f"tool_{i}": {"changes": False} for i in range(1, 8)}
    cases = {f"case-{i}": {} for i in range(1, 6)}
    first = {f"case-{i}": (P, i != 3, [f"tool_{i}"]) for i in range(1, 6)}
    return make_folder(root, tools, cases, [(RUN_1, "1111111", first)], name="seven-tools")


def shop_canvas(tmp_path: Path) -> dict:
    return build_canvas(shop(tmp_path), WHEN, BUILD)


def seven_canvas(tmp_path: Path) -> dict:
    return build_canvas(seven(tmp_path), WHEN, BUILD)


def step(c: dict, sid: str, agent: int = 0) -> dict:
    return next(s for s in c["agents"][agent]["steps"] if s["id"] == sid)


# ----- the canvas data ---------------------------------------------------------------------


def test_the_canvas_is_the_golden_fixture_byte_for_byte(tmp_path):
    assert json.dumps(shop_canvas(tmp_path), indent=2) + "\n" == GOLDEN_JSON.read_text()


def test_every_object_has_the_specs_keys_in_the_specs_order(tmp_path):
    c = shop_canvas(tmp_path)
    assert list(c) == SPEC["top"]
    assert list(c["coverage"]) == SPEC["coverage"]
    seen = set()
    for agent in c["agents"]:
        assert list(agent) == SPEC["agent"]
        for key, shape in (("latest_run", "agent_run"), ("previous_run", "agent_run")):
            if agent[key] is not None:
                assert list(agent[key]) == SPEC[shape]
                seen.add(shape)
        if agent["change"] is not None:
            assert list(agent["change"]) == SPEC["change"]
        for s in agent["steps"]:
            assert list(s) == SPEC["step"]
            for key in ("latest", "previous"):
                if s[key] is not None:
                    assert list(s[key]) == SPEC["step_run"]
                    seen.add("step_run")
            if s["change"] is not None:
                assert list(s["change"]) == SPEC["change"]
                seen.add("change")
            if s["next"] is not None:
                assert list(s["next"]) == SPEC["step_next"]
                seen.add("step_next")
    for item in c["next"]:
        assert list(item) == SPEC["next"]
    # Each nested shape was met at least once, so none of the checks above passed empty.
    assert seen == {"agent_run", "step_run", "change", "step_next"}
    assert (c["tool"], c["schema"], c["levels_note"]) == (
        "evals-plus-plus",
        1,
        "A1 to A5 are provisional.",
    )


def test_building_the_canvas_writes_nothing(tmp_path):
    folder = shop(tmp_path)
    before = {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}
    shop_canvas_again = build_canvas(folder, WHEN, BUILD)
    assert shop_canvas_again["runs_read"] == 3
    assert {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()} == before


def test_steps_are_the_reply_then_each_tool_in_the_lists_order(tmp_path):
    c = shop_canvas(tmp_path)
    assert [s["id"] for s in c["agents"][0]["steps"]] == [
        "reply",
        "tool:refund",
        "tool:create_ticket",
        "tool:lookup_order",
    ]
    reply = step(c, "reply")
    assert (reply["kind"], reply["name"], reply["mode"], reply["changes"]) == (
        "reply",
        "reply",
        None,
        None,
    )
    assert (step(c, "tool:refund")["mode"], step(c, "tool:refund")["changes"]) == ("mocked", True)
    assert step(c, "tool:create_ticket")["mode"] == "real"
    assert step(c, "tool:lookup_order")["changes"] is False


# ----- levels ------------------------------------------------------------------------------


def test_a1_no_saved_case_reaches_the_step(tmp_path):
    lookup = step(shop_canvas(tmp_path), "tool:lookup_order")
    assert (lookup["level"], lookup["cases"], lookup["why"]) == (
        "A1",
        0,
        "no case reaches lookup_order",
    )
    assert lookup["next"] == {
        "text": "Draft hard inputs that reach it",
        "command": "/evals++ break shoe-shop-support",
    }
    assert lookup["latest"] is None


def test_a2_one_saved_case_reaches_it_after_one_run(tmp_path):
    folder = make_folder(
        tmp_path,
        SHOP_TOOLS,
        {"refund-small": {}},
        [(RUN_1, "1", {"refund-small": (P, P, ["refund"])})],
    )
    refund = step(build_canvas(folder, WHEN, None), "tool:refund")
    assert (refund["level"], refund["why"]) == ("A2", "1 case, one run so far, 1 with no owner")
    assert refund["next"] == {
        "text": "Run the saved cases again to compare",
        "command": "/evals++ run",
    }


def test_a2_cases_not_run_yet_reach_only_the_reply(tmp_path):
    c = build_canvas(make_folder(tmp_path, SHOP_TOOLS, {"a": {}, "b": {}}), WHEN, None)
    reply = step(c, "reply")
    assert (reply["level"], reply["why"]) == ("A2", "2 cases, not run yet, 2 with no owner")
    assert reply["next"] == {"text": "Run the saved cases", "command": "/evals++ run"}
    assert [s["level"] for s in c["agents"][0]["steps"][1:]] == ["A1", "A1", "A1"]


def test_a3_results_in_two_runs_with_an_owner_missing(tmp_path):
    refund = step(shop_canvas(tmp_path), "tool:refund")
    assert (refund["level"], refund["cases"], refund["owners_missing"]) == ("A3", 2, 1)
    assert refund["why"] == "2 cases, 1 with no owner"
    assert refund["next"] == {"text": "Add an owner to each case on this step", "command": None}


def test_a3_when_a_case_on_the_step_did_not_run_in_its_latest_run(tmp_path):
    runs = [
        (RUN_1, "1", {"a": (P, P, ["refund"]), "b": (P, P, ["refund"])}),
        (RUN_2, "2", {"a": (P, P, ["refund"])}),
    ]
    folder = make_folder(tmp_path, SHOP_TOOLS, {"a": {"owner": "x"}, "b": {"owner": "y"}}, runs)
    refund = step(build_canvas(folder, WHEN, None), "tool:refund")
    assert (refund["level"], refund["why"]) == ("A3", "2 cases, 1 not in the latest run")
    assert refund["next"] == {
        "text": "Run the saved cases again so each one runs",
        "command": "/evals++ run",
    }


def test_a4_owners_on_every_case_and_every_case_in_the_latest_run(tmp_path):
    ticket = step(shop_canvas(tmp_path), "tool:create_ticket")
    assert (ticket["level"], ticket["why"], ticket["next"]) == (
        "A4",
        "1 case, each with an owner, all in the latest run",
        None,
    )


def test_a5_is_never_reached_even_with_every_step_kept(tmp_path):
    runs = [(r, "1", {"a": (P, P, ["refund"])}) for r in (RUN_1, RUN_2)]
    folder = make_folder(tmp_path, {"refund": SHOP_TOOLS["refund"]}, {"a": {"owner": "x"}}, runs)
    c = build_canvas(folder, WHEN, None)
    assert [s["level"] for s in c["agents"][0]["steps"]] == ["A4", "A4"]
    assert c["agents"][0]["level"] == "A4"
    levels = [a["level"] for a in c["agents"]] + [
        s["level"] for a in c["agents"] for s in a["steps"]
    ]
    assert "A5" not in levels
    assert canvas.A5_NOTE in draw(look(80), c)


def test_an_agents_level_is_its_lowest_steps_level(tmp_path):
    c = shop_canvas(tmp_path)
    assert [s["level"] for s in c["agents"][0]["steps"]] == ["A3", "A3", "A4", "A1"]
    assert c["agents"][0]["level"] == "A1"
    runs = [(r, "1", {"a": (P, P, ["refund"])}) for r in (RUN_1, RUN_2)]
    tools = {"refund": SHOP_TOOLS["refund"], "create_ticket": SHOP_TOOLS["create_ticket"]}
    folder = make_folder(tmp_path / "two", tools, {"a": {"owner": "x"}}, runs)
    agent = build_canvas(folder, WHEN, None)["agents"][0]
    assert [s["level"] for s in agent["steps"]] == ["A4", "A4", "A1"]
    assert agent["level"] == "A1"


def test_an_agent_found_but_not_wired_is_one_step_at_a1(tmp_path):
    c = shop_canvas(tmp_path)
    assert [(a["name"], a["wired"]) for a in c["agents"]] == [
        ("shoe-shop-support", True),
        ("billing-bot", False),
    ]
    billing = c["agents"][1]
    assert billing["level"] == "A1"
    assert [(s["id"], s["level"], s["cases"]) for s in billing["steps"]] == [("reply", "A1", 0)]
    assert billing["steps"][0]["next"] == {
        "text": "Wire it with a break round",
        "command": "/evals++ break billing-bot",
    }
    assert (billing["latest_run"], billing["previous_run"], billing["change"]) == (None,) * 3
    # Four steps of the wired agent and one for the agent not wired.
    assert c["coverage"] == {"covered": 3, "steps": 5, "percent": 60}


def test_the_wired_agent_is_the_saved_row_whose_path_the_command_names(tmp_path):
    agents = [("billing-bot", "billing/agent.py"), ("support", "app/agent.py")]
    folder = make_folder(tmp_path, {}, {}, agents=agents, command=["python3", "./app/agent.py"])
    names = [(a["name"], a["wired"]) for a in build_canvas(folder, WHEN, None)["agents"]]
    assert names == [("support", True), ("billing-bot", False)]


TWO_AGENTS = [("billing-bot", "billing/agent.py"), ("support", "app/agent.py")]


def wrapped(root: Path, wrapper: str, agents: list) -> Path:
    command = ["python3", "evals/target.py"]
    folder = make_folder(root, {}, {"a": {}}, agents=agents, command=command)
    (folder / "evals" / "target.py").write_text(wrapper)
    return folder


def wired_names(folder: Path) -> list:
    return [(a["name"], a["wired"]) for a in build_canvas(folder, WHEN, None)["agents"]]


@pytest.mark.parametrize(
    "wrapper",
    [
        "import sys\nfrom app.agent import respond\n",
        "import app.agent as shop\n",
        'import subprocess, sys\nsubprocess.run([sys.executable, "app/agent.py"])\n',
        'AGENT = ROOT / "../app/agent.py"\n',
        'agent = importlib.import_module("app.agent")\n',
    ],
)
def test_a_wrapper_that_names_a_saved_agent_makes_that_agent_the_wired_one(tmp_path, wrapper):
    folder = wrapped(tmp_path, wrapper, TWO_AGENTS)
    assert wired_names(folder) == [("support", True), ("billing-bot", False)]
    # The wired agent's reply and billing-bot's one step: the wired agent is not counted twice.
    assert build_canvas(folder, WHEN, None)["coverage"] == {"covered": 1, "steps": 2, "percent": 50}


def test_a_command_that_runs_a_saved_agent_as_a_module_names_it(tmp_path):
    command = ["python3", "-m", "app.agent"]
    folder = make_folder(tmp_path, {}, {}, agents=TWO_AGENTS, command=command)
    assert wired_names(folder) == [("support", True), ("billing-bot", False)]


WRAPPER = 'import subprocess, sys\nsubprocess.run([sys.executable, "agent.py"])\n'


@pytest.mark.parametrize("rows", [1, 2])
@pytest.mark.parametrize(
    ("command", "path", "wrapper"),
    [
        (["python3", "evals/target.py"], "agent.py", WRAPPER),
        (["python3", "-m", "shop.agent"], "shop/agent.py", None),
        (["node", "dist/support-bot.js"], "src/support-bot.ts", None),
        (["python3", "app/main.py"], "app", None),
    ],
)
def test_the_wired_agent_is_counted_once_whatever_runs_it(tmp_path, command, path, wrapper, rows):
    agents = [("shop-bot", path), ("billing-bot", "billing/bot.py")][:rows]
    folder = make_folder(tmp_path, {}, {"a": {}}, agents=agents, command=command)
    if wrapper:
        (folder / "evals" / "target.py").write_text(wrapper)
    c = build_canvas(folder, WHEN, None)
    assert [(a["name"], a["wired"]) for a in c["agents"]] == [
        ("shop-bot", True),
        *[("billing-bot", False)][: rows - 1],
    ]
    assert c["coverage"]["steps"] == rows


def test_a_tool_called_only_in_the_second_repeat_still_reaches_its_step(tmp_path):
    tools = {"refund": SHOP_TOOLS["refund"]}
    folder = make_folder(tmp_path, tools, {"a": {}}, [(RUN_1, "1", {"a": (P, P, ["refund"])})])
    path = folder / ".evals-plus-plus" / "runs" / f"{RUN_1}.json"
    data = json.loads(path.read_text())
    for row in data["results"]:
        if row["repeat"] == 0:
            row["tool_calls"] = []
    path.write_text(json.dumps(data))
    refund = step(build_canvas(folder, WHEN, None), "tool:refund")
    assert (refund["cases"], refund["level"]) == (1, "A2")


def test_two_saved_agents_with_the_scripts_name_leave_it_unnamed(tmp_path):
    agents = [("a", "app/agent.ts"), ("b", "billing/agent.ts")]
    folder = make_folder(tmp_path, {}, {}, agents=agents, command=["node", "dist/agent.js"])
    assert wired_names(folder) == [("agent", True), ("a", False), ("b", False)]


@pytest.mark.parametrize("path", ["app", "app/", "./app"])
def test_a_saved_agent_whose_path_is_a_folder_the_command_runs_from_is_wired(tmp_path, path):
    agents = [("billing-bot", "billing"), ("support", path)]
    command = ["python3", "app/main.py"]
    folder = make_folder(tmp_path, {}, {}, agents=agents, command=command)
    assert wired_names(folder) == [("support", True), ("billing-bot", False)]


ROOT_AND_VENDOR = [("shop-bot", "agent.py"), ("vendor-bot", "vendor/agent.py")]


def test_a_root_agent_is_not_named_by_a_longer_saved_path_that_ends_in_it(tmp_path):
    wrapper = 'import subprocess, sys\nsubprocess.run([sys.executable, "vendor/agent.py"])\n'
    folder = wrapped(tmp_path, wrapper, ROOT_AND_VENDOR)
    assert wired_names(folder) == [("vendor-bot", True), ("shop-bot", False)]


@pytest.mark.parametrize(
    ("wrapper", "expected"),
    [
        # Each named on its own: which one is wired cannot be told.
        (
            'run("agent.py")\nrun("vendor/agent.py")\n',
            [("target", True), ("shop-bot", False), ("vendor-bot", False)],
        ),
        # A path after a folder that is no saved row still names the root agent.
        (
            'subprocess.run([sys.executable, f"{ROOT}/agent.py"])\n',
            [("shop-bot", True), ("vendor-bot", False)],
        ),
    ],
)
def test_a_longer_saved_path_hides_only_its_own_mentions(tmp_path, wrapper, expected):
    assert wired_names(wrapped(tmp_path, wrapper, ROOT_AND_VENDOR)) == expected


INLINE = ["sh", "-c", "cd app && python3 main.py"]


@pytest.mark.parametrize("path", ["app", "app/", "./app"])
def test_a_shell_command_that_cds_into_a_saved_agents_folder_names_it(tmp_path, path):
    agents = [("billing-bot", "billing"), ("support", path)]
    folder = make_folder(tmp_path, {}, {}, agents=agents, command=INLINE)
    assert wired_names(folder) == [("support", True), ("billing-bot", False)]


@pytest.mark.parametrize(
    ("command", "name"),
    [
        (INLINE, "main"),
        (["bash", "-lc", "cd app && python3 main.py"], "main"),
        (["bash", "-c", "exec node dist/support-bot.js --fast | tee run.log"], "support-bot"),
        # A path with a space in it is a path, not a shell line.
        (["python3", "my agents/shop bot.py"], "shop bot"),
    ],
)
def test_a_shell_line_is_named_after_the_script_it_runs(tmp_path, command, name):
    folder = make_folder(tmp_path, {}, {}, command=command)
    assert build_canvas(folder, WHEN, None)["agents"][0]["name"] == name


@pytest.mark.parametrize(
    ("agents", "command", "wrapper", "expected"),
    [
        (
            [("web", "web/"), ("bot", "agent.py")],
            ["sh", "run.sh"],
            "#!/bin/sh\ncd web && make >/dev/null; cd ..\nexec python3 agent.py\n",
            [("bot", True), ("web", False)],
        ),
        (
            [("support", "app/"), ("billing-bot", "billing/bot.py")],
            ["sh", "-c", "cd app && python3 ../billing/bot.py"],
            None,
            [("billing-bot", True), ("support", False)],
        ),
    ],
    ids=["wrapper-builds-another-app-first", "inline-cd-then-another-path"],
)
def test_a_cd_gives_way_to_the_one_saved_path_the_line_names(
    tmp_path, agents, command, wrapper, expected
):
    folder = make_folder(tmp_path, {}, {"a": {}}, agents=agents, command=command)
    if wrapper is not None:
        (folder / "run.sh").write_text(wrapper)
    assert wired_names(folder) == expected


@pytest.mark.parametrize("doc", ["README.md", "QUICKSTART.md"])
def test_the_docs_put_a_cd_after_the_paths_a_line_names(doc):
    text = " ".join((Path(__file__).resolve().parent.parent / doc).read_text().split())
    assert (
        "names (the path itself, a folder with a slash after it, or a Python module after "
        "`import`, `from` or `-m`); else, when it names none, the one row whose folder it "
        "changes into with `cd`; else" in text
    )


RUNS_ROOT = 'import subprocess, sys\nsubprocess.run([sys.executable, "agent.py"])\n'


@pytest.mark.parametrize(
    "comment",
    [
        "# billing/bot.py is the old agent\n",
        "x = 1  # was billing/bot.py\n",
        "// billing/bot.py\n",
        "/* billing/bot.py,\n   kept for reference */\n",
    ],
)
def test_a_path_only_in_a_wrapper_comment_names_no_agent(tmp_path, comment):
    agents = [("shop-bot", "agent.py"), ("billing-bot", "billing/bot.py")]
    folder = wrapped(tmp_path, comment + RUNS_ROOT, agents)
    assert wired_names(folder) == [("shop-bot", True), ("billing-bot", False)]


def test_code_after_a_wrapper_comment_still_names_its_agent(tmp_path):
    wrapper = '/* the app agent\n */\nfrom app.agent import respond\nURL = "https://x.test/a"\n'
    assert wired_names(wrapped(tmp_path, wrapper, TWO_AGENTS)) == [
        ("support", True),
        ("billing-bot", False),
    ]


SHOP_AND_BILLING = [("shop-bot", "agent.py"), ("billing-bot", "billing/bot.py")]


def wrapper_file(root: Path, name: str, text: str) -> Path:
    runner = {".sh": "sh", ".js": "node"}.get(Path(name).suffix, "python3")
    command = [runner, name]
    folder = make_folder(root, {}, {"a": {}}, agents=SHOP_AND_BILLING, command=command)
    (folder / name).write_text(text)
    return folder


@pytest.mark.parametrize(
    ("name", "text"),
    [
        (
            "run.sh",
            "#!/bin/sh\nfor f in cases/*.json; do :; done\n"
            'exec python3 billing/bot.py "$@"\nls logs/*/ >/dev/null\n',
        ),
        (
            "run.py",
            'import glob, subprocess\nseen = glob.glob("agents/*.json")\n'
            'subprocess.run(["python3", "billing/bot.py"])\nold = glob.glob("logs/*/x")\n',
        ),
        (
            "run.py",
            'import subprocess\nhalf = 10 // 2; subprocess.run(["python3", "billing/bot.py"])\n',
        ),
        (
            "run.js",
            'const seen = glob.sync("cases/*.json");\nspawn("python3", ["billing/bot.py"]);\n'
            'glob.sync("logs/*/x");\n',
        ),
    ],
    ids=["sh-glob", "py-glob", "py-floor-division", "js-glob"],
)
def test_a_glob_or_a_floor_division_in_a_wrapper_is_code_not_a_comment(tmp_path, name, text):
    assert wired_names(wrapper_file(tmp_path, name, text)) == [
        ("billing-bot", True),
        ("shop-bot", False),
    ]


@pytest.mark.parametrize(
    "comment",
    [
        "run();  // billing/bot.py was the old one\n",
        "run(); /* billing/bot.py */\n",
        "/* billing/bot.py,\n   kept for reference */\n",
    ],
    ids=["line-end", "inline-block", "block"],
)
def test_a_path_only_in_a_js_wrappers_comment_names_no_agent(tmp_path, comment):
    text = "#!/usr/bin/env node\n" + comment + 'spawn("python3", ["agent.py"]);\n'
    assert wired_names(wrapper_file(tmp_path, "run.js", text)) == [
        ("shop-bot", True),
        ("billing-bot", False),
    ]


def test_a_folder_name_alone_in_a_wrapper_is_not_a_name(tmp_path):
    folder = wrapped(tmp_path, "app = load()\nprint(app)\n", [("a", "app"), ("b", "billing")])
    assert wired_names(folder) == [("target", True), ("a", False), ("b", False)]


def test_with_one_saved_agent_and_no_name_in_the_command_that_agent_is_the_wired_one(tmp_path):
    agents = [("support", "src/agent.ts")]
    folder = make_folder(tmp_path, {}, {}, agents=agents, command=["node", "dist/agent.js"])
    assert wired_names(folder) == [("support", True)]


def test_with_one_saved_agent_that_nothing_else_picks_the_only_row_is_wired(tmp_path):
    # Not named by the command, and no file of the script's name: only the one-row rule is left.
    agents = [("billing-bot", "billing/bot.py")]
    folder = make_folder(tmp_path, {}, {"a": {}}, agents=agents, command=["python3", "agent.py"])
    c = build_canvas(folder, WHEN, None)
    assert [(a["name"], a["wired"]) for a in c["agents"]] == [("billing-bot", True)]
    assert c["coverage"] == {"covered": 1, "steps": 1, "percent": 100}


@pytest.mark.parametrize(
    "wrapper",
    [
        # Two saved agents named: which one is wired cannot be told.
        "from app.agent import respond\nfrom billing.agent import bill\n",
        # A bare word is not a name: "agent" is in every wrapper.
        "# calls the agent\nagent = load()\nprint(agent)\n",
    ],
)
def test_with_no_one_saved_agent_named_the_wired_agent_is_named_after_its_script(tmp_path, wrapper):
    agents = [("billing-bot", "billing/agent.py"), ("support", "app/agent.py"), ("x", "agent.py")]
    folder = wrapped(tmp_path, wrapper, agents)
    expected = [("target", True), ("billing-bot", False), ("support", False), ("x", False)]
    assert wired_names(folder) == expected


def test_a_file_outside_the_folder_is_never_read_for_a_name(tmp_path):
    (tmp_path / "outside.py").write_text("from app.agent import respond\n")
    command = ["python3", "../outside.py"]
    folder = make_folder(tmp_path, {}, {}, agents=TWO_AGENTS, command=command)
    expected = [("outside", True), ("billing-bot", False), ("support", False)]
    assert wired_names(folder) == expected


@pytest.mark.parametrize(
    ("command", "name"),
    [
        (["python3", "agent.py"], "agent"),
        (["node", "dist/support-bot.js"], "support-bot"),
        (["python3", "-m", "shop.agent"], "shop.agent"),
        (["./run-agent"], "run-agent"),
    ],
)
def test_with_no_saved_row_the_agent_is_named_after_its_script(tmp_path, command, name):
    folder = make_folder(tmp_path, {}, {}, command=command)
    assert build_canvas(folder, WHEN, None)["agents"][0]["name"] == name


def test_a_broken_agents_list_is_read_as_no_list(tmp_path):
    folder = make_folder(tmp_path, {}, {})
    (folder / ".evals-plus-plus").mkdir()
    (folder / ".evals-plus-plus" / "agents.json").write_text("{not json")
    assert [a["name"] for a in build_canvas(folder, WHEN, None)["agents"]] == ["agent"]


# ----- coverage, range, change -------------------------------------------------------------


@pytest.mark.parametrize(
    ("reached", "covered", "steps", "percent"),
    [(1, 2, 3, 66), (0, 1, 3, 33), (2, 3, 3, 100), (4, 5, 6, 83)],
)
def test_coverage_is_a_whole_percent_rounded_down(tmp_path, reached, covered, steps, percent):
    tools = {f"t{i}": {"changes": False} for i in range(steps - 1)}
    first = {"a": (P, P, [f"t{i}" for i in range(reached)])}
    folder = make_folder(tmp_path, tools, {"a": {}}, [(RUN_1, "1", first)])
    assert build_canvas(folder, WHEN, None)["coverage"] == {
        "covered": covered,
        "steps": steps,
        "percent": percent,
    }


def test_wilson_on_known_values():
    low, high = wilson(9, 12)
    assert (round(low, 4), round(high, 4)) == (0.4677, 0.9111)
    low, high = wilson(0, 10)
    assert (round(low, 4), round(high, 4)) == (0.0, 0.2775)
    low, high = wilson(10, 10)
    assert (round(low, 4), round(high, 4)) == (0.7225, 1.0)
    assert wilson(0, 0) is None


@pytest.mark.parametrize(
    ("passed", "n", "span"),
    [(3, 4, [1, 4]), (9, 12, [5, 11]), (0, 10, [0, 3]), (10, 10, [7, 10]), (5, 10, [2, 8])],
)
def test_the_range_is_whole_cases_rounded_outward(passed, n, span):
    assert case_range(passed, n) == span


def test_no_range_with_no_cases():
    assert case_range(0, 0) is None


def test_the_range_always_holds_the_count_and_never_leaves_0_to_n():
    for n in range(1, 61):
        for k in range(n + 1):
            low, high = case_range(k, n)
            w_low, w_high = wilson(k, n)
            assert 0 <= low <= k <= high <= n
            assert low <= w_low * n + 1e-9 and high >= w_high * n - 1e-9


def test_change_names_the_cases_improved_and_regressed_and_both_builds(tmp_path):
    c = shop_canvas(tmp_path)
    assert c["agents"][0]["change"] == {
        "passed_both": 1,
        "improved": ["refund-small", "store-hours"],
        "regressed": ["refund-large"],
        "from_build": "1111111",
        "to_build": "2222222",
    }
    assert step(c, "tool:refund")["change"] == {
        "passed_both": 0,
        "improved": ["refund-small"],
        "regressed": ["refund-large"],
        "from_build": "1111111",
        "to_build": "2222222",
    }
    assert c["agents"][0]["latest_run"] == {
        "run_id": RUN_2,
        "build": "2222222",
        "cases": 5,
        "passed_both": 4,
        "failed_both": 0,
        "flipped": 1,
    }
    assert step(c, "tool:refund")["latest"]["range"] == case_range(1, 2)


def test_a_first_run_has_no_previous_and_no_change(tmp_path):
    c = seven_canvas(tmp_path)
    agent = c["agents"][0]
    assert (agent["previous_run"], agent["change"]) == (None, None)
    for s in agent["steps"]:
        assert (s["previous"], s["change"]) == (None, None)
    assert "first run, nothing to compare yet" in draw(look(80), c)


def test_runs_that_count_for_no_saved_case_are_read_but_change_nothing(tmp_path):
    c = shop_canvas(tmp_path)
    # The break round's drafts were not kept: its file is read and counts for no case.
    assert c["runs_read"] == 3
    assert c["agents"][0]["previous_run"]["run_id"] == RUN_1


def test_a_draft_kept_under_its_key_counts_its_round(tmp_path):
    drafts = (RUN_1, "1", {"break-punts-01": (F, F, ["refund"]), "break-punts-02": (P, P, [])})
    folder = make_folder(tmp_path, SHOP_TOOLS, {"break-punts-01": {}}, [drafts])
    c = build_canvas(folder, WHEN, None)
    assert c["agents"][0]["latest_run"]["cases"] == 1
    assert step(c, "tool:refund")["latest"]["failed_both"] == 1


def test_a_case_cut_short_by_a_stop_has_no_verdict_in_that_run(tmp_path):
    runs = [(RUN_1, "1", {"a": (P, P, []), "b": (P, None, ["refund"])})]
    c = build_canvas(make_folder(tmp_path, SHOP_TOOLS, {"a": {}, "b": {}}, runs), WHEN, None)
    assert c["agents"][0]["latest_run"]["cases"] == 1
    # It still reached refund: the call was reported in a repeat that ran.
    refund = step(c, "tool:refund")
    assert (refund["cases"], refund["latest"]) == (1, None)


def test_the_newest_run_is_the_highest_run_id_not_the_newest_file(tmp_path):
    runs = [(RUN_2, "2", {"a": (P, P, [])}), (RUN_1, "1", {"a": (F, F, [])})]
    c = build_canvas(make_folder(tmp_path, {}, {"a": {}}, runs), WHEN, None)
    assert c["agents"][0]["latest_run"]["run_id"] == RUN_2
    assert c["agents"][0]["change"]["passed_both"] == 1


def test_a_file_in_runs_that_is_not_a_result_file_is_skipped(tmp_path):
    folder = make_folder(tmp_path, {}, {"a": {}}, [(RUN_1, "1", {"a": (P, P, [])})])
    (folder / ".evals-plus-plus" / "runs" / "broken.json").write_text("{")
    (folder / ".evals-plus-plus" / "runs" / "list.json").write_text("[]")
    assert build_canvas(folder, WHEN, None)["runs_read"] == 1


def test_next_lists_each_step_below_a4_lowest_level_first(tmp_path):
    assert shop_canvas(tmp_path)["next"] == [
        {
            "n": 1,
            "text": "lookup_order: no case reaches it",
            "command": "/evals++ break shoe-shop-support",
        },
        {
            "n": 2,
            "text": "billing-bot: not wired, so no case can reach it",
            "command": "/evals++ break billing-bot",
        },
        {
            "n": 3,
            "text": "shoe-shop-support reply: add an owner to 1 of its 5 cases",
            "command": None,
        },
        {"n": 4, "text": "refund: add an owner to 1 of its 2 cases", "command": None},
    ]


def test_no_answer_input_or_seen_text_reaches_the_canvas_or_its_screen(tmp_path):
    folder = shop(tmp_path)
    raw = "".join(p.read_text() for p in folder.rglob("*.json"))
    assert all(word in raw for word in PLANTED)
    c = build_canvas(folder, WHEN, BUILD)
    shown = [json.dumps(c), *(draw(look(w), c) for w in (40, 80, 120)), draw(look(0, fit=False), c)]
    for text in shown:
        for word in PLANTED:
            assert word not in text


# ----- the terminal canvas -----------------------------------------------------------------


def golden() -> dict[str, str]:
    parts = re.split(r"^===== (.+)\n", GOLDEN_SCREENS.read_text(), flags=re.M)[1:]
    return {parts[i]: parts[i + 1].rstrip("\n") for i in range(0, len(parts), 2)}


DRAWN = {
    "shop 80": lambda shop, _: draw(look(80), shop),
    "shop colour 80": lambda shop, _: tags(draw(look(80, True), shop)),
    "shop ascii 80": lambda shop, _: draw(look(80, ascii=True), shop),
    "shop 40": lambda shop, _: draw(look(40), shop),
    "seven tools 80": lambda _, seven: draw(look(80), seven),
    "seven tools 50": lambda _, seven: draw(look(50), seven),
}


@pytest.fixture
def both(tmp_path):
    return shop_canvas(tmp_path / "a"), seven_canvas(tmp_path / "b")


def test_the_golden_file_holds_every_canvas_screen():
    assert set(golden()) == set(DRAWN)


@pytest.mark.parametrize("name", sorted(DRAWN))
def test_each_canvas_screen_is_its_golden_word_for_word(both, name):
    assert DRAWN[name](*both) == golden()[name]


@pytest.mark.parametrize("width", [40, 50, 79, 80, 100, 200])
def test_no_line_is_wider_than_80_or_the_terminal(both, width):
    for c in both:
        for mode in ({}, {"colour": True}, {"ascii": True}):
            for line in SGR.sub("", draw(look(width, **mode), c)).splitlines():
                assert cells(line) <= min(width, 80), (width, mode, line)
        for line in draw(look(0, fit=False), c).splitlines():
            assert cells(line) <= 80, line


def test_a_wider_terminal_draws_the_80_column_canvas(both):
    for c in both:
        assert draw(look(200), c) == draw(look(80), c) == draw(look(0, fit=False), c)


def test_colour_never_adds_or_removes_a_character(both):
    for c in both:
        for width in (40, 80):
            coloured = draw(look(width, colour=True), c)
            assert "\x1b[" in coloured
            assert SGR.sub("", coloured) == draw(look(width), c)
            assert "\x1b" not in draw(look(width), c)


def test_ascii_mode_has_no_character_above_127(both):
    for c in both:
        text = draw(look(80, ascii=True), c)
        assert all(ord(ch) < 128 for ch in text), [ch for ch in text if ord(ch) >= 128]


def test_an_a1_step_is_a_dashed_box_and_others_are_solid(tmp_path):
    lines = draw(look(80), shop_canvas(tmp_path)).splitlines()
    dashed_side, solid_side = theme.GLYPHS["box_dv"], theme.GLYPHS["box_v"]
    lookup = next(line for line in lines if " lookup_order " in line)
    assert lookup.rstrip().endswith(dashed_side)
    ticket = next(line for line in lines if " create_ticket " in line)
    assert ticket.strip().startswith(solid_side) and dashed_side not in ticket.split("create")[0]
    billing = next(line for line in lines if " billing-bot " in line)
    assert billing.strip().startswith(dashed_side)


def test_tool_boxes_wrap_to_rows_of_three(both):
    _, seven_tools = both
    lines = draw(look(80), seven_tools).splitlines()
    names = re.compile(r"[│╎] tool_\d")
    assert [len(names.findall(line)) for line in lines if names.search(line)] == [3, 3, 1]
    narrow = draw(look(50), seven_tools).splitlines()
    assert [len(names.findall(ln)) for ln in narrow if names.search(ln)] == [2, 2, 2, 1]


def test_a_long_name_is_cut_in_its_box_and_whole_in_next(tmp_path):
    name = "a_tool_with_a_name_far_too_long_for_a_box"
    folder = make_folder(tmp_path, {name: {"changes": False}}, {})
    text = draw(look(80), build_canvas(folder, WHEN, None))
    assert f"{name}: no case reaches it" in text
    assert any(theme.GLYPHS["cut"] in line and "a_tool_with" in line for line in text.splitlines())


def test_control_characters_in_a_name_print_as_spaces(tmp_path):
    folder = make_folder(tmp_path, {"bad\x1b[31mtool": {"changes": False}}, {})
    text = draw(look(80), build_canvas(folder, WHEN, None))
    assert "\x1b" not in text
    assert "bad [31mtool" in text


def test_the_screen_ends_with_the_notes_and_sent_nothing(tmp_path):
    lines = draw(look(80), shop_canvas(tmp_path)).splitlines()
    assert lines[-3:] == [canvas.LEVELS_NOTE, canvas.A5_NOTE, "Evals++ sent nothing."]


# ----- evals++ report ----------------------------------------------------------------------


def listing(folder: Path) -> dict:
    return {
        p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()
    }


def test_report_prints_the_canvas_and_next_steps_and_writes_nothing(tmp_path, monkeypatch, capsys):
    folder = shop(tmp_path)
    monkeypatch.chdir(folder)
    before = listing(folder)
    assert run_cli(monkeypatch, "report") == 0
    out = capsys.readouterr()
    assert out.err == ""
    assert "coverage 60%: 3 of 5 steps at A2 or above" in out.out
    assert (
        "\nNext\n  1  lookup_order: no case reaches it  →  /evals++ break shoe-shop-support\n"
        in (out.out)
    )
    assert out.out.endswith("Evals++ sent nothing.\n")
    assert listing(folder) == before


def test_report_json_prints_the_canvas_dict(tmp_path, monkeypatch, capsys):
    folder = shop(tmp_path)
    monkeypatch.chdir(folder)
    assert run_cli(monkeypatch, "report", "--json") == 0
    printed = json.loads(capsys.readouterr().out)
    expected = json.loads(GOLDEN_JSON.read_text())
    # Only the moment and the build differ: the folder is not a git repo here.
    assert printed.pop("build") is None and expected.pop("build") == BUILD
    printed.pop("generated_at")
    expected.pop("generated_at")
    assert printed == expected


def test_report_generated_at_is_local_time_with_its_offset(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(shop(tmp_path))
    assert run_cli(monkeypatch, "report", "--json") == 0
    when = json.loads(capsys.readouterr().out)["generated_at"]
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d", when), when


def test_report_with_no_config_is_the_refusal_screen_and_exit_2(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    for args in (["report"], ["report", "--json"]):
        assert run_cli(monkeypatch, *args) == 2
        out = capsys.readouterr()
        assert out.out == ""
        assert "no evals-plus-plus.json here: it says how to call your agent" in out.err
        assert out.err.rstrip().endswith("Evals++ sent nothing.")
    assert list(tmp_path.iterdir()) == []


def test_report_refuses_a_config_a_run_would_refuse(tmp_path, monkeypatch, capsys):
    folder = make_folder(tmp_path, {"refund": {"changes": True}}, {})
    monkeypatch.chdir(folder)
    assert run_cli(monkeypatch, "report") == 2
    assert "The tool refund changes something and has no mock" in capsys.readouterr().err
    assert run_cli(monkeypatch, "report", "--json") == 2
    said = json.loads(capsys.readouterr().out)
    assert (said["exit"], said["sent"]) == (2, [])


def test_report_needs_no_agent_program_on_this_machine(tmp_path, monkeypatch, capsys):
    folder = make_folder(tmp_path, {}, {"a": {}}, command=["no-such-program-evals-pp", "x.py"])
    monkeypatch.chdir(folder)
    assert run_cli(monkeypatch, "report") == 0
    assert "\nx · level A2, from its lowest step · 0 tools\n" in capsys.readouterr().out


def test_report_takes_no_other_flag(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(shop(tmp_path))
    assert run_cli(monkeypatch, "report", "--cases", "x") == 2
    assert "evals++ report does not take '--cases'" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("args", "env", "colour"),
    [
        (["report"], {"FORCE_COLOR": "1"}, True),
        (["report", "--no-color"], {"FORCE_COLOR": "1"}, False),
        (["report"], {"FORCE_COLOR": "1", "NO_COLOR": "1"}, False),
    ],
)
def test_no_color_and_NO_COLOR_turn_colour_off(tmp_path, monkeypatch, capsys, args, env, colour):
    monkeypatch.chdir(shop(tmp_path))
    monkeypatch.delenv("NO_COLOR", raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    assert run_cli(monkeypatch, *args) == 0
    assert ("\x1b[" in capsys.readouterr().out) is colour


# ----- owner -------------------------------------------------------------------------------


def without_run_ids(text: str) -> str:
    return re.sub(r"\d{8}T\d{6}-[0-9a-f]{6}", "<RUN_ID>", text)


@pytest.mark.parametrize(
    "extra", [{"owner": "support-team"}, {"owner": "support-team", "note": "kept as today"}]
)
def test_a_case_with_an_owner_runs_exactly_as_before(tmp_path, monkeypatch, capsys, extra):
    seeded_sample(tmp_path / "plain", monkeypatch)
    assert run_cli(monkeypatch, "run") == 1
    before = without_run_ids(capsys.readouterr().out)
    assert run_cli(monkeypatch, "run", "--json") == 1
    before_json = json.loads(capsys.readouterr().out)

    owned = seeded_sample(tmp_path / "owned", monkeypatch)
    for path in (owned / "evals" / "cases").glob("*.json"):
        path.write_text(json.dumps({**json.loads(path.read_text()), **extra}))
    assert run_cli(monkeypatch, "run") == 1
    assert without_run_ids(capsys.readouterr().out) == before
    assert run_cli(monkeypatch, "run", "--json") == 1
    after_json = json.loads(capsys.readouterr().out)
    for summary in (before_json, after_json):
        summary.pop("run_id")
        summary.pop("result_file")
    assert after_json == before_json


def test_owners_count_toward_a4_and_a_blank_owner_is_no_owner(tmp_path):
    runs = [(r, "1", {"a": (P, P, []), "b": (P, P, [])}) for r in (RUN_1, RUN_2)]
    folder = make_folder(tmp_path, {}, {"a": {"owner": "support-team"}, "b": {"owner": "  "}}, runs)
    reply = step(build_canvas(folder, WHEN, None), "reply")
    assert (reply["level"], reply["owners_missing"], reply["why"]) == (
        "A3",
        1,
        "2 cases, 1 with no owner",
    )
