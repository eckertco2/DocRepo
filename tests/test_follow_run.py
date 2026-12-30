"""The sweep, offscreen (release 5.274, release A of the design workspace's ``docs/mods/memos-2026-12-16-plan.md`` section
3, decisions 1348 and 1349): a sweep files the followers a step at a time and the toast says so, with Undo; none while
DocRepo is in use, while Settings shows or with nothing changed; nothing pops up while the browse window is hidden; a sweep
stops when the owner is back and the next tick takes up the rest; the emails marked in Outlook with the setting on and its
window open, never otherwise; and the app's minute tick runs it. Every email, name and ID here is made up."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime  # noqa: E402
from types import SimpleNamespace  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication, QSystemTrayIcon  # noqa: E402

from docrepo import follow, hotkey, outlook, selection  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.follow_run import FollowRun  # noqa: E402
from test_follow import mail  # noqa: E402
from unfiled_emails import G1, RIGGING, capture, make  # noqa: E402

NOW = datetime(2026, 10, 8, 7, 45)
LATER = datetime(2026, 10, 8, 7, 46)


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def world(qapp, sample_root):
    conn, root, fs = sample_root
    made = make(sample_root)
    clock = [NOW]  # the sweeps' time, moved on between sweeps: each sweep's rows are its Undo's
    ctx = AppContext(conn, root, fs, Settings(me="P001"), notify=lambda t, m: None, now=lambda: clock[0])
    window = CaptureWindow(ctx)
    browse = BrowseWindow(ctx, window)
    browse.show_browse("unfiled")
    idle = [60.0]
    run = FollowRun(browse, lambda work: work(), lambda: idle.pop(0) if len(idle) > 1 else idle[0])
    yield SimpleNamespace(conn=conn, root=root, fs=fs, made=made, ctx=ctx, browse=browse, idle=idle, run=run, clock=clock)
    browse.meetings_timer.stop()
    window._draft_timer.stop()
    window.hide()
    window.deleteLater()
    browse.hide()
    browse.deleteLater()


def filed_to(w, capture_id: str) -> str | None:
    return Model(w.conn).captures[capture_id].filed_to


def test_a_sweep_files_them_and_the_toast_says_so_with_undo(world):
    assert world.run.tick()
    assert filed_to(world, world.made.crane) == RIGGING and not world.run.running
    toast = world.browse.toast
    assert toast.label.text() == "1 email followed its conversation onto its task." and toast.offers_undo()
    toast.undo.click()
    assert filed_to(world, world.made.crane) is None
    assert toast.label.text() == "Undid 1: it is in the Unfiled view again, and won't follow its conversation again."
    assert not world.run.tick()  # the Undo changed the filings, but an email undone isn't followed again


def test_none_while_in_use_on_settings_or_with_nothing_changed(world, monkeypatch):
    world.idle[:] = [3.0]
    assert not world.run.tick() and filed_to(world, world.made.crane) is None  # a key pressed 3 seconds ago
    world.idle[:] = [60.0]
    world.browse.show_browse("settings")
    assert not world.run.tick() and filed_to(world, world.made.crane) is None
    world.browse.show_browse("unfiled")
    assert world.run.tick() and filed_to(world, world.made.crane) == RIGGING
    assert not world.run.tick()  # its own filing changed the stamp: worked out again, and nothing more to file
    monkeypatch.setattr(follow, "followers", lambda m, conn: pytest.fail("worked out with nothing changed"))
    assert not world.run.tick()


def test_nothing_pops_up_while_the_browse_window_is_hidden(world):
    world.browse.hide()
    world.browse.toast.dismiss()
    world.browse.dirty = False
    assert world.run.tick()
    assert filed_to(world, world.made.crane) == RIGGING and world.browse.toast.isHidden() and world.browse.dirty


def test_a_sweep_stops_when_the_owner_is_back_and_the_next_tick_takes_up_the_rest(world, sample_root):
    lift = capture(sample_root, mail("RE: Crane booking", G1, "<c3@example.com>", datetime(2026, 10, 7, 11, 0), replies=2))
    world.idle[:] = [60.0, 60.0, 0.5, 60.0]  # the tick, the first step, then a key pressed before the second
    assert world.run.tick()
    assert filed_to(world, world.made.crane) == RIGGING and filed_to(world, lift) is None
    assert world.browse.toast.label.text() == "1 email followed its conversation onto its task." and world.run.last is None
    world.clock[0] = LATER  # the next minute's tick
    assert world.run.tick() and filed_to(world, lift) == RIGGING
    assert len({r[0] for r in world.conn.execute("SELECT at FROM follows")}) == 2  # two sweeps, each with its own Undo


def test_marked_in_outlook_only_with_the_setting_on_and_its_window_open(world, sample_root, monkeypatch):
    marked: list = []
    monkeypatch.setattr(outlook, "mark_filed", lambda filed, model, colour="None": (marked.append(list(filed)), (len(filed), []))[1])
    monkeypatch.setattr(outlook, "outlook_window_open", lambda: False)
    world.ctx.settings.outlook_categories = True
    assert world.run.tick() and marked == []  # Outlook's window closed: never started
    lift = capture(sample_root, mail("RE: Crane booking", G1, "<c3@example.com>", datetime(2026, 10, 7, 11, 0), replies=2))
    monkeypatch.setattr(outlook, "outlook_window_open", lambda: True)
    assert world.run.tick() and filed_to(world, lift) == RIGGING
    assert [[(e.subject, task) for e, task in batch] for batch in marked] == [[("RE: Crane booking", RIGGING)]]
    world.ctx.settings.outlook_categories = False
    marked.clear()
    capture(sample_root, mail("RE: Crane booking", G1, "<c4@example.com>", datetime(2026, 10, 7, 12, 0), replies=3))
    assert world.run.tick() and marked == []  # the setting off


def test_the_app_s_minute_tick_runs_a_sweep(qapp, world, monkeypatch):
    from docrepo.app import CaptureApp

    monkeypatch.setattr(hotkey, "register", lambda *a: True)
    monkeypatch.setattr(hotkey, "unregister", lambda *a: None)
    monkeypatch.setattr(QSystemTrayIcon, "showMessage", lambda *a, **k: None)
    monkeypatch.setattr(selection, "foreground", lambda: 0)  # never the real desktop's windows
    monkeypatch.setattr(selection, "bring_forward", lambda hwnd: None)
    monkeypatch.setattr(outlook, "outlook_window_open", lambda: False)
    app = CaptureApp(qapp, world.ctx)
    for name in ("daily", "show_reminders", "reminders_to_today", "due_to_today", "tick_replies", "tick_sort", "tick_intake"):
        monkeypatch.setattr(app, name, lambda: None)  # the minute's other work, which isn't this test's
    monkeypatch.setattr(app.sent, "tick", lambda: None)
    clock = app.idle.clock
    try:
        assert isinstance(app.follow, FollowRun)
        now = [500.0]
        app.idle.clock = lambda: now[0]
        app.idle.pressed()
        app.tick()
        QApplication.processEvents()
        assert filed_to(world, world.made.crane) is None  # just typed: no sweep
        now[0] += 11
        app.tick()
        for _ in range(50):  # the steps, each after the events waiting
            QApplication.processEvents()
            if not app.follow.running:
                break
        assert filed_to(world, world.made.crane) == RIGGING and not app.follow.running
    finally:  # the app's minute timer would go on ticking into later tests
        app.timer.stop()
        app.intake_timer.stop()
        app.idle.clock = clock
        for window in (app.wheels.window, app.window, app.browse, app.tray):
            window.hide()
        qapp.removeNativeEventFilter(app.filter)
