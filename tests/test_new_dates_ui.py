"""New dates…, the line about the first day's overdue tasks, a Today row's key date, and the forms' word about a reminder
later than the date (release 5.335, the design workspace's ``docs/mods/work-and-places-plan.md``, decisions 1640 to 1647
and 1652). Driven offscreen over the sample data; every name here is made up."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from dataclasses import replace  # noqa: E402
from datetime import datetime  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QFontMetrics  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QSystemTrayIcon, QWidget  # noqa: E402

from docrepo import capacity, db, edits, hotkey, new_dates, prompts, tasks  # noqa: E402
from docrepo import model as model_module  # noqa: E402
from docrepo.app import CaptureApp  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.model import Model, Tie  # noqa: E402
from docrepo.sample import load_sample  # noqa: E402
from docrepo.tasks import KeyDateRow  # noqa: E402
from docrepo.ui import new_dates as window, today_panel  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.tree_view import HEAD_ROLE, HTML_ROLE, KEY_ROLE, LINE_ROLE  # noqa: E402
from docrepo.ui.widgets import DateField, field  # noqa: E402

NOW = datetime(2026, 10, 8, 14, 10)  # a Thursday
A, B, C = "T000008", "T000012", "T000019"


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
    for task, due in ((A, "2026-10-01"), (B, "2026-10-07")):
        edits.change_task(conn, data_root, fs, settings, task, NOW, due=due, reminder=None)
    tasks.set_key_dates(conn, C, [KeyDateRow(None, "2026-10-08", "Vendor test")], at=NOW, via="Browse tool")
    edits.change_task(conn, data_root, fs, settings, C, NOW, reminder=None)
    a = CaptureApp(qapp, ctx)
    yield a
    a.timer.stop()
    if a.panel is not None:
        a.panel.close_panel()
        a.panel.deleteLater()
    for w in (a.wheels.window, a.window, a.browse):
        w.hide()
    a.tray.hide()
    qapp.removeNativeEventFilter(a.filter)
    conn.close()


def on_today(app) -> set:
    return {a.subject for a in Model(app.ctx.conn).today_items()}


def head(app):
    tree = app.browse.tree
    return next(i for i in tree.items() if i.data(0, HEAD_ROLE) is not None and "<b>Today</b>" in str(i.data(0, HTML_ROLE)))


def answer(app, monkeypatch, fill, ok=True) -> list:
    """The window opened, filled by ``fill`` and answered, as the owner would."""
    seen = []

    def run_dialog(dialog):
        seen.append([(r.line.task, r.line.key_date is not None, r.now.text()) for r in dialog.rows])
        fill(dialog)
        if not ok:
            return False
        dialog.save()
        return dialog.result() == dialog.DialogCode.Accepted

    monkeypatch.setattr(app.browse, "run_dialog", run_dialog)
    return seen


def row_of(dialog, task):
    return next(r for r in dialog.rows if r.line.task == task)


def test_the_minute_puts_them_on_today_with_no_notification_and_a_quiet_one_reads_no_model(app, monkeypatch):
    said = []
    monkeypatch.setattr(QSystemTrayIcon, "showMessage", lambda *a, **k: said.append(a))
    app.show_browse("today")
    assert set(app.due_to_today()) == {A, B, C} and said == []
    assert {A, B, C} <= {k[1] for i in app.browse.tree.items() if isinstance(k := i.data(0, KEY_ROLE), tuple)}  # drawn at once
    reads = []
    was = model_module.Model.__init__
    monkeypatch.setattr(model_module.Model, "__init__", lambda self, *a, **k: (reads.append(1), was(self, *a, **k))[1])
    assert app.due_to_today() == [] and reads == []


def test_the_tick_calls_it_after_the_reminders(app, monkeypatch):
    order = []
    monkeypatch.setattr(app, "show_reminders", lambda: order.append("shown"))
    monkeypatch.setattr(app, "reminders_to_today", lambda: order.append("reminders"))
    monkeypatch.setattr(app, "due_to_today", lambda: order.append("due"))
    app.tick()
    assert order == ["shown", "reminders", "due"]


def test_new_dates_from_todays_heading_one_save_and_undo(app, monkeypatch):
    app.show_browse("today")
    app.due_to_today()
    seen = answer(app, monkeypatch, lambda d: (row_of(d, A).picks[1][0].click(), row_of(d, B).box.setText("20 oct"), row_of(d, C).picks[0][0].click()))
    menu = app.browse.tree.row_menu(head(app))
    assert [a.text() for a in menu.actions()] == ["New dates…"]
    menu.actions()[0].trigger()
    assert [(t, k) for t, k, _ in seen[0]] == [(C, True), (B, False), (A, False)]
    assert seen[0][0][2].endswith("· today") and seen[0][2][2].endswith("· 7 d late")
    m = Model(app.ctx.conn)
    assert (m.task(A).due, m.task(B).due) == ("2026-10-12", "2026-10-20") and m.key_dates_of(C)[0].end == "2026-10-09"
    assert not {A, B, C} & on_today(app)
    app.browse._status_link("undo")
    m = Model(app.ctx.conn)
    assert (m.task(A).due, m.task(B).due, m.key_dates_of(C)[0].end) == ("2026-10-01", "2026-10-07", "2026-10-08") and {A, B, C} <= on_today(app)


def test_a_line_left_alone_in_the_window_stays_whatever_its_tied_to(app, monkeypatch):
    tasks.put_ties(app.ctx.conn, B, {"due": Tie(A, "end", 4)}, NOW, "Browse tool")
    app.ctx.conn.commit()
    app.due_to_today()
    answer(app, monkeypatch, lambda d: row_of(d, A).box.setText("20 oct"))
    window.run(app.browse)
    m = Model(app.ctx.conn)
    assert (m.task(A).due, m.task(B).due) == ("2026-10-20", "2026-10-07") and B in on_today(app)


def test_a_task_dated_ahead_leaves_the_view_at_the_next_minute(app):
    app.due_to_today()
    app.show_browse("today")
    edits.change_task(app.ctx.conn, app.ctx.data_root, app.ctx.fs, app.ctx.settings, A, NOW, due="2026-10-30")
    assert app.due_to_today() == [A]
    assert A not in {k[1] for i in app.browse.tree.items() if isinstance(k := i.data(0, KEY_ROLE), tuple)}


def test_cancel_changes_nothing(app, monkeypatch):
    app.due_to_today()
    answer(app, monkeypatch, lambda d: row_of(d, A).picks[0][0].click(), ok=False)
    window.run(app.browse)
    assert Model(app.ctx.conn).task(A).due == "2026-10-01" and A in on_today(app)


def test_with_nothing_due_it_says_so_and_opens_nothing(app, monkeypatch):
    said = []
    monkeypatch.setattr(app.browse, "run_dialog", lambda d: pytest.fail("opened"))
    window.run(app.browse, tell=lambda text, undo: said.append(text))
    assert said == [window.NOTHING]


def test_its_in_the_palette(app):
    app.show_browse("today")
    assert any(c.name == "New dates…" for c in app.browse.palette_commands())


def test_the_window_picks_and_typed_dates(app):
    app.due_to_today()
    lines = new_dates.lines(app.browse.model(), NOW.date())
    d = window.NewDatesDialog(app.browse, lines, NOW.date(), new_dates.choices(NOW.date(), frozenset(range(5))))
    r, other = d.rows[0], d.rows[1]
    assert d._problem() == window.PICK_ONE and d.answer() == [] and not d.changed()
    r.picks[0][0].click()
    r.picks[2][0].click()  # another takes its place
    assert [b.isChecked() for b, _ in r.picks] == [False, False, True] and r.day().isoformat() == "2026-10-15" and d.changed()
    r.picks[2][0].click()  # and again takes it off
    assert r.day() is None
    r.picks[0][0].click()
    d.show()
    r.box.setFocus()
    QTest.keyClicks(r.box, "20 oct")
    assert not any(b.isChecked() for b, _ in r.picks) and r.day().isoformat() == "2026-10-20"
    QTest.keyClick(r.box, Qt.Key.Key_Return)  # the next line, not OK
    assert d.isVisible() and d.focusWidget() is other.box
    r.box.setText("when the crane comes")
    assert d._problem() == window.CANT_READ
    r.box.setText("2026-10-07")
    assert d._problem() == new_dates.BEFORE_TODAY
    r.picks[1][0].click()  # a pick clears what was typed
    assert r.box.text() == "" and d._problem() is None
    d.ask_discard = lambda: True
    d.reject()
    d.deleteLater()


def first_box(widget) -> QWidget | None:
    return next((w for w in widget.findChildren(QWidget, "firstDue") if not w.isHidden()), None)


def test_the_first_days_line_in_the_view_and_the_panel_until_its_cross(app, monkeypatch):
    app.due_to_today()
    app.show_browse("today")
    app.today_panel_action("open")
    for w in (app.browse.head, app.panel):
        assert first_box(w).words.text().startswith("2 overdue tasks were added. <a")  # the key date's is today
    assert app.browse.tree.uniformRowHeights()
    opened = answer(app, monkeypatch, lambda d: None, ok=False)
    for w in (app.browse.head, app.panel):
        first_box(w).words.linkActivated.emit("new-dates")
    assert len(opened) == 2
    first_box(app.panel).cross.click()
    app.browse.render_list()
    assert first_box(app.browse.head) is None and first_box(app.panel) is None
    assert db.get_state(app.ctx.conn, edits.DUE_FIRST) == ""


def test_the_line_is_only_the_today_views(app):
    app.due_to_today()
    app.show_browse("today")
    assert first_box(app.browse.head) is not None
    app.show_browse("tasks")
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert first_box(app.browse.head) is None


def test_the_panels_menu_and_its_undo(app, monkeypatch):
    app.due_to_today()
    app.today_panel_action("open")
    answer(app, monkeypatch, lambda d: row_of(d, A).picks[0][0].click())
    next(a for a in app.panel.top_menu().actions() if a.text() == "New dates…").trigger()
    assert Model(app.ctx.conn).task(A).due == "2026-10-09" and A not in on_today(app)
    assert app.panel.note_label.text().startswith("1 new date. 1 task off Today until its day.")
    assert A not in [r.task_id for r in app.panel.rows]
    app.panel.note_undo.click()
    assert Model(app.ctx.conn).task(A).due == "2026-10-01" and A in [r.task_id for r in app.panel.rows]


def test_a_row_names_its_key_date_and_ticks_it_done(app):
    app.due_to_today()
    app.show_browse("today")
    tree = app.browse.tree
    row = next(i for i in tree.items() if i.data(0, KEY_ROLE) == ("task", C) and i.data(0, LINE_ROLE) is not None)
    line = row.data(0, LINE_ROLE)
    assert line.named == "Key date: Vendor test, today" and line.named in line.words()
    fm = QFontMetrics(app.browse.font())
    parts = tree.itemDelegate()._parts(replace(line, title="A title much longer than the row has room for, by far"), 300, fm, fm, False)
    assert "Vendor test" in next(p[1] for p in parts if p[0] == "named") and parts[0][1] != ""  # the title is cut, never the reason
    app.today_panel_action("open")
    panel_row = next(r for r in app.panel.rows if r.task_id == C)
    assert panel_row.tile.named == "Key date: Vendor test, today" and "Key date: Vendor test, today" in panel_row.subtitle.full
    lines = [a for a in tree.row_menu(row).actions() if a.text().startswith("Key date done")]
    assert [a.text() for a in lines] == ["Key date done\tVendor test"]
    menus = []
    app.panel.run_menu = lambda menu, at: menus.append([a.text() for a in menu.actions()])
    app.panel.row_menu(panel_row, panel_row.pos())
    assert "Key date done\tVendor test" in menus[0]
    lines[0].trigger()
    assert Model(app.ctx.conn).key_dates_of(C)[0].done == "2026-10-08"


def test_the_forms_word_about_a_reminder_later_than_the_date(app):
    from docrepo.ui import reminder_note

    reminder, due, deadline = DateField(), DateField(), DateField()
    box = field("Reminder", reminder)
    label = reminder_note.watch(box, reminder, due, deadline)
    reminder.set_value("2026-10-12")
    assert label.isHidden()
    deadline.set_value("2026-10-09")
    assert not label.isHidden() and label.text() == "It's due before this reminder."
    due.set_value("2026-10-20")  # its Due is what counts
    assert label.isHidden()
    due.line.setText("2026-10")  # half typed
    assert not label.isHidden()  # by its Deadline, until it's a date
    from docrepo.ui.repeat_field import RepeatField

    repeat = RepeatField()  # one that repeats holds nothing back, so nothing is said of it
    reminder, due, deadline = DateField(), DateField(), DateField()
    box = field("Reminder", reminder)
    label = reminder_note.watch(box, reminder, due, deadline, repeat)
    reminder.set_value("2026-10-12")
    due.set_value("2026-10-08")
    assert not label.isHidden()
    repeat.set_value("week:mon")
    assert label.isHidden()
    repeat.set_value(None)
    assert not label.isHidden()
    w = app.window
    w.n_due.set_value("2026-10-08")
    w.n_reminder.set_value("2026-10-10")
    assert not w.n_reminder_late.isHidden()
    w.u_due.set_value("2026-10-12")
    w.u_reminder.set_value("2026-10-10")
    assert w.u_reminder_late.isHidden()
