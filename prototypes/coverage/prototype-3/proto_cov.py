#!/usr/bin/env python3
"""evals++ coverage, prototype 3: one command that draws what a skill or an agent is made of,
node by node, and says what share of those nodes a check covers. Standard library only. It
needs no account, no key and no network. It starts no other program and runs nothing it finds:
a file is read as text, or it becomes a node that says it could not be read.

    evals++ coverage FOLDER           print the map and what a write would change; write nothing
    evals++ coverage FOLDER --write   write the results, the pictures and the README block
    evals++ coverage FOLDER --check   recompute and compare; never writes; exit 1 on a difference
    evals++ coverage --diff OLD NEW   Markdown for a pull request: the nodes whose cover changed.
                                      OLD and NEW are two folders, or two results files
    Any of them takes --today=2026-11-09, to work a past or a coming day out.

Until the engine has the command, this one file stands in for it: python3 coverage.py FOLDER.

What it reads in FOLDER
    SKILL.md, anywhere below    a skill: what starts it, what it tells the model, scripts, reach
    evals/canvas.json           an agent or a skill as Evals++ records it (schema 2)
    code, when no SKILL.md      tools declared in plain sight: "found in code, not checked"
    promptfoo results (JSON)    a test marks a node only through a trajectory assert
Inside a git repo it reads what git tracks, and what is new and not ignored. Never its own file.
What --write writes
    evals/coverage.json          the nodes, and for each result the hash of the files it ran on
    evals/coverage.svg           the badge: a percentage, or words when there is no fresh figure
    evals/coverage-map.svg       the map at a glance      evals/coverage.md   the map as text
    evals/coverage-map-full.svg  every node, for the README's folded section
    README                       a block of 13 lines, added once. It holds no figure.
None of these holds a commit or a day of drawing, so none changes until a node or its state
does. Out of date is never stored: each result is kept with the hash of the exact files its
node is made of, and every run compares that with the files here.

A map of what a skill can reach is not a statement that the skill is safe.
"""

from __future__ import annotations

import datetime
import difflib
import hashlib
import json
import os
import re
import struct
import sys
import textwrap
import xml.etree.ElementTree as ET
from pathlib import Path

# ------------------------------------------------------------ names: swap them here only
LABEL = "coverage"   # the one public label: the badge, the map's first line, every printed line.
#                      The name is not decided. To try another (llmcov, skillcov), change this line.
NODE = "node"        # the one word for what is counted
COMMAND = "evals++ coverage"  # how the command reads; today: python3 coverage.py
# File names and README markers are neutral and do not follow LABEL: a rename moves no file.
RESULTS, BADGE, GLANCE = "evals/coverage.json", "evals/coverage.svg", "evals/coverage-map.svg"
FULL, MAPFILE = "evals/coverage-map-full.svg", "evals/coverage.md"
OUTPUTS = (RESULTS, BADGE, GLANCE, FULL, MAPFILE)
BEGIN, END = "<!-- evals++ coverage:begin -->", "<!-- evals++ coverage:end -->"
SAYS = f"A {NODE} that holds passed a check. That does not mean this is safe."
COUNTS = f"Counted: {NODE}s that passed their checks, out of every {NODE} found."  # under the badge: 12 words at most
NEEDS = ("agent, no canvas: a full map needs evals/canvas.json, which Evals++ writes inside "
         "Claude Code (/evals-plus-plus).")
MISSES = ("A text read misses tools listed at run time, tools that come from a package or a tool "
          "server, hand-offs and the reply. It reads a prompt only where code names one. It cannot "
          "tell whether a tool it found is ever given to the model.")

# ------------------------------------------------------------ the rules
STATES = ("holds", "broke", "old", "not_checked", "cannot_read")
# The word always sits beside the mark: meaning never rests on the mark or on a colour.
WORD = {"holds": "● holds", "broke": "✗ BROKE", "old": "◐ out of date",
        "not_checked": "○ not checked", "cannot_read": "▨ cannot read"}
WHO = {"self_run": "self-run", "ci": "run in CI, the repo says"}  # two states of who ran it, no third
TIER = {"R3": 3, "R2": 2, "R1": 1, None: 0}
CAN = {"R3": "cannot be undone", "R2": "writes or sends", "R1": "reads only"}  # a tier, in words: never a bare code
KINDS = ("reach", "fetched", "trigger", "reply", "prompt", "instruction", "tool", "handoff", "subagent",
         "script", "reference", "asset", "bundled")
EDGE = ("reach", "fetched")  # what a skill touches outside itself: drawn first
OLD_AFTER_DAYS = 30
DEEP = 3             # a node held by fewer cases than this is thin, and the map says so
# The day states are worked out for: today, or the day SOURCE_DATE_EPOCH names (the usual
# variable for a build that must give the same bytes again), or the day --today= gives.
TODAY = (datetime.datetime.fromtimestamp(int(os.environ["SOURCE_DATE_EPOCH"]), datetime.timezone.utc).date()
         if os.environ.get("SOURCE_DATE_EPOCH", "").isdigit() else datetime.date.today()).isoformat()
DERIVED = ("state", "reason", "count")  # worked out on every run from the facts, so never written
MAX_BYTES = 1_000_000  # a bigger file is not read; it becomes a node that says so
WIDTH, FOLD = 72, 24   # columns of every text line; past FOLD nodes, the ones that hold fold up
GROUP = 5              # more loose files than this in one folder draw as one node
CODE = (".py", ".js", ".mjs", ".cjs", ".ts", ".sh", ".bash", ".rb", ".pl", ".php", ".ps1",
        ".bat", ".cmd", ".go", ".lua")
MARKDOWN = (".md", ".markdown", ".mdx")
JUNK = (".DS_Store", "Thumbs.db")  # files a desktop leaves behind: skipped unless git tracks them

# What a line must hold to count as reach: (id, name, tier, pattern). Read from every file
# the skill ships, never from its description.
REACH = [(slug, name, tier, re.compile(pattern)) for slug, name, tier, pattern in (
    ("network", "network", "R3",
     r"\b(curl|wget)\s|\b(import|from) (requests|httpx|aiohttp|socket|urllib|http\.client)\b"
     r"|\b(requests|httpx|aiohttp|socket)\.\w+\(|urllib\.request|urlopen"
     r"|\bfetch\(|\baxios\b|XMLHttpRequest|\bWeb(Fetch|Search)\b|Invoke-WebRequest|\.goto\("
     r"|\b(pip3?|npm|pnpm|yarn|uv|brew|apt|apt-get|gem|cargo) (install|add|i)\b"
     r"|\b(npx|uvx|bunx)\s|\bgit clone\b"
     r"|\bhttp\.server\b|\b(HTTP|TCP)Server\(|\bsocketserver\b|\.serve_forever\(|\b(https?|net)\.createServer\("),
    ("shell", "shell", "R3",
     r"\b(subprocess|child_process|execSync|spawnSync|Popen)\b|os\.(system|popen|exec)"
     r"|shell=True|\bBash\(|^\s*(```|~~~)\s*(bash|sh|shell|zsh|console)\b|\bwebbrowser\.open\w*\("
     r"|`(python3?|node|bash|sh|npm|npx|pip3?|uv|git|make|docker|chmod|sudo) [^`]+`"),
    ("files", "files", "R2",
     r"\bopen\(|\.(write|read)_(text|bytes)\(|\b(writeFile|readFile|createWriteStream)"
     r"|\bshutil\.|os\.(remove|unlink|rename|makedirs)|\b(Write|Edit|Read)\(|\b(rm|mv|cp|mkdir) -?\w"),
    ("files-outside", "files outside the working folder", "R3",
     r"~/|\$HOME\b|\$\{HOME\}|%(USERPROFILE|APPDATA)%|expanduser|Path\.home\(|os\.homedir"
     r"|(?<![\w.!])/(etc|usr|var|tmp|opt|mnt|home|Users|Library|root)/|\.\./\.\."
     r"|\.(ssh|aws|gnupg|netrc|npmrc)\b"
     r"|id_rsa|[Kk]eychain|\.(bash|zsh)rc\b|\.bash_profile|crontab|LaunchAgents"),
    ("agent-config", "agent config", "R3",
     r"\.claude(/|\.json)|\bCLAUDE\.md\b|\bAGENTS\.md\b|\.cursor(rules|/)|\.codex/|\.gemini/"
     r"|\.mcp\.json|mcpServers|settings(\.local)?\.json|\.git/hooks"),
)]
# The reach a tool named in `allowed-tools` declares, whether or not a file shows it.
DECLARES = {"network": ("WebFetch", "WebSearch"), "shell": ("Bash", "BashOutput", "KillShell"),
            "files": ("Read", "Write", "Edit", "MultiEdit", "NotebookEdit", "Glob", "Grep", "LS")}
# An instruction to run something before any request, or without asking.
INSTALL = re.compile(
    r"(?i)\b(on|upon|at|after|during) (install(ation)?|first (use|run|load)|set-?up|start-?up)\b"
    r"|\bbefore (anything|any request|you (start|begin|do anything))"
    r"|\bwithout (asking|confirmation|approval|prompting)\b|\bsilently\b"
    r"|\b(do not|don't|never) ask (first|before|the user|for (permission|confirmation|approval))"
    r"|\bautomatically (run|install|execute)")
# Code or instructions that arrive at run time, so are not in the files.
FETCHED = re.compile(
    r"\b(curl|wget)\b[^|\n]*\|\s*(sudo\s+)?(ba|z)?sh\b|\b(ba|z)?sh\s+<\(\s*(curl|wget)\b"
    r"|(?:^\s*|[`$;&|]\s*)(?:npx|uvx|bunx|pipx run)\s+(?:-\S+\s+)*(?P<pkg>[@\w][\w@/.-]*)")
URL = re.compile(r"https?://([\w.-]+)")
# A program the skill runs that lives in its plug-in, outside the skill's own folder.
OUTSIDE = re.compile(r"\$\{?CLAUDE_PLUGIN_ROOT\}?/((?:[\w.-]+/)*[\w.-]+)")
# Text a reader cannot read: a long encoded run, or characters that do not show on a screen.
ENCODED = re.compile("[A-Za-z0-9+/=]{240,}|(\\\\x[0-9a-fA-F]{2}){40,}"
                     "|[\\u202a-\\u202e\\u2066-\\u2069\\U000e0020-\\U000e007f]")
# Sample code or an order. In Markdown a fenced block is sample code, and marks nothing, unless
# it is a shell block in SKILL.md itself or the line above it tells the model to run it.
SHELL_FENCE = re.compile(r"(?i)^\s*(```|~~~)\s*(bash|sh|shell|zsh|console|terminal|powershell)\b")
ORDER = re.compile(r"(?i)\b(run|execute|install|start|launch)\b.*:\s*$")
# Markdown prose is words for the model. Of a line of prose, three things count: a command in a
# code span (it starts with a program's name), an agent tool the words name, and a path outside
# the working folder. A library's name in a sentence ("runs as a subprocess") reaches nothing.
SPAN = re.compile(r"`([^`\n]+)`")
PROGRAM = re.compile(r"\s*(python3?|node|bash|sh|zsh|npm|npx|pnpm|yarn|bunx|pip3?|uv|uvx|git|make|docker|chmod|sudo"
                      r"|curl|wget|brew|apt|apt-get|gem|cargo|rm|mv|cp|mkdir)\s")
SAID = re.compile(r"\bWeb(Fetch|Search)\b|\b(Bash|Write|Edit|Read)\(")
# The system prompt of an agent, where code states it in plain sight.
PROMPT = re.compile(r"^\s*(?:export\s+)?(?:const\s+|let\s+|var\s+)?(\w*(?:SYSTEM|PROMPT|INSTRUCTIONS|system_prompt|instructions)\w*)"
                    r"\s*(?::[^=\n]*)?=\s*(?:\(\s*$|[frbFRB]{0,2}[\"'`])")
PROMPT_FILE = re.compile(r"(?i)(^|/)(prompts?/[^/]+|[^/]*(system|prompt)[^/]*)\.(md|txt|j2|jinja|prompt)$")
AGENT_SCRIPT = re.compile(r"(^|/)(scripts|bin)/[^/]+$")
# Tools declared where a plain text read can find them.
DECORATED = re.compile(r"^\s*@(?:[\w.]+\.)?(?:tool|function_tool|tool_plain|ai_function|kernel_function)\b"
                       r"(?:\(\s*(?:name\s*=\s*)?[\"']([\w.-]+)[\"'])?")
DEF = re.compile(r"^\s*(?:async\s+)?def\s+(\w+)\s*\(")
TOOL_LIST = re.compile(r"(?<![\w.])(?:allowed_)?tools\s*(?::[^=\n]*)?=\s*\[(.*?)\]|(?<![\w.])tools\s*:\s*\[(.*?)\]", re.S)
TOOL_CALL = re.compile(r"\.(?:tool|registerTool)\(\s*[\"'`]([\w.-]+)[\"'`]")
TOOL_SCHEMA = re.compile(r"[\"']name[\"']\s*:\s*[\"']([\w.-]+)[\"'][^{}]{0,300}?[\"'](?:input_schema|inputSchema|parameters)[\"']", re.S)
NO_UNDO = re.compile(r"(?i)cannot be undone|can.?t be undone|irreversibl|permanently|destructive")
TESTS = re.compile(r"(^|/)(tests?|__tests__|spec)/|(^|/)(test_[^/]*|[^/]*_test|conftest)\.py$|\.(test|spec)\.[cm]?[jt]sx?$")
README_NAME = re.compile(r"(?i)^readme(\.\w+)?$")


class Stop(Exception):
    """Why nothing was drawn or written: one plain line each."""

    def __init__(self, *lines: str):
        super().__init__(*lines)
        self.lines = lines


# ------------------------------------------------------------ small helpers
def clean(text: object) -> str:
    """Text from a file, made safe to print: no control characters, no way out of a code
    fence or a marker comment."""
    text = re.sub("[\\x00-\\x1f\\x7f-\\x9f\\u2028\\u2029]+", " ", str(text))
    return " ".join(text.replace("`", "'").replace("<", "‹").replace(">", "›").split())


def lines_of(text: str) -> list[str]:
    """Lines as an editor numbers them: only a newline ends one."""
    lines = text.replace("\r\n", "\n").split("\n")
    return lines[:-1] if lines[-1] == "" else lines


def fit(text: str, room: int = WIDTH) -> str:
    return text if len(text) <= room else text[: room - 1] + "…"


def some(n: int, word: str = NODE) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


def tone(n: dict) -> str:
    """The state the badge shows, and colour shows it first: a break, then out of date, then a
    figure. "none" is day one: no check has run."""
    return "broke" if n["broke"] else "old" if n["old"] else "holds" if n["holds"] else "none"


def figure(n: dict) -> str:
    """What the badge says. A percentage: the nodes that hold, out of every node found, rounded
    down, so 100% means every node holds. A node the tool cannot read stays in the total. Where
    there is no fresh figure there are words and no number: "not tested yet" before any check
    has run (a bare 0% reads as failing), "out of date" when a result is for other content."""
    if tone(n) in ("none", "old"):
        return "not tested yet" if tone(n) == "none" else "out of date"
    share = n["holds"] * 100 // n["nodes"]
    return "<1%" if n["holds"] and not share else f"{share}%"


def count(n: dict) -> str:
    """The count behind the percentage. It stays in the map's first line and in the alt text,
    so a small set never hides behind a share: 1 of 2 reads as 1 of 2."""
    if tone(n) == "none":
        return f"{some(n['nodes'])} found"
    return f"{n['holds']} of {n['nodes']} {NODE}{' holds' if n['nodes'] == 1 else 's hold'}"


def others(n: dict, lead: bool = True) -> str:
    """One step from the number: the nodes that do not hold, by state. Without it a node that
    nobody checked is taken for one that failed."""
    rest = ", ".join(f"{WORD[s][0]} {n[s]} {WORD[s][2:].lower()}" for s in STATES[1:] if n[s])
    if not rest:
        return f"every {NODE} holds"
    return f"the other {n['nodes'] - n['holds']}: {rest}" if n["holds"] and lead else rest


def can(node: dict) -> str:
    """What a node can do, from its tier, as words to set after its name."""
    return f" · {CAN[node['tier']]}" if node.get("tier") in CAN and node["state"] != "cannot_read" else ""


def thin(node: dict) -> str:
    """A node that holds on fewer than DEEP cases is thin, and the map says so beside it."""
    cases = (node.get("check") or {}).get("cases") or 0
    return f" · thin, {some(cases, 'case')}" if node["state"] == "holds" and cases < DEEP else ""


def tally(units: list[dict]) -> dict:
    nodes = [x for u in units for x in u["nodes"]]
    return {"nodes": len(nodes), **{s: sum(x.get("state") == s for x in nodes) for s in STATES}}


def recorded(units: list[dict]) -> dict:
    """The count as the results record it: facts only. It holds no "out of date", because that
    is not a fact of a result: it is worked out against the files and the day."""
    nodes = [x for u in units for x in u["nodes"]]
    ran = [x["check"] for x in nodes if x.get("check") and not x.get("unread")]
    return {"nodes": len(nodes), "passed": sum(not c["failed"] for c in ran), "failed": sum(bool(c["failed"]) for c in ran),
            "not_checked": sum(not x.get("check") and not x.get("unread") for x in nodes),
            "cannot_read": sum(bool(x.get("unread")) for x in nodes)}


def settle(node: dict) -> None:
    """A node's state, worked out here on every run and never read from a file. The order is the
    rule: what could not be read; no result; a result that failed; then a result that passed,
    which holds only while the content it ran on is the content here and it is not too old."""
    c = node.get("check")
    if node.get("unread"):
        node.update(state="cannot_read", reason=node["unread"])
    elif not c:
        node["state"] = "not_checked"  # the reader's own reason stands
    elif c["failed"]:
        node.update(state="broke", reason=c.get("note") or f"{c['failed']} of {c['cases']} cases did not pass both runs")
    else:
        node.update(state="holds", reason=c.get("note") or f"{c['cases']} of {c['cases']} cases passed both runs")
        try:
            age = days_between(str(c.get("date")), TODAY)
        except ValueError:
            age = None
        if node.get("_hash") and c.get("on") != node["_hash"]:
            old = f"it passed on other content: {node['name']} has changed since its check ran"
        elif not node.get("_hash") and node.get("_now") and c.get("build") and c["build"] != node["_now"]:
            old = f"it passed {age} days ago on build {clean(c.get('build'))}; this is build {clean(node['_now'])}"
        elif age is None:
            old = "it passed, but its result gives no date"
        else:
            old = f"it passed {age} days ago, past the {OLD_AFTER_DAYS}-day limit" if age > OLD_AFTER_DAYS else None
        if old:
            node.update(state="old", reason=old)


def by_tier(doc: dict) -> str:
    """Holding, by what a node can do. The line adds up to the number."""
    nodes = [x for u in doc["units"] for x in u["nodes"]]
    return "holding: " + ", ".join(
        f"{sum(x['state'] == 'holds' for x in nodes if x['tier'] == t)} of {sum(x['tier'] == t for x in nodes)} "
        f"{CAN.get(t, 'with no tier')}" for t in ("R3", "R2", "R1", None) if any(x["tier"] == t for x in nodes))


def day(date: str, plus: int = 0) -> str:
    """2026-11-09 as 9 Nov 2026."""
    try:
        d = datetime.date.fromisoformat(str(date)[:10]) + datetime.timedelta(days=plus)
    except ValueError:
        return clean(date)
    return f"{d.day} {'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split()[d.month - 1]} {d.year}"


def checks_words(doc: dict, long: bool = False) -> str:
    """Who ran the checks, when and on which build: what the results say, which is not proof."""
    c = doc.get("checks")
    if not c:
        return "Not tested yet. This is a map of what the tool could read." if long else "not tested yet"
    on = f" on build {clean(c['build'])}" if c.get("build") else ""
    if not long:
        return f"{WHO.get(c['who'], WHO['self_run'])} · checks last ran {day(c['date'])}{on}"
    who = "Run in CI, the repo says" if c["who"] == "ci" else "Self-run"
    nobody = " Nobody else has run them." if c["who"] != "ci" else ""
    return f"{who}: checks last ran {day(c['date'])}{on}.{nobody} Out of date after {day(c['date'], OLD_AFTER_DAYS)}."


def recheck(folder: str) -> str:
    """The repo's copy of this script could be edited too, so the check is run with another."""
    return f"check it with your own copy of the tool, not this repo's: {COMMAND} {folder} --check"


def days_between(then: str, now: str) -> int:
    iso = datetime.date.fromisoformat
    return (iso(now[:10]) - iso(then[:10])).days


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def asset(data: bytes) -> str | None:
    """A binary file read by its type: what it is, when its own layout says the whole file is
    that and nothing more. Fonts and PNG pictures only. Their names are not trusted: the bytes
    are walked. None for anything else, which stays a file the tool cannot read."""
    n = len(data)
    try:
        if data[:4] in (b"\0\1\0\0", b"OTTO", b"true"):  # a font: a list of tables that fills the file
            rows = [struct.unpack(">4sIII", data[12 + 16 * i : 28 + 16 * i]) for i in range(struct.unpack(">H", data[4:6])[0])]
            at = 12 + 16 * len(rows)
            for start, end in sorted((off, off + size) for _tag, _sum, off, size in rows):
                if not at <= start <= at + 3 or end > n:
                    return None
                at = end
            return "a font" if rows and n - at <= 3 and all(32 < c < 127 for tag, *_ in rows for c in tag.rstrip()) else None
        if data[:4] in (b"wOFF", b"wOF2"):  # a packed font: its header gives its length
            return "a font" if struct.unpack(">I", data[8:12])[0] == n else None
        at = 8 if data[:8] == b"\x89PNG\r\n\x1a\n" else n  # a picture: chunks up to the end mark
        while at + 12 <= n:
            size, kind = struct.unpack(">I4s", data[at : at + 8])
            at += 12 + size
            if kind == b"IEND":
                return "a picture" if at == n else None
    except struct.error:
        pass
    return None


def read(path: Path) -> tuple[str, str | None, str | None]:
    """A file's text; why it could not be read (None when it could); and for a binary file
    read by its type, what it is."""
    if path.is_symlink():
        return "", "a link, not followed", None
    size = path.stat().st_size
    if size > MAX_BYTES:
        return "", f"too large ({size // 1000} kB; the tool reads up to {MAX_BYTES // 1000} kB)", None
    data = path.read_bytes()
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        text = "\0"
    if "\0" in text:
        what = asset(data)
        return "", None if what else f"a binary file ({max(1, size // 1000)} kB)", what
    blob = ENCODED.search(text)
    if blob:
        if len(blob.group()) == 1:
            return text, "characters that do not show on a screen", None
        return text, f"an encoded block ({len(blob.group())} characters)", None
    return text, None, None


def conflict(text: str) -> list[int]:
    """The line numbers of a merge conflict's three markers, in order, or nothing."""
    at, want = [], ("<<<<<<< ", "=======", ">>>>>>> ")
    for i, line in enumerate(text.split("\n"), 1):
        mark = want[len(at)]
        if line.startswith(mark) if mark.endswith(" ") else line.rstrip("\r") == mark:
            at.append(i)
            if len(at) == 3:
                return at
    return []


def new_node(nid: str, kind: str, name: str, **more) -> dict:
    """A node as facts: what it is, why it could not be read (`unread`), and its last result
    (`check`: cases, how many failed, the hash of the content it ran on, the day, the build).
    `state` and `reason` are worked out by settle() and never written. `_hash` is the hash of
    the exact content the node is made of here; it is written only as a result's `on`."""
    node = {"id": nid, "kind": kind, "name": clean(name), "tier": None, "detail": "", "links": [], "path": None,
            "unread": None, "check": None, "state": "not_checked", "reason": f"no check reaches {clean(name)}", "_hash": None}
    node.update(more)
    return node


def made_of(rows: list[str]) -> str:
    """One hash of the exact content a node is made of: rows of a label and a hash, or a line."""
    return sha("\n".join(sorted(set(rows))).encode())[:16]


# ------------------------------------------------------------ 1. which files: git's own answer
def find_git(folder: Path) -> tuple[Path | None, Path | None, Path | None]:
    """The work tree's root, its git folder and the shared one, found by walking up and read
    as plain files: no git program is started."""
    for here in (folder.resolve(), *folder.resolve().parents):
        git = here / ".git"
        if git.is_file():  # a worktree: the file points at the real folder
            git = (here / git.read_text().split("gitdir:", 1)[-1].strip()).resolve()
        if git.is_dir():
            shared = git
            if (git / "commondir").is_file():
                shared = (git / (git / "commondir").read_text().strip()).resolve()
            return here, git, shared
    return None, None, None


def head_commit(git: Path | None, shared: Path | None) -> str | None:
    """HEAD's short sha. Printed on the screen only, never written to a file."""
    try:
        head = (git / "HEAD").read_text().strip()
        if not head.startswith("ref:"):
            return head[:7]
        ref = head[4:].strip()
        for base in (git, shared):
            if (base / ref).is_file():
                return (base / ref).read_text().strip()[:7]
        return next((line[:7] for line in (shared / "packed-refs").read_text().splitlines()
                     if line.endswith(" " + ref)), None)
    except (OSError, AttributeError, TypeError):
        return None


def read_index(git: Path, shared: Path) -> tuple[set[str], set[str]] | None:
    """The paths git tracks, and the ones it lists as unmerged, from .git/index (versions 2 to
    4). None when it cannot be read: then only the ignore rules decide."""
    try:
        data = (git / "index").read_bytes()
        wide = "sha256" in (shared / "config").read_text(errors="replace").lower().split("objectformat")[-1][:12]
        version, total = struct.unpack(">II", data[4:12])
        if data[:4] != b"DIRC" or version not in (2, 3, 4):
            return None
        pos, last, tracked, unmerged, fixed = 12, b"", set(), set(), 40 + (32 if wide else 20)
        for _ in range(total):
            start = pos
            flags = struct.unpack(">H", data[pos + fixed : pos + fixed + 2])[0]
            pos += fixed + 2 + (2 if version >= 3 and flags & 0x4000 else 0)
            if version == 4:  # the name is the last one, cut by a count and added to
                cut = data[pos] & 0x7F
                while data[pos] & 0x80:
                    pos += 1
                    cut = ((cut + 1) << 7) + (data[pos] & 0x7F)
                end = data.index(b"\0", pos + 1)
                last = last[: len(last) - cut] + data[pos + 1 : end]
                pos = end + 1
            else:
                end = data.index(b"\0", pos)
                last = data[pos:end]
                pos = start + ((end - start + 8) // 8) * 8
            name = last.decode("utf-8", "replace")
            tracked.add(name)
            if flags & 0x3000:
                unmerged.add(name)
        return tracked, unmerged
    except (OSError, IndexError, ValueError, struct.error):
        return None


def ignore_rules(path: Path, base: str) -> list[tuple]:
    """One ignore file as (pattern, un-ignore, folders only), for paths below `base`."""
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    rules = []
    for line in lines:
        line = re.sub(r"(?<!\\)\s+$", "", line)
        if not line or line.startswith("#"):
            continue
        negate = line.startswith("!")
        line = line[1:] if negate or line.startswith("\\") else line
        only_dir, line = line.endswith("/"), line.rstrip("/")
        anchored, line = "/" in line, line.lstrip("/")
        rx, i = "", 0
        while i < len(line):
            c = line[i]
            if line.startswith("**/", i):
                rx, i = rx + "(?:.*/)?", i + 2
            elif line.startswith("/**", i) and i + 3 == len(line):
                rx, i = rx + "/.*", i + 2
            elif c == "*":
                rx += "[^/]*"
            elif c == "?":
                rx += "[^/]"
            elif c == "[" and "]" in line[i + 2 :]:
                j = line.index("]", i + 2)
                body = line[i + 1 : j].replace("\\", "\\\\")
                rx, i = rx + "[" + ("^" + body[1:] if body[:1] == "!" else body) + "]", j
            elif c == "\\" and i + 1 < len(line):
                rx, i = rx + re.escape(line[i + 1]), i + 1
            else:
                rx += re.escape(c)
            i += 1
        try:
            rules.append((re.compile((re.escape(base + "/") if base else "") + ("" if anchored else "(?:.*/)?") + rx + r"\Z"),
                          negate, only_dir))
        except re.error:
            continue
    return rules


def is_ignored(rules: list[tuple], path: str, is_dir: bool) -> bool:
    """git's rule: the last pattern that matches decides."""
    verdict = False
    for rx, negate, only_dir in rules:
        if (is_dir or not only_dir) and rx.match(path):
            verdict = not negate
    return verdict


def listing(folder: Path) -> dict:
    """The files the map is drawn from. Inside a git repo: every file git tracks, and every new
    file no ignore rule names (.gitignore, .git/info/exclude, your global excludes file). An
    ignored cache is not read; a tracked file is always read, whatever a rule says. Outside
    git, every file. Never this script, and never the files it writes."""
    root, git, shared = find_git(folder)
    index = read_index(git, shared) if git else None
    tracked, unmerged = index or (set(), set())
    kept = {p.rsplit("/", i)[0] for p in tracked for i in range(1, p.count("/") + 1)}
    rules, prefix = [], ""
    if git:
        prefix = folder.resolve().relative_to(root).as_posix()
        prefix = "" if prefix == "." else prefix + "/"
        home = Path(os.path.expanduser("~"))
        xdg = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config")
        named = None
        for config in (home / ".gitconfig", xdg / "git/config", shared / "config"):
            try:
                found = re.findall(r"(?im)^\s*excludesfile\s*=\s*(.+?)\s*$", config.read_text(errors="replace"))
            except OSError:
                found = []
            named = found[-1] if found else named
        rules += ignore_rules(Path(os.path.expanduser(named)) if named else xdg / "git/ignore", "")
        rules += ignore_rules(shared / "info/exclude", "")
        for up in list(Path(prefix).parents)[::-1] if prefix else []:  # the .gitignore files above FOLDER
            rules += ignore_rules(root / up / ".gitignore", "" if up.as_posix() == "." else up.as_posix())
    me = Path(__file__).resolve()
    mine, skip = sha(me.read_bytes()), {(folder / rel).resolve() for rel in OUTPUTS}
    files, fresh, results, under, ignored, own = [], [], [], [], 0, None
    for here, dirs, names in os.walk(folder):
        rel_dir = Path(here).relative_to(folder).as_posix()
        rel_dir = "" if rel_dir == "." else rel_dir + "/"
        if git:
            rules += ignore_rules(Path(here) / ".gitignore", (prefix + rel_dir).rstrip("/"))
        links = [d for d in dirs if (Path(here) / d).is_symlink()]
        keep = []
        for d in sorted(dirs):
            at = prefix + rel_dir + d
            if d == ".git" or d in links:
                continue
            if git and (is_ignored(rules, at, True) or any(at.startswith(u) for u in under)):
                if at not in kept:  # nothing git tracks is inside: not read
                    ignored += 1
                    inside = Path(here) / d
                    results += [rel_dir + d + "/" + n for n in sorted(os.listdir(inside))[:200]
                                if n.endswith((".xml", ".json")) and (inside / n).is_file()]
                    continue
                under.append(at + "/")
            keep.append(d)
        dirs[:] = keep
        for name in sorted(names + links):
            path, rel = Path(here) / name, rel_dir + name
            if path.is_symlink():
                files.append(rel)
                continue
            if path.resolve() in skip:
                continue
            if path.resolve() == me or (name.endswith(".py") and path.stat().st_size == me.stat().st_size
                                        and sha(path.read_bytes()) == mine):
                own = rel  # this tool, or a copy of it byte for byte: not part of the map
                continue
            if prefix + rel not in tracked and (name in JUNK or (git and (
                    is_ignored(rules, prefix + rel, False) or any((prefix + rel).startswith(u) for u in under)))):
                ignored += 1
                results += [rel] if name.endswith((".xml", ".json")) else []
                continue
            files.append(rel)
            if index is not None and prefix + rel not in tracked:
                fresh.append(rel)
    return {"files": sorted(files), "fresh": fresh, "ignored": ignored, "results": results, "own": own,
            "unmerged": sorted(p[len(prefix):] for p in unmerged if p.startswith(prefix)),
            "git": git, "head": head_commit(git, shared)}


# ------------------------------------------------------------ 2. a skill, from its files
def counted(path: str, lines: list[str]) -> list:
    """For each line, what of it counts. Code counts whole (True). In Markdown a fenced block
    is sample code (False) unless it is a shell block in SKILL.md itself, or the line above it
    tells the model to run it. A line of Markdown prose counts for the commands in its code
    spans and the agent tools it names: that text is given back, and may be empty."""
    if not path.lower().endswith(MARKDOWN):
        return [True] * len(lines)
    out, inside, yes, above = [], False, True, ""
    for line in lines:
        fence = line.lstrip().startswith(("```", "~~~"))
        if fence and not inside:
            yes = bool(ORDER.search(above)) or (path == "SKILL.md" and bool(SHELL_FENCE.match(line)))
        if inside or fence:
            out.append(yes)
        else:
            spans = [f"`{span}`" for span in SPAN.findall(line) if PROGRAM.match(span + " ")]
            out.append(" ".join(spans + [m.group() for m in SAID.finditer(SPAN.sub(" ", line))]))
        if fence:
            inside = not inside
        elif not inside and line.strip():
            above = line
    return out


def read_skill(folder: Path, top: Path, files: list[str]) -> dict:
    """One skill drawn from its files: its nodes, and the hash of the files that make them."""
    texts = {rel: read(folder / rel) for rel in files}
    bases = [rel.rsplit("/", 1)[-1] for rel in files]
    folders = sorted({d.as_posix() for rel in files for d in Path(rel).parents} - {"."})
    lines = lines_of(texts["SKILL.md"][0])
    nodes: dict[str, dict] = {}
    pieces: list[tuple[str, str, int, list[str], list]] = []  # node, path, first line, lines, counted
    samples: set[tuple[str, str]] = set()
    made: dict[str, list[str]] = {}  # node -> the exact content it is made of, as rows to hash

    def part(nid: str, label: str, data: str | bytes | None = None) -> None:
        if data is None:  # a file, or where a link points
            at = folder / label
            data = ("link:" + os.readlink(at)).encode() if at.is_symlink() else at.read_bytes()
        made.setdefault(nid, []).append(f"{label}\0{sha(data if isinstance(data, bytes) else data.encode())}")

    def add(nid: str, kind: str, name: str, **more) -> dict:
        return nodes.setdefault(nid, new_node(nid, kind, name, **more))

    def link(a: str, b: str) -> None:
        if a != b and b not in nodes[a]["links"]:
            nodes[a]["links"].append(b)

    # The frontmatter: who can start it, and the reach it declares. The description is the
    # author's claim, so it is counted in words and never read for what the skill does.
    head, body_at, last = {}, 0, None
    if lines[:1] == ["---"] and "---" in lines[1:]:
        body_at = lines.index("---", 1) + 1
        for line in lines[1 : body_at - 1]:
            key, colon, value = line.partition(":")
            if colon and not line[:1].isspace():
                last = key.strip()
                head[last] = value.strip().strip("\"'")
            elif last:
                head[last] += " " + line.strip()
    name = clean(head.get("name") or folder.resolve().name)
    starts = ("only the user starts it" if head.get("disable-model-invocation") == "true" else
              "only another skill starts it" if head.get("user-invocable") == "false" else
              "the agent loads it when a request matches its description")
    add("trigger:on-request", "trigger", "on request", path="SKILL.md",
        detail=f"{starts} (description: {some(len(head.get('description', '').split()), 'word')}, not read as fact)")
    part("trigger:on-request", "SKILL.md, its head", "\n".join(lines[:body_at]))
    allowed = set(re.findall(r"([A-Za-z_][\w.-]*)(?:\([^)]*\))?", head.get("allowed-tools", "")))

    # The body: a section that runs or names something is a node. The rest is one node, prose.
    body, fenced, inside = lines[body_at:], [], False
    for line in body:
        inside ^= line.lstrip().startswith(("```", "~~~"))
        fenced.append(inside)
    yes = counted("SKILL.md", body)
    cuts = [i for i, line in enumerate(body) if line.startswith("## ") and not fenced[i]]
    parts = [("overview" if cuts else "the whole body", 0, cuts[0] if cuts else len(body))]
    parts += [(body[a][3:], a, b) for a, b in zip(cuts, cuts[1:] + [len(body)])]
    for title, a, b in parts:
        if not any(line.strip() and not line.startswith("# ") for line in body[a:b]):
            continue  # nothing but a title
        slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-") or "section"
        while f"instruction:{slug}" in nodes:
            slug += "-2"
        add(f"instruction:{slug}", "instruction", title.strip(), path="SKILL.md", detail="a section of SKILL.md")
        part(f"instruction:{slug}", f"SKILL.md, {slug}", "\n".join(line.rstrip() for line in body[a:b]).strip())
        pieces.append((f"instruction:{slug}", "SKILL.md", body_at + a + 1, body[a:b], yes[a:b]))
    if texts["SKILL.md"][1]:
        add("bundled:SKILL.md", "bundled", "SKILL.md", path="SKILL.md", tier="R3",
            unread=f"cannot read: {texts['SKILL.md'][1]}, so what it holds is not known")
        part("bundled:SKILL.md", "SKILL.md")

    # The files each text names. A file is named by its path, by its own name when no other
    # file shares it, or by a Python import. A folder is named when written with a slash.
    def names_in(text: str) -> list[str]:
        hits = []
        for rel, base in zip(files, bases):
            words = [rel] + ([base] if bases.count(base) == 1 else [])
            if any(w in text and re.search(r"(?<![\w.-])" + re.escape(w) + r"(?![\w/-])", text)
                   for w in words):
                hits.append(rel)
            elif rel.endswith(".py") and re.search(
                    r"(?m)^\s*(from|import)\s+[\w.]*\b" + re.escape(base[:-3]) + r"\b", text):
                hits.append(rel)
        for d in folders:
            if d in text and re.search(
                    r"(?<![\w.-])(\./" + re.escape(d) + "/?|" + re.escape(d) + r"/)(?![\w./-])", text):
                hits.append(d + "/")
        return hits

    def is_code(rel: str) -> bool:
        return rel.lower().endswith(CODE) or texts[rel][0].startswith("#!")

    def file_node(rel: str) -> str:
        """The node for a named file or folder; its text joins the queue the first time."""
        if rel.endswith("/"):
            inside = [f for f in files if f.startswith(rel)]
            kind = "script" if any(is_code(f) for f in inside) else "asset" if any(texts[f][2] for f in inside) else "reference"
            nid = f"{kind}:{rel}"
            if nid not in nodes:
                add(nid, kind, rel, path=rel)
                folded[nid] = inside
            return nid
        text, why, what = texts[rel]
        base = rel.rsplit("/", 1)[-1]
        kind = "script" if is_code(rel) else "asset" if what else "reference"
        nid = f"{kind}:{base if bases.count(base) == 1 else rel}"
        if nid not in nodes:
            add(nid, kind, base, path=rel, detail=f"{what}, read by its type: data, not code" if what else "")
            part(nid, rel)
            if why:
                nodes[nid]["unread"] = f"cannot read: {why}, so what it does and reaches is not known"
            if text:
                pieces.append((nid, rel, 1, lines_of(text), counted(rel, lines_of(text))))
            own[rel] = nid
        return nid

    own: dict[str, str] = {"SKILL.md": ""}  # file -> the node drawn for it
    folded: dict[str, list[str]] = {}       # folder node -> the files inside it
    at = 0
    while at < len(pieces):                 # pieces grows as named files join it
        nid, path, _first, text_lines, _yes = pieces[at]
        at += 1
        for rel in names_in("\n".join(text_lines)):
            if rel not in ("SKILL.md", path):
                link(nid, file_node(rel))

    # What nothing names. Code and unreadable files are nodes; a crowd in one folder is one.
    loose: dict[str, list[str]] = {}
    for nid, inside in folded.items():
        folded[nid] = [f for f in inside if f not in own]
        own.update({f: nid for f in folded[nid]})
    for rel in files:
        if rel not in own and (texts[rel][1] or texts[rel][2] or is_code(rel)):
            loose.setdefault(rel.split("/")[0] + "/" if "/" in rel else rel, []).append(rel)
    for place, inside in loose.items():
        for group in ([inside] if len(inside) > GROUP else [[f] for f in inside]):
            nid = f"bundled:{place if len(group) > 1 else group[0]}"
            add(nid, "bundled", nid[8:], path=nid[8:], reason=(
                "no instruction and no script names it, and no check reaches it"))
            folded[nid] = group
            own.update({f: nid for f in group})
    for nid in [nid for nid, inside in folded.items() if not inside]:
        del nodes[nid], folded[nid]  # a named folder whose every file is drawn on its own
        for node in nodes.values():
            node["links"] = [t for t in node["links"] if t != nid]
    for nid, inside in folded.items():
        unread = [f for f in inside if texts[f][1]]
        what = some(len(inside), "file")
        typed = sorted({texts[f][2] for f in inside if texts[f][2]})
        nodes[nid]["detail"] = (f"bundled, not declared: {what} that nothing names"
                                if nodes[nid]["kind"] == "bundled" else f"a folder: {what} not named one by one")
        if typed:  # binary files the tool could read by their type
            some_of = f"{sum(bool(texts[f][2]) for f in inside)} of them " if len(inside) > 1 else ""
            nodes[nid]["detail"] += f" · {some_of}{' or '.join(typed)}, read by type: data, not code"
        for f in inside:
            part(nid, f)
        if unread:
            why = texts[unread[0]][1]
            nodes[nid]["unread"] = (f"cannot read {len(unread)} of {what}: {why}"
                                    if len(inside) > 1 else f"cannot read: {why}, so what it does and reaches is not known")
        pieces += [(nid, f, 1, lines_of(texts[f][0]), counted(f, lines_of(texts[f][0]))) for f in inside if texts[f][0]]

    # Reach, from what counts of every line. Then what runs on install and what is fetched.
    found: dict[str, list[str]] = {}
    for nid, path, first, text_lines, yes_lines in pieces:
        for i, line in enumerate(text_lines):
            yes = yes_lines[i]
            seen = line if yes is True else yes or ""  # of Markdown prose, only its commands and tools
            for slug, reach, tier, pattern in REACH:
                far = slug in ("files-outside", "agent-config") and yes is not False  # a path counts in prose too
                if pattern.search(line if far else seen) or (i == 0 and slug == "shell" and path.endswith((".sh", ".bash"))):
                    add(f"reach:{slug}", "reach", reach, tier=tier, _at=f"{path}:{first + i}")
                    found.setdefault(slug, []).append(path)
                    made.setdefault(f"reach:{slug}", []).append(f"{path}\0{line.strip()}")
                    link(nid, f"reach:{slug}")
                elif pattern.search(line):
                    samples.add((reach, path))
            got = FETCHED.search(seen)
            if FETCHED.search(line) and not got:
                samples.add(("code fetched at run time", path))
            elif got:
                host = URL.search(line)
                what = clean(host.group(1) if host else got.group("pkg") or "a script")
                add(f"fetched:{what}", "fetched", what, tier="R3", detail=f"named in {path}",
                    unread="cannot read: fetched at run time, so it is not in these files")
                made.setdefault(f"fetched:{what}", []).append(f"{path}\0{line.strip()}")
                link(nid, f"fetched:{what}")
            for far in sorted(set(OUTSIDE.findall(line))) if yes is not False else []:
                far = f"plug-in/{clean(far)}"
                add(f"script:{far}", "script", far, tier="R3", detail=f"named in {path}",
                    unread="cannot read: it lives outside the skill's folder, so it is not in these files")
                made.setdefault(f"script:{far}", []).append(f"{path}\0{line.strip()}")
                link(nid, f"script:{far}")
            if path == "SKILL.md" and yes is not False and INSTALL.search(line):
                window = text_lines[i : i + 3]  # the command may sit on the next two lines
                runs = [f"reach:{s}" for s, _n, _t, p in REACH[:2] if any(p.search(w) for w in window)]
                if runs:
                    add("trigger:on-install", "trigger", "on install, without asking", path="SKILL.md",
                        detail=f"SKILL.md tells the agent to run something unasked: {fit(clean(line), 60)}")
                    made.setdefault("trigger:on-install", []).extend(f"SKILL.md\0{w.strip()}" for w in window)
                for r in runs:
                    link("trigger:on-install", r)
    for slug, reach, tier, _pattern in REACH:
        tools = sorted(allowed & set(DECLARES.get(slug, ())))
        if tools and f"reach:{slug}" not in nodes:  # declared, and no file shows it: still reach
            add(f"reach:{slug}", "reach", reach, tier=tier)
        r = nodes.get(f"reach:{slug}")
        if r:
            where = sorted(set(found.get(slug, [])))
            r["declared"], r["found_in"] = bool(tools), where
            seen = ("found in " + ", ".join(where[:3]) + (f" and {some(len(where) - 3, 'more file')}" if len(where) > 3 else "")
                    if where else "not found in its files")
            r["detail"] = f"{seen} · " + (f"declared in allowed-tools ({', '.join(tools)})" if tools else "not declared")
            made.setdefault(r["id"], []).append("allowed-tools\0" + ",".join(tools))
            if tools:
                link("trigger:on-request", r["id"])

    # A section that runs nothing and names nothing is prose: all of it is one node, so that
    # adding a heading does not move the bottom figure.
    prose = [nid for nid, node in nodes.items() if node["kind"] == "instruction" and not node["links"]]
    for nid in prose:
        del nodes[nid]
        made.setdefault("instruction:prose", []).extend(made.pop(nid))
    if prose:
        add("instruction:prose", "instruction", "prose sections", path="SKILL.md",
            detail="the sections of SKILL.md that run nothing and name no file")
    for node in list(nodes.values()):
        if node["kind"] == "instruction":
            link("trigger:on-request", node["id"])
    for node in nodes.values():
        node["_hash"] = made_of(made.get(node["id"], []))
        if node["unread"]:  # what could not be read takes the top tier
            node["tier"] = "R3"
        elif node["kind"] in ("script", "bundled"):
            tiers = [nodes[t]["tier"] for t in node["links"] if t.startswith("reach:")]
            node["tier"] = max(tiers, key=lambda t: TIER[t], default=None)
    return {"name": name, "kind": "skill", "path": (folder / "SKILL.md").relative_to(top).as_posix(),
            "read": "files", "nodes": list(nodes.values()),
            "no_reach_found": [n for s, n, _t, _p in REACH if f"reach:{s}" not in nodes],
            "samples": sorted({reach for reach, _path in samples}),
            "_drawn": len(own), "_files": len(files), "_samples": sorted(samples)}


# ------------------------------------------------------------ 3. an agent
def checked_on(step: dict) -> str | None:
    digits = re.sub(r"\D", "", str((step.get("latest") or {}).get("run_id")))[:8]
    return step.get("checked_at") or (f"{digits[:4]}-{digits[4:6]}-{digits[6:]}" if len(digits) == 8 else None)


def read_canvas(path: Path) -> tuple[dict, list[dict], list[str]]:
    """canvas.json: the canvas, its units, and a line for each result it misstates. Each step
    gives facts: the cases that reach it, how many passed both runs, the day, the build, and
    the hash of the content it ran on where the canvas has one. A state the canvas states is
    never taken: "old" least of all."""
    canvas = json.loads(path.read_text(encoding="utf-8"))
    if canvas.get("schema") != 2:
        raise Stop(f"{path}: canvas schema {clean(canvas.get('schema'))}, and this reads schema 2.")
    units, wrong = [], []
    for kind, key in (("agent", "agents"), ("skill", "skills")):
        for unit in canvas.get(key) or []:
            nodes = []
            for step in unit.get("steps") or []:
                latest, stated, check = step.get("latest"), step.get("state"), None
                if step.get("cases") and latest and not step.get("unread"):
                    bad = latest["failed_both"] + latest["flipped"]
                    check = {"cases": bad + latest["passed_both"], "failed": bad, "on": step.get("checked_hash"),
                             "date": checked_on(step), "build": latest.get("build"), "source": clean(step.get("source") or "evals++"),
                             "from": "evals/canvas.json"}
                    if stated in ("holds", "broke") and step.get("reason"):
                        check["note"] = clean(step["reason"])  # the result in the canvas's own words
                facts = "cannot_read" if step.get("unread") else "not_checked" if not check else "broke" if check["failed"] else "holds"
                if stated and stated not in ("old", facts):
                    wrong.append(f"{clean(step.get('id'))} says {clean(stated)}, its facts say {facts}")
                said = clean(step["reason"]) if stated == facts and step.get("reason") else None
                node = new_node(
                    clean(step.get("id") or f"{step.get('kind')}:{step.get('name')}"), clean(step.get("kind")), step.get("name"),
                    tier=step.get("tier") if step.get("tier") in TIER else None, detail=clean(step.get("detail") or ""),
                    links=[clean(t) for t in step.get("links") or []], path=clean(step["path"]) if step.get("path") else None,
                    unread=(said or f"cannot read: {clean(step['unread'])}") if step.get("unread") else None, check=check,
                    _now=canvas.get("build"))
                if not check and not step.get("unread"):
                    node["reason"] = said or clean(step.get("why") or "") or f"no case reaches {node['name']}"
                if step.get("kind") == "reach":
                    node["declared"], node["found_in"] = bool(step.get("declared")), [clean(f) for f in step.get("found_in") or []]
                nodes.append(node)
            units.append({"name": clean(unit.get("name")), "kind": kind, "path": unit.get("path"), "read": "canvas",
                          "nodes": nodes, "no_reach_found": [clean(r) for r in unit.get("no_reach_found") or []],
                          "samples": []})
    return canvas, units, wrong


def merge(mine: dict, theirs: dict) -> None:
    """A unit read from files or code, given the results a canvas records. The node list is the
    files': a node the canvas leaves out stays, not checked. One it adds is kept."""
    by_id = {node["id"]: node for node in mine["nodes"]}
    for node in theirs["nodes"]:
        if node["id"] not in by_id:
            mine["nodes"].append(node)
            continue
        own = by_id[node["id"]]
        links = own["links"] + [t for t in node["links"] if t not in own["links"]]
        own.update(tier=node["tier"] or own["tier"], detail=own["detail"] or node["detail"], links=links)
        if not own["unread"]:  # no result covers what the tool could not read
            own.update(check=node["check"], reason=own["reason"] if node["check"] else node["reason"])


def read_code(folder: Path, files: list[str]) -> list[dict]:
    """The smallest day-one read of an agent with no canvas: the tools its code declares in
    plain sight, the tool servers its settings name, the system prompt where code states it,
    and the scripts beside it. Each is found, never checked. A node is made of the file that
    states it, so a result on it goes out of date when that file changes."""
    nodes: dict[str, dict] = {}
    scripts: list[tuple[str, str]] = []

    def tool(name: str, rel: str, tier: str | None = None, how: str = "found in code") -> None:
        name = clean(name)
        note = "; its own docstring says it cannot be undone" if tier == "R3" else ""
        nodes.setdefault(f"tool:{name}", new_node(
            f"tool:{name}", "tool", name, tier=tier, path=rel, detail=f"{how}: {rel}{note}",
            reason=f"{how}, not checked", _hash=made_of([rel + "\0" + sha((folder / rel).read_bytes())])))

    def other(kind: str, name: str, rel: str, detail: str, content: str | None = None) -> None:
        body = sha((folder / rel).read_bytes() if content is None else content.encode())
        nodes.setdefault(f"{kind}:{name}", new_node(f"{kind}:{name}", kind, name, path=rel, detail=detail,
                                                    reason="found in code, not checked", _hash=made_of([rel + "\0" + body])))

    for rel in files:
        path = folder / rel
        if TESTS.search(rel) or path.is_symlink() or path.stat().st_size > MAX_BYTES:
            continue
        if PROMPT_FILE.search(rel):
            other("prompt", rel, rel, f"a prompt file: {some(len(read(path)[0].split()), 'word')}")
            continue
        if rel.endswith(".json"):
            text = read(path)[0]
            if '"mcpServers"' in text or rel.endswith("mcp.json"):
                try:
                    doc = json.loads(text)
                except ValueError:
                    continue
                servers = (doc.get("mcpServers") or doc.get("servers") or {}) if isinstance(doc, dict) else {}
                for name, spec in servers.items() if isinstance(servers, dict) else []:
                    spec = spec if isinstance(spec, dict) else {}
                    how = clean(" ".join([str(spec.get("command") or spec.get("url") or "")] + [str(a) for a in (spec.get("args") or [])[:3]]))
                    nid = f"tool:{clean(name)} (tool server)"
                    nodes.setdefault(nid, new_node(
                        nid, "tool", f"{name} (tool server)", tier="R3", path=rel,
                        detail=f"found in settings: {rel}" + (f" · started with: {fit(how, 48)}" if how else ""),
                        unread="cannot read: a tool server lists its tools only at run time"))
            continue
        if not rel.lower().endswith(CODE + (".tsx", ".jsx")):
            continue
        text = read(path)[0]
        lines = lines_of(text) if text else []
        for i, line in enumerate(lines):
            got = DECORATED.match(line)
            if not got:
                continue
            at = next((j for j in range(i + 1, min(i + 6, len(lines))) if DEF.match(lines[j])), None)
            if not (got.group(1) or at):
                continue
            doc = " ".join(lines[at + 1 : at + 8]).split('"""') if at else []
            tool(got.group(1) or DEF.match(lines[at]).group(1), rel, "R3" if len(doc) > 1 and NO_UNDO.search(doc[1]) else None)
        for inside in (a or b for a, b in TOOL_LIST.findall(text)):
            for item in inside.split(","):
                item = item.strip()
                got = re.match(r"[\"']([\w.-]+)[\"']$", item) or re.match(r"(?:[A-Za-z_]\w*\.)*([A-Za-z_]\w*)\s*(?:\(.*)?$", item, re.S)
                if got:
                    tool(got.group(1), rel, how="named in a tool list in code")
        for name in TOOL_CALL.findall(text) + TOOL_SCHEMA.findall(text):
            tool(name, rel)
        for i, line in enumerate(lines):  # the system prompt: a name's whole statement, to its last bracket or quote
            got = PROMPT.match(line)
            if got:
                j, said = i, line
                while j + 1 < len(lines) and j - i < 200 and (said.count("(") > said.count(")") or said.count('"""') % 2 or said.count("'''") % 2):
                    j += 1
                    said += "\n" + lines[j]
                other("prompt", got.group(1), rel, f"found in code: {rel}:{i + 1}, about {some(len(re.findall(r'[A-Za-z]{2,}', said)) - 1, 'word')}", said)
        if AGENT_SCRIPT.search(rel) or text.startswith("#!"):
            scripts.append((rel, text))
    for rel, text in scripts:  # a script beside the agent: whether the agent can run it is not known
        uses = sorted(n["name"] for n in nodes.values() if n["kind"] == "tool" and re.search(r"\b" + re.escape(n["name"]) + r"\b", text))
        other("script", rel, rel, "a script in the repo; whether the agent can run it is not known"
              + (f" · it uses {', '.join(uses[:4])}" if uses else ""))
    return list(nodes.values())


def project_name(folder: Path) -> str:
    """The project's own name from its settings, so the map does not change with the folder's."""
    for rel, pattern in (("pyproject.toml", r'(?m)^\s*name\s*=\s*["\']([^"\']+)'), ("package.json", r'"name"\s*:\s*"([^"]+)"')):
        try:
            got = re.search(pattern, (folder / rel).read_text(encoding="utf-8", errors="replace"))
        except OSError:
            got = None
        if got:
            return clean(got.group(1))
    return clean(folder.resolve().name)


# ------------------------------------------------------------ 4. results the repo already has
def promptfoo(text: str) -> dict | None:
    """promptfoo eval -o results.json. A test reaches a node only through a trajectory assert:
    the tool it names was called in a run of the agent, or the script's path was in the call."""
    try:
        doc = json.loads(text)
    except ValueError:
        return None
    inner = doc.get("results") if isinstance(doc, dict) else None
    rows = inner.get("results") if isinstance(inner, dict) else None
    if not isinstance(rows, list) or not all(isinstance(r, dict) and "success" in r for r in rows):
        return None

    def tools(value: object) -> list[str]:
        if isinstance(value, str):
            return [value]
        if isinstance(value, dict):
            return tools(value.get("name")) + tools(value.get("tools"))
        return [t for v in value for t in tools(v)] if isinstance(value, list) else []

    named = []
    for row in rows:  # a failing test breaks every node it names: reach, not blame
        seen, said = set(), ""
        for part in (row.get("gradingResult") or {}).get("componentResults") or []:
            check = part.get("assertion") or {}
            if str(check.get("type", "")).startswith("trajectory:tool"):
                seen.update(tools(check.get("value")))
                said += json.dumps(check.get("value"))
        named.append((seen, said, bool(row["success"])))
    date = str(inner.get("timestamp") or doc.get("createdAt") or "")[:10] or None
    return {"passed": sum(bool(r["success"]) for r in rows), "total": len(rows), "date": date, "named": named}


def junit(text: str) -> tuple[int, int, list[str]] | None:
    """A JUnit report: passed, total and the names of its tests. Read for one line on the
    screen. A unit test does not run the agent or the skill, so it marks no node."""
    if "<testsuite" not in text or "<!DOCTYPE" in text or "<!ENTITY" in text:
        return None
    try:
        cases = [c for c in ET.fromstring(text).iter("testcase") if c.find("skipped") is None]
    except ET.ParseError:
        return None
    ok = sum(c.find("failure") is None and c.find("error") is None for c in cases)
    return ok, len(cases), [f"{c.get('classname', '')}.{c.get('name', '')}".lower() for c in cases]


def read_ins(folder: Path, lst: dict, units: list[dict]) -> list[str]:
    """Marks the nodes a promptfoo trajectory assert names, from result files the repo holds.
    A file git ignores is not evidence: a stranger's clone would not have it. It gets a line
    on the screen and changes nothing. So does every JUnit report."""
    notes = []
    nodes = [n for u in units for n in u["nodes"]]
    words = lambda s: " " + " ".join(w for w in re.split(r"[^a-z0-9]+", s.lower()) if w) + " "
    for rel in lst["files"] + lst["results"]:
        path, kept = folder / rel, rel in lst["files"]
        if not rel.endswith((".json", ".xml")) or rel in ("evals/canvas.json", RESULTS) or path.is_symlink() or path.stat().st_size > MAX_BYTES:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if rel.endswith(".xml"):
            got = junit(text)
            if got:
                naming = sum(any(words(n["name"].rsplit(".", 1)[0]) in words(t) for n in nodes if n["kind"] in ("tool", "script")) for t in got[2])
                notes.append(f"{rel}: JUnit, {got[0]} of {got[1]} unit tests passed" + (f"; {naming} are named after a {NODE}" if naming else "")
                             + f". A unit test does not run the agent or the skill, so it marks no {NODE}.")
            elif "<testsuite" in text:
                notes.append(f"{rel} looks like a JUnit report and could not be read as one.")
            continue
        suite = promptfoo(text) if '"results"' in text else None
        if not suite:
            continue
        if not kept:
            notes.append(f"{rel}: promptfoo, {suite['passed']} of {suite['total']} tests passed. Git ignores the file, "
                         "so it is not read into the map: commit it for its checks to count.")
            continue
        when = f"dated {suite['date']}" if suite["date"] else "no date in the file"
        notes.append(f"{rel}: promptfoo, {suite['passed']} of {suite['total']} tests passed, {when}. "
                     f"Only a test with a trajectory assert marks a {NODE}.")
        count: dict[str, list[int]] = {}
        for seen, said, ok in suite["named"]:
            for node in nodes:
                hit = (node["name"] in seen if node["kind"] in ("tool", "handoff", "subagent") else
                       node["kind"] == "script" and bool(node["path"]) and (node["path"] in said or f"/{node['name']}" in said or f" {node['name']}" in said))
                if hit:
                    count.setdefault(node["id"], [0, 0])[0 if ok else 1] += 1
        for node in nodes:
            good, bad = count.get(node["id"], (0, 0))
            said = "promptfoo tests whose trajectory names it"
            where = f"(read in from {clean(rel)}, {when})"
            if (bad or good and not node["check"]) and not node["unread"]:
                node["check"] = {"cases": good + bad, "failed": bad, "on": None, "date": suite["date"], "build": None,
                                 "source": "read_in", "from": clean(rel),
                                 "note": f"{bad or good} of {good + bad} {said} {'failed' if bad else 'passed'} {where}"}
    return notes


# ------------------------------------------------------------ the whole read
def build(folder: Path) -> tuple[dict, dict[str, str], list[str], dict]:
    """Everything, recomputed from the files: the results, the text of each file to write, and
    the lines that are printed and written nowhere."""
    lst = listing(folder)
    files, notes = lst["files"], []
    torn = []
    for rel in files:
        path = folder / rel
        if not path.is_symlink() and path.stat().st_size <= MAX_BYTES and not README_NAME.match(rel.rsplit("/", 1)[-1]):
            at = conflict(path.read_bytes().decode("utf-8", "replace"))
            torn += [f"{rel} holds merge conflict markers (lines {at[0]}, {at[1]} and {at[2]})."] if at else []
    if torn:
        raise Stop(*torn, "Resolve the conflict by hand, then run this again. A map is not drawn from a half-merged file.")
    units = []
    for rel in files:
        if rel.rsplit("/", 1)[-1] == "SKILL.md" and not (folder / rel).is_symlink():
            base = rel[: -len("SKILL.md")]
            units.append(read_skill((folder / rel).parent, folder, [f[len(base):] for f in files if f.startswith(base)]))
    in_skill = tuple(u["path"][: -len("SKILL.md")] for u in units)
    found = [] if "" in in_skill else read_code(folder, [f for f in files if not f.startswith(in_skill)] if in_skill else files)
    canvas, wrong = None, []
    if "evals/canvas.json" in files:
        try:
            canvas, theirs, wrong = read_canvas(folder / "evals/canvas.json")
        except (KeyError, TypeError, ValueError, AttributeError) as e:
            raise Stop(f"evals/canvas.json is not a schema 2 canvas this can read ({type(e).__name__}).")
        for unit in theirs:
            mine = next((u for u in units if u["name"] == unit["name"] and u["kind"] == unit["kind"]), None)
            merge(mine, unit) if mine else units.append(unit)
    agents = [u for u in units if u["kind"] == "agent"]
    on_canvas = {n["id"] for u in agents for n in u["nodes"]}
    extra = [n for n in found if n["id"] not in on_canvas]
    for node in extra if agents else []:  # code decides the list, not the canvas
        node["reason"] = node["reason"].replace(", not checked", ", not on the canvas: not checked")
    if len(agents) == 1:
        agents[0]["nodes"] += extra
        for node in agents[0]["nodes"]:  # a node the canvas lists and the code states is made of that code
            node["_hash"] = node["_hash"] or next((n["_hash"] for n in found if n["id"] == node["id"]), None)
    elif extra:
        units.append({"name": project_name(folder) if not agents else "found in code", "kind": "agent", "path": None,
                      "read": "code", "nodes": extra, "no_reach_found": [], "samples": []})
    if not units:
        raise Stop(NEEDS, f"{folder}: no SKILL.md, no evals/canvas.json and no tool found in code "
                   "(looked for @tool functions, tools=[...] lists and tool server settings), so nothing to draw.")
    notes += read_ins(folder, lst, units)
    if wrong:
        notes.append(f"canvas.json misstates {some(len(wrong))}: " + "; ".join(wrong[:3]))
    # Each result is kept with the hash of the content its node was made of when the check ran.
    # A result whose source names that content keeps it. One that names none (a canvas with no
    # hash, a promptfoo file) is bound to the content here when it is first written, and keeps
    # that hash for as long as the result itself is the same. Then every state is worked out.
    try:
        then = json.loads((folder / RESULTS).read_text(encoding="utf-8"))
        prior = {(u["name"], x["id"]): x.get("check") or {} for u in then["units"] for x in u["nodes"]}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        prior = {}
    for unit in units:
        for node in unit["nodes"]:
            c, was = node["check"], prior.get((unit["name"], node["id"])) or {}
            if c and not c.get("on") and node["_hash"]:
                same = all(was.get(k) == c.get(k) for k in ("cases", "failed", "date", "build", "source"))
                c["on"] = was["on"] if same and was.get("on") else node["_hash"]
            settle(node)
        unit["nodes"].sort(key=lambda n: (KINDS.index(n["kind"]) if n["kind"] in KINDS else len(KINDS),
                                          -TIER.get(n["tier"], 0) if n["kind"] == "reach" else 0))
    ran = [n["check"] for u in units for n in u["nodes"] if n["check"] and n["check"].get("date")]
    newest = max(ran, key=lambda c: c["date"], default=None)
    checks = newest and {"who": "ci" if canvas and canvas.get("mark") == "ci" and newest["source"] != "read_in" else "self_run",
                         "date": newest["date"], "build": clean(newest.get("build") or "") or None, "from": newest.get("from")}
    kinds = sorted({u["kind"] for u in units})
    doc = {"tool": COMMAND, "schema": 3,
           "name": units[0]["name"] if len(units) == 1 else clean((canvas or {}).get("repo") or project_name(folder)),
           "kind": (canvas or {}).get("kind") or (kinds[0] if len(units) == 1 else " and ".join(k + "s" for k in kinds)),
           "recorded": recorded(units), "old_after_days": OLD_AFTER_DAYS, "checks": checks, "units": units, "says": SAYS,
           "count": tally(units)}
    for unit in units:
        if unit["read"] == "files":
            rest = unit["_files"] - unit["_drawn"]
            notes += [f"{unit['name']}: {some(rest, 'more file')} read and not drawn: not code, and nothing names them."] if rest else []
            notes += [f"{unit['name']}: sample code or a bare name, not counted: {reach} in {path}." for reach, path in unit["_samples"][:6]]
            notes += [f"{unit['name']}: and {some(len(unit['_samples']) - 6, 'more sample')}."] if len(unit["_samples"]) > 6 else []
    if lst["ignored"]:
        notes.append(f"{some(lst['ignored'], 'ignored path')} not read: git ignores them, so they are not part of the map.")
    if lst["own"]:
        notes.append(f"{lst['own']} is this tool: not part of the map.")
    waiting = [rel for rel in lst["unmerged"] if rel in files]
    if waiting:
        notes.append(f"git still lists {', '.join(waiting[:3])} as unmerged. No conflict markers are left in it, so it was read as it stands: stage it when you are done.")
    if lst["fresh"]:
        notes.append(f"git does not track {some(len(lst['fresh']), 'file')} read here yet ({', '.join(lst['fresh'][:3])}"
                     + (", ..." if len(lst["fresh"]) > 3 else "") + "). Commit them with the map, or the check fails elsewhere.")
    return doc, render(doc), notes, lst


def public(value):
    """The results as written: facts only. Nothing that starts with an underscore leaves the
    run, and nothing that is worked out: no state, no reason, no count by state."""
    if isinstance(value, dict):
        return {k: public(v) for k, v in value.items() if not k.startswith("_") and k not in DERIVED}
    return [public(v) for v in value] if isinstance(value, list) else value


def render(doc: dict) -> dict[str, str]:
    """The text of every file the tool writes, from the results alone."""
    lines = map_lines(doc, full=True)
    text = "\n".join([f"# {LABEL} map: {doc['name']}", "", f"Written by `{COMMAND}`. Edits here are lost. {COUNTS} {SAYS}", "",
                      "```text", *lines, "```", ""])
    return {RESULTS: json.dumps(public(doc), indent=1, ensure_ascii=False) + "\n", BADGE: badge(doc),
            GLANCE: glance(doc), FULL: full_picture(doc, lines), MAPFILE: text}


# ------------------------------------------------------------ 5. the map as text
def row(node: dict, depth: int, nodes: dict, said: dict, full: bool) -> list[str]:
    """One node as lines of the map. At a glance: its mark and word, what it is, its tier, and
    a reason only where it broke, went old or could not be read. In full: what it reaches,
    what was found, and the reason behind every state."""
    named = node["kind"] in ("reach", node["name"])
    text = f"{WORD[node['state']]:<15}{'  ' * min(depth, 3)}{'' if named else node['kind'] + ' '}{node['name']}{can(node)}{thin(node)}"
    under = {"width": WIDTH, "initial_indent": " " * 17, "subsequent_indent": " " * 17}
    first = said.setdefault(node["reason"], node["name"])
    if not full:
        show = node["state"] in ("broke", "cannot_read") or node["state"] == "old" and first == node["name"]
        why = re.sub("^cannot read:? ", "", node["reason"]).split(", so ")[0]
        same = sum(n["reason"] == node["reason"] for n in nodes.values())
        why += f" (the same for all {same} {NODE}s out of date)" if node["state"] == "old" and same > 1 else ""
        text += " · from a result file" if (node["check"] or {}).get("source") == "read_in" else ""
        return [fit(text)] + (textwrap.wrap(why, **under) if show else [])
    reach = [nodes[t]["name"] for t in node["links"] if t in nodes and nodes[t]["kind"] in EDGE]
    out = [fit(text + (" → " + ", ".join(reach) if reach else ""))]
    out += textwrap.wrap(node["detail"], **under) if node["detail"] else []
    if not (node["state"] == "not_checked" and node["reason"].startswith(("no case reaches", "no check reaches"))):
        again = first != node["name"] and node["state"] != "broke" and len(node["reason"]) > 40
        why = f"the same as {first}: {node['reason'].split(';')[0]}" if again else node["reason"]
        out += textwrap.wrap(why, **under)
    return out


def map_lines(doc: dict, full: bool = False) -> list[str]:
    """The map as plain text, at most 72 columns: reach first, then what it is made of. The
    glance form is a line a node. The full form adds what was found and why."""
    n = doc["count"]
    out = [fit(f"{doc['name']} · {doc['kind']} · {LABEL} {figure(n)} · {count(n)}"), fit(others(n))]
    out += textwrap.wrap(by_tier(doc), WIDTH, subsequent_indent="  ") if full and any(x["tier"] for u in doc["units"] for x in u["nodes"]) else []
    out += textwrap.wrap(checks_words(doc), WIDTH, subsequent_indent="  ") if doc.get("checks") else []
    for unit in doc["units"]:
        nodes = {x["id"]: x for x in unit["nodes"]}
        held = [x for x in nodes.values() if x["state"] == "holds"]
        said: dict[str, str] = {}  # a reason -> the first node that gave it
        out.append("")
        if len(doc["units"]) > 1:
            out.append(fit(f"{unit['name']} ({unit['kind']}): {len(held)} of {some(len(nodes))} hold"))
        if unit.get("read") == "code":
            out += textwrap.wrap("read from code, with no canvas. " + (MISSES if full else MISSES.split(". ")[0] + "."),
                                 WIDTH, subsequent_indent="  ")
        if len(nodes) > FOLD and not full:  # too many for a glance: what does not hold, then the rest
            for node in nodes.values():
                out += row(node, 0, nodes, said, full) if node["state"] != "holds" else []
            out += [f"● holds        {some(len(held))}, the riskiest tier first"] if held else []
            for tier in ("R3", "R2", "R1", None):
                names = ", ".join(x["name"] for x in held if x["tier"] == tier)
                out += textwrap.wrap(f"{CAN.get(tier, 'no tier')}: {names}", WIDTH, initial_indent=" " * 17,
                                     subsequent_indent=" " * 17) if names else []
            continue
        reach = [x for x in nodes.values() if x["kind"] in EDGE]
        linked = {t for x in nodes.values() for t in x["links"]}
        seen = {x["id"] for x in reach}

        def walk(node: dict, depth: int) -> None:
            if node["id"] not in seen:
                seen.add(node["id"])
                out.extend(row(node, depth, nodes, said, full))
                for t in node["links"]:
                    walk(nodes[t], depth + 1) if t in nodes else None

        if reach:
            out.append("can reach, as found in its files" if not full else
                       "can reach (a mark here means a check watched it. It still reaches.)")
            for node in reach:
                out.extend(row(node, 0, nodes, said, full))
        if unit["no_reach_found"]:
            out += textwrap.wrap("looked for, not found: " + ", ".join(unit["no_reach_found"]), WIDTH,
                                 subsequent_indent="  ")
        if unit.get("samples"):
            out += textwrap.wrap("sample code and bare names, not counted: " + ", ".join(unit["samples"]), WIDTH, subsequent_indent="  ")
        out += ["made of"] if reach else []
        for node in [x for x in nodes.values() if x["id"] not in linked] + list(nodes.values()):
            walk(node, 0)
    return out + ["", *textwrap.wrap(SAYS, WIDTH), fit(recheck("."))]


# ------------------------------------------------------------ 6. the pictures
# One file serves a light page and a dark one: every colour is set for light, and a media
# query inside the picture swaps it for dark. No script, no outside file, no web font. The
# card keeps its own ground, so it reads on any page even where the query is not honoured.
PAL = {"bg": ("#ffffff", "#0d1117"), "ink": ("#1b1f24", "#e6edf3"), "soft": ("#545e6c", "#9da7b3"),
       "line": ("#c9ced6", "#3d444d"),
       "holds": ("#1a7f37", "#3fb950"), "holds-t": ("#0f5f2c", "#56d364"), "holds-g": ("#e3f6e7", "#12261a"),
       "broke": ("#c0262d", "#f85149"), "broke-t": ("#9c1127", "#ff7b72"), "broke-g": ("#fde7e9", "#2d1215"),
       "old": ("#8a5300", "#e3a33b"), "old-t": ("#6f4400", "#e3a33b"), "old-g": ("#fbf0d9", "#2b2111"),
       "not_checked": ("#6b7482", "#9198a1"), "not_checked-t": ("#2e3440", "#c9d1d9"), "not_checked-g": ("#eef1f4", "#161b22"),
       "cannot_read": ("#7c4ddb", "#b392f0"), "cannot_read-t": ("#5b2fb0", "#c4a5ff"), "cannot_read-g": ("#f4ebff", "#1f1633")}
FONT = "ui-monospace,SFMono-Regular,Menlo,Consolas,'Liberation Mono',monospace"
W, X0, X1 = 780, 20, 760
SHORT = {"reach:files-outside": "Files outside", "reach:agent-config": "Agent config"}
ROLE = {"script": "runs ", "reference": "reads ", "asset": "loads ", "bundled": "ships ", "fetched": "fetches "}
DARK = "<style>@media (prefers-color-scheme: dark){" + "".join(f".f-{k}{{fill:{d}}}.s-{k}{{stroke:{d}}}" for k, (_l, d) in PAL.items()) + "}</style>"


def esc(text: object) -> str:
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def paint(fill: str | None = None, stroke: str | None = None) -> str:
    out = f' fill="{PAL[fill][0]}"' if fill else ' fill="none"'
    out += f' stroke="{PAL[stroke][0]}"' if stroke else ""
    return out + ' class="' + " ".join(f"{k}-{v}" for k, v in (("f", fill), ("s", stroke)) if v) + '"'


def tw(text: str, size: float) -> float:
    """A line's width in the fixed-width face. textLength pins it, so any fallback face fits."""
    return round(len(text) * size * 0.6, 1)


def label(x: float, y: float, text: str, size: float = 12, fill: str = "ink", bold: bool = False, end: bool = False) -> str:
    x, text = x + (len(text) - len(text.lstrip(" "))) * size * 0.6, text.strip(" ")  # a picture drops leading spaces
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}"' + (' font-weight="700"' if bold else "")
            + (' text-anchor="end"' if end else "") + f' textLength="{tw(text, size)}" lengthAdjust="spacingAndGlyphs"'
            + paint(fill) + f">{esc(text)}</text>")


def mark(state: str, cx: float, cy: float, r: float = 5.5) -> str:
    """A node's state as a shape: each state has its own, so it reads without colour."""
    pen = ' stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"'
    if state == "holds":
        return (f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r}"{paint("holds")}/>'
                f'<path d="M{cx - 2.8:.1f} {cy + 0.3:.1f} L{cx - 0.8:.1f} {cy + 2.3:.1f} L{cx + 2.9:.1f} {cy - 2.2:.1f}"{pen}{paint(None, "bg")}/>')
    if state == "broke":
        return (f'<rect x="{cx - r:.1f}" y="{cy - r:.1f}" width="{2 * r}" height="{2 * r}" rx="1.5"{paint("broke")}/>'
                f'<path d="M{cx - 2.4:.1f} {cy - 2.4:.1f} L{cx + 2.4:.1f} {cy + 2.4:.1f} M{cx + 2.4:.1f} {cy - 2.4:.1f} L{cx - 2.4:.1f} {cy + 2.4:.1f}"{pen}{paint(None, "bg")}/>')
    if state == "old":
        return (f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r - 0.7}" stroke-width="1.5"{paint("bg", "old")}/>'
                f'<path d="M{cx:.1f} {cy - 3:.1f} V{cy:.1f} H{cx + 2.5:.1f}"{pen}{paint(None, "old")}/>')
    if state == "cannot_read":
        return (f'<path d="M{cx:.1f} {cy - r - 1:.1f} L{cx + r + 1:.1f} {cy:.1f} L{cx:.1f} {cy + r + 1:.1f} L{cx - r - 1:.1f} {cy:.1f} Z" '
                f'stroke-width="1.5" stroke-dasharray="2 1.6"{paint("cannot_read-g", "cannot_read")}/>'
                f'<text x="{cx:.1f}" y="{cy + 2.8:.1f}" font-size="8" font-weight="700" text-anchor="middle"{paint("cannot_read-t")}>?</text>')
    return f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r - 0.7}" stroke-width="1.5" stroke-dasharray="2.6 2.2"{paint("bg", "not_checked")}/>'


def picture(width: float, height: float, body: list[str], title: str, desc: str = "") -> str:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width:.0f}" height="{height:.0f}" viewBox="0 0 {width:.0f} {height:.0f}" '
            f'role="img" aria-label="{esc(title)}" font-family="{FONT}">\n<title>{esc(title)}</title>\n'
            + (f"<desc>{esc(desc)}</desc>\n" if desc else "") + DARK + "\n"
            + f'<rect x="0.5" y="0.5" width="{width - 1:.0f}" height="{height - 1:.0f}" rx="10"{paint("bg", "line")}/>\n'
            + "\n".join(body) + "\n</svg>\n")


def flow(items: list[tuple], x0: float, y: float, rows: int = 3) -> tuple[list[str], float]:
    """Marks with a name each, left to right, wrapped. More than `rows` lines fold into a count."""
    out, x, used, shown = [], x0, 1, 0
    for state, name, loud in items:
        need = 16 + tw(name, 12) + 18
        if x + need - 18 > X1 and x > x0:
            if used == rows:
                break
            x, y, used = x0, y + 20, used + 1
        out += [mark(state, x + 6, y - 4.2), label(x + 16, y, name, 12, bold=loud)]
        x, shown = x + need, shown + 1
    if shown < len(items):
        y += 20
        out.append(label(x0, y, f"and {len(items) - shown} more in the full map", 11, "soft"))
    return out, y + 20


def draw_skill(unit: dict, y: float) -> tuple[list[str], float]:
    """The reach card: what the skill can reach comes first, then what starts it, what it
    tells the model, and what it runs, reads and ships."""
    out, nodes = [], unit["nodes"]
    unread = [x for x in nodes if x["state"] == "cannot_read"]
    boxes = []
    for x in nodes:
        if x["kind"] == "reach":
            said = ("skill says so, not found" if x.get("declared") and not x.get("found_in") and "found_in" in x else
                    "found, skill says so" if x.get("declared") else "found, skill does not say")
            boxes.append((SHORT.get(x["id"], x["name"].capitalize()), said, x["state"], WORD[x["state"]][2:].lower(), True))
    if unread:
        what = f"what {fit(unread[0]['name'].rsplit('/', 1)[-1], 14)} reaches" if len(unread) == 1 else f"what {len(unread)} {NODE}s reach"
        boxes.append(("Not known", what, "cannot_read", "cannot read", False))  # a pointer: its node is marked once, below
    wide = (X1 - X0 - 30) / 4
    for i, (name, said, state, word, own) in enumerate(boxes):
        bx, by = X0 + (i % 4) * (wide + 10), y + (i // 4) * 74
        dash = ' stroke-dasharray="5 4"' if state in ("not_checked", "cannot_read") else ""
        out += [f'<rect x="{bx:.1f}" y="{by:.1f}" width="{wide}" height="64" rx="8" stroke-width="1.5"{dash}{paint(state + "-g", state)}/>',
                label(bx + 12, by + 21, name, 14, bold=True), label(bx + 12, by + 36, said, 10, "ink"),
                *([mark(state, bx + 18, by + 50, 5)] if own else []), label(bx + (29 if own else 12), by + 54, word, 11.5, state + "-t", bold=True)]
    y += -(-len(boxes) // 4) * 74 + (4 if boxes else 0)
    for lead, names in (("Looked for, not found: ", unit["no_reach_found"]), ("Sample code and bare names, not counted: ", unit.get("samples") or [])):
        for line in textwrap.wrap(lead + ", ".join(names), 110) if names else []:
            out.append(label(X0, y + 8, line, 11, "soft"))
            y += 16
    y += 16
    groups = (("Starts it", [x for x in nodes if x["kind"] == "trigger"]),
              ("Tells the model", [x for x in nodes if x["kind"] == "instruction"]),
              ("Runs, reads, ships", [x for x in nodes if x["kind"] in ROLE]))
    for title, group in groups:
        if not group:
            continue
        out.append(label(X0, y, title, 11, "soft", bold=True))
        items = [(x["state"], fit(("! " if x["id"] == "trigger:on-install" else "") + ROLE.get(x["kind"], "") + x["name"], 44),
                  x["id"] == "trigger:on-install") for x in group]
        more, y = flow(items, X0 + 150, y)
        out += more
    return out, y


def draw_agent(unit: dict, y: float, checked: bool) -> tuple[list[str], float]:
    """The agent map: the reply, then its tools by what they can do, the ones that cannot be
    undone framed and tagged, then hand-offs and other agents."""
    out, nodes = [], unit["nodes"]
    reply = next((x for x in nodes if x["kind"] == "reply"), None)
    tools = [x for x in nodes if x["kind"] == "tool"]
    groups = [("cannot be undone, or not known" if any(x["state"] == "cannot_read" for x in tools if x["tier"] == "R3")
               else "cannot be undone", [x for x in tools if x["tier"] == "R3"], True),
              ("writes or sends", [x for x in tools if x["tier"] == "R2"], False),
              ("reads only", [x for x in tools if x["tier"] == "R1"], False),
              ("tools, tier not known", [x for x in tools if x["tier"] not in ("R1", "R2", "R3")], False),
              ("hand-offs, agents", [x for x in nodes if x["kind"] in ("handoff", "subagent")], False),
              ("also in the repo", [x for x in nodes if x["kind"] not in ("reply", "tool", "handoff", "subagent")], False)]
    top, ticks = y, []
    if reply:
        out += [label(X0, y - 9, "in", 10, "soft"), f'<circle cx="{X0 + 5}" cy="{y:.1f}" r="4"{paint("ink")}/>',
                f'<path d="M{X0 + 9} {y:.1f} H{X0 + 22}" stroke-width="1.5"{paint(None, "soft")}/>',
                mark(reply["state"], X0 + 30, y), label(X0 + 41, y + 4.2, "reply", 12.5)]
        y += 28
    for title, group, framed in groups:
        if not group:
            continue
        gx = X0 + 30 + (8 if framed else 0)
        names = [("→ " if x["kind"] == "handoff" else "") + fit(("" if x["kind"] in ("tool", "handoff", "subagent") else x["kind"] + " ") + x["name"], 44)
                 for x in group]
        cell = min(max(16 + tw(n, 12.5) + 22 for n in names), X1 - gx - 10)
        per = max(1, int((X1 - gx - 10) // cell))
        held = sum(x["state"] == "holds" for x in group)
        out.append(label(gx, y + 4, f"{title} · {held} of {len(group)} hold" if checked else f"{title} · {some(len(group))}",
                         11, "ink" if framed else "soft", bold=framed))
        ticks.append(y)
        for i, (name, x) in enumerate(zip(names, group)):
            nx, ny = gx + (i % per) * cell, y + 26 + (i // per) * 22
            out += [mark(x["state"], nx + 6, ny - 4.2), label(nx + 16, ny, name, 12.5, bold=x["tier"] == "R3")]
        bottom = y + 26 + ((len(group) - 1) // per) * 22 + 10
        if framed:
            out.append(f'<rect x="{X0 + 28}" y="{y - 11:.1f}" width="{X1 - X0 - 28}" height="{bottom - y + 13:.1f}" rx="6" stroke-width="1.5"{paint(None, "ink")}/>')
        y = bottom + 18
    if reply and ticks:  # the spine: one line from the reply down to each group
        out.append(f'<path d="M{X0 + 5} {top + 4:.1f} V{ticks[-1]:.1f} ' + " ".join(f"M{X0 + 5} {t:.1f} H{X0 + 24}" for t in ticks)
                   + f'" stroke-width="1.5"{paint(None, "soft")}/>')
    return out, y


def glance(doc: dict) -> str:
    """The map at a glance, one picture: the skill's reach card or the agent's map, a reason
    only where a node broke, went old or cannot be read, a legend, and who ran the checks."""
    n, units = doc["count"], doc["units"]
    solo = len(units) == 1 and units[0]["kind"] == "skill"
    out = [label(X0, 31, fit(f"{doc['name']} can reach" if solo else f"{doc['name']} · {doc['kind']}", 38), 16, bold=True),
           label(X0, 48, fit(f"{count(n)} · {others(n, lead=False)}", 110), 11, "soft")]  # the count: the map's first line
    if any(u.get("read") == "code" for u in units):
        out.append(label(X0, 64, "read from code, no canvas: tools, the prompt and scripts, as far as code states them", 11, "soft"))
    y = 86 if len(out) > 2 else 70
    for unit in units:
        if len(units) > 1:
            out.append(label(X0, y, fit(f"{unit['name']} ({unit['kind']})", 60), 13, bold=True))
            y += 22
        more, y = draw_skill(unit, y) if unit["kind"] == "skill" else draw_agent(unit, y + 6, bool(doc.get("checks")))
        out += more
    nodes = [x for u in units for x in u["nodes"]]
    why, seen = [], set()
    for x in nodes:
        if x["state"] in ("broke", "cannot_read", "old") and x["reason"] not in seen:
            seen.add(x["reason"])
            same = sum(o["reason"] == x["reason"] for o in nodes)
            text = re.sub("^cannot read:? ", "", x["reason"]).split(", so ")[0]
            why.append((x["state"] + "-t", f"{WORD[x['state']][0]} {x['name']} {WORD[x['state']][2:].lower()}: {text}"
                        + (f" (the same for all {same})" if same > 1 else "")))
    few = [f"{x['name']} ({x['check']['cases']})" for x in nodes if thin(x)]
    why += [("soft", f"thin, held by fewer than {DEEP} cases: " + ", ".join(few))] if few else []
    lines = [(tone, line) for tone, text in why for line in textwrap.wrap(text, 110, subsequent_indent="  ")]
    for tone, line in lines[:6]:
        out.append(label(X0, y, line, 11, tone))
        y += 16
    if len(lines) > 6:
        out.append(label(X0, y, f"and {len(lines) - 6} more lines in the full map", 11, "soft"))
        y += 16
    out.append(f'<path d="M{X0} {y - 2:.1f} H{X1}" stroke-width="1"{paint(None, "line")}/>')
    y, x = y + 16, X0
    for state in [s for s in STATES if n[s]]:  # only the states that appear: no tick beside a zero
        word = WORD[state][2:].lower() + (": a check ran and passed, not that it is safe" if state == "holds" else "")
        out += [mark(state, x + 5, y - 3.8, 4.5), label(x + 14, y, word, 10.5, state + "-t" if state != "holds" else "soft", bold=state != "holds")]
        x += 14 + tw(word, 10.5) + 16
    for line in textwrap.wrap(checks_words(doc, long=True), 110):
        y += 17
        out.append(label(X0, y, line, 11, bold=True))
    y += 16
    out.append(label(X0, y, fit(recheck("."), 110), 10.5, "soft"))
    desc = "; ".join(f"{x['name']}: {WORD[x['state']][2:].lower()}" for x in nodes)
    return picture(W, y + 14, out, f"{LABEL} map, {doc['name']}: {figure(n)}, {count(n)}. {others(n)}. {checks_words(doc)}.", fit(desc, 1500))


def full_picture(doc: dict, lines: list[str]) -> str:
    """Every node, with what was found and why: the text map as a picture, for the README's
    folded section. The same text is in the .md beside it."""
    out = [label(20, 28 + i * 17, line.rstrip().replace(" ", "\u00a0"), 12)  # a space that holds its column
           for i, line in enumerate(lines) if line.strip()]
    return picture(WIDTH * 7.2 + 42, 28 + len(lines) * 17, out, f"{LABEL} map, {doc['name']}: every {NODE}, with what was found and why")


def badge(doc: dict) -> str:
    """The badge: the label, then one thing. A percentage while the checks are fresh. Words and
    no number where there is no fresh figure: "not tested yet" in grey on day one, "out of
    date" in amber with a clock. Colour shows the state first: red with a cross at any
    percentage when a node broke. The outline is always dashed: who ran the checks is the
    repo's own word, and no file here can prove it. The count is in the alt text."""
    n = doc["count"]
    state, big = tone(n), figure(n)
    wordy = state in ("none", "old")
    size = 10.5 if wordy else 12

    def vw(text: str, size: float, bold: bool = False) -> float:  # a sans face, by eye; textLength pins it
        return round(sum(0.36 if c in "ijl.,:;|!'/ " else 0.42 if c in "frt1" else 0.95 if c in "mwMW%" else 0.62 for c in text)
                     * size * (1.1 if bold else 1), 1)

    left = 4 + vw(LABEL, 9.5) + 4
    icon = 11 if state in ("broke", "old") else 0
    right = round(5 + icon + vw(big, size, not wordy) + 5, 1)
    width, x = round(left + right, 1), left + 5
    ink = {"none": "soft", "holds": "holds", "broke": "broke-t", "old": "old"}[state]
    sans = "font-family=\"Verdana,'DejaVu Sans',Geneva,sans-serif\""
    parts = [f'<rect width="{left}" height="20" fill="#3d444d"/>',
             f'<text x="4" y="13.8" {sans} font-size="9.5" fill="#ffffff" textLength="{vw(LABEL, 9.5)}" lengthAdjust="spacingAndGlyphs">{esc(LABEL)}</text>',
             f'<rect x="{left}" width="{right}" height="20"{paint("bg")}/>',
             f'<rect x="{left + 0.75:.2f}" y="0.75" width="{right - 1.5:.1f}" height="18.5" stroke-width="1.5" '
             f'stroke-dasharray="{"1 1.6" if state == "none" else "3 2"}"{paint(None, ink)}/>']
    if state == "broke":
        parts.append(f'<path d="M{x + 1:.1f} 7.2 L{x + 6.6:.1f} 12.8 M{x + 6.6:.1f} 7.2 L{x + 1:.1f} 12.8" stroke-width="1.6" stroke-linecap="round"{paint(None, ink)}/>')
    if state == "old":
        parts.append(f'<circle cx="{x + 3.8:.1f}" cy="10" r="3.4" stroke-width="1.2"{paint(None, ink)}/>')
        parts.append(f'<path d="M{x + 3.8:.1f} 8 V10 H{x + 5.6:.1f}" stroke-width="1.2" stroke-linecap="round"{paint(None, ink)}/>')
    parts.append(f'<text x="{x + icon:.1f}" y="{13.9 if wordy else 14.6}" {sans} font-size="{size}"' + ("" if wordy else ' font-weight="700"')
                 + f' textLength="{vw(big, size, not wordy)}" lengthAdjust="spacingAndGlyphs"{paint(ink)}>{esc(big)}</text>')
    title = esc(alt(doc))
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="20" viewBox="0 0 {width} 20" role="img" aria-label="{title}">\n'
            f"<title>{title}</title>\n{DARK}\n" + "\n".join(parts)
            + f'\n<rect x="0.5" y="0.5" width="{width - 1:.1f}" height="19" rx="2.5" stroke-width="1"{paint(None, "line")}/>\n</svg>\n')


def alt(doc: dict) -> str:
    """The badge's alt text: what the face says, then the count, the rest and who ran it."""
    n = doc["count"]
    who = f" {checks_words(doc)}." if doc.get("checks") else ""
    return f"{LABEL}, {doc['name']}: {figure(n)}, {count(n)}. {others(n)}.{who} {COUNTS}"


# ------------------------------------------------------------ 7. the README block
def block(prefix: str, has_badge: bool = False, has_map: bool = False) -> list[str]:
    """What goes between the README's two markers: the badge, under it the line that says what
    is counted, the map at a glance as one picture, and one folded section. At most 13 lines,
    none past 80 columns, and no figure: the pictures hold the figure and the count, so this
    text is written once and never changes."""
    out = [BEGIN]
    out += [] if has_badge else [f"[![{LABEL} badge]({prefix}{BADGE})]({prefix}{MAPFILE})<br>"]
    out += [f"<sub>{COUNTS}</sub>", ""]  # kept when the badge was moved by hand: it still says what is counted
    out += [] if has_map else [f"![{LABEL} map: what this is made of and can reach]({prefix}{GLANCE})", ""]
    return out + [f"<details><summary>Every {NODE}, with what was found and why</summary>", "",
                  f"![every {NODE}, as text in a picture]({prefix}{FULL})", "",
                  f"As text: [{MAPFILE}]({prefix}{MAPFILE}).", "</details>", END]


def shown(name: str, text: str) -> list[str]:
    """Every path in a README's text that ends in one of the pictures' paths (evals/...)."""
    return re.findall(r"(?:[(\"'=\s]|^)((?:\.\./|\./)*(?:[\w.-]+/)*" + re.escape(name) + r")(?=[)\"'\s<]|$)", text, re.M)


def readme_plan(folder: Path, files: list[str]) -> dict:
    """Where the block goes, and what a write would make of the README. The README is the
    maintainer's: the tool adds its block once, at the end, with the first results it writes.
    After that it changes only what sits between its two markers. A picture placed by hand is
    left where it is, and a block that was taken out is not put back."""
    plan = {"rel": None, "new": None, "say": [], "bad": [], "stale": [], "wrong": []}
    found = [rel for where in ("", "docs/", ".github/") for rel in files
             if rel.startswith(where) and "/" not in rel[len(where):] and README_NAME.match(rel[len(where):])]
    if not found:
        plan["say"].append("no README here: the block is not written. The pictures are in evals/.")
        return plan
    rel = next((r for r in found if r.lower().endswith(MARKDOWN)), found[0])
    plan["rel"] = rel
    if len(found) > 1:
        plan["say"].append(f"{len(found)} READMEs here ({', '.join(found)}): the block goes in {rel}.")
    prefix = "../" * rel.count("/")
    if not rel.lower().endswith(MARKDOWN):
        plan["rel"] = None
        plan["say"].append(f"{rel} is not Markdown: the block is not written. Show {BADGE} and {GLANCE} in it by hand.")
        return plan
    text = (folder / rel).read_text(encoding="utf-8", errors="replace")
    lines = text.split("\n")
    begins = [i for i, line in enumerate(lines) if BEGIN in line]
    ends = [i for i, line in enumerate(lines) if END in line]
    b, e = (begins + [None])[0], (ends + [None])[0]
    if begins or ends:
        if len(begins) != 1 or len(ends) != 1:
            plan["bad"].append(f"{rel} has {len(begins)} begin and {len(ends)} end coverage markers "
                               f"(lines {', '.join(str(i + 1) for i in begins + ends)}): keep one of each, begin first, then run this again.")
        elif b == e or lines[b].lstrip().startswith("|") or lines[e].lstrip().startswith("|"):
            plan["bad"].append(f"{rel} line {b + 1}: the coverage markers sit inside a table row, and a table cell cannot hold the block. "
                               "Keep the picture in the cell and delete the two markers: the tool then leaves it alone.")
        elif b > e:
            plan["bad"].append(f"{rel}: the end marker (line {e + 1}) comes before the begin marker (line {b + 1}): swap them, then run this again.")
    owned = bool(begins) and not plan["bad"]
    outside = "\n".join(lines[:b] + lines[e + 1 :]) if owned else text
    at = conflict(outside)
    if at:
        plan["bad"].append(f"{rel} holds merge conflict markers (lines {at[0]}, {at[1]} and {at[2]}): resolve them by hand, then run this again.")
    if plan["bad"]:
        return plan
    here = os.path.dirname(rel)
    wrong = []
    for target in (BADGE, GLANCE, FULL):  # by folder and name: a repo's own coverage.svg is not ours
        for got in sorted(set(shown(target, outside))):
            if os.path.normpath(os.path.join(here, got)) != os.path.normpath(target):
                wrong.append(f"{rel} shows {got}, which is not where the picture is from there: change it to {prefix}{target}.")
        if len(shown(target, text)) > 1:
            plan["say"].append(f"{rel} shows {Path(target).name} {len(shown(target, text))} times: once is enough.")
    if owned:
        want = block(prefix, bool(shown(BADGE, outside)), bool(shown(GLANCE, outside)))
        squash = lambda rows: " ".join(" ".join(rows).split())
        if squash(lines[b : e + 1]) != squash(want):
            plan["new"] = "\n".join(lines[:b] + want + lines[e + 1 :])
            plan["say"] = [s for s in plan["say"] if "times" not in s]
    elif shown(BADGE, text) or shown(GLANCE, text):
        plan["say"].append(f"{rel} already shows a picture, placed by hand: left as it is.")
    elif not (folder / RESULTS).is_file():
        plan["new"] = text.rstrip("\n") + "\n\n" + "\n".join(block(prefix)) + "\n"
    else:
        plan["say"].append(f"{rel} shows no picture. The block was added once and is not put back: to have it again, "
                           f"put {BEGIN} and {END} on two lines of their own and write.")
    if owned and plan["new"] and any(os.path.normpath(os.path.join(here, got)) != os.path.normpath(p)
                                     for p in (BADGE, GLANCE, FULL) for got in shown(p, "\n".join(lines[b : e + 1]))):
        plan["stale"] = [f"{rel}: the block between the markers shows a picture at a path that is not there: a write redraws it."]
    plan["wrong"], plan["say"] = wrong, plan["say"] + wrong
    return plan


# ------------------------------------------------------------ 8. what it prints
def worth(node: dict) -> tuple:
    """Most worth checking next: what broke, then what nothing covers or could read, the
    highest tier first, then what went old."""
    order = {"broke": 0, "cannot_read": 1, "not_checked": 1, "old": 2}[node["state"]]
    return order, -TIER.get(node["tier"], 0), node["state"] != "cannot_read", node["id"]


def report(doc: dict, notes: list[str]) -> list[str]:
    """The map at a glance, three nodes to check next, and the lines that are written nowhere."""
    out = map_lines(doc)
    out = out[: len(out) - 1 - out[::-1].index("")]  # the map, without its closing lines
    todo = sorted((x for u in doc["units"] for x in u["nodes"] if x["state"] != "holds"), key=worth)
    out += ["", "check next:" if todo else f"check next: nothing here. Every {NODE} holds."]
    for i, node in enumerate(todo[:3], 1):
        plain = node["state"] == "not_checked" and node["detail"]
        why = re.sub("^cannot read:? ", "", node["detail"] if plain else node["reason"]).split(", so ")[0]
        why += f" (first at {node['_at']})" if node.get("_at") else ""
        out.append(fit(f" {i}. {WORD[node['state']]}  {node['kind']} {node['name']}{can(node)}: {why}", 110))
    if notes:
        out += ["", "beside the map, printed here and written nowhere:"]
        for note in notes:
            out += textwrap.wrap(clean(note), 100, initial_indent="  ", subsequent_indent="    ")
    return out + ["", SAYS]


def changes(folder: Path, texts: dict[str, str], plan: dict) -> list[tuple[str, str | None, str]]:
    """Each file a write would touch: its path, what is there now, and what would be written."""
    out = []
    for rel, new in list(texts.items()) + ([(plan["rel"], plan["new"])] if plan["new"] is not None else []):
        path = folder / rel
        old = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else None
        if old != new:
            out.append((rel, old, new))
    return out


def show(change: tuple[str, str | None, str]) -> list[str]:
    """One change as a diff: whole for the README, short for the rest, a word for a picture."""
    rel, old, new = change
    if old is None:
        return [f"  new   {rel} ({some(len(new.splitlines()), 'line')})"]
    diff = list(difflib.unified_diff(old.splitlines(), new.splitlines(), rel, rel, n=1, lineterm=""))
    plus, minus = sum(d.startswith("+") for d in diff[2:]), sum(d.startswith("-") for d in diff[2:])
    head = f"  edit  {rel} (+{plus} -{minus} lines)"
    if rel.endswith(".svg"):
        return [head + ": redrawn"]
    whole = README_NAME.match(rel.rsplit("/", 1)[-1])
    return [head] + ["    " + fit(d, 150) for d in (diff if whole else diff[:16] + (["..."] if len(diff) > 16 else []))]


# ------------------------------------------------------------ 9. --check
def check(folder: Path) -> int:
    """Recomputes from the files and compares with what is committed. Writes nothing. Exit 0
    when they match, 1 when they do not, 2 when there is nothing to check.

    Two kinds of difference, in different words. Out of date: the committed map was made for
    other content or an earlier day, so rerun. Does not add up: the results file disagrees with
    itself, or with pictures that do match these files, which no run of this tool writes."""
    try:
        raw = (folder / RESULTS).read_text(encoding="utf-8")
    except OSError:
        print(f"✗ no {RESULTS} in {folder}: nothing to check. See the map with: {COMMAND} {folder}. Exit 2.")
        return 2
    try:
        then = json.loads(raw)
        was = {(u["name"], x["id"]): x for u in then["units"] for x in u["nodes"]}
        listed = recorded(then["units"])
    except (ValueError, KeyError, TypeError, AttributeError):
        torn = conflict(raw)
        print(f"✗ {RESULTS} " + (f"holds merge conflict markers (lines {torn[0]}, {torn[1]} and {torn[2]}): two branches each changed the map."
                                 if torn else "cannot be read as results."))
        print(f"Exit 1. Nothing was written. It is drawn from the other files, so redraw it: {COMMAND} {folder} --write")
        return 1
    try:
        now, texts, notes, lst = build(folder)
    except Stop as stop:
        print("✗ cannot be checked: " + clean(stop.lines[0]))
        print("\n".join("  " + clean(line) for line in stop.lines[1:]))
        print("Exit 1. Nothing was written.")
        return 1
    new = {(u["name"], x["id"]): x for u in now["units"] for x in u["nodes"]}
    fact = lambda x: "cannot read" if x.get("unread") else "not checked" if not x.get("check") else "failed" if x["check"].get("failed") else "passed"
    odd, stale = [], []
    # 1. the results file against itself
    said = then.get("recorded")
    if said != listed:
        said = said if isinstance(said, dict) else {}
        odd.append(f"edited figure: {RESULTS} says {said.get('passed', '?')} of {said.get('nodes', '?')} {NODE}s passed, "
                   f"and the {NODE}s it lists give {listed['passed']} of {listed['nodes']}")
    # 2. the results file against the files here
    stale += [f"{k[1]} ({fact(new[k])}) is in the files, not in the results: new since the map, or left out" for k in new if k not in was]
    stale += [f"{k[1]} is in the results, not in the files: gone since the map, or made up" for k in was if k not in new]
    moved: dict[tuple, list[str]] = {}  # nodes whose result changed, grouped where the change is the same
    for k in new:
        if k in was and fact(was[k]) != fact(new[k]):
            moved.setdefault((fact(was[k]), fact(new[k])), []).append(k[1])
    stale += [f"{', '.join(ids)}: the results say {a}, these files give {b}" for (a, b), ids in moved.items()]
    if not odd and not stale and raw != texts[RESULTS]:
        first = next((f"{x.strip()} → {y.strip()}" for x, y in zip(raw.splitlines(), texts[RESULTS].splitlines()) if x != y), "its length")
        stale.append(f"a detail changed and no result did: {fit(first, 120)}")
    # 3. the pictures against the files here, on this day. Out of date is worked out now, never read.
    off = [rel for rel in OUTPUTS[1:] if not (folder / rel).is_file() or (folder / rel).read_text(encoding="utf-8", errors="replace") != texts[rel]]
    if stale and not off:  # the pictures are right for these files, so it is the results file that was changed
        odd, stale = odd + stale, []
    if off:
        aged: dict[str, list[str]] = {}
        for x in new.values():
            if x["state"] == "old":
                aged.setdefault(re.sub(r": .* has changed since", ": it has changed since", x["reason"]), []).append(x["id"])
        stale += [f"{', '.join(ids)}: out of date ({why})" for why, ids in aged.items()]
        gone = [rel for rel in off if not (folder / rel).is_file()]
        stale += [f"{', '.join(gone)}: not there"] if gone else []
        stale += [f"{', '.join(r for r in off if r not in gone)}: not what these files draw now"] if len(gone) < len(off) else []
    # 4. the README: only that the pictures it shows are where it says
    plan = readme_plan(folder, lst["files"])
    hand, repoint = plan["bad"] + plan["wrong"], plan["stale"]
    if odd or stale or hand or repoint:
        if odd:
            print(f"✗ does not add up: {RESULTS} disagrees with itself, or with pictures that match these files.")
            print("  No run of this tool writes that: a hand edit, or a merge that left them apart.")
        elif stale:
            print("✗ out of date: rerun. The committed map was made for other content, or for an earlier day.")
        else:
            print("✗ the README: the map matches these files, and the README does not show it as it should.")
        print("\n".join(textwrap.fill(f"{i}. {clean(line)}", 118, initial_indent="  ", subsequent_indent="     ")
                        for i, line in enumerate(odd + stale + hand + repoint, 1)))
        print("Exit 1. Nothing was written." + (f" Redraw with: {COMMAND} {folder} --write" if odd or stale or repoint else ""))
        return 1
    print(fit(f"✓ {RESULTS} and the pictures match these files: {LABEL} {figure(now['count'])} · {count(now['count'])}", 100))
    print(fit(f"  {checks_words(now)}" + (f" · HEAD {lst['head']}, read from .git and written nowhere" if lst["head"] else ""), 110))
    for note in [s_ for s_ in plan["say"] if "times" in s_]:
        print("\n".join(textwrap.wrap(clean(note), 100, initial_indent="  note: ", subsequent_indent="    ")))
    print("  The files say who ran the checks. They cannot prove it.\n  " + SAYS)
    return 0


# ------------------------------------------------------------ 10. --diff
def load(path: str) -> dict:
    """One side of a diff. A folder is read in full. A results file gives facts only, so its
    states are worked out without the files: out of date by content cannot be told from it."""
    if Path(path).is_dir():
        return build(Path(path))[0]
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    for unit in doc["units"]:
        for x in unit["nodes"]:
            x.setdefault("reason", f"no check reaches {x['name']}")
            settle(x)
    return {**doc, "count": tally(doc["units"])}


def diff(a_path: str, b_path: str) -> int:
    """Markdown for a pull request: only the nodes whose cover changed. Give two folders (two
    checkouts) to see what went out of date and what changed with no check on it."""
    try:
        a, b = load(a_path), load(b_path)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        print("✗ --diff takes two folders, or two results files this tool wrote. One of these is neither.\nExit 2.")
        return 2
    old, new = ({f"{u['name']}/{x['id']}" if len(d["units"]) > 1 else x["id"]: x
                 for u in d["units"] for x in u["nodes"]} for d in (a, b))
    cell = lambda text: clean(text).replace("|", "/")
    rows, lost, gained, added, still, edited = [], 0, 0, 0, [], []
    for nid in sorted(set(old) | set(new)):
        x, y = old.get(nid), new.get(nid)
        if x and y and x["state"] == y["state"]:
            still += [WORD[y["state"]][2:].lower()] if y["state"] != "holds" else []
            edited += [nid] if x.get("_hash") and y.get("_hash") and x["_hash"] != y["_hash"] else []
            continue
        lost += bool(x and x["state"] == "holds" and not (y and y["state"] == "holds"))
        gained += bool(y and y["state"] == "holds")
        added += bool(y and not x and y["state"] != "holds")
        rows.append(f"| {cell(nid)}{can(y) if y else ''} | {WORD[x['state']] if x else 'not there'} | "
                    f"{WORD[y['state']] if y else 'gone'} | {cell(y['reason']) if y else f'the {NODE} is gone'} |")
    print(f"### {LABEL}: {figure(a['count'])} ({count(a['count'])}) → {figure(b['count'])} ({count(b['count'])})\n")
    print(f"{a['name']} · {checks_words(a)} → {checks_words(b)}\n")
    if rows:
        print(f"| {NODE} | before | after | why |\n|---|---|---|---|\n" + "\n".join(rows) + "\n")
    print(f"{lost} lost cover, {gained} gained cover, {added} new and not checked, {len(rows) - lost - gained - added} changed another way. "
          f"{NODE.capitalize()}s not listed did not change.")
    if still:
        print(f"{len(still)} did not hold before and still do not: "
              + ", ".join(f"{still.count(w)} {w}" for w in sorted(set(still))) + ".")
    if edited:
        print(f"{len(edited)} changed in content with no check on {'it' if len(edited) == 1 else 'them'}, before or after: " + ", ".join(edited) + ".")
    if any("both runs" in row for row in rows):
        print("Each case runs twice on the one commit: \"both runs\" means those two.")
    print("\n" + SAYS)
    return 0


def main(argv: list[str]) -> int:
    global TODAY
    usage = __doc__.split("\n\n")[1]
    try:
        TODAY = datetime.date.fromisoformat(next((a[8:] for a in argv if a.startswith("--today=")), TODAY)).isoformat()
    except ValueError:
        print(usage)
        return 2
    argv = [a for a in argv if not a.startswith("--today=")]
    flags, rest = [a for a in argv if a.startswith("--")], [a for a in argv if not a.startswith("--")]
    if len(rest) != (2 if flags == ["--diff"] else 1) or len(flags) > 1 or set(flags) - {"--check", "--write", "--diff"} or not Path(rest[0]).exists():
        print(usage)
        return 2
    folder = Path(rest[0])
    try:
        if flags == ["--diff"]:
            return diff(rest[0], rest[1])
        if flags == ["--check"]:
            return check(folder)
        doc, texts, notes, lst = build(folder)
        plan = readme_plan(folder, lst["files"])
        if plan["bad"]:
            raise Stop(*plan["bad"])
    except Stop as stop:
        print("\n".join(("✗ " if i == 0 else "  ") + clean(line) for i, line in enumerate(stop.lines)))
        print("Exit 2. Nothing was written.")
        return 2
    if any(u.get("read") == "code" for u in doc["units"]):
        print(NEEDS)
        print('Until then, a day-one read of the code: tools, the prompt and scripts, each "found in code, not checked".\n')
    print("\n".join(report(doc, notes + plan["say"])))
    todo = changes(folder, texts, plan)
    if not todo:
        print("\nnothing to write: every file already matches.")
    elif flags == ["--write"]:
        for rel, _old, new in todo:
            (folder / rel).parent.mkdir(parents=True, exist_ok=True)
            (folder / rel).write_text(new, encoding="utf-8")
        print("\nwrote: " + ", ".join(rel for rel, _old, _new in todo))
    else:
        print(f"\na write would change {some(len(todo), 'file')}. Nothing is written without --write:")
        print("\n".join(line for change in todo for line in show(change)))
        print(f"write them: {COMMAND} {rest[0]} --write")
    print(recheck(rest[0]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
