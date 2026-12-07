"""What a report leaves in a repo's `evals/` folder: one HTML page, the coverage badge, and the
entry file an agent with no memory starts from. Each renderer takes the canvas dict (schema 1)
and returns a string; writing the files is the caller's.

The renderers read the canvas's known keys and nothing else, and take text only from a str or
an int, so only names, counts, verdicts, tool names, levels and fix lines reach these files.
"""

from __future__ import annotations

import html
import re
from datetime import datetime
from typing import NamedTuple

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
ALL_KEPT = "Nothing to raise: every step is at A4."
NONE_LISTED = "No next step was listed with this report."
UNREACHED = "no case reaches it"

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
# Each table's columns with their share of its width, in percent.
_STEPS_COLUMNS = (
    ("Step", 16), ("Level", 9), ("Why", 16), ("Cases", 8), ("Latest", 13), ("Change", 20),
    ("Next", 18),
)  # fmt: skip
_RUNS_COLUMNS = (
    ("Agent", 17), ("Passed both", 13), ("Flipped", 10), ("Failed both", 10), ("Coverage", 12),
    ("Builds", 15), ("Cases that changed", 23),
)  # fmt: skip
# Case names listed per change: a step's cell and an agent's row. The rest are in canvas.json.
_STEP_NAMES, _AGENT_NAMES = 3, 6
# The spec's ceiling for the page. A page that would pass it draws less, and says how much less.
PAGE_LIMIT = 200_000
# On a page over the limit, unwired agents past these are one row each in a shared table.
_UNWIRED_DRAWN = 3


class _Fit(NamedTuple):
    """How much one rendering of the page holds; `unwired_drawn` None draws every agent."""

    step_names: int = _STEP_NAMES
    agent_names: int = _AGENT_NAMES
    unwired_drawn: int | None = None


# Tried in turn until the page is under PAGE_LIMIT: first unwired agents as rows, since a row
# keeps all an unwired agent's canvas says, then fewer case names.
_FITS = (
    _Fit(),
    _Fit(unwired_drawn=_UNWIRED_DRAWN),
    _Fit(1, 2, _UNWIRED_DRAWN),
    _Fit(0, 0, _UNWIRED_DRAWN),
)

# Canvas geometry. The middle of three tool boxes sits under the reply's centre, so the trunk
# drops straight into it; rows after the first hang off a rail in the left margin.
_W, _MARGIN, _RAIL = 936, 40, 20
_BW, _BH, _GAP, _ROW_GAP, _LINE, _NAME_CHARS = 272, 164, 20, 56, 18, 26
_RW, _RH, _TOP = 564, 130, 64

# Where a long id may wrap: after these marks, and inside camelCase. Browsers already break
# after a hyphen, so the page marks only the others.
_BREAK = re.compile(r"(?<=[^\W_])([_\-/.:]+)(?=[^\W_])|(?<=[a-z])(?=[A-Z])")
_MARK = re.compile(r"(?<=[^\W_])([_/.:]+)(?=[^\W_])|(?<=[a-z])(?=[A-Z])")
_LONG_WORD = re.compile(r"\S{17,}")

# Verdana's advance widths at 11px for what a badge can hold; textLength holds any other face to
# the same width, so the two halves always fit their words.
_VERDANA = {
    " ": 3.87, "%": 11.84, "+": 9.22, "a": 6.61, "c": 5.73, "e": 6.56, "g": 6.85, "l": 3.01,
    "o": 6.68, "r": 4.70, "s": 5.73, "v": 6.51,
}  # fmt: skip


def _text(value: object, default: str = "") -> str:
    """A str or an int as text, control characters as spaces; anything else is the default.

    A dict or a list is never printed, so an answer inside a wrong-typed value stays out.
    """
    if isinstance(value, str) and value:
        return clean(value)
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    return default


def _e(value: object, default: str = "") -> str:
    """Data is text, never markup."""
    return html.escape(_text(value, default), quote=True)


def _id(value: object, default: str = "") -> str:
    """HTML text that may hold a name or a command, escaped, free to wrap between its words.

    Only a word too long for a narrow column gets break marks; a shorter one moves whole.
    """
    marked = _LONG_WORD.sub(
        lambda w: _MARK.sub(lambda m: (m.group(1) or "") + "\0", w.group()),
        _text(value, default),
    )
    return html.escape(marked, quote=True).replace("\0", "<wbr>")


def _cmd(value: object) -> str:
    """A command chip whose long words stay whole on a line when they fit on one."""
    words = [_id(w) for w in _text(value).split(" ") if w]
    body = " ".join(f'<span class="w">{w}</span>' if len(w) > 5 else w for w in words)
    return f'<code class="cmd">{body}</code>' if body else ""


def _fit(text: str, n: int) -> str:
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def _wrap(text: str, n: int, most: int = 2) -> list[str]:
    """At most `most` lines of at most n characters, cut between words where one ends."""
    out: list[str] = []
    while len(text) > n and len(out) < most - 1:
        cuts = [m.end() for m in _BREAK.finditer(text) if len(text[: m.end()].rstrip()) <= n]
        cuts += [i for i, c in enumerate(text) if c == " " and i <= n]
        cut = max(cuts, default=0)
        cut = cut if cut >= n // 2 else n
        out.append(text[:cut].rstrip())
        text = text[cut:].lstrip()
    return [*out, _fit(text, n)]


def _num(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _dict(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def _names(value: object) -> list[str]:
    return [t for t in map(_text, value) if t] if isinstance(value, list) else []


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
    pair = [_num(x) for x in r] if isinstance(r, list) and len(r) == 2 else []
    out = f"range {pair[0]} to {pair[1]}" if pair and None not in pair else "no range yet"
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
    return "its reply" if step.get("kind") == "reply" else _text(step.get("name"), "tool")


def _all_kept(canvas: dict) -> bool:
    """True only when every step is at A4 or above; an agent with no step drawn counts as A1."""
    ranks = []
    for a in _agents(canvas):
        steps = _steps(a) if a.get("wired") is not False else []
        ranks += [_rank(s.get("level")) for s in steps] or [1]
    return bool(ranks) and min(ranks) >= 4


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


def _drop(x: float, y1: float, y2: float) -> str:
    return f'<path class="wire" d="M{x:g} {y1:g}V{y2:g}m-5-7l5 7 5-7"/>'


def _frame(x: float, y: float, w: int, h: int, level: object, kind: str) -> str:
    a1 = _rank(level) <= 1
    dash = ' stroke-dasharray="6 5"' if a1 else ""
    return (
        f'<g class="step" data-level="{_e(level)}" data-kind="{kind}">'
        f'<rect x="{x:g}" y="{y:g}" width="{w}" height="{h}" rx="10" '
        f'class="box{" a1" if a1 else ""}"{dash}/>'
    )


def _dots_use(level: object, x: float = 0, y: float = 0) -> str:
    at = f' x="{x:g}" y="{y:g}"' if x or y else ""
    return f'<use href="#evpp-lv{_rank(level)}"{at}/>'


def _dot_defs() -> str:
    """The six rows of level dots, drawn once; every canvas and table reuses them by id."""
    on = '<circle cx="{}" cy="5.5" r="5.5" fill="#3451b2"/>'
    off = '<circle cx="{}" cy="5.5" r="4.9" fill="#fff" stroke="#9aa4af" stroke-width="1.2"/>'
    rows = "".join(
        f'<g id="evpp-lv{n}">'
        + "".join((on if i < n else off).format(5.5 + 14 * i) for i in range(5))
        + "</g>"
        for n in range(6)
    )
    return (
        '<svg class="defs" width="0" height="0" aria-hidden="true">'
        f"<title>Level dots</title><defs>{rows}</defs></svg>"
    )


def _level_row(x: float, y: float, level: object) -> str:
    code = level if _rank(level) else "?"
    return _dots_use(level, x - 0.5, y - 9.5) + _t(
        x + 80, y, f'<tspan class="c">{_e(code)}</tspan> {_e(_level_name(level))}', "l"
    )


def _change_svg(change: object) -> str:
    if not isinstance(change, dict):
        return '<tspan class="m">first run</tspan>'
    up, down = len(_names(change.get("improved"))), len(_names(change.get("regressed")))
    parts = [f'<tspan class="up">▲</tspan> {up} improved'] if up else []
    if down:
        parts.append(f'<tspan class="down">▼</tspan> {down} regressed')
    return " · ".join(parts) or "= same"


def _tool_box(x: float, y: float, step: dict, h: int) -> str:
    level, name = step.get("level"), _step_label(step)
    px = x + 18
    lines = _wrap(name, _NAME_CHARS)
    out = [
        _frame(x, y, _BW, h, level, "tool"),
        *(_t(px, y + 30 + _LINE * i, _e(line), "n") for i, line in enumerate(lines)),
    ]
    y += _LINE * (len(lines) - 1)
    out += [_t(px, y + 50, _e(_fit(_mode(step), 36)), "m"), _level_row(px, y + 78, level)]
    cases, latest = _num(step.get("cases")) or 0, _dict(step.get("latest"))
    if _unreached(step):
        out.append(_t(px, y + 106, UNREACHED, "m"))
    else:
        out.append(_t(px, y + 106, _e(f"{_plural(cases, 'case')} · {_passed(latest)}")))
        out.append(_t(px, y + 126, _e(_spread(latest) if latest else "no range yet"), "m"))
        out.append(_t(px, y + 146, _change_svg(step.get("change"))))
    return "".join(out) + "</g>"


def _reply_box(x: float, y: float, agent: dict, reply: dict | None) -> str:
    name = _fit(_text(agent.get("name"), "agent"), 44)
    px = x + 22
    if agent.get("wired") is False:
        level = (reply or {}).get("level") or agent.get("level") or "A1"
        why = _why(reply or {}) or "found in the code; no case can run until it is wired"
        return "".join(
            (
                _frame(x, y, _RW, _RH, level, "agent"),
                _t(px, y + 34, _e(name), "n"),
                _t(px, y + 56, "found, not wired", "m"),
                _level_row(px, y + 86, level),
                _t(px, y + 112, _e(_fit(why, 70)), "m"),
                "</g>",
            )
        )
    step = reply or {"level": agent.get("level"), "latest": agent.get("latest_run")}
    level, latest = step.get("level"), _dict(step.get("latest"))
    cases = _num(step.get("cases"))
    first = f'<tspan class="n">{_e(name)}</tspan> · its reply'
    if latest:
        n = cases if cases is not None else _counts(latest)[3]
        facts = f"{_plural(n, 'case')} · {_passed(latest)} · {_spread(latest)}"
    else:
        facts = UNREACHED if not cases else f"{_plural(cases, 'case')} · not run yet"
    return "".join(
        (
            _frame(x, y, _RW, _RH, level, "reply"),
            _t(px, y + 34, first),
            _level_row(px, y + 64, level),
            _t(px, y + 92, _e(facts)),
            _t(px, y + 114, _change_svg(step.get("change")) if latest else ""),
            "</g>",
        )
    )


def _unreached(step: dict) -> bool:
    """A step no saved case reaches: its box and its row say so, whatever runs were read."""
    return _rank(step.get("level")) <= 1 or not _num(step.get("cases"))


def _why(step: dict) -> str:
    return _text(step["why"]) if isinstance(step.get("why"), str) else ""


def _canvas_svg(agent: dict, k: int) -> str:
    name = _text(agent.get("name"), "agent")
    steps = _steps(agent)
    wired = agent.get("wired") is not False
    reply = next((s for s in steps if s.get("kind") == "reply"), None)
    tools = [s for s in steps if s.get("kind") == "tool"] if wired else []
    cx = _W // 2
    out = [
        _t(cx, 22, "input", "m", "middle"),
        _drop(cx, 30, _TOP),
        _reply_box((_W - _RW) / 2, _TOP, agent, reply),
    ]
    bottom = _TOP + _RH
    rows = [tools[i : i + 3] for i in range(0, len(tools), 3)]
    if rows:
        out.append(_wire(cx, bottom, cx, bottom + _ROW_GAP / 2))
    y, buses = bottom + _ROW_GAP, []
    for r, row in enumerate(rows):
        h = _BH + _LINE * (max(len(_wrap(_step_label(s), _NAME_CHARS)) for s in row) - 1)
        bus = y - _ROW_GAP / 2
        buses.append(bus)
        span = len(row) * _BW + (len(row) - 1) * _GAP
        x0 = (_W - span) / 2 if len(rows) == 1 else _MARGIN
        mids = [x0 + i * (_BW + _GAP) + _BW / 2 for i in range(len(row))]
        lo = min([*mids, cx]) if len(rows) == 1 else _RAIL
        hi = max([*mids, cx]) if r == 0 else max(mids)
        out.append(_wire(lo, bus, hi, bus))
        for i, step in enumerate(row):
            out += [_drop(mids[i], bus, y), _tool_box(mids[i] - _BW / 2, y, step, h)]
        y += h + _ROW_GAP
    height = y - _ROW_GAP + 24 if rows else bottom + 24
    if len(rows) > 1:
        out.append(_wire(_RAIL, buses[0], _RAIL, buses[-1]))
    if wired:
        title = f"Canvas of {name}: its reply and {_plural(len(tools), 'tool')}"
    else:
        title = f"Canvas of {name}: found, not wired"
    title += f"; agent level {_level_text(agent.get('level'))}, from its lowest step"
    ranks = [_rank(s.get("level")) for s in steps]
    by_level = ", ".join(f"{ranks.count(r)} at A{r}" for r in range(5, 0, -1) if r in ranks)
    desc = f"Steps by level: {by_level or 'none yet'}. The table below has one row per step."
    return (
        f'<svg class="cv" viewBox="0 0 {_W} {height:g}" width="{_W}" height="{height:g}" '
        f'role="img" aria-labelledby="cv{k}-t cv{k}-d">'
        f'<title id="cv{k}-t">{_e(title)}</title><desc id="cv{k}-d">{_e(desc)}</desc>'
        f"{''.join(out)}</svg>"
    )


def _segments(level: object) -> str:
    return (
        '<svg class="seg" viewBox="0 0 67 11" role="img">'
        f"<title>{_e(_level_text(level))}: {_rank(level)} of 5</title>{_dots_use(level)}</svg>"
    )


def _level_html(level: object) -> str:
    code = level if _rank(level) else "?"
    return f'<span class="lvl">{_segments(level)} <b>{_e(code)}</b> {_e(_level_name(level))}</span>'


def _level_cell(level: object) -> str:
    """A level in a table row, as text: the canvas box above draws its dots."""
    code = level if _rank(level) else "?"
    return f'<b class="lv">{_e(code)}</b>{_sub(_e(_level_name(level)))}'


def _code(value: object) -> str:
    text = _id(value)
    return f"<code>{text}</code>" if text else '<span class="muted">none</span>'


def _builds(a: object, b: object) -> str:
    return f"{_code(a)} → {_code(b)}"


def _sub(body: str) -> str:
    return f"<small>{body}</small>" if body else ""


def _name_list(change: dict, most: int) -> str:
    """Up to `most` case names, regressed ones first in line for a place, then "and N more"."""
    up, down = _names(change.get("improved")), _names(change.get("regressed"))
    n_down = min(len(down), max(most - len(up), (most + 1) // 2))
    shown = [("up", "▲", n) for n in up[: most - n_down]]
    shown += [("down", "▼", n) for n in down[:n_down]]
    items = [f'<li class="{c}">{m} <code>{_id(n)}</code></li>' for c, m, n in shown]
    rest = len(up) + len(down) - len(shown)
    if rest and shown:
        items.append(f'<li class="muted">and {rest} more in canvas.json</li>')
    elif rest:
        items.append(f'<li class="muted">{_plural(rest, "name")} in canvas.json</li>')
    return f'<ul class="names">{"".join(items)}</ul>' if items else ""


def _change_cell(change: object, most: int, builds: tuple = ()) -> str:
    if not isinstance(change, dict):
        return '<span class="muted">first run</span>'
    up, down = len(_names(change.get("improved"))), len(_names(change.get("regressed")))
    head = [f'<span class="up">▲</span> {up} improved'] if up else []
    if down:
        head.append(f'<span class="down">▼</span> {down} regressed')
    d = _num(change.get("passed_both"))
    sub = [f"passed both {_signed(d)}"] if d is not None else []
    pair = (_text(change.get("from_build")), _text(change.get("to_build")))
    if pair != builds:
        sub.append(_builds(*pair))
    lines = "".join(f"<div>{h}</div>" for h in head) or "<div>= same</div>"
    return lines + _sub(" · ".join(sub)) + _name_list(change, most)


def _next_cell(nxt: object) -> str:
    if not isinstance(nxt, dict):
        return '<span class="muted">none at this level</span>'
    cmd = _cmd(nxt.get("command"))
    return _id(nxt.get("text")) + (f"<div>{cmd}</div>" if cmd else "")


def _step_row(step: dict, builds: tuple, names: int) -> str:
    if step.get("kind") == "reply":
        label = "its reply"
    else:
        label = f"<code>{_id(_step_label(step))}</code>{_sub(_e(_mode(step)))}"
    cases = _num(step.get("cases")) or 0
    latest = _dict(step.get("latest"))
    if _unreached(step):
        last = changed = f'<span class="muted">{UNREACHED}</span>'
    else:
        if latest:
            p, _, _, n = _counts(latest)
            last = f"{p} of {n} passed both{_sub(_e(_spread(latest)))}"
        else:
            last = '<span class="muted">not run yet</span>'
        changed = _change_cell(step.get("change"), names, builds)
    cells = (
        label,
        _level_cell(step.get("level")),
        _id(_why(step)),
        str(cases),
        last,
        changed,
        _next_cell(step.get("next")),
    )
    return "<tr>" + "".join(f"<td>{c}</td>" for c in cells) + "</tr>"


def _table(cls: str, columns: tuple, rows: str) -> str:
    head = "".join(f'<th scope="col">{h}</th>' for h, _ in columns)
    return (
        f'<div class="scroll"><table class="{cls}"><thead><tr>{head}</tr></thead>'
        f"<tbody>{rows}</tbody></table></div>"
    )


def _unwired_row(agent: dict, label: str) -> str:
    wire = {
        "text": "A break round wires it first",
        "command": f"/evals++ break {_text(agent.get('name'), 'agent')}",
    }
    unreached = f'<td><span class="muted">{UNREACHED}</span></td>'
    return (
        f"<tr><td>{label}</td><td>" + _level_cell(agent.get("level") or "A1") + "</td>"
        "<td>found in the code, not wired</td><td>0</td>"
        + unreached
        + unreached
        + f"<td>{_next_cell(wire)}</td></tr>"
    )


def _steps_table(agent: dict, fit: _Fit) -> str:
    steps = _steps(agent)
    if agent.get("wired") is False and not steps:
        rows = _unwired_row(agent, "the agent")
    else:
        change = _dict(agent.get("change"))
        builds = (_text(change.get("from_build")), _text(change.get("to_build"))) if change else ()
        rows = "".join(_step_row(s, builds, fit.step_names) for s in steps)
    return _table("steps", _STEPS_COLUMNS, rows)


def _unwired_rows(agents: list[dict]) -> str:
    """Unwired agents past the first few, one row each, on a page that would pass PAGE_LIMIT."""
    rows = "".join(_unwired_row(a, f"<code>{_id(a.get('name'), 'agent')}</code>") for a in agents)
    return (
        f'<article class="agent"><div class="agent-head"><h3>And {len(agents)} more '
        f"{'agent' if len(agents) == 1 else 'agents'} found, not wired</h3></div>"
        '<p class="lede">One row each, so this page stays under 200 KB. Each counts as one step '
        f"at A1 until a break round wires it.</p>{_table('steps', _STEPS_COLUMNS, rows)}</article>"
    )


def _agent_note(agent: dict) -> str:
    if agent.get("wired") is False:
        return "found, not wired"
    low = _lowest(agent)
    n = len(_steps(agent))
    if not low:
        return "no steps"
    return f"lowest step: {_step_label(low)} · {_plural(n, 'step')}"


def _agent_section(agent: dict, k: int, fit: _Fit) -> str:
    return (
        f'<article class="agent" id="agent-{k}"><div class="agent-head">'
        f"<h3><code>{_id(agent.get('name'), 'agent')}</code></h3>"
        f"{_level_html(agent.get('level'))}"
        f'<span class="muted">{_id(_agent_note(agent))}</span></div>'
        f'<figure class="panel">{_canvas_svg(agent, k)}</figure>'
        f"<h4>Steps</h4>{_steps_table(agent, fit)}</article>"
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
        f"Evals++ {_e(canvas.get('version'))}",
    ]
    items = (
        "".join(
            f"<li><div><code>{_id(a.get('name'), 'agent')}</code>{_sub(_id(_agent_note(a)))}</div>"
            f"{_level_html(a.get('level'))}</li>"
            for a in _agents(canvas)
        )
        or '<li class="muted">No agent found yet.</li>'
    )
    return (
        '<header id="head"><div class="eyebrow">Evals++ report</div>'
        f"<h1>{_id(canvas.get('repo'), 'this repo')}</h1>"
        f'<p class="meta">{" · ".join(meta)}</p><div class="summary">'
        '<div class="card cov"><div class="label">Coverage</div>'
        f'<div class="big">{percent}%</div>'
        f'<p class="muted">{covered} of {_plural(steps, "step")} reached by a saved case</p>'
        f"{_badge(percent, standalone=False)}</div>"
        '<div class="card"><div class="label">Agents, each at its lowest step</div>'
        f'<ul class="agents">{items}</ul></div></div></header>'
    )


def _runs_row(agent: dict, names: int) -> str:
    latest, prev = _dict(agent.get("latest_run")), _dict(agent.get("previous_run"))
    covered, total = _coverage(agent)
    name = f"<code>{_id(agent.get('name'), 'agent')}</code>"
    if agent.get("wired") is False:
        name += _sub("not wired")
    cov = f"{covered} of {_plural(total, 'step')}"
    if agent.get("wired") is False:
        quiet = f'<span class="muted">{UNREACHED}</span>'
        cells = (name, quiet, quiet, quiet, cov, quiet, quiet)
    elif not latest:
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
            pair = (_text(change.get("from_build")), _text(change.get("to_build")))
            changed = _change_cell(change, names, pair)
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


def _runs_section(canvas: dict, fit: _Fit) -> str:
    agents = _agents(canvas)
    if any(_dict(a.get("previous_run")) for a in agents):
        lede = "Each agent's latest run against the run before it, case by case."
    else:
        lede = "First run: there is no earlier run to compare with yet."
    rows = "".join(_runs_row(a, fit.agent_names) for a in agents)
    return (
        '<section id="change"><h2>This run against the last</h2>'
        f'<p class="lede">{lede}</p>{_table("runs", _RUNS_COLUMNS, rows)}</section>'
    )


def _next_section(canvas: dict) -> str:
    items = []
    for i, item in enumerate((x for x in canvas.get("next") or [] if isinstance(x, dict)), 1):
        n = _num(item.get("n")) or i
        items.append(
            f'<li><span class="n">{n}</span><span class="what">{_id(item.get("text"))}</span>'
            f"{_cmd(item.get('command'))}</li>"
        )
    if items:
        body = f'<ol class="next">{"".join(items)}</ol>'
    elif _all_kept(canvas):
        body = f'<p class="lede">{ALL_KEPT} It is the top level this version reaches.</p>'
    else:
        body = f'<p class="lede">{NONE_LISTED} Each step\'s level is in its table above.</p>'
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
    version, schema = _e(canvas.get("version")), _e(canvas.get("schema"))
    return (
        f'<footer id="foot"><p class="sent">{FOOT}</p>'
        f'<p class="muted">Evals++ {version} · canvas schema {schema} · {when}</p></footer>'
    )


def html_report(canvas: dict) -> str:
    """`evals/report.html`: one self-contained page that loads nothing from anywhere.

    A page that would pass PAGE_LIMIT is drawn again with less in it (see _FITS), each cut
    saying how much it left out; a page under the limit is drawn in full.
    """
    for fit in _FITS:
        page = _page(canvas, fit)
        if len(page.encode("utf-8")) < PAGE_LIMIT:
            break
    return page


def _page(canvas: dict, fit: _Fit) -> str:
    agents = _agents(canvas)
    rest = []
    if fit.unwired_drawn is not None:
        unwired = [a for a in agents if a.get("wired") is False and not _steps(a)]
        rest = unwired[fit.unwired_drawn :]
        folded = {id(a) for a in rest}
        agents = [a for a in agents if id(a) not in folded]
    body = "".join(_agent_section(a, k, fit) for k, a in enumerate(agents, 1)) or (
        '<p class="lede">No agent found yet.</p>'
    )
    if rest:
        body += _unwired_rows(rest)
    return (
        '<!doctype html>\n<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta name="color-scheme" content="light">'
        f"<title>Evals++ report: {_e(canvas.get('repo'), 'this repo')}</title>"
        f"<style>{_CSS}</style></head><body>{_dot_defs()}<main>"
        f"{_head(canvas)}"
        '<section id="canvas"><h2>The canvas</h2><p class="lede">Each agent\'s steps: its reply, '
        "then each tool it can call. A dashed box is a step no saved case reaches yet.</p>"
        f"{body}</section>"
        f"{_runs_section(canvas, fit)}{_next_section(canvas)}{_levels_section(canvas)}"
        f"{_foot(canvas)}</main></body></html>\n"
    )


def entry_file(canvas: dict) -> str:
    """`evals/AGENTS.md`: where an agent with no memory starts. Its first line is MARKER."""

    def tick(text: str) -> str:
        return "`" + text.replace("`", "'") + "`"

    cov = _dict(canvas.get("coverage"))
    covered, steps = _num(cov.get("covered")) or 0, _num(cov.get("steps")) or 0
    build, version = _text(canvas.get("build")), _text(canvas.get("version"))
    lines = [
        MARKER,
        "# Evals++ in this folder",
        "",
        "This folder holds this repo's eval cases and the latest Evals++ report, as plain files.",
        "An agent with no memory of earlier runs can start here.",
        "",
        "## Latest report",
        "",
        f"- {_when(canvas.get('generated_at'))}, "
        f"repo {tick(_text(canvas.get('repo'), 'unknown'))}, "
        f"build {tick(build) if build else 'unknown'}, Evals++ {version}.",
        f"- Coverage: {_percent(canvas)}%, {covered} of {_plural(steps, 'step')} reached by a "
        "saved case.",
        f"- Each agent's level, from its lowest step ({PROVISIONAL[:-1]}):",
    ]
    agents = _agents(canvas)
    for a in agents[:_ENTRY_AGENTS]:
        level = a.get("level")
        lines.append(
            f"  - {tick(_text(a.get('name'), 'agent'))}: {_dots(level)} {_level_text(level)}, "
            f"{_agent_note(a)}"
        )
    if len(agents) > _ENTRY_AGENTS:
        lines.append(f"  - and {len(agents) - _ENTRY_AGENTS} more: see `report.html`.")
    if not agents:
        lines.append("  - no agent found yet")
    lines += ["", "## Next", ""]
    items = [x for x in canvas.get("next") or [] if isinstance(x, dict)][:3]
    for i, item in enumerate(items, 1):
        cmd, text = _text(item.get("command")), _text(item.get("text"))
        lines.append(f"{i}. {text}: {tick(cmd)}" if cmd else f"{i}. {text}")
    if not items:
        lines.append(ALL_KEPT if _all_kept(canvas) else f"{NONE_LISTED} See `report.html`.")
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


def _columns_css(cls: str, columns: tuple) -> tuple[str, str]:
    """Each column's width on a wide screen, and its label on a narrow one's card."""
    widths = "".join(
        f".{cls} th:nth-child({i}){{width:{w}%}}" for i, (_, w) in enumerate(columns, 1)
    )
    labels = "".join(
        f'.{cls} td:nth-child({i})::before{{content:"{h}"}}'
        for i, (h, _) in enumerate(columns[1:], 2)
    )
    return widths, labels


_CSS = """
:root{--ink:#1f2328;--muted:#59636e;--line:#d8dee4;--soft:#eaeef2;--panel:#f6f8fa;
--accent:#3451b2;--accent-soft:#eef1fb;--up:#1a7f37;--down:#b42318}
*{box-sizing:border-box}
html{background:#fff}
body{margin:0;color:var(--ink);font:15px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",
Roboto,"Helvetica Neue",Arial,sans-serif;-webkit-font-smoothing:antialiased}
main{max-width:1180px;margin:0 auto;padding:56px 36px 48px;overflow-wrap:break-word}
.defs{position:absolute;overflow:hidden}
code,.cmd,.cv .n{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,"Liberation Mono",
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
.muted,small{color:var(--muted)}
small{display:block;font-size:13px;margin-top:3px}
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
.lvl b,.lv{color:var(--accent)}
.seg{display:block;flex:none;width:64px;height:10.5px}
section{margin-top:56px}
.agent{margin-top:28px}
.agent+.agent{margin-top:48px;padding-top:40px;border-top:1px solid var(--soft)}
.agent-head{display:flex;flex-wrap:wrap;align-items:center;gap:10px 18px;margin-bottom:14px}
.panel{margin:0;background:var(--panel);border:1px solid var(--line);border-radius:14px;
padding:22px 18px}
.cv{display:block;width:100%;height:auto;max-width:936px;margin:0 auto}
.cv text{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Helvetica Neue",Arial,
sans-serif;font-size:13px;fill:var(--ink)}
.cv .n{font-size:14.5px;font-weight:650}
.cv .m{fill:var(--muted);font-size:12.5px}
.cv .l{font-size:13px}
.cv .c{fill:var(--accent);font-weight:700}
.cv .up{fill:var(--up)}
.cv .down{fill:var(--down)}
.cv .box{fill:#fff;stroke:#c9d1d9;stroke-width:1.2}
.cv .box.a1{fill:#fbfcfd;stroke:#8c959f;stroke-width:1.4}
.cv .wire{stroke:#aab4be;stroke-width:1.5;fill:none}
.scroll{overflow-x:auto}
table{width:100%;border-collapse:collapse;font-size:14px}
.steps,.runs{table-layout:fixed}
th{text-align:left;font-size:11.5px;text-transform:uppercase;letter-spacing:.07em;
color:var(--muted);font-weight:650;padding:8px 10px;border-bottom:1px solid var(--line);
vertical-align:bottom}
td{padding:12px 10px;border-bottom:1px solid var(--soft);vertical-align:top}
.steps td,.runs td{overflow-wrap:anywhere}
td:first-child,th:first-child{padding-left:2px}
td small,td .names{font-size:.93em}
.up{color:var(--up)}
.down{color:var(--down)}
.names{list-style:none;margin:6px 0 0;padding:0;font-size:13px}
.names li{display:flex;gap:.4em;margin-top:2px}
.names code{color:var(--ink)}
.cmd{display:inline-block;max-width:100%;margin-top:5px;background:var(--accent-soft);
color:var(--accent);border-radius:6px;padding:2px 8px;font-size:12.5px;overflow-wrap:anywhere}
td .cmd{font-size:.9em}
.cmd .w{display:inline-block;max-width:100%}
.next{list-style:none;margin:0;padding:0;border-top:1px solid var(--soft)}
.next li{display:grid;grid-template-columns:34px minmax(0,1fr) fit-content(45%);gap:14px;
align-items:center;padding:14px 0;border-bottom:1px solid var(--soft)}
.next .n{display:inline-grid;place-items:center;width:28px;height:28px;border-radius:50%;
background:var(--accent-soft);color:var(--accent);font-weight:700;font-size:13px}
.next .cmd{margin-top:0}
.levels td:first-child{white-space:nowrap}
.levels .seg{display:inline-block;vertical-align:-1px;margin-right:6px}
.note{color:var(--muted);margin-top:14px;max-width:80ch}
.note b{color:var(--ink)}
footer{margin-top:64px;padding-top:20px;border-top:1px solid var(--line);font-size:13.5px}
footer .sent{color:var(--ink);margin-bottom:4px}
WIDTHS
@media screen and (max-width:980px){
.steps,.runs,.steps tbody,.runs tbody,.steps tr,.runs tr,.steps td,.runs td{display:block}
.steps thead,.runs thead{display:none}
.steps tr,.runs tr{border:1px solid var(--line);border-radius:12px;padding:2px 18px;
margin-top:12px}
.steps td,.runs td{position:relative;padding:10px 0 10px 120px;min-height:52px}
.steps td:last-child,.runs td:last-child{border-bottom:0}
.steps td::before,.runs td::before{position:absolute;left:0;top:13px;width:106px;
font-size:11.5px;line-height:1.3;text-transform:uppercase;letter-spacing:.07em;
color:var(--muted);font-weight:650}
.steps td:first-child,.runs td:first-child{padding:14px 0 12px;min-height:0;font-size:15px}
.steps .lv+small{display:inline;margin-left:6px}
LABELS}
@media (max-width:760px){main{padding:32px 18px}.summary{grid-template-columns:1fr}
.agents li{grid-template-columns:1fr}.next li{grid-template-columns:34px minmax(0,1fr)}
.next .cmd{grid-column:2}.panel{padding:14px 8px}}
@media print{main{max-width:none;padding:0}section{margin-top:32px}
.summary{grid-template-columns:minmax(200px,1fr) 2fr}
.agents li{grid-template-columns:minmax(0,1fr) auto}
h2,h3,h4,.lede,.agent-head{break-after:avoid}
.card,.panel,tr,.next li{break-inside:avoid}
.scroll{overflow:visible}
table{font-size:11.5px}th,td{padding:7px 6px}th{font-size:10px;letter-spacing:.04em}}
"""
_STEPS_CSS, _RUNS_CSS = _columns_css("steps", _STEPS_COLUMNS), _columns_css("runs", _RUNS_COLUMNS)
_CSS = _CSS.replace("WIDTHS", _STEPS_CSS[0] + _RUNS_CSS[0]).replace(
    "LABELS", _STEPS_CSS[1] + _RUNS_CSS[1]
)
