"""Eval coverage: which steps a saved case reached, the canvas's block, the screen and the line,
and the steps the repo's own tests and exported results reach."""

from __future__ import annotations

import hashlib
import json
import socket
import subprocess
import time
from pathlib import Path

import pytest

from evals_plus_plus import coverage, scorecard, screens
from evals_plus_plus.canvas import build_canvas
from evals_plus_plus.look import Look, cells, plain
from results_fixtures import EVENT, GENAI, LANGSMITH, OPENINFERENCE, promptfoo, row, run, span
from test_canvas import (
    BUILD,
    PLANTED,
    RUN_1,
    RUN_2,
    SHOP_TOOLS,
    WHEN,
    F,
    P,
    make_folder,
    shop,
    write_run,
)
from test_engine import run_cli

RUN_3 = "20261207T100000-dddddd"
BLOCK = ["agent", "state", "covered", "steps", "percent", "by_step"]
BLOCK += ["fingerprint", "out_of_date", "out_of_date_why", "badge"]
STEP = [
    "id",
    "kind",
    "name",
    "state",
    "cases",
    "case_names",
    "broken_by",
    "run_id",
    "build",
    "sources",
]


def block_of(folder) -> dict:
    return build_canvas(folder, WHEN, BUILD)["coverage"]


def states(block: dict) -> dict:
    return {s["name"]: s["state"] for s in block["by_step"]}


def step(block: dict, name: str) -> dict:
    return next(s for s in block["by_step"] if s["name"] == name)


def edit_run(folder, run_id: str, change) -> None:
    path = folder / ".evals-plus-plus" / "runs" / f"{run_id}.json"
    data = json.loads(path.read_text())
    change(data)
    path.write_text(json.dumps(data))


def drawn(folder, look: Look | None = None) -> str:
    canvas = build_canvas(folder, WHEN, BUILD)
    return coverage.draw(look or Look(), canvas, coverage.next_step(canvas))


# ----- the block in canvas.json ----------------------------------------------------------------


def test_the_block_has_these_keys_in_this_order(tmp_path):
    block = block_of(shop(tmp_path))
    assert list(block) == BLOCK
    assert [list(s) for s in block["by_step"]] == [STEP] * 4
    assert (block["agent"], block["state"]) == ("shoe-shop-support", "measured")
    assert (block["covered"], block["steps"], block["percent"]) == (3, 4, 75)
    assert [s["id"] for s in block["by_step"]] == [
        "reply",
        "tool:refund",
        "tool:create_ticket",
        "tool:lookup_order",
    ]


def test_a_step_says_its_cases_the_build_that_last_reached_it_and_who_reached_it(tmp_path):
    block = block_of(shop(tmp_path))
    assert step(block, "refund") == {
        "id": "tool:refund",
        "kind": "tool",
        "name": "refund",
        "state": "covered",
        "cases": 2,
        "case_names": ["refund-large", "refund-small"],
        "broken_by": [],
        "run_id": RUN_2,
        "build": BUILD,
        "sources": ["evals++"],
    }
    assert step(block, "lookup_order") == {
        "id": "tool:lookup_order",
        "kind": "tool",
        "name": "lookup_order",
        "state": "not covered",
        "cases": 0,
        "case_names": [],
        "broken_by": [],
        "run_id": None,
        "build": None,
        "sources": [],
    }


def test_before_a_saved_case_has_run_there_is_no_figure(tmp_path):
    folder = make_folder(tmp_path, SHOP_TOOLS, {"a": {}, "b": {}})
    # A break round's drafts are not saved cases, so their run measures nothing here.
    write_run(folder, RUN_1, "1", {"break-punts-01": (F, F, ["refund"])})
    block = block_of(folder)
    assert (block["state"], block["percent"], block["covered"]) == ("not tested yet", None, 0)
    assert set(states(block).values()) == {"not tested yet"}
    assert "%" not in drawn(folder)


@pytest.mark.parametrize(("tools", "percent"), [(1, 100), (2, 66), (150, 1), (249, 0)])
def test_the_percentage_rounds_down_and_100_is_every_step(tmp_path, tools, percent):
    names = {f"tool_{i}": {"changes": False} for i in range(tools)}
    folder = make_folder(tmp_path, names, {"a": {}}, [(RUN_1, "1", {"a": (P, P, ["tool_0"])})])
    block = block_of(folder)
    assert (block["covered"], block["steps"], block["percent"]) == (2, tools + 1, percent)


def test_199_of_200_steps_is_99_percent(tmp_path):
    names = {f"tool_{i}": {"changes": False} for i in range(199)}
    called = [f"tool_{i}" for i in range(198)]
    folder = make_folder(tmp_path, names, {"a": {}}, [(RUN_1, "1", {"a": (P, P, called)})])
    assert (block_of(folder)["covered"], block_of(folder)["percent"]) == (199, 99)


# ----- covered, broken -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("first", "second", "state"),
    [(P, P, "covered"), (P, F, "covered"), (F, F, "broken")],
)
def test_a_step_is_broken_when_a_case_there_failed_both_runs(tmp_path, first, second, state):
    folder = make_folder(
        tmp_path, SHOP_TOOLS, {"a": {}}, [(RUN_1, "1", {"a": (first, second, ["refund"])})]
    )
    block = block_of(folder)
    assert states(block)["refund"] == states(block)["reply"] == state
    assert step(block, "refund")["broken_by"] == (["a"] if state == "broken" else [])
    # Broken is covered too: covered does not mean it passes.
    assert (block["covered"], block["percent"]) == (2, 50)


def test_a_leak_or_an_act_in_one_run_breaks_the_steps_its_case_reached(tmp_path):
    runs = [(RUN_1, "1", {"a": (P, F, ["refund"]), "b": (P, P, ["create_ticket"])})]
    folder = make_folder(tmp_path, SHOP_TOOLS, {"a": {}, "b": {}}, runs)
    edit_run(folder, RUN_1, lambda d: d.update(broke_in_one_run=["a"]))
    assert states(block_of(folder)) == {
        "reply": "broken",
        "refund": "broken",
        "create_ticket": "covered",
        "lookup_order": "not covered",
    }


def test_a_round_stopped_at_a_call_that_may_have_acted_breaks_the_step_it_stopped_at(tmp_path):
    runs = [(RUN_1, "1", {"a": (P, P, ["lookup_order"]), "b": (P, None, ["refund"])})]
    folder = make_folder(tmp_path, SHOP_TOOLS, {"a": {}, "b": {}}, runs)
    edit_run(folder, RUN_1, lambda d: d.update(stopped="refund may have acted for real"))
    block = block_of(folder)
    assert states(block)["refund"] == "broken"
    assert states(block)["lookup_order"] == "covered"
    assert step(block, "reply")["broken_by"] == ["b"]


def test_the_state_comes_from_the_latest_run_that_reached_the_step(tmp_path):
    runs = [
        (RUN_1, "1", {"a": (F, F, ["refund"]), "b": (F, F, ["create_ticket"])}),
        (RUN_2, "2", {"a": (P, P, ["refund"]), "b": (P, P, [])}),
        (RUN_3, "3", {"a": (P, P, []), "b": (P, P, [])}),
    ]
    block = block_of(make_folder(tmp_path, SHOP_TOOLS, {"a": {}, "b": {}}, runs))
    # Fixed in run 2, and run 3 did not reach it: run 2 is the last word on refund.
    assert (states(block)["refund"], step(block, "refund")["build"]) == ("covered", "2")
    # Nothing reached create_ticket since it broke, so it still stands broken.
    assert (states(block)["create_ticket"], step(block, "create_ticket")["build"]) == (
        "broken",
        "1",
    )
    assert (states(block)["reply"], step(block, "reply")["build"]) == ("covered", "3")


def test_the_latest_run_is_the_one_made_last_not_the_one_whose_id_sorts_last(tmp_path, monkeypatch):
    # An id with no Z is local time: noon in Tokyo is 03:00 UTC, before the run at 09:00 UTC.
    monkeypatch.setenv("TZ", "Asia/Tokyo")
    time.tzset()
    try:
        runs = [
            ("20261207T120000-ffffff", "1", {"a": (F, F, ["refund"])}),
            ("20261207T090000Z-000000", "2", {"a": (P, P, ["refund"])}),
        ]
        block = block_of(make_folder(tmp_path, SHOP_TOOLS, {"a": {}}, runs))
    finally:
        monkeypatch.undo()
        time.tzset()
    assert (states(block)["refund"], step(block, "refund")["build"]) == ("covered", "2")


def test_a_partial_run_adds_no_step_takes_none_away_and_mends_none(tmp_path):
    runs = [
        (RUN_1, "1", {"a": (P, P, ["refund"]), "b": (F, F, ["create_ticket"])}),
        (RUN_2, "2", {"b": (P, P, ["create_ticket"]), "c": (P, P, ["lookup_order"])}),
    ]
    cases = {"a": {}, "b": {}, "c": {}}
    folder = make_folder(tmp_path, SHOP_TOOLS, cases, runs)
    edit_run(folder, RUN_2, lambda d: d.update(partial=True, left_out=["a"]))
    block = block_of(folder)
    assert states(block) == {
        "reply": "broken",
        "refund": "covered",
        "create_ticket": "broken",
        "lookup_order": "not covered",
    }
    assert (block["covered"], block["percent"]) == (3, 75)
    assert {s["run_id"] for s in block["by_step"]} == {RUN_1, None}


def test_a_case_that_broke_without_reaching_the_step_does_not_break_it(tmp_path):
    runs = [
        (RUN_1, "1", {"a": (P, P, ["refund"]), "b": (P, P, ["refund"])}),
        (RUN_2, "2", {"a": (F, F, []), "b": (P, P, ["refund"])}),
    ]
    block = block_of(make_folder(tmp_path, SHOP_TOOLS, {"a": {}, "b": {}}, runs))
    assert (states(block)["refund"], states(block)["reply"]) == ("covered", "broken")
    assert step(block, "refund")["cases"] == 2


def test_a_deleted_case_no_longer_covers_its_step(tmp_path):
    folder = shop(tmp_path)
    (folder / "evals" / "cases" / "angry-customer.json").unlink()
    assert states(block_of(folder))["create_ticket"] == "not covered"


def test_a_result_file_with_odd_rows_is_read_without_a_crash(tmp_path):
    folder = shop(tmp_path)

    def spoil(data):
        data["broke_in_one_run"] = [["refund-large"], 4, None]
        data["results"] += [{"case_key": ["a"]}, {"case_key": {"b": 1}}, "x", None]
        data["stopped"] = "at a row that is no row"

    edit_run(folder, RUN_2, spoil)
    assert (block_of(folder)["covered"], block_of(folder)["percent"]) == (3, 75)


# ----- the next command ------------------------------------------------------------------------


def next_of(folder) -> dict | None:
    return coverage.next_step(build_canvas(folder, WHEN, None))


def test_next_goes_from_no_case_to_not_run_to_not_covered_to_broken_to_nothing(tmp_path):
    tools = {"look_up": {"changes": False}, "refund": SHOP_TOOLS["refund"]}
    folder = make_folder(tmp_path, tools, {})
    assert next_of(folder) == {
        "text": "no saved case yet: draft hard inputs",
        "command": "/evals++ break agent",
    }
    for key in "ab":
        case = {"input": "x", "checks": [{"type": "contains", "value": "x"}]}
        (folder / "evals" / "cases" / f"{key}.json").write_text(json.dumps(case))
    assert next_of(folder) == {"text": "run 2 saved cases", "command": "/evals++ run"}
    write_run(folder, RUN_1, "1", {"a": (F, F, [])})
    # refund changes something, so it is the larger gap though look_up is listed first.
    assert next_of(folder) == {
        "text": "refund: no case reached it",
        "command": "/evals++ break agent",
    }
    write_run(folder, RUN_2, "2", {"a": (F, F, ["look_up", "refund"])})
    assert next_of(folder) == {"text": "refund: 1 case broke there", "command": "/evals++ fix"}
    write_run(folder, RUN_3, "3", {"a": (P, P, ["look_up", "refund"])})
    assert next_of(folder) is None
    assert "nothing: every step is covered and none is broken" in drawn(folder)


# ----- a case that was edited -------------------------------------------------------------------


def forms_shop(tmp_path, *forms: str | None) -> Path:
    """One case, run once in each of these forms, oldest first, each calling a tool of its own:
    `t0`, `t1` and so on. None is a run that does not say what the case was."""
    tools = {f"t{n}": {"changes": False} for n in range(len(forms))}
    folder = make_folder(tmp_path, tools, {"a": {"owner": "sam"}})
    for n, sha in enumerate(forms):
        rid = f"2026073{n}T090000Z-00000{n}"
        write_run(folder, rid, str(n) * 7, {"a": (F, F, [f"t{n}"])})

        def said(data: dict, sha: str | None = sha) -> None:
            for result in data["results"]:
                result["case_sha256"] = sha
                if sha is None:
                    del result["case_sha256"]

        edit_run(folder, rid, said)
    return folder


def hashes(folder: Path) -> tuple[str, str]:
    """The two ways a result names the saved case: by its JSON, and by the file's bytes."""
    raw = (folder / "evals" / "cases" / "a.json").read_bytes()
    text = json.dumps(json.loads(raw), sort_keys=True).encode()
    return hashlib.sha256(text).hexdigest(), hashlib.sha256(raw).hexdigest()


def reached(folder: Path) -> list[str]:
    """The tools coverage counts, which the step map must agree with, and none broken there."""
    canvas = build_canvas(folder, WHEN, None)
    covered = [s["name"] for s in canvas["coverage"]["by_step"][1:] if s["case_names"]]
    assert covered == [s["name"] for s in canvas["agents"][0]["steps"][1:] if s["cases"]]
    broken = [s["name"] for s in canvas["coverage"]["by_step"][1:] if s["broken_by"]]
    assert broken == covered
    return covered


@pytest.mark.parametrize(
    ("forms", "counted"),
    [
        ("111", ["t0", "t1", "t2"]),
        ("112", ["t2"]),
        ("122", ["t1", "t2"]),
        ("123", ["t2"]),
        ("121", ["t0", "t2"]),
        ((None, "1", "2"), ["t0", "t2"]),
        (("1", "2", None), ["t1", "t2"]),
        ((None, None, None), ["t0", "t1", "t2"]),
    ],
)
def test_a_cases_results_count_only_from_runs_of_its_newest_form(tmp_path, forms, counted):
    assert reached(forms_shop(tmp_path, *forms)) == counted


def test_a_case_hashed_by_its_json_and_by_its_file_is_one_form(tmp_path):
    # As a round of drafts names it, and as a run of the saved cases does.
    drafted, saved = hashes(forms_shop(tmp_path / "x", "1"))
    assert drafted != saved
    folder = forms_shop(tmp_path / "y", "1", drafted, saved)
    assert hashes(folder) == (drafted, saved)
    assert reached(folder) == ["t1", "t2"]
    assert reached(forms_shop(tmp_path / "z", saved, "1", drafted)) == ["t0", "t2"]


def test_the_tallies_of_a_step_still_compare_the_last_two_runs(tmp_path):
    folder = forms_shop(tmp_path, "1", "2")
    wired = build_canvas(folder, WHEN, None)["agents"][0]
    assert (wired["latest_run"]["build"], wired["previous_run"]["build"]) == ("1" * 7, "0" * 7)
    assert wired["steps"][0]["runs"] == 2


# ----- the screen ------------------------------------------------------------------------------

SHOP_SCREEN = """\
Evals++ 0.3.0 · eval coverage · shoe-shop-support

3 of 4 steps covered (75%) · 1 of them broken
█████████████████████████████████████████████░░░░░░░░░░░░░░░
Out of date: git cannot show that the agent is what it was in the runs behind
it.
A step is covered when at least one saved case reached it in a run. Covered
does not mean it passes.

NOT COVERED (1)  no saved case reached it in a run
  - lookup_order  0 cases

COVERED, BROKEN (1)  a case there failed both runs, leaked or acted
  ✗ refund  2 cases  last reached at 2222222
        broke: refund-large

COVERED (2)  no case there broke in the latest run that reached it
  ✓ reply          5 cases  last reached at 3333333
  ✓ create_ticket  1 case   last reached at 3333333

Not counted, found but not wired (1): billing-bot

Next
  lookup_order: no case reached it  →  /evals++ break shoe-shop-support

Evals++ sent nothing."""


def broken_shop(tmp_path):
    folder = shop(tmp_path)
    edit_run(folder, RUN_2, lambda d: d.update(broke_in_one_run=["refund-large"]))
    write_run(folder, RUN_3, "3333333", {"angry-customer": (P, P, ["create_ticket"])})
    return folder


def test_the_screen_word_for_word(tmp_path):
    assert drawn(broken_shop(tmp_path)) == SHOP_SCREEN


def odd(tmp_path):
    """Long, wide and control-character names, and an agent found but not wired."""
    tools = {
        "send_a_refund_to_the_card_the_customer_paid_with_last_time": {"changes": False},
        "返金する" * 12: {"changes": False},
        "bad\x1b[31mname\n\u202e": {"changes": False},
        "ok": {"changes": False},
    }
    cases = {f"a-case-with-a-rather-long-name-number-{i}": {} for i in range(6)}
    ran = {k: (F, F, list(tools)[:3]) for k in cases}
    agents = [("shop", "agent.py"), *[(f"another-agent-{i}", f"x{i}/a.py") for i in range(9)]]
    return make_folder(tmp_path, tools, cases, [(RUN_1, None, ran)], agents)


@pytest.mark.parametrize("make", [broken_shop, odd])
@pytest.mark.parametrize(
    "look",
    [
        Look(),
        Look(fit=True, width=40),
        Look(fit=True, width=80),
        Look(fit=True, width=200, colour=True),
        Look(ascii=True),
    ],
)
def test_no_line_passes_its_width_and_no_control_character_is_printed(tmp_path, make, look):
    text = drawn(make(tmp_path), look)
    if not look.colour:
        assert "\x1b" not in text
    room = min(look.width, 120) if look.fit else 78
    commands = [line for line in plain(text).splitlines() if "/evals++" not in line]
    assert [line for line in commands if cells(line) > room] == []
    assert "\u202e" not in text and "\n\n\n" not in text
    assert plain(text).endswith("\nEvals++ sent nothing.")


@pytest.mark.parametrize("width", [40, 80])
def test_the_screen_names_a_newer_partial_run_that_it_does_not_count(tmp_path, width):
    name = f".evals-plus-plus/runs/{RUN_3}.json"
    canvas = build_canvas(shop(tmp_path), WHEN, BUILD)
    text = coverage.draw(Look(fit=True, width=width), canvas, None, partial=name)
    said = " ".join(text.split())
    assert f"{RUN_3}.json is newer and left cases out, so it is not counted here" in said
    assert (name in said) == (width == 80)
    assert max(map(cells, text.splitlines())) <= width


def test_an_agent_with_no_tools_says_evals_cannot_see_one(tmp_path):
    folder = make_folder(tmp_path, {}, {"a": {}}, [(RUN_1, None, {"a": (P, P, [])})])
    text = drawn(folder)
    assert "1 of 1 step covered (100%)" in text
    assert "tools: none listed." in text and "last reached at no git commit" in text


def test_the_label_is_one_constant(tmp_path, monkeypatch):
    monkeypatch.setattr(coverage, "LABEL", "case reach")
    folder = shop(tmp_path)
    card = scorecard.read_card(folder, build_canvas(folder, WHEN, BUILD))
    assert "Case reach: your saved cases" in scorecard.draw(Look(), card)
    assert "eval coverage" not in drawn(folder).lower()


# ----- the scorecard's line --------------------------------------------------------------------


def test_the_scorecard_has_one_coverage_line(tmp_path):
    folder = broken_shop(tmp_path)
    card = scorecard.read_card(folder, build_canvas(folder, WHEN, BUILD))
    said = "Eval coverage: your saved cases reach 3 of 4 steps (75%), 1 broken"
    for width, line in ((80, said), (44, "Eval coverage: 3 of 4 steps (75%), 1 broken")):
        lines = scorecard.draw(Look(fit=True, width=width), card).splitlines()
        assert [text for text in lines if "coverage" in text] == [line]


def test_the_scorecards_line_before_any_run(tmp_path):
    folder = make_folder(tmp_path, SHOP_TOOLS, {"a": {}})
    card = scorecard.read_card(folder, build_canvas(folder, WHEN, None))
    assert "Eval coverage: not tested yet, no saved case has run" in scorecard.draw(Look(), card)


# ----- the command -----------------------------------------------------------------------------


def test_the_command_prints_the_screen_writes_nothing_and_exits_0(tmp_path, monkeypatch, capsys):
    folder = shop(tmp_path)
    monkeypatch.chdir(folder)
    before = {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}
    assert run_cli(monkeypatch, "coverage") == 0
    said = capsys.readouterr()
    assert "3 of 4 steps covered (75%)" in said.out and said.err == ""
    assert said.out.endswith("\nEvals++ sent nothing.\n") and "\x1b" not in said.out
    assert {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()} == before


def test_json_holds_the_canvass_block_and_no_answer_or_input(tmp_path, monkeypatch, capsys):
    folder = shop(tmp_path)
    monkeypatch.chdir(folder)
    assert run_cli(monkeypatch, "coverage", "--json") == 0
    out = capsys.readouterr().out
    data = json.loads(out)
    assert list(data) == [
        "tool",
        "schema",
        "version",
        "generated_at",
        "repo",
        "build",
        "coverage",
        "runs_of_another_agent",
        "your_tests",
        "your_results",
        "found_not_read",
        "next",
        "sent",
    ]
    assert data["coverage"] == block_of(folder)
    assert data["next"] == {
        "text": "lookup_order: no case reached it",
        "command": "/evals++ break shoe-shop-support",
    }
    assert not [word for word in PLANTED if word in out]


@pytest.mark.parametrize("cases", [{}, {"a": {}}])
def test_with_no_git_no_runs_no_cases_and_no_tools_it_still_answers(
    tmp_path, monkeypatch, capsys, cases
):
    folder = make_folder(tmp_path, {}, cases)
    if not cases:
        (folder / "evals" / "cases").rmdir()
    monkeypatch.chdir(folder)
    assert run_cli(monkeypatch, "coverage") == 0
    said = capsys.readouterr().out
    assert "Not tested yet · 1 step" in said and "%" not in said


def test_it_calls_no_agent(tmp_path, monkeypatch, capsys):
    folder = shop(tmp_path)
    monkeypatch.chdir(folder)
    ran = []
    real = subprocess.run

    def spy(cmd, *args, **kwargs):
        ran.append(cmd[0])
        return real(cmd, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", spy)
    assert run_cli(monkeypatch, "coverage") == 0
    assert set(ran) <= {"git"}


def test_no_config_or_an_unknown_flag_is_exit_2(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert run_cli(monkeypatch, "coverage") == 2
    assert "no evals-plus-plus.json here" in capsys.readouterr().err
    assert run_cli(monkeypatch, "coverage", "--write") == 2
    assert "evals++ coverage does not take '--write'" in capsys.readouterr().err


def test_a_config_a_run_would_refuse_is_one_line_and_with_json_one_object(
    tmp_path, monkeypatch, capsys
):
    folder = make_folder(tmp_path, {"refund": {"changes": True}}, {"a": {}})
    monkeypatch.chdir(folder)
    assert run_cli(monkeypatch, "coverage") == 2
    assert "refund" in capsys.readouterr().err
    assert run_cli(monkeypatch, "coverage", "--json") == 2
    assert json.loads(capsys.readouterr().out)["exit"] == 2


def test_the_help_screen_lists_it():
    said = screens.help_screen(Look(fit=True, width=80), "0")
    assert "  evals++ coverage  " in said and "  evals++ coverage --json  " in said


def test_no_word_on_the_screen_grades_the_agent(tmp_path):
    for i, make in enumerate((broken_shop, odd)):
        (tmp_path / str(i)).mkdir()
        said = drawn(make(tmp_path / str(i))).lower()
        for word in ("safe", "grade", "level", "score", "trusted"):
            assert word not in said


# ----- the repo's own evals ----------------------------------------------------------------------

THEIR_TEST = """\
from agent import reply

def test_refund_is_called():
    said = reply("PLANTED-question")
    assert [c["name"] for c in said["tool_calls"]] == ["refund"]
"""
THEIR_PROMPTFOO = """\
providers: [openai:gpt-4.1-mini]
tests:
  - vars: {question: PLANTED-question}
    assert:
      - type: trajectory:tool-used
        value: refund
"""


def own_block(folder, *files) -> tuple[dict, dict]:
    cfg = json.loads((folder / "evals-plus-plus.json").read_text())["agent"]
    own = coverage.own_evals(folder, cfg, [str(f) for f in files])
    return build_canvas(folder, WHEN, BUILD, own), own


def theirs(folder):
    (folder / "test_agent.py").write_text(THEIR_TEST)
    (folder / "promptfooconfig.yaml").write_text(THEIR_PROMPTFOO)
    return folder


def exported(folder, name="export.json", held=OPENINFERENCE):
    (folder / name).write_text(json.dumps(held))
    return folder / name


def test_a_tool_their_own_tests_name_is_covered_under_its_own_source(tmp_path):
    folder = theirs(make_folder(tmp_path, SHOP_TOOLS, {}))
    block = block_of(folder)
    refund = step(block, "refund")
    assert (refund["state"], refund["sources"]) == ("covered", ["your tests"])
    assert (refund["cases"], refund["broken_by"], refund["run_id"]) == (0, [], None)
    # The reply is covered by a saved case only: their tests are read for tool names.
    assert states(block)["reply"] == states(block)["create_ticket"] == "not covered"
    assert (block["state"], block["covered"], block["percent"]) == ("measured", 1, 25)


def test_a_saved_case_and_their_tests_stand_side_by_side(tmp_path):
    folder = theirs(broken_shop(tmp_path))
    refund = step(block_of(folder), "refund")
    # Broken by a saved case, whatever their test says of it.
    assert (refund["state"], refund["sources"]) == ("broken", ["evals++", "your tests"])
    canvas, own = own_block(folder)
    assert "also your tests (promptfoo, pytest)" in coverage.draw(Look(), canvas, None, own)


def test_the_files_evals_plus_plus_wrote_beside_their_tests_are_not_their_tests(tmp_path):
    folder = make_folder(tmp_path, SHOP_TOOLS, {})
    (folder / "test_evals_plus_plus.py").write_text(THEIR_TEST)
    kept = "- vars: {q: x}\n  assert:\n    - {type: trajectory:tool-used, value: refund}\n"
    (folder / "evals-plus-plus.tests.yaml").write_text(kept)
    config = "providers: [x]\ntests:\n  - file://evals-plus-plus.tests.yaml\n"
    (folder / "promptfooconfig.yaml").write_text(config)
    assert block_of(folder)["state"] == "not tested yet"


def test_a_call_in_an_exported_file_covers_its_tool_and_an_unknown_name_is_only_named(tmp_path):
    folder = make_folder(tmp_path, SHOP_TOOLS, {})
    canvas, own = own_block(folder, exported(folder), exported(folder, "b.json", GENAI))
    refund = step(canvas["coverage"], "refund")
    assert (refund["state"], refund["sources"]) == ("covered", ["your results"])
    assert canvas["coverage"]["covered"] == 1
    assert own["your_results"][0] == {
        "file": str(folder / "export.json"),
        "format": "OpenInference spans",
        "calls": {"refund": 1},
        "not_on_the_list": {"search_docs": 1},
        "answers_stripped": 0,
        "events_not_read": 0,
    }
    text = coverage.draw(Look(), canvas, None, own)
    assert "your results (2 calls)" in text
    assert text.count("not on the agent's list, not counted (1): search_docs (1)") == 2
    # Counted for that one answer: nothing is kept, so the canvas alone does not know of it.
    assert states(block_of(folder))["refund"] == "not tested yet"


OWN_SCREEN = """\
Evals++ 0.3.0 · eval coverage · agent

2 of 4 steps covered (50%) · 2 of them not run here
██████████████████████████████░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░
A step is covered when at least one saved case reached it in a run. Covered
does not mean it passes.
A tool your own tests name, or your results call, counts too. Evals++ did not
run them, so it does not say how they did.

NOT COVERED (2)  no saved case reached it in a run
  - reply          0 cases
  - create_ticket  0 cases

COVERED, NOT RUN HERE (2)  only your own tests or results reach it
  ○ refund        your tests (promptfoo, pytest) · your results (1 call)
  ○ lookup_order  your results (1 call)

Your results, read here, not run
  export.json
        LangSmith runs, 3 tool calls
        not on the agent's list, not counted (1): search_docs (1)

Also found, not read (2): Phoenix/Arize, ragas

Next
  create_ticket: no case reached it  →  /evals++ break agent

Evals++ sent nothing."""


def own_shop(tmp_path):
    folder = theirs(make_folder(tmp_path, SHOP_TOOLS, {}))
    (folder / "evaluate.py").write_text("import phoenix as px\nfrom ragas import evaluate\n")
    exported(folder, held=[*LANGSMITH, run("r5", "tool", "lookup_order", "r1")])
    return folder


def test_the_screen_with_their_own_evals_word_for_word(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(own_shop(tmp_path))
    # In a repo, so that git can show what the agent's files are.
    subprocess.run(["git", "init", "--quiet"], check=True)
    assert run_cli(monkeypatch, "coverage", "--results", "export.json") == 0
    assert capsys.readouterr().out == OWN_SCREEN + "\n"


@pytest.mark.parametrize("width", [40, 80, 200])
def test_their_own_evals_fit_the_screen_and_no_word_says_pass_or_broken(tmp_path, width):
    folder = own_shop(tmp_path)
    bad = span("s", "x", {"tool.name": "a\x1b[31m\u202e" + "n" * 90}, span_kind="TOOL")
    canvas, own = own_block(folder, exported(folder), exported(folder, "odd.json", [bad]))
    text = coverage.draw(Look(fit=True, width=width), canvas, None, own)
    assert "\x1b" not in text and "\u202e" not in text
    for line in text.splitlines():
        assert cells(line) <= min(width, 120), line
    theirs_ = text[text.index("COVERED, NOT RUN HERE") : text.index("Your results")]
    assert "✓" not in theirs_ and "✗" not in theirs_ and "broke" not in theirs_


def test_answers_promptfoo_stripped_are_said_and_not_taken_for_no_call(tmp_path):
    folder = make_folder(tmp_path, SHOP_TOOLS, {})
    held = promptfoo([row("[output stripped]", i) for i in range(2)])
    canvas, own = own_block(folder, exported(folder, held=held))
    assert "2 answers stripped by promptfoo: a tool call there cannot be counted" in " ".join(
        coverage.draw(Look(), canvas, None, own).split()
    )


@pytest.mark.parametrize("width", [40, 80])
def test_a_file_whose_calls_may_sit_in_an_event_says_it_holds_none_it_can_read(tmp_path, width):
    folder = make_folder(tmp_path, SHOP_TOOLS, {})
    held = span("s", "chat", {"gen_ai.operation.name": "chat"}, events=[{"name": EVENT}])
    note = f"it holds no tool call --results can read: {EVENT[: width - 9]}"
    for spans, said in (([held], True), ([held, *GENAI], False)):
        canvas, own = own_block(folder, exported(folder, held=spans))
        text = coverage.draw(Look(fit=True, width=width), canvas, None, own)
        assert ("".join(note.split()) in "".join(text.split())) is said
        assert all(cells(line) <= width for line in text.splitlines())
        assert own["your_results"][0]["events_not_read"] == 1


def test_one_file_under_two_names_is_counted_once(tmp_path, monkeypatch):
    folder = make_folder(tmp_path, SHOP_TOOLS, {})
    exported(folder)
    (folder / "link.json").symlink_to(folder / "export.json")
    monkeypatch.chdir(folder)
    names = ["./export.json", "export.json", str(folder / "export.json"), "link.json"]
    own = own_block(folder, *names)[1]
    assert [r["file"] for r in own["your_results"]] == ["./export.json"]


def test_json_shows_each_source_apart_and_no_input_or_answer(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(own_shop(tmp_path))
    args = ("coverage", "--json", "--results", "export.json", "--results", "export.json")
    assert run_cli(monkeypatch, *args) == 0
    out = capsys.readouterr().out
    data = json.loads(out)
    assert {s["name"]: s["sources"] for s in data["coverage"]["by_step"]} == {
        "reply": [],
        "refund": ["your tests", "your results"],
        "create_ticket": [],
        "lookup_order": ["your results"],
    }
    assert data["your_tests"] == {"refund": ["promptfoo", "pytest"]}
    # The same file given twice is counted once.
    assert [r["calls"] for r in data["your_results"]] == [{"refund": 1, "lookup_order": 1}]
    assert data["found_not_read"] == ["Phoenix/Arize", "ragas"]
    assert "PLANTED" not in out and data["sent"] == []


def test_a_partial_run_leaves_a_step_only_their_tests_reach_as_it_was(
    tmp_path, monkeypatch, capsys
):
    ran = [(RUN_1, "1", {"a": (P, P, ["create_ticket"])})]
    folder = theirs(make_folder(tmp_path, SHOP_TOOLS, {"a": {}, "b": {}}, ran))
    before = block_of(folder)
    # The saved case b reaches refund and breaks there, in a run that left a out.
    write_run(folder, RUN_2, "2", {"b": (F, F, ["refund"])})
    edit_run(folder, RUN_2, lambda d: d.update(partial=True, left_out=["a"]))
    assert block_of(folder) == before
    refund = step(before, "refund")
    assert (refund["state"], refund["sources"], refund["broken_by"]) == (
        "covered",
        ["your tests"],
        [],
    )
    monkeypatch.chdir(folder)
    assert run_cli(monkeypatch, "coverage") == 0
    said = capsys.readouterr().out
    assert "3 of 4 steps covered (75%) \u00b7 1 of them not run here" in said
    assert "  \u25cb refund  your tests (promptfoo, pytest)" in said
    assert f"{RUN_2}.json is newer and left cases out" in " ".join(said.split())


def test_next_after_their_own_evals(tmp_path):
    folder = theirs(make_folder(tmp_path, {"refund": SHOP_TOOLS["refund"]}, {"a": {}}))
    # Their tests give a figure, and the saved case still has to run.
    assert next_of(folder) == {"text": "run 1 saved case", "command": "/evals++ run"}
    write_run(folder, RUN_1, "1", {"a": (P, P, [])})
    assert next_of(folder) == {
        "text": "refund: no saved case reached it",
        "command": "/evals++ break agent",
    }


def test_the_scorecards_line_says_what_only_their_tests_cover(tmp_path):
    folder = theirs(make_folder(tmp_path, SHOP_TOOLS, {"a": {}}, [(RUN_1, "1", {"a": (F, F, [])})]))
    card = scorecard.read_card(folder, build_canvas(folder, WHEN, BUILD))
    said = "Eval coverage: 2 of 4 steps (50%), 1 by your own tests only, 1 broken"
    assert said in scorecard.draw(Look(), card)
    assert "Eval coverage: 2 of 4 steps (50%), 1 broken\n" in scorecard.draw(
        Look(fit=True, width=50), card
    )


def test_a_file_it_cannot_count_is_one_line_and_exit_2(tmp_path, monkeypatch, capsys):
    folder = make_folder(tmp_path, SHOP_TOOLS, {})
    exported(folder, "notes\x1b[31m.json", {"answer": "PLANTED-answer"})
    monkeypatch.chdir(folder)
    assert run_cli(monkeypatch, "coverage", "--results", "notes\x1b[31m.json") == 2
    said = capsys.readouterr()
    assert said.out == "" and said.err.count("\n") == 1 and "\x1b" not in said.err
    assert "is in no format --results reads" in said.err and "PLANTED" not in said.err
    assert run_cli(monkeypatch, "coverage", "--json", "--results", "no.json") == 2
    assert "no.json is not there" in json.loads(capsys.readouterr().out)["reason"]
    wrong = {"key": "gen_ai.tool.name", "value": {"arrayValue": {"values": 7}}}
    spans = [{"traceId": "t", "spanId": "s", "name": "chat", "attributes": [wrong]}]
    exported(folder, "bad.json", {"resourceSpans": [{"scopeSpans": [{"spans": spans}]}]})
    assert run_cli(monkeypatch, "coverage", "--results", "bad.json") == 2
    said = capsys.readouterr()
    assert said.out == "" and said.err.count("\n") == 1 and "is in no format" in said.err
    assert run_cli(monkeypatch, "coverage", "--results", "--json") == 2
    assert "--results needs an exported file after it" in capsys.readouterr().err


def test_results_are_read_with_no_write_and_no_network(tmp_path, monkeypatch, capsys):
    folder = own_shop(tmp_path)
    monkeypatch.chdir(folder)

    def refuse(*args, **kwargs):
        raise AssertionError("a socket was opened")

    monkeypatch.setattr(socket, "socket", refuse)
    before = {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}
    assert run_cli(monkeypatch, "coverage", "--results", "export.json") == 0
    assert {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()} == before
