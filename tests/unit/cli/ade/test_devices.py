"""Tests for `iructl ade devices`: limit, --all, --sort, and the footer."""

import json
from typing import Any, Self

import pytest
from typer.testing import CliRunner

from iructl import app
from iructl._cli.ade import commands
from iructl.api import AdeDevicePayload, PayloadList
from tests.fixtures.ade import ade_device

runner = CliRunner()


def _device(index: int, **overrides: Any) -> dict[str, Any]:
    """Build a device payload with a unique id and serial."""
    payload = ade_device(f"00000000-0000-4000-8000-{index:012d}")
    payload["serial_number"] = f"SERIAL{index:07d}"
    return {**payload, **overrides}


class _StubAdeResource:
    """Serves a fixed device list and records the list_devices keyword arguments."""

    devices: list[dict[str, Any]] = []
    calls: list[dict[str, Any]] = []

    def __init__(self, config: object) -> None:
        pass

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def list_devices(self, *, limit: int | None = None, **kwargs: Any) -> PayloadList[AdeDevicePayload]:
        """Mimic the API wrapper: cut to limit, keep the full count."""
        self.calls.append({"limit": limit, **kwargs})
        selected = self.devices if limit is None else self.devices[:limit]
        return PayloadList[AdeDevicePayload](
            count=len(self.devices),
            results=[AdeDevicePayload.model_validate(item) for item in selected],
        )


@pytest.fixture(autouse=True)
def stub_ade(monkeypatch: pytest.MonkeyPatch) -> type[_StubAdeResource]:
    """Patch AppleAdeResource and the credential prompt for every test."""
    _StubAdeResource.devices = [_device(index) for index in range(120)]
    _StubAdeResource.calls = []
    monkeypatch.setattr(commands, "AppleAdeResource", _StubAdeResource)
    monkeypatch.setattr(commands, "api_config_prompt", lambda *_a, **_kw: object())
    return _StubAdeResource


def _serials(stdout: str) -> list[str]:
    """Return the serials of a JSON device list, in order."""
    return [item["serial_number"] for item in json.loads(stdout)]


def test_default_asks_the_api_for_fifty(stub_ade: type[_StubAdeResource]) -> None:
    """With no options the command limits to 50 and does not list everything."""
    result = runner.invoke(app, ["ade", "devices", "--format", "json"])

    assert result.exit_code == 0
    assert stub_ade.calls[0]["limit"] == 50
    assert len(_serials(result.stdout)) == 50


def test_footer_reports_the_total_on_stderr(stub_ade: type[_StubAdeResource]) -> None:
    """The truncation notice names the shown and total counts, and keeps stdout clean."""
    result = runner.invoke(app, ["ade", "devices", "--format", "json"])

    assert "Showing 50 of 120" in result.stderr
    assert "Showing" not in result.stdout


def test_no_footer_when_everything_is_shown(stub_ade: type[_StubAdeResource]) -> None:
    """A result that fits in the limit prints no notice."""
    stub_ade.devices = stub_ade.devices[:3]

    result = runner.invoke(app, ["ade", "devices", "--format", "json"])

    assert "Showing" not in result.stderr


def test_limit_option(stub_ade: type[_StubAdeResource]) -> None:
    """--limit changes the number of devices requested and shown."""
    result = runner.invoke(app, ["ade", "devices", "--limit", "5", "--format", "json"])

    assert stub_ade.calls[0]["limit"] == 5
    assert len(_serials(result.stdout)) == 5


def test_all_option_removes_the_limit(stub_ade: type[_StubAdeResource]) -> None:
    """--all requests every device."""
    result = runner.invoke(app, ["ade", "devices", "--all", "--format", "json"])

    assert stub_ade.calls[0]["limit"] is None
    assert len(_serials(result.stdout)) == 120
    assert "Showing" not in result.stderr


def test_all_and_limit_conflict(stub_ade: type[_StubAdeResource]) -> None:
    """--all and --limit together are a usage error, and no request is made."""
    result = runner.invoke(app, ["ade", "devices", "--all", "--limit", "5"])

    assert result.exit_code == 2
    assert stub_ade.calls == []


def test_limit_must_be_positive() -> None:
    """--limit 0 is a usage error."""
    result = runner.invoke(app, ["ade", "devices", "--limit", "0"])

    assert result.exit_code == 2


@pytest.mark.parametrize(
    ("key", "field"),
    [
        ("profile-assigned", "profile_assign_time"),
        ("profile-pushed", "profile_push_time"),
        ("device-assigned", "device_assigned_date"),
    ],
)
def test_sort_by_date_field_is_newest_first(stub_ade: type[_StubAdeResource], key: str, field: str) -> None:
    """Each plain date field sorts newest first, and missing dates go last."""
    stub_ade.devices = [
        _device(0, **{field: "2025-01-01T00:00:00Z"}),
        _device(1, **{field: None}),
        _device(2, **{field: "2026-06-01T00:00:00.123456Z"}),
    ]

    result = runner.invoke(app, ["ade", "devices", "--sort", key, "--format", "json"])

    assert result.exit_code == 0
    assert _serials(result.stdout) == ["SERIAL0000002", "SERIAL0000000", "SERIAL0000001"]


def test_sort_by_enrolled_uses_the_mdm_device_date(stub_ade: type[_StubAdeResource]) -> None:
    """The enrolled sort key reads mdm_device.enrolled_at; unenrolled devices go last."""
    old = _device(0)
    old["mdm_device"] = {**old["mdm_device"], "enrolled_at": "2025-01-01T00:00:00Z"}
    new = _device(1)
    new["mdm_device"] = {**new["mdm_device"], "enrolled_at": "2026-01-01T00:00:00Z"}
    stub_ade.devices = [old, _device(2, mdm_device=None), new]

    result = runner.invoke(app, ["ade", "devices", "--sort", "enrolled", "--format", "json"])

    assert _serials(result.stdout) == ["SERIAL0000001", "SERIAL0000000", "SERIAL0000002"]


def test_sort_fetches_everything_then_limits(stub_ade: type[_StubAdeResource]) -> None:
    """Sorting needs the full set; the limit then applies to the sorted rows."""
    stub_ade.devices = [_device(index, profile_assign_time=f"2026-01-{index + 1:02d}T00:00:00Z") for index in range(20)]

    result = runner.invoke(app, ["ade", "devices", "--sort", "profile-assigned", "--limit", "2", "--format", "json"])

    assert stub_ade.calls[0]["limit"] is None
    assert _serials(result.stdout) == ["SERIAL0000019", "SERIAL0000018"]
    assert "Showing 2 of 20" in result.stderr


def test_sort_adds_a_date_column_to_the_table(stub_ade: type[_StubAdeResource]) -> None:
    """The table shows the sorted date so the order can be checked."""
    stub_ade.devices = [_device(0, device_assigned_date="2025-02-20T21:01:19Z")]

    result = runner.invoke(app, ["ade", "devices", "--sort", "device-assigned"])

    assert "2025-02-20" in result.stdout


def test_os_is_macos_in_every_format(stub_ade: type[_StubAdeResource]) -> None:
    """OSX is shown as macOS in structured output and in CSV."""
    structured = runner.invoke(app, ["ade", "devices", "--limit", "1", "--format", "json"])
    csv = runner.invoke(app, ["ade", "devices", "--limit", "1", "--format", "csv"])

    assert json.loads(structured.stdout)[0]["os"] == "macOS"
    assert "macOS" in csv.stdout
    assert "OSX" not in csv.stdout
