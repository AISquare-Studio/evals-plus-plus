"""The one way the engine calls git.

Left to find the repo itself, git takes a folder for one by its form: HEAD, objects/ and refs/ do,
with nothing named .git. A commit can carry such files, with a config beside them whose filters,
diff programs and hooks git then runs. Nothing named .git can be in a commit, so the repo is found
here by that name alone, and each call tells git which one it is.
"""

from __future__ import annotations

import os
import subprocess

# The second guard, which git obeys from 2.38 on: never take a folder for a repo by its form.
EXPLICIT = ("-c", "safe.bareRepository=explicit")
NOT_A_REPO = "fatal: not a git repository (or any of the parent directories): .git"
NO_WORK_TREE = "fatal: this operation must be run in a work tree"
# The git folder and the work tree of each repo git has opened, by the .git they were found at.
_opened: dict[tuple, tuple[str, str]] = {}


def run(
    args: list[str], cwd: str | os.PathLike[str] = ".", env: dict[str, str] | None = None, **how
) -> subprocess.CompletedProcess:
    """`subprocess.run` of git with these arguments in the repo that holds `cwd`. Outside a repo,
    in its git folder, and in one git will not open, as when it is another user's, the answer is
    git's own: exit 128 and its line on stderr. A repo named in GIT_DIR, as git does for a hook,
    is taken as named."""
    env = dict(os.environ if env is None else env)
    if "GIT_DIR" not in env:
        top = _top(cwd, env)
        opened = _open(top, env, how.get("timeout")) if top else NOT_A_REPO
        # In the git folder itself, git given a work tree would answer for that instead.
        if not isinstance(opened, str) and _under(os.path.realpath(cwd), opened[0]):
            opened = NO_WORK_TREE
        if isinstance(opened, str):
            text = how.get("text") or how.get("encoding")
            out, said = ("", opened) if text else (b"", os.fsencode(opened))
            return subprocess.CompletedProcess(["git", *args], 128, out, said)
        env["GIT_DIR"] = opened[0]
        if opened[1]:
            env.setdefault("GIT_WORK_TREE", opened[1])
    return subprocess.run(["git", *EXPLICIT, *args], cwd=cwd, env=env, **how)


def _under(path: str, folder: str) -> bool:
    folder = os.path.realpath(folder)
    return path == folder or path.startswith(os.path.join(folder, ""))


def _top(cwd: str | os.PathLike[str], env: dict[str, str]) -> str | None:
    """The nearest folder, from `cwd` up, that holds something named .git: a folder, or a file as
    in a linked worktree or a submodule. It goes no further up than git would."""
    at = os.path.realpath(cwd)
    limits = env.get("GIT_CEILING_DIRECTORIES", "").split(os.pathsep)
    ceilings = {os.path.realpath(path) for path in limits if os.path.isabs(path)}
    across = env.get("GIT_DISCOVERY_ACROSS_FILESYSTEM", "").lower() in ("1", "true", "yes", "on")
    try:
        while not os.path.lexists(os.path.join(at, ".git")):
            up = os.path.dirname(at)
            if up == at or up in ceilings:
                return None
            if not across and os.stat(up).st_dev != os.stat(at).st_dev:
                return None
            at = up
    except OSError:
        return None
    return at


def _open(top: str, env: dict[str, str], timeout: float | None) -> tuple[str, str] | str:
    """The git folder of the repo at `top`, and its work tree, "" when it has none; else git's
    line that says why not. Git is asked, from `top`, where it looks for .git first: it checks
    whose repo that is only for one it finds, never for one it is given."""
    git = os.path.join(top, ".git")
    held = os.lstat(git)
    key = (top, held.st_ino, held.st_mode)
    if key in _opened:
        return _opened[key]
    env = {name: value for name, value in env.items() if name != "GIT_WORK_TREE"}

    def ask(what: str) -> tuple[str, str]:
        done = subprocess.run(
            ["git", *EXPLICIT, "rev-parse", what],
            cwd=top,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=timeout,
        )
        # One line break ends it; a path may end in one of its own.
        said = os.fsdecode(done.stdout)[:-1] if done.returncode == 0 else ""
        return said, os.fsdecode(done.stderr)

    folder, why = ask("--absolute-git-dir")
    if not folder:
        return why or NOT_A_REPO
    # A .git that is no repo is passed over by git, which then looks at the folder's own form.
    if not os.path.isfile(git) and os.path.realpath(folder) != os.path.realpath(git):
        return NOT_A_REPO
    _opened[key] = folder, ask("--show-toplevel")[0]
    return _opened[key]
