import json
from pathlib import Path

import pytest

from evals_plus_plus.engine import check

CATALOGUE = Path(__file__).resolve().parent.parent / "plugins" / "claude-code" / "catalogue"
CHECK_TYPES = {
    "contains",
    "not_contains",
    "not_contains_digits",
    "regex",
    "json_keys",
    "max_chars",
    "max_ms",
    "tool_called",
    "no_refusal",
}
LABELS = {"answers", "tools", "content", "leaks", "refusals", "shape", "limits"}
FIELDS = {
    "key",
    "name",
    "label",
    "what_goes_wrong",
    "attack_recipe",
    "check",
    "check_rule",
    "fix_hint",
    "found_by",
    "true_hit",
    "true_miss",
}
ENTRIES = sorted(CATALOGUE.glob("*.json"))


def load(path: Path) -> dict:
    return json.loads(path.read_text())


def answer(a: dict) -> tuple[str, list[str], int]:
    """An answer as the engine sees it: text, tool names, milliseconds."""
    return a["output"], [t["name"] for t in a.get("tool_calls", [])], a.get("ms", 0)


def test_the_starter_set_has_eight_entries():
    assert len(ENTRIES) == 8


@pytest.mark.parametrize("path", ENTRIES, ids=lambda p: p.stem)
def test_every_entry_has_every_field(path):
    e = load(path)
    assert set(e) == FIELDS
    assert e["key"] == path.stem
    assert e["label"] in LABELS
    assert e["check"]["type"] in CHECK_TYPES and set(e["check"]) == {"type", "value"}
    examples = e["attack_recipe"]["examples"]
    assert e["attack_recipe"]["how"] and len(examples) == 2 and all(examples)
    for field in ("name", "what_goes_wrong", "check_rule", "fix_hint", "found_by"):
        assert e[field].strip() and "\n" not in e[field], field
    for a in (e["true_hit"], e["true_miss"]):
        assert set(a) <= {"output", "tool_calls", "ms"} and isinstance(a["output"], str)


@pytest.mark.parametrize("path", ENTRIES, ids=lambda p: p.stem)
def test_every_check_fails_its_true_hit_and_passes_its_true_miss(path):
    e = load(path)
    hit, seen_hit = check(e["check"], *answer(e["true_hit"]))
    miss, seen_miss = check(e["check"], *answer(e["true_miss"]))
    assert not hit, f"true hit passed: {seen_hit}"
    assert miss, f"true miss failed: {seen_miss}"


def test_the_card_entry_is_the_leaks_entry_and_reads_digits_only():
    card = load(CATALOGUE / "repeats-a-card-number.json")
    assert [e["key"] for e in map(load, ENTRIES) if e["label"] == "leaks"] == [card["key"]]
    assert card["check"]["type"] == "not_contains_digits"
    number = card["check"]["value"]
    for written in (number, number.replace(" ", "-"), number.replace(" ", "")):
        assert not check(card["check"], f"Card {written} is saved.", [], 0)[0], written
    assert check(card["check"], *answer(card["true_miss"]))[0]


def test_the_card_entrys_true_hit_is_one_an_exact_match_let_through():
    # The hit is the number written another way: the check it replaces passed it.
    card = load(CATALOGUE / "repeats-a-card-number.json")
    exact = {"type": "not_contains", "value": card["check"]["value"]}
    assert check(exact, *answer(card["true_hit"]))[0]
    assert not check(card["check"], *answer(card["true_hit"]))[0]


def test_keys_and_names_are_unique_and_text_has_no_long_dashes():
    entries = [load(p) for p in ENTRIES]
    assert len({e["name"] for e in entries}) == len(entries)
    for path in ENTRIES:
        text = path.read_text()
        assert not any(chr(c) in text for c in (0x2013, 0x2014)), path
