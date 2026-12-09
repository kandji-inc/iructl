"""Tests for the single-resource ADE GET endpoints."""

from collections.abc import Callable

import requests

from iructl.api import AppleAdeResource
from tests.fixtures.ade import (
    BLUEPRINT_ID,
    ENROLLED_DEVICE_ID,
    ES_TOKEN_ID,
    PUBLIC_KEY_PEM,
    ade_device,
    ade_token,
)


def test_get_token_omits_the_trailing_slash(
    ade_resource: AppleAdeResource,
    patch_api_get: Callable[..., list[str]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
) -> None:
    """Unlike the list endpoint, the detail endpoint takes no trailing slash."""
    paths = patch_api_get(response_factory(200, ade_token()))

    token = ade_resource.get(ES_TOKEN_ID)

    assert paths == [f"/api/v1/integrations/apple/ade/{ES_TOKEN_ID}"]
    assert token.id == ES_TOKEN_ID
    assert token.days_left == 169


def test_get_device(
    ade_resource: AppleAdeResource,
    patch_api_get: Callable[..., list[str]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
) -> None:
    """A single device is fetched from the devices collection path."""
    paths = patch_api_get(response_factory(200, ade_device()))

    device = ade_resource.get_device(ENROLLED_DEVICE_ID)

    assert paths == [f"/api/v1/integrations/apple/ade/devices/{ENROLLED_DEVICE_ID}"]
    assert device.serial_number == "SERIAL0000001"


def test_get_device_keeps_integer_user_id(
    ade_resource: AppleAdeResource,
    patch_api_get: Callable[..., list[str]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
) -> None:
    """The API documents a UUID but returns an integer row id; both are accepted."""
    patch_api_get(response_factory(200, ade_device()))

    device = ade_resource.get_device(ENROLLED_DEVICE_ID)

    assert device.user_id == 4747


def test_device_tolerates_a_nested_blueprint_shape(
    ade_resource: AppleAdeResource,
    patch_api_get: Callable[..., list[str]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
) -> None:
    """Some documented examples nest blueprint as an object and omit blueprint_id.

    Live responses send blueprint_id as a string, but the payload must degrade to
    an unset blueprint rather than raising if it meets the documented shape.
    """
    payload = ade_device()
    del payload["blueprint_id"]
    payload["blueprint"] = {"id": BLUEPRINT_ID, "name": "Primary Map", "icon": "ss-files", "color": "aqua-800"}
    patch_api_get(response_factory(200, payload))

    device = ade_resource.get_device(ENROLLED_DEVICE_ID)

    assert device.blueprint_id is None
    assert device.serial_number == "SERIAL0000001"


def test_device_accepts_the_documented_mdm_status(
    ade_resource: AppleAdeResource,
    patch_api_get: Callable[..., list[str]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
) -> None:
    """The per-token devices endpoint adds a textual status beside the numeric one."""
    payload = ade_device()
    payload["mdm_device"]["status"] = "EMPTY"
    patch_api_get(response_factory(200, payload))

    device = ade_resource.get_device(ENROLLED_DEVICE_ID)

    assert device.mdm_device is not None
    assert device.mdm_device.status == "EMPTY"
    assert device.mdm_device.enrollment_status == 4


def test_token_accepts_every_device_family_count(
    ade_resource: AppleAdeResource,
    patch_api_get: Callable[..., list[str]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
) -> None:
    """A mixed-platform tenant reports per-family counts beyond Mac."""
    payload = ade_token()
    payload["device_counts"] = {"Mac": 12, "iPad": 3, "iPhone": 40, "AppleTV": 1, "total": 56}
    patch_api_get(response_factory(200, payload))

    token = ade_resource.get(ES_TOKEN_ID)

    assert token.device_counts["total"] == 56
    assert token.device_counts["iPhone"] == 40


def test_public_key_returns_the_raw_pem_body(
    ade_resource: AppleAdeResource,
    patch_api_get: Callable[..., list[str]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
) -> None:
    """This endpoint returns raw PEM, not JSON, so the body is used verbatim."""
    paths = patch_api_get(response_factory(200, PUBLIC_KEY_PEM.encode("utf-8")))

    certificate = ade_resource.public_key()

    assert paths == ["/api/v1/integrations/apple/ade/public_key/"]
    assert certificate == PUBLIC_KEY_PEM


def test_public_key_is_written_verbatim(
    ade_resource: AppleAdeResource,
    patch_api_get: Callable[..., list[str]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
) -> None:
    """The PEM must stay byte-for-byte valid so openssl and Apple Business accept the file."""
    patch_api_get(response_factory(200, PUBLIC_KEY_PEM.encode("utf-8")))

    certificate = ade_resource.public_key()

    assert certificate.startswith("-----BEGIN CERTIFICATE-----\n")
    assert certificate.endswith("-----END CERTIFICATE-----\n")
    # A JSON-decoded body would carry literal backslash-n instead of newlines.
    assert "\\n" not in certificate
