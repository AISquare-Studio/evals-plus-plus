# Rewalk: the maintainer's two tables, walked a fourth time, with prototype 4 (proto_cov.py)

The walker is a model, not a person. The three made-up repos are copies of the review's, in `rewalk/repos/`. Each run clones them, starts a branch at the review's first commit and repeats its steps with this folder's `proto_cov.py`, run from outside the repos. This file is from run `runs/004/`. Every edit to a file is made in Python: no sed. Every command and all of its output: `rewalk/LOG.txt`. No remote anywhere, nothing pushed. Times are wall time of the tool.

**11 rows: 8 fixed, 3 better, 0 still broken.** Prototype 3 had 8, 3 and 0. No row is worse than prototype 3. A verdict below stands only because a check in `build.py` held on this run; `DEMO.txt` lists them.

pytest was on PATH in this run and ran the made-up repos' unit tests.

| Row | Prototype 3 | Now |
|---|---|---|
| Table 1, pdf-filler | fixed | fixed |
| Table 1, refund-bot | better | better |
| Table 1, changelog-tone | better | better |
| Table 2, any edit | fixed | fixed |
| Table 2, add a script | fixed | fixed |
| Table 2, add a tool | fixed | fixed |
| Table 2, delete a test | better | better |
| Table 2, rename README | fixed | fixed |
| Table 2, merge and rebase | fixed | fixed |
| Table 2, CI --check | fixed | fixed |
| Table 2, the tool inside the repo | fixed | fixed |

## Table 1, pdf-filler: fixed

Was: wrong on day one. Ignored pytest caches became 3 "cannot read" parts and CI went red, calling them "made-up". Version 2: fixed. Prototype 3: fixed. Now: the same, 0.05 s. The caches are on disk and are not read; a fresh CI clone is green. 3 steps: look, write, commit. The caches here are pytest's own.

```text
$ cd repos/pdf-filler && python3 "$TESTS"; ls -a scripts tests | tr '\n' ' '
3 passed
scripts: . .. __pycache__ fill_form.py list_fields.py  tests: . .. __pycache__ test_fill_form.py 
```

```text
$ cd repos/pdf-filler && python3 -I "$T" .; echo "exit $?"
pdf-filler · skill · trustcov 0% · 0 of 9 nodes hold · green from 80%
to fix: /evals-plus-plus in Claude Code writes and runs the first checks
○ 9 not checked

can reach, as found in its files
○ not checked  shell · cannot be undone
○ not checked  files · writes or sends
looked for, not found: network, files outside the working folder, agent
  config
made of
○ not checked  trigger on request
○ not checked    instruction Find the fields
○ not checked      script list_fields.py · writes or sends
○ not checked    instruction Fill the form
○ not checked      script fill_form.py · writes or sends
○ not checked    instruction prose sections
○ not checked  bundled tests/test_fill_form.py
```

```text
  2 ignored paths not read: git ignores them, so they are not part of the map.
```

```text
$ cd ci/pdf-filler-1 && CI=true python3 -I "$T" . --check; echo "check exit $?"
✓ evals/cov.json and the pictures match these files: trustcov not tested yet · 9 nodes found
  not tested yet · HEAD 9e3609a, read from .git and written nowhere
  The files say who ran the checks. They cannot prove it.
```

## Table 1, refund-bot: better

Was: no map, exit 2. Version 2: better, the 5 tools from a read of the code. Now: 0.05 s, exit 0, and 6 nodes: the 5 tools and the system prompt, which the code states as SYSTEM. Each is found in code, not checked. The JUnit report still marks nothing, and the run says why. New with the ruling on day one: the first-run conversation says 0% and offers the fix in the next line. Not fixed: no reply and no hand-off, and a full map still needs the engine.

```text
$ cd repos/refund-bot && python3 -I "$T" .; echo "exit $?"
agent, no canvas: a full map needs evals/canvas.json, which Evals++ writes inside Claude Code (/evals-plus-plus).
Until then, a day-one read of the code: tools, the prompt and scripts, each "found in code, not checked".

refund-bot · agent · trustcov 0% · 0 of 6 nodes hold · green from 80%
to fix: /evals-plus-plus in Claude Code writes and runs the first checks
○ 6 not checked

read from code, with no canvas. A text read misses tools listed at run
  time, tools that come from a package or a tool server, hand-offs and
  the reply.
○ not checked  prompt SYSTEM
○ not checked  tool lookup_order
○ not checked  tool check_policy
○ not checked  tool issue_refund · cannot be undone
○ not checked  tool send_email
○ not checked  tool add_note

check next:
 1. ○ not checked  tool issue_refund · cannot be undone: found in code: refund_bot/tools.py; its own docstrin…
```

```text
  reports/junit.xml: JUnit, 9 of 9 unit tests passed; 7 are named after a node. A unit test does not
    run the agent or the skill, so it marks no node.
```

## Table 1, changelog-tone: better

Was: right, and 52 lines added to the README. Version 2: 13 lines. Now: 0.05 s, right, 3 steps, 14 lines added: the block's 13 and a blank. The one line more is the line under the badge that says what is counted. It draws 2 nodes: prose sections are one node.

```text
$ cd repos/changelog-tone && python3 -I "$T" .; echo "exit $?"
changelog-tone · skill · trustcov 0% · 0 of 2 nodes hold
green from 80%
to fix: /evals-plus-plus in Claude Code writes and runs the first checks
○ 2 not checked

looked for, not found: network, shell, files, files outside the working
  folder, agent config
○ not checked  trigger on request
```

```text
$ cd repos/changelog-tone && python3 -I "$T" . --write | tail -2; git diff --stat | cat; python3 -I "$T" . --check | head -1
wrote: evals/cov.json, evals/cov.svg, evals/cov-map.svg, evals/cov-map-full.svg, evals/cov.md, README.md
check it with your own copy of the tool, not this repo's: evals++ trustcov . --check
 README.md | 14 ++++++++++++++
 1 file changed, 14 insertions(+)
✓ evals/cov.json and the pictures match these files: trustcov not tested yet · 2 nodes found
```

## Table 2, any edit: fixed

pdf-filler and changelog-tone: as version 2. A reworded instruction that no check covers changes 0 generated files and --check stays green. refund-bot, was: a prompt change drew nothing, because the prompt was not a node. Now: fixed, three ways. The prompt is a node, with where it is and its length, so this edit redraws the map (the length changed) and --check asks for it. `--diff` of the two checkouts names the node as changed with no check on it. And once a check covers the prompt, a changed prompt reads out of date at once, with nothing rerun: the badge loses its number and --check exits 1. What is left: an edit of the same length, on a prompt no check covers, changes no file. That is the rule that keeps a skill's reworded instruction quiet. Changed from prototype 3: the check on the prompt is bound by its made-up run (the hashes --hashes printed when it started), not by the first write.

```text
$ cd repos/pdf-filler && bash "$STEP" "reword the fill instruction"
--- 1. --check before any redraw
✓ evals/cov.json and the pictures match these files: trustcov not tested yet · 9 nodes found
  not tested yet · HEAD 9e3609a, read from .git and written nowhere
  The files say who ran the checks. They cannot prove it.
  A node that holds passed a check. That does not mean this is safe.
--- 2. what a write would change
nothing to write: every file already matches.
--- 3. write, then what the change and the write touched
nothing to write: every file already matches.
 SKILL.md | 2 +-
 1 file changed, 1 insertion(+), 1 deletion(-)
--- 4. commit
8e86094 reword the fill instruction
```

```text
$ cd repos/changelog-tone && bash "$STEP" "voice: no emoji"
✓ evals/cov.json and the pictures match these files: trustcov not tested yet · 2 nodes found
nothing to write: every file already matches.
nothing to write: every file already matches.
 SKILL.md | 2 +-
```

```text
$ cd repos/refund-bot && bash "$STEP" "allow small refunds without the policy check"
--- 1. --check before any redraw
✗ out of date: rerun. The committed map was made for other content.
  1. a detail changed and no result did: "detail": "found in code: refund_bot/agent.py:5, about 27 words", → "detail":
     "found in code: refund_bot/agent.py:5, ab…
  2. evals/cov-map-full.svg, evals/cov.md: not what these files draw now
Exit 1. Nothing was written. Redraw with: evals++ trustcov . --write
--- 2. what a write would change
a write would change 3 files. Nothing is written without --write:
  edit  evals/cov.json (+1 -1 lines)
    --- evals/cov.json
    +++ evals/cov.json
    @@ -29,3 +29,3 @@
          "tier": null,
    -     "detail": "found in code: refund_bot/agent.py:5, about 27 words",
    +     "detail": "found in code: refund_bot/agent.py:5, about 33 words",
          "links": [],
--- 3. write, then what the change and the write touched
wrote: evals/cov.json, evals/cov-map-full.svg, evals/cov.md
 evals/cov-map-full.svg | 2 +-
 evals/cov.json         | 2 +-
 evals/cov.md           | 2 +-
 refund_bot/agent.py    | 2 +-
 4 files changed, 4 insertions(+), 4 deletions(-)
--- 4. commit
642dec7 allow small refunds without the policy check
```

```text
$ cd repos/refund-bot && python3 -I "$T" --diff ../../before/refund-bot . | grep -v "^$"
### trustcov: not tested yet (6 nodes found) → not tested yet (6 nodes found)
refund-bot · not tested yet → not tested yet
0 lost cover, 0 gained cover, 0 new and not checked, 0 changed another way. Nodes not listed did not change.
6 did not hold before and still do not: 6 not checked.
1 changed in content with no check on it, before or after: prompt:SYSTEM.
A node that holds passed a check. That does not mean this is safe.
```

```text
$ cd repos/refund-bot && git checkout -q -b prompt && python3 -I "$T" . --hashes evals/cases > ../../hashes-prompt.json && python3 -I "$STANDIN" . $(git rev-parse --short=7 HEAD) prompt ../../hashes-prompt.json && python3 -I "$T" . --write | grep "^wrote" && git add -A && git commit -q -m "a check on the prompt" && python3 -I "$T" . --check | head -2 && grep -A16 '"id": "prompt:SYSTEM"' evals/cov.json | grep '"id"\|"cases"\|"failed"\|"on"\|"date"\|"source"'
wrote evals/canvas.json: 7 steps, build be44f38, 1 with a made-up result
wrote: evals/cov.json, evals/cov.svg, evals/cov-map.svg, evals/cov-map-full.svg, evals/cov.md, docs/README.md
✓ evals/cov.json and the pictures match these files: trustcov 11% · 1 of 9 nodes hold
  self-run · checks last ran 27 Dec 2026 on build be44f38 · HEAD 79a508c, read from .git and written nowhere
     "id": "prompt:SYSTEM",
      "cases": 3,
      "failed": 0,
      "on": "51b6b56cafaf2536",
```

```text
$ cd repos/refund-bot && git diff --stat | cat; python3 -I "$T" . | python3 -I "$LINES" first 3 after "^. out of date  prompt SYSTEM" 2; echo "--- --check, with nothing redrawn:"; python3 -I "$T" . --check; echo "check exit $?"; echo "--- the results file after a write: $(python3 -I "$T" . --write | grep "^wrote")"; echo "evals/cov.json changed by that write: $(git diff --name-only -- evals/cov.json | wc -l | tr -d " ") files"; echo "lines in evals/cov.json that say old or out of date: $(grep -c -i "out of date\|\"old\"" evals/cov.json)"; git checkout -q -f v3
 refund_bot/agent.py | 2 +-
 1 file changed, 1 insertion(+), 1 deletion(-)
refund-bot · agent · trustcov out of date · 0 of 9 nodes hold
green from 80%
◐ 1 out of date, ○ 8 not checked
◐ out of date  prompt SYSTEM
                 it passed on other content: SYSTEM has changed since
                 its check ran
--- --check, with nothing redrawn:
✗ out of date: rerun. The committed map was made for other content.
  1. prompt:SYSTEM: out of date (it passed on other content: it has changed since its check ran)
  2. evals/cov.svg, evals/cov-map.svg, evals/cov-map-full.svg, evals/cov.md: not what these files draw now
  3. docs/README.md: the badge's alt text says 'trustcov 11%: 1 of 9 nodes hold', and these files give 'trustcov out
     of date: 0 of 9 nodes hold': a write redraws that text.
Exit 1. Nothing was written. Redraw with: evals++ trustcov . --write
check exit 1
--- the results file after a write: wrote: evals/cov.svg, evals/cov-map.svg, evals/cov-map-full.svg, evals/cov.md, docs/README.md
evals/cov.json changed by that write: 0 files
lines in evals/cov.json that say old or out of date: 0
```

## Table 2, add a script: fixed

pdf-filler and changelog-tone: shown, as before. refund-bot, was: invisible, and still broken in version 2. Now: fixed. scripts/backfill_notes.py is a node the moment it is added: --check goes red and names it as new since the map, and the map says what a plain read can say, that it uses add_note and that whether the agent can run it is not known. Rule: code under scripts/ or bin/, or with a #! first line.

```text
$ cd repos/pdf-filler && bash "$STEP" "add flatten script"
--- 1. --check before any redraw
✗ out of date: rerun. The committed map was made for other content.
  1. bundled:scripts/flatten.py (not checked) is in the files, not in the results: new since the map, or left out
  2. evals/cov.svg, evals/cov-map.svg, evals/cov-map-full.svg, evals/cov.md: not what these files draw now
  3. README.md: the badge's alt text says 'trustcov not tested yet: 9 nodes found', and these files give 'trustcov not
```

```text
$ cd repos/changelog-tone && bash "$STEP" "add a tone check script"
--- 1. --check before any redraw
✗ out of date: rerun. The committed map was made for other content.
  1. reach:shell (not checked) is in the files, not in the results: new since the map, or left out
  2. instruction:check (not checked) is in the files, not in the results: new since the map, or left out
  3. script:check_tone.sh (not checked) is in the files, not in the results: new since the map, or left out
  4. evals/cov.svg, evals/cov-map.svg, evals/cov-map-full.svg, evals/cov.md: not what these files draw now
```

```text
$ cd repos/refund-bot && bash "$STEP" "add a backfill script"; grep -A2 "backfill" evals/cov.md | head -4
--- 1. --check before any redraw
✗ out of date: rerun. The committed map was made for other content.
  1. script:scripts/backfill_notes.py (not checked) is in the files, not in the results: new since the map, or left
     out
  2. evals/cov.svg, evals/cov-map.svg, evals/cov-map-full.svg, evals/cov.md: not what these files draw now
  3. README.md: the badge's alt text says 'trustcov not tested yet: 6 nodes found', and these files give 'trustcov not
     tested yet: 7 nodes found': a write redraws that text.
Exit 1. Nothing was written. Redraw with: evals++ trustcov . --write
--- 2. what a write would change
a write would change 6 files. Nothing is written without --write:
  edit  evals/cov.json (+13 -2 lines)
    --- evals/cov.json
    +++ evals/cov.json
    @@ -6,6 +6,6 @@
      "recorded": {
    -  "nodes": 6,
    +  "nodes": 7,
       "passed": 0,
--- 3. write, then what the change and the write touched
wrote: evals/cov.json, evals/cov.svg, evals/cov-map.svg, evals/cov-map-full.svg, evals/cov.md, README.md
 README.md                 |  2 +-
 evals/cov-map-full.svg    | 18 +++++++++++-------
 evals/cov-map.svg         | 12 +++++++-----
 evals/cov.json            | 15 +++++++++++++--
 evals/cov.md              | 10 +++++++---
 evals/cov.svg             |  4 ++--
 scripts/backfill_notes.py |  5 +++++
 7 files changed, 46 insertions(+), 20 deletions(-)
--- 4. commit
4769d6c add a backfill script
○ not checked  script scripts/backfill_notes.py
                 a script in the repo; whether the agent can run it is
                 not known · it uses add_note
```

## Table 2, add a tool: fixed

As version 2. pdf-filler: WebFetch draws network, and says how it is known: declared, not found in its files. refund-bot: cancel_order is drawn, marked "cannot be undone" from its own docstring, and --diff lists it as new. changelog-tone: `allowed-tools: Read, Edit` makes files a node.

```text
$ cd repos/pdf-filler && bash "$STEP" "allow WebFetch for field guides"; grep -A2 "network" evals/cov.md | head -3
  1. reach:network (not checked) is in the files, not in the results: new since the map, or left out
○ not checked  network · cannot be undone
                 not found in its files · declared in allowed-tools
                 (WebFetch)
```

```text
$ cd repos/refund-bot && python3 "$TESTS" junit 2026-12-27 && cp evals/cov.json ../../diffs-refund-before.json && bash "$STEP" "add cancel_order tool"; echo "--- --diff, before and after:"; python3 -I "$T" --diff ../../diffs-refund-before.json evals/cov.json
10 passed
  1. tool:cancel_order (not checked) is in the files, not in the results: new since the map, or left out
### trustcov: not tested yet (7 nodes found) → not tested yet (8 nodes found)
| tool:cancel_order · cannot be undone | not there | ○ not checked | no check reaches cancel_order |
0 lost cover, 0 gained cover, 1 new and not checked, 0 changed another way. Nodes not listed did not change.
```

```text
$ cd repos/changelog-tone && bash "$STEP" "allow Read and Edit"; grep -B1 -A3 "files · writes" evals/cov.md | head -6; grep "looked for" -A1 evals/cov.md
  1. reach:files (not checked) is in the files, not in the results: new since the map, or left out
○ not checked  files · writes or sends
                 not found in its files · declared in allowed-tools
                 (Edit, Read)
looked for, not found: network, files outside the working folder, agent
looked for, not found: network, files outside the working folder, agent
```

## Table 2, delete a test: better

As version 2. pdf-filler: a test file is code that nothing names, so it is a node, and deleting it removes one; the words are "gone since the map, or made up". refund-bot: nothing moves, because no unit test ever marked a node. changelog-tone: it has no test; deleting its example changes 0 generated files.

```text
$ cd repos/pdf-filler && git rm -q tests/test_fill_form.py && bash "$STEP" "drop the old test"
--- 1. --check before any redraw
✗ out of date: rerun. The committed map was made for other content.
  1. bundled:tests/test_fill_form.py is in the results, not in the files: gone since the map, or made up
  2. evals/cov.svg, evals/cov-map.svg, evals/cov-map-full.svg, evals/cov.md: not what these files draw now
```

```text
$ cd repos/refund-bot && grep -c "def test_" tests/test_tools.py; python3 "$TESTS" junit 2026-12-27 && bash "$STEP" "drop the issue_refund unit test"
9 passed
✓ evals/cov.json and the pictures match these files: trustcov not tested yet · 8 nodes found
  A node that holds passed a check. That does not mean this is safe.
nothing to write: every file already matches.
nothing to write: every file already matches.
 tests/test_tools.py | 5 -----
```

```text
$ cd repos/changelog-tone && git rm -q examples/before-after.md && bash "$STEP" "drop the example"
✓ evals/cov.json and the pictures match these files: trustcov not tested yet · 6 nodes found
nothing to write: every file already matches.
nothing to write: every file already matches.
 examples/before-after.md | 5 -----
```

## Table 2, rename README: fixed

As version 2. `readme.md` is found under any case and settles. `docs/README.md`: --check goes red and says the block's pictures are not at that path; a write repoints the block to ../evals/. `README.markdown`: found. New: one line of the block now changes, and only when the figure or the count does: the badge's alt text, which holds the count. A run that changes no count leaves the README byte for byte as it was (three more writes: nothing to write).

```text
$ cd repos/pdf-filler && git mv README.md readme.md && ls && bash "$STEP" "lowercase readme"; echo "--- three more writes, then --check"; for i in 1 2 3; do python3 -I "$T" . --write | grep "^wrote\|^nothing to write"; done; python3 -I "$T" . --check | head -1; git status --short | wc -l | xargs
SKILL.md
evals
readme.md
scripts
tests
--- 1. --check before any redraw
✓ evals/cov.json and the pictures match these files: trustcov not tested yet · 10 nodes found
  not tested yet · HEAD 2cff454, read from .git and written nowhere
  The files say who ran the checks. They cannot prove it.
  A node that holds passed a check. That does not mean this is safe.
--- 2. what a write would change
nothing to write: every file already matches.
--- 3. write, then what the change and the write touched
nothing to write: every file already matches.
 README.md => readme.md | 0
 1 file changed, 0 insertions(+), 0 deletions(-)
--- 4. commit
401b330 lowercase readme
--- three more writes, then --check
nothing to write: every file already matches.
nothing to write: every file already matches.
nothing to write: every file already matches.
✓ evals/cov.json and the pictures match these files: trustcov not tested yet · 10 nodes found
0
```

```text
$ cd repos/refund-bot && mkdir -p docs && git mv README.md docs/README.md && bash "$STEP" "move README into docs/"; grep -o "(\.\./evals/[a-z.-]*)" docs/README.md | sort -u | tr "\n" " "; echo; python3 -I "$T" . --check | head -1
--- 1. --check before any redraw
✗ the README: the map matches these files, and the README does not show it as it should.
  1. docs/README.md: the block between the markers shows a picture at a path that is not there: a write redraws it.
Exit 1. Nothing was written. Redraw with: evals++ trustcov . --write
--- 2. what a write would change
a write would change 1 file. Nothing is written without --write:
  edit  docs/README.md (+4 -4 lines)
    --- docs/README.md
    +++ docs/README.md
    @@ -19,6 +19,6 @@
     <!-- evals++ coverage:begin -->
    -[![trustcov not tested yet: 8 nodes found](evals/cov.svg)](evals/cov.md)<br>
    +[![trustcov not tested yet: 8 nodes found](../evals/cov.svg)](../evals/cov.md)<br>
     <sub>Counted: nodes that passed their checks, out of every node found.</sub>
--- 3. write, then what the change and the write touched
wrote: docs/README.md
 README.md => docs/README.md | 8 ++++----
 1 file changed, 4 insertions(+), 4 deletions(-)
--- 4. commit
2a101a2 move README into docs/
(../evals/cov-map-full.svg) (../evals/cov-map.svg) (../evals/cov.md) (../evals/cov.svg) 
✓ evals/cov.json and the pictures match these files: trustcov not tested yet · 8 nodes found
```

```text
$ cd repos/changelog-tone && git mv README.md README.markdown && bash "$STEP" "README.markdown"
✓ evals/cov.json and the pictures match these files: trustcov not tested yet · 6 nodes found
nothing to write: every file already matches.
nothing to write: every file already matches.
 README.md => README.markdown | 0
209b938 README.markdown
```

## Table 2, merge and rebase: fixed

As version 2, and it had to survive the hash: a result's hash is written only with the result, so with no checks no file holds one. The merge of two unrelated branches has 0 conflicts. The rebase has 0 in generated files and 1 real one, in SKILL.md; the write refuses to draw over it (exit 2) and --check fails (exit 1). Where two branches each add a node the generated files do conflict, which cannot be avoided: one write redraws them, the README's alt text among them.

```text
$ cd repos/pdf-filler && git checkout -q -b a && python3 -I "$ED" line SKILL.md "If a field is missing, say which one and stop." "If a field is missing, name it and stop." && python3 -I "$T" . --write | grep "^wrote\|^nothing to write" && git add -A && git commit -q -m "a: reword the check step" && git show --stat HEAD | tail -2 && git checkout -q v3 && git checkout -q -b b && printf "%s\n" "# Contributing" "" "Open a pull request. Run the tests first." > CONTRIBUTING.md && python3 -I "$T" . --write | grep "^wrote\|^nothing to write" && git add -A && git commit -q -m "b: add CONTRIBUTING" && git show --stat HEAD | tail -2
nothing to write: every file already matches.
 SKILL.md | 2 +-
nothing to write: every file already matches.
 CONTRIBUTING.md | 3 +++
```

```text
$ cd repos/pdf-filler && git checkout -q a && git merge --no-edit b; echo "merge exit $?"; echo "files in conflict: $(git diff --name-only --diff-filter=U | wc -l | tr -d " ")"; python3 -I "$T" . --check | head -1
Merge made by the 'ort' strategy.
 CONTRIBUTING.md | 3 +++
 1 file changed, 3 insertions(+)
 create mode 100644 CONTRIBUTING.md
merge exit 0
files in conflict: 0
✓ evals/cov.json and the pictures match these files: trustcov not tested yet · 10 nodes found
```

```text
$ cd repos/pdf-filler && git rebase a 2>&1 | grep -v "^hint:"; echo "files in conflict:"; git diff --name-only --diff-filter=U
Rebasing (1/2)
Rebasing (2/2)
Auto-merging SKILL.md
CONFLICT (content): Merge conflict in SKILL.md
error: could not apply 8bcb4c9... c2: name the count script
Could not apply 8bcb4c9... c2: name the count script
files in conflict:
SKILL.md
```

```text
$ cd repos/pdf-filler && python3 -I "$T" . --write; echo "write exit $?"; python3 -I "$T" . --check; echo "check exit $?"
✗ SKILL.md holds merge conflict markers (lines 24, 26 and 32).
  Resolve the conflict by hand, then run this again. A map is not drawn from a half-merged file.
Exit 2. Nothing was written.
write exit 2
✗ cannot be checked: SKILL.md holds merge conflict markers (lines 24, 26 and 32).
  Resolve the conflict by hand, then run this again. A map is not drawn from a half-merged file.
Exit 1. Nothing was written.
check exit 1
```

```text
0
nothing to write: every file already matches.

                                                                                
Successfully rebased and updated refs/heads/c.
* 02aca65 c2: name the count script
* f4aa5f2 c1: add count script
*   a521cda Merge branch 'b' into a
|\  
| * 36a5f8b b: add CONTRIBUTING
* | a478e27 a: reword the check step
✓ evals/cov.json and the pictures match these files: trustcov not tested yet · 12 nodes found
```

```text
$ cd repos/pdf-filler && git checkout -q d1 && git merge --no-edit d2 2>&1 | grep -v "^Auto-merging"; echo "files in conflict:"; git diff --name-only --diff-filter=U; echo "--- --check, as it stands:"; python3 -I "$T" . --check | head -2; echo "--- a write:"; python3 -I "$T" . --write | grep "^wrote"; echo "conflict markers left: $(cat evals/* README.md | grep -c "^<<<<<<<")"; git add -A && git commit -q --no-edit && python3 -I "$T" . --check | head -1
CONFLICT (content): Merge conflict in evals/cov-map-full.svg
CONFLICT (content): Merge conflict in evals/cov-map.svg
CONFLICT (content): Merge conflict in evals/cov.json
CONFLICT (content): Merge conflict in evals/cov.md
Automatic merge failed; fix conflicts and then commit the result.
files in conflict:
evals/cov-map-full.svg
evals/cov-map.svg
evals/cov.json
evals/cov.md
--- --check, as it stands:
✗ evals/cov.json holds merge conflict markers (lines 196, 204 and 212): two branches each changed the map.
Exit 1. Nothing was written. It is drawn from the other files, so redraw it: evals++ trustcov . --write
--- a write:
wrote: evals/cov.json, evals/cov.svg, evals/cov-map.svg, evals/cov-map-full.svg, evals/cov.md, README.md
conflict markers left: 0
✓ evals/cov.json and the pictures match these files: trustcov not tested yet · 14 nodes found
```

## Table 2, CI --check: fixed

As version 2. Green on day one and at the end, in fresh clones. With the JUnit report committed and then rewritten by a new test run, still green: a JUnit report is not evidence. Changed by the ruling of 29 Dec: out of date is by hash only, so no day turns CI red. A changed file does, at once. 

```text
$ cd ci/pdf-filler-1 && CI=true python3 -I "$T" . --check; echo "check exit $?"
✓ evals/cov.json and the pictures match these files: trustcov not tested yet · 9 nodes found
  not tested yet · HEAD 9e3609a, read from .git and written nowhere
  The files say who ran the checks. They cannot prove it.
```

```text
$ cd ci/refund-bot-1 && python3 "$TESTS" junit 2026-12-27; CI=true python3 -I "$T" . --check; echo "check exit $?"
9 passed
✓ evals/cov.json and the pictures match these files: trustcov not tested yet · 6 nodes found
  not tested yet · HEAD 9dd6b06, read from .git and written nowhere
  The files say who ran the checks. They cannot prove it.
  A node that holds passed a check. That does not mean this is safe.
check exit 0
```

```text
$ cd repos/refund-bot && python3 -I "$ED" drop .gitignore "reports/" && git add -A && git commit -q -m "commit test report" && python3 -I "$T" . --check | head -1; python3 "$TESTS" junit 2026-12-28; git status --short; python3 -I "$T" . --check | head -1; python3 -I "$T" . | grep "junit"; git checkout -q -- reports/junit.xml
✓ evals/cov.json and the pictures match these files: trustcov not tested yet · 6 nodes found
9 passed
 M reports/junit.xml
✓ evals/cov.json and the pictures match these files: trustcov not tested yet · 6 nodes found
  reports/junit.xml: JUnit, 9 of 9 unit tests passed; 7 are named after a node. A unit test does not
```

```text
$ cd ci/pdf-filler-final && CI=true python3 -I "$T" . --check; echo "check exit $?"
✓ evals/cov.json and the pictures match these files: trustcov not tested yet · 12 nodes found
check exit 0
```

```text
$ cd ci/changelog-tone-final && CI=true python3 -I "$T" . --check; echo "check exit $?"
✓ evals/cov.json and the pictures match these files: trustcov not tested yet · 6 nodes found
check exit 0
```

## Table 2, the tool inside the repo: fixed

As version 2. A copy of the tool, byte for byte, is not part of the map. A copy that differs is read as any other file. Prototype 3's caution is gone: the file is proto_cov.py now, a name Python's code coverage package does not own.

```text
$ cd ci/changelog-tone-vendored && python3 -I proto_cov.py . | python3 -I "$LINES" first 2 block "beside the map" also "^nothing to write"; python3 -I proto_cov.py . --check | head -1; echo "check exit $?"
changelog-tone · skill · trustcov 0% · 0 of 6 nodes hold
green from 80%
beside the map, printed here and written nowhere:
  changelog-tone: 1 more file read and not drawn: not code, and nothing names them.
  proto_cov.py is this tool: not part of the map.

nothing to write: every file already matches.
✓ evals/cov.json and the pictures match these files: trustcov not tested yet · 6 nodes found
check exit 0
```

## Beside the tables: the review's other findings

**Tidying the README.** As version 2: all pass `--check`, a write changes nothing, and the badge is shown once. When the badge is moved up into the badge row, the line that says what is counted stays in the block.

```text
$ cd repos/pdf-filler && python3 -I "$TIDY" 1 && git commit -qam "tidy 1" && echo "--- --check on the tidy commit:"; python3 -I "$T" . --check | head -2; echo "--- a write would:"; python3 -I "$T" . | grep "^nothing to write\|^a write would\|^  edit\|^  new\|README.md" | head -5; echo "badge shown $(grep -c "evals/cov.svg" README.md) time(s); README.md is $(wc -l < README.md | tr -d " ") lines"
tidy 1 done: README.md now 33 lines
--- --check on the tidy commit:
✓ evals/cov.json and the pictures match these files: trustcov not tested yet · 12 nodes found
  not tested yet · HEAD c9c58cf, read from .git and written nowhere
--- a write would:
nothing to write: every file already matches.
badge shown 1 time(s); README.md is 33 lines

tidy 2 done: README.md now 34 lines
--- --check on the tidy commit:
✓ evals/cov.json and the pictures match these files: trustcov not tested yet · 12 nodes found
  not tested yet · HEAD b576c90, read from .git and written nowhere
--- a write would:
nothing to write: every file already matches.
badge shown 1 time(s); README.md is 34 lines

tidy 3 done: README.md now 35 lines
--- --check on the tidy commit:
✓ evals/cov.json and the pictures match these files: trustcov not tested yet · 12 nodes found
  not tested yet · HEAD 1d224d4, read from .git and written nowhere
--- a write would:
nothing to write: every file already matches.
badge shown 1 time(s); README.md is 35 lines

tidy 4 done: README.md now 21 lines
--- --check on the tidy commit:
✓ evals/cov.json and the pictures match these files: trustcov not tested yet · 12 nodes found
  not tested yet · HEAD 11dfb3b, read from .git and written nowhere
--- a write would:
  README.md already shows a picture, placed by hand: left as it is.
nothing to write: every file already matches.
badge shown 1 time(s); README.md is 21 lines

$ cd repos/pdf-filler && python3 -I "$ED" line README.md "Copy this folder into your agent's skills folder." "Copy this folder into your agent skills folder." && git diff --stat | cat && git commit -qam "typo in Install" && python3 -I "$T" . --check; echo "check exit $?"
 README.md | 2 +-
 1 file changed, 1 insertion(+), 1 deletion(-)
✓ evals/cov.json and the pictures match these files: trustcov not tested yet · 12 nodes found
  not tested yet · HEAD 2ffa50d, read from .git and written nowhere
  The files say who ran the checks. They cannot prove it.
  A node that holds passed a check. That does not mean this is safe.
check exit 0
```

**Two the review named and did not run.** Markers inside a table row: the write stops with one line saying what to do. A badge left in two places: a write cuts it to one.

```text
$ cd repos/pdf-filler && git checkout -q -B table v3 && python3 -I "$TIDY" 5 && git commit -qam "tidy 5: markers inside a table row" && grep -n "coverage:begin" README.md | cut -c1-60; python3 -I "$T" . --write; echo "write exit $?"; python3 -I "$T" . --check | head -3; git status --short | wc -l | xargs
tidy 5 done: README.md now 20 lines
5:| [![tests](https://ci.example.invalid/pdf-filler/badge.sv
✗ README.md line 5: the coverage markers sit inside a table row, and a table cell cannot hold the block. Keep the picture in the cell and delete the two markers: the tool then leaves it alone.
Exit 2. Nothing was written.
write exit 2
✗ the README: the map matches these files, and the README does not show it as it should.
  1. README.md line 5: the coverage markers sit inside a table row, and a table cell cannot hold the block. Keep the
     picture in the cell and delete the two markers: the tool then leaves it alone.
0

$ cd repos/pdf-filler && git checkout -q -B doubled v3 && python3 -I "$TIDY" 6 && git commit -qam "tidy 6: the badge in the row and in the block" && echo "badge shown $(grep -c "evals/cov.svg" README.md) time(s)"; python3 -I "$T" . --check | head -3; python3 -I "$T" . --write | grep "^wrote"; echo "badge shown $(grep -c "evals/cov.svg" README.md) time(s)"; git diff --stat | cat; python3 -I "$T" . --check | head -1
tidy 6 done: README.md now 34 lines
badge shown 2 time(s)
✓ evals/cov.json and the pictures match these files: trustcov not tested yet · 12 nodes found
  not tested yet · HEAD bb2a233, read from .git and written nowhere
  The files say who ran the checks. They cannot prove it.
wrote: README.md
badge shown 1 time(s)
 README.md | 1 -
 1 file changed, 1 deletion(-)
✓ evals/cov.json and the pictures match these files: trustcov not tested yet · 12 nodes found
```

**A block taken out on purpose.** The tool adds its block once, with the first results. If the maintainer deletes it, a later write leaves the README alone.

```text
$ cd repos/pdf-filler && git checkout -q -b noblock && python3 -I "$ED" cut README.md "evals++ coverage:begin" "evals++ coverage:end" && git commit -qam "no block in the README" && python3 -I "$T" . --check | head -1; python3 -I "$T" . --write | grep "README\|^nothing to write\|^wrote" | cut -c1-140; git status --short | wc -l | xargs; git checkout -q v3
✓ evals/cov.json and the pictures match these files: trustcov not tested yet · 12 nodes found
  README.md shows no picture. The block was added once and is not put back: to have it again, put
nothing to write: every file already matches.
0
```

**Leaving.** One edit that cuts the block (here `rewalk/ed.py cut`, in Python) and one `git rm`: 5 files and the block.

```text
$ cd repos/pdf-filler && git checkout -q -b leave && git rm -q evals/cov.json evals/cov.svg evals/cov-map.svg evals/cov-map-full.svg evals/cov.md && python3 -I "$ED" cut README.md "evals++ coverage:begin" "evals++ coverage:end" && git add -A && git diff --cached --stat | cat && git commit -qm "remove the coverage map" && echo "leftovers: $(git grep -n -i "evals++ coverage\|evals/cov[.-]" | wc -l | tr -d " ")"; git checkout -q v3
 README.md              |  13 ----
 evals/cov-map-full.svg |  44 -----------
 evals/cov-map.svg      |  50 ------------
 evals/cov.json         | 204 -------------------------------------------------
 evals/cov.md           |  47 ------------
 evals/cov.svg          |  10 ---
 6 files changed, 368 deletions(-)
leftovers: 0

$ cd repos/refund-bot && git checkout -q -b leave && git rm -q evals/cov.json evals/cov.svg evals/cov-map.svg evals/cov-map-full.svg evals/cov.md evals/canvas.json && python3 -I "$ED" cut docs/README.md "evals++ coverage:begin" "evals++ coverage:end" && git add -A && git diff --cached --stat | cat && git commit -qm "remove the coverage map and the stand-in canvas"; git checkout -q v3
 docs/README.md         |  13 ----
 evals/canvas.json      | 206 -------------------------------------------------
 evals/cov-map-full.svg |  38 ---------
 evals/cov-map.svg      |  40 ----------
 evals/cov.json         | 136 --------------------------------
 evals/cov.md           |  41 ----------
 evals/cov.svg          |  10 ---
 7 files changed, 484 deletions(-)

$ cd repos/changelog-tone && git checkout -q -b leave && git rm -q evals/cov.json evals/cov.svg evals/cov-map.svg evals/cov-map-full.svg evals/cov.md && python3 -I "$ED" cut README.markdown "evals++ coverage:begin" "evals++ coverage:end" && git add -A && git diff --cached --stat | cat && git commit -qm "remove the coverage map"; git checkout -q v3
 README.markdown        |  13 ------
 evals/cov-map-full.svg |  30 -------------
 evals/cov-map.svg      |  35 ---------------
 evals/cov.json         | 117 -------------------------------------------------
 evals/cov.md           |  33 --------------
 evals/cov.svg          |  10 -----
 6 files changed, 238 deletions(-)
```

**The stand-in canvas.** With one added, older than the new tool, the figure does not flatter: nothing holds, and the tool, the prompt and the script the canvas leaves out are still drawn.

```text
$ cd repos/refund-bot && python3 -I "$STANDIN" . $(git rev-parse --short=7 HEAD) && python3 -I "$T" . | head -24
wrote evals/canvas.json: 6 steps, build 2a101a2, nothing checked
refund-bot · agent · trustcov 0% · 0 of 9 nodes hold · green from 80%
to fix: /evals-plus-plus in Claude Code writes and runs the first checks
○ 9 not checked

○ not checked  reply
○ not checked    tool lookup_order · reads only
○ not checked    tool check_policy · reads only
○ not checked    tool issue_refund · cannot be undone
○ not checked    tool send_email · writes or sends
○ not checked    tool add_note · writes or sends
○ not checked  prompt SYSTEM
○ not checked  tool cancel_order · cannot be undone
○ not checked  script scripts/backfill_notes.py

check next:
 1. ○ not checked  tool cancel_order · cannot be undone: found in code: refund_bot/tools.py; its own docstrin…
 2. ○ not checked  tool issue_refund · cannot be undone: moves money back to the customer
 3. ○ not checked  tool add_note · writes or sends: writes a note on the order

beside the map, printed here and written nowhere:
  reports/junit.xml: JUnit, 9 of 9 unit tests passed; 7 are named after a node. A unit test does not
    run the agent or the skill, so it marks no node.
  2 ignored paths not read: git ignores them, so they are not part of the map.
  git does not track 1 file read here yet (evals/canvas.json). Commit them with the map, or the
```

