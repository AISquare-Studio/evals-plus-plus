"""Both report pages in a real browser at 390 and 1440 px: nothing spills or scrolls sideways,
and the local page's click views open with a click and move with the keyboard."""

from __future__ import annotations

import html
import json
import os
import re
import subprocess
import tempfile

import pytest

from evals_plus_plus import pages, report
from page_layout import chrome, measure
from test_pages import built, write_fix
from test_scorecard import shop

CHROME = chrome()
pytestmark = pytest.mark.skipif(
    CHROME is None,
    reason=(
        "no local Chrome or Chromium to measure the page in; EVALS_PLUS_PLUS_CHROME can name one"
    ),
)
WIDTHS = (390, 1440)


def no_script(page: str) -> str:
    """The page as it is with scripts off: every click view shows, so every one is measured."""
    return re.sub(r"<script>.*?</script>", "", page, flags=re.S)


@pytest.fixture(scope="module")
def drawn(tmp_path_factory):
    folder = shop(tmp_path_factory.mktemp("shop"))
    write_fix(folder)
    shared, local, _ = built(folder)
    return {"shared": report.html_report(shared), "local": local[pages.LOCAL_PAGE]}


@pytest.fixture(scope="module")
def found(drawn):
    todo = {f"{k}@{w}": (no_script(p), w) for k, p in drawn.items() for w in WIDTHS}
    # The control: a diff line that may not wrap has to be seen spilling at 390.
    stiff = no_script(drawn["local"]).replace("</head>", "<style>.diff{white-space:pre}</style>")
    todo["control@390"] = (stiff, 390)
    return measure(todo, CHROME)


def test_the_measurement_sees_a_diff_that_does_not_wrap(found):
    assert found["control@390"]["spill"] or found["control@390"]["scroll"]


@pytest.mark.parametrize("key", [f"{k}@{w}" for k in ("shared", "local") for w in WIDTHS])
def test_nothing_spills_or_scrolls_sideways(found, key):
    assert found[key]["width"] == int(key.split("@")[1])
    assert found[key]["spill"] == [] and found[key]["scroll"] == []


_KEYS = r"""
function key(el, name) {
  el.dispatchEvent(new KeyboardEvent('keydown', {key: name, bubbles: true, cancelable: true}));
}
addEventListener('load', () => {
  const out = {};
  document.querySelectorAll('iframe').forEach(frame => {
    const doc = frame.contentDocument;
    const picks = [...doc.querySelectorAll('.pick')];
    const views = [...doc.querySelectorAll('.view')];
    const shown = () => views.filter(v => !v.hidden).map(v => v.id);
    const r = {picks: picks.length, views: views.length,
               buttons: picks.every(p => p.tagName === 'BUTTON' && p.type === 'button'),
               targets: picks.every(p => doc.getElementById(p.getAttribute('aria-controls'))),
               first: shown(), expanded: picks.map(p => p.getAttribute('aria-expanded'))};
    picks[0].focus(); key(picks[0], 'ArrowDown');
    r.down = doc.activeElement.id;
    key(doc.activeElement, 'ArrowUp');
    r.up = doc.activeElement.id;
    key(doc.activeElement, 'End');
    r.end = doc.activeElement.id;
    r.endOpen = !!doc.activeElement.closest('details[open]') ||
      !doc.activeElement.closest('details');
    doc.activeElement.click();
    r.afterEnd = shown();
    picks[1].click();
    r.afterSecond = shown();
    r.expandedAfter = picks.map(p => p.getAttribute('aria-expanded'));
    out[frame.id] = r;
  });
  document.getElementById('found').textContent = JSON.stringify(out);
});
"""


def probe(page_by_id: dict[str, tuple[str, int]]) -> dict:
    frames = "".join(
        f'<iframe id="{k}" style="width:{w}px;height:900px;border:0;display:block" '
        f'srcdoc="{html.escape(p, quote=True)}"></iframe>'
        for k, (p, w) in page_by_id.items()
    )
    host = (
        f'<!doctype html><html><body style="margin:0"><pre id="found"></pre>{frames}'
        f"<script>{_KEYS}</script></body></html>"
    )
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "host.html")
        with open(path, "w", encoding="utf-8") as f:
            f.write(host)
        done = subprocess.run(
            [
                CHROME,
                "--headless=new",
                "--disable-gpu",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-extensions",
                "--disable-background-networking",
                "--disable-component-update",
                "--disable-sync",
                "--host-resolver-rules=MAP * ~NOTFOUND",
                f"--user-data-dir={os.path.join(tmp, 'profile')}",
                "--window-size=1600,1000",
                "--virtual-time-budget=10000",
                "--dump-dom",
                "file://" + path,
            ],
            capture_output=True,
            text=True,
            timeout=180,
        )
    got = re.search(r'<pre id="found">(.*?)</pre>', done.stdout, re.S)
    if not got or not got.group(1).strip():
        raise RuntimeError(f"Chrome probed nothing: {done.stderr[-400:]}")
    return json.loads(html.unescape(got.group(1)))


@pytest.mark.parametrize("width", WIDTHS)
def test_the_click_views_open_one_at_a_time_and_move_with_the_keyboard(drawn, width):
    r = probe({"local": (drawn["local"], width)})["local"]
    n = r["picks"]
    assert n == r["views"] == 7 and r["buttons"] and r["targets"]
    assert r["first"] == ["case-1"]
    assert r["expanded"] == ["true"] + ["false"] * (n - 1)
    assert (r["down"], r["up"], r["end"]) == ("pick-2", "pick-1", f"pick-{n}")
    assert r["endOpen"]
    assert r["afterEnd"] == [f"case-{n}"]
    assert r["afterSecond"] == ["case-2"]
    assert r["expandedAfter"] == ["false", "true"] + ["false"] * (n - 2)
