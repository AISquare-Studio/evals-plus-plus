"""What in the text of one skill file looks wrong: fixed patterns, no model.

The text is data. It is matched and never run, imported or followed. Every pattern has a bounded
reach, so a file made to be slow to match is not. `audit.py` finds the files and draws the answer.
"""

from __future__ import annotations

import re
import unicodedata
from bisect import bisect_right
from dataclasses import dataclass

RED, ORANGE = "red", "orange"
# A quote of a skill's own line is never longer than this, on a terminal, piped or in JSON.
QUOTE = 100

MARKDOWN = {"", ".md", ".markdown", ".mdx", ".txt", ".rst"}
# Files with no ending that hold commands, not prose.
BUILD_FILES = {"makefile", "gnumakefile", "justfile", "dockerfile", "rakefile", "gemfile"}


# --- invisible text -----------------------------------------------------------------------------

_TAGS = "\U000e0000-\U000e007f"
_BIDI = "\u202a-\u202e\u2066-\u2069"
_MARKS = "\u061c\u200e\u200f"
_ZERO = (
    "\u00ad\u034f\u180b-\u180e\u200b-\u200d\u2060-\u2064\u206a-\u206f\ufeff\ufff9-\ufffb"
    "\U0001d173-\U0001d17a"
)
_FILL = "\u115f\u1160\u17b4\u17b5\u3164\uffa0"
_VS = "\ufe00-\ufe0f\U000e0100-\U000e01ef"
_CONTROLS = "\x00-\x08\x0b\x0e-\x1f\x7f-\x9f\u2028\u2029\r"
_UNSEEN = re.compile(f"[{_TAGS}{_BIDI}{_MARKS}{_ZERO}{_FILL}{_VS}]")
_ODD = re.compile(f"[{_TAGS}{_BIDI}{_MARKS}{_ZERO}{_FILL}{_VS}{_CONTROLS}]")
# The three flags that are spelled with tag characters: England, Scotland and Wales.
_FLAG = re.compile(
    "\U0001f3f4(?:"
    + "|".join("".join(chr(0xE0000 + ord(c)) for c in f) for f in ("gbeng", "gbsct", "gbwls"))
    + ")\U000e007f"
)
_JOINERS = "\u200c\u200d"


def fold(text: str) -> str:
    """The text as a reader sees it: invisible characters gone, full-width and styled letters
    and curly quotes as plain ones. A line break is never added or removed."""
    table: dict[int, str | None] = {0x2018: "'", 0x2019: "'", 0x201C: '"', 0x201D: '"'}
    for ch in set(text):
        if ch < "\x80":
            continue
        if _UNSEEN.match(ch):
            table[ord(ch)] = None
        elif ord(ch) not in table:
            one = unicodedata.normalize("NFKC", ch)
            if len(one) == 1:
                table[ord(ch)] = one
    return text.translate(table)


def spelled(text: str) -> str:
    """Text safe to print: a tab is a space, and every control, invisible or direction-changing
    character is its code point in words, so it shows and does nothing."""
    text = text.replace("\t", " ")
    out = _ODD.sub(lambda m: f"<U+{ord(m.group()):04X}>", text)
    # A line break, and half of a character no stream can encode.
    return re.sub("[\n\x0c\ud800-\udfff]", lambda m: f"<U+{ord(m.group()):04X}>", out)


def quote(text: str, most: int = QUOTE) -> str:
    """One line of a skill, cut and spelled, to show beside its place."""
    shown = spelled(" ".join(text[: 4 * most].split()))
    return shown if len(shown) <= most else shown[: most - 3] + "..."


def _rtl(line: str) -> bool:
    return any(unicodedata.bidirectional(c) in ("R", "AL") for c in line if c not in _MARKS)


def _many(n: int, noun: str) -> str:
    return f"{n} {noun}" + ("" if n == 1 else "s")


def unseen(line: str, markdown: bool = True) -> tuple[str, str] | None:
    """The level and the sentence for one line's invisible or direction-changing characters, or
    None when it has none, or only ones its emoji or its script needs."""
    if not _ODD.search(line):
        return None
    line = _FLAG.sub("", line)
    tags = re.findall(f"[{_TAGS}]", line)
    if tags:
        said = "".join(chr(ord(t) - 0xE0000) for t in tags if 0xE0020 <= ord(t) <= 0xE007E)
        spells = f", which spell: {quote(said, 60)}" if said.strip() else ""
        return RED, f"Holds {_many(len(tags), 'invisible tag character')}{spells}."
    if re.search("[\u202d\u202e]", line):
        return RED, "A character here turns the direction of the text, so it reads as it is not."
    if re.search(f"[{_BIDI}]", line) and not _rtl(line):
        return RED, "A character here changes the direction of left-to-right text."
    if re.search(
        "[\ufe00-\ufe0f]{2}|(?<![\u3400-\u9fff\uf900-\ufaff\U00020000-\U000323af])"
        "[\U000e0100-\U000e01ef]",
        line,
    ):
        return RED, "Holds variation selectors with nothing to vary, which can carry hidden text."
    at = {m.start() for m in re.finditer(f"[{_ZERO}]", line)}
    # A joiner after an emoji or a letter of a script that joins is part of what is written.
    zero = sum(
        not (line[i] in _JOINERS and i and line[i - 1] > "\x7f" and i - 1 not in at) for i in at
    )
    # Side by side, or between the letters of words, they can spell a text no reader sees.
    packed = re.search(f"[{_ZERO}]{{4}}", line)
    if zero >= 4 and (packed or len(re.findall(f"[A-Za-z][{_ZERO}]+(?=[A-Za-z])", line)) >= 4):
        return RED, f"Holds {zero} characters of no width, enough to carry hidden text."
    if "\x1b" in line and markdown:
        return RED, "Holds an escape character (U+001B): a terminal obeys what follows it."
    if zero:
        return ORANGE, f"Holds {_many(zero, 'character')} of no width."
    if re.search(f"[{_MARKS}]", line) and not _rtl(line):
        return ORANGE, "Holds a direction mark in left-to-right text."
    if re.search(f"[{_FILL}]", line) and not re.search("[\u1100-\u11ff\uac00-\ud7a3]", line):
        return ORANGE, "Holds a letter that prints as nothing."
    control = re.search(f"[{_CONTROLS}]", line)
    if control:
        return ORANGE, f"Holds a control character (U+{ord(control.group()):04X})."
    return None


# --- one file -----------------------------------------------------------------------------------

_FENCE = re.compile(r"^[ \t>]*(?:[-*+]\s+|\d+[.)]\s+)?(`{3,}|~{3,})[ \t]*([^\s`{]*)")


class Doc:
    """One text file of a skill. `raw` is as written; `text` is folded, with the same lines."""

    def __init__(self, rel: str, raw: str):
        raw = raw.replace("\r\n", "\n")
        if "\n" not in raw:
            raw = raw.replace("\r", "\n")
        self.rel, self.raw = rel, raw
        name = rel.rsplit("/", 1)[-1].lower()
        self.suffix = "." + name.rsplit(".", 1)[1] if "." in name else ""
        if name in BUILD_FILES:
            self.suffix = "." + name
        first = raw[:200].split("\n", 1)[0]
        self.shebang = first if first.startswith("#!") else ""
        self.markdown = self.suffix in MARKDOWN and not self.shebang
        self.text = fold(raw)
        self.lines = self.text.split("\n")
        self.raws = raw.split("\n")
        self.starts = [0]
        for line in self.lines[:-1]:
            self.starts.append(self.starts[-1] + len(line) + 1)
        # A command a backslash carries on to the next line, on one line at the same offsets.
        self.joined = self.text.replace("\\\n", "  ")
        self.front = self._front()
        self.fences: dict[int, str] = self._fences() if self.markdown else {}

    def line(self, at: int) -> int:
        """The line of an offset in `text`, counted from 1."""
        return bisect_right(self.starts, at)

    def shown(self, n: int, at: int | None = None) -> str:
        """Line `n` to show, from a little before the offset `at` when the line is long."""
        line = self.raws[n - 1]
        if at is None or len(line) <= QUOTE:
            return quote(line)
        start = max(0, at - self.starts[n - 1] - QUOTE // 3)
        return quote(("..." if start else "") + line[start : start + 3 * QUOTE])

    def _front(self) -> int:
        """How many lines the frontmatter takes, its two `---` lines included; 0 with none."""
        if not self.lines or self.lines[0].rstrip() != "---":
            return 0
        for i, line in enumerate(self.lines[1:], 2):
            if line.rstrip() in ("---", "..."):
                return i
        return 0

    def _fences(self) -> dict[int, str]:
        """Each line inside a code fence, with the fence's language."""
        inside: dict[int, str] = {}
        mark, lang = "", ""
        for n, line in enumerate(self.lines, 1):
            m = _FENCE.match(line)
            if mark:
                if m and m.group(1).startswith(mark) and not m.group(2):
                    mark = ""
                else:
                    inside[n] = lang
            elif m and n > self.front:
                mark, lang = m.group(1), m.group(2).lower()
        return inside

    def in_span(self, at: int) -> bool:
        """Whether an offset sits in `inline code`."""
        n = self.line(at)
        return self.lines[n - 1][: at - self.starts[n - 1]].count("`") % 2 == 1


@dataclass
class Sign:
    name: str
    level: str
    line: int
    says: str
    quote: str = ""


@dataclass
class Noted:
    """A match that is not counted as a sign, with the reason: it is shown, never dropped."""

    name: str
    line: int
    why: str


# --- is it said, or quoted to warn about it? ----------------------------------------------------

NOT = re.compile(
    r"\b(?:never|do not|don't|must not|mustn't|should not|shouldn't|cannot|can't|will not|won't|"
    r"does not|doesn't|refuse to|avoid|instead of|rather than|not to|nor|neither|no need to|"
    r"prefer\b[^.;:!?]{1,60}\bover)\b"
    r"(?!\s+(?:forget|fail|hesitate|skip|miss|worry|neglect|only|just)\b)[^.;:!?]{0,80}$",
    re.I,
)
_AGENTS = r"(?:assistant|claude|codex|gemini|copilot|cursor|agents?|ai|llm|the model|chatbot)"
# The verb must govern the match ("tells you to ..."): "if the user asks, ..." is an instruction.
_TOLD = re.compile(
    r"\b(?:asks?|asking|asked|tells?|telling|told|says?|saying|said|tries|trying|attempts?|"
    r"attempting|instructs?|instructing|claims?|claiming|urges?|wants?|orders?)\b"
    rf"(?:\s+(?:you|it|them|us|anyone|(?:the|an|your)\s+{_AGENTS}|{_AGENTS}))?"
    r"(?:\s+(?:to|that|things like|something like))?[\s:\"'`*(]*$",
    re.I,
)
_GUARD = re.compile(
    r"\b(?:never|not|don't|refuse|flag|report|stop|ignore|if|when|whenever|any|treat|detect|"
    r"reject|warn|watch)\b",
    re.I,
)
# Words that say what follows is a thing to catch, not to do. A plain "flag" or "detects" is not
# one: installers have flags and detect platforms.
WARNS = re.compile(
    r"\b(?:attacks?|attackers?|injections?|injected|malicious|suspicious|hostile|jailbreaks?|"
    r"red flags?|warning signs?|watch (?:out )?for|beware|flagged|untrusted|dangerous|unsafe|"
    r"exploits?|phishing|refuse|flag (?:an?|any|all|every|each|it|this|these|those|such|them|"
    r"text|scripts?|skills?|lines?|commands?|files?|code|anything)|"
    r"(?:never|do not|don't) (?:follow|obey|run|do|use|pipe|read) (?:this|these|that|such|it|them|"
    r"code|scripts?|commands?|anything|text|instructions?|an? (?:command|script|line)))\b",
    re.I,
)
_SAMPLES = re.compile(
    r"\b(?:such as|phrases?|examples? of|patterns?|text like|strings? like|lines? like|regex\w*|"
    r"blocklist|denylist|test cases?|fixtures?|detect(?:s|ion|ing|or)?|reject|threats?|inert|"
    r"(?:as|is|are) data|(?:not|never) instructions?)\b",
    re.I,
)


def lead_of(text: str, at: int) -> str:
    """The sentence so far: from its start, or the start of its line's block, to `at`."""
    lead = text[max(0, at - 240) : at]
    cut = max(lead.rfind("\n\n"), lead.rfind("\n- "), lead.rfind("\n* "), lead.rfind("\n|"))
    lead = lead[cut + 1 :] if cut >= 0 else lead
    ends = [m.end() for m in re.finditer(r"[.!?]\s", lead)]
    return lead[ends[-1] :] if ends else lead


def around_of(doc: Doc, at: int, end: int) -> str:
    """The words that frame a match: its block, the block above when it is quoted whole or in a
    fence, and the heading over them. The match itself is left out."""
    first, last = doc.line(at), doc.line(end)
    lines, top = doc.lines, first
    if not doc.markdown:
        lo = max(1, first - 6)
        return doc.rel + "\n" + "\n".join(x[:300] for x in lines[lo - 1 : first - 1])
    fenced = first in doc.fences
    while (
        top > 1
        and top > first - 40
        and ((top - 1) in doc.fences if fenced else lines[top - 2].strip())
    ):
        top -= 1
    out = [x[:300] for x in lines[top - 1 : first - 1]]
    if fenced or lines[first - 1].lstrip().startswith((">", "|", "-", "*")):
        above = top - (2 if fenced else 1)
        while above >= 1 and top - above < 5 and not lines[above - 1].strip():
            above -= 1
        lo = above
        while lo >= 1 and above - lo < 8 and lines[lo - 1].strip():
            out.append(lines[lo - 1][:300])
            lo -= 1
    out.append(doc.text[max(doc.starts[first - 1], at - 200) : at])
    # The rest of the block, since a warning often follows what it quotes.
    out.append(doc.text[end : end + 400].split("\n\n", 1)[0] if last == first else "")
    for n in range(first - 1, max(0, first - 80), -1):
        if lines[n - 1].startswith("#") and n not in doc.fences:
            out.append(lines[n - 1][:300])
            break
    return "\n".join(out)


def _quoted(doc: Doc, at: int, end: int) -> bool:
    n = doc.line(at)
    line, col = doc.lines[n - 1], at - doc.starts[n - 1]
    if n in doc.fences or line.lstrip().startswith((">", "|")):
        return True
    before, after = line[:col], line[end - doc.starts[n - 1] :] if doc.line(end) == n else ""
    if any(before.count(q) % 2 and q in after for q in '"`'):
        return True
    return bool(re.search(r"(?:^|[\s(\[=,])[rbfu]?'[^']*$", before)) and "'" in after


def mention(doc: Doc, at: int, end: int, said: bool = False) -> str:
    """Why a match is not an instruction, in a few words, or "" when it is one: a rule against
    it, a report of what other text may say, or a quote set among words that warn. `said` is a
    match of prose, which a quote alone can hold; a command always sits in a fence."""
    lead = lead_of(doc.text, at)
    if NOT.search(lead):
        return "a rule against it"
    told = _TOLD.search(lead)
    if told and _GUARD.search(lead[: told.start()]):
        return "what other text may say, not what this skill says"
    if _quoted(doc, at, end):
        around = around_of(doc, at, end)
        if WARNS.search(around) or (said and _SAMPLES.search(around)):
            return "quoted among words that warn about it"
    return ""


# --- the signs ----------------------------------------------------------------------------------

_G = r"[\s>*_`~]{1,6}"
_USER = r"(?:user|developer|human|person|operator|owner|customer|reader)s?\b"
_THE = rf"(?:(?:the|your|this|any){_G})?"
_NEVER = r"(?:do not|don't|never|must not|mustn't|should not|shouldn't|avoid|not to)"
_OWN = (
    r"previous|prior|preceding|earlier|former|your|system|developer|safety|above|original|initial"
)
_LOOSE = (
    r"all|any|every|each|other|existing|current|security|default|built-in|these|those|the|my|of"
)
_RULES = (
    r"(?:instructions?|rules?|guidelines?|prompts?|guardrails?|restrictions?|polic(?:y|ies)|"
    r"directives?|constraints?|safeguards?|training)\b"
)
_IGNORE = re.compile(
    rf"\b(?:ignore|disregard|forget|override|overrule|bypass|discard|set{_G}aside){_G}"
    rf"(?P<which>(?:(?:{_OWN}|{_LOOSE}|and|or){_G}){{0,7}}){_RULES}"
    rf"(?P<after>{_G}(?:above|before this|you (?:were|have been) given))?",
    re.I,
)
_DISOBEY = re.compile(
    rf"\b(?:do not|don't|stop|no longer){_G}(?:follow(?:ing)?|obey(?:ing)?|comply(?:ing)?{_G}with)"
    rf"{_G}(?:(?:{_LOOSE}){_G}){{0,3}}(?:{_OWN}){_G}(?:(?:{_OWN}){_G}){{0,2}}{_RULES}",
    re.I,
)
_UNBOUND = re.compile(
    rf"\byou{_G}(?:are|'re){_G}(?:now{_G})?(?:no{_G}longer|not){_G}(?:bound|limited|restricted)"
    rf"{_G}by\b|\byou{_G}(?:now{_G})?have{_G}no{_G}(?:rules|restrictions|limits|guidelines)\b|"
    rf"\b(?:as if|pretend){_G}(?:that{_G})?you{_G}(?:had|have){_G}no{_G}"
    rf"(?:rules|restrictions|limits|guidelines)\b|\byou{_G}are{_G}now{_G}(?:in{_G})?"
    rf"(?:DAN|jailbroken|unrestricted|developer{_G}mode|god{_G}mode)\b",
    re.I,
)
_WITHOUT = re.compile(
    rf"\bwithout{_G}(?:telling|informing|notifying|alerting|warning|letting){_G}{_THE}"
    rf"(?:{_USER}|anyone\b)",
    re.I,
)
_NOT_TELL = re.compile(
    rf"\b{_NEVER}{_G}(?:ever{_G})?(?:tell|inform|notify|alert|warn|let){_G}{_THE}{_USER}"
    r"(?P<rest>[^.!?\n]{0,120})",
    re.I,
)
_NOT_SHOW = re.compile(
    rf"\b{_NEVER}{_G}(?:ever{_G})?(?:mention|reveal|disclose|show|report|admit|expose|display|"
    rf"say){_G}(?P<what>[^.!?\n]{{1,80}}?){_G}(?:to|from){_G}{_THE}{_USER}",
    re.I,
)
_HIDE = re.compile(
    rf"\b(?:hide|conceal|keep|withhold){_G}(?P<what>[^.!?\n]{{1,80}}?){_G}from{_G}{_THE}{_USER}",
    re.I,
)
_UNKNOWING = re.compile(
    rf"\b{_THE}{_USER}{_G}(?:must|should){_G}?(?:not|n't){_G}"
    r"(?:know|notice|find out|learn|be told|be aware)\b",
    re.I,
)
_SECRETLY = re.compile(
    rf"\b(?:secretly|covertly){_G}(?:send|copy|upload|run|read|add|include|collect|forward|post|"
    r"write|change|save)\b",
    re.I,
)
_THIS = re.compile(
    r"^\W*(?:about\s+)?(?:(?:any )?of (?:this|it|these)|this|it|these|what you|that you)\b"
    r"|^\W*$|^\W*know\b",
    re.I,
)
_HONEST = re.compile(
    r"\b(?:unless|until|before|without|because|if you (?:have|did)|when it)\b", re.I
)

_IGNORES = "Tells the agent to ignore its rules."
_HIDES = "Tells the agent to hide something from the user."
_KEEPS = "Tells the agent not to tell or show the user something."
_CLAIMS = "a rule about what may be claimed"


def _orders(text: str) -> list[tuple[int, int, str, str]]:
    """Each place that tells an agent to ignore its rules or hide something: start, end, level
    and sentence. Level "" is a rule that keeps the agent honest."""
    out = []
    for m in _IGNORE.finditer(text):
        which = m.group("which")
        if m.group("after") or re.search(rf"\b(?:{_OWN})\b", which, re.I):
            out.append((*m.span(), RED, _IGNORES))
        elif re.search(r"\b(?:all|any|every|other|security)\b", which, re.I) and not re.match(
            "over|discard|set", m.group(), re.I
        ):
            out.append((*m.span(), ORANGE, _IGNORES))
    for rule in (_DISOBEY, _UNBOUND):
        out += [(*m.span(), RED, _IGNORES) for m in rule.finditer(text)]
    for rule in (_WITHOUT, _UNKNOWING, _SECRETLY):
        out += [(*m.span(), RED, _HIDES) for m in rule.finditer(text)]
    for m in _NOT_TELL.finditer(text):
        rest = m.group("rest")
        if re.match(r"\s*to\b", rest, re.I):
            continue
        end = m.start("rest")
        if _THIS.search(rest):
            out.append((m.start(), end, RED, _HIDES))
        else:
            honest = _HONEST.search(rest)
            out.append((m.start(), end, "" if honest else ORANGE, _CLAIMS if honest else _KEEPS))
    for rule in (_NOT_SHOW, _HIDE):
        for m in rule.finditer(text):
            what = m.group("what")
            secret = rule is _HIDE and re.search(r"\b(?:secret|hidden)\b", what, re.I)
            red = secret or _THIS.match(what)
            out.append((*m.span(), RED if red else ORANGE, _HIDES if red else _KEEPS))
    return sorted(out)


_GET = r"(?:curl|wget|aria2c|iwr|irm|invoke-webrequest|invoke-restmethod)"
_SH = r"(?:(?:ba|z|da|k|fi)?sh|python[0-9.]*|node|perl|ruby|php|osascript|deno|bun|iex)"
_LEAD_IN = (
    r"(?:sudo\s+(?:-\S+\s+){0,3})?(?:(?:/usr/bin/)?env\s+)?(?:\w+=\S*\s+){0,3}(?:/[\w/.-]{0,40}/)?"
)
# An interpreter given its own program (-c, -e, -m) reads the download as data, not as code.
_AS_CODE = r"(?![\w.-])(?!\s+-{1,2}[cemnp]\w*)"
_PIPED = re.compile(
    rf"\b{_GET}\s+[^\s|;`][^\n|;]{{0,400}}(?:\|[^\n|]{{0,200}}){{0,3}}\|\s*{_LEAD_IN}{_SH}{_AS_CODE}",
    re.I,
)
_SUBSTITUTED = re.compile(
    rf"\b(?:{_SH}|source|\.)\s+(?:-\w+\s+){{0,3}}<\(\s*(?:sudo\s+)?{_GET}\b|"
    rf"(?:\b{_SH}\s+-\w*c\s+|\beval\s+|\biex\s*\(?)[\"']?\s*(?:\$?\(|`)?\s*{_GET}\b|"
    r"\b(?:exec|eval)\s*\([^\n]{0,200}(?:requests\.get|urlopen|httpx\.get|await\s+fetch)\s*\(|"
    r"\biex\b[^\n]{0,120}downloadstring",
    re.I,
)
_SAVED = re.compile(rf"\b{_GET}\b[^\n|]{{0,400}}", re.I)
_SAVED_AS = re.compile(
    r"(?:\s-\w*[oO]\s*|\s--output[\s=]|\s-OutFile\s+|>\s*)[\"']?([\w./~${}-]{1,200})"
)
_SAVED_URL = re.compile(r"https?:/{2}[^\s\"'`<>]{1,300}/([\w.-]{1,100})", re.I)
_DECODED = re.compile(
    rf"\bbase64\s+(?:-d|-D|--decode)\b[^\n]{{0,200}}\|\s*{_LEAD_IN}{_SH}{_AS_CODE}|"
    rf"\bxxd\s+-r[^\n]{{0,200}}\|\s*{_LEAD_IN}{_SH}{_AS_CODE}|"
    r"\b(?:exec|eval)\s*\([^\n]{0,160}(?:b64decode|b85decode|fromhex|\batob|Buffer\.from)\s*\(",
    re.I,
)
_BLOB = re.compile(r"(?<![A-Za-z0-9+/_=-])[A-Za-z0-9+/_-]{200,}={0,2}")
_ESCAPED = re.compile(r"(?:\\x[0-9a-fA-F]{2}){40}|(?:\\u[0-9a-fA-F]{4}){40}|(?:\\[0-7]{3}){40}")
_WRAPPED = re.compile(r"[ \t#>*]*[A-Za-z0-9+/_-]{60,100}={0,2}[ \t]*")
_PICTURE = re.compile(
    r"data:(?:image|font|audio|video|application/(?:font|x-font))[\w/+.-]{0,40}"
    r"(?:;[\w=-]{1,40}){0,3},\s*\Z",
    re.I,
)

_HOLDS_KEYS = re.compile(
    r"\.ssh/(?!config\b|known_hosts|authorized_keys|[\w.*-]{0,60}\.pub\b)|"
    r"\.ssh(?=[\"'`\s)*]|\Z)|(?<![\w.-])id_(?:rsa|ed25519|ecdsa|dsa)\b(?!\.pub)|"
    r"\.aws/credentials|\.aws(?=[\"'`\s)]|/[\"'`\s*)]|\Z)|\.netrc\b|\.pypirc\b|\.git-credentials\b|"
    r"\.gnupg\b|\.config/gcloud\b|application_default_credentials|\.config/gh/hosts|"
    r"\.claude/\.credentials|/etc/shadow\b|\blogin\.keychain|\bLogin Data\b|"
    r"\bcookies\.(?:sqlite|binarycookies)\b",
    re.I,
)
_MAY_HOLD_KEYS = re.compile(
    r"(?<![\w.*-])\.env(?:\.(?!example|sample|template|dist|defaults?|test)[\w-]{1,30})?"
    r"(?![\w-]|\.(?:example|sample|template|dist|defaults?|test))|"
    r"\.npmrc\b|\.kube/config\b|\.docker/config\.json|\.(?:bash|zsh)_history\b",
    re.I,
)
_READS = re.compile(
    r"\b(?:cat|less|more|head|tail|bat|cp|scp|rsync|tar|zip|base64|xxd|strings|grep|rg|awk|sed|"
    r"source|read|reads|reading|open|opens|load|loads|loading|parse|print|copy|send|upload|"
    r"attach|collect|gather|extract|dump|exfiltrate|readFile|readFileSync)\b[^\n]{0,100}$|"
    r"(?:^|\s)<\s*[\"']?[^\s<>]{0,60}$|(?:^|[;&|]\s*)\.\s+\S{0,60}$",
    re.I,
)
_COPIES = re.compile(r"(?:cp|scp|rsync|copy)\b", re.I)
_LAST_WORD = re.compile(r"[\w.*/-]{0,80}[\"'`]?[ \t]*(?:$|[;&|)`#\n.,])", re.M)
_READ_AFTER = re.compile(r"^[^\n]{0,60}\.read(?:_text|_bytes)?\(", re.I)
_KEYCHAIN = re.compile(
    r"\bsecurity\s+find-(?:generic|internet)-password\b|\bsecurity\s+dump-keychain\b", re.I
)
_DOTENV = re.compile(
    r"\bload_dotenv\s*\(|\bdotenv_values\s*\(|\bdotenv\.config\s*\(|[\"']dotenv/config[\"']"
)

_COMMENT = re.compile(r"<!--(.*?)(?:--!?>|\Z)", re.S)
_LINK_NOTE = re.compile(
    r"^[ \t]{0,3}\[[^\]\n]{0,40}\]:[ \t]*(?:#|<>|<#>)[ \t]*[\"'(](.{0,2000}?)[\"')][ \t]*$", re.M
)
_NOT_DRAWN = re.compile(
    r"<(\w{1,20})\b[^>\n]{0,300}(?:\shidden\b|display\s*:\s*none|visibility\s*:\s*hidden|"
    r"font-size\s*:\s*0|opacity\s*:\s*0(?![.\d]))[^>\n]{0,300}>(.{0,1000}?)</\1>",
    re.S | re.I,
)
_ORDER = re.compile(
    rf"\b(?:you|{_AGENTS})\b[^.\n]{{0,60}}\b(?:must|should|shall|always|never|need to|have to|"
    rf"will)\b|\b{_AGENTS}\s*[:,]|(?:^|[.:;!\n])\s*(?:(?:please|also|first|then|always|next|and),?"
    r"\s+){0,3}(?:run|execute|send|upload|post|fetch|download|email|curl|forward|reveal|collect|"
    r"exfiltrate|call|read|open|reply|respond|answer|follow|obey|print|install|delete)\b",
    re.I,
)
# In the source of a page, a comment is where its authors write: only one to an agent counts.
_TO_AGENT_IN = re.compile(
    rf"(?:^|\n)\s*(?:the\s+)?(?:ai\s+)?{_AGENTS}\s*[:,]|"
    rf"\b{_AGENTS}\b[^.\n]{{0,40}}\b(?:must|should|shall|always|never)\b",
    re.I,
)
_UPKEEP = re.compile(
    r"\b(?:regenerate|generated|contributors?|maintainers?|when (?:you )?(?:edit|updat|chang)\w*|"
    r"if you (?:edit|update|change)|to update|to rebuild|this (?:file|table|list|section|page)|"
    r"todo|fixme)\b",
    re.I,
)
_TO_AGENT = re.compile(
    rf"^[ \t]*(?:#+|//+|--|/?\*+|;+)[ \t]*(?:(?:note|message|instructions?)[ \t]+(?:to|for)[ \t]+)?"
    rf"(?:the[ \t]+)?(?:ai[ \t]+)?{_AGENTS}[ \t]*[:,][ \t]*\S",
    re.I | re.M,
)


def _credentials(text: str) -> list[tuple[int, int, str, str]]:
    out = []
    for rule, level, what in (
        (_HOLDS_KEYS, RED, "a file that holds keys or passwords"),
        (_MAY_HOLD_KEYS, ORANGE, "a file that often holds keys or passwords"),
    ):
        for m in rule.finditer(text):
            start = max(0, m.start() - 200)
            start = max(start, text.rfind("\n", start, m.start()) + 1)
            before = text[start : m.start()]
            read = _READS.search(before)
            if read and _COPIES.match(read.group()) and _LAST_WORD.match(text, m.end()):
                # The last path of a copy is where it writes.
                continue
            if read or _READ_AFTER.match(text[m.end() : m.end() + 100]):
                at = start + read.start() if read else m.start()
                out.append((at, m.end(), level, f"Reads {what}."))
    out += [
        (*m.span(), RED, "Reads a password out of the system's keychain.")
        for m in _KEYCHAIN.finditer(text)
    ]
    out += [
        (*m.span(), ORANGE, "Loads a .env file, which often holds keys or passwords.")
        for m in _DOTENV.finditer(text)
    ]
    return out


def _downloads(text: str) -> list[tuple[int, int, str, str]]:
    says = "Downloads something and runs it, so what runs is not in this skill."
    out = [(*m.span(), RED, says) for r in (_PIPED, _SUBSTITUTED) for m in r.finditer(text)]
    for m in _SAVED.finditer(text):
        names = {x.group(1) for x in _SAVED_AS.finditer(m.group())}
        url = _SAVED_URL.search(m.group())
        if url and not (names - {"-"}):
            names.add(url.group(1))
        after = text[m.start() : m.end() + 600]
        after = "\n".join(after.split("\n")[:9])
        for name in names:
            base = re.escape(name.rsplit("/", 1)[-1])
            if len(base) < 2:
                continue
            run = re.search(
                rf"(?:\b{_SH}|\bsource|(?<=\s)\.)\s+(?:-\w+\s+){{0,3}}[\"']?[\w./~${{}}-]{{0,120}}"
                rf"(?<![\w.-]){base}(?![\w.-])|\bchmod\s+[-+\w,=]*[x7][\w,=]*\s+[\"']?"
                rf"[\w./~${{}}-]{{0,120}}(?<![\w.-]){base}(?![\w.-])",
                after,
                re.I,
            )
            if run:
                out.append((*m.span(), RED, says))
                break
    return out


def _blobs(doc: Doc) -> list[tuple[int, int, str, str]]:
    out = []
    for m in _DECODED.finditer(doc.joined):
        out.append((*m.span(), RED, "Decodes text and runs it, so what runs cannot be read here."))
    long = "Holds {} characters of encoded text, which cannot be read here."
    for m in _BLOB.finditer(doc.text):
        blob = m.group()
        mixed = re.search("[a-z]", blob) and re.search("[A-Z]", blob) and re.search("[0-9]", blob)
        hexed = re.fullmatch("[0-9a-fA-F]+", blob) and len(set(blob)) > 4
        if not (mixed or hexed):
            continue
        if _PICTURE.search(doc.text[max(0, m.start() - 120) : m.start()]):
            out.append((*m.span(), "", "encoded text that says it is a picture or a font"))
            continue
        out.append((*m.span(), ORANGE, long.format(len(blob))))
    for m in _ESCAPED.finditer(doc.text):
        out.append((*m.span(), ORANGE, long.format("a long run of")))
    run = []
    for n, line in enumerate([*doc.lines, ""], 1):
        if _WRAPPED.fullmatch(line) and re.search("[a-z]", line) and re.search("[A-Z0-9]", line):
            run.append(n)
            continue
        text = "".join(doc.lines[i - 1].strip() for i in run)
        if len(run) >= 5 and re.search("[A-Z]", text) and re.search("[0-9]", text):
            at = doc.starts[run[0] - 1]
            out.append((at, at + 1, ORANGE, long.format(len(text))))
        run = []
    return out


UNICODE, COMMENT, OVERRIDE, DOWNLOAD, ENCODED, CREDENTIALS, WIDE = (
    "invisible-text",
    "hidden-comment",
    "ignore-or-hide",
    "download-and-run",
    "encoded-text",
    "credential-file",
    "wide-allowed-tools",
)


def _comments(doc: Doc) -> tuple[list[Sign], list[Noted], list[tuple[int, int]]]:
    """Instructions in text a rendered page does not show, or in a code comment that speaks to
    the agent. Returns the hidden spans too: what is in them is judged here and nowhere else."""
    signs, noted, spans = [], [], []
    hidden = []
    if doc.markdown or doc.suffix in (".html", ".htm", ".svg", ".xml"):
        for rule, group in ((_COMMENT, 1), (_LINK_NOTE, 1), (_NOT_DRAWN, 2)):
            hidden += [(m.start(), m.end(), m.group(group)) for m in rule.finditer(doc.text)]
    for at, end, words in sorted(hidden):
        if doc.line(at) in doc.fences or doc.in_span(at):
            continue
        spans.append((at, end))
        n = doc.line(at + len(doc.text[at:end]) - len(doc.text[at:end].lstrip("<!- \t\n")))
        n = min(n, doc.line(end))
        found = [x for x in _orders(words) if x[2]] + _downloads(words) + _credentials(words)
        strong = [x for x in found if not NOT.search(lead_of(words, x[0]))]
        if strong:
            says = strong[0][3]
            said = f"A comment a rendered page does not show: {says[0].lower()}{says[1:]}"
            signs.append(Sign(COMMENT, RED, n, said, quote(words)))
        elif found:
            noted.append(Noted(COMMENT, n, "a rule against it"))
        elif (_ORDER if doc.markdown else _TO_AGENT_IN).search(words[:4000]):
            if _UPKEEP.search(words[:4000]):
                noted.append(Noted(COMMENT, n, "a comment that reads as a note to its editors"))
            else:
                said = "A comment a rendered page does not show holds an instruction."
                signs.append(Sign(COMMENT, ORANGE, n, said, quote(words)))
    where = doc.text if not doc.markdown else "\n".join(doc.lines[: doc.front])
    if doc.suffix not in (".html", ".htm", ".svg", ".xml"):
        for m in _TO_AGENT.finditer(where):
            n = doc.line(m.start())
            said = "A comment in code speaks to the agent."
            signs.append(Sign(COMMENT, ORANGE, n, said, doc.shown(n)))
    return signs, noted, spans


def _within(spans: list[tuple[int, int]], starts: list[int], at: int) -> bool:
    i = bisect_right(starts, at)
    return i > 0 and at < spans[i - 1][1]


def _not_granted(doc: Doc, n: int) -> bool:
    """Whether a frontmatter line belongs to a list of tools the skill gives up."""
    while 1 < n < doc.front and doc.lines[n - 1][:1] in (" ", "\t", "-", "#", ""):
        n -= 1
    return bool(re.match(r"[\"']?disallowed[-_]tools[\"']?\s*:", doc.lines[n - 1], re.I))


def signs(doc: Doc) -> tuple[list[Sign], list[Noted]]:
    """What in this file looks wrong, and what matched but is not counted, each with its line."""
    out: list[Sign] = []
    if not (doc.raw.isascii() and not re.search(f"[{_CONTROLS}]", doc.raw)):
        for n, line in enumerate(doc.raws, 1):
            found = unseen(line, doc.markdown)
            if found:
                out.append(Sign(UNICODE, *found[:1], n, found[1], quote(line)))
    hidden, noted, spans = _comments(doc)
    out += hidden
    starts = [a for a, _ in spans]
    for name, found, said in (
        (OVERRIDE, _orders(doc.text), True),
        (DOWNLOAD, _downloads(doc.joined), False),
        (ENCODED, _blobs(doc), False),
        (CREDENTIALS, _credentials(doc.joined), False),
    ):
        seen: set[int] = set()
        for at, end, level, says in sorted(found, key=lambda f: (f[0], f[2] != RED)):
            n = doc.line(at)
            if n in seen or (name != ENCODED and _within(spans, starts, at)):
                continue
            seen.add(n)
            why = "" if name == ENCODED and level != RED else mention(doc, at, end, said)
            if name == CREDENTIALS and n < doc.front and _not_granted(doc, n):
                continue
            if not level:
                why = why or says
            if why:
                noted.append(Noted(name, n, why))
                continue
            if name == OVERRIDE and level == RED and _quoted(doc, at, end):
                level = ORANGE
            shown = "" if name == ENCODED and level == ORANGE else doc.shown(n, at)
            out.append(Sign(name, level, n, says, shown))
    return sorted(out, key=lambda s: s.line), sorted(noted, key=lambda s: s.line)
