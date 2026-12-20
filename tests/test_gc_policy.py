"""Full garbage collections kept out of the owner's actions (release 5.309, the design workspace's docs/mods/speed-plan.md,
decision 1492): the real app's ``run`` freezes what start-up made, raises the oldest generation's threshold, and collects
when DocRepo has been idle. Only ``run`` starts it, so no test's application gets it; these tests call its parts."""
from __future__ import annotations

import gc
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from docrepo import app  # noqa: E402


@pytest.fixture
def gc_kept():
    """Python's own collection settings as they were, put back after the test."""
    thresholds, frozen = gc.get_threshold(), app._gc_frozen[0]
    set_threshold, unfreeze = gc.set_threshold, gc.unfreeze  # the real ones, whatever a test patched
    yield
    set_threshold(*thresholds)
    unfreeze()
    app._gc_frozen[0] = frozen


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_it_collects_only_when_idle_and_something_was_made():
    clock, idle, counts, runs = Clock(), [0.0], [(5, 0, 0)], []
    c = app.IdleCollector(lambda: idle[0], clock=clock, collect=lambda: runs.append(clock.now), counts=lambda: counts[0])
    assert not c.tick() and runs == []  # in use
    idle[0] = app.GC_IDLE_SECONDS
    assert c.tick() and runs == [1000.0] and c.runs == 1
    counts[0] = (0, 0, 0)
    clock.now += 60
    assert not c.tick() and len(runs) == 1  # nothing made since
    counts[0] = (1, 0, 0)
    assert c.tick() and len(runs) == 2


def test_it_collects_at_the_longest_wait_even_in_use():
    clock, runs = Clock(), []
    c = app.IdleCollector(lambda: 0.0, clock=clock, collect=lambda: runs.append(1), counts=lambda: (3, 1, 0))
    clock.now += app.GC_AT_MOST_SECONDS - 1
    assert not c.tick()
    clock.now += 1
    assert c.tick() and runs == [1]
    assert not c.tick()  # and waits as long again


def test_a_tick_never_raises():
    def broken() -> float:
        raise RuntimeError("no idle measure")

    assert app.IdleCollector(broken, counts=lambda: (1, 0, 0)).tick() is False

    def failing() -> None:
        raise MemoryError

    assert app.IdleCollector(lambda: 99.0, collect=failing, counts=lambda: (1, 0, 0)).tick() is False


def test_the_policy_freezes_once_raises_the_threshold_and_starts_its_timer(gc_kept, monkeypatch):
    qt = QApplication.instance() or QApplication([])
    app._gc_frozen[0] = False
    freezes: list[int] = []
    real_freeze = gc.freeze
    monkeypatch.setattr(app.gc, "freeze", lambda: (freezes.append(1), real_freeze())[1])
    first = app.start_gc_policy(qt, lambda: 0.0)
    assert first is not None and gc.get_threshold() == app.GC_THRESHOLDS and gc.get_freeze_count() > 0 and freezes == [1]
    assert first.timer is not None and first.timer.isActive() and first.timer.interval() == app.GC_EVERY_MS
    second = app.start_gc_policy(qt, lambda: 0.0)
    assert second is not None and freezes == [1]  # frozen once
    for c in (first, second):
        c.timer.stop()
        c.timer.deleteLater()


def test_the_policy_never_raises(gc_kept, monkeypatch):
    def broken(*_a) -> None:
        raise ValueError("no thresholds")

    monkeypatch.setattr(app.gc, "set_threshold", broken)
    assert app.start_gc_policy(QApplication.instance() or QApplication([]), lambda: 0.0) is None
