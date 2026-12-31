"""What a skill file asks for (the network, the shell, files), and what its `allowed-tools` allows.

A place that asks for a thing is a yes. All else that is run, or that is code, is an `UNKNOWN`: what
it does is not read, so the audit then says "cannot tell". The tables here only ever show a yes.
"""

from __future__ import annotations

import os
import re
from bisect import bisect_right
from dataclasses import dataclass

from evals_plus_plus.skillcode import JS_LANGS, PY_LANGS, PYTHON, SCRIPT, Code, codes
from evals_plus_plus.skillshell import (
    FETCH_AND_RUN,
    GETS,
    OTHER_SHELLS,
    POWER_LANGS,
    PYTHONS,
    SESSIONS,
    SHELL_FILES,
    SHELL_LANGS,
    SOCKETS,
    TEXT_LANGS,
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
    walk,
)
from evals_plus_plus.skillsigns import WIDE, Page, Sign, _gets, _saved
from evals_plus_plus.skilltext import (
    DATA,
    MARKDOWN,
    ORANGE,
    Doc,
    Sentence,
    names,
    quote,
    sentences,
)

NETWORK, SHELL, READ, WRITE = "network", "shell", "read", "write"
# Text or code that comes in at run time, and a thing whose effect is not read.
FETCHED, UNKNOWN = "fetched", "unknown"

# Endings that say a file is text, though what it holds is not parsed here.
_TEXT_ENDS = DATA | names(
    ".cfg .conf .css .dtd .env .gitattributes .htm .html .ini .json .json5 .jsonc .jsonl .lock "
    ".rng .scss .srt .svg .toml .vtt .xml .xhtml .xsd .xsl .yaml .yml .ipynb"
)
# Blocks of code in Markdown that are read as words.
_WORD_LANGS = TEXT_LANGS | names("md markdown csv tsv")
_READ_LANGS = SHELL_LANGS | SESSIONS | POWER_LANGS | PY_LANGS | JS_LANGS | _WORD_LANGS
# A few places show a thing asked for: more would only take time.
MOST_PLACES = 5


def is_text(name: str) -> bool:
    """Whether a file's name says it is text this reads, whatever bytes it holds."""
    kind = os.path.splitext(name.lower())[1]
    return kind in MARKDOWN - {""} | SHELL_FILES | OTHER_SHELLS | PYTHON | SCRIPT | _TEXT_ENDS


@dataclass
class Ask:
    """One place that asks for something: `kind` is one of the names at the top."""

    kind: str
    line: int
    why: str
    # The programs a command line starts, its shell built-ins left out.
    programs: tuple = ()
    # False when the place only may ask for it: a doubt, not a yes.
    sure: bool = True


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
# Words after which such a program brings nothing in.
_BRINGS_NONE = names("publish push login view outdated ls-remote index audit s_client")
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
# Parts of the shell itself. "The text runs git only" leaves them out.
_BUILT_IN = names(
    "echo printf cd pwd export set unset test [ [[ (( true false exit local return read shift if "
    "then elif else fi for while until do done case esac in select function trap wait source . : "
    "{ } ( alias declare typeset readonly break continue eval exec command type let"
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


class _Seen:
    """The asks of one file, a few places for each."""

    def __init__(self, doc: Doc, page: Page | None = None):
        self.doc, self.page = doc, page
        self.out: list[Ask] = []
        self.count: dict[tuple, int] = {}

    def add(self, kind: str, n: int, why: str, programs: tuple = (), sure: bool = True) -> None:
        key = (kind, programs or why, sure)
        if self.count.get(key, 0) < MOST_PLACES and len(self.out) < 20_000:
            self.count[key] = self.count.get(key, 0) + 1
            self.out.append(Ask(kind, n, why, programs, sure))

    def may(self, n: int, why: str, *kinds: str) -> None:
        for kind in kinds:
            self.add(kind, n, why, sure=False)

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
            if cmd.prog and cmd.prog not in _BUILT_IN and cmd.prog not in functions:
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
        if any(w.text.startswith(SOCKETS) for w in (*cmd.to, *cmd.reads)):
            self.add(NETWORK, n, "opens a network connection from the shell")
        if any(not w.text.startswith("/dev/") and w.text != ">()" for w in cmd.to):
            self.add(WRITE, n, "sends a command's output to a file")
        if any(not w.text.startswith("/dev/") and w.text != "<()" for w in cmd.reads):
            self.add(READ, n, "gives a file to a command")
        if not prog or prog in functions:
            return
        open_ = "$" in prog or prog[:1] == "<"
        what = "a program it does not name" if open_ else named
        self.add(UNKNOWN, n, f"runs {what}, and what a program does is not read")
        if FETCH_AND_RUN.fullmatch(prog) or prog in _NET_ANY or sub in _NET_WITH.get(prog, ()):
            self.add(NETWORK, n, f"runs {named}")
            brings = FETCH_AND_RUN.fullmatch(prog) or prog in GETS or prog in ("gh", *_NET_WITH)
            if brings and sub not in _BRINGS_NONE:
                self.add(FETCHED, n, f"{named} brings in text or code at run time")
            self.transfer(cmd, n, named, sub)
        elif language(prog):
            self.interpreter(cmd, n, named)
        elif prog in _READ_PROGRAMS:
            self.add(READ, n, f"runs {named}")
            edits = prog in ("sed", "yq") and any(w.startswith(("-i", "--in")) for w in words)
            if (
                edits
                or (prog == "sort" and "-o" in words)
                or (prog == "find" and "-delete" in words)
            ):
                self.add(WRITE, n, f"runs {named}")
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

    def transfer(self, cmd: Command, n: int, named: str, sub: str) -> None:
        """The files a program that uses the network reads or writes."""
        prog, words = cmd.prog, [w.text for w in cmd.args]
        if prog in ("scp", "rclone"):
            self.add(READ, n, f"runs {named}")
            self.add(WRITE, n, f"runs {named}")
        elif prog in GETS:
            if _saved(cmd):
                self.add(WRITE, n, f"saves what {named} brings in")
            sends = ("-T", "--upload-file", "-K", "--config", "-i", "--input-file")
            if any(w in sends or w[:1] == "@" or "=@" in w or "=<" in w for w in words):
                self.add(READ, n, f"gives a file to {prog}")
        elif prog in _NET_WITH and sub not in _BRINGS_NONE:
            self.add(WRITE, n, f"runs {named}, which saves files")

    def interpreter(self, cmd: Command, n: int, named: str) -> None:
        """A shell or a language that is given a program: its own text, a file or its input."""
        how, word = program_of(cmd)
        if cmd.prog in ("source", ".") or (how == "file" and word and "://" not in word.text):
            self.add(READ, n, f"runs {named}")
        elif how == "file" and word:
            self.add(NETWORK, n, f"runs {named}")
            self.add(FETCHED, n, f"{named} brings in text or code at run time")
        if PYTHONS.fullmatch(cmd.prog) and any(w.text == "-m" for w in cmd.args[:4]):
            for kind in _PY_MODULES.get(word.text if word else "", ()):
                self.add(kind, n, f"runs {named}")

    # --- Python and JavaScript

    def code(self, code: Code) -> None:
        python = code.lang == "py"
        tokens = code.tokens
        if not tokens:
            return
        where = "Python" if python else "JavaScript"
        self.add(UNKNOWN, code.line(0), f"holds {where}, and what code does is read only in part")
        for name, k in code.imports:
            n, kind = code.line(k), _module(name, python)
            if kind == NETWORK:
                self.add(NETWORK, n, f"uses a {where} network module")
                if "://" in name:
                    self.add(FETCHED, n, "brings in code from a web address at run time")
            elif kind == SHELL:
                self.add(SHELL, n, f"runs a program from {where}")
        for name, first, last in code.calls:
            self.doc.clock.check()
            n = code.line(first - 1)
            method = name.rsplit(".", 1)[-1]
            if _gets(name):
                self.add(NETWORK, n, f"calls {quote(name, 40)}")
                self.add(FETCHED, n, "gets text from the network at run time")
            elif name in _CONNECTS or (not python and method in _JS_NET):
                self.add(NETWORK, n, f"calls {quote(name, 40)}")
            if code.starts(name):
                self.add(SHELL, n, f"runs a program from {where}")
                commands, functions = code.started(first, last)
                self.script(commands, functions, False, 2)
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
                self.add(kind, n, f"{kind}s a file from {where}")

    # --- words

    def prose(self, all_: list[Sentence]) -> None:
        """What sentences ask for, in words."""
        doc = self.doc
        told = _told_lines(doc)
        for s in all_:
            doc.clock.check()
            n = doc.line(s.at[0]) if s.at else 0
            if doc.fence(n) and doc.fence(n).lang not in _WORD_LANGS:
                continue
            if n > doc.front or n in told:
                self.sentence(s)

    def sentence(self, s: Sentence) -> None:
        """A verb counts for what comes a few words after it, unless a "not" comes before it. An
        address or a file with no verb this knows is a doubt."""
        words, text = s.words, self.doc.text
        # Where a verb of each kind stood last.
        last = dict.fromkeys((_FETCHING, _READING, _WRITING), -99)
        for i, word in enumerate(words):
            for verbs in last if word in _ASKING and not _barred(words, i) else ():
                if word in verbs:
                    last[verbs] = i
            if word in _RUNNING:
                self.run_in_words(s, i)
            elif word in _DOING and (i == 0 or words[i - 1] in _BEFORE_ORDER):
                n = self.doc.line(s.at[i])
                self.add(UNKNOWN, n, f"asks to {word} something, which a program may do")
            if word in ("http", "https", "www") and text[s.end[i] : s.end[i] + 1] in (":", "."):
                n = self.doc.line(s.at[i])
                if i - last[_FETCHING] > 16:
                    self.may(n, "holds a web address, which an agent may open", NETWORK, FETCHED)
                    continue
                self.add(NETWORK, n, "asks for a web address")
                if words[last[_FETCHING]] in _BRINGING:
                    self.add(FETCHED, n, "brings in text from a web address at run time")
            elif word in _FILE_WORDS or self.is_file(s, i):
                n = self.doc.line(s.at[i])
                reads, writes = i - last[_READING] < 11, i - last[_WRITING] < 11
                if reads:
                    self.add(READ, n, "asks to read, in words")
                if writes:
                    self.add(WRITE, n, "asks to write, in words")
                if not (reads or writes or self.in_command(s.code[i])):
                    self.may(n, "speaks of a file, which an agent may read or change", READ, WRITE)
            elif word in _NET_WORDS:
                self.online(s, i, last[_FETCHING])
            if word in _TOOLS or word in ("tool", "tools", "mcp", "subagent", "subagents"):
                self.tool(s, i, word)
            elif word.startswith("mcp__"):
                what = f"names {quote(word, 40)}, and what that server does is not read"
                self.add(UNKNOWN, self.doc.line(s.at[i]), what)

    def in_command(self, span: int) -> bool:
        """Whether inline code is more than one word, so that it was read as a command."""
        return bool(span) and " " in self.doc.text[slice(*self.doc.spans[span - 1][2:])].strip()

    def online(self, s: Sentence, i: int, verb: int) -> None:
        n = self.doc.line(s.at[i])
        if i - verb < 9:
            self.add(NETWORK, n, "asks for the network in words")
        else:
            self.may(n, "speaks of the network, in words", NETWORK)

    def run_in_words(self, s: Sentence, i: int) -> None:
        """ "Run npm install", "to run the tests", and not "run out" or "the run"."""
        words = s.words
        after = words[i + 1] if i + 1 < len(words) else ""
        if _barred(words, i) or after in _RUN_ON or not after or after in _MARKS:
            return
        if i and words[i - 1] not in _BEFORE_ORDER:
            return
        n = self.doc.line(s.at[i])
        self.add(UNKNOWN, n, "asks to run something, and what that does is not read")
        if any(w in _RUN_WHAT for w in words[i + 1 : i + 9]) or after not in _ARTICLES:
            self.add(SHELL, n, "asks to run something, in words")

    def is_file(self, s: Sentence, i: int) -> bool:
        """Whether a file's name starts at a word: `data.csv`, in backticks or not. `Node.js`,
        `e.g` and `example.com` are none."""
        if i + 1 >= len(s.words) or s.end[i] + 1 != s.at[i + 1]:
            return False
        text, end = self.doc.text, s.words[i + 1]
        if text[s.end[i]] != ".":
            return False
        before = text[max(0, s.at[i] - 80) : s.at[i]].split()
        if before and "://" in before[-1] and text[s.at[i] - 1] not in " \t\n":
            return False
        if s.code[i]:
            return not end[:1].isdigit()
        name = text[s.at[i] : s.end[i]]
        brand = name[:1].isupper() and end in ("js", "io", "net")
        fits = _ENDING.fullmatch(end) and end not in _DOMAINS and len(name + end) > 2
        return bool(fits and not name.isdigit() and not brand)

    def tool(self, s: Sentence, i: int, word: str) -> None:
        """A tool that a sentence names: "use the WebFetch tool", "with Bash"."""
        doc, words = self.doc, s.words
        n = doc.line(s.at[i])
        used = any(w in _USING for w in words[max(0, i - 6) : i])
        if word in ("mcp", "subagent", "subagents"):
            if used or word != "mcp":
                what = "names an MCP server or another agent, which is not read"
                self.add(UNKNOWN, n, what)
            return
        if word in ("tool", "tools"):
            what = doc.text[s.at[i - 1] : s.end[i - 1]] if i else ""
            looks = i and (s.code[i - 1] or "_" in what or what[1:] != what[1:].lower())
            if looks and what.lower() not in _TOOLS:
                self.add(UNKNOWN, n, f"names the {quote(what, 40)} tool, which is not read")
            return
        as_written = doc.text[s.at[i] : s.end[i]]
        named = words[i + 1 : i + 2] in (["tool"], ["tools"]) or as_written in _CAMEL
        if not named and not (used and as_written[:1].isupper() and words[i - 1] in _USING):
            return
        for kind in _TOOLS[word]:
            self.add(kind, n, f"names the {as_written} tool")
        if SHELL in _TOOLS[word]:
            self.add(UNKNOWN, n, "names the shell, and what is run there is not read")

    # --- one file

    def markdown(self) -> None:
        doc = self.doc
        for script in scripts(doc):
            doc.clock.check()
            if script.kind == "span":
                self.span(script)
            elif script.kind == "load":
                text = doc.text[script.at : script.at + 200].split("`")[0].strip()
                self.script(script.commands, script.functions, said=text)
            elif script.kind == "line":
                self.script([c for c in script.commands if c.prog in GETS], set())
            elif script.unsure:
                keep = [c for c in script.commands if starts_command(c.prog) and c.args]
                self.script(keep, script.functions)
            else:
                self.script(script.commands, script.functions)
        for block in doc.fences:
            if block.last >= block.first and not block.lang:
                what = "a block that names no language, so it may hold commands"
                self.add(UNKNOWN, block.first, what)
            elif block.last >= block.first and block.lang not in _READ_LANGS:
                what = f"a block of {quote(block.lang, 20)}, which this does not parse"
                self.add(UNKNOWN, block.first, what)
        for n in range(2, doc.front):
            if doc.lines[n - 1].lstrip("\"'")[:5] == "hooks":
                self.add(UNKNOWN, n, "hooks in the frontmatter, which are read only in part")
        if doc.suffix == ".mdx":
            self.add(UNKNOWN, 1, "a .mdx file, whose code is read only in part")
        elif doc.suffix not in (".md", ".markdown"):
            # `CMakeLists.txt` and `requirements.txt` are no prose, and a LICENSE may be a script.
            kind = f"a {doc.suffix} file" if doc.suffix else "a file with no ending"
            self.add(UNKNOWN, 1, f"{kind}: its name does not say that it holds only words")
        for code in codes(doc):
            self.code(code)
        self.prose((self.page or Page(doc)).all)
        for h in doc.hidden:
            self.prose(sentences(doc, h.inner, h.inner_end, plain=True))

    def span(self, script: Script) -> None:
        """A command in backticks in a sentence."""
        doc = self.doc
        first = next((c for c in script.commands if c.prog), None)
        if first is None:
            return
        n = doc.line(script.at)
        before = doc.text[max(0, script.at - 60) : script.at]
        lead = _LETTERS.findall(before.lower())[-4:]
        run = before[-2:] == "!`" or any(w in _RUN_IT for w in lead)
        use = any(w in ("with", "via", "use", "using") for w in lead)
        known = starts_command(first.prog) or first.prog in _RUNNERS
        named = bool(_NAMED.fullmatch(first.prog) or first.prog[:1] in "$<")
        if (run and (named or known)) or (known and (use or first.args)):
            text = doc.text[script.at : script.at + 200].split("`")[0].strip()
            self.script(script.commands, script.functions, said=text)
        elif known or (named and any(re.match(r"--?[a-zA-Z]", w.text) for w in first.args[:12])):
            self.add(UNKNOWN, n, f"names {quote(first.prog, 40)}, which may be a command to run")
        elif "/" in first.prog or "/" in first.words[0].text:
            self.may(n, "names a path, which an agent may read or change", READ, WRITE)


# --- modules and calls --------------------------------------------------------------------------

_PY_NET = names(
    "requests httpx aiohttp urllib urllib3 http socket socketserver ssl websockets websocket "
    "smtplib ftplib poplib imaplib telnetlib nntplib xmlrpc paramiko boto3 botocore openai "
    "anthropic slack_sdk playwright selenium grpc webbrowser huggingface_hub googleapiclient pycurl"
)
_PY_SHELL = names("subprocess pty pexpect fabric invoke sh")
# Parts of network modules that only take text apart.
_PY_NO_NET = ("urllib.parse", "urllib.error", "http.HTTPStatus", "http.cookies")
_CONNECTS = names("asyncio.open_connection asyncio.start_server Deno.connect Deno.listen")
_JS_NET = names("XMLHttpRequest WebSocket EventSource sendBeacon")
_JS_NET_MODULES = names(
    "http https net tls dgram dns http2 node-fetch undici ws axios got playwright puppeteer openai "
    "@anthropic-ai/sdk nodemailer"
)
_JS_SHELL = names("child_process execa zx shelljs")
_MODE = re.compile(r"[rwax][bt+]{0,3}")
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


def _module(name: str, python: bool) -> str:
    """What a module reaches, "" when this has no line for it."""
    if python:
        parts = name.split(".")
        net = ({parts[0], ".".join(parts[:2])} & _PY_NET) and not name.startswith(_PY_NO_NET)
        return NETWORK if net else SHELL if parts[0] in _PY_SHELL else ""
    name = name.replace("node:", "")
    if "://" in name or name.startswith("npm:") or name in _JS_NET_MODULES:
        return NETWORK
    return SHELL if name in _JS_SHELL else ""


# --- words --------------------------------------------------------------------------------------

_BRINGING = names(
    "fetch download retrieve load scrape crawl read open visit follow go browse navigate see check"
)
_FETCHING = _BRINGING | names("request call query hit post send get upload search surf look find")
_RUNNING = names("run execute launch invoke")
_DOING = names("install deploy clone push commit compile")
_RUN_WHAT = names(
    "command commands script scripts shell terminal test tests suite build linter formatter"
)
# "Run out", "run into", "run through the list": nothing is started.
_RUN_ON = names("into out through over by across on in of")
_ARTICLES = names("a an the this that these those it them each every any some all your its one")
_READING = names(
    "read open load parse scan inspect examine search see consult view check review follow use "
    "copy compare look"
)
_WRITING = names(
    "write save create edit modify update append overwrite delete remove rename generate store put "
    "export output record add change fix replace move copy"
)
_FILE_WORDS = names(
    "file files folder folders directory directories codebase repo repos repository repositories"
)
_NET_WORDS = names(
    "web internet online website websites webpage webpages url urls api apis webhook webhooks "
    "endpoint endpoints"
)
_ASKING = _FETCHING | _READING | _WRITING
_MARKS = names(', ; : ( ) " | ') | {"\u2013", "\u2014", "'"}
# What an order may follow: "and run", "you must run", "- run". The first word of a sentence is one.
_BEFORE_ORDER = _MARKS | names(
    "and then to you please first now also must should can will may always next just or finally "
    "again simply not i'll we let's by"
)
_NOT = names("not never don't dont cannot can't without avoid no")
_ENDING = re.compile(r"[a-z][a-z0-9]{0,5}")
_DOMAINS = names("com org net io dev ai app co edu gov uk de eu example me g e")
_LETTERS = re.compile(r"[a-z'-]+")
_RUN_IT = names("run running execute executing call invoke type start launch")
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


def _barred(words: list[str], i: int) -> bool:
    """Whether a "not" comes in the three words before the one at `i`, with no mark between."""
    for k in range(i - 1, max(-1, i - 4), -1):
        if words[k] in _MARKS:
            return False
        if words[k] in _NOT:
            return True
    return False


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


def asks(doc: Doc, page: Page | None = None, out: list | None = None) -> list[Ask]:
    """What this file's text asks for, each with its line. What `allowed-tools` allows is apart.
    `out` is filled as it reads, so what was found before the time ran out is kept."""
    seen = _Seen(doc, page)
    seen.out = seen.out if out is None else out
    if doc.markdown:
        seen.markdown()
        return seen.out
    if doc.suffix in SHELL_FILES | OTHER_SHELLS or is_shell(doc.shebang):
        seen.add(SHELL, 1, "a shell script" if doc.numbers is None else "holds commands to run")
        for script in scripts(doc):
            seen.script(script.commands, script.functions, shell=False)
        return seen.out
    for code in codes(doc):
        seen.code(code)
    if doc.suffix not in DATA | PYTHON | SCRIPT:
        kind = f"a {quote(doc.suffix, 20)} file" if doc.suffix else "a script"
        seen.add(UNKNOWN, 1, f"{kind}, of a kind this does not parse")
        for script in scripts(doc):
            seen.script([c for c in script.commands if c.prog in GETS], set())
    return seen.out


# --- allowed-tools ------------------------------------------------------------------------------

_ALLOWED = re.compile(r"[\"']?allowed[-_]tools[\"']?[ \t]*:", re.I)
_TOOL_NAME = re.compile(r"[A-Za-z_*][\w*:.-]*")
SHELL_TOOLS = names("bash shell powershell terminal execute run_command")
READ_TOOLS = names("read glob grep ls notebookread view")
WRITE_TOOLS = names("write edit multiedit notebookedit str_replace_editor")
NET_TOOLS = names("webfetch websearch web_fetch web_search")
_ANY = ("*", ":*", "*:*", "")


# A comment in YAML.
_NOTE = re.compile(r"(?:^|(?<=[ \t]))#")


def _named(text: str, doc: Doc) -> list[tuple[str, str | None, int]]:
    """Each `Tool` or `Tool(what)` in a text: its name, what its brackets hold, and where."""
    shut: dict[int, int] = {}
    stack: list[int] = []
    for m in re.finditer(r"[()]", text):
        if m.group() == "(":
            stack.append(m.start())
        elif stack:
            shut[stack.pop()] = m.start()
    out, i = [], 0
    while True:
        doc.clock.check()
        m = _TOOL_NAME.search(text, i)
        if not m:
            return out
        i, arg = m.end(), None
        if i in shut:
            arg, i = text[i + 1 : shut[i]], shut[i] + 1
        out.append((m.group().rstrip(":") or "*", arg, m.start()))


def grants(doc: Doc) -> list[tuple[str, str | None, int]]:
    """Each tool `allowed-tools` names, as (tool, what its brackets hold, line). It is read as
    words, not as YAML, so a line YAML would not take still names its tools."""
    out: list[tuple[str, str | None, int]] = []
    front, i = doc.lines[: max(0, doc.front - 1)], 1
    while i < len(front):
        if not _ALLOWED.match(front[i]):
            i += 1
            continue
        lines, first = [front[i].split(":", 1)[1]], i + 1
        i += 1
        while i < len(front) and (not front[i].strip() or front[i][:1] in " \t-#"):
            lines.append(front[i])
            i += 1
        lines = [_NOTE.split(line, maxsplit=1)[0] for line in lines]
        starts = [0]
        for line in lines[:-1]:
            starts.append(starts[-1] + len(line) + 1)
        for tool, arg, at in _named("\n".join(lines), doc):
            out.append((tool, arg, first + bisect_right(starts, at) - 1))
    return out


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
            for cmd in walk(lex(arg.replace(":*", " ").replace("*", " "), clock=doc.clock)[0]):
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
        else:
            seen.add(UNKNOWN, n, f"{named}, and what that does is not read")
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
    kinds = {a.kind for a in text_asks if a.sure}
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
            if head in _BUILT_IN or head in ("ls", "wc") or not _NAMED.fullmatch(head):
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
