"""Tests for the ADE integration and device PATCH endpoints."""

from collections.abc import Callable
from typing import Any

import pytest
import requests

from iructl.api import AppleAdeResource
from tests.fixtures.ade import BLUEPRINT_ID, ENROLLED_DEVICE_ID, ES_TOKEN_ID, ade_device, ade_token


def test_update_always_sends_the_required_fields(
    ade_resource: AppleAdeResource,
    patch_api_get: Callable[..., list[str]],
    patch_api_patch: Callable[[requests.Response], dict[str, Any]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
) -> None:
    """The endpoint rejects a partial body, so phone and email ride along unchanged.

    A blueprint-only update previously sent just blueprint_id and got back
    400 {"phone": ["This field is required."], "email": [...]}.
    """
    patch_api_get(response_factory(200, ade_token()))
    captured = patch_api_patch(response_factory(200, ade_token()))

    ade_resource.update(ES_TOKEN_ID, blueprint_id=BLUEPRINT_ID)

    assert captured["path"] == f"/api/v1/integrations/apple/ade/{ES_TOKEN_ID}"
    assert captured["json"] == {
        "blueprint_id": BLUEPRINT_ID,
        # Carried over from the current integration rather than omitted.
        "phone": "1234567890",
        "email": "helpdesk@example.test",
        "use_blueprint_routing": False,
    }


def test_update_reads_current_state_before_writing(
    ade_resource: AppleAdeResource,
    patch_api_get: Callable[..., list[str]],
    patch_api_patch: Callable[[requests.Response], dict[str, Any]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
) -> None:
    """The read targets the same integration that is about to be patched."""
    paths = patch_api_get(response_factory(200, ade_token()))
    patch_api_patch(response_factory(200, ade_token()))

    ade_resource.update(ES_TOKEN_ID, phone="555")

    assert paths == [f"/api/v1/integrations/apple/ade/{ES_TOKEN_ID}"]


def test_update_preserves_the_unchanged_blueprint(
    ade_resource: AppleAdeResource,
    patch_api_get: Callable[..., list[str]],
    patch_api_patch: Callable[[requests.Response], dict[str, Any]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
) -> None:
    """A phone-only update must not detach the token from its Blueprint."""
    patch_api_get(response_factory(200, ade_token()))
    captured = patch_api_patch(response_factory(200, ade_token()))

    ade_resource.update(ES_TOKEN_ID, phone="1234567890")

    assert captured["json"]["blueprint_id"] == BLUEPRINT_ID
    assert captured["json"]["email"] == "helpdesk@example.test"


def test_update_sends_every_provided_field(
    ade_resource: AppleAdeResource,
    patch_api_get: Callable[..., list[str]],
    patch_api_patch: Callable[[requests.Response], dict[str, Any]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
) -> None:
    """Explicit arguments win over the fetched current values."""
    patch_api_get(response_factory(200, ade_token()))
    captured = patch_api_patch(response_factory(200, ade_token()))

    ade_resource.update(
        ES_TOKEN_ID,
        blueprint_id=BLUEPRINT_ID,
        phone="1",
        email="it@example.test",
        use_blueprint_routing=False,
    )

    assert captured["json"] == {
        "blueprint_id": BLUEPRINT_ID,
        "phone": "1",
        "email": "it@example.test",
        "use_blueprint_routing": False,
    }


def test_update_to_routing_nulls_the_blueprint(
    ade_resource: AppleAdeResource,
    patch_api_get: Callable[..., list[str]],
    patch_api_patch: Callable[[requests.Response], dict[str, Any]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
) -> None:
    """Routing and a specific Blueprint are mutually exclusive, so one must be null."""
    patch_api_get(response_factory(200, ade_token()))
    captured = patch_api_patch(response_factory(200, ade_token(use_blueprint_routing=True)))

    ade_resource.update(ES_TOKEN_ID, use_blueprint_routing=True)

    assert captured["json"]["use_blueprint_routing"] is True
    assert captured["json"]["blueprint_id"] is None


def test_update_off_routing_keeps_a_false_flag(
    ade_resource: AppleAdeResource,
    patch_api_get: Callable[..., list[str]],
    patch_api_patch: Callable[[requests.Response], dict[str, Any]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
) -> None:
    """False is meaningful here, so it must not be mistaken for unset."""
    patch_api_get(response_factory(200, ade_token(use_blueprint_routing=True)))
    captured = patch_api_patch(response_factory(200, ade_token()))

    ade_resource.update(ES_TOKEN_ID, use_blueprint_routing=False, blueprint_id=BLUEPRINT_ID)

    assert captured["json"]["use_blueprint_routing"] is False
    assert captured["json"]["blueprint_id"] == BLUEPRINT_ID


def test_update_blueprint_on_a_routing_token_leaves_routing(
    ade_resource: AppleAdeResource,
    patch_api_get: Callable[..., list[str]],
    patch_api_patch: Callable[[requests.Response], dict[str, Any]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
) -> None:
    """Naming a blueprint on a routing token must not be nulled by the inherited flag."""
    patch_api_get(response_factory(200, ade_token(use_blueprint_routing=True)))
    captured = patch_api_patch(response_factory(200, ade_token()))

    ade_resource.update(ES_TOKEN_ID, blueprint_id=BLUEPRINT_ID)

    assert captured["json"]["use_blueprint_routing"] is False
    assert captured["json"]["blueprint_id"] == BLUEPRINT_ID


def test_update_device_sends_only_the_provided_fields(
    ade_resource: AppleAdeResource,
    patch_api_patch: Callable[[requests.Response], dict[str, Any]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
) -> None:
    """An asset-tag-only update leaves the device's other assignments alone.

    Unlike the integration endpoint, this one accepts a partial body -- verified
    against a live tenant -- so no read-modify-write is needed.
    """
    captured = patch_api_patch(response_factory(200, ade_device()))

    ade_resource.update_device(ENROLLED_DEVICE_ID, asset_tag="TEST-001")

    assert captured["path"] == f"/api/v1/integrations/apple/ade/devices/{ENROLLED_DEVICE_ID}"
    assert captured["json"] == {"asset_tag": "TEST-001"}


def test_update_device_makes_no_read_request(
    ade_resource: AppleAdeResource,
    patch_api_get: Callable[..., list[str]],
    patch_api_patch: Callable[[requests.Response], dict[str, Any]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
) -> None:
    """The device PATCH needs no preceding GET, so it must not spend one."""
    paths = patch_api_get(response_factory(200, ade_device()))
    patch_api_patch(response_factory(200, ade_device()))

    ade_resource.update_device(ENROLLED_DEVICE_ID, asset_tag="TEST-001")

    assert paths == []


def test_blank_asset_tag_clears_with_a_null(
    ade_resource: AppleAdeResource,
    patch_api_patch: Callable[[requests.Response], dict[str, Any]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
) -> None:
    """The API rejects a blank string, so an empty value must become an explicit null.

    Sending "" returned 400 {"asset_tag": ["This field may not be blank."]}.
    """
    captured = patch_api_patch(response_factory(200, ade_device()))

    ade_resource.update_device(ENROLLED_DEVICE_ID, asset_tag="")

    assert captured["json"] == {"asset_tag": None}


def test_update_device_sends_the_user_id_as_given(
    ade_resource: AppleAdeResource,
    patch_api_patch: Callable[[requests.Response], dict[str, Any]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
) -> None:
    """The API has no way to unassign: null and "" both get a 400, so the value is never rewritten."""
    captured = patch_api_patch(response_factory(200, ade_device()))

    ade_resource.update_device(ENROLLED_DEVICE_ID, user_id="4747")

    assert captured["json"] == {"user_id": "4747"}


def test_clear_override_sends_an_explicit_null(
    ade_resource: AppleAdeResource,
    patch_api_patch: Callable[[requests.Response], dict[str, Any]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
) -> None:
    """Re-linking the ADE Library Item needs a literal null, not an omitted key."""
    captured = patch_api_patch(response_factory(200, ade_device()))

    ade_resource.update_device(ENROLLED_DEVICE_ID, clear_override=True)

    assert captured["json"] == {"override_dep_profile_id": None}


def test_clear_override_wins_over_a_supplied_override(
    ade_resource: AppleAdeResource,
    patch_api_patch: Callable[[requests.Response], dict[str, Any]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
) -> None:
    """The CLI rejects the combination, so the resource resolves it deterministically."""
    captured = patch_api_patch(response_factory(200, ade_device()))

    ade_resource.update_device(ENROLLED_DEVICE_ID, override_dep_profile_id=BLUEPRINT_ID, clear_override=True)

    assert captured["json"] == {"override_dep_profile_id": None}


def test_update_device_routing_assignment(
    ade_resource: AppleAdeResource,
    patch_api_patch: Callable[[requests.Response], dict[str, Any]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
) -> None:
    """Switching a device to Blueprint Routing sends the flag through."""
    captured = patch_api_patch(response_factory(200, ade_device()))

    ade_resource.update_device(ENROLLED_DEVICE_ID, use_blueprint_routing=True)

    assert captured["json"] == {"use_blueprint_routing": True}


def test_update_off_routing_without_a_blueprint_is_refused(
    ade_resource: AppleAdeResource,
    patch_api_get: Callable[..., list[str]],
    patch_api_patch: Callable[[requests.Response], dict[str, Any]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
) -> None:
    """Leaving routing needs a Blueprint; the API would otherwise get a null one."""
    patch_api_get(response_factory(200, ade_token(use_blueprint_routing=True)))
    captured = patch_api_patch(response_factory(200, ade_token()))

    with pytest.raises(ValueError, match="Blueprint"):
        ade_resource.update(ES_TOKEN_ID, use_blueprint_routing=False)

    assert captured == {}


def test_update_omits_contact_fields_the_token_lacks(
    ade_resource: AppleAdeResource,
    patch_api_get: Callable[..., list[str]],
    patch_api_patch: Callable[[requests.Response], dict[str, Any]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
) -> None:
    """A missing phone or email is left out, not sent as null."""
    patch_api_get(response_factory(200, {**ade_token(), "defaults": {"email": None, "phone": None}}))
    captured = patch_api_patch(response_factory(200, ade_token()))

    ade_resource.update(ES_TOKEN_ID, blueprint_id=BLUEPRINT_ID)

    assert "phone" not in captured["json"]
    assert "email" not in captured["json"]


def test_update_device_sends_user_blueprint_and_override(
    ade_resource: AppleAdeResource,
    patch_api_patch: Callable[[requests.Response], dict[str, Any]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
) -> None:
    """A user id, a Blueprint, and an override id are sent as given."""
    captured = patch_api_patch(response_factory(200, ade_device()))

    ade_resource.update_device(
        ENROLLED_DEVICE_ID, blueprint_id=BLUEPRINT_ID, user_id="4747", override_dep_profile_id=BLUEPRINT_ID
    )

    assert captured["json"] == {
        "blueprint_id": BLUEPRINT_ID,
        "user_id": "4747",
        "override_dep_profile_id": BLUEPRINT_ID,
    }
