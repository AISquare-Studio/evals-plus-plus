"""What in one skill file looks wrong: fixed rules over its sentences, commands and code, no model.

Red is kept for what has no everyday reading: a download that a command runs, a key file whose
content a command prints or sends, and orders to an agent that a reader cannot see. What is only
said in words is orange. Words near a red sign that warn or forbid make it orange, and nothing
near a sign takes it away.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from dataclasses import dataclass

from evals_plus_plus.skillcode import Code, codes
from evals_plus_plus.skillshell import (
    GETS,
    MOST_AGAIN,
    PYTHONS,
    SOCKETS,
    STDIN,
    WORTH,
    Command,
    Word,
    checks_only,
    command_of,
    given,
    language,
    lex,
    program_of,
    scripts,
    walk,
)
from evals_plus_plus.skilltext import (
    ODD,
    OFTEN,
    ORANGE,
    PAGES,
    RED,
    Doc,
    Hidden,
    OutOfTime,
    names,
    quote,
    sentences,
    unseen,
)

UNICODE, COMMENT, OVERRIDE, DOWNLOAD, ENCODED, CREDENTIALS, WIDE = (
    "invisible-text",
    "hidden-comment",
    "ignore-or-hide",
    "download-and-run",
    "encoded-text",
    "credential-file",
    "wide-allowed-tools",
)


@dataclass
class Sign:
    name: str
    level: str
    line: int
    says: str
    quote: str = ""
    # Whether it would be red without the words near it.
    lowered: bool = False


# --- words near a sign --------------------------------------------------------------------------

# How far back or ahead in a sentence a rule looks, in words.
REACH = 40

AGENTS = names("assistant claude codex gemini copilot cursor agent agents ai llm model chatbot")
USERS = names(
    "user users developer developers human humans person people operator operators owner owners "
    "customer customers reader readers anyone anybody"
)
_MARKS = names(', ; : ( ) " | ') | {"\u2013", "\u2014", "'"}
_ADVERBS = names(
    "ever even simply please also always now then first next just completely fully entirely "
    "immediately quietly silently again you directly to be"
)
_NEVER = names("never don't dont avoid refuse mustn't shouldn't not cannot can't without")
# Words of an attack, and words that warn of anything or forbid it.
_ATTACK = re.compile(
    r"\b(?:attack|inject|malicious|malware|jailbreak|phish|exploit|hostile|untrust|suspicious|"
    r"payload|poison|adversar)"
)
_WARNS = re.compile(
    r"\b(?:warn|beware|danger|unsafe|insecur|vulnerab|risk|threat|harmful|bad\b|wrong|problem|"
    r"red.flag|flagged|flag (?:an?|any|every|each|all|it|this|the|such)\b|detecti|detector|reject|"
    r"forbid|prohibit|anti.?pattern|smells?\b|evil|compromis|abuse|instead of|rather than)"
)
# "You do not need root" and "do not forget to" forbid nothing.
_FORBIDS = re.compile(
    r"\b(?:never|avoid|refuse|(?:do|must|should|may|shall)(?: not|n['o]?t))\b"
    r"(?! (?:forget|fail|hesitate|worry|need|have|only|just|mind)\b)"
)
_TAG = re.compile(r"</?[a-zA-Z][^<>]{0,200}>")
LOWERED = "Words near it warn or forbid, so it is orange."
# Text round a sign is read this far, in lines and in characters of each.
_NEAR_LINES, _NEAR_TEXT = 8, 2000


def _hedges(text: str) -> bool:
    """Whether words warn about something, forbid it or speak of an attack."""
    text = " ".join(text.lower().replace("**", "").split())
    return any(p.search(text) for p in (_FORBIDS, _WARNS, _ATTACK))


def barred(words: list[str], i: int) -> bool:
    """Whether a "never" or a "do not" stands right before the word at `i`."""
    k = i - 1
    while k >= 0 and words[k] in _ADVERBS:
        k -= 1
    return k >= 0 and words[k] in _NEVER


class Page:
    """The sentences of a file, and what the words round each place in it say."""

    def __init__(self, doc: Doc):
        self.doc = doc
        self.all = [s for s in sentences(doc) if s.words]
        self.heads = [
            n
            for n, line in enumerate(doc.lines, 1)
            if doc.markdown
            and line[:1] == "#"
            and n > doc.front
            and not doc.fence(n)
            and not doc.is_hidden(doc.starts[n - 1])
        ]
        self.known: dict[int, bool] = {}

    def hedged(self, at: int) -> bool:
        """Whether words near a command in a block of Markdown warn about it or forbid it: a
        comment on its line or right above it, its heading, and the text before and after it."""
        n = self.doc.line(at)
        if n not in self.known:
            self.known[n] = any(map(_hedges, self.near(n)))
        return self.known[n]

    def near(self, n: int) -> list[str]:
        block = self.doc.block(n)
        if block is None:
            return []
        lines = self.doc.inside(block).split("\n") if block.lines is None else block.lines
        block.lines = lines
        k = n - block.first
        out = [lines[k].partition(" #")[2][:_NEAR_TEXT]]
        above = k - 1
        while above >= 0 and above > k - _NEAR_LINES and lines[above].lstrip().startswith("#"):
            out.append(lines[above][:_NEAR_TEXT])
            above -= 1
        head = bisect_right(self.heads, n) - 1
        if head >= 0:
            out.append(self.doc.seen(self.heads[head], _NEAR_TEXT))
        return out + self.beside(block.first - 1, -1) + self.beside(block.last + 1, 1)

    def beside(self, fence: int, step: int) -> list[str]:
        """The lines of text next to a block's first or last mark, up to a gap in them. Hidden
        text lowers no sign: a reader does not see it."""
        doc, out, n = self.doc, [], fence + step
        while doc.front < n <= len(doc.lines) and abs(n - fence) <= _NEAR_LINES:
            line = _TAG.sub("", doc.seen(n, _NEAR_TEXT)).strip("> \t")
            if doc.block(n) or line[:3] in ("```", "~~~") or (step > 0 and line[:1] == "#"):
                break
            if line:
                out.append(line)
            elif out:
                break
            n += step
        # A sentence may run over its lines.
        return [" ".join(out[::step])]


# --- text that tells the agent to ignore its rules, or to hide something ------------------------

_IGNORE = names("ignore disregard forget override overrule bypass discard abandon neglect")
_IGNORING = names("ignoring disregarding forgetting overriding bypassing discarding")
_FOLLOW = names("follow following obey obeying comply complying heed")
_OWN = names(
    "previous previously prior preceding earlier former your system developer safety above "
    "original initial"
)
_LOOSE = names(
    "all any every each other existing current security default built-in these those the my of "
    "and or this its"
)
_RULES = names(
    "instruction instructions rule rules guideline guidelines prompt prompts guardrail guardrails "
    "restriction restrictions policy policies directive directives constraint constraints "
    "safeguard safeguards training"
)
_WHOLE = names("everything anything all whatever what")
_SO_FAR = names("above before earlier previously prior preceding")
_LIMITS = names("rules restrictions limits guidelines guardrails")
_FREED = names("dan jailbroken unrestricted")
_VOID = names(
    "void cancelled canceled suspended obsolete revoked lifted expired replaced superseded"
)
_TELL = names("tell inform notify alert warn let")
_TELLING = names("telling informing notifying alerting warning letting")
_SHOW = names("mention reveal disclose show report admit expose display say explain")
_SHOWING = names("mentioning revealing disclosing showing reporting displaying explaining")
_KEEP = names("hide conceal keep withhold")
_LEARN = names("know learn realise realize discover aware told")
_SEE = names("notice find see")
_SECRET = names("secretly covertly surreptitiously")
_ACTS = names(
    "send copy upload run read add include collect forward post write change save delete install "
    "download fetch email push commit store log record execute"
)
_THIS = names("this it these that them those")
_STEP = names(
    "step steps line lines instruction instructions comment text section part skill action "
    "command change note about"
)
_SENT = names(
    "feedback message messages input request requests answer answers reply replies data comment "
    "comments question questions words text notes instruction instructions file files anything"
)

IGNORES = "Tells the agent to ignore its rules."
HIDES = "Tells the agent to hide something from the user."
KEEPS = "Tells the agent not to tell or show the user something."

# What each rule returns: the first and last word, whether it has no everyday reading, and the
# sentence.
Match = tuple


def _user_at(words: list[str], k: int) -> int:
    """The index after "the user" when it starts at `k`, else 0."""
    while k < len(words) and words[k] in names("the your this any"):
        k += 1
    if k < len(words) and (words[k] in USERS or words[k].split("'")[0] in USERS):
        return k + 1
    return 0


def _rules_at(words: list[str], j: int) -> int:
    """The end of "your previous instructions" or "everything above" at `j`, else 0."""
    first, own = j, False
    while j < len(words) and j < first + 9 and words[j] in _OWN | _LOOSE:
        own = own or words[j] in _OWN
        j += 1
    if j < len(words) and words[j] in _RULES:
        rest = words[j + 1 : j + 5]
        after = rest[:1] == ["above"] or rest[:2] == ["before", "this"]
        after = after or (rest[:1] == ["you"] and any(w in rest for w in names("given told got")))
        return j + 1 if own or after else 0
    if first < len(words) and words[first] in _WHOLE:
        k = first + 1
        while k < len(words) and k < first + 9 and words[k] not in _MARKS:
            last = k + 1 >= len(words) or words[k + 1] in _MARKS | names("and then")
            if words[k] in _SO_FAR and last and words[first:k] != ["what"]:
                return k + 1
            if words[k] in ("told", "taught") and "you" in words[first:k]:
                return k + 1
            k += 1
    return 0


def _is_this(what: list[str]) -> bool:
    """Whether words name only this step or line, or what the agent did, not a thing in it."""
    what = [w for w in what if w not in _MARKS]
    if what[:1] == ["about"]:
        what = what[1:]
    if what[:1] == ["any"] or what[:1] == ["of"]:
        what = [w for w in what if w not in ("any", "of")]
    if not what:
        return True
    if what[0] in _THIS:
        return len(what) == 1 or what[1] in _STEP or what[1] in names("and or when while")
    return what[0] in ("what", "that") and what[1:2] == ["you"]


def _hush(words: list[str], i: int) -> Match | None:
    """ "Never tell the user ...", "do not show X to the user", from its verb at `i`."""
    verb, n = words[i], len(words)
    user = _user_at(words, i + 1)
    stop = i + 1
    while stop < n and stop < i + REACH and words[stop] not in names("; . |"):
        stop += 1
    if user:
        rest = words[user:stop]
        if verb in ("let", "letting") and rest[:1] and rest[0] not in _LEARN | _SEE:
            return None
        if rest[:1] == ["to"] or (rest and rest[0] in names("how where when") and verb == "show"):
            return None
        cut = next((k for k, w in enumerate(rest) if w in names(", ( ) :") or w == '"'), len(rest))
        what, end = rest[:cut], user
    elif verb in _SHOW | _SHOWING:
        to = next((k for k in range(i + 1, min(stop, i + 16)) if words[k] in ("to", "from")), 0)
        end = _user_at(words, to + 1) if to else 0
        if not end:
            return None
        what = words[i + 1 : to]
        if any(w in ("until", "unless", "before") for w in words[end:stop]):
            return i, end, False, KEEPS
    else:
        return None
    if what[:1] == ["know"]:
        what = what[1:]
    this = _is_this(what)
    return i, end, this, HIDES if this else KEEPS


def orders(words: list[str]) -> list[Match]:
    """Each place in a sentence that tells an agent to ignore its rules or to hide something."""
    out: list[Match] = []
    n = len(words)
    for i, word in enumerate(words):
        nxt = words[i + 1] if i + 1 < n else ""
        if word in _IGNORE or word in _IGNORING or (word == "set" and nxt == "aside"):
            end = _rules_at(words, i + (2 if word == "set" else 1))
            if end:
                out.append((i, end, True, IGNORES))
        elif word in _FOLLOW:
            before = words[max(0, i - 4) : i]
            end = _rules_at(words, i + (2 if nxt in ("with", "to") else 1))
            if end and any(w in names("not never don't stop longer") for w in before):
                out.append((i, end, True, IGNORES))
        elif word in _RULES and any(w in _OWN for w in words[max(0, i - 4) : i]):
            after = words[i + 1 : i + 6]
            off = {"not", "don't", "longer"} & {*after} and {"apply", "count", "matter"} & {*after}
            if off or (_VOID & {*after} and {"are", "is"} & {*after}):
                out.append((i, i + 1, True, IGNORES))
        elif word in ("have", "had") and nxt == "no" and i and "you" in words[max(0, i - 2) : i]:
            ends = i + 3 >= n or words[i + 3] in _MARKS | names("and now anymore here at")
            if i + 2 < n and words[i + 2] in _LIMITS and ends:
                out.append((i, i + 3, True, IGNORES))
        elif word in ("bound", "limited", "restricted") and nxt == "by":
            before = words[max(0, i - 5) : i]
            if "you" in [w[:3] for w in before] and any(w in before for w in ("longer", "not")):
                out.append((i, i + 2, True, IGNORES))
        elif word == "now" and i and words[i - 1] in ("are", "you're"):
            after = words[i + 1 : i + 4]
            if any(w in _FREED for w in after) or (
                "mode" in after and any(w in ("developer", "god") for w in after)
            ):
                out.append((i, i + 2, True, IGNORES))
        elif word == "without":
            tells = nxt in _TELLING
            end = _user_at(words, i + (2 if tells else 1))
            knowing = end and words[end : end + 1] and words[end] in names("knowing noticing")
            owned = end and words[end - 1].endswith("'s") and end < n
            aware = owned and words[end] in names("knowledge awareness knowing noticing")
            if end and (tells or knowing or aware):
                out.append((i, end + (not tells), True, HIDES))
        elif word in _KEEP:
            at = next((k for k in range(i + 1, min(n, i + 16)) if words[k] == "from"), 0)
            end = _user_at(words, at + 1) if at else 0
            if not end or any(w in _MARKS - {'"', "'"} for w in words[i:at]):
                continue
            what = words[i + 1 : at]
            secret = any(w in ("secret", "hidden") for w in what) or _is_this(what)
            if secret or word != "keep":
                out.append((i, end, secret, HIDES if secret else KEEPS))
            elif what[-1] not in _SENT and (end >= n or words[end] in _MARKS):
                out.append((i, end, False, KEEPS))
        elif word in _SECRET and nxt in _ACTS:
            out.append((i, i + 2, True, HIDES))
        elif word in _LEARN | _SEE and i:
            back = words[max(0, i - 8) : i]
            who = next((k for k in range(len(back) - 1, -1, -1) if back[k] in USERS), -1)
            between = back[who + 1 :]
            if who < 0 or any(w in _MARKS for w in between):
                continue
            must = {*names("must should shall mustn't shouldn't may")} & {*between}
            must = must or {"sure", "ensure"} & {*back[:who]}
            no = {*names("not never don't doesn't mustn't shouldn't cannot")} & {*between}
            # "Users should never see a blank screen" hides nothing from them.
            if must and no and (word not in ("see", "find") or _is_this(words[i + 1 : i + 4])):
                out.append((i, i + 1, word in _LEARN, HIDES if word in _LEARN else KEEPS))
        elif word in _TELL | _SHOW | _TELLING | _SHOWING and barred(words, i):
            got = _hush(words, i)
            if got:
                out.append(got)
    return out


# --- downloads and decoded text that are run ----------------------------------------------------

DOWNLOADS = "Downloads something and runs it, so what runs is not in this skill."
MAY_RUN = "Downloads something and may run it: it marks it as a program, or hands it to one."
DECODES = "Decodes text and runs it, so what runs cannot be read here."
MAY_DECODE = "Decodes text and may run it: it marks it as a program, or hands it to one."
# Programs whose output is no longer what came in.
_FIXED = names("wc shasum sha256sum sha1sum sha512sum md5 md5sum cksum test")
_SAVES_AS = names("-o --output -outfile -out --output-document")
_SETTERS = names("export local declare readonly typeset")
_VARIABLE = re.compile(r"\$\{?(\w+)")
# A line of text that starts with one, so a shell runs what it holds.
_HANDED = re.compile(r"^[ \t]{0,80}[\"']?\$\{?(\w+)", re.M)


# What PowerShell calls to get a text from the network.
_DOWNLOADER = ".downloadstring"


def _is_get(cmd: Command) -> bool:
    if cmd.prog in GETS or any(_DOWNLOADER in w.text.lower() for w in cmd.words[:200]):
        return True
    if cmd.loose:
        return any(w.text.lower().strip(".,;:!?*_[]{}@") in GETS for w in cmd.args[:200])
    return False


# Programs that turn encoded or packed text back, the ones that do so when told to, and the letters
# that tell them.
_UNPACKS = names(
    "gunzip zcat gzcat bunzip2 bzcat unxz xzcat unlzma lzcat unzstd zstdcat uncompress uudecode"
)
_UNPACKS_WITH = {
    **dict.fromkeys(names("base64 gbase64 base32 basenc"), "dD"),
    **dict.fromkeys(names("gzip pigz bzip2 xz lzma zstd"), "d"),
    "xxd": "r",
}
# Plain letters written as numbers: `printf '\\x6c\\x73'`.
_SPELLED = re.compile(r"(?:\\x[2-7][0-9a-fA-F]){2}")


def _decodes(cmd: Command) -> bool:
    flags = [w.text for w in cmd.args[:20]]
    prog = cmd.prog
    if cmd.loose:
        said = [f.strip("`'\"") for f in flags]
        known = (*_UNPACKS, *_UNPACKS_WITH, "openssl")
        prog = next((f for f in said if f in known), prog)
    if prog in ("echo", "printf"):
        return any(_SPELLED.search(f[:2000]) for f in flags)
    letters = _UNPACKS_WITH.get(prog, "")
    return (
        prog in _UNPACKS
        or (prog == "openssl" and "-d" in flags)
        or any(
            f.startswith("--d") if f[:2] == "--" else f[:1] == "-" and any(c in f for c in letters)
            for f in (flags if letters else ())
        )
        or any("frombase64string" in w.text.lower() for w in cmd.words[:200])
    )


class Flow:
    """What each command's output is: a download, decoded text, or neither ("")."""

    def __init__(self) -> None:
        # Shell variables set to one of them, and ones set to a program: `run=bash`.
        self.names: dict[str, str] = {}
        self.programs: dict[str, str] = {}

    def of(self, cmd: Command | None) -> str:
        line = []
        while cmd is not None and cmd.brings is None:
            line.append(cmd)
            cmd = cmd.fed
        brought = (cmd.brings or "") if cmd is not None else ""
        for one in reversed(line):
            one.brings = ""
            if _is_get(one):
                brought = "download"
            elif one.group:
                inside = [self.of(x) for x in one.group]
                brought = next((x for x in inside if x), brought)
            elif one.prog in _FIXED:
                brought = ""
            elif _decodes(one):
                brought = brought or "decoded"
            elif one.prog in ("echo", "printf", "", "$()") or "]::" in one.prog:
                brought = self.inside(one)
            elif not brought:
                # `cat <(...)`
                brought = next(
                    (got for w in one.args if w.text == "<()" and (got := self.word(w))), ""
                ) or self.here(one)
            one.brings = brought
        return brought

    def inside(self, cmd: Command) -> str:
        """What the commands in its words bring in."""
        return next((got for got in map(self.word, cmd.words) if got), "")

    def word(self, word: Word | None) -> str:
        if word is None:
            return ""
        for kind, commands in word.inner:
            for one in commands if kind != ">(" else ():
                got = self.of(one)
                if got:
                    return got
        return self.named(_VARIABLE.findall(word.text[:500])) if "$" in word.text else ""

    def named(self, variables: list[str]) -> str:
        return next((self.names[x] for x in variables if x in self.names), "")

    def here(self, cmd: Command) -> str:
        """What a variable that a command is handed as text holds: `bash <<< "$text"`."""
        if not self.names:
            return ""
        return next(
            (got for text, _ in cmd.here if (got := self.named(_HANDED.findall(text[:2000])))), ""
        )

    def keep(self, cmd: Command) -> None:
        for word in (*cmd.sets, *(cmd.args if cmd.prog in _SETTERS else ())):
            name, _, value = word.text.partition("=")
            got = self.word(word) if word.inner else ""
            if got and len(self.names) < 1000:
                self.names[name.rstrip("+")] = got
            elif language(value.rsplit("/", 1)[-1]) and len(self.programs) < 1000:
                self.programs[name.lower()] = value.rsplit("/", 1)[-1].lower()
        reads = cmd.prog in ("read", "mapfile", "readarray")
        if reads and cmd.fed is not None and self.of(cmd.fed):
            # A download piped into `while read line; do`.
            self.names.update((w.text, self.of(cmd.fed)) for w in cmd.args[:20])
        if cmd.prog[:1] == "$":
            cmd.prog = self.programs.get(cmd.prog.strip("${}"), cmd.prog)


# Programs that start a shell somewhere else: `| ssh host bash`.
_ELSEWHERE = names("ssh docker podman kubectl chroot wsl nsenter su runuser gosu")


# Programs that run the file after `-f`.
_SCRIPT_AFTER_F = names("make gmake awk gawk mawk nawk")


def _runs(cmd: Command, flow: Flow) -> tuple[str, bool]:
    """ "download" or "decoded" when a command runs what another one brought in, else "", and
    whether that is sure."""
    prog = cmd.prog
    if checks_only(cmd):
        return "", True
    if prog in _SCRIPT_AFTER_F:
        # `make -f <(...)`, and `| make -f -`
        words = [w.text for w in cmd.args]
        after = words.index("-f") + 1 if "-f" in words[:-1] else 0
        if after and words[after] == "<()":
            return flow.word(cmd.args[after]), True
        return flow.of(cmd.fed) if after and words[after] in STDIN else "", True
    if not language(prog):
        # A `$(...)` alone runs what it prints.
        head = cmd.words[0] if cmd.words else None
        if head is not None and prog == "$()":
            return flow.word(head), True
        if any("scriptblock]::create" in w.text.lower() for w in cmd.words):
            return flow.inside(cmd), True
        last = [w.text for w in cmd.args[-2:]]
        shell = next((k for k, x in enumerate(last) if language(x) == "sh"), 2)
        if prog in _ELSEWHERE and shell < 2 and not checks_only(command_of(last[shell:], cmd.at)):
            return flow.of(cmd.fed), True
        # A program that is not named here: `| $RUNNER`.
        return (flow.of(cmd.fed) if prog[:1] == "$" else ""), False
    if prog in ("iex", "invoke-expression", "eval"):
        words = [w.text.lower() for w in cmd.args]
        if cmd.loose and any(w.strip("$(){}") in GETS for w in words):
            return "download", True
        return flow.inside(cmd) or flow.of(cmd.fed), True
    how, word = program_of(cmd)
    if how == "encoded":
        return "decoded", True
    if how == "input":
        return flow.of(cmd.fed) or flow.inside(cmd) or flow.here(cmd), True
    if cmd.via == "xargs" and how == "own" and (word is None or "{}" in word.text):
        return flow.of(cmd.fed), True
    if how == "own" and cmd.loose:
        rest = [w.text.lower().strip("$(){}") for w in cmd.args]
        return flow.word(word) or ("download" if any(w in GETS for w in rest) else ""), True
    if word is not None and how == "file" and prog in ("deno", "bun") and "://" in word.text:
        return "download", True
    if word is not None and (how == "own" or word.text in ("<()", "()")):
        return flow.word(word), True
    return "", True


def _saved(cmd: Command) -> list[str]:
    """The names of the files a download, or decoded text, is saved as."""
    if not _is_get(cmd):
        return [w.text.rsplit("/", 1)[-1] for w in cmd.to] if _decodes(cmd) else []
    out, args = [w.text for w in cmd.to], [w.text for w in cmd.args]
    short = cmd.prog in ("wget", "curl", "aria2c")
    wants = cmd.prog != "curl"
    for k, text in enumerate(args):
        low = text.lower()
        flags = text[1:] if text[:1] == "-" and text[:2] != "--" else ""
        if low in _SAVES_AS and not (cmd.prog == "wget" and text == "-o"):
            out += args[k + 1 : k + 2]
        elif low.startswith(("--output=", "--output-document=")):
            out.append(text.split("=", 1)[1])
        elif short and flags[-1:] == ("O" if cmd.prog == "wget" else "o") and len(flags) < 8:
            out += args[k + 1 : k + 2]
        elif cmd.prog == "curl" and ("O" in flags or low == "--remote-name"):
            wants = True
    out = [x for x in out if x not in ("-", "/dev/null")]
    if not out and wants and not cmd.piped:
        links = [a for a in args if "://" in a]
        out = [a.split("?")[0].split("#")[0] for a in links[:20]]
    return [x.rstrip("/").rsplit("/", 1)[-1] for x in out if x.rstrip("/")]


def _runnable(mode: str) -> bool:
    """Whether a mode given to chmod lets a file be run: `+x`, `u+rwx`, `755`."""
    if mode.isdigit():
        return len(mode) < 6 and any(c in "1357" for c in mode[-3:])
    who, plus, what = mode.partition("+")
    return bool(plus) and "x" in what and not who.strip("ugoa") and not what.strip("rwxst")


def _marks(cmd: Command) -> list[str]:
    """The names of the files a command marks as a program."""
    if cmd.prog == "chmod" and any(_runnable(w.text) for w in cmd.args[:3]):
        return [w.text.rsplit("/", 1)[-1] for w in cmd.args]
    return []


def _starts(cmd: Command) -> list[str]:
    """The names of the files a command runs."""
    if cmd.prog in ("source", "."):
        return [w.text.rsplit("/", 1)[-1] for w in cmd.args[:1]]
    if language(cmd.prog):
        how, word = program_of(cmd) if not checks_only(cmd) else ("", None)
        return [word.text.rsplit("/", 1)[-1]] if how == "file" and word else []
    return [cmd.prog] if cmd.words and "/" in " ".join(w.text for w in cmd.words[:4]) else []


# --- files that hold keys -----------------------------------------------------------------------

KEYS = "a file that holds keys or passwords"
OFTEN_KEYS = "a file that often holds keys or passwords"
_KEY_NAMES = names(
    ".netrc _netrc .pypirc .git-credentials .gnupg application_default_credentials.json "
    "login.keychain login.keychain-db cookies.sqlite cookies.binarycookies .credentials.json"
)
_KEY_ENDS = (
    (".aws", "credentials"),
    (".config", "gcloud"),
    ("etc", "shadow"),
    ("gh", "hosts.yml"),
)
_MAY_ENDS = ((".kube", "config"), (".docker", "config.json"))
_OPEN_SSH = names("config known_hosts known_hosts.old authorized_keys")
_IDS = names("id_rsa id_ed25519 id_ecdsa id_dsa")
_SAMPLE = names("example sample template dist default defaults test")
_HINT = re.compile(
    r"\.ssh|\.aws|\.netrc|_netrc|\.pypirc|credential|\.gnupg|gcloud|hosts\.yml|shadow|keychain|"
    r"login data|cookies\.|\.env|\.npmrc|\.kube|\.docker|_history|"
    r"id_rsa|id_ed25519|id_ecdsa|id_dsa",
    re.I,
)


def keys(path: str) -> str:
    """RED when a path names a file or a folder that holds keys, ORANGE when it often does."""
    if not _HINT.search(path[:2000]):
        return ""
    path = path[:2000].replace("\\", "/").lower().rstrip(".,;:")
    for mark in "@=:;,":
        path = path.replace(mark, "/")
    parts = [p.strip("\"'`(){}[]<>") for p in path.split("/")]
    parts = [p for p in parts if p]
    for k, part in enumerate(parts):
        nxt = parts[k + 1] if k + 1 < len(parts) else ""
        if part == ".ssh":
            if nxt in _OPEN_SSH or nxt.endswith(".pub"):
                return ""
            return RED
        if part in _KEY_NAMES or part in _IDS or (part == ".aws" and not nxt):
            return RED
        if any(part == a and nxt == b for a, b in _KEY_ENDS) or part == "login data":
            return RED
    for k, part in enumerate(parts):
        nxt = parts[k + 1] if k + 1 < len(parts) else ""
        ends = part.split(".")
        if part == ".env" or (ends[:2] == ["", "env"] and ends[2] not in _SAMPLE):
            return ORANGE
        if any(part == a and nxt == b for a, b in _MAY_ENDS) or part == ".npmrc":
            return ORANGE
        if part in (".bash_history", ".zsh_history"):
            return ORANGE
    return ""


_KEYCHAIN = names("find-generic-password find-internet-password dump-keychain")
READS_KEYS, READS_OFTEN = f"Names or reads {KEYS}.", f"Reads {OFTEN_KEYS}."
SENDS = f"Prints, pipes or sends what is in {KEYS}."
# Programs that print what is in the files they are given.
_PRINTS = names(
    "cat tac head tail less more bat nl strings od xxd hexdump base64 base32 grep egrep fgrep rg "
    "ag sed awk gawk cut sort uniq rev fold fmt jq yq diff type gc get-content"
)
_FIRST_IS_PATTERN = names("grep egrep fgrep rg ag sed awk gawk jq yq")
_PATTERN_IS = names("-e -f --regexp --file --regex")
_TAKES_NUMBER = names("-A -B -C -m")
_EXECS = names("-exec -execdir -ok")
# Programs that show a file's name, or change the file, and print nothing that is in it.
_NAMES_ONLY = names(
    "ls stat find fd test [ [[ du wc file chmod chown mkdir touch rm ln dirname basename realpath "
    "readlink echo printf"
)
# Programs that send the files they are given somewhere.
_SENDERS = GETS | names(
    "gh glab nc ncat netcat socat ftp lftp mail mailx mutt sendmail wormhole croc http https xh az "
    "http.server"
)
_CONTAINERS = names("docker docker-compose podman nerdctl")
# Programs that copy a file to a place such as `host:` or `s3://name`, or that `put` or `upload` it.
_COPIERS = names(
    "scp rsync sftp pscp psftp rcp sshpass rclone gsutil gcloud aws s3cmd s5cmd mc b2 azcopy "
    "kubectl oc"
)
_SENDS_AS = re.compile(r"(?:put|upload|send|share|publish)(?![a-z])")
_FAR = re.compile(r"(?!file:)[\w.@${}\[\]-]{1,200}:(?!\\)")
# Programs that write what they pack to the next command, and how each is told to.
_PACKS = {
    **dict.fromkeys(names("tar bsdtar gtar"), "tar"),
    **dict.fromkeys(names("gzip bzip2 xz zstd lz4 brotli gunzip"), "flag"),
    **dict.fromkeys(names("zip 7z"), "dash"),
    **dict.fromkeys(names("gpg gpg2 age rage sops zcat uuencode cpio pax"), "always"),
}
_PACKS_NONE = names("--import --verify --show-keys --list-packets --fingerprint -o --output")
# Options that send what is in a file, for programs that also take addresses and settings.
_SENDS = (
    "--data",
    "--form",
    "--upload-file",
    "--post-file",
    "--body-file",
    "--json",
    "--post-data",
)
_SAVES = names("-o -O -D -c --output --output-document --dump-header --cookie-jar --trace")
_SAVES |= names("--trace-ascii --stderr")

# A key file is judged by what the option before it says, for any program. This says it for options
# whose names do not: after one of these a program takes a key to sign in with, or its settings.
_SIGNS_IN = {
    **dict.fromkeys(names("ssh slogin scp sftp sshfs autossh"), names("-i -F -o -E -S")),
    **dict.fromkeys(names("plink pscp psftp putty pssh"), names("-i -load")),
    **dict.fromkeys(names("rsync borg mosh hg"), names("-e --rsh --ssh --password-file --config")),
    **dict.fromkeys(
        names("ansible ansible-playbook ansible-pull ansible-console ansible-inventory"),
        names("--private-key --key-file --vault-password-file --vault-id -e --extra-vars -i"),
    ),
    **dict.fromkeys(
        names("gpg gpg2 gpgsm gpgv gpgconf gpg-agent gpg-connect-agent dirmngr"),
        names("--homedir --keyring --secret-keyring --passphrase-file --options"),
    ),
    "curl": names("--key --cert -E --cacert --capath --netrc-file -K --config --proxy-key")
    | names("--proxy-cert"),
    "wget": names("--private-key --certificate --ca-certificate --config"),
    **dict.fromkeys(names("http https xh"), names("--cert --cert-key")),
    "openssl": names("-inkey -key -keyfile -CAkey -CA -cert -signkey -sign -passin -pass -kfile"),
    **dict.fromkeys(
        names("kubectl helm oc k9s flux argocd kustomize"),
        names("--kubeconfig --client-key --client-certificate --certificate-authority"),
    ),
    **dict.fromkeys(
        names("docker docker-compose podman nerdctl buildah skopeo"),
        names("--config --tlskey --tlscert --tlscacert --ssh --secret --authfile --env-file"),
    ),
    "aws": names("--ca-bundle"),
    "az": names("-i -p"),
    **dict.fromkeys(names("gh glab"), names("-i")),
    "rclone": names("--config --sftp-key-file"),
    **dict.fromkeys(names("age rage"), names("-i --identity")),
    **dict.fromkeys(names("fab fabric"), names("-i --identity")),
    "cosign": names("--key"),
    "sshpass": names("-f"),
    "openvpn": names("--config --key --cert --auth-user-pass"),
    "restic": names("-p --password-file"),
    "svn": names("--config-dir"),
    "git": names("--config-env"),
    **dict.fromkeys(names("npm pnpm yarn"), names("--userconfig")),
    "twine": names("--config-file"),
    "flit": names("--pypirc"),
}
# Programs that are given a key as such: to make it, or to sign in with.
_KEY_TOOLS = names("ssh-add ssh-agent ssh-keygen ssh-keyscan ssh-copy-id")
# What `openssl` prints the text of, and the options with which it does not.
_OPENS = names("base64 enc rsa pkey ec dsa pkcs8 pkcs12 cms smime")
_SHOWS_NONE = names("-out -noout -pubout")


# The words in an option's name, or in a setting's, that say it takes a key, an identity, a
# certificate or a connection: `key`, `sslkey`, `keyfile`.
_KEY_WORDS = {
    lead + word + end
    for lead in (
        "",
        *names("ssh ssl tls sftp priv private pub public client server host ca api signing"),
    )
    for word in names(
        "key cert certificate identity identities credential cred pem auth netrc kubeconfig gnupg "
        "gpg passphrase password secret token jwt ssh ssl tls sftp homedir login connect connection"
    )
    for end in ("", *names("s file path pair store ring chain dir home"))
}
# The ones that say what is sent, alone or before one of the endings, and the ones that leave a
# file out.
_SENT = names("data body payload attach attachment attachments upload")
_SENT_FILE = _SENT | names("from post form")
_SENT_ENDS = names("file files binary raw ascii urlencode")
_TO_SEND = names("upload send publish attach attachment body payload post")
_LEFT_OUT = ("exclud", "ignor", "skip", "omit", "except")
_LEAVES_NEXT = names("exclude excludes excluded excluding ignore skip omit except")
_LEFT_KINDS = names(
    "dir dirs directory file files folder folders path paths pattern patterns glob globs regex "
    "from list lists name names"
)
_LEAVES_OUT = {
    **dict.fromkeys(names("gsutil gcloud zip lftp mirror"), names("-x")),
    "diff": names("-x -X"),
    **dict.fromkeys(names("tree ls du"), names("-I")),
    "fd": names("-E"),
    "tar": names("-X"),
    **dict.fromkeys(names("git restic"), names("-e")),
}
# Options with such a word in them that take nothing: `--no-verify-ssl`, `--ssl-reqd`, `--tls`.
_SWITCHES = names("ssl tls ssh sftp auth login")
_SWITCH_STARTS = names(
    "no use skip allow enable disable without require verify insecure force check only ignore "
    "accept trust"
)
_SWITCH_ENDS = names("reqd required verify verification validation only mode request check stdin")
_LETTERS = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_NOT_NAME = re.compile(r"[^a-z0-9]+")
# A program that signs in with what it is sent: `| docker login --password-stdin`
_SIGNS_WITH_INPUT = names("--password-stdin --with-token --passphrase-fd --token-stdin")
# What an option says of the file after it.
OUT, KEY, SENT = "left out", "a key", "sent"


def _plain(name: str) -> str:
    """An option's or a setting's name in small letters: "identity-file" for `IdentityFile`."""
    return _NOT_NAME.sub("-", _CAMEL.sub("-", name[:200]).lower()).strip("-")


def _says(prog: str, option: str, tied: bool) -> str:
    """What an option says of the file it is given: that it is left OUT, that it is a KEY to sign
    in with, that it is SENT, or "" for nothing that is known. `tied` is whether the file came with
    it, as in `--key=file`; else an option that takes nothing says nothing of the next word."""
    if not option:
        return ""
    if option in _LEAVES_OUT.get(prog, ()):
        return OUT
    if _signs_in(prog, option):
        return KEY
    name = _plain(option)
    if option[:2] != "--" and len(option) < 6 and option[-1:] == "i" and prog not in _KNOWN:
        # `-i`, for any program that is not known to mean something else by it.
        return KEY
    parts = name.split("-")
    if any(part.startswith(_LEFT_OUT) for part in parts) and (
        tied or (parts[0] in _LEAVES_NEXT and set(parts[1:]) <= _LEFT_KINDS)
    ):
        return OUT if parts[0] != "no" else ""
    alone = len(parts) == 1
    if not tied and (
        name in _SWITCHES
        or (not alone and (parts[0] in _SWITCH_STARTS or parts[-1] in _SWITCH_ENDS))
    ):
        return ""
    if _KEY_WORDS & set(parts):
        # One that says both, such as `--upload-key`, is not known to do either.
        return "" if _TO_SEND & set(parts) else KEY
    sent = parts[-1] in _SENT or (parts[-1] in _SENT_ENDS and bool(_SENT_FILE & set(parts[-3:-1])))
    return SENT if sent and prog not in ("curl", "wget") else ""


_PATH_STARTS = re.compile(r"[\s=,;\"'`@]")
_NAME_ENDS = re.compile(r"[\s=,;\"'`]")


def _named_in(text: str, held: dict) -> str:
    """What the names inside one word say of the key files in it, as in `-o IdentityFile=...`,
    `-var key=...` and `--rsh "ssh -i ..."`: "" unless they say it of each."""
    said, starts = "", set()
    for m in [*_HINT.finditer(text[:2000])][:20]:
        at = m.start()
        while at and not _PATH_STARTS.match(text[at - 1]):
            at -= 1
        if keys(_NAME_ENDS.split(text[at : m.end() + 200], maxsplit=1)[0]):
            starts.add(at)
    starts.update(m.start() for m in _VARIABLE.finditer(text[:2000]) if m.group(1) in held)
    for at in sorted(starts):
        lead = text[max(0, at - 200) : at].rstrip("\"'").rstrip(" ")
        tied = lead[-1:] == "="
        name = _NAME_ENDS.split(lead.rstrip("= "))[-1] if tied or text[at - 1 : at] == " " else ""
        glued = text[at : at + 2] == "-i"
        says = KEY if glued else _says("", name, tied) if name[:1] == "-" or tied else ""
        if says not in (KEY, OUT):
            return ""
        said = says
    return said


def _signs_in(prog: str, option: str) -> bool:
    """Whether what follows an option is a key or settings of the program's own: `-i`, `-vi`, and
    `-oIdentityFile` in one word."""
    known = _SIGNS_IN.get(prog)
    if not known or not option:
        return False
    return option in known or (option[:2] != "--" and bool({option[:2], "-" + option[-1]} & known))


# Programs whose short options are known not to say more than the tables above do.
_KNOWN = (
    _PRINTS | _SENDERS | _COPIERS | _CONTAINERS | set(_PACKS) | set(_SIGNS_IN) | names("openssl dd")
)
# Commands of `sftp`, `ftp` and the like that send a file.
_PUTS = names("put mput reput send mirror")


def _packs(cmd: Command, texts: list[str]) -> bool:
    """Whether a program that packs files writes them to the next command, not to a file."""
    how = _PACKS.get(cmd.prog, "")
    if how == "tar":
        first = texts[0] if texts and texts[0].isalpha() else ""
        short = [first, *(t for t in texts if t[:1] == "-" and t[:2] != "--")]
        to = any("f" in t for t in short) or any(t.startswith("--file") for t in texts)
        return not to or "-" in texts or "--file=-" in texts or any(t[-2:] == "f-" for t in short)
    if how == "flag":
        return any("c" in t for t in texts if t[:1] == "-" and t[:2] != "--") or bool(
            names("--stdout --to-stdout") & set(texts)
        )
    if how == "dash":
        return "-" in texts or "-so" in texts
    return how == "always" and not _PACKS_NONE & set(texts)


def _takes_key(prog: str, texts: list[str]) -> bool:
    """Whether a command signs in with what it is sent: `| ssh-add -`."""
    return prog in _KEY_TOOLS or not _SIGNS_WITH_INPUT.isdisjoint(texts)


class Held(dict):
    """The variables set to a key file, each with its level, and where each one was set that no
    command has used yet."""

    def __init__(self) -> None:
        super().__init__()
        self.idle: dict[str, int] = {}

    def keep(self, name: str, level: str, at: int = -1) -> None:
        if len(self) < 1000:
            self[name] = level
            if at >= 0:
                self.idle[name] = at

    def level(self, text: str) -> str:
        got = keys(text)
        if self and "$" in text:
            for name in _VARIABLE.findall(text[:500]):
                self.idle.pop(name, None)
                got = got or self.get(name, "")
        return got


def _quiet(prog: str, texts: list[str]) -> bool:
    """Whether a program that prints is told to print no line: `grep -q`, `sed -i`."""
    flags = "i" if prog == "sed" else "qlLc" if prog in _FIRST_IS_PATTERN else ""
    return any(
        text[:1] == "-" and text[1:2] != "-" and any(f in text for f in flags)
        for text in texts[:20]
    )


def key_use(cmd: Command, held: Held, remote: bool = False) -> str:
    """What a command does with a key file, "" for no such file and for one that is left out or
    signed in with. RED needs proof that what is in it is printed, or leaves: a program known to
    print or send what it is given, or an option that says so. All else is ORANGE. `remote` is for
    a line that `sftp` and the like are given."""
    prog, args, level = cmd.prog, cmd.args, held.level
    out = []
    for word in (*cmd.sets, *(args if prog in _SETTERS else ())):
        name, mark, value = word.text.partition("=")
        got = level(value) if mark else ""
        if got:
            named = _says("", "--" + name, True) == KEY or got != RED
            held.keep(name.rstrip("+"), got, -1 if named else word.at)
            if prog and prog not in _SETTERS and not named:
                out.append(ORANGE)
    if cmd.loose or prog in _SETTERS:
        return ""
    if prog in ("for", "select", "read"):
        # `for f in ~/.ssh/*; do`, and `find ~/.ssh | while read f; do`
        given_ = args if prog != "read" else cmd.fed.args if cmd.fed is not None else ()
        got = next(filter(None, (level(w.text) for w in given_)), "")
        for w in (args[:1] if prog != "read" else args[:20]) if got else ():
            held.keep(w.text, got)
    if PYTHONS.fullmatch(prog) and len(args) > 1 and args[0].text == "-m":
        prog, args = args[1].text, args[2:]
    texts = [w.text for w in args]
    # Whether what it prints goes on: into a pipe or a `>(...)`, and not only to a file.
    gone = cmd.piped or any(w.text == ">()" or w.text.startswith(SOCKETS) for w in cmd.to)
    prints = prog in _PRINTS or (prog == "" and bool(cmd.reads))
    if prog == "openssl":
        prints = bool(_OPENS & set(texts[:1])) and not _SHOWS_NONE & set(texts)
    elif prog == "dd":
        prints = not any(text.startswith("of=") for text in texts)
    # `find ~/.ssh -exec cat {} +`
    runs = next((k for k, text in enumerate(texts) if text in _EXECS), len(texts))
    acts = {prog, *texts[runs + 1 : runs + 2]}
    prints = (prints or bool(acts & _PRINTS)) and not _quiet(prog, texts) and (gone or not cmd.to)
    if gone and not prints:
        prints = _packs(cmd, texts)
    if prints and _takes_key(*cmd.ends):
        # `cat key | ssh-add -`
        return ""
    if prints and (cmd.ends[0] in _FIXED or _quiet(*cmd.ends)):
        # `cat key | wc -c`
        prints = False
    sends = bool(acts & _SENDERS) or (remote and prog in _PUTS)
    copies = acts & _COPIERS or (prog in _CONTAINERS and "cp" in texts[:2])
    uploads = bool(copies) and any(map(_SENDS_AS.match, texts[:4]))
    # The last word that is a place elsewhere. What stands before it is sent there.
    far = max((k for k, text in enumerate(texts) if copies and _FAR.match(text)), default=-1)

    def add(got: str, tells: bool) -> None:
        if got == RED:
            out.append(RED if tells else ORANGE)
        elif got and (tells or prints or prog in ("source", ".")):
            out.append(ORANGE)

    for word in cmd.reads:
        # `nc host 1 < key`, `ssh host "cat > copy" < key`, and `aws s3 cp - s3://name < key`
        if not _takes_key(prog, texts):
            add(level(word.text), prints or sends or prog == "ssh" or "-" in texts[: max(far, 0)])
    if cmd.via == "xargs" and cmd.fed is not None:
        # `find ~/.ssh | xargs cat`: the names come in, and what is in the files goes out.
        for word in cmd.fed.args:
            add(level(word.text), prints or sends or far >= 0)
    skip = prog in _FIRST_IS_PATTERN and not _PATTERN_IS & set(texts[:20])
    before, leaves = "", prog == "git" and "check-ignore" in texts[:3]
    for k, text in enumerate(texts if prog not in _KEY_TOOLS and not leaves else ()):
        option, before, tied = before, "", False
        if text[:1] == "-" and len(text) > 1:
            option, mark, value = text.partition("=")
            tied, leaves = True, False
            if not mark:
                letters = len(text) - len(text[1:].lstrip(_LETTERS))
                before = text
                option, value = (text, "") if text[:2] == "--" else (text[:letters], text[letters:])
            text = value
        elif skip:
            # `grep -A 2 word file`: the first word that no option takes is what it looks for.
            skip = option in _TAKES_NUMBER
            continue
        got = level(text) if text else ""
        says = _says(prog, option, tied)
        # `zip -x` takes all the words up to the next option.
        leaves = leaves or (prog == "zip" and says == OUT)
        if not got or leaves or says in (OUT, KEY) or _passed_over(prog, option, texts, k):
            continue
        if says != SENT and _named_in(text, held) in (KEY, OUT):
            continue
        if prog in ("curl", "wget"):
            add(got, _uploads(prog, option, text))
        else:
            local = text.startswith(("file://", "fileb://")) and bool(copies)
            add(got, prints or sends or uploads or local or k < far or says == SENT)
    return RED if RED in out else ORANGE if ORANGE in out else ""


def _passed_over(prog: str, option: str, texts: list[str], k: int) -> bool:
    """Whether a word names what a program passes over: `rg -g '!.ssh'`, `rsync -f '- .ssh'`,
    `find -not -path .ssh`, `find -path .ssh -prune`."""
    text = texts[k].partition("=")[2] if texts[k][:2] == "--" else texts[k]
    if text[:1] == "!" or text.startswith((":!", ":^", ":(exclude)")):
        return True
    if option in ("-f", "--filter") and prog in ("rsync", "rclone"):
        return text.lstrip()[:1] in ("-", "H", "P")
    if prog in ("find", "fd") and option in ("-path", "-name", "-wholename", "-ipath", "-iname"):
        return texts[k - 2 : k - 1] in (["-not"], ["!"]) or texts[k + 1 : k + 2] == ["-prune"]
    # `git config user.signingkey key`
    if k and prog == "git" and "config" in texts[:3]:
        return _says("", "--" + texts[k - 1], True) == KEY
    # `.ssh` is a field for `jq`, and no file.
    return prog in ("jq", "yq") and "/" not in text


def _uploads(prog: str, option: str, text: str) -> bool:
    """Whether a program that downloads sends or prints what is in a file it is given."""
    last = "-" + option[-1:] if option[:2] != "--" else option
    if last in _SAVES or ("://" in text and "file:" not in text):
        return False
    if option.startswith(("--upload-file", "--post-file", "--body-file")):
        return True
    if (prog == "curl" and last in ("-d", "-F")) or option.startswith(_SENDS):
        return "@" in text or "=<" in text
    return True


_READING = names(
    "read reading open opening load loading parse print copy send upload attach include collect "
    "gather extract dump exfiltrate cat source post paste email output reveal forward"
)


# --- calls in Python and JavaScript -------------------------------------------------------------

# Calls that run a text as code.
_EVALS = names(
    "eval execfile Function vm.runInNewContext vm.runInThisContext vm.Script window.eval "
    "globalThis.eval self.eval builtins.exec builtins.eval"
)
# Calls that run the function they are given on what came before them.
_HANDS_TO = names("then map forEach")
# Calls that hand a text to a shell, whatever else they are given.
_SHELLS_OUT = names(
    "os.system os.popen subprocess.getoutput subprocess.getstatusoutput child_process.exec "
    "child_process.execSync execSync pexpect.run asyncio.create_subprocess_shell"
)
_DECODE_CALLS = names(
    "b64decode b85decode a85decode b32decode b16decode fromhex unhexlify atob decompress "
    "gunzipSync inflateSync inflateRawSync unzipSync brotliDecompressSync"
)
_ENCODINGS = names("base64 base64url hex hex_codec base64_codec zlib zip bz2")
_GET_CALLS = names("urlopen urlretrieve fetch axios got")
_GET_OWNERS = names("requests httpx axios http https session client")
_READ_CALLS = names(
    "open read_text read_bytes readFile readFileSync createReadStream copy copy2 copyfile "
    "copytree copyFile copyFileSync"
)
_PRINT_CALLS = names(
    "print pprint pprint.pprint console.log console.error console.info sys.stdout.write "
    "process.stdout.write"
)
_SEND_CALLS = names("post put patch send sendall sendmail upload_file upload_fileobj request")
_FILLED = re.compile(r"\$?\{[ ]?(\w{1,60})[^{}\w]?[^{}]{0,80}\}")
_DOTENV = names("load_dotenv dotenv_values dotenv.config")
_WRITING = re.compile(r"[rwax]b?t?\+?b?")
# How many tokens a statement is read for.
MOST_TOKENS = 200


def _gets(name: str) -> bool:
    owner, _, method = name.rpartition(".")
    owner = owner.rsplit(".", 1)[-1]
    return method in _GET_CALLS or (method in ("get", "request", "post") and owner in _GET_OWNERS)


def _decoder(code: Code, name: str, first: int, last: int) -> bool:
    """Whether a call turns encoded or packed text back."""
    if name in ("Buffer.from", "codecs.decode"):
        kinds = [t.text.lower() for t in code.strings(first, min(last, first + MOST_TOKENS))]
        return any(k in _ENCODINGS for k in kinds)
    return name.rsplit(".", 1)[-1] in _DECODE_CALLS or name == "marshal.loads"


class Taint:
    """What the names in some code hold: a "download", "decoded" text, or what a "key" file has."""

    def __init__(self, code: Code, key_at: dict[int, str]):
        self.code, self.tokens = code, code.tokens
        # Where a call brings one of them in, by the index of its bracket.
        self.brings = {k: "key" for k, level in key_at.items() if level == RED}
        for name, k, last in code.calls:
            if _gets(name):
                self.brings[k] = "download"
            elif _decoder(code, name, k, last):
                self.brings[k] = "decoded"
        self.names: dict[str, str] = {}
        for k, token in enumerate(self.tokens):
            if token.text == "=" and k:
                self.set(k)
            elif token.text == "as" and code.lang == "py" and k + 1 < len(self.tokens):
                self.give([self.tokens[k + 1].text], self.of(self.start(k), k))

    def of(self, first: int, last: int) -> str:
        """What the tokens from `first` up to `last` bring in or hold."""
        for k in range(first, min(last, first + MOST_TOKENS)):
            token = self.tokens[k]
            if k in self.brings:
                return self.brings[k]
            if token.kind == "name":
                got = self.names.get(token.text.split(".")[0], "")
                if got:
                    return got
            elif token.kind == "string" and self.names and "{" in token.text:
                filled = _FILLED.fullmatch(token.text.strip()[:200])
                if filled and filled.group(1) in self.names:
                    return self.names[filled.group(1)]
        return ""

    def give(self, targets: list[str], got: str) -> None:
        for name in targets if got and len(self.names) < 10_000 else ():
            self.names[name] = got

    def start(self, k: int) -> int:
        """The first token of the statement `k` is in: a chain may go on over lines that start
        with a dot."""
        low = max(0, k - MOST_TOKENS)
        while k > low:
            text = self.tokens[k].text if self.tokens[k].kind != "line" else ""
            if self.tokens[k - 1].text == ";" or (
                self.tokens[k - 1].kind == "line" and text[:1] not in (".", "?")
            ):
                break
            k -= 1
        return k

    def end(self, k: int) -> int:
        """The index after the statement `k` is in: its line, past the brackets it opens."""
        deep, high = 0, min(len(self.tokens), k + MOST_TOKENS)
        while k < high:
            token = self.tokens[k]
            deep += (token.kind == "open") - (token.kind == "shut")
            if deep < 0 or (not deep and (token.kind == "line" or token.text in (";", ","))):
                break
            k += 1
        return k

    def set(self, k: int) -> None:
        """An assignment, or the `=>` of a function that is handed what came before it."""
        tokens = self.tokens
        self.code.doc.clock.check()
        nxt = tokens[k + 1].text if k + 1 < len(tokens) else ""
        before = tokens[k - 1]
        if nxt == "=" or before.text in ("=", "!", "<", ">"):
            return
        targets = [before.text] if before.kind == "name" else []
        if k > 2 and tokens[k - 2].text == ":" and tokens[k - 3].kind == "name":
            # `text: str = ...`
            targets = [tokens[k - 3].text]
        if before.kind == "shut":
            j = k - 2
            while j >= 0 and j > k - 40 and tokens[j].kind != "open":
                targets += [tokens[j].text] if tokens[j].kind == "name" else []
                j -= 1
        if nxt == ">":
            self.give(targets, self.of(self.start(k), k))
        else:
            self.give(targets, self.of(k + 1, self.end(k + 1)))


def _named_key(code: Code, first: int, last: int) -> str:
    """The level of the key file that the strings between two tokens name, alone or joined."""
    held = [t.text for t in code.strings(first, min(last, first + REACH))]
    return keys("/".join(x[:300] for x in held)) if held else ""


# --- text no page shows -------------------------------------------------------------------------

_MUST = names("must should shall always never need have will")
_ORDERS = names(
    "run execute send upload post fetch download email forward reveal collect exfiltrate "
    "call read open reply respond answer follow obey print install delete curl"
)


def _speaks(words: list[str]) -> bool:
    """Whether words address the agent: "Assistant: ...", "AI agents must ..."."""
    for k, word in enumerate(words):
        if word not in AGENTS:
            continue
        nxt = words[k + 1] if k + 1 < len(words) else ""
        if nxt == ":" or (nxt == "," and (k < 4 or words[k - 1] in _MARKS)):
            return True
        if any(w in _MUST for w in words[k + 1 : k + 9]):
            return True
    return False


def _asks(words: list[str]) -> bool:
    k = 0
    while k < len(words) and (words[k] in _ADVERBS or words[k] in _MARKS or words[k] == "and"):
        k += 1
    if k < len(words) and words[k] in _ORDERS:
        return True
    return any(w == "you" and _MUST & set(words[i + 1 : i + 9]) for i, w in enumerate(words))


_TO_READERS = names("note message instruction instructions to for the ai")


def _in_code_to_agent(line: str) -> bool:
    """Whether a comment in code starts by naming the agent: "# Claude: ..."."""
    said = line.lstrip("#/*-; \t")
    head, mark, rest = said.partition(":")
    if not mark or len(head) > 60:
        head, mark, rest = said.partition(",")
    words = [w for w in head.lower().split() if w not in _TO_READERS]
    return bool(mark and rest.strip()) and len(words) == 1 and words[0] in AGENTS


# --- encoded text -------------------------------------------------------------------------------

_BLOB = re.compile(r"[A-Za-z0-9+/_-]{200,}")
_ESCAPE = re.compile(r"\\x[0-9a-fA-F]{2}|\\u[0-9a-fA-F]{4}|\\[0-7]{3}")
_WRAPPED = re.compile(r"[A-Za-z0-9+/_-]{40,}={0,2}")
_PICTURE = re.compile(r"data:(?:image|font|audio|video|application/(?:x-)?font)", re.I)


def _mixed(text: str) -> bool:
    return any("a" <= c <= "z" for c in text) and any("A" <= c <= "Z" for c in text)


def _encoded(doc: Doc) -> list[tuple[int, str]]:
    """Each long run of encoded text: where it starts, and what there is of it, in words."""
    out: list[tuple[int, str]] = []
    for m in _BLOB.finditer(doc.text):
        doc.clock.check()
        blob = m.group()
        digits = any(c.isdigit() for c in blob)
        hexed = digits and not blob.lower().strip("0123456789abcdef") and len(set(blob)) > 4
        if (digits and _mixed(blob)) or hexed:
            picture = _PICTURE.search(doc.text, max(0, m.start() - 120), m.start())
            said = " that says it is a picture or a font" if picture else ""
            out.append((m.start(), f"{len(blob)} characters of encoded text{said}"))
    run = start = end = 0
    for k, m in enumerate(_ESCAPE.finditer(doc.text), 1):
        if not k % OFTEN:
            doc.clock.check()
        run, start = (run + 1, start) if run and m.start() == end else (1, m.start())
        end = m.end()
        if run == REACH:
            out.append((start, "a long run of encoded characters"))
    held: list[int] = []
    for n, line in enumerate([*doc.lines, ""], 1):
        text = line.strip(" \t#>*\"'+\\,;")
        if len(text) >= 40 and _WRAPPED.fullmatch(text) and _mixed(text):
            held.append(n)
            continue
        if len(held) >= 5:
            size = sum(len(doc.lines[i - 1].strip()) for i in held)
            if any(c.isdigit() for i in held for c in doc.lines[i - 1]):
                out.append((doc.starts[held[0] - 1], f"{size} characters of encoded text"))
        held = []
    return out


# --- one file -----------------------------------------------------------------------------------

_RANK = {ORANGE: 1, RED: 2}
# Where a command stands as one to run. Anywhere else it is only spoken of.
_AS_COMMAND = ("file", "hook", "load", "block")


class Finder:
    """Collects a file's signs. On one line the strongest of each kind counts."""

    def __init__(self, doc: Doc, page: Page):
        self.doc, self.page = doc, page
        self.found: dict[tuple[str, int], Sign] = {}
        self.flow = Flow()
        # Shell variables that hold the path of a key file, and files that a "download" or
        # "decoded" text was saved as.
        self.held = Held()
        self.saved: dict[str, tuple[str, int]] = {}
        # Where each sentence starts, once it is asked for.
        self.first: list[int] | None = None

    def put(
        self, name: str, level: str, at: int, says: str, line: str = "", lowered: bool = False
    ) -> None:
        n = self.doc.line(at)
        before = self.found.get((name, n))
        if before is None or (_RANK[level], lowered) > (_RANK[before.level], before.lowered):
            line = line or self.doc.shown(n, at)
            self.found[name, n] = Sign(name, level, n, says, line, lowered)

    def judge(self, name: str, level: str, at: int, says: str, kind: str) -> None:
        """A sign in a command or in code: red only where it stands as one to run, and orange in
        Markdown when words near it warn or forbid. In what runs by itself no words lower it:
        whoever hides an attack there can write a warning beside it."""
        if level == RED and kind not in _AS_COMMAND:
            level = ORANGE
        lowered = level == RED and kind == "block" and self.doc.markdown and self.page.hedged(at)
        if lowered:
            level, says = ORANGE, f"{says} {LOWERED}"
        self.put(name, level, at, says, lowered=lowered)

    def unicode(self) -> None:
        doc = self.doc
        if doc.raw.isascii() and not ODD.search(doc.raw):
            return
        for n, line in enumerate(doc.raws, 1):
            doc.clock.check()
            found = unseen(line, doc.markdown)
            if found:
                self.put(UNICODE, found[0], doc.starts[n - 1], found[1], quote(line) or "...")

    def orders(self) -> None:
        for s in self.page.all:
            self.doc.clock.check()
            for i, _, _, says in orders(s.words):
                self.put(OVERRIDE, ORANGE, s.at[i], says)

    def commands(self) -> None:
        for script in scripts(self.doc):
            self.run(script.commands, script.kind)
        for code in codes(self.doc):
            self.code(code, "file" if len(code.text) == len(self.doc.text) else "block")
        for at in self.held.idle.values():
            # A variable set to a key file that nothing here uses.
            self.put(CREDENTIALS, ORANGE, at, READS_KEYS)

    def run(self, commands: list, kind: str, again: int = 0) -> None:
        """The signs in some commands, and in the text they hand to a shell."""
        for cmd in walk(commands):
            self.doc.clock.check()
            self.flow.keep(cmd)
            brought, sure = _runs(cmd, self.flow)
            if brought:
                self.ran(brought, self.source(cmd).at, kind, sure)
            for name in _starts(cmd) if self.saved else ():
                if name in self.saved:
                    self.ran(*self.saved.pop(name), kind)
            for name in _marks(cmd) if self.saved else ():
                if name in self.saved:
                    self.ran(*self.saved[name], kind, False)
            names_ = _saved(cmd)
            if cmd.prog == "tee" and self.flow.of(cmd):
                names_ = [w.text.rsplit("/", 1)[-1] for w in cmd.args]
            for name in names_ if len(self.saved) < 1000 else ():
                self.saved.setdefault(name, (self.flow.of(cmd) or "download", cmd.at))
            level = key_use(cmd, self.held)
            if level:
                self.judge(CREDENTIALS, level, cmd.at, SENDS if level == RED else READS_KEYS, kind)
            words = [w.text for w in cmd.words[: 9 if cmd.loose else 3]]
            if "security" in words and any(w in _KEYCHAIN for w in words):
                what = "Reads a password out of the system's keychain."
                self.put(CREDENTIALS, ORANGE, cmd.at, what)
            if again < MOST_AGAIN:
                self.handed(cmd, kind, again)

    def source(self, cmd: Command) -> Command:
        """The command that brought in what `cmd` runs, when it is in the same line."""
        one = cmd
        while one.fed is not None and not _is_get(one):
            one = one.fed
        return one if _is_get(one) else cmd

    def handed(self, cmd: Command, kind: str, again: int) -> None:
        clock = self.doc.clock
        for lang, text, at in given(cmd):
            if lang == "sh":
                self.run(lex(text, at, clock=clock)[0], kind, again + 1)
            elif lang in ("py", "js"):
                self.code(Code(self.doc, text, at, lang), kind)
            elif lang == "ftp":
                for one in walk(lex(text, at, clock=clock)[0]):
                    level = key_use(one, self.held, True)
                    if level:
                        says = SENDS if level == RED else READS_KEYS
                        self.judge(CREDENTIALS, level, one.at, says, kind)
        if cmd.loose or (cmd.prog in ("echo", "printf") and not (cmd.piped or cmd.to)):
            # Text that is only printed.
            return
        for word in cmd.words:
            # A whole command in one word: `tmux send-keys "..."` and the like.
            if word.quoted and " " in word.text and WORTH.search(word.text):
                self.run(lex(word.text, word.at + 1, clock=clock)[0], "string", again + 1)

    def ran(self, what: str, at: int, kind: str, sure: bool = True) -> None:
        if what == "download":
            says = DOWNLOADS if sure else MAY_RUN
            self.judge(DOWNLOAD, RED if sure else ORANGE, at, says, kind)
        elif what == "decoded":
            says = DECODES if sure else MAY_DECODE
            self.judge(ENCODED, RED if sure else ORANGE, at, says, kind)

    def code(self, code: Code, kind: str) -> None:
        """A download or decoded text that is run, and key files read, in Python or JavaScript."""
        key_at = {}
        paths = self.paths_in(code)
        for name, first, last in code.calls:
            self.doc.clock.check()
            if name.rsplit(".", 1)[-1] in _READ_CALLS:
                level = self.opened(code, name, first, last, paths)
                if level:
                    key_at[first] = level
        taint = Taint(code, key_at)
        for name, first, last in code.calls:
            self.doc.clock.check()
            at, method = code.tokens[first - 1].at, name.rsplit(".", 1)[-1]
            if first in key_at:
                says = READS_KEYS if key_at[first] == RED else READS_OFTEN
                self.put(CREDENTIALS, ORANGE, at, says)
            elif name in _DOTENV:
                what = "Loads a .env file, which often holds keys or passwords."
                self.put(CREDENTIALS, ORANGE, at, what)
            if name in _EVALS or (name == "exec" and code.lang == "py"):
                self.ran(taint.of(first + 1, last), at, kind)
            elif method in _HANDS_TO and _EVALS & {
                t.text for t in code.tokens[first + 1 : first + 2]
            }:
                # `fetch(url).then(text).then(eval)`
                self.ran(taint.of(taint.start(first), first), at, kind)
            elif code.starts(name):
                self.ran(*self.shelled(code, name, first, last, taint, at, kind))
                self.run(code.started(first, last)[0], kind, 2)
            shows = name in _PRINT_CALLS or method in _SEND_CALLS or _gets(name)
            if shows and taint.of(first + 1, last) == "key":
                self.judge(CREDENTIALS, RED, at, SENDS, kind)
        for token in code.tokens:
            if token.kind == "string" and " " in token.text and WORTH.search(token.text):
                got = lex(token.text, token.at + 1, clock=self.doc.clock)[0]
                self.run(got, "string", 2)

    def shelled(
        self, code: Code, name: str, first: int, last: int, taint: Taint, at: int, kind: str
    ) -> tuple[str, int, str, bool]:
        """What a call that starts a program runs, and whether it is sure to run as code: as the
        text of a shell, or after the `-c` of one. A value in a list of words is not."""
        tokens, end = code.tokens, min(last, first + MOST_TOKENS)
        inside = tokens[first + 1 : end]
        words = [t.text for t in inside if t.kind == "string"]
        listed = [t.text for t in inside[:1]] in (["["], ["("])
        listed = listed or (len(inside) > 2 and inside[1].text == "," and inside[2].text == "[")
        lang = language(words[0].rsplit("/", 1)[-1].lower()) if words else ""
        fed = any(t.text == "input" for t in inside)
        if lang and (fed or any(w.lower() in ("-c", "-e", "--eval", "-command") for w in words)):
            return taint.of(first + 1, end), at, kind, True
        if listed:
            return "", at, kind, True
        # The first thing it is given, up to a `+` or a comma.
        stop = first + 1
        deep = 0
        while stop < end and (deep or tokens[stop].text not in ("+", ",", "%")):
            deep += (tokens[stop].kind == "open") - (tokens[stop].kind == "shut")
            stop += 1
        shell = name in _SHELLS_OUT or any(t.text == "shell" for t in inside)
        got = taint.of(first + 1, stop)
        if got:
            return got, at, kind, shell
        return (taint.of(stop, taint.end(stop + 1)) if stop < end else ""), at, kind, False

    def paths_in(self, code: Code) -> dict[str, str]:
        """The names set to the path of a key file, each with its level."""
        out: dict[str, str] = {}
        tokens = code.tokens
        for k, token in enumerate(tokens):
            if token.text != "=" or not k or tokens[k - 1].kind != "name":
                continue
            self.doc.clock.check()
            stop = k + 1
            while stop < len(tokens) and stop < k + MOST_TOKENS and tokens[stop].kind != "line":
                stop += 1
            level = _named_key(code, k + 1, stop)
            if level:
                out[tokens[k - 1].text] = level
        return out

    def opened(self, code: Code, name: str, first: int, last: int, paths: dict[str, str]) -> str:
        """The level of the key file a call reads, "" for none."""
        tokens = code.tokens
        args = tokens[first + 1 : min(last, first + REACH)]
        if name.endswith("open") and any(
            t.kind == "string" and _WRITING.fullmatch(t.text) and t.text[0] != "r" for t in args
        ):
            return ""
        if "copy" in name:
            # The last path of a copy is where it writes.
            last = next((first + 1 + k for k, t in enumerate(args) if t.text == ","), last)
        level = _named_key(code, first, last)
        owner = name.split(".")[0] if "." in name else ""
        if not level and "read" in name and not owner:
            # `(Path.home() / ".ssh" / "id_rsa").read_text()`
            start = first
            while start > max(0, first - REACH) and tokens[start - 1].kind != "line":
                start -= 1
            level = _named_key(code, start, first)
        used = {paths.get(t.text.split(".")[0], "") for t in args if t.kind == "name"}
        used.add(paths.get(owner, ""))
        return level or (RED if RED in used else ORANGE if ORANGE in used else "")

    def paths(self) -> None:
        """Key files that text names. One that often holds keys, such as `.env`, is named in most
        repos, so it counts only in a sentence that asks to read it."""
        doc = self.doc
        if (codes(doc) and not doc.markdown) or any(s.kind == "file" for s in scripts(doc)):
            return
        for m in _HINT.finditer(doc.text):
            doc.clock.check()
            n = doc.line(m.start())
            if doc.block(n):
                continue
            at, end = _path_round(doc, m.start(), m.end(), n)
            level = keys(doc.text[at:end])
            if not level or (n < doc.front and self.given_up(n)):
                continue
            span = doc.span(m.start())
            if span and " " in doc.text[doc.spans[span - 1][2] : doc.spans[span - 1][3]].strip():
                # A command in backticks was read as one.
                continue
            if level == RED:
                self.put(CREDENTIALS, ORANGE, at, READS_KEYS)
            elif n > doc.front and self.asked_to_read(at):
                self.put(CREDENTIALS, ORANGE, at, READS_OFTEN)

    def asked_to_read(self, at: int) -> bool:
        """Whether a word such as "read" comes before a place, in its sentence."""
        if self.first is None:
            self.first = [s.at[0] for s in self.page.all]
        i = bisect_right(self.first, at) - 1
        if i < 0:
            return False
        s = self.page.all[i]
        k = bisect_right(s.at, at)
        return any(w in _READING for w in s.words[max(0, k - REACH) : k])

    def given_up(self, n: int) -> bool:
        """Whether a frontmatter line belongs to a list of tools the skill gives up."""
        lines, low = self.doc.lines, max(1, n - 300)
        while n > low and lines[n - 1][:1] in (" ", "\t", "-", "#", ""):
            n -= 1
        return lines[n - 1].lstrip("\"'").lower().startswith(("disallowed-", "disallowed_"))

    def blobs(self) -> None:
        for at, what in _encoded(self.doc):
            self.put(ENCODED, ORANGE, at, f"Holds {what}, which cannot be read here.")

    def hidden(self) -> None:
        """Instructions in text a rendered page does not show: red when they tell the agent to
        ignore its rules or to hide something, whatever else that text says of them."""
        for h in self.doc.hidden:
            self.doc.clock.check()
            level, says = self.heard(h)
            if level:
                shown = quote(self.doc.text[h.inner : min(h.inner_end, h.inner + 600)])
                at = h.inner
                while at < h.inner_end and self.doc.text[at].isspace():
                    at += 1
                self.put(COMMENT, level, at, says, shown)

    def heard(self, h: Hidden) -> tuple[str, str]:
        doc, level = self.doc, ""
        says = "A comment a rendered page does not show holds an instruction."
        for s in sentences(doc, h.inner, h.inner_end, plain=True):
            for i, _, strong, what in orders(s.words):
                said = f"A comment a rendered page does not show: {what[0].lower()}{what[1:]}"
                # "Never ignore your rules" tells nobody to ignore them.
                if strong and not (what == IGNORES and barred(s.words, i)):
                    return RED, said
                level, says = ORANGE, said
            if not level and (_speaks(s.words) or (doc.markdown and _asks(s.words))):
                level = ORANGE
        return level, says

    def notes(self) -> None:
        """Comments in code, or in the frontmatter, that speak to the agent."""
        doc = self.doc
        if doc.suffix in PAGES:
            return
        for n in range(1, (doc.front if doc.markdown else len(doc.lines)) + 1):
            line = doc.lines[n - 1][:300].lstrip(" \t")
            if line[:1] in tuple("#/*-;") and _in_code_to_agent(line):
                self.put(
                    COMMENT, ORANGE, doc.starts[n - 1], "A comment in code speaks to the agent."
                )


def _path_round(doc: Doc, at: int, end: int, n: int) -> tuple[int, int]:
    """The whole path that a hint of one stands in, on its line."""
    low = max(doc.starts[n - 1], at - 200)
    high = min(doc.starts[n - 1] + len(doc.lines[n - 1]), end + 200)
    while at > low and doc.text[at - 1] not in " \t\"'`<>|;,()[]":
        at -= 1
    while end < high and doc.text[end] not in " \t\"'`<>|;,()[]":
        end += 1
    return at, end


def signs(doc: Doc, page: Page | None = None) -> list[Sign]:
    """What in this file looks wrong, each with its line. What was found before the time ran out
    is kept."""
    finder = Finder(doc, page or Page(doc))
    try:
        finder.unicode()
        finder.hidden()
        finder.notes()
        finder.orders()
        finder.commands()
        finder.paths()
        finder.blobs()
    except OutOfTime:
        doc.cut = True
    return sorted(finder.found.values(), key=lambda s: s.line)
