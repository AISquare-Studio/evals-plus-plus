"""The report's three renderers: the HTML page, the coverage badge and the entry file."""

import copy
import re
import xml.etree.ElementTree as ET

import pytest

from canvas_fixtures import (
    CHANGE,
    FIRST_RUN,
    FIXTURES,
    FULL,
    IMPROVED,
    REGRESSED,
    SEVEN_TOOLS,
    UNWIRED,
    ZERO,
    canvas,
    step,
)
from evals_plus_plus.report import (
    FOOT,
    MARKER,
    PROVISIONAL,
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
    "canvas": "The canvas",
    "change": "This run against the last",
    "next": "Next steps",
    "levels": "How levels work",
    "foot": None,
}


def svgs(page: str) -> list[str]:
    return re.findall(r"<svg\b.*?</svg>", page, re.S)


def step_boxes(page: str) -> list[tuple[str, str]]:
    """Each canvas box as (its level, its markup)."""
    return re.findall(r'<g class="step" data-level="([^"]*)"[^>]*>(.*?)</g>', page, re.S)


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
    assert PROVISIONAL in page


@ALL
def test_every_svg_opens_with_a_title(canvas_dict):
    page = html_report(canvas_dict)
    found = svgs(page)
    assert len(found) >= 2 + len(canvas_dict["agents"])
    for svg in found:
        assert re.match(r"<svg\b[^>]*><title\b[^>]*>[^<]+</title>", svg), svg[:200]


@ALL
def test_a1_boxes_are_dashed_and_no_other_box_is(canvas_dict):
    boxes = step_boxes(html_report(canvas_dict))
    want = sum(len(a["steps"]) or 1 for a in canvas_dict["agents"])
    assert len(boxes) == want
    for level, box in boxes:
        assert ("stroke-dasharray" in box) is (level == "A1"), level


@ALL
def test_each_box_shows_name_mode_level_and_segments(canvas_dict):
    page = html_report(canvas_dict)
    for agent in canvas_dict["agents"]:
        for s in agent["steps"]:
            if s["kind"] == "tool":
                assert f">{s['name']}</text>" in page
                assert s["mode"] in page
        assert agent["name"] in page
    for level, box in step_boxes(page):
        n = int(level[1])
        assert box.count('class="on"') == n and box.count('class="off"') == 5 - n


def test_first_run_says_so_and_names_no_builds_pair():
    page = html_report(FIRST_RUN)
    reached = [box for level, box in step_boxes(page) if level != "A1"]
    assert len(reached) == 2
    assert all('<tspan class="t-mute">first run</tspan>' in box for box in reached)
    assert page.count('<span class="muted">first run</span>') == 4
    assert "First run: there is no earlier run to compare with yet." in page
    assert "→" not in page
    assert "▲" not in page and "▼" not in page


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


def test_an_unwired_agent_is_one_dashed_box_beside_an_a1_tool():
    page = html_report(UNWIRED)
    boxes = step_boxes(page)
    kinds = re.findall(r'<g class="step" data-level="A1" data-kind="(\w+)"', page)
    assert sorted(kinds) == ["agent", "tool"]
    assert len(boxes) == 4
    assert "found, not wired" in page
    assert "0 of 1 step" in page
    assert "/evals++ break billing-bot" in page


def test_seven_tools_wrap_to_rows_of_three():
    page = html_report(SEVEN_TOOLS)
    tops = re.findall(r'data-kind="tool">.*?<rect x="[^"]+" y="([^"]+)"', page, re.S)
    assert len(tops) == 7
    assert [tops.count(y) for y in sorted(set(tops), key=float)] == [3, 3, 1]
    assert len(step_boxes(page)) == 8


@pytest.mark.parametrize(("fixture", "percent"), [(ZERO, 0), (FULL, 100)])
def test_zero_and_full_coverage(fixture, percent):
    page = html_report(fixture)
    assert f'<div class="big">{percent}%</div>' in page
    assert f"{percent}% coverage" in badge_svg(fixture)


def test_full_coverage_has_nothing_left_to_raise():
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
    c["coverage"]["percent"] = percent
    svg = badge_svg(c)
    root = ET.fromstring(svg)
    assert root.tag == f"{{{SVG_NS}}}svg"
    assert root.find(f"{{{SVG_NS}}}title").text == f"evals++: {percent}% coverage"
    texts = [t.text for t in root.iter(f"{{{SVG_NS}}}text")]
    assert "evals++" in texts and f"{percent}% coverage" in texts
    assert badge_colour(percent)[0] == name
    assert colour_of(svg) == badge_colour(percent)[1]


def test_the_three_badge_colours_differ_and_each_holds_white_text():
    assert len({badge_colour(p)[1] for p in (0, 40, 80)}) == 3
    assert 'fill="#fff"' in badge_svg(FIRST_RUN)


@ALL
def test_the_page_draws_the_same_badge_inline(canvas_dict):
    page = html_report(canvas_dict)
    p = canvas_dict["coverage"]["percent"]
    assert f'aria-label="evals++: {p}% coverage"' in page
    assert f'fill="{badge_colour(p)[1]}"' in page


@ALL
def test_the_entry_file_starts_with_its_marker_and_stays_short(canvas_dict):
    text = entry_file(canvas_dict)
    lines = text.splitlines()
    assert lines[0] == MARKER
    assert len(lines) < 60
    assert f"Coverage: {canvas_dict['coverage']['percent']}%" in text
    for agent in canvas_dict["agents"]:
        assert f"`{agent['name']}`" in text
    assert README_LINE in text
    for path in ("evals/cases/", "evals/canvas.json", "evals/report.html", "evals/badge.svg"):
        assert path in text
    assert ".evals-plus-plus/runs/" in text
    assert "evals++ run" in text


def test_the_entry_file_names_each_agents_level_and_the_top_three_commands():
    text = entry_file(CHANGE)
    assert "`shoe-shop-support`: ●○○○○ A1 Untested" in text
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
                "level": "A1",
                "steps": [step("reply", "A1", "no saved case yet")],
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
