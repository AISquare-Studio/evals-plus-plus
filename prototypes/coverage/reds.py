#!/usr/bin/env python3
"""reds.py: the review's two red findings, replayed step by step on prototype 3 and on
prototype 4, from real runs. Standard library only, no network. It writes REDS.md and a new
folder runs/reds-NNN/, and deletes nothing.

    python3 reds.py        exit 0 when prototype 3 shows both holes and prototype 4 shows neither

RED 1 (the review, "first three changes", 1): a promptfoo result is read into a copy of
pdf-filler; scripts/fill_form.py is changed; the data file is deleted; --write and --check run.
RED 2 (the same section): in skill mode, a grader file is edited after the run, and a case that
only named a node reads as a pass, 58% to 75%, with the same results file.

A delete is never run here. Where the reviewer deleted the data file, this makes a second copy
of the folder that leaves that one file out: the same files on disk, with no delete.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
P3 = HERE / "prototype-3"            # round 6's files: its coverage.py is proto_cov.py here, and tmap.py names no verifier
NEW = HERE / "proto_cov.py"
SKILL = HERE / "skill-fixtures"      # round 6's made-up plug-in, cases and results
STAMP = "2026-12-21T10-02-11-482Z"
ENV = {"PATH": "/usr/bin:/bin", "LANG": "en_US.UTF-8", "LC_ALL": "C", "TZ": "UTC", "HOME": str(HERE / "scratch/home")}
PIN = "python3 [^\"]*scripts/count_filled\\.py"  # the pattern of the fixture's own ran-the-counter grader


def run(tool: Path, *args: str, cwd: Path) -> tuple[int, str]:
    done = subprocess.run([sys.executable, "-I", "-B", str(tool), *args], cwd=cwd, text=True, capture_output=True, env=ENV)  # -B: no cache file is left
    return done.returncode, (done.stdout + done.stderr).rstrip("\n")


def copy(src: Path, dest: Path, leave_out: tuple[str, ...] = ()) -> Path:
    """A copy of a folder, .git and all, that leaves the named files out."""
    shutil.copytree(src, dest, ignore=lambda here, names: [n for n in names if (Path(here) / n).relative_to(src).as_posix() in leave_out])
    return dest


def first(out: str, *needles: str) -> list[str]:
    """The first line, then each later line or whole note that holds a needle. A note printed
    beside the map is wrapped, so its lines are joined again before it is picked."""
    lines, joined, inside = out.splitlines(), [], False
    for line in lines[1:]:
        if inside and line.startswith("    ") and joined:
            joined[-1] += " " + line.strip()
        else:
            joined.append(line)
        inside = line.startswith("beside the map") or inside and line != ""
    return lines[:1] + [line for line in joined if any(n in line for n in needles)]


def stored(folder: Path, data: str, node: str) -> str:
    try:
        doc = json.loads((folder / data).read_text(encoding="utf-8"))
    except OSError:
        return "no data file"
    check = next(x.get("check") for u in doc["units"] for x in u["nodes"] if x["id"] == node)
    return str((check or {}).get("on")) if check else "no result on the node"


# ---------------------------------------------------------------- RED 1
def red1(work: Path, tool: Path, data: str, today: tuple[str, ...], sample: str | None, say) -> dict:
    """The reviewer's steps, exactly. `sample` None: the pack's own promptfoo sample. Else a
    results file in which the run kept its calls, ran each test twice and kept the hashes."""
    name = f"python3 -I {tool.relative_to(HERE)}"
    a = copy(HERE / "rewalk/repos/pdf-filler", work / "a")
    (a / "promptfoo").mkdir()
    if sample is None:
        shutil.copyfile(HERE / "samples/promptfoo-skill-results.json", a / "promptfoo/results.json")
        say("$ cp samples/promptfoo-skill-results.json a/promptfoo/results.json")
    else:
        (a / "promptfoo/promptfooconfig.yaml").write_text(
            "# Made up. The case file of the one test: its prompt and its asserts.\nprompts: ['Fill form.pdf from data.json']\n"
            "tests:\n  - description: fills a two-field form and says where the file is\n    assert:\n"
            "      - type: trajectory:tool-args-match\n        value: {name: Bash, args: {command: python scripts/fill_form.py data.json form.pdf}}\n", encoding="utf-8")
        code, out = run(tool, "a", "--hashes", "a/promptfoo/promptfooconfig.yaml", cwd=work)
        kept = json.loads(out)
        say(f"$ {name} a --hashes a/promptfoo/promptfooconfig.yaml      (the run starts: the runner keeps what this prints)")
        say(f"  ... \"script:fill_form.py\": \"{kept['on']['script:fill_form.py']}\" ... \"files\": {json.dumps(kept['files'])}")
        doc = json.loads((HERE / "samples/promptfoo-skill-results.json").read_text(encoding="utf-8"))
        doc["_note"] = ("Made up. As samples/promptfoo-skill-results.json, with three things a real run would add: each test ran "
                        "twice (--repeat 2), each run keeps its calls, and the run kept the hashes that --hashes printed when it started.")
        rows = []
        for i, row in enumerate(doc["results"]["results"]):
            calls = ([{"name": "Bash", "input": {"command": "python scripts/fill_form.py data.json form.pdf"}}] if i == 0 else [])
            rows += [{**row, "testIdx": i, "repeatIndex": r, "response": {"output": "made up", "metadata": {"toolCalls": calls}}} for r in (0, 1)]
        doc["results"]["results"], doc["results"]["stats"]["successes"] = rows, len(rows)
        doc["config"]["metadata"] = {"evals++": {"on": kept["on"], "files": kept["files"]}}
        (a / "promptfoo/results.json").write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
        say("$ (the made-up run ends: a/promptfoo/results.json, two repeats, its calls and those hashes inside)")
    got = {}
    code, out = run(tool, "a", "--write", *today, cwd=work)
    got["read in"] = out.splitlines()[0]
    say(f"$ {name} a --write {' '.join(today)}".rstrip(), *first(out, "fill_form.py", "does not name", "holds no call", "ran once"))
    got["hash before"] = stored(a, data, "script:fill_form.py")
    with open(a / "scripts/fill_form.py", "a", encoding="utf-8") as f:
        f.write("\n# a line added after the result was made\n")
    code, out = run(tool, "a", *today, cwd=work)
    got["after the change"] = out.splitlines()[0]
    say("$ echo '# a line added after the result was made' >> a/scripts/fill_form.py", f"$ {name} a {' '.join(today)}".rstrip(),
        *first(out, "script fill_form.py"))
    b = copy(a, work / "b", leave_out=(data,))
    say(f"$ rm a/{data}        (done here as b: a copy of a that leaves {data} out. No delete is run.)")
    code, out = run(tool, "b", "--write", *today, cwd=work)
    got["after the delete and a write"] = out.splitlines()[0]
    say(f"$ {name} b --write {' '.join(today)}".rstrip(), *first(out, "script fill_form.py"))
    code, out = run(tool, "b", "--check", *today, cwd=work)
    got["check"], got["check exit"] = out.splitlines()[0], code
    say(f"$ {name} b --check {' '.join(today)}".rstrip(), out.splitlines()[0], f"[exit {code}]")
    got["hash after"] = stored(b, data, "script:fill_form.py")
    say(f"the hash stored for script:fill_form.py: {got['hash before']} before the change, {got['hash after']} after the delete and the write")
    return got


# ---------------------------------------------------------------- RED 2
def place(dest: Path, cases: tuple[str, ...]) -> Path:
    plug = dest / "pdf-filler"
    shutil.copytree(SKILL / "pdf-filler", plug)
    for case in cases:
        shutil.copytree(SKILL / "evals" / case, plug / "evals" / case)
    return plug


def edit_grader(plug: Path, say) -> None:
    path = plug / "evals/names-the-count-script/graders/touched-counter.md"
    text = path.read_text(encoding="utf-8")
    assert "input_match: 'count_filled\\.py'" in text
    path.write_text(text.replace("input_match: 'count_filled\\.py'", f"input_match: '{PIN}'"), encoding="utf-8")
    say("$ (edit evals/names-the-count-script/graders/touched-counter.md after the run:",
        f"   input_match: 'count_filled\\.py'  ->  input_match: '{PIN}')")


B = ("fill-a-simple-form", "ignores-a-word-doc", "names-the-count-script")


def red2_old(work: Path, say) -> dict:
    """Prototype 3's skill mode: read_in.py with round 5's tmap.py as its node reader."""
    tool, got = P3 / "read_in.py", {}
    plug = place(work, B + ("count-what-was-filled",))
    shutil.copytree(SKILL / "results" / STAMP, plug / "evals/results" / STAMP)
    flags = [a for c in B for a in ("--case", c)]
    for key in ("before the edit", "after the edit"):
        code, out = run(tool, "pdf-filler", *flags, cwd=work)
        got[key] = next(line for line in out.splitlines() if "nodes hold" in line)
        say(f"$ python3 -I prototype-3/read_in.py pdf-filler {' '.join(flags)}",
            *[line for line in out.splitlines() if "count_filled" in line or "nodes hold" in line or "not counted" in line])
        if key == "before the edit":
            edit_grader(plug, say)
    return got


def red2_new(work: Path, say, cases: tuple[str, ...] = B) -> dict:
    """Prototype 4: the same results file, read by the one module. The run's record is made
    first, as the runner would when the run starts: what --hashes prints, kept beside the results."""
    got = {}
    plug = place(work, cases)
    code, out = run(NEW, "pdf-filler", "--hashes", "pdf-filler/evals", cwd=work)
    say("$ python3 -I proto_cov.py pdf-filler --hashes pdf-filler/evals      (the run starts: the runner keeps what this prints)")
    shutil.copytree(SKILL / "results" / STAMP, plug / "evals/results" / STAMP)
    (plug / "evals/results" / STAMP / "evals++-hashes.json").write_text(out + "\n", encoding="utf-8")
    say(f"$ (the made-up run ends: evals/results/{STAMP}/aggregate-result.json, and evals++-hashes.json beside it:",
        f"   {len(json.loads(out)['on'])} node hashes and {len(json.loads(out)['files'])} case file hashes)")
    for key in ("before the edit", "after the edit"):
        code, out = run(NEW, "pdf-filler", f"--read=pdf-filler/evals/results/{STAMP}", cwd=work)
        got[key] = out.splitlines()[0]
        say(f"$ python3 -I proto_cov.py pdf-filler --read=pdf-filler/evals/results/{STAMP}",
            *first(out, "script count_filled.py", "not counted", "named, not reached"))
        if key == "before the edit":
            edit_grader(plug, say)
    return got


def main() -> int:
    # A git repo cannot hold another repo: the made-up repos ship as streams.
    subprocess.run([sys.executable, "-I", str(HERE / "rewalk/unpack.py")], check=True, capture_output=True)
    runs = HERE / "runs"
    runs.mkdir(exist_ok=True)
    work = runs / f"reds-{1 + max([int(p.name[5:]) for p in runs.glob('reds-[0-9][0-9][0-9]')] or [0]):03d}"
    work.mkdir()
    out: list[str] = []

    def say(*lines: str) -> None:
        out.extend(lines)

    fails = []
    say("# The two reds, replayed", "", f"Written by `reds.py` from real runs in `{work.relative_to(HERE)}/`. Every repo, case and result is made up. "
        "No model was called and no eval ran.", "",
        "Where the reviewer deleted the data file, this makes a copy of the folder that leaves the file out. The files on disk are the same, and no delete is run.",
        "", "## RED 1: deleting the data file lets a stale result hold again", "",
        "The reviewer's steps (the review, \"first three changes\", 1): read the pack's promptfoo sample into a copy of pdf-filler; "
        "change `scripts/fill_form.py`; delete the data file; run `--write`, then `--check`.",
        "", "### Prototype 3 (round 6's tool, as `prototype-3/proto_cov.py`)", "", "```text")
    old = red1(work / "red1-prototype-3", P3 / "proto_cov.py", "evals/coverage.json", ("--today=2026-12-21",), None, say)
    hole = "8%" in old["after the delete and a write"] and old["check exit"] == 0 and old["hash before"] != old["hash after"]
    say("```", "", f"**{'The hole is there' if hole else 'NOT REPRODUCED'}:** the 20 Dec result holds again on the changed file "
        f"(`{old['after the delete and a write'].split(' · ', 2)[2]}`), `--check` exits {old['check exit']}, and the stored hash moved "
        f"from {old['hash before'][:8]} to {old['hash after'][:8]} with no check run. The review saw d8cadb0d move to 163e6805: the same first hash, and another second one, because its added line was another line.", "")
    fails += [] if hole else ["RED 1 did not reproduce on prototype 3"]

    say("### Prototype 4, the same steps and the same sample", "", "```text")
    new = red1(work / "red1-prototype-4-pack-sample", NEW, "evals/cov.json", (), None, say)
    ok = "0%" in new["read in"] and "nodes hold" in new["read in"] and "8%" not in new["after the delete and a write"]
    say("```", "", f"**{'Closed' if ok else 'STILL OPEN'}:** the pack's sample names no content, holds no record of a call and ran once, "
        "so it never holds, before the delete or after it. Nothing is bound by this tool, so there is nothing a delete can bind again.", "")
    fails += [] if ok else ["RED 1: the pack's sample held on prototype 4"]

    say("### Prototype 4, the same steps with a result that can count", "",
        "The same test, as a run would leave it when it keeps what the tool asks for: two repeats, the calls on record, and the hashes "
        "that `--hashes` printed when the run started. The tool reads those hashes. It never writes one.", "", "```text")
    full = red1(work / "red1-prototype-4-bound", NEW, "evals/cov.json", (), "bound", say)
    ok = ("8%" in full["read in"] and "out of date" in full["after the change"] and "out of date" in full["after the delete and a write"]
          and full["hash before"] == full["hash after"])
    say("```", "", f"**{'Closed' if ok else 'STILL OPEN'}:** the result counts while the script is the script it ran on ({full['read in'].split(' · ', 2)[2]}). "
        "After the change it is out of date, and it stays out of date after the delete and the write. The stored hash did not move "
        f"({full['hash before']} both times): it is the run's, and only a new run changes it. `--check` exits {full['check exit']} because the "
        "written map now says out of date, which is true of these files. Whether CI should also fail on out of date is track A's question.", "")
    fails += [] if ok else ["RED 1: the bound result did not behave as stated on prototype 4"]

    say("## RED 2: skill mode counts a case whose grader was edited after the run", "",
        "The reviewer's case: with the cases of row B (two real cases, and one that only names `count_filled.py`) the figure is 58%. "
        "A grader file of the naming case is edited after the run, to the pattern of a grader that watches the call. The results file is not touched.",
        "", "### Prototype 3 (round 6's `read_in.py`, with round 5's `tmap.py` as its node reader)", "", "```text")
    old2 = red2_old(work / "red2-prototype-3", say)
    hole = old2["before the edit"].startswith("7 of 12") and old2["after the edit"].startswith("9 of 12")
    say("```", "", f"**{'The hole is there' if hole else 'NOT REPRODUCED'}:** {old2['before the edit'].split(' · ')[0]} (58%) becomes "
        f"{old2['after the edit'].split(' · ')[0]} (75%) with the same results file. It compared grader names, not grader content.", "")
    fails += [] if hole else ["RED 2 did not reproduce on prototype 3"]

    say("### Prototype 4, the same case", "", "```text")
    new2 = red2_new(work / "red2-prototype-4", say)
    ok = "58%" in new2["before the edit"] and "58%" in new2["after the edit"]
    say("```", "", f"**{'Closed' if ok else 'STILL OPEN'}:** 58% before the edit and 58% after it. The run hashed every file of each case when it "
        "started. The edited case's files are no longer those files, so the case is not counted, and the line says which file changed.", "")
    fails += [] if ok else [f"RED 2: prototype 4 gave {new2['before the edit']} then {new2['after the edit']}"]

    say("## What the test checks", "", "| | prototype 3 | prototype 4 |", "|---|---|---|",
        f"| RED 1, after the delete and a write | {old['after the delete and a write'].split(' · ', 2)[2]} | {full['after the delete and a write'].split(' · ', 2)[2]} |",
        f"| RED 1, the stored hash | moved, {old['hash before'][:8]} to {old['hash after'][:8]} | did not move, {full['hash before']} |",
        f"| RED 2, after the grader edit | {old2['after the edit'].split(' · ')[0]} (75%) | {new2['after the edit'].split(' · ', 2)[2]} |", "",
        ("PASS: prototype 3 shows both holes, and prototype 4 shows neither." if not fails else "FAIL: " + "; ".join(fails)))
    text = "\n".join(out) + "\n"
    Path(os.environ.get("REDS_OUT") or HERE).joinpath("REDS.md").write_text(text, encoding="utf-8")  # a replay of the build keeps its pages apart
    (work / "REDS.md").write_text(text, encoding="utf-8")
    print(text)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
