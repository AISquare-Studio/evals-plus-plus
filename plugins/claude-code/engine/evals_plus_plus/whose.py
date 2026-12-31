"""Which agent a run ran, so that it counts for that one only.

A result file holds `agent_sha256`, a hash of the words of the agent's command: it changes with any
of them, and with nothing else in evals-plus-plus.json. A value that looks like a secret is left out
before the hash is made, since a hash of it would let anyone who has the file test a guess: the
value of a name that says so (`--api-key x`, `TOKEN=x`, a header or JSON that holds one), a sign-in
in a URL or in `-u name:password`, a key with a vendor's known beginning, and a long text that looks
random. When it is not clear where such a value ends, all that follows it is left out: two commands
may then read as one agent, and a secret never as a hash.
"""

from __future__ import annotations

import hashlib
import json
import re
import shlex

from evals_plus_plus.hide import looks_like_a_key, says_secret

KEY = "agent_sha256"

# In a sentence these say nothing: "Reply with the keys: name, id".
_WEAK = ("auth", "key", "keys", "pass", "pat", "pin", "sig")
# `--token-limit 200` is a number of tokens, not one.
_LIMIT = re.compile(r"budget|count|limit|max|min|num", re.I)
_COUNT = re.compile(r"\d+[km]?", re.I)

_OPTION = re.compile(r"--?([A-Za-z][\w.-]*)")
_SETS = re.compile(r"(?:--?)?([A-Za-z_][\w.-]*)[=:]\s*(?=\S)", re.S)
_NAMED = re.compile(
    r"(?<![\w.-])((?:(?:api|access|auth|private|secret)\s+)?[A-Za-z_][\w.-]*)([\"'\\]*)\s*([=:])\s*",
    re.I,
)
# A quote ends at the next one written as it was, so `\"` inside `"` does not end it.
_QUOTED = re.compile(r"(\\*)([\"'])(.*?)(?<!\\)\1\2", re.S)
_IN_A_LINE = re.compile(r"(?<![\w-])--?([A-Za-z][\w.-]*)\s+(?=\S)")
_BEARER = re.compile(r"\bbearer\s+(?=\S)", re.I)
_SCHEME = re.compile(r"(apikey|basic|bearer|digest|token)", re.I)
_RUN_ON = re.compile(r"[^\s\"']+")
_HOST = re.compile(r"://([^\s\"'/?#]*)")
_USER = re.compile(r"-[uU]|--(?:proxy-)?user")
_USER_IS = re.compile(r"(?:-[uU]|--(?:proxy-)?user=)(?=[^:]*:)")
_IDS = re.compile(r"\d+:\d+")
_PEM = re.compile(r"-----BEGIN ")
_BLOB = re.compile(r"[^\s\"'`,;(){}\[\]<>|\\]+")
# The word after `-c` or `-lc` is a line for a shell to read, and after `env -S` as good as one.
_LINE = re.compile(r"-[A-Za-z]*[cS]")


def _counts(name: str, value: str) -> bool:
    limit = _LIMIT.search(name) and "token" in name.lower()
    return bool(limit) and _COUNT.fullmatch(value.strip()) is not None


def _line_end(text: str, at: int) -> int:
    end = text.find("\n", at)
    return len(text) if end < 0 else end


def _spans(word: str) -> list[tuple[int, int]]:
    """Where in one word the values are that look like secrets."""
    sets = _SETS.match(word)
    if sets and says_secret(sets[1]) and not _counts(sets[1], word[sets.end() :]):
        return [(sets.end(), len(word))]
    user = _USER_IS.match(word)
    if user and not _IDS.fullmatch(word[user.end() :]):
        return [(user.end(), len(word))]
    found = []
    for m in _NAMED.finditer(word):
        name, quote, sep = m[1], m[2], m[3]
        weak = name.lower() in _WEAK and sep == ":" and not quote
        if m.end() == len(word) or weak or not says_secret(re.sub(r"\s+", "_", name)):
            continue
        quoted = _QUOTED.match(word, m.end())
        end = quoted.end() if quoted else _line_end(word, m.end())
        if not _counts(name, re.split(r"[\s,}]", word[m.end() : end], maxsplit=1)[0]):
            found.append((m.end(), end))
    for m in _IN_A_LINE.finditer(word):
        # A command inside a word, as in `ARGS=--api-key x` or `ssh host "agent --api-key x"`.
        if says_secret(m[1]) and not _counts(m[1], re.split(r"\s", word[m.end() :], maxsplit=1)[0]):
            found.append((m.end(), _line_end(word, m.end())))
    found += [(m.end(), _line_end(word, m.end())) for m in _BEARER.finditer(word)]
    for run in _RUN_ON.finditer(word):
        last = run.start() + run[0].rfind("@")
        for m in _HOST.finditer(word, run.start(), run.end()) if "@" in run[0] else ():
            if "@" in m[1]:
                found.append((m.start(1), m.start(1) + m[1].rindex("@")))
            elif ":" in m[1] and not m[1].rpartition(":")[2].isdigit() and m.end() < last:
                # A password with a slash in it: where it ends cannot be told.
                found.append((m.start(1), last))
                break
    found += [(m.start(), len(word)) for m in _PEM.finditer(word)]
    # What is left out by now is not looked at again, so a cut never depends on the value in it.
    for start, end in found:
        word = word[:start] + " " * (end - start) + word[end:]
    for m in _BLOB.finditer(word):
        blob = m[0]
        if looks_like_a_key(blob):
            names = [blob[: sep.end()] for sep in re.finditer(r"[=:]", blob)]
            name = next((n for n in reversed(names) if not looks_like_a_key(n)), "")
            found.append((m.start() + len(name), m.end()))
    return found


def _cut(word: str) -> str | list[str | None]:
    """A word, or, when it holds a value left out, its texts with None in place of each."""
    out: list[str | None] = []
    at = 0
    for start, end in sorted(_spans(word)):
        if end <= at:
            continue
        if start > at or not out:
            out.append(word[at:start])
        if out[-1] is not None:
            out.append(None)
        at = end
    if not out:
        return word
    return [*out, word[at:]] if at < len(word) else out


def _tokens(line: str) -> list[str] | None:
    """A shell line as its words, or None when its quotes do not close."""
    reader = shlex.shlex(line, posix=True, punctuation_chars=True)
    reader.whitespace_split, reader.commenters = True, ""
    try:
        return list(reader)
    except ValueError:
        return None


def _parts(words: list[str]) -> list:
    """Each word of a command, a string when nothing in it is left out, else a list with None in
    place of each value that is; a line for a shell is a list of such words."""
    out: list = []
    secret = user = False
    for n, word in enumerate(words):
        if secret and not word.startswith("--"):
            out.append([None])
            # `Authorization: Bearer x` as words of their own, or an option that takes no value
            # with another after it.
            user = _USER.fullmatch(word) is not None
            secret = _SCHEME.fullmatch(word) is not None or (
                word[:1] == "-" and says_secret(word[1:])
            )
            continue
        if user and ":" in word and not _IDS.fullmatch(word):
            out.append([None])
            user = False
            continue
        user = _USER.fullmatch(word) is not None
        option = _OPTION.fullmatch(word)
        name = option[1] if option else word[:-1] if re.fullmatch(r"[\w.-]+[:=]", word) else ""
        after = words[n + 1] if n + 1 < len(words) else ""
        secret = says_secret(name) and not _counts(name, after)
        if n and _LINE.fullmatch(words[n - 1]) and re.search(r"\s", word):
            tokens = _tokens(word)
            if tokens is None:
                # Where a value ends cannot be told, so the line is left out whole.
                out.append([None] if _spans(word) else word)
                continue
            read = _parts(tokens)
            out.append(word if all(isinstance(part, str) for part in read) else read)
            continue
        out.append(_cut(word))
    return out


def agent_id(command: list[str]) -> str:
    """What a result file names the agent by."""
    said = json.dumps(_parts(command), separators=(",", ":"))
    return hashlib.sha256(said.encode()).hexdigest()


def another(data: dict, agent: str) -> bool:
    """Whether a run's data names another agent. One from 0.3.0 names none, and still counts."""
    said = data.get(KEY)
    return said is not None and said != agent
