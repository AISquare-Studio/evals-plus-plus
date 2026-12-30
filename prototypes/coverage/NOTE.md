# Note: proto_cov.py, prototype 4

**What changed from prototype 3.** Rewalk: 8 fixed, 3 better, 0 still broken. No row is worse.

- **RED 1.** The tool never puts a hash on a result. A result is bound by its source, when the check runs: it names the hash of its node's content and of each case file. One without both never holds. A deleted data file binds nothing again (`REDS.md`).
- **RED 2.** Skill mode counts a case only when each of its files is the file its run hashed at the start.
- **One node reader.** Skill mode is a function of this module (`--read=`). The second data file stays, and carries results read in from the ignored results folder.
- **Rulings.** `RULINGS.md`: green from 80% in one constant; the working label in one constant; day one; the count in the README's alt text; one case and both repeats; out of date by hash only.
- **The bar test** (not in this repo). Below the bar the figure sits on its neutral: a deep blue block, #1a447a, with a white figure, in one constant. The map's first line states the bar after the count: "green from 80%".
- **Yellows.** `YELLOWS.md`: 10 fixed, 3 answered, 1 open.

**Length.** 2,530 lines, up from 1,910. Skill mode moved in: 443 lines, 311 of them copied from round 6's `read_in.py`. The promptfoo reader now reads calls, repeats and hashes. `--hashes`, the repo's own bar and the README's alt text are new. Gone: the age rule, `--today`, the "thin" mark, the first-write binding, the user's git settings.

**Still broken.**

- The four holes, each an expected fail.
- On real repos today the figure is 0%. `canvas.py` on main, `claude plugin eval` and promptfoo write no hash, so no real result names its content yet. That is the price of RED 1's fix, until the engine keeps what `--hashes` prints.
- Assumed, not confirmed on a real file: where a plug-in eval run keeps grader results, and where promptfoo keeps calls and run metadata.
- `--check` exits 0 on a committed map that says "out of date" and matches the files. Whether CI fails there is track A's question.
- A node only a canvas knows needs `made_of` from the engine, or its result never holds.
- A changed script does not age the instruction that runs it. A same-length edit to an unchecked prompt changes no file. `npx tsc` still draws as fetched.
- Light and dark: not confirmed on a code host.

**What I would not ship.**

- What `--hashes` prints, pasted into a result by hand. The tool cannot tell. That is track C.
- The two assumed result shapes, before one real file of each is read.
- The words "green from 80%", before they are read cold. The bar test asked for them and did not read them. Nor did it read the blue block with the dashed line that marks a self-run: it read the block with no dashed line.
- Files named `evals/cov.*`, before the engine team agrees: the engine's own badge is `evals/badge.svg`.
