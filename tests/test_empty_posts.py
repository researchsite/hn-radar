"""A comment with almost no text and almost no facts is not a job: fetch-hiring skips and counts it (issue 115)."""

import itertools
import json

import httpx
import pytest
from typer.testing import CliRunner

from conftest import SEARCH_URL
from hnradar.cli import app
from hnradar.models import Job
from hnradar.parse import EMPTY_POST_CHARS, is_empty_post, job_facts, parse_comment

pytestmark = pytest.mark.respx(assert_all_called=False)

runner = CliRunner()
REAL = "Acme | Senior Backend Engineer | Berlin | REMOTE | Python"
PROFILE_HTML = "I&#x27;m Sushant Gangurde, A Software Engineer focused on Full-Stack Development.<p>I work with React."


def job(text="x", **fields):
    base = {"comment_id": 1, "company": "Unknown", "raw_text": text}
    base.update(fields)
    return Job(**base)


def padded(n):
    return "z" * n


# ---- the rule on real posts ----

@pytest.mark.parametrize("html", ["India", "EIOU", ".", "", "<p></p><br>", "   ", "\U0001F680"])  # the three found in the data, and empty or markup-only comments
def test_a_comment_with_almost_no_text_and_no_facts_is_empty(html):
    assert is_empty_post(parse_comment(1, html)) is True


@pytest.mark.parametrize(
    "html",
    ["Acme | Engineer", "Acme | Senior Backend Engineer", "Acme | Backend Engineer | Berlin", "Acme | REMOTE", "Acme | Berlin", "Acme | Dev | Berlin", "Stripe | Remote | Python"],
)
def test_short_but_real_one_line_posts_are_kept(html):
    assert is_empty_post(parse_comment(1, html)) is False


@pytest.mark.parametrize("html", ["Acme is hiring", "Remote", "Hiring"])
def test_a_short_post_that_gives_one_fact_is_skipped(html):
    assert is_empty_post(parse_comment(1, html)) is True


def test_a_long_post_with_one_fact_is_a_badly_read_job_and_stays_in_the_data():
    text = "Rapiscan Systems and its parent company OSI are hiring for service techs."  # 75 characters, one fact: a separate parser problem
    parsed = parse_comment(1, text)
    assert job_facts(parsed) == 1 and is_empty_post(parsed) is False


# ---- the two conditions, exactly at the line ----

@pytest.mark.parametrize(
    "length, fields, empty",
    [
        (EMPTY_POST_CHARS - 1, {"company": "Acme"}, True),  # 39 characters, one fact
        (EMPTY_POST_CHARS, {"company": "Acme"}, False),  # 40 characters, one fact
        (EMPTY_POST_CHARS - 1, {"company": "Acme", "role": "Engineer"}, False),  # 39 characters, two facts
        (EMPTY_POST_CHARS, {"company": "Acme", "role": "Engineer"}, False),
        (EMPTY_POST_CHARS - 1, {}, True),  # 39 characters, no fact
        (1000, {}, False),  # a long post with no fact is not "almost no text"
        (0, {"company": "Acme", "role": "Engineer", "location": "Berlin"}, False),  # a text of nothing but three facts: the facts decide
    ],
)
def test_both_conditions_are_needed_and_the_line_is_exactly_40_characters(length, fields, empty):
    assert is_empty_post(job(padded(length), **fields)) is empty


FACTS = {"company": "Acme", "role": "Engineer", "location": "Berlin", "stack": ["Python"], "url": "https://acme.com/jobs"}


@pytest.mark.parametrize("name", FACTS)
def test_each_kind_of_fact_alone_is_one_fact(name):
    only = {name: FACTS[name]}
    assert job_facts(job("x", **only)) == 1 and is_empty_post(job("x", **only)) is True


@pytest.mark.parametrize("pair", list(itertools.combinations(FACTS, 2)))
def test_any_two_kinds_of_fact_make_a_job(pair):
    fields = {name: FACTS[name] for name in pair}
    assert job_facts(job("x", **fields)) == 2 and is_empty_post(job("x", **fields)) is False


@pytest.mark.parametrize("company", ["Unknown", "UNKNOWN", "  unknown ", "", "   "])
def test_an_unknown_or_empty_company_is_not_a_fact(company):
    assert job_facts(job("x", company=company)) == 0
    assert is_empty_post(job("x", company=company, role="Engineer")) is True
    assert is_empty_post(job("x", company=company, role="Engineer", location="Berlin")) is False


# ---- how length is counted ----

def test_whitespace_is_collapsed_before_counting():
    assert is_empty_post(job("a" + " " * 100 + "b", company="Acme")) is True  # 3 characters
    assert is_empty_post(job("word\n\n\n" * 12, company="Acme")) is False  # 12 words, 59 characters
    assert is_empty_post(job("  \n\t  ", company="Acme")) is True


@pytest.mark.parametrize("unit", ["я", "\U0001F680", "é"])  # a Cyrillic letter, an emoji, a letter with a combining accent (two code points)
def test_characters_are_counted_not_bytes(unit):
    per = len(unit)
    below = unit * ((EMPTY_POST_CHARS - 1) // per)
    at = unit * (EMPTY_POST_CHARS // per)
    assert len(below) < EMPTY_POST_CHARS <= len(at)
    assert is_empty_post(job(below, company="Acme")) is True
    assert is_empty_post(job(at, company="Acme")) is False


# ---- fetch-hiring ----

def item_url(story_id):
    return f"https://hn.algolia.com/api/v1/items/{story_id}"


def comment(comment_id, html):
    return {"id": comment_id, "type": "comment", "text": html, "children": []}


def mock_threads(respx_mock, dec, nov=None):
    hits = [{"objectID": "200", "title": "Ask HN: Who is hiring? (December 2026)", "created_at_i": 1800000200}]
    if nov is not None:
        hits.append({"objectID": "199", "title": "Ask HN: Who is hiring? (November 2026)", "created_at_i": 1790000200})
    respx_mock.get(SEARCH_URL).mock(return_value=httpx.Response(200, json={"hits": hits}))
    respx_mock.get(item_url(200)).mock(return_value=httpx.Response(200, json={"id": 200, "type": "story", "children": dec}))
    if nov is not None:
        return respx_mock.get(item_url(199)).mock(return_value=httpx.Response(200, json={"id": 199, "type": "story", "children": nov}))


def fetch(tmp_path, monkeypatch, *args):
    monkeypatch.chdir(tmp_path)
    out = tmp_path / "jobs.json"
    result = runner.invoke(app, ["fetch-hiring", "--out", str(out), *args])
    return result, (json.loads(out.read_text(encoding="utf-8")) if out.exists() else None)


def test_junk_posts_are_skipped_and_counted_apart_from_candidate_profiles(respx_mock, tmp_path, monkeypatch):
    mock_threads(respx_mock, [comment(1, REAL), comment(2, "India"), comment(3, "EIOU"), comment(4, "."), comment(5, PROFILE_HTML)])
    result, records = fetch(tmp_path, monkeypatch, "--keep-previous-below", "0")
    assert result.exit_code == 0, result.output
    assert [r["comment_id"] for r in records] == [1]
    assert "Skipped 1 candidate profile" in result.output
    assert "Skipped 3 posts with almost no text" in result.output


def test_one_junk_post_is_singular(respx_mock, tmp_path, monkeypatch):
    mock_threads(respx_mock, [comment(1, REAL), comment(2, "India")])
    result, _ = fetch(tmp_path, monkeypatch, "--keep-previous-below", "0")
    assert "Skipped 1 post with almost no text" in result.output


def test_no_junk_post_says_nothing(respx_mock, tmp_path, monkeypatch):
    mock_threads(respx_mock, [comment(1, REAL)])
    result, _ = fetch(tmp_path, monkeypatch, "--keep-previous-below", "0")
    assert result.exit_code == 0 and "almost no text" not in result.output and "Skipped" not in result.output


def test_json_keeps_stdout_valid_and_puts_both_notes_on_stderr(respx_mock, tmp_path, monkeypatch):
    mock_threads(respx_mock, [comment(1, REAL), comment(2, "."), comment(3, PROFILE_HTML)])
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["fetch-hiring", "--json", "--keep-previous-below", "0"])
    assert result.exit_code == 0, result.output
    assert [j["comment_id"] for j in json.loads(result.stdout)] == [1]
    assert "Skipped 1 candidate profile" in result.stderr and "Skipped 1 post with almost no text" in result.stderr
    assert "Skipped" not in result.stdout


def test_the_previous_thread_is_read_the_same_way_and_the_counts_add_up(respx_mock, tmp_path, monkeypatch):
    mock_threads(respx_mock, [comment(1, REAL), comment(2, "India")], nov=[comment(11, REAL), comment(12, "EIOU"), comment(13, "."), comment(14, PROFILE_HTML)])
    result, records = fetch(tmp_path, monkeypatch)
    assert result.exit_code == 0, result.output
    assert [r["comment_id"] for r in records] == [1, 11]
    assert "Skipped 1 candidate profile" in result.output and "Skipped 3 posts with almost no text" in result.output


def test_a_junk_post_does_not_count_towards_the_threshold(respx_mock, tmp_path, monkeypatch):
    newest = [comment(1, REAL), comment(2, REAL.replace("Acme", "Beta")), comment(3, "India"), comment(4, ".")]  # 2 jobs and 2 junk posts
    previous = mock_threads(respx_mock, newest, nov=[comment(11, "Old | Engineer | Paris")])
    result, records = fetch(tmp_path, monkeypatch, "--keep-previous-below", "3")  # 2 jobs is fewer than 3; had the junk counted, 4 would not be
    assert result.exit_code == 0, result.output
    assert previous.called and [r["comment_id"] for r in records] == [1, 2, 11]


def test_limit_counts_comments_read_and_the_skipped_ones_are_counted(respx_mock, tmp_path, monkeypatch):
    mock_threads(respx_mock, [comment(1, REAL), comment(2, "India"), comment(3, REAL.replace("Acme", "Beta"))])
    result, records = fetch(tmp_path, monkeypatch, "--limit", "2")
    assert result.exit_code == 0, result.output
    assert [r["comment_id"] for r in records] == [1]  # the first two comments: a job and a junk post
    assert "Skipped 1 post with almost no text" in result.output


def test_the_committed_jobs_file_holds_no_post_with_almost_no_text():
    """The data refresh (issue 113) dropped the three that the file held (50348693, 50352965, 50382129); a refresh that brings one back fails here."""
    from pathlib import Path

    data = json.loads((Path(__file__).resolve().parent.parent / "data" / "jobs.json").read_text(encoding="utf-8"))
    junk = sorted(r["comment_id"] for r in data if is_empty_post(Job.model_validate(r)))
    assert junk == [], f"posts with almost no text are in the committed file: {junk}"
