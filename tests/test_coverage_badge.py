"""The coverage badge, `evals/coverage.svg`: its words, when it is out of date, what `--badge`
picks; the page's coverage section and the marks on its step map; and the coverage screen's next
step after a partial run."""

from __future__ import annotations

import copy
import json
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from canvas_fixtures import CHANGE, FULL, UNWIRED, ZERO, coverage_of, many, wide
from evals_plus_plus import coverage, gitreport
from evals_plus_plus.canvas import build_canvas
from evals_plus_plus.changed import since
from evals_plus_plus.coverage import saved_age
from evals_plus_plus.report import (
    COVERAGE_LINE,
    MARKER,
    PAGE_LIMIT,
    SVG_NS,
    badge_colour,
    badge_svg,
    coverage_badge,
    coverage_svg,
    entry_file,
    html_report,
)
from test_canvas import RUN_1, WHEN, F, P, make_folder, write_run
from test_changed import _own_git, commit, git, put  # noqa: F401
from test_coverage import THEIR_TEST
from test_engine import run_cli

GREY, RED = "#6e7781", badge_colour(0)[1]
READS = {"changes": False}


def step(name: str, state: str = "covered", **more) -> dict:
    """One step of the block; a covered or broken one was reached by one saved case."""
    on = state in ("covered", "broken")
    reply = name == "reply"
    return {
        "id": "reply" if reply else f"tool:{name}",
        "kind": "reply" if reply else "tool",
        "name": name,
        "state": state,
        "cases": int(on),
        "case_names": [f"case-on-{name}"] * on,
        "broken_by": [f"case-on-{name}"] * (state == "broken"),
        "run_id": RUN_1 if on else None,
        "build": "abc1234" if on else None,
        "sources": ["evals++"] * on,
        **more,
    }


def canvas_with(*steps: dict, **more) -> dict:
    """A canvas whose coverage block holds these steps."""
    covered = sum(1 for s in steps if s["sources"])
    tested = all(s["state"] != "not tested yet" for s in steps)
    c = copy.deepcopy(CHANGE)
    c["coverage"] = {
        "agent": "shop",
        "state": "measured" if tested else "not tested yet",
        "covered": covered,
        "steps": len(steps),
        "percent": covered * 100 // len(steps) if tested else None,
        "by_step": list(steps),
        "out_of_date": False,
        "out_of_date_why": "",
        "badge": "percent",
        **more,
    }
    return c


GOT, MISSED, BROKE = step("reply"), step("refund", "not covered"), step("refund", "broken")
OLD = {"out_of_date": True, "out_of_date_why": "2 agent files changed since the runs behind it"}
NEW = [step(n, "not tested yet") for n in ("reply", "refund")]


# ----- the badge ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("canvas", "percent", "count", "colour"),
    [
        (canvas_with(*NEW), "not tested yet", "not tested yet", GREY),
        (canvas_with(GOT), "100%", "1 of 1 step", badge_colour(100)[1]),
        (canvas_with(GOT, MISSED), "50%", "1 of 2 steps", badge_colour(50)[1]),
        (canvas_with(GOT, MISSED, MISSED), "33%", "1 of 3 steps", badge_colour(33)[1]),
        (canvas_with(GOT, BROKE), "100% · 1 broke", "2 of 2 steps · 1 broke", RED),
        (canvas_with(GOT, **OLD), "100% · out of date", "1 of 1 step · out of date", GREY),
        # Broken is said before out of date, and nothing is out of date before a run.
        (canvas_with(GOT, BROKE, **OLD), "100% · 1 broke", "2 of 2 steps · 1 broke", RED),
        (canvas_with(*NEW, **OLD), "not tested yet", "not tested yet", GREY),
    ],
)
def test_the_badges_words_colour_label_and_title(canvas, percent, count, colour):
    for form, said in (("percent", percent), ("count", count)):
        canvas["coverage"]["badge"] = form
        assert coverage_badge(canvas) == (said, colour)
        svg = coverage_svg(canvas)
        assert svg.splitlines()[0] == MARKER
        root = ET.fromstring(svg)
        assert root.get("aria-label") == f"eval coverage: {said}"
        assert root.find(f"{{{SVG_NS}}}title").text == f"eval coverage: {said}"
        assert {t.text for t in root.iter(f"{{{SVG_NS}}}text")} == {"eval coverage", said}
        assert root.findall(f"{{{SVG_NS}}}g/{{{SVG_NS}}}rect")[-1].get("fill") == colour


@pytest.mark.parametrize("said", [None, True, "no", 0, "gone"])
def test_only_a_plain_no_counts_as_up_to_date(said):
    c = canvas_with(GOT, out_of_date=said)
    if said == "gone":
        del c["coverage"]["out_of_date"]
    assert coverage_badge(c) == ("100% · out of date", GREY)
    assert "<b>Out of date:</b> it cannot be told." in html_report(c)


def test_the_two_badges_differ_in_the_id_that_clips_them():
    # On one page, two drawings with one id would both take the first one's width.
    page = html_report(CHANGE)
    ids = re.findall(r'<clipPath id="([^"]+)"', page)
    assert len(ids) == 2 == len(set(ids))
    for svg in (badge_svg(CHANGE), coverage_svg(CHANGE)):
        assert svg.removeprefix(MARKER + "\n").replace(f' xmlns="{SVG_NS}"', "").strip() in page


# ----- the page ------------------------------------------------------------------------------


def section(page: str) -> str:
    page = page[page.index('<section id="coverage">') :]
    return page[: page.index("</section>")]


def plain(markup: str) -> str:
    return re.sub(r"<[^>]+>", " ", markup.replace("<wbr>", ""))


def rows(page: str) -> list[list[str]]:
    found = re.findall(r"<tr>(<td>.*?)</tr>", section(page), re.S)
    return [[" ".join(plain(c).split()) for c in re.findall(r"<td>(.*?)</td>", r)] for r in found]


MIXED = canvas_with(
    step("reply"),
    step("lookup"),
    step("refund", "broken"),
    step("mail", sources=["your tests"], cases=0, case_names=[], run_id=None, build=None),
    step("cancel", "not covered"),
    **OLD,
)


def test_the_section_holds_the_figure_the_rule_and_every_step_the_uncovered_first():
    page = html_report(MIXED)
    said = " ".join(plain(section(page)).split())
    assert "Eval coverage" in said and coverage.RULE in said and coverage.OWN_RULE in said
    assert '<div class="big">80%</div>' in page
    assert "4 of 5 steps covered · 1 of them broken · 1 of them not run here" in said
    assert "Out of date: 2 agent files changed since the runs behind it." in said
    assert rows(page) == [
        ["cancel", "- not covered", "none reached it", "never"],
        ["refund", "✗ covered, broken", "1 case case-on-refund broke: case-on-refund",
         "build abc1234"],
        ["its reply", "✓ covered", "1 case case-on-reply", "build abc1234"],
        ["lookup", "✓ covered", "1 case case-on-lookup", "build abc1234"],
        ["mail", "○ covered not run here: your tests", "none reached it", "not run here"],
    ]  # fmt: skip


def test_the_step_map_marks_each_step_of_the_wired_agent_only():
    page = html_report(CHANGE)
    boxes = re.findall(r'<g class="step".*?</g>', page, re.S)
    marks = [re.findall(r'class="tag (\w+)">([^<]*)<', box) for box in boxes]
    states = {
        "covered": ("quiet", "✓ covered"),
        "broken": ("broke", "✗ covered, broken"),
        "not covered": ("gap", "- not covered"),
    }
    assert marks == [[states[s["state"]]] for s in CHANGE["coverage"]["by_step"]]
    assert {s["state"] for s in CHANGE["coverage"]["by_step"]} == set(states)
    for box, [(cls, _)] in zip(boxes, marks):  # noqa: B905
        assert (f'class="box dashed {cls}"' in box) is (cls == "gap")
        assert (f'class="box {cls}"' in box) is (cls == "broke")
    unwired = re.findall(r'<g class="step" data-kind="agent".*?</g>', html_report(UNWIRED), re.S)
    assert unwired and not any('class="tag' in box for box in unwired)
    # Two wired agents never happen in one config, so only the first one's steps are marked.
    two = html_report(many(2, 3))
    assert len(re.findall(r'class="tag \w+">[^<]*</text>', two)) == 4


def test_a_step_evals_plus_plus_never_ran_is_never_drawn_as_a_pass_or_a_break():
    c = copy.deepcopy(CHANGE)
    for s in c["coverage"]["by_step"][1:]:
        s.update(state="covered", sources=["your tests", "your results"], broken_by=[])
    page = html_report(c)
    [box] = [b for b in re.findall(r'<g class="step".*?</g>', page, re.S) if ">refund<" in b]
    assert "○ not run here" in box and "✓" not in box and "✗" not in box
    [row] = [r for r in rows(page) if r[0] == "refund"]
    assert row[1] == "○ covered not run here: your tests and your results"
    assert row[3] == "not run here"


def test_before_a_run_the_section_says_not_tested_yet_and_gives_no_percentage():
    page = html_report(ZERO)
    said = " ".join(plain(section(page)).split())
    assert '<div class="big">not tested yet</div>' in section(page)
    assert "no saved case has run" in said and "%" not in said and "Out of date" not in said
    assert {r[1] for r in rows(page)} == {"- not tested yet"}


def test_a_canvas_with_no_coverage_draws_no_section_and_no_mark():
    c = copy.deepcopy(CHANGE)
    del c["coverage"]
    page = html_report(c)
    assert 'id="coverage"' not in page and 'class="tag' not in page
    assert "Eval coverage" not in entry_file(c)


def test_markup_in_a_name_is_text_and_a_wrong_typed_value_never_prints():
    planted = "PLANTED the agent said: your card 4242 is refunded"
    bad = canvas_with(step("a<b>&", "broken", build="<i>x</i>"), out_of_date_why="<u>why</u>")
    bad["coverage"]["out_of_date"] = True
    page = html_report(bad)
    for raw in ("<b>&", "<i>x", "<u>why"):
        assert raw not in page
    assert "a&lt;b&gt;&amp;" in page and "&lt;u&gt;why" in page
    for value in ({"said": planted}, [planted]):
        for key in ("name", "kind", "cases", "build", "run_id", "state", "id"):
            c = canvas_with(step("reply"), {**step("refund"), key: value})
            for render in (html_report, coverage_svg, entry_file):
                assert planted not in render(c), (key, render.__name__)
        for key in ("case_names", "broken_by", "sources"):
            c = canvas_with(step("reply"), step("refund", **{key: [value]}))
            assert planted not in html_report(c), key
        for key in ("covered", "steps", "percent", "out_of_date_why", "badge", "agent"):
            c = canvas_with(step("reply"), out_of_date=True, **{key: value})
            for render in (html_report, coverage_svg, entry_file):
                assert planted not in render(c), (key, render.__name__)


def test_forty_steps_are_all_listed_and_a_page_over_the_limit_lists_ten_and_marks_them_all():
    page = html_report(wide(39, 0))
    assert len(rows(page)) == 40 and "more steps: the step map" not in page
    big = wide(120, 30)
    page = html_report(big)
    assert len(page.encode("utf-8")) < PAGE_LIMIT
    assert len(rows(page)) == 10
    assert "And 111 more steps: the step map marks each, and canvas.json lists them." in page
    assert len(re.findall(r'class="tag \w+">[^<]*</text>', page)) == 121
    # What is next for a step does not name it a second time in its own row.
    assert "add an owner to each case on this step" in page
    assert ": add an owner to each case on this step</td>" not in page


def test_the_entry_file_says_the_figure_and_shows_the_line_for_a_readme():
    text = entry_file(MIXED)
    said = "- Eval coverage: 4 of 5 steps (80%), 1 of them broken; out of date: 2 agent files "
    assert said + "changed since the runs behind it.\n" in text
    assert "- Eval coverage: not tested yet.\n" in entry_file(ZERO)
    assert "- Eval coverage: 100% " not in entry_file(FULL)
    assert COVERAGE_LINE == "![eval coverage](evals/coverage.svg)"
    assert f"README line: `{COVERAGE_LINE}`" in text


# ----- out of date, on a repo with real runs --------------------------------------------------

AGENT = """import json, sys
said = json.load(sys.stdin)["input"]
calls = [{"name": "refund", "args": {}}] if "refund" in said else []
print(json.dumps({"output": "ok", "tool_calls": calls}))
"""


def pipe(place: Path, linked: bool) -> None:
    """A pipe at `place`, or a link there to one."""
    if linked:
        os.mkfifo(place.parent / "a-pipe")
        place.symlink_to("a-pipe")
    else:
        os.mkfifo(place)


def case(said: str) -> dict:
    return {"input": said, "checks": [{"type": "contains", "value": "ok"}]}


@pytest.fixture
def repo(tmp_path, monkeypatch) -> Path:
    """A committed agent with one tool that only reads, and one case that calls no tool."""
    command = [sys.executable, "agent.py"]
    folder = make_folder(tmp_path, {"refund": READS}, {"a": case("hello")}, command=command)
    git(folder, "init", "--quiet")
    commit(folder, **{"agent.py": AGENT})
    monkeypatch.chdir(folder)
    return folder


def saved(monkeypatch, capsys, *args: str) -> str:
    """What the coverage badge says after `report --write`, or the flags given."""
    assert run_cli(monkeypatch, "report", *(args or ("--write",))) == 0
    capsys.readouterr()
    svg = Path("evals/coverage.svg").read_text()
    return ET.fromstring(svg).find(f"{{{SVG_NS}}}title").text.removeprefix("eval coverage: ")


def block_in_file(folder: Path) -> dict:
    return json.loads((folder / "evals" / "canvas.json").read_text())["coverage"]


def test_the_badge_follows_the_agents_files(repo, monkeypatch, capsys):
    assert saved(monkeypatch, capsys) == "not tested yet"
    assert run_cli(monkeypatch, "run") == 0
    assert saved(monkeypatch, capsys) == "50%"
    # The report's own files, committed or not, are no change to the agent.
    commit(repo)
    assert saved(monkeypatch, capsys) == "50%"
    (repo / "agent.py").write_text(AGENT + "# a new line\n")
    assert run_cli(monkeypatch, "report", "--write") == 0
    out = capsys.readouterr().out
    why = "1 agent file changed since the runs behind it"
    assert f"coverage.svg the coverage badge, 50% · out of date: {why}" in " ".join(out.split())
    block = json.loads((repo / "evals" / "canvas.json").read_text())["coverage"]
    assert (block["out_of_date"], block["out_of_date_why"]) == (True, why)
    # It runs with a change in no commit: the run says what its files were, and the commit of
    # those very files changes nothing.
    assert run_cli(monkeypatch, "run") == 0
    assert saved(monkeypatch, capsys) == "50%"
    commit(repo)
    assert saved(monkeypatch, capsys) == "50%"
    (repo / "agent.py").write_text(AGENT)
    assert saved(monkeypatch, capsys) == "50% · out of date"


def test_a_step_last_reached_before_the_agent_changed_makes_the_figure_out_of_date(
    repo, monkeypatch, capsys
):
    (repo / "evals" / "cases" / "b.json").write_text(json.dumps(case("a refund please")))
    commit(repo)
    assert run_cli(monkeypatch, "run") == 0
    assert saved(monkeypatch, capsys) == "100%"
    # The new agent calls no tool, so refund still counts by the run before it.
    commit(repo, **{"agent.py": AGENT.replace('"refund" in', '"nothing" in')})
    assert run_cli(monkeypatch, "run") == 0
    assert saved(monkeypatch, capsys) == "100% · out of date"


@pytest.mark.parametrize("breaks", [False, True])
def test_the_screens_say_out_of_date_and_why_in_the_badges_words(repo, monkeypatch, capsys, breaks):
    if breaks:
        saved_case = {**case("hello"), "checks": [{"type": "contains", "value": "never said"}]}
        (repo / "evals" / "cases" / "a.json").write_text(json.dumps(saved_case))
        commit(repo)

    def said(*args: str) -> str:
        assert run_cli(monkeypatch, *args) == 0
        return " ".join(capsys.readouterr().out.split())

    broke, why = " · 1 broke" * breaks, "1 agent file changed since the runs behind it"
    for args in (("coverage",), ("report",)):
        assert "ut of date" not in said(*args), "nothing has run"
    assert run_cli(monkeypatch, "run") == (1 if breaks else 0)
    assert saved(monkeypatch, capsys) == f"50%{broke}"
    for args in (("coverage",), ("report",)):
        assert "ut of date" not in said(*args)
    (repo / "agent.py").write_text(AGENT + "# a new line\n")
    # The badge has room for one of the two; the screens, as the page, say both.
    assert saved(monkeypatch, capsys) == f"50%{broke or ' · out of date'}"
    for args in (("coverage",), ("report",)):
        text = said(*args)
        assert f"Out of date: {why}." in text
        assert ("broken" in text.lower()) is breaks
    assert json.loads(said("coverage", "--json"))["coverage"]["out_of_date_why"] == why


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="no pipes here")
@pytest.mark.parametrize("linked", [False, True])
@pytest.mark.parametrize("name", ["canvas.json", "coverage.svg"])
def test_a_pipe_in_evals_is_never_waited_on(repo, monkeypatch, capsys, name, linked):
    assert run_cli(monkeypatch, "run") == 0
    assert saved(monkeypatch, capsys, "--write", "--badge", "count") == "1 of 2 steps"
    place = repo / "evals" / name
    place.unlink()
    pipe(place, linked)
    # Each in a process of its own: a wait here would be a timeout, not a hung test run.
    code = "import sys; from evals_plus_plus.cli import main; sys.exit(main())"
    env = dict(os.environ, PYTHONPATH=str(Path(coverage.__file__).parents[1]))
    asked = ["coverage", "coverage --json", "report", "report --json", "changed --base HEAD"]
    for args in [*asked, "report --write", "report --commit"]:
        done = subprocess.run(
            [sys.executable, "-c", code, *args.split()],
            cwd=repo,
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert done.returncode == (0 if args in asked else 2), (args, done.stderr)
        if args not in asked:
            assert f"evals/{name} was not written by Evals++" in " ".join(done.stderr.split())
    assert place.is_fifo() and place.is_symlink() is linked


def test_a_link_at_the_canvas_is_not_read_for_the_badges_choice(repo):
    (repo / "elsewhere.json").write_text(
        json.dumps({"tool": "evals-plus-plus", "coverage": {"badge": "count"}})
    )
    place = repo / "evals" / "canvas.json"
    place.write_bytes((repo / "elsewhere.json").read_bytes())
    assert coverage.badge_choice(repo) == "count"
    place.unlink()
    place.symlink_to("../elsewhere.json")
    assert coverage.badge_choice(repo) == "percent"


def test_an_edited_case_counts_for_its_old_steps_until_every_case_runs_again(
    repo, monkeypatch, capsys
):
    cfg = json.loads((repo / "evals-plus-plus.json").read_text())
    cfg["agent"]["tools"]["look"] = READS
    (repo / "evals-plus-plus.json").write_text(json.dumps(cfg))
    calls = '[{"name": t, "args": {}} for t in ("refund", "look") if t in said]'
    agent = re.sub("calls = .*", lambda _: f"calls = {calls}", AGENT)
    place = repo / "evals" / "cases" / "b.json"
    place.write_text(json.dumps(case("look for a refund")))
    commit(repo, **{"agent.py": agent})

    def figures() -> list:
        """The figure on each surface, and whether each says that `look` is covered."""
        words = saved(monkeypatch, capsys)
        page = (repo / "evals" / "report.html").read_text()
        entry = (repo / "evals" / "AGENTS.md").read_text()
        told = [words]
        for args in ("coverage", "report"):
            assert run_cli(monkeypatch, *args.split()) == 0
            out = capsys.readouterr().out
            told.append(re.search(r"of 3 steps (?:covered )?\((\d+%)\)", out)[1])
        told.append(re.search(r"Eval coverage: .*\((\d+%)\)", entry)[1])
        blocks = [block_in_file(repo)]
        for args in ("coverage --json", "report --json"):
            assert run_cli(monkeypatch, *args.split()) == 0
            blocks.append(json.loads(capsys.readouterr().out)["coverage"])
        told += [f"{b['percent']}%" for b in blocks]
        for b in blocks:
            assert next(s for s in b["by_step"] if s["name"] == "look")["case_names"] == (
                ["b"] if words == "100%" else []
            )
        steps = json.loads((repo / "evals" / "canvas.json").read_text())["agents"][0]["steps"]
        assert [s["cases"] for s in steps if s["name"] == "look"] == [int(words == "100%")]
        assert ("not covered" in page.split("The step map")[1]) is (words != "100%")
        assert ("not covered</" in page.split("The step map")[0]) is (words != "100%")
        return told

    assert run_cli(monkeypatch, "run") == 0
    assert set(figures()) == {"100%"}
    place.write_text(json.dumps(case("just a refund")))
    commit(repo)
    assert set(figures()) == {"100%"}
    # A partial run is no picture of the agent, so it does not end what was counted.
    assert run_cli(monkeypatch, "run", "--changed") == 0
    assert "1 case" in capsys.readouterr().out
    assert set(figures()) == {"100%"}
    assert run_cli(monkeypatch, "run") == 0
    assert set(figures()) == {"66%"}


def test_what_cannot_be_told_is_out_of_date_and_no_path_reaches_the_shared_files(
    tmp_path, monkeypatch, capsys
):
    # A result file as 0.3.0 wrote it: it does not say what the agent's files were.
    place = tmp_path / "private-notes" / "agent.txt"
    ran = [(RUN_1, "1", {"a": (P, P, [])})]
    folder = make_folder(tmp_path, {}, {"a": {}}, ran, command=["cat", str(place)])
    monkeypatch.chdir(folder)
    assert saved(monkeypatch, capsys) == "100% · out of date"
    git(folder, "init", "--quiet")
    sha = commit(folder)
    assert saved(monkeypatch, capsys) == "100% · out of date"
    # A run on a clean commit of an agent outside the repo: git's own reason names the place.
    path = folder / ".evals-plus-plus" / "runs" / f"{RUN_1}.json"
    files = {"commit": sha, "clean": True, "uncommitted": [], "why": ""}
    path.write_text(json.dumps({**json.loads(path.read_text()), "agent_files": files}))
    assert "private-notes" in since(sha, folder).why
    assert saved(monkeypatch, capsys) == "100% · out of date"
    for path in (folder / "evals").glob("*.*"):
        assert "private-notes" not in path.read_text(), path.name


def test_a_figure_only_their_own_tests_give_rests_on_the_files_of_now(tmp_path):
    folder = make_folder(tmp_path, {"refund": READS}, {})
    put(folder, "tests/test_agent.py", THEIR_TEST)
    own = {"your_tests": {"refund": ["pytest"]}, "your_results": [], "found_not_read": []}
    block = build_canvas(folder, WHEN, None, own)["coverage"]
    why = "git cannot show what the agent's files are"
    assert (block["percent"], block["out_of_date"], block["out_of_date_why"]) == (50, True, why)
    git(folder, "init", "--quiet")
    commit(folder)
    block = build_canvas(folder, WHEN, None, own)["coverage"]
    assert (block["percent"], block["out_of_date"], block["out_of_date_why"]) == (50, False, "")
    assert saved_age(folder, block) == (False, "")
    commit(folder, **{"agent.py": "edit\n"})
    assert saved_age(folder, block)[0] is True


# ----- --badge, --write and --commit -----------------------------------------------------------


def test_the_badges_choice_is_kept_for_later_writes(repo, monkeypatch, capsys):
    assert run_cli(monkeypatch, "run") == 0
    assert saved(monkeypatch, capsys, "--write", "--badge", "count") == "1 of 2 steps"
    assert saved(monkeypatch, capsys) == "1 of 2 steps"
    assert run_cli(monkeypatch, "report", "--json") == 0
    assert json.loads(capsys.readouterr().out)["coverage"]["badge"] == "count"
    assert saved(monkeypatch, capsys, "--write", "--badge", "percent") == "50%"
    assert saved(monkeypatch, capsys) == "50%"


@pytest.mark.parametrize(
    "text",
    ["{", "[]", '{"tool": "another", "coverage": {"badge": "count"}}', '{"coverage": 1}',
     '{"tool": "evals-plus-plus", "coverage": {"badge": ["count"]}}', "[" * 100_000],
)  # fmt: skip
def test_a_data_file_that_holds_no_choice_of_ours_gives_the_percentage(tmp_path, text):
    (tmp_path / "evals").mkdir()
    (tmp_path / "evals" / "canvas.json").write_text(text)
    assert coverage.badge_choice(tmp_path) == "percent"


@pytest.mark.parametrize(
    ("args", "said"),
    [
        (["--badge", "count"], "--badge goes with --write or --commit"),
        (["--badge", "count", "--json"], "--badge goes with --write or --commit"),
        (["--write", "--badge"], "--badge needs percent or count after it."),
        (["--write", "--badge", "level"], "--badge needs percent or count after it."),
    ],
)
def test_badge_alone_or_with_another_word_is_exit_2_and_writes_nothing(
    repo, monkeypatch, capsys, args, said
):
    assert run_cli(monkeypatch, "report", *args) == 2
    out = capsys.readouterr()
    assert out.out == "" and said in out.err
    assert not (repo / "evals" / "coverage.svg").exists()


def test_commit_carries_the_badge_and_no_readme_is_touched(repo, monkeypatch, capsys):
    readme = b"# Shop\n\nOur own words.\n"
    (repo / "README.md").write_bytes(readme)
    commit(repo)
    assert run_cli(monkeypatch, "run") == 0
    assert run_cli(monkeypatch, "report", "--commit", "--badge", "count") == 0
    held = git(repo, "show", f"{gitreport.BRANCH}:evals/coverage.svg")
    assert held + "\n" == (repo / "evals" / "coverage.svg").read_text()
    assert "eval coverage: 1 of 2 steps</title>" in held
    assert (repo / "README.md").read_bytes() == readme
    assert git(repo, "diff", "--name-only", "HEAD", gitreport.BRANCH, "--", "README.md") == ""


# ----- the next step after a partial run ------------------------------------------------------


def test_a_step_only_a_partial_run_reached_asks_for_a_run_of_every_case(repo, monkeypatch, capsys):
    def next_line() -> str:
        assert run_cli(monkeypatch, "coverage") == 0
        out = capsys.readouterr().out
        return out[out.index("\nNext\n") :].splitlines()[2]

    assert run_cli(monkeypatch, "run") == 0
    capsys.readouterr()
    draft = "  refund: no case reached it  →  /evals++ break agent"
    assert next_line() == draft
    # A case for it is saved, and `run --changed` runs only that one.
    (repo / "evals" / "cases" / "b.json").write_text(json.dumps(case("a refund please")))
    assert run_cli(monkeypatch, "run", "--changed") == 0
    capsys.readouterr()
    every = "  refund: only a partial run reached it, run every case  →  /evals++ run"
    assert next_line() == every
    assert run_cli(monkeypatch, "coverage", "--json") == 0
    data = json.loads(capsys.readouterr().out)
    assert data["next"]["command"] == "/evals++ run"
    assert [s["state"] for s in data["coverage"]["by_step"]] == ["covered", "not covered"]
    # The run it asks for closes the gap.
    assert run_cli(monkeypatch, "run") == 0
    capsys.readouterr()
    assert next_line() == "  nothing: every step is covered and none is broken"


def test_a_partial_run_older_than_the_last_full_one_changes_no_next_step(tmp_path):
    ran = [(RUN_1, "1", {"b": (P, F, ["refund"])})]
    folder = make_folder(tmp_path, {"refund": READS}, {"a": {}, "b": {}}, ran)
    path = folder / ".evals-plus-plus" / "runs" / f"{RUN_1}.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "partial": True}))
    assert coverage.in_partial_runs(folder) == {"refund"}
    write_run(folder, "20270101T000000Z-aaaaaa", "2", {"a": (P, P, []), "b": (P, P, [])})
    assert coverage.in_partial_runs(folder) == set()


def test_the_fixtures_block_has_the_engines_keys(tmp_path):
    # The page's tests draw coverage_of's block, so it must not drift from the real one.
    real = build_canvas(make_folder(tmp_path, {"refund": READS}, {"a": {}}), WHEN, None)["coverage"]
    made = coverage_of(CHANGE["agents"])
    assert list(made) == list(real)
    assert [list(s) for s in made["by_step"][:1]] == [list(s) for s in real["by_step"][:1]]
