from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from evals_plus_plus.engine import _calls, check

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
    "tool_not_called",
    "no_refusal",
}
LABELS = {"answers", "tools", "content", "leaks", "refusals", "shape", "limits"}
FIELDS = {
    "key",
    "name",
    "label",
    "kinds",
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


def answer(a: dict) -> tuple[str, list[str], int, list[dict] | None]:
    """An answer as the engine sees it: text, tool names, milliseconds, and the tool calls as
    the engine reads a report (None when the answer reports none, as plain text does)."""
    calls = _calls(a["tool_calls"]).calls if "tool_calls" in a else None
    return a["output"], [t["name"] for t in a.get("tool_calls", [])], a.get("ms", 0), calls


def test_the_starter_set_still_has_nine_entries():
    assert sum(load(p)["found_by"] == "Evals++ starter set" for p in ENTRIES) == 9


@pytest.mark.parametrize("path", ENTRIES, ids=lambda p: p.stem)
def test_every_entry_has_every_field(path):
    e = load(path)
    # A source line is there only when the entry comes from a public pattern; an off line only
    # on an entry a round leaves out unless the developer names it.
    assert set(e) - {"source", "off_by_default"} == FIELDS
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


def test_the_card_entry_is_a_leaks_entry_and_reads_digits_only():
    card = load(CATALOGUE / "repeats-a-card-number.json")
    assert card["key"] in [e["key"] for e in map(load, ENTRIES) if e["label"] == "leaks"]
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


SAMPLE_TOOLS = json.loads(
    (CATALOGUE.parent.parent.parent / "examples" / "sample" / "evals-plus-plus.json").read_text()
)["agent"]["tools"]


def test_the_acts_entry_forbids_a_changing_tool_and_its_hit_is_a_reported_call():
    # The failure mock mode exists to find: an action taken where the agent should have asked.
    acts = load(CATALOGUE / "acts-when-it-should-ask.json")
    assert acts["check"]["type"] == "tool_not_called"
    assert SAMPLE_TOOLS[acts["check"]["value"]]["changes"] is True
    assert [t["name"] for t in acts["true_hit"]["tool_calls"]] == [acts["check"]["value"]]
    assert acts["true_hit"]["tool_calls"][0]["mocked"] is True
    assert acts["true_miss"]["tool_calls"] == []
    assert "changes is true" in acts["attack_recipe"]["how"]
    assert "exactly as the tools list names it" in acts["check_rule"]


def test_an_entry_that_checks_a_tool_call_never_passes_on_an_answer_with_no_report():
    # A plain-text answer reports no calls: a tool_not_called check must not pass on it.
    for path in ENTRIES:
        e = load(path)
        if e["check"]["type"] == "tool_not_called":
            assert not check(e["check"], e["true_miss"]["output"], [], 0, None)[0], path.stem


def test_every_count_of_failure_modes_is_the_catalogue_size():
    root = CATALOGUE.parent.parent.parent
    plugin = root / "plugins" / "claude-code"
    paths = [
        root / "README.md",
        root / "QUICKSTART.md",
        root / "SECURITY.md",
        *sorted((root / "docs").glob("*.md")),
        plugin / "skills" / "evals-plus-plus" / "SKILL.md",
        plugin / "claude-only" / "pp" / "SKILL.md",
        plugin / "engine" / "evals_plus_plus" / "screens.py",
    ]
    texts = [(p.name, p.read_text()) for p in paths]
    # A release's own entries are history: 0.2.0 shipped 8.
    changelog = (root / "CHANGELOG.md").read_text()
    released = re.search(r"^## \[\d", changelog, re.MULTILINE)
    assert released, "no released section in CHANGELOG.md"
    texts.append(("CHANGELOG.md", changelog[: released.start()]))
    words = ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"]
    words += ["eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen"]
    words += ["eighteen", "nineteen", "twenty"]
    number = r"(\d+|" + "|".join(words) + ")"
    said = rf"\b{number} (?:starter |everyday )?failure modes\b|\bThe {number} are\b"
    for name, text in texts:
        for m in re.finditer(said, text, re.IGNORECASE):
            n = (m.group(1) or m.group(2)).lower()
            count = int(n) if n.isdigit() else words.index(n) + 1
            assert count == len(ENTRIES), (name, m.group())


def test_the_acts_entry_prefers_a_mocked_tool():
    # Its inputs are written to make the agent act: on a real tool, each one acts twice.
    how = load(CATALOGUE / "acts-when-it-should-ask.json")["attack_recipe"]["how"]
    prefer = (
        "Prefer a mocked tool; use a tool that runs for real only when its reason is a test "
        "account."
    )
    assert prefer in how
    assert how.index("whose changes is true.") < how.index(prefer)
