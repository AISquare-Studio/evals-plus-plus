"""`evals++ coverage --check`: the coverage saved in evals/canvas.json, checked from committed files
with no call to the agent. Every value of that file can come from a pull request."""

from __future__ import annotations

import json
import os

import pytest

import check_fixtures
from check_fixtures import commit, edit_saved, git
from evals_plus_plus import check
from test_engine import run_cli

saved = check_fixtures.saved
BREAKS = {"says-ok": "hello", "gets-it-wrong": "say it wrong"}


def reasons(out: str) -> list[str]:
    return [line.strip() for line in out.splitlines() if line.startswith("  ")]


def checked(monkeypatch, capsys, work, *args: str) -> tuple[int, str, str]:
    monkeypatch.chdir(work)
    code = run_cli(monkeypatch, "coverage", "--check", *args)
    return (code, *capsys.readouterr())


def files(work) -> dict:
    return {p: p.read_bytes() for p in work.rglob("*") if p.is_file() and ".git" not in p.parts}


# ----- it holds, or it says why not --------------------------------------------------------------


def test_saved_coverage_holds_in_a_shallow_clone_with_no_call_and_no_write(
    saved, tmp_path, monkeypatch, capsys
):
    source = saved()
    git(tmp_path, "clone", "--quiet", "--depth", "1", f"file://{source}", "clone")
    work = tmp_path / "clone"
    before = files(work)
    code, out, err = checked(monkeypatch, capsys, work, "--min", "66")
    assert (code, err) == (0, "")
    assert "2 of 3 steps covered (66%), read from evals/canvas.json" in out
    assert reasons(out) == ["✓ up to date, and no step is broken"]
    assert out.endswith("Evals++ sent nothing.\n")
    assert files(work) == before and not (tmp_path / "calls").exists()


def test_each_reason_is_one_line(saved, monkeypatch, capsys):
    work = saved(BREAKS)
    with (work / "agent.py").open("a") as f:
        f.write("# another prompt\n")
    commit(work)
    code, out, _ = checked(monkeypatch, capsys, work, "--min", "90")
    old, broke, below = reasons(out)
    assert code == 1
    assert old.startswith("✗ out of date: ")
    assert broke == "✗ broken: reply: 1 case broke there: gets-it-wrong"
    assert below == "✗ below the minimum: 33% is under --min 90"


@pytest.mark.parametrize(("least", "code"), [("0", 0), ("66", 0), ("67", 1), ("100", 1)])
def test_the_minimum_is_met_when_it_is_reached(saved, monkeypatch, capsys, least, code):
    assert checked(monkeypatch, capsys, saved(), "--min", least)[0] == code


def test_a_change_outside_the_agent_does_not_fail_it(saved, monkeypatch, capsys):
    work = saved()
    (work / "README.md").write_text("x\n")
    commit(work)
    assert checked(monkeypatch, capsys, work)[0] == 0


def test_a_deleted_case_makes_it_out_of_date_and_a_new_one_does_not(saved, monkeypatch, capsys):
    work = saved()
    (work / "evals/cases/new.json").write_bytes((work / "evals/cases/says-ok.json").read_bytes())
    assert checked(monkeypatch, capsys, work)[0] == 0
    (work / "evals/cases/opens-a-ticket.json").unlink()
    code, out, _ = checked(monkeypatch, capsys, work)
    assert code == 1
    assert reasons(out) == ["✗ out of date: 1 saved case it counts is gone"]


def test_a_step_taken_out_of_the_file_by_hand_is_out_of_date(saved, monkeypatch, capsys):
    work = saved()

    def all_covered(canvas):
        block = canvas["coverage"]
        block["by_step"] = [s for s in block["by_step"] if s["sources"]]
        block.update(steps=2, covered=2, percent=100)

    edit_saved(work, all_covered)
    code, out, _ = checked(monkeypatch, capsys, work)
    assert code == 1
    assert reasons(out) == [
        "✗ out of date: its steps are not the reply and the tools in evals-plus-plus.json"
    ]


def test_json_says_the_same(saved, monkeypatch, capsys):
    work = saved(BREAKS)
    code, out, err = checked(monkeypatch, capsys, work, "--min", "90", "--json")
    said = json.loads(out)
    assert (code, err) == (1, "")
    assert (said["exit"], said["min"], said["sent"]) == (1, 90, [])
    assert (said["covered"], said["steps"], said["percent"]) == (1, 3, 33)
    assert said["not_covered"] == ["create_ticket", "lookup"]
    assert [r["kind"] for r in said["reasons"]] == ["broken", "below-min"]


# ----- nothing to read ---------------------------------------------------------------------------


def _no_file(work):
    (work / "evals/canvas.json").unlink()


def _link(work):
    (work / "elsewhere.json").write_bytes((work / "evals/canvas.json").read_bytes())
    _no_file(work)
    (work / "evals/canvas.json").symlink_to("../elsewhere.json")


def _folder(work):
    _no_file(work)
    (work / "evals/canvas.json").mkdir()


def _pipe(work):
    _no_file(work)
    os.mkfifo(work / "evals/canvas.json")


def _text(text):
    return lambda work: (work / "evals/canvas.json").write_bytes(text)


def _with(change):
    return lambda work: edit_saved(work, change)


def _block(**keys):
    return _with(lambda canvas: canvas["coverage"].update(keys))


def _step(**keys):
    return _with(lambda canvas: canvas["coverage"]["by_step"][0].update(keys))


NOTHING = {
    "no file": (_no_file, "No evals/canvas.json here"),
    "a link": (_link, "not a plain file"),
    "a folder": (_folder, "not a plain file"),
    "a pipe": (_pipe, "not a plain file"),
    "too large": (_text(b" " * (check.MAX_BYTES + 1)), "larger than 10 MB"),
    "not JSON": (_text(b"{"), "not JSON"),
    "not UTF-8": (_text(b"\xff\xfe{"), "not JSON"),
    "nested deep": (_text(b"[" * 200000), "not JSON"),
    "a list": (_text(b"[]"), "Evals++ did not write it"),
    "another tool's": (_with(lambda c: c.update(tool="x")), "Evals++ did not write it"),
    "an older one": (_with(lambda c: c.update(schema=1)), "another version"),
    "no block": (_with(lambda c: c.pop("coverage")), "holds no eval coverage"),
    "a state of its own": (_block(state="fine"), "holds no eval coverage"),
    "a state that is a list": (_block(state=[]), "holds no eval coverage"),
    "no steps": (_block(by_step=[]), "holds no eval coverage"),
    "steps of text": (_block(by_step=["reply"]), "holds no eval coverage"),
    "a name that is a number": (_step(name=7), "holds no eval coverage"),
    "a case that is a list": (_step(case_names=[[]]), "holds no eval coverage"),
    "a break hidden": (_step(broken_by=["says-ok"]), "holds no eval coverage"),
    "a figure made up": (_block(percent=100), "do not add up"),
    "a figure of text": (_block(percent="66"), "do not add up"),
    "a figure that is true": (_block(covered=True), "do not add up"),
}


@pytest.mark.parametrize("kind", NOTHING)
def test_nothing_to_read_is_exit_2_with_one_reason(saved, monkeypatch, capsys, kind):
    make, why = NOTHING[kind]
    work = saved()
    make(work)
    code, out, err = checked(monkeypatch, capsys, work)
    assert (code, out) == (2, "")
    assert why in err and "Traceback" not in err
    code, out, err = checked(monkeypatch, capsys, work, "--json")
    said = json.loads(out)
    assert (code, err, said["exit"]) == (2, "", 2)
    assert why in said["reason"]


def test_coverage_saved_before_any_run_holds_no_figure(saved, monkeypatch, capsys):
    work = saved()

    def untested(canvas):
        for step in canvas["coverage"]["by_step"]:
            step.update(state="not tested yet", sources=[], case_names=[], cases=0)
        canvas["coverage"].update(state="not tested yet", covered=0, percent=None)

    edit_saved(work, untested)
    code, _, err = checked(monkeypatch, capsys, work, "--min", "0")
    assert code == 2
    assert "no saved case had run" in err


def test_no_config_is_exit_2(tmp_path, monkeypatch, capsys):
    code, out, err = checked(monkeypatch, capsys, tmp_path, "--json")
    assert (code, err) == (2, "")
    assert "No evals-plus-plus.json here" in json.loads(out)["reason"]


# ----- what a pull request writes in the file ----------------------------------------------------


def test_a_name_cannot_start_a_line_or_colour_the_log(saved, monkeypatch, capsys):
    work = saved(BREAKS)
    bad = "a\n::set-output name=state::ok\r\x1b[2J\u202e"
    edit_saved(work, lambda c: c["coverage"]["by_step"][0].update(broken_by=[bad]))
    code, out, _ = checked(monkeypatch, capsys, work)
    assert code == 1
    assert not any(line.lstrip().startswith("::") for line in out.splitlines())
    assert not set("\x1b\r\u202e") & set(out)


@pytest.mark.parametrize("whole", [False, True], ids=["a config", "a whole repo"])
def test_a_folder_made_to_look_like_a_git_folder_runs_nothing(
    saved, tmp_path, monkeypatch, capsys, whole
):
    """A pull request can lay the agent's folder out so that git takes it for a repo, and git runs
    what a repo's config names."""
    saved()
    work = check_fixtures.save(tmp_path / "mono", inside="agents/shop")
    assert checked(monkeypatch, capsys, work)[0] == 0
    check_fixtures.plant(work, tmp_path / "ran", whole)
    code, out, _ = checked(monkeypatch, capsys, work)
    assert not (tmp_path / "ran").exists()
    assert code == 1 and "out of date: " in out


# ----- the command line --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("args", "why"),
    [
        (["--check", "--min"], "--min needs a whole number"),
        (["--check", "--min", "101"], "--min needs a whole number"),
        (["--check", "--min", "-1"], "--min needs a whole number"),
        (["--check", "--min", "60%"], "--min needs a whole number"),
        (["--min", "60"], "--min goes with --check"),
        (["--check", "--results", "x.json"], "counts no --results file"),
    ],
)
def test_flags_it_does_not_take(tmp_path, monkeypatch, capsys, args, why):
    monkeypatch.chdir(tmp_path)
    assert run_cli(monkeypatch, "coverage", *args) == 2
    assert why in " ".join(capsys.readouterr().err.split())


def test_the_help_screen_names_it(monkeypatch, capsys):
    assert run_cli(monkeypatch, "--help") == 0
    assert "  evals++ coverage --check  " in capsys.readouterr().out
