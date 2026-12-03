"""Running the link check over a list of jobs (issue 27). There is no network code here: the check itself is passed in
(`hnradar.sources.urlscan.check_link`), so this is plain logic that is tested with a fake one."""

import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field

from hnradar.models import Job, LinkCheck
from hnradar.sources.urlscan import Cancelled, KeyRejectedError, RateLimitError, UrlscanError, normalize_link

# A file is "checked enough" when at most this share of its links has no link check (issue 137). A few links never get one (urlscan will not scan a site,
# a link that cannot be sent), so a missing check or two must not block a publish; a run that was forgotten (every link unchecked) must.
MAX_UNCHECKED_PERCENT = 5


def is_checked_link(job: Job) -> bool:
    """True when the job's saved link check is about the link the job has now."""
    if job.link_check is None:
        return False
    try:
        return job.link_check.link == normalize_link(job.url)  # no link (None or empty) is refused by normalize_link, so the check is of no link
    except UrlscanError:
        return False


@dataclass(frozen=True)
class LinkCoverage:
    with_link: int  # jobs that have a link
    checked: int  # of those, the ones with a check of that very link (any status: an `unknown` answer is an answer)

    @property
    def missing(self) -> int:
        return self.with_link - self.checked

    @property
    def enough(self) -> bool:
        return self.missing * 100 <= self.with_link * MAX_UNCHECKED_PERCENT


def link_coverage(jobs: list[Job]) -> LinkCoverage:
    with_link = [j for j in jobs if j.url]
    return LinkCoverage(with_link=len(with_link), checked=sum(1 for j in with_link if is_checked_link(j)))


@dataclass
class LinkReport:
    checked: dict[int, LinkCheck] = field(default_factory=dict)  # by comment_id
    failed: dict[int, str] = field(default_factory=dict)  # comment_id -> why this one link could not be checked
    stopped: str | None = None  # why the whole run ended early (rate limit, rejected key), if it did
    not_run: int = 0  # jobs that were not checked because the run stopped or was interrupted
    interrupted: bool = False  # Ctrl-C: the checks not started were cancelled, the ones running finished


def check_jobs(
    jobs: list[Job],
    check: Callable[[str], LinkCheck],
    *,
    workers: int = 4,
    on_done: Callable[[Job, "LinkCheck | UrlscanError"], None] | None = None,
    on_interrupt: Callable[[], None] | None = None,
) -> LinkReport:
    """Check the link of every job that has one. Jobs that share a link (ignoring query and fragment) are checked once. One link that fails is
    reported and the others go on; a rate limit or a rejected key ends the run, because every later link would fail the same way. `on_done` is
    called once per job, from the calling thread. A bug in `check` (any error that is not a UrlscanError) is not swallowed and stops the links not
    yet started. On Ctrl-C the links not yet started are cancelled (they are never sent), the checks already running finish, and what was
    checked is returned with `interrupted` set."""
    report = LinkReport()
    groups: dict[str, list[Job]] = {}
    for job in jobs:
        if not job.url:
            continue
        try:
            groups.setdefault(normalize_link(job.url), []).append(job)
        except UrlscanError as exc:  # a link that cannot be sent is this job's failure, not the run's
            report.failed[job.comment_id] = str(exc)
            if on_done:
                on_done(job, exc)

    stop = threading.Event()

    def run(group: list[Job]):
        if stop.is_set():
            return None, None
        try:
            return check(group[0].url), None
        except (RateLimitError, KeyRejectedError) as exc:
            stop.set()
            return None, exc
        except Cancelled:  # Ctrl-C while the check was waiting for the quota: not run, and not a failure of the link
            return None, None
        except UrlscanError as exc:
            return None, exc
        except Exception:
            stop.set()  # a bug: the links that have not started must not go on being sent
            raise

    def record(group: list[Job], result: LinkCheck | None, error: UrlscanError | None) -> None:
        if result is None and error is None:
            report.not_run += len(group)
        elif isinstance(error, (RateLimitError, KeyRejectedError)):
            report.stopped = report.stopped or str(error)
            report.not_run += len(group)
        elif error is not None:
            for job in group:
                if job.comment_id in report.failed:  # recording can be interrupted half way through a group and is then done again
                    continue
                report.failed[job.comment_id] = str(error)
                if on_done:
                    on_done(job, error)
        else:
            for job in group:
                if job.comment_id in report.checked:
                    continue
                report.checked[job.comment_id] = result
                if on_done:
                    on_done(job, result)

    pool = ThreadPoolExecutor(max_workers=workers)
    futures = {pool.submit(run, group): group for group in groups.values()}
    seen = set()
    try:
        for future in as_completed(futures):
            record(futures[future], *future.result())
            seen.add(future)  # only once every job of the group is recorded: after an interrupt in the middle, the rest is recorded in the recovery below
    except KeyboardInterrupt:
        report.interrupted = True
        stop.set()
        for future in futures:
            future.cancel()  # a check that has not started is never sent
        if on_interrupt:
            on_interrupt()
    except BaseException:
        stop.set()
        for future in futures:
            future.cancel()
        raise
    finally:
        pool.shutdown(wait=True)  # only the checks already running are waited for

    if report.interrupted:
        for future, group in futures.items():
            if future in seen:
                continue
            if future.cancelled():
                report.not_run += len(group)
            else:  # it was running when the interrupt came and has finished since: keep it
                try:
                    record(group, *future.result())
                except Exception:
                    report.not_run += len(group)
    return report
