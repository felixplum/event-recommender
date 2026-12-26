import time
from collections.abc import Callable

import httpx

from event_scout.models import Page


class FetchError(Exception):
    pass


def retryable_status(status_code: int) -> bool:
    return status_code == 429 or 500 <= status_code <= 599


class PageFetcher:
    def __init__(
        self,
        timeout_seconds: float,
        max_attempts: int = 3,
        client: httpx.Client | None = None,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        self._timeout = timeout_seconds
        self._max_attempts = max_attempts
        self._client = client or httpx.Client(timeout=timeout_seconds)
        self._sleeper = sleeper

    def fetch(self, url: str) -> Page:
        last_error = "unknown error"
        attempts_made = 0
        for attempt in range(self._max_attempts):
            attempts_made = attempt + 1
            try:
                response = self._client.get(
                    url,
                    follow_redirects=True,
                    timeout=self._timeout,
                    headers={"User-Agent": "EventScout/0.1"},
                )
            except httpx.HTTPError:
                last_error = "network error"
            else:
                if response.status_code == 200:
                    return Page(url=str(response.url), html=response.text)
                last_error = f"HTTP {response.status_code}"
                if not retryable_status(response.status_code):
                    break
            if attempt + 1 < self._max_attempts:
                self._sleeper(0.5 * (2**attempt))
        raise FetchError(f"Fetching {url} failed after {attempts_made} attempts: {last_error}")
