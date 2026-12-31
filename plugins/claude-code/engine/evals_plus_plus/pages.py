"""The report's two pages and its share card, from one run: the scorecard's run and the fix tried
after it, if one was.

`summary` keeps only names, counts and verdicts; the shared page in evals/ and the card are drawn
from it alone. The local page in .evals-plus-plus/, which git ignores, adds each case's input,
the agent's answers, the step that broke and the fix, for the laptop it was made on.
"""

from __future__ import annotations

from pathlib import Path

from evals_plus_plus import report, scorecard, sharecard
from evals_plus_plus.engine import REPEATS, _strict, id_order
from evals_plus_plus.fix import NO_TEST, _not_evidence, broken
from evals_plus_plus.report import _e, _id, _text

HOME = Path(".evals-plus-plus")
FIXES = "fixes"
LOCAL_PAGE, CARD = "report.html", "card.svg"
WHAT_LOCAL = {
    LOCAL_PAGE: "the report with each case's input and answers: for this machine, not to share",
    CARD: "the share card, 1200 by 630: counts and names only",
}
NO_FIX = "no fix tried yet"
# An answer longer than this is cut on the page; the result file keeps it whole.
ANSWER_CHARS = 4000

PASSED, FLIPPED, FAILED = "passed both runs", "flipped", "failed both runs"
ONCE, ERROR = "broke in one run", "stopped with an error"
# The fix's verdicts, as `evals++ fix --prove` writes them.
FIX_VERDICTS = ("fixed", "still broken", "can't tell yet", "regressed", "still passes")


def verdict(case: dict) -> str:
    """A scorecard case's verdict in words. A leak or an act breaks in one run of two."""
    if case["verdict"] == "PASS":
        return PASSED
    if case["once"]:
        return ONCE
    if case["verdict"] == "FLIP":
        return FLIPPED
    return ERROR if case["error"] else FAILED


def _broke(case: dict) -> bool:
    return (case["verdict"] == "FAIL" and not case["error"]) or case["once"]


def _runs(value: object) -> list[bool]:
    return [r for r in value if isinstance(r, bool)] if isinstance(value, list) else []


def _proved(items: list[dict]) -> dict:
    """A fix's cases as counts: each verdict, then passed both runs and at least once after it."""
    after = [_runs(i.get("after")) for i in items]
    out = {"cases": len(items)}
    for v in FIX_VERDICTS:
        out[v] = sum(1 for i in items if i.get("verdict") == v)
    out["passed_both"] = sum(1 for a in after if len(a) >= REPEATS and all(a))
    out["passed_at_least_once"] = sum(1 for a in after if any(a))
    return out


def failed_before(item: dict) -> bool:
    """A held-back case counts for a fix only if it broke on the agent as it was, as the fix's
    own proof counts it; a record without that mark is read from its runs before."""
    said = item.get("evidence")
    return (
        said
        if isinstance(said, bool)
        else broken(_runs(item.get("before")), item.get("one") is True)
    )


def _held_proof(held: list[dict]) -> dict:
    """Held-back cases as proof: counts of those that failed before, the rest named apart."""
    counted = [i for i in held if failed_before(i)]
    idle = [{"before": _runs(i.get("before"))} for i in held if not failed_before(i)]
    out = _proved(counted)
    out["kept"] = len(held)
    out["regressed"] = sum(1 for i in held if i.get("verdict") == "regressed")
    out["not_evidence"] = _not_evidence(idle) if idle else ""
    return out


def _was_proved(fix: dict, saved: list[dict], held: dict) -> bool:
    """Proved: a held-back case that failed before, all of those pass both runs after, nothing
    regressed, and every case the fix was for is fixed."""
    target = fix.get("target")
    if isinstance(target, str):
        aimed = [i for i in saved if i.get("key") == target]
    else:
        aimed = [i for i in saved if broken(_runs(i.get("before")), i.get("one") is True)]
    regressed = held["regressed"] or sum(1 for i in saved if i.get("verdict") == "regressed")
    return (
        held["cases"] > 0
        and held["passed_both"] == held["cases"]
        and not regressed
        and bool(aimed)
        and all(i.get("verdict") == "fixed" for i in aimed)
    )


def latest_fix(folder: Path, run_id: object) -> dict | None:
    """The newest fix proved after this run, from .evals-plus-plus/fixes/; None when none was.

    A fix id and a run id both start with the second they were made, so they sort together."""
    where = folder / HOME / FIXES
    if not isinstance(run_id, str) or not where.is_dir() or where.is_symlink():
        return None
    found = []
    for path in where.glob("*.json"):
        if not path.is_file():  # reading a pipe would wait
            continue
        try:
            data = _strict(path.read_bytes())
        except (OSError, ValueError):
            continue
        fid = data.get("fix_id") if isinstance(data, dict) else None
        ok = isinstance(fid, str) and isinstance(data.get("saved"), list)
        if ok and id_order(fid)[:15] >= id_order(run_id)[:15]:
            found.append((id_order(fid), path.name, data))
    return max(found, key=lambda t: (t[0], t[1]))[2] if found else None


def summary(canvas: dict, card: dict, fix: dict | None) -> dict:
    """What the shared page and the card say: names, counts and verdicts, never an input, an
    answer or a check's seen text."""
    run = card["run"] or {}
    cases = run.get("cases") or []
    tools = list(card["tools"])
    called = {t for c in cases for t in c["calls"]}
    v = [c["verdict"] for c in cases]
    broke = sorted((c for c in cases if _broke(c)), key=lambda c: (not c["harm"], c["n"], c["key"]))
    out = {
        "agent": card["agent"],
        "run_id": run.get("run_id"),
        "build": run.get("build") if run else card["build"],
        "drafts": bool(run.get("drafts")),
        "cases": len(cases),
        "passed_both": v.count("PASS"),
        "passed_at_least_once": v.count("PASS") + v.count("FLIP"),
        "failed_both": sum(1 for c in cases if c["verdict"] == "FAIL" and not c["error"]),
        "broke_in_one_run": sum(1 for c in cases if c["once"]),
        "flipped": sum(1 for c in cases if c["verdict"] == "FLIP" and not c["once"]),
        "errors": sum(1 for c in cases if c["error"]),
        "failures": [c["key"] for c in broke],
        "verdicts": [
            {"case": c["key"], "verdict": verdict(c), "mode": c["mode"], "step": c["step"]}
            for c in cases
        ],
        "tools": tools,
        "untested": [t for t in tools if t not in called] if cases else [],
        "unwired": [
            _text(a.get("name"), "agent")
            for a in canvas.get("agents") or []
            if isinstance(a, dict) and a.get("wired") is False
        ],
        "fix": None,
    }
    if fix is not None:
        saved = [i for i in fix["saved"] if isinstance(i, dict)]
        held = [i for i in fix.get("held_back") or [] if isinstance(i, dict)]
        files = [f for f in fix.get("files") or [] if isinstance(f, str)]
        held_back = _held_proof(held)
        out["fix"] = {
            "fix_id": fix["fix_id"],
            "files": files,
            "saved": _proved(saved),
            "held_back": held_back,
            "proved": _was_proved(fix, saved, held_back),
            "cases": {i["key"]: i.get("verdict") for i in saved if isinstance(i.get("key"), str)},
        }
    return out


def _result_rows(folder: Path, card: dict) -> dict[str, list[dict]]:
    """Each case's rows, run by run, from the result file the scorecard read."""
    run = card["run"]
    if not run:
        return {}
    path = Path(run["file"])
    data = scorecard._load(path if path.is_absolute() else folder / path)
    if data is None:
        return {}
    return {k: [v[r] for r in range(REPEATS)] for k, v in scorecard._rows(data).items()}


def build(folder: Path, canvas: dict, card: dict) -> tuple[dict, dict[str, str]]:
    """The canvas with the run's summary in it, and the files for .evals-plus-plus/: the local
    page and the card. The shared page is drawn from the returned canvas."""
    run_id = card["run"]["run_id"] if card["run"] else None
    fix = latest_fix(folder, run_id)
    facts = summary(canvas, card, fix)
    shared = dict(canvas, summary=facts)
    local = report.html_report(shared, local=explorer(card, fix, _result_rows(folder, card)))
    return shared, {LOCAL_PAGE: local, CARD: sharecard.card_svg(facts, canvas)}


# ----- the click views ----------------------------------------------------------------------


def _marks(runs: list[bool]) -> str:
    if not runs:
        return '<span class="muted">not run</span>'
    return "".join(
        '<span class="up" title="passed">✓</span>' if r else '<span class="down">✗</span>'
        for r in runs
    )


def _pick_marks(case: dict) -> str:
    if case["verdict"] == "PASS":
        return "✓✓"
    return "✗✗" if case["verdict"] == "FAIL" else "✓✗"


def _title(case: dict) -> str:
    return _text(case["mode"]) or _text(case["key"])


def _answer(row: dict) -> str:
    text = row.get("output")
    if not isinstance(text, str) or not text.strip():
        return '<p class="muted">It said nothing.</p>'
    cut = len(text) > ANSWER_CHARS
    body = _e(text[:ANSWER_CHARS])
    more = '<p class="muted">Cut here; the result file keeps the whole answer.</p>' if cut else ""
    return f'<pre class="said">{body}</pre>{more}'


def _seen(row: dict) -> str:
    """What each failed check saw in this run, as the result file says it."""
    out = []
    for c in row.get("checks") or []:
        if isinstance(c, dict) and c.get("passed") is False:
            seen = _text(c.get("seen")) or "failed"
            out.append(f"<li><code>{_e(c.get('type'), 'check')}</code>: {_e(seen)}</li>")
    return f'<ul class="seen">{"".join(out)}</ul>' if out else ""


def _called(row: dict) -> list[str]:
    return [
        _text(c.get("name"))
        for c in row.get("tool_calls") or []
        if isinstance(c, dict) and _text(c.get("name"))
    ]


def _run_box(r: int, row: dict | None) -> str:
    if row is None:
        head = f'<div class="run-head">Run {r}</div>'
        return f'<div class="run">{head}<p class="muted">not kept</p></div>'
    ok = row.get("passed") is True
    state = '<span class="up">✓ passed</span>' if ok else '<span class="down">✗ failed</span>'
    calls = _called(row)
    tools = ", ".join(f"<code>{_id(t)}</code>" for t in calls) if calls else "none"
    return (
        f'<div class="run{"" if ok else " bad"}"><div class="run-head"><span>Run {r}</span>{state}'
        f"</div>{_answer(row)}{_seen(row)}"
        f'<p class="muted small">Tools it called: {tools}</p></div>'
    )


def _step_map(case: dict, tools: list[str], rows: list[dict]) -> str:
    """Input, then the reply, then each listed tool: the step that broke in red, a tool no run of
    this case called dashed."""
    step = case["step"]
    by_run = [set(_called(r)) for r in rows]

    def box(name: str, label: str) -> str:
        runs = [str(i) for i, called in enumerate(by_run, 1) if name in called]
        broke = name == step and case["verdict"] != "PASS"
        if name == "reply":
            said = "✗ broke here" if broke else "answered"
        elif broke:
            said = "✗ broke here" + ("" if runs else ": never called")
        elif runs:
            said = "called in run " + " and ".join(runs)
        else:
            said = "not called"
        cls = "node" + (" broke" if broke else "") + ("" if runs or name == "reply" else " dashed")
        return f'<div class="{cls}"><code>{_id(label)}</code><span>{_e(said)}</span></div>'

    row = "".join(box(t, t) for t in tools)
    tools_html = f'<div class="tools">{row}</div>' if tools else ""
    return (
        '<div class="map" role="group" aria-label="Where it broke">'
        '<div class="in">input</div><div class="arrow" aria-hidden="true">↓</div>'
        f'<div class="top">{box("reply", "reply")}</div>{tools_html}</div>'
    )


def _fix_part(case: dict, fix: dict | None) -> str:
    if fix is None:
        said = f"{NO_FIX.capitalize()}. <code>/evals++ fix</code> tries one on a copy."
        return f'<p class="muted">{said}</p>'
    saved = [i for i in fix["saved"] if isinstance(i, dict)]
    mine = next((i for i in saved if i.get("key") == case["key"]), None)
    diff = fix.get("diff") if isinstance(fix.get("diff"), str) else ""
    lines = []
    for line in diff.splitlines():
        cls = "add" if line.startswith("+") else "del" if line.startswith("-") else ""
        cls = "hunk" if line.startswith("@@") else cls
        cls = "file" if line.startswith(("+++", "---")) else cls
        lines.append(f'<span class="{cls}">{_e(line) or " "}</span>')
    named = [f for f in fix.get("files") or [] if isinstance(f, str)]
    files = ", ".join(f"<code>{_id(f)}</code>" for f in named)
    out = [
        f'<p class="muted">Fix {_e(fix["fix_id"])}, tried on a copy of the repo in '
        f"<code>.evals-plus-plus/try/</code>; it changed {files or 'no file'}. It reaches your "
        "files only on your yes.</p>",
        f'<pre class="diff">{"".join(lines)}</pre>' if lines else "",
        "<h5>Before and after the fix, on the copy</h5>",
    ]
    rows = []

    def row(label: str, name: str, item: dict) -> str:
        before, after = _runs(item.get("before")), _runs(item.get("after"))
        return (
            f'<tr><th scope="row">{name}<small>{label}</small></th><td>{_marks(before)}</td>'
            f"<td>{_marks(after)}</td><td>{_e(item.get('verdict'), 'not run')}</td></tr>"
        )

    if mine is not None:
        rows.append(row("this case", f"<code>{_id(case['key'])}</code>", mine))
    held = [
        i
        for i in fix.get("held_back") or []
        if isinstance(i, dict) and case.get("mode") and i.get("mode_name") == case["mode"]
    ]
    counted = [i for i in held if failed_before(i)]
    rows += [row("held back", _e(i.get("mode_name"), "a held-back case"), i) for i in counted]
    if held and not counted:
        rows.append(row("held back", _e(NO_TEST), {"verdict": "can't tell yet"}))
    if rows:
        out.append(
            '<div class="scroll"><table class="ba"><thead><tr><th scope="col">case</th>'
            '<th scope="col">before</th><th scope="col">after</th><th scope="col">verdict</th>'
            f"</tr></thead><tbody>{''.join(rows)}</tbody></table></div>"
        )
    else:
        out.append('<p class="muted">The fix was not checked on this case.</p>')
    if held:
        out.append(
            '<p class="muted small">Held-back cases were kept from the fix and run twice on the '
            "agent as it was, then twice on the copy. Their inputs are not kept here.</p>"
        )
    if len(counted) < len(held):
        idle = [{"before": _runs(i.get("before"))} for i in held if not failed_before(i)]
        out.append(f'<p class="muted small">{_e(_not_evidence(idle))}.</p>')
    elif mine is not None:
        out.append('<p class="muted small">No held-back case of this failure mode was kept.</p>')
    return "".join(out)


def _view(k: int, case: dict, rows: list[dict], tools: list[str], fix: dict | None) -> str:
    said = verdict(case)
    tone = "up" if case["verdict"] == "PASS" else "down"
    inp = case.get("input")
    inp_html = (
        f'<pre class="said">{_e(inp)}</pre>'
        if isinstance(inp, str)
        else '<p class="muted">Not kept for this run.</p>'
    )
    mode = f'<span class="chip">mode: {_e(case["mode"])}</span>' if case["mode"] else ""
    runs = "".join(_run_box(r, rows[r - 1] if len(rows) >= r else None) for r in (1, 2))
    fix_hint = f'<p class="muted">Fix hint: {_e(case["fix"])}</p>' if case.get("fix") else ""
    return (
        f'<article class="view" id="case-{k}" tabindex="-1" aria-labelledby="case-{k}-t">'
        f'<h3 id="case-{k}-t">{_id(_title(case))}</h3>'
        f'<div class="chips"><span class="chip {tone}">{_e(said)}</span>'
        f'<span class="chip step">step: {_id(case["step"])}</span>'
        f'<span class="chip">case: {_id(case["key"])}</span>{mode}</div>'
        f"<h4>Input</h4>{inp_html}"
        f'<h4>The agent\'s answer, both runs</h4><div class="runs2">{runs}</div>'
        f"<h4>Where it broke</h4>{_step_map(case, tools, rows)}{fix_hint}"
        f"<h4>The fix, tried on a copy</h4>{_fix_part(case, fix)}</article>"
    )


_GROUPS = (
    ("Failed", lambda c: _broke(c)),
    ("Flipped: one run passed, one failed", lambda c: c["verdict"] == "FLIP" and not c["once"]),
    ("Stopped with an error", lambda c: c["error"]),
)


def explorer(card: dict, fix: dict | None, rows: dict[str, list[dict]]) -> str:
    """The local page's click views: a list of the run's cases, each opening its input, the
    agent's answers, the step that broke on a small step map, and the fix when one ran."""
    run = card["run"]
    cases = run["cases"] if run else []
    if not cases:
        return (
            '<section id="cases-open"><h2>Each case, opened</h2>'
            '<p class="lede">No run of the saved cases yet, so there is nothing to open.</p>'
            "</section>"
        )
    order = sorted(cases, key=lambda c: (not c["harm"], c["n"], c["key"]))
    tools = list(card["tools"])
    picks, views, k = [], [], 0
    groups = [(h, [c for c in order if test(c)]) for h, test in _GROUPS]
    groups.append(("Passed both runs", [c for c in order if c["verdict"] == "PASS"]))
    for g, (head, members) in enumerate(groups):
        if not members:
            continue
        buttons = []
        for case in members:
            k += 1
            first = k == 1
            tone = "up" if case["verdict"] == "PASS" else "down"
            buttons.append(
                f'<li><button type="button" class="pick" id="pick-{k}" aria-controls="case-{k}" '
                f'aria-expanded="{"true" if first else "false"}">'
                f'<span class="mk {tone}" aria-hidden="true">{_pick_marks(case)}</span>'
                f"<span><b>{_id(_title(case))}</b><small>{_id(case['key'])} · step: "
                f"{_id(case['step'])}</small></span></button></li>"
            )
            views.append(_view(k, case, rows.get(case["key"], []), tools, fix))
        body = f"<ul>{''.join(buttons)}</ul>"
        if head == "Passed both runs" and g:
            picks.append(f"<details><summary>{head} ({len(members)})</summary>{body}</details>")
        else:
            picks.append(f"<h3>{head}</h3>{body}")
    return (
        '<section id="cases-open"><h2>Each case, opened</h2><p class="lede">Pick a case to see its '
        "input, the agent's answer in both runs, the step that broke and the fix. Tab to a case "
        "and press Enter; the arrow keys move along the list.</p>"
        f'<div class="explore"><nav class="picks" aria-label="Cases">{"".join(picks)}</nav>'
        f'<div class="views">{"".join(views)}</div></div>'
        f"<script>{_JS}</script></section>"
    )


# Without script every view shows, one after another; with it, one at a time.
_JS = """
(function(){
var picks=[].slice.call(document.querySelectorAll('.pick'));
var narrow=window.matchMedia('(max-width: 900px)');
function show(b,focus){picks.forEach(function(p){
var on=p===b;p.setAttribute('aria-expanded',on?'true':'false');p.classList.toggle('on',on);
document.getElementById(p.getAttribute('aria-controls')).hidden=!on;});
var v=document.getElementById(b.getAttribute('aria-controls'));
var d=b.closest('details');if(d)d.open=true;
if(focus&&narrow.matches){v.scrollIntoView();v.focus();}}
picks.forEach(function(b,i){
b.addEventListener('click',function(){show(b,true);});
b.addEventListener('keydown',function(e){
var j=e.key==='ArrowDown'?i+1:e.key==='ArrowUp'?i-1:e.key==='Home'?0:
e.key==='End'?picks.length-1:-1;
if(j<0||j>=picks.length)return;e.preventDefault();
var t=picks[j];var d=t.closest('details');if(d)d.open=true;t.focus();});});
if(picks.length)show(picks[0],false);
})();
"""
