"""A link on the first line is not a company, and a moderator's note about the front page is not a job (found by the review of the December data refresh, #145). Offline.

The two real posts are quoted as they are in the data (public Hacker News comments). A post is read as text, never fetched or opened."""

import json
from pathlib import Path

import pytest

from hnradar.parse import is_remark, parse_comment

HUQ = (
    '<a href="https://huq.io/" rel="nofollow">https://huq.io/</a><p>Senior Full Stack engineer, with geospatial experience.'
    "<p>No visa sponsorship, 2 days a week in London office.<p>- Build and ship features in our Next.js / React / TypeScript platform."
)
ANNOUNCEMENT = (
    "Hi all: sorry this didn't hit the frontpage on the usual day (yesterday). Looking into fixing that for the future. "
    "In the meantime we can have it on the frontpage today."
)


# ---- a link on the first line is removed before the company is read ----


def test_a_first_line_that_is_only_a_link_is_an_unknown_company_not_the_scheme():
    job = parse_comment(1, HUQ)
    assert job.company == "Unknown"
    assert job.url == "https://huq.io/"   # the link is still the job's link


@pytest.mark.parametrize(
    "line",
    ["https://huq.io/", "HTTPS://HUQ.IO/", "http://huq.io", "www.huq.io", "WWW.HUQ.IO", "https://www.huq.io/careers?x=1#y", "https://user:pw@huq.io/x", "https://huq.io/a/b/c/d/e/f/g", "   https://huq.io/   "],
)
def test_a_line_with_nothing_but_a_link_gives_no_company(line):
    assert parse_comment(1, f"{line}<p>Senior Engineer. London.").company == "Unknown"


@pytest.mark.parametrize(
    "line, company",
    [
        ("Acme https://acme.com is hiring engineers", "Acme"),
        ("Acme is hiring https://acme.com/jobs", "Acme"),
        ("https://acme.com Acme is hiring a Python engineer", "Acme"),
        ("Acme www.acme.com is hiring", "Acme"),
        ("Acme HTTPS://ACME.COM is hiring", "Acme"),
        ("HTTPie is hiring a Python engineer", "HTTPie"),
        ("Wwwidgets Inc is hiring a Python engineer", "Wwwidgets Inc"),
        ("Acme, Inc. is hiring", "Acme, Inc."),
        ("https://acme.com We are Initech, a small team building widgets", "Initech"),   # the filler "We are" is only recognised when the line starts with it, so the gap the link leaves is trimmed
        ("www.acme.com   About Initech, a small team", "Initech"),
    ],
)
def test_a_name_is_kept_when_a_link_is_beside_it_and_a_name_that_only_looks_like_a_link_is_untouched(line, company):
    assert parse_comment(1, line).company == company


@pytest.mark.parametrize(
    "line",
    [
        "https://acme.com is hiring in Berlin", "https://acme.com is hiring: remote only", "www.acme.com are hiring now", "https://acme.com is hiring", "https://acme.com is looking for people in Berlin",
        "https://acme.com are seeking designers in Paris", "HTTPS://ACME.COM IS HIRING IN BERLIN", "https://acme.com is hiring a Python engineer",
        "is hiring in Berlin", "is hiring", "are hiring now", "Is Hiring In Berlin", "is looking for people", "are seeking designers",   # the same bug without a link: a line that starts with the verb has no name in it
    ],
)
def test_a_line_that_starts_with_a_hiring_phrase_has_no_company_in_it(line):
    """The review of the data PR: removing the link left "is hiring in Berlin", which the company cut does not recognise at the start of a line, and it became the company."""
    job = parse_comment(1, line)
    assert job.company == "Unknown"
    assert job.role != "is hiring a Python engineer"


@pytest.mark.parametrize(
    "line, company",
    [
        ("Issuu is hiring a designer in Berlin", "Issuu"), ("Areas Ltd are hiring in Paris", "Areas Ltd"), ("Seeking Alpha is hiring a developer in Berlin", "Seeking Alpha"),
        ("Looking Glass is looking for people in Berlin", "Looking Glass"), ("Isis Labs are hiring in Berlin", "Isis Labs"), ("Hiring Hub is hiring in Berlin", "Hiring Hub"),
        ("https://acme.com Issuu is hiring in Berlin", "Issuu"),
        # the verb must be a whole word on its own: "is" glued to the next word, or a longer word after it, is a name
        ("Islooking Co is hiring in Berlin", "Islooking Co"), ("Arehiring Ltd are hiring in Berlin", "Arehiring Ltd"),
        ("Is Lookingglass Labs is hiring in Berlin", "Is Lookingglass Labs"), ("Are Seekingalpha Inc are hiring in Berlin", "Are Seekingalpha Inc"), ("Is Hiringhub Inc is hiring in Berlin", "Is Hiringhub Inc"),
    ],
)
def test_a_company_whose_name_starts_with_those_letters_keeps_its_name(line, company):
    assert parse_comment(1, line).company == company


def test_a_pipe_header_is_read_as_before():
    job = parse_comment(1, "Huq | https://huq.io | Senior Engineer | London")
    assert (job.company, job.role) == ("Huq", "Senior Engineer")


def test_an_empty_post_and_a_very_long_first_line_are_not_an_error():
    assert parse_comment(1, "").company == "Unknown"
    long = parse_comment(2, "A" * 5000 + " https://x.example")
    assert len(long.company) <= 80


# ---- an announcement about the front page is a remark ----


def test_the_moderators_note_about_the_front_page_is_not_a_job():
    assert is_remark(ANNOUNCEMENT) is True
    assert parse_comment(50733378, ANNOUNCEMENT).company == "Hi all"   # what the parser made of it before: the reason the remark rule has to catch it


@pytest.mark.parametrize("word", ["frontpage", "front page", "Front Page", "FRONTPAGE", "front  page"])
def test_each_spelling_of_the_front_page_is_a_signal(word):
    assert is_remark(f"Sorry, it was not on the {word} today.") is True   # no other signal in the sentence, so only the front page can make it a remark


@pytest.mark.parametrize("text", ["Sorry, it was not on the storefront page today.", "Sorry, it was not on the front pages today.", "Sorry, it was not on the frontpages today.", "Sorry, it was not on the unfront page today."])
def test_a_word_that_only_contains_front_page_is_not_a_signal(text):
    """A storefront page, the front pages of newspapers: only the words front page (or frontpage) themselves count, whatever else the sentence says."""
    assert is_remark(text) is False


def test_a_remark_about_front_page_news_and_nothing_about_a_job_is_a_remark():
    assert is_remark("The front page news today is about something else entirely.") is True


@pytest.mark.parametrize(
    "text",
    [
        "Acme | Dev | Berlin\nWe were on the front page yesterday.",                      # a header is a post
        "We're hiring! We hit the front page of Hacker News last week.",
        "Acme is hiring a backend engineer. We were on the frontpage of Product Hunt.",
        "Hiring backend engineers in Berlin. Our launch made the front page.",
        "Acme is seeking designers; front page of HN, 40 comments.",
    ],
)
def test_a_job_post_that_mentions_the_front_page_is_still_a_job(text):
    assert is_remark(text) is False


@pytest.mark.parametrize("cue", ["we are hiring", "we're hiring", "is hiring", "Acme is seeking", "Acme is looking", "apply", "salary", "equity", "requirements", "responsibilities", "full-time", "visa", "benefits", "send your CV", "join us", "to hire"])
def test_each_job_cue_keeps_a_post_that_mentions_the_front_page(cue):
    assert is_remark(f"The frontpage: {cue} please.") is False


EM, EN = chr(0x2014), chr(0x2013)   # an em dash and an en dash, written as code points so the file stays plain ASCII


def test_the_post_of_the_review_with_a_dash_header_and_the_front_page_is_a_job():
    """The local review of the data PR: no pipe, a header with dashes, a duty line, and a mention of the front page; none of the job cues of _JOB_CUE matches it."""
    post = f"Acme {EM} Senior Backend Engineer {EM} Berlin (Remote)\nBuild APIs for our data platform; we were featured on the front page of Hacker News"
    assert is_remark(post) is False


@pytest.mark.parametrize(
    "first_line",
    [
        f"Acme {EM} Senior Backend Engineer {EM} Berlin (Remote)", f"Acme {EN} Senior Backend Engineer {EN} Berlin", "Acme - Senior Backend Engineer - Berlin", "Acme - Berlin",   # a spaced dash
        "Senior Backend Engineer at Acme, Berlin", "DevOps Engineer", "Product Designer, Acme (Berlin)", "Acme is based in Berlin, we need a designer",                       # a role word
    ],
)
def test_a_short_first_line_that_is_a_header_keeps_the_post_even_when_it_mentions_the_front_page(first_line):
    assert is_remark(f"{first_line}\nSorry, it was not on the front page today.") is False


@pytest.mark.parametrize(
    "first_line",
    ["Sorry-it was not on the front page today", f"Not hiring{EM}sorry about the frontpage", "Hi all: sorry this did not hit the frontpage today", "Sorry about the front page"],
)
def test_a_first_line_with_no_pipe_no_spaced_dash_and_no_role_word_is_not_a_header(first_line):
    assert is_remark(first_line) is True


def test_a_long_first_line_is_not_a_header_even_with_a_role_word_or_a_dash():
    """A remark is one long sentence: the sentence of the data, with developers in it, and the same with a spaced dash, are remarks. Only a SHORT first line can be a header."""
    from test_parser_135 import R_MARKET
    assert is_remark(R_MARKET + " The frontpage was empty.") is True
    assert is_remark("Sorry about the frontpage " + "x" * 90 + " - and that is all I wanted to say about it, developers.") is True


@pytest.mark.parametrize("filler, header", [(" Engineer ", "role word"), (" - ", "spaced dash")])
def test_the_header_limit_is_exactly_120_characters(filler, header):
    base = "Acme" + filler + "x" * 200
    at, over = base[:120], base[:121]
    assert (len(at), len(over)) == (120, 121)
    note = "\nSorry, it was not on the front page today."
    assert is_remark(at + note) is False, f"{header} in a first line of exactly 120 characters is a header"
    assert is_remark(over + note) is True, f"{header} in a first line of 121 characters is not"


def test_a_pipe_makes_a_header_whatever_the_length_and_only_on_the_first_line():
    assert is_remark("x" * 300 + " | Berlin\nSorry, it was not on the front page today.") is False
    assert is_remark("Sorry, it was not on the front page today.\nAcme | Senior Engineer | Berlin") is True


def test_a_short_remark_with_a_role_word_is_read_as_a_header_the_accepted_cost():
    """A miss costs a row on the page, a wrong drop costs a job: so a short first line with a role word is kept, even when it is a remark."""
    assert is_remark("Not hiring, I am a developer") is False


def test_the_length_cap_still_holds_for_the_front_page_signal():
    base = "Sorry, it was not on the frontpage."
    at = base + " " + "x" * (500 - len(base) - 1)
    assert len(at) == 500 and is_remark(at) is True
    assert is_remark(at + "x") is False


# ---- the committed file ----


def _committed():
    path = Path(__file__).resolve().parent.parent / "data" / "jobs.json"
    return json.loads(path.read_text(encoding="utf-8"))


def test_no_job_of_the_committed_file_has_a_link_scheme_or_a_host_for_a_company():
    bad = sorted((r["comment_id"], r["company"]) for r in _committed() if r["company"].strip().lower() in {"http", "https", "www", "ftp"} or r["company"].lower().startswith(("http://", "https://", "www.")))
    assert bad == [], f"a link is a company in the committed file: {bad}"
