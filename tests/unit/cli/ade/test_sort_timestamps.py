"""Tests for `--sort` with naive or malformed timestamps."""

import time

import pytest

from iructl._cli.ade.render import DeviceSort, sort_devices
from iructl.api import AdeDevicePayload
from tests.fixtures.ade import ade_device


def _at(index: int, value: str | None) -> AdeDevicePayload:
    """Build a device whose assigned date is the given raw value."""
    payload = ade_device(f"00000000-0000-4000-8000-{index:012d}")
    payload["device_assigned_date"] = value
    return AdeDevicePayload.model_validate(payload)


def test_naive_timestamps_are_read_as_utc(monkeypatch: pytest.MonkeyPatch) -> None:
    """The result does not depend on the operator's time zone."""
    monkeypatch.setenv("TZ", "Pacific/Kiritimati")
    time.tzset()
    early, late = _at(1, "2026-01-01T05:00:00Z"), _at(2, "2026-01-01T09:00:00")

    assert sort_devices([early, late], DeviceSort.DEVICE_ASSIGNED) == [late, early]


def test_malformed_timestamp_sorts_last() -> None:
    """A bad value does not crash the command."""
    bad, good = _at(1, "not a date"), _at(2, "2026-01-01T00:00:00Z")

    assert sort_devices([bad, good], DeviceSort.DEVICE_ASSIGNED) == [good, bad]
