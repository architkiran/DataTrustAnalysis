"""HTTP client with rate limiting, retries and exponential backoff."""
from __future__ import annotations

import time
from dataclasses import dataclass

import requests


class RateLimiter:
    def __init__(self, max_rps: float, clock=time.monotonic, sleep=time.sleep):
        self.min_interval = 1.0 / max_rps
        self._clock, self._sleep = clock, sleep
        self._last = None

    def wait(self) -> None:
        now = self._clock()
        if self._last is not None:
            gap = self.min_interval - (now - self._last)
            if gap > 0:
                self._sleep(gap)
                now = self._clock()
        self._last = now


@dataclass
class FetchResult:
    response: requests.Response
    latency_ms: int
    attempts: int


class FetchError(Exception):
    def __init__(self, message: str, http_status: int | None = None):
        super().__init__(message)
        self.http_status = http_status


class Fetcher:
    RETRY_STATUS = {429, 500, 502, 503, 504}

    def __init__(self, headers: dict | None = None, max_rps: float = 2.0, retries: int = 4,
                 backoff: float = 1.5, timeout: float = 30.0, session=None, sleep=time.sleep):
        self.session = session or requests.Session()
        self.session.headers.update(headers or {})
        self.limiter = RateLimiter(max_rps, sleep=sleep)
        self.retries, self.backoff, self.timeout, self._sleep = retries, backoff, timeout, sleep

    def get(self, url: str, params: dict | None = None) -> FetchResult:
        last_err, last_status = None, None
        for attempt in range(1, self.retries + 2):
            self.limiter.wait()
            t0 = time.monotonic()
            try:
                resp = self.session.get(url, params=params, timeout=self.timeout)
            except requests.RequestException as e:
                last_err, last_status = str(e), None
            else:
                latency = int((time.monotonic() - t0) * 1000)
                if resp.status_code == 200:
                    return FetchResult(resp, latency, attempt)
                last_status, last_err = resp.status_code, f"HTTP {resp.status_code}"
                if resp.status_code not in self.RETRY_STATUS:
                    raise FetchError(last_err, last_status)
                retry_after = resp.headers.get("Retry-After")
                if retry_after and retry_after.isdigit():
                    self._sleep(min(int(retry_after), 60))
            if attempt <= self.retries:
                self._sleep(self.backoff ** attempt)
        raise FetchError(f"gave up after {self.retries + 1} attempts: {last_err}", last_status)
