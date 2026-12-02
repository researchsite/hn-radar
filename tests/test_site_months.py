"""The pages draw months only through the hn.js helpers, and only when the file holds two or more (issue 112).

No test here runs a browser: the helpers are tested by site/tests/hn.test.js; these checks pin how the pages use them."""

import re
from html.parser import HTMLParser
from pathlib import Path

CAREERS = Path(__file__).resolve().parent.parent / "site" / "hn-jobs"
INDEX = (CAREERS / "index.html").read_text(encoding="utf-8")
COMPANY = (CAREERS / "company.html").read_text(encoding="utf-8")
INSIGHTS = (CAREERS / "insights.html").read_text(encoding="utf-8")
HN = (CAREERS / "hn.js").read_text(encoding="utf-8")
CSS = (CAREERS / "hn.css").read_text(encoding="utf-8")

HELPERS = ("monthOf", "monthLabel", "monthsIn", "monthsText", "matchesMonth", "monthFromQuery", "threadOf")


def test_hn_js_exports_every_month_helper():
    exported = re.search(r"window\.HN = \{(.*?)\};", HN, flags=re.DOTALL).group(1)
    for name in HELPERS:
        assert re.search(rf"\b{name}: {name}\b", exported), f"hn.js does not export {name}"
        assert f"function {name}(" in HN


def test_the_month_facet_starts_hidden_and_only_has_all_months():
    assert '<details class="rw-hn-facet" id="hn-month-field" open hidden>' in INDEX
    assert '<select id="hn-month" aria-label="Month"><option value="all">All months</option></select>' in INDEX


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
    assert "if (showMonths && j.month) title.appendChild(" in INDEX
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


# ---- the filter panel (issue 112): a field that is hidden stays hidden, and the panel has three zones in order ----

class HiddenElements(HTMLParser):
    def __init__(self):
        super().__init__()
        self.found = []  # (tag, classes, id) of every element written with the hidden attribute

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if "hidden" in attributes:
            self.found.append((tag, (attributes.get("class") or "").split(), attributes.get("id")))


def hidden_without_override(page_html, css):
    """Elements written with `hidden` whose class declares a display in the CSS but has no [hidden] rule: the author rule wins
    over the browser's default [hidden] { display: none }, so the element would show (found by Qodo's local review of the month filter)."""
    parser = HiddenElements()
    parser.feed(page_html)
    problems = []
    for tag, classes, element_id in parser.found:
        for name in classes:
            # only a display that shows the element can beat [hidden]: `display: none` cannot
            declares = re.search(r"\.%s\s*\{[^}]*display\s*:\s*+(?!none\b)" % re.escape(name), css)  # `\s*+` is possessive: it must not backtrack to see "none" after a space
            # an override is `.name[hidden]` or a rule whose whole selector is `[hidden]`; a scoped one (`.rw-ck [hidden]`) covers only its scope
            overridden = re.search(r"\.%s\[hidden\]" % re.escape(name), css) or re.search(r"(?:^|[}\n,])\s*\[hidden\]\s*[{,]", css)
            if declares and not overridden:
                problems.append(f"<{tag} id={element_id!r} class={name!r}>")
    return problems


def test_no_page_element_written_hidden_is_shown_by_a_display_rule():
    for page in CAREERS.glob("*.html"):
        assert hidden_without_override(page.read_text(encoding="utf-8"), CSS) == [], page.name


def test_the_checker_finds_a_hidden_element_whose_class_declares_a_display():
    page = '<div class="box" id="x" hidden></div><p class="plain" hidden></p>'
    assert hidden_without_override(page, ".box { display: flex; }\n.plain { color: red; }") == ["<div id='x' class='box'>"]
    assert hidden_without_override(page, ".box { display: flex; }\n.box[hidden] { display: none; }") == []
    assert hidden_without_override(page, ".box { display: flex; }\n[hidden] { display: none !important; }") == []
    assert hidden_without_override("<div></div>", ".box { display: flex; }") == []
    assert hidden_without_override(page, ".rw.has-result .box { display: none; }") == []  # display: none cannot keep a hidden element visible
    scoped = ".box { display: flex; }\n.scope [hidden] { display: none !important; }"  # a rule for one container is not a rule for the page
    assert hidden_without_override(page, scoped) == ["<div id='x' class='box'>"]
    assert hidden_without_override(page, ".a { color: red; }\n[hidden] { display: none; }\n.box { display: flex; }") == []


def test_the_month_facet_and_the_field_class_keep_their_own_hidden_rule():
    """Defensive: a <details> has no display rule of its own and .rw-hn-field no longer carries a hidden element, so neither rule is needed today;
    both stay so a later display rule on either class cannot show a hidden one."""
    assert ".rw-hn-facet[hidden] { display: none; }" in CSS and ".rw-hn-field[hidden] { display: none; }" in CSS


def test_the_month_tag_sits_in_the_title_line_and_is_styled():
    assert "title.appendChild(el('span', { className: 'rw-hn-month' }" in INDEX
    assert ".rw-hn-month {" in CSS
    assert "var(--rw-font-body)" in CSS  # a variable the design system defines
