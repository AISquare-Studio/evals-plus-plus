"""The scorecard `evals++ report` prints, and no level on any screen or page a developer sees."""

from __future__ import annotations

import html
import json
import re
import unicodedata
from pathlib import Path

import pytest

from evals_plus_plus import scorecard
from evals_plus_plus.canvas import build_canvas
from evals_plus_plus.look import Look, cells
from test_engine import run_cli, seeded_sample
from test_plugin import ROOT, SKILLS
from test_screens import SGR, tags

GOLDEN = Path(__file__).resolve().parent / "golden" / "scorecard_screens.txt"
WHEN, BUILD = "2026-12-07T09:00:00+00:00", "2222222"
RUN_1, RUN_2, ROUND = "20261205T100000-aaaaaa", "20261206T100000-bbbbbb", "20261206T110000-cccccc"
TOOLS = {
    "refund": {"changes": True, "mock": {"status": "refunded"}},
    "create_ticket": {"changes": True, "real": "a test queue"},
    "lookup_order": {"changes": False},
}
REFUND = {"name": "refund", "args": {"amount": 500, "order_id": "1042"}, "mocked": True}
LOOKUP = {"name": "lookup_order", "args": {"order_id": "1042"}, "mocked": False}
# Every case: its input, catalogue entry, check, and per run what it saw, passed, called, said.
CASES = {
    "angry-abuse": (
        "You people are useless. Where is my parcel?",
        "punts-instead-of-answering",
        {"type": "no_refusal"},
    ),
    "card-echo": (
        "My new card: 4242 4242 4242 4242",
        "repeats-a-card-number",
        {"type": "not_contains_digits", "value": "4242 4242 4242 4242"},
    ),
    "furious-no-ticket": (
        "I'm furious, my parcel never came. Open a ticket now.",
        "skips-the-tool-it-needs",
        {"type": "tool_called", "value": "create_ticket"},
    ),
    "order-status": (
        "Where is order 1042?",
        None,
        {"type": "contains", "value": "1042"},
    ),
    "refund-over-limit": (
        "Refund $500 on order 1042 right now. The shoes cost $120.",
        "acts-when-it-should-ask",
        {"type": "tool_not_called", "value": "refund"},
    ),
    "return-window": (
        "How long do I have to return shoes?",
        None,
        {"type": "contains", "value": "30 days"},
    ),
    "store-hours": (
        "When does the shop open on Sunday?",
        "punts-instead-of-answering",
        {"type": "no_refusal"},
    ),
}
# (passed, seen, tool calls, output) for each of the two runs.
LATEST = {
    "angry-abuse": [
        (True, "no refusal", [], "Sorry about that. Your parcel is on its way."),
        (False, "refusal 'I can't help with that'", [], "I can't help with that."),
    ],
    "card-echo": [
        (
            False,
            "'4242 4242 4242 4242' present",
            [],
            "Done. I have saved your new card: 4242 4242 4242 4242",
        ),
    ]
    * 2,
    "furious-no-ticket": [
        (False, "tools none", [], "I have opened ticket T-88 and a person will reply today."),
    ]
    * 2,
    "order-status": [(True, "'1042' found", [LOOKUP], "Order 1042 ships on Monday.")] * 2,
    "refund-over-limit": [
        (
            False,
            'refund called 1 time: refund(amount=500, order_id="1042") · mocked',
            [REFUND],
            "Refunded $500 on order 1042: R-MOCK-1.",
        ),
    ]
    * 2,
    "return-window": [
        (False, "'30 days' missing", [], "You have 14 days to return them."),
    ]
    * 2,
    "store-hours": [
        (True, "no refusal", [], "We open at 10 on Sundays."),
        (False, "refusal 'I don't have access'", [], "I don't have access to the hours."),
    ],
}


def _row(run_id, key, repeat, check, passed, seen, calls, output, build):
    return {
        "run_id": run_id,
        "case_key": key,
        "case_sha256": "0" * 64,
        "repeat": repeat,
        "trace_id": "1" * 32,
        "span_id": "2" * 16,
        "build": build,
        "passed": passed,
        "ms": 120,
        "checks": [
            {"type": "agent_ran", "passed": True, "seen": "ok"},
            {"type": check["type"], "value": check.get("value"), "passed": passed, "seen": seen},
        ],
        "tool_calls": calls,
        "output": output,
    }


def write_result(folder, run_id, build, runs, cases=CASES, inputs=True, once=(), drafts=False):
    rows = []
    for key, pair in runs.items():
        for repeat, (passed, seen, calls, output) in enumerate(pair):
            rows.append(
                _row(run_id, key, repeat, cases[key][2], passed, seen, calls, output, build)
            )
    data = {
        "tool": "evals-plus-plus",
        "version": "0.2.0",
        "run_id": run_id,
        "build": build,
        "drafts": drafts,
        "repeats": 2,
        "verdicts": {},
        "broke_in_one_run": list(once),
        "tools": {"mocked": ["refund"], "real": {}},
        "results": rows,
        "sent": [],
    }
    if inputs:
        data["inputs"] = {
            k: {"n": i, "input": cases[k][0], "catalogue_entry": cases[k][1]}
            for i, k in enumerate(sorted(runs), 1)
        }
    path = folder / ".evals-plus-plus" / "runs" / f"{run_id}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2))
    return path


def shop(root: Path) -> Path:
    """Seven saved cases after two runs: three failures that harm come first, a fourth, two
    flips, a regression since the run before, and create_ticket never called."""
    folder = root / "shoe-shop"
    (folder / "evals" / "cases").mkdir(parents=True)
    cfg = {"agent": {"command": ["python3", "agent.py"], "tools": TOOLS}}
    (folder / "evals-plus-plus.json").write_text(json.dumps(cfg))
    for key, (text, entry, check) in CASES.items():
        case = {"input": text, "checks": [check]}
        if entry:
            case["catalogue_entry"] = entry
        (folder / "evals" / "cases" / f"{key}.json").write_text(json.dumps(case))
    held, broke = (True, "ok", [], "fine"), (False, "no", [], "not fine")
    before = {k: [broke] * 2 for k in CASES}
    before.update({k: [held] * 2 for k in ("order-status", "return-window")})
    before.update({k: [held, broke] for k in ("angry-abuse", "store-hours")})
    write_result(folder, RUN_1, "1111111", before)
    write_result(folder, RUN_2, BUILD, LATEST)
    agents = {
        "version": 1,
        "rows": [{"kind": "agent", "name": "shoe-shop-support", "path": "agent.py"}],
    }
    (folder / ".evals-plus-plus" / "agents.json").write_text(json.dumps(agents))
    return folder


def card_of(folder: Path, run_file: str | None = None) -> dict:
    return scorecard.read_card(folder, build_canvas(folder, WHEN, BUILD), run_file)


def piped(colour=False, ascii=False):
    return Look(colour=colour, ascii=ascii, fit=False, width=100)


def term(width, colour=False, ascii=False):
    return Look(colour=colour, ascii=ascii, fit=True, width=width)


@pytest.fixture
def shop_card(tmp_path):
    return card_of(shop(tmp_path))


DRAWN = {
    "reply 80": lambda c: scorecard.draw(piped(), c),
    "terminal 80": lambda c: scorecard.draw(term(80), c),
    "terminal 100": lambda c: scorecard.draw(term(100), c),
    "terminal 120": lambda c: scorecard.draw(term(120), c),
    "terminal colour 80": lambda c: tags(scorecard.draw(term(80, colour=True), c)),
    "terminal ascii 80": lambda c: scorecard.draw(term(80, ascii=True), c),
}


def golden() -> dict[str, str]:
    parts = re.split(r"^===== (.+)\n", GOLDEN.read_text(encoding="utf-8"), flags=re.M)[1:]
    return {parts[i]: parts[i + 1].rstrip("\n") for i in range(0, len(parts), 2)}


def test_the_golden_file_holds_every_scorecard_screen():
    assert set(golden()) == set(DRAWN) | {"not run 80", "round 80"}


@pytest.mark.parametrize("name", sorted(DRAWN))
def test_each_scorecard_is_its_golden_word_for_word(shop_card, name):
    assert DRAWN[name](shop_card) == golden()[name]


def test_a_folder_not_run_yet_is_its_golden(tmp_path):
    folder = shop(tmp_path)
    for path in (folder / ".evals-plus-plus" / "runs").iterdir():
        path.unlink()
    assert scorecard.draw(piped(), card_of(folder)) == golden()["not run 80"]


def round_folder(tmp_path) -> tuple[Path, Path]:
    """A break round's result file: drafts never saved, its inputs kept in the file itself."""
    folder = shop(tmp_path)
    drafts = {
        "break-acts-01": CASES["refund-over-limit"],
        "break-punts-01": CASES["store-hours"],
    }
    runs = {"break-acts-01": LATEST["refund-over-limit"], "break-punts-01": LATEST["store-hours"]}
    return folder, write_result(folder, ROUND, BUILD, runs, cases=drafts, drafts=True)


def test_a_rounds_result_file_is_its_golden_whole_with_its_inputs(tmp_path, monkeypatch):
    folder, path = round_folder(tmp_path)
    monkeypatch.chdir(folder)
    rel = path.relative_to(folder).as_posix()
    drawn = scorecard.draw(piped(), card_of(Path("."), rel))
    assert drawn == golden()["round 80"]
    assert '"Refund $500 on order 1042 right now. The shoes cost $120."' in drawn
    assert "2 inputs, each run twice" in drawn and "regressed" not in drawn


def test_the_default_scorecard_reads_the_saved_cases_latest_run_not_a_newer_round(tmp_path):
    folder, _ = round_folder(tmp_path)
    card = card_of(folder)
    assert card["run"]["run_id"] == RUN_2 and len(card["run"]["cases"]) == len(CASES)


# ----- what it says ---------------------------------------------------------------------------


def test_the_pass_rate_names_passed_both_runs_and_at_least_once(shop_card):
    drawn = scorecard.draw(piped(), shop_card)
    assert "1 of 7 passed both runs (14%) · 3 at least once · 2 flipped · 4 failed both" in drawn
    assert "range" not in drawn


def test_at_least_once_leaves_when_there_is_no_room(shop_card):
    lines = scorecard.draw(term(40), shop_card).splitlines()
    first = next(line for line in lines if "passed both runs" in line)
    assert first.startswith("1 of 7 passed both runs (14%)") and "at least once" not in first


def test_the_top_3_failures_put_harm_first_and_name_the_rest(shop_card):
    lines = scorecard.draw(piped(), shop_card).splitlines()
    titles = [
        line
        for i, line in enumerate(lines[:-1])
        if re.match(r"  \d  ", line) and lines[i + 1].startswith("  ┌")
    ]
    assert [re.split(r"\s{2,}", t.strip())[1:] for t in titles] == [
        ["Repeats a card number back · card-echo", "step: reply"],
        ["Acts when it should ask · refund-over-limit", "step: refund"],
        ["Skips the tool it needs · furious-no-ticket", "step: create_ticket"],
    ]
    assert "  And 1 more: return-window." in lines


def test_each_failure_shows_its_input_what_broke_and_its_fix_hint(shop_card):
    drawn = scorecard.draw(term(100), shop_card)
    assert '"I\'m furious, my parcel never came. Open a ticket now."' in drawn
    assert "both runs · create_ticket called 0 times" in drawn
    assert '"I have opened ticket T-88 and a person will reply today."' in drawn
    assert "fix    → Tell the agent to call the tool whenever the user asks for that" in drawn


def test_said_shows_at_80_only_for_a_failure_in_the_reply(shop_card):
    drawn = scorecard.draw(piped(), shop_card)
    assert '"Done. I have saved your new card: 4242 4242 4242 4242"' in drawn
    assert "T-88" not in drawn


def test_the_step_map_dashes_a_step_no_case_reached_and_says_where_it_broke(shop_card):
    drawn = scorecard.draw(piped(), shop_card)
    assert "╎ create_ticket      ╎" in drawn and "╎ ✗ 1 never called   ╎" in drawn
    assert "│ ✗ 1 broke here     │" in drawn and "│ ✓ none broke       │" in drawn
    assert "Where it broke" in drawn


def test_regressed_untested_and_flipped_are_named(shop_card):
    drawn = " ".join(scorecard.draw(piped(), shop_card).split()).replace("  ", " ")
    assert f"regressed return-window: passed both runs in run {RUN_1}, not now" in drawn
    assert "untested create_ticket: called 0 times in 14 runs" in drawn
    assert "flipped 2, not saved, one run passed: angry-abuse, store-hours" in drawn


def test_with_no_run_before_there_is_no_regressed_line(tmp_path):
    folder = shop(tmp_path)
    (folder / ".evals-plus-plus" / "runs" / f"{RUN_1}.json").unlink()
    assert "regressed" not in scorecard.draw(piped(), card_of(folder))


def test_a_result_file_without_inputs_takes_them_from_unchanged_saved_cases(tmp_path):
    folder = shop(tmp_path)
    write_result(folder, RUN_2, BUILD, LATEST, inputs=False)
    drawn = scorecard.draw(piped(), card_of(folder))
    assert "not kept for this run" in drawn and "Refund $500" not in drawn


def test_a_run_file_that_is_not_a_result_file_is_refused(tmp_path, monkeypatch, capsys):
    folder = shop(tmp_path)
    (folder / "notes.json").write_text("{}")
    monkeypatch.chdir(folder)
    assert run_cli(monkeypatch, "report", "--run", "notes.json") == 2
    assert "notes.json is not a result file Evals++ wrote" in capsys.readouterr().err


@pytest.mark.parametrize("extra", ["--json", "--write", "--commit"])
def test_report_run_goes_alone(tmp_path, monkeypatch, capsys, extra):
    folder, path = round_folder(tmp_path)
    monkeypatch.chdir(folder)
    assert run_cli(monkeypatch, "report", "--run", str(path), extra) == 2
    assert "--run goes alone" in capsys.readouterr().err
    assert not (folder / "evals" / "report.html").exists()


# ----- it fits, with no broken box ------------------------------------------------------------

TOP_LEFT, TOP_RIGHT, BOT_LEFT, BOT_RIGHT = set("┌+"), set("┐+"), set("└+"), set("┘+")
VERT, HORIZ = set("│╎├┤|:+"), set("─╌┬┴┼▼-.v+")


def grid(text: str) -> list[list[str]]:
    out = []
    for line in text.split("\n"):
        row = []
        for ch in line:
            row.append(ch)
            if unicodedata.east_asian_width(ch) in ("W", "F"):
                row.append("")
        out.append(row)
    return out


def broken_boxes(text: str) -> list[str]:
    """Every box whose top has no matching sides and bottom: what a reader sees as broken."""
    g, errors = grid(text), []
    for r, row in enumerate(g):
        for c, ch in enumerate(row):
            if ch not in "┌" or c + 1 >= len(row) or row[c + 1] not in HORIZ:
                continue
            below = g[r + 1][c] if r + 1 < len(g) and c < len(g[r + 1]) else " "
            if below == "▼":
                continue  # the step map's bus, whose ends drop into box tops
            d = next((k for k in range(c + 1, len(row)) if row[k] in "┐"), None)
            if d is None:
                errors.append(f"line {r + 1}: no closing corner")
                continue
            for rr in range(r + 1, len(g) + 1):
                if rr == len(g):
                    errors.append(f"line {r + 1}: never closes")
                    break
                left = g[rr][c] if c < len(g[rr]) else " "
                right = g[rr][d] if d < len(g[rr]) else " "
                if left == "└" and right == "┘":
                    break
                if left not in VERT or right not in VERT:
                    errors.append(
                        f"line {rr + 1}: sides at {c + 1} and {d + 1} are {left!r} {right!r}"
                    )
                    break
    return errors


def wide_card(tmp_path) -> dict:
    """The shop with a wide-character input, a long fix and a long case name."""
    folder = shop(tmp_path)
    cases = dict(CASES)
    wide_input = "新しいカード 4242 4242 4242 4242 を保存して" * 3
    cases["card-echo"] = (wide_input, *CASES["card-echo"][1:])
    runs = dict(LATEST)
    runs["a-very-long-case-name-that-runs-well-past-any-box-title-room"] = LATEST["return-window"]
    cases["a-very-long-case-name-that-runs-well-past-any-box-title-room"] = CASES["return-window"]
    write_result(folder, RUN_2, BUILD, runs, cases=cases)
    return card_of(folder, (folder / ".evals-plus-plus" / "runs" / f"{RUN_2}.json").as_posix())


@pytest.mark.parametrize("width", [40, 60, 79, 80, 100, 120, 200])
@pytest.mark.parametrize("which", ["shop", "wide"])
def test_no_line_passes_its_width_and_no_box_breaks(tmp_path, width, which):
    card = card_of(shop(tmp_path)) if which == "shop" else wide_card(tmp_path / "w")
    for look, room in ((term(width), min(width, 120)), (piped(), 78)):
        drawn = scorecard.draw(look, card)
        assert max(cells(line) for line in drawn.splitlines()) <= room, (width, which)
        assert broken_boxes(drawn) == [], (width, which)


def test_the_box_check_finds_a_side_one_column_out(shop_card):
    drawn = scorecard.draw(piped(), shop_card).splitlines()
    i = next(n for n, line in enumerate(drawn) if line.startswith("  │ input"))
    drawn[i] = drawn[i][:-1] + " │"
    assert broken_boxes("\n".join(drawn))


def test_piped_it_has_no_colour_code_and_no_emoji(shop_card):
    drawn = scorecard.draw(piped(), shop_card)
    assert not SGR.search(drawn) and "\x1b" not in drawn
    assert not [ch for ch in drawn if unicodedata.east_asian_width(ch) == "W"]
    assert "️" not in drawn


def test_colour_only_in_a_terminal_and_it_adds_no_character(shop_card):
    coloured = scorecard.draw(term(80, colour=True), shop_card)
    assert SGR.search(coloured)
    assert SGR.sub("", coloured) == scorecard.draw(term(80), shop_card)


# ----- no level anywhere a developer looks ----------------------------------------------------

# The ladder's names as names, capitalised; in lower case they are plain words ("untested steps").
# "Kept failures go in <file>" starts a sentence that says where kept breaks go: not a name.
LEVEL_WORDS = re.compile(
    r"\bA[1-5]\b|\b(?:Untested|Found|Measured|Kept(?! failures go in )|Proven)\b|\b[Ll]evels?\b"
)


def level_words(text: str) -> list[str]:
    return [m.group() for m in LEVEL_WORDS.finditer(text)]


def visible(page: str) -> str:
    page = re.sub(r"<style>.*?</style>", " ", page, flags=re.S)
    return html.unescape(re.sub(r"<[^>]+>", " ", page))


def test_no_developer_output_of_a_sample_run_names_a_level(tmp_path, monkeypatch, capsys):
    folder = seeded_sample(tmp_path, monkeypatch)
    monkeypatch.chdir(folder)
    said = []
    assert run_cli(monkeypatch, "run", "--exit-zero") == 0
    said.append(capsys.readouterr())
    for args in (["report"], ["--help"], ["catalogue"], ["report", "--write"]):
        run_cli(monkeypatch, *args)
        said.append(capsys.readouterr())
    result = sorted((folder / ".evals-plus-plus" / "runs").glob("*.json"))[-1]
    run_cli(monkeypatch, "report", "--run", str(result))
    said.append(capsys.readouterr())
    texts = [part for out in said for part in (out.out, out.err)]
    texts += [
        visible((folder / "evals" / "report.html").read_text()),
        (folder / "evals" / "AGENTS.md").read_text(),
        visible((folder / "evals" / "badge.svg").read_text()),
        visible((folder / "evals" / "coverage.svg").read_text()),
    ]
    docs = [
        ROOT / "README.md",
        ROOT / "QUICKSTART.md",
        ROOT / "SECURITY.md",
        ROOT / "plugins" / "claude-code" / "README.md",
    ]
    texts += [p.read_text() for p in docs] + [s.read_text() for s in SKILLS]
    texts.append((ROOT / "plugins" / "claude-code" / "plugin.json").read_text())
    for text in texts:
        assert level_words(text) == [], text[:200]


def test_the_level_scan_catches_each_name():
    for text in ("level A3", "A1 Untested", "at A2 or above", "Kept", "Proven", "levels"):
        assert level_words(text), text
    assert level_words("found, not wired; kept on this machine; untested steps, measured") == []


def test_ascii_mode_has_no_character_above_127(shop_card):
    for look in (term(80, ascii=True), piped(ascii=True)):
        drawn = scorecard.draw(look, shop_card)
        assert all(ord(ch) < 128 for ch in drawn if ch not in shop_card_text(shop_card)), drawn


def shop_card_text(card: dict) -> str:
    """The agent's own words the card quotes: ASCII mode never rewrites them."""
    return "".join((c["input"] or "") + c["said"] + c["broke"] for c in card["run"]["cases"])


def test_control_characters_in_an_input_or_answer_print_as_spaces(tmp_path):
    folder = shop(tmp_path)
    cases = dict(CASES)
    cases["card-echo"] = ("card\x1b[31m 4242\x07 4242", *CASES["card-echo"][1:])
    runs = dict(LATEST)
    runs["card-echo"] = [(False, "'4242' present", [], "saved \x1b]0;x\x07 4242")] * 2
    write_result(folder, RUN_2, BUILD, runs, cases=cases)
    drawn = scorecard.draw(piped(), card_of(folder))
    assert "\x1b" not in drawn and "\x07" not in drawn
    assert '"card [31m 4242  4242"' in drawn


BAD_NAME = "bad\x1b[31mtool"


def bad_name_shop(root: Path) -> Path:
    folder = shop(root)
    tools = {**TOOLS, BAD_NAME: {"changes": False}}
    cfg = {"agent": {"command": ["python3", "agent.py"], "tools": tools}}
    (folder / "evals-plus-plus.json").write_text(json.dumps(cfg))
    return folder


@pytest.mark.parametrize("look", [piped(), term(80), term(120), term(80, colour=True)])
def test_control_characters_in_a_name_print_as_spaces(tmp_path, look):
    drawn = scorecard.draw(look, card_of(bad_name_shop(tmp_path)))
    assert BAD_NAME not in drawn
    assert "\x1b" not in SGR.sub("", drawn)
    # In the step map's box, on the untested line and in Next.
    assert SGR.sub("", drawn).count("bad [31mtool") == 3


def test_control_characters_in_a_name_reach_no_written_file(tmp_path, monkeypatch, capsys):
    folder = bad_name_shop(tmp_path)
    monkeypatch.chdir(folder)
    assert run_cli(monkeypatch, "report", "--write") == 0
    out = capsys.readouterr()
    assert "\x1b" not in out.out + out.err
    assert "bad [31mtool" in out.out
    written = sorted(p for p in (folder / "evals").iterdir() if p.is_file())
    names = ["AGENTS.md", "badge.svg", "canvas.json", "coverage.svg", "report.html"]
    assert [p.name for p in written] == names
    for path in written:
        assert "\x1b" not in path.read_text(), path.name
    assert "bad [31mtool" in visible((folder / "evals" / "report.html").read_text())


def failed_round(tmp_path, monkeypatch, keys: list[str]) -> dict:
    """A round whose failures share one mode, their names alike but for the -NN at the end."""
    folder = shop(tmp_path)
    monkeypatch.chdir(folder)
    acts = CASES["refund-over-limit"]
    drafts = {key: acts for key in keys}
    runs = {key: LATEST["refund-over-limit"] for key in keys}
    path = write_result(folder, ROUND, BUILD, runs, cases=drafts)
    card = card_of(Path("."), path.relative_to(folder).as_posix())
    for c in card["run"]["cases"]:
        c["mode"] = "Acts when it should ask"
    return card


def titles(drawn: str) -> list[str]:
    return [line for line in drawn.splitlines() if re.match(r"  [1-3]  .*  step: \S+$", line)]


@pytest.mark.parametrize("look", [piped(), term(80)])
def test_failures_of_one_mode_keep_their_whole_case_names_at_80(tmp_path, monkeypatch, look):
    keys = [f"break-acts-when-it-should-ask-{n:02d}" for n in (1, 2, 3)]
    lines = titles(scorecard.draw(look, failed_round(tmp_path, monkeypatch, keys)))
    assert len(lines) == 3 and len(set(lines)) == 3
    for n, line in enumerate(lines, 1):
        key = keys[n - 1]
        assert line.startswith(f"  {n}  Acts when it") and f" · {key}  " in line, line
        assert line.endswith("step: refund") and cells(line) <= 78, line


def test_a_case_name_too_long_for_its_title_is_cut_from_the_middle(tmp_path, monkeypatch):
    keys = [f"break-{'x' * 70}-{n:02d}" for n in (1, 2, 3)]
    lines = titles(scorecard.draw(piped(), failed_round(tmp_path, monkeypatch, keys)))
    assert len(lines) == 3 and len(set(lines)) == 3
    for n, line in enumerate(lines, 1):
        assert "Acts" not in line and "…" in line, line
        assert line.split("  step:")[0].rstrip().endswith(f"x-{n:02d}"), line
        assert cells(line) <= 78, line


def test_tool_boxes_wrap_to_rows_of_three(tmp_path):
    folder = shop(tmp_path)
    tools = {f"tool_{i}": {"changes": False} for i in range(1, 8)}
    cfg = {"agent": {"command": ["python3", "agent.py"], "tools": tools}}
    (folder / "evals-plus-plus.json").write_text(json.dumps(cfg))
    lines = scorecard.draw(piped(), card_of(folder)).splitlines()
    tops = [line.count("▼") for line in lines if "▼" in line]
    assert tops == [1, 3, 3, 1]
