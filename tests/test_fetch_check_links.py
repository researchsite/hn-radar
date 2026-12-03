"""`hnradar fetch-hiring --check-links`: the link check is part of the refresh, so it cannot be forgotten (issue 137). No network: respx answers Hacker News and urlscan.io."""

import json

import httpx
import pytest
from typer.testing import CliRunner

from hnradar.cli import app
from hnradar.sources import urlscan
from test_check_links import fast_polling, quota_route  # noqa: F401  (autouse fixtures of the check-links tests: the key, fast polling, plenty of quota)
from test_empty_posts import comment, mock_threads
from test_urlscan import RESULT, SUBMIT, UUID, scan_ok, verdicts

pytestmark = pytest.mark.respx(assert_all_called=False)

runner = CliRunner()
WITH_LINK = 'Acme | Senior Backend Engineer | Berlin | REMOTE | Python<p><a href="https://acme.example/jobs/1">https://acme.example/jobs/1</a>'
NO_LINK = "Beta | Backend Engineer | Paris | REMOTE | Go"


@pytest.fixture(autouse=True)
def cache_in_tmp(tmp_path, monkeypatch):
    monkeypatch.setattr(urlscan, "DEFAULT_CACHE_DIR", tmp_path / "urlscan-cache")


def run(tmp_path, monkeypatch, *args):
    monkeypatch.chdir(tmp_path)
    out = tmp_path / "jobs.json"
    result = runner.invoke(app, ["fetch-hiring", "--out", str(out), "--keep-previous-below", "0", *args])
    return result, (json.loads(out.read_text(encoding="utf-8")) if out.exists() else None)


def urlscan_calls(respx_mock):
    return [c for c in respx_mock.calls if c.request.url.host == "urlscan.io"]


def test_without_the_flag_nothing_is_sent_to_urlscan(respx_mock, tmp_path, monkeypatch):
    mock_threads(respx_mock, [comment(1, WITH_LINK)])
    result, records = run(tmp_path, monkeypatch)
    assert result.exit_code == 0, result.output
    assert records[0]["link_check"] is None and urlscan_calls(respx_mock) == []


def test_with_the_flag_the_links_are_checked_and_stored_in_the_same_file(respx_mock, tmp_path, monkeypatch):
    mock_threads(respx_mock, [comment(1, WITH_LINK), comment(2, NO_LINK)])
    scan_ok(respx_mock)
    result, records = run(tmp_path, monkeypatch, "--check-links")
    assert result.exit_code == 0, result.output
    by_id = {r["comment_id"]: r for r in records}
    assert by_id[1]["link_check"]["status"] == "clean" and by_id[1]["link_check"]["link"] == "https://acme.example/jobs/1"
    assert by_id[2]["link_check"] is None   # no link, nothing to check
    assert "Checked 1 link" in result.output and result.output.index("Wrote 2 jobs") < result.output.index("Checked 1 link")


def test_a_missing_key_leaves_the_links_unchecked_says_so_and_fails(respx_mock, tmp_path, monkeypatch):
    monkeypatch.delenv("URLSCAN_API_KEY", raising=False)
    mock_threads(respx_mock, [comment(1, WITH_LINK)])
    result, records = run(tmp_path, monkeypatch, "--check-links")
    assert result.exit_code == 1
    assert "left unchecked" in result.output and "--allow-unchecked" in result.output and "URLSCAN_API_KEY" in result.output
    assert records is not None and records[0]["link_check"] is None   # the jobs are saved all the same
    assert urlscan_calls(respx_mock) == []


def test_a_missing_key_with_the_override_warns_and_succeeds(respx_mock, tmp_path, monkeypatch):
    monkeypatch.delenv("URLSCAN_API_KEY", raising=False)
    mock_threads(respx_mock, [comment(1, WITH_LINK)])
    result, records = run(tmp_path, monkeypatch, "--check-links", "--allow-unchecked")
    assert result.exit_code == 0, result.output
    assert "WARNING" in result.output and "left unchecked" in result.output
    assert records[0]["link_check"] is None


def test_a_file_with_no_link_needs_no_key_and_no_override(respx_mock, tmp_path, monkeypatch):
    monkeypatch.delenv("URLSCAN_API_KEY", raising=False)
    mock_threads(respx_mock, [comment(1, NO_LINK)])
    result, records = run(tmp_path, monkeypatch, "--check-links")
    assert result.exit_code == 0, result.output
    assert "left unchecked" not in result.output and urlscan_calls(respx_mock) == []


def test_an_empty_key_counts_as_missing(respx_mock, tmp_path, monkeypatch):
    monkeypatch.setenv("URLSCAN_API_KEY", "   ")
    mock_threads(respx_mock, [comment(1, WITH_LINK)])
    result, _ = run(tmp_path, monkeypatch, "--check-links")
    assert result.exit_code == 1 and "left unchecked" in result.output


def test_the_override_without_the_flag_is_an_error(respx_mock, tmp_path, monkeypatch, terminal_mode, plain_help):
    """Typer draws a usage error in a coloured box on a CI runner: the text is read as plain words in both modes (tests/conftest.py)."""
    mock_threads(respx_mock, [comment(1, WITH_LINK)])
    result, records = run(tmp_path, monkeypatch, "--allow-unchecked")
    assert result.exit_code == 2 and "--allow-unchecked only goes with --check-links" in plain_help(result.output)
    assert records is None   # nothing was fetched or written


def test_the_flag_needs_a_file_so_it_does_not_go_with_json(respx_mock, tmp_path, monkeypatch, terminal_mode, plain_help):
    mock_threads(respx_mock, [comment(1, WITH_LINK)])
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["fetch-hiring", "--json", "--check-links", "--keep-previous-below", "0"])
    assert result.exit_code == 2 and "--check-links needs a jobs file, so it cannot be used with --json" in plain_help(result.output)
    assert urlscan_calls(respx_mock) == []


def test_a_link_that_fails_fails_the_run_but_the_file_is_written(respx_mock, tmp_path, monkeypatch):
    mock_threads(respx_mock, [comment(1, WITH_LINK)])
    respx_mock.post(SUBMIT).mock(return_value=httpx.Response(500, json={}))
    result, records = run(tmp_path, monkeypatch, "--check-links")
    assert result.exit_code == 1 and "failed 1" in result.output
    assert records[0]["link_check"] is None


def test_a_removed_scan_is_an_answer_and_the_run_succeeds(respx_mock, tmp_path, monkeypatch):
    mock_threads(respx_mock, [comment(1, WITH_LINK)])
    respx_mock.post(SUBMIT).mock(return_value=httpx.Response(200, json={"uuid": UUID}))
    respx_mock.get(RESULT).mock(return_value=httpx.Response(410))
    result, records = run(tmp_path, monkeypatch, "--check-links")
    assert result.exit_code == 0, result.output
    assert records[0]["link_check"]["status"] == "unknown"


def test_a_rejected_key_stops_the_refresh_with_exit_1_and_the_file_is_written(respx_mock, tmp_path, monkeypatch):
    mock_threads(respx_mock, [comment(1, WITH_LINK)])
    respx_mock.post(SUBMIT).mock(return_value=httpx.Response(401, json={"message": "bad key"}))
    result, records = run(tmp_path, monkeypatch, "--check-links")
    assert result.exit_code == 1 and "rejected the API key" in result.output
    assert records[0]["link_check"] is None and "test-key" not in result.output   # the jobs are saved; the key is never shown


def test_ctrl_c_during_the_check_leaves_the_written_file_and_exits_130(respx_mock, tmp_path, monkeypatch):
    import typer

    from hnradar import cli

    def interrupted(*args):
        raise typer.Exit(130)   # what the shared check does after it saved what it had

    monkeypatch.setattr(cli, "_check_links_file", interrupted)
    mock_threads(respx_mock, [comment(1, WITH_LINK)])
    result, records = run(tmp_path, monkeypatch, "--check-links")
    assert result.exit_code == 130 and records is not None and records[0]["comment_id"] == 1


def test_the_override_does_not_hide_a_failed_link(respx_mock, tmp_path, monkeypatch):
    """The override is about a missing key only: a link that fails still fails the run."""
    mock_threads(respx_mock, [comment(1, WITH_LINK)])
    respx_mock.post(SUBMIT).mock(return_value=httpx.Response(500, json={}))
    result, _ = run(tmp_path, monkeypatch, "--check-links", "--allow-unchecked")
    assert result.exit_code == 1


def test_check_links_and_the_refresh_use_the_same_defaults():
    """4 at a time and up to 180 minutes of waiting for the quota: the numbers `fetch-hiring --check-links` uses are the defaults of `check-links`."""
    from typer.main import get_command

    from hnradar import cli

    defaults = {p.name: p.default for p in get_command(app).commands["check-links"].params}
    assert (defaults["workers"], defaults["max_wait"]) == (cli.LINK_WORKERS, cli.LINK_MAX_WAIT_MINUTES) == (4, 180)


def test_the_refresh_hands_the_written_file_and_those_defaults_to_the_check(respx_mock, tmp_path, monkeypatch):
    from hnradar import cli

    calls = []
    monkeypatch.setattr(cli, "_check_links_file", lambda *args: calls.append(args) or True)
    mock_threads(respx_mock, [comment(1, WITH_LINK)])
    result, _ = run(tmp_path, monkeypatch, "--check-links")
    assert result.exit_code == 0, result.output
    assert calls == [(tmp_path / "jobs.json", None, False, 4, 180)]   # the file just written, no other output, the cache on, the defaults


def test_the_checks_use_the_shared_cache_so_a_second_refresh_sends_nothing(respx_mock, tmp_path, monkeypatch):
    mock_threads(respx_mock, [comment(1, WITH_LINK)])
    submit, _ = scan_ok(respx_mock, verdicts())
    run(tmp_path, monkeypatch, "--check-links")
    run(tmp_path, monkeypatch, "--check-links")
    assert submit.call_count == 1
