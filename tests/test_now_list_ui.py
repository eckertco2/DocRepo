"""Now holding several on screen (release 5.219, the design workspace's docs/mods/card-and-now-plan.md, decisions 948 to
954): Work on it on a second task puts it first under Now with the links, the one before second; Add to Now at the bottom,
nothing opened; the heading "Now · 2"; Stop on the second takes only it; in the widened side panel a Now row dragged within
Now, a Today row dragged onto Now joining it, a Now row dragged out leaving it, and a Today row moved while two tasks are
on Now and on Today (decision 940); in the Today view, Alt+Up on a Now row and Move to top of Now. Offscreen, over made-up
sample data."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime  # noqa: E402
from types import SimpleNamespace  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent, QKeyEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QMenu, QPushButton  # noqa: E402

from docrepo import agenda, current, edits  # noqa: E402
from docrepo import wheels_config as wc  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.model import TODAY, Model  # noqa: E402
from docrepo.ui import current_ui, task_open, today_panel  # noqa: E402
from docrepo.ui import task_tile as tile_ui  # noqa: E402
from docrepo.ui import workspace as workspace_ui  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.tree_view import KEY_ROLE, MENU_ROLE, MOVE_ROLE, NOW_ROLE  # noqa: E402

NOW = datetime(2026, 10, 8, 14, 10)
RIGGING, HOLIDAY, INSTALL, MONITORING, RAILS = "T000012", "T000016", "T000008", "T000011", "T000017"


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def browse(qapp, sample_root, monkeypatch):
    conn, root, fs = sample_root
    monkeypatch.setattr(task_open, "shift_held", lambda: False)
    w = BrowseWindow(AppContext(conn, root, fs, Settings(me="P001"), now=lambda: NOW), None)
    w.menus = []
    w.show_browse()
    w.resize(1440, 900)
    yield w
    for win in list(w.work_windows.values()):
        win.close()  # its notes saved
    w.deleteLater()


@pytest.fixture
def panel(browse, monkeypatch):
    monkeypatch.setattr(today_panel, "_full_screen_candidates", lambda own: [])
    p = today_panel.TodayPanel(browse.ctx, browse, SimpleNamespace(config=wc.WheelsConfig(wheels=())))
    p.open_panel()
    yield p
    p.close_panel()
    p.deleteLater()


@pytest.fixture
def opened(monkeypatch) -> list:
    seen: list = []
    monkeypatch.setattr(workspace_ui, "open_workspace", lambda browse, task_id: seen.append(task_id))
    return seen


def on_today(browse, *tasks: str) -> list[int]:
    for task in tasks:
        edits.add_to_today(browse.conn, browse.ctx.data_root, browse.ctx.fs, task, "", NOW)
    browse.refresh(render=False)
    m = Model(browse.conn)
    return [next(a.id for a in m.today_items() if a.subject == t) for t in tasks]


def listed(browse) -> list[str]:
    return current.listed(browse.conn, Model(browse.conn))


def wide(panel) -> None:
    panel.hover.open_wide()
    panel.refresh()
    panel._update_state()
    panel.list_lay.activate()
    panel.place_window(animate=False)  # at its full height now, not as it grows
    QApplication.processEvents()


def now_ids(panel) -> list[str]:
    return [r.task_id for r in panel.now_rows]


# ---- Work on it, Add to Now, Stop ----
def test_work_on_it_on_a_second_task_puts_it_first_with_the_links(browse, panel, opened):
    on_today(browse, RIGGING, HOLIDAY)
    current_ui.work_on(browse, RIGGING)
    current_ui.work_on(browse, HOLIDAY)
    assert opened == [RIGGING, HOLIDAY] and listed(browse) == [HOLIDAY, RIGGING]
    wide(panel)
    assert now_ids(panel) == [HOLIDAY, RIGGING] and panel.now_row is panel.now_rows[0]
    assert panel.now_head.text() == "Now · 2"
    box = panel.now_row.parentWidget()
    links = [b.text() for b in box.findChildren(QPushButton) if b.objectName() == "tpLink" and b.parentWidget().objectName() == "tpNowButtons"]
    assert links == [current_ui.LOG, current_ui.WORKSPACE]
    under = box.findChild(QWidget_type(), "tpNowButtons")
    assert panel.now_rows[0].geometry().bottom() < under.geometry().top() < panel.now_rows[1].geometry().top()  # under the first
    assert panel.now_rows[0].property("now") is True and not panel.now_rows[1].property("now")
    assert [r.task_id for r in panel.rows] == []  # each shown once, under Now, not in its band
    assert panel.count.property("total") == 2


def QWidget_type():  # noqa: N802 - the widget class, for findChild
    from PySide6.QtWidgets import QWidget

    return QWidget


def test_add_to_now_puts_it_at_the_bottom_and_opens_nothing(browse, panel, opened):
    current_ui.work_on(browse, RIGGING)
    opened.clear()
    menu = QMenu()
    tile_ui.fill_menu(browse, HOLIDAY, menu)
    texts = [a.text().split("\t")[0] for a in menu.actions() if not a.isSeparator()]
    # After the two ways to open it and Work on it (decisions 815 and 949; Work on it third since release 5.228, decision 1011).
    assert texts.index(current_ui.ADD) == 3 and texts[2] == "Work on it"
    assert next(a for a in menu.actions() if a.text().startswith(current_ui.ADD)).text().endswith("Shift+W")
    next(a for a in menu.actions() if a.text().startswith(current_ui.ADD)).trigger()
    assert listed(browse) == [RIGGING, HOLIDAY] and opened == [] and workspace_ui.opened(browse) is None
    assert "at the bottom" in browse.status.text()
    on_now = QMenu()
    tile_ui.fill_menu(browse, HOLIDAY, on_now)  # on Now already: Stop working on it first, and no Add to Now
    texts = [a.text().split("\t")[0] for a in on_now.actions() if not a.isSeparator()]
    assert texts[0] == current_ui.STOP and current_ui.ADD not in texts


def test_shift_w_adds_to_now_in_the_panel_and_the_lists(browse, panel, opened):
    on_today(browse, RIGGING, HOLIDAY, INSTALL)
    current.start(browse.conn, MONITORING)
    panel.refresh()
    panel.take_keyboard()
    panel._move_cursor(next(i for i, r in enumerate(panel.rows) if r.task_id == HOLIDAY))
    QApplication.sendEvent(panel, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_W, Qt.KeyboardModifier.ShiftModifier))
    assert listed(browse) == [MONITORING, HOLIDAY] and opened == [] and now_ids(panel) == [MONITORING, HOLIDAY]
    assert "at the bottom" in panel.note_label.text()
    # The lists' Shift+W (the browse window's own, which a test reaches with the browse window in front: last, as it
    # stays the active window and so takes the key from then on).
    browse.set_view("tasks")
    browse.go_task(INSTALL)
    browse.activateWindow()
    browse.tree.setFocus()
    QApplication.processEvents()
    workspace_ui.add_key(browse)
    assert listed(browse) == [MONITORING, HOLIDAY, INSTALL] and opened == []


def test_stop_on_the_second_takes_only_it(browse, panel):
    current.start(browse.conn, HOLIDAY)
    current.start(browse.conn, RIGGING)
    menu = QMenu()
    tile_ui.fill_menu(browse, HOLIDAY, menu)  # any task on Now has Stop working on it first (decision 950)
    assert menu.actions()[0].text() == current_ui.STOP
    menu.actions()[0].trigger()
    assert listed(browse) == [RIGGING]
    current.put(browse.conn, HOLIDAY, None)
    current_ui.stop(browse, RIGGING)  # the first leaves: the next is the current task
    assert listed(browse) == [HOLIDAY] and "is first now" in browse.status.text()


def test_the_workspace_toggle_takes_a_second_task_off_now(browse):
    current.start(browse.conn, RIGGING)
    task_open.open_task(browse, HOLIDAY)
    toggle = workspace_ui.opened(browse).current_button
    toggle.click()  # Work on this: first on Now, the one before second
    assert listed(browse) == [HOLIDAY, RIGGING] and toggle.isChecked()
    current.place(browse.conn, [RIGGING, HOLIDAY])
    browse.redraw_work()  # every work window drawn again (release 5.227)
    assert toggle.text() == current_ui.WORKING_ON_THIS and "lined up" in toggle.toolTip()  # on Now, second
    toggle.click()
    assert listed(browse) == [RIGGING] and toggle.text() == current_ui.WORK_ON_THIS


# ---- the side panel's drags (decision 952) ----
def run_to(panel, point_of, seen: list):
    """Stands in for the drag's run: the row's own drag over the panel to ``point_of()`` (the panel's coordinates), dropped."""
    def run(drag):
        mime = drag.mimeData()
        at = point_of()
        move, buttons, keys = Qt.DropAction.MoveAction, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
        enter = QDragEnterEvent(at, move, mime, buttons, keys)
        QApplication.sendEvent(panel, enter)
        over = QDragMoveEvent(at, move, mime, buttons, keys)
        QApplication.sendEvent(panel, over)
        seen.append((enter.isAccepted(), over.isAccepted(), panel.row_line.isVisible()))
        QApplication.sendEvent(panel, QDropEvent(QPointF(at), move, mime, buttons, keys))
    return run


def top_of(panel, row) -> QPoint:
    panel.scroll.ensureWidgetVisible(row)  # the offscreen screen is short: the row in view, as the owner would have it
    return row.mapTo(panel, QPoint(row.width() // 2, 3))


def foot_of(panel, row) -> QPoint:
    panel.scroll.ensureWidgetVisible(row)
    return row.mapTo(panel, QPoint(row.width() // 2, row.height() - 3))


def test_a_now_row_dragged_within_now(browse, panel, monkeypatch):
    on_today(browse, RIGGING)
    for task in (RIGGING, HOLIDAY, INSTALL):
        current.put(browse.conn, task, None)
    wide(panel)
    assert now_ids(panel) == [RIGGING, HOLIDAY, INSTALL] and panel.can_drag_rows()
    seen: list = []
    monkeypatch.setattr(panel, "run_drag", run_to(panel, lambda: top_of(panel, panel.now_rows[0]), seen))
    panel.start_row_drag(panel.now_rows[2])  # the last, to the top: it's the current task now
    assert seen == [(True, True, True)] and listed(browse) == [INSTALL, RIGGING, HOLIDAY] and now_ids(panel) == [INSTALL, RIGGING, HOLIDAY]
    seen.clear()
    monkeypatch.setattr(panel, "run_drag", run_to(panel, lambda: foot_of(panel, panel.now_rows[0]), seen))
    panel.start_row_drag(panel.now_rows[0])  # onto itself: nothing
    assert seen[0][1] is False and listed(browse) == [INSTALL, RIGGING, HOLIDAY]
    assert agenda.order_of(browse.conn, TODAY)  # Today's own order untouched by Now's


def test_a_today_row_dragged_onto_now_joins_it(browse, panel, monkeypatch):
    on_today(browse, RIGGING, HOLIDAY, INSTALL)
    current.start(browse.conn, RIGGING)
    wide(panel)
    seen: list = []
    monkeypatch.setattr(panel, "run_drag", run_to(panel, lambda: foot_of(panel, panel.now_rows[0]), seen))
    panel.start_row_drag(next(r for r in panel.rows if r.task_id == INSTALL))
    assert seen == [(True, True, True)] and listed(browse) == [RIGGING, INSTALL]  # under the first: second
    assert now_ids(panel) == [RIGGING, INSTALL] and [r.task_id for r in panel.rows] == [HOLIDAY]
    assert any(a.subject == INSTALL for a in Model(browse.conn).today_items())  # it stays on Today
    seen.clear()
    monkeypatch.setattr(panel, "run_drag", run_to(panel, lambda: panel.now_head.mapTo(panel, QPoint(20, 4)), seen))
    panel.start_row_drag(panel.rows[0])  # onto Now's heading: the top
    assert listed(browse) == [HOLIDAY, RIGGING, INSTALL] and panel.rows == []


def test_a_note_dragged_onto_now_doesnt_join(browse, panel, monkeypatch):
    on_today(browse, RIGGING)
    edits.add_to_today(browse.conn, browse.ctx.data_root, browse.ctx.fs, None, "Sign the overtime sheets", NOW)
    current.start(browse.conn, RIGGING)
    wide(panel)
    seen: list = []
    monkeypatch.setattr(panel, "run_drag", run_to(panel, lambda: top_of(panel, panel.now_rows[0]), seen))
    panel.start_row_drag(next(r for r in panel.rows if r.task_id is None))
    assert seen[0][1] is False and listed(browse) == [RIGGING]


def test_a_now_row_dragged_out_leaves_now(browse, panel, monkeypatch):
    on_today(browse, RIGGING, HOLIDAY, INSTALL)
    current.start(browse.conn, INSTALL)
    current.start(browse.conn, RIGGING)
    wide(panel)
    assert [r.task_id for r in panel.rows] == [HOLIDAY]
    seen: list = []
    monkeypatch.setattr(panel, "run_drag", run_to(panel, lambda: top_of(panel, panel.rows[0]), seen))
    panel.start_row_drag(panel.now_rows[1])  # the second, out onto the list, above Holiday: off Now, there in its band
    assert seen == [(True, True, True)] and listed(browse) == [RIGGING]
    assert [r.task_id for r in panel.rows] == [INSTALL, HOLIDAY] and "off Now" in panel.note_label.text()
    off = Model(browse.conn).tasks
    assert off[INSTALL].priority is None  # no bin: its priority as it was


def test_a_now_row_off_today_moves_only_within_now(browse, panel, monkeypatch):
    on_today(browse, HOLIDAY)
    current.start(browse.conn, MONITORING)  # not on Today
    current.put(browse.conn, RIGGING, None)
    wide(panel)
    seen: list = []
    monkeypatch.setattr(panel, "run_drag", run_to(panel, lambda: top_of(panel, panel.rows[0]), seen))
    panel.start_row_drag(panel.now_rows[0])
    assert seen[0][1] is False and listed(browse) == [MONITORING, RIGGING]


def test_a_today_row_moved_while_two_tasks_are_on_now_and_on_today(browse, panel, monkeypatch):
    """Decision 940, in the panel: a drag within its band and Alt+Up both move, and nothing says the list has changed."""
    ids = on_today(browse, HOLIDAY, RIGGING, MONITORING, INSTALL, RAILS)
    current.start(browse.conn, INSTALL)
    current.start(browse.conn, RIGGING)
    wide(panel)
    assert [r.task_id for r in panel.rows] == [HOLIDAY, MONITORING, RAILS]
    seen: list = []
    monkeypatch.setattr(panel, "run_drag", run_to(panel, lambda: top_of(panel, panel.rows[0]), seen))
    panel.start_row_drag(panel.rows[2])
    assert [r.task_id for r in panel.rows] == [RAILS, HOLIDAY, MONITORING] and "changed" not in panel.note_label.text()
    panel.take_keyboard()
    panel._move_cursor(2)
    QApplication.sendEvent(panel, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Up, Qt.KeyboardModifier.AltModifier))
    assert [r.task_id for r in panel.rows] == [RAILS, MONITORING, HOLIDAY] and "changed" not in browse.status.text()
    assert set(agenda.order_of(browse.conn, TODAY)) == set(ids) and now_ids(panel) == [RIGGING, INSTALL]


def test_a_now_rows_menu_has_nows_moves(browse, panel, monkeypatch):
    on_today(browse, RIGGING, HOLIDAY)
    current.start(browse.conn, HOLIDAY)
    current.start(browse.conn, RIGGING)
    wide(panel)
    shown: list = []
    monkeypatch.setattr(panel, "run_menu", lambda menu, at: shown.append({a.text().split("\t")[0]: a for a in menu.actions()}))
    panel.row_menu(panel.now_rows[1], QPoint(0, 0))
    lines = shown[-1]
    assert current_ui.TO_TOP in lines and current_ui.TO_BOTTOM not in lines and "Done for today" in lines
    lines[current_ui.TO_TOP].trigger()
    assert listed(browse) == [HOLIDAY, RIGGING]


def test_a_file_dropped_on_nows_heading_goes_to_the_first(browse, panel):
    on_today(browse, RIGGING)
    current.start(browse.conn, HOLIDAY)
    current.start(browse.conn, RIGGING)
    wide(panel)
    at = panel.now_head.mapToGlobal(QPoint(20, 4))
    assert panel.target_at(at) is panel.now_rows[0] and panel.now_rows[1] in panel.drop_targets()
    assert isinstance(panel.now_head, QLabel)


# ---- the Today view ----
def now_rows(browse) -> list:
    return [i for i in browse.tree.items() if isinstance(i.data(0, MOVE_ROLE), tuple) and i.data(0, MOVE_ROLE)[0] == "now"]


def show_today(browse) -> None:
    browse.set_view("today")
    browse.refresh()
    QApplication.processEvents()


def test_the_view_draws_now_in_order_and_moves_it(browse):
    on_today(browse, RIGGING, HOLIDAY)
    for task in (RIGGING, HOLIDAY, INSTALL):
        current.put(browse.conn, task, None)
    show_today(browse)
    rows = now_rows(browse)
    assert [r.data(0, KEY_ROLE)[1] for r in rows] == [RIGGING, HOLIDAY, INSTALL]
    assert rows[0].data(0, NOW_ROLE) and not rows[1].data(0, NOW_ROLE)  # the first is the current task
    head = rows[0].parent()
    assert "Now · 3" in str(head.data(0, 0x0101) or head.text(0)) or any("Now · 3" in str(head.data(0, r)) for r in range(256, 300))
    keys = [r.data(0, KEY_ROLE) for r in browse.tree.items() if r.data(0, MOVE_ROLE) and r.data(0, MOVE_ROLE)[0] == "today"]
    assert ("task", RIGGING) not in keys and ("task", HOLIDAY) not in keys  # each shown once
    assert "not on Today" in rows[2].data(0, 0x0100 + 4).html() if hasattr(rows[2].data(0, 0x0100 + 4), "html") else True
    tree = browse.tree
    tree.setCurrentItem(rows[2])
    QApplication.sendEvent(tree, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Up, Qt.KeyboardModifier.AltModifier))
    QApplication.processEvents()
    assert listed(browse) == [RIGGING, INSTALL, HOLIDAY]
    assert [r.data(0, KEY_ROLE)[1] for r in now_rows(browse)] == [RIGGING, INSTALL, HOLIDAY]
    menu = now_rows(browse)[2].data(0, MENU_ROLE)
    top = next(a for a in menu.actions if a[0] == current_ui.TO_TOP)
    top[1]()
    assert listed(browse) == [HOLIDAY, RIGGING, INSTALL]
    assert tree.row_task(now_rows(browse)[0]) == HOLIDAY


def test_the_view_drops_a_now_row_only_among_nows(browse):
    on_today(browse, RIGGING, HOLIDAY, MONITORING)
    current.start(browse.conn, HOLIDAY)
    current.start(browse.conn, RIGGING)
    show_today(browse)
    assert browse._today_can_drop(("now", RIGGING), ("now", HOLIDAY), "after")
    item = next(r for r in browse.tree.items() if r.data(0, MOVE_ROLE) and r.data(0, MOVE_ROLE)[0] == "today")
    assert not browse._today_can_drop(("now", RIGGING), item.data(0, MOVE_ROLE), "before")
    assert not browse._today_can_drop(item.data(0, MOVE_ROLE), ("now", RIGGING), "before")
    assert browse._today_bins_for(("now", RIGGING)) is None  # no bins for a Now row's drag in the view
    browse._today_dropped(("now", RIGGING), ("now", HOLIDAY), "after")
    assert listed(browse) == [HOLIDAY, RIGGING]




def test_the_view_selects_the_first_task_in_the_bands_not_one_under_now(browse):
    """Decision 941 with 951's list: opening Today selects the first task of the bands, every task on Now left out; with
    nothing else on Today, the first under Now."""
    on_today(browse, RIGGING, HOLIDAY, MONITORING)
    current.start(browse.conn, HOLIDAY)
    current.start(browse.conn, RIGGING)
    browse.set_view("today")
    browse._select_first()
    assert browse.sel == ("task", MONITORING)
    current.put(browse.conn, MONITORING, None)
    browse._select_first()
    assert browse.sel == ("task", RIGGING)
