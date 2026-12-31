"""What changed in the agent since a commit, so a run makes calls only when it can matter.

`since` is the one answer other modules read: the agent files that differ between a commit and
now, or "cannot tell" with a reason. Cannot tell never counts as unchanged. `state` is what a
run records about the files it ran on, and `plan` picks the cases `evals++ run --changed` runs.
`fingerprint` names the agent files as they are now, so a checkout with no history can compare.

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
import stat
import subprocess
import sys
import unicodedata
from pathlib import Path
from typing import NamedTuple

from evals_plus_plus import __version__ as VERSION
from evals_plus_plus import gitcall, screens
from evals_plus_plus.engine import Refused, Stop, _halt, id_order, load_config, say
from evals_plus_plus.look import Look

CONFIG = "evals-plus-plus.json"
HOME = ".evals-plus-plus"
GIT_SECONDS = 60
# Git's modes for a submodule, a link and a file that is not there.
MODULE, LINK, NOT_THERE = "160000", "120000", "000000"
PLAIN_DIFF = ("--no-ext-diff", "--no-renames", "--ignore-submodules=dirty")
LIST_THEM = f'list the files the agent is made from in "watch" in {CONFIG}'
NAMES = "the agent's command names"
NOT_READ = "uses shell features Evals++ does not read"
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
# Options whose value is code, or the place it is in.
_LOADS = ("-m", "-r", "--require", "--import", "-f", "--file", "--prefix", "-C")
_SHELL = re.compile(r"(ba|da|z|k)?sh")
# A shell line is read only when it is plain words joined by && or ;, with none of these.
_SHELL_ONLY = re.compile(r"[$`*?\[\](){}<>|~\\#!\r\n]")
_STEP = re.compile(r"""\s*(&&|;|(?:[^\s;&'"]|'[^'\s;&]*'|"[^"\s;&]*")+)""")
# Shell words that change where or whether the next one runs, or what it is.
_SHELL_WORDS = re.compile(
    r"alias|builtin|case|chdir|command|do|done|elif|else|esac|eval|fi|for|function|if|popd|pushd|select|"
    r"then|trap|until|while"
)
# In a plain word: what a shell would read, then what code or text is made of.
_GLOB = re.compile(r"[$`*?\[<>|~]")
_CODE = re.compile(r"[\s(){}\];&'\"\\]")
_URL = re.compile(r"(?<![a-z0-9+.-])(?!file:)[a-z][a-z0-9+.-]*://[^\s,]*", re.I)
# The endings a program may leave off, as `node index` does.
_CODE_END = re.compile(
    r".*\.(pyc?|so|[mc]?[jt]s|[jt]sx|json|node|wasm|rb|php|pl|lua|sh|jar|class)", re.S
)
# What a folder holds that is no part of the agent, though git ignores it.
_ASIDE = re.compile(r"__pycache__|node_modules|\..*|.*\.(pyc|egg-info)")
# A program outside the repo that only starts the agent, as its bare name would, where the command
# starts one: a file it reads may have such a name, too.
_RUNNER = re.compile(
    r"(python|pypy|node|deno|bun|ruby|perl|php|java|(ba|da|z|k)?sh|env|(uv|np)x?|npm|pnpm|yarn|"
    r"poetry|make|go|cargo|docker|timeout)[\d.]*"
)
# Words that start the program after them, and what may stand between.
_STARTERS = re.compile(r"env|exec|nice|nohup|time|timeout")
_BETWEEN = re.compile(r"-.*|\w+=.*|\d+(\.\d+)?[smhd]?", re.S)
_SYSTEM = ("/bin", "/sbin", "/usr/bin", "/usr/sbin", "/dev")
MAX_LINKS = 40
_CASE = re.compile(r"evals/cases/[^/]+\.json")
_TOP_FILE = re.compile(r"(readme|changelog|license)(\.(md|markdown|rst|txt|adoc))?", re.I)
_SHA = re.compile(r"[0-9a-f]{40,64}")
_FINGERPRINT = re.compile(r"[0-9a-f]{64}")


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


def _git(
    args: list[str], cwd: str, module: bool = False, fine: tuple = (0,), given: bytes = b""
) -> bytes:
    # No lazy fetch, so a partial clone asks no server; no optional lock, so nothing is written.
    env = dict(os.environ, LC_ALL="C", GIT_OPTIONAL_LOCKS="0", GIT_NO_LAZY_FETCH="1")
    env["GIT_NO_REPLACE_OBJECTS"] = "1"
    for name in _THIS_REPO if module else ():
        env.pop(name, None)
    try:
        done = gitcall.run(
            ["-c", "core.fsmonitor=false", *args],
            cwd=cwd,
            env=env,
            input=given,
            capture_output=True,
            timeout=GIT_SECONDS,
        )
    except FileNotFoundError:
        raise Unsure("git is not installed") from None
    except OSError as e:
        raise Unsure(f"git could not start: {e.strerror or e}") from None
    except subprocess.TimeoutExpired:
        raise Unsure(f"git gave no answer in {GIT_SECONDS} s") from None
    if done.returncode not in fine:
        lines = done.stderr.decode("utf-8", "replace").splitlines()
        said = next((ln.partition(": ")[2] for ln in lines if ln.startswith("fatal: ")), "")
        if said.startswith("not a git repository"):
            raise Unsure("this folder is not in a git repo")
        raise Unsure(f"git said: {said}" if said else f"git exited {done.returncode}")
    return done.stdout if done.returncode == 0 else b""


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


def _wild(part: str) -> str:
    """One folder or file name of a pattern as a regex."""
    wild = {"*": "[^/]*", "?": "[^/]"}
    return "".join(wild.get(run[:1], re.escape(run)) for run in re.split(r"(\*+|\?)", part))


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
        # Each folder of it as a regex, None for `**`.
        self.parts = [None if p == "**" else re.compile(_wild(p), re.DOTALL) for p in parts]
        said = ""
        for i, part in enumerate(parts):
            if part == "**":
                said += ".*" if i == len(parts) - 1 else "(?:.*/)?"
                continue
            said += _wild(part)
            said += "" if i == len(parts) - 1 else "/"
        self.regex = re.compile(said + r"(?:/.*)?", re.DOTALL)

    def takes(self, rel: str, out: bool) -> bool:
        """Whether it counts the file at `rel`; `out` when the file is left out by default."""
        if out and not self.names_left_out:
            return False
        return self.regex.fullmatch(unicodedata.normalize("NFC", rel)) is not None

    def reaches(self, folder: str, out: bool) -> bool:
        """Whether it could count some file under the folder; `out` when each is left out by
        default."""
        if out and not self.names_left_out:
            return False

        def past(at: set[int]) -> set[int]:
            # `**` may stand for no folder at all.
            for i, part in enumerate(self.parts):
                if i in at and part is None:
                    at.add(i + 1)
            return at

        at = past({0})
        for name in unicodedata.normalize("NFC", folder).split("/"):
            if len(self.parts) in at:
                return True
            step = {i for i in at if self.parts[i] is None}
            step |= {i + 1 for i in at if self.parts[i] and self.parts[i].fullmatch(name)}
            at = past(step)
        return bool(at)


def _words(command: list[str]) -> list[str]:
    """Every path the command may name, however it is written there, to tell which of the folders
    left out by default it names. A word that is no path does no harm here."""
    words = []
    before = ""
    for word in command:
        parts = [word, *_ENDS.split(word)]
        parts += [p[2:] for p in parts if re.match(r"-[A-Za-z]", p)]
        for part in parts:
            words.append(part)
            if before == "-m":
                words += [part.replace(".", "/") + end for end in (".py", "/__main__.py")]
            before = part
        before = word
    paths = [posixpath.normpath(w) for w in words if w and w[0] != "-" and "\0" not in w]
    return [p for p in dict.fromkeys(paths) if p not in (".", "/", "//")]


def _values(word: str) -> list[tuple[str, str]]:
    """What in a plain word may name a place, each with the option it is the value of, or "": the
    word, the value after `=`, or after `:` or `,` in an option, one stuck to a one-letter option,
    as in `-fMakefile`, and each part of a list, as in `PYTHONPATH=src:lib`."""
    if not word.startswith("-"):
        _, eq, value = word.partition("=")
        found = [("", word)] + ([("", value)] if eq else [])
    else:
        option = _option(word)
        found = [(option, word[len(option) + 1 :])]
        if re.match(r"-[A-Za-z].", word):
            found.append((word[:2], word[2:]))
    out = []
    for name, said in found:
        for part in (said, *re.split(r"[,:=]", said)):
            out.append((name, part[1:] if part.startswith("@") else part))
    return [(name, said) for name, said in dict.fromkeys(out) if said and said[0] != "-"]


def _option(word: str) -> str:
    """The name of the option in a word that starts with `-`, without its value."""
    return re.split(r"[=:,]", word, maxsplit=1)[0]


def _programs(words: list[str]) -> set[int]:
    """Where the programs are that a command starts: its first word, and the one that `env`,
    `timeout 60` and the like start in turn. The word after an option may be the option's value."""
    at, found = 0, {0}
    while at < len(words) and _STARTERS.fullmatch(posixpath.basename(words[at])):
        at += 1
        while at < len(words) and _BETWEEN.fullmatch(words[at]):
            at += 1
        if words[at - 1].startswith("-") and words[at - 1] not in ("-i", "--"):
            break
        found.add(at)
    return found


def _line_at(words: list[str]) -> int | None:
    """Where the line is that a shell, the first of these words, is given to run (`sh -c LINE`,
    `bash -euo pipefail -c LINE`); None when it runs a file."""
    at, line = 1, False
    while at < len(words) and words[at][:1] in ("-", "+") and words[at] != "--":
        line = line or re.fullmatch(r"-[A-Za-z]*c[A-Za-z]*", words[at]) is not None
        takes_one = re.fullmatch(r"[-+][A-Za-z]*[oO]|--(rcfile|init-file)", words[at])
        at += 2 if takes_one else 1
    at += words[at : at + 1] == ["--"]
    return at if line and at < len(words) else None


def _steps(line: str) -> list[tuple[str, list[str]]] | None:
    """A shell line as its commands, each with what stands before it (`&&`, `;` or ""), or None
    when it is more than plain words joined by those."""
    if _SHELL_ONLY.search(line):
        return None
    steps: list[tuple[str, list[str]]] = [("", [])]
    at = 0
    while line[at:].strip():
        found = _STEP.match(line, at)
        if found is None:
            return None
        at, said = found.end(), found[1]
        if said in ("&&", ";"):
            steps.append((said, []))
        else:
            steps[-1][1].append("".join(shlex.split(said)))
    return [step for step in steps if step[1]]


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
    """A program that is not the agent: one of a virtual environment, made here yet or not, or of
    node_modules."""
    folder = os.path.dirname(path)
    home = os.path.dirname(folder)
    venv = os.path.isfile(os.path.join(home, "pyvenv.cfg")) or (
        os.path.basename(home) in (".venv", "venv") and not os.path.lexists(home)
    )
    in_venv = venv and os.path.basename(folder) in ("bin", "Scripts")
    return in_venv or "node_modules" in path.split("/")


class _Repo:
    """The repo around one agent's folder: which of its files are the agent's, and the first
    reason, if any, that a comparison finding no change could not be trusted."""

    def __init__(self, folder: Path, command: list[str], watch: list[str]):
        self.folder = os.path.realpath(folder)
        self.top = os.path.realpath(_line(_git(["rev-parse", "--show-toplevel"], self.folder)))
        self.prefix = _line(_git(["rev-parse", "--show-prefix"], self.folder))
        self.command = command
        # A path given whole reads as the same path from the agent's folder. One outside the repo
        # names no folder in it, though a folder on its way is called evals or tests.
        said, self.words = "\n".join(command), []
        for word in sorted(_words(command), key=len, reverse=True):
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
        self.watch = [_Pattern(text) for text in watch]
        self.tracked: set[str] = set()
        # The mode and the blob git's index holds for each path, a submodule's own files aside.
        self.index: dict[str, tuple[str, str]] = {}
        self.modules: list[str] = []
        self.gone: set[str] = set()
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
        # Each place in the repo that a word of the command leads to.
        self.led_to: set[str] = set()
        self.doubt = ""
        self._check()

    def _read_index(self, module: str = "") -> None:
        """The files git tracks, in each submodule too, and the ones whose changes it would not
        show: `untold` holds each with the reason."""
        args = ["ls-files", "-v", "-s", "-z"]
        for entry in _paths(_git(args, self._at(module), module=bool(module))):
            facts, _, name = entry.partition("\t")
            path = posixpath.join(module, name)
            tag, mode, blob = facts.split()[:3]
            self.tracked.add(path)
            if not module:
                self.index[path] = (mode, blob)
            if mode == MODULE:
                if os.path.lexists(self._at(posixpath.join(path, ".git"))):
                    self.modules.append(path)
                    self._read_index(path)
                else:
                    self.gone.add(path)
                    self.untold.append((path, "is a submodule that is not checked out here"))
                continue
            if mode == LINK:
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
        return _left_out(rel, self.named) or _CASE.fullmatch(rel) is not None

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

    def _whole(self, module: str) -> bool:
        """Whether a submodule that differs counts: always, wherever it is, unless "watch" is set
        and no pattern can match under it. Git names the submodule, not what differs in it."""
        if not self.watch:
            return True
        if any(_under(t, module) or _under(module, t) for t in self.linked):
            return True
        rel, out = self._rel(module), self._out(posixpath.join(module, "x"))
        return any(pattern.reaches(rel, out) for pattern in self.watch)

    def _module_of(self, path: str) -> str:
        """The submodule the path is in, the innermost one, or ""."""
        return max((m for m in self.modules if _under(path, m)), key=len, default="")

    def _commanded(self, rel: str) -> bool:
        """The agent's command names the file, or a folder it is in, as `evals/cases/x.json`. The
        end of a path is enough, as in `sh -c "cd evals && cat cases/x.json"`."""
        return rel in self.led_to or any(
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
        told = next((t for t in self.untold if self._hides(t[0])), None)
        if told:
            self._doubt(f"{self._rel(told[0])} {told[1]}")

    def _hides(self, path: str) -> bool:
        """Whether git may not show a change that counts: in this file, or in this submodule, which
        is not checked out."""
        module = path in self.gone or (self._module_of(path) and not self.watch)
        return self._whole(path) if module else self.counts(path)

    def _check_command(self) -> None:
        """What the agent's command names must be something git watches: a build output or a file
        outside the repo can change unseen. A word that is not understood is a doubt, too."""
        self._read(self.command, [self.folder])

    def _unread(self, what: str) -> None:
        self._doubt(f"the command {what}: {LIST_THEM}")

    def _read(self, words: list[str], bases: list[str]) -> None:
        """Look up the words of one command. `bases` are the folders it may name a path from; a
        folder it names is one more for the words after it, as in `npm --prefix app run x`."""
        lines, before, bases = set(), "", list(bases)
        programs = _programs(words)
        for n, word in enumerate(words):
            if n in lines:
                self._read_line(word, bases[0])
                before = ""
                continue
            if _SHELL.fullmatch(posixpath.basename(word)):
                line = _line_at(words[n:])
                lines |= set() if line is None else {n + line}
            self._read_word(word, before if before in _LOADS else "", bases, n in programs)
            before = word

    def _read_line(self, line: str, base: str) -> None:
        """Look up the words of the line `sh -c` runs, each from the folder it is in by then."""
        steps = _steps(line)
        if steps is None:
            return self._unread(NOT_READ)
        bases, sure = [base], True
        for joined, words in steps:
            sure = sure or joined == ";"
            while words and re.match(r"[A-Za-z_]\w*=", words[0]):
                self._read_word(words.pop(0), "", bases)
            if not words or (words[0] == "exit" and re.fullmatch(r"\d*", "".join(words[1:]))):
                continue
            if words[0] == "cd":
                place = os.path.normpath(os.path.join(bases[0], words[-1]))
                if len(words) != 2 or words[1][:1] in ("", "-"):
                    return self._unread(NOT_READ)
                if not os.path.isdir(place):
                    return self._unread(f"goes to the folder {words[1]}, which is not here")
                self._hit(place, words[1])
                # After `x && cd y;` it may still be in the folder before.
                bases = [place] if sure else [place, *bases]
            elif _SHELL_WORDS.fullmatch(words[0]):
                return self._unread(NOT_READ)
            else:
                self._read(words, bases)
                sure = False
        return None

    def _read_word(self, word: str, option: str, bases: list[str], program: bool = False) -> None:
        """Look up what one plain word names, the value of `option` when that loads code, or the
        `program` the command starts."""
        if "\0" in word or any(os.path.lexists(os.path.join(b, word)) for b in bases):
            values = [(option, word)]
        else:
            text = _URL.sub("", word).replace("file://", "")
            if _GLOB.search(text):
                return self._unread(NOT_READ)
            if _CODE.search(text) or (text.startswith("--") and "/" in _option(text)):
                return self._unread("holds code or text Evals++ does not read")
            values = [(option or name, said) for name, said in _values(text)]
        for name, said in values:
            self._look_up(said, name, bases, program and said == word)
        return None

    def _look_up(self, said: str, option: str, bases: list[str], program: bool) -> None:
        """What a word names must lead to something git watches. A path by its form, or the value
        of an option that loads code, may name what is not there yet, or not by its whole name."""
        path = "/" in said or option in _LOADS
        forms = [said]
        if re.fullmatch(r"\w+(\.\w+)+", said):
            forms.append(said.replace(".", "/"))  # a module, as in `-m app.main`
        for form in forms:
            named = [os.path.join(base, form) for base in bases]
            places = [os.path.normpath(place) for place in named]
            if list(map(os.path.realpath, named)) != list(map(os.path.realpath, places)):
                return self._unread(f"goes through a link and back in {said}")
            inside = [os.path.relpath(p, self.top) for p in places if _under(p, self.top)]
            self.led_to.update(map(self._rel, inside))
            whole = form.endswith("/") or not form.strip("./")
            hits = [hit for place in places for hit in self._there(place, path, whole)]
            for hit in hits:
                self._hit(hit, said, bases, program)
            if option == "-m" and form != forms[-1]:
                continue
            if hits:
                return None
            for place in places if path or form != said else ():
                self._gone(place, said, path, program)
        return None

    def _there(self, place: str, path: bool, whole: bool) -> list[str]:
        """What is at the place and, unless the name is whole, what a program that adds an ending
        would find there."""
        found = [place] if os.path.lexists(place) else []
        if whole or os.path.isfile(place):
            return found
        folder, name = os.path.split(place)
        with contextlib.suppress(OSError):
            for near in sorted(os.listdir(folder)):
                # Some disks take `Index` for index.js.
                ends = near.casefold().startswith(name.casefold() + ".")
                ends = ends and (path or _CODE_END.fullmatch(near))
                if ends and not os.path.isdir(os.path.join(folder, near)):
                    found.append(os.path.join(folder, near))
        return found

    def _hit(
        self, path: str, said: str, bases: list[str] | None = None, program: bool = False
    ) -> None:
        """A place the command names, which is there. With `bases`, a folder is what it runs, so
        what git ignores in it counts, and the words after it may name a path from there."""
        if _only_runs(path):
            return
        real = os.path.realpath(path)
        inside, folder = _under(real, self.top), os.path.isdir(real)
        if not inside and self._starts(path, program):
            return
        if inside and _under(self.folder, real) and not os.path.islink(path):
            return
        self._lost(self._trace(path), said)
        if inside and folder and bases is not None:
            for name in self._ignored_in(os.path.relpath(real, self.top)):
                self._doubt(f"git ignores {name}, in {said}, which {NAMES}: {LIST_THEM}")
        if inside and folder and bases is not None and real not in bases:
            bases.append(real)

    def _gone(self, place: str, said: str, path: bool, program: bool) -> None:
        """A place the command names that is not there: the deepest folder of it that is there
        must be one git watches, and git must not ignore what would be there."""
        outside = (
            not _under(place, self.top) or posixpath.basename(posixpath.dirname(place)) == "bin"
        )
        if _only_runs(place) or (outside and self._starts(place, program)):
            return
        self._lost(self._trace(place), said)
        end = _trail(place)[1]
        if path and _under(end, self.top) and end != self.top and self._ignores(end):
            self._doubt(f"git ignores {said}, which {NAMES}: {LIST_THEM}")

    def _starts(self, path: str, program: bool) -> bool:
        """A program outside the repo that only starts the agent: one of the system's own, or
        what the command starts, by its name."""
        runner = _RUNNER.fullmatch(os.path.basename(path)) and not os.path.isdir(path)
        return os.path.dirname(path) in _SYSTEM or (program and bool(runner))

    def _lost(self, lost: str, said: str) -> None:
        if lost and not _under(lost, self.top):
            self._doubt(f"the agent's command names {said}, which is outside the repo: {LIST_THEM}")
        elif lost:
            self._doubt(f"git does not track {said}, which {NAMES}: {LIST_THEM}")

    def _ignores(self, end: str) -> bool:
        rel = os.path.relpath(end, self.top)
        module = self._module_of(rel)
        name = posixpath.relpath(rel, module or ".")
        args = ["check-ignore", "--", "./" + name]
        return name != "." and bool(_git(args, self._at(module), bool(module), fine=(0, 1)))

    def _ignored_in(self, rel: str) -> list[str]:
        """What git ignores in the folder, caches, installed packages and hidden files aside."""
        module = self._module_of(rel)
        args = ["ls-files", "--others", "--ignored", "--exclude-standard", "--directory"]
        args += ["--no-empty-directory", "-z", "--"]
        # A folder called `app/[id]` is that folder, not a pattern.
        args.append(":(literal)" + posixpath.relpath(rel, module or "."))
        found = []
        for name in _paths(_git(args, self._at(module), bool(module))):
            path = posixpath.join(module, name.rstrip("/"))
            inner = posixpath.relpath(path, rel).split("/")
            venv = os.path.isfile(os.path.join(self._at(path), "pyvenv.cfg"))
            if inner == ["."] or not (venv or any(_ASIDE.fullmatch(part) for part in inner)):
                found.append(self._rel(path))
        return found

    def _trace(self, path: str) -> str:
        """Go along a path through every link on its way. Git tracks a link, not what it points to,
        so each place it passes counts. Returns the first one git does not watch, or "". Of a path
        that is not there, the deepest folder that is stands for the rest."""
        passed, end = _trail(path)
        # A link the whole repo sits behind, as /tmp on a Mac, is not the agent's.
        passed = [p for p in passed if not _under(self.top, os.path.realpath(p))]
        if passed:
            places = [os.path.relpath(p, self.top) for p in (*passed, end) if _under(p, self.top)]
            self.linked.update(p for p in places if p != ".")
        while not os.path.lexists(end):
            end = os.path.dirname(end)
        for step in (*passed, end):
            inside = _under(step, self.top)
            around = step == end and _under(self.folder, step)
            if not inside or not (around or self._seen(os.path.relpath(step, self.top))):
                return step
        return ""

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

    def _ours(self, path: str) -> bool:
        """A file Evals++ itself writes in evals/: its own there now, or gone. One the command or
        "watch" names always counts."""
        from evals_plus_plus import save

        rel = self._rel(path)
        folder, name = posixpath.split(rel)
        if folder != save.FOLDER or name not in save.WRITES or self._commanded(rel):
            return False
        if any(pattern.takes(rel, True) for pattern in self.watch):
            return False
        here = Path(self._at(path))
        if not os.path.lexists(here):
            return True
        # A pipe would never answer, and what a link leads to is not ours.
        return not here.is_symlink() and here.is_file() and save.wrote(name, here.read_bytes())

    def _own(self, path: str, mode: str, blob: str) -> bool:
        """What differs is a file Evals++ itself writes in evals/, now and in the commit, or not
        in the commit."""
        from evals_plus_plus import save

        if not self._ours(path):
            return False
        if mode == NOT_THERE:
            return True
        text = b"" if mode == LINK else _git(["cat-file", "blob", blob], self.top)
        return mode != LINK and save.wrote(posixpath.basename(path), text)

    def _dirty(self) -> set[str]:
        """The submodules that differ from their own commit, or hold a new file, or a submodule
        that does. Each is asked itself: what git says of one from outside follows its settings."""
        found = set()
        for module in self.modules:
            args = ["diff", *PLAIN_DIFF, "--name-only", "-z", "HEAD", "--"]
            others = ["ls-files", "--others", "--exclude-standard", "-z"]
            if _git(args, self._at(module), True) or _git(others, self._at(module), True):
                found |= {m for m in self.modules if _under(module, m)}
        return found

    def compare(self, sha: str, name: str) -> Diff:
        """The agent files that differ between the commit and now: committed since, staged, not
        staged, or new and not ignored."""
        args = ["diff", *PLAIN_DIFF, "--raw", "--no-abbrev", "-z", sha, "--"]
        said = _paths(_git(args, self.top))
        differ = {path: (NOT_THERE, "") for path in self.new}
        modules = self._dirty()
        for n in range(0, len(said), 2):
            mode, now, blob = said[n].lstrip(":").split()[:3]
            path = said[n + 1]
            if MODULE in (mode, now):
                modules.add(path)
            else:
                differ[path] = (mode, blob)
        found = {p for p, was in differ.items() if self.counts(p) and not self._own(p, *was)}
        whole = {m for m in modules if self._whole(m)}
        # A submodule in one that is named already says nothing more.
        found |= {m for m in whole if not any(m != o and _under(m, o) for o in whole)}
        files = sorted(self._rel(p) for p in found)
        if files:
            verb = "file differs" if len(files) == 1 else "files differ"
            return Diff(True, files, f"{len(files)} agent {verb} from {name}")
        why = self._unsure()
        return Diff(None, [], why) if why else Diff(False, [], f"no agent file differs from {name}")

    def _unsure(self) -> str:
        """Why git's word that nothing changed could not be trusted, or ""."""
        if self.doubt:
            return self.doubt
        for pattern in self.watch:
            # A misspelt pattern would read as an agent that never changes.
            if not any(pattern.takes(self._rel(p), self._out(p)) for p in self.tracked):
                return f'the "watch" pattern {pattern.text} in {CONFIG} matches no agent file'
        return ""

    def fingerprint(self) -> str:
        """sha256 over the mode, path and blob id of each agent file as it is on disk now, and of
        each submodule that counts, by its commit. It needs no history. Raises Unsure where a
        comparison would say it cannot tell."""
        why = self._unsure()
        if why:
            raise Unsure(why)
        held = dict(self.index)
        # Unlike `git diff` it never writes the index; a file only touched is hashed for nothing.
        said = _paths(_git(["diff-files", *PLAIN_DIFF, "--raw", "-z"], self.top))
        # What is on disk is not what the index holds, or is not in it: hashed below.
        held.update({path: ("", "") for path in (*said[1::2], *self.new)})
        dirty = self._dirty()
        found, to_hash = [], []
        for path, (mode, blob) in held.items():
            if path in self.modules:
                if not self._whole(path):
                    continue
                if path in dirty:
                    raise Unsure(f"the submodule {self._rel(path)} holds changes of its own")
                sha = blob or _line(_git(["rev-parse", "HEAD"], self._at(path), True))
                found.append((MODULE, path, sha))
            elif path in self.gone or not self.counts(path) or self._ours(path):
                continue
            elif mode:
                found.append((mode, path, blob))
            elif os.path.lexists(self._at(path)):
                to_hash.append(path)
        # First, as git would wait for ever on a pipe.
        modes = {path: self._mode(path) for path in to_hash}
        blobs = self._blobs(to_hash)
        found += [(modes[path], path, blobs[path]) for path in to_hash]
        lines = sorted((mode, os.fsencode(path), blob) for mode, path, blob in found)
        text = b"".join(b"%s %s %s\0" % (m.encode(), p, b.encode()) for m, p, b in lines)
        return hashlib.sha256(text).hexdigest()

    def _mode(self, path: str) -> str:
        mode = os.lstat(self._at(path)).st_mode
        if stat.S_ISLNK(mode):
            return LINK
        if not stat.S_ISREG(mode):
            raise Unsure(f"{self._rel(path)} is not a file git can hold")
        return "100755" if mode & stat.S_IXUSR else "100644"

    def _blobs(self, paths: list[str]) -> dict[str, str]:
        """The id git would give each file on disk, with nothing written to the repo."""
        links = {path for path in paths if os.path.islink(self._at(path))}
        # Git reads a list of names line by line, and one that starts with a quote as quoted.
        alone = {path for path in paths if "\n" in path or path.startswith('"')} - links
        rest = [path for path in paths if path not in links | alone]
        names = b"".join(os.fsencode(path) + b"\n" for path in rest)
        said = _git(["hash-object", "--stdin-paths"], self.top, given=names) if rest else b""
        told = _line(said).split("\n") if rest else []
        ids = {path: told[n] for n, path in enumerate(rest)}
        for path in links:
            text = os.fsencode(os.readlink(self._at(path)))
            ids[path] = _line(_git(["hash-object", "--stdin"], self.top, given=text))
        for path in alone:
            ids[path] = _line(_git(["hash-object", "--", path], self.top))
        return ids


@contextlib.contextmanager
def _asking():
    """A file or folder that cannot be looked at is one that may have changed."""
    try:
        yield
    except OSError as e:
        raise Unsure(f"{e.filename or 'a file'} cannot be read: {e.strerror or e}") from None


def _repo(folder: Path) -> _Repo:
    cfg = load_config(folder / CONFIG, program=False)
    with _asking():
        return _Repo(folder, cfg["agent"]["command"], cfg.get("watch", []))


def since(commit: str, folder: Path = Path(".")) -> Diff:
    """The agent files that differ between `commit` and now, for the agent in `folder`. When git
    cannot say, `changed` is None and `why` is the reason. Raises Stop on a config a run would
    refuse."""
    try:
        return _against(_repo(folder), commit)
    except Unsure as e:
        return Diff(None, [], str(e))


def fingerprint(folder: Path = Path(".")) -> tuple[str, str]:
    """A sha256 of the agent files as they are now and "", or "" and the reason when `since` would
    say it cannot tell. The files alone decide it: two checkouts of the same files give the same
    one, whatever their history. Raises Stop as `since` does."""
    try:
        return _hashed(_repo(folder)), ""
    except Unsure as e:
        return "", str(e)


def _hashed(repo: _Repo) -> str:
    with _asking():
        return repo.fingerprint()


def _against(repo: _Repo, commit: str) -> Diff:
    try:
        sha = repo.commit(commit)
        name = sha[:7] if sha.startswith(commit) else f"{commit} ({sha[:7]})"
        with _asking():
            return repo.compare(sha, name)
    except Unsure as e:
        return Diff(None, [], str(e))


# ----- what a run records -------------------------------------------------------------------


def _named(files: list[str]) -> str:
    more = f" and {len(files) - 3} more" if len(files) > 3 else ""
    return ", ".join(files[:3]) + more


def _record(
    commit: str | None, clean: bool | None, files: list[str], why: str, fingerprint: str = ""
) -> dict:
    said = {"commit": commit, "clean": clean, "uncommitted": files[:NAMES_KEPT], "why": why}
    return {**said, "fingerprint": fingerprint}


def state(folder: Path = Path(".")) -> dict:
    """The agent files as a run finds them: HEAD's full sha and whether they are what it holds.
    `clean` is True only when git can show that they are; None when it cannot say. `fingerprint`
    is `fingerprint`'s, uncommitted changes and all, and "" when it cannot say."""
    files = ""
    try:
        repo = _repo(folder)
        with contextlib.suppress(Unsure):
            files = _hashed(repo)
        sha = repo.commit("HEAD")
        with _asking():
            diff = repo.compare(sha, "HEAD")
    except Unsure as e:
        return _record(None, None, [], str(e), files)
    if diff.changed is None:
        return _record(sha, None, [], diff.why, files)
    said = f"it ran with uncommitted agent changes: {_named(diff.files)}" if diff.changed else ""
    return _record(sha, not diff.changed, diff.files, said, files)


def unsettled(before: dict) -> dict:
    """What a run that ended records until `settle` has looked: no proof of anything."""
    if before["clean"] is not True:
        return {**before, "fingerprint": ""}
    return _record(before["commit"], None, [], "it ended before it looked at the agent files again")


def settle(before: dict, folder: Path = Path(".")) -> dict:
    """What the run records once it ends: `before`, unless an agent file changed while it ran. The
    fingerprint stays only when the files give the same one now.
    Whatever goes wrong here, every call is made by now: it cannot tell, and the run goes on."""
    clean, files, after = before["clean"] is True, "", Diff(False, [], "")
    try:
        if clean:
            after = since(before["commit"], folder)
        if before["fingerprint"]:
            files = fingerprint(folder)[0]
    except Stop:
        after = Diff(None, [], f"{CONFIG} could not be read when it ended")
    except Exception as e:
        why = f"the agent files could not be looked at when it ended ({type(e).__name__})"
        after = Diff(None, [], why)
    same = files if files == before["fingerprint"] else ""
    if after.changed is False or not clean:
        return {**before, "fingerprint": same}
    if after.changed is None:
        return _record(before["commit"], None, [], after.why, same)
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
    return since_runs(runs, folder)


def since_runs(runs: dict[str, dict], folder: Path = Path(".")) -> Diff:
    """The agent files that differ between any of these runs, result files by run id, and now. A
    run that holds the fingerprint of its files is judged by that, with commits in between or none;
    one that does not, or when there is none to be had now, by its commit. A fingerprint names no
    file: where only that shows a change, `files` is empty. Raises Stop as `since` does."""
    try:
        repo = _repo(folder)
    except Unsure as e:
        return Diff(None, [], str(e))
    now = ""
    with contextlib.suppress(Unsure):
        now = _hashed(repo)
    files: set[str] = set()
    doubt, known, unnamed = "", {}, False
    for run_id in sorted(runs, key=id_order, reverse=True):
        tree = runs[run_id].get("agent_files")
        tree = tree if isinstance(tree, dict) else {}
        commit, clean, held = tree.get("commit"), tree.get("clean"), tree.get("fingerprint")
        held = held if isinstance(held, str) and _FINGERPRINT.fullmatch(held) else ""
        if now and held == now:
            continue
        differ: list[str] = []
        if clean is True and isinstance(commit, str) and _SHA.fullmatch(commit):
            if commit not in known:
                known[commit] = _against(repo, commit)
            differ = known[commit].files
            why = known[commit].why if known[commit].changed is None else ""
        elif isinstance(tree.get("why"), str) and tree["why"]:
            why = tree["why"] if clean is False else f"when it ran, {tree['why']}"
        else:
            why = "it did not record whether the agent had uncommitted changes"
        files.update(differ)
        if now and held:
            # It ran on other files than those of now, whatever git can say of its commit.
            unnamed = unnamed or not differ
            continue
        doubt = doubt or (f"run {run_id}: {why}" if why else "")
    newest = f"run {next(iter(runs))}" if len(runs) == 1 else "these cases last ran"
    if unnamed:
        return Diff(True, [], f"the agent files changed since {newest}")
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
