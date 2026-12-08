"""The Today side panel's hover rules without Qt (release 5.241, the design workspace's
``docs/mods/group-b-2026-12-03-plan.md``, decisions 1072 and 1073): ``"hover": false`` stops the pointer narrowing it too,
and a panel docked to stay wide is pinned wide. The times are fed in directly."""
from __future__ import annotations

from docrepo.panel_rules import Hover


def test_hover_off_never_narrows_by_itself():
    """Decision 1073: with hover off, the pointer leaving no longer narrows it; nothing waits on a timer."""
    h = Hover(400, 1500, enabled=False)
    h.open_wide()
    h.pointer_in(0)
    h.pointer_out(100)
    assert h.tick(10_000) and h.wide
    assert not h.waiting()


def test_hover_off_still_narrows_on_contract():
    h = Hover(400, 1500, enabled=False)
    h.open_wide()
    h.pointer_out(100)
    h.contract()
    assert not h.wide and not h.tick(10_000)


def test_hover_on_still_narrows_after_the_pointer_leaves():
    """Today's rule, kept: contract_ms after the pointer leaves."""
    h = Hover(400, 1500)
    h.pointer_in(0)
    assert h.tick(400)
    h.pointer_out(1000)
    assert h.waiting()
    assert h.tick(2499)
    assert not h.tick(2500)


def test_pinned_is_wide_whatever_happens():
    """Decision 1072: docked to stay wide, nothing narrows it: the pointer leaving, Esc, closing; and no timer is needed."""
    h = Hover(400, 1500)
    h.pin(True)
    assert h.wide and h.pinned and not h.waiting()
    h.pointer_in(0)
    h.pointer_out(10)
    assert h.tick(100_000) and not h.waiting()
    h.contract()
    assert h.wide and h.tick(200_000)
    h.open_wide()
    assert h.wide and not h.waiting(holding=False)


def test_pinned_with_hover_off_is_wide_too():
    h = Hover(400, 1500, enabled=False)
    h.pin(True)
    h.contract()
    assert h.tick(9000) and h.wide


def test_unpinned_under_the_pointer_narrows_at_once_and_waits_for_it_to_leave():
    """Unpinned with the pointer on it: narrow now, and, as after Esc, not widened again until the pointer leaves and
    comes back and rests."""
    h = Hover(400, 1500)
    h.pin(True)
    h.pointer_in(0)
    h.pin(False)
    assert not h.wide and not h.pinned and h.dismissed
    assert not h.tick(10_000)
    h.pointer_out(10_001)
    h.pointer_in(10_002)
    assert not h.tick(10_100)
    assert h.tick(10_402)


def test_unpinned_away_from_the_pointer_widens_on_the_next_rest():
    h = Hover(400, 1500)
    h.pin(True)
    h.pin(False)
    assert not h.wide and not h.dismissed
    h.pointer_in(0)
    assert h.tick(400)
