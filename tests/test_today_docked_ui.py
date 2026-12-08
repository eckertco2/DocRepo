"""Today docked at a screen edge (release 5.178, the design workspace's ``docs/mods/today-docked-plan.md``, decisions 833 to
835), driven offscreen with the stand-in for Windows in ``today_dock.API``: nothing is registered with Windows, and no
window is shown on the desktop. The tick docks and fills the height; unticking, closing and quitting each give the strip
back once; a refusal floats, unticks and says so; the grip and a move to the other side move the strip; widening doesn't.
Since release 5.241 (decisions 1071, 1072 and 1074), Stay wide while docked: the strip the width widened, the panel pinned
wide, and the grip and the two Resets moving the strip."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from docrepo import db  # noqa: E402
from docrepo.appbar import ABM_NEW, ABM_QUERYPOS, ABM_REMOVE, ABM_SETPOS  # noqa: E402
from docrepo.ui import today_dock  # noqa: E402

import test_today_priority_ui as shared  # noqa: E402
from test_appbar import StandIn  # noqa: E402

qapp, app, panel = shared.qapp, shared.app, shared.panel  # the fixtures, shared


@pytest.fixture
def windows(monkeypatch):
    api = StandIn()
    monkeypatch.setattr(today_dock, "API", api)
    return api


def calls(api) -> list[int]:
    return [m for m, _ in api.calls]


def test_offscreen_the_line_is_greyed_and_nothing_docks(app, panel):
    line = next(a for a in panel.top_menu().actions() if a.text() == today_dock.LINE)
    assert line.isCheckable() and not line.isChecked() and not line.isEnabled()  # no stand-in: Windows can't be asked
    assert not panel.dock.dock() and panel.dock.strip is None


def test_the_tick_docks_and_fills_the_height(app, panel, windows):
    line = next(a for a in panel.top_menu().actions() if a.text() == today_dock.LINE)
    assert line.isEnabled() and not line.isChecked()
    line.trigger()
    assert calls(windows) == [ABM_NEW, ABM_QUERYPOS, ABM_SETPOS] and db.get_state(app.ctx.conn, today_dock.DOCKED_KEY) == "1"
    strip = panel.dock.rect()
    assert strip is not None and panel.geometry().height() == strip.height() and panel.geometry().y() == strip.y()
    assert strip.width() == panel.rest_width()
    assert next(a for a in panel.top_menu().actions() if a.text() == today_dock.LINE).isChecked()
    # Widened under the pointer, it lies over the other windows: the strip stays.
    windows.calls.clear()
    panel.hover.open_wide()
    panel.place_window(animate=False)
    assert windows.calls == [] and panel.width() > strip.width() and panel.dock.rect() == strip


def test_unticking_closing_and_quitting_each_give_it_back_once(app, panel, windows):
    panel.dock.set_wanted(True)
    panel.dock.set_wanted(False)
    assert calls(windows).count(ABM_REMOVE) == 1 and panel.dock.strip is None and db.get_state(app.ctx.conn, today_dock.DOCKED_KEY) == "0"
    panel.dock.set_wanted(True)
    panel.close_panel()
    assert calls(windows).count(ABM_REMOVE) == 2 and db.get_state(app.ctx.conn, today_dock.DOCKED_KEY) == "1"  # the tick stays
    panel.open_panel()  # docked again, as ticked
    assert panel.dock.strip is not None
    app.give_back_strip()  # as aboutToQuit does
    app.give_back_strip()
    assert calls(windows).count(ABM_REMOVE) == 3 and panel.dock.strip is None


def test_a_refusal_floats_unticks_and_says_so(app, panel, monkeypatch):
    monkeypatch.setattr(today_dock, "API", StandIn(refuse=ABM_SETPOS))
    panel.dock.set_wanted(True)
    assert panel.dock.strip is None and db.get_state(app.ctx.conn, today_dock.DOCKED_KEY) == "0"
    assert panel.note_label.text() == "Couldn't dock here, so it's floating." and not panel.note_row.isHidden()
    assert not next(a for a in panel.top_menu().actions() if a.text() == today_dock.LINE).isChecked()


def test_the_grip_and_a_move_to_the_other_side_move_the_strip(app, panel, windows):
    panel.dock.set_wanted(True)
    first = panel.dock.strip
    windows.calls.clear()
    panel._rest = str(panel.rest_width() + 40)  # the grip dragged wider, then let go
    panel.keep_rest()
    assert calls(windows) == [ABM_QUERYPOS, ABM_SETPOS] and panel.dock.strip.width == first.width + 40
    windows.calls.clear()
    other = "right" if panel.place_.side == "left" else "left"
    area = panel._screen().geometry()
    panel.dropped(area.topRight() if other == "right" else area.topLeft())
    assert panel.place_.side == other and calls(windows) == [ABM_QUERYPOS, ABM_SETPOS]
    s = panel.dock.strip
    assert (s.left == area.x()) if other == "left" else (s.right == area.x() + area.width())


# ---- Stay wide while docked (release 5.241, docs/mods/group-b-2026-12-03-plan.md, decisions 1071, 1072 and 1074) ----
def line(panel, words):
    return next(a for a in panel.top_menu().actions() if a.text() == words)


def test_offscreen_stay_wide_is_greyed_too(app, panel):
    db.set_state(app.ctx.conn, today_dock.DOCKED_KEY, "1")
    wide = line(panel, today_dock.WIDE_LINE)
    assert wide.isCheckable() and not wide.isChecked() and not wide.isEnabled()
    assert wide.toolTip() == today_dock.WIDE_TIP


def test_stay_wide_is_greyed_until_docked_and_keeps_its_tick(app, panel, windows):
    menu = panel.top_menu()
    dock = next(a for a in menu.actions() if a.text() == today_dock.LINE)
    wide = next(a for a in menu.actions() if a.text() == today_dock.WIDE_LINE)
    assert menu.actions().index(wide) == menu.actions().index(dock) + 1  # right under Dock at this edge
    assert dock.toolTip().endswith("It still widens over them under the pointer, unless it stays wide.")
    assert not wide.isEnabled() and not wide.isChecked()
    panel.dock.set_wide(True)  # ticked while floating: kept, and nothing else changes
    assert db.get_state(app.ctx.conn, today_dock.WIDE_KEY) == "1" and not panel.hover.pinned and panel.dock.strip is None
    wide = line(panel, today_dock.WIDE_LINE)
    assert wide.isChecked() and not wide.isEnabled()  # its tick shows while greyed
    line(panel, today_dock.LINE).trigger()
    wide = line(panel, today_dock.WIDE_LINE)
    assert wide.isChecked() and wide.isEnabled()


def test_docked_to_stay_wide_the_strip_is_the_width_widened(app, panel, windows):
    panel.dock.set_wanted(True)
    assert panel.dock.rect().width() == panel.rest_width() and not panel.hover.pinned
    windows.calls.clear()
    line(panel, today_dock.WIDE_LINE).trigger()
    assert db.get_state(app.ctx.conn, today_dock.WIDE_KEY) == "1" and calls(windows) == [ABM_QUERYPOS, ABM_SETPOS]
    strip = panel.dock.rect()
    assert strip.width() == panel.wide_width() and panel.dock.stays_wide()
    assert panel.hover.wide and panel.hover.pinned and panel.geometry() == strip  # the panel fills its wide strip
    tiles = [r.tile for r in panel.rows if r.tile is not None]
    assert all(not t.compact for t in tiles) and panel.close_button.isVisibleTo(panel)
    assert panel.grip.toolTip().startswith("Drag to set its width.")


def test_docked_to_stay_wide_it_never_narrows(app, panel, windows):
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtWidgets import QApplication

    clock = [0]
    panel.clock = lambda: clock[0]
    panel.dock.set_wide(True)
    panel.dock.set_wanted(True)
    assert panel.hover.pinned and panel.dock.rect().width() == panel.wide_width()
    panel.leaveEvent(QEvent(QEvent.Type.Leave))
    clock[0] = panel.hover.contract_ms + 10_000
    panel._hover_tick()
    assert panel.hover.wide and not panel._hover_timer.isActive()
    QApplication.sendEvent(panel, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
    assert panel.hover.wide and panel.width() == panel.dock.rect().width()
    panel.close_panel()  # closing gives the strip back and lets it go
    assert panel.dock.strip is None and not panel.hover.pinned and not panel.hover.wide
    panel.open_panel()  # and opening docks it again, wide, as ticked
    assert panel.dock.stays_wide() and panel.hover.pinned and panel.dock.rect().width() == panel.wide_width()


def test_docked_to_stay_wide_the_grip_sets_the_width_widened_and_moves_the_strip(app, panel, windows):
    from docrepo.panel_rules import WIDE_WIDTH_KEY

    panel.dock.set_wide(True)
    panel.dock.set_wanted(True)
    start = panel.width()
    windows.calls.clear()
    panel.size_edge(start, 40 if panel.place_.side == "left" else -40)
    panel.keep_edge()
    kept = db.get_state(app.ctx.conn, WIDE_WIDTH_KEY)
    assert kept and int(kept) == panel.wide_width() > start
    assert calls(windows) == [ABM_QUERYPOS, ABM_SETPOS] and panel.dock.rect().width() == panel.wide_width() == panel.width()


def test_unticked_it_narrows_to_the_rest_strip(app, panel, windows):
    panel.dock.set_wide(True)
    panel.dock.set_wanted(True)
    line(panel, today_dock.WIDE_LINE).trigger()  # unticked
    assert db.get_state(app.ctx.conn, today_dock.WIDE_KEY) == "0"
    assert not panel.hover.pinned and not panel.hover.wide and panel.dock.rect().width() == panel.rest_width() == panel.width()


def test_undocked_with_stay_wide_on_it_widens_and_narrows_as_before(app, panel, windows):
    clock = [0]
    panel.clock = lambda: clock[0]
    panel.dock.set_wide(True)
    panel.dock.set_wanted(True)
    panel.dock.set_wanted(False)
    assert panel.dock.strip is None and not panel.hover.pinned and not panel.hover.wide
    assert db.get_state(app.ctx.conn, today_dock.WIDE_KEY) == "1"  # the tick stays for next time
    panel.hover.open_wide()
    panel.hover.pointer_out(0)
    clock[0] = panel.hover.contract_ms + 1
    assert not panel.hover.tick(clock[0])


def test_a_refusal_of_the_wider_strip_floats_it_unpinned(app, panel, windows):
    panel.dock.set_wanted(True)
    windows.narrower = True  # Windows gives less than asked: a refusal
    line(panel, today_dock.WIDE_LINE).trigger()
    assert panel.dock.strip is None and db.get_state(app.ctx.conn, today_dock.DOCKED_KEY) == "0"
    assert panel.note_label.text() == today_dock.REFUSED and not panel.hover.pinned
    assert db.get_state(app.ctx.conn, today_dock.WIDE_KEY) == "1"  # Stay wide keeps its tick
    assert not line(panel, today_dock.LINE).isChecked()


def test_a_refusal_when_ticked_together_leaves_it_unpinned(app, panel, monkeypatch):
    monkeypatch.setattr(today_dock, "API", StandIn(narrower=True))
    panel.dock.set_wide(True)
    panel.dock.set_wanted(True)
    assert panel.dock.strip is None and not panel.hover.pinned and panel.note_label.text() == today_dock.REFUSED


def test_the_two_resets_move_a_docked_strip(app, panel, windows):
    """Decision 1074: Reset the width at rest moved nothing docked before; now it moves the strip, and so does Reset the
    width widened while it stays wide."""
    panel.dock.set_wanted(True)
    rest = panel.rest_width()
    panel._rest = str(rest + 40)
    panel.keep_rest()
    assert panel.dock.rect().width() == rest + 40
    windows.calls.clear()
    line(panel, "Reset the width at rest").trigger()
    assert calls(windows) == [ABM_QUERYPOS, ABM_SETPOS] and panel.dock.rect().width() == panel.rest_width() == rest
    panel.dock.set_wide(True)
    wide = panel.wide_width()
    panel._wide = str(wide + 40)
    panel.keep_wide()
    assert panel.dock.rect().width() == wide + 40
    windows.calls.clear()
    line(panel, "Reset the width widened").trigger()
    assert calls(windows) == [ABM_QUERYPOS, ABM_SETPOS] and panel.dock.rect().width() == panel.wide_width() == wide


def test_a_refused_move_while_it_stays_wide_lets_it_go(app, panel, windows):
    panel.dock.set_wide(True)
    panel.dock.set_wanted(True)
    assert panel.hover.pinned
    windows.narrower = True
    panel.dock.moved()  # as Windows' ABN_POSCHANGED asks again
    assert panel.dock.strip is None and not panel.hover.pinned and not panel.hover.wide
    assert panel.note_label.text() == today_dock.REFUSED


def test_a_refused_move_after_docking_rounds_its_corners_again(app, panel, windows, monkeypatch):
    """Release 5.241: a refusal left the floating panel square since release 5.178; now its corners round again."""
    squared: list[bool] = []
    monkeypatch.setattr(today_dock.look, "square", lambda window, on: squared.append(on) if window is panel else None)
    panel.dock.set_wide(True)
    panel.dock.set_wanted(True)
    assert squared[-1] is True and panel.hover.pinned
    windows.narrower = True
    panel.dock.moved()  # as Windows' ABN_POSCHANGED asks again
    assert panel.dock.strip is None and squared[-1] is False and not panel.hover.pinned
