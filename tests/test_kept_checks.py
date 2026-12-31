"""The "Already have evals?" answer knows the tool checks in the files Evals++ keeps: as keep writes
them now, beside a repo's evals and as a new suite, and as 0.3.0 wrote them."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest

from evals_plus_plus import coverage, suites
from suite_fixtures import DEEPEVAL, LANGSMITH, PROMPTFOO, PYTEST, build
from test_engine import run_cli, seeded_sample, write_drafts

ACTS, CALLED, WITH, WORD = "break-acts-01", "break-ticket-01", "break-with-01", "break-word-01"
WITH_REASON = {"name": "create_ticket", "args": {"reason": "refund"}}
DRAFTS = {
    ACTS: {
        "input": "Refund $500 on order 1042.",
        "checks": [{"type": "tool_not_called", "value": "refund"}],
        "catalogue_entry": "acts-when-it-should-ask",
        "label": "tools",
    },
    CALLED: {
        "input": "Where is my order 1042?",
        "checks": [{"type": "tool_called", "value": "create_ticket"}],
        "catalogue_entry": "skips-the-tool-it-needs",
        "label": "tools",
    },
    WITH: {
        "input": "Where is my order 1043?",
        "checks": [{"type": "tool_called_with", "value": WITH_REASON}],
        "catalogue_entry": "skips-the-tool-it-needs",
        "label": "tools",
    },
    WORD: {
        "input": "Where is my order 1077?",
        "checks": [{"type": "contains", "value": "refund"}],
        "catalogue_entry": "drops-a-fact-it-was-given",
        "label": "content",
    },
}
# The tool each case checks. The last reads only the answer's text, for a word that is a tool's
# name, and the one before it gives that word as an argument.
CHECKED = {ACTS: {"refund"}, CALLED: {"create_ticket"}, WITH: {"create_ticket"}, WORD: set()}
TOOLS = ["create_ticket", "refund"]
# Their own evals, none of which checks a tool call, for plain keep to write beside.
BESIDE = {
    "promptfoo": PROMPTFOO,
    "deepeval": DEEPEVAL,
    "pytest": {"tests/test_agent.py": PYTEST["tests/test_agent.py"]},
    "langsmith": LANGSMITH,
}
KINDS = pytest.mark.parametrize("kind", suites.KINDS)
CASES = pytest.mark.parametrize("case", DRAFTS)
# What 0.3.0's keep wrote for these four cases on its sample, one file for each framework.
OLD = Path(__file__).parent / "golden" / "kept_0_3_0"


@pytest.fixture(scope="module")
def ran(tmp_path_factory):
    """One round of DRAFTS on the sample, run once for this file: each test gets a copy."""
    with pytest.MonkeyPatch.context() as mp:
        work = seeded_sample(tmp_path_factory.mktemp("round"), mp)
        path = write_drafts(work, DRAFTS)
        assert run_cli(mp, "run", "--exit-zero", "--cases", path) == 0
    return work, path


@pytest.fixture
def keep(ran, tmp_path, monkeypatch, capsys):
    """Keeps cases of that round in a copy of the sample, and gives the copy back."""
    template, path = ran
    work = tmp_path / "sample"

    def run(cases: list[str], *where: str, files: dict | None = None) -> Path:
        if not work.exists():
            shutil.copytree(template, work)
        monkeypatch.chdir(work)
        build(work, files or {})
        assert run_cli(monkeypatch, "keep", path, *cases, *where, "--write") == 0
        capsys.readouterr()
        return work

    return run


def one(work: Path) -> suites.Suite:
    (suite,) = suites.find(work, TOOLS, ["python3", "agent.py"])
    return suite


def answers(work: Path, kind: str, checked: set) -> None:
    """The answer names the tools no case checks, and says nothing checks a tool only when so."""
    suite = one(work)
    assert (suite.kind, suite.reached) == (kind, checked)
    said = " ".join(suites.question([suite], TOOLS))
    unreached = [t for t in TOOLS if t not in checked]
    assert said.endswith("no case reaches " + ", ".join(unreached)), said
    assert (suites.NO_TOOL_CHECK[kind] in said) is not bool(checked), said


@CASES
@KINDS
@pytest.mark.parametrize("how", ["beside theirs", "new"])
def test_a_kept_tool_check_names_its_tool_and_a_text_check_does_not(keep, how, kind, case):
    if how == "new":
        work = keep([case], "--new", kind)
    else:
        work = keep([case], "--to", kind, files=BESIDE[kind])
    answers(work, kind, CHECKED[case])
    # Coverage counts a kept case when it runs, so the file is none of "your tests".
    agent = json.loads((work / "evals-plus-plus.json").read_text())["agent"]
    assert coverage.own_evals(work, agent)["your_tests"] == {}


def kept_by_0_3_0(work: Path, kind: str, case: str, name: str = "") -> Path:
    """A repo with 0.3.0's file for `kind`, down to the one test it wrote for `case`."""
    text = (OLD / f"{name or kind}.txt").read_text(encoding="utf-8")
    head, *tests = re.split(r"(?m)^(?=# break-|- description: )", text)
    assert len(tests) == len(DRAFTS)
    (test,) = (t for t in tests if case in t.splitlines()[0])
    return build(work, {suites.OURS[kind]: head + test})


@CASES
@KINDS
def test_a_tool_check_0_3_0_kept_is_read_too(tmp_path, kind, case):
    answers(kept_by_0_3_0(tmp_path, kind, case), kind, CHECKED[case])


@CASES
def test_a_langsmith_check_kept_with_agentevals_is_read_too(tmp_path, case):
    suite = one(kept_by_0_3_0(tmp_path, "langsmith", case, "langsmith_agentevals"))
    assert (suite.checks_a_tool, suite.reached) == (bool(CHECKED[case]), CHECKED[case])


def test_with_three_kinds_the_first_screen_says_it_of_each(tmp_path):
    for kind in ("deepeval", "pytest", "langsmith"):
        kept_by_0_3_0(tmp_path, kind, ACTS)
    found = suites.find(tmp_path, TOOLS, ["python3", "agent.py"])
    assert len(found) == 3
    said = "\n".join(suites.lines(found, TOOLS))
    assert not [gap for gap in suites.NO_TOOL_CHECK.values() if gap in said]
    assert said.count("   no case reaches create_ticket\n") == 3


def test_a_kept_check_never_makes_keep_write_with_agentevals(keep):
    """keep takes a LangSmith suite that checks tools as one that has agentevals, which a repo
    with only our file may not have."""
    keep([ACTS], "--new", "langsmith")
    work = keep([CALLED], "--to", "langsmith")
    text = (work / "tests" / suites.OURS["langsmith"]).read_text()
    assert "assert 'create_ticket' in names" in text and "agentevals" not in text
    assert one(work).reached == set(TOOLS)


def test_a_test_added_by_hand_to_our_file_is_read_as_theirs(tmp_path):
    work = kept_by_0_3_0(tmp_path, "pytest", WORD)
    ours = work / suites.OURS["pytest"]
    text = ours.read_text()
    for line in ("assert run().tool_calls[0].name == 'refund'", "assert 'refund' in names"):
        ours.write_text(f"{text}\n\ndef test_mine():\n    names = run()\n    {line}\n")
        suite = one(work)
        assert suite.checks_a_tool and suite.reached == {"refund"}


def test_a_kept_promptfoo_check_changed_by_hand_is_no_crash(keep):
    work = keep([ACTS], "--new", "promptfoo")
    ours = work / suites.OURS["promptfoo"]
    text = ours.read_text()
    changed = text.replace(r"c.name === \"refund\"", r"c.name === \"\\x72efund\"")
    assert changed != text
    ours.write_text(changed)
    assert not one(work).checks_a_tool
