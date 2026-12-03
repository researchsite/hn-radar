"""AGENTS.md rule 11 (issue 47): post text reaches a page only as text. No page or script of `site/hn-jobs/` writes HTML at all.

The audit of issue 47 found none, so the check is exact: any use of an API that parses a string as HTML or code fails here, whatever it writes. A deliberate use of
fixed markup (an icon) is possible, but it is a decision for a person: add it to ALLOWED below, in the PR that adds it, with the reason, and the review sees the line.
"""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PAGES = ROOT / "site" / "hn-jobs"

# An API that turns a string into HTML or code. `srcdoc` and `javascript:` are here too: they run what a string says.
# Every mention counts, not only a call that looks like one: a trailing `\b` after `eval(` once let eval('x') through (review of issue 47), so `eval` is matched as a word and
# `Function` as a capitalised word (the keyword `function` is not it). A timer is code when its first argument is a string, and a string can be on the next line or in a variable,
# so a timer may be given ONLY an inline function or arrow (every real use is `setTimeout(function () { ... }, ms)`): anything else is flagged and needs a person's decision. The
# text is scanned as a whole, so a call split over lines is seen. This guards against an accident, not against an author who means to hide a call (`window["ev" + "al"]`): the
# review and rule 11 are the second line.
DANGEROUS = re.compile(
    r"\b(?:innerHTML|outerHTML|insertAdjacentHTML|srcdoc|createContextualFragment|DOMParser|setHTML)\b"
    r"|\bdocument\s*\.\s*write(?:ln)?\b"
    r"|\beval\b"
    r"|(?-i:\bFunction\b)"
    r"|\bset(?:Timeout|Interval)\s*\((?!\s*(?:async\b|function\b|\([^()]*\)\s*=>|[A-Za-z_$][\w$]*\s*=>))"
    r"|javascript:",
    re.I,
)

# (file, the stripped line) pairs that mention one of them without using it. Keep this list empty if you can.
ALLOWED = {
    ("site/hn-jobs/hn.js", "it is only ever written with textContent, never innerHTML. */"),
}


def scanned_files():
    return sorted(p for p in PAGES.rglob("*") if p.is_file() and p.suffix in {".html", ".js", ".css"} and "data" not in p.relative_to(PAGES).parts and "pagefind" not in p.relative_to(PAGES).parts)


def hits(text):
    """(line number, stripped line) of every match, in order, once per line; a match that spans lines is reported at the line it starts on."""
    lines = text.split("\n")
    found = {}
    for match in DANGEROUS.finditer(text):
        number = text.count("\n", 0, match.start()) + 1
        found[(number, lines[number - 1].strip())] = None
    return list(found)


def test_the_scan_finds_the_pages_and_scripts_it_is_meant_to_cover():
    names = {p.name for p in scanned_files()}
    assert {"index.html", "company.html", "insights.html", "check.html", "hn.js", "hn-fit.js", "hn-draft.js", "hn-ai.js", "hn-github.js", "hn.css"} <= names


def test_the_pattern_catches_every_way_to_write_html_and_ignores_plain_text():
    for bad in ("el.innerHTML = x", "a.outerHTML=x", "e.insertAdjacentHTML('beforeend', x)", "document.write(x)", "document.writeln(x)", "document . write(x)", "eval(x)", "new Function('return 1')",
                "iframe.srcdoc = x", "range.createContextualFragment(x)", "new DOMParser()", "el.setHTML(x)", "href: 'javascript:alert(1)'", "el.InnerHTML = x"):
        assert hits(bad), bad
    for fine in ("el.textContent = x", "document.createTextNode(x)", "var evaluation = 1", "retrieval(x)", "document.writer = 1", "the javascript language"):
        assert hits(fine) == [], fine


@pytest.mark.parametrize(
    "bad",
    [
        "eval('x')", 'eval("x")', "eval(`x`)", "eval (x)", "eval( 'x' )", "window.eval('x')", "window['eval']('x')", "(0, eval)('x')", "globalThis.eval(code)",   # the quoted forms were the hole
        "Function('return 1')", "new Function('return 1')", "new  Function ('x')", "window.Function('x')", "globalThis['Function']('x')", "Function.prototype.constructor('x')",
        "setTimeout('alert(1)', 0)", 'setInterval("x", 5)', "setTimeout(`x`, 1)", "window.setTimeout ( 'x' , 1)", "SETTIMEOUT('x', 1)",
        # the review of issue 47, round 2: a string on the next line, or in a variable, reached a timer unseen
        "setTimeout(\n  'x', 5)", "setTimeout(\ncode, 5)", "setInterval(\n`x`, 1)", "setTimeout(  \n\n  'x', 5)", "document\n  .write(x)", "eval\n('x')",
        "setTimeout(code, 5)", "setTimeout(js + 'x', 5)", "window.setTimeout(code, 1)", "setTimeout(window.code, 5)", "setTimeout(fn, 5)", "setInterval(tick, 10)",
        "setTimeout(`${x}`, 5)", "setTimeout(getCode(), 5)", "setTimeout(a || b, 5)", "setTimeout(cb.bind(null), 5)", "setTimeout ('x', 5)", "setInterval (code, 5)",
        # a bracket before the argument, and an arrow later on the same line, must not make a variable look like an arrow function
        "setTimeout((code), 5); const f = () => 1;", "setTimeout((code)(), 5); go(() => 1)", "setTimeout((a, b), 5); h(x => x)", "setInterval((js), 1); items.map(i => i)", "setTimeout" + chr(9) + "(code, 5)",
    ],
)
def test_the_forms_that_once_slipped_through_are_caught(bad):
    assert hits(bad), bad


@pytest.mark.parametrize(
    "fine",
    [
        "function (root, factory) {", "function(x) { return x; }", "var f = function () {};", "(function () {})();", "arr.forEach(function (n) {})",   # the keyword is not the constructor
        "setTimeout(function () {}, 5)", "setTimeout(() => go(), 5)", "clearTimeout(timer)", "clearInterval(timer)",
        "setTimeout(async function () {}, 5)", "setTimeout(async () => {}, 5)", "setTimeout(e => go(e), 5)", "setTimeout((a, b) => go(), 5)", "setTimeout(\n  function () {}, 5)",
        "setTimeout(function(){ x(); }, 5)", "var timer = setTimeout(function () { timedOut = true; c.abort(); }, DATA_TIMEOUT_MS);",   # the shape of every real use
        "timer = ms > 0 ? setTimeout(function () { timedOut = what; ctl.abort(); }, ms) : null;", "setInterval(function () { tick(); }, 1000)",
        "var evaluation = 1", "medieval()", "retrieval(x)", "functional(x)", "FunctionalThing(x)", "var evalue = 2", "evaluate(x)",
    ],
)
def test_the_look_alikes_are_left_alone(fine):
    assert hits(fine) == [], fine


def test_a_call_split_over_lines_is_reported_at_its_first_line():
    assert hits("a\nsetTimeout(\n'x', 1)\nb") == [(2, "setTimeout(")]
    assert hits("a\ndocument\n  .write(x)\nb") == [(2, "document")]


def test_two_hits_on_one_line_are_one_report_and_crlf_files_report_the_right_line():
    assert hits("eval('a'); eval('b')") == [(1, "eval('a'); eval('b')")]
    assert hits("a\r\nsetTimeout(code, 1)\r\nb\r\n") == [(2, "setTimeout(code, 1)")]


def test_a_unicode_line_separator_is_not_a_line_break_for_the_report():
    """Only a newline starts a new line, as in an editor and in `git grep`: str.splitlines would also split on these and report the wrong line."""
    for sep in (chr(0x2028), chr(0x2029), "\x0b", "\x0c", "\x85", "\x1c"):  # LINE SEPARATOR, PARAGRAPH SEPARATOR, vertical tab, form feed, next line, file separator
        assert hits(f"a{sep}b\nsetTimeout(code, 1)") == [(2, "setTimeout(code, 1)")], repr(sep)


def test_text_with_no_hit_has_no_report_and_the_line_count_is_right_after_blank_lines():
    assert hits("") == [] and hits("var a = 1;\n\n\nvar b = 2;\n") == []
    assert hits("\n\n\nel.innerHTML = x") == [(4, "el.innerHTML = x")]


def test_no_page_or_script_writes_html_or_runs_a_string():
    found = []
    for path in scanned_files():
        rel = path.relative_to(ROOT).as_posix()
        for number, line in hits(path.read_text(encoding="utf-8")):
            if (rel, line) not in ALLOWED:
                found.append(f"{rel}:{number}: {line[:100]}")
    assert found == [], "rule 11 (AGENTS.md): post text reaches a page only as text. These lines write HTML or run a string:\n" + "\n".join(found)


def test_every_allowed_line_still_exists_so_the_list_cannot_go_stale():
    seen = set()
    for path in scanned_files():
        rel = path.relative_to(ROOT).as_posix()
        seen.update((rel, line) for _, line in hits(path.read_text(encoding="utf-8")))
    assert ALLOWED <= seen, f"ALLOWED names a line that is gone: {sorted(ALLOWED - seen)}"


def test_the_only_allowed_mention_is_a_comment_that_forbids_it():
    assert len(ALLOWED) == 1
    ((rel, line),) = ALLOWED
    assert "never innerHTML" in line and rel == "site/hn-jobs/hn.js"
