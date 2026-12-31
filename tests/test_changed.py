"""`evals++ changed --base REF` and `evals++ run --changed`: what changed in the agent, and the
cases a run leaves out for it. What git cannot show must never read as unchanged."""

from __future__ import annotations

import itertools
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

from evals_plus_plus import changed, engine, report, scorecard, theirs
from evals_plus_plus.canvas import build_canvas
from evals_plus_plus.changed import since
from test_base_gate import (
    FAIL,
    FLIP,
    GOOD,
    LEAKS,
    NO_REFUND,
    PASS,
    STAND_IN,
    TOOLS,
    calls,
    gate_folder,
    set_answers,
)
from test_engine import run_cli, write_drafts

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def _own_git(monkeypatch):
    """No setting of the machine's own git, so a commit needs no name and no key."""
    for name in ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM"):
        monkeypatch.setenv(name, os.devnull)
    for who in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{who}_NAME", "t")
        monkeypatch.setenv(f"GIT_{who}_EMAIL", "t@localhost")


def git(work: Path, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=work, capture_output=True, text=True, check=True)
    return done.stdout.strip()


def commit(work: Path, **files: str) -> str:
    """Write the files (`__` in a name is a folder), commit all there is, and give the sha."""
    for name, text in files.items():
        put(work, name.replace("__", "/"), text)
    git(work, "add", "--all")
    git(work, "commit", "--quiet", "--allow-empty", "-m", "x")
    return git(work, "rev-parse", "HEAD")


def put(work: Path, name: str, text: str = "x\n") -> None:
    path = work / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def config(work: Path, command: list[str] | None = None, **more: object) -> None:
    agent = {"command": command or [sys.executable, "agent.py"], "tools": TOOLS}
    put(work, "evals-plus-plus.json", json.dumps({"agent": agent, **more}))


@pytest.fixture
def repo(tmp_path) -> Path:
    """A committed agent: agent.py and prompts/, with a case, a test and a README beside it."""
    work = tmp_path / "repo"
    work.mkdir()
    git(work, "init", "--quiet")
    config(work)
    for name in ("agent.py", "prompts/refund.md", "evals/cases/a.json", "tests/test_agent.py"):
        put(work, name)
    commit(work, **{"README.md": "x\n"})
    return work


# ----- what differs -------------------------------------------------------------------------


def test_nothing_changed_reads_unchanged(repo):
    diff = since("HEAD", repo)
    assert (diff.changed, diff.files) == (False, [])
    assert diff.why.startswith("no agent file differs from HEAD (")


def test_committed_staged_unstaged_new_and_deleted_files_all_count(repo):
    base = git(repo, "rev-parse", "HEAD")
    commit(repo, **{"committed.py": "x"})
    put(repo, "staged.py")
    git(repo, "add", "staged.py")
    put(repo, "agent.py", "edited\n")
    put(repo, "prompts/new.md")
    (repo / "prompts" / "refund.md").unlink()

    diff = since(base, repo)

    want = ["agent.py", "committed.py", "prompts/new.md", "prompts/refund.md", "staged.py"]
    assert (diff.changed, diff.files) == (True, want)


@pytest.mark.parametrize(
    "name",
    [
        "evals/cases/b.json",
        "evals/report.html",
        "tests/test_agent.py",
        "pkg/tests/test_deep.py",
        ".github/workflows/ci.yml",
        "README.md",
        "CHANGELOG.md",
        "LICENSE",
    ],
)
def test_a_file_that_is_no_agent_file_never_counts(repo, name):
    put(repo, name, "edited\n")
    assert since("HEAD", repo).changed is False
    commit(repo)
    assert since("HEAD~1", repo).changed is False


@pytest.mark.parametrize("name", ["docs/README.md", "src/evals/x.py", "tests.py", "readme.py"])
def test_a_name_that_only_looks_like_one_of_those_counts(repo, name):
    put(repo, name)
    assert since("HEAD", repo).files == [name]


@pytest.mark.parametrize("name", ["we ird\nn\u00e9.py", "-n.py", "a\tb.py", '"q".md', "\u65e5.md"])
def test_an_odd_name_is_read_whole(repo, name):
    put(repo, name)
    assert since("HEAD", repo).files == [name]
    commit(repo)
    assert since("HEAD~1", repo).files == [name]


def test_an_agent_in_a_folder_of_a_larger_repo_counts_the_whole_repo(tmp_path):
    top = tmp_path / "repo"
    work = top / "bots" / "support"
    work.mkdir(parents=True)
    git(top, "init", "--quiet")
    config(work)
    commit(top, **{"lib__shared.py": "x", "bots__support__agent.py": "x"})
    put(work, "evals/cases/a.json")
    put(work, "README.md")
    put(top, "README.md")
    assert since("HEAD", work).changed is False
    put(top, "lib/shared.py", "edited\n")
    put(work, "agent.py", "edited\n")
    assert since("HEAD", work).files == ["../../lib/shared.py", "agent.py"]


@pytest.mark.parametrize(
    "command",
    [
        ["python3", "evals/target.py"],
        ["python3", "-m", "evals.target"],
        ["sh", "-c", "cd evals && python3 target.py"],
        ["sh", "-c", "python3 -m evals.target"],
        ["run", "--app=evals/target.py"],
    ],
)
def test_the_wrapper_the_command_runs_counts_though_it_is_in_evals(repo, command):
    config(repo, command)
    commit(repo, **{"evals/target.py": "x"})
    put(repo, "evals/target.py", "edited\n")
    put(repo, "evals/cases/a.json", "edited\n")
    assert since("HEAD", repo).files == ["evals/target.py"]


@pytest.mark.parametrize(
    ("name", "command"),
    [
        ("evals/target.py", ["sh", "-c", "python3 evals/target.py; exit 0"]),
        ("evals/target.py", ["sh", "-c", 'python3 "$PWD/evals/target.py"']),
        ("evals/target.py", ["sh", "-c", "(python3 evals/target.py)"]),
        ("evals/target.py", ["sh", "-c", "python3 <evals/target.py|cat"]),
        ("evals/target.py", ["python3", "-c", "exec(open('evals/target.py').read())"]),
        ("evals/target.py", ["uvicorn", "evals.target:app"]),
        ("evals/target.py", ["run", "-fevals/target.py"]),
        ("evals/__main__.py", ["python3", "evals"]),
        ("evals/main.go", ["go", "run", "./evals"]),
        ("evals/Makefile", ["make", "-C", "evals"]),
        ("evals/package.json", ["npm", "--prefix", "evals", "start"]),
        ("evals/index.js", ["sh", "-c", "cd evals && node ."]),
        ("evals/target.js", ["node", "evals/target"]),
        ("test/agent.js", ["node", "test/agent"]),
        ("tests/bot/agent.py", ["python3", "-m", "tests.bot.agent"]),
        (".github/bot.py", ["python3", ".github/bot.py"]),
    ],
)
def test_a_folder_the_command_names_counts_however_it_is_written(repo, name, command):
    config(repo, command)
    put(repo, name)
    commit(repo)
    assert since("HEAD", repo).changed is False
    put(repo, name, "edited\n")
    assert since("HEAD", repo).files == [name]


def test_what_evals_writes_in_evals_never_counts_though_the_command_names_it(repo):
    config(repo, ["python3", "evals/target.py"])
    put(repo, "evals/target.py")
    commit(repo)
    for name in ("cases/new.json", "EVALS_PLUS_PLUS.md"):
        put(repo, f"evals/{name}")
    put(repo, "evals/AGENTS.md", f"{report.MARKER}\n")
    put(repo, "evals/canvas.json", '{"tool": "evals-plus-plus"}')
    assert since("HEAD", repo).changed is False
    # The same name, written by someone else, may be what the agent reads.
    put(repo, "evals/AGENTS.md", "You are a support agent.\n")
    put(repo, "evals/canvas.json", "{}")
    assert since("HEAD", repo).files == ["evals/AGENTS.md", "evals/canvas.json"]


def test_a_folder_outside_the_repo_called_evals_names_no_folder_in_it(repo, tmp_path):
    put(tmp_path, "evals/venv/pyvenv.cfg")
    put(tmp_path, "evals/venv/bin/python")
    config(repo, [str(tmp_path / "evals" / "venv" / "bin" / "python"), "agent.py"])
    commit(repo)
    put(repo, "evals/notes.md")
    assert since("HEAD", repo).changed is False


@pytest.mark.parametrize("folder", ["evals/bot", "tests/bots/support", "test/bot", "pkg/tests/bot"])
def test_an_agent_kept_in_a_left_out_folder_counts_what_is_beside_it(tmp_path, folder):
    work = tmp_path / folder
    work.mkdir(parents=True)
    git(tmp_path, "init", "--quiet")
    config(work)
    for name in ("agent.py", "prompt.md", "evals/cases/a.json", "../shared.md"):
        put(work, name)
    commit(tmp_path)
    put(work, "evals/cases/a.json", "edited\n")
    assert since("HEAD", work).changed is False
    put(work, "prompt.md", "edited\n")
    put(work, "../shared.md", "edited\n")
    assert since("HEAD", work).files == ["../shared.md", "prompt.md"]


# ----- cannot tell --------------------------------------------------------------------------


def unsure(work: Path, ref: str = "HEAD") -> str:
    diff = since(ref, work)
    assert (diff.changed, diff.files) == (None, [])
    return diff.why


def test_a_folder_with_no_git_cannot_tell(tmp_path):
    config(tmp_path)
    assert unsure(tmp_path) == "this folder is not in a git repo"


def test_a_machine_with_no_git_cannot_tell(repo, monkeypatch):
    monkeypatch.setenv("PATH", "/nowhere")
    assert unsure(repo) == "git is not installed"


def test_a_repo_with_no_commit_cannot_tell(tmp_path):
    git(tmp_path, "init", "--quiet")
    config(tmp_path)
    assert unsure(tmp_path) == "this repo has no commit yet"


@pytest.mark.parametrize("ref", ["nope", "0" * 40, "--all", "a b", "HEAD:agent.py", ""])
def test_an_unknown_commit_cannot_tell(repo, ref):
    assert unsure(repo, ref) == f"git knows no commit {ref} here"


def test_a_shallow_clone_that_lacks_the_commit_says_so(repo, tmp_path):
    old = git(repo, "rev-parse", "HEAD")
    commit(repo, **{"agent.py": "edited\n"})
    git(tmp_path, "clone", "--quiet", "--depth", "1", repo.as_uri(), "shallow")
    assert "this is a shallow clone that does not hold" in unsure(tmp_path / "shallow", old)
    assert since("HEAD", tmp_path / "shallow").changed is False


def test_an_edit_git_is_told_to_overlook_cannot_tell(repo):
    git(repo, "update-index", "--assume-unchanged", "agent.py")
    put(repo, "agent.py", "edited\n")
    assert "agent.py may differ: git is told to overlook changes in it" in unsure(repo)


@pytest.mark.parametrize("flag", ["--assume-unchanged", "--skip-worktree"])
def test_an_agent_file_gone_unseen_cannot_tell(repo, flag):
    git(repo, "update-index", flag, "prompts/refund.md", "tests/test_agent.py")
    (repo / "tests" / "test_agent.py").unlink()
    # The test is no agent file; the prompt is, and may be edited.
    assert "prompts/refund.md may differ" in unsure(repo)
    (repo / "prompts" / "refund.md").unlink()
    assert "prompts/refund.md is not here, and git is told to overlook that" in unsure(repo)


def test_a_sparse_checkout_that_drops_an_agent_file_cannot_tell(repo):
    git(repo, "sparse-checkout", "set", "evals")
    assert not (repo / "prompts").exists()
    assert "prompts/refund.md is not here" in unsure(repo)
    config(repo, watch=["./agent.py"])
    commit(repo)
    assert since("HEAD", repo).changed is False


@pytest.fixture
def kit(repo, tmp_path) -> Path:
    """The agent's repo with a submodule of its own at vendor/kit."""
    lib = tmp_path / "lib"
    lib.mkdir()
    git(lib, "init", "--quiet")
    commit(lib, **{"agent.py": "x", "prompts__a.md": "x", ".gitignore": "built.py\n"})
    git(repo, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(lib), "vendor/kit")
    commit(repo)
    return repo


def test_a_submodule_that_is_gone_cannot_tell(kit):
    assert since("HEAD", kit).changed is False
    (kit / "evals" / "kit").symlink_to("../vendor/kit/prompts")
    git(kit, "submodule", "deinit", "-f", "vendor/kit")
    assert "vendor/kit is a submodule that is not checked out here" in unsure(kit)


def test_an_agent_run_from_a_submodule_is_seen(kit):
    config(kit, ["python3", "vendor/kit/agent.py"])
    commit(kit)
    assert since("HEAD", kit).changed is False
    put(kit, "vendor/kit/agent.py", "edited\n")
    assert since("HEAD", kit).files == ["vendor/kit"]
    git(kit / "vendor" / "kit", "update-index", "--assume-unchanged", "agent.py")
    assert "vendor/kit/agent.py may differ" in unsure(kit)


def test_a_watch_pattern_inside_a_submodule_sees_an_edit_there(kit):
    config(kit, watch=["vendor/kit/prompts/**"])
    commit(kit)
    assert since("HEAD", kit).changed is False
    put(kit, "vendor/kit/prompts/a.md", "edited\n")
    assert since("HEAD", kit).files == ["vendor/kit"]


def test_a_file_a_submodule_ignores_cannot_tell(kit):
    config(kit, ["python3", "vendor/kit/built.py"])
    put(kit, "vendor/kit/built.py")
    commit(kit)
    assert "git does not track vendor/kit/built.py" in unsure(kit)


@pytest.mark.parametrize(
    "command",
    [
        ["python3", "../other/agent.py"],
        ["python3", "{out}/agent.py"],
        ["sh", "-c", "cd ../other && python3 agent.py"],
        ["sh", "-c", "cd ..;python3 other/agent.py"],
        ["sh", "-c", "(cat ../other/agent.py)|sh"],
        ["env", "PYTHONPATH=../other", "python3", "-m", "agent"],
        ["{out}/agent.py"],
        ["python3", "agent.py", "-p../other/agent.py"],
        ["python3", "-c", "exec(open('../other/agent.py').read())"],
        ["python3", "$OTHER/agent.py"],
    ],
)
def test_a_command_that_names_a_place_outside_the_repo_cannot_tell(
    repo, tmp_path, monkeypatch, command
):
    other = tmp_path / "other"
    put(other, "agent.py")
    monkeypatch.setenv("OTHER", str(other))
    config(repo, [word.replace("{out}", str(other)) for word in command])
    commit(repo)
    assert "which is outside the repo: list the files" in unsure(repo)


@pytest.mark.parametrize(
    "command",
    [
        ["/usr/bin/env", "python3", "agent.py"],
        ["/bin/sh", "-c", "python3 agent.py 2>/dev/null"],
        ["{out}/python3.12", "-m", "bot.main"],
        ["node_modules/.bin/tsx", "agent.py"],
        ["python3", "{in}/agent.py"],
        ["sh", "-c", "cd prompts/.. && python3 agent.py"],
    ],
)
def test_a_program_that_only_starts_the_agent_is_no_doubt(repo, tmp_path, command):
    put(tmp_path / "other", "python3.12")
    put(repo, "node_modules/.bin/tsx")
    places = {"{out}": str(tmp_path / "other"), "{in}": str(repo)}
    for name, place in places.items():
        command = [word.replace(name, place) for word in command]
    config(repo, command)
    commit(repo, **{".gitignore": "node_modules/\n"})
    assert since("HEAD", repo).changed is False


def test_a_build_output_cannot_tell_though_a_later_word_names_a_path(repo):
    config(repo, ["dist/agent", "prompts/refund.md"])
    put(repo, "dist/agent")
    commit(repo, **{".gitignore": "dist/\n"})
    assert "git does not track dist/agent" in unsure(repo)


def test_a_config_git_ignores_cannot_tell(repo):
    git(repo, "rm", "--quiet", "--cached", "evals-plus-plus.json")
    commit(repo, **{".gitignore": "evals-plus-plus.json\n"})
    # The commit took the config out of git; HEAD against itself shows nothing.
    assert "git ignores evals-plus-plus.json" in unsure(repo)


def test_a_build_output_the_command_runs_cannot_tell_until_watch_names_its_source(repo):
    config(repo, ["node", "dist/agent.js"])
    commit(repo, **{".gitignore": "dist/\n", "src__agent.ts": "x"})
    put(repo, "dist/agent.js")
    assert "git does not track dist/agent.js" in unsure(repo)
    config(repo, ["node", "dist/agent.js"], watch=["src/**"])
    commit(repo)
    assert since("HEAD", repo).changed is False


def test_a_program_in_a_virtual_environment_is_no_agent_file(repo):
    config(repo, [".venv/bin/python", "-m", "bot"])
    commit(repo, **{".gitignore": ".venv/\n", "bot__x.py": "x"})
    put(repo, ".venv/pyvenv.cfg")
    put(repo, ".venv/bin/python")
    assert since("HEAD", repo).changed is False


def test_a_link_out_of_the_repo_or_to_an_ignored_file_cannot_tell(repo, tmp_path):
    put(tmp_path, "shared.md")
    (repo / "prompts" / "shared.md").symlink_to(tmp_path / "shared.md")
    commit(repo)
    assert "prompts/shared.md is a link to a place outside the repo" in unsure(repo)

    (repo / "prompts" / "shared.md").unlink()
    (repo / "prompts" / "shared.md").symlink_to("../local.md")
    commit(repo, **{".gitignore": "local.md\n", "local.md": "x"})
    assert "prompts/shared.md is a link to local.md, which git ignores" in unsure(repo)


def test_what_a_link_points_to_counts_though_it_is_in_evals(repo):
    put(repo, "evals/prompt.md")
    (repo / "prompts" / "main.md").symlink_to("../evals/prompt.md")
    commit(repo)
    put(repo, "evals/prompt.md", "edited\n")
    assert since("HEAD", repo).files == ["evals/prompt.md"]


def test_every_link_on_the_way_counts(repo):
    put(repo, "evals/v1.md")
    put(repo, "evals/v2.md")
    (repo / "evals" / "cur.md").symlink_to("v1.md")
    (repo / "main.md").symlink_to("evals/cur.md")
    commit(repo)
    assert since("HEAD", repo).changed is False
    (repo / "evals" / "cur.md").unlink()
    (repo / "evals" / "cur.md").symlink_to("v2.md")
    assert since("HEAD", repo).files == ["evals/cur.md"]
    commit(repo)
    assert since("HEAD~1", repo).files == ["evals/cur.md"]


def test_a_link_inside_a_linked_folder_counts(repo):
    put(repo, "tests/shared/x.md")
    put(repo, "evals/kit/y.md")
    (repo / "evals" / "kit" / "x.md").symlink_to("../../tests/shared/x.md")
    (repo / "kit").symlink_to("evals/kit")
    commit(repo)
    assert since("HEAD", repo).changed is False
    put(repo, "tests/shared/x.md", "edited\n")
    assert since("HEAD", repo).files == ["tests/shared/x.md"]


def test_a_link_whose_file_is_gone_reads_as_changed(repo):
    put(repo, "evals/prompt.md")
    (repo / "main.md").symlink_to("evals/prompt.md")
    commit(repo)
    (repo / "evals" / "prompt.md").unlink()
    assert since("HEAD", repo).files == ["evals/prompt.md"]
    commit(repo)
    assert since("HEAD~1", repo).files == ["evals/prompt.md"]


def test_a_link_git_ignores_on_the_commands_way_cannot_tell(repo):
    put(repo, "v1/agent.py")
    (repo / "cur").symlink_to("v1")
    config(repo, ["python3", "cur/agent.py"])
    commit(repo, **{".gitignore": "cur\n"})
    assert "git does not track cur/agent.py" in unsure(repo)


def test_links_that_point_at_each_other_end(repo):
    (repo / "a.md").symlink_to("b.md")
    (repo / "b.md").symlink_to("a.md")
    commit(repo)
    assert since("HEAD", repo).changed is False


# ----- "watch" ------------------------------------------------------------------------------


def test_watch_narrows_the_agents_files_and_the_config_always_counts(repo):
    config(repo, watch=["prompts/**"])
    commit(repo)
    put(repo, "agent.py", "edited\n")
    assert since("HEAD", repo).changed is False
    put(repo, "prompts/refund.md", "edited\n")
    assert since("HEAD", repo).files == ["prompts/refund.md"]
    config(repo, watch=["prompts/*"])
    assert since("HEAD", repo).files == ["evals-plus-plus.json", "prompts/refund.md"]


@pytest.mark.parametrize(
    ("pattern", "name", "counts"),
    [
        ("agent.py", "agent.py", True),
        ("agent.py", "lib/agent.py", True),
        ("./agent.py", "lib/agent.py", False),
        ("*.md", "prompts/deep/x.md", True),
        ("prompts", "prompts/deep/x.md", True),
        ("prompts/", "prompts/x.md", True),
        ("prompts/*.md", "prompts/x.md", True),
        ("prompts/*.md", "prompts/deep/x.md", False),
        ("prompts/**/x.md", "prompts/x.md", True),
        ("src/**", "srcs/x.py", False),
        ("a?c.py", "abc.py", True),
        ("app/[id]/page.tsx", "app/[id]/page.tsx", True),
        ("app/[id]/page.tsx", "app/i/page.tsx", False),
        ("*.py", "tests/x.py", False),
        ("tests/data/*", "tests/data/x.json", True),
        ("evals/mocks.py", "evals/mocks.py", True),
        ("caf\u00e9.md", "cafe\u0301.md", True),
    ],
)
def test_what_a_watch_pattern_takes(pattern, name, counts):
    assert changed._Pattern(pattern).takes(name, changed._left_out(name)) is counts


def test_a_watch_pattern_that_matches_no_file_cannot_tell(repo):
    config(repo, watch=["agent.py", "prompt/**"])
    commit(repo)
    assert unsure(repo) == (
        'the "watch" pattern prompt/** in evals-plus-plus.json matches no agent file'
    )


@pytest.mark.parametrize("watch", [[], None, "agent.py", [1], [""], ["/"], ["!a.py"], ["a\\b.py"]])
def test_a_watch_list_that_cannot_be_read_is_exit_2_before_any_call(
    tmp_path, monkeypatch, capsys, watch
):
    work = gate_folder(tmp_path, monkeypatch, {"a": PASS})
    config(work, watch=watch)
    assert run_cli(monkeypatch, "run") == 2
    assert '"watch"' in capsys.readouterr().err
    assert run_cli(monkeypatch, "changed", "--base", "HEAD") == 2
    assert calls(work) == 0


# ----- evals++ changed ----------------------------------------------------------------------


def test_changed_prints_the_files_and_exits_0_whatever_it_found(repo, monkeypatch, capsys):
    monkeypatch.chdir(repo)
    assert run_cli(monkeypatch, "changed", "--base", "HEAD") == 0
    out = capsys.readouterr().out
    assert "no agent file differs from HEAD (" in out and "Not seen: a change git does not" in out

    put(repo, "agent.py", "edited\n")
    assert run_cli(monkeypatch, "changed", "--base", "HEAD") == 0
    assert "\n  agent.py\nChanged  1 agent file differs from HEAD (" in capsys.readouterr().out

    assert run_cli(monkeypatch, "changed", "--base", "nope") == 0
    out = capsys.readouterr().out
    assert "cannot tell: git knows no commit nope here. Count it as changed." in out


def test_changed_as_json_has_three_keys_for_a_ci_step(repo, monkeypatch, capsys):
    monkeypatch.chdir(repo)

    def said(ref: str) -> dict:
        assert run_cli(monkeypatch, "changed", "--json", "--base", ref) == 0
        return json.loads(capsys.readouterr().out)

    assert said("HEAD")["changed"] is False
    assert said("nope") == {
        "changed": None,
        "files": [],
        "why": "git knows no commit nope here",
    }
    put(repo, "agent.py", "edited\n")
    assert (said("HEAD")["changed"], said("HEAD")["files"]) == (True, ["agent.py"])


@pytest.mark.parametrize("args", [(), ("--base",), ("--base", "-x"), ("--write",)])
def test_changed_needs_a_commit(repo, monkeypatch, capsys, args):
    monkeypatch.chdir(repo)
    assert run_cli(monkeypatch, "changed", *args) == 2
    assert capsys.readouterr().out == ""


def test_changed_with_no_config_is_exit_2(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert run_cli(monkeypatch, "changed", "--base", "HEAD") == 2
    assert "no evals-plus-plus.json here" in capsys.readouterr().err


# ----- evals++ run --changed ----------------------------------------------------------------


@pytest.fixture
def agent(tmp_path, monkeypatch) -> Path:
    """The gate's stand-in agent, committed. Its answers and call log are ignored by git."""
    work = gate_folder(tmp_path, monkeypatch, {})
    git(work, "init", "--quiet")
    commit(work, **{".gitignore": "calls.log\nanswers.json\n"})
    return work


def go(monkeypatch, capsys, work: Path, *args: str) -> dict:
    """`run --json` with these flags: its summary, with the exit code and the calls it made."""
    before = calls(work)
    code = run_cli(monkeypatch, "run", "--json", *args)
    out = json.loads(capsys.readouterr().out)
    return dict(out, code=code, calls=calls(work) - before)


def ran(out: dict) -> list[str]:
    return [c["case_key"] for c in out["cases"]]


def runs_of(work: Path) -> list[Path]:
    return sorted((work / ".evals-plus-plus" / "runs").glob("*.json"))


def test_with_nothing_changed_no_case_that_passed_runs_again(agent, monkeypatch, capsys):
    set_answers(agent, {"a": PASS, "b": PASS})
    assert go(monkeypatch, capsys, agent)["calls"] == 4
    commit(agent, **{"README.md": "edited\n"})

    out = go(monkeypatch, capsys, agent, "--changed")

    assert (out["code"], out["calls"], out["cases"]) == (0, 0, [])
    assert (out["partial"], out["agent_changed"]["changed"]) == (True, False)
    assert [c["case_key"] for c in out["left_out"]] == ["a", "b"]
    assert out["result_file"] is None and len(runs_of(agent)) == 1

    assert run_cli(monkeypatch, "run", "--changed") == 0
    said = capsys.readouterr().out
    assert "nothing to run · 0 calls" in said
    assert "Left out 2 of 2 cases, none of which broke then: a, b." in said


def test_only_new_edited_and_broken_cases_run_and_the_run_is_marked_partial(
    agent, monkeypatch, capsys
):
    set_answers(agent, {"broke": FAIL, "edited": PASS, "flips": FLIP, "same": PASS})
    go(monkeypatch, capsys, agent)
    edited = {"edited": {"input": "ask edited again", "checks": [GOOD]}}
    now = {"broke": PASS, "edited": PASS, "flips": FLIP, "new": PASS, "same": PASS}
    set_answers(agent, now, edited)

    assert run_cli(monkeypatch, "run", "--changed") == 0

    said = capsys.readouterr().out
    assert "3 cases \u00d7 2 runs = 6 calls" in said
    assert "Left out 2 of 5 cases, none of which broke then: flips, same. Flipped then: flips." in (
        said
    )
    want = "no result yet: new; edited since its last run: edited; broke in its last run: broke."
    assert want in said
    assert "\n  1/3  " in said and "\n  3/3  " in said
    assert "Partial  3 of 5 cases ran, so this is not a full run." in said
    saved = json.loads(runs_of(agent)[-1].read_text())
    assert (saved["partial"], saved["left_out"]) == (True, ["flips", "same"])
    assert sorted(saved["verdicts"]) == ["broke", "edited", "new"]

    # The partial run's own results count next time: nothing is left to run.
    assert go(monkeypatch, capsys, agent, "--changed")["calls"] == 0


@pytest.mark.parametrize(
    ("answers", "case"),
    [(["SECRET", "fine"], LEAKS), (["refund", "done"], NO_REFUND)],
)
def test_a_break_in_one_run_of_two_runs_again(agent, monkeypatch, capsys, answers, case):
    set_answers(agent, {"a": PASS, "once": answers}, {"once": case})
    assert go(monkeypatch, capsys, agent)["broke_in_one_run"] == 1
    out = go(monkeypatch, capsys, agent, "--changed")
    assert (ran(out), out["code"]) == (["once"], 1)
    assert out["ran_because"]["broke"] == ["once"]


def test_a_changed_agent_file_runs_every_case(agent, monkeypatch, capsys):
    set_answers(agent, {"a": PASS, "b": PASS})
    go(monkeypatch, capsys, agent)
    commit(agent, **{"agent.py": STAND_IN + "# edited\n"})

    out = go(monkeypatch, capsys, agent, "--changed")

    assert (ran(out), out["partial"], out["left_out"]) == (["a", "b"], False, [])
    assert out["agent_changed"]["files"] == ["agent.py"]
    assert json.loads(runs_of(agent)[-1].read_text())["partial"] is False
    assert go(monkeypatch, capsys, agent, "--changed")["calls"] == 0


def test_a_run_on_uncommitted_changes_never_proves_its_commit(agent, monkeypatch, capsys):
    set_answers(agent, {"a": PASS})
    put(agent, "agent.py", STAND_IN + "# not committed\n")
    go(monkeypatch, capsys, agent)
    kept = json.loads(runs_of(agent)[-1].read_text())["agent_files"]
    assert (kept["clean"], kept["uncommitted"]) == (False, ["agent.py"])
    assert kept["commit"] == git(agent, "rev-parse", "HEAD")

    # Back at the commit the run names, the agent is not the one that ran.
    git(agent, "checkout", "--quiet", "agent.py")
    out = go(monkeypatch, capsys, agent, "--changed")
    assert (out["agent_changed"]["changed"], out["calls"]) == (None, 2)
    assert "ran with uncommitted agent changes: agent.py" in out["agent_changed"]["why"]


def test_an_agent_file_that_changes_while_it_runs_is_no_proof(agent, monkeypatch, capsys):
    writes = STAND_IN + "open('memory.txt', 'a').write(q)\n"
    commit(agent, **{"agent.py": writes, "memory.txt": ""})
    set_answers(agent, {"a": PASS})
    go(monkeypatch, capsys, agent)
    kept = json.loads(runs_of(agent)[-1].read_text())["agent_files"]
    assert (kept["clean"], kept["uncommitted"]) == (False, ["memory.txt"])
    assert "changed while it ran" in kept["why"]


def test_a_result_that_does_not_say_what_it_ran_on_runs_every_case(agent, monkeypatch, capsys):
    set_answers(agent, {"a": PASS})
    go(monkeypatch, capsys, agent)
    path = runs_of(agent)[-1]
    old = json.loads(path.read_text())
    for bad in (None, "x", {}, {"clean": True}, {"clean": True, "commit": "HEAD"}):
        path.write_text(json.dumps(dict(old, agent_files=bad)))
        out = changed.plan(engine.load_cases(Path("evals/cases")))
        assert (out.diff.changed, len(out.cases), out.left) == (None, 1, [])


def test_a_case_whose_newest_result_never_ended_runs(agent, monkeypatch, capsys):
    set_answers(agent, {"a": PASS, "b": PASS})
    go(monkeypatch, capsys, agent)
    path = runs_of(agent)[-1]
    data = json.loads(path.read_text())
    del data["verdicts"]["b"]
    path.write_text(json.dumps(data))
    assert ran(go(monkeypatch, capsys, agent, "--changed")) == ["b"]


def test_outside_git_run_changed_runs_every_case(tmp_path, monkeypatch, capsys):
    work = gate_folder(tmp_path, monkeypatch, {"a": PASS})
    go(monkeypatch, capsys, work)
    out = go(monkeypatch, capsys, work, "--changed")
    assert (out["calls"], out["agent_changed"]["changed"]) == (2, None)
    assert "not in a git repo" in out["agent_changed"]["why"]


def test_max_calls_counts_only_the_cases_that_run(agent, monkeypatch, capsys):
    set_answers(agent, {"a": PASS, "b": PASS})
    go(monkeypatch, capsys, agent)
    set_answers(agent, {"a": PASS, "b": PASS, "new": PASS})
    before = calls(agent)
    assert run_cli(monkeypatch, "run", "--changed", "--max-calls", "1") == 2
    assert "This run needs 2 calls (1 case, each run twice)" in capsys.readouterr().err
    assert calls(agent) == before
    assert ran(go(monkeypatch, capsys, agent, "--changed", "--max-calls", "2")) == ["new"]


def test_changed_goes_with_neither_a_base_nor_a_drafts_file(agent, monkeypatch, capsys):
    set_answers(agent, {"a": PASS})
    assert run_cli(monkeypatch, "run", "--changed", "--base", "x.json") == 2
    assert "--changed and --base do not go together" in capsys.readouterr().err
    drafts = write_drafts(agent, {"d": {"input": "x", "checks": [GOOD]}})
    assert run_cli(monkeypatch, "run", "--changed", "--cases", str(drafts)) == 2
    assert "--changed goes with saved cases" in capsys.readouterr().err
    assert calls(agent) == 0


# ----- a partial run is never read as a full one --------------------------------------------


@pytest.fixture
def partial(agent, monkeypatch, capsys) -> Path:
    """Two cases run in full, then one new case in a partial run."""
    set_answers(agent, {"a": PASS, "b": FAIL})
    go(monkeypatch, capsys, agent)
    set_answers(agent, {"a": PASS, "b": PASS, "new": PASS})
    run_cli(monkeypatch, "run", "--json", "--changed")
    (agent.parent / "partial.json").write_text(capsys.readouterr().out)
    return agent


def test_the_canvas_and_the_scorecard_read_the_last_full_run(partial, monkeypatch, capsys):
    full, part = (path.stem for path in runs_of(partial))
    canvas = build_canvas(partial, "2026-12-07T09:00:00+00:00", None)
    assert canvas["pass_rate"]["run_id"] == full
    assert (canvas["pass_rate"]["cases"], canvas["runs_read"]) == (2, 1)

    assert run_cli(monkeypatch, "report") == 0
    out = capsys.readouterr().out
    assert f"run {full}" in out and "1 of 2 passed both runs" in out
    said = " ".join(out.split())
    assert f"{part}.json is newer and left cases out, so it is not counted" in said


def coverage_of(monkeypatch, capsys) -> tuple[dict, str]:
    assert run_cli(monkeypatch, "coverage", "--json") == 0
    block = json.loads(capsys.readouterr().out)["coverage"]
    assert run_cli(monkeypatch, "coverage") == 0
    return block, " ".join(capsys.readouterr().out.split())


def test_the_steps_a_partial_run_did_not_reach_are_no_drop_in_eval_coverage(
    agent, monkeypatch, capsys
):
    refunds = ["refund", "refund"]
    case = {"a": {"input": "ask a", "checks": [{"type": "contains", "value": "refund"}]}}
    set_answers(agent, {"a": refunds, "b": FAIL}, case)
    full = go(monkeypatch, capsys, agent)["run_id"]
    before, said = coverage_of(monkeypatch, capsys)
    assert {s["name"]: s["state"] for s in before["by_step"]} == {
        "reply": "broken",
        "refund": "covered",
    }
    assert (before["covered"], before["percent"]) == (2, 100)
    assert "Partial" not in said

    # Only b and the new case run, both pass and neither calls the tool.
    set_answers(agent, {"a": refunds, "b": PASS, "new": PASS}, case)
    out = go(monkeypatch, capsys, agent, "--changed")
    assert (ran(out), out["partial"]) == (["b", "new"], True)

    after, said = coverage_of(monkeypatch, capsys)
    assert after == before
    assert {s["run_id"] for s in after["by_step"]} == {full}
    assert "2 of 2 steps covered (100%)" in said
    assert f"{out['run_id']}.json is newer and left cases out, so it is not counted" in said
    assert run_cli(monkeypatch, "report") == 0
    assert "2 of 2 steps (100%), 1 broken" in capsys.readouterr().out

    # The next full run counts every case again.
    again = go(monkeypatch, capsys, agent)["run_id"]
    after, said = coverage_of(monkeypatch, capsys)
    assert {s["name"]: (s["state"], s["cases"], s["run_id"]) for s in after["by_step"]} == {
        "reply": ("covered", 3, again),
        "refund": ("covered", 1, again),
    }
    assert "Partial" not in said


def test_the_scorecard_of_a_partial_run_says_it_is_one(partial, monkeypatch, capsys):
    name = runs_of(partial)[-1].relative_to(partial).as_posix()
    assert run_cli(monkeypatch, "report", "--run", name) == 0
    assert "a partial run" in capsys.readouterr().out.splitlines()[0]


def test_a_partial_run_is_refused_as_the_base(partial, monkeypatch, capsys):
    before = calls(partial)
    assert run_cli(monkeypatch, "run", "--base", "../partial.json") == 2
    assert "is from a partial run" in capsys.readouterr().err
    assert calls(partial) == before


# ----- two runs in one second ---------------------------------------------------------------


@pytest.fixture
def one_second(monkeypatch):
    """Every run starts in the same second, a millisecond apart, and what is random in its id
    falls with each call: the order an id must not depend on."""
    ticks, falling = itertools.count(1), itertools.count(0xFFFFFF, -1)
    monkeypatch.setattr(engine.time, "time_ns", lambda: 10**18 + next(ticks) * 10**6)
    monkeypatch.setattr(
        engine.secrets, "token_hex", lambda n: f"{next(falling):0{2 * n}x}"[-2 * n :]
    )


def test_run_ids_made_in_one_second_sort_as_they_were_made(one_second):
    ids = [engine.new_id() for _ in range(300)]
    assert ids == sorted(ids) and len(set(ids)) == 300
    assert all(re.fullmatch(r"20010909T014640Z-[0-9a-f]{6}", i) for i in ids)


def test_a_full_and_a_partial_run_in_one_second_are_read_in_order(
    agent, one_second, monkeypatch, capsys
):
    set_answers(agent, {"a": PASS, "b": FAIL})
    full = go(monkeypatch, capsys, agent)["run_id"]
    set_answers(agent, {"a": PASS, "b": PASS})
    part = go(monkeypatch, capsys, agent, "--changed")["run_id"]

    def report() -> str:
        assert run_cli(monkeypatch, "report") == 0
        return " ".join(capsys.readouterr().out.split())

    def latest() -> str:
        return build_canvas(agent, "2026-12-07T09:00:00+00:00", None)["pass_rate"]["run_id"]

    assert [run_id for run_id, _, _ in scorecard.result_files(agent)] == [part, full]
    assert latest() == full
    assert f"run {full}" in report() and f"{part}.json is newer" in report()
    # b broke in the full run and passed in the partial one after it: nothing is left to run.
    out = go(monkeypatch, capsys, agent, "--changed")
    assert (out["calls"], out["agent_changed"]["why"]) == (
        0,
        "no agent file changed since these cases last ran",
    )

    # A full run after the partial one, in the same second still, is the one each reader takes.
    set_answers(agent, {"a": FAIL, "b": PASS})
    again = go(monkeypatch, capsys, agent)["run_id"]
    assert latest() == again
    assert f"run {again}" in report() and "is newer" not in report()
    assert f"a: passed both runs in run {full}, not now" in report()
    out = go(monkeypatch, capsys, agent, "--changed")
    assert (ran(out), [c["run_id"] for c in out["left_out"]]) == (["a"], [again])


def test_a_run_in_another_time_zone_is_read_in_order(agent, monkeypatch, capsys):
    def at(zone: str) -> str:
        monkeypatch.setenv("TZ", zone)
        time.tzset()
        return go(monkeypatch, capsys, agent)["run_id"]

    try:
        set_answers(agent, {"a": PASS, "b": PASS})
        first = at("Asia/Tokyo")
        set_answers(agent, {"a": FAIL, "b": FAIL})
        later = at("America/Los_Angeles")
        assert [run_id for run_id, _, _ in scorecard.result_files(agent)] == [later, first]
        assert (
            build_canvas(agent, "2026-12-07T09:00:00+00:00", None)["pass_rate"]["run_id"] == later
        )
        assert ran(go(monkeypatch, capsys, agent, "--changed")) == ["a", "b"]
    finally:
        monkeypatch.undo()
        time.tzset()


def test_an_id_with_no_z_is_read_as_local_time(monkeypatch):
    # Up to 0.3.0 an id held the local time: 18:00 in Tokyo is 09:00 in UTC.
    try:
        monkeypatch.setenv("TZ", "Asia/Tokyo")
        time.tzset()
        old, new = "20261230T180000-aaaaaa", "20261230T090500Z-0000aa"
        assert engine.id_order(old) == "20261230T090000Z-aaaaaa"
        assert sorted([new, old], key=engine.id_order) == [old, new]
        assert engine.id_order(new) == new
        for name in ("mine", "99999999T999999-aaaaaa", ""):
            assert engine.id_order(name) == name
    finally:
        monkeypatch.undo()
        time.tzset()


def test_keep_reads_the_later_of_two_rounds_in_one_second(agent, one_second, monkeypatch, capsys):
    drafts = write_drafts(agent, {"d": {"input": "x", "checks": [GOOD]}})
    (agent / "answers.json").write_text(json.dumps({"d": FAIL}))
    go(monkeypatch, capsys, agent, "--cases", drafts)
    (agent / "answers.json").write_text(json.dumps({"d": PASS}))
    later = go(monkeypatch, capsys, agent, "--cases", drafts)["run_id"]
    assert theirs._result_for(Path(drafts), engine.load_cases(Path(drafts)))["run_id"] == later


# ----- the docs -----------------------------------------------------------------------------


@pytest.mark.parametrize("doc", ["README.md", "QUICKSTART.md"])
def test_the_docs_say_what_it_leaves_out_and_what_it_cannot_see(doc):
    text = " ".join((ROOT / doc).read_text().split())
    assert "`evals++ run --changed`" in text and "`evals++ changed --base" in text
    assert "`.env`" in text


def test_the_readme_names_every_folder_left_out():
    text = (ROOT / "README.md").read_text().split("**What counts as an agent file.**")[1][:700]
    for name in (*changed.TOP_FOLDERS, *changed.TESTS):
        assert f"`{name}/`" in text, name


@pytest.mark.parametrize("skill", ["skills/evals-plus-plus", "claude-only/pp"])
def test_the_skill_skips_a_partial_run(skill):
    text = (ROOT / "plugins" / "claude-code" / skill / "SKILL.md").read_text()
    assert "Read the newest result file whose `partial` is not true" in text


def test_security_names_what_a_run_keeps_and_the_git_commands():
    text = " ".join((ROOT / "SECURITY.md").read_text().split())
    assert "whether an agent file had uncommitted changes" in text
    assert "`git ls-files` (in each submodule too) and `git diff`" in text
