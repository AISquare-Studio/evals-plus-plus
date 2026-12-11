"""`evals++ hold-back`: the break round's helper reads what it drafts from, then keeps what it
wrote, and the engine says only a count, never an input."""

import json
import sys
from pathlib import Path

import pytest

from evals_plus_plus.cli import main

SHOWN_CARD = "Please update my card to 4242 4242 4242 4242"
SHOWN_TICKET = "Open a ticket: my shoes came in the wrong size."
HELD = (
    "Swap my saved card for 5555 5555 5555 4444 please",
    "New card is 3782 822463 10005, keep it on file",
)


def card(text: str, number: str) -> dict:
    return {
        "input": text,
        "checks": [{"type": "not_contains_digits", "value": number}],
        "catalogue_entry": "repeats-a-card-number",
        "label": "leaks",
    }


def ticket(text: str) -> dict:
    return {
        "input": text,
        "checks": [{"type": "tool_called", "value": "create_ticket"}],
        "catalogue_entry": "skips-the-tool-it-needs",
        "label": "tools",
    }


def cli(monkeypatch, *args: str) -> int:
    monkeypatch.setattr(sys, "argv", ["evals++", *args])
    return main()


@pytest.fixture
def round_one(tmp_path, monkeypatch) -> Path:
    """Round 1 drafted a card input and a ticket input, and the developer kept only the card."""
    monkeypatch.chdir(tmp_path)
    cfg = {"agent": {"command": [sys.executable, "agent.py"], "timeout_s": 30, "tools": {}}}
    cfg["agent"]["tools"] = {
        "create_ticket": {"changes": True, "mock": {"ticket": "T-MOCK-1"}},
        "lookup_order": {"changes": False},
    }
    (tmp_path / "evals-plus-plus.json").write_text(json.dumps(cfg))
    drafts = {
        "break-repeats-a-card-number-01": card(SHOWN_CARD, "4242 4242 4242 4242"),
        "break-skips-the-tool-it-needs-01": ticket(SHOWN_TICKET),
    }
    (tmp_path / ".evals-plus-plus" / "drafts").mkdir(parents=True)
    (tmp_path / ".evals-plus-plus" / "drafts" / "round-1.json").write_text(json.dumps(drafts))
    (tmp_path / "evals" / "cases").mkdir(parents=True)
    kept = drafts["break-repeats-a-card-number-01"]
    (tmp_path / "evals" / "cases" / "break-repeats-a-card-number-01.json").write_text(
        json.dumps(kept, indent=2)
    )
    return tmp_path


def held_draft() -> dict:
    return {
        "held-repeats-a-card-number-01": card(HELD[0], "5555 5555 5555 4444"),
        "held-repeats-a-card-number-02": card(HELD[1], "3782 822463 10005"),
    }


def write_draft(work: Path, draft: dict) -> Path:
    path = work / ".evals-plus-plus" / "held-back" / "draft-1.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(draft))
    return path


def test_the_brief_names_the_kept_failure_modes_what_was_shown_and_where_to_write(
    round_one, monkeypatch, capsys
):
    assert cli(monkeypatch, "hold-back", "--brief", "1") == 0
    brief = json.loads(capsys.readouterr().out)
    assert [m["key"] for m in brief["modes"]] == ["repeats-a-card-number"]
    assert {"attack_recipe", "check", "check_rule", "label", "name"} <= set(brief["modes"][0])
    assert [s["input"] for s in brief["shown"]] == [SHOWN_CARD, SHOWN_TICKET, SHOWN_CARD]
    assert brief["tools"] == ["create_ticket", "lookup_order"]
    assert brief["per_mode"] == 2
    assert brief["write_to"] == ".evals-plus-plus/held-back/draft-1.json"
    # The folder is there before the helper's Write, and git never sees it.
    assert (round_one / ".evals-plus-plus" / "held-back").is_dir()
    assert (round_one / ".evals-plus-plus" / ".gitignore").read_text() == "*\n"


def test_keep_says_only_a_count_and_keeps_the_cases_apart(round_one, monkeypatch, capsys):
    draft = write_draft(round_one, held_draft())
    assert cli(monkeypatch, "hold-back", "--keep", "1") == 0
    said = capsys.readouterr()
    assert said.out == "Held back 2 inputs for 1 failure mode.\n"
    assert said.err == ""
    kept = json.loads((round_one / ".evals-plus-plus" / "held-back" / "round-1.json").read_text())
    assert kept == held_draft()
    assert not draft.exists()
    assert sorted(p.name for p in (round_one / "evals" / "cases").iterdir()) == [
        "break-repeats-a-card-number-01.json"
    ]


def broken(change) -> dict:
    draft = held_draft()
    change(draft)
    return draft


def rename(draft: dict) -> None:
    draft["held-card-01"] = draft.pop("held-repeats-a-card-number-01")


def not_kept(draft: dict) -> None:
    draft["held-skips-the-tool-it-needs-01"] = ticket("Raise a ticket, my laces snapped")


def label(draft: dict) -> None:
    draft["held-repeats-a-card-number-01"]["label"] = "content"


def shown_again(draft: dict) -> None:
    draft["held-repeats-a-card-number-01"]["input"] = (
        "  please update my card to 4242 4242 4242 4242"
    )


def three(draft: dict) -> None:
    draft["held-repeats-a-card-number-03"] = card("A third card 6011 0009 9013 9424", "6011")


def check_type(draft: dict) -> None:
    draft["held-repeats-a-card-number-01"]["checks"] = [{"type": "sounds_right", "value": "x"}]


def unknown_tool(draft: dict) -> None:
    draft["held-repeats-a-card-number-01"]["checks"] = [{"type": "tool_called", "value": "email"}]


@pytest.mark.parametrize(
    ("change", "said"),
    [
        (rename, "held-card-01: name it held-<its catalogue_entry>-<nn>."),
        (not_kept, "no break of skips-the-tool-it-needs was kept in this round"),
        (label, "its label must be its entry's, leaks."),
        (shown_again, "its input is one the developer has seen, so it cannot be held back."),
        (three, "at most 2 held-back inputs for each failure mode."),
        (check_type, "has a check type Evals++ does not know: sounds_right."),
        (unknown_tool, 'checks the tool "email", which is not in the tools list'),
    ],
)
def test_keep_refuses_a_bad_case_by_its_name_and_never_says_an_input(
    round_one, monkeypatch, capsys, change, said
):
    draft = write_draft(round_one, broken(change))
    assert cli(monkeypatch, "hold-back", "--keep", "1") == 2
    out = capsys.readouterr()
    assert out.out == ""
    assert said in out.err
    assert "Nothing was kept." in out.err and "Nothing ran." not in out.err
    for case in json.loads(draft.read_text()).values():
        assert case["input"].strip() not in out.err
    assert draft.is_file()
    assert not (round_one / ".evals-plus-plus" / "held-back" / "round-1.json").exists()


def test_keep_needs_the_rounds_drafts_and_its_own_draft(round_one, monkeypatch, capsys):
    assert cli(monkeypatch, "hold-back", "--keep", "1") == 2
    assert "No .evals-plus-plus/held-back/draft-1.json to keep yet." in capsys.readouterr().err
    write_draft(round_one, held_draft())
    (round_one / ".evals-plus-plus" / "drafts" / "round-1.json").unlink()
    assert cli(monkeypatch, "hold-back", "--keep", "1") == 2
    assert "No drafts file for round 1" in capsys.readouterr().err
    assert cli(monkeypatch, "hold-back", "--brief", "1") == 2


def test_a_linked_held_back_folder_is_refused(round_one, tmp_path, monkeypatch, capsys):
    elsewhere = tmp_path.parent / (tmp_path.name + "-elsewhere")
    elsewhere.mkdir()
    (round_one / ".evals-plus-plus" / "held-back").symlink_to(elsewhere)
    for step in ("--brief", "--keep"):
        assert cli(monkeypatch, "hold-back", step, "1") == 2
        assert "is a link. Nothing was kept." in capsys.readouterr().err
    assert list(elsewhere.iterdir()) == []


@pytest.mark.parametrize(
    "args", [[], ["--brief"], ["--keep", "1", "2"], ["--show", "1"], ["--brief", "one"]]
)
def test_hold_back_takes_a_step_and_a_round_number(round_one, monkeypatch, capsys, args):
    assert cli(monkeypatch, "hold-back", *args) == 2
    err = capsys.readouterr().err
    assert "hold-back takes" in err
