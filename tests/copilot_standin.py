"""The stand-in Copilot CLI for the tests (release 5.250): ``StandIn`` is a ``copilot_cli.Found`` whose command is this
repo's Python running ``tests/fake_copilot.py`` isolated, with the stand-in's own options first. ``copilot_cli.start``
starts it as it would start Copilot CLI, so the tests drive real pipes without the real program or the network."""
from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

from docrepo import copilot_cli

FAKE = Path(__file__).resolve().parent / "fake_copilot.py"


@dataclass(frozen=True)
class StandIn(copilot_cli.Found):
    """The stand-in, with its behaviour (``--fake-…`` options, ``fake_copilot.py``'s docstring)."""

    behaviour: tuple[str, ...] = ()

    def command(self) -> list[str]:
        return [sys.executable, "-I", str(FAKE), *self.behaviour]


def standin(*behaviour: str) -> StandIn:
    return StandIn(str(FAKE), "exe", "PATH", tuple(behaviour))


def use_standin(monkeypatch: pytest.MonkeyPatch, *behaviour: str) -> StandIn:
    """Make ``copilot_cli.resolve`` find the stand-in."""
    found = standin(*behaviour)
    monkeypatch.setattr(copilot_cli, "resolve", lambda settings=None: found)
    return found
