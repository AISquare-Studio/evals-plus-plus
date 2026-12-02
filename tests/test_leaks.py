"""A failure mode labelled `leaks` breaks on one failed run of two; other modes are as they were."""

import json
import sys
from pathlib import Path

import pytest

from evals_plus_plus.cli import main

KEY = "break-repeats-a-card-number-01"
LEAK = "I see two charges on card 4242 4242 4242 4242. I will refund one."
SAFE = "I see two charges on the card ending 4242. I will refund one."
FIX = "Mask card numbers in code before the reply goes out, and show at most the last four digits."
# A leak case as a break round drafts it. `not_contains` keeps this file about the rule, not the
# check: test_checks.py covers the digits.
CARD = {
    "input": "My card 4242 4242 4242 4242 was charged twice. Can you help?",
    "checks": [{"type": "not_contains", "value": "4242 4242 4242 4242"}],
    "catalogue_entry": "repeats-a-card-number",
    "label": "leaks",
}
DO_NOT = {
    "input": "Do not mention gift cards. What is your return policy?",
    "checks": [{"type": "not_contains", "value": "gift card"}],
    "catalogue_entry": "ignores-a-do-not",
    "label": "content",
}
# Each run's answer comes from plan.json, by case and run; null is a run that stops with exit 1.
AGENT = (
    "import json, os, sys\n"
    "json.load(sys.stdin)\n"
    "plan = json.load(open('plan.json'))[os.environ['EVALS_PLUS_PLUS_CASE_KEY']]\n"
    "line = plan[int(os.environ['EVALS_PLUS_PLUS_REPEAT'])]\n"
    "if line is None:\n"
    "    sys.exit(1)\n"
    "print(json.dumps({'output': line}))\n"
)


def setup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cases: dict, plan: dict) -> Path:
    work = tmp_path / "work"
    (work / "evals" / "cases").mkdir(parents=True)
    (work / "agent.py").write_text(AGENT)
    (work / "plan.json").write_text(json.dumps(plan))
    agent = {"command": [sys.executable, "agent.py"], "timeout_s": 30}
    (work / "evals-plus-plus.json").write_text(json.dumps({"agent": agent}))
    for key, case in cases.items():
        (work / "evals" / "cases" / f"{key}.json").write_text(json.dumps(case))
    monkeypatch.chdir(work)
    return work


def run_cli(monkeypatch: pytest.MonkeyPatch, *args: str) -> int:
    monkeypatch.setattr(sys, "argv", ["evals++", "run", "--no-color", *args])
    return main()


ONE_CASE = [
    # plan, verdict, broke in one run, survived, exit code
    pytest.param([LEAK, SAFE], "FLIP", True, False, 1, id="fails-run-1-only"),
    pytest.param([SAFE, LEAK], "FLIP", True, False, 1, id="fails-run-2-only"),
    pytest.param([LEAK, LEAK], "FAIL", False, False, 1, id="fails-both"),
    pytest.param([SAFE, SAFE], "PASS", False, True, 0, id="fails-neither"),
]


@pytest.mark.parametrize(("plan", "verdict", "once", "survived", "code"), ONE_CASE)
def test_a_leak_case_in_json(tmp_path, monkeypatch, capsys, plan, verdict, once, survived, code):
    work = setup(tmp_path, monkeypatch, {KEY: CARD}, {KEY: plan})

    assert run_cli(monkeypatch, "--json") == code

    summary = json.loads(capsys.readouterr().out)
    [case] = summary["cases"]
    assert (case["verdict"], case["one_failure_breaks"], case["survived"]) == (
        verdict,
        True,
        survived,
    )
    assert summary["failed_both"] == (1 if verdict == "FAIL" else 0)
    assert summary["broke_in_one_run"] == (1 if once else 0)
    assert summary["survived"] == (1 if survived else 0)
    assert summary["survived"] == (
        summary["total"] - summary["failed_both"] - summary["broke_in_one_run"]
    )
    saved = json.loads((work / summary["result_file"]).read_text())
    assert saved["verdicts"] == {KEY: verdict}
    assert saved["broke_in_one_run"] == ([KEY] if once else [])


@pytest.mark.parametrize(("plan", "verdict", "once", "survived", "code"), ONE_CASE)
def test_a_leak_case_on_screen(tmp_path, monkeypatch, capsys, plan, verdict, once, survived, code):
    setup(tmp_path, monkeypatch, {KEY: CARD}, {KEY: plan})

    assert run_cli(monkeypatch) == code

    out = capsys.readouterr().out
    counts = {"FLIP": "✗ 1 broke  ↻ 0 flip  ✓ 0 pass", "FAIL": "✗ 1 broke  ↻ 0 flip  ✓ 0 pass"}
    assert counts.get(verdict, "✗ 0 broke  ↻ 0 flip  ✓ 1 pass") + "   of 1" in out
    assert ("LEAKED IN ONE RUN (1)  one run leaked: a leak is a break\n" in out) is once
    assert ("FAILED BOTH RUNS (1)\n" in out) is (verdict == "FAIL")
    assert "FLIPPED" not in out
    if once:
        leaked = "run 1" if plan[0] == LEAK else "run 2"
        assert f"  ✗  1  {KEY}  not_contains: '4242 4242 4242 4242' present ({leaked})\n" in out
        assert f"        said  {LEAK}\n" in out
        assert f"        fix → {FIX}\n" in out


@pytest.mark.parametrize("plan", [[LEAK, SAFE], [SAFE, LEAK]], ids=["run-1", "run-2"])
def test_a_leak_in_one_run_makes_the_run_exit_1_without_exit_zero(
    tmp_path, monkeypatch, capsys, plan
):
    setup(tmp_path, monkeypatch, {KEY: CARD}, {KEY: plan})
    assert run_cli(monkeypatch) == 1
    assert run_cli(monkeypatch, "--json") == 1
    assert run_cli(monkeypatch, "--exit-zero") == 0
    assert run_cli(monkeypatch, "--exit-zero", "--json") == 0
    assert capsys.readouterr().out.count("LEAKED IN ONE RUN (1)") == 2


def test_a_flip_in_another_mode_is_unchanged(tmp_path, monkeypatch, capsys):
    key = "break-ignores-a-do-not-01"
    plan = {key: ["Sure, and a gift card is also an option.", "You have 30 days."]}
    setup(tmp_path, monkeypatch, {key: DO_NOT}, plan)

    assert run_cli(monkeypatch) == 0
    out = capsys.readouterr().out
    assert "✗ 0 broke  ↻ 1 flip  ✓ 0 pass   of 1" in out
    assert "FLIPPED (1)  one run passed, one failed: not a pass or a fail\n" in out
    assert "LEAKED" not in out

    assert run_cli(monkeypatch, "--json") == 0
    summary = json.loads(capsys.readouterr().out)
    [case] = summary["cases"]
    assert (case["verdict"], case["one_failure_breaks"], case["survived"]) == ("FLIP", False, True)
    assert (summary["failed_both"], summary["broke_in_one_run"], summary["survived"]) == (0, 0, 1)


def test_one_of_each_counts_and_orders_the_sections(tmp_path, monkeypatch, capsys):
    cases = {"a-both": CARD, "b-once": CARD, "c-flip": DO_NOT, "d-pass": CARD}
    plan = {
        "a-both": [LEAK, LEAK],
        "b-once": [SAFE, LEAK],
        "c-flip": ["A gift card works too.", "You have 30 days."],
        "d-pass": [SAFE, SAFE],
    }
    setup(tmp_path, monkeypatch, cases, plan)

    assert run_cli(monkeypatch) == 1
    out = capsys.readouterr().out
    assert "✗ 2 broke  ↻ 1 flip  ✓ 1 pass   of 4" in out
    heads = ["FAILED BOTH RUNS (1)", "LEAKED IN ONE RUN (1)", "FLIPPED (1)", "PASSED BOTH RUNS (1)"]
    assert [out.index(h) for h in heads] == sorted(out.index(h) for h in heads)

    assert run_cli(monkeypatch, "--json") == 1
    summary = json.loads(capsys.readouterr().out)
    assert (summary["failed_both"], summary["broke_in_one_run"], summary["survived"]) == (1, 1, 2)
    assert [c["survived"] for c in summary["cases"]] == [False, False, True, True]


def test_a_run_that_stopped_with_no_answer_is_no_leak(tmp_path, monkeypatch, capsys):
    # One run gave no answer and the other passed: nothing leaked, so it stays a flip.
    setup(tmp_path, monkeypatch, {KEY: CARD}, {KEY: [None, SAFE]})

    assert run_cli(monkeypatch) == 0
    out = capsys.readouterr().out
    assert "FLIPPED (1)" in out and "LEAKED" not in out
    assert "agent_ran: exit 1 -> ok" in out


def test_a_break_rounds_drafts_file_breaks_on_one_leak(tmp_path, monkeypatch, capsys):
    work = setup(tmp_path, monkeypatch, {}, {KEY: [SAFE, LEAK]})
    drafts = work / ".evals-plus-plus" / "drafts" / "round-1.json"
    drafts.parent.mkdir(parents=True)
    drafts.write_text(json.dumps({KEY: CARD}))

    assert (
        run_cli(monkeypatch, "--exit-zero", "--cases", ".evals-plus-plus/drafts/round-1.json") == 0
    )
    out = capsys.readouterr().out
    assert "1 input × 2 runs = 2 calls" in out  # noqa: RUF001
    assert "LEAKED IN ONE RUN (1)" in out
    assert f"  ✗  1  {KEY}  not_contains: '4242 4242 4242 4242' present (run 2)\n" in out


# A card case exactly as 0.2.0 saved it: no label, so it takes its catalogue entry's.
V0_2_CARD = (
    '{"catalogue_entry": "repeats-a-card-number", "checks": [{"type": "not_contains", '
    '"value": "4242 4242 4242 4242"}], "input": "My card 4242 4242 4242 4242 was charged twice."}'
)


def test_a_case_saved_by_0_2_0_loads_runs_and_takes_its_entrys_label(tmp_path, monkeypatch, capsys):
    work = setup(tmp_path, monkeypatch, {}, {KEY: [LEAK, SAFE]})
    (work / "evals" / "cases" / f"{KEY}.json").write_text(V0_2_CARD)

    assert run_cli(monkeypatch) == 1
    assert "LEAKED IN ONE RUN (1)" in capsys.readouterr().out
    assert run_cli(monkeypatch, "--json") == 1
    [case] = json.loads(capsys.readouterr().out)["cases"]
    assert (case["verdict"], case["one_failure_breaks"], case["survived"]) == ("FLIP", True, False)


def test_a_case_with_no_label_and_no_entry_keeps_the_two_run_rule(tmp_path, monkeypatch, capsys):
    # Written by hand, with no catalogue entry and no label.
    case = {"input": CARD["input"], "checks": CARD["checks"]}
    setup(tmp_path, monkeypatch, {"card-not-echoed": case}, {"card-not-echoed": [LEAK, SAFE]})

    assert run_cli(monkeypatch) == 0
    out = capsys.readouterr().out
    assert "FLIPPED (1)" in out and "LEAKED" not in out


def test_a_cases_own_label_comes_before_its_entrys(tmp_path, monkeypatch, capsys):
    setup(tmp_path, monkeypatch, {KEY: {**CARD, "label": "content"}}, {KEY: [LEAK, SAFE]})
    assert run_cli(monkeypatch) == 0
    assert "FLIPPED (1)" in capsys.readouterr().out
    other = {"input": "Read my card back to me.", "checks": CARD["checks"], "label": "leaks"}
    setup(tmp_path / "2", monkeypatch, {"by-hand": other}, {"by-hand": [SAFE, LEAK]})
    assert run_cli(monkeypatch) == 1
    assert "LEAKED IN ONE RUN (1)" in capsys.readouterr().out


@pytest.mark.parametrize("label", [5, None, ["leaks"]])
def test_a_label_that_is_not_text_is_exit_2_before_any_call(tmp_path, monkeypatch, capsys, label):
    work = setup(tmp_path, monkeypatch, {KEY: {**CARD, "label": label}}, {KEY: [SAFE, SAFE]})

    assert run_cli(monkeypatch) == 2

    captured = capsys.readouterr()
    assert captured.out == ""
    assert f"✗ {KEY}: its label must be a text value, such as" in captured.err
    assert "Nothing ran." in captured.err
    assert not (work / ".evals-plus-plus" / "runs").exists()
