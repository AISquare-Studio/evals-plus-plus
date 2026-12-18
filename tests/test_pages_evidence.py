"""The pages and the card count a held-back case as proof of a fix only if it failed before."""

from __future__ import annotations

import json
import re

import pytest

from evals_plus_plus import pages, report
from test_pages import built, page_text, view_of, write_fix
from test_scorecard import shop

T, F = True, False
MODE = {"mode": "skips-the-tool-it-needs", "mode_name": "Skips the tool it needs"}


def held(before: list[bool], after: list[bool], verdict: str, **mark) -> dict:
    return dict(MODE, before=before, after=after, verdict=verdict, **mark)


FIXED = held([F, F], [T, T], "fixed")
STILL_PASSES = held([T, T], [T, T], "still passes")


def saved_rows(folder) -> list[dict]:
    return json.loads(write_fix(folder).read_text())["saved"]


def plain(page: str) -> str:
    text = page_text(page[page.index('id="plain"') : page.index('class="summary"')])
    return re.sub(r"\s+([,.;:)])", r"\1", " ".join(text.split()))


def test_held_back_cases_that_passed_before_and_a_still_broken_target_prove_nothing(tmp_path):
    # Every held-back case passed before and after, and the case the fix was for is still broken.
    folder = shop(tmp_path)
    saved = [
        dict(r, after=[F, F], verdict="still broken") if r["key"] == "furious-no-ticket" else r
        for r in saved_rows(folder)
    ]
    write_fix(folder, saved=saved, held_back=[STILL_PASSES] * 2, target="furious-no-ticket")
    shared, local, _ = built(folder)
    fix = shared["summary"]["fix"]
    assert fix["proved"] is False
    assert (fix["held_back"]["cases"], fix["held_back"]["kept"]) == (0, 2)
    card = page_text(local[pages.CARD])
    assert "Then it tried a fix." in card and "proved" not in card
    assert "2 of 2" not in card
    assert "could not test this fix" in card and "none of them failed before" in card
    said = plain(report.html_report(shared))
    assert "Held-back cases, kept from the fix by a rule: could not test this fix: none " \
        "failed before." in said  # fmt: skip
    assert "2 held back passed before too: not evidence." in said


def test_only_held_back_cases_that_failed_before_are_counted_and_the_rest_named_apart(tmp_path):
    folder = shop(tmp_path)
    write_fix(folder, held_back=[FIXED, STILL_PASSES, STILL_PASSES], target="furious-no-ticket")
    shared, local, _ = built(folder)
    proof = shared["summary"]["fix"]["held_back"]
    assert (proof["cases"], proof["passed_both"], proof["kept"]) == (1, 1, 3)
    assert proof["not_evidence"] == "2 held back passed before too: not evidence"
    card = page_text(local[pages.CARD])
    assert "1 of 1" in card and "held-back cases that failed before" in card
    assert "3 of 3" not in card and "with 3 cases it had kept back" in card
    said = plain(report.html_report(shared))
    assert "Held-back cases that failed before, kept from the fix by a rule: 1 fixed; passed " \
        "both runs 1 of 1, at least once 1 of 1 after the fix." in said  # fmt: skip
    view = view_of(local[pages.LOCAL_PAGE], "furious-no-ticket")
    rows = re.findall(r"<tr><th scope=\"row\">(.*?)</tr>", view, flags=re.S)
    assert len(rows) == 2 and "held back" in rows[1] and ">fixed<" in rows[1]
    assert "2 held back passed before too: not evidence." in view


def test_a_click_view_whose_held_back_cases_all_passed_before_cannot_test_the_fix(tmp_path):
    folder = shop(tmp_path)
    write_fix(folder, held_back=[STILL_PASSES] * 2, target="furious-no-ticket")
    view = view_of(built(folder)[1][pages.LOCAL_PAGE], "furious-no-ticket")
    rows = re.findall(r"<tr><th scope=\"row\">(.*?)</tr>", view, flags=re.S)
    assert len(rows) == 2 and "held back: could not test this fix" in rows[1]
    assert ">can&#x27;t tell yet<" in rows[1]
    assert "2 held back passed before too: not evidence." in view


# Each line breaks one condition of "proved" on a fix that is otherwise proved.
BROKEN = {
    "held back passes once": {"held_back": [FIXED, held([F, F], [T, F], "can't tell yet")]},
    "target still broken": {"target": "card-echo"},
    "target can't tell yet": {"verdict": "can't tell yet"},
    "a held-back case regressed": {"held_back": [FIXED, held([T, T], [F, F], "regressed")]},
    "none failed before": {"held_back": [STILL_PASSES, STILL_PASSES]},
    "marked not evidence": {"held_back": [dict(FIXED, evidence=False)]},
}


@pytest.mark.parametrize("change", [None, *BROKEN], ids=["proved", *BROKEN])
def test_the_card_says_proved_only_when_every_condition_holds(tmp_path, change):
    folder = shop(tmp_path)
    saved = saved_rows(folder)
    fix = {"held_back": [FIXED, FIXED], "target": "furious-no-ticket", "saved": saved}
    edit = dict(BROKEN.get(change, {}))
    if "verdict" in edit:
        fix["saved"] = [
            dict(r, after=[T, F], verdict=edit.pop("verdict"))
            if r["key"] == "furious-no-ticket"
            else r
            for r in saved
        ]
    fix.update(edit)
    write_fix(folder, **fix)
    shared, local, _ = built(folder)
    card = page_text(local[pages.CARD])
    assert shared["summary"]["fix"]["proved"] is (change is None)
    assert ("Then it proved the fix." in card) is (change is None)


def test_a_whole_fix_is_for_every_case_that_broke_before(tmp_path):
    # With no target, the fix was for every saved case that broke in its run before.
    folder = shop(tmp_path)
    write_fix(folder, held_back=[FIXED])
    assert built(folder)[0]["summary"]["fix"]["proved"] is False
    saved = [dict(r, after=[T, T], verdict="fixed") if r["before"] == [F, F] else r
             for r in saved_rows(folder)]  # fmt: skip
    write_fix(folder, held_back=[FIXED], saved=saved)
    assert built(folder)[0]["summary"]["fix"]["proved"] is True
