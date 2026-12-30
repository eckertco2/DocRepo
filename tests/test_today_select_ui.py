"""A click on a task's row in the Today side panel selects it, and the keys act on it (release 5.327, the design workspace's
docs/mods/email-notes-2026-12-29-plan.md, decisions 1612 and 1613): under Now, in the bands, in Due in the next 7 days and in
Done today, wide and narrow; nothing opens; the selection follows its task; drags, double-clicks, the circle, the links and a
note's click are as they were; and which clicks take the keyboard. Offscreen: Windows' own activation is tried by hand."""
from __future__ import annotations

import ctypes
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from ctypes import wintypes  # noqa: E402
from datetime import datetime  # noqa: E402
from types import SimpleNamespace  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, QPoint, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

from docrepo import current, db, edits, selection  # noqa: E402
from docrepo import wheels_config as wc  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.ui import current_ui, keymap, panel_select, task_open, today_panel  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402

NOW = datetime(2026, 10, 8, 14, 10)
RIGGING, HOLIDAY, INSTALL, RAILS, MONITORING = "T000012", "T000016", "T000008", "T000017", "T000011"
LEFT, NO = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
K = Qt.Key


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def browse(qapp, sample_root, monkeypatch):
    conn, root, fs = sample_root
    monkeypatch.setattr(task_open, "shift_held", lambda: False)
    w = BrowseWindow(AppContext(conn, root, fs, Settings(me="P001"), now=lambda: NOW), None)
    w.menus = []
    yield w
    for win in list(w.work_windows.values()):
        win.close()
    w.deleteLater()


@pytest.fixture
def panel(browse, monkeypatch):
    """Widened, with a task under Now, two in the bands with a note, Due in the next 7 days and Done today open."""
    monkeypatch.setattr(today_panel, "_full_screen_candidates", lambda own: [])
    conn, root, fs = browse.conn, browse.ctx.data_root, browse.ctx.fs
    for task in (RIGGING, INSTALL, HOLIDAY, RAILS):
        edits.add_to_today(conn, root, fs, task, "", NOW)
    edits.add_to_today(conn, root, fs, None, "Sign the sheets", NOW)
    done = next(a.id for a in Model(conn).today_items() if a.subject == RAILS)
    edits.close_today_item(conn, root, fs, done, "Done", NOW)
    current.start(conn, RIGGING)
    conn.execute("UPDATE tasks SET due = '2026-10-10' WHERE id = ?", (MONITORING,))  # Due in the next 7 days, off Today
    for key in (today_panel.DUE_OPEN_KEY, today_panel.DONE_OPEN_KEY):
        db.set_state(conn, key, "1")
    conn.commit()
    browse.refresh(render=False)
    p = today_panel.TodayPanel(browse.ctx, browse, SimpleNamespace(config=wc.WheelsConfig(wheels=())))
    p.open_panel()
    wide(p)
    yield p
    p.close_panel()
    p.deleteLater()


def wide(panel) -> None:
    panel.hover.open_wide()
    panel._update_state()
    panel.refresh()
    panel.list_lay.activate()
    panel.place_window(animate=False)
    QApplication.processEvents()


def part(panel, name: str) -> list:
    return [r for r in panel_select.rows(panel) if r.part == name]


def row(panel, task: str, name: str = "today"):
    return next(r for r in part(panel, name) if r.task_id == task)


def middle(r) -> QPoint:
    return QPoint(r.width() // 3, r.height() // 2)


def click(r, at: QPoint | None = None) -> None:
    """A click where the pointer would land: on the tile or the words in the row, as Qt sends it, not on the frame."""
    at = at or middle(r)
    child = r.childAt(at) or r
    QTest.mouseClick(child, LEFT, NO, child.mapFrom(r, at))


def key(panel, k, mods=NO) -> None:
    QApplication.sendEvent(panel, QKeyEvent(QEvent.Type.KeyPress, k, mods))


def lit(panel) -> list:
    return [r for r in panel_select.rows(panel) if r.property("current")]


def on_today(browse, task: str):
    return next((a.id for a in Model(browse.conn).today_items() if a.subject == task), None)


# ---- the click (decision 1612) ----
@pytest.mark.parametrize("name", ["now", "today", "due", "done"])
def test_a_click_selects_the_row_and_opens_nothing(browse, panel, name):
    r = next(x for x in part(panel, name) if x.task_id)
    panel.box.setFocus()
    click(r)
    assert panel.picked_row() is r and lit(panel) == [r]
    assert panel.detail_id() is None and panel.stack.currentIndex() == 0 and not browse.work_windows and not browse.isVisible()
    assert panel.focusWidget() is panel  # the panel's keys, not its box


def test_narrow_too_and_it_stays_narrow(browse, panel):
    panel.hover.contract()
    panel._update_state()
    r = row(panel, INSTALL)
    click(r)
    assert panel.picked_row() is r and not panel.hover.wide


def test_it_follows_its_task_through_a_redraw_a_move_and_to_another_part(browse, panel):
    click(row(panel, HOLIDAY))
    edits.add_to_today(browse.conn, browse.ctx.data_root, browse.ctx.fs, "T000002", "", NOW)
    browse.refresh(render=False)
    assert panel.picked_row() is row(panel, HOLIDAY)
    key(panel, K.Key_W, Qt.KeyboardModifier.ShiftModifier)  # Add to Now
    assert panel.picked_row() is row(panel, HOLIDAY, "now") and lit(panel) == [panel.picked_row()]
    current_ui.stop(browse, HOLIDAY)
    assert panel.picked_row() is row(panel, HOLIDAY)
    key(panel, K.Key_Delete)
    assert on_today(browse, HOLIDAY) is None and all(r.task_id == HOLIDAY for r in lit(panel))


def test_the_circle_and_the_links_dont_select(browse, panel, monkeypatch):
    menus = []
    monkeypatch.setattr(browse, "popup_state_menu", lambda task, at, **k: menus.append(task))
    r = row(panel, INSTALL)
    click(r, r.tile.mapTo(r, r.tile.circle_rect().center()))
    assert menus == [INSTALL] and panel.picked_row() is None
    later = []
    monkeypatch.setattr(panel, "later", lambda task, item: later.append(task))
    r = row(panel, INSTALL)
    r.show_buttons(True)
    next(b for b in r.findChildren(QPushButton, "tpLink") if b.accessibleName() == "Later").click()
    assert later == [INSTALL] and panel.picked_row() is None


def test_a_double_click_still_opens_it(browse, panel, monkeypatch):
    opened = []
    monkeypatch.setattr(task_open, "open_task", lambda browse, task, other=False: opened.append(task))
    r = row(panel, INSTALL)
    at = r.tile.mapFrom(r, middle(r))
    QTest.mouseClick(r.tile, LEFT, NO, at)
    assert row(panel, INSTALL) is r  # the first click draws nothing again, so the second lands on the same row
    QTest.mouseDClick(r.tile, LEFT, NO, at)
    assert opened == [INSTALL]


def test_a_press_that_begins_a_drag_still_drags(browse, panel, monkeypatch):
    dragged = []
    monkeypatch.setattr(panel, "run_drag", lambda drag: dragged.append(drag.source()))
    r = row(panel, INSTALL)
    at = r.tile.mapFrom(r, middle(r))
    QTest.mousePress(r.tile, LEFT, NO, at)
    assert panel.picked_row() is r
    r._press -= QPoint(0, 40)  # the pointer has gone far enough
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QMouseEvent

    QApplication.sendEvent(r, QMouseEvent(QEvent.Type.MouseMove, QPointF(middle(r)), QPointF(r.mapToGlobal(middle(r))), LEFT, LEFT, NO))
    assert dragged == [r] and panel.picked_row() is r


def test_a_notes_click_still_opens_its_detail(browse, panel):
    note = next(r for r in panel.rows if r.task_id is None)
    click(note)
    assert panel.detail_id() == ("note", note.item_id, None)


# ---- which clicks take the keyboard ----
def _activate(panel, monkeypatch, at: QPoint, button: int = today_panel.WM_LBUTTONDOWN) -> int:
    """Windows' question before a click at ``at`` in the panel, asked as Windows asks it: what the panel answers."""
    monkeypatch.setattr(today_panel.QCursor, "pos", lambda: panel.mapToGlobal(at))
    msg = wintypes.MSG(message=today_panel.WM_MOUSEACTIVATE, lParam=button << 16 | 1)
    return panel.nativeEvent(b"windows_generic_MSG", ctypes.addressof(msg))[1]


@pytest.mark.skipif(os.name != "nt", reason="Windows' own message")
def test_only_a_left_click_on_a_tasks_row_or_a_box_takes_the_keyboard(browse, panel, monkeypatch):
    monkeypatch.setattr(selection, "foreground", lambda: 4242)
    monkeypatch.setattr(panel, "_set_no_activate", lambda on: None)

    def at(r, p):
        return r.mapTo(panel, p)

    for name in ("now", "today", "due", "done"):
        r = next(x for x in part(panel, name) if x.task_id)
        panel.scroll.ensureWidgetVisible(r)
        panel._came_from = 0
        assert _activate(panel, monkeypatch, at(r, middle(r))) == today_panel.MA_ACTIVATE, name
        assert panel._came_from == 4242  # Esc gives it back
    r = row(panel, INSTALL)
    panel.scroll.ensureWidgetVisible(r)
    no = today_panel.MA_NOACTIVATE
    assert _activate(panel, monkeypatch, at(r, middle(r)), button=0x0204) == no  # a right click, its menu
    assert _activate(panel, monkeypatch, at(r, r.tile.mapTo(r, r.tile.circle_rect().center()))) == no
    r.show_buttons(True)
    link = r.findChildren(QPushButton, "tpLink")[0]
    assert _activate(panel, monkeypatch, link.mapTo(panel, link.rect().center())) == no
    note = next(x for x in panel.rows if x.task_id is None)
    panel.scroll.ensureWidgetVisible(note)
    assert _activate(panel, monkeypatch, at(note, middle(note))) == no
    head = next(h for h in panel.heads if h.isVisibleTo(panel))
    panel.scroll.ensureWidgetVisible(head)
    assert _activate(panel, monkeypatch, at(head, head.rect().center())) == no
    assert _activate(panel, monkeypatch, panel.top.geometry().center()) == no


def test_esc_gives_the_keyboard_back_and_the_panel_is_never_what_it_goes_back_to(browse, panel, monkeypatch):
    back = []
    monkeypatch.setattr(selection, "bring_forward", back.append)
    monkeypatch.setattr(selection, "foreground", lambda: 4242)
    panel.take_keyboard()
    monkeypatch.setattr(selection, "foreground", lambda: int(panel.winId()))
    panel.open_box()  # the panel has the keyboard already
    key(panel, K.Key_Escape)
    assert back == [4242] and not panel.hover.wide


# ---- the keys (decisions 1612 and 1613) ----
def test_the_arrows_go_through_every_part(browse, panel):
    rows = panel_select.rows(panel)
    assert {r.part for r in rows} == {"now", "today", "due", "done"}
    for r in rows:
        key(panel, K.Key_Down)
        assert panel.picked_row() is r
    key(panel, K.Key_Down)
    assert panel.picked_row() is rows[-1]
    key(panel, K.Key_Up)
    assert panel.picked_row() is rows[-2]


@pytest.mark.parametrize("name", ["now", "today", "due", "done"])
def test_the_letters_are_the_browse_tools_on_that_task(browse, panel, monkeypatch, name):
    seen = []
    monkeypatch.setattr(browse, "capture_for", lambda task, mode, say=None, parent=None: seen.append((task, mode, parent)))
    r = next(x for x in part(panel, name) if x.task_id)
    task = r.task_id
    click(r)
    for k in (K.Key_N, K.Key_T, K.Key_U, K.Key_A, K.Key_E, K.Key_O):
        key(panel, k)
    assert seen == [(task, mode, panel) for mode in ("note", "new_task", "update", "agenda", "edit", "find_files")]
    assert not panel.box.isVisibleTo(panel)


def test_n_with_no_task_selected_is_still_add_a_task(browse, panel, monkeypatch):
    monkeypatch.setattr(browse, "capture_for", lambda *a, **k: pytest.fail("no task is selected"))
    key(panel, K.Key_N)
    assert panel.box.isVisibleTo(panel)
    panel._show_add(True)
    panel.picked = panel_select.picked_of(next(r for r in panel.rows if r.task_id is None))
    key(panel, K.Key_N)
    assert panel.box.isVisibleTo(panel)


def test_n_opens_the_capture_window_as_a_note_on_it(browse, panel, monkeypatch):
    opened = []
    monkeypatch.setattr(browse, "open_capture", lambda **k: opened.append(k))
    click(row(panel, INSTALL))
    key(panel, K.Key_N)
    assert opened == [{"task": INSTALL, "mode": "note"}]


def test_d_puts_a_due_row_on_today_and_a_done_one_back(browse, panel):
    r = next(x for x in part(panel, "due") if on_today(browse, x.task_id) is None and x.task_id != RAILS)
    task = r.task_id
    click(r)
    key(panel, K.Key_D)
    assert on_today(browse, task) is not None and panel.picked_row().part == "today" and panel.note_label.text()
    r = row(panel, RAILS, "done")
    item = r.item_id
    click(r)
    key(panel, K.Key_D)
    assert on_today(browse, RAILS) == item and panel.picked_row() is row(panel, RAILS)


def test_space_delete_and_alt_do_nothing_on_a_due_or_a_done_row(browse, panel, monkeypatch):
    for name in ("close_today_item", "move_today"):
        monkeypatch.setattr(browse, name, lambda *a, **k: pytest.fail("not on this row"))
    for name in ("due", "done"):
        r = part(panel, name)[0]
        click(r)
        for k, mods in ((K.Key_Space, NO), (K.Key_Delete, NO), (K.Key_Up, Qt.KeyboardModifier.AltModifier)):
            key(panel, k, mods)
        assert panel.picked_row() is r


def test_enter_shows_the_detail_of_any_of_them(browse, panel):
    for name in ("now", "due", "done"):
        r = part(panel, name)[0]
        task = r.task_id
        click(r)
        key(panel, K.Key_Return)
        assert panel.detail_id()[2] == task, name
        key(panel, K.Key_Escape)
        assert panel.detail_id() is None and panel.hover.wide


def test_the_keys_act_on_the_task_the_detail_shows(browse, panel, monkeypatch):
    """Details on a row that isn't the one selected: Delete there takes off the task being read, not the row behind it."""
    click(row(panel, INSTALL))
    panel.open_detail(on_today(browse, HOLIDAY))
    key(panel, K.Key_Delete)
    assert on_today(browse, HOLIDAY) is None and on_today(browse, INSTALL) is not None


def test_alt_down_moves_a_now_row_among_nows(browse, panel):
    current.put(browse.conn, HOLIDAY, None)
    current_ui.redraw(browse)
    click(row(panel, RIGGING, "now"))
    key(panel, K.Key_Down, Qt.KeyboardModifier.AltModifier)
    assert current.stored(browse.conn) == [HOLIDAY, RIGGING] and panel.picked_row() is row(panel, RIGGING, "now")


def test_the_keys_page_says_it(browse, panel):
    keys = dict(keymap.PANEL_KEYS)
    assert "Selects a task's row" in keys["Click"] and keys["N"].startswith("Note on the task selected") and "T, U, A, E, D, O" in keys
    assert "no task selected" in panel.add_button.toolTip()


# ---- what the keys leave alone, and what holds it (the release's review) ----
def test_the_boxs_keys_never_act_on_the_row(browse, panel, monkeypatch):
    click(row(panel, INSTALL))
    panel.open_box()
    acted = []
    for name in ("done", "remove", "move_item", "_step", "open_detail"):
        monkeypatch.setattr(panel, name, lambda *a, name=name, **k: acted.append(name))
    alt, ctrl, shift = Qt.KeyboardModifier.AltModifier, Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier
    for k, mods in ((K.Key_Return, NO), (K.Key_Delete, NO), (K.Key_Delete, alt), (K.Key_Delete, shift), (K.Key_Space, ctrl), (K.Key_Up, alt),
                    (K.Key_Down, alt), (K.Key_Up, NO), (K.Key_Down, NO)):
        QTest.keyClick(panel.box, k, mods)
    assert not acted and panel.focusWidget() is panel.box
    panel.box.setText("Buy tape")
    QTest.keyClick(panel.box, K.Key_Return)  # its own Enter still adds
    assert not acted and any(r.title == "Buy tape" for r in panel.rows)
    monkeypatch.undo()
    QTest.keyClick(panel.box, K.Key_Escape)
    assert not panel.hover.wide


def test_enter_space_and_delete_need_no_modifier_held(browse, panel, monkeypatch):
    for name in ("done", "remove", "open_detail"):
        monkeypatch.setattr(panel, name, lambda *a, **k: pytest.fail("a modifier was held"))
    click(row(panel, INSTALL))
    for k in (K.Key_Return, K.Key_Space, K.Key_Delete):
        for mods in (Qt.KeyboardModifier.AltModifier, Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier):
            key(panel, k, mods)


def test_the_list_behind_a_detail_is_left_alone(browse, panel, monkeypatch):
    click(row(panel, INSTALL))
    was = panel.picked
    panel.open_detail(on_today(browse, HOLIDAY))
    monkeypatch.setattr(panel, "move_item", lambda *a, **k: pytest.fail("behind the detail"))
    for k in (K.Key_Up, K.Key_Down):
        for mods in (NO, Qt.KeyboardModifier.AltModifier):
            key(panel, k, mods)
    key(panel, K.Key_Return)
    assert panel.picked == was and panel.detail_id()[2] == HOLIDAY


def test_letters_do_nothing_on_a_discarded_or_missing_task(browse, panel, monkeypatch):
    for name in ("capture_for", "add_to_today"):
        monkeypatch.setattr(browse, name, lambda *a, **k: pytest.fail("the task is gone"))
    for name in ("work_on", "add_to_now", "discuss", "agent_action", "put_back"):
        monkeypatch.setattr(panel, name, lambda *a, **k: pytest.fail("the task is gone"))
    real = panel._model()
    for part_name, task in (("today", INSTALL), ("done", RAILS)):
        r = row(panel, task, part_name)
        click(r)
        monkeypatch.setattr(real.tasks[task], "discarded", True)
        for k in (K.Key_N, K.Key_T, K.Key_U, K.Key_A, K.Key_E, K.Key_D, K.Key_O, K.Key_M, K.Key_G, K.Key_W):
            key(panel, k)
        key(panel, K.Key_W, Qt.KeyboardModifier.ShiftModifier)
        assert panel.picked_row() is r and not panel.box.isVisibleTo(panel)
    assert panel_select.letter(panel, "T999999", K.Key_N, NO)


@pytest.mark.parametrize("name", ["due", "done"])
def test_a_row_out_of_sight_while_narrow_takes_no_key_and_is_lit_again_widened(browse, panel, name, monkeypatch):
    r = part(panel, name)[0]
    task = r.task_id
    click(r)
    panel.hover.contract()
    panel._update_state()
    monkeypatch.setattr(browse, "capture_for", lambda *a, **k: pytest.fail("not shown as selected"))
    key(panel, K.Key_U)
    key(panel, K.Key_Return)
    assert panel.picked_row() is None and not lit(panel) and panel.detail_id() is None
    browse.refresh(render=False)
    panel.hover.open_wide()
    panel._update_state()
    assert panel.picked_row().task_id == task and lit(panel) == [panel.picked_row()]


@pytest.fixture
def windows(panel, monkeypatch):
    """Which window is in front, by the test's say, and each one brought forward."""
    at = SimpleNamespace(front=4242, back=[], active=False)
    monkeypatch.setattr(selection, "foreground", lambda: at.front)
    monkeypatch.setattr(selection, "bring_forward", at.back.append)
    monkeypatch.setattr(panel, "_set_no_activate", lambda on: None)
    monkeypatch.setattr(panel, "isActiveWindow", lambda: at.active)

    def turn(active: bool) -> None:
        at.active, at.front = active, int(panel.winId()) if active else 777
        QApplication.sendEvent(panel, QEvent(QEvent.Type.ActivationChange))

    at.turn = turn
    return at


def _click_as_windows_does(panel, windows, r) -> None:
    panel._remember_window()
    windows.turn(True)
    click(r)


def test_another_window_forgets_the_one_it_came_from(browse, panel, windows):
    _click_as_windows_does(panel, windows, row(panel, INSTALL))
    windows.turn(False)
    assert panel._came_from == 0
    panel.close_button.click()
    assert windows.back == []


def test_closed_with_the_keyboard_it_gives_it_back(browse, panel, windows):
    _click_as_windows_does(panel, windows, row(panel, INSTALL))
    panel.close_panel()
    assert windows.back == [4242]


def test_esc_still_gives_it_back_after_the_panels_own_menu_or_dialog(browse, panel, windows, monkeypatch):
    _click_as_windows_does(panel, windows, row(panel, INSTALL))
    panel._menu_open = True
    windows.turn(False)
    panel._menu_open = False
    windows.turn(True)
    monkeypatch.setattr(QApplication, "activeModalWidget", lambda: panel)  # a dialog
    windows.turn(False)
    windows.turn(True)
    key(panel, K.Key_Escape)
    assert windows.back == [4242]


def test_a_click_doesnt_hold_it_wide_and_its_hotkey_does(browse, panel, windows):
    t = [0]
    panel.clock = lambda: t[0]

    def left_alone() -> bool:
        panel.hover.pointer_out(t[0])
        t[0] += 600_000
        panel._hover_tick()
        return panel.hover.wide

    _click_as_windows_does(panel, windows, row(panel, INSTALL))
    assert not left_alone() and panel.picked_row() is row(panel, INSTALL) and lit(panel) == [row(panel, INSTALL)]
    windows.turn(False)
    panel.take_keyboard()
    windows.turn(True)
    assert left_alone()
    windows.turn(False)  # another window: the hotkey's hold ends with it
    windows.turn(True)
    assert not left_alone()
