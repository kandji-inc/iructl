"""Tests for choosing the columns of the `iructl ade devices` table."""

import pytest
from typer.testing import CliRunner

from iructl import app
from iructl._cli.ade import commands
from tests.unit.cli.ade.test_devices import _device, _StubAdeResource

runner = CliRunner()


@pytest.fixture(autouse=True)
def stub_ade(monkeypatch: pytest.MonkeyPatch) -> None:
    """Patch the resource and the credential prompt."""
    _StubAdeResource.devices = [_device(0, description="Front desk", asset_tag="A-17", tags=["tag-a", "tag-b"])]
    _StubAdeResource.calls = []
    monkeypatch.setattr(commands, "AppleAdeResource", _StubAdeResource)
    monkeypatch.setattr(commands, "api_config_prompt", lambda *_a, **_kw: object())


def _header(*args: str, columns: str = "250", env: dict[str, str] | None = None) -> str:
    """Run `ade devices` and return the header row."""
    result = runner.invoke(app, ["ade", "devices", *args], env={"COLUMNS": columns, **(env or {})})
    assert result.exit_code == 0, result.output
    return next(line for line in result.stdout.splitlines() if "Serial Number" in line)


def test_columns_option_picks_and_orders_the_columns() -> None:
    """Only the named columns show, in the order given."""
    header = _header("--columns", "model,serial")

    assert header.index("Model") < header.index("Serial Number")
    assert "Profile" not in header
    assert "Enroll To" not in header


def test_extra_columns_are_available() -> None:
    """Description, asset tag, and tags can be added, and their values show."""
    result = runner.invoke(
        app, ["ade", "devices", "--columns", "serial,description,asset-tag,tags"], env={"COLUMNS": "250"}
    )

    assert result.exit_code == 0
    for text in ("Description", "Asset Tag", "Tags", "Front desk", "A-17", "tag-a;tag-b"):
        assert text in result.stdout


def test_date_column_follows_the_sort_key() -> None:
    """The date column keeps its name from --sort."""
    header = _header("--columns", "serial,date", "--sort", "enrolled")

    assert "Enrolled" in header


def test_chosen_columns_do_not_change_with_the_width() -> None:
    """An explicit choice is not trimmed to a narrow tier."""
    header = _header("--columns", "serial,token", columns="80")

    assert "Token" in header


def test_environment_variable_sets_the_columns() -> None:
    """IRUCTL_ADE_DEVICE_COLUMNS works as the default, and the option wins."""
    env = {"IRUCTL_ADE_DEVICE_COLUMNS": "serial,model"}

    assert "Model" in _header(env=env)
    assert "Model" not in _header("--columns", "serial", env=env)


def test_unknown_column_is_a_usage_error() -> None:
    """A wrong name exits 2 and lists the valid names."""
    result = runner.invoke(app, ["ade", "devices", "--columns", "serial,nope"])

    assert result.exit_code == 2
    assert "nope" in result.output
    assert "asset-tag" in result.output


def test_duplicate_column_is_a_usage_error() -> None:
    """A column named twice is rejected."""
    result = runner.invoke(app, ["ade", "devices", "--columns", "serial,serial"])

    assert result.exit_code == 2


def test_columns_do_not_change_structured_output() -> None:
    """JSON keeps every field."""
    result = runner.invoke(app, ["ade", "devices", "--columns", "serial", "-f", "json"])

    assert result.exit_code == 0
    assert "asset_tag" in result.stdout


def test_empty_column_list_is_a_usage_error() -> None:
    """A list with no names is rejected."""
    result = runner.invoke(app, ["ade", "devices", "--columns", ","])

    assert result.exit_code == 2
