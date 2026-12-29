"""The work window (release 5.227, the design workspace's ``docs/mods/work-window-plan.md``, decisions 965 to 968 and 1004 to
1008), driven offscreen over the sample data with the made-up work of ``workspace_example``: one window per task, brought
forward when it's opened again; where it opens and that it's kept; its own line and Undo; its keys on its own task, never
the browse window's selection; staying current as the model changes, and closing when its task is discarded; its title;
and the words that name it (decision 970)."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, QPoint, QRect, QSize, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent, QKeySequence, QShortcut  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

from docrepo import db, edits  # noqa: E402
from docrepo import workspace as ws  # noqa: E402
from docrepo.config import OPEN_TASKS_IN, Settings  # noqa: E402
from docrepo.save import SaveResult  # noqa: E402
from docrepo.ui import keymap, work_window  # noqa: E402
from docrepo.ui import workspace as workspace_ui  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from workspace_example import AT, make  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def setup(qapp, sample_root):
    conn, root, fs = sample_root
    work = make(conn, root, fs)
    edits.add_to_today(conn, root, fs, work.crane, "", AT)
    ctx = AppContext(conn, root, fs, Settings(me="P001"), now=lambda: AT)
    capture = CaptureWindow(ctx)
    browse = BrowseWindow(ctx, capture)
    browse.confirm = lambda title, text: True
    browse.show_browse()
    browse.resize(1500, 900)
    browse.set_view("today")
    yield browse, work
    for win in list(browse.work_windows.values()):
        win.close()
    capture.deleteLater()
    browse.deleteLater()


def settle() -> None:
    for _ in range(5):
        QApplication.processEvents()


def open_(browse, task_id: str) -> work_window.WorkWindow:
    win = work_window.open_work_window(browse, task_id)
    settle()
    return win


def shortcut(win, keys: str) -> QShortcut:
    return next(s for s in win.findChildren(QShortcut) if s.key() == QKeySequence(keys))


# ---- one per task (decisions 965 and 966) ----
def test_one_window_per_task_brought_forward_when_opened_again(setup):
    browse, work = setup
    win = open_(browse, work.crane)
    assert win.isWindow() and win.isVisible() and win.objectName() == "browse" and win.windowTitle() == "Work · Crane for the fan lift"
    assert browse.work_windows == {work.crane: win} and browse.workspaces() == [win.workspace]
    win.workspace.pick(work.rig)
    again = open_(browse, work.crane)
    assert again is win and len(browse.work_windows) == 1 and win.workspace.picked == work.rig  # as it was left
    other = open_(browse, work.rig)
    assert other is not win and list(browse.work_windows) == [work.crane, work.rig]
    assert workspace_ui.opened(browse).here == work.rig and workspace_ui.opened(browse, work.crane) is win.workspace
    open_(browse, work.crane)
    assert workspace_ui.opened(browse) is win.workspace  # brought forward: the last one now


def test_a_discarded_task_has_no_window(setup):
    browse, work = setup
    edits.discard_task(browse.conn, browse.ctx.data_root, browse.ctx.fs, browse.ctx.settings, work.rig, "made up", AT)
    assert work_window.open_work_window(browse, work.rig) is None and browse.work_windows == {}


def test_the_browse_window_is_left_as_it_was(setup):
    browse, work = setup
    browse.select("task", work.project)
    before = (browse.view, browse.sel, browse.geometry(), browse.windowState())
    open_(browse, work.crane)
    assert (browse.view, browse.sel, browse.geometry(), browse.windowState()) == before  # never maximised (771 retires)
    assert browse.middle.isVisible() and browse.detail.isVisible()  # nothing hidden (682 retires)


def test_it_opens_with_the_browse_window_hidden_and_leaves_it_hidden(setup):
    browse, work = setup
    browse.hide()
    win = open_(browse, work.crane)
    assert win.isVisible() and not browse.isVisible()
    assert win.status.text() == "Gathered from 3 pages: this task, 1 under it and 1 above it. Esc closes it."


# ---- where it opens (decision 967) ----
def test_the_first_time_it_is_1280_by_860_centred(setup):
    browse, work = setup
    win = open_(browse, work.crane)
    area = work_window._screen_area(win.geometry().center())
    # 1280 x 860, or the monitor's size when that's smaller; never narrower than its bar (offscreen, the test screen is 800
    # px square and its fonts are wide).
    width = max(min(1280, area.width()), win.minimumSizeHint().width())
    assert win.size() == QSize(width, min(860, area.height())) and not win.isMaximized()
    assert win.x() == area.x() + max(0, (area.width() - width) // 2) and win.y() >= area.y()
    assert win.workspace.title.wordWrap() and win.workspace.facts.wordWrap()  # a long title never widens it


def test_its_size_and_place_are_kept_and_restored(setup):
    browse, work = setup
    win = open_(browse, work.crane)
    width = win.minimumSizeHint().width() + 20  # wider than its bar needs; offscreen, wider than the test screen too
    win.setGeometry(QRect(70, 60, width, 400))
    settle()
    win.close()
    settle()
    assert browse.work_windows == {} and db.get_state(browse.conn, work_window.GEOMETRY_KEY)
    win = open_(browse, work.rig)  # one size kept for every task's window
    # Its height and top as kept; Qt keeps a window on its screen, and the offscreen one is 800 px wide, so its width and
    # left give way there.
    assert win.height() == 400 and abs(win.y() - 60) <= 4 and not win.isMaximized()  # within its frame offscreen


def test_a_second_window_sits_32_px_down_and_right_of_the_last(setup, monkeypatch):
    browse, work = setup
    monkeypatch.setattr(work_window, "_screen_area", lambda at: QRect(0, 0, 6000, 4000))  # a monitor they all fit on
    first = open_(browse, work.crane)
    second = open_(browse, work.rig)
    third = open_(browse, work.outage)
    assert second.pos() == first.pos() + QPoint(32, 32) and third.pos() == second.pos() + QPoint(32, 32)
    second.close()
    settle()
    fourth = open_(browse, work.project)  # after the last one opened that's still open
    assert fourth.pos() == third.pos() + QPoint(32, 32)
    monkeypatch.setattr(work_window, "_screen_area", lambda at: QRect(0, 0, fourth.frameGeometry().right() + 10, 4000))
    fifth = open_(browse, work.survey)  # it wouldn't fit beside the last: back to the monitor's top left
    assert fifth.pos() == QPoint(32, 32)


# ---- its own line (decision 1006) ----
def test_its_line_takes_its_words_and_undo_works_there(setup):
    browse, work = setup
    browse.say("")
    win = open_(browse, work.crane)
    w = win.workspace
    w.on_link(f"gotit:{work.crane}")  # the status card's Got it
    assert win.status.text() == "Crane for the fan lift isn't waiting any more; its follow-up is gone."
    w.card.box.setText("Mike has the quote")
    QApplication.sendEvent(w.card.box, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier))
    assert browse.model().task(work.crane).current_status == "Mike has the quote"
    assert win.toast.offers_undo() and win.status.text().startswith("Kept as an update on Crane for the fan lift")
    win.toast.undo.click()
    assert browse.model().task(work.crane).current_status == "Asked Mike for the crane vendor's quote"
    assert "Got it" not in browse.status.text() and "Kept as an update" not in browse.status.text()


# ---- its keys (decision 968) ----
def test_its_letters_act_on_its_task_and_leave_the_browse_selection(setup, monkeypatch):
    browse, work = setup
    browse.select("task", work.project)
    opened: list = []
    monkeypatch.setattr(browse, "open_capture", lambda **options: opened.append(options))
    win = open_(browse, work.crane)
    win.letter("note")
    win.letter("agenda")
    assert opened == [{"task": work.crane, "mode": "note"}, {"task": work.crane, "mode": "update", "agenda_focus": True}]
    win.workspace.pick(work.rig)  # a subtask being edited: the keys act on it (684)
    assert win.keys_task == work.rig
    win.letter("today")
    assert ws.today_item(browse.model(), work.rig) is not None and "Today" in win.status.text()
    edited: list = []
    monkeypatch.setattr(browse, "edit_task", lambda task_id, more=False, parent=None: edited.append((task_id, parent)))
    shortcut(win, "E").activated.emit()
    assert edited == [(work.rig, win)]  # over its own window
    assert browse.sel == ("task", work.project)


def test_w_on_a_subtask_opens_its_own_window(setup):
    browse, work = setup
    win = open_(browse, work.crane)
    win.workspace.pick(work.rig)
    shortcut(win, "W").activated.emit()
    settle()
    assert workspace_ui.opened(browse, work.rig) is not None and workspace_ui.opened(browse, work.crane) is win.workspace


def test_ctrl_k_is_the_palette_on_its_task(setup, monkeypatch):
    browse, work = setup
    browse.select("task", work.project)
    win = open_(browse, work.crane)
    cmds = win.palette_commands()
    names = [c.name for c in cmds]
    assert "Find in this view" not in names and "Show or hide the views" not in names
    assert "Filter this page" in names and "Close this work window" in names
    edited: list = []
    monkeypatch.setattr(browse, "edit_task", lambda task_id, more=False, parent=None: edited.append(task_id))
    next(c for c in cmds if c.group == "Task" and c.key == "E").run()
    assert edited == [work.crane] and browse.sel == ("task", work.project)
    browse.hide()
    next(c for c in cmds if c.group == "View" and c.name == "Agendas").run()
    assert browse.isVisible() and browse.view == "agenda"


def test_ctrl_f_is_the_page_shown_filter_box(setup):
    browse, work = setup
    win = open_(browse, work.crane)
    w = win.workspace
    shortcut(win, "Ctrl+F").activated.emit()  # on Notes: Files' filter (release 5.275, decision 1317)
    assert w.page == "files" and w.stack.currentWidget() is w.files
    w.show_page("meetings")
    w.meetings_page.filter.setText("kickoff")
    shortcut(win, "Ctrl+F").activated.emit()
    assert w.page == "meetings" and w.meetings_page.filter.selectedText() == "kickoff"


# ---- closing and staying current (decision 1008) ----
def test_ctrl_w_and_the_title_bar_close_it_saving_its_notes(setup):
    browse, work = setup
    win = open_(browse, work.crane)
    win.workspace.set_mode("page")
    notes = win.workspace.pane.notes
    c = notes.textCursor()
    c.movePosition(c.MoveOperation.End)
    c.insertText("\nTyped in the work window")
    notes.setTextCursor(c)
    assert notes.dirty
    shortcut(win, "Ctrl+W").activated.emit()
    settle()
    assert browse.work_windows == {} and "Typed in the work window" in browse.model().pages[work.crane]
    win = open_(browse, work.rig)
    win.workspace.set_mode("page")
    c = win.workspace.pane.notes.textCursor()
    c.movePosition(c.MoveOperation.End)
    c.insertText("\nAnd in the rig's")
    win.workspace.pane.notes.setTextCursor(c)
    win.close()  # the title bar's close
    settle()
    assert browse.work_windows == {} and "And in the rig's" in browse.model().pages[work.rig]


def test_a_refresh_draws_every_open_window_again(setup, monkeypatch):
    browse, work = setup
    first, second = open_(browse, work.crane), open_(browse, work.rig)
    drawn: list = []
    for win in (first, second):
        real = win.workspace.render
        monkeypatch.setattr(win.workspace, "render", lambda real=real, win=win: (drawn.append(win.task_id), real()))
    browse.hide()
    browse.refresh(render=False)
    assert sorted(drawn) == sorted([work.crane, work.rig])


def test_its_title_is_one_line_where_there_is_room_and_wraps_where_there_isnt(setup):
    """Decision 967: a long title never widens its window, nor wraps beside empty space."""
    browse, work = setup
    title = open_(browse, work.crane).workspace.title
    one_line = title.fontMetrics().horizontalAdvance(title.text())
    assert title.sizeHint().width() >= one_line
    assert title.sizeHint().height() < 2 * title.fontMetrics().lineSpacing()  # one line when it's given its width
    assert title.minimumSizeHint().width() < one_line  # narrower, it wraps


def test_its_title_follows_a_rename(setup):
    browse, work = setup
    win = open_(browse, work.crane)
    browse._do(lambda: edits.change_task(browse.conn, browse.ctx.data_root, browse.ctx.fs, browse.ctx.settings, work.crane, AT,
                                         browse.model(), title="Crane for the fan lift, 90 t"))
    assert win.windowTitle() == "Work · Crane for the fan lift, 90 t" and win.workspace.title.text() == "Crane for the fan lift, 90 t"


def test_a_discarded_task_closes_its_window_saying_so(setup):
    browse, work = setup
    win = open_(browse, work.rig)
    edits.discard_task(browse.conn, browse.ctx.data_root, browse.ctx.fs, browse.ctx.settings, work.rig, "made up", AT)
    browse.refresh()
    assert browse.work_windows == {} and not win.isVisible()  # closed, and deleted later
    assert browse.status.text() == "Rig the east cell first's work window closed: the task was discarded."


def test_a_save_on_its_task_with_the_browse_window_hidden_is_said_on_it(setup):
    browse, work = setup
    browse.hide()
    win = open_(browse, work.crane)
    browse.capture_saved(SaveResult(None, None, None, [], [], "Noted on Crane for the fan lift.", noted_on=work.crane))
    assert win.status.text() == "Noted on Crane for the fan lift." and browse.dirty and not browse.isVisible()


# ---- the words (decision 970) ----
def test_the_words_name_the_work_window(setup):
    browse, work = setup
    assert OPEN_TASKS_IN == {"workspace": "Its work window", "page": "Its page"}  # the saved value unchanged
    browse.set_view("settings")
    combo = browse.settings_view.open_tasks_in
    assert [combo.itemText(i) for i in range(combo.count())] == ["Its work window", "Its page"]
    assert workspace_ui.WORK_TIP.startswith("Its work window:")
    win = open_(browse, work.crane)
    assert "Work window" in win.workspace.findChild(QLabel, "wsKicker").text()
    html = keymap.key_map_html()
    assert "In a work window" in html and "workspace" not in html.lower()


# ---- let go when closed (release 5.309, decision 1492) ----
def test_closed_work_windows_are_let_go_with_their_models(setup):
    """Five work windows opened and closed, Qt's deferred deletes run and a collection made: no WorkWindow is left, and no
    more Models than before (each had stayed, with a Model of its own, through Show the format bar's followers)."""
    import gc
    import weakref

    from PySide6.QtCore import QCoreApplication

    import shiboken6
    from PySide6.QtCore import QTimer

    from docrepo.model import Model

    browse, work = setup

    def ours(timer) -> bool:
        at = timer
        while at is not None:
            if at is browse or at is browse.capture:
                return True
            at = at.parent()
        return False

    # Timers that earlier tests' windows left running raise on their closed databases inside this test's event loop, and each
    # logged traceback holds the frame that ran the loop (``open_``), with its window in it. Stopped, so only this test's run.
    for o in gc.get_objects():
        if isinstance(o, QTimer) and shiboken6.isValid(o) and o.isActive() and not ours(o):
            o.stop()
    tasks = (work.crane, work.rig, work.survey, work.kickoff, work.weekly)
    for task in tasks:  # each page as a first open saves it, so the Model counted is the one the windows see
        open_(browse, task).close()
        settle()

    def alive() -> int:
        for _ in range(3):
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            settle()
        gc.collect()
        return sum(isinstance(o, Model) for o in gc.get_objects())

    shared = browse.model()
    models = alive()
    closed = []
    for task in tasks:
        win = open_(browse, task)
        closed.append(weakref.ref(win))
        win.close()
        settle()
    del win
    assert browse.work_windows == {} and browse.model() is shared
    assert alive() == models and [w() for w in closed] == [None] * len(tasks)  # every window this test closed has gone


def test_closing_a_work_window_keeps_the_shared_model(setup):
    """Its size and place are app_state only, kept with ``ctx.keep_state`` (release 5.309): the next ``ctx.model()`` reads
    nothing again, and the size is still kept."""
    browse, work = setup
    win = open_(browse, work.crane)
    before = browse.ctx.model()
    win.close()
    settle()
    assert browse.ctx.model() is before
    assert db.get_state(browse.conn, work_window.GEOMETRY_KEY)
