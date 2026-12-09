"""Tests for the width-dependent columns of `ade list` and `ade check`."""

import pytest
from typer.testing import CliRunner

from iructl import app
from iructl._cli.ade import commands
from tests.unit.cli.ade.test_check import _StubAdeResource

runner = CliRunner()


@pytest.fixture(autouse=True)
def stub_ade(monkeypatch: pytest.MonkeyPatch) -> type[_StubAdeResource]:
    """Serve two integrations and clear COLUMNS."""
    _StubAdeResource.days_left = [169, 20]
    monkeypatch.setattr(commands, "AppleAdeResource", _StubAdeResource)
    monkeypatch.setattr(commands, "api_config_prompt", lambda *_a, **_kw: object())
    monkeypatch.delenv("COLUMNS", raising=False)
    return _StubAdeResource


@pytest.mark.parametrize("command", [["ade", "list"], ["ade", "check", "--all"]])
def test_fits_80_with_the_narrow_columns(command: list[str]) -> None:
    """With no terminal or COLUMNS the table fits 80, with Blueprint and Expiry left out."""
    stdout = runner.invoke(app, command).stdout

    assert max(len(line) for line in stdout.splitlines()) <= 80
    header = next(line for line in stdout.splitlines() if "Server Name" in line)
    for name in ("ID", "Server Name", "Days Left", "Devices"):
        assert name in header
    assert "Blueprint" not in header
    assert "Expiry" not in header


@pytest.mark.parametrize("command", [["ade", "list"], ["ade", "check", "--all"]])
def test_wide_window_adds_blueprint_and_expiry(command: list[str]) -> None:
    """At 100 columns or more the table shows every column."""
    stdout = runner.invoke(app, command, env={"COLUMNS": "120"}).stdout

    header = next(line for line in stdout.splitlines() if "Server Name" in line)
    assert "Blueprint" in header
    assert "Expiry" in header
