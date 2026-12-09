"""Tests for the `iructl ade check` command and its exit-code contract.

Exit codes: 0 all tokens valid, 10 a token expires within the threshold,
11 a token is already expired. Exit 1 stays reserved for tool errors and
2 for usage errors, which Click owns.
"""

from types import SimpleNamespace
from typing import Self

import pytest
from typer.testing import CliRunner

from iructl import app
from iructl._cli.ade import commands
from iructl.api import AdeTokenPayload
from tests.fixtures.ade import ES_TOKEN_ID, ROUTING_TOKEN_ID, ade_token

runner = CliRunner()


class _StubAdeResource:
    """A stand-in for AppleAdeResource that never makes an HTTP request."""

    days_left: list[int] = []

    def __init__(self, config: object) -> None:
        pass

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def list(self) -> SimpleNamespace:
        ids = [ES_TOKEN_ID, ROUTING_TOKEN_ID]
        tokens = [
            AdeTokenPayload.model_validate(ade_token(ids[i % 2], days_left=days))
            for i, days in enumerate(self.days_left)
        ]
        return SimpleNamespace(results=tokens)


@pytest.fixture(autouse=True)
def stub_ade(monkeypatch: pytest.MonkeyPatch) -> type[_StubAdeResource]:
    """Patch AppleAdeResource and the credential prompt for every test."""
    _StubAdeResource.days_left = []
    monkeypatch.setattr(commands, "AppleAdeResource", _StubAdeResource)
    monkeypatch.setattr(commands, "api_config_prompt", lambda *_a, **_kw: object())
    return _StubAdeResource


def test_exit_0_when_all_tokens_beyond_threshold(stub_ade: type[_StubAdeResource]) -> None:
    """A token with more days left than the threshold passes."""
    stub_ade.days_left = [169, 31]

    result = runner.invoke(app, ["ade", "check"])

    assert result.exit_code == 0


def test_exit_10_when_token_expires_within_threshold(stub_ade: type[_StubAdeResource]) -> None:
    """A token inside the default 30-day window fails with exit 10."""
    stub_ade.days_left = [169, 20]

    result = runner.invoke(app, ["ade", "check"])

    assert result.exit_code == 10


def test_threshold_is_inclusive(stub_ade: type[_StubAdeResource]) -> None:
    """Exactly 30 days left counts as expiring."""
    stub_ade.days_left = [30]

    result = runner.invoke(app, ["ade", "check"])

    assert result.exit_code == 10


def test_within_option_changes_the_threshold(stub_ade: type[_StubAdeResource]) -> None:
    """--within widens the window; 45 days left fails at --within 60 only."""
    stub_ade.days_left = [45]

    assert runner.invoke(app, ["ade", "check"]).exit_code == 0
    assert runner.invoke(app, ["ade", "check", "--within", "60"]).exit_code == 10


@pytest.mark.parametrize("days", [0, -5])
def test_exit_11_when_token_is_expired(stub_ade: type[_StubAdeResource], days: int) -> None:
    """Zero or negative days left is expired, not merely expiring."""
    stub_ade.days_left = [days]

    result = runner.invoke(app, ["ade", "check"])

    assert result.exit_code == 11


def test_expired_wins_over_expiring(stub_ade: type[_StubAdeResource]) -> None:
    """With one expired and one expiring token, the worse code wins."""
    stub_ade.days_left = [20, -1]

    result = runner.invoke(app, ["ade", "check"])

    assert result.exit_code == 11


def test_json_output_lists_only_failing_tokens(stub_ade: type[_StubAdeResource]) -> None:
    """JSON output holds the failing tokens and omits healthy ones."""
    stub_ade.days_left = [169, 20]

    result = runner.invoke(app, ["ade", "check", "--format", "json"])

    assert result.exit_code == 10
    assert ROUTING_TOKEN_ID in result.stdout.lower()
    assert ES_TOKEN_ID not in result.stdout.lower()


def test_exit_1_when_days_left_is_unknown(stub_ade: type[_StubAdeResource]) -> None:
    """A token without days_left is a tool error, never a silent pass."""
    stub_ade.days_left = [None]  # type: ignore[list-item]

    result = runner.invoke(app, ["ade", "check"])

    assert result.exit_code == 1


def test_all_option_lists_every_token_without_changing_exit_code(
    stub_ade: type[_StubAdeResource],
) -> None:
    """--all prints healthy tokens too; the exit code still follows the threshold."""
    stub_ade.days_left = [169, 20]

    result = runner.invoke(app, ["ade", "check", "--all", "--format", "json"])

    assert result.exit_code == 10
    assert ROUTING_TOKEN_ID in result.stdout.lower()
    assert ES_TOKEN_ID in result.stdout.lower()


def test_all_option_exit_0_when_all_tokens_healthy(stub_ade: type[_StubAdeResource]) -> None:
    """--all on a healthy fleet still exits 0 and prints every token."""
    stub_ade.days_left = [169, 90]

    result = runner.invoke(app, ["ade", "check", "--all", "--format", "json"])

    assert result.exit_code == 0
    assert ES_TOKEN_ID in result.stdout.lower()
    assert ROUTING_TOKEN_ID in result.stdout.lower()


def test_output_is_sorted_by_days_left(stub_ade: type[_StubAdeResource]) -> None:
    """The token with the fewest days left comes first."""
    stub_ade.days_left = [169, 20]  # ES token has 169, routing token has 20.

    result = runner.invoke(app, ["ade", "check", "--all", "--format", "json"])

    text = result.stdout.lower()
    assert text.index(ROUTING_TOKEN_ID) < text.index(ES_TOKEN_ID)
