"""Each word typed after the command, or pasted text, reaches its own part of the skill, in
both skills."""

import re

from test_plugin import SKILLS, section, split_skill

# For each word after the command: its routing line's start, its usage line's start, and the
# skill section that word runs.
ROUTES = {
    "": (
        '- Nothing typed: do the first round (see "First round")',
        "/evals-plus-plus                 finds your agent, breaks it",
        "First round",
    ),
    "scan": (
        "- `scan`: do the analysis.",
        "/evals-plus-plus scan            where this repo's evals stand.",
        "Analysis",
    ),
    "break": (
        "- `break` and an agent name: do a break round on that agent.",
        "/evals-plus-plus break <agent>   about 20 hard inputs, each run twice.",
        "Break",
    ),
    "run": (
        "- `run`: run the saved cases.",
        "/evals-plus-plus run             runs the saved cases twice.",
        "Run",
    ),
    "fix": (
        "- `fix`, or `fix` and a number: try a fix on a copy of the repo",
        "/evals-plus-plus fix [n]         tries a fix on a copy and checks it.",
        "Fix",
    ),
    "complaint": (
        '- `complaint` and text: read the text as a user\'s complaint (see "Complaint").',
        "/evals-plus-plus <complaint>     a user's complaint becomes a case.",
        "Complaint",
    ),
    "<pasted text>": (
        "- Other text of three words or more, which does not start with a word above and is not "
        'an agent\'s name: read it as a complaint too (see "Complaint").',
        "/evals-plus-plus <complaint>     a user's complaint becomes a case.",
        "Complaint",
    ),
}
WORDS = ("scan", "break", "run", "fix", "complaint")


def routing(body: str) -> tuple[list[str], list[str]]:
    head = body[: body.index("## Rules that never change")]
    lines = [x for x in head.splitlines() if x.startswith("- ")]
    usage = re.search(r"```\n(/evals.*?)```", head, re.S).group(1).splitlines()
    return lines, usage


def test_each_word_after_the_command_has_one_route_one_usage_line_and_its_section():
    for skill in SKILLS:
        body = split_skill(skill)[1]
        lines, usage = routing(body)
        for word, (route, use, title) in ROUTES.items():
            assert [x for x in lines if x.startswith(route)], (skill.name, word)
            assert [x for x in usage if x.startswith(use)], (skill.name, word)
            assert section(body, title).strip(), (skill.name, word)
        assert lines[-1].startswith("- Anything else"), skill.name
        assert usage[-1] == "/evals++ does the same."


def test_pasted_text_is_a_complaint_only_after_every_word_and_before_anything_else():
    for skill in SKILLS:
        lines = routing(split_skill(skill)[1])[0]
        at = {w: next(i for i, x in enumerate(lines) if x.startswith(ROUTES[w][0])) for w in ROUTES}
        assert max(at[w] for w in WORDS) < at["<pasted text>"] < len(lines) - 1, skill.name


def test_the_short_name_hints_every_command_word():
    hint = split_skill(SKILLS[1])[0]["argument-hint"]
    for word in ("scan", "break", "run", "fix"):
        assert word in hint, word
