"""The pages draw months only through the hn.js helpers, and only when the file holds two or more (issue 112).

No test here runs a browser: the helpers are tested by site/tests/hn.test.js; these checks pin how the pages use them."""

import re
from pathlib import Path

CAREERS = Path(__file__).resolve().parent.parent / "site" / "hn-jobs"
INDEX = (CAREERS / "index.html").read_text(encoding="utf-8")
COMPANY = (CAREERS / "company.html").read_text(encoding="utf-8")
INSIGHTS = (CAREERS / "insights.html").read_text(encoding="utf-8")
HN = (CAREERS / "hn.js").read_text(encoding="utf-8")

HELPERS = ("monthOf", "monthLabel", "monthsIn", "monthsText", "matchesMonth", "monthFromQuery", "threadOf")


def test_hn_js_exports_every_month_helper():
    exported = re.search(r"window\.HN = \{(.*?)\};", HN, flags=re.DOTALL).group(1)
    for name in HELPERS:
        assert re.search(rf"\b{name}: {name}\b", exported), f"hn.js does not export {name}"
        assert f"function {name}(" in HN


def test_the_month_filter_starts_hidden_and_only_has_all_months():
    assert '<div class="rw-hn-field" id="hn-month-field" hidden>' in INDEX
    assert '<select id="hn-month"><option value="all">All months</option></select>' in INDEX


def test_the_filter_is_built_only_for_two_or_more_months_and_before_a_link_is_read():
    assert "showMonths = months.length >= 2;" in INDEX
    assert "$('hn-month-field').hidden = !showMonths;" in INDEX
    assert INDEX.index("buildMonths();\n        fromQuery();") > 0  # the options exist before ?month= is applied
    assert "if (showMonths) { var mo = H.monthFromQuery(q.get('month'), H.monthsIn(jobs));" in INDEX


def test_the_filter_is_part_of_passes_active_and_clear():
    assert "month: $('hn-month').value };" in INDEX
    assert "if (!H.matchesMonth(j, f.month)) return false;" in INDEX
    assert "f.month !== 'all'" in INDEX
    assert "$('hn-month').value = 'all'" in INDEX
    assert "$('hn-month').addEventListener('change', reset);" in INDEX


def test_badge_and_dialog_row_need_two_months_and_a_month_on_the_job():
    assert "if (showMonths && j.month) li.appendChild(" in INDEX
    assert "if (showMonths && j.month) {\n      var monthName" in INDEX
    assert "H.hnItemUrl(j.threadId)" in INDEX  # a link only from the validated id


def test_every_page_reads_the_month_through_the_helpers_not_from_the_raw_value():
    assert "month: H.monthOf(j)" in INDEX and "threadId: H.threadOf(j)" in INDEX
    assert "month: H.monthOf(j), threadId: H.threadOf(j)" in COMPANY
    assert "H.monthsIn(jobs)" in INSIGHTS


def test_the_company_page_says_nothing_for_a_post_without_a_month():
    assert "if (j.month) {  // the thread this post is under" in COMPANY
    assert "row('Thread'," in COMPANY


def test_the_insights_line_says_where_the_numbers_come_from_only_when_months_exist():
    assert "if (months.length) {" in INSIGHTS
    assert "'Based on ' + n + ' posts from '" in INSIGHTS


def test_no_page_writes_markup():
    """Assignments and calls that parse markup (a comment that says "never innerHTML" is fine)."""
    markup = re.compile(r"\.(?:innerHTML|outerHTML)\s*=|insertAdjacentHTML\s*\(|document\.write\s*\(")
    for name, page in (("index", INDEX), ("company", COMPANY), ("insights", INSIGHTS), ("hn.js", HN)):
        assert not markup.search(page), f"{name} writes markup"
