"""Release 5.304 (background work, decision 1486): the minute's tick reads nothing it doesn't need, the idle measure counts
the whole computer, the daily work from the tick waits for idle time, and a reminder put on Today doesn't draw a hidden
browse window."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication, QSystemTrayIcon  # noqa: E402

from docrepo import app as app_module  # noqa: E402
from docrepo import capacity, db, hotkey, intake, outlook, prompts, selection  # noqa: E402
from docrepo import model as model_module  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.sample import load_sample  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402

NOW = datetime(2026, 10, 8, 14, 10)


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def ctx(qapp, data_root, fs):
    conn = db.connect(fs, data_root)
    load_sample(conn)
    settings = Settings(me="P001")
    capacity.rebuild_all(conn, NOW.date(), settings)
    prompts.write_defaults(fs, data_root)
    context = AppContext(conn, data_root, fs, settings, notify=lambda t, m: None, now=lambda: NOW)
    yield context
    conn.close()


@pytest.fixture
def capture_app(qapp, ctx, monkeypatch):
    monkeypatch.setattr(hotkey, "register", lambda *a: True)
    monkeypatch.setattr(hotkey, "unregister", lambda *a: None)
    monkeypatch.setattr(QSystemTrayIcon, "showMessage", lambda *a, **k: None)
    monkeypatch.setattr(selection, "foreground", lambda: 0)
    monkeypatch.setattr(selection, "bring_forward", lambda hwnd: None)
    monkeypatch.setattr(outlook, "outlook_window_open", lambda: False)
    app = app_module.CaptureApp(qapp, ctx)
    clock, system, last = app.idle.clock, app.idle.system, app.idle.last  # the application's one measure is shared
    yield app
    app.idle.clock, app.idle.system, app.idle.last = clock, system, last
    app.timer.stop()
    app.intake_timer.stop()
    app.quit()


@pytest.fixture
def model_reads(monkeypatch):
    """How many times a Model is built."""
    reads = [0]
    real = model_module.Model.__init__

    def counted(self, *a, **k):
        reads[0] += 1
        real(self, *a, **k)

    monkeypatch.setattr(model_module.Model, "__init__", counted)
    return reads


# ---- the idle measure ----
def test_the_idle_measure_is_the_smaller_of_docrepos_and_the_computers():
    now = [100.0]
    anywhere: list[float | None] = [50.0]
    watch = app_module.IdleWatch(clock=lambda: now[0], system=lambda: anywhere[0])
    now[0] = 130.0  # 30 seconds since DocRepo started, the clock's own last
    assert watch.idle_for() == 30.0  # Windows says 50: DocRepo's own is the smaller
    anywhere[0] = 4.0  # typing in another program
    assert watch.idle_for() == 4.0
    anywhere[0] = None  # Windows can't say: DocRepo's own alone
    assert watch.idle_for() == 30.0
    watch.pressed()
    assert watch.idle_for() == 0.0


def test_a_reader_that_fails_leaves_docrepos_own_measure():
    def broken():
        raise OSError("no")

    now = [10.0]
    watch = app_module.IdleWatch(clock=lambda: now[0], system=broken)
    now[0] = 25.0
    assert watch.idle_for() == 15.0


def test_with_no_reader_it_is_what_it_was():
    now = [0.0]
    watch = app_module.IdleWatch(clock=lambda: now[0])
    now[0] = 12.5
    assert watch.idle_for() == 12.5


def test_the_application_s_measure_reads_windows_through_system_idle(qapp, monkeypatch):
    from docrepo import system_idle

    monkeypatch.setattr(app_module, "_IDLE", None)
    monkeypatch.setattr(system_idle, "seconds", lambda: 1.5)
    watch = app_module.IdleWatch.of(qapp)
    try:
        assert watch.idle_for() <= 1.5
    finally:
        qapp.removeEventFilter(watch)


def test_the_intake_waits_for_the_whole_computer(qapp, capture_app, monkeypatch):
    seen: list[float] = []
    monkeypatch.setattr(capture_app.intake, "when_idle", lambda idle: seen.append(idle) or 0)
    capture_app.idle.system = lambda: 2.0  # typing in Word two seconds ago
    now = [1000.0]
    capture_app.idle.clock = lambda: now[0]
    capture_app.idle.last = 0.0  # nothing pressed in DocRepo for ages
    capture_app.intake.due = True
    capture_app.intake_slice()
    assert seen == [2.0] and seen[0] < intake.IDLE_SECONDS


# ---- the minute's tick ----
def test_a_minute_with_nothing_due_builds_no_model(capture_app, ctx, model_reads):
    assert capture_app.daily() is True
    assert capture_app.show_reminders() == 2  # the sample's two reminders that have come
    capture_app.reminders_to_today()
    ctx.model()
    capture_app.idle.pressed()
    model_reads[0] = 0
    assert capture_app.show_reminders() == 0
    capture_app.tick()
    assert model_reads[0] == 0


def test_a_reminder_that_is_due_is_still_shown_once(capture_app, ctx):
    assert capture_app.show_reminders() == 2
    assert capture_app.show_reminders() == 0


def test_a_reminder_on_a_closed_task_is_not_due(capture_app, ctx, model_reads):
    ctx.conn.execute("UPDATE tasks SET state = 'Parked' WHERE reminder IS NOT NULL")
    ctx.conn.commit()
    model_reads[0] = 0
    assert capture_app.show_reminders() == 0
    assert model_reads[0] == 0


# ---- the daily work waits for idle time ----
def test_the_daily_work_from_the_tick_waits_for_ten_idle_seconds(capture_app, ctx):
    now = [1000.0]
    capture_app.idle.clock = lambda: now[0]
    capture_app.idle.last = now[0]  # just typed
    capture_app.tick()
    assert db.get_state(ctx.conn, "daily") != NOW.date().isoformat()
    assert capture_app.daily_due_since == 1000.0  # the wait's start, in memory
    now[0] += 11  # nothing typed for 11 seconds
    capture_app.tick()
    assert db.get_state(ctx.conn, "daily") == NOW.date().isoformat()
    assert capture_app.daily_due_since is None


def test_the_daily_work_waits_at_most_ten_minutes(capture_app, ctx):
    now = [1000.0]
    capture_app.idle.clock = lambda: now[0]
    for _ in range(9):  # a key every minute: never idle
        capture_app.idle.pressed()
        capture_app.tick()
        now[0] += 60
        assert db.get_state(ctx.conn, "daily") != NOW.date().isoformat()
    capture_app.idle.pressed()
    now[0] += 60  # ten minutes since the first tick found it due
    capture_app.idle.pressed()
    capture_app.tick()
    assert db.get_state(ctx.conn, "daily") == NOW.date().isoformat()


def test_the_wait_is_not_kept_across_days_or_on_disk(capture_app, ctx):
    now = [1000.0]
    capture_app.idle.clock = lambda: now[0]
    capture_app.idle.pressed()
    capture_app.tick()
    assert capture_app.daily_due_since is not None
    assert not any("daily_due" in r[0] for r in ctx.conn.execute("SELECT key FROM app_state"))
    assert capture_app.daily() is True  # the start-up call and a direct call run it all the same
    assert capture_app.daily() is False


# ---- reminders on Today don't draw a hidden browse window ----
def test_a_reminder_put_on_today_leaves_a_hidden_browse_window_for_later(capture_app, ctx, monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(capture_app.browse, "refresh", lambda *a, **k: calls.append("refresh"))
    monkeypatch.setattr(capture_app.browse, "redraw_work", lambda: calls.append("work"))
    monkeypatch.setattr(ctx, "today_changed", lambda: calls.append("panel"))
    capture_app.browse.hide()
    capture_app.browse.dirty = False
    used = capture_app.reminders_to_today()
    assert used
    assert "refresh" not in calls  # the hidden window isn't drawn
    assert capture_app.browse.dirty is True  # it will be, when it's shown
    assert "work" in calls and "panel" in calls  # the work windows and the Today panel are drawn again


def test_a_reminder_put_on_today_refreshes_a_showing_browse_window(capture_app, ctx, monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(capture_app.browse, "refresh", lambda *a, **k: calls.append("refresh"))
    monkeypatch.setattr(capture_app.browse, "isVisible", lambda: True)
    assert capture_app.reminders_to_today()
    assert calls == ["refresh"]
