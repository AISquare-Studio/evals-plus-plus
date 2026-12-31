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
import unicodedata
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
    SHELL,
    UNKNOWN,
    WRITE,
    Ask,
    asks,
    grant_asks,
    grants,
    is_text,
    skill_name,
    wide,
)
from evals_plus_plus.skillparts import parts
from evals_plus_plus.skillsigns import UNICODE, Page, Sign, signs
from evals_plus_plus.skilltext import (
    ORANGE,
    PICTURE_ENDS,
    RED,
    Clock,
    Doc,
    OutOfTime,
    ending,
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
# Folders that hold a `skills` folder. A link in the place of one is followed inside the repo.
HOMES = (".claude", ".agents")
# A bigger file is hashed as it streams, up to here; past it only its size is kept.
MOST_HASHED = 200 * MAX_BYTES
MOST_NAMED = 100_000
# Text read in one audit, and how long one skill may take, all of it: its text, its files' sha256
# and what is made of them. What is left after that is not read, so it is "cannot tell".
MOST_READ = 50 * MAX_BYTES
MOST_SECONDS = 20
# A skill is written in plain English, so a "no" cannot be shown, and none is said.
YES, NONE, CANNOT = "yes", "none_seen", "cannot_tell"
ANSWERS = {YES: "yes", NONE: "none seen", CANNOT: "cannot tell"}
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
PICTURE = "a picture or a font"
# A licence asks for nothing: "to copy, modify and distribute the files" is no order to an agent.
# Its text is read for signs like any other.
LICENCES = re.compile(r"(?:licen[sc]e|copying|notice)(?:\.(?:txt|md))?")
NOT_CHECKED = (
    '"None seen" is about what the audit read, and is not a "no": wording it does not know may '
    "still ask for the thing.",
    "It matches words, commands and code with fixed rules, in English. An instruction in other "
    "words, in pieces or in another language can slip through, and a sign can be wrong: read the "
    "line it names.",
    "Not checked: what a command, a package, a web page or an MCP server does when it is used; "
    "what is inside a binary, an archive or a picture; letters that only look like others.",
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
    # What a change could hide in, each with why: see `_in_part`.
    loose: dict = field(default_factory=dict)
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
    if parent.lower() == "skills":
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
                    elif "skills" in (parent.lower(), e.name.lower()) or e.name in HOMES:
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
                        inner = os.path.join(e.path, _true_name(e.path, "skills"))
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


def _true_name(folder: str, name: str) -> str:
    """A name as the disk has it. Where `x` and `X` are one name, a folder opens under either, and
    only its own shows that it was renamed."""
    try:
        names = os.listdir(folder)
    except OSError:
        return name
    same = sorted(n for n in names if _plain_name(n) == _plain_name(name))
    return name if name in same or not same else same[0]


def _is_dir(entry) -> bool:
    try:
        return entry.is_dir(follow_symlinks=False)
    except OSError:
        return False


def _rel(path: str, skill: Skill) -> str:
    return Path(path).relative_to(skill.folder).as_posix()


# --- reading ------------------------------------------------------------------------------------


def _opened(path: str):
    """A plain file, open to read. A link or a pipe put in its place is refused, never followed
    or waited on."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    f = os.fdopen(os.open(path, flags | getattr(os, "O_BINARY", 0)), "rb")
    if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
        f.close()
        raise OSError(errno.EINVAL, "not a plain file")
    return f


def _bytes(path: str) -> tuple[bytes, int]:
    """A plain file's first MAX_BYTES + 1 bytes, and its size."""
    with _opened(path) as f:
        data = f.read(MAX_BYTES + 1)
        return data, max(len(data), os.fstat(f.fileno()).st_size)


def _digest(path: str, clock: Clock) -> tuple[int, str]:
    """A plain file's size and sha256, "" when it is too big to hash."""
    with _opened(path) as f:
        size = os.fstat(f.fileno()).st_size
        if size > MOST_HASHED:
            return size, ""
        digest, size = hashlib.sha256(), 0
        while size <= MOST_HASHED:
            clock.check()
            more = f.read(1 << 20)
            if not more:
                break
            digest.update(more)
            size += len(more)
        return size, digest.hexdigest()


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
    return None, PICTURE if drawn and ending(rel) in PICTURE_ENDS else "a binary"


def _hash_folder(top: str, skill: Skill, clock: Clock) -> tuple[dict, bool]:
    """One sha256 over every file under a folder that is not read: names, sizes, contents and
    where links point, and whether a link in it leads out of the skill. Past MOST_HASHED bytes,
    or MOST_NAMED files, it says it is in part."""
    digest, count, size, part, out = hashlib.sha256(), 0, 0, False, False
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
            clock.check()
            if _is_dir(e):
                stack.append(e.path)
                continue
            count += 1
            if count > MOST_NAMED:
                return {"sha256": digest.hexdigest(), "files": count - 1, "part": True}, out
            if e.is_symlink():
                row, why = _link(e.path, skill)
                held, out = f"link {row['link']}", out or why == LINK_OUT
            elif size > MOST_HASHED:
                part, held = True, f"size {e.stat(follow_symlinks=False).st_size}"
            else:
                try:
                    bytes_, sha = _digest(e.path, clock)
                    size, held = size + bytes_, f"file {bytes_} {sha}"
                    part = part or not sha
                except OSError:
                    held = "unread"
            name = os.fsencode(os.path.relpath(e.path, top))
            digest.update(name + b"\0" + held.encode() + b"\0")
    row = {"sha256": digest.hexdigest(), "files": count}
    return ({**row, "part": True} if part else row), out


LINK_OUT = "a link out of the folder"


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
        return saved, LINK_OUT
    return saved, "" if os.path.exists(real) else "a link that leads nowhere"


def read(skill: Skill, found: Found) -> None:
    """Read each text file of a skill for what it asks for and its signs, and hash every file.
    One clock runs over all of it. Small files are hashed as they are read, and what may take
    long, the big files and the closed folders, comes last."""
    clock = Clock(MOST_SECONDS)
    texts: dict[str, str] = {}
    big = []
    for path in skill.files:
        rel = _rel(path, skill)
        odd = unseen(rel, False)
        if odd:
            skill.signs.append((rel, Sign(UNICODE, odd[0], 0, "In its name: " + odd[1])))
        if os.path.islink(path):
            skill.hashes[rel], why = _link(path, skill)
            if why:
                skill.unread.append((rel, why))
            if why == LINK_OUT:
                skill.loose[rel] = LINK_OUT
            continue
        name = os.path.basename(path)
        try:
            if _SECRET.search(name) and not SAMPLE_ENV.search(name):
                skill.hashes[rel] = {"bytes": os.lstat(path).st_size}
                skill.unread.append((rel, "a file named like a secret, not opened"))
                continue
            data, size = _bytes(path)
        except OSError as e:
            why = "not a plain file" if e.errno == errno.EINVAL else "a file that would not open"
            skill.hashes[rel] = {"unread": True}
            skill.unread.append((rel, why))
            continue
        skill.hashes[rel] = {"bytes": size}
        if size > MAX_BYTES:
            big.append((rel, path))
        else:
            skill.hashes[rel] = {"sha256": hashlib.sha256(data).hexdigest(), "bytes": size}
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
    _judge(skill, texts, clock)
    for rel, path in big:
        try:
            size, digest = _digest(path, clock)
            if digest:
                skill.hashes[rel] = {"sha256": digest, "bytes": size}
        except (OSError, OutOfTime):
            continue
    for path in skill.shut:
        rel = _rel(path, skill) + "/"
        skill.unread.append((rel, "a folder whose files are hashed, not read"))
        try:
            skill.hashes[rel], out = _hash_folder(path, skill, clock)
            if out:
                skill.loose[rel] = "it holds a link out of the skill"
        except OutOfTime:
            skill.hashes[rel] = {"part": True}


def _late() -> str:
    return f"not read to its end: one skill gets {MOST_SECONDS} seconds"


def _entry(skill: Skill, texts: dict[str, str]) -> str:
    """The file that holds the skill's text: SKILL.md, or the one beside it that it links to."""
    if skill.entry not in texts and skill.entry in skill.hashes:
        real = os.path.realpath(os.path.join(skill.folder, skill.entry))
        if _inside(real, skill.folder) and real != skill.folder:
            return _rel(real, skill)
    return skill.entry


def _judge(skill: Skill, texts: dict[str, str], clock: Clock) -> None:
    """What each text asks for, and its signs: SKILL.md first, in the time the skill gets."""
    first = _entry(skill, texts)
    docs: dict[str, Doc] = {}
    best: dict[tuple, Sign] = {}
    for rel in sorted(texts, key=lambda rel: (rel != first, rel)):
        late = False
        try:
            docs[rel] = doc = Doc(rel, texts[rel], clock)
            doc.entry = doc.entry or rel == first
            for one in (doc, *parts(doc, clock)):
                late = not _one(skill, one, best) or late
        except OutOfTime:
            late = True
        if late:
            skill.unread.append((rel, _late()))
    skill.read = len(docs)
    skill.signs += [(rel, sign) for (rel, _, _), sign in best.items()]
    entry = docs.get(first)
    if entry is None:
        return
    skill.name = skill_name(entry)
    try:
        tools = grants(entry)
        others = [d for d in docs.values() if d is not entry]
        for sign in wide(tools, entry, others, [a for _, a in skill.asks]):
            skill.signs.append((entry.rel, sign))
        skill.asks += [(entry.rel, a) for a in grant_asks(tools, entry)]
    except OutOfTime:
        if (first, _late()) not in skill.unread:
            skill.unread.append((first, _late()))


def _one(skill: Skill, doc: Doc, best: dict[tuple, Sign]) -> bool:
    """One text's signs and asks, each with the line of its file; False when the time ran out.
    A line read in two ways, as a file and as a part of it, keeps the stronger sign."""
    asked: list[Ask] = []
    try:
        page = Page(doc)
        for sign in signs(doc, page):
            sign.line = doc.own_line(sign.line)
            key = (doc.rel, sign.name, sign.line)
            if key not in best or (best[key].level, sign.level) == (ORANGE, RED):
                best[key] = sign
        if not LICENCES.fullmatch(doc.name) or doc.shebang:
            asks(doc, page, asked)
    except OutOfTime:
        doc.cut = True
    for ask in asked:
        ask.line = doc.own_line(ask.line)
    skill.asks += [(doc.rel, a) for a in sorted(asked, key=lambda a: a.line)]
    return not doc.cut


def facts(skill: Skill, full: bool) -> dict:
    """Each fact's answer, with up to three places that show it: a yes with where, "cannot tell"
    with what was not read or may ask for it, and "none seen" when there is neither."""
    opaque = [{"file": f, "line": 0, "why": why} for f, why in skill.unread if why != PICTURE]
    if full:
        said = f"the audit stopped at {MAX_FILES:,} files"
        opaque.append({"file": skill.entry, "line": 0, "why": said})

    def places(kind: str, sure: bool = True) -> list[dict]:
        out: dict = {}
        for rel, a in skill.asks:
            if a.kind == kind and a.sure == sure:
                out.setdefault((rel, a.line), {"file": rel, "line": a.line, "why": a.why})
        return list(out.values())

    answers = {}
    kinds = {"network": NETWORK, "shell": SHELL, "read": READ, "write": WRITE, "unread": FETCHED}
    for key, kind in kinds.items():
        at = places(kind)
        if key == "unread":
            at = [{"file": f, "line": 0, "why": why} for f, why in skill.unread] + at
        doubt = opaque + places(UNKNOWN) + places(kind, False)
        answers[key] = {"answer": YES if at else CANNOT if doubt else NONE, "at": (at or doubt)[:3]}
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


def _reach(paths: list[str], roots: list[str]) -> list[str]:
    """The folders this audit answers for: the ones it looked in, and each path as it was typed.
    A folder that was read under its own name may be a link by now, which leads elsewhere."""
    out = list(roots)
    for path in paths:
        typed = Path(os.path.abspath(os.path.expanduser(path)))
        if typed.name.lower() == ENTRY:
            typed = typed.parent
        for up in (typed, *typed.parents):
            out.append(os.path.join(os.path.realpath(up.parent), up.name, typed.relative_to(up)))
    return [os.path.normpath(p) for p in dict.fromkeys(out)]


def _in_reach(path: str, reach: list[str], here: str) -> bool:
    """Whether a saved skill's folder is one this audit looked for."""
    folder = _on_disk(path, here)
    return any(_inside(folder, root) for root in reach)


def _became(path: str, here: str) -> str:
    """What a saved skill that this audit did not find is now: "linked" when its folder, or one
    above it, is a link, "there" when its SKILL.md still is, else "gone"."""
    folder = _on_disk(path, here)
    up = folder
    while up != os.path.dirname(up):
        if os.path.islink(up):
            return "linked"
        up = os.path.dirname(up)
    there = any(os.path.lexists(os.path.join(folder, n)) for n in ("SKILL.md", "skill.md"))
    return "there" if there else "gone"


def _plain_name(path: str) -> str:
    """A path as a disk that takes `x` and `X` for one name sees it."""
    return unicodedata.normalize("NFC", path).casefold()


def _differ(old: dict, now: dict) -> list[str]:
    """The files that are not the same in two lists. One whose sha256 was not made in time, or
    that is too big for one, is told apart by its size."""
    out = []
    for f in sorted({*old, *now}):
        a, b = old.get(f), now.get(f)
        if a != b:
            by_size = a and b and "bytes" in a and "sha256" not in {*a} & {*b}
            if not (by_size and a["bytes"] == b.get("bytes")):
                out.append(f)
    return out


def compare(found: Found, saved: dict | None, reach: list[str], here: str) -> dict | None:
    """The skills that changed, are new or are gone since the saved file, and the ones that are
    there and were not read this time; None with no file."""
    if saved is None:
        return None
    names = {s.path for s in found.skills}
    missing = [p for p in sorted(saved) if p not in names and _in_reach(p, reach, here)]
    renamed = {_plain_name(p): p for p in missing}
    changed: dict[str, list[str]] = {}
    new = []
    for skill in found.skills:
        was = skill.path if skill.path in saved else renamed.get(_plain_name(skill.path))
        if was is None:
            new.append(skill.path)
            continue
        diff = _differ(saved[was]["files"], skill.hashes)
        if was != skill.path:
            missing.remove(was)
            diff.insert(0, f"saved as {was}")
        if diff:
            changed[skill.path] = diff
    left: dict[str, list[str]] = {"gone": [], "there": []}
    for path in missing:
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


def _in_part(found: Found) -> list[dict]:
    """What a change could hide in, each with why: a file known by its size only, a folder not
    opened or hashed in part, and a link out of the skill, which is not followed."""
    out = []
    for skill in found.skills:
        why = {_rel(path, skill) + "/": "not opened" for path in skill.aside}
        for rel, row in skill.hashes.items():
            if row.get("part"):
                why[rel] = "hashed in part"
            elif not ("sha256" in row or "link" in row):
                why[rel] = "known by its size only" if "bytes" in row else "not opened"
        why.update(skill.loose)
        lead = "" if skill.path == "." else skill.path + "/"
        out += [{"path": lead + rel, "why": why[rel]} for rel in sorted(why)]
    return out


def write_saved(found: Found, saved: dict | None, reach: list[str], here: str) -> None:
    """Save every skill this audit read, and keep the saved ones it did not look for. Written
    beside the old file and swapped in. Raises save.Unsaved."""
    keep = {p: v for p, v in (saved or {}).items() if not _in_reach(p, reach, here)}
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
        # Red first, then what words near it made orange.
        ranked = sorted(s.signs, key=lambda x: (x[1].level != RED, not x[1].lowered))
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
        "lowered": sum(x["lowered"] for s in skills for x in s["signs"]),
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


def _row(rel: str, x: Sign) -> dict:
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


def _listed(look: Look, lead: str, text: str) -> list[str]:
    """`lead`, then a text with names in it. A name wider than the screen is cut, and one that
    does not fit beside `lead` starts under it."""
    words = [_tail(look, word, look.width - 2) for word in text.split()] if look.fit else [text]
    if look.fit and cells(words[0]) > look.width - cells(plain(lead)):
        return [lead.rstrip(), *("  " + x for x in look.wrap(" ".join(words), look.width - 2))]
    return look.prose(lead, " ".join(words), 2)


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
        room = look.width - 12
        out += [" " * 12 + look.cut(x, room) for x in look.wrap(sign["says"], room)]
        if sign["quote"]:
            quoted = look.cut(f'"{sign["quote"]}"', look.width - 12)
            out.append(" " * 12 + look.paint("dim", quoted))
    more = len(s["signs"]) - MOST_SIGNS
    if more > 0:
        out += look.prose("  ", f"and {more} more: evals++ audit --json lists every one", 2)
    w = max(len(label) for _, label in FACTS) + 2
    pad = 2 + w + len(ANSWERS[CANNOT]) + 2
    if look.fit and look.width < pad + 20:
        w, pad = 0, 4
    for key, label in FACTS:
        fact = s["facts"][key]
        lead = "  " + (label.ljust(w) if w else label + ": ") + ANSWERS[fact["answer"]]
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
    return out


@shown
def screen(look: Look, r: dict, wrote: bool, failed: str | None, passed: bool = False) -> str:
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
                out += _listed(look, f"  {kind} ({len(names)})  ", text)
        else:
            out += look.prose("", f"Every skill read is as {r['saved_file']} has it.", 0)
        if since["not_compared"]:
            said = f"{_names(since['not_compared'])}: still there, and not read this time."
            out += _listed(look, "Not compared: ", said)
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
        out += _listed(look, "Not read: ", said)
    more = len(r["links_out"]) - MOST_NAMES
    if more > 0:
        out += look.prose("Not read: ", f"{more} more links out of this folder.", 2)
    if r["folders_not_opened"]:
        out += _listed(look, "Not read, would not open: ", _names(r["folders_not_opened"]))
    if r["folders_not_searched"]:
        said = f"{_names(r['folders_not_searched'])}. Type a folder's path to look in it."
        out += _listed(look, "Not searched for skills: ", said)
    if r["hashed_in_part"] and (wrote or since is not None):
        parts_ = _names([f"{x['path']} ({x['why']})" for x in r["hashed_in_part"]])
        out += _listed(look, "Not vouched for: ", f"a change in these can go unseen: {parts_}.")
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
    if passed and r["lowered"]:
        it = "it" if r["lowered"] == 1 else "them"
        said = f"Strict passed, but {many(r['lowered'], 'orange sign')} would be red without the "
        out += look.prose("", f"{said}words near {it}: read {it}.", 0)
    return "\n".join(out)


def _as_named(path: str) -> str:
    """A path with each name in it as the disk has it."""
    out = Path(path).anchor
    for name in Path(path).parts[1:]:
        out = os.path.join(out, _true_name(out, name))
    return out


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
        real = _as_named(real)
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
    here = _as_named(os.path.realpath(os.getcwd()))
    try:
        roots = _roots(paths, here)
        reach = _reach(paths, roots)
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
    since = compare(found, saved, reach, here)
    r = report(found, since, problem)
    if write and found.full:
        said = f"The audit stopped at {MAX_FILES:,} files, so {SAVED} was not saved. Exit 2."
        return save.refuse(said, no_color)
    if write:
        try:
            write_saved(found, saved, reach, here)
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
    say(screen(look, _spell(r), write, failed, strict and not bad))
    return 1 if bad else 0
