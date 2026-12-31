"""A round of drafts is no run of the saved cases: a draft that only has a saved case's name counts
nowhere, and one that is the saved case counts for that case and says nothing of the rest."""

from __future__ import annotations

import datetime
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from evals_plus_plus import canvas, changed, coverage, engine, pages, rounds, scorecard, theirs
from evals_plus_plus.canvas import build_canvas
from test_canvas import WHEN, make_folder
from test_changed import _own_git, commit, git  # noqa: F401
from test_engine import run_cli, write_drafts

READS = {"changes": False}
# It says and calls what its input asks for, and `no` breaks the one check there is.
AGENT = """\
import json, os, re, sys
q = sys.stdin.read()
calls = [{"name": n, "args": {}} for n in re.findall(r"use (\\w+)", q)]
open("calls.log", "a").write(os.environ["EVALS_PLUS_PLUS_CASE_KEY"] + "\\n")
print(json.dumps({"output": "no" if "break" in q else "ok", "tool_calls": calls}))
"""


class Still(datetime.datetime):
    @classmethod
    def now(cls, tz: object = None) -> datetime.datetime:
        return cls(2026, 12, 7, 9, 0, tzinfo=datetime.timezone.utc)


def case(said: str, value: str = "ok", **more: object) -> dict:
    return {"input": said, "checks": [{"type": "contains", "value": value}], **more}


SAVED = {"a": case("hello"), "b-01": case("break, use refund"), "c": case("use order")}


@pytest.fixture
def shop(tmp_path, monkeypatch) -> Path:
    """Three saved cases that ran: one of them broke, and no case ever used `ticket`."""
    tools = {name: READS for name in ("refund", "order", "ticket")}
    folder = make_folder(tmp_path, tools, SAVED, command=[sys.executable, "agent.py"])
    git(folder, "init", "--quiet")
    commit(folder, **{"agent.py": AGENT, ".gitignore": "calls.log\n"})
    monkeypatch.chdir(folder)
    return folder


def run(monkeypatch, capsys, *args: str) -> dict:
    """`run --json`, and its summary."""
    run_cli(monkeypatch, "run", "--json", *args)
    return json.loads(capsys.readouterr().out)


def round_of(monkeypatch, capsys, drafts: dict, *args: str) -> dict:
    path = write_drafts(Path("."), drafts)
    return run(monkeypatch, capsys, "--cases", path, *args)


def save(name: str, saved: dict) -> None:
    Path("evals/cases", f"{name}.json").write_text(json.dumps(saved, indent=2))


def result_file(out: dict) -> Path:
    return Path(out["result_file"])


def edit(path: Path, change) -> None:
    data = json.loads(path.read_text())
    change(data)
    path.write_text(json.dumps(data))


def as_0_3_0(path: Path) -> None:
    """The file as 0.3.0 wrote it."""
    edit(path, lambda data: [data.pop(key) for key in ("drafts", "agent_files", "partial")])


def screens_say(monkeypatch, capsys) -> dict[str, str]:
    """What every reader says: two screens, their JSON, the files a saved report writes, and what
    `run --changed` would run. The clock stands still, as the pages hold when they were made."""
    monkeypatch.setattr(canvas, "datetime", SimpleNamespace(datetime=Still))
    said = {}
    for args in (("coverage",), ("report",), ("coverage", "--json"), ("report", "--json")):
        assert run_cli(monkeypatch, *args) == 0
        said[" ".join(args)] = capsys.readouterr().out
    assert run_cli(monkeypatch, "report", "--write") == 0
    capsys.readouterr()
    files = [
        p for top in ("evals", ".evals-plus-plus") for p in Path(top).glob("*.*") if p.is_file()
    ]
    said.update({path.as_posix(): path.read_text() for path in files})
    wrote = {"evals/canvas.json", "evals/coverage.svg", "evals/report.html"}
    assert wrote | {".evals-plus-plus/report.html"} <= said.keys()
    plan = changed.plan(engine.load_cases(Path("evals/cases")))
    said["changed"] = repr((plan.left, plan.reasons, plan.diff))
    return said


def card(folder: Path = Path("."), run_file: str | None = None) -> dict:
    return scorecard.read_card(folder, build_canvas(folder, WHEN, None), run_file)


def verdicts(shown: dict) -> dict[str, str]:
    return {c["key"]: c["verdict"] for c in shown["run"]["cases"]}


def covered(folder: Path = Path(".")) -> list[str]:
    block = build_canvas(folder, WHEN, None)["coverage"]
    return [s["name"] for s in block["by_step"] if "evals++" in s["sources"]]


# ----- a round of which nothing is saved --------------------------------------------------------


@pytest.mark.parametrize("old", [False, True])
@pytest.mark.parametrize(
    "drafts",
    [
        # Every name is a saved one's; some; none. What a draft calls or passes is news to no one.
        {"a": case("break, use ticket"), "b-01": case("use ticket"), "c": case("break")},
        {"b-01": case("use ticket"), "new-01": case("break, use ticket")},
        {"new-01": case("break, use ticket"), "new-02": case("use ticket")},
        # The same input under another check, and the same check on another input.
        {"a": case("hello", "no"), "c": case("use ticket")},
    ],
)
def test_a_round_that_is_not_saved_changes_no_figure(shop, monkeypatch, capsys, drafts, old):
    run(monkeypatch, capsys)
    before = screens_say(monkeypatch, capsys)
    assert covered() == ["reply", "refund", "order"]

    out = round_of(monkeypatch, capsys, drafts)
    assert json.loads(result_file(out).read_text())["drafts"] is True
    if old:
        as_0_3_0(result_file(out))

    after = screens_say(monkeypatch, capsys)
    assert {name for name in before if after[name] != before[name]} == set()


def test_before_any_run_of_the_saved_cases_a_round_that_only_has_their_names_is_none(
    shop, monkeypatch, capsys
):
    round_of(monkeypatch, capsys, {"a": case("use ticket"), "b-01": case("break, use order")})
    shown = card()
    assert (shown["run"], shown["coverage"]["state"]) == (None, coverage.NOT_TESTED)
    built = build_canvas(Path("."), WHEN, None)
    assert (built["pass_rate"], built["agents"][0]["latest_run"]) == (None, None)


# ----- a round whose breaks were saved ------------------------------------------------------------


def test_a_first_round_counts_as_soon_as_its_breaks_are_saved(shop, monkeypatch, capsys):
    for path in Path("evals/cases").iterdir():
        path.unlink()
    drafts = {"x-01": case("break, use refund"), "x-02": case("hello"), "x-03": case("break")}
    out = round_of(monkeypatch, capsys, drafts)
    # What saving adds changes the case's hash and not the case.
    for name in ("x-01", "x-03"):
        save(name, {**drafts[name], "title": "It broke", "fix": "Do not.", "owner": "sam"})
    shown = card()
    assert verdicts(shown) == {"x-01": "FAIL", "x-03": "FAIL"}
    assert (shown["run"]["run_id"], shown["run"]["rounds"]) == (out["run_id"], [])
    assert covered() == ["reply", "refund"]
    assert shown["coverage"]["out_of_date"] is False
    assert build_canvas(Path("."), WHEN, None)["pass_rate"]["cases"] == 2
    plan = changed.plan(engine.load_cases(Path("evals/cases")))
    assert (plan.diff.changed, plan.left) == (False, [])
    assert plan.reasons == {"no_result": [], "edited": [], "broke": ["x-01", "x-03"]}


@pytest.mark.parametrize("old", [False, True])
def test_a_later_round_counts_for_the_breaks_saved_from_it_and_hides_none_of_the_rest(
    shop, monkeypatch, capsys, old
):
    first = run(monkeypatch, capsys)
    drafts = {"b-01": case("use order"), "b-02": case("break, use ticket"), "b-03": case("hi")}
    out = round_of(monkeypatch, capsys, drafts)
    save("b-02", {**drafts["b-02"], "fix": "Do not."})
    if old:
        as_0_3_0(result_file(out))

    shown = card()

    assert verdicts(shown) == {"a": "PASS", "b-01": "FAIL", "b-02": "FAIL", "c": "PASS"}
    assert (shown["run"]["run_id"], shown["run"]["drafts"]) == (first["run_id"], False)
    assert shown["run"]["rounds"] == [{"run_id": out["run_id"], "cases": 1}]
    text = " ".join(scorecard.draw(engine.Look(), shown).split())
    assert "2 of 4 passed both runs" in text
    assert f"1 of these 4 results are from the round of drafts {out['run_id']}" in text
    built = build_canvas(Path("."), WHEN, None)
    assert (built["pass_rate"]["cases"], built["pass_rate"]["passed_both"]) == (4, 2)
    steps = {s["name"]: s for s in built["coverage"]["by_step"]}
    assert steps["reply"]["broken_by"] == ["b-01", "b-02"]
    assert (steps["ticket"]["state"], steps["ticket"]["case_names"]) == ("broken", ["b-02"])
    assert steps["refund"]["broken_by"] == ["b-01"]
    # The next run of every case holds them all, and the round is behind no figure any more.
    last = run(monkeypatch, capsys)
    shown = card()
    assert (shown["run"]["run_id"], shown["run"]["rounds"]) == (last["run_id"], [])
    assert len(verdicts(shown)) == 4


def test_a_draft_that_is_a_saved_case_and_passes_hides_no_break_of_another_case(
    shop, monkeypatch, capsys
):
    save("d", case("use refund"))
    run(monkeypatch, capsys)
    round_of(monkeypatch, capsys, {"d": case("use refund")})
    step = build_canvas(Path("."), WHEN, None)["coverage"]["by_step"][1]
    assert (step["name"], step["state"], step["broken_by"]) == ("refund", "broken", ["b-01"])
    assert verdicts(card()) == {"a": "PASS", "b-01": "FAIL", "c": "PASS", "d": "PASS"}


def test_a_figure_rests_on_the_run_and_on_the_round_after_it(shop, monkeypatch, capsys):
    # The agent is edited between the two, so the figure is of two agents.
    run(monkeypatch, capsys)
    Path("agent.py").write_text(AGENT + "# edited\n")
    drafts = {"b-02": case("break, use refund, use order")}
    round_of(monkeypatch, capsys, drafts)
    assert build_canvas(Path("."), WHEN, None)["coverage"]["out_of_date"] is True
    save("b-02", drafts["b-02"])
    block = build_canvas(Path("."), WHEN, None)["coverage"]
    assert {s["run_id"] for s in block["by_step"] if s["run_id"]} == {
        json.loads(max(Path(".evals-plus-plus/runs").glob("*.json")).read_text())["run_id"]
    }
    assert (block["out_of_date"], block["percent"]) == (True, 75)
    # The page says of all its cases that they ran at one build, so for these it names none.
    built = build_canvas(Path("."), WHEN, None)
    assert pages.summary(built, card(), None)["build"] is None
    last = result_file(run(monkeypatch, capsys))
    assert pages.summary(built, card(), None)["build"] == json.loads(last.read_text())["build"]
    assert build_canvas(Path("."), WHEN, None)["coverage"]["out_of_date"] is False


def test_a_regression_is_seen_past_a_round_in_between(shop, monkeypatch, capsys):
    first = run(monkeypatch, capsys)
    drafts = {"b-02": case("break")}
    round_of(monkeypatch, capsys, drafts)
    save("b-02", drafts["b-02"])
    Path("agent.py").write_text(AGENT.replace('"break" in q', '"break" in q or "order" in q'))
    run(monkeypatch, capsys)
    went = card()["run"]["regressed"]
    assert (went["cases"], went["run_id"]) == (["c"], first["run_id"])
    # In the round's own card its drafts are compared with nothing that only has their names.
    out = round_of(monkeypatch, capsys, {"a": case("break"), "new": case("break")})
    shown = card(run_file=out["result_file"])
    assert (shown["run"]["drafts"], shown["run"]["regressed"]) == (True, None)
    assert verdicts(shown) == {"a": "FAIL", "new": "FAIL"}


def test_an_edit_of_a_case_only_a_round_ran_ends_what_the_round_says_of_it(
    shop, monkeypatch, capsys
):
    run(monkeypatch, capsys)
    drafts = {"b-02": case("break, use ticket")}
    round_of(monkeypatch, capsys, drafts)
    save("b-02", drafts["b-02"])
    assert "ticket" in covered()
    save("b-02", case("break, use ticket", "no"))
    assert "ticket" not in covered() and "b-02" not in verdicts(card())
    # A run of the saved cases still speaks for one that was edited, until every case runs again.
    save("c", case("use order", "yes"))
    assert "order" in covered()


def test_a_round_that_was_stopped_counts_only_for_a_case_that_is_word_for_word_the_same(
    shop, monkeypatch, capsys
):
    out = round_of(monkeypatch, capsys, {"a": SAVED["a"], "c": case("use ticket")})
    path = result_file(out)

    def stop(data: dict) -> None:
        del data["inputs"]
        data["stopped"] = "refund was called for real"

    edit(path, stop)
    # `c` is where it stopped, and that is no break of `a`.
    assert (covered(), verdicts(card())) == (["reply"], {"a": "PASS"})
    assert build_canvas(Path("."), WHEN, None)["coverage"]["by_step"][0]["broken_by"] == []
    save("a", {**SAVED["a"], "title": "x"})
    assert (covered(), card()["run"]) == ([], None)


# ----- the readers that take a run whole or not at all ------------------------------------------


def test_run_changed_never_leaves_a_case_out_for_what_a_draft_of_its_name_did(
    shop, monkeypatch, capsys
):
    save("e", case("break, use order"))
    commit(Path("."))
    round_of(monkeypatch, capsys, {"e": case("hello"), "a": case("break")})
    cases = engine.load_cases(Path("evals/cases"))
    plan = changed.plan(cases)
    assert (plan.left, len(plan.cases)) == ([], 4)
    run(monkeypatch, capsys)
    round_of(monkeypatch, capsys, {"e": case("hello"), "a": case("break")})
    plan = changed.plan(cases)
    assert [c["case_key"] for c in plan.left] == ["a", "c"]
    assert plan.reasons == {"no_result": [], "edited": [], "broke": ["b-01", "e"]}


def test_a_partial_run_is_still_named_after_a_later_round(shop, monkeypatch, capsys):
    run(monkeypatch, capsys)
    save("d", case("use ticket"))
    part = run(monkeypatch, capsys, "--changed")
    assert json.loads(result_file(part).read_text())["partial"] is True
    assert scorecard.newer_partial(Path(".")) == part["result_file"]
    assert coverage.in_partial_runs(Path(".")) == {"refund", "ticket"}
    drafts = {"b-02": case("break")}
    round_of(monkeypatch, capsys, drafts)
    save("b-02", drafts["b-02"])
    assert card()["newer_partial"] == part["result_file"]
    assert coverage.in_partial_runs(Path(".")) == {"refund", "ticket"}
    run(monkeypatch, capsys)
    assert (card()["newer_partial"], coverage.in_partial_runs(Path("."))) == (None, set())


def test_a_base_made_from_a_round_holds_only_the_cases_it_ran(shop, monkeypatch, capsys):
    # `b-01` broke, which against a base where it passed is a new failure.
    same = {"b-01": case("break, use refund", "no", title="x")}
    save("b-01", case("break, use refund"))
    for drafts, said in (
        ({"a": SAVED["a"], "b-01": case("break, use refund")}, []),
        ({"a": SAVED["a"], **same}, ["b-01"]),
    ):
        base = round_of(monkeypatch, capsys, drafts)
        assert base["drafts"] is True
        Path("base.json").write_text(json.dumps(base))
        against = run(monkeypatch, capsys, "--base", "base.json")["against_base"]
        assert against["new_failure"] == []
        assert against["not_in_this_run"] == []
        assert ("b-01" in against["new"]) == bool(said)
        assert against["total"] == 2 - len(said)
    only = round_of(monkeypatch, capsys, {"a": case("other")})
    Path("base.json").write_text(json.dumps(only))
    assert run_cli(monkeypatch, "run", "--base", "base.json") == 2
    assert "none of its inputs is a case in this run" in " ".join(capsys.readouterr().err.split())


def test_keep_never_takes_a_result_of_another_case_with_the_name(shop, monkeypatch, capsys):
    drafts = {"b-01": case("break, use order")}
    round_of(monkeypatch, capsys, drafts)
    path = write_drafts(Path("."), {"b-01": case("break, use ticket")}, "round-2.json")
    with pytest.raises(engine.Stop, match="is a run of"):
        theirs.confirmed(Path(path), ["b-01"])
    with pytest.raises(engine.Stop, match="is a run of"):
        theirs.confirmed(Path("evals/cases"), ["b-01"])


# ----- the rows, one by one -----------------------------------------------------------------------


def loaded(*saved: dict) -> dict:
    texts = [json.dumps(c, indent=2).encode() for c in saved]
    return rounds.hashed([(f"k{n}", t, json.loads(t), n) for n, t in enumerate(texts)])


def file_of(asked: dict, name: str = "k0", **more: object) -> dict:
    ran = [{"type": "agent_ran", "passed": True, "seen": "ok"}]
    ran += [{**c, "passed": True, "seen": "x"} for c in asked["checks"]]
    row = {"case_key": name, "case_sha256": "0" * 64, "repeat": 0, "checks": ran}
    return {"results": [row], "inputs": {name: {"n": 1, "input": asked["input"]}}, **more}


@pytest.mark.parametrize("said", [{}, {"drafts": True}, {"drafts": None}, {"drafts": "no"}])
@pytest.mark.parametrize(
    ("drafted", "counts"),
    [
        (case("hello"), True),
        (case("hello", title="t", fix="f", catalogue_entry="x"), True),
        (case("hello "), False),
        (case("Hello"), False),
        (case("hello", "no"), False),
        ({"input": "hello", "checks": [{"type": "not_contains", "value": "ok"}]}, False),
        ({"input": "hello", "checks": case("hello")["checks"] * 2}, False),
        ({"input": "hello", "checks": []}, False),
        ({"input": "hello", "checks": [{"type": "no_refusal"}]}, False),
    ],
)
def test_a_row_counts_when_the_input_and_the_checks_are_the_saved_cases(drafted, counts, said):
    saved = loaded(case("hello", title="saved"))
    data = rounds.count(file_of(drafted, **said), saved)
    assert bool(data["results"]) is counts
    assert rounds.of_round(data)
    # Counted twice it says the same, though its rows go by the saved file's hash by then.
    assert rounds.count(data, saved) == data


def test_a_number_and_a_yes_are_not_one_check():
    def limit(value: object) -> dict:
        return {"input": "x", "checks": [{"type": "max_ms", "value": value}]}

    assert not rounds.count(file_of(limit(True)), loaded(limit(1)))["results"]
    assert rounds.count(file_of(limit(1)), loaded(limit(1)))["results"]


def test_a_file_that_does_not_say_is_a_run_of_the_saved_cases_when_a_row_has_a_files_hash():
    saved = loaded(case("hello"), case("two"))
    data = file_of(case("edited since"))
    data["results"].append({**data["results"][0], "case_key": "k1"})
    data["results"][1]["case_sha256"] = saved["k1"][0][0]
    read = rounds.count(data, saved)
    assert [r["case_key"] for r in read["results"]] == ["k1"]
    assert rounds.of_round(read) is False
    data["results"][1]["case_sha256"] = saved["k1"][0][1]  # As a round names it.
    assert rounds.of_round(rounds.count(data, saved)) is True


@pytest.mark.parametrize(
    "bad",
    [
        {"results": [None, 7, {}, {"case_key": 3}, {"case_key": "k0"}]},
        {"results": [{"case_key": "k0", "checks": None}], "inputs": []},
        {"results": [{"case_key": "k0", "checks": [1, 2]}], "inputs": {"k0": {"input": "hello"}}},
        {"results": [{"case_key": "k0", "case_sha256": [], "checks": []}], "inputs": {"k0": 1}},
        {"results": [], "verdicts": 1, "broke_in_one_run": {"k0": 1}, "stopped": "x"},
    ],
)
def test_a_file_with_anything_wrong_counts_for_nothing_and_is_no_error(bad):
    assert rounds.count(bad, loaded(case("hello")))["results"] == []


def test_a_run_of_the_saved_cases_is_read_as_it_is():
    data = file_of(case("edited since"), drafts=False)
    assert rounds.count(data, loaded(case("hello"))) is data
