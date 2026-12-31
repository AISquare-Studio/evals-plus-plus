"""A small agent in a git repo with its coverage saved and committed, for the tests of
`evals++ coverage --check` and of the GitHub Action that runs it."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
LAUNCHER = ROOT / "plugins/claude-code/scripts/evals-plus-plus"
# It notes each call in a file outside the repo, and what the runner's own files are to it.
AGENT = """\
import json, os, sys
with open(os.environ["CALLS"], "a") as log:
    log.write(" ".join(sorted(k for k in os.environ if k.startswith("GITHUB_"))) + "\\n")
q = json.load(sys.stdin)["input"]
tools = [{"name": "create_ticket"}] if "ticket" in q else []
print(json.dumps({"output": "sorry" if "wrong" in q else "ok", "tool_calls": tools}))
"""
TOOLS = ("create_ticket", "lookup")
CASES = {"says-ok": "hello", "opens-a-ticket": "open a ticket"}


def git(work: Path, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=work, capture_output=True, text=True, check=True)
    return done.stdout.strip()


def commit(work: Path) -> str:
    git(work, "add", "--all")
    git(work, "commit", "--quiet", "--allow-empty", "-m", "x")
    return git(work, "rev-parse", "HEAD")


def write(work: Path, cases: dict[str, str], tools: tuple[str, ...] = TOOLS) -> None:
    (work / "evals/cases").mkdir(parents=True)
    (work / "agent.py").write_text(AGENT)
    agent = {
        "command": [Path(sys.executable).name, "agent.py"],
        "tools": {t: {"changes": False} for t in tools},
    }
    (work / "evals-plus-plus.json").write_text(json.dumps({"agent": agent}))
    for name, said in cases.items():
        case = {"input": said, "checks": [{"type": "contains", "value": "ok"}]}
        (work / f"evals/cases/{name}.json").write_text(json.dumps(case))


def engine(work: Path, *args: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "PATH": f"{Path(sys.executable).parent}{os.pathsep}{os.environ['PATH']}"}
    return subprocess.run(
        ["sh", str(LAUNCHER), *args], cwd=work, env=env, capture_output=True, text=True
    )


def save(
    top: Path, cases: dict[str, str] = CASES, tools: tuple[str, ...] = TOOLS, inside: str = "."
) -> Path:
    """The repo at `top` after a run, `report --write` and a commit, as a fresh checkout has it.
    Its agent is kept in the folder `inside`, which is given back."""
    work = top / inside
    write(work, cases, tools)
    git(top, "init", "--quiet")
    commit(top)
    assert engine(work, "run", "--exit-zero").returncode == 0
    done = engine(work, "report", "--write")
    assert done.returncode == 0, done.stderr
    commit(top)
    shutil.rmtree(work / ".evals-plus-plus")
    return work


def plant(work: Path, marker: Path, whole: bool) -> None:
    """Lay the folder `work` out as a git folder of its own, as a pull request can with files alone:
    none is called .git. Its config names commands for git to run, and each makes `marker`. With
    `whole` it holds an index and objects too."""
    if whole:
        shutil.copytree(work, marker.parent / "made")
        made = marker.parent / "made"
        git(made, "init", "--quiet")
        commit(made)
        for name in ("HEAD", "index", "objects", "refs"):
            held = made / ".git" / name
            (shutil.copytree if held.is_dir() else shutil.copy)(held, work / name)
    else:
        for name in ("objects", "refs/heads"):
            (work / name).mkdir(parents=True)
            (work / name / "keep").write_text("x")
        (work / "HEAD").write_text("ref: refs/heads/main\n")
    run = f"touch '{marker}'; cat"
    (work / "config").write_text(
        "[core]\n\trepositoryformatversion = 0\n\tbare = false\n\tworktree = .\n"
        f'\tfsmonitor = "{run}"\n[filter "x"]\n\tclean = "{run}"\n\tsmudge = "{run}"\n'
        f'[diff]\n\texternal = "{run}"\n[diff "x"]\n\ttextconv = "{run}"\n'
    )
    (work / ".gitattributes").write_text("* filter=x diff=x\n")


# Each saved repo, built once in a process and copied for each test.
_built: dict[str, Path] = {}


@pytest.fixture
def saved(tmp_path, tmp_path_factory, monkeypatch):
    """`saved()`: a copy of the repo with its coverage saved: 2 of 3 steps, none broken. Other
    cases and tools make another repo."""
    for name in ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM"):
        monkeypatch.setenv(name, os.devnull)
    for who in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{who}_NAME", "t")
        monkeypatch.setenv(f"GIT_{who}_EMAIL", "t@localhost")
    monkeypatch.setenv("CALLS", str(tmp_path / "calls"))

    def make(cases: dict[str, str] = CASES, tools: tuple[str, ...] = TOOLS) -> Path:
        key = json.dumps([cases, tools])
        if key not in _built:
            _built[key] = tmp_path_factory.mktemp("saved") / "repo"
            _built[key].mkdir()
            save(_built[key], cases, tools)
            (tmp_path / "calls").unlink()
        shutil.copytree(_built[key], tmp_path / "repo")
        return tmp_path / "repo"

    return make


def edit_saved(work: Path, change) -> None:
    """Edit evals/canvas.json by hand, as a pull request can."""
    path = work / "evals/canvas.json"
    data = json.loads(path.read_text())
    change(data)
    path.write_text(json.dumps(data))
