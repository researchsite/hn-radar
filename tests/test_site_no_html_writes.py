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
# `Function` as a capitalised word (the keyword `function` is not it), and a string handed to a timer is code too. This guards against an accident, not against an author who
# means to hide a call (`window["ev" + "al"]`): the review and rule 11 are the second line.
DANGEROUS = re.compile(
    r"\b(?:innerHTML|outerHTML|insertAdjacentHTML|srcdoc|createContextualFragment|DOMParser|setHTML)\b"
    r"|\bdocument\s*\.\s*write(?:ln)?\b"
    r"|\beval\b"
    r"|(?-i:\bFunction\b)"
    r"|\bset(?:Timeout|Interval)\s*\(\s*['\"`]"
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
    return [(n, line.strip()) for n, line in enumerate(text.splitlines(), 1) if DANGEROUS.search(line)]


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
    ],
)
def test_the_forms_that_once_slipped_through_are_caught(bad):
    assert hits(bad), bad


@pytest.mark.parametrize(
    "fine",
    [
        "function (root, factory) {", "function(x) { return x; }", "var f = function () {};", "(function () {})();", "arr.forEach(function (n) {})",   # the keyword is not the constructor
        "setTimeout(fn, 5)", "setTimeout(function () {}, 5)", "setInterval(tick, 10)", "setTimeout(() => go(), 5)", "clearTimeout(timer)",
        "var evaluation = 1", "medieval()", "retrieval(x)", "functional(x)", "FunctionalThing(x)", "var evalue = 2", "evaluate(x)",
    ],
)
def test_the_look_alikes_are_left_alone(fine):
    assert hits(fine) == [], fine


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
