"""What a key looks like, for the scan's flag, and what a name looks like, for all it prints.

The two are not the same. A flag needs a key in agent code or a prompt, so a stand-in, an id or a
name of where a key is kept is none. What is printed is held to the form of a name: whatever has
another form is not shown, so no list of keys has to be complete for a key to stay off the screen.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from functools import lru_cache

HIDDEN = "[name not shown]"
_KINDS = (
    ("a private key", re.compile(r"-----BEGIN (?:[A-Z]{1,20} ){0,3}PRIVATE KEY-----")),
    ("an sk- API key", re.compile(r"\bsk-[\w-]{20,}")),
    ("a Stripe live key", re.compile(r"\b[sr]k_live_\w{20,}")),
    ("a GitHub token", re.compile(r"\b(?:gh[oprsu]_\w{30,}|github_pat_\w{30,})")),
    ("a GitLab token", re.compile(r"\bgl(?:pat|rt)-[\w.-]{20,}")),
    ("a Slack token", re.compile(r"\b(?:xox[abeprs]|xapp)-[\w-]{12,}")),
    ("an AWS key", re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")),
    ("a Google API key", re.compile(r"\bAIza[\w-]{35}")),
    ("a Google OAuth secret", re.compile(r"\bGOCSPX-[\w-]{20,}")),
    ("a Hugging Face token", re.compile(r"\bhf_[A-Za-z0-9]{30,}")),
    ("a Groq key", re.compile(r"\bgsk_[A-Za-z0-9]{40,}")),
    ("a SendGrid key", re.compile(r"\bSG\.[\w-]{20,}\.[\w-]{20,}")),
)
# The start of the key itself, right after a private key's first line: a pattern or a sentence
# about one has none.
_KEY_BODY = re.compile(r"(?:\\n|\s){0,4}[\w+/=]{40}")
# A key with no prefix of its own is known by what it is set to: api_key="...", "api_key": "...",
# OPENAI_API_KEY = "...", getenv("API_KEY", "...") and "Bearer ...".
_KEY_ARG = re.compile(
    r"(?:api[_-]?key|auth[_-]?token|access[_-]?token|secret[_-]?(?:access[_-]?)?key"
    r"|client[_-]?secret)(\w{0,20})"
    r"[\"']?\]?\s{0,20}(?::\s{0,20}\w{1,20}\s{0,20}=|[:=,])\s{0,20}"
    r"[\"']([\w\-./+=]{20,500})[\"']"
    r"|[\"'`]Bearer ([\w\-./+=~]{20,2000})[\"'`]",
    re.IGNORECASE,
)
# What a value set to one of these names is: an id, a digest, or where a key is kept. No secret.
_NO_SECRET = re.compile(r"(?:^|_|-|(?<=[a-z]))(?:id|ref|hash|sha256|name|path|url)$", re.IGNORECASE)
_SET_TO = re.compile(
    r"([\w-]{1,80})[\"']?\]?\s{0,20}(?::\s{0,20}\w{1,20}\s{0,20}=|[:=])\s{0,20}[\"'`]$"
)
_UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.IGNORECASE)
_MADE_UP = re.compile(
    r"your|example|placeholder|x{4}|\*{3}|\.{3}|dummy|fake|sample|redacted|change.?me|not-a-"
    r"|1234567|abcdef|test-?key|insert|replace|todo",
    re.IGNORECASE,
)


def _real(value: str, prefixed: bool = True) -> bool:
    """Whether a match looks like a key and not a stand-in for one: letters and digits mixed, few
    repeats, and none of the words a stand-in uses. With no prefix that only one vendor uses, it
    must hold long runs of both, which a path, a class name or a variable's name does not."""
    body = value.split("-", 1)[-1] if value.startswith("sk-") else value
    varied = len(set(body)) >= 10 and sum(ch.isdigit() for ch in body) >= 2
    if not varied or not any(ch.isalpha() for ch in body) or _MADE_UP.search(value):
        return False
    parts = re.split(r"[^A-Za-z0-9]+", body)
    mixed = [p for p in parts if re.search(r"[A-Za-z]", p) and re.search(r"\d", p)]
    return prefixed or sum(map(len, mixed)) >= 16


def found(text: str) -> list[tuple[int, str]]:
    """Each secret in a text: its line and its kind, and never its value."""
    starts = [0, *(m.end() for m in re.finditer("\n", text))]
    out = []
    for kind, pattern in _KINDS:
        for m in pattern.finditer(text):
            if kind == "a private key":
                real = _KEY_BODY.match(text, m.end()) is not None
            else:
                named = _SET_TO.search(text[max(0, m.start() - 140) : m.start()])
                real = _real(m.group(), kind != "an sk- API key")
                real = real and not (named and _NO_SECRET.search(named.group(1)))
            if real:
                out.append((bisect_right(starts, m.start()), kind))
    for m in _KEY_ARG.finditer(text):
        value = m.group(2) or m.group(3)
        if m.group(1) and _NO_SECRET.search(m.group(1)):
            continue
        if _real(value, False) and not _UUID.fullmatch(value):
            out.append((bisect_right(starts, m.start()), "an API key"))
    return out


# The form of a name: words between spaces, `_`, `-`, `.`, `/` and a change from small to capital.
_APART = re.compile(r"[\s_\-./]+")
_CAPITAL = re.compile(r"(?<=[a-z])(?=[A-Z])")
_WORD = re.compile(r"[^\W\d_]{1,20}\d{0,3}|\d{1,4}")
MAX_NAME = 64
# A key made of letters alone has that form too. A long run of them is no name when capitals run
# into small letters more than once, as in `OAuthToken`; and these are keys whatever they hold.
_RUNS_ON = re.compile(r"[A-Z]{2,}[a-z]")
_LETTERS = re.compile(r"\b(?:[sr]k_test_|hf_|AKIA|ASIA)\w{12,}")
# In a path alone, `e2e` and `20260131` are words as well: without its place a flag is no use.
_IN_PATH = re.compile(r"[a-z0-9]{1,5}|\d{8}")


@lru_cache(maxsize=8192)
def shown(text: str, path: bool = False) -> str:
    """A name as it is printed: itself when it has the form of one, else HIDDEN."""
    text = " ".join(text.split())
    runs = [run for run in _APART.split(text) if run]
    for run in runs:
        words = [w for w in _CAPITAL.split(run) if w]
        named = all(map(_WORD.fullmatch, words)) or (path and _IN_PATH.fullmatch(run))
        if not named or (len(run) >= 20 and len(_RUNS_ON.findall(run)) > 1):
            return HIDDEN
    if not runs or len(text) > MAX_NAME or _LETTERS.search(text):
        return HIDDEN
    return HIDDEN if any(p.search(text) for _, p in _KINDS) else text


def place(rel: str) -> str:
    """A file's path as it is printed: each part of it as a name is, less the marks that a
    framework puts in one, as in `app/(chat)/[id]/route.ts`."""
    out = []
    for part in rel.split("/"):
        plain = re.sub(r"[()\[\]@+$~,]", " ", part)
        out.append(part if not plain.strip() or shown(plain, True) != HIDDEN else HIDDEN)
    return "/".join(out)
