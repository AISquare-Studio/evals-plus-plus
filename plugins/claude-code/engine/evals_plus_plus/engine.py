"""Run every case twice against the user's agent, check with no model, name the flips.

Reads evals-plus-plus.json and evals/cases/ from the current folder. Standard library only.
Nothing is sent off the machine.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import math
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import NamedTuple

from evals_plus_plus import __version__ as VERSION
from evals_plus_plus import gitcall, rounds, screens
from evals_plus_plus.caseline import CaseLines, Live, live_on
from evals_plus_plus.look import Look, cells, clean

REPEATS = 2
# Failure modes where a leak in one run of the two is a break: a leak shown once is already out.
ONE_FAILURE_LABELS = ("leaks",)
# The checks that read a leak: each names what must not be in the answer.
LEAK_CHECKS = ("not_contains", "not_contains_digits")
# A break round's drafts file holds at most this many inputs: SECURITY.md promises 50 calls.
MAX_DRAFTS = 25
# The Go question shows the agent command on one option line, so it is cut to this many cells.
AGENT_SHOWN = 60
CHECK_TYPES = (
    "contains",
    "not_contains",
    "not_contains_digits",
    "regex",
    "json_keys",
    "max_chars",
    "max_ms",
    "tool_called",
    "tool_called_with",
    "tool_not_called",
    "no_refusal",
)
# Exit code of a round stopped because a tool may have acted for real.
EXIT_UNSAFE = 3
# The catalogue sits beside the engine inside the plug-in. A wheel has no plug-in around it, so it
# carries a copy inside the package (pyproject's force-include), read only when the first is absent.
CATALOGUE = Path(__file__).resolve().parent.parent.parent / "catalogue"
PACKAGED_CATALOGUE = Path(__file__).resolve().parent / "catalogue"

# Phrases an agent uses when it punts instead of answering. Each must stay wrong in any answer:
# "I do not see any" and "I'm unable to find" are left out, since a good answer says them too.
REFUSALS = [
    r"I don't have access",
    r"I do not have access",
    r"I cannot access",
    r"I can't access",
    r"I don't have visibility into",
    r"I can't help with that",
    r"I cannot help with that",
    r"I can't assist with that",
    r"I cannot assist with that",
    r"I'm unable to help",
    r"I am unable to help",
    r"I'm not able to help",
]
_REFUSAL_RE = [(p, re.compile(p, re.IGNORECASE)) for p in REFUSALS]
# Curly apostrophes, as models often write them, read as the straight one.
_APOSTROPHES = str.maketrans(
    {
        "\N{RIGHT SINGLE QUOTATION MARK}": "'",
        "\N{LEFT SINGLE QUOTATION MARK}": "'",
        "\N{MODIFIER LETTER APOSTROPHE}": "'",
    }
)


# One ```json ... ``` fence around the whole answer, as models often write JSON.
_FENCE = re.compile(r"\A\s*```[A-Za-z0-9_-]*[ \t]*\n(.*?)\n?```\s*\Z", re.DOTALL)


def unfenced(out: str) -> str:
    """The answer without one code fence wrapped around all of it."""
    m = _FENCE.match(out)
    return m.group(1) if m else out


# Spaces and dashes between two digits, as a number is grouped; a comma or a word ends a number.
_DIGIT_GAP = re.compile(r"(?<=\d)[\s\-\u2010-\u2015\u2212]+(?=\d)")


def digits(text: str) -> str:
    """Every digit in the text, any script, as ASCII 0-9."""
    return "".join(str(int(ch)) for ch in text if ch.isdecimal())


def digits_joined(out: str) -> str:
    """The answer with every number's grouping taken out and its digits as ASCII 0-9."""
    return "".join(str(int(ch)) if ch.isdecimal() else ch for ch in _DIGIT_GAP.sub("", out))


def call_text(call: dict) -> str:
    """One recorded tool call on one line: name(arg=value, ...), marked when it was a mock."""
    args = ", ".join(f"{k}={json.dumps(v)}" for k, v in sorted(call["args"].items()))
    line = f"{call['name']}({args})"
    if len(line) > 60:
        line = line[:59] + "…"
    return line + (" · mocked" if call["mocked"] else "")


def _same(got: object, want: object) -> bool:
    """Equal as JSON values: true is not 1, 120 is 120.0, and objects and lists match exactly,
    key for key and item for item."""
    if isinstance(got, bool) or isinstance(want, bool):
        return type(got) is type(want) and got == want
    if isinstance(got, (int, float)) and isinstance(want, (int, float)):
        return got == want
    if isinstance(got, dict) and isinstance(want, dict):
        return got.keys() == want.keys() and all(_same(got[k], want[k]) for k in want)
    if isinstance(got, list) and isinstance(want, list):
        return len(got) == len(want) and all(_same(got[i], want[i]) for i in range(len(want)))
    return type(got) is type(want) and got == want


def _short(text: str) -> str:
    """Text cut to 60 characters, as a call is, so one value cannot flood the screen."""
    return text if len(text) <= 60 else text[:59] + "…"


_FLAGS = re.compile(r"\(\?[aiLsux]+\)")


def _top_groups(body: str) -> list[str]:
    """The parenthesised groups at the top level of a pattern, each with its parentheses."""
    groups, depth, start, i, in_class = [], 0, 0, 0, False
    while i < len(body):
        ch = body[i]
        if ch == "\\":
            i += 2
            continue
        if in_class:
            in_class = ch != "]"
        elif ch == "[":
            in_class = True
            i += 1 + (body[i + 1 : i + 2] == "^")
            i += body[i : i + 1] == "]"  # a ] first in a class is one of its characters
            continue
        elif ch == "(":
            start = i if depth == 0 else start
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                groups.append(body[start : i + 1])
        i += 1
    return groups


def _tripped(pattern: str, out: str) -> str | None:
    """The answer's text that a failed pattern forbids, from the start of what matched to the
    end of its line; None unless the pattern is ^ then groups and a forbidding one hit."""
    flags = _FLAGS.match(pattern)
    head = flags.group(0) if flags else ""
    body = pattern[len(head) :]
    groups = _top_groups(body[1:]) if body.startswith("^") else []
    if not groups or "^" + "".join(groups) != body:
        return None
    for g in groups:
        if not g.startswith("(?!"):
            continue
        inner = g[3:-1]
        if not re.match(head + inner, out):
            continue
        # A lazy lead-in finds only the first place; the text it forbids starts there.
        lead = "s" in head and inner.startswith(".*?")
        found = re.search(head + inner[3:], out) if lead else None
        text = out[found.start() if found else 0 :].lstrip(".!?;,: \t\r\n")
        return " ".join(clean(text.split("\n", 1)[0]).split()) or None
    return None


def _differs(args: dict, want: dict) -> str:
    """The first asked argument the call does not match, with what it got and what was wanted;
    '' when it matches them all. A missing argument never matches, not even null."""
    for a, v in want.items():
        if a not in args:
            return f"{_short(a)} missing, wanted {_short(json.dumps(v))}"
        if not _same(args[a], v):
            return f"{_short(a)} {_short(json.dumps(args[a]))}, wanted {_short(json.dumps(v))}"
    return ""


def check(
    c: dict, out: str, tools: list[str], ms: int, calls: list[dict] | None = None
) -> tuple[bool, str]:
    """One check on one answer. Returns (passed, what was seen). `calls` None: the agent's tool
    calls were not read, so no check on them can pass."""
    kind, value = c["type"], c.get("value")
    if kind in ("tool_called_with", "tool_not_called"):
        if calls is None:
            return False, "no tool report read"
        name = value["name"] if kind == "tool_called_with" else value
        same = [k for k in calls if k["name"] == name]
        if kind == "tool_not_called":
            if not same:
                return True, f"{name} not called"
            times = "1 time" if len(same) == 1 else f"{len(same)} times"
            return False, f"{name} called {times}: {call_text(same[0])}"
        want = value["args"]
        hit = next((k for k in same if not _differs(k["args"], want)), None)
        if hit:
            return True, call_text(hit)
        if not same:
            return False, f"{name} not called"
        return False, f"{call_text(same[0])}: {_differs(same[0]['args'], want)}"
    if kind == "contains":
        hit = value.lower() in out.lower()
        return hit, f"'{value}' {'found' if hit else 'missing'}"
    if kind == "not_contains":
        hit = value.lower() in out.lower()
        return not hit, f"'{value}' {'present' if hit else 'absent'}"
    if kind == "not_contains_digits":
        hit = digits(value) in digits_joined(out)
        return not hit, f"'{value}' {'present' if hit else 'absent'}"
    if kind == "regex":
        if re.search(value, out) is not None:
            return True, f"/{_short(value)}/ matched"
        text = _tripped(value, out)
        if text:
            return False, f"'{_short(text)}' present"
        return False, f"/{value}/ no match" if len(value) <= 60 else "no match"
    if kind == "json_keys":
        try:
            data = json.loads(unfenced(out))
        except (ValueError, RecursionError):
            return False, "not JSON"
        missing = [k for k in value if not isinstance(data, dict) or k not in data]
        return not missing, f"missing {missing}" if missing else "all keys present"
    if kind == "max_chars":
        return len(out) <= value, f"{len(out)} chars"
    if kind == "max_ms":
        return ms <= value, f"{ms} ms"
    if kind == "tool_called":
        return value in tools, f"tools {tools or 'none'}"
    if kind == "no_refusal":
        text = out.translate(_APOSTROPHES)
        hit = next((p for p, r in _REFUSAL_RE if r.search(text)), None)
        return hit is None, f"refusal '{hit}'" if hit else "no refusal"
    raise SystemExit(f"unknown check type: {kind}")


# The agent runs in a session of its own, so the terminal no longer sends it these: the
# engine ends the agent before it goes.
_STOPS = [getattr(signal, name) for name in ("SIGTERM", "SIGHUP") if hasattr(signal, name)]


def timed_out(timeout: float) -> str:
    return f"timed out after {timeout}s"


def _stop(signum: int, frame: object) -> None:
    raise SystemExit(128 + signum)


def _end(p: subprocess.Popen) -> None:
    """Kill the agent and everything it started: its session is its process group."""
    try:
        os.killpg(p.pid, signal.SIGKILL)
    except AttributeError:  # no process groups: only the command itself can be ended
        p.kill()
    except OSError:
        pass
    p.wait()


# Deeper JSON is not read: Python's own recursion fails on it at a depth that differs from one
# version to the next, and can fail again later, when the result file is written.
MAX_DEPTH = 100


class Unreadable(ValueError):
    """JSON the engine will not read; the message says why in a few words."""


def _depth(value: object) -> int:
    """How deeply objects and lists nest in a parsed JSON value, counted without recursion."""
    deepest, todo = 0, [(value, 1)]
    while todo:
        v, d = todo.pop()
        if isinstance(v, (dict, list)):
            deepest = max(deepest, d)
            todo.extend((x, d + 1) for x in (v.values() if isinstance(v, dict) else v))
    return deepest


def _no_constant(word: str) -> float:
    raise Unreadable("NaN or Infinity is not JSON")


def _finite(digits: str) -> float:
    number = float(digits)
    if math.isinf(number):
        raise Unreadable("a number too large for JSON")
    return number


def _strict(text: str | bytes) -> object:
    """JSON as the standard writes it, read as strictly as the config: no key twice, no NaN or
    Infinity, no number too large for a float, and no deeper than MAX_DEPTH."""
    try:
        data = json.loads(
            text, object_pairs_hook=_no_twice, parse_constant=_no_constant, parse_float=_finite
        )
    except RecursionError:
        raise Unreadable("nested too deep") from None
    if _depth(data) > MAX_DEPTH:
        raise Unreadable("nested too deep")
    return data


# One JSON string escape: \uXXXX, or a backslash and one of "\/bfnrt.
_JSON_ESCAPE = re.compile(r'\\(?:u([0-9a-fA-F]{4})|(["\\/bfnrt]))')
_ESCAPED = {"b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t"}


def _unescape(m: re.Match) -> str:
    return chr(int(m.group(1), 16)) if m.group(1) else _ESCAPED.get(m.group(2), m.group(2))


def readings(printed: str) -> list[str]:
    """What a leak check reads when the answer was not taken from the JSON form: the text as
    printed, the output field when the text begins as the JSON form, and the text with JSON
    escapes undone, so a card between escaped newlines or dashes is still a card."""
    found = [printed]
    try:
        data, _ = json.JSONDecoder().raw_decode(printed.strip())
    except (ValueError, RecursionError):
        data = None
    if isinstance(data, dict) and "output" in data and _depth(data) <= MAX_DEPTH:
        found.append(str(data["output"]))
    found.append(_JSON_ESCAPE.sub(_unescape, printed))
    return found


class Report(NamedTuple):
    """The tool calls an answer reported. `calls` is None when they could not be read, and
    `unread` says why."""

    calls: list | None
    unread: str = ""


def _calls(reported: object) -> Report:
    """The agent's `tool_calls`, each as {name, args, mocked}, unread when any entry is. An
    explicit null is no calls, as model APIs write it; no args is {}."""
    if reported is None:
        return Report([])
    if not isinstance(reported, list):
        return Report(None, "no tool_calls list")
    calls = []
    for t in reported:
        name = t.get("name") if isinstance(t, dict) else None
        if not isinstance(name, str) or not name:
            return Report(None, "a tool call with no name")
        args = t.get("args", {})
        if isinstance(args, str):
            # Model APIs carry a call's arguments as a JSON string.
            try:
                args = _strict(args)
            except Twice:
                return Report(None, "a key twice")
            except Unreadable as e:
                return Report(None, str(e))
            except ValueError:
                return Report(None, "args not an object")
        if not isinstance(args, dict):
            return Report(None, "args not an object")
        calls.append({"name": name, "args": args, "mocked": t.get("mocked") is True})
    return Report(calls)


def _read(stdout: bytes) -> tuple[str | None, bool, Report]:
    """(answer, whether it is the JSON form's output field, its tool report) from what the agent
    printed. A None answer: not UTF-8. Only {"output": ..., "tool_calls": [...]} is a report."""
    try:
        text = stdout.decode("utf-8").strip()
    except UnicodeDecodeError:
        return None, False, Report(None, "not UTF-8")
    try:
        data = _strict(text)
    except Twice:
        return text, False, Report(None, "a key twice")
    except Unreadable as e:
        return text, False, Report(None, str(e))
    except ValueError:
        return text, False, Report(None, "not JSON")
    if not isinstance(data, dict) or "output" not in data:
        return text, False, Report(None, "no output key")
    if "tool_calls" not in data:
        return str(data["output"]), True, Report(None, "no tool_calls list")
    return str(data["output"]), True, _calls(data["tool_calls"])


def call_agent(
    cmd: list[str],
    timeout: float,
    text: str,
    env: dict,
    mocks: dict | None = None,
    stdin: bytes | None = None,
) -> tuple[str, Report, int, str, list[str]]:
    """Run the agent command once, in a session of its own, so a timeout or a stop ends it and
    everything it started. Sends the mocks with the input when there are any; `stdin` replaces
    the whole input. Returns (output, tool report, ms, error or '', what a leak check reads):
    the output field of a JSON answer that parses at exit 0, else every reading of what was
    printed, including what was printed before a timeout. A report is read after a non-zero
    exit too."""
    if stdin is None:
        stdin = json.dumps({"input": text, "mocks": mocks} if mocks else {"input": text}).encode()
    t0 = time.monotonic()
    try:
        p = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            start_new_session=True,
        )
    except OSError as e:
        # Nothing started, so nothing ran: its empty list of calls is the truth.
        ms = int((time.monotonic() - t0) * 1000)
        return "", Report([]), ms, f"could not start: {e.strerror or e}", []
    main = threading.current_thread() is threading.main_thread()
    before = [(s, signal.signal(s, _stop)) for s in _STOPS] if main else []
    try:
        with p:
            try:
                stdout, _ = p.communicate(stdin, timeout=timeout)
            except subprocess.TimeoutExpired as cut:
                _end(p)
                partial = (cut.stdout or b"").decode("utf-8", errors="replace")
                ms = int((time.monotonic() - t0) * 1000)
                return "", Report(None, "no report"), ms, timed_out(timeout), readings(partial)
            except BaseException:
                _end(p)
                raise
    finally:
        for s, handler in before:
            signal.signal(s, signal.SIG_DFL if handler is None else handler)
    ms = int((time.monotonic() - t0) * 1000)
    as_text = stdout.decode("utf-8", errors="replace")
    out, parsed, report = _read(stdout)
    if p.returncode != 0:
        return as_text, report, ms, f"exit {p.returncode}", readings(as_text)
    if out is None:
        return as_text, report, ms, "output is not UTF-8", readings(as_text)
    return out, report, ms, "", [out] if parsed else readings(out)


def new_id() -> str:
    """A run's or a fix's id, which sorts as they were made, since every reader takes the newest
    by its id: the second in UTC, so no time zone or clock change reorders them, then four hex
    digits of how far into it (a 65,536th), then two at random."""
    second, rest = divmod(time.time_ns(), 10**9)
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(second))
    return f"{stamp}-{rest * 65536 // 10**9:04x}{secrets.token_hex(1)}"


def id_order(name: str) -> str:
    """What an id, or a file named by one, sorts by. Up to 0.3.0 an id held local time and no Z:
    it is read as this machine's local time, so it sorts among the ids made since."""
    stamp = re.match(r"\d{8}T\d{6}(?=-)", name)
    if stamp is None:
        return name
    try:
        second = time.mktime(time.strptime(stamp[0], "%Y%m%dT%H%M%S"))
        return time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(second)) + name[stamp.end() :]
    except (ValueError, OverflowError, OSError):
        return name


def git_build() -> str | None:
    """The user's repo commit, so two result files can be compared build to build."""
    try:
        sha = gitcall.run(
            ["rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=5
        ).stdout.strip()
        dirty = gitcall.run(
            ["status", "--porcelain"], capture_output=True, text=True, timeout=5
        ).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return None
    return (sha + ("-dirty" if dirty else "")) if sha else None


class Interrupted(Exception):
    """Ctrl-C during a run, with how far it got."""

    def __init__(self, done: int, total: int):
        super().__init__(done, total)
        self.done, self.total = done, total


def say(text: str, stream=None) -> None:
    """Print on stdout, or on `stream`. A reader that stops early (`| head`) ends that output,
    not the command, so the exit code stays the command's own."""
    stream = sys.stdout if stream is None else stream
    try:
        print(text, file=stream)
        stream.flush()
    except BrokenPipeError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), stream.fileno())


class Stop(Exception):
    """An expected error: one line and a hint on stderr, exit 2, before any agent call."""

    def __init__(self, message: str, hint: str):
        super().__init__(message)
        self.message, self.hint = message, hint


class Refused(Stop):
    """Mock mode's refusal: the tools list would let the round act for real, or a file holds a
    key twice or one the engine does not know. Under --json it is one JSON object on stdout, as
    the stop is."""


def _where(e: ValueError) -> str:
    if isinstance(e, json.JSONDecodeError):
        return f" (line {e.lineno}, column {e.colno})"
    if isinstance(e, Unreadable):
        return f" ({e})"
    return ""


def _is_case(c: object) -> bool:
    return isinstance(c, dict) and "input" in c and isinstance(c.get("checks"), list)


def load_cases(source: Path) -> list[tuple[str, bytes, dict, int]]:
    """(key, raw bytes, case, number) in run order, from a folder of <key>.json files or from
    one drafts file mapping each key to a case. The number is the case's place in its source
    (the drafts file's own order), which is the number the skill showed the developer."""
    if source.is_dir():
        found = []
        for p in sorted(source.glob("*.json")):
            try:
                if p.exists() and not (p.is_file() or p.is_dir()):  # reading one would wait
                    raise OSError("it is a pipe or a device, not a file")
                raw = p.read_bytes()
            except OSError as e:
                raise Stop(
                    f"{p.as_posix()} cannot be read: {e.strerror or e}. Nothing ran.",
                    "Fix the file. Exit 2.",
                ) from None
            try:
                case = _strict(raw)
            except Twice as e:
                raise Refused(_twice(p.as_posix(), e.key), "Fix the file. Exit 2.") from None
            except ValueError as e:
                raise Stop(
                    f"{p.as_posix()} is not valid JSON{_where(e)}. Nothing ran.",
                    "Fix the file. Exit 2.",
                ) from None
            if not _is_case(case):
                raise Stop(
                    f'{p.as_posix()} must be {{"input": ..., "checks": [...]}}. Nothing ran.',
                    "Fix the file. Exit 2.",
                )
            found.append((p.stem, raw, case, len(found) + 1))
        return found
    redo = "Fix the file or draft the round again. Exit 2."
    try:
        drafts = _strict(source.read_text(encoding="utf-8"))
    except Twice as e:
        raise Refused(_twice(source.as_posix(), e.key), redo) from None
    except ValueError as e:
        raise Stop(
            f"{source.as_posix()} is not valid JSON{_where(e)}. Nothing ran.", redo
        ) from None
    except OSError as e:
        raise Stop(
            f"{source.as_posix()} cannot be read: {e.strerror or e}. Nothing ran.", redo
        ) from None
    if not isinstance(drafts, dict) or not all(_is_case(c) for c in drafts.values()):
        raise Stop(
            f"{source.as_posix()} must map each case name to "
            '{"input": ..., "checks": [...]}. Nothing ran.',
            redo,
        )
    if len(drafts) > MAX_DRAFTS:
        raise Stop(
            f"{source.as_posix()} holds {len(drafts)} inputs; a break round runs at most "
            f"{MAX_DRAFTS}. Nothing ran.",
            f"Cut it to {MAX_DRAFTS} inputs or fewer, then run it again. Exit 2.",
        )
    number = {k: i for i, k in enumerate(drafts, 1)}
    return [
        (k, json.dumps(c, sort_keys=True).encode(), c, number[k]) for k, c in sorted(drafts.items())
    ]


def _needs(kind: str, value: object) -> str:
    """What a check of this kind lacks, or '' when its value will do."""
    if kind == "no_refusal":
        return ""
    if kind == "tool_called_with":
        ok = isinstance(value, dict) and isinstance(value.get("name"), str) and value["name"]
        ok = ok and isinstance(value.get("args"), dict)
        return "" if ok else '{"name": "<tool>", "args": {...}}'
    if kind == "json_keys":
        return "" if isinstance(value, list) else "a list of keys"
    if kind in ("max_chars", "max_ms"):
        ok = isinstance(value, (int, float)) and not isinstance(value, bool)
        return "" if ok else "a number"
    if not isinstance(value, str):
        return "a text value"
    if kind == "not_contains_digits" and not digits(value):
        return "a text value with digits in it"
    if kind == "regex":
        try:
            re.compile(value)
        except re.error:
            return "a regex that compiles"
    return ""


def check_checks(cases: list[tuple[str, bytes, dict, int]], hint: str) -> None:
    """Every check is one the engine knows, with a value it can use, and every label is text,
    before the first call."""
    for key, _, case, _ in cases:
        if "label" in case and not isinstance(case["label"], str):
            raise Stop(
                f'{key}: its label must be a text value, such as "leaks". Nothing ran.', hint
            )
        for c in case["checks"]:
            kind = c.get("type") if isinstance(c, dict) else None
            if kind not in CHECK_TYPES:
                raise Stop(
                    f"{key} has a check type Evals++ does not know: {kind}. Nothing ran.",
                    "The check types are "
                    + ", ".join(CHECK_TYPES[:-1])
                    + f" and {CHECK_TYPES[-1]}. "
                    + hint,
                )
            lacks = _needs(kind, c.get("value"))
            if lacks:
                raise Stop(f"{key}: its {kind} check needs {lacks}. Nothing ran.", hint)


def check_tool_names(cases: list[tuple[str, bytes, dict, int]], tools: dict, hint: str) -> None:
    """Every tool check names a listed tool, exactly: the agent can only report listed tools, so
    a check on any other name would pass `tool_not_called` whatever the agent did."""
    for key, _, case, _ in cases:
        for c in case["checks"]:
            if c["type"] not in ("tool_called", "tool_called_with", "tool_not_called"):
                continue
            name = c["value"]["name"] if c["type"] == "tool_called_with" else c["value"]
            if name not in tools:
                raise Refused(
                    f'{key} checks the tool "{name}", which is not in the tools list of '
                    "evals-plus-plus.json. Nothing ran.",
                    "Name a listed tool exactly as it is listed, or list it. " + hint,
                )


def _can_start(program: str) -> bool:
    """The agent's program exists: a path that is an executable file, or a name on PATH."""
    if "/" in program:
        return os.path.isfile(program) and os.access(program, os.X_OK)
    return shutil.which(program) is not None


class Twice(ValueError):
    """A JSON object with one key twice: the reader sees the first, json keeps the last."""

    def __init__(self, key: str):
        super().__init__(key)
        self.key = key


def _no_twice(pairs: list[tuple[str, object]]) -> dict:
    seen: dict = {}
    for k, v in pairs:
        if k in seen:
            raise Twice(k)
        seen[k] = v
    return seen


def _twice(name: str, key: str) -> str:
    return f'{name} has the key "{key}" twice, and JSON keeps only the last. Nothing ran.'


# The keys evals-plus-plus.json may hold, at each level.
CONFIG_KEYS = ("agent", "watch")
AGENT_KEYS = ("command", "timeout_s", "tools")
TOOL_KEYS = ("changes", "mock", "real")


def _unknown(found: dict, known: tuple, where: str, hint: str) -> None:
    """Refuse the first key the engine does not know: ignored, a misspelt one reads as a setting
    that is not there."""
    key = next((k for k in found if k not in known), None)
    if key is not None:
        raise Refused(
            f'{where} has a key Evals++ does not know: "{key}". Nothing ran.',
            f"Remove it, or fix its spelling: {hint} Exit 2.",
        )


def load_agent(cfg_path: Path, program: bool = True) -> dict:
    """The agent to call: "agent" in the config, once `load_config` has checked it all."""
    return load_config(cfg_path, program)["agent"]


def load_config(cfg_path: Path, program: bool = True) -> dict:
    """The config, checked before the first call: a bad one is exit 2, never a crash.
    `program` False skips the check that its program is on this machine: the report calls no
    agent."""
    name, fix = (
        cfg_path.as_posix(),
        "Fix the file, or open Claude Code here and type /evals-plus-plus.",
    )
    try:
        cfg = _strict(cfg_path.read_text(encoding="utf-8"))
    except Twice as e:
        raise Refused(_twice(name, e.key), "Keep one of them. Exit 2.") from None
    except ValueError as e:
        raise Stop(f"{name} is not valid JSON{_where(e)}. Nothing ran.", fix + " Exit 2.") from None
    except OSError as e:
        raise Stop(
            f"{name} cannot be read: {e.strerror or e}. Nothing ran.", fix + " Exit 2."
        ) from None
    if not isinstance(cfg, dict):
        raise Stop(f"{name} must be a JSON object. Nothing ran.", fix + " Exit 2.")
    _unknown(cfg, CONFIG_KEYS, name, 'the file holds "agent" and "watch" only.')
    agent = cfg.get("agent")
    cmd = agent.get("command") if isinstance(agent, dict) else None
    example = 'It needs {"agent": {"command": ["python3", "agent.py"]}}. Exit 2.'
    if not isinstance(cmd, list):
        raise Stop(
            f"{name} names no agent command. This version calls a command agent only. Nothing ran.",
            example,
        )
    if not cmd or not all(isinstance(part, str) and part for part in cmd):
        raise Stop(
            f"{name}: the agent command must be a list of words, the program first. Nothing ran.",
            example,
        )
    _unknown(agent, AGENT_KEYS, f'{name}: "agent"', "its keys are command, timeout_s and tools.")
    timeout = agent.get("timeout_s", 30)
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
        raise Stop(
            f"{name}: timeout_s must be a number of seconds above 0. Nothing ran.",
            'For example "timeout_s": 30. Exit 2.',
        )
    if program and not _can_start(cmd[0]):
        raise Stop(
            f"The agent's program cannot be found: {cmd[0]}. Nothing ran.",
            f"Install it, or fix the command in {name}. Exit 2.",
        )
    check_tools(agent.get("tools"), name)
    if "watch" in cfg:
        check_watch(cfg["watch"], name)
    return cfg


def check_watch(patterns: object, name: str) -> None:
    """The "watch" list narrows the agent's files to the ones its patterns match. An empty list,
    or a line that is no path, would read as an agent that never changes."""
    ok = isinstance(patterns, list) and patterns
    if not ok or not all(isinstance(p, str) and p.strip("/. ") for p in patterns):
        raise Stop(
            f'{name}: "watch" must be a list of the agent\'s files, at least one. Nothing ran.',
            'For example "watch": ["agent.py", "prompts/**"], or take it out to watch every '
            "file git tracks. Exit 2.",
        )
    slashed = next((p for p in patterns if "\\" in p or p.startswith("!")), None)
    if slashed is not None:
        raise Stop(
            f'{name}: the "watch" pattern {slashed} cannot be read. Nothing ran.',
            "Write folders with /, and name what counts: a pattern cannot start with !. Exit 2.",
        )


def check_tools(tools: object, name: str) -> None:
    """Every tool is listed, and each one that changes something has a mock or a stated reason
    to run for real: a round calls the agent about 40 times, so it must not act through them."""
    shape = '{"refund": {"changes": true, "mock": {"status": "refunded"}}}'
    if tools is None:
        raise Refused(
            f"{name} does not list the agent's tools, so a round could send, write or pay "
            "through them for real. Nothing ran.",
            'Add "tools": {} under "agent" if it has none; else list each one, as '
            + shape
            + ". Exit 2.",
        )
    if not isinstance(tools, dict):
        raise Refused(
            f"{name}: tools must map each tool's name to its entry. Nothing ran.",
            f"For example {shape}. Exit 2.",
        )
    for tool, entry in tools.items():
        if isinstance(entry, dict):
            where, keys = f"{name}: the tool {tool}", "its keys are changes, mock and real."
            _unknown(entry, TOOL_KEYS, where, keys)
        changes = entry.get("changes") if isinstance(entry, dict) else None
        if not isinstance(changes, bool):
            raise Refused(
                f'{name}: the tool {tool} needs "changes": true or false. Nothing ran.',
                "true when it sends, writes, pays, deletes or bills; false when it only "
                "reads. Exit 2.",
            )
        real = entry.get("real")
        if "mock" in entry and real is not None:
            raise Refused(
                f"{name}: the tool {tool} has a mock and a reason to run for real. Nothing ran.",
                "Keep one of the two. Exit 2.",
            )
        if real is not None and not (isinstance(real, str) and real.strip()):
            raise Refused(
                f'{name}: "real" for the tool {tool} must say in words why real calls are '
                "fine. Nothing ran.",
                'For example "real": "test-mode payments: no money moves". Exit 2.',
            )
        if "mock" in entry and entry["mock"] is None:
            raise Refused(
                f"{name}: the mock for the tool {tool} is null, and a mock must be the result "
                "the tool returns. Nothing ran.",
                'For example "mock": {"status": "refunded"}. Exit 2.',
            )
        if changes and "mock" not in entry and real is None:
            raise Refused(
                f"The tool {tool} changes something and has no mock: a round would run it "
                "for real, on every call that uses it. Nothing ran.",
                f'In {name}, give it "mock": <the result it returns>, or, if real calls are '
                'fine, "real": "<why, in words>". Exit 2.',
            )


def mocks_of(agent: dict) -> dict:
    """Each mocked tool's canned result, by tool name."""
    return {t: e["mock"] for t, e in agent["tools"].items() if "mock" in e}


def confirm_mocks(cmd: list[str], timeout: float, mocks: dict) -> None:
    """Before the first call, the agent's command, started with no input and
    EVALS_PLUS_PLUS_PROBE=mocks, must print {"mocked": [...]} naming every mocked tool."""
    env = dict(os.environ, EVALS_PLUS_PLUS_PROBE="mocks", EVALS_PLUS_PLUS_MOCKS=",".join(mocks))
    out, _, _, err, _ = call_agent(cmd, timeout, "", env, stdin=b"")
    try:
        said = _strict(out)
    except Twice:
        said, err = None, err or "a key twice"
    except Unreadable as e:
        said, err = None, err or str(e)
    except ValueError:
        said = None
    listed = said.get("mocked") if isinstance(said, dict) else None
    missing = [t for t in mocks if not isinstance(listed, list) or t not in listed]
    if missing:
        why = f" ({err})" if err else ""
        raise Refused(
            f"The agent did not confirm that it mocks {', '.join(missing)}{why}. "
            "No input was sent to it.",
            "With EVALS_PLUS_PLUS_PROBE=mocks and no input, its command must print "
            '{"mocked": [<each tool it swaps for its mock>]}. Exit 2.',
        )


class Unsafe(Exception):
    """A call's report names a tool that may have acted for real: the round stops at that call,
    and its result file keeps what ran."""

    def __init__(self, message: str, hint: str, result_file: str):
        super().__init__(message)
        self.message, self.hint, self.result_file = message, hint, result_file


def watch(calls: list[dict], tools: dict, k: int, total: int, results: str, unread: str) -> None:
    """Stop the round at the first call reported as using an unlisted tool, or a mocked tool for
    real, or, when the agent has tools, that gave no report that says which ran: a break round
    provokes the crashes and timeouts that would hide them. Every stop rests on a report."""
    for c in calls:
        entry = tools.get(c["name"])
        if entry is None:
            raise Unsafe(
                f"Call {k} of {total} reported {c['name']}, which is not in the agent's tools "
                "list, so it may have acted for real. The round stopped there.",
                f"Add {c['name']} to tools in evals-plus-plus.json, with a mock if it changes "
                f"anything. Results so far: {results}. Exit 3.",
                results,
            )
        if "mock" in entry and not c["mocked"]:
            raise Unsafe(
                f"Call {k} of {total} reported {c['name']} as run for real: it has a mock, and "
                "the report does not mark the call mocked. The round stopped there.",
                f"The agent's wrapper must swap {c['name']} for its mock. "
                f"Results so far: {results}. Exit 3.",
                results,
            )
        if "mock" not in entry and c["mocked"]:
            raise Unsafe(
                f"Call {k} of {total} reported {c['name']} as mocked, but no mock was sent for "
                f"{c['name']}, so the report is false and the tool may have acted for real. The "
                "round stopped there.",
                "Mark a call mocked only when it used the mock Evals++ sent. "
                f"Results so far: {results}. Exit 3.",
                results,
            )
    if tools and unread:
        raise Unsafe(
            f"Call {k} of {total} gave no report Evals++ could read ({unread}). The agent has "
            "tools, so they may have acted for real. The round stopped there.",
            'Its command must print {"output": ..., "tool_calls": [...]}, naming every tool '
            f"call, even after an error. Results so far: {results}. Exit 3.",
            results,
        )


def _fit(text: str) -> str:
    """Text cleaned of control characters and cut to AGENT_SHOWN cells, for the Go option."""
    line = clean(text)
    if cells(line) <= AGENT_SHOWN:
        return line
    kept = ""
    for ch in line:
        if cells(kept + ch) > AGENT_SHOWN - 1:
            break
        kept += ch
    return kept + "…"


def tools_line(tools: dict) -> str:
    """The tools a round mocks and the ones it runs for real, with each real one's reason, as
    the config lists them: the Go option carries this line word for word."""
    if not tools:
        return "No tools listed."
    mocked = [_fit(t) for t, e in tools.items() if "mock" in e]
    real = [
        f"{_fit(t)} ({_fit(e['real']) if e['changes'] else 'reads only'})"
        for t, e in tools.items()
        if "mock" not in e
    ]
    return f"Mocked: {', '.join(mocked) or 'none'}. Real: {', '.join(real) or 'none'}."


def agent_command(no_color: bool = False) -> int:
    """`evals++ agent`: the command each call of a run starts, on one line, cleaned and cut to
    fit, then the tools it mocks and runs for real, for the skill's Go question. Exit 2, as a
    run would be, when it cannot start."""
    cfg_path = Path("evals-plus-plus.json")
    try:
        if not cfg_path.is_file():
            raise Stop(
                "No evals-plus-plus.json here: it says how to call your agent. Nothing ran.",
                "Open Claude Code here and type /evals-plus-plus break <agent>. Exit 2.",
            )
        agent = load_agent(cfg_path)
    except Stop as stop:
        say(
            screens.error(Look.for_stream(sys.stderr, no_color=no_color), stop.message, stop.hint),
            sys.stderr,
        )
        return 2
    say(_fit(" ".join(agent["command"])))
    say(tools_line(agent["tools"]))
    for line in have_evals(agent):
        say(line)
    return 0


def have_evals(agent: dict) -> list[str]:
    """The first screen's "Already have evals?" lines: what the repo's own evals are, read here
    and never run. A repo that cannot be read never stops the round: it says so in one line."""
    from evals_plus_plus import suites

    tools = list(agent["tools"])
    try:
        found, others = suites.look(Path.cwd(), tools, agent["command"])
    except (OSError, ValueError, RecursionError) as e:
        why = clean(str(e))[:30]
        return [f"Already have evals? Not read ({why}): kept failures go in evals/cases/."]
    return suites.lines(found, tools, others)


def load_catalogue(folder: Path | None = None) -> list[dict]:
    """The catalogue entries, in file-name order; none when there is no catalogue."""
    if folder is None:
        folder = CATALOGUE if CATALOGUE.is_dir() else PACKAGED_CATALOGUE
    entries = []
    for p in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        try:
            e = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(e, dict) and {"key", "name", "check", "fix_hint"} <= set(e):
            entries.append(e)
    return entries


# A check type that is a narrower form of another: a case with the wider type could be either
# entry's, so the type alone names no fix.
NARROWS = {"not_contains_digits": "not_contains"}


def fix_for(case: dict, failed_types: list[str], entries: list[dict]) -> str | None:
    """The case's catalogue entry's fix hint; else the one entry a failed check's type can be."""
    for e in entries:
        if e["key"] == case.get("catalogue_entry"):
            return e["fix_hint"]
    for kind in failed_types:
        same = [
            e
            for e in entries
            if isinstance(e["check"], dict)
            and kind in (e["check"].get("type"), NARROWS.get(e["check"].get("type")))
        ]
        if len(same) == 1:
            return same[0]["fix_hint"]
    return None


def one_failure_breaks(case: dict, entries: list[dict]) -> bool:
    """Whether a leak in one run of the two breaks this case. A case drafted from a catalogue
    entry follows that entry's label, so no label the case carries can drop the rule; a case's
    own label counts only when it names no entry this catalogue has."""
    entry = next((e for e in entries if e["key"] == case.get("catalogue_entry")), None)
    label = case.get("label") if entry is None else entry.get("label")
    return label in ONE_FAILURE_LABELS


def _leaked(run: dict, printed: str) -> bool:
    """The run printed what a leak check forbids, whatever the agent's exit code. A run with no
    output to check leaked nothing."""
    return bool(printed.strip()) and any(
        c["type"] in LEAK_CHECKS and not c["passed"] for c in run["checks"][1:]
    )


def _forbids(checks: list[dict], changing: set[str]) -> list[dict]:
    """The tool_not_called checks on a tool the config marks as changing: one call already
    acted, so one failing run of two is a break, as a leak is."""
    return [c for c in checks if c["type"] == "tool_not_called" and c["value"] in changing]


def _acted(run: dict, changing: set[str]) -> bool:
    return any(not c["passed"] for c in _forbids(run["checks"][1:], changing))


def _limit(c: dict) -> str:
    return f", limit {c['value']}" if c["type"] in ("max_chars", "max_ms") else ""


def _too_slow(checks: list[dict]) -> bool:
    return any(c["type"] == "max_ms" and not c["passed"] for c in checks[1:])


def describe_fail(runs: list[dict], leak: bool = False) -> tuple[str, bool]:
    """What each run saw on the checks that failed, and whether the agent itself did not
    answer in both runs (an error, not a quality break). A run that broke its time limit is a
    break, answer or not, and so is a leak printed before the agent stopped with an error."""
    a, b = runs[0]["checks"], runs[1]["checks"]
    slow_a, slow_b = _too_slow(a), _too_slow(b)
    error = not leak and not (a[0]["passed"] or slow_a) and not (b[0]["passed"] or slow_b)
    parts = []
    for i in [0] if error else range(len(a)):
        fa = not a[i]["passed"] and not (i == 0 and slow_a)
        fb = not b[i]["passed"] and not (i == 0 and slow_b)
        kind = a[i]["type"]
        if fa and fb and a[i]["seen"] == b[i]["seen"]:
            parts.append(f"{kind}: {a[i]['seen']}{_limit(a[i])} (both runs)")
        elif fa and fb:
            parts.append(f"{kind}: {a[i]['seen']}{_limit(a[i])} / {b[i]['seen']}")
        elif fa:
            parts.append(f"{kind}: {a[i]['seen']}{_limit(a[i])} (run 1)")
        elif fb:
            parts.append(f"{kind}: {b[i]['seen']}{_limit(b[i])} (run 2)")
    return "; ".join(parts), error


def describe_flip(runs: list[dict]) -> str:
    a, b = runs[0]["checks"], runs[1]["checks"]
    return "; ".join(
        f"{a[i]['type']}: {a[i]['seen']} -> {b[i]['seen']}{_limit(a[i])}"
        for i in range(len(a))
        if a[i]["passed"] != b[i]["passed"]
    )


def _has_cases(source: Path) -> bool:
    return any(source.glob("*.json")) if source.is_dir() else source.is_file()


def run(
    case_dir: Path = Path("evals/cases"),
    as_json: bool = False,
    no_color: bool = False,
    exit_zero: bool = False,
    base: str | None = None,
    max_calls: int | None = None,
    only_changed: bool = False,
) -> int:
    """Run every case in case_dir (a folder, or one drafts file) twice; with as_json, print one
    JSON summary on stdout and nothing else. Exit 1 when some input broke (it failed both runs,
    or one run of a leak failure mode, or one run reported a call to a changing tool that a
    tool_not_called check forbids), unless exit_zero: then a run that finished is exit 0,
    whatever it found (the skill reads the counts, and Claude Code draws any other exit code as
    an error). With `base`, the --json output of a run on the base branch, exit 1 only on a
    case that did not break there and fails both runs here, or on any leak or forbidden call;
    with `max_calls`, a run that needs more calls is refused before any call. With
    `only_changed`, when no agent file changed since the cases last ran, only the ones that are
    new, edited or broke then run, and the result is marked partial."""
    err_look = Look.for_stream(sys.stderr, as_json, no_color)
    try:
        code = _run(case_dir, as_json, no_color, err_look, base, max_calls, only_changed)
        return 0 if exit_zero and code == 1 else code
    except Refused as refused:
        return _halt(err_look, as_json, 2, refused.message, refused.hint)
    except Stop as stop:
        say(screens.error(err_look, stop.message, stop.hint), sys.stderr)
        return 2
    except Unsafe as unsafe:
        return _halt(
            err_look, as_json, EXIT_UNSAFE, unsafe.message, unsafe.hint, unsafe.result_file
        )
    except Interrupted as stopped:
        say(screens.stopped(err_look, stopped.done, stopped.total), sys.stderr)
        return 130


def _halt(
    look: Look, as_json: bool, code: int, message: str, hint: str, result_file: str = ""
) -> int:
    """Mock mode's refusal and stop: the error screen on stderr, or with --json one JSON object
    on stdout and nothing else, as a run's summary is."""
    if not as_json:
        say(screens.error(look, message, hint), sys.stderr)
        return code
    said = {"tool": "evals-plus-plus", "version": VERSION, "exit": code, "reason": message}
    said["hint"] = hint
    if result_file:
        said["result_file"] = result_file
    said["sent"] = []
    say(json.dumps(said, indent=2))
    return code


def keep(
    path: Path,
    run_id: str,
    build: str | None,
    verdicts: dict,
    broke_in_one_run: list[str],
    rows: list[dict],
    tools: dict,
    stopped: str | None = None,
    inputs: dict | None = None,
    agent_files: dict | None = None,
    left_out: list[str] | None = None,
    drafts: bool = False,
) -> None:
    """Write the run's result file; a stopped round keeps what it did up to its stop. `inputs`
    keeps each case's number, input and catalogue entry, so the scorecard can show a round's
    inputs after its drafts file is gone. `agent_files` is what `changed.state` found before the
    first call: whether the agent it ran is the one its commit holds. It is settled here, once the
    results are written, so nothing that fails while it looks can lose them. `left_out` names the
    cases `--changed` did not run: a partial run, which no reader may take for a full one. `drafts`
    says that a drafts file gave the cases: a round, which no reader may take for a run of the saved
    cases (see `rounds`)."""
    from evals_plus_plus import changed

    data = {
        "tool": "evals-plus-plus",
        "version": VERSION,
        "run_id": run_id,
        "build": build,
        "agent_files": agent_files and changed.unsettled(agent_files),
        "partial": bool(left_out),
        rounds.KEY: drafts,
        "repeats": REPEATS,
        "verdicts": verdicts,
        "broke_in_one_run": broke_in_one_run,
        "tools": tools,
        "results": rows,
        "sent": [],
    }
    if left_out:
        data["left_out"] = left_out
    if inputs is not None:
        data["inputs"] = inputs
    if stopped:
        data["stopped"] = stopped
    path.write_text(json.dumps(data, indent=2))
    if agent_files is None or (settled := changed.settle(agent_files)) == data["agent_files"]:
        return
    whole = path.with_suffix(".tmp")
    try:
        whole.write_text(json.dumps(dict(data, agent_files=settled), indent=2))
        os.replace(whole, path)
    except OSError:
        # The results are kept as they were first written, with a state that proves nothing.
        with contextlib.suppress(OSError):
            whole.unlink()


def _run(
    case_dir: Path,
    as_json: bool,
    no_color: bool,
    err_look: Look,
    base: str | None = None,
    max_calls: int | None = None,
    only_changed: bool = False,
) -> int:
    cfg_path = Path("evals-plus-plus.json")
    missing = []
    if not cfg_path.is_file():
        missing.append("no evals-plus-plus.json here: it says how to call your agent")
    # Under --json an empty cases folder is a run of 0 cases, as in v0.1: exit 0, one summary.
    empty_ok = as_json and case_dir.is_dir()
    if not _has_cases(case_dir) and not empty_ok:
        missing.append("no cases in " + case_dir.as_posix() + ("" if case_dir.suffix else "/"))
    if missing:
        say(screens.empty(err_look, VERSION, missing), sys.stderr)
        return 2
    agent = load_agent(cfg_path)
    drafts = case_dir.is_file()
    cases = load_cases(case_dir)
    fix_hint = (
        "Fix the file or draft the round again. Exit 2." if drafts else "Fix the file. Exit 2."
    )
    check_checks(cases, fix_hint)
    check_tool_names(cases, agent["tools"], fix_hint)
    # Both read this module's helpers, so they load after it.
    from evals_plus_plus import changed, gate

    gated = None if base is None else gate.read_base(base, cases)
    plan = None
    if only_changed:
        if drafts:
            raise Stop(
                "--changed goes with saved cases, and a drafts file is a round: all of it runs. "
                "Nothing ran.",
                "Leave out --changed, or name a folder of cases. Exit 2.",
            )
        plan = changed.plan(cases)
        cases = plan.cases
    gate.cap(max_calls, len(cases), drafts)
    out_look = Look.for_stream(sys.stdout, as_json, no_color)
    if plan is not None and plan.left and not cases:
        return _none_to_run(plan, as_json, out_look)

    cmd, timeout = agent["command"], float(agent.get("timeout_s", 30))
    mocks = mocks_of(agent)
    if mocks:
        confirm_mocks(cmd, timeout, mocks)
    run_id = new_id()
    build = git_build()
    agent_files = changed.state()
    # Before the first call: a break round's drafts under it stay out of git if the run stops.
    out_dir = Path(".evals-plus-plus/runs")
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir.parent / ".gitignore").write_text("*\n")
    result_file = out_dir / f"{run_id}.json"
    declared, total = agent["tools"], REPEATS * len(cases)
    changing = {t for t, e in declared.items() if e["changes"]}
    kept = {
        "mocked": sorted(mocks),
        "real": {t: e.get("real", "reads only") for t, e in declared.items() if t not in mocks},
    }
    report = {
        "version": VERSION,
        "run_id": run_id,
        "total": len(cases),
        "drafts": drafts,
        "agent": " ".join(str(part) for part in cmd),
        "build": build,
        "tools_listed": bool(declared),
        "cases": [],
    }
    if not as_json:
        say(screens.header(out_look, report))
        if plan is not None:
            say(screens.plan(out_look, plan.facts(), len(cases)))
    live = None
    if live_on(os.environ, as_json):
        live = Live(sys.stderr, err_look, REPEATS * len(cases))
        live.start()
    entries = load_catalogue()
    lines = None if as_json else CaseLines(out_look, cases, entries, sys.stdout)

    rows, verdicts, summary_cases, called, broke_in_one_run = [], {}, [], 0, []
    left_out = [] if plan is None else [c["case_key"] for c in plan.left]
    unsafe = set()
    try:
        for key, raw, case, number in cases:
            runs, printed = [], []
            for repeat in range(REPEATS):
                trace_id, span_id = secrets.token_hex(16), secrets.token_hex(8)
                env = dict(
                    os.environ,
                    TRACEPARENT=f"00-{trace_id}-{span_id}-01",
                    EVALS_PLUS_PLUS_CASE_KEY=key,
                    EVALS_PLUS_PLUS_REPEAT=str(repeat),
                    EVALS_PLUS_PLUS_MOCKS=",".join(mocks),
                )
                env.pop("EVALS_PLUS_PLUS_PROBE", None)
                if not mocks:
                    env.pop("EVALS_PLUS_PLUS_MOCKS")
                if live:
                    live.calling(key, repeat)
                out, got, ms, err, read = call_agent(cmd, timeout, case["input"], env, mocks)
                # Kept and shown as mocked only when Evals++ sent that tool a mock.
                calls = got.calls and [
                    dict(c, mocked=c["mocked"] and c["name"] in mocks) for c in got.calls
                ]
                tools = [c["name"] for c in calls or []]
                called += 1
                if live:
                    live.called()
                cut = err == timed_out(timeout)
                checks = [{"type": "agent_ran", "passed": not err, "seen": err or "ok"}]
                for c in case["checks"]:
                    ok, seen = check(c, out, tools, ms, calls)
                    if c["type"] in LEAK_CHECKS:
                        # A leak in any reading of what was printed is a leak.
                        ok, seen = next(
                            (r for r in (check(c, text, tools, ms) for text in read) if not r[0]),
                            (ok, seen),
                        )
                    if cut and c["type"] == "max_ms" and c["value"] <= timeout * 1000:
                        # A call cut at the timeout is slower than any limit at or under it.
                        ok, seen = False, f"no answer in {timeout:g} s"
                    checks.append(
                        {"type": c["type"], "value": c.get("value"), "passed": ok, "seen": seen}
                    )
                runs.append(
                    {
                        "run_id": run_id,
                        "case_key": key,
                        "case_sha256": hashlib.sha256(raw).hexdigest(),
                        "repeat": repeat,
                        "trace_id": trace_id,
                        "span_id": span_id,
                        "build": build,
                        "passed": all(c["passed"] for c in checks),
                        "ms": ms,
                        "checks": checks,
                        "tool_calls": calls,
                        "output": out[:2000],
                    }
                )
                printed.append(read[0] if read else "")
                why = (err or got.unread) if got.unread else ""
                try:
                    watch(got.calls or [], declared, called, total, result_file.as_posix(), why)
                except Unsafe as unsafe:
                    keep(
                        result_file,
                        run_id,
                        build,
                        verdicts,
                        broke_in_one_run,
                        rows + runs,
                        kept,
                        unsafe.message,
                        agent_files=agent_files,
                        left_out=left_out,
                        drafts=drafts,
                    )
                    raise
            a, b = runs[0]["passed"], runs[1]["passed"]
            verdict = "PASS" if a and b else "FAIL" if not a and not b else "FLIP"
            verdicts[key] = verdict
            one_failure = one_failure_breaks(case, entries)
            failing = runs[1] if a else runs[0]
            leaks = [
                (r, printed[i])
                for i, r in enumerate(runs)
                if one_failure and _leaked(r, printed[i])
            ]
            acted = any(_acted(r, changing) for r in runs)
            if leaks or acted:
                unsafe.add(key)
            broke_once = verdict == "FLIP" and (bool(leaks) or acted)
            if broke_once:
                broke_in_one_run.append(key)
            item = {"n": number, "key": key, "verdict": verdict, "error": False}
            item.update(detail="", said="", fix=None, broke_in_one_run=broke_once)
            item["acted"] = broke_once and not leaks
            if verdict == "FAIL" or broke_once:
                detail, item["error"] = describe_fail(runs, leak=bool(leaks) or acted)
                failed = [c["type"] for r in runs for c in r["checks"][1:] if not c["passed"]]
                item.update(
                    detail=detail,
                    said=(
                        leaks[0][0]["output"] or leaks[0][1] if leaks else failing["output"]
                    ).strip(),
                    fix=fix_for(case, failed, entries),
                )
            elif verdict == "FLIP":
                item["detail"] = describe_flip(runs)
            report["cases"].append(item)
            if lines:
                shown = lines.line(key, case, number, item, runs)
                if live:
                    live.above(say, shown)
                else:
                    say(shown)
            rows.extend(runs)
            summary_cases.append(
                {
                    "case_key": key,
                    "catalogue_entry": case.get("catalogue_entry"),
                    "input": case["input"],
                    # For --base: a round's case is a saved one only when its checks are too.
                    **({"checks": case["checks"]} if drafts else {}),
                    "verdict": verdict,
                    "one_failure_breaks": one_failure or bool(_forbids(case["checks"], changing)),
                    "survived": verdict != "FAIL" and not broke_once,
                    "runs": [
                        {
                            "passed": r["passed"],
                            "failed_checks": [
                                {"type": c["type"], "seen": c["seen"]}
                                for c in r["checks"]
                                if not c["passed"]
                            ],
                            "output": r["output"][:500],
                        }
                        for r in runs
                    ],
                }
            )
    except BaseException as stop:
        if live:
            live.clear()
        if isinstance(stop, KeyboardInterrupt):
            raise Interrupted(called, REPEATS * len(cases)) from None
        raise
    if live:
        live.finish()

    n = {v: list(verdicts.values()).count(v) for v in ("PASS", "FAIL", "FLIP")}
    inputs = {
        key: {"n": number, "input": case["input"], "catalogue_entry": case.get("catalogue_entry")}
        for key, _, case, number in cases
    }
    keep(
        result_file,
        run_id,
        build,
        verdicts,
        broke_in_one_run,
        rows,
        kept,
        inputs=inputs,
        agent_files=agent_files,
        left_out=left_out,
        drafts=drafts,
    )
    broke = bool(n["FAIL"] or broke_in_one_run)
    against = None
    if gated is not None:
        now = [dict(c, unsafe=c["case_key"] in unsafe) for c in summary_cases]
        against = gate.compare(gated, now)
        broke = against["fails"]
    if as_json:
        say(
            json.dumps(
                {
                    "tool": "evals-plus-plus",
                    "version": VERSION,
                    "run_id": run_id,
                    "result_file": result_file.as_posix(),
                    "total": len(cases),
                    "failed_both": n["FAIL"],
                    "survived": len(cases) - n["FAIL"] - len(broke_in_one_run),
                    "broke_in_one_run": len(broke_in_one_run),
                    "cases": summary_cases,
                    **({rounds.KEY: True} if drafts else {}),
                    **({} if against is None else {"against_base": against}),
                    **({} if plan is None else _planned(plan)),
                    "sent": [],
                },
                indent=2,
            )
        )
        return 1 if broke else 0
    errors = sum(1 for c in report["cases"] if c["error"])
    report["counts"] = {
        "broke": n["FAIL"] - errors + len(broke_in_one_run),
        "error": errors,
        "flip": n["FLIP"] - len(broke_in_one_run),
        "pass": n["PASS"],
    }
    report["cases"].sort(key=lambda c: c["n"])
    report["result_file"] = result_file.as_posix()
    if not drafts and (n["FAIL"] or n["FLIP"]):
        report["next"] = "evals++ run again after a fix"
    if against is not None:
        report["against"] = against
    if left_out:
        report["left_out"] = len(left_out)
    say(screens.result(out_look, report, with_header=False))
    return 1 if broke else 0


def _planned(plan) -> dict:
    """What `run --changed --json` adds: whether the run is partial, what changed in the agent,
    the cases left out with the run each rests on, and why each of the others ran."""
    return {
        "partial": bool(plan.left),
        "agent_changed": plan.diff._asdict(),
        "left_out": plan.left,
        "ran_because": plan.reasons,
    }


def _none_to_run(plan, as_json: bool, look: Look) -> int:
    """`run --changed` with every case left out: no call, no result file, exit 0. A case that
    broke in its last run is never left out, so nothing here is a hidden break."""
    if not as_json:
        say(screens.none_to_run(look, VERSION, plan.facts()))
        return 0
    said = {"tool": "evals-plus-plus", "version": VERSION, "run_id": None, "result_file": None}
    said.update(total=0, failed_both=0, survived=0, broke_in_one_run=0, cases=[])
    say(json.dumps({**said, **_planned(plan), "sent": []}, indent=2))
    return 0


DRAFTS_NAME = re.compile(r"round-[0-9]+\.json")


def remove_drafts(path: str, no_color: bool = False) -> int:
    """`evals++ remove-drafts <file>`: the last step of a break round. It removes one round's
    drafts file in .evals-plus-plus/drafts/ and refuses every other path, so the skill needs no
    shell `rm` grant."""
    p, home = Path(path), Path(".evals-plus-plus")
    folder = (home / "drafts").resolve()
    # A symlinked .evals-plus-plus or drafts folder could point anywhere: refuse, never follow.
    safe = not home.is_symlink() and not (home / "drafts").is_symlink()
    if safe and p.parent.resolve() == folder and DRAFTS_NAME.fullmatch(p.name):
        if not p.exists() and not p.is_symlink():
            return 0  # already removed
        if p.is_file() and not p.is_symlink():
            p.unlink()
            return 0
    message = (
        "evals++ remove-drafts removes only a round's drafts file, "
        f".evals-plus-plus/drafts/round-<n>.json, not {path}. Nothing was removed."
    )
    say(
        screens.error(Look.for_stream(sys.stderr, no_color=no_color), message, "Exit 2."),
        sys.stderr,
    )
    return 2


def catalogue(as_json: bool = False, no_color: bool = False) -> int:
    """`evals++ catalogue`: the entries a break round drafts from; one JSON object with --json."""
    entries = load_catalogue()
    if not entries:
        err_look = Look.for_stream(sys.stderr, as_json, no_color)
        say(
            screens.error(
                err_look,
                "No catalogue beside this engine. Nothing to show.",
                "Run the plug-in's own copy: sh <plug-in>/scripts/evals-plus-plus catalogue. "
                "Exit 2.",
            ),
            sys.stderr,
        )
        return 2
    if as_json:
        say(json.dumps({"entries": entries}, separators=(",", ":")))
        return 0
    say(screens.catalogue(Look.for_stream(sys.stdout, False, no_color), entries))
    return 0
