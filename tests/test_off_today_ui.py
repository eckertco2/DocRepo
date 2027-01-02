"""Off Today's window (release 5.342, the design workspace's ``docs/mods/work-and-places-plan.md``, decisions 1717 to
1727): the ways in that open it and those that mustn't, what it shows and says, the steps, its buttons, and OK with its Undo.
Driven offscreen over the sample data; every name here is made up."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import date, datetime  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, QPoint, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QSystemTrayIcon  # noqa: E402

from docrepo import capacity, current, db, edits, hotkey, off_today, prompts, tasks, today_bulk, waits  # noqa: E402
from docrepo.app import CaptureApp  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.model import Model, Tie  # noqa: E402
from docrepo.sample import load_sample  # noqa: E402
from docrepo.ui import date_cell, off_today as window, panel_select, today_panel, work_window  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402

NOW = datetime(2026, 10, 8, 14, 10)  # a Thursday
FRI, MON, NEXT = "2026-10-09", "2026-10-12", "2026-10-15"
ENTER = Qt.Key.Key_Return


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
    yield a
    a.timer.stop()
    for win in list(a.browse.work_windows.values()):
        win.close()
    if a.panel is not None:
        a.panel.close_panel()
        a.panel.deleteLater()
    for w in (a.wheels.window, a.window, a.browse):
        w.hide()
    a.tray.hide()
    qapp.removeNativeEventFilter(a.filter)
    conn.close()


def make(app, title: str, under: str | None = None, **fields) -> str:
    return tasks.create_task(app.ctx.conn, app.ctx.settings, title=title, at=NOW, created_by="Browse tool", parents=[under] if under else [], **fields)


@pytest.fixture
def project(app) -> str:
    """A project on Today with two tasks under it, neither with a day."""
    p = make(app, "Cooling tower repair", project=True, current_status="Fill packs chosen. The crane is the long lead.")
    make(app, "Get a crane quote", p)
    make(app, "Write the lift plan", p)
    edits.add_to_today(app.ctx.conn, app.ctx.data_root, app.ctx.fs, p, "", NOW)
    return p


def item(app, task: str) -> int:
    return next(a.id for a in Model(app.ctx.conn).today_items() if a.subject == task)


def on_today(app) -> set:
    return {a.subject for a in Model(app.ctx.conn).today_items()}


def answer(app, monkeypatch, fill=lambda d: None, press=lambda d: d.save()) -> list:
    """The window opened, filled by ``fill`` and answered by ``press``."""
    seen = []

    def run_dialog(dialog):
        seen.append(dialog)
        fill(dialog)
        press(dialog)
        return dialog.result() == dialog.DialogCode.Accepted

    monkeypatch.setattr(app.browse, "run_dialog", run_dialog)
    return seen


def row_of(d, title: str):
    return next(r for r in d.rows.values() if r.row.title == title)


@pytest.fixture
def opened(app):
    """The window on a project; closed at the end with nothing asked."""
    made = []

    def build(p: str, do=None):
        app.browse.refresh()
        v = off_today.view(app.browse.model(), p, NOW, app.ctx.settings, current.stored(app.ctx.conn))
        d = window.OffTodayDialog(app.browse, v, today_bulk.choices(NOW.date(), range(5)), off_today.in_a_week(NOW.date(), range(5)), do)
        d.show()
        d.activateWindow()
        QApplication.processEvents()
        made.append(d)
        return d

    yield build
    for d in made:
        d.ask_discard = lambda: True
        d.reject()
        d.deleteLater()


# ---- the ways in (decision 1717) ----
@pytest.mark.parametrize("n, how", [(0, "Done"), (1, "Removed")])
def test_the_views_done_and_remove_open_it(app, project, monkeypatch, n, how):
    seen = answer(app, monkeypatch)
    app.show_browse("today")
    label, do, tip = app.browse._today_closers(item(app, project), project)[n]
    assert tip == window.TIP
    do()
    assert len(seen) == 1 and project not in on_today(app)
    m = Model(app.ctx.conn)
    assert next(a for a in m.agenda if a.subject == project).how == how and m.task(project).reminder == NEXT  # Remind me, the main one


@pytest.mark.parametrize("key", [Qt.Key.Key_Space, Qt.Key.Key_Delete])
@pytest.mark.parametrize("now", [False, True])
def test_the_panels_keys_open_it_under_now_too(app, project, monkeypatch, key, now):
    if now:
        current.put(app.ctx.conn, project)
    app.today_panel_action("open")
    seen = answer(app, monkeypatch, press=lambda d: d.other.click())
    app.panel.select(next(r for r in (app.panel.now_rows if now else app.panel.rows) if r.task_id == project))
    assert panel_select.act(app.panel, app.panel.picked_row(), key, Qt.KeyboardModifier.NoModifier)
    assert len(seen) == 1 and project not in on_today(app) and project not in current.stored(app.ctx.conn)
    assert app.panel.note_label.text() == "Cooling tower repair is off Today. Nothing under it comes back by itself."
    assert not app.panel._menu_open
    app.panel.note_undo.click()
    assert project in on_today(app) and (project in current.stored(app.ctx.conn)) == now


def test_the_panel_stays_open_while_it_is_and_keeps_the_detail_when_kept(app, project, monkeypatch):
    app.today_panel_action("open")
    app.panel.hover.open_wide()
    app.panel.open_detail(item(app, project), project)
    held = []
    answer(app, monkeypatch, lambda d: held.append(app.panel._menu_open), press=lambda d: d.reject())
    app.panel.remove(item(app, project))
    assert held == [True] and not app.panel._menu_open and app.panel._detail is not None and project in on_today(app)


def test_the_panels_menu_says_what_it_does(app, project, monkeypatch):
    app.today_panel_action("open")
    tips: dict[str, str] = {}
    monkeypatch.setattr(app.panel, "run_menu", lambda menu, at: tips.update({a.text().split("\t")[0]: a.toolTip() for a in menu.actions()}))
    app.panel.row_menu(next(r for r in app.panel.rows if r.task_id == project), QPoint(0, 0))
    assert tips["Done for today"] == tips["Remove from Today"] == window.TIP


def test_the_work_windows_done_for_today_opens_it(app, project, monkeypatch):
    app.show_browse("today")
    win = work_window.open_work_window(app.browse, project)
    QApplication.processEvents()
    seen = answer(app, monkeypatch)
    win.workspace.buttons["done"].click()
    assert len(seen) == 1 and project not in on_today(app)
    assert win.status.text().startswith("Cooling tower repair is off Today.")


def test_what_mustnt_open_it(app, project, monkeypatch):
    seen = answer(app, monkeypatch)
    app.browse.close_today_item(item(app, project), "Removed")  # as a notes page's Today box does
    assert project not in on_today(app)
    task = make(app, "Rigging plan")
    closed = make(app, "Old project", project=True)
    for x in (task, closed):
        edits.add_to_today(app.ctx.conn, app.ctx.data_root, app.ctx.fs, x, "", NOW)
    app.ctx.conn.execute("UPDATE tasks SET state = 'Closed', closed = '2026-10-08' WHERE id = ?", (closed,))
    app.browse.refresh()
    for x in (task, closed):
        app.browse.close_today_item(item(app, x), "Removed", check=True)
    assert seen == [] and not {task, closed} & on_today(app)


def test_keep_on_today_changes_nothing(app, project, monkeypatch):
    app.show_browse("today")
    before = tasks.last_log(app.ctx.conn)
    seen = answer(app, monkeypatch, press=lambda d: d.cancel_button.click())
    app.browse.close_today_item(item(app, project), "Done", check=True)
    assert len(seen) == 1 and project in on_today(app) and tasks.last_log(app.ctx.conn) == before


# ---- what it shows ----
def test_its_words_and_buttons_follow_each_change(app, project, opened):
    d = opened(project)
    assert d.name.text() == "Cooling tower repair" and d.update_line.text().startswith("Fill packs chosen") and d.width() <= max(600, d.minimumWidth())
    assert d.next.words == off_today.NOTHING and d.next.none and d.commit_button.text() == "Remind me Thu 15 Oct"
    assert not d.other.isHidden() and d.cancel_button.text() == "Keep on Today"
    row = row_of(d, "Get a crane quote")
    assert row.days.word.which == "reminder"
    row.days.cell.set_value(FRI)
    assert d.next.words == "Back on Today Fri 9 Oct: Get a crane quote" and d.next.bold == "Fri 9 Oct" and not d.next.none
    assert d.commit_button.text() == "OK, off Today until Fri 9 Oct" and d.other.isHidden()
    row.set_state("Closed")
    assert d.remind and row.edit() == today_bulk.Edit(row.row.task, "Closed", {})
    row.set_state("Not started")
    row.days.cell.set_value(None)
    d.again.days.cell.set_value(MON)
    assert d.next.words == "Back on Today Mon 12 Oct: its Reminder" and d.answer()[0] == [today_bulk.Edit(project, dates={"reminder": MON})]


def test_a_task_on_today_now_is_enough(app, project, opened):
    t = make(app, "Sign the permit", project)
    edits.add_to_today(app.ctx.conn, app.ctx.data_root, app.ctx.fs, t, "", NOW)
    d = opened(project)
    assert d.next.words == "Sign the permit is on Today now" and d.commit_button.text() == "OK, off Today" and d.other.isHidden()
    assert row_of(d, "Sign the permit").words() == "on Today now"


def test_a_parked_project_has_no_reminder_to_offer(app, project, opened):
    app.ctx.conn.execute("UPDATE tasks SET state = 'Parked' WHERE id = ?", (project,))
    d = opened(project)
    assert d.again.isHidden() and d.commit_button.text() == "OK, off Today" and d.other.isHidden() and d.next.words == off_today.NOTHING_PARKED


def test_which_date_is_shown_and_changing_the_word(app, project, opened, monkeypatch):
    due = make(app, "Order the fill packs", project, due=MON)
    dead = make(app, "Permit", project, deadline=FRI)
    late = make(app, "Both", project, due=MON, reminder=NEXT)
    routine = make(app, "Weekly walkdown", project, recurrence="Weekly", reminder=FRI)
    inner = make(app, "Fan deck", project, project=True)
    d = opened(project)
    which = {r.row.task: r.days.word.which for r in d.rows.values()}
    assert (which[due], which[dead], which[late], which[routine], which[inner]) == ("due", "reminder", "reminder", "reminder", "reminder")
    assert d.rows[dead].words() == "Deadline Fri 9 Oct" and d.rows[due].words() == ""
    assert d.rows[routine].days.word.fixed and d.rows[inner].days.word.fixed and list(d.rows[inner].days.cells) == ["reminder"]
    row = d.rows[due]
    d.run_menu = lambda menu, at: next(a for a in menu.actions() if a.text() == "Reminder").trigger()
    row.days.word.click()
    assert row.days.word.which == "reminder" and row.days.cell.value is None and not d.changed()  # the other date, as it is
    assert row.words() == "Due Mon 12 Oct"
    row.days.cell.set_value(NEXT)
    row.days.pick("due")  # a day picked goes with the word
    assert row.edit().dates == {"due": NEXT} and row.days.cells["reminder"].value is None


def test_dates_tied_or_repeating_are_held(app, project, opened):
    first, tied = make(app, "Order the parts", project, due=FRI), make(app, "Fit the parts", project, due=MON)
    tasks.put_ties(app.ctx.conn, tied, {"due": Tie(first, "end", 1)}, NOW, "Browse tool")
    d = opened(project)
    d.rows[tied].days.cell.set_value(None)
    said = d.rows[tied].problem()
    assert said is not None and said.problem() == today_bulk.TIED
    d.save()
    assert d.isVisible() and d.error.text() == today_bulk.TIED


def test_a_wait_and_a_key_date_are_said(app, project, opened):
    t = make(app, "Vendor drawings", project, reminder=NEXT)
    conn = app.ctx.conn
    who = next(p for p in Model(conn).people if p != "P001")
    waits.start(conn, Model(conn), t, at="2026-10-08 09:00:00", line="Asked", on=[who], follow_up=None, via="Browse tool")
    k = make(app, "Vibration test", project)
    tasks.set_key_dates(conn, k, [tasks.KeyDateRow(None, FRI, "Vendor test")], at=NOW, via="Browse tool")
    d = opened(project)
    assert d.rows[t].words().startswith("Waiting on ") and d.rows[k].words() == "Vendor test Fri 9 Oct"


def test_a_wait_on_a_meeting_is_said(app, project, opened):
    """Release 5.345: a wait on a meeting has nobody in ``on``, and is said all the same."""
    t = make(app, "Vendor drawings", project, reminder=NEXT)
    conn = app.ctx.conn
    waits.start(conn, Model(conn), t, at="2026-10-08 09:00:00", line="Asked", on=[], follow_up=date(2026, 10, 15), via="Browse tool",
                meeting="Lift plan review", meeting_at="2026-10-15 10:00")
    assert opened(project).rows[t].words().startswith("Waiting on the meeting")


def test_the_folds_and_nothing_built_that_isnt_shown(app, project, opened):
    for n in range(20):
        make(app, f"Step {n:02}", project)
    make(app, "Repaint", project, state="Parked")
    make(app, "Old scope", project, state="Parked", reminder=FRI)
    make(app, "Kickoff", project, meeting=True, reminder=FRI)
    d = opened(project)
    assert d.no_day_fold.text() == "14 more with no day" and d.parked_fold.text() == "2 parked: they don't come back"
    assert len(d.rows) == 8 and d.next.none and all(r.row.title != "Kickoff" for r in d.rows.values())
    tall = d.height()
    d.parked_fold.click()
    assert row_of(d, "Repaint").words() == "Parked" and d.height() > tall
    row_of(d, "Old scope").set_state("In progress")  # unparked there, it comes back
    assert d.next.words == "Back on Today Fri 9 Oct: Old scope"
    d.no_day_fold.click()
    d.parked_fold.click()
    assert row_of(d, "Repaint").isHidden() and row_of(d, "Old scope").edit().state == "In progress"  # folded away, still changed


def test_the_circle_opens_the_state_menu(app, project, opened):
    d = opened(project)
    d.run_menu = lambda menu, at: next(a for a in menu.actions() if a.text().startswith("Closed")).trigger()
    row = row_of(d, "Get a crane quote")
    row.dot.click()
    assert row.state == "Closed" and not row.days.word.isEnabled() and d.changed()


def test_resting_on_a_title_shows_its_card(app, project, opened, monkeypatch):
    d = opened(project)
    spots = []
    monkeypatch.setattr(d.cards, "spot", lambda line, anchor, task: spots.append((task, anchor())))
    row = row_of(d, "Get a crane quote")
    QTest.mouseMove(row, QPoint(60, 10))
    QApplication.processEvents()
    if not spots:  # the offscreen platform may keep the move to itself
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QMouseEvent
        at = QPointF(60, 10)
        row.mouseMoveEvent(QMouseEvent(QEvent.Type.MouseMove, at, row.mapToGlobal(at), Qt.MouseButton.NoButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))
    assert spots[0][0] == row.row.task and spots[0][1] is not None


def test_a_task_tied_to_a_date_set_here_is_counted_and_says_so(app, project, opened):
    order, prep = make(app, "Order parts", project), make(app, "Prep site", project)
    tasks.put_ties(app.ctx.conn, prep, {"due": Tie(order, "end", 2, "workdays", "before")}, NOW, "Browse tool")
    d = opened(project)
    d.rows[order].days.pick("due")
    d.rows[order].days.cell.set_value("2026-10-20")
    assert d.next.words == "Back on Today Fri 16 Oct: Prep site" and d.commit_button.text() == "OK, off Today until Fri 16 Oct"
    assert d.rows[prep].words() == "Due Fri 16 Oct"
    d.rows[order].days.cell.reset()
    assert d.next.none and d.rows[prep].words() == ""


def test_a_task_or_a_step_of_the_projects_own_title_is_named(app, project, opened):
    d = opened(project)
    d.step.setText("Cooling tower repair")
    d.add.days.cell.set_value(FRI)
    assert d.next.words == "Back on Today Fri 9 Oct: Cooling tower repair"


@pytest.mark.parametrize("where", ["row", "step"])
@pytest.mark.parametrize("typed, problem", [("no such day", date_cell.CANT_READ), ("2026-10-05", today_bulk.BEFORE_TODAY)])
def test_a_date_that_cant_be_taken_goes_with_the_word(app, project, opened, where, typed, problem):
    d = opened(project)
    days = row_of(d, "Get a crane quote").days if where == "row" else d.add.days
    days.cell.open_box()
    days.cell.box.setText(typed)
    days.cell._typed(typed)
    assert days.cell.problem() == problem
    was = days.cell.shown()
    days.pick("due")
    assert days.word.which == "due" and days.cell.shown() == was and days.cell.problem() == problem and d.error.text() == problem
    assert not days.cells["reminder"].changed()
    d.save()
    assert d.isVisible() and d.error.text() == problem


# ---- the next steps (decision 1724) ----
def test_enter_adds_a_step_and_leaves_the_line_ready(app, project, opened):
    d = opened(project)
    d.step.setFocus()
    QTest.keyClicks(d.step, "Ask Dana for the pump curves")
    d.add.days.pick("due")
    d.add.days.cell.set_value(MON)
    assert d.commit_button.text() == "OK, off Today until Mon 12 Oct"  # typed and not entered counts too
    QTest.keyClick(d.step, ENTER)
    assert d.isVisible() and d.step.text() == "" and d.add.days.cell.value is None and d.step.hasFocus()
    QTest.keyClicks(d.step, "Book the crane")
    assert d.all_steps() == [off_today.Step("Ask Dana for the pump curves", due=MON), off_today.Step("Book the crane")]
    d.steps[0].cross.click()
    assert d.all_steps() == [off_today.Step("Book the crane")] and d.remind
    d.step.clear()
    QTest.keyClick(d.step, ENTER)
    assert d.isVisible() and d.steps == [] and d.error.isHidden()


def test_a_day_with_no_words_is_asked_about(app, project, opened):
    done = []
    d = opened(project, lambda *a: done.append(a) or "")
    d.add.days.cell.set_value(MON)
    d.save()
    assert d.isVisible() and d.error.text() == window.NO_WORDS and done == []


# ---- the buttons and OK (decisions 1725 and 1726) ----
def test_ok_makes_it_all_and_undo_puts_it_back(app, project, monkeypatch):
    app.show_browse("today")

    def fill(d):
        row_of(d, "Get a crane quote").days.cell.set_value(FRI)
        d.step.setText("Tell Mike")
    answer(app, monkeypatch, fill)
    told = []
    app.browse.close_today_item(item(app, project), "Done", tell=lambda text, undo: told.append((text, undo)), check=True)
    assert told[0][0] == "Cooling tower repair is off Today. Get a crane quote comes back Fri 9 Oct."
    m = Model(app.ctx.conn)
    made = next(t for t in m.tasks.values() if t.title == "Tell Mike")
    assert m.parents_of(made.id) == [project] and m.task(project).reminder is None
    told[0][1]()
    assert told[1] == ("Cooling tower repair is back on Today, as it was. The step made is discarded.", None)
    assert project in on_today(app) and Model(app.ctx.conn).task(made.id).discarded
    told[0][1]()
    assert len(told) == 2  # once


def test_take_it_off_with_no_reminder(app, project, monkeypatch):
    answer(app, monkeypatch, press=lambda d: d.other.click())
    app.browse.close_today_item(item(app, project), "Done", check=True)
    assert project not in on_today(app) and Model(app.ctx.conn).task(project).reminder is None


def test_a_refusal_is_said_there_and_changes_nothing(app, project, monkeypatch):
    said = []

    def fill(d):
        make(app, "Made meanwhile", project)

    def press(d):
        d.save()
        said.append((d.error.text(), d.result()))
    answer(app, monkeypatch, fill, press)
    app.browse.close_today_item(item(app, project), "Done", check=True)
    assert said[0][0] and said[0][1] == 0 and project in on_today(app)


def test_after_a_refusal_the_window_is_up_to_date_with_every_change_kept(app, project, monkeypatch):
    said = []
    crane, plan = (next(t.id for t in Model(app.ctx.conn).tasks.values() if t.title == x) for x in ("Get a crane quote", "Write the lift plan"))
    gone, other = make(app, "Called off", project), make(app, "Another", project)

    def fill(d):
        d.rows[crane].days.cell.set_value(FRI)
        d.rows[crane].set_state("In progress")
        d.rows[gone].days.cell.set_value(MON)
        d.step.setText("Tell Mike")
        d.add_step()
        d.step.setText("Book the crane")
        d.again.days.cell.set_value(NEXT)
        make(app, "Made meanwhile", project, due=MON)
        tasks.update_task(app.ctx.conn, app.ctx.settings, other, at=NOW, via="Browse tool", due=NEXT, title="Renamed")
        tasks.update_task(app.ctx.conn, app.ctx.settings, gone, at=NOW, via="Browse tool", state="Closed")

    def press(d):
        d.save()
        said.append((d.error.text(), d.isVisible() or d.result() == 0, project in on_today(app)))
        assert d.rows[crane].edit() == today_bulk.Edit(crane, "In progress", {"reminder": FRI}) and gone not in d.rows
        assert {x.row.title for x in d.view.lines} == {"Get a crane quote", "Write the lift plan", "Made meanwhile", "Renamed"}
        assert d.rows[other].row.title == "Renamed" and not d.rows[other].touched() and d.rows[other].words() == "Due Thu 15 Oct"
        assert d.all_steps() == [off_today.Step("Tell Mike"), off_today.Step("Book the crane")] and d.next.words == "Back on Today Fri 9 Oct: Get a crane quote"
        d.save()
    answer(app, monkeypatch, fill, press)
    app.browse.close_today_item(item(app, project), "Done", check=True)
    text, open_still, there = said[0]
    assert open_still and there and "Made meanwhile has been added" in text and "Called off isn't an open task under it any more" in text
    assert "Your change to Called off was dropped" in text and text.endswith(window.AGAIN_OK)
    m = Model(app.ctx.conn)
    assert project not in on_today(app) and (m.task(crane).reminder, m.task(crane).state, m.task(project).reminder) == (FRI, "In progress", NEXT)
    assert {t.title for t in m.tasks.values()} >= {"Tell Mike", "Book the crane"} and m.task(plan).state == "Not started"


def test_a_date_changed_elsewhere_and_here_keeps_the_one_here(app, project, monkeypatch):
    t = make(app, "Order the fill packs", project, due=MON)

    def fill(d):
        d.rows[t].days.cell.set_value(NEXT)
        tasks.update_task(app.ctx.conn, app.ctx.settings, t, at=NOW, via="Browse tool", due=FRI)

    def press(d):
        d.save()
        assert d.error.text().startswith("Order the fill packs: its Due has changed.") and d.rows[t].edit().dates == {"due": NEXT}
        assert d.rows[t].days.cell.was == FRI
        d.save()
    answer(app, monkeypatch, fill, press)
    app.browse.close_today_item(item(app, project), "Done", check=True)
    assert Model(app.ctx.conn).task(t).due == NEXT


def test_the_minutes_tick_while_its_open_doesnt_stop_it(app, project, monkeypatch):
    t = make(app, "Sign the permit", project, due=NOW.date().isoformat())

    def fill(d):
        row_of(d, "Get a crane quote").days.cell.set_value(FRI)
        edits.due_to_today(app.ctx.conn, app.ctx.data_root, app.ctx.fs, app.ctx.settings, NOW)
    answer(app, monkeypatch, fill)
    app.browse.close_today_item(item(app, project), "Done", check=True)
    assert on_today(app) >= {t} and project not in on_today(app)


def test_when_it_cant_go_on_it_says_so(app, project, monkeypatch):
    """The project itself taken off meanwhile: nothing to read again."""
    said = []

    def press(d):
        app.browse.close_today_item(item(app, project), "Removed")
        d.save()
        said.append(d.error.text())
    answer(app, monkeypatch, press=press)
    app.browse.close_today_item(item(app, project), "Done", check=True)
    assert said == [off_today.NOT_THERE.format(title="Cooling tower repair")]


def test_the_space_that_opened_it_doesnt_answer_it(app, project, opened):
    done = []
    d = opened(project, lambda *a: done.append(a) or "no")
    button = d.commit_button
    assert button.hasFocus()
    QTest.keyClick(button, Qt.Key.Key_Space)
    held = [QKeyEvent(t, k, Qt.KeyboardModifier.NoModifier, x, True) for k, x in ((Qt.Key.Key_Space, " "), (ENTER, "\r"))
            for t in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease)]
    for e in held:
        QApplication.sendEvent(button, e)
    assert done == []
    QTest.keyClick(button, ENTER)
    assert len(done) == 1  # Enter answers at once
    d.step.setFocus()
    button.setFocus()
    for e in held:
        QApplication.sendEvent(button, e)
    assert len(done) == 1  # held is never a press
    QTest.keyClick(button, Qt.Key.Key_Space)
    assert len(done) == 2


def test_its_own_reminder_must_be_after_today(app, project, opened):
    d = opened(project)
    d.again.days.cell.set_value(NOW.date().isoformat())
    d.save()
    assert d.isVisible() and d.error.text() == off_today.AFTER_TODAY


def test_ctrl_enter_is_the_main_button_and_esc_asks_only_when_changed(app, project, opened):
    done = []
    d = opened(project, lambda *a: done.append(a) or "no")
    QTest.keyClick(d, ENTER, Qt.KeyboardModifier.ControlModifier)
    assert done == [([today_bulk.Edit(project, dates={"reminder": NEXT})], [])] and d.error.text() == "no"
    asked = []
    d.ask_discard = lambda: asked.append(1) or False
    d.step.setText("x")
    QTest.keyClick(d, Qt.Key.Key_Escape)
    assert asked == [1] and d.isVisible()
    d.step.clear()
    QTest.keyClick(d, Qt.Key.Key_Escape)
    assert asked == [1] and not d.isVisible()


def test_a_day_only_just_reached_changes_the_button_before_its_pressed(app, project, opened):
    """The arrows' line is taken at OK: when that changes what the button does, its new words come first."""
    done = []
    d = opened(project, lambda *a: done.append(a) or "")
    cell = row_of(d, "Get a crane quote").days.cell
    cell.open_box()
    QTest.keyClick(cell.box, Qt.Key.Key_Down)
    d.save()
    assert done == [] and d.commit_button.text().startswith("OK, off Today until ")
    d.save()
    assert len(done) == 1 and done[0][0][0].task == row_of(d, "Get a crane quote").row.task


def test_only_one_date_is_open_and_the_keyboard_goes_down_the_window(app, project, opened):
    d = opened(project)
    a, b = (row_of(d, x).days.cell for x in ("Get a crane quote", "Write the lift plan"))
    a.open_box()
    b.open_box()
    assert a.box is None and d.open_cell() is b
    b.close_box()
    row_of(d, "Get a crane quote").dot.setFocus()
    seen = []
    for _ in range(12):
        seen.append(QApplication.focusWidget())
        QTest.keyClick(QApplication.focusWidget(), Qt.Key.Key_Tab)
    assert any(a.isAncestorOf(x) or x is a for x in seen)  # opened as Tab reached it, its box has the keyboard
    order = [row_of(d, "Get a crane quote").days.word, row_of(d, "Write the lift plan").dot, d.step, d.commit_button]
    at = [seen.index(x) for x in order]
    assert at == sorted(at)


def test_a_project_on_now_but_not_on_today_does_nothing_on_space(app, project, monkeypatch):
    """As before 5.342: Space and Delete there need the project on Today."""
    seen = answer(app, monkeypatch)
    app.browse.close_today_item(item(app, project), "Removed")
    current.put(app.ctx.conn, project)
    app.today_panel_action("open")
    app.panel.select(next(r for r in app.panel.now_rows if r.task_id == project))
    panel_select.act(app.panel, app.panel.picked_row(), Qt.Key.Key_Space, Qt.KeyboardModifier.NoModifier)
    assert seen == [] and project in current.stored(app.ctx.conn)


@pytest.mark.parametrize("remind", [True, False])
def test_every_button_fits_at_its_narrowest(app, project, opened, remind):
    d = opened(project)
    if not remind:
        row_of(d, "Get a crane quote").days.cell.set_value("2027-10-13")
    d.resize(480, d.height())
    QApplication.processEvents()
    shown = [b for b in (d.cancel_button, d.other, d.commit_button) if not b.isHidden()]
    assert d.width() >= 480 and len(shown) == (3 if remind else 2)  # the tests' fonts are wide, so wider than that here
    for b in shown:
        assert b.width() >= b.sizeHint().width() and d.rect().contains(b.geometry())
    assert all(a.geometry().right() < b.geometry().left() for a, b in zip(shown, shown[1:]))
