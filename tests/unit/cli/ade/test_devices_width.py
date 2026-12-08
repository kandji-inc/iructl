"""Tests for the width rules and the width-dependent columns of the ADE tables."""

from io import StringIO
from pathlib import Path
from typing import Any

import pytest
from rich.console import Console
from typer.testing import CliRunner

from iructl import app
from iructl._cli.ade import commands
from iructl._cli.ade.render import DEFAULT_TABLE_WIDTH, table_width
from tests.unit.cli.ade.test_devices import _device, _StubAdeResource

runner = CliRunner()
_LONG: dict[str, Any] = {
    "serial_number": "ABCDEFGHIJKL",
    "model": "MacBook Pro (16-inch, 2025)",
    "dep_account": {"id": "00000000-0000-4000-8000-000000000001", "server_name": "Example Device Management"},
    "user_id": 4747,
}


@pytest.fixture(autouse=True)
def stub_ade(monkeypatch: pytest.MonkeyPatch) -> type[_StubAdeResource]:
    """Serve one device with long values, and clear COLUMNS so each test sets its own."""
    _StubAdeResource.devices = [_device(0, **_LONG)]
    _StubAdeResource.calls = []
    monkeypatch.setattr(commands, "AppleAdeResource", _StubAdeResource)
    monkeypatch.setattr(commands, "api_config_prompt", lambda *_a, **_kw: object())
    monkeypatch.delenv("COLUMNS", raising=False)
    return _StubAdeResource


def _run(*args: str, columns: str | None = None) -> str:
    env = {} if columns is None else {"COLUMNS": columns}
    return runner.invoke(app, ["ade", "devices", *args], env=env).stdout


def _header(stdout: str) -> str:
    return next(line for line in stdout.splitlines() if "Serial Number" in line)


def _widest(stdout: str) -> int:
    return max(len(line) for line in stdout.splitlines())


class TestTableWidth:
    """table_width follows COLUMNS, then the window, then 80."""

    def test_a_terminal_uses_its_own_width_without_a_cap(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """On a terminal the real window width is used, however wide."""
        monkeypatch.delenv("COLUMNS", raising=False)

        assert table_width(Console(file=StringIO(), force_terminal=True, width=400)) == 400

    def test_columns_is_honored_without_a_terminal(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """COLUMNS is an explicit request, so a pipe or CI job follows it."""
        monkeypatch.setenv("COLUMNS", "140")

        assert table_width(Console(file=StringIO(), force_terminal=False)) == 140

    def test_no_terminal_and_no_columns_is_80(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Without a window or COLUMNS the width is 80."""
        monkeypatch.delenv("COLUMNS", raising=False)
        monkeypatch.setattr("os.get_terminal_size", lambda *_a: (_ for _ in ()).throw(OSError()))

        assert table_width(Console(file=StringIO(), force_terminal=False)) == DEFAULT_TABLE_WIDTH == 80

    def test_a_file_is_80_even_in_a_terminal(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A file is not interactive, so it does not take the window width."""
        monkeypatch.delenv("COLUMNS", raising=False)

        assert table_width(Console(file=StringIO(), force_terminal=True, width=200), to_file=True) == 80

    def test_a_file_follows_columns_when_set(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """An explicit COLUMNS applies to files too."""
        monkeypatch.setenv("COLUMNS", "150")

        assert table_width(Console(file=StringIO(), force_terminal=True, width=200), to_file=True) == 150


def test_default_without_columns_fits_80_with_the_narrow_columns() -> None:
    """With no terminal and no COLUMNS the table fits 80 and shows five columns."""
    stdout = _run()

    assert _widest(stdout) <= 80
    header = _header(stdout)
    for name in ("Serial Number", "Model", "Enroll To", "Profile", "Assigned"):
        assert name in header
    assert "Token" not in header


def test_narrow_tier_shows_the_assigned_date_only() -> None:
    """The narrow table gives Assigned 10 characters, so the time is left out."""
    stdout = _run(columns="80")

    assert "2025-02-20" in stdout
    assert "2025-02-20T21:01" not in stdout


def test_99_columns_is_still_narrow_and_100_is_wide() -> None:
    """The wide columns start at 100."""
    assert "Token" not in _header(_run(columns="99"))
    assert "Token" in _header(_run(columns="100"))


def test_wide_tier_shows_token_and_the_time() -> None:
    """At 140 columns the table adds Token, and Assigned shows the ISO 8601 time."""
    stdout = _run(columns="140")

    assert _widest(stdout) <= 140
    assert "2025-02-20T21:01:19Z" in stdout
    assert "MacBook Pro (16-inch, 2025)" in stdout


def test_a_very_wide_window_is_not_capped() -> None:
    """COLUMNS=300 is respected, so the table can pass the old cap of 160."""
    stdout = _run(columns="300")

    assert 160 < _widest(stdout) <= 300


def test_narrow_tier_keeps_every_header_at_80() -> None:
    """Long values end in an ellipsis, and the headers stay whole."""
    stdout = _run(columns="80")

    assert _widest(stdout) <= 80
    assert "…" in stdout
    for name in ("Serial Number", "Enroll To", "Profile", "Assigned"):
        assert name in _header(stdout)


def test_output_file_is_80_by_default(tmp_path: Path) -> None:
    """A table written to a file fits 80 columns."""
    target = tmp_path / "devices.txt"

    runner.invoke(app, ["ade", "devices", "--output", str(target)])

    lines = target.read_text().splitlines()
    assert max(len(line) for line in lines) <= 80
    assert any("Serial Number" in line for line in lines)
