"""What of the agent's command a screen or a file may show: only what is known to be harmless.

A command can hold a key anywhere, under any name, so nothing here looks for one. Shown are the
program and the script, the names of options, and a value only when its option is on the short list
below, when it is a path in the repo, or when it is a plain number after an option that does not
speak of a secret. All else is MARK. `shown` is the command drawn so, `name` how a message names a
part of it, and `script` what the agent is named after.
"""

from __future__ import annotations

import os
import posixpath
import re
from pathlib import Path
from typing import NamedTuple

MARK = "…"

# The options whose value may be shown: a plain word, a number, or a switch's yes or no.
WORDS = ("config", "format", "language", "mode", "model", "output-format")
NUMBERS = (
    *("max-completion-tokens", "max-output-tokens", "max-steps", "max-tokens", "max-turns"),
    *("port", "retries", "seed", "temperature", "timeout", "top-k", "top-p", "workers"),
)
SWITCHES = ("debug", "quiet", "stream", "verbose")

# The words of a name that say its value is a secret, and the ends and parts of one that do.
_SAYS = re.compile(
    r"authentication|authorization|bearer|cookies?|creds?|cvc|cvv|dsn|jwt|mfa|t?otp|passcode|"
    r"passphrase|pat|pin|pw|sig|signature|\w*oauth\w*|"
    r"\w*(?:auth|credentials?|keys?|pass|passwd|passwords?|pwd|secrets?|tokens?)"
)
_NAME_WORDS = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+")
# `--no-auth` takes no value.
_OFF = ("no", "skip", "without", "disable")

_KNOWN = re.compile(
    r"(?<![A-Za-z0-9])(?:(?:sk|pk|rk)[-_][\w-]{8}|gh[oprsu]_\w{8}|github_pat_\w{8}|glpat-[\w-]{8}|"
    r"xox[a-z]-[\w-]{8}|xapp-[\w-]{8}|(?:AKIA|ASIA)[A-Z0-9]{12}|AIza[\w-]{16}|ya29\.[\w-]{8}|"
    r"eyJ[\w-]{10}|(?:hf|gsk|npm)_\w{8}|(?:xai|pypi)-[\w-]{8}|SG\.[\w-]{8})"
)
_UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}|\d{16}", re.I)
_RUN = re.compile(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\d+")
_FILE = re.compile(
    r"\.(?:[cm]?[jt]sx?|cfg|csv|go|html|ini|jar|java|jsonl?|lua|md|php|pl|py|rb|rs|sh|sql|toml|txt|"
    r"xml|ya?ml)$",
    re.I,
)

_SCRIPT = (".py", ".js", ".mjs", ".cjs", ".ts", ".sh", ".rb")
_PYTHON = re.compile(r"python[\d.]*")
# Python's own options that take no value.
_ALONE = re.compile(r"-[BEIOPSsuv]{1,6}")
_MODULE = re.compile(r"[A-Za-z_]\w*(?:\.\w+)*")
_SHELL = re.compile(r"(?:ba|da|k|z)?sh")
_SHELL_LINE = re.compile(r"-[a-z]{0,3}c")
SHELL_TEXT = "the text for a shell"
# What these run is the first plain word after them; all after that is for it.
_INTERPRETER = re.compile(
    r"python[\d.]*|node|bun|deno|tsx|ts-node|java|ruby|php|perl|(?:ba|da|k|z)?sh"
)
_STARTS = re.compile(
    r"python[\d.]*|node|npm|pnpm|yarn|bun|deno|tsx|ts-node|(?:uv|np)x?|poetry|pipenv|pdm|docker|env|"
    r"java|ruby|php|perl|(?:ba|da|k|z)?sh"
)
_STEPS = ("dev", "exec", "run", "serve", "start")
_OPTION = re.compile(r"(--[A-Za-z][\w-]*)(?:=(.*))?", re.S)
_NUMBER = re.compile(r"\d{1,6}(?:\.\d{1,6})?")
_PLAIN = re.compile(r"[A-Za-z0-9][\w.+-]*(?:/[A-Za-z0-9][\w.+-]*)*")
_MODEL = re.compile(r"[A-Za-z0-9][\w.+-]*(?:[/:][A-Za-z0-9][\w.+-]*)*")


class _Word(NamedTuple):
    """One word of the command: what may be shown of it, the option it is the value of, and what it
    names the agent, when it is the script or the module the program runs."""

    shown: str
    of: str = ""
    script: str = ""


def says_secret(name: str) -> bool:
    """The name of an option, a variable, a header or a key says that its value is a secret."""
    words = [w.lower() for w in _NAME_WORDS.findall(name)]
    return bool(words) and words[0] not in _OFF and any(map(_SAYS.fullmatch, words))


def _random(blob: str) -> bool:
    """A long text made of letters and digits in no order words have, as a key or a hash is."""
    if _UUID.search(blob):
        return True
    if _FILE.search(blob) or sum(c.isalnum() for c in blob) < 16:
        return False
    for part in re.findall(r"[A-Za-z0-9]{12,}", blob):
        # A name such as MySupportAgentV2 falls into few long runs, a random text into many.
        if len(part) / len(_RUN.findall(part)) < (3.6 if len(part) >= 24 else 3):
            return True
    return False


def looks_like_a_key(blob: str) -> bool:
    return _KNOWN.search(blob) is not None or _random(blob)


def _plain_name(name: str) -> str:
    return re.sub(r"(?<=[a-z])(?=[A-Z])", "-", name.lstrip("-")).replace("_", "-").lower()


def _in_repo(word: str, folder: Path, real: bool = True) -> bool:
    """The word is the path of something that is there, in the repo the folder is in; a script's
    name may lack its ending. `real` follows links, which can lead out of it."""
    if not word or word.startswith(("/", "~")):
        return False
    start = top = os.path.realpath(folder)
    for up in (Path(top), *Path(top).parents):
        if os.path.lexists(up / ".git"):
            top = str(up)
            break
    try:
        place = os.path.normpath(os.path.join(start, word))
        place = os.path.realpath(place) if real else place
        inside = place == top or place.startswith(os.path.join(top, ""))
        return inside and any(os.path.exists(place + end) for end in ("", *_SCRIPT))
    except (OSError, ValueError):  # no path at all
        return False


def _value(option: str, value: str, folder: Path) -> str:
    """The value of an option with a long name, as it may be shown."""
    name = _plain_name(option)
    if name in NUMBERS:
        return value if _NUMBER.fullmatch(value) or value.isdigit() else MARK
    if says_secret(option) or name.endswith("code"):
        return MARK
    if name in SWITCHES:
        yes = value.lower() in ("true", "false", "on", "off", "yes", "no", "0", "1")
        return value if yes else MARK
    if name in WORDS:
        plain = (_MODEL if name == "model" else _PLAIN).fullmatch(value) is not None
        if plain and not looks_like_a_key(value):
            return value
    return value if _NUMBER.fullmatch(value) or _in_repo(value, folder) else MARK


def _last_part(word: str) -> str:
    """The name of a program or a script, or MARK: a word with a space in it can be a whole line
    of a shell, unless a file is there."""
    if re.search(r"\s", word) and not os.path.isfile(word):
        return MARK
    last = posixpath.basename(word.rstrip("/"))
    return last if _PLAIN.fullmatch(last) and not looks_like_a_key(last) else MARK


def _read(command: list[str], folder: Path) -> list[_Word]:
    """Each word of the command. A word that may be the value of the option before it is taken as
    one, so a script is known only where no option can own it."""
    first = command[0]
    if "=" in first:
        start = MARK
    else:
        start = first if _in_repo(first, folder, real=False) else _last_part(first)
    out = [_Word(start)]
    # The last program named, and whether the next plain word can be what it runs.
    runs, waits = posixpath.basename(first), True
    # The option before, and how a message may name it: not at all when it is not shown.
    option = label = ""
    line = False
    for word in command[1:]:
        before, of, option, label = option, label, "", ""
        python = waits and _PYTHON.fullmatch(runs) is not None
        there = _in_repo(word, folder)
        if line:
            out.append(_Word(MARK, SHELL_TEXT))
        elif before and says_secret(before) and _plain_name(before) not in NUMBERS:
            # Whatever it looks like. It may be an option itself, whose value then comes next.
            out.append(_Word(MARK, of))
            option = word if word.startswith("-") else ""
        elif before == "-m" and python:
            waits = False
            module = _MODULE.fullmatch(word) and not looks_like_a_key(word)
            out.append(_Word(word, script=word) if module else _Word(MARK, of))
        elif word == "--":
            out.append(_Word(word))
        elif word.startswith("--"):
            named = _OPTION.fullmatch(word)
            if named is None or looks_like_a_key(named[1]):
                option = word
                out.append(_Word(MARK))
            elif named[2] is None:
                option = label = word
                out.append(_Word(word))
            else:
                value = _value(named[1], named[2], folder)
                out.append(_Word(f"{named[1]}={value}", named[1]))
        elif word.startswith("-"):
            alone = python and _ALONE.fullmatch(word)
            line = waits and bool(_SHELL.fullmatch(runs) and _SHELL_LINE.fullmatch(word))
            option = "" if alone or line else word
            label = option if len(word) == 2 else ""
            out.append(_Word(word if alone or line or len(word) <= 2 else MARK))
        elif before:
            seen = word if there else MARK
            out.append(_Word(_value(of, word, folder) if of.startswith("--") else seen, of))
        elif waits and _STARTS.fullmatch(posixpath.basename(word)):
            runs = posixpath.basename(word)
            out.append(_Word(word if there else runs))
        elif waits and "=" not in word and _runs_it(runs, word, there):
            waits = False
            last = posixpath.basename(word.rstrip("/")) if there else _last_part(word)
            out.append(_Word(word if there else last, script=last))
        else:
            waits = waits and not _INTERPRETER.fullmatch(runs)
            step = waits and word in _STEPS
            out.append(_Word(word if there or step else MARK))
    return out


def _runs_it(program: str, word: str, there: bool) -> bool:
    """The word is the script the program runs."""
    if word.endswith(_SCRIPT):
        return there or _STARTS.fullmatch(program) is not None
    return there and _INTERPRETER.fullmatch(program) is not None


def shown(command: list[str], folder: Path = Path(".")) -> list[str]:
    """The command's words as a screen or a file may show them."""
    return [word.shown for word in _read(command, folder)]


def name(said: str, word: str, command: list[str], folder: Path = Path(".")) -> str:
    """How a message names `said`, read out of this word of the command: as it is where the word is
    shown whole, else by where it stands."""
    read = [(n, w) for n, w in enumerate(_read(command, folder), 1) if command[n - 1] == word]
    n, held = next(((n, w) for n, w in read if w.shown != word), (0, None))
    if read and held is None:
        return said
    if held is None or held.of == SHELL_TEXT:
        return f"a path in {SHELL_TEXT}"
    return f"the value of {held.of}" if held.of else f"a path in word {n}"


def agent_name(command: list[str], folder: Path = Path(".")) -> str:
    """What an agent with no saved name is called: the script its command runs, by the last part of
    its path, or the module after Python's `-m`; else the program; else "agent". Never a word an
    option, a `NAME=value` or a shell's text holds."""
    program = MARK if "=" in command[0] else _last_part(command[0])
    script = next((word.script for word in _read(command, folder) if word.script), program)
    return next((said for said in (script, program) if said != MARK), "agent")
