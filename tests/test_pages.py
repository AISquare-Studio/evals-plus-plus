"""The report's two pages and the share card, from one run: the shared page and the card hold
names, counts and verdicts only; the page in .evals-plus-plus/ adds inputs, answers and the fix."""

from __future__ import annotations

import json
import re
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from evals_plus_plus import pages, report, sharecard
from evals_plus_plus.canvas import build_canvas
from test_engine import run_cli
from test_save import FOUR, sample_repo, strings
from test_scorecard import BUILD, CASES, LATEST, RUN_1, RUN_2, WHEN, card_of, level_words, shop
from test_scorecard import visible as page_text

FIX_ID, OLD_FIX = "20261206T120000-dddddd", "20261205T120000-eeeeee"
DIFF = (
    "--- a/agent.py\n+++ b/agent.py\n@@ -68,2 +72,3 @@ elif 'furious' in low:\n"
    "     answer = 'I am sorry your parcel has not arrived.'\n"
    "-    answer += ' I have opened ticket T-88 for you right now.'\n"
    "+    ticket = use('create_ticket', reason='parcel missing for the customer')\n"
)
HELD_INPUT = "My box arrived empty and nobody answers the phone"


def write_fix(folder: Path, fix_id: str = FIX_ID, **extra) -> Path:
    """A proof record as `evals++ fix --prove` writes it, in .evals-plus-plus/fixes/."""
    data = {
        "tool": "evals-plus-plus",
        "version": "0.2.0",
        "fix_id": fix_id,
        "calls": 24,
        "saved": [
            {
                "key": "furious-no-ticket",
                "mode": "skips-the-tool-it-needs",
                "mode_name": "Skips the tool it needs",
                "before": [False, False],
                "after": [True, True],
                "one": False,
                "verdict": "fixed",
            },
            {
                "key": "card-echo",
                "mode": "repeats-a-card-number",
                "mode_name": "Repeats a card number back",
                "before": [False, False],
                "after": [False, False],
                "one": True,
                "verdict": "still broken",
            },
            {
                "key": "order-status",
                "mode": None,
                "mode_name": None,
                "before": [True, True],
                "after": [True, True],
                "one": False,
                "verdict": "still passes",
            },
        ],
        "held_back": [
            {
                "mode": "skips-the-tool-it-needs",
                "mode_name": "Skips the tool it needs",
                "before": [False, False],
                "after": [True, True],
                "verdict": "fixed",
            },
            {
                "mode": "skips-the-tool-it-needs",
                "mode_name": "Skips the tool it needs",
                "before": [False, False],
                "after": [True, False],
                "verdict": "can't tell yet",
            },
        ],
        "files": ["agent.py"],
        "diff": DIFF,
        "additions": 1,
        "removals": 1,
        "changed_since_copy": [],
        "errors_on_copy": 0,
        "changes": [],
        "sent": [],
    }
    data.update(extra)
    path = folder / ".evals-plus-plus" / "fixes" / f"{fix_id}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2))
    return path


def built(folder: Path) -> tuple[dict, dict, dict]:
    canvas = build_canvas(folder, WHEN, BUILD)
    card = card_of(folder)
    shared, local = pages.build(folder, canvas, card)
    return shared, local, card


def secrets_of_shop() -> set[str]:
    """Every input, answer and seen text of the shop's runs, the fix's code, the held-back input."""
    found = {text for text, _, _ in CASES.values()}
    for pair in LATEST.values():
        for _, seen, calls, output in pair:
            found.update({seen, output})
            found.update(strings([c.get("args") for c in calls]))
    found.update(line[1:].strip() for line in DIFF.splitlines() if line[:1] in "+- ")
    found.add(HELD_INPUT)
    return {s for s in found if isinstance(s, str) and len(s) >= 12}


@pytest.fixture
def shop_fixed(tmp_path):
    folder = shop(tmp_path)
    write_fix(folder)
    return folder


# ----- the shared page and the card hold no input and no answer -----------------------------


def test_no_input_answer_seen_text_or_fix_code_reaches_the_shared_page_card_or_canvas(
    shop_fixed,
):
    shared, local, _ = built(shop_fixed)
    secret = secrets_of_shop()
    assert len(secret) >= 12
    outside = {
        "evals/report.html": report.html_report(shared),
        "card.svg": local[pages.CARD],
        "evals/canvas.json": json.dumps(shared, indent=2),
    }
    for name, text in outside.items():
        for words in secret:
            assert words not in text, (name, words)
            assert json.dumps(words)[1:-1] not in text, (name, words)
    # The control: the local page shows what the others leave out.
    page = local[pages.LOCAL_PAGE]
    for text, _, _ in CASES.values():
        assert report._e(text) in page
    assert report._e(LATEST["furious-no-ticket"][0][3]) in page


def test_on_a_sample_run_the_shared_page_and_card_hold_none_of_its_inputs_or_answers(
    tmp_path, monkeypatch, capsys
):
    work = sample_repo(tmp_path, monkeypatch, capsys, runs=2)
    assert run_cli(monkeypatch, "report", "--write") == 0
    capsys.readouterr()
    secret = set()
    for path in (work / ".evals-plus-plus" / "runs").glob("*.json"):
        for row in json.loads(path.read_text())["results"]:
            secret.add(row["output"])
            secret.update(c["seen"] for c in row["checks"] if c.get("seen"))
    for path in (work / "evals" / "cases").glob("*.json"):
        secret.add(json.loads(path.read_text())["input"])
    secret = {s for s in secret if isinstance(s, str) and len(s) >= 12}
    assert len(secret) >= 10
    shared = (work / "evals" / "report.html").read_text()
    card = (work / ".evals-plus-plus" / "card.svg").read_text()
    local = (work / ".evals-plus-plus" / "report.html").read_text()
    for text in (shared, card):
        for words in secret:
            assert words not in text and report._e(words) not in text, words
    inputs = [json.loads(p.read_text())["input"] for p in (work / "evals" / "cases").glob("*")]
    assert all(report._e(i) in local for i in inputs)


def test_the_local_page_and_card_are_written_only_in_the_folder_git_ignores(
    tmp_path, monkeypatch, capsys
):
    work = sample_repo(tmp_path, monkeypatch, capsys)
    before = {p for p in work.rglob("*") if ".git" not in p.parts}
    assert run_cli(monkeypatch, "report", "--write") == 0
    out = capsys.readouterr().out
    new = {p.relative_to(work).as_posix() for p in work.rglob("*") if ".git" not in p.parts}
    new -= {p.relative_to(work).as_posix() for p in before}
    local = {".evals-plus-plus/report.html", ".evals-plus-plus/card.svg"}
    assert new == {f"evals/{n}" for n in FOUR} | local
    ignored = subprocess.run(
        ["git", "check-ignore", *sorted(local)], cwd=work, capture_output=True, text=True
    )
    assert ignored.returncode == 0 and sorted(ignored.stdout.split()) == sorted(local)
    status = subprocess.run(["git", "status", "--porcelain"], cwd=work, capture_output=True)
    assert b".evals-plus-plus" not in status.stdout
    assert "On this machine only · in .evals-plus-plus/, which git ignores\n" in out
    assert "\n  report.html   the report with each case's input and answers" in out
    assert "\n  card.svg      the share card, 1200 by 630: counts and names only\n" in out


def test_both_pages_and_the_card_come_from_one_run(shop_fixed):
    shared, local, card = built(shop_fixed)
    facts = shared["summary"]
    assert facts["run_id"] == card["run"]["run_id"] == RUN_2
    assert facts["fix"]["fix_id"] == FIX_ID
    assert report.html_report(shared) != local[pages.LOCAL_PAGE]
    assert local[pages.CARD] == sharecard.card_svg(facts, shared)


def test_report_without_write_still_writes_nothing(tmp_path, monkeypatch, capsys):
    work = sample_repo(tmp_path, monkeypatch, capsys)
    assert run_cli(monkeypatch, "report") == 0
    assert not (work / ".evals-plus-plus" / "report.html").exists()
    assert not (work / ".evals-plus-plus" / "card.svg").exists()
    assert not (work / "evals" / "report.html").exists()


@pytest.mark.parametrize("kind", ["link", "file"])
def test_a_home_that_is_a_link_or_a_file_gets_no_local_page_and_evals_stays_saved(
    tmp_path, monkeypatch, capsys, kind
):
    work = sample_repo(tmp_path, monkeypatch, capsys)
    real = work / ".evals-plus-plus"
    out = capsys.readouterr()
    canvas = build_canvas(work, WHEN, BUILD)
    card = card_of(work)
    _, local = pages.build(work, canvas, card)
    elsewhere = tmp_path / "elsewhere"
    real.rename(elsewhere)
    if kind == "link":
        real.symlink_to(elsewhere)
    else:
        real.write_text("not a folder\n")
    with pytest.raises(pages_save().Unsaved, match="local report"):
        pages_save().write_local(work, local)
    assert not (elsewhere / "report.html").exists()
    assert out.err == ""


def pages_save():
    from evals_plus_plus import save

    return save


# ----- the risk leader's summary ------------------------------------------------------------


def test_the_shared_page_opens_with_the_plain_summary_before_any_number_card(shop_fixed):
    page = report.html_report(built(shop_fixed)[0])
    heads = ["What was tested", "What failed", "Fixes tried", "What was not tested"]
    where = [page.index(f"<h3>{h}</h3>") for h in heads]
    assert where == sorted(where)
    assert page.index('id="plain"') < page.index('class="summary"') < page.index('id="canvas"')
    assert page.index("<h1>") < page.index('id="plain"')


def test_the_summary_gives_passed_both_runs_and_at_least_once_and_no_grade(shop_fixed):
    page = report.html_report(built(shop_fixed)[0])
    plain = page_text(page[page.index('id="plain"') : page.index('class="summary"')])
    plain = re.sub(r"\s+([,.;:)])", r"\1", " ".join(plain.split())).replace("( ", "(")
    assert "Of the 7, passed both runs 1 of 7, at least once 3 of 7." in plain
    assert "Held-back cases that failed before, kept from the fix by a rule: 1 fixed, 1 can't " \
        "tell yet; passed both runs 1 of 2, at least once 2 of 2 after the " \
        "fix." in plain  # fmt: skip
    assert "The saved cases, on the copy: 1 fixed, 1 still broken; passed both runs 2 of 3, " \
        "at least once 2 of 3 after the fix." in plain  # fmt: skip
    assert "1 tool the agent can call no case called, so nothing here says whether it works: " \
        "create_ticket." in plain  # fmt: skip
    assert "4 cases of 7 broke: 4 failed both runs." in plain
    assert "2 cases flipped: passed one run, failed the other (angry-abuse, store-hours)." in plain
    assert level_words(page_text(page)) == []
    for word in ("grade", "score", "level", "%"):
        assert word not in plain.lower(), word


def test_with_no_fix_the_summary_says_none_was_tried(tmp_path):
    folder = shop(tmp_path)
    write_fix(folder, OLD_FIX)
    shared, local, _ = built(folder)
    assert shared["summary"]["fix"] is None
    page = report.html_report(shared)
    assert "No fix has been tried on this run yet." in page
    assert (
        "tries one on a copy of the repo, then checks it on cases kept from the fix by a rule."
        in page
    )
    assert "No fix tried yet." in local[pages.LOCAL_PAGE]
    assert "Then it" not in local[pages.CARD]


def test_each_case_is_listed_by_name_with_its_verdict_and_no_more(shop_fixed):
    shared = built(shop_fixed)[0]
    page = report.html_report(shared)
    table = page[page.index('id="verdicts"') :]
    table = table[: table.index("</section>")]
    for key in CASES:
        assert f"<code>{key}</code>" in table
    rows = re.findall(r"<tr><td>(.*?)</tr>", table)
    assert len(rows) == len(CASES)
    furious = next(r for r in rows if "furious-no-ticket" in r)
    assert "failed both runs" in furious and "Skips the tool it needs" in furious
    assert ">fixed<" in furious


@pytest.mark.parametrize("which", ["shared", "local"])
def test_each_page_is_one_file_that_loads_nothing(shop_fixed, which):
    shared, local, _ = built(shop_fixed)
    page = report.html_report(shared) if which == "shared" else local[pages.LOCAL_PAGE]
    assert page.startswith("<!doctype html>")
    assert "://" not in page.replace(f'xmlns="{report.SVG_NS}"', "")
    assert "src=" not in page
    assert all(h.startswith("#") for h in re.findall(r'href\s*=\s*["\']?([^"\'\s>]*)', page))
    for tag in ("<link", "<iframe", "<object", "<embed", "<img", "@import", "fetch(", "xmlhttp"):
        assert tag not in page.lower()
    assert all(u.startswith("url(#") for u in re.findall(r"url\([^)]*\)", page))
    assert ("<script" in page) is (which == "local")


# ----- the latest fix ------------------------------------------------------------------------


def test_the_newest_fix_after_the_run_is_read_and_older_or_broken_ones_are_not(tmp_path):
    folder = shop(tmp_path)
    assert pages.latest_fix(folder, RUN_2) is None
    write_fix(folder, OLD_FIX)
    assert pages.latest_fix(folder, RUN_2) is None
    assert pages.latest_fix(folder, RUN_1)["fix_id"] == OLD_FIX
    write_fix(folder, FIX_ID)
    (folder / ".evals-plus-plus" / "fixes" / "zz-broken.json").write_text("{not json")
    (folder / ".evals-plus-plus" / "fixes" / "zz-list.json").write_text("[1, 2]")
    assert pages.latest_fix(folder, RUN_2)["fix_id"] == FIX_ID
    assert pages.latest_fix(folder, None) is None


# ----- the card ------------------------------------------------------------------------------


def test_the_card_is_1200_by_630_and_parses(shop_fixed):
    svg = built(shop_fixed)[1][pages.CARD]
    root = ET.fromstring(svg)
    assert root.tag == "{http://www.w3.org/2000/svg}svg"
    assert (root.get("width"), root.get("height"), root.get("viewBox")) == (
        "1200",
        "630",
        "0 0 1200 630",
    )
    assert "://" not in svg.replace(f'xmlns="{report.SVG_NS}"', "")
    for tag in ("<image", "<script", "<foreignObject", "href=", "@import"):
        assert tag not in svg


def test_the_card_holds_counts_and_the_top_three_failure_names(shop_fixed):
    shared, local, _ = built(shop_fixed)
    text = page_text(local[pages.CARD])
    facts = shared["summary"]
    top = facts["failures"][:3]
    assert len(facts["failures"]) == 4
    by = {v["case"]: v for v in facts["verdicts"]}
    for key in top:
        assert key in text
        assert (by[key]["mode"] or key)[:20] in text
    assert facts["failures"][3] not in text
    assert "It broke shoe-shop-support 4 ways." in text
    assert "This run: passed both runs 1 of 7 · at least once 3 of 7" in " ".join(text.split())
    assert "1 of 2" in text and "Then it tried a fix." in text
    assert level_words(text) == []


def test_the_card_says_proved_only_when_every_held_back_case_passes(tmp_path):
    folder = shop(tmp_path)
    held = [dict(json.loads(write_fix(folder).read_text())["held_back"][0])] * 3
    write_fix(folder, held_back=held, target="furious-no-ticket")
    text = page_text(built(folder)[1][pages.CARD])
    assert "Then it proved the fix." in text and "3 of 3" in text


def test_a_card_before_any_run_says_not_run_yet(tmp_path):
    folder = shop(tmp_path)
    for path in (folder / ".evals-plus-plus" / "runs").glob("*.json"):
        path.unlink()
    svg = built(folder)[1][pages.CARD]
    ET.fromstring(svg)
    assert "Not run yet." in page_text(svg)


# ----- the local page's click views ----------------------------------------------------------


def view_of(page: str, key: str) -> str:
    """The click view of the case `key`."""
    for view in re.findall(r'<article class="view".*?</article>', page, flags=re.S):
        if f"case: {key}<" in view:
            return view
    raise AssertionError(key)


def test_a_click_view_shows_the_input_both_answers_and_the_step_that_broke(shop_fixed):
    page = built(shop_fixed)[1][pages.LOCAL_PAGE]
    view = view_of(page, "angry-abuse")
    assert report._e(CASES["angry-abuse"][0]) in view
    for _, _, _, output in LATEST["angry-abuse"]:
        assert report._e(output) in view
    assert report._e(LATEST["angry-abuse"][1][1]) in view
    assert len(re.findall(r'<div class="run( bad)?">', view)) == 2 and 'class="run bad"' in view
    furious = view_of(page, "furious-no-ticket")
    assert re.search(
        r'class="node broke[^"]*"><code>create_ticket</code><span>✗ broke here: never', furious
    )
    refund = view_of(page, "refund-over-limit")
    assert re.search(r'class="node broke"><code>refund</code><span>✗ broke here<', refund)
    assert re.search(r'class="node dashed"><code>create_ticket</code><span>not called<', refund)


def test_a_fixed_case_shows_the_diff_and_before_and_after_with_its_held_back_cases(shop_fixed):
    view = view_of(built(shop_fixed)[1][pages.LOCAL_PAGE], "furious-no-ticket")
    assert "Fix 20261206T120000-dddddd, tried on a copy" in view
    assert '<span class="del">' in view and '<span class="add">' in view
    assert report._e("+    ticket = use('create_ticket', reason='parcel missing") in view
    rows = re.findall(r"<tr><th scope=\"row\">(.*?)</tr>", view, flags=re.S)
    assert len(rows) == 3
    assert "this case" in rows[0] and ">fixed<" in rows[0]
    assert all("held back" in r for r in rows[1:])
    assert ">fixed<" in rows[1] and ">can&#x27;t tell yet<" in rows[2]
    assert HELD_INPUT not in view


def test_without_a_fix_every_click_view_says_no_fix_tried_yet(tmp_path):
    page = built(shop(tmp_path))[1][pages.LOCAL_PAGE]
    views = re.findall(r'<article class="view".*?</article>', page, flags=re.S)
    assert len(views) == len(CASES)
    assert all("No fix tried yet." in v and '<pre class="diff">' not in v for v in views)


def test_inputs_and_answers_are_text_on_the_local_page_never_markup(tmp_path):
    folder = shop(tmp_path)
    run = folder / ".evals-plus-plus" / "runs" / f"{RUN_2}.json"
    data = json.loads(run.read_text())
    data["inputs"]["card-echo"]["input"] = "</pre><script>alert(1)</script><img src=x>"
    data["results"][0]["output"] = "<b onclick=x>bold</b> & </article>"
    run.write_text(json.dumps(data))
    page = built(folder)[1][pages.LOCAL_PAGE]
    assert "<script>alert" not in page and "<img" not in page and "<b onclick" not in page
    assert "&lt;/pre&gt;&lt;script&gt;alert(1)&lt;/script&gt;" in page
    assert page.count("<script>") == 1


def test_the_local_page_says_it_is_for_this_machine_and_opens_with_the_same_summary(shop_fixed):
    shared, local, _ = built(shop_fixed)
    page, out = local[pages.LOCAL_PAGE], report.html_report(shared)
    assert page.index("On this machine only") < page.index("<h1>")
    plain = out[out.index('id="plain"') : out.index('class="summary"')]
    assert plain in page
    assert page.index('class="summary"') < page.index('id="cases-open"') < page.index('id="canvas"')
