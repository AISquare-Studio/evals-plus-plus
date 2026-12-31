"""Git is told which repo it is in, and never left to take a folder for one by its form: a commit
can carry HEAD, objects/, refs/ and a config, whose filters and programs git would then run."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from evals_plus_plus import gitcall
from evals_plus_plus.canvas import head_build
from evals_plus_plus.changed import fingerprint
from evals_plus_plus.engine import git_build
from test_canvas import make_folder
from test_changed import _own_git, commit, git, submodule  # noqa: F401
from test_coverage import THEIR_TEST
from test_coverage_badge import AGENT, READS, case
from test_engine import run_cli

ENGINE = Path(gitcall.__file__).parent
# As a git older than 2.38 behaves, which does not know the setting.
OLD = ("-c", "safe.bareRepository=all")


@pytest.fixture(autouse=True)
def _alone(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))


def planted(folder: Path, marker: Path, whole: bool) -> None:
    """Git's own files in `folder`, with nothing named .git: enough to pass for a repo, or a
    `whole` one with its index and objects. Whatever git runs from its config writes `marker`."""

    def says(name: str, then: str) -> str:
        return f'"echo {name} >> {marker}; {then}"'

    (folder / ".gitattributes").write_text("* filter=x diff=x\n")
    config = "[core]\n\trepositoryformatversion = 0\n\tworktree = .\n"
    if whole:
        git(folder, "init", "--quiet")
        commit(folder)
        for path in (folder / ".git").iterdir():
            if path.name not in ("config", "hooks"):
                path.rename(folder / path.name)
        shutil.rmtree(folder / ".git")
        config += f"\tbare = false\n\tfsmonitor = {says('fsmonitor', 'false')}\n"
    else:
        (folder / "HEAD").write_text("ref: refs/heads/main\n")
        for name in ("objects", "refs"):
            (folder / name).mkdir()
            (folder / name / "keep").write_text("")
    hook = folder / "planted-hooks" / "reference-transaction"
    hook.parent.mkdir()
    hook.write_text(f"#!/bin/sh\necho hook >> {marker}\n")
    hook.chmod(0o755)
    config += f"\thooksPath = {hook.parent.name}\n"
    config += f'[filter "x"]\n\tclean = {says("clean", "cat")}\n'
    config += f"[diff]\n\texternal = {says('external', 'true')}\n"
    config += f'[diff "x"]\n\ttextconv = {says("textconv", "cat")}\n'
    (folder / "config").write_text(config)


@pytest.fixture(params=[False, True], ids=["its form", "a whole repo"])
def carried(tmp_path, monkeypatch, request) -> tuple[Path, Path]:
    """A clone of a repo whose folder `agent` carries a planted one, and the marker's place."""
    tools = {"refund": READS, "send_email": READS}
    folder = make_folder(
        tmp_path / "made", tools, {"a": case("hello")}, command=[sys.executable, "agent.py"]
    )
    (folder / "agent.py").write_text(AGENT)
    (folder / "tests").mkdir()
    (folder / "tests" / "test_agent.py").write_text(THEIR_TEST)
    marker = tmp_path / "marker"
    planted(folder, marker, request.param)
    outer = tmp_path / "outer"
    outer.mkdir()
    git(outer, "init", "--quiet")
    shutil.move(str(folder), str(outer / "agent"))
    commit(outer)
    marker.unlink(missing_ok=True)
    git(tmp_path, "clone", "--quiet", "--depth", "1", f"file://{outer}", "clone")
    agent = tmp_path / "clone" / "agent"
    monkeypatch.chdir(agent)
    assert not marker.exists() and (agent / "config").is_file() and (agent / "refs").is_dir()
    return agent, marker


COMMANDS = [
    "coverage", "coverage --json", "changed --base HEAD", "report", "canvas",
    "run", "run --changed", "changed --base HEAD", "coverage", "report --json", "report --write",
    "report --commit", "fix --count", "fix --copy", "complaint --home", "complaint --check x.json",
]  # fmt: skip


@pytest.mark.parametrize("guards", ["both", "old git", "no repo around"])
def test_nothing_a_folder_carries_is_run_by_any_command(
    carried, tmp_path, monkeypatch, capsys, guards
):
    agent, marker = carried
    # The plant works: git left to itself takes the folder for a repo and runs what it says.
    git(agent, *OLD, "hash-object", "--", "agent.py")
    assert "clean" in marker.read_text()
    marker.unlink()
    if guards != "both":
        monkeypatch.setattr(gitcall, "EXPLICIT", OLD)
    if guards == "no repo around":
        shutil.rmtree(tmp_path / "clone" / ".git")
    codes = {}
    for args in COMMANDS:
        (agent / "agent.py").touch()  # so git has to look at the file, not at its own notes
        codes[args] = run_cli(monkeypatch, *args.split())
        assert not marker.exists(), (args, marker.read_text())
    out = capsys.readouterr().out
    assert codes["run"] == codes["coverage"] == codes["report --write"] == 0
    if guards == "no repo around":
        assert codes["report --commit"] == codes["fix --count"] == 2
        assert head_build(agent) is None and git_build() is None
        assert fingerprint(agent) == ("", "this folder is not in a git repo")
    else:
        assert codes["report --commit"] == codes["fix --copy"] == 0
        assert "no agent file differs from HEAD" in " ".join(out.split())
        sha = git(tmp_path / "clone", "rev-parse", "--short", "HEAD")
        assert head_build(agent) == sha and git_build().startswith(sha)
        assert git(tmp_path / "clone", "rev-parse", "evals-plus-plus/report^") == git(
            tmp_path / "clone", "rev-parse", "HEAD"
        )
        assert re.fullmatch("[0-9a-f]{64}", fingerprint(agent)[0])
    assert not marker.exists()


def test_an_empty_git_folder_does_not_hand_the_question_to_the_folders_form(carried, monkeypatch):
    # Git passes over a .git that is no repo and looks at the folder itself.
    agent, marker = carried
    (agent / ".git").mkdir()
    monkeypatch.setattr(gitcall, "EXPLICIT", OLD)
    assert fingerprint(agent) == ("", "this folder is not in a git repo")
    assert head_build(agent) is None
    assert not marker.exists()


# ----- what keeps working ----------------------------------------------------------------------


@pytest.fixture
def places(tmp_path) -> dict[str, Path]:
    work = tmp_path / "work"
    work.mkdir()
    git(work, "init", "--quiet")
    commit(work, **{"agent.py": "x\n", "app__deep__a.py": "x\n", ".gitignore": "*.log\n"})
    submodule(work, "kit", **{"tool.py": "x\n", "src__b.py": "x\n"})
    commit(work)
    git(work, "worktree", "add", "--quiet", "-b", "other", str(tmp_path / "linked"))
    commit(tmp_path / "linked", **{"agent.py": "other\n"})
    (tmp_path / "way-in").symlink_to(work / "app")
    (work / "app" / "deep" / "new.py").write_text("new\n")
    return {
        "top": work,
        "subfolder": work / "app" / "deep",
        "linked worktree": tmp_path / "linked",
        "in a linked worktree": tmp_path / "linked" / "app",
        "submodule": work / "kit",
        "in a submodule": work / "kit" / "src",
        "through a link": tmp_path / "way-in",
    }


ASKED = [
    "rev-parse --show-toplevel", "rev-parse --show-prefix", "rev-parse --short HEAD",
    "rev-parse --is-inside-work-tree", "status --porcelain", "ls-files -s",
    "ls-files --others --exclude-standard", "check-ignore -q --no-index a.log",
    "check-ignore -q --no-index a.py", "worktree list --porcelain", "diff HEAD --raw",
]  # fmt: skip


def test_git_answers_as_it_does_when_it_finds_the_repo_itself(places):
    for name, place in places.items():
        for args in ASKED:
            plain = subprocess.run(["git", *args.split()], cwd=place, capture_output=True)
            ours = gitcall.run(args.split(), cwd=place, capture_output=True)
            said = (plain.returncode, plain.stdout, plain.stderr)
            assert (ours.returncode, ours.stdout, ours.stderr) == said, (name, args)


def test_a_repo_named_by_a_hook_is_taken_as_named(places, monkeypatch):
    work, linked = places["top"], places["linked worktree"]
    monkeypatch.setenv("GIT_DIR", str(work / ".git" / "worktrees" / "linked"))
    monkeypatch.chdir(linked)
    assert git_build() == git(linked, "rev-parse", "--short", "HEAD")
    # A submodule is asked itself, whatever repo the hook runs in.
    monkeypatch.setenv("GIT_DIR", ".git")
    monkeypatch.chdir(work)
    assert head_build(work) == git(work, "rev-parse", "--short", "HEAD")


def test_a_repo_of_another_owner_is_refused_as_git_refuses_it(places, monkeypatch):
    # Git checks the owner only of a repo it finds, not of one it is given.
    monkeypatch.setenv("GIT_TEST_ASSUME_DIFFERENT_OWNER", "1")
    monkeypatch.setattr(gitcall, "_opened", {})
    done = gitcall.run(["rev-parse", "HEAD"], cwd=places["top"], capture_output=True, text=True)
    assert done.returncode == 128 and "dubious ownership" in done.stderr
    assert head_build(places["top"]) is None


def test_a_repo_beyond_a_ceiling_or_in_its_own_git_folder_is_no_repo(places, monkeypatch):
    deep = places["subfolder"]
    assert gitcall.run(["rev-parse"], cwd=deep, capture_output=True).returncode == 0
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(deep.parent))
    done = gitcall.run(["rev-parse"], cwd=deep, capture_output=True, text=True)
    assert (done.returncode, done.stderr) == (128, gitcall.NOT_A_REPO)
    inside = gitcall.run(["status"], cwd=places["top"] / ".git" / "refs", capture_output=True)
    assert inside.returncode == 128 and b"work tree" in inside.stderr


def test_the_repos_own_filters_and_line_ends_stay_as_git_has_them(places, tmp_path):
    work = places["top"]
    before = fingerprint_of(work)
    git(tmp_path, "-c", "protocol.file.allow=always", "clone", "--quiet",
        "-c", "core.autocrlf=true", str(work), "crlf")  # fmt: skip
    crlf = tmp_path / "crlf"
    git(crlf, "-c", "protocol.file.allow=always", "submodule", "update", "--quiet", "--init")
    assert (crlf / "agent.py").read_bytes() == b"x\r\n"
    (crlf / "agent.py").touch()
    assert fingerprint_of(crlf) == before
    # A filter the developer set runs, as it does for git add.
    (work / ".gitattributes").write_text("agent.py filter=own\n")
    git(work, "config", "filter.own.clean", "sed s/x/filtered/")
    (work / "agent.py").touch()
    ran = gitcall.run(["hash-object", "--", "agent.py"], cwd=work, capture_output=True, text=True)
    want = subprocess.run(
        ["git", "hash-object", "--stdin"], input="filtered\n", capture_output=True, text=True
    )
    assert ran.stdout == want.stdout


def fingerprint_of(work: Path) -> str:
    (work / "app" / "deep" / "new.py").unlink(missing_ok=True)
    config = {"agent": {"command": [sys.executable, "agent.py"], "tools": {}}}
    (work / "evals-plus-plus.json").write_text(json.dumps(config))
    said, why = fingerprint(work)
    assert said, why
    return said


def test_no_other_code_of_the_engine_calls_git():
    a_call = re.compile(r"""\[\s*["']git["']""")
    calls = {p.name for p in ENGINE.glob("*.py") if a_call.search(p.read_text(encoding="utf-8"))}
    assert calls == {"gitcall.py"}
    for name in ("changed", "canvas", "engine", "complaint", "fix", "gitreport"):
        assert "gitcall.run(" in (ENGINE / f"{name}.py").read_text(encoding="utf-8"), name
