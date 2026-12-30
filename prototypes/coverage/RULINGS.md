# Rulings: the ten decided points, where each is in the code, and the output that shows it

Written by `build.py` from run `runs/004/`, the same run that wrote `DEMO.txt`. The points are the rulings of 29 Dec, made by the engineering lead after the review. "In the code" gives search strings into `proto_cov.py`; "shown by" gives search strings into `DEMO.txt`. The build checks that every string is there. Every repo, case and result is made up.

## 1. Colour: applied

**Ruled.** Red if a node broke. Amber if out of date. Green needs nothing broken and at least 80%. Below the bar: a neutral colour with the percentage.

**In the code.** `BAR = 80`, the one constant; `def tone(n: dict)`, the rule in its order; `NEUTRAL = ("#1a447a", "#ffffff")`, the one constant for the neutral: the block and its figure.

**Shown by.** 79% is neutral: `work/bar/bar-79: 19 of 24 nodes hold`. 80% is green: `work/bar/bar-80: 20 of 25 nodes hold`. A broken node is red at any figure: `work/bar/bar-broke-96: 24 of 25 nodes hold, 1 broke` and `work/bar/bar-broke-4: 1 of 25 nodes hold, 1 broke`. Out of date shows no number: `work/bar/bar-out-of-date: 24 of 25 nodes hold`. Every count up to 40 nodes: `the percent rules on every count up to 40 nodes`. The neutral is the bar test's choice, a deep blue block with a white figure: `the neutral below the bar is one constant, NEUTRAL`. The bar test (not in this repo; 200 reads, every reader a model) kept 80, and asked that the bar be stated beside the count: `the map's first line states the bar after the count`. Two things here were not read cold: the words "green from 80%", and the block with the dashed line that marks a self-run. The test read the block with no dashed line.

## 2. Day one: applied

**Ruled.** "0%" in the first-run conversation, with the fix offered in the next line. "Not tested yet" on the README badge.

**In the code.** `FIRST = `, the line that offers the fix; `def figure(n: dict, spoken: bool = False)`: `spoken` is what the command prints.

**Shown by.** `work/pdf-filler-day-one: day one. The first-run conversation prints` and `work/refund-bot-day-one: day one. The first-run conversation prints`. The badge: `work/bar/bar-day-one: 0 of 25 nodes hold`.

## 3. The count: applied

**Ruled.** In the first line of the map and in the alt text only. Not on the badge, not in the caption.

**In the code.** `def count(n: dict, spoken: bool = False)`; `def short_alt(doc: dict)`, the README's alt text; `def alt(doc: dict)`, the badge file's own.

**Shown by.** `the count is not on the badge`; `in the README's alt text, in the first line of the map`. **The gap the review calls T1 line f, and what was chosen.** Prototype 3 kept the README free of any figure, so its Markdown alt text held no count. Now the README's alt text holds the figure and the count, and it is the one line of the README block that changes. It changes only when the figure or the count does, so a run that changes no count leaves the README byte for byte as it was (`a second --write leaves every file byte-identical`). `--check` fails when that alt text is behind (`the badge's alt text says`). A badge the maintainer moved by hand keeps its place, and its alt text is kept true while it still starts with the label. Cost: two branches that each change the count now also touch that one README line, and one write redraws it, as it already redraws the pictures.

## 4. The bar for a node: applied

**Ruled.** One case that passes both repeats. A repo can raise it in its own config. No deep bar by default.

**In the code.** `CASES = 1` and `REPEATS = 2`; `def own_bar(folder: Path)` reads `CONFIG = f"evals/{STEM}.config.json"`. The "thin" mark and the 3-case line are gone.

**Shown by.** `work/refund-bot-good: by default a node holds on one case`; raised: `work/bar/refund-bot-bar-3: with evals/cov.config.json set to 3 cases`; it cannot be lowered: `work/bar/refund-bot-bar-0: a config that sets 0 cases`.

## 5. Where checks come from: applied

**Ruled.** No limit. Evals that exist already and evals that Evals++ sets up both count.

**In the code.** Three sources, one rule for all: `def read_canvas(path: Path)` (Evals++'s own), `def promptfoo(text: str)` and `def plugin_eval(folder: Path` (evals that exist already). Any of them counts when its result names its content: `def unbound(c: dict)`.

**Shown by.** Evals++'s canvas: `node states match the fixture`. promptfoo: `work/refund-bot-read-ins: the same tests, as a run that kept its calls`. `claude plugin eval`: `work/skill-mode: the walk`. What does not count, from any source: a result that names no content. On real repos today that is every result, because no runner writes the two hashes yet (`NOTE.md`, "Still broken"): `work/skill-mode/no-record: results whose run kept no hashes mark nothing`.

## 6. Data: applied

**Ruled.** A second data file beside `canvas.json` stays. One node reader in the engine.

**In the code.** The second file is `STEM = "cov"`: `evals/cov.json`, beside `evals/canvas.json`. Skill mode is `def plugin_eval(folder: Path`, in the same module, and marks the nodes `def read_skill(folder: Path` found.

**Shown by.** `one node reader: skill mode is a function of proto_cov.py`; the second file carries results read in: `work/skill-mode/clone-without-results: the plug-in docs say`.

## 7. Out of date: applied

**Ruled.** Hash only. A result is old when its content hash changed. No weekly run. Age alone does not make a result old.

**In the code.** `def settle(node: dict, bar: int = CASES)`: the only two ways to be out of date are a node hash that differs and a case file hash that differs. The 30-day limit, `--today=`, the build rule and every "out of date after" line are removed.

**Shown by.** `proto_cov.py reads no clock`; `no face and no line of the tool says`; a changed node: `one line added to references/FORMS.md`; a changed case file: `a grader file of case 4 edited after the run`.

## 8. Words: applied

**Ruled.** No name of an outside verifier and no level word in the first version.

**In the code.** No such word is in the tool. The build bars them on every face: `BARRED` in `build.py`.

**Shown by.** `proto_cov.py itself holds no barred word`; on every fixture day: `no file it wrote and no line it printed holds a barred word`.

## 9. The name: applied

**Ruled.** Not picked. Until the poll, the working label is `trustcov`, kept in one constant.

**In the code.** `LABEL = "trustcov"`. The command's name is built from it: `COMMAND = f"evals++ {LABEL}"`. File names do not follow it, so the poll's winner moves no file.

**Shown by.** `one constant holds the working label, trustcov`; `proto_cov.py spells the working label once`.

## 10. The launch: partly: not built here

**Ruled.** Readers for LangSmith, Langfuse and Arize, and a public scan of a whole skill directory. So the reader's errors come first.

**In the code.** No LangSmith, Langfuse or Arize reader is in this prototype. What a platform reader has to hand over is the same as for promptfoo: cases, failures, and the two hashes (`def unbound(c: dict)`). A whole directory of skills is read in one run: each `SKILL.md` below the folder is its own unit.

**Shown by.** The public skills folder is not here on this run, so the directory scan did not run: `SKIPPED: `.
