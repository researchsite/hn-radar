"""The link check cannot be forgotten at build time (issue 137): the index build stops when a file with links has no, or too few, link checks. Offline."""

import importlib.util
import json
from pathlib import Path

import pytest

from hnradar.links import MAX_UNCHECKED_PERCENT, LinkCoverage, link_coverage
from hnradar.models import Job, LinkCheck

SCRIPT = Path(__file__).resolve().parents[1] / "site" / "tools" / "build_careers_index.py"
spec = importlib.util.spec_from_file_location("build_careers_index_137", SCRIPT)
bci = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bci)

LINK = "https://acme.example/jobs/1"


def check(link=LINK, status="clean", **extra):
    return LinkCheck(status=status, source="urlscan", checked_at="2026-12-02T08:00:00+00:00", link=link, **extra)


def job(i, url=LINK, link_check="same"):
    """A job with a link; `link_check` is "same" (a check of that link), None (never checked), or a LinkCheck."""
    if link_check == "same" and url:
        link_check = check(url)
    elif link_check == "same":
        link_check = None
    return Job(comment_id=i, company=f"Co{i}", raw_text="x", url=url, link_check=link_check)


def jobs_with(total, missing, **kw):
    return [job(i + 1, link_check=None) if i < missing else job(i + 1) for i in range(total)]


# ---- the count ----


def test_a_file_with_no_link_has_nothing_to_check():
    cov = link_coverage([job(1, url=None), job(2, url=None)])
    assert (cov.with_link, cov.checked, cov.missing, cov.enough) == (0, 0, 0, True)
    assert link_coverage([]).enough is True


def test_every_link_checked_is_enough_and_missing_is_zero():
    cov = link_coverage([job(1), job(2), job(3)])
    assert (cov.with_link, cov.checked, cov.missing, cov.enough) == (3, 3, 0, True)


def test_a_job_without_a_link_is_not_counted_even_when_it_has_a_check():
    cov = link_coverage([job(1), job(2, url=None, link_check=check())])
    assert (cov.with_link, cov.checked) == (1, 1)


@pytest.mark.parametrize("status", ["clean", "suspicious", "malicious", "unknown"])
def test_a_check_of_any_status_counts_as_checked_an_unknown_answer_is_an_answer(status):
    assert link_coverage([job(1, link_check=check(status=status, reason="why" if status == "unknown" else None))]).checked == 1


def test_a_check_about_another_link_does_not_count():
    """The check of an old link must not hide that the job's own link was never checked."""
    cov = link_coverage([job(1, url="https://acme.example/jobs/2", link_check=check(link="https://acme.example/jobs/1"))])
    assert (cov.with_link, cov.checked, cov.missing) == (1, 0, 1)


def test_a_link_that_cannot_be_sent_counts_as_missing_and_is_not_an_error():
    cov = link_coverage([job(1, url="mailto:jobs@acme.example", link_check=None), job(2, url="ftp://acme.example/x", link_check=None)])
    assert (cov.with_link, cov.missing) == (2, 2)


def test_the_same_link_with_a_tracking_query_still_counts_as_checked():
    cov = link_coverage([job(1, url=LINK + "?utm_source=hn", link_check=check(link=LINK))])
    assert cov.checked == 1


def test_a_job_id_in_the_query_is_part_of_the_link():
    cov = link_coverage([job(1, url="https://boards.example/acme?gh_jid=123", link_check=check(link="https://boards.example/acme?gh_jid=124"))])
    assert cov.checked == 0


# ---- the limit: at most 5% of the links may be unchecked (exactly at it, and over it) ----


@pytest.mark.parametrize("total, missing", [(20, 1), (40, 2), (100, 5), (260, 13), (278, 13), (1, 0)])
def test_exactly_at_the_limit_or_under_it_is_enough(total, missing):
    assert link_coverage(jobs_with(total, missing)).enough is True


@pytest.mark.parametrize("total, missing", [(19, 1), (20, 2), (100, 6), (260, 14), (278, 14), (1, 1), (2, 1)])
def test_one_over_the_limit_is_not_enough(total, missing):
    assert link_coverage(jobs_with(total, missing)).enough is False


def test_the_limit_is_five_percent():
    assert MAX_UNCHECKED_PERCENT == 5


def test_the_numbers_are_those_of_the_dataclass():
    assert LinkCoverage(with_link=20, checked=19).enough is True
    assert LinkCoverage(with_link=20, checked=18).missing == 2


# ---- the guard of the index build ----


def test_the_guard_says_nothing_when_nothing_needs_checking_or_everything_is_checked():
    assert bci.check_link_coverage([job(1, url=None)]) == []
    assert bci.check_link_coverage([job(1), job(2)]) == []


def test_the_guard_notes_a_few_missing_checks_within_the_limit():
    notes = bci.check_link_coverage(jobs_with(20, 1))
    assert len(notes) == 1 and "1 of 20 links have no link check" in notes[0] and "5%" in notes[0] and "WARNING" not in notes[0]


def test_the_guard_stops_a_file_that_was_never_checked_and_says_what_to_run():
    with pytest.raises(bci.IndexBuildError) as caught:
        bci.check_link_coverage(jobs_with(278, 278))
    text = str(caught.value)
    assert "278 of 278 links have no link check" in text
    assert "hnradar check-links" in text and "--allow-unchecked" in text
    assert "at most 5% may be missing" in text   # the limit is said, so the person knows how far off they are


def test_the_guard_stops_one_over_the_limit_and_allows_exactly_at_it():
    assert bci.check_link_coverage(jobs_with(20, 1))
    with pytest.raises(bci.IndexBuildError):
        bci.check_link_coverage(jobs_with(19, 1))


def test_the_override_lets_it_build_and_says_so_loudly():
    notes = bci.check_link_coverage(jobs_with(278, 278), allow_unchecked=True)
    assert len(notes) == 1
    assert notes[0].startswith("WARNING") and "278 of 278 links have no link check" in notes[0] and "--allow-unchecked" in notes[0]


def test_the_override_is_not_mentioned_when_it_was_not_needed():
    assert bci.check_link_coverage([job(1), job(2)], allow_unchecked=True) == []
    notes = bci.check_link_coverage(jobs_with(20, 1), allow_unchecked=True)
    assert len(notes) == 1 and "WARNING" not in notes[0]


def test_the_message_counts_the_checks_that_belong_to_another_link_as_missing():
    stale = [job(i + 1, url="https://acme.example/jobs/2", link_check=check(link="https://acme.example/jobs/1")) for i in range(10)]
    with pytest.raises(bci.IndexBuildError, match="10 of 10 links have no link check"):
        bci.check_link_coverage(stale)


# ---- main: the guard runs before anything is built ----


def _write(tmp_path, jobs):
    path = tmp_path / "jobs.json"
    path.write_text(json.dumps([j.model_dump() for j in jobs]), encoding="utf-8")
    return path


@pytest.fixture
def built(monkeypatch):
    calls = []
    monkeypatch.setattr(bci, "build", lambda jobs_path, out_dir, *a, **k: calls.append((jobs_path, out_dir)) or 7)
    return calls


def test_main_stops_before_building_when_the_checks_are_missing(tmp_path, built, capsys):
    path = _write(tmp_path, jobs_with(30, 30))
    assert bci.main(["--jobs", str(path), "--out", str(tmp_path / "pagefind")]) == 1
    err = capsys.readouterr().err
    assert err.startswith("Error: 30 of 30 links have no link check") and "hnradar check-links" in err
    assert built == []   # nothing was built, so the old index stays


def test_main_builds_with_the_override_and_warns_on_stderr(tmp_path, built, capsys):
    path = _write(tmp_path, jobs_with(30, 30))
    assert bci.main(["--jobs", str(path), "--out", str(tmp_path / "pagefind"), "--allow-unchecked"]) == 0
    captured = capsys.readouterr()
    assert captured.err.startswith("WARNING: 30 of 30 links have no link check")
    assert "Indexed 7 jobs" in captured.out and len(built) == 1


def test_main_builds_a_fully_checked_file_without_a_word_about_it(tmp_path, built, capsys):
    path = _write(tmp_path, jobs_with(30, 0))
    assert bci.main(["--jobs", str(path), "--out", str(tmp_path / "pagefind")]) == 0
    assert capsys.readouterr().err == "" and len(built) == 1


def test_main_builds_a_file_with_no_links_without_the_override(tmp_path, built, capsys):
    path = _write(tmp_path, [job(i + 1, url=None) for i in range(5)])
    assert bci.main(["--jobs", str(path), "--out", str(tmp_path / "pagefind")]) == 0
    assert capsys.readouterr().err == "" and len(built) == 1


def test_main_notes_a_few_missing_checks_and_still_builds(tmp_path, built, capsys):
    path = _write(tmp_path, jobs_with(40, 2))
    assert bci.main(["--jobs", str(path), "--out", str(tmp_path / "pagefind")]) == 0
    assert "2 of 40 links have no link check" in capsys.readouterr().err


def test_a_file_that_cannot_be_read_is_still_the_loaders_error_not_the_guards(tmp_path, built, capsys):
    assert bci.main(["--jobs", str(tmp_path / "missing.json"), "--out", str(tmp_path / "pagefind")]) == 1
    assert "link check" not in capsys.readouterr().err and built == []
