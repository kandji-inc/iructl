"""Structured output must never be hard-wrapped, and the help must fit 80 columns."""

import csv
import io
import json
from typing import Any

import pytest
from typer.testing import CliRunner

from iructl import app
from iructl._cli.ade import commands
from tests.unit.cli.ade.test_devices import _device, _StubAdeResource

runner = CliRunner()
_LONG = "x" * 300


@pytest.fixture(autouse=True)
def stub_ade(monkeypatch: pytest.MonkeyPatch) -> type[_StubAdeResource]:
    """Serve one device whose values are far wider than any terminal."""
    _StubAdeResource.devices = [_device(0, description=_LONG, tags=["t" * 150, "u" * 150])]
    _StubAdeResource.calls = []
    monkeypatch.setattr(commands, "AppleAdeResource", _StubAdeResource)
    monkeypatch.setattr(commands, "api_config_prompt", lambda *_a, **_kw: object())
    monkeypatch.delenv("COLUMNS", raising=False)
    return _StubAdeResource


@pytest.mark.parametrize("fmt", ["json", "yaml", "plist", "csv"])
def test_long_values_stay_on_one_line_without_a_terminal(fmt: str) -> None:
    """A 300-character value is not split across lines when stdout is not a TTY."""
    result = runner.invoke(app, ["ade", "devices", "--format", fmt])

    assert any(_LONG in line for line in result.stdout.splitlines())


def test_json_is_valid_with_long_values() -> None:
    """A wrapped JSON string would be invalid; this one parses."""
    result = runner.invoke(app, ["ade", "devices", "--format", "json"])

    assert json.loads(result.stdout)[0]["description"] == _LONG


def test_csv_has_a_header_and_one_row_and_no_blank_line() -> None:
    """The CSV ends after its last row, with no empty record."""
    result = runner.invoke(app, ["ade", "devices", "--format", "csv"])

    rows: list[Any] = list(csv.reader(io.StringIO(result.stdout)))
    assert len(rows) == 2
    assert all(row for row in rows)


@pytest.mark.parametrize(
    "command",
    [
        ["list"],
        ["check"],
        ["show"],
        ["public-key"],
        ["create"],
        ["update"],
        ["renew"],
        ["delete"],
        ["devices"],
        ["device", "show"],
        ["device", "set"],
    ],
)
def test_help_fits_80_columns_without_truncation(command: list[str]) -> None:
    """No option name or description is cut with an ellipsis at 80 columns."""
    result = runner.invoke(app, ["ade", *command, "--help"], env={"COLUMNS": "80"})

    assert result.exit_code == 0
    assert "…" not in result.stdout
