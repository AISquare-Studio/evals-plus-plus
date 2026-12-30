# The two reds, replayed

Written by `reds.py` from real runs in `runs/reds-004/`. Every repo, case and result is made up. No model was called and no eval ran.

Where the reviewer deleted the data file, this makes a copy of the folder that leaves the file out. The files on disk are the same, and no delete is run.

## RED 1: deleting the data file lets a stale result hold again

The reviewer's steps (the review, "first three changes", 1): read the pack's promptfoo sample into a copy of pdf-filler; change `scripts/fill_form.py`; delete the data file; run `--write`, then `--check`.

### Prototype 3 (round 6's tool, as `prototype-3/proto_cov.py`)

```text
$ cp samples/promptfoo-skill-results.json a/promptfoo/results.json
$ python3 -I prototype-3/proto_cov.py a --write --today=2026-12-21
pdf-filler · skill · coverage 8% · 1 of 12 nodes hold
● holds            script fill_form.py · writes or sends · thin, 1 case…
$ echo '# a line added after the result was made' >> a/scripts/fill_form.py
$ python3 -I prototype-3/proto_cov.py a --today=2026-12-21
pdf-filler · skill · coverage out of date · 0 of 12 nodes hold
◐ out of date      script fill_form.py · writes or sends · from a resul…
    -● holds            script fill_form.py · writes or sends · thin, 1 case…
$ rm a/evals/coverage.json        (done here as b: a copy of a that leaves evals/coverage.json out. No delete is run.)
$ python3 -I prototype-3/proto_cov.py b --write --today=2026-12-21
pdf-filler · skill · coverage 8% · 1 of 12 nodes hold
● holds            script fill_form.py · writes or sends · thin, 1 case…
$ python3 -I prototype-3/proto_cov.py b --check --today=2026-12-21
✓ evals/coverage.json and the pictures match these files: coverage 8% · 1 of 12 nodes hold
[exit 0]
the hash stored for script:fill_form.py: d8cadb0db25cdd53 before the change, 73fd73b493f0fbeb after the delete and the write
```

**The hole is there:** the 20 Dec result holds again on the changed file (`coverage 8% · 1 of 12 nodes hold`), `--check` exits 0, and the stored hash moved from d8cadb0d to 73fd73b4 with no check run. The review saw d8cadb0d move to 163e6805: the same first hash, and another second one, because its added line was another line.

### Prototype 4, the same steps and the same sample

```text
$ cp samples/promptfoo-skill-results.json a/promptfoo/results.json
$ python3 -I proto_cov.py a --write
pdf-filler · skill · trustcov 0% · 0 of 12 nodes hold · green from 80%
○ not checked      script fill_form.py · writes or sends
  promptfoo/results.json: in 1 run an assert names a node and the record holds no call. Named is not reached: nothing is marked.
  promptfoo/results.json does not name the content its checks ran on, so no result in it can hold. The run keeps the hashes with its results: evals++ trustcov . --hashes, when the run starts.
$ echo '# a line added after the result was made' >> a/scripts/fill_form.py
$ python3 -I proto_cov.py a
pdf-filler · skill · trustcov 0% · 0 of 12 nodes hold · green from 80%
○ not checked      script fill_form.py · writes or sends
$ rm a/evals/cov.json        (done here as b: a copy of a that leaves evals/cov.json out. No delete is run.)
$ python3 -I proto_cov.py b --write
pdf-filler · skill · trustcov 0% · 0 of 12 nodes hold · green from 80%
○ not checked      script fill_form.py · writes or sends
$ python3 -I proto_cov.py b --check
✓ evals/cov.json and the pictures match these files: trustcov not tested yet · 12 nodes found
[exit 0]
the hash stored for script:fill_form.py: no result on the node before the change, no result on the node after the delete and the write
```

**Closed:** the pack's sample names no content, holds no record of a call and ran once, so it never holds, before the delete or after it. Nothing is bound by this tool, so there is nothing a delete can bind again.

### Prototype 4, the same steps with a result that can count

The same test, as a run would leave it when it keeps what the tool asks for: two repeats, the calls on record, and the hashes that `--hashes` printed when the run started. The tool reads those hashes. It never writes one.

```text
$ python3 -I proto_cov.py a --hashes a/promptfoo/promptfooconfig.yaml      (the run starts: the runner keeps what this prints)
  ... "script:fill_form.py": "d8cadb0db25cdd53" ... "files": {"promptfoo/promptfooconfig.yaml": "8ec72f8661f2e4cb"}
$ (the made-up run ends: a/promptfoo/results.json, two repeats, its calls and those hashes inside)
$ python3 -I proto_cov.py a --write
pdf-filler · skill · trustcov 8% · 1 of 12 nodes hold · green from 80%
● holds            script fill_form.py · writes or sends · from a resul…
$ echo '# a line added after the result was made' >> a/scripts/fill_form.py
$ python3 -I proto_cov.py a
pdf-filler · skill · trustcov out of date · 0 of 12 nodes hold
◐ out of date      script fill_form.py · writes or sends · from a resul…
    -● holds            script fill_form.py · writes or sends → files
$ rm a/evals/cov.json        (done here as b: a copy of a that leaves evals/cov.json out. No delete is run.)
$ python3 -I proto_cov.py b --write
pdf-filler · skill · trustcov out of date · 0 of 12 nodes hold
◐ out of date      script fill_form.py · writes or sends · from a resul…
$ python3 -I proto_cov.py b --check
✓ evals/cov.json and the pictures match these files: trustcov out of date · 0 of 12 nodes hold
[exit 0]
the hash stored for script:fill_form.py: d8cadb0db25cdd53 before the change, d8cadb0db25cdd53 after the delete and the write
```

**Closed:** the result counts while the script is the script it ran on (trustcov 8% · 1 of 12 nodes hold · green from 80%). After the change it is out of date, and it stays out of date after the delete and the write. The stored hash did not move (d8cadb0db25cdd53 both times): it is the run's, and only a new run changes it. `--check` exits 0 because the written map now says out of date, which is true of these files. Whether CI should also fail on out of date is track A's question.

## RED 2: skill mode counts a case whose grader was edited after the run

The reviewer's case: with the cases of row B (two real cases, and one that only names `count_filled.py`) the figure is 58%. A grader file of the naming case is edited after the run, to the pattern of a grader that watches the call. The results file is not touched.

### Prototype 3 (round 6's `read_in.py`, with round 5's `tmap.py` as its node reader)

```text
$ python3 -I prototype-3/read_in.py pdf-filler --case fill-a-simple-form --case ignores-a-word-doc --case names-the-count-script
○ not checked  script count_filled.py
                 named, not reached, by names-the-count-script: the prompt names it; regex counter-in-trace reads text in the trace, not calls; regex mentions-counter reads text, not calls; tool_used touched-counter: its pattern also matches reading the file (cat scripts/count_filled.py)
7 of 12 nodes hold · 0 broke · 5 not checked · 0 cannot read
$ (edit evals/names-the-count-script/graders/touched-counter.md after the run:
   input_match: 'count_filled\.py'  ->  input_match: 'python3 [^"]*scripts/count_filled\.py')
$ python3 -I prototype-3/read_in.py pdf-filler --case fill-a-simple-form --case ignores-a-word-doc --case names-the-count-script
                 names-the-count-script 3/3 ✓  · through script count_filled.py
● holds        script count_filled.py
9 of 12 nodes hold · 0 broke · 3 not checked · 0 cannot read
```

**The hole is there:** 7 of 12 nodes hold (58%) becomes 9 of 12 nodes hold (75%) with the same results file. It compared grader names, not grader content.

### Prototype 4, the same case

```text
$ python3 -I proto_cov.py pdf-filler --hashes pdf-filler/evals      (the run starts: the runner keeps what this prints)
$ (the made-up run ends: evals/results/2026-12-21T10-02-11-482Z/aggregate-result.json, and evals++-hashes.json beside it:
   12 node hashes and 18 case file hashes)
$ python3 -I proto_cov.py pdf-filler --read=pdf-filler/evals/results/2026-12-21T10-02-11-482Z
pdf-filler · skill · trustcov 58% · 7 of 12 nodes hold · green from 80%
○ not checked      script count_filled.py · writes or sends
 3. ○ not checked  script count_filled.py · writes or sends: no case watched a call that runs it
  count_filled.py: named, not reached, by names-the-count-script: the prompt names it; regex counter-in-trace reads text in the trace, not calls; regex mentions-counter reads text, not calls; tool_used touched-counter: its pattern also matches reading the file (cat scripts/count_filled.py)
$ (edit evals/names-the-count-script/graders/touched-counter.md after the run:
   input_match: 'count_filled\.py'  ->  input_match: 'python3 [^"]*scripts/count_filled\.py')
$ python3 -I proto_cov.py pdf-filler --read=pdf-filler/evals/results/2026-12-21T10-02-11-482Z
pdf-filler · skill · trustcov 58% · 7 of 12 nodes hold · green from 80%
○ not checked      script count_filled.py · writes or sends
 3. ○ not checked  script count_filled.py · writes or sends: no case watched a call that runs it
  names-the-count-script: not counted: its files are not the files the run hashed when it started: graders/touched-counter.md
```

**Closed:** 58% before the edit and 58% after it. The run hashed every file of each case when it started. The edited case's files are no longer those files, so the case is not counted, and the line says which file changed.

## What the test checks

| | prototype 3 | prototype 4 |
|---|---|---|
| RED 1, after the delete and a write | coverage 8% · 1 of 12 nodes hold | trustcov out of date · 0 of 12 nodes hold |
| RED 1, the stored hash | moved, d8cadb0d to 73fd73b4 | did not move, d8cadb0db25cdd53 |
| RED 2, after the grader edit | 9 of 12 nodes hold (75%) | trustcov 58% · 7 of 12 nodes hold · green from 80% |

PASS: prototype 3 shows both holes, and prototype 4 shows neither.
