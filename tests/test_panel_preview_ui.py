"""One panel preview (release 5.230, the design workspace's ``docs/mods/views-standard-plan.md``, decisions 958 and 1015):
the Today side panel's detail is the task page, the browse window's ``TaskPane`` in its narrow form, under the panel's own
bar, driven offscreen over the sample data."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, QPoint, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QSystemTrayIcon  # noqa: E402

from docrepo import capacity, db, detail, edits, hotkey, prompts  # noqa: E402
from docrepo.app import CaptureApp  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.sample import load_sample  # noqa: E402
from docrepo.ui import panel_detail, task_open, today_panel  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.task_header import NARROW_OPEN, OPEN_BY_DEFAULT  # noqa: E402

NOW = datetime(2026, 10, 8, 14, 10)
#: A made-up task with subtasks, emails and files in the sample, and one of its subtasks.
PARENT, SUBTASK = "T000001", "T000008"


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
    monkeypatch.setattr(task_open, "shift_held", lambda: False)
    a = CaptureApp(qapp, ctx)
    yield a
    for win in list(a.browse.work_windows.values()):
        win.close()  # its notes saved
    if a.panel is not None:
        a.panel.close_panel()
        a.panel.preview.hide()
        a.panel.deleteLater()
    for w in (a.wheels.window, a.window, a.browse):
        w.hide()
    a.tray.hide()
    qapp.removeNativeEventFilter(a.filter)
    conn.close()


@pytest.fixture
def panel(app):
    app.today_panel_action("open")
    panel = app.panel
    panel._check_full_screen()
    assert panel.isVisible()
    return panel


def put_on_today(app, task=PARENT) -> None:
    edits.add_to_today(app.ctx.conn, app.ctx.data_root, app.ctx.fs, task, "", NOW)
    app.browse.refresh(render=False)


def open_task(panel, task=PARENT):
    """The detail on ``task``'s Today row, laid out at the panel's width."""
    panel.refresh()
    panel.open_detail(next(r for r in panel.rows if r.task_id == task).item_id)
    panel.place_window(animate=False)  # at the detail's width now, not after its 100 ms
    QApplication.processEvents()
    return panel.side.pane


def key(widget, k, modifiers=Qt.KeyboardModifier.NoModifier) -> None:
    QApplication.sendEvent(widget, QKeyEvent(QEvent.Type.KeyPress, k, modifiers))


def shown_groups(pane) -> set[str]:
    return {k for k, g in pane.header.groups.items() if g.present}


def test_it_isnt_built_until_a_tasks_detail_opens(app, panel):
    """Drawn when the detail opens, never at rest or widened (decision 1015), so the panel's own draw keeps its budget."""
    put_on_today(app)
    panel.refresh()
    panel.hover.open_wide()
    panel._update_state()
    panel.refresh()
    assert panel.side is None and app.browse.note_panes() == [app.browse.task_pane]
    pane = open_task(panel)
    assert pane.narrow and pane.task_id == PARENT and panel.stack.currentIndex() == 1
    assert app.browse.note_panes()[-1] is pane  # the browse window's Save saves it, and a save elsewhere reloads it


def test_the_same_sections_as_the_page_in_one_column(app, panel, monkeypatch):
    widths = []
    grid = detail.Pages.facts_grid
    monkeypatch.setattr(detail.Pages, "facts_grid", lambda self, t, width=600: widths.append(width) or grid(self, t, width))
    put_on_today(app)
    pane = open_task(panel)
    title = Model(app.ctx.conn).task(PARENT).title
    assert title in panel.detail_text() and "Notes" in panel.detail_text()
    app.browse.show_browse(task=PARENT)
    QApplication.processEvents()
    page = app.browse.task_pane
    assert page.task_id == PARENT
    assert shown_groups(pane) == shown_groups(page) >= {"subtasks", "emails", "files", "details"}
    assert pane.notes.toPlainText() == page.notes.toPlainText()
    assert widths and all(w < detail.SIDE_BY_SIDE for w in widths[:1])  # the panel's draw came first: one column
    panel._wide = "700"  # widened past the grid's two columns, it's still one
    panel._update_state()
    widths.clear()
    panel.side.redraw()
    assert widths == [pane.parts_width()] and pane.parts_width() < detail.SIDE_BY_SIDE
    # Folded at first but Key dates and Subtasks; the page opens more (its own defaults), Captures and summaries folded.
    assert {k for k, g in pane.header.groups.items() if g.present and g.is_open} == shown_groups(pane) & NARROW_OPEN
    assert {k for k, g in page.header.groups.items() if g.present and g.is_open} == shown_groups(page) & OPEN_BY_DEFAULT
    assert not pane.history.is_open and pane.header.card.isVisibleTo(pane) and not getattr(pane.header.card, "entry", False)


def test_it_lays_out_in_one_column_at_the_detail_width(app, panel):
    """By structure, not pixels (offscreen Qt has no fonts to measure): at the detail's width the page is one column, its
    facts one under the other, no rail beside it, the pane as wide as the panel less its edges, never scrolled sideways."""
    put_on_today(app)
    pane = open_task(panel)
    assert panel.width() == panel.target_width() == panel.settings.detail_width
    assert pane.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff and pane.widgetResizable()
    assert not pane.top.isVisibleTo(pane)  # no rail
    parts = app.browse.pages().task_parts(PARENT, panel.side.state, pane.parts_width())
    assert 'width="50%"' not in parts["head"]  # the facts grid's two columns
    assert pane.width() <= panel.width()


def test_its_notes_are_edited_and_saved(app, panel):
    put_on_today(app)
    pane = open_task(panel)
    notes = pane.notes
    notes.setFocus()
    cursor = notes.textCursor()
    cursor.movePosition(cursor.MoveOperation.End)
    notes.setTextCursor(cursor)
    QTest.keyClicks(notes, " Made-up note typed in the side panel.")
    app.browse.save_open_notes()  # the browse window's Save saves it, as one of its note_panes
    assert "Made-up note typed in the side panel." in Model(app.ctx.conn).pages[PARENT]
    assert pane.saved.text().startswith("Saved")


def test_a_save_elsewhere_reloads_it(app, panel):
    put_on_today(app)
    pane = open_task(panel)
    b = app.browse
    b.show_browse(task=PARENT)
    QApplication.processEvents()
    page = b.task_pane.notes
    cursor = page.textCursor()
    cursor.movePosition(cursor.MoveOperation.End)
    page.setTextCursor(cursor)
    page.insertPlainText(" A made-up line from the task page.")
    page.save_now()
    assert "A made-up line from the task page." in pane.notes.toPlainText()


def test_a_subtasks_link_shows_it_and_back_returns(app, panel):
    put_on_today(app)
    pane = open_task(panel)
    m = Model(app.ctx.conn)
    body = pane.header.groups["subtasks"].body
    body.anchorClicked.emit(QUrl(f"task:{SUBTASK}"))  # a click on the subtask's link
    assert panel.detail_id() == ("task", None, SUBTASK) and pane.task_id == SUBTASK
    assert m.task(SUBTASK).title in panel.detail_text() and panel.stack.currentIndex() == 1
    shown = {k for k, b in panel.detail_buttons.items() if b.isVisibleTo(panel)}
    assert shown == {"back", "add", "edit", "browse"}  # off Today: Add to Today
    panel.detail_buttons["back"].click()
    assert panel.detail_id()[2] == PARENT and pane.task_id == PARENT
    body.anchorClicked.emit(QUrl(f"task:{SUBTASK}"))
    key(panel, Qt.Key.Key_Escape)  # Esc is Back too
    assert panel.detail_id()[2] == PARENT
    key(panel, Qt.Key.Key_Escape)
    assert panel.detail_id() is None and panel.stack.currentIndex() == 0 and pane.task_id is None


def test_a_followed_task_taken_off_today_goes_back(app, panel):
    """Remove on a task followed to, while it's on Today: off Today, and the detail goes back to the one before."""
    put_on_today(app)
    put_on_today(app, SUBTASK)
    pane = open_task(panel)
    pane.header.groups["subtasks"].body.anchorClicked.emit(QUrl(f"task:{SUBTASK}"))
    kind, item, task = panel.detail_id()
    assert task == SUBTASK and item is not None and panel.detail_buttons["remove"].isVisibleTo(panel)
    panel.detail_buttons["remove"].click()
    assert panel.detail_id()[2] == PARENT and panel.stack.currentIndex() == 1 and pane.task_id == PARENT
    assert not any(a.id == item for a in Model(app.ctx.conn).today_items())


def test_other_links_go_to_the_browse_window(app, panel, monkeypatch):
    put_on_today(app)
    pane = open_task(panel)
    seen = []
    monkeypatch.setattr(app.browse, "on_link", lambda url: seen.append(url.toString()))
    pane.header.groups["files"].body.anchorClicked.emit(QUrl("openurl:https%3A%2F%2Fexample.com%2Fspec"))
    assert seen == ["openurl:https%3A%2F%2Fexample.com%2Fspec"] and panel.detail_id()[2] == PARENT


def test_a_circle_opens_the_state_menu_and_a_right_click_the_tile_menu(app, panel, monkeypatch):
    """A circle (``state:``) opens the state menu; a right-click on a task's link is the tile's menu, for that task (5.228's
    row 9: any link opened the detail's own task, and Qt's plain menu showed)."""
    put_on_today(app)
    pane = open_task(panel)
    menus = []

    def run(menu, at):
        menus.append(([a.text().split("\t")[0] for a in menu.actions()], panel._menu_open))

    monkeypatch.setattr(app.browse, "run_menu", run)
    monkeypatch.setattr(panel, "run_menu", run)
    body = pane.header.groups["subtasks"].body
    body.anchorClicked.emit(QUrl(f"state:{SUBTASK}"))
    states, held = menus[-1]
    assert "In progress" in states and held  # the state menu, the panel kept wide while it's open
    assert panel.detail_id()[2] == PARENT  # the circle didn't follow the link
    assert body.link_menu(f"task:{SUBTASK}", QPoint(0, 0))
    lines, held = menus[-1]
    assert lines[:2] == ["Open its work window", "Open its page"] and "Work on it" in lines and held


def test_open_follows_settings(app, panel, monkeypatch):
    from docrepo.ui import workspace as workspace_ui

    put_on_today(app)
    open_task(panel)
    assert panel.detail_buttons["browse"].text() == "Open"
    panel.detail_buttons["browse"].click()
    w = workspace_ui.opened(app.browse, PARENT)
    assert w is not None and w.window().isVisible()  # its work window, as Open a task in says to start
    monkeypatch.setattr(app.ctx.settings, "open_tasks_in", task_open.PAGE)
    app.browse.hide()
    panel.detail_buttons["browse"].click()
    assert app.browse.isVisible() and app.browse.sel == ("task", PARENT)  # its page, once Settings says so
    app.browse.hide()
    monkeypatch.setattr(task_open, "shift_held", lambda: True)
    panel.detail_buttons["browse"].click()
    assert not app.browse.isVisible()  # Shift: the other one, its work window again


def test_a_note_on_today_still_shows_its_words(app, panel):
    edits.add_to_today(app.ctx.conn, app.ctx.data_root, app.ctx.fs, None, "Sign the sheets", NOW)
    app.browse.refresh(render=False)
    put_on_today(app)
    pane = open_task(panel)  # a task's first, so the page is built and then put away
    note = next(r for r in panel.rows if r.title == "Sign the sheets")
    panel.open_detail(note.item_id)
    assert panel.detail_text() == "Sign the sheets" and not pane.isVisibleTo(panel) and pane.task_id is None
    shown = {k for k, b in panel.detail_buttons.items() if b.isVisibleTo(panel)}
    assert shown == {"back", "done", "remove", "edit", "make"}


def test_the_folds_are_shared_with_the_page(app, panel):
    put_on_today(app)
    pane = open_task(panel)
    groups = pane.header.groups
    assert not groups["emails"].is_open and groups["subtasks"].is_open  # the narrow form's own defaults
    groups["emails"].toggle()  # opened here: kept for the task
    groups["subtasks"].toggle()  # folded here
    b = app.browse
    assert b._page_folds(PARENT)["emails"] is True and b._page_folds(PARENT)["subtasks"] is False
    b.show_browse(task=PARENT)
    QApplication.processEvents()
    page = b.task_pane.header.groups
    assert page["emails"].is_open and not page["subtasks"].is_open  # the page reads what the panel kept
    page["files"].toggle()  # opened on the page
    b.task_pane.header.set_log_open(True, emit=True)  # the status block's History, kept as "status_log"
    panel.close_detail()
    pane = open_task(panel)
    assert pane.header.groups["files"].is_open and pane.header.card.log_open
    assert pane.header.groups["emails"].is_open and not pane.header.groups["subtasks"].is_open


def test_typing_in_its_notes_never_fires_the_panels_keys(app, panel):
    """Space typed in the notes is a space, never Done; a letter isn't W or M; Delete isn't Remove. Esc saves the notes
    and gives the keyboard back to the panel, the page staying; the next Esc goes back."""
    put_on_today(app)
    panel.take_keyboard()
    key(panel, Qt.Key.Key_Return)  # Enter: the detail
    pane = panel.side.pane
    QApplication.processEvents()
    item = panel.detail_id()[1]
    assert item is not None and panel._takes_keyboard(pane.notes.viewport())
    assert not panel._takes_keyboard(pane.header.groups["subtasks"].button)  # a section's head leaves the keyboard where it is
    pane.notes.setFocus()
    cursor = pane.notes.textCursor()
    cursor.movePosition(cursor.MoveOperation.End)
    pane.notes.setTextCursor(cursor)
    QTest.keyClicks(pane.notes, " wm ")
    QTest.keyClick(pane.notes, Qt.Key.Key_Space)
    assert panel.page_has_keyboard()
    for k in (Qt.Key.Key_Space, Qt.Key.Key_Delete, Qt.Key.Key_W, Qt.Key.Key_M, Qt.Key.Key_Return):
        key(panel, k)  # as if the notes had left it to the panel
    on_today = [a.id for a in Model(app.ctx.conn).today_items()]
    form = getattr(app.wheels, "_log_progress", None)
    assert item in on_today and (form is None or not form.isVisible()) and panel.detail_id()[1] == item
    assert not panel.browse.work_windows  # W opened no work window
    key(panel, Qt.Key.Key_Escape)  # out of the notes: saved, the page still showing
    assert not panel.page_has_keyboard() and panel.detail_id()[1] == item
    assert "meeting. wm" in Model(app.ctx.conn).pages[PARENT]  # typed at its end; the save trims the last space
    key(panel, Qt.Key.Key_Escape)
    assert panel.detail_id() is None and panel.stack.currentIndex() == 0


def test_a_task_link_at_rest_shows_its_card_beside_the_panel(app, panel, monkeypatch):
    put_on_today(app)
    pane = open_task(panel)
    shown = []
    monkeypatch.setattr(panel.preview, "show_for", lambda anchor, task, side=None, note="": shown.append((anchor(), task, side)))
    view = pane.header.groups["subtasks"].body
    assert view.task_cards is panel.side.cards
    view.task_cards.spot(view, lambda: view.geometry(), SUBTASK)
    rect, task, side = shown[-1]
    assert task == SUBTASK and side == panel.card_side() and rect.width() == panel.width() and rect.x() == panel.x()


def test_its_card_and_page_go_with_the_detail(app, panel):
    put_on_today(app)
    open_task(panel)
    assert isinstance(panel.side, panel_detail.PanelDetail)
    panel.close_detail()
    assert not panel.side.pane.isVisibleTo(panel) and panel.side.cards.source is None
