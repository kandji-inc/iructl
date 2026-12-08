from collections.abc import Callable, Iterator
from typing import Any

import pytest
import requests

from iructl.api import ApiConfig, AppleAdeResource


@pytest.fixture
def ade_resource(config: ApiConfig) -> Iterator[AppleAdeResource]:
    """Return an open AppleAdeResource object."""
    with AppleAdeResource(config) as ade:
        yield ade


@pytest.fixture
def patch_api_get(monkeypatch: pytest.MonkeyPatch) -> Callable[..., list[str]]:
    """Patch ApiClient.get to serve queued responses in order; the returned list records requested paths."""

    def _patch(*responses: requests.Response) -> list[str]:
        queue = list(responses)
        paths: list[str] = []

        def mock_get(self, path):
            paths.append(path)
            return queue.pop(0)

        monkeypatch.setattr("iructl.api.client.ApiClient.get", mock_get)
        return paths

    return _patch


@pytest.fixture
def patch_api_post(monkeypatch: pytest.MonkeyPatch) -> Callable[[requests.Response], dict[str, Any]]:
    """Patch ApiClient.post; the returned dict captures path, json, data, and files on call."""

    def _patch(response: requests.Response) -> dict[str, Any]:
        captured: dict[str, Any] = {}

        def mock_post(self, path, data=None, json=None, files=None, anticipated_error=None):
            captured["path"] = path
            captured["json"] = json
            captured["data"] = data
            # The handle closes when the resource's with block exits, so record
            # its state here to prove the body was read before that happened.
            captured["files"] = files
            if files:
                _, file_tuple = files[0]
                captured["file_name"] = file_tuple[0]
                captured["file_content"] = file_tuple[1].read()
                captured["file_content_type"] = file_tuple[2]
                captured["file_closed_during_call"] = file_tuple[1].closed
            return response

        monkeypatch.setattr("iructl.api.client.ApiClient.post", mock_post)
        return captured

    return _patch


@pytest.fixture
def patch_api_patch(monkeypatch: pytest.MonkeyPatch) -> Callable[[requests.Response], dict[str, Any]]:
    """Patch ApiClient.patch; the returned dict captures path, json, data, and files on call."""

    def _patch(response: requests.Response) -> dict[str, Any]:
        captured: dict[str, Any] = {}

        def mock_patch(self, path, data=None, json=None, files=None):
            captured["path"] = path
            captured["json"] = json
            captured["data"] = data
            captured["files"] = files
            return response

        monkeypatch.setattr("iructl.api.client.ApiClient.patch", mock_patch)
        return captured

    return _patch


@pytest.fixture
def patch_api_delete(monkeypatch: pytest.MonkeyPatch) -> Callable[[requests.Response], dict[str, Any]]:
    """Patch ApiClient.delete; the returned dict captures the path on call."""

    def _patch(response: requests.Response) -> dict[str, Any]:
        captured: dict[str, Any] = {}

        def mock_delete(self, path):
            captured["path"] = path
            return response

        monkeypatch.setattr("iructl.api.client.ApiClient.delete", mock_delete)
        return captured

    return _patch
