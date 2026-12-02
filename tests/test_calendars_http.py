from datetime import date, datetime, timezone

import pytest

from datatrust import calendars as cal
from datatrust.http import FetchError, Fetcher, RateLimiter


def test_easter_and_target_days():
    assert cal.easter(2026) == date(2026, 4, 5)
    assert date(2026, 4, 3) in cal.target_closing_days(2026)   # Good Friday
    assert date(2026, 4, 6) in cal.target_closing_days(2026)   # Easter Monday
    assert not cal.is_target_day(date(2026, 12, 25))
    assert not cal.is_target_day(date(2026, 12, 5))            # Saturday
    assert cal.is_target_day(date(2026, 12, 1))


def test_last_expected_ecb_date_respects_cutoff():
    assert cal.last_expected_ecb_date(datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)) == date(2026, 12, 1)
    assert cal.last_expected_ecb_date(datetime(2026, 12, 2, 19, 0, tzinfo=timezone.utc)) == date(2026, 12, 2)
    assert cal.last_expected_ecb_date(datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc)) == date(2026, 12, 24)


def test_us_business_days():
    assert not cal.is_us_business_day(date(2026, 11, 26))  # Thanksgiving
    assert not cal.is_us_business_day(date(2026, 12, 25))
    assert cal.is_us_business_day(date(2026, 12, 1))
    assert not cal.is_us_business_day(date(2027, 12, 31))  # 1 Jan 2028 is a Saturday, observed Friday 31 Dec


def test_rate_limiter_spaces_calls():
    t = [0.0]
    slept = []
    rl = RateLimiter(5, clock=lambda: t[0], sleep=lambda s: (slept.append(s), t.__setitem__(0, t[0] + s)))
    rl.wait(); rl.wait(); rl.wait()
    assert slept == pytest.approx([0.2, 0.2])


class Resp:
    def __init__(self, status, headers=None):
        self.status_code, self.headers, self.content = status, headers or {}, b""


class Sess:
    def __init__(self, statuses):
        self.statuses, self.headers, self.calls = list(statuses), {}, 0

    def get(self, url, params=None, timeout=None):
        self.calls += 1
        return Resp(self.statuses.pop(0))


def test_fetcher_retries_then_succeeds():
    s = Sess([503, 429, 200])
    f = Fetcher(session=s, sleep=lambda x: None, max_rps=1000)
    assert f.get("http://x").attempts == 3


def test_fetcher_gives_up_and_does_not_retry_404():
    f = Fetcher(session=Sess([503] * 10), sleep=lambda x: None, max_rps=1000, retries=2)
    with pytest.raises(FetchError):
        f.get("http://x")
    s = Sess([404, 200])
    with pytest.raises(FetchError) as e:
        Fetcher(session=s, sleep=lambda x: None, max_rps=1000).get("http://x")
    assert e.value.http_status == 404 and s.calls == 1
