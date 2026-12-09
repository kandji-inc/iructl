"""Tests for stdout hygiene, empty results, `--all` with `--limit`, and the PEM check."""

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Self

import pytest
from typer.testing import CliRunner

from iructl import app
from iructl._cli.ade import commands
from tests.unit.cli.ade import test_check, test_devices, test_public_key

runner = CliRunner()


class _EmptyAdeResource:
    """Returns no tokens and no devices."""

    def __init__(self, config: object) -> None:
        pass

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def list(self) -> SimpleNamespace:
        return SimpleNamespace(results=[])

    def list_devices(self, **_kwargs: object) -> SimpleNamespace:
        return SimpleNamespace(results=[], count=0)


@pytest.fixture
def empty_ade(monkeypatch: pytest.MonkeyPatch) -> None:
    """Patch the resource to return nothing."""
    monkeypatch.setattr(commands, "AppleAdeResource", _EmptyAdeResource)
    monkeypatch.setattr(commands, "api_config_prompt", lambda *_a, **_kw: object())


@pytest.mark.parametrize("command", [["ade", "list"], ["ade", "devices"]])
def test_empty_json_is_an_empty_list(empty_ade: None, command: list[str]) -> None:
    """No results still gives parseable JSON on stdout."""
    result = runner.invoke(app, [*command, "-f", "json"])

    assert result.exit_code == 0
    assert json.loads(result.stdout) == []


def test_empty_csv_keeps_stdout_clean(empty_ade: None) -> None:
    """No results never puts the warning on stdout in a structured format."""
    result = runner.invoke(app, ["ade", "devices", "-f", "csv"])

    assert result.exit_code == 0
    assert "No ADE devices" not in result.stdout


def test_empty_table_still_warns(empty_ade: None) -> None:
    """The table format keeps the warning."""
    result = runner.invoke(app, ["ade", "list"])

    assert "No ADE integrations found" in result.output


def test_check_json_stdout_is_only_json(monkeypatch: pytest.MonkeyPatch) -> None:
    """The success sentence goes to stderr, so stdout parses."""
    monkeypatch.setattr(commands, "AppleAdeResource", test_check._StubAdeResource)
    monkeypatch.setattr(commands, "api_config_prompt", lambda *_a, **_kw: object())
    monkeypatch.setattr(test_check._StubAdeResource, "days_left", [169])

    result = runner.invoke(app, ["ade", "check", "--all", "-f", "json"])

    assert result.exit_code == 0
    assert isinstance(json.loads(result.stdout), list)


def test_all_with_default_limit_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    """--all --limit 50 conflicts even though 50 is the default."""
    monkeypatch.setattr(commands, "AppleAdeResource", test_devices._StubAdeResource)
    monkeypatch.setattr(commands, "api_config_prompt", lambda *_a, **_kw: object())

    result = runner.invoke(app, ["ade", "devices", "--all", "--limit", "50"])

    assert result.exit_code == 2


def test_public_key_rejects_a_response_that_is_not_a_pem(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """An HTML body is not saved, so a retry is not blocked by a bad file."""

    class _Html(test_public_key._StubAdeResource):
        def public_key(self) -> str:
            return "<html>login</html>"

    monkeypatch.setattr(commands, "AppleAdeResource", _Html)
    monkeypatch.setattr(commands, "api_config_prompt", lambda *_a, **_kw: object())
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(app, ["ade", "public-key"])

    assert result.exit_code == 1
    assert list(tmp_path.iterdir()) == []
