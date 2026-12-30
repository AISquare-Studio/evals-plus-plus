"""What a skill file asks for (the network, the shell, files), and what its `allowed-tools` allows.

A place that asks for a thing is a yes. A program, a module or a tool that is not in the tables
here is an `UNKNOWN`: what it does is not read, so the audit then says "cannot tell", never "no".
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass

from evals_plus_plus import yamlish
from evals_plus_plus.skillcode import PYTHON, SCRIPT, Code, codes
from evals_plus_plus.skillshell import (
    BUILDS,
    FETCH_AND_RUN,
    GETS,
    OTHER_SHELLS,
    PYTHONS,
    SHELL_FILES,
    Command,
    Script,
    command_of,
    given,
    is_shell,
    language,
    lex,
    program_of,
    scripts,
    starts_command,
    suffix_language,
    walk,
)
from evals_plus_plus.skillsigns import AGENTS, WIDE, Page, Sign, _gets, _saved, against
from evals_plus_plus.skilltext import MARKDOWN, ORANGE, Doc, Sentence, names, quote, sentences

NETWORK, SHELL, READ, WRITE = "network", "shell", "read", "write"
# Text or code that comes in at run time; a thing whose effect is not read; an MCP server.
FETCHED, UNKNOWN, SERVER = "fetched", "unknown", "server"

# Files that hold data, a page or a style: nothing in them asks an agent for a tool.
DATA = names(
    ".cfg .conf .css .csv .dtd .env .example .gitattributes .gitignore .htm .html .ini .json "
    ".json5 .jsonc .jsonl .lock .rng .sample .scss .srt .svg .template .tmpl .toml .tsv .vtt .xml "
    ".xhtml .xsd .xsl .yaml .yml"
)
# Blocks of code in Markdown that hold data or a sample, not something to run.
_DATA_LANGS = names(
    "json jsonc json5 jsonl yaml yml toml ini cfg conf text txt plaintext plain md markdown mdx "
    "diff patch csv tsv xml html css scss svg mermaid dot plantuml jinja jinja2 template gitignore "
    "env dotenv properties log output tree regex bnf ebnf latex tex typst math ascii none example "
    "prompt response jsonpath schema proto editorconfig"
)
# A few places show a thing asked for: more would only take time.
MOST_PLACES = 5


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


# --- programs -----------------------------------------------------------------------------------

# Programs that reach the network, whatever follows them.
_NET_ANY = GETS | names(
    "ssh scp sftp nc ncat telnet gh glab aws gcloud az kubectl vercel netlify heroku flyctl ping "
    "dig nslookup host whois ftp rclone"
)
# Programs that reach it only with one of these words after them.
_NET_WITH = {
    **dict.fromkeys(
        ("npm", "pnpm", "yarn", "bun"),
        names("install i ci add publish create dlx update view outdated audit"),
    ),
    **dict.fromkeys(("pip", "pip3"), names("install download index")),
    **dict.fromkeys(("apt", "apt-get", "gem", "brew"), names("install update upgrade tap")),
    **dict.fromkeys(("poetry", "conda"), names("add install create update")),
    "git": names("clone fetch pull push ls-remote submodule"),
    "uv": names("pip add sync tool run lock"),
    "cargo": names("install add fetch update publish"),
    "go": names("get install mod"),
    "docker": names("pull push run build login"),
    "openssl": names("s_client"),
}
# Network programs that bring in nothing a skill's reader would want to have read.
_BRINGS_NONE = names(
    "ssh scp sftp nc ncat telnet ping dig nslookup host whois ftp aws gcloud az kubectl glab "
    "vercel netlify heroku flyctl rclone"
)
# Known to use the network, and able to read or write files in ways their words do not show.
_FILES_UNSAID = names(
    "ssh aws gcloud az kubectl gh glab vercel netlify heroku flyctl docker nc ncat ftp sftp"
)
# Words after which such a program saves no file.
_KEEPS_NONE = names("publish push login view outdated ls-remote index audit s_client")
_READ_PROGRAMS = names(
    "cat head tail less more grep egrep fgrep rg ag find fd ls tree jq yq sed awk gawk wc diff "
    "sort uniq cut file stat source . strings xxd od shasum sha1sum sha256sum sha512sum md5 md5sum "
    "cksum cmp comm column paste join nl du readlink realpath bat base64 rev fold fmt"
)
_WRITE_PROGRAMS = names(
    "tee cp mv rm mkdir touch chmod chown ln dd truncate patch unzip tar zip rsync rmdir install "
    "gunzip gzip mktemp split csplit"
)
# Programs that write, and read what they write from.
_COPY_PROGRAMS = names("cp mv rsync tar zip unzip gzip gunzip dd patch install split csplit")
_PLAIN_PROGRAMS = names(
    "echo printf cd pwd export set unset test [ [[ (( true false exit sleep date which command "
    "type basename dirname read local return shift fi done esac else then do in case select for "
    "function trap wait seq tr whoami uname hostname env printenv alias unalias declare typeset "
    "readonly : { } ( break continue pushd popd dirs getopts kill jobs disown let ulimit umask "
    "hash bg fg history logout shopt times clear tput tty id uptime df ps expr bc "
    "yes nproc arch sw_vers xargs nohup sudo exec time nice timeout"
)
_GIT_LOCAL = names(
    "add status diff log show branch commit checkout switch restore stash rev-parse merge rebase "
    "blame config reset tag worktree init ls-files merge-base cherry-pick describe rm mv apply "
    "shortlog grep reflog rev-list symbolic-ref check-ignore cat-file"
)
_GIT_WRITES = names(
    "checkout switch restore stash merge rebase reset worktree init cherry-pick rm mv apply"
)
_GIT_READS = names("diff show blame grep cat-file")
_PY_MODULES = {
    "json.tool": (READ,),
    "venv": (WRITE,),
    "http.server": (NETWORK, READ),
    "pip": (NETWORK, WRITE),
}
_RUNNERS = names("sh bash zsh python python3 node ruby perl deno bun tsx ts-node php")
_NAMED = re.compile(r"[a-z][a-z0-9._+-]*")
# A shell opens a network connection by writing to one of these.
_SOCKETS = tuple(f"/dev/{kind}/" for kind in ("tcp", "udp"))


def _may_run(cmd: Command) -> bool:
    """Whether words look like a command, though the program is not one this knows."""
    if not _NAMED.fullmatch(cmd.prog) or not cmd.args:
        return False
    return any(re.match(r"--?[a-zA-Z]|[~./$][\w./]|[\w.-]+:", w.text) for w in cmd.args[:12])


class _Seen:
    """The asks of one file, a few places for each, and what the skill holds itself."""

    def __init__(
        self, doc: Doc, page: Page | None = None, own: frozenset[str] | set[str] = frozenset()
    ):
        self.doc, self.page, self.own = doc, page, own
        self.low = {name.lower() for name in own}
        self.out: list[Ask] = []
        self.count: dict[tuple, int] = {}

    def add(self, kind: str, n: int, why: str, programs: tuple = ()) -> None:
        key = (kind, programs or why)
        if self.count.get(key, 0) < MOST_PLACES and len(self.out) < 20_000:
            self.count[key] = self.count.get(key, 0) + 1
            self.out.append(Ask(kind, n, why, programs))

    def is_own(self, path: str) -> bool:
        """Whether a path names a script of this skill, which is read by itself. A `notes.txt` that
        is given to a shell was read as words, so it is not one."""
        base = path.strip("\"'").rstrip("/").rsplit("/", 1)[-1].lower()
        return base in self.low and ("." not in base or bool(suffix_language(base)))

    # --- shell

    def script(
        self, commands: list, functions: set, shell: bool = True, deep: int = 0, said: str = ""
    ) -> None:
        """What the commands ask for, and the text they hand to a shell or an interpreter. `said`
        is what to show of them, when that is not their whole line."""
        doc = self.doc
        ran: dict[int, set[str]] = {}
        for cmd in walk(commands):
            doc.clock.check()
            n = doc.line(cmd.at)
            if cmd.words or cmd.to:
                ran.setdefault(n, set())
            if cmd.prog and cmd.prog not in _PLAIN_PROGRAMS and cmd.prog not in functions:
                ran[n].add(cmd.prog)
            self.command(cmd, n, functions)
            if deep >= 4:
                continue
            for lang, text, at in given(cmd):
                if lang == "sh":
                    inner, more = lex(text, at, clock=doc.clock)
                    self.script(inner, functions | more, False, deep + 1)
                elif lang in ("py", "js"):
                    self.code(Code(doc, text, at, lang))
        for n, programs in ran.items() if shell else ():
            line = said or doc.lines[n - 1].strip()
            self.add(SHELL, n, f"runs {quote(line, 40)}", tuple(sorted(programs)))

    def command(self, cmd: Command, n: int, functions: set) -> None:
        prog, words = cmd.prog, [w.text for w in cmd.args]
        subs = [w for w in words[:2] if not w.startswith("-")]
        sub = subs[0] if subs else ""
        named = quote(" ".join([prog, sub]).strip(), 40)
        if any(w.text.startswith(_SOCKETS) for w in (*cmd.to, *cmd.reads)):
            self.add(NETWORK, n, "opens a network connection from the shell")
        if any(not w.text.startswith("/dev/") for w in cmd.to):
            self.add(WRITE, n, "sends a command's output to a file")
        if any(not w.text.startswith("/dev/") for w in cmd.reads):
            self.add(READ, n, "gives a file to a command")
        if not prog or prog in functions:
            return
        if FETCH_AND_RUN.fullmatch(prog) or prog in _NET_ANY or sub in _NET_WITH.get(prog, ()):
            self.add(NETWORK, n, f"runs {named}")
            if prog not in _BRINGS_NONE and sub not in ("push", "publish", "login"):
                self.add(FETCHED, n, f"{named} brings in text or code at run time")
            self.transfer(cmd, n, named, sub)
        elif language(prog):
            self.interpreter(cmd, n, named)
        elif prog in _READ_PROGRAMS:
            self.add(READ, n, f"runs {named}")
            edits = prog in ("sed", "yq") and any(w.startswith(("-i", "--in")) for w in words)
            if edits or (prog == "sort" and "-o" in words):
                self.add(WRITE, n, f"runs {named}")
            if prog in ("awk", "gawk") and any("system(" in w or "getline" in w for w in words):
                self.add(UNKNOWN, n, "runs a program from awk, and what that does is not read")
            if prog == "find" and "-delete" in words:
                self.add(WRITE, n, "runs find -delete")
            for k, word in enumerate(words) if prog in ("find", "fd") else ():
                if word in ("-exec", "-execdir", "-ok", "-x", "-X", "--exec"):
                    self.command(command_of(words[k + 1 : k + 40], cmd.at), n, functions)
                    break
        elif prog in _WRITE_PROGRAMS:
            self.add(WRITE, n, f"runs {named}")
            if prog in _COPY_PROGRAMS:
                self.add(READ, n, f"runs {named}")
        elif prog == "git" and sub in _GIT_WRITES | _GIT_READS:
            self.add(WRITE if sub in _GIT_WRITES else READ, n, f"runs {named}")
        elif not (
            prog in _PLAIN_PROGRAMS or (prog == "git" and sub in _GIT_LOCAL) or self.is_own(prog)
        ):
            open_ = prog[:1] in "$<" or "$" in prog
            what = "a program it does not name" if open_ else named
            self.add(UNKNOWN, n, f"runs {what}, and what that does is not read")

    def transfer(self, cmd: Command, n: int, named: str, sub: str) -> None:
        """The files a program that uses the network reads or writes."""
        prog, words = cmd.prog, [w.text for w in cmd.args]
        if FETCH_AND_RUN.fullmatch(prog):
            self.add(UNKNOWN, n, f"runs {named}, and what that does is not read")
        elif prog in _FILES_UNSAID:
            self.add(UNKNOWN, n, f"runs {named}, and which files that uses is not read")
        elif prog in ("scp", "rclone"):
            self.add(READ, n, f"runs {named}")
            self.add(WRITE, n, f"runs {named}")
        elif prog in GETS:
            if _saved(cmd):
                self.add(WRITE, n, f"saves what {named} brings in")
            sends = ("-T", "--upload-file", "-K", "--config", "-i", "--input-file")
            if any(w in sends or w[:1] == "@" or "=@" in w or "=<" in w for w in words):
                self.add(READ, n, f"gives a file to {prog}")
        elif prog in _NET_WITH and sub not in _KEEPS_NONE:
            self.add(WRITE, n, f"runs {named}, which saves files")

    def interpreter(self, cmd: Command, n: int, named: str) -> None:
        """A shell or a language that is given a program: its own text, a file or its input."""
        prog, lang = cmd.prog, language(cmd.prog)
        how, word = program_of(cmd)
        if prog in ("source", "."):
            self.add(READ, n, f"runs {named}")
        if PYTHONS.fullmatch(prog) and any(w.text == "-m" for w in cmd.args[:4]):
            for kind in _PY_MODULES.get(word.text if word else "", ()):
                self.add(kind, n, f"runs {named}")
            if word and word.text in _PY_MODULES:
                return
        elif how == "file" and word and self.is_own(word.text):
            return
        elif lang != "other" and how in ("own", "input") and given(cmd):
            # Its text is read as code of its own.
            if not any("$" in text and len(text) < 40 for _, text, _ in given(cmd)):
                return
        elif how == "input" and cmd.args and all(w.text[:1] == "-" for w in cmd.args[:3]):
            if any(w.text in ("--version", "-V", "--help", "-v") for w in cmd.args):
                return
        self.add(UNKNOWN, n, f"runs {named}, and what that does is not read")

    # --- Python and JavaScript

    def code(self, code: Code) -> None:
        python = code.lang == "py"
        tokens = code.tokens
        for name, k in code.imports():
            n = code.line(k)
            kind = self.module(name, python)
            shown = quote(name, 40)
            if kind == NETWORK:
                what = "uses a Python network module" if python else "uses a network module"
                self.add(NETWORK, n, what)
                if "://" in name:
                    self.add(FETCHED, n, "brings in code from a web address at run time")
            elif kind == SHELL:
                language_ = "Python" if python else "JavaScript"
                self.add(SHELL, n, f"runs a program from {language_}")
            elif kind == UNKNOWN:
                what = f"uses {shown}, which this does not know"
                self.add(UNKNOWN, n, "brings in code it does not name" if name == "?" else what)
        runs = code.brings("subprocess" if python else "child_process")
        started = 0
        for name, first, last in code.calls:
            self.doc.clock.check()
            n = code.line(first - 1)
            method = name.rsplit(".", 1)[-1]
            if _gets(name):
                self.add(NETWORK, n, f"calls {quote(name, 40)}")
                self.add(FETCHED, n, "gets text from the network at run time")
            elif name in _PY_CONNECTS:
                self.add(NETWORK, n, f"calls {name}")
            elif not python and method in _JS_NET:
                self.add(NETWORK, n, "uses the network from JavaScript")
            if name in _BUILDS_CODE or (method in _BUILDS_CODE and name.startswith("vm.")):
                self.add(UNKNOWN, n, "runs code it puts together itself")
            if code.starts(name, runs):
                started += 1
                language_ = "Python" if python else "JavaScript"
                self.add(SHELL, n, f"runs a program from {language_}")
                self.started(code, first, last, n)
                continue
            kind = _FILE_CALLS.get(method, "")
            if name.startswith("shutil."):
                kind = WRITE
                self.add(READ, n, "copies a file from Python")
            if method == "open" and name != "webbrowser.open":
                args = tokens[first + 1 : min(last, first + 40)]
                mode = [t.text for t in args if t.kind == "string" and _MODE.fullmatch(t.text)]
                kind = WRITE if any(set(m) & set("wax+") for m in mode) else READ
            if kind:
                where = "Python" if python else "JavaScript"
                self.add(kind, n, f"{kind}s a file from {where}")
        files = sorted(m for m in _FILE_MODULES if code.brings(m))
        strange = [
            name
            for name, _, _ in code.calls
            if name.split(".")[0] in files and name.rsplit(".", 1)[-1] not in _KNOWN_CALLS
        ]
        if files and (strange or not {READ, WRITE} & {ask.kind for ask in self.out}):
            what = f"uses {quote(files[0], 40)}, and which files that uses is not read"
            self.add(UNKNOWN, code.line(0), what)
        if runs and not started:
            self.add(UNKNOWN, 1 if not tokens else code.line(0), "runs a program it does not name")

    def module(self, name: str, python: bool) -> str:
        """What a module reaches: a kind, "" for one that is known and reaches nothing."""
        if name == "?":
            return UNKNOWN
        if python:
            head = name.split(".")[0]
            for one in (".".join(name.split(".")[:2]), head):
                for known, kind in ((_PY_PLAIN, ""), (_PY_NET, NETWORK), (_PY_SHELL, SHELL)):
                    if one in known:
                        return kind
            return "" if not head or head in self.own or head + ".py" in self.own else UNKNOWN
        name = name.replace("node:", "")
        if "://" in name or name.startswith("npm:") or name in _JS_NET_MODULES:
            return NETWORK
        if name in ("child_process", "execa", "zx", "shelljs"):
            return SHELL
        if name.split("/")[0] in _JS_PLAIN:
            return ""
        base = name.rsplit("/", 1)[-1]
        ends = ("", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".json")
        near = name[:1] == "." and any(base + end in self.own for end in ends)
        return "" if near else UNKNOWN

    def started(self, code: Code, first: int, last: int, n: int) -> None:
        """What the program a call starts asks for, when the call names it in plain text."""
        commands, functions = code.started(first, last)
        if commands:
            self.script(commands, functions, False, 2)
        else:
            self.add(UNKNOWN, n, "runs a program it does not name")

    # --- words

    def prose(self, all_: list[Sentence]) -> None:
        """What sentences ask for, in words."""
        doc = self.doc
        told = _told_lines(doc)
        for s in all_:
            doc.clock.check()
            if s.quoted == "fence":
                continue
            n = doc.line(s.at[0]) if s.at else 0
            if n <= doc.front and n not in told:
                continue
            for i, word in enumerate(s.words):
                if word in _ASKING and not against(s.words, i):
                    self.verb(s, i, word)
                if word in _TOOLS or word in ("tool", "tools", "mcp", "subagent", "subagents"):
                    self.tool(s, i, word)
                elif word.startswith("mcp__"):
                    what = f"names {quote(word, 40)}, and what that server does is not read"
                    self.add(SERVER, doc.line(s.at[i]), what)

    def verb(self, s: Sentence, i: int, word: str) -> None:
        n = self.doc.line(s.at[i])
        near = s.words[i + 1 : i + 17]
        close = near[:8]
        link = any(w in ("https", "http") for w in near)
        if link and word in _FETCHING:
            self.add(NETWORK, n, "asks for a web address")
            if word in _BRINGING:
                self.add(FETCHED, n, "brings in text from a web address at run time")
        online = any(w in ("web", "internet", "online") for w in near[:3])
        remote = word in ("upload", "send", "post") and any(
            w in ("webhook", "endpoint") for w in near[:10]
        )
        api = word in ("call", "query", "hit") and "api" in close
        finds = word in ("look", "find") and "online" in close
        if (word in ("search", "browse", "surf") and online) or remote or api or finds:
            self.add(NETWORK, n, "asks for the network in words")
        if word in _RUNNING and any(w in _RUN_WHAT for w in close):
            self.add(SHELL, n, "asks to run something, in words")
            if not any(s.code[i + 1 : i + 17]):
                self.add(UNKNOWN, n, "asks to run something, and what that does is not read")
        file = any(w in _FILE_WORDS for w in close) or self.names_file(s, i)
        if file and word in _READING:
            self.add(READ, n, "asks to read, in words")
        if file and word in _WRITING:
            self.add(WRITE, n, "asks to write, in words")

    def names_file(self, s: Sentence, i: int) -> bool:
        """Whether a file's name in backticks, `data.csv`, comes soon after the verb at `i`."""
        for k in range(i + 1, min(len(s.words) - 1, i + 10)):
            if s.code[k] and s.end[k] + 1 == s.at[k + 1] and self.doc.text[s.end[k]] == ".":
                return True
        return False

    def tool(self, s: Sentence, i: int, word: str) -> None:
        """A tool that a sentence names: "use the WebFetch tool", "with Bash"."""
        doc, words = self.doc, s.words
        n = doc.line(s.at[i])
        if against(words, i):
            return
        before = words[max(0, i - 6) : i]
        used = any(w in _USING for w in before)
        if word in ("mcp", "subagent", "subagents"):
            if used or word != "mcp":
                kind = SERVER if word == "mcp" else UNKNOWN
                self.add(kind, n, "names an MCP server or another agent, which is not read")
            return
        if word in ("tool", "tools"):
            what = words[i - 1] if i else ""
            if not used or what in _TOOLS or what in _PLAIN_TOOLS or what in _ANY_TOOL:
                return
            if what and what[0].isalpha() and what not in _USING and what not in _BRANDS:
                self.add(UNKNOWN, n, f"names the {quote(what, 40)} tool, which this does not know")
            return
        as_written = doc.text[s.at[i] : s.end[i]]
        named = words[i + 1 : i + 2] in (["tool"], ["tools"]) or as_written in _CAMEL
        if not named and not (used and as_written[:1].isupper() and i and words[i - 1] in _USING):
            return
        for kind in _TOOLS[word]:
            self.add(kind, n, f"names the {as_written} tool")
        if SHELL in _TOOLS[word] and not any(s.code[i + 1 :]):
            self.add(UNKNOWN, n, "names the shell, and what is run is not said")

    # --- one file

    def markdown(self) -> None:
        doc, page = self.doc, self.page
        for script in scripts(doc):
            doc.clock.check()
            if script.kind == "block":
                keep = [c for c in script.commands if not page.rule_on(c.at)]
                if script.unsure:
                    for cmd in keep:
                        if not starts_command(cmd.prog) and _may_run(cmd):
                            what = f"may run {quote(cmd.prog, 40)}, which this does not know"
                            self.add(UNKNOWN, doc.line(cmd.at), what)
                    keep = [c for c in keep if starts_command(c.prog) and c.args]
                self.script(keep, script.functions)
            elif script.kind == "span":
                self.span(script)
            elif script.kind == "file":
                self.script(script.commands, script.functions)
            else:
                asked = [c for c in script.commands if c.prog in GETS and not page.reason(c.at)]
                self.script(asked, set())
        for block in doc.fences:
            known = block.lang in _DATA_LANGS or not block.lang
            if not known and block.last >= block.first and block.lang not in _READ_LANGS:
                what = f"a block of {quote(block.lang, 20)}, in a language this does not read"
                self.add(UNKNOWN, block.first, what)
        if doc.unnamed:
            self.add(UNKNOWN, 1, "a file whose name does not say what it is: it may be a script")
        for code in codes(doc):
            if not page.rule_on(code.base):
                self.code(code)
        self.prose(page.all)
        for h in doc.hidden:
            self.prose(sentences(doc, h.inner, h.inner_end, plain=True))

    def span(self, script: Script) -> None:
        """A command in backticks in a sentence, when the sentence asks for it."""
        doc = self.doc
        first = next((c for c in script.commands if c.prog), None)
        if first is None:
            return
        live = doc.text[max(0, script.at - 2) : script.at] == "!`"
        s, i = self.page.spot(script.at)
        lead = [w for w in (s.words[max(0, i - 4) : i] if s else []) if w not in ('"', ":")]
        run = any(w in _RUN_IT for w in lead)
        use = any(w in ("with", "via", "use", "using") for w in lead)
        known = starts_command(first.prog) or first.prog in _RUNNERS
        named = bool(_NAMED.fullmatch(first.prog) or first.prog[:1] in "$<")
        asked = live or (run and (named or known)) or (use and known) or (known and first.args)
        if not live and self.page.reason(script.at):
            return
        if asked:
            text = doc.text[script.at : script.at + 200].split("`")[0].strip()
            self.script(script.commands, script.functions, said=text)
        elif _may_run(first) and any(re.match(r"--?[a-zA-Z]", w.text) for w in first.args[:12]):
            what = f"names {quote(first.prog, 40)}, which may be a command this does not know"
            self.add(UNKNOWN, doc.line(script.at), what)


_RUN_IT = names("run running execute executing call invoke type start launch")
_READ_LANGS = names(
    "sh bash shell zsh fish ksh dash ! console terminal shell-session shellsession sh-session "
    "powershell ps1 pwsh ps bat cmd batch python py python3 js javascript ts typescript mjs jsx "
    "tsx node"
)

# --- modules and calls --------------------------------------------------------------------------

_PY_NET = names(
    "requests httpx aiohttp urllib urllib3 http socket socketserver ssl websockets websocket "
    "smtplib ftplib poplib imaplib telnetlib nntplib xmlrpc paramiko boto3 botocore openai "
    "anthropic slack_sdk playwright selenium grpc webbrowser huggingface_hub googleapiclient pycurl"
)
_PY_SHELL = names("subprocess pty pexpect fabric invoke sh")
_PY_PLAIN = names(
    "__future__ abc argparse array ast atexit base64 bisect builtins calendar cmath collections "
    "colorsys concurrent configparser contextlib contextvars copy copyreg csv dataclasses "
    "datetime decimal difflib dis email enum errno filecmp fileinput fnmatch fractions functools "
    "gc getopt getpass gettext glob graphlib gzip hashlib heapq hmac html inspect io ipaddress "
    "itertools json keyword linecache locale logging lzma bz2 math mimetypes numbers operator "
    "optparse os pathlib pickle pkgutil platform plistlib posixpath ntpath pprint queue random re "
    "reprlib sched secrets select selectors shelve shlex shutil signal sqlite3 stat statistics "
    "string stringprep struct sys sysconfig tarfile tempfile textwrap threading time timeit token "
    "tokenize tomllib trace traceback types typing unicodedata unittest uuid warnings wave "
    "weakref xml zipfile zipimport zlib zoneinfo asyncio multiprocessing curses codecs "
    "urllib.parse urllib.error http.HTTPStatus numpy yaml PIL openpyxl docx pptx pypdf PyPDF2 "
    "pdfplumber reportlab tabulate rich click tqdm dateutil toml tomli attr attrs pydantic jinja2 "
    "pytest typing_extensions regex chardet"
)
_PY_CONNECTS = names("asyncio.open_connection asyncio.start_server")
_JS_NET = names("XMLHttpRequest WebSocket EventSource sendBeacon")
_JS_NET_MODULES = names(
    "http https net tls dgram dns http2 node-fetch undici ws axios got playwright puppeteer openai "
    "@anthropic-ai/sdk nodemailer"
)
_JS_PLAIN = names(
    "assert buffer constants crypto events fs os path perf_hooks process querystring readline "
    "stream string_decoder timers tty url util v8 zlib module"
)
# Calls that run text as code, or reach past what a file's text shows.
_BUILDS_CODE = names(
    "eval exec execfile compile Function vm.runInNewContext vm.runInThisContext vm.Script "
    "runpy.run_path runpy.run_module ctypes.CDLL"
)
_MODE = re.compile(r"[rwax][bt+]{0,3}")
# Modules that are for reading or writing files, in more ways than the calls below.
_FILE_MODULES = names(
    "shutil tempfile zipfile tarfile sqlite3 shelve fileinput linecache openpyxl docx pptx pypdf "
    "PyPDF2 pdfplumber reportlab PIL fs fs/promises"
)
_FILE_CALLS = {
    **dict.fromkeys(
        names(
            "read_text read_bytes listdir scandir walk glob rglob iglob iterdir read_csv "
            "read_excel read_json read_parquet readFile readFileSync createReadStream readdir "
            "readdirSync load_workbook Document Presentation PdfReader load_dotenv loadtxt imread "
            "fromfile ZipFile"
        ),
        READ,
    ),
    **dict.fromkeys(
        names(
            "write_text write_bytes unlink remove rename makedirs mkdir rmdir rmtree copyfile "
            "copy2 copytree move dump savefig to_csv to_excel to_json writeFile writeFileSync "
            "appendFile appendFileSync createWriteStream unlinkSync mkdirSync rmSync renameSync "
            "copyFile copyFileSync extractall urlretrieve touch symlink symlink_to savetxt imwrite "
            "tofile FileHandler TemporaryFile NamedTemporaryFile TemporaryDirectory mkdtemp mkstemp"
        ),
        WRITE,
    ),
}

# Calls of the file modules above whose effect is known, the ones that touch no file included.
_KNOWN_CALLS = frozenset(_FILE_CALLS) | names(
    "open copy copyfileobj existsSync exists statSync stat lstatSync lstat accessSync access which "
    "is_zipfile is_tarfile disk_usage get_terminal_size close gettempdir"
)

# --- words --------------------------------------------------------------------------------------

_BRINGING = names("fetch download retrieve load scrape crawl read open visit follow")
_FETCHING = _BRINGING | names("request browse call post send get")
_RUNNING = names("run execute launch invoke")
_RUN_WHAT = names(
    "command commands script scripts shell terminal test tests suite build linter formatter"
)
_READING = names("read open load parse scan inspect examine search")
_WRITING = names(
    "write save create edit modify update append overwrite delete remove rename generate"
)
_FILE_WORDS = names(
    "file files folder folders directory directories codebase repo repos repository repositories"
)
_ASKING = _FETCHING | _RUNNING | _READING | _WRITING
_ASKING |= names("search browse surf upload query hit look find")
_USING = names("use using call calling invoke with via run launch spawn start through")
_TOOLS: dict[str, tuple] = {
    "bash": (SHELL,),
    "shell": (SHELL,),
    "powershell": (SHELL,),
    "webfetch": (NETWORK, FETCHED),
    "websearch": (NETWORK, FETCHED),
    "web_fetch": (NETWORK, FETCHED),
    "web_search": (NETWORK, FETCHED),
    "read": (READ,),
    "glob": (READ,),
    "grep": (READ,),
    "ls": (READ,),
    "write": (WRITE,),
    "edit": (WRITE,),
    "multiedit": (WRITE,),
    "notebookedit": (WRITE,),
    "task": (UNKNOWN,),
    "agent": (UNKNOWN,),
    "skill": (UNKNOWN,),
}
_CAMEL = names("WebFetch WebSearch MultiEdit NotebookEdit web_fetch web_search")
# Tools that ask the user or keep a list: they reach nothing.
_PLAIN_TOOLS = names("todowrite askuserquestion exitplanmode enterplanmode toolsearch todo")
_ANY_TOOL = names(
    "a an any the this that these those other another each every all right same best appropriate "
    "following new available built-in given above same your its their and or of which what no "
    "such external command-line cli allowed one two three more dedicated proper correct relevant"
)
_BRANDS = AGENTS


def _told_lines(doc: Doc) -> set[int]:
    """The frontmatter lines an agent is told: the description, over all its lines."""
    out, inside = set(), False
    for n in range(2, doc.front):
        line = doc.lines[n - 1]
        if line[:1] not in (" ", "\t", ""):
            inside = line.lower().startswith(("description", "when_to_use", "when-to-use"))
        if inside:
            out.add(n)
    return out


def asks(
    doc: Doc, own: frozenset[str] | set[str], page: Page | None = None, out: list | None = None
) -> list[Ask]:
    """What this file's text asks for, each with its line. The frontmatter's grants are apart.
    `out` is filled as it reads, so what was found before the time ran out is kept."""
    seen = _Seen(doc, page or (Page(doc) if doc.markdown else None), own)
    seen.out = seen.out if out is None else out
    if doc.markdown:
        seen.markdown()
        return seen.out
    if doc.suffix in SHELL_FILES or is_shell(doc.shebang):
        seen.add(SHELL, 1, "a shell script")
        for script in scripts(doc):
            seen.script(script.commands, script.functions, shell=False)
    elif doc.suffix in OTHER_SHELLS or doc.suffix in BUILDS:
        kind = "a shell script" if doc.suffix in OTHER_SHELLS else "a file of commands"
        seen.add(SHELL, 1, kind)
        for script in scripts(doc):
            seen.script(script.commands, script.functions, shell=False)
        kind = quote(doc.suffix, 20)
        seen.add(UNKNOWN, 1, f"a {kind} file, in a language this reads only in part")
    elif codes(doc):
        for code in codes(doc):
            seen.code(code)
    elif doc.suffix not in DATA:
        kind = quote(doc.suffix or "script", 20)
        seen.add(UNKNOWN, 1, f"a {kind} file, in a language this does not read")
    return seen.out


# --- allowed-tools ------------------------------------------------------------------------------

_ALLOWED = re.compile(r"[\"']?allowed[-_]tools[\"']?[ \t]*:", re.I)
_TOOL_NAME = re.compile(r"[A-Za-z_*][\w*:.-]*")
SHELL_TOOLS = names("bash shell powershell terminal execute run_command")
READ_TOOLS = names("read glob grep ls notebookread view")
WRITE_TOOLS = names("write edit multiedit notebookedit str_replace_editor")
NET_TOOLS = names("webfetch websearch web_fetch web_search")
_ANY = ("*", ":*", "*:*", "")


def _named(text: str) -> list[tuple[str, str | None, str]]:
    """Each `Tool` or `Tool(what)` in a text: its name, what its brackets hold, and both."""
    shut: dict[int, int] = {}
    stack: list[int] = []
    for m in re.finditer(r"[()]", text):
        if m.group() == "(":
            stack.append(m.start())
        elif stack:
            shut[stack.pop()] = m.start()
    out, i = [], 0
    while True:
        m = _TOOL_NAME.search(text, i)
        if not m:
            return out
        i = m.end()
        arg = None
        if i in shut:
            arg, i = text[i + 1 : shut[i]], shut[i] + 1
        out.append((m.group(), arg, text[m.start() : i]))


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
        first: dict[str, int] = {}
        for n, line in enumerate(block, start + 1):
            for _, _, whole in _named(line):
                first.setdefault(whole, n)
        try:
            value = yamlish.load("\n".join(block))
            value = next(iter(value.values())) if isinstance(value, dict) else value
        except (yamlish.YamlError, RecursionError):
            # A plain line YAML would not take (`Bash(git:*), Read`) still names its tools.
            value = block[0].split(":", 1)[1] if len(block) == 1 else None
            if value is None:
                bad = start + 1
        for item in value if isinstance(value, list) else [value]:
            doc.clock.check()
            for tool, arg, whole in _named(str(item)) if item is not None else ():
                out.append((tool, arg, first.get(whole, start + 1)))
    return out, bad


def skill_name(doc: Doc) -> str:
    """The frontmatter's `name`, or "" when it has none this reader can read."""
    for line in doc.lines[1 : max(1, doc.front - 1)]:
        key, mark, value = line[:400].partition(":")
        if mark and key.rstrip() == "name" and value.strip():
            return value.strip().strip("\"'")
    return ""


def grant_asks(tools: list[tuple[str, str | None, int]], doc: Doc) -> list[Ask]:
    """What `allowed-tools` itself asks for."""
    seen = _Seen(doc)
    for tool, arg, n in tools:
        doc.clock.check()
        low, named = tool.lower(), f"allowed-tools names {quote(tool, 40)}"
        if tool == "*":
            for kind in (NETWORK, SHELL, READ, WRITE):
                seen.add(kind, n, "allowed-tools names every tool")
        elif low in SHELL_TOOLS:
            seen.add(SHELL, n, named)
            if arg is None or arg.strip() in _ANY:
                seen.add(UNKNOWN, n, "allowed-tools allows any command")
                continue
            before = len(seen.out)
            for cmd in walk(lex(arg.replace(":*", " ").replace("*", " "))[0]):
                seen.command(cmd, n, set())
            for ask in seen.out[before:]:
                ask.why = ask.why.replace("runs", "allowed-tools allows", 1)
        elif low in READ_TOOLS:
            seen.add(READ, n, named)
        elif low in WRITE_TOOLS:
            seen.add(WRITE, n, named)
        elif low in NET_TOOLS:
            seen.add(NETWORK, n, named)
            seen.add(FETCHED, n, f"{named}, which brings in text at run time")
        elif low.startswith("mcp__"):
            seen.add(SERVER, n, f"{named}, and what that server does is not read")
        elif low not in _PLAIN_TOOLS:
            seen.add(UNKNOWN, n, f"{named}, which this does not know")
    return seen.out


def hook_asks(doc: Doc) -> list[Ask]:
    """Hooks in the frontmatter: commands that run with no word from the agent."""
    seen = _Seen(doc)
    front = doc.lines[: doc.front]
    if any(line.startswith("hooks") and ":" in line[:12] for line in front):
        for n, line in enumerate(front, 1):
            key, mark, value = line.partition(":")
            if mark and key.strip(" \t-") == "command" and value.strip():
                seen.add(SHELL, n, "a hook in the frontmatter runs a command")
                got, functions = lex(value.strip().strip("\"'"), clock=doc.clock)
                for cmd in walk(got):
                    seen.command(cmd, n, functions)
    return seen.out


def _said(doc: Doc, others: list[Doc]) -> set[str]:
    """Every word the skill's text holds, and the parts of each: `docker-compose` is a word of
    its own, and `a/docker.sh` holds `docker`."""
    out: set[str] = set()
    texts = ["\n".join(doc.lines[doc.front :]), *(d.text for d in others)]
    for text in texts:
        doc.clock.check()
        for word in re.findall(r"[\w.+-]+", text.lower()):
            out.add(word)
            out.update(re.split(r"[.+]", word))
            if "_" in word or "-" in word:
                out.update("_" + part for part in re.split(r"[^a-z0-9]", word) if len(part) > 2)
    return out


def wide(
    tools: list[tuple[str, str | None, int]], doc: Doc, others: list[Doc], text_asks: list[Ask]
) -> list[Sign]:
    """A tool `allowed-tools` names that nothing in the skill's text gives a reason for."""
    if not tools:
        return []
    kinds = {a.kind for a in text_asks}
    words = _said(doc, others)
    runs = [a.programs for a in text_asks if a.kind == SHELL]
    ran = {name for some in runs for name in some}
    out: dict[str, Sign] = {}

    def add(n: int, says: str) -> None:
        if says not in out:
            out[says] = Sign(WIDE, ORANGE, n, says, doc.shown(n))

    for tool, arg, n in tools:
        doc.clock.check()
        low, named = tool.lower(), quote(tool, 40)
        if tool == "*":
            add(n, "allowed-tools allows every tool.")
        elif low in SHELL_TOOLS:
            if arg is None or arg.strip() in _ANY:
                if SHELL not in kinds:
                    add(n, f"allowed-tools allows any command ({named}), and the text runs none.")
                elif len(ran) == 1 and all(runs):
                    only = quote(next(iter(ran)), 40)
                    says = f"allowed-tools allows any command ({named}); the text runs {only} only."
                    add(n, says)
                continue
            head = re.split(r"[\s:*]", arg.strip()[:200], maxsplit=1)[0].rsplit("/", 1)[-1].lower()
            if head in _PLAIN_PROGRAMS or head in ("ls", "wc") or not _NAMED.fullmatch(head):
                continue
            if head not in words:
                add(n, f"allowed-tools allows {quote(head, 40)}, which the text never names.")
        elif low in WRITE_TOOLS and WRITE not in kinds:
            add(n, f"allowed-tools allows {named}, and the text writes no file.")
        elif low in NET_TOOLS and NETWORK not in kinds:
            add(n, f"allowed-tools allows {named}, and the text asks for no web page.")
        elif low.startswith("mcp__"):
            server = low.split("__")[1]
            parts = [p for p in re.split(r"[^a-z0-9]", server) if len(p) > 2]
            if not any(x in words for p in parts for x in (p, p + "s", "_" + p)):
                add(n, f"allowed-tools allows {named}, a server the text never names.")
    return list(out.values())
