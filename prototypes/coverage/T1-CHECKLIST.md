# T1 checklist

Target T1 of the direction note (section 6): "Skills v0 in the engine". Each "done when" line, marked by `build.py` from the checks of run `runs/004/`, the same run that wrote `DEMO.txt`. Each cites a search string into `DEMO.txt`, not a line number, and the build checks that every string is there.

| Done when | Mark | Search `DEMO.txt` for |
|---|---|---|
| One command prints the map. With `--write` it writes the badge, the map and the README block. `--check` recomputes. | **met** | `--- pdf-filler-good:` and the lines under it; every fixture day has the same check (`the plain run writes nothing, --write writes`). It lives in this one file, not in the engine yet. |
| The 11 maintainer rows pass, with "add a script" fixed. | **partly met** | `REWALK.md`, its first table: 8 fixed, 3 better, 0 still broken; `none is worse than prototype 3`. Partly, because 3 rows are better and not whole: an agent's reply and hand-offs still need the engine, the README block is one line longer than version 2's, and deleting a test file still removes a node, by rule. |
| `--check` catches your three kinds of tampering. | **met** | `--- a hidden node`, `--- an edited figure`, `--- changed node files`, and new here `--- a badge edited by hand`. Each exits 1 and names the node, the figure or the file. |
| Each open hole has a test marked as an expected fail. | **met** | `--- EXPECTED FAIL: a record of a call is the file's own word`; `--- EXPECTED FAIL: who ran it is the repo's word`; `--- EXPECTED FAIL: splitting a section adds a node`; `--- EXPECTED FAIL: a node left out of an agent's own tool list`. All four fail, as expected: the holes are open. |
| The same input gives the same bytes, on the eight public skills and your three made-up repos. | **partly met** | `five files   printed` and the rows under it. Partly, on this run: the public skills folder is not here, so those eight rows did not run. |
| Sample code is not counted as an instruction. | **met** | The made-up probe at `work/reader/sample-or-order      (made up`. Still read wrong: `npx tsc` in a block the line above orders draws as fetched. |
| No key, no network, stdlib only. | **met** | `proto_cov.py imports only the standard library` and `proto_cov.py starts no program`. It reads no environment variable and no clock. |
| The percent form follows 5.1. | **met** | Every rule is checked on every fixture day: `: the badge says `. The alt-text line that prototype 3 met only in part is met: `in the README's alt text, in the first line of the map`. The README's own alt text now holds the count, and changes only when the figure or the count does. |

6 met, 2 partly met, 0 not met. T1 says "in the engine": none of this is in the engine. It is one file the engine team can run and split (`NOTE.md`).
