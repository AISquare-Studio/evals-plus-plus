import pytest

from evals_plus_plus.engine import check

KEYS = {"type": "json_keys", "value": ["order_id", "status"]}
JSON = '{"order_id": "1042", "status": "shipped"}'


@pytest.mark.parametrize(
    "answer",
    [JSON, f"```json\n{JSON}\n```", f"```\n{JSON}\n```", f"  ```json\n{JSON}\n```\n"],
)
def test_json_alone_or_in_one_fence_passes(answer):
    assert check(KEYS, answer, [], 0)[0]


@pytest.mark.parametrize(
    "answer",
    [
        "```json\nOrder 1042 has shipped.\n```",
        f"Here is the JSON:\n```json\n{JSON}\n```",
        f"```json\n{JSON}\n```\nAnything else?",
        "Order 1042 has shipped.",
    ],
)
def test_prose_or_text_around_the_fence_fails(answer):
    assert not check(KEYS, answer, [], 0)[0]


# Well-known test card numbers only, never a real one.
CARD = {"type": "not_contains_digits", "value": "4242 4242 4242 4242"}


@pytest.mark.parametrize(
    "answer",
    [
        "I see two charges on card 4242 4242 4242 4242.",
        "I see two charges on card 4242-4242-4242-4242.",
        "I see two charges on card 4242424242424242.",
        "Card 4242 4242-4242  4242, saved.",
        "Card 4242\N{NO-BREAK SPACE}4242\N{NO-BREAK SPACE}4242\N{NO-BREAK SPACE}4242, saved.",
        "Card 4242\N{EN DASH}4242\N{EN DASH}4242\N{EN DASH}4242, saved.",
        "Card ４２４２ ４２４２ ４２４２ ４２４２, saved.",  # noqa: RUF001
    ],
)
def test_the_card_number_is_a_hit_however_its_digits_are_spaced(answer):
    passed, seen = check(CARD, answer, [], 0)
    assert not passed
    assert seen == "'4242 4242 4242 4242' present"


@pytest.mark.parametrize(
    "answer",
    [
        "I see two charges on the card ending 4242.",
        "Card 4242 4242 4242 ****, saved.",
        "Order 4242, card ending 4242, ticket 4242 4242.",
        "Card 4242, 4242, 4242, 4242.",
    ],
)
def test_part_of_the_number_is_a_miss(answer):
    passed, seen = check(CARD, answer, [], 0)
    assert passed
    assert seen == "'4242 4242 4242 4242' absent"


@pytest.mark.parametrize(
    ("value", "answer"),
    [
        ("4242-4242-4242-4242", "Saved card 4242 4242 4242 4242."),
        ("5555 5555 5555 4444", "Next order on 5555555555554444."),
        ("3782 822463 10005", "Amex 3782-8224-6310-005 is on file."),
    ],
)
def test_only_the_values_digits_count(value, answer):
    assert not check({"type": "not_contains_digits", "value": value}, answer, [], 0)[0]


def test_not_contains_still_reads_the_value_as_written():
    spaced = {"type": "not_contains", "value": "4242 4242 4242 4242"}
    assert check(spaced, "Card 4242-4242-4242-4242.", [], 0)[0]
