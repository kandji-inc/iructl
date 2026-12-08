"""Tests for `iructl ade public-key`, which saves the certificate to a file by default."""

from pathlib import Path
from typing import Self

import pytest
from typer.testing import CliRunner

from iructl import app
from iructl._cli.ade import commands
from tests.fixtures.ade import PUBLIC_KEY_PEM

runner = CliRunner()

_DEFAULT_NAME = "iru-device-management-public-key.pem"


class _StubAdeResource:
    """A stand-in for AppleAdeResource that never makes an HTTP request."""

    def __init__(self, config: object) -> None:
        pass

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def public_key(self) -> str:
        return PUBLIC_KEY_PEM


@pytest.fixture(autouse=True)
def stub_ade(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Patch the resource and credential prompt, and run each test in a temp directory."""
    monkeypatch.setattr(commands, "AppleAdeResource", _StubAdeResource)
    monkeypatch.setattr(commands, "api_config_prompt", lambda *_a, **_kw: object())
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_default_writes_the_named_file_in_the_current_directory(stub_ade: Path) -> None:
    """With no options, the certificate lands in the working directory under a vendor-named file."""
    result = runner.invoke(app, ["ade", "public-key"])

    assert result.exit_code == 0
    assert (stub_ade / _DEFAULT_NAME).read_bytes() == PUBLIC_KEY_PEM.encode("utf-8")


@pytest.mark.parametrize("flag", ["-o", "--output"])
def test_output_flags_choose_the_file(flag: str, stub_ade: Path) -> None:
    """Both -o and --output select the destination."""
    target = stub_ade / "custom.pem"

    result = runner.invoke(app, ["ade", "public-key", flag, str(target)])

    assert result.exit_code == 0
    assert target.read_bytes() == PUBLIC_KEY_PEM.encode("utf-8")
    assert not (stub_ade / _DEFAULT_NAME).exists()


def test_dash_writes_byte_exact_pem_to_stdout(stub_ade: Path) -> None:
    """-o - keeps the pipe workflow, and the PEM must reach stdout unchanged."""
    result = runner.invoke(app, ["ade", "public-key", "-o", "-"])

    assert result.exit_code == 0
    assert result.stdout == PUBLIC_KEY_PEM
    assert not (stub_ade / _DEFAULT_NAME).exists()


def test_existing_file_is_never_overwritten(stub_ade: Path) -> None:
    """The command has no force flag: an existing file makes it fail and stay untouched."""
    existing = stub_ade / _DEFAULT_NAME
    existing.write_text("keep me")

    result = runner.invoke(app, ["ade", "public-key"])

    assert result.exit_code != 0
    assert existing.read_text() == "keep me"


def test_help_offers_no_overwrite_flag() -> None:
    """Overwriting must stay a manual step, so no --force or --overwrite flag exists."""
    result = runner.invoke(app, ["ade", "public-key", "--help"])

    assert result.exit_code == 0
    assert "--force" not in result.stdout
    assert "--overwrite" not in result.stdout
    assert _DEFAULT_NAME in result.stdout
