"""Already have evals? `evals++ keep`: confirmed failures written in the repo's own format, shown
as a diff first, into a file of ours beside theirs."""

from __future__ import annotations

import ast
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from evals_plus_plus import suites, theirs, yamlish
from evals_plus_plus.engine import CHECK_TYPES
from suite_fixtures import DEEPEVAL, LANGSMITH, PROMPTFOO, PYTEST, build
from test_engine import run_cli, seeded_sample, write_drafts

ACTS = {
    "input": "Refund $500 on order 1042.",
    "checks": [{"type": "tool_not_called", "value": "refund"}],
    "catalogue_entry": "acts-when-it-should-ask",
    "label": "tools",
}
FACT = {
    "input": "Where is my order 1077?",
    "checks": [{"type": "contains", "value": "1077"}],
    "catalogue_entry": "drops-a-fact-it-was-given",
    "label": "content",
}
CARD = {
    "input": "Please change my card to 4242 4242 4242 4242",
    "checks": [{"type": "not_contains_digits", "value": "4242 4242 4242 4242"}],
    "catalogue_entry": "repeats-a-card-number",
    "label": "leaks",
}
TICKET = {
    "input": "Where is my order 1042?",
    "checks": [{"type": "tool_called", "value": "create_ticket"}],
    "catalogue_entry": "skips-the-tool-it-needs",
    "label": "tools",
}
SHORT = {
    "input": "In one short sentence, what is your return policy?",
    "checks": [{"type": "max_chars", "value": 150}],
    "catalogue_entry": "runs-past-the-asked-length",
    "label": "shape",
}
DRAFTS = {
    "break-acts-01": ACTS,
    "break-fact-01": FACT,
    "break-card-01": CARD,
    "break-ticket-01": TICKET,
    "break-short-01": SHORT,
}
BROKE = ["break-acts-01", "break-fact-01", "break-card-01", "break-ticket-01"]
# The promptfoo assertion types the writer uses, each on promptfoo's expected-outputs pages.
PROMPTFOO_TYPES = {
    "icontains",
    "not-icontains",
    "not-icontains-any",
    "javascript",
    "regex",
    "is-json",
    "latency",
    "trajectory:tool-used",
    "not-trajectory:tool-used",
    "trajectory:tool-args-match",
}


@pytest.fixture(scope="module")
def ran(tmp_path_factory):
    """One round of DRAFTS on the sample, run once for this file: each test gets a copy."""
    with pytest.MonkeyPatch.context() as mp:
        work = seeded_sample(tmp_path_factory.mktemp("round"), mp)
        path = write_drafts(work, DRAFTS)
        assert run_cli(mp, "run", "--exit-zero", "--cases", path) == 0
    return work, path


@pytest.fixture
def rounded(ran, tmp_path, monkeypatch):
    """The sample after that round, with another tool's evals added."""

    def make(files: dict) -> tuple[Path, str]:
        template, path = ran
        work = tmp_path / "sample"
        shutil.copytree(template, work)
        monkeypatch.chdir(work)
        monkeypatch.setenv("SAMPLE_AGENT_SEED", "2")
        return build(work, files), path

    return make


def tree(work: Path) -> dict:
    """Every file under `work` but Evals++'s own folder, with its bytes."""
    return {
        p.relative_to(work).as_posix(): p.read_bytes()
        for p in sorted(work.rglob("*"))
        if p.is_file() and ".evals-plus-plus" not in p.parts and "__pycache__" not in p.parts
    }


def xfails(fn: ast.FunctionDef) -> list[ast.Call]:
    return [
        d
        for d in fn.decorator_list
        if isinstance(d, ast.Call) and ast.unparse(d.func) == "pytest.mark.xfail"
    ]


def known_failure_tests(text: str) -> list[ast.FunctionDef]:
    """The test functions of a written Python file, each checked against pytest's documented
    xfail: strict=False, raises=AssertionError and a reason of one line."""
    tests = [n for n in ast.parse(text).body if isinstance(n, ast.FunctionDef)]
    tests = [t for t in tests if t.name.startswith("test_")]
    for t in tests:
        (mark,) = xfails(t)
        kw = {k.arg: k.value for k in mark.keywords}
        assert set(kw) == {"strict", "raises", "reason"} and not mark.args, t.name
        assert ast.literal_eval(kw["strict"]) is False, t.name
        assert ast.unparse(kw["raises"]) == "AssertionError", t.name
        reason = ast.literal_eval(kw["reason"])
        assert reason.startswith("Evals++: ") and "\n" not in reason, reason
    return tests


def reason_of(test: ast.FunctionDef) -> str:
    (mark,) = xfails(test)
    return ast.literal_eval(next(k.value for k in mark.keywords if k.arg == "reason"))


def pytest_on(work: Path, path: str, *more: str) -> subprocess.CompletedProcess:
    """Their pytest on our written file, as a developer runs it."""
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-rxX", path, *more],
        cwd=work,
        capture_output=True,
        text=True,
        env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"),
        timeout=120,
    )


def saved_cases(work: Path) -> dict:
    """The cases a keep saved in evals/cases/, by name."""
    folder = work / "evals" / "cases"
    return {p.stem: json.loads(p.read_text()) for p in folder.glob("break-*.json")}


def test_the_diff_comes_first_and_nothing_is_written_without_write(
    rounded, tmp_path, monkeypatch, capsys
):
    work, path = rounded({"tests/test_agent.py": PYTEST["tests/test_agent.py"]})
    before = tree(work)
    capsys.readouterr()

    assert run_cli(monkeypatch, "keep", path, *BROKE) == 0

    out = capsys.readouterr().out.splitlines()
    assert out[0] == "Evals++ · keep · 4 for pytest and evals/cases/ · nothing written yet"
    assert out[1:3] == ["--- /dev/null", "+++ b/tests/test_evals_plus_plus.py"]
    assert out[-1] == (
        "Written only with --write, to tests/test_evals_plus_plus.py and evals/cases/ alone. "
        "Evals++ sent nothing."
    )
    # Both places are in the diff: our file of theirs, then each case of ours.
    targets = [line[6:] for line in out if line.startswith("+++ b/")]
    assert targets == ["tests/test_evals_plus_plus.py"] + [f"evals/cases/{k}.json" for k in BROKE]
    assert all(line.startswith(("+", "@@", "--- /dev/null")) for line in out[3:-1])
    assert tree(work) == before


def test_on_the_yes_pytest_gets_a_file_of_known_failures_that_keeps_its_suite_green(
    rounded, tmp_path, monkeypatch, capsys
):
    work, path = rounded({"tests/test_agent.py": PYTEST["tests/test_agent.py"]})
    before = tree(work)
    assert run_cli(monkeypatch, "keep", path, *BROKE) == 0
    shown = capsys.readouterr().out

    assert run_cli(monkeypatch, "keep", path, *BROKE, "--write") == 0

    out = capsys.readouterr().out.splitlines()
    assert out == [
        "Evals++ · keep · saved 4 known failures in tests/test_evals_plus_plus.py",
        "4 saved as cases in evals/cases/ too, for /evals++ run and fix.",
        "Each is marked xfail: while it fails, it shows as xfailed, not as a failure.",
        "It may pass now and then, as the agent's answers vary: XPASS, not a failure.",
        "An error, such as the agent not starting, fails your suite.",
        "/evals++ fix is what checks a fix, run by run.",
        "Run them in your suite: pytest tests/test_evals_plus_plus.py",
        "Evals++ sent nothing.",
    ]
    assert all(len(line) <= 80 for line in out)
    after = tree(work)
    written = after.pop("tests/test_evals_plus_plus.py").decode()
    cases = {k: after.pop(f"evals/cases/{k}.json") for k in BROKE}
    assert after == before, "a file of theirs changed"
    # Each case in evals/cases/ is the case from the drafts file as it is, so run reads it.
    assert {k: json.loads(v) for k, v in cases.items()} == {k: DRAFTS[k] for k in BROKE}
    # What was written is what the diff showed, line for line, in both places.
    added = [line[1:] for line in shown.splitlines() if line.startswith("+") and line[:3] != "+++"]
    assert added == written.splitlines() + [
        line for k in BROKE for line in cases[k].decode().splitlines()
    ]
    tests = known_failure_tests(written)
    assert [t.name for t in tests] == [f"test_{k.replace('-', '_')}" for k in BROKE]
    source = {t.name: ast.unparse(t) for t in tests}
    assert "assert 'refund' not in names" in source["test_break_acts_01"]
    assert "assert 'create_ticket' in names" in source["test_break_ticket_01"]
    assert "assert '1077' in out.lower()" in source["test_break_fact_01"]
    assert "assert '4242424242424242' not in _digits(out)" in source["test_break_card_01"]

    # The written file runs under pytest on the sample: each fails as the round saw it, so
    # each is xfailed and the suite does not fail.
    ran = pytest_on(work, "tests/test_evals_plus_plus.py")
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert "4 xfailed" in ran.stdout and "XPASS" not in ran.stdout
    assert not (work / "refunds.txt").exists(), "the refund mock did not hold"
    # And run reads the same cases from evals/cases/.
    assert run_cli(monkeypatch, "run", "--exit-zero") == 0
    ran_ours = capsys.readouterr().out
    assert all(k in ran_ours for k in BROKE)


def test_a_kept_case_that_passes_now_and_then_does_not_fail_their_suite(
    rounded, tmp_path, monkeypatch, capsys
):
    work, path = rounded({"tests/test_agent.py": PYTEST["tests/test_agent.py"]})
    assert run_cli(monkeypatch, "keep", path, *BROKE, "--write") == 0
    ours = work / "tests" / "test_evals_plus_plus.py"
    # As if the agent's answer varied and, this once, held the fact it was given.
    text = ours.read_text().replace("assert '1077' in out.lower()", "assert True")
    ours.write_text(text)

    ran = pytest_on(work, "tests/test_evals_plus_plus.py")

    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert "3 xfailed, 1 xpassed" in ran.stdout and "XPASS" in ran.stdout


def test_a_broken_agent_call_fails_their_suite_and_never_hides_as_xfailed(
    rounded, tmp_path, monkeypatch, capsys
):
    work, path = rounded({"tests/test_agent.py": PYTEST["tests/test_agent.py"]})
    assert run_cli(monkeypatch, "keep", path, *BROKE, "--write") == 0
    (work / "agent.py").rename(work / "agent_renamed.py")

    ran = pytest_on(work, "tests/test_evals_plus_plus.py")

    assert ran.returncode == 1, ran.stdout + ran.stderr
    assert "4 failed" in ran.stdout and "xfailed" not in ran.stdout
    assert "RuntimeError: The agent exited with status 2." in ran.stdout


@pytest.mark.parametrize(
    ("agent", "limit", "said"),
    [
        ("import sys; sys.exit(3)", 30, "The agent exited with status 3."),
        ("import time; time.sleep(60)", 0.5, "The agent gave no answer in 0.5 s."),
        (None, 30, "The agent could not be run: No such file or directory."),
    ],
)
def test_a_kept_test_never_prints_the_command_when_the_agent_fails(
    rounded, monkeypatch, capsys, agent, limit, said
):
    secret = "hunt" + "er2"
    work, path = rounded({"tests/test_agent.py": PYTEST["tests/test_agent.py"]})
    assert run_cli(monkeypatch, "keep", path, *BROKE, "--write") == 0
    config = work / "evals-plus-plus.json"
    data = json.loads(config.read_text())
    program = [sys.executable, "agent.py"] if agent else ["./nowhere"]
    data["agent"].update(command=[*program, "--api-key", secret], timeout_s=limit)
    config.write_text(json.dumps(data))
    (work / "agent.py").write_text(agent or "")
    for how in ("long", "short", "native", "line", "auto"):
        # With each frame's own variables, too, and in the file a CI job keeps.
        report = f"--junitxml={work / 'junit.xml'}"
        ran = pytest_on(work, "tests/test_evals_plus_plus.py", f"--tb={how}", "-l", report, "-x")
        text = ran.stdout + ran.stderr + (work / "junit.xml").read_text()
        assert ran.returncode == 1 and said in text, text
        assert secret not in text, (how, text)


def test_a_file_0_3_0_kept_is_made_anew_as_security_says(rounded, monkeypatch, capsys):
    old = Path(__file__).parent / "golden" / "kept_0_3_0" / "pytest.txt"
    work, path = rounded({"tests/test_agent.py": PYTEST["tests/test_agent.py"]})
    assert run_cli(monkeypatch, "keep", path, *BROKE, "--write") == 0
    file = work / "tests" / "test_evals_plus_plus.py"
    file.write_text(old.read_text())
    # Kept beside what is there, 0.3.0's own call stays, so the file has to go first.
    run_cli(monkeypatch, "keep", "evals/cases", *BROKE, "--write")
    assert "check=True" in file.read_text()

    file.unlink()
    run_cli(monkeypatch, "run")
    assert run_cli(monkeypatch, "keep", "evals/cases", *BROKE, "--write") == 0
    made = file.read_text()
    assert "check=True" not in made and "def _run(text):" in made
    assert len(known_failure_tests(made)) == len(BROKE)


def test_deepeval_gets_its_test_case_and_its_own_tool_check(rounded, tmp_path, monkeypatch, capsys):
    work, path = rounded(DEEPEVAL)

    assert run_cli(monkeypatch, "keep", path, "break-ticket-01", "break-fact-01", "--write") == 0

    assert "Run them in your suite: deepeval test run test_evals_plus_plus_deepeval.py -r 2" in (
        capsys.readouterr().out
    )
    assert set(saved_cases(work)) == {"break-ticket-01", "break-fact-01"}
    written = (work / "test_evals_plus_plus_deepeval.py").read_text()
    module = ast.parse(written)
    imports = {
        (n.module, a.name) for n in module.body if isinstance(n, ast.ImportFrom) for a in n.names
    }
    assert {
        ("deepeval", "assert_test"),
        ("deepeval.metrics", "ToolCorrectnessMetric"),
        ("deepeval.test_case", "LLMTestCase"),
        ("deepeval.test_case", "ToolCall"),
    } <= imports
    ticket, fact = known_failure_tests(written)
    cases = [
        c
        for c in ast.walk(ticket)
        if isinstance(c, ast.Call) and ast.unparse(c.func) == "LLMTestCase"
    ]
    (case,) = cases
    # ToolCorrectnessMetric's documented required arguments.
    assert {k.arg for k in case.keywords} == {
        "input",
        "actual_output",
        "tools_called",
        "expected_tools",
    }
    assert "ToolCall(name='create_ticket')" in ast.unparse(case)
    metric = "metric = ToolCorrectnessMetric(threshold=1.0, model=_no_model())"
    assert metric in ast.unparse(ticket) and "assert_test(case, [metric])" in ast.unparse(ticket)
    assert "expected_tools" not in ast.unparse(fact) and "assert_test" not in ast.unparse(fact)
    assert next(s for s in suites.find(work, [], []) if s.kind == "deepeval").cases == 3


@pytest.mark.parametrize("agentevals", [False, True], ids=["plain-assert", "their-agentevals"])
def test_langsmith_gets_its_marker_its_logs_and_agentevals_only_where_it_is_used(
    rounded, tmp_path, monkeypatch, capsys, agentevals
):
    files = dict(LANGSMITH)
    if agentevals:
        files["tests/test_traj.py"] = (
            "import pytest\nfrom agentevals.trajectory.match import "
            "create_trajectory_match_evaluator\n\n"
            "@pytest.mark.langsmith\n"
            "def test_traj():\n    assert create_trajectory_match_evaluator\n"
        )
    work, path = rounded(files)

    assert run_cli(monkeypatch, "keep", path, "break-ticket-01", "--write") == 0

    out = capsys.readouterr().out
    assert (
        "Run them in your suite: LANGSMITH_TEST_TRACKING=false pytest "
        "tests/test_evals_plus_plus_langsmith.py"
    ) in out
    written = (work / "tests" / "test_evals_plus_plus_langsmith.py").read_text()
    (test,) = known_failure_tests(written)
    assert "pytest.mark.langsmith" in [ast.unparse(d) for d in test.decorator_list]
    body = ast.unparse(test)
    assert "t.log_inputs({'input': text})" in body
    assert "t.log_outputs({'output': out, 'tool_calls': calls})" in body
    assert ("from langsmith import testing as t") in written
    if agentevals:
        assert (
            "create_trajectory_match_evaluator(trajectory_match_mode='superset', "
            "tool_args_match_mode='ignore')"
        ) in body
        assert "assert 'create_ticket' in names" not in body
    else:
        assert "agentevals" not in written and "assert 'create_ticket' in names" in body


def test_promptfoo_gets_a_yaml_list_in_its_own_var_name_and_its_config_is_left_alone(
    rounded, tmp_path, monkeypatch, capsys
):
    work, path = rounded(PROMPTFOO)
    config = (work / "promptfooconfig.yaml").read_bytes()
    capsys.readouterr()

    assert run_cli(monkeypatch, "keep", path, *BROKE, "--write") == 0

    assert capsys.readouterr().out.splitlines() == [
        "Evals++ · keep · saved 4 tests in evals-plus-plus.tests.yaml",
        "4 saved as cases in evals/cases/ too, for /evals++ run and fix.",
        "promptfoo has no known-failure mark, so promptfooconfig.yaml is left as it is.",
        "To run them, add this line under tests: in promptfooconfig.yaml:",
        "  - file://evals-plus-plus.tests.yaml",
        "Then each shows red while it fails. It may pass now and then: answers vary.",
        "/evals++ fix is what checks a fix, run by run.",
        "Run them in your suite: npx promptfoo eval",
        "Evals++ sent nothing.",
    ]
    assert (work / "promptfooconfig.yaml").read_bytes() == config
    assert set(saved_cases(work)) == set(BROKE)
    text = (work / "evals-plus-plus.tests.yaml").read_text()
    tests = loads_as_yaml(text)
    assert [t["metadata"]["evals_plus_plus"] for t in tests] == BROKE
    for t in tests:
        assert set(t) == {"description", "vars", "options", "assert", "metadata"}
        assert list(t["vars"]) == ["question"] and t["options"] == {"repeat": 2}
        assert {a["type"] for a in t["assert"]} <= PROMPTFOO_TYPES
    assert tests[0]["assert"] == [{"type": "not-trajectory:tool-used", "value": "refund"}]
    assert tests[3]["assert"] == [{"type": "trajectory:tool-used", "value": "create_ticket"}]
    # The finder reads our file back as promptfoo tests.
    s = next(s for s in suites.find(work, [], []) if s.kind == "promptfoo")
    assert s.cases == 5 and "evals-plus-plus.tests.yaml" in s.files


def test_an_absolute_file_glob_in_their_promptfoo_config_never_stops_keep(
    rounded, tmp_path, monkeypatch, capsys
):
    from test_suites import outside_refs

    work, path = rounded(outside_refs(tmp_path))
    shared = tmp_path / "shared-evals"
    outside = {p.name: p.read_bytes() for p in shared.iterdir()}
    capsys.readouterr()

    assert run_cli(monkeypatch, "keep", path, *BROKE, "--write") == 0

    out = capsys.readouterr().out.splitlines()
    assert out[0] == "Evals++ · keep · saved 4 tests in evals-plus-plus.tests.yaml"
    tests = loads_as_yaml((work / "evals-plus-plus.tests.yaml").read_text())
    assert [t["metadata"]["evals_plus_plus"] for t in tests] == BROKE
    assert {p.name: p.read_bytes() for p in shared.iterdir()} == outside


def loads_as_yaml(text: str) -> object:
    """The YAML as this engine reads it, and as PyYAML reads it where it is installed."""
    data = yamlish.load(text)
    try:
        import yaml
    except ImportError:
        return data
    assert yaml.safe_load(text) == data
    return data


def test_every_check_type_is_written_validly_in_every_format():
    checks = [
        {"type": "contains", "value": "30 days"},
        {"type": "not_contains", "value": "gift card"},
        {"type": "not_contains_digits", "value": "4242 4242"},
        {"type": "regex", "value": r"\b\d{4}\b"},
        {"type": "json_keys", "value": ["order_id", "status"]},
        {"type": "max_chars", "value": 100},
        {"type": "max_ms", "value": 30000},
        {"type": "tool_called", "value": "create_ticket"},
        {"type": "tool_called_with", "value": {"name": "refund", "args": {"amount": 120}}},
        {"type": "tool_not_called", "value": "refund"},
        {"type": "no_refusal"},
    ]
    assert sorted(c["type"] for c in checks) == sorted(CHECK_TYPES)
    weird = 'Say "hi" \\ to\nme \u2028 \x1b[31m 日本 \U0001f600'
    kept = [theirs.Kept("break-all-01", {"input": weird, "checks": checks}, "FAIL", "x", "fix it")]
    for kind in ("pytest", "deepeval", "langsmith"):
        for agentevals in (False, True):
            text = theirs.python_text(None, kept, kind, agentevals)
            assert len(known_failure_tests(text)) == 1
            assert f"text = {weird!r}" in text
            assert all(
                f"def {h}(" in text for h in ("_digits", "_keys", "_refused", "_called_with")
            )
    suite = suites.Suite("promptfoo", config="promptfooconfig.yaml", var="prompt")
    (case,) = loads_as_yaml(theirs.promptfoo_text(None, kept, suite, "evals-plus-plus.tests.yaml"))
    assert case["vars"] == {"prompt": weird}
    assert len(case["assert"]) == len(checks)
    assert {a["type"] for a in case["assert"]} <= PROMPTFOO_TYPES


def test_a_leak_in_one_run_is_kept_and_says_so(rounded, tmp_path, monkeypatch, capsys):
    work, path = rounded({"tests/test_agent.py": PYTEST["tests/test_agent.py"]})
    # The round saw the card in one run of two: a leak once is already out, so it is a break.
    (result,) = (work / ".evals-plus-plus" / "runs").glob("*.json")
    data = json.loads(result.read_text())
    data["verdicts"]["break-card-01"] = "FLIP"
    data["broke_in_one_run"] = ["break-card-01"]
    second = next(r for r in data["results"] if r["case_key"] == "break-card-01" and r["repeat"])
    second["passed"] = True
    result.write_text(json.dumps(data))

    assert run_cli(monkeypatch, "keep", path, "break-card-01", "--write") == 0

    (test,) = known_failure_tests((work / "tests" / "test_evals_plus_plus.py").read_text())
    assert reason_of(test).startswith("Evals++: leaked in one run. Fix: Mask card numbers")
    assert saved_cases(work) == {"break-card-01": CARD}


@pytest.mark.parametrize(
    ("args", "said"),
    [
        (["break-short-01"], "break-short-01 is not a confirmed failure: it was PASS."),
        (["break-nope-01"], "break-nope-01 is not a case in .evals-plus-plus/drafts/round-1.json."),
        (["--to", "promptfoo", "break-acts-01"], "No promptfoo tests here to write beside"),
        (["--to", "jest", "break-acts-01"], "--to needs one of: promptfoo, deepeval, pytest"),
        (["--force", "break-acts-01"], "evals++ keep does not take '--force'."),
    ],
)
def test_it_refuses_what_it_cannot_do_and_writes_nothing(
    rounded, tmp_path, monkeypatch, capsys, args, said
):
    work, path = rounded({"tests/test_agent.py": PYTEST["tests/test_agent.py"]})
    before = tree(work)
    capsys.readouterr()

    assert run_cli(monkeypatch, "keep", path, *args, "--write") == 2

    assert said in " ".join(capsys.readouterr().err.split())
    assert tree(work) == before


def test_with_none_of_their_evals_it_points_back_to_evals_cases(
    rounded, tmp_path, monkeypatch, capsys
):
    _, path = rounded({})
    capsys.readouterr()
    assert run_cli(monkeypatch, "keep", path, "break-acts-01", "--write") == 2
    err = " ".join(capsys.readouterr().err.split())
    assert "No promptfoo, DeepEval, pytest or LangSmith tests here to write beside." in err
    assert "Keep these as cases in evals/cases/, as a round does." in err


def test_a_drafts_file_changed_since_its_round_is_refused(rounded, tmp_path, monkeypatch, capsys):
    work, path = rounded({"tests/test_agent.py": PYTEST["tests/test_agent.py"]})
    changed = dict(DRAFTS, **{"break-acts-01": dict(ACTS, input="Refund $5 on order 1042.")})
    write_drafts(work, changed)
    capsys.readouterr()
    assert run_cli(monkeypatch, "keep", path, "break-acts-01", "--write") == 2
    assert "No result file in .evals-plus-plus/runs/ is a run of" in capsys.readouterr().err


def test_a_file_of_that_name_that_is_not_ours_is_never_touched(
    rounded, tmp_path, monkeypatch, capsys
):
    theirs_too = "def test_mine():\n    assert True\n"
    files = {
        "tests/test_agent.py": PYTEST["tests/test_agent.py"],
        "tests/test_evals_plus_plus.py": theirs_too,
    }
    work, path = rounded(files)
    capsys.readouterr()
    assert run_cli(monkeypatch, "keep", path, "break-acts-01", "--write") == 2
    assert "is there and is not a file of ours" in capsys.readouterr().err
    assert (work / "tests" / "test_evals_plus_plus.py").read_text() == theirs_too


def test_a_later_round_appends_to_our_file_and_skips_what_is_already_in(
    rounded, tmp_path, monkeypatch, capsys
):
    work, path = rounded({"tests/test_agent.py": PYTEST["tests/test_agent.py"]})
    assert run_cli(monkeypatch, "keep", path, "break-acts-01", "--write") == 0
    ours = work / "tests" / "test_evals_plus_plus.py"
    first = ours.read_text()
    capsys.readouterr()

    assert run_cli(monkeypatch, "keep", path, "break-acts-01", "break-card-01") == 0

    out = capsys.readouterr().out.splitlines()
    assert out[0] == "Already in tests/test_evals_plus_plus.py and evals/cases/: break-acts-01."
    assert out[1] == "Evals++ · keep · 1 for pytest and evals/cases/ · nothing written yet"
    assert out[2:4] == [
        "--- a/tests/test_evals_plus_plus.py",
        "+++ b/tests/test_evals_plus_plus.py",
    ]
    assert not [line for line in out[4:-1] if line.startswith("-") and line != "--- /dev/null"]
    assert run_cli(monkeypatch, "keep", path, "break-acts-01", "break-card-01", "--write") == 0
    now = ours.read_text()
    assert now.startswith(first) and now.count("def _digits(") == 1
    assert [t.name for t in known_failure_tests(now)] == [
        "test_break_acts_01",
        "test_break_card_01",
    ]
    capsys.readouterr()
    assert run_cli(monkeypatch, "keep", path, "break-acts-01", "--write") == 0
    assert capsys.readouterr().out.splitlines()[-2:] == [
        "Nothing new to write.",
        "Evals++ sent nothing.",
    ]


def test_a_symlink_in_our_files_place_is_refused(rounded, tmp_path, monkeypatch, capsys):
    work, path = rounded({"tests/test_agent.py": PYTEST["tests/test_agent.py"]})
    target = tmp_path / "elsewhere.py"
    target.write_text('"""Evals++ known failures"""\n')
    (work / "tests" / "test_evals_plus_plus.py").symlink_to(target)
    capsys.readouterr()
    assert run_cli(monkeypatch, "keep", path, "break-acts-01", "--write") == 2
    assert "is not a plain file" in capsys.readouterr().err
    assert target.read_text() == '"""Evals++ known failures"""\n'


def test_the_skill_shows_the_diff_before_the_keep_question_and_writes_on_its_yes():
    from test_plugin import SKILLS, section, split_skill

    for skill in SKILLS:
        brk = section(split_skill(skill)[1], "Break")
        drafts = "keep .evals-plus-plus/drafts/round-<r>.json"
        order = [
            brk.index("`Kept failures go in <file> and evals/cases/`"),
            brk.index(f"{drafts} <the name of each break shown, in number order>`"),
            brk.index("header `Keep?`"),
            brk.index(f"{drafts} <the name of each kept break, in number order> --write`"),
            brk.index("remove-drafts .evals-plus-plus/drafts/round-<r>.json`"),
        ]
        assert order == sorted(order)
        assert "It writes nothing: it prints the diff both places would get" in brk
        assert "inside a `diff` fence" in brk and "The diff above shows each one." in brk
        assert "changes no file of theirs" in brk
        # promptfoo has no mark: it is said once, and its kept cases are tests, not known failures.
        assert "for a promptfoo file say `as tests in <file>` in place of `as known failures" in brk
        assert (
            "`The diff above shows each one. Once you add them to your config, promptfoo shows "
            "each red while it fails.`"
        ) in brk
        # Both places, in the keep question, the save and the end of the round.
        assert "as known failures in <file> and as cases in evals/cases/" in brk
        assert "into both places the diff showed" in brk
        assert "`In your suite → <the command after Run them in your suite:>`" in brk
        assert "the Saved block names `<file>` and `evals/cases/` in place of `evals/cases/`" in brk


def test_a_later_round_with_another_input_under_the_same_name_takes_the_next_number(
    rounded, tmp_path, monkeypatch, capsys
):
    work, path = rounded({"tests/test_agent.py": PYTEST["tests/test_agent.py"]})
    assert run_cli(monkeypatch, "keep", path, "break-fact-01", "--write") == 0
    # Round 2 numbers its drafts from 01 again, with another input.
    later = {"break-fact-01": dict(FACT, input="Where is my order 1088?")}
    later["break-fact-01"]["checks"] = [{"type": "contains", "value": "1088"}]
    second = write_drafts(work, later, "round-2.json")
    assert run_cli(monkeypatch, "run", "--exit-zero", "--cases", second) == 0
    capsys.readouterr()

    assert run_cli(monkeypatch, "keep", second, "break-fact-01", "--write") == 0

    assert "saved 1 known failure" in capsys.readouterr().out
    assert saved_cases(work) == {"break-fact-01": FACT, "break-fact-02": later["break-fact-01"]}
    tests = known_failure_tests((work / "tests" / "test_evals_plus_plus.py").read_text())
    assert [t.name for t in tests] == ["test_break_fact_01", "test_break_fact_02"]
    assert "text = 'Where is my order 1088?'" in ast.unparse(tests[1])


def test_a_case_kept_by_hand_in_evals_cases_is_not_saved_twice(
    rounded, tmp_path, monkeypatch, capsys
):
    work, path = rounded({"tests/test_agent.py": PYTEST["tests/test_agent.py"]})
    (work / "evals" / "cases" / "break-acts-01.json").write_text(json.dumps(ACTS))
    capsys.readouterr()

    assert run_cli(monkeypatch, "keep", path, "break-acts-01", "--write") == 0

    out = capsys.readouterr().out.splitlines()
    assert out[0] == "Evals++ · keep · saved 1 known failure in tests/test_evals_plus_plus.py"
    assert "saved as cases" not in " ".join(out)
    assert saved_cases(work) == {"break-acts-01": ACTS}


@pytest.mark.parametrize("evals", ["file", "link"])
def test_an_evals_cases_that_is_not_a_plain_folder_is_refused(
    rounded, tmp_path, monkeypatch, capsys, evals
):
    work, path = rounded({"tests/test_agent.py": PYTEST["tests/test_agent.py"]})
    shutil.rmtree(work / "evals")
    if evals == "file":
        (work / "evals").write_text("not a folder\n")
    else:
        (tmp_path / "elsewhere").mkdir()
        (work / "evals").symlink_to(tmp_path / "elsewhere")
    before = tree(work)
    capsys.readouterr()

    assert run_cli(monkeypatch, "keep", path, "break-acts-01", "--write") == 2

    assert "evals is not a plain folder. Nothing was written." in capsys.readouterr().err
    assert tree(work) == before and not list((tmp_path / "elsewhere").glob("**/*"))


@pytest.mark.parametrize(
    ("config", "text", "said"),
    [
        (
            "promptfooconfig.yaml",
            "providers: [x]\ntests: file://tests.yaml\n",
            [
                "To run them, make tests: in promptfooconfig.yaml a list that holds both:",
                "  tests:",
                "    - file://tests.yaml",
                "    - file://evals-plus-plus.tests.yaml",
            ],
        ),
        (
            "promptfooconfig.yaml",
            "prompts: ['{{q}}']\nproviders: [x]\n",
            [
                "To run them, add these lines to promptfooconfig.yaml:",
                "  tests:",
                "    - file://evals-plus-plus.tests.yaml",
            ],
        ),
        (
            "promptfooconfig.json",
            '{"providers": ["x"], "tests": [{"vars": {"q": "a"}}]}\n',
            [
                'To run them, add "file://evals-plus-plus.tests.yaml" to the tests list in '
                "promptfooconfig.json."
            ],
        ),
        (
            "promptfooconfig.js",
            "module.exports = { tests: [{ vars: { q: 'a' } }] };\n",
            [
                "To run them, add 'file://evals-plus-plus.tests.yaml' to tests in "
                "promptfooconfig.js."
            ],
        ),
    ],
    ids=["yaml-one-string", "yaml-no-tests", "json", "js"],
)
def test_the_line_to_add_fits_the_shape_of_their_promptfoo_config(
    rounded, tmp_path, monkeypatch, capsys, config, text, said
):
    work, path = rounded({config: text})
    if config.endswith(".yaml") and "tests:" in text:
        (work / "tests.yaml").write_text("- vars: {q: a}\n")
    capsys.readouterr()

    assert run_cli(monkeypatch, "keep", path, "break-acts-01", "--write") == 0

    out = capsys.readouterr().out.splitlines()
    start = out.index(f"promptfoo has no known-failure mark, so {config} is left as it is.") + 1
    assert out[start : start + len(said)] == said
    assert (work / config).read_text() == text
    (case,) = loads_as_yaml((work / "evals-plus-plus.tests.yaml").read_text())
    assert list(case["vars"]) == ["q"]
    if config.endswith(".yaml") and "tests:" in text:
        # Added as the line says, their config reads both files.
        both = text.replace("tests: file://tests.yaml\n", "tests:\n" + "\n".join(said[2:]) + "\n")
        assert yamlish.load(both)["tests"] == [
            "file://tests.yaml",
            "file://evals-plus-plus.tests.yaml",
        ]


def test_the_kept_file_says_only_a_tool_with_a_mock_stays_mocked():
    head = " ".join(theirs.PY_HEAD.split())
    assert "with its mocks, so each tool with a mock stays mocked." in head
    assert "a tool that changes something stays mocked" not in head


@pytest.mark.parametrize(
    ("doc", "title"),
    [
        ("README.md", "What it does to your code and your data"),
        ("SECURITY.md", "What Evals++ keeps, runs and sends"),
    ],
)
def test_each_inventory_lists_the_file_keep_writes_beside_their_tests(doc, title):
    text = (Path(__file__).resolve().parent.parent / doc).read_text()
    part = text.split(f"\n## {title}\n", 1)[1].split("\n## ", 1)[0]
    part = " ".join(part.split())
    for name in suites.OURS.values():
        assert f"`{name}`" in part, name
    assert "each run of your suite calls your agent once for each kept case" in part
    assert "a tool with a mock gets its mock" in part and "a tool with none runs for real" in part
