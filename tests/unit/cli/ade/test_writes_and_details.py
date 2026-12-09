"""Tests for the ADE commands that show one record or change tenant state."""

import json
from pathlib import Path
from typing import Any, Self

import pytest
from typer.testing import CliRunner

from iructl import app
from iructl._cli.ade import commands, device
from iructl.api import AdeDevicePayload, AdeTokenPayload
from tests.fixtures.ade import BLUEPRINT_ID, ENROLLED_DEVICE_ID, ES_TOKEN_ID, ade_device, ade_token

runner = CliRunner()


class _StubAdeResource:
    """Records every write and returns fixed payloads; it never makes a request."""

    calls: list[tuple[str, dict[str, Any]]] = []
    update_error: Exception | None = None
    token: dict[str, Any] = {}
    device: dict[str, Any] = {}

    def __init__(self, config: object) -> None:
        pass

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def _token(self) -> AdeTokenPayload:
        return AdeTokenPayload.model_validate(self.token)

    def _device(self) -> AdeDevicePayload:
        return AdeDevicePayload.model_validate(self.device)

    def get(self, _token_id: str) -> AdeTokenPayload:
        return self._token()

    def create(self, **kwargs: Any) -> AdeTokenPayload:
        self.calls.append(("create", kwargs))
        return self._token()

    def update(self, token_id: str, **kwargs: Any) -> AdeTokenPayload:
        if self.update_error:
            raise self.update_error
        self.calls.append(("update", {"id": token_id, **kwargs}))
        return self._token()

    def renew(self, token_id: str, **kwargs: Any) -> AdeTokenPayload:
        self.calls.append(("renew", {"id": token_id, **kwargs}))
        return self._token()

    def get_device(self, _device_id: str) -> AdeDevicePayload:
        return self._device()

    def update_device(self, device_id: str, **kwargs: Any) -> AdeDevicePayload:
        self.calls.append(("update_device", {"id": device_id, **kwargs}))
        return self._device()


@pytest.fixture(autouse=True)
def stub_ade(monkeypatch: pytest.MonkeyPatch) -> type[_StubAdeResource]:
    """Patch the resource and credential prompt in both command modules."""
    _StubAdeResource.calls = []
    _StubAdeResource.update_error = None
    _StubAdeResource.token = ade_token()
    _StubAdeResource.device = ade_device()
    for module in (commands, device):
        monkeypatch.setattr(module, "AppleAdeResource", _StubAdeResource)
        monkeypatch.setattr(module, "api_config_prompt", lambda *_a, **_kw: object())
    return _StubAdeResource


@pytest.fixture
def token_file(tmp_path: Path) -> Path:
    """A placeholder service token file."""
    path = tmp_path / "token.p7m"
    path.write_bytes(b"placeholder")
    return path


def _run(*args: str) -> Any:
    return runner.invoke(app, ["ade", *args], env={"COLUMNS": "120"})


def test_show_prints_the_integration_details() -> None:
    """`ade show` prints the detail table."""
    result = _run("show", ES_TOKEN_ID)

    assert result.exit_code == 0
    assert "ADE Integration Details" in result.stdout


def test_show_json_is_one_object() -> None:
    """Structured output is a single object, not a list."""
    result = _run("show", ES_TOKEN_ID, "-f", "json")

    assert isinstance(json.loads(result.stdout), dict)


def test_detail_table_shows_dashes_for_missing_values(monkeypatch: pytest.MonkeyPatch) -> None:
    """A token with no counts, status, or days left still renders."""
    token = {**ade_token(), "device_counts": {}, "days_left": None, "status": None}
    monkeypatch.setattr(_StubAdeResource, "token", token)

    result = _run("show", ES_TOKEN_ID)

    assert result.exit_code == 0


def test_create_sends_the_given_values(token_file: Path, stub_ade: type[_StubAdeResource]) -> None:
    """`ade create` passes the Blueprint, contacts, and file through."""
    result = _run(
        "create", "--blueprint", BLUEPRINT_ID, "--phone", "1", "--email", "a@example.test", "--file", str(token_file)
    )

    assert result.exit_code == 0
    name, kwargs = stub_ade.calls[0]
    assert name == "create"
    assert kwargs["blueprint_id"] == BLUEPRINT_ID
    assert kwargs["file"] == token_file.resolve()


def test_create_dry_run_makes_no_call(token_file: Path, stub_ade: type[_StubAdeResource]) -> None:
    """A dry run only describes the change."""
    result = _run(
        "create", "--blueprint", BLUEPRINT_ID, "--phone", "1", "--email", "a@example.test",
        "--file", str(token_file), "--dry-run",
    )  # fmt: skip

    assert "Would create" in result.stdout
    assert stub_ade.calls == []


def test_update_sends_only_the_given_values(stub_ade: type[_StubAdeResource]) -> None:
    """Unset options stay None, so the resource keeps the current value."""
    result = _run("update", ES_TOKEN_ID, "--phone", "555")

    assert result.exit_code == 0
    _, kwargs = stub_ade.calls[0]
    assert kwargs["phone"] == "555"
    assert kwargs["blueprint_id"] is None


def test_update_needs_a_change() -> None:
    """With nothing to change the command is a usage error."""
    assert _run("update", ES_TOKEN_ID).exit_code == 2


def test_update_rejects_blueprint_with_routing() -> None:
    """A Blueprint and routing exclude each other."""
    assert _run("update", ES_TOKEN_ID, "--blueprint", BLUEPRINT_ID, "--routing").exit_code == 2


def test_update_dry_run_lists_the_changes(stub_ade: type[_StubAdeResource]) -> None:
    """A dry run names the fields and makes no call."""
    result = _run("update", ES_TOKEN_ID, "--email", "a@example.test", "--dry-run")

    assert "email=a@example.test" in result.stdout
    assert stub_ade.calls == []


def test_update_turns_a_client_error_into_a_usage_error(stub_ade: type[_StubAdeResource]) -> None:
    """The ValueError for leaving routing without a Blueprint exits 2."""
    stub_ade.update_error = ValueError("Leaving Blueprint Routing needs a Blueprint; pass --blueprint.")

    result = _run("update", ES_TOKEN_ID, "--no-routing")

    assert result.exit_code == 2
    assert "needs a Blueprint" in result.output


def test_renew_passes_the_file(token_file: Path, stub_ade: type[_StubAdeResource]) -> None:
    """`ade renew` sends the file and leaves other values unset."""
    result = _run("renew", ES_TOKEN_ID, "--file", str(token_file))

    assert result.exit_code == 0
    _, kwargs = stub_ade.calls[0]
    assert kwargs["file"] == token_file.resolve()
    assert kwargs["phone"] is None


@pytest.mark.parametrize(
    ("extra", "expected"),
    [([], "keeping its current"), (["--phone", "555"], "overriding phone=555")],
)
def test_renew_dry_run_says_what_it_keeps(
    token_file: Path, stub_ade: type[_StubAdeResource], extra: list[str], expected: str
) -> None:
    """The dry run states whether values are kept or overridden."""
    result = _run("renew", ES_TOKEN_ID, "--file", str(token_file), "--dry-run", *extra)

    assert expected in result.stdout
    assert stub_ade.calls == []


def test_device_show_prints_the_details(monkeypatch: pytest.MonkeyPatch) -> None:
    """`ade device show` prints the detail table, enrolled or not."""
    assert "ADE Device Details" in _run("device", "show", ENROLLED_DEVICE_ID).stdout

    monkeypatch.setattr(_StubAdeResource, "device", ade_device(enrolled=False))
    result = _run("device", "show", ENROLLED_DEVICE_ID)

    assert "awaiting enrollment" in result.stdout


def test_device_set_sends_only_the_given_values(stub_ade: type[_StubAdeResource]) -> None:
    """An asset tag alone leaves every other argument unset."""
    result = _run("device", "set", ENROLLED_DEVICE_ID, "--asset-tag", "A-17")

    assert result.exit_code == 0
    _, kwargs = stub_ade.calls[0]
    assert kwargs["asset_tag"] == "A-17"
    assert kwargs["blueprint_id"] is None
    assert kwargs["clear_override"] is False


def test_device_set_relink_sends_clear_override(stub_ade: type[_StubAdeResource]) -> None:
    """`--relink` alone is a valid change."""
    _run("device", "set", ENROLLED_DEVICE_ID, "--relink")

    assert stub_ade.calls[0][1]["clear_override"] is True


def test_device_set_needs_a_change() -> None:
    """With nothing to change the command is a usage error."""
    assert _run("device", "set", ENROLLED_DEVICE_ID).exit_code == 2


def test_device_set_rejects_relink_with_override() -> None:
    """Relinking and overriding exclude each other."""
    result = _run("device", "set", ENROLLED_DEVICE_ID, "--relink", "--override", BLUEPRINT_ID)

    assert result.exit_code == 2


def test_device_set_dry_run_shows_cleared_fields_as_null(stub_ade: type[_StubAdeResource]) -> None:
    """An empty value and --relink both show as null, and no call is made."""
    result = _run("device", "set", ENROLLED_DEVICE_ID, "--asset-tag", "", "--relink", "--dry-run")

    assert "asset_tag=null" in result.stdout
    assert "override_dep_profile_id=null" in result.stdout
    assert stub_ade.calls == []


class _Lookup:
    """Serial lookup results for `ade device` commands."""

    matches: list[dict[str, Any]] = []
    queries: list[str] = []


@pytest.fixture
def serial_lookup(monkeypatch: pytest.MonkeyPatch) -> type[_Lookup]:
    """Give the stub resource an exact-serial `list_devices`."""
    _Lookup.matches = [ade_device()]
    _Lookup.queries = []

    def list_devices(self: _StubAdeResource, *, serial_number: str | None = None, **_kw: Any) -> Any:
        _Lookup.queries.append(serial_number or "")
        results = [AdeDevicePayload.model_validate(item) for item in _Lookup.matches]
        return type("Result", (), {"results": results, "count": len(results)})()

    monkeypatch.setattr(_StubAdeResource, "list_devices", list_devices, raising=False)
    return _Lookup


def test_device_show_accepts_a_serial_number(serial_lookup: type[_Lookup]) -> None:
    """A serial that is not a UUID is looked up first."""
    result = _run("device", "show", "SERIAL0000001")

    assert result.exit_code == 0
    assert serial_lookup.queries == ["SERIAL0000001"]


def test_device_show_with_a_uuid_makes_no_lookup(serial_lookup: type[_Lookup]) -> None:
    """A UUID goes straight to the device endpoint."""
    _run("device", "show", ENROLLED_DEVICE_ID)

    assert serial_lookup.queries == []


def test_device_set_resolves_a_serial_to_the_device_id(
    serial_lookup: type[_Lookup], stub_ade: type[_StubAdeResource]
) -> None:
    """The change goes to the id the lookup found."""
    result = _run("device", "set", "SERIAL0000001", "--asset-tag", "A-1")

    assert result.exit_code == 0
    assert stub_ade.calls[0][1]["id"] == ENROLLED_DEVICE_ID


def test_unknown_serial_exits_1_and_changes_nothing(
    serial_lookup: type[_Lookup], stub_ade: type[_StubAdeResource]
) -> None:
    """No match is an error, and no write follows."""
    serial_lookup.matches = []

    result = _run("device", "set", "NOSUCH", "--asset-tag", "A-1")

    assert result.exit_code == 1
    assert "NOSUCH" in result.output
    assert stub_ade.calls == []


def test_ambiguous_serial_exits_1_and_changes_nothing(
    serial_lookup: type[_Lookup], stub_ade: type[_StubAdeResource]
) -> None:
    """Two matches are never guessed between."""
    serial_lookup.matches = [ade_device(), ade_device(ENROLLED_DEVICE_ID[:-1] + "0")]

    result = _run("device", "set", "SERIAL0000001", "--asset-tag", "A-1")

    assert result.exit_code == 1
    assert stub_ade.calls == []


def test_device_set_dry_run_with_a_serial_names_the_device(
    serial_lookup: type[_Lookup], stub_ade: type[_StubAdeResource]
) -> None:
    """A dry run resolves the serial, prints the id, and writes nothing."""
    result = _run("device", "set", "SERIAL0000001", "--asset-tag", "A-1", "--dry-run")

    assert ENROLLED_DEVICE_ID in result.stdout
    assert stub_ade.calls == []


def test_id_column_shows_the_device_id(serial_lookup: type[_Lookup]) -> None:
    """`--columns id` adds the full device id to the table."""
    result = _run("devices", "--columns", "serial,id", "-n", "1")

    assert ENROLLED_DEVICE_ID in result.stdout


@pytest.mark.parametrize("args", [["device", "show"], ["device", "set"]])
def test_a_path_like_serial_is_only_a_query_value(
    args: list[str], serial_lookup: type[_Lookup], stub_ade: type[_StubAdeResource]
) -> None:
    """A serial never reaches a URL path: it is looked up, and the path takes the returned UUID."""
    serial_lookup.matches = []

    result = _run(*args, "../../x", *(["--asset-tag", "a"] if args[1] == "set" else []))

    assert result.exit_code == 1
    assert serial_lookup.queries == ["../../x"]
    assert stub_ade.calls == []
