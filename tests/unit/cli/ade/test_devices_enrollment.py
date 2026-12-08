"""Tests for the --enrollment filter and the width of the `iructl ade devices` table."""

import json
from typing import Any

import pytest
from typer.testing import CliRunner

from iructl import app
from iructl._cli.ade import commands
from tests.unit.cli.ade.test_devices import _device, _StubAdeResource

runner = CliRunner()


@pytest.fixture(autouse=True)
def stub_ade(monkeypatch: pytest.MonkeyPatch) -> type[_StubAdeResource]:
    """Serve 3 enrolled and 4 awaiting devices, with the resource and credential prompt patched."""
    _StubAdeResource.devices = [
        _device(index, mdm_device=None if index % 2 else _device(index)["mdm_device"]) for index in range(7)
    ]
    _StubAdeResource.calls = []
    monkeypatch.setattr(commands, "AppleAdeResource", _StubAdeResource)
    monkeypatch.setattr(commands, "api_config_prompt", lambda *_a, **_kw: object())
    return _StubAdeResource


def _serials(*args: str) -> list[str]:
    """Run `ade devices` with JSON output and return the serials, in order."""
    result = runner.invoke(app, ["ade", "devices", "--format", "json", *args])
    assert result.exit_code == 0
    return [item["serial_number"] for item in json.loads(result.stdout)]


def test_default_shows_every_device(stub_ade: type[_StubAdeResource]) -> None:
    """With no option the command lists enrolled and awaiting devices alike."""
    assert len(_serials()) == 7


def test_all_is_the_same_as_the_default(stub_ade: type[_StubAdeResource]) -> None:
    """--enrollment all adds no filter and still fetches only what the limit needs."""
    assert len(_serials("--enrollment", "all")) == 7
    assert stub_ade.calls[0]["limit"] == 50


def test_awaiting_keeps_devices_without_an_enrolled_record(stub_ade: type[_StubAdeResource]) -> None:
    """Awaiting enrollment means the device has no enrolled device record yet."""
    serials = _serials("--enrollment", "awaiting")

    assert serials == ["SERIAL0000001", "SERIAL0000003", "SERIAL0000005"]


def test_enrolled_keeps_devices_with_an_enrolled_record(stub_ade: type[_StubAdeResource]) -> None:
    """Enrolled is the opposite of awaiting."""
    assert _serials("--enrollment", "enrolled") == ["SERIAL0000000", "SERIAL0000002", "SERIAL0000004", "SERIAL0000006"]


def test_a_filter_fetches_every_device_first(stub_ade: type[_StubAdeResource]) -> None:
    """The API cannot filter on enrollment, so the whole list is fetched before the limit applies."""
    _serials("--enrollment", "awaiting", "--limit", "2")

    assert stub_ade.calls[0]["limit"] is None


def test_the_limit_applies_after_the_filter() -> None:
    """--limit 2 returns two awaiting devices, not the awaiting ones among the first two."""
    assert _serials("--enrollment", "awaiting", "--limit", "2") == ["SERIAL0000001", "SERIAL0000003"]


def test_footer_counts_the_filtered_total() -> None:
    """The notice compares what is shown with the devices that match the filter."""
    result = runner.invoke(app, ["ade", "devices", "--enrollment", "awaiting", "--limit", "2", "--format", "json"])

    assert "Showing 2 of 3 devices awaiting enrollment" in result.stderr


def test_no_footer_when_the_filter_fits_in_the_limit() -> None:
    """Three awaiting devices fit in the default limit, so no notice appears."""
    result = runner.invoke(app, ["ade", "devices", "--enrollment", "awaiting", "--format", "json"])

    assert "Showing" not in result.stderr


def test_filter_and_sort_combine(stub_ade: type[_StubAdeResource]) -> None:
    """Awaiting devices are sorted newest first by the chosen date."""
    for index, device in enumerate(stub_ade.devices):
        device["profile_assign_time"] = f"2026-01-{index + 1:02d}T00:00:00Z"

    serials = _serials("--enrollment", "awaiting", "--sort", "profile-assigned")

    assert serials == ["SERIAL0000005", "SERIAL0000003", "SERIAL0000001"]


def test_unknown_value_is_a_usage_error() -> None:
    """Only all, awaiting, and enrolled are accepted."""
    result = runner.invoke(app, ["ade", "devices", "--enrollment", "pending"])

    assert result.exit_code == 2


def test_description_is_not_a_table_column(stub_ade: type[_StubAdeResource]) -> None:
    """Description is left out of the table; the structured formats still carry it."""
    table = runner.invoke(app, ["ade", "devices"], env={"COLUMNS": "250"})
    structured = runner.invoke(app, ["ade", "devices", "--format", "json", "--limit", "1"])

    assert "Description" not in table.stdout
    assert "description" in json.loads(structured.stdout)[0]


@pytest.mark.parametrize("format", ["table", "json"])
def test_no_match_after_the_enrollment_filter_warns(stub_ade: type[_StubAdeResource], format: str) -> None:
    """When every device is enrolled, `awaiting` matches none; structured output stays valid."""
    stub_ade.devices = [_device(0)]

    result = runner.invoke(app, ["ade", "devices", "--enrollment", "awaiting", "--format", format])

    assert result.exit_code == 0
    assert "none are awaiting enrollment" in result.output
    if format == "json":
        assert json.loads(result.stdout) == []
