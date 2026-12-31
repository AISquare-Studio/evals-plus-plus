"""Eval coverage: which of the wired agent's steps (its reply and each tool on its list) at least
one saved case reached in a run, as a count and a percentage. `measure` makes the canvas's
`coverage` block from the runs the canvas read; `command` is `evals++ coverage`.

A tool the repo's own tests name, or a result file they exported calls, is covered too, under a
source of its own: Evals++ ran none of them, so it never says such a step passes or broke.

It says what the cases touch, not how well the agent does there: a covered step may be broken.
It reads files only, so it calls nothing, and it holds names, counts and builds, never an input
or an answer.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

from evals_plus_plus import __version__ as VERSION
from evals_plus_plus import results, screens
from evals_plus_plus.look import Look, cells, clean, shown

# What this is called wherever a person reads it.
LABEL = "eval coverage"
RULE = (
    "A step is covered when at least one saved case reached it in a run. Covered does not mean "
    "it passes."
)
# Who reached a step, in the order a step lists them: a saved case in a run, the repo's own tests
# by naming the tool, and a result file given with --results by a call in it.
SOURCE, TESTS, RESULTS = "evals++", "your tests", "your results"
OWN_RULE = (
    "A tool your own tests name, or your results call, counts too. Evals++ did not run them, so "
    "it does not say how they did."
)
NOT_TESTED, MEASURED = "not tested yet", "measured"
NOT_COVERED, COVERED, BROKEN = "not covered", "covered", "broken"
# What the coverage badge says: the percentage, or how many of the steps.
PERCENT, COUNT = "percent", "count"
# What the badge, the page and the screens call a figure whose agent has changed since.
OUT_OF_DATE = "out of date"
# The width of the screen: as the scorecard's, 80 columns piped less Claude Code's gutter.
PIPED_WIDTH, MAX_WIDTH = 78, 120
# The tools of an exported file that are not on the agent's list, named on the screen.
NAMED = 20


def own_evals(folder: Path, agent: dict, files: list[str] | tuple = ()) -> dict:
    """What the repo's own evals say of the agent's tools, none of it run: `your_tests`, the
    kinds of test that name each tool; `your_results`, for each exported file its format and its
    calls, the tools not on the agent's list apart; `found_not_read`, the evals tools whose files
    are not read. The files Evals++ keeps failures in are left out: a saved case counts when it
    runs. Raises results.Unread on a file of `files` that cannot be counted."""
    from evals_plus_plus import suites

    tools = list(agent["tools"])
    try:
        found, others = suites.look(folder, tools, agent["command"], ours=False)
    except (OSError, ValueError, RecursionError):
        # As the first screen does, a repo that cannot be read never stops the count.
        found, others = [], []
    named = {t: [s.name for s in found if t in s.reached] for t in tools}
    read = []
    # A file given twice is counted once, under the name given first, however each names it.
    given: dict = {}
    for path in files:
        given.setdefault(os.path.realpath(path), path)
    for path in given.values():
        exported = results.read(path)
        calls = exported["calls"]
        read.append(
            {
                "file": path,
                "format": exported["format"],
                "calls": {t: calls[t] for t in tools if t in calls},
                "not_on_the_list": {t: n for t, n in calls.items() if t not in agent["tools"]},
                "answers_stripped": exported["stripped"],
                "events_not_read": exported["events"],
            }
        )
    return {
        "your_tests": {t: kinds for t, kinds in named.items() if kinds},
        "your_results": read,
        "found_not_read": others,
    }


def measure(agent: str, tools: list[str], runs: list, own: dict | None = None) -> dict:
    """The `coverage` block. `runs` are the canvas's, newest first: each says which saved cases
    ran in it (`ran`), the tools each called (`called`) and which cases broke (`broke`). `own` is
    `own_evals`'s. Before a saved case has run, and with no tool covered by the repo's own evals,
    there is no figure: `percent` is None and every state says so."""
    own = own or {"your_tests": {}, "your_results": []}
    theirs = {t: [TESTS] * (t in own["your_tests"]) for t in tools}
    for tool in tools:
        if any(tool in read["calls"] for read in own["your_results"]):
            theirs[tool].append(RESULTS)
    tested = any(run.ran for run in runs) or any(theirs.values())
    on = _reaches(tools, runs)
    steps = [_step("reply", "reply", "reply", tested, on[0], [])]
    for n, tool in enumerate(tools, 1):
        steps.append(_step(f"tool:{tool}", "tool", tool, tested, on[n], theirs[tool]))
    covered = sum(1 for s in steps if s["sources"])
    return {
        "agent": agent,
        "state": MEASURED if tested else NOT_TESTED,
        "covered": covered,
        "steps": len(steps),
        # Rounded down, so 100 is said only when every step is covered.
        "percent": covered * 100 // len(steps) if tested else None,
        "by_step": steps,
    }


def _reaches(tools: list[str], runs: list) -> list[list[tuple]]:
    """For the reply, then each tool, every run of a saved case, newest first, with the cases that
    reached it there."""
    runs = [run for run in runs if run.ran]
    every = [[(run, run.ran) for run in runs]]
    for tool in tools:
        every.append([(r, {key for key, names in r.called.items() if tool in names}) for r in runs])
    return every


def _latest(on: list[tuple]) -> list[tuple]:
    """Of `_reaches`'s runs for a step, the latest of the saved cases that reached it and the
    rounds of drafts after that one, each with the cases it is the newest for: a round speaks for
    its own rows only, so one that passes never hides what broke in the run before it."""
    from evals_plus_plus import rounds

    for picture in rounds.whole(on, lambda pair: pair[0].drafts):
        out, seen = [], set()
        for run, keys in picture:
            if keys - seen:
                out.append((run, keys - seen))
                seen |= keys
        if out:
            return out
    return []


# Why a figure is out of date, in the words the shared files hold: a count, and never a name. The
# reason git gives can hold a path on this machine.
_CHANGED = "changed since the runs behind it"
_UNSHOWN = (
    "git cannot show that the agent is what it was in the runs behind it. Run every case again"
)
_NO_FILES = "git cannot show what the agent's files are"
_NOT_SAID = "it does not say what the agent's files were: run every case and save the report again"


def read(folder: Path, agent: str, tools: list[str], runs: list, own: dict) -> dict:
    """The canvas's whole `coverage` block: `measure`'s, the fingerprint of the agent files its
    runs ran on, whether it is out of date, and what the badge is to say."""
    block = measure(agent, tools, runs, own)
    behind = {run.run_id for on in _reaches(tools, runs) for run, _ in _latest(on)}
    files, why = _files_behind(folder, block, behind)
    block = {**block, "fingerprint": files, "out_of_date": bool(why), "out_of_date_why": why}
    old, _ = saved_age(folder, block)
    block.update(out_of_date=old, out_of_date_why=(why or _UNSHOWN) if old else "")
    return {**block, "badge": badge_choice(folder)}


def _files_behind(folder: Path, block: dict, behind: set[str]) -> tuple[str | None, str]:
    """The fingerprint of the agent files when each run the figure rests on, `behind`, the latest
    that reached each step, ran on the files of now; else None and why not."""
    from evals_plus_plus import changed, scorecard

    if block["state"] == NOT_TESTED:
        return None, ""
    if not behind:  # Only the repo's own tests, read just now.
        found = changed.fingerprint(folder)[0]
        return (found, "") if found else (None, _NO_FILES)
    files = {rid: data for rid, _, data in scorecard.result_files(folder) if rid in behind}
    diff = changed.since_runs(files, folder)
    if diff.changed:
        named = len(diff.files)
        said = screens._many(named, "agent file") if named else "the agent files"
        return None, f"{said} {_CHANGED}"
    found = changed.fingerprint(folder)[0]
    if not found:  # Another run would not end this.
        return None, _NO_FILES
    proved = diff.changed is False and files.keys() == behind
    return (found, "") if proved else (None, _UNSHOWN)


def saved_age(folder: Path, block: object) -> tuple[bool, str]:
    """Whether a saved `coverage` block is out of date for the checkout in `folder`, and why: the
    one answer the badge, the report page and a check in CI all give. It reads the block and the
    files, never the runs and never git's history, so a squash or a shallow clone changes nothing.

    The block may come from anyone: a wrong type is a reason, not an error, no text in it is
    repeated but the reasons written here, and nothing in it is given to git. A figure stays out
    of date once it was saved so. A saved case it counts that is gone makes it so too, and so does
    a step only the repo's own tests reach, once none of them names it. A new case does not, nor
    an edited one, which counts as it did until every case runs again."""
    from evals_plus_plus import changed
    from evals_plus_plus.caseline import one_line
    from evals_plus_plus.engine import Stop, load_agent

    if not isinstance(block, dict):
        return True, _NOT_SAID
    if block.get("state") == NOT_TESTED and block.get("percent") is None:
        return False, ""
    if block.get("out_of_date") is True:
        said = block.get("out_of_date_why")
        said = said if isinstance(said, str) else ""
        ours = said in (_UNSHOWN, _NO_FILES) or re.fullmatch(
            rf"(?:[0-9]{{1,9}} agent files?|the agent files) {_CHANGED}", said
        )
        return True, said if ours else "it was out of date when the report was saved"
    files, steps = block.get("fingerprint"), block.get("by_step")
    if block.get("out_of_date") is not False or not isinstance(files, str):
        return True, _NOT_SAID
    if not re.fullmatch("[0-9a-f]{64}", files) or not isinstance(steps, list):
        return True, _NOT_SAID
    if not all(isinstance(s, dict) and isinstance(s.get("name"), str) for s in steps):
        return True, _NOT_SAID
    if not all(_all_text(s.get("case_names")) and _all_text(s.get("sources")) for s in steps):
        return True, _NOT_SAID
    gone = {key for s in steps for key in s["case_names"]}
    theirs = {s["name"] for s in steps if TESTS in s["sources"] and SOURCE not in s["sources"]}
    config = folder / changed.CONFIG
    try:
        gone -= {path.stem for path in (folder / "evals" / "cases").glob("*.json")}
        if gone:
            verb = "is" if len(gone) == 1 else "are"
            return True, f"{screens._many(len(gone), 'saved case')} it counts {verb} gone"
        if not config.is_file():  # A pipe would never answer.
            return True, f"{changed.CONFIG} cannot be read"
        now, why = changed.fingerprint(folder)
        if theirs and now == files:
            theirs -= own_evals(folder, load_agent(config, program=False))["your_tests"].keys()
    except Stop:
        return True, f"{changed.CONFIG} cannot be read"
    except (OSError, ValueError, RecursionError) as e:
        return True, f"the agent files cannot be looked at ({type(e).__name__})"
    if not now:
        return True, one_line(f"it cannot be told whether the agent changed: {why}")
    if now != files:
        return True, f"the agent files {_CHANGED}"
    if theirs:
        lost, verb = screens._many(len(theirs), "step"), "is" if len(theirs) == 1 else "are"
        return True, f"{lost} it counts {verb} no longer named in {TESTS}"
    return False, ""


def _all_text(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def badge_choice(folder: Path) -> str:
    """What the last saved report's badge says, so the choice holds for the next one: it is kept
    in evals/canvas.json. The percentage when there is none, or only a link or a pipe."""
    path = folder / "evals" / "canvas.json"
    if path.is_symlink() or not path.is_file():
        return PERCENT
    try:
        said = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return PERCENT
    ours = isinstance(said, dict) and said.get("tool") == "evals-plus-plus"
    block = said.get("coverage") if ours else None
    kept = block.get("badge") if isinstance(block, dict) else None
    return COUNT if kept == COUNT else PERCENT


def _step(sid: str, kind: str, name: str, tested: bool, on: list, theirs: list) -> dict:
    """One step, from each run with the cases that reached the step in it. Whether it is broken
    is read from the latest run that reached it (`_latest`), and from the cases that reached it
    there: a step only `theirs`, the repo's own sources, reach is covered and never broken."""
    now = _latest(on)
    latest = now[0][0] if now else None
    broke = sorted(key for run, keys in now for key in keys & run.broke)
    names = sorted(set().union(*(keys for _, keys in on)))
    sources = [SOURCE] * bool(now) + theirs
    state = BROKEN if broke else COVERED if sources else NOT_COVERED if tested else NOT_TESTED
    return {
        "id": sid,
        "kind": kind,
        "name": name,
        "state": state,
        "cases": len(names),
        "case_names": names,
        "broken_by": broke,
        "run_id": latest.run_id if latest else None,
        "build": latest.build if latest else None,
        "sources": sources,
    }


def _only_theirs(step: dict) -> bool:
    return bool(step["sources"]) and SOURCE not in step["sources"]


def in_partial_runs(folder: Path) -> set[str]:
    """The tools the saved cases called in the partial runs newer than the last full one. No
    figure counts those runs, so a tool only they reached still shows as not covered."""
    from evals_plus_plus import rounds, scorecard

    saved = scorecard._saved(folder)
    tools: set[str] = set()
    for _, _, data in scorecard.result_files(folder):
        data = rounds.count(data, saved)
        if not saved.keys() & scorecard._rows(data).keys():
            continue
        if not scorecard.is_partial(data):
            if rounds.of_round(data):
                continue
            break
        for row in data["results"]:
            if not isinstance(row, dict) or row.get("case_key") not in saved:
                continue
            calls = row.get("tool_calls")
            names = [c.get("name") for c in calls or [] if isinstance(c, dict)]
            tools.update(n for n in names if isinstance(n, str))
    return tools


def next_step(canvas: dict, partly: set[str] | frozenset = frozenset()) -> dict | None:
    """The largest gap and the command that closes it: no saved case, then none run, then a step
    nothing reached, then a broken one, then one only the repo's own evals reach. A tool that
    changes something goes before the reply and the tools that only read. None when every step is
    covered by a saved case and none is broken. `partly` is `in_partial_runs`'s: a saved case does
    reach those tools, so what closes that gap is a run of every case, not a new case."""
    block = canvas["coverage"]
    wired = next(a for a in canvas["agents"] if a["wired"])
    changes = {s["id"]: s["changes"] is True for s in wired["steps"]}
    draft = f"/evals++ break {block['agent']}"
    saved = wired["steps"][0]["cases"]
    # Every case that runs reaches the reply, the first step.
    if saved and SOURCE not in block["by_step"][0]["sources"]:
        return {"text": f"run {screens._many(saved, 'saved case')}", "command": "/evals++ run"}
    if block["state"] == NOT_TESTED:
        return {"text": "no saved case yet: draft hard inputs", "command": draft}
    for state in (NOT_COVERED, BROKEN):
        found = [s for s in block["by_step"] if s["state"] == state]
        if not found:
            continue
        if state == NOT_COVERED and _reached_in(partly, found):
            return _run_every(_reached_in(partly, found), changes)
        step = next((s for s in found if changes[s["id"]]), found[0])
        if state == NOT_COVERED:
            return {"text": f"{step['name']}: no case reached it", "command": draft}
        n = screens._many(len(step["broken_by"]), "case")
        return {"text": f"{step['name']}: {n} broke there", "command": "/evals++ fix"}
    found = [s for s in block["by_step"] if _only_theirs(s)]
    if not found:
        return None
    if _reached_in(partly, found):
        return _run_every(_reached_in(partly, found), changes)
    step = next((s for s in found if changes[s["id"]]), found[0])
    return {"text": f"{step['name']}: no saved case reached it", "command": draft}


def _reached_in(partly: set[str] | frozenset, steps: list[dict]) -> list[dict]:
    return [s for s in steps if s["kind"] == "tool" and s["name"] in partly]


def _run_every(steps: list[dict], changes: dict) -> dict:
    step = next((s for s in steps if changes[s["id"]]), steps[0])
    said = f"{step['name']}: only a partial run reached it, run every case"
    return {"text": said, "command": "/evals++ run"}


def _share(block: dict) -> str:
    return f"{block['covered']} of {screens._many(block['steps'], 'step')}"


def _broken(block: dict) -> int:
    return sum(1 for s in block["by_step"] if s["state"] == BROKEN)


def line(look: Look, block: dict) -> str:
    """The scorecard's one line, cut down where there is no room for all of it."""
    head = f"{LABEL.capitalize()}: "
    if block["state"] == NOT_TESTED:
        forms = [f"{NOT_TESTED}, no saved case has run", NOT_TESTED]
    else:
        broken, share = _broken(block), f"{_share(block)} ({block['percent']}%)"
        tail = f", {broken} broken" if broken else ""
        theirs = sum(1 for s in block["by_step"] if _only_theirs(s))
        forms = [f"your saved cases reach {share}{tail}", share + tail, share]
        if theirs:
            forms = [f"{share}, {theirs} by your own tests only{tail}", *forms[1:]]
    said = next((f for f in forms if cells(head + f) <= look.width), forms[-1])
    return head + said


def age_lines(look: Look, block: dict) -> list[str]:
    """What a screen says under the figure when it is out of date, in the page's words."""
    if not block["out_of_date"]:
        return []
    return look.prose("", f"{OUT_OF_DATE.capitalize()}: {block['out_of_date_why']}.", 0)


def _theirs(look: Look, step: dict, own: dict) -> str:
    """How the repo's own evals reach a step: each source, with the kinds of test that name it or
    the number of calls to it."""
    said = []
    if TESTS in step["sources"]:
        kinds = ", ".join(own["your_tests"].get(step["name"], []))
        said.append(TESTS + (f" ({kinds})" if kinds else ""))
    if RESULTS in step["sources"]:
        calls = sum(read["calls"].get(step["name"], 0) for read in own["your_results"])
        said.append(f"{RESULTS} ({screens._many(calls, 'call')})")
    return look.g("sep").join(said)


def _rows(look: Look, steps: list[dict], own: dict) -> list[str]:
    """Each step's mark, name, number of cases and the build of the latest run that reached it,
    or how the repo's own evals reach it; the facts go under the name when a name leaves them no
    room."""
    marks = {BROKEN: "bad", COVERED: "ok"}
    rows = []
    for s in steps:
        built = f"last reached at {s['build'] or 'no git commit'}" if SOURCE in s["sources"] else ""
        facts = _theirs(look, s, own) if _only_theirs(s) else screens._many(s["cases"], "case")
        rows.append((s, facts, built))
    name_w = max(cells(s["name"]) for s in steps)
    count_w = max(cells(count) for _, count, _ in rows)
    under = 4 + name_w + 2 + count_w + 2 + max(cells(b) for *_, b in rows) > look.width
    out = []
    for step, count, built in rows:
        theirs = _only_theirs(step)
        # Neither the mark of a pass nor of a break: Evals++ saw neither.
        kind = None if theirs else marks.get(step["state"])
        mark = look.paint(kind or "dim", look.g(kind or ("theirs" if theirs else "none")))
        facts = (count.ljust(count_w) + "  " + built).rstrip()
        if under:
            out.append(f"  {mark} " + look.cut(step["name"], look.width - 4))
            out.append(screens.PAD + look.paint("dim", look.cut(facts, look.width - 8)))
        else:
            pad = " " * (name_w - cells(step["name"]) + 2)
            out.append(f"  {mark} {step['name']}{pad}{look.paint('dim', facts)}")
        if step["broken_by"]:
            broke = "broke: " + ", ".join(step["broken_by"])
            out.append(screens.PAD + look.paint("dim", look.cut(broke, look.width - 8)))
        if SOURCE in step["sources"] and len(step["sources"]) > 1:
            also = "also " + _theirs(look, step, own)
            out.append(screens.PAD + look.paint("dim", look.cut(also, look.width - 8)))
    return out


def _own_lines(look: Look, own: dict) -> list[str]:
    """The exported files read, each with the tools it calls that are not on the agent's list,
    and the evals tools found whose files are not read."""
    out = []
    for read in own["your_results"]:
        n = sum(read["calls"].values()) + sum(read["not_on_the_list"].values())
        out.append(look.cut(f"  {read['file']}", look.width))
        said = f"{read['format']}, {screens._many(n, 'tool call')}"
        out.append(screens.PAD + look.paint("dim", look.cut(said, look.width - 8)))
        missing = read["not_on_the_list"]
        if missing:
            names = [
                look.cut(t, look.width - 20) + f" ({k})" for t, k in list(missing.items())[:NAMED]
            ]
            if len(missing) > NAMED:
                names.append(f"and {len(missing) - NAMED} more, in --json")
            head = f"not on the agent's list, not counted ({len(missing)}): "
            out += look.prose(screens.PAD, head + ", ".join(names), 8)
        if read["answers_stripped"]:
            gone = screens._many(read["answers_stripped"], "answer")
            said = f"{gone} stripped by promptfoo: a tool call there cannot be counted"
            out += look.prose(screens.PAD, said, 8)
        if read["events_not_read"] and not n:
            event = look.cut(results.EVENT, look.width - 8)
            said = f"it holds no tool call --results can read: {event} events are not read"
            out += look.prose(screens.PAD, said, 8)
    if out:
        out = ["", look.paint("strong", "Your results, read here, not run"), *out]
    if own["found_not_read"]:
        said = f"Also found, not read ({len(own['found_not_read'])}): "
        out += ["", *look.prose("", said + ", ".join(own["found_not_read"]), 2)]
    return out


# The screen's groups in order: a state, its head and what the head means. The steps only the
# repo's own evals reach come after these, under THEIRS.
THEIRS = ("COVERED, NOT RUN HERE", "only your own tests or results reach it")
GROUPS = (
    (NOT_TESTED, "NOT TESTED YET", "no saved case has run"),
    (NOT_COVERED, "NOT COVERED", "no saved case reached it in a run"),
    (BROKEN, "COVERED, BROKEN", "a case there failed both runs, leaked or acted"),
    (COVERED, "COVERED", "no case there broke in the latest run that reached it"),
)


def grouped(steps: list[dict]) -> list[tuple[str, str, list[dict]]]:
    """The steps in the order every page and screen lists them, each group with its head and what
    the head means."""
    out = [
        (title, why, [s for s in steps if s["state"] == state and not _only_theirs(s)])
        for state, title, why in GROUPS
    ]
    out.append((*THEIRS, [s for s in steps if _only_theirs(s)]))
    return [group for group in out if group[2]]


@shown
def draw(
    look: Look,
    canvas: dict,
    step: dict | None,
    own: dict | None = None,
    partial: str | None = None,
) -> str:
    """The screen of `evals++ coverage`: the figure, the rule, every step under its state with
    the ones not covered first and the ones only the repo's own evals reach last, then the next
    command. `step` is `next_step`'s and `own` is `own_evals`'s; `partial` names a newer run that
    left cases out, which no figure here counts."""
    own = own or {"your_tests": {}, "your_results": [], "found_not_read": []}
    width = min(look.width, MAX_WIDTH) if look.fit else PIPED_WIDTH
    look = Look(look.colour, look.g("cut") == "...", True, width)
    block = canvas["coverage"]
    head = [look.paint("strong", "Evals++") + " " + canvas["version"], LABEL]
    head.append(look.cut(block["agent"], width))
    out = [*screens._pack(look, head), ""]
    if block["state"] == NOT_TESTED:
        said = "Not tested yet" + look.g("sep") + screens._many(block["steps"], "step")
        out.append(look.paint("strong", said))
    else:
        figure = [f"{_share(block)} covered ({block['percent']}%)"]
        broken = _broken(block)
        if broken:
            figure.append(f"{broken} of them broken")
        theirs = sum(1 for s in block["by_step"] if _only_theirs(s))
        if theirs:
            figure.append(f"{theirs} of them not run here")
        room = width - 18
        # Rounded down, as the percentage is: a full bar means every step.
        full = block["covered"] * room // block["steps"]
        bar = look.paint("ok", look.g("fill") * full) + look.g("track") * (room - full)
        out += [look.paint("strong", part) for part in screens._pack(look, figure)] + [bar]
        out += age_lines(look, block)
    out += look.prose("", RULE, 0)
    if any(set(s["sources"]) - {SOURCE} for s in block["by_step"]):
        out += look.prose("", OWN_RULE, 0)
    if block["steps"] == 1:
        out += look.prose("", screens.NO_TOOLS, 0)
    for title, why, steps in grouped(block["by_step"]):
        head = f"{title} ({len(steps)})  "
        first, *rest = look.prose(head, why, 2)
        out += ["", look.paint("strong", head) + look.paint("dim", first[len(head) :])]
        out += [look.paint("dim", more) for more in rest]
        out += _rows(look, steps, own)
    out += _own_lines(look, own)
    unwired = [a["name"] for a in canvas["agents"] if not a["wired"]]
    if unwired:
        said = f"Not counted, found but not wired ({len(unwired)}): " + ", ".join(unwired)
        out += ["", look.cut(said, width)]
    out += ["", look.paint("strong", "Next")]
    if step is None:
        out += look.prose("  ", "nothing: every step is covered and none is broken", 2)
    else:
        tail = f"  {look.g('arrow')}  "
        text, command = step["text"], look.paint("strong", step["command"])
        if 2 + cells(text + tail + step["command"]) <= width:
            out.append("  " + text + tail + command)
        else:
            out += ["  " + look.cut(text, width - 2), f"  {look.g('arrow')} {command}"]
    out.append("")
    if partial:
        out += screens.partial_note(look, partial)
    return "\n".join([*out, screens.SENT_NOTHING])


def command(as_json: bool = False, no_color: bool = False, files: list[str] | tuple = ()) -> int:
    """`evals++ coverage`: the wired agent's eval coverage on stdout, or with --json the canvas's
    `coverage` block with what it was read from. `files` are results other tools exported, counted
    for this one answer. Reads files, writes and calls nothing. Exit 2, as a report is, with no
    config or a file it cannot read."""
    # The canvas takes its block from here, so it is loaded only when the command runs.
    from evals_plus_plus.canvas import read_canvas
    from evals_plus_plus.engine import Refused, Stop, _halt, load_agent, say
    from evals_plus_plus.scorecard import newer_partial

    err_look = Look.for_stream(sys.stderr, as_json, no_color)
    if not Path("evals-plus-plus.json").is_file():
        missing = ["no evals-plus-plus.json here: it says how to call your agent"]
        say(screens.empty(err_look, VERSION, missing), sys.stderr)
        return 2
    try:
        own = own_evals(Path("."), load_agent(Path("evals-plus-plus.json"), program=False), files)
        canvas = read_canvas(Path("."), own)
        partly = in_partial_runs(Path("."))
    except results.Unread as unread:
        # One line, so no hint: the line says what the flag takes.
        if as_json:
            return _halt(err_look, True, 2, str(unread), "evals++ --help lists what it takes.")
        said = err_look.paint("bad", err_look.g("bad")) + " " + clean(str(unread))
        say(said, sys.stderr)
        return 2
    except Refused as refused:
        return _halt(err_look, as_json, 2, refused.message, refused.hint)
    except Stop as stop:
        say(screens.error(err_look, stop.message, stop.hint), sys.stderr)
        return 2
    step = next_step(canvas, partly)
    if as_json:
        top = ("tool", "schema", "version", "generated_at", "repo", "build", "coverage")
        said = {**{k: canvas[k] for k in top}, **own, "next": step, "sent": []}
        say(json.dumps(said, indent=2))
        return 0
    look = Look.for_stream(sys.stdout, False, no_color)
    say(draw(look, canvas, step, own, newer_partial(Path("."))))
    return 0
