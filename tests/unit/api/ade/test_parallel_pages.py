"""Tests for fetching the pages after the first one in parallel."""

import re
import threading
import time
from collections.abc import Callable

import pytest
import requests

from iructl.api import AppleAdeResource
from tests.fixtures.ade import ade_device, page

_BASE = "https://tenant.api.example.test/api/v1/integrations/apple/ade/devices/"
_PAGE_SIZE = 5
_TIMEOUT = 2.0


def _page_number(path: str) -> int:
    """Return the page number in a request path; the first request has none."""
    match = re.search(r"[?&]page=(\d+)", path)
    return int(match.group(1)) if match else 1


def _rows(number: int) -> list[dict]:
    """Build one page of distinct devices; the serial encodes the page number."""
    return [
        {
            **ade_device(f"00000000-0000-4000-8000-{number:04d}{index:08d}"),
            "serial_number": f"P{number:02d}-{index}",
        }
        for index in range(_PAGE_SIZE)
    ]


@pytest.fixture
def serve_pages(
    monkeypatch: pytest.MonkeyPatch,
    response_factory: Callable[[int, dict | bytes], requests.Response],
) -> Callable[..., list[str]]:
    """Serve numbered device pages by path, so the call order does not matter.

    The returned list records every requested path. A handler maps a page
    number to a callable that runs before the response, to delay or to fail.
    """

    def _serve(
        total: int, *, count: int | None = None, hooks: dict[int, Callable[[], None]] | None = None
    ) -> list[str]:
        paths: list[str] = []
        lock = threading.Lock()
        last = -(-total // _PAGE_SIZE)

        def mock_get(self: object, path: str) -> requests.Response:
            with lock:
                paths.append(path)
            number = _page_number(path)
            if hooks and number in hooks:
                hooks[number]()
            next_url = f"{_BASE}?page={number + 1}&source=test" if number < last else None
            return response_factory(
                200, page(_rows(number), next_url=next_url, count=total if count is None else count)
            )

        monkeypatch.setattr("iructl.api.client.ApiClient.get", mock_get)
        return paths

    return _serve


def test_later_pages_are_requested_together(
    ade_resource: AppleAdeResource, serve_pages: Callable[..., list[str]]
) -> None:
    """Pages 2 to 4 wait for each other, so a sequential fetch would time out."""
    barrier = threading.Barrier(3, timeout=_TIMEOUT)
    serve_pages(20, hooks=dict.fromkeys((2, 3, 4), barrier.wait))

    result = ade_resource.list_devices()

    assert len(result.results) == 20


def test_results_keep_page_order_when_pages_finish_out_of_order(
    ade_resource: AppleAdeResource, serve_pages: Callable[..., list[str]]
) -> None:
    """A slow page 2 must still come before page 3 in the result."""
    serve_pages(15, hooks={2: lambda: time.sleep(0.2)})

    serials = [device.serial_number for device in ade_resource.list_devices().results]

    assert [serial[:3] for serial in serials[::_PAGE_SIZE]] == ["P01", "P02", "P03"]


def test_page_count_comes_from_the_total(ade_resource: AppleAdeResource, serve_pages: Callable[..., list[str]]) -> None:
    """Seven pages of five hold 35 devices, so exactly pages 1 to 7 are requested."""
    paths = serve_pages(35)

    ade_resource.list_devices()

    assert sorted(_page_number(path) for path in paths) == [1, 2, 3, 4, 5, 6, 7]


def test_limit_requests_only_the_pages_it_needs(
    ade_resource: AppleAdeResource, serve_pages: Callable[..., list[str]]
) -> None:
    """A limit of 12 needs three pages of five, even when more exist."""
    paths = serve_pages(35)

    result = ade_resource.list_devices(limit=12)

    assert sorted(_page_number(path) for path in paths) == [1, 2, 3]
    assert len(result.results) == 12


def test_at_most_four_requests_run_at_once(
    ade_resource: AppleAdeResource, serve_pages: Callable[..., list[str]]
) -> None:
    """The worker pool is capped, so a large tenant does not flood the API."""
    active = 0
    peak = 0
    lock = threading.Lock()

    def track() -> None:
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        time.sleep(0.05)
        with lock:
            active -= 1

    serve_pages(50, hooks=dict.fromkeys(range(2, 11), track))

    ade_resource.list_devices()

    assert peak == 4


def test_a_failed_page_raises(ade_resource: AppleAdeResource, serve_pages: Callable[..., list[str]]) -> None:
    """An error on any page fails the whole listing instead of returning partial data."""

    def fail() -> None:
        raise requests.ConnectionError("boom")

    serve_pages(20, hooks={3: fail})

    with pytest.raises(requests.ConnectionError):
        ade_resource.list_devices()


def test_a_next_link_without_a_page_number_is_followed_in_order(
    ade_resource: AppleAdeResource,
    patch_api_get: Callable[..., list[str]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
) -> None:
    """Offset-style links cannot be computed ahead, so they are followed one by one."""
    second = f"{_BASE}?limit=5&offset=5"
    paths = patch_api_get(
        response_factory(200, page(_rows(1), next_url=second, count=10)),
        response_factory(200, page(_rows(2), count=10)),
    )

    result = ade_resource.list_devices()

    assert paths[1] == second
    assert len(result.results) == 10


def test_a_mismatched_listing_logs_a_warning(
    ade_resource: AppleAdeResource,
    serve_pages: Callable[..., list[str]],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A row count that differs from the reported total means the listing changed."""
    serve_pages(10, count=8)

    with caplog.at_level("WARNING"):
        ade_resource.list_devices()

    assert "10 of 8" in caplog.text
