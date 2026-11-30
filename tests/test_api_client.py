from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import httpx
import pytest

from conftest import response
from thecrag_heatmap.api_client import APIClient, APIError, retry_after


@pytest.mark.parametrize(("status", "message"), [(401, "API key"), (403, "Supporter"), (429, "token budget")])
def test_permanent_errors_and_long_rate_limit(status, message):
    with httpx.Client(transport=httpx.MockTransport(
        lambda _: httpx.Response(status, headers={"Retry-After": "300"})
    )) as client:
        api = APIClient("test-only", client, sleep=lambda _: pytest.fail("unexpected retry"))
        with pytest.raises(APIError, match=message):
            api.get_page(1, None)
        assert api.requests == 1


def test_backoff_and_retry_after():
    replies = iter([httpx.Response(503), httpx.Response(429, headers={"Retry-After": "7"}), response([])])
    delays = []
    with httpx.Client(transport=httpx.MockTransport(lambda _: next(replies))) as client:
        api = APIClient("test-only", client, sleep=delays.append)
        assert api.get_page(1, 5).ascents == []
        assert api.requests == 3
    assert delays == [1, 7]
    assert 0 < retry_after(format_datetime(datetime.now(UTC) + timedelta(seconds=20))) <= 20


def test_timeout_is_retried_a_bounded_number_of_times():
    def timeout(request):
        raise httpx.ReadTimeout("timeout", request=request)

    delays = []
    with httpx.Client(transport=httpx.MockTransport(timeout)) as client:
        api = APIClient("test-only", client, sleep=delays.append)
        with pytest.raises(APIError, match="could not be reached"):
            api.get_page(1, None)
        assert api.requests == 3
    assert delays == [1, 2]


def test_missing_key_does_not_contact_api():
    with httpx.Client(transport=httpx.MockTransport(lambda _: pytest.fail("unexpected request"))) as client:
        with pytest.raises(APIError, match="THECRAG_API_KEY"):
            APIClient("", client).get_page(1, None)


@pytest.mark.parametrize("reply", [response([], total=2), response([], page=2), httpx.Response(200, json={})])
def test_invalid_pages_are_rejected(reply):
    with httpx.Client(transport=httpx.MockTransport(lambda _: reply)) as client:
        with pytest.raises(APIError):
            APIClient("test-only", client).get_page(1, None)
