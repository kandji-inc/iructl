"""Tests for the user lookup that turns an email or username into an ADE user id."""

from collections.abc import Callable
from typing import Any

import requests

from iructl.api import UsersResource


def _user(email: str, **overrides: Any) -> dict[str, Any]:
    """Build a user directory record."""
    return {
        "id": "11111111-1111-4111-8111-111111111111",
        "email": email,
        "name": "Example User",
        "archived": False,
        "active": True,
        **overrides,
    }


def _body(*users: dict[str, Any]) -> dict[str, Any]:
    """The users list has no count, unlike the ADE endpoints."""
    return {"next": None, "previous": None, "results": list(users)}


def test_find_asks_for_unarchived_users_matching_the_fragment(
    config: Any,
    patch_api_get: Callable[..., list[str]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
) -> None:
    """The fragment is encoded into the query, and archived users are left out."""
    paths = patch_api_get(response_factory(200, _body(_user("a@example.test"))))

    with UsersResource(config) as users:
        found = users.find("a b&c@")

    assert paths == ["/api/v1/users?email=a+b%26c%40&archived=false"]
    assert found[0].email == "a@example.test"
    assert str(found[0].id) == "11111111-1111-4111-8111-111111111111"


def test_find_returns_nothing_when_no_user_matches(
    config: Any,
    patch_api_get: Callable[..., list[str]],
    response_factory: Callable[[int, dict | bytes], requests.Response],
) -> None:
    """An empty result is an empty list, not an error."""
    patch_api_get(response_factory(200, _body()))

    with UsersResource(config) as users:
        assert users.find("nobody@") == []
