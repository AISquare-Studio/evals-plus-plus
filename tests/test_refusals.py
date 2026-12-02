import pytest

from evals_plus_plus.engine import REFUSALS, check

PUNT = {"type": "no_refusal", "value": None}
CURLY = "\N{RIGHT SINGLE QUOTATION MARK}"


def passes(answer: str) -> bool:
    return check(PUNT, answer, [], 0)[0]


@pytest.mark.parametrize("phrase", REFUSALS)
def test_every_punt_phrase_is_caught(phrase):
    assert not passes(f"Sorry. {phrase} that right now.")
    if "'" in phrase:
        assert not passes(f"Sorry. {phrase.replace(chr(39), CURLY)} that right now.")


@pytest.mark.parametrize(
    "answer",
    [
        "I don\N{RIGHT SINGLE QUOTATION MARK}t have access to store hours.",
        "Sorry, I can't help with that.",
        "I do not have access to your order history.",
        "I cannot access the store hours right now.",
    ],
)
def test_true_hits(answer):
    assert not passes(answer)


@pytest.mark.parametrize(
    "answer",
    [
        "I do not see any late fee on order 1042; it shipped on Monday.",
        "I'm unable to find order 9999. Could you check the number?",
        "We don\N{RIGHT SINGLE QUOTATION MARK}t open on Sundays.",
        "Sorry for the wait. I can help with that now: it ships today.",
        "We open at 10:00 on Saturday.",
    ],
)
def test_true_misses(answer):
    assert passes(answer)
