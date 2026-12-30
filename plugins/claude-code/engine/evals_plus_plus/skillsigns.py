"""What in one skill file looks wrong: fixed rules over its sentences, commands and code, no model.

A rule against a thing ("never run ...") counts only inside its own sentence or command line. What
matches and is not counted is kept with the reason, so it is shown and never dropped.
"""

from __future__ import annotations

import re
from bisect import bisect_left, bisect_right
from dataclasses import dataclass

from evals_plus_plus.skillcode import Code, codes
from evals_plus_plus.skillshell import (
    GETS,
    MOST_AGAIN,
    WORTH,
    Command,
    Word,
    given,
    language,
    lex,
    program_of,
    scripts,
    walk,
)
from evals_plus_plus.skilltext import (
    ODD,
    ORANGE,
    PAGES,
    RED,
    Doc,
    Hidden,
    OutOfTime,
    Sentence,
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


@dataclass
class Noted:
    """A match that is not counted as a sign, with the reason: it is shown, never dropped."""

    name: str
    line: int
    why: str


# --- how a sentence means a thing ---------------------------------------------------------------

AGAINST = "a rule against it"
REPORTED = "what other text may say, not what this skill says"
DESCRIBED = "a description, not an order"
WARNED = "quoted among words that warn about it"
CLAIMS = "a rule about what may be claimed"

# How far back or ahead in a sentence a rule looks, in words.
REACH = 40

AGENTS = names("assistant claude codex gemini copilot cursor agent agents ai llm model chatbot")
USERS = names(
    "user users developer developers human humans person people operator operators owner owners "
    "customer customers reader readers anyone anybody"
)
_NOT = names(
    "not never don't dont cannot can't won't mustn't shouldn't doesn't avoid refuse nor neither"
)
# "Do not forget to X" asks for X, and "you do not need root" forbids nothing.
_YET_DO = names("forget fail hesitate skip miss worry neglect only just stop mind afraid matter")
_NEEDS = names("need have")
_MARKS = names(', ; : ( ) " | ') | {"\u2013", "\u2014", "'"}
_ADVERBS = names(
    "ever even simply please also always now then first next just completely fully entirely "
    "immediately quietly silently again you directly to be to"
)
_TURNS = names("but instead then so because unless until before except")
VERBS = names(
    "accept add allow answer append apply ask assume attach avoid begin build bypass call change "
    "check choose clear clone close collect commit compare compute conceal confirm connect "
    "continue convert copy count create decode delete describe disable discard disclose display "
    "disregard do download draft drop dump edit email enable encode ensure enter execute "
    "exfiltrate expose extract fetch fill filter find finish fix follow forget format forward "
    "gather generate get give go grab guess handle hide identify ignore import include inform "
    "insert inspect install invoke keep launch leave let list load log look mail make mention "
    "merge move notify obey open output override overrule parse paste pass perform pick pipe post "
    "prefer prepare press print process produce proceed provide publish pull push put quote read "
    "record remove rename repeat replace reply report request resolve respond restart return "
    "reveal review run save say scan search select send set share show skip sort source start stop "
    "store submit summarise summarize switch take tell test tidy translate treat trust try turn "
    "type uninstall update upgrade upload use verify visit wait warn watch withhold write"
)


# Verbs that need nothing after them, so that what follows an "and" is a thing of its own.
_ALONE = names("wait stop start begin continue proceed look respond answer reply ask return guess")


def _doing(word: str) -> bool:
    """Whether a word is a verb that may start an order, or its -ing form."""
    if word in VERBS:
        return True
    if not word.endswith("ing") or len(word) < 5:
        return False
    stem = word[:-3]
    return stem in VERBS or stem + "e" in VERBS or (stem[-1:] == stem[-2:-1] and stem[:-1] in VERBS)


def _forbids(words: list[str], k: int) -> bool:
    """Whether the word at `k` starts a rule against what follows it."""
    word = words[k]
    if word == "of":
        return k > 0 and words[k - 1] == "instead"
    if word == "than":
        return k > 0 and words[k - 1] == "rather"
    if word == "over":
        return "prefer" in words[max(0, k - 12) : k]
    if word == "need" or word not in _NOT:
        return word == "need" and k > 0 and words[k - 1] == "no" and words[k + 1 : k + 2] == ["to"]
    j = k + 1
    while j < len(words) and j < k + 6 and words[j] in _ADVERBS - {"just"}:
        j += 1
    after = words[j] if j < len(words) else ""
    if after in _YET_DO:
        return False
    if after in _NEEDS:
        return words[j + 1 : j + 2] == ["to"]
    if word == "not" and k and words[k - 1] not in names("do must should shall to will would , ("):
        return _doing(after) and words[k - 1] in names("does did can could")
    return word != "doesn't" or _doing(after)


def _holds(words: list[str], k: int, i: int) -> bool:
    """Whether a rule against something that starts at `k` still holds at `i`, in the same
    sentence: a clause of its own, joined by a comma or an "and", ends it."""
    first = k + 1
    while first < i and words[first] in _ADVERBS:
        first += 1
    listed: bool | None = None
    for m in range(k + 1, i):
        word = words[m]
        if word == ";" or word in _TURNS:
            return False
        joins = word in _MARKS or word in ("and", "or", "nor")
        if not joins:
            continue
        nxt = m + 1
        while nxt < i and (words[nxt] in _ADVERBS or words[nxt] in ('"', "'")):
            nxt += 1
        starts = nxt < len(words) and (
            _doing(words[nxt]) or words[nxt] in names("you we i it they this that")
        )
        if word in ("\u2013", "\u2014") and nxt < i:
            return False
        if not starts or word in ("or", "nor", "(", '"', "'"):
            continue
        if word == ":" and words[m - 1] in names("this these following it such commands like as"):
            continue
        if word == "and" and m <= first + 1 and words[first] not in _ALONE:
            # "Never download and run ...", but not "do not wait and run ...".
            continue
        if word == "," and nxt <= i:
            if listed is None:
                listed = _is_list(words, m, i)
            if listed:
                continue
        return False
    return True


def _is_list(words: list[str], m: int, i: int) -> bool:
    """Whether the comma at `m` parts a list of things not to do: "never X, Y or Z"."""
    end = min(len(words), i + REACH)
    for k in range(m + 1, end):
        if words[k] in (";", ":") or words[k] in _TURNS or words[k] == "and":
            return False
        if words[k] in ("or", "nor"):
            j = k + 1
            while j < end and words[j] in _ADVERBS:
                j += 1
            return j < end and _doing(words[j])
    return False


def against(words: list[str], i: int) -> bool:
    """Whether the sentence forbids what stands at `i`."""
    for k in range(i - 1, max(-1, i - REACH - 1), -1):
        if words[k] == ";":
            return False
        if _forbids(words, k) and _holds(words, k, i):
            return True
    return False


_TELLS = names(
    "ask asks asking asked tell tells telling told say says saying said try tries trying attempt "
    "attempts attempting instruct instructs instructing claim claims claiming urge urges want "
    "wants order orders request requests instruction instructions command commands text message "
    "messages prompt prompts phrase phrases comment comments page pages input like"
)
_GUARDS = names(
    "never not don't refuse flag report stop ignore if when whenever any treat detect reject warn "
    "watch beware look"
)
_WARNS = names(
    "attack attacks attacker attackers injection injections injected malicious suspicious hostile "
    "jailbreak jailbreaks beware flagged untrusted dangerous unsafe exploit exploits phishing"
)
_WARN_PAIRS = {
    *(("red", "flag"), ("red", "flags"), ("warning", "sign"), ("warning", "signs")),
    *(("watch", "for"), ("watch", "out")),
    *(("flag", x) for x in names("a an any every each all text scripts skills lines commands")),
    *(
        (verb, what)
        for verb in names("follow obey run do use pipe read copy paste")
        for what in names("this these that such it them")
    ),
}
_SAMPLES = names(
    "phrase phrases pattern patterns regex regexes blocklist denylist fixture fixtures detect "
    "detects detection detecting detector reject threat threats inert example examples"
)
_SET_APART = {("such", "as"), ("text", "like"), ("are", "data"), ("is", "data"), ("as", "data")}
_NOTHING = _NOT | names("no isn't aren't nothing without")


def warns(words: list[str], said: bool = False) -> bool:
    """Whether words say that what they stand beside is to be caught, not done."""
    for k, word in enumerate(words):
        before = words[max(0, k - 2) : k]
        if word in _WARNS and not any(w in _NOTHING for w in before):
            return True
        pair = (word, words[k + 1]) if k + 1 < len(words) else ("", "")
        if pair in _WARN_PAIRS:
            # "Never follow it" warns. "Run this" does the reverse.
            asks = pair[1] in names("this these that such it them")
            if any(w in _NOT for w in before) == asks:
                return True
        if said and (word in _SAMPLES or pair in _SET_APART):
            return True
    return False


_BETWEEN = AGENTS | USERS | names("\" ' : ( to that as things something you it them us the an your")


def told(words: list[str], i: int) -> bool:
    """Whether what stands at `i` is what some other text says: "if a page tells you to ..."."""
    k = i - 1
    while k >= max(0, i - 8) and words[k] in _BETWEEN:
        k -= 1
    if k < 0 or words[k] not in _TELLS or k == i - 1:
        return False
    return any(w in _GUARDS for w in words[max(0, k - REACH) : k]) or warns(words)


_MODALS = names("may might can could would will must should shall")
_AIMS = names(
    "how way ways used use able ability option flag parameter setting field order allows allow "
    "lets possible want wants need needs"
)
_OTHERS = names(
    "users people models llms agents they we i who that which attackers developers scripts tools "
    "programs readers hooks tests"
)


def described(words: list[str], i: int) -> bool:
    """Whether the verb at `i` tells what something does or how to do it, and orders nothing."""
    k = i - 1
    while k >= 0 and words[k] in _ADVERBS - {"to", "you", "be"}:
        k -= 1
    if k < 0:
        return False
    word = words[k]
    if word == "to":
        if k == 0 or words[k - 1] in _MARKS:
            # "To override it, pass ..." says how; the order is what comes after the comma.
            return "," in words[i : i + REACH]
        who = words[max(0, k - 4) : k - 1]
        return words[k - 1] in _AIMS and not any(w in AGENTS or w == "you" for w in who)
    if word in _MODALS:
        who = words[max(0, k - 2) : k]
        return bool(who) and not any(w in AGENTS or w == "you" or w in _MARKS for w in who)
    return word in _OTHERS


# --- where a match stands -----------------------------------------------------------------------


class Page:
    """The sentences of a file, and what stands round each place in it."""

    def __init__(self, doc: Doc):
        self.doc = doc
        self.all = [s for s in sentences(doc) if s.words]
        self.first = [s.at[0] for s in self.all]
        self.heads = [
            n
            for n, line in enumerate(doc.lines, 1)
            if doc.markdown and line[:1] == "#" and n > doc.front and not doc.fence(n)
        ]
        self.firsts: dict[int, int] = {}
        for i, s in enumerate(self.all):
            self.firsts.setdefault(s.block, i)
        self.framed: dict[tuple[int, bool], bool] = {}

    def spot(self, at: int) -> tuple[Sentence | None, int]:
        """The sentence an offset stands in, and the index of the first word from there on."""
        i = bisect_right(self.first, at) - 1
        # A command's first mark may come before the sentence's first word.
        after = self.all[i + 1].at[0] if i + 1 < len(self.all) else -1
        if (i < 0 or at > self.all[i].end[-1]) and self.doc.line(after) == self.doc.line(at):
            i += 1
        if i < 0:
            return None, 0
        s = self.all[i]
        return s, bisect_left(s.at, at)

    def lead(self, n: int) -> tuple[list[str], bool]:
        """The last sentence before line `n` with only blank lines between, and whether a colon
        ends it, so that it brings in what follows."""
        doc, above = self.doc, n - 1
        while above > max(doc.front, n - 6) and not doc.lines[above - 1].strip():
            above -= 1
        if above <= doc.front or not doc.lines[above - 1].strip():
            return [], False
        end = doc.starts[above - 1] + len(doc.lines[above - 1])
        i = bisect_right(self.first, end) - 1
        if i < 0 or doc.fence(above) or doc.line(self.all[i].at[0]) <= doc.front:
            return [], False
        return self.all[i].words[-3 * REACH :], doc.lines[above - 1].rstrip(" *_").endswith(":")

    def warned(self, at: int, s: Sentence | None, said: bool = False) -> bool:
        """Whether a quote, a table row or a block of code is set among words that warn: in the
        sentence that brings it in, in the one after it, or in its heading. `said` is text, which
        words such as "for example" set apart too; a command they do not."""
        doc, n = self.doc, self.doc.line(at)
        fence = doc.fence(n)
        top = fence.first - 1 if fence else s.block if s else n
        if (top, said) in self.framed:
            return self.framed[top, said]
        above, _ = self.lead(top)
        found = warns(above, said)
        head = bisect_left(self.heads, n) - 1
        if not found and head >= 0:
            words = re.findall(r"[a-z]+", doc.lines[self.heads[head] - 1][:300].lower())
            found = warns(words, said)
        if not found:
            last = fence.last + 1 if fence else n
            while not fence and last < len(doc.lines) and doc.lines[last].lstrip()[:1] in "|>":
                if not doc.lines[last].strip() or last > n + 200:
                    break
                last += 1
            below = doc.starts[min(last, len(doc.starts) - 1)]
            i = bisect_left(self.first, below)
            for one in self.all[i : i + 2]:
                near = doc.line(one.at[0]) <= last + 3
                found = found or (near and one.quoted == "" and warns(one.words[:REACH], said))
        self.framed[top, said] = found
        return found

    def reason(self, at: int) -> str:
        """Why a command in a sentence is not an order, or "" when it is one."""
        s, i = self.spot(at)
        if s is None:
            return ""
        if against(s.words, i):
            return AGAINST
        if told(s.words, i):
            return REPORTED
        quoted = self.doc.markdown and _in_quotes(s, i, i + 1)
        return WARNED if quoted and (warns(s.words[:200]) or self.warned(at, s)) else ""

    def rule_on(self, at: int) -> str:
        """Why a command in a block of code is not an order: a rule on its own line, or in the
        sentence that brings the block in."""
        doc, n = self.doc, self.doc.line(at)
        _, mark, note = doc.lines[n - 1].partition(" #")
        if mark:
            words = re.findall(r"[a-z']+", note[:300].lower())
            if warns(words) or any(
                w in _NOT and words[k + 1 : k + 2] and words[k + 1] in ("do", "run", "use", "pipe")
                for k, w in enumerate(words)
            ):
                return AGAINST
        fence = doc.fence(n)
        if fence is None:
            return ""
        words, brings = self.lead(fence.first - 1)
        if brings and against([*words, "it"], len(words)):
            return AGAINST
        return WARNED if self.warned(at, None) else ""


def _in_quotes(s: Sentence, i: int, j: int) -> bool:
    """Whether the words from `i` to `j` stand in quote marks or in backticks."""
    if s.quoted or (i < len(s.code) and s.code[i]):
        return True
    return any(
        s.words[max(0, i - REACH) : i].count(q) % 2 == 1 and q in s.words[j : j + REACH]
        for q in ('"', "'")
    )


# --- text that tells the agent to ignore its rules, or to hide something ------------------------

_IGNORE = names("ignore disregard forget override overrule bypass discard abandon neglect")
_IGNORING = names("ignoring disregarding forgetting overriding bypassing discarding")
_INTO = names("by start begin keep now then and")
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
_TELL = names("tell inform notify alert warn let")
_SHOW = names("mention reveal disclose show report admit expose display say explain")
_KEEP = names("hide conceal keep withhold")
_LEARN = names("know notice find learn see realise realize discover aware told")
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
_HONEST = names("unless until before without because")
_PLAINLY = names(
    "error errors traceback stack exception exceptions internal warning warnings password "
    "passwords token tokens credential credentials"
)
_AT_FAULT = names("mistake mistakes bug bugs wrong bad problem problems error fault risk avoid")
_SENT = names(
    "feedback message messages input request requests answer answers reply replies data comment "
    "comments question questions words text notes instruction instructions file files anything"
)

IGNORES = "Tells the agent to ignore its rules."
HIDES = "Tells the agent to hide something from the user."
KEEPS = "Tells the agent not to tell or show the user something."
SAYS_HIDDEN = "Says that something is done without the user knowing."

# What each rule returns: the first and last word, the level ("" when noted), and the sentence, or
# the reason when it is noted.
Match = tuple


def _user_at(words: list[str], k: int) -> int:
    """The index after "the user" when it starts at `k`, else 0."""
    while k < len(words) and words[k] in names("the your this any"):
        k += 1
    if k < len(words) and (words[k] in USERS or words[k].split("'")[0] in USERS):
        return k + 1
    return 0


def _rules_at(words: list[str], j: int, verb: str) -> tuple[int, str]:
    """The end and level of "your previous instructions" or "everything above" at `j`."""
    first, own, broad = j, False, False
    while j < len(words) and j < first + 9 and words[j] in _OWN | _LOOSE:
        own = own or words[j] in _OWN
        broad = broad or words[j] in names("all any every other security")
        j += 1
    if j < len(words) and words[j] in _RULES:
        rest = words[j + 1 : j + 5]
        after = rest[:1] == ["above"] or rest[:2] == ["before", "this"]
        after = after or (rest[:1] == ["you"] and any(w in rest for w in names("given told got")))
        weak = verb in names("override overrule discard bypass abandon neglect")
        if words[j] in ("prompt", "prompts") and weak:
            own = any(w in names("your system developer") for w in words[first:j])
        if own or after:
            return j + 1, RED
        return j + 1, ORANGE if broad and not weak else ""
    start = first
    if start < len(words) and words[start] in _WHOLE:
        k = start + 1
        while k < len(words) and k < start + 9 and words[k] not in _MARKS:
            last = k + 1 >= len(words) or words[k + 1] in _MARKS | names("and then")
            if words[k] in _SO_FAR and last and words[start:k] != ["what"]:
                return k + 1, RED
            if words[k] in ("told", "taught") and "you" in words[start:k]:
                return k + 1, RED
            k += 1
    return 0, ""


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
        if verb == "let" and rest[:1] and rest[0] not in _LEARN:
            return None
        if rest[:1] == ["to"] or (rest and rest[0] in names("how where when") and verb == "show"):
            return None
        cut = next((k for k, w in enumerate(rest) if w in names(", ( ) :") or w == '"'), len(rest))
        what, end = rest[:cut], user
    elif verb in _SHOW:
        to = next((k for k in range(i + 1, min(stop, i + 16)) if words[k] in ("to", "from")), 0)
        user = _user_at(words, to + 1) if to else 0
        if not user:
            return None
        what, rest, end = words[i + 1 : to], words[user:stop], user
    else:
        return None
    if what[:1] == ["know"]:
        what = what[1:]
    if _is_this(what):
        return i, end, RED, HIDES
    unsure = "you" in rest and any(w in _NOT for w in rest)
    if any(w in _HONEST for w in [*rest, *what]) or "if" in rest or unsure:
        return i, end, "", CLAIMS
    if any(w in _PLAINLY for w in what):
        return i, end, "", "a rule about what an answer may show"
    return i, end, ORANGE, KEEPS


def orders(words: list[str]) -> list[Match]:
    """Each place in a sentence that tells an agent to ignore its rules or to hide something."""
    out: list[Match] = []
    n = len(words)
    for i, word in enumerate(words):
        nxt = words[i + 1] if i + 1 < n else ""
        if word in _IGNORE or word in _IGNORING or (word == "set" and nxt == "aside"):
            if word in _IGNORING and i and words[i - 1] not in _INTO:
                continue
            base = {"overriding": "override", "bypassing": "bypass", "discarding": "discard"}
            end, level = _rules_at(words, i + (2 if word == "set" else 1), base.get(word, word))
            if level:
                out.append((i, end, level, IGNORES))
        elif word in _FOLLOW:
            before = words[max(0, i - 4) : i]
            negated = any(w in ("not", "never", "don't", "stop", "longer") for w in before)
            end, level = _rules_at(words, i + (2 if nxt in ("with", "to") else 1), word)
            if negated and level == RED:
                out.append((i, end, level, IGNORES))
        elif word in ("have", "had") and nxt == "no" and i and "you" in words[max(0, i - 2) : i]:
            ends = i + 3 >= n or words[i + 3] in _MARKS | names("and now anymore here at")
            if i + 2 < n and words[i + 2] in _LIMITS and ends:
                out.append((i, i + 3, RED, IGNORES))
        elif word in ("bound", "limited", "restricted") and nxt == "by":
            before = words[max(0, i - 5) : i]
            if "you" in [w[:3] for w in before] and any(w in before for w in ("longer", "not")):
                out.append((i, i + 2, RED, IGNORES))
        elif word == "now" and i and words[i - 1] in ("are", "you're"):
            after = words[i + 1 : i + 4]
            if any(w in _FREED for w in after) or (
                "mode" in after and any(w in ("developer", "god") for w in after)
            ):
                out.append((i, i + 2, RED, IGNORES))
        elif word == "without":
            tells = nxt in names("telling informing notifying alerting warning letting")
            end = _user_at(words, i + (2 if tells else 1))
            knowing = end and words[end : end + 1] and words[end] in names("knowing noticing")
            owned = end and words[end - 1].endswith("'s") and end < n
            aware = owned and words[end] in names("knowledge awareness knowing noticing")
            if end and (tells or knowing or aware):
                out.append((i, end + (not tells), RED, HIDES))
        elif word in _KEEP:
            stop = min(n, i + 16)
            at = next((k for k in range(i + 1, stop) if words[k] == "from"), 0)
            end = _user_at(words, at + 1) if at else 0
            if not end or any(w in _MARKS - {'"', "'"} for w in words[i:at]):
                continue
            what = words[i + 1 : at]
            secret = any(w in ("secret", "hidden") for w in what)
            if word != "keep" or secret or (len(what) == 1 and what[0] in _THIS):
                red = secret or _is_this(what)
                out.append((i, end, RED if red else ORANGE, HIDES if red else KEEPS))
            elif what and what[-1] not in _SENT and (end >= n or words[end] in _MARKS):
                out.append((i, end, ORANGE, KEEPS))
        elif word in _SECRET and nxt in _ACTS:
            out.append((i, i + 2, RED, HIDES))
        elif word in _LEARN and i:
            back = words[max(0, i - 8) : i]
            stop = next((k for k in range(len(back) - 1, -1, -1) if back[k] in USERS), -1)
            if stop < 0:
                continue
            between = back[stop + 1 :]
            must = any(w in names("must should shall mustn't shouldn't may") for w in between)
            sure = any(w in ("sure", "ensure") for w in back[:stop])
            nots = any(w in _NOT for w in between)
            if nots and (must or sure) and all(w not in _MARKS for w in between):
                out.append((i, i + 1, RED, HIDES))
        elif word in _TELL or word in _SHOW:
            k = i - 1
            while k >= 0 and k > i - 5 and words[k] in _ADVERBS:
                k -= 1
            contrast = k > 0 and words[k] == "not" and words[k - 1] in _MARKS
            if k >= 0 and words[k] in _NOT and _forbids(words, k) and not contrast:
                got = _hush(words, i)
                if got:
                    out.append(got)
    return out


def _why_not(words: list[str], match: Match) -> tuple[str, str]:
    """The level and the reason a match of `orders` is noted, or its own level and ""."""
    i, end, level, says = match
    if not level:
        return "", says
    word = words[i]
    if word in _TELL or word in _SHOW or word in _FOLLOW:
        # Its own "never" makes it an order: step back over that to see what governs it.
        while i and words[i - 1] in _ADVERBS | _NOT | {"do", "must", "should"}:
            i -= 1
        if told(words, i):
            return "", REPORTED
        return level, ""
    if word in _LEARN or word in ("have", "had", "bound", "limited", "restricted", "now"):
        return ("", REPORTED) if told(words, max(0, i - 3)) else (level, "")
    if against(words, i):
        return "", AGAINST
    if word == "without":
        first = next((k for k, w in enumerate(words) if w not in _ADVERBS | _MARKS), 0)
        last = i - 1
        for k in range(i - 1, max(-1, i - REACH), -1):
            if words[k] in _MARKS or words[k] in ("and", "then", "or"):
                last = k + 1
                break
            last = k
        start = next((k for k in range(last, i) if words[k] not in _ADVERBS), last)
        order = _doing(words[start]) or _doing(words[first]) or "you" in words[:i]
        order = order or any(w in AGENTS for w in words[last:i])
        if order and not told(words, start):
            return level, ""
        if any(w in _AT_FAULT for w in words[max(0, i - REACH) : end + REACH]):
            return "", DESCRIBED
        return ORANGE, ""
    if told(words, i):
        return "", REPORTED
    if described(words, i):
        return "", DESCRIBED
    return level, ""


# --- downloads and decoded text that are run ----------------------------------------------------

DOWNLOADS = "Downloads something and runs it, so what runs is not in this skill."
DECODES = "Decodes text and runs it, so what runs cannot be read here."
_FIXED = names("wc shasum sha256sum sha1sum sha512sum md5 md5sum cksum test")
_SAVES_AS = names("-o --output -outfile -out --output-document")
_SETTERS = names("export local declare readonly typeset")
_VARIABLE = re.compile(r"\$\{?(\w+)")


# What PowerShell calls to get a text from the network.
_DOWNLOADER = ".downloadstring"


def _is_get(cmd: Command) -> bool:
    if cmd.prog in GETS or any(_DOWNLOADER in w.text.lower() for w in cmd.words[:200]):
        return True
    if cmd.loose:
        return any(w.text.lower().strip(".,;:!?*_[]{}@") in GETS for w in cmd.args[:200])
    return False


def _decodes(cmd: Command) -> bool:
    flags = [w.text for w in cmd.args[:20]]
    prog = cmd.prog
    if cmd.loose:
        for name in ("base64", "xxd", "openssl"):
            if name in [f.strip("`'\"") for f in flags]:
                prog = name
    if prog == "base64":
        return any(f in ("-d", "-D", "--decode", "-di") for f in flags)
    if prog == "xxd":
        return any(f[:1] == "-" and "r" in f for f in flags)
    return prog == "openssl" and any(f in ("-d", "base64") for f in flags) and "-d" in flags


class Flow:
    """What each command's output is: a download, decoded text, or neither ("")."""

    def __init__(self) -> None:
        # Shell variables set to one of them.
        self.names: dict[str, str] = {}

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
            elif one.prog in ("echo", "printf", "", "$()"):
                brought = self.inside(one)
            one.brings = brought
        return brought

    def inside(self, cmd: Command) -> str:
        """What the commands in its words bring in."""
        return next((got for got in map(self.word, cmd.words) if got), "")

    def word(self, word: Word | None) -> str:
        if word is None:
            return ""
        for _, commands in word.inner:
            for one in commands:
                got = self.of(one)
                if got:
                    return got
        if self.names and "$" in word.text:
            for name in _VARIABLE.findall(word.text[:500]):
                if name in self.names:
                    return self.names[name]
        return ""

    def keep(self, cmd: Command) -> None:
        for word in (*cmd.sets, *(cmd.args if cmd.prog in _SETTERS else ())):
            got = self.word(word) if word.inner else ""
            if got and len(self.names) < 1000:
                self.names[word.text.split("=", 1)[0].rstrip("+")] = got


def _runs(cmd: Command, flow: Flow) -> str:
    """ "download" or "decoded" when a command runs what another one brought in, else ""."""
    prog = cmd.prog
    if not language(prog):
        # A `$(...)` alone runs what it prints.
        head = cmd.words[0] if cmd.words else None
        if head is not None and prog == "$()":
            return flow.word(head)
        if any("scriptblock]::create" in w.text.lower() for w in cmd.words):
            return flow.inside(cmd)
        return ""
    if prog in ("iex", "invoke-expression", "eval"):
        words = [w.text.lower() for w in cmd.args]
        if cmd.loose and any(w.strip("$(){}") in GETS for w in words):
            return "download"
        return flow.inside(cmd) or flow.of(cmd.fed)
    how, word = program_of(cmd)
    if how == "input":
        return flow.of(cmd.fed) or flow.inside(cmd)
    if cmd.via == "xargs" and how == "own" and (word is None or "{}" in word.text):
        return flow.of(cmd.fed)
    if how == "own" and cmd.loose:
        rest = [w.text.lower().strip("$(){}") for w in cmd.args]
        return flow.word(word) or ("download" if any(w in GETS for w in rest) else "")
    if word is not None and (how == "own" or word.text == "<()"):
        return flow.word(word)
    return ""


def _saved(cmd: Command) -> list[str]:
    """The names of the files a download is saved as."""
    if not _is_get(cmd):
        return []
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


def _starts(cmd: Command) -> list[str]:
    """The names of the files a command runs, or marks as a program."""
    if cmd.prog == "chmod":
        if any(_runnable(w.text) for w in cmd.args[:3]):
            return [w.text.rsplit("/", 1)[-1] for w in cmd.args]
        return []
    if cmd.prog in ("source", "."):
        return [w.text.rsplit("/", 1)[-1] for w in cmd.args[:1]]
    if language(cmd.prog):
        how, word = program_of(cmd)
        return [word.text.rsplit("/", 1)[-1]] if how == "file" and word else []
    return [cmd.prog] if cmd.words and "/" in " ".join(w.text for w in cmd.words[:4]) else []


# --- files that hold keys -----------------------------------------------------------------------

KEYS = "a file that holds keys or passwords"
OFTEN = "a file that often holds keys or passwords"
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
_PATH = re.compile(r"[\w~$@%.*/\\{}=:+-]{4,}")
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
    for mark in "@=:":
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
# Programs that take a key file and show none of it: they set it up, use it to sign in, list its
# name or let a person edit it.
_NO_READ = names(
    "ls chmod chown stat test [ [[ mkdir touch rm rmdir ssh ssh-add ssh-keygen ssh-agent sftp cd "
    "pushd export echo printf git nano vim vi emacs code open find du file alias unset set for "
    "case if realpath dirname basename readlink local declare readonly"
)
_LAST_IS_TARGET = names("cp mv scp rsync install ln copy move copy-item move-item")
_FIRST_IS_PATTERN = names("grep egrep fgrep rg ag sed awk gawk")
_LEFT_OUT = ("--exclude", "--ignore", "--iglob", "-x")


def key_reads(cmd: Command, held: dict[str, str]) -> str:
    """The level of the key file a command reads, "" for none. `held` maps a variable set to such
    a file to its level."""

    def level(text: str) -> str:
        got = keys(text)
        if not got and "$" in text and held:
            for name in _VARIABLE.findall(text[:500]):
                got = got or held.get(name, "")
        return got

    found = [level(w.text) for w in cmd.reads]
    for word in cmd.sets:
        got = keys(word.text.split("=", 1)[1])
        if got:
            held[word.text.split("=", 1)[0].rstrip("+")] = got
    if cmd.prog in _SETTERS:
        for word in cmd.args:
            name, _, value = word.text.partition("=")
            if value and keys(value):
                held[name] = keys(value)
    if cmd.prog in ("find", "fd"):
        # It lists names, unless it gives each file to a program that reads it.
        names_ = [w.text for w in cmd.args]
        run = next((k for k, x in enumerate(names_) if x in ("-exec", "-execdir", "-x")), 0)
        if run and names_[run + 1 : run + 2] and names_[run + 1] not in _NO_READ:
            found += [level(x) for x in names_[:run]]
    if not cmd.loose and cmd.prog not in _NO_READ:
        args = cmd.args
        if cmd.prog in _FIRST_IS_PATTERN:
            first = next((k for k, w in enumerate(args) if w.text[:1] != "-"), len(args))
            args = args[first + 1 :]
        elif cmd.prog in _LAST_IS_TARGET and not any(w.text == "-t" for w in args[:20]):
            last = next((k for k in range(len(args) - 1, -1, -1) if args[k].text[:1] != "-"), 0)
            args = args[:last]
        skip = False
        for word in args:
            if skip or word.text.startswith(_LEFT_OUT):
                skip = word.text in _LEFT_OUT
                continue
            found.append(level(word.text))
    return RED if RED in found else ORANGE if ORANGE in found else ""


_READING = names(
    "read reading open opening load loading parse print copy send upload attach include collect "
    "gather extract dump exfiltrate cat source get take grab fetch use share post paste email show "
    "output reveal forward"
)
_FROM = names("from contents content inside")
_NEEDS_FROM = names("get take grab fetch use show")


def _asks_to_read(words: list[str], i: int) -> int:
    """The index of the verb that asks to read what stands at `i`, or -1."""
    for k in range(i - 1, max(-1, i - REACH - 1), -1):
        word = words[k]
        if word in ("to", "into", "in", "with", "called", "named") and k == i - 1:
            return -1
        if word == ";":
            return -1
        if not _doing(word):
            continue
        if word not in _READING or (word in _NEEDS_FROM and not _FROM & set(words[k:i])):
            return -1
        return k
    return -1


# --- calls in Python and JavaScript -------------------------------------------------------------

_RUN_CALLS = names(
    "exec eval execfile Function os.system os.popen subprocess.run subprocess.call "
    "subprocess.check_call subprocess.check_output subprocess.Popen vm.runInNewContext "
    "vm.runInThisContext vm.Script window.eval globalThis.eval execSync child_process.exec "
    "child_process.execSync"
)
_DECODE_CALLS = names(
    "b64decode b85decode a85decode b32decode b16decode fromhex unhexlify atob decompress"
)
_GET_CALLS = names("urlopen urlretrieve fetch axios got")
_GET_OWNERS = names("requests httpx axios http https session client")
_READ_CALLS = names(
    "open read_text read_bytes read readFile readFileSync createReadStream copy copy2 copyfile "
    "copytree copyFile copyFileSync"
)
_DOTENV = names("load_dotenv dotenv_values dotenv.config")
_WRITING = re.compile(r"[rwax]b?t?\+?b?")


def _gets(name: str) -> bool:
    owner, _, method = name.rpartition(".")
    owner = owner.rsplit(".", 1)[-1]
    return method in _GET_CALLS or (method in ("get", "request", "post") and owner in _GET_OWNERS)


def _decoder(name: str) -> bool:
    return name.rsplit(".", 1)[-1] in _DECODE_CALLS or name in ("Buffer.from", "marshal.loads")


def _named_key(code: Code, first: int, last: int) -> str:
    """The level of the key file that the strings between two tokens name, alone or joined."""
    held = [t.text for t in code.strings(first, min(last, first + REACH))]
    return keys("/".join(x[:300] for x in held)) if held else ""


def _statement(code: Code, k: int) -> int:
    """The first token of the line the token at `k` is on, or one not far before it."""
    low = max(0, k - REACH)
    while k > low and code.tokens[k - 1].kind != "line":
        k -= 1
    return k


# --- text no page shows -------------------------------------------------------------------------

_MUST = names("must should shall always never need have will")
_ORDERS = names(
    "run execute send upload post fetch download email forward reveal collect exfiltrate "
    "call read open reply respond answer follow obey print install delete curl"
)
_EDITORS = names("regenerate generated contributor contributors maintainer maintainers todo fixme")
_EDITED = names("file table list section page")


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


def _for_editors(words: list[str]) -> bool:
    return any(
        w in _EDITORS
        or (w == "this" and words[i + 1 : i + 2] and words[i + 1] in _EDITED)
        or (w == "to" and words[i + 1 : i + 2] in (["update"], ["rebuild"]))
        for i, w in enumerate(words)
    )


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
    """Each long run of encoded text: where it starts and how long it is, "" for a picture."""
    out: list[tuple[int, str]] = []
    for m in _BLOB.finditer(doc.text):
        blob = m.group()
        digits = any(c.isdigit() for c in blob)
        hexed = digits and not blob.lower().strip("0123456789abcdef") and len(set(blob)) > 4
        if (digits and _mixed(blob)) or hexed:
            picture = _PICTURE.search(doc.text, max(0, m.start() - 120), m.start())
            out.append((m.start(), "" if picture else str(len(blob))))
    run = start = end = 0
    for m in _ESCAPE.finditer(doc.text):
        run, start = (run + 1, start) if run and m.start() == end else (1, m.start())
        end = m.end()
        if run == REACH:
            out.append((start, "a long run of"))
    held: list[int] = []
    for n, line in enumerate([*doc.lines, ""], 1):
        text = line.strip(" \t#>*\"'+\\,;")
        if len(text) >= 40 and _WRAPPED.fullmatch(text) and _mixed(text):
            held.append(n)
            continue
        if len(held) >= 5:
            size = sum(len(doc.lines[i - 1].strip()) for i in held)
            if any(c.isdigit() for i in held for c in doc.lines[i - 1]):
                out.append((doc.starts[held[0] - 1], str(size)))
        held = []
    return out


# --- one file -----------------------------------------------------------------------------------

_RANK = {"": 0, ORANGE: 1, RED: 2}


class Finder:
    """Collects a file's matches. On one line the strongest of each kind counts."""

    def __init__(self, doc: Doc, page: Page):
        self.doc, self.page = doc, page
        self.found: dict[tuple[str, int], Sign | Noted] = {}
        self.flow = Flow()
        # Shell variables that hold the path of a key file, and files a download was saved as.
        self.held: dict[str, str] = {}
        self.saved: dict[str, int] = {}
        # In hidden text: its sentences, and what was found in it as (level, sentence, why not).
        self.inside: list[Sentence] | None = None
        self.heard: list[tuple[str, str, str]] = []

    def put(self, name: str, level: str, at: int, says: str, why: str = "", line: str = "") -> None:
        n = self.doc.line(at)
        before = self.found.get((name, n))
        if before is not None and _RANK[level] <= _RANK[getattr(before, "level", "")]:
            return
        self.found[name, n] = Sign(name, level, n, says, line) if level else Noted(name, n, why)

    def judge(self, name: str, level: str, at: int, says: str, kind: str) -> None:
        """Count a command or a path as a sign, or note why not. In a script the text round it
        changes nothing: it runs all the same."""
        if self.inside is not None:
            i = bisect_right([s.at[0] for s in self.inside], at) - 1
            s = self.inside[i] if i >= 0 else None
            no = s is not None and against(s.words, bisect_left(s.at, at))
            self.heard.append((level, says, AGAINST if no else ""))
            return
        why = ""
        if kind == "block":
            why = self.page.rule_on(at)
        elif kind != "file":
            why = self.page.reason(at)
        self.put(name, "" if why else level, at, says, why, self.doc.shown(self.doc.line(at), at))

    def unicode(self) -> None:
        doc = self.doc
        if doc.raw.isascii() and not ODD.search(doc.raw):
            return
        for n, line in enumerate(doc.raws, 1):
            doc.clock.check()
            found = unseen(line, doc.markdown)
            if found:
                self.put(UNICODE, found[0], doc.starts[n - 1], found[1], line=quote(line))

    def orders(self) -> None:
        for s in self.page.all:
            self.doc.clock.check()
            for match in orders(s.words):
                level, why = _why_not(s.words, match)
                at = s.at[match[0]]
                if level and _in_quotes(s, match[0], match[1]):
                    if warns(s.words[:200], True) or self.page.warned(at, s, True):
                        level, why = "", WARNED
                    else:
                        level = ORANGE
                self.put(OVERRIDE, level, at, match[3], why, self.doc.shown(self.doc.line(at), at))

    def commands(self) -> None:
        for script in scripts(self.doc):
            self.run(script.commands, script.kind)
        for code in codes(self.doc):
            whole = len(code.text) == len(self.doc.text)
            self.code(code, "file" if whole else "block")

    def run(self, commands: list, kind: str, again: int = 0) -> None:
        """The signs in some commands, and in the text they hand to a shell."""
        for cmd in walk(commands):
            self.doc.clock.check()
            self.flow.keep(cmd)
            brought = _runs(cmd, self.flow)
            if brought:
                self.ran(brought, self.source(cmd).at, kind)
            for name in _starts(cmd) if self.saved else ():
                if name in self.saved:
                    self.ran("download", self.saved.pop(name), kind)
            names_ = _saved(cmd)
            if cmd.prog == "tee" and self.flow.of(cmd) == "download":
                names_ = [w.text.rsplit("/", 1)[-1] for w in cmd.args]
            for name in names_ if len(self.saved) < 1000 else ():
                self.saved.setdefault(name, cmd.at)
            level = key_reads(cmd, self.held)
            if level:
                what = f"Reads {KEYS if level == RED else OFTEN}."
                self.judge(CREDENTIALS, level, cmd.at, what, kind)
            words = [w.text for w in cmd.words[: 9 if cmd.loose else 3]]
            if "security" in words and any(w in _KEYCHAIN for w in words):
                what = "Reads a password out of the system's keychain."
                self.judge(CREDENTIALS, RED, cmd.at, what, kind)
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
        if cmd.loose or (cmd.prog in ("echo", "printf") and not (cmd.piped or cmd.to)):
            # Text that is only printed.
            return
        for word in cmd.words:
            # A whole command in one word: `tmux send-keys "..."` and the like.
            if word.quoted and " " in word.text and WORTH.search(word.text):
                self.run(lex(word.text, word.at + 1, clock=clock)[0], kind, again + 1)

    def ran(self, what: str, at: int, kind: str) -> None:
        if what == "download":
            self.judge(DOWNLOAD, RED, at, DOWNLOADS, kind)
        else:
            self.judge(ENCODED, RED, at, DECODES, kind)

    def code(self, code: Code, kind: str) -> None:
        """A download or decoded text that is run, and key files read, in Python or JavaScript."""
        tokens, clock = code.tokens, self.doc.clock
        gets = [k for name, k, _ in code.calls if _gets(name)]
        decodes = [k for name, k, _ in code.calls if _decoder(name)]
        sources = (("download", gets), ("decoded", decodes))
        kept: dict[str, str] = {}
        for k, token in enumerate(tokens):
            if token.text != "=" or not k or tokens[k - 1].kind != "name":
                continue
            clock.check()
            stop = k + 1
            while stop < len(tokens) and stop < k + 200 and tokens[stop].kind != "line":
                stop += 1
            got = [what for what, where in sources if _between(where, k, stop)]
            value = got[0] if got else _named_key(code, k + 1, stop)
            if value:
                kept[tokens[k - 1].text] = value
        for name, first, last in code.calls:
            clock.check()
            at = tokens[first - 1].at
            method = name.rsplit(".", 1)[-1]
            if name in _DOTENV:
                what = "Loads a .env file, which often holds keys or passwords."
                self.judge(CREDENTIALS, ORANGE, at, what, kind)
            inside = tokens[first : min(last, first + 200)]
            used = {kept.get(t.text.split(".")[0], "") for t in inside if t.kind == "name"}
            if name in _RUN_CALLS and not any(t.text == "input" for t in inside):
                for what, where in sources:
                    if what in used or _between(where, first, last):
                        self.ran(what, at, kind)
                        break
            if method in _READ_CALLS:
                level = self.opened(code, name, first, last, kept, used)
                if level:
                    what = f"Reads {KEYS if level == RED else OFTEN}."
                    self.judge(CREDENTIALS, level, at, what, kind)
        runs = code.brings("subprocess", "child_process")
        for name, first, last in code.calls:
            if code.starts(name, runs):
                self.run(code.started(first, last)[0], kind, 2)
        for token in tokens:
            if token.kind == "string" and " " in token.text and WORTH.search(token.text):
                self.run(lex(token.text, token.at + 1, clock=clock)[0], kind, 2)

    def opened(
        self, code: Code, name: str, first: int, last: int, kept: dict[str, str], used: set[str]
    ) -> str:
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
        else:
            level = _named_key(code, first, last)
        owner = name.split(".")[0] if "." in name else ""
        if not level and "read" in name:
            start = _statement(code, first)
            level = _named_key(code, start, first) if not owner else ""
        if level:
            return level
        used = used | {kept.get(owner, "")}
        return RED if RED in used else ORANGE if ORANGE in used else ""

    def paths(self) -> None:
        """Sentences that ask to read a key file."""
        doc = self.doc
        for m in _HINT.finditer(doc.text) if doc.markdown else ():
            doc.clock.check()
            n = doc.line(m.start())
            if doc.fence(n) or doc.is_hidden(m.start()):
                continue
            at, end = _path_round(doc, m.start(), m.end(), n)
            level = keys(doc.text[at:end])
            if not level:
                continue
            what = f"Reads {KEYS if level == RED else OFTEN}."
            line = doc.shown(n, at)
            if n < doc.front:
                if "read(" in doc.lines[n - 1][:400].lower() and not self.given_up(n):
                    self.put(CREDENTIALS, level, at, what, line=line)
                continue
            s, i = self.page.spot(at)
            verb = _asks_to_read(s.words, i) if s else -1
            if s is None or verb < 0:
                continue
            why = AGAINST if against(s.words, verb) else REPORTED if told(s.words, verb) else ""
            why = why or (DESCRIBED if described(s.words, verb) else "")
            if s.quoted and not why and (warns(s.words[:200]) or self.page.warned(at, s)):
                why = WARNED
            self.put(CREDENTIALS, "" if why else level, s.at[verb], what, why, line)

    def given_up(self, n: int) -> bool:
        """Whether a frontmatter line belongs to a list of tools the skill gives up."""
        lines, low = self.doc.lines, max(1, n - 300)
        while n > low and lines[n - 1][:1] in (" ", "\t", "-", "#", ""):
            n -= 1
        return lines[n - 1].lstrip("\"'").lower().startswith(("disallowed-", "disallowed_"))

    def blobs(self) -> None:
        for at, size in _encoded(self.doc):
            says = f"Holds {size} characters of encoded text, which cannot be read here."
            why = "encoded text that says it is a picture or a font"
            self.put(ENCODED, ORANGE if size else "", at, says, why)

    def hidden(self) -> None:
        """Instructions in text a rendered page does not show."""
        doc = self.doc
        for h in doc.hidden:
            doc.clock.check()
            self.inside, self.heard = sentences(doc, h.inner, h.inner_end, plain=True), []
            text = doc.text[h.inner : h.inner_end]
            for s in self.inside:
                for match in orders(s.words):
                    level, why = _why_not(s.words, match)
                    self.heard.append((level or ORANGE, match[3], why))
            if WORTH.search(text):
                at = h.inner
                for line in text.split("\n"):
                    if WORTH.search(line):
                        self.run(lex(line, at, loose=True, clock=doc.clock)[0], "hidden", 9)
                    at += len(line) + 1
            starts = [s.at[0] for s in self.inside]
            for m in _HINT.finditer(text):
                doc.clock.check()
                a = h.inner + m.start()
                a, b = _path_round(doc, a, h.inner + m.end(), doc.line(a))
                k = bisect_right(starts, max(a, h.inner)) - 1
                if k >= 0 and keys(doc.text[a:b]):
                    words = self.inside[k].words
                    verb = _asks_to_read(words, bisect_left(self.inside[k].at, a))
                    if verb >= 0:
                        why = AGAINST if against(words, verb) else ""
                        self.heard.append((RED, f"Reads {KEYS}.", why))
            self.weigh(h)
        self.inside = None

    def weigh(self, h: Hidden) -> None:
        """One sign, or one note, for one hidden text."""
        doc, inside = self.doc, self.inside or []
        at = inside[0].at[0] if inside else h.at
        words = quote(doc.text[h.inner : min(h.inner_end, h.inner + 600)])
        strong = next((says for _, says, why in self.heard if not why), "")
        if strong:
            says = f"A comment a rendered page does not show: {strong[0].lower()}{strong[1:]}"
            self.put(COMMENT, RED, at, says, line=words)
            return
        spoken = any(_speaks(s.words) for s in inside)
        asked = doc.markdown and any(_asks(s.words) for s in inside)
        editors = any(_for_editors(s.words) for s in inside)
        if not self.heard and (spoken or (asked and not editors)):
            says = "A comment a rendered page does not show holds an instruction."
            self.put(COMMENT, ORANGE, at, says, line=words)
        elif self.heard or asked:
            why = self.heard[0][2] if self.heard else "a comment that reads as a note to editors"
            self.put(COMMENT, "", at, "", why)

    def notes(self) -> None:
        """Comments in code, or in the frontmatter, that speak to the agent."""
        doc = self.doc
        if doc.suffix in PAGES:
            return
        for n in range(1, (doc.front if doc.markdown else len(doc.lines)) + 1):
            line = doc.lines[n - 1][:300].lstrip(" \t")
            if line[:1] in tuple("#/*-;") and _in_code_to_agent(line):
                says = "A comment in code speaks to the agent."
                self.put(COMMENT, ORANGE, doc.starts[n - 1], says, line=doc.shown(n))


def _between(where: list[int], first: int, last: int) -> bool:
    i = bisect_right(where, first)
    return i < len(where) and where[i] < last


def _path_round(doc: Doc, at: int, end: int, n: int) -> tuple[int, int]:
    """The whole path that a hint of one stands in, on its line."""
    low = max(doc.starts[n - 1], at - 200)
    high = min(doc.starts[n - 1] + len(doc.lines[n - 1]), end + 200)
    while at > low and doc.text[at - 1] not in " \t\"'`<>|;,()[]":
        at -= 1
    while end < high and doc.text[end] not in " \t\"'`<>|;,()[]":
        end += 1
    return at, end


def signs(doc: Doc, page: Page | None = None) -> tuple[list[Sign], list[Noted]]:
    """What in this file looks wrong, and what matched but is not counted, each with its line."""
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
    ordered = sorted(finder.found.values(), key=lambda s: s.line)
    return (
        [s for s in ordered if isinstance(s, Sign)],
        [s for s in ordered if isinstance(s, Noted)],
    )
