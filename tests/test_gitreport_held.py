"""The report branch: only a rebase or bisect of that branch blocks it, and the refusal says
where."""

from __future__ import annotations

from pathlib import Path

import pytest

import test_gitreport
from evals_plus_plus import gitreport
from evals_plus_plus.gitreport import BRANCH, REF, commit_report
from test_gitreport import clash_on_app, detached, git, new_repo, refused, save_report

# Only the temp repo's own git config counts, as in the branch's own tests.
no_machine_git = test_gitreport.no_machine_git


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    r = new_repo(tmp_path / "repo")
    save_report(r)
    return r


def bisect_on(where: Path, branch: str, good: str) -> None:
    for step in ("two", "three"):
        (where / f"{step}.txt").write_text(f"{step}\n")
        git(where, "add", f"{step}.txt")
        git(where, "commit", "-qm", step)
    git(where, "bisect", "start", branch, good)
    assert detached(where)


@pytest.mark.parametrize(
    "branch", ["other", "evals-plus-plus/report-old", "evals-plus-plus/reports"]
)
@pytest.mark.parametrize("held", ["rebase", "bisect"])
def test_a_rebase_or_bisect_of_another_branch_does_not_block_the_report(
    tmp_path, repo, monkeypatch, branch, held
):
    monkeypatch.setenv("GIT_EDITOR", "true")
    good = git(repo, "rev-parse", "HEAD").strip()
    other = tmp_path / "other"
    git(repo, "worktree", "add", "-q", "-b", branch, str(other))
    if held == "rebase":
        clash_on_app(repo, other)
        git(other, "rebase", "main", ok=False)
        assert detached(other)
    else:
        bisect_on(other, branch, good)

    done = commit_report("evals++ report: 0% coverage", repo)

    assert git(repo, "rev-parse", REF).strip() == done.sha
    assert git(repo, "rev-parse", f"{done.sha}^").strip() == git(repo, "rev-parse", "HEAD").strip()


def test_a_rebase_of_the_branch_in_this_worktree_says_here(repo, monkeypatch):
    monkeypatch.setenv("GIT_EDITOR", "true")
    git(repo, "checkout", "-q", "-b", BRANCH)
    (repo / "app.py").write_text("print('there')\n")
    git(repo, "commit", "-qam", "there")
    git(repo, "checkout", "-q", "main")
    (repo / "app.py").write_text("print('here')\n")
    git(repo, "commit", "-qam", "here")
    git(repo, "checkout", "-q", BRANCH)
    git(repo, "rebase", "main", ok=False)
    assert detached(repo)

    e = refused(repo)

    assert e.reason == gitreport.CHECKED_OUT
    assert e.message.endswith(
        "is checked out here for a rebase, so it cannot move. "
        "Finish or abort the rebase here first."
    )


def test_a_bisect_of_the_branch_in_this_worktree_says_here(repo):
    good = git(repo, "rev-parse", "HEAD").strip()
    git(repo, "checkout", "-q", "-b", BRANCH)
    bisect_on(repo, BRANCH, good)

    e = refused(repo)

    assert e.reason == gitreport.CHECKED_OUT
    assert e.message.endswith(
        "is checked out here for a bisect, so it cannot move. "
        "End the bisect here with git bisect reset first."
    )
