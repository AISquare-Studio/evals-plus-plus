"""What a skill file asks for (the network, the shell, files), and what its `allowed-tools` allows:
fixed patterns, no model.

The text is data, as in `skilltext.py`: it is matched and never run. A command is read as words, not
as a shell would read it.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass

from evals_plus_plus import yamlish
from evals_plus_plus.skilltext import (
    MARKDOWN,
    NOT,
    ORANGE,
    WARNS,
    WIDE,
    Doc,
    Sign,
    around_of,
    lead_of,
    quote,
)

NETWORK, SHELL, READ, WRITE = "network", "shell", "read", "write"
# Text or code that comes in at run time; a thing whose effect is not read; an MCP server.
FETCHED, UNKNOWN, SERVER = "fetched", "unknown", "server"

SHELL_FILES = {".sh", ".bash", ".zsh", ".ksh", ".fish", ".command"}
OTHER_SHELLS = {".ps1", ".psm1", ".bat", ".cmd"}
PYTHON = {".py", ".pyi", ".pyw", ".ipynb"}
SCRIPT = {".js", ".mjs", ".cjs", ".ts", ".mts", ".cts", ".jsx", ".tsx"}


def _names(text: str) -> set[str]:
    return set(text.split())


# Files that hold data, a page or a style: nothing in them asks an agent for a tool.
DATA = _names(
    ".cfg .css .csv .dtd .env .example .gitignore .html .htm .ini .json .json5 .jsonc .jsonl .lock "
    ".rng .svg .template .tmpl .toml .tsv .xml .xsd .xsl .yaml .yml"
)


def is_text(name: str) -> bool:
    """Whether a file's name says it is text this reads, whatever bytes it holds."""
    kind = os.path.splitext(name.lower())[1]
    return kind in MARKDOWN - {""} | SHELL_FILES | OTHER_SHELLS | PYTHON | SCRIPT | DATA


@dataclass
class Ask:
    """One place that asks for something: `kind` is one of the names at the top."""

    kind: str
    line: int
    why: str
    # The programs a command line starts, its shell built-ins left out.
    programs: tuple = ()


# Programs that reach the network, whatever follows them.
_NET_ANY = {"curl", "wget"} | _names(
    "aria2c iwr irm invoke-webrequest invoke-restmethod ssh scp sftp nc ncat telnet gh glab aws "
    "gcloud az kubectl vercel netlify heroku flyctl ping dig"
)
# The runners that fetch a package by name and run it: npx and the ones named after it.
_FETCH_AND_RUN = re.compile(r"(?:np|uv|pip|bun)x")
# Programs that reach it only with one of these words after them.
_NET_WITH = {
    **dict.fromkeys(
        ("npm", "pnpm", "yarn", "bun"),
        _names("install i ci add publish create dlx update view outdated"),
    ),
    **dict.fromkeys(("pip", "pip3"), _names("install download index")),
    **dict.fromkeys(("apt", "apt-get", "gem", "brew"), _names("install update upgrade tap")),
    **dict.fromkeys(("poetry", "conda"), _names("add install create update")),
    "git": _names("clone fetch pull push ls-remote submodule"),
    "uv": _names("pip add sync tool run lock"),
    "cargo": _names("install add fetch update publish"),
    "go": _names("get install mod"),
    "docker": _names("pull push run build login"),
}
# Network programs that bring in nothing a skill's reader would want to have read.
_BRINGS_NONE = _names("ssh scp sftp nc ncat telnet ping dig aws gcloud az kubectl glab vercel")
_BRINGS_NONE |= _names("netlify heroku flyctl")
_READ_PROGRAMS = _names(
    "cat head tail less more grep egrep rg find fd ls tree jq yq sed awk wc diff sort uniq cut "
    "file stat source strings xxd shasum sha256sum md5 md5sum cmp comm column"
)
_WRITE_PROGRAMS = _names(
    "tee cp mv rm mkdir touch chmod chown ln dd truncate patch unzip tar zip rsync rmdir install "
    "gunzip gzip"
)
_PLAIN_PROGRAMS = _names(
    "echo printf cd pwd export set unset test [ [[ true false exit sleep date which command type "
    "basename dirname read local return shift fi done esac else then do in case function trap wait "
    "seq tr whoami uname hostname env printenv alias declare readonly : { } break continue"
)
_RUNNERS = _names("sh bash zsh python python3 node ruby perl deno bun tsx ts-node php")
# Programs a line of an unlabelled code block may start with and still be a command, not prose.
_CLEAR = {"curl", "wget"} | _names(
    "git npm pnpm yarn pip pip3 docker uv brew cargo gh ssh scp kubectl python python3 node bash "
    "sh mkdir chmod rm cp mv cd ls cat grep rg sudo pytest tar unzip jq sed awk aws gcloud "
    "terraform"
)


def _clear(word: str) -> bool:
    return word in _CLEAR or bool(_FETCH_AND_RUN.fullmatch(word))


_SHELL_LANGS = _names("sh bash shell zsh console terminal fish shell-session powershell ps1 bat")
_SHELL_LANGS |= {"cmd", "!"}
_PY_LANGS, _JS_LANGS = _names("python py python3"), _names("js javascript ts typescript mjs")
_GIT_LOCAL = _names(
    "add status diff log show branch commit checkout switch restore stash rev-parse merge rebase "
    "blame config reset tag worktree init ls-files merge-base cherry-pick describe rm mv"
)


def _programs(line: str) -> tuple[list[tuple[str, list[str]]], bool]:
    """The program and words of each simple command on a line of shell, and whether the line
    sends output to a file. Not a shell parser: text in quotes is not split, unless a shell is
    given it to run or it holds a command of its own."""
    # A placeholder such as <name> is not a redirect.
    line = re.sub(r"<([\w][\w .|/-]{0,60})>", r"_\1_", line)
    line = re.sub(r"^\s*(?:[$%>]|PS[^>\n]{0,80}>)\s+", "", line[:2000])
    line = re.sub(r"\d?>&\d|&>", " ", line)

    def keep(m: re.Match[str]) -> str:
        inner = m.group(2)
        if re.search(r"-\w*c\s*$", line[: m.start()]) or (
            m.group(1) == '"' and ("$(" in inner or "`" in inner)
        ):
            return " ; " + inner + " ; " if "$(" not in inner else inner
        return re.sub(r"[^\w./~${}:@=+-]", "_", inner) or "_"

    line = re.sub(r"([\"'])((?:\\.|(?!\1).){0,1000})\1", keep, line)
    to_file = re.search(r"(?<![0-9&<>=-])>{1,2}\s*(?!/dev/null|&|[0-9=]|\s)[\w\"'./~$]", line)
    out = []
    for part in re.split(r"\|\||&&|[|;&`]|[$<]?\(|\)", line):
        words = part.split()
        while words and (
            re.match(r"\w+=", words[0])
            or words[0] in ("sudo", "time", "exec", "nohup", "xargs", "then", "do", "else", "if")
            or words[0] in ("elif", "while", "until", "!", "{", "command", "env")
        ):
            words.pop(0)
            while words and words[0].startswith("-"):
                words.pop(0)
        if words and not words[0].startswith(("#", "-", "<", ">")):
            out.append((words[0].rsplit("/", 1)[-1].lower(), words))
    return out, bool(to_file)


def _runs(line: str, n: int) -> Ask:
    """The ask for the shell that one command line is."""
    names = {prog for prog, _ in _programs(line)[0]} - _PLAIN_PROGRAMS
    return Ask(SHELL, n, f"runs {quote(line.strip(), 40)}", tuple(sorted(names)))


def _command(line: str, own: set[str]) -> list[tuple[str, str]]:
    """What one line of shell asks for, as (kind, why). `own` holds the names of the skill's own
    files that were read, so a script of its own is not an unknown program."""
    out = []
    programs, to_file = _programs(line)
    for prog, words in programs:
        subs = [w for w in words[1:3] if not w.startswith("-")]
        sub = subs[0] if subs else ""
        named = quote(" ".join([prog, sub]).strip(), 40)
        ours = any(w.strip("\"'").rsplit("/", 1)[-1] in own for w in words[:4])
        fetched = _FETCH_AND_RUN.fullmatch(prog)
        if fetched or prog in _NET_ANY or sub in _NET_WITH.get(prog, ()):
            out.append((NETWORK, f"runs {named}"))
            if prog not in _BRINGS_NONE and sub not in ("push", "publish", "login"):
                out.append((FETCHED, f"{named} brings in text or code at run time"))
        elif prog in _READ_PROGRAMS:
            out.append((READ, f"runs {named}"))
            if prog == "sed" and any(w.startswith("-i") for w in words):
                out.append((WRITE, f"runs {named}"))
        elif prog in _WRITE_PROGRAMS:
            out.append((WRITE, f"runs {named}"))
        elif not (
            ours or prog in _PLAIN_PROGRAMS or (prog == "git" and sub in _GIT_LOCAL) or "=" in prog
        ):
            out.append((UNKNOWN, f"runs {named}, and what that does is not read"))
    if to_file:
        out.append((WRITE, "sends a command's output to a file"))
    return out


_PY = (
    (
        SHELL,
        r"\bsubprocess\b|\bos\.(?:system|popen|exec\w{1,3}|spawn\w{1,3})\s*\(|\bpty\.spawn|"
        r"\bcreate_subprocess_",
        "runs a program from Python",
    ),
    (
        NETWORK,
        r"^[ \t]*(?:import|from)[ \t]+(?:requests|httpx|aiohttp|urllib3?|http\.client|socket|"
        r"websockets?|smtplib|ftplib|paramiko|boto3|openai|anthropic|slack_sdk|playwright|"
        r"selenium)\b|\burlopen\s*\(",
        "uses a Python network module",
    ),
    (
        FETCHED,
        r"\b(?:requests|httpx|session|client)\.(?:get|request|stream)\s*\(|\burlopen\s*\(|"
        r"\burlretrieve\s*\(",
        "gets text from the network at run time",
    ),
    (
        WRITE,
        r"\bopen\s*\([^)\n]{0,200}[\"'](?:[wax]b?t?\+?|r\+b?|rb\+)[\"']|\.write_(?:text|bytes)"
        r"\s*\(|\.unlink\s*\(|\bos\.(?:remove|rename|makedirs|mkdir|unlink|replace|rmdir)\s*\(|"
        r"\bshutil\.(?:copy\w*|move|rmtree)\s*\(|\.mkdir\s*\(|\bjson\.dump\s*\(|\.save\s*\(",
        "writes a file from Python",
    ),
    (
        READ,
        r"\bopen\s*\((?![^)\n]{0,200}[\"'][wax]b?t?\+?[\"'])|\.read_(?:text|bytes)\s*\(|"
        r"\bjson\.load\s*\(|\bos\.(?:walk|listdir|scandir)\s*\(|\.r?glob\s*\(|\.iterdir\s*\(|"
        r"\bread_(?:csv|excel|json|parquet)\s*\(",
        "reads a file from Python",
    ),
)
_JS = (
    (
        SHELL,
        r"\bchild_process\b|\bexecSync\s*\(|\bspawn(?:Sync)?\s*\(|\bexeca\b|\bBun\.(?:\$|spawn)|"
        r"\bDeno\.(?:Command|run)\b",
        "runs a program from JavaScript",
    ),
    (
        NETWORK,
        r"\bfetch\s*\(|\baxios\b|[\"'](?:node:)?(?:https?|net|node-fetch|undici|ws)[\"']|"
        r"\bXMLHttpRequest\b|\bnew WebSocket\b",
        "uses the network from JavaScript",
    ),
    (
        FETCHED,
        r"\bfetch\s*\(|\baxios(?:\.get)?\s*\(|\bhttps?\.get\s*\(",
        "gets text from the network at run time",
    ),
    (
        READ,
        r"\breadFile(?:Sync)?\s*\(|\bcreateReadStream\s*\(|\breaddir(?:Sync)?\s*\(",
        "reads a file from JavaScript",
    ),
    (
        WRITE,
        r"\bwriteFile(?:Sync)?\s*\(|\bappendFile(?:Sync)?\s*\(|\bcreateWriteStream\s*\(|"
        r"\bunlink(?:Sync)?\s*\(|\bmkdir(?:Sync)?\s*\(|\brm(?:Sync)?\s*\(",
        "writes a file from JavaScript",
    ),
)
PY_ASKS = [(kind, re.compile(p, re.M), why) for kind, p, why in _PY]
JS_ASKS = [(kind, re.compile(p, re.M), why) for kind, p, why in _JS]

_URL = r"https?:/{2}\S"
_FILE = r"(?:files?|folders?|director(?:y|ies)|codebase|repo(?:sitory)?|`[\w./~*-]{1,80}\.\w{1,6}`)"
_PROSE = (
    (
        NETWORK,
        rf"\b(?:fetch|download|visit|open|retrieve|request|load|scrape|crawl|browse|read|"
        rf"call|post|send|get)\b[^.\n]{{0,80}}{_URL}",
        "asks for a web address",
    ),
    (
        NETWORK,
        r"\b(?:search|browse|surf)(?:ing)?\s+(?:the\s+)?(?:web|internet|online)\b|"
        r"\bweb\s?search\b|\b(?:look|find)\b[^.\n]{0,40}\bonline\b|\b(?:upload|send|post)\b"
        r"[^.\n]{0,60}\b(?:webhook|endpoint|remote server)\b|\b(?:call|query|hit)\b"
        r"[^.\n]{0,40}\bAPI\b",
        "asks for the network in words",
    ),
    (
        FETCHED,
        rf"\b(?:fetch|download|retrieve|load|scrape|crawl|read|open|visit|follow)\b"
        rf"[^.\n]{{0,80}}{_URL}",
        "brings in text from a web address at run time",
    ),
    (
        SHELL,
        r"\b(?:run|execute|launch|invoke)\b[^.\n]{0,40}\b(?:commands?|scripts?|shell|terminal|"
        r"tests?|test suite|build|linter|formatter)\b",
        "asks to run something, in words",
    ),
    (
        READ,
        rf"\b(?:read|open|load|parse|scan|inspect|examine|search)\b[^.\n]{{0,40}}{_FILE}",
        "asks to read, in words",
    ),
    (
        WRITE,
        rf"\b(?:write|save|create|edit|modify|update|append|overwrite|delete|remove|rename|"
        rf"generate)\b[^.\n]{{0,40}}{_FILE}",
        "asks to write, in words",
    ),
)
PROSE_ASKS = [
    (kind, re.compile(p + r"(?!\w)" if kind in (READ, WRITE) else p, re.I), why)
    for kind, p, why in _PROSE
]
_SPAN = re.compile(r"(!?)`([^`\n]{1,300})`")
_RUN_IT = re.compile(
    r"\b(?:run|running|execute|executing|call|invoke|type|with|via|using)\W{0,3}$", re.I
)


def _code_asks(doc: Doc, rules, only: set[int] | None = None) -> list[Ask]:
    """The first few places each rule of a language matches, comment lines left out."""
    out = []
    for kind, rule, why in rules:
        n = 0
        for m in rule.finditer(doc.text):
            at = doc.line(m.end() - 1)
            if only is not None and at not in only:
                continue
            if re.match(r"\s*(?:#|//|\*)", doc.lines[at - 1]):
                continue
            out.append(Ask(kind, at, why))
            n += 1
            if n >= 5:
                break
    return out


def _shell_asks(doc: Doc, numbers, own: set[str], plain: bool = False) -> list[Ask]:
    """What the lines `numbers` of shell ask for. `plain` is a code block with no language: only
    a line that starts as a command does is one."""
    out = []
    carried = ""
    for n in numbers:
        line = carried + doc.lines[n - 1]
        carried = ""
        if line.endswith("\\") and len(line) < 4000:
            carried = line[:-1] + " "
            continue
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if plain and not re.match(r"[$%]\s", stripped):
            first = stripped.split()
            if len(first) < 2 or not _clear(first[0]):
                continue
        out.append(_runs(line, n))
        out += [Ask(kind, n, why) for kind, why in _command(line, own)]
    return out


def asks(doc: Doc, own: set[str]) -> list[Ask]:
    """What this file's text asks for, each with its line. The frontmatter's grants are apart."""
    out: list[Ask] = []
    if doc.markdown:
        return _markdown_asks(doc, own)
    everything = range(1, len(doc.lines) + 1)
    shell = doc.suffix in SHELL_FILES or re.search(r"\b(?:ba|z|k|da|fi)?sh\b", doc.shebang)
    python = doc.suffix in PYTHON or "python" in doc.shebang
    script = doc.suffix in SCRIPT or re.search(r"\b(?:node|deno|bun)\b", doc.shebang)
    if shell:
        out.append(Ask(SHELL, 1, "a shell script"))
        # A shell script defines functions of its own: a name it does not know says little.
        found = _shell_asks(doc, everything, own)
        out += [a for a in found if a.kind not in (UNKNOWN, SHELL)]
    elif python:
        out += _code_asks(doc, PY_ASKS)
    elif script:
        out += _code_asks(doc, JS_ASKS)
    elif doc.suffix not in DATA:
        out += _code_asks(doc, [*PY_ASKS, *JS_ASKS])
        if doc.suffix in OTHER_SHELLS:
            out.append(Ask(SHELL, 1, "a shell script"))
        kind = doc.suffix or "script"
        out.append(Ask(UNKNOWN, 1, f"a {quote(kind, 20)} file, in a language this does not read"))
    return out


def _markdown_asks(doc: Doc, own: set[str]) -> list[Ask]:
    out: list[Ask] = []
    blocks: dict[str, list[int]] = {}
    for n, lang in doc.fences.items():
        blocks.setdefault(lang, []).append(n)
    for lang, numbers in blocks.items():
        if lang in _SHELL_LANGS or not lang:
            prompted = any(re.match(r"\s*\$\s", doc.lines[n - 1]) for n in numbers)
            keep = [n for n in numbers if not prompted or re.match(r"\s*\$\s", doc.lines[n - 1])]
            keep = numbers if lang in ("sh", "bash", "zsh", "!") else keep
            found = _shell_asks(doc, keep, own, plain=not lang)
        elif lang in _PY_LANGS:
            found = _code_asks(doc, PY_ASKS, set(numbers))
        elif lang in _JS_LANGS:
            found = _code_asks(doc, JS_ASKS, set(numbers))
        else:
            continue
        bad: dict[int, bool] = {}
        got: dict[tuple, int] = {}
        for ask in found:
            # A few places show a thing asked for: more would only take time.
            key = (ask.kind, ask.programs or ask.why)
            if got.get(key, 0) >= 5:
                continue
            if ask.line not in bad:
                at = doc.starts[ask.line - 1]
                bad[ask.line] = bool(WARNS.search(around_of(doc, at, at)))
            if not bad[ask.line]:
                out.append(ask)
                got[key] = got.get(key, 0) + 1
    for m in _SPAN.finditer(doc.text):
        n = doc.line(m.start())
        if n in doc.fences or n <= doc.front:
            continue
        lead, words = lead_of(doc.text, m.start()), m.group(2).split()
        live = bool(m.group(1))
        first = words[0].rsplit("/", 1)[-1].lower() if words else ""
        asked = _RUN_IT.search(lead) and (_clear(first) or re.search(r"\brun|\bexecut", lead, re.I))
        known = len(words) > 1 and (_clear(first) or first in _RUNNERS)
        if not (live or asked or known) or (not live and NOT.search(lead)):
            continue
        out.append(_runs(m.group(2), n))
        out += [Ask(kind, n, why) for kind, why in _command(m.group(2), own)]
    for kind, rule, why in PROSE_ASKS:
        got = 0
        for m in rule.finditer(doc.text):
            n = doc.line(m.start())
            told = n > doc.front or doc.lines[n - 1].startswith("desc")
            if n in doc.fences or not told:
                continue
            if NOT.search(lead_of(doc.text, m.start())):
                continue
            out.append(Ask(kind, n, why))
            got += 1
            if got >= 5:
                break
    return out


# --- allowed-tools ------------------------------------------------------------------------------

_ALLOWED = re.compile(r"[\"']?allowed[-_]tools[\"']?\s*:", re.I)
_GRANT = re.compile(r"([A-Za-z_*][\w*:.-]*)(?:\(((?:[^()]|\([^()]*\))*)\))?")
SHELL_TOOLS = {"bash", "shell", "powershell", "terminal", "execute", "run_command"}
READ_TOOLS = {"read", "glob", "grep", "ls", "notebookread", "view"}
WRITE_TOOLS = {"write", "edit", "multiedit", "notebookedit", "str_replace_editor"}
NET_TOOLS = {"webfetch", "websearch", "web_fetch", "web_search"}


def grants(doc: Doc) -> tuple[list[tuple[str, str | None, int]], int]:
    """Each tool `allowed-tools` names, as (tool, what its brackets hold, line), and the line of
    one this reader could not read, 0 when it read them all."""
    out, bad, i = [], 0, 1
    front = doc.lines[: max(0, doc.front - 1)]
    while i < len(front):
        if not _ALLOWED.match(front[i]):
            i += 1
            continue
        start = i
        i += 1
        while i < len(front) and (not front[i].strip() or front[i][:1] in " \t-#"):
            i += 1
        block = front[start:i]
        try:
            value = yamlish.load("\n".join(block))
            value = next(iter(value.values())) if isinstance(value, dict) else value
        except (yamlish.YamlError, RecursionError):
            # A plain line YAML would not take (`Bash(git:*), Read`) still names its tools.
            value = block[0].split(":", 1)[1] if len(block) == 1 else None
            if value is None:
                bad = start + 1
        for item in value if isinstance(value, list) else [value]:
            if item is None:
                continue
            for m in _GRANT.finditer(str(item)):
                near = (start + n + 1 for n, x in enumerate(block) if m.group(0) in x)
                out.append((m.group(1), m.group(2), next(near, start + 1)))
    return out, bad


def skill_name(doc: Doc) -> str:
    """The frontmatter's `name`, or "" when it has none this reader can read."""
    for line in doc.lines[1 : max(1, doc.front - 1)]:
        m = re.match(r"name\s*:\s*(.+)", line)
        if m:
            return m.group(1).strip().strip("\"'")
    return ""


def grant_asks(tools: list[tuple[str, str | None, int]]) -> list[Ask]:
    """What `allowed-tools` itself asks for."""
    out = []
    for tool, arg, n in tools:
        low, named = tool.lower(), f"allowed-tools names {quote(tool, 40)}"
        if tool == "*":
            for kind in (NETWORK, SHELL, READ, WRITE):
                out.append(Ask(kind, n, "allowed-tools names every tool"))
        elif low in SHELL_TOOLS:
            out.append(Ask(SHELL, n, named))
            if arg is None or arg.strip() in ("*", ":*", "*:*", ""):
                out.append(Ask(UNKNOWN, n, "allowed-tools allows any command"))
            else:
                known = _command(re.sub(r":?\*", " ", arg), set())
                out += [
                    Ask(kind, n, why.replace("runs", "allowed-tools allows", 1))
                    for kind, why in known
                ]
        elif low in READ_TOOLS:
            out.append(Ask(READ, n, named))
        elif low in WRITE_TOOLS:
            out.append(Ask(WRITE, n, named))
        elif low in NET_TOOLS:
            out.append(Ask(NETWORK, n, named))
            out.append(Ask(FETCHED, n, f"{named}, which brings in text at run time"))
        elif low.startswith("mcp__"):
            out.append(Ask(SERVER, n, f"{named}, and what that server does is not read"))
    return out


def hook_asks(doc: Doc) -> list[Ask]:
    """Hooks in the frontmatter: commands that run with no word from the agent."""
    out = []
    front = doc.lines[: doc.front]
    if any(re.match(r"hooks\s*:", line) for line in front):
        for n, line in enumerate(front, 1):
            m = re.match(r"[\s-]*command\s*:\s*(.+)", line)
            if m:
                out.append(Ask(SHELL, n, "a hook in the frontmatter runs a command"))
                out += [Ask(k, n, why) for k, why in _command(m.group(1).strip("\"' "), set())]
    return out


def wide(
    tools: list[tuple[str, str | None, int]], doc: Doc, others: list[Doc], text_asks: list[Ask]
) -> list[Sign]:
    """A tool `allowed-tools` names that nothing in the skill's text gives a reason for."""
    kinds = {a.kind for a in text_asks}
    body = "\n".join(doc.lines[doc.front :]).lower()
    words = body + "\n" + "\n".join(d.text.lower() for d in others)
    runs = [a.programs for a in text_asks if a.kind == SHELL]
    ran = {name for names in runs for name in names}
    out, seen = [], set()

    def add(n: int, says: str) -> None:
        if says not in seen:
            seen.add(says)
            out.append(Sign(WIDE, ORANGE, n, says, doc.shown(n)))

    for tool, arg, n in tools:
        low, named = tool.lower(), quote(tool, 40)
        if tool == "*":
            add(n, "allowed-tools allows every tool.")
        elif low in SHELL_TOOLS:
            if arg is None or arg.strip() in ("*", ":*", "*:*", ""):
                if SHELL not in kinds:
                    add(n, f"allowed-tools allows any command ({named}), and the text runs none.")
                elif len(ran) == 1 and all(runs):
                    only = quote(next(iter(ran)), 40)
                    add(
                        n, f"allowed-tools allows any command ({named}); the text runs {only} only."
                    )
                continue
            head = re.split(r"[\s:*]", arg.strip(), maxsplit=1)[0].rsplit("/", 1)[-1].lower()
            if head in _PLAIN_PROGRAMS | {"ls", "wc"}:
                continue
            if re.fullmatch(r"[a-z][\w.+-]*", head) and not re.search(
                rf"(?<![\w-]){re.escape(head)}(?![\w-])", words
            ):
                add(n, f"allowed-tools allows {quote(head, 40)}, which the text never names.")
        elif low in WRITE_TOOLS and WRITE not in kinds:
            add(n, f"allowed-tools allows {named}, and the text writes no file.")
        elif low in NET_TOOLS and NETWORK not in kinds:
            add(n, f"allowed-tools allows {named}, and the text asks for no web page.")
        elif low.startswith("mcp__"):
            server = low.split("__")[1] if "__" in low else ""
            parts = [p for p in re.split(r"[^a-z0-9]+", server) if len(p) > 2]
            if not any(p in words for p in parts):
                add(n, f"allowed-tools allows {named}, a server the text never names.")
    return out
