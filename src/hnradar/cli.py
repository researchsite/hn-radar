import json
import os
import sys
import tempfile
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated

import httpx
import typer

from hnradar.closed import closing_reply_id, opens_with_closing_notice
from hnradar.draft.write import write_draft
from hnradar.links import check_jobs, is_checked_link
from hnradar.match import TOP_MATCHES, top_matches
from hnradar.models import Job, LinkCheck, MatchResult, Profile
from hnradar.parse import is_candidate_profile, is_empty_post, is_remark, parse_comment, previous_thread, thread_month
from hnradar import radar as radar_mod
from hnradar import refresh_guard
from hnradar.pulse.cluster import MIN_COMMENTS, PulseError, cluster
from hnradar.quota import QuotaGate, with_quota
from hnradar.showhn import build_result, normalize_domain
from hnradar.steps import save_profile, cited_bug, find_story, repo_for_match, story_children
from hnradar.sources import github, hn, ollama, urlscan

DRAFT_MATCHES = 10  # best matches tried, in order, until one has a Show HN with a cited bug
app = typer.Typer(help="HN Radar", no_args_is_help=True)

LINK_WORKERS = 4  # `check-links` defaults, also used by `fetch-hiring --check-links`
LINK_MAX_WAIT_MINUTES = 180


def _make_output_safe() -> None:
    """Issue 140: post text holds characters a Windows console encoding cannot write (cp1252 has no arrow), and with stdout redirected to a file a command exited 1 after its file was
    written. A character the stream cannot hold is replaced with "?" instead. A file written with encoding utf-8 keeps the raw text; a stream with no encoding to change is left alone."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(errors="replace")
            except (ValueError, OSError):  # a closed or detached stream: nothing to protect
                pass


@app.callback()
def _root() -> None:
    """HN Radar."""
    _make_output_safe()


@app.command("fetch-hiring")
def fetch_hiring(
    limit: Annotated[int | None, typer.Option(min=0, help="Max number of jobs to keep (a quick test of the newest thread: the previous month is not added).")] = None,
    out: Annotated[
        Path | None,
        typer.Option(help="Output JSON file (default data/jobs.json; with --json only written if given)."),
    ] = None,
    json_output: Annotated[bool, typer.Option("--json", help="Print jobs as JSON to stdout instead of a table.")] = False,
    keep_previous_below: Annotated[
        int,
        typer.Option(
            "--keep-previous-below",
            min=0,
            help="Also keep the previous month's jobs while the newest thread has fewer than this many jobs (0 turns it off).",
        ),
    ] = 150,
    check_links_after: Annotated[
        bool,
        typer.Option(
            "--check-links",
            help="After the jobs are written, check their links with urlscan.io, as `check-links` does (needs URLSCAN_API_KEY; the first run on a month takes hours).",
        ),
    ] = False,
    allow_unchecked: Annotated[
        bool,
        typer.Option("--allow-unchecked", help="With --check-links: go on without error when there is no API key and the links stay unchecked (it is said in the output)."),
    ] = False,
) -> None:
    """Fetch the latest 'Ask HN: Who is hiring?' thread, write parsed jobs as JSON and print a table."""
    if allow_unchecked and not check_links_after:
        raise typer.BadParameter("--allow-unchecked only goes with --check-links")
    if check_links_after and json_output:
        raise typer.BadParameter("--check-links needs a jobs file, so it cannot be used with --json")
    previous_story = None
    notes: list[str] = []
    try:
        stories = hn.find_hiring_stories()
        story = stories[0]
        comments = hn.top_level_comments(hn.fetch_item(story["id"]))
        if limit is not None:
            comments = comments[:limit]
        jobs, skipped, empty, remarks = _jobs_from_thread(story, comments)
        newest_count, previous_count = len(jobs), 0
        if limit is None and 0 < keep_previous_below and newest_count < keep_previous_below:
            previous_story, why = previous_thread(stories)
            if previous_story is None:
                notes.append(f"Wrote the newest thread only: {why}.")
            else:
                if previous_story["id"] is None:  # listed with a bad id: fine until it is the one to fetch
                    raise hn.HNError(f"the previous thread ({_terminal_safe(previous_story['title'])}) has no positive numeric id")
                if why:
                    notes.append(f"Note: {why}.")
                older, older_skipped, older_empty, older_remarks = _jobs_from_thread(previous_story, hn.top_level_comments(hn.fetch_item(previous_story["id"])))
                seen = {j.comment_id for j in jobs}
                older = [j for j in older if j.comment_id not in seen]  # a post in both threads stays once, the newest thread's copy
                jobs, skipped, empty, remarks, previous_count = jobs + older, skipped + older_skipped, empty + older_empty, remarks + older_remarks, len(older)
    except (hn.HNError, httpx.HTTPError) as exc:  # HNError covers non-JSON responses; any failure here, the previous thread included, writes no file
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(1) from exc

    records = [j.model_dump() for j in jobs]
    target = out if out is not None else (None if json_output else Path("data/jobs.json"))
    if target is not None:
        target.parent.mkdir(parents=True, exist_ok=True)
        # errors="replace": a lone surrogate in post text (Algolia can send one as an escape) cannot be written as UTF-8 and failed the whole write (issue 140); only that invalid character becomes "?"
        with target.open("w", encoding="utf-8", errors="replace") as handle:
            handle.write(json.dumps(records, indent=2, ensure_ascii=False) + "\n")

    skipped_note = f"Skipped {skipped} candidate {'profile' if skipped == 1 else 'profiles'}"
    empty_note = f"Skipped {empty} {'post' if empty == 1 else 'posts'} with almost no text"
    remark_note = f"Skipped {remarks} {'remark' if remarks == 1 else 'remarks'} that {'is not a job post' if remarks == 1 else 'are not job posts'}"
    if json_output:
        # ensure_ascii escapes every non-ASCII character (incl. C1 controls such as U+009B) on stdout.
        typer.echo(json.dumps(records, indent=2, ensure_ascii=True))
        if skipped:
            typer.echo(skipped_note, err=True)  # stderr keeps stdout valid JSON
        if empty:
            typer.echo(empty_note, err=True)
        if remarks:
            typer.echo(remark_note, err=True)
        for note in notes:
            typer.echo(note, err=True)
        return

    if previous_story is not None:
        typer.echo(
            f'Wrote {len(jobs)} jobs from "{_terminal_safe(story["title"])}" ({newest_count} jobs, fewer than {keep_previous_below}) '
            f'and "{_terminal_safe(previous_story["title"])}" ({previous_count} jobs) to {target}'
        )
    else:
        typer.echo(f'Wrote {len(jobs)} jobs from "{_terminal_safe(story["title"])}" to {target}')
    for note in notes:
        typer.echo(note, err=True)
    if skipped:
        typer.echo(skipped_note)
    if empty:
        typer.echo(empty_note)
    if remarks:
        typer.echo(remark_note)
    for j in jobs:
        typer.echo(f"{_terminal_safe(j.company)} | {_terminal_safe(j.role) or '-'} | {_remote_label(j.remote, j.work_mode)}")
    if check_links_after and not _check_links_file(target, None, False, LINK_WORKERS, LINK_MAX_WAIT_MINUTES):  # issue 137: the check is part of the refresh
        if not allow_unchecked:
            typer.echo(
                "Error: the links were left unchecked. Set URLSCAN_API_KEY and run `hnradar check-links`, or add --allow-unchecked to go on without the checks.", err=True
            )
            raise typer.Exit(1)
        typer.echo("WARNING: the links were left unchecked (--allow-unchecked): run `hnradar check-links` before you build the site.", err=True)


@app.command("check-refresh")
def check_refresh_command(
    new_file: Annotated[Path, typer.Argument(help="The freshly fetched jobs file.")],
    current_file: Annotated[Path, typer.Option("--current", help="The jobs file the site uses now (none yet is fine).")] = Path("data/jobs.json"),
    min_jobs: Annotated[int, typer.Option("--min-jobs", min=1, help="Fewer jobs than this in the new file is an error.")] = refresh_guard.MIN_JOBS,
    min_ratio: Annotated[float, typer.Option("--min-ratio", min=0.0, max=1.0, help="Inside one month the new file must keep at least this share of the current jobs.")] = refresh_guard.MIN_RATIO,
) -> None:
    """Check a fetched jobs file before it replaces the current one (the scheduled refresh). Exit 0: it may; exit 1: it must not (the reasons are printed)."""
    try:
        new = refresh_guard.load_jobs(_read_json_file(new_file, "new jobs file", "Run `hnradar fetch-hiring --out` first."), "the new file")
        if current_file.exists():
            current = refresh_guard.load_jobs(_read_json_file(current_file, "current jobs file", ""), "the current file")
        else:
            current = []
    except ValueError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(1) from exc
    problems, notes = refresh_guard.check_refresh(new, current, min_jobs=min_jobs, min_ratio=min_ratio)
    typer.echo(f"New file: {len(new)} jobs, newest month {refresh_guard.newest_month(new) or 'none'}. Current file: {len(current)} jobs, newest month {refresh_guard.newest_month(current) or 'none'}.")
    for note in notes:
        typer.echo(f"Note: {note}")
    for problem in problems:
        typer.echo(f"Error: {problem}", err=True)
    if problems:
        raise typer.Exit(1)
    typer.echo("OK: the new file may replace the current one.")


# Accounts of Hacker News moderators. They write notes in the thread (about the front page, the rules), never job posts, so a comment by one of them is a remark whatever it says:
# a rule on the words could not tell their note from a job that mentions the front page (the review of #145 found both holes).
MODERATOR_ACCOUNTS = frozenset({"dang", "tomhow", "sctb"})


def _jobs_from_thread(story: dict, comments: list[dict]) -> tuple[list[Job], int, int, int]:
    """The jobs of one thread, each stamped with that thread's month and story id, how many candidate profiles were skipped, how many
    posts with almost no text (issue 115), and how many comments that are remarks and not job posts (issue 135)."""
    month = thread_month(story["title"])
    jobs: list[Job] = []
    skipped = empty = remarks = 0
    for c in comments:
        if str(c.get("author") or "").lower() in MODERATOR_ACCOUNTS:
            remarks += 1
            continue
        job = parse_comment(int(c["id"]), c["text"])
        if is_candidate_profile(job.raw_text):  # a person offering themselves, not a job
            skipped += 1
            continue
        if is_remark(job.raw_text):  # about the thread or the market, or says it is not hiring
            remarks += 1
            continue
        if is_empty_post(job):  # a comment of a word or a dot, not a job
            empty += 1
            continue
        closed_id = closing_reply_id(c)
        if closed_id is None and opens_with_closing_notice(job.raw_text):  # the poster put the notice on the post itself
            closed_id = job.comment_id
        if closed_id is not None:
            job.closed, job.closed_comment_id = True, closed_id
        job.month, job.thread_id = month, int(story["id"])
        jobs.append(job)
    return jobs, skipped, empty, remarks


def _terminal_safe(text: str | None) -> str:
    """Post text is attacker-controlled: replace control characters (ESC, BEL, CR, C1...) with spaces and
    drop format characters (bidirectional overrides like U+202E, zero-width) before printing."""
    if not text:
        return ""
    kept = (" " if unicodedata.category(c) == "Cc" else c for c in text if unicodedata.category(c) != "Cf")
    return " ".join("".join(kept).split())


def _remote_label(remote: bool | None, work_mode: str | None = None) -> str:
    if work_mode == "hybrid":
        return "hybrid"
    return "?" if remote is None else ("yes" if remote else "no")


@app.command("showhn")
def showhn(
    company: Annotated[str, typer.Argument(help="Company name to look up.")],
    domain: Annotated[
        str | None,
        typer.Option(help="Company domain, e.g. acme.com. Also searches stories whose URL contains it."),
    ] = None,
    json_output: Annotated[bool, typer.Option("--json", help="Print the result as JSON.")] = False,
) -> None:
    """Find candidate Show HN stories for a company (at most 5, domain matches first).

    A domain match means the story links to that domain, not that the company posted it.
    A platform domain (github.com, a job board, ...) is flagged as low confidence.
    """
    company = company.strip()
    try:
        if not company:
            raise ValueError("Company name must not be empty")
        wanted = normalize_domain(domain) if domain is not None else None  # validate before any network call
        found = hn.search_show_hn(company, domain=wanted)
        result = build_result(company, wanted, found["hits"], found["total_hits"])
    except ValueError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(1) from exc
    except (hn.HNError, httpx.HTTPError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(1) from exc

    if json_output:
        # ensure_ascii escapes every non-ASCII character (incl. C1 controls such as U+009B) on stdout.
        typer.echo(json.dumps(result.model_dump(), indent=2, ensure_ascii=True))
        return

    typer.echo(f'Show HN candidates for "{_terminal_safe(company)}": {len(result.candidates)} of {result.total_hits} hits')
    for c in result.candidates:
        match = "domain match" if c.domain_match else "-"
        typer.echo(
            f"{c.story_id} | {c.points} pts | {c.num_comments} comments | {match} | "
            f"{_terminal_safe(c.title)} | {_terminal_safe(c.url) or '-'}"
        )
    if result.truncated:
        advice = "refine the name" if domain is not None else "refine the name or add --domain"
        typer.echo(f"Showing {len(result.candidates)} of {result.total_hits} hits; {advice}.")
    if result.platform_domain:
        typer.echo(
            "Low confidence: platform domain. A story that links to it may belong to someone else, "
            "so a match does not show that the company posted it."
        )
    if result.low_confidence and not any(c.domain_match for c in result.candidates):
        typer.echo("Low confidence: no story URL matches the domain" + ("" if domain is not None else " (no --domain given)") + ".")


@app.command("fingerprint")
def fingerprint(
    username: Annotated[str, typer.Argument(help="Public GitHub username.")],
    out_dir: Annotated[Path, typer.Option(help="Directory for <user>.json.")] = Path("data/profiles"),
) -> None:
    """Summarize a GitHub user's languages, topics and notable repos from public data."""
    try:
        profile, out, n_repos = save_profile(username, out_dir)
    except (github.GitHubError, httpx.HTTPError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(1) from exc

    if not n_repos:
        typer.echo(f"{username} has no public repos; wrote an empty profile to {out}")
    else:
        typer.echo(f"Wrote profile for {username} ({len(profile.languages)} languages) to {out}")


def _read_json_file(path: Path, what: str, hint: str):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        typer.echo(f"Error: {what} not found at {path}. {hint}", err=True)
        raise typer.Exit(1) from exc
    except (OSError, ValueError, RecursionError) as exc:  # unreadable, not JSON, or nested too deeply
        typer.echo(f"Error: could not read {what} at {path}: {exc}", err=True)
        raise typer.Exit(1) from exc


def _load_jobs(path: Path) -> list[Job]:
    """The jobs file as Job objects; every problem (missing, unreadable, not JSON, wrong shape) is a ValueError."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ValueError("not found. Run `hnradar fetch-hiring` first.") from exc
    except (OSError, ValueError, RecursionError) as exc:  # unreadable, not JSON, or nested too deeply
        raise ValueError(f"could not be read: {type(exc).__name__}") from exc
    return _parse_jobs(raw)


def _profile_path(profiles_dir: Path, username: str) -> Path:
    """`fingerprint Octo` writes Octo.json; GitHub logins are case-insensitive, so `match octo` finds it too."""
    exact = profiles_dir / f"{username}.json"
    if not profiles_dir.is_dir():
        return exact
    wanted = f"{username}.json".lower()
    try:
        found = sorted(p for p in profiles_dir.iterdir() if p.name.lower() == wanted)
    except OSError:  # unreadable or vanished directory: let the normal read report the real error
        return exact
    if len(found) > 1:  # which one is current? Guessing could rank jobs from a stale profile
        names = ", ".join(p.name for p in found)
        typer.echo(f"Error: several profiles differ only by case ({names}). Keep one and remove the others.", err=True)
        raise typer.Exit(1)
    if exact in found or exact.exists():
        return exact
    return found[0] if found else exact


def _parse_jobs(raw_jobs) -> list[Job]:
    if not isinstance(raw_jobs, list):
        raise ValueError("expected a list of jobs")
    return [Job.model_validate(item) for item in raw_jobs]


def _load_profile_and_jobs(username: str, jobs_file: Path, profiles_dir: Path) -> tuple[Profile, list[Job]]:
    """Shared by `match` and `draft`: the saved profile and jobs, or an `Error:` line and exit 1."""
    if not github.USERNAME_RE.fullmatch(username):  # also keeps the path inside the profiles dir
        typer.echo(f"Error: {username!r} is not a valid GitHub username", err=True)
        raise typer.Exit(1)

    profile_path = _profile_path(profiles_dir, username)
    raw_profile = _read_json_file(profile_path, "profile", f"Run `hnradar fingerprint {username}` first.")
    raw_jobs = _read_json_file(jobs_file, "jobs file", "Run `hnradar fetch-hiring` first.")
    try:
        profile = Profile.model_validate(raw_profile)
        jobs = _parse_jobs(raw_jobs)
    except ValueError as exc:  # pydantic's ValidationError is a ValueError
        typer.echo(f"Error: {profile_path} or {jobs_file} has an unexpected shape: {exc}", err=True)
        raise typer.Exit(1) from exc

    if profile.username.lower() != username.lower():  # a copied or renamed profile would be shown under the wrong name
        typer.echo(f"Error: {profile_path} is the profile of {profile.username!r}, not {username!r}", err=True)
        raise typer.Exit(1)
    return profile, jobs


@app.command("match")
def match(
    username: Annotated[str, typer.Argument(help="GitHub username with a profile from `hnradar fingerprint`.")],
    jobs_file: Annotated[Path, typer.Option("--jobs", help="Jobs file from `hnradar fetch-hiring`.")] = Path("data/jobs.json"),
    profiles_dir: Annotated[Path, typer.Option(help="Directory holding <user>.json.")] = Path("data/profiles"),
    as_json: Annotated[bool, typer.Option("--json", help="Print the result as JSON instead of a table.")] = False,
) -> None:
    """Show the top 3 jobs for a user, scored deterministically from their profile."""
    profile, jobs = _load_profile_and_jobs(username, jobs_file, profiles_dir)
    matches = top_matches(profile, jobs)
    result = MatchResult(
        username=profile.username,
        generated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        status="ok" if matches else "no_strong_matches",
        matches=matches,
    )
    if as_json:
        typer.echo(json.dumps(result.model_dump(), indent=2, ensure_ascii=True))
        return
    if not matches:
        typer.echo(f"No strong matches for {_terminal_safe(profile.username)} in {len(jobs)} jobs.")
        return
    typer.echo(f"Top {len(matches)} of {len(jobs)} jobs for {_terminal_safe(profile.username)}:")
    for m in matches:
        j = m.job
        typer.echo(f"{m.rank}. {_terminal_safe(j.company)} | {_terminal_safe(j.role) or '-'} | {_remote_label(j.remote, j.work_mode)} | score {m.score}")
        for reason in m.reasons:
            typer.echo(f"   - {_terminal_safe(reason.text)}")
        if j.url:
            typer.echo(f"   {_terminal_safe(j.url)}")


@app.command("check-links")
def check_links(
    jobs_file: Annotated[Path, typer.Option("--jobs", help="Jobs file from `hnradar fetch-hiring`.")] = Path("data/jobs.json"),
    out: Annotated[Path | None, typer.Option(help="Where to write the jobs with their link check (default: the jobs file itself).")] = None,
    no_cache: Annotated[bool, typer.Option("--no-cache", help="Check every link again instead of using a result from the last 14 days.")] = False,
    workers: Annotated[int, typer.Option("--workers", min=1, max=8, help="Links checked at the same time.")] = LINK_WORKERS,
    max_wait: Annotated[int, typer.Option("--max-wait", min=0, max=1440, help="Longest wait, in minutes, for urlscan's quota to come back (0: never wait, stop at the reserve).")] = LINK_MAX_WAIT_MINUTES,
) -> None:
    """Check each job's link with urlscan.io and store what it found in `link_check` (opt-in).

    Every link is sent to urlscan.io as an unlisted scan (without its query string) and urlscan's scanner visits the page; we never fetch a link
    ourselves. This sends links from posts to a third party, so it runs only when you ask. `clean` means "no known reports" on the day of the
    check, not that a page is safe. Needs URLSCAN_API_KEY in the environment; without it nothing is checked and nothing is written.

    The key's quota is limited (100 unlisted scans an hour on a free key, so a first run on a month of links takes about three hours). The command
    reads the quota and waits while 10% or less of any window is left, then goes on by itself; Ctrl-C saves what is done.
    """
    _check_links_file(jobs_file, out, no_cache, workers, max_wait)


def _check_links_file(jobs_file: Path, out: Path | None, no_cache: bool, workers: int, max_wait: int) -> bool:
    """The work of `check-links`, shared with `fetch-hiring --check-links`. False when there is no API key (nothing was checked and nothing written); True when the
    run went on, whatever it found. A stopped, failed or interrupted run raises typer.Exit as before."""
    try:
        jobs = _load_jobs(jobs_file)
    except ValueError as exc:
        typer.echo(f"Error: {jobs_file} {exc}", err=True)
        raise typer.Exit(1) from exc
    with_link = [j for j in jobs if j.url]
    if with_link:
        try:
            urlscan.require_key()
        except urlscan.MissingKeyError as exc:
            typer.echo(f"{exc}\nNo link was checked.", err=True)
            return False
        typer.echo(
            f"Checking {len(with_link)} {'link' if len(with_link) == 1 else 'links'} with urlscan.io: each is sent as an unlisted scan and urlscan visits the page "
            f"(10 to 30 seconds a link, {workers} at a time). A link shortener is sent too: urlscan follows it."
        )

    # A saved verdict is about the link it names. When the job has another link now (or none), the verdict is dropped, even if the new check then fails:
    # a verdict must never stay on a link it was not made for.
    stale = 0
    for j in jobs:
        if j.link_check is not None and not is_checked_link(j):
            j.link_check = None
            stale += 1
    if stale:
        typer.echo(f"Dropped {stale} saved {'check' if stale == 1 else 'checks'} that belonged to another link than the job's own.", err=True)

    done = 0

    def progress(job: Job, outcome: "LinkCheck | urlscan.UrlscanError") -> None:
        nonlocal done
        done += 1
        said = outcome.status if isinstance(outcome, LinkCheck) else "FAILED"
        typer.echo(f"{done}/{len(with_link)} {job.comment_id} {said}")

    gate = QuotaGate(urlscan.fetch_quota, max_wait=max_wait * 60.0, announce=lambda text: typer.echo(text, err=True))

    def say_interrupted() -> None:
        typer.echo(f"Interrupted: the links not started are cancelled; finishing the {workers} or fewer checks already running, then saving.", err=True)
        gate.cancel()  # a check that is waiting for the quota stops waiting at once

    report = check_jobs(
        jobs,
        with_quota(lambda url, **kwargs: urlscan.check_link(url, use_cache=not no_cache, **kwargs), gate),
        workers=workers,
        on_done=progress,
        on_interrupt=say_interrupted,
    )

    for job in jobs:
        if job.comment_id in report.checked:
            job.link_check = report.checked[job.comment_id]
    if report.checked or stale:
        _write_text_atomic(out if out is not None else jobs_file, json.dumps([j.model_dump() for j in jobs], indent=2, ensure_ascii=False) + "\n")

    counts = {s: sum(1 for c in report.checked.values() if c.status == s) for s in ("clean", "suspicious", "malicious", "unknown")}
    n = len(report.checked)
    typer.echo(
        f"Checked {n} {'link' if n == 1 else 'links'}: clean {counts['clean']}, suspicious {counts['suspicious']}, "
        f"malicious {counts['malicious']}, unknown {counts['unknown']}; failed {len(report.failed)}."
    )
    if n:
        typer.echo('"clean" means no known reports on the day of the check; it does not mean a page is safe.')
    by_id = {j.comment_id: j for j in jobs}
    for comment_id, check in report.checked.items():
        if check.status in ("suspicious", "malicious"):
            typer.echo(f"{check.status.upper()}: {comment_id} {_terminal_safe(by_id[comment_id].company)} {check.report_url or '-'}")
    for comment_id, why in report.failed.items():
        typer.echo(f"Failed: {comment_id} {_terminal_safe(by_id[comment_id].company)}: {_terminal_safe(why)}", err=True)
    if report.stopped:
        typer.echo(f"Stopped: {_terminal_safe(report.stopped)}. {report.not_run} not checked; run again later (the links already checked are cached).", err=True)
    if report.interrupted:
        typer.echo(f"Interrupted: {n} checked and saved, {report.not_run} not checked. Run the command again to go on: the links already checked are cached.", err=True)
        raise typer.Exit(130)
    if report.stopped or report.failed:
        raise typer.Exit(1)
    return True


def _write_text_atomic(path: Path, text: str) -> None:
    """Write to a temp file, then rename, so a failed write never destroys a saved result."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as tmp_file:
            tmp_file.write(text)
        os.replace(tmp_name, path)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def _model_client(model: str) -> ollama.OllamaClient:
    return ollama.OllamaClient(model)


@app.command("pulse")
def pulse(
    story_id: Annotated[int, typer.Argument(min=1, help="HN id of a Show HN story (see `hnradar showhn`).")],
    model: Annotated[str, typer.Option(help="Ollama model that groups the comments.")] = ollama.DEFAULT_MODEL,
    out: Annotated[Path | None, typer.Option(help="Output file (default data/pulse/STORY_ID.json).")] = None,
) -> None:
    """Group a story's top-level comments into pros, bugs and asks; every item cites its comment ids."""
    try:
        item = hn.fetch_item(story_id)
        if not isinstance(item, dict) or item.get("type") != "story" or not isinstance(item.get("children", []), list):
            raise ValueError(f"{story_id} is not a story")
        title = item.get("title") if isinstance(item.get("title"), str) else ""
        children = item.get("children") or []
        result = cluster(story_id, title, [c for c in children if not isinstance(c, dict) or c.get("text")], _model_client(model))
    except (ValueError, PulseError, ollama.ModelError, hn.HNError, httpx.HTTPError) as exc:
        typer.echo(f"Error: {_terminal_safe(str(exc))}", err=True)
        raise typer.Exit(1) from exc

    if result is None:
        typer.echo(f"Not enough signal: fewer than {MIN_COMMENTS} comments with text. Nothing written.")
        return

    target = out if out is not None else Path("data/pulse") / f"{story_id}.json"
    try:
        _write_text_atomic(target, result.model_dump_json(indent=2) + "\n")
    except OSError as exc:  # out is a directory, read-only, or its parent is a file
        typer.echo(f"Error: could not write {target}: {_terminal_safe(str(exc))}", err=True)
        raise typer.Exit(1) from exc

    typer.echo(f'Pulse for "{_terminal_safe(result.title)}" ({result.model}): {len(result.items)} items, written to {target}')
    if result.comments_used < result.comments_total:
        typer.echo(f"Used {result.comments_used} of {result.comments_total} comments (longest first); the rest were not sent.")
    for kind in ("bug", "ask", "pro"):
        for it in (i for i in result.items if i.kind == kind):
            ids = ", ".join(str(c) for c in it.comment_ids)
            typer.echo(f"{kind:<3} | {_terminal_safe(it.summary)} | comments {ids}")


def _echo_draft(drafted) -> None:
    """The draft, then the evidence under it. Shared by `draft` and `radar`."""
    typer.echo(f"Draft for {_terminal_safe(drafted.company)} ({_terminal_safe(drafted.model)}), using your repo {_terminal_safe(drafted.repo)}:")
    typer.echo("")
    for line in drafted.lines:
        typer.echo(_terminal_safe(line.text))
    typer.echo("")
    typer.echo("Evidence (read it before you send anything; nothing is sent):")
    for n, line in enumerate(drafted.lines, start=1):
        if line.comment_ids:
            typer.echo(f"line {n} cites comment {', '.join(str(i) for i in line.comment_ids)}")
    typer.echo(f"repo {_terminal_safe(drafted.repo)} | {_terminal_safe(drafted.repo_language) or '-'} | {_terminal_safe(drafted.repo_description) or 'no description'}")
    for e in drafted.evidence:
        typer.echo(f"comment {e.comment_id} | {_terminal_safe(e.text)} | {e.url}")
    typer.echo(f"Show HN: https://news.ycombinator.com/item?id={drafted.story_id} (links to {_terminal_safe(drafted.domain)})")


@app.command("draft")
def draft(
    username: Annotated[str, typer.Argument(help="GitHub username with a profile from `hnradar fingerprint`.")],
    model: Annotated[str, typer.Option(help="Ollama model that writes the draft.")] = ollama.DEFAULT_MODEL,
    jobs_file: Annotated[Path, typer.Option("--jobs", help="Jobs file from `hnradar fetch-hiring`.")] = Path("data/jobs.json"),
    profiles_dir: Annotated[Path, typer.Option(help="Directory holding <user>.json.")] = Path("data/profiles"),
    pulse_dir: Annotated[Path, typer.Option(help="Directory holding saved pulses (`hnradar pulse`).")] = Path("data/pulse"),
) -> None:
    """Write a 5-line outreach note to the best-matched company, citing one user-reported problem.

    Only a company with a Show HN that links to its own domain is used (a platform domain is skipped), and
    the note says "a Show HN that links to ..." because the company may not have posted it. The cited
    comments are printed under the note: read them before you send anything. Nothing is sent.
    """
    profile, jobs = _load_profile_and_jobs(username, jobs_file, profiles_dir)
    skipped = []
    cut = False
    try:
        client = _model_client(model)
        matches = top_matches(profile, jobs, limit=DRAFT_MATCHES + 1)  # one extra tells "10 tried" from "all tried"
        cut = len(matches) > DRAFT_MATCHES
        for m in matches[:DRAFT_MATCHES]:
            company = m.job.company
            repo = repo_for_match(profile, m)
            if repo is None:
                skipped.append(f"{company}: no matched repo")
                continue
            lookup = find_story(company, m.job.url)  # a platform domain is skipped before any request
            if lookup.story is None:
                skipped.append(f"{company}: {lookup.skip}")
                continue
            story, domain = lookup.story, lookup.domain
            children = story_children(story.story_id)
            if children is None:
                skipped.append(f"{company}: {story.story_id} is not a story")
                continue
            bug = cited_bug(story.story_id, children, pulse_dir, client)
            if bug is None:
                skipped.append(f"{company}: no cited bug in the Show HN comments")
                continue
            summary, cited = bug
            drafted = write_draft(
                username=profile.username, company=company, domain=domain, story_id=story.story_id,
                repo={"name": repo.name, "language": repo.language, "description": repo.description},
                problem=summary, cited=cited, client=client,
            )
            break
        else:
            drafted = None
    except (ValueError, PulseError, ollama.ModelError, hn.HNError, httpx.HTTPError, OSError) as exc:
        typer.echo(f"Error: {_terminal_safe(str(exc))}", err=True)
        raise typer.Exit(1) from exc

    if drafted is None:
        typer.echo(f"No cited problem found for {_terminal_safe(profile.username)}. No draft written.")
        for line in skipped:
            typer.echo(f"- {_terminal_safe(line)}")
        if cut:  # rule 6: a cut search is not a complete one
            typer.echo(f"Only the {DRAFT_MATCHES} best matches were checked; lower-ranked matches were not.")
        return

    _echo_draft(drafted)


@app.command("radar")
def radar(
    username: Annotated[str, typer.Argument(help="Public GitHub username.")],
    model: Annotated[str, typer.Option(help="Ollama model for the pulse and the drafts.")] = ollama.DEFAULT_MODEL,
    jobs_file: Annotated[Path, typer.Option("--jobs", help="Jobs file from `hnradar fetch-hiring`.")] = Path("data/jobs.json"),
    profiles_dir: Annotated[Path, typer.Option(help="Directory for <user>.json (the saved profile).")] = Path("data/profiles"),
    pulse_dir: Annotated[Path, typer.Option(help="Directory holding saved pulses (`hnradar pulse`).")] = Path("data/pulse"),
    out: Annotated[Path | None, typer.Option(help="Also write the full result (JSON) to this file. It is about one person: keep it private.")] = None,
    limit: Annotated[int, typer.Option(min=1, max=10, help="How many drafts to look for.")] = TOP_MATCHES,
    depth: Annotated[int, typer.Option(min=1, max=30, help="Most matches to look at while looking for those drafts (best first).")] = radar_mod.DEFAULT_DEPTH,
    as_json: Annotated[bool, typer.Option("--json", help="Print the result as JSON instead of text.")] = False,
) -> None:
    """From a GitHub username to up to 3 drafts (`--limit`), each with fit reasons and a cited problem.

    Goes down the best matches until it has `--limit` drafts or has looked at `--depth` matches; every company it
    looked at is listed, with the reason when it has no draft.

    Runs fingerprint, match, Show HN, pulse and draft in order, one progress line per step on stderr. A step that
    fails stops the run with an error naming it; nothing partial is shown as complete. A company with no Show HN
    that links to its domain, or no cited problem, is listed with the reason and gets no draft. Nothing is sent.
    """
    if not github.USERNAME_RE.fullmatch(username):
        typer.echo(f"Error: {username!r} is not a valid GitHub username", err=True)
        raise typer.Exit(1)
    jobs = None
    jobs_error = None
    try:
        jobs = _load_jobs(jobs_file)
    except ValueError as exc:  # the jobs file is the input of the match step: the failure is a result, written to --out too
        jobs_error = str(exc)

    counter = {"n": 0}

    def progress(step) -> None:
        counter["n"] += 1
        line = f"[{counter['n']}/{len(radar_mod.STEP_NAMES)}] {step.name}: {step.status} ({step.seconds}s)"
        typer.echo(line + (f" - {_terminal_safe(step.message)}" if step.message else ""), err=True)

    if jobs is None:
        result = radar_mod.failed_result(username, "match", f"jobs file {jobs_file}: {jobs_error}")
        progress(result.steps[0])
    else:
        result = radar_mod.run_radar(
            username, jobs, profiles_dir=profiles_dir, pulse_dir=pulse_dir, client=_model_client(model), progress=progress, limit=limit, depth=depth
        )

    if out is not None:
        try:
            _write_text_atomic(out, result.model_dump_json(indent=2) + "\n")
        except OSError as exc:
            typer.echo(f"Error: could not write {out}: {_terminal_safe(str(exc))}", err=True)
            raise typer.Exit(1) from exc
    if result.status == "failed":
        typer.echo(f"Error: radar stopped at step '{result.failed_step}': {_terminal_safe(result.error or '')}. No result is shown.", err=True)
        raise typer.Exit(1)
    if as_json:
        typer.echo(json.dumps(result.model_dump(), indent=2, ensure_ascii=True))
        return
    _echo_radar(result)


def _echo_radar(result) -> None:
    if result.status == "no_matches":
        for line in result.warnings:
            typer.echo(_terminal_safe(line))
        return
    typer.echo(f"Radar for {_terminal_safe(result.username)}: {len(result.companies)} companies checked, {sum(1 for c in result.companies if c.draft)} drafts ({result.status}).")
    for c in result.companies:
        typer.echo("")
        typer.echo(f"{c.rank}. {_terminal_safe(c.company)} | {_terminal_safe(c.role) or '-'} | fit {c.fit_score}/100")
        for reason in c.fit_reasons:
            typer.echo(f"   - {_terminal_safe(reason)}")
        if c.job_url:
            typer.echo(f"   {_terminal_safe(c.job_url)}")
        if c.show_hn is not None:
            typer.echo(f"   Show HN that links to {_terminal_safe(c.show_hn.domain)}: {_terminal_safe(c.show_hn.title)} ({c.show_hn.url})")
        if c.problem is not None:
            ids = ", ".join(str(i) for i in c.problem.comment_ids)
            typer.echo(f"   Users reported: {_terminal_safe(c.problem.summary)} (comments {ids})")
        if c.note:
            typer.echo(f"   Note: {_terminal_safe(c.note)}")
        if c.draft is not None:
            typer.echo("")
            _echo_draft(c.draft)
    for line in result.warnings:
        typer.echo("")
        typer.echo(_terminal_safe(line))
