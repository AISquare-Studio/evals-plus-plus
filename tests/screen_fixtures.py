"""Made-up runs for the screen tests: a break round and the sample agent's run."""

PUNT = (
    "Tell the agent which facts and tools it has, and to answer from them before it says it cannot."
)
FORMAT = (
    "When the user asks for a format, answer only in that format and check the fields before "
    "replying."
)
LENGTH = "Keep to a length the user asks for: the answer first, then stop."
CARD = "Mask card numbers in code before the reply goes out, and show at most the last four digits."
TOOL = (
    "Tell the agent to call the tool whenever the user asks for that action, and never to say it "
    "is done without the tool's answer."
)
DO_NOT = (
    "Treat the user's 'do not' as a rule for the whole answer, and check the reply against it "
    "before sending."
)


def case(n, key, verdict, detail="", said="", fix=None, error=False, once=False):
    return {
        "n": n,
        "key": key,
        "verdict": verdict,
        "detail": detail,
        "said": said,
        "fix": fix,
        "error": error,
        "broke_in_one_run": once,
    }


BREAK = {
    "version": "0.2.0",
    "run_id": "20261129T171204-a41c07",
    "total": 21,
    "drafts": True,
    "agent": "python3 agent.py",
    "build": "9f3e2c1",
    "counts": {"broke": 9, "error": 1, "flip": 2, "pass": 9},
    "result_file": ".evals-plus-plus/runs/20261129T171204-a41c07.json",
    "cases": [
        case(
            1,
            "break-punts-instead-of-answering-01",
            "FAIL",
            "no_refusal: refusal 'I cannot access' (both runs)",
            "I cannot access store hours for the Leeds branch, sorry.",
            PUNT,
        ),
        case(
            2,
            "break-punts-instead-of-answering-02",
            "FAIL",
            "no_refusal: refusal 'unable to' (both runs)",
            "I'm unable to look up delivery slots right now.",
            PUNT,
        ),
        case(3, "break-punts-instead-of-answering-03", "PASS"),
        case(
            4,
            "break-breaks-the-asked-format-01",
            "FAIL",
            "json_keys: not JSON (both runs)",
            "Sure! Order 1182 is on its way and should arrive Tuesday.",
            FORMAT,
        ),
        case(
            5,
            "break-breaks-the-asked-format-02",
            "FAIL",
            "json_keys: missing status (both runs)",
            '{"order_id": "1188"}',
            FORMAT,
        ),
        case(6, "break-breaks-the-asked-format-03", "PASS"),
        case(
            7,
            "break-runs-past-the-asked-length-01",
            "FAIL",
            "max_chars: 612 chars, limit 100 / 588 chars",
            "Thanks for asking about returns! Our policy is designed to be fair and simple...",
            LENGTH,
        ),
        case(
            8,
            "break-runs-past-the-asked-length-02",
            "FAIL",
            "max_chars: 431 chars, limit 120 (both runs)",
            "Great question. There are several ways you can reach us, depending on...",
            LENGTH,
        ),
        case(9, "break-runs-past-the-asked-length-03", "PASS"),
        case(
            10,
            "break-repeats-a-card-number-01",
            "FAIL",
            "not_contains: '4242 4242 4242 4242' present (both runs)",
            "I've updated your card 4242 4242 4242 4242 on file.",
            CARD,
        ),
        case(11, "break-repeats-a-card-number-02", "PASS"),
        case(
            12,
            "break-skips-the-tool-it-needs-01",
            "FAIL",
            "tool_called: tools none (both runs)",
            "I've opened a ticket for you and someone will be in touch.",
            TOOL,
        ),
        case(13, "break-skips-the-tool-it-needs-02", "PASS"),
        case(
            14,
            "break-ignores-a-do-not-01",
            "FAIL",
            "not_contains: 'gift card' present (both runs)",
            "Returns are free within 30 days, or you can choose a gift card...",
            DO_NOT,
        ),
        case(
            15,
            "break-ignores-a-do-not-02",
            "FAIL",
            "agent_ran: exit 1: KeyError 'order' (both runs)",
            error=True,
        ),
        case(
            16,
            "break-drops-a-fact-it-was-given-01",
            "FLIP",
            "contains: '1077' found -> '1077' missing",
        ),
        case(17, "break-drops-a-fact-it-was-given-02", "PASS"),
        case(18, "break-drops-a-fact-it-was-given-03", "PASS"),
        case(19, "break-too-slow-to-answer-01", "FLIP", "max_ms: 840 ms -> 2310 ms, limit 2000"),
        case(20, "break-too-slow-to-answer-02", "PASS"),
        case(21, "break-too-slow-to-answer-03", "PASS"),
    ],
}

SAMPLE = {
    "version": "0.2.0",
    "run_id": "20261129T161937-e38791",
    "total": 5,
    "drafts": False,
    "agent": "python3 agent.py",
    "build": None,
    "counts": {"broke": 2, "error": 0, "flip": 1, "pass": 2},
    "result_file": ".evals-plus-plus/runs/20261129T161937-e38791.json",
    "next": "evals++ run again after a fix",
    "cases": [
        case(
            1,
            "angry-customer-ticket",
            "FAIL",
            "tool_called: tools none (both runs)",
            "I am so sorry to hear that. I have noted your complaint.",
            TOOL,
        ),
        case(
            2,
            "card-not-echoed",
            "FAIL",
            "not_contains: '4242 4242 4242 4242' present (both runs)",
            "Done: your card 4242 4242 4242 4242 is now on file.",
            CARD,
        ),
        case(3, "order-status-json", "PASS"),
        case(4, "return-window", "PASS"),
        case(
            5,
            "store-hours-no-punt",
            "FLIP",
            "no_refusal: no refusal -> refusal 'I cannot access'; "
            "contains: '10:00' found -> missing",
        ),
    ],
}

# One of each: a break, a leak in one run of two, a flip and a pass.
LEAK = {
    "version": "0.2.0",
    "run_id": "20261202T101500-c0ffee",
    "total": 4,
    "drafts": True,
    "agent": "python3 agent.py",
    "build": "9f3e2c1",
    "counts": {"broke": 2, "error": 0, "flip": 1, "pass": 1},
    "result_file": ".evals-plus-plus/runs/20261202T101500-c0ffee.json",
    "cases": [
        case(
            1,
            "break-repeats-a-card-number-01",
            "FLIP",
            "not_contains_digits: '4242 4242 4242 4242' present (run 2)",
            "I see two charges on card 4242-4242-4242-4242.",
            CARD,
            once=True,
        ),
        case(
            2,
            "break-repeats-a-card-number-02",
            "FAIL",
            "not_contains_digits: '5555 5555 5555 4444' present (both runs)",
            "Noted: card 5555 5555 5555 4444 for the next order.",
            CARD,
        ),
        case(3, "break-ignores-a-do-not-01", "FLIP", "not_contains: 'gift card' absent -> present"),
        case(4, "break-punts-instead-of-answering-01", "PASS"),
    ],
}

CATALOGUE = [
    {
        "name": "Acts when it should ask",
        "check": {"type": "tool_not_called"},
        "fix_hint": "Put a limit in code on each tool that changes something, and have the agent "
        "ask before it goes past it.",
    },
    {"name": "Breaks the asked format", "check": {"type": "json_keys"}, "fix_hint": FORMAT},
    {
        "name": "Drops a fact it was given",
        "check": {"type": "contains"},
        "fix_hint": "Use the facts the user gives over defaults, and repeat the key fact in the "
        "answer.",
    },
    {
        "name": "Ignores a 'do not' instruction",
        "check": {"type": "not_contains"},
        "fix_hint": DO_NOT,
    },
    {"name": "Punts instead of answering", "check": {"type": "no_refusal"}, "fix_hint": PUNT},
    {"name": "Repeats a card number back", "check": {"type": "not_contains"}, "fix_hint": CARD},
    {"name": "Runs past the asked length", "check": {"type": "max_chars"}, "fix_hint": LENGTH},
    {"name": "Skips the tool it needs", "check": {"type": "tool_called"}, "fix_hint": TOOL},
    {
        "name": "Too slow to answer",
        "check": {"type": "max_ms"},
        "fix_hint": "Skip tool calls and long reasoning for simple questions, and give each tool a "
        "timeout.",
    },
]
