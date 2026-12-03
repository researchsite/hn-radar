"""`hnradar check-links` and the run logic behind it (issue 27). No network: respx answers every request; the run logic is also tested with a fake check."""

import json
import threading

import httpx
import pytest
from typer.testing import CliRunner

from hnradar import quota
from hnradar.cli import app
from hnradar.links import check_jobs
from hnradar.models import Job, LinkCheck
from hnradar.sources import urlscan

from test_urlscan import KEY, RESULT, SUBMIT, UUID, scan_ok, verdicts

runner = CliRunner()


QUOTAS = "https://urlscan.io/api/v1/quotas"


def quota_body(hour=(100, 100)):
    return {"limits": {"unlisted": {"minute": {"limit": 60, "remaining": 60}, "hour": {"limit": hour[0], "remaining": hour[1]}, "day": {"limit": 1000, "remaining": 1000}}}}


@pytest.fixture(autouse=True)
def fast_polling(monkeypatch):
    monkeypatch.setenv("URLSCAN_API_KEY", KEY)
    monkeypatch.setattr(urlscan, "FIRST_WAIT", 0)
    monkeypatch.setattr(urlscan, "POLL_INTERVAL", 0)
    monkeypatch.setattr(urlscan, "MAX_POLLS", 3)
    monkeypatch.setattr(quota, "POLL", {"minute": 0.0, "hour": 0.0, "day": 0.0})  # a wait for the quota is a look at once, not a sleep
    monkeypatch.setattr(quota, "REST_MARGIN", 0.0)
    monkeypatch.setattr(quota, "DEFAULT_REST", 0.0)


@pytest.fixture(autouse=True)
def quota_route(respx_mock):
    """Plenty of quota unless a test says otherwise (`quota_route.side_effect = ...`)."""
    return respx_mock.get(QUOTAS).mock(return_value=httpx.Response(200, json=quota_body()))


def job(i, url="https://acme.example/jobs/1"):
    return Job(comment_id=i, company=f"Co{i}", raw_text="x", url=url)


def clean():
    return LinkCheck(status="clean", source="urlscan", checked_at="2026-12-02T08:00:00+00:00", link="https://acme.example/jobs/1")


# ---- the run logic, with a fake check ----


def test_only_jobs_with_a_link_are_checked():
    seen = []
    report = check_jobs([job(1), job(2, None)], lambda url: seen.append(url) or clean(), workers=1)
    assert set(report.checked) == {1}
    assert seen == ["https://acme.example/jobs/1"]


def test_a_failure_for_one_link_does_not_stop_the_others():
    def check(url):
        if "bad" in url:
            raise urlscan.UrlscanError("urlscan.io answered HTTP 503")
        return clean()

    report = check_jobs([job(1, "https://a.example/"), job(2, "https://bad.example/"), job(3, "https://c.example/")], check, workers=1)
    assert set(report.checked) == {1, 3}
    assert report.failed == {2: "urlscan.io answered HTTP 503"}
    assert report.stopped is None


@pytest.mark.parametrize("error", [urlscan.RateLimitError("urlscan.io rate limit reached; try again in 9 seconds"), urlscan.KeyRejectedError("urlscan.io rejected the API key (HTTP 401)")])
def test_a_rate_limit_or_a_rejected_key_stops_the_run(error):
    calls = []

    def check(url):
        calls.append(url)
        if len(calls) == 2:
            raise error
        return clean()

    report = check_jobs([job(1, "https://a.example/"), job(2, "https://b.example/"), job(3, "https://c.example/")], check, workers=1)
    assert set(report.checked) == {1}
    assert report.stopped == str(error)
    assert report.not_run == 2  # the job that hit the limit and the one after it
    assert len(calls) == 2


def test_jobs_with_the_same_link_are_checked_once_and_share_the_result():
    calls = []
    report = check_jobs([job(1, "https://acme.example/x?utm_source=hn"), job(2, "https://ACME.example/x?ref=y#z")], lambda url: calls.append(url) or clean(), workers=1)
    assert len(calls) == 1
    assert set(report.checked) == {1, 2}
    assert report.checked[1] == report.checked[2]


def test_a_link_that_cannot_be_checked_is_a_failure_and_is_not_sent():
    calls = []
    report = check_jobs([job(1, "ftp://acme.example/x"), job(2)], lambda url: calls.append(url) or clean(), workers=1)
    assert 1 in report.failed and "link" in report.failed[1]
    assert calls == ["https://acme.example/jobs/1"]


def test_several_workers_check_every_link_once():
    lock, seen = threading.Lock(), []

    def check(url):
        with lock:
            seen.append(url)
        return clean()

    jobs = [job(i, f"https://site{i}.example/") for i in range(1, 7)]
    report = check_jobs(jobs, check, workers=3)
    assert set(report.checked) == {1, 2, 3, 4, 5, 6}
    assert sorted(seen) == sorted(j.url for j in jobs)


def test_the_callback_is_called_once_per_job_with_the_check_or_the_error():
    outcomes = {}

    def check(url):
        if "bad" in url:
            raise urlscan.UrlscanError("boom")
        return clean()

    check_jobs([job(1), job(2, "https://bad.example/")], check, workers=1, on_done=lambda j, outcome: outcomes.update({j.comment_id: outcome}))
    assert isinstance(outcomes[1], LinkCheck)
    assert isinstance(outcomes[2], urlscan.UrlscanError)


def test_an_unknown_answer_is_a_result_not_a_failure():
    unknown = LinkCheck(status="unknown", source="urlscan", checked_at="2026-12-02T08:00:00+00:00", link="https://acme.example/jobs/1", reason="x")
    report = check_jobs([job(1)], lambda url: unknown, workers=1)
    assert report.checked[1].status == "unknown"
    assert not report.failed


def test_a_bug_in_the_check_is_not_swallowed():
    with pytest.raises(KeyError):
        check_jobs([job(1)], lambda url: {}["x"], workers=1)


def test_an_interrupt_cancels_the_checks_not_started_and_keeps_the_one_running():
    """Ctrl-C used to wait for every queued link (and send them all). Now the one check that is running finishes and is kept, and the rest are
    never sent. The second check is held in flight until the interrupt has been noticed, so the test does not depend on timing."""
    calls = []
    second_started, interrupted = threading.Event(), threading.Event()

    def check(url):
        calls.append(url)
        if url == "https://site2.example/":
            second_started.set()
            assert interrupted.wait(5)  # still running when Ctrl-C comes
        return clean()

    pressed = []

    def interrupt(job, outcome):
        if not pressed:  # one Ctrl-C, on the first result, once the second check is running
            pressed.append(True)
            assert second_started.wait(5)
            raise KeyboardInterrupt

    jobs = [job(i, f"https://site{i}.example/") for i in range(1, 7)]
    report = check_jobs(jobs, check, workers=1, on_done=interrupt, on_interrupt=interrupted.set)
    assert report.interrupted
    assert calls == ["https://site1.example/", "https://site2.example/"]  # nothing else was sent
    assert set(report.checked) == {1, 2}  # the running one finished and is kept
    assert report.not_run == 4


def test_an_interrupt_in_the_middle_of_a_group_still_records_every_job_of_it():
    """Two jobs share one link; Ctrl-C comes while the first is being reported. The second must not be lost."""
    pressed, told = [], []

    def interrupt(job, outcome):
        told.append(job.comment_id)
        if not pressed:
            pressed.append(True)
            raise KeyboardInterrupt

    jobs = [job(1, "https://acme.example/x?utm_source=hn"), job(2, "https://acme.example/x?ref=y")]
    report = check_jobs(jobs, lambda url: clean(), workers=1, on_done=interrupt)
    assert report.interrupted
    assert set(report.checked) == {1, 2}
    assert report.not_run == 0
    assert told == [1, 2]  # each job is reported once


def test_an_interrupt_in_the_middle_of_a_group_of_failures_still_records_every_job_of_it():
    pressed, told = [], []

    def interrupt(job, outcome):
        told.append(job.comment_id)
        if not pressed:
            pressed.append(True)
            raise KeyboardInterrupt

    def check(url):
        raise urlscan.UrlscanError("urlscan.io answered HTTP 503")

    jobs = [job(1, "https://acme.example/x?utm_source=hn"), job(2, "https://acme.example/x?ref=y")]
    report = check_jobs(jobs, check, workers=1, on_done=interrupt)
    assert report.interrupted
    assert set(report.failed) == {1, 2}
    assert told == [1, 2]


def test_a_bug_in_the_check_stops_the_links_not_started():
    calls = []

    def check(url):
        calls.append(url)
        raise KeyError("bug")

    with pytest.raises(KeyError):
        check_jobs([job(i, f"https://site{i}.example/") for i in range(1, 6)], check, workers=1)
    assert len(calls) == 1


def test_no_jobs_is_an_empty_report():
    report = check_jobs([], lambda url: clean(), workers=1)
    assert (report.checked, report.failed, report.stopped, report.not_run, report.interrupted) == ({}, {}, None, 0, False)


# ---- the command ----


def write_jobs(path, jobs):
    path.write_text(json.dumps([j.model_dump() for j in jobs], indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def run(*args):
    return runner.invoke(app, ["check-links", "--workers", "1", *args])


def test_a_missing_key_says_so_leaves_the_file_alone_and_exits_zero(respx_mock, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("URLSCAN_API_KEY")
    jobs_file = tmp_path / "jobs.json"
    write_jobs(jobs_file, [job(1)])
    before = jobs_file.read_bytes()
    result = run("--jobs", str(jobs_file))
    assert result.exit_code == 0
    assert "URLSCAN_API_KEY" in result.output
    assert "No link was checked" in result.output
    assert jobs_file.read_bytes() == before
    assert not respx_mock.calls


def test_a_run_writes_the_link_check_of_each_job_with_a_link(respx_mock, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    submit, _ = scan_ok(respx_mock)
    jobs_file = tmp_path / "jobs.json"
    write_jobs(jobs_file, [job(1), job(2, None)])
    result = run("--jobs", str(jobs_file))
    assert result.exit_code == 0, result.output
    saved = json.loads(jobs_file.read_text(encoding="utf-8"))
    assert saved[0]["link_check"]["status"] == "clean"
    assert saved[0]["link_check"]["report_url"] == f"https://urlscan.io/result/{UUID}/"
    assert saved[1]["link_check"] is None
    assert {k: v for k, v in saved[0].items() if k != "link_check"} == {k: v for k, v in job(1).model_dump().items() if k != "link_check"}
    assert "Checked 1 link" in result.output and "clean 1" in result.output
    assert "no known reports" in result.output.lower()
    assert KEY not in result.output
    assert {call.request.url.host for call in respx_mock.calls} == {"urlscan.io"}
    assert submit.call_count == 1


def test_a_malicious_link_is_listed_with_its_report(respx_mock, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    scan_ok(respx_mock, verdicts(malicious=True, score=100, categories=["phishing"]))
    jobs_file = tmp_path / "jobs.json"
    write_jobs(jobs_file, [job(7, "https://bad.example/apply")])
    result = run("--jobs", str(jobs_file))
    assert result.exit_code == 0
    assert "malicious 1" in result.output
    assert "7" in result.output and f"https://urlscan.io/result/{UUID}/" in result.output
    assert json.loads(jobs_file.read_text(encoding="utf-8"))[0]["link_check"]["status"] == "malicious"


def test_out_writes_elsewhere_and_leaves_the_jobs_file_untouched(respx_mock, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    scan_ok(respx_mock)
    jobs_file, out = tmp_path / "jobs.json", tmp_path / "sub" / "checked.json"
    write_jobs(jobs_file, [job(1)])
    before = jobs_file.read_bytes()
    assert run("--jobs", str(jobs_file), "--out", str(out)).exit_code == 0
    assert jobs_file.read_bytes() == before
    assert json.loads(out.read_text(encoding="utf-8"))[0]["link_check"]["status"] == "clean"


def test_the_second_run_uses_the_cache_and_no_cache_checks_again(respx_mock, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    submit, _ = scan_ok(respx_mock)
    jobs_file = tmp_path / "jobs.json"
    write_jobs(jobs_file, [job(1)])
    run("--jobs", str(jobs_file))
    run("--jobs", str(jobs_file))
    assert submit.call_count == 1
    run("--jobs", str(jobs_file), "--no-cache")
    assert submit.call_count == 2


def test_a_wait_longer_than_max_wait_stops_the_run_keeps_what_was_checked_and_exits_one(respx_mock, tmp_path, monkeypatch):
    """A 429 that asks for 42 seconds is waited out (see below); with --max-wait 0 it is longer than the run may wait, so the run stops as in #27."""
    monkeypatch.chdir(tmp_path)
    respx_mock.post(SUBMIT).mock(side_effect=[httpx.Response(200, json={"uuid": UUID}), httpx.Response(429, headers={"x-rate-limit-reset-after": "42"}, json={})])
    respx_mock.get(RESULT).mock(return_value=httpx.Response(200, json=verdicts()))
    jobs_file = tmp_path / "jobs.json"
    write_jobs(jobs_file, [job(1, "https://a.example/"), job(2, "https://b.example/"), job(3, "https://c.example/")])
    result = run("--jobs", str(jobs_file), "--max-wait", "0")
    assert result.exit_code == 1
    assert "42" in result.output and "--max-wait" in result.output
    saved = json.loads(jobs_file.read_text(encoding="utf-8"))
    assert [row["link_check"] is not None for row in saved] == [True, False, False]
    assert "not checked" in result.output


def test_a_rejected_key_stops_the_run_and_never_shows_the_key(respx_mock, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    submit = respx_mock.post(SUBMIT).mock(return_value=httpx.Response(401, json={}))
    jobs_file = tmp_path / "jobs.json"
    write_jobs(jobs_file, [job(1), job(2, "https://b.example/")])
    result = run("--jobs", str(jobs_file))
    assert result.exit_code == 1
    assert "rejected" in result.output
    assert KEY not in result.output
    assert submit.call_count == 1


def test_a_link_that_fails_is_named_and_the_others_are_kept(respx_mock, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    respx_mock.post(SUBMIT).mock(side_effect=[httpx.Response(503, text="down"), httpx.Response(200, json={"uuid": UUID})])
    respx_mock.get(RESULT).mock(return_value=httpx.Response(200, json=verdicts()))
    jobs_file = tmp_path / "jobs.json"
    write_jobs(jobs_file, [job(1, "https://a.example/"), job(2, "https://b.example/")])
    result = run("--jobs", str(jobs_file))
    assert result.exit_code == 1
    assert "1" in result.output and "503" in result.output
    saved = json.loads(jobs_file.read_text(encoding="utf-8"))
    assert [row["link_check"] is not None for row in saved] == [False, True]
    assert "failed 1" in result.output


def test_ctrl_c_saves_what_was_checked_says_so_and_exits_130(respx_mock, tmp_path, monkeypatch):
    import hnradar.cli as cli

    monkeypatch.chdir(tmp_path)
    scan_ok(respx_mock)
    real = cli.check_jobs

    def interrupted_after_the_first(jobs, check, *, workers, on_done, on_interrupt):
        pressed = []

        def stop(job, outcome):
            on_done(job, outcome)
            if not pressed:  # one Ctrl-C, on the first result
                pressed.append(True)
                raise KeyboardInterrupt

        return real(jobs, check, workers=workers, on_done=stop, on_interrupt=on_interrupt)

    monkeypatch.setattr(cli, "check_jobs", interrupted_after_the_first)
    cancelled = []

    class SpyGate(cli.QuotaGate):
        def cancel(self):
            cancelled.append(True)
            super().cancel()

    monkeypatch.setattr(cli, "QuotaGate", SpyGate)
    jobs_file = tmp_path / "jobs.json"
    write_jobs(jobs_file, [job(i, f"https://site{i}.example/") for i in range(1, 6)])
    result = run("--jobs", str(jobs_file))
    assert result.exit_code == 130
    assert cancelled == [True]  # a check waiting for the quota is woken, not left to wait out its time
    assert "Interrupted: the links not started are cancelled" in result.output  # said at once
    assert "checked and saved" in result.output and "not checked" in result.output  # and at the end
    saved = json.loads(jobs_file.read_text(encoding="utf-8"))
    assert saved[0]["link_check"] is not None  # the first one was saved
    assert sum(row["link_check"] is not None for row in saved) < 5  # the rest was not sent
    assert KEY not in result.output


@pytest.mark.parametrize("workers", ["1", "8"])
def test_the_smallest_and_the_largest_number_of_workers_are_accepted(tmp_path, monkeypatch, workers):
    monkeypatch.chdir(tmp_path)
    jobs_file = tmp_path / "jobs.json"
    write_jobs(jobs_file, [job(1, None)])
    assert runner.invoke(app, ["check-links", "--jobs", str(jobs_file), "--workers", workers]).exit_code == 0


def with_check(a_job, link):
    a_job.link_check = LinkCheck(
        status="clean", source="urlscan", checked_at="2026-11-20T08:00:00+00:00", link=link, report_url=f"https://urlscan.io/result/{UUID}/"
    )
    return a_job


def test_a_verdict_for_another_link_is_dropped_even_when_the_new_check_fails(respx_mock, tmp_path, monkeypatch):
    """The link of a job can change (a better parser picks another one); the old verdict must not stay on the new link."""
    monkeypatch.chdir(tmp_path)
    respx_mock.post(SUBMIT).mock(return_value=httpx.Response(503, text="down"))
    jobs_file = tmp_path / "jobs.json"
    write_jobs(jobs_file, [with_check(job(1, "https://new.example/jobs/1"), "https://old.example/jobs/1")])
    result = run("--jobs", str(jobs_file))
    assert result.exit_code == 1
    assert json.loads(jobs_file.read_text(encoding="utf-8"))[0]["link_check"] is None
    assert "another link" in result.output


def test_a_verdict_on_a_job_with_no_link_any_more_is_dropped(respx_mock, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    jobs_file = tmp_path / "jobs.json"
    write_jobs(jobs_file, [with_check(job(1, None), "https://old.example/jobs/1")])
    assert run("--jobs", str(jobs_file)).exit_code == 0
    assert json.loads(jobs_file.read_text(encoding="utf-8"))[0]["link_check"] is None


def test_a_failed_recheck_keeps_the_verdict_of_the_same_link_with_its_own_date(respx_mock, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    respx_mock.post(SUBMIT).mock(return_value=httpx.Response(503, text="down"))
    jobs_file = tmp_path / "jobs.json"
    write_jobs(jobs_file, [with_check(job(1, "https://acme.example/jobs/1?utm_source=hn"), "https://acme.example/jobs/1")])
    before = jobs_file.read_bytes()
    assert run("--jobs", str(jobs_file), "--no-cache").exit_code == 1
    assert jobs_file.read_bytes() == before  # nothing new was learned, nothing is rewritten


def test_a_verdict_on_a_job_whose_link_cannot_be_checked_is_dropped_without_a_crash(respx_mock, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    jobs_file = tmp_path / "jobs.json"
    write_jobs(jobs_file, [with_check(job(1, "ftp://acme.example/x"), "https://acme.example/x")])
    result = run("--jobs", str(jobs_file))
    assert result.exit_code == 1  # the link cannot be checked: named as a failure
    assert json.loads(jobs_file.read_text(encoding="utf-8"))[0]["link_check"] is None
    assert not respx_mock.calls


def test_a_verdict_for_the_same_link_is_not_dropped(respx_mock, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    scan_ok(respx_mock)
    jobs_file = tmp_path / "jobs.json"
    write_jobs(jobs_file, [with_check(job(1, "https://acme.example/jobs/1?ref=x"), "https://acme.example/jobs/1"), job(2, "https://b.example/")])
    assert run("--jobs", str(jobs_file)).exit_code == 0
    saved = json.loads(jobs_file.read_text(encoding="utf-8"))
    assert saved[1]["link_check"]["link"] == "https://b.example/"


def test_a_missing_jobs_file_is_an_error(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = run("--jobs", str(tmp_path / "nope.json"))
    assert result.exit_code == 1
    assert "not found" in result.output


def test_a_jobs_file_of_the_wrong_shape_is_an_error(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    bad = tmp_path / "jobs.json"
    bad.write_text('{"not": "a list"}', encoding="utf-8")
    assert run("--jobs", str(bad)).exit_code == 1


@pytest.mark.parametrize("workers", ["0", "9", "-1"])
def test_the_number_of_workers_is_limited(tmp_path, workers):
    result = runner.invoke(app, ["check-links", "--jobs", str(tmp_path / "x.json"), "--workers", workers])
    assert result.exit_code == 2


def test_a_job_without_any_link_needs_no_key_and_no_request(respx_mock, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    jobs_file = tmp_path / "jobs.json"
    write_jobs(jobs_file, [job(1, None)])
    result = run("--jobs", str(jobs_file))
    assert result.exit_code == 0
    assert "Checked 0 links" in result.output
    assert not respx_mock.calls


def test_no_link_to_check_needs_no_key_even_when_there_is_none(respx_mock, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("URLSCAN_API_KEY")
    jobs_file = tmp_path / "jobs.json"
    write_jobs(jobs_file, [job(1, None)])
    result = run("--jobs", str(jobs_file))
    assert result.exit_code == 0
    assert "URLSCAN_API_KEY" not in result.output
    assert "Checked 0 links" in result.output


def test_a_company_name_with_control_characters_is_not_printed_raw(respx_mock, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    scan_ok(respx_mock, verdicts(malicious=True, score=100))
    jobs_file = tmp_path / "jobs.json"
    write_jobs(jobs_file, [Job(comment_id=5, company="Evil\x1b[31mCorp\x9b", raw_text="x", url="https://bad.example/")])
    result = run("--jobs", str(jobs_file))
    assert "\x1b" not in result.output and "\x9b" not in result.output


# ---- waiting for the quota instead of stopping (issue 131) ----


def test_a_low_quota_is_waited_for_and_the_run_goes_on_by_itself(respx_mock, tmp_path, monkeypatch, quota_route):
    monkeypatch.chdir(tmp_path)
    submit, _ = scan_ok(respx_mock)
    answers = [quota_body(hour=(100, 5)), quota_body(hour=(100, 8)), quota_body(hour=(100, 90))]
    quota_route.side_effect = lambda request: httpx.Response(200, json=answers.pop(0) if len(answers) > 1 else answers[0])
    jobs_file = tmp_path / "jobs.json"
    write_jobs(jobs_file, [job(1)])
    result = run("--jobs", str(jobs_file))
    assert result.exit_code == 0, result.output
    assert "Waiting for the urlscan hourly quota" in result.output
    assert submit.call_count == 1  # sent only after the quota was back
    assert quota_route.call_count == 3
    assert json.loads(jobs_file.read_text(encoding="utf-8"))[0]["link_check"]["status"] == "clean"


def test_max_wait_zero_stops_at_the_reserve_before_anything_is_sent(respx_mock, tmp_path, monkeypatch, quota_route):
    monkeypatch.chdir(tmp_path)
    submit, _ = scan_ok(respx_mock)
    quota_route.side_effect = lambda request: httpx.Response(200, json=quota_body(hour=(100, 5)))
    jobs_file = tmp_path / "jobs.json"
    write_jobs(jobs_file, [job(1), job(2, "https://b.example/")])
    before = jobs_file.read_bytes()
    result = run("--jobs", str(jobs_file), "--max-wait", "0")
    assert result.exit_code == 1
    assert "--max-wait" in result.output and "not checked" in result.output
    assert submit.call_count == 0
    assert jobs_file.read_bytes() == before


def test_a_429_that_still_comes_is_waited_out_and_the_link_is_retried(respx_mock, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    submit = respx_mock.post(SUBMIT).mock(side_effect=[httpx.Response(429, headers={"x-rate-limit-reset-after": "0"}, json={}), httpx.Response(200, json={"uuid": UUID})])
    respx_mock.get(RESULT).mock(return_value=httpx.Response(200, json=verdicts()))
    jobs_file = tmp_path / "jobs.json"
    write_jobs(jobs_file, [job(1)])
    result = run("--jobs", str(jobs_file))
    assert result.exit_code == 0, result.output
    assert submit.call_count == 2
    assert json.loads(jobs_file.read_text(encoding="utf-8"))[0]["link_check"]["status"] == "clean"


def test_a_429_that_keeps_coming_stops_after_two_retries_and_keeps_what_was_checked(respx_mock, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    submit = respx_mock.post(SUBMIT).mock(return_value=httpx.Response(429, headers={"x-rate-limit-reset-after": "0"}, json={}))
    jobs_file = tmp_path / "jobs.json"
    write_jobs(jobs_file, [job(1), job(2, "https://b.example/")])
    result = run("--jobs", str(jobs_file))
    assert result.exit_code == 1
    assert "rate limit" in result.output and "not checked" in result.output
    assert submit.call_count == 3  # the first try and two retries, then it stops: the second link is never tried


def test_a_429_on_a_result_waits_and_asks_for_the_same_scan_never_submitting_it_again(respx_mock, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    submit = respx_mock.post(SUBMIT).mock(return_value=httpx.Response(200, json={"uuid": UUID}))
    poll = respx_mock.get(RESULT).mock(side_effect=[httpx.Response(429, headers={"x-rate-limit-reset-after": "0"}, json={}), httpx.Response(200, json=verdicts())])
    jobs_file = tmp_path / "jobs.json"
    write_jobs(jobs_file, [job(1)])
    result = run("--jobs", str(jobs_file))
    assert result.exit_code == 0, result.output
    assert submit.call_count == 1 and poll.call_count == 2  # one scan, asked for twice
    assert json.loads(jobs_file.read_text(encoding="utf-8"))[0]["link_check"]["status"] == "clean"


def test_a_429_on_a_result_is_sat_out_at_the_gate_before_the_scan_is_asked_for_again(respx_mock, tmp_path, monkeypatch):
    import hnradar.cli as cli

    monkeypatch.chdir(tmp_path)
    paused = []

    class SpyGate(cli.QuotaGate):
        def wait_pause(self):
            paused.append(True)
            super().wait_pause()

    monkeypatch.setattr(cli, "QuotaGate", SpyGate)
    respx_mock.post(SUBMIT).mock(return_value=httpx.Response(200, json={"uuid": UUID}))
    respx_mock.get(RESULT).mock(side_effect=[httpx.Response(429, headers={"x-rate-limit-reset-after": "0"}, json={}), httpx.Response(200, json=verdicts())])
    jobs_file = tmp_path / "jobs.json"
    write_jobs(jobs_file, [job(1)])
    assert run("--jobs", str(jobs_file)).exit_code == 0
    assert paused == [True]  # once: before the one resumed request


def test_a_result_429_that_keeps_coming_stops_the_run_and_the_next_link_is_not_sent(respx_mock, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    submit = respx_mock.post(SUBMIT).mock(return_value=httpx.Response(200, json={"uuid": UUID}))
    poll = respx_mock.get(RESULT).mock(return_value=httpx.Response(429, headers={"x-rate-limit-reset-after": "0"}, json={}))
    jobs_file = tmp_path / "jobs.json"
    write_jobs(jobs_file, [job(1, "https://a.example/"), job(2, "https://b.example/")])
    result = run("--jobs", str(jobs_file))
    assert result.exit_code == 1
    assert "rate limit" in result.output and "not checked" in result.output
    assert submit.call_count == 1  # the first link was sent once, the second never
    assert poll.call_count == 3  # asked for, and twice more after a wait


def test_a_result_429_with_a_wait_longer_than_max_wait_stops_at_once(respx_mock, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    submit = respx_mock.post(SUBMIT).mock(return_value=httpx.Response(200, json={"uuid": UUID}))
    poll = respx_mock.get(RESULT).mock(return_value=httpx.Response(429, headers={"x-rate-limit-reset-after": "2400"}, json={}))
    jobs_file = tmp_path / "jobs.json"
    write_jobs(jobs_file, [job(1)])
    result = run("--jobs", str(jobs_file), "--max-wait", "10")
    assert result.exit_code == 1
    assert "--max-wait" in result.output and "2400" in result.output
    assert submit.call_count == 1 and poll.call_count == 1


def test_a_quota_that_cannot_be_read_does_not_stop_the_run(respx_mock, tmp_path, monkeypatch, quota_route):
    monkeypatch.chdir(tmp_path)
    submit, _ = scan_ok(respx_mock)
    quota_route.side_effect = lambda request: httpx.Response(503, text="down")
    jobs_file = tmp_path / "jobs.json"
    write_jobs(jobs_file, [job(1), job(2, "https://b.example/")])
    assert run("--jobs", str(jobs_file)).exit_code == 0
    assert submit.call_count == 2


def test_the_quota_is_read_again_after_ten_submissions(respx_mock, tmp_path, monkeypatch, quota_route):
    monkeypatch.chdir(tmp_path)
    scan_ok(respx_mock)
    jobs_file = tmp_path / "jobs.json"
    write_jobs(jobs_file, [job(i, f"https://site{i}.example/") for i in range(1, 13)])
    assert run("--jobs", str(jobs_file)).exit_code == 0
    assert quota_route.call_count == 2


def test_a_run_from_the_cache_neither_waits_nor_reads_the_quota(respx_mock, tmp_path, monkeypatch, quota_route):
    monkeypatch.chdir(tmp_path)
    scan_ok(respx_mock)
    jobs_file = tmp_path / "jobs.json"
    write_jobs(jobs_file, [job(1)])
    run("--jobs", str(jobs_file))
    reads = quota_route.call_count
    run("--jobs", str(jobs_file))
    assert quota_route.call_count == reads


@pytest.mark.parametrize("minutes, code", [("0", 0), ("1440", 0), ("1441", 2), ("-1", 2)])
def test_max_wait_is_limited_to_a_day(tmp_path, monkeypatch, minutes, code):
    monkeypatch.chdir(tmp_path)
    jobs_file = tmp_path / "jobs.json"
    write_jobs(jobs_file, [job(1, None)])
    assert runner.invoke(app, ["check-links", "--jobs", str(jobs_file), "--max-wait", minutes]).exit_code == code


def test_a_cancelled_check_counts_as_not_run_and_not_as_a_failure():
    def check(url):
        raise urlscan.Cancelled("cancelled")

    report = check_jobs([job(1)], check, workers=1)
    assert report.not_run == 1 and report.failed == {} and report.stopped is None


def test_a_removed_scan_does_not_make_the_run_fail_and_the_job_gets_an_unknown_check(respx_mock, tmp_path, monkeypatch):
    """Issue 134: urlscan answers 410 for a scan it removed. That is an answer: the exit code is 0 and the link is not sent again by the next run."""
    monkeypatch.setattr(urlscan, "DEFAULT_CACHE_DIR", tmp_path / "cache")
    file = tmp_path / "jobs.json"
    file.write_text(json.dumps([job(1).model_dump(mode="json")]), encoding="utf-8")
    submit = respx_mock.post(SUBMIT).mock(return_value=httpx.Response(200, json={"uuid": UUID}))
    respx_mock.get(RESULT).mock(return_value=httpx.Response(410))
    result = run("--jobs", str(file))
    assert result.exit_code == 0, result.output
    (saved,) = json.loads(file.read_text(encoding="utf-8"))
    assert saved["link_check"]["status"] == "unknown" and saved["link_check"]["reason"] == "urlscan.io removed this scan (HTTP 410)"
    assert saved["link_check"]["report_url"] is None
    assert run("--jobs", str(file)).exit_code == 0 and submit.call_count == 1
