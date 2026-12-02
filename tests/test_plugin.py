import json
import re
from pathlib import Path

import evals_plus_plus

ROOT = Path(__file__).resolve().parent.parent
PLUGIN = ROOT / "plugins" / "claude-code"


def frontmatter_name(skill: Path) -> str:
    match = re.search(r"^name: (.+)$", skill.read_text(), re.MULTILINE)
    assert match, skill
    return match.group(1)


def test_every_manifest_carries_the_package_name_and_version():
    pyproject = re.search(r'^version = "(.+)"$', (ROOT / "pyproject.toml").read_text(), re.M)
    assert pyproject and pyproject.group(1) == evals_plus_plus.__version__
    for manifest in (PLUGIN / ".claude-plugin" / "plugin.json", PLUGIN / "plugin.json"):
        data = json.loads(manifest.read_text())
        assert (data["name"], data["version"]) == (
            "evals-plus-plus",
            evals_plus_plus.__version__,
        ), manifest


def test_the_build_backend_installs_on_the_oldest_python_the_package_supports():
    # hatchling 1.30 and later need Python 3.10; 1.27 is the first to read the SPDX `license`.
    text = (ROOT / "pyproject.toml").read_text()
    assert re.search(r'^requires-python = ">=3\.9"$', text, re.M)
    floor = re.search(r'^requires = \["hatchling>=(\d+)\.(\d+)', text, re.M)
    assert floor and (1, 27) <= (int(floor.group(1)), int(floor.group(2))) < (1, 30)


def test_the_marketplace_lists_this_plugin():
    market = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text())
    [entry] = market["plugins"]
    assert entry["source"] == "./plugins/claude-code"
    assert entry["name"] == market["name"] == "evals-plus-plus"


def test_only_claude_code_reads_the_evals_plus_plus_skill():
    # `+` cannot be a skill folder name (Claude Code reads it as `-`), so the alias keeps its
    # name in frontmatter, outside the skills/ folder other tools scan.
    assert frontmatter_name(PLUGIN / "skills" / "evals-plus-plus" / "SKILL.md") == "evals-plus-plus"
    assert [p.name for p in (PLUGIN / "skills").iterdir()] == ["evals-plus-plus"]
    assert frontmatter_name(PLUGIN / "claude-only" / "pp" / "SKILL.md") == "evals++"
    manifest = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text())
    assert manifest["skills"] == ["./claude-only/"]


def test_only_the_user_starts_a_run():
    # A run calls the user's agent, which can cost money.
    for skill in (PLUGIN / "skills" / "evals-plus-plus", PLUGIN / "claude-only" / "pp"):
        text = (skill / "SKILL.md").read_text()
        assert re.search(r"^disable-model-invocation: true$", text, re.MULTILINE), skill


def test_the_plugin_installs_nothing_by_name():
    # The plug-in runs its own engine copy: a fetch by name runs whatever the index serves today.
    for path in PLUGIN.rglob("*"):
        if path.is_file():
            text = path.read_text(errors="replace")
            assert "uvx" not in text and "pip install evals-plus-plus" not in text, path


SKILLS = (
    PLUGIN / "skills" / "evals-plus-plus" / "SKILL.md",
    PLUGIN / "claude-only" / "pp" / "SKILL.md",
)


def split_skill(skill: Path) -> tuple[dict[str, str], str]:
    _, head, body = skill.read_text().split("---\n", 2)
    fields = dict(line.split(": ", 1) for line in head.splitlines())
    return fields, body


def section(body: str, title: str) -> str:
    match = re.search(rf"^## {title}\n(.*?)(?=^## |\Z)", body, re.MULTILINE | re.DOTALL)
    assert match, title
    return match.group(1)


def test_both_command_names_carry_one_body():
    # Two copies of the loop would drift; the frontmatter is the only difference.
    portable, claude_only = (split_skill(s)[1] for s in SKILLS)
    assert portable == claude_only


def test_the_skill_keeps_the_never_cut_list_word_for_word():
    # The never-cut list of 07_V0_BUILD.md, word for word, as the skill states it.
    body = split_skill(SKILLS[0])[1].lower()
    for rule in (
        "only repeat failures are shown, except leaks",
        "either way a break is saved only on the developer's yes",
        "nothing is saved without the developer's yes; one yes can keep all the breaks shown, "
        "or the developer can choose them one by one",
        "no file changes without a yes",
        "the call count is said before a round and the tool asks",
        "nothing is sent anywhere",
        "every entry has a true hit and a true miss",
        "`/evals-plus-plus` is the documented command and `/evals++` the extra one",
        'the live gate before the word "ready"',
    ):
        assert rule in body, rule


def test_the_portable_skill_keeps_to_the_standard_plus_one_field():
    portable, claude_only = (set(split_skill(s)[0]) for s in SKILLS)
    standard = {"name", "description", "license", "compatibility", "metadata", "allowed-tools"}
    assert portable - standard == {"disable-model-invocation"}
    assert "argument-hint" in claude_only


def test_the_documented_command_comes_first():
    usage = re.search(r"```\n(/evals.*?)```", split_skill(SKILLS[0])[1], re.DOTALL)
    assert usage
    assert usage.group(1).index("/evals-plus-plus") < usage.group(1).index("/evals++")


def test_text_a_developer_reads_has_no_em_dash_and_no_retired_name():
    retired = "evals" + "pp"
    for path in [*ROOT.rglob("*.md"), *SKILLS]:
        if ".git" in path.parts or ".venv" in path.parts:
            continue
        text = path.read_text()
        assert "—" not in text, path
        assert not re.search(rf"\b{retired}\b", text), path


def test_the_analysis_skips_a_break_rounds_result_file():
    # A break round writes a result file for its drafts; dismissed drafts are not the agent's cases.
    analysis = section(split_skill(SKILLS[0])[1], "Analysis")
    assert "every key of `verdicts` is a file in `evals/cases/` now" in analysis


def test_tool_entries_need_an_agent_that_prints_tool_calls():
    # From plain text the engine sees no tool call, so every tool input is a false break.
    brk = section(split_skill(SKILLS[0])[1], "Break")
    assert "the wrapper must print the JSON form with their names in `tool_calls`" in brk
    assert "Draft a tool entry only when you have seen the agent print `tool_calls`" in brk


def test_every_manifest_describes_the_plugin_the_same_way():
    market = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text())
    descriptions = {market["plugins"][0]["description"]}
    for manifest in (PLUGIN / ".claude-plugin" / "plugin.json", PLUGIN / "plugin.json"):
        descriptions.add(json.loads(manifest.read_text())["description"])
    [description] = descriptions
    assert "break" in description and "flip" not in description
