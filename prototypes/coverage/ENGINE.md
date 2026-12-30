# For the engine team: what a result has to carry, and the split

Beside `NOTE.md`. Nothing here is built in the engine.

## The one change that matters: bind a result where the check runs

The review's first finding was that prototype 3 bound a result to content at its own first write. Prototype 4 binds nothing. So the program that runs a check has to write two things beside each result, when the check runs:

| Written with a result | What it is | Where prototype 4 reads it |
|---|---|---|
| the node's content hash | what `proto_cov.py FOLDER --hashes` prints under `on`, for that node, when the run starts | canvas: `checked_hash` on the step. promptfoo: `config.metadata["evals++"].on`. Plug-in eval: `evals++-hashes.json` beside `aggregate-result.json` |
| the case files' hashes | the same command, under `files`, for the prompt and grader files given to it | canvas: `checked_files` on the step. The other two: `files`, in the same place |

A result without both never holds. Today `canvas.py` on main writes neither, so the first engine change is to call the hash function when a run starts and keep what it returns. Then a result for the same hashes can be reused, and a node whose hash changed is the only one to rerun.

One more key, for a node only the canvas knows (a reply, a hand-off, a tool from a package): `made_of`, the files the engine says the node is made of. The tool hashes those files itself on every run. With no `made_of` the tool cannot see the node's content, and its result never holds.

## The data file

Ruled on 29 Dec: the second data file beside `canvas.json` stays. Prototype 4 writes `evals/cov.json`, schema 3: `units[].nodes[]`, each with `check` (cases, failed, `on`, `files`, date, build, source, from). No state is written: it is worked out on every read. The file also carries results read in from a folder git ignores (`evals/results/`), with the hashes their run kept, so a clone without that folder draws the same map.

Open for the engine team: the engine's own badge is `evals/badge.svg`, and this writes `evals/cov.svg` beside it. One badge in the README is the aim.

## How the one file would split

| Module | Holds today | Lines today |
|---|---|---|
| files | the git file list, read without starting git; the repo's own ignore rules | 187 |
| skill read | SKILL.md into nodes, sample or order, what each node is made of | 265 |
| agent read | the canvas (schema 2); tools, the prompt and scripts from code; tool servers | 159 |
| results | promptfoo (calls, repeats, hashes), and JUnit (read, marks nothing) | 152 |
| plug-in eval | cases, graders and results of `claude plugin eval`, onto the same nodes | 443 |
| state | `settle`, `unbound`, `recorded`, the repo's own bar | about 120, in two places today |
| faces | the map as text (86), the three pictures (273), the README block (105), what is printed (51) | 515 |
| check | `--check` | 104 |
| diff and the command line | `--diff`, `--hashes`, `main` | 104 |

The rest is names, patterns and small helpers. Lines are counted from the file's own section marks. State is the one module every other reads: it should have no file access, so that the hosted read can call it at request time.
