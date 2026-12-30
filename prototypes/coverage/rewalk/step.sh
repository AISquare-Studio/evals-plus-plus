#!/bin/bash
# One "live with it" step, run inside a made-up repo after a change has been made. It mirrors
# the review's bin/step.sh, with the write made a separate, asked-for act:
#   1. what --check says before any redraw (what CI says when a contributor forgets)
#   2. what a write would change (the run that writes nothing)
#   3. the write, then what the change and the write touched, file by file
#   4. commit, with the message given
# usage: bash "$STEP" "commit message"
# No sed: lines are picked by rewalk/lines.py, so the step reads the same on macOS and Linux.
msg="$1"
echo "--- 1. --check before any redraw"
python3 -I "$T" . --check | head -8
echo "--- 2. what a write would change"
python3 -I "$T" . | python3 -I "$LINES" from '^a write would' also '^nothing to write' | grep -v "^check it with\|^write them" | head -9
echo "--- 3. write, then what the change and the write touched"
python3 -I "$T" . --write | grep "^wrote\|^nothing to write"
git add -A
git diff --cached --stat | cat
echo "--- 4. commit"
git commit -q -m "$msg" && git log --oneline -1
