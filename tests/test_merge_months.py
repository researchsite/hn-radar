"""fetch-hiring keeps the previous month's jobs while the newest thread has fewer than N jobs (issue 110)."""

import json

import httpx
import pytest
from typer.testing import CliRunner

from conftest import SEARCH_URL
from hnradar import parse
from hnradar.cli import app
from hnradar.sources import hn

pytestmark = pytest.mark.respx(assert_all_called=False)  # a route that must stay unused is registered on purpose

runner = CliRunner()
DEC, NOV, OCT = 200, 199, 198
PROFILE_HTML = "I&#x27;m Sushant Gangurde, A Software Engineer focused on Full-Stack Development.<p>I work with React."


def item_url(story_id):
    return f"https://hn.algolia.com/api/v1/items/{story_id}"


def hit(story_id, title, when):
    return {"objectID": str(story_id), "title": title, "created_at_i": when}


SEARCH_HITS = [
    hit(201, "Ask HN: Who wants to be hired? (December 2026)", 1800000300),
    hit(DEC, "Ask HN: Who is hiring? (December 2026)", 1800000200),
    hit(197, "Ask HN: Who wants to be hired? (November 2026)", 1790000300),  # newer than the November hiring thread, and not a hiring thread
    hit(NOV, "Ask HN: Who is hiring? (November 2026)", 1790000200),
    hit(OCT, "Ask HN: Who is hiring? (October 2026)", 1780000200),
]


def post(comment_id, company, **extra):
    return {"id": comment_id, "type": "comment", "text": f"{company} | Engineer | Berlin | REMOTE | Python", "children": [], **extra}


def thread(story_id, title, comments):
    return {"id": story_id, "type": "story", "title": title, "children": comments}


def mock_search(respx_mock, hits=SEARCH_HITS):
    return respx_mock.get(SEARCH_URL).mock(return_value=httpx.Response(200, json={"hits": hits}))


def mock_thread(respx_mock, story_id, title, comments):
    return respx_mock.get(item_url(story_id)).mock(return_value=httpx.Response(200, json=thread(story_id, title, comments)))


DEC_POSTS = [post(301, "Dec One"), post(302, "Dec Two"), post(303, "Dec Three")]
NOV_POSTS = [post(401, "Nov One"), post(402, "Nov Two"), post(403, "Nov Three"), post(404, "Nov Four")]


def setup(respx_mock, dec=DEC_POSTS, nov=NOV_POSTS):
    mock_search(respx_mock)
    mock_thread(respx_mock, DEC, "Ask HN: Who is hiring? (December 2026)", dec)
    return mock_thread(respx_mock, NOV, "Ask HN: Who is hiring? (November 2026)", nov)


def fetch(tmp_path, monkeypatch, *args):
    monkeypatch.chdir(tmp_path)
    out = tmp_path / "jobs.json"
    result = runner.invoke(app, ["fetch-hiring", "--out", str(out), *args])
    records = json.loads(out.read_text(encoding="utf-8")) if out.exists() else None
    return result, records


# ---- the merge ----

def test_a_thin_newest_thread_gets_the_previous_month_after_it(respx_mock, tmp_path, monkeypatch):
    setup(respx_mock)
    result, records = fetch(tmp_path, monkeypatch)
    assert result.exit_code == 0, result.output
    assert [r["comment_id"] for r in records] == [301, 302, 303, 401, 402, 403, 404]  # newest month first
    assert [(r["month"], r["thread_id"]) for r in records] == [("2026-12", DEC)] * 3 + [("2026-11", NOV)] * 4  # each job keeps its own
    assert 'Wrote 7 jobs from "Ask HN: Who is hiring? (December 2026)" (3 jobs, fewer than 150) and "Ask HN: Who is hiring? (November 2026)" (4 jobs)' in result.output


@pytest.mark.parametrize("n, merges", [(2, False), (3, False), (4, True)])  # the newest thread has 3 jobs: below, exactly at, over the threshold
def test_the_threshold_is_exclusive_at_exactly_n_jobs(respx_mock, tmp_path, monkeypatch, n, merges):
    previous = setup(respx_mock)
    result, records = fetch(tmp_path, monkeypatch, "--keep-previous-below", str(n))
    assert result.exit_code == 0, result.output
    assert previous.called is merges
    assert len(records) == (7 if merges else 3)


def test_zero_turns_the_merge_off(respx_mock, tmp_path, monkeypatch):
    previous = setup(respx_mock)
    result, records = fetch(tmp_path, monkeypatch, "--keep-previous-below", "0")
    assert result.exit_code == 0 and not previous.called and len(records) == 3
    assert "and" not in result.output.splitlines()[0].split("jobs from", 1)[1]  # the line names one thread only


@pytest.mark.parametrize("value", ["-1", "abc", "1.5", ""])
def test_a_negative_or_text_threshold_is_refused(respx_mock, tmp_path, monkeypatch, value):
    setup(respx_mock)
    result, records = fetch(tmp_path, monkeypatch, "--keep-previous-below", value)
    assert result.exit_code == 2 and records is None


def test_limit_is_a_quick_test_of_the_newest_thread_and_never_asks_for_the_previous_month(respx_mock, tmp_path, monkeypatch):
    previous = setup(respx_mock)
    result, records = fetch(tmp_path, monkeypatch, "--limit", "2")
    assert result.exit_code == 0 and not previous.called
    assert [r["comment_id"] for r in records] == [301, 302]


def test_limit_zero_also_stays_on_the_newest_thread(respx_mock, tmp_path, monkeypatch):
    previous = setup(respx_mock)
    result, records = fetch(tmp_path, monkeypatch, "--limit", "0")
    assert result.exit_code == 0 and not previous.called and records == []


def test_json_prints_the_merged_list_and_keeps_notes_off_stdout(respx_mock, tmp_path, monkeypatch):
    setup(respx_mock, dec=[post(301, "Dec One"), {"id": 302, "type": "comment", "text": PROFILE_HTML, "children": []}])
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["fetch-hiring", "--json"])
    assert result.exit_code == 0, result.output
    assert [j["comment_id"] for j in json.loads(result.stdout)] == [301, 401, 402, 403, 404]
    assert "Skipped 1 candidate profile" in result.stderr and "Skipped" not in result.stdout


# ---- what the previous thread holds ----

def test_a_previous_thread_with_no_comments_adds_nothing_and_does_not_fail(respx_mock, tmp_path, monkeypatch):
    setup(respx_mock, nov=[])
    result, records = fetch(tmp_path, monkeypatch)
    assert result.exit_code == 0, result.output
    assert [r["comment_id"] for r in records] == [301, 302, 303]
    assert "(0 jobs)" in result.output


def test_candidate_profiles_in_both_threads_are_skipped_and_counted_together(respx_mock, tmp_path, monkeypatch):
    profile = {"id": 900, "type": "comment", "text": PROFILE_HTML, "children": []}
    setup(respx_mock, dec=[post(301, "Dec One"), {**profile, "id": 901}], nov=[post(401, "Nov One"), {**profile, "id": 902}])
    result, records = fetch(tmp_path, monkeypatch)
    assert [r["comment_id"] for r in records] == [301, 401]
    assert "Skipped 2 candidate profiles" in result.output


def test_a_post_in_both_threads_is_kept_once_and_the_newest_copy_wins(respx_mock, tmp_path, monkeypatch):
    setup(respx_mock, dec=[post(301, "New Name")], nov=[post(301, "Old Name"), post(401, "Nov One")])
    result, records = fetch(tmp_path, monkeypatch)
    assert [(r["comment_id"], r["company"], r["month"]) for r in records] == [(301, "New Name", "2026-12"), (401, "Nov One", "2026-11")]
    assert "(1 jobs)" in result.output  # the duplicate is not counted for the previous month


def test_closed_flags_come_from_each_threads_own_comments(respx_mock, tmp_path, monkeypatch):
    closing = {"id": 450, "type": "comment", "author": "poster", "text": "Applications are closed.", "children": []}
    closed_post = post(401, "Nov One", author="poster")
    closed_post["children"] = [closing]
    setup(respx_mock, nov=[closed_post, post(402, "Nov Two")])
    result, records = fetch(tmp_path, monkeypatch)
    by_id = {r["comment_id"]: r for r in records}
    assert (by_id[401]["closed"], by_id[401]["closed_comment_id"]) == (True, 450)
    assert not by_id[301]["closed"] and not by_id[402]["closed"]


# ---- which thread is "the month before" ----

@pytest.mark.parametrize("month, before", [("2026-12", "2026-11"), ("2026-02", "2026-01"), ("2027-01", "2026-12"), ("2000-01", "1999-12")])
def test_the_month_before_crosses_the_year_boundary(month, before):
    assert parse.previous_month(month) == before


def story(story_id, title):
    return {"id": story_id, "title": title}


def test_the_previous_thread_is_the_one_of_the_calendar_month_before():
    stories = [story(3, "Ask HN: Who is hiring? (January 2027)"), story(2, "Ask HN: Who is hiring? (December 2026)"), story(1, "Ask HN: Who is hiring? (November 2026)")]
    assert parse.previous_thread(stories) == (stories[1], "")


def test_of_two_threads_for_the_same_month_the_newest_is_used_and_the_other_is_named():
    stories = [story(4, "Ask HN: Who is hiring? (December 2026)"), story(3, "Ask HN: Who is hiring? (November 2026)"), story(2, "Ask HN: Who is hiring? (November 2026)")]
    assert parse.previous_thread(stories) == (stories[1], "2 threads are titled for 2026-11: used the newest (3) and ignored 2")


def test_of_three_threads_for_one_month_every_ignored_one_is_named():
    stories = [story(5, "Ask HN: Who is hiring? (December 2026)")] + [story(n, "Ask HN: Who is hiring? (November 2026)") for n in (4, 3, 2)]
    assert parse.previous_thread(stories)[1] == "3 threads are titled for 2026-11: used the newest (4) and ignored 3, 2"


def test_a_gap_is_not_bridged():
    stories = [story(3, "Ask HN: Who is hiring? (December 2026)"), story(2, "Ask HN: Who is hiring? (October 2026)")]
    assert parse.previous_thread(stories) == (None, "no thread for 2026-11 was found")


def test_a_newest_title_without_a_month_has_no_previous_thread():
    stories = [story(3, "Ask HN: Who is hiring?"), story(2, "Ask HN: Who is hiring? (November 2026)")]
    assert parse.previous_thread(stories) == (None, "the newest thread's title names no month")


def test_one_thread_alone_has_no_previous_thread():
    assert parse.previous_thread([story(1, "Ask HN: Who is hiring? (December 2026)")]) == (None, "no thread for 2026-11 was found")


def test_a_gap_writes_the_newest_thread_alone_and_says_why(respx_mock, tmp_path, monkeypatch):
    mock_search(respx_mock, [SEARCH_HITS[1], SEARCH_HITS[4]])  # December and October only
    mock_thread(respx_mock, DEC, "Ask HN: Who is hiring? (December 2026)", DEC_POSTS)
    result, records = fetch(tmp_path, monkeypatch)
    assert result.exit_code == 0, result.output
    assert len(records) == 3
    assert "Wrote the newest thread only: no thread for 2026-11 was found." in result.stderr


def test_the_wants_to_be_hired_thread_is_never_the_previous_month(respx_mock, tmp_path, monkeypatch):
    previous = setup(respx_mock)  # the search lists a newer November "Who wants to be hired?" (197) than the hiring thread (199)
    result, records = fetch(tmp_path, monkeypatch)
    assert result.exit_code == 0 and previous.called
    assert {r["thread_id"] for r in records} == {DEC, NOV}


def test_the_search_lists_hiring_stories_newest_first_without_the_others(respx_mock, tmp_path):
    mock_search(respx_mock)
    assert hn.find_hiring_stories(cache_dir=tmp_path) == [
        {"id": DEC, "title": "Ask HN: Who is hiring? (December 2026)"},
        {"id": NOV, "title": "Ask HN: Who is hiring? (November 2026)"},
        {"id": OCT, "title": "Ask HN: Who is hiring? (October 2026)"},
    ]


def test_the_search_asks_for_enough_hits_to_reach_back_more_than_a_year(respx_mock, tmp_path):
    route = mock_search(respx_mock)
    hn.find_hiring_stories(cache_dir=tmp_path)
    assert route.calls.last.request.url.params["hitsPerPage"] == "50"


def test_an_older_hiring_story_with_a_bad_id_is_listed_with_no_id(respx_mock, tmp_path):
    mock_search(respx_mock, [SEARCH_HITS[1], hit(0, "Ask HN: Who is hiring? (November 2026)", 1790000200)])
    assert hn.find_hiring_stories(cache_dir=tmp_path) == [
        {"id": DEC, "title": "Ask HN: Who is hiring? (December 2026)"},
        {"id": None, "title": "Ask HN: Who is hiring? (November 2026)"},
    ]


def test_a_newest_hiring_story_with_a_bad_id_is_still_an_error(respx_mock, tmp_path):
    mock_search(respx_mock, [hit(0, "Ask HN: Who is hiring? (December 2026)", 1800000200), SEARCH_HITS[3]])
    with pytest.raises(hn.HNError, match="newest hiring thread has no positive numeric id"):
        hn.find_hiring_stories(cache_dir=tmp_path)


@pytest.mark.parametrize("args, merges", [(["--limit", "2"], False), (["--keep-previous-below", "0"], False), ([], True)])
def test_an_unrelated_older_story_with_a_bad_id_does_not_stop_any_run(respx_mock, tmp_path, monkeypatch, args, merges):
    hits = [SEARCH_HITS[1], SEARCH_HITS[3], hit(0, "Ask HN: Who is hiring? (October 2026)", 1780000200)]  # October is not the month before December
    mock_search(respx_mock, hits)
    mock_thread(respx_mock, DEC, "Ask HN: Who is hiring? (December 2026)", DEC_POSTS)
    mock_thread(respx_mock, NOV, "Ask HN: Who is hiring? (November 2026)", NOV_POSTS)
    result, records = fetch(tmp_path, monkeypatch, *args)
    assert result.exit_code == 0, result.output
    assert len(records) == (7 if merges else (2 if args == ["--limit", "2"] else 3))


def test_a_previous_month_with_a_bad_id_is_an_error_and_writes_no_file(respx_mock, tmp_path, monkeypatch):
    mock_search(respx_mock, [SEARCH_HITS[1], hit(0, "Ask HN: Who is hiring? (November 2026)", 1790000200)])
    mock_thread(respx_mock, DEC, "Ask HN: Who is hiring? (December 2026)", DEC_POSTS)
    result, records = fetch(tmp_path, monkeypatch)
    assert result.exit_code == 1 and records is None
    assert "has no positive numeric id" in result.stderr


def test_two_threads_for_the_previous_month_use_the_newest_and_name_the_other(respx_mock, tmp_path, monkeypatch):
    twin = hit(196, "Ask HN: Who is hiring? (November 2026)", 1789000200)  # an older thread with the same month; its item is not mocked
    mock_search(respx_mock, [SEARCH_HITS[1], SEARCH_HITS[3], twin])
    mock_thread(respx_mock, DEC, "Ask HN: Who is hiring? (December 2026)", DEC_POSTS)
    mock_thread(respx_mock, NOV, "Ask HN: Who is hiring? (November 2026)", NOV_POSTS)
    result, records = fetch(tmp_path, monkeypatch)
    assert result.exit_code == 0, result.output
    assert {r["thread_id"] for r in records} == {DEC, NOV}
    assert "Note: 2 threads are titled for 2026-11: used the newest (199) and ignored 196." in result.stderr


# ---- the previous thread cannot be read ----

@pytest.mark.parametrize("status", [403, 404, 429, 500])
def test_an_error_status_on_the_previous_thread_is_an_error_and_writes_no_file(respx_mock, tmp_path, monkeypatch, status):
    previous = setup(respx_mock)
    previous.mock(return_value=httpx.Response(status))
    result, records = fetch(tmp_path, monkeypatch)
    assert result.exit_code == 1 and records is None


def test_a_previous_thread_that_is_not_json_is_an_error_and_writes_no_file(respx_mock, tmp_path, monkeypatch):
    previous = setup(respx_mock)
    previous.mock(return_value=httpx.Response(200, text="<html>not json</html>"))
    result, records = fetch(tmp_path, monkeypatch)
    assert result.exit_code == 1 and records is None


def test_a_network_error_on_the_previous_thread_is_an_error_and_writes_no_file(respx_mock, tmp_path, monkeypatch):
    previous = setup(respx_mock)
    previous.mock(side_effect=httpx.ConnectError("no route"))
    result, records = fetch(tmp_path, monkeypatch)
    assert result.exit_code == 1 and records is None
    assert "Error:" in result.stderr
