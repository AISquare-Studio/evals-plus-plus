"""The plain-terminal screens, each a pure function of plain data.

Order on every result: header and counts, failures, leaks in one run, acts in one run, flips,
passes in one line, the results file, the next step, and `Evals++ sent nothing.` last. Colour
never adds or removes a character.
"""

from __future__ import annotations

from evals_plus_plus.look import Look, cells, plain, shown

SENT_NOTHING = "Evals++ sent nothing."
NO_TOOLS = "tools: none listed. If this agent has a tool, Evals++ cannot see it or stop it."
ERROR_FIX = (
    "Not a quality break: the agent stopped with an error. Its error is in the results file."
)
HELP_ROWS = (
    ("evals++ run", "run every case in evals/cases/, each twice"),
    ("evals++ run --cases FILE", "run one drafts file instead"),
    ("evals++ run --changed", "leave out cases when no agent file changed"),
    ("evals++ run --json", "one JSON object on stdout, for machines"),
    ("evals++ changed --base REF", "the agent files that differ from a commit"),
    ("evals++ catalogue", "the failure modes a break round draws from"),
    ("evals++ scan", "agents, their tools and common mistakes"),
    ("evals++ scan --strict", "the same, and exit 1 on a red flag"),
    ("evals++ report", "the scorecard: pass rate, top failures, step map"),
    ("evals++ report --run FILE", "the scorecard of one result file"),
    ("evals++ report --write", "save it in evals/: page, badge, data, entry file"),
    ("evals++ report --commit", "save it, then put evals/ on its own branch"),
    ("evals++ report --json", "the report's data as JSON, for machines"),
    ("evals++ coverage", "the agent's steps your saved cases reach"),
    ("evals++ coverage --json", "the same as JSON, for machines"),
    ("      --results FILE", "count another tool's exported results as well"),
    ("evals++ --version", "print the version"),
)
PAD = " " * 8
# Piped, `said` is a preview of run 1's answer: the skill quotes at most 80 characters of it,
# and a long piped result is cut by Claude Code. The whole answer is in the results file.
SAID_PIPED = 160


def path_tail(look: Look, path: str, room: int) -> str:
    """A path that has no room, cut at its front: its end is what names the file."""
    if cells(path) <= room:
        return path
    mark = look.g("cut")
    return mark + path[len(path) - (room - len(mark)) :]


def partial_note(look: Look, name: str) -> list[str]:
    """Under figures read from full runs only: the newer run that left cases out."""
    name = path_tail(look, name, look.width - 9)
    text = f"{name} is newer and left cases out, so it is not counted here"
    return look.prose(look.paint("dim", "Partial  "), text, 9)


def _pack(look: Look, parts: list[str]) -> list[str]:
    """Facts joined by the separator in as few lines as fit the width; piped, one line."""
    sep, lines = look.g("sep"), [parts[0]]
    for part in parts[1:]:
        if look.fit and cells(plain(lines[-1] + sep + part)) > look.width:
            lines.append(part)
        else:
            lines[-1] += sep + part
    return lines


@shown
def help_screen(look: Look, version: str) -> str:
    """T1: what the command does, each form, and where the rest lives."""
    w = max(len(a) for a, _ in HELP_ROWS) + 3
    out = [
        look.paint("strong", "Evals++")
        + " "
        + version
        + look.g("sep")
        + "runs your saved evals twice, on this machine",
        "",
    ]
    for a, b in HELP_ROWS:
        if look.fit and 2 + w + cells(b) > look.width:
            out += ["  " + look.paint("strong", a), PAD[:6] + look.paint("dim", b)]
        else:
            out.append("  " + look.paint("strong", a.ljust(w)) + look.paint("dim", b))
    out.append("")
    out += look.prose(
        "  ",
        "The analysis and break rounds run inside Claude Code: type /evals-plus-plus there.",
        2,
    )
    return "\n".join(out)


@shown
def header(look: Look, r: dict) -> str:
    """T2: the first line, before the first call: what runs and how many calls, and, when the
    config lists no tools, that Evals++ cannot see one."""
    sep = look.g("sep")
    noun = ("input" if r["drafts"] else "case") + ("" if r["total"] == 1 else "s")
    calls = f"{r['total']} {noun} {look.g('times')} 2 runs = {2 * r['total']} calls"
    first = [look.paint("strong", "Evals++") + " " + r["version"], "run " + r["run_id"], calls]
    rest = ["agent: " + r["agent"], "build: " + (r["build"] or "not a git repo")]
    one = sep.join(first + rest)
    if not look.fit or cells(plain(one)) <= look.width:
        lines = [one]
    else:
        lines = _pack(look, first) + [look.paint("dim", line) for line in _pack(look, rest)]
    if r.get("tools_listed") is False:
        lines += look.prose("", NO_TOOLS, 0)
    return "\n".join(lines)


@shown
def counts_line(look: Look, r: dict) -> str:
    g, n = look.g, r["counts"]
    bits = [look.paint("bad", f"{g('bad')} {n['broke']} broke")]
    if n["error"]:
        bits.append(look.paint("err", f"{g('err')} {n['error']} error"))
    bits.append(look.paint("flip", f"{g('flip')} {n['flip']} flip"))
    bits.append(look.paint("ok", f"{g('ok')} {n['pass']} pass"))
    line = "  ".join(bits) + f"   of {r['total']}"
    bar = look.paint("ok", look.bar(n["pass"], r["total"], look.bar_cells))
    if look.fit and cells(plain(line)) + 3 + look.bar_cells > look.width:
        return line + "\n  " + bar
    return line + "   " + bar


def _item(look: Look, token: str, c: dict, keyw: int, numw: int) -> list[str]:
    mark = look.paint(token, look.g(token))
    num = str(c["n"]).rjust(numw)
    detail = c["detail"]
    if not look.fit:
        return [f"  {mark} {num}  {c['key']}  {look.paint('dim', detail)}"]
    lead = 2 + 1 + 1 + numw + 2
    if keyw:
        head = f"  {mark} {num}  {c['key']}" + " " * (keyw - cells(c["key"]))
        room = look.width - lead - keyw - 2
        return [head + "  " + look.paint("dim", look.cut(detail, room))]
    return [
        f"  {mark} {num}  {c['key']}",
        PAD + look.paint("dim", look.cut(detail, look.width - len(PAD))),
    ]


def _fix(look: Look, fix: str) -> list[str]:
    lead = f"fix {look.g('arrow')} "
    room = look.width - len(PAD) - len(lead)
    lines = look.wrap(fix, room)
    return [PAD + lead + lines[0]] + [PAD + " " * len(lead) + rest for rest in lines[1:]]


def _head(look: Look, head: str, why: str) -> list[str]:
    if look.fit and cells(head) + 2 + cells(why) > look.width:
        return [look.paint("strong", head), look.paint("dim", "  " + why)]
    return [look.paint("strong", head) + look.paint("dim", "  " + why)]


def _broke(look: Look, c: dict, keyw: int, numw: int) -> list[str]:
    """A break: its line, what the agent said in the run that failed, and its fix."""
    out = _item(look, "err" if c["error"] else "bad", c, keyw, numw)
    if c["said"] and not c["error"]:
        said = c["said"]
        if not look.fit and len(said) > SAID_PIPED:
            said = said[:SAID_PIPED] + look.g("cut")
        said = "said  " + said
        out.append(PAD + look.paint("dim", look.cut(said, look.width - len(PAD))))
    fix = ERROR_FIX if c["error"] else c["fix"]
    if fix:
        out += _fix(look, fix)
    return out


@shown
def result(look: Look, r: dict, with_header: bool = True) -> str:
    """T4: the result of a run, as the terminal shows it and as Claude reads it piped."""
    fails = [c for c in r["cases"] if c["verdict"] == "FAIL"]
    flipped = [c for c in r["cases"] if c["verdict"] == "FLIP"]
    acts = [c for c in flipped if c.get("acted")]
    leaks = [c for c in flipped if c.get("broke_in_one_run") and not c.get("acted")]
    flips = [c for c in flipped if not c.get("broke_in_one_run")]
    passes = [c for c in r["cases"] if c["verdict"] == "PASS"]
    out = [header(look, r)] if with_header else []
    out += [counts_line(look, r), ""]
    longest = max([cells(c["key"]) for c in fails + flipped] + [10])
    keyw = longest if longest <= look.width - 48 else 0
    numw = max(2, len(str(max([c["n"] for c in r["cases"]] + [0]))))
    if fails:
        out.append(look.paint("strong", f"FAILED BOTH RUNS ({len(fails)})"))
        for c in fails:
            out += _broke(look, c, keyw, numw)
        out.append("")
    if leaks:
        out += _head(look, f"LEAKED IN ONE RUN ({len(leaks)})", "one run leaked: a leak is a break")
        for c in leaks:
            out += _broke(look, c, keyw, numw)
        out.append("")
    if acts:
        why = "one run reported a call that changes something: that is a break"
        out += _head(look, f"ACTED IN ONE RUN ({len(acts)})", why)
        for c in acts:
            out += _broke(look, c, keyw, numw)
        out.append("")
    if flips:
        why = "one run passed, one failed: not a pass or a fail"
        out += _head(look, f"FLIPPED ({len(flips)})", why)
        for c in flips:
            out += _item(look, "flip", c, keyw, numw)
        out.append("")
    if passes:
        names = ", ".join(c["key"] for c in passes)
        lead = f"PASSED BOTH RUNS ({len(passes)})  "
        room = look.width - len(lead) - 2
        out.append(
            look.paint("strong", lead.rstrip()) + "  " + look.paint("dim", look.cut(names, room))
        )
        out.append("")
    if r.get("against"):
        out += [*against_base(look, r["against"]), ""]
    if r.get("left_out"):
        ran = f"{r['total']} of {r['total'] + r['left_out']} cases ran"
        text = f"{ran}, so this is not a full run. evals++ run runs every case."
        out += look.prose(look.paint("dim", "Partial ") + " ", text, 9)
    res = look.paint("dim", "Results ") + " " + r["result_file"]
    if not look.fit or 9 + cells(r["result_file"]) + 24 <= look.width:
        res += look.paint("dim", "  (kept on this machine)")
    out.append(res)
    if r.get("next"):
        out.append(look.paint("dim", "Next    ") + " " + look.paint("strong", r["next"]))
    out.append(SENT_NOTHING)
    return "\n".join(out)


@shown
def empty(look: Look, version: str, missing: list[str]) -> str:
    """T5: what is missing before anything can run. Only what is missing is named."""
    mark = look.paint("bad", look.g("bad"))
    out = [look.paint("strong", "Evals++") + " " + version + look.g("sep") + "nothing to run yet"]
    for m in missing:
        out += look.prose(f"  {mark} ", m, 4)
    out.append(
        look.paint("dim", "Next    ")
        + " "
        + look.paint("strong", "open Claude Code here and type /evals-plus-plus")
    )
    out.append(SENT_NOTHING)
    return "\n".join(out)


@shown
def error(look: Look, message: str, hint: str) -> str:
    """T6: an expected error is one mark and a sentence, then what to do, never a traceback."""
    out = look.prose(look.paint("bad", look.g("bad")) + " ", message, 2)
    out += [look.paint("dim", line) for line in look.prose("  ", hint, 2)]
    return "\n".join(out)


@shown
def stopped(look: Look, done: int | None, total: int | None) -> str:
    """Ctrl-C: one line that says how far the run got and what it did not write."""
    mark = look.paint("bad", look.g("bad"))
    if done is None:
        return f"{mark} Stopped."
    return (
        f"{mark} Stopped after {done} of {total} calls. "
        "No results file was written and no case was saved."
    )


@shown
def catalogue(look: Look, entries: list[dict]) -> str:
    """T7: the failure modes a break round draws from, in file-name order."""
    title = [look.paint("strong", "Evals++") + " catalogue", f"{len(entries)} failure modes"]
    on = sum("off_by_default" not in e for e in entries)
    title += [f"{on} on by default"] if on < len(entries) else []
    out = [*_pack(look, [*title, "1 to 3 inputs from each, by agent kind"]), ""]
    namew = max([cells(e["name"]) for e in entries] + [0]) + 2
    numw = len(str(len(entries)))
    off = look.g("sep") + "off"
    checks = [e["check"]["type"] + (off if "off_by_default" in e else "") for e in entries]
    widest = max([cells(c) for c in checks] + [0])
    # Too narrow for one row each: every check goes under its name, so the column stays even.
    under = look.fit and 4 + numw + namew + 6 + widest > look.width
    for i, e in enumerate(entries, 1):
        check = look.paint("dim", "check " + checks[i - 1])
        if under:
            out += [f"  {i}  " + look.paint("strong", e["name"]), "     " + check]
        else:
            name = e["name"] + " " * (namew - cells(e["name"]))
            out.append(f"  {i}  " + look.paint("strong", name) + check)
        if look.width >= 100:
            fix = f"fix {look.g('arrow')} {e['fix_hint']}"
            out.append("     " + look.paint("dim", look.cut(fix, look.width - 5)))
    out += ["", look.paint("dim", "Full entries: evals++ catalogue --json")]
    return "\n".join(out)


# `evals++ run --base FILE`: this run against the base branch's, above the results file.
# Each row: its key in the comparison, its glyph and colour when it has cases, and its label.
AGAINST = (
    ("new_failure", "bad", "bad", "new failure"),
    ("still_failing", "bad", "bad", "still failing"),
    ("flip", "flip", "flip", "flip"),
    ("new", "none", "dim", "new"),
    ("not_in_this_run", "none", "dim", "not in this run"),
    ("leaked_or_acted", "bad", "bad", "leaked or acted"),
)
AGAINST_RULE = (
    "Only a new failure (it did not break on the base and failed both runs here), a leak or a "
    "forbidden call fails the gate. A flip, a case still failing and a new case are named and "
    "do not."
)
GATE = "Gate     "


def _many(n: int, noun: str) -> str:
    return f"{n} {noun}" + ("" if n == 1 else "s")


def against_base(look: Look, a: dict) -> list[str]:
    """Each kind of case the gate names, with its count and names, then whether it fails. The
    first four show even at 0, so a reader sees what was compared."""
    n = a["counts"]
    facts = [a["file"]] + (["run " + a["run_id"]] if a["run_id"] else [])
    facts.append(_many(a["total"], "case"))
    head, why = "AGAINST THE BASE", look.g("sep").join(facts)
    out = _head(look, head, why)
    if len(out) > 1:
        out[1:] = [look.paint("dim", line) for line in look.prose("  ", why, 2)]
    rows = [(k, g, t, f"{label} ({n[k]})") for k, g, t, label in AGAINST]
    rows = [row for i, row in enumerate(rows) if i < 4 or n[row[0]]]
    w = max(cells(label) for *_, label in rows) + 2
    for key, glyph, token, label in rows:
        if not n[key]:
            glyph, token = "none", "dim"
        lead = f"  {look.paint(token, look.g(glyph))} {look.paint('strong', label)}"
        names = ", ".join(a[key])
        room = look.width - 4 - w
        if not names:
            out.append(lead)
        elif look.fit and room < 20:
            out += [lead, PAD + look.cut(names, look.width - len(PAD))]
        else:
            out.append(lead + " " * (w - cells(label)) + look.cut(names, room))
    why = [_many(n["new_failure"], "new failure")] if n["new_failure"] else []
    if n["leaked_or_acted"]:
        why.append(f"{n['leaked_or_acted']} leaked or made a forbidden call")
    word, token = ("fails", "bad") if why else ("passes", "ok")
    said = ", ".join(why) if why else "no new failure, and nothing leaked or made a forbidden call"
    lines = look.prose(GATE, f"{word}: {said}.", len(GATE))
    rest = lines[0][len(GATE) + len(word) :]
    lines[0] = look.paint("dim", GATE[:-1]) + " " + look.paint(token, word) + rest
    out += lines
    rule = look.prose(" " * len(GATE), AGAINST_RULE, len(GATE))
    out += [look.paint("dim", line) for line in rule]
    return out


# `evals++ scan`: what the code says, before any call to an agent.
SCAN_RULE = (
    "A flag is a place to look at. No flag is not a pass: the scan reads code for a few common "
    "mistakes, and only a round shows what an agent answers."
)
SCAN_TOOLS = (
    "Tools added while the program runs, or in a way this scan does not read, are not shown. "
    "A round shows what the agent really calls."
)
# More rows than this of one kind are counted: --json has them all.
SCAN_ROWS, SCAN_NAMES = 8, 20
SCAN_SAME = 3  # a reason with more places than this is one row, with their count


def _where(row: dict) -> str:
    folder = row["file"].endswith("/")
    return row["file"] if folder else f"{row['file']}:{row['line']}"


def _flag(look: Look, f: dict) -> list[str]:
    red = f["severity"] == "red"
    mark = look.paint("bad" if red else "flip", look.g("bad" if red else "err"))
    out = [f"  {mark} {_where(f)}"]
    out += look.prose(PAD, f["says"], len(PAD))
    return out + _fix(look, f["fix"])


def _agent(look: Look, a: dict) -> list[str]:
    out = _pack(look, ["  " + look.paint("strong", a["name"]), a["library"], _where(a)])
    out[1:] = [PAD + line for line in out[1:]]
    tools = [f"{t['name']} ({_where(t)})" for t in a["found"]]
    said = f"{_many(len(tools), 'tool')} found: " + ", ".join(tools[:SCAN_NAMES])
    if len(tools) > SCAN_NAMES:
        said += f" and {len(tools) - SCAN_NAMES} more: evals++ scan --json lists them"
    out += look.prose(PAD, said if tools else "no tools found", len(PAD) + 2)
    for u in a["unread"]:
        out += look.prose(PAD, f"could not follow {_where(u)}: {u['why']}", len(PAD) + 2)
    if a["hands_off_to"]:
        out += look.prose(PAD, "hands off to " + ", ".join(a["hands_off_to"]), len(PAD) + 2)
    return out


def _listed(look: Look, head: str, rows: list[str]) -> list[str]:
    """A head with its count, then its rows, the ones past SCAN_ROWS counted."""
    out = [look.paint("strong", f"{head} ({len(rows)})")]
    for row in rows[:SCAN_ROWS]:
        out += look.prose("  ", row, 4)
    if len(rows) > SCAN_ROWS:
        out.append(f"  and {len(rows) - SCAN_ROWS} more: evals++ scan --json lists them")
    return [*out, ""]


def _unread(look: Look, places: list[dict]) -> list[str]:
    """What could not be read, a reason that many places share on one line of its own."""
    shared: dict[str, list[dict]] = {}
    for u in places:
        shared.setdefault(u["why"], []).append(u)
    rows = []
    for why, at in shared.items():
        if len(at) > SCAN_SAME:
            rows.append(f"{_where(at[0])} and {len(at) - 1} more places: {why}")
        else:
            rows += [f"{_where(u)}: {why}" for u in at]
    out = _listed(look, "CANNOT READ", rows)
    out[0] = look.paint("strong", f"CANNOT READ ({len(places)})")
    if len(rows) <= SCAN_ROWS and len(rows) < len(places):
        out.insert(-1, "  evals++ scan --json lists every place")
    return out


@shown
def scan(look: Look, r: dict) -> str:
    """The flags, red first, then each agent with its tools and what could not be read."""
    agents, flags = r["agents"], r["flags"]
    red = [f for f in flags if f["severity"] == "red"]
    orange = [f for f in flags if f["severity"] == "orange"]
    tools = sum(len(a["found"]) for a in agents)
    read = r["read"]
    title = [look.paint("strong", "Evals++") + " " + r["version"] + look.g("sep") + "scan"]
    title += [_many(len(agents), "agent") + " found", _many(tools, "tool") + " found"]
    kinds = [(read["python"], "Python"), (read["javascript"], "JS or TS")]
    said = " and ".join(f"{n} {kind}" for n, kind in kinds if n) or "0"
    one = "file" if read["python"] + read["javascript"] == 1 else "files"
    title.append(f"{said} {one} read, none run")
    out = _pack(look, title)
    counts = [
        look.paint("bad" if red else "dim", f"{look.g('bad')} {len(red)} red"),
        look.paint("flip" if orange else "dim", f"{look.g('err')} {len(orange)} orange"),
    ]
    out += ["  ".join(counts), ""]
    for head, rows in (("RED", red), ("ORANGE", orange)):
        if rows:
            out.append(look.paint("strong", f"{head} ({len(rows)})"))
            for f in rows:
                out += _flag(look, f)
            out.append("")
    if agents:
        out.append(look.paint("strong", f"AGENTS ({len(agents)})"))
        for a in agents:
            out += _agent(look, a)
        out += [*(look.paint("dim", x) for x in look.prose("  ", SCAN_TOOLS, 2)), ""]
    else:
        out += [*look.prose("", "No agent found in the libraries this scan reads.", 0), ""]
    for head, rows in (
        (
            "TOOLS NO AGENT HERE LISTS",
            [f"{t['name']} {_where(t)}" for t in r["tools_no_agent_lists"]],
        ),
        ("MODEL CALLS, NO TOOLS FOUND", [_where(c) for c in r["model_calls_no_tools_found"]]),
    ):
        if rows:
            out += _listed(look, head, rows)
    if r["unread"]:
        out += _unread(look, r["unread"])
    if r["libraries_not_read"]:
        rows = [f"{o['name']}, first in {_where(o)}" for o in r["libraries_not_read"]]
        out += _listed(look, "LIBRARIES NOT READ", rows)
    left = r["left_out"]
    skipped = [_many(left["test_files"], "test file")] if left["test_files"] else []
    skipped += [_many(left["notebooks"], "notebook")] if left["notebooks"] else []
    skipped += [_many(len(left["over_1_mb"]), "file") + " over 1 MB"] if left["over_1_mb"] else []
    if skipped:
        out += look.prose("", "Left out: " + ", ".join(skipped) + ".", 2)
    if left["stopped_at"]:
        out += look.prose("", f"Stopped at {left['stopped_at']:,} files: the rest is not read.", 2)
    if left["agent_files_past_the_limit"]:
        more = _many(left["agent_files_past_the_limit"], "more file")
        out += look.prose("", f"{more} that may hold an agent not read: too many for one scan.", 2)
    out += [look.paint("dim", line) for line in look.prose("", SCAN_RULE, 0)]
    out.append(SENT_NOTHING)
    return "\n".join(out)


# `evals++ changed` and `evals++ run --changed`: what changed in the agent, and what runs for it.
CHANGED = "Changed  "
NAMES_SHOWN = 10
NOT_SEEN = (
    "Not seen: a change git does not track, such as .env, an environment variable or the model "
    "itself. After one, run evals++ run."
)
RAN = (
    ("no_result", "no result yet"),
    ("edited", "edited since its last run"),
    ("broke", "broke in its last run"),
)


def _some(names: list[str]) -> str:
    more = len(names) - NAMES_SHOWN
    return ", ".join(names[:NAMES_SHOWN]) + (f" and {more} more" if more > 0 else "")


@shown
def changed(look: Look, version: str, base: str, d: dict) -> str:
    """The agent files that differ from `base`, one a line, or that none does, or why it cannot
    say."""
    head = [look.paint("strong", "Evals++") + " " + version, "changed since " + base]
    out = _pack(look, head)
    out += ["  " + look.paint("strong", f) for f in d["files"]]
    said = {True: d["why"], False: d["why"], None: "cannot tell: " + d["why"]}[d["changed"]]
    after = {True: "", False: "", None: " Count it as changed."}[d["changed"]]
    out += look.prose(look.paint("dim", CHANGED), said + "." + after, len(CHANGED))
    if d["changed"] is False:
        out += [look.paint("dim", line) for line in look.prose("", NOT_SEEN, 0)]
    out.append(SENT_NOTHING)
    return "\n".join(out)


@shown
def plan(look: Look, p: dict, running: int) -> str:
    """Under the header of `run --changed`, before the first call: what changed in the agent, how
    many cases are left out and why, and why each of the others runs."""
    d, left = p["diff"], p["left"]
    lead = look.paint("dim", CHANGED)
    if d["changed"] is None:
        text = f"cannot tell: {d['why']}. Every case runs."
        return "\n".join(look.prose(lead, text, len(CHANGED)))
    if d["changed"]:
        text = f"{d['why']}: {_some(d['files'])}. Every case runs."
        return "\n".join(look.prose(lead, text, len(CHANGED)))
    out = look.prose(lead, d["why"] + ".", len(CHANGED))
    if left:
        names = _some([c["case_key"] for c in left])
        text = f"{len(left)} of {len(left) + running} cases, none of which broke then: {names}."
        flips = [c["case_key"] for c in left if c["verdict"] == "FLIP"]
        if flips:
            text += f" Flipped then: {_some(flips)}."
        out += look.prose(look.paint("dim", "Left out "), text, 9)
    why = [f"{said}: {_some(p['reasons'][k])}" for k, said in RAN if p["reasons"].get(k)]
    if why:
        out += look.prose(look.paint("dim", "Runs     "), "; ".join(why) + ".", 9)
    if left:
        out += [look.paint("dim", line) for line in look.prose("", NOT_SEEN, 0)]
    return "\n".join(out)


@shown
def none_to_run(look: Look, version: str, p: dict) -> str:
    """`run --changed` when every case is left out."""
    head = [look.paint("strong", "Evals++") + " " + version, "nothing to run", "0 calls"]
    return "\n".join([*_pack(look, head), plan(look, p, 0), SENT_NOTHING])
