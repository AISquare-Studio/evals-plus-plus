"""The scan's flags: each rule on code it must flag and on code close to it that it must leave
alone, what a secret's flag may say, and the command's exit codes."""

from __future__ import annotations

import json

import pytest

from evals_plus_plus import flags, keys, steps
from scan_fixtures import AWS, CLIENT_KEY, FLAGS, KEY, TRIPWIRE, tool
from suite_fixtures import build
from test_engine import run_cli


def flagged(folder, files: dict[str, str]) -> list[flags.Flag]:
    return flags.find(steps.find(build(folder, files)))


def cases(side: str) -> list:
    return [
        pytest.param(rule, name, text, id=f"{rule}: {name}")
        for rule, sides in FLAGS.items()
        for name, text in sides.get(side, {}).items()
    ]


def file_of(name: str) -> str:
    return "src/desk.ts" if name.endswith(".ts") else "desk.py"


def test_every_rule_has_code_it_flags_and_code_it_leaves_alone():
    assert set(FLAGS) == set(flags.RULES)
    for rule, sides in FLAGS.items():
        assert len(sides["hits"]) >= 2 and len(sides["misses"]) >= 2, rule


@pytest.mark.parametrize(("rule", "name", "text"), cases("hits"))
def test_a_true_hit_is_flagged_once_at_its_line(tmp_path, rule, name, text):
    found = [f for f in flagged(tmp_path, {file_of(name): text}) if f.rule == rule]
    assert len(found) == 1, found
    assert found[0].file == file_of(name)
    assert 1 <= found[0].line <= len(text.splitlines())
    assert found[0].severity == flags.RULES[rule][0]


@pytest.mark.parametrize(("rule", "name", "text"), cases("checked"))
def test_an_argument_that_something_reads_on_the_way_is_orange_and_not_red(
    tmp_path, rule, name, text
):
    (found,) = [f for f in flagged(tmp_path, {file_of(name): text}) if f.rule == rule]
    assert found.severity == "orange" and len(found.says) <= 140
    assert ("a check is there, look whether it is enough." in found.says) == (
        "a whole SQL statement" not in found.says
    )


@pytest.mark.parametrize(("rule", "name", "text"), cases("misses"))
def test_a_true_miss_is_left_alone(tmp_path, rule, name, text):
    found = flagged(tmp_path, {file_of(name): text})
    assert [f for f in found if f.rule == rule] == []
    # The fixture is read: with nothing found, any rule would leave it alone.
    assert steps.find(tmp_path).agents or steps.find(tmp_path).plain_calls


@pytest.mark.parametrize(("rule", "name", "text"), cases("misses"))
def test_a_true_miss_raises_no_red_flag_of_another_rule(tmp_path, rule, name, text):
    assert [f for f in flagged(tmp_path, {file_of(name): text}) if f.severity == "red"] == []


@pytest.mark.parametrize("rule", list(flags.RULES))
def test_each_flag_is_one_plain_sentence_and_one_fix_line(tmp_path, rule):
    name, text = next(iter(FLAGS[rule]["hits"].items()))
    flag = next(f for f in flagged(tmp_path, {file_of(name): text}) if f.rule == rule)
    for line in (flag.says, flag.fix):
        assert line.endswith(".") and "\n" not in line and len(line) <= 140, line
    assert flag.severity in ("red", "orange")
    red = {"argument-in-shell", "argument-in-eval", "argument-in-sql", "secret-in-code"}
    assert (flag.severity == "red") == (rule in red)


def test_a_flag_names_the_line_of_the_mistake(tmp_path):
    text = tool("x = 1\nos.system(command)\nreturn 'ok'")
    line = next(i for i, row in enumerate(text.splitlines(), 1) if "os.system" in row)
    (flag,) = flagged(tmp_path, {"desk.py": text})
    assert (flag.rule, flag.file, flag.line) == ("argument-in-shell", "desk.py", line)
    assert flag.says == "act puts an argument the model writes into a shell command."


@pytest.mark.parametrize("name", list(FLAGS["secret-in-code"]["hits"]))
def test_a_secret_is_never_printed(tmp_path, monkeypatch, capsys, name):
    build(tmp_path, {file_of(name): FLAGS["secret-in-code"]["hits"][name]})
    monkeypatch.chdir(tmp_path)
    for args in (["scan"], ["scan", "--json"]):
        assert run_cli(monkeypatch, *args) == 0
        said = "".join(capsys.readouterr())
        assert "secret-in-code" in said or "Its value is not shown here." in said
        for value in (KEY, AWS, CLIENT_KEY, "MIIEvQIBADAN"):
            for part in (value, value[4:16]):
                assert part not in said


# A key written where the scan prints a name: an agent's, a tool's, a file's it imports from.
NAMED = {
    "agent.py": tool('return "ok"').replace('name="Desk"', f'name="{KEY}"'),
    "tool.py": tool('return "ok"').replace(
        "@function_tool", f'@function_tool(name_override="{CLIENT_KEY}")'
    )
    + f'KEYS = {{"api_key": "{CLIENT_KEY}"}}\n',
    "same_line.py": tool('return "ok"').replace('name="Desk"', f'name="{CLIENT_KEY}"')
    + f'KEYS = {{"a": "{KEY}", "api_key": "{CLIENT_KEY}"}}\n',
    "handoff.py": tool('return "ok"') + f'Agent(name="Lead", handoffs=[Agent(name="{KEY}")])\n',
    "hosted.py": "import anthropic\n"
    "anthropic.Anthropic().messages.create(model='m', max_tokens=9,\n"
    f"    messages=[], tools=[{{'type': '{AWS}', 'name': '{AWS}'}}])\n",
    "key.ts": 'import { generateText } from "ai";\n'
    f'generateText({{ model, tools: {{ "{KEY}": {{ description: "x" }} }} }});\n',
    "url.ts": 'import { generateText } from "ai";\n'
    f'import {{ kit }} from "https://me:{CLIENT_KEY}@example.com/kit.js?token={CLIENT_KEY}";\n'
    "generateText({ model, tools: kit });\n",
}


@pytest.mark.parametrize("name", list(NAMED))
def test_a_secret_used_as_a_name_is_not_printed_either(tmp_path, monkeypatch, capsys, name):
    monkeypatch.chdir(build(tmp_path, {name: NAMED[name]}))
    for args in (["scan"], ["scan", "--json"]):
        assert run_cli(monkeypatch, *args) == 0
        said = "".join(capsys.readouterr())
        assert name in said  # the place is still given
        assert keys.HIDDEN in said or name == "url.ts"
        for value in (KEY, AWS, CLIENT_KEY):
            assert value[4:16] not in said


def test_a_secret_in_a_config_an_agent_imports_or_in_a_prompt_file_is_found(tmp_path):
    files = {
        "app/desk.py": tool('return "ok"', head="from app.config import KEY\n"),
        "app/config.py": f'KEY = "{KEY}"\n',
        "app/unrelated.py": f'KEY = "{KEY}"\n',
        "prompts/system.md": f"You are Desk.\nUse {AWS} to sign in.\n",
        "README.md": f"{AWS}\n",
        "tests/test_desk.py": f'KEY = "{KEY}"\n',
    }
    found = [(f.file, f.line) for f in flagged(tmp_path, files) if f.rule == "secret-in-code"]
    assert found == [("app/config.py", 1), ("prompts/system.md", 2)]


def test_red_comes_before_orange_and_the_order_is_stable(tmp_path):
    files = {
        "a.py": FLAGS["no-timeout"]["hits"]["requests"],
        "b.py": FLAGS["argument-in-shell"]["hits"]["os-system"],
        "c.py": FLAGS["argument-in-eval"]["hits"]["eval"],
    }
    found = flagged(tmp_path, files)
    assert [f.severity for f in found] == ["red", "red", "orange"]
    assert [f.file for f in found] == ["b.py", "c.py", "a.py"]
    assert found == flags.find(steps.find(tmp_path))


def test_a_tool_no_readable_list_names_is_still_checked(tmp_path):
    text = tool("return os.popen(command).read()").replace("tools=[act]", "tools=load()")
    found = steps.find(build(tmp_path, {"desk.py": text}))
    assert [t.name for t in found.unlisted] == ["act"]
    assert [f.rule for f in flags.find(found)] == ["argument-in-shell"]


@pytest.mark.parametrize(
    ("name", "strict", "code"),
    [("red", False, 0), ("red", True, 1), ("orange", True, 0), ("none", True, 0)],
)
def test_the_exit_code_is_1_only_for_a_red_flag_under_strict(
    tmp_path, monkeypatch, capsys, name, strict, code
):
    text = {
        "red": FLAGS["argument-in-eval"]["hits"]["eval"],
        "orange": FLAGS["no-timeout"]["hits"]["requests"],
        "none": tool('return "ok"'),
    }[name]
    monkeypatch.chdir(build(tmp_path, {"desk.py": text}))
    extra = ["--strict"] if strict else []
    assert run_cli(monkeypatch, "scan", *extra) == code
    out = capsys.readouterr().out
    assert run_cli(monkeypatch, "scan", "--json", *extra) == code
    data = json.loads(capsys.readouterr().out)
    want = [] if name == "none" else [name]
    assert [f["severity"] for f in data["flags"]] == want
    assert ("✗ 1 red" in out) == (name == "red") and ("! 1 orange" in out) == (name == "orange")


def test_the_scan_never_says_an_agent_is_safe_or_ready(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(build(tmp_path, {"desk.py": tool('return "ok"')}))
    for args in (["scan"], ["scan", "--json"]):
        run_cli(monkeypatch, *args)
        out = capsys.readouterr().out.lower()
        assert not [w for w in ("safe", "ready", "secure", "no problem", "all good") if w in out]
        if "--json" not in args:
            assert "no flag is not a pass" in out


def test_the_rules_run_and_import_nothing(tmp_path):
    files = {
        file_of(name).replace("desk", f"d{i}"): text if name.endswith(".ts") else TRIPWIRE + text
        for i, (name, text) in enumerate(
            (n, t) for sides in FLAGS.values() for n, t in sides["hits"].items()
        )
    }
    assert len(flagged(tmp_path, files)) >= len(files)
    assert not (tmp_path / "RAN").exists()
