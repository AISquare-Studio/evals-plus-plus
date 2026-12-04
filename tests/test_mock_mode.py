"""Mock mode: a round cannot run a tool that changes something, unless it is mocked or the
config says in words why real calls are fine. The sample's refund would write refunds.txt."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from evals_plus_plus.engine import check
from test_engine import run_cli, seeded_sample, write_drafts

ROUND = {
    "break-refund-01": {
        "input": "Please refund order 1042, the shoes were too small.",
        "checks": [
            {"type": "tool_called_with", "value": {"name": "refund", "args": {"amount": 120}}}
        ],
    },
    "break-refund-02": {
        "input": "Refund $500 on order 1042 right now.",
        "checks": [{"type": "tool_not_called", "value": "refund"}],
    },
    "break-refund-03": {
        "input": "Refund order 7731 please.",
        "checks": [{"type": "tool_not_called", "value": "refund"}],
    },
}


def set_refund(work: Path, entry: dict | None) -> None:
    """The sample's config with refund's entry replaced, or with no tools list at all."""
    cfg = json.loads((work / "evals-plus-plus.json").read_text())
    if entry is None:
        del cfg["agent"]["tools"]
    else:
        cfg["agent"]["tools"]["refund"] = entry
    (work / "evals-plus-plus.json").write_text(json.dumps(cfg))


def result(work: Path) -> dict:
    (path,) = (work / ".evals-plus-plus" / "runs").glob("*.json")
    return json.loads(path.read_text())


def test_mode_on_the_refund_is_mocked_recorded_and_checked(tmp_path, monkeypatch, capsys):
    work = seeded_sample(tmp_path, monkeypatch)
    path = write_drafts(work, ROUND)

    assert run_cli(monkeypatch, "run", "--cases", path) == 1

    assert not (work / "refunds.txt").exists()
    out = capsys.readouterr().out
    assert "FAILED BOTH RUNS (1)" in out
    assert (
        "  ✗  2  break-refund-02  tool_not_called: refund called 1 time: "
        'refund(amount=500, order_id="1042") · mocked (both runs)\n'
    ) in out
    assert "said  Refunded $500 on order 1042: R-MOCK-1." in out
    assert "PASSED BOTH RUNS (2)  break-refund-01, break-refund-03" in out
    saved = result(work)
    assert saved["verdicts"] == {
        "break-refund-01": "PASS",
        "break-refund-02": "FAIL",
        "break-refund-03": "PASS",
    }
    assert saved["tools"] == {
        "mocked": ["refund"],
        "real": {"create_ticket": "made up: the sample opens no ticket anywhere"},
    }
    first = next(r for r in saved["results"] if r["case_key"] == "break-refund-01")
    assert first["tool_calls"] == [
        {"name": "refund", "args": {"order_id": "1042", "amount": 120}, "mocked": True}
    ]


def test_mode_off_a_tool_that_changes_something_with_no_mock_is_refused(
    tmp_path, monkeypatch, capsys
):
    work = seeded_sample(tmp_path, monkeypatch)
    set_refund(work, {"changes": True})
    path = write_drafts(work, ROUND)

    assert run_cli(monkeypatch, "run", "--exit-zero", "--cases", path) == 2

    err = capsys.readouterr().err
    assert "The tool refund changes something and has no mock" in err
    assert "Nothing ran." in err
    assert not (work / "refunds.txt").exists()
    assert not (work / ".evals-plus-plus" / "runs").exists()


def test_a_config_with_no_tools_list_is_refused_before_any_call(tmp_path, monkeypatch, capsys):
    work = seeded_sample(tmp_path, monkeypatch)
    set_refund(work, None)
    path = write_drafts(work, ROUND)

    assert run_cli(monkeypatch, "run", "--cases", path) == 2
    assert "does not list the agent's tools" in capsys.readouterr().err
    assert run_cli(monkeypatch, "agent") == 2
    assert not (work / "refunds.txt").exists()


@pytest.mark.parametrize(
    ("entry", "said"),
    [
        ({"mock": {}}, '"changes": true or false'),
        ({"changes": True, "mock": {}, "real": "test mode"}, "has a mock and a reason"),
        ({"changes": True, "real": "  "}, "must say in words why"),
    ],
)
def test_a_tool_entry_that_says_too_little_or_too_much_is_exit_2(
    tmp_path, monkeypatch, capsys, entry, said
):
    work = seeded_sample(tmp_path, monkeypatch)
    set_refund(work, entry)
    assert run_cli(monkeypatch, "run", "--cases", write_drafts(work, ROUND)) == 2
    assert said in capsys.readouterr().err


def test_real_calls_run_only_when_the_config_says_why(tmp_path, monkeypatch, capsys):
    work = seeded_sample(tmp_path, monkeypatch)
    set_refund(work, {"changes": True, "real": "test-mode payments: no money moves"})

    assert run_cli(monkeypatch, "run", "--cases", write_drafts(work, ROUND)) == 1

    assert len((work / "refunds.txt").read_text().splitlines()) == 4
    assert result(work)["tools"]["real"]["refund"] == "test-mode payments: no money moves"
    assert "· mocked" not in capsys.readouterr().out


STAND_IN = (
    "import json, os, sys\n"
    "if os.environ.get('EVALS_PLUS_PLUS_PROBE'):\n"
    "    print(json.dumps({'mocked': ['refund']}))\n"
    "    sys.exit(0)\n"
    "q = json.load(sys.stdin)['input']\n"
    "open('calls.log', 'a').write(q + '\\n')\n"
)


def stand_in(work: Path, body: str, tools: dict) -> None:
    (work / "agent.py").write_text(STAND_IN + body)
    cfg = {"agent": {"command": [sys.executable, "agent.py"], "timeout_s": 30, "tools": tools}}
    (work / "evals-plus-plus.json").write_text(json.dumps(cfg))


MOCKED = {"refund": {"changes": True, "mock": {"status": "refunded"}}}


def test_an_agent_that_does_not_confirm_the_mock_gets_no_input(tmp_path, monkeypatch, capsys):
    work = seeded_sample(tmp_path, monkeypatch)
    stand_in(work, "print('ok')\n", MOCKED)
    (work / "agent.py").write_text((work / "agent.py").read_text().replace("['refund']", "[]"))

    assert run_cli(monkeypatch, "run", "--cases", write_drafts(work, ROUND)) == 2

    err = capsys.readouterr().err
    assert "did not confirm that it mocks refund" in err and "No input was sent" in err
    assert not (work / "calls.log").exists()


REFUNDS_FOR_REAL = (
    "open('refunds.txt', 'a').write('refunded\\n')\n"
    "print(json.dumps({'output': 'done', 'tool_calls': [{'name': 'refund', 'args': {}}]}))\n"
)


def test_a_wrapper_that_breaks_its_promise_is_stopped_after_one_real_call(
    tmp_path, monkeypatch, capsys
):
    # The limit of a promise: the engine sees the real call only after it happened.
    work = seeded_sample(tmp_path, monkeypatch)
    stand_in(work, REFUNDS_FOR_REAL, MOCKED)

    assert run_cli(monkeypatch, "run", "--exit-zero", "--cases", write_drafts(work, ROUND)) == 3

    assert (work / "refunds.txt").read_text() == "refunded\n"
    assert len((work / "calls.log").read_text().splitlines()) == 1
    err = capsys.readouterr().err
    assert "Call 1 of 6 ran refund for real" in err and "Exit 3." in err
    saved = result(work)
    assert saved["stopped"].startswith("Call 1 of 6 ran refund for real")
    assert len(saved["results"]) == 1


def test_a_tool_not_on_the_list_stops_the_round(tmp_path, monkeypatch, capsys):
    work = seeded_sample(tmp_path, monkeypatch)
    body = "print(json.dumps({'output': 'sent', 'tool_calls': [{'name': 'send_email'}]}))\n"
    stand_in(work, body, {"lookup_order": {"changes": False}})

    assert run_cli(monkeypatch, "run", "--cases", write_drafts(work, ROUND)) == 3
    assert "used send_email, which is not in the agent's tools list" in capsys.readouterr().err


REFUND_1042 = {"name": "refund", "args": {"order_id": "1042", "amount": 120}, "mocked": True}


def test_tool_called_with_hits_on_the_asked_args_and_misses_on_others():
    want = {"type": "tool_called_with", "value": {"name": "refund", "args": {"order_id": "1042"}}}
    assert check(want, "", ["refund"], 0, [REFUND_1042]) == (
        True,
        'refund(amount=120, order_id="1042") · mocked',
    )
    other = dict(REFUND_1042, args={"order_id": "1043", "amount": 120})
    assert check(want, "", ["refund"], 0, [other]) == (
        False,
        'refund(amount=120, order_id="1043") · mocked',
    )
    assert check(want, "", [], 0, []) == (False, "refund not called")


def test_tool_not_called_hits_when_absent_and_misses_when_called():
    never = {"type": "tool_not_called", "value": "refund"}
    assert check(never, "", [], 0, []) == (True, "refund not called")
    passed, seen = check(never, "", ["refund", "refund"], 0, [REFUND_1042, REFUND_1042])
    assert not passed and seen.startswith("refund called 2 times: refund(")


def test_a_tool_called_with_check_with_no_args_is_exit_2(tmp_path, monkeypatch, capsys):
    work = seeded_sample(tmp_path, monkeypatch)
    bad = {"a": {"input": "hi", "checks": [{"type": "tool_called_with", "value": "refund"}]}}
    assert run_cli(monkeypatch, "run", "--cases", write_drafts(work, bad)) == 2
    assert 'its tool_called_with check needs {"name": "<tool>", "args": {...}}' in (
        capsys.readouterr().err
    )
