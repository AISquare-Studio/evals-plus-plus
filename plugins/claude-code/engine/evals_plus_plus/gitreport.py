"""Put the `evals/` folder on its own branch as one commit on top of HEAD.

The working tree, the index, HEAD and the current branch are never touched, and nothing is pushed.
"""

from __future__ import annotations

import os
import shlex
import subprocess
import tempfile
from pathlib import Path
from typing import NamedTuple

from evals_plus_plus import gitcall

BRANCH = "evals-plus-plus/report"
REF = "refs/heads/" + BRANCH
FOLDER = "evals"
# Where the push command names a remote the repo does not have yet.
NO_REMOTE = "<remote>"

NOT_A_REPO = "not_a_repo"
NO_COMMIT = "no_commit"
NO_EVALS = "no_evals"
CHECKED_OUT = "checked_out"
NO_IDENTITY = "no_identity"
EVALS_IGNORED = "evals_ignored"
GIT_FAILED = "git_failed"

# Without this git guesses a name and email from the machine, which would put the host name in
# a commit the person may push.
STRICT_IDENT = ("-c", "user.useConfigOnly=true")

_FREE = {
    "": "Switch {that} worktree to another branch.",
    "rebase": "Finish or abort the rebase {there} first.",
    "bisect": "End the bisect {there} with git bisect reset first.",
}


class Committed(NamedTuple):
    branch: str
    sha: str
    parent: str
    push: str
    remote: str | None


class NotCommitted(Exception):
    """The report was not committed: `message` is one plain line, `reason` says which refusal."""

    def __init__(self, reason: str, message: str):
        super().__init__(message)
        self.reason, self.message = reason, message


def _git(
    args: list[str], cwd: str, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    try:
        return gitcall.run(
            args,
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError as e:
        raise NotCommitted(GIT_FAILED, f"git could not start: {e.strerror or e}.") from None


def _must(args: list[str], cwd: str, env: dict[str, str] | None = None) -> str:
    done = _git(args, cwd, env)
    if done.returncode != 0:
        lines = [ln.strip() for ln in done.stderr.splitlines() if ln.strip()]
        tagged = [ln for ln in lines if ln.startswith(("fatal: ", "error: "))]
        said = (tagged or lines or [f"git exited {done.returncode}"])[0]
        said = said.split(": ", 1)[1] if said.startswith(("fatal: ", "error: ")) else said
        raise NotCommitted(GIT_FAILED, f"git could not make the report commit: {said}")
    return done.stdout.strip()


def _read(path: str) -> str | None:
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return None


def _names_branch(path: str) -> bool:
    name = (_read(path) or "").strip()
    return name in (BRANCH, REF)


def _held_by(admin: str) -> str:
    """What in the worktree whose git folder is `admin` holds the report branch, or ''."""

    def at(*parts: str) -> str:
        return os.path.join(admin, *parts)

    # The states git's own `branch -f` refuses on, read from the files git keeps for them.
    for backend in ("rebase-apply", "rebase-merge"):
        if _names_branch(at(backend, "head-name")):
            return "rebase"
    if os.path.exists(at("BISECT_LOG")) and _names_branch(at("BISECT_START")):
        return "bisect"
    # `rebase --update-refs` keeps one ref, its old sha and its new sha per three lines.
    refs = (_read(at("rebase-merge", "update-refs")) or "").splitlines()[0::3]
    if REF in (ref.strip() for ref in refs):
        return "rebase"
    return ""


def _checked_out_in(cwd: str) -> tuple[str, str] | None:
    """The worktree git counts the report branch as checked out in, and what holds it there:
    '' for its HEAD, else "rebase" or "bisect", which leave that worktree's HEAD detached."""
    where = main = None
    bare = False
    for line in _must(["worktree", "list", "--porcelain"], cwd).splitlines():
        if line.startswith("worktree "):
            where = line[len("worktree ") :]
            main = main or where
        elif line == "bare" and where == main:
            bare = True
        elif line == "branch " + REF:
            return where or "a worktree", ""
    common = os.path.join(cwd, _must(["rev-parse", "--git-common-dir"], cwd))
    admins = [] if bare else [(main or common, common)]
    linked = os.path.join(common, "worktrees")
    try:
        names = sorted(os.listdir(linked))
    except OSError:
        names = []
    for name in names:
        admin = os.path.join(linked, name)
        gitdir = (_read(os.path.join(admin, "gitdir")) or "").strip()
        place = gitdir[: -len("/.git")] if gitdir.endswith("/.git") else gitdir
        admins.append((place or admin, admin))
    for place, admin in admins:
        held = _held_by(admin)
        if held:
            return place, held
    return None


def _remote(cwd: str) -> str | None:
    remotes = _git(["remote"], cwd).stdout.split()
    if "origin" in remotes:
        return "origin"
    return remotes[0] if remotes else None


def commit_report(message: str, cwd: str | os.PathLike[str] | None = None) -> Committed:
    """Commit `<cwd>/evals` from disk onto HEAD's tree and move `evals-plus-plus/report` to it.

    Raises NotCommitted, before anything is written, for each refusal the caller turns into exit 2.
    The branch starts again from HEAD each time, so pushing it again needs the lease in `push`.
    """
    here = os.fspath(cwd) if cwd is not None else os.getcwd()
    inside = _git(["rev-parse", "--is-inside-work-tree"], here)
    if inside.returncode != 0 or inside.stdout.strip() != "true":
        raise NotCommitted(
            NOT_A_REPO, "This folder is not in a git repo, so the report cannot go on a branch."
        )
    head = _git(["rev-parse", "--verify", "--quiet", "HEAD^{commit}"], here)
    if head.returncode != 0:
        raise NotCommitted(
            NO_COMMIT,
            "This repo has no commit yet, so the report branch has nothing to start from. "
            "Make a first commit.",
        )
    parent = head.stdout.strip()
    folder = Path(here) / FOLDER
    if folder.is_symlink() or not folder.is_dir():
        raise NotCommitted(
            NO_EVALS, "There is no evals/ folder here to put on the branch. Save the report first."
        )
    top = _must(["rev-parse", "--show-toplevel"], here)
    found = _checked_out_in(here)
    if found is not None:
        where, held = found
        place = "here" if os.path.realpath(where) == os.path.realpath(top) else f"in {where}"
        raise NotCommitted(
            CHECKED_OUT,
            f"The branch {BRANCH} is checked out {place}"
            + (f" for a {held}" if held else "")
            + ", so it cannot move. "
            + _FREE[held].format(
                there="here" if place == "here" else "there",
                that="this" if place == "here" else "that",
            ),
        )
    for ident in ("GIT_AUTHOR_IDENT", "GIT_COMMITTER_IDENT"):
        if _git([*STRICT_IDENT, "var", ident], here).returncode != 0:
            raise NotCommitted(
                NO_IDENTITY,
                "git has no user name and email set. "
                "Set them with git config user.name and git config user.email.",
            )
    path = _must(["rev-parse", "--show-prefix"], here) + FOLDER
    # git add refuses a path its ignore rules name, while still taking tracked files under it.
    if _git(["check-ignore", "-q", "--no-index", "--", path], top).returncode == 0:
        raise NotCommitted(
            EVALS_IGNORED,
            "git ignores the evals/ folder, so there is nothing to put on the branch. "
            "Take it out of the ignore rules.",
        )

    with tempfile.TemporaryDirectory(prefix="evals-plus-plus-") as scratch:
        build = dict(
            os.environ, GIT_INDEX_FILE=os.path.join(scratch, "index"), GIT_LITERAL_PATHSPECS="1"
        )
        _must(["read-tree", parent], top, build)
        _must(["add", "--all", "--", path], top, build)
        tree = _must(["write-tree"], top, build)
    old = _git(["rev-parse", "--verify", "--quiet", REF], here).stdout.strip()
    sha = _must([*STRICT_IDENT, "commit-tree", tree, "-p", parent, "-m", message], here)
    # The old value makes the move fail if the branch changed since it was read.
    _must(["update-ref", "-m", "evals++ report", REF, sha, old], here)
    remote = _remote(here)
    to = shlex.quote(remote) if remote else NO_REMOTE
    return Committed(BRANCH, sha, parent, f"git push --force-with-lease {to} {BRANCH}", remote)


def report_message(canvas: dict) -> str:
    """The commit message from a schema 2 canvas, on one line: `evals++ report: <p> of <n>
    passed both runs, <agent>[, ...]`, or `not run yet` before the first run."""
    rate = canvas.get("pass_rate") or {}
    if rate:
        said = f"{rate.get('passed_both', '?')} of {rate.get('cases', '?')} passed both runs"
    else:
        said = "not run yet"
    parts = [f"evals++ report: {said}"]
    for agent in canvas.get("agents") or []:
        parts.append(f"{agent.get('name', '?')}")
    return " ".join(", ".join(str(p) for p in parts).split())
