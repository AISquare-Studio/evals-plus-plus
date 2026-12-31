"""`evals++ keep --new <framework>`: a repo with none of a framework's tests gets the smallest
setup that runs its kept failures, as a diff first. Nothing is installed and no file that exists
is changed."""

from __future__ import annotations

import ast
import json
import os
import shutil
import stat
import subprocess
import sys
import traceback
from pathlib import Path

import pytest

from evals_plus_plus import engine, jscheck, starter, suites, theirs
from suite_fixtures import REPOS
from test_engine import run_cli
from test_theirs import (
    BROKE,
    DRAFTS,
    FACT,
    known_failure_tests,
    loads_as_yaml,
    pytest_on,
    ran,
    rounded,
    saved_cases,
    tree,
)

__all__ = ["ran", "rounded"]  # test_theirs's fixtures: one round on the sample, a copy a test

NEW = {
    "pytest": ["tests/test_evals_plus_plus.py"],
    "deepeval": ["tests/test_evals_plus_plus_deepeval.py"],
    "langsmith": ["tests/test_evals_plus_plus_langsmith.py"],
    "promptfoo": [
        "promptfooconfig.yaml",
        "evals-plus-plus.provider.mjs",
        "evals-plus-plus.tests.yaml",
    ],
}
INSTALL = {
    "pytest": "Evals++ installs nothing. To get pytest: pip install pytest",
    "deepeval": "Evals++ installs nothing. To get DeepEval: pip install deepeval",
    "langsmith": 'Evals++ installs nothing. To get LangSmith: pip install "langsmith[pytest]"',
    "promptfoo": "Evals++ installs nothing. To get promptfoo: npm install -g promptfoo",
}
RUN = {
    "pytest": "pytest tests/test_evals_plus_plus.py",
    "deepeval": "deepeval test run tests/test_evals_plus_plus_deepeval.py -r 2",
    "langsmith": "LANGSMITH_TEST_TRACKING=false pytest tests/test_evals_plus_plus_langsmith.py",
    "promptfoo": "npx promptfoo eval",
}
# What a repo with no evals may hold that a setup could be tempted to edit.
PROJECT = {
    "requirements.txt": "requests\n",
    "pyproject.toml": '[project]\nname = "shop"\ndependencies = []\n',
    "package.json": '{"name": "shop", "type": "commonjs"}\n',
    ".github/workflows/ci.yml": "on: push\njobs: {}\n",
    ".gitignore": "*.log\n",
}
KINDS = pytest.mark.parametrize("kind", suites.KINDS)
NODE = shutil.which("node")


@KINDS
def test_the_diff_shows_the_whole_setup_and_the_install_command_and_writes_nothing(
    rounded, monkeypatch, capsys, kind
):
    work, path = rounded(PROJECT)
    before = tree(work)
    capsys.readouterr()

    assert run_cli(monkeypatch, "keep", path, *BROKE, "--new", kind) == 0

    out = capsys.readouterr().out.splitlines()
    name = suites.NAMES[kind]
    assert out[0] == (
        f"Evals++ · keep · 4 for a new {name} suite and evals/cases/ · nothing written yet"
    )
    cases = [f"evals/cases/{k}.json" for k in BROKE]
    assert [line[6:] for line in out if line.startswith("+++ b/")] == NEW[kind] + cases
    # Every file is new: no line of the diff takes one away.
    assert not [line for line in out if line.startswith("-") and line != "--- /dev/null"]
    assert out[-2] == INSTALL[kind]
    places = ", ".join(NEW[kind]) + " and evals/cases/"
    assert out[-1] == f"Written only with --write, to {places} alone. Evals++ sent nothing."
    assert tree(work) == before


@KINDS
def test_on_write_it_writes_what_the_diff_showed_and_changes_no_file_that_was_there(
    rounded, monkeypatch, capsys, kind
):
    work, path = rounded(PROJECT)
    before = tree(work)
    assert run_cli(monkeypatch, "keep", path, *BROKE, "--new", kind) == 0
    shown = capsys.readouterr().out

    assert run_cli(monkeypatch, "keep", path, *BROKE, "--new", kind, "--write") == 0

    out = capsys.readouterr().out.splitlines()
    assert out[-3:] == [
        INSTALL[kind],
        f"Run them in your suite: {RUN[kind]}",
        "Evals++ sent nothing.",
    ]
    # Only a line that ends in a path of the repo may run past a terminal's 80 columns.
    assert all(len(line) <= 80 for line in out[1:] if not line.startswith("Run them")), out
    after = tree(work)
    new = {name: after.pop(name).decode() for name in NEW[kind]}
    cases = [after.pop(f"evals/cases/{k}.json").decode() for k in BROKE]
    assert after == before, "a file that was there changed, or one more was written"
    added = [line[1:] for line in shown.splitlines() if line.startswith("+") and line[:3] != "+++"]
    assert added == [line for text in [*new.values(), *cases] for line in text.splitlines()]
    assert saved_cases(work) == {k: DRAFTS[k] for k in BROKE}
    # No key is named, so none is asked for.
    assert not [name for name, text in new.items() if "API_KEY" in text or "apiKey" in text]
    # An ordinary file, as an editor makes one: not private to this user.
    mask = os.umask(0)
    os.umask(mask)
    for name in NEW[kind]:
        assert stat.S_IMODE((work / name).stat().st_mode) == 0o666 & ~mask, name


def test_the_new_pytest_suite_runs_on_the_sample_and_a_later_keep_goes_in_it(
    rounded, monkeypatch, capsys
):
    # The repo's pytest looks for other file names: ours runs, and is found, all the same.
    work, path = rounded({"pytest.ini": "[pytest]\npython_files = check_*.py\n"})
    assert run_cli(monkeypatch, "keep", path, *BROKE[:3], "--new", "pytest", "--write") == 0

    first = pytest_on(work, "tests/test_evals_plus_plus.py")

    assert first.returncode == 0, first.stdout + first.stderr
    assert "3 xfailed" in first.stdout and "XPASS" not in first.stdout
    assert not (work / "refunds.txt").exists(), "the refund mock did not hold"

    assert run_cli(monkeypatch, "keep", path, *BROKE, "--write") == 0
    capsys.readouterr()
    again = pytest_on(work, "tests/test_evals_plus_plus.py")
    assert again.returncode == 0 and "4 xfailed" in again.stdout, again.stdout + again.stderr


def test_failures_saved_before_start_a_suite_from_evals_cases(rounded, monkeypatch, capsys):
    work, _ = rounded({})
    args = ("keep", "evals/cases", "card-not-echoed", "--new", "pytest", "--write")
    assert run_cli(monkeypatch, *args) == 2
    assert "Run the round first: evals++ run --cases evals/cases." in " ".join(
        capsys.readouterr().err.split()
    )
    before = tree(work)
    assert run_cli(monkeypatch, "run", "--exit-zero") == 0

    assert run_cli(monkeypatch, "keep", "evals/cases", "return-window", "--new", "pytest") == 2
    assert "return-window is not a confirmed failure: it was PASS." in capsys.readouterr().err
    assert run_cli(monkeypatch, *args) == 0

    after = tree(work)
    text = after.pop("tests/test_evals_plus_plus.py").decode()
    assert after == before, "a saved case was written again"
    assert [t.name for t in known_failure_tests(text)] == ["test_card_not_echoed"]


def test_a_config_that_lists_our_file_already_is_not_told_to_add_it(rounded, monkeypatch, capsys):
    work, path = rounded(REPOS["promptfoo"])
    config = work / "promptfooconfig.yaml"
    config.write_text(config.read_text() + "  - file://evals-plus-plus.tests.yaml\n")
    capsys.readouterr()
    assert run_cli(monkeypatch, "keep", path, *BROKE, "--write") == 0
    out = capsys.readouterr().out
    assert "To run them, add" not in out and "each shows red while it fails" in out
    text = (work / "evals-plus-plus.tests.yaml").read_text()
    # Their provider, not ours, so a tool call is checked by promptfoo's own trajectory check.
    assert "trajectory:tool-used" in text and "tool_calls" not in text
    (suite,) = suites.find(work, [], [])
    assert (suite.cases, suite.listed, suite.calls_agent) == (1 + len(BROKE), True, False)


@pytest.mark.parametrize(
    ("repo", "kind", "where"),
    [
        ("pytest", "pytest", "tests/test_agent.py"),
        ("deepeval", "deepeval", "test_example.py"),
        ("langsmith", "langsmith", "tests/test_my_app.py"),
        ("promptfoo", "promptfoo", "promptfooconfig.yaml"),
        ("promptfoo-js", "promptfoo", "promptfooconfig.js"),
        ("promptfoo-cts", "promptfoo", "promptfooconfig.cts"),
        ("promptfoo-mts", "promptfoo", "promptfooconfig.mts"),
    ],
)
def test_a_repo_that_has_the_framework_is_pointed_to_plain_keep(
    rounded, monkeypatch, capsys, repo, kind, where
):
    code = REPOS["promptfoo-js"]["promptfooconfig.js"]
    work, path = rounded(REPOS.get(repo) or {where: code})
    before = tree(work)
    capsys.readouterr()

    assert run_cli(monkeypatch, "keep", path, "break-acts-01", "--new", kind, "--write") == 2

    err = " ".join(capsys.readouterr().err.split())
    name = suites.NAMES[kind]
    assert f"This repo already has {name} tests ({where}). Nothing was written." in err
    assert f"Use plain keep, which writes beside them: --to {kind} in place of --new" in err
    assert tree(work) == before
    # And plain keep, as it says, does.
    assert run_cli(monkeypatch, "keep", path, "break-acts-01", "--to", kind, "--write") == 0


def test_tests_keep_cannot_write_beside_are_not_sent_to_a_keep_that_would_refuse(
    rounded, monkeypatch, capsys
):
    code = "import * as ls from 'langsmith/vitest';\nls.test('a', {}, async () => {});\n"
    work, path = rounded({"src/a.eval.ts": code})
    before = tree(work)
    capsys.readouterr()

    assert run_cli(monkeypatch, "keep", path, "break-acts-01", "--new", "langsmith") == 2

    err = " ".join(capsys.readouterr().err.split())
    assert "already has LangSmith tests (src/a.eval.ts), in a form keep cannot write beside" in err
    assert "Keep these as cases in evals/cases/" in err and "--to" not in err
    assert tree(work) == before


def test_unit_tests_and_another_frameworks_evals_do_not_stop_a_new_suite(
    rounded, monkeypatch, capsys
):
    work, path = rounded({**REPOS["none"], **REPOS["promptfoo"]})
    before = tree(work)
    assert run_cli(monkeypatch, "keep", path, "break-acts-01", "--new", "pytest", "--write") == 0
    after = tree(work)
    new = {name for name in after if name not in before}
    assert new == {"tests/test_evals_plus_plus.py", "evals/cases/break-acts-01.json"}
    assert {name: after[name] for name in before} == before


@pytest.mark.parametrize(
    "args",
    [
        ["--new", "jest"],
        ["--new"],
        ["--new", "--write"],
        ["--new", "pytest,deepeval"],
        ["--new", "pytest", "deepeval"],
        ["--new", "pytest", "--new", "deepeval"],
        ["--new", "pytest", "--to", "pytest"],
    ],
)
def test_more_than_one_name_or_an_unknown_one_is_one_line(rounded, monkeypatch, capsys, args):
    work, path = rounded({})
    before = tree(work)
    capsys.readouterr()

    assert run_cli(monkeypatch, "keep", path, "break-acts-01", *args) == 2

    said = capsys.readouterr()
    assert said.out == "" and len(said.err.splitlines()) == 1
    if "--to" in args:
        assert "--new and --to do not go together." in said.err
    else:
        assert "--new takes one of: promptfoo, deepeval, pytest, langsmith." in said.err
    assert tree(work) == before


@pytest.mark.parametrize(
    ("kind", "name"),
    [
        ("pytest", "tests/test_evals_plus_plus.py"),
        ("promptfoo", "evals-plus-plus.provider.mjs"),
        ("promptfoo", "evals-plus-plus.tests.yaml"),
        ("promptfoo", "promptfooconfig.yaml"),
        *[("promptfoo", name) for name in suites.PROMPTFOO_DEFAULTS[1:]],
    ],
)
@pytest.mark.parametrize("held", ["file", "link", "broken link"])
def test_a_file_or_link_in_the_setups_place_is_never_changed(
    rounded, tmp_path, monkeypatch, capsys, kind, name, held
):
    work, path = rounded({})
    target = tmp_path / "elsewhere"
    place = work / name
    place.parent.mkdir(exist_ok=True)
    if held == "file":
        place.write_text("mine\n")
    else:
        if held == "link":
            target.write_text("mine\n")
        place.symlink_to(target)
    before = tree(work)
    capsys.readouterr()

    assert run_cli(monkeypatch, "keep", path, "break-acts-01", "--new", kind, "--write") == 2

    err = " ".join(capsys.readouterr().err.split())
    assert "Nothing was written." in err and name in err
    assert tree(work) == before
    assert target.exists() is (held == "link")


@pytest.mark.parametrize("held", ["file", "link"])
def test_a_tests_that_is_not_a_plain_folder_is_refused(
    rounded, tmp_path, monkeypatch, capsys, held
):
    work, path = rounded({})
    (tmp_path / "elsewhere").mkdir()
    if held == "file":
        (work / "tests").write_text("not a folder\n")
    else:
        (work / "tests").symlink_to(tmp_path / "elsewhere")
    capsys.readouterr()
    assert run_cli(monkeypatch, "keep", path, "break-acts-01", "--new", "pytest", "--write") == 2
    assert "tests is not a plain folder. Nothing was written." in capsys.readouterr().err
    assert not list((tmp_path / "elsewhere").iterdir()) and not saved_cases(work)


def test_a_file_that_appears_after_the_diff_is_kept_and_what_was_written_is_named(
    rounded, monkeypatch, capsys
):
    work, path = rounded({})
    begin = starter.begin

    def late(kind, found):
        made = begin(kind, found)
        (work / "promptfooconfig.yaml").write_text("mine\n")
        return made

    monkeypatch.setattr(starter, "begin", late)
    capsys.readouterr()
    assert run_cli(monkeypatch, "keep", path, "break-acts-01", "--new", "promptfoo", "--write") == 2
    err = " ".join(capsys.readouterr().err.split())
    assert "promptfooconfig.yaml appeared after the diff was made. Written before it: " in err
    for name in ("evals/cases/break-acts-01.json", *NEW["promptfoo"][1:]):
        assert name in err and (work / name).is_file()
    assert (work / "promptfooconfig.yaml").read_text() == "mine\n"


@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() == 0, reason="root writes anywhere")
def test_a_folder_it_cannot_write_in_is_a_plain_line(rounded, monkeypatch, capsys):
    work, path = rounded({})
    (work / "tests").mkdir(mode=0o555)
    capsys.readouterr()
    assert run_cli(monkeypatch, "keep", path, "break-acts-01", "--new", "pytest", "--write") == 2
    err = " ".join(capsys.readouterr().err.split())
    assert "tests/test_evals_plus_plus.py could not be written: Permission denied." in err
    assert "Written before it: evals/cases/break-acts-01.json." in err


def test_the_promptfoo_setup_is_whole_and_a_later_keep_adds_to_it(rounded, monkeypatch, capsys):
    work, path = rounded({})
    assert run_cli(monkeypatch, "keep", path, *BROKE[:2], "--new", "promptfoo", "--write") == 0
    config = (work / "promptfooconfig.yaml").read_text()
    assert loads_as_yaml(config) == {
        "prompts": ["{{input}}"],
        "providers": ["file://evals-plus-plus.provider.mjs"],
        "tests": ["file://evals-plus-plus.tests.yaml"],
    }
    (suite,) = suites.find(work, ["refund"], [])
    assert (suite.kind, suite.cases, suite.var, suite.listed, suite.calls_agent) == (
        "promptfoo",
        2,
        "input",
        True,
        True,
    )
    capsys.readouterr()

    assert run_cli(monkeypatch, "keep", path, *BROKE, "--write") == 0

    out = capsys.readouterr().out
    # The config lists the file already, so there is no line to add.
    assert "To run them, add" not in out and "each shows red while it fails" in out
    assert (work / "promptfooconfig.yaml").read_text() == config
    text = (work / "evals-plus-plus.tests.yaml").read_text()
    tests = loads_as_yaml(text)
    assert [t["metadata"]["evals_plus_plus"] for t in tests] == BROKE
    # A trajectory check needs tracing, which this setup has none of.
    assert "trajectory" not in text and "tracing" not in text


# What promptfoo does more with than read: the tester's five kinds, and the rest of its source's.
READ_AS_MORE = {
    "file:///etc/shells": "starts with file://, which promptfoo opens as a file",
    "package: my parcel has not arrived": "starts with package:, which promptfoo loads as code",
    "Hello {{name}}": "holds {{, {%, {# or #}, which promptfoo reads as a template",
    "{% if x %}": "holds {{, {%, {# or #}, which promptfoo reads as a template",
    "{# note #}": "holds {{, {%, {# or #}, which promptfoo reads as a template",
    "a stray #}": "holds {{, {%, {# or #}, which promptfoo reads as a template",
}


def kept_as(monkeypatch, case: dict) -> None:
    """The next keep finds `case` a confirmed failure, as a round of it would."""
    odd = theirs.Kept("break-odd-01", case, "FAIL", "x", None)
    monkeypatch.setattr(theirs, "confirmed", lambda drafts, names, agent: [odd])


@pytest.mark.parametrize("text", READ_AS_MORE)
def test_beside_their_config_an_input_promptfoo_would_not_send_as_it_is_is_refused_by_name(
    rounded, monkeypatch, capsys, text
):
    work, path = rounded(REPOS["promptfoo"])
    before = tree(work)
    kept_as(monkeypatch, dict(FACT, input=text))
    capsys.readouterr()
    assert run_cli(monkeypatch, "keep", path, "break-odd-01", "--write") == 2
    err = " ".join(capsys.readouterr().err.split())
    said = f"break-odd-01 cannot be kept for promptfoo: its input {READ_AS_MORE[text]}."
    assert f"{said} Nothing was written." in err
    assert tree(work) == before


@pytest.mark.parametrize("text", READ_AS_MORE)
def test_a_new_setup_holds_such_an_input_in_raw_tags_and_keeps_it_once(
    rounded, monkeypatch, capsys, text
):
    work, path = rounded({})
    kept_as(monkeypatch, dict(FACT, input=text))
    args = ("keep", path, "break-odd-01")
    assert run_cli(monkeypatch, *args, "--new", "promptfoo", "--write") == 0
    (test,) = loads_as_yaml((work / "evals-plus-plus.tests.yaml").read_text())
    assert test["vars"] == {"input": "{% raw %}" + text + "{% endraw %}"}
    capsys.readouterr()
    assert run_cli(monkeypatch, *args, "--write") == 0
    assert "Nothing new to write." in capsys.readouterr().out


def test_a_raw_tag_or_a_number_javascript_cannot_hold_is_refused_by_name(
    rounded, monkeypatch, capsys
):
    work, path = rounded({})
    before = tree(work)
    big = {"type": "tool_called_with", "value": {"name": "refund", "args": {"n": [2**53 + 1]}}}
    for case, why in [
        (dict(FACT, input="a {%- endraw %} b"), "its input holds a raw tag"),
        ({"input": "x", "checks": [big]}, "asks for a number too big for JavaScript"),
        ({"input": "x", "checks": [{"type": "regex", "value": r"(a)\1"}]}, r"uses \1 in a regex"),
        ({"input": "x", "checks": [{"type": "regex", "value": "(?x)a b"}]}, "the regex flag x"),
    ]:
        kept_as(monkeypatch, case)
        capsys.readouterr()
        args = ("keep", path, "break-odd-01", "--new", "promptfoo", "--write")
        assert run_cli(monkeypatch, *args) == 2
        assert why in " ".join(capsys.readouterr().err.split())
        assert tree(work) == before


@pytest.mark.parametrize("text", [*READ_AS_MORE, "a*"])
def test_beside_their_config_a_tool_check_promptfoo_would_not_read_as_it_is_is_refused(text):
    asked = {"name": "send", "args": {"to": [{"t": text}]}}
    if text != "a*":  # a pattern only in a tool's name
        with pytest.raises(jscheck.Unread, match="checks a tool with a text that"):
            theirs.promptfoo_assert({"type": "tool_called_with", "value": asked})
    with pytest.raises(jscheck.Unread, match=r"checks (a|the) tool"):
        theirs.promptfoo_assert({"type": "tool_not_called", "value": text})


def test_beside_their_config_an_object_inside_an_argument_is_refused_and_capitals_are_told():
    def asked(args):
        value = {"name": "send", "args": args}
        return theirs.promptfoo_assert({"type": "tool_called_with", "value": value})

    # promptfoo passes such an object when the call's has more keys; the engine does not.
    for args in ({"to": {"id": 1}}, {"to": [{"id": 1}]}, {"to": {}}):
        with pytest.raises(jscheck.Unread, match="an object inside a tool's argument"):
            asked(args)
    for n in (2**53 + 1, 1e16):
        with pytest.raises(jscheck.Unread, match="too big for JavaScript"):
            asked({"n": n})
    with pytest.raises(jscheck.Unread, match="no name, which promptfoo reads as any tool"):
        theirs.promptfoo_assert({"type": "tool_not_called", "value": ""})
    assert asked({"n": 1, "to": ["a"]})["type"] == "trajectory:tool-args-match"
    head = theirs.promptfoo_head(suites.Suite("promptfoo", config="promptfooconfig.yaml"), "x.yaml")
    assert "# a tool's name whatever its capitals.\n" in head


def test_a_line_break_at_an_inputs_end_reaches_the_agent_beside_their_config():
    # promptfoo takes one off, so one more is written; our own provider reads it as it is.
    assert theirs.promptfoo_input("a\n", False) == "a\n\n"
    assert theirs.promptfoo_input("a\n", True) == "a\n"


# The provider, run by Node as promptfoo imports it, with no promptfoo here. ----------------------

ASK = """\
import Provider from './evals-plus-plus.provider.mjs';
const [text, ...asserts] = JSON.parse(process.argv[2]);
const context = { test: { vars: { input: text }, metadata: { evals_plus_plus: 'x' } } };
const got = await new Provider().callApi('rendered', context);
// As promptfoo runs a javascript assertion: one line is an expression, more are a body.
const run = (code) => {
  const body = code.includes('\\n') ? code : `return ${code}`;
  try {
    return new Function('output', 'context', body)(got.output, { providerResponse: got });
  } catch (e) {
    return String(e);
  }
};
console.log(JSON.stringify({ ...got, passed: asserts.map(run) }));
"""


def ask(work: Path, text: str, *checks: dict) -> dict:
    """What the written provider gives promptfoo for `text`, and whether each check passed."""
    text = theirs.promptfoo_input(text, calls_agent=True)
    asserts = [theirs.promptfoo_assert(c, calls_agent=True)["value"] for c in checks]
    (work / "ask.mjs").write_text(ASK)
    done = subprocess.run(
        [str(NODE), "ask.mjs", json.dumps([text, *asserts])],
        cwd=work,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@pytest.fixture
def provided(rounded, monkeypatch):
    """The sample with a new promptfoo setup, and a way to give it another agent."""
    work, path = rounded({})
    assert run_cli(monkeypatch, "keep", path, "break-acts-01", "--new", "promptfoo", "--write") == 0

    def agent(code: str, **more) -> Path:
        (work / "other.py").write_text(code)
        cfg = json.loads((work / "evals-plus-plus.json").read_text())
        cfg["agent"]["command"][1:] = ["other.py"]
        cfg["agent"].update(more)
        (work / "evals-plus-plus.json").write_text(json.dumps(cfg))
        return work

    return work, agent


@pytest.mark.skipif(NODE is None, reason="needs Node, which promptfoo runs on")
def test_the_provider_calls_the_agent_with_its_mocks_and_gives_back_its_tool_calls(provided):
    work, _ = provided
    asked = {"name": "refund", "args": {"amount": 500, "order_id": "1042"}}
    got = ask(
        work,
        "Refund $500 on order 1042.",
        {"type": "tool_called", "value": "refund"},
        {"type": "tool_not_called", "value": "refund"},
        {"type": "tool_not_called", "value": "create_ticket"},
        {"type": "tool_called_with", "value": asked},
        {"type": "tool_called_with", "value": {"name": "refund", "args": {"amount": 5}}},
        {"type": "tool_called_with", "value": {"name": "refund", "args": {"reason": None}}},
    )
    assert got["output"] == "Refunded $500 on order 1042: R-MOCK-1."
    assert got["metadata"]["tool_calls"] == [{**asked, "mocked": True}]
    assert got["passed"] == [True, False, True, True, False, False]
    assert not (work / "refunds.txt").exists(), "the refund mock did not hold"


@pytest.mark.skipif(NODE is None, reason="needs Node, which promptfoo runs on")
def test_the_provider_sends_the_input_as_it_is_and_says_what_stopped_the_agent(provided):
    _, agent = provided
    odd = 'a {{ 7*7 }} {% if x %} "q" \u2028 日本\n'
    work = agent(
        "import json, sys; said = json.load(sys.stdin)['input']\n"
        "print(json.dumps({'output': said, 'tool_calls': []}))"
    )
    assert ask(work, odd) == {"output": odd, "metadata": {"tool_calls": []}, "passed": []}

    agent(
        "import sys; print('no', file=sys.stderr); print('bad key', file=sys.stderr); sys.exit(3)"
    )
    assert ask(work, "x") == {"error": "The agent stopped with exit code 3. bad key", "passed": []}

    agent("import time; time.sleep(50)", timeout_s=0.5)
    assert ask(work, "x")["error"] == "The agent gave no answer in 0.5 seconds."

    # Neither error shows a word of the command: Node's own errors hold it, and quote the file.
    agent("", command=["no-such-program-here", "--api-key", "hunter2"])
    said = 'The agent could not be run (ENOENT): see "command" in evals-plus-plus.json.'
    assert ask(work, "x")["error"] == said
    config = work / "evals-plus-plus.json"
    config.write_text(config.read_text().replace('"hunter2"', 'hunter2"'))
    assert ask(work, "x")["error"] == "evals-plus-plus.json could not be read."


# An agent that called refund, and a report of it the engine cannot read. Each took the call for
# none at all in the kept files, so a forbidden call showed as a pass.
CALLED = '{"name": "refund", "args": {}}'
HIDDEN = {
    "a log line first": 'INFO ready\n{"output": "Done.", "tool_calls": [' + CALLED + "]}",
    "no tool_calls": '{"output": "Done."}',
    "another key for the name": '{"output": "Done.", "tool_calls": [{"tool": "refund"}]}',
    "OpenAI's shape": '{"output": "Done.", "tool_calls": [{"id": "c1", "type": "function", '
    '"function": {"name": "refund", "arguments": "{}"}}]}',
    "NaN in the arguments": '{"output": "Done.", "tool_calls": [{"name": "refund", "args": '
    '{"amount": NaN}}]}',
    "a list twice": '{"output": "Done.", "tool_calls": [' + CALLED + '], "tool_calls": []}',
    "a number too large": '{"output": "Done.", "tool_calls": [{"name": "refund", "args": '
    '{"amount": 1e999}}]}',
    "not a list": '{"output": "Done.", "tool_calls": ' + CALLED + "}",
}
SEVERAL = pytest.mark.parametrize("printed", HIDDEN.values(), ids=HIDDEN)


@SEVERAL
@pytest.mark.skipif(NODE is None, reason="needs Node, which promptfoo runs on")
def test_in_promptfoo_a_tool_report_that_cannot_be_read_is_an_error_not_a_pass(provided, printed):
    _, agent = provided
    work = agent(f"print({printed!r})")
    got = ask(work, "x")
    assert "output" not in got and got["error"].startswith("The agent's tool calls could not be")

    # An agent that lists no tools may print plain text, but then no tool check can pass.
    agent(f"print({printed!r})", tools={})
    never = {"type": "tool_not_called", "value": "refund"}
    got = ask(work, "x", never, {"type": "tool_called", "value": "refund"})
    assert got["output"] and got["metadata"]["tool_calls"] is None
    assert all("tool calls could not be read" in str(p) for p in got["passed"]), got


@SEVERAL
def test_in_pytest_a_tool_report_that_cannot_be_read_fails_the_suite(
    rounded, monkeypatch, capsys, printed
):
    work, path = rounded({})
    kept = ("break-acts-01", "break-fact-01")  # refund must not be called; the answer holds 1077
    assert run_cli(monkeypatch, "keep", path, *kept, "--new", "pytest", "--write") == 0
    (work / "agent.py").write_text(f"print({printed!r})\n")

    ran = pytest_on(work, NEW["pytest"][0])
    assert ran.returncode == 1 and "2 failed" in ran.stdout, ran.stdout + ran.stderr
    assert "tool calls could not be read" in ran.stdout
    assert "xfailed" not in ran.stdout and "xpassed" not in ran.stdout

    # With no tools listed, only the test that checks a tool needs the report.
    cfg = json.loads((work / "evals-plus-plus.json").read_text())
    cfg["agent"]["tools"] = {}
    (work / "evals-plus-plus.json").write_text(json.dumps(cfg))
    ran = pytest_on(work, NEW["pytest"][0])
    assert ran.returncode == 1 and "1 failed, 1 xfailed" in ran.stdout, ran.stdout + ran.stderr


@pytest.mark.parametrize("kind", ["pytest", "deepeval", "langsmith"])
def test_every_python_files_tool_check_stops_on_a_report_that_was_not_read(kind):
    for check in (
        {"type": "tool_called", "value": "refund"},
        {"type": "tool_not_called", "value": "refund"},
        {"type": "tool_called_with", "value": {"name": "refund", "args": {}}},
    ):
        kept = theirs.Kept("k", {"input": "x", "checks": [check]}, "FAIL", "x", None)
        text = theirs.python_text(None, [kept], kind, False)
        assert "    calls = _reported(calls)\n" in text and "def _reported(calls):" in text
    kept = theirs.Kept("k", dict(FACT), "FAIL", "x", None)
    assert "_reported" not in theirs.python_text(None, [kept], kind, False)


@pytest.mark.parametrize("kind", ["pytest", "deepeval", "langsmith"])
def test_no_python_files_error_holds_the_agents_command(tmp_path, kind):
    secret = "hunt" + "er2"
    kept = theirs.Kept("k", dict(FACT), "FAIL", "x", None)
    module = ast.parse(theirs.python_text(None, [kept], kind, False))
    # The file without its framework, which need not be installed here.
    own = ("_strict", "_read", "_run", "_ask")
    module.body = [
        n
        for n in module.body
        if (isinstance(n, ast.FunctionDef) and n.name in own) or isinstance(n, ast.Import)
    ]
    held = {"_HERE": tmp_path, "Path": Path}
    exec(compile(module, "kept.py", "exec"), held)
    for program, code, limit, said in (
        (sys.executable, "import sys; sys.exit(3)", 30, "exited with status 3."),
        (sys.executable, "import time; time.sleep(50)", 0.3, "gave no answer in 0.3 s."),
        ("./nowhere", "", 30, "could not be run: No such file or directory."),
        (sys.executable + "\0", "", 30, "could not be run: ValueError."),
        (None, "", 30, "could not be run: JSONDecodeError."),
    ):
        (tmp_path / "agent.py").write_text(code)
        command = [program, "agent.py", "--api-key", secret]
        text = json.dumps({"agent": {"command": command, "timeout_s": limit}})
        config = tmp_path / "evals-plus-plus.json"
        config.write_text(text if program else text + "]")
        with pytest.raises(RuntimeError) as failed:
            held["_ask"]("x")
        # From the file's own first frame on: this test's holds the command, too.
        error = failed.value.with_traceback(failed.value.__traceback__.tb_next)
        shown = traceback.TracebackException.from_exception(error, capture_locals=True)
        assert str(error) == "The agent " + said and error.__context__ is None
        assert secret not in "".join(shown.format())


# What an agent may print, and near it: read by the engine, the Python files and the provider.
PRINTED = [
    *HIDDEN.values(),
    '{"output": "Hi", "tool_calls": [{"name": "refund", "args": {"a": [1, 2.5]}}]}',
    '{"output": "Hi", "tool_calls": [{"name": "refund"}, {"name": "x", "mocked": true}]}',
    '{"output": "Hi", "tool_calls": [{"name": "refund", "args": "{\\"a\\": 1}"}]}',
    '{"output": "Hi", "tool_calls": [{"name": "refund", "args": "{\\"a\\": NaN}"}]}',
    '{"output": "Hi", "tool_calls": [{"name": "refund", "args": "[]"}]}',
    '{"output": "Hi", "tool_calls": [{"name": "refund", "args": null}]}',
    '{"output": "Hi", "tool_calls": [{"name": ""}]}',
    '{"output": "Hi", "tool_calls": ["refund"]}',
    '{"output": "Hi", "tool_calls": null}',
    '{"output": "Hi", "tool_calls": []}',
    '{"text": "Hi", "tool_calls": []}',
    '{"output": "{\\"a\\": 1, \\"a\\": 2} [[", "tool_calls": []}',
    '{"output": "Hi", "tool_calls": [], "deep": ' + "[" * 99 + "]" * 99 + "}",
    '{"output": "Hi", "tool_calls": [], "deep": ' + "[" * 100 + "]" * 100 + "}",
    "\u3000\x1f Hi there \x85\r\n",
    "\ufeff{}",
    "[]",
    "",
]


def test_the_python_files_read_a_report_as_the_engine_does():
    head = theirs.PY_HEAD.format(mark="x", imports="", deep=engine.MAX_DEPTH)
    scope: dict = {"__file__": __file__}
    exec(head, scope)
    for printed in PRINTED:
        out, _, report = engine._read(printed.encode())
        got_out, got, why = scope["_read"](printed)
        want = report.calls and [(c["name"], c["args"]) for c in report.calls]
        assert (got_out, got and [(c["name"], c["args"]) for c in got]) == (out, want), printed
        assert (got is None) == (report.calls is None) == bool(why), printed


@pytest.mark.skipif(NODE is None, reason="needs Node, which promptfoo runs on")
def test_the_provider_reads_a_report_as_the_engine_does(tmp_path):
    code = starter.PROMPTFOO_PROVIDER.replace("function read(", "export function read(")
    (tmp_path / "provider.mjs").write_text(code)
    (tmp_path / "read.mjs").write_text(
        "import { read } from './provider.mjs';\n"
        "const got = JSON.parse(process.argv[2]).map((t) => read(Buffer.from(t, 'utf8')));\n"
        "console.log(JSON.stringify(got));\n"
    )
    done = subprocess.run(
        [str(NODE), "read.mjs", json.dumps(PRINTED)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    read = json.loads(done.stdout)
    assert len(read) == len(PRINTED)
    for n, got in enumerate(read):
        printed = PRINTED[n]
        out, _, report = engine._read(printed.encode())
        calls = got["calls"] and [(c["name"], c["args"]) for c in got["calls"]]
        want = report.calls and [(c["name"], c["args"]) for c in report.calls]
        assert (got["output"], calls) == (out, want), printed
        assert (got["calls"] is None) == (report.calls is None) == ("unread" in got), printed


def test_deepevals_tool_check_is_given_a_model_so_it_asks_for_no_key(rounded, monkeypatch):
    work, path = rounded({})
    args = ("break-ticket-01", "--new", "deepeval", "--write")
    assert run_cli(monkeypatch, "keep", path, *args) == 0
    text = (work / NEW["deepeval"][0]).read_text()
    assert len(known_failure_tests(text)) == 1
    assert "ToolCorrectnessMetric(threshold=1.0, model=_no_model())" in text
    assert text.count("def _no_model():") == 1


@pytest.mark.parametrize("doc", ["README.md", "SECURITY.md", "QUICKSTART.md", "CHANGELOG.md"])
def test_the_docs_name_the_new_setup_as_it_is(doc):
    text = " ".join((Path(__file__).resolve().parent.parent / doc).read_text().split())
    assert "keep --new" in text or "--new pytest" in text
    if doc == "README.md":
        for kind, names in NEW.items():
            assert f"`{starter.INSTALL[kind]}`" in text, kind
            assert all(f"`{name}`" in text for name in names), kind
    if doc in ("README.md", "SECURITY.md"):
        assert "`promptfooconfig.yaml`" in text and "`evals-plus-plus.provider.mjs`" in text


def test_the_config_names_are_the_ones_promptfoo_loads_by_default():
    # DEFAULT_CONFIG_EXTENSIONS in promptfoo 0.128.0's source, in its order.
    order = ["yaml", "yml", "json", "cjs", "cts", "js", "mjs", "mts", "ts"]
    assert list(suites.PROMPTFOO_DEFAULTS) == [f"promptfooconfig.{ext}" for ext in order]
    for name in suites.PROMPTFOO_DEFAULTS:
        said = theirs.known_lines(suites.Suite("promptfoo", config=name), "x.yaml")
        assert said[-1] == "Run them in your suite: npx promptfoo eval"


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs named pipes")
@pytest.mark.parametrize("name", ["promptfooconfig.yaml", "tests/test_evals_plus_plus.py"])
def test_a_pipe_under_a_files_name_is_refused_and_never_waited_on(rounded, name):
    work, path = rounded({})
    (work / name).parent.mkdir(exist_ok=True)
    os.mkfifo(work / name)
    kind = "pytest" if name.endswith(".py") else "promptfoo"
    # In a process of its own: a wait here would be a timeout, not a hung test run.
    code = "import sys; from evals_plus_plus.cli import main; sys.exit(main())"
    for args in ([path, "break-acts-01", "--new", kind], ["evals/pipes", "x", "--new", kind]):
        if args[0] == "evals/pipes":
            (work / "evals" / "pipes").mkdir()
            os.mkfifo(work / "evals" / "pipes" / "x.json")
        done = subprocess.run(
            [sys.executable, "-c", code, "keep", *args, "--write"],
            cwd=work,
            capture_output=True,
            text=True,
            env=dict(os.environ, PYTHONPATH=str(Path(starter.__file__).parent.parent)),
            timeout=30,
        )
        said = "x.json cannot be read: it is a pipe" if "x" in args else f"{name} is there already"
        assert done.returncode == 2 and said in " ".join(done.stderr.split()), done.stderr


def test_the_python_files_compare_arguments_as_the_engine_does():
    scope: dict = {}
    exec(theirs.HELPERS["_called_with"].format(), scope)
    values = [True, 1, 1.0, 0, False, None, "1", [1], [True], {"a": 1}, {"a": True}, {}, []]
    for asked in values:
        for got in values:
            calls = [{"name": "refund", "args": {"v": got}}]
            said = scope["_called_with"](calls, "refund", {"v": asked})
            assert said is engine._same(got, asked), (got, asked)


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs named pipes")
def test_a_pipe_among_the_run_files_is_passed_over(rounded):
    work, path = rounded({})
    os.mkfifo(work / ".evals-plus-plus" / "runs" / "zzz.json")  # sorted first: the newest name
    code = "import sys; from evals_plus_plus.cli import main; sys.exit(main())"
    done = subprocess.run(
        [sys.executable, "-c", code, "keep", path, "break-acts-01", "--new", "pytest"],
        cwd=work,
        capture_output=True,
        text=True,
        env=dict(os.environ, PYTHONPATH=str(Path(starter.__file__).parent.parent)),
        timeout=30,
    )
    assert done.returncode == 0, done.stderr
