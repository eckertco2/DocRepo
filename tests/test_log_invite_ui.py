"""Release 5.345, offscreen: Log progress on a meeting (the design workspace's ``docs/mods/log-invite-plan.md``, decisions 1761 to
1777 and 1779): the invite in front in Outlook, a received one, and one dropped on a task on Today. Stand-ins for Outlook;
every meeting and name here is made up."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import html  # noqa: E402
import sqlite3  # noqa: E402
from datetime import date, datetime  # noqa: E402
from types import SimpleNamespace  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QHelpEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QSystemTrayIcon  # noqa: E402

from docrepo import capacity, db, edits, hotkey, meetings, outlook, progress, prompts, waits  # noqa: E402
from docrepo.app import CaptureApp  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.meeting_log import THE_DAY, Meeting  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.sample import load_sample  # noqa: E402
from docrepo.ui import log_progress, meeting_row, today_panel  # noqa: E402
from docrepo.ui.back_row import OTHER, STAYS  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.drop_target import DropRead, Dropped  # noqa: E402
from meeting_msg import APPOINTMENT, FakeMeeting, build_meeting  # noqa: E402
from msg_builder import FakeEmail, build  # noqa: E402

NOW = datetime(2026, 10, 8, 14, 10)  # a Thursday
RIGGING, SEALS, MIKE = "T000012", "T000008", "P004"
LIFT = Meeting("Lift plan review", datetime(2026, 10, 15, 10, 0), datetime(2026, 10, 15, 11, 0), False, "Control room")
LINE = "Meeting: Lift plan review, Thu 15 Oct 10:00"


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def app(qapp, data_root, fs, monkeypatch):
    conn = db.connect(fs, data_root)
    load_sample(conn)
    settings = Settings(me="P001")
    capacity.rebuild_all(conn, NOW.date(), settings)
    prompts.write_defaults(fs, data_root)
    ctx = AppContext(conn, data_root, fs, settings, now=lambda: NOW)
    monkeypatch.setattr(hotkey, "register", lambda *a: True)
    monkeypatch.setattr(hotkey, "unregister", lambda *a: None)
    monkeypatch.setattr(QSystemTrayIcon, "showMessage", lambda *a, **k: None)
    monkeypatch.setattr(today_panel, "_full_screen_candidates", lambda own: [])
    a = CaptureApp(qapp, ctx)
    a.told, a.notices, a.shown = [], [], []
    logged = a.progress_logged
    monkeypatch.setattr(a, "progress_logged", lambda done, said, trouble: (a.told.append((said, trouble)), logged(done, said, trouble)))
    monkeypatch.setattr(a, "notify", lambda title, text: a.notices.append(text))
    for name in ("send_draft", "show_draft"):  # nothing of a meeting's is sent
        monkeypatch.setattr(outlook, name, lambda *args, name=name, **k: pytest.fail(name))
    monkeypatch.setattr(outlook, "front_draft", lambda *args, **k: None)
    monkeypatch.setattr(outlook, "outlook_window_open", lambda: True)
    monkeypatch.setattr(outlook, "show_invite", lambda invite: a.shown.append(invite) or True)
    monkeypatch.setattr(outlook, "invite_now", lambda invite: (invite.meeting, "open"))
    for task in (RIGGING, SEALS):
        edits.add_to_today(conn, data_root, fs, task, "", NOW)
    yield a
    if a.panel is not None:
        a.panel.close_panel()
        a.panel.deleteLater()
    lp = a.wheels._log_progress
    for w in (a.wheels.window, a.window, a.browse, *([lp, lp.picker, lp.parent_picker] if lp is not None else [])):
        w.hide()
    a.tray.hide()
    qapp.removeNativeEventFilter(a.filter)
    conn.close()


def hotkeyed(app, monkeypatch, meeting: Meeting = LIFT, received: bool = False, task: str | None = RIGGING):
    """The hotkey over a meeting; ``task`` is linked to its subject first, so it opens on it."""
    if task:
        meetings.set_link(app.ctx.conn, meeting.subject or "x", task, NOW)
    invite = outlook.Invite(meeting, SimpleNamespace(), SimpleNamespace(), received=received)
    monkeypatch.setattr(outlook, "front_invite", lambda: invite)
    app.wheels.log_progress()
    w = app.wheels._log_progress
    if w is not None:
        w.hold_until = 0.0
        w.clock = lambda: 1e9
    return w


def enter(w) -> None:
    w.submit()
    QApplication.processEvents()


def stopped(w) -> str:
    """Every problem the window shows."""
    return " ".join(x.text() for x in {**w.form.problems, **w.own_problems}.values() if not x.isHidden())


def updates(app) -> int:
    return sum(1 for c in app.ctx.model().captures.values() if "update" in c.types)


def wait_on(app, task: str = RIGGING):
    return waits.current(Model(app.ctx.conn), task)


def on_today(app, task: str = RIGGING) -> bool:
    return any(a.subject == task for a in Model(app.ctx.conn).today_items())


# ---- the window (decisions 1763 and 1770 to 1775) ----
def test_it_opens_waiting_on_the_meeting_on_its_linked_item(app, monkeypatch):
    w = hotkeyed(app, monkeypatch)
    f = w.form
    assert w.isVisible() and w.task == RIGGING and w.line.text() == LINE and w.line.selectedText() == LINE
    assert f.state_key == progress.WAITING and f.waits_on_meeting() and "Waiting on the meeting" in f.state_box.currentText()
    assert f.who.isHidden() and not f.on_meeting.isHidden() and f.back.isHidden() and not f.meets.isHidden()
    words = w.email_line.text()
    assert "Lift plan review" in words and "Control room" in words and "10:00" in words
    assert w.after.text() == log_progress.INVITE_WORDS and w.enter.text() == "Log" and not w.sends()
    assert list(f.meets.buttons) == [STAYS, *[c.key for c in f.meets.choices], OTHER] and f.meets.key == THE_DAY


def test_enter_logs_waits_links_and_brings_the_invite_back(app, monkeypatch):
    w = hotkeyed(app, monkeypatch)
    enter(w)
    held = wait_on(app)
    assert held.on_meeting and held.follow_up == "2026-10-15" and not on_today(app) and not w.isVisible()
    assert len(app.shown) == 1 and app.told[0][1] is False
    said = app.told[0][0]
    assert "waiting on the meeting" in said and "15 Oct" in said and "The invite is in front in Outlook" in said and "sent" not in said
    assert app.ctx.conn.execute("SELECT count(*) FROM t_mails WHERE task = ?", (RIGGING,)).fetchone()[0] == 0


def test_two_days_before_and_a_number_typed(app, monkeypatch):
    w = hotkeyed(app, monkeypatch)
    row = w.form.meets
    key = next(c.key for c in row.choices if c.day == date(2026, 10, 13))
    row.buttons[key].click()
    assert row.back() == row.remind() == date(2026, 10, 13)
    row.buttons[OTHER].click()
    enter(w)
    assert w.isVisible() and "whole number" in w.form.problems["back"].text() and wait_on(app) is None
    row.other.setText("5")
    row._typed()
    assert "Fri 9 Oct" in row.other_day.text()  # five days before is a Saturday: the workday before it
    enter(w)
    assert wait_on(app).remind == "2026-10-09" and Model(app.ctx.conn).task(RIGGING).reminder == "2026-10-09"


def test_stays_keeps_it_on_today(app, monkeypatch):
    w = hotkeyed(app, monkeypatch)
    w.form.meets.buttons[STAYS].click()
    enter(w)
    assert on_today(app) and wait_on(app).on_meeting and Model(app.ctx.conn).task(RIGGING).reminder == "2026-10-15"


def test_another_state_or_a_person_is_the_ordinary_form(app, monkeypatch):
    w = hotkeyed(app, monkeypatch)
    f = w.form
    f.pick_state(progress.PARKED)
    w.render()
    assert not f.back.isHidden() and f.meets.isHidden() and not f.who.isHidden()
    f.pick_state(progress.WAITING)
    w.render()
    assert f.waits_on_meeting() and not f.meets.isHidden()
    f.pick_state(progress.IN_PROGRESS)
    f.who.setText("Mike")
    f.add_person()
    w.render()
    assert f.people == [MIKE] and not f.waits_on_meeting() and f.meets.isHidden() and "Waiting on a reply" in f.state_box.currentText()


def test_a_monday_meetings_days_and_a_day_off(app, monkeypatch):
    w = hotkeyed(app, monkeypatch, Meeting("Lift plan review", datetime(2026, 10, 19, 9, 0), datetime(2026, 10, 19, 10, 0)))
    days = [c.day for c in w.form.meets.choices]  # T-1 to T-3 all fall on the Friday before
    assert days == [date(2026, 10, 19), date(2026, 10, 16), date(2026, 10, 12)]


def test_one_today_and_one_over(app, monkeypatch):
    w = hotkeyed(app, monkeypatch, Meeting("Lift plan review", datetime(2026, 10, 8, 16, 0), datetime(2026, 10, 8, 17, 0)))
    row = w.form.meets
    assert not row.line.isHidden() and row.line.text() == meeting_row.TODAY_STAYS and row.holder.isHidden()
    enter(w)
    assert on_today(app) and wait_on(app).on_meeting
    w = hotkeyed(app, monkeypatch, Meeting("Lift plan review", datetime(2026, 10, 8, 9, 0), datetime(2026, 10, 8, 10, 0)))
    assert "It's over" in w.email_line.text() and w.form.state_key == progress.IN_PROGRESS and w.form.meets.isHidden()


# ---- Enter reads it again (decision 1764) ----
def test_a_time_changed_stops_and_shows_it(app, monkeypatch):
    w = hotkeyed(app, monkeypatch)
    moved = Meeting("Lift plan review", datetime(2026, 10, 20, 14, 0), datetime(2026, 10, 20, 15, 0), False, "Control room")
    monkeypatch.setattr(outlook, "invite_now", lambda invite: (moved, "open"))
    before = updates(app)
    enter(w)
    assert w.isVisible() and updates(app) == before and wait_on(app) is None and "press Enter again" in stopped(w)
    assert "14:00" in w.email_line.text() and w.line.text() == "Meeting: Lift plan review, Tue 20 Oct 14:00"
    enter(w)
    assert wait_on(app) is None  # an Enter in the same moment does nothing
    w.hold_until = 0.0
    enter(w)
    assert wait_on(app).follow_up == "2026-10-20" and updates(app) == before + 1


def test_a_line_of_the_owners_stays_when_the_time_changes(app, monkeypatch):
    w = hotkeyed(app, monkeypatch)
    w.line.setText("Booked the lift review")
    monkeypatch.setattr(outlook, "invite_now", lambda invite: (Meeting("Lift review", LIFT.start, LIFT.end), "open"))
    enter(w)
    assert w.line.text() == "Booked the lift review" and wait_on(app) is None


@pytest.mark.parametrize("how", ["gone", "unread"])
def test_closed_or_unreadable_logs_what_was_shown_and_says_so(app, monkeypatch, how):
    w = hotkeyed(app, monkeypatch)
    monkeypatch.setattr(outlook, "invite_now", lambda invite: (None, how))
    enter(w)
    assert wait_on(app).meeting_at == "2026-10-15 10:00" and app.shown == [] and "what the window showed is logged" in app.told[0][0]
    assert "sent" not in app.told[0][0]


def test_cancelled_since_logs_nothing_and_says_so(app, monkeypatch):
    w = hotkeyed(app, monkeypatch)
    before = updates(app)
    monkeypatch.setattr(outlook, "invite_now", lambda invite: (None, "cancelled"))
    enter(w)
    w.hold_until = 0.0
    enter(w)
    assert w.isVisible() and "cancelled" in stopped(w) and updates(app) == before and wait_on(app) is None and not app.told


def test_a_meeting_that_ends_while_the_window_is_open_shows_the_ordinary_form(app, monkeypatch):
    w = hotkeyed(app, monkeypatch, Meeting("Lift plan review", datetime(2026, 10, 8, 14, 0), datetime(2026, 10, 8, 14, 30)))
    f = w.form
    assert f.waits_on_meeting() and f.who.isHidden()
    monkeypatch.setattr(app.ctx, "now", lambda: datetime(2026, 10, 8, 14, 31))
    before = updates(app)
    enter(w)
    assert w.isVisible() and updates(app) == before and "has ended" in stopped(w)
    assert not f.who.isHidden() and f.on_meeting.isHidden() and f.meets.isHidden() and f.state_key == progress.IN_PROGRESS
    w.hold_until = 0.0
    enter(w)
    assert updates(app) == before + 1 and wait_on(app) is None


def test_an_enter_in_the_first_moment_does_nothing(app, monkeypatch):
    w = hotkeyed(app, monkeypatch)
    w.hold_until, w.clock = 5.0, lambda: 4.0
    enter(w)
    assert w.isVisible() and wait_on(app) is None


# ---- a received one (decision 1779) ----
def test_a_received_one_only_logs_and_brings_nothing_forward(app, monkeypatch):
    w = hotkeyed(app, monkeypatch, received=True)
    assert w.after.text() == log_progress.RECEIVED_WORDS
    enter(w)
    assert wait_on(app).on_meeting and app.shown == [] and "in front in Outlook" not in app.told[0][0]


def test_a_received_one_with_no_time_keeps_the_ordinary_form(app, monkeypatch):
    w = hotkeyed(app, monkeypatch, Meeting("Lift plan review"), received=True)
    assert "Drop it on its item in Today instead" in w.email_line.text() and w.form.state_key == progress.IN_PROGRESS
    enter(w)
    assert wait_on(app) is None and len(app.told) == 1


def test_one_that_cant_be_logged_says_why_and_opens_nothing(app, monkeypatch):
    def refuse():
        raise outlook.NotToLog(outlook.NOBODY_INVITED, "finding the meeting", "nobody invited")

    monkeypatch.setattr(outlook, "front_invite", refuse)
    app.wheels.log_progress()
    lp = app.wheels._log_progress
    assert app.notices == [outlook.NOBODY_INVITED] and (lp is None or not lp.isVisible())


def test_a_draft_is_looked_for_first(app, monkeypatch):
    draft = outlook.FrontDraft(SimpleNamespace(), False, "Crane quote", "", "", "", None)
    monkeypatch.setattr(outlook, "front_draft", lambda *a, **k: draft)
    monkeypatch.setattr(outlook, "front_invite", lambda: pytest.fail("an invite was looked for"))
    app.wheels.log_progress()
    w = app.wheels._log_progress
    assert w.meeting is None and w.draft is draft and "Crane quote" in w.email_line.text()


# ---- its link (decision 1777) ----
def test_a_link_to_a_person_is_said_before_enter_and_kept(app, monkeypatch):
    meetings.set_link(app.ctx.conn, "Lift plan review", MIKE, NOW)
    w = hotkeyed(app, monkeypatch, task=None)
    w._task_picked(RIGGING)
    assert "stays linked to" in w.email_line.text() and "Mike" in w.email_line.text()
    enter(w)
    assert meetings.links(app.ctx.conn)["lift plan review"].target == MIKE and "stays linked to" in app.told[0][0]


# ---- + Make (decision 1776) ----
def test_make_is_the_pickers_last_row_for_a_meeting_only(app, monkeypatch):
    w = hotkeyed(app, monkeypatch)
    rows = w.picker.list_rows("")
    assert rows[-1].label == "+ Make “Lift plan review”" and w.picker.list_rows("zzz new thing")[-1].label == "+ Make “zzz new thing”"
    w.close()
    app.wheels.log_progress(RIGGING, with_email=False)
    assert not any(r.label.startswith("+ Make") for r in w.picker.list_rows("zzz new thing"))


def test_make_keeps_the_task_and_the_rest_together(app, monkeypatch):
    w = hotkeyed(app, monkeypatch)
    w.picker._chosen(w.picker.list_rows("")[-1])
    assert w.make_row.on and w.task is None and w.make_row.title.text() == "Lift plan review" and w.make_row.under.text() == "at the top level"
    w.make_row.title.setText("Lift plan")
    w._parent_picked(RIGGING)
    assert w.make_row.under.text().startswith("under ")
    before = set(app.ctx.model().tasks)
    enter(w)
    [made] = set(app.ctx.model().tasks) - before
    m = app.ctx.model()
    assert m.task(made).title == "Lift plan" and m.parents_of(made) == [RIGGING] and wait_on(app, made).on_meeting
    assert app.told[0][0].startswith("Made Lift plan and logged on it") and not w.make_row.on


def test_a_name_missing_and_a_failure_after_the_update(app, monkeypatch):
    w = hotkeyed(app, monkeypatch, task=None)
    w._make_picked("")
    enter(w)
    assert w.isVisible() and "Name the task" in stopped(w)
    w.make_row.title.setText("Lift plan")
    before = len(app.ctx.model().tasks)
    real = waits.start
    monkeypatch.setattr(waits, "start", lambda *a, **k: (_ for _ in ()).throw(sqlite3.OperationalError("busy")))
    enter(w)
    assert w.isVisible() and not w.make_row.on and Model(app.ctx.conn).task(w.task).title == "Lift plan" and w.kept
    monkeypatch.setattr(waits, "start", real)
    made = w.task
    enter(w)
    assert len(app.ctx.model().tasks) == before + 1 and wait_on(app, made).on_meeting


# ---- one window (decision 1765) ----
def test_what_comes_while_its_in_use_waits(app, monkeypatch):
    w = hotkeyed(app, monkeypatch)
    w.line.setText("My own words")
    other = Meeting("Crane booking", LIFT.start, LIFT.end)
    hotkeyed(app, monkeypatch, other, task=None)
    assert w.line.text() == "My own words" and w.meeting == LIFT and "Crane booking" in stopped(w)


def test_an_untouched_one_gives_way(app, monkeypatch):
    w = hotkeyed(app, monkeypatch)
    hotkeyed(app, monkeypatch, Meeting("Crane booking", LIFT.start, LIFT.end), task=None)
    assert w.meeting.subject == "Crane booking"
    w.close()
    app.wheels.log_progress(SEALS, with_email=False)
    assert w.meeting is None and w.form.meeting is None and not w.form.back.isHidden() and w.form.meets.isHidden()


# ---- a drop (decisions 1766 to 1768) ----
def dropped(app, *datas, task: str = RIGGING) -> None:
    app.browse.drop_on_task(task, "outlook", [], DropRead(items=[Dropped("Lift plan review.msg", x, email=True) for x in datas], outlook=True))
    QApplication.processEvents()


@pytest.mark.parametrize("kind", [None, APPOINTMENT], ids=["request", "calendar"])
def test_a_meeting_dropped_opens_on_the_item_and_keeps_the_msg(app, monkeypatch, kind):
    monkeypatch.setattr(outlook, "front_invite", lambda: pytest.fail("Outlook was asked"))
    data = build_meeting(FakeMeeting(message_class=kind) if kind else FakeMeeting())
    dropped(app, data, task=SEALS)
    w = app.wheels._log_progress
    assert w.isVisible() and w.task == SEALS and w.form.waits_on_meeting() and w.invite is None and not app.window.isVisible()
    assert "Nothing is sent" in w.after.text() and "Priya" not in w.email_line.text()
    w.hold_until = 0.0
    enter(w)
    assert wait_on(app, SEALS).on_meeting and app.told and app.shown == []
    capture = Model(app.ctx.conn).captures[wait_on(app, SEALS).capture]
    assert app.ctx.conn.execute("SELECT count(*) FROM capture_emails WHERE capture = ?", (capture.id,)).fetchone()[0] == 0
    [kept] = [p for p in app.ctx.data_root.rglob("*Lift plan review.msg") if SEALS in str(p)]  # a saved file, not an email
    assert kept.read_bytes() == data and not capture.emails


def test_an_answer_a_cancellation_and_several_file_as_before(app):
    one = build_meeting(FakeMeeting())
    for datas in ((build_meeting(FakeMeeting(message_class="IPM.Schedule.Meeting.Resp.Pos")),),
                  (build_meeting(FakeMeeting(message_class="IPM.Schedule.Meeting.Canceled")),), (one, one)):
        dropped(app, *datas)
        lp = app.wheels._log_progress
        assert (lp is None or not lp.isVisible()) and app.window.isVisible()
        app.window.hide()


def test_an_email_dropped_is_no_meeting(app):
    dropped(app, build(FakeEmail(subject="Crane quote", message_class="IPM.Note", flags=0x01)))
    lp = app.wheels._log_progress
    assert lp is None or lp.meeting is None


# ---- a subject is only words (release 5.345) ----
MARKUP = '<img src="file://server/share/x.png">'


def test_a_subject_with_markup_is_words_in_every_tooltip_and_line(app, monkeypatch):
    from docrepo import task_tile
    from docrepo.ui import task_tile as tile_ui
    from docrepo.ui.status_block import StatusBlock, StatusFacts

    w = hotkeyed(app, monkeypatch, Meeting(MARKUP, LIFT.start, LIFT.end, False, MARKUP))
    assert "<img" not in w.email_line.text()
    hotkeyed(app, monkeypatch, LIFT)  # an untouched one gives way
    hotkeyed(app, monkeypatch, Meeting(MARKUP, LIFT.start, LIFT.end))
    w.line.setText("My own words")
    hotkeyed(app, monkeypatch, Meeting(MARKUP + "2", LIFT.start, LIFT.end), task=None)
    assert MARKUP in stopped(w)
    assert all(x.textFormat() == Qt.TextFormat.PlainText for x in {**w.form.problems, **w.own_problems}.values())
    w.hold_until = 0.0
    enter(w)
    m = app.ctx.model()
    held = wait_on(app)
    assert held.meeting == MARKUP and MARKUP in waits.tip(m, held, NOW.date())

    parts = app.browse.pages().task_parts(RIGGING, app.browse.state)
    block = StatusBlock("")
    block.show_facts(StatusFacts.of_parts(parts, log_open=False))
    assert MARKUP.replace("<", "&lt;").split('"')[0] in block.wait.toolTip() and "<img" not in block.wait.toolTip()
    assert "<img src=\"file" not in html.unescape(app.browse.pages().status_block(m.task(RIGGING)).split('title="')[-1].split('"')[0])

    tile = task_tile.tile(m, RIGGING, NOW.date(), task_tile.marks(m, NOW.date()), flat=True)
    assert any(MARKUP in mk.tip for mk in tile.marks if mk is not None)
    widget = tile_ui.TileWidget(tile)
    widget.resize(500, 30)
    widget.grab()
    said = []
    monkeypatch.setattr(tile_ui.QToolTip, "showText", lambda at, text, *_a: said.append(text))
    for box, _tip in widget._hits:
        widget.event(QHelpEvent(QEvent.Type.ToolTip, box.center(), box.center()))
    assert any("&lt;img" in x for x in said) and not any("<img" in x for x in [*said, widget.toolTip()])
    for x in (widget, block):
        x.deleteLater()
