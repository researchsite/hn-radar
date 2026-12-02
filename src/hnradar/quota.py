"""Waiting for urlscan's quota instead of stopping (issue 131). There is no network code here: the gate takes the quota reader
(`hnradar.sources.urlscan.fetch_quota`) as an argument, so it is plain logic that is tested with a fake clock and a fake quota."""

import threading
import time
from collections.abc import Callable

from hnradar.sources.urlscan import Cancelled, RateLimitError, UrlscanError

RESERVE_PERCENT = 10  # wait while this much of a window, or less, is left
REFRESH_EVERY = 10  # read the quota again after this many submissions (the key can be used elsewhere too)
POLL = {"minute": 5.0, "hour": 60.0, "day": 300.0}  # seconds between two looks while waiting, by the window that is low
ANNOUNCE_EVERY = 300.0  # a long wait says so again every five minutes
REST_MARGIN = 2.0  # added to the seconds urlscan asks for after a 429
DEFAULT_REST = 60.0  # the pause after a 429 that gives no seconds
MAX_RETRIES = 2  # a link that is answered with a 429 is tried again this many times
_NAMES = {"minute": "per-minute", "hour": "hourly", "day": "daily"}
_ORDER = ("day", "hour", "minute")  # the slowest window first: it decides how long there is to wait


class QuotaWaitError(RateLimitError):
    """The quota did not come back within the longest wait (or waiting is off): the run stops, saves what it has, and can be run again."""


class QuotaGate:
    """Called before each real submission. Waits while 10% or less of any window is left, then lets the call through. One gate is shared by every worker:
    one caller at a time looks at the quota, the others wait behind it, and they all go on together."""

    def __init__(
        self,
        read: Callable[[], dict[str, tuple[int, int]]],
        *,
        max_wait: float,
        announce: Callable[[str], None] | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], bool] | None = None,
    ):
        self._read, self._max_wait, self._announce, self._clock = read, max_wait, announce, clock
        self._cancel = threading.Event()
        self._sleep = sleep or self._cancel.wait  # sleep(seconds) returns True when the run was cancelled
        self._lock = threading.Lock()
        self._pause_lock = threading.Lock()
        self._windows: dict[str, tuple[int, int]] | None = None  # our own count, from the last read; None when there is none to trust
        self._since_refresh = 0
        self._stale = False
        self._pause_until = 0.0
        self._failed: QuotaWaitError | None = None

    def cancel(self) -> None:
        """Ctrl-C: wake every waiting caller at once; nothing more is sent."""
        self._cancel.set()

    def wait_turn(self) -> None:
        with self._lock:
            self._check_open()
            self._pause()
            if self._windows is None or self._stale or self._since_refresh >= REFRESH_EVERY or self._low():
                self._refresh()
            self._wait_while_low()
            self._use()

    def rest(self, seconds: float) -> None:
        """A 429 came although the quota looked fine: pause every caller for `seconds` and look at the quota again afterwards."""
        if seconds > self._max_wait:
            self._failed = QuotaWaitError(
                f"urlscan.io asked for a pause of {seconds:.0f} seconds, longer than the wait limit of {self._max_wait / 60:g} minutes; run the command again later, or raise --max-wait"
            )
            raise self._failed
        with self._pause_lock:
            self._pause_until = max(self._pause_until, self._clock() + seconds)
        self._stale = True

    def _check_open(self) -> None:
        if self._cancel.is_set():
            raise Cancelled("cancelled")
        if self._failed is not None:
            raise self._failed

    def _say(self, text: str) -> None:
        if self._announce:
            self._announce(text)

    def _nap(self, seconds: float) -> None:
        if self._sleep(seconds) or self._cancel.is_set():
            raise Cancelled("cancelled")

    def _pause(self) -> None:
        remaining = self._pause_until - self._clock()
        if remaining > 0:
            self._say(f"urlscan.io asked for a pause: waiting {remaining:.0f} seconds. Ctrl-C saves what is done.")
            self._nap(remaining)

    def _refresh(self) -> None:
        try:
            self._windows = self._read()
        except UrlscanError:  # a quota that cannot be read never stops the run: no count to trust, and a 429 on a scan is still waited out
            self._windows = None
        self._since_refresh = 0
        self._stale = False

    def _use(self) -> None:
        """One submission is about to be sent: count it in every window, so the next call knows without asking."""
        if self._windows:
            self._windows = {name: (limit, max(0, remaining - 1)) for name, (limit, remaining) in self._windows.items()}
        self._since_refresh += 1

    def _low(self) -> str | None:
        """The slowest window that has the reserve or less left, if any. Integer arithmetic, so exactly 10% counts as low."""
        for name in _ORDER:
            pair = (self._windows or {}).get(name)
            if pair and pair[0] > 0 and pair[1] * 100 <= pair[0] * RESERVE_PERCENT:
                return name
        return None

    def _wait_while_low(self) -> None:
        window = self._low()
        if window is None:
            return
        started = self._clock()
        if self._max_wait <= 0:
            self._stop(window, 0.0)
        self._say(self._waiting_text(window))
        next_notice = ANNOUNCE_EVERY
        while window is not None:
            waited = self._clock() - started
            if waited >= self._max_wait:
                self._stop(window, waited)
            self._nap(POLL[window])
            self._refresh()
            window = self._low()
            waited = self._clock() - started
            if window is not None and waited >= next_notice:
                self._say(f"Still waiting for the urlscan {_NAMES[window]} quota: {waited / 60:.0f} min so far.")
                next_notice += ANNOUNCE_EVERY

    def _waiting_text(self, window: str) -> str:
        limit, remaining = (self._windows or {})[window]
        return (
            f"Waiting for the urlscan {_NAMES[window]} quota ({remaining} of {limit} left; {RESERVE_PERCENT}% is kept back). "
            f"Looking again every {POLL[window]:g} s. Ctrl-C saves what is done."
        )

    def _stop(self, window: str, waited: float) -> None:
        limit, remaining = (self._windows or {}).get(window, (0, 0))
        how = "waiting is switched off (--max-wait 0)" if self._max_wait <= 0 else f"the wait limit of {self._max_wait / 60:g} minutes is over"
        self._failed = QuotaWaitError(
            f"the urlscan {_NAMES[window]} quota is nearly used up ({remaining} of {limit} left) and {how}; run the command again later, or raise --max-wait"
        )
        raise self._failed


def with_quota(check: Callable[..., object], gate: QuotaGate, *, retries: int | None = None) -> Callable[[str], object]:
    """The check of one link, behind the gate. A 429 that still comes is waited out (the seconds urlscan gave, or a minute) and that link is tried
    again, at most `retries` times; every other error, and the gate's own stop, goes straight through."""
    retries = MAX_RETRIES if retries is None else retries

    def run(url: str):
        for attempt in range(retries + 1):
            try:
                return check(url, before_submit=gate.wait_turn)
            except QuotaWaitError:
                raise
            except RateLimitError as exc:
                if attempt == retries:
                    raise
                gate.rest((exc.wait if exc.wait is not None else DEFAULT_REST) + REST_MARGIN)

    return run
