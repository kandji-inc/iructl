"""Tests for the paginated ADE list endpoints."""

from collections.abc import Callable

import requests

from iructl.api import AppleAdeResource
from tests.fixtures.ade import ES_TOKEN_ID, ROUTING_TOKEN_ID, ade_device, ade_token, page


def test_list_requests_the_trailing_slash_path(
    ade_resource: AppleAdeResource,
    patch_api_get: Callable[..., list[str]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
) -> None:
    """The integrations list endpoint requires its trailing slash."""
    paths = patch_api_get(response_factory(200, page([ade_token()])))

    ade_resource.list()

    assert paths == ["/api/v1/integrations/apple/ade/"]


def test_list_follows_pagination(
    ade_resource: AppleAdeResource,
    patch_api_get: Callable[..., list[str]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
) -> None:
    """Every page is collected and the reported count is preserved."""
    next_url = "https://tenant.api.kandji.io/api/v1/integrations/apple/ade/?page=2"
    paths = patch_api_get(
        response_factory(200, page([ade_token(ES_TOKEN_ID)], next_url=next_url, count=2)),
        response_factory(200, page([ade_token(ROUTING_TOKEN_ID, use_blueprint_routing=True)], count=2)),
    )

    result = ade_resource.list()

    assert paths == ["/api/v1/integrations/apple/ade/", next_url]
    assert result.count == 2
    assert [token.id for token in result.results] == [ES_TOKEN_ID, ROUTING_TOKEN_ID]


def test_list_normalizes_ids_and_ignores_unknown_fields(
    ade_resource: AppleAdeResource,
    patch_api_get: Callable[..., list[str]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
) -> None:
    """Mixed-case ids are lowered and unmodeled API fields are dropped."""
    patch_api_get(response_factory(200, page([ade_token()])))

    token = ade_resource.list().results[0]

    assert token.id == ES_TOKEN_ID
    assert not hasattr(token, "future_api_field")


def test_list_labels_routing_tokens(
    ade_resource: AppleAdeResource,
    patch_api_get: Callable[..., list[str]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
) -> None:
    """A Blueprint Routing token has no blueprint, so it gets the routing label."""
    patch_api_get(response_factory(200, page([ade_token(use_blueprint_routing=True)])))

    token = ade_resource.list().results[0]

    assert token.blueprint is None
    assert token.blueprint_label == "(blueprint routing)"


def test_list_devices_scoped_to_a_token(
    ade_resource: AppleAdeResource,
    patch_api_get: Callable[..., list[str]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
) -> None:
    """Passing a token id targets that integration's own devices endpoint."""
    paths = patch_api_get(response_factory(200, page([ade_device()])))

    ade_resource.list_devices(ade_token_id=ES_TOKEN_ID)

    assert paths == [f"/api/v1/integrations/apple/ade/{ES_TOKEN_ID}/devices/"]


def test_list_devices_tenant_wide(
    ade_resource: AppleAdeResource,
    patch_api_get: Callable[..., list[str]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
) -> None:
    """Omitting the token id queries every ADE device in the tenant."""
    paths = patch_api_get(response_factory(200, page([ade_device()])))

    ade_resource.list_devices()

    assert paths == ["/api/v1/integrations/apple/ade/devices"]


def test_list_devices_parses_pending_enrollment(
    ade_resource: AppleAdeResource,
    patch_api_get: Callable[..., list[str]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
) -> None:
    """A null mdm_device means the device is still awaiting enrollment."""
    patch_api_get(response_factory(200, page([ade_device(enrolled=True), ade_device(enrolled=False)])))

    enrolled, pending = ade_resource.list_devices().results

    assert enrolled.is_enrolled is True
    assert enrolled.mdm_device is not None
    assert pending.is_enrolled is False
    assert pending.mdm_device is None
