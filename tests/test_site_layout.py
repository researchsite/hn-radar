"""The jobs page layout (issue 118): a sidebar of collapsible filter groups, the search, results header and chips in the main column.

No test here runs a browser: the chip list is tested by site/tests/hn.test.js; these checks pin the structure and the wiring."""

import re
from pathlib import Path

CAREERS = Path(__file__).resolve().parent.parent / "site" / "hn-jobs"
INDEX = (CAREERS / "index.html").read_text(encoding="utf-8")
CSS = (CAREERS / "hn.css").read_text(encoding="utf-8")
HN = (CAREERS / "hn.js").read_text(encoding="utf-8")


def in_order(text, markers):
    positions = [text.index(marker) for marker in markers]
    assert positions == sorted(positions), f"not in this order: {markers}"


def test_the_page_is_a_sidebar_then_a_main_column_inside_the_results_wrapper():
    assert '<div id="hn-results" class="rw-hn-layout" hidden>' in INDEX
    in_order(INDEX, ['id="hn-results"', '<aside class="rw-hn-side"', '<div class="rw-hn-main">', '<dialog id="hn-dialog"'])


def test_the_sidebar_groups_are_details_in_the_agreed_order():
    side = INDEX[INDEX.index("<aside"):INDEX.index("</aside>")]
    groups = re.findall(r"<summary>(?:<i[^>]*></i>)?([A-Za-z ]+)", side)
    assert [g.strip() for g in groups] == ["Remote", "Month", "Technologies", "Job link"]
    assert side.count("<details") == 4 and side.count("</details>") == 4
    assert side.count('class="rw-hn-chev"') == 5  # four groups and the phone button


def test_the_controls_live_in_their_groups():
    side = INDEX[INDEX.index("<aside"):INDEX.index("</aside>")]
    for control in ('id="hn-remote"', 'id="r-all"', 'id="r-unk"', 'id="hn-month"', 'id="hn-stack"', 'id="hn-stack-more"', 'id="hn-link"'):
        assert control in side, control
    for control in ('id="hn-q"', 'id="hn-sort"', 'id="hn-count"', 'id="hn-clear"'):
        assert control not in side, f"{control} belongs in the main column"


def test_the_main_column_is_search_then_results_header_then_chips_then_insight_then_list():
    main = INDEX[INDEX.index('<div class="rw-hn-main">'):INDEX.index('<dialog id="hn-dialog"')]
    in_order(main, ['id="hn-q"', 'id="hn-count"', 'id="hn-sort"', 'id="hn-showing"', 'id="hn-chips"', 'id="hn-clear"', 'id="hn-insight"', 'id="hn-empty"', 'id="hn-list"', 'id="hn-more"'])


def test_the_chips_row_starts_hidden_and_the_count_is_a_live_region():
    assert '<div class="rw-hn-showing" id="hn-showing" hidden>' in INDEX
    assert 'id="hn-count" role="status" aria-live="polite"' in INDEX


def test_the_phone_button_names_the_group_block_it_opens():
    assert 'id="hn-filterbtn" aria-expanded="false" aria-controls="hn-facets"' in INDEX
    assert 'id="hn-facets"' in INDEX
    assert ".rw-hn-side.is-open .rw-hn-facets { display: block; }" in CSS
    assert ".rw-hn-filterbtn { display: none;" in CSS  # hidden on a wide screen, shown under 900px


def test_the_breakpoint_is_the_same_everywhere():
    layout = CSS[CSS.index("/* Jobs page layout (issue 118)"):CSS.index(".rw-hn-sort {")]
    assert layout.count("@media (max-width: 899px)") == 3  # the grid, the sidebar, the phone button and its block
    assert "(max-width: 900px)" not in layout and "(max-width: 899.98px)" not in layout


def test_the_wrapper_is_wide_enough_for_a_sidebar():
    assert 'class="rw-hn-wrap rw-hn-wrap--data rw-hn-wrap--wide"' in INDEX
    assert ".rw-hn-wrap--wide { max-width: 1200px; }" in CSS


def test_every_id_the_page_script_looks_up_is_in_the_page():
    script = INDEX[INDEX.index("<script src=\"./hn.js\"></script>"):]
    markup = INDEX[:INDEX.index("<script src=\"./hn.js\"></script>")]
    wanted = set(re.findall(r"\$\('([\w-]+)'\)", script))
    present = set(re.findall(r'\bid="([\w-]+)"', markup))
    assert wanted - present == set(), f"the script looks up ids that the page does not have: {sorted(wanted - present)}"


def test_the_empty_state_has_its_own_place_in_the_main_column_and_the_loading_state_stays_page_wide():
    assert "var st = $('hn-empty');" in INDEX
    assert INDEX.index('id="hn-state"') < INDEX.index('id="hn-results"') < INDEX.index('id="hn-empty"')


def test_a_chip_is_a_button_named_remove_and_removing_it_keeps_the_focus_in_the_row():
    assert "'aria-label': 'Remove filter: ' + c.full, title: c.full" in INDEX  # the whole text, not the cut label
    assert "e.target.closest('button[data-kind]')" in INDEX
    assert "(next || $('hn-q')).focus();" in INDEX
    # the focus moves after the row is rebuilt: for the search chip that is after the search was cleared and the page redrawn
    assert "runSearch('').then(function () { reset(); settle(); })" in INDEX and "else { reset(); settle(); }" in INDEX
    # which filter a chip removes is decided by the tested helper, not by branches in the page
    assert "H.withoutFilter(filters(), sel, { kind: kind, value: value })" in INDEX
    assert "sel = next.stacks;" in INDEX and "$('hn-link').checked = next.f.link;" in INDEX and "$('hn-month').value = next.f.month;" in INDEX
    assert "if (kind === 'q') { $('hn-q').value = ''; runSearch('')" in INDEX  # the typed text is cleared only by its own chip
    assert "withoutFilter: withoutFilter" in HN


def test_the_chips_come_from_the_tested_helper_and_are_drawn_on_every_render():
    assert "H.filterChips(f, sel)" in INDEX
    assert "renderShowing(f);" in INDEX
    assert "filterChips: filterChips" in HN


def test_no_filter_lives_outside_the_sidebar_or_the_search():
    markup = INDEX[:INDEX.index("<script src=\"./hn.js\"></script>")]
    assert 'class="rw-hn-panel" role="search"' not in markup  # the old single panel is gone
    assert 'class="rw-hn-filters"' not in markup and 'class="rw-hn-techs"' not in markup


# ---- the polish round (issue 118): the same width on every page, a sleek updated line, checkboxes for technologies ----

PAGES = ["index.html", "insights.html", "company.html", "journey.html", "check.html"]


def test_every_page_has_the_same_wide_wrapper_so_switching_tabs_moves_nothing():
    for name in PAGES:
        page = (CAREERS / name).read_text(encoding="utf-8")
        wrapper = re.search(r'<div id="content" class="([^"]+)"', page).group(1).split()
        assert "rw-hn-wrap--wide" in wrapper, f"{name} keeps the narrow width: switching to it would shift the layout"


def test_the_hero_text_uses_the_width_of_the_hero_on_every_page():
    """The jobs, insights, companies and build-log heroes use .rw-hn-hero; the Check page has its own, .ck-hero."""
    for selector in (r"\.rw-hn-hero \.rw-hn-lead", r"\.ck-hero \.ck-sub"):
        rule = re.search(selector + r" \{([^}]*)\}", CSS).group(1)
        assert "max-width: none" in rule, f"{selector} still has a width limit: the text breaks early in a wide hero"


def test_the_updated_line_is_a_pill_in_a_slot_that_holds_its_height():
    for name in ("index.html", "insights.html", "company.html"):
        page = (CAREERS / name).read_text(encoding="utf-8")
        assert '<div class="rw-hn-updated-slot"><p class="rw-hn-updated" id="hn-crawled" hidden></p></div>' in page, name
    assert re.search(r"\.rw-hn-updated-slot \{[^}]*min-height: 32px", CSS)
    assert ".rw-hn-updated[hidden] { display: none; }" in CSS
    assert "rw-hn-dot" in HN and "Data last updated " in HN and "Job posts from Hacker News" in HN


def test_the_updated_line_is_written_with_text_nodes_only():
    start = HN.index("function showCrawled")
    assert "innerHTML" not in HN[start:HN.index("function loadJSON")]


def test_technologies_are_one_checkbox_line_each_with_their_count():
    assert '<ul class="rw-hn-techlist" id="hn-stack" aria-label="Technologies"></ul>' in INDEX
    assert "el('input', { type: 'checkbox', 'data-clarity-mask': 'True', 'data-k': k, 'data-name': names[k] })" in INDEX
    assert "className: 'rw-hn-opt'" in INDEX and "el('small', {}, String(counts[k]))" in INDEX
    assert "$('hn-stack').addEventListener('change'" in INDEX and "closest('input[data-k]')" in INDEX
    assert "className: 'rw-hn-chip'" not in INDEX and "aria-pressed" not in INDEX  # the chips are gone from the technologies


def test_a_checked_box_is_the_selection_and_unchecking_removes_it():
    assert "box.checked = !!sel[k];" in INDEX
    assert "if (b.checked) sel[k] = b.getAttribute('data-name'); else delete sel[k];" in INDEX


def test_the_hint_is_an_information_icon_with_a_text_for_screen_readers_and_a_tooltip():
    assert ('<span class="rw-hn-info" tabindex="0" role="img" aria-label="Pick several to require all of them" '
            'data-tip="Pick several to require all of them">i</span>') in INDEX
    summaries = [s for s in re.findall(r"<summary>(.*?)</summary>", INDEX, re.S) if "Technologies" in s]
    assert len(summaries) == 1
    visible = re.sub(r"<[^>]+>", "", summaries[0]).strip()
    assert visible == "Technologies i", visible  # the hint is not written out next to the title any more
    assert ".rw-hn-info:hover::after, .rw-hn-info:focus::after { content: attr(data-tip);" in CSS


def test_the_tooltip_is_laid_out_inside_the_sidebar_not_beyond_it():
    assert ".rw-hn-facet summary { position: relative; }" in CSS
    assert re.search(r"\.rw-hn-info:hover::after[^{]*\{[^}]*left: 0; right: 0;", CSS)


def test_insights_uses_the_width_with_two_columns_on_a_wide_screen():
    insights = (CAREERS / "insights.html").read_text(encoding="utf-8")
    assert "className: 'rw-hn-insgrid'" in insights and "out.appendChild(grid);" in insights
    assert re.search(r"@media \(min-width: 900px\) \{[^}]*\.rw-hn-insgrid \{[^}]*grid-template-columns", CSS, re.S)


def test_the_company_directory_is_a_two_column_grid_on_a_wide_screen():
    company = (CAREERS / "company.html").read_text(encoding="utf-8")
    assert "className: 'rw-hn-list rw-hn-list--grid'" in company
    assert ".rw-hn-list--grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }" in CSS


# ---- from the review of the layout: the search chip is masked, a long chip wraps, the whole text is the accessible name ----

def test_every_chip_repeats_a_choice_so_every_chip_is_masked_like_the_control_it_comes_from():
    assert "className: 'rw-hn-xchip', 'data-clarity-mask': 'True', 'data-kind': c.kind" in INDEX
    assert "if (c.kind === 'q') attrs" not in INDEX  # not only the search chip
    assert 'id="hn-q" data-clarity-mask="True"' in INDEX
    assert "'data-clarity-mask': 'True', 'data-k': k" in INDEX  # the technology checkbox, as before


def test_a_long_chip_wraps_inside_the_page():
    rule = re.search(r"\.rw-hn-xchip \{([^}]*)\}", CSS).group(1)
    assert "max-width: 100%" in rule
    assert re.search(r"\.rw-hn-xchip-text \{[^}]*min-width: 0;[^}]*overflow-wrap: anywhere;", CSS)
    assert "el('span', { className: 'rw-hn-xchip-text' }, c.label)" in INDEX


def test_the_chip_text_is_a_text_node_and_the_full_text_is_the_tooltip():
    assert "title: c.full" in INDEX
    assert "innerHTML" not in INDEX[INDEX.index("function renderShowing"):INDEX.index("function clearAll")]
