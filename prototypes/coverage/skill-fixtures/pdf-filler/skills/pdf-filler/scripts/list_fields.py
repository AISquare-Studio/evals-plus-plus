#!/usr/bin/env python3
"""Print the names of the text fields in a simple PDF form. Made-up example."""
import re
import sys
from pathlib import Path


def fields(form: bytes) -> list[str]:
    return [m.decode() for m in re.findall(rb"/T \(([^)]*)\)", form)]


if __name__ == "__main__":
    for name in fields(Path(sys.argv[1]).read_bytes()):
        print(name)
