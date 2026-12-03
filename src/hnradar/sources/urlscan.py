"""All urlscan.io network access (link reputation, issue 27) with a per-link on-disk cache.

A link from a post is never fetched by our code (AGENTS.md rule 4): we submit it to urlscan.io, whose scanner visits it, and read the result.
Only the API host is requested. Each link goes as an `unlisted` scan, without its query string or fragment. The key is read from
URLSCAN_API_KEY and is never printed, cached or put in an error message.
"""

import hashlib
import os
import re
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx
from pydantic import ValidationError

from hnradar.models import LinkCheck

API = "https://urlscan.io"
DEFAULT_CACHE_DIR = Path("data/cache")
LINK_TTL = 14 * 24 * 60 * 60  # a verdict can change, so an entry is kept two weeks
TIMEOUT = 30
FIRST_WAIT = 10.0  # urlscan asks for at least 10 seconds before the first poll; a scan took 12 to 17 seconds
POLL_INTERVAL = 3.0
MAX_POLLS = 30
# A link shortener is sent like any other link (issue 130): urlscan's scanner follows the redirect and its result names the landing page, while our own code
# never requests anything but urlscan.io (AGENTS.md rule 4).
_HOST = re.compile(r"^[a-z0-9._:-]{1,253}$")
# The query of a career page can choose the job (?gh_jid=4001), so two jobs must not share one verdict. A parameter is kept only when its NAME is a job-id name
# and its VALUE looks like a job id: a number of up to 12 digits, a short code (up to 4 letters then digits: R-12345, JR12345), or a UUID. An access token has none
# of those shapes (it is long and mixed), so it is never sent even under a name like `id`. Every other parameter is tracking, or can be a token.
_JOB_PARAMS = frozenset({"gh_jid", "ashby_jid", "jid", "job", "job_id", "jobid", "id", "posting", "posting_id", "req", "req_id", "reqid", "requisition"})
_JOB_ID_VALUE = re.compile(r"^(?:[0-9]{1,12}|[A-Za-z]{1,4}[-_]?[0-9]{1,12}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})$", re.IGNORECASE)
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


class UrlscanError(RuntimeError):
    pass


class MissingKeyError(UrlscanError):
    pass


class RateLimitError(UrlscanError):
    def __init__(self, message: str, wait: int | None = None):
        super().__init__(message)
        self.wait = wait  # the seconds urlscan asked us to wait (x-rate-limit-reset-after), if it said


class ResultRateLimitError(RateLimitError):
    """A 429 on the request for a scan's result, after the scan was accepted. It carries the scan id: the caller waits for the limit (the whole wait urlscan gave)
    and asks for the SAME scan again with `check_link(..., resume=uuid)`; sending the link again would use another unit of quota."""

    def __init__(self, message: str, wait: int | None = None, uuid: str | None = None):
        super().__init__(message, wait=wait)
        self.uuid = uuid


class Cancelled(UrlscanError):
    """The run was interrupted while a check was waiting: not a failure of the link, and not a limit."""


class KeyRejectedError(UrlscanError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _job_query(query: str) -> str:
    kept: dict[str, str] = {}
    try:
        pairs = parse_qsl(query)
    except ValueError:
        return ""
    for name, value in pairs:
        if name.lower() in _JOB_PARAMS and _JOB_ID_VALUE.match(value):
            kept.setdefault(name.lower(), value)
    return urlencode(sorted(kept.items()))


def normalize_link(url: str) -> str:
    """The link as it is sent and cached: scheme, lowercase host, port and path, and of the query only a job id (`_JOB_PARAMS`); no fragment. A link
    that is not http(s), has no host or carries credentials is refused."""
    refused = UrlscanError(f"Not a link that can be checked: {str(url)[:80]!r}")
    try:
        parts = urlsplit((url or "").strip())
        port = parts.port
    except ValueError as exc:
        raise refused from exc
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password:
        raise refused
    host = parts.hostname  # urlsplit already lowercases it
    netloc = (f"[{host}]" if ":" in host else host) + (f":{port}" if port else "")
    return urlunsplit((parts.scheme, netloc, parts.path or "/", _job_query(parts.query), ""))


def verdict_status(result: object) -> tuple[str, str | None]:
    """The status of a urlscan result, read from `verdicts.overall`. The `engines` verdict is not used on its own: a single urlscan machine-learning
    tag can flag an ordinary page as malicious there while `overall` is clean (seen on a real startup homepage). Real engine verdicts
    (`maliciousTotal` above zero), a positive score or a category make it suspicious."""
    try:
        verdicts = result["verdicts"]  # type: ignore[index]
        overall = verdicts["overall"]
        malicious, score, has = overall["malicious"], overall["score"], overall["hasVerdicts"]
        categories = overall.get("categories") or []
        engines = verdicts.get("engines") or {}
        engines_bad = engines.get("maliciousTotal") or 0
    except (KeyError, TypeError, AttributeError) as exc:
        raise UrlscanError("The urlscan result has no usable verdict") from exc
    numbers = isinstance(score, (int, float)) and not isinstance(score, bool) and isinstance(engines_bad, int) and not isinstance(engines_bad, bool)
    if not isinstance(malicious, bool) or not isinstance(has, bool) or not numbers or not isinstance(categories, list):
        raise UrlscanError("The urlscan result has no usable verdict")
    if malicious:
        return "malicious", None
    if score > 0 or categories or engines_bad > 0:
        return "suspicious", None
    if not has:
        return "unknown", "urlscan has no verdict for this page"
    return "clean", None


def _ascii_host(host: str | None) -> str | None:
    try:
        return host.encode("idna").decode("ascii") if host else None   # urlsplit already lowercases the host
    except UnicodeError:
        return None


def _landing_host(result: object, submitted: str | None) -> str | None:
    """The host urlscan ended on (`page.url` of the result, an absolute http or https URL), only when it is not the host that was submitted (case and a leading `www.` ignored). Only the
    host is returned, never the path, query, port or credentials of the landing page: a redirect can carry a token and the file is public. A value that is
    missing, not a string, not a URL, has no host, is over 253 characters or is not a host gives None, never an error."""
    try:
        url = result["page"]["url"]  # type: ignore[index]
    except (KeyError, TypeError):
        return None
    if not isinstance(url, str):
        return None
    try:
        parts = urlsplit(url.strip())
        landed = _ascii_host(parts.hostname)
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not landed or not _HOST.match(landed):  # an absolute web URL only: `//host/path` or `ftp://host` is an incomplete or odd value
        return None

    def plain(host: str | None) -> str:
        return (host or "").removeprefix("www.")

    return None if plain(landed) == plain(_ascii_host(submitted)) else landed


def require_key() -> str:
    """The API key from the environment, or MissingKeyError. Callers must never print the value."""
    key = (os.environ.get("URLSCAN_API_KEY") or "").strip()
    if not key:
        raise MissingKeyError("URLSCAN_API_KEY is not set. Create a free key at urlscan.io and set it in your environment; links are left unchecked without it.")
    return key


def _request(client: httpx.Client, method: str, path: str, **kwargs) -> httpx.Response:
    try:
        return client.request(method, API + path, **kwargs)
    except httpx.TimeoutException as exc:
        raise UrlscanError("urlscan.io timed out") from exc
    except httpx.HTTPError as exc:
        raise UrlscanError(f"urlscan.io could not be reached ({type(exc).__name__})") from exc


def _fail_on(response: httpx.Response) -> None:
    status = response.status_code
    if status == 429:
        wait = response.headers.get("x-rate-limit-reset-after", "")
        raise RateLimitError(
            f"urlscan.io rate limit reached; try again in {wait} seconds" if wait.isdigit() else "urlscan.io rate limit reached; try again later",
            wait=int(wait) if wait.isdigit() else None,
        )
    if status in (401, 403):
        raise KeyRejectedError(f"urlscan.io rejected the API key (HTTP {status})")
    if status >= 400:
        raise UrlscanError(f"urlscan.io answered HTTP {status}")


def _json(response: httpx.Response):
    try:
        return response.json()
    except ValueError as exc:
        raise UrlscanError("urlscan.io sent invalid JSON") from exc


def _message(response: httpx.Response) -> str:
    try:
        body = response.json()
        text = str(body.get("message") or body.get("description") or "") if isinstance(body, dict) else ""
    except ValueError:
        text = ""
    return "".join(ch for ch in " ".join(text.split()) if ch.isprintable())[:200] or f"HTTP {response.status_code}"


def fetch_quota() -> dict[str, tuple[int, int]]:
    """What is left of the key's `unlisted` scan quota, per window: {"minute": (limit, remaining), "hour": ..., "day": ...}. A window the answer
    does not have is left out; a window of any other shape makes the whole answer an error, because a wrong number here would make the run wait too
    little or too long."""
    key = require_key()
    with httpx.Client(timeout=TIMEOUT, headers={"api-key": key}) as client:
        response = _request(client, "GET", "/api/v1/quotas")
    _fail_on(response)
    body = _json(response)
    error = UrlscanError("The urlscan quota answer has no usable limits for unlisted scans")
    try:
        unlisted = body["limits"]["unlisted"]
        windows = {}
        for name in ("minute", "hour", "day"):
            if name not in unlisted:
                continue
            limit, remaining = unlisted[name]["limit"], unlisted[name]["remaining"]
            whole = all(isinstance(n, int) and not isinstance(n, bool) for n in (limit, remaining))
            if not whole or not 0 <= remaining <= limit:  # a negative limit fails this too
                raise error
            windows[name] = (limit, remaining)
    except (KeyError, TypeError, AttributeError) as exc:
        raise error from exc
    if not windows:
        raise error
    return windows


def _cache_file(cache_dir: Path, link: str) -> Path:
    return cache_dir / f"urlscan_{hashlib.sha256(link.encode()).hexdigest()[:16]}.json"


def _read_cache(file: Path, ttl: int) -> LinkCheck | None:
    try:
        if not file.exists() or time.time() - file.stat().st_mtime >= ttl:
            return None
        return LinkCheck.model_validate_json(file.read_text(encoding="utf-8"))
    except (OSError, ValueError, ValidationError):
        return None  # unreadable, truncated or of the wrong shape: a miss, and the link is checked again


def _write_cache(file: Path, check: LinkCheck) -> None:
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(dir=file.parent, prefix=file.stem, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as tmp_file:
                tmp_file.write(check.model_dump_json())
            os.replace(tmp_name, file)
        except BaseException:
            Path(tmp_name).unlink(missing_ok=True)
            raise
    except OSError:
        pass  # the cache only saves a request; failing to write it is not a failed check


def check_link(
    url: str,
    *,
    cache_dir: Path | None = None,
    use_cache: bool = True,
    ttl: int = LINK_TTL,
    first_wait: float | None = None,
    poll_interval: float | None = None,
    max_polls: int | None = None,
    sleep=time.sleep,
    before_submit=None,
    resume: str | None = None,
) -> LinkCheck:
    """Check one link: one `unlisted` urlscan scan, read back when ready. Raises UrlscanError (MissingKeyError, RateLimitError) when the check could
    not be made: such a failure is never cached and never becomes `clean`. With `resume` (the scan id of a ResultRateLimitError) nothing is submitted:
    the result of that scan is asked for again."""
    first_wait = FIRST_WAIT if first_wait is None else first_wait  # read at call time so a test can shorten them
    poll_interval = POLL_INTERVAL if poll_interval is None else poll_interval
    max_polls = MAX_POLLS if max_polls is None else max_polls
    link = normalize_link(url)
    cache_file = _cache_file(cache_dir or DEFAULT_CACHE_DIR, link)
    if use_cache:
        cached = _read_cache(cache_file, ttl)
        if cached is not None:
            return cached

    key = require_key()
    if resume is not None and not (isinstance(resume, str) and _UUID.match(resume)):
        raise UrlscanError("Not a scan id that can be resumed")
    if resume is None and before_submit is not None:
        before_submit()  # the quota gate: called only when a scan is really about to be sent (never for a cache hit or a resumed scan)
    with httpx.Client(timeout=TIMEOUT, headers={"api-key": key}) as client:
        if resume is None:
            submitted = _request(client, "POST", "/api/v1/scan/", json={"url": link, "visibility": "unlisted"})
            if submitted.status_code == 400:  # urlscan will not scan this link (unresolvable host, blocked): a plain answer, not a failure
                return LinkCheck(status="unknown", source="urlscan", checked_at=_now(), link=link, reason=f"urlscan would not scan this link: {_message(submitted)}")
            if submitted.status_code == 410:  # gone for good: asking again gives the same answer, so it is an answer (kept like any other), not a failure
                gone = LinkCheck(status="unknown", source="urlscan", checked_at=_now(), link=link, reason="urlscan.io would not scan this link (HTTP 410)")
                _write_cache(cache_file, gone)
                return gone
            _fail_on(submitted)
            body = _json(submitted)
            uuid = body.get("uuid") if isinstance(body, dict) else None
            if not isinstance(uuid, str) or not _UUID.match(uuid):
                raise UrlscanError("urlscan.io answered the submission without a scan id")
            sleep(first_wait)
        else:
            uuid = resume  # the scan was accepted before: ask for its result again, never submit the link again
        result = None
        for _ in range(max_polls):
            polled = _request(client, "GET", f"/api/v1/result/{uuid}/")
            if polled.status_code == 404:  # not ready yet
                sleep(poll_interval)
                continue
            if polled.status_code == 429:  # the result request is limited too. No waiting and no cap here: the caller gets the scan id and the whole wait
                wait = polled.headers.get("x-rate-limit-reset-after", "")
                raise ResultRateLimitError(
                    f"urlscan.io rate limit reached on a result request; try again in {wait} seconds" if wait.isdigit() else "urlscan.io rate limit reached on a result request; try again later",
                    wait=int(wait) if wait.isdigit() else None,
                    uuid=uuid,
                )
            if polled.status_code == 410:  # urlscan removed this scan (a deletion or a takedown): the same answer every time, so it is kept and the link is not sent again
                removed = LinkCheck(status="unknown", source="urlscan", checked_at=_now(), link=link, reason="urlscan.io removed this scan (HTTP 410)")
                _write_cache(cache_file, removed)
                return removed
            _fail_on(polled)
            result = _json(polled)
            break
        if result is None:
            raise UrlscanError(f"urlscan.io had no result after {max_polls} polls")

    status, reason = verdict_status(result)
    check = LinkCheck(
        status=status, source="urlscan", checked_at=_now(), link=link, report_url=f"https://urlscan.io/result/{uuid}/", reason=reason,
        final_host=_landing_host(result, urlsplit(link).hostname),
    )
    _write_cache(cache_file, check)
    return check
