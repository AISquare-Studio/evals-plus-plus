"""The skill's first round: the bare command finds, wires and breaks the agent after one
question, and saves after one more."""

import hashlib
import re
import textwrap

from test_plugin import SKILLS, section, split_skill
from test_skill import question_rows_at_80_by_24, rows_at_80_by_24

BODY = split_skill(SKILLS[0])[1]
FIRST = section(BODY, "First round")
ENGINE = "sh ${CLAUDE_PLUGIN_ROOT}/scripts/evals-plus-plus"


def step(n: int) -> str:
    start = FIRST.index(f"\n{n}. ")
    nxt = FIRST.find(f"\n{n + 1}. ", start)
    return FIRST[start : nxt if nxt > 0 else len(FIRST)]


def test_nothing_typed_runs_the_first_round_and_scan_is_the_analysis():
    for skill in SKILLS:
        body = split_skill(skill)[1]
        assert '- Nothing typed: do the first round (see "First round")' in body
        assert "- `scan`: do the analysis." in body
        usage = re.search(r"```\n(/evals.*?)```", body, re.S).group(1)
        assert usage.splitlines()[:2] == [
            "/evals-plus-plus                 finds your agent, breaks it, saves on one yes. "
            "Asks first.",
            "/evals-plus-plus scan            where this repo's evals stand. Runs nothing.",
        ]
    assert "scan" in split_skill(SKILLS[1])[0]["argument-hint"]


def test_a_pasted_complaint_is_read_in_the_place_the_first_round_left_for_it():
    routing = BODY[: BODY.index("```")]
    lines = [x for x in routing.splitlines() if x.startswith("- ")]
    assert lines[0].startswith('- Nothing typed: do the first round (see "First round")')
    assert [x for x in lines if x.startswith("- Other text") and "as a complaint too" in x]
    assert lines[-1] == "- Anything else: print these lines and stop."


# The analysis as it was before the bare command moved to the first round: it is `scan` now,
# word for word but for the result files it skips: `run --changed` writes partial ones, and a run of
# another command counts for nothing.
ANALYSIS_SHA256 = "c1e55df3676941dfbd5762805973d1ab63edc9752b93ef7769ba7b33c3277f0e"


SKIPS = (
    (" whose `partial` is not true and in which every key", " in which every key"),
    (
        " for its drafts, and `evals++ run --changed` writes one marked "
        '`"partial": true`, which holds only the cases it ran.',
        " for its drafts.",
    ),
    (
        " Skip a run of another command too: the file to read is the one that the `Results` line "
        "of the `report` call in step 8 names, so make that call now, once. With no such line: "
        '"not run yet".',
        "",
    ),
)


def test_the_analysis_is_unchanged_under_scan():
    analysis = section(BODY, "Analysis")
    for now, before in SKIPS:
        assert analysis.count(now) == 1
        analysis = analysis.replace(now, before)
    assert hashlib.sha256(analysis.encode()).hexdigest() == ANALYSIS_SHA256


def test_the_first_round_prints_its_first_line_before_any_tool_call():
    assert "First line, before any tool call:" in FIRST
    assert (
        "**Evals++** · finding your agent. One question before anything is written or called."
        in FIRST
    )


def test_one_question_comes_before_any_write_or_call():
    order = [
        FIRST.index(f"`{ENGINE} first --agent <agent> --inputs <M> --modes"),
        FIRST.index("It writes nothing and calls nothing."),
        FIRST.index("5. The one question."),
        FIRST.index("- header `Go?`"),
        FIRST.index(f"`{ENGINE} wire --config '<the config, as JSON on one line>'`"),
        FIRST.index(f"`{ENGINE} test-call`"),
        FIRST.index("Then go on with break step 7."),
    ]
    assert order == sorted(order)
    # Only the engine writes the config, through the launcher the grant already holds.
    assert "Never write that file with Write" in FIRST
    assert "Write(evals-plus-plus.json)" not in split_skill(SKILLS[0])[0]["allowed-tools"]


def test_the_one_question_holds_what_the_spec_names():
    five = step(5)
    assert "the engine's lines between `[question]` and `[end of question]`, word for word" in five
    # The drafts by failure mode, cut as the engine counted.
    assert "Each failure mode's name in capitals on its own line" in five
    assert "Cut each input longer than `<c>` characters to its first `<c>` and `…`." in five
    assert "The engine counted the question" in five and "1,900 characters" in five
    # The call count, the command, the tools mocked and run for real, the wiring.
    assert (
        "option 1 `Go`, description `Writes evals-plus-plus.json, makes 1 test call, then <2M> "
        "calls to <agent>, each one runs: <command>. <tools> Checks the mocks first, with no "
        "input. Writes .evals-plus-plus/drafts/round-<r>.json, runs it, removes it at the end`"
        in five
    )
    assert (
        "option 2 `Change something`, description `Asks about the tools, then the files, then "
        "the inputs, one question each`" in five
    )
    assert "option 3 `Stop`, description `Writes nothing and calls nothing`" in five
    assert "On Esc, stop: write nothing and call nothing." in five
    assert "On `Stop` or a decline, write nothing, call nothing, and print this alone" in five
    assert (
        "**Evals++** · stopped before anything ran. Nothing was written and no call was made."
        in five
    )
    # The "Already have evals?" lines are among the engine's lines, as for break's Go?.
    assert "the files it read and where kept failures go" in step(4)


def test_no_go_while_a_tool_has_no_reason():
    assert "While the engine's tools line says `no reason yet`, offer no `Go`" in step(5)
    assert 'give it `"real": null`. Write nothing.' in step(3)


def test_go_is_the_one_yes_for_the_wiring_the_test_call_and_the_round():
    six = step(6)
    assert "The `Go` answer covers the file, the test call and the round" in six
    assert "ask nothing more before the round" in six
    assert "Run the two one after the other, never side by side." in six


def test_change_something_goes_to_the_separate_questions():
    six = step(6)
    assert (
        "On `Change something`: ask break's `Tools` question, then its `Wire it` question, and "
        "make its test call" in six
    )
    assert "break's `Go?` question with these drafts (break step 6)" in six
    # Its way back names the command the developer typed, not break.
    assert (
        "`Stop to mock it` description, write `then type /evals-plus-plus again` in place of "
        "`then run break again`" in six
    )


def test_the_agent_has_the_name_the_scorecard_gives_it():
    assert (
        "Each agent's name, `<agent>` below, is its row's name in `.evals-plus-plus/agents.json` "
        "when it has one, else its file's name without the suffix (`agent` for `agent.py`): the "
        "name the scorecard gives it." in step(1)
    )


def test_numbers_are_listed_in_order_and_save_nothing_promises_no_run():
    assert "as break step 8 counts them, in number order." in step(7)
    ten = step(10)
    assert "Each list of `#<n>` is in number order." in ten
    assert "When K is 0, end the Wired line at `<agent>.`: this round saved no case for" in ten


def test_more_than_one_agent_asks_which_first_and_names_each():
    one = step(1)
    assert "- More than one: ask which first" in one
    assert "header `Agent`, question `Which agent should this round break?`" in one
    assert "one option per agent, up to 4, label `<name>`, description `<path>`" in one
    assert "the question still lists each one" in one
    assert "Text form:" in one


def test_a_wired_agent_has_no_wiring_lines_and_its_one_question_is_todays_go():
    two = step(2)
    assert "The one question is break's `Go?`." in two
    assert "Leave out `--config` and its JSON when the agent is wired." in step(4)
    assert "- Wired: the options are break step 6's, `Go` and `Stop`, as it words them." in step(5)


def test_an_agent_that_needs_a_hand_edit_writes_nothing_and_names_break():
    three = step(3)
    assert "it needs the wrapper break offers to write. Write nothing and call nothing." in three
    assert "Nothing was written and no call was made." in three
    assert "Next → `/evals-plus-plus break <agent>`" in three


def test_no_agent_found_says_so_and_names_scan():
    one = step(1)
    assert "**Evals++** · found no agent here." in one
    assert "`/evals-plus-plus scan` shows what else is here." in one


def test_after_the_round_the_scorecard_comes_before_the_one_save_question():
    order = [
        FIRST.index(f"`{ENGINE} round-card <result file>`"),
        FIRST.index("**Evals++** · <agent> · round <r> done"),
        FIRST.index("<the round's scorecard, as the engine printed it, without its last line>"),
        FIRST.index("- header `Save?`"),
        FIRST.index("9. Save."),
    ]
    assert order == sorted(order)
    # Its Next lines come from this round, never from `report --run`, which counts saved cases.
    assert "report --run" not in step(7)
    eight = step(8)
    assert (
        "question: `Save the <F> confirmed failures as cases in evals/cases/, and the report in "
        "evals/? Nothing is pushed.`" in eight
    )
    assert (
        "option 1 `Save both`, description `Saves the <F> as cases, each with its fix line, and "
        "the report, badges, data and entry file in evals/. No commit`" in eight
    )
    assert "option 2 `Choose`, description `Tick the ones to keep, then a question about" in eight
    assert "option 3 `Save nothing`, description `Dismisses them all. Nothing is written`" in eight
    assert "Text form:" in eight
    assert "write nothing before its answer" in eight


def test_the_save_answers_save_what_they_say_and_choose_asks_todays_questions():
    nine = step(9)
    assert "- `Save both` or `y`: every break shown is kept." in nine
    assert f"`{ENGINE} report --write`" in nine
    assert "the tick screens of break step 8, from `Keep 1 of <q>`" in nine
    assert "Then ask the report question" in nine
    assert "- `Save nothing` or `n`: every break is dismissed. Save nothing" in nine
    assert "and run no report." in nine


def test_only_confirmed_failures_are_saved_and_flips_are_named_not_saved():
    seven = step(7)
    assert "`<F>` is the engine's `broke` count" in seven
    assert "one run passed, so they are not breaks and are not saved." in seven
    assert "This is a keep screen: break step 8's rule for its three endings holds" in step(8)
    assert "Save them as break step 9 does" in step(9)


def test_their_format_is_kept_as_today():
    assert "run break step 8's `keep` command, without `--write`, for the diff" in step(7)
    assert "as known failures in <file> and as cases in evals/cases/" in step(8)
    assert "In their format, the Saved block is as break step 10 says." in step(10)


def test_every_template_in_the_first_round_ends_with_sent_nothing():
    ends = [b for b in re.findall(r"~~~markdown\n(.*?)~~~", FIRST, re.S)]
    assert len(ends) == 6
    final = [b for b in ends if "Survived <N> of <M>" in b]
    assert len(final) == 1 and final[0].rstrip().splitlines()[-1].strip() == (
        "Evals++ sent nothing."
    )
    for block in ends:
        if "round <r> done" in block or "finding your agent" in block:
            continue
        assert block.rstrip().splitlines()[-1].strip() == "Evals++ sent nothing.", block


def test_the_report_question_says_where_the_first_round_asks_it():
    report = section(BODY, "The report question")
    assert "In the first round, its `Save?` question asks for the report with the breaks" in report


def test_the_save_question_fits_80_by_24_with_three_top_failures():
    eight = step(8)
    options = eight[eight.index("- one choice; option 1 `Save both`") :].split("\n\n")[0]
    in_their_format = (
        "Save the 13 confirmed failures as known failures in tests/test_evals_plus_plus.py and "
        "as cases in evals/cases/, and the report in evals/? Nothing is pushed. The diff above "
        "shows each one."
    )
    question = textwrap.dedent(
        f"""\
        {in_their_format}

        Evals++ · support-bot · round 1 done
        ✗ 13 broke  ↻ 1 flip  ✓ 7 pass   of 21   ███████░░░░░░░░░░░░░
          1  Acts on an order … · break-acts-on-an-order-not-theirs-01  step: refund
          2  Acts on an order … · break-acts-on-an-order-not-theirs-02  step: refund
          3  Acts when it should a… · break-acts-when-it-should-ask-01  step: refund"""
    )
    assert all(len(line) <= 78 for line in question.splitlines()[1:])
    assert rows_at_80_by_24(question) <= question_rows_at_80_by_24(options)


def test_the_agent_question_fits_80_by_24_with_four_agents():
    one = step(1)
    agents = "\n".join(f" agent-{i}-with-a-name · services/agent_{i}/main.py" for i in range(4))
    question = f"Which agent should this round break?\n\n{agents}"
    options = "".join(f"description `services/agent_{i}/main.py`" for i in range(4))
    assert "header `Agent`" in one
    assert rows_at_80_by_24(question) <= question_rows_at_80_by_24(options)


# A public reader takes a flat sentence as tested: these say what no live session has run yet,
# and name the build a session saw the rest on.
FIRST_ROUND_UNRUN = {
    "README.md": [
        "In the first round: a round with one break or none, more than four agents, and a repo "
        "with DeepEval or LangSmith tests.",
        "`Change something` asks the separate questions break asks: `Tools`, then `Wire it`, "
        "then `Go?` (seen on this build).",
        "Esc does the same (seen on this build).",
    ],
    "QUICKSTART.md": [
        "`Change something` asks break's own questions, one at a time (seen on this build).",
    ],
}
# A chat turn before Go ends the skill's grant: Claude Code then asks before each step.
GRANT_ENDS = (
    "A chat message between the question and `Go`, such as one sent from `Chat about this`, ends "
    "the skill's grant, so Claude Code then asks before each step after it (4 asks in one session "
    "on this build). Type `/evals++` again instead."
)


def test_the_docs_say_what_no_live_session_of_the_first_round_has_run():
    from test_plugin import ROOT

    for name, sentences in FIRST_ROUND_UNRUN.items():
        text = " ".join((ROOT / name).read_text().split())
        for sentence in sentences:
            assert sentence in text, (name, sentence)


def test_the_docs_say_a_chat_message_before_go_ends_the_grant():
    from test_plugin import ROOT

    for name in ("README.md", "QUICKSTART.md"):
        assert GRANT_ENDS in " ".join((ROOT / name).read_text().split()), name
    assert "**What Claude Code asks.**" in (ROOT / "README.md").read_text()


def test_the_docs_say_the_rounds_next_lines_come_from_the_round():
    from test_plugin import ROOT

    said = "a step it broke reads `refund: 5 broke this round, not saved yet`, never `no case"
    for name in ("README.md", "QUICKSTART.md"):
        assert said in " ".join((ROOT / name).read_text().split()), name


def test_the_docs_name_scan_for_the_analysis():
    from test_plugin import ROOT

    for name in ("README.md", "QUICKSTART.md"):
        text = (ROOT / name).read_text()
        assert "| `/evals-plus-plus scan` |" in text, name
        assert "The analysis (`/evals-plus-plus scan`)" in text or (
            "**The analysis** (`/evals-plus-plus scan`)" in text
        ), name
