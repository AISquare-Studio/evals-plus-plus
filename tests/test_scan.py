import subprocess
import sys
from pathlib import Path

import pytest

SCAN = Path(__file__).resolve().parent.parent / "scripts" / "scan.py"
# Built at run time, so this file holds no secret, email or home path of its own.
FAKE_KEY = "sk-" + "a1" * 12
FAKE_EMAIL = "someone" + "@" + "example.com"
FAKE_HOME = "/" + "Users/someone/project"


def git(repo: Path, *args: str) -> None:
    ident = ["-c", "user.name=Test", "-c", "user.email="]
    subprocess.run(["git", *ident, *args], cwd=repo, check=True, capture_output=True)


def scan(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCAN), *args], cwd=repo, capture_output=True, text=True
    )


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    git(tmp_path, "init", "-q")
    (tmp_path / "a.txt").write_text("nothing to see\n")
    git(tmp_path, "add", "a.txt")
    git(tmp_path, "commit", "-q", "-m", "clean")
    return tmp_path


def test_a_clean_repo_passes(repo):
    result = scan(repo, "--commits")
    assert result.returncode == 0, result.stdout
    assert "0 finding(s) in 1 file versions and 1 commits" in result.stdout


@pytest.mark.parametrize(
    ("text", "kind"),
    [(FAKE_KEY, "sk- key"), (FAKE_EMAIL, "email"), (FAKE_HOME, "home path")],
    ids=["key", "email", "home"],
)
def test_a_finding_in_an_old_commit_fails_without_printing_it(repo, text, kind):
    (repo / "b.txt").write_text(f"x\n{text}\n")
    git(repo, "add", "b.txt")
    git(repo, "commit", "-q", "-m", "add")
    git(repo, "rm", "-q", "b.txt")
    git(repo, "commit", "-q", "-m", "remove")
    result = scan(repo)
    assert result.returncode == 1
    assert f"{kind}: b.txt:2" in result.stdout
    assert text not in result.stdout


def test_commits_and_denied_words(repo, tmp_path_factory):
    deny = tmp_path_factory.mktemp("outside") / "deny.txt"
    deny.write_text("xyzzy\n")
    git(repo, "commit", "-q", "--allow-empty", "-m", f"fix, thanks Xyzzy <{FAKE_EMAIL}>")
    assert scan(repo).returncode == 0
    result = scan(repo, "--commits", "--deny", str(deny))
    assert result.returncode == 1
    assert "email: commit" in result.stdout
    assert "denied word: commit" in result.stdout
