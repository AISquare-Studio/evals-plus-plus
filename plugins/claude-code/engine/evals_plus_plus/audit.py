"""`evals++ audit`: what each agent skill here asks for, and what in it looks wrong.

A static read of every SKILL.md and the files beside it. Nothing in a skill is run, imported or
changed, no link is followed out of its folder, no web address is opened and no model is asked. The
text of a skill is data: what is shown of it is cut, with every control and invisible character
spelled out. `--write` saves each file's sha256 in `evals/skills.json`, so a later audit can name
the skills that changed, are new or are gone.

The screen says what was not checked, and never that a skill can be trusted.
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import stat
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

from evals_plus_plus import __version__ as VERSION
from evals_plus_plus import save, screens
from evals_plus_plus.engine import say
from evals_plus_plus.look import Look, cells, plain, shown
from evals_plus_plus.skillasks import (
    FETCHED,
    NETWORK,
    READ,
    SERVER,
    SHELL,
    UNKNOWN,
    WRITE,
    Ask,
    asks,
    grant_asks,
    grants,
    hook_asks,
    is_text,
    skill_name,
    wide,
)
from evals_plus_plus.skillsigns import UNICODE, Noted, Page, Sign, signs
from evals_plus_plus.skilltext import (
    ORANGE,
    RED,
    Clock,
    Doc,
    OutOfTime,
    many,
    quote,
    spelled,
    unseen,
)
from evals_plus_plus.suites import _SECRET, MAX_BYTES, MAX_FILES, SKIP

SAVED = "evals/skills.json"
SCHEMA = 1
ENTRY = "skill.md"
# Inside a skill, a folder named like build output may hold what the skill runs, so it is read.
# The files of these others are hashed, and their text is not read.
CLOSED = SKIP - {"build", "dist", "env", "vendor"}
# Folders of git's and of Evals++'s own: not opened, and not a thing the skill holds. The screen
# names one that a skill has, since a change in it is not seen.
OWN = {".git", ".evals-plus-plus"}
# A bigger file is hashed as it streams, up to here; past it only its size is kept.
MOST_HASHED = 200 * MAX_BYTES
MOST_NAMED = 100_000
# Text read in one audit, and how long the text of one skill may take. What is left after that is
# not read, so it is "cannot tell" and never "no".
MOST_READ = 50 * MAX_BYTES
MOST_SECONDS = 20
YES, NO, CANNOT = "yes", "no", "cannot tell"
FACTS = (
    ("network", "asks for the network"),
    ("shell", "asks for the shell"),
    ("read", "asks to read files"),
    ("write", "asks to write files"),
    ("unread", "holds what it cannot read"),
)
SAMPLE_ENV = re.compile(r"\.(example|sample|template|dist)$", re.IGNORECASE)
ARCHIVES = (b"PK\x03\x04", b"PK\x05\x06", b"\x1f\x8b", b"BZh", b"\xfd7zXZ", b"7z\xbc\xaf", b"Rar!")
ARCHIVES += (b"\x28\xb5\x2f\xfd",)
PICTURES = (b"\x89PNG", b"\xff\xd8\xff", b"GIF8", b"\x00\x00\x01\x00", b"wOFF", b"wOF2", b"OTTO")
PICTURES += (b"\x00\x01\x00\x00\x00",)
PICTURE_NAMES = (".png", ".jpg", ".jpeg", ".gif", ".ico", ".webp", ".woff", ".woff2", ".otf")
PICTURE_NAMES += (".ttf",)
PICTURE = "a picture or a font"
NOT_CHECKED = (
    "It matches words, commands and file kinds with fixed rules, in English. An instruction in "
    "other words, in pieces or in another language slips through, and a sign can be wrong: read "
    "the line it names.",
    "Not checked: what a command, a package, a web page or an MCP server does when it is used; "
    "what is inside a binary, an archive or a picture; letters that only look like others; "
    "anything said in words the patterns do not know.",
    "No sign does not mean a skill can be trusted.",
)


@dataclass
class Skill:
    """One folder with a SKILL.md: `folder` on disk, `path` as it is shown and saved."""

    folder: str
    path: str
    entry: str
    files: list = field(default_factory=list)
    unread: list = field(default_factory=list)
    name: str = ""
    hashes: dict = field(default_factory=dict)
    # Folders whose files are hashed and not read, and ones that are not opened at all.
    shut: list = field(default_factory=list)
    aside: list = field(default_factory=list)
    asks: list = field(default_factory=list)
    signs: list = field(default_factory=list)
    noted: list = field(default_factory=list)
    read: int = 0


@dataclass
class Found:
    skills: list = field(default_factory=list)
    outside: list = field(default_factory=list)
    shut: list = field(default_factory=list)
    # Folders no skill was looked for in: see `_enters`.
    skipped: list = field(default_factory=list)
    count: int = 0
    text: int = 0
    full: bool = False


class Unreadable(Exception):
    """The saved file cannot be used: the message is one plain line."""


# --- finding ------------------------------------------------------------------------------------


def _inside(path: str, folder: str) -> bool:
    try:
        return os.path.commonpath([path, folder]) == folder
    except ValueError:
        return False


def _shown_path(path: str, here: str) -> str:
    """The path from this folder, or from the home folder, which leaves the account's name out."""
    if _inside(path, here):
        return Path(path).relative_to(here).as_posix()
    home = os.path.realpath(os.path.expanduser("~"))
    if home != os.sep and _inside(path, home):
        return "~/" + Path(path).relative_to(home).as_posix()
    return Path(path).as_posix()


def _enters(name: str, parent: str) -> bool:
    """Whether the search for skills goes into a folder: every one but SKIP's and, outside a
    `skills` folder, a hidden one, of which only `.github` and its own `skills` are read."""
    if parent == "skills":
        return name not in CLOSED
    return name not in SKIP and (not name.startswith(".") or name == ".github")


def find(roots: list[str], here: str) -> Found:
    """Every skill under `roots`, with the files beside it. No link is followed but one to a
    skill that is itself inside a root or this folder."""
    found, seen = Found(), set()
    saved = os.path.join(here, *SAVED.split("/"))
    later: list[str] = []
    for root in roots:
        stack: list[tuple[str, Skill | None]] = [(root, None)]
        while stack or later:
            folder, skill = stack.pop() if stack else (later.pop(0), None)
            if folder in seen:
                continue
            seen.add(folder)
            try:
                with os.scandir(folder) as it:
                    items = sorted(it, key=lambda e: e.name)
            except OSError:
                if skill:
                    skill.unread.append((_rel(folder, skill), "a folder that could not be opened"))
                else:
                    found.shut.append(_shown_path(folder, here))
                continue
            entry = [e.name for e in items if e.name.lower() == ENTRY and not _is_dir(e)]
            if entry:
                name = "SKILL.md" if "SKILL.md" in entry else entry[0]
                skill = Skill(folder, _shown_path(folder, here), name)
                found.skills.append(skill)
            parent = os.path.basename(folder)
            into = []
            for e in items:
                if e.is_symlink():
                    if skill:
                        skill.files.append(e.path)
                    elif parent == "skills" or e.name in ("skills", ".claude", ".agents"):
                        real = os.path.realpath(e.path)
                        if _inside(real, root) or _inside(real, here):
                            later.append(real)
                        else:
                            found.outside.append(_shown_path(e.path, here))
                elif _is_dir(e):
                    if skill and e.name in CLOSED:
                        (skill.aside if e.name in OWN else skill.shut).append(e.path)
                    elif skill or _enters(e.name, parent):
                        into.append((e.path, skill))
                    elif e.name.startswith(".") and e.name not in SKIP:
                        inner = os.path.join(e.path, "skills")
                        if os.path.islink(e.path) or os.path.islink(inner):
                            real = os.path.realpath(inner)
                            if _inside(real, root) or _inside(real, here):
                                later.append(real)
                            else:
                                found.outside.append(_shown_path(inner, here))
                        elif os.path.isdir(inner):
                            into.append((inner, None))
                        else:
                            found.skipped.append(_shown_path(e.path, here) + "/")
                    elif e.name not in OWN:
                        found.skipped.append(_shown_path(e.path, here) + "/")
                elif e.path != saved:
                    found.count += 1
                    if found.count > MAX_FILES:
                        found.full = True
                        break
                    if skill:
                        skill.files.append(e.path)
            stack += reversed(into)
            if found.full:
                stack, later = [], []
    found.skills.sort(key=lambda s: s.path)
    return found


def _is_dir(entry) -> bool:
    try:
        return entry.is_dir(follow_symlinks=False)
    except OSError:
        return False


def _rel(path: str, skill: Skill) -> str:
    return Path(path).relative_to(skill.folder).as_posix()


# --- reading ------------------------------------------------------------------------------------


def _bytes(path: str) -> tuple[bytes, int, str]:
    """A plain file's first MAX_BYTES + 1 bytes, its size and its sha256, "" when it is too big
    to hash. A link or a pipe put in its place is refused, never followed or waited on."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    fd = os.open(path, flags | getattr(os, "O_BINARY", 0))
    with os.fdopen(fd, "rb") as f:
        info = os.fstat(f.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise OSError(errno.EINVAL, "not a plain file")
        data = f.read(MAX_BYTES + 1)
        if info.st_size > MOST_HASHED:
            return data, info.st_size, ""
        digest, size = hashlib.sha256(data), len(data)
        while size <= MOST_HASHED:
            more = f.read(1 << 20)
            if not more:
                break
            digest.update(more)
            size += len(more)
        return data, size, digest.hexdigest()


def _text(data: bytes, rel: str) -> tuple[str | None, str]:
    """The file's text, or None with what it is instead. The whole of what was read decides, and
    the name with it: a few first bytes of a picture never turn a script into one."""
    wide = data[:2] in (b"\xff\xfe", b"\xfe\xff")
    text = data.decode("utf-8-sig", "replace")
    nuls, bad = text.count("\0"), text.count("\ufffd")
    if wide and (4 * nuls > len(data) or 10 * bad > len(text)):
        try:
            return data.decode("utf-16"), ""
        except UnicodeDecodeError:
            return None, "a binary"
    if not ((nuls and not is_text(rel)) or 10 * (nuls + bad) > len(text)):
        return text, ""
    if data.startswith(ARCHIVES) or data[257:262] == b"ustar":
        return None, "an archive"
    drawn = data.startswith(PICTURES) or (data[:4] == b"RIFF" and data[8:12] == b"WEBP")
    return None, PICTURE if drawn and rel.lower().endswith(PICTURE_NAMES) else "a binary"


def _hash_folder(top: str) -> dict:
    """One sha256 over every file under a folder that is not read: names, sizes, contents and
    where links point. Past MOST_HASHED bytes, or MOST_NAMED files, it says it is in part."""
    digest, count, size, part = hashlib.sha256(), 0, 0, False
    stack = [top]
    while stack:
        folder = stack.pop()
        try:
            with os.scandir(folder) as it:
                items = sorted(it, key=lambda e: e.name)
        except OSError:
            digest.update(b"shut\0" + os.fsencode(os.path.relpath(folder, top)) + b"\0")
            continue
        for e in items:
            if _is_dir(e):
                stack.append(e.path)
                continue
            count += 1
            if count > MOST_NAMED:
                return {"sha256": digest.hexdigest(), "files": count - 1, "part": True}
            if e.is_symlink():
                try:
                    held = "link " + hashlib.sha256(os.fsencode(os.readlink(e.path))).hexdigest()
                except OSError:
                    held = "link"
            elif size > MOST_HASHED:
                part, held = True, f"size {e.stat(follow_symlinks=False).st_size}"
            else:
                try:
                    _, bytes_, sha = _bytes(e.path)
                    size, held = size + bytes_, f"file {bytes_} {sha}"
                    part = part or not sha
                except OSError:
                    held = "unread"
            name = os.fsencode(os.path.relpath(e.path, top))
            digest.update(name + b"\0" + held.encode() + b"\0")
    row = {"sha256": digest.hexdigest(), "files": count}
    return {**row, "part": True} if part else row


def _link(path: str, skill: Skill) -> tuple[dict, str]:
    """A link in a skill is never followed. What is saved is where it points, as a hash, and
    what is said is why it could not be read; "" when it points at a file of this skill."""
    try:
        target = os.readlink(path)
    except OSError:
        return {"link": ""}, "a link that could not be read"
    saved = {"link": hashlib.sha256(os.fsencode(target)).hexdigest()}
    real = os.path.realpath(path)
    if not _inside(real, skill.folder):
        return saved, "a link out of the folder"
    return saved, "" if os.path.exists(real) else "a link that leads nowhere"


def read(skill: Skill, found: Found) -> None:
    """Hash every file of a skill, and read each text one for what it asks for and its signs."""
    docs: dict[str, Doc] = {}
    texts: dict[str, str] = {}
    for path in skill.shut:
        rel = _rel(path, skill) + "/"
        skill.hashes[rel] = _hash_folder(path)
        skill.unread.append((rel, "a folder whose files are hashed, not read"))
    for path in skill.files:
        rel = _rel(path, skill)
        odd = unseen(rel, False)
        if odd:
            skill.signs.append((rel, Sign(UNICODE, odd[0], 0, "In its name: " + odd[1])))
        if os.path.islink(path):
            skill.hashes[rel], why = _link(path, skill)
            if why:
                skill.unread.append((rel, why))
            continue
        name = os.path.basename(path)
        try:
            if _SECRET.search(name) and not SAMPLE_ENV.search(name):
                skill.hashes[rel] = {"bytes": os.lstat(path).st_size}
                skill.unread.append((rel, "a file named like a secret, not opened"))
                continue
            data, size, digest = _bytes(path)
        except OSError as e:
            why = "not a plain file" if e.errno == errno.EINVAL else "a file that would not open"
            skill.hashes[rel] = {"unread": True}
            skill.unread.append((rel, why))
            continue
        skill.hashes[rel] = {"sha256": digest, "bytes": size} if digest else {"bytes": size}
        text, why = _text(data, rel)
        if text is not None and size > MAX_BYTES:
            why = f"too big to read, {size:,} bytes"
        elif text is not None and found.text + size > MOST_READ:
            why = "past the limit on text read in one audit"
        if why:
            skill.unread.append((rel, why))
            continue
        found.text += size
        texts[rel] = text or ""
    clock = Clock(MOST_SECONDS)
    for rel, text in texts.items():
        try:
            docs[rel] = Doc(rel, text, clock)
        except OutOfTime:
            skill.unread.append((rel, _late()))
    _judge(skill, docs)


def _late() -> str:
    return f"not read to its end: the text of one skill gets {MOST_SECONDS} seconds"


def _judge(skill: Skill, docs: dict[str, Doc]) -> None:
    skill.read = len(docs)
    # A script of the skill's own is read by itself, so a command that starts it is known.
    own = {part for rel, doc in docs.items() if not doc.unnamed for part in rel.split("/")}
    entry = docs.get(skill.entry)
    if entry is None and skill.entry in skill.hashes:
        # SKILL.md is a link to a file beside it: that file is the skill's text.
        real = os.path.realpath(os.path.join(skill.folder, skill.entry))
        if _inside(real, skill.folder):
            entry = docs.get(_rel(real, skill))
    ordered = sorted(docs.values(), key=lambda d: (d is not entry, d.rel))
    for doc in ordered:
        try:
            asked: list[Ask] = []
            page = Page(doc)
            seen, noted = signs(doc, page)
            skill.signs += [(doc.rel, s) for s in seen]
            skill.noted += [(doc.rel, n) for n in noted]
            asks(doc, own, page, asked)
        except OutOfTime:
            doc.cut = True
        skill.asks += [(doc.rel, a) for a in asked]
        if doc.cut:
            skill.unread.append((doc.rel, _late()))
    if entry is None:
        return
    skill.name = skill_name(entry)
    try:
        tools, bad = grants(entry)
        others = [d for d in ordered if d is not entry]
        for sign in wide(tools, entry, others, [a for _, a in skill.asks]):
            skill.signs.append((entry.rel, sign))
        skill.asks += [(entry.rel, a) for a in [*hook_asks(entry), *grant_asks(tools, entry)]]
        if bad:
            said = "allowed-tools is written in a way this does not read"
            skill.asks.append((entry.rel, Ask(UNKNOWN, bad, said)))
    except OutOfTime:
        if not entry.cut:
            skill.unread.append((entry.rel, _late()))


def facts(skill: Skill, full: bool) -> dict:
    """Each fact's answer, with up to three places that show it. No evidence is a "no" only when
    everything in the skill was read; otherwise it is "cannot tell", with what was not."""
    opaque = [{"file": f, "line": 0, "why": why} for f, why in skill.unread if why != PICTURE]
    if full:
        said = f"the audit stopped at {MAX_FILES:,} files"
        opaque.append({"file": skill.entry, "line": 0, "why": said})

    def places(*kinds: str) -> list[dict]:
        out: dict = {}
        for rel, a in skill.asks:
            if a.kind in kinds:
                out.setdefault((rel, a.line), {"file": rel, "line": a.line, "why": a.why})
        return list(out.values())

    answers = {}
    for key, kind in (("network", NETWORK), ("shell", SHELL), ("read", READ), ("write", WRITE)):
        at = places(kind)
        doubt = opaque + (places(UNKNOWN) if kind == SHELL else places(UNKNOWN, SERVER))
        answers[key] = {"answer": YES if at else CANNOT if doubt else NO, "at": (at or doubt)[:3]}
    at = [{"file": f, "line": 0, "why": why} for f, why in skill.unread] + places(FETCHED)
    answer = YES if at else CANNOT if full else NO
    answers["unread"] = {"answer": answer, "at": (at or (opaque if full else []))[:3]}
    return answers


# --- the saved file -----------------------------------------------------------------------------


def _plain_file(path: str) -> bytes:
    """A plain file's bytes. A pipe or a device in its place is refused, never waited on."""
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0))
    with os.fdopen(fd, "rb") as f:
        info = os.fstat(f.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > MOST_HASHED:
            raise OSError(errno.EINVAL, "not a plain file")
        return f.read()


def load_saved(here: str) -> dict | None:
    """The skills `evals/skills.json` holds, or None when there is no such file. Raises
    Unreadable on one Evals++ did not write, or that this version cannot read."""
    path = Path(here, *SAVED.split("/"))
    if path.parent.is_symlink():
        raise Unreadable("evals/ here is a link, which is not followed.")
    if path.is_symlink():
        raise Unreadable(f"{SAVED} is a link, which is not followed.")
    if not os.path.lexists(path):
        return None
    try:
        data = json.loads(_plain_file(str(path)).decode("utf-8"))
    except (OSError, ValueError, RecursionError):
        raise Unreadable(f"{SAVED} cannot be read as JSON that Evals++ wrote.") from None
    if not isinstance(data, dict) or data.get("tool") != "evals-plus-plus":
        raise Unreadable(f"{SAVED} was not written by Evals++.")
    skills = data.get("skills")
    if data.get("kind") != "skills" or not isinstance(skills, dict):
        raise Unreadable(f"{SAVED} does not hold what evals++ audit --write saves.")
    if data.get("schema") != SCHEMA:
        raise Unreadable(f"{SAVED} was written by another version of Evals++.")
    for one in skills.values():
        kept = one.get("files") if isinstance(one, dict) else None
        if not isinstance(kept, dict) or not all(isinstance(v, dict) for v in kept.values()):
            raise Unreadable(f"{SAVED} does not hold what evals++ audit --write saves.")
    return skills


def _on_disk(path: str, here: str) -> str:
    if path.startswith("~/"):
        return os.path.join(os.path.realpath(os.path.expanduser("~")), path[2:])
    return os.path.normpath(os.path.join(here, path))


def _in_reach(path: str, roots: list[str], here: str) -> bool:
    """Whether a saved skill's folder is one this audit looked for: under this folder, or under
    a path that was typed."""
    real = _on_disk(path, here)
    return any(_inside(real, root) for root in roots)


def _became(path: str, here: str) -> str:
    """What a saved skill that this audit did not find is now: "linked" when its folder, or one
    above it, is a link, "there" when its SKILL.md still is, else "gone"."""
    folder = _on_disk(path, here)
    up = folder
    while _inside(up, here) and up != here:
        if os.path.islink(up):
            return "linked"
        up = os.path.dirname(up)
    if os.path.islink(folder):
        return "linked"
    there = any(os.path.lexists(os.path.join(folder, n)) for n in ("SKILL.md", "skill.md"))
    return "there" if there else "gone"


def compare(found: Found, saved: dict | None, roots: list[str], here: str) -> dict | None:
    """The skills that changed, are new or are gone since the saved file, and the ones that are
    there and were not read this time; None with no file."""
    if saved is None:
        return None
    changed: dict[str, list[str]] = {}
    new = []
    for skill in found.skills:
        if skill.path not in saved:
            new.append(skill.path)
            continue
        old = saved[skill.path]["files"]
        diff = [f for f in sorted({*old, *skill.hashes}) if old.get(f) != skill.hashes.get(f)]
        if diff:
            changed[skill.path] = diff
    names = {s.path for s in found.skills}
    left: dict[str, list[str]] = {"gone": [], "there": []}
    for path in sorted(saved):
        if path in names or not _in_reach(path, roots, here):
            continue
        now = _became(path, here)
        if now == "linked":
            changed[path] = [NOW_A_LINK]
        else:
            left[now].append(path)
    changed = dict(sorted(changed.items()))
    return {
        "changed": changed,
        "new": new,
        "gone": left["gone"],
        "not_compared": left["there"],
    }


NOW_A_LINK = "its folder is now a link"


def _in_part(found: Found) -> list[str]:
    """What a change could hide in: a file known by its size only, and a folder not opened."""
    out = []
    for skill in found.skills:
        lead = "" if skill.path == "." else skill.path + "/"
        out += [lead + _rel(path, skill) + "/" for path in skill.aside]
        out += [
            lead + rel
            for rel, row in sorted(skill.hashes.items())
            if row.get("part") or not ("sha256" in row or "link" in row)
        ]
    return out


def write_saved(found: Found, saved: dict | None, roots: list[str], here: str) -> None:
    """Save every skill this audit read, and keep the saved ones it did not look for. Written
    beside the old file and swapped in. Raises save.Unsaved."""
    keep = {p: v for p, v in (saved or {}).items() if not _in_reach(p, roots, here)}
    for skill in found.skills:
        keep[skill.path] = {"files": dict(sorted(skill.hashes.items()))}
    data = {
        "tool": "evals-plus-plus",
        "kind": "skills",
        "schema": SCHEMA,
        "about": "The files of each agent skill as evals++ audit --write found them. A record, "
        "not an approval.",
        "skills": dict(sorted(keep.items())),
    }
    folder = Path(here, save.FOLDER)
    if folder.exists() and not folder.is_dir():
        raise save.Unsaved(f"evals here is a file, not a folder, so {SAVED} has nowhere to go.")
    try:
        folder.mkdir(exist_ok=True)
        text = json.dumps(data, indent=2) + "\n"
        save._put_all(folder, {SAVED.split("/")[1]: text.encode("ascii")})
    except OSError as e:
        raise save.Unsaved(f"{SAVED} could not be written: {e.strerror or e}.") from None


# --- the answer ---------------------------------------------------------------------------------


def report(found: Found, since: dict | None, problem: str) -> dict:
    """Everything the audit says, as the `--json` object; the screen is drawn from it."""
    skills = []
    for s in found.skills:
        ranked = sorted(s.signs, key=lambda x: x[1].level != RED)
        state = None
        if since is not None:
            state = "new" if s.path in since["new"] else "same"
            state = "changed" if s.path in since["changed"] else state
        skills.append(
            {
                "path": s.path,
                "name": quote(s.name),
                "since": state,
                "facts": facts(s, found.full),
                "signs": [_row(rel, x) for rel, x in ranked],
                "not_counted": [_row(rel, x) for rel, x in s.noted],
                "files": s.hashes,
                "not_read": [{"file": f, "why": why} for f, why in s.unread],
            }
        )
    levels = [x["level"] for s in skills for x in s["signs"]]
    return {
        "tool": "evals-plus-plus",
        "version": VERSION,
        "command": "audit",
        "skills": skills,
        "red": levels.count(RED),
        "orange": levels.count(ORANGE),
        "files_read": sum(s.read for s in found.skills),
        "files_not_read": sum(len(s.unread) for s in found.skills),
        "saved_file": SAVED,
        "since_saved": since,
        "saved_problem": problem,
        "links_out": found.outside,
        "folders_not_opened": found.shut,
        "folders_not_searched": found.skipped,
        "hashed_in_part": _in_part(found),
        "stopped_early": found.full,
        "not_checked": list(NOT_CHECKED),
        "sent": [],
    }


def _row(rel: str, x: Sign | Noted) -> dict:
    row = asdict(x)
    return {"sign": row.pop("name"), "file": rel, **row}


def _spell(value):
    """Every string of the report as it may be shown: see `spelled`."""
    if isinstance(value, str):
        return spelled(value)
    if isinstance(value, dict):
        return {_spell(k): _spell(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_spell(v) for v in value]
    return value


# At most this many signs of a skill on the screen, the red ones first; --json holds them all.
MOST_SIGNS = 8
MOST_NAMES = 5


def _tail(look: Look, text: str, room: int) -> str:
    """A path cut from its start, so the file's name and line stay."""
    if not look.fit or cells(text) <= room:
        return text
    mark = look.g("cut")
    while text and cells(text) > room - cells(mark):
        text = text[1:]
    return mark + text


def _spot(place: dict) -> str:
    return place["file"] + (f":{place['line']}" if place["line"] else "")


def _under(look: Look, lead: str, spot: str, text: str, pad: int, token: str = "") -> list[str]:
    """`lead`, a place, then a sentence: on one line when it fits, else the sentence under it."""
    room = look.width - pad
    spot = _tail(look, spot, room)
    if not look.fit or cells(spot) + 2 + cells(text) <= room:
        return [lead + spot + "  " + look.paint("dim", text)]
    wrapped = [look.cut(x, room) for x in look.wrap(text, room)]
    return [lead + spot, *(" " * pad + look.paint("dim", x) for x in wrapped)]


def _names(names: list[str]) -> str:
    more = len(names) - MOST_NAMES
    return ", ".join(names[:MOST_NAMES]) + (f" and {more} more" if more > 0 else "")


def _skill_lines(look: Look, s: dict) -> list[str]:
    title = s["path"] if s["path"] != "." else "this folder"
    folder = s["path"].rsplit("/", 1)[-1]
    if s["name"] and s["name"] != folder:
        title += f" (name: {s['name']})"
    out = [look.paint("strong", _tail(look, title, look.width))]
    if s["since"] in ("changed", "new"):
        out[0] += "" if look.fit else f"  {s['since']}"
        if look.fit:
            out.append("  " + look.paint("flip", s["since"] + " since the saved file"))
    for sign in s["signs"][:MOST_SIGNS]:
        token = "bad" if sign["level"] == RED else "flip"
        glyph = look.g("bad" if sign["level"] == RED else "err")
        lead = "  " + look.paint(token, f"{glyph} {sign['level'].ljust(6)}") + "  "
        out += [lead + _tail(look, _spot(sign), look.width - 12)]
        out += [" " * 12 + x for x in look.wrap(sign["says"], look.width - 12)]
        if sign["quote"]:
            quoted = look.cut(f'"{sign["quote"]}"', look.width - 12)
            out.append(" " * 12 + look.paint("dim", quoted))
    more = len(s["signs"]) - MOST_SIGNS
    if more > 0:
        out += look.prose("  ", f"and {more} more: evals++ audit --json lists every one", 2)
    w = max(len(label) for _, label in FACTS) + 2
    pad = 2 + w + len(CANNOT) + 2
    if look.fit and look.width < pad + 20:
        w, pad = 0, 4
    for key, label in FACTS:
        fact = s["facts"][key]
        lead = "  " + (label.ljust(w) if w else label + ": ") + fact["answer"]
        if not fact["at"]:
            out.append(lead)
            continue
        first, *rest = fact["at"]
        lead = lead.ljust(pad) if w else lead
        rows = [] if w else [lead]
        rows += _under(look, lead if w else " " * pad, _spot(first), first["why"], pad)
        for place in rest if key == "unread" else []:
            rows += _under(look, " " * pad, _spot(place), place["why"], pad)
        out += rows
    if len(s["not_read"]) > 3:
        rest = look.prose(" " * pad, f"{len(s['not_read'])} in all: --json lists them", pad)
        out += [look.paint("dim", x) for x in rest]
    for note in s["not_counted"][:MOST_NAMES]:
        said = f"{note['sign']}, not counted: {note['why']}"
        out += _under(look, f"  {look.g('none')} ", _spot(note), said, 4)
    more = len(s["not_counted"]) - MOST_NAMES
    if more > 0:
        out += look.prose(f"  {look.g('none')} ", f"{more} more not counted: --json lists them", 4)
    return out


@shown
def screen(look: Look, r: dict, wrote: bool, failed: str | None) -> str:
    """The whole audit: each skill, what changed, the count of signs and what was not checked."""
    skills = r["skills"]
    head = [look.paint("strong", "Evals++") + f" {r['version']}", "audit"]
    head += [many(len(skills), "skill"), f"{many(r['files_read'], 'file')} read"]
    if r["files_not_read"]:
        head.append(f"{r['files_not_read']:,} not read")
    out = [*screens._pack(look, head), ""]
    if not skills:
        said = "No SKILL.md was found, so nothing was audited."
        out += [*look.prose("", said, 0), ""]
    for s in skills:
        out += [*_skill_lines(look, s), ""]
    since = r["since_saved"]
    if since is not None:
        kinds = [(k, list(since[k])) for k in ("changed", "new", "gone")]
        if any(names for _, names in kinds):
            out.append(look.paint("strong", f"SINCE {r['saved_file']}"))
            for kind, names in kinds:
                if not names:
                    continue
                text = _names(names)
                if kind == "changed":
                    text = "; ".join(f"{n} ({_names(since[kind][n])})" for n in names[:MOST_NAMES])
                    more = len(names) - MOST_NAMES
                    text += f"; and {more} more" if more > 0 else ""
                lead = f"  {kind} ({len(names)})  "
                out += [look.cut(x, look.width) for x in look.prose(lead, text, 4)]
        else:
            out += look.prose("", f"Every skill read is as {r['saved_file']} has it.", 0)
        if since["not_compared"]:
            said = f"{_names(since['not_compared'])}: still there, and not read this time."
            out += [look.cut(x, look.width) for x in look.prose("Not compared: ", said, 2)]
        out.append("")
    if r["saved_problem"]:
        out += [*look.prose("", f"Nothing was compared: {r['saved_problem']}", 0), ""]
    if skills:
        marks = [look.paint("bad", f"{look.g('bad')} {r['red']} red")]
        marks.append(look.paint("flip", f"{look.g('err')} {r['orange']} orange"))
        marked = sum(bool(s["signs"]) for s in skills)
        where = f"in {marked} of {many(len(skills), 'skill')}"
        line = "  ".join(marks)
        fits = not look.fit or cells(plain(line)) + 3 + cells(where) <= look.width
        out += [f"{line}   {where}"] if fits else [line, f"  {where}"]
    for path in r["links_out"][:MOST_NAMES]:
        said = f"{path} is a link out of this folder and was not read: type its path to read it."
        out += look.prose("Not read: ", said, 2)
    more = len(r["links_out"]) - MOST_NAMES
    if more > 0:
        out += look.prose("Not read: ", f"{more} more links out of this folder.", 2)
    if r["folders_not_opened"]:
        out += look.prose("Not read, would not open: ", _names(r["folders_not_opened"]), 2)
    if r["folders_not_searched"]:
        said = f"{_names(r['folders_not_searched'])}. Type a folder's path to look in it."
        out += look.prose("Not searched for skills: ", said, 2)
    if r["hashed_in_part"] and (wrote or since is not None):
        said = "a change that keeps the size, or any change in a .git folder, is not seen in "
        out += look.prose("Not hashed: ", f"{said}{_names(r['hashed_in_part'])}.", 2)
    if r["stopped_early"]:
        said = f"It stopped at {MAX_FILES:,} files, so there may be skills it did not find."
        out += look.prose("", said, 0)
    for text in r["not_checked"]:
        out += [look.paint("dim", x) for x in look.prose("", text, 0)]
    if wrote:
        said = f"Saved {r['saved_file']}: each file's sha256 as it is now. It is not an approval."
        out += look.prose("", said, 0)
    if failed is not None:
        out += look.prose("Strict   ", failed, 9)
    if skills and since is None and not wrote and not r["saved_problem"]:
        said = "evals++ audit --write saves each file's sha256, to name what changes later"
        out += look.prose(look.paint("dim", "Next    ") + " ", said, 9)
    out.append(screens.SENT_NOTHING)
    return "\n".join(out)


def _roots(paths: list[str], here: str) -> list[str]:
    """The folders to look in: this one, or the ones typed. A SKILL.md stands for its folder.
    Raises save.Unsaved on a path that is not one."""
    if not paths:
        return [here]
    out = []
    for path in paths:
        real = os.path.realpath(os.path.expanduser(path))
        named = quote(path, 80)
        if os.path.isfile(real) and os.path.basename(path).lower() == ENTRY:
            real = os.path.realpath(os.path.dirname(os.path.expanduser(path)) or ".")
        elif os.path.isfile(real):
            raise save.Unsaved(f"{named} is a file. evals++ audit takes a folder or a SKILL.md.")
        if not os.path.isdir(real):
            raise save.Unsaved(f"There is no folder {named} here.")
        if real not in out:
            out.append(real)
    return out


def audit(
    paths: list[str],
    as_json: bool = False,
    write: bool = False,
    strict: bool = False,
    no_color: bool = False,
) -> int:
    """`evals++ audit [PATH ...] [--json] [--write] [--strict]`. Exit 0; 1 under --strict on a
    red sign or a skill changed since the saved file; 2 when a path or the saved file cannot be
    used."""
    here = os.path.realpath(os.getcwd())
    try:
        roots = _roots(paths, here)
    except save.Unsaved as e:
        return save.refuse(f"{e.message} Nothing was read. Exit 2.", no_color)
    saved, problem = None, ""
    try:
        saved = load_saved(here)
    except Unreadable as e:
        problem = str(e)
        if write or strict:
            why = "It was left alone and nothing was saved" if write else "Nothing was compared"
            return save.refuse(f"{problem} {why}: move or rename it. Exit 2.", no_color)
    found = find(roots, here)
    for skill in found.skills:
        read(skill, found)
    since = compare(found, saved, roots, here)
    r = report(found, since, problem)
    if write and found.full:
        said = f"The audit stopped at {MAX_FILES:,} files, so {SAVED} was not saved. Exit 2."
        return save.refuse(said, no_color)
    if write:
        try:
            write_saved(found, saved, roots, here)
        except save.Unsaved as e:
            return save.refuse(f"{e.message} Exit 2.", no_color)
    changed = len(since["changed"]) if since else 0
    bad = strict and bool(r["red"] or changed)
    if as_json:
        say(json.dumps({**r, "wrote": write, "strict_failed": bad if strict else None}, indent=2))
        return 1 if bad else 0
    failed = None
    if strict:
        why = [many(r["red"], "red sign")] if r["red"] else []
        why += [f"{many(changed, 'skill')} changed since the saved file"] if changed else []
        failed = f"fails: {' and '.join(why)}. Exit 1." if bad else "no red sign"
        if not bad:
            failed += ", and no skill it compared changed since the saved file." if since else "."
    look = Look.for_stream(sys.stdout, no_color=no_color)
    say(screen(look, _spell(r), write, failed))
    return 1 if bad else 0
