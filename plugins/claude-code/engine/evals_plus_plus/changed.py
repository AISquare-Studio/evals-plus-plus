"""What changed in the agent since a commit, so a run makes calls only when it can matter.

`since` is the one answer other modules read: the agent files that differ between a commit and
now, or "cannot tell" with a reason. Cannot tell never counts as unchanged. `state` is what a
run records about the files it ran on, and `plan` picks the cases `evals++ run --changed` runs.

It asks git for file names only. It writes nothing and fetches nothing.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import posixpath
import re
import shlex
import subprocess
import sys
import unicodedata
from pathlib import Path
from typing import NamedTuple

from evals_plus_plus import __version__ as VERSION
from evals_plus_plus import screens
from evals_plus_plus.engine import Refused, Stop, _halt, id_order, load_config, say
from evals_plus_plus.look import Look

CONFIG = "evals-plus-plus.json"
HOME = ".evals-plus-plus"
GIT_SECONDS = 60
# A run's record names at most this many uncommitted files; it says how many there were.
NAMES_KEPT = 20
# Folders that hold no agent file: anywhere in the repo, or only at the top of it or of the
# folder that holds evals-plus-plus.json.
TESTS = ("tests", "__tests__")
TOP_FOLDERS = ("evals", "test", ".github")
# Each of those as a word of a command, however it is written there: `evals/x.py; exit`,
# `evals.x:app`, `make -C evals`, `-fevals/x.py`.
_NAMED = {
    name: re.compile(rf"(?:(?<![a-z0-9_-])|(?<=-[a-z])){re.escape(name)}(?![a-z0-9_-])", re.I)
    for name in (*TESTS, *TOP_FOLDERS)
}
# What ends a path in a shell line, a flag or a line of code.
_ENDS = re.compile(r"[\s;|&<>()\"'`=,:{}\[\]]+")
_HERE = re.compile(r"\$PWD\b|\$\{PWD\}|\$\(pwd\)|`pwd`")
# A program outside the repo that only starts the agent, as its bare name would.
_RUNNER = re.compile(
    r"(python|pypy|node|deno|bun|ruby|perl|php|java|(ba|da|z|k)?sh|env|(uv|np)x?|npm|pnpm|yarn|"
    r"poetry|make|go|cargo|docker|timeout)[\d.]*"
)
_SYSTEM = ("/bin", "/sbin", "/usr/bin", "/usr/sbin", "/dev")
MAX_LINKS = 40
_TOP_FILE = re.compile(r"(readme|changelog|license)(\.(md|markdown|rst|txt|adoc))?", re.I)
_SHA = re.compile(r"[0-9a-f]{40,64}")


class Diff(NamedTuple):
    """The agent files that differ between a commit and now. `changed` is None when that cannot
    be told, and `why` then says the reason; None never counts as unchanged. Paths are relative
    to the folder that holds evals-plus-plus.json."""

    changed: bool | None
    files: list[str]
    why: str


class Unsure(Exception):
    """Git cannot say what changed; the message is the reason, in a few words."""


# What git sets for a hook names the repo it runs in, and would be read in a submodule too.
_THIS_REPO = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_PREFIX", "GIT_COMMON_DIR")


def _git(args: list[str], cwd: str, module: bool = False) -> bytes:
    # No lazy fetch, so a partial clone asks no server; no optional lock, so nothing is written.
    env = dict(os.environ, LC_ALL="C", GIT_OPTIONAL_LOCKS="0", GIT_NO_LAZY_FETCH="1")
    env["GIT_NO_REPLACE_OBJECTS"] = "1"
    for name in _THIS_REPO if module else ():
        env.pop(name, None)
    try:
        done = subprocess.run(
            ["git", "-c", "core.fsmonitor=false", *args],
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=GIT_SECONDS,
        )
    except FileNotFoundError:
        raise Unsure("git is not installed") from None
    except OSError as e:
        raise Unsure(f"git could not start: {e.strerror or e}") from None
    except subprocess.TimeoutExpired:
        raise Unsure(f"git gave no answer in {GIT_SECONDS} s") from None
    if done.returncode != 0:
        lines = done.stderr.decode("utf-8", "replace").splitlines()
        said = next((ln.partition(": ")[2] for ln in lines if ln.startswith("fatal: ")), "")
        if said.startswith("not a git repository"):
            raise Unsure("this folder is not in a git repo")
        raise Unsure(f"git said: {said}" if said else f"git exited {done.returncode}")
    return done.stdout


def _line(out: bytes) -> str:
    text = os.fsdecode(out)
    return text[:-1] if text.endswith("\n") else text


def _paths(out: bytes) -> list[str]:
    return [os.fsdecode(p) for p in out.split(b"\0") if p]


def _under(path: str, folder: str) -> bool:
    return path == folder or path.startswith(folder + "/")


def _left_out(path: str, named: frozenset[str] = frozenset()) -> bool:
    """A path from the top of the repo, or of the agent's folder, that is no agent file. A folder
    in `named` is not left out."""
    parts = path.split("/")
    if len(parts) == 1:
        return _TOP_FILE.fullmatch(path) is not None
    if parts[0] in TOP_FOLDERS and parts[0] not in named:
        return True
    return any(p in TESTS and p not in named for p in parts[:-1])


class _Pattern:
    """One line of "watch". `*` and `?` stay inside one folder, `**` crosses folders, a folder
    stands for all it holds, and a pattern with no slash matches in any folder, as in a
    .gitignore. Every other character is itself, as in `app/[id]/page.tsx`."""

    def __init__(self, text: str):
        self.text = text
        parts = [p for p in unicodedata.normalize("NFC", text).split("/") if p not in ("", ".")]
        wild = next((i for i, part in enumerate(parts) if "*" in part or "?" in part), None)
        plain = "/".join(parts if wild is None else [*parts[:wild], "x"])
        # `evals/mocks.py` and `tests/data/*` name a place that is left out by default; `*.py`
        # does not.
        self.names_left_out = _left_out(plain) or _left_out(plain + "/x")
        if len(parts) == 1 and not text.startswith(("./", "/")):
            parts.insert(0, "**")
        said = ""
        for i, part in enumerate(parts):
            if part == "**":
                said += ".*" if i == len(parts) - 1 else "(?:.*/)?"
                continue
            for run in re.split(r"(\*+|\?)", part):
                said += {"*": "[^/]*", "?": "[^/]"}.get(run[:1], re.escape(run))
            said += "" if i == len(parts) - 1 else "/"
        self.regex = re.compile(said + r"(?:/.*)?", re.DOTALL)

    def takes(self, rel: str, out: bool) -> bool:
        """Whether it counts the file at `rel`; `out` when the file is left out by default."""
        if out and not self.names_left_out:
            return False
        return self.regex.fullmatch(unicodedata.normalize("NFC", rel)) is not None


def _words(command: list[str]) -> list[str]:
    """Every path the agent's command may name, in its order. A word that is no path does no harm:
    only one that is there is looked at."""
    words = []
    before = ""
    for word in command:
        # `$PWD` is the agent's folder; another variable is read as it is set now.
        word = os.path.expandvars(_HERE.sub(".", word))
        parts = [word, word.partition("=")[2]]
        with contextlib.suppress(ValueError):
            parts += shlex.split(word)
        parts += _ENDS.split(word)
        parts += [p[2:] for p in parts if re.match(r"-[A-Za-z]", p)]
        for part in parts:
            words.append(os.path.expanduser(part))
            if before == "-m":
                words += [part.replace(".", "/") + end for end in (".py", "/__main__.py")]
            before = part
        before = word
    paths = [posixpath.normpath(w) for w in words if w and w[0] != "-" and "\0" not in w]
    return [p for p in dict.fromkeys(paths) if p not in (".", "/", "//")]


def _trail(path: str) -> tuple[list[str], str]:
    """Every link passed on the way along a whole path, and the place it ends, there or not."""
    passed: list[str] = []
    at, left = "/", path.split("/")[::-1]
    while left:
        part = left.pop()
        if part in ("", "."):
            continue
        if part == "..":
            at = os.path.dirname(at)
            continue
        step = os.path.join(at, part)
        try:
            goal = os.readlink(step)
        except OSError:
            at = step
            continue
        passed.append(step)
        if len(passed) > MAX_LINKS:
            break
        at = "/" if goal.startswith("/") else at
        left += goal.split("/")[::-1]
    return passed, at


def _only_runs(path: str) -> bool:
    """A program that is not the agent: one of a virtual environment or of node_modules."""
    folder = os.path.dirname(path)
    venv = os.path.join(os.path.dirname(folder), "pyvenv.cfg")
    in_venv = os.path.basename(folder) in ("bin", "Scripts") and os.path.isfile(venv)
    return in_venv or "node_modules" in path.split("/")


class _Repo:
    """The repo around one agent's folder: which of its files are the agent's, and the first
    reason, if any, that a comparison finding no change could not be trusted."""

    def __init__(self, folder: Path, command: list[str], watch: list[str]):
        self.folder = os.path.realpath(folder)
        self.top = os.path.realpath(_line(_git(["rev-parse", "--show-toplevel"], self.folder)))
        self.prefix = _line(_git(["rev-parse", "--show-prefix"], self.folder))
        self.given = _words(command)
        # A path given whole reads as the same path from the agent's folder. One outside the repo
        # names no folder in it, though a folder on its way is called evals or tests.
        said, self.words = "\n".join(command), []
        for word in sorted(self.given, key=len, reverse=True):
            if os.path.isabs(word):
                real = os.path.realpath(word)
                whole, word = word, os.path.relpath(real, self.folder)
                inside = _under(real, self.top)
                said = said.replace(whole, word if inside else " ")
                if not inside:
                    continue
            self.words.append(word)
        said = "\n".join([said, *self.words])
        self.named = frozenset(name for name, word in _NAMED.items() if word.search(said))
        # An agent kept in evals/ or tests/ is made from what is there, too.
        self.around = self.named | (set(self.prefix.split("/")) & set(_NAMED))
        self.own = self._own_files() if "evals" in self.named else set()
        self.watch = [_Pattern(text) for text in watch]
        self.tracked: set[str] = set()
        self.modules: list[str] = []
        self.links: list[str] = []
        self.untold: list[tuple[str, str]] = []
        self._read_index()
        new = _paths(_git(["ls-files", "--others", "--exclude-standard", "-z"], self.top))
        # Git names a repo inside this one as a folder.
        self.new = {p.rstrip("/") for p in new}
        self.listed = self.tracked | self.new
        for path in list(self.listed):
            while (path := posixpath.dirname(path)) and path not in self.listed:
                self.listed.add(path)
        self.linked: set[str] = set()
        self.doubt = ""
        self._check()

    def _own_files(self) -> set[str]:
        """What Evals++ itself writes in evals/: a saved report is no change in the agent."""
        from evals_plus_plus import save

        evals = Path(self.folder, save.FOLDER)
        names = (set(save.OURS) - set(save.theirs(evals))) | {save.OWN_ENTRY}
        return {f"{save.FOLDER}/{name}" for name in names | {save.entry_name(evals)}}

    def _read_index(self, module: str = "") -> None:
        """The files git tracks, in each submodule too, and the ones whose changes it would not
        show: `untold` holds each with the reason."""
        args = ["ls-files", "-v", "-s", "-z"]
        for entry in _paths(_git(args, self._at(module), module=bool(module))):
            facts, _, name = entry.partition("\t")
            path = posixpath.join(module, name)
            tag, mode = facts.split()[:2]
            self.tracked.add(path)
            if mode == "160000":
                if os.path.lexists(self._at(posixpath.join(path, ".git"))):
                    self.modules.append(path)
                    self._read_index(path)
                else:
                    self.untold.append((path, "is a submodule that is not checked out here"))
                continue
            if mode == "120000":
                self.links.append(path)
            # Lower case: assume-unchanged. S: skip-worktree, which a sparse checkout sets.
            if tag.islower() or tag == "S":
                if os.path.lexists(self._at(path)):
                    why = "may differ: git is told to overlook changes in it"
                else:
                    why = "is not here, and git is told to overlook that"
                hint = "(a sparse checkout, or git update-index --assume-unchanged)"
                self.untold.append((path, f"{why} {hint}"))

    def _at(self, path: str) -> str:
        return os.path.join(self.top, path)

    def _rel(self, path: str) -> str:
        return posixpath.relpath(path, self.prefix.rstrip("/") or ".")

    def _seen(self, path: str) -> bool:
        """Git lists the file, or a file in the folder, tracked or new."""
        return path in self.listed

    def _doubt(self, why: str) -> None:
        self.doubt = self.doubt or why

    def _out(self, path: str) -> bool:
        """Whether the file is left out by default. In the agent's folder only its path from there
        says so: a folder above it named evals or tests does not."""
        rel = self._rel(path)
        if rel.startswith("../"):
            return _left_out(path, self.around)
        return _left_out(rel, self.named) or _under(rel, "evals/cases") or rel in self.own

    def counts(self, path: str) -> bool:
        """Whether the file at `path`, from the top of the repo, is one of the agent's."""
        rel = self._rel(path)
        if rel == CONFIG or any(_under(path, target) for target in self.linked):
            return True
        if _under(rel, HOME) or "__pycache__" in path.split("/"):
            return False
        out = self._out(path)
        if self.watch:
            return any(pattern.takes(rel, out) for pattern in self.watch)
        return not out or self._commanded(rel)

    def _commanded(self, rel: str) -> bool:
        """The agent's command names the file, or a folder it is in, as `evals/cases/x.json`. The
        end of a path is enough, as in `sh -c "cd evals && cat cases/x.json"`."""
        return any(
            ("/" + rel).endswith("/" + w) or ("/" in w and _under(rel, w)) for w in self.words
        )

    def _check(self) -> None:
        """Find what git would not show as a change in a file that counts."""
        if not self._seen(self.prefix + CONFIG):
            self._doubt(f"git ignores {CONFIG}, so it cannot say what changed")
        if not self.watch:
            self._check_command()
        # What one link points to can hold more links.
        waiting = self.links
        while due := [path for path in waiting if self.counts(path)]:
            waiting = [path for path in waiting if path not in set(due)]
            for path in due:
                self._follow(path)
        told = next((t for t in self.untold if self.counts(t[0]) or self._holds_one(t[0])), None)
        if told:
            self._doubt(f"{self._rel(told[0])} {told[1]}")

    def _check_command(self) -> None:
        """A path the command names that git does not watch, as a build output or a file outside
        the repo, can change unseen. A word is looked up from the agent's folder and from each
        folder named before it, as in `sh -c "cd app && python3 main.py"`."""
        list_them = f'list the files the agent is made from in "watch" in {CONFIG}'
        bases = [self.folder]
        for word in self.given:
            for base in list(bases):
                path = os.path.normpath(os.path.join(base, word))
                real = os.path.realpath(path)
                if not os.path.exists(real) or _only_runs(path):
                    continue
                inside = _under(real, self.top)
                if inside and os.path.isdir(real) and real not in bases:
                    bases.append(real)
                if not inside and (
                    os.path.dirname(path) in _SYSTEM
                    or (os.path.isfile(real) and _RUNNER.fullmatch(os.path.basename(path)))
                ):
                    continue
                if inside and _under(self.folder, real) and not os.path.islink(path):
                    continue
                lost = self._trace(path)
                if lost and not _under(lost, self.top):
                    self._doubt(
                        f"the agent's command names {word}, which is outside the repo: {list_them}"
                    )
                elif lost:
                    self._doubt(
                        f"git does not track {word}, which the agent's command names: {list_them}"
                    )

    def _trace(self, path: str) -> str:
        """Go along a path through every link on its way. Git tracks a link, not what it points to,
        so each place it passes counts. Returns the first one git does not watch, or ""."""
        passed, end = _trail(path)
        # A link the whole repo sits behind, as /tmp on a Mac, is not the agent's.
        passed = [p for p in passed if not _under(self.top, os.path.realpath(p))]
        lost = ""
        for step in [*passed, end]:
            if step == self.top:
                continue
            rel = os.path.relpath(step, self.top)
            inside = _under(step, self.top)
            if inside and passed:
                self.linked.add(rel)
            if not inside or not self._seen(rel):
                lost = lost or step
        return lost

    def _follow(self, link: str) -> None:
        """What a link points to counts too. One that points nowhere hides nothing now."""
        lost = self._trace(self._at(link))
        if not lost or not os.path.exists(self._at(link)):
            return
        if _under(lost, self.top):
            there = self._rel(os.path.relpath(lost, self.top))
            self._doubt(f"{self._rel(link)} is a link to {there}, which git ignores")
        else:
            self._doubt(f"{self._rel(link)} is a link to a place outside the repo")

    def commit(self, ref: str) -> str:
        """The full sha of the commit `ref` names, or Unsure."""
        try:
            if ref.startswith("-"):
                raise Unsure("a commit cannot start with -")
            sha = _line(_git(["rev-parse", "--verify", "--quiet", ref + "^{commit}"], self.top))
        except (Unsure, ValueError):  # ValueError: a NUL in the name
            sha = ""
        if _SHA.fullmatch(sha):
            return sha
        if _line(_git(["rev-parse", "--is-shallow-repository"], self.top)) == "true":
            raise Unsure(
                f"this is a shallow clone that does not hold {ref}: fetch it first, as "
                "git fetch --unshallow does"
            )
        if ref == "HEAD":
            raise Unsure("this repo has no commit yet")
        raise Unsure(f"git knows no commit {ref} here")

    def _holds_one(self, path: str) -> bool:
        """A submodule that holds an agent file: git names the submodule, not the file in it."""
        if any(_under(target, path) for target in self.linked):
            return True
        return path in self.modules and any(
            _under(p, path) and self.counts(p) for p in self.tracked
        )

    def compare(self, sha: str, name: str) -> Diff:
        """The agent files that differ between the commit and now: committed since, staged, not
        staged, or new and not ignored."""
        args = ["--no-ext-diff", "--no-renames", "--ignore-submodules=none", "--name-only", "-z"]
        differ = set(_paths(_git(["diff", *args, sha, "--"], self.top))) | self.new
        files = sorted(self._rel(p) for p in differ if self.counts(p) or self._holds_one(p))
        if files:
            verb = "file differs" if len(files) == 1 else "files differ"
            return Diff(True, files, f"{len(files)} agent {verb} from {name}")
        if self.doubt:
            return Diff(None, [], self.doubt)
        for pattern in self.watch:
            # A misspelt pattern would read as an agent that never changes.
            if not any(pattern.takes(self._rel(p), self._out(p)) for p in self.tracked):
                why = f'the "watch" pattern {pattern.text} in {CONFIG} matches no agent file'
                return Diff(None, [], why)
        return Diff(False, [], f"no agent file differs from {name}")


def _repo(folder: Path) -> _Repo:
    cfg = load_config(folder / CONFIG, program=False)
    return _Repo(folder, cfg["agent"]["command"], cfg.get("watch", []))


def since(commit: str, folder: Path = Path(".")) -> Diff:
    """The agent files that differ between `commit` and now, for the agent in `folder`. When git
    cannot say, `changed` is None and `why` is the reason. Raises Stop on a config a run would
    refuse."""
    try:
        return _against(_repo(folder), commit)
    except Unsure as e:
        return Diff(None, [], str(e))


def _against(repo: _Repo, commit: str) -> Diff:
    try:
        sha = repo.commit(commit)
        name = sha[:7] if sha.startswith(commit) else f"{commit} ({sha[:7]})"
        return repo.compare(sha, name)
    except Unsure as e:
        return Diff(None, [], str(e))


# ----- what a run records -------------------------------------------------------------------


def _named(files: list[str]) -> str:
    more = f" and {len(files) - 3} more" if len(files) > 3 else ""
    return ", ".join(files[:3]) + more


def _record(commit: str | None, clean: bool | None, files: list[str], why: str) -> dict:
    return {"commit": commit, "clean": clean, "uncommitted": files[:NAMES_KEPT], "why": why}


def state(folder: Path = Path(".")) -> dict:
    """The agent files as a run finds them: HEAD's full sha and whether they are what it holds.
    `clean` is True only when git can show that they are; None when it cannot say."""
    try:
        repo = _repo(folder)
        sha = repo.commit("HEAD")
        diff = repo.compare(sha, "HEAD")
    except Unsure as e:
        return _record(None, None, [], str(e))
    if diff.changed is None:
        return _record(sha, None, [], diff.why)
    said = f"it ran with uncommitted agent changes: {_named(diff.files)}" if diff.changed else ""
    return _record(sha, not diff.changed, diff.files, said)


def settle(before: dict, folder: Path = Path(".")) -> dict:
    """What the run records once it ends: `before`, unless an agent file changed while it ran."""
    if before["clean"] is not True:
        return before
    try:
        after = since(before["commit"], folder)
    except Stop:
        after = Diff(None, [], f"{CONFIG} could not be read when it ended")
    if after.changed is False:
        return before
    if after.changed is None:
        return _record(before["commit"], None, [], after.why)
    said = f"agent files changed while it ran: {_named(after.files)}"
    return _record(before["commit"], False, after.files, said)


# ----- which cases to run -------------------------------------------------------------------


class Plan(NamedTuple):
    """The cases `run --changed` runs, the ones it leaves out ({case_key, run_id, verdict}, from
    the run that last ran each), the answer it rests on, and why each case that runs does, when
    no agent file changed."""

    cases: list[tuple[str, bytes, dict, int]]
    left: list[dict]
    diff: Diff
    reasons: dict[str, list[str]]

    def facts(self) -> dict:
        """What the screens and `--json` say of it, as plain data."""
        return {"diff": self.diff._asdict(), "left": self.left, "reasons": self.reasons}


class _Last(NamedTuple):
    """A case's newest result: the run that made it, and the verdict, '' when it never ended."""

    run_id: str
    data: dict
    sha: object
    verdict: str
    broke: bool


def _last_results(folder: Path, keys: set[str]) -> dict[str, _Last]:
    """Each case's newest result, from full and partial runs alike."""
    from evals_plus_plus import scorecard

    last: dict[str, _Last] = {}
    for run_id, _, data in scorecard.result_files(folder):
        whole = scorecard._rows(data)
        once, ended = data.get("broke_in_one_run"), data.get("verdicts")
        for row in data["results"]:
            key = row.get("case_key") if isinstance(row, dict) else None
            if not isinstance(key, str) or key not in keys or key in last:
                continue
            verdict = ""
            if key in whole and isinstance(ended, dict) and key in ended:
                verdict = scorecard._verdict(list(whole[key].values()))
            broke = verdict == "FAIL" or (isinstance(once, list) and key in once)
            last[key] = _Last(run_id, data, row.get("case_sha256"), verdict, broke)
    return last


def _proved(last: list[_Last], folder: Path) -> Diff:
    """Whether the agent is what it was in every one of these runs."""
    runs = {r.run_id: r.data for r in last}
    if not runs:
        return Diff(None, [], "no case, as it is now, has a finished result")
    try:
        repo = _repo(folder)
    except Unsure as e:
        return Diff(None, [], str(e))
    files: set[str] = set()
    doubt, known = "", {}
    for run_id in sorted(runs, key=id_order, reverse=True):
        tree = runs[run_id].get("agent_files")
        tree = tree if isinstance(tree, dict) else {}
        commit, clean = tree.get("commit"), tree.get("clean")
        if clean is True and isinstance(commit, str) and _SHA.fullmatch(commit):
            if commit not in known:
                known[commit] = _against(repo, commit)
            files.update(known[commit].files)
            why = known[commit].why if known[commit].changed is None else ""
        elif isinstance(tree.get("why"), str) and tree["why"]:
            why = tree["why"] if clean is False else f"when it ran, {tree['why']}"
        else:
            why = "it did not record whether the agent had uncommitted changes"
        doubt = doubt or (f"run {run_id}: {why}" if why else "")
    newest = f"run {next(iter(runs))}" if len(runs) == 1 else "these cases last ran"
    if files:
        noun = "agent file" if len(files) == 1 else "agent files"
        return Diff(True, sorted(files), f"{len(files)} {noun} changed since {newest}")
    if doubt:
        return Diff(None, [], doubt)
    return Diff(False, [], f"no agent file changed since {newest}")


def plan(cases: list[tuple[str, bytes, dict, int]], folder: Path = Path(".")) -> Plan:
    """Every case when an agent file changed since these cases last ran, or git cannot tell.
    Else only a case with no finished result, one edited since its last run, and one that broke
    in it."""
    last = _last_results(folder, {key for key, _, _, _ in cases})
    reasons: dict[str, list[str]] = {"no_result": [], "edited": [], "broke": []}
    same, left, rests_on = [], [], []
    for key, raw, case, _ in cases:
        was = last.get(key)
        hashes = [raw, json.dumps(case, sort_keys=True).encode()]
        if was is None or not was.verdict:
            reasons["no_result"].append(key)
        elif was.sha not in [hashlib.sha256(h).hexdigest() for h in hashes]:
            reasons["edited"].append(key)
        else:
            same.append(was)
            if was.broke:
                reasons["broke"].append(key)
            else:
                rests_on.append(was)
                left.append({"case_key": key, "run_id": was.run_id, "verdict": was.verdict})
    diff = _proved(rests_on or same, folder)
    if diff.changed is not False:
        return Plan(cases, [], diff, {})
    out = {item["case_key"] for item in left}
    run = [(key, raw, case) for key, raw, case, _ in cases if key not in out]
    # Numbered as they run, so a partial run's lines read 1/2 and 2/2, not 4/2 and 5/2.
    return Plan([(*c, n) for n, c in enumerate(run, 1)], left, diff, reasons)


def command(base: str, as_json: bool = False, no_color: bool = False) -> int:
    """`evals++ changed --base REF`: exit 0 with the agent files that differ, or that none does,
    or that it cannot tell; exit 2 only when it could not ask."""
    err_look = Look.for_stream(sys.stderr, as_json, no_color)
    if not Path(CONFIG).is_file():
        missing = [f"no {CONFIG} here: it says how to call your agent"]
        say(screens.empty(err_look, VERSION, missing), sys.stderr)
        return 2
    try:
        diff = since(base)
    except Refused as refused:
        return _halt(err_look, as_json, 2, refused.message, refused.hint)
    except Stop as stop:
        say(screens.error(err_look, stop.message, stop.hint), sys.stderr)
        return 2
    if as_json:
        say(json.dumps(diff._asdict(), indent=2))
    else:
        look = Look.for_stream(sys.stdout, False, no_color)
        say(screens.changed(look, VERSION, base, diff._asdict()))
    return 0
