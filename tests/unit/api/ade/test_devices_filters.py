"""Tests for query-string construction on the ADE device list endpoint."""

from collections.abc import Callable
from urllib.parse import parse_qs, urlparse

import requests

from iructl.api import AppleAdeResource
from tests.fixtures.ade import BLUEPRINT_ID, ES_TOKEN_ID, ade_device, page


def test_unset_filters_are_omitted(
    ade_resource: AppleAdeResource,
    patch_api_get: Callable[..., list[str]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
) -> None:
    """No filters means no query string at all, not a run of empty parameters."""
    paths = patch_api_get(response_factory(200, page([ade_device()])))

    ade_resource.list_devices()

    assert paths == ["/api/v1/integrations/apple/ade/devices"]
    assert "?" not in paths[0]


def test_set_filters_are_encoded(
    ade_resource: AppleAdeResource,
    patch_api_get: Callable[..., list[str]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
) -> None:
    """Provided filters land in the query string; unset ones stay out of it."""
    paths = patch_api_get(response_factory(200, page([ade_device()])))

    ade_resource.list_devices(serial_number="SERIAL0000001", blueprint_id=BLUEPRINT_ID, os="OSX")

    query = parse_qs(urlparse(paths[0]).query)
    assert query == {"serial_number": ["SERIAL0000001"], "blueprint_id": [BLUEPRINT_ID], "os": ["OSX"]}


def test_filters_with_special_characters_are_urlencoded(
    ade_resource: AppleAdeResource,
    patch_api_get: Callable[..., list[str]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
) -> None:
    """A model filter contains spaces and quotes, so it must be percent-encoded."""
    paths = patch_api_get(response_factory(200, page([ade_device()])))

    ade_resource.list_devices(model='MacBook Pro 14"')

    assert " " not in paths[0]
    assert parse_qs(urlparse(paths[0]).query)["model"] == ['MacBook Pro 14"']


def test_token_scoped_filters_keep_the_trailing_slash(
    ade_resource: AppleAdeResource,
    patch_api_get: Callable[..., list[str]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
) -> None:
    """The query string appends after the path's trailing slash, not before it."""
    paths = patch_api_get(response_factory(200, page([ade_device()])))

    ade_resource.list_devices(ade_token_id=ES_TOKEN_ID, profile_status="assigned")

    assert paths[0].startswith(f"/api/v1/integrations/apple/ade/{ES_TOKEN_ID}/devices/?")
    assert parse_qs(urlparse(paths[0]).query)["profile_status"] == ["assigned"]
