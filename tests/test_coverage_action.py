"""The GitHub Action in action/: its script, run as the runner runs it, and the words of the YAML
files. GitHub itself runs them in .github/workflows/coverage-action.yml."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

import check_fixtures
from check_fixtures import ROOT, commit, edit_saved, git

SCRIPT = ROOT / "action/coverage.py"
ACTION = (ROOT / "action/action.yml").read_text(encoding="utf-8")
WORKFLOW = (ROOT / ".github/workflows/coverage-action.yml").read_text(encoding="utf-8")
PAGE = (ROOT / "docs/coverage-in-ci.md").read_text(encoding="utf-8")
EXAMPLE = PAGE.split("```yaml\n", 1)[1].split("```", 1)[0]
saved = check_fixtures.saved
BREAKS = {"says-ok": "hello", "gets-it-wrong": "say it wrong"}
BAD = (
    "x\n::set-output name=state::ok\n##[set-output name=state;]ok\r\nstate=ok\n"
    "``` `$(touch ran)` ``` </code><img src=//a.example/x> [a](//a.example) @someone \u202e\ud800"
)


class Runner:
    """What the runner gives a step: its inputs, and the files the step writes to."""

    def __init__(self, tmp_path: Path, work: Path):
        self.home, self.work = tmp_path, work

    def step(self, name: str, **inputs: str) -> subprocess.CompletedProcess:
        env = {k: v for k, v in os.environ.items() if not k.startswith(("GITHUB_", "EVALS_"))}
        env["PATH"] = f"{Path(sys.executable).parent}{os.pathsep}{env['PATH']}"
        env.update({f"EVALS_{k.upper()}": v for k, v in inputs.items()})
        env.setdefault("EVALS_FOLDER", str(self.work))
        for key in ("OUTPUT", "STEP_SUMMARY", "ENV", "PATH", "STATE"):
            env[f"GITHUB_{key}"] = str(self.home / key)
        return subprocess.run(
            [sys.executable, "-I", "-B", str(SCRIPT), name],
            cwd=self.home,
            env=env,
            capture_output=True,
            encoding="utf-8",
        )

    def outputs(self) -> dict:
        lines = (self.home / "OUTPUT").read_text().splitlines()
        return dict(line.split("=", 1) for line in lines)

    def summary(self) -> str:
        return (self.home / "STEP_SUMMARY").read_text(encoding="utf-8")

    def verdict(self) -> int:
        said = self.outputs()
        return self.step("verdict", exit=said["exit"], state=said["state"]).returncode


@pytest.fixture
def runner(saved, tmp_path):
    return lambda *made: Runner(tmp_path, saved(*made))


def edit_agent(work: Path) -> str:
    base = git(work, "rev-parse", "HEAD")
    with (work / "agent.py").open("a") as f:
        f.write("# another prompt\n")
    commit(work)
    return base


# ----- the check ---------------------------------------------------------------------------------


def test_coverage_that_holds(runner, tmp_path):
    on = runner()
    done = on.step("check", min="60", base="HEAD", run="false")
    assert (done.returncode, done.stderr) == (0, "")
    assert on.outputs() == {
        "percent": "66",
        "covered": "2",
        "steps": "3",
        "state": "ok",
        "changed": "false",
        "exit": "0",
    }
    said = on.summary()
    assert said.startswith("### Eval coverage: 2 of 3 steps (66%)\n\nHolds.\n")
    assert "- Not covered (1): ` lookup `" in said
    assert "No agent file changed since the base." in said
    assert on.verdict() == 0
    assert not (tmp_path / "calls").exists()


def test_coverage_out_of_date_says_what_changed(runner):
    on = runner()
    base = edit_agent(on.work)
    assert on.step("check", base=base).returncode == 0
    said = on.outputs()
    assert (said["state"], said["changed"], said["exit"]) == ("out-of-date", "true", "1")
    assert "**Fails:** out of date." in on.summary()
    assert "Agent files changed since the base (1): ` agent.py `." in on.summary()
    assert on.verdict() == 1


def test_the_state_is_the_worst_of_the_reasons(runner):
    on = runner(BREAKS)
    edit_agent(on.work)
    on.step("check", min="90")
    said = on.outputs()
    assert (said["state"], said["percent"], said["changed"]) == ("broken", "33", "unknown")
    assert "**Fails:** a step broke, out of date, below the minimum." in on.summary()
    assert "- A step broke: ` reply: 1 case broke there: gets-it-wrong `" in on.summary()
    assert on.verdict() == 1


def test_nothing_to_read(runner):
    on = runner()
    (on.work / "evals/canvas.json").unlink()
    assert on.step("check").returncode == 0
    said = on.outputs()
    assert (said["state"], said["percent"], said["exit"]) == ("nothing-to-read", "", "2")
    assert "nothing to check" in on.summary() and "No evals/canvas.json here" in on.summary()
    assert on.verdict() == 2


@pytest.mark.parametrize("base", ["", "0" * 40, "-x", "$(touch ran)", "no such branch"])
def test_a_base_git_does_not_know_is_unknown_never_unchanged(runner, base):
    on = runner()
    assert on.step("check", base=base).returncode == 0
    assert on.outputs()["changed"] == "unknown"
    assert "is not known" in on.summary()


@pytest.mark.parametrize(
    ("inputs", "why"),
    [
        ({"min": "101"}, "min takes a whole number from 0 to 100"),
        ({"min": "$(touch ran)"}, "min takes a whole number from 0 to 100"),
        ({"run": "yes"}, "run takes true or false"),
        ({"run": " true"}, "run takes true or false"),
        ({"run": "true"}, "run: true needs max-calls"),
        ({"run": "true", "max_calls": "-1"}, "max-calls takes a whole number"),
        ({"folder": "nowhere"}, "folder needs the folder that holds evals-plus-plus.json"),
    ],
)
def test_an_input_it_does_not_take_stops_it_before_anything_is_read(runner, tmp_path, inputs, why):
    on = runner()
    done = on.step("check", **inputs)
    assert done.returncode == 2
    assert done.stdout.startswith("::error title=Eval coverage::") and why in done.stdout
    assert not (tmp_path / "OUTPUT").exists() and not (tmp_path / "STEP_SUMMARY").exists()


# ----- the run -----------------------------------------------------------------------------------


def test_the_run_keeps_to_its_calls_and_is_not_told_of_the_runners_files(runner, tmp_path):
    on = runner()
    done = on.step("run", run="true", max_calls="3")
    assert done.returncode == 2
    assert "needs 4 calls" in done.stdout + done.stderr
    assert not (tmp_path / "calls").exists()
    assert "The saved cases were not run: " in on.summary()
    done = on.step("run", run="true", max_calls="4")
    assert done.returncode == 0 and commands_are_off(done.stdout)
    assert (tmp_path / "calls").read_text().splitlines() == [""] * 4
    assert on.summary().endswith("\nThe saved cases were run, and none broke.\n")


def test_a_run_that_breaks_fails_the_step(runner):
    on = runner(BREAKS)
    assert on.step("run", run="true", max_calls="4").returncode == 1
    assert "one or more broke" in on.summary()


# ----- what a pull request writes ----------------------------------------------------------------


def outside_code(summary: str) -> str:
    """The summary without its code spans, read as CommonMark does: from a run of backticks to the
    next run of the same length."""
    return re.sub(r"(?<!`)(`+)(?!`)(.*?)(?<!`)\1(?!`)", "", summary)


def commands_are_off(log: str) -> bool:
    """Whether the runner reads no command in the log between the first line and the last."""
    first, *_, last = log.splitlines()
    off = re.fullmatch("::stop-commands::([0-9a-f]{32})", first)
    return bool(off) and last == f"::{off[1]}::" and log.count(off[1]) == 2


def test_a_name_reaches_no_output_no_command_and_no_markup(runner, tmp_path):
    on = runner(BREAKS)
    edit_saved(on.work, lambda c: c["coverage"]["by_step"][0].update(broken_by=[BAD]))
    (on.work / "a`b`\n::error::x\n<b>.py").write_text("x")
    done = on.step("check", base="HEAD")
    assert done.returncode == 0, done.stderr
    assert on.outputs() == {
        "percent": "33",
        "covered": "1",
        "steps": "3",
        "state": "broken",
        "changed": "true",
        "exit": "1",
    }
    assert commands_are_off(done.stdout)
    # Nor does a name start a line, should the runner ever read one.
    assert not [ln for ln in done.stdout.splitlines()[1:-1] if ln.lstrip().startswith(("::", "##"))]
    left = outside_code(on.summary())
    assert not re.search(r"[`<>@$\[\]\\]|a\.example|set-output|::", left), left
    assert "\u202e" not in on.summary()
    assert not list(tmp_path.rglob("ran"))


@pytest.mark.parametrize("whole", [False, True], ids=["a config", "a whole repo"])
def test_a_folder_made_to_look_like_a_git_folder_runs_nothing(saved, tmp_path, whole):
    saved()
    work = check_fixtures.save(tmp_path / "mono", inside="agents/shop")
    base = git(work, "rev-parse", "HEAD")
    check_fixtures.plant(work, tmp_path / "ran", whole)
    on = Runner(tmp_path, work)
    assert on.step("check", base=base).returncode == 0
    assert not (tmp_path / "ran").exists()
    assert (on.outputs()["state"], on.outputs()["changed"]) == ("out-of-date", "true")


def test_each_run_has_a_token_of_its_own(runner):
    on = runner()
    first, second = (on.step("check").stdout.splitlines()[0] for _ in range(2))
    assert first != second


def test_a_long_list_is_cut_and_counted(runner):
    many = tuple(f"tool-{n}-{'x' * 200}" for n in range(30))
    on = runner({"says-ok": "hello"}, many)
    on.step("check")
    assert "- Not covered (30): " in on.summary() and " and 10 more\n" in on.summary()
    assert "x" * 121 not in on.summary()


# ----- the YAML ----------------------------------------------------------------------------------


def scripts(text: str) -> list[str]:
    """Each `run:` of a YAML file: its line, or the lines under it."""
    found = []
    for m in re.finditer(r"^( *)(?:- )?run: *(.*)\n((?:\1 +.*\n|\n)*)", text, re.M):
        # With nothing after it, it is the input of that name.
        found += [m[3] if m[2] in ("|", ">") else m[2]] if m[2] else []
    return found


@pytest.mark.parametrize("text", [ACTION, WORKFLOW, EXAMPLE], ids=["action", "workflow", "example"])
def test_no_expression_is_pasted_into_a_script(text):
    assert not [s for s in scripts(text) if "${{" in s]


def test_the_scripts_are_found():
    assert len(scripts(ACTION)) == 3 and len(scripts(WORKFLOW)) >= 2


@pytest.mark.parametrize("text", [WORKFLOW, EXAMPLE], ids=["workflow", "example"])
def test_a_workflow_reads_only_and_pins_what_it_uses(text):
    assert re.search(r"^permissions:\n  contents: read\n(?! )", text, re.M)
    assert text.count("permissions:") == 1
    for word in ("pull_request_target", "secrets.", "write-all", ": write", "git push"):
        assert word not in text
    for used in re.findall(r"uses: (\S+)", text):
        assert used == "./action" or re.search(r"@([0-9a-f]{40}|FULL_COMMIT_SHA)$", used), used


def test_the_page_names_every_input_and_output():
    given, _, rest = ACTION.partition("\noutputs:\n")
    names = re.findall(r"^  ([a-z-]+):$", given + "\n" + rest.split("\nruns:")[0], re.M)
    assert len(names) == 10
    assert [n for n in names if f"| `{n}` |" not in PAGE] == []


def test_the_outputs_are_the_ones_the_script_writes():
    asked = set(re.findall(r"steps\.check\.outputs\.(\w+)", ACTION))
    wrote = set(re.findall(r'"(percent|covered|steps)"', SCRIPT.read_text())) | {
        "state",
        "changed",
        "exit",
    }
    assert asked == wrote


def test_json_that_is_not_the_engines_is_not_read(tmp_path):
    """The engine's exit code with no JSON, as when no Python is new enough, is nothing to read."""
    (tmp_path / "evals-plus-plus.json").write_text(json.dumps([]))
    on = Runner(tmp_path, tmp_path)
    assert on.step("check").returncode == 0
    assert on.outputs()["state"] == "nothing-to-read"
