"""The pages show a job's link check only through the hn.js helpers, and say nothing when the data has none (issue 129).

No test here runs a browser: the helpers and the badge are tested by site/tests/hn-linkcheck.test.js; these checks pin how the pages use them."""

import re
from pathlib import Path

CAREERS = Path(__file__).resolve().parent.parent / "site" / "hn-jobs"
INDEX = (CAREERS / "index.html").read_text(encoding="utf-8")
COMPANY = (CAREERS / "company.html").read_text(encoding="utf-8")
INSIGHTS = (CAREERS / "insights.html").read_text(encoding="utf-8")
HN = (CAREERS / "hn.js").read_text(encoding="utf-8")
CSS = (CAREERS / "hn.css").read_text(encoding="utf-8")

HELPERS = ("linkCheckInfo", "isReported", "summarizeLinkChecks", "linkChecksText", "linkBadge")


def test_hn_js_exports_every_link_check_helper():
    exported = re.search(r"window\.HN = \{(.*?)\};", HN, flags=re.DOTALL).group(1)
    for name in HELPERS:
        assert re.search(rf"\b{name}: {name}\b", exported), f"hn.js does not export {name}"
        assert f"function {name}(" in HN


# ---- the explorer ----


def test_the_filter_is_a_checkbox_in_the_job_link_group_and_starts_hidden():
    side = INDEX[INDEX.index("<aside"):INDEX.index("</aside>")]
    group = side[side.index("Job link</summary>"):]
    assert '<label class="rw-hn-check" id="hn-reported-field" hidden><input type="checkbox" id="hn-reported"> Hide links with reports</label>' in group
    assert side.count("<details") == 4  # it is a fifth control in an existing group, not a fifth group


def test_the_filter_is_shown_only_when_some_job_has_a_check():
    assert "$('hn-reported-field').hidden = !jobs.some(function (j) { return j.linkCheck; });" in INDEX
    # after the jobs are prepared: the line is in load(), after jobs = ...map(prep)
    assert INDEX.index("jobs = H.jobsList(data).map(prep);") < INDEX.index("$('hn-reported-field').hidden = !jobs.some(")


def test_the_filter_is_part_of_filters_passes_active_clear_chips_events_and_the_address():
    assert "hideReported: $('hn-reported').checked" in INDEX
    assert "if (f.hideReported && H.isReported(j.linkCheck)) return false;" in INDEX
    assert re.search(r"function active\(f\) \{ return !!\(.*f\.hideReported", INDEX)
    assert "$('hn-reported').checked = false" in INDEX  # clear all
    assert "$('hn-reported').checked = next.f.hideReported" in INDEX  # removing the chip
    assert "$('hn-reported').addEventListener('change', reset);" in INDEX
    assert "if (q.get('hidereported') === '1' && !$('hn-reported-field').hidden) $('hn-reported').checked = true;" in INDEX   # not when the file has no check: the box is hidden then and the filter would be a chip that does nothing


def test_a_job_is_prepared_with_its_check_through_the_helper_never_from_the_raw_value():
    assert "linkCheck: H.linkCheckInfo(j.link_check, j.url)" in INDEX
    assert "linkCheck: H.linkCheckInfo(j.link_check, j.url)" in COMPANY
    for page in (INDEX, COMPANY, INSIGHTS):
        assert "j.link_check." not in page and "link_check.status" not in page  # no page reads a field of the raw check itself


def test_the_card_the_detail_row_and_the_company_row_draw_the_badge_through_the_helper():
    assert "var lc = H.linkBadge(j.linkCheck); if (lc) group.appendChild(lc);" in INDEX
    assert "if (j.linkCheck) row('Link check', H.linkBadge(j.linkCheck, true));" in INDEX
    assert "if (j.linkCheck) row('Link check', H.linkBadge(j.linkCheck, true));" in COMPANY


def test_the_badge_follows_the_job_link_in_the_detail_row_and_the_company_row():
    assert INDEX.index("row('Job link', j.url ?") < INDEX.index("row('Link check'")
    assert COMPANY.index("row('Job link', j.url ?") < COMPANY.index("row('Link check'")


# ---- the Insights page ----


def test_insights_gives_the_line_only_when_the_file_has_checks():
    assert "var linkChecks = H.linkChecksText(H.summarizeLinkChecks(jobs));" in INSIGHTS
    assert "if (linkChecks) out.appendChild(" in INSIGHTS
    assert "not a guarantee" in INSIGHTS


# ---- the style ----


def test_the_style_has_every_tone_and_the_group_and_uses_only_the_site_colours():
    for cls in (".rw-hn-badge--ok", ".rw-hn-badge--bad", ".rw-hn-badge--muted", ".rw-hn-linkcheck", ".rw-hn-linkcheck-note"):
        assert cls in CSS, cls
    lines = [line for line in CSS.splitlines() if re.match(r"\.rw-hn-(badge--(ok|bad|muted)|linkcheck)", line)]
    assert len(lines) >= 5
    for line in lines:
        assert not re.search(r"#[0-9a-fA-F]{3,8}\b", line), f"a new colour instead of a site token: {line}"


def test_a_tone_is_never_colour_alone():
    """The glyph and the label come from hn.js (tested there); the badge keeps a border in every tone, so it shows in high contrast modes too."""
    for tone in ("ok", "bad", "muted"):
        line = next(l for l in CSS.splitlines() if l.startswith(f".rw-hn-badge--{tone}"))
        assert "border" in line, tone


# ---- the card ----


def test_the_card_keeps_the_job_link_and_its_badge_together_and_marks_a_reported_link():
    card = INDEX[INDEX.index("function card(j) {"):INDEX.index("// ---- insights over the current results ----")]
    assert "rw-hn-item--reported' : '')" in card and "H.isReported(j.linkCheck)" in card
    group = card[card.index("var group = el('span', { className: 'rw-hn-joblink' })"):card.index("acts.appendChild(group)")]
    assert "rw-hn-act--job" in group and "H.linkBadge(j.linkCheck)" in group and "group.appendChild(lc)" in group
    assert "rw-hn-cta" in card and "rw-hn-act--hn" in card
    for cls in ("rw-hn-meta--role", "rw-hn-meta--place", "rw-hn-meta--remote"):
        assert cls in card, cls


def test_the_card_styles_exist_and_use_only_the_site_colours_and_a_calm_motion():
    for rule in (".rw-hn-actions .rw-hn-cta {", ".rw-hn-actions .rw-hn-act {", "a.rw-hn-badge--link {", "a.rw-hn-badge--link::after {", "a.rw-hn-badge--link:hover {", ".rw-hn-act--job, .rw-hn-badge--link {", ".rw-hn-joblink {", ".rw-hn-item--reported {", ".rw-hn-meta-item {", ".rw-hn-meta--role {", ".rw-hn-meta--place {",
                 ".rw-hn-meta--remote {", ".rw-hn-act--hn {"):
        assert rule in CSS, rule
    block = CSS[CSS.index("/* Result card (issue 129 pass)"):CSS.index("@media (prefers-reduced-motion: reduce) { .rw-hn-actions .rw-hn-cta")]
    for line in block.splitlines():
        stripped = re.sub(r'url\("[^"]*"\)', "", line)   # the icons are data URIs, not colours
        assert not re.search(r"#[0-9a-fA-F]{3,8}", stripped.replace("#fff", "")), f"a new colour instead of a site token: {line}"
    assert block.count("-webkit-mask: var(--hn-ico) center / contain no-repeat; mask: var(--hn-ico) center / contain no-repeat;") == 2   # one rule draws the card icons, one the arrow on a linked badge
    assert "a.rw-hn-badge--link { display: inline-flex; align-items: center; gap: 4px; text-decoration: none;" in CSS   # a linked badge is not underlined at rest
    assert ".rw-hn-meta { display: flex; flex-wrap: wrap; gap: 4px 6px; }" in CSS   # a small gap: the separators between the items are text
    assert "prefers-reduced-motion" in CSS[CSS.index("/* Result card (issue 129 pass)"):]


def test_the_box_is_shown_before_the_address_is_read_so_the_guard_sees_the_final_state():
    assert INDEX.index("$('hn-reported-field').hidden = !jobs.some(") < INDEX.index("        fromQuery();")


def test_the_hidden_label_rule_is_in_the_style():
    assert ".rw-hn-check[hidden] { display: none; }" in CSS   # .rw-hn-check sets a display, which would show the hidden label on a file with no check


def test_the_card_details_keep_a_separator_in_their_text():
    card = INDEX[INDEX.index("function card(j) {"):INDEX.index("// ---- insights over the current results ----")]
    meta = card[card.index("className: 'rw-hn-meta'"):card.index("if (j.stack.length)")]
    dot = chr(0xB7)   # the middle dot, as the old card joined its parts
    assert meta.count(f"' {dot} '") == 2, "role, place and remote are copied as Engineer " + dot + " London " + dot + " Remote, not run together"
