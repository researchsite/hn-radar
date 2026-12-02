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


def test_a_window_with_a_limit_of_zero_is_ignored():
    fake = Fake([{"minute": (0, 0), "hour": (100, 100)}])
    fake.gate().wait_turn()
    assert fake.sleeps == []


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


def test_a_rest_pauses_the_next_call_for_that_long_and_looks_at_the_quota_again():
    fake = Fake()
    gate = fake.gate()
    gate.wait_turn()
    gate.rest(30.0)
    gate.wait_turn()
    assert sum(fake.sleeps) == pytest.approx(30.0)
    assert fake.read_count == 2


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
        self.turns, self.rests = 0, []

    def wait_turn(self):
        self.turns += 1

    def rest(self, seconds):
        self.rests.append(seconds)


def checker(*outcomes):
    queue = list(outcomes)

    def check(url, **kwargs):
        assert kwargs["before_submit"]  # the gate is called before every real submission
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
