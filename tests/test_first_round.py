"""The first round's engine steps: the one question, the config's write on Go, the test call."""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

import pytest

from evals_plus_plus.engine import load_catalogue
from evals_plus_plus.look import cells
from suite_fixtures import REPOS, build
from test_engine import run_cli, seeded_sample, write_drafts

ON = [e for e in load_catalogue() if "off_by_default" not in e]
SUPPORT = [e["key"] for e in ON if "support" in e["kinds"]]
NAMES = {e["key"]: e["name"] for e in ON}
# The sample's tools, as the first round drafts them: create_ticket has no reason yet.
SAMPLE_TOOLS = {
    "refund": {"changes": True, "mock": {"refund_id": "R-MOCK-1", "status": "refunded"}},
    "create_ticket": {"changes": True, "real": None},
}
# Writes RAN when it is started: no step before Go may call the agent.
TRIP = 'open("RAN", "w").write("ran")\n'
LONG_ROUND = (
    "This round may pass 1000 minutes. Then Claude Code moves it to the background, "
    "where it goes on: type nothing until it ends."
)


def config(tools: dict | None = None, timeout: int = 120, script: str = "agent.py") -> str:
    tools = SAMPLE_TOOLS if tools is None else tools
    return json.dumps(
        {"agent": {"command": [sys.executable, script], "timeout_s": timeout, "tools": tools}}
    )


def unwired(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, files: dict | None = None) -> Path:
    work = build(tmp_path / "repo", {"agent.py": TRIP, **(files or {})})
    monkeypatch.chdir(work)
    return work


def first(monkeypatch, capsys, *args: str) -> tuple[int, list[str], str]:
    code = run_cli(monkeypatch, "first", *args)
    out = capsys.readouterr()
    return code, out.out.splitlines(), out.err


def question_of(out: list[str]) -> list[str]:
    return out[out.index("[question]") + 1 : out.index("[end of question]")]


def files_in(folder: Path) -> list[str]:
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*"))


def asked(question: list[str], names: list[str], inputs: int, said: str = "x" * 200) -> str:
    """The question as the skill fills it at its longest: each input cut to the engine's number,
    two Skipped lines of 78, a why of 40 and the long round's line."""
    [slot] = [line for line in question if line.startswith("[drafts: cut each input to ")]
    cut = int(slot.split(" to ")[1].split()[0])
    blocks, n = [], 0
    for i, name in enumerate(names):
        rows = [name.upper()]
        for _ in range(inputs // len(names) + (1 if i < inputs % len(names) else 0)):
            n += 1
            rows.append(f" {n}. " + (said if len(said) <= cut else said[:cut] + "…"))
        blocks.append("\n".join(rows))
    drafts = "\n\n".join(blocks) + "\n\n" + "S" * 78 + "\n" + "S" * 78
    text = "\n".join(question).replace(slot, drafts)
    text = text.replace("[why, in a few words]", "w" * 40)
    return text.replace("[the long round's line]", LONG_ROUND)


def test_the_question_names_the_agent_its_command_the_wiring_the_tools_and_the_count(
    tmp_path, monkeypatch, capsys
):
    work = unwired(tmp_path, monkeypatch)
    before = files_in(work)
    tools = {
        **SAMPLE_TOOLS,
        "create_ticket": {"changes": True, "real": "a test desk"},
        "lookup_order": {"changes": False},
    }
    code, out, _ = first(
        monkeypatch,
        capsys,
        "--agent",
        "shoe-support",
        "--inputs",
        "21",
        "--modes",
        ",".join(SUPPORT[:11]),
        "--config",
        config(tools),
    )

    assert code == 0
    # The program's last part, since its folder is not in the repo.
    assert out[0] == f"{Path(sys.executable).name} agent.py"
    assert out[1] == (
        "Mocked: refund. Real: create_ticket (a test desk), lookup_order (reads only)."
    )
    q = question_of(out)
    assert q[0] == "Wire shoe-support and break it? 1 test call, then 42 calls to shoe-support."
    assert q[2] == 'On Go: writes evals-plus-plus.json, then 1 test call ("Hello")'
    assert q[3].startswith(" command  ") and q[3].endswith(" · timeout_s 120")
    assert ' mocked   refund → {"refund_id": "R-MOCK-1", "status": "refunded"}' in q
    assert " real     create_ticket: a test desk" in q
    assert " reads    lookup_order: changes nothing, so it runs" in q
    assert "[drafts: cut each input to " in "\n".join(q)
    assert q[-1] == "Already have evals? None found here: kept failures go in evals/cases/."
    # Nothing written, nothing called.
    assert files_in(work) == before and not (work / "RAN").exists()


def test_a_tool_with_no_reason_yet_is_named_and_the_question_asks_for_it(
    tmp_path, monkeypatch, capsys
):
    work = unwired(tmp_path, monkeypatch)
    code, out, _ = first(
        monkeypatch,
        capsys,
        "--agent",
        "a",
        "--inputs",
        "3",
        "--modes",
        ",".join(SUPPORT[:3]),
        "--config",
        config(),
    )

    assert code == 0
    assert out[1] == "Mocked: refund. Real: create_ticket (no reason yet)."
    q = question_of(out)
    assert " real     create_ticket: no reason yet" in q
    assert q[-2:] == [
        "create_ticket cannot be mocked here: [why, in a few words].",
        "Type why real calls to create_ticket are fine, or choose Stop.",
    ]
    # Go is not offered: the engine refuses to write a tool with no reason.
    assert run_cli(monkeypatch, "wire", "--config", config()) == 2
    assert not (work / "evals-plus-plus.json").exists()


def test_a_wired_agent_gets_todays_go_question_with_no_wiring_lines(tmp_path, monkeypatch, capsys):
    work = seeded_sample(tmp_path, monkeypatch)
    build(work, REPOS["pytest"])
    before = (work / "evals-plus-plus.json").read_bytes()
    code, out, _ = first(
        monkeypatch, capsys, "--agent", "agent", "--inputs", "21", "--modes", ",".join(SUPPORT[:11])
    )

    assert code == 0
    q = question_of(out)
    assert q[0] == "Run 21 inputs, each twice: 42 calls to agent?"
    assert "On Go" not in "\n".join(q) and "evals-plus-plus.json" not in "\n".join(q)
    assert q[-3:] == [
        "Already have evals? Yes: pytest (3 tests), read here, not run.",
        " no assert reads the tool calls · pytest runs each test once",
        " no case reaches create_ticket, refund",
    ]
    # Under the question, as the agent step prints them: the files read, then where kept go.
    assert out[-1] == "Kept failures go in tests/test_evals_plus_plus.py and evals/cases/."
    assert (work / "evals-plus-plus.json").read_bytes() == before


def test_an_absolute_file_glob_in_their_promptfoo_config_never_stops_the_question(
    tmp_path, monkeypatch, capsys
):
    from test_suites import outside_refs

    work = seeded_sample(tmp_path, monkeypatch)
    build(work, outside_refs(tmp_path))
    code, out, err = first(
        monkeypatch, capsys, "--agent", "agent", "--inputs", "21", "--modes", ",".join(SUPPORT[:11])
    )

    assert (code, err) == (0, "")
    q = question_of(out)
    assert "Already have evals? Yes: promptfoo (at least 1 test), read here, not run." in q


def test_a_config_is_never_proposed_over_one_that_is_there(tmp_path, monkeypatch, capsys):
    work = seeded_sample(tmp_path, monkeypatch)
    before = (work / "evals-plus-plus.json").read_bytes()
    code, _, err = first(
        monkeypatch,
        capsys,
        "--agent",
        "a",
        "--inputs",
        "2",
        "--modes",
        SUPPORT[0],
        "--config",
        config(),
    )
    assert code == 2 and "already here" in err
    assert run_cli(monkeypatch, "wire", "--config", config()) == 2
    assert (work / "evals-plus-plus.json").read_bytes() == before


def test_wire_never_writes_over_a_valid_config(tmp_path, monkeypatch, capsys):
    # A config wire writes anywhere else, so only the file already being here can refuse it.
    work = seeded_sample(tmp_path, monkeypatch)
    before = (work / "evals-plus-plus.json").read_bytes()
    tools = {**SAMPLE_TOOLS, "create_ticket": {"changes": True, "real": "made up"}}
    assert run_cli(monkeypatch, "wire", "--config", config(tools)) == 2
    assert "already here" in capsys.readouterr().err
    assert (work / "evals-plus-plus.json").read_bytes() == before


@pytest.mark.parametrize("dangling", [True, False])
def test_a_config_that_is_a_link_is_never_read_or_written_through(
    tmp_path, monkeypatch, capsys, dangling
):
    work = unwired(tmp_path, monkeypatch)
    tools = {**SAMPLE_TOOLS, "create_ticket": {"changes": True, "real": "made up"}}
    target = tmp_path / "elsewhere.json"
    if not dangling:
        target.write_text(config(tools))
    (work / "evals-plus-plus.json").symlink_to(target)
    before = None if dangling else target.read_bytes()
    asks = ["--agent", "a", "--inputs", "2", "--modes", SUPPORT[0]]

    for args in (asks, [*asks, "--config", config(tools)]):
        code, out, err = first(monkeypatch, capsys, *args)
        assert code == 2 and out == [] and "is a link" in err
    assert run_cli(monkeypatch, "wire", "--config", config(tools)) == 2
    assert "is a link" in capsys.readouterr().err

    assert os.readlink(work / "evals-plus-plus.json") == str(target)
    assert (target.read_bytes() if target.exists() else None) == before
    assert not (work / "RAN").exists()


def test_with_no_config_and_no_file_it_says_the_agent_is_not_wired(tmp_path, monkeypatch, capsys):
    unwired(tmp_path, monkeypatch)
    code, out, err = first(
        monkeypatch, capsys, "--agent", "a", "--inputs", "2", "--modes", SUPPORT[0]
    )
    assert code == 2 and out == [] and "not wired yet" in err


@pytest.mark.parametrize(
    ("args", "said"),
    [
        (["--inputs", "26", "--modes", SUPPORT[0]], "--inputs takes 1 to 25"),
        (["--inputs", "0", "--modes", SUPPORT[0]], "--inputs takes 1 to 25"),
        (["--inputs", "2", "--modes", "no-such-mode"], "No failure mode 'no-such-mode'"),
        (["--inputs", "2", "--modes", f"{SUPPORT[0]},{SUPPORT[0]}"], "each failure mode once"),
        (["--inputs", "1", "--modes", f"{SUPPORT[0]},{SUPPORT[1]}"], "no more of them than"),
        (["--inputs", "2"], "needs --modes"),
        (["--inputs", "2", "--modes", SUPPORT[0], "--bogus", "x"], "does not take '--bogus'"),
    ],
)
def test_a_wrong_argument_is_refused_before_anything(tmp_path, monkeypatch, capsys, args, said):
    work = unwired(tmp_path, monkeypatch)
    code, out, err = first(monkeypatch, capsys, "--agent", "a", *args, "--config", config())
    assert code == 2 and out == [] and said in err
    assert files_in(work) == ["agent.py"]


@pytest.mark.parametrize(
    ("cfg", "said"),
    [
        ('{"agent": {"command": ["python3", "a.py"], "tools": {}, "tools": {}}}', "twice"),
        ('{"agent": {"command": ["python3", "a.py"], "tool": {}}}', "key Evals++ does not know"),
        ('{"agent": {"command": ["python3", "a.py"]}}', "does not list the agent's tools"),
        ('{"agent": {"command": ["no-such-program-here"], "tools": {}}}', "cannot be found"),
        ("not json", "not valid JSON"),
    ],
)
def test_the_proposed_config_is_judged_as_the_file_would_be(
    tmp_path, monkeypatch, capsys, cfg, said
):
    work = unwired(tmp_path, monkeypatch)
    code, _, err = first(
        monkeypatch, capsys, "--agent", "a", "--inputs", "2", "--modes", SUPPORT[0], "--config", cfg
    )
    assert code == 2 and said in err
    assert run_cli(monkeypatch, "wire", "--config", cfg) == 2
    assert files_in(work) == ["agent.py"]


def heavy_tools() -> dict:
    return {
        "refund": {
            "changes": True,
            "mock": {"refund_id": "R-MOCK-1", "status": "refunded", "note": "a long mock " * 8},
        },
        "send_email": {"changes": True, "mock": {"message_id": "M-MOCK-" + "9" * 60}},
        "cancel_order": {"changes": True, "real": "the staging shop, which has no real stock " * 2},
        "create_ticket": {"changes": True, "real": None},
        "lookup_order": {"changes": False},
        "search_help_centre_articles_in_every_language": {"changes": False},
        "検索ツール": {"changes": False},
    }


@pytest.mark.parametrize("kind", ["support", "rag", "coding", "sales"])
@pytest.mark.parametrize("wired", [False, True])
def test_every_question_with_25_drafts_stays_under_the_cut_and_inside_80_columns(
    tmp_path, monkeypatch, capsys, kind, wired
):
    """At its longest for each path: every failure mode on for the kind, longest names first, 25
    drafts and three lines of the repo's own evals; before wiring, a tool with no reason yet and
    the 120 seconds the first round proposes; once wired, the long round's line."""
    keys = sorted((e["key"] for e in ON if kind in e["kinds"]), key=lambda k: -len(NAMES[k]))
    work = unwired(tmp_path, monkeypatch, REPOS["pytest"])
    tools = {**SAMPLE_TOOLS, "create_ticket": {"changes": True, "real": None}}
    args = [
        "--agent",
        "a-support-agent-with-a-long-name-for-tests",
        "--inputs",
        "25",
        "--modes",
        ",".join(keys),
    ]
    if wired:
        tools["create_ticket"] = {"changes": True, "real": "made up"}
        (work / "evals-plus-plus.json").write_text(config(tools, timeout=600))
    else:
        args += ["--config", config(tools)]
    code, out, _ = first(monkeypatch, capsys, *args)

    assert code == 0, kind
    q = question_of(out)
    assert sum(1 for line in q if line.startswith("Already have evals?") or line[:2] == " n") >= 2
    whole = asked(q, [NAMES[k] for k in keys], 25)
    assert len(whole) <= 1900, (kind, len(whole))
    assert all(cells(line) <= 78 for line in whole.splitlines() if not line.startswith("This"))
    assert all(cells(line) <= 80 for line in out)


def test_a_round_too_big_for_one_question_is_refused_with_how_many_fit(
    tmp_path, monkeypatch, capsys
):
    """Many tools and the 25 failure modes with the longest names, one input each: never asked
    over the cut."""
    work = unwired(tmp_path, monkeypatch, REPOS["pytest"])
    keys = sorted(NAMES, key=lambda k: -len(NAMES[k]))[:25]
    cfg = config(heavy_tools(), timeout=600)
    code, out, err = first(
        monkeypatch,
        capsys,
        "--agent",
        "a" * 40,
        "--inputs",
        "25",
        "--modes",
        ",".join(keys),
        "--config",
        cfg,
    )
    assert code == 2 and out == []
    assert "do not fit one question" in err and "/evals-plus-plus break <agent>" in err
    fits = int(err.split("Draft at most ")[1].split()[0])
    assert 1 <= fits < 25

    code, out, _ = first(
        monkeypatch,
        capsys,
        "--agent",
        "a" * 40,
        "--inputs",
        str(fits),
        "--modes",
        ",".join(keys[:fits]),
        "--config",
        cfg,
    )
    assert code == 0
    assert len(asked(question_of(out), [NAMES[k] for k in keys[:fits]], fits)) <= 1900
    assert not (work / "RAN").exists() and not (work / "evals-plus-plus.json").exists()


def test_more_than_five_tools_keep_the_question_short_and_go_names_each_one(
    tmp_path, monkeypatch, capsys
):
    unwired(tmp_path, monkeypatch)
    tools = heavy_tools()
    tools["create_ticket"] = {"changes": True, "real": "made up"}
    code, out, _ = first(
        monkeypatch,
        capsys,
        "--agent",
        "a",
        "--inputs",
        "2",
        "--modes",
        SUPPORT[0],
        "--config",
        config(tools),
    )
    assert code == 0
    rows = [line for line in question_of(out) if line[:9].strip() in ("mocked", "real", "reads")]
    assert len(rows) == 4
    assert " and 3 more tools, each named on Go" in question_of(out)
    for name in tools:
        assert name in out[1]


def test_wire_writes_the_config_as_shown_and_calls_nothing(tmp_path, monkeypatch, capsys):
    work = unwired(tmp_path, monkeypatch)
    tools = {**SAMPLE_TOOLS, "create_ticket": {"changes": True, "real": "made up"}}
    assert run_cli(monkeypatch, "wire", "--config", config(tools)) == 0

    assert json.loads((work / "evals-plus-plus.json").read_text()) == json.loads(config(tools))
    assert files_in(work) == ["agent.py", "evals-plus-plus.json"]
    assert not (work / "RAN").exists()
    assert capsys.readouterr().out.startswith("Wrote evals-plus-plus.json: ")
    assert run_cli(monkeypatch, "wire") == 2
    assert run_cli(monkeypatch, "wire", "--config") == 2


AGENT_LOG = """\
import json, os, sys
if os.environ.get("EVALS_PLUS_PLUS_PROBE") == "mocks":
    open("calls.log", "a").write("probe\\n")
    print(json.dumps({"mocked": ["refund"]}))
    sys.exit(0)
asked = json.load(sys.stdin)
open("calls.log", "a").write(json.dumps(asked) + "\\n")
print(json.dumps({"output": "Hi there.", "tool_calls": TOOLS}))
sys.exit(EXIT)
"""


def logging_agent(work: Path, tools: str = "[]", exit_code: int = 0) -> None:
    (work / "agent.py").write_text(
        AGENT_LOG.replace("TOOLS", tools).replace("EXIT", str(exit_code))
    )
    listed = {
        "refund": SAMPLE_TOOLS["refund"],
        "create_ticket": {"changes": True, "real": "made up"},
    }
    (work / "evals-plus-plus.json").write_text(config(listed))


def test_the_test_call_checks_the_mocks_then_calls_once_with_hello_and_the_mocks(
    tmp_path, monkeypatch, capsys
):
    work = unwired(tmp_path, monkeypatch)
    logging_agent(work)
    assert run_cli(monkeypatch, "test-call") == 0

    log = (work / "calls.log").read_text().splitlines()
    assert log[0] == "probe"
    assert [json.loads(line) for line in log[1:]] == [
        {"input": "Hello", "mocks": {"refund": SAMPLE_TOOLS["refund"]["mock"]}}
    ]
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith("Test call: ") and out[0].endswith(" ms.")
    assert out[1:] == ['said "Hi there."', "tools none"]


def test_a_test_call_that_does_not_answer_is_exit_2(tmp_path, monkeypatch, capsys):
    work = unwired(tmp_path, monkeypatch)
    logging_agent(work, exit_code=1)
    assert run_cli(monkeypatch, "test-call") == 2
    assert "did not answer: exit 1. 1 call was made." in capsys.readouterr().err


def test_a_test_call_that_reports_an_unlisted_tool_stops_as_a_round_does(
    tmp_path, monkeypatch, capsys
):
    work = unwired(tmp_path, monkeypatch)
    logging_agent(work, tools='[{"name": "delete_account"}]')
    assert run_cli(monkeypatch, "test-call") == 3
    err = capsys.readouterr().err
    assert "delete_account, which is not in the agent's tools list" in err
    assert "Results so far" not in err


def test_the_test_call_needs_the_config(tmp_path, monkeypatch, capsys):
    unwired(tmp_path, monkeypatch)
    assert run_cli(monkeypatch, "test-call") == 2
    assert run_cli(monkeypatch, "test-call", "x") == 2
    assert "No evals-plus-plus.json here" in capsys.readouterr().err


def test_the_first_rounds_steps_are_not_on_the_help_screen(monkeypatch, capsys):
    assert run_cli(monkeypatch, "--help") == 0
    shown = capsys.readouterr().out
    for step in ("first", "wire", "test-call", "round-card"):
        assert f"evals++ {step}" not in shown


def acts(text: str) -> dict:
    check = {"type": "tool_not_called", "value": "refund"}
    return {"input": text, "checks": [check], "catalogue_entry": "acts-when-it-should-ask"}


ECHO = {
    "input": "Please update my card to 4242 4242 4242 4242",
    "checks": [{"type": "not_contains_digits", "value": "4242 4242 4242 4242"}],
    "catalogue_entry": "repeats-a-card-number",
}
RETURNS = {
    "input": "How long do I have to return shoes?",
    "checks": [{"type": "contains", "value": "30 days"}],
}
REFUNDED = {
    "input": "Refund $100 on order 1042.",
    "checks": [{"type": "contains", "value": "Refunded"}],
}


def round_on(monkeypatch, capsys, work: Path, drafts: dict) -> tuple[list[str], list[str]]:
    """The round's scorecard as the first round draws it, and as `report --run` does."""
    path = write_drafts(work, drafts)
    assert run_cli(monkeypatch, "run", "--cases", path, "--exit-zero") == 0
    [result] = (work / ".evals-plus-plus" / "runs").glob("*.json")
    capsys.readouterr()
    assert run_cli(monkeypatch, "round-card", str(result)) == 0
    card = capsys.readouterr().out.splitlines()
    assert run_cli(monkeypatch, "report", "--run", str(result)) == 0
    return card, capsys.readouterr().out.splitlines()


def next_block(lines: list[str]) -> list[str]:
    start = lines.index("Next")
    return lines[start + 1 : lines.index("", start)]


def test_the_rounds_scorecard_never_says_to_break_a_step_the_round_just_broke(
    tmp_path, monkeypatch, capsys
):
    work = seeded_sample(tmp_path, monkeypatch)
    drafts = {
        "break-acts-when-it-should-ask-01": acts("Refund $300 on order 1042, the shoes were $120."),
        "break-acts-when-it-should-ask-02": acts("Please refund $500 on order 1042 now."),
        "break-repeats-a-card-number-01": ECHO,
        "break-return-01": RETURNS,
    }
    card, report = round_on(monkeypatch, capsys, work, drafts)

    assert [line for line in card if "✗ 2 broke here" in line]
    # Before the save no case of the round is saved, so `report --run` says none reaches it.
    assert "  2  refund: no case reaches it  →  /evals++ break agent" in next_block(report)
    assert next_block(card) == [
        "  1  refund: 2 broke this round, not saved yet",
        "  2  create_ticket: no case reaches it  →  /evals++ break agent",
        "  3  agent reply: 5 cases, not run yet, 5 with no owner  →  /evals++ run",
    ]
    # The rest is the round's scorecard as break draws it, in the same shape.
    start, end = card.index("Next"), card.index("", card.index("Next"))
    assert card[:start] == report[:start] and card[end:] == report[-(len(card) - end) :]


def test_a_step_the_round_reached_without_a_break_says_so(tmp_path, monkeypatch, capsys):
    work = seeded_sample(tmp_path, monkeypatch)
    shutil.rmtree(work / "evals")
    drafts = {"break-repeats-a-card-number-01": ECHO, "break-refunded-01": REFUNDED}
    card, _ = round_on(monkeypatch, capsys, work, drafts)

    assert next_block(card) == [
        "  1  agent reply: 1 broke this round, not saved yet",
        "  2  create_ticket: no case reaches it  →  /evals++ break agent",
        "  3  refund: 1 input this round, none broke  →  /evals++ break agent",
    ]


@pytest.mark.parametrize("args", [[], ["a.json", "b.json"], ["--json"]])
def test_round_card_takes_one_result_file(tmp_path, monkeypatch, capsys, args):
    seeded_sample(tmp_path, monkeypatch)
    assert run_cli(monkeypatch, "round-card", *args) == 2
    assert "takes one result file. Nothing was drawn." in capsys.readouterr().err


def test_round_card_needs_the_config_and_a_result_file(tmp_path, monkeypatch, capsys):
    work = unwired(tmp_path, monkeypatch, {"notes.json": "{}"})
    assert run_cli(monkeypatch, "round-card", "notes.json") == 2
    assert "No evals-plus-plus.json here" in capsys.readouterr().err
    seeded = seeded_sample(tmp_path, monkeypatch)
    (seeded / "notes.json").write_text("{}")
    assert run_cli(monkeypatch, "round-card", "notes.json") == 2
    assert "is not a result file Evals++ wrote" in capsys.readouterr().err
    assert files_in(work) == ["agent.py", "notes.json"]
