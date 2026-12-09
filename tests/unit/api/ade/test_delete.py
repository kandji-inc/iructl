"""Tests for the ADE integration DELETE endpoint."""

from collections.abc import Callable
from typing import Any

import requests

from iructl.api import AppleAdeResource
from tests.fixtures.ade import ES_TOKEN_ID


def test_delete_targets_the_integration_with_no_trailing_slash(
    ade_resource: AppleAdeResource,
    patch_api_delete: Callable[[requests.Response], dict[str, Any]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
) -> None:
    """The path matches get's shape, not list's trailing-slash shape."""
    captured = patch_api_delete(response_factory(204, b""))

    ade_resource.delete(ES_TOKEN_ID)

    assert captured["path"] == f"/api/v1/integrations/apple/ade/{ES_TOKEN_ID}"


def test_delete_returns_none_and_makes_no_read(
    ade_resource: AppleAdeResource,
    patch_api_get: Callable[..., list[str]],
    patch_api_delete: Callable[[requests.Response], dict[str, Any]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
) -> None:
    """Unlike update, delete needs no current state, so it must not spend a GET."""
    paths = patch_api_get(response_factory(200, b""))
    patch_api_delete(response_factory(204, b""))

    result = ade_resource.delete(ES_TOKEN_ID)

    assert result is None
    assert paths == []
