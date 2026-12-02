"""Refuse secrets and personal data anywhere in this repository's history.

Scans every file version reachable from any ref. Prints one line per finding (the kind,
the commit and the path, never the matched text) and exits 1; exits 0 when clean.
  --commits    also scan every commit's author, committer and message
  --deny FILE  also refuse these words, one per line; keep the file outside the repo
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

# Each vendor's published key prefix, then enough key-like characters that prose cannot match.
PATTERNS = {
    "private key": r"-----BEGIN (?:\w+ )*PRIVATE KEY-----",
    "sk- key": r"\bsk-[\w-]{20,}",
    "GitHub token": r"\b(?:gh[oprsu]_\w{30,}|github_pat_\w{30,})",
    "GitLab token": r"\bglpat-[\w-]{20,}",
    "Slack token": r"\b(?:xox[abeprs]|xapp)-[\w-]{12,}",
    "AWS key": r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b",
    "Google key": r"\bAIza[\w-]{35}",
    "JWT": r"\beyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]{10,}",
    "email": r"\b[\w.%+-]+@[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,}\b",
    # Split so this file does not match itself.
    "home path": r"(?:/" + r"Users|/" + r"home)/[A-Za-z0-9._-]+|[A-Za-z]:\\" + r"Users\\",
}


def git(*args: str, stdin: bytes = b"") -> bytes:
    return subprocess.run(["git", *args], input=stdin, capture_output=True, check=True).stdout


def compile_rules(deny: Path | None) -> dict[str, re.Pattern[str]]:
    rules = {kind: re.compile(p) for kind, p in PATTERNS.items()}
    if deny:
        words = [w.strip() for w in deny.read_text().splitlines() if w.strip()]
        if words:
            alts = "|".join(re.escape(w) for w in words)
            rules["denied word"] = re.compile(rf"(?i)(?<![A-Za-z0-9])(?:{alts})(?![A-Za-z0-9])")
    return rules


def hits(rules: dict[str, re.Pattern[str]], text: str) -> list[tuple[str, int]]:
    found = []
    for n, line in enumerate(text.splitlines(), 1):
        found += [(kind, n) for kind, r in rules.items() if r.search(line)]
    return found


def scan_files(rules: dict[str, re.Pattern[str]]) -> tuple[list[str], int]:
    paths: dict[str, str] = {}
    for line in git("rev-list", "--objects", "--all").decode().splitlines():
        sha, _, path = line.partition(" ")
        if path:
            paths.setdefault(sha, path)
    kinds = git(
        "cat-file", "--batch-check=%(objectname) %(objecttype)", stdin="\n".join(paths).encode()
    )
    blobs = [s for s, t in (ln.split() for ln in kinds.decode().splitlines()) if t == "blob"]
    out = []
    for sha in blobs:
        data = git("cat-file", "blob", sha)
        if b"\0" in data:
            continue
        for kind, n in hits(rules, data.decode("utf-8", "replace")):
            out.append(f"{kind}: {paths[sha]}:{n} (blob {sha[:10]})")
    return out, len(blobs)


def scan_commits(rules: dict[str, re.Pattern[str]]) -> tuple[list[str], int]:
    log = git("log", "--all", "--format=%H%x00%an <%ae>%x00%cn <%ce>%x00%B%x1e").decode()
    out = []
    entries = [e for e in log.split("\x1e") if e.strip()]
    for entry in entries:
        sha, author, committer, message = entry.strip().split("\x00", 3)
        for field, text in (("author", author), ("committer", committer), ("message", message)):
            out += [f"{kind}: commit {sha[:10]} {field}" for kind, _ in hits(rules, text)]
    return out, len(entries)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--commits", action="store_true")
    ap.add_argument("--deny", type=Path)
    args = ap.parse_args()
    rules = compile_rules(args.deny)
    findings, files = scan_files(rules)
    commits = 0
    if args.commits:
        more, commits = scan_commits(rules)
        findings += more
    for f in findings:
        print(f)
    refs = len(git("for-each-ref").splitlines())
    print(
        f"scan: {len(findings)} finding(s) in {files} file versions and {commits} commits "
        f"from {refs} refs; rules: {', '.join(rules)}"
    )
    return 1 if findings or not files else 0


if __name__ == "__main__":
    sys.exit(main())
