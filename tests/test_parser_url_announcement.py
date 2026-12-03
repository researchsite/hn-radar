"""A link on the first line is not a company, and a moderator's note is not a job (found by the review of the December data refresh, #145). Offline.

The two real posts are quoted as they are in the data (public Hacker News comments). A post is read as text, never fetched or opened."""

import json
from pathlib import Path

import pytest

from hnradar.cli import MODERATOR_ACCOUNTS, _jobs_from_thread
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


# ---- a moderator's note is skipped by who wrote it, not by what it says ----

EM = chr(0x2014)   # an em dash, written as a code point so the file stays plain ASCII
STORY ={"id": 1, "title": "Ask HN: Who is hiring? (December 2026)"}


def _comment(cid, text, author="someone"):
    return {"id": cid, "text": text, "author": author}


def test_the_moderators_note_is_skipped_and_counted_as_a_remark():
    jobs, skipped, empty, remarks = _jobs_from_thread(STORY, [_comment(50733378, ANNOUNCEMENT, "dang")])
    assert (jobs, skipped, empty, remarks) == ([], 0, 0, 1)


def test_the_moderator_accounts_are_these_three():
    assert MODERATOR_ACCOUNTS == {"dang", "tomhow", "sctb"}


@pytest.mark.parametrize("author", ["dang", "tomhow", "sctb"])
def test_each_moderator_account_is_skipped(author):
    assert _jobs_from_thread(STORY, [_comment(1, "Acme | Dev | Berlin", author)])[3] == 1   # whatever it says: a moderator does not post jobs in this thread


@pytest.mark.parametrize("author", ["Dang", "DANG", "TomHow"])
def test_the_account_name_is_compared_without_case(author):
    assert _jobs_from_thread(STORY, [_comment(1, ANNOUNCEMENT, author)])[3] == 1


@pytest.mark.parametrize("author", ["dangerous", "dang2", "xdang", "tomhows", "", None, "someone"])
def test_an_author_that_only_contains_a_moderator_name_is_not_one(author):
    jobs, _, _, remarks = _jobs_from_thread(STORY, [_comment(1, "Acme | Dev | Berlin", author)])
    assert (len(jobs), remarks) == (1, 0)


def test_a_comment_with_no_author_key_is_read_as_before():
    jobs, _, _, remarks = _jobs_from_thread(STORY, [{"id": 1, "text": "Acme | Dev | Berlin"}])
    assert (len(jobs), remarks) == (1, 0)


@pytest.mark.parametrize(
    "text",
    [
        "Acme | Dev | Berlin\nWe were on the front page yesterday.",
        f"Acme {EM} Senior Backend Engineer {EM} Berlin (Remote)\nBuild APIs for our data platform; we were featured on the front page of Hacker News",
        "Acme - Senior Backend Engineer\nOur product reached the front page.",
        "We're hiring! We hit the front page of Hacker News last week.",
        "Hi all: sorry about the frontpage, but we are hiring a designer in Berlin.",
    ],
)
def test_a_job_post_by_anyone_else_that_mentions_the_front_page_is_a_job(text):
    jobs, _, _, remarks = _jobs_from_thread(STORY, [_comment(1, text, "acme_founder")])
    assert (len(jobs), remarks) == (1, 0)


def test_the_front_page_is_not_a_text_signal_any_more():
    """The two readings of a text rule (a note about the front page vs a job that mentions it) kept opening holes in each other; who wrote the comment decides now."""
    assert is_remark(ANNOUNCEMENT) is False
    assert is_remark("Sorry about the front page") is False


def test_only_the_moderators_comment_is_skipped_among_others():
    comments = [_comment(1, "Acme | Dev | Berlin", "a"), _comment(2, ANNOUNCEMENT, "dang"), _comment(3, "Beta | Ops | Paris", "b")]
    jobs, _, _, remarks = _jobs_from_thread(STORY, comments)
    assert ([j.comment_id for j in jobs], remarks) == ([1, 3], 1)


# ---- the committed file ----


def _committed():
    path = Path(__file__).resolve().parent.parent / "data" / "jobs.json"
    return json.loads(path.read_text(encoding="utf-8"))


def test_no_job_of_the_committed_file_has_a_link_scheme_or_a_host_for_a_company():
    bad = sorted((r["comment_id"], r["company"]) for r in _committed() if r["company"].strip().lower() in {"http", "https", "www", "ftp"} or r["company"].lower().startswith(("http://", "https://", "www.")))
    assert bad == [], f"a link is a company in the committed file: {bad}"
