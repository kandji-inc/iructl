"""Tests for the multipart create and renew endpoints."""

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import requests

from iructl.api import AppleAdeResource
from tests.fixtures.ade import BLUEPRINT_ID, ES_TOKEN_ID, ade_token

TOKEN_BYTES = b"-----BEGIN PKCS7-----\nstub-apple-business-token\n-----END PKCS7-----\n"


@pytest.fixture
def token_file(tmp_path: Path) -> Path:
    """Write a stub .p7m service token file and return its path."""
    path = tmp_path / "Example ADE Server_Token.p7m"
    path.write_bytes(TOKEN_BYTES)
    return path


def test_create_posts_multipart_to_the_collection(
    ade_resource: AppleAdeResource,
    patch_api_post: Callable[[requests.Response], dict[str, Any]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
    token_file: Path,
) -> None:
    """Create sends the contact fields as form data and the token as a file part."""
    captured = patch_api_post(response_factory(200, ade_token()))

    ade_resource.create(blueprint_id=BLUEPRINT_ID, phone="1234567890", email="it@example.test", file=token_file)

    assert captured["path"] == "/api/v1/integrations/apple/ade/"
    assert captured["data"] == {
        "blueprint_id": BLUEPRINT_ID,
        "phone": "1234567890",
        "email": "it@example.test",
    }
    # Multipart, not JSON: the token file rides along in the same request.
    assert captured["json"] is None


def test_create_sends_the_token_file_part(
    ade_resource: AppleAdeResource,
    patch_api_post: Callable[[requests.Response], dict[str, Any]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
    token_file: Path,
) -> None:
    """The file part carries the original name, the bytes, and the p7m content type."""
    captured = patch_api_post(response_factory(200, ade_token()))

    ade_resource.create(blueprint_id=BLUEPRINT_ID, phone="1", email="a@b.test", file=token_file)

    assert captured["files"][0][0] == "file"
    assert captured["file_name"] == "Example ADE Server_Token.p7m"
    assert captured["file_content"] == TOKEN_BYTES
    assert captured["file_content_type"] == "application/pkcs7-mime"


def test_create_keeps_the_handle_open_during_the_request(
    ade_resource: AppleAdeResource,
    patch_api_post: Callable[[requests.Response], dict[str, Any]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
    token_file: Path,
) -> None:
    """The handle must still be readable while the request runs, then close after."""
    captured = patch_api_post(response_factory(200, ade_token()))

    ade_resource.create(blueprint_id=BLUEPRINT_ID, phone="1", email="a@b.test", file=token_file)

    assert captured["file_closed_during_call"] is False
    assert captured["files"][0][1][1].closed is True


def test_renew_targets_the_renew_subpath(
    ade_resource: AppleAdeResource,
    patch_api_get: Callable[..., list[str]],
    patch_api_post: Callable[[requests.Response], dict[str, Any]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
    token_file: Path,
) -> None:
    """Renew posts to the integration's renew subpath with the same multipart body."""
    patch_api_get(response_factory(200, ade_token()))
    captured = patch_api_post(response_factory(200, ade_token()))

    ade_resource.renew(ES_TOKEN_ID, file=token_file)

    assert captured["path"] == f"/api/v1/integrations/apple/ade/{ES_TOKEN_ID}/renew"
    assert captured["file_content"] == TOKEN_BYTES


def test_renew_carries_over_the_current_settings(
    ade_resource: AppleAdeResource,
    patch_api_get: Callable[..., list[str]],
    patch_api_post: Callable[[requests.Response], dict[str, Any]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
    token_file: Path,
) -> None:
    """A renewal keeps the existing blueprint and contacts, so --file alone suffices."""
    paths = patch_api_get(response_factory(200, ade_token()))
    captured = patch_api_post(response_factory(200, ade_token()))

    ade_resource.renew(ES_TOKEN_ID, file=token_file)

    assert paths == [f"/api/v1/integrations/apple/ade/{ES_TOKEN_ID}"]
    assert captured["data"] == {
        "phone": "1234567890",
        "email": "helpdesk@example.test",
        "blueprint_id": BLUEPRINT_ID,
    }


def test_renew_overrides_win_over_current_settings(
    ade_resource: AppleAdeResource,
    patch_api_get: Callable[..., list[str]],
    patch_api_post: Callable[[requests.Response], dict[str, Any]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
    token_file: Path,
) -> None:
    """Explicit arguments replace the fetched values rather than being ignored."""
    patch_api_get(response_factory(200, ade_token()))
    captured = patch_api_post(response_factory(200, ade_token()))

    ade_resource.renew(ES_TOKEN_ID, file=token_file, phone="5550100", email="new@example.test")

    assert captured["data"]["phone"] == "5550100"
    assert captured["data"]["email"] == "new@example.test"
    # Untouched, so it still carries over.
    assert captured["data"]["blueprint_id"] == BLUEPRINT_ID


def test_renew_omits_the_blueprint_for_a_routing_token(
    ade_resource: AppleAdeResource,
    patch_api_get: Callable[..., list[str]],
    patch_api_post: Callable[[requests.Response], dict[str, Any]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
    token_file: Path,
) -> None:
    """Form data cannot express null, so a routing token sends no blueprint at all."""
    patch_api_get(response_factory(200, ade_token(use_blueprint_routing=True)))
    captured = patch_api_post(response_factory(200, ade_token(use_blueprint_routing=True)))

    ade_resource.renew(ES_TOKEN_ID, file=token_file)

    assert "blueprint_id" not in captured["data"]
    assert captured["data"]["use_blueprint_routing"] == "true"


def test_renew_blueprint_on_a_routing_token_drops_routing(
    ade_resource: AppleAdeResource,
    patch_api_get: Callable[..., list[str]],
    patch_api_post: Callable[[requests.Response], dict[str, Any]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
    token_file: Path,
) -> None:
    """A named blueprint and routing are mutually exclusive, so the blueprint wins."""
    patch_api_get(response_factory(200, ade_token(use_blueprint_routing=True)))
    captured = patch_api_post(response_factory(200, ade_token()))

    ade_resource.renew(ES_TOKEN_ID, file=token_file, blueprint_id=BLUEPRINT_ID)

    assert captured["data"]["blueprint_id"] == BLUEPRINT_ID
    assert "use_blueprint_routing" not in captured["data"]


def test_create_closes_the_handle_when_the_request_fails(
    ade_resource: AppleAdeResource,
    monkeypatch: pytest.MonkeyPatch,
    token_file: Path,
) -> None:
    """An HTTP failure must not leak the open token file handle."""
    handles: list[Any] = []

    def mock_post(self, path, data=None, json=None, files=None, anticipated_error=None):
        assert files is not None
        handles.append(files[0][1][1])
        raise requests.HTTPError("boom")

    monkeypatch.setattr("iructl.api.client.ApiClient.post", mock_post)

    with pytest.raises(requests.HTTPError):
        ade_resource.create(blueprint_id=BLUEPRINT_ID, phone="1", email="a@b.test", file=token_file)

    assert handles[0].closed is True
