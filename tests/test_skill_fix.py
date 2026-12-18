"""The skill's fix: the call count first, the work on a copy, one yes to apply, and the break
round's held-back inputs, never shown."""

import fnmatch
import re

from test_plugin import PLUGIN, SKILLS, section, split_skill

BODY = split_skill(SKILLS[0])[1]
FIX = section(BODY, "Fix")
BREAK = section(BODY, "Break")
STEP9 = BREAK[BREAK.index("9. Save.") : BREAK.index("10. End the round")]
HELPER = PLUGIN / "claude-only" / "held-back" / "SKILL.md"
DRAFTER = PLUGIN / "agents" / "held-back-drafter.md"


def test_fix_and_fix_n_are_commands_of_both_skills():
    for skill in SKILLS:
        body = split_skill(skill)[1]
        assert (
            "- `fix`, or `fix` and a number: try a fix on a copy of the repo and prove it." in body
        )
        assert "/evals-plus-plus fix [n]         tries a fix on a copy and checks it." in body
    assert "fix [n]" in split_skill(SKILLS[1])[0]["argument-hint"]


def test_the_line_printed_before_the_proof_says_the_fix_is_checked_in_both_skills():
    for skill in SKILLS:
        body = split_skill(skill)[1]
        assert "6. Print `Checking it: <N> calls to <agent>.`" in body
        assert "Proving it" not in body
    security = (PLUGIN.parent.parent / "SECURITY.md").read_text(encoding="utf-8")
    assert "for `fix` to check a fix on." in security


def test_the_call_count_comes_first_and_the_files_change_only_on_the_apply_yes():
    order = [
        FIX.index("**Evals++** · fix · counting the calls"),
        FIX.index("scripts/evals-plus-plus fix --count`. It runs nothing."),
        FIX.index("header `Fix?`"),
        FIX.index("question: the line `Try a fix on a copy of your repo, then check it: <N> calls"),
        FIX.index("scripts/evals-plus-plus fix --copy`"),
        FIX.index("Change files under `.evals-plus-plus/try/` only"),
        FIX.index("scripts/evals-plus-plus fix --prove`"),
        FIX.index("header `Apply`"),
        FIX.index("scripts/evals-plus-plus fix --apply`"),
    ]
    assert order == sorted(order)
    assert "never a file of the developer's" in FIX
    assert "except a fix on its `Apply` yes" in section(BODY, "Rules that never change")


def test_fix_n_follows_the_scorecards_number_by_case_name():
    assert "it is the scorecard's failure n, found under `TO FIX` by its case name" in FIX
    assert "else it is line n of `TO FIX`" in FIX


def test_fix_n_counts_and_proves_one_case_with_its_failure_modes_held_back_cases_only():
    assert "run `sh ${CLAUDE_PLUGIN_ROOT}/scripts/evals-plus-plus fix --count <case>`" in FIX
    assert "with the held-back cases of its failure mode only and every saved case" in FIX
    assert "fix --prove`, with ` <case>` after it for `fix <n>`, the same case as step 2" in FIX


def test_the_fix_question_holds_the_count_block_and_never_the_list():
    question = FIX[FIX.index("header `Fix?`") : FIX.index("Text form:", FIX.index("header `Fix?`"))]
    assert "the engine's lines under its first line, down to its first blank line" in question
    assert "Add nothing else, not the `TO FIX` list" in question
    assert "one per line" not in question


def test_the_apply_question_names_the_new_cases_apart():
    assert "start `passed both`, `at least once`, `not counted`, `held back` and `regressed`" in FIX


def test_a_refusal_before_the_copy_never_says_a_copy_stays():
    block = FIX[FIX.index("The fix's error block") :]
    assert "Your files have not changed.<copy>" in block
    assert "`<copy>` is ` The copy stays in .evals-plus-plus/try/.` once step 4 made it" in block


def test_each_fix_question_has_its_text_form():
    assert FIX.count("header `") == 2
    assert FIX.count("Text form:") == 2
    assert "option 2 `Show me the diff first`" in FIX and "option 3 `Not now`" in FIX
    assert "Apply the fix to <files>? Your files have not changed yet." in FIX


def test_the_proof_shows_the_engines_verdicts_and_never_its_own():
    assert "Never call a case fixed unless the engine marked it `fixed`" in FIX
    assert "never call the agent ready or safe" in FIX


def test_every_fix_template_ends_with_sent_nothing():
    blocks = [b for b in re.findall(r"~~~markdown\n(.*?)~~~", FIX, re.S) if "sent" in b]
    assert len(blocks) == 5
    for block in blocks:
        assert block.strip().splitlines()[-1].strip() == "Evals++ sent nothing."


def test_not_now_prints_its_fixed_lines_and_no_word_on_the_proof():
    step = FIX[FIX.index("On `Not now` or `n`") : FIX.index("\n9. ")]
    assert "print this, and nothing else, and stop: no word of your own on what the proof" in step
    [block] = re.findall(r"~~~markdown\n(.*?)~~~", step, re.S)
    assert [line.strip() for line in block.strip().splitlines()] == [
        "The fix was not applied. The copy stays in .evals-plus-plus/try/.",
        "Evals++ sent nothing.",
    ]


def test_the_fix_never_changes_the_config_or_the_cases():
    assert "never the copy's `evals-plus-plus.json` or a case, which the engine refuses" in FIX


def test_the_break_round_hands_the_held_back_inputs_to_a_helper_and_never_drafts_them():
    assert (
        "Never draft them yourself: a separate helper does, apart from this conversation" in STEP9
    )
    call = "call the Skill tool with skill `evals-plus-plus:held-back` and args `<r>`"
    assert call in STEP9
    # The helper reads this round's drafts file, so it runs after the cases and before step 10.
    assert STEP9.index("Write each kept break to `evals/cases/") < STEP9.index(call)
    assert "Never read that folder and never ask the helper what it wrote." in STEP9
    assert "With no break kept, call no helper and hold nothing back." in STEP9
    assert "When the helper returns any other line, or there is no such skill" in STEP9
    for said in ("draft 2 more inputs from the same entry", "one Write call to `.evals-plus"):
        assert said not in STEP9


def test_the_round_end_says_what_is_true_of_the_held_back_inputs():
    assert (
        "Held back <H> more inputs for `/evals-plus-plus fix`, drafted by a separate helper so "
        "the fix is written without seeing them. Claude Code keeps the helper's own transcript "
        "on this machine, where they can still be read." in BREAK
    )
    assert "They are not shown, so a fix cannot learn them." not in BODY
    rule = section(BODY, "Rules that never change")
    assert "Held-back inputs are never drafted, read, quoted or shown in this conversation." in rule
    assert "This is a rule you keep, not a lock" in rule
    assert "Never read `.evals-plus-plus/held-back/`." in FIX


def test_the_main_skill_may_start_the_helper_and_may_not_write_held_back_inputs():
    for skill in SKILLS:
        grant = split_skill(skill)[0]["allowed-tools"]
        assert "Skill(evals-plus-plus:held-back) Skill(evals-plus-plus:held-back *)" in grant
        assert "held-back/" not in grant


def helper() -> tuple[dict[str, str], str]:
    return split_skill(HELPER)


def test_the_helper_is_a_forked_skill_that_waits_on_a_plugin_agent():
    fields, _ = helper()
    assert fields["name"] == "held-back"
    assert fields["context"] == "fork"
    assert fields["agent"] == "evals-plus-plus:held-back-drafter"
    # Without this the helper runs in the background and the round ends before its count.
    assert fields["background"] == "false"
    assert fields["user-invocable"] == "false"
    assert "disable-model-invocation" not in fields


def test_the_helpers_agent_has_only_the_tools_it_needs():
    fields, body = split_skill(DRAFTER)
    assert fields["name"] == "held-back-drafter"
    assert fields["tools"] == "Bash, Write"
    for unused in ("permissionMode", "hooks", "mcpServers", "disallowedTools"):
        assert unused not in fields
    assert "never an input, a check or a summary of what you wrote" in body


def test_the_helpers_grant_covers_its_two_commands_and_its_one_write():
    fields, body = helper()
    grant = fields["allowed-tools"].rsplit(" ", 1)
    bash = "Bash(sh ${CLAUDE_PLUGIN_ROOT}/scripts/evals-plus-plus hold-back *)"
    assert fields["allowed-tools"] == bash + " Edit(.evals-plus-plus/held-back/*)"
    prefix = bash[len("Bash(") : -len("*)")]
    run = re.findall(r"`(sh \$\{CLAUDE_PLUGIN_ROOT\}[^`]*)`", body)
    assert run == [
        "sh ${CLAUDE_PLUGIN_ROOT}/scripts/evals-plus-plus hold-back --brief <r>",
        "sh ${CLAUDE_PLUGIN_ROOT}/scripts/evals-plus-plus hold-back --keep <r>",
    ]
    assert all(r.startswith(prefix) for r in run)
    # Claude Code matches a file write only against an Edit rule: a Write(path) rule never does.
    assert not [g for g in grant if g.startswith("Write(")]
    assert fnmatch.fnmatch(".evals-plus-plus/held-back/draft-3.json", grant[1][5:-1])


def test_the_helper_writes_once_through_the_engine_and_replies_with_its_count_only():
    _, body = helper()
    assert body.count("with one Write call to `write_to`") == 1
    assert "Reply with the line it printed, `Held back <H> inputs for <k> failure modes.`" in body
    assert "and nothing else." in body
    assert "Never print, quote, list or sum up an input or a check" in body
    assert body.index("hold-back --brief <r>") < body.index("one Write call to `write_to`")
    assert body.index("one Write call to `write_to`") < body.index("hold-back --keep <r>")


def test_the_helper_drafts_held_back_inputs_like_the_breaks_that_broke():
    _, body = helper()
    assert "and `broke`, the inputs of its breaks the developer kept;" in body
    line = (
        "Draft each input to break the agent the way its entry's `broke` inputs did, not like "
        "the other `shown` inputs, which it mostly passed: a held-back input it passes before "
        "the fix cannot show the fix worked."
    )
    assert body.count(line) == 1
    assert body.index(line) < body.index("one Write call to `write_to`")


def test_the_readme_says_a_fix_is_checked_and_each_link_reaches_its_section():
    readme = (PLUGIN.parent.parent / "README.md").read_text()
    assert "\n## Fix it, and check it\n" in readme
    assert "and prove it" not in readme and "#fix-it-and-prove-it" not in readme
    assert readme.count("](#fix-it-and-check-it)") == 3
