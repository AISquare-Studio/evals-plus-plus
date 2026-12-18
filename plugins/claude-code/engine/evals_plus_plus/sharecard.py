"""The share card: one 1200 by 630 SVG drawn from the run's summary, so it holds counts and
names only, never an input or an answer: a repo may be private and a card is posted anywhere."""

from __future__ import annotations

from evals_plus_plus.report import SVG_NS, _e, _num, _plural, _text, _when

W, H = 1200, 630
SANS = "-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,'Helvetica Neue',Arial,sans-serif"
MONO = "ui-monospace,SFMono-Regular,Menlo,Consolas,'Liberation Mono',monospace"
ROWS = 3


def _fit(text: str, n: int) -> str:
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def _t(x: float, y: float, body: str, size: float, fill: str, **kw: str) -> str:
    extra = "".join(f' {k.replace("_", "-")}="{v}"' for k, v in kw.items())
    return f'<text x="{x:g}" y="{y:g}" font-size="{size:g}" fill="{fill}"{extra}>{body}</text>'


def _n(facts: dict, key: str) -> int:
    return _num(facts.get(key)) or 0


def _headline(facts: dict, fix: dict | None) -> tuple[str, str]:
    agent = _fit(_text(facts.get("agent"), "the agent"), 28)
    broke = len(facts.get("failures") or [])
    if not _n(facts, "cases"):
        return f"Evals++ is ready for {agent}.", "Not run yet."
    first = (
        f"It broke {agent} {_plural(broke, 'way')}."
        if broke
        else f"No case broke {agent} in both runs."
    )
    if fix is None:
        return first, ""
    if fix.get("proved") is True:
        return first, "Then it proved the fix."
    return first, "Then it tried a fix."


def _failures(facts: dict, fix: dict | None) -> list[tuple[str, str, str, str, str]]:
    """Up to ROWS failures: their marks before and after a fix, mode or case name, case, step."""
    by = {v.get("case"): v for v in facts.get("verdicts") or [] if isinstance(v, dict)}
    after = (fix or {}).get("cases") or {}
    out = []
    for key in (facts.get("failures") or [])[:ROWS]:
        v = by.get(key, {})
        name = _text(v.get("mode")) or _text(key)
        was = "✗✗" if v.get("verdict") == "failed both runs" else "✓✗"
        got = {"fixed": "✓✓", "still broken": "✗✗"}.get(after.get(key), "")
        out.append((was, got, name, _text(key), _text(v.get("step"), "reply")))
    return out


def card_svg(facts: dict, canvas: dict) -> str:
    """The card, from `summary` and the canvas's date and version: counts and names only."""
    fix = facts.get("fix") if isinstance(facts.get("fix"), dict) else None
    n, p, q = _n(facts, "cases"), _n(facts, "passed_both"), _n(facts, "passed_at_least_once")
    line1, line2 = _headline(facts, fix)
    agent = _fit(_text(facts.get("agent"), "agent"), 40)
    noun = "inputs" if facts.get("drafts") else "cases"
    sub = f"{n} {noun}, each run twice." if n else "No saved case has run yet."
    held = (fix or {}).get("held_back") or {}
    kept = _n(held, "kept")
    if fix is not None and kept:
        sub += (
            f" /evals++ fix tried a fix on a copy, with {_plural(kept, 'case')} it had kept back."
        )
    elif fix is not None:
        sub += " /evals++ fix tried a fix on a copy."
    out = [
        f'<rect width="{W}" height="{H}" fill="#111315"/>',
        f'<rect width="{W}" height="{H}" fill="url(#glow)"/>',
        _t(56, 74, "evals++", 25, "#e8885a", font_weight="700", font_family=MONO),
        _t(178, 74, _e(f"/evals++ on {agent}"), 19, "#9aa3ad", font_family=MONO),
        _t(56, 170, _e(line1), 50, "#f4f5f6", font_weight="750", letter_spacing="-1"),
    ]
    if line2:
        out.append(_t(56, 230, _e(line2), 50, "#8bd17c", font_weight="750", letter_spacing="-1"))
    out.append(_t(56, 282 if line2 else 228, _e(_fit(sub, 96)), 20, "#b8bfc6"))
    rows = _failures(facts, fix)
    top = 312 if line2 else 262
    if rows:
        h = 34 + 60 * len(rows)
        out.append(
            f'<rect x="56" y="{top}" width="586" height="{h}" rx="14" fill="#1a1d20" '
            'stroke="#2c3136"/>'
        )
        for i, (was, got, name, key, step) in enumerate(rows):
            y = top + 48 + 60 * i
            if i:
                out.append(f'<path d="M78 {y - 30}H620" stroke="#2c3136"/>')
            marks = f'<tspan fill="#f2766b">{was}</tspan>'
            if got:
                tone = "#8bd17c" if got == "✓✓" else "#f2766b"
                marks += f'<tspan fill="#7d8590"> → </tspan><tspan fill="{tone}">{got}</tspan>'
            out.append(_t(80, y, marks, 15, "#f2766b", font_family=MONO))
            left = 190 if got else 130
            out.append(_t(left, y, _e(_fit(name, 30 if got else 34)), 19, "#eef0f2"))
            out.append(_t(left, y + 20, _e(_fit(key, 44)), 12.5, "#7d8590", font_family=MONO))
            out.append(
                _t(620, y, _e(_fit(step, 20)), 13.5, "#9aa3ad", font_family=MONO, text_anchor="end")
            )
    else:
        out.append(_t(56, top + 40, "No confirmed failure in this run.", 22, "#b8bfc6"))
    x = 690 if rows else 56
    tone = "#8bd17c"
    if fix is not None and kept and _n(held, "cases"):
        big = f"{_n(held, 'passed_both')} of {_n(held, 'cases')}"
        said = "held-back cases that failed before"
        said2 = f"pass both runs after the fix · {_n(held, 'regressed')} regressed"
    elif fix is not None and kept:
        big, tone = "can't tell", "#b8bfc6"
        said = "held back: could not test this fix,"
        said2 = "none of them failed before"
    elif n:
        big = f"{p} of {n}"
        said = "passed both runs in this run,"
        said2 = f"and {q} of {n} at least once"
    else:
        big, said, said2 = "not run", "no saved case has run yet", ""
    out += [
        _t(x, top + 62, _e(big), 76, tone, font_weight="750", letter_spacing="-2"),
        _t(x, top + 104, _e(said), 17, "#b8bfc6"),
        _t(x, top + 128, _e(said2), 17, "#b8bfc6"),
    ]
    if n and fix is not None and kept:
        out.append(f'<rect x="{x}" y="{top + 158}" width="3" height="30" fill="#8bd17c"/>')
        rate = (
            f'This run: passed both runs <tspan fill="#8bd17c" font-weight="700">{p} of {n}'
            f'</tspan> · at least once <tspan fill="#8bd17c" font-weight="700">{q} of {n}</tspan>'
        )
        out.append(_t(x + 18, top + 180, rate, 18, "#e6e8ea"))
    when = _when(canvas.get("generated_at")).split(",")[0]
    version = _text(canvas.get("version"))
    out += [
        _t(56, 590, "No account. Nothing sent. No file changed without a yes.", 15, "#8b949e"),
        _t(
            W - 56, 590, _e(f"evals++ {version} · {when}"), 14, "#8b949e",
            font_family=MONO, text_anchor="end",
        ),
    ]  # fmt: skip
    label = f"Evals++ share card: {line1} {line2}".strip()
    return (
        f'<svg xmlns="{SVG_NS}" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" '
        f'aria-label="{_e(label)}"><title>{_e(label)}</title>'
        '<defs><radialGradient id="glow" cx="0.95" cy="0" r="0.9">'
        '<stop offset="0" stop-color="#1e3326" stop-opacity=".9"/>'
        '<stop offset="1" stop-color="#111315" stop-opacity="0"/></radialGradient></defs>'
        f'<g font-family="{SANS}">{"".join(out)}</g></svg>\n'
    )
