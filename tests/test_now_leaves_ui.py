"""A closed task leaves Now at once, on screen too (release 5.327, the design workspace's
docs/mods/email-notes-2026-12-29-plan.md, decision 1611): whichever way it's closed, whether the browse window has never
been shown, is showing another view or is showing Today, the side panel, the work window's bar and the Today view all have
it off Now. And so does putting it down, whichever way (decision 1610), its Undo putting it back at its old place. Offscreen, over made-up sample data."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import date, datetime  # noqa: E402
from types import SimpleNamespace  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication, QSystemTrayIcon  # noqa: E402

from docrepo import capacity, current, db, edits, hotkey, outlook, prompts  # noqa: E402
from docrepo.app import CaptureApp  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.sample import load_sample  # noqa: E402
from docrepo.save import CaptureDraft, save_capture  # noqa: E402
from docrepo.ui import current_ui, log_progress, t_mails, task_open, today_panel, workspace  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.tree_view import NOW_ROLE  # noqa: E402

NOW = datetime(2026, 10, 8, 14, 10)
RIGGING, HOLIDAY, MIKE = "T000012", "T000016", "P004"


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
    monkeypatch.setattr(hotkey, "register", lambda *a: True)
    monkeypatch.setattr(hotkey, "unregister", lambda *a: None)
    monkeypatch.setattr(QSystemTrayIcon, "showMessage", lambda *a, **k: None)
    monkeypatch.setattr(today_panel, "_full_screen_candidates", lambda own: [])
    monkeypatch.setattr(task_open, "shift_held", lambda: False)
    monkeypatch.setattr(log_progress, "HOLD_SECONDS", 0)
    a = CaptureApp(qapp, AppContext(conn, data_root, fs, settings, now=lambda: NOW))
    yield a
    for win in list(a.browse.work_windows.values()):
        win.close()  # its notes saved
    if a.panel is not None:
        a.panel.close_panel()
        a.panel.deleteLater()
    for w in (a.wheels.window, a.window, a.browse):
        w.hide()
    a.tray.hide()
    qapp.removeNativeEventFilter(a.filter)
    conn.close()


@pytest.fixture(params=["never shown", "another view", "Today"])
def working(app, request):
    """Two tasks on Now and on Today, the first in its work window, the side panel open, and the browse window as named."""
    ctx = app.ctx
    for task in (HOLIDAY, RIGGING):
        edits.add_to_today(ctx.conn, ctx.data_root, ctx.fs, task, "", NOW)
    if request.param != "never shown":
        app.show_browse("today" if request.param == "Today" else "tasks")
    app.today_panel_action("open")
    current_ui.work_on(app.browse, HOLIDAY)
    current_ui.work_on(app.browse, RIGGING)
    assert on_now(app) == [RIGGING, HOLIDAY] and app.browse.work_windows[RIGGING].workspace.current_button.isChecked()
    return app


def on_now(app) -> list[str]:
    return [r.task_id for r in app.panel.now_rows]


def off_now_everywhere(app) -> bool:
    """Off Now where it's kept, in the side panel, on its work window's bar and in the Today view when that's showing."""
    toggle = app.browse.work_windows[RIGGING].workspace.current_button
    view_first = [i.data(0, 0x0100) for i in app.browse.tree.items() if i.data(0, NOW_ROLE)] if app.browse.view == "today" and app.browse.isVisible() else []
    assert current.listed(app.ctx.conn, Model(app.ctx.conn)) == [HOLIDAY]
    assert on_now(app) == [HOLIDAY]
    assert not toggle.isChecked() and toggle.text() == current_ui.WORK_ON_THIS
    assert len(view_first) <= 1 and RIGGING not in str(view_first)
    return True


def log_it(app, state: str) -> None:
    lp = app.wheels._log_progress
    lp.pick_state(state)
    if state == "Waiting":
        lp.form.people = [MIKE]
        lp.form.render(lp.model())
    lp.line.setText("Crane booked for Tuesday")
    lp.submit()
    assert not lp.isVisible()


def by_hotkey(app) -> None:
    app.wheels.log_progress()
    assert app.wheels._log_progress.task == RIGGING  # the current task (decision 830)
    log_it(app, "Closed")


def by_panel_tick(app) -> None:
    app.panel.done(app.panel.now_row.item_id)
    log_it(app, "Closed")


def by_work_window_card(app) -> None:
    ws = app.browse.work_windows[RIGGING].workspace
    ws.card.set_more(True)
    ws._card_more(True)
    ws.card_form.pick_state("Closed")
    ws.card_form.line.setText("Crane booked for Tuesday")
    ws._log_card()


def by_panel_state(app) -> None:
    app.browse.run_menu = lambda menu, at: next(a for a in menu.actions() if a.text().startswith("Closed")).trigger()
    app.panel.state_clicked(app.panel.now_row)


def by_state_menu(app) -> None:
    app.browse.set_state(RIGGING, "Closed")


def by_update_capture(app) -> None:
    ctx = app.ctx
    app.browse.capture_saved(save_capture(ctx.conn, ctx.data_root, ctx.fs, ctx.settings, CaptureDraft(
        content="Crane booked for Tuesday", task=RIGGING, types={"update"}, update={"state": "Closed"}), NOW))


@pytest.mark.parametrize("route", [by_hotkey, by_panel_tick, by_work_window_card, by_panel_state, by_state_menu, by_update_capture])
def test_a_closed_task_leaves_now_on_screen_at_once(working, route):
    route(working)
    assert off_now_everywhere(working)


def test_a_wait_logged_takes_it_off_now_on_screen_and_it_stays_on_today(working):
    working.wheels.log_progress()
    log_it(working, "Waiting")
    assert off_now_everywhere(working)
    assert RIGGING in [r.task_id for r in working.panel.rows]  # back in its band, with its hourglass


# ---- put down, whichever way (decision 1610) ----
def _item(app) -> int:
    return next(a.id for a in Model(app.ctx.conn).today_items() if a.subject == RIGGING)


def by_done_for_today(app) -> None:
    app.browse.work_windows[RIGGING].workspace.done_for_today()


def by_later(app) -> None:
    app.browse.do_later(RIGGING, day=date(2026, 10, 12), item_id=_item(app))


def by_parked(app) -> None:
    app.browse.set_state(RIGGING, "Parked")


def by_parked_update(app) -> None:
    _save_update(app, update={"state": "Parked"})


def by_waiting_update(app) -> None:
    _save_update(app, update={"state": "In progress"}, waiting_on=[MIKE])


def by_ask_for_update(app) -> None:
    ctx = app.ctx
    app.monkeypatch.setattr(outlook, "ask_t_mail", lambda *a: SimpleNamespace(
        opened=SimpleNamespace(index="", entry_id="", store_id="", subject="", topic=""), to_filled=True, words=True))
    ctx.conn.execute("DELETE FROM task_people WHERE task = ?", (RIGGING,))
    ctx.conn.execute("INSERT INTO task_people (task, person, role) VALUES (?, ?, 'assignee')", (RIGGING, MIKE))
    ctx.conn.commit()
    app.browse.refresh()
    t_mails.ask_for_update(app.browse, RIGGING)


def _save_update(app, **more) -> None:
    ctx = app.ctx
    app.browse.capture_saved(save_capture(ctx.conn, ctx.data_root, ctx.fs, ctx.settings, CaptureDraft(
        content="Crane booked for Tuesday", task=RIGGING, types={"update"}, **more), NOW))


@pytest.mark.parametrize("route", [by_done_for_today, by_later, by_parked, by_parked_update, by_waiting_update, by_ask_for_update])
def test_put_down_it_leaves_now_on_screen_at_once(working, monkeypatch, route):
    working.monkeypatch = monkeypatch
    route(working)
    assert off_now_everywhere(working)


@pytest.mark.parametrize("route", [by_done_for_today, by_later, by_parked, by_state_menu])
def test_undo_puts_it_back_at_its_old_place(working, monkeypatch, route):
    undos = []
    monkeypatch.setattr(working.browse, "say_undo", lambda text, undo: undos.append(undo))
    current_ui.move_on_now(working.browse, RIGGING, to="bottom")
    if route is by_done_for_today:
        working.browse.close_today_item(_item(working), "Done")
    else:
        route(working)
    assert on_now(working) == [HOLIDAY]
    undos[-1]()
    assert current.stored(working.ctx.conn) == on_now(working) == [HOLIDAY, RIGGING]
    assert working.browse.work_windows[RIGGING].workspace.current_button.isChecked()


def test_remove_from_today_leaves_it_on_now(working):
    working.browse.close_today_item(_item(working), "Removed")
    assert on_now(working) == [RIGGING, HOLIDAY]


def _parent(app) -> str:
    m = Model(app.ctx.conn)
    return next(x for x in m.parents_of(RIGGING) if not m.task(x).collection)


def test_closing_a_subtask_leaves_its_parent_on_now(working):
    parent = _parent(working)
    current_ui.work_on(working.browse, parent)
    by_state_menu(working)
    assert on_now(working) == [parent, HOLIDAY]


@pytest.mark.parametrize("route", [by_hotkey, by_state_menu, by_update_capture, by_later, by_waiting_update])
def test_a_parents_window_with_it_picked_shows_it_off_now_too(working, route):
    parent = _parent(working)
    workspace.open_workspace(working.browse, parent)
    ws = working.browse.work_windows[parent].workspace
    ws.picked = RIGGING
    ws.render()
    assert ws.acting == RIGGING and ws.current_button.isChecked()
    route(working)
    assert on_now(working) == [HOLIDAY] and not (ws.acting == RIGGING and ws.current_button.isChecked())
