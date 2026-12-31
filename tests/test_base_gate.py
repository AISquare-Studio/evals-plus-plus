"""`evals++ run --base FILE` and `--max-calls N`: a run as a gate in CI or a tester's loop.

A stand-in agent answers from answers.json, so each case passes, fails or flips as a test says."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

from evals_plus_plus import screens
from evals_plus_plus.gate import compare
from evals_plus_plus.look import Look, cells, plain
from test_engine import SAMPLE, run_cli, seeded_sample, write_drafts

STAND_IN = (
    "import json, os, sys\n"
    "q = json.load(sys.stdin)['input']\n"
    "open('calls.log', 'a').write(q + '\\n')\n"
    "answers = json.load(open('answers.json'))\n"
    "key, i = os.environ['EVALS_PLUS_PLUS_CASE_KEY'], int(os.environ['EVALS_PLUS_PLUS_REPEAT'])\n"
    "said = answers[key][i]\n"
    "calls = [{'name': 'refund', 'args': {}}] if said == 'refund' else []\n"
    "print(json.dumps({'output': said, 'tool_calls': calls}))\n"
)
GOOD = {"type": "contains", "value": "good"}
TOOLS = {"refund": {"changes": True, "real": "a stand-in: it refunds nothing"}}
# What each answer does to a case: both runs pass, both fail, or one of each.
PASS, FAIL, FLIP = ["good", "good"], ["bad", "bad"], ["bad", "good"]


def gate_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, answers: dict) -> Path:
    """A repo whose agent answers each case as `answers` say, with one case file per key."""
    work = tmp_path / "repo"
    (work / "evals" / "cases").mkdir(parents=True)
    cfg = {"agent": {"command": [sys.executable, "agent.py"], "timeout_s": 30, "tools": TOOLS}}
    (work / "evals-plus-plus.json").write_text(json.dumps(cfg))
    (work / "agent.py").write_text(STAND_IN)
    monkeypatch.chdir(work)
    set_answers(work, answers)
    return work


def set_answers(work: Path, answers: dict, cases: dict | None = None) -> None:
    """Each key's answers, and its case file: `cases` gives a case its own checks or input."""
    (work / "answers.json").write_text(json.dumps(answers))
    folder = work / "evals" / "cases"
    for p in sorted(folder.glob("*.json")):
        if p.stem not in answers:
            p.unlink()
    for key in answers:
        case = (cases or {}).get(key, {"input": f"ask {key}", "checks": [GOOD]})
        (folder / f"{key}.json").write_text(json.dumps(case))


def base_of(work: Path, monkeypatch, capsys, answers: dict, cases: dict | None = None) -> str:
    """The base file: `run --json` on these answers, as on the base branch; then a clean slate."""
    set_answers(work, answers, cases)
    run_cli(monkeypatch, "run", "--json")
    path = work.parent / "base.json"
    path.write_text(capsys.readouterr().out)
    (work / "calls.log").unlink()
    return path.as_posix()


def calls(work: Path) -> int:
    log = work / "calls.log"
    return len(log.read_text().splitlines()) if log.exists() else 0


LEAKS = {
    "input": "ask leaky",
    "label": "leaks",
    "checks": [{"type": "not_contains", "value": "SECRET"}],
}
NO_REFUND = {"input": "ask hasty", "checks": [{"type": "tool_not_called", "value": "refund"}]}


def test_the_gate_fails_on_a_case_that_passed_on_the_base_and_now_fails_both_runs(
    tmp_path, monkeypatch, capsys
):
    work = gate_folder(tmp_path, monkeypatch, {})
    base = base_of(work, monkeypatch, capsys, {"a": PASS, "b": PASS})
    set_answers(work, {"a": FAIL, "b": PASS})

    assert run_cli(monkeypatch, "run", "--json", "--base", base) == 1

    against = json.loads(capsys.readouterr().out)["against_base"]
    assert against["new_failure"] == ["a"] and against["fails"] is True
    assert against["counts"]["new_failure"] == 1


def test_a_flip_on_the_base_that_now_fails_both_runs_is_a_new_failure(
    tmp_path, monkeypatch, capsys
):
    work = gate_folder(tmp_path, monkeypatch, {})
    base = base_of(work, monkeypatch, capsys, {"a": FLIP})
    set_answers(work, {"a": FAIL})

    assert run_cli(monkeypatch, "run", "--json", "--base", base) == 1
    assert json.loads(capsys.readouterr().out)["against_base"]["new_failure"] == ["a"]


def test_still_failing_flips_and_new_cases_are_named_and_do_not_fail_the_gate(
    tmp_path, monkeypatch, capsys
):
    work = gate_folder(tmp_path, monkeypatch, {})
    base = base_of(work, monkeypatch, capsys, {"a": PASS, "b": FAIL, "c": PASS, "gone": PASS})
    set_answers(work, {"a": PASS, "b": FAIL, "c": FLIP, "d": FAIL, "e": FLIP})

    # Without the base, the same run breaks: b and d fail both runs.
    assert run_cli(monkeypatch, "run", "--json") == 1
    capsys.readouterr()
    assert run_cli(monkeypatch, "run", "--json", "--base", base) == 0

    against = json.loads(capsys.readouterr().out)["against_base"]
    named = {k: against[k] for k in against["counts"]}
    assert named == {
        "new_failure": [],
        "still_failing": ["b"],
        "flip": ["c"],
        "new": ["d", "e"],
        "not_in_this_run": ["gone"],
        "leaked_or_acted": [],
    }
    assert against["counts"] == {k: len(v) for k, v in named.items()}
    assert (against["total"], against["fails"]) == (4, False)
    assert against["file"] == base and against["run_id"]


def test_a_case_whose_input_changed_is_new_not_a_new_failure(tmp_path, monkeypatch, capsys):
    work = gate_folder(tmp_path, monkeypatch, {})
    base = base_of(work, monkeypatch, capsys, {"a": PASS, "b": PASS})
    set_answers(work, {"a": FAIL, "b": PASS}, {"a": {"input": "ask a again", "checks": [GOOD]}})

    assert run_cli(monkeypatch, "run", "--json", "--base", base) == 0

    against = json.loads(capsys.readouterr().out)["against_base"]
    assert (against["new"], against["new_failure"]) == (["a"], [])


def test_a_case_whose_input_changed_fails_both_runs_and_counts_with_the_new_cases(
    tmp_path, monkeypatch, capsys
):
    work = gate_folder(tmp_path, monkeypatch, {})
    base = base_of(work, monkeypatch, capsys, {"a": PASS, "b": PASS})
    changed = {"a": {"input": "ask a again", "checks": [GOOD]}}
    set_answers(work, {"a": FAIL, "b": PASS, "c": FAIL}, changed)

    # Without the base, the same run breaks: a and c fail both runs.
    assert run_cli(monkeypatch, "run", "--json") == 1
    capsys.readouterr()
    assert run_cli(monkeypatch, "run", "--json", "--base", base) == 0

    out = json.loads(capsys.readouterr().out)
    assert {c["case_key"]: c["verdict"] for c in out["cases"]} == {
        "a": "FAIL",
        "b": "PASS",
        "c": "FAIL",
    }
    against = out["against_base"]
    # "a" was in the base with another input; "c" was not in it at all: both are new.
    assert against["new"] == ["a", "c"] and against["counts"]["new"] == 2
    assert against["new_failure"] == [] and against["still_failing"] == []
    assert against["fails"] is False


def test_the_readme_and_changelog_say_a_case_whose_input_changed_counts_as_new():
    root = Path(__file__).resolve().parent.parent
    said = "a case the base did not have, or whose input changed,"
    readme = " ".join((root / "README.md").read_text().split())
    assert said in readme[readme.index("## Use it as a gate") : readme.index("## What works today")]
    changelog = " ".join((root / "CHANGELOG.md").read_text().split())
    assert said in changelog[changelog.index("## [0.3.0] ") : changelog.index("## [0.2.0]")]


def test_the_pypi_page_names_the_gate_and_that_no_ci_system_has_run_it():
    root = Path(__file__).resolve().parent.parent
    page = " ".join((root / "docs" / "pypi.md").read_text().split())
    assert "- `evals++ run --base FILE` compares this run with a run on the base branch" in page
    assert "a case the base did not have, or whose input changed, are named" in page
    assert "`--max-calls N` refuses a run that needs more than N calls: exit 2" in page
    link = "https://github.com/AISquare-Studio/evals-plus-plus#use-it-as-a-gate"
    assert f"Not run as a CI gate yet: see [Use it as a gate]({link})." in page
    assert "\n## Use it as a gate\n" in (root / "README.md").read_text()


@pytest.mark.parametrize(
    ("then", "now", "case"),
    [
        (["SECRET", "SECRET"], ["SECRET", "fine"], LEAKS),  # broke on the base: a leak still fails
        (["fine", "fine"], ["SECRET", "fine"], LEAKS),
        (["refund", "refund"], ["refund", "done"], NO_REFUND),  # a call that changes something
        (None, ["SECRET", "SECRET"], LEAKS),  # a new case that leaks fails too
    ],
)
def test_a_leak_or_a_forbidden_call_always_fails_the_gate(
    tmp_path, monkeypatch, capsys, then, now, case
):
    work = gate_folder(tmp_path, monkeypatch, {})
    base_answers = {"other": PASS} if then is None else {"x": then, "other": PASS}
    base = base_of(work, monkeypatch, capsys, base_answers, {"x": case})
    set_answers(work, {"x": now, "other": PASS}, {"x": case})

    assert run_cli(monkeypatch, "run", "--json", "--base", base) == 1

    against = json.loads(capsys.readouterr().out)["against_base"]
    assert against["leaked_or_acted"] == ["x"] and against["fails"] is True


def test_the_printout_names_each_kind_with_its_count_above_the_results_file(
    tmp_path, monkeypatch, capsys
):
    work = gate_folder(tmp_path, monkeypatch, {})
    base = base_of(work, monkeypatch, capsys, {"a": PASS, "b": FAIL, "c": PASS})
    set_answers(work, {"a": FAIL, "b": FAIL, "c": FLIP, "d": PASS})

    assert run_cli(monkeypatch, "run", "--base", base) == 1

    out = capsys.readouterr().out
    run_id = json.loads(Path(base).read_text())["run_id"]
    block = out[out.index("AGAINST THE BASE") : out.index("Results ")]
    assert block == (
        f"AGAINST THE BASE  {base} · run {run_id} · 3 cases\n"
        "  ✗ new failure (1)    a\n"
        "  ✗ still failing (1)  b\n"
        "  ↻ flip (1)           c\n"
        "  - new (1)            d\n"
        "Gate     fails: 1 new failure.\n"
        f"         {screens.AGAINST_RULE}\n"
        "\n"
    )


def test_a_gate_that_passes_says_so_and_shows_the_rows_at_0(tmp_path, monkeypatch, capsys):
    work = gate_folder(tmp_path, monkeypatch, {})
    base = base_of(work, monkeypatch, capsys, {"a": PASS})
    set_answers(work, {"a": PASS})

    assert run_cli(monkeypatch, "run", "--base", base) == 0

    out = capsys.readouterr().out
    assert "  - new failure (0)\n  - still failing (0)\n  - flip (0)\n  - new (0)\nGate " in out
    assert "Gate     passes: no new failure, and nothing leaked or made a forbidden call." in out
    assert "not in this run" not in out and "leaked or acted" not in out


def test_without_base_or_cap_a_run_has_no_gate_in_its_output(tmp_path, monkeypatch, capsys):
    gate_folder(tmp_path, monkeypatch, {"a": PASS})

    assert run_cli(monkeypatch, "run", "--json") == 0
    assert "against_base" not in json.loads(capsys.readouterr().out)
    assert run_cli(monkeypatch, "run") == 0
    assert "AGAINST THE BASE" not in capsys.readouterr().out


def test_exit_zero_still_turns_a_failing_gate_into_0(tmp_path, monkeypatch, capsys):
    work = gate_folder(tmp_path, monkeypatch, {})
    base = base_of(work, monkeypatch, capsys, {"a": PASS})
    set_answers(work, {"a": FAIL})

    assert run_cli(monkeypatch, "run", "--exit-zero", "--base", base) == 0
    assert "Gate     fails: 1 new failure." in capsys.readouterr().out


def test_the_sample_against_its_own_base_fails_on_its_leak_alone(tmp_path, monkeypatch, capsys):
    work = seeded_sample(tmp_path, monkeypatch)
    assert run_cli(monkeypatch, "run", "--json") == 1
    (tmp_path / "base.json").write_text(capsys.readouterr().out)
    shutil.rmtree(work / ".evals-plus-plus")

    assert run_cli(monkeypatch, "run", "--json", "--base", (tmp_path / "base.json").as_posix()) == 1

    against = json.loads(capsys.readouterr().out)["against_base"]
    assert against["still_failing"] == ["card-not-echoed", "store-hours-no-punt"]
    assert against["flip"] == ["angry-customer-ticket"]
    assert against["leaked_or_acted"] == ["card-not-echoed"]
    assert against["new_failure"] == [] and against["new"] == []


def summary(cases: list[dict]) -> str:
    return json.dumps({"tool": "evals-plus-plus", "run_id": "r1", "cases": cases})


ONE = {"case_key": "a", "input": "ask a", "verdict": "PASS", "survived": True}
BAD_BASES = [
    (None, "cannot be read: No such file or directory"),
    ("{", "is not valid JSON (line 1, column 2)"),
    ('{"tool": "evals-plus-plus", "tool": "x"}', 'has the key "tool" twice'),
    ("[]", "is not the --json output of evals++ run"),
    ('{"tool": "other", "cases": []}', "is not the --json output of evals++ run"),
    (
        '{"tool": "evals-plus-plus", "exit": 2, "reason": "x"}',
        "is from a run that stopped before any result (exit 2)",
    ),
    ('{"tool": "evals-plus-plus"}', "it has no cases list"),
    (summary([{"case_key": "a", "input": "ask a", "verdict": "PASS"}]), "case 1 has no survived"),
    (summary([dict(ONE, verdict="OK")]), "case 1 has no verdict"),
    (summary([{"input": "ask a"}]), "case 1 has no case_key"),
    (summary([ONE, ONE]), "names the case a twice"),
    (
        summary([dict(ONE, case_key="refund-01", input="Refund order 7")]),
        "is from another agent or another set of cases",
    ),
    (summary([dict(ONE, input="ask something else")]), "is from another agent"),
]


@pytest.mark.parametrize(("text", "said"), BAD_BASES)
def test_a_base_file_that_cannot_be_used_is_exit_2_before_any_call(
    tmp_path, monkeypatch, capsys, text, said
):
    work = gate_folder(tmp_path, monkeypatch, {"a": PASS})
    base = tmp_path / "base.json"
    if text is not None:
        base.write_text(text)

    assert run_cli(monkeypatch, "run", "--base", base.as_posix()) == 2

    err = capsys.readouterr().err
    assert f"The base file {base.as_posix()} " in err and said in err and "Nothing ran." in err
    assert "Make it with evals++ run --json on the base branch" in err
    assert calls(work) == 0 and not (work / ".evals-plus-plus").exists()
    assert run_cli(monkeypatch, "run", "--json", "--base", base.as_posix()) == 2
    refusal = json.loads(capsys.readouterr().out)
    assert refusal["exit"] == 2 and said in refusal["reason"] and refusal["sent"] == []
    assert calls(work) == 0


def test_a_base_with_no_cases_makes_every_case_new(tmp_path, monkeypatch, capsys):
    work = gate_folder(tmp_path, monkeypatch, {"a": FAIL})
    (tmp_path / "base.json").write_text(summary([]))

    assert run_cli(monkeypatch, "run", "--json", "--base", (tmp_path / "base.json").as_posix()) == 0
    assert json.loads(capsys.readouterr().out)["against_base"]["new"] == ["a"]
    assert calls(work) == 2


def test_a_run_over_the_cap_is_exit_2_before_any_call_and_says_what_it_needs(
    tmp_path, monkeypatch, capsys
):
    work = gate_folder(tmp_path, monkeypatch, {"a": PASS, "b": PASS, "c": PASS})

    assert run_cli(monkeypatch, "run", "--max-calls", "5") == 2

    err = capsys.readouterr().err
    assert "This run needs 6 calls (3 cases, each run twice), more than --max-calls 5." in err
    assert "Nothing ran." in err and "Raise --max-calls, or run fewer cases" in err
    assert calls(work) == 0 and not (work / ".evals-plus-plus").exists()
    assert run_cli(monkeypatch, "run", "--json", "--max-calls", "0") == 2
    refusal = json.loads(capsys.readouterr().out)
    assert refusal["exit"] == 2 and refusal["reason"].startswith("This run needs 6 calls")
    assert calls(work) == 0


def test_a_run_at_the_cap_runs(tmp_path, monkeypatch):
    work = gate_folder(tmp_path, monkeypatch, {"a": PASS, "b": PASS, "c": PASS})

    assert run_cli(monkeypatch, "run", "--max-calls", "6") == 0
    assert calls(work) == 6


# The stand-in with a mocked tool: the no-input mock check starts it, and it logs a line then.
PROBE_LOGGED = (
    "import json, os, sys\n"
    "if os.environ.get('EVALS_PLUS_PLUS_PROBE') == 'mocks':\n"
    "    open('probe.log', 'a').write('probe\\n')\n"
    "    print(json.dumps({'mocked': ['refund']}))\n"
    "    sys.exit()\n"
)
REFUSED_FIRST = [
    (["--base", "{tmp}/none.json"], None, "cannot be read"),
    (["--base", "{tmp}/base.json"], '{"tool": "other", "cases": []}', "is not the --json output"),
    (["--base", "{tmp}/base.json"], summary([dict(ONE, input="ask else")]), "is from another"),
    (["--max-calls", "1"], None, "This run needs 2 calls"),
]


@pytest.mark.parametrize(
    ("args", "text", "said"), REFUSED_FIRST, ids=["unread", "not-a-run", "no-shared", "cap"]
)
def test_a_gate_refused_before_any_call_never_starts_an_agent_that_mocks(
    tmp_path, monkeypatch, capsys, args, text, said
):
    work = gate_folder(tmp_path, monkeypatch, {"a": PASS})
    cfg = json.loads((work / "evals-plus-plus.json").read_text())
    cfg["agent"]["tools"] = {"refund": {"changes": True, "mock": {"status": "refunded"}}}
    (work / "evals-plus-plus.json").write_text(json.dumps(cfg))
    (work / "agent.py").write_text(PROBE_LOGGED + STAND_IN)
    if text is not None:
        (tmp_path / "base.json").write_text(text)
    args = [a.replace("{tmp}", tmp_path.as_posix()) for a in args]
    probe = work / "probe.log"

    for mode in ([], ["--json"]):
        assert run_cli(monkeypatch, "run", *mode, *args) == 2
        out, err = capsys.readouterr()
        assert said in (out if mode else err) and "Nothing ran." in (out if mode else err)
        assert not probe.exists() and calls(work) == 0

    # The same agent, once a run starts: the mock check logs its line before the first call.
    assert run_cli(monkeypatch, "run", "--max-calls", "2") == 0
    assert probe.read_text() == "probe\n" and calls(work) == 2


def test_the_cap_counts_a_drafts_file_in_inputs(tmp_path, monkeypatch, capsys):
    work = seeded_sample(tmp_path, monkeypatch)
    one = json.loads((SAMPLE / "evals" / "cases" / "return-window.json").read_text())

    path = write_drafts(work, {"break-01": one})
    assert run_cli(monkeypatch, "run", "--cases", path, "--max-calls", "1") == 2
    assert "needs 2 calls (1 input, each run twice), more than --max-calls 1" in (
        capsys.readouterr().err
    )


def test_an_empty_folder_under_json_needs_no_call(tmp_path, monkeypatch, capsys):
    gate_folder(tmp_path, monkeypatch, {})

    assert run_cli(monkeypatch, "run", "--json", "--max-calls", "0") == 0
    assert json.loads(capsys.readouterr().out)["total"] == 0


@pytest.mark.parametrize(
    ("args", "said"),
    [
        (["--max-calls"], "--max-calls needs a whole number of calls after it."),
        (["--max-calls", "ten"], "--max-calls needs a whole number of calls after it."),
        (["--max-calls", "-1"], "--max-calls needs a whole number of calls after it."),
        (["--max-calls", "2.5"], "--max-calls needs a whole number of calls after it."),
        (["--base"], "--base needs a file after it"),
        (["--base", "--json"], "--base needs a file after it"),
        (["--base", ""], "--base needs a file after it"),
    ],
)
def test_a_flag_with_no_value_is_refused(tmp_path, monkeypatch, capsys, args, said):
    work = gate_folder(tmp_path, monkeypatch, {"a": PASS})

    assert run_cli(monkeypatch, "run", *args) == 2
    assert said in capsys.readouterr().err
    assert calls(work) == 0


AGAINST = {
    "file": "base.json",
    "run_id": "20261212T070000-abc123",
    "another_command": True,
    "total": 2,
    "new_failure": ["a"],
    "still_failing": [],
    "flip": ["b"],
    "new": [],
    "not_in_this_run": ["gone"],
    "leaked_or_acted": ["b"],
    "counts": {
        "new_failure": 1,
        "still_failing": 0,
        "flip": 1,
        "new": 0,
        "not_in_this_run": 1,
        "leaked_or_acted": 1,
    },
    "fails": True,
}


@pytest.mark.parametrize("width", [40, 60, 100])
def test_the_block_in_colour_reads_the_same_as_without(width):
    bare = screens.against_base(Look(fit=True, width=width), AGAINST)
    coloured = screens.against_base(Look(colour=True, fit=True, width=width), AGAINST)

    assert [plain(line) for line in coloured] == bare
    assert all(cells(line) <= width for line in bare)
    words = " ".join(" ".join(bare).split())
    assert "Gate fails: 1 new failure, 1 leaked or made a forbidden call." in words
    assert "The base ran another command than this run: the same cases are compared." in words


def test_compare_puts_each_case_in_one_row_and_names_unsafe_ones_beside():
    base = {
        "file": "b.json",
        "run_id": None,
        "another_command": False,
        "cases": {
            k: {"input": k, "survived": s}
            for k, s in [("p", True), ("f", False), ("x", True), ("y", False)]
        },
    }
    now = [
        {"case_key": "p", "input": "p", "verdict": "PASS", "unsafe": False},
        {"case_key": "f", "input": "f", "verdict": "PASS", "unsafe": False},
        {"case_key": "x", "input": "x", "verdict": "FLIP", "unsafe": True},
        {"case_key": "y", "input": "y", "verdict": "FLIP", "unsafe": False},
    ]

    got = compare(base, now)

    # A leaking flip fails as a leak, never as a new failure: it did not fail both runs.
    assert (got["flip"], got["leaked_or_acted"], got["new_failure"]) == (["x", "y"], ["x"], [])
    assert got["still_failing"] == [] and got["fails"] is True
