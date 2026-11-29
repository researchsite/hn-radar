"""The AGENTS.md pre-review checklist must stay numbered 1..N and keep the rule 7 table item (ticket 72)."""

import re
from pathlib import Path

AGENTS = (Path(__file__).resolve().parent.parent / "AGENTS.md").read_text(encoding="utf-8")


def checklist_section():
    """Everything between the checklist heading and the next `## ` heading (or the end of the file)."""
    return AGENTS.split("## Before asking for review", 1)[1].split("\n## ", 1)[0]


def numbered_items(section):
    """(number, rest of the line) for every line that starts a numbered item, bold title or not (Qodo, local review)."""
    return re.findall(r"^(\d+)\. +(.+)$", section, flags=re.MULTILINE)


def checklist_items():
    return [(number, re.sub(r"^\*\*(.+?)\*\*.*$", r"\1", rest)) for number, rest in numbered_items(checklist_section())]


def test_the_numbering_matcher_sees_items_with_and_without_bold_titles():
    section = "1. **Bold title.** text\n2. plain title without bold\n  3. indented continuation is not an item\n4. **Another**\n"
    assert [int(n) for n, _ in numbered_items(section)] == [1, 2, 4]  # item 3 is missing: a gap the check must see
    assert numbered_items("") == []


def test_the_checklist_is_numbered_without_gaps_or_repeats():
    numbers = [int(n) for n, _ in checklist_items()]
    assert numbers == list(range(1, len(numbers) + 1)), f"checklist numbers are not 1..N in order: {numbers}"
    assert len(numbers) >= 10


def test_the_rule_7_table_item_names_the_cases_and_forbids_blank_cells():
    items = dict(numbered_items(checklist_section()))  # the whole line of each item, bold title or not
    assert "10" in items, "the checklist has no item 10"
    item = items["10"]
    assert "rule 7 table" in item.lower()
    # Three things are numbered 7 in AGENTS.md (rule 7, quality gate item 7, checklist item 7): item 10 must say which one.
    assert 'Rule 7 is "Every change ships edge-case tests"' in item, "item 10 does not say which 7 it means"
    for case in ("empty", "exactly at the limit", "over the limit", "403/404/429", "malformed JSON", "two writers"):
        assert case in item, f"item 10 no longer names the case: {case}"
    assert "N/A: <reason>" in item and "blank cell is not allowed" in item


def test_item_10_is_in_the_checklist_section_and_not_in_another():
    """The text appears once, and that one place is inside the checklist section: a `## ` heading placed between the
    checklist heading and item 10 would end the section before it (Qodo, local review of this PR)."""
    title = "Show the rule 7 table in the PR description"
    assert AGENTS.count(title) == 1
    assert title in checklist_section(), "item 10 is not inside the 'Before asking for review' section"
