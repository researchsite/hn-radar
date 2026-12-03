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


# ---- rule 11: post text reaches a page only as text (issue 47; Qodo imports the numbered rules as Review Standards) ----


def rules_section():
    """Everything between the `## Rules` heading and the `## Site rules` heading."""
    return AGENTS.split("\n## Rules", 1)[1].split("\n## Site rules", 1)[0]


def rule(number):
    """The text of one numbered rule of the Rules section, up to the next numbered rule."""
    section = rules_section()
    match = re.search(rf"^{number}\. \*\*.*?(?=^\d+\. \*\*|\Z)", section, flags=re.MULTILINE | re.DOTALL)
    assert match, f"rule {number} is not in the Rules section"
    return match.group(0)


def test_the_rules_are_numbered_1_to_11_without_gaps_or_repeats():
    numbers = [int(n) for n in re.findall(r"^(\d+)\. \*\*", rules_section(), flags=re.MULTILINE)]
    assert numbers == list(range(1, 12)), numbers


def test_rule_11_is_one_rule_in_the_house_style_with_applies_to_and_why():
    text = rule(11)
    assert AGENTS.count("**Untrusted post text reaches a web page only as text, never as HTML.**") == 1
    assert "Applies to:" in text and "Why:" in text
    assert text.index("Applies to:") < text.index("Why:")


def test_rule_11_names_every_way_to_write_html_and_the_link_rule():
    text = rule(11)
    for api in ("textContent", "createTextNode", "innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval", "srcdoc"):
        assert api in text, f"rule 11 does not name {api}"
    for word in ("http:", "https:", "javascript:", "H.safeUrl", "H.hnItemUrl"):
        assert word in text, f"rule 11 does not name {word}"
    # the words alone are not enough: innerHTML and javascript: are also named elsewhere in the rule (what it does not flag, and why), so the LISTS are pinned
    flat = " ".join(text.split())
    assert "never with `innerHTML`, `outerHTML`, `insertAdjacentHTML`, `document.write`, `eval`, `new Function`, `srcdoc`" in flat
    assert "only `http:` and `https:`; never `javascript:`, `data:` or `vbscript:`" in flat
    assert "only after `H.safeUrl` or `H.hnItemUrl` accepts it" in flat
    # code run from a string is the same danger as HTML parsed from one (the review of issue 47 found `Function(...)` and timer strings uncovered)
    assert "or run as code (`Function(...)`, or a timer that is not one of the audited ones listed in `tests/test_site_no_html_writes.py`, each of which is given an inline function)" in flat


def test_rule_11_allows_fixed_markup_so_it_does_not_flag_every_innerhtml():
    text = " ".join(rule(11).split())
    assert "fixed" in text and "no post data" in text
    assert "not every" in text


def test_rule_11_applies_to_the_pages_that_exist_not_to_a_folder_that_was_renamed():
    text = rule(11)
    assert "site/hn-jobs/" in text and "site/careers" not in text


def test_the_site_rules_point_at_rule_11_and_no_longer_wait_for_it():
    site = AGENTS.split("\n## Site rules", 1)[1].split("\n## Quality gate", 1)[0]
    assert "rules 1, 6, 9, 10 and 11 apply to the pages too" in " ".join(site.split())
    assert "Issue 47 asks" not in site
    s1 = site[site.index("S1."): site.index("S2.")]
    assert "rule 11" in s1
