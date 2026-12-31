"""Measures report pages in a local headless Chrome: what spills, scrolls sideways or breaks a
word, at each window width. One Chrome start measures every page: each page sits in its own
frame of that width, and a script in the host page writes what it found into the DOM.
"""

from __future__ import annotations

import html
import json
import os
import re
import shutil
import subprocess
import tempfile

_PLACES = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
)
_NAMES = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome")


def chrome() -> str | None:
    """The local Chrome or Chromium, or None. EVALS_PLUS_PLUS_CHROME names another one."""
    named = os.environ.get("EVALS_PLUS_PLUS_CHROME")
    if named:
        return named if os.access(named, os.X_OK) else None
    for path in _PLACES:
        if os.access(path, os.X_OK):
            return path
    return next((p for p in map(shutil.which, _NAMES) if p), None)


def as_printed(page: str) -> str:
    """The page as paper gets it, on a screen: print rules on, screen-only rules off."""
    assert page.count("@media print{") == 1
    return page.replace("@media print{", "@media all{").replace("@media screen", "@media print")


_JS = r"""
// A word, for the broken-word check: a run of text that ends at a space, after one of the marks
// a name may wrap at, or where camelCase turns.
function words(text) {
  const out = []; let start = -1;
  for (let i = 0; i <= text.length; i++) {
    const c = text[i] || ' ', next = text[i + 1] || ' ';
    if (/\s/.test(c)) { if (start >= 0) out.push([start, i]); start = -1; continue; }
    if (start < 0) start = i;
    const mark = /[_\-\/.:]/.test(c) && !/[_\-\/.:\s]/.test(next);
    if (mark || (/[a-z]/.test(c) && /[A-Z]/.test(next))) { out.push([start, i + 1]); start = -1; }
  }
  return out;
}
function lines(rects) {
  const tops = [...rects].filter(r => r.height > 0 && r.width > 0).map(r => Math.round(r.top));
  return new Set(tops).size;
}
function inside(r, b) {
  return r.left >= b.left - 1 && r.right <= b.right + 1;
}
function holder(el, main) {
  const step = el.closest('g.step');
  if (step) return step.querySelector('rect').getBoundingClientRect();
  if (el.closest('svg')) return el.closest('svg').getBoundingClientRect();
  return (el.closest('td,th') || main).getBoundingClientRect();
}
function measure(frame) {
  const doc = frame.contentDocument, win = frame.contentWindow;
  const main = doc.querySelector('main'), cs = win.getComputedStyle(main);
  const mr = main.getBoundingClientRect();
  const box = {left: mr.left + parseFloat(cs.paddingLeft),
               right: mr.right - parseFloat(cs.paddingRight)};
  const out = {width: win.innerWidth, spill: [], scroll: [], broken: [], sizes: []};
  const root = doc.scrollingElement;
  if (root.scrollWidth > root.clientWidth + 1) out.scroll.push(['page', root.scrollWidth]);
  doc.querySelectorAll('.scroll').forEach(e => {
    if (e.scrollWidth > e.clientWidth + 1) out.scroll.push([e.closest('[id]').id, e.scrollWidth]);
  });
  const walk = doc.createTreeWalker(main, NodeFilter.SHOW_TEXT);
  while (walk.nextNode()) {
    const t = walk.currentNode, el = t.parentElement;
    if (!t.textContent.trim() || el.closest('title,desc,style')) continue;
    const range = doc.createRange(); range.selectNodeContents(t);
    const cell = holder(el, main);
    for (const r of [...range.getClientRects()].filter(r => r.width > 0)) {
      if (!inside(r, cell) || !inside(r, box)) {
        out.spill.push(t.textContent.trim().slice(0, 60)); break;
      }
    }
    if (el.closest('svg')) continue;
    for (const [a, b] of words(t.textContent)) {
      if (b - a < 2) continue;
      range.setStart(t, a); range.setEnd(t, b);
      if (lines(range.getClientRects()) > 1) out.broken.push(t.textContent.slice(a, b));
    }
  }
  doc.querySelectorAll('svg use').forEach(u => {
    const svg = u.closest('svg').getBoundingClientRect();
    if (!inside(u.getBoundingClientRect(), svg)) out.spill.push('level dots');
  });
  doc.querySelectorAll('td small, td .names, td .cmd').forEach(e => {
    const own = parseFloat(win.getComputedStyle(e).fontSize);
    const cell = parseFloat(win.getComputedStyle(e.closest('td')).fontSize);
    if (own > cell + 0.01) out.sizes.push([e.tagName + '.' + e.className, own, cell]);
  });
  return out;
}
addEventListener('load', () => {
  const found = {};
  document.querySelectorAll('iframe').forEach(f => { found[f.id] = measure(f); });
  document.getElementById('found').textContent = JSON.stringify(found);
});
"""


def write_host(path: str, pages: dict[str, tuple[str, int]], script: str) -> None:
    """The page Chrome opens: each page (id: (html, frame width)) in its own frame, and the script.
    It names its encoding first: a file has no header to say it, and a wrong guess by Chrome turns
    each mark such as an arrow into three letters, which then wrap and spill."""
    frames = "".join(
        f'<iframe id="{key}" style="width:{w}px;height:900px;border:0;display:block" '
        f'srcdoc="{html.escape(page, quote=True)}"></iframe>'
        for key, (page, w) in pages.items()
    )
    host = (
        '<!doctype html><html><head><meta charset="utf-8"></head>'
        f'<body style="margin:0"><pre id="found"></pre>{frames}'
        f"<script>{script}</script></body></html>"
    )
    with open(path, "w", encoding="utf-8") as f:
        f.write(host)


def measure(pages: dict[str, tuple[str, int]], chrome_path: str) -> dict[str, dict]:
    """Each page (id: (html, frame width)) measured; returns id: what was found."""
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "host.html")
        write_host(path, pages, _JS)
        done = subprocess.run(
            [
                chrome_path,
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
    found = re.search(r'<pre id="found">(.*?)</pre>', done.stdout, re.S)
    if not found or not found.group(1).strip():
        raise RuntimeError(f"Chrome measured nothing: {done.stderr[-400:]}")
    return json.loads(html.unescape(found.group(1)))
