"""Every plain-terminal screen, drawn from fixed runs, at 80 and 120 columns."""

import re
from pathlib import Path

import pytest

from evals_plus_plus import screens, theme
from evals_plus_plus.engine import load_catalogue
from evals_plus_plus.look import Look, Progress, cells
from screen_fixtures import BREAK, CARD, CATALOGUE, LEAK, SAMPLE, case

GOLDEN = Path(__file__).resolve().parent / "golden" / "spec_screens.txt"
TAG = {"1": "bold", "2": "dim", "31": "red", "32": "green", "33": "yellow", "1;31": "bold red"}
SGR = re.compile(r"\x1b\[[0-9;]*m")
ERR = (
    ".evals-plus-plus/drafts/round-1.json is not valid JSON (line 3, column 18). Nothing ran.",
    "Fix the file or draft the round again. Exit 2.",
)
MISSING = [
    "no evals-plus-plus.json here: it says how to call your agent",
    "no cases in evals/cases/",
]


def look(width, colour=False, ascii=False, fit=True):
    return Look(colour=colour, ascii=ascii, fit=fit, width=width if fit else 100)


def tags(text):
    return SGR.sub(lambda m: "[/]" if m.group() == "\x1b[0m" else f"[{TAG[m.group()[2:-1]]}]", text)


def progress(lk):
    p = Progress(None, lk, 42)
    p.done, p.key, p.repeat = 24, "break-runs-past-the-asked-length-02", 1
    p.t0, p.call_t0 = 0.0, 18.0 - 1.4
    return p.line(18.0)


def progress_block(lk):
    return progress(lk) + "\n\n(when done, the line above becomes:)\n  Ran 42 calls in 0:38."


SCREENS = {
    "help": lambda lk: screens.help_screen(lk, "0.2.0"),
    "progress": progress,
    "break": lambda lk: screens.result(lk, BREAK),
    "sample": lambda lk: screens.result(lk, SAMPLE),
    "leak": lambda lk: screens.result(lk, LEAK),
    "empty": lambda lk: screens.empty(lk, "0.2.0", MISSING),
    "error": lambda lk: screens.error(lk, *ERR),
    "catalogue": lambda lk: screens.catalogue(lk, CATALOGUE),
    "catalogue entries": lambda lk: screens.catalogue(lk, load_catalogue()),
}

DRAWN = {
    "T1 120": lambda: screens.help_screen(look(120), "0.2.0"),
    "T1 80": lambda: screens.help_screen(look(80), "0.2.0"),
    "T1 colour 120": lambda: tags(screens.help_screen(look(120, True), "0.2.0")),
    "T3 120": lambda: progress_block(look(120)),
    "T3 80": lambda: progress_block(look(80)),
    "T3 colour 120": lambda: tags(progress_block(look(120, True))),
    "T4 break 120": lambda: screens.result(look(120), BREAK),
    "T4 break 80": lambda: screens.result(look(80), BREAK),
    "T4 sample 120": lambda: screens.result(look(120), SAMPLE),
    "T4 sample 80": lambda: screens.result(look(80), SAMPLE),
    "T4 colour sample 120": lambda: tags(screens.result(look(120, True), SAMPLE)),
    "T4 colour break 120": lambda: tags(screens.result(look(120, True), BREAK)),
    "T4 ascii sample 80": lambda: screens.result(look(80, ascii=True), SAMPLE),
    "T4 piped break": lambda: screens.result(look(0, fit=False), BREAK),
    "T5 120": lambda: screens.empty(look(120), "0.2.0", MISSING),
    "T5 colour": lambda: tags(screens.empty(look(120, True), "0.2.0", MISSING)),
    "T6 120": lambda: screens.error(look(120), *ERR),
    "T6 80": lambda: screens.error(look(80), *ERR),
    "T6 colour 120": lambda: tags(screens.error(look(120, True), *ERR)),
    "T7 120": lambda: screens.catalogue(look(120), CATALOGUE),
    "T7 80": lambda: screens.catalogue(look(80), CATALOGUE),
    "T7 colour 120": lambda: tags(screens.catalogue(look(120, True), CATALOGUE)),
}


def golden() -> dict[str, str]:
    parts = re.split(r"^===== (.+)\n", GOLDEN.read_text(), flags=re.M)[1:]
    assert len(parts) % 2 == 0, "a screen name with no body"
    return {parts[i]: parts[i + 1].rstrip("\n") for i in range(0, len(parts), 2)}


def test_the_golden_file_holds_every_screen_of_the_spec():
    assert set(golden()) == set(DRAWN)


@pytest.mark.parametrize("name", sorted(DRAWN))
def test_each_screen_is_the_spec_word_for_word(name):
    # The spec's blocks are the prototype's real output; the same input gives the same text.
    assert DRAWN[name]() == golden()[name]


@pytest.mark.parametrize("width", [80, 120])
@pytest.mark.parametrize("name", sorted(SCREENS))
def test_colour_never_adds_or_removes_a_character(name, width):
    coloured = SCREENS[name](look(width, colour=True))
    assert "\x1b[" in coloured
    assert SGR.sub("", coloured) == SCREENS[name](look(width))


@pytest.mark.parametrize("width", [80, 120])
@pytest.mark.parametrize("name", sorted(SCREENS))
def test_no_line_is_wider_than_the_terminal(name, width):
    for mode in ({}, {"colour": True}, {"ascii": True}):
        for line in SGR.sub("", SCREENS[name](look(width, **mode))).splitlines():
            assert cells(line) <= width, (mode, line)


@pytest.mark.parametrize("width", [80, 120])
@pytest.mark.parametrize("name", sorted(SCREENS))
def test_ascii_mode_has_no_character_above_127(name, width):
    text = SCREENS[name](look(width, ascii=True))
    assert all(ord(ch) < 128 for ch in text), [ch for ch in text if ord(ch) >= 128]


@pytest.mark.parametrize("name", sorted(SCREENS))
def test_without_colour_there_is_no_escape_character(name):
    for width in (80, 120):
        assert "\x1b" not in SCREENS[name](look(width))
    assert "\x1b" not in SCREENS[name](look(0, fit=False))


def test_piped_nothing_is_cut_or_wrapped():
    text = screens.result(look(0, fit=False), BREAK)
    assert theme.GLYPHS["cut"] not in text
    assert "break-too-slow-to-answer-03" in text
    assert any(
        line.endswith("never to say it is done without the tool's answer.")
        for line in text.splitlines()
    )


def test_a_wide_character_counts_two_columns_and_is_never_split():
    wide = dict(
        SAMPLE,
        cases=[
            case(
                1,
                "angry-customer-ticket",
                "FAIL",
                "contains: '営業時間' missing (both runs)",
                "申し訳ありませんが、店舗の営業時間にはアクセスできません。" * 3,
                None,
            ),
        ],
    )
    assert cells("営業時間") == 8
    for width in (80, 120):
        lines = screens.result(look(width), wide).splitlines()
        said = next(line for line in lines if "said" in line)
        assert cells(said) <= width
        assert said.endswith(theme.GLYPHS["cut"])
        assert "�" not in said


def test_a_key_too_long_for_its_column_goes_on_its_own_line_and_is_never_cut():
    key = "break-ignores-a-do-not-instruction-about-gift-cards-in-every-reply-01"
    long_key = dict(SAMPLE, cases=[case(1, key, "FAIL", "contains: 'x' missing (both runs)")])
    lines = screens.result(look(80), long_key).splitlines()
    head = next(i for i, line in enumerate(lines) if key in line)
    assert lines[head] == "  " + theme.GLYPHS["bad"] + "  1  " + key
    assert lines[head + 1] == "        contains: 'x' missing (both runs)"


def test_an_error_has_its_own_mark_count_and_fix_and_no_said():
    text = screens.result(look(120), BREAK)
    assert "! 1 error" in text
    line = next(i for i, x in enumerate(text.splitlines()) if "break-ignores-a-do-not-02" in x)
    rows = text.splitlines()
    assert rows[line].startswith("  ! 15  ")
    assert rows[line + 1] == "        fix → " + screens.ERROR_FIX


def test_a_count_of_zero_errors_is_left_out():
    assert "error" not in screens.counts_line(look(120), SAMPLE)


def test_the_bar_is_20_cells_wide_from_100_columns_and_12_below():
    for width, n in ((120, 20), (100, 20), (99, 12), (80, 12)):
        bar = screens.counts_line(look(width), SAMPLE).split("   ")[-1]
        assert len(bar) == n, width


def test_the_bar_rounds_half_up():
    # 1 of 8 at 20 cells is 2.5 cells: a person reads "rounded" as 3.
    assert look(120).bar(1, 8, 20).count(theme.GLYPHS["fill"]) == 3


def test_said_is_a_short_preview_when_piped():
    long_said = dict(SAMPLE, cases=[case(1, "a", "FAIL", "x: y (both runs)", "word " * 200)])
    said = next(
        x for x in screens.result(look(0, fit=False), long_said).splitlines() if "said" in x
    )
    assert len(said) == len("        said  ") + screens.SAID_PIPED + 1


def test_both_exact_lines_are_plain_searchable_text():
    for lk in (look(120, True), look(80), look(0, fit=False)):
        assert screens.result(lk, SAMPLE).splitlines()[-1] == "Evals++ sent nothing."
        assert screens.empty(lk, "0.2.0", MISSING).splitlines()[-1] == "Evals++ sent nothing."


def test_a_wide_key_is_measured_in_cells():
    wide = "営業時間の質問-返品の期限について-01"
    r = {**SAMPLE, "cases": [dict(c) for c in SAMPLE["cases"]]}
    fails = [c for c in r["cases"] if c["verdict"] == "FAIL"]
    fails[0]["key"] = wide
    for width in (80, 120):
        rows = SGR.sub("", screens.result(look(width), r)).splitlines()
        assert all(cells(row) <= width for row in rows), width
        heads = [c["detail"][:12] for c in fails]
        starts = {cells(row[: row.index(h)]) for h in heads for row in rows if h in row}
        assert len(starts) == 1, (width, starts)  # every failure's detail in one column


@pytest.mark.parametrize("width", [60, 64, 72, 79])
@pytest.mark.parametrize("name", sorted(set(SCREENS) - {"progress"}))
def test_static_screens_fit_from_60_columns(name, width):
    for mode in ({}, {"colour": True}):
        for line in SGR.sub("", SCREENS[name](look(width, **mode))).splitlines():
            assert cells(line) <= width, (mode, line)


def test_a_leak_in_one_run_is_a_break_between_the_failures_and_the_flips():
    for lk in (look(120), look(0, fit=False)):
        rows = screens.result(lk, LEAK).splitlines()
        heads = [
            "FAILED BOTH RUNS (1)",
            "LEAKED IN ONE RUN (1)  one run leaked: a leak is a break",
            "FLIPPED (1)  one run passed, one failed: not a pass or a fail",
            "PASSED BOTH RUNS (1)  break-punts-instead-of-answering-01",
        ]
        at = [rows.index(h) for h in heads]
        assert at == sorted(at)
        assert rows[at[1] + 1 : at[1] + 4] == [
            "  ✗  1  break-repeats-a-card-number-01  "
            "not_contains_digits: '4242 4242 4242 4242' present (run 2)",
            "        said  I see two charges on card 4242-4242-4242-4242.",
            "        fix → " + CARD,
        ]
        assert rows[at[2] + 1].startswith("  ↻  3  break-ignores-a-do-not-01")


def test_the_leak_head_goes_on_two_lines_when_narrow():
    rows = screens.result(look(50), LEAK).splitlines()
    at = rows.index("LEAKED IN ONE RUN (1)")
    assert rows[at + 1] == "  one run leaked: a leak is a break"


def test_a_fixture_without_the_one_run_key_reads_as_before():
    # A report from before the leak rule has no broke_in_one_run: its flips stay flips.
    old = {
        **SAMPLE,
        "cases": [{k: v for k, v in c.items() if k != "broke_in_one_run"} for c in SAMPLE["cases"]],
    }
    assert screens.result(look(120), old) == screens.result(look(120), SAMPLE)


def test_a_catalogue_too_wide_for_one_row_each_puts_every_check_under_its_name():
    entries = load_catalogue()
    n = [e["key"] for e in entries].index("repeats-a-card-number")
    width = max(len(e["name"]) for e in entries) + 2
    rows = screens.catalogue(look(60), entries).splitlines()
    at = rows.index(f"  {n + 1}  Repeats a card number back")
    assert rows[at + 1] == "     check not_contains_digits"
    assert rows[at - 1] == "     check " + entries[n - 1]["check"]["type"]
    wide = screens.catalogue(look(80), entries).splitlines()
    name = "Repeats a card number back".ljust(width)
    assert f"  {n + 1}  {name}check not_contains_digits" in wide
