"""What a key looks like, for the scan: which ones are flagged, and which text is never printed.

The two are not the same. A flag needs a key in agent code or a prompt, so a stand-in, an id or a
name of where a key is kept is none. What is printed is held to more: a text with anything in it
that could be a key is not shown at all, since a part of one is still a part of one.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from functools import lru_cache

HIDDEN = "[secret not shown]"
_KINDS = (
    ("a private key", re.compile(r"-----BEGIN (?:[A-Z]{1,20} ){0,3}PRIVATE KEY-----")),
    ("an sk- API key", re.compile(r"\bsk-[\w-]{20,}")),
    ("a Stripe live key", re.compile(r"\b[sr]k_live_\w{20,}")),
    ("a GitHub token", re.compile(r"\b(?:gh[oprsu]_\w{30,}|github_pat_\w{30,})")),
    ("a GitLab token", re.compile(r"\bglpat-[\w.-]{20,}")),
    ("a Slack token", re.compile(r"\b(?:xox[abeprs]|xapp)-[\w-]{12,}")),
    ("an AWS key", re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")),
    ("a Google API key", re.compile(r"\bAIza[\w-]{35}")),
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
_RUN = re.compile(r"[A-Za-z0-9]{20,}")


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


def found(text: str) -> list[tuple[int, str, str]]:
    """Each secret in a text: its line, its kind, and its value, which is only ever used to keep
    it off the screen."""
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
                out.append((bisect_right(starts, m.start()), kind, m.group()))
    for m in _KEY_ARG.finditer(text):
        value = m.group(2) or m.group(3)
        if m.group(1) and _NO_SECRET.search(m.group(1)):
            continue
        if _real(value, False) and not _UUID.fullmatch(value):
            out.append((bisect_right(starts, m.start()), "an API key", value))
    return out


def _random(run: str) -> bool:
    """Whether a run of letters and digits is mixed as a made key is: digits in three places or
    more, or a change between small, capital and digit about every other letter. A name made of
    words, `Gpt5MiniResearchAssistant`, has neither."""
    turns = len(re.findall(r"[a-z]+|[A-Z]+|\d+", run)) - 1
    digits = len(re.findall(r"\d+", run))
    return digits >= 3 or (digits > 0 and turns >= 0.45 * len(run))


@lru_cache(maxsize=8192)
def like_one(text: str) -> bool:
    """Whether a text holds anything like a key."""
    return any(p.search(text) for _, p in _KINDS) or any(map(_random, _RUN.findall(text)))


def shown(text: str) -> str:
    """A name safe to print: itself, or HIDDEN, whole, when anything in it is like a key."""
    return HIDDEN if like_one(text) else text
