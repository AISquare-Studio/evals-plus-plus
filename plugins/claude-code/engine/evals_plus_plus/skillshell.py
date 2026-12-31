"""Shell text read as commands: the words of each, what feeds it, and what it sends to a file.

Nothing is run, expanded or looked up. The text is read once from start to end, so the time grows
with its size and no faster. A quote that never closes is read again line by line, then with its
quote marks left out: three readings at most.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from evals_plus_plus.skilltext import NO_LIMIT, PICTURE_ENDS, Clock, Doc, names

SHELL_FILES = {".sh", ".bash", ".zsh", ".ksh", ".fish", ".command"}
OTHER_SHELLS = {".ps1", ".psm1", ".bat", ".cmd"}
SHELL_LANGS = names("sh bash shell zsh fish ksh dash !")
SESSIONS = names("console terminal shell-session shellsession sh-session")
# Blocks that say they are plain text. Like one with no language, it may hold a command.
TEXT_LANGS = names("text txt plain plaintext none")
POWER_LANGS = names("powershell ps1 pwsh ps bat cmd batch")

# How deep one command may sit in another before the rest is taken as plain text.
MOST_DEEP = 25
# A string handed to a shell is read as shell too, this many times over.
MOST_AGAIN = 4

GETS = {"curl", "wget"} | names("aria2c iwr irm invoke-webrequest invoke-restmethod")
# The runners that fetch a package by name and run it: npx and the ones named after it.
FETCH_AND_RUN = re.compile(r"(?:np|uv|pip|bun)x")
# Programs a line of an unlabelled code block may start with and still be a command, not prose.
CLEAR = GETS | names(
    "git npm pnpm yarn pip pip3 docker uv brew cargo gh ssh scp kubectl python python3 node bash "
    "sh mkdir chmod rm cp mv cd ls cat grep rg sudo pytest tar unzip jq sed awk aws gcloud "
    "terraform rclone rsync"
)
SHELLS = names("sh bash zsh dash ksh fish ash pwsh powershell")
# A variable that holds a shell by its name: `$SHELL`, `${BASH:-sh}`.
_SHELL_VARIABLE = re.compile(r"\$\{?(?:\w{1,40}_)?(?:shell|bash|zsh|sh)(?![\w])")
PYTHONS = re.compile(r"(?:python|pypy)[0-9.]*w?")
# Interpreters, and the options that hand them a program of their own.
OWN_PROGRAM = {
    **dict.fromkeys(names("sh bash zsh dash ksh fish ash"), "c"),
    **dict.fromkeys(names("node bun tsx deno"), "ep"),
    **dict.fromkeys(names("perl ruby"), "eE"),
    "php": "r",
    "osascript": "e",
}
# Options that take the next word with them.
_TAKES = {
    "sudo": names("-u -g -h -p -C -r -t -U -D"),
    "doas": names("-u -C"),
    "env": names("-u -C -S"),
    "xargs": names("-I -n -P -L -s -d -E -a -J -R"),
    "nice": names("-n"),
    "timeout": names("-s -k"),
    "stdbuf": names("-i -o -e"),
    "time": names("-f -o"),
    "exec": names("-a"),
}
_WRAPPERS = {*_TAKES, *names("nohup command builtin caffeinate setsid busybox toybox")}
_LEADS = names("then do else elif if while until ! coproc")
# Dockerfile lines that hold a command.
_STEPS = names("RUN CMD ENTRYPOINT")
_HEADERS = names("for select case function")
_CLOSERS = names("done fi esac }")
_OPENERS = names("for while until select if case {")
_NOWHERE = ("/dev/null", "/dev/stderr", "/dev/stdout", "/dev/tty", "$null", "nul")

_PLAIN = re.compile(r"[^\s'\"\\`$<>|&;()#]+")
_IN_DOUBLE = re.compile(r"[^\"\\$`]+")
_SPACE = re.compile(r"[ \t\r\f\v]+")
_PLACEHOLDER = re.compile(r"<[\w][^<>\n]{0,60}(?<!\s)>")
_NEXT_FIELD = re.compile(r"&\w{1,40}=")
_SETS = re.compile(r"(?<!\w)[A-Za-z_]\w*\+?=")
_PROMPT = re.compile(r"[ \t]{0,80}(?:PS[^>\n]{0,80}>|[$%\u276f\u279c])[ \t]")
# One with words before its mark: `me@host:~$ `, `(venv) $ `, `[root@host ~]# `, `bash-5.2$ `.
# Programs that hand on what they are sent and nothing else.
_FILTERS = names("tr sed cut head tail grep base64 cat")
_MARK = re.compile(r"[$#%>][ \t]")
_NOT_PROMPT = re.compile(r"['\"`|;&<>$#%]")
_VENV = re.compile(r"\([\w.+-]{1,40}\)")
_ONE_NAME = re.compile(r"[\w.~/:\\+-]{1,80}")
# The mark before a line that goes on with a command, or the prompt of some shells: `> bash`.
_GOES_ON = re.compile(r"[ \t]{0,80}>[ \t]{1,20}(?=([^\s>&|]{1,80}))")
_SUM = re.compile(r"[^()\n]{0,200}\)\)")


class Word:
    """One word as the command gets it: its quotes gone, and `$()` where a command stood."""

    __slots__ = ("at", "end", "inner", "parts", "quoted", "text")

    def __init__(self, text: str, at: int, end: int, quoted: bool = False, inner=()):
        self.text, self.at, self.end, self.quoted = text, at, end, quoted
        # Commands inside it: ("$(" or "<(" or "(", the commands).
        self.inner = list(inner) if inner else ()
        self.parts: list[str] = []

    def hold(self, kind: str, commands: list) -> None:
        self.inner = [*self.inner, (kind, commands)] if len(self.inner) < 100 else self.inner


class Command:
    """One simple command. `prog` is the program it starts, and `args` the words after that."""

    __slots__ = (
        *("words", "at", "end", "fed", "to", "reads", "here", "sets", "prog", "args", "group"),
        *("loose", "piped", "brings", "via", "ends"),
    )

    def __init__(self, at: int = 0, loose: bool = False):
        self.words: list[Word] = []
        self.at = self.end = at
        # The command whose output it reads.
        self.fed: Command | None = None
        # The program at the end of its pipe and that one's words, when only filters stand between.
        self.ends: tuple[str, list[str]] = ("", [])
        # Files its output goes to, files it reads with `<`, text given to it as (text, offset),
        # and the NAME=value words before it.
        self.to = self.reads = self.here = self.sets = self.args = ()
        self.prog = ""
        # A group in brackets or a loop, as one thing that feeds the next command.
        self.group = ()
        # Read with its quote marks left out: a line of prose, or of another language.
        self.loose = loose
        # Whether its output goes to another command, and what a reader found that output to be.
        self.piped = False
        self.brings: str | None = None
        # The last of `sudo`, `xargs` and the like that starts it.
        self.via = ""


class _Reader:
    def __init__(
        self, text: str, base: int, loose: bool, power: bool, clock: Clock, margin: int = 0
    ):
        self.text, self.base, self.n, self.clock = text, base, len(text), clock
        self.loose, self.power, self.margin = loose, power, margin
        self.open = False
        self.functions: set[str] = set()
        self.ahead: dict[str, int] = {}

    def next(self, mark: str, i: int) -> int:
        """Where `mark` comes next, or the end. Looked for once, however often it is asked."""
        at = self.ahead.get(mark, -1)
        if at < i:
            at = self.text.find(mark, i)
            at = self.ahead[mark] = self.n if at < 0 else at
        return at

    # Each method below takes an offset and returns the offset it stopped at, never an earlier one.

    def inner(self, i: int, until: str, deep: int) -> tuple[list, int]:
        if deep >= MOST_DEEP:
            return [], i
        return self.commands(i, until, deep + 1)

    def braces(self, i: int, word: Word, deep: int) -> int:
        """`${...}` from after its brace: kept as text, with the commands inside it."""
        t, level, start = self.text, 1, i
        while i < self.n and level:
            c = t[i]
            if c == "\n":
                break
            if c == "$" and t[i + 1 : i + 2] == "(":
                got, i = self.inner(i + 2, ")", deep)
                word.hold("$(", got)
                continue
            level += (c == "$" and t[i + 1 : i + 2] == "{") - (c == "}")
            i += 1
        word.parts.append("${" + t[start:i])
        return i

    def dollar(self, i: int, word: Word, deep: int) -> int:
        t = self.text
        nxt = t[i + 1 : i + 2]
        if nxt == "(":
            if t[i + 2 : i + 3] == "(":
                total = _SUM.match(t, i + 3)
                if total:
                    word.parts.append("0")
                    return total.end()
            got, i = self.inner(i + 2, ")", deep)
            word.hold("$(", got)
            word.parts.append("$()")
            return i
        if nxt == "{":
            return self.braces(i + 2, word, deep)
        word.parts.append("$")
        return i + 1

    def double(self, i: int, word: Word, deep: int) -> int:
        t = self.text
        while i < self.n:
            m = _IN_DOUBLE.match(t, i)
            if m:
                word.parts.append(m.group())
                i = m.end()
                continue
            c = t[i]
            if c == '"':
                return i + 1
            if c == "\\":
                word.parts.append(t[i + 1 : i + 2] if t[i + 1 : i + 2] in '"$`\\' else t[i : i + 2])
                i += 2
            elif c == "$":
                i = self.dollar(i, word, deep)
            else:
                got, i = self.inner(i + 1, "`", deep)
                word.hold("$(", got)
                word.parts.append("$()")
        self.open = True
        return i

    def word(self, i: int, until: str, deep: int) -> tuple[Word, int]:
        t, start = self.text, i
        word = Word("", self.base + i, 0)
        parts = word.parts

        while i < self.n:
            m = _PLAIN.match(t, i)
            if m:
                parts.append(m.group())
                i = m.end()
                continue
            c = t[i]
            if c == "#" and i > start:
                parts.append(c)
                i += 1
            elif c in "'\"" and self.loose:
                break
            elif c == "'":
                j = t.find("'", i + 1)
                if j < 0:
                    self.open, j = True, self.n
                parts.append(t[i + 1 : j])
                word.quoted, i = True, j + 1
            elif c == '"':
                word.quoted = True
                i = self.double(i + 1, word, deep)
            elif c == "\\":
                if t[i + 1 : i + 2] == "\n":
                    i += 2
                elif self.power or self.loose:
                    parts.append(c)
                    i += 1
                else:
                    parts.append(t[i + 1 : i + 2])
                    i += 2
            elif c == "$":
                i = self.dollar(i, word, deep)
            elif c == "`":
                if until == "`" or self.loose or self.power:
                    break
                got, i = self.inner(i + 1, "`", deep)
                word.hold("$(", got)
                word.parts.append("$()")
            elif (c in "<>" and t[i + 1 : i + 2] == "(" and not parts) or (
                c == "(" and parts == ["="]
            ):
                # `<(...)`, or `=(...)` in zsh: what the commands in it print, as a file. `>(...)`:
                # a file whose text goes to the commands in it.
                kind = ">(" if c == ">" else "<("
                got, i = self.inner(i + (1 if c == "(" else 2), ")", deep)
                word.hold(kind, got)
                parts[:] = [kind + ")"]
                for one in got[-1:] if kind == "<(" else ():
                    one.piped = True
            elif c == "<" and _PLACEHOLDER.match(t, i):
                i = _PLACEHOLDER.match(t, i).end()
                parts.append("<>")
            elif c == "&" and i > start and _NEXT_FIELD.match(t, i):
                parts.append(c)
                i += 1
            elif c == "(" and parts and parts[-1].endswith("="):
                got, i = self.inner(i + 1, ")", deep)
                for one in got:
                    for held in one.words:
                        for kind, commands in held.inner:
                            word.hold(kind, commands)
            else:
                break
        word.text, word.end = "".join(parts), self.base + min(i, self.n)
        return word, i

    def commands(self, i: int, until: str, deep: int) -> tuple[list, int]:
        """The commands from `i` up to the closing `until`, "" for the end of the text."""
        t, n, base = self.text, self.n, self.base
        out: list[Command] = []
        opened: list[int] = []
        docs: list[tuple[Command, str, bool]] = []
        cmd = Command(base + i, self.loose)
        fed: Command | None = None
        cases, pattern = 0, False

        def close(pipe: bool = False) -> None:
            nonlocal cmd, fed, cases
            self.clock.check()
            now = cmd
            cmd = Command(0, self.loose)
            if not (now.words or now.to or now.reads):
                if not pipe:
                    fed = fed if not out or not out[-1].piped else None
                return
            now.fed, now.piped = fed, pipe
            now.end = max(w.end for w in [*now.words[-1:], *now.to[-1:], *now.reads[-1:]])
            first = now.words[0].text if now.words else ""
            if first in _OPENERS and len(opened) < 1000:
                opened.append(len(out))
            cases += (first == "case") - (first == "esac" and cases > 0)
            if first in _CLOSERS and opened:
                since = opened.pop()
                now.group = out[max(since, len(out) - 200) :]
            _settle(now)
            # What comes into a group comes to the commands in it. That is always a command before
            # the group, so no command can come to feed itself.
            into = now.group[0].fed if first in _CLOSERS and now.group else now.fed
            # `bash < <(...)` is fed by the commands in the brackets, as by a pipe.
            sent = [
                inner[-1] for w in now.reads for kind, inner in w.inner if kind == "<(" and inner
            ]
            into = into or (sent[-1] if sent else None)
            now.fed = now.fed or (sent[-1] if sent else None)
            for one in now.group if into is not None else ():
                one.fed = one.fed or into
            for word in (*now.words, *now.to):
                for kind, inner in word.inner:
                    for one in inner[:1] if kind == ">(" else ():
                        one.fed = one.fed or now
            one, ends, steps = fed if not pipe else None, None, 0
            while one is not None and steps < 20:
                ends = ends or (now.prog, [w.text for w in now.args[:50]])
                one.ends, steps = ends, steps + 1
                one = one.fed if one.prog in _FILTERS else None
            out.append(now)
            fed = now if pipe else None

        while i < n:
            m = _SPACE.match(t, i)
            if m:
                i = m.end()
                continue
            c = t[i]
            if t[i + 1 : i + 2] == "\n" and c == ("`" if self.power else "\\"):
                # A line carried over to the next, after a `|` too.
                i += 2
                continue
            if pattern:
                pattern = False
                if c == "\n":
                    i, pattern = i + 1, True
                    continue
                shut = self.next(")", i)
                if shut < self.next("\n", i) and not t.startswith("esac", i):
                    i = shut + 1
                    continue
            if c == until:
                close()
                return out, i + 1
            if c == "\n":
                if cmd.words or not (out and out[-1].piped):
                    close()
                i += 1
                for owner, mark, dash in docs:
                    i = self.heredoc(i, owner, mark, dash)
                docs = []
                continue
            if not (cmd.words or cmd.to or cmd.reads):
                cmd.at = base + i
            if c == "#" and not self.loose:
                j = t.find("\n", i)
                i = n if j < 0 else j
                continue
            tests = cmd.words and cmd.words[0].text == "[[" and cmd.words[-1].text != "]]"
            if tests and c in "|&<>()":
                # Part of a test, not a pipe or a file.
                i += 1
                continue
            if c in ";&|":
                two = t[i : i + 2]
                if two in ("&>", ">&"):
                    i = self.redirect(i + 1, cmd, deep, until)
                    continue
                close(pipe=c == "|" and two != "||")
                i += 2 if two in ("||", "&&", ";;", "|&", ";&") else 1
                pattern = two == ";;" and cases > 0
                continue
            if c == "(":
                if t[i + 1 : i + 2] == "(" and _SUM.match(t, i + 2) and not cmd.words:
                    i = _SUM.match(t, i + 2).end()
                    continue
                if self.loose:
                    i += 1
                    continue
                if len(cmd.words) == 1 and t[i + 1 : i + 2] == ")":
                    self.functions.add(cmd.words[0].text.lower())
                    cmd = Command(0, self.loose)
                    i += 2
                    continue
                at = base + i
                got, i = self.inner(i + 1, ")", deep)
                if cmd.words:
                    cmd.words.append(Word("()", at, base + i, False, [("(", got)]))
                else:
                    cmd.words, cmd.group = [Word("(", at, base + i, False, [("(", got)])], got
                continue
            if c == ")" or (c in "'\"`" and self.loose) or (c == "`" and self.power):
                if c == ")" and not self.loose:
                    close()
                i += 1
                continue
            if c == "<" and _PLACEHOLDER.match(t, i) is None and t[i + 1 : i + 2] != "(":
                if t.startswith("<<<", i):
                    word, i = self.word(self.skip(i + 3), until, deep)
                    cmd.here = [*cmd.here[:20], (word.text, word.at + word.quoted)]
                    cmd.words.append(Word("<<<", word.at, word.end, True, word.inner))
                    continue
                if t.startswith("<<", i):
                    dash = t[i + 2 : i + 3] == "-"
                    word, i = self.word(self.skip(i + 2 + dash), until, deep)
                    if word.text:
                        docs.append((cmd, word.text, dash))
                    continue
                if t[i + 1 : i + 2] == "&":
                    i += 2
                    continue
                if t[i + 1 : i + 2] == ">":
                    i = self.redirect(i + 1, cmd, deep, until)
                    continue
                word, j = self.word(self.skip(i + 1), until, deep)
                cmd.reads = [*cmd.reads[:20], word]
                i = max(j, i + 1)
                continue
            if c == ">" and t[i + 1 : i + 2] != "(":
                i = self.redirect(i, cmd, deep, until)
                continue
            word, j = self.word(i, until, deep)
            if j == i:
                i += 1
                continue
            i = j
            follows = t[i : i + 1]
            if follows in ("<", ">") and word.text.isdigit() and not word.quoted:
                continue
            cmd.words.append(word)
            text = word.text
            if text == "in" and len(cmd.words) == 3 and cmd.words[0].text == "case":
                close()
                pattern = True
            elif text == "{" and len(cmd.words) == 1:
                close()
            elif text == "{" and cmd.words[0].text == "function" and len(cmd.words) < 5:
                self.functions.add(cmd.words[1].text.lower())
                cmd = Command(0, self.loose)
        close()
        if until:
            self.open = True
        return out, i

    def skip(self, i: int) -> int:
        m = _SPACE.match(self.text, i)
        return m.end() if m else i

    def redirect(self, i: int, cmd: Command, deep: int, until: str) -> int:
        """`>`, `>>` or `>|` at `i`, and the file it names."""
        t = self.text
        i += 1
        while t[i : i + 1] in (">", "|"):
            i += 1
        if t[i : i + 1] == "&":
            i += 1
            while t[i : i + 1].isdigit() or t[i : i + 1] == "-":
                i += 1
            return i
        word, j = self.word(self.skip(i), until, deep)
        if word.text and word.text.lower() not in _NOWHERE and word.text != "=":
            cmd.to = [*cmd.to[:20], word]
        return max(i, j)

    def heredoc(self, i: int, cmd: Command, mark: str, dash: bool) -> int:
        t, start = self.text, i
        while i < self.n:
            j = t.find("\n", i)
            j = self.n if j < 0 else j
            line = t[i:j]
            if self.margin:
                # A block in a list or a quote stands some spaces in, and so does its last mark.
                lead = _SPACE.match(t, i, i + self.margin)
                line = t[lead.end() : j] if lead else line
            if (line.lstrip("\t") if dash else line).rstrip("\r") == mark:
                cmd.here = [*cmd.here[:20], (t[start:i], self.base + start)]
                return min(j + 1, self.n)
            i = j + 1
        cmd.here = [*cmd.here[:20], (t[start:], self.base + start)]
        return self.n


def _settle(cmd: Command) -> None:
    """Find the program a command starts, past `sudo`, `NAME=value` and the shell's own words."""
    words, i, n = cmd.words, 0, len(cmd.words)
    wrapped, sets = "", []
    while i < n:
        text = words[i].text
        low = text.lower()
        if not (words[i].quoted or wrapped) and (low in _LEADS or text in _STEPS):
            i += 1
        elif _SETS.match(text):
            sets.append(words[i])
            i += 1
        elif low.rsplit("/", 1)[-1] in _WRAPPERS:
            wrapped = low.rsplit("/", 1)[-1]
            i += 1
            while i < n and words[i].text.startswith("-") and len(words[i].text) > 1:
                i += 2 if words[i].text in _TAKES.get(wrapped, ()) else 1
            if wrapped == "timeout":
                i += 1
        else:
            break
    cmd.sets, cmd.via = sets or (), wrapped
    if i >= n:
        cmd.prog = wrapped
        return
    head = words[i].text
    if head == "$()":
        # `$(which bash)` is bash.
        for _, inner in words[i].inner:
            said = inner[0].args[-1:] if len(inner) == 1 else ()
            if said and inner[0].prog in ("which", "command") and _base(said[0].text) in SHELLS:
                head = said[0].text
    if cmd.loose:
        head = head.strip(".,;:!?*_[]{}")
    head = head.lstrip("@-") if head[:1] == "@" else head
    cmd.prog = _base(head)
    if words[0].text in _HEADERS:
        cmd.prog = words[0].text
    cmd.args = words[i + 1 :]


def _base(path: str) -> str:
    """The program a path names: `bash` for `C:\\Git\\bin\\bash.exe`."""
    name = path.replace("\\", "/").rsplit("/", 1)[-1].lower()
    if "}" in name and "{" not in name:
        # `${SHELL:-/bin/sh}`: the slash is inside the braces.
        return path[:200].lower()
    return name[:-4] if name.endswith(".exe") else name


def command_of(words: list[str], at: int) -> Command:
    """A command given as separate words, as `subprocess.run([...])` takes it."""
    cmd = Command(at)
    cmd.words = [Word(text, at, at, True) for text in words]
    _settle(cmd)
    return cmd


def lex(
    text: str,
    base: int = 0,
    loose: bool = False,
    power: bool = False,
    clock: Clock = NO_LIMIT,
    margin: int = 0,
) -> tuple[list[Command], set[str]]:
    """The commands of a shell text, in order, and the names of the functions it defines. `margin`
    is how many spaces in from the start of its lines the text stands."""
    reader = _Reader(text, base, loose, power, clock, margin)
    out, _ = reader.commands(0, "", 0)
    if not reader.open or loose:
        return out, reader.functions
    lines, out = text.split("\n"), []
    at, held, start = 0, "", 0
    for line in lines:
        held = held + "\n" + line if held else line
        at += len(line) + 1
        if line.endswith("\\") and at < len(text):
            continue
        one = _Reader(held, base + start, False, power, clock, margin)
        got, _ = one.commands(0, "", 0)
        if one.open:
            one = _Reader(held, base + start, True, power, clock)
            got, _ = one.commands(0, "", 0)
        out += got
        held, start = "", at
    return out, reader.functions


def walk(commands: list[Command]):
    """Every command, and every one inside its words, each once."""
    stack = list(reversed(commands))
    while stack:
        cmd = stack.pop()
        yield cmd
        for word in reversed([*cmd.words, *cmd.to, *cmd.reads]):
            for _, inner in reversed(word.inner):
                stack.extend(reversed(inner))


_OTHERS = names("perl ruby php osascript lua rscript tclsh wish expect julia groovy guile")


def language(prog: str) -> str:
    """What an interpreter runs: "sh", "py", "js", "other", or "" for any other program."""
    if prog in SHELLS or prog in ("source", ".", "eval", "iex", "invoke-expression"):
        return "sh"
    if prog[:1] == "$":
        return "sh" if _SHELL_VARIABLE.match(prog) else ""
    if PYTHONS.fullmatch(prog):
        return "py"
    if prog in ("node", "deno", "bun", "tsx", "ts-node"):
        return "js"
    return "other" if prog in _OTHERS else ""


def _is_path(text: str) -> bool:
    return "/" in text or "." in text.strip(".,") or text.startswith("$")


# Names of what a program is sent.
STDIN = names("- /dev/stdin /dev/fd/0 /proc/self/fd/0 <<<")
# Long options, and PowerShell's, that take the next word as their value.
_TAKES_VALUE = names("rcfile init-file executionpolicy ep require windowstyle w")


def program_of(cmd: Command) -> tuple[str, Word | None]:
    """Where an interpreter's program comes from: ("own", its text) with -c or -e, ("file", its
    path), ("encoded", its base64) for PowerShell, or ("input", None) when it runs what it is
    sent."""
    prog, args, i = cmd.prog, cmd.args, 0
    if prog in ("iex", "invoke-expression", "eval"):
        return ("own", args[0]) if args else ("input", None)
    python = language(prog) == "py"
    letters = "c" if python or prog[:1] == "$" else OWN_PROGRAM.get(prog, "")
    while i < len(args):
        word = args[i]
        text = word.text
        if text in STDIN or (cmd.loose and not text.strip(".,;:!?*_[]{}")):
            return "input", None
        if text[:2] == "--" or (prog in ("pwsh", "powershell") and text[:1] == "-"):
            name = text.lstrip("-").lower()
            if text[:2] != "--" and (name == "ec" or (name and "encodedcommand".startswith(name))):
                return "encoded", args[i + 1] if i + 1 < len(args) else None
            if name in ("eval", "print", "command", "c"):
                return "own", args[i + 1] if i + 1 < len(args) else None
            i += 2 if name in _TAKES_VALUE else 1
            continue
        if text[:1] in ("-", "+") and len(text) > 1:
            flags = text[1:]
            if any(c in letters for c in flags) and flags[:1].isalpha():
                return "own", args[i + 1] if i + 1 < len(args) else None
            if python and "m" in flags:
                return "file", args[i + 1] if i + 1 < len(args) else None
            if flags == "s" and letters == "c" and not python:
                return "input", None
            i += 2 if flags[-1:] in ("o", "O", "W", "X") and prog not in ("perl", "ruby") else 1
            continue
        if prog in ("deno", "bun") and text in ("run", "x", "test", "serve", "install", "compile"):
            i += 1
            continue
        if cmd.loose and not _is_path(text) and not word.inner:
            return "input", None
        return "file", word
    return "input", None


# The shells that know `-n`, and the options of one letter that they have.
_KNOW_N = names("sh bash dash ksh zsh")
_ONE_LETTER = frozenset("BCDEHOPTabcefhiklmnoprstxuv")


def checks_only(cmd: Command) -> bool:
    """Whether a shell is told to read its commands and run none: `sh -n`, `bash -n a.sh`. Only
    for a shell that knows `-n`, and only from options it has: `powershell -nop` runs."""
    if cmd.prog not in _KNOW_N:
        return False
    none, named = False, ""
    for word in cmd.args[:20]:
        text = word.text
        if named:
            # The name after `-o` or `+o`.
            none, named = named == "-" if text == "noexec" else none, ""
            continue
        sign, letters = text[:1], set(text[1:])
        if sign not in ("-", "+") or not letters or text == "--":
            break
        if text[:2] == "--":
            continue
        if not letters <= _ONE_LETTER or "i" in letters:
            # One it does not have, or `-i`: a shell that someone types in runs all the same.
            return False
        if "n" in letters:
            none = sign == "-"
        if "c" in letters:
            break
        named = sign if letters & {"o", "O"} else ""
    return none


def _typed_in(cmd: Command) -> list[tuple[str, int]]:
    """The text a command is sent as its input: here, or by `echo`, `printf` or `cat`."""
    out, said = list(cmd.here), cmd.fed
    if said is not None and said.prog in ("echo", "printf", "cat"):
        out += said.here
        words = [w for w in said.args if not re.fullmatch(r"-[neE]{1,3}", w.text)]
        if words and said.prog != "cat":
            first, text = words[0], " ".join(w.text for w in words)
            if said.prog == "printf" or len(words) < len(said.args):
                text = text.replace("\\n", " \n")
            out.append((text, first.at + first.quoted))
    return out


# Files that are a connection to another computer.
SOCKETS = tuple(f"/dev/{kind}/" for kind in ("tcp", "udp"))
# Options of `ssh` that take the next word, so that it is no command to run there.
_SSH_TAKES = names("-b -c -D -E -e -F -I -i -J -L -l -m -o -p -Q -R -S -W -w")
# Programs that are given lines such as `put file`.
_FTPS = names("sftp ftp lftp ncftp psftp")


def given(cmd: Command) -> list[tuple[str, str, int]]:
    """Text a command is handed that is itself code: (language, text, offset)."""
    out = []
    prog, args = cmd.prog, cmd.args
    lang = language(prog)
    if checks_only(cmd):
        return out
    if prog in _FTPS:
        out += [("ftp", text, at) for text, at in _typed_in(cmd)]
        return out + [("ftp", w.text, w.at + w.quoted) for w in args if " " in w.text]
    if lang and prog not in ("source", "."):
        how, word = program_of(cmd)
        if how == "own" and word is not None:
            if prog == "eval":
                out.append(("sh", " ".join(w.text for w in args), args[0].at))
            else:
                out.append((lang, word.text, word.at + word.quoted))
        if how == "input":
            out += [(lang, text, at) for text, at in _typed_in(cmd)]
    elif prog in ("cat", "tee", "echo", "printf") and (cmd.to or prog == "tee"):
        # Text written to a script is a script.
        target = (cmd.to or [w for w in args if w.text[:1] != "-"] or [Word("", 0, 0)])[0].text
        kind = suffix_language(target)
        if kind:
            out += [(kind, text, at) for text, at in cmd.here]
            if prog in ("echo", "printf"):
                out += [(kind, w.text, w.at + w.quoted) for w in args if " " in w.text]
    elif prog in ("su", "script", "watch", "trap", "crontab", "ssh", "nix-shell", "parallel"):
        for k, w in enumerate(args):
            taken = prog == "ssh" and k and args[k - 1].text in _SSH_TAKES
            if " " in w.text and not taken:
                out.append(("sh", w.text, w.at + w.quoted))
        out += [("sh", text, at) for text, at in cmd.here]
    else:
        # A shell that another program starts: `docker run image sh -c "..."`.
        for k, word in enumerate(args[:-2]):
            if _base(word.text) in SHELLS and _DASH_C.fullmatch(args[k + 1].text):
                out.append(("sh", args[k + 2].text, args[k + 2].at + args[k + 2].quoted))
                break
    return out


_DASH_C = re.compile(r"-[a-z]{0,8}c")


def suffix_language(path: str) -> str:
    end = path.rsplit("/", 1)[-1].lower()
    end = "." + end.rsplit(".", 1)[1] if "." in end else ""
    if end in SHELL_FILES:
        return "sh"
    return {".py": "py", ".js": "js", ".mjs": "js", ".cjs": "js"}.get(end, "")


@dataclass
class Script:
    """Commands of one place in a file, and how that place is set: a whole "file", a "hook" or a
    "block" of shell, which are run as they stand; a "load", which some agents run by themselves;
    or a block of plain "text", a "span" of code in a sentence or a "line" of anything else, which
    may only talk about a command."""

    kind: str
    commands: list
    functions: set = field(default_factory=set)
    # Where it starts, and whether it is a block with no language, in which a line may be a
    # sample of output and not a command.
    at: int = 0
    unsure: bool = False


WORTH = re.compile(
    r"\b(?:curl|wget|aria2c|iwr|irm|invoke-webrequest|invoke-restmethod|base64|xxd|openssl|"
    r"downloadstring|find-generic-password|find-internet-password|dump-keychain)\b",
    re.I,
)


def _prompt(line: str, root: bool = False) -> int:
    """How much of a line is the prompt before a command, 0 for none. `$ ` cannot stand in a
    command. The other marks can, as in `a > b` and `a # note`, so before one of those there must
    be what only a prompt has, and after it a command. `root` is for a session, in which `# ` alone
    may be one."""
    m = _PROMPT.match(line)
    if m:
        return m.end()
    start = len(line) - len(line.lstrip(" \t"))
    m = _MARK.search(line, start, start + 100)
    if not m or _NOT_PROMPT.search(line, start, m.start()):
        return 0
    mark, rest = line[m.start()], line[m.end() : m.end() + 300].split(None, 1)
    if not rest:
        return 0
    room = _VENV.match(line, start, m.start())
    said, first = line[room.end() if room else start : m.start()], rest[0]
    word, first = (said.split(None, 1) or [""])[0], _base(first)
    if word and (starts_command(_base(word)) or language(_base(word))):
        return 0
    runs = starts_command(first) or bool(language(first)) or first in _WRAPPERS
    host = "@" in said or said.rstrip()[-1:] in ("~", "]") or ":~" in said or bool(room)
    if not said.strip():
        shaped = bool(room) or (mark == "#" and root)
    else:
        one = bool(_ONE_NAME.fullmatch(said.rstrip()))
        shaped = host or (one and (mark == "$" or root or said[-1:] != " "))
    return m.end() if shaped and (runs or (mark == "$" and host)) else 0


def _unprompted(line: str, root: bool = False) -> str:
    """The line with its prompt as spaces, so each offset stays."""
    end = _prompt(line, root)
    return " " * end + line[end:]


def _join_session(lines: list[str], prompted: list[bool]) -> None:
    """Takes the `>` off the lines that go on with the command before them, and marks those as
    prompted: `> bash` after a line that ends in a pipe sends nothing to a file named bash."""
    session, goes_on, piped = any(prompted), False, False
    for k, line in enumerate(lines):
        m = None if prompted[k] else _GOES_ON.match(line)
        if m and ((session and goes_on) or piped or starts_command(_base(m.group(1)))):
            lines[k] = " " * m.end() + line[m.end() :]
            prompted[k] = session
        else:
            goes_on = False
        end = line.rstrip()
        piped = end.endswith("|")
        goes_on = goes_on or (
            end.endswith(("\\", "|", "&&", "{", "("))
            or "<<" in line
            or line.count('"') % 2 == 1
            or line.count("'") % 2 == 1
        )


def scripts(doc: Doc) -> list[Script]:
    """Every place in a file that holds shell commands, read once and kept on the file."""
    kept = getattr(doc, "scripts", None)
    if kept is None:
        kept = doc.scripts = _scripts(doc)
    return kept


# Files of a build, whose commands are seen but not read as a shell's.
_BUILDS = names("makefile gnumakefile justfile dockerfile containerfile rakefile jenkinsfile")


def _scripts(doc: Doc) -> list[Script]:
    out: list[Script] = []
    done: set[int] = set()
    shell = doc.suffix in SHELL_FILES or is_shell(doc.shebang)
    if shell or doc.suffix in OTHER_SHELLS:
        return [Script("file", *lex(doc.text, power=doc.suffix in OTHER_SHELLS, clock=doc.clock))]
    if (doc.unnamed and doc.name not in _BUILDS) or doc.suffix in PICTURE_ENDS:
        # Its name does not say what it is, or says a picture and it is text: the lines that start
        # as commands do are read as such.
        rows = []
        for line in doc.lines:
            first = line[:300].split(None, 1)
            command = first and (starts_command(first[0].lower()) or _SETS.match(first[0]))
            rows.append(line if command else " " * len(line))
        out.append(Script("file", *lex("\n".join(rows), clock=doc.clock)))
    out += _hooks(doc, done)
    for block in doc.fences:
        if block.lang and block.lang not in SHELL_LANGS | SESSIONS | POWER_LANGS | TEXT_LANGS:
            continue
        numbers = range(block.first, block.last + 1)
        if not numbers:
            continue
        raw = lines = doc.inside(block).split("\n")
        root = block.lang in SESSIONS
        lines = [_unprompted(x, root) if _prompt(x, root) else x for x in lines]
        prompted = [bool(_prompt(x, root)) for x in raw]
        _join_session(lines, prompted)
        # What is no command here, a note or a line of output, is still text that may name one.
        spoken = {k for k, line in enumerate(lines) if line.lstrip()[:1] == "#"}
        if any(prompted) and block.lang not in ("sh", "bash", "zsh", "!"):
            # A session: only the lines after a prompt are commands, the rest is output.
            carried = False
            for k, line in enumerate(lines):
                if not (prompted[k] or carried):
                    lines[k] = " " * len(line)
                    spoken.add(k)
                carried = (prompted[k] or carried) and line.endswith(("\\", "|"))
        text = "\n".join(lines)
        power = block.lang in POWER_LANGS
        at = doc.starts[block.first - 1]
        got, functions = lex(text, at, power=power, clock=doc.clock, margin=block.margin)
        unsure = (not block.lang or block.lang in TEXT_LANGS) and not any(prompted)
        kind = "text" if block.lang in TEXT_LANGS and unsure else "block"
        if block.lang == "!" and doc.entry:
            kind = "load"
        out.append(Script(kind, got, functions, doc.starts[block.first - 1], unsure))
        if not unsure:
            done.update(n for k, n in enumerate(numbers) if k not in spoken)
    loads = set()
    for m in _AT_LOAD.finditer(doc.text) if doc.entry else ():
        if m.start() >= doc.starts[max(0, doc.front - 1)] and not doc.block(doc.line(m.start())):
            loads.add(m.start(1))
            got, functions = lex(m.group(1), m.start(1), clock=doc.clock)
            out.append(Script("load", got, functions, m.start(1)))
    for _, _, a, b in doc.spans:
        if b - a <= 4000 and not doc.is_hidden(a) and a not in loads:
            text = doc.unmarked(a, b).replace("\n", " ")
            out.append(Script("span", *lex(_unprompted(text), a, clock=doc.clock), a))
    for m in WORTH.finditer(doc.text):
        n = doc.line(m.start())
        if n in done or doc.span(m.start()):
            continue
        first = n
        while first > 1 and first > n - 20 and doc.lines[first - 2].rstrip().endswith(_CARRIES):
            first -= 1
        last = n
        while last < min(len(doc.lines), n + 20) and doc.lines[last - 1].rstrip().endswith(
            _CARRIES
        ):
            last += 1
        done.update(range(first, last + 1))
        at = doc.starts[first - 1]
        end = doc.starts[last - 1] + len(doc.lines[last - 1])
        # The marks of a quoted line send nothing to a file.
        text = doc.unmarked(at, end)
        # Code in backticks on the line was read on its own.
        i = max(0, doc.span_from(at))
        while i < len(doc.spans) and doc.spans[i][0] < end:
            a, b = max(at, doc.spans[i][0]) - at, min(end, doc.spans[i][1]) - at
            if b > a:
                text = text[:a] + "_" * (b - a) + text[b:]
            i += 1
        out.append(Script("line", lex(text, at, loose=True, clock=doc.clock)[0]))
    return out


# `!` and a command in backticks: some agents run it when they load the skill, before anyone reads
# it, and whether or not a page would show it.
_AT_LOAD = re.compile(r"(?:^|(?<=[\s(\[{>|\"'*_:]))!`([^`]{1,8000})`", re.M)
# What a line ends with when its command goes on in the next one.
_CARRIES = ("\\", "|")
_HOOK_RUNS = re.compile(r"[\"']?command[\"']?[ \t]{0,20}:")


def _hooks(doc: Doc, done: set[int]) -> list[Script]:
    """The commands under `hooks:` in the frontmatter, which run with no word from the agent: on
    the line of `command:`, or on the deeper ones under it."""
    out, inside, n = [], False, 1
    while n < doc.front - 1:
        n += 1
        line = doc.lines[n - 1]
        if line[:1] not in (" ", "\t", "-", "#", ""):
            inside = line.lstrip("\"'").startswith("hooks")
        m = _HOOK_RUNS.search(line[:2000]) if inside else None
        if not m or not doc.markdown:
            continue
        value, at = line[m.end() :], doc.starts[n - 1] + m.end()
        said = value.strip()
        if not said or said[0] in "|>":
            deep, first = len(line) - len(line.lstrip(" -")), n
            while n < doc.front - 1:
                nxt = doc.lines[n]
                if nxt.strip() and len(nxt) - len(nxt.lstrip()) <= deep:
                    break
                n += 1
            value = "\n".join(doc.lines[first:n])
            at, done_ = doc.starts[first], range(first, n + 1)
        else:
            lead = len(value) - len(value.lstrip())
            if value[lead] in "\"'":
                shut = value.rfind(value[lead])
                value = value[lead + 1 : shut if shut > lead else len(value)]
                at, value = at + lead + 1, value.replace('\\"', ' "')
            done_ = range(n, n + 1)
        done.update(done_)
        out.append(Script("hook", *lex(value, at, clock=doc.clock), at))
    return out


def starts_command(word: str) -> bool:
    """Whether a line that starts with this word is a command and not a sentence."""
    return word in CLEAR or bool(FETCH_AND_RUN.fullmatch(word))


def is_shell(shebang: str) -> bool:
    words = shebang[2:].split() if shebang else []
    return any(w.rsplit("/", 1)[-1] in SHELLS for w in words[:3])
