"""What a report leaves in a repo's `evals/` folder: one HTML page, the coverage badge, and the
entry file an agent with no memory starts from. Each renderer takes the canvas dict (schema 1)
and returns a string; writing the files is the caller's.

The renderers read the canvas's known keys and nothing else, so only names, counts, verdicts,
tool names, levels and fix lines reach these files.
"""

from __future__ import annotations

import html
from datetime import datetime

from evals_plus_plus.look import clean

# A standalone .svg renders as an image only inside this namespace: a name, not an address.
SVG_NS = "http://www.w3.org/2000/svg"
MARKER = "<!-- evals-plus-plus: written by Evals++ on each report; edits here are replaced -->"
README_LINE = "![evals++ coverage](evals/badge.svg)"
FOOT = "Evals++ sent nothing. Raw answers stay in .evals-plus-plus/runs/ and are not in this file."
PROVISIONAL = "A1 to A5 are provisional."
NOT_YET = (
    "No step reaches A5 in this version: it needs someone other than the maker to rerun the result."
)

LEVELS = {
    "A1": ("Untested", "No saved case reaches the step."),
    "A2": ("Found", "At least one saved case reaches it."),
    "A3": (
        "Measured",
        "A2, and the step's cases have results in at least two runs, so the report can say "
        "improved, regressed or same.",
    ),
    "A4": (
        "Kept",
        'A3, every case on the step names an owner ("owner" in the case file), and every case '
        "on it ran in its latest run.",
    ),
    "A5": (
        "Proven",
        "Not reachable in this version: it needs someone other than the maker to rerun the result.",
    ),
}

RERUN = (
    "- In Claude Code: `/evals++ run` runs the saved cases, then `/evals++` shows the canvas.",
    "- In a terminal: `evals++ run`, then `evals++ report --write` rewrites this folder.",
)

_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_ENTRY_AGENTS = 12
_STEPS_COLUMNS = ("Step", "Level", "Why", "Cases", "Latest", "Change", "Next")
_RUNS_COLUMNS = (
    "Agent", "Passed both", "Flipped", "Failed both", "Coverage", "Builds", "Cases that changed",
)  # fmt: skip
_NAMES_SHOWN = 6

# Canvas geometry. The middle of three tool boxes sits under the reply's centre, so the trunk
# drops straight into it; rows after the first hang off a rail in the left margin.
_W, _MARGIN, _RAIL = 936, 40, 20
_BW, _BH, _GAP, _ROW_GAP = 272, 164, 20, 56
_RW, _RH, _TOP = 564, 130, 64

# Verdana's advance widths at 11px for what a badge can hold; textLength holds any other face to
# the same width, so the two halves always fit their words.
_VERDANA = {
    " ": 3.87, "%": 11.84, "+": 9.22, "a": 6.61, "c": 5.73, "e": 6.56, "g": 6.85, "l": 3.01,
    "o": 6.68, "r": 4.70, "s": 5.73, "v": 6.51,
}  # fmt: skip


def _e(value: object) -> str:
    """Data is text, never markup: control characters print as spaces, then it is escaped."""
    return html.escape(clean(str(value)), quote=True)


def _fit(value: object, n: int) -> str:
    text = clean(str(value))
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def _num(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _dict(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def _names(value: object) -> list[str]:
    return [clean(str(v)) for v in value] if isinstance(value, list) else []


def _agents(canvas: dict) -> list[dict]:
    return [a for a in canvas.get("agents") or [] if isinstance(a, dict)]


def _steps(agent: dict) -> list[dict]:
    return [s for s in agent.get("steps") or [] if isinstance(s, dict)]


def _rank(level: object) -> int:
    return int(level[1]) if isinstance(level, str) and level in LEVELS else 0


def _level_name(level: object) -> str:
    return LEVELS[level][0] if isinstance(level, str) and level in LEVELS else "level unknown"


def _level_text(level: object) -> str:
    if isinstance(level, str) and level in LEVELS:
        return f"{level} {LEVELS[level][0]}"
    return "level unknown"


def _dots(level: object) -> str:
    n = _rank(level)
    return "●" * n + "○" * (5 - n)


def _when(stamp: object) -> str:
    if not isinstance(stamp, str) or not stamp:
        return "date unknown"
    try:
        d = datetime.fromisoformat(stamp[:-1] + "+00:00" if stamp.endswith("Z") else stamp)
    except ValueError:
        return clean(stamp)
    out = f"{d.day} {_MONTHS[d.month - 1]} {d.year}, {d:%H:%M}"
    off = d.strftime("%z")
    return f"{out} (UTC{off[:3]}:{off[3:5]})" if off else out


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def _signed(n: int) -> str:
    return f"+{n}" if n > 0 else (f"-{-n}" if n < 0 else "±0")


def _mode(step: dict) -> str:
    parts = [clean(step["mode"])] if isinstance(step.get("mode"), str) and step["mode"] else []
    if step.get("changes") is True:
        parts.append("changes things")
    elif step.get("changes") is False:
        parts.append("reads only")
    return " · ".join(parts) or "tool"


def _counts(run: dict) -> tuple[int, int, int, int]:
    p, f, fl = (_num(run.get(k)) or 0 for k in ("passed_both", "failed_both", "flipped"))
    n = _num(run.get("cases"))
    return p, f, fl, n if n is not None else p + f + fl


def _passed(latest: dict) -> str:
    if not latest:
        return "not run yet"
    p, _, _, n = _counts(latest)
    return f"passed both {p} of {n}"


def _spread(latest: dict) -> str:
    r = latest.get("range")
    out = f"range {r[0]} to {r[1]}" if isinstance(r, list) and len(r) == 2 else "no range yet"
    flipped = _num(latest.get("flipped")) or 0
    return f"{out} · {flipped} flipped" if flipped else out


def _coverage(agent: dict) -> tuple[int, int]:
    steps = _steps(agent)
    if not steps:
        return 0, 1
    return sum(_rank(s.get("level")) >= 2 for s in steps), len(steps)


def _lowest(agent: dict) -> dict | None:
    return min(_steps(agent), key=lambda s: _rank(s.get("level")), default=None)


def _step_label(step: dict) -> str:
    return "its reply" if step.get("kind") == "reply" else clean(str(step.get("name") or "tool"))


def _badge_width(text: str) -> float:
    return sum(_VERDANA.get(c, 7.0) for c in text)


def badge_colour(percent: int) -> tuple[str, str]:
    """The right half's colour: red under 40, amber 40 to 79, green from 80."""
    if percent < 40:
        return "red", "#c62828"
    if percent < 80:
        return "amber", "#a35f00"
    return "green", "#2e7d32"


def _percent(canvas: dict) -> int:
    p = _num(_dict(canvas.get("coverage")).get("percent"))
    return max(0, min(100, p if p is not None else 0))


def _badge(percent: int, standalone: bool) -> str:
    left, right = "evals++", f"{percent}% coverage"
    lw, rw = _badge_width(left), _badge_width(right)
    a, b = round(lw + 12), round(rw + 12)
    w = a + b
    label = f"evals++: {percent}% coverage"
    ns = f' xmlns="{SVG_NS}"' if standalone else ""
    text = "".join(
        f'<text x="{x}" y="{y}"{fill} textLength="{tw:.1f}">{t}</text>'
        for x, tw, t in ((a / 2, lw, left), (a + b / 2, rw, right))
        for y, fill in ((15, ' fill="#010101" fill-opacity=".3"'), (14, ""))
    )
    return (
        f'<svg{ns} class="badge" width="{w}" height="20" viewBox="0 0 {w} 20" role="img" '
        f'aria-label="{label}"><title>{label}</title>'
        f'<clipPath id="evpp-badge-round"><rect width="{w}" height="20" rx="3" fill="#fff"/>'
        f'</clipPath><g clip-path="url(#evpp-badge-round)">'
        f'<rect width="{a}" height="20" fill="#555"/>'
        f'<rect x="{a}" width="{b}" height="20" fill="{badge_colour(percent)[1]}"/></g>'
        '<g fill="#fff" text-anchor="middle" '
        'font-family="Verdana,Geneva,DejaVu Sans,sans-serif" font-size="11">'
        f"{text}</g></svg>"
    )


def badge_svg(canvas: dict) -> str:
    """`evals/badge.svg`: a flat badge, left "evals++", right "<n>% coverage"."""
    return _badge(_percent(canvas), standalone=True) + "\n"


# The canvas, drawn as inline SVG: the page's style sheet gives it its fonts and colours.


def _t(x: float, y: float, body: str, cls: str = "", anchor: str = "") -> str:
    c = f' class="{cls}"' if cls else ""
    a = f' text-anchor="{anchor}"' if anchor else ""
    return f'<text x="{x:g}" y="{y:g}"{c}{a}>{body}</text>'


def _wire(x1: float, y1: float, x2: float, y2: float) -> str:
    return f'<path class="wire" d="M{x1:g} {y1:g}L{x2:g} {y2:g}"/>'


def _arrow(x: float, y: float) -> str:
    return f'<path class="tip" d="M{x - 5:g} {y - 8:g}L{x + 5:g} {y - 8:g}L{x:g} {y:g}Z"/>'


def _frame(x: float, y: float, w: int, h: int, level: object, kind: str, title: str) -> str:
    a1 = _rank(level) <= 1
    dash = ' stroke-dasharray="6 5"' if a1 else ""
    return (
        f'<g class="step" data-level="{_e(level)}" data-kind="{kind}">'
        f"<title>{_e(title)}</title>"
        f'<rect x="{x:g}" y="{y:g}" width="{w}" height="{h}" rx="10" '
        f'class="box{" a1" if a1 else ""}"{dash}/>'
    )


def _level_row(x: float, y: float, level: object) -> str:
    n = _rank(level)
    dots = "".join(
        f'<circle cx="{x + 5 + 14 * i:g}" cy="{y - 4:g}" r="5" class="{"on" if i < n else "off"}"/>'
        for i in range(5)
    )
    code = level if n else "?"
    return dots + _t(
        x + 80, y, f'<tspan class="t-code">{_e(code)}</tspan> {_e(_level_name(level))}', "t-lvl"
    )


def _change_svg(change: object) -> str:
    if not isinstance(change, dict):
        return '<tspan class="t-mute">first run</tspan>'
    up, down = len(_names(change.get("improved"))), len(_names(change.get("regressed")))
    parts = [f'<tspan class="up">▲</tspan> {up} improved'] if up else []
    if down:
        parts.append(f'<tspan class="down">▼</tspan> {down} regressed')
    return " · ".join(parts) or "= same"


def _tool_box(x: float, y: float, step: dict) -> str:
    level, name = step.get("level"), _step_label(step)
    px = x + 18
    out = [
        _frame(x, y, _BW, _BH, level, "tool", f"{name}: {_level_text(level)}. {_why(step)}"),
        _t(px, y + 30, _e(_fit(name, 26)), "t-name"),
        _t(px, y + 50, _e(_fit(_mode(step), 36)), "t-mute"),
        _level_row(px, y + 78, level),
    ]
    cases, latest = _num(step.get("cases")) or 0, _dict(step.get("latest"))
    if _rank(level) <= 1 or not cases:
        out.append(_t(px, y + 106, "no case reaches it", "t-mute"))
    else:
        out.append(_t(px, y + 106, _e(f"{_plural(cases, 'case')} · {_passed(latest)}")))
        out.append(_t(px, y + 126, _e(_spread(latest) if latest else "no range yet"), "t-mute"))
        out.append(_t(px, y + 146, _change_svg(step.get("change"))))
    return "".join(out) + "</g>"


def _reply_box(x: float, y: float, agent: dict, reply: dict | None) -> str:
    name = _fit(agent.get("name") or "agent", 44)
    px = x + 22
    if agent.get("wired") is False:
        level = (reply or {}).get("level") or agent.get("level") or "A1"
        why = _why(reply or {}) or "found in the code; no case can run until it is wired"
        return "".join(
            (
                _frame(x, y, _RW, _RH, level, "agent", f"{name}: found, not wired. {why}"),
                _t(px, y + 34, _e(name), "t-name"),
                _t(px, y + 56, "found, not wired", "t-mute"),
                _level_row(px, y + 86, level),
                _t(px, y + 112, _e(_fit(why, 70)), "t-mute"),
                "</g>",
            )
        )
    step = reply or {"level": agent.get("level"), "latest": agent.get("latest_run")}
    level, latest = step.get("level"), _dict(step.get("latest"))
    cases = _num(step.get("cases"))
    first = f'<tspan class="t-name">{_e(name)}</tspan> · its reply'
    if latest:
        n = cases if cases is not None else _counts(latest)[3]
        facts = f"{_plural(n, 'case')} · {_passed(latest)} · {_spread(latest)}"
    else:
        facts = "no case reaches it" if not cases else f"{_plural(cases, 'case')} · not run yet"
    return "".join(
        (
            _frame(x, y, _RW, _RH, level, "reply", f"{name}, its reply: {_level_text(level)}."),
            _t(px, y + 34, first),
            _level_row(px, y + 64, level),
            _t(px, y + 92, _e(facts)),
            _t(px, y + 114, _change_svg(step.get("change")) if latest else ""),
            "</g>",
        )
    )


def _why(step: dict) -> str:
    return clean(str(step["why"])) if isinstance(step.get("why"), str) else ""


def _canvas_svg(agent: dict, k: int) -> str:
    name = clean(str(agent.get("name") or "agent"))
    steps = _steps(agent)
    wired = agent.get("wired") is not False
    reply = next((s for s in steps if s.get("kind") == "reply"), None)
    tools = [s for s in steps if s.get("kind") == "tool"] if wired else []
    cx = _W // 2
    out = [
        _t(cx, 22, "input", "t-mute", "middle"),
        _wire(cx, 30, cx, _TOP - 8),
        _arrow(cx, _TOP),
        _reply_box((_W - _RW) / 2, _TOP, agent, reply),
    ]
    bottom = _TOP + _RH
    height = bottom + 24
    rows = [tools[i : i + 3] for i in range(0, len(tools), 3)]
    if rows:
        out.append(_wire(cx, bottom, cx, bottom + _ROW_GAP / 2))
    for r, row in enumerate(rows):
        y = bottom + _ROW_GAP + r * (_BH + _ROW_GAP)
        bus = y - _ROW_GAP / 2
        span = len(row) * _BW + (len(row) - 1) * _GAP
        x0 = (_W - span) / 2 if len(rows) == 1 else _MARGIN
        mids = [x0 + i * (_BW + _GAP) + _BW / 2 for i in range(len(row))]
        lo = min([*mids, cx]) if len(rows) == 1 else _RAIL
        hi = max([*mids, cx]) if r == 0 else max(mids)
        out.append(_wire(lo, bus, hi, bus))
        for i, step in enumerate(row):
            m = mids[i]
            out += [_wire(m, bus, m, y - 8), _arrow(m, y), _tool_box(m - _BW / 2, y, step)]
        height = y + _BH + 24
    if len(rows) > 1:
        last_bus = bottom + _ROW_GAP / 2 + (len(rows) - 1) * (_BH + _ROW_GAP)
        out.append(_wire(_RAIL, bottom + _ROW_GAP / 2, _RAIL, last_bus))
    if wired:
        title = f"Canvas of {name}: its reply and {_plural(len(tools), 'tool')}"
    else:
        title = f"Canvas of {name}: found, not wired"
    title += f"; agent level {_level_text(agent.get('level'))}, from its lowest step"
    desc = "; ".join(
        f"{_step_label(s)}: {_level_text(s.get('level'))}, "
        f"{_plural(_num(s.get('cases')) or 0, 'case')}"
        for s in steps
    )
    return (
        f'<svg class="cv" viewBox="0 0 {_W} {height:g}" width="{_W}" height="{height:g}" '
        f'role="img" aria-labelledby="cv{k}-t cv{k}-d">'
        f'<title id="cv{k}-t">{_e(title)}</title><desc id="cv{k}-d">{_e(desc)}</desc>'
        f"{''.join(out)}</svg>"
    )


def _segments(level: object) -> str:
    n = _rank(level)
    dots = "".join(
        f'<circle cx="{6 + 13 * i}" cy="6" r="4.5" class="{"on" if i < n else "off"}"/>'
        for i in range(5)
    )
    return (
        f'<svg class="seg" width="64" height="12" viewBox="0 0 64 12" role="img">'
        f"<title>{_e(_level_text(level))}: {n} of 5</title>{dots}</svg>"
    )


def _level_html(level: object) -> str:
    code = level if _rank(level) else "?"
    return f'<span class="lvl">{_segments(level)} <b>{_e(code)}</b> {_e(_level_name(level))}</span>'


def _level_cell(level: object) -> str:
    code = level if _rank(level) else "?"
    return (
        f'<span class="lvl">{_segments(level)} <b>{_e(code)}</b></span>'
        f"{_sub(_e(_level_name(level)))}"
    )


def _code(value: object) -> str:
    return f"<code>{_e(value)}</code>" if value else '<span class="muted">none</span>'


def _builds(a: object, b: object) -> str:
    return f"{_code(a)} → {_code(b)}"


def _sub(body: str) -> str:
    return f'<div class="sub">{body}</div>' if body else ""


def _name_list(change: dict) -> str:
    items = []
    for key, mark, cls in (("improved", "▲", "up"), ("regressed", "▼", "down")):
        names = _names(change.get(key))
        for n in names[:_NAMES_SHOWN]:
            items.append(f'<li><span class="{cls}">{mark}</span> <code>{_e(n)}</code></li>')
        if len(names) > _NAMES_SHOWN:
            items.append(f'<li class="muted">and {len(names) - _NAMES_SHOWN} more {key}</li>')
    return f'<ul class="names">{"".join(items)}</ul>' if items else ""


def _change_cell(change: object, builds: tuple = ()) -> str:
    if not isinstance(change, dict):
        return '<span class="muted">first run</span>'
    up, down = len(_names(change.get("improved"))), len(_names(change.get("regressed")))
    head = [f'<span class="up">▲</span> {up} improved'] if up else []
    if down:
        head.append(f'<span class="down">▼</span> {down} regressed')
    d = _num(change.get("passed_both"))
    sub = [f"passed both {_signed(d)}"] if d is not None else []
    pair = (change.get("from_build"), change.get("to_build"))
    if pair != builds:
        sub.append(_builds(*pair))
    lines = "".join(f"<div>{h}</div>" for h in head) or "<div>= same</div>"
    return lines + _sub(" · ".join(sub)) + _name_list(change)


def _next_cell(nxt: object) -> str:
    if not isinstance(nxt, dict):
        return '<span class="muted">none at this level</span>'
    out = _e(nxt.get("text") or "")
    cmd = nxt.get("command")
    return out + (f'<div><code class="cmd">{_e(cmd)}</code></div>' if cmd else "")


def _step_row(step: dict, builds: tuple) -> str:
    if step.get("kind") == "reply":
        label = "its reply"
    else:
        label = f"<code>{_e(_step_label(step))}</code>{_sub(_e(_mode(step)))}"
    cases = _num(step.get("cases")) or 0
    missing = _num(step.get("owners_missing")) or 0
    latest = _dict(step.get("latest"))
    if latest:
        p, _, _, n = _counts(latest)
        last = f"{p} of {n} passed both{_sub(_e(_spread(latest)))}"
    else:
        last = '<span class="muted">not run yet</span>'
    cells = (
        label,
        _level_cell(step.get("level")),
        _e(_why(step)),
        f"{cases}{_sub(f'{missing} without an owner') if missing else ''}",
        last,
        _change_cell(step.get("change"), builds),
        _next_cell(step.get("next")),
    )
    return "<tr>" + "".join(f"<td>{c}</td>" for c in cells) + "</tr>"


def _steps_table(agent: dict) -> str:
    steps = _steps(agent)
    if agent.get("wired") is False and not steps:
        wire = {
            "text": "A break round wires it first",
            "command": f"/evals++ break {clean(str(agent.get('name') or 'agent'))}",
        }
        rows = (
            "<tr><td>the agent</td><td>" + _level_cell(agent.get("level") or "A1") + "</td>"
            "<td>found in the code, not wired</td><td>0</td>"
            '<td><span class="muted">not run yet</span></td>'
            '<td><span class="muted">first run</span></td>'
            f"<td>{_next_cell(wire)}</td></tr>"
        )
    else:
        change = _dict(agent.get("change"))
        builds = (change.get("from_build"), change.get("to_build")) if change else ()
        rows = "".join(_step_row(s, builds) for s in steps)
    head = "".join(f'<th scope="col">{h}</th>' for h in _STEPS_COLUMNS)
    return (
        f'<div class="scroll"><table class="steps"><thead><tr>{head}</tr></thead>'
        f"<tbody>{rows}</tbody></table></div>"
    )


def _agent_note(agent: dict) -> str:
    if agent.get("wired") is False:
        return "found, not wired"
    low = _lowest(agent)
    n = len(_steps(agent))
    if not low:
        return "no steps"
    return f"lowest step: {_step_label(low)} · {_plural(n, 'step')}"


def _agent_section(agent: dict, k: int) -> str:
    return (
        f'<article class="agent" id="agent-{k}"><div class="agent-head">'
        f"<h3><code>{_e(agent.get('name') or 'agent')}</code></h3>"
        f"{_level_html(agent.get('level'))}"
        f'<span class="muted">{_e(_agent_note(agent))}</span></div>'
        f'<figure class="panel">{_canvas_svg(agent, k)}</figure>'
        f"<h4>Steps</h4>{_steps_table(agent)}</article>"
    )


def _head(canvas: dict) -> str:
    cov = _dict(canvas.get("coverage"))
    covered, steps = _num(cov.get("covered")) or 0, _num(cov.get("steps")) or 0
    percent = _percent(canvas)
    runs = _num(canvas.get("runs_read")) or 0
    meta = [
        _e(_when(canvas.get("generated_at"))),
        f"build {_code(canvas.get('build'))}",
        _plural(runs, "run") + " read" if runs else "no runs read yet",
        f"Evals++ {_e(canvas.get('version') or '')}",
    ]
    items = (
        "".join(
            f"<li><div><code>{_e(a.get('name') or 'agent')}</code>{_sub(_e(_agent_note(a)))}</div>"
            f"{_level_html(a.get('level'))}</li>"
            for a in _agents(canvas)
        )
        or '<li class="muted">No agent found yet.</li>'
    )
    return (
        '<header id="head"><div class="eyebrow">Evals++ report</div>'
        f"<h1>{_e(canvas.get('repo') or 'this repo')}</h1>"
        f'<p class="meta">{" · ".join(meta)}</p><div class="summary">'
        '<div class="card cov"><div class="label">Coverage</div>'
        f'<div class="big">{percent}%</div>'
        f'<p class="muted">{covered} of {_plural(steps, "step")} reached by a saved case</p>'
        f"{_badge(percent, standalone=False)}</div>"
        '<div class="card"><div class="label">Agents, each at its lowest step</div>'
        f'<ul class="agents">{items}</ul></div></div></header>'
    )


def _runs_row(agent: dict) -> str:
    latest, prev = _dict(agent.get("latest_run")), _dict(agent.get("previous_run"))
    covered, total = _coverage(agent)
    name = f"<code>{_e(agent.get('name') or 'agent')}</code>"
    if agent.get("wired") is False:
        name += _sub("not wired")
    cov = f"{covered} of {_plural(total, 'step')}"
    if not latest:
        quiet = '<span class="muted">not run yet</span>'
        cells = (name, quiet, quiet, quiet, cov, quiet, '<span class="muted">first run</span>')
    else:
        p, f, fl, n = _counts(latest)
        if prev:
            pp, pf, pfl, pn = _counts(prev)
            was = (f"was {pp} of {pn} ({_signed(p - pp)})", f"was {pfl}", f"was {pf}")
            builds = _builds(prev.get("build"), latest.get("build"))
        else:
            was = ("", "", "")
            builds = f"first run · build {_code(latest.get('build'))}"
        change = agent.get("change")
        if isinstance(change, dict):
            changed = _change_cell(change, (change.get("from_build"), change.get("to_build")))
        else:
            changed = '<span class="muted">first run</span>'
        cells = (
            name,
            f"{p} of {n}{_sub(was[0])}",
            f"{fl}{_sub(was[1])}",
            f"{f}{_sub(was[2])}",
            cov,
            builds,
            changed,
        )
    return "<tr>" + "".join(f"<td>{c}</td>" for c in cells) + "</tr>"


def _runs_section(canvas: dict) -> str:
    agents = _agents(canvas)
    if any(_dict(a.get("previous_run")) for a in agents):
        lede = "Each agent's latest run against the run before it, case by case."
    else:
        lede = "First run: there is no earlier run to compare with yet."
    head = "".join(f'<th scope="col">{h}</th>' for h in _RUNS_COLUMNS)
    rows = "".join(_runs_row(a) for a in agents)
    return (
        '<section id="change"><h2>This run against the last</h2>'
        f'<p class="lede">{lede}</p><div class="scroll"><table class="runs">'
        f"<thead><tr>{head}</tr></thead><tbody>{rows}</tbody></table></div></section>"
    )


def _next_section(canvas: dict) -> str:
    items = []
    for i, item in enumerate((x for x in canvas.get("next") or [] if isinstance(x, dict)), 1):
        n = _num(item.get("n")) or i
        cmd = item.get("command")
        chip = f'<code class="cmd">{_e(cmd)}</code>' if cmd else ""
        items.append(
            f'<li><span class="n">{n}</span><span class="what">{_e(item.get("text") or "")}</span>'
            f"{chip}</li>"
        )
    body = (
        f'<ol class="next">{"".join(items)}</ol>'
        if items
        else '<p class="lede">Nothing to raise: every step is at A4, the top level this version '
        "reaches.</p>"
    )
    return f'<section id="next"><h2>Next steps</h2>{body}</section>'


def _levels_section(canvas: dict) -> str:
    rows = "".join(
        f"<tr><td>{_segments(code)} <b>{code}</b></td><td>{name}</td><td>{html.escape(rule)}</td>"
        "</tr>"
        for code, (name, rule) in LEVELS.items()
    )
    note = canvas.get("levels_note")
    extra = f" {_e(note)}" if isinstance(note, str) and note and note != PROVISIONAL else ""
    return (
        '<section id="levels"><h2>How levels work</h2>'
        '<p class="lede">A level says how much is known about a step, not how good the step is. '
        "An agent's level is its lowest step's.</p>"
        '<div class="scroll"><table class="levels"><thead><tr><th scope="col">Level</th>'
        '<th scope="col">Name</th><th scope="col">Rule for one step</th></tr></thead>'
        f"<tbody>{rows}</tbody></table></div>"
        f'<p class="note"><b>{PROVISIONAL}</b>{extra} {NOT_YET}</p>'
        '<p class="note">Coverage, the badge\'s number: steps at A2 or above, out of all steps, '
        "across wired agents. An agent found but not wired counts as one step at A1.</p></section>"
    )


def _foot(canvas: dict) -> str:
    when = _e(_when(canvas.get("generated_at")))
    version = _e(canvas.get("version") or "")
    schema = _e(canvas.get("schema") if canvas.get("schema") is not None else "")
    return (
        f'<footer id="foot"><p class="sent">{FOOT}</p>'
        f'<p class="muted">Evals++ {version} · canvas schema {schema} · {when}</p></footer>'
    )


def html_report(canvas: dict) -> str:
    """`evals/report.html`: one self-contained page that loads nothing from anywhere."""
    agents = _agents(canvas)
    body = "".join(_agent_section(a, k) for k, a in enumerate(agents, 1)) or (
        '<p class="lede">No agent found yet.</p>'
    )
    return (
        '<!doctype html>\n<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta name="color-scheme" content="light">'
        f"<title>Evals++ report: {_e(canvas.get('repo') or 'this repo')}</title>"
        f"<style>{_CSS}</style></head><body><main>"
        f"{_head(canvas)}"
        '<section id="canvas"><h2>The canvas</h2><p class="lede">Each agent\'s steps: its reply, '
        "then each tool it can call. A dashed box is a step no saved case reaches yet.</p>"
        f"{body}</section>"
        f"{_runs_section(canvas)}{_next_section(canvas)}{_levels_section(canvas)}"
        f"{_foot(canvas)}</main></body></html>\n"
    )


def entry_file(canvas: dict) -> str:
    """`evals/AGENTS.md`: where an agent with no memory starts. Its first line is MARKER."""

    def tick(value: object) -> str:
        return "`" + clean(str(value)).replace("`", "'") + "`"

    cov = _dict(canvas.get("coverage"))
    covered, steps = _num(cov.get("covered")) or 0, _num(cov.get("steps")) or 0
    build, version = canvas.get("build"), clean(str(canvas.get("version") or ""))
    lines = [
        MARKER,
        "# Evals++ in this folder",
        "",
        "This folder holds this repo's eval cases and the latest Evals++ report, as plain files.",
        "An agent with no memory of earlier runs can start here.",
        "",
        "## Latest report",
        "",
        f"- {_when(canvas.get('generated_at'))}, repo {tick(canvas.get('repo') or 'unknown')}, "
        f"build {tick(build) if build else 'unknown'}, Evals++ {version}.",
        f"- Coverage: {_percent(canvas)}%, {covered} of {_plural(steps, 'step')} reached by a "
        "saved case.",
        f"- Each agent's level, from its lowest step ({PROVISIONAL[:-1]}):",
    ]
    agents = _agents(canvas)
    for a in agents[:_ENTRY_AGENTS]:
        level = a.get("level")
        lines.append(
            f"  - {tick(a.get('name') or 'agent')}: {_dots(level)} {_level_text(level)}, "
            f"{_agent_note(a)}"
        )
    if len(agents) > _ENTRY_AGENTS:
        lines.append(f"  - and {len(agents) - _ENTRY_AGENTS} more: see `report.html`.")
    if not agents:
        lines.append("  - no agent found yet")
    lines += ["", "## Next", ""]
    items = [x for x in canvas.get("next") or [] if isinstance(x, dict)][:3]
    for i, item in enumerate(items, 1):
        cmd = item.get("command")
        text = clean(str(item.get("text") or ""))
        lines.append(f"{i}. {text}: {tick(cmd)}" if cmd else f"{i}. {text}")
    if not items:
        lines.append("Nothing to raise: every step is at A4.")
    lines += [
        "",
        "## Rerun",
        "",
        *RERUN,
        "",
        "## Files",
        "",
        "Paths are from the repo root.",
        "",
        "- `evals/cases/*.json`: the saved cases, one per file, all in one shape.",
        "- `evals/canvas.json`: the data behind the report, schema 1.",
        "- `evals/report.html`: the report; open it in any browser.",
        f"- `evals/badge.svg`: the coverage badge. README line: `{README_LINE}`",
        "- This file: the entry point, rewritten on each report.",
        "- Raw answers are not in this folder. They stay in `.evals-plus-plus/runs/`, which git "
        "ignores.",
    ]
    return "\n".join(lines) + "\n"


_CSS = """
:root{--ink:#1f2328;--muted:#59636e;--line:#d8dee4;--soft:#eaeef2;--panel:#f6f8fa;
--accent:#3451b2;--accent-soft:#eef1fb;--up:#1a7f37;--down:#b42318}
*{box-sizing:border-box}
html{background:#fff}
body{margin:0;color:var(--ink);font:15px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",
Roboto,"Helvetica Neue",Arial,sans-serif;-webkit-font-smoothing:antialiased}
main{max-width:1180px;margin:0 auto;padding:56px 36px 48px}
code,.cmd,.cv .t-name{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,"Liberation Mono",
monospace}
code{font-size:.9em;overflow-wrap:anywhere}
h1,h2,h3,h4{margin:0;font-weight:650;letter-spacing:-.01em}
h1{font-size:32px;margin:8px 0 6px;overflow-wrap:anywhere}
h2{font-size:21px;margin-bottom:6px}
h3{font-size:17px}
h3 code{font-size:17px}
h4{font-size:13px;text-transform:uppercase;letter-spacing:.08em;color:var(--muted);
margin:26px 0 8px}
p{margin:0}
.eyebrow,.label{font-size:12px;letter-spacing:.12em;text-transform:uppercase;font-weight:650}
.eyebrow{color:var(--accent)}
.label{color:var(--muted);margin-bottom:10px}
.meta{color:var(--muted)}
.muted,.sub{color:var(--muted)}
.sub{font-size:13px;margin-top:3px}
.lede{color:var(--muted);margin-bottom:18px;max-width:72ch}
.summary{display:grid;grid-template-columns:minmax(250px,1fr) 2.1fr;gap:20px;margin-top:30px}
.card{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:22px 24px}
.big{font-size:52px;font-weight:650;line-height:1;margin:2px 0 8px;letter-spacing:-.02em}
.cov p{margin-bottom:16px}
.agents{list-style:none;margin:0;padding:0}
.agents li{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:20px;align-items:center;
padding:12px 0;border-top:1px solid var(--soft)}
.agents li:first-child{border-top:0;padding-top:0}
.agents code{font-size:15px;font-weight:600}
.lvl{display:inline-flex;align-items:center;gap:8px;white-space:nowrap}
.lvl b{color:var(--accent)}
.seg .on,.cv .on{fill:var(--accent);stroke:var(--accent);stroke-width:1}
.seg .off,.cv .off{fill:#fff;stroke:#9aa4af;stroke-width:1.2}
section{margin-top:56px}
.agent{margin-top:28px}
.agent+.agent{margin-top:48px;padding-top:40px;border-top:1px solid var(--soft)}
.agent-head{display:flex;flex-wrap:wrap;align-items:center;gap:10px 18px;margin-bottom:14px}
.panel{margin:0;background:var(--panel);border:1px solid var(--line);border-radius:14px;
padding:22px 18px}
.cv{display:block;width:100%;height:auto;max-width:936px;margin:0 auto}
.cv text{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Helvetica Neue",Arial,
sans-serif;font-size:13px;fill:var(--ink)}
.cv .t-name{font-size:14.5px;font-weight:650}
.cv .t-mute{fill:var(--muted);font-size:12.5px}
.cv .t-lvl{font-size:13px}
.cv .t-code{fill:var(--accent);font-weight:700}
.cv .up{fill:var(--up)}
.cv .down{fill:var(--down)}
.cv .box{fill:#fff;stroke:#c9d1d9;stroke-width:1.2}
.cv .box.a1{fill:#fbfcfd;stroke:#8c959f;stroke-width:1.4}
.cv .wire{stroke:#aab4be;stroke-width:1.5;fill:none}
.cv .tip{fill:#aab4be}
.scroll{overflow-x:auto}
table{width:100%;border-collapse:collapse;font-size:14px}
th{text-align:left;font-size:11.5px;text-transform:uppercase;letter-spacing:.07em;
color:var(--muted);font-weight:650;padding:8px 10px;border-bottom:1px solid var(--line);
white-space:nowrap}
td{padding:12px 10px;border-bottom:1px solid var(--soft);vertical-align:top}
td:first-child,th:first-child{padding-left:2px}
td code{overflow-wrap:normal}
td code,.steps td:nth-child(2),.names,.runs td:first-child{white-space:nowrap}
.steps td:first-child{min-width:130px}
.steps td:nth-child(3){min-width:150px}
.steps td:nth-child(5){min-width:110px}
.steps td:nth-child(7){min-width:180px}
.up{color:var(--up)}
.down{color:var(--down)}
.names{list-style:none;margin:6px 0 0;padding:0;font-size:13px}
.names li{margin-top:2px}
.cmd{display:inline-block;margin-top:5px;background:var(--accent-soft);color:var(--accent);
border-radius:6px;padding:2px 8px;font-size:12.5px;overflow-wrap:anywhere}
.next{list-style:none;margin:0;padding:0;border-top:1px solid var(--soft)}
.next li{display:grid;grid-template-columns:34px minmax(0,1fr) auto;gap:14px;align-items:center;
padding:14px 0;border-bottom:1px solid var(--soft)}
.next .n{display:inline-grid;place-items:center;width:28px;height:28px;border-radius:50%;
background:var(--accent-soft);color:var(--accent);font-weight:700;font-size:13px}
.next .cmd{margin-top:0}
.levels td:first-child{white-space:nowrap}
.levels .seg{vertical-align:-1px;margin-right:6px}
.note{color:var(--muted);margin-top:14px;max-width:80ch}
.note b{color:var(--ink)}
footer{margin-top:64px;padding-top:20px;border-top:1px solid var(--line);font-size:13.5px}
footer .sent{color:var(--ink);margin-bottom:4px}
@media (max-width:760px){main{padding:32px 18px}.summary{grid-template-columns:1fr}
.agents li{grid-template-columns:1fr}.next li{grid-template-columns:34px 1fr}
.next .cmd{grid-column:2}}
@media print{main{max-width:none;padding:0}section{margin-top:32px}
.summary{grid-template-columns:minmax(200px,1fr) 2fr}
.agents li{grid-template-columns:minmax(0,1fr) auto}
h2,h3,h4,.lede,.agent-head{break-after:avoid}
.card,.panel,tr,.next li{break-inside:avoid}
.scroll{overflow:visible}
table{font-size:11.5px}th,td{padding:7px 6px}
.steps td:nth-child(n),.runs td:nth-child(n),td code,.names{white-space:normal;min-width:0;
overflow-wrap:break-word}}
"""
