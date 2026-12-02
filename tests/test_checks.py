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
