"""The quota gate and the 429 retry (issue 131): `check-links` waits for urlscan's quota instead of stopping. A fake clock and a fake quota; nothing really sleeps."""

import threading
import time

import pytest

from hnradar import quota
from hnradar.sources import urlscan

OK = {"minute": (60, 60), "hour": (100, 100), "day": (1000, 1000)}


class Fake:
    """A quota that answers from a list (the last answer repeats) or a function, a clock that moves when the gate sleeps, and a log of what happened."""

    def __init__(self, reads=None, read_fn=None):
        self.reads, self.read_fn, self.t, self.sleeps, self.messages, self.read_count = list(reads or [OK]), read_fn, 0.0, [], [], 0

    def read(self):
        self.read_count += 1
        if self.read_fn:
            return self.read_fn()
        item = self.reads[0] if len(self.reads) == 1 else self.reads.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def clock(self):
        return self.t

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.t += seconds
        return False

    def gate(self, max_wait=3 * 3600.0):
        return quota.QuotaGate(self.read, max_wait=max_wait, announce=self.messages.append, clock=self.clock, sleep=self.sleep)


def low(window, remaining):
    answer = dict(OK)
    answer[window] = (OK[window][0], remaining)
    return answer


# ---- when to wait ----


def test_a_gate_with_plenty_left_lets_every_call_through_without_waiting():
    fake = Fake()
    gate = fake.gate()
    for _ in range(5):
        gate.wait_turn()
    assert fake.sleeps == [] and fake.messages == []


@pytest.mark.parametrize("remaining, waits", [(10, True), (9, True), (0, True), (11, False), (100, False)])
def test_it_waits_at_ten_percent_or_less_and_not_above(remaining, waits):
    """Exactly at the reserve waits; one above it goes on."""
    fake = Fake([low("hour", remaining), OK])
    fake.gate().wait_turn()
    assert bool(fake.sleeps) is waits


@pytest.mark.parametrize("window, limit, remaining, poll", [("minute", 60, 6, 5.0), ("hour", 100, 10, 60.0), ("day", 1000, 100, 300.0)])
def test_each_window_can_make_it_wait_and_is_looked_at_again_at_its_own_pace(window, limit, remaining, poll):
    fake = Fake([low(window, remaining), OK])
    fake.gate().wait_turn()
    assert fake.sleeps == [poll]


def test_the_slowest_low_window_decides_how_often_it_looks_again():
    both = {"minute": (60, 3), "hour": (100, 5), "day": (1000, 1000)}
    fake = Fake([both, OK])
    fake.gate().wait_turn()
    assert fake.sleeps == [60.0]


def test_a_window_with_a_limit_of_zero_allows_nothing_so_it_waits_and_then_stops():
    """fetch_quota accepts (0, 0) as a valid reading; a window that allows no scans must block, not be skipped."""
    fake = Fake([{"minute": (0, 0), "hour": (100, 100)}])
    with pytest.raises(quota.QuotaWaitError, match="per-minute"):
        fake.gate(max_wait=60.0).wait_turn()
    assert sum(fake.sleeps) == 60.0
    assert "0 of 0" in fake.messages[0]


def test_a_window_with_a_limit_of_zero_that_comes_back_lets_the_call_through():
    fake = Fake([{"minute": (0, 0), "hour": (100, 100)}, OK])
    fake.gate().wait_turn()
    assert fake.sleeps == [5.0]  # the minute window, looked at again after its poll


def test_it_goes_on_when_the_quota_is_back_above_the_reserve():
    fake = Fake([low("hour", 5), low("hour", 8), low("hour", 12)])
    fake.gate().wait_turn()
    assert fake.sleeps == [60.0, 60.0]  # two looks that were still low, then it went on


# ---- announcing ----


def test_the_wait_is_announced_with_the_window_and_what_is_left():
    fake = Fake([low("hour", 10), OK])
    fake.gate().wait_turn()
    assert len(fake.messages) == 1
    assert "hour" in fake.messages[0] and "10 of 100" in fake.messages[0] and "Ctrl-C" in fake.messages[0]


def test_a_long_wait_is_announced_again_every_five_minutes():
    holder = []

    def read():
        return low("hour", 5) if holder[0].t < 700 else OK

    fake = Fake(read_fn=read)
    holder.append(fake)
    fake.gate().wait_turn()
    assert len(fake.messages) == 3  # at the start, at 5 minutes and at 10 minutes
    assert "5 min" in fake.messages[1] and "10 min" in fake.messages[2]


# ---- the longest wait ----


@pytest.mark.parametrize("max_wait, sleeps", [(180.0, 3), (150.0, 3), (181.0, 4), (0.0, 0)])
def test_the_wait_ends_at_the_longest_wait(max_wait, sleeps):
    """Exactly at the limit stops; past it stops after the look that crossed it; 0 never waits."""
    fake = Fake([low("hour", 5)])
    with pytest.raises(quota.QuotaWaitError, match="hour"):
        fake.gate(max_wait).wait_turn()
    assert len(fake.sleeps) == sleeps
    assert sum(fake.sleeps) == max_wait  # the last nap is cut to the time that is left: the wait never goes past the limit


def test_a_nap_that_would_cross_the_longest_wait_is_cut_and_a_quota_back_by_then_lets_the_call_through():
    holder = []

    def read():
        return low("day", 50) if holder[0].t < 100 else OK  # back after 100 s, while a day nap would last 300 s

    fake = Fake(read_fn=read)
    holder.append(fake)
    fake.gate(max_wait=100.0).wait_turn()
    assert fake.sleeps == [100.0]


def test_with_waiting_switched_off_nothing_is_announced_and_nothing_is_slept():
    fake = Fake([low("hour", 5)])
    with pytest.raises(quota.QuotaWaitError, match="switched off"):
        fake.gate(0.0).wait_turn()
    assert fake.messages == [] and fake.sleeps == []


def test_the_message_names_the_window_and_what_to_do():
    fake = Fake([low("day", 50)])
    with pytest.raises(quota.QuotaWaitError, match="daily") as caught:
        fake.gate(0.0).wait_turn()
    assert "run" in str(caught.value) and "--max-wait" in str(caught.value)


def test_after_a_stop_every_later_call_stops_at_once_without_looking_again():
    fake = Fake([low("hour", 5)])
    gate = fake.gate(0.0)
    with pytest.raises(quota.QuotaWaitError):
        gate.wait_turn()
    reads = fake.read_count
    with pytest.raises(quota.QuotaWaitError):
        gate.wait_turn()
    assert fake.read_count == reads and fake.sleeps == []


def test_a_stop_is_a_rate_limit_error_so_the_run_stops_and_saves():
    assert issubclass(quota.QuotaWaitError, urlscan.RateLimitError)
    assert not issubclass(urlscan.Cancelled, urlscan.RateLimitError)  # a cancel is not a limit: those jobs are "not run", not "stopped"


# ---- counting and looking again ----


def test_each_submission_is_counted_and_the_quota_is_read_again_when_the_count_reaches_the_reserve():
    fake = Fake([{"hour": (100, 12)}, {"hour": (100, 50)}])
    gate = fake.gate()
    for _ in range(4):
        gate.wait_turn()
    assert fake.read_count == 2 and fake.sleeps == []  # 12 -> 11 -> 10: the third call looks again and finds 50


def test_the_quota_is_read_again_every_ten_submissions():
    fake = Fake()
    gate = fake.gate()
    for _ in range(7):
        gate.wait_turn()
    assert fake.read_count == 1
    for _ in range(4):
        gate.wait_turn()
    assert fake.read_count == 2  # 11 calls: the first read, and one after ten submissions


# ---- the quota cannot be read ----


def test_a_quota_that_cannot_be_read_never_stops_the_run():
    fake = Fake([urlscan.UrlscanError("urlscan.io answered HTTP 503")])
    gate = fake.gate()
    for _ in range(3):
        gate.wait_turn()
    assert fake.sleeps == []


def test_a_quota_that_cannot_be_read_is_said_once_and_says_what_it_means():
    """A fallback must be told in the output (the repo rule): once, with the reason, not on every call."""
    fake = Fake([urlscan.UrlscanError("urlscan.io answered HTTP 503")])
    gate = fake.gate()
    for _ in range(4):
        gate.wait_turn()
    assert len(fake.messages) == 1
    assert "503" in fake.messages[0] and "429" in fake.messages[0] and "without a count" in fake.messages[0]
    for _ in range(3):  # and a second and a third failure, each after the backoff, are not told again
        fake.t += quota.READ_BACKOFF + 1
        gate.wait_turn()
    assert fake.read_count == 4 and len(fake.messages) == 1


def test_after_a_failed_read_the_quota_is_not_asked_again_before_the_backoff_is_over():
    """Every call used to ask again, under the shared lock: with a quota endpoint that times out, every scan waited for the timeout."""
    fake = Fake([urlscan.UrlscanError("timed out")])
    gate = fake.gate()
    for _ in range(5):
        gate.wait_turn()
    assert fake.read_count == 1
    fake.t += quota.READ_BACKOFF - 1
    gate.wait_turn()
    assert fake.read_count == 1  # one second short of the backoff
    fake.t += 1  # exactly at the end of the backoff
    gate.wait_turn()
    assert fake.read_count == 2


def test_a_quota_that_can_be_read_again_is_said_too():
    fake = Fake([urlscan.UrlscanError("timed out"), OK])
    gate = fake.gate()
    gate.wait_turn()
    fake.t += quota.READ_BACKOFF + 1
    gate.wait_turn()
    assert len(fake.messages) == 2 and "again" in fake.messages[1]
    fake.t += quota.READ_BACKOFF + 1
    for _ in range(3):
        gate.wait_turn()
    assert len(fake.messages) == 2  # said once, not on every good read


def test_a_read_that_fails_while_waiting_lets_it_go_on():
    fake = Fake([low("hour", 5), urlscan.UrlscanError("timed out")])
    fake.gate().wait_turn()
    assert fake.sleeps == [60.0]


# ---- Ctrl-C ----


def test_a_cancel_wakes_a_waiting_call_at_once():
    holder = []
    fake = Fake([low("hour", 5)])

    def sleep(seconds):
        holder[0].cancel()
        return True

    gate = quota.QuotaGate(fake.read, max_wait=3600.0, clock=fake.clock, sleep=sleep)
    holder.append(gate)
    with pytest.raises(urlscan.Cancelled):
        gate.wait_turn()


def test_a_cancel_is_seen_even_when_the_sleep_does_not_say_so():
    holder = []
    fake = Fake([low("hour", 5)])

    def sleep(seconds):
        holder[0].cancel()
        fake.sleep(seconds)  # the clock moves, so a gate that missed the cancel ends at the longest wait and the test fails instead of looping
        return False  # a sleep that did not notice

    gate = quota.QuotaGate(fake.read, max_wait=3600.0, clock=fake.clock, sleep=sleep)
    holder.append(gate)
    with pytest.raises(urlscan.Cancelled):
        gate.wait_turn()


def test_a_cancel_that_comes_while_the_quota_is_being_read_stops_the_call():
    """A call that was already inside the gate must not come out with permission to scan after Ctrl-C."""
    holder = []

    def read():
        holder[0].cancel()
        return OK

    fake = Fake(read_fn=read)
    gate = fake.gate()
    holder.append(gate)
    with pytest.raises(urlscan.Cancelled):
        gate.wait_turn()


def test_a_cancelled_gate_refuses_new_calls():
    fake = Fake()
    gate = fake.gate()
    gate.cancel()
    with pytest.raises(urlscan.Cancelled):
        gate.wait_turn()
    assert fake.read_count == 0


def test_a_cancel_wakes_a_real_waiting_thread():
    gate = quota.QuotaGate(lambda: low("hour", 5), max_wait=3600.0)
    errors = []

    def wait():
        try:
            gate.wait_turn()
        except urlscan.Cancelled as exc:
            errors.append(exc)

    thread = threading.Thread(target=wait)
    thread.start()
    time.sleep(0.05)
    gate.cancel()
    thread.join(timeout=5)
    assert not thread.is_alive() and len(errors) == 1


# ---- a pause after a 429 ----


def test_a_429_that_comes_while_the_quota_is_being_read_still_makes_the_next_call_read_again():
    """The read that was running when the 429 came is older than the 429: it must not clear the "read again" mark."""
    holder = []
    state = {"first": True}

    def read():
        if state["first"]:
            state["first"] = False
            holder[0].rest(5.0)  # another worker gets a 429 while this read is in flight
        return OK

    fake = Fake(read_fn=read)
    gate = fake.gate()
    holder.append(gate)
    gate.wait_turn()
    gate.wait_turn()
    assert fake.read_count == 2
    assert fake.sleeps == [5.0]  # and the pause was slept before that second read


def test_a_rest_pauses_the_next_call_for_that_long_and_looks_at_the_quota_again():
    fake = Fake()
    gate = fake.gate()
    gate.wait_turn()
    gate.rest(30.0)
    gate.wait_turn()
    assert sum(fake.sleeps) == pytest.approx(30.0)
    assert fake.read_count == 2


def test_a_pause_that_another_worker_extends_while_it_sleeps_is_slept_to_its_new_end():
    fake = Fake()
    holder = []
    extended = []

    def sleep(seconds):
        fake.sleeps.append(seconds)
        fake.t += seconds
        if not extended:  # a worker that is mid-scan gets a 429 and asks for a longer pause
            extended.append(True)
            holder[0].rest(20.0)
        return False

    gate = quota.QuotaGate(fake.read, max_wait=3600.0, clock=fake.clock, sleep=sleep)
    holder.append(gate)
    gate.rest(30.0)
    gate.wait_turn()
    assert fake.sleeps == [30.0, 20.0]


def test_a_gate_that_fails_while_a_call_sleeps_in_a_pause_does_not_let_that_call_through():
    fake = Fake()
    holder = []

    def sleep(seconds):
        fake.sleeps.append(seconds)
        fake.t += seconds
        try:
            holder[0].rest(10_000.0)  # another worker's 429 asks for more than the run may wait: the gate fails
        except quota.QuotaWaitError:
            pass
        return False

    gate = quota.QuotaGate(fake.read, max_wait=60.0, clock=fake.clock, sleep=sleep)
    holder.append(gate)
    gate.rest(30.0)
    with pytest.raises(quota.QuotaWaitError):
        gate.wait_turn()
    assert fake.read_count == 0  # it stopped in the pause: no quota was read on the way to a scan that must not happen


def test_a_rest_longer_than_the_longest_wait_stops_the_run():
    fake = Fake()
    gate = fake.gate(max_wait=60.0)
    with pytest.raises(quota.QuotaWaitError):
        gate.rest(61.0)
    with pytest.raises(quota.QuotaWaitError):
        gate.wait_turn()


def test_a_rest_exactly_at_the_longest_wait_is_taken():
    fake = Fake()
    gate = fake.gate(max_wait=60.0)
    gate.rest(60.0)
    gate.wait_turn()
    assert sum(fake.sleeps) == pytest.approx(60.0)


# ---- several workers ----


def test_several_workers_at_a_low_gate_go_on_together_and_only_one_reads_at_a_time():
    state = {"active": 0, "peak": 0, "reads": 0}
    lock = threading.Lock()

    def read():
        with lock:
            state["active"] += 1
            state["peak"] = max(state["peak"], state["active"])
            state["reads"] += 1
            answer = low("hour", 5) if state["reads"] < 3 else OK
        time.sleep(0.01)
        with lock:
            state["active"] -= 1
        return answer

    gate = quota.QuotaGate(read, max_wait=3600.0, sleep=lambda seconds: False)
    done = []
    threads = [threading.Thread(target=lambda: (gate.wait_turn(), done.append(1))) for _ in range(5)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    assert len(done) == 5
    assert state["peak"] == 1


# ---- the 429 retry ----


class FakeGate:
    def __init__(self):
        self.turns, self.rests, self.events = 0, [], []

    def wait_turn(self):
        self.turns += 1

    def wait_pause(self):
        self.events.append("wait_pause")

    def rest(self, seconds):
        self.rests.append(seconds)
        self.events.append(f"rest:{seconds:g}")


def checker(*outcomes):
    queue = list(outcomes)

    def check(url, **kwargs):
        assert kwargs["before_submit"]  # the gate is called before every real submission
        assert "sleep" not in kwargs  # a check keeps its own waits: a scan that was accepted finishes and is saved when Ctrl-C comes (only the gate's waits are cut short)
        outcome = queue.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    return check


def test_a_check_that_works_is_returned_and_never_rests():
    gate = FakeGate()
    assert quota.with_quota(checker("clean"), gate)("https://a.example/") == "clean"
    assert gate.rests == []


def test_a_429_is_waited_out_with_the_seconds_urlscan_gave_and_the_link_is_retried():
    gate = FakeGate()
    check = quota.with_quota(checker(urlscan.RateLimitError("limit", wait=37), "clean"), gate)
    assert check("https://a.example/") == "clean"
    assert gate.rests == [37 + quota.REST_MARGIN]


def test_a_429_that_asks_for_zero_seconds_rests_only_the_margin_not_the_default():
    gate = FakeGate()
    quota.with_quota(checker(urlscan.RateLimitError("limit", wait=0), "clean"), gate)("https://a.example/")
    assert gate.rests == [0 + quota.REST_MARGIN]


SCAN = "01a235e3-2bf9-76ae-a954-322d52a91771"


def recording_checker(*outcomes):
    """Like `checker`, and it remembers the `resume` that each call was given."""
    queue, seen = list(outcomes), []

    def check(url, **kwargs):
        seen.append(kwargs.get("resume"))
        outcome = queue.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    return check, seen


def test_a_429_on_a_result_rests_the_whole_wait_and_asks_for_the_same_scan_again():
    gate = FakeGate()
    check, seen = recording_checker(urlscan.ResultRateLimitError("limit", wait=2400, uuid=SCAN), "clean")
    assert quota.with_quota(check, gate)("https://a.example/") == "clean"
    assert seen == [None, SCAN]  # the second call resumes the scan, it does not submit the link again
    assert gate.rests == [2400 + quota.REST_MARGIN]  # the whole advertised wait, not a capped one


def test_a_429_on_a_result_without_a_wait_rests_the_default_time():
    gate = FakeGate()
    check, _ = recording_checker(urlscan.ResultRateLimitError("limit", uuid=SCAN), "clean")
    quota.with_quota(check, gate)("https://a.example/")
    assert gate.rests == [quota.DEFAULT_REST + quota.REST_MARGIN]


def test_a_429_on_a_result_that_keeps_coming_stops_after_two_retries_and_always_asks_for_the_same_scan():
    gate = FakeGate()
    check, seen = recording_checker(*[urlscan.ResultRateLimitError("limit", wait=1, uuid=SCAN)] * 3)
    with pytest.raises(urlscan.ResultRateLimitError):  # a RateLimitError: the run stops like for any rate limit
        quota.with_quota(check, gate)("https://a.example/")
    assert seen == [None, SCAN, SCAN] and len(gate.rests) == 2


def test_a_429_on_a_scan_and_then_one_on_its_result_share_the_two_retries():
    gate = FakeGate()
    check, seen = recording_checker(urlscan.RateLimitError("limit", wait=1), urlscan.ResultRateLimitError("limit", wait=1, uuid=SCAN), "clean")
    assert quota.with_quota(check, gate)("https://a.example/") == "clean"
    assert seen == [None, None, SCAN]


def test_a_wait_after_a_result_429_that_is_longer_than_the_run_may_wait_stops_the_run():
    class LimitedGate(FakeGate):
        def rest(self, seconds):
            raise quota.QuotaWaitError("longer than --max-wait")

    check, seen = recording_checker(urlscan.ResultRateLimitError("limit", wait=9999, uuid=SCAN), "clean")
    with pytest.raises(quota.QuotaWaitError):
        quota.with_quota(check, LimitedGate())("https://a.example/")
    assert seen == [None]  # stopped: the link is not tried again


def test_a_429_without_a_wait_rests_the_default_time():
    gate = FakeGate()
    quota.with_quota(checker(urlscan.RateLimitError("limit"), "clean"), gate)("https://a.example/")
    assert gate.rests == [quota.DEFAULT_REST + quota.REST_MARGIN]


def test_a_429_that_keeps_coming_stops_after_two_retries():
    gate = FakeGate()
    check = quota.with_quota(checker(*[urlscan.RateLimitError("limit", wait=1)] * 3), gate)
    with pytest.raises(urlscan.RateLimitError):
        check("https://a.example/")
    assert len(gate.rests) == 2


def test_two_429s_then_a_result_is_still_a_result():
    gate = FakeGate()
    check = quota.with_quota(checker(urlscan.RateLimitError("limit", wait=1), urlscan.RateLimitError("limit", wait=1), "clean"), gate)
    assert check("https://a.example/") == "clean"


@pytest.mark.parametrize("error", [quota.QuotaWaitError("waited long enough"), urlscan.Cancelled("cancelled"), urlscan.KeyRejectedError("rejected"), urlscan.UrlscanError("HTTP 503")])
def test_only_a_429_is_retried(error):
    gate = FakeGate()
    with pytest.raises(type(error)):
        quota.with_quota(checker(error, "clean"), gate)("https://a.example/")
    assert gate.rests == []


# ---- a scan that is asked for again sits out the pause first (issue 131 review) ----


def test_a_scan_that_is_asked_for_again_sits_out_the_pause_before_it_is_asked_for():
    """The resumed call skips the gate's turn (nothing is sent), so the retry itself has to wait at the gate."""
    gate = FakeGate()
    queue = [urlscan.ResultRateLimitError("limit", wait=30, uuid=SCAN), "clean"]

    def check(url, **kwargs):
        gate.events.append("check:resume" if kwargs.get("resume") else "check")
        outcome = queue.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    assert quota.with_quota(check, gate)("https://a.example/") == "clean"
    assert gate.events == ["check", f"rest:{30 + quota.REST_MARGIN:g}", "wait_pause", "check:resume"]


def test_a_scan_that_was_sent_again_after_a_429_on_a_scan_does_not_use_wait_pause_because_the_gates_turn_does_the_waiting():
    gate = FakeGate()
    check, seen = recording_checker(urlscan.RateLimitError("limit", wait=1), "clean")
    quota.with_quota(check, gate)("https://a.example/")
    assert "wait_pause" not in gate.events and seen == [None, None]


def test_with_a_real_gate_the_second_request_for_a_result_comes_after_the_whole_pause():
    """The case the retry tests missed: a wait of 30 seconds, not 0."""
    fake = Fake()
    gate = fake.gate()
    times = []
    queue = [urlscan.ResultRateLimitError("limit", wait=30, uuid=SCAN), "clean"]

    def check(url, **kwargs):
        times.append(fake.t)
        if not kwargs.get("resume"):
            kwargs["before_submit"]()  # a real check asks the gate once before it sends a scan
        outcome = queue.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    assert quota.with_quota(check, gate)("https://a.example/") == "clean"
    assert len(times) == 2 and times[1] - times[0] >= 30 + quota.REST_MARGIN


def test_wait_pause_sleeps_out_the_pause_and_asks_nothing_of_the_quota():
    fake = Fake()
    gate = fake.gate()
    gate.rest(30.0)
    gate.wait_pause()
    assert fake.sleeps == [30.0] and fake.read_count == 0


def test_wait_pause_with_no_pause_does_not_sleep():
    fake = Fake()
    fake.gate().wait_pause()
    assert fake.sleeps == [] and fake.read_count == 0


def test_wait_pause_refuses_a_cancelled_gate_and_a_failed_one():
    cancelled = Fake().gate()
    cancelled.cancel()
    with pytest.raises(urlscan.Cancelled):
        cancelled.wait_pause()
    fake = Fake()
    failed = fake.gate(max_wait=60.0)
    with pytest.raises(quota.QuotaWaitError):
        failed.rest(61.0)
    with pytest.raises(quota.QuotaWaitError):
        failed.wait_pause()


def test_a_pause_that_another_worker_extends_while_wait_pause_sleeps_is_slept_to_its_new_end():
    fake = Fake()
    holder, extended = [], []

    def sleep(seconds):
        fake.sleeps.append(seconds)
        fake.t += seconds
        if not extended:
            extended.append(True)
            holder[0].rest(20.0)
        return False

    gate = quota.QuotaGate(fake.read, max_wait=3600.0, clock=fake.clock, sleep=sleep)
    holder.append(gate)
    gate.rest(30.0)
    gate.wait_pause()
    assert fake.sleeps == [30.0, 20.0]
