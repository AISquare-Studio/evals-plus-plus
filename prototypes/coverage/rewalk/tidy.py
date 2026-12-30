#!/usr/bin/env python3
"""The README tidies a maintainer does, by hand, as text edits (no formatter is installed here,
and none was fetched). The first four are the review's bin/tidy.py, fitted to the block this
version writes. Run inside a repo:  python3 tidy.py N

  1  reorder badges: move the coverage badge up into the badge row, licence badge first
  2  wrap lines at 80 columns, as `prettier --prose-wrap always` does to prose and links
     (code fences and HTML lines are left alone, as prettier leaves them)
  3  move the whole block, markers and all, up under the one-line description
  4  convert the badge row to a table, keep only the coverage badge from the block, and drop
     the markers and the rest of the block
  5  put the two markers and the badge inside one table row (a block inside a table)
  6  copy the badge into the badge row and leave it in the block too (a doubled picture)
"""
import re
import sys
import textwrap
from pathlib import Path

BEGIN, END = "<!-- evals++ coverage:begin -->", "<!-- evals++ coverage:end -->"
OURS = "evals/cov.svg"
p = Path("README.md")
s = p.read_text(encoding="utf-8")
n = sys.argv[1]
lines = s.split("\n")
badges = [i for i, l in enumerate(lines) if l.startswith("[![") and OURS not in l]
own = next(l for l in lines if l.startswith("[![") and OURS in l)  # the block's line, with its line break
img = own.removesuffix("<br>")

if n == "1":
    row = [lines[i] for i in badges]
    row = [row[1], row[0], row[2]]           # licence first, then tests, then skill
    lines[badges[0]:badges[-1] + 1] = row + [img]
    a, b = lines.index(BEGIN), lines.index(END)
    block = [l for l in lines[a:b + 1] if l != own]
    lines[a:b + 1] = block
elif n == "2":
    out, fence = [], False
    for l in lines:
        if l.lstrip().startswith("```"):
            fence = not fence
            out.append(l)
        elif fence or len(l) <= 80 or l.startswith("<"):
            out.append(l)
        else:
            out += textwrap.wrap(l, 80, break_long_words=False, break_on_hyphens=False)
    lines = out
elif n == "3":
    a, b = lines.index(BEGIN), lines.index(END)
    block = lines[a:b + 1]
    del lines[a:b + 1]
    at = next(i for i, l in enumerate(lines) if l.startswith("A small agent skill")) + 1
    while lines[at].strip():                 # the description may have been wrapped
        at += 1
    lines[at:at] = ["", *block]
elif n == "4":
    a, b = lines.index(BEGIN), lines.index(END)
    del lines[a:b + 1]
    badges = [i for i, l in enumerate(lines) if l.startswith("[![")]
    cells = [lines[i] for i in badges if OURS not in lines[i]] + [img]
    table = ["| " + " | ".join(["licence", "tests", "skill", "coverage"]) + " |",
             "|---|---|---|---|", "| " + " | ".join(cells) + " |"]
    lines[badges[0]:badges[-1] + 1] = table
elif n == "5":
    a, b = lines.index(BEGIN), lines.index(END)
    del lines[a:b + 1]
    cells = [lines[i] for i in badges] + [f"{BEGIN} {img} {END}"]
    table = ["| " + " | ".join(["tests", "licence", "skill", "coverage"]) + " |",
             "|---|---|---|---|", "| " + " | ".join(cells) + " |"]
    lines[badges[0]:badges[-1] + 1] = table
elif n == "6":
    lines[badges[-1] + 1:badges[-1] + 1] = [img]
s = re.sub(r"\n{3,}", "\n\n", "\n".join(lines))
p.write_text(s, encoding="utf-8")
print(f"tidy {n} done: README.md now {len(s.splitlines())} lines")
