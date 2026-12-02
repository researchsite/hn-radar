"""Waiting for urlscan's quota instead of stopping (issue 131). There is no network code here: the gate takes the quota reader
(`hnradar.sources.urlscan.fetch_quota`) as an argument, so it is plain logic that is tested with a fake clock and a fake quota."""

import threading
import time
from collections.abc import Callable

from hnradar.sources.urlscan import Cancelled, RateLimitError, ResultRateLimitError, UrlscanError

RESERVE_PERCENT = 10  # wait while this much of a window, or less, is left
REFRESH_EVERY = 10  # read the quota again after this many submissions (the key can be used elsewhere too)
POLL = {"minute": 5.0, "hour": 60.0, "day": 300.0}  # seconds between two looks while waiting, by the window that is low
ANNOUNCE_EVERY = 300.0  # a long wait says so again every five minutes
REST_MARGIN = 2.0  # added to the seconds urlscan asks for after a 429
DEFAULT_REST = 60.0  # the pause after a 429 that gives no seconds
MAX_RETRIES = 2  # a link that is answered with a 429 is tried again this many times
READ_BACKOFF = 60.0  # after a quota read that failed, do not ask again for this long (asking on every call, under the shared lock, would make the run go one link per timeout)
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
        self._stale = False  # a 429 came after the last read began: read again before the next scan
        self._generation = 0  # counts the 429s (rests); a read that was running when one came must not clear the mark above
        self._next_read_at = 0.0  # not before this time after a failed read
        self._read_failing = False
        self._pause_until = 0.0
        self._failed: QuotaWaitError | None = None

    def cancel(self) -> None:
        """Ctrl-C: wake every waiting caller at once; nothing more is sent."""
        self._cancel.set()

    def wait_turn(self) -> None:
        with self._lock:
            self._check_open()
            self._pause()
            if self._read_due():
                self._refresh()
            self._wait_while_low()
            self._check_open()  # a Ctrl-C or a stop that came while this call was reading or waiting: no permission to scan
            self._use()

    def wait_pause(self) -> None:
        """Sit out a pause that a 429 asked for, without asking for permission to scan and without touching the quota count. For a scan that was
        already accepted and only needs its result: it skips the gate's turn (nothing is sent), but it must still wait for the pause that its own 429
        asked for, or it would ask again at once and use up its retries before the wait is over. (`_pause` looks at the gate, for a cancel or a stop, at the
        top of every loop and so just before it returns.)"""
        with self._lock:
            self._pause()

    def rest(self, seconds: float) -> None:
        """A 429 came although the quota looked fine: pause every caller for `seconds` and look at the quota again afterwards."""
        if seconds > self._max_wait:
            self._failed = QuotaWaitError(
                f"urlscan.io asked for a pause of {seconds:.0f} seconds, longer than the wait limit of {self._max_wait / 60:g} minutes; run the command again later, or raise --max-wait"
            )
            raise self._failed
        with self._pause_lock:
            self._pause_until = max(self._pause_until, self._clock() + seconds)
            self._generation += 1
            self._stale = True  # a read that is running right now recomputes this from the generation when it ends, so it cannot lose the mark

    def _check_open(self) -> None:
        if self._cancel.is_set():
            raise Cancelled("cancelled")
        if self._failed is not None:
            raise self._failed

    def _say(self, text: str) -> None:
        if self._announce:
            self._announce(text)

    def _nap(self, seconds: float) -> None:
        """The gate's own waits (for the quota, for a pause): a Ctrl-C cuts them short. A check keeps its own plain sleeps, so a scan that was accepted
        finishes and is saved."""
        if self._sleep(seconds) or self._cancel.is_set():
            raise Cancelled("cancelled")

    def _pause(self) -> None:
        """Sleep until the pause is over. The end is looked at again after every sleep: a worker that is mid-scan can get a 429 meanwhile and push the end
        further, or the gate can fail; either way this call must not go on to a scan."""
        announced = False
        while True:
            self._check_open()
            remaining = self._pause_until - self._clock()
            if remaining <= 0:
                return
            if not announced:
                self._say(f"urlscan.io asked for a pause: waiting {remaining:.0f} seconds. Ctrl-C saves what is done.")
                announced = True
            self._nap(remaining)

    def _read_due(self) -> bool:
        """Is it time to read the quota? When there is no count, a mark from a 429, ten submissions since the last read, or a low count; and never
        sooner than the backoff after a read that failed."""
        wanted = self._windows is None or self._stale or self._since_refresh >= REFRESH_EVERY or self._low() is not None
        return wanted and self._clock() >= self._next_read_at

    def _refresh(self) -> None:
        generation = self._generation
        try:
            self._windows = self._read()
        except UrlscanError as exc:  # a quota that cannot be read never stops the run: no count to trust, and a 429 on a scan is still waited out
            self._windows = None
            self._next_read_at = self._clock() + READ_BACKOFF
            if not self._read_failing:  # a fallback is told, once
                self._read_failing = True
                self._say(f"Could not read the urlscan quota ({exc}); going on without a count and waiting out any 429. Trying again in {READ_BACKOFF:g} s.")
        else:
            self._next_read_at = 0.0
            if self._read_failing:
                self._read_failing = False
                self._say("The urlscan quota can be read again.")
        self._since_refresh = 0
        self._stale = self._generation != generation  # a 429 that came while this read ran: it is older than the 429, so read again

    def _use(self) -> None:
        """One submission is about to be sent: count it in every window, so the next call knows without asking."""
        if self._windows:
            self._windows = {name: (limit, max(0, remaining - 1)) for name, (limit, remaining) in self._windows.items()}
        self._since_refresh += 1

    def _low(self) -> str | None:
        """The slowest window that has the reserve or less left, if any. Integer arithmetic, so exactly 10% counts as low."""
        for name in _ORDER:
            pair = (self._windows or {}).get(name)
            if pair and pair[1] * 100 <= pair[0] * RESERVE_PERCENT:  # a window that allows nothing (limit 0) counts as low: 0 <= 0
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
            self._nap(min(POLL[window], self._max_wait - waited))  # the last nap is cut to the time that is left: the wait never goes past the limit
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
    """The check of one link, behind the gate. A 429 that still comes is waited out (the whole wait urlscan gave, or a minute, for every worker: the gate
    pauses) and that link is tried again, at most `retries` times. A 429 on the *result* of a scan that was already accepted carries the scan id, and the
    next try asks for that same scan (`resume`) instead of sending the link again. Every other error, and the gate's own stop, goes straight through."""
    retries = MAX_RETRIES if retries is None else retries

    def run(url: str):
        resume = None
        for attempt in range(retries + 1):
            try:
                if resume is not None:
                    gate.wait_pause()  # a resumed scan skips the gate's turn, so the pause that its own 429 asked for is sat out here
                return check(url, before_submit=gate.wait_turn, resume=resume)
            except QuotaWaitError:
                raise
            except RateLimitError as exc:
                if attempt == retries:
                    raise
                if isinstance(exc, ResultRateLimitError):
                    resume = exc.uuid
                gate.rest((exc.wait if exc.wait is not None else DEFAULT_REST) + REST_MARGIN)

    return run
