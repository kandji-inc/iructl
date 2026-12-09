"""Tests for the `iructl ade delete` command and its typed-name confirmation."""

from typing import Self

import pytest
from typer.testing import CliRunner

from iructl import app
from iructl._cli.ade import commands
from tests.fixtures.ade import BLUEPRINT_ID, ES_TOKEN_ID, ade_token

runner = CliRunner()

_SERVER_NAME = "Flywire ES"


class _StubAdeResource:
    """A stand-in for AppleAdeResource that never makes an HTTP request.

    server_name is deliberately not the token id, so a test cannot pass by
    typing the id instead of the name it is meant to confirm.
    """

    delete_calls: list[str] = []
    device_count = 3

    def __init__(self, config: object) -> None:
        pass

    def __enter__(self) -> "Self":
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def get(self, ade_token_id: str) -> object:
        from iructl.api import AdeTokenPayload

        payload = ade_token(ade_token_id)
        payload["server_name"] = _SERVER_NAME
        payload["device_counts"] = {"total": self.device_count}
        return AdeTokenPayload.model_validate(payload)

    def delete(self, ade_token_id: str) -> None:
        self.delete_calls.append(ade_token_id)


@pytest.fixture(autouse=True)
def stub_ade(monkeypatch: pytest.MonkeyPatch) -> type[_StubAdeResource]:
    """Patch AppleAdeResource and the credential prompt for every test in this module."""
    _StubAdeResource.delete_calls = []
    monkeypatch.setattr(commands, "AppleAdeResource", _StubAdeResource)
    monkeypatch.setattr(commands, "api_config_prompt", lambda *_a, **_kw: object())
    return _StubAdeResource


def test_help_offers_no_bypass_flag() -> None:
    """The command must never be automatable, so no --force or --yes flag exists."""
    result = runner.invoke(app, ["ade", "delete", "--help"])

    assert result.exit_code == 0
    assert "--force" not in result.stdout
    assert "--yes" not in result.stdout


def test_typing_the_server_name_deletes(stub_ade: type[_StubAdeResource]) -> None:
    """The exact server name confirms the delete."""
    result = runner.invoke(app, ["ade", "delete", ES_TOKEN_ID], input=f"{_SERVER_NAME}\n")

    assert result.exit_code == 0
    assert stub_ade.delete_calls == [ES_TOKEN_ID]


def test_a_wrong_name_aborts_without_deleting(stub_ade: type[_StubAdeResource]) -> None:
    """This is the guard the whole design rests on: a near-miss must fail closed."""
    result = runner.invoke(app, ["ade", "delete", ES_TOKEN_ID], input="not the server name\n")

    assert result.exit_code != 0
    assert stub_ade.delete_calls == []


def test_an_empty_reply_aborts_without_deleting(stub_ade: type[_StubAdeResource]) -> None:
    """Pressing return at the prompt must not be mistaken for confirmation."""
    result = runner.invoke(app, ["ade", "delete", ES_TOKEN_ID], input="\n")

    assert result.exit_code != 0
    assert stub_ade.delete_calls == []


def test_dry_run_reports_the_device_count_and_prompts_nothing(stub_ade: type[_StubAdeResource]) -> None:
    """--dry-run never asks for confirmation, since it changes nothing."""
    result = runner.invoke(app, ["ade", "delete", ES_TOKEN_ID, "--dry-run"])

    assert result.exit_code == 0
    assert str(stub_ade.device_count) in result.stdout
    assert stub_ade.delete_calls == []


@pytest.mark.parametrize(
    "args",
    [
        ["ade", "delete", "../../x"],
        ["ade", "show", "../../x"],
        ["ade", "devices", "--token", "../../x"],
    ],
)
def test_non_uuid_ids_are_rejected_before_any_request(args: list[str], stub_ade: type[_StubAdeResource]) -> None:
    """IDs go into URL paths, so anything but a UUID must fail at parse time."""
    result = runner.invoke(app, args)

    assert result.exit_code == 2
    assert stub_ade.delete_calls == []


def test_update_rejects_blueprint_with_routing() -> None:
    """A named blueprint and routing are mutually exclusive."""
    result = runner.invoke(app, ["ade", "update", ES_TOKEN_ID, "--blueprint", BLUEPRINT_ID, "--routing", "--dry-run"])

    assert result.exit_code == 2
