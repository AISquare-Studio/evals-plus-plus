#!/usr/bin/env python3
"""Fill the text fields of a simple PDF form. Made-up example: it rewrites field values in place
in a copy of the file and never touches the input."""
import json
import sys
from pathlib import Path


def fill(form: bytes, values: dict) -> bytes:
    for name, value in values.items():
        form = form.replace(f"/T ({name}) /V ()".encode(), f"/T ({name}) /V ({value})".encode())
    return form


def main(argv: list[str]) -> int:
    src, vals, out = (Path(a) for a in argv)
    if out.resolve() == src.resolve():
        print("refusing to write over the input")
        return 2
    values = json.loads(vals.read_text())
    out.write_bytes(fill(src.read_bytes(), values))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
