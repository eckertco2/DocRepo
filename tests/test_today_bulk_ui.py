"""Bulk today edit's window (release 5.339, the design workspace's ``docs/mods/today-bulk-edit-plan.md``), the line about the first day's overdue tasks, a Today row's key date, and the forms' word about a reminder
later than the date (release 5.335, the design workspace's ``docs/mods/work-and-places-plan.md``, decisions 1640 to 1647
and 1652). Driven offscreen over the sample data; every name here is made up."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from dataclasses import replace  # noqa: E402
from datetime import datetime  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, QPoint, QRect, Qt  # noqa: E402
from PySide6.QtGui import QFocusEvent, QFontMetrics  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton, QSystemTrayIcon, QWidget  # noqa: E402

from docrepo import capacity, current, db, edits, hotkey, priorities, prompts, tasks, today_bulk  # noqa: E402
from docrepo import model as model_module  # noqa: E402
from docrepo.app import CaptureApp  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.model import TODAY, Model, Tie  # noqa: E402
from docrepo.sample import load_sample  # noqa: E402
from docrepo.tasks import KeyDateRow  # noqa: E402
from docrepo.ui import today_bulk as window, today_panel  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.date_cell import NONE  # noqa: E402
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
        seen.append([(r.row.task, r.row.why) for r in dialog.rows])
        fill(dialog)
        if not ok:
            return False
        dialog.save()
        return dialog.result() == dialog.DialogCode.Accepted

    monkeypatch.setattr(app.browse, "run_dialog", run_dialog)
    return seen


def row_of(dialog, task):
    return next(r for r in dialog.rows if r.row.task == task)


def pick(cell, words: str) -> None:
    """A line of an open cell's list, clicked."""
    cell.open_box()
    i = next(i for i, (w, _day) in enumerate(cell.list.lines) if w == words)
    QTest.mouseClick(cell.list, Qt.MouseButton.LeftButton, pos=cell.list._row(i).center())


def type_in(cell, words: str) -> None:
    cell.open_box()
    QTest.keyClicks(cell.box, words)


@pytest.fixture
def opened(app):
    """The window itself, on what's on Today now; closed at the end with nothing asked."""
    made = []

    def make(do=None, late=False):
        m = app.browse.model()
        d = window.BulkTodayDialog(app.browse, today_bulk.groups(m, current.listed(app.ctx.conn, m), NOW.date(), range(5)), NOW.date(),
                                   today_bulk.choices(NOW.date(), range(5)), do, late)
        d.show()
        d.activateWindow()
        QApplication.processEvents()
        made.append(d)
        return d

    app.due_to_today()
    yield make
    for d in made:
        d.ask_discard = lambda: True
        d.reject()
        d.deleteLater()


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


def test_from_todays_heading_one_save_and_undo(app, monkeypatch):
    app.show_browse("today")
    app.due_to_today()

    def fill(d):
        pick(row_of(d, A).cells["due"], "Monday")
        type_in(row_of(d, B).cells["due"], "20 oct")
        pick(row_of(d, C).keys[0][1], "Tomorrow")
        assert d.foot.text() == "3 changes · 3 leave Today"

    seen = answer(app, monkeypatch, fill)
    menu = app.browse.tree.row_menu(head(app))
    assert [a.text() for a in menu.actions()] == ["Bulk today edit…"]
    menu.actions()[0].trigger()
    why = dict(seen[0])
    assert {A, B, C} <= set(why) and why[A] == ("Due",) and "Key date" in why[C]
    m = Model(app.ctx.conn)
    assert (m.task(A).due, m.task(B).due) == ("2026-10-12", "2026-10-20") and m.key_dates_of(C)[0].end == "2026-10-09"
    assert not {A, B, C} & on_today(app)
    app.browse._status_link("undo")
    m = Model(app.ctx.conn)
    assert (m.task(A).due, m.task(B).due, m.key_dates_of(C)[0].end) == ("2026-10-01", "2026-10-07", "2026-10-08") and {A, B, C} <= on_today(app)


def test_the_views_button_opens_it_and_isnt_there_with_no_tasks(app, monkeypatch):
    app.due_to_today()
    app.show_browse("today")
    button = lambda: next((b for b in app.browse.head.findChildren(QPushButton) if b.text() == "Bulk today edit…"), None)  # noqa: E731
    seen = answer(app, monkeypatch, lambda d: None, ok=False)
    button().click()
    assert len(seen) == 1
    for a in Model(app.ctx.conn).today_items():
        edits.close_today_item(app.ctx.conn, app.ctx.data_root, app.ctx.fs, a.id, "Removed", NOW)
    app.browse.refresh()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert button() is None


def test_a_row_left_alone_in_the_window_stays_whatever_its_tied_to(app, monkeypatch):
    tasks.put_ties(app.ctx.conn, B, {"due": Tie(A, "end", 4)}, NOW, "Browse tool")
    app.ctx.conn.commit()
    app.due_to_today()
    answer(app, monkeypatch, lambda d: type_in(row_of(d, A).cells["due"], "20 oct"))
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
    answer(app, monkeypatch, lambda d: pick(row_of(d, A).cells["due"], "Tomorrow"), ok=False)
    window.run(app.browse)
    assert Model(app.ctx.conn).task(A).due == "2026-10-01" and A in on_today(app)


def test_with_no_tasks_on_today_it_says_so_and_opens_nothing(app, monkeypatch):
    for a in Model(app.ctx.conn).today_items():
        edits.close_today_item(app.ctx.conn, app.ctx.data_root, app.ctx.fs, a.id, "Removed", NOW)
    app.browse.refresh()
    said = []
    monkeypatch.setattr(app.browse, "run_dialog", lambda d: pytest.fail("opened"))
    window.run(app.browse, tell=lambda text, undo: said.append(text))
    assert said == [window.NOTHING]


def test_the_palette_finds_it_by_both_its_names(app):
    app.show_browse("today")
    names = [c.name.lower() for c in app.browse.palette_commands()]
    assert len([n for n in names if "bulk" in n and "new dates" in n]) == 1


def test_a_change_that_cant_be_made_says_why_in_the_window_which_stays(app, monkeypatch):
    app.due_to_today()

    def fill(d):
        type_in(row_of(d, A).cells["due"], "20 oct")
        edits.change_task(app.ctx.conn, app.ctx.data_root, app.ctx.fs, app.ctx.settings, A, NOW, deadline="2026-11-30")

    kept = []
    monkeypatch.setattr(app.browse, "run_dialog", lambda d: (fill(d), d.save(), kept.append((d.result(), d.error.text(), d.answer())))[0])
    window.run(app.browse)
    assert kept[0][0] == 0 and "has changed since Bulk today edit was opened" in kept[0][1] and len(kept[0][2]) == 1
    assert Model(app.ctx.conn).task(A).due == "2026-10-01"


# ---- a cell: picked, or typed at once ----
def test_tab_opens_a_cell_and_typing_replaces_its_words(opened):
    d = opened()
    r = row_of(d, A)
    r.cells["reminder"].open_box()
    QTest.keyClick(r.cells["reminder"].box, Qt.Key.Key_Tab)
    cell = r.cells["due"]
    assert cell.box is not None and cell.list is not None and r.cells["reminder"].box is None
    assert cell.box.selectedText() == cell.box.text() == "Thu 1 Oct 2026"
    assert [w for w, _day in cell.list.lines] == ["Tomorrow", "Monday", "In a week", "No date"]
    QTest.keyClicks(cell.box, "20 oct")
    assert cell.box.text() == "20 oct" and cell.value == "2026-10-20" and cell.changed() and d.foot.text() == "1 change · 1 leaves Today"
    QTest.keyClick(cell.box, Qt.Key.Key_Tab)  # left, it's kept
    assert cell.box is None and cell.shown() == "Tue 20 Oct" and r.cells["deadline"].box is not None
    QTest.keyClick(r.cells["deadline"].box, Qt.Key.Key_Tab, Qt.KeyboardModifier.ShiftModifier)
    assert cell.box is not None


def test_a_key_on_the_closed_cell_starts_the_new_date_and_a_click_opens_it(opened):
    d = opened(late=True)
    start = d.focusWidget()
    assert start in [c for r in d.rows for c in r.all_cells()] and start.box is None  # the first overdue row's, closed
    assert next(r for r in d.rows if start in r.all_cells()).row.late(NOW.date())
    QTest.keyClicks(start, "f")
    QTest.keyClicks(start.box, "ri")
    assert start.box.text() == "fri" and start.value == "2026-10-09"
    other = row_of(d, B).cells["deadline"]
    QTest.mouseClick(other, Qt.MouseButton.LeftButton)
    assert other.box is not None and start.box is None and "No date" not in [w for w, _d in other.list.lines]  # nothing to take off


def test_down_and_enter_take_from_the_list_and_go_to_the_same_date_on_the_next_row(opened):
    d = opened()
    r, below = d.rows[0], d.rows[1]
    cell = r.cells["deadline"]
    cell.open_box()
    for _ in range(2):
        QTest.keyClick(cell.box, Qt.Key.Key_Down)
    QTest.keyClick(cell.box, Qt.Key.Key_Return)
    assert cell.value == "2026-10-12" and cell.box is None and below.cells["deadline"].box is not None and d.isVisible()
    last = d.rows[-1].cells["due"]
    last.open_box()
    QTest.keyClick(last.box, Qt.Key.Key_Return)
    assert d.focusWidget() is d.commit_button


def test_escape_puts_back_only_the_open_cell_then_closes_asking_first(opened):
    d = opened()
    one, two = row_of(d, A).cells["due"], row_of(d, B).cells["due"]
    type_in(one, "20 oct")
    type_in(two, "21 oct")
    QTest.keyClick(two.box, Qt.Key.Key_Escape)
    assert d.isVisible() and two.value == "2026-10-07" and not two.changed() and one.changed() and two.box is None
    asked = []
    d.ask_discard = lambda: (asked.append(1), False)[1]
    QTest.keyClick(two, Qt.Key.Key_Escape)
    assert asked == [1] and d.isVisible()


def test_words_it_cant_read_and_a_day_gone_by_are_refused_with_the_cell_shown(opened):
    d = opened(do=lambda e: pytest.fail("made"))
    cell = row_of(d, A).cells["due"]
    type_in(cell, "when the crane comes")
    QTest.keyClick(cell.box, Qt.Key.Key_Return)
    assert cell.box is not None  # Enter doesn't take them
    d.save()
    assert d.isVisible() and d.error.text().startswith("A date can't be read") and cell.shown() == "when the crane comes" and d.answer() == []
    cell.reset()
    type_in(cell, "2026-10-07")
    d.save()
    assert d.error.text() == today_bulk.BEFORE_TODAY and d.isVisible() and d.focusWidget() is cell.box
    cell.box.clear()
    cell._typed("")
    assert cell.value is None and cell.shown() == NONE and d.answer()[0].dates == {"due": None}  # emptied takes it off


def test_held_dates_have_no_no_date_and_a_key_date_is_removed_by_name(app, opened):
    tasks.put_ties(app.ctx.conn, B, {"due": Tie(A, "end", 4)}, NOW, "Browse tool")
    app.ctx.conn.commit()
    app.browse.refresh()
    d = opened(do=lambda e: pytest.fail("made"))
    cell = row_of(d, B).cells["due"]
    cell.open_box()
    assert "No date" not in [w for w, _d in cell.list.lines] and "tied" in cell.toolTip()
    cell.box.clear()
    cell._typed("")
    d.save()
    assert d.error.text() == today_bulk.TIED
    cell.reset()
    key = row_of(d, C).keys[0]
    pick(key[1], "Remove this key date")
    assert d.answer() == [today_bulk.Edit(C, keys={key[0].id: None})]


def test_the_word_about_a_reminder_after_the_date(opened):
    d = opened()
    r = row_of(d, A)
    tall = r.height()
    r.cells["reminder"].set_value("2026-10-12")
    assert r.said[0] == "It's due before this reminder." and r.height() > tall and d._problem() is None
    r.cells["due"].set_value("2026-10-20")
    assert r.said[0] == "" and r.height() == tall


def test_a_key_typed_places_nothing_again(opened, monkeypatch):
    d = opened()
    cell = row_of(d, A).cells["due"]
    cell.open_box()
    monkeypatch.setattr(d, "arrange", lambda *a: pytest.fail("placed again"))
    QTest.keyClicks(cell.box, "20 oct")
    assert cell.value == "2026-10-20"


# ---- state, Discard, ticks and the bar ----
def test_the_circle_opens_the_four_states_alone(opened):
    d = opened()
    r, menus = row_of(d, A), []
    d.run_menu = lambda menu, at: (menus.append([a.text() for a in menu.actions()]), menu.actions()[2].trigger())
    r.dot.click()
    assert menus == [list(db.STATES)] and r.edit().state == db.STATES[2] and d.foot.text().startswith("1 change")


def test_discard_strikes_the_row_and_a_second_click_takes_it_back(app, opened):
    d = opened()
    kid = tasks.create_task(app.ctx.conn, app.ctx.settings, title="Under it", at=NOW, created_by="Browse tool", parents=[B])
    app.ctx.conn.commit()
    d.model = Model(app.ctx.conn)
    r, stuck = row_of(d, C), row_of(d, B)
    r.cells["due"].set_value("2026-10-20")
    before = d.answer()
    r.bin.click()
    assert r.discard and not r.cells["due"].isEnabled() and d.answer() == [today_bulk.Edit(C, discard=True)]
    r.bin.click()
    assert d.answer() == before
    stuck.bin.click()
    assert not stuck.discard and "has subtasks" in stuck.stuck and stuck.said[1] == "critical" and kid


def test_ticks_and_the_bar_over_a_mixed_selection(app, opened):
    conn = app.ctx.conn
    routine = tasks.create_task(conn, app.ctx.settings, title="Weekly rounds", at=NOW, created_by="Browse tool", recurrence="Weekly")
    edits.add_to_today(conn, app.ctx.data_root, app.ctx.fs, routine, "", NOW)
    priorities.place(conn, routine, "critical", None, at=NOW, via="Browse tool")
    priorities.place(conn, A, "critical", None, at=NOW, via="Browse tool")
    conn.commit()
    app.browse.refresh()
    d = opened()
    tall = d.top.height()
    zone = next(z for z in d.zones if z.group.key == "critical")
    assert d.top.currentWidget() is d.how
    QTest.mouseClick(zone.tick, Qt.MouseButton.LeftButton)
    assert {A, routine} <= {r.row.task for r in d.ticked_rows()} and d.top.currentWidget() is d.bar and d.top.height() == tall
    n = len(d.ticked_rows())
    zone.rows[0].tick.click()
    assert zone.tick.some and not zone.tick.isChecked()
    zone.rows[0].tick.click()
    assert d.bar.words.text() == f"{n} ticked" and not d.bar.set.isEnabled()
    pick(d.bar.cell, "Monday")
    d.bar.set.click()
    assert row_of(d, A).cells["due"].value == "2026-10-12" and not row_of(d, routine).cells["due"].changed()
    assert d.bar.said.text() == f"Set on {n - 1} · 1 skipped" and "Weekly rounds" in d.bar.said.toolTip()
    d.bar.pick_kind("deadline")
    type_in(d.bar.cell, "30 oct")
    QTest.keyClick(d.bar.cell.box, Qt.Key.Key_Return)  # Enter sets it too
    assert row_of(d, routine).cells["deadline"].value == "2026-10-30" and d.isVisible()
    d.bar.set_state("Parked")
    assert {r.state for r in d.ticked_rows()} == {"Parked"}
    d.bar.cell.set_value("2026-10-01")
    d.bar.set.click()
    assert d.error.text() == today_bulk.BEFORE_TODAY and row_of(d, A).cells["deadline"].value == "2026-10-30"
    d.bar.clear.click()
    assert d.ticked_rows() == [] and d.top.currentWidget() is d.how and not d.bar.cell.given


def test_space_ticks(opened):
    d = opened()
    r = d.rows[0]
    r.tick.setFocus()
    QTest.keyClick(r.tick, Qt.Key.Key_Space)
    assert r.tick.isChecked()


# ---- the preview ----
def test_a_titles_card_is_the_lists_own_beside_the_window_and_goes_while_a_list_is_open(opened, monkeypatch):
    d = opened()
    r, shown = row_of(d, A), []
    monkeypatch.setattr(d.cards, "spot", lambda source, anchor, task, note="": shown.append((task, anchor())))
    QTest.mouseMove(r, r.title_rect().center())
    assert shown and shown[-1][0] == A
    where = shown[-1][1]
    cells = QRect(r.mapToGlobal(r.dot.pos()), r.mapToGlobal(r.cells["deadline"].geometry().bottomRight()))
    title = QRect(r.mapToGlobal(r.title_rect().topLeft()), r.title_rect().size())
    frame = d.frameGeometry()
    assert where.width() == frame.width() or (where.left() + 7 == title.left() and where.top() > title.bottom())  # beside it, or under the title
    assert cells.width() > 0
    r.cells["due"].open_box()
    n = len(shown)
    QTest.mouseMove(r, r.title_rect().center() + QPoint(3, 0))
    assert len(shown) == n and shown[0][0] == A


def test_a_hundred_rows_open(app, opened):
    """Decision 1716's half a second is on a quiet computer; here only that it isn't near a second."""
    from time import perf_counter

    for n in range(100):
        t = tasks.create_task(app.ctx.conn, app.ctx.settings, title=f"Task {n}", at=NOW, created_by="Browse tool", due="2026-10-07")
        edits.agenda.add_item(app.ctx.conn, subject=t, target=TODAY, note="", added="2026-10-08 08:00:00", added_by="Due")
    app.ctx.conn.commit()
    app.browse.refresh()
    start = perf_counter()
    d = opened()
    took = perf_counter() - start
    assert len(d.rows) >= 100 and took < 1.0, took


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


def test_the_lines_link_opens_it_at_the_first_overdue_row(app, monkeypatch):
    app.due_to_today()
    app.show_browse("today")
    at = []
    answer(app, monkeypatch, lambda d: at.append(next(r.row for r in d.rows if d.focusWidget() in r.all_cells())), ok=False)
    first_box(app.browse.head).words.linkActivated.emit("new-dates")
    assert at[0].late(NOW.date())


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
    answer(app, monkeypatch, lambda d: pick(row_of(d, A).cells["due"], "Tomorrow"))
    next(a for a in app.panel.top_menu().actions() if a.text() == "Bulk today edit…").trigger()
    assert Model(app.ctx.conn).task(A).due == "2026-10-09" and A not in on_today(app)
    assert app.panel.note_label.text().startswith("1 change. 1 task off Today.")
    assert A not in [r.task_id for r in app.panel.rows]
    app.panel.note_undo.click()
    assert Model(app.ctx.conn).task(A).due == "2026-10-01" and A in [r.task_id for r in app.panel.rows]


def test_the_panels_button_shows_while_its_wide_and_opens_it(app, monkeypatch):
    app.due_to_today()
    app.today_panel_action("open")
    app.panel.hover.open_wide()
    app.panel.refresh()
    app.panel._update_state()
    button = app.panel.bulk_button
    assert not button.isHidden() and button.toolTip() == "Bulk today edit…" and not button.icon().isNull()
    seen = answer(app, monkeypatch, lambda d: None, ok=False)
    button.click()
    assert len(seen) == 1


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


# ---- faults a review of the build found (2026-12-30) ----
K = Qt.Key
CTRL = Qt.KeyboardModifier.ControlModifier


def keys(d, words: str) -> None:
    """Typed as the owner types: each key to whatever has the keyboard."""
    for ch in words:
        QTest.keyClicks(d.focusWidget(), ch)
        QApplication.processEvents()


def press(d, key, mods=Qt.KeyboardModifier.NoModifier) -> None:
    QTest.keyClick(d.focusWidget(), key, mods)
    QApplication.processEvents()


def more(app, n: int) -> None:
    for i in range(n):
        t = tasks.create_task(app.ctx.conn, app.ctx.settings, title=f"Task {i}", at=NOW, created_by="Browse tool", due="2026-10-07")
        edits.agenda.add_item(app.ctx.conn, subject=t, target=TODAY, note="", added="2026-10-08 08:00:00", added_by="Due")
    app.ctx.conn.commit()
    app.browse.refresh()


def just_fits(d, width: int) -> None:
    """The window at a width where every row just shows, so one more line needs the scroll bar."""
    for _ in range(2):
        d.resize(width, d.height() + d.body.height() - d.scroll.viewport().height() + 4)
        QApplication.processEvents()


@pytest.mark.parametrize("width", [1010, 1020, 1030, 1160])
def test_typing_a_reminder_that_brings_the_note_keeps_the_box(app, opened, width):
    more(app, 3)
    d = opened(do=lambda e: "")
    just_fits(d, width)
    r = row_of(d, A)
    cell = r.cells["reminder"]
    wide = cell.width()
    cell.open_box()
    keys(d, "20 oct")
    assert r.said[0] and d.focusWidget() is cell.box and cell.value == "2026-10-20" and cell.width() == wide
    press(d, K.Key_Return)
    assert not any(q.discard for q in d.rows) and d.answer() == [today_bulk.Edit(A, dates={"reminder": "2026-10-20"})]


def test_the_window_resized_resizes_the_open_box_and_its_list(opened):
    d = opened()
    d.resize(1160, d.height())
    QApplication.processEvents()
    cell = row_of(d, A).cells["reminder"]
    cell.open_box()
    keys(d, "2")
    d.resize(940, d.height())
    QApplication.processEvents()
    assert d.focusWidget() is cell.box and cell.box.size() == cell.size()
    keys(d, "0 oct")
    assert cell.value == "2026-10-20"
    under = cell.mapTo(d, QPoint(0, 0))
    assert cell.list.isVisible() and cell.list.x() == max(4, min(under.x(), d.width() - cell.list.width() - 4))


def test_enter_on_discard_only_says_space_does_it(opened):
    d = opened(do=lambda e: pytest.fail("made"))
    r = row_of(d, C)
    for button, discarded in ((r.bin, lambda: r.discard), (d.bar.discard, lambda: r.discard)):
        r.tick.setChecked(True)
        button.setFocus()
        press(d, K.Key_Return)
        assert not discarded() and d.isVisible() and d.error.text() == window.SPACE
    r.bin.setFocus()
    press(d, K.Key_Space)
    assert r.discard


def test_clear_ticks_leaves_the_keyboard_on_a_date(opened):
    d = opened()
    row_of(d, A).tick.click()
    d.bar.clear.setFocus()
    d.bar.clear.click()
    QApplication.processEvents()
    assert any(d.focusWidget() is c for r in d.rows for c in r.all_cells())


@pytest.mark.parametrize("words, said", [("20 oct", "UNSET"), ("when the crane comes", "A date can't be read")])
def test_a_date_typed_in_the_bar_and_not_set_isnt_lost(opened, words, said):
    made = []
    d = opened(do=lambda e: (made.append(e), "")[1])
    row_of(d, A).tick.click()
    row_of(d, B).tick.click()
    type_in(d.bar.cell, words)
    assert d.changed()
    for ok in (lambda: press(d, K.Key_Return, CTRL), lambda: QTest.mouseClick(d.commit_button, Qt.MouseButton.LeftButton)):
        ok()
        assert d.isVisible() and made == [] and d.error.text().startswith(getattr(window, said, said))
        assert d.focusWidget() is d.bar.cell.box and d.bar.cell.box.text() in (words, "Tue 20 Oct")
    asked = []
    d.ask_discard = lambda: (asked.append(1), False)[1]
    d.reject()
    assert asked == [1] and d.isVisible()
    for t in (A, B):  # unticked by hand, the bar stays with what's typed
        row_of(d, t).tick.click()
    assert d.top.currentWidget() is d.bar and d.changed()
    d.bar.cell.open_box()
    press(d, K.Key_Escape)  # Esc clears it, and with nothing ticked the bar goes
    QApplication.processEvents()
    assert not d.changed() and d.top.currentWidget() is d.how
    d.save()
    assert not d.isVisible() and made == []


def test_enter_at_the_bars_refusal_sets_it_and_ok_then_takes_it(opened):
    made = []
    d = opened(do=lambda e: (made.append(e), "")[1])
    row_of(d, A).tick.click()
    type_in(d.bar.cell, "20 oct")
    d.save()
    press(d, K.Key_Return)
    assert row_of(d, A).cells["due"].value == "2026-10-20" and not d.bar.cell.given and d.focusWidget() is d.bar.cell
    d.save()
    assert made == [[today_bulk.Edit(A, dates={"due": "2026-10-20"})]] and not d.isVisible()


def test_the_pointer_over_the_list_doesnt_change_what_enter_takes(opened):
    d = opened()
    cell = row_of(d, A).cells["due"]
    type_in(cell, "20 oct")
    QTest.mouseMove(cell.list, cell.list._row(3).center())
    QApplication.processEvents()
    assert cell.list.over == 3
    press(d, K.Key_Return)
    assert cell.value == "2026-10-20"
    cell.open_box()
    press(d, K.Key_Down)
    keys(d, "21 oct")  # typed since, so the line isn't taken
    press(d, K.Key_Return)
    assert cell.value == "2026-10-21"


@pytest.mark.parametrize("button", [Qt.MouseButton.RightButton, Qt.MouseButton.MiddleButton])
def test_only_the_left_button_picks(opened, button):
    d = opened()
    cell = row_of(d, A).cells["due"]
    cell.open_box()
    QTest.mouseClick(cell.list, button, pos=cell.list._row(3).center())
    assert not cell.changed() and cell.box is not None


@pytest.mark.parametrize("words", ["when the crane comes", "2026-10-02"])
def test_a_refused_date_is_open_and_escape_puts_back_the_first(opened, words):
    d = opened(do=lambda e: pytest.fail("made"))
    cell = row_of(d, A).cells["due"]
    type_in(cell, words)
    press(d, K.Key_Tab)
    d.save()
    said = d.error.text()
    assert said and d.focusWidget() is cell.box and cell.box.selectedText()
    press(d, K.Key_Return)  # nor does Enter take it, and it says why
    assert cell.box is not None and d.error.text() == said
    press(d, K.Key_Escape)
    assert cell.value == "2026-10-01" and not cell.changed() and d.focusWidget() is cell and d.isVisible()


@pytest.mark.parametrize("key", [K.Key_Escape, K.Key_Delete, K.Key_Backspace])
def test_a_closed_cell_that_cant_be_read_goes_back_with_escape_or_delete(opened, key):
    d = opened()
    d.ask_discard = lambda: pytest.fail("asked")
    cell = row_of(d, A).cells["due"]
    type_in(cell, "when the crane comes")
    press(d, K.Key_Tab)
    cell.focus_closed()
    press(d, key)
    assert cell.value == "2026-10-01" and cell.words == "" and not cell.changed() and d.isVisible()


def test_enter_in_an_emptied_date_that_has_to_stay_says_why(app, opened):
    tasks.put_ties(app.ctx.conn, B, {"due": Tie(A, "end", 4)}, NOW, "Browse tool")
    app.ctx.conn.commit()
    app.browse.refresh()
    d = opened()
    cell = row_of(d, B).cells["due"]
    cell.focus_closed()
    press(d, K.Key_Delete)  # closed, it stays and says so
    assert cell.value == "2026-10-07" and d.error.text() == today_bulk.TIED and not d.error.isHidden()
    cell.open_box()
    press(d, K.Key_Delete)
    assert d.error.text() == ""
    press(d, K.Key_Return)
    assert cell.box is not None and d.focusWidget() is cell.box and d.error.text() == today_bulk.TIED
    press(d, K.Key_Escape)
    assert cell.value == "2026-10-07"


@pytest.mark.parametrize("n", [0, 3, 20])
def test_it_opens_as_tall_as_its_rows_within_the_screen(app, opened, n):
    more(app, n)
    d = opened()
    room = d.screen().availableGeometry()
    fits = d.scroll.viewport().height() >= d.body.height()
    assert fits or d.height() >= int(room.height() * 0.85) - 1
    assert d.height() <= max(d.minimumHeight(), room.height()) and (n < 20 or not fits)
    assert d.scroll.viewport().height() - d.body.height() < 40 or d.height() == d.minimumHeight()


def test_the_buttons_are_there_with_tasks_only_on_now(app, monkeypatch):
    for a in Model(app.ctx.conn).today_items():
        edits.close_today_item(app.ctx.conn, app.ctx.data_root, app.ctx.fs, a.id, "Removed", NOW)
    current.put(app.ctx.conn, A)
    app.ctx.conn.commit()
    app.browse.refresh()
    app.show_browse("today")
    button = next(b for b in app.browse.head.findChildren(QPushButton) if b.text() == "Bulk today edit…")
    seen = answer(app, monkeypatch, lambda d: None, ok=False)
    button.click()
    assert [t for t, _why in seen[0]] == [A]
    app.today_panel_action("open")
    app.panel.hover.open_wide()
    app.panel.refresh()
    app.panel._update_state()
    assert not app.panel.bulk_button.isHidden()


@pytest.mark.parametrize("words, day", [("mon", "2026-10-12"), ("wed", "2026-10-14"), ("sat", "2026-10-10"), ("next wed", "2026-10-21")])
def test_a_day_typed_in_small_letters_is_a_day(opened, words, day):
    d = opened()
    cell = row_of(d, A).cells["due"]
    type_in(cell, words)
    assert (cell.value, cell.words) == (day, "") and cell.box.said()[0]


# ---- every way of leaving an open cell ----
def _click(w, at=None) -> None:
    QTest.mouseClick(w, Qt.MouseButton.LeftButton, pos=at if at is not None else w.rect().center())
    QApplication.processEvents()


def _scroll(d) -> None:
    d.scroll.verticalScrollBar().setValue(d.scroll.verticalScrollBar().maximum())
    QApplication.processEvents()


def _narrow(d) -> None:
    d.resize(d.minimumWidth(), d.minimumHeight())
    QApplication.processEvents()


def _bar(d) -> None:
    d.bar.cell.open_box()


#: Each way of leaving, and what the window is after it: "open" (the cell too), "left" (the cell closed), "made", "asks" or "back".
LEAVE = {
    "Tab": (lambda d, r: press(d, K.Key_Tab), "left"),
    "Shift+Tab": (lambda d, r: press(d, K.Key_Backtab, Qt.KeyboardModifier.ShiftModifier), "left"),
    "Enter": (lambda d, r: press(d, K.Key_Return), "left"),
    "Esc": (lambda d, r: press(d, K.Key_Escape), "back"),
    "Ctrl+Enter": (lambda d, r: press(d, K.Key_Return, CTRL), "made"),
    "another cell": (lambda d, r: _click(r.cells["deadline"]), "left"),
    "another row's": (lambda d, r: _click(row_of(d, B).cells["due"]), "left"),
    "the bar's": (lambda d, r: _click(d.bar.cell), "left"),
    "the bar's State": (lambda d, r: _click(d.bar.states), "left"),
    "a tick": (lambda d, r: _click(row_of(d, B).tick), "left"),
    "its own title": (lambda d, r: _click(r, r.title_rect().center()), "open"),
    "a group's tick": (lambda d, r: _click(r.zone.tick), "left"),
    "its circle": (lambda d, r: _click(r.dot), "left"),
    "another's circle": (lambda d, r: _click(row_of(d, B).dot), "left"),
    "another's Discard": (lambda d, r: _click(row_of(d, C).bin), "left"),
    "the ground": (lambda d, r: _click(d.names), "open"),
    "OK": (lambda d, r: _click(d.commit_button), "made"),
    "Cancel": (lambda d, r: _click(d.cancel_button), "asks"),
    "the window's ×": (lambda d, r: d.close(), "asks"),
    "scrolling": (lambda d, r: _scroll(d), "open"),
    "resizing": (lambda d, r: _narrow(d), "open"),
    "another window": (lambda d, r: QApplication.sendEvent(r.cells["due"].box, QFocusEvent(QEvent.Type.FocusOut, Qt.FocusReason.ActiveWindowFocusReason)), "open"),
}
#: What's in the cell as it's left, the date it comes to, and whether OK can take it.
IN_IT = {"typed": (lambda d: keys(d, "20 oct"), "2026-10-20", ""),
         "a line reached with Down": (lambda d: (press(d, K.Key_Down), press(d, K.Key_Down)), "2026-10-12", ""),
         "unreadable": (lambda d: keys(d, "when crane"), None, "when crane"),
         "nothing": (lambda d: None, "2026-10-01", "")}


@pytest.mark.parametrize("way", LEAVE)
def test_nothing_is_lost_or_pressed_by_leaving_an_open_cell(app, opened, way):
    more(app, 6)
    for what in IN_IT:
        _leaves(opened, way, what)


def _leaves(opened, way: str, what: str) -> None:
    made, asked = [], []
    d = opened(do=lambda e: (made.append(e), "")[1])
    d.ask_discard = lambda: (asked.append(1), False)[1]
    d.run_menu = lambda menu, at: None
    r, (leave, after), (fill, day, words) = row_of(d, A), LEAVE[way], IN_IT[what]
    if "bar" in way:
        row_of(d, B).tick.click()
    cell = r.cells["due"]
    cell.open_box()
    fill(d)
    leave(d, r)
    if after == "back":
        day, words = "2026-10-01", ""
    changed = bool(words) or day != "2026-10-01"
    discarded = [q.row.task for q in d.rows if q.discard]
    assert discarded == ([C] if way == "another's Discard" else [])
    if after == "open":  # nothing's left: the line reached is taken once it is
        assert cell.box is not None and d.focusWidget() is cell.box and d.isVisible()
        press(d, K.Key_Tab)
    if after in ("left", "back") and not (way == "Enter" and words):
        assert cell.box is None
    assert (cell.value, cell.words) == (day, words)
    if after == "made":
        assert d.isVisible() == bool(words) and made == ([[today_bulk.Edit(A, dates={"due": day})]] if changed and not words else [])
        assert not words or (d.focusWidget() is cell.box and d.error.text())
    else:
        assert made == [] and (after == "asks" and not changed) == (not d.isVisible())
    assert asked == ([1] if after == "asks" and changed else []), what
    d.ask_discard = lambda: True
    d.reject()
