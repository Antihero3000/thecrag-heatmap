import logging
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

import httpx

LOG = logging.getLogger(__name__)
ENDPOINT = "https://www.thecrag.com/api/logbook/ascents"


class APIError(Exception):
    pass


def integer(value):
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if isinstance(value, str) and value.isascii() and value.isdecimal() and len(value) <= 19:
        return int(value)
    return None


@dataclass(frozen=True)
class Page:
    ascents: list[dict]
    total: int
    size: int


def retry_after(value):
    if value is None:
        return 0
    seconds = integer(value.strip())
    if seconds is not None:
        return seconds
    try:
        date = parsedate_to_datetime(value)
        return max(0, (date - datetime.now(UTC)).total_seconds())
    except (ValueError, TypeError, OverflowError):
        return 0


class APIClient:
    def __init__(self, key, client, sleep=time.sleep):
        self.key = key
        self.client = client
        self.sleep = sleep
        self.requests = 0

    def get_page(self, page, since):
        if not self.key:
            raise APIError("THECRAG_API_KEY is missing. Add your personal API key to .env.")
        params = {"page": page}
        if since is not None:
            params["since"] = since
        for attempt in range(3):
            delay = 2 ** attempt
            self.requests += 1
            try:
                response = self.client.get(
                    ENDPOINT, params=params, headers={"X-CData-Key": f"key={self.key}"},
                    timeout=httpx.Timeout(20, connect=5), follow_redirects=False,
                )
            except httpx.TransportError:
                error = "theCrag could not be reached or the request timed out."
            else:
                status = response.status_code
                if status == 200:
                    return self._decode(response, page)
                if status == 401:
                    raise APIError("The theCrag API key is invalid, expired, or revoked.")
                if status == 403:
                    raise APIError("theCrag denied access. Check your Supporter status and API key.")
                if status == 429:
                    error = "theCrag rate limit reached. Check your weekly token budget under Settings → API Keys."
                elif 500 <= status < 600:
                    error = f"theCrag returned a server error (HTTP {status})."
                else:
                    raise APIError(f"Unexpected response from theCrag (HTTP {status}).")
                delay = max(delay, retry_after(response.headers.get("Retry-After")))
            if attempt == 2 or delay > 30:
                raise APIError(error)
            LOG.warning("%s Retrying page %s in %.1f s.", error, page, delay)
            self.sleep(delay)
        raise AssertionError("Retry loop ended without a result")

    @staticmethod
    def _decode(response, requested):
        try:
            data = response.json()["data"]
            current = integer(data["page"])
            total = integer(data["numberAscents"])
            size = integer(data["perPage"])
            ascents = data["ascents"]
        except (ValueError, TypeError, KeyError):
            raise APIError("theCrag returned an invalid logbook response.") from None
        if (
            current != requested or total is None or total < 0 or size is None or size < 1
            or not isinstance(ascents, list) or not all(isinstance(item, dict) for item in ascents)
            or len(ascents) != min(size, max(0, total - (requested - 1) * size))
        ):
            raise APIError(f"Incomplete or invalid pagination on page {requested}.")
        return Page(ascents, total, size)
