"""Tests for `--user-id`: both commands take an email or a username as well as an id.

The list filter sends the user's UUID. The assignment endpoint accepts only an integer, which the
directory exposes as ``deprecated_user_id``.

TODO(deprecated-user-id): when the API accepts the UUID on assignment, drop ``deprecated_user_id``
from these stubs and expect the UUID from ``device set`` as the filter already does.
"""

from typing import Any, Self

import pytest
import requests
from typer.testing import CliRunner

from iructl import app
from iructl._cli.ade import commands, device, users
from iructl.api import AdeDevicePayload
from tests.fixtures.ade import ENROLLED_DEVICE_ID, ade_device

runner = CliRunner()

_JOHN = "0e1c5d52-3c52-4d2c-9d35-6b0b2a7d0a01"
_NUMERIC = {
    "john.appleseed@example.test": "4747",
    "john.appleseed2@example.test": "5858",
    "john.appleseed@other.example.test": "6969",
}
_USERS = {
    "john.appleseed@example.test": _JOHN,
    # Contains the username but is a different user.
    "john.appleseed2@example.test": "9b7a3c10-6d0e-4f55-a1b2-3c4d5e6f7a03",
}


class _StubUsers:
    """Answers `find` like the directory: a substring match on the email."""

    queries: list[str] = []

    def __init__(self, config: object) -> None:
        pass

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def find(self, fragment: str) -> list[Any]:
        _StubUsers.queries.append(fragment)
        return [
            type("User", (), {"email": email, "id": ident, "name": email, "deprecated_user_id": _NUMERIC[email]})()
            for email, ident in _USERS.items()
            if fragment.lower() in email
        ]


class _StubAde:
    """Records writes and filters."""

    writes: list[dict[str, Any]] = []
    filters: list[dict[str, Any]] = []

    def __init__(self, config: object) -> None:
        pass

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def update_device(self, device_id: str, **kwargs: Any) -> AdeDevicePayload:
        _StubAde.writes.append({"id": device_id, **kwargs})
        return AdeDevicePayload.model_validate(ade_device())

    def list_devices(self, **kwargs: Any) -> Any:
        _StubAde.filters.append(kwargs)
        return type("Result", (), {"results": [AdeDevicePayload.model_validate(ade_device())], "count": 1})()


@pytest.fixture(autouse=True)
def stubs(monkeypatch: pytest.MonkeyPatch) -> None:
    """Patch the resources and the credential prompt in both command modules."""
    _StubUsers.queries = []
    _StubAde.writes = []
    _StubAde.filters = []
    monkeypatch.setattr(users, "UsersResource", _StubUsers)
    for module in (commands, device):
        monkeypatch.setattr(module, "AppleAdeResource", _StubAde)
        monkeypatch.setattr(module, "api_config_prompt", lambda *_a, **_kw: object())


def _set(user: str, *extra: str) -> Any:
    return runner.invoke(app, ["ade", "device", "set", ENROLLED_DEVICE_ID, "--user-id", user, *extra])


@pytest.mark.parametrize("value", ["4747", "0"])
def test_set_sends_a_numeric_id_as_given(value: str) -> None:
    """The write endpoint wants an integer, so a numeric id passes through."""
    result = _set(value)

    assert result.exit_code == 0
    assert _StubUsers.queries == []
    assert _StubAde.writes[0]["user_id"] == value


@pytest.mark.parametrize("value", ["john.appleseed", "John.Appleseed@example.test"])
def test_set_resolves_a_name_or_email_to_the_numeric_id(value: str) -> None:
    """The assignment endpoint wants an integer, so the lookup returns the numeric id."""
    result = _set(value)

    assert result.exit_code == 0
    assert _StubAde.writes[0]["user_id"] == "4747"


def test_set_dry_run_shows_the_resolved_numeric_id() -> None:
    """A dry run looks the user up, prints the id, and writes nothing."""
    result = _set("john.appleseed", "--dry-run")

    assert "user_id=4747" in result.stdout
    assert _StubAde.writes == []


@pytest.mark.parametrize("extra", [[], ["--dry-run"]])
def test_set_refuses_an_empty_user_id_before_any_request(extra: list[str]) -> None:
    """The API rejects null ("may not be null") and "" ("should be int"), so unassigning is not offered."""
    result = _set("", *extra)

    assert result.exit_code == 2
    assert "unassign" in result.output
    assert _StubUsers.queries == []
    assert _StubAde.writes == []


def test_set_refuses_a_uuid_before_any_request() -> None:
    """A UUID gets "User_id should be int." from the API, and nothing here can turn it into one."""
    result = _set(_JOHN)

    assert result.exit_code == 2
    assert "numeric" in result.output
    assert _StubAde.writes == []


def test_set_exits_1_for_an_unknown_user() -> None:
    """No match is an error, and no write follows."""
    result = _set("nobody")

    assert result.exit_code == 1
    assert _StubAde.writes == []


def test_set_lists_the_emails_of_an_ambiguous_username(monkeypatch: pytest.MonkeyPatch) -> None:
    """Two users share the username, so the command asks for the full email."""
    monkeypatch.setitem(_USERS, "john.appleseed@other.example.test", "c2d4e6f8-1a3b-4c5d-8e7f-9a0b1c2d3e04")

    result = _set("john.appleseed")

    assert result.exit_code == 1
    assert "john.appleseed@other.example.test" in result.output
    assert _StubAde.writes == []


def test_a_rejected_update_shows_the_api_reason(monkeypatch: pytest.MonkeyPatch) -> None:
    """A 400 prints the response body, not just the status, and exits 1."""
    response = requests.Response()
    response.status_code = 400
    response._content = b'{"asset_tag": ["Too long."]}'

    def reject(self: _StubAde, device_id: str, **kwargs: Any) -> None:
        raise requests.HTTPError("400 Client Error", response=response)

    monkeypatch.setattr(_StubAde, "update_device", reject)

    result = runner.invoke(app, ["ade", "device", "set", ENROLLED_DEVICE_ID, "--asset-tag", "x"])

    assert result.exit_code == 1
    assert "Too long." in result.output
    assert "400" in result.output


def _filter(user: str) -> Any:
    return runner.invoke(app, ["ade", "devices", "--user-id", user, "-f", "json"])


@pytest.mark.parametrize("value", ["4747", _JOHN])
def test_the_filter_sends_a_numeric_id_or_uuid_as_given(value: str) -> None:
    """Both forms are accepted by the list endpoint, so neither needs a lookup."""
    assert _filter(value).exit_code == 0
    assert _StubUsers.queries == []
    assert _StubAde.filters[0]["user_id"] == value


def test_the_filter_resolves_an_email_to_the_user_uuid() -> None:
    """The email picks one user, and that user's UUID is sent."""
    result = _filter("John.Appleseed@example.test")

    assert result.exit_code == 0
    assert _StubAde.filters[0]["user_id"] == _JOHN


def test_the_filter_matches_a_username_to_the_part_before_the_at_sign() -> None:
    """`john.appleseed` is not `john.appleseed2`, though the email contains it."""
    result = _filter("john.appleseed")

    assert result.exit_code == 0
    assert _StubUsers.queries == ["john.appleseed@"]
    assert _StubAde.filters[0]["user_id"] == _JOHN


def test_the_filter_exits_1_for_an_unknown_user() -> None:
    """No match is an error, and no device request follows."""
    result = _filter("nobody")

    assert result.exit_code == 1
    assert "nobody" in result.output
    assert _StubAde.filters == []


def test_the_filter_lists_the_emails_of_an_ambiguous_username(monkeypatch: pytest.MonkeyPatch) -> None:
    """Two users share `john.appleseed`, so the command asks for the full email."""
    other = "john.appleseed@other.example.test"
    monkeypatch.setitem(_USERS, other, "c2d4e6f8-1a3b-4c5d-8e7f-9a0b1c2d3e04")

    result = _filter("john.appleseed")

    assert result.exit_code == 1
    assert "john.appleseed@example.test" in result.output
    assert other in result.output
    assert _StubAde.filters == []
