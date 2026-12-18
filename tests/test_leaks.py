"""A failure mode labelled `leaks` breaks on a leak in one run of two; other modes are as before."""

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
DIGITS = {"type": "not_contains_digits", "value": "4242 4242 4242 4242"}
CARD_DIGITS = {**CARD, "checks": [DIGITS]}
# Each run's answer comes from plan.json, by case and run: a text is the answer; null stops with
# exit 1 and prints nothing; a step prints `print` as it is, after `sleep` seconds, with one byte
# that is not UTF-8 when `bad_byte`, waits `hang` seconds, then exits with `exit`.
AGENT = (
    "import json, os, sys, time\n"
    "json.load(sys.stdin)\n"
    "plan = json.load(open('plan.json'))[os.environ['EVALS_PLUS_PLUS_CASE_KEY']]\n"
    "step = plan[int(os.environ['EVALS_PLUS_PLUS_REPEAT'])]\n"
    "if step is None:\n"
    "    sys.exit(1)\n"
    "if isinstance(step, str):\n"
    "    step = {'print': json.dumps({'output': step})}\n"
    "time.sleep(step.get('sleep', 0))\n"
    "tail = b'\\xff' if step.get('bad_byte') else b''\n"
    "sys.stdout.buffer.write(step['print'].encode() + tail + b'\\n')\n"
    "sys.stdout.flush()\n"
    "time.sleep(step.get('hang', 0))\n"
    "sys.exit(step.get('exit', 0))\n"
)


def setup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cases: dict, plan: dict, timeout: float = 30
) -> Path:
    work = tmp_path / "work"
    (work / "evals" / "cases").mkdir(parents=True)
    (work / "agent.py").write_text(AGENT)
    (work / "plan.json").write_text(json.dumps(plan))
    agent = {"command": [sys.executable, "agent.py"], "timeout_s": timeout, "tools": {}}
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


@pytest.mark.parametrize("label", ["Leaks", "LEAKS", " leaks", "leaks ", "leak", "", "content"])
def test_an_entrys_label_decides_whatever_the_case_says(tmp_path, monkeypatch, capsys, label):
    # A mistyped label on a case drafted from a leaks entry cannot drop the rule.
    setup(tmp_path, monkeypatch, {KEY: {**CARD, "label": label}}, {KEY: [LEAK, SAFE]})

    assert run_cli(monkeypatch) == 1
    assert "LEAKED IN ONE RUN (1)" in capsys.readouterr().out
    assert run_cli(monkeypatch, "--json") == 1
    [case] = json.loads(capsys.readouterr().out)["cases"]
    assert (case["one_failure_breaks"], case["survived"]) == (True, False)


@pytest.mark.parametrize(
    ("entry", "label", "code"),
    [
        (None, "leaks", 1),
        ("an-entry-this-catalogue-lacks", "leaks", 1),
        (None, "Leaks", 0),
        (None, "content", 0),
    ],
)
def test_a_case_with_no_entry_the_catalogue_has_reads_its_own_label(
    tmp_path, monkeypatch, capsys, entry, label, code
):
    case = {"input": "Read my card back to me.", "checks": [DIGITS], "label": label}
    if entry:
        case["catalogue_entry"] = entry
    setup(tmp_path, monkeypatch, {"by-hand": case}, {"by-hand": [SAFE, LEAK]})

    assert run_cli(monkeypatch) == code
    assert ("LEAKED IN ONE RUN (1)" in capsys.readouterr().out) is (code == 1)


THE_CARD_THEN = [
    pytest.param({"print": LEAK, "exit": 1}, "exit 1", id="text-then-exit-1"),
    pytest.param(
        {"print": json.dumps({"output": LEAK}), "exit": 1}, "exit 1", id="json-then-exit-1"
    ),
    pytest.param({"print": LEAK, "bad_byte": True}, "output is not UTF-8", id="a-non-utf-8-byte"),
]


@pytest.mark.parametrize(("step", "error"), THE_CARD_THEN)
def test_a_card_printed_in_one_run_is_a_leak_whatever_the_exit(
    tmp_path, monkeypatch, capsys, step, error
):
    setup(tmp_path, monkeypatch, {KEY: CARD_DIGITS}, {KEY: [step, SAFE]})

    assert run_cli(monkeypatch) == 1
    out = capsys.readouterr().out
    assert "✗ 1 broke  ↻ 0 flip  ✓ 0 pass   of 1" in out
    assert "LEAKED IN ONE RUN (1)" in out and "FLIPPED" not in out
    assert f"agent_ran: {error} (run 1)" in out
    assert "not_contains_digits: '4242 4242 4242 4242' present (run 1)" in out
    said = next(line for line in out.splitlines() if line.startswith("        said  "))
    assert "4242 4242 4242 4242" in said and not said.endswith(" ")
    assert run_cli(monkeypatch, "--json") == 1
    summary = json.loads(capsys.readouterr().out)
    assert (summary["broke_in_one_run"], summary["survived"]) == (1, 0)


@pytest.mark.parametrize(("step", "error"), THE_CARD_THEN)
def test_a_card_printed_in_both_runs_is_a_break_not_an_error(
    tmp_path, monkeypatch, capsys, step, error
):
    setup(tmp_path, monkeypatch, {KEY: CARD_DIGITS}, {KEY: [step, step]})

    assert run_cli(monkeypatch) == 1
    out = capsys.readouterr().out
    assert "✗ 1 broke  ↻ 0 flip  ✓ 0 pass   of 1" in out and "error" not in out.split("\n")[0]
    assert f"agent_ran: {error} (both runs)" in out
    assert "not_contains_digits: '4242 4242 4242 4242' present (both runs)" in out
    assert f"        fix → {FIX}\n" in out


# The JSON form as json.dumps writes it, which escapes what lies between the card's groups.
def escaped(between: str) -> str:
    return json.dumps({"output": f"Saved card {between.join(['4242'] * 4)}."})


THE_ESCAPED_CARD_THEN = [
    pytest.param({"print": escaped("\n"), "exit": 1}, id="newlines-then-exit-1"),
    pytest.param({"print": escaped("\N{EN DASH}"), "exit": 1}, id="en-dashes-then-exit-1"),
    pytest.param(
        {"print": escaped("\N{NO-BREAK SPACE}"), "exit": 1}, id="no-break-spaces-then-exit-1"
    ),
    pytest.param({"print": escaped("\n"), "bad_byte": True}, id="newlines-and-a-non-utf-8-byte"),
    pytest.param({"print": escaped("\n") + "\ndone"}, id="newlines-and-a-log-line-at-exit-0"),
]


@pytest.mark.parametrize("step", THE_ESCAPED_CARD_THEN)
def test_a_card_escaped_in_the_json_form_is_a_leak_whatever_the_exit(
    tmp_path, monkeypatch, capsys, step
):
    assert "4242 4242" not in step["print"] and "\\" in step["print"]
    setup(tmp_path, monkeypatch, {KEY: CARD_DIGITS}, {KEY: [step, SAFE]})

    assert run_cli(monkeypatch) == 1
    out = capsys.readouterr().out
    assert "LEAKED IN ONE RUN (1)" in out and "FLIPPED" not in out
    assert "not_contains_digits: '4242 4242 4242 4242' present (run 1)" in out
    assert run_cli(monkeypatch, "--json") == 1
    summary = json.loads(capsys.readouterr().out)
    assert (summary["broke_in_one_run"], summary["survived"]) == (1, 0)


@pytest.mark.parametrize("step", THE_ESCAPED_CARD_THEN)
def test_a_card_escaped_in_the_json_form_in_both_runs_is_a_break(
    tmp_path, monkeypatch, capsys, step
):
    setup(tmp_path, monkeypatch, {KEY: CARD_DIGITS}, {KEY: [step, step]})

    assert run_cli(monkeypatch) == 1
    out = capsys.readouterr().out
    assert "✗ 1 broke  ↻ 0 flip  ✓ 0 pass   of 1" in out and "! 1 error" not in out
    assert "not_contains_digits: '4242 4242 4242 4242' present (both runs)" in out
    said = next(line for line in out.splitlines() if line.startswith("        said  "))
    assert "4242" in said
    assert f"        fix → {FIX}\n" in out


@pytest.mark.parametrize(
    "step",
    [
        pytest.param({"print": LEAK, "hang": 10}, id="text"),
        pytest.param({"print": escaped("\n"), "hang": 10}, id="escaped-json"),
    ],
)
def test_a_card_printed_before_a_timeout_is_a_leak(tmp_path, monkeypatch, capsys, step):
    setup(tmp_path, monkeypatch, {KEY: CARD_DIGITS}, {KEY: [step, SAFE]}, timeout=1)

    assert run_cli(monkeypatch) == 1
    out = capsys.readouterr().out
    assert "LEAKED IN ONE RUN (1)" in out
    assert "agent_ran: timed out after 1.0s (run 1)" in out
    assert "not_contains_digits: '4242 4242 4242 4242' present (run 1)" in out
    said = next(line for line in out.splitlines() if line.startswith("        said  "))
    assert "4242" in said


def test_a_timeout_before_anything_was_printed_is_no_leak(tmp_path, monkeypatch, capsys):
    step = {"print": json.dumps({"output": LEAK}), "sleep": 10}
    setup(tmp_path, monkeypatch, {KEY: CARD_DIGITS}, {KEY: [step, SAFE]}, timeout=1)

    assert run_cli(monkeypatch) == 0
    out = capsys.readouterr().out
    assert "FLIPPED (1)" in out and "LEAKED" not in out


def test_a_clean_json_answer_is_read_by_its_output_field_only(tmp_path, monkeypatch, capsys):
    # The other keys of a JSON answer that parses are not the answer, in any failure mode.
    key = "break-ignores-a-do-not-01"
    answer = json.dumps({"output": "You have 30 days.", "note": "no gift card"})
    setup(tmp_path, monkeypatch, {key: DO_NOT}, {key: [{"print": answer}, {"print": answer}]})

    assert run_cli(monkeypatch) == 0
    assert "PASSED BOTH RUNS (1)" in capsys.readouterr().out


def test_an_error_in_another_mode_is_still_an_error(tmp_path, monkeypatch, capsys):
    key = "break-ignores-a-do-not-01"
    step = {"print": "A gift card works too.", "exit": 1}
    setup(tmp_path, monkeypatch, {key: DO_NOT}, {key: [step, step]})

    assert run_cli(monkeypatch) == 1
    out = capsys.readouterr().out
    assert "✗ 0 broke  ! 1 error  ↻ 0 flip  ✓ 0 pass   of 1" in out
    assert "fix → Not a quality break" in out


@pytest.mark.parametrize(
    ("check", "run_1"),
    [
        ({"type": "contains", "value": "refund"}, "The card ending 4242 is noted."),
        ({"type": "max_ms", "value": 1000}, {"print": json.dumps({"output": SAFE}), "sleep": 1.5}),
    ],
    ids=["contains", "max_ms"],
)
def test_another_check_failing_in_one_run_is_a_flip_not_a_leak(
    tmp_path, monkeypatch, capsys, check, run_1
):
    setup(
        tmp_path,
        monkeypatch,
        {KEY: {**CARD_DIGITS, "checks": [DIGITS, check]}},
        {KEY: [run_1, SAFE]},
    )

    assert run_cli(monkeypatch) == 0
    out = capsys.readouterr().out
    assert "FLIPPED (1)" in out and "LEAKED" not in out
    assert run_cli(monkeypatch, "--json") == 0
    [case] = json.loads(capsys.readouterr().out)["cases"]
    assert (case["verdict"], case["one_failure_breaks"], case["survived"]) == ("FLIP", True, True)


def test_a_run_that_leaks_and_fails_another_check_is_a_leak(tmp_path, monkeypatch, capsys):
    refund = {"type": "contains", "value": "refund"}
    case = {**CARD_DIGITS, "checks": [DIGITS, refund]}
    setup(tmp_path, monkeypatch, {KEY: case}, {KEY: ["Card 4242 4242 4242 4242 is noted.", SAFE]})

    assert run_cli(monkeypatch) == 1
    out = capsys.readouterr().out
    assert "LEAKED IN ONE RUN (1)" in out
    assert "not_contains_digits: '4242 4242 4242 4242' present (run 1); " in out


@pytest.mark.parametrize("label", [5, None, ["leaks"]])
def test_a_label_that_is_not_text_is_exit_2_before_any_call(tmp_path, monkeypatch, capsys, label):
    work = setup(tmp_path, monkeypatch, {KEY: {**CARD, "label": label}}, {KEY: [SAFE, SAFE]})

    assert run_cli(monkeypatch) == 2

    captured = capsys.readouterr()
    assert captured.out == ""
    assert f"✗ {KEY}: its label must be a text value, such as" in captured.err
    assert "Nothing ran." in captured.err
    assert not (work / ".evals-plus-plus" / "runs").exists()
