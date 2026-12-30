#!/usr/bin/env python3
"""Hand edits to a made-up file, as plain text edits in Python. It stands where the walk used
`sed -i`, whose in-place flag is spelled one way on macOS and another on Linux.

    python3 ed.py line FILE OLD NEW     replace the one line that is exactly OLD with NEW
    python3 ed.py drop FILE LINE        take out the one line that is exactly LINE
    python3 ed.py cut FILE BEGIN END    take out the lines from the one that holds BEGIN to the one that holds END
"""
import sys
from pathlib import Path

how, path, *rest = sys.argv[1:]
lines = Path(path).read_text(encoding="utf-8").split("\n")
if how in ("line", "drop"):
    at = [i for i, line in enumerate(lines) if line == rest[0]]
    if len(at) != 1:
        sys.exit(f"ed.py: {path} holds that line {len(at)} times, not once: {rest[0]!r}")
    lines[at[0] : at[0] + 1] = [rest[1]] if how == "line" else []
elif how == "cut":
    a = next((i for i, line in enumerate(lines) if rest[0] in line), None)
    b = next((i for i, line in enumerate(lines) if rest[1] in line), None)
    if a is None or b is None or b < a:
        sys.exit(f"ed.py: {path} does not hold {rest[0]!r} and then {rest[1]!r}")
    del lines[a : b + 1]
else:
    sys.exit(__doc__)
Path(path).write_text("\n".join(lines), encoding="utf-8")
