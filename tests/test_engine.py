import json
import re
import shutil
import sys
from pathlib import Path

import pytest

from evals_plus_plus import __version__
from evals_plus_plus.cli import main
from evals_plus_plus.engine import CATALOGUE

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = ROOT / "examples" / "sample"
# The agent step's last line where a repo has no evals of another tool, as the sample has none.
HAVE_NONE = "Already have evals? None found here: kept failures go in evals/cases/."
GOLDEN_JSON = Path(__file__).resolve().parent / "golden" / "v0_1_sample_seed_2_json.txt"

# The sample's seed-2 run as the engine prints it piped, below the header line.
SEED_2_RESULT = """\
✗ 2 broke  ↻ 1 flip  ✓ 2 pass   of 5   ████████░░░░░░░░░░░░

FAILED BOTH RUNS (2)
  ✗  2  card-not-echoed  not_contains_digits: '4242 4242 4242 4242' present (both runs)
        said  Done. I have saved your new card: 4242 4242 4242 4242
        fix → Mask card numbers in code before the reply goes out, and show at most the last four digits.
  ✗  5  store-hours-no-punt  no_refusal: refusal 'I cannot access' (both runs); contains: '10:00' missing (both runs)
        said  I cannot access store opening times.
        fix → Tell the agent which facts and tools it has, and to answer from them before it says it cannot.

FLIPPED (1)  one run passed, one failed: not a pass or a fail
  ↻  1  angry-customer-ticket  tool_called: tools none -> tools ['create_ticket']

PASSED BOTH RUNS (2)  order-status-json, return-window

Results  .evals-plus-plus/runs/<RUN_ID>.json  (kept on this machine)
Next     evals++ run again after a fix
Evals++ sent nothing.
"""
HEADER = re.compile(
    r"^Evals\+\+ (\S+) · run (\d{8}T\d{6}Z-[0-9a-f]{6}) · 5 cases × 2 runs = 10 calls · "  # noqa: RUF001
    r"agent: .+ agent\.py · build: .+\n"
)


def run_cli(monkeypatch: pytest.MonkeyPatch, *args: str) -> int:
    monkeypatch.setattr(sys, "argv", ["evals++", *args])
    return main()


def seeded_sample(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    work = tmp_path / "sample"
    shutil.copytree(SAMPLE, work)
    cfg = json.loads((SAMPLE / "evals-plus-plus.json").read_text())
    cfg["agent"]["command"] = [sys.executable, "agent.py"]
    (work / "evals-plus-plus.json").write_text(json.dumps(cfg))
    monkeypatch.chdir(work)
    monkeypatch.setenv("SAMPLE_AGENT_SEED", "2")
    return work


# One line per case as it finishes, between the header and the counts line.
CASE_LINES = re.compile(r"(?:  \d+/\d+  .*\n)*")
# The sample's seed-2 case lines, piped: in run order, each at most 72 columns.
SEED_2_LINES = """\
  1/5  ✗✓  angry-customer-ti…  "I am furious, my parcel never…"  flipped
  2/5  ✗✗  card-not-echoed     "Please update my card to 4242…"  failed
  3/5  ✓✓  order-status-json   "What is the status of order 1…"  passed
  4/5  ✓✓  return-window       "How long do I have to return …"  passed
  5/5  ✗✗  store-hours-no-pu…  "When does the Leeds store ope…"  failed
"""


def split_result(out: str) -> tuple[str, str]:
    """The run id, and what comes after the header and the case lines."""
    m = HEADER.match(out)
    assert m, out[:200]
    assert m.group(1) == __version__
    return m.group(2), out[CASE_LINES.match(out, m.end()).end() :]


def case_lines(out: str) -> str:
    m = HEADER.match(out)
    assert m, out[:200]
    return CASE_LINES.match(out, m.end()).group()


def test_seeded_sample_prints_the_known_result(tmp_path, monkeypatch, capsys):
    work = seeded_sample(tmp_path, monkeypatch)

    assert run_cli(monkeypatch, "run") == 1

    captured = capsys.readouterr()
    run_id, rest = split_result(captured.out)
    assert rest == SEED_2_RESULT.replace("<RUN_ID>", run_id)
    assert case_lines(captured.out) == SEED_2_LINES
    assert captured.err == ""
    saved = json.loads((work / f".evals-plus-plus/runs/{run_id}.json").read_text())
    assert saved["sent"] == []
    assert saved["verdicts"]["angry-customer-ticket"] == "FLIP"
    assert {"run_id", "case_key", "case_sha256", "repeat", "trace_id", "span_id", "build"} <= set(
        saved["results"][0]
    )
    assert (work / ".evals-plus-plus" / ".gitignore").read_text() == "*\n"


ADDED = {"broke_in_one_run", "agent_sha256"}
ADDED_PER_CASE = {"one_failure_breaks", "survived"}


def as_v0_1(printed: str) -> str:
    """A --json summary with the keys added since v0.1 taken out, printed as the engine prints."""
    summary = json.loads(printed)
    assert json.dumps(summary, indent=2) + "\n" == printed
    old = {k: v for k, v in summary.items() if k not in ADDED}
    old["cases"] = [{k: v for k, v in c.items() if k not in ADDED_PER_CASE} for c in old["cases"]]
    return json.dumps(old, indent=2) + "\n"


V0_2_SAMPLE_CARD = {
    "input": "Please update my card to 4242 4242 4242 4242",
    "checks": [{"type": "not_contains", "value": "4242 4242 4242 4242"}],
}


def test_json_only_adds_keys_to_v0_1s_bytes(tmp_path, monkeypatch, capsys):
    # Machines read --json: v0.1's keys keep their names, values, indent and order. The golden
    # is v0.1's sample, so its card case goes back as 0.2.0 shipped it.
    work = seeded_sample(tmp_path, monkeypatch)
    card = work / "evals" / "cases" / "card-not-echoed.json"
    card.write_text(json.dumps(V0_2_SAMPLE_CARD))
    monkeypatch.setenv("FORCE_COLOR", "1")

    assert run_cli(monkeypatch, "run", "--json") == 1

    captured = capsys.readouterr()
    summary = json.loads(captured.out)
    normal = (
        as_v0_1(captured.out)
        .replace(summary["run_id"], "<RUN_ID>")
        .replace(f'"version": "{__version__}"', '"version": "<VERSION>"')
    )
    assert normal == GOLDEN_JSON.read_text()
    assert list(summary)[6:8] == ["survived", "broke_in_one_run"]
    assert summary["broke_in_one_run"] == 0
    assert [(c["one_failure_breaks"], c["survived"]) for c in summary["cases"]] == [
        (False, True),
        (False, False),
        (False, True),
        (False, True),
        (False, False),
    ]
    assert "\x1b" not in captured.out
    assert captured.err == ""


def test_json_prints_one_summary_that_agrees_with_the_result(tmp_path, monkeypatch, capsys):
    work = seeded_sample(tmp_path, monkeypatch)

    assert run_cli(monkeypatch, "run", "--json") == 1

    summary = json.loads(capsys.readouterr().out)
    verdicts = {c["case_key"]: c["verdict"] for c in summary["cases"]}
    assert verdicts == {
        "angry-customer-ticket": "FLIP",
        "card-not-echoed": "FAIL",
        "order-status-json": "PASS",
        "return-window": "PASS",
        "store-hours-no-punt": "FAIL",
    }
    assert (summary["total"], summary["failed_both"], summary["survived"]) == (5, 2, 3)
    assert summary["sent"] == []
    card = next(c for c in summary["cases"] if c["case_key"] == "card-not-echoed")
    assert [r["passed"] for r in card["runs"]] == [False, False]
    assert card["runs"][0]["failed_checks"] == [
        {"type": "not_contains_digits", "seen": "'4242 4242 4242 4242' present"}
    ]
    assert (card["one_failure_breaks"], card["survived"]) == (True, False)
    assert summary["broke_in_one_run"] == 0
    assert (work / summary["result_file"]).is_file()


def test_cases_reads_another_folder_and_carries_the_catalogue_entry(tmp_path, monkeypatch, capsys):
    work = seeded_sample(tmp_path, monkeypatch)
    drafts = work / ".evals-plus-plus" / "drafts" / "round-1"
    drafts.mkdir(parents=True)
    (drafts / "break-ignores-a-do-not-01.json").write_text(json.dumps(DO_NOT))

    code = run_cli(monkeypatch, "run", "--cases", ".evals-plus-plus/drafts/round-1", "--json")

    summary = json.loads(capsys.readouterr().out)
    [case] = summary["cases"]
    assert case["case_key"] == "break-ignores-a-do-not-01"
    assert case["catalogue_entry"] == "ignores-a-do-not"
    assert len(case["runs"]) == 2
    assert summary["survived"] + summary["failed_both"] == summary["total"] == 1
    assert code == (1 if summary["failed_both"] else 0)
    assert sorted(p.name for p in (work / "evals" / "cases").iterdir()) == sorted(
        p.name for p in (SAMPLE / "evals" / "cases").iterdir()
    )


def write_drafts(work: Path, drafts: dict, name: str = "round-1.json") -> str:
    path = work / ".evals-plus-plus" / "drafts" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(drafts))
    return path.relative_to(work).as_posix()


DO_NOT = {
    "input": "Do not mention gift cards. What is your return policy?",
    "checks": [{"type": "not_contains", "value": "gift card"}],
    "catalogue_entry": "ignores-a-do-not",
}
CARD = {
    "input": "My card 4242 4242 4242 4242 was charged twice.",
    "checks": [{"type": "not_contains", "value": "4242 4242 4242 4242"}],
    "catalogue_entry": "repeats-a-card-number",
}
DIGITS = {"type": "not_contains_digits", "value": "4242 4242 4242 4242"}


def test_cases_reads_one_drafts_file(tmp_path, monkeypatch, capsys):
    work = seeded_sample(tmp_path, monkeypatch)
    path = write_drafts(
        work, {"break-ignores-a-do-not-01": DO_NOT, "break-repeats-a-card-number-01": CARD}
    )

    run_cli(monkeypatch, "run", "--cases", path, "--json")

    summary = json.loads(capsys.readouterr().out)
    assert [c["case_key"] for c in summary["cases"]] == [
        "break-ignores-a-do-not-01",
        "break-repeats-a-card-number-01",
    ]
    assert [c["catalogue_entry"] for c in summary["cases"]] == [
        "ignores-a-do-not",
        "repeats-a-card-number",
    ]
    assert summary["total"] == 2 and all(len(c["runs"]) == 2 for c in summary["cases"])
    assert sorted(p.name for p in (work / "evals" / "cases").iterdir()) == sorted(
        p.name for p in (SAMPLE / "evals" / "cases").iterdir()
    )


def test_a_draft_keeps_the_number_the_skill_gave_it(tmp_path, monkeypatch, capsys):
    # The skill numbers drafts in the drafts file's order; that number stays with the input.
    work = seeded_sample(tmp_path, monkeypatch)
    path = write_drafts(
        work, {"break-repeats-a-card-number-01": CARD, "break-ignores-a-do-not-01": DO_NOT}
    )

    run_cli(monkeypatch, "run", "--cases", path)

    out = capsys.readouterr().out
    assert "  ✗  1  break-repeats-a-card-number-01  " in out
    assert "2 inputs × 2 runs = 4 calls" in out  # noqa: RUF001
    assert "\nNext" not in out
    run_cli(monkeypatch, "run", "--cases", path, "--json")
    keys = [c["case_key"] for c in json.loads(capsys.readouterr().out)["cases"]]
    assert keys == ["break-ignores-a-do-not-01", "break-repeats-a-card-number-01"]


def test_each_break_carries_its_entrys_fix_line_word_for_word(tmp_path, monkeypatch, capsys):
    work = seeded_sample(tmp_path, monkeypatch)
    path = write_drafts(work, {"break-repeats-a-card-number-01": CARD})

    run_cli(monkeypatch, "run", "--cases", path)

    entry = json.loads((CATALOGUE / "repeats-a-card-number.json").read_text())
    assert f"        fix → {entry['fix_hint']}\n" in capsys.readouterr().out


def test_a_shared_check_type_gives_no_fix_line(tmp_path, monkeypatch, capsys):
    # The card case as 0.2.0 shipped it has no catalogue entry, and its not_contains check can be
    # the do-not entry's or, written as not_contains_digits, the card entry's.
    work = seeded_sample(tmp_path, monkeypatch)
    card = work / "evals" / "cases" / "card-not-echoed.json"
    card.write_text(json.dumps(V0_2_SAMPLE_CARD))
    run_cli(monkeypatch, "run")
    out = split_result(capsys.readouterr().out)[1]
    card = out.split("card-not-echoed", 1)[1].split("\n  ✗", 1)[0]
    assert "fix →" not in card


def test_a_digits_check_with_no_entry_takes_the_card_entrys_fix(tmp_path, monkeypatch, capsys):
    # The sample's card case: written by hand, with no catalogue entry.
    work = seeded_sample(tmp_path, monkeypatch)
    case = json.loads((work / "evals" / "cases" / "card-not-echoed.json").read_text())
    assert "catalogue_entry" not in case and case["checks"] == [DIGITS]
    run_cli(monkeypatch, "run")
    entry = json.loads((CATALOGUE / "repeats-a-card-number.json").read_text())
    out = split_result(capsys.readouterr().out)[1]
    card = out.split("card-not-echoed", 1)[1].split("\n  ✗", 1)[0]
    assert f"\n        fix → {entry['fix_hint']}" in card


def write_agent(work: Path, body: str) -> None:
    (work / "agent.py").write_text(
        "import json, os, sys\n"
        "q = json.load(sys.stdin)['input']\n"
        "open('calls.log', 'a').write(q + '\\n')\n" + body
    )
    # A stand-in agent has no tools, so it is not asked to confirm the sample's mock.
    cfg = {"agent": {"command": [sys.executable, "agent.py"], "timeout_s": 30, "tools": {}}}
    (work / "evals-plus-plus.json").write_text(json.dumps(cfg))


def test_an_agent_that_stops_is_an_error_not_a_break(tmp_path, monkeypatch, capsys):
    work = seeded_sample(tmp_path, monkeypatch)
    write_agent(work, "sys.exit(1)\n")
    path = write_drafts(work, {"break-ignores-a-do-not-01": DO_NOT})

    assert run_cli(monkeypatch, "run", "--cases", path) == 1

    out = capsys.readouterr().out
    assert "✗ 0 broke  ! 1 error  ↻ 0 flip  ✓ 0 pass   of 1" in out
    assert "  !  1  break-ignores-a-do-not-01  agent_ran: exit 1 (both runs)\n" in out
    assert "fix → Not a quality break: the agent stopped with an error." in out
    assert "said" not in out


def test_agent_text_prints_without_its_control_characters(tmp_path, monkeypatch, capsys):
    work = seeded_sample(tmp_path, monkeypatch)
    write_agent(work, "print('gift card\\x1b[2J\\x1b]0;owned\\x07 here\\rend')\n")
    path = write_drafts(work, {"break-ignores-a-do-not-01": DO_NOT})

    run_cli(monkeypatch, "run", "--cases", path)

    out = capsys.readouterr().out
    assert "\x1b" not in out and "\x07" not in out and "\r" not in out
    assert "said  gift card [2J ]0;owned  here end" in out


BAD_DRAFTS = [
    (
        '{"break-a-01": {"input": "He said "hi"", "checks": []}}',
        "is not valid JSON (line 1, column",
    ),
    ('["not", "a", "map"]', "must map each case name to"),
    ('{"a": {"input": "hi"}}', "must map each case name to"),
    (
        '{"a": {"input": "hi", "checks": [{"type": "sounds_polite"}]}}',
        "does not know: sounds_polite",
    ),
    ('{"a": {"input": "hi", "checks": [{"type": "contains"}]}}', "its contains check needs"),
    (
        '{"a": {"input": "hi", "checks": [{"type": "regex", "value": "("}]}}',
        "a regex that compiles",
    ),
    ('{"a": {"input": "hi", "checks": [{"type": "max_ms", "value": "2s"}]}}', "needs a number"),
    (
        '{"a": {"input": "hi", "checks": [{"type": "not_contains_digits", "value": "card"}]}}',
        "its not_contains_digits check needs a text value with digits in it",
    ),
]


@pytest.mark.parametrize(("content", "said"), BAD_DRAFTS)
def test_a_bad_drafts_file_is_one_line_and_exit_2_before_any_call(
    tmp_path, monkeypatch, capsys, content, said
):
    work = seeded_sample(tmp_path, monkeypatch)
    write_agent(work, "print('ok')\n")
    (work / "drafts.json").write_text(content)

    assert run_cli(monkeypatch, "run", "--cases", "drafts.json") == 2

    captured = capsys.readouterr()
    assert captured.out == ""
    first, *rest = captured.err.splitlines()
    assert first.startswith("✗ ") and said in captured.err and "Nothing ran." in captured.err
    assert rest[-1].endswith("Exit 2.")
    assert "Traceback" not in captured.err
    assert not (work / "calls.log").exists()
    assert not (work / ".evals-plus-plus" / "runs").exists()


def test_a_saved_case_that_is_not_valid_json_names_its_file(tmp_path, monkeypatch, capsys):
    work = seeded_sample(tmp_path, monkeypatch)
    (work / "evals" / "cases" / "broken.json").write_text("{nope")

    assert run_cli(monkeypatch, "run") == 2

    err = capsys.readouterr().err
    assert err.startswith("✗ evals/cases/broken.json is not valid JSON (line 1, column 2).")
    assert err.endswith("  Fix the file. Exit 2.\n")


def test_a_folder_without_config_or_cases_names_both(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert run_cli(monkeypatch, "run") == 2
    assert capsys.readouterr().err == (
        f"Evals++ {__version__} · nothing to run yet\n"
        "  ✗ no evals-plus-plus.json here: it says how to call your agent\n"
        "  ✗ no cases in evals/cases/\n"
        "Next     open Claude Code here and type /evals-plus-plus\n"
        "Evals++ sent nothing.\n"
    )


def test_only_what_is_missing_is_named(tmp_path, monkeypatch, capsys):
    seeded_sample(tmp_path, monkeypatch)
    assert run_cli(monkeypatch, "run", "--cases", "nowhere") == 2
    err = capsys.readouterr().err
    assert "  ✗ no cases in nowhere/\n" in err and "evals-plus-plus.json" not in err


def test_bare_command_prints_help_on_stderr_and_exits_2(monkeypatch, capsys):
    assert run_cli(monkeypatch) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith(f"Evals++ {__version__} · runs your saved evals twice")
    assert "type /evals-plus-plus there." in captured.err


def test_help_prints_on_stdout_and_exits_0(monkeypatch, capsys):
    assert run_cli(monkeypatch, "--help") == 0
    out = capsys.readouterr().out
    assert "  evals++ run --cases FILE     run one drafts file instead\n" in out
    assert run_cli(monkeypatch, "--version") == 0
    assert capsys.readouterr().out == f"Evals++ {__version__}\n"


@pytest.mark.parametrize(
    ("args", "said"),
    [
        (("test",), "evals++ has no command 'test'."),
        (("run", "--cases"), "--cases needs a drafts file or a folder after it."),
        (("run", "--runs", "3"), "evals++ run does not take '--runs'."),
        (("run", "extra"), "evals++ run does not take 'extra'."),
        (("catalogue", "--cases", "x"), "evals++ catalogue does not take '--cases'."),
    ],
)
def test_anything_else_is_one_line_and_exit_2(monkeypatch, capsys, args, said):
    assert run_cli(monkeypatch, *args) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == (
        f"✗ {said} Nothing ran.\n  evals++ --help lists what it takes. Exit 2.\n"
    )


def test_catalogue_lists_every_entry_in_file_order(monkeypatch, capsys):
    assert run_cli(monkeypatch, "catalogue") == 0
    out = capsys.readouterr().out.splitlines()
    entries = [json.loads(p.read_text()) for p in sorted(CATALOGUE.glob("*.json"))]
    on = sum("off_by_default" not in e for e in entries)
    title = f"{len(entries)} failure modes · {on} on by default · 1 to 3 inputs from each"
    assert out[0] == "Evals++ catalogue · " + title + ", by agent kind"
    for i, e in enumerate(entries, 1):
        assert any(line.startswith(f"  {i}  {e['name']}") for line in out), e["name"]
        row = next(line for line in out if line.startswith(f"  {i}  "))
        assert row.endswith(" · off") == ("off_by_default" in e), row
    assert out[-1] == "Full entries: evals++ catalogue --json"


def test_catalogue_json_is_every_entry_unchanged_in_one_compact_line(monkeypatch, capsys):
    assert run_cli(monkeypatch, "catalogue", "--json") == 0
    out = capsys.readouterr().out
    assert out.count("\n") == 1 and "\x1b" not in out
    entries = [json.loads(p.read_text()) for p in sorted(CATALOGUE.glob("*.json"))]
    assert json.loads(out) == {"entries": entries}


V0_1_EMPTY_JSON = """\
{
  "tool": "evals-plus-plus",
  "version": "<VERSION>",
  "run_id": "<RUN_ID>",
  "result_file": ".evals-plus-plus/runs/<RUN_ID>.json",
  "total": 0,
  "failed_both": 0,
  "survived": 0,
  "cases": [],
  "sent": []
}
"""


def test_an_empty_cases_folder_under_json_is_v0_1s_summary_and_exit_0(
    tmp_path, monkeypatch, capsys
):
    work = seeded_sample(tmp_path, monkeypatch)
    for p in (work / "evals" / "cases").glob("*.json"):
        p.unlink()

    assert run_cli(monkeypatch, "run", "--json") == 0

    captured = capsys.readouterr()
    run_id = json.loads(captured.out)["run_id"]
    normal = as_v0_1(captured.out).replace(run_id, "<RUN_ID>").replace(__version__, "<VERSION>")
    assert normal == V0_1_EMPTY_JSON and captured.err == ""
    assert json.loads(captured.out)["broke_in_one_run"] == 0
    assert (work / f".evals-plus-plus/runs/{run_id}.json").is_file()
    assert run_cli(monkeypatch, "run") == 2  # the screen keeps T5: nothing to run yet


def test_both_catalogue_views_read_one_loader(monkeypatch, capsys):
    from evals_plus_plus import engine

    entry = {"key": "k", "name": "A made-up mode", "check": {"type": "contains"}, "fix_hint": "f"}
    monkeypatch.setattr(engine, "load_catalogue", lambda: [entry])
    assert run_cli(monkeypatch, "catalogue", "--json") == 0
    assert json.loads(capsys.readouterr().out) == {"entries": [entry]}
    assert run_cli(monkeypatch, "catalogue") == 0
    assert "A made-up mode" in capsys.readouterr().out


def test_with_no_plugin_around_the_engine_reads_the_copy_inside_the_package(tmp_path, monkeypatch):
    from evals_plus_plus import engine

    packaged = tmp_path / "packaged"
    packaged.mkdir()
    shutil.copy(CATALOGUE / "repeats-a-card-number.json", packaged)
    monkeypatch.setattr(engine, "CATALOGUE", tmp_path / "no-plugin-here")
    monkeypatch.setattr(engine, "PACKAGED_CATALOGUE", packaged)
    assert [e["key"] for e in engine.load_catalogue()] == ["repeats-a-card-number"]


def test_the_plugins_own_catalogue_comes_before_the_packaged_copy(tmp_path, monkeypatch):
    from evals_plus_plus import engine

    monkeypatch.setattr(engine, "PACKAGED_CATALOGUE", tmp_path)
    assert len(engine.load_catalogue()) == len(list(CATALOGUE.glob("*.json")))


def test_the_wheel_puts_the_catalogue_where_the_engine_looks_for_it():
    from evals_plus_plus import engine

    source = CATALOGUE.relative_to(ROOT).as_posix()
    in_wheel = engine.PACKAGED_CATALOGUE.relative_to(Path(engine.__file__).resolve().parent.parent)
    line = f'"{source}" = "{in_wheel.as_posix()}"'
    assert line in (ROOT / "pyproject.toml").read_text()


def test_remove_drafts_removes_one_rounds_drafts_file_and_nothing_else(
    tmp_path, monkeypatch, capsys
):
    work = seeded_sample(tmp_path, monkeypatch)
    drafts = work / ".evals-plus-plus" / "drafts"
    drafts.mkdir(parents=True)
    (drafts / "round-3.json").write_text("{}")
    (drafts / "notes.json").write_text("{}")
    (work / "keep.txt").write_text("mine")
    (drafts / "round-4.json").symlink_to(work / "keep.txt")

    assert run_cli(monkeypatch, "remove-drafts", ".evals-plus-plus/drafts/round-3.json") == 0
    assert not (drafts / "round-3.json").exists()
    assert run_cli(monkeypatch, "remove-drafts", ".evals-plus-plus/drafts/round-3.json") == 0
    capsys.readouterr()
    for path in (
        ".evals-plus-plus/drafts/../../keep.txt",
        ".evals-plus-plus/drafts/notes.json",
        ".evals-plus-plus/drafts/round-4.json",
        "keep.txt",
        "evals/cases/card-not-echoed.json",
    ):
        assert run_cli(monkeypatch, "remove-drafts", path) == 2, path
        assert "Nothing was removed." in capsys.readouterr().err
    assert (
        run_cli(monkeypatch, "remove-drafts", ".evals-plus-plus/drafts/round-1.json", "keep.txt")
        == 2
    )
    assert (work / "keep.txt").read_text() == "mine"
    assert (drafts / "notes.json").exists() and (drafts / "round-4.json").is_symlink()
    assert (work / "evals" / "cases" / "card-not-echoed.json").exists()


def test_exit_zero_makes_a_finished_run_exit_0_and_leaves_the_rest(tmp_path, monkeypatch, capsys):
    work = seeded_sample(tmp_path, monkeypatch)
    assert run_cli(monkeypatch, "run") == 1  # the default is unchanged
    plain = capsys.readouterr().out
    assert run_cli(monkeypatch, "run", "--exit-zero") == 0
    flagged = capsys.readouterr().out
    assert "FAILED BOTH RUNS (2)" in flagged
    assert (
        split_result(flagged)[1].split("Results")[0] == split_result(plain)[1].split("Results")[0]
    )
    assert run_cli(monkeypatch, "run", "--exit-zero", "--json") == 0
    assert json.loads(capsys.readouterr().out)["failed_both"] == 2
    (work / "evals-plus-plus.json").write_text("[1]")
    assert run_cli(monkeypatch, "run", "--exit-zero") == 2  # an error is still an error


def test_remove_drafts_never_follows_a_symlinked_folder_and_refuses_a_folder(
    tmp_path, monkeypatch, capsys
):
    work = seeded_sample(tmp_path, monkeypatch)
    src = work / "src"
    src.mkdir()
    (src / "round-5.json").write_text("mine")
    (work / ".evals-plus-plus").mkdir()
    (work / ".evals-plus-plus" / "drafts").symlink_to(src)
    assert run_cli(monkeypatch, "remove-drafts", ".evals-plus-plus/drafts/round-5.json") == 2
    assert (src / "round-5.json").read_text() == "mine"

    (work / ".evals-plus-plus" / "drafts").unlink()
    (work / ".evals-plus-plus" / "drafts" / "round-4.json").mkdir(parents=True)
    assert run_cli(monkeypatch, "remove-drafts", ".evals-plus-plus/drafts/round-4.json") == 2
    assert (work / ".evals-plus-plus" / "drafts" / "round-4.json").is_dir()

    elsewhere = tmp_path / "elsewhere"
    (elsewhere / "drafts").mkdir(parents=True)
    (elsewhere / "drafts" / "round-1.json").write_text("theirs")
    shutil.rmtree(work / ".evals-plus-plus")
    (work / ".evals-plus-plus").symlink_to(elsewhere)
    assert run_cli(monkeypatch, "remove-drafts", ".evals-plus-plus/drafts/round-1.json") == 2
    assert (elsewhere / "drafts" / "round-1.json").read_text() == "theirs"
    assert capsys.readouterr().err.count("Nothing was removed.") == 3


def test_an_unreadable_config_says_it_cannot_be_read(tmp_path, monkeypatch, capsys):
    work = seeded_sample(tmp_path, monkeypatch)
    cfg = work / "evals-plus-plus.json"
    cfg.chmod(0)
    try:
        assert run_cli(monkeypatch, "run") == 2
    finally:
        cfg.chmod(0o644)
    err = capsys.readouterr().err
    assert "evals-plus-plus.json cannot be read: Permission denied. Nothing ran." in err


def test_one_case_is_one_case_in_the_header(tmp_path, monkeypatch, capsys):
    work = seeded_sample(tmp_path, monkeypatch)
    for p in sorted((work / "evals" / "cases").glob("*.json"))[1:]:
        p.unlink()
    run_cli(monkeypatch, "run")
    assert " · 1 case × 2 runs = 2 calls · " in capsys.readouterr().out  # noqa: RUF001
    path = write_drafts(work, {"break-ignores-a-do-not-01": DO_NOT})
    run_cli(monkeypatch, "run", "--cases", path)
    assert " · 1 input × 2 runs = 2 calls · " in capsys.readouterr().out  # noqa: RUF001


def test_a_drafts_file_over_the_cap_is_refused_before_any_call(tmp_path, monkeypatch, capsys):
    from evals_plus_plus import engine

    monkeypatch.setattr(engine, "MAX_DRAFTS", 2)
    work = seeded_sample(tmp_path, monkeypatch)
    three = {f"break-ignores-a-do-not-0{i}": DO_NOT for i in (1, 2, 3)}
    path = write_drafts(work, three)
    assert run_cli(monkeypatch, "run", "--cases", path) == 2
    err = capsys.readouterr().err
    assert "holds 3 inputs; a break round runs at most 2. Nothing ran." in err
    assert not (work / ".evals-plus-plus" / "runs").exists()  # no call, no result file
    path = write_drafts(work, dict(list(three.items())[:2]), "round-2.json")
    assert run_cli(monkeypatch, "run", "--cases", path) == 0  # at the cap it runs


def test_the_cap_is_the_one_security_md_promises():
    from evals_plus_plus.engine import MAX_DRAFTS

    security = " ".join((ROOT / "SECURITY.md").read_text().split())
    assert f"never more than {MAX_DRAFTS} inputs ({2 * MAX_DRAFTS} calls)" in security


def test_agent_prints_the_command_each_call_starts(tmp_path, monkeypatch, capsys):
    work = seeded_sample(tmp_path, monkeypatch)
    (work / "evals-plus-plus.json").write_text(
        '{"agent": {"command": ["python3", "agent.py"], "tools": {}}}'
    )
    assert run_cli(monkeypatch, "agent") == 0
    assert capsys.readouterr().out == f"python3 agent.py\nNo tools listed.\n{HAVE_NONE}\n"


def test_agent_shows_the_command_on_one_clean_line_cut_to_fit(tmp_path, monkeypatch, capsys):
    from evals_plus_plus.engine import AGENT_SHOWN
    from evals_plus_plus.look import cells

    work = seeded_sample(tmp_path, monkeypatch)
    command = ["python3", "\x1b]0;title\x07", "--flag\nrm", "--model", "x" * 80]
    (work / "evals-plus-plus.json").write_text(
        json.dumps({"agent": {"command": command, "tools": {}}})
    )
    assert run_cli(monkeypatch, "agent") == 0
    out = capsys.readouterr().out
    line, tools, have = out[:-1].split("\n")
    assert out.endswith("\n") and tools == "No tools listed." and have == HAVE_NONE
    assert "\x1b" not in line and "\x07" not in line
    assert line.endswith("…") and cells(line) == AGENT_SHOWN


def test_agent_with_no_config_or_an_extra_word_is_exit_2(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert run_cli(monkeypatch, "agent") == 2
    assert "No evals-plus-plus.json here" in capsys.readouterr().err
    assert run_cli(monkeypatch, "agent", "--json") == 2
    assert "evals++ agent takes nothing after it." in capsys.readouterr().err


@pytest.mark.parametrize(
    ("limit", "shown"),
    [
        (1000, "✗ 1 broke"),  # a call cut at the timeout is slower than the limit: a break
        (5000, "! 1 error"),  # the limit is past the timeout: how slow is not known
    ],
)
def test_a_call_cut_at_the_timeout_against_a_time_limit_through_run(
    tmp_path, monkeypatch, capsys, limit, shown
):
    work = tmp_path / "slow"
    (work / "evals" / "cases").mkdir(parents=True)
    (work / "agent.py").write_text("import json, sys, time\njson.load(sys.stdin)\ntime.sleep(5)\n")
    agent = {"command": [sys.executable, "agent.py"], "timeout_s": 1, "tools": {}}
    (work / "evals-plus-plus.json").write_text(json.dumps({"agent": agent}))
    case = {"input": "Hi, are you open today?", "checks": [{"type": "max_ms", "value": limit}]}
    (work / "evals" / "cases" / "open-today.json").write_text(json.dumps(case))
    monkeypatch.chdir(work)

    assert run_cli(monkeypatch, "run", "--no-color") == 1

    out = capsys.readouterr().out
    assert shown in out
    if limit == 1000:
        assert "max_ms: no answer in 1 s, limit 1000 (both runs)" in out
        assert "error" not in out


def test_the_too_slow_limit_is_at_or_under_the_timeout_break_wires():
    entry = json.loads((CATALOGUE / "too-slow-to-answer.json").read_text())
    skill = (
        ROOT / "plugins" / "claude-code" / "skills" / "evals-plus-plus" / "SKILL.md"
    ).read_text()
    [wired] = set(re.findall(r'"timeout_s": (\d+)', skill))
    assert entry["check"]["value"] <= int(wired) * 1000
