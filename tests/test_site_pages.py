"""The pages in site/hn-jobs/ and the documented publish layout must agree (Qodo, PR 66)."""

import json
import re
import unicodedata
from html.parser import HTMLParser
from pathlib import Path

CAREERS = Path(__file__).resolve().parent.parent / "site" / "hn-jobs"
README = (Path(__file__).resolve().parent.parent / "site" / "README.md").read_text(encoding="utf-8")
LOCAL = re.compile(r'(?:src|href)="\./([\w.-]+\.(?:js|css))"')


def referenced():
    found = {}
    for page in sorted(CAREERS.glob("*.html")):
        for name in LOCAL.findall(page.read_text(encoding="utf-8")):
            found.setdefault(name, []).append(page.name)
    return found


def test_every_local_script_and_style_a_page_loads_exists():
    for name, pages in referenced().items():
        assert (CAREERS / name).is_file(), f"{pages} load ./{name}, which is not in site/hn-jobs/"


def test_every_local_script_and_style_a_page_loads_is_in_the_publish_table():
    """site/README.md lists where each shared file goes on the live site; a page that loads a file the table omits breaks there."""
    table = next(line for line in README.splitlines() if line.startswith("| `hn.css`"))
    for name in referenced():
        assert f"`{name}`" in table and f"`includes/rw-{name}`" in table, f"{name} is loaded by a page but missing from the publish table in site/README.md"


def test_every_data_file_the_page_loads_is_published():
    """check.html reads data files by name; site/README.md must list them in the publish allowlist (and the private script has them)."""
    page = (CAREERS / "check.html").read_text(encoding="utf-8")
    files = set(re.findall(r"loadData\('([\w.-]+\.json)'", page))
    assert {"jobs.json", "signals.json"} <= files
    for name in files:
        assert f"`{name}`" in README, f"{name} is read by check.html but not named in site/README.md"


def test_every_node_test_file_is_in_the_documented_command():
    """PowerShell and Node 20 do not expand a glob, so the docs name each file; a new test file must be added to them."""
    root = CAREERS.parent.parent
    docs = {name: (root / name).read_text(encoding="utf-8") for name in ("AGENTS.md", "README.md", "site/README.md")}
    for test_file in sorted((CAREERS.parent / "tests").glob("*.test.js")):
        for name, text in docs.items():
            assert f"site/tests/{test_file.name}" in text, f"{test_file.name} is not in the node --test command in {name}"


def invisible_characters(text):
    """(code point, line, column) of every format or control character except tab, line feed and carriage return.
    Lines are counted on LF only: str.splitlines() also breaks on U+000B, U+000C, U+001C-1E and U+0085 and would drop them (Qodo)."""
    found, line, col = [], 1, 0
    for ch in text:
        col += 1
        if ch == "\n":
            line, col = line + 1, 0
        elif ch not in "\t\r" and unicodedata.category(ch) in ("Cf", "Cc"):
            found.append((ord(ch), line, col))
    return found


def test_the_invisible_character_check_sees_every_control_and_format_character():
    """Every Unicode code point: exactly the Cc and Cf ones (minus tab, LF, CR) are found, nothing else."""
    codes = [c for c in range(0x110000) if c != 0x0A]  # LF only moves the line counter
    found = invisible_characters("".join(map(chr, codes)))
    expected = {c for c in codes if c not in (0x09, 0x0D) and unicodedata.category(chr(c)) in ("Cc", "Cf")}
    assert {code for code, _, _ in found} == expected and len(found) == len(expected)
    assert {0x000B, 0x000C, 0x001C, 0x001E, 0x0085, 0x200B, 0x202E, 0x2060, 0xFEFF} <= expected  # the ones named in the ticket


def test_the_invisible_character_check_on_small_inputs():
    assert invisible_characters("") == []  # empty input
    assert invisible_characters("a\nb" + chr(0x202E)) == [(0x202E, 2, 2)]  # the line counts follow LF only
    assert invisible_characters("tab\there\r\nnext line\n") == []  # a tab and CRLF line endings are allowed
    assert invisible_characters(chr(0x200B) + chr(0x200B)) == [(0x200B, 1, 1), (0x200B, 1, 2)]  # neighbours are both reported


def test_site_scripts_and_styles_hold_no_invisible_characters():
    """Arnica (Trojan Source): a bidirectional or zero-width character typed into a source file is invisible to a
    reviewer. hn.js once held seven of them inside its own sanitizer pattern; they are written as \\u escapes now."""
    for path in sorted([*CAREERS.glob("*.js"), *CAREERS.glob("*.css")]):
        bad = invisible_characters(path.read_bytes().decode("utf-8"))
        assert not bad, f"{path.name} contains raw invisible characters, write them as escapes: {[(f'U+{c:04X}', l, k) for c, l, k in bad[:5]]}"


def sanitizer_pattern():
    match = re.search(r"var BAD = /(\[.*?\])/g;", (CAREERS / "hn.js").read_text(encoding="utf-8"))
    assert match, "hn.js no longer defines var BAD = /[...]/g"
    return re.compile(match.group(1))


def test_the_page_sanitizer_still_removes_every_class_of_character_it_names():
    """The escape fix must not change what is removed: each end of each range matches, and the neighbours outside do not."""
    pattern = sanitizer_pattern()
    removed = [0x0000, 0x0008, 0x000B, 0x001F, 0x007F, 0x009F, 0x200B, 0x200F, 0x202A, 0x202E, 0x2060, 0x206F, 0xFEFF]
    kept = [ord("a"), ord("Z"), ord("5"), ord("é"), 0x0009, 0x000A, 0x0020, 0x00A0, 0x200A, 0x2010, 0x2029, 0x202F, 0x205F, 0x2070, 0xFEFE, 0xFF00]
    for code in removed:  # code points, not a split string: str.split() would silently drop the whitespace ones
        assert pattern.fullmatch(chr(code)), f"U+{code:04X} should be removed"
    for code in kept:
        assert not pattern.fullmatch(chr(code)), f"U+{code:04X} should be kept"


def test_the_page_sanitizer_on_whole_strings():
    pattern = sanitizer_pattern()
    zero_width, rlo = chr(0x200B), chr(0x202E)
    assert pattern.sub(" ", "") == ""  # empty input
    assert pattern.sub(" ", "plain text, tab\t and newline\n kept") == "plain text, tab\t and newline\n kept"
    assert pattern.sub(" ", "a" + rlo + "b" + zero_width + "c") == "a b c"  # each character becomes one space
    assert pattern.sub(" ", rlo + rlo) == "  "  # neighbours are replaced one by one


def test_every_place_that_lists_the_published_data_files_names_signals_json():
    """Qodo (PR 67): the allowlist is described in more than one paragraph; each one must name every data file the page reads."""
    paragraphs = [p for p in README.split("\n") if "allowlist" in p and "showhn-index.json" in p]
    assert len(paragraphs) >= 2
    for p in paragraphs:
        assert "`signals.json`" in p, "a paragraph of site/README.md lists the published data files without signals.json"


# ---- analytics on every HN Radar page, and what a person types or is shown is masked (site rule S2) ----
PAGES = sorted(CAREERS.glob("*.html"))
NO_COMMENTS = re.compile(r"<!--.*?-->", re.S)


def live_html(page):
    return NO_COMMENTS.sub("", page.read_text(encoding="utf-8"))


def test_every_careers_page_loads_the_analytics_script():
    assert len(PAGES) >= 5
    for page in PAGES:
        assert re.search(r'<script[^>]*\bsrc="\.\./includes/analytics\.js"', live_html(page)), f"{page.name} does not load includes/analytics.js"


# Field kinds that are NOT masked: they hold a choice or a command, not text a person typed. The mask test skips exactly these,
# and the README must name each one (test_the_readme_names_every_field_kind_it_leaves_unmasked), so the two cannot drift apart.
UNMASKED_KINDS = {"radio": "radio buttons", "checkbox": "checkboxes", "file": "file pickers", "button": "buttons", "submit": "buttons", "hidden": None, "select": "Dropdowns"}


class FieldReader(HTMLParser):
    """The <input> and <textarea> tags of a page with their attributes read as a browser reads them (data-type is not type)."""

    def __init__(self):
        super().__init__()
        self.fields = []

    def handle_starttag(self, tag, attrs):
        if tag in {"input", "textarea"}:
            seen = {}
            for name, value in attrs:
                seen.setdefault(name.lower(), value or "")  # a browser keeps the first of a repeated attribute
            self.fields.append((tag, seen))

    handle_startendtag = handle_starttag


def typed_fields(html):
    reader = FieldReader()
    reader.feed(html)
    return reader.fields


def field_kind(tag, attrs):
    """What the field is: 'textarea', or the input's type (an input with no type, or an unknown one, is a text box)."""
    return "textarea" if tag == "textarea" else attrs.get("type", "text").strip().lower()


def test_every_typed_field_and_results_area_is_masked_from_analytics():
    for page in PAGES:
        for tag, attrs in typed_fields(live_html(page)):
            if field_kind(tag, attrs) in UNMASKED_KINDS:
                continue
            assert attrs.get("data-clarity-mask") == "True", f"{page.name}: <{tag} id={attrs.get('id')!r}> is a typed field without data-clarity-mask=\"True\""
    check = live_html(CAREERS / "check.html")
    assert re.search(r'<div id="ck-out" data-clarity-mask="True"', check), "the results area of check.html must be masked"
    assert re.search(r'<span id="ck-who" data-clarity-mask="True"', check), "the username shown after a run (ck-who) must be masked"


def test_the_field_reader_is_not_fooled_by_look_alike_attributes():
    html = (
        '<input id="a" data-type="radio"><input id="b" type="TEXT"><input id="c" type="radio" data-clarity-mask="False">'
        '<input id="d" type="checkbox"><textarea id="e"></textarea><INPUT id="f" TYPE="search" DATA-CLARITY-MASK="True">'
        '<input id="g" type="radio"/><input id="h" type="text" type="radio"><input id="i" type="radio" type="text" data-clarity-mask="True" data-clarity-mask="False">'
    )
    kinds = {attrs["id"]: field_kind(tag, attrs) for tag, attrs in typed_fields(html)}
    assert kinds == {"a": "text", "b": "text", "c": "radio", "d": "checkbox", "e": "textarea", "f": "search", "g": "radio", "h": "text", "i": "radio"}
    assert [a["id"] for tag, a in typed_fields(html) if field_kind(tag, a) not in UNMASKED_KINDS and a.get("data-clarity-mask") != "True"] == ["a", "b", "e", "h"]


SCRIPT_SOURCES = [*PAGES, CAREERS / "hn.js"]


def test_fields_made_by_script_are_masked_too():
    """el('input', {...}) and el('textarea', {...}) in a HN Radar page or hn.js, on one line or many: the attributes must say data-clarity-mask."""
    found = 0
    for source in SCRIPT_SOURCES:
        text = source.read_text(encoding="utf-8")
        for match in re.finditer(r"""\bel\(\s*['"](?:input|textarea)['"]\s*,\s*\{(.*?)\}\s*[,)]""", text, re.S):
            found += 1
            assert "data-clarity-mask" in match.group(1), f"{source.name}: a field made by script has no mask: {match.group(0)[:90]!r}"
    assert found >= 2  # the instructions box and the company search: the pattern still finds the fields it is meant to check


def test_fields_are_made_only_in_ways_the_mask_test_can_see():
    """A field made another way (createElement, markup in a string, contenteditable) would escape the test above, so it is not allowed:
    use el('input' ...) or write the field in the page's HTML, where the mask is checked."""
    forbidden = [
        (r"""createElement\(\s*['"](?:input|textarea|select)['"]""", "document.createElement for a field"),
        (r"contenteditable", "a contenteditable area"),
        (r"""(?:innerHTML|outerHTML|insertAdjacentHTML)[^;]*<\s*(?:input|textarea)""", "a field written as markup in a string"),
        (r"""(?<!function )\bel\(\s*[a-zA-Z_$][\w$.]*\s*,""", "el() with a computed tag name (the mask test cannot see which tag it makes)"),
    ]
    for source in SCRIPT_SOURCES:
        text = source.read_text(encoding="utf-8")
        for pattern, what in forbidden:
            hit = re.search(pattern, text, re.I | re.S)
            assert not hit, f"{source.name}: {what} is not allowed on a HN Radar page ({hit.group(0)[:60]!r}): see site rule S2"


def test_no_page_says_it_uses_no_analytics_or_no_cookie():
    for page in PAGES:
        text = page.read_text(encoding="utf-8").lower()
        for phrase in ("no analytics script", "no cookie", "does not load includes/analytics"):
            assert phrase not in text, f"{page.name} still says '{phrase}' while the page loads analytics"


def test_the_readme_names_every_field_kind_it_leaves_unmasked():
    """The README's list of unmasked kinds must be exactly the kinds the mask test skips (UNMASKED_KINDS): same items, none missing,
    none extra, and 'buttons' is an item of its own (not just the tail of 'radio buttons'). It must say they are not masked."""
    readme = (CAREERS.parent.parent / "site" / "README.md").read_text(encoding="utf-8")
    start = readme.index("A new text input, textarea or results area gets the attribute")
    sentence = readme[start:readme.index("their clicks are counted", start)]
    assert "so they are not masked" in sentence
    listed = sentence[sentence.index("Dropdowns"):sentence.index(" (", sentence.index("Dropdowns"))]
    items = {item.strip() for item in re.split(r",| and ", listed) if item.strip()}
    assert items == {word for word in UNMASKED_KINDS.values() if word}, f"the README lists {sorted(items)}, the mask test skips {sorted(w for w in UNMASKED_KINDS.values() if w)}"
    for typed in ("text", "search", "email", "tel", "url", "password", "number", "textarea"):
        assert typed not in UNMASKED_KINDS, f"{typed} fields hold typed text: they must be masked, not skipped"
    assert "input, textarea, select or results area" not in readme  # the old sentence promised more than the test checks


def test_readme_and_the_site_rule_describe_the_masking():
    root = CAREERS.parent.parent
    readme = (root / "site" / "README.md").read_text(encoding="utf-8")
    rules = (root / "AGENTS.md").read_text(encoding="utf-8")
    assert "### Analytics and masking" in readme and "data-clarity-mask" in readme
    assert "data-clarity-mask" in rules and "leaves `analytics.js` out" not in rules


def test_the_example_result_is_built_from_the_example_data_and_cannot_be_clicked():
    """The landing page shows one company of the example data behind 'Try an example' (ck-example-data): no number or sentence is typed
    into the card by hand, so it cannot drift from real output. It says it is an example and holds no link, button or field."""
    check = live_html(CAREERS / "check.html")
    start = check.index('<div class="ck-tilecard ck-sample-card"')
    card = check[start:check.index("</section>", start)]
    assert '<span class="ck-ribbon">Example</span>' in card
    assert 'id="ck-sample-body"></div>' in card, "the card body must be filled from the data, not written into the page"
    for tag in ("<a ", "<button", "<input", "<textarea", "<select"):
        assert tag not in card, f"the example result must not contain {tag}"
    assert not re.search(r"\d+%", card), "a percentage typed into the card would be a number the matcher did not make"
    script = check[check.index("function fillSample()"):check.index("fillSample();\n")]
    assert "ck-example-data" in script
    for made in ("el('a'", "el('button'", "el('input'", "innerHTML"):
        assert made not in script, f"the example card must not build {made}"
    data = json.loads(re.search(r'<script type="application/json" id="ck-example-data">(.*?)</script>', check, re.S).group(1))
    written = [c for c in data["companies"] if c.get("draft") and c["draft"].get("lines")]
    assert written and isinstance(written[0]["fit_score"], int), "the example data needs a company with a written note for the card to show"


def test_the_privacy_explanation_can_be_opened_before_and_after_a_run():
    """The landing blocks are hidden once a result is shown, so the privacy explanation has a second home in the bar that stays."""
    check = live_html(CAREERS / "check.html")
    assert check.count('id="ck-privacy-info"') == 1 and check.count('id="ck-privacy-info2"') == 1
    after = check[check.index('id="ck-after"'):check.index('<header class="ck-hero')]
    assert 'id="ck-privacy-info2"' in after, "the privacy info must sit inside the after-run bar"
    assert "$('ck-privacy-info2').appendChild(info(PRIVACY" in check and "$('ck-privacy-info').appendChild(info(PRIVACY" in check


def test_check_yours_keeps_messages_progress_and_focus_where_the_visitor_is():
    """What a run says (asking GitHub, a bad username, a failed run, the result) and the progress steps sit right under the form, not below the
    explanations; the bar shown after a run takes the keyboard focus the hidden form leaves and stays in view while the results scroll."""
    check = live_html(CAREERS / "check.html")
    order = [check.index(marker) for marker in ('<header class="ck-hero', 'id="ck-cli"', 'id="ck-progress"', 'id="ck-out"', 'class="ck-landing ck-how"', 'class="ck-landing ck-sample"', 'class="ck-landing ck-faq"')]
    assert order == sorted(order), "the command-line panel, progress and result area must come right after the form and before the explanations"
    progress = check[check.index('id="ck-progress"'):check.index('id="ck-out"')]
    assert 'id="ck-steps"' in progress, "the progress steps must be outside the bar that only shows after a result"
    bar = check[check.index('id="ck-after"'):check.index('<header class="ck-hero')]
    assert 'id="ck-steps"' not in bar and 'id="ck-bar" tabindex="-1"' in bar
    assert "$('ck-bar').focus()" in check, "showResult must move the focus to the bar when the form it came from is hidden"
    watch = check[check.index("function watchBar()"):check.index("function watchBar()") + 1600]
    assert "new IntersectionObserver" in watch and "barWatch.observe($('ck-after'))" in watch and "stuck(true)" in watch and "stuck(false)" in watch, "the bar must be fixed when it scrolls out of view and freed when it returns"
    resize = next(line for line in watch.splitlines() if "new ResizeObserver" in line)
    assert ".observe($('ck-bar'))" in resize and "is-stuck" in resize and "minHeight" in resize and "offsetHeight" in resize, "the height kept for the fixed bar must follow the bar itself while it is fixed"
    assert "out.scrollIntoView({ block: 'nearest' })" in check, "a problem or progress message must be scrolled into view"


# ---- the section moved from /careers/ to /hn-jobs/: every page says so, and the old addresses lead to the new ones ----
REDIRECTS = CAREERS.parent / "redirects" / "careers"
NEW_BASE = "https://rawweights.com/hn-jobs/"


def new_url(page):
    return NEW_BASE + ("" if page.name == "index.html" else page.name)


def test_every_page_names_its_own_new_address_and_none_points_at_the_old_one():
    for page in PAGES:
        html = live_html(page)
        assert f'<link rel="canonical" href="{new_url(page)}">' in html, f"{page.name}: the canonical link must be {new_url(page)}"
        assert "rawweights.com/careers" not in html, f"{page.name} still names the old /careers/ address"
        assert not re.search(r"""(?:href|src)=["']/careers""", html), f"{page.name} links to the old /careers/ path"


def test_every_old_address_has_a_redirect_page_that_keeps_the_query_and_names_the_new_one():
    """GitHub Pages cannot send a real redirect, so each old page is a small page that moves the visitor by script (keeping ?job=... and ?q=...),
    by a meta refresh (no script) and by a link (neither), and names the new address as canonical for search engines."""
    stubs = sorted(path.name for path in REDIRECTS.glob("*.html"))
    assert stubs == sorted(page.name for page in PAGES), "every page of the section needs a redirect page at its old address, and no other"
    for page in PAGES:
        stub = (REDIRECTS / page.name).read_text(encoding="utf-8")
        target = new_url(page)[len("https://rawweights.com"):]
        assert f'<link rel="canonical" href="{new_url(page)}">' in stub
        assert f"location.replace('{target}' + location.search + location.hash)" in stub, f"{page.name}: the script must keep the query and the # part"
        assert f'<meta http-equiv="refresh" content="0; url={target}">' in stub
        assert f'<a href="{target}">' in stub


def test_the_company_page_says_a_post_without_a_company_has_no_show_hn_lookup_and_does_not_ask_for_a_file():
    """The parser says "Unknown" for a post that names no company and the Show HN builder makes no file for it on purpose (PR 85). The page must
    say so instead of "not produced yet", and must not request a file that is never made."""
    html = live_html(CAREERS / "company.html")
    assert "job.company.trim().toLowerCase() !== 'unknown'" in html
    block = html[html.index("if (!named) {"):html.index("H.loadJSON(H.paths.data + 'showhn/' + id")]
    assert "No Show HN lookup" in block and "return;" in block
    assert "Company not stated" in html[html.index("var named"):html.index("if (!named) {")]
    assert "Show HN data not produced yet" in html, "a post with a company name keeps the existing message for a missing file"


# ---- issue 76: the hybrid value shows in the explorer, the insights and the company page ----

def test_every_page_that_buckets_posts_by_remote_knows_hybrid():
    index, insights, company = (live_html(CAREERS / name) for name in ("index.html", "insights.html", "company.html"))
    hn = (CAREERS / "hn.js").read_text(encoding="utf-8")
    assert "function isHybrid(j)" in hn and "isHybrid(j) ? 'hybrid'" in hn and "isHybrid(j) ? 'Hybrid'" in hn
    assert 'id="r-hyb" value="hybrid"' in index and "workMode: j.work_mode === 'hybrid' ? 'hybrid' : null" in index
    assert "['hybrid', 'rw-hn-seg-hyb', 'Hybrid']" in index and "['hybrid', 'rw-hn-seg-hyb', 'Hybrid', 'hybrid']" in insights
    assert "hybrid: 0" in index and "hybrid: 0" in insights
    assert "['yes', 'hybrid', 'no', 'unknown'].indexOf(r)" in index, "?remote=hybrid from the insights page must be accepted"
    assert "workMode: j.work_mode === 'hybrid' ? 'hybrid' : null" in company and company.count("workMode: j.workMode") == 2
    assert ".rw-hn-seg-hyb" in (CAREERS / "hn.css").read_text(encoding="utf-8")


def test_a_file_without_work_mode_never_counts_as_hybrid():
    hn = (CAREERS / "hn.js").read_text(encoding="utf-8")
    assert "j.work_mode === 'hybrid' || j.workMode === 'hybrid'" in hn


def test_the_details_dialog_and_the_detail_ordering_know_hybrid():
    index, company = live_html(CAREERS / "index.html"), live_html(CAREERS / "company.html")
    assert "row('Remote or hybrid', j.workMode === 'hybrid' ? 'Hybrid (read from the post, not verified)'" in index
    assert "(j.remote !== null || j.workMode === 'hybrid' ? 1 : 0)" in company
    fit = (CAREERS / "hn-fit.js").read_text(encoding="utf-8")
    assert "job.work_mode === 'hybrid'" in fit and "(the post says hybrid)" in fit


def test_the_browser_match_result_carries_the_work_mode_of_its_job_like_the_python_one():
    fit = (CAREERS / "hn-fit.js").read_text(encoding="utf-8")
    assert "work_mode: job.work_mode === undefined ? null : job.work_mode," in fit
    golden = (CAREERS.parent.parent / "tests" / "fixtures" / "fit_golden.json").read_text(encoding="utf-8")
    assert '"work_mode": "hybrid"' in golden, "the shared golden file must hold a match whose job is hybrid"
