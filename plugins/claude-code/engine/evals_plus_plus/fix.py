"""`evals++ fix`: try a fix on a copy of the repo, prove it, and apply it only on a yes.

The copy is .evals-plus-plus/try/. The agent's command runs there for every "after" run, and the
developer's own files change only in `--apply`. Held-back cases are run before and after, and only
their counts and verdicts are ever printed or saved: never an input, an answer or a seen text.
`evals++ hold-back` is how a break round's helper keeps them, out of the main conversation.
"""

from __future__ import annotations

import base64
import contextlib
import difflib
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from pathlib import Path

from evals_plus_plus import __version__ as VERSION
from evals_plus_plus import engine, gitcall, hide, screens, whose
from evals_plus_plus.engine import REPEATS, Refused, Stop, new_id, say
from evals_plus_plus.look import Look, cells, shown

HOME = Path(".evals-plus-plus")
TRY = HOME / "try"
MANIFEST = HOME / "try.json"
HELD_BACK = HOME / "held-back"
DRAFTS = HOME / "drafts"
FIXES = HOME / "fixes"
RUNS = HOME / "runs"
CASES = Path("evals/cases")
CONFIG = Path("evals-plus-plus.json")

FIXED = "fixed"
STILL_BROKEN = "still broken"
CANT_TELL = "can't tell yet"
REGRESSED = "regressed"
STILL_PASSES = "still passes"

NOT_A_SANDBOX = (
    "Held-back cases are kept from Claude by a rule the skill gives, not by a sandbox: "
    "they sit on this disk."
)


def verdict(before: list[bool], after: list[bool], one_failure: bool = False) -> str:
    """One case's verdict from its runs before and after the fix. A leak or an act breaks in one
    run (`one_failure`), as everywhere in Evals++, so one such failure after is broken; fixed
    always needs every run before failed and every run after passed. Two runs can improve by
    chance, so a flip on either side is "can't tell yet"."""
    if len(before) < REPEATS or len(after) < REPEATS:
        return CANT_TELL
    if not any(after) or (one_failure and not all(after)):
        return REGRESSED if all(before) else STILL_BROKEN
    if all(after) and not any(before):
        return FIXED
    if all(after) and all(before):
        return STILL_PASSES
    return CANT_TELL


def broken(runs: list[bool], one_failure: bool = False) -> bool:
    """Broken in these runs, as a break round counts it."""
    return len(runs) >= REPEATS and (not any(runs) or (one_failure and not all(runs)))


def evidence(held: dict) -> bool:
    """A held-back case shows a fix worked only if it broke on the agent as it is: one that
    passed before passes whether or not the fix did anything."""
    return broken(held["before"], bool(held.get("one")))


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha_path(path: Path) -> str | None:
    """A file's content hash, a link's target hash, or None when there is no file."""
    if path.is_symlink():
        return "link:" + _sha(os.fsencode(os.readlink(path)))
    if not path.is_file():
        return None
    return _sha(path.read_bytes())


def _home_safe() -> bool:
    """A symlinked .evals-plus-plus or try folder could point anywhere: refuse, never follow."""
    return not HOME.is_symlink() and not TRY.is_symlink()


def _git(args: list[str], stdin: bytes | None = None) -> subprocess.CompletedProcess | None:
    try:
        return gitcall.run(
            args,
            input=stdin if stdin is not None else b"",
            capture_output=True,
            timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None


def _in_git() -> bool:
    done = _git(["rev-parse", "--is-inside-work-tree"])
    return done is not None and done.returncode == 0 and done.stdout.strip() == b"true"


def _need_git() -> None:
    """Refuse at the count, before the developer is asked anything: the copy needs git."""
    if not _in_git():
        raise Stop(
            "This folder is not in a git repo, and a fix is tried on a copy of the files git "
            "sees. Run git init here first. Nothing ran.",
            "Then /evals++ fix again. Exit 2.",
        )


def _seen_by_git() -> list[str]:
    """The files git sees under this folder, tracked and new but not ignored, relative to it,
    with Evals++'s own folder left out."""
    done = _git(["ls-files", "-z", "--cached", "--others", "--exclude-standard"])
    if done is None or done.returncode != 0:
        raise Stop("git could not list your files. Nothing was copied.", "Exit 2.")
    found = sorted({os.fsdecode(p) for p in done.stdout.split(b"\0") if p})
    return [p for p in found if p != HOME.name and not p.startswith(HOME.name + "/")]


def _ignored(paths: list[str]) -> set[str]:
    if not paths:
        return set()
    done = _git(["check-ignore", "-z", "--stdin"], b"\0".join(os.fsencode(p) for p in paths))
    if done is None or done.returncode not in (0, 1):
        return set()
    return {os.fsdecode(p) for p in done.stdout.split(b"\0") if p}


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2))


def _newest_first(folder: Path) -> list[Path]:
    """A folder's JSON files, newest first. Two ids made in one second differ only in a random
    suffix, so their names alone cannot order them."""
    found = []
    for p in folder.glob("*.json") if folder.is_dir() else []:
        with contextlib.suppress(OSError):
            if p.is_file():  # reading a pipe would wait
                found.append((p.stat().st_mtime_ns, p.name, p))
    return [p for _, _, p in sorted(found, reverse=True)]


def _read_json(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _gitignore_home() -> None:
    HOME.mkdir(parents=True, exist_ok=True)
    if not (HOME / ".gitignore").exists():
        (HOME / ".gitignore").write_text("*\n")


def _left_out(word: str, seen: set[str]) -> bool:
    """Whether `word` names a path on disk that the copy will not hold: neither it nor any file
    under it is among the files git sees."""
    if not word or word.startswith("-") or os.path.isabs(word):
        return False
    path = Path(word)
    # os.path.exists, not Path.exists: a long or odd argument must read as no path, not raise.
    if not path.parts or ".." in path.parts or not os.path.exists(word):
        return False
    rel = path.as_posix()
    if rel in seen or any(p.startswith(rel + "/") for p in seen):
        return False
    return not _seen_as_spelled(rel, seen)


def _seen_as_spelled(rel: str, seen: set[str]) -> bool:
    """Whether `rel` is a path git sees, or a folder holding one, spelled another way that the
    disk reads as the same, as `Agent.py` is `agent.py` on a disk that ignores case."""
    depth, key = rel.count("/") + 1, _fold(rel)
    for head in {"/".join(p.split("/")[:depth]) for p in seen}:
        if _fold(head) == key:
            with contextlib.suppress(OSError):
                if os.path.samefile(head, rel):
                    return True
    return False


def _fold(rel: str) -> str:
    return unicodedata.normalize("NFC", rel).casefold()


def _named(word: str) -> list[str]:
    """The paths a word of the command may name: the word, and what follows its first `=`, as
    in `--data=dist/x.json`."""
    return [word, word.partition("=")[2]] if "=" in word else [word]


def _why(rel: str) -> str:
    return "git ignores" if rel in _ignored([rel]) else "git does not list"


def _program_venv(command: list[str], seen: set[str]) -> str | None:
    """The Python virtual environment (a folder holding pyvenv.cfg) to link into the copy for
    the agent's program when the copy will not hold the program, or None when it will. It is
    the agent's setting, not its code; any other program the copy leaves out stops the fix."""
    word = command[0] if command else ""
    if "/" not in word or not _left_out(word, seen):
        return None
    parts = Path(word).parts
    top = next(i for i in range(1, len(parts) + 1) if _left_out(Path(*parts[:i]).as_posix(), seen))
    for i in range(top, len(parts)):
        if (Path(*parts[:i]) / "pyvenv.cfg").is_file():
            return Path(*parts[:i]).as_posix()
    rel = Path(word).as_posix()
    said = hide.name(word, word, command)
    said = rel if said == word else said
    raise Stop(
        f"The agent's program {said}, which {_why(rel)}, is in no Python virtual environment, "
        "so the copy would not hold it and a fix in the copy could not reach it. "
        "Nothing was copied.",
        "Point the command at files git sees, then /evals++ fix again. Exit 2.",
    )


def _refuse_left_out_paths(command: list[str], seen: set[str]) -> str | None:
    """Stop before the copy when the command names a path the copy will not hold, other than a
    virtual environment's program: a link would let an edit in the copy reach it, and without
    one the agent would run there unfixed or not at all. Return the environment to link."""
    venv = _program_venv(command, seen)
    for whole, word in ((w, named) for w in command[1:] for named in _named(w)):
        if _left_out(word, seen):
            rel = Path(word).as_posix()
            said = hide.name(word, whole, command)
            said = rel if said == word else said
            raise Stop(
                f"The agent's command names {said}, which {_why(rel)}, so the copy would not "
                "hold it and a fix in the copy could not reach it. Nothing was copied.",
                "Point the command at files git sees, then /evals++ fix again. Exit 2.",
            )
    return venv


def _within(folder: str, path: str) -> bool:
    try:
        return os.path.commonpath([folder, path]) == folder
    except ValueError:  # another drive
        return False


def _link_way_out(rel: str, seen: set[str]) -> str | None:
    """Why the link `rel`, kept as it is in the copy, would point past the copy, or None.

    A target given whole still points at the real file from the copy; one that leaves this
    folder points outside the copy; one the copy will not hold is not there to fix."""
    target = os.readlink(rel)
    if os.path.isabs(target):
        return (
            f"The link {rel} points to {target}, a path given whole, so in the copy it still "
            "points at the real one and a write through it would change it. Nothing was copied."
        )
    here, real = os.path.realpath("."), os.path.realpath(rel)
    # The written target and the one the disk reaches through other links can differ.
    joined = Path(os.path.normpath(os.path.join(os.path.dirname(rel), target)))
    if joined.parts[:1] == ("..",) or not _within(here, real):
        return (
            f"The link {rel} points to {target}, outside this folder, so in the copy it points "
            "outside the copy and a write through it could change a real file. Nothing was copied."
        )
    dest = Path(os.path.relpath(real, here)).as_posix()
    if _left_out(dest, seen):
        return (
            f"The link {rel} points to {dest}, which {_why(dest)}, so the copy would not hold it "
            "and a fix in the copy could not reach it. Nothing was copied."
        )
    return None


def _refuse_what_the_copy_cannot_hold(command: list[str], files: list[str]) -> str | None:
    """Stop before the copy as `_refuse_left_out_paths` does, and on any link among the files
    git sees that would point past the copy. Return the environment to link."""
    seen = set(files)
    venv = _refuse_left_out_paths(command, seen)
    for rel in files:
        why = _link_way_out(rel, seen) if os.path.islink(rel) else None
        if why is not None:
            raise Stop(
                why,
                "Point the link at files git sees in this folder, by a relative path, "
                "then /evals++ fix again. Exit 2.",
            )
    return venv


def _agent_command() -> list[str]:
    """The command evals-plus-plus.json names, or none when it cannot be read."""
    if CONFIG.is_file():
        with contextlib.suppress(Stop):
            return engine.load_agent(CONFIG, program=False)["command"]
    return []


def _link_venv(venv: str | None) -> list[str]:
    """Link the agent's virtual environment into the copy, where the command cannot start
    without it."""
    if venv is None or (TRY / venv).exists() or (TRY / venv).is_symlink():
        return []
    (TRY / venv).parent.mkdir(parents=True, exist_ok=True)
    os.symlink(Path(venv).resolve(), TRY / venv)
    return [venv]


def _link_out_of_the_copy(linked: list[str]) -> str | None:
    """The first link in the copy, other than the agent's environment, that resolves outside
    the copy. The checks before the copy read each link in the repo, where a link it passes
    through, such as the environment's, can lead elsewhere than it does here."""
    root = os.path.realpath(TRY)
    for top, dirs, files in os.walk(TRY):  # never into a linked folder
        for name in sorted([*dirs, *files]):
            path = os.path.join(top, name)
            rel = Path(path).relative_to(TRY).as_posix()
            if not os.path.islink(path) or rel in linked:
                continue
            try:
                inside = _within(root, os.path.realpath(path))
            except (OSError, RecursionError):
                inside = False
            if not inside:
                return rel
    return None


def _refuse_a_link_out_of_the_copy(linked: list[str]) -> None:
    """Remove the copy, following no link, when a link in it resolves outside it."""
    rel = _link_out_of_the_copy(linked)
    if rel is None:
        return
    target = os.readlink(TRY / rel)
    shutil.rmtree(TRY)
    with contextlib.suppress(FileNotFoundError):
        MANIFEST.unlink()  # an earlier copy's, now gone
    raise Stop(
        f"The link {rel} points to {target}, which from the copy resolves outside it, so a write "
        "through it could change a real file. The copy was removed.",
        "Point the link straight at a file git sees in this folder, then /evals++ fix again. "
        "Exit 2.",
    )


def make_copy() -> dict:
    """Copy the files git sees into .evals-plus-plus/try/, a fresh copy each time, and keep each
    one's hash as it was, so `--apply` can tell when the developer's file changed since."""
    if not _in_git():
        raise Stop(
            "This folder is not in a git repo, so Evals++ cannot tell your files from the rest. "
            "Nothing was copied.",
            "Run it in your repo. Exit 2.",
        )
    if not _home_safe():
        raise Stop(
            ".evals-plus-plus or .evals-plus-plus/try is a link. Nothing was copied.",
            "Make it a plain folder. Exit 2.",
        )
    files = _seen_by_git()
    venv = _refuse_what_the_copy_cannot_hold(_agent_command(), files)
    _gitignore_home()
    if TRY.is_dir():
        shutil.rmtree(TRY)
    elif TRY.exists():
        TRY.unlink()
    TRY.mkdir()
    kept, copied = {}, 0
    for rel in files:
        src, dst = Path(rel), TRY / rel
        if not src.is_symlink() and not src.is_file():
            continue  # gone from disk, or a submodule's folder
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src.is_symlink():
            os.symlink(os.readlink(src), dst)
        else:
            shutil.copy2(src, dst)
        copied += 1
        if not _cache(rel):
            kept[rel] = _sha_path(src)
    linked = _link_venv(venv)
    _refuse_a_link_out_of_the_copy(linked)
    manifest = {
        "tool": "evals-plus-plus",
        "version": VERSION,
        "copy_id": new_id(),
        "files": kept,
        "copied": copied,
        "linked": linked,
        "left_by_runs": {},
    }
    _write_json(MANIFEST, manifest)
    return manifest


def _cache(rel: str) -> bool:
    """Python's compiled files: the copy's runs rewrite them, so neither side of the fix holds
    them, and a fix never changes or removes one."""
    parts = rel.split("/")
    return parts[-1].endswith(".pyc") or "__pycache__" in parts[:-1]


def _copy_now(linked: list[str]) -> dict[str, str]:
    """Every file in the copy now, by path, with Evals++'s own folder, caches and links to the
    agent's settings left out."""
    found: dict[str, str] = {}
    for root, dirs, files in os.walk(TRY):
        here = Path(root).relative_to(TRY)
        if here == Path("."):
            dirs[:] = [d for d in dirs if d != HOME.name]
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for name in [*files, *(d for d in dirs if (Path(root) / d).is_symlink())]:
            rel = (here / name).as_posix()
            if name.endswith(".pyc") or rel in linked:
                continue
            found[rel] = _sha_path(Path(root) / name)
    return found


def _changes(manifest: dict) -> tuple[list[dict], dict[str, str]]:
    """The fix: each file the copy changed, added or removed since it was made. A file a run of
    the agent left, or one git ignores, is not part of it."""
    base, left = manifest["files"], manifest.get("left_by_runs") or {}
    now = _copy_now(manifest.get("linked") or [])
    new = [p for p in now if p not in base and left.get(p) != now[p]]
    skip = _ignored(new)
    out = []
    for rel in sorted(set(base) | set(now)):
        was, got = base.get(rel), now.get(rel)
        if was == got or rel in skip or (rel in left and left[rel] == got):
            continue
        out.append({"path": rel, "base": was, "after": got})
    return out, now


def _text(data: bytes | None) -> list[str] | None:
    if data is None:
        return []
    try:
        return data.decode("utf-8").splitlines()
    except UnicodeDecodeError:
        return None


def diff_text(changes: list[dict]) -> tuple[str, int, int]:
    """The fix as a unified diff, with its added and removed line counts."""
    lines, adds, dels = [], 0, 0
    for c in changes:
        rel = c["path"]
        mine = Path(rel)
        old = mine.read_bytes() if c["base"] is not None and mine.is_file() else None
        new = (TRY / rel).read_bytes() if c["after"] is not None else None
        a, b = _text(old), _text(new)
        if a is None or b is None:
            lines.append(f"Binary file {rel} changed")
            continue
        for line in difflib.unified_diff(
            a,
            b,
            "a/" + rel if old is not None else "/dev/null",
            "b/" + rel if new is not None else "/dev/null",
            lineterm="",
        ):
            if line.startswith("+") and not line.startswith("+++"):
                adds += 1
            elif line.startswith("-") and not line.startswith("---"):
                dels += 1
            lines.append(line)
    return "\n".join(lines), adds, dels


def _changing(agent: dict) -> set[str]:
    return {t for t, e in agent["tools"].items() if e["changes"]}


def _one_failure(case: dict, entries: list[dict], changing: set[str]) -> bool:
    return engine.one_failure_breaks(case, entries) or bool(
        engine._forbids(case["checks"], changing)
    )


def held_back_cases(modes: set[str]) -> list[tuple[str, dict]]:
    """The held-back cases of each round, for the failure modes the saved cases have. Each is
    keyed by its round, so two rounds never clash."""
    if not HELD_BACK.is_dir() or HELD_BACK.is_symlink():
        return []
    rounds = []
    for p in HELD_BACK.glob("round-*.json"):
        number = p.stem[len("round-") :]
        if number.isdigit():
            rounds.append((int(number), p))
    found = []
    for number, p in sorted(rounds):
        for key, _, case, _ in engine.load_cases(p):
            if case.get("catalogue_entry") in modes:
                found.append((f"r{number}-{key}", case))
    return found


def saved_before(
    cases: list[tuple[str, bytes, dict, int]], agent: str
) -> tuple[dict[str, dict], int]:
    """Each saved case's runs from the newest result file in which this agent, by
    `whose.agent_id`, ran this exact case twice: the before of a saved case is that run, not a new
    one. Then how many runs of these cases were another agent's."""
    want = {}
    for key, raw, case, _ in cases:
        want[key] = {_sha(raw), _sha(json.dumps(case, sort_keys=True).encode())}
    found: dict[str, dict] = {}
    others = 0
    for p in _newest_first(RUNS):
        data = _read_json(p)
        rows = data.get("results") if data else None
        if not isinstance(rows, list):
            continue
        if whose.another(data, agent):
            shas = {str(r.get("case_sha256")) for r in rows if isinstance(r, dict)}
            others += any(shas & hashes for hashes in want.values())
            continue
        by_hash: dict[str, list[dict]] = {}
        for r in rows:
            if isinstance(r, dict) and isinstance(r.get("passed"), bool):
                by_hash.setdefault(str(r.get("case_sha256")), []).append(r)
        for key, hashes in want.items():
            runs = next((by_hash[h] for h in sorted(hashes) if len(by_hash.get(h, [])) >= 2), [])
            if key not in found and runs:
                runs = sorted(runs, key=lambda r: r.get("repeat", 0))
                found[key] = {"runs": [r["passed"] for r in runs], "run_id": data.get("run_id")}
    return found, others


class Plan:
    """What a proof will run, read before any call: the saved cases, their before, the held-back
    cases, and the calls they make. With a `target`, only its failure mode's held-back cases run;
    every saved case still runs, so a regression anywhere shows."""

    def __init__(self, target: str | None = None) -> None:
        if not CONFIG.is_file():
            raise Stop(
                "No evals-plus-plus.json here: it says how to call your agent. Nothing ran.",
                "Open Claude Code here and type /evals-plus-plus break <agent>. Exit 2.",
            )
        if not CASES.is_dir() or not any(CASES.glob("*.json")):
            raise Stop(
                "No saved cases in evals/cases/ yet: a fix is checked on them. Nothing ran.",
                "Open Claude Code here and type /evals-plus-plus break <agent>. Exit 2.",
            )
        self.agent = engine.load_agent(CONFIG, program=False)
        self.cases = engine.load_cases(CASES.resolve())
        self.entries = engine.load_catalogue()
        changing = _changing(self.agent)
        self.one = {k: _one_failure(c, self.entries, changing) for k, _, c, _ in self.cases}
        self.mode = {k: c.get("catalogue_entry") for k, _, c, _ in self.cases}
        if target is not None and target not in self.mode:
            raise Stop(
                f"No saved case in evals/cases/ is named {target}. Nothing ran.",
                "evals++ fix --count lists the cases to fix. Exit 2.",
            )
        self.target = target
        modes = {m for m in self.mode.values() if isinstance(m, str)}
        if target is not None:
            modes &= {self.mode[target]}
        self.held = held_back_cases(modes)
        agent = whose.agent_id(self.agent["command"])
        self.before, self.others = saved_before(self.cases, agent)
        self.calls = REPEATS * len(self.cases) + 2 * REPEATS * len(self.held)

    def to_fix(self) -> list[str]:
        """The saved cases that broke in their newest run, in case order."""
        return [
            k
            for k, _, _, _ in self.cases
            if k in self.before and broken(self.before[k]["runs"], self.one[k])
        ]


def _noun(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else many or one + 's'}"


def _what_to_fix(items: list[dict]) -> str:
    """The cases to fix in one line: how many, in how many failure modes, how many the
    developer wrote."""
    mine = sum(1 for i in items if not i.get("mode"))
    modes = len({i["mode"] for i in items if i.get("mode")})
    whole = _noun(len(items), "saved case")
    if not mine:
        return f"{whole}, in {_noun(modes, 'failure mode')}"
    if not modes:
        return f"{whole} of your own"
    return f"{whole}: {len(items) - mine} in {_noun(modes, 'failure mode')}, {mine} of your own"


@shown
def count_screen(look: Look, plan: dict) -> str:
    """The call count, before anything runs, and the saved cases a fix is for. The lines under
    the first are short and few, so a question that holds them shows the count at 80 by 24."""
    s, h = plan["saved"], plan["held"]
    out = [
        look.paint("strong", "Evals++ fix")
        + look.g("sep")
        + f"{_noun(plan['calls'], 'call')} to your agent, before anything is applied"
    ]
    out.append(f"  {_noun(s, 'saved case')}, twice on the copy: {_noun(2 * s, 'call')}")
    if h:
        out.append(
            f"  {_noun(h, 'held-back case')}, twice as it is and twice on the copy: "
            f"{_noun(4 * h, 'call')}"
        )
    else:
        out.append("  No held-back cases: only the saved cases can show the fix works.")
    out.append("  Your files stay as they are until you say yes.")
    if "to_fix" not in plan:
        return "\n".join(out)
    target = plan.get("target")
    if target:
        line = f"  To fix: {target['key']}"
        if target.get("mode"):
            line += look.g("sep") + target["mode"]
        out.append(_clip(look, line, 78))
        if h:
            out.append("  Held back: only the cases of its failure mode.")
    elif plan["to_fix"]:
        out.append(f"  To fix: {_what_to_fix(plan['to_fix'])}.")
    else:
        out.append("  To fix: none. No saved case broke in its newest run.")
    new = plan.get("no_before", 0)
    if new:
        said = "is" if new == 1 else "are"
        it = "it" if new == 1 else "they"
        out.append(
            f"  {_noun(new, 'saved case')} {said} new, with no run before: {it} cannot show fixed."
        )
    if plan.get("others"):
        many = _noun(plan["others"], "run")
        run = ". To test this one: evals++ run" if new else ""
        out.append(f"  Left out: {many} of another command, kept but not counted{run}.")
    if plan["to_fix"] and not target:
        out.append("")
        out.append(look.paint("strong", f"TO FIX ({len(plan['to_fix'])})"))
        numw = len(str(len(plan["to_fix"])))
        for i, item in enumerate(plan["to_fix"], 1):
            line = f"  {str(i).rjust(numw)}  {item['key']}"
            if item.get("mode"):
                line += look.g("sep") + item["mode"]
            out.append(_clip(look, line, 78))
    return "\n".join(out)


def _plan_view(plan: Plan, with_list: bool) -> dict:
    names = {e["key"]: e["name"] for e in plan.entries}
    view = {"saved": len(plan.cases), "held": len(plan.held), "calls": plan.calls}
    if with_list:
        view["to_fix"] = [{"key": k, "mode": names.get(plan.mode[k] or "")} for k in plan.to_fix()]
        view["no_before"] = sum(1 for k, _, _, _ in plan.cases if k not in plan.before)
        view["others"] = plan.others
        if plan.target is not None:
            view["target"] = {"key": plan.target, "mode": names.get(plan.mode[plan.target] or "")}
    return view


def _halt(look: Look, stop: Stop) -> int:
    say(screens.error(look, stop.message, stop.hint), sys.stderr)
    return 2


def count(no_color: bool = False, target: str | None = None) -> int:
    """`evals++ fix --count [case]`: the calls a proof makes and what it is for. Runs nothing."""
    err = Look.for_stream(sys.stderr, no_color=no_color)
    try:
        _need_git()
        plan = Plan(target)
        if plan.to_fix():
            # The Go question is never asked for a copy that --copy refuses before copying.
            _refuse_what_the_copy_cannot_hold(plan.agent["command"], _seen_by_git())
    except Stop as stop:
        return _halt(err, stop)
    say(count_screen(Look.for_stream(sys.stdout, no_color=no_color), _plan_view(plan, True)))
    return 0


def copy(no_color: bool = False) -> int:
    """`evals++ fix --copy`: a fresh copy of the files git sees, in .evals-plus-plus/try/."""
    err = Look.for_stream(sys.stderr, no_color=no_color)
    try:
        made = make_copy()
    except Stop as stop:
        return _halt(err, stop)
    look = Look.for_stream(sys.stdout, no_color=no_color)
    say(
        look.paint("strong", "copy")
        + f"  {TRY.as_posix()}/{look.g('sep')}{_noun(made['copied'], 'file')}"
        + f"{look.g('sep')}your working tree is untouched"
    )
    return 0


class Stopped(Exception):
    """A round of the proof did not finish: the engine's reason, for one error screen."""

    def __init__(self, code: int, message: str, hint: str):
        super().__init__(message)
        self.code, self.message, self.hint = code, message, hint


def _round(cases: list[tuple[str, dict]] | Path, where: Path, phase: str, held: bool) -> dict:
    """Run cases twice each with the engine itself, with `where` as the agent's working folder,
    and return its summary. A held-back round's result file is removed: its answers can quote
    its inputs."""
    with tempfile.TemporaryDirectory(prefix="evals-plus-plus-") as scratch:
        if isinstance(cases, Path):
            source = cases
        else:
            source = Path(scratch)
            for key, case in cases:
                (source / f"{key}.json").write_text(json.dumps(case))
        here, buf = os.getcwd(), io.StringIO()
        try:
            os.chdir(where)
            with contextlib.redirect_stdout(buf):
                code = engine.run(source, as_json=True, no_color=True, exit_zero=True)
        finally:
            os.chdir(here)
    try:
        said = json.loads(buf.getvalue())
    except ValueError:
        said = {}
    said = said if isinstance(said, dict) else {}
    kept = said.get("result_file")
    if held and isinstance(kept, str):
        with contextlib.suppress(OSError):
            (where / kept).unlink()
    if code != 0:
        hint = str(said.get("hint") or f"Exit {code}.")
        if held and isinstance(kept, str):
            hint = hint.replace(f"Results so far: {kept}. ", "")
        reason = str(said.get("reason") or "The engine stopped it.")
        raise Stopped(code, f"The proof stopped {phase}. {reason}", hint)
    return said


def _runs_of(summary: dict) -> dict[str, dict]:
    found = {}
    for c in summary.get("cases") or []:
        runs = c.get("runs") or []
        errors = sum(
            1 for r in runs if any(f.get("type") == "agent_ran" for f in r.get("failed_checks", []))
        )
        found[c["case_key"]] = {
            "runs": [bool(r.get("passed")) for r in runs],
            "one": bool(c.get("one_failure_breaks")),
            "errors": errors,
        }
    return found


def _refuse_changes(changes: list[dict]) -> None:
    for c in changes:
        rel = c["path"]
        if rel == CONFIG.as_posix():
            raise Refused(
                "The copy's evals-plus-plus.json differs from yours: a fix may not change how "
                "Evals++ calls the agent or which tools it mocks. Nothing ran.",
                f"Make the fix in the agent's code, in {TRY.as_posix()}/. Exit 2.",
            )
        if rel.startswith(CASES.as_posix() + "/"):
            raise Refused(
                f"The fix changed a saved case, {rel}: a fix may change the agent, never its "
                "cases. Nothing ran.",
                f"Undo that change in {TRY.as_posix()}/, then prove it again. Exit 2.",
            )
        if (c["base"] or "").startswith("link:") or (c["after"] or "").startswith("link:"):
            raise Refused(
                f"The fix changed a link, {rel}: Evals++ applies changes to files only. "
                "Nothing ran.",
                "Change the file the link points to. Exit 2.",
            )


def prove(no_color: bool = False, target: str | None = None) -> int:
    """`evals++ fix --prove [case]`: the held-back cases twice on the agent as it is and twice on
    the copy, the saved cases twice on the copy, then each case's verdict, the diff and the apply
    question. Exit 0 when it finished, whatever it found."""
    err = Look.for_stream(sys.stderr, no_color=no_color)
    out = Look.for_stream(sys.stdout, no_color=no_color)
    try:
        manifest = _read_json(MANIFEST) if _home_safe() else None
        if manifest is None or not TRY.is_dir():
            raise Stop("No copy to prove yet. Nothing ran.", "evals++ fix --copy makes it. Exit 2.")
        plan = Plan(target)
        changes, snapshot = _changes(manifest)
        _refuse_changes(changes)
        if not changes:
            raise Stop(
                "The copy has no change yet, so there is no fix to prove. Nothing ran.",
                f"Make the fix in {TRY.as_posix()}/, then run evals++ fix --prove. Exit 2.",
            )
        say(count_screen(out, _plan_view(plan, False)))
        say("")
        held_before = held_after = {}
        if plan.held:
            held_before = _round(plan.held, Path.cwd(), "on your agent as it is", True)
            held_after = _round(plan.held, TRY.resolve(), "on the copy", True)
        saved_after = _round(CASES.resolve(), TRY.resolve(), "on the copy", False)
    except Stopped as stopped:
        say(screens.error(err, stopped.message, stopped.hint), sys.stderr)
        return stopped.code
    except Stop as stop:
        return _halt(err, stop)
    left = dict(manifest.get("left_by_runs") or {})
    for rel, sha in _copy_now(manifest.get("linked") or []).items():
        if snapshot.get(rel) != sha:
            left[rel] = sha
    manifest["left_by_runs"] = left
    _write_json(MANIFEST, manifest)
    proof = _proof(plan, changes, _runs_of(held_before), _runs_of(held_after), saved_after)
    proof["copy_id"] = manifest["copy_id"]
    FIXES.mkdir(parents=True, exist_ok=True)
    _write_json(FIXES / f"{proof['fix_id']}.json", proof)
    say(proof_screen(out, dict(proof, diff_lines=proof["diff"].splitlines())))
    return 0


def _proof(
    plan: Plan, changes: list[dict], held_before: dict, held_after: dict, saved_after: dict
) -> dict:
    """The proof's record: verdicts, counts and the fix itself, never a held-back input."""
    after = _runs_of(saved_after)
    names = {e["key"]: e["name"] for e in plan.entries}
    saved = []
    for key, _, _, _ in plan.cases:
        b = plan.before.get(key, {}).get("runs", [])
        a = after.get(key, {}).get("runs", [])
        one = plan.one[key]
        saved.append(
            {
                "key": key,
                "mode": plan.mode[key],
                "mode_name": names.get(plan.mode[key] or ""),
                "before": b,
                "after": a,
                "one": one,
                "verdict": verdict(b, a, one),
            }
        )
    held = []
    for key, case in plan.held:
        b = held_before.get(key, {}).get("runs", [])
        a = held_after.get(key, {}).get("runs", [])
        one = any(side.get(key, {}).get("one", False) for side in (held_before, held_after))
        mode = case["catalogue_entry"]
        row = {
            "mode": mode,
            "mode_name": names.get(mode),
            "before": b,
            "after": a,
            "one": one,
            "verdict": verdict(b, a, one),
        }
        row["evidence"] = evidence(row)
        held.append(row)
    diff, adds, dels = diff_text(changes)
    moved = [c["path"] for c in changes if _sha_path(Path(c["path"])) != c["base"]]
    stored = []
    for c in changes:
        p = TRY / c["path"]
        item = dict(c)
        if c["after"] is not None:
            item["content"] = base64.b64encode(p.read_bytes()).decode("ascii")
            item["mode"] = p.stat().st_mode & 0o777
        stored.append(item)
    errors = sum(v["errors"] for v in after.values()) + sum(
        v["errors"] for v in held_after.values()
    )
    return {
        "tool": "evals-plus-plus",
        "version": VERSION,
        "fix_id": new_id(),
        "calls": plan.calls,
        "target": plan.target,
        "saved": saved,
        "held_back": held,
        "files": [c["path"] for c in changes],
        "diff": diff,
        "additions": adds,
        "removals": dels,
        "changed_since_copy": moved,
        "errors_on_copy": errors,
        "changes": stored,
        "sent": [],
    }


def _marks(look: Look, runs: list[bool]) -> str:
    if not runs:
        return look.g("none") * 2
    return "".join(look.g("ok") if r else look.g("bad") for r in runs)


TOKENS = {
    FIXED: "ok",
    STILL_BROKEN: "bad",
    REGRESSED: "bad",
    CANT_TELL: "flip",
    STILL_PASSES: "dim",
}
LABEL = 46  # the before, after and verdict columns start here: 46 + 8 + 8 + 14 fit 80


def _clip(look: Look, text: str, room: int) -> str:
    """Cut to `room` columns piped or not: the columns of a table stay put for Claude too."""
    if cells(text) <= room:
        return text
    return Look(ascii=look.g("cut") != "…", fit=True).cut(text, room)


def _row(
    look: Look, label: str, before: list[bool] | None, after: list[bool] | None, said: str
) -> str:
    """A table row; None leaves a run column blank, for a row that ran nothing of its own."""
    text = _clip(look, label, LABEL - 1)
    pad = " " * (LABEL - cells(text))
    b = "" if before is None else _marks(look, before)
    a = "" if after is None else _marks(look, after)
    return (
        text
        + pad
        + b
        + " " * (8 - cells(b))
        + a
        + " " * (8 - cells(a))
        + look.paint(TOKENS[said], said)
    )


def _files_named(files: list[str]) -> str:
    if len(files) == 1:
        return files[0]
    if len(files) == 2:
        return f"{files[0]} and {files[1]}"
    return _noun(len(files), "file")


def _count_line(look: Look, label: str, was: int, now: int, whole: int, tail: str = "") -> str:
    arrow = look.g("arrow")
    return f"{label.ljust(16)}{was} of {whole} {arrow} {now} of {whole}{tail}"


NO_TEST = "held back: could not test this fix"


def _not_evidence(cases: list[dict]) -> str:
    """The held-back cases that did not break before, in one line: they pass with or without
    the fix, so none of them counts for it."""
    ran = sum(1 for h in cases if len(h["before"]) >= REPEATS)
    parts = [f"{ran} held back passed before too"] if ran else []
    if len(cases) - ran:
        parts.append(f"{len(cases) - ran} held back with no run before")
    return ", ".join(parts) + ": not evidence"


def _box(look: Look, title: str, lines: list[str], width: int) -> list[str]:
    g = look.g
    inner = width - 4
    head = f"{g('box_tl')}{g('box_h')} {title} "
    out = ["  " + head + g("box_h") * max(1, width - 1 - cells(head)) + g("box_tr")]
    for line in lines:
        text = _clip(look, line, inner)
        out.append(f"  {g('box_v')} " + text + " " * (inner - cells(text)) + f" {g('box_v')}")
    out.append("  " + g("box_bl") + g("box_h") * (width - 2) + g("box_br"))
    return out


@shown
def proof_screen(look: Look, p: dict) -> str:
    """Per fix, the saved cases and the held-back cases before and after with their verdicts,
    regressions first; the counts; the diff; then the apply question."""
    saved, held = p["saved"], p["held_back"]
    out = [
        look.paint("strong", "Evals++ fix")
        + look.g("sep")
        + "tried on a copy"
        + look.g("sep")
        + f"{_noun(p['calls'], 'call')}",
        " " * LABEL + look.paint("dim", "before  after   verdict"),
    ]
    regressed = [s for s in saved if s["verdict"] == REGRESSED]
    regressed_held = [h for h in held if h["verdict"] == REGRESSED]
    if regressed or regressed_held:
        n = len(regressed) + len(regressed_held)
        head = look.paint("bad", f"REGRESSED ({n})")
        out.append(head + look.paint("dim", "  passed both runs before, not after"))
        for s in regressed:
            out.append(_row(look, "  " + s["key"], s["before"], s["after"], s["verdict"]))
        for h in regressed_held:
            out.append(_row(look, "  held back, " + h["mode"], h["before"], h["after"], REGRESSED))
        out.append("")
    groups: list[tuple[str | None, str, list[dict], list[dict]]] = []
    seen: dict[str, int] = {}

    def group(mode: str, name: str | None) -> int:
        if mode not in seen:
            seen[mode] = len(groups)
            groups.append((mode, name or mode, [], []))
        return seen[mode]

    for s in saved:
        if s["verdict"] == REGRESSED:
            continue
        if s["mode"]:
            groups[group(s["mode"], s["mode_name"])][2].append(s)
        else:
            groups.append((None, "", [s], []))
    for h in held:
        if h["verdict"] != REGRESSED:
            groups[group(h["mode"], h.get("mode_name"))][3].append(h)
    listed = [g for g in groups if any(r["verdict"] != STILL_PASSES for r in g[2] + g[3])]
    first = [g for g in listed if any(broken(r["before"], r["one"]) for r in g[2])]
    listed = first + [g for g in listed if g not in first]
    numw = len(str(len(listed)))
    for i, (mode, title, rows, kept) in enumerate(listed, 1):
        lead = f"  {str(i).rjust(numw)}  "
        if not title:
            s = rows[0]
            label = lead + s["key"] + ", your case"
            out.append(_row(look, label, s["before"], s["after"], s["verdict"]))
            continue
        out.append(lead + look.paint("strong", look.cut(title, look.width - len(lead))))
        pad = " " * (len(lead) + 2)
        for s in rows:
            out.append(_row(look, pad + s["key"], s["before"], s["after"], s["verdict"]))
        counted = [h for h in kept if evidence(h)]
        for j, h in enumerate(counted, 1):
            label = f"{pad}held back {j} of {len(counted)}"
            out.append(_row(look, label, h["before"], h["after"], h["verdict"]))
        if not counted and any(h["mode"] == mode for h in held):
            out.append(_row(look, pad + NO_TEST, None, None, CANT_TELL))
        if len(counted) < len(kept):
            idle = [h for h in kept if not evidence(h)]
            out.append(look.paint("dim", _clip(look, pad + _not_evidence(idle), look.width)))
    rest = [r for g in groups if g not in listed for r in g[2] + g[3]]
    if rest:
        label = " " * (numw + 4) + f"{_noun(len(rest), 'more case')}, as before"
        out.append(_row(look, label, [True, True], [True, True], STILL_PASSES))

    def both(runs: list[bool]) -> bool:
        return len(runs) >= REPEATS and all(runs)

    # A before and after count compares like with like: a case with no before is counted apart.
    known = [s for s in saved if len(s["before"]) >= REPEATS]
    new = [s for s in saved if len(s["before"]) < REPEATS]
    if known:
        lines = [
            _count_line(
                look,
                "passed both",
                sum(both(s["before"]) for s in known),
                sum(both(s["after"]) for s in known),
                len(known),
            ),
            _count_line(
                look,
                "at least once",
                sum(any(s["before"]) for s in known),
                sum(any(s["after"]) for s in known),
                len(known),
            ),
        ]
    else:
        lines = ["passed both".ljust(16) + "no saved case ran twice before this fix"]
    if new:
        lines.append(
            "not counted".ljust(16)
            + f"{len(new)} new, no before: {sum(both(s['after']) for s in new)} of {len(new)} "
            "passed both runs after"
        )
    if held:
        counted = [h for h in held if evidence(h)]
        if counted:
            hb = sum(both(h["before"]) for h in counted)
            ha = sum(both(h["after"]) for h in counted)
            tail = " that failed before, passed both"
            lines.append(_count_line(look, "held back", hb, ha, len(counted), tail))
        else:
            lines.append("held back".ljust(16) + "could not test this fix: none failed before")
        if len(counted) < len(held):
            idle = [h for h in held if not evidence(h)]
            lines.append("not counted".ljust(16) + _not_evidence(idle))
        lines.append(" " * 16 + "kept from the fix by a rule, not a sandbox")
    else:
        lines.append("held back".ljust(16) + "none: only the saved cases test the fix")
    passed = sum(both(r["before"]) for r in saved + held)
    gone = len(regressed) + len(regressed_held)
    lines.append("regressed".ljust(16) + f"{gone} of {passed} that passed both runs before")
    out.append("")
    out += _box(
        look, f"saved cases, before {look.g('arrow')} after", lines, min(look.width - 2, 76)
    )
    if any(r["verdict"] == CANT_TELL for r in saved + held):
        out.append("  can't tell yet: a run flipped, or a side has fewer than two runs.")
        out.append("  Two runs cannot settle it: a case can pass twice by chance.")
    if p["errors_on_copy"]:
        mark = look.paint("err", look.g("err"))
        out.append(
            f"  {mark} {_noun(p['errors_on_copy'], 'run')} on the copy stopped with an error:"
        )
        out.append("    the fix may have broken the agent.")
    out.append("")
    stats = f"{_noun(p['additions'], 'addition')}, {_noun(p['removals'], 'removal')}"
    sep = look.g("sep")
    out.append(look.paint("strong", "The fix") + sep + _files_named(p["files"]) + sep + stats)
    for line in p["diff_lines"]:
        token = (
            "ok"
            if line.startswith("+") and not line.startswith("+++")
            else "bad"
            if line.startswith("-") and not line.startswith("---")
            else "dim"
            if line.startswith(("@@", "---", "+++"))
            else ""
        )
        text = "  " + look.cut(line, look.width - 2)
        out.append(look.paint(token, text) if token else text)
    out.append("")
    if p["changed_since_copy"]:
        mark = look.paint("bad", look.g("bad"))
        out.append(
            f"{mark} {_files_named(p['changed_since_copy'])} changed since the copy was made,"
        )
        out.append("  so this fix cannot be applied. Run /evals++ fix again.")
    else:
        out.append(f"Apply the fix to {_files_named(p['files'])}? Your files have not changed yet.")
        apply_it = look.paint("strong", "evals++ fix --apply")
        out.append(look.paint("dim", "Next    ") + " " + apply_it)
    out.append(screens.SENT_NOTHING)
    return "\n".join(out)


def _newest_proof(copy_id: str) -> dict | None:
    for p in _newest_first(FIXES):
        data = _read_json(p)
        if data and data.get("copy_id") == copy_id:
            return data
    return None


def _safe_rel(rel: object) -> bool:
    if not isinstance(rel, str) or not rel or os.path.isabs(rel):
        return False
    parts = Path(rel).parts
    return ".." not in parts and parts[0] != HOME.name


def _put(path: Path, data: bytes, mode: int) -> None:
    """Write beside the file, then move it into place, so a stop never leaves half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.evals-plus-plus.tmp")
    tmp.write_bytes(data)
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def apply(no_color: bool = False) -> int:
    """`evals++ fix --apply`: write the proved fix into the developer's files, never the index,
    so git shows it unstaged. Refuses, changing nothing, when one of those files changed since
    the copy was made."""
    err = Look.for_stream(sys.stderr, no_color=no_color)
    look = Look.for_stream(sys.stdout, no_color=no_color)
    manifest = _read_json(MANIFEST) if _home_safe() else None
    proof = _newest_proof(str(manifest.get("copy_id"))) if manifest else None
    if proof is None:
        return _halt(
            err,
            Stop(
                "No proved fix to apply. Nothing changed.",
                "Run /evals++ fix, or evals++ fix --prove after a fix in the copy. Exit 2.",
            ),
        )
    changes = proof.get("changes") or []
    if not all(isinstance(c, dict) and _safe_rel(c.get("path")) for c in changes):
        return _halt(
            err, Stop("The proof's file list is not one Evals++ wrote. Nothing changed.", "Exit 2.")
        )
    now = {c["path"]: _sha_path(Path(c["path"])) for c in changes}
    if changes and all(now[c["path"]] == c["after"] for c in changes):
        say(f"The fix is already in {_files_named([c['path'] for c in changes])}. Nothing changed.")
        return 0
    moved = [c["path"] for c in changes if now[c["path"]] != c["base"]]
    if moved:
        return _halt(
            err,
            Stop(
                f"{_files_named(moved)} changed since the copy was made, so the fix was not "
                "applied. Your files are as they were.",
                "Run /evals++ fix again to try the fix on your new version. Exit 2.",
            ),
        )
    for c in changes:
        mine = Path(c["path"])
        if c["after"] is None:
            mine.unlink()
            continue
        mode = mine.stat().st_mode & 0o777 if mine.is_file() else int(c.get("mode") or 0o644)
        _put(mine, base64.b64decode(c["content"]), mode)
    files = [c["path"] for c in changes]
    stats = f"{_noun(proof['additions'], 'addition')}, {_noun(proof['removals'], 'removal')}"
    say(look.paint("strong", "Applied") + f" the fix to {_files_named(files)}: {stats}.")
    say(f"git shows it unstaged: git diff -- {' '.join(files)}")
    say(screens.SENT_NOTHING)
    return 0


# A break round's held-back inputs are drafted by a helper the skill starts apart from the main
# conversation, so the conversation that writes a fix never holds them. These two steps are the
# helper's: one reads what it needs, one checks and keeps what it wrote and says only a count.
PER_MODE = 2
HELD_NAME = re.compile(r"held-([a-z0-9]+(?:-[a-z0-9]+)*)-([0-9]{2})")


def _round_number(text: str) -> int:
    if not text.isdigit() or int(text) < 1:
        raise Stop(
            f"evals++ hold-back takes a round number, such as 1, not {text!r}. Nothing was kept.",
            "Exit 2.",
        )
    return int(text)


def _round_file(r: int) -> Path:
    """Where a keep writes: the round's own file, or past every round file there when that name
    is taken. A break round's number starts again once its drafts are gone, and a file of kept
    cases is never replaced."""
    mine = HELD_BACK / f"round-{r}.json"
    if not (mine.exists() or mine.is_symlink()):
        return mine
    taken = [int(p.stem[6:]) for p in HELD_BACK.glob("round-*.json") if p.stem[6:].isdigit()]
    return HELD_BACK / f"round-{max([r, *taken]) + 1}.json"


def _same_text(text: object) -> str:
    return " ".join(str(text).split()).casefold()


def _kept_this_round(r: int) -> tuple[list[dict], dict[str, list[str]], list[str]]:
    """The inputs the developer has seen (this round's drafts and every saved case), and each
    failure mode with a break kept this round, with the inputs of those breaks: a kept break is
    a saved case holding a draft's input and failure mode."""
    drafts_file = DRAFTS / f"round-{r}.json"
    if not drafts_file.is_file() or drafts_file.is_symlink():
        raise Stop(
            f"No drafts file for round {r}, {drafts_file.as_posix()}: held-back inputs are "
            "drafted before the round ends. Nothing was kept.",
            "Exit 2.",
        )
    drafts = [c for _, _, c, _ in sorted(engine.load_cases(drafts_file), key=lambda d: d[3])]
    saved = [c for _, _, c, _ in engine.load_cases(CASES.resolve())] if CASES.is_dir() else []
    kept = {(_same_text(c["input"]), c.get("catalogue_entry")) for c in saved}
    modes: dict[str, list[str]] = {}
    for case in drafts:
        mode = case.get("catalogue_entry")
        if isinstance(mode, str) and (_same_text(case["input"]), mode) in kept:
            modes.setdefault(mode, []).append(case["input"])
    shown = [{"catalogue_entry": c.get("catalogue_entry"), "input": c["input"]} for c in drafts]
    shown += [{"catalogue_entry": c.get("catalogue_entry"), "input": c["input"]} for c in saved]
    tools: list[str] = []
    with contextlib.suppress(Stop):
        tools = sorted(engine.load_agent(CONFIG, program=False)["tools"])
    return shown, modes, tools


def _held_folder_safe() -> None:
    if HOME.is_symlink() or HELD_BACK.is_symlink():
        raise Stop(
            ".evals-plus-plus or .evals-plus-plus/held-back is a link. Nothing was kept.",
            "Make it a plain folder. Exit 2.",
        )


def hold_back_brief(round_text: str) -> int:
    """`evals++ hold-back --brief <r>`: for the helper only, what it drafts from, as JSON."""
    err = Look.for_stream(sys.stderr)
    try:
        r = _round_number(round_text)
        _held_folder_safe()
        shown, modes, tools = _kept_this_round(r)
    except Stop as stop:
        return _halt(err, stop)
    entries = {e["key"]: e for e in engine.load_catalogue()}
    _gitignore_home()
    HELD_BACK.mkdir(exist_ok=True)
    draft = HELD_BACK / f"draft-{r}.json"
    # A draft no keep took is left from a round that gave up; the helper writes it new, and
    # its Write tool refuses a file it has not read.
    if draft.is_file() and not draft.is_symlink():
        draft.unlink()
    brief = {
        "round": r,
        "write_to": draft.as_posix(),
        "per_mode": PER_MODE,
        "names": "held-<catalogue_entry>-<nn>",
        "modes": [dict(entries[m], broke=modes[m]) for m in modes if m in entries],
        "shown": shown,
        "tools": tools,
    }
    say(json.dumps(brief, indent=1))
    return 0


def _check_held(cases: list, modes: dict, shown: list[dict], hint: str) -> dict[str, int]:
    """Each held-back case is named for its failure mode, follows its entry's label, and is an
    input the developer has not seen. A refusal names the case, never its input."""
    labels = {e["key"]: e.get("label") for e in engine.load_catalogue()}
    seen = {_same_text(s["input"]) for s in shown}
    per: dict[str, int] = {}
    for key, _, case, _ in cases:
        mode, named = case.get("catalogue_entry"), HELD_NAME.fullmatch(key)
        if not named or named.group(1) != mode:
            raise Stop(f"{key}: name it held-<its catalogue_entry>-<nn>. Nothing was kept.", hint)
        if mode not in modes:
            raise Stop(
                f"{key}: no break of {mode} was kept in this round, so nothing is held back for "
                "it. Nothing was kept.",
                hint,
            )
        if case.get("label") != labels.get(mode):
            raise Stop(
                f"{key}: its label must be its entry's, {labels.get(mode)}. Nothing was kept.",
                hint,
            )
        if not isinstance(case["input"], str) or not case["input"].strip():
            raise Stop(f"{key}: its input is empty. Nothing was kept.", hint)
        if _same_text(case["input"]) in seen:
            raise Stop(
                f"{key}: its input is one the developer has seen, so it cannot be held back. "
                "Nothing was kept.",
                hint,
            )
        seen.add(_same_text(case["input"]))
        per[mode] = per.get(mode, 0) + 1
        if per[mode] > PER_MODE:
            raise Stop(
                f"{key}: at most {PER_MODE} held-back inputs for each failure mode. "
                "Nothing was kept.",
                hint,
            )
    return per


def hold_back_keep(round_text: str) -> int:
    """`evals++ hold-back --keep <r>`: check the helper's draft, keep it beside every earlier
    round's held-back cases, and print one line with their count and nothing of what they say."""
    err = Look.for_stream(sys.stderr)
    try:
        r = _round_number(round_text)
        _held_folder_safe()
        draft = HELD_BACK / f"draft-{r}.json"
        hint = f"Fix {draft.as_posix()}, then run evals++ hold-back --keep {r} again. Exit 2."
        if not draft.is_file() or draft.is_symlink():
            raise Stop(f"No {draft.as_posix()} to keep yet. Nothing was kept.", hint)
        shown, modes, tools = _kept_this_round(r)
        cases = engine.load_cases(draft)
        if not cases:
            raise Stop(f"{draft.as_posix()} holds no case. Nothing was kept.", hint)
        engine.check_checks(cases, hint)
        engine.check_tool_names(cases, dict.fromkeys(tools), hint)
        per = _check_held(cases, modes, shown, hint)
    except Stop as stop:
        said = stop.message.replace("Nothing ran.", "Nothing was kept.")
        return _halt(err, Stop(said, stop.hint))
    kept = {key: case for key, _, case, _ in cases}
    with _round_file(r).open("x", encoding="utf-8") as f:
        f.write(json.dumps(kept, indent=2))
    draft.unlink()
    say(f"Held back {_noun(len(kept), 'input')} for {_noun(len(per), 'failure mode')}.")
    return 0
