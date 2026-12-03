"""The shape checks of a scheduled refresh (`hnradar check-refresh`)."""

import json

import pytest
from typer.testing import CliRunner

from hnradar.cli import app
from hnradar.models import Job
from hnradar.refresh_guard import MIN_JOBS, check_refresh, load_jobs, newest_month

runner = CliRunner()


def make(n, month="2026-12", *, start=1, role="Engineer", company="Acme", work_mode="remote"):
    return [Job(comment_id=start + i, company=company, role=role, work_mode=work_mode, raw_text="x", month=month, thread_id=1) for i in range(n)]


def test_a_normal_refresh_of_the_same_month_passes():
    problems, notes = check_refresh(make(140), make(135))
    assert problems == [] and notes == []


def test_exactly_at_the_minimum_passes_and_one_below_fails():
    assert check_refresh(make(MIN_JOBS), [])[0] == []
    assert "fewer than 50" in check_refresh(make(MIN_JOBS - 1), [])[0][0]


def test_an_empty_new_file_fails():
    assert check_refresh([], make(100))[0]


def test_exactly_at_the_ratio_passes_and_one_below_fails():
    assert check_refresh(make(80), make(100))[0] == []  # 80% is the floor
    assert "only 79 of the 100 jobs" in check_refresh(make(79), make(100))[0][0]


def test_the_thin_thread_rule_dropping_last_month_is_a_note_not_an_error():
    """The case the first dry run found: December reached 150 jobs, so fetch-hiring no longer adds November (358 -> 150)."""
    current = make(135, "2026-12") + make(223, "2026-11", start=1000)
    problems, notes = check_refresh(make(150, "2026-12"), current)
    assert problems == []
    assert "223 jobs of earlier months left the file" in notes[0]


def test_dropping_last_month_does_not_hide_a_loss_in_the_newest_month():
    current = make(135, "2026-12") + make(223, "2026-11", start=1000)
    problems, _ = check_refresh(make(100, "2026-12"), current)  # 100 of 135 is below the 80% floor
    assert "only 100 of the 135 jobs" in problems[0]


def test_the_dropped_count_is_by_identity_not_by_month_totals():
    """Review finding (round 2): earlier-month jobs that are NEW in the new file were subtracted from the count of those that left."""
    current = make(135, "2026-12") + make(200, "2026-11", start=1000)
    kept_nov = make(50, "2026-11", start=1000)  # 50 of the 200 November jobs stay, 150 leave
    new_nov = make(30, "2026-11", start=9000)  # 30 November jobs the current file never had
    problems, notes = check_refresh(make(140, "2026-12") + kept_nov + new_nov, current)
    assert problems == []
    assert "150 jobs of earlier months left the file" in notes[0]  # the old count said 120


def test_no_earlier_month_left_means_no_note():
    current = make(100, "2026-12") + make(10, "2026-11", start=1000)
    assert check_refresh(make(100, "2026-12") + make(10, "2026-11", start=1000) + make(5, "2026-11", start=9000), current) == ([], [])


def test_keeping_last_month_says_nothing_about_dropping():
    current = make(100, "2026-12") + make(200, "2026-11", start=1000)
    assert check_refresh(make(110, "2026-12") + make(200, "2026-11", start=1000), current) == ([], [])


def test_different_posts_with_the_same_count_are_refused():
    """The count alone passed a fetch that returned other posts: every current job of the month gone."""
    problems, _ = check_refresh(make(100, start=5000), make(100))
    assert "only 0 of the 100 jobs" in problems[0]


def test_a_job_that_is_a_loss_only_by_identity_counts_at_the_edge():
    new = make(80) + make(20, start=7000)  # 80 of the current 100 ids kept, 20 new: exactly the floor
    assert check_refresh(new, make(100))[0] == []
    new = make(79) + make(21, start=7000)
    assert check_refresh(new, make(100))[0]


def test_a_current_file_without_months_is_still_compared_by_identity():
    old = make(300, None)
    problems, notes = check_refresh(make(50, "2026-12"), old)  # 50 jobs cannot replace 300
    assert "only 50 of the 300 jobs" in problems[0]
    assert any("no months" in n for n in notes)
    assert check_refresh(make(300, "2026-12"), old)[0] == []


def test_a_first_refresh_with_no_month_is_refused_too():
    problems, _ = check_refresh(make(60, None), [])
    assert "no job of the new file has a month" in problems[0]


def test_a_new_month_may_have_fewer_jobs_and_says_so():
    problems, notes = check_refresh(make(200, "2027-01"), make(358, "2026-12"))
    assert problems == []
    assert "a new month: 2026-12 -> 2027-01" in notes[0]


def test_an_older_thread_is_refused():
    problems, _ = check_refresh(make(200, "2026-11"), make(200, "2026-12"))
    assert "older than the current 2026-12" in problems[0]


def test_a_file_with_no_month_is_refused():
    problems, _ = check_refresh(make(100, None), make(100))
    assert "no job of the new file has a month" in problems[0]


def test_a_duplicate_comment_id_is_refused():
    jobs = make(100)
    jobs[5].comment_id = jobs[4].comment_id
    assert "appear more than once" in check_refresh(jobs, [])[0][0]


def test_a_growing_share_of_no_role_is_a_note_not_an_error():
    problems, notes = check_refresh(make(100, role=None), make(100))
    assert problems == []
    assert "no role grew from 0% to 100%" in notes[0]


def test_a_share_that_grows_by_exactly_ten_points_is_quiet():
    new = make(90) + make(10, start=1000, role=None)
    assert check_refresh(new, make(100))[1] == []


def test_no_current_file_is_a_note():
    problems, notes = check_refresh(make(100), [])
    assert problems == [] and "no current file" in notes[0]


def test_load_jobs_refuses_a_wrong_shape():
    with pytest.raises(ValueError, match="not a list"):
        load_jobs({"a": 1}, "the new file")
    with pytest.raises(ValueError, match="not a job"):
        load_jobs([{"comment_id": "x"}], "the new file")


def test_newest_month_ignores_jobs_without_one():
    assert newest_month(make(2, None)) is None
    assert newest_month(make(1, "2026-11") + make(1, "2026-12", start=9)) == "2026-12"


def write(path, jobs):
    path.write_text(json.dumps([j.model_dump() for j in jobs]), encoding="utf-8")
    return str(path)


def test_cli_ok_exits_0(tmp_path):
    result = runner.invoke(app, ["check-refresh", write(tmp_path / "new.json", make(140)), "--current", write(tmp_path / "cur.json", make(135))])
    assert result.exit_code == 0, result.output
    assert "OK: the new file may replace" in result.output


def test_cli_a_problem_exits_1_with_the_reason(tmp_path):
    result = runner.invoke(app, ["check-refresh", write(tmp_path / "new.json", make(60)), "--current", write(tmp_path / "cur.json", make(135))])
    assert result.exit_code == 1
    assert "loss of more than 20%" in result.output


def test_cli_no_current_file_is_fine(tmp_path):
    result = runner.invoke(app, ["check-refresh", write(tmp_path / "new.json", make(100)), "--current", str(tmp_path / "missing.json")])
    assert result.exit_code == 0, result.output


@pytest.mark.parametrize("content", ["", "not json", "{}", '[{"comment_id": "x"}]', "[" * 5000])
def test_cli_a_bad_new_file_is_an_error_not_a_traceback(tmp_path, content):
    bad = tmp_path / "bad.json"
    bad.write_text(content, encoding="utf-8")
    result = runner.invoke(app, ["check-refresh", str(bad), "--current", str(tmp_path / "none.json")])
    assert result.exit_code == 1
    assert result.exception is None or isinstance(result.exception, SystemExit)


def test_cli_a_missing_new_file_is_an_error(tmp_path):
    result = runner.invoke(app, ["check-refresh", str(tmp_path / "nope.json")])
    assert result.exit_code == 1 and "not found" in result.output


def test_cli_a_bad_current_file_is_an_error(tmp_path):
    cur = tmp_path / "cur.json"
    cur.write_text("not json", encoding="utf-8")
    result = runner.invoke(app, ["check-refresh", write(tmp_path / "new.json", make(100)), "--current", str(cur)])
    assert result.exit_code == 1
