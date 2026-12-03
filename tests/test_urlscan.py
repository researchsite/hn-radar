"""The urlscan.io link check (issue 27). No network: respx answers every request, and any request to another host would fail the test."""

import json
import os
import time

import httpx
import pytest

from hnradar.models import Job, LinkCheck
from hnradar.sources import urlscan

SUBMIT = "https://urlscan.io/api/v1/scan/"
UUID = "01a235e3-2bf9-76ae-a954-322d52a91771"
RESULT = f"https://urlscan.io/api/v1/result/{UUID}/"
REPORT = f"https://urlscan.io/result/{UUID}/"
KEY = "test-key-123-never-printed"
NO_WAIT = {"first_wait": 0, "poll_interval": 0, "max_polls": 3, "sleep": lambda seconds: None}


@pytest.fixture(autouse=True)
def key(monkeypatch):
    monkeypatch.setenv("URLSCAN_API_KEY", KEY)


def verdicts(*, malicious=False, score=0, categories=(), has=True, engines_malicious=False, engines_total=0, engines_bad=0, page_url="https://acme.example/"):
    """The shape of a real result (the scan of an ordinary startup homepage, 2026-12-02)."""
    return {
        "verdicts": {
            "overall": {"score": score, "categories": list(categories), "brands": [], "tags": [], "malicious": malicious, "hasVerdicts": has},
            "urlscan": {"score": 0, "categories": [], "malicious": False, "hasVerdicts": False},
            "engines": {"score": 83 if engines_malicious else 0, "malicious": engines_malicious, "enginesTotal": engines_total, "maliciousTotal": engines_bad,
                        "benignTotal": 0, "maliciousVerdicts": [], "benignVerdicts": [], "hasVerdicts": True, "tags": ["urlscan-ml"]},
            "community": {"score": 0, "malicious": False, "votesTotal": 0, "hasVerdicts": False},
        },
        "page": {"url": page_url, "domain": "acme.example"},
        "task": {"reportURL": REPORT},
    }


def scan_ok(respx_mock, result=None, *, pending=0):
    submit = respx_mock.post(SUBMIT).mock(return_value=httpx.Response(200, json={"message": "Submission successful", "uuid": UUID, "visibility": "unlisted"}))
    polls = {"seen": 0}

    def answer(request):  # "not ready" the first `pending` times, the result every time after
        polls["seen"] += 1
        return httpx.Response(404, json={"message": "not ready"}) if polls["seen"] <= pending else httpx.Response(200, json=result or verdicts())

    poll = respx_mock.get(RESULT).mock(side_effect=answer)
    return submit, poll


# ---- the status comes from verdicts.overall ----


@pytest.mark.parametrize(
    "result, status",
    [
        (verdicts(malicious=True, score=100, categories=["phishing"]), "malicious"),
        (verdicts(score=40), "suspicious"),
        (verdicts(categories=["phishing"]), "suspicious"),
        (verdicts(engines_total=5, engines_bad=2), "suspicious"),
        (verdicts(), "clean"),
        (verdicts(score=-10), "clean"),
    ],
)
def test_the_status_is_read_from_the_overall_verdict(result, status):
    assert urlscan.verdict_status(result)[0] == status


def test_a_machine_learning_only_flag_is_not_a_finding():
    """A real ordinary homepage came back with engines.malicious true (score 83) from one urlscan-ml tag, no engine behind it, and overall clean."""
    assert urlscan.verdict_status(verdicts(engines_malicious=True, engines_total=0, engines_bad=0)) == ("clean", None)


def test_no_verdict_is_unknown_with_a_reason():
    status, reason = urlscan.verdict_status(verdicts(has=False))
    assert status == "unknown"
    assert "no verdict" in reason


@pytest.mark.parametrize("body", [{}, {"verdicts": None}, {"verdicts": {}}, {"verdicts": {"overall": "x"}}, {"verdicts": {"overall": {"malicious": "yes", "score": 1, "hasVerdicts": True}}}, []])
def test_a_result_of_the_wrong_shape_fails_loudly(body):
    with pytest.raises(urlscan.UrlscanError, match="verdict"):
        urlscan.verdict_status(body)


# ---- the link that is sent ----


@pytest.mark.parametrize(
    "link, sent",
    [
        ("https://Acme.Example/jobs/1?utm_source=hn&ref=x#apply", "https://acme.example/jobs/1"),
        ("http://acme.example", "http://acme.example/"),
        ("https://acme.example/a%20b/", "https://acme.example/a%20b/"),
    ],
)
def test_the_query_and_fragment_are_dropped_and_the_host_is_lowercased(link, sent):
    assert urlscan.normalize_link(link) == sent


@pytest.mark.parametrize(
    "link, sent",
    [
        ("https://acme.example/careers?gh_jid=4001&utm_source=hn", "https://acme.example/careers?gh_jid=4001"),
        ("https://acme.example/jobs?id=42&token=SECRETSECRET", "https://acme.example/jobs?id=42"),
        ("https://acme.example/jobs?job_id=7&GH_JID=3", "https://acme.example/jobs?gh_jid=3&job_id=7"),
        ("https://acme.example/jobs?id=", "https://acme.example/jobs"),
        ("https://acme.example/jobs?id=1&id=2", "https://acme.example/jobs?id=1"),
        ("https://acme.example/jobs?utm_id=12345&session=99&token=1234567&user=42&fbclid=8", "https://acme.example/jobs"),  # a number under another name is not a job id
        ("https://acme.example/jobs?id=" + "1" * 12, "https://acme.example/jobs?id=" + "1" * 12),
        ("https://acme.example/jobs?id=" + "1" * 13, "https://acme.example/jobs"),
        ("https://acme.example/jobs?ashby_jid=3FA85F64-5717-4562-B3FC-2C963F66AFA6", "https://acme.example/jobs?ashby_jid=3FA85F64-5717-4562-B3FC-2C963F66AFA6"),
        ("https://acme.example/jobs?req=R-12345", "https://acme.example/jobs?req=R-12345"),
        ("https://acme.example/jobs?req=JR12345", "https://acme.example/jobs?req=JR12345"),
        ("https://acme.example/jobs?req=REQ_123", "https://acme.example/jobs?req=REQ_123"),
        ("https://acme.example/jobs?req=ABCDE-123", "https://acme.example/jobs"),
        ("https://acme.example/jobs?id=abc", "https://acme.example/jobs"),
        ("https://acme.example/jobs?id=SECRETSECRETSECRET1234", "https://acme.example/jobs"),
        ("https://acme.example/jobs?job=eyJhbGciOiJIUzI1NiJ9", "https://acme.example/jobs"),
        ("https://acme.example/jobs?id=3FA85F64-5717-4562-B3FC", "https://acme.example/jobs"),
        ("https://acme.example/jobs?id=a%20b", "https://acme.example/jobs"),
        ("https://acme.example/jobs?utm_source=hn&ref=x&fbclid=y&source=z", "https://acme.example/jobs"),
    ],
)
def test_only_a_query_parameter_that_names_the_job_is_kept(link, sent):
    """The query of a career page can pick the job (?gh_jid=4001), so two jobs must not share one verdict. A parameter is kept only when its name is a
    job-id name AND its value looks like a job id (a number, a short code like R-12345, a UUID): a token has none of those shapes. Anything else is
    tracking, or can be a token that must not go to a third party."""
    assert urlscan.normalize_link(link) == sent


@pytest.mark.parametrize("link", ["", "ftp://acme.example/x", "javascript:alert(1)", "https://", "https://user:pw@acme.example/", "not a url", "mailto:a@b.example"])
def test_a_link_that_cannot_be_sent_is_refused(link):
    with pytest.raises(urlscan.UrlscanError, match="link"):
        urlscan.normalize_link(link)


# ---- one check ----


def test_a_clean_page_is_checked_and_reported(respx_mock, tmp_path):
    submit, poll = scan_ok(respx_mock)
    check = urlscan.check_link("https://acme.example/jobs/1?utm_source=hn", cache_dir=tmp_path, **NO_WAIT)
    assert check.status == "clean"
    assert check.source == "urlscan"
    assert check.report_url == REPORT
    assert check.reason is None
    assert check.link == "https://acme.example/jobs/1"  # the link that was checked: no query
    assert check.checked_at.endswith("+00:00") or check.checked_at.endswith("Z")
    body = json.loads(submit.calls.last.request.content)
    assert body == {"url": "https://acme.example/jobs/1", "visibility": "unlisted"}  # the query is not sent; the scan is unlisted
    assert submit.calls.last.request.headers["api-key"] == KEY


def test_a_malicious_verdict_gets_the_report_link(respx_mock, tmp_path):
    scan_ok(respx_mock, verdicts(malicious=True, score=100, categories=["phishing"]))
    check = urlscan.check_link("https://bad.example/", cache_dir=tmp_path, **NO_WAIT)
    assert (check.status, check.report_url) == ("malicious", REPORT)


def test_a_result_that_is_not_ready_is_polled_until_it_is(respx_mock, tmp_path):
    _, poll = scan_ok(respx_mock, pending=2)
    assert urlscan.check_link("https://acme.example/", cache_dir=tmp_path, **NO_WAIT).status == "clean"
    assert poll.call_count == 3


def test_a_result_that_never_comes_fails_loudly(respx_mock, tmp_path):
    respx_mock.post(SUBMIT).mock(return_value=httpx.Response(200, json={"uuid": UUID}))
    respx_mock.get(RESULT).mock(return_value=httpx.Response(404, json={}))
    with pytest.raises(urlscan.UrlscanError, match="no result"):
        urlscan.check_link("https://acme.example/", cache_dir=tmp_path, **NO_WAIT)
    assert list(tmp_path.iterdir()) == []


def test_only_the_api_host_is_requested(respx_mock, tmp_path):
    """Rule 4: no link from a post is fetched by our code; the scanner (urlscan) visits it."""
    scan_ok(respx_mock, pending=1)
    urlscan.check_link("https://acme.example/jobs/1", cache_dir=tmp_path, **NO_WAIT)
    assert {call.request.url.host for call in respx_mock.calls} == {"urlscan.io"}


@pytest.mark.parametrize("host", ["bit.ly", "t.co", "lnkd.in", "tinyurl.com", "youtu.be", "goo.gl", "grnh.se"])
def test_a_shortener_is_sent_like_any_link_and_only_urlscan_is_requested(respx_mock, tmp_path, host):
    """Issue 130: urlscan's scanner follows the redirect, our code never does (AGENTS.md rule 4): the only host ever requested is urlscan.io."""
    submit, _ = scan_ok(respx_mock, verdicts(page_url="https://job-boards.greenhouse.io/acme/jobs/1"))
    check = urlscan.check_link(f"https://{host}/abc?utm_source=hn", cache_dir=tmp_path, **NO_WAIT)
    assert (check.status, check.report_url, check.reason) == ("clean", REPORT, None)
    assert check.link == f"https://{host}/abc"   # the submitted, normalized link: the match with the job's own link is unchanged
    assert json.loads(submit.calls[0].request.content) == {"url": f"https://{host}/abc", "visibility": "unlisted"}
    assert {call.request.url.host for call in respx_mock.calls} == {"urlscan.io"}


def test_a_missing_key_says_so_and_sends_nothing(respx_mock, tmp_path, monkeypatch):
    monkeypatch.delenv("URLSCAN_API_KEY")
    with pytest.raises(urlscan.MissingKeyError, match="URLSCAN_API_KEY"):
        urlscan.check_link("https://acme.example/", cache_dir=tmp_path, **NO_WAIT)
    assert not respx_mock.calls


def test_an_empty_key_counts_as_missing(respx_mock, tmp_path, monkeypatch):
    monkeypatch.setenv("URLSCAN_API_KEY", "   ")
    with pytest.raises(urlscan.MissingKeyError):
        urlscan.check_link("https://acme.example/", cache_dir=tmp_path, **NO_WAIT)


# ---- failures are loud and never cached as clean ----


def test_the_rate_limit_fails_loudly_with_the_wait(respx_mock, tmp_path):
    respx_mock.post(SUBMIT).mock(return_value=httpx.Response(429, headers={"x-rate-limit-reset-after": "37"}, json={"message": "rate limit"}))
    with pytest.raises(urlscan.RateLimitError, match="37"):
        urlscan.check_link("https://acme.example/", cache_dir=tmp_path, **NO_WAIT)
    assert list(tmp_path.iterdir()) == []


def test_the_rate_limit_without_a_wait_header_still_fails_loudly(respx_mock, tmp_path):
    respx_mock.post(SUBMIT).mock(return_value=httpx.Response(429, json={}))
    with pytest.raises(urlscan.RateLimitError, match="rate limit"):
        urlscan.check_link("https://acme.example/", cache_dir=tmp_path, **NO_WAIT)


@pytest.mark.parametrize("status", [401, 403])
def test_a_rejected_key_fails_loudly_and_never_shows_the_key(respx_mock, tmp_path, status):
    respx_mock.post(SUBMIT).mock(return_value=httpx.Response(status, json={"message": "bad key"}))
    with pytest.raises(urlscan.UrlscanError, match="rejected") as caught:
        urlscan.check_link("https://acme.example/", cache_dir=tmp_path, **NO_WAIT)
    assert KEY not in str(caught.value)
    assert list(tmp_path.iterdir()) == []


def test_a_timeout_fails_loudly(respx_mock, tmp_path):
    respx_mock.post(SUBMIT).mock(side_effect=httpx.ReadTimeout("slow"))
    with pytest.raises(urlscan.UrlscanError, match="timed out"):
        urlscan.check_link("https://acme.example/", cache_dir=tmp_path, **NO_WAIT)
    assert list(tmp_path.iterdir()) == []


def test_a_timeout_while_polling_fails_loudly(respx_mock, tmp_path):
    respx_mock.post(SUBMIT).mock(return_value=httpx.Response(200, json={"uuid": UUID}))
    respx_mock.get(RESULT).mock(side_effect=httpx.ReadTimeout("slow"))
    with pytest.raises(urlscan.UrlscanError, match="timed out"):
        urlscan.check_link("https://acme.example/", cache_dir=tmp_path, **NO_WAIT)


@pytest.mark.parametrize("content", [b"not json", b"[]", b'{"nothing": 1}', b'{"uuid": 5}', b'{"uuid": "../../x"}'])
def test_a_submission_answer_of_the_wrong_shape_fails_loudly(respx_mock, tmp_path, content):
    respx_mock.post(SUBMIT).mock(return_value=httpx.Response(200, content=content))
    with pytest.raises(urlscan.UrlscanError):
        urlscan.check_link("https://acme.example/", cache_dir=tmp_path, **NO_WAIT)
    assert list(tmp_path.iterdir()) == []


def test_a_result_that_is_not_json_fails_loudly(respx_mock, tmp_path):
    respx_mock.post(SUBMIT).mock(return_value=httpx.Response(200, json={"uuid": UUID}))
    respx_mock.get(RESULT).mock(return_value=httpx.Response(200, content=b"<html>"))
    with pytest.raises(urlscan.UrlscanError, match="JSON"):
        urlscan.check_link("https://acme.example/", cache_dir=tmp_path, **NO_WAIT)
    assert list(tmp_path.iterdir()) == []


def test_a_server_error_fails_loudly(respx_mock, tmp_path):
    respx_mock.post(SUBMIT).mock(return_value=httpx.Response(503, text="down"))
    with pytest.raises(urlscan.UrlscanError, match="503"):
        urlscan.check_link("https://acme.example/", cache_dir=tmp_path, **NO_WAIT)


def test_a_link_that_urlscan_refuses_is_unknown_with_its_reason_and_not_cached(respx_mock, tmp_path):
    respx_mock.post(SUBMIT).mock(return_value=httpx.Response(400, json={"message": "DNS Error - Could not resolve domain", "status": 400}))
    check = urlscan.check_link("https://gone.example/", cache_dir=tmp_path, **NO_WAIT)
    assert check.status == "unknown"
    assert "DNS Error" in check.reason
    assert list(tmp_path.iterdir()) == []


# ---- the cache: per link, with a time limit ----


def test_the_second_check_of_a_link_makes_no_request(respx_mock, tmp_path):
    submit, _ = scan_ok(respx_mock)
    first = urlscan.check_link("https://acme.example/jobs/1", cache_dir=tmp_path, **NO_WAIT)
    second = urlscan.check_link("https://acme.example/jobs/1", cache_dir=tmp_path, **NO_WAIT)
    assert second == first
    assert submit.call_count == 1


def test_two_links_that_differ_only_by_their_query_share_one_entry(respx_mock, tmp_path):
    submit, _ = scan_ok(respx_mock)
    urlscan.check_link("https://acme.example/jobs/1?utm_source=hn", cache_dir=tmp_path, **NO_WAIT)
    urlscan.check_link("https://acme.example/jobs/1?ref=other#x", cache_dir=tmp_path, **NO_WAIT)
    assert submit.call_count == 1


def test_two_links_that_differ_by_a_job_id_are_two_entries(respx_mock, tmp_path):
    submit, _ = scan_ok(respx_mock)
    urlscan.check_link("https://acme.example/careers?gh_jid=1", cache_dir=tmp_path, **NO_WAIT)
    urlscan.check_link("https://acme.example/careers?gh_jid=2", cache_dir=tmp_path, **NO_WAIT)
    assert submit.call_count == 2
    assert json.loads(submit.calls.last.request.content)["url"] == "https://acme.example/careers?gh_jid=2"


def test_two_writers_of_the_same_entry_use_different_temp_files_and_leave_a_valid_entry(tmp_path, monkeypatch):
    """A second writer starts while the first has written its temp file and not yet renamed it."""
    entry = urlscan._cache_file(tmp_path, "https://acme.example/")
    first = LinkCheck(status="clean", source="urlscan", checked_at="2026-12-02T08:00:00+00:00", link="https://acme.example/")
    second = LinkCheck(status="suspicious", source="urlscan", checked_at="2026-12-02T09:00:00+00:00", link="https://acme.example/")
    sources, nested, real_replace = [], [], os.replace

    def replace(src, dst):
        sources.append(src)
        if not nested:
            nested.append(True)
            urlscan._write_cache(entry, second)
        real_replace(src, dst)

    monkeypatch.setattr(urlscan.os, "replace", replace)
    urlscan._write_cache(entry, first)
    assert len(set(sources)) == 2
    assert LinkCheck.model_validate_json(entry.read_text(encoding="utf-8")) in (first, second)
    assert [p.name for p in tmp_path.iterdir()] == [entry.name]  # no temp file is left behind


def test_a_different_path_is_a_different_entry(respx_mock, tmp_path):
    submit, _ = scan_ok(respx_mock)
    urlscan.check_link("https://acme.example/jobs/1", cache_dir=tmp_path, **NO_WAIT)
    urlscan.check_link("https://acme.example/jobs/2", cache_dir=tmp_path, **NO_WAIT)
    assert submit.call_count == 2


def test_an_entry_older_than_the_limit_is_checked_again(respx_mock, tmp_path):
    submit, _ = scan_ok(respx_mock)
    urlscan.check_link("https://acme.example/", cache_dir=tmp_path, **NO_WAIT)
    (entry,) = list(tmp_path.iterdir())
    old = time.time() - urlscan.LINK_TTL - 60
    os.utime(entry, (old, old))
    urlscan.check_link("https://acme.example/", cache_dir=tmp_path, **NO_WAIT)
    assert submit.call_count == 2


def test_an_entry_just_inside_the_limit_is_kept(respx_mock, tmp_path):
    submit, _ = scan_ok(respx_mock)
    urlscan.check_link("https://acme.example/", cache_dir=tmp_path, **NO_WAIT)
    (entry,) = list(tmp_path.iterdir())
    recent = time.time() - urlscan.LINK_TTL + 3600
    os.utime(entry, (recent, recent))
    urlscan.check_link("https://acme.example/", cache_dir=tmp_path, **NO_WAIT)
    assert submit.call_count == 1


def test_no_cache_checks_again_and_refreshes_the_entry(respx_mock, tmp_path):
    submit, _ = scan_ok(respx_mock)
    urlscan.check_link("https://acme.example/", cache_dir=tmp_path, **NO_WAIT)
    urlscan.check_link("https://acme.example/", cache_dir=tmp_path, use_cache=False, **NO_WAIT)
    assert submit.call_count == 2
    urlscan.check_link("https://acme.example/", cache_dir=tmp_path, **NO_WAIT)
    assert submit.call_count == 2


@pytest.mark.parametrize("junk", ["not json", "[]", '{"status": "clean"}', '{"status": "clean", "source": "urlscan", "checked_at": "2026-12-02T08:00:00+00:00"}', '{"status": "fine", "source": "urlscan", "checked_at": "x"}'])
def test_a_cache_entry_of_the_wrong_shape_is_a_miss_not_a_crash(respx_mock, tmp_path, junk):
    submit, _ = scan_ok(respx_mock)
    urlscan.check_link("https://acme.example/", cache_dir=tmp_path, **NO_WAIT)
    (entry,) = list(tmp_path.iterdir())
    entry.write_text(junk, encoding="utf-8")
    assert urlscan.check_link("https://acme.example/", cache_dir=tmp_path, **NO_WAIT).status == "clean"
    assert submit.call_count == 2


def test_a_failure_is_not_remembered_as_clean(respx_mock, tmp_path):
    respx_mock.post(SUBMIT).mock(side_effect=[httpx.Response(429, json={}), httpx.Response(200, json={"uuid": UUID})])
    respx_mock.get(RESULT).mock(return_value=httpx.Response(200, json=verdicts(malicious=True, score=90)))
    with pytest.raises(urlscan.RateLimitError):
        urlscan.check_link("https://bad.example/", cache_dir=tmp_path, **NO_WAIT)
    assert urlscan.check_link("https://bad.example/", cache_dir=tmp_path, **NO_WAIT).status == "malicious"


def test_the_key_is_never_written_to_the_cache(respx_mock, tmp_path):
    scan_ok(respx_mock)
    urlscan.check_link("https://acme.example/", cache_dir=tmp_path, **NO_WAIT)
    for entry in tmp_path.iterdir():
        assert KEY not in entry.read_text(encoding="utf-8")


# ---- the model ----


def test_a_job_without_a_link_check_still_loads_and_dumps_none():
    job = Job.model_validate({"comment_id": 1, "company": "Acme", "raw_text": "Acme"})
    assert job.link_check is None


def test_a_link_check_round_trips_through_a_job():
    check = LinkCheck(status="clean", source="urlscan", checked_at="2026-12-02T08:00:00+00:00", link="https://acme.example/", report_url=REPORT)
    job = Job.model_validate(Job(comment_id=1, company="Acme", raw_text="Acme", link_check=check).model_dump())
    assert job.link_check == check


@pytest.mark.parametrize("status", ["safe", "ok", "", "CLEAN"])
def test_a_status_other_than_the_four_is_refused(status):
    with pytest.raises(ValueError):
        LinkCheck(status=status, source="urlscan", checked_at="2026-12-02T08:00:00+00:00", link="https://acme.example/")


def test_a_report_link_must_be_a_urlscan_result_page():
    with pytest.raises(ValueError):
        LinkCheck(status="clean", source="urlscan", checked_at="2026-12-02T08:00:00+00:00", link="https://acme.example/", report_url="https://evil.example/result/1/")


# ---- the quota (issue 131) ----

QUOTAS = "https://urlscan.io/api/v1/quotas"


def real_quota(**unlisted):
    """The shape of a real answer: other actions next to `unlisted`, each window with percent and used, the day with a reset."""
    windows = {
        "day": {"limit": 1000, "percent": 0, "remaining": 1000, "used": 0, "reset": "2026-12-03T00:00:00.000Z"},
        "hour": {"limit": 100, "percent": 0, "remaining": 100, "used": 0},
        "minute": {"limit": 60, "percent": 0, "remaining": 60, "used": 0},
    }
    windows.update(unlisted)
    return {"scope": "user", "limits": {"search": {"day": {"limit": 1000, "remaining": 998}}, "unlisted": windows}}


def test_the_quota_of_the_unlisted_scans_is_read(respx_mock):
    route = respx_mock.get(QUOTAS).mock(return_value=httpx.Response(200, json=real_quota(hour={"limit": 100, "remaining": 37})))
    assert urlscan.fetch_quota() == {"minute": (60, 60), "hour": (100, 37), "day": (1000, 1000)}
    assert route.calls.last.request.headers["api-key"] == KEY
    assert {call.request.url.host for call in respx_mock.calls} == {"urlscan.io"}


def test_a_window_that_is_missing_is_left_out_and_one_with_a_limit_of_zero_is_kept(respx_mock):
    body = real_quota(minute={"limit": 0, "remaining": 0})
    del body["limits"]["unlisted"]["hour"]
    respx_mock.get(QUOTAS).mock(return_value=httpx.Response(200, json=body))
    assert urlscan.fetch_quota() == {"minute": (0, 0), "day": (1000, 1000)}


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"limits": None},
        {"limits": {}},
        {"limits": {"search": {}}},
        {"limits": {"unlisted": {}}},
        {"limits": {"unlisted": "x"}},
        [],
        real_quota(hour={"limit": "100", "remaining": 5}),
        real_quota(hour={"limit": 100, "remaining": "5"}),
        real_quota(hour={"limit": True, "remaining": 1}),
        real_quota(hour={"limit": 100, "remaining": -1}),
        real_quota(hour={"limit": -5, "remaining": 0}),
        real_quota(hour={"limit": 100, "remaining": 101}),
        real_quota(hour={"limit": 100.5, "remaining": 5}),
        real_quota(hour={"limit": 100}),
        real_quota(hour=None),
    ],
)
def test_a_quota_answer_of_the_wrong_shape_is_an_error(respx_mock, body):
    respx_mock.get(QUOTAS).mock(return_value=httpx.Response(200, json=body))
    with pytest.raises(urlscan.UrlscanError, match="quota"):
        urlscan.fetch_quota()


def test_a_quota_answer_that_is_not_json_is_an_error(respx_mock):
    respx_mock.get(QUOTAS).mock(return_value=httpx.Response(200, content=b"<html>"))
    with pytest.raises(urlscan.UrlscanError, match="JSON"):
        urlscan.fetch_quota()


@pytest.mark.parametrize("status, error", [(401, urlscan.KeyRejectedError), (403, urlscan.KeyRejectedError), (429, urlscan.RateLimitError), (503, urlscan.UrlscanError)])
def test_a_quota_request_that_fails_is_an_error(respx_mock, status, error):
    respx_mock.get(QUOTAS).mock(return_value=httpx.Response(status, json={}))
    with pytest.raises(error):
        urlscan.fetch_quota()


def test_a_quota_request_that_times_out_is_an_error(respx_mock):
    respx_mock.get(QUOTAS).mock(side_effect=httpx.ReadTimeout("slow"))
    with pytest.raises(urlscan.UrlscanError, match="timed out"):
        urlscan.fetch_quota()


def test_the_quota_needs_the_key_and_sends_nothing_without_it(respx_mock, monkeypatch):
    monkeypatch.delenv("URLSCAN_API_KEY")
    with pytest.raises(urlscan.MissingKeyError):
        urlscan.fetch_quota()
    assert not respx_mock.calls


# ---- the gate is called before a submission, and only then ----


def test_before_submit_is_called_once_and_before_the_scan_is_sent(respx_mock, tmp_path):
    events = []
    respx_mock.post(SUBMIT).mock(side_effect=lambda request: (events.append("post"), httpx.Response(200, json={"uuid": UUID}))[1])
    respx_mock.get(RESULT).mock(return_value=httpx.Response(200, json=verdicts()))
    urlscan.check_link("https://acme.example/", cache_dir=tmp_path, before_submit=lambda: events.append("before"), **NO_WAIT)
    assert events == ["before", "post"]


def test_before_submit_is_not_called_for_a_cache_hit_and_is_called_for_a_shortener(respx_mock, tmp_path):
    scan_ok(respx_mock)
    urlscan.check_link("https://acme.example/", cache_dir=tmp_path, **NO_WAIT)
    calls = []
    urlscan.check_link("https://acme.example/", cache_dir=tmp_path, before_submit=lambda: calls.append(1), **NO_WAIT)
    assert calls == []
    scan_ok(respx_mock)
    urlscan.check_link("https://bit.ly/abc", cache_dir=tmp_path, before_submit=lambda: calls.append(1), **NO_WAIT)
    assert calls == [1]   # a shortener is a scan like any other, so the quota gate sees it


def test_a_before_submit_that_raises_sends_nothing_and_caches_nothing(respx_mock, tmp_path):
    submit, _ = scan_ok(respx_mock)

    def refuse():
        raise urlscan.Cancelled("cancelled")

    with pytest.raises(urlscan.Cancelled):
        urlscan.check_link("https://acme.example/", cache_dir=tmp_path, before_submit=refuse, **NO_WAIT)
    assert submit.call_count == 0 and list(tmp_path.iterdir()) == []


# ---- what a 429 says about the wait ----


@pytest.mark.parametrize("header, wait", [({"x-rate-limit-reset-after": "37"}, 37), ({"x-rate-limit-reset-after": "0"}, 0), ({}, None), ({"x-rate-limit-reset-after": "soon"}, None)])
def test_a_429_carries_the_seconds_urlscan_asked_for(respx_mock, tmp_path, header, wait):
    respx_mock.post(SUBMIT).mock(return_value=httpx.Response(429, headers=header, json={}))
    with pytest.raises(urlscan.RateLimitError) as caught:
        urlscan.check_link("https://acme.example/", cache_dir=tmp_path, **NO_WAIT)
    assert caught.value.wait == wait


# ---- a 429 on the result request: the scan is kept and can be asked for again (issue 131 review) ----


def poll_429(respx_mock, answers):
    submit = respx_mock.post(SUBMIT).mock(return_value=httpx.Response(200, json={"uuid": UUID}))
    poll = respx_mock.get(RESULT).mock(side_effect=answers)
    return submit, poll


@pytest.mark.parametrize(
    "header, wait",
    [({"x-rate-limit-reset-after": "7"}, 7), ({"x-rate-limit-reset-after": "0"}, 0), ({"x-rate-limit-reset-after": "2400"}, 2400), ({}, None), ({"x-rate-limit-reset-after": "soon"}, None)],
)
def test_a_429_on_a_result_raises_with_the_scan_id_and_the_whole_wait_urlscan_gave(respx_mock, tmp_path, header, wait):
    """No sleeping and no cap inside the check: a wait of 40 minutes is a wait of 40 minutes, and the caller (the quota gate) decides what to do with it."""
    submit, _ = poll_429(respx_mock, [httpx.Response(429, headers=header, json={})])
    naps = []
    with pytest.raises(urlscan.ResultRateLimitError) as caught:
        urlscan.check_link("https://acme.example/", cache_dir=tmp_path, **{**NO_WAIT, "sleep": naps.append})
    assert isinstance(caught.value, urlscan.RateLimitError)  # so a run that keeps getting it stops like for any rate limit
    assert (caught.value.uuid, caught.value.wait) == (UUID, wait)
    assert submit.call_count == 1 and list(tmp_path.iterdir()) == []
    assert naps == [0]  # only the first wait


def test_a_scan_can_be_resumed_by_its_id_without_being_submitted_again(respx_mock, tmp_path):
    submit = respx_mock.post(SUBMIT).mock(return_value=httpx.Response(200, json={"uuid": UUID}))
    respx_mock.get(RESULT).mock(return_value=httpx.Response(200, json=verdicts()))
    gate_calls = []
    check = urlscan.check_link("https://acme.example/jobs/1?utm_source=hn", cache_dir=tmp_path, resume=UUID, before_submit=lambda: gate_calls.append(1), **NO_WAIT)
    assert (check.status, check.report_url, check.link) == ("clean", REPORT, "https://acme.example/jobs/1")
    assert submit.call_count == 0 and gate_calls == []  # nothing is sent, so the quota gate is not asked either


def test_a_resumed_check_is_cached_like_any_other(respx_mock, tmp_path):
    submit = respx_mock.post(SUBMIT).mock(return_value=httpx.Response(200, json={"uuid": UUID}))
    respx_mock.get(RESULT).mock(return_value=httpx.Response(200, json=verdicts()))
    urlscan.check_link("https://acme.example/", cache_dir=tmp_path, resume=UUID, **NO_WAIT)
    urlscan.check_link("https://acme.example/", cache_dir=tmp_path, **NO_WAIT)
    assert submit.call_count == 0 and len(list(tmp_path.iterdir())) == 1


@pytest.mark.parametrize("bad", ["", "../../x", "not-a-scan-id", 5, "01A235E3-2BF9-76AE-A954-322D52A91771"])
def test_a_scan_id_that_is_not_one_is_refused_before_anything_is_sent(respx_mock, tmp_path, bad):
    with pytest.raises(urlscan.UrlscanError, match="scan id"):
        urlscan.check_link("https://acme.example/", cache_dir=tmp_path, resume=bad, **NO_WAIT)
    assert not respx_mock.calls


def test_a_resumed_scan_that_is_still_not_ready_is_polled_and_one_that_never_is_no_result(respx_mock, tmp_path):
    respx_mock.get(RESULT).mock(return_value=httpx.Response(404, json={}))
    with pytest.raises(urlscan.UrlscanError, match="no result"):
        urlscan.check_link("https://acme.example/", cache_dir=tmp_path, resume=UUID, **NO_WAIT)


# ---- a scan urlscan removed (HTTP 410) is an answer, not a failure (issue 134) ----

REMOVED = "urlscan.io removed this scan (HTTP 410)"
REFUSED_410 = "urlscan.io would not scan this link (HTTP 410)"


def test_a_result_that_urlscan_removed_is_unknown_with_a_fixed_reason_and_no_report(respx_mock, tmp_path):
    respx_mock.post(SUBMIT).mock(return_value=httpx.Response(200, json={"uuid": UUID}))
    respx_mock.get(RESULT).mock(return_value=httpx.Response(410, json={"message": "Gone", "status": 410}))
    check = urlscan.check_link("https://acme.example/jobs/1", cache_dir=tmp_path, **NO_WAIT)
    assert (check.status, check.reason, check.report_url) == ("unknown", REMOVED, None)
    assert check.link == "https://acme.example/jobs/1" and check.source == "urlscan"


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(410),
        httpx.Response(410, text="<html>gone</html>"),
        httpx.Response(410, content=bytes([255, 254]) + b" not json"),
        httpx.Response(410, json={"message": "<script>alert(1)</script> " + "x" * 5000}),
        httpx.Response(410, json=["a", "list"]),
        httpx.Response(410, json=None),
    ],
)
def test_the_reason_of_a_removed_scan_is_our_own_text_whatever_the_body_says(respx_mock, tmp_path, response):
    respx_mock.post(SUBMIT).mock(return_value=httpx.Response(200, json={"uuid": UUID}))
    respx_mock.get(RESULT).mock(return_value=response)
    assert urlscan.check_link("https://acme.example/", cache_dir=tmp_path, **NO_WAIT).reason == REMOVED


def test_a_removed_scan_is_cached_so_the_link_is_not_sent_again(respx_mock, tmp_path):
    submit = respx_mock.post(SUBMIT).mock(return_value=httpx.Response(200, json={"uuid": UUID}))
    result = respx_mock.get(RESULT).mock(return_value=httpx.Response(410))
    first = urlscan.check_link("https://acme.example/", cache_dir=tmp_path, **NO_WAIT)
    second = urlscan.check_link("https://acme.example/", cache_dir=tmp_path, **NO_WAIT)
    assert first == second and submit.call_count == 1 and result.call_count == 1


def test_a_removed_scan_is_sent_again_after_the_cache_lifetime(respx_mock, tmp_path):
    submit = respx_mock.post(SUBMIT).mock(return_value=httpx.Response(200, json={"uuid": UUID}))
    respx_mock.get(RESULT).mock(return_value=httpx.Response(410))
    urlscan.check_link("https://acme.example/", cache_dir=tmp_path, **NO_WAIT)
    (cached,) = tmp_path.iterdir()
    old = time.time() - urlscan.LINK_TTL - 1
    os.utime(cached, (old, old))
    urlscan.check_link("https://acme.example/", cache_dir=tmp_path, **NO_WAIT)
    assert submit.call_count == 2


def test_a_removed_scan_after_some_not_ready_answers_is_still_unknown(respx_mock, tmp_path):
    respx_mock.post(SUBMIT).mock(return_value=httpx.Response(200, json={"uuid": UUID}))
    answers = iter([httpx.Response(404, json={}), httpx.Response(404, json={}), httpx.Response(410)])
    respx_mock.get(RESULT).mock(side_effect=lambda request: next(answers))
    assert urlscan.check_link("https://acme.example/", cache_dir=tmp_path, **NO_WAIT).reason == REMOVED


def test_a_resumed_scan_that_was_removed_is_unknown_and_nothing_is_submitted(respx_mock, tmp_path):
    submit = respx_mock.post(SUBMIT).mock(return_value=httpx.Response(200, json={"uuid": UUID}))
    respx_mock.get(RESULT).mock(return_value=httpx.Response(410))
    check = urlscan.check_link("https://acme.example/", cache_dir=tmp_path, resume=UUID, **NO_WAIT)
    assert check.reason == REMOVED and check.report_url is None and submit.call_count == 0 and len(list(tmp_path.iterdir())) == 1


def test_a_submission_answered_with_410_is_unknown_cached_and_never_polled(respx_mock, tmp_path):
    submit = respx_mock.post(SUBMIT).mock(return_value=httpx.Response(410, json={"message": "Gone"}))
    result = respx_mock.get(RESULT).mock(return_value=httpx.Response(200, json=verdicts()))
    first = urlscan.check_link("https://acme.example/", cache_dir=tmp_path, **NO_WAIT)
    second = urlscan.check_link("https://acme.example/", cache_dir=tmp_path, **NO_WAIT)
    assert (first.status, first.reason, first.report_url) == ("unknown", REFUSED_410, None) and first == second
    assert submit.call_count == 1 and result.call_count == 0


@pytest.mark.parametrize("status", [401, 403, 409, 411, 500, 502, 503])
def test_every_other_error_on_a_result_is_still_a_named_failure_and_never_cached(respx_mock, tmp_path, status):
    respx_mock.post(SUBMIT).mock(return_value=httpx.Response(200, json={"uuid": UUID}))
    respx_mock.get(RESULT).mock(return_value=httpx.Response(status, json={}))
    with pytest.raises(urlscan.UrlscanError):
        urlscan.check_link("https://acme.example/", cache_dir=tmp_path, **NO_WAIT)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("status", [401, 403, 409, 500, 503])
def test_every_other_error_on_a_submission_is_still_a_named_failure_and_never_cached(respx_mock, tmp_path, status):
    respx_mock.post(SUBMIT).mock(return_value=httpx.Response(status, json={}))
    with pytest.raises(urlscan.UrlscanError):
        urlscan.check_link("https://acme.example/", cache_dir=tmp_path, **NO_WAIT)
    assert list(tmp_path.iterdir()) == []


def test_a_not_ready_answer_is_still_polled_and_is_not_a_removed_scan(respx_mock, tmp_path):
    scan_ok(respx_mock, pending=2)
    assert urlscan.check_link("https://acme.example/", cache_dir=tmp_path, **NO_WAIT).status == "clean"


# ---- where a link landed: final_host (issue 130) ----


def landed(respx_mock, tmp_path, page, link="https://bit.ly/abc"):
    result = verdicts()
    if page == "__missing__":
        del result["page"]
    else:
        result["page"] = page
    scan_ok(respx_mock, result)
    return urlscan.check_link(link, cache_dir=tmp_path, **NO_WAIT).final_host


@pytest.mark.parametrize(
    "page_url, expected",
    [
        ("https://job-boards.greenhouse.io/acme/jobs/1", "job-boards.greenhouse.io"),
        ("https://www.youtube.com/watch?v=abc", "www.youtube.com"),
        ("https://grnh.se.evil.example/x", "grnh.se.evil.example"),
        ("https://bit.ly/abc", None),
        ("http://bit.ly/abc", None),
        ("https://BIT.LY/abc", None),
        ("https://www.bit.ly/abc", None),
        ("https://job-boards.greenhouse.io:8443/acme?token=SECRET#frag", "job-boards.greenhouse.io"),
        ("https://user:pass@job-boards.greenhouse.io/acme", "job-boards.greenhouse.io"),
        ("https://Job-Boards.Greenhouse.IO/", "job-boards.greenhouse.io"),
        ("https://b" + chr(0xFC) + "cher.example/x", "xn--bcher-kva.example"),
        ("https://other.example/redirect?token=abc.def.ghi", "other.example"),
        ("HTTPS://Other.Example/x", "other.example"),
        ("http://other.example/x", "other.example"),
        ("  https://other.example/x  ", "other.example"),
    ],
)
def test_the_landing_host_is_the_host_of_page_url_only_when_it_differs_from_the_one_submitted(respx_mock, tmp_path, page_url, expected):
    assert landed(respx_mock, tmp_path, {"url": page_url, "domain": "x"}) == expected


def test_a_link_that_redirects_to_the_same_host_has_no_landing_host(respx_mock, tmp_path):
    assert landed(respx_mock, tmp_path, {"url": "https://www.acme.example/careers"}, link="http://acme.example/careers") is None
    assert landed(respx_mock, tmp_path, {"url": "https://acme.example/careers"}, link="https://www.acme.example/careers") is None


@pytest.mark.parametrize(
    "page",
    ["__missing__", None, 5, "acme", [], {}, {"url": None}, {"url": 5}, {"url": []}, {"url": ""}, {"url": "not a url"}, {"url": "mailto:a@b.example"}, {"url": "https:///path"}, {"url": "https://"}, {"url": "https://[::1/x"}, {"url": "https://a..example/x"},
     {"url": "//other.example/path"}, {"url": "other.example/path"}, {"url": "ftp://other.example/x"}, {"url": "javascript://other.example/%0aalert(1)"}, {"url": "file://other.example/x"},
     {"url": "ws://other.example/x"}, {"url": "data://other.example/x"}],
)
def test_a_page_url_that_is_missing_or_not_a_url_gives_none_and_never_an_error(respx_mock, tmp_path, page):
    assert landed(respx_mock, tmp_path, page) is None


def test_the_landing_host_is_cut_at_253_characters(respx_mock, tmp_path):
    exactly = ".".join(["a" * 61] * 4) + ".iosss"   # 4 * 61 + 3 dots + 6 = 253
    over = exactly + "x"
    assert (len(exactly), len(over)) == (253, 254)
    assert landed(respx_mock, tmp_path, {"url": f"https://{exactly}/"}) == exactly
    assert landed(respx_mock, tmp_path, {"url": f"https://{over}/"}, link="https://bit.ly/other") is None   # another link: the first one is in the cache


def test_a_short_link_that_ends_on_another_shortener_records_where_urlscan_ended(respx_mock, tmp_path):
    assert landed(respx_mock, tmp_path, {"url": "https://tinyurl.com/zzz"}, link="https://bit.ly/abc") == "tinyurl.com"


@pytest.mark.parametrize(
    "result, status",
    [(verdicts(malicious=True, score=100), "malicious"), (verdicts(score=40), "suspicious"), (verdicts(), "clean"), (verdicts(has=False), "unknown")],
)
def test_a_short_link_gets_the_verdict_of_the_page_it_led_to(respx_mock, tmp_path, result, status):
    result["page"]["url"] = "https://job-boards.greenhouse.io/acme/jobs/1"
    scan_ok(respx_mock, result)
    check = urlscan.check_link("https://bit.ly/abc", cache_dir=tmp_path, **NO_WAIT)
    assert check.status == status and check.final_host == "job-boards.greenhouse.io"


def test_a_short_link_is_cached_14_days_like_any_other(respx_mock, tmp_path):
    submit, _ = scan_ok(respx_mock, verdicts(page_url="https://job-boards.greenhouse.io/acme"))
    first = urlscan.check_link("https://bit.ly/abc", cache_dir=tmp_path, **NO_WAIT)
    second = urlscan.check_link("https://bit.ly/abc", cache_dir=tmp_path, **NO_WAIT)
    assert first == second and second.final_host == "job-boards.greenhouse.io" and submit.call_count == 1
    (cached,) = tmp_path.iterdir()
    old = time.time() - urlscan.LINK_TTL - 1
    os.utime(cached, (old, old))
    urlscan.check_link("https://bit.ly/abc", cache_dir=tmp_path, **NO_WAIT)
    assert submit.call_count == 2


def test_a_cache_entry_or_a_file_without_final_host_loads_with_none():
    old = {"status": "clean", "source": "urlscan", "checked_at": "2026-12-02T08:00:00+00:00", "link": "https://acme.example/", "report_url": REPORT, "reason": None}
    assert LinkCheck.model_validate(old).final_host is None
    assert LinkCheck.model_validate_json(json.dumps(old)).final_host is None


BASE_CHECK = {"status": "clean", "source": "urlscan", "checked_at": "2026-12-02T08:00:00+00:00", "link": "https://acme.example/"}


@pytest.mark.parametrize("bad", ["", " ", "a b", "a/b", "a.example/path", "https://a.example", "a.example?x=1", "A.EXAMPLE", "x" * 254, 5, ["a.example"]])
def test_the_model_refuses_a_final_host_that_is_not_a_host(bad):
    with pytest.raises(ValueError):
        LinkCheck.model_validate({**BASE_CHECK, "final_host": bad})


@pytest.mark.parametrize("good", [None, "a.example", "job-boards.greenhouse.io", "xn--bcher-kva.example", "x" * 253, "a_b.example"])
def test_the_model_takes_a_host_or_none(good):
    assert LinkCheck.model_validate({**BASE_CHECK, "final_host": good}).final_host == good


def test_a_submitted_host_that_cannot_be_encoded_does_not_break_the_check_after_the_scan_was_paid_for(respx_mock, tmp_path):
    assert landed(respx_mock, tmp_path, {"url": "https://other.example/x"}, link="https://a..example/x") == "other.example"


# ---- the upstream cases on the new path: a short link goes to urlscan like any link (issue 130, rule 7) ----

SHORT = "https://bit.ly/abc"


def test_a_rate_limit_on_a_short_link_fails_loudly_with_the_wait_and_caches_nothing(respx_mock, tmp_path):
    respx_mock.post(SUBMIT).mock(return_value=httpx.Response(429, headers={"x-rate-limit-reset-after": "37"}, json={"message": "rate limit"}))
    with pytest.raises(urlscan.RateLimitError, match="37"):
        urlscan.check_link(SHORT, cache_dir=tmp_path, **NO_WAIT)
    assert list(tmp_path.iterdir()) == []


def test_a_rate_limit_on_the_result_of_a_short_link_carries_the_scan_id(respx_mock, tmp_path):
    respx_mock.post(SUBMIT).mock(return_value=httpx.Response(200, json={"uuid": UUID}))
    respx_mock.get(RESULT).mock(return_value=httpx.Response(429, headers={"x-rate-limit-reset-after": "5"}, json={}))
    with pytest.raises(urlscan.ResultRateLimitError) as caught:
        urlscan.check_link(SHORT, cache_dir=tmp_path, **NO_WAIT)
    assert caught.value.uuid == UUID and caught.value.wait == 5 and list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("status", [401, 403])
def test_a_rejected_key_on_a_short_link_fails_loudly_and_never_shows_the_key(respx_mock, tmp_path, status):
    respx_mock.post(SUBMIT).mock(return_value=httpx.Response(status, json={"message": "bad key"}))
    with pytest.raises(urlscan.KeyRejectedError, match="rejected") as caught:
        urlscan.check_link(SHORT, cache_dir=tmp_path, **NO_WAIT)
    assert KEY not in str(caught.value) and list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("status", [404, 500, 502, 503])
def test_a_submission_error_on_a_short_link_is_a_named_failure_and_never_cached(respx_mock, tmp_path, status):
    respx_mock.post(SUBMIT).mock(return_value=httpx.Response(status, json={}))
    with pytest.raises(urlscan.UrlscanError):
        urlscan.check_link(SHORT, cache_dir=tmp_path, **NO_WAIT)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("status", [403, 500, 502, 503])
def test_an_error_on_the_result_of_a_short_link_is_a_named_failure_and_never_cached(respx_mock, tmp_path, status):
    respx_mock.post(SUBMIT).mock(return_value=httpx.Response(200, json={"uuid": UUID}))
    respx_mock.get(RESULT).mock(return_value=httpx.Response(status, json={}))
    with pytest.raises(urlscan.UrlscanError):
        urlscan.check_link(SHORT, cache_dir=tmp_path, **NO_WAIT)
    assert list(tmp_path.iterdir()) == []


def test_the_result_of_a_short_link_that_is_not_ready_is_polled_and_then_read(respx_mock, tmp_path):
    scan_ok(respx_mock, verdicts(page_url="https://job-boards.greenhouse.io/acme"), pending=2)
    check = urlscan.check_link(SHORT, cache_dir=tmp_path, **NO_WAIT)
    assert (check.status, check.final_host) == ("clean", "job-boards.greenhouse.io")


def test_a_short_link_whose_result_never_gets_ready_is_no_result_and_not_cached(respx_mock, tmp_path):
    respx_mock.post(SUBMIT).mock(return_value=httpx.Response(200, json={"uuid": UUID}))
    respx_mock.get(RESULT).mock(return_value=httpx.Response(404, json={}))
    with pytest.raises(urlscan.UrlscanError, match="no result"):
        urlscan.check_link(SHORT, cache_dir=tmp_path, **NO_WAIT)
    assert list(tmp_path.iterdir()) == []


def test_a_timeout_on_the_submission_of_a_short_link_fails_loudly_and_polls_nothing(respx_mock, tmp_path):
    submit = respx_mock.post(SUBMIT).mock(side_effect=httpx.ReadTimeout("slow"))
    result = respx_mock.get(RESULT).mock(return_value=httpx.Response(200, json=verdicts()))
    with pytest.raises(urlscan.UrlscanError, match="timed out"):
        urlscan.check_link(SHORT, cache_dir=tmp_path, **NO_WAIT)
    assert submit.call_count == 1 and result.call_count == 0 and list(tmp_path.iterdir()) == []


def test_a_timeout_while_polling_the_result_of_a_short_link_fails_loudly_and_caches_nothing(respx_mock, tmp_path):
    submit = respx_mock.post(SUBMIT).mock(return_value=httpx.Response(200, json={"uuid": UUID}))
    result = respx_mock.get(RESULT).mock(side_effect=httpx.ReadTimeout("slow"))
    with pytest.raises(urlscan.UrlscanError, match="timed out"):
        urlscan.check_link(SHORT, cache_dir=tmp_path, **NO_WAIT)
    assert submit.call_count == 1 and result.call_count == 1 and list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("content", [b"not json", b"[]", b'{"nothing": 1}', b'{"uuid": 5}', b'{"uuid": "../../x"}'])
def test_a_submission_answer_of_the_wrong_shape_for_a_short_link_fails_loudly(respx_mock, tmp_path, content):
    respx_mock.post(SUBMIT).mock(return_value=httpx.Response(200, content=content))
    with pytest.raises(urlscan.UrlscanError):
        urlscan.check_link(SHORT, cache_dir=tmp_path, **NO_WAIT)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("content", [b"<html>", b"", b"not json", b'{"verdicts": '])
def test_a_result_of_a_short_link_that_is_not_json_fails_loudly(respx_mock, tmp_path, content):
    respx_mock.post(SUBMIT).mock(return_value=httpx.Response(200, json={"uuid": UUID}))
    respx_mock.get(RESULT).mock(return_value=httpx.Response(200, content=content))
    with pytest.raises(urlscan.UrlscanError, match="JSON"):
        urlscan.check_link(SHORT, cache_dir=tmp_path, **NO_WAIT)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("body", [{}, {"page": {"url": "https://other.example/"}}, {"verdicts": {}}, {"verdicts": {"overall": None}}, [], None, float("nan"), 0, "text", True])
def test_a_result_of_a_short_link_without_a_usable_verdict_is_an_error_never_clean_and_never_cached(respx_mock, tmp_path, body):
    """The landing host does not make a result complete: without a verdict there is no check, whatever page.url says."""
    respx_mock.post(SUBMIT).mock(return_value=httpx.Response(200, json={"uuid": UUID}))
    respx_mock.get(RESULT).mock(return_value=httpx.Response(200, content=json.dumps(body).encode()))
    with pytest.raises(urlscan.UrlscanError, match="verdict|no result"):   # a JSON null is "no result"; the others (NaN included: Python's parser accepts it) have no usable verdict
        urlscan.check_link(SHORT, cache_dir=tmp_path, **NO_WAIT)
    assert list(tmp_path.iterdir()) == []


def test_a_short_link_that_urlscan_refuses_is_unknown_without_a_landing_host_and_not_cached(respx_mock, tmp_path):
    respx_mock.post(SUBMIT).mock(return_value=httpx.Response(400, json={"message": "DNS Error - Could not resolve domain"}))
    check = urlscan.check_link(SHORT, cache_dir=tmp_path, **NO_WAIT)
    assert (check.status, check.final_host, check.report_url) == ("unknown", None, None) and list(tmp_path.iterdir()) == []
