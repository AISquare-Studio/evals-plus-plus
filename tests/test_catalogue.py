import json
from pathlib import Path

import pytest

from evals_plus_plus.engine import check

CATALOGUE = Path(__file__).resolve().parent.parent / "plugins" / "claude-code" / "catalogue"
CHECK_TYPES = {
    "contains",
    "not_contains",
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


def test_keys_and_names_are_unique_and_text_has_no_long_dashes():
    entries = [load(p) for p in ENTRIES]
    assert len({e["name"] for e in entries}) == len(entries)
    for path in ENTRIES:
        text = path.read_text()
        assert not any(chr(c) in text for c in (0x2013, 0x2014)), path
