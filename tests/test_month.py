"""Job.month and Job.thread_id: which "Who is hiring?" thread a post is under (issue 107)."""

import importlib.util
import json
from pathlib import Path

import httpx
import pytest
from pydantic import ValidationError
from typer.testing import CliRunner

from conftest import ITEM_RESPONSE, ITEM_URL, SEARCH_RESPONSE, SEARCH_URL, STORY_ID
from hnradar.cli import app
from hnradar.models import Job
from hnradar.parse import thread_month

runner = CliRunner()
ROOT = Path(__file__).resolve().parent.parent


def load_script(name):
    path = ROOT / "site" / "tools" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"{name}_for_month", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def record(**extra):
    base = {"comment_id": 1, "company": "Acme", "raw_text": "Acme | Engineer | Berlin"}
    base.update(extra)
    return base


# ---- the title ----

@pytest.mark.parametrize(
    "title, month",
    [
        ("Ask HN: Who is hiring? (December 2026)", "2026-12"),
        ("Ask HN: Who is hiring? (January 2027)", "2027-01"),  # year boundary
        ("Ask HN: Who is hiring? (november 2026)", "2026-11"),  # case does not matter
        ("Ask HN: Who is hiring? ( May  2026 )", "2026-05"),  # spaces inside the brackets
        ("Ask HN: Who is hiring? (December 2026) [updated]", "2026-12"),  # text after the brackets
    ],
)
def test_the_month_comes_from_the_title(title, month):
    assert thread_month(title) == month


@pytest.mark.parametrize(
    "title",
    [
        "Ask HN: Who is hiring?",  # no month
        "",
        None,
        "Ask HN: Who is hiring? (Dezember 2026)",  # another language
        "Ask HN: Who is hiring? (Decembre 2026)",  # misspelt
        "Ask HN: Who is hiring? (Dec 2026)",  # an abbreviation is not guessed
        "Ask HN: Who is hiring? (December)",  # no year
        "Ask HN: Who is hiring? (December 26)",  # a two-digit year
        "Ask HN: Who is hiring? December 2026",  # no brackets
        "Ask HN: Who is hiring? (December ٢٠٢٦)",  # Arabic-Indic digits are not a year
    ],
)
def test_a_title_without_a_full_english_month_and_year_gives_none(title):
    assert thread_month(title) is None


def test_the_first_bracket_that_names_a_month_wins():
    assert thread_month("Ask HN: Who is hiring? (remote 2026) (March 2026) (April 2026)") == "2026-03"


# ---- the model ----

def test_a_job_file_made_before_the_fields_loads_with_none():
    job = Job.model_validate(record())
    assert job.month is None and job.thread_id is None


def test_valid_values_are_kept():
    job = Job.model_validate(record(month="2026-12", thread_id=50716606))
    assert (job.month, job.thread_id) == ("2026-12", 50716606)


@pytest.mark.parametrize("month", ["2026-13", "2026-00", "26-12", "December", "", "2026-1", "2026-12\n", "2026-12-01", " 2026-12", 202612])
def test_a_bad_month_is_refused_and_names_the_field(month):
    with pytest.raises(ValidationError, match="month"):
        Job.model_validate(record(month=month))


@pytest.mark.parametrize("thread_id", [0, -5, "abc", 1.5])
def test_a_bad_thread_id_is_refused_and_names_the_field(thread_id):
    with pytest.raises(ValidationError, match="thread_id"):
        Job.model_validate(record(thread_id=thread_id))


def test_the_two_fields_are_independent():
    assert Job.model_validate(record(month="2026-12")).thread_id is None
    assert Job.model_validate(record(thread_id=7)).month is None


# ---- fetch-hiring ----

def test_fetch_hiring_stamps_every_job_with_its_month_and_thread(mock_hn, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    out = tmp_path / "jobs.json"
    result = runner.invoke(app, ["fetch-hiring", "--keep-previous-below", "0", "--out", str(out)])
    assert result.exit_code == 0, result.output
    jobs = [Job.model_validate(j) for j in json.loads(out.read_text(encoding="utf-8"))]
    assert len(jobs) == 3
    assert {(j.month, j.thread_id) for j in jobs} == {("2026-11", STORY_ID)}


def test_fetch_hiring_limit_one_still_stamps_the_one_job(mock_hn, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    out = tmp_path / "jobs.json"
    assert runner.invoke(app, ["fetch-hiring", "--limit", "1", "--out", str(out)]).exit_code == 0
    records = json.loads(out.read_text(encoding="utf-8"))
    assert [(r["month"], r["thread_id"]) for r in records] == [("2026-11", STORY_ID)]


def test_fetch_hiring_json_output_carries_the_fields(mock_hn, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["fetch-hiring", "--keep-previous-below", "0", "--json"])
    assert result.exit_code == 0, result.output
    assert all(r["month"] == "2026-11" and r["thread_id"] == STORY_ID for r in json.loads(result.stdout))


def test_a_thread_title_without_a_month_leaves_month_none_and_still_succeeds(respx_mock, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    search = {"hits": [{"objectID": str(STORY_ID), "title": "Ask HN: Who is hiring?", "created_at_i": 1792900000}]}
    respx_mock.get(SEARCH_URL).mock(return_value=httpx.Response(200, json=search))
    respx_mock.get(ITEM_URL).mock(return_value=httpx.Response(200, json=ITEM_RESPONSE))
    out = tmp_path / "jobs.json"
    result = runner.invoke(app, ["fetch-hiring", "--keep-previous-below", "0", "--out", str(out)])
    assert result.exit_code == 0, result.output
    records = json.loads(out.read_text(encoding="utf-8"))
    assert records and all(r["month"] is None and r["thread_id"] == STORY_ID for r in records)


def test_the_search_still_skips_the_who_wants_to_be_hired_thread(mock_hn, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    out = tmp_path / "jobs.json"
    runner.invoke(app, ["fetch-hiring", "--keep-previous-below", "0", "--out", str(out)])
    assert {r["thread_id"] for r in json.loads(out.read_text(encoding="utf-8"))} == {STORY_ID}  # 99, not the newer 100


@pytest.mark.parametrize("status", [403, 404, 429])
def test_an_upstream_error_status_writes_no_file(respx_mock, tmp_path, monkeypatch, status):
    monkeypatch.chdir(tmp_path)
    respx_mock.get(SEARCH_URL).mock(return_value=httpx.Response(200, json=SEARCH_RESPONSE))
    respx_mock.get(ITEM_URL).mock(return_value=httpx.Response(status))
    out = tmp_path / "jobs.json"
    result = runner.invoke(app, ["fetch-hiring", "--keep-previous-below", "0", "--out", str(out)])
    assert result.exit_code == 1
    assert not out.exists()


# ---- the readers of the jobs file ----

def test_the_site_builders_accept_a_file_that_has_the_fields(tmp_path):
    path = tmp_path / "jobs.json"
    path.write_text(json.dumps([record(comment_id=1, month="2026-12", thread_id=9), record(comment_id=2, month="2026-11", thread_id=8)]), encoding="utf-8")
    careers = load_script("build_careers_index")
    showhn = load_script("build_showhn_data")
    signals = load_script("build_signals_data")
    for load in (careers.load_jobs, showhn.load_jobs, signals.load_jobs):
        assert [j.comment_id for j in load(path)] == [1, 2]


def test_the_cli_readers_accept_a_file_that_has_the_fields(tmp_path):
    from hnradar.cli import _load_jobs

    path = tmp_path / "jobs.json"
    path.write_text(json.dumps([record(month="2026-12", thread_id=9)]), encoding="utf-8")
    assert [(j.month, j.thread_id) for j in _load_jobs(path)] == [("2026-12", 9)]


# ---- limits, bad ids and bad responses ----

@pytest.mark.parametrize("limit, expected", [(0, 0), (1, 1), (3, 3), (99, 3)])  # the mocked thread has 3 jobs: empty, below, exactly at, over
def test_every_job_that_is_kept_is_stamped_at_any_limit(mock_hn, tmp_path, monkeypatch, limit, expected):
    monkeypatch.chdir(tmp_path)
    out = tmp_path / "jobs.json"
    assert runner.invoke(app, ["fetch-hiring", "--limit", str(limit), "--out", str(out)]).exit_code == 0
    records = json.loads(out.read_text(encoding="utf-8"))
    assert len(records) == expected
    assert all(r["month"] == "2026-11" and r["thread_id"] == STORY_ID for r in records)


@pytest.mark.parametrize("story_id", ["0", "00", "-3", "abc", "", "\u0662"])
def test_a_newest_thread_without_a_positive_numeric_id_is_an_error_and_writes_no_file(respx_mock, tmp_path, monkeypatch, story_id):
    monkeypatch.chdir(tmp_path)
    search = {"hits": [{"objectID": story_id, "title": "Ask HN: Who is hiring? (November 2026)", "created_at_i": 1792900000}]}
    respx_mock.get(SEARCH_URL).mock(return_value=httpx.Response(200, json=search))
    out = tmp_path / "jobs.json"
    result = runner.invoke(app, ["fetch-hiring", "--keep-previous-below", "0", "--out", str(out)])
    assert result.exit_code == 1
    assert "no positive numeric id" in result.output
    assert not out.exists()


def test_a_thread_response_that_is_not_json_is_an_error_and_writes_no_file(respx_mock, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    respx_mock.get(SEARCH_URL).mock(return_value=httpx.Response(200, json=SEARCH_RESPONSE))
    respx_mock.get(ITEM_URL).mock(return_value=httpx.Response(200, text="<html>not json</html>"))
    out = tmp_path / "jobs.json"
    result = runner.invoke(app, ["fetch-hiring", "--keep-previous-below", "0", "--out", str(out)])
    assert result.exit_code == 1
    assert not out.exists()


# ---- the committed file ----

def test_every_record_in_the_committed_jobs_file_has_its_month_and_thread_and_a_thread_has_one_month():
    records = json.loads((ROOT / "data" / "jobs.json").read_text(encoding="utf-8"))
    jobs = [Job.model_validate(r) for r in records]  # month and thread_id are validated here
    assert jobs and all(j.month is not None and j.thread_id is not None for j in jobs), "run fetch-hiring: a record has no month or thread_id"
    months_by_thread = {}
    for j in jobs:
        months_by_thread.setdefault(j.thread_id, set()).add(j.month)
    assert all(len(months) == 1 for months in months_by_thread.values()), months_by_thread
