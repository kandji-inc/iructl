"""Shared fixtures for the ADE CLI tests."""

from types import SimpleNamespace
from typing import Self

import pytest

from iructl._cli.ade import commands
from tests.fixtures.ade import BLUEPRINT_ID

BLUEPRINT_NAME = "Primary Map"


class StubBlueprintsResource:
    """Serves a fixed Blueprint list, or raises, and counts how often it is read."""

    names: dict[str, str] = {}
    error: Exception | None = None
    reads = 0

    def __init__(self, config: object) -> None:
        pass

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def list(self) -> SimpleNamespace:
        """Return the Blueprints, or raise the configured error."""
        type(self).reads += 1
        if self.error is not None:
            raise self.error
        return SimpleNamespace(
            results=[SimpleNamespace(id=blueprint_id, name=name) for blueprint_id, name in self.names.items()]
        )


@pytest.fixture(autouse=True)
def stub_blueprints(monkeypatch: pytest.MonkeyPatch) -> type[StubBlueprintsResource]:
    """Patch the Blueprints lookup so no ADE CLI test makes a request."""
    StubBlueprintsResource.names = {BLUEPRINT_ID: BLUEPRINT_NAME}
    StubBlueprintsResource.error = None
    StubBlueprintsResource.reads = 0
    monkeypatch.setattr(commands, "BlueprintsResource", StubBlueprintsResource)
    return StubBlueprintsResource
