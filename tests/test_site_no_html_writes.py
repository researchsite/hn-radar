"""AGENTS.md rule 11 (issue 47): post text reaches a page only as text. No page or script of `site/hn-jobs/` writes HTML at all.

The audit of issue 47 found none, so the check is exact: any use of an API that parses a string as HTML or code fails here, whatever it writes. A deliberate use of
fixed markup (an icon) is possible, but it is a decision for a person: add it to MENTIONS or TIMERS below, in the PR that adds it, with the reason, and the review sees the line.
"""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PAGES = ROOT / "site" / "hn-jobs"

# An API that turns a string into HTML or code. `srcdoc` and `javascript:` are here too: they run what a string says.
# Every mention counts, not only a call that looks like one: a trailing `\b` after `eval(` once let eval('x') through (review of issue 47), so `eval` is matched as a word and
# `Function` as a capitalised word (the keyword `function` is not it). A timer is code when its first argument is a string, and a string can hide on the next line, in a variable
# (even one called `async`) or behind a function that is called at once: no pattern tells those from a callback (three reviews tried), so EVERY timer is flagged and the real ones are
# listed by line in TIMERS below. The text is scanned as a whole, so a call split over lines is seen. This guards against an accident, not against an author who means to hide a call
# (`window["ev" + "al"]`): the review and rule 11 are the second line.
DANGEROUS = re.compile(
    r"\b(?:innerHTML|outerHTML|insertAdjacentHTML|srcdoc|createContextualFragment|DOMParser|setHTML)\b"
    r"|\bdocument\s*\.\s*write(?:ln)?\b"
    r"|\beval\b"
    r"|(?-i:\bFunction\b)"
    r"|\bset(?:Timeout|Interval)\b"
    r"|javascript:",
    re.I,
)

# (file, the stripped line) pairs that mention one of them without using it. Keep this list as short as you can.
MENTIONS = {
    ("site/hn-jobs/hn.js", "it is only ever written with textContent, never innerHTML. */"),
}

# Every timer of the pages, audited one by one: each is given an INLINE function and a plain delay (a name or a number). A new timer fails the scan until a person adds its line here, in
# the PR that adds it; a change to one of these lines (a string, a call, a function that is invoked at once) fails it too, because the line is no longer in the list.
TIMERS = {
    ("site/hn-jobs/check.html", "var timer = setTimeout(function () { timedOut = true; c.abort(); }, DATA_TIMEOUT_MS);"),
    ("site/hn-jobs/company.html", "input.addEventListener('input', function () { clearTimeout(timer); timer = setTimeout(function () { limit = DIR_PAGE; draw(); }, 120); });"),
    ("site/hn-jobs/hn-ai.js", "var wait = new Promise(function (resolve) { timer = setTimeout(function () { resolve('unavailable'); }, limit); });"),
    ("site/hn-jobs/hn-ai.js", "timer = ms > 0 ? setTimeout(function () { timedOut = what; ctl.abort(); }, ms) : null;"),
    ("site/hn-jobs/hn-github.js", "if (timeoutMs > 0) timer = setTimeout(function () { timedOut = true; ctl.abort(); }, timeoutMs);"),
    ("site/hn-jobs/index.html", "$('hn-q').addEventListener('input', function () { clearTimeout(timer); timer = setTimeout(function () { runSearch(filters().q).then(reset); }, 120); });"),
}
ALLOWED = MENTIONS | TIMERS

# The shape every audited timer has: setTimeout(function () { ...no braces... }, a name or a number). A function that is called at once ends `}(), ...`, not `}, ...`.
TIMER_SHAPE = re.compile(r"\bset(?:Timeout|Interval)\(function \(\) \{[^{}]*\}, [A-Za-z_0-9]+\)")
TIMER_WORD = re.compile(r"\bset(?:Timeout|Interval)\b")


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
        "document\n  .write(x)", "eval\n('x')",
        # every timer is flagged, whatever it is given: a string, on this line or the next, a template, a variable, a call
        "setTimeout('alert(1)', 0)", 'setInterval("x", 5)', "setTimeout(`x`, 1)", "window.setTimeout ( 'x' , 1)", "SETTIMEOUT('x', 1)", "setTimeout" + chr(9) + "(code, 5)",
        "setTimeout(\n  'x', 5)", "setTimeout(\ncode, 5)", "setInterval(\n`x`, 1)", "setTimeout(  \n\n  'x', 5)",
        "setTimeout(code, 5)", "setTimeout(js + 'x', 5)", "window.setTimeout(code, 1)", "setTimeout(window.code, 5)", "setTimeout(fn, 5)", "setInterval(tick, 10)",
        "setTimeout(`${x}`, 5)", "setTimeout(getCode(), 5)", "setTimeout(a || b, 5)", "setTimeout(cb.bind(null), 5)", "setTimeout ('x', 5)", "setInterval (code, 5)",
        "setTimeout((code), 5); const f = () => 1;", "setTimeout((code)(), 5); go(() => 1)", "setTimeout((a, b), 5); h(x => x)", "setInterval((js), 1); items.map(i => i)",
        # the review of issue 47, round 3: a variable called async, and a function that is called at once and returns a string, passed the guard that exempted "async" and "function"
        "var async = j.raw_text; setTimeout(async, 0)", "setTimeout(function(){ return j.raw_text }(), 0)", "setTimeout((function () { return x })(), 0)",
        "setTimeout(async function () { return x }(), 0)", "setInterval(async, 1)", "setTimeout(function () { return j.raw_text; }(), 5)",
        # and the callbacks themselves: a new timer, even a harmless one, is a person's decision
        "setTimeout(function () {}, 5)", "setTimeout(() => go(), 5)", "setTimeout(async function () {}, 5)", "setTimeout(async () => {}, 5)", "setTimeout(e => go(e), 5)",
        "setTimeout(\n  function () {}, 5)", "setInterval(function () { tick(); }, 1000)",
    ],
)
def test_the_forms_that_once_slipped_through_are_caught(bad):
    assert hits(bad), bad


@pytest.mark.parametrize(
    "fine",
    [
        "function (root, factory) {", "function(x) { return x; }", "var f = function () {};", "(function () {})();", "arr.forEach(function (n) {})",   # the keyword is not the constructor
        "clearTimeout(timer)", "clearInterval(timer)", "var timeoutMs = 5", "mySetTimeoutHelper(x)", "setTimeoutMs = 3", "var setTimeouts = []",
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
    assert found == [], "rule 11 (AGENTS.md): post text reaches a page only as text. These lines write HTML, run a string, or start a timer nobody audited:\n" + "\n".join(found)


def test_every_allowed_line_still_exists_so_the_list_cannot_go_stale():
    seen = set()
    for path in scanned_files():
        rel = path.relative_to(ROOT).as_posix()
        seen.update((rel, line) for _, line in hits(path.read_text(encoding="utf-8")))
    assert ALLOWED <= seen, f"ALLOWED names a line that is gone: {sorted(ALLOWED - seen)}"


def test_the_only_allowed_mention_is_a_comment_that_forbids_it():
    assert len(MENTIONS) == 1
    ((rel, line),) = MENTIONS
    assert "never innerHTML" in line and rel == "site/hn-jobs/hn.js"


def test_there_are_exactly_the_six_audited_timers_and_each_has_the_safe_shape():
    """Adding a timer is a decision: it needs its line in TIMERS (and this count changed) in the PR that adds it, so the review sees it."""
    assert len(TIMERS) == 6
    for rel, line in sorted(TIMERS):
        assert len(TIMER_WORD.findall(line)) == 1, f"{rel}: one timer to a line: {line}"
        assert TIMER_SHAPE.search(line), f"{rel}: an audited timer is given an inline function and a plain delay: {line}"
        assert (rel, line) in ALLOWED and (rel, line) not in MENTIONS


@pytest.mark.parametrize("good", ["setTimeout(function () { a(); }, 5)", "setInterval(function () { }, ms)", "x = setTimeout(function () { a = 1; b(); }, DATA_TIMEOUT_MS);", "setTimeout(function () { go(); }, 120)"])
def test_the_shape_accepts_an_inline_function_and_a_plain_delay(good):
    assert TIMER_SHAPE.search(good), good


@pytest.mark.parametrize(
    "bad",
    [
        "setTimeout(function () { if (a) { b(); } }, 5)",          # braces inside: needs a person to look at the body
        "setTimeout(function () { a(); }, f())", "setTimeout(function () { a(); }, a.b)", "setTimeout(function () { a(); }, 1 + 2)", "setTimeout(function () { a(); }, 'x')",
        "setTimeout(function () { a(); }(), 5)", "setTimeout((function () { a(); }), 5)", "setTimeout(() => { a(); }, 5)", "setTimeout(async function () { a(); }, 5)",
        "setTimeout(code, 5)", "setTimeout('x', 5)", "setTimeout(function () { a(); }, )",
    ],
)
def test_the_shape_refuses_anything_that_is_not_an_inline_function_with_a_plain_delay(bad):
    assert not TIMER_SHAPE.search(bad), bad


def test_a_change_that_makes_an_audited_timer_run_a_string_leaves_the_list_and_the_shape():
    """The same line, edited the way the reviews showed: called at once, given a variable, given a string, or a second timer on the line."""
    for rel, line in sorted(TIMERS):
        iife = line.replace("}, ", "}(), ", 1)                                      # a function that is called at once returns what it likes
        variable = line.replace("(function () {", "(async, 0); (function () {", 1)  # a variable called async in front of it
        string = line.replace("(function () {", "('x'); (function () {", 1)
        second = line + " setTimeout(code, 1);"                                     # a second timer on the same line
        second_interval = line + " setInterval(code, 1);"
        for edited in (iife, variable, string, second, second_interval):
            assert edited != line
            assert (rel, edited) not in ALLOWED   # any edit leaves the list, so the scan flags the line
        for edited in (iife, variable, string):
            assert not TIMER_SHAPE.search(edited)  # and none of the three keeps the safe shape
        assert len(TIMER_WORD.findall(second)) == 2 and len(TIMER_WORD.findall(second_interval)) == 2  # the second timer is a second mention, whichever it is
