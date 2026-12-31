"""The scorecard `evals++ report` prints: the pass rate as passed both runs and at least once,
the eval coverage of the saved cases, the top failures with the step that broke and their failure
mode's fix hint, the step map, then what regressed since the run before, the untested steps and
the flips.

It shows inputs and answers, cut to fit, so it is only ever printed, never written to a file:
the files in evals/ come from the canvas, which holds none.
"""

from __future__ import annotations

from pathlib import Path

from evals_plus_plus import __version__ as VERSION
from evals_plus_plus import canvas, coverage, rounds, screens, theme
from evals_plus_plus.engine import (
    LEAK_CHECKS,
    REPEATS,
    Stop,
    _strict,
    fix_for,
    id_order,
    load_agent,
    load_cases,
    load_catalogue,
)
from evals_plus_plus.look import Look, cells, shown

TOP = 3
# Piped is Claude's reply, which must fit 80 with the gutter Claude Code puts before every line
# of a reply; a terminal may widen it up to 120.
PIPED_WIDTH, MAX_WIDTH, GUTTER = 80, 120, 2
LABEL = 7
# Fewer cells than this left for a mode's name in a title, and the title is the case name.
MODE_ROOM = 8
TOOL_CHECKS = ("tool_called", "tool_called_with", "tool_not_called")
NOT_A_RESULT = "Name a result file from .evals-plus-plus/runs/. Exit 2."


def _load(path: Path) -> dict | None:
    """A result file as Evals++ wrote it; None for anything else."""
    try:
        data = _strict(path.read_bytes())
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("results"), list):
        return None
    return data


def _run_id(data: dict, path: Path) -> str:
    rid = data.get("run_id")
    return rid if isinstance(rid, str) and rid else path.stem


def _made(run_id: str, path: Path) -> tuple[str, str]:
    """What orders result files by when they were made."""
    return id_order(run_id), path.name


def _rows(data: dict) -> dict[str, dict[int, dict]]:
    """Each case's rows by repeat, for the cases with every repeat."""
    by: dict[str, dict[int, dict]] = {}
    for row in data["results"]:
        if not isinstance(row, dict) or not isinstance(row.get("case_key"), str):
            continue
        repeat = row.get("repeat")
        whole = isinstance(row.get("passed"), bool) and isinstance(row.get("checks"), list)
        if isinstance(repeat, int) and not isinstance(repeat, bool) and whole:
            by.setdefault(row["case_key"], {})[repeat] = row
    return {k: v for k, v in by.items() if all(r in v for r in range(REPEATS))}


def _verdict(runs: list[dict]) -> str:
    both = [r["passed"] for r in runs]
    return "PASS" if all(both) else "FAIL" if not any(both) else "FLIP"


def is_partial(data: dict) -> bool:
    """The run left cases out (`evals++ run --changed`), so it is no picture of the agent."""
    return data.get("partial") not in (None, False)


def result_files(folder: Path) -> list[tuple[str, Path, dict]]:
    """Every result file, newest first by run id, partial runs too."""
    runs_dir = folder / ".evals-plus-plus" / "runs"
    found = []
    for path in sorted(runs_dir.glob("*.json")) if runs_dir.is_dir() else []:
        data = _load(path)
        if data is not None:
            found.append((_run_id(data, path), path, data))
    found.sort(key=lambda t: _made(t[0], t[1]), reverse=True)
    return found


def _saved(folder: Path) -> dict[str, tuple]:
    """Each saved case by key: the hashes a result row may name it by, the case, its number."""
    case_dir = folder / "evals" / "cases"
    return rounds.hashed(load_cases(case_dir) if case_dir.is_dir() else [])


def _counted(files: list, saved: dict) -> list:
    """`result_files`, each with the rows that count for a saved case (`rounds.count`)."""
    return [(run_id, path, rounds.count(data, saved)) for run_id, path, data in files]


def _pictures(files: list) -> list[list]:
    """`_counted` files, newest first, as `rounds.whole` puts the full ones together."""
    full = [f for f in files if _rows(f[2]) and not is_partial(f[2])]
    return rounds.whole(full, lambda f: rounds.of_round(f[2]))


def _named_by(picture: list) -> tuple[str, Path, dict]:
    return rounds.named_by(picture, lambda f: rounds.of_round(f[2]))


def _latest(folder: Path, files: list, saved: dict) -> tuple[list, str | None]:
    """The newest full run of a saved case among `_counted` files, which are newest first, with the
    rounds after it, and the newest partial run when it is newer than that run: no figure counts
    that one, so a screen names it."""
    ran = [f for f in files if _rows(f[2]).keys() & saved.keys()]
    now = next(iter(_pictures(ran)), [])
    partial = next((f for f in ran if is_partial(f[2])), None)
    newer = partial and (not now or _made(*partial[:2]) > _made(*_named_by(now)[:2]))
    return now, partial[1].relative_to(folder).as_posix() if newer else None


def newer_partial(folder: Path) -> str | None:
    """The partial run that is newer than the last full run of the saved cases, if there is one."""
    saved = _saved(folder)
    return _latest(folder, _counted(result_files(folder), saved), saved)[1]


def _entry(entries: list[dict], case: dict, failed: list[str]) -> dict | None:
    """The case's catalogue entry; else the one entry a failed check's type can be."""
    hint = fix_for(case, failed, entries)
    named = [e for e in entries if e["key"] == case.get("catalogue_entry")]
    if named:
        return named[0]
    same = [e for e in entries if e["fix_hint"] == hint] if hint else []
    return same[0] if len(same) == 1 else None


def _failed(runs: list[dict], error: bool) -> list[tuple[int, dict, list[int]]]:
    """Each failing check by place: its first failing row's check and the repeats it failed in.
    The agent's own error counts only when it is the whole story."""
    out = []
    for i in range(len(runs[0]["checks"])):
        if i == 0 and not error:
            continue
        where = [r for r, run in enumerate(runs) if not run["checks"][i]["passed"]]
        if where:
            out.append((i, runs[where[0]]["checks"][i], where))
    return out


def _where(repeats: list[int]) -> str:
    return "both runs" if len(repeats) == REPEATS else f"run {repeats[0] + 1}"


def _tool_of(check: dict) -> str | None:
    value = check.get("value")
    if check["type"] == "tool_called_with":
        value = value.get("name") if isinstance(value, dict) else None
    return value if check["type"] in TOOL_CHECKS and isinstance(value, str) else None


def _broke(checks: list[tuple[int, dict, list[int]]]) -> str:
    """What broke, run by run, as the skill's own break blocks say it: `both runs · <seen>`."""
    parts = []
    for _, c, where in checks:
        if c["type"] == "tool_called":
            seen = f"{c['value']} called 0 times"
        elif c["type"] in ("tool_not_called", "tool_called_with"):
            seen = c["seen"]
        elif c["type"] == "agent_ran":
            seen = f"the agent stopped with an error: {c['seen']}"
        else:
            seen = f"{c['type']}: {c['seen']}"
        parts.append(f"{_where(where)} · {seen}")
    return "; ".join(parts)


def _said(run: dict) -> str:
    text = run.get("output")
    return " ".join(text.split()) if isinstance(text, str) else ""


def _case(
    key: str, runs: list[dict], info: dict, once: bool, tools: dict, entries: list[dict]
) -> dict:
    verdict = _verdict(runs)
    # As the engine counts it: an error only when neither run answered, nor ran out of time.
    answered = [
        r["checks"][0]["passed"]
        or any(c["type"] == "max_ms" and not c["passed"] for c in r["checks"][1:])
        for r in runs
    ]
    error = verdict == "FAIL" and not once and not any(answered)
    checks = _failed(runs, error) if verdict != "PASS" else []
    types = [c["type"] for _, c, _ in checks]
    entry = _entry(entries, info, types)
    step = next((t for t in map(_tool_of, (c for _, c, _ in checks)) if t in tools), "reply")
    changing = {t for t, e in tools.items() if e.get("changes")}
    harm = once or any(
        c["type"] in LEAK_CHECKS or (c["type"] == "tool_not_called" and c.get("value") in changing)
        for _, c, _ in checks
    )
    failing = next((r for r in runs if not r["passed"]), runs[0])
    return {
        "key": key,
        "n": info["n"],
        "verdict": verdict,
        "once": once,
        "error": error,
        "harm": harm,
        "input": info.get("input"),
        "mode": entry["name"] if entry else None,
        "fix": entry["fix_hint"] if entry else None,
        "step": step,
        "broke": _broke(checks),
        "said": _said(failing),
        "calls": [c.get("name") for r in runs for c in (r.get("tool_calls") or [])],
    }


def _infos(data: dict, rows: dict, saved: dict) -> dict[str, dict]:
    """Each case's number, input and catalogue entry: from the result file when it kept them,
    else from the saved case it ran, when that file is unchanged."""
    kept = data.get("inputs") if isinstance(data.get("inputs"), dict) else {}
    out = {}
    for i, key in enumerate(sorted(rows), 1):
        info = kept.get(key) if isinstance(kept.get(key), dict) else None
        if info is not None and isinstance(info.get("input"), str):
            n = info.get("n") if isinstance(info.get("n"), int) else i
            out[key] = {"n": n, "input": info["input"]}
            out[key]["catalogue_entry"] = info.get("catalogue_entry")
            continue
        sha = rows[key][0].get("case_sha256")
        hashes, case, number = saved.get(key, (set(), None, i))
        if case is not None and sha in hashes and isinstance(case.get("input"), str):
            out[key] = {"n": number, "input": case["input"]}
            out[key]["catalogue_entry"] = case.get("catalogue_entry")
        else:
            out[key] = {"n": number, "input": None, "catalogue_entry": None}
    return out


def read_card(folder: Path, canvas_: dict, run_file: str | None = None) -> dict:
    """The scorecard's data: the newest run of the saved cases, cut to them, with what the rounds
    after it say of the ones they ran, or `run_file` whole. Raises Stop on a `run_file` that is not
    a result file."""
    agent_cfg = load_agent(folder / "evals-plus-plus.json", program=False)
    tools = agent_cfg["tools"]
    saved = _saved(folder)
    every = _counted(result_files(folder), saved)
    wired = next(a for a in canvas_["agents"] if a["wired"])
    card = {
        "version": VERSION,
        "agent": wired["name"],
        "build": canvas_["build"],
        "tools": tools,
        "saved": len(saved),
        "next": canvas_["next"],
        "coverage": canvas_["coverage"],
        "run": None,
        "newer_partial": None,
    }
    if run_file is not None:
        path = Path(run_file)
        data = _load(path) if path.is_file() else None
        if data is None:
            raise Stop(
                f"{run_file} is not a result file Evals++ wrote. Nothing was drawn.", NOT_A_RESULT
            )
        rid = _run_id(data, path)
        shown_as = run_file
        now = [(rid, path, data)]
        # What a draft did says nothing of a saved case that only has its name.
        same = _rows(rounds.count(data, saved)).keys()
        drafts = data.get(rounds.KEY)
        drafts = drafts if isinstance(drafts, bool) else not _rows(data).keys() <= saved.keys()
    else:
        now, card["newer_partial"] = _latest(folder, every, saved)
        if not now:
            return card
        rid, path, data = _named_by(now)
        shown_as = path.relative_to(folder).as_posix()
        same, drafts = saved.keys(), False
    rows: dict[str, dict[int, dict]] = {}
    cases, others, builds, entries = [], [], set(), load_catalogue()
    for run_id, _, d in now:
        mine = {k: v for k, v in _rows(d).items() if k not in rows}
        if run_file is None:
            mine = {k: v for k, v in mine.items() if k in saved}
        if not mine:
            continue
        rows.update(mine)
        once = d.get("broke_in_one_run")
        once = set(once) if isinstance(once, list) else set()
        infos = _infos(d, mine, saved)
        for k in mine:
            info = infos[k] if len(now) == 1 else {**infos[k], "n": saved[k][2]}
            pair = [mine[k][r] for r in range(REPEATS)]
            cases.append(_case(k, pair, info, k in once, tools, entries))
        builds.add(d.get("build") if isinstance(d.get("build"), str) else None)
        if run_id != rid:
            others.append({"run_id": run_id, "cases": len(mine)})
    keys = sorted(rows)
    cases.sort(key=lambda c: (c["n"], c["key"]))
    first = min(_made(r, p) for r, p, _ in now)
    older = _pictures([f for f in every if _made(f[0], f[1]) < first])
    before = next((p for p in older if _over(p).keys() & rows.keys() & same), None)
    card["run"] = {
        "run_id": rid,
        "file": shown_as,
        "build": data.get("build") if isinstance(data.get("build"), str) else None,
        "one_build": len(builds) < 2,
        "drafts": drafts,
        "partial": is_partial(data),
        "cases": cases,
        "rows": {k: [rows[k][r] for r in range(REPEATS)] for k in keys},
        "calls": REPEATS * len(cases),
        # The rounds after it whose results are among these, each with how many.
        "rounds": others,
        "regressed": before and _regressed(before, sorted(rows.keys() & same), rows),
    }
    return card


def _over(picture: list) -> dict[str, dict[int, dict]]:
    """Each case's rows in a picture, from the newest of its files that ran the case."""
    rows: dict[str, dict[int, dict]] = {}
    for _, _, data in picture:
        rows = {**_rows(data), **rows}
    return rows


def _regressed(before: list, keys: list[str], rows: dict) -> dict:
    old, (_, _, data) = _over(before), _named_by(before)
    went = sorted(
        k
        for k in keys
        if k in old
        and _verdict([old[k][r] for r in range(REPEATS)]) == "PASS"
        and _verdict([rows[k][r] for r in range(REPEATS)]) != "PASS"
    )
    return {"run_id": data.get("run_id"), "build": data.get("build"), "cases": went}


# ----- the drawing --------------------------------------------------------------------------


def _counts(cases: list[dict]) -> dict:
    v = [c["verdict"] for c in cases]
    return {"n": len(v), "pass": v.count("PASS"), "flip": v.count("FLIP"), "fail": v.count("FAIL")}


def _rate(look: Look, n: dict) -> list[str]:
    """The pass rate, with at least once beside it when there is room, then the bar."""
    pct = n["pass"] * 100 // n["n"]
    head = f"{n['pass']} of {n['n']} passed both runs ({pct}%)"
    once = f"{n['pass'] + n['flip']} at least once"
    tail = [f"{n['flip']} flipped", f"{n['fail']} failed both"]
    sep = look.g("sep")
    line = sep.join([head, once, *tail])
    if cells(line) > look.width:
        line = sep.join([head, *tail])
    if cells(line) > look.width:
        line = head
    w = look.width - 18
    full = round(n["pass"] / n["n"] * w)
    half = round((n["pass"] + n["flip"]) / n["n"] * w) - full
    bar = (
        look.paint("ok", look.g("fill") * full)
        + look.paint("flip", look.g("half") * half)
        + look.paint("bad", look.g("track") * (w - full - half))
    )
    legend = (
        f"{look.g('fill')} passed both  {look.g('half')} flipped  {look.g('track')} failed both"
    )
    if cells(legend) > look.width:
        legend = f"{look.g('fill')} passed  {look.g('half')} flipped  {look.g('track')} failed"
    return [look.paint("strong", line), bar, look.paint("dim", legend)]


def _quote(text: str) -> str:
    return f'"{text}"'


def _row(look: Look, label: str, text: str, room: int, token: str | None = None) -> str:
    v = look.g("box_v")
    text = canvas._fit(look, text, room)
    pad = " " * (room - cells(text))
    lead = look.paint("dim", label.ljust(LABEL - 1)) + " "
    return f"  {v} {lead}{look.paint(token, text) if token else text}{pad} {v}"


def _middle(look: Look, text: str, room: int) -> str:
    """Text cut to `room` cells from its middle, so its end (a case's -01, -02) stays."""
    if cells(text) <= room:
        return text
    keep = max(room - cells(look.g("cut")), 0)
    front, back = "", ""
    for ch in text:
        if cells(front + ch) > keep - keep // 2:
            break
        front += ch
    for ch in reversed(text):
        if cells(ch + back) > keep // 2:
            break
        back = ch + back
    return front + look.g("cut") + back


def _title(look: Look, c: dict, room: int) -> str:
    """A failure's title in `room` cells. The case name stays whole, so failures of one mode
    never read the same: the mode's name is cut first, then the case name from its middle."""
    key, sep = c["key"], look.g("sep")
    if c["mode"] is not None:
        left = room - cells(sep) - cells(key)
        if left >= MODE_ROOM:
            return canvas._fit(look, c["mode"], left) + sep + key
    return _middle(look, key, room)


def _failure(look: Look, i: int, c: dict) -> list[str]:
    """One failure: a title line, then a box with its input, what broke, what it said when there
    is room, and its failure mode's fix hint."""
    bw = look.width - 4
    room = bw - 4 - LABEL
    step = f"step: {c['step']}"
    lead = f"  {i}  "
    title = _title(look, c, bw + 2 - len(lead) - 2 - cells(step))
    gap = " " * (bw + 2 - len(lead) - cells(title) - cells(step))
    out = [lead + look.paint("strong", title) + gap + look.paint("dim", step)]
    h = look.g("box_h")
    out.append("  " + look.g("box_tl") + h * (bw - 2) + look.g("box_tr"))
    said = _quote(c["input"]) if c["input"] is not None else "not kept for this run"
    out.append(_row(look, "input", said, room))
    broke = c["broke"]
    if c["once"]:
        broke = "one run is enough to break: " + broke
    out.append(_row(look, "broke", broke, room, "bad"))
    if c["said"] and (look.width >= 100 or c["step"] == "reply"):
        out.append(_row(look, "said", _quote(c["said"]), room))
    if c["fix"]:
        arrow = look.g("arrow") + " "
        lines = look.wrap(c["fix"], room - cells(arrow))
        out.append(_row(look, "fix", arrow + lines[0], room))
        out += [_row(look, "", " " * cells(arrow) + more, room) for more in lines[1:]]
    out.append("  " + look.g("box_bl") + h * (bw - 2) + look.g("box_br"))
    return out


def _failures(look: Look, cases: list[dict]) -> list[str]:
    broke = [c for c in cases if (c["verdict"] == "FAIL" and not c["error"]) or c["once"]]
    if not broke:
        return [look.paint("strong", "Nothing broke: no case failed both runs.")]
    broke.sort(key=lambda c: (not c["harm"], c["n"], c["key"]))
    top = broke[:TOP]
    head = f"Top {len(top)} failures" if len(top) > 1 else "Top failure"
    if len(broke) > TOP:
        head += f", of {len(broke)}"
    out = [look.paint("strong", head)]
    for i, c in enumerate(top, 1):
        out += _failure(look, i, c)
    if len(broke) > TOP:
        rest = ", ".join(c["key"] for c in broke[TOP:])
        out += look.prose("  ", f"And {len(broke) - TOP} more: {rest}.", 2)
    return out


def _mode(tool: dict) -> str:
    if "mock" in tool:
        return "mocked"
    return "real, reads only" if tool.get("changes") is False else "real"


def _boxes(look: Look, card: dict) -> list[dict]:
    """The step map's boxes: the reply, then each listed tool, each with what broke at it."""
    run = card["run"]
    cases = run["cases"] if run else []
    broke = [c for c in cases if (c["verdict"] == "FAIL" and not c["error"]) or c["once"]]
    bad, ok = look.g("bad"), look.g("ok")

    def status(name: str, reached: int) -> list:
        k = sum(1 for c in broke if c["step"] == name)
        if not run:
            return [("not run yet", "dim")]
        if k and not reached:
            return [(f"{bad} {k} never called", "bad")]
        if k:
            return [(f"{bad} {k} broke here", "bad")]
        return [(f"{ok} none broke", "ok")] if reached else [("never called", "dim")]

    n = len(cases) if run else card["saved"]
    noun = "input" if run and run["drafts"] else "case"
    reply = {
        "lines": [
            [(card["agent"], "strong")],
            [("reply", "dim")],
            status("reply", n),
            [(canvas._plural(n, noun) if n else "no case yet", "dim")],
        ],
        "dashed": not n,
    }
    boxes = [reply]
    for name, tool in card["tools"].items():
        reached = sum(1 for c in cases if name in c["calls"])
        boxes.append(
            {
                "lines": [
                    [(name, "strong")],
                    [(_mode(tool), "dim")],
                    status(name, reached),
                    [(canvas._plural(reached, "case") if reached else "no case reaches it", "dim")],
                ],
                "dashed": not reached,
            }
        )
    return boxes


def _labelled(look: Look, label: str, text: str) -> list[str]:
    lead = "  " + label.ljust(11)
    return look.prose(look.paint("dim", lead), text, len(lead))


def _notes(look: Look, card: dict) -> list[str]:
    """Which results are a round's, what regressed since the run before, the untested steps, the
    flips and the errors."""
    run = card["run"]
    out = []
    if run["rounds"]:
        n = sum(r["cases"] for r in run["rounds"])
        names = ", ".join(r["run_id"] for r in run["rounds"])
        noun = "round" if len(run["rounds"]) == 1 else "rounds"
        text = f"{n} of these {len(run['cases'])} results are from the {noun} of drafts {names}"
        out += _labelled(look, "rounds", text)
    went = run["regressed"]
    if went is not None:
        if went["cases"]:
            names = ", ".join(went["cases"])
            text = f"{names}: passed both runs in run {went['run_id']}, not now"
        else:
            text = f"none since run {went['run_id']}"
        out += _labelled(look, "regressed", text)
    called = {name for c in run["cases"] for name in c["calls"]}
    untested = [t for t in card["tools"] if t not in called]
    if untested:
        text = f"{', '.join(untested)}: called 0 times in {run['calls']} runs"
        out += _labelled(look, "untested", text)
    flips = [c["key"] for c in run["cases"] if c["verdict"] == "FLIP" and not c["once"]]
    if flips:
        text = f"{len(flips)}, not saved, one run passed: " + ", ".join(flips)
        out += _labelled(look, "flipped", text)
    errors = [c["key"] for c in run["cases"] if c["error"]]
    if errors:
        text = f"{len(errors)}, not breaks, the agent stopped in both runs: " + ", ".join(errors)
        out += _labelled(look, "errors", text)
    return out


@shown
def draw(look: Look, card: dict) -> str:
    """The scorecard as text: piped, for Claude's reply, 80 columns less its gutter; in a
    terminal, its width up to 120. Boxes never grow: text in them is cut to fit, and the result
    file keeps it whole."""
    width = min(look.width, MAX_WIDTH) if look.fit else PIPED_WIDTH - GUTTER
    look = Look(look.colour, look.glyphs is theme.ASCII, True, width)
    run = card["run"]
    head = [look.paint("strong", "Evals++") + " " + card["version"], "scorecard", card["agent"]]
    if run:
        noun = "inputs" if run["drafts"] else "cases"
        head.append(f"{len(run['cases'])} {noun}, each run twice")
        if run["partial"]:
            head.append("a partial run")
    out = screens._pack(look, head)
    build = card["build"] if not run else run["build"]
    where = [f"run {run['run_id']}"] if run else []
    where.append(f"build {build}" if build else "no git commit")
    out += [look.paint("dim", line) for line in screens._pack(look, where)]
    out.append("")
    figure = [coverage.line(look, card["coverage"]), *coverage.age_lines(look, card["coverage"])]
    if run is None or not run["cases"]:
        said = f"not run yet: {canvas._plural(card['saved'], 'saved case')}"
        out += look.prose("  ", said if card["saved"] else "no saved cases yet", 2)
        out += figure
    else:
        out += _rate(look, _counts(run["cases"]))
        out += figure
        out += ["", *_failures(look, run["cases"])]
    out += ["", look.paint("strong", "Where it broke")]
    out.append("  " + look.paint("dim", f"{look.g('bad')} n: cases that broke at that step"))
    out += canvas.diagram(look, _boxes(look, card), width)
    if run and run["cases"]:
        notes = _notes(look, card)
        out += ["", *notes] if notes else []
    out += ["", *canvas.next_lines(look, card["next"]), ""]
    if card["newer_partial"]:
        out += screens.partial_note(look, card["newer_partial"])
    if run:
        file = screens.path_tail(look, run["file"], width - 9)
        res = look.paint("dim", "Results  ") + file
        if cells(f"Results  {file}  (kept on this machine)") <= width:
            res += look.paint("dim", "  (kept on this machine)")
        out.append(res)
    out.append(screens.SENT_NOTHING)
    return "\n".join(out)
