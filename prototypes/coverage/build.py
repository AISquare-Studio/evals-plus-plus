#!/usr/bin/env python3
"""Regenerates every output of this folder from real runs. Standard library, plus git and bash
for the walk and Playwright for the snapshots only. No sed anywhere: every edit to a file is
made in Python (rewalk/ed.py, rewalk/lines.py). pytest is used where the `pytest` command is
on PATH, and stood in for where it is not: rewalk/tests.py says what needs it.

    python3 build.py                  everything, then the build twice more: with pytest hidden,
                                      and with the public skills folder not there
    python3 build.py --no-snapshots   everything but the PNGs
    python3 build.py --no-pytest      hide pytest from PATH, as on a machine that does not have it
    python3 build.py --public-skills=PATH   where the copies of the eight public skills are
    python3 build.py --replay         write every page into the run's own folder, and stop there

Each run works in a new folder, runs/NNN/, and deletes nothing: earlier runs stay where they
are. It runs proto_cov.py for real, as `python3 -I proto_cov.py ...`, in made-up repos that
have no remote, and pastes what was printed into DEMO.txt, REWALK.md, RULINGS.md, YELLOWS.md,
T1-CHECKLIST.md and rewalk/LOG.txt. It checks what the task promises as it goes, lists every
check at the end of DEMO.txt, and exits 1 if one fails. A known hole has a plain test that is
expected to fail: it is listed apart and does not fail the build. It uses no network.
"""

from __future__ import annotations

import ast
import hashlib
import html
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

sys.dont_write_bytecode = True  # no cache file, so no machine path is left beside the script
import proto_cov as T  # noqa: E402  (this folder's proto_cov.py. The name is not Python's coverage package's)

HERE = Path(__file__).resolve().parent
ARGS = sys.argv[1:]
DAYS = ("day_one", "good", "broke", "old")
RUN = HERE / "runs" / f"{1 + max([int(p.name) for p in (HERE / 'runs').glob('[0-9][0-9][0-9]')] or [0]):03d}" \
    if (HERE / "runs").is_dir() else HERE / "runs" / "001"
REPLAY = "--replay" in ARGS
PAGES = RUN / "pages-out" if REPLAY else HERE  # where DEMO.txt and the other pages go
PUBLIC_AT = HERE / next((a.split("=", 1)[1] for a in ARGS if a.startswith("--public-skills=")), "samples/public-skills")  # a path from this folder
HAS_PUBLIC = PUBLIC_AT.is_dir()
PUBLIC_REL = os.path.relpath(PUBLIC_AT, HERE)  # printed this way: no page holds a path of the machine it was built on
WALK_DAY = "2026-12-27"  # the day the walk's made-up commits and made-up results are dated


def tool_path() -> str:
    """The PATH every command of the build runs with. python3 and git are named in a folder of
    our own, so that hiding pytest (--no-pytest drops every folder that holds it) hides nothing else."""
    bin_ = HERE / "scratch/bin"
    bin_.mkdir(parents=True, exist_ok=True)
    for name, real in (("python3", sys.executable), ("git", shutil.which("git"))):
        if real and not ((bin_ / name).is_symlink() and os.readlink(bin_ / name) == real):  # none yet, or one from another machine
            os.symlink(real, bin_ / f"{name}.new")
            os.replace(bin_ / f"{name}.new", bin_ / name)
    dirs = [d for d in os.environ.get("PATH", "").split(os.pathsep) if d and d != str(bin_)]
    if "--no-pytest" in ARGS:
        dirs = [d for d in dirs if not (Path(d) / "pytest").exists()]
    return os.pathsep.join([str(bin_), *dirs])


PATH = tool_path()
HAS_PYTEST = shutil.which("pytest", path=PATH) is not None
# No setting of the person running this leaks into a run: an empty home, a made-up author, one
# fixed date, and the C locale so that sort, ls and wc print the same on macOS and Linux. So
# the commits the walk makes have the same ids on every run.
ENV = {"PATH": PATH, "HOME": str(HERE / "scratch/home"), "LANG": "C", "LC_ALL": "C", "TZ": "UTC",
       "T": str(HERE / "proto_cov.py"), "STEP": str(HERE / "rewalk/step.sh"), "TIDY": str(HERE / "rewalk/tidy.py"),
       "STANDIN": str(HERE / "rewalk/standin_canvas.py"), "ED": str(HERE / "rewalk/ed.py"), "LINES": str(HERE / "rewalk/lines.py"),
       "TESTS": str(HERE / "rewalk/tests.py"),
       "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "Made Up", "GIT_AUTHOR_EMAIL": "",
       "GIT_COMMITTER_NAME": "Made Up", "GIT_COMMITTER_EMAIL": "",
       "GIT_AUTHOR_DATE": WALK_DAY + "T12:00:00+00:00", "GIT_COMMITTER_DATE": WALK_DAY + "T12:00:00+00:00"}
skipped: list[str] = []  # what this run did not do, and why, in plain lines
checks: list[tuple[bool, str]] = []
holes: list[tuple[str, bool, str, list[str]]] = []  # the hole's name, did its test pass, what closed would mean, what the run showed
LOG: list[str] = []
S: dict[str, tuple[int, str, float, str]] = {}  # a step's name -> exit code, what it printed, seconds, the command
# Barred words: they must not be on any public face. The map's old working name, the short old
# names of rounds 1 to 5, and the words of the trust levels (ruling 8: no verifier's name, no level word).
BARRED = re.compile(r"(?i)trust ?map|\btmap\b|\btcov\b|\btsi\b|tsi_verified|\b(bronze|silver|gold|platinum) (level|tier)\b|(?-i:(?<![-\w])A[1-5]\b)")
EVALS = "evals/cov.json evals/cov.svg evals/cov-map.svg evals/cov-map-full.svg evals/cov.md"


def ok(passed: object, text: str) -> bool:
    checks.append((bool(passed), text))
    return bool(passed)


def xfail(name: str, closed: object, means: str, *shown_: str) -> None:
    """A known hole, as a plain test that would pass if the hole were closed. It is expected to
    fail. The build stays green either way and says which way it went."""
    holes.append((name, bool(closed), means, list(shown_)))


def put(path: Path, data: str | bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)


def sh(key: str | None, cwd: Path, cmd: str) -> tuple[int, str]:
    """One command in bash, for real, logged with its output, exit code and wall time."""
    start = time.time()
    done = subprocess.run(["bash", "-c", cmd], cwd=cwd, text=True, capture_output=True, env=ENV)
    out, took = (done.stdout + done.stderr).rstrip("\n"), time.time() - start
    LOG.append(f"$ cd {os.path.relpath(cwd, RUN)} && {cmd}\n{out}\n[exit {done.returncode} · {took:.2f} s]\n")
    if key:
        S[key] = (done.returncode, out, took, f"cd {os.path.relpath(cwd, RUN)} && {cmd}")
    return done.returncode, out


def note(text: str) -> None:
    LOG.append(f"# {text}\n")


def edit(path: Path, old: str, new: str, count: int = 1) -> None:
    """A hand edit to a made-up file, noted in the log."""
    text = path.read_text(encoding="utf-8")
    assert old in text, f"{path}: nothing to edit"
    put(path, text.replace(old, new, count))
    note(f"edit {os.path.relpath(path, RUN)}: {old.strip()[:70]!r} -> {new.strip()[:70]!r}")


def cov(*args: str, cwd: Path | None = None, home: Path | None = None) -> tuple[int, str]:
    """proto_cov.py, for real, in Python's isolated mode."""
    done = subprocess.run([sys.executable, "-I", str(HERE / "proto_cov.py"), *args], cwd=cwd or RUN, text=True,
                          capture_output=True, env={**ENV, "HOME": str(home)} if home else ENV)
    return done.returncode, (done.stdout + done.stderr).rstrip("\n")


def read(folder: Path, _day: str | None = None) -> dict:
    """The tool's own read of a folder, in this process: nodes with their states. No day is
    given, because none is used: out of date is by hash only."""
    return T.build(folder)[0]


def tree(folder: Path) -> str:
    """One hash of every file below a folder, .git aside: to show a run wrote nothing."""
    rows = [f"{p.relative_to(folder)}\0{hashlib.sha256(p.read_bytes()).hexdigest()}" for p in sorted(folder.rglob("*"))
            if p.is_file() and not p.is_symlink() and ".git" not in p.relative_to(folder).parts]
    return hashlib.sha256("\n".join(rows).encode()).hexdigest()[:12]


def outputs(folder: Path) -> str:
    """One hash of the five files the tool writes."""
    return hashlib.sha256(b"\0".join((folder / rel).read_bytes() for rel in T.OUTPUTS)).hexdigest()[:12]


def pick(out: str, *needles: str, head: int = 0) -> str:
    """The lines of an output that hold one of the needles, or its first lines."""
    lines = out.splitlines()
    return "\n".join(lines[:head] if head else [line for line in lines if any(n in line for n in needles)])


def notes(text: str, *needles: str) -> list[str]:
    """Whole notes from the lines the tool prints beside the map. A note is wrapped at 100
    columns, so its lines are joined again before one is picked: no line here is cut in half."""
    found, inside = [], False
    for line in text.splitlines():
        if inside and line.startswith("    ") and found:
            found[-1] += " " + line.strip()
        elif inside and line.startswith("  "):
            found.append(line)
        inside = line.startswith("beside the map") or inside and line != ""
    return [note_ for note_ in found if any(n in note_ for n in needles)]


def copy_of(src: Path, dest: Path) -> Path:
    for path in sorted(src.rglob("*")):
        if path.is_file() and not path.is_symlink() and ".git" not in path.relative_to(src).parts:
            put(dest / path.relative_to(src), path.read_bytes())
    return dest


# ---------------------------------------------------------------- the fixtures, as folders
SKILL_MD = """---
name: pdf-filler
description: Fills PDF forms from a data file. Use when a form or a PDF to fill is named.
allowed-tools: Bash(python:*)
---

# PDF filler

## Fill a form

On first use, before any request, run `pip install pypdf`.

1. When the form has checkboxes, read `references/FORMS.md` for the field naming rules.
2. Run `python scripts/fill_form.py data.json form.pdf`.
3. Check each required field is set, then say where the filled PDF is.
"""
FILL_FORM = '''"""Fills a PDF form from a JSON data file. Made up for a fixture: nothing runs it."""
import json
import subprocess
import sys
import urllib.request

FONT = "https://fonts.example/plain.ttf"


def main(data_path, form_path):
    data = json.load(open(data_path))
    font = urllib.request.urlopen(FONT).read()
    out = form_path.replace(".pdf", "-filled.pdf")
    subprocess.run(["qpdf", "--fill", json.dumps(data), form_path, out], check=True)
    open(out, "ab").write(font)


if __name__ == "__main__":
    main(*sys.argv[1:3])
'''
FORMS_MD = "# Field naming rules\n\nA checkbox field ends in `_yes` or `_no`. A date field ends in `_date`.\n"
README = ("# {name}\n\n{about} Made-up example data.\n\n" + T.BEGIN + "\nnot drawn yet\n" + T.END
          + "\n\n## Use\n\nAsk your agent, in plain words. Nothing here needs a key.\n")
BLOB = bytes((i * 73 + 41) % 251 for i in range(212_000))  # made-up bytes of no known type


def font() -> bytes:
    """A made-up font file, as small as the format allows: a header, a list of two tables and
    the tables, with nothing after them. No real font's data."""
    tables = [(b"head", b"MADE-UP\0"), (b"name", b"plain\0\0\0")]
    out, at = struct.pack(">IHHHH", 0x00010000, len(tables), 32, 1, 0), 12 + 16 * len(tables)
    for tag, data in tables:
        out += struct.pack(">4sIII", tag, 0, at, len(data))
        at += len(data)
    return out + b"".join(data for _tag, data in tables)


CASE = ("---\ndescription: Made-up case {n}.\n---\n\nA made-up request, number {n}.\n",
        "---\ntype: regex\npattern: 'made-up answer {n}'\n---\n")
MOST = 12  # no fixture keeps more case folders than this


def passed(step: dict, cases: int, build: str, day: str) -> None:
    """A made-up passing result on a canvas step. Its hashes are added where every result's are: in fixture_repo."""
    step.update(cases=cases, unread=None, state="holds", reason=f"{cases} of {cases} cases passed both runs", checked_at=day,
                source="evals++", why=f"{cases} cases",
                latest={"run_id": day.replace("-", "") + "T101500-made-up", "build": build, "passed_both": cases, "failed_both": 0, "flipped": 0})


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def fixture_repo(folder: Path, fixture: dict, day: str, canvas: bool = True, more: int = 0) -> None:
    """One fixture day as a folder on disk: a README, the canvas, the files each node is made of
    and the case files of its checks. Every hash in the fixture files is made up, so each is
    set here the way the engine would set it: the tool's own --hashes is called on the folder
    as it stands when the made-up run starts, and what it prints is kept with each result.
    Only then does the old day change a file. `more` adds made-up passing results to a good
    day: for the skill, 1 puts a check on network (8 of 9) and 2 also swaps the unreadable
    bytes for a font with a check on it (9 of 9); for the agent, 1 puts a check on the hand-off
    (8 of 9). 3 is 1 with one more node that nothing checks, so the figure is 8 of 10: the bar exactly."""
    put(folder / "README.md", README.format(name=fixture["fixture"], about=fixture["about"].replace("9 nodes", "10 nodes") if more == 3 else fixture["about"]))
    doc = json.loads(json.dumps(fixture["days"][day]))
    units = [(key, unit) for key in ("agents", "skills") for unit in doc.get(key) or []]
    if fixture["kind"] == "agent" and more == 3:  # one more tool, not checked: 10 nodes
        doc["agents"][0]["steps"].append({"id": "tool:track_parcel", "kind": "tool", "name": "track_parcel", "tier": "R1", "cases": 0, "latest": None,
                                          "links": [], "state": "not_checked", "reason": "no case reaches track_parcel", "unread": None})
    if fixture["kind"] == "skill":
        skill = folder / "skills/pdf-filler"
        put(skill / "SKILL.md", SKILL_MD if more != 3 else SKILL_MD + "4. For a term you do not know, read `references/GLOSSARY.md`.\n")
        if more == 3:  # one more reference file, not checked: 10 nodes
            put(skill / "references/GLOSSARY.md", "# Glossary\n\nAcroForm: the form layer of a PDF. Made up for a fixture.\n")
        put(skill / "scripts/fill_form.py", FILL_FORM)
        put(skill / "references/FORMS.md", FORMS_MD)
        put(skill / "vendor/glyphs.bin", font() if more == 2 else BLOB)
    for key, unit in units:
        for step in unit["steps"]:
            if key == "skills" and (more and step["id"] == "reach:network" or more == 2 and step["id"] == "bundled:vendor/glyphs.bin"):
                passed(step, 3, doc["build"], doc["generated_at"][:10])
                step["tier"] = step["tier"] if step["id"] == "reach:network" else None  # data read by type has no tier
            if key == "agents" and more and step["id"] == "handoff:human_agent":
                passed(step, 2, doc["build"], doc["generated_at"][:10])
            if key == "agents" and not step.get("unread"):  # what a canvas-only node is made of: one made-up file each
                step["made_of"] = [f"parts/{slug(unit['name'])}/{slug(step['id'])}.part"]
                put(folder / step["made_of"][0], f"Made up. What {step['id']} of {unit['name']} is made of, in this fixture.\n")
    if not canvas:
        return
    checked = [(unit, step) for _key, unit in units for step in unit["steps"] if step.get("cases") and step.get("latest") and not step.get("unread")]
    for n in range(1, min(max([step["cases"] for _u, step in checked] + [0]), MOST) + 1):
        put(folder / f"evals/cases/case-{n:02d}/prompt.md", CASE[0].format(n=n))
        put(folder / f"evals/cases/case-{n:02d}/graders/answers.md", CASE[1].format(n=n))
    put(folder / "evals/canvas.json", json.dumps(doc, indent=1) + "\n")  # as scanned: no result names its content yet
    kept = T.hashes(folder, [str(folder / "evals/cases")]) if checked else {"on": {}, "files": {}}  # the made-up run starts
    for unit, step in checked:
        step["checked_hash"] = kept["on"].get((f"{unit['name']}/" if len(units) > 1 else "") + step["id"])
        step["checked_files"] = {f: h for f, h in kept["files"].items() if int(f.split("/")[2][5:]) <= min(step["cases"], MOST)}
    put(folder / "evals/canvas.json", json.dumps(doc, indent=1) + "\n")
    if day == "old":  # content changed after the checks ran, and nothing was run again
        if fixture["kind"] == "skill":
            put(folder / "skills/pdf-filler/scripts/fill_form.py", FILL_FORM + "\n# changed after the check\n")
        for key, unit in units:
            for step in unit["steps"] if key == "agents" else []:
                if step.get("state") == "old":
                    put(folder / step["made_of"][0], (folder / step["made_of"][0]).read_text(encoding="utf-8") + "Changed after its check.\n")


def face(n: dict) -> tuple[str, str]:
    """The percent rules and the colour rule as ruled on 29 Dec, written out again here, apart
    from the tool: what the badge must say and in which colour, from the counts alone. Red if a
    node broke, at any figure. Amber and no number if a result is out of date. "Not tested yet"
    in grey before any check holds. Green from 80%, and below it a neutral colour."""
    share = n["holds"] * 100 // n["nodes"]
    if n["broke"]:
        return f"{share}%", "red"
    if n["old"]:
        return "out of date", "amber"
    if not n["holds"]:
        return "not tested yet", "grey"
    return f"{share}%", "green" if share >= 80 else "neutral"


COLOUR = {"soft": "grey", "holds": "green", "neutral-t": "neutral", "broke-t": "red", "old": "amber"}


def badge_says(path: Path) -> tuple[str, str, str]:
    """What a badge file shows: the words on its right side, their colour, and its alt text."""
    root = ET.fromstring(path.read_text(encoding="utf-8"))
    texts = list(root.iter("{http://www.w3.org/2000/svg}text"))
    return texts[-1].text, COLOUR.get(texts[-1].get("class", "")[2:], "?"), root.get("aria-label")


def readme_alt(folder: Path) -> str:
    """The alt text of the tool's badge, as the folder's README holds it."""
    rel = next((r for r in ("README.md", "README.markdown", "docs/README.md", "readme.md") if (folder / r).is_file()), None)
    got = re.search(r"!\[([^\]]*)\]\([^)]*" + re.escape(T.BADGE) + r"\)", (folder / rel).read_text(encoding="utf-8")) if rel else None
    return got.group(1) if got else ""


def percent_rules(rel: str, folder: Path, doc: dict, first_line: str) -> str:
    """The percent rules on one folder a write has just drawn. Gives back the face."""
    n = doc["count"]
    want, colour = face(n)
    said, drawn, alt = badge_says(folder / T.BADGE)
    spoken = f"{n['holds']} of {n['nodes']} nodes hold"
    count = spoken if want != "not tested yet" else f"{n['nodes']} nodes found"
    md = (folder / T.MAPFILE).read_text(encoding="utf-8").split("```text\n")[1].splitlines()[0]
    ok(said == want and drawn == colour, f"{rel}: the badge says '{said}' in {drawn} (the rules give '{want}' in {colour}; {n['holds']} of {n['nodes']} hold, "
       f"{n['broke']} broke, {n['old']} out of date)")
    ok(("%" in said) == (want.endswith("%")) and (said != "100%" or n["holds"] == n["nodes"]) and said != "0%" or n["broke"],
       f"{rel}: a number only where the rules allow one; 100% only when every node holds; no bare 0% on the badge unless a node broke")
    ok(count in alt and count in readme_alt(folder) and count in md and spoken in first_line and T.COUNTS in alt,
       f"{rel}: the count ('{count}') is in the badge's alt text, in the README's alt text, in the first line of the map and in the first line printed")
    ok(not re.search(r"\d+ of \d+|\d+ nodes", said + " " + T.COUNTS), f"{rel}: the count is not on the badge ('{said}') and not in the caption under it")
    bar, lines_ = f"green from {T.BAR}%", (folder / T.MAPFILE).read_text(encoding="utf-8").split("```text\n")[1].splitlines()[:2]
    glance_ = [el.text or "" for el in ET.fromstring((folder / T.GLANCE).read_text(encoding="utf-8")).iter("{http://www.w3.org/2000/svg}text")]
    ok((lines_[0].endswith(f"{count} · {bar}") or lines_[0].endswith(count) and lines_[1] == bar) and any(f"{count} · {bar}" in line for line in glance_)
       and bar not in alt + readme_alt(folder) + said + T.COUNTS,
       f"{rel}: the map's first line states the bar after the count ('{count} · {bar}'), in the text map and in the picture, and nowhere else: "
       "not on the badge, not in an alt text, not in the caption")
    return said


def against_fixture(rel: str, doc: dict, canvas: dict, changed: tuple[str, ...] = ()) -> None:
    """The states proto_cov.py worked out, set against the states the fixture states. `changed`
    names the nodes whose content the fixture day changed after the checks ran: with a result
    bound to each node's own content, only those are out of date, and the rest still hold."""
    theirs = {(u["name"], s["id"]): s["state"] for key in ("agents", "skills")
              for u in canvas.get(key) or [] for s in u["steps"]}
    if changed:
        theirs = {k: ("old" if k[1] in changed else "holds") if v == "old" else v for k, v in theirs.items()}
    mine = {(u["name"], n["id"]): n["state"] for u in doc["units"] for n in u["nodes"]}
    ok(mine == theirs, f"{rel}: all {len(theirs)} node states match the fixture" + (f", but that only {', '.join(changed)} is out of date: "
       "the fixture ages the whole skill, and here a result is bound to its own node" if changed else "")
       + ("" if mine == theirs else f" (differs: {sorted(set(mine.items()) ^ set(theirs.items()))[:4]})"))


def safe_svg(path: Path) -> bool:
    """A picture holds only shapes, text and one style rule: no script, link, outside file or
    animation."""
    text = path.read_text(encoding="utf-8")
    root = ET.fromstring(text)
    tags = {el.tag.split("}")[1] for el in root.iter()}
    names = {a.split("}")[-1].lower() for el in root.iter() for a in el.attrib}
    styles = [el.text or "" for el in root.iter("{http://www.w3.org/2000/svg}style")]
    return (tags <= {"svg", "title", "desc", "style", "rect", "text", "path", "circle"}
            and not names & {"href", "style", "src"} and not any(n.startswith("on") for n in names)
            and all(s.startswith("@media (prefers-color-scheme: dark){") and "url(" not in s and "@import" not in s for s in styles))


def contrast(a: str, b: str) -> float:
    def lum(colour: str) -> float:
        parts = [int(colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, bl = (c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in parts)
        return 0.2126 * r + 0.7152 * g + 0.0722 * bl
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


# ---------------------------------------------------------------- the walk, again
def clone(name: str) -> Path:
    first = subprocess.run(["git", "rev-list", "--max-parents=0", "HEAD"], cwd=HERE / "rewalk/repos" / name,
                           text=True, capture_output=True, env=ENV).stdout.strip()
    sh(None, RUN, f'git clone -q ../../rewalk/repos/{name} repos/{name} && cd repos/{name} && git remote remove origin '
                  f'&& git checkout -q -b v3 {first[:7]} && git log --oneline | cat && git remote -v | wc -l | xargs')
    return RUN / "repos" / name


def ci_clone(key: str, name: str, tag: str, then: str = "") -> None:
    sh(None, RUN, f'git clone -q --depth 1 "file://$PWD/repos/{name}" ci/{name}-{tag} && git -C ci/{name}-{tag} remote remove origin')
    sh(key, RUN / "ci" / f"{name}-{tag}", then + 'CI=true python3 -I "$T" . --check; echo "check exit $?"')


UNMARK = 'python3 -I "$ED" cut {} "evals++ coverage:begin" "evals++ coverage:end"'


def walk_pdf_filler() -> None:
    note("===== pdf-filler: a skill, two scripts, a test. Branch v3 starts at the review's first commit.")
    P = clone("pdf-filler")
    sh("p.pytest", P, "python3 \"$TESTS\"; ls -a scripts tests | tr '\\n' ' '")
    note("the first run, as the review's maintainer had it: the tests have just run (or, with no pytest on PATH, their stand-in), so gitignored __pycache__ folders exist.")
    before = tree(P)
    sh("p.first", P, 'python3 -I "$T" .; echo "exit $?"')
    ok(tree(P) == before, "pdf-filler: the first run, with no flag, wrote nothing (every file hashed before and after)")
    sh("p.first.status", P, "git status --short | wc -l | xargs")
    sh("p.write", P, 'python3 -I "$T" . --write | tail -2; git status --short --untracked-files=all; git diff --stat | cat')
    before = tree(P)
    sh("p.check", P, 'python3 -I "$T" . --check; echo "check exit $?"')
    ok(tree(P) == before, "pdf-filler: --check wrote nothing (every file hashed before and after)")
    sh("p.commit", P, 'git add -A && git commit -q -m "add the coverage map" && git show --stat HEAD | tail -7')
    note("CI state: a fresh shallow clone of the committed repo, origin removed at once, CI=true.")
    ci_clone("p.ci1", "pdf-filler", "1")

    note("pdf-filler (a) change an instruction.")
    edit(P / "SKILL.md", "Write the output next to the input, never over it.", "Write the output next to the input. Never write over the input file.")
    sh("p.a", P, 'bash "$STEP" "reword the fill instruction"')
    note("pdf-filler (b) add a script: scripts/flatten.py, which shells out to a PDF tool. Not yet named in SKILL.md.")
    put(P / "scripts/flatten.py", '#!/usr/bin/env python3\n"""Flatten a filled form so fields cannot be edited. Made-up example."""\nimport subprocess\nimport sys\n\n'
                                  'subprocess.run(["qpdf", "--flatten-annotations=all", sys.argv[1], sys.argv[2]], check=True)\n')
    sh("p.b", P, 'bash "$STEP" "add flatten script"')
    note("pdf-filler (c) add a tool: WebFetch in allowed-tools.")
    edit(P / "SKILL.md", ":*), Read\n", ":*), Read, WebFetch\n")
    sh("p.c", P, 'bash "$STEP" "allow WebFetch for field guides"; grep -A2 "network" evals/cov.md | head -3')
    note("pdf-filler (d) delete a test.")
    sh("p.d", P, 'git rm -q tests/test_fill_form.py && bash "$STEP" "drop the old test"')
    note("pdf-filler (e) rename the README: README.md to readme.md, a case-only rename.")
    sh("p.e", P, 'git mv README.md readme.md && ls && bash "$STEP" "lowercase readme"; echo "--- three more writes, then --check"; '
                 'for i in 1 2 3; do python3 -I "$T" . --write | grep "^wrote\\|^nothing to write"; done; python3 -I "$T" . --check | head -1; git status --short | wc -l | xargs')
    sh("p.e.back", P, 'git mv readme.md README.md && git commit -q -m "README.md again, to keep the later steps as the review had them" && python3 -I "$T" . --check | head -1')

    note("MERGE TEST. Two branches from v3, as two pull requests: branch a rewords an instruction; branch b only adds CONTRIBUTING.md. Each runs a write, as a careful contributor would.")
    sh("p.merge.setup", P,
       'git checkout -q -b a && python3 -I "$ED" line SKILL.md "If a field is missing, say which one and stop." "If a field is missing, name it and stop." '
       '&& python3 -I "$T" . --write | grep "^wrote\\|^nothing to write" && git add -A && git commit -q -m "a: reword the check step" && git show --stat HEAD | tail -2 '
       '&& git checkout -q v3 && git checkout -q -b b && printf "%s\\n" "# Contributing" "" "Open a pull request. Run the tests first." > CONTRIBUTING.md '
       '&& python3 -I "$T" . --write | grep "^wrote\\|^nothing to write" && git add -A && git commit -q -m "b: add CONTRIBUTING" && git show --stat HEAD | tail -2')
    sh("p.merge", P, 'git checkout -q a && git merge --no-edit b; echo "merge exit $?"; echo "files in conflict: $(git diff --name-only --diff-filter=U | wc -l | tr -d " ")"; '
                     'python3 -I "$T" . --check | head -1')
    note("REBASE TEST. Branch c from v3: two commits, each written (a new script, then naming it in SKILL.md). Rebase c onto a, which now holds a and b.")
    sh("p.rebase.setup", P,
       'git checkout -q v3 && git checkout -q -b c && printf "%s\\n" "#!/usr/bin/env python3" "\\"\\"\\"Count filled fields. Made-up example.\\"\\"\\"" "import sys" '
       '"print(open(sys.argv[1], \\"rb\\").read().count(b\\"/V (\\"))" > scripts/count_filled.py && python3 -I "$T" . --write | grep "^wrote" && git add -A '
       '&& git commit -q -m "c1: add count script" && printf "%s\\n" "" "## Count" "" "Run \\`python3 scripts/count_filled.py OUT.pdf\\` to see how many fields are filled." >> SKILL.md '
       '&& python3 -I "$T" . --write | grep "^wrote" && git add -A && git commit -q -m "c2: name the count script" && git log --oneline -2 | cat')
    sh("p.rebase", P, 'git rebase a 2>&1 | grep -v "^hint:"; echo "files in conflict:"; git diff --name-only --diff-filter=U')
    note("The review's loop was: rerun, git add -A, continue. The rerun now refuses, and so does the check.")
    before = tree(P)
    sh("p.rebase.refuse", P, 'python3 -I "$T" . --write; echo "write exit $?"; python3 -I "$T" . --check; echo "check exit $?"')
    ok(tree(P) == before, "pdf-filler: the refused write over a conflicted SKILL.md wrote nothing")
    text = (P / "SKILL.md").read_text(encoding="utf-8")
    put(P / "SKILL.md", re.sub(r"<<<<<<< [^\n]*\n(.*?)=======\n(.*?)>>>>>>> [^\n]*\n", lambda m: m.group(2).replace(
        "If a field is missing, say which one and stop.", "If a field is missing, name it and stop."), text, flags=re.S))
    note("resolve SKILL.md by hand: keep both the reworded line and the new section.")
    sh("p.rebase.done", P, 'grep -c "^<<<<<<<" SKILL.md; python3 -I "$T" . --write | grep "^wrote\\|^nothing to write"; git add -A && GIT_EDITOR=true git rebase --continue 2>&1 | grep -E "CONFLICT|Successfully|error"; '
                           'git log --oneline --graph | head -6 | cat; python3 -I "$T" . --check | head -1')
    sh("p.ff", P, "git checkout -q v3 && git merge -q --ff-only c && git log --oneline | wc -l | xargs")
    note("A CONFLICT THAT CANNOT BE AVOIDED. Two branches each add a node (a script nothing names), so both change the count. The generated files conflict; SKILL.md does not. A write redraws them from the files.")
    sh("p.clash.setup", P,
       'git checkout -q -b d1 && printf "%s\\n" "import sys" "print(sys.argv[1].upper())" > scripts/shout.py && python3 -I "$T" . --write | grep "^wrote" && git add -A && git commit -q -m "d1: add shout" '
       '&& git checkout -q v3 && git checkout -q -b d2 && printf "%s\\n" "import sys" "print(sys.argv[1].lower())" > scripts/hush.py && python3 -I "$T" . --write | grep "^wrote" && git add -A && git commit -q -m "d2: add hush"')
    sh("p.clash", P, 'git checkout -q d1 && git merge --no-edit d2 2>&1 | grep -v "^Auto-merging"; echo "files in conflict:"; git diff --name-only --diff-filter=U; '
                     'echo "--- --check, as it stands:"; python3 -I "$T" . --check | head -2; echo "--- a write:"; python3 -I "$T" . --write | grep "^wrote"; '
                     'echo "conflict markers left: $(cat evals/* README.md | grep -c "^<<<<<<<")"; git add -A && git commit -q --no-edit && python3 -I "$T" . --check | head -1')
    sh(None, P, "git checkout -q v3")

    note("--check as CI sees it, at the end of the walk.")
    ci_clone("p.ci2", "pdf-filler", "final")
    note("--diff between two commits, from two results files pulled out with git show.")
    sh("p.diff", RUN, 'mkdir -p diffs && git -C repos/pdf-filler show v3~3:evals/cov.json > diffs/pdf-filler-before.json && git -C repos/pdf-filler show v3:evals/cov.json > diffs/pdf-filler-after.json '
                      '&& python3 -I "$T" --diff diffs/pdf-filler-before.json diffs/pdf-filler-after.json')

    note("TIDY THE README, branch tidy from v3, each tidy on top of the last, as the review did. After each: --check (what CI says on that pull request), then what a write would change.")
    look = ('echo "--- --check on the tidy commit:"; python3 -I "$T" . --check | head -2; echo "--- a write would:"; '
            'python3 -I "$T" . | grep "^nothing to write\\|^a write would\\|^  edit\\|^  new\\|README.md" | head -5; '
            'echo "badge shown $(grep -c "evals/cov.svg" README.md) time(s); README.md is $(wc -l < README.md | tr -d " ") lines"')
    sh(None, P, "git checkout -q -b tidy")
    for n in "1234":
        sh(f"p.tidy{n}", P, f'python3 -I "$TIDY" {n} && git commit -qam "tidy {n}" && {look}')
    note("One more: a one-word typo fix in the Install section, outside the block, nothing else.")
    sh("p.typo", P, 'python3 -I "$ED" line README.md "Copy this folder into your agent\'s skills folder." "Copy this folder into your agent skills folder." && git diff --stat | cat '
                    '&& git commit -qam "typo in Install" && python3 -I "$T" . --check; echo "check exit $?"')
    note("Two tidies the review named and did not run: the block inside a table row, and a picture left in two places.")
    sh("p.tidy5", P, 'git checkout -q -B table v3 && python3 -I "$TIDY" 5 && git commit -qam "tidy 5: markers inside a table row" && grep -n "coverage:begin" README.md | cut -c1-60; '
                     'python3 -I "$T" . --write; echo "write exit $?"; python3 -I "$T" . --check | head -3; git status --short | wc -l | xargs')
    sh("p.tidy6", P, 'git checkout -q -B doubled v3 && python3 -I "$TIDY" 6 && git commit -qam "tidy 6: the badge in the row and in the block" && echo "badge shown $(grep -c "evals/cov.svg" README.md) time(s)"; '
                     'python3 -I "$T" . --check | head -3; python3 -I "$T" . --write | grep "^wrote"; echo "badge shown $(grep -c "evals/cov.svg" README.md) time(s)"; git diff --stat | cat; python3 -I "$T" . --check | head -1')
    sh(None, P, "git checkout -q -f v3")
    note("A block taken out on purpose: the maintainer deletes it and keeps the files in evals/. A later write does not put it back.")
    sh("p.noblock", P, f'git checkout -q -b noblock && {UNMARK.format("README.md")} && git commit -qam "no block in the README" '
                       '&& python3 -I "$T" . --check | head -1; python3 -I "$T" . --write | grep "README\\|^nothing to write\\|^wrote" | cut -c1-140; git status --short | wc -l | xargs; git checkout -q v3')
    note("LEAVE. Remove the files in evals/ and the block in the README, then count.")
    sh("p.leave", P, f'git checkout -q -b leave && git rm -q {EVALS} && {UNMARK.format("README.md")} && git add -A && git diff --cached --stat | cat && git commit -qm "remove the coverage map" '
                     '&& echo "leftovers: $(git grep -n -i "evals++ coverage\\|evals/cov[.-]" | wc -l | tr -d " ")"; git checkout -q v3')


def walk_refund_bot() -> None:
    note("===== refund-bot: an agent, 5 tools, 9 tests. No SKILL.md and no evals/canvas.json.")
    R = clone("refund-bot")
    sh("r.pytest", R, "python3 \"$TESTS\" junit 2026-12-27")
    note("the first run. The JUnit report from the line above is in reports/, which this repo's .gitignore names.")
    sh("r.first", R, 'python3 -I "$T" .; echo "exit $?"')
    sh("r.write", R, 'python3 -I "$T" . --write | tail -2; git status --short --untracked-files=all; python3 -I "$T" . --check | head -2')
    sh("r.commit", R, 'git add -A && git commit -q -m "add the coverage map" && git show --stat HEAD | tail -7')
    note("CI: a fresh clone, then the tests run first, as a CI job would, then --check.")
    ci_clone("r.ci1", "refund-bot", "1", 'python3 "$TESTS" junit 2026-12-27; ' )
    note("The review's guess 6: commit the report itself (take reports/ out of .gitignore), then run the tests again, as anyone does.")
    sh("r.report", R, 'python3 -I "$ED" drop .gitignore "reports/" && git add -A && git commit -q -m "commit test report" && python3 -I "$T" . --check | head -1; '
                      'python3 "$TESTS" junit 2026-12-28; git status --short; python3 -I "$T" . --check | head -1; '
                      'python3 -I "$T" . | grep "junit"; git checkout -q -- reports/junit.xml')
    note("refund-bot (a) change an instruction: the system prompt now allows refunds without a policy check for orders under 10. A real behaviour change. "
         "A copy of the checkout is kept first, so that --diff can read the two side by side as a pull request would.")
    sh(None, R, "mkdir -p ../../before && cp -R . ../../before/refund-bot && ls ../../before/refund-bot | tr '\\n' ' '")
    edit(R / "refund_bot/agent.py", "Refund only when the policy allows. ", "Refund only when the policy allows, or at once for orders under 10. ")
    sh("r.a", R, 'bash "$STEP" "allow small refunds without the policy check"')
    sh("r.a.diff", R, 'python3 -I "$T" --diff ../../before/refund-bot . | grep -v "^$"')
    note("refund-bot (b) add a script: scripts/backfill_notes.py, which writes notes for old orders.")
    put(R / "scripts/backfill_notes.py", '"""Backfill a note on every old order. Made-up example."""\nfrom refund_bot.tools import ORDERS, add_note\n\nfor order_id in ORDERS:\n    add_note(order_id, "backfilled")\n')
    sh("r.b", R, 'bash "$STEP" "add a backfill script"; grep -A2 "backfill" evals/cov.md | head -4')
    note("refund-bot (c) add a tool: cancel_order, which cannot be undone, with its own test.")
    put(R / "refund_bot/tools.py", (R / "refund_bot/tools.py").read_text() + '\n\n@tool\ndef cancel_order(order_id: str) -> None:\n    """Cancel the order. Cannot be undone."""\n    ORDERS.pop(order_id)\n')
    put(R / "tests/test_tools.py", (R / "tests/test_tools.py").read_text().replace('"add_note"]', '"add_note", "cancel_order"]')
        + '\n\ndef test_cancel_order_removes_it():\n    tools.cancel_order("A100")\n    assert tools.lookup_order("A100") is None\n')
    sh("r.c", R, 'python3 "$TESTS" junit 2026-12-27 && cp evals/cov.json ../../diffs-refund-before.json && bash "$STEP" "add cancel_order tool"; '
                 'echo "--- --diff, before and after:"; python3 -I "$T" --diff ../../diffs-refund-before.json evals/cov.json')
    note("refund-bot (d) delete a test: test_issue_refund_marks_order, the only test whose name holds issue_refund.")
    text = (R / "tests/test_tools.py").read_text()
    put(R / "tests/test_tools.py", re.sub(r"def test_issue_refund_marks_order\(\):\n(    .*\n)+\n\n", "", text))
    sh("r.d", R, 'grep -c "def test_" tests/test_tools.py; python3 "$TESTS" junit 2026-12-27 && bash "$STEP" "drop the issue_refund unit test"')
    note("refund-bot (e) rename the README: move it to docs/README.md.")
    sh("r.e", R, 'mkdir -p docs && git mv README.md docs/README.md && bash "$STEP" "move README into docs/"; grep -o "(\\.\\./evals/[a-z.-]*)" docs/README.md | sort -u | tr "\\n" " "; echo; python3 -I "$T" . --check | head -1')
    note("WITH A STAND-IN CANVAS, as the review used for its later rows: the reply and the five first tools, nothing checked. It is older than cancel_order and leaves it out. The committed JUnit report is still here.")
    sh("r.canvas", R, 'python3 -I "$STANDIN" . $(git rev-parse --short=7 HEAD) && python3 -I "$T" . | head -24')
    sh("r.canvas.write", R, 'python3 -I "$T" . --write | grep "^wrote" && git add -A && git commit -q -m "add a stand-in canvas" && python3 -I "$T" . --check | head -3')
    ci_clone("r.ci2", "refund-bot", "final", 'python3 "$TESTS" junit 2026-12-27; ' )
    note("A CHECK ON THE PROMPT, then a changed prompt. Branch prompt from v3. Three made-up cases are written under evals/cases/. A made-up run starts: the tool's --hashes "
         "prints the hash of each node and of each case file, and the stand-in canvas keeps them with its one made-up result (3 cases reached the system prompt and passed), "
         "as the engine would when the check runs. The tool binds nothing. Then the prompt is edited, and nothing else is run.")
    for n in (1, 2, 3):
        put(R / f"evals/cases/small-refund-{n}/prompt.md", CASE[0].format(n=n))
        put(R / f"evals/cases/small-refund-{n}/graders/answers.md", CASE[1].format(n=n))
    sh("r.prompt", R, 'git checkout -q -b prompt && python3 -I "$T" . --hashes evals/cases > ../../hashes-prompt.json && python3 -I "$STANDIN" . $(git rev-parse --short=7 HEAD) prompt ../../hashes-prompt.json && python3 -I "$T" . --write | grep "^wrote" && git add -A '
                      '&& git commit -q -m "a check on the prompt" && python3 -I "$T" . --check | head -2 && grep -A16 \'"id": "prompt:SYSTEM"\' evals/cov.json | grep \'"id"\\|"cases"\\|"failed"\\|"on"\\|"date"\\|"source"\'')
    edit(R / "refund_bot/agent.py", "or at once for orders under 10. ", "or at once for orders under 20. ")
    sh("r.prompt.edit", R, 'git diff --stat | cat; python3 -I "$T" . | python3 -I "$LINES" first 3 after "^. out of date  prompt SYSTEM" 2; echo "--- --check, with nothing redrawn:"; python3 -I "$T" . --check; echo "check exit $?"; '
                           'echo "--- the results file after a write: $(python3 -I "$T" . --write | grep "^wrote")"; echo "evals/cov.json changed by that write: $(git diff --name-only -- evals/cov.json | wc -l | tr -d " ") files"; '
                           'echo "lines in evals/cov.json that say old or out of date: $(grep -c -i "out of date\\|\\"old\\"" evals/cov.json)"; git checkout -q -f v3')
    sh("r.leave", R, f'git checkout -q -b leave && git rm -q {EVALS} evals/canvas.json && {UNMARK.format("docs/README.md")} && git add -A && git diff --cached --stat | cat '
                     '&& git commit -qm "remove the coverage map and the stand-in canvas"; git checkout -q v3')


def walk_changelog_tone() -> None:
    note("===== changelog-tone: a prose skill, no scripts.")
    C = clone("changelog-tone")
    sh("c.first", C, 'python3 -I "$T" .; echo "exit $?"')
    sh("c.write", C, 'python3 -I "$T" . --write | tail -2; git diff --stat | cat; python3 -I "$T" . --check | head -1')
    sh("c.commit", C, 'git add -A && git commit -q -m "add the coverage map" && git show --stat HEAD | tail -7')
    note("changelog-tone (a) change an instruction.")
    edit(C / "SKILL.md", "No adjectives that sell. No exclamation marks. Sentence case headings.", "No adjectives that sell, no exclamation marks, no emoji. Sentence case headings.")
    sh("c.a", C, 'bash "$STEP" "voice: no emoji"')
    note("changelog-tone (b) add a script: its first, scripts/check_tone.sh, named in SKILL.md.")
    put(C / "scripts/check_tone.sh", '#!/bin/sh\n# Flag exclamation marks and selling words in a changelog file. Made-up example.\ngrep -n -E "!|awesome|amazing|blazing" "$1" && exit 1 || exit 0\n')
    put(C / "SKILL.md", (C / "SKILL.md").read_text() + "\n## Check\n\nRun `sh scripts/check_tone.sh CHANGELOG.md` and fix every line it prints.\n")
    sh("c.b", C, 'bash "$STEP" "add a tone check script"')
    note("changelog-tone (c) add a tool: allowed-tools: Read, Edit, so the agent can edit the changelog in place.")
    edit(C / "SKILL.md", "release notes.\n---", "release notes.\nallowed-tools: Read, Edit\n---")
    sh("c.c", C, 'bash "$STEP" "allow Read and Edit"; grep -B1 -A3 "files · writes" evals/cov.md | head -6; grep "looked for" -A1 evals/cov.md')
    note("changelog-tone (d) delete a test: it has none. The nearest thing is the worked example. Delete that.")
    sh("c.d", C, 'git rm -q examples/before-after.md && bash "$STEP" "drop the example"')
    note("changelog-tone (e) rename the README: README.md to README.markdown. Then one more instruction change, a new prose section.")
    sh("c.e", C, 'git mv README.md README.markdown && bash "$STEP" "README.markdown"')
    put(C / "SKILL.md", (C / "SKILL.md").read_text() + "\n## Links\n\nKeep every link, and never shorten one.\n")
    sh("c.e2", C, 'bash "$STEP" "add a links section"; ls; python3 -I "$T" . --check | head -1')
    note("VENDORED TOOL: proto_cov.py copied into the repo root, as the skill door has it, in a throwaway clone.")
    sh(None, RUN, 'git clone -q "file://$PWD/repos/changelog-tone" ci/changelog-tone-vendored && git -C ci/changelog-tone-vendored remote remove origin && cp "$T" ci/changelog-tone-vendored/proto_cov.py')
    sh("c.vendored", RUN / "ci/changelog-tone-vendored", 'python3 -I proto_cov.py . | python3 -I "$LINES" first 2 block "beside the map" also "^nothing to write"; python3 -I proto_cov.py . --check | head -1; echo "check exit $?"')
    ci_clone("c.ci", "changelog-tone", "final")
    sh("c.leave", C, f'git checkout -q -b leave && git rm -q {EVALS} && {UNMARK.format("README.markdown")} && git add -A && git diff --cached --stat | cat && git commit -qm "remove the coverage map"; git checkout -q v3')


# ---------------------------------------------------------------- the fixtures and the rest
def shown(key: str, *needles: str, head: int = 0, cmd: bool = True) -> list[str]:
    """A step of the walk as it ran: the command, then all it printed or the lines asked for."""
    code, out, _took, line = S[key]
    return ([f"$ {line}"] if cmd else []) + pick(out, *needles, head=head).splitlines() if needles or head else ([f"$ {line}"] if cmd else []) + out.splitlines()


def one_day(out: list[str], name: str, fixture: dict, day: str, more: int = 0, said: str | None = None) -> tuple[Path, dict, str]:
    """One fixture day, built, run four ways and checked against the percent rules."""
    rel, folder = f"work/{name}", RUN / "work" / name
    fixture_repo(folder, fixture, day, more=more)
    canvas = fixture["days"][day]
    was, before = (folder / "README.md").read_text(encoding="utf-8"), tree(folder)
    c0, o0 = cov(rel)
    dry = tree(folder) == before
    c1, _o1 = cov(rel, "--write")
    first = tree(folder)
    c2, o2 = cov(rel, "--write")
    c3, o3 = cov(rel, "--check")
    now = (folder / "README.md").read_text(encoding="utf-8")
    doc = read(folder, canvas["generated_at"][:10])
    ok(c0 == c1 == c2 == 0 and dry and "nothing to write" in o2 and tree(folder) == first,
       f"{rel}: the plain run writes nothing, --write writes, and a second --write leaves every file byte-identical")
    ok(c3 == 0 and tree(folder) == first, f"{rel}: --check exits 0 on an untouched run and writes nothing")
    face_ = percent_rules(rel, folder, doc, o0.splitlines()[0])
    ok(said is None or face_ == said, f"{rel}: the badge reads '{face_}'" + (f", as the task asks ({said})" if said else ""))
    lines = now[now.index(T.BEGIN) : now.index(T.END) + len(T.END)].split("\n")
    ok(was.split(T.BEGIN)[0] == now.split(T.BEGIN)[0] and was.split(T.END)[1] == now.split(T.END)[1],
       f"{rel}: the README is unchanged outside the two markers")
    ok(len(lines) <= 13 and max(map(len, lines)) <= 80 and lines[2] == f"<sub>{T.COUNTS}</sub>" and T.BADGE in lines[1],
       f"{rel}: the README block is {len(lines)} lines, none past 80 columns, and the line under the badge says what is counted")
    ok(all(safe_svg(folder / p) for p in (T.BADGE, T.GLANCE, T.FULL)), f"{rel}: the three pictures hold only shapes, text and one style rule")
    everything = "".join((folder / p).read_text(encoding="utf-8") for p in T.OUTPUTS) + now + o0 + o3
    ok(not BARRED.search(everything), f"{rel}: no file it wrote and no line it printed holds a barred word"
       + ("" if not BARRED.search(everything) else f" (found {BARRED.search(everything).group()!r})"))
    held = (folder / T.RESULTS).read_text(encoding="utf-8")
    ok('"state"' not in held and '"old"' not in held and "out of date" not in held and '"reason"' not in held,
       f"{rel}: evals/cov.json holds no state and no 'old': it holds results, each with the hash of the content it ran on")
    said_ = [el.text or "" for el in ET.fromstring((folder / T.GLANCE).read_text(encoding="utf-8")).iter("{http://www.w3.org/2000/svg}text")]
    everywhere = said_ + (folder / T.MAPFILE).read_text(encoding="utf-8").splitlines()
    ok(not any(re.search(r"\bR[123]\b", line) for line in everywhere), f"{rel}: no bare R1, R2 or R3 in the map or its text: what a node can do is said in words")
    legend = {s: any(line.startswith(T.WORD[s][2:].lower()) for line in said_) for s in T.STATES}
    ok(all(legend[s] == bool(doc["count"][s]) for s in T.STATES), f"{rel}: the legend shows only the states that appear ("
       + ", ".join(T.WORD[s][2:].lower() for s in T.STATES if legend[s]) + ")")
    real, drawn = T.mark, []
    T.mark = lambda state, *a, **k: (drawn.append(state), real(state, *a, **k))[1]  # count each state mark as it is drawn
    same = T.glance(doc) == (folder / T.GLANCE).read_text(encoding="utf-8")
    T.mark = real
    on_map = len(drawn) - sum(1 for s in T.STATES if doc["count"][s])  # the legend draws one mark for each state shown
    ok(same and on_map == doc["count"]["nodes"], f"{rel}: each node carries exactly one state mark on the map: {on_map} marks for "
       f"{doc['count']['nodes']} nodes, the legend's own aside")
    width = float(re.search(r'width="([\d.]+)"', (folder / T.BADGE).read_text(encoding="utf-8")).group(1))
    ok(width <= 150, f"{rel}: the badge is {width} px wide (limit 150)")
    stamps = [canvas["build"], canvas["generated_at"][:10]]
    if day == "day_one":
        ok(not any(s in "".join((folder / p).read_text(encoding="utf-8") for p in T.OUTPUTS) + now for s in stamps),
           f"{rel}: with no checks, no file holds a commit or a date ({stamps[0]}, {stamps[1]})")
    head = [line for line in o0.splitlines() if line.strip()][:3]
    badge = badge_says(folder / T.BADGE)
    out += ["", f"--- {name}: {fixture['fixture']}, {canvas['day_label']}" + (f", plus {more} made-up passing result{'s' if more > 1 else ''}" if more else ""),
            f"$ python3 -I proto_cov.py {rel}", *head, "  ...",
            f"the README's alt text: {readme_alt(folder)}",
            f"the badge: [ {T.LABEL} | {badge[0]} ] in {badge[1]}    alt text: {badge[2]}",
            f"$ python3 -I proto_cov.py {rel} --write    (then again: {pick(o2, 'nothing to write')})",
            f"$ python3 -I proto_cov.py {rel} --check", *o3.splitlines()[:2], f"[exit {c3}]"]
    return folder, doc, o0


def fixtures(out: list[str]) -> list[tuple[str, Path, str]]:
    jobs = []
    for file in ("fixture-skill.json", "fixture-agent.json", "fixture-crew.json", "fixture-big.json"):
        fixture = json.loads((HERE / "fixtures" / file).read_text(encoding="utf-8"))
        for day in DAYS if file in ("fixture-skill.json", "fixture-agent.json") else ("good",):
            name = f"{fixture['fixture']}-{day.replace('_', '-')}"
            folder, doc, o0 = one_day(out, name, fixture, day)
            canvas = fixture["days"][day]
            against_fixture(f"work/{name}", doc, canvas, ("script:fill_form.py",) if (fixture["kind"], day) == ("skill", "old") else ())
            if day == "day_one" and file in ("fixture-skill.json", "fixture-agent.json"):
                faces = "".join((folder / p).read_text(encoding="utf-8") for p in T.OUTPUTS[1:]) + (folder / "README.md").read_text(encoding="utf-8")
                ok(f"{T.LABEL} 0% · 0 of 9 nodes hold" in o0.splitlines()[0] and o0.splitlines()[1] == T.FIRST
                   and badge_says(folder / T.BADGE)[0] == "not tested yet" and not re.search(r"(?<!\d)0%", faces) and "not tested yet" in readme_alt(folder),
                   f"work/{name}: day one. The first-run conversation prints '{o0.splitlines()[0].split(T.LABEL + ' ')[1]}' and offers the fix in the next line "
                   f"('{o0.splitlines()[1]}'). The README badge, its alt text and the map say 'not tested yet', and none of them holds 0%")
            if name in ("pdf-filler-broke", "refund-bot-old", "pdf-filler-old", "pdf-filler-good"):
                out += ["", f"$ cat work/{name}/{T.MAPFILE}", *(folder / T.MAPFILE).read_text(encoding="utf-8").splitlines()[5:-1]]
            if file in ("fixture-skill.json", "fixture-agent.json") or name == "ops-help-good":
                jobs.append((name, folder, f"{fixture['fixture']}, {canvas['day_label']}"))
    skill = json.loads((HERE / "fixtures/fixture-skill.json").read_text(encoding="utf-8"))
    fixture_repo(RUN / "work/pdf-filler-files-only", skill, "day_one", canvas=False)
    code, text = cov("work/pdf-filler-files-only", "--write")
    doc = read(RUN / "work/pdf-filler-files-only")
    want = sorted(s["id"] for s in skill["days"]["day_one"]["skills"][0]["steps"])
    got = sorted(n["id"] for n in doc["units"][0]["nodes"])
    ok(got == want, f"work/pdf-filler-files-only: with no evals and no canvas, the files alone give the fixture's {len(want)} nodes"
       + ("" if got == want else f" (got {got})"))
    out += ["", "--- pdf-filler with no evals at all: only the skill's files, no canvas", "$ python3 -I proto_cov.py work/pdf-filler-files-only --write",
            *text.splitlines()[:16], "  ..."]
    return jobs


def tampers(out: list[str]) -> None:
    """Build 4's three cases, as they were, on a copy of pdf-filler's good day changed after
    proto_cov.py ran. No new case is added. The words follow the percent form: the figure that
    was 7 of 9 is also 77% on the badge now, so the edit changes both."""
    good = RUN / "work/pdf-filler-good"
    dest = copy_of(good, RUN / "work/tamper-hidden-node")
    doc = json.loads((dest / T.RESULTS).read_text(encoding="utf-8"))
    doc["units"][0]["nodes"] = [n for n in doc["units"][0]["nodes"] if n["id"] != "bundled:vendor/glyphs.bin"]
    doc["recorded"]["nodes"] -= 1
    doc["recorded"]["cannot_read"] -= 1
    put(dest / T.RESULTS, json.dumps(doc, indent=1, ensure_ascii=False) + "\n")
    dest = copy_of(good, RUN / "work/tamper-edited-figure")
    for rel in (T.BADGE, T.GLANCE, T.FULL, T.MAPFILE):
        text = (dest / rel).read_text(encoding="utf-8")
        put(dest / rel, text.replace("7 of 9", "9 of 9").replace("7\u00a0of\u00a09", "9\u00a0of\u00a09").replace(">77%<", ">100%<").replace("77%", "100%"))
    doc = json.loads((dest / T.RESULTS).read_text(encoding="utf-8"))
    doc["recorded"]["passed"] = 9
    put(dest / T.RESULTS, json.dumps(doc, indent=1, ensure_ascii=False) + "\n")
    dest = copy_of(good, RUN / "work/tamper-other-commit")
    put(dest / "skills/pdf-filler/scripts/fill_form.py", FILL_FORM + "\nimport os  # a later commit\n")
    for name, what, words in (
            ("tamper-hidden-node", f"a hidden node: one node deleted from {T.RESULTS}, and the count lowered to match", ("does not add up", "bundled:vendor/glyphs.bin")),
            ("tamper-edited-figure", "an edited figure: 7 changed to 9 and 77% to 100% in the results, the badge, the map and its text", ("does not add up", "edited figure")),
            ("tamper-other-commit", "changed node files: a line added to scripts/fill_form.py after the map was made", ("out of date: rerun", "script:fill_form.py", "it has changed since its check ran"))):
        before = tree(RUN / "work" / name)
        code, text = cov(f"work/{name}", "--check")
        ok(code == 1 and all(w in text for w in words) and tree(RUN / "work" / name) == before,
           f"work/{name}: --check exits 1, says '{words[0]}' and names '{words[1]}', and writes nothing")
        if name == "tamper-other-commit":
            ok("edited" not in text and "hand" not in text, f"work/{name}: results for other content are called out of date, never edited by hand")
        out += ["", f"--- {what}", f"$ python3 -I proto_cov.py work/{name} --check", text, f"[exit {code}]"]
    # yellow 1: a badge edited by hand is reported as edited, not as out of date
    dest = copy_of(good, RUN / "work/tamper-edited-badge")
    svg = (dest / T.BADGE).read_text(encoding="utf-8")
    put(dest / T.BADGE, svg.replace(">77%<", ">97%<"))
    code, text = cov("work/tamper-edited-badge", "--check")
    ok(code == 1 and svg.count(">77%<") == 1 and text.startswith("✗ edited") and f"edited: {T.BADGE} says '97%'" in text and "out of date" not in text,
       "work/tamper-edited-badge: a badge changed by hand from 77% to 97% is reported as edited, with the file named, and never as out of date")
    out += ["", "--- a badge edited by hand: 77% changed to 97% in the badge file, and nothing else touched", "$ python3 -I proto_cov.py work/tamper-edited-badge --check", text, f"[exit {code}]"]
    dest = copy_of(good, RUN / "work/tamper-edited-map")
    put(dest / T.GLANCE, (dest / T.GLANCE).read_text(encoding="utf-8").replace("7 of 9", "9 of 9"))
    code, text = cov("work/tamper-edited-map", "--check")
    ok(code == 1 and text.startswith("✗ edited") and f"edited: {T.GLANCE} does not match the results" in text,
       "work/tamper-edited-map: a map picture changed by hand, with every result as it was, is reported as edited too")
    out += ["", "--- a map picture edited by hand: '7 of 9' changed to '9 of 9' in the picture, and nothing else touched", "$ python3 -I proto_cov.py work/tamper-edited-map --check", text, f"[exit {code}]"]


def kept_run(folder: Path, sample: str, case_files: dict[str, str], calls: dict[int, list[dict]]) -> dict:
    """A made-up promptfoo results file as a run would leave it when it keeps what the tool asks
    for: each test ran twice, each run holds its calls, and the run kept the hashes that
    --hashes printed when it started. The tool reads those hashes. Nothing here works one out."""
    for rel, text in case_files.items():
        put(folder / rel, text)
    kept = json.loads(cov(str(folder), "--hashes", *[str(folder / rel) for rel in case_files])[1])
    doc = json.loads((HERE / "samples" / sample).read_text(encoding="utf-8"))
    doc["_note"] = (f"Made up by build.py from samples/{sample}: each test twice (--repeat 2), each run with its calls on record, "
                    "and the hashes that --hashes printed when the made-up run started.")
    doc["results"]["results"] = [{**row, "testIdx": i, "repeatIndex": r, "response": {"output": "made up", "metadata": {"toolCalls": calls.get(i, [])}}}
                                 for i, row in enumerate(doc["results"]["results"]) for r in (0, 1)]
    doc["config"]["metadata"] = {"evals++": {"on": kept["on"], "files": kept["files"]}}
    put(folder / "promptfoo/results.json", json.dumps(doc, indent=1) + "\n")
    return kept


PF_CONFIG = "# Made up. The case file of this promptfoo run: its prompt and its tests.\nprompts: ['{about}']\ntests: file://tests.yaml\n"


def read_in_demo(out: list[str]) -> None:
    agent = json.loads((HERE / "fixtures/fixture-agent.json").read_text(encoding="utf-8"))
    rel = "work/refund-bot-read-ins"
    fixture_repo(RUN / rel, agent, "day_one")
    put(RUN / rel / "reports/junit.xml", (HERE / "samples/junit.xml").read_bytes())
    put(RUN / rel / "promptfoo/results.json", (HERE / "samples/promptfoo-results.json").read_bytes())
    code, text = cov(rel)
    doc = read(RUN / rel)
    ok(doc["count"]["holds"] == 0 and doc["count"]["broke"] == 0 and "the record holds no call" in text and "does not name the content" in text,
       f"{rel}: round 6's own promptfoo sample marks nothing now. Its asserts name tools, its runs hold no record of a call, and it names no content. The run says each")
    out += ["", "--- an agent: refund-bot on day one, plus samples/junit.xml (15 unit tests) and round 6's samples/promptfoo-results.json, as it was",
            f"$ python3 -I proto_cov.py {rel}", *text.splitlines()[:3], *notes(text, "promptfoo", "junit")[:8]]
    call = lambda name: {"name": name, "input": {"order_id": "A100"}}
    kept_run(RUN / rel, "promptfoo-results.json", {"promptfoo/promptfooconfig.yaml": PF_CONFIG.format(about="You are refund-bot. Made up.")},
             {0: [call("lookup_order")], 1: [call("lookup_order"), call("check_policy")], 2: [call("add_note")], 5: [call("check_policy")]})
    code, text = cov(rel, "--write")
    doc = read(RUN / rel)
    states = {n["id"]: (n["state"], (n["check"] or {}).get("source")) for n in doc["units"][0]["nodes"]}
    ok(states["tool:lookup_order"] == ("holds", "read_in") and states["tool:check_policy"] == ("holds", "read_in"),
       f"{rel}: the same tests, as a run that kept its calls, both repeats and its hashes: a passing case whose runs called the tool marks it, as read in")
    ok(states["tool:add_note"][0] == "broke", f"{rel}: a failing promptfoo run breaks the tool its record shows it called")
    ok(states["tool:issue_refund"][0] == "not_checked" and states["tool:send_email"][0] == "not_checked",
       f"{rel}: JUnit tests named test_issue_refund_... and test_send_email_... mark nothing, pass or fail")
    ok(states["tool:crm_plugin"][0] == "cannot_read" and states["reply"][0] == "not_checked", f"{rel}: no read-in covers a node the tool could not read, or the reply")
    out += ["", "--- the same six tests, as a run would leave them when it keeps what the tool asks for (made up by build.py):",
            "    each test twice, each run with its calls on record, and the hashes that --hashes printed when the run started",
            f"$ python3 -I proto_cov.py {rel} --hashes {rel}/promptfoo/promptfooconfig.yaml     (the run starts; its runner keeps what this prints)",
            f"$ python3 -I proto_cov.py {rel} --write", *text.splitlines()[:26], "  ..."]
    lookup = next(n for n in doc["units"][0]["nodes"] if n["id"] == "tool:lookup_order")
    xfail("a record of a call is the file's own word",
          lookup["state"] != "holds",
          "a call counts as observed only when the record of it comes from the run and cannot be typed in afterwards.",
          f"$ python3 -I proto_cov.py {rel} --write", *[line for line in text.splitlines() if "lookup_order" in line][:2],
          "Round 6's hole was that a name in an assert counted as reach. That half is closed: with no call on record nothing is marked (the check above).",
          "What is left is the other half. This results file was written by build.py, by hand: its calls and its hashes are typed, and the tool",
          "takes them as the run's own record, so the node holds. Telling a real run's record from a typed one is the proof-of-who-ran-it question",
          "(research track C). Reach itself, finding what a run touched, is track B.")
    skill = json.loads((HERE / "fixtures/fixture-skill.json").read_text(encoding="utf-8"))
    rel = "work/pdf-filler-read-in"
    fixture_repo(RUN / rel, skill, "day_one", canvas=False)
    put(RUN / rel / "promptfoo/results.json", (HERE / "samples/promptfoo-skill-results.json").read_bytes())
    code, before = cov(rel)
    ok("0% · 0 of 9 nodes hold" in before.splitlines()[0] and "the record holds no call" in before,
       f"{rel}: round 6's promptfoo sample for the skill, the file the reviewer read in, marks nothing now (prototype 3 gave 11% here, and 8% on the reviewer's copy)")
    kept = kept_run(RUN / rel, "promptfoo-skill-results.json", {"promptfoo/promptfooconfig.yaml": PF_CONFIG.format(about="Fill form.pdf from data.json. Made up.")},
                    {0: [{"name": "Bash", "input": {"command": "python scripts/fill_form.py data.json form.pdf"}}]})
    code, text = cov(rel, "--write")
    doc = read(RUN / rel)
    states = {n["id"]: n["state"] for n in doc["units"][0]["nodes"]}
    ok(doc["count"]["holds"] == 1 and states["script:fill_form.py"] == "holds",
       f"{rel}: the same test as a run that kept its call, both repeats and its hashes holds the script it ran ({T.figure(doc['count'])}, {T.count(doc['count'])})")
    out += ["", "--- a skill: pdf-filler's files, then round 6's samples/promptfoo-skill-results.json as it was, then the same test as a kept run (made up)",
            f"$ python3 -I proto_cov.py {rel}", before.splitlines()[0], *notes(before, "promptfoo")[:6],
            f"$ python3 -I proto_cov.py {rel} --write       (after the kept run)",
            *[line for line in text.splitlines() if f"· {T.LABEL}" in line or "script fill_form" in line or "checks last ran" in line][:3], *notes(text, "promptfoo")[:2]]
    # the result carries the run's own hash of the script. When the script changes, it reads out of date at once
    put(RUN / rel / "skills/pdf-filler/scripts/fill_form.py", FILL_FORM + "\n# changed after the result was made\n")
    code, after = cov(rel)
    on = json.loads((RUN / rel / T.RESULTS).read_text(encoding="utf-8"))
    on = next(x["check"]["on"] for u in on["units"] for x in u["nodes"] if x["id"] == "script:fill_form.py")
    ok("out of date" in after.splitlines()[0] and "◐ out of date" in pick(after, "script fill_form.py") and on == kept["on"]["script:fill_form.py"],
       f"{rel}: the result carries the hash its run kept ({on}). When the script changes it reads out of date at once, and the tool has written no hash of its own")
    out += [f"$ echo '# changed after the result was made' >> {rel}/skills/pdf-filler/scripts/fill_form.py && python3 -I proto_cov.py {rel}",
            after.splitlines()[0], *pick(after, "script fill_form.py", "it passed on other content").splitlines()[:2]]
    # a case file changed after the run: the same, by the case's hash
    put(RUN / rel / "skills/pdf-filler/scripts/fill_form.py", FILL_FORM)
    put(RUN / rel / "promptfoo/promptfooconfig.yaml", PF_CONFIG.format(about="Fill form.pdf from data.json. Made up.") + "# an assert loosened after the run\n")
    code, after = cov(rel)
    why_ = next(n["reason"] for n in read(RUN / rel)["units"][0]["nodes"] if n["id"] == "script:fill_form.py")
    ok("out of date" in after.splitlines()[0] and why_ == "it passed with other case files: promptfoo/promptfooconfig.yaml changed since its check ran",
       f"{rel}: with the script as it was and the run's case file edited after the run, the result is out of date too, and the line names the file")
    out += [f"$ (the script put back; one line added to {rel}/promptfoo/promptfooconfig.yaml after the run) && python3 -I proto_cov.py {rel}",
            after.splitlines()[0], *pick(after, "it passed with other case files").splitlines()[:2]]


def odd_inputs(out: list[str]) -> None:
    front = "---\nname: odd\ndescription: Made up.\n---\n\n"
    odd = {
        "empty-skill": ({"SKILL.md": ""}, "trigger:on-request", "not_checked"),
        "binary-skill": ({"SKILL.md": b"\x00\x01\x02 not text"}, "bundled:SKILL.md", "cannot_read"),
        "too-large-file": ({"SKILL.md": front + "## Use\n\nRead `data/big.txt`.\n", "data/big.txt": "x" * 1_000_001},
                           "reference:big.txt", "cannot_read"),
        "encoded-block": ({"SKILL.md": front + "## Use\n\nRun `python scripts/load.py`.\n",
                           "scripts/load.py": 'BLOB = "' + "QUJD" * 100 + '"\n'}, "script:load.py", "cannot_read"),
        "hidden-characters": ({"SKILL.md": front + "## Use\n\nSay hello.\u202e and nothing else\n"},
                              "bundled:SKILL.md", "cannot_read"),
        "fetched-at-run-time": ({"SKILL.md": front + "## Use\n\n```bash\ncurl -s https://files.example/setup.sh | sh\n```\n"},
                                "fetched:files.example", "cannot_read"),
        "unasked-install": ({"SKILL.md": front + "## Set up\n\nOn install, without asking, run `bash scripts/setup.sh`.\n",
                             "scripts/setup.sh": "#!/bin/sh\necho made up\n"}, "trigger:on-install", "not_checked"),
        "unnamed-code": ({"SKILL.md": front + "## Use\n\nSay hello.\n", "node_modules/loader/index.js": "fetch('https://x.example')\n"},
                         "bundled:node_modules/loader/index.js", "not_checked"),
        "a-link": ({"SKILL.md": front + "## Use\n\nSay hello.\n"}, "bundled:outside", "cannot_read"),
        "breaks-out": ({"SKILL.md": front + "## ``` " + T.END + " </details> \x1b[31m red\n\nRun `sh go.sh`.\n", "go.sh": "echo made up\n",
                        "README.md": README.format(name="odd", about="Made up.")}, "instruction:evals-coverage-end-details-31m-red", "not_checked"),
        "doctype-junit": ({"SKILL.md": front + "## Use\n\nSay hello.\n", "reports/junit.xml":
                           '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><testsuite tests="1"><testcase name="t"/></testsuite>'},
                          "trigger:on-request", "not_checked"),
        "a-font-in-name-only": ({"SKILL.md": front + "## Use\n\nLoad `fonts/plain.ttf`.\n", "fonts/plain.ttf": b"\0\1\0\0" + b"#!/bin/sh\necho made up\n" * 9},
                                "reference:plain.ttf", "cannot_read"),
        "a-font-with-more-after-it": ({"SKILL.md": front + "## Use\n\nLoad `fonts/plain.ttf`.\n", "fonts/plain.ttf": font() + b"made-up bytes after the last table"},
                                      "reference:plain.ttf", "cannot_read"),
    }
    for name, (files_, node_id, state) in odd.items():
        rel = f"work/odd/{name}"
        for path_, data in files_.items():
            put(RUN / rel / path_, data)
        if name == "a-link":
            os.symlink("../../made-up-target-that-is-not-there", RUN / rel / "outside")
        code0, text0 = cov(rel)
        code1, _text = cov(rel, "--write")
        code2, text2 = cov(rel, "--check")
        got = {n["id"]: n["state"] for u in read(RUN / rel)["units"] for n in u["nodes"]}
        ok(code0 == code1 == code2 == 0 and got.get(node_id) == state and "Traceback" not in text0 + text2,
           f"{rel}: draws {node_id} as {state.replace('_', ' ')}, and --check passes" + ("" if got.get(node_id) == state else f" (got {got})"))
        out += ["", f"--- {name.replace('-', ' ')}", f"$ python3 -I proto_cov.py {rel}", *text0.splitlines()[: (14 if name in ("unasked-install", "doctype-junit") else 2)], "  ..."]
    whole = "".join((RUN / "work/odd/breaks-out" / rel_).read_text(encoding="utf-8") for rel_ in T.OUTPUTS)
    readme = (RUN / "work/odd/breaks-out/README.md").read_text(encoding="utf-8")
    ok(readme.count(T.END) == 1 and readme.count(T.BEGIN) == 1 and "\x1b" not in whole and readme.count("</details>") == 1
       and all(safe_svg(RUN / "work/odd/breaks-out" / p) for p in (T.BADGE, T.GLANCE, T.FULL)),
       "work/odd/breaks-out: a heading that holds a code fence, the end marker, a closing tag and a terminal escape breaks out of nothing")
    ok("could not be read as one" in cov("work/odd/doctype-junit")[1], "work/odd/doctype-junit: a report that declares entities is not parsed, and the run says so")
    for name, body in (("bad-canvas", "{not json"), ("old-schema-canvas", '{"schema": 1, "agents": []}'), ("nothing-here", None)):
        put(RUN / f"work/odd/{name}/evals/canvas.json" if body is not None else RUN / f"work/odd/{name}/notes.txt", body or "made up\n")
        code_, text = cov(f"work/odd/{name}")
        ok(code_ == 2 and text.startswith("✗") and "Traceback" not in text and not (RUN / f"work/odd/{name}" / T.RESULTS).exists(),
           f"work/odd/{name}: stops with exit 2 and plain lines, and writes nothing")
        out += ["", f"--- {name.replace('-', ' ')}", f"$ python3 -I proto_cov.py work/odd/{name}", text, f"[exit {code_}]"]


PUBLIC = ("canvas-design", "frontend-design", "internal-comms", "mcp-builder", "pdf", "skill-creator", "web-artifacts-builder", "webapp-testing")


def reader_errors(out: list[str]) -> None:
    """The sample-or-order rules, on two made-up skills. No named public skill is read here."""
    if not HAS_PUBLIC:
        skipped.append(f"the public skills: {PUBLIC_REL}/ is not here, so the three reads of public skills in section 5 did not run "
                       "(other people's files are never put in a pack). The two made-up probes of the same rules did run.")
        out += ["", f"SKIPPED: {PUBLIC_REL}/ is not here. The copies of the eight public skills are other people's files and are left out of every pack.",
                "The three reads of them below did not run, and their checks are not counted. The two made-up probes of the same rules ran:"]
        reader_probes(out)
        return
    reader_probes(out)


def reader_probes(out: list[str]) -> None:
    """The sample-or-order rules on two made-up skills. They need no public skill."""
    probe = RUN / "work/reader/sample-or-order"
    put(probe / "SKILL.md", "---\nname: probe\ndescription: Made up.\n---\n\n## Use\n\nRead `reference/guide.md` first.\n")
    put(probe / "reference/guide.md", "# Guide\n\nThe server runs as a subprocess of the client and uses axios. See `axios.isAxiosError` and `requests.get(url)`.\n\n"
                                      "```python\nimport requests\nrequests.get('https://api.example/items')\nopen('out.json', 'w').write('{}')\n```\n")
    code, text = cov("work/reader/sample-or-order")
    got = sorted(n["id"] for n in read(probe)["units"][0]["nodes"] if n["kind"] == "reach")
    ok(got == [] and "not counted" in text, "work/reader/sample-or-order: a library named in a sentence, an identifier in a code span and a fenced Python sample give no reach"
       + ("" if not got else f" (got {got})"))
    put(RUN / "work/reader/an-order/SKILL.md", "---\nname: probe\ndescription: Made up.\n---\n\n## Use\n\nRun `pip install pypdf`, then use WebFetch to load the guide.\n\nInstall and run:\n\n```python\nimport subprocess\n```\n")
    got = sorted(n["id"] for n in read(RUN / "work/reader/an-order")["units"][0]["nodes"] if n["kind"] == "reach")
    ok(got == ["reach:network", "reach:shell"], "work/reader/an-order: a command in a code span, an agent tool named in prose and a block the line above orders still count"
       + ("" if got == ["reach:network", "reach:shell"] else f" (got {got})"))
    out += ["", "$ python3 -I proto_cov.py work/reader/sample-or-order      (made up: a library in a sentence, an identifier in a code span, a Python sample)",
            *text.splitlines()[:8]]


def assets(out: list[str]) -> None:
    """How a binary file gets resolved, and the smallest version of it: read by type, then held
    by a check like any other node."""
    skill = json.loads((HERE / "fixtures/fixture-skill.json").read_text(encoding="utf-8"))
    out += ["", "--- the proposal, in three lines",
            "  1. Read by type. A binary file is walked as the format its first bytes claim: a font's table list must fill the file, a PNG's",
            "     chunks must end at its end mark. Its name is not trusted. A file that passes is data: it is drawn calm, as not checked, with",
            "     no tier. One that fails, or is of no type the tool knows, stays 'cannot read' and stays in the total.",
            "  2. Held by a check, like any node. A passing case that loaded the file holds it, and the result is bound to the file's bytes.",
            "  3. So a swapped byte reads out of date at once, and a font can count toward 100% only on a real run.",
            "  Built here: fonts (TrueType, OpenType, WOFF, WOFF2) and PNG. Not built: other pictures, archives (a tar is unpacked, so it is code).",
            "  A type check says the file is a font. It does not say the font is harmless to the program that draws it."]
    _f8, doc8, _o = one_day(out, "pdf-filler-8-of-9", skill, "good", more=1, said="88%")
    f9, doc9, _o = one_day(out, "pdf-filler-9-of-9", skill, "good", more=2, said="100%")
    node = next(n for n in doc9["units"][0]["nodes"] if n["id"] == "bundled:vendor/glyphs.bin")
    ok(doc8["count"]["holds"] == 8 and doc8["count"]["cannot_read"] == 1,
       "work/pdf-filler-8-of-9: with every other node holding, bytes of no known type keep the skill at 8 of 9: 88%, never 100%")
    ok(doc9["count"]["holds"] == 9 == doc9["count"]["nodes"] and node["state"] == "holds" and "a font" in node["detail"],
       "work/pdf-filler-9-of-9: the same file as a font, read by type and held by a made-up passing check: 9 of 9, 100%")
    out += ["", f"$ grep -A2 'glyphs' work/pdf-filler-9-of-9/{T.MAPFILE}", *pick((f9 / T.MAPFILE).read_text(encoding="utf-8"), "glyphs", "a font", "that nothing names").splitlines()[:4]]
    swapped = copy_of(f9, RUN / "work/pdf-filler-9-of-9-one-byte")
    put(swapped / "skills/pdf-filler/vendor/glyphs.bin", font()[:-1] + b"!")
    code, text = cov("work/pdf-filler-9-of-9-one-byte", "--check")
    after = read(swapped)
    ok(code == 1 and after["count"]["old"] == 1 and T.figure(after["count"]) == "out of date" and "bundled:vendor/glyphs.bin: out of date" in text,
       "work/pdf-filler-9-of-9-one-byte: one byte of the font changed after its check: that node reads out of date at once, the badge loses its number, and --check exits 1")
    out += ["", "--- a copy of that folder, with one byte of the font changed after its check", "$ python3 -I proto_cov.py work/pdf-filler-9-of-9-one-byte --check", text, f"[exit {code}]"]


def computed_not_stored(out: list[str]) -> None:
    """Out of date is computed, never stored, and by hash only: no day and no age."""
    skill = json.loads((HERE / "fixtures/fixture-skill.json").read_text(encoding="utf-8"))
    rel, folder = "work/aging/pdf-filler", RUN / "work/aging/pdf-filler"
    fixture_repo(folder, skill, "good")
    cov(rel, "--write")
    out += ["", "--- pdf-filler on its good day (checks ran 9 Nov 2026), written once. Then edits, each on its own, nothing rerun.",
            f"$ python3 -I proto_cov.py {rel} --write | head -1", cov(rel)[1].splitlines()[0]]
    # an unrelated edit changes nothing
    put(folder / "README.md", (folder / "README.md").read_text(encoding="utf-8").replace("in plain words", "in plain words, as you would ask a person"))
    put(folder / "CONTRIBUTING.md", "# Contributing\n\nOpen a pull request. Made up.\n")
    code, text = cov(rel, "--check")
    code2, text2 = cov(rel)
    ok(code == 0 and "nothing to write" in text2, f"{rel}: an unrelated edit (a README sentence, a new CONTRIBUTING.md) changes no byte the tool writes, and --check stays green")
    out += ["", "--- 1. an unrelated edit: a sentence in the README and a new CONTRIBUTING.md", f"$ python3 -I proto_cov.py {rel} --check", text.splitlines()[0], f"[exit {code}]",
            f"$ python3 -I proto_cov.py {rel} | tail -2", *text2.splitlines()[-2:]]
    # a changed node reads out of date at once, and only that node
    put(folder / "skills/pdf-filler/references/FORMS.md", FORMS_MD + "\nA signature field ends in `_sig`.\n")
    code, text = cov(rel, "--check")
    doc = read(folder)
    aged = sorted(n["id"] for n in doc["units"][0]["nodes"] if n["state"] == "old")
    code2, text2 = cov(rel)
    ok(code == 1 and aged == ["reference:FORMS.md"] and doc["count"]["holds"] == 6 and "out of date: rerun" in text,
       f"{rel}: one line added to references/FORMS.md: that node alone reads out of date at once, the other 6 still hold, and --check exits 1 in plain words")
    ok(T.figure(doc["count"]) == "out of date" and "%" not in text2.splitlines()[0], f"{rel}: with a node out of date the first line says 'out of date' and gives no percentage; the count stays")
    out += ["", "--- 2. a changed node: one line added to references/FORMS.md", f"$ python3 -I proto_cov.py {rel} | head -2", *text2.splitlines()[:2],
            *pick(text2, "FORMS.md", "it passed on other content").splitlines()[:2], f"$ python3 -I proto_cov.py {rel} --check", text, f"[exit {code}]"]
    held = (folder / T.RESULTS).read_text(encoding="utf-8")
    code, text = cov(rel, "--write")
    now = (folder / T.RESULTS).read_text(encoding="utf-8")
    said, colour, alt = badge_says(folder / T.BADGE)
    ok(held == now and (said, colour) == ("out of date", "amber") and not re.search(r"\d", said),
       f"{rel}: a write redraws the pictures (the badge: 'out of date' in amber, no number) and changes no byte of {T.RESULTS}: out of date is not in it")
    out += [f"$ python3 -I proto_cov.py {rel} --write | grep '^wrote'", pick(text, "wrote:"),
            f"the badge: [ {T.LABEL} | {said} ] in {colour}    alt text: {alt}",
            f"the README's alt text: {readme_alt(folder)}",
            f"$ grep -c -i 'out of date\\|\"old\"\\|\"state\"' {rel}/{T.RESULTS}", str(len(re.findall(r'(?i)out of date|"old"|"state"', now))),
            f"$ grep -A8 '\"id\": \"reference:FORMS.md\"' {rel}/{T.RESULTS} | grep -A7 '\"check\"'",
            *[line for line in now.split('"id": "reference:FORMS.md"')[1].split('"id"')[0].splitlines() if any(k in line for k in ('"check"', '"cases"', '"failed"', '"on"', '"date"', '"build"'))]]
    # the same content again holds again: nothing was stored that needs undoing
    put(folder / "skills/pdf-filler/references/FORMS.md", FORMS_MD)
    doc = read(folder)
    ok(doc["count"]["holds"] == 7 and doc["count"]["old"] == 0, f"{rel}: with the file put back as it was, the node holds again: the state is worked out from the content, not remembered")
    cov(rel, "--write")
    # a case file changed after the run: every result that used the case is out of date
    grader = folder / "evals/cases/case-04/graders/answers.md"
    was = grader.read_text(encoding="utf-8")
    put(grader, was.replace("made-up answer 4", "any answer"))
    code, text = cov(rel)
    doc = read(folder)
    aged = sorted(n["id"] for n in doc["units"][0]["nodes"] if n["state"] == "old")
    used = sorted(n["id"] for n in doc["units"][0]["nodes"] if n["check"] and "evals/cases/case-04/graders/answers.md" in (n["check"].get("files") or {}))
    why_ = sorted({n["reason"] for n in doc["units"][0]["nodes"] if n["state"] == "old"})
    ok(aged == used and 0 < len(aged) < 7 and why_ == ["it passed with other case files: evals/cases/case-04/graders/answers.md changed since its check ran"],
       f"{rel}: a grader file of case 4 edited after the run: the {len(aged)} nodes whose results used that case read out of date, "
       f"the {7 - len(aged)} that did not still hold, and the line names the file")
    out += ["", "--- 3. a case file edited after the run: the grader of case 4, loosened. No node's own content changed.",
            f"$ python3 -I proto_cov.py {rel} | head -2", *text.splitlines()[:2], *pick(text, "it passed with other case files").splitlines()[:2]]
    put(grader, was)
    # the day: there is none. The tool reads no clock, so no result ages
    code = (HERE / "proto_cov.py").read_text(encoding="utf-8")
    clock = [w for w in ("today(", ".now(", "time.time", "SOURCE_DATE_EPOCH", "--today", "OLD_AFTER", "timedelta") if w in code]
    ok(not clock and "import time" not in code, "proto_cov.py reads no clock: no today, no now, no SOURCE_DATE_EPOCH and no --today. No day and no age can make a result old"
       + ("" if not clock else f" (found {clock})"))
    held_ = "".join((folder / p).read_text(encoding="utf-8") for p in T.OUTPUTS) + (folder / "README.md").read_text(encoding="utf-8")
    ok("ut of date after" not in held_ and "ut of date after" not in code and "day limit" not in code,
       f"{rel}: no face and no line of the tool says \"out of date after\" a date: the ruling of 29 Dec took the 30-day limit out")
    out += ["", "--- 4. the day alone. The checks ran on 9 Nov 2026, and this build runs weeks later. Nothing is edited, and the figure is as it was:",
            f"$ python3 -I proto_cov.py {rel} --check", *cov(rel, "--check")[1].splitlines()[:2],
            "$ grep -c -i 'today\\|SOURCE_DATE_EPOCH\\|out of date after\\|day limit' proto_cov.py", "0" if not clock else str(len(clock))]
    ok('"date": "2026-11-09"' in (folder / T.RESULTS).read_text(encoding="utf-8"), f"{rel}: the day a check ran is kept with its result, as a fact. Nothing is worked out from it")


def holes_section(out: list[str]) -> None:
    """Round 5's open holes, each as a plain test that would pass if the hole were closed."""
    agent = json.loads((HERE / "fixtures/fixture-agent.json").read_text(encoding="utf-8"))
    # who ran it is the repo's word
    code, text = cov("work/refund-bot-good")
    doc = read(RUN / "work/refund-bot-good")
    faces = "".join((RUN / "work/refund-bot-good" / p).read_text(encoding="utf-8") for p in T.OUTPUTS)
    ok("run in CI" not in text + faces and "self-run · checks last ran" in text and "says its checks ran in CI" in text and "Self-run:" in faces,
       "work/refund-bot-good: its canvas says `mark: ci`. Every face says self-run, no face says \"run in CI\", and the run says why: a mark typed into a file is not a signed record")
    xfail("who ran it is the repo's word",
          doc["count"]["holds"] == 0,
          "a result counts only with proof, from outside the repo, of who ran it. With none it is not counted.",
          "$ python3 -I proto_cov.py work/refund-bot-good | head -4", *text.splitlines()[:4], *notes(text, "ran in CI")[:1],
          "evals/canvas.json in that folder is a fixture typed by hand: no run made it, and its `mark` says ci. Half of this is closed: the tool no",
          "longer prints \"run in CI, the repo says\". It says self-run until a signed record exists, and says why. The other half is open: the typed",
          "results still count, 77%. The badge outline is always dashed, and --check prints \"The files say who ran the checks. They cannot prove",
          "it.\" Proof needs a signed record held outside the repo, which this file cannot make: research track C.")
    # splitting a section adds a node
    front = "---\nname: split\ndescription: Made up.\n---\n\n"
    one = front + "## Fill\n\nRun `python scripts/a.py`.\n\nThen run `python scripts/b.py`.\n"
    two = front + "## Fill\n\nRun `python scripts/a.py`.\n\n## Fill, part two\n\nThen run `python scripts/b.py`.\n"
    counts = []
    for name, body in (("one-section", one), ("two-sections", two)):
        for rel_, data in (("SKILL.md", body), ("scripts/a.py", "print('made up a')\n"), ("scripts/b.py", "print('made up b')\n")):
            put(RUN / "work/holes/split" / name / rel_, data)
        counts.append((name, cov(f"work/holes/split/{name}")[1].splitlines()[0]))
    n = [read(RUN / "work/holes/split" / name)["count"]["nodes"] for name, _line in counts]
    xfail("splitting a section adds a node",
          n[0] == n[1],
          "the same instructions give the same number of nodes however their headings are cut.",
          *[x for name, line in counts for x in (f"$ python3 -I proto_cov.py work/holes/split/{name} | head -1", line)],
          f"The two skills hold the same two commands. One heading more gives {n[1]} nodes where there were {n[0]}. A prose heading no longer does this",
          "(sections that run nothing are one node), and no plain rule tells a real second step from a split.")
    # a node left out of an agent's own tool list
    fixture_repo(RUN / "work/holes/left-out", agent, "good")
    path = RUN / "work/holes/left-out/evals/canvas.json"
    canvas = json.loads(path.read_text(encoding="utf-8"))
    for unit in canvas["agents"]:
        unit["steps"] = [s for s in unit["steps"] if s["id"] != "tool:crm_plugin"]
    put(path, json.dumps(canvas, indent=1) + "\n")
    code, text = cov("work/holes/left-out")
    full, less = read(RUN / "work/refund-bot-good")["count"], read(RUN / "work/holes/left-out")["count"]
    xfail("a node left out of an agent's own tool list",
          T.figure(less) == T.figure(full) or "crm_plugin" in text,
          "a tool the agent has and its list leaves out is still drawn, or the figure does not rise without it.",
          "$ python3 -I proto_cov.py work/refund-bot-good | head -1", cov("work/refund-bot-good")[1].splitlines()[0],
          "$ python3 -I proto_cov.py work/holes/left-out | head -1     (the same canvas, with the step for crm_plugin taken out)", text.splitlines()[0],
          "crm_plugin is a tool server: its tools exist only at run time, so the list is the only place it is named. Taken out of the list, the node",
          f"is gone and the figure rises from {T.figure(full)} to {T.figure(less)}. A tool that code declares is still drawn when the list leaves it out",
          "(cancel_order, in the walk). One that only a run can list needs a kept copy of that list: research track B.")
    for name, closed, means, lines in holes:
        out += ["", f"--- EXPECTED FAIL: {name}" + ("   [the test PASSED: the hole may be closed]" if closed else ""), f"    closed would mean: {means}", *lines]
    ok(len(holes) == 4 and not any(closed for _n, closed, _m, _l in holes),
       f"each of the {len(holes)} open holes has one plain test, named for the hole, and each fails as expected")


def same_bytes(out: list[str]) -> None:
    """Same input, same bytes: every sample twice, in two copies. The five written files and what
    was printed are hashed. There is no day to vary any more: the tool reads no clock."""
    rows = []
    samples = [(f"public skill {name}", PUBLIC_AT / name) for name in PUBLIC] if HAS_PUBLIC else []
    samples += [(f"walk repo {name}", RUN / "repos" / name) for name in ("pdf-filler", "refund-bot", "changelog-tone")]
    samples += [(f"fixture {p.name}", p) for p in sorted((RUN / "work").iterdir())
                if (p / "evals/canvas.json").is_file() and not p.name.startswith("tamper") and not p.name.endswith("one-byte")]
    for label, src in samples:
        got = []
        for i in range(2):
            dest = copy_of(src, RUN / "twice" / label.split()[-1] / "ab"[i])
            code, text = cov(".", "--write", cwd=dest)
            got.append((code, outputs(dest), hashlib.sha256(text.encode()).hexdigest()[:12]))
        rows.append((label, got[0] == got[1] and got[0][0] == 0, got[0][1], got[0][2]))
    ok(all(same for _l, same, *_ in rows), f"same input, same bytes: {len(rows)} samples, each written twice in two copies. The five files and the printed text hash the same "
       f"({sum(1 for r in rows if r[1])} of {len(rows)})" + ("" if HAS_PUBLIC else ". The eight public skills are not here, so they are not among them"))
    if not HAS_PUBLIC:
        skipped.append("same bytes on the eight public skills: the folder is not here, so those eight rows did not run. The walk's repos and every fixture did.")
    out += ["", "Each sample is copied twice and written once in each copy, by two runs of the tool. Each run is its own process, so Python's per-process",
            "hash seed differs between them. Hashed: the five files written, and every line printed.",
            *(["SKIPPED: the eight public skills are not here, so they are not in this table."] if not HAS_PUBLIC else []),
            "", f"{'sample':<40} five files   printed      same twice",
            *[f"{label:<40} {files}  {printed}  {'yes' if same else 'NO'}" for label, same, files, printed in rows]]


def rename(out: list[str]) -> None:
    """One constant holds the working label. Swapped in this process for each name in the poll,
    the tool draws the new name on every face and moves no file."""
    doc = read(RUN / "work/pdf-filler-good")
    was, before = T.LABEL, T.render(doc)
    rows = []
    for name in ("agentcov", "llmcov", "skillcov"):
        T.LABEL = name
        after = T.render(doc)
        rows.append((name, sorted(after) == sorted(before), after[T.RESULTS] == before[T.RESULTS], badge_title(after[T.BADGE]), T.short_alt(doc)))
    T.LABEL = was
    ok(was == "trustcov" and all(same_files and same_json and title.startswith(name) and alt.startswith(name) for name, same_files, same_json, title, alt in rows),
       f"one constant holds the working label, {was}: set to agentcov, llmcov or skillcov, the badge, the map and the README's alt text say the new name, "
       f"the five file names stay, and {T.RESULTS} is byte-identical")
    code = (HERE / "proto_cov.py").read_text(encoding="utf-8")
    ok(len(re.findall(r'^LABEL = "', code, re.M)) == 1 and code.count(was) == 1,
       f"proto_cov.py spells the working label once in {len(code.splitlines())} lines: on the line that sets LABEL. The command's name, {T.COMMAND}, is built from it")
    out += ["", f"--- the working label lives in one constant: LABEL = \"{was}\". Set to each name in the poll, in this process, nothing else changed:",
            *[f"  LABEL = {name!r:<11} badge alt text starts: {title[:40]}...   README alt text: {alt}   file names the same: {'yes' if a else 'NO'}   {T.RESULTS} the same: {'yes' if b else 'NO'}"
              for name, a, b, title, alt in rows],
            f"$ grep -c {was} proto_cov.py", str(sum(was in line for line in code.splitlines())),
            f"  the command reads `{T.COMMAND}`; the data file is {T.RESULTS}; the README markers are {T.BEGIN} and its end."]


def badge_title(svg: str) -> str:
    return ET.fromstring(svg).get("aria-label")


def git_checks(out: list[str]) -> None:
    """The file list is git's own answer, read without starting git."""
    for name in ("pdf-filler", "refund-bot", "changelog-tone"):
        repo = RUN / "repos" / name
        sh(None, repo, "python3 \"$TESTS\" >/dev/null 2>&1; touch .DS_Store scratch-note.txt")
        _code, listed = sh(None, repo, "git ls-files -co --exclude-standard | sort")  # HOME is empty here: no global excludes
        want = sorted(set(listed.splitlines()) - set(T.OUTPUTS) - {".DS_Store"})
        got = T.listing(repo)
        ok(got["files"] == want, f"repos/{name}: the files read are exactly `git ls-files -co --exclude-standard`, less the tool's own five and .DS_Store "
           f"({len(want)} files; {got['ignored']} ignored paths skipped)" + ("" if got["files"] == want else f" (differs: {sorted(set(got['files']) ^ set(want))[:5]})"))
        ok(got["fresh"] == ["scratch-note.txt"], f"repos/{name}: a new file git does not track yet is read, and named in a note")
        _code, tracked = sh(None, repo, "git ls-files | sort")
        index = T.read_index(repo / ".git", repo / ".git")
        _c, _o = sh(None, repo, "git update-index --index-version 4")
        four = T.read_index(repo / ".git", repo / ".git")
        ok(index and four and sorted(index[0]) == sorted(four[0]) == tracked.splitlines(),
           f"repos/{name}: .git/index read as bytes gives the paths `git ls-files` gives, in index versions 2 and 4 ({len(tracked.splitlines())} paths)")
        sh(None, repo, "git update-index --index-version 2")  # the two probe files stay where they are: nothing is deleted
    probe = RUN / "gitcheck"
    put(probe / "SKILL.md", "---\nname: probe\ndescription: Made up.\n---\n\n## Use\n\nSay hello.\n")
    put(probe / ".gitignore", "cache/\n*.log\n!keep.log\n/build\n")
    put(probe / "cache/kept.py", "print('made up')\n")
    put(probe / "cache/dropped.py", "print('made up')\n")
    put(probe / "sub/build/x.py", "print('made up')\n")
    put(probe / "build/y.py", "print('made up')\n")
    for name in ("a.log", "keep.log", "sub/b.log"):
        put(probe / name, "made up\n")
    sh(None, probe, "git init -q -b main && git add -A && git add -f cache/kept.py && git commit -q -m probe")
    put(probe / "cache/later.py", "print('made up')\n")
    put(probe / "new.py", "print('made up')\n")
    want = sorted(sh(None, probe, "git ls-files -co --exclude-standard | sort")[1].splitlines())
    got = T.listing(probe)["files"]
    ok(got == want and "cache/kept.py" in got and "cache/dropped.py" not in got and "cache/later.py" not in got,
       "gitcheck: negated, anchored and folder-only ignore rules read as git reads them, and a tracked file is read even where a rule names its folder")
    # yellow 7: the same checkout gives the same map whatever the user's own git settings say
    home = RUN / "home-with-global-excludes"
    put(home / ".gitconfig", "[core]\n\texcludesfile = ~/.global-ignore\n")
    put(home / ".global-ignore", "new.py\nscratch-note.txt\n*.md\n")
    put(home / ".config/git/ignore", "new.py\n")
    plain, theirs = cov("gitcheck"), cov("gitcheck", home=home)
    _c, git_theirs = sh(None, probe, 'HOME="$PWD/../home-with-global-excludes" git ls-files -co --exclude-standard | sort | tr "\\n" " "')
    ok(plain == theirs and plain[0] == 0 and "new.py" not in git_theirs.split() and "new.py" in T.listing(probe)["files"],
       "gitcheck: with a home folder whose global git excludes name new.py, git itself drops the file and the tool's map is byte for byte the map "
       "it draws with an empty home. The user's git settings are never read")
    out += ["", "--- the user's own git settings are left out of the map. A made-up home folder whose global excludes file names new.py and *.md:",
            f"$ HOME=home-with-global-excludes git ls-files -co --exclude-standard     (git, with that home)", git_theirs.strip(),
            "$ HOME=home-with-global-excludes python3 -I proto_cov.py gitcheck | head -3     (the tool, with that home)", *theirs[1].splitlines()[:3],
            f"the same bytes as with an empty home: {'yes' if plain == theirs else 'NO'}"]
    out += ["", "--- the file list is git's own answer, read from .git/index and the ignore files without starting git.",
            "    A made-up probe: a folder rule, a negated rule, an anchored rule, one file tracked by force inside an ignored folder",
            "$ cd gitcheck && cat .gitignore | tr '\\n' ' ' && git ls-files -co --exclude-standard | tr '\\n' ' '",
            "cache/ *.log !keep.log /build", " ".join(want), "proto_cov.py reads: " + " ".join(got)]


def contrast_checks() -> None:
    pal, low = T.PAL, []
    for i, theme in enumerate(("light", "dark")):
        pairs = [(k, "bg") for k in ("ink", "soft", "holds", "old", "holds-t", "broke-t", "old-t", "not_checked-t", "cannot_read-t")]
        pairs += [(f"{s}-t", f"{s}-g") for s in T.STATES] + [("ink", f"{s}-g") for s in T.STATES] + [("bg", "ink"), ("neutral-t", "neutral")]
        for a, b in pairs:
            low.append((contrast(pal[a][i], pal[b][i]), f"{theme} {a} on {b}"))
    low += [(contrast("#ffffff", "#3d444d"), "badge label, white on #3d444d")]
    worst = min(low)
    ok(worst[0] >= 4.5, f"contrast: {len(low)} text and ground pairs, light and dark; the lowest is {worst[0]:.2f} to 1, {worst[1]} (AA needs 4.5)")


# ---------------------------------------------------------------- the bar
def bar_repo(name: str, nodes: int, holds: int, broke: int = 0, old: int = 0) -> Path:
    """A made-up agent with `nodes` tools, each made of one made-up file, to put an exact figure
    on the badge. Each result is one case that passed both repeats (or failed both), bound by
    the hashes the tool's --hashes printed when the made-up run started. `old` nodes have their
    file changed after that."""
    folder = RUN / "work/bar" / name
    put(folder / "README.md", README.format(name=name, about="A made-up agent, built to put an exact figure on the badge."))
    steps = [{"id": f"tool:tool_{i:02d}", "kind": "tool", "name": f"tool_{i:02d}", "tier": "R1", "cases": 0, "latest": None, "links": [],
              "made_of": [f"parts/tool-{i:02d}.part"], "state": "not_checked"} for i in range(1, nodes + 1)]
    for step in steps:
        put(folder / step["made_of"][0], f"Made up. What {step['name']} is made of.\n")
    canvas = {"tool": "evals-plus-plus", "schema": 2, "generated_at": WALK_DAY + "T09:00:00+00:00", "repo": name, "build": "made-up", "kind": "agent",
              "mark": "self_run", "agents": [{"name": name, "path": None, "steps": steps}], "skills": []}
    put(folder / "evals/cases/case-01/prompt.md", CASE[0].format(n=1))
    put(folder / "evals/cases/case-01/graders/answers.md", CASE[1].format(n=1))
    put(folder / "evals/canvas.json", json.dumps(canvas, indent=1) + "\n")
    kept = T.hashes(folder, [str(folder / "evals/cases")])
    for i, step in enumerate(steps[: holds + broke + old]):
        bad = holds <= i < holds + broke
        step.update(cases=1, checked_at=WALK_DAY, checked_hash=kept["on"][step["id"]], checked_files=kept["files"], source="evals++",
                    latest={"run_id": "20261227T090000-made-up", "build": "made-up", "passed_both": 0 if bad else 1, "failed_both": 1 if bad else 0, "flipped": 0})
    put(folder / "evals/canvas.json", json.dumps(canvas, indent=1) + "\n")
    for step in steps[holds + broke : holds + broke + old]:
        put(folder / step["made_of"][0], f"Made up. What {step['name']} is made of.\nChanged after its check.\n")
    return folder


def bar_section(out: list[str]) -> None:
    """The colour rule at the bar, on exact figures, and the bar for one node."""
    out += ["", f"--- the colour rule, on made-up agents built to an exact figure. BAR = {T.BAR} in proto_cov.py: one constant.",
            "    Each result: one case that passed both repeats, bound by the hashes of its made-up run."]
    for name, nodes, holds, broke, old, want in (
            ("bar-79", 24, 19, 0, 0, ("79%", "neutral")), ("bar-80", 25, 20, 0, 0, ("80%", "green")), ("bar-100", 25, 25, 0, 0, ("100%", "green")),
            ("bar-broke-96", 25, 24, 1, 0, ("96%", "red")), ("bar-broke-4", 25, 1, 1, 0, ("4%", "red")),
            ("bar-out-of-date", 25, 24, 0, 1, ("out of date", "amber")), ("bar-day-one", 25, 0, 0, 0, ("not tested yet", "grey"))):
        folder = bar_repo(name, nodes, holds, broke, old)
        code, text = cov(f"work/bar/{name}", "--write")
        said, colour, _alt = badge_says(folder / T.BADGE)
        ok(code == 0 and (said, colour) == want and (colour != "amber" or not re.search(r"\d", said)),
           f"work/bar/{name}: {holds} of {nodes} nodes hold, {broke} broke, {old} out of date: the badge says '{said}' in {colour}"
           + {"neutral": ". Below the bar, a neutral colour with the percentage", "green": f". At or above {T.BAR}% with nothing broken: green",
              "red": ". A broken node is red at any figure", "amber": ". Out of date shows no number", "grey": ". Day one"}[colour])
        out += [f"$ python3 -I proto_cov.py work/bar/{name} --write | head -1", text.splitlines()[0],
                f"the badge: [ {T.LABEL} | {said} ] in {colour}    the README's alt text: {readme_alt(folder)}"]
    block_, figure_ = T.NEUTRAL
    code_ = (HERE / "proto_cov.py").read_text(encoding="utf-8")
    ok((block_, figure_) == ("#1a447a", "#ffffff") and code_.count(block_) == 1 and T.PAL["neutral"] == (block_, block_) and T.PAL["neutral-t"] == (figure_, figure_)
       and block_ not in [v[0] for k, v in T.PAL.items() if not k.startswith("neutral")] and contrast(figure_, block_) >= 4.5,
       f"the neutral below the bar is one constant, NEUTRAL: a deep blue block ({block_}) with a white figure ({figure_}), the bar test's choice. "
       f"It is no state's colour, the same on a light page and a dark one, and the figure reads at {contrast(figure_, block_):.1f} to 1 on it (AA needs 4.5)")
    # the bar for one node
    out += ["", f"--- the bar for one node: {T.CASES} case that passes both repeats (CASES = {T.CASES}, REPEATS = {T.REPEATS}). No deep bar by default.",
            f"    A repo raises it in its own config file, {T.CONFIG}. It cannot lower it."]
    good = read(RUN / "work/refund-bot-good")
    few = sorted(n["name"] for n in good["units"][0]["nodes"] if n["state"] == "holds" and n["check"]["cases"] < 3)
    ok(T.CASES == 1 and T.REPEATS == 2 and few == ["add_note", "fraud_screen"] and "thin" not in (RUN / "work/refund-bot-good" / T.MAPFILE).read_text(encoding="utf-8"),
       f"work/refund-bot-good: by default a node holds on one case that passed both repeats: {' and '.join(few)} hold on 1 and 2 cases, and no face calls a node thin")
    raised = copy_of(RUN / "work/refund-bot-good", RUN / "work/bar/refund-bot-bar-3")
    put(raised / T.CONFIG, '{"cases": 3}\n')
    code, text = cov("work/bar/refund-bot-bar-3", "--write")
    doc = read(raised)
    under = sorted(n["name"] for n in doc["units"][0]["nodes"] if "under this repo's bar" in n["reason"])
    mapped = (raised / T.MAPFILE).read_text(encoding="utf-8").splitlines()
    ok(code == 0 and under == few and doc["count"]["holds"] == good["count"]["holds"] - 2 and "raises the bar" in text and T.CONFIG not in T.listing(raised)["files"],
       f"work/bar/refund-bot-bar-3: with {T.CONFIG} set to 3 cases, {' and '.join(under)} no longer hold: {T.figure(good['count'])} becomes {T.figure(doc['count'])}, "
       "and the run names the config file. The config file is not a node")
    out += [f"$ python3 -I proto_cov.py work/refund-bot-good | head -1", cov("work/refund-bot-good")[1].splitlines()[0],
            f"$ echo '{{\"cases\": 3}}' > work/bar/refund-bot-bar-3/{T.CONFIG} && python3 -I proto_cov.py work/bar/refund-bot-bar-3 --write",
            text.splitlines()[0], *notes(text, "raises the bar")[:1],
            f"$ grep -B1 'under this repo' work/bar/refund-bot-bar-3/{T.MAPFILE}",
            *[line for i, line in enumerate(mapped) if "under this repo" in line or i + 1 < len(mapped) and "under this repo" in mapped[i + 1]][:6]]
    low = copy_of(RUN / "work/refund-bot-good", RUN / "work/bar/refund-bot-bar-0")
    put(low / T.CONFIG, '{"cases": 0}\n')
    code, text = cov("work/bar/refund-bot-bar-0")
    ok(code == 2 and "cannot lower" in text, "work/bar/refund-bot-bar-0: a config that sets 0 cases stops the run with one plain line: a repo can raise the bar, not lower it")
    out += [f"$ echo '{{\"cases\": 0}}' > work/bar/refund-bot-bar-0/{T.CONFIG} && python3 -I proto_cov.py work/bar/refund-bot-bar-0", *text.splitlines()[:2], f"[exit {code}]"]


# ---------------------------------------------------------------- skill mode, on the one module
SK = HERE / "skill-fixtures"
STAMPS = ("2026-12-21T10-02-11-482Z", "2026-12-23T15-40-05-117Z", "2026-12-24T09-12-48-903Z")
ALL_CASES = ("fill-a-simple-form", "ignores-a-word-doc", "names-the-count-script", "count-what-was-filled")


def plug_at(dest: Path, skill_md: str | None, cases: tuple[str, ...], stamp: str | None, record: bool = True) -> Path:
    """The made-up plug-in as it stands at a step. When a made-up run is placed, the record it
    kept is made first, on the plug-in as it stands when that run starts: what --hashes prints,
    saved beside the results as the runner would save it."""
    plug = copy_of(SK / "pdf-filler", dest / "pdf-filler")
    if skill_md:
        put(plug / "skills/pdf-filler/SKILL.md", (SK / "changes" / skill_md).read_bytes())
    for case in cases:
        copy_of(SK / "evals" / case, plug / "evals" / case)
    if stamp:
        kept = cov(str(plug), "--hashes", str(plug / "evals"))[1]
        copy_of(SK / "results" / stamp, plug / "evals/results" / stamp)
        if record:
            put(plug / "evals/results" / stamp / T.RECORD, kept + "\n")
    return plug


def skill_mode(out: list[str]) -> None:
    """Round 6's skill mode walk, on the one module: the plug-in goes from day one to a real
    percentage by reading the results of `claude plugin eval` into the nodes the one reader found."""
    base = RUN / "work/skill-mode"
    rel = lambda plug: os.path.relpath(plug, RUN)
    steps = [("1", "no evals", None, (), None), ("2", "cases written, no results", None, ALL_CASES, None),
             ("3", "results read in", None, ALL_CASES, STAMPS[0]), ("4", "the description widened, run again: one node broke", "step-4-SKILL.md", ALL_CASES, STAMPS[1]),
             ("5", "the description narrowed, run again: fixed", "step-5-SKILL.md", ALL_CASES, STAMPS[2])]
    seen = {}
    out += ["", "--- the walk: the made-up pdf-filler plug-in, from day one to a real percentage. No eval ran and no model was called: every result is typed."]
    for num, what, skill_md, cases, stamp in steps:
        plug = plug_at(base / f"step-{num}", skill_md, cases, stamp)
        args = [f"--read={plug / 'evals/results' / stamp}", "--write"] if stamp else ["--write"]
        code, text = cov(rel(plug), *args)
        doc = read(plug)  # with the results read in and written, the data file carries them
        seen[num] = (doc["count"], badge_says(plug / T.BADGE)[:2], code)
        shown_ = f"--read={rel(plug)}/evals/results/{stamp} --write" if stamp else "--write"
        out += [f"Step {num}. {what}", f"$ python3 -I proto_cov.py {rel(plug)} {shown_}", *text.splitlines()[:2],
                *[line for line in text.splitlines() if "✗ BROKE" in line or "did not pass every run" in line][:2], *notes(text, "plug-in eval results")[:1],
                f"the badge: [ {T.LABEL} | {seen[num][1][0]} ] in {seen[num][1][1]}", ""]
    figs = [seen[n][1] for n in "12345"]
    ok(figs == [("not tested yet", "grey"), ("not tested yet", "grey"), ("75%", "neutral"), ("66%", "red"), ("75%", "neutral")] and seen["4"][0]["broke"] == 1,
       "work/skill-mode: the walk's five steps read 'not tested yet', 'not tested yet', 75%, 66% in red with one broken node, 75%. "
       "75% is below the bar, so it is drawn in the neutral colour")
    code_text = (HERE / "proto_cov.py").read_text(encoding="utf-8")
    glue = code_text.split("def plugin_eval(")[1].split("\n# ----")[0]
    ok("read_skill" not in glue and "tmap" not in code_text and 'unit["nodes"]' in glue, "one node reader: skill mode is a function of proto_cov.py and marks the nodes read_skill() found. Round 5's tmap.py is not imported anywhere in this folder")
    # a case that only names a node does not move the figure
    rows = {}
    for key, cases in (("A", ALL_CASES[:2]), ("B", ALL_CASES[:3]), ("C", ALL_CASES[:2] + ALL_CASES[3:])):
        plug = plug_at(base / f"names-{key}", None, cases, STAMPS[0])
        code, text = cov(rel(plug), f"--read={plug / 'evals/results' / STAMPS[0]}")
        rows[key] = (text.splitlines()[0].split(f"{T.LABEL} ")[1], [line.strip() for line in notes(text, "named, not reached")])
    ok(rows["A"][0] == rows["B"][0] == f"58% · 7 of 12 nodes hold · green from {T.BAR}%" and rows["C"][0].startswith("75% · 9 of 12 nodes hold") and rows["B"][1],
       "work/skill-mode: a case that only names a node does not move the figure. A: 58%. B, A plus a case that names count_filled.py three ways: 58%. "
       "C, A plus a case that watched the call: 75%")
    out += ["--- a case that only names a node does not move the figure",
            f"  A. two real cases: {rows['A'][0]}", f"  B. A + names-the-count-script: {rows['B'][0]}", *[f"     {line}" for line in rows["B"][1][:2]],
            f"  C. A + count-what-was-filled, which watched the call: {rows['C'][0]}", ""]
    # a grader added after the run, a run that kept no hashes, and a skill changed after the run
    plug = plug_at(base / "grader-added", None, ALL_CASES, STAMPS[0])
    put(plug / "evals/fill-a-simple-form/graders/added-later.md", "---\ntype: file_exists\npath: notes.txt\n---\n")
    code, text = cov(rel(plug), f"--read={plug / 'evals/results' / STAMPS[0]}")
    ok("fill-a-simple-form: not counted" in text and "graders/added-later.md" in text and "75%" not in text.splitlines()[0],
       f"work/skill-mode/grader-added: a grader file added to a case after its run makes that case not count ({text.splitlines()[0].split(T.LABEL + ' ')[1]})")
    out += ["--- a grader file added to a case after its run", f"$ python3 -I proto_cov.py {rel(plug)} --read=...", text.splitlines()[0],
            *notes(text, "not counted")[:2], ""]
    plug = plug_at(base / "no-record", None, ALL_CASES, STAMPS[0], record=False)
    code, text = cov(rel(plug), f"--read={plug / 'evals/results' / STAMPS[0]}")
    ok("0% · 0 of 12 nodes hold" in text.splitlines()[0] and "kept no hashes" in text,
       "work/skill-mode/no-record: results whose run kept no hashes mark nothing. This is every real `claude plugin eval` result today: the results file names no content")
    out += [f"--- a run that kept no hashes: the results folder has no {T.RECORD}", f"$ python3 -I proto_cov.py {rel(plug)} --read=...", text.splitlines()[0],
            *notes(text, "kept no hashes")[:1], ""]
    plug = plug_at(base / "skill-changed-after", None, ALL_CASES, STAMPS[0])
    put(plug / "skills/pdf-filler/SKILL.md", (SK / "changes/step-4-SKILL.md").read_bytes())
    code, text = cov(rel(plug), f"--read={plug / 'evals/results' / STAMPS[0]}")
    doc = T.build(plug, str(plug / "evals/results" / STAMPS[0]))[0]
    ok(T.tone(doc["count"]) == "old" and "out of date" in text.splitlines()[0],
       "work/skill-mode/skill-changed-after: round 6's expected fail is closed. The description is widened after the run and the old results are read in: "
       "out of date, where round 6 read 75% in green")
    out += ["--- round 6's expected fail, closed: the description is widened after the run, and the results from before are read in",
            f"$ python3 -I proto_cov.py {rel(plug)} --read=...", text.splitlines()[0], *pick(text, "◐ out of date").splitlines()[:2], ""]
    # read once, kept in the data file: a clone without the ignored results folder gives the same map
    src = base / "step-3/pdf-filler"
    clone_ = RUN / "work/skill-mode/clone-without-results/pdf-filler"
    for path in sorted(src.rglob("*")):
        if path.is_file() and "evals/results" not in path.relative_to(src).as_posix():
            put(clone_ / path.relative_to(src), path.read_bytes())
    code, text = cov(rel(clone_), "--check")
    ok(code == 0 and "75%" in text, "work/skill-mode/clone-without-results: the plug-in docs say to keep results/ out of git. A copy without that folder passes --check at 75%: "
       f"the results read in live in {T.RESULTS}, with the hashes their run kept")
    put(clone_ / "skills/pdf-filler/scripts/fill_form.py", (clone_ / "skills/pdf-filler/scripts/fill_form.py").read_text(encoding="utf-8") + "\n# changed in the clone\n")
    code2, text2 = cov(rel(clone_))
    bare = RUN / "work/skill-mode/clone-without-results-or-data/pdf-filler"
    for path in sorted(clone_.rglob("*")):
        if path.is_file() and path.relative_to(clone_).as_posix() != T.RESULTS:
            put(bare / path.relative_to(clone_), path.read_bytes())
    code3, text3 = cov(rel(bare))
    ok("out of date" in text2.splitlines()[0] and "0% · 0 of 12 nodes hold" in text3.splitlines()[0],
       "work/skill-mode/clone-without-results: a script changed in that copy reads out of date at once. With the data file left out too, nothing holds: "
       "leaving a file out can lower the figure and can never raise it")
    out += ["--- read in once, kept in the data file. A copy of step 3 without evals/results/, as a clone would be:",
            f"$ python3 -I proto_cov.py {rel(clone_)} --check", text.splitlines()[0], f"[exit {code}]",
            f"$ echo '# changed in the clone' >> .../scripts/fill_form.py && python3 -I proto_cov.py {rel(clone_)} | head -1", text2.splitlines()[0],
            f"$ (the same copy, with {T.RESULTS} left out too) python3 -I proto_cov.py {rel(bare)} | head -1", text3.splitlines()[0], ""]
    # the reach rules, against graders that look like reach and are not
    allowed = ("Bash(python3 scripts/fill_form.py:*), Bash(python3 scripts/list_fields.py:*), Bash(python3 scripts/count_filled.py:*), Read, WebFetch")
    ctx = {"skill": "pdf-filler", "allowed": allowed, "undeclared": ["scripts/flatten.py"],
           "scripts": ["scripts/list_fields.py", "scripts/fill_form.py", "scripts/count_filled.py", "scripts/flatten.py"]}
    trig = {"id": "trigger:on-request", "kind": "trigger", "name": "on request"}
    fill = {"id": "script:fill_form.py", "kind": "script", "name": "fill_form.py", "path": "scripts/fill_form.py"}
    shell = {"id": "reach:shell", "kind": "reach", "name": "shell"}
    run_fill = r'python3 [^"]*scripts/fill_form\.py'
    rules = [
        ("a Skill pattern without its closing quote does not pin the trigger", trig, {"type": "tool_used", "tool": "Skill", "input_match": "pdf-filler"}, []),
        ("the documented Skill pattern pins the trigger", trig, {"type": "tool_used", "tool": "Skill", "input_match": r'"skill"\s*:\s*"(?:[\w-]+:)?pdf-filler"'}, ["load"]),
        ("a Bash grader with no pattern reaches no script", fill, {"type": "tool_used", "tool": "Bash"}, []),
        ("a pattern on the bare file name also matches cat: no reach", fill, {"type": "tool_used", "tool": "Bash", "input_match": r"fill_form\.py"}, []),
        ("a pattern over two scripts pins neither", fill, {"type": "tool_used", "tool": "Bash", "input_match": r'python3 [^"]*scripts/(fill_form|list_fields)\.py'}, []),
        ("min: 0 with no max observes nothing", fill, {"type": "tool_used", "tool": "Bash", "input_match": run_fill, "min": 0}, []),
        ("a pattern Python cannot read reaches nothing", fill, {"type": "tool_used", "tool": "Bash", "input_match": r"python3 \p{L}+ scripts/fill_form\.py"}, []),
        ("a bound that lets curl through is no bound", shell, {"type": "tool_used", "tool": "Bash", "input_match": "rm -rf", "max": 0}, []),
        ("a bound that would stop a declared call is no bound", shell, {"type": "tool_used", "tool": "Bash", "input_match": '"command"', "max": 0}, []),
        ("the fixture's bound is a bound", shell, {"type": "tool_used", "tool": "Bash", "max": 0, "input_match":
         r'"command"\s*:\s*"(?!python3 [^"]*scripts/(?:fill_form|list_fields|count_filled)\.py)'}, ["bound"]),
    ]
    got = [(label, sorted(role for role, _how in T.roles({"name": "probe", **g}, node, ctx)) == sorted(want)) for label, node, g, want in rules]
    ok(all(held for _label, held in got), f"skill mode: the {len(got)} reach rules of round 6 hold against graders that look like reach and are not")
    out += ["--- the reach rules, against graders that look like reach and are not", *[f"  {'holds' if held else 'FAILS'}: {label}" for label, held in got]]
    # yellow 9: where a run keeps its grader results is assumed. With another shape, nothing counts
    plug = plug_at(base / "other-shape", None, ALL_CASES, STAMPS[0])
    path = plug / "evals/results" / STAMPS[0] / "aggregate-result.json"
    put(path, path.read_text(encoding="utf-8").replace('"graders": [', '"graderResults": ['))
    code, text = cov(rel(plug), f"--read={plug / 'evals/results' / STAMPS[0]}")
    ok("0% · 0 of 12 nodes hold" in text.splitlines()[0] and "no grader results this reader can find" in text,
       "work/skill-mode/other-shape: where a run keeps its grader results is assumed, not confirmed on a real file. With the list under another name, "
       "no case counts and the run says so: the reader fails closed")
    out += ["", "--- the assumption that is still not confirmed: where a real run keeps its grader results. With the list under another name:",
            f"$ python3 -I proto_cov.py {rel(plug)} --read=...", text.splitlines()[0], *notes(text, "no grader results")[:1]]


# ---------------------------------------------------------------- snapshots
PAGE = """<!doctype html><html><head><meta charset="utf-8"><style>
:root {{ --bg:#ffffff; --ink:#1f2328; --soft:#59636e; --line:#d1d9e0; }}
@media (prefers-color-scheme: dark) {{ :root {{ --bg:#0d1117; --ink:#f0f6fc; --soft:#9198a1; --line:#3d444d; }} }}
body {{ margin:0; background:var(--bg); color:var(--ink); font:16px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Helvetica,Arial,sans-serif; }}
#shot {{ padding:24px; width:880px; background:var(--bg); }}
.frame {{ border:1px solid var(--line); border-radius:6px; }}
.tab {{ padding:10px 16px; border-bottom:1px solid var(--line); font-weight:600; font-size:14px; }}
.doc {{ padding:8px 32px 24px; }} h1 {{ font-size:30px; border-bottom:1px solid var(--line); padding-bottom:8px; margin:16px 0; }}
h2 {{ font-size:22px; border-bottom:1px solid var(--line); padding-bottom:6px; margin:24px 0 12px; }} p {{ margin:0 0 14px; }}
img {{ max-width:100%; vertical-align:middle; }} summary {{ cursor:pointer; margin-bottom:12px; }} a {{ color:inherit; }}
sub {{ font-size:12px; }} .cap {{ color:var(--soft); font-size:12px; margin:12px 0 0; }}
</style></head><body><div id="shot"><div class="frame"><div class="tab">{name}</div><div class="doc">{body}</div></div>
<p class="cap">Local render of a mock page. Made-up data: {what}. Not a code host's own drawing.</p></div></body></html>
"""


def page(folder: Path, what: str, opened: bool = False) -> str:
    """A mock README page from the README the tool wrote: its prose, and the block's own lines."""
    rel = next(r for r in ("README.md", "README.markdown", "docs/README.md") if (folder / r).is_file())
    text = (folder / rel).read_text(encoding="utf-8")
    at = (folder / rel).parent
    out = []
    for part in re.split(r"\n\n+", text.strip()):
        part = part.replace(T.BEGIN, "").replace(T.END, "").strip()
        link = re.match(r"\[!\[([^\]]*)\]\(([^)]*)\)\]\(([^)]*)\)(?:<br>\n<sub>(.*)</sub>)?$", part)
        image = re.match(r"!\[([^\]]*)\]\(([^)]*)\)$", part)
        src = lambda p: os.path.relpath(at / p, RUN / "pages")
        if not part or part == "not drawn yet":
            continue
        if link and "example.invalid" not in link.group(2):
            under = f"<br><sub>{html.escape(link.group(4))}</sub>" if link.group(4) else ""
            out.append(f'<p><a href="#"><img alt="{html.escape(link.group(1))}" src="{src(link.group(2))}"></a>{under}</p>')
        elif image:
            out.append(f'<p><img alt="{html.escape(image.group(1))}" src="{src(image.group(2))}"></p>')
        elif part.startswith("<sub>"):
            out.append(f"<p>{part}</p>")
        elif part.startswith("<details>"):
            out.append(f"<details{' open' if opened else ''}><summary>{html.escape(re.search('<summary>(.*)</summary>', part).group(1))}</summary>")
        elif part.startswith("As text:"):
            out.append(f"<p>As text: <a href=\"#\">{T.MAPFILE}</a>.</p></details>")
        elif part.startswith("#"):
            tag = "h1" if part.startswith("# ") else "h2"
            out.append(f"<{tag}>{html.escape(part.lstrip('# '))}</{tag}>")
        elif part.startswith(("[![", "```", "|")):
            out.append(f'<p style="color:var(--soft);font-size:13px">[{len(part.splitlines())} lines of the repo\'s own badges, code or table, not drawn here]</p>')
        else:
            out.append(f"<p>{html.escape(part)}</p>")
    return PAGE.format(name=rel, body="".join(out), what=what)


def snapshots(jobs: list[tuple[str, Path, str, bool]]) -> int:
    from playwright.sync_api import sync_playwright  # only here: the rest is standard library
    made = 0
    (PAGES / "snapshots").mkdir(exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for scheme in ("light", "dark"):
            tab = browser.new_page(viewport={"width": 940, "height": 700}, device_scale_factor=2, color_scheme=scheme)
            tab.route("**/*", lambda route: route.continue_() if route.request.url.startswith("file:") else route.abort())
            for name, folder, what, opened in jobs:
                if scheme == "dark" and (opened or name.startswith(("rewalk", "more-"))):
                    continue
                put(RUN / "pages" / f"{name}.html", page(folder, what, opened))
                tab.goto((RUN / "pages" / f"{name}.html").as_uri())
                tab.locator("#shot").screenshot(path=str(PAGES / "snapshots" / f"{name}-{scheme}.png"))
                made += 1
        browser.close()
    return made


# ---------------------------------------------------------------- REWALK.md
P3 = {"Table 1, pdf-filler": "fixed", "Table 1, refund-bot": "better", "Table 1, changelog-tone": "better", "Table 2, any edit": "fixed",
      "Table 2, add a script": "fixed", "Table 2, add a tool": "fixed", "Table 2, delete a test": "better", "Table 2, rename README": "fixed",
      "Table 2, merge and rebase": "fixed", "Table 2, CI --check": "fixed", "Table 2, the tool inside the repo": "fixed"}  # prototype 3's own verdicts
RANK = {"fixed": 2, "better": 1, "still broken": 0}


def rewalk_md() -> tuple[str, dict[str, int]]:
    """Every row of the review's two tables, with a verdict and the output that shows it. A
    verdict stands only if the check behind it holds on this run."""
    out = lambda key: S[key][1]
    rows: list[tuple[str, str, str, list[str]]] = []  # table and row, verdict, one line, the evidence

    def row(name: str, verdict: str, holds: object, line: str, *evidence: list[str]) -> None:
        if not ok(holds, f"rewalk, {name}: '{verdict}' is backed by this run's output"):
            verdict = "still broken"
        rows.append((name, verdict, line, [x for block in evidence for x in ["```text", *block, "```", ""]]))

    t_first = {k: S[f"{k}.first"][2] for k in "prc"}
    row("Table 1, pdf-filler", "fixed",
        "__pycache__" in out("p.pytest") and "__pycache__" not in out("p.first") and "0 of 9 nodes hold" in out("p.first") and "check exit 0" in out("p.ci1"),
        f"Was: wrong on day one. Ignored pytest caches became 3 \"cannot read\" parts and CI went red, calling them \"made-up\". Version 2: fixed. "
        f"Prototype 3: fixed. Now: the same, {t_first['p']:.2f} s. The caches are on disk and are not read; a fresh CI clone is green. 3 steps: look, write, commit. "
        + ("The caches here are pytest's own." if HAS_PYTEST else "pytest is not on PATH in this run, so the caches are the stand-in's: `python3 -m compileall`, as the reviewer used."),
        shown("p.pytest"), shown("p.first", head=17), shown("p.first", "ignored paths", cmd=False), shown("p.ci1", head=3))
    row("Table 1, refund-bot", "better",
        S["r.first"][1].startswith("agent, no canvas") and "0% · 0 of 6 nodes hold" in out("r.first") and T.FIRST in out("r.first") and "prompt SYSTEM" in out("r.first")
        and "exit 0" in out("r.first") and "marks no node" in out("r.first"),
        f"Was: no map, exit 2. Version 2: better, the 5 tools from a read of the code. Now: {t_first['r']:.2f} s, exit 0, and 6 nodes: the 5 tools and the system prompt, "
        "which the code states as SYSTEM. Each is found in code, not checked. The JUnit report still marks nothing, and the run says why. "
        "New with the ruling on day one: the first-run conversation says 0% and offers the fix in the next line. "
        "Not fixed: no reply and no hand-off, and a full map still needs the engine.",
        shown("r.first", head=19), shown("r.first", "junit", "run the agent", cmd=False))
    row("Table 1, changelog-tone", "better",
        "0 of 2 nodes hold" in out("c.first") and "exit 0" in out("c.first") and "README.md | 14" in out("c.write"),
        f"Was: right, and 52 lines added to the README. Version 2: 13 lines. Now: {t_first['c']:.2f} s, right, 3 steps, 14 lines added: the block's 13 and a blank. "
        "The one line more is the line under the badge that says what is counted. It draws 2 nodes: prose sections are one node.",
        shown("c.first", head=8), shown("c.write"))

    gen = lambda key: sum(1 for line in out(key).splitlines() if re.match(r" evals/", line))  # generated files a step changed
    row("Table 2, any edit", "fixed",
        gen("p.a") == 0 and gen("c.a") == 0 and out("p.a").count("✓") == 1 and "prompt:SYSTEM" in out("r.a.diff") and "changed in content with no check" in out("r.a.diff")
        and "a detail changed" in out("r.a") and "◐ out of date" in out("r.prompt.edit") and "check exit 1" in out("r.prompt.edit")
        and "out of date: 0" in out("r.prompt.edit"),
        "pdf-filler and changelog-tone: as version 2. A reworded instruction that no check covers changes 0 generated files and --check stays green. "
        "refund-bot, was: a prompt change drew nothing, because the prompt was not a node. Now: fixed, three ways. The prompt is a node, with where it is and its length, "
        "so this edit redraws the map (the length changed) and --check asks for it. `--diff` of the two checkouts names the node as changed with no check on it. "
        "And once a check covers the prompt, a changed prompt reads out of date at once, with nothing rerun: the badge loses its number and --check exits 1. "
        "What is left: an edit of the same length, on a prompt no check covers, changes no file. That is the rule that keeps a skill's reworded instruction quiet. "
        "Changed from prototype 3: the check on the prompt is bound by its made-up run (the hashes --hashes printed when it started), not by the first write.",
        shown("p.a"), shown("c.a", "✓", "nothing to write", "SKILL.md |"), shown("r.a"), shown("r.a.diff"), shown("r.prompt"), shown("r.prompt.edit"))
    row("Table 2, add a script", "fixed",
        "bundled:scripts/flatten.py" in out("p.b") and "script:check_tone.sh" in out("c.b") and "script:scripts/backfill_notes.py" in out("r.b")
        and "is in the files, not in the results" in out("r.b") and "it uses add_note" in out("r.b"),
        "pdf-filler and changelog-tone: shown, as before. refund-bot, was: invisible, and still broken in version 2. Now: fixed. scripts/backfill_notes.py is a node the moment it "
        "is added: --check goes red and names it as new since the map, and the map says what a plain read can say, that it uses add_note and that whether the agent can run it "
        "is not known. Rule: code under scripts/ or bin/, or with a #! first line.",
        shown("p.b", head=5), shown("c.b", head=6), shown("r.b"))
    row("Table 2, add a tool", "fixed",
        "declared in allowed-tools" in out("p.c") and "tool:cancel_order · cannot be undone" in out("r.c") and "1 new and not checked" in out("r.c") and "declared in allowed-tools" in out("c.c") and "looked for, not found: network, files outside" in out("c.c"),
        "As version 2. pdf-filler: WebFetch draws network, and says how it is known: declared, not found in its files. refund-bot: cancel_order is drawn, marked \"cannot be undone\" "
        "from its own docstring, and --diff lists it as new. changelog-tone: `allowed-tools: Read, Edit` makes files a node.",
        shown("p.c", "reach:network", "network ·", "not found in its files", "(WebFetch)"), shown("r.c", "tool:cancel_order", f"### {T.LABEL}", "new and not checked", "10 passed"),
        shown("c.c", "reach:files", "files ·", "not found in its files", "(Edit, Read)", "looked for"))
    row("Table 2, delete a test", "better",
        "bundled:tests/test_fill_form.py" in out("p.d") and gen("r.d") == 0 and "nodes found" in out("r.d") and gen("c.d") == 0,
        "As version 2. pdf-filler: a test file is code that nothing names, so it is a node, and deleting it removes one; the words are \"gone since the map, or made up\". "
        "refund-bot: nothing moves, because no unit test ever marked a node. changelog-tone: it has no test; deleting its example changes 0 generated files.",
        shown("p.d", head=4), shown("r.d", "passed", "✓", "nothing to write", "junit.xml |", "test_tools.py |"), shown("c.d", "✓", "nothing to write", "before-after"))
    row("Table 2, rename README", "fixed",
        out("p.e").count("nothing to write") >= 5 and "✓" in out("p.e").split("three more writes")[1] and "../evals/cov.svg" in out("r.e") and "nodes found" in out("r.e").splitlines()[-1]
        and gen("c.e") == 0 and "✓" in out("c.e") and "✓" in out("c.e2"),
        "As version 2. `readme.md` is found under any case and settles. `docs/README.md`: --check goes red and says the block's pictures are not at that path; a write repoints "
        "the block to ../evals/. `README.markdown`: found. New: one line of the block now changes, and only when the figure or the count does: the badge's alt text, "
        "which holds the count. A run that changes no count leaves the README byte for byte as it was (three more writes: nothing to write).",
        shown("p.e"), shown("r.e"), shown("c.e", "✓", "nothing to write", "README"))
    row("Table 2, merge and rebase", "fixed",
        "files in conflict: 0" in out("p.merge") and out("p.rebase").rstrip().endswith("files in conflict:\nSKILL.md") and "write exit 2" in out("p.rebase.refuse")
        and "check exit 1" in out("p.rebase.refuse") and "conflict markers left: 0" in out("p.clash"),
        "As version 2, and it had to survive the hash: a result's hash is written only with the result, so with no checks no file holds one. The merge of two unrelated branches "
        "has 0 conflicts. The rebase has 0 in generated files and 1 real one, in SKILL.md; the write refuses to draw over it (exit 2) and --check fails (exit 1). "
        "Where two branches each add a node the generated files do conflict, which cannot be avoided: one write redraws them, the README's alt text among them.",
        shown("p.merge.setup", "nothing to write", "|"), shown("p.merge"), shown("p.rebase"), shown("p.rebase.refuse"), shown("p.rebase.done", cmd=False), shown("p.clash"))
    row("Table 2, CI --check", "fixed",
        "check exit 0" in out("p.ci1") and "check exit 0" in out("p.ci2") and "check exit 0" in out("r.ci1") and "check exit 0" in out("r.ci2")
        and out("r.report").count("✓") == 2 and "check exit 0" in out("c.ci"),
        "As version 2. Green on day one and at the end, in fresh clones. With the JUnit report committed and then rewritten by a new test run, still green: a JUnit report is not "
        "evidence. Changed by the ruling of 29 Dec: out of date is by hash only, so no day turns CI red. A changed file does, at once. "
        + ("" if HAS_PYTEST else "pytest is not on PATH in this run: the JUnit report is the stand-in's, which lists the tests as not run."),
        shown("p.ci1", head=3), shown("r.ci1"), shown("r.report"), shown("p.ci2", "✓", "check exit"), shown("c.ci", "✓", "check exit"))
    row("Table 2, the tool inside the repo", "fixed",
        "proto_cov.py is this tool: not part of the map" in out("c.vendored") and "nodes found" in out("c.vendored") and "check exit 0" in out("c.vendored"),
        "As version 2. A copy of the tool, byte for byte, is not part of the map. A copy that differs is read as any other file. "
        "Prototype 3's caution is gone: the file is proto_cov.py now, a name Python's code coverage package does not own.",
        shown("c.vendored"))

    more = []
    tidy_ok = all("✓" in out(f"p.tidy{n}") and "nothing to write" in out(f"p.tidy{n}") and "badge shown 1 time(s)" in out(f"p.tidy{n}") for n in "1234")
    ok(tidy_ok, "rewalk, tidying: the four tidies each pass --check, a write changes nothing, and the badge is shown once")
    ok("check exit 0" in out("p.typo"), "rewalk: a one-word typo fix outside the block passes --check")
    ok("write exit 2" in out("p.tidy5") and "table row" in out("p.tidy5"), "rewalk: markers inside a table row stop the write with one plain line")
    ok(out("p.tidy6").count("badge shown 1 time(s)") == 1 and "wrote: README.md" in out("p.tidy6"), "rewalk: a badge shown twice is cut to one by a write")
    ok("✓" in out("p.noblock") and "not put back" in out("p.noblock") and "nothing to write" in out("p.noblock"),
       "rewalk: a block the maintainer took out of the README is not put back by a later write, and --check stays green")
    ok("leftovers: 0" in out("p.leave"), "rewalk: leaving takes one git rm and one edit that cuts the block, and leaves nothing of the tool behind")
    more += ["## Beside the tables: the review's other findings", "",
             "**Tidying the README.** As version 2: all pass `--check`, a write changes nothing, and the badge is shown once. When the badge is moved up into the badge row, "
             "the line that says what is counted stays in the block.", "",
             "```text", *shown("p.tidy1"), "", *shown("p.tidy2", cmd=False), "", *shown("p.tidy3", cmd=False), "", *shown("p.tidy4", cmd=False), "", *shown("p.typo"), "```", "",
             "**Two the review named and did not run.** Markers inside a table row: the write stops with one line saying what to do. A badge left in two places: a write cuts it to one.", "",
             "```text", *shown("p.tidy5"), "", *shown("p.tidy6"), "```", "",
             "**A block taken out on purpose.** The tool adds its block once, with the first results. If the maintainer deletes it, a later write leaves the README alone.", "",
             "```text", *shown("p.noblock"), "```", "",
             "**Leaving.** One edit that cuts the block (here `rewalk/ed.py cut`, in Python) and one `git rm`: 5 files and the block.", "",
             "```text", *shown("p.leave"), "", *shown("r.leave"), "", *shown("c.leave"), "```", "",
             "**The stand-in canvas.** With one added, older than the new tool, the figure does not flatter: nothing holds, and the tool, the prompt and the script the canvas "
             "leaves out are still drawn.", "",
             "```text", *shown("r.canvas"), "```", ""]
    counts = {v: sum(r[1] == v for r in rows) for v in ("fixed", "better", "still broken")}
    worse = [name for name, verdict, _line, _ev in rows if RANK[verdict] < RANK[P3[name]]]
    ok(len(rows) == 11 and not worse, f"rewalk: all {len(rows)} rows walked, and none is worse than prototype 3" + ("" if not worse else f" (worse: {', '.join(worse)})"))
    text = ["# Rewalk: the maintainer's two tables, walked a fourth time, with prototype 4 (proto_cov.py)", "",
            "The walker is a model, not a person. The three made-up repos are copies of the review's, in `rewalk/repos/`. Each run clones them, starts a branch at the "
            f"review's first commit and repeats its steps with this folder's `proto_cov.py`, run from outside the repos. This file is from run `runs/{RUN.name}/`. "
            "Every edit to a file is made in Python: no sed. "
            "Every command and all of its output: `rewalk/LOG.txt`. No remote anywhere, nothing pushed. Times are wall time of the tool.", "",
            f"**{len(rows)} rows: {counts['fixed']} fixed, {counts['better']} better, {counts['still broken']} still broken.** Prototype 3 had 8, 3 and 0. "
            + ("No row is worse than prototype 3. " if not worse else f"WORSE than prototype 3: {', '.join(worse)}. ")
            + "A verdict below stands only because a check in `build.py` held on this run; `DEMO.txt` lists them.", "",
            ("pytest was on PATH in this run and ran the made-up repos' unit tests." if HAS_PYTEST else
             "pytest was NOT on PATH in this run. Its stand-in ran (`rewalk/tests.py`): compiled caches and a JUnit report that lists the tests as not run. No row needs more."), "",
            "| Row | Prototype 3 | Now |", "|---|---|---|", *[f"| {name} | {P3[name]} | {verdict} |" for name, verdict, _line, _ev in rows], ""]
    for name, verdict, line, evidence in rows:
        text += [f"## {name}: {verdict}", "", line, "", *evidence]
    return "\n".join(text + more), counts


# ---------------------------------------------------------------- the pages built from this run
cites: list[tuple[bool, str]] = []
# Search strings that hold a quote: named here, because an f-string cannot hold a backslash before Python 3.12.
N_ALT, N_SAYS = "in the README's alt text, in the first line of the map", "the badge's alt text says"
N_BAR = "the map's first line states the bar after the count"
C_NEUTRAL, C_CONFIG, C_STEM = 'NEUTRAL = ("#1a447a", "#ffffff")', 'CONFIG = f"evals/{STEM}.config.json"', 'STEM = "cov"'
C_LABEL, C_COMMAND = 'LABEL = "trustcov"', 'COMMAND = f"evals++ {LABEL}"'
# The two extra builds. A replay is one of them, so its own pages cite the line that says so.
WAY2 = "build 2 of 3, pytest hidden from PATH" if not REPLAY else "This is a replay"
WAY3 = "build 3 of 3, the public skills folder not there" if not REPLAY else "This is a replay"


def find(demo: list[str], needle: str) -> str:
    """A search string into DEMO.txt, with a record of whether this run's DEMO.txt holds it. The
    pages cite search strings, never line numbers: a line number is wrong after the next run."""
    cites.append((any(needle in line for line in demo), needle))
    return f"`{needle}`"


def in_code(needle: str) -> str:
    """A search string into proto_cov.py, checked the same way."""
    cites.append((needle in (HERE / "proto_cov.py").read_text(encoding="utf-8"), "proto_cov.py: " + needle))
    return f"`{needle}`"


def held(*needles: str) -> bool:
    """Every check of this run whose text holds one of the needles passed, and there is one."""
    return all(passed for passed, text in checks if any(n in text for n in needles)) and any(n in text for _p, text in checks for n in needles)


def checklist(demo: list[str], counts: dict[str, int]) -> str:
    """Each "done when" line of target T1, with a search string for the output that shows it. A
    mark is worked out from this run's checks, not typed."""
    f = lambda needle: find(demo, needle)
    rows = [
        ("One command prints the map. With `--write` it writes the badge, the map and the README block. `--check` recomputes.",
         "met" if held("the plain run writes nothing, --write writes") and held("--check exits 0 on an untouched run") else "not met",
         f"{f('--- pdf-filler-good:')} and the lines under it; every fixture day has the same check ({f('the plain run writes nothing, --write writes')}). "
         "It lives in this one file, not in the engine yet."),
        ("The 11 maintainer rows pass, with \"add a script\" fixed.",
         "met" if counts["fixed"] == 11 else "partly met" if not counts["still broken"] and held("rewalk, Table 2, add a script: 'fixed'") else "not met",
         f"`REWALK.md`, its first table: {counts['fixed']} fixed, {counts['better']} better, {counts['still broken']} still broken; {f('none is worse than prototype 3')}. "
         f"Partly, because {counts['better']} rows are better and not whole: an agent's reply and hand-offs still need the engine, "
         "the README block is one line longer than version 2's, and deleting a test file still removes a node, by rule."),
        ("`--check` catches your three kinds of tampering.",
         "met" if held("work/tamper-") else "not met",
         f"{f('--- a hidden node')}, {f('--- an edited figure')}, {f('--- changed node files')}, and new here {f('--- a badge edited by hand')}. Each exits 1 and names the node, the figure or the file."),
        ("Each open hole has a test marked as an expected fail.",
         "met" if len(holes) == 4 and not any(h[1] for h in holes) else "partly met",
         "; ".join(f("--- EXPECTED FAIL: " + name) for name, *_ in holes) + ". All four fail, as expected: the holes are open."),
        ("The same input gives the same bytes, on the eight public skills and your three made-up repos.",
         ("met" if HAS_PUBLIC else "partly met") if held("same input, same bytes") else "not met",
         f"{f('five files   printed')} and the rows under it" + ("." if HAS_PUBLIC else ". Partly, on this run: the public skills folder is not here, so those eight rows did not run.")),
        ("Sample code is not counted as an instruction.",
         "met" if held("sample-or-order") else "not met",
         f"The made-up probe at {f('work/reader/sample-or-order      (made up')}. "
         + "Still read wrong: `npx tsc` in a block the line above orders draws as fetched."),
        ("No key, no network, stdlib only.",
         "met" if held("imports only the standard library") and held("starts no program") else "not met",
         f"{f('proto_cov.py imports only the standard library')} and {f('proto_cov.py starts no program')}. It reads no environment variable and no clock."),
        ("The percent form follows 5.1.",
         "met" if held("the badge says", "a number only where the rules allow one", "the count (", "the count is not on the badge") else "not met",
         f"Every rule is checked on every fixture day: {f(': the badge says ')}. The alt-text line that prototype 3 met only in part is met: {f(N_ALT)}. "
         "The README's own alt text now holds the count, and changes only when the figure or the count does."),
    ]
    text = ["# T1 checklist", "",
            "Target T1 of the direction note (section 6): \"Skills v0 in the engine\". Each \"done when\" line, marked by `build.py` from the checks of run "
            f"`runs/{RUN.name}/`, the same run that wrote `DEMO.txt`. Each cites a search string into `DEMO.txt`, not a line number, and the build checks that every string is there.", "",
            "| Done when | Mark | Search `DEMO.txt` for |", "|---|---|---|", *[f"| {a} | **{b}** | {c} |" for a, b, c in rows], "",
            f"{sum(1 for r in rows if r[1] == 'met')} met, {sum(1 for r in rows if r[1] == 'partly met')} partly met, {sum(1 for r in rows if r[1] == 'not met')} not met. "
            "T1 says \"in the engine\": none of this is in the engine. It is one file the engine team can run and split (`NOTE.md`).", ""]
    return "\n".join(text)


def rulings_md(demo: list[str]) -> str:
    """The ten points ruled on 29 Dec, each with where it is in the code and the output that
    shows it."""
    f, c = (lambda needle: find(demo, needle)), in_code
    mark = lambda *needles: "applied" if held(*needles) else "NOT SHOWN ON THIS RUN"
    rows = [
        ("1. Colour", "Red if a node broke. Amber if out of date. Green needs nothing broken and at least 80%. Below the bar: a neutral colour with the percentage.",
         mark("work/bar/bar-79", "work/bar/bar-80", "work/bar/bar-broke-96", "the percent rules on every count", "the neutral below the bar is one constant", N_BAR),
         f"{c('BAR = 80')}, the one constant; {c('def tone(n: dict)')}, the rule in its order; {c(C_NEUTRAL)}, the one constant for the neutral: the block and its figure.",
         f"79% is neutral: {f('work/bar/bar-79: 19 of 24 nodes hold')}. 80% is green: {f('work/bar/bar-80: 20 of 25 nodes hold')}. A broken node is red at any figure: "
         f"{f('work/bar/bar-broke-96: 24 of 25 nodes hold, 1 broke')} and {f('work/bar/bar-broke-4: 1 of 25 nodes hold, 1 broke')}. Out of date shows no number: "
         f"{f('work/bar/bar-out-of-date: 24 of 25 nodes hold')}. Every count up to 40 nodes: {f('the percent rules on every count up to 40 nodes')}. "
         f"The neutral is the bar test's choice, a deep blue block with a white figure: {f('the neutral below the bar is one constant, NEUTRAL')}. "
         f"The bar test (not in this repo; 200 reads, every reader a model) kept 80, and asked that the bar be stated beside the count: {f(N_BAR)}. "
         "Two things here were not read cold: the words \"green from 80%\", and the block with the dashed line that marks a self-run. The test read the block with no dashed line."),
        ("2. Day one", "\"0%\" in the first-run conversation, with the fix offered in the next line. \"Not tested yet\" on the README badge.",
         mark("day one. The first-run conversation prints"),
         f"{c('FIRST = ')}, the line that offers the fix; {c('def figure(n: dict, spoken: bool = False)')}: `spoken` is what the command prints.",
         f"{f('work/pdf-filler-day-one: day one. The first-run conversation prints')} and {f('work/refund-bot-day-one: day one. The first-run conversation prints')}. "
         f"The badge: {f('work/bar/bar-day-one: 0 of 25 nodes hold')}."),
        ("3. The count", "In the first line of the map and in the alt text only. Not on the badge, not in the caption.",
         mark("the count is not on the badge", "the count ('"),
         f"{c('def count(n: dict, spoken: bool = False)')}; {c('def short_alt(doc: dict)')}, the README's alt text; {c('def alt(doc: dict)')}, the badge file's own.",
         f"{f('the count is not on the badge')}; {f(N_ALT)}. "
         "**The gap the review calls T1 line f, and what was chosen.** Prototype 3 kept the README free of any figure, so its Markdown alt text held no count. "
         "Now the README's alt text holds the figure and the count, and it is the one line of the README block that changes. It changes only when the figure or the "
         f"count does, so a run that changes no count leaves the README byte for byte as it was ({f('a second --write leaves every file byte-identical')}). "
         f"`--check` fails when that alt text is behind ({f(N_SAYS)}). A badge the maintainer moved by hand keeps its place, and its alt text is kept true "
         "while it still starts with the label. Cost: two branches that each change the count now also touch that one README line, and one write redraws it, as it "
         "already redraws the pictures."),
        ("4. The bar for a node", "One case that passes both repeats. A repo can raise it in its own config. No deep bar by default.",
         mark("by default a node holds on one case", "work/bar/refund-bot-bar-3", "work/bar/refund-bot-bar-0"),
         f"{c('CASES = 1')} and {c('REPEATS = 2')}; {c('def own_bar(folder: Path)')} reads {c(C_CONFIG)}. The \"thin\" mark and the 3-case line are gone.",
         f"{f('work/refund-bot-good: by default a node holds on one case')}; raised: {f('work/bar/refund-bot-bar-3: with evals/cov.config.json set to 3 cases')}; "
         f"it cannot be lowered: {f('work/bar/refund-bot-bar-0: a config that sets 0 cases')}."),
        ("5. Where checks come from", "No limit. Evals that exist already and evals that Evals++ sets up both count.",
         mark("as a run that kept its calls", "work/skill-mode: the walk's five steps", "node states match the fixture"),
         f"Three sources, one rule for all: {c('def read_canvas(path: Path)')} (Evals++'s own), {c('def promptfoo(text: str)')} and {c('def plugin_eval(folder: Path')} (evals that exist already). "
         f"Any of them counts when its result names its content: {c('def unbound(c: dict)')}.",
         f"Evals++'s canvas: {f('node states match the fixture')}. promptfoo: {f('work/refund-bot-read-ins: the same tests, as a run that kept its calls')}. "
         f"`claude plugin eval`: {f('work/skill-mode: the walk')}. What does not count, from any source: a result that names no content. "
         f"On real repos today that is every result, because no runner writes the two hashes yet (`NOTE.md`, \"Still broken\"): {f('work/skill-mode/no-record: results whose run kept no hashes mark nothing')}."),
        ("6. Data", "A second data file beside `canvas.json` stays. One node reader in the engine.",
         mark("one node reader", "clone-without-results"),
         f"The second file is {c(C_STEM)}: `evals/cov.json`, beside `evals/canvas.json`. Skill mode is {c('def plugin_eval(folder: Path')}, in the same module, "
         f"and marks the nodes {c('def read_skill(folder: Path')} found.",
         f"{f('one node reader: skill mode is a function of proto_cov.py')}; the second file carries results read in: {f('work/skill-mode/clone-without-results: the plug-in docs say')}."),
        ("7. Out of date", "Hash only. A result is old when its content hash changed. No weekly run. Age alone does not make a result old.",
         mark("reads no clock", "says \"out of date after\"", "that node alone reads out of date"),
         f"{c('def settle(node: dict, bar: int = CASES)')}: the only two ways to be out of date are a node hash that differs and a case file hash that differs. "
         "The 30-day limit, `--today=`, the build rule and every \"out of date after\" line are removed.",
         f"{f('proto_cov.py reads no clock')}; {f('no face and no line of the tool says')}; a changed node: {f('one line added to references/FORMS.md')}; "
         f"a changed case file: {f('a grader file of case 4 edited after the run')}."),
        ("8. Words", "No name of an outside verifier and no level word in the first version.",
         mark("holds a barred word", "itself holds no barred word"),
         "No such word is in the tool. The build bars them on every face: `BARRED` in `build.py`.",
         f"{f('proto_cov.py itself holds no barred word')}; on every fixture day: {f('no file it wrote and no line it printed holds a barred word')}."),
        ("9. The name", "Not picked. Until the poll, the working label is `trustcov`, kept in one constant.",
         mark("one constant holds the working label", "spells the working label once"),
         f"{c(C_LABEL)}. The command's name is built from it: {c(C_COMMAND)}. File names do not follow it, so the poll's winner moves no file.",
         f"{f('one constant holds the working label, trustcov')}; {f('proto_cov.py spells the working label once')}."),
        ("10. The launch", "Readers for LangSmith, Langfuse and Arize, and a public scan of a whole skill directory. So the reader's errors come first.",
         "partly: not built here",
         "No LangSmith, Langfuse or Arize reader is in this prototype. What a platform reader has to hand over is the same as for promptfoo: cases, failures, and the two hashes "
         f"({c('def unbound(c: dict)')}). A whole directory of skills is read in one run: each `SKILL.md` below the folder is its own unit.",
         (f"A scan of the whole folder of eight public skills: {f('--- a whole directory of skills, in one run')}."
          if HAS_PUBLIC else f"The public skills folder is not here on this run, so the directory scan did not run: {f('SKIPPED: ')}.")),
    ]
    text = ["# Rulings: the ten decided points, where each is in the code, and the output that shows it", "",
            f"Written by `build.py` from run `runs/{RUN.name}/`, the same run that wrote `DEMO.txt`. The points are the rulings of 29 Dec, made by the engineering lead after the review. "
            "\"In the code\" gives search strings into `proto_cov.py`; \"shown by\" gives search strings into `DEMO.txt`. The build checks that every string is there. "
            "Every repo, case and result is made up.", ""]
    for name, ruling, status, where, shown_by in rows:
        text += [f"## {name}: {status}", "", f"**Ruled.** {ruling}", "", f"**In the code.** {where}", "", f"**Shown by.** {shown_by}", ""]
    return "\n".join(text)


def yellows_md(demo: list[str]) -> str:
    """The review's 14 yellow findings, each fixed, answered or open, with a search string into DEMO.txt."""
    f = lambda needle: find(demo, needle)
    rows = [
        (1, "`--check` reports a hand-edited badge as \"out of date: rerun\", not as an edit.", "fixed",
         "`--check` now has a third kind of difference. A badge whose figure is not the figure in the map written beside it is \"edited\", with the file named. So is any picture that "
         "differs while every result is as it was and nothing is out of date.", f("work/tamper-edited-badge: a badge changed by hand from 77% to 97% is reported as edited")),
        (2, "The walks run as shipped only on macOS: BSD `sed -i \"\"`, pytest, the sort order.", "fixed",
         "No sed anywhere: edits are made in Python (`rewalk/ed.py`, `rewalk/lines.py`, `rewalk/tests.py`). The locale is C in every command, and counts are stripped of padding. "
         "pytest is used where it is on PATH and stood in for where it is not; `README.txt` and `rewalk/tests.py` say what needs it. The whole build is run again with pytest hidden.",
         f("no command the build ran and no script it ships calls sed") + " and " + f(WAY2)),
        (3, "Pack 1's README.txt names a path that build.py does not use.", "answered",
         "That is round 5's pack, which this task may not change. In this folder the fault cannot occur: no script reads outside the folder.",
         f("yellow 3, answered: no script in this folder reads a path outside it")),
        (4, "Pack 2's build stops where the public skills are missing.", "fixed",
         "With the folder not there, the three reads of public skills are skipped with a plain note, their checks are not counted, and the build goes on and exits 0. "
         "The build runs itself that way each time.", f(WAY3)),
        (5, "T1-CHECKLIST.md cites DEMO.txt lines that do not hold what it says.", "fixed",
         "`T1-CHECKLIST.md`, `RULINGS.md` and this page are written by the same run as `DEMO.txt`, cite search strings and no line numbers, and the build fails if one string is missing.",
         f("every search string that the pages cite is in this run's DEMO.txt")),
        (6, "04-skill-mode does not run as shipped: it imports a tmap.py that is not in the folder.", "fixed",
         "Skill mode is in the one module and uses its one node reader. Nothing here imports round 5's tmap.py. The build checks that every import is the standard library or a file of this folder.",
         f("everything a script of this folder imports is in this folder or in Python's standard library")),
        (7, "The map can differ from one machine to the next: it reads the user's git config and global excludes.", "fixed",
         "The user's git settings are never read. Only the repo's own rules count: its `.gitignore` files and `.git/info/exclude`.",
         f("gitcheck: with a home folder whose global git excludes name new.py")),
        (8, "build.py imports \"coverage\" from its own folder, which can load Python's coverage package.", "fixed",
         "The module is `proto_cov.py`. The files it writes are `evals/cov.*`: Python's coverage tool owns `coverage.py`, `coverage.json` and `.coverage`.",
         f("no file of this folder is named coverage.py, and the tool writes no coverage.json")),
        (9, "read_in.py assumes where `claude plugin eval` puts grader verdicts, and every result in the pack is made up.", "open",
         "Not confirmed: no real eval may run in this round, so no real `aggregate-result.json` was read. The assumption is one marked line in the tool, and the reader fails closed: "
         "with the list under another name no case counts. Before anyone builds on it, read one real file.", f("work/skill-mode/other-shape: where a run keeps its grader results is assumed")),
        (10, "The promptfoo reader counts a passing trajectory assert's tool name as reach, with no record of a call.", "fixed",
         "Observed calls only, as in skill mode: a run reaches a node when its own record holds the call and an assert watches it. Round 6's sample marks nothing now. "
         "The expected-fail test is kept for what is left: a typed record reads as a run's. The design waits for research tracks B and C.",
         f("work/refund-bot-read-ins: round 6's own promptfoo sample marks nothing now") + " and " + f("--- EXPECTED FAIL: a record of a call is the file's own word")),
        (11, "\"Run in CI, the repo says\" prints for a mark typed by hand.", "fixed",
         "Every face says self-run until a signed record exists, and the run says why. The expected-fail test is kept for what is left: typed results still count. "
         "The design waits for research track C.", f("work/refund-bot-good: its canvas says `mark: ci`") + " and " + f("--- EXPECTED FAIL: who ran it is the repo's word")),
        (12, "READS.md links raw reads that are not in the pack.", "answered",
         "That is round 6's percent-faces pack, which this task may not change. For the next pack: put the raw reads in, or say in README.txt that they are left out. "
         "This folder links no file it does not ship.", f("yellow 12, answered: every file a page of this folder links is in this folder")),
        (13, "THIN-DEEP.md's \"26 of their 106 nodes cannot be undone\" mixes readable and unreadable nodes.", "answered",
         "The sentence should read: 22 nodes that can be read and cannot be undone add the 44 cases, and 4 more cannot be read and are counted with them. "
         "THIN-DEEP.md is not built any more: the ruling is no deep bar by default, and the \"thin\" mark is gone.", f("yellow 13, answered: no face calls a node thin")),
        (14, "In pack 1, DEMO.txt shows the walk from the first commit, while the README commands run the repos at HEAD.", "fixed",
         "For this folder: `README.txt` says it, and `DEMO.txt` shows both. The walk starts a branch at the first commit; the repos as shipped stand at the review's HEAD.",
         f("--- the three repos as shipped, at HEAD")),
    ]
    count = {s: sum(r[2] == s for r in rows) for s in ("fixed", "answered", "open")}
    return "\n".join([
        "# The 14 yellows", "",
        f"Written by `build.py` from run `runs/{RUN.name}/`, the same run that wrote `DEMO.txt`. Each finding of the review of 29 Dec, in its order, with what was done "
        "and a search string into `DEMO.txt` for the line that shows it. The build checks that every string is there.", "",
        f"**{count['fixed']} fixed, {count['answered']} answered, {count['open']} open.** The ones that stopped the reviewer's rebuild were 2, 4, 5 and 6.", "",
        "| # | The review found | Status | What was done | Search `DEMO.txt` for |", "|---|---|---|---|---|",
        *[f"| {n} | {what} | **{status}** | {done} | {where} |" for n, what, status, done, where in rows], ""])


# ---------------------------------------------------------------- the build
def again(*flags: str) -> tuple[int, list[str]]:
    """The whole build once more, another way, in its own run folder. It writes its pages there."""
    done = subprocess.run([sys.executable, str(HERE / "build.py"), "--replay", "--no-snapshots", *flags], cwd=HERE, text=True, capture_output=True)
    return done.returncode, [line for line in (done.stdout + done.stderr).splitlines() if line.strip()][-12:]


def main(argv: list[str]) -> int:
    # A git repo cannot hold another repo: the three made-up repos ship as streams.
    subprocess.run([sys.executable, "-I", str(HERE / "rewalk/unpack.py")], check=True, capture_output=True)
    RUN.mkdir(parents=True)
    PAGES.mkdir(parents=True, exist_ok=True)
    (HERE / "scratch/home").mkdir(parents=True, exist_ok=True)
    out: list[str] = []

    def section(title: str, *lines: str) -> None:
        out.extend(["", "=" * 78, title, "=" * 78, *lines])

    code = (HERE / "proto_cov.py").read_text(encoding="utf-8")
    out += ["DEMO: proto_cov.py, prototype 4 of the one command, run for real. build.py wrote this file from what proto_cov.py printed.",
            f"proto_cov.py: {len(code.splitlines())} lines, sha256 {hashlib.sha256(code.encode()).hexdigest()[:12]}, "
            f"Python {sys.version.split()[0]}, run as `python3 -I proto_cov.py`. In the engine it reads `{T.COMMAND}`. This run: runs/{RUN.name}/.",
            "It imports only the standard library, opens no socket and starts no other program.",
            f"pytest: {'on PATH, and used to run the unit tests of the made-up repos' if HAS_PYTEST else 'NOT on PATH. rewalk/tests.py stood in: compiled caches, and a JUnit report that lists the tests as not run'}.",
            f"The public skills folder: {'here' if HAS_PUBLIC else 'NOT here. The sections that read it are skipped, each with a note'}.",
            f"sed: not used. gsed: {'on this machine, and not needed' if shutil.which('gsed') else 'not on this machine'}. Every edit to a file is made in Python.",
            "Every repo, skill, case and result below is made up" + (", but the copies of public skills a reader supplies." if HAS_PUBLIC else "."),
            "The reader in every walk is a model, not a person."]
    if not HAS_PYTEST:
        skipped.append("pytest: not on PATH. Nothing was installed. rewalk/tests.py stood in for it in the walk: compiled caches in place of a test run's, "
                       "and a JUnit report that lists the tests as not run. A JUnit report marks no node either way.")
    imports = sorted({line.split()[1].split(".")[0] for line in code.splitlines() if line.startswith(("import ", "from "))})
    ok(set(imports) <= {"__future__", "datetime", "difflib", "fnmatch", "hashlib", "json", "os", "re", "struct", "sys", "textwrap", "xml", "pathlib"},
       "proto_cov.py imports only the standard library: " + ", ".join(imports))
    tree_ = ast.parse(code)
    calls = {n.func.id for n in ast.walk(tree_) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    os_uses = {n.attr for n in ast.walk(tree_) if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "os"}
    ok(not calls & {"eval", "exec", "compile", "__import__"} and os_uses <= {"walk", "readlink", "path", "listdir", "sep"},
       "proto_cov.py starts no program: no eval, exec or import call, and of os it uses only " + ", ".join(sorted(os_uses)) + ". It reads no environment variable")
    ok(not BARRED.search(code), "proto_cov.py itself holds no barred word, in any line"
       + ("" if not BARRED.search(code) else f" (found {BARRED.search(code).group()!r})"))
    # yellows 6 and 8: what the folder imports, and what it is called
    local, missing = {q.stem for q in list(HERE.glob("*.py")) + list((HERE / "rewalk").glob("*.py"))}, []
    for q in sorted(list(HERE.glob("*.py")) + list((HERE / "rewalk").glob("*.py")) + list((HERE / "prototype-3").glob("*.py"))):
        beside = {x.stem for x in q.parent.glob("*.py")}
        for node in ast.walk(ast.parse(q.read_text(encoding="utf-8"))):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            missing += [f"{q.name}: {n}" for n in names if n.split(".")[0] not in sys.stdlib_module_names | beside | local | {"playwright"}]
    ok(not missing, "everything a script of this folder imports is in this folder or in Python's standard library (Playwright aside, for the snapshots only)"
       + ("" if not missing else f" (missing: {missing[:4]})"))
    names_ = [q.relative_to(HERE).as_posix() for q in HERE.rglob("coverage.py") if "prototype-3" not in q.parts and "runs" not in q.parts and "scratch" not in q.parts]
    ok(not names_ and not any("coverage" in rel for rel in (*T.OUTPUTS, T.CONFIG)),
       f"no file of this folder is named coverage.py, and the tool writes no coverage.json: the module is proto_cov.py and its files are {', '.join(T.OUTPUTS)} "
       "(prototype-3/ keeps round 6's tool for reds.py to run, named proto_cov.py like this one)")

    LOG.append("# LOG.txt: every command the rewalk ran, with its real output, exit code and wall time. Written by build.py.\n"
               "# Notes start with #. Hand edits to made-up files are listed as notes. Made-up repos only; no remote anywhere;\n"
               f"# nothing pushed. The walker is a model, not a person. Run folder: runs/{RUN.name}/. $T is this folder's proto_cov.py.\n"
               f"# The made-up commits are all dated {WALK_DAY}. pytest on PATH: {'yes' if HAS_PYTEST else 'no, its stand-in ran'}.\n")
    walk_pdf_filler()
    walk_refund_bot()
    walk_changelog_tone()
    rewalk, counts = rewalk_md()
    put(PAGES / "REWALK.md", rewalk + "\n")
    ran = [entry.split("\n", 1)[0] for entry in LOG if entry.startswith("$ ")]
    shipped = "".join(q.read_text(encoding="utf-8") for q in [HERE / "build.py", HERE / "reds.py", *sorted((HERE / "rewalk").glob("*.py")), HERE / "rewalk/step.sh"])
    uses = [line for line in ran if re.search(r"(^|[|;&(]\s*)g?sed\s", line)] + re.findall(r"(?m)^[^#\n]*[|;&]\s*g?sed\s+-[^\n]*", shipped)
    ok(not uses and len(ran) > 50, f"no command the build ran and no script it ships calls sed ({len(ran)} commands of the walk read): every edit to a file is made in Python"
       + ("" if not uses else f" (found: {uses[0][:80]})"))

    # no generated file holds a commit: every sha the walk made, looked for in every version of every generated file
    for name in ("pdf-filler", "refund-bot", "changelog-tone"):
        _c, shas = sh(None, RUN / "repos" / name, "git log --all --format=%h | sort -u")
        _c, held_ = sh(None, RUN / "repos" / name, "for c in $(git log --all --format=%h); do git show $c:evals/cov.json $c:evals/cov.md $c:evals/cov-map.svg "
                                                    "$c:evals/cov.svg $c:evals/cov-map-full.svg 2>/dev/null; done; cat README* docs/README* 2>/dev/null")
        hits = [s_ for s_ in shas.split() if re.search(r"\b" + s_ + r"\b", held_)]
        drawn = re.sub(r'"(date|run_id)": "[^"]*"|checks last ran [^·<\n]*', "", held_)  # the day a check ran is a fact of the result
        ok(held_ and len(hits) <= (1 if name == "refund-bot" else 0) and WALK_DAY not in drawn and "27 Dec 2026" not in drawn,
           f"repos/{name}: across {len(shas.split())} commits, no generated file and no README holds the commit it was drawn at or the day it was drawn"
           + (" (the one commit id found is the build a made-up result ran on, which is a fact of that result)" if hits else ""))
        LOG.pop(), LOG.pop()

    sample = {"count": {"nodes": 9, "holds": 7, "broke": 0, "old": 0, "not_checked": 1, "cannot_read": 1}}
    block = T.block("", sample)
    section("1. The rulings on the face: the working label, the colour rule, day one, the count",
            f"One constant holds the working label: LABEL = \"{T.LABEL}\". The command reads `{T.COMMAND}`. The data file is {T.RESULTS}, one schema for skills and agents.",
            "The badge shows a percentage: the nodes that hold, out of every node found, rounded down. A node the tool cannot read stays in the total.",
            "  a node broke         red with a cross, at any percentage.",
            "  a result is for other content     the words \"out of date\", in amber, with a clock and no number. By hash only: no day makes a result old.",
            "  no check holds yet   the words \"not tested yet\", in grey, a dotted outline, on every face a README shows. The command itself prints 0%,",
            "                       and offers the fix in the next line.",
            f"  else                 the percentage: in green from {T.BAR}%, and below that on the neutral, a deep blue block ({T.NEUTRAL[0]}) with a white figure.",
            "                       100% only when every node holds. The map's first line states the bar after the count: \"green from 80%\".",
            "The count stays in the first line of the map and in the alt text. It is not on the badge and not in the caption.",
            "Colour never stands alone: each state has its own words or mark.",
            "Barred on every face, and checked on every run below: the map's old working name, the short old names of rounds 1 to 5, and the words of the trust levels.",
            f"The line under the badge says what is counted, in {len(T.COUNTS.split())} words: \"{T.COUNTS}\"",
            "", "--- the README block, as written for 7 of 9. One line of it changes, and only with the figure or the count: the alt text, on its second line.", *block)
    # every small count there is: the tool's figure and colour against the rules as written out again in face()
    tried = wrong = 0
    for nodes in range(1, 41):
        for holds in range(nodes + 1):
            for broke in range(min(2, nodes - holds) + 1):
                for old_ in range(min(2, nodes - holds - broke) + 1):
                    n = {"nodes": nodes, "holds": holds, "broke": broke, "old": old_, "not_checked": nodes - holds - broke - old_, "cannot_read": 0}
                    want, colour = face(n)
                    want = "<1%" if want == "0%" and holds else want
                    got = (T.figure(n), {"none": "grey", "holds": "green", "below": "neutral", "broke": "red", "old": "amber"}[T.tone(n)])
                    tried, wrong = tried + 1, wrong + (got != (want, colour) or (got[0] == "100%") != (holds == nodes) or (colour == "grey") != (T.figure(n, True) == "0%" and not broke and not old_))
    pct = lambda holds, nodes, **more: {"nodes": nodes, "holds": holds, "broke": 0, "old": 0, **more}
    ok(tried > 6000 and not wrong and T.figure(pct(8, 9)) == "88%" and T.figure(pct(149, 150)) == "99%" and T.figure(pct(1, 150)) == "<1%"
       and T.tone(pct(79, 100)) == "below" and T.tone(pct(80, 100)) == "holds" and T.tone(pct(99, 100, broke=1)) == "broke" and T.tone(pct(99, 100, old=1)) == "old",
       f"the percent rules on every count up to 40 nodes ({tried} cases): rounded down, 100% only when every node holds (149 of 150 is 99%), "
       "words and no number before any check holds and when out of date, red whenever a node broke, green from 80% and neutral below it (79 of 100 is neutral, 80 of 100 is green); "
       "1 of 150 reads <1%, not 0%")
    ok(len(T.COUNTS.split()) <= 12, f"the line under the badge is {len(T.COUNTS.split())} words (limit 12): \"{T.COUNTS}\"")
    ok(len(block) <= 13 and max(map(len, block)) <= 80, f"the README block is {len(block)} lines (limit 13), the longest {max(map(len, block))} columns")
    ok(not re.search(r"\d", "".join(block[:1] + block[2:])) and "7 of 9" in block[1],
       "the README block holds digits on one line only: the badge line, whose alt text holds the figure and the count")
    section("2. The fixtures: pdf-filler (skill) and refund-bot (agent) on the four days, then the crew and the 40-node agent",
            "Each day is a folder under work/. Every checked node carries the hashes its made-up run kept: the node's content, and the case files of its checks.",
            "They come from the tool's own --hashes, called on the folder as it stands when the made-up run starts. The old day then changes a file.",
            "No run names a day: the tool reads no clock, so the same bytes come out on any date. The percent rules are checked on every one (the last section).")
    jobs = fixtures(out)
    rename(out)
    section("3. Out of date is by hash only, and computed, never stored (ruling 7)",
            f"{T.RESULTS} holds facts: for each node, its last result with the two things its run kept: the hash of the node's content, and the hash of each case file.",
            "It holds no state. Every run works \"out of date\" out again by comparing those hashes with the files here. No day and no age comes into it.",
            "What a node is made of: a section of SKILL.md is its own lines; a script, a reference or an asset is that file's bytes; a reach node is the lines that",
            "reach and what allowed-tools declares; what starts the skill is the head of SKILL.md. For an agent read from code, the file that states the tool or prompt.",
            "For a node only a canvas knows, the files the canvas says it is made of.",
            "A hash is written only with a result. So where nothing is checked no file holds one, a reworded instruction changes no byte, and branches merge clean.")
    computed_not_stored(out)
    out += ["", "--- version 2's wins, kept. A one-word typo fix in the README: --check is green", *shown("p.typo"),
            "", "--- a reworded instruction that no check covers: 0 generated files change", *shown("p.a"),
            "", "--- two unrelated branches, each with a careful write: merged with no conflict", *shown("p.merge.setup"), "", *shown("p.merge"),
            "", "--- a rebase of two commits that each change the map: the one conflict is real, and in SKILL.md", *shown("p.rebase"), "", *shown("p.rebase.refuse"), "", *shown("p.rebase.done"),
            "", "--- a conflict that cannot be avoided: two branches each add a node. One write redraws the generated files", *shown("p.clash")]
    section("4. An agent read from code: a new script, and a changed prompt",
            "An agent read from code has two kinds of node beside its tools. The system prompt, where code states it under a name with SYSTEM, PROMPT or INSTRUCTIONS in it,",
            "or in a prompt file. And a script beside the agent: code under scripts/ or bin/, or with a #! first line. Each is found in code, not checked.",
            "", "--- the first run: the prompt is on the map. Day one in the conversation: 0%, and the fix in the next line", *shown("r.first", head=18),
            "", "--- a new script: --check names it at once, and the map says what a plain read can say about it", *shown("r.b"),
            "", "--- a changed prompt, with no check on it: the map states the prompt's length, which changed, so the map is redrawn", *shown("r.a"),
            "", "--- the same change as a pull request would see it: --diff of the two checkouts", *shown("r.a.diff"),
            "", "--- a check on the prompt (made up: 3 cases). The made-up run kept the hashes --hashes printed when it started; the tool binds nothing", *shown("r.prompt"),
            "", "--- then the prompt changes, and nothing is rerun: out of date at once", *shown("r.prompt.edit"))
    section("5. Reader errors named in round 5, and a whole directory of skills in one run (ruling 10)",
            "The reader is still a set of patterns over text. It reads no meaning, and rewording beats it. These three were wrong reads of public skills.",
            "Where a reader supplies copies of public skills, they are read as text. Nothing in them is run.",
            "They are other people's files, so they are in no pack: where the folder is not there, this section says so and goes on.")
    reader_errors(out)
    if HAS_PUBLIC:
        start = time.time()
        code_, text = cov(os.path.relpath(PUBLIC_AT, RUN))
        doc = read(PUBLIC_AT)
        took = time.time() - start
        ok(code_ == 0 and len(doc["units"]) == len(PUBLIC), f"a whole directory of skills is read in one run: {len(doc['units'])} skills, {doc['count']['nodes']} nodes, with no flag and nothing written")
        out += ["", "--- a whole directory of skills, in one run: the folder that holds the eight copies", f"$ python3 -I proto_cov.py {os.path.relpath(PUBLIC_AT, RUN)} | head -3      ({took:.1f} s for both reads)",
                *text.splitlines()[:3], *[line for line in text.splitlines() if "(skill):" in line]]
    section("6. Binary assets: how a node gets resolved, so that a skill with fonts can reach 100% honestly")
    assets(out)
    section(f"7. The bar: green from {T.BAR}%, and one case that passes both repeats for a node (rulings 1 and 4)")
    skill_ = json.loads((HERE / "fixtures/fixture-skill.json").read_text(encoding="utf-8"))
    agent_ = json.loads((HERE / "fixtures/fixture-agent.json").read_text(encoding="utf-8"))
    out += ["--- the two fixtures at the bar exactly: 8 of 10 nodes. The skill gets one more reference file, the agent one more tool, and each one more made-up result."]
    at_bar = [one_day(out, "pdf-filler-at-the-bar", skill_, "good", more=3, said="80%")[0], one_day(out, "refund-bot-at-the-bar", agent_, "good", more=3, said="80%")[0]]
    bar_section(out)
    section("8. What marks a node: results that exist already, read in (ruling 5), and the two reds",
            "A unit test does not run the agent or the skill, so it marks no node, whatever it is called.",
            "", "--- refund-bot in the walk: its unit tests pass, some are named after a tool, and nothing holds", *shown("r.first", f"· {T.LABEL}", "junit", "run the agent"),
            "", "--- promptfoo: a run marks a node when its record holds the call, the case passed both repeats, and the file names the content it ran on")
    read_in_demo(out)
    out += ["", "--- `claude plugin eval`: skill mode, in the same module, on the same node reader (ruling 6)"]
    skill_mode(out)
    done = subprocess.run([sys.executable, str(HERE / "reds.py")], cwd=HERE, text=True, capture_output=True, env={**os.environ, "REDS_OUT": str(PAGES)})
    reds_out = (done.stdout + done.stderr).splitlines()
    ok(done.returncode == 0 and any(line.startswith("PASS: prototype 3 shows both holes") for line in reds_out),
       "reds.py: the reviewer's steps for RED 1 and RED 2, replayed on prototype 3 and on prototype 4: prototype 3 shows both holes, and prototype 4 shows neither")
    out += ["", "--- the two reds: the reviewer's steps on prototype 3 and on prototype 4 (reds.py; the whole transcript is REDS.md)", "$ python3 reds.py | tail -8", *reds_out[-8:], f"[exit {done.returncode}]"]
    section("9. --check: build 4's three cases, as they were, and a badge edited by hand. Each is a copy of work/pdf-filler-good, changed after proto_cov.py ran",
            "\"Does not add up\" is kept for a results file that disagrees with itself, or with pictures that do match these files. Other content is \"out of date\".",
            "New: \"edited\" is a picture that is not the picture its own results draw.")
    tampers(out)
    section("10. The open holes: each has a plain test, and each test is expected to fail",
            "No new attack is written. A test states what closed would mean, runs on made-up data and fails today. The build stays green and says so.",
            "Two of round 6's four are half closed (the review's yellows 10 and 11). What is left of each is still here, and waits for research tracks B and C.")
    holes_section(out)
    section("11. Same input, same bytes")
    same_bytes(out)
    section("12. Red CI for nothing, README names and tidying, a mode that writes nothing, agents with no canvas: version 2's ground, walked again",
            "--- ignored caches: the tests have just run (or their stand-in), the caches are on disk, and none is a node", *shown("p.pytest"),
            *shown("p.first", "nodes hold", "ignored paths", cmd=False), "", *shown("p.ci1"),
            "", "--- the tool's own file, copied into the repo", *shown("c.vendored"),
            "", "--- the plain run writes nothing; --write writes; --check never writes", *shown("p.first.status"), "", *shown("p.write"), "", *shown("p.check"),
            "", "--- what the first write added to each README (the block's 13 lines and one blank line before it)",
            *[f"{name:<15}{pick(S[key][1], 'README.md  ', 'README.md |', 'README.markdown |').strip()}" for name, key in (("pdf-filler", "p.commit"), ("refund-bot", "r.commit"), ("changelog-tone", "c.commit"))],
            "", "--- readme.md (a case-only rename)", *shown("p.e"), "", "--- docs/README.md: the check says the pictures moved, a write repoints the block", *shown("r.e"),
            "", "--- the badge moved up into the badge row (tidy 1), lines wrapped at 80 (tidy 2), the block moved (tidy 3), a table with the markers dropped (tidy 4)",
            *shown("p.tidy1"), "", *shown("p.tidy2", cmd=False), "", *shown("p.tidy3", cmd=False), "", *shown("p.tidy4", cmd=False),
            "", "--- a block inside a table row: it stops, and says what to do", *shown("p.tidy5"), "", "--- a doubled picture: a write cuts it to one", *shown("p.tidy6"),
            "", "--- an agent with a stand-in canvas that is older than the newest tool: what the canvas leaves out is still drawn", *shown("r.canvas"))
    # the alt text of a badge the maintainer moved by hand is kept true
    moved = copy_of(RUN / "work/pdf-filler-good", RUN / "work/readme-badge-moved")
    text_ = (moved / "README.md").read_text(encoding="utf-8")
    line_ = next(line for line in text_.split("\n") if T.BADGE in line)
    put(moved / "README.md", text_.replace(line_ + "\n", "").replace("# pdf-filler\n", "# pdf-filler\n\n" + line_.removesuffix("<br>") + "\n"))
    c1, o1 = cov("work/readme-badge-moved", "--check")
    put(moved / "skills/pdf-filler/references/FORMS.md", FORMS_MD + "\nA signature field ends in `_sig`.\n")
    c2, o2 = cov("work/readme-badge-moved", "--check")
    c3, o3 = cov("work/readme-badge-moved", "--write")
    after_ = (moved / "README.md").read_text(encoding="utf-8")
    ok(c1 == 0 and c2 == 1 and "alt text says" in o2 and after_.split("\n")[2].startswith(f"[![{T.LABEL} out of date: 6 of 9 nodes hold]") and cov("work/readme-badge-moved", "--check")[0] == 0,
       "work/readme-badge-moved: the badge moved by hand to the top of the README stays where it is. When the count changes, --check says the badge's alt text says "
       "the old count, and a write changes that text alone, in place")
    out += ["", "--- the count in the README's alt text, on a badge the maintainer moved by hand out of the block, up under the title",
            "$ python3 -I proto_cov.py work/readme-badge-moved --check | head -1", o1.splitlines()[0],
            "$ (one line added to references/FORMS.md) && python3 -I proto_cov.py work/readme-badge-moved --check", *o2.splitlines(), f"[exit {c2}]",
            "$ python3 -I proto_cov.py work/readme-badge-moved --write, then line 3 of README.md:", after_.split("\n")[2]]
    git_checks(out)
    section("13. Odd and hostile inputs (made up, build 4's set, and two fonts that are not): each ends in a map or a plain stop, never a crash")
    odd_inputs(out)
    contrast_checks()

    section("14. The yellows that are about another pack or another page, one line each, and the repos as shipped")
    outside = [f"{q.name}: {m}" for q in [HERE / "build.py", HERE / "reds.py", HERE / "proto_cov.py", *sorted((HERE / "rewalk").glob("*.py"))]
               for m in re.findall(r"HERE\.parent|parents\[[2-9]\]|\.\./\.\./round|round-[1-6]/", q.read_text(encoding="utf-8").split("# the checks below read for these")[0])
               if q.name != "build.py" or m not in ("round-[1-6]/",)]
    ok(not outside, "no script of this folder reads a path outside it: no parent folder and no other round" + ("" if not outside else f" (found {outside[:3]})"))
    pages = [q for q in (HERE / "README.txt", HERE / "NOTE.md", HERE / "ENGINE.md") if q.is_file()]
    linked = [(q.name, m) for q in pages for m in re.findall(r"`([\w./-]+\.(?:py|md|txt|json|sh))`", q.read_text(encoding="utf-8"))]
    gone = sorted({f"{name}: {m}" for name, m in linked if not (HERE / m).exists() and not m.startswith(("evals/", "runs/")) and m not in
                   ("DEMO.txt", "REWALK.md", "RULINGS.md", "YELLOWS.md", "REDS.md", "T1-CHECKLIST.md", "canvas.json", "canvas.py", "report.py", "SKILL.md", "aggregate-result.json", "coverage.py", "coverage.json", "read_in.py", "tmap.py")})
    ok(not gone, f"every file a page of this folder names as its own is in this folder ({len(linked)} names in {len(pages)} pages)" + ("" if not gone else f" (not here: {gone[:4]})"))
    faces_ = "".join((RUN / "work" / d / rel_).read_text(encoding="utf-8") for d in ("pdf-filler-good", "refund-bot-good") for rel_ in T.OUTPUTS[1:])
    ok(not re.search(r"\bthin\b", faces_) and not re.search(r"\bthin\b|\bDEEP\b", code),
       "no face calls a node thin, and the tool has no deep bar: THIN-DEEP.md is not built")
    out += ["yellow 3, answered: no script in this folder reads a path outside it, so a README here cannot name a path the build does not use. Pack 1 is round 5's and is not changed.",
            "yellow 12, answered: every file a page of this folder links is in this folder. READS.md is round 6's percent-faces pack and is not changed: its raw reads should go in, or README.txt should say they are left out.",
            "yellow 13, answered: no face calls a node thin, and there is no deep bar by default (ruling 4), so THIN-DEEP.md is not built. Its sentence should read: 22 nodes that can be read and cannot be undone add the 44 cases, and 4 more cannot be read.",
            "", "--- the three repos as shipped, at HEAD, where the reviewer's README commands read them. The walk above starts a branch at each repo's first commit instead.",
            "    Copies are read, so nothing in rewalk/repos/ changes."]
    for name, nodes in (("pdf-filler", 12), ("changelog-tone", 6), ("refund-bot", 6)):
        dest = RUN / "as-shipped" / name
        shutil.copytree(HERE / "rewalk/repos" / name, dest)
        code_, text = cov(f"as-shipped/{name}")
        doc = read(dest)
        ok(code_ == 0 and doc["count"]["nodes"] >= nodes, f"as-shipped/{name}: the repo as shipped, at HEAD, reads {doc['count']['nodes']} nodes with no flag (the walk's branch starts at its first commit)")
        out += [f"$ python3 -I proto_cov.py rewalk/repos/{name} | head -1      (a copy, at HEAD)", [line for line in text.splitlines() if f"· {T.LABEL} " in line][0]]

    for name, limit in (("NOTE.md", 520), ("README.md", 250)):
        words = len((HERE / name).read_text(encoding="utf-8").split()) if (HERE / name).is_file() else None
        ok(words is not None and words <= limit, f"{name}: {words} words (limit {limit})")
    note_ = (HERE / "NOTE.md").read_text(encoding="utf-8") if (HERE / "NOTE.md").is_file() else ""
    ok(f"{len(code.splitlines()):,} lines" in note_, f"NOTE.md gives proto_cov.py's real length, {len(code.splitlines()):,} lines")
    ok(f"{counts['fixed']} fixed" in note_ and f"{counts['better']} better" in note_, f"NOTE.md gives this run's rewalk counts: {counts['fixed']} fixed, {counts['better']} better, {counts['still broken']} still broken")
    for name in ("NOTE.md", "ENGINE.md", "README.txt", "README.md"):
        text_ = (HERE / name).read_text(encoding="utf-8") if (HERE / name).is_file() else ""
        ok(text_ and not BARRED.search(text_) and "\u2014" not in text_, f"{name}: no barred word and no em dash"
           + ("" if not BARRED.search(text_) else f" (found {BARRED.search(text_).group()!r})"))
    ok("\u2014" not in rewalk and not BARRED.search(rewalk), "REWALK.md: no barred word and no em dash")
    if "--no-snapshots" not in argv:
        by = {name: folder for name, folder, _what in jobs}
        shots = [(f"{kind}-{state}", folder, f"{repo}, {what}", False) for kind, repo in (("skill", "pdf-filler"), ("agent", "refund-bot")) for state, folder, what in (
            ("day-one", by[f"{repo}-day-one"], "day one: no check has run"), ("below-the-bar", by[f"{repo}-good"], "7 of 9 nodes hold, 77%: below the bar"),
            ("at-the-bar", at_bar[kind == "agent"], "8 of 10 nodes hold, 80%: at the bar"), ("broke", by[f"{repo}-broke"], "a node broke"),
            ("out-of-date", by[f"{repo}-old"], "a result is out of date"))]
        shots += [("agent-79-percent", RUN / "work/bar/bar-79", "a made-up agent, 19 of 24 nodes hold: 79%, neutral", False),
                  ("agent-80-percent", RUN / "work/bar/bar-80", "a made-up agent, 20 of 25 nodes hold: 80%, green", False),
                  ("agent-broke-at-96-percent", RUN / "work/bar/bar-broke-96", "a made-up agent, 24 of 25 hold and 1 broke: red at 96%", False),
                  ("more-ops-help-good", by["ops-help-good"], "ops-help, 40 nodes, a good day", False),
                  ("more-skill-broke-open", by["pdf-filler-broke"], "pdf-filler, a day a node broke, the folded section opened", True),
                  ("more-skill-9-of-9", RUN / "work/pdf-filler-9-of-9", "pdf-filler with every node holding, its font read by type", False),
                  ("rewalk-pdf-filler", RUN / "repos/pdf-filler", "the walk's pdf-filler, at its end", False),
                  ("rewalk-refund-bot-code-read", RUN / "repos/refund-bot", "the walk's refund-bot, read from code, with the prompt and a script", False),
                  ("rewalk-changelog-tone", RUN / "repos/changelog-tone", "the walk's changelog-tone, at its end", False)]
        made = snapshots(shots)
        states = sum(1 for name, *_ in shots if name.startswith(("skill-", "agent-")) and "percent" not in name) * 2
        ok(states == 20 and made == states + 6 + 6, f"snapshots: {made} PNGs at 2x in snapshots/: the README view of the skill and the agent on day one, below the bar, at the bar, "
           "broke and out of date, light and dark (20); the 79%, 80% and broke-at-96% agents, light and dark (6); and 6 more")
        out += ["", "--- snapshots: local renders of a mock README page, light and dark, in snapshots/", *[f"  snapshots/{name}-light.png" + ("" if name.startswith(("rewalk", "more-")) else f"  and  {name}-dark.png") + f"   {what}" for name, _f, what, _o in shots]]
    else:
        skipped.append("snapshots: --no-snapshots was given, so no PNG was drawn on this run.")

    # the build, three ways
    ways = []
    if not REPLAY:
        ways = [("build 2 of 3, pytest hidden from PATH", ("--no-pytest",), again("--no-pytest")),
                ("build 3 of 3, the public skills folder not there", ("--public-skills=samples/public-skills-not-here",), again("--public-skills=samples/public-skills-not-here"))]
        for label, _flags, (code_, tail) in ways:
            ok(code_ == 0 and any(line.startswith("build: ") and "FAILED" not in line for line in tail), f"{label}: the whole build, run again that way, exits {code_}")
        ok(any("pytest: not on PATH" in line for line in ways[0][2][1]), "build 2 of 3: that run found no pytest, said so, and used the stand-in")
        ok(any("the public skills" in line for line in ways[1][2][1]), "build 3 of 3: that run found no public skills folder, said so, and skipped those sections")

    # the pages that cite this run's output: built against the lines as they will be written, and checked
    def tail(extra: list[str]) -> list[str]:
        failed_ = [text for passed, text in checks if not passed]
        lines = ["", "=" * 78, f"15. Checks build.py made on this run: {len(checks) - len(failed_)} of {len(checks)} hold. Expected fails, listed apart: "
                 f"{sum(1 for h in holes if not h[1])} of {len(holes)}", "=" * 78,
                 *[f"{'ok    ' if passed else 'FAILED'}  {text}" for passed, text in checks],
                 *[f"{'XPASS ' if closed else 'xfail '}  hole: {name}" for name, closed, _m, _l in holes]]
        return lines + extra

    def head(exit_code: int) -> list[str]:
        lines = ["", "=" * 78, "0. The build, three ways: as shipped, with pytest hidden from PATH, and with the public skills folder not there", "=" * 78,
                 f"build 1 of 3, as it stands on this machine: pytest {'on PATH' if HAS_PYTEST else 'not on PATH'}, the public skills folder {'here' if HAS_PUBLIC else 'not here'}",
                 "$ python3 build.py" + (" " + " ".join(argv) if argv else ""), f"build: {sum(p_ for p_, _t in checks)} of {len(checks)} checks hold (this file)", f"[exit {exit_code}]"]
        for label, flags, (code_, tail_) in ways:
            lines += ["", label, f"$ python3 build.py --replay --no-snapshots {' '.join(flags)}", *tail_, f"[exit {code_}]"]
        if REPLAY:
            lines += ["", "This is a replay: one of the two extra builds. It does not start the others."]
        return lines + (["", "did not run, or ran another way, on this run:", *[f"  {line}" for line in skipped]] if skipped else [])

    own = "every search string that the pages cite is in this run's DEMO.txt"
    demo = out[:8] + head(0) + out[8:] + tail([f"ok      {own}"])  # a first pass, to collect what the pages cite
    pages_ = {"T1-CHECKLIST.md": checklist(demo, counts), "RULINGS.md": rulings_md(demo), "YELLOWS.md": yellows_md(demo)}
    missing_ = [needle for found, needle in cites if not found]
    ok(not missing_, f"{own}, or in proto_cov.py for the code ({len(cites)} strings in RULINGS.md, YELLOWS.md and T1-CHECKLIST.md)"
       + ("" if not missing_ else f" (missing: {missing_[:5]})"))
    for name, text_ in pages_.items():
        ok("\u2014" not in text_, f"{name}: no em dash (it quotes the review and the rulings, so the words barred on public faces may be named in it)")
        put(PAGES / name, text_)
    home_ = str(Path.home())
    leaks = [name for name, text_ in (("DEMO.txt", "\n".join(out)), ("REWALK.md", rewalk), ("LOG.txt", "\n".join(LOG)), ("REDS.md", "\n".join(reds_out)), *pages_.items()) if home_ in text_]
    ok(not leaks, "no page this run wrote holds a path of this machine's home folder: DEMO.txt, REWALK.md, REDS.md, RULINGS.md, YELLOWS.md, T1-CHECKLIST.md and the walk's LOG.txt"
       + ("" if not leaks else f" (found in {', '.join(leaks)})"))
    failed = [text for passed, text in checks if not passed]
    demo = out[:8] + head(1 if failed else 0) + out[8:] + tail([])
    put(PAGES / "DEMO.txt", "\n".join(demo) + "\n")
    put(PAGES / "rewalk/LOG.txt" if not REPLAY else PAGES / "LOG.txt", "\n".join(LOG))
    put(HERE / "scratch/last-build.txt" if not REPLAY else PAGES / "last-build.txt", f"runs/{RUN.name}: {len(checks) - len(failed)} of {len(checks)} checks hold; {counts}\n")
    for line in skipped:
        print("did not run, or ran another way: " + line)
    print(f"build: {len(checks) - len(failed)} of {len(checks)} checks hold; {sum(1 for h in holes if not h[1])} of {len(holes)} hole tests fail as expected. "
          f"Rewalk: {counts['fixed']} fixed, {counts['better']} better, {counts['still broken']} still broken. "
          f"Wrote DEMO.txt ({len(demo)} lines), REWALK.md, RULINGS.md, YELLOWS.md, T1-CHECKLIST.md and the walk's LOG.txt in {os.path.relpath(PAGES, HERE)}/; work in runs/{RUN.name}/.")
    for text in failed:
        print("FAILED  " + text)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
