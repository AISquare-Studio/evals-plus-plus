"""The report's renderers: the HTML page, the pass-rate badge and the entry file. The coverage
badge and the page's coverage section are in test_coverage_badge.py."""

import copy
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from canvas_fixtures import (
    CHANGE,
    FIRST_RUN,
    FIXTURES,
    FULL,
    IMPROVED,
    LONG_AGENT,
    LONG_NAMES,
    LONG_TOOLS,
    REGRESSED,
    SEVEN_TOOLS,
    UNWIRED,
    ZERO,
    canvas,
    change,
    many,
    step,
    wide,
)
from evals_plus_plus.report import (
    ALL_KEPT,
    FOOT,
    MARKER,
    NONE_LISTED,
    PAGE_LIMIT,
    README_LINE,
    SVG_NS,
    badge_colour,
    badge_svg,
    entry_file,
    html_report,
)

ALL = pytest.mark.parametrize("canvas_dict", FIXTURES.values(), ids=FIXTURES.keys())
SECTIONS = {
    "head": None,
    "coverage": "Eval coverage",
    "canvas": "The step map",
    "change": "This run against the last",
    "next": "Next steps",
    "read": "How to read it",
    "foot": None,
}


def svgs(page: str) -> list[str]:
    return re.findall(r"<svg\b.*?</svg>", page, re.S)


def step_boxes(page: str) -> list[tuple[str, str]]:
    """Each step box as ("dashed" or "solid", its markup)."""
    found = re.findall(r'<g class="step" data-kind="\w+"( data-unreached)?>(.*?)</g>', page, re.S)
    return [("dashed" if mark else "solid", box) for mark, box in found]


def text_of(page: str) -> str:
    """What a reader sees: the page with its tags taken out."""
    return re.sub(r"<[^>]+>", "", page)


def colour_of(svg: str) -> str:
    rects = ET.fromstring(svg).findall(f"{{{SVG_NS}}}g/{{{SVG_NS}}}rect")
    return rects[-1].get("fill", "")


@ALL
def test_the_page_is_one_file_that_loads_nothing(canvas_dict):
    page = html_report(canvas_dict)
    assert page.startswith("<!doctype html>")
    assert len(page.encode("utf-8")) < 200_000
    assert "://" not in page
    assert "src=" not in page
    assert all(h.startswith("#") for h in re.findall(r'href\s*=\s*["\']?([^"\'\s>]*)', page))
    for tag in ("<link", "<script", "<iframe", "<object", "<embed", "<img", "@import"):
        assert tag not in page.lower()
    assert all(u.startswith("url(#") for u in re.findall(r"url\([^)]*\)", page))


@ALL
def test_every_section_is_there_in_order(canvas_dict):
    page = html_report(canvas_dict)
    where = [page.index(f'id="{s}"') for s in SECTIONS]
    assert where == sorted(where)
    for heading in filter(None, SECTIONS.values()):
        assert f"<h2>{heading}</h2>" in page
    assert page.count('<table class="steps">') == len(canvas_dict["agents"])
    assert FOOT in page
    assert "<b>Passed both runs</b>" in page and "<b>at least once</b>" in page


# The spec's section 7 footer, word for word: the page's own constant would follow a rewording.
SPEC_FOOT = (
    "Evals++ sent nothing. Raw answers stay in .evals-plus-plus/runs/ and are not in this file."
)


@ALL
def test_the_footer_is_the_specs_sentence(canvas_dict):
    page = html_report(canvas_dict)
    foot = page[page.index('<footer id="foot">') :]
    assert foot.startswith(f'<footer id="foot"><p class="sent">{SPEC_FOOT}</p>')


@ALL
def test_every_svg_opens_with_a_title(canvas_dict):
    page = html_report(canvas_dict)
    found = svgs(page)
    assert len(found) >= 1 + len(canvas_dict["agents"])
    for svg in found:
        assert re.match(r"<svg\b[^>]*><title\b[^>]*>[^<]+</title>", svg), svg[:200]


@ALL
def test_a_step_no_case_reaches_is_dashed_and_no_other_box_is(canvas_dict):
    boxes = step_boxes(html_report(canvas_dict))
    want = sum(len(a["steps"]) or 1 for a in canvas_dict["agents"])
    assert len(boxes) == want
    reached = [
        bool(s["cases"]) if a.get("wired") is not False else False
        for a in canvas_dict["agents"]
        for s in (a["steps"] or [{"cases": 0}])
    ]
    assert [kind for kind, _ in boxes] == ["solid" if r else "dashed" for r in reached]
    for kind, box in boxes:
        assert ("stroke-dasharray" in box) is (kind == "dashed"), kind


@ALL
def test_each_box_shows_its_name_and_mode_and_no_level(canvas_dict):
    page = html_report(canvas_dict)
    for agent in canvas_dict["agents"]:
        for s in agent["steps"]:
            if s["kind"] == "tool":
                assert f">{s['name']}</text>" in page
                assert s["mode"] in page
        assert agent["name"] in page
    for _, box in step_boxes(page):
        assert "<use " not in box and not re.search(r"\bA[1-5]\b", box)


def test_first_run_says_so_and_names_no_builds_pair():
    page = html_report(FIRST_RUN)
    reached = [box for kind, box in step_boxes(page) if kind == "solid"]
    assert len(reached) == 2
    assert all('<tspan class="m">first run</tspan>' in box for box in reached)
    # The reply and refund rows, and the run table's row; create_ticket is reached by no case.
    assert page.count('<span class="muted">first run</span>') == 3
    assert "First run: there is no earlier run to compare with yet." in page
    assert "→" not in page
    assert "▲" not in page and "▼" not in page


def cells(row: str) -> list[str]:
    return re.findall(r"<td>(.*?)</td>", row, re.S)


UNREACHED = '<span class="muted">no case reaches it</span>'


@pytest.mark.parametrize(
    ("fixture", "name"), [(FIRST_RUN, "create_ticket"), (CHANGE, "send_voucher")]
)
def test_a_step_no_case_reaches_says_so_under_latest_and_change(fixture, name):
    # After any number of runs, "not run yet" and "first run" would read as if a run were due.
    row = step_row(html_report(fixture), name)
    assert cells(row)[3:5] == [UNREACHED, UNREACHED]
    assert "not run yet" not in row and "first run" not in row


def test_an_unwired_agents_row_says_no_case_reaches_it():
    page = html_report(UNWIRED)
    row = next(r for r in re.findall(r"<tr>.*?</tr>", page, re.S) if "<td>the agent</td>" in r)
    assert cells(row)[3:5] == [UNREACHED, UNREACHED]


def test_an_unwired_agents_row_in_the_runs_table_says_no_case_reaches_it():
    # It can never have run, so "not run yet" and "first run" would promise a run.
    page = html_report(UNWIRED)
    runs = page[page.index('<section id="change">') :]
    runs = runs[: runs.index("</section>")]
    [row] = [r for r in re.findall(r"<tr>.*?</tr>", runs, re.S) if "<small>not wired" in r]
    got = cells(row)
    assert got[1:4] + got[5:] == [UNREACHED] * 5 and got[4] == "0 of 1 step"


def test_a_step_cases_reach_but_no_run_has_read_still_says_not_run_yet():
    c = copy.deepcopy(FIRST_RUN)
    _steps(c)[1]["latest"] = None
    assert cells(step_row(html_report(c), "refund"))[3:5] == [
        '<span class="muted">not run yet</span>',
        '<span class="muted">first run</span>',
    ]


def test_a_change_shows_improved_and_regressed_by_name_and_both_builds():
    page = html_report(CHANGE)
    for name in IMPROVED:
        assert f"<code>{name}</code>" in page
    for name in REGRESSED:
        assert f"<code>{name}</code>" in page
    assert '<tspan class="up">▲</tspan> 3 improved' in page
    assert '<tspan class="down">▼</tspan> 1 regressed' in page
    assert "<code>abc1234</code> → <code>def5678</code>" in page
    assert "was 7 of 12 (+2)" in page
    assert "= same" in page


def test_an_unwired_agent_is_one_dashed_box_beside_a_tool_no_case_reaches():
    page = html_report(UNWIRED)
    boxes = step_boxes(page)
    kinds = re.findall(r'<g class="step" data-kind="(\w+)" data-unreached>', page)
    assert sorted(kinds) == ["agent", "tool"]
    assert len(boxes) == 4
    assert "found, not wired" in page
    assert "0 of 1 step" in page
    assert "/evals++ break billing-bot" in text_of(page)


def test_seven_tools_wrap_to_rows_of_three():
    page = html_report(SEVEN_TOOLS)
    tops = re.findall(r'data-kind="tool"[^>]*>.*?<rect x="[^"]+" y="([^"]+)"', page, re.S)
    assert len(tops) == 7
    assert [tops.count(y) for y in sorted(set(tops), key=float)] == [3, 3, 1]
    assert len(step_boxes(page)) == 8


@pytest.mark.parametrize(
    ("fixture", "big", "badge"),
    [(ZERO, "not run yet", "not run yet"), (FULL, "12 of 12", "12/12 passed both runs")],
)
def test_not_run_yet_and_every_case_passed(fixture, big, badge):
    page = html_report(fixture)
    assert f'<div class="big">{big}</div>' in page
    assert f"evals++: {badge}" in badge_svg(fixture)


def test_every_step_kept_has_nothing_left_to_raise():
    page = html_report(FULL)
    assert "Nothing to raise" in page
    assert "stroke-dasharray" not in page


def hostile():
    bad = copy.deepcopy(CHANGE)
    bad["repo"] = "shop<b>&\"'x"
    agent = bad["agents"][0]
    agent["name"] = "<script>alert(1)</script>"
    agent["steps"][1]["name"] = 'ref<u>nd & "co\'s"'
    agent["steps"][0]["change"]["improved"] = ["case<i>&\"'"]
    agent["steps"][0]["why"] = "<em>why</em> & more"
    bad["next"][0]["command"] = '/evals++ break "<x>" & y'
    return bad


def test_names_holding_markup_ampersands_and_quotes_are_escaped():
    page = html_report(hostile())
    for raw in ("<script", "<u>", "<i>", "<em>", "<x>", 'shop<b>&"', 'ref<u>nd & "'):
        assert raw not in page
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page
    assert "shop&lt;b&gt;&amp;&quot;&#x27;x" in page
    assert "ref&lt;u&gt;nd &amp; &quot;co&#x27;s&quot;" in page
    assert "case&lt;i&gt;&amp;&quot;&#x27;" in page
    assert "&lt;em&gt;why&lt;/em&gt; &amp; more" in page


def test_control_characters_in_a_name_print_as_spaces():
    bad = copy.deepcopy(FIRST_RUN)
    bad["agents"][0]["name"] = "shop\x1b[31m\nsupport‮"
    page, entry = html_report(bad), entry_file(bad)
    assert "\x1b" not in page and "‮" not in page
    assert "\x1b" not in entry and "shop [31m support " in entry


def test_only_known_keys_are_read():
    planted = "the agent said: your card 4242 is refunded"
    bad = copy.deepcopy(CHANGE)
    bad["results"] = [{"said": planted}]
    bad["agents"][0]["answer"] = planted
    bad["agents"][0]["steps"][0]["seen"] = planted
    bad["agents"][0]["latest_run"]["input"] = planted
    for render in (html_report, badge_svg, entry_file):
        assert planted not in render(bad)


@ALL
def test_the_renderers_are_pure(canvas_dict):
    before = copy.deepcopy(canvas_dict)
    for render in (html_report, badge_svg, entry_file):
        assert render(canvas_dict) == render(canvas_dict)
    assert canvas_dict == before


@pytest.mark.parametrize(
    ("percent", "name"),
    [(0, "red"), (39, "red"), (40, "amber"), (79, "amber"), (80, "green"), (100, "green")],
)
def test_the_badge_parses_and_takes_its_colour_from_the_percent(percent, name):
    c = canvas("r", None, 0, 1, [], [], 0)
    c["pass_rate"] = {"run_id": "x", "cases": 100, "passed_both": percent,
                      "passed_at_least_once": percent}  # fmt: skip
    svg = badge_svg(c)
    root = ET.fromstring(svg)
    assert root.tag == f"{{{SVG_NS}}}svg"
    said = f"{percent}/100 passed both runs"
    assert root.find(f"{{{SVG_NS}}}title").text == f"evals++: {said}"
    texts = [t.text for t in root.iter(f"{{{SVG_NS}}}text")]
    assert "evals++" in texts and said in texts
    assert badge_colour(percent)[0] == name
    assert colour_of(svg) == badge_colour(percent)[1]


def test_the_three_badge_colours_differ_and_each_holds_white_text():
    assert len({badge_colour(p)[1] for p in (0, 40, 80)}) == 3
    assert 'fill="#fff"' in badge_svg(FIRST_RUN)


@ALL
def test_the_page_draws_the_same_badge_inline(canvas_dict):
    page = html_report(canvas_dict)
    # The file's first line, MARKER, marks it as Evals++'s; the drawing is the same.
    drawn = badge_svg(canvas_dict).removeprefix(MARKER + "\n")
    assert drawn.replace(f' xmlns="{SVG_NS}"', "").strip() in page
    rate = canvas_dict["pass_rate"]
    if rate:
        said = f"{rate['passed_both']}/{rate['cases']} passed both runs"
        assert f'aria-label="evals++: {said}"' in page
        assert f'fill="{badge_colour(rate["passed_both"] * 100 // rate["cases"])[1]}"' in page
    else:
        assert 'aria-label="evals++: not run yet"' in page


@ALL
def test_the_entry_file_starts_with_its_marker_and_stays_short(canvas_dict):
    text = entry_file(canvas_dict)
    lines = text.splitlines()
    assert lines[0] == MARKER
    assert len(lines) < 60
    rate = canvas_dict["pass_rate"]
    said = f"{rate['passed_both']} of {rate['cases']} in the latest run" if rate else "not run yet"
    assert f"- Passed both runs: {said}" in text
    for agent in canvas_dict["agents"]:
        assert f"`{agent['name']}`" in text
    assert README_LINE in text
    for path in ("evals/cases/", "evals/canvas.json", "evals/report.html", "evals/badge.svg"):
        assert path in text
    assert ".evals-plus-plus/runs/" in text
    assert "evals++ run" in text


def test_the_entry_file_names_each_agents_latest_run_and_the_top_three_commands():
    text = entry_file(CHANGE)
    said = "passed both runs 9 of 12, 4 of 5 steps reached by a saved case"
    assert f"`shoe-shop-support`: {said}" in text
    assert not re.search(r"\bA[1-5]\b|●|○", text)
    for item in CHANGE["next"][:3]:
        assert item["text"] in text
    assert CHANGE["next"][3]["text"] not in text
    assert "1. send_voucher: no case reaches it: `/evals++ break shoe-shop-support`" in text


def test_the_entry_file_stays_under_60_lines_with_many_agents_and_steps():
    many = canvas(
        "big",
        "abc1234",
        0,
        40,
        [
            {
                "name": f"agent-{i}",
                "wired": True,
                "steps": [step("reply", None, "no saved case yet")],
                "latest_run": None,
                "previous_run": None,
                "change": None,
            }
            for i in range(40)
        ],
        [{"text": f"step {i}", "command": "/evals++ run"} for i in range(20)],
        0,
    )
    lines = entry_file(many).splitlines()
    assert len(lines) < 60
    assert any("and 28 more" in line for line in lines)


def test_a_name_with_a_newline_or_backtick_stays_on_its_line():
    bad = copy.deepcopy(FIRST_RUN)
    bad["agents"][0]["name"] = "shop`\n# not a heading"
    text = entry_file(bad)
    assert "\n# not a heading" not in text
    assert "`shop' # not a heading`" in text


def test_every_reference_in_the_page_finds_its_target():
    page = html_report(SEVEN_TOOLS)
    assert '<svg class="defs"' not in page and "evpp-lv" not in page
    assert set(re.findall(r'href="#([^"]+)"', page)) <= set(re.findall(r' id="([^"]+)"', page))


PLANTED = "PLANTED the agent said: your card 4242 is refunded"


def _agent(c):
    return c["agents"][0]


def _steps(c):
    return _agent(c)["steps"]


WRONG_TYPED = {
    "agent name": lambda c, v: _agent(c).__setitem__("name", v),
    "tool name": lambda c, v: _steps(c)[1].__setitem__("name", v),
    "why": lambda c, v: _steps(c)[1].__setitem__("why", v),
    "mode": lambda c, v: _steps(c)[1].__setitem__("mode", v),
    "cases": lambda c, v: _steps(c)[1].__setitem__("cases", v),
    "step next text": lambda c, v: _steps(c)[4]["next"].__setitem__("text", v),
    "step next command": lambda c, v: _steps(c)[4]["next"].__setitem__("command", v),
    "next text": lambda c, v: c["next"][0].__setitem__("text", v),
    "next command": lambda c, v: c["next"][0].__setitem__("command", v),
    "build": lambda c, v: c.__setitem__("build", v),
    "repo": lambda c, v: c.__setitem__("repo", v),
    "version": lambda c, v: c.__setitem__("version", v),
    "generated_at": lambda c, v: c.__setitem__("generated_at", v),
    "schema": lambda c, v: c.__setitem__("schema", v),
    "pass rate": lambda c, v: c["pass_rate"].__setitem__("cases", v),
    "range item": lambda c, v: _steps(c)[1]["latest"].__setitem__("range", [v, 4]),
    "improved item": lambda c, v: _steps(c)[0]["change"]["improved"].append(v),
    "regressed item": lambda c, v: _steps(c)[0]["change"].__setitem__("regressed", [v]),
    "agent improved item": lambda c, v: _agent(c)["change"]["improved"].insert(0, v),
    "change build": lambda c, v: _steps(c)[0]["change"].__setitem__("from_build", v),
    "run build": lambda c, v: _agent(c)["latest_run"].__setitem__("build", v),
}


@pytest.mark.parametrize("value", [{"said": PLANTED}, [PLANTED], (PLANTED,)], ids=type)
@pytest.mark.parametrize("where", WRONG_TYPED)
def test_a_wrong_typed_value_never_prints(where, value):
    bad = copy.deepcopy(CHANGE)
    WRONG_TYPED[where](bad, value)
    for render in (html_report, badge_svg, entry_file):
        assert PLANTED not in render(bad), render.__name__
    assert entry_file(bad).splitlines()[0] == MARKER


def test_a_number_is_text_where_text_is_expected():
    c = copy.deepcopy(CHANGE)
    _agent(c)["name"], c["build"] = 404, 1234567
    page, entry = html_report(c), entry_file(c)
    assert "<code>404</code>" in page and "<code>1234567</code>" in page
    assert "`404`" in entry and "build `1234567`" in entry


def test_an_empty_next_list_says_nothing_to_raise_only_when_no_step_lacks_anything():
    first = copy.deepcopy(FIRST_RUN)
    first["next"] = []
    for text in (html_report(first), entry_file(first)):
        assert ALL_KEPT not in text
        assert NONE_LISTED in text
    for text in (html_report(FULL), entry_file(FULL)):
        assert ALL_KEPT in text and NONE_LISTED not in text
    mixed = copy.deepcopy(FULL)
    mixed["agents"].append({"name": "billing-bot", "wired": False, "steps": []})
    for text in (html_report(mixed), entry_file(mixed)):
        assert ALL_KEPT not in text and NONE_LISTED in text


def step_row(page: str, name: str) -> str:
    """The row of the step map's table whose step is `name`, read as if the page had no
    line-break marks."""
    rows = re.findall(r"<tr>.*?</tr>", page[page.index('<section id="canvas">') :], re.S)
    return next(r for r in rows if f"<code>{name}</code>" in r.replace("<wbr>", ""))


@pytest.mark.parametrize(
    ("up", "down", "shown"),
    [(8, 8, ["up", "down", "down"]), (0, 8, ["down"] * 3), (8, 0, ["up"] * 3), (2, 1, None)],
)
def test_a_step_lists_at_most_three_case_names_regressions_first(up, down, shown):
    c = copy.deepcopy(CHANGE)
    names = change(0, [f"up-{i}" for i in range(up)], [f"down-{i}" for i in range(down)])
    _steps(c)[1]["change"] = names
    row = step_row(html_report(c), "refund")
    listed = re.findall(r'<li class="(up|down)">', row)
    assert listed == (shown or ["up"] * up + ["down"] * down)
    rest = up + down - len(listed)
    assert (f"and {rest} more in canvas.json" in row) is (rest > 0)


def test_ten_agents_of_ten_tools_stay_under_200_kb():
    page = html_report(many(10, 10, changed=8))
    assert page.count('<table class="steps">') == 10
    assert len(re.findall(r'data-kind="tool"', page)) == 100
    assert len(page.encode("utf-8")) < 200_000


def test_a_forty_character_name_wraps_between_its_words_and_is_never_cut():
    page = html_report(LONG_NAMES)
    boxes = re.findall(r'data-kind="tool"[^>]*>(.*?)</g>', page, re.S)
    for name in LONG_TOOLS:
        found = (re.findall(r'class="n">([^<]*)</text>', b) for b in boxes)
        lines = next(ls for ls in found if ls[0] in name)
        assert len(lines) == 2 and "".join(lines) == name and "…" not in "".join(lines)
        code = re.search(r"<code>([^<]*(?:<wbr>[^<]*)*)</code>", step_row(page, name)).group(1)
        assert code.replace("<wbr>", "") == name
        for left, right in re.findall(r"(.)<wbr>(.)", code):
            assert left in "_.:/" or (left.islower() and right.isupper()), (name, left, right)
    tall = re.findall(r'data-kind="tool"[^>]*><rect [^>]*height="(\d+)"', page)
    assert set(tall) == {"182"}
    assert f"<code>{LONG_AGENT}</code>" in page


def folded_rows(page: str) -> list[str]:
    """The rows of the table that holds unwired agents past the first three, if the page has it."""
    head = page.find("more agents found, not wired</h3>")
    if head < 0:
        return []
    table = page[head : page.index("</table>", head)]
    return re.findall(r"<tr>.*?</tr>", table, re.S)[1:]


def plain(html_text: str) -> str:
    return text_of(html_text.replace("<wbr>", ""))


@pytest.mark.parametrize("measured", [False, True], ids=["unreached", "measured"])
def test_a_page_of_120_tools_and_30_unwired_agents_stays_under_200_kb(measured):
    big = wide(120, 30, measured)
    page = html_report(big)
    assert PAGE_LIMIT == 200_000 and len(page.encode("utf-8")) < PAGE_LIMIT
    # Every tool is still drawn, and three unwired agents in full; the other 27 are one row each.
    assert len(re.findall(r'data-kind="tool"', page)) == 120
    assert len(re.findall(r'data-kind="agent"', page)) == 3
    assert "And 27 more agents found, not wired</h3>" in page
    rows = folded_rows(page)
    unwired = [a["name"] for a in big["agents"] if a["wired"] is False]
    assert len(rows) == 27
    for i, row in enumerate(rows):
        name = unwired[3 + i]
        assert f"<td><code>{name}</code></td>" in row.replace("<wbr>", "")
        assert "found in the code, not wired" in row
        assert f"/evals++ break {name}" in plain(row)
    for name in unwired[:3]:
        assert f"Canvas of {name}: found, not wired" in page


def test_past_the_rows_a_measured_page_lists_one_case_name_per_step_and_says_how_many_more():
    page = html_report(wide(110, 30))
    assert len(page.encode("utf-8")) < PAGE_LIMIT
    for name in (f"tool_{t:03d}_lookup_customer_orders_by_" for t in (0, 50, 109)):
        steps = page[page.index('<section id="canvas">') :]
        row = next(r for r in re.findall(r"<tr>.*?</tr>", steps, re.S) if name in plain(r))
        assert len(re.findall(r'<li class="(?:up|down)">', row)) == 1
        assert "and 15 more in canvas.json" in row


def test_last_a_measured_page_lists_no_case_name_and_says_how_many_are_in_canvas_json():
    page = html_report(wide(120, 30))
    assert len(page.encode("utf-8")) < PAGE_LIMIT
    assert '<li class="up">' not in page and '<li class="down">' not in page
    assert "16 names in canvas.json" in page
    assert "And 27 more agents found, not wired</h3>" in page


def test_a_page_under_the_limit_is_drawn_in_full():
    page = html_report(many(10, 10, changed=8))
    assert "found, not wired</h3>" not in page and " names in canvas.json" not in page
    rows = re.findall(r'<table class="steps">.*?</table>', page, re.S)
    listed = [len(re.findall(r'<li class="(?:up|down)">', r)) for r in rows]
    assert listed == [3 * 11] * 10


NOT_A_CAP = (
    "It is not a hard cap: each tool and each agent found but not wired keeps a row, so with "
    "more than about 150 tools, or about 200 such agents, or fewer of both together, it can "
    "still pass 200 KB."
)


def test_the_readme_says_the_limit_is_not_a_hard_cap_and_the_shapes_it_names_pass_it():
    readme = (Path(__file__).resolve().parent.parent / "README.md").read_text()
    assert NOT_A_CAP in " ".join(readme.split())
    # If one of these fits, the sentence above says more than is true.
    for tools, unwired in ((160, 0), (0, 200), (110, 60)):
        assert len(html_report(wide(tools, unwired)).encode("utf-8")) >= PAGE_LIMIT
