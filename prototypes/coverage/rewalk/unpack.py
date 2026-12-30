#!/usr/bin/env python3
"""Makes the three made-up repos in repos/ from their streams. A git repo cannot hold another
repo, so each ships as the text `git fast-export --all` wrote, and comes back here with the same
commits, branches and files. Standard library and git. A repo that is already there is left alone.

    python3 rewalk/unpack.py
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

REPOS = Path(__file__).resolve().parent / "repos"
# No git setting of the person running this changes what is made.
ENV = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}


def git(repo: Path, *args: str, data: bytes | None = None) -> None:
    subprocess.run(["git", "-C", str(repo), *args], input=data, capture_output=True, check=True, env=ENV)


def unpack() -> list[str]:
    made = []
    for stream in sorted(REPOS.glob("*.fast-export")):
        repo = stream.with_suffix("")
        if (repo / ".git").is_dir():
            continue
        repo.mkdir(exist_ok=True)
        git(repo, "init", "-q")
        # Paths stay case-sensitive while importing: with core.ignorecase on (the macOS default),
        # a case-only rename in the history is folded and every later commit id changes.
        git(repo, "-c", "core.ignorecase=false", "fast-import", "--quiet", data=stream.read_bytes())
        git(repo, "symbolic-ref", "HEAD", "refs/heads/main")
        git(repo, "reset", "-q", "--hard")
        made.append(repo.name)
    return made


if __name__ == "__main__":
    made = unpack()
    print("unpacked: " + ", ".join(made) if made else "nothing to unpack: every repo is there")
    sys.exit(0)
