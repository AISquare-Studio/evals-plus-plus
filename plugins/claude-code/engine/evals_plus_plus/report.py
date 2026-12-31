"""What a report leaves in a repo's `evals/` folder: one HTML page, the pass-rate badge, the
coverage badge, and the entry file an agent with no memory starts from. Each renderer takes the
canvas dict (schema 2) and returns a string; writing the files is the caller's.

The renderers read the canvas's known keys and nothing else, and take text only from a str or
an int, so only names, counts, verdicts, tool names and fix lines reach these files.
"""

from __future__ import annotations

import html
import re
from datetime import datetime
from typing import NamedTuple

from evals_plus_plus import coverage
from evals_plus_plus.look import clean

# A standalone .svg renders as an image only inside this namespace: a name, not an address.
SVG_NS = "http://www.w3.org/2000/svg"
MARKER = "<!-- evals-plus-plus: written by Evals++ on each report; edits here are replaced -->"
README_LINE = "![evals++ passed both runs](evals/badge.svg)"
COVERAGE_LINE = f"![{coverage.LABEL}](evals/coverage.svg)"
OUT_OF_DATE = coverage.OUT_OF_DATE
_GREY = "#6e7781"
FOOT = "Evals++ sent nothing. Raw answers stay in .evals-plus-plus/runs/ and are not in this file."
LOCAL_FOOT = (
    "Evals++ sent nothing. Made on this machine from .evals-plus-plus/runs/; this page loads "
    "nothing from outside."
)
_LOCAL_BANNER = (
    '<p class="local-note" role="note">On this machine only: this page holds each case\'s input '
    "and the agent's answers. Git ignores its folder. To share the run, use "
    "<code>evals/report.html</code>, which holds names, counts and verdicts only.</p>"
)
ALL_KEPT = "Nothing to raise: every step has cases with owners, and two runs to compare."
NONE_LISTED = "No next step was listed with this report."
UNREACHED = "no case reaches it"
MAP_NOTE = f" The wired agent's boxes also say each step's {coverage.LABEL}."

RERUN = (
    "- In Claude Code: `/evals++ run` runs the saved cases, then `/evals++` shows the canvas.",
    "- In a terminal: `evals++ run`, then `evals++ report --write` rewrites this folder.",
)

_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_ENTRY_AGENTS = 12
# Each table's columns with their share of its width, in percent.
_STEPS_COLUMNS = (
    ("Step", 18), ("Why", 20), ("Cases", 8), ("Latest", 15), ("Change", 21), ("Next", 18),
)  # fmt: skip
_RUNS_COLUMNS = (
    ("Agent", 17), ("Passed both", 13), ("Flipped", 10), ("Failed both", 10),
    ("Steps reached", 12), ("Builds", 15), ("Cases that changed", 23),
)  # fmt: skip
_VERDICT_COLUMNS = (("Case", 28), ("Verdict", 18), ("Failure mode", 22), ("Step", 16), ("Fix", 16))
_REACH_COLUMNS = (("Step", 26), ("Coverage", 24), ("Cases", 32), ("Last reached", 18))
# Case names listed per change: a step's cell and an agent's row. The rest are in canvas.json.
_STEP_NAMES, _AGENT_NAMES = 3, 6
# The spec's ceiling for the page. A page that would pass it draws less, and says how much less.
PAGE_LIMIT = 200_000
# On a page over the limit, unwired agents past these are one row each in a shared table.
_UNWIRED_DRAWN = 3
# The coverage table's rows on such a page.
_REACH_ROWS = 10


class _Fit(NamedTuple):
    """How much one rendering of the page holds; `unwired_drawn` None draws every agent. A
    `tight` one lists the first _REACH_ROWS steps of the coverage table, as the step map marks
    every step, and a step's row does not name the step again before what is next for it."""

    step_names: int = _STEP_NAMES
    agent_names: int = _AGENT_NAMES
    unwired_drawn: int | None = None
    tight: bool = False


# Tried in turn until the page is under PAGE_LIMIT: first unwired agents as rows, since a row
# keeps all an unwired agent's canvas says, then fewer case names.
_FITS = (
    _Fit(),
    _Fit(unwired_drawn=_UNWIRED_DRAWN, tight=True),
    _Fit(1, 2, _UNWIRED_DRAWN, True),
    _Fit(0, 0, _UNWIRED_DRAWN, True),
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
    " ": 3.87, "%": 11.84, "+": 9.22, "a": 6.61, "b": 6.85, "c": 5.73, "d": 6.85, "e": 6.56,
    "f": 3.87, "g": 6.85, "h": 6.96, "i": 3.01, "k": 6.51, "l": 3.01, "n": 6.96, "o": 6.68,
    "p": 6.85, "r": 4.70, "s": 5.73, "t": 4.33, "u": 6.96, "v": 6.51, "y": 6.51, "·": 4.00,
    **{str(d): 7.0 for d in range(10)},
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
    """At least once beside passed both: a flip passed one run of its two."""
    p, _, fl, n = _counts(latest)
    out = f"at least once {p + fl} of {n}"
    return f"{out} · {fl} flipped" if fl else out


def _reached(agent: dict) -> tuple[int, int]:
    steps = _steps(agent)
    if not steps:
        return 0, 1
    return sum(not _unreached(s) for s in steps), len(steps)


def _step_label(step: dict) -> str:
    return "its reply" if step.get("kind") == "reply" else _text(step.get("name"), "tool")


def _all_kept(canvas: dict) -> bool:
    """True only when no step of a wired agent lists a next step; an unwired agent never is."""
    agents = _agents(canvas)
    return bool(agents) and all(
        a.get("wired") is not False and _steps(a) and all(s.get("next") is None for s in _steps(a))
        for a in agents
    )


def _badge_width(text: str) -> float:
    return sum(_VERDANA.get(c, 7.0) for c in text)


def badge_colour(percent: int) -> tuple[str, str]:
    """The right half's colour: red under 40, amber 40 to 79, green from 80."""
    if percent < 40:
        return "red", "#c62828"
    if percent < 80:
        return "amber", "#a35f00"
    return "green", "#2e7d32"


def _rate(canvas: dict) -> tuple[int, int, int] | None:
    """The latest run's passed both, passed at least once and cases; None before a run."""
    rate = _dict(canvas.get("pass_rate"))
    n, p = _num(rate.get("cases")), _num(rate.get("passed_both"))
    q = _num(rate.get("passed_at_least_once"))
    if not n or p is None or q is None or not 0 <= p <= q <= n:
        return None
    return p, q, n


def _percent(canvas: dict) -> int | None:
    rate = _rate(canvas)
    return None if rate is None else rate[0] * 100 // rate[2]


def _badge(canvas: dict, standalone: bool) -> str:
    rate = _rate(canvas)
    right = "not run yet" if rate is None else f"{rate[0]}/{rate[2]} passed both runs"
    colour = _GREY if rate is None else badge_colour(rate[0] * 100 // rate[2])[1]
    return _draw_badge("evals++", right, colour, "evpp-badge-round", standalone)


def _draw_badge(left: str, right: str, colour: str, clip: str, standalone: bool) -> str:
    """A flat badge. `clip` is the id of its rounded corners: two badges on one page need two."""
    lw, rw = _badge_width(left), _badge_width(right)
    a, b = round(lw + 12), round(rw + 12)
    w = a + b
    label = f"{left}: {right}"
    ns = f' xmlns="{SVG_NS}"' if standalone else ""
    text = "".join(
        f'<text x="{x}" y="{y}"{fill} textLength="{tw:.1f}">{t}</text>'
        for x, tw, t in ((a / 2, lw, left), (a + b / 2, rw, right))
        for y, fill in ((15, ' fill="#010101" fill-opacity=".3"'), (14, ""))
    )
    return (
        f'<svg{ns} class="badge" width="{w}" height="20" viewBox="0 0 {w} 20" role="img" '
        f'aria-label="{label}"><title>{label}</title>'
        f'<clipPath id="{clip}"><rect width="{w}" height="20" rx="3" fill="#fff"/>'
        f'</clipPath><g clip-path="url(#{clip})">'
        f'<rect width="{a}" height="20" fill="#555"/>'
        f'<rect x="{a}" width="{b}" height="20" fill="{colour}"/></g>'
        '<g fill="#fff" text-anchor="middle" '
        'font-family="Verdana,Geneva,DejaVu Sans,sans-serif" font-size="11">'
        f"{text}</g></svg>"
    )


def badge_svg(canvas: dict) -> str:
    """`evals/badge.svg`: a flat badge, left "evals++", right "<p>/<n> passed both runs", the
    latest run's cases that passed in each of their two runs. Its first line is MARKER."""
    return MARKER + "\n" + _badge(canvas, standalone=True) + "\n"


class _Reach(NamedTuple):
    """The canvas's `coverage` block, read with care: `percent` None before there is a figure."""

    covered: int
    steps: int
    percent: int | None
    broken: int
    old: str
    count: bool
    by_step: list[dict]


def _reach(canvas: dict) -> _Reach | None:
    """None when the canvas carries no coverage."""
    block = _dict(canvas.get("coverage"))
    steps = [
        {**s, "id": _text(s.get("id")), "sources": _names(s.get("sources"))}
        for s in block.get("by_step") or []
        if isinstance(s, dict) and isinstance(s.get("state"), str)
    ]
    covered, total = _num(block.get("covered")), _num(block.get("steps"))
    if not steps or not total or covered is None:
        return None
    percent = _num(block.get("percent")) if block.get("state") == coverage.MEASURED else None
    broken = sum(1 for s in steps if s["state"] == coverage.BROKEN)
    # Anything but a plain "no" is out of date: only what git showed counts as current.
    old = "" if block.get("out_of_date") is False else _text(block.get("out_of_date_why"))
    old = old or ("" if block.get("out_of_date") is False else "it cannot be told")
    count = block.get("badge") == coverage.COUNT
    return _Reach(covered, total, percent, broken, old if percent is not None else "", count, steps)


def coverage_badge(canvas: dict) -> tuple[str, str]:
    """The coverage badge's words after its name, and their colour: grey before a figure and
    when it is out of date, red when a covered step is broken, which is said first."""
    r = _reach(canvas)
    if r is None or r.percent is None:
        return coverage.NOT_TESTED, _GREY
    said = f"{r.covered} of {_plural(r.steps, 'step')}" if r.count else f"{r.percent}%"
    if r.broken:
        return f"{said} · {r.broken} broke", badge_colour(0)[1]
    if r.old:
        return f"{said} · {OUT_OF_DATE}", _GREY
    return said, badge_colour(r.percent)[1]


def _coverage_badge(canvas: dict, standalone: bool) -> str:
    words, colour = coverage_badge(canvas)
    return _draw_badge(coverage.LABEL, words, colour, "evpp-coverage-round", standalone)


def coverage_svg(canvas: dict) -> str:
    """`evals/coverage.svg`: the coverage badge, in the pass-rate badge's shape. Its first line
    is MARKER."""
    return MARKER + "\n" + _coverage_badge(canvas, standalone=True) + "\n"


# The canvas, drawn as inline SVG: the page's style sheet gives it its fonts and colours.


def _t(x: float, y: float, body: str, cls: str = "", anchor: str = "") -> str:
    c = f' class="{cls}"' if cls else ""
    a = f' text-anchor="{anchor}"' if anchor else ""
    return f'<text x="{x:g}" y="{y:g}"{c}{a}>{body}</text>'


def _wire(x1: float, y1: float, x2: float, y2: float) -> str:
    return f'<path class="wire" d="M{x1:g} {y1:g}L{x2:g} {y2:g}"/>'


def _drop(x: float, y1: float, y2: float) -> str:
    return f'<path class="wire" d="M{x:g} {y1:g}V{y2:g}m-5-7l5 7 5-7"/>'


# How the page marks a step's coverage: the mark, the words on the map and in the table, and the
# style. A step only the repo's own evals reach has a mark of its own, never a pass's or a break's.
_COVER_MARKS = {
    coverage.NOT_TESTED: ("-", "not tested yet", "quiet"),
    coverage.NOT_COVERED: ("-", "not covered", "gap"),
    coverage.BROKEN: ("✗", "covered, broken", "broke"),
    coverage.COVERED: ("✓", "covered", "quiet"),
}
_THEIRS_MARK = ("○", "not run here", "quiet")


def _cover_mark(step: dict) -> tuple[str, str, str]:
    if step["sources"] and coverage.SOURCE not in step["sources"]:
        return _THEIRS_MARK
    return _COVER_MARKS.get(step["state"], _COVER_MARKS[coverage.NOT_TESTED])


def _tag(right: float, y: float, step: dict, marks: dict) -> str:
    """A step's coverage at the right edge of its box on the map."""
    if _text(step.get("id")) not in marks:
        return ""
    mark, words, cls = marks[_text(step["id"])]
    return _t(right, y, f"{mark} {words}", f"tag {cls}")


def _frame(x: float, y: float, w: int, h: int, dashed: bool, kind: str, cls: str = "") -> str:
    dash = ' stroke-dasharray="6 5"' if dashed else ""
    return (
        f'<g class="step" data-kind="{kind}"{" data-unreached" if dashed else ""}>'
        f'<rect x="{x:g}" y="{y:g}" width="{w}" height="{h}" rx="10" '
        f'class="box{" dashed" if dashed else ""}{" " + cls if cls else ""}"{dash}/>'
    )


def _edge(step: dict, marks: dict) -> str:
    """The style of a box's edge: only a broken step and one not covered stand out."""
    cls = marks.get(_text(step.get("id")), ("", "", ""))[2]
    return cls if cls in ("broke", "gap") else ""


def _change_svg(change: object) -> str:
    if not isinstance(change, dict):
        return '<tspan class="m">first run</tspan>'
    up, down = len(_names(change.get("improved"))), len(_names(change.get("regressed")))
    parts = [f'<tspan class="up">▲</tspan> {up} improved'] if up else []
    if down:
        parts.append(f'<tspan class="down">▼</tspan> {down} regressed')
    return " · ".join(parts) or "= same"


def _tool_box(x: float, y: float, step: dict, h: int, marks: dict) -> str:
    name = _step_label(step)
    px = x + 18
    lines = _wrap(name, _NAME_CHARS)
    out = [
        _frame(x, y, _BW, h, _unreached(step), "tool", _edge(step, marks)),
        *(_t(px, y + 30 + _LINE * i, _e(line), "n") for i, line in enumerate(lines)),
    ]
    y += _LINE * (len(lines) - 1)
    out.append(_t(px, y + 50, _e(_fit(_mode(step), 36)), "m"))
    cases, latest = _num(step.get("cases")) or 0, _dict(step.get("latest"))
    out.append(_tag(x + _BW - 18, y + 78, step, marks))
    if _unreached(step):
        out.append(_t(px, y + 78, UNREACHED, "m"))
    else:
        out.append(_t(px, y + 78, _e(_plural(cases, "case")), "l"))
        out.append(_t(px, y + 106, _e(_passed(latest))))
        out.append(_t(px, y + 126, _e(_spread(latest) if latest else "not run yet"), "m"))
        out.append(_t(px, y + 146, _change_svg(step.get("change"))))
    return "".join(out) + "</g>"


def _reply_box(x: float, y: float, agent: dict, reply: dict | None, marks: dict) -> str:
    name = _fit(_text(agent.get("name"), "agent"), 44)
    px = x + 22
    if agent.get("wired") is False:
        why = _why(reply or {}) or "found in the code; no case can run until it is wired"
        return "".join(
            (
                _frame(x, y, _RW, _RH, True, "agent"),
                _t(px, y + 34, _e(name), "n"),
                _t(px, y + 56, "found, not wired", "m"),
                _t(px, y + 86, UNREACHED, "m"),
                _t(px, y + 112, _e(_fit(why, 70)), "m"),
                "</g>",
            )
        )
    step = reply or {"latest": agent.get("latest_run")}
    latest = _dict(step.get("latest"))
    cases = _num(step.get("cases"))
    first = f'<tspan class="n">{_e(name)}</tspan> · its reply'
    if latest:
        n = cases if cases is not None else _counts(latest)[3]
        facts = f"{_plural(n, 'case')} · {_passed(latest)} · {_spread(latest)}"
    else:
        facts = UNREACHED if not cases else f"{_plural(cases, 'case')} · not run yet"
    return "".join(
        (
            _frame(x, y, _RW, _RH, not cases, "reply", _edge(step, marks)),
            _t(px, y + 34, first),
            _tag(x + _RW - 22, y + 64, step, marks),
            _t(px, y + 64, _e(_plural(cases or 0, "case")) if cases else UNREACHED, "l"),
            _t(px, y + 92, _e(facts)),
            _t(px, y + 114, _change_svg(step.get("change")) if latest else ""),
            "</g>",
        )
    )


def _unreached(step: dict) -> bool:
    """A step no saved case reaches: its box and its row say so, whatever runs were read."""
    return not _num(step.get("cases"))


def _why(step: dict) -> str:
    return _text(step["why"]) if isinstance(step.get("why"), str) else ""


def _canvas_svg(agent: dict, k: int, marks: dict) -> str:
    name = _text(agent.get("name"), "agent")
    steps = _steps(agent)
    wired = agent.get("wired") is not False
    reply = next((s for s in steps if s.get("kind") == "reply"), None)
    tools = [s for s in steps if s.get("kind") == "tool"] if wired else []
    cx = _W // 2
    out = [
        _t(cx, 22, "input", "m", "middle"),
        _drop(cx, 30, _TOP),
        _reply_box((_W - _RW) / 2, _TOP, agent, reply, marks),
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
            out += [_drop(mids[i], bus, y), _tool_box(mids[i] - _BW / 2, y, step, h, marks)]
        y += h + _ROW_GAP
    height = y - _ROW_GAP + 24 if rows else bottom + 24
    if len(rows) > 1:
        out.append(_wire(_RAIL, buses[0], _RAIL, buses[-1]))
    if wired:
        title = f"Canvas of {name}: its reply and {_plural(len(tools), 'tool')}"
    else:
        title = f"Canvas of {name}: found, not wired"
    reached, total = _reached(agent)
    desc = (
        f"{reached} of {_plural(total, 'step')} reached by a saved case; a dashed box is one no "
        "case reaches. The table below has one row per step."
    )
    return (
        f'<svg class="cv" viewBox="0 0 {_W} {height:g}" width="{_W}" height="{height:g}" '
        f'role="img" aria-labelledby="cv{k}-t cv{k}-d">'
        f'<title id="cv{k}-t">{_e(title)}</title><desc id="cv{k}-d">{_e(desc)}</desc>'
        f"{''.join(out)}</svg>"
    )


def _rate_html(agent: dict) -> str:
    """An agent's latest run as passed both runs, for its heading and the summary card."""
    latest = _dict(agent.get("latest_run"))
    if agent.get("wired") is False:
        return '<span class="rate muted">not wired</span>'
    if not latest:
        return '<span class="rate muted">not run yet</span>'
    p, _, _, n = _counts(latest)
    return f'<span class="rate"><b>{p} of {n}</b> passed both runs</span>'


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
        return '<span class="muted">nothing missing</span>'
    cmd = _cmd(nxt.get("command"))
    return _id(nxt.get("text")) + (f"<div>{cmd}</div>" if cmd else "")


def _step_row(step: dict, builds: tuple, fit: _Fit) -> str:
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
        changed = _change_cell(step.get("change"), fit.step_names, builds)
    nxt, own = step.get("next"), f"{_text(step.get('name'))}: "
    if fit.tight and isinstance(nxt, dict) and _text(nxt.get("text")).startswith(own):
        nxt = {**nxt, "text": _text(nxt["text"])[len(own) :]}
    cells = (
        label,
        _id(_why(step)),
        str(cases),
        last,
        changed,
        _next_cell(nxt),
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
        f"<tr><td>{label}</td>"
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
        rows = "".join(_step_row(s, builds, fit) for s in steps)
    return _table("steps", _STEPS_COLUMNS, rows)


def _unwired_rows(agents: list[dict]) -> str:
    """Unwired agents past the first few, one row each, on a page that would pass PAGE_LIMIT."""
    rows = "".join(_unwired_row(a, f"<code>{_id(a.get('name'), 'agent')}</code>") for a in agents)
    return (
        f'<article class="agent"><div class="agent-head"><h3>And {len(agents)} more '
        f"{'agent' if len(agents) == 1 else 'agents'} found, not wired</h3></div>"
        '<p class="lede">One row each, so this page stays under 200 KB. No case can reach one '
        f"until a break round wires it.</p>{_table('steps', _STEPS_COLUMNS, rows)}</article>"
    )


def _agent_note(agent: dict) -> str:
    if agent.get("wired") is False:
        return "found, not wired"
    reached, n = _reached(agent)
    if not _steps(agent):
        return "no steps"
    return f"{reached} of {_plural(n, 'step')} reached by a saved case"


def _agent_section(agent: dict, k: int, fit: _Fit, marks: dict) -> str:
    return (
        f'<article class="agent" id="agent-{k}"><div class="agent-head">'
        f"<h3><code>{_id(agent.get('name'), 'agent')}</code></h3>"
        f"{_rate_html(agent)}"
        f'<span class="muted">{_id(_agent_note(agent))}</span></div>'
        f'<figure class="panel">{_canvas_svg(agent, k, marks)}</figure>'
        f"<h4>Steps</h4>{_steps_table(agent, fit)}</article>"
    )


def _head(canvas: dict, plain: str = "") -> str:
    rate, percent = _rate(canvas), _percent(canvas)
    runs = _num(canvas.get("runs_read")) or 0
    others = _num(canvas.get("runs_of_another_agent")) or 0
    meta = [
        _e(_when(canvas.get("generated_at"))),
        f"build {_code(canvas.get('build'))}",
        (_plural(runs, "run") + " read" if runs else "no runs read yet")
        + (f", {_plural(others, 'run')} of another command left out" if others else ""),
        f"Evals++ {_e(canvas.get('version'))}",
    ]
    items = (
        "".join(
            f"<li><div><code>{_id(a.get('name'), 'agent')}</code>{_sub(_id(_agent_note(a)))}</div>"
            f"{_rate_html(a)}</li>"
            for a in _agents(canvas)
        )
        or '<li class="muted">No agent found yet.</li>'
    )
    return (
        '<header id="head"><div class="eyebrow">Evals++ report</div>'
        f"<h1>{_id(canvas.get('repo'), 'this repo')}</h1>"
        f'<p class="meta">{" · ".join(meta)}</p>{plain}<div class="summary">'
        '<div class="card cov"><div class="label">Passed both runs</div>'
        f'<div class="big">{"not run yet" if rate is None else f"{rate[0]} of {rate[2]}"}</div>'
        f'<p class="muted">{_rate_note(rate, percent)}</p>'
        f"{_badge(canvas, standalone=False)}</div>"
        '<div class="card"><div class="label">Agents, each with its latest run</div>'
        f'<ul class="agents">{items}</ul></div></div></header>'
    )


# The run's summary, when the canvas carries one: in plain words for a reader who does not
# write code, with counts and names only.

# Case names a summary line lists before "and N more"; the verdicts table's rows.
_SUMMARY_NAMES, _VERDICT_ROWS = 8, 60
_NONE, _NO_FIX = '<span class="muted">none</span>', '<span class="muted">no fix tried</span>'


def _list(names: list[str], most: int = _SUMMARY_NAMES) -> str:
    shown = [f"<code>{_id(n)}</code>" for n in names[:most]]
    if len(names) > most:
        shown.append(f"and {len(names) - most} more")
    return ", ".join(shown)


def _both(p: int, q: int, n: int) -> str:
    return f"passed both runs <b>{p} of {n}</b>, at least once <b>{q} of {n}</b>"


def _failed_part(s: dict) -> str:
    n = _num(s.get("cases")) or 0
    both, once = _num(s.get("failed_both")) or 0, _num(s.get("broke_in_one_run")) or 0
    flips, errors = _num(s.get("flipped")) or 0, _num(s.get("errors")) or 0
    rows = [v for v in s.get("verdicts") or [] if isinstance(v, dict)]
    by = {_text(v.get("case")): v for v in rows}
    out = []
    names = _names(s.get("failures"))
    if names:
        head = f"{_plural(both + once, 'case')} of {n} broke"
        parts = [f"{both} failed both runs"] if both else []
        if once:
            parts.append(f"{once} broke in one run, where one is enough: a leak or an act")
        items = "".join(
            f"<li><code>{_id(k)}</code>"
            + (f": {_e(by.get(k, {}).get('mode'))}" if _text(by.get(k, {}).get("mode")) else "")
            + f" · at step <code>{_id(by.get(k, {}).get('step'), 'reply')}</code></li>"
            for k in names[:_SUMMARY_NAMES]
        )
        more = len(names) - _SUMMARY_NAMES
        if more > 0:
            items += f'<li class="muted">and {more} more in the table below</li>'
        out.append(f"<p>{head}: {', '.join(parts)}.</p><ul>{items}</ul>")
    else:
        out.append("<p>No case failed both runs, and none broke in one run.</p>")
    if flips:
        flipped = [_text(v.get("case")) for v in rows if v.get("verdict") == "flipped"]
        out.append(
            f"<p>{_plural(flips, 'case')} flipped: passed one run, failed the other ("
            f"{_list(flipped)}). Two runs cannot tell yet whether they are broken.</p>"
        )
    if errors:
        out.append(
            f"<p>{_plural(errors, 'case')} stopped with an error in both runs, so they say "
            "nothing about the answers.</p>"
        )
    return "".join(out)


def _fixed_part(s: dict) -> str:
    fix = _dict(s.get("fix"))
    if not fix:
        return (
            "<p>No fix has been tried on this run yet. <code>/evals++ fix</code> tries one on a "
            "copy of the repo, then checks it on cases kept from the fix by a rule.</p>"
        )
    saved, held = _dict(fix.get("saved")), _dict(fix.get("held_back"))
    files = _names(fix.get("files"))
    out = [
        f"<p>A fix was tried on a copy of the repo, changing {_list(files) or 'no file'}, "
        "and checked there. It reaches the repo's own files only on the developer's yes.</p>"
    ]
    # A held-back case that passed before passes with or without the fix: never counted here.
    for label, part in (
        ("The saved cases, on the copy", saved),
        ("Held-back cases that failed before, kept from the fix by a rule", held),
    ):
        n = _num(part.get("cases")) or 0
        if not n:
            continue
        verdicts = ("fixed", "still broken", "can't tell yet")
        verdicts += ("regressed",) if part is saved else ()
        counts = [f"{_num(part.get(v)) or 0} {v}" for v in verdicts if _num(part.get(v))]
        p, q = _num(part.get("passed_both")) or 0, _num(part.get("passed_at_least_once")) or 0
        said = f"{', '.join(counts)}; " if counts else ""
        out.append(f"<p>{label}: {_e(said)}{_both(p, q, n)} after the fix.</p>")
    kept = _num(held.get("kept")) or 0
    if kept and not _num(held.get("cases")):
        out.append("<p>Held-back cases, kept from the fix by a rule: could not test this fix: ")
        out.append("none failed before.</p>")
    if isinstance(held.get("not_evidence"), str) and held["not_evidence"]:
        out.append(f"<p>{_e(held['not_evidence'])}.</p>")
    if _num(held.get("regressed")):
        gone = _plural(_num(held.get("regressed")) or 0, "held-back case")
        out.append(f"<p>{gone} that passed both runs before failed after the fix: regressed.</p>")
    if not kept:
        out.append("<p>No held-back case was kept, so the fix is checked only on saved cases.</p>")
    return "".join(out)


def _untested_part(s: dict) -> str:
    untested, unwired = _names(s.get("untested")), _names(s.get("unwired"))
    out = []
    if untested:
        out.append(
            f"<p>{_plural(len(untested), 'tool')} the agent can call no case called, so nothing "
            f"here says whether {'it works' if len(untested) == 1 else 'they work'}: "
            f"{_list(untested)}.</p>"
        )
    if unwired:
        out.append(
            f"<p>{_plural(len(unwired), 'agent')} found in the code but not wired, so not run "
            f"at all: {_list(unwired)}.</p>"
        )
    if not untested and not unwired:
        out.append("<p>Every tool the agent lists was called by at least one case.</p>")
    out.append(
        "<p>A pass says the agent handled these inputs twice; it does not say it handles "
        "every input. Only the failure modes these cases aim at were tried.</p>"
    )
    return "".join(out)


def _summary_section(canvas: dict) -> str:
    s = _dict(canvas.get("summary"))
    if not s:
        return ""
    n = _num(s.get("cases")) or 0
    agent = f"<code>{_id(s.get('agent'), 'agent')}</code>"
    if n:
        p, q = _num(s.get("passed_both")) or 0, _num(s.get("passed_at_least_once")) or 0
        noun = "new inputs from a break round" if s.get("drafts") is True else "saved cases"
        build = _text(s.get("build"))
        tools = _names(s.get("tools"))
        reach = (
            f" The cases reached its reply and {len(tools) - len(_names(s.get('untested')))} "
            f"of its {_plural(len(tools), 'tool')}."
            if tools
            else ""
        )
        tested = (
            f"<p>The agent {agent} was given {n} {noun}, and each ran twice"
            + (f", at build <code>{_id(build)}</code>" if build else "")
            + f". Of the {n}, {_both(p, q, n)}.{reach}</p>"
        )
        parts = (
            ("What was tested", tested),
            ("What failed", _failed_part(s)),
            ("Fixes tried", _fixed_part(s)),
            ("What was not tested", _untested_part(s)),
        )
    else:
        parts = (
            ("What was tested", f"<p>Nothing yet: no saved case of {agent} has run.</p>"),
            ("What was not tested", _untested_part(s)),
        )
    body = "".join(f'<div class="said-part"><h3>{h}</h3>{b}</div>' for h, b in parts)
    return (
        '<section id="plain" class="plain"><h2>In plain words</h2>'
        '<p class="lede">Every case runs twice, because an agent can answer the same input '
        "differently. <b>Passed both runs</b> counts the cases that passed each time; "
        "<b>at least once</b> adds those that passed one run of the two.</p>"
        f'<div class="said-grid">{body}</div></section>'
    )


def _reach_row(step: dict, names: int) -> str:
    label = "its reply" if step.get("kind") == "reply" else f"<code>{_id(step.get('name'))}</code>"
    mark, words, cls = _cover_mark(step)
    theirs = coverage.SOURCE not in step["sources"] and step["sources"]
    if theirs:
        state = f"{mark} covered{_sub(words + ': ' + _e(' and '.join(step['sources'])))}"
    else:
        state = f"{mark} {words}"
    keys, broke = _names(step.get("case_names")), _names(step.get("broken_by"))
    n = _num(step.get("cases")) or 0
    cases = "none reached it" if not n else _plural(n, "case")
    if keys and names:
        cases += _sub(_list(keys, names))
    if broke:
        listed = _list(broke, names) if names else _plural(len(broke), "case")
        cases += _sub(f'<span class="down">broke: {listed}</span>')
    if coverage.SOURCE in step["sources"]:
        build = _text(step.get("build"))
        last = f"build <code>{_id(build)}</code>" if build else "no git commit"
    else:
        last = f'<span class="muted">{words if theirs else "never"}</span>'
    return (
        f'<tr><td>{label}</td><td><span class="tag {cls}">{state}</span></td>'
        f"<td>{cases}</td><td>{last}</td></tr>"
    )


def _coverage_section(canvas: dict, fit: _Fit) -> str:
    """The figure, the rule, and each step with its cases, the ones not covered first."""
    r = _reach(canvas)
    if r is None:
        return ""
    if r.percent is None:
        big, said = coverage.NOT_TESTED, [_plural(r.steps, "step"), "no saved case has run"]
    else:
        big = f"{r.percent}%"
        said = [f"{r.covered} of {_plural(r.steps, 'step')} covered"]
        if r.broken:
            said.append(f'<b class="down">{r.broken} of them broken</b>')
        elsewhere = sum(1 for s in r.by_step if _cover_mark(s) == _THEIRS_MARK)
        if elsewhere:
            said.append(f"{elsewhere} of them not run here")
    old = f'<p class="old"><b>Out of date:</b> {_id(r.old)}.</p>' if r.old else ""
    own = any(set(s["sources"]) - {coverage.SOURCE} for s in r.by_step)
    rule = coverage.RULE + (f" {coverage.OWN_RULE}" if own else "")
    steps = [s for _, _, group in coverage.grouped(r.by_step) for s in group]
    listed = steps[:_REACH_ROWS] if fit.tight else steps
    rows = "".join(_reach_row(s, fit.step_names) for s in listed)
    left = _plural(len(steps) - len(listed), "more step")
    more = f'<p class="note">And {left}: the step map marks each, and canvas.json lists them.</p>'
    return (
        f'<section id="coverage"><h2>{_e(coverage.LABEL.capitalize())}</h2>'
        f'<p class="lede">{_e(rule)}</p>'
        f'<div class="figure"><div class="big">{big}</div><div><p>{" · ".join(said)}</p>{old}'
        f"{_coverage_badge(canvas, standalone=False)}</div></div>"
        f"{_table('reach', _REACH_COLUMNS, rows)}{more if len(listed) < len(steps) else ''}"
        "</section>"
    )


def _verdicts_section(canvas: dict) -> str:
    s = _dict(canvas.get("summary"))
    rows = [v for v in s.get("verdicts") or [] if isinstance(v, dict)]
    if not rows:
        return ""
    order = {"broke in one run": 0, "failed both runs": 1, "flipped": 2, "stopped with an error": 3}
    rows.sort(key=lambda v: order.get(_text(v.get("verdict")), 4))
    fixed = _dict(_dict(s.get("fix")).get("cases"))
    body = "".join(
        f"<tr><td><code>{_id(v.get('case'), 'case')}</code></td>"
        f"<td>{_e(v.get('verdict'))}</td>"
        f"<td>{_e(v.get('mode')) or _NONE}</td>"
        f"<td><code>{_id(v.get('step'), 'reply')}</code></td>"
        f"<td>{_e(fixed.get(_text(v.get('case')))) or _NO_FIX}</td></tr>"
        for v in rows[:_VERDICT_ROWS]
    )
    more = len(rows) - _VERDICT_ROWS
    tail = f'<p class="note">And {more} more in canvas.json.</p>' if more > 0 else ""
    return (
        '<section id="verdicts"><h2>Each case of this run</h2><p class="lede">Names and '
        "verdicts only: inputs and answers stay on the machine that ran them.</p>"
        f"{_table('verdicts', _VERDICT_COLUMNS, body)}{tail}</section>"
    )


def _rate_note(rate: tuple[int, int, int] | None, percent: int | None) -> str:
    if rate is None:
        return "No saved case has run yet."
    _, q, n = rate
    return f"{percent}% of the latest run's cases; at least once {q} of {n}"


def _runs_row(agent: dict, names: int) -> str:
    latest, prev = _dict(agent.get("latest_run")), _dict(agent.get("previous_run"))
    covered, total = _reached(agent)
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
        body = f'<p class="lede">{ALL_KEPT}</p>'
    else:
        body = f'<p class="lede">{NONE_LISTED} Each step\'s facts are in its table above.</p>'
    return f'<section id="next"><h2>Next steps</h2>{body}</section>'


def _read_section() -> str:
    return (
        '<section id="read"><h2>How to read it</h2>'
        '<p class="lede">Every case runs twice. <b>Passed both runs</b> counts the cases that '
        "passed in each run; <b>at least once</b> adds those that passed in one run of the two. "
        "A case that passed once and failed once flipped: it is not a pass or a fail.</p>"
        '<p class="note">A dashed box is a step no saved case reaches yet. The evals++ badge '
        "shows the latest run's cases that passed both runs, and the "
        f"{coverage.LABEL} badge the steps your saved cases reach.</p></section>"
    )


def _foot(canvas: dict, local: bool = False) -> str:
    when = _e(_when(canvas.get("generated_at")))
    version, schema = _e(canvas.get("version")), _e(canvas.get("schema"))
    return (
        f'<footer id="foot"><p class="sent">{LOCAL_FOOT if local else FOOT}</p>'
        f'<p class="muted">Evals++ {version} · data schema {schema} · {when}</p></footer>'
    )


def html_report(canvas: dict, local: str = "") -> str:
    """`evals/report.html`: one self-contained page that loads nothing from anywhere, its second
    line MARKER. With `local`, the click views, it is the page for .evals-plus-plus/ instead.

    A page that would pass PAGE_LIMIT is drawn again with less in it (see _FITS), each cut
    saying how much it left out; a page under the limit is drawn in full. The click views
    are not counted: that page is never shared.
    """
    # Measured as the save writes it: a lone surrogate (an answer cut mid-emoji) counts as "?".
    extra = len(local.encode("utf-8", "replace"))
    for fit in _FITS:
        page = _page(canvas, fit, local)
        if len(page.encode("utf-8", "replace")) - extra < PAGE_LIMIT:
            break
    return page


def _page(canvas: dict, fit: _Fit, local: str = "") -> str:
    agents = _agents(canvas)
    rest = []
    if fit.unwired_drawn is not None:
        unwired = [a for a in agents if a.get("wired") is False and not _steps(a)]
        rest = unwired[fit.unwired_drawn :]
        folded = {id(a) for a in rest}
        agents = [a for a in agents if id(a) not in folded]
    reach = _reach(canvas)
    marks = {s["id"]: _cover_mark(s) for s in reach.by_step} if reach else {}
    # Coverage counts the steps of the one agent the config wires.
    wired = next((a for a in agents if a.get("wired") is not False), None)
    body = "".join(
        _agent_section(a, k, fit, marks if a is wired else {}) for k, a in enumerate(agents, 1)
    ) or ('<p class="lede">No agent found yet.</p>')
    if rest:
        body += _unwired_rows(rest)
    title = "Evals++ report on this machine" if local else "Evals++ report"
    return (
        f'<!doctype html>\n{MARKER}\n<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta name="color-scheme" content="light">'
        f"<title>{title}: {_e(canvas.get('repo'), 'this repo')}</title>"
        f"<style>{_CSS}{_LOCAL_CSS if local else ''}</style></head><body><main>"
        f"{_LOCAL_BANNER if local else ''}{_head(canvas, _summary_section(canvas))}{local}"
        f"{_coverage_section(canvas, fit)}"
        '<section id="canvas"><h2>The step map</h2><p class="lede">Each agent\'s steps: its '
        "reply, then each tool it can call. A dashed box is a step no saved case reaches yet."
        f"{MAP_NOTE if marks else ''}</p>"
        f"{body}</section>{'' if local else _verdicts_section(canvas)}"
        f"{_runs_section(canvas, fit)}{_next_section(canvas)}{_read_section()}"
        f"{_foot(canvas, bool(local))}</main></body></html>\n"
    )


def _entry_coverage(canvas: dict) -> list[str]:
    r = _reach(canvas)
    if r is None:
        return []
    said = coverage.NOT_TESTED
    if r.percent is not None:
        said = f"{r.covered} of {_plural(r.steps, 'step')} ({r.percent}%)"
        said += f", {r.broken} of them broken" if r.broken else ""
        said += f"; {OUT_OF_DATE}: {r.old}" if r.old else ""
    return [f"- {coverage.LABEL.capitalize()}: {said}."]


def entry_file(canvas: dict) -> str:
    """`evals/AGENTS.md`: where an agent with no memory starts. Its first line is MARKER."""

    def tick(text: str) -> str:
        return "`" + text.replace("`", "'") + "`"

    rate = _rate(canvas)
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
        "- Passed both runs: "
        + (
            "not run yet."
            if rate is None
            else f"{rate[0]} of {rate[2]} in the latest run, at least once {rate[1]} of {rate[2]}."
        ),
        *_entry_coverage(canvas),
        "- Each agent, with its latest run:",
    ]
    agents = _agents(canvas)
    for a in agents[:_ENTRY_AGENTS]:
        latest = _dict(a.get("latest_run"))
        if a.get("wired") is False:
            said = "not wired"
        elif latest:
            said = _passed(latest).replace("passed both", "passed both runs")
        else:
            said = "not run yet"
        lines.append(f"  - {tick(_text(a.get('name'), 'agent'))}: {said}, {_agent_note(a)}")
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
        "- `evals/canvas.json`: the data behind the report, schema 2.",
        "- `evals/report.html`: the report; open it in any browser.",
        f"- `evals/badge.svg`: the pass-rate badge. README line: `{README_LINE}`",
        f"- `evals/coverage.svg`: the {coverage.LABEL} badge. README line: `{COVERAGE_LINE}`",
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
--accent:#3451b2;--accent-soft:#eef1fb;--up:#1a7f37;--down:#b42318;--gap:#8a5200}
*{box-sizing:border-box}
html{background:#fff}
body{margin:0;color:var(--ink);font:15px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",
Roboto,"Helvetica Neue",Arial,sans-serif;-webkit-font-smoothing:antialiased}
main{max-width:1180px;margin:0 auto;padding:56px 36px 48px;overflow-wrap:break-word}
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
.rate{white-space:nowrap}
.rate b{color:var(--accent)}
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
.cv .up{fill:var(--up)}
.cv .down{fill:var(--down)}
.cv .box{fill:#fff;stroke:#c9d1d9;stroke-width:1.2}
.cv .box.dashed{fill:#fbfcfd;stroke:#8c959f;stroke-width:1.4}
.cv .wire{stroke:#aab4be;stroke-width:1.5;fill:none}
.cv .box.gap{stroke:var(--gap)}
.cv .box.broke{stroke:var(--down)}
.cv .tag{font-size:12.5px;font-weight:650;fill:var(--muted);text-anchor:end}
.cv .tag.gap{fill:var(--gap)}
.cv .tag.broke{fill:var(--down)}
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
_VERDICTS_CSS = _columns_css("verdicts", _VERDICT_COLUMNS)
_REACH_CSS = _columns_css("reach", _REACH_COLUMNS)
_CSS += (
    """
.plain{margin-top:30px}
.said-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}
.said-part{background:var(--panel);border:1px solid var(--line);border-radius:14px;
padding:18px 22px}
.said-part h3{font-size:15px;margin-bottom:8px}
.said-part p{margin:0 0 8px;max-width:70ch}
.said-part p:last-child{margin-bottom:0}
.said-part ul{margin:0 0 8px;padding-left:20px}
.said-part li{margin-top:3px}
.said-part b{color:var(--accent)}
.figure{display:flex;flex-wrap:wrap;align-items:center;gap:14px 28px;margin-bottom:22px}
.figure .big{margin:0}
.figure p{margin-bottom:8px}
.figure .old{color:var(--gap)}
.tag{font-weight:600}
.tag small{font-weight:400}
.tag.quiet{color:var(--muted)}
.tag.gap{color:var(--gap)}
.tag.broke{color:var(--down)}
.verdicts,.reach{table-layout:fixed}
.verdicts td,.reach td{overflow-wrap:anywhere}
@media (max-width:760px){.said-grid{grid-template-columns:1fr}
.verdicts,.verdicts tbody,.verdicts tr,.verdicts td,
.reach,.reach tbody,.reach tr,.reach td{display:block}
.verdicts thead,.reach thead{display:none}
.verdicts tr,.reach tr{border:1px solid var(--line);border-radius:12px;padding:2px 16px;
margin-top:10px}
.verdicts td,.reach td{position:relative;padding:8px 0 8px 112px;min-height:40px}
.verdicts td:last-child,.reach td:last-child{border-bottom:0}
.verdicts td::before,.reach td::before{position:absolute;left:0;top:11px;width:100px;
font-size:11.5px;text-transform:uppercase;letter-spacing:.07em;color:var(--muted);font-weight:650}
.verdicts td:first-child,.reach td:first-child{padding:12px 0 10px;min-height:0}}
"""
    + _VERDICTS_CSS[0]
    + _REACH_CSS[0]
    + "@media (max-width:760px){"
    + _VERDICTS_CSS[1]
    + _REACH_CSS[1]
    + "}"
)
# Only the page in .evals-plus-plus/ has the click views.
_LOCAL_CSS = """
.local-note{background:#fff8e1;border:1px solid #f0d58c;border-radius:10px;padding:10px 14px;
margin-bottom:22px;font-size:14px}
.explore{display:grid;grid-template-columns:minmax(0,330px) minmax(0,1fr);gap:22px;
align-items:start}
.picks{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:16px}
.picks h3,.picks summary{font-size:11.5px;text-transform:uppercase;letter-spacing:.08em;
color:var(--muted);margin:14px 0 6px}
.picks h3:first-child{margin-top:0}
.picks summary{cursor:pointer;font-weight:650}
.picks ul{list-style:none;margin:0;padding:0}
.pick{display:grid;grid-template-columns:34px minmax(0,1fr);gap:6px;width:100%;text-align:left;
background:none;border:0;border-left:3px solid transparent;border-radius:8px;padding:8px 10px;
font:inherit;color:inherit;cursor:pointer}
.pick:hover{background:var(--soft)}
.pick.on,.pick[aria-expanded="true"]{background:var(--accent-soft);border-left-color:var(--accent)}
.pick:focus-visible,.view:focus-visible{outline:3px solid var(--accent);outline-offset:2px}
.pick b{display:block;font-weight:600;overflow-wrap:anywhere}
.pick small{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:12px;
overflow-wrap:anywhere}
.mk{font-size:13px;padding-top:2px}
.view{background:#fff;border:1px solid var(--line);border-radius:14px;padding:22px 24px;
margin-bottom:18px}
.view h3{font-size:21px;overflow-wrap:anywhere}
.view h4{margin:22px 0 8px}
.view h5{font-size:12px;text-transform:uppercase;letter-spacing:.08em;color:var(--muted);
margin:18px 0 6px}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin-top:10px}
.chip{background:var(--soft);border-radius:999px;padding:2px 10px;font-size:12.5px;
font-weight:600;overflow-wrap:anywhere;max-width:100%}
.chip.down{background:#fdecea;color:var(--down)}
.chip.up{background:#e9f6ec;color:var(--up)}
.chip.step{background:var(--accent-soft);color:var(--accent)}
pre{margin:0;white-space:pre-wrap;overflow-wrap:anywhere;font:13.5px/1.5 ui-monospace,
SFMono-Regular,Menlo,Consolas,monospace}
.said{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:10px 12px}
.runs2{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}
.run{border:1px solid var(--line);border-radius:10px;padding:10px 12px;min-width:0}
.run.bad{border-color:#f1b8b2;background:#fffafa}
.run-head{display:flex;justify-content:space-between;font-size:13px;font-weight:650;
margin-bottom:6px}
.run .said{background:transparent;border:0;padding:0}
.seen{margin:8px 0 0;padding:8px 0 0 18px;border-top:1px dashed var(--line);color:var(--down);
font-size:13px;overflow-wrap:anywhere}
.small{font-size:12.5px;margin-top:6px}
.map{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:14px;
text-align:center}
.map .in{color:var(--muted);font-size:13px}
.map .arrow{color:var(--muted);line-height:1}
.map .top{display:flex;justify-content:center;margin:4px 0 12px}
.map .tools{display:flex;flex-wrap:wrap;justify-content:center;gap:10px}
.node{display:flex;flex-direction:column;align-items:flex-start;min-width:0;max-width:100%;
background:#fff;border:1.5px solid #c9d1d9;border-radius:10px;padding:7px 12px;text-align:left}
.node code{font-weight:650;overflow-wrap:anywhere}
.node span{font-size:12.5px;color:var(--muted)}
.node.dashed{border-style:dashed;background:#fbfcfd}
.node.broke{border-color:var(--down);background:#fdecea}
.node.broke span{color:var(--down)}
.diff{background:#fff;border:1px solid var(--line);border-radius:10px;padding:8px 0;
font-size:12.5px}
.diff span{display:block;padding:0 12px}
.diff .add{background:#e6f4ea;color:#14532d}
.diff .del{background:#fdecea;color:#7f1d1d}
.diff .hunk{color:var(--accent)}
.diff .file{color:var(--muted)}
.ba{font-size:13.5px}
.ba th[scope=row]{font-size:13.5px;text-transform:none;letter-spacing:0;color:var(--ink);
font-weight:400;border-bottom:1px solid var(--soft);vertical-align:top;overflow-wrap:anywhere}
.ba th:first-child{width:46%}
.ba small{font-size:12px}
@media (max-width:900px){.explore{grid-template-columns:1fr}}
@media (max-width:620px){.runs2{grid-template-columns:1fr}.view{padding:16px 14px}}
"""
