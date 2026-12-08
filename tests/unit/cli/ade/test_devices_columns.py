"""Tests for the columns of the `iructl ade devices` table, which follow the Iru web UI."""

from typing import Any

import pytest
import requests
from typer.testing import CliRunner

from iructl import app
from iructl._cli.ade import commands
from tests.fixtures.ade import BLUEPRINT_ID
from tests.unit.cli.ade.conftest import BLUEPRINT_NAME, StubBlueprintsResource
from tests.unit.cli.ade.test_devices import _device, _StubAdeResource

runner = CliRunner()
_WIDE = {"COLUMNS": "250"}


@pytest.fixture(autouse=True)
def stub_ade(monkeypatch: pytest.MonkeyPatch) -> type[_StubAdeResource]:
    """Patch the resource and the credential prompt."""
    _StubAdeResource.devices = [_device(0)]
    _StubAdeResource.calls = []
    monkeypatch.setattr(commands, "AppleAdeResource", _StubAdeResource)
    monkeypatch.setattr(commands, "api_config_prompt", lambda *_a, **_kw: object())
    return _StubAdeResource


def _table(*extra: str, **overrides: Any) -> str:
    """Run the command for one device with the given payload overrides and return stdout."""
    _StubAdeResource.devices = [_device(0, **overrides)]
    result = runner.invoke(app, ["ade", "devices", *extra], env=_WIDE)
    assert result.exit_code == 0
    return result.stdout


def test_columns_follow_the_web_ui() -> None:
    """The header row matches the UI default columns except Description, left to right."""
    header = next(line for line in _table().splitlines() if "Serial Number" in line)

    names = ["Serial Number", "Model", "Enroll To", "Profile", "Token", "Assigned"]
    positions = [header.index(name) for name in names]
    assert positions == sorted(positions)
    assert "Asset Tag" not in header
    assert "Tags" not in header


def test_enroll_to_shows_the_blueprint_name() -> None:
    """The Blueprint id is replaced by its name."""
    assert BLUEPRINT_NAME in _table()


def test_enroll_to_falls_back_to_the_id_when_the_name_is_unknown(
    stub_blueprints: type[StubBlueprintsResource],
) -> None:
    """A Blueprint missing from the lookup is shown by id (cut to fit the table), never blank."""
    stub_blueprints.names = {}

    assert BLUEPRINT_ID[:8] in _table()


def test_enroll_to_shows_routing() -> None:
    """A device on Blueprint Routing has no Blueprint, so the cell says so."""
    assert "(routing)" in _table(use_blueprint_routing=True, blueprint_id=None)


def test_a_failed_blueprint_lookup_still_prints_the_table(stub_blueprints: type[StubBlueprintsResource]) -> None:
    """Without permission to list Blueprints the ids are shown and a warning explains why."""
    stub_blueprints.error = requests.HTTPError("403")

    result = runner.invoke(app, ["ade", "devices"], env=_WIDE)

    assert result.exit_code == 0
    assert BLUEPRINT_ID[:8] in result.stdout
    assert "Blueprint names" in result.stderr


def test_structured_formats_skip_the_blueprint_lookup(stub_blueprints: type[StubBlueprintsResource]) -> None:
    """JSON already carries the id, so the extra request is not made."""
    runner.invoke(app, ["ade", "devices", "--format", "json"])

    assert stub_blueprints.reads == 0


def test_there_is_no_user_column() -> None:
    """The API gives only a numeric user id, which tells the reader nothing, so the table omits it."""
    for columns in ("80", "250"):
        stdout = runner.invoke(app, ["ade", "devices"], env={"COLUMNS": columns}).stdout

        assert "User" not in next(line for line in stdout.splitlines() if "Serial Number" in line)
        assert "4747" not in stdout


def test_profile_status_is_capitalized() -> None:
    """The UI writes Assigned and Pushed, not assigned and pushed."""
    assert "Pushed" in _table(profile_status="pushed")


def test_token_shows_the_integration_name() -> None:
    """The Token column holds the server name of the ADE integration."""
    assert "Example ADE" in _table()


def test_assigned_is_the_device_assigned_date_in_utc() -> None:
    """Assigned uses device_assigned_date, as an ISO 8601 UTC time."""
    assert "2025-02-20T21:01:19Z" in _table(device_assigned_date="2025-02-20T21:01:19Z")


def test_sorting_by_assigned_adds_no_duplicate_column() -> None:
    """The Assigned column already shows that date."""
    header = next(line for line in _table("--sort", "device-assigned").splitlines() if "Serial Number" in line)

    assert header.count("Assigned") == 1


def test_sorting_by_another_date_replaces_the_assigned_column() -> None:
    """A sort on another date shows that date in the date column, which keeps the table narrow."""
    header = next(line for line in _table("--sort", "enrolled").splitlines() if "Serial Number" in line)

    assert "Enrolled At" in header
    assert "Assigned" not in header
