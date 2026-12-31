"""`evals++ first`: the first round's one question, before anything is written or called.

It reads the config break would write, given as an argument, or `evals-plus-plus.json` once the
agent is wired, and prints the question to ask with a line where the drafts go and how short to
cut each input, so the whole question stays under Claude Code's cut. It writes nothing and calls
nothing.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from evals_plus_plus import hide, screens
from evals_plus_plus.engine import (
    MAX_DRAFTS,
    Stop,
    Unsafe,
    _fit,
    _strict,
    call_agent,
    confirm_mocks,
    have_evals,
    load_agent,
    load_catalogue,
    mocks_of,
    say,
    tools_line,
    watch,
)
from evals_plus_plus.look import Look, cells, clean

# Claude Code cuts a question longer than about 2,000 characters, and the cut takes its end.
CAP = 1900
# A question line is wrapped at 78 cells at 80 columns.
QWIDTH = 78
# Inputs are cut to at most this, and never below the least that still reads as an input.
LONGEST_CUT, SHORTEST_CUT = 60, 20
# Room kept for the lines the skill writes itself: two Skipped lines, a why, the long-round line.
SKIPPED_ROOM = 2 * (QWIDTH + 1)
WHY_ROOM = 40
LONG_ROUND_ROOM = 160
# At most this many tool lines: the Go option names every tool, word for word.
TOOL_LINES = 5
CONFIG = "evals-plus-plus.json"
DRAFTS = "[drafts: cut each input to {c} characters]"
LONG_ROUND = "[the long round's line]"
START, END = "[question]", "[end of question]"


class _Unwritten:
    """The config break would write, read as `load_agent` reads the file, so both are judged
    by one set of rules."""

    def __init__(self, text: str):
        self.text = text

    def read_text(self, encoding: str = "utf-8") -> str:
        return self.text

    def as_posix(self) -> str:
        return CONFIG


def _line(text: str, room: int = QWIDTH) -> str:
    """One question line, or a part of one, cut to `room` cells."""
    text = clean(text)
    if cells(text) <= room:
        return text
    kept = ""
    for ch in text:
        if cells(kept + ch) > room - 1:
            break
        kept += ch
    return kept + "…"


def _waiting(cfg: object) -> list[str]:
    """Tools that change something with no mock and `"real": null`: their reason is not typed
    yet, so no Go is offered. They are judged as if a reason were there, and named."""
    agent = cfg.get("agent") if isinstance(cfg, dict) else None
    tools = agent.get("tools") if isinstance(agent, dict) else None
    if not isinstance(tools, dict):
        return []
    names = []
    for name, entry in tools.items():
        if (
            isinstance(entry, dict)
            and entry.get("changes") is True
            and "mock" not in entry
            and "real" in entry
            and entry["real"] is None
        ):
            entry["real"] = "no reason yet"
            names.append(name)
    return names


def wiring_lines(agent: dict, waiting: list[str]) -> list[str]:
    """What Go writes, in a few lines: the command, the timeout and each tool's mock or reason."""
    out = ['On Go: writes evals-plus-plus.json, then 1 test call ("Hello")']
    lead, tail = " command  ", f" · timeout_s {agent.get('timeout_s', 30)}"
    command = _line(" ".join(hide.shown(agent["command"])), QWIDTH - cells(lead) - cells(tail))
    out.append(lead + command + tail)
    rows = []
    for name, entry in agent["tools"].items():
        if "mock" in entry:
            mock = json.dumps(entry["mock"], ensure_ascii=False)
            rows.append(f" mocked   {name} → {mock}")
        elif name in waiting:
            rows.append(f" real     {name}: no reason yet")
        elif entry["changes"]:
            rows.append(f" real     {name}: {entry['real']}")
        else:
            rows.append(f" reads    {name}: changes nothing, so it runs")
    if len(rows) > TOOL_LINES:
        more = len(rows) - (TOOL_LINES - 1)
        rows = [*rows[: TOOL_LINES - 1], f" and {more} more tools, each named on Go"]
    if not rows:
        rows = [" tools    none found"]
    return out + [_line(r) for r in rows]


def waiting_lines(waiting: list[str]) -> list[str]:
    """Where the developer types the reason for a tool that cannot be mocked here."""
    out = []
    for name in waiting:
        out.append(_line(f"{name} cannot be mocked here: [why, in a few words]."))
    if waiting:
        names = ", ".join(waiting)
        out.append(_line(f"Type why real calls to {names} are fine, or choose Stop."))
    return out


def question(
    agent_name: str,
    agent: dict,
    inputs: int,
    wired: bool,
    waiting: list[str],
    evals_lines: list[str],
    cut: int,
) -> list[str]:
    """The question's lines, with one line where the drafts go."""
    who = _line(agent_name)
    if wired:
        out = [_line(f"Run {inputs} inputs, each twice: {2 * inputs} calls to {who}?"), ""]
    else:
        first = f"Wire {who} and break it? 1 test call, then {2 * inputs} calls to {who}."
        out = [_line(first), "", *wiring_lines(agent, waiting), ""]
    out += [DRAFTS.format(c=cut), "", *evals_lines]
    if waiting:
        out += ["", *waiting_lines(waiting)]
    if agent.get("timeout_s", 30) >= 600:
        out += ["", LONG_ROUND]
    return out


def filled(lines: list[str], inputs: int, names: list[str], cut: int) -> str:
    """The question as asked at its longest: each input cut to `cut`, two Skipped lines, a why
    and the long round's line at the room kept for them."""
    blocks, n = [], 0
    for i, name in enumerate(names):
        k = inputs // len(names) + (1 if i < inputs % len(names) else 0)
        rows = [name.upper()]
        for _ in range(k):
            n += 1
            rows.append(f" {n}. " + "x" * cut + "…")
        blocks.append("\n".join(rows))
    drafts = "\n\n".join(blocks) + "\n\n" + ("S" * QWIDTH + "\n") + "S" * QWIDTH
    text = "\n".join(lines).replace(DRAFTS.format(c=cut), drafts)
    text = text.replace("[why, in a few words]", "w" * WHY_ROOM)
    return text.replace(LONG_ROUND, "L" * LONG_ROUND_ROOM)


def best_cut(lines_for, inputs: int, names: list[str]) -> int | None:
    """The longest cut that keeps the question under CAP, or None below SHORTEST_CUT."""
    for cut in range(LONGEST_CUT, SHORTEST_CUT - 1, -1):
        if len(filled(lines_for(cut), inputs, names, cut)) <= CAP:
            return cut
    return None


def _not_a_link(nothing: str) -> None:
    """A link named evals-plus-plus.json, a dangling one included, is not ours, as the save
    treats a link: the first round neither reads nor writes through it."""
    if os.path.islink(CONFIG):
        raise Stop(
            f"evals-plus-plus.json here is a link, so Evals++ does not go through it. {nothing}",
            "Put the file itself in its place. Exit 2.",
        )


def _parse(args: list[str]) -> dict:
    flags: dict[str, str | None] = dict.fromkeys(("--agent", "--inputs", "--modes", "--config"))
    while args:
        word = args.pop(0)
        if word not in flags or not args:
            raise Stop(
                f"evals++ first does not take {word!r} there. Nothing ran.",
                "It takes --agent <name> --inputs <n> --modes <keys> and, before the agent is "
                "wired, --config '<the config, as JSON>'. Exit 2.",
            )
        flags[word] = args.pop(0)
    for need in ("--agent", "--inputs", "--modes"):
        if not flags[need]:
            raise Stop(f"evals++ first needs {need}. Nothing ran.", "Exit 2.")
    return flags


def _modes(keys: str, inputs: int) -> list[str]:
    """Each failure mode's name, by its catalogue key, in the order given."""
    by_key = {e["key"]: e["name"] for e in load_catalogue()}
    wanted = [k for k in keys.split(",") if k]
    unknown = [k for k in wanted if k not in by_key]
    if unknown:
        raise Stop(
            f"No failure mode {clean(unknown[0])!r} in the catalogue. Nothing ran.",
            "Name each one by its key from catalogue --json, joined by commas. Exit 2.",
        )
    if not wanted or len(set(wanted)) != len(wanted) or len(wanted) > inputs:
        raise Stop(
            "--modes takes each failure mode once, and no more of them than inputs. Nothing ran.",
            "Exit 2.",
        )
    return [by_key[k] for k in wanted]


def first(args: list[str], no_color: bool = False) -> int:
    """Print the one question for the first round, or a reason it cannot be asked, exit 2."""
    try:
        flags = _parse(list(args))
        inputs = flags["--inputs"]
        if not inputs.isdigit() or not 1 <= int(inputs) <= MAX_DRAFTS:
            raise Stop(f"--inputs takes 1 to {MAX_DRAFTS}. Nothing ran.", "Exit 2.")
        inputs = int(inputs)
        names = _modes(flags["--modes"], inputs)
        wired = flags["--config"] is None
        waiting: list[str] = []
        _not_a_link("Nothing ran.")
        if wired:
            if not Path(CONFIG).is_file():
                raise Stop(
                    "No evals-plus-plus.json here, so this agent is not wired yet. Nothing ran.",
                    "Give the config break would write with --config. Exit 2.",
                )
            agent = load_agent(Path(CONFIG))
        else:
            if os.path.lexists(CONFIG):
                raise Stop(
                    "evals-plus-plus.json is already here, so the agent is wired. Nothing ran.",
                    "Leave out --config: the question is then the Go? of a wired agent. Exit 2.",
                )
            try:
                cfg = _strict(flags["--config"])
            except ValueError:
                # Unreadable or a key twice: load_agent names it as it would in the file.
                cfg = None
            waiting = _waiting(cfg)
            text = flags["--config"] if cfg is None else json.dumps(cfg)
            agent = load_agent(_Unwritten(text))  # type: ignore[arg-type]
        evals_all = have_evals(agent)
        split = evals_all.index("") if "" in evals_all else len(evals_all)
        evals_lines, tail = evals_all[:split], evals_all[split + 1 :]

        def lines_for(cut: int) -> list[str]:
            return question(flags["--agent"], agent, inputs, wired, waiting, evals_lines, cut)

        cut = best_cut(lines_for, inputs, names)
        if cut is None:
            fits = next(
                (
                    n
                    for n in range(inputs - 1, 0, -1)
                    if best_cut(lines_for, n, names[:n]) is not None
                ),
                0,
            )
            hint = f"Draft at most {fits} inputs, " if fits else ""
            raise Stop(
                f"{inputs} inputs from {len(names)} failure modes do not fit one question. "
                "Nothing ran.",
                hint + "or ask one question at a time: /evals-plus-plus break <agent>. Exit 2.",
            )
    except Stop as stop:
        look = Look.for_stream(sys.stderr, no_color=no_color)
        say(screens.error(look, stop.message, stop.hint), sys.stderr)
        return 2
    say(_fit(" ".join(hide.shown(agent["command"]))))
    say(tools_line(agent["tools"]))
    say(START)
    for line in lines_for(cut):
        say(line)
    say(END)
    for line in tail:
        say(line)
    return 0


def test_call(args: list[str], no_color: bool = False) -> int:
    """`evals++ test-call`: one call to the wired agent with "Hello", with the mocks a round
    sends and its mock check first, so a broken wiring shows before the round's calls. Exit 2
    when it did not answer, 3 when its report says a tool may have acted for real."""
    look = Look.for_stream(sys.stderr, no_color=no_color)
    try:
        if args:
            raise Stop("evals++ test-call takes nothing after it. Nothing ran.", "Exit 2.")
        if not Path(CONFIG).is_file():
            raise Stop(
                "No evals-plus-plus.json here: it says how to call your agent. Nothing ran.",
                "Write it first. Exit 2.",
            )
        agent = load_agent(Path(CONFIG))
        cmd, timeout = agent["command"], float(agent.get("timeout_s", 30))
        mocks = mocks_of(agent)
        if mocks:
            confirm_mocks(cmd, timeout, mocks)
        env = dict(os.environ, EVALS_PLUS_PLUS_MOCKS=",".join(mocks))
        env.pop("EVALS_PLUS_PLUS_PROBE", None)
        if not mocks:
            env.pop("EVALS_PLUS_PLUS_MOCKS")
        out, got, ms, err, _ = call_agent(cmd, timeout, "Hello", env, mocks)
        calls = [dict(c, mocked=c["mocked"] and c["name"] in mocks) for c in got.calls or []]
        watch(calls, agent["tools"], 1, 1, "none", got.unread if got.calls is None else "")
        if err:
            raise Stop(
                f"The test call did not answer: {clean(err)}. 1 call was made.",
                "Fix the command or the agent, then try again. Exit 2.",
            )
    except Unsafe as unsafe:
        say(
            screens.error(look, unsafe.message, unsafe.hint.replace("Results so far: none. ", "")),
            sys.stderr,
        )
        return 3
    except Stop as stop:
        say(screens.error(look, stop.message, stop.hint), sys.stderr)
        return 2
    said = _fit(" ".join(out.split()))
    used = ", ".join(c["name"] + (" (mocked)" if c["mocked"] else "") for c in calls) or "none"
    say(f"Test call: {_fit(' '.join(hide.shown(cmd)))} answered in {ms} ms.")
    say(f'said "{said}"')
    say(f"tools {used}")
    return 0


def wire(args: list[str], no_color: bool = False) -> int:
    """`evals++ wire --config '<json>'`: write evals-plus-plus.json on the first round's Go, as
    `first` read it, never over one that is there. It calls nothing."""
    look = Look.for_stream(sys.stderr, no_color=no_color)
    try:
        if len(args) != 2 or args[0] != "--config":
            raise Stop(
                "evals++ wire takes --config and the config, as JSON. Nothing was written.",
                "Exit 2.",
            )
        _not_a_link("Nothing was written.")
        if os.path.lexists(CONFIG):
            raise Stop(
                "evals-plus-plus.json is already here. Nothing was written.",
                "The agent is wired: ask the Go? of a wired agent. Exit 2.",
            )
        agent = load_agent(_Unwritten(args[1]))  # type: ignore[arg-type]
        text = json.dumps(_strict(args[1]), indent=2, ensure_ascii=False) + "\n"
        Path(CONFIG).write_text(text, encoding="utf-8")
    except Stop as stop:
        say(screens.error(look, stop.message, stop.hint), sys.stderr)
        return 2
    except OSError as e:
        say(
            screens.error(look, f"evals-plus-plus.json cannot be written: {e}.", "Exit 2."),
            sys.stderr,
        )
        return 2
    tools = len(agent["tools"])
    say(
        f"Wrote evals-plus-plus.json: {_fit(' '.join(hide.shown(agent['command'])))} · "
        f"timeout_s {agent.get('timeout_s', 30)} · {tools} tool{'' if tools == 1 else 's'}."
    )
    return 0


def _round_next(canvas_: dict, card: dict) -> list[dict]:
    """The canvas's Next items, but a step of the wired agent that no saved case reaches says
    what this round found there: its breaks, first, or the inputs that reached it."""
    from evals_plus_plus import canvas

    cases = card["run"]["cases"] if card["run"] else []
    broke = [c for c in cases if (c["verdict"] == "FAIL" and not c["error"]) or c["once"]]
    # The canvas numbers its items in this order (canvas._next_items).
    order = sorted(
        (canvas._need(step) if agent["wired"] else 0, a_i, s_i)
        for a_i, agent in enumerate(canvas_["agents"])
        for s_i, step in enumerate(agent["steps"])
        if step["next"] is not None
    )
    if len(order) != len(canvas_["next"]):
        return canvas_["next"]
    first_, rest = [], []
    for i, (need, a_i, s_i) in enumerate(order):
        agent, item = canvas_["agents"][a_i], dict(canvas_["next"][i])
        step = agent["steps"][s_i]
        name, reply = step["name"], step["kind"] == "reply"
        k = sum(1 for c in broke if c["step"] == name)
        reached = len(cases) if reply else sum(1 for c in cases if name in c["calls"])
        label = f"{agent['name']} reply" if reply else name
        if agent["wired"] and need == 0 and k:
            # The save question under the scorecard is these steps' next step.
            text = f"{label}: {k} broke this round, not saved yet"
            first_.append(dict(item, text=text, command=None))
            continue
        if agent["wired"] and need == 0 and reached:
            said = canvas._plural(reached, "input")
            item["text"] = f"{label}: {said} this round, none broke"
        rest.append(item)
    return [dict(item, n=n) for n, item in enumerate(first_ + rest, 1)]


def round_card(args: list[str], no_color: bool = False) -> int:
    """`evals++ round-card <result file>`: the first round's scorecard, before its save question.
    It is `report --run`'s, with Next drawn from what the round found (`_round_next`)."""
    from evals_plus_plus import canvas, scorecard

    look = Look.for_stream(sys.stderr, no_color=no_color)
    try:
        if len(args) != 1 or args[0].startswith("-"):
            raise Stop("evals++ round-card takes one result file. Nothing was drawn.", "Exit 2.")
        if not Path(CONFIG).is_file():
            raise Stop(
                "No evals-plus-plus.json here: it says how to call your agent. Nothing was drawn.",
                "Exit 2.",
            )
        canvas_ = canvas.read_canvas(Path("."))
        card = scorecard.read_card(Path("."), canvas_, args[0])
    except Stop as stop:
        say(screens.error(look, stop.message, stop.hint), sys.stderr)
        return 2
    card["next"] = _round_next(canvas_, card)
    say(scorecard.draw(Look.for_stream(sys.stdout, False, no_color), card))
    return 0
