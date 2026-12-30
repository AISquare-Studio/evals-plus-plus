#!/usr/bin/env python3
"""Picks lines of what a command printed, read from standard input. It stands where the walk
used `sed -n` with several addresses. A line is printed once, in its place, when any rule picks it.

    first N          the first N lines
    from RE          from the first line that matches RE to the end
    block RE         from each line that matches RE to the next empty line
    after RE N       each line that matches RE and the N lines after it
    also RE          each line that matches RE
"""
import re
import sys

text = sys.stdin.read().split("\n")
text = text[:-1] if text and text[-1] == "" else text
args, keep = sys.argv[1:], set()
while args:
    rule, value, args = args[0], args[1], args[2:]
    hits = [i for i, line in enumerate(text) if rule != "first" and re.search(value, line)]
    if rule == "first":
        keep |= set(range(min(int(value), len(text))))
    elif rule == "from" and hits:
        keep |= set(range(hits[0], len(text)))
    elif rule == "block":
        for i in hits:
            end = next((j for j in range(i, len(text)) if text[j] == ""), len(text) - 1)
            keep |= set(range(i, end + 1))
    elif rule == "after":
        more, args = int(args[0]), args[1:]
        for i in hits:
            keep |= set(range(i, min(i + more + 1, len(text))))
    elif rule == "also":
        keep |= set(hits)
print("\n".join(text[i] for i in sorted(keep)))
