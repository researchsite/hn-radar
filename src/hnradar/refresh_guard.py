"""Checks a freshly fetched jobs file before it replaces the one the site uses (the scheduled refresh, `scripts/refresh-data.ps1`).

A hard problem stops the refresh; a note is printed and kept in the report. The checks are about the SHAPE of the data, never about a single record: a record that the
parser reads wrongly is the job of `verify-jobs-parse`, not of a scheduler."""

from collections import Counter

from pydantic import ValidationError

from hnradar.models import Job

MIN_JOBS = 50  # a thread has hundreds of posts; fewer means the fetch or the thread was wrong
MIN_RATIO = 0.8  # inside one month a refresh may lose at most this share of its jobs (posts are rarely deleted)
SHARE_JUMP = 0.10  # a share (no role, Unknown company, no work mode) that grows by more than 10 points: the parser met a new kind of post


def load_jobs(records: object, label: str) -> list[Job]:
    if not isinstance(records, list):
        raise ValueError(f"{label} is not a list of jobs")
    try:
        return [Job.model_validate(r) for r in records]
    except ValidationError as exc:
        raise ValueError(f"{label} has a record that is not a job: {exc.errors()[0]['loc']}") from exc


def newest_month(jobs: list[Job]) -> str | None:
    months = [j.month for j in jobs if j.month]
    return max(months) if months else None


def _share(jobs: list[Job], test) -> float:
    return sum(1 for j in jobs if test(j)) / len(jobs) if jobs else 0.0


def check_refresh(new: list[Job], current: list[Job], *, min_jobs: int = MIN_JOBS, min_ratio: float = MIN_RATIO) -> tuple[list[str], list[str]]:
    """(problems, notes). No problem means the new file may replace the current one."""
    problems: list[str] = []
    notes: list[str] = []
    if len(new) < min_jobs:
        problems.append(f"the new file has {len(new)} jobs, fewer than {min_jobs}: the fetch or the thread is wrong")
    duplicated = [i for i, n in Counter(j.comment_id for j in new).items() if n > 1]
    if duplicated:
        problems.append(f"{len(duplicated)} comment ids appear more than once (first: {duplicated[0]})")
    if not current:
        notes.append("there is no current file to compare with")
        return problems, notes

    new_month, current_month = newest_month(new), newest_month(current)
    if new_month is None:
        problems.append("no job of the new file has a month: the thread title was not read")
    elif current_month and new_month < current_month:
        problems.append(f"the new file's newest month {new_month} is older than the current {current_month}: an old thread was fetched")
    elif current_month and new_month > current_month:
        notes.append(f"a new month: {current_month} -> {new_month}; the job count is not compared (the old thread may have been dropped on purpose)")
    else:
        # Only the newest month is compared: the thin-thread rule (`fetch-hiring --keep-previous-below`) drops last month's jobs on purpose once the newest thread is thick enough.
        new_now = sum(1 for j in new if j.month == new_month)
        current_now = sum(1 for j in current if j.month == new_month)
        if new_now < min_ratio * current_now:
            problems.append(f"{new_now} jobs of month {new_month} against {current_now} in the current file: a loss of more than {round((1 - min_ratio) * 100)}%")
        dropped = len(current) - current_now - (len(new) - new_now)
        if dropped > 0:
            notes.append(f"{dropped} jobs of earlier months left the file: the newest thread is thick enough on its own")

    for label, test in (
        ("no role", lambda j: j.role is None),
        ("company Unknown", lambda j: j.company == "Unknown"),
        ("work mode not stated", lambda j: j.work_mode is None),
    ):
        before, after = _share(current, test), _share(new, test)
        if after - before > SHARE_JUMP:
            notes.append(f"the share with {label} grew from {before:.0%} to {after:.0%}: read the new posts before you build on this file (the parser may have met a new kind of post)")
    return problems, notes
