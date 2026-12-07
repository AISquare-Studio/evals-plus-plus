import os
import shlex
import subprocess
from pathlib import Path

import pytest

from evals_plus_plus import gitreport
from evals_plus_plus.gitreport import BRANCH, REF, NotCommitted, commit_report, report_message

# No dot after the at sign, so the repo's secret scan does not read it as an email.
NAME, EMAIL = "Tester", "tester@localhost"


def git(repo: Path, *args: str, ok: bool = True) -> str:
    done = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True)
    if ok:
        assert done.returncode == 0, done.stderr
    return done.stdout


def status(repo: Path) -> bytes:
    return subprocess.run(
        ["git", "status", "--porcelain=v2", "--branch"],
        cwd=repo,
        capture_output=True,
        check=True,
    ).stdout


def has_branch(repo: Path) -> bool:
    return bool(git(repo, "rev-parse", "--verify", "--quiet", REF, ok=False).strip())


@pytest.fixture(autouse=True)
def no_machine_git(tmp_path, monkeypatch):
    """Only the temp repo's own config counts: no global, system or inherited GIT_ setting."""
    for key in list(os.environ):
        if key.startswith("GIT_"):
            monkeypatch.delenv(key)
    monkeypatch.delenv("EMAIL", raising=False)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))


def new_repo(where: Path, identity: bool = True, evals: bool = True) -> Path:
    where.mkdir()
    git(where, "init", "-q")
    git(where, "symbolic-ref", "HEAD", "refs/heads/main")
    if identity:
        git(where, "config", "user.name", NAME)
        git(where, "config", "user.email", EMAIL)
    (where / "app.py").write_text("print('hi')\n")
    (where / ".gitignore").write_text("evals/*.log\n")
    if evals:
        (where / "evals" / "cases").mkdir(parents=True)
        (where / "evals" / "cases" / "refund.json").write_text('{"input": "x"}\n')
    git(where, "add", "-A")
    git(where, "-c", f"user.name={NAME}", "-c", f"user.email={EMAIL}", "commit", "-qm", "first")
    return where


def save_report(repo: Path, text: str = "one") -> None:
    (repo / "evals" / "canvas.json").write_text(f'{{"run": "{text}"}}\n')
    (repo / "evals" / "badge.svg").write_text(f"<svg>{text}</svg>\n")
    (repo / "evals" / "run.log").write_text("ignored\n")


@pytest.fixture
def repo(tmp_path) -> Path:
    r = new_repo(tmp_path / "repo")
    save_report(r)
    return r


@pytest.fixture
def busy(repo) -> Path:
    """A modified tracked file, a staged change and an untracked file, as someone mid-work."""
    (repo / "app.py").write_text("print('changed')\n")
    (repo / "notes.txt").write_text("staged\n")
    git(repo, "add", "notes.txt")
    (repo / "scratch.txt").write_text("untracked\n")
    return repo


def test_the_working_tree_index_head_and_branch_are_untouched(busy):
    before = status(busy)
    index = (busy / ".git" / "index").read_bytes()
    head, symref = git(busy, "rev-parse", "HEAD"), git(busy, "symbolic-ref", "HEAD")

    commit_report("evals++ report: 0% coverage", busy)

    assert (busy / ".git" / "index").read_bytes() == index
    assert status(busy) == before
    assert git(busy, "rev-parse", "HEAD") == head
    assert git(busy, "symbolic-ref", "HEAD") == symref == "refs/heads/main\n"
    assert (busy / "app.py").read_text() == "print('changed')\n"
    assert git(busy, "diff", "--cached", "--name-only") == "notes.txt\n"


def test_the_new_commit_sits_on_head_alone_and_the_branch_points_at_it(busy):
    head = git(busy, "rev-parse", "HEAD").strip()

    done = commit_report("evals++ report: 0% coverage", busy)

    assert done.branch == BRANCH
    assert done.parent == head
    assert git(busy, "rev-list", "--parents", "-n", "1", done.sha).split() == [done.sha, head]
    assert git(busy, "rev-parse", BRANCH).strip() == done.sha


def test_only_paths_under_evals_differ_from_head(busy):
    commit_report("evals++ report: 0% coverage", busy)

    changed = git(busy, "diff", "--name-only", "HEAD", BRANCH).split()
    assert changed == ["evals/badge.svg", "evals/canvas.json"]
    # Work in progress outside evals/ stays as HEAD has it.
    assert git(busy, "show", f"{BRANCH}:app.py") == "print('hi')\n"
    assert "notes.txt" not in git(busy, "ls-tree", "-r", "--name-only", BRANCH).split()


def test_uncommitted_case_edits_and_untracked_files_under_evals_go_on_the_branch(repo):
    (repo / "evals" / "cases" / "refund.json").write_text('{"input": "edited"}\n')
    (repo / "evals" / "notes.txt").write_text("mine\n")

    commit_report("evals++ report: 0% coverage", repo)

    assert git(repo, "show", f"{BRANCH}:evals/cases/refund.json") == '{"input": "edited"}\n'
    assert git(repo, "show", f"{BRANCH}:evals/notes.txt") == "mine\n"
    assert git(repo, "show", "HEAD:evals/cases/refund.json") == '{"input": "x"}\n'


def test_an_ignored_file_under_evals_stays_out(repo):
    commit_report("evals++ report: 0% coverage", repo)

    files = git(repo, "ls-tree", "-r", "--name-only", BRANCH).split()
    assert "evals/canvas.json" in files
    assert "evals/run.log" not in files


def test_a_report_file_gone_from_disk_is_gone_from_the_commit(repo):
    git(repo, "add", "evals/canvas.json")
    git(repo, "commit", "-qm", "keep the canvas")
    (repo / "evals" / "canvas.json").unlink()

    commit_report("evals++ report: 0% coverage", repo)

    assert git(repo, "diff", "--name-status", "HEAD", BRANCH).split() == [
        "A",
        "evals/badge.svg",
        "D",
        "evals/canvas.json",
    ]


def test_the_message_is_the_one_given(repo):
    msg = "evals++ report: 66% coverage, shop A1, desk A3"
    done = commit_report(msg, repo)
    assert git(repo, "log", "-1", "--format=%B", done.sha).strip() == msg
    assert git(repo, "log", "-1", "--format=%an <%ae>", done.sha).strip() == f"{NAME} <{EMAIL}>"


def test_a_second_call_starts_again_from_head_not_from_the_old_report(repo):
    first = commit_report("evals++ report: 0% coverage", repo)
    (repo / "app.py").write_text("print('two')\n")
    git(repo, "commit", "-qam", "second")
    head = git(repo, "rev-parse", "HEAD").strip()
    save_report(repo, "two")

    second = commit_report("evals++ report: 50% coverage", repo)

    assert second.sha != first.sha
    assert git(repo, "rev-list", "--parents", "-n", "1", second.sha).split() == [second.sha, head]
    ancestor = ["git", "merge-base", "--is-ancestor", first.sha, second.sha]
    assert subprocess.run(ancestor, cwd=repo).returncode == 1
    assert git(repo, "rev-parse", BRANCH).strip() == second.sha
    assert git(repo, "show", f"{BRANCH}:evals/canvas.json") == '{"run": "two"}\n'


def test_a_second_call_on_the_same_head_still_has_head_as_its_parent(repo):
    head = git(repo, "rev-parse", "HEAD").strip()
    first = commit_report("evals++ report: 0% coverage", repo)
    save_report(repo, "two")

    second = commit_report("evals++ report: 0% coverage", repo)

    assert git(repo, "rev-list", "--parents", "-n", "1", second.sha).split() == [second.sha, head]
    assert first.sha not in git(repo, "rev-list", second.sha).split()


def test_a_detached_head_stays_detached_where_it_was(repo):
    git(repo, "checkout", "-q", "--detach")
    head = git(repo, "rev-parse", "HEAD").strip()

    done = commit_report("evals++ report: 0% coverage", repo)

    assert done.parent == head
    assert git(repo, "rev-parse", "HEAD").strip() == head
    assert git(repo, "symbolic-ref", "-q", "HEAD", ok=False) == ""


def test_from_a_subfolder_its_own_evals_folder_goes_on_the_branch(repo):
    sub = repo / "agents" / "shop"
    sub.mkdir(parents=True)
    (sub / "evals").mkdir()
    (sub / "evals" / "canvas.json").write_text("{}\n")

    commit_report("evals++ report: 0% coverage", sub)

    assert git(repo, "diff", "--name-only", "HEAD", BRANCH).split() == [
        "agents/shop/evals/canvas.json"
    ]


def test_nothing_is_pushed_and_the_printed_command_pushes_every_report(tmp_path, repo):
    remote = tmp_path / "remote.git"
    git(tmp_path, "init", "-q", "--bare", str(remote))
    git(repo, "remote", "add", "origin", str(remote))

    first = commit_report("evals++ report: 0% coverage", repo)

    assert first.push == f"git push --force-with-lease origin {BRANCH}"
    assert git(repo, "ls-remote", "origin") == ""
    assert git(repo, "for-each-ref", "refs/remotes") == ""
    # The branch restarts from HEAD each time, so a plain push of the next report would be refused.
    git(repo, *shlex.split(first.push)[1:])
    save_report(repo, "two")
    second = commit_report("evals++ report: 0% coverage", repo)
    git(repo, *shlex.split(second.push)[1:])
    assert git(repo, "ls-remote", "origin", REF).split()[0] == second.sha


def test_the_push_command_names_the_only_remote_when_there_is_no_origin(tmp_path, repo):
    git(repo, "remote", "add", "team&co", str(tmp_path / "nowhere.git"))
    done = commit_report("evals++ report: 0% coverage", repo)
    assert done.push == f"git push --force-with-lease 'team&co' {BRANCH}"


def test_with_no_remote_the_push_command_names_none(repo):
    done = commit_report("evals++ report: 0% coverage", repo)
    assert done.remote is None
    assert done.push == f"git push --force-with-lease <remote> {BRANCH}"


def test_the_remote_named_is_the_one_in_the_push_command(tmp_path, repo):
    git(repo, "remote", "add", "origin", str(tmp_path / "remote.git"))
    done = commit_report("evals++ report: 0% coverage", repo)
    assert (done.remote, done.push) == ("origin", f"git push --force-with-lease origin {BRANCH}")


def refused(where: Path) -> NotCommitted:
    with pytest.raises(NotCommitted) as caught:
        commit_report("evals++ report: 0% coverage", where)
    assert "\n" not in caught.value.message
    assert str(caught.value) == caught.value.message
    return caught.value


def test_refuses_outside_a_git_repo(tmp_path):
    plain = tmp_path / "plain"
    (plain / "evals").mkdir(parents=True)
    e = refused(plain)
    assert e.reason == gitreport.NOT_A_REPO
    assert e.message == "This folder is not in a git repo, so the report cannot go on a branch."


def test_refuses_inside_the_git_folder(repo):
    assert refused(repo / ".git").reason == gitreport.NOT_A_REPO


def test_refuses_when_head_has_no_commit(tmp_path):
    empty = tmp_path / "empty"
    (empty / "evals").mkdir(parents=True)
    git(empty, "init", "-q")
    e = refused(empty)
    assert e.reason == gitreport.NO_COMMIT
    assert not has_branch(empty)


def test_refuses_with_no_evals_folder(tmp_path):
    bare = new_repo(tmp_path / "repo", evals=False)
    e = refused(bare)
    assert e.reason == gitreport.NO_EVALS
    assert "evals/" in e.message
    assert not has_branch(bare)


def test_refuses_when_evals_is_a_file(tmp_path):
    odd = new_repo(tmp_path / "repo", evals=False)
    (odd / "evals").write_text("not a folder\n")
    assert refused(odd).reason == gitreport.NO_EVALS


def test_refuses_when_the_branch_is_checked_out_in_another_worktree(tmp_path, repo):
    first = commit_report("evals++ report: 0% coverage", repo)
    other = tmp_path / "other"
    git(repo, "worktree", "add", "-q", str(other), BRANCH)
    before = status(repo)

    e = refused(repo)

    assert e.reason == gitreport.CHECKED_OUT
    assert f"in {other}" in e.message or f"in {os.path.realpath(other)}" in e.message
    assert git(repo, "rev-parse", BRANCH).strip() == first.sha
    assert status(repo) == before


def detached(worktree: Path) -> bool:
    return "# branch.head (detached)\n" in git(worktree, "status", "--porcelain=v2", "--branch")


def names(e: NotCommitted, worktree: Path, held: str) -> bool:
    return any(f"in {w} for a {held}," in e.message for w in (worktree, os.path.realpath(worktree)))


def clash_on_app(repo: Path, other: Path) -> None:
    """One commit on each side that changes the same line, so a rebase stops on it."""
    (other / "app.py").write_text("print('there')\n")
    git(other, "commit", "-qam", "there")
    (repo / "app.py").write_text("print('here')\n")
    git(repo, "commit", "-qam", "here")


@pytest.mark.parametrize("backend", ["--merge", "--apply"])
def test_refuses_while_the_branch_is_rebased_in_another_worktree(
    tmp_path, repo, monkeypatch, backend
):
    monkeypatch.setenv("GIT_EDITOR", "true")
    commit_report("evals++ report: 0% coverage", repo)
    other = tmp_path / "other"
    git(repo, "worktree", "add", "-q", str(other), BRANCH)
    clash_on_app(repo, other)
    git(other, "rebase", backend, "main", ok=False)
    assert detached(other)
    held, before = git(repo, "rev-parse", BRANCH), status(repo)

    e = refused(repo)

    assert e.reason == gitreport.CHECKED_OUT
    assert names(e, other, "rebase")
    assert git(repo, "rev-parse", BRANCH) == held
    assert status(repo) == before
    (other / "app.py").write_text("print('both')\n")
    git(other, "add", "app.py")
    git(other, "rebase", "--continue")
    assert git(other, "symbolic-ref", "HEAD") == REF + "\n"
    assert git(repo, "show", f"{BRANCH}:app.py") == "print('both')\n"


def test_refuses_while_the_branch_is_bisected_in_another_worktree(tmp_path, repo):
    good = git(repo, "rev-parse", "HEAD").strip()
    commit_report("evals++ report: 0% coverage", repo)
    other = tmp_path / "other"
    git(repo, "worktree", "add", "-q", str(other), BRANCH)
    for step in ("two", "three"):
        (other / f"{step}.txt").write_text(f"{step}\n")
        git(other, "add", f"{step}.txt")
        git(other, "commit", "-qm", step)
    git(other, "bisect", "start", BRANCH, good)
    assert detached(other)
    held, before = git(repo, "rev-parse", BRANCH), status(repo)

    e = refused(repo)

    assert e.reason == gitreport.CHECKED_OUT
    assert names(e, other, "bisect")
    assert git(repo, "rev-parse", BRANCH) == held
    assert status(repo) == before
    (repo / "agents" / "evals").mkdir(parents=True)
    assert refused(repo / "agents").reason == gitreport.CHECKED_OUT
    git(other, "bisect", "reset")
    assert git(other, "symbolic-ref", "HEAD") == REF + "\n"
    assert git(other, "rev-parse", "HEAD") == held


def test_refuses_from_a_linked_worktree_while_the_main_one_bisects_the_branch(tmp_path, repo):
    good = git(repo, "rev-parse", "HEAD").strip()
    git(repo, "checkout", "-q", "-b", BRANCH)
    for step in ("two", "three"):
        (repo / f"{step}.txt").write_text(f"{step}\n")
        git(repo, "add", f"{step}.txt")
        git(repo, "commit", "-qm", step)
    git(repo, "bisect", "start", BRANCH, good)
    assert detached(repo)
    side = tmp_path / "side"
    git(repo, "worktree", "add", "-q", "-b", "side", str(side), good)
    held = git(repo, "rev-parse", BRANCH)

    e = refused(side)

    assert e.reason == gitreport.CHECKED_OUT
    assert names(e, repo, "bisect")
    assert git(repo, "rev-parse", BRANCH) == held
    git(repo, "bisect", "reset")
    assert git(repo, "symbolic-ref", "HEAD") == REF + "\n"


def git_version() -> tuple[int, ...]:
    words = subprocess.run(["git", "--version"], capture_output=True, text=True).stdout.split()
    return tuple(int(n) for n in words[2].split(".")[:2] if n.isdigit())


@pytest.mark.skipif(git_version() < (2, 38), reason="git rebase --update-refs needs git 2.38")
def test_refuses_while_a_rebase_in_another_worktree_is_to_move_the_branch(
    tmp_path, repo, monkeypatch
):
    monkeypatch.setenv("GIT_EDITOR", "true")
    commit_report("evals++ report: 0% coverage", repo)
    other = tmp_path / "other"
    git(repo, "worktree", "add", "-q", "-b", "topic", str(other), BRANCH)
    clash_on_app(repo, other)
    git(other, "rebase", "--update-refs", "main", ok=False)
    assert detached(other)
    held, before = git(repo, "rev-parse", BRANCH), status(repo)

    e = refused(repo)

    assert e.reason == gitreport.CHECKED_OUT
    assert names(e, other, "rebase")
    assert git(repo, "rev-parse", BRANCH) == held
    assert status(repo) == before
    (other / "app.py").write_text("print('both')\n")
    git(other, "add", "app.py")
    git(other, "rebase", "--continue")
    assert git(other, "symbolic-ref", "HEAD") == "refs/heads/topic\n"
    # The person's rebase carried the report branch onto main, as they asked it to.
    assert git(repo, "rev-parse", f"{BRANCH}~1") == git(repo, "rev-parse", "main")


def test_refuses_when_the_branch_is_checked_out_here(repo):
    git(repo, "checkout", "-q", "-b", BRANCH)
    e = refused(repo)
    assert e.reason == gitreport.CHECKED_OUT
    assert "checked out here" in e.message


def test_the_refusal_names_this_worktree_here_and_that_one_elsewhere(tmp_path, repo):
    git(repo, "checkout", "-q", "-b", BRANCH)
    assert refused(repo).message == (
        f"The branch {BRANCH} is checked out here, so it cannot move. "
        "Switch this worktree to another branch."
    )
    git(repo, "checkout", "-q", "main")
    git(repo, "worktree", "add", "-q", str(tmp_path / "other"), BRANCH)
    assert refused(repo).message.endswith(
        ", so it cannot move. Switch that worktree to another branch."
    )


@pytest.mark.parametrize("keep", [None, "user.name", "user.email"])
def test_refuses_without_both_a_user_name_and_email(tmp_path, monkeypatch, keep):
    nobody = new_repo(tmp_path / "repo", identity=False)
    save_report(nobody)
    if keep:
        git(nobody, "config", keep, NAME if keep == "user.name" else EMAIL)
    # git would otherwise guess the email from this, or from the host name.
    monkeypatch.setenv("EMAIL", EMAIL)

    e = refused(nobody)

    assert e.reason == gitreport.NO_IDENTITY
    assert not has_branch(nobody)


def test_an_identity_from_the_environment_is_enough(tmp_path, monkeypatch):
    nobody = new_repo(tmp_path / "repo", identity=False)
    save_report(nobody)
    for who in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{who}_NAME", NAME)
        monkeypatch.setenv(f"GIT_{who}_EMAIL", EMAIL)
    assert commit_report("evals++ report: 0% coverage", nobody).sha


def test_refuses_when_git_ignores_the_whole_evals_folder(repo):
    (repo / ".git" / "info" / "exclude").write_text("evals/\n")
    e = refused(repo)
    assert e.reason == gitreport.EVALS_IGNORED
    assert not has_branch(repo)


def test_a_git_failure_is_one_line_and_moves_nothing(repo):
    # A branch named like the report branch's folder blocks the report branch's ref.
    git(repo, "branch", "evals-plus-plus")
    before = status(repo)
    e = refused(repo)
    assert e.reason == gitreport.GIT_FAILED
    assert e.message.startswith("git could not make the report commit: ")
    assert status(repo) == before
    assert not has_branch(repo)


def moved_by_someone_else_before_the_write(monkeypatch, repo: Path, to: str) -> None:
    """Between reading the branch and moving it, another writer points it at `to`."""
    real = gitreport._must

    def must(args, cwd, env=None):
        if args[0] == "update-ref":
            git(repo, "update-ref", REF, to)
        return real(args, cwd, env)

    monkeypatch.setattr(gitreport, "_must", must)


def test_a_branch_moved_since_it_was_read_is_left_where_it_was_moved(monkeypatch, repo):
    commit_report("evals++ report: 0% coverage", repo)
    theirs = git(repo, "rev-parse", "HEAD").strip()
    save_report(repo, "two")
    moved_by_someone_else_before_the_write(monkeypatch, repo, theirs)

    assert refused(repo).reason == gitreport.GIT_FAILED
    assert git(repo, "rev-parse", REF).strip() == theirs


def test_a_branch_made_since_it_was_read_as_missing_is_left_as_made(monkeypatch, repo):
    theirs = git(repo, "rev-parse", "HEAD").strip()
    moved_by_someone_else_before_the_write(monkeypatch, repo, theirs)

    assert refused(repo).reason == gitreport.GIT_FAILED
    assert git(repo, "rev-parse", REF).strip() == theirs


def test_every_refusal_has_its_own_reason():
    reasons = [
        gitreport.NOT_A_REPO,
        gitreport.NO_COMMIT,
        gitreport.NO_EVALS,
        gitreport.CHECKED_OUT,
        gitreport.NO_IDENTITY,
        gitreport.EVALS_IGNORED,
        gitreport.GIT_FAILED,
    ]
    assert len(set(reasons)) == len(reasons)


def test_the_message_names_the_coverage_and_each_agents_level():
    canvas = {
        "coverage": {"covered": 2, "steps": 3, "percent": 66},
        "agents": [{"name": "shoe-shop-support", "level": "A1"}, {"name": "desk", "level": "A3"}],
    }
    assert report_message(canvas) == "evals++ report: 66% coverage, shoe-shop-support A1, desk A3"
    assert report_message({"coverage": {"percent": 0}, "agents": []}) == (
        "evals++ report: 0% coverage"
    )
    # A name with a line break in it cannot add lines to the commit message.
    two_lines = {"coverage": {"percent": 5}, "agents": [{"name": "a\nb", "level": "A2"}]}
    assert report_message(two_lines) == "evals++ report: 5% coverage, a b A2"
