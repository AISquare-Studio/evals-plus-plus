"""`evals++ coverage --check`: whether the eval coverage saved in evals/canvas.json still holds, for
CI. A run there has no result files, so it reads what is committed: the canvas, the config, the
names of the saved cases, and what git says of the agent files. It calls no agent and writes
nothing.

A pull request can change every one of those files. So the canvas is checked key by key before a
word of it is used, and the figure is worked out again from its steps. A person who edits the file
by hand can still make it say what they like: this finds coverage that is out of date, not a lie.
"""

from __future__ import annotations

import json
import os
import stat
import sys
from pathlib import Path

from evals_plus_plus import __version__ as VERSION
from evals_plus_plus import coverage, screens
from evals_plus_plus.canvas import SCHEMA
from evals_plus_plus.coverage import BROKEN, COVERED, LABEL, MEASURED, NOT_COVERED, NOT_TESTED
from evals_plus_plus.engine import Refused, Stop, _halt, _strict, load_agent, say
from evals_plus_plus.look import Look, shown

SAVED = "evals/canvas.json"
SAVE_IT = "Run evals++ run, then evals++ report --write, and commit evals/. Exit 2."
# A canvas is some tens of kilobytes. More than this is no canvas, and is not read.
MAX_BYTES = 10_000_000
# Why a check fails, in the order it says them. The names are the ones --json and the action use.
OUT_OF_DATE, BROKE, BELOW = "out-of-date", "broken", "below-min"
WORDS = {OUT_OF_DATE: "out of date", BROKE: "broken", BELOW: "below the minimum"}


def _unusable(why: str) -> Refused:
    return Refused(f"{SAVED} cannot be checked: {why}.", SAVE_IT)


def _load(folder: Path) -> object:
    path = folder / SAVED
    try:
        held = os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        raise Refused(f"No {SAVED} here, so there is no saved {LABEL} to check.", SAVE_IT) from None
    except OSError as e:
        raise _unusable(e.strerror or "it cannot be read") from None
    # A link could lead out of the repo, and a device would keep the reader waiting.
    if not stat.S_ISREG(held.st_mode):
        raise _unusable("it is not a plain file, as Evals++ writes it")
    if held.st_size > MAX_BYTES:
        raise _unusable(f"it is larger than {MAX_BYTES // 1_000_000} MB")
    try:
        return _strict(path.read_bytes())
    except OSError as e:
        raise _unusable(e.strerror or "it cannot be read") from None
    except ValueError:
        raise _unusable("it is not JSON as Evals++ writes it") from None


def _names(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) for v in value)


def _whole(value: object, want: int | None) -> bool:
    # True is 1 to Python, and is no figure.
    return type(value) is type(want) and value == want


def _is_step(step: object, tested: bool) -> bool:
    """Whether a step has the keys read here, and a state that its sources and breaks bear out."""
    if not isinstance(step, dict):
        return False
    if not all(isinstance(step.get(k), str) and step[k] for k in ("id", "kind", "name")):
        return False
    if not all(_names(step.get(k)) for k in ("case_names", "broken_by", "sources")):
        return False
    reached = COVERED if step["sources"] else NOT_COVERED if tested else NOT_TESTED
    return step.get("state") == (BROKEN if step["broken_by"] and step["sources"] else reached)


def read_saved(folder: Path) -> dict:
    """The `coverage` block committed in evals/canvas.json. Raises Refused when there is none, or
    it is not in the form Evals++ writes."""
    canvas = _load(folder)
    if not isinstance(canvas, dict) or canvas.get("tool") != "evals-plus-plus":
        raise _unusable("Evals++ did not write it")
    if not _whole(canvas.get("schema"), SCHEMA):
        raise _unusable("another version of Evals++ wrote it")
    block = canvas.get("coverage")
    if not isinstance(block, dict) or block.get("state") not in (MEASURED, NOT_TESTED):
        raise _unusable(f"it holds no {LABEL} that Evals++ can read")
    steps, tested = block.get("by_step"), block["state"] == MEASURED
    if not isinstance(steps, list) or not steps or not all(_is_step(s, tested) for s in steps):
        raise _unusable(f"it holds no {LABEL} that Evals++ can read")
    covered = sum(1 for s in steps if s["sources"])
    figures = {
        "covered": covered,
        "steps": len(steps),
        "percent": covered * 100 // len(steps) if tested else None,
    }
    if not all(_whole(block.get(k), want) for k, want in figures.items()):
        raise _unusable("its figures do not add up")
    if not tested:
        raise _unusable("no saved case had run when it was written, so it holds no figure")
    return block


def reasons(block: dict, why: str, least: int | None) -> list[dict]:
    """Every reason the check fails, one entry each. `why` says why the block is out of date."""
    found = [(OUT_OF_DATE, why)] if why else []
    for step in block["by_step"]:
        if step["state"] == BROKEN:
            n = screens._many(len(step["broken_by"]), "case")
            found.append(
                (BROKE, f"{step['name']}: {n} broke there: {', '.join(step['broken_by'])}")
            )
    if least is not None and block["percent"] < least:
        found.append((BELOW, f"{block['percent']}% is under --min {least}"))
    return [{"kind": kind, "text": text} for kind, text in found]


@shown
def draw(look: Look, version: str, block: dict, found: list[dict]) -> str:
    """The figure, then each reason the check fails on a line of its own, never cut."""
    head = [look.paint("strong", "Evals++") + " " + version, f"{LABEL} check"]
    share = f"{block['covered']} of {screens._many(block['steps'], 'step')}"
    out = [*screens._pack(look, head), f"{share} covered ({block['percent']}%), read from {SAVED}"]
    for reason in found:
        mark = look.paint("bad", look.g("bad"))
        out.append(f"  {mark} {WORDS[reason['kind']]}: {reason['text']}")
    if not found:
        out.append(f"  {look.paint('ok', look.g('ok'))} up to date, and no step is broken")
    return "\n".join([*out, screens.SENT_NOTHING])


def command(least: int | None = None, as_json: bool = False, no_color: bool = False) -> int:
    """`evals++ coverage --check [--min N]`: exit 0 when the saved coverage holds, 1 when it is out
    of date, a step broke or the percentage is under `least`, 2 when there is nothing to check."""
    err_look = Look.for_stream(sys.stderr, as_json, no_color)
    folder = Path(".")
    try:
        if not (folder / "evals-plus-plus.json").is_file():
            said = "No evals-plus-plus.json here: it says how to call your agent."
            raise Refused(said, "Run this in the folder that holds it. Exit 2.")
        tools = list(load_agent(folder / "evals-plus-plus.json", program=False)["tools"])
        block = read_saved(folder)
        old, why = coverage.saved_age(folder, block)
    except Stop as stop:
        return _halt(err_look, as_json, 2, stop.message, stop.hint)
    if not old and [s["id"] for s in block["by_step"]] != ["reply", *(f"tool:{t}" for t in tools)]:
        old, why = True, "its steps are not the reply and the tools in evals-plus-plus.json"
    found = reasons(block, why if old else "", least)
    code = 1 if found else 0
    if as_json:
        gaps = [s["name"] for s in block["by_step"] if s["state"] == NOT_COVERED]
        said = {
            "tool": "evals-plus-plus",
            "version": VERSION,
            "exit": code,
            "reasons": found,
            "min": least,
            **{k: block[k] for k in ("covered", "steps", "percent")},
            "not_covered": gaps,
            "sent": [],
        }
        say(json.dumps(said, indent=2))
    else:
        say(draw(Look.for_stream(sys.stdout, False, no_color), VERSION, block, found))
    return code
