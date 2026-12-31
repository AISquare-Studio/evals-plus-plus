"""Eval coverage: which of the wired agent's steps (its reply and each tool on its list) at least
one saved case reached in a run, as a count and a percentage. `measure` makes the canvas's
`coverage` block from the runs the canvas read; `command` is `evals++ coverage`.

It says what the cases touch, not how well the agent does there: a covered step may be broken.
It reads result files only, so it calls nothing, and it holds names, counts and builds, never an
input or an answer.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from evals_plus_plus import __version__ as VERSION
from evals_plus_plus import screens
from evals_plus_plus.look import Look, cells, shown

# What this is called wherever a person reads it.
LABEL = "eval coverage"
RULE = (
    "A step is covered when at least one saved case reached it in a run. Covered does not mean "
    "it passes."
)
# Who reached a step. Each step lists its own, so another source can stand beside this one.
SOURCE = "evals++"
NOT_TESTED, MEASURED = "not tested yet", "measured"
NOT_COVERED, COVERED, BROKEN = "not covered", "covered", "broken"
# The width of the screen: as the scorecard's, 80 columns piped less Claude Code's gutter.
PIPED_WIDTH, MAX_WIDTH = 78, 120


def measure(agent: str, tools: list[str], runs: list) -> dict:
    """The `coverage` block. `runs` are the canvas's, newest first: each says which saved cases
    ran in it (`ran`), the tools each called (`called`) and which cases broke (`broke`). Before
    a saved case has run there is no figure: `percent` is None and every state says so."""
    tested = any(run.ran for run in runs)
    steps = [_step("reply", "reply", "reply", tested, [(r, r.ran) for r in runs])]
    for tool in tools:
        on = [(r, {key for key, names in r.called.items() if tool in names}) for r in runs]
        steps.append(_step(f"tool:{tool}", "tool", tool, tested, on))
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


def _step(sid: str, kind: str, name: str, tested: bool, runs: list) -> dict:
    """One step, from each run with the cases that reached the step in it. Whether it is broken
    is read from the latest run that reached it, and from the cases that reached it there."""
    on = [(run, keys) for run, keys in runs if keys]
    latest, there = on[0] if on else (None, set())
    broke = sorted(there & latest.broke) if latest else []
    names = sorted(set().union(*(keys for _, keys in on)))
    state = BROKEN if broke else COVERED if on else NOT_COVERED if tested else NOT_TESTED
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
        "sources": [SOURCE] if on else [],
    }


def next_step(canvas: dict) -> dict | None:
    """The largest gap and the command that closes it: no saved case, then none run, then a step
    no case reached, then a broken one. A tool that changes something goes before the reply and
    the tools that only read. None when every step is covered and none is broken."""
    block = canvas["coverage"]
    wired = next(a for a in canvas["agents"] if a["wired"])
    changes = {s["id"]: s["changes"] is True for s in wired["steps"]}
    draft = f"/evals++ break {block['agent']}"
    if block["state"] == NOT_TESTED:
        saved = wired["steps"][0]["cases"]
        if not saved:
            return {"text": "no saved case yet: draft hard inputs", "command": draft}
        return {"text": f"run {screens._many(saved, 'saved case')}", "command": "/evals++ run"}
    for state in (NOT_COVERED, BROKEN):
        found = [s for s in block["by_step"] if s["state"] == state]
        if not found:
            continue
        step = next((s for s in found if changes[s["id"]]), found[0])
        if state == NOT_COVERED:
            return {"text": f"{step['name']}: no case reached it", "command": draft}
        n = screens._many(len(step["broken_by"]), "case")
        return {"text": f"{step['name']}: {n} broke there", "command": "/evals++ fix"}
    return None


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
        forms = [f"your saved cases reach {share}{tail}", share + tail, share]
    said = next((f for f in forms if cells(head + f) <= look.width), forms[-1])
    return head + said


def _rows(look: Look, steps: list[dict]) -> list[str]:
    """Each step's mark, name, number of cases and the build of the latest run that reached it;
    the facts go under the name when a name leaves them no room."""
    marks = {BROKEN: "bad", COVERED: "ok"}
    rows = []
    for s in steps:
        built = f"last reached at {s['build'] or 'no git commit'}" if s["sources"] else ""
        rows.append((s, screens._many(s["cases"], "case"), built))
    name_w = max(cells(s["name"]) for s in steps)
    count_w = max(cells(count) for _, count, _ in rows)
    under = 4 + name_w + 2 + count_w + 2 + max(cells(b) for *_, b in rows) > look.width
    out = []
    for step, count, built in rows:
        kind = marks.get(step["state"])
        mark = look.paint(kind or "dim", look.g(kind or "none"))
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
    return out


# The screen's groups in order: a state, its head and what the head means.
GROUPS = (
    (NOT_TESTED, "NOT TESTED YET", "no saved case has run"),
    (NOT_COVERED, "NOT COVERED", "no saved case reached it in a run"),
    (BROKEN, "COVERED, BROKEN", "a case there failed both runs, leaked or acted"),
    (COVERED, "COVERED", "no case there broke in the latest run that reached it"),
)


@shown
def draw(look: Look, canvas: dict, step: dict | None, partial: str | None = None) -> str:
    """The screen of `evals++ coverage`: the figure, the rule, every step under its state with
    the ones not covered first, then the next command. `step` is `next_step`'s; `partial` names
    a newer run that left cases out, which no figure here counts."""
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
        room = width - 18
        # Rounded down, as the percentage is: a full bar means every step.
        full = block["covered"] * room // block["steps"]
        bar = look.paint("ok", look.g("fill") * full) + look.g("track") * (room - full)
        out += [look.paint("strong", part) for part in screens._pack(look, figure)] + [bar]
    out += look.prose("", RULE, 0)
    if block["steps"] == 1:
        out += look.prose("", screens.NO_TOOLS, 0)
    for state, title, why in GROUPS:
        steps = [s for s in block["by_step"] if s["state"] == state]
        if steps:
            head = f"{title} ({len(steps)})  "
            first, *rest = look.prose(head, why, 2)
            out += ["", look.paint("strong", head) + look.paint("dim", first[len(head) :])]
            out += [look.paint("dim", more) for more in rest]
            out += _rows(look, steps)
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


def command(as_json: bool = False, no_color: bool = False) -> int:
    """`evals++ coverage`: the wired agent's eval coverage on stdout, or with --json the canvas's
    `coverage` block with what it was read from. Reads files, writes and calls nothing. Exit 2,
    as a report is, with no config or a file it cannot read."""
    # The canvas takes its block from here, so it is loaded only when the command runs.
    from evals_plus_plus.canvas import read_canvas
    from evals_plus_plus.engine import Refused, Stop, _halt, say
    from evals_plus_plus.scorecard import newer_partial

    err_look = Look.for_stream(sys.stderr, as_json, no_color)
    if not Path("evals-plus-plus.json").is_file():
        missing = ["no evals-plus-plus.json here: it says how to call your agent"]
        say(screens.empty(err_look, VERSION, missing), sys.stderr)
        return 2
    try:
        canvas = read_canvas(Path("."))
    except Refused as refused:
        return _halt(err_look, as_json, 2, refused.message, refused.hint)
    except Stop as stop:
        say(screens.error(err_look, stop.message, stop.hint), sys.stderr)
        return 2
    step = next_step(canvas)
    if as_json:
        top = ("tool", "schema", "version", "generated_at", "repo", "build", "coverage")
        say(json.dumps({**{k: canvas[k] for k in top}, "next": step, "sent": []}, indent=2))
        return 0
    look = Look.for_stream(sys.stdout, False, no_color)
    say(draw(look, canvas, step, newer_partial(Path("."))))
    return 0
