"""The email intake's Settings rows and the app's part (release 5.265, the design workspace's ``docs/mods/email-intake-plan.md``,
decisions 1197 and 1229): the switch, the folders, the look back and the line; the idle measure; the slices' timer.
Driven offscreen over the sample data with a made-up mailbox."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import json  # noqa: E402
from datetime import datetime, timedelta  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QSystemTrayIcon  # noqa: E402

from docrepo import hotkey, intake, outlook, selection  # noqa: E402
from docrepo.app import CaptureApp, IdleWatch  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.settings_view import SettingsProblem, SettingsView, update_settings  # noqa: E402
from docrepo.ui.tree_view import HTML_ROLE  # noqa: E402
from intake_fakes import FolderItem, MailApp, MailFolder  # noqa: E402
from msg_builder import FakeEmail, FakeRecipient, build  # noqa: E402

NOW = datetime(2026, 12, 10, 12, 0)


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def ctx(qapp, sample_root):
    conn, root, fs = sample_root
    settings = Settings(me="P001")
    settings.save(fs, root)
    told: list[list[str]] = []
    c = AppContext(conn, root, fs, settings, now=lambda: NOW, settings_changed=told.append, notify=lambda t, m: None)
    c.told = told
    return c


# ---- Settings (decision 1197) ----
def test_the_outlook_card_holds_the_switch_the_folders_the_look_back_and_the_line(ctx):
    view = SettingsView(ctx, lambda text: None, lambda title, text: True)
    view.load()
    assert not view.intake_on.isChecked() and view.intake_folders.lines() == [] and view.intake_days.value() == 90
    assert view.intake_days.minimum() == 1 and view.intake_days.maximum() == 365
    assert view.intake_status.text().startswith("<b>Email intake:</b> Off.")
    assert view.save() == []  # nothing changed, so nothing is written
    view.intake_on.setChecked(True)
    view.intake_folders.box.setPlainText(" Inbox / Vendors \n\ninbox\\vendors\nProjects\\Alpha")
    view.intake_days.setValue(7)
    assert set(view.save()) == {"email_intake", "intake_folders", "intake_days"}
    s = ctx.settings
    assert (s.email_intake, s.intake_folders, s.intake_days) == (True, ["Inbox\\Vendors", "Projects\\Alpha"], 7)
    assert view.intake_folders.lines() == ["Inbox\\Vendors", "Projects\\Alpha"]  # shown as kept
    assert set(ctx.told[-1]) == {"email_intake", "intake_folders", "intake_days"}
    data = json.loads((ctx.data_root / "Config" / "settings.json").read_text(encoding="utf-8"))
    assert (data["email_intake"], data["intake_folders"], data["intake_days"]) == (True, ["Inbox\\Vendors", "Projects\\Alpha"], 7)
    assert "Today: 0 pulled" in view.intake_status.text()
    assert "Filed by themselves: 0 today" in view.intake_status.text()  # release 5.331
    view.intake_folders.restore.click()
    assert view.intake_folders.lines() == []
    with pytest.raises(SettingsProblem, match="1 to 365 days"):
        update_settings(ctx, {"hotkey": ctx.settings.hotkey, "workdays": ctx.settings.workdays, "intake_days": 0})


def test_what_to_pull_is_picked_and_kept(ctx):
    """Release 5.331 (decision 1624)."""
    view = SettingsView(ctx, lambda text: None, lambda title, text: True)
    view.load()
    assert [view.intake_pulls.itemText(i) for i in range(view.intake_pulls.count())] == ["Every email", "Only conversations already on a task"]
    assert view.intake_pulls.currentData() == "every"
    view.intake_pulls.setCurrentIndex(1)
    assert view.save() == ["intake_pulls"] and ctx.settings.intake_pulls == "known" and view.intake_pulls.currentData() == "known"
    with pytest.raises(SettingsProblem, match="every email, or only"):
        update_settings(ctx, {"hotkey": ctx.settings.hotkey, "workdays": ctx.settings.workdays, "intake_pulls": "some"})


# ---- the idle measure (decision 1229) ----
def test_a_key_or_a_click_in_docrepo_resets_the_idle_measure_and_nothing_else_does(qapp):
    now = [100.0]
    idle = IdleWatch(clock=lambda: now[0])
    now[0] = 130.0
    assert idle.idle_for() == 30.0
    assert idle.eventFilter(None, QEvent(QEvent.Type.Paint)) is False and idle.idle_for() == 30.0
    assert idle.eventFilter(None, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_A, Qt.KeyboardModifier.NoModifier, "a")) is False
    assert idle.idle_for() == 0.0  # and the key goes on to its window
    now[0] = 135.0
    idle.pressed()  # a hotkey
    assert idle.idle_for() == 0.0


# ---- the app's part: the tick, the timer, the slices (decisions 1228 and 1229) ----
def msg(n: int) -> bytes:
    return build(FakeEmail(subject=f"Crane booking {n}", sender="Ann Example", sender_smtp="ann@example.com",
                           recipients=[FakeRecipient()], message_id=f"<{n}@example.com>"))


def test_the_app_ticks_the_intake_and_slices_only_once_the_owner_is_idle(qapp, ctx, monkeypatch):
    monkeypatch.setattr(hotkey, "register", lambda *a: True)
    monkeypatch.setattr(hotkey, "unregister", lambda *a: None)
    monkeypatch.setattr(QSystemTrayIcon, "showMessage", lambda *a, **k: None)
    monkeypatch.setattr(selection, "foreground", lambda: 0)  # never the real desktop's windows
    monkeypatch.setattr(selection, "bring_forward", lambda hwnd: None)
    box = MailApp(MailFolder("Inbox", [FolderItem(NOW - timedelta(hours=1), entry="E1", data=msg(1))]),
                  MailFolder("Sent Items", [], time_field="SentOn"))
    monkeypatch.setattr(outlook, "connect", lambda quiet=False: (box, "fake"))
    monkeypatch.setattr(outlook, "outlook_window_open", lambda: True)
    monkeypatch.setattr(outlook, "restrict_stamp", lambda when: when.strftime("%Y-%m-%d %H:%M"))
    ctx.settings.email_intake = True
    app = CaptureApp(qapp, ctx)
    clock = app.idle.clock  # the application's one idle measure: its clock put back after
    # The slice's 300 ms budget is timed by a clock that stands still here: in a full round, with a dozen parts going, a real
    # one could run out before the one email was started (release 5.337). The budget has its own tests, in test_intake.py.
    app.intake.clock = lambda: 0.0
    try:
        assert ctx.intake_report is not None and ctx.intake_report()[0].startswith("The switch: on")
        assert IdleWatch.of(qapp) is app.idle  # one for the application
        now = [500.0]
        app.idle.clock = lambda: now[0]
        app.idle.pressed()
        app.tick_intake()
        assert app.intake.due and app.intake_timer.isActive() and app.intake_timer.interval() == 2000
        app.intake_slice()  # just typed: nothing
        assert box.drafts == [] and app.intake.due
        now[0] += intake.IDLE_SECONDS
        app.intake_slice()
        assert not app.intake.due and not app.intake_timer.isActive()  # all done: the timer stops
        assert ctx.conn.execute("SELECT count(*) FROM intake_emails WHERE capture IS NOT NULL").fetchone()[0] == 1
        assert app.intake.saved == [] and app.browse.dirty  # the browse window to be drawn again
        made = ctx.conn.execute("SELECT capture FROM intake_emails").fetchone()[0]
        app.browse.set_view("unfiled")
        lines = {app.browse.tree.topLevelItem(i).data(0, Qt.ItemDataRole.UserRole): app.browse.tree.topLevelItem(i).data(0, HTML_ROLE)
                 for i in range(app.browse.tree.topLevelItemCount())}
        assert "From email intake" in lines[("capture", made)]  # decision 1198
        assert not any("From email intake" in (html or "") for key, html in lines.items() if key != ("capture", made))
        app.intake.due = False
        ctx.settings.intake_pulls = "known"
        app.settings_changed(["intake_pulls"])  # release 5.331: a sweep at once
        assert app.intake.due and app.intake_timer.isActive()
        ctx.settings.email_intake = False
        app.settings_changed(["email_intake"])
        assert not app.intake_timer.isActive() and app.intake.app is None  # off: Outlook let go at once
    finally:  # the app's minute timer would go on ticking into later tests
        app.timer.stop()
        app.intake_timer.stop()
        app.idle.clock = clock
        for window in (app.wheels.window, app.window, app.browse, app.tray):
            window.hide()
        qapp.removeNativeEventFilter(app.filter)
