"""Tests for the device limit, the page-following stop, and the macOS name."""

from collections.abc import Callable

import requests

from iructl.api import AppleAdeResource
from tests.fixtures.ade import ade_device, page

_NEXT = "https://tenant.api.example.test/api/v1/integrations/apple/ade/devices/?page=2"


def _devices(count: int) -> list[dict]:
    """Build count distinct device payloads."""
    return [
        {**ade_device(f"00000000-0000-4000-8000-{index:012d}"), "serial_number": f"SERIAL{index:07d}"}
        for index in range(count)
    ]


def test_limit_below_the_first_page_makes_one_request(
    ade_resource: AppleAdeResource,
    patch_api_get: Callable[..., list[str]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
) -> None:
    """A limit that the first page satisfies never requests the next page."""
    paths = patch_api_get(response_factory(200, page(_devices(5), next_url=_NEXT, count=12)))

    result = ade_resource.list_devices(limit=3)

    assert len(paths) == 1
    assert len(result.results) == 3
    assert result.count == 12


def test_limit_above_the_first_page_follows_next_until_met(
    ade_resource: AppleAdeResource,
    patch_api_get: Callable[..., list[str]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
) -> None:
    """The second page is fetched, and the total is cut to the limit."""
    paths = patch_api_get(
        response_factory(200, page(_devices(5), next_url=_NEXT, count=12)),
        response_factory(200, page(_devices(5), count=12)),
    )

    result = ade_resource.list_devices(limit=7)

    assert len(paths) == 2
    assert len(result.results) == 7


def test_no_limit_follows_every_page(
    ade_resource: AppleAdeResource,
    patch_api_get: Callable[..., list[str]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
) -> None:
    """Without a limit, every page is collected."""
    paths = patch_api_get(
        response_factory(200, page(_devices(5), next_url=_NEXT, count=10)),
        response_factory(200, page(_devices(5), count=10)),
    )

    result = ade_resource.list_devices()

    assert len(paths) == 2
    assert len(result.results) == 10


def test_macos_filter_is_sent_as_the_api_name(
    ade_resource: AppleAdeResource,
    patch_api_get: Callable[..., list[str]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
) -> None:
    """The API only knows OSX, so macOS (any case) is translated in the query."""
    paths = patch_api_get(response_factory(200, page([])))

    ade_resource.list_devices(os="macOS")

    assert "os=OSX" in paths[0]


def test_api_os_name_is_shown_as_macos(
    ade_resource: AppleAdeResource,
    patch_api_get: Callable[..., list[str]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
) -> None:
    """The payload model renames OSX to macOS, and leaves other names alone."""
    ios = {**ade_device("00000000-0000-4000-8000-000000000099"), "os": "iOS"}
    patch_api_get(response_factory(200, page([ade_device(), ios])))

    mac, phone = ade_resource.list_devices().results

    assert mac.os == "macOS"
    assert phone.os == "iOS"
