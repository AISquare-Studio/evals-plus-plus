"""What of the agent's command is shown: only what is known to be harmless, on every screen and in
every file."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from evals_plus_plus import first, fix, hide
from evals_plus_plus.canvas import build_canvas
from evals_plus_plus.engine import Stop
from test_base_gate import FAIL, PASS, TOOLS, gate_folder, set_answers
from test_canvas import WHEN, make_folder
from test_engine import run_cli

# Made up, and in pieces, so no scanner takes one for a real key.
SHORT, LONG = "hunt" + "er2", "Zq9wEr7tYu3" + "pLk2Vb8Nm4Xc6"


def put(work: Path, name: str, text: str) -> None:
    (work / name).write_text(text)


def commit(work: Path) -> None:
    for args in (["add", "--all"], ["commit", "--quiet", "--allow-empty", "-m", "x"]):
        subprocess.run(["git", *args], cwd=work, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path, monkeypatch) -> Path:
    """The gate's stand-in agent in a git repo, with no setting of the machine's own git."""
    for name in ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM"):
        monkeypatch.setenv(name, os.devnull)
    for who in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{who}_NAME", "t")
        monkeypatch.setenv(f"GIT_{who}_EMAIL", "t@localhost")
    work = gate_folder(tmp_path, monkeypatch, {})
    subprocess.run(["git", "init", "--quiet"], cwd=work, check=True)
    put(work, ".gitignore", "calls.log\nanswers.json\n")
    commit(work)
    return work


def with_(command: list[str], secret: str) -> list[str]:
    return [word.replace("{s}", secret) for word in command]


DRAWN = [
    ("python3 agent.py", "python3 agent.py"),
    ("/opt/homebrew/bin/python3 agent.py --model gpt-4.1", "python3 agent.py --model gpt-4.1"),
    ("python3 -u agent.py --max-tokens 200 --fast", "python3 -u agent.py --max-tokens 200 --fast"),
    ("python3 agent.py --model=meta-llama/Llama-3.2-3B-Instruct --seed 7 --top-p 0.9", None),
    ("python3 agent.py --model ollama/llama3:8b --verbose true --n 5", None),
    ("python3 -m app.main --port 8080", None),
    ("npx tsx src/agent.ts", "npx tsx agent.ts"),
    ("uv run agent.py", None),
    ("npm start", None),
    ("env MODE=x python3 agent.py", "env … python3 agent.py"),
    ("python3 /elsewhere/bot.py", "python3 bot.py"),
    ("python3 agent.py --rules prompts/refund.md", None),
    ("python3 agent.py --rules prompts/none.md", "python3 agent.py --rules …"),
    ("node dist/index", None),  # dist/index.js is there
    ("docker run -e A=b img", "docker run -e … …"),
    ("support-bot serve now", "support-bot serve …"),
]


@pytest.mark.parametrize(("line", "drawn"), DRAWN)
def test_what_is_known_to_be_harmless_is_shown(tmp_path, line, drawn):
    for name in ("agent.py", "prompts/refund.md", "dist/index.js"):
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text("x")
    assert " ".join(hide.shown(line.split(), tmp_path)) == (drawn or line)


# {s} stands for any value: none of these says that it may be shown.
UNKNOWN = [
    ["x", "{s}"],
    ["x", "-k", "{s}"],
    ["x", "-k{s}"],
    ["x", "-k={s}"],
    ["x", "--say", "{s}"],
    ["x", "--say={s}"],
    ["x", "--say:{s}"],
    ["x", "--api-key", "{s}"],
    ["x", "--api-key={s}"],
    ["x", "--token:{s}"],
    ["x", "-token", "{s}"],
    ["x", "--dbpass", "{s}"],
    ["x", "--oauth", "{s}"],
    ["x", "--password", "--{s}"],
    ["x", "--use-auth", "--api-key", "{s}"],
    ["x", "--max-tokens", "{s}"],
    ["x", "--port", "{s}"],
    ["x", "--verbose", "{s}"],
    ["x", "--config", '{"api_key": "{s}"}'],
    ["x", "--config", '{"api_key": "ab\\"{s}"}'],
    ["x", "--model", "https://app:{s}@host/v1"],
    ["x", "--model", "/{s}"],
    ["x", "--model", "a=b{s}"],
    ["DBPASS={s}", "python3", "agent.py"],
    ["env", "DBPASS={s}", "python3", "agent.py"],
    ["env", "{s}=", "python3", "agent.py"],
    ["python3", "agent.py", "{s}"],
    ["python3", "agent.py", "{s}.py"],
    ["python3", "--say", "{s}.py", "agent.py"],
    ["python3", "-p{s}", "agent.py"],
    ["python3", "-m", "app-{s}"],
    ["python3", "runme", "-m", "{s}"],
    ["python3", "runme", "{s}.py"],
    ["python3", "agent.py", "--password", "--{s}", "/x/y"],
    ["python3", "agent.py", "-token", "{s}"],
    ["python3 agent.py {s}"],
    ["python3", "-c", "print('{s}')"],
    ["support-bot", "{s}.py"],
    ["make", "run", "ARGS=--api-key {s}"],
    ["ssh", "h", "python3 agent.py --api-key {s}"],
    ["npx", "concurrently", "python3 agent.py --api-key {s}"],
    ["curl", "-H", "Authorization: Bearer {s}", "https://host/x"],
    ["curl", "-u", "admin:{s}", "https://app:{s}@host/x"],
    ["sh", "-c", "TOKEN='{s}' python3 agent.py {s}"],
    ["bash", "-lc", "python3 {s}.py", "{s}"],
    ["docker", "run", "-eA={s}", "{s}"],
    ["claude", "-p", "Be kind. The word is {s}"],
]


@pytest.mark.parametrize("command", UNKNOWN)
def test_a_value_nobody_said_is_harmless_is_not_shown(tmp_path, command):
    for secret in (SHORT, LONG, "a b" + SHORT, "x/" + SHORT, SHORT + "'\"", SHORT.upper()):
        words = with_(command, secret)
        said = [*hide.shown(words, tmp_path), hide.agent_name(words, tmp_path)]
        for word in words:
            if secret in word:
                said += [hide.name(secret, word, words, tmp_path), hide.name(word, word, words)]
        assert secret not in " ".join(said) and SHORT not in " ".join(said), said


def test_a_model_or_a_script_that_looks_like_a_key_is_not_shown(tmp_path):
    for key in (LONG, "sk-" + "proj-abcdEFGH1234", "9f86d081" + "884c7d659a2feaa0"):
        for words in (["x", "--model", key], ["python3", key + "/" + key], [key, "x"]):
            assert key not in " ".join([*hide.shown(words), hide.agent_name(words)])


def test_a_path_is_shown_only_where_it_is_in_the_repo(tmp_path):
    repo, away = tmp_path / "repo", tmp_path / "away"
    for folder in (repo / ".git", repo / "app", away):
        folder.mkdir(parents=True)
    for path in (repo / "a.md", repo / "app" / "b.md", away / "c.md"):
        path.write_text("x")
    (repo / "app" / "out").symlink_to(away, target_is_directory=True)
    app = repo / "app"
    for word, there in (("b.md", True), ("../a.md", True), ("../../away/c.md", False)):
        assert hide.shown(["x", "--rules", word], app)[2] == (word if there else "…")
    for word in ("out/c.md", str(app / "b.md"), "~/b.md", "none.md", "a\0b"):
        assert hide.shown(["x", "--rules", word], app)[2] == "…"
    # Not as the value of an option that says it is a secret, though a file has that name.
    assert hide.shown(["x", "--api-key", "b.md"], app)[2] == "…"
    assert hide.shown(["x", "--api-key=b.md"], app)[1] == "--api-key=…"


def test_a_number_is_shown_where_no_secret_is_said(tmp_path):
    for option in ("--n", "--max-tokens", "--port", "--limit"):
        assert hide.shown(["x", option, "4839"], tmp_path)[2] == "4839"
        assert hide.shown(["x", option + "=4839"], tmp_path)[1] == option + "=4839"
    for option in ("--pin", "--otp", "--code", "--access-code", "--token", "-p", "--mfa", "x"):
        assert hide.shown(["x", option, "4839"], tmp_path)[2] == "…"


def test_security_lists_the_options_whose_value_is_shown():
    text = (Path(__file__).parent.parent / "SECURITY.md").read_text(encoding="utf-8")
    shown = text[text.index("**A secret in the command**") : text.index("All else is")]
    listed = set(re.findall(r"`--([a-z-]+)`", shown)) - {"api-key", "json"}
    assert listed == {*hide.WORDS, *hide.NUMBERS, *hide.SWITCHES}


def test_a_message_names_a_word_or_where_it_stands(tmp_path):
    (tmp_path / "a.md").write_text("x")
    for words, at, said in (
        (["x", "--rules", "a.md"], "a.md", "a.md"),
        (["x", "--rules", "/a/b.md"], "/a/b.md", "the value of --rules"),
        (["x", "--rules=/a/b.md"], "--rules=/a/b.md", "the value of --rules"),
        (["x", "-k", "/a/b.md"], "/a/b.md", "the value of -k"),
        (["x", "/a/b.md"], "/a/b.md", "a path in word 2"),
        (["sh", "-c", "cat /a/b.md"], "/a/b.md", "a path in the text for a shell"),
        (["x", "a.md", "--key", "a.md"], "a.md", "the value of --key"),
    ):
        assert hide.name(at, at, words, tmp_path) == said


FORMS = {
    "a word of its own": ["{py}", "agent.py", "--api-key", "{s}"],
    "after =": ["{py}", "agent.py", "--api-key={s}"],
    "after a colon": ["{py}", "agent.py", "--rules", "x", "--token:{s}"],
    "a header": ["{py}", "agent.py", "-H", "Authorization: Bearer {s}"],
    "the environment": ["env", "OPENAI_API_KEY={s}", "{py}", "agent.py"],
    "by its look": ["{py}", "agent.py", "{s}"],
    "in a shell line": ["sh", "-c", "API_KEY='{s}' {py} agent.py --token '{s}'"],
    "a shell line's folder": ["sh", "-c", "cd '{s}'; TOKEN='{s}' {py} agent.py"],
    "under a name nobody listed": ["{py}", "agent.py", "-k", "{s}"],
    "a command in a word": ["{py}", "agent.py", "ARGS=--api-key {s}"],
    "last in a shell line": ["sh", "-c", "{py} agent.py --password={s}"],
}
# Outside the repo by its form, up from it, in what git ignores, and through a link.
WHERE = ("/", "../", "answers.json/", "ignored/", "link/", "")
SCREENS = [
    ("run",),
    ("run", "--json", "--changed"),
    ("run", "--changed"),
    ("run", "--base", "base.json"),
    ("run", "--base", "base.json", "--json"),
    ("changed", "--base", "HEAD"),
    ("changed", "--base", "HEAD", "--json"),
    ("coverage",),
    ("coverage", "--json"),
    ("report",),
    ("report", "--json"),
    ("report", "--write"),
    ("agent",),
    ("fix", "--count"),
    ("fix", "--copy"),
    ("fix", "--prove"),
    ("complaint", "--agents"),
]

QUOTING = [("fix", "--copy"), ("run", "--json", "--changed"), ("changed", "--base", "HEAD")]


@pytest.mark.parametrize("form", FORMS)
def test_no_screen_and_no_file_shows_a_secret_of_the_command(repo, monkeypatch, capsys, form):
    set_answers(repo, {"a": PASS, "b": FAIL})
    (repo / "ignored").mkdir()
    (repo / "link").symlink_to(repo.parent, target_is_directory=True)
    with (repo / ".gitignore").open("a") as f:
        f.write("ignored/\n")
    seen = 0
    for where in WHERE if form != "by its look" else ("",):
        words = [w.replace("{py}", sys.executable) for w in with_(FORMS[form], where + LONG)]
        put(repo, "evals-plus-plus.json", json.dumps({"agent": {"command": words, "tools": TOOLS}}))
        commit(repo)
        run_cli(monkeypatch, "run", "--json")
        said = capsys.readouterr()
        (repo / "base.json").write_text(said.out)
        assert LONG not in said.out + said.err
        # Every screen once for each form, and the ones that quote a word for each path, too.
        for args in SCREENS if where == WHERE[0] or form == "by its look" else QUOTING:
            run_cli(monkeypatch, *args)
            said = capsys.readouterr()
            assert LONG not in said.out + said.err, (where, args)
            seen += bool(said.out + said.err)
    assert seen >= len(SCREENS)  # each said something
    for path in repo.rglob("*"):
        if path.is_file() and ".git" not in path.parts and path.name != "evals-plus-plus.json":
            assert LONG not in path.read_text(errors="replace"), path


def test_the_first_rounds_screens_show_no_secret(repo, monkeypatch, capsys):
    put(repo, "hello.py", "print('hello')\n")
    words = ["env", "API_KEY=" + LONG, sys.executable, "hello.py"]
    config = json.dumps({"agent": {"command": words, "tools": {}}})
    (repo / "evals-plus-plus.json").unlink()
    for args in (("wire", "--config", config), ("test-call",)):
        run_cli(monkeypatch, *args)
        said = capsys.readouterr()
        assert LONG not in said.out + said.err, args
        assert "env … python" in said.out, (args, said)
    lines = " ".join(first.wiring_lines({"command": words, "tools": {}}, []))
    assert LONG not in lines and "env … python" in lines


def test_a_program_that_cannot_be_found_is_not_named_when_it_holds_a_secret(
    repo,
    monkeypatch,
    capsys,
):
    set_answers(repo, {"a": PASS})
    # `NAME=value` first is a shell's habit, and no program.
    for words, said in ((["TOKEN=" + SHORT, "x"], "…"), (["nowhere"], "nowhere")):
        put(repo, "evals-plus-plus.json", json.dumps({"agent": {"command": words, "tools": {}}}))
        assert run_cli(monkeypatch, "run") == 2
        err = capsys.readouterr().err
        assert f"cannot be found: {said}." in err and SHORT not in err


@pytest.mark.parametrize(
    ("command", "name"),
    [
        (["python3", "agent.py", "--api-key", SHORT], "agent"),
        (["python3", "agent.py", SHORT], "agent"),
        (["python3", "agent.py", "-k", SHORT], "agent"),
        (["python3", "agent.py", "--dbpass", SHORT], "agent"),
        (["python3", "runme", "-m", SHORT], "python3"),
        (["python3", "-m", "app.main", SHORT], "app.main"),
        (["support-bot", "--api-key", SHORT], "support-bot"),
        (["support-bot", f"--api-key={SHORT}"], "support-bot"),
        ([f"TOKEN={SHORT}"], "agent"),
        (["env", f"TOKEN={SHORT}", "python3", "bot.py"], "bot"),
        (["sh", "-c", f"python3 bot.py --token {SHORT}"], "sh"),
        (["bash", "-lc", SHORT], "bash"),
        ([f"python3 bot.py {SHORT}"], "agent"),
    ],
)
def test_the_agent_is_named_by_its_script_or_its_program_only(tmp_path, command, name):
    folder = make_folder(tmp_path, {}, {"a": {}}, command=command)
    canvas = build_canvas(folder, WHEN, None)
    assert canvas["agents"][0]["name"] == name
    assert SHORT not in json.dumps(canvas)


def test_fix_names_a_path_or_the_option_it_is_the_value_of(repo):
    (repo / "x").mkdir()
    for name in (LONG, "plain"):
        put(repo, f"x/{name}", "x")
    put(repo, ".gitignore", "x/\n")
    for words, said in (
        (["python3", "--key", "x/" + LONG], "names the value of --key, which git ignores"),
        (["python3", "--key=x/" + LONG], "names the value of --key, which git ignores"),
        (["python3", "-k", "x/" + LONG], "names x/" + LONG),  # a file in the repo is shown
        (["python3", "x/plain"], "names x/plain, which git ignores"),
    ):
        with pytest.raises(Stop) as stop:
            fix._refuse_left_out_paths(words, {"agent.py"})
        assert said in stop.value.message
        assert LONG in said or LONG not in stop.value.message


def test_a_reason_names_where_a_path_stands(repo):
    from evals_plus_plus.changed import since

    for words, said in (
        (["--rules", "/nowhere/a.md"], "names the value of --rules, which is outside the repo"),
        (["--api-key", "/" + LONG], "names the value of --api-key, which is outside the repo"),
        (["--api-key=/" + LONG], "names the value of --api-key, which is outside the repo"),
        (["-k", "/" + LONG], "names the value of -k, which is outside the repo"),
        (["/" + LONG], "names a path in word 3, which is outside the repo"),
        (["--password", "--" + SHORT, "/nowhere/x.md"], "names a path in word 5, which is outside"),
    ):
        cfg = {"agent": {"command": [sys.executable, "agent.py", *words], "tools": TOOLS}}
        put(repo, "evals-plus-plus.json", json.dumps(cfg))
        commit(repo)
        why = since("HEAD", repo).why
        assert said in why and LONG not in why and SHORT not in why


def test_a_reason_names_no_file_by_a_folder_it_does_not_name(repo):
    from evals_plus_plus.changed import since

    (repo / LONG).mkdir()
    put(repo, LONG + "/kept.md", "x")
    put(repo, LONG + "/rules.log", "x")
    with (repo / ".gitignore").open("a") as f:
        f.write("*.log\n")
    for words, said in (
        (["python3", LONG], f"git ignores {LONG}/rules.log, in {LONG}, which"),
        (["python3", "--api-key", LONG], "git ignores a file, in the value of --api-key, which"),
        (["sh", "-c", f"python3 {LONG}"], "git ignores a file, in a path in the text for a shell"),
    ):
        cfg = {"agent": {"command": words, "tools": TOOLS}}
        put(repo, "evals-plus-plus.json", json.dumps(cfg))
        commit(repo)
        why = since("HEAD", repo).why
        assert said in why and (LONG in said or LONG not in why), why


def test_a_message_of_git_about_a_path_of_the_command_is_not_repeated(repo, monkeypatch):
    from evals_plus_plus import changed

    git = changed._git

    def quotes(args, *more, **kw):
        if args[0] == "check-ignore":
            raise changed.Unsure(f"git said: pathspec '{args[-1]}' is beyond a symbolic link")
        return git(args, *more, **kw)

    monkeypatch.setattr(changed, "_git", quotes)
    for words in (["--api-key", "x/" + LONG], ["--rules", "x/a.md"]):
        cfg = {"agent": {"command": [sys.executable, "agent.py", *words], "tools": TOOLS}}
        put(repo, "evals-plus-plus.json", json.dumps(cfg))
        commit(repo)
        why = changed.since("HEAD", repo).why
        assert why == "git cannot read a path the agent's command names"
