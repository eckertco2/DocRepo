"""Release 5.246 in the windows, offscreen (the design workspace's notes tasks plan, release D, decisions 1093 and 1089):
Tasks beside This page and All notes, kept per task; its rows, the page's tiles (release 5.245's), made and to make; a
made row's edits to its task; a row to make's name to its tile's words, and its Who, Due and Today making its task first;
Due typed in words; the keys a spreadsheet has; the order; Copy as table; and the capture window's task section, a tile's
fields (release 5.248) and its line coloured where its words are. ``test_page_tasks.py`` has the rest, without Qt. Made up."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import json  # noqa: E402
from datetime import date, datetime  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLineEdit  # noqa: E402

from docrepo import db, edits, markup, notes_page, page_tasks as pt  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.due_edit import DueEdit  # noqa: E402
from docrepo.ui import tile_edit  # noqa: E402
from docrepo.ui.page_tasks import COL  # noqa: E402

NOW = datetime(2026, 12, 4, 9, 30)  # a Friday
TODAY = NOW.date()
SETTINGS = Settings(me="P001")
INSTALL, RIGGING, MONITORING, CONTRACTOR = "T000008", "T000012", "T000011", "T000019"


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


LINES = [
    "# Fri 4 Dec 2026",
    "Crane day, the plan.",
    notes_page.task_line("Task: Rigging plan", RIGGING),
    notes_page.task_line("Book the alignment contractor", CONTRACTOR, 2),  # a made tile under it, a list item
    notes_page.tile_line("Book the crane"),  # tiles to make, as the page keeps them (release 5.245)
    notes_page.tile_line("Order the seals"),
    notes_page.tile_line("Check the guard", 1),
    "- A plain bullet about @Tom",
    "- " + markup.escape_inline("@Tom Becker Ring the crane hire **due, Fri."),  # words on a page (decision 657): no tile
    notes_page.task_line("Task: Draft monitoring plan", MONITORING),
]


@pytest.fixture
def setup(qapp, sample_root):
    conn, root, fs = sample_root
    edits.save_page(conn, root, fs, INSTALL, "\n".join(LINES), NOW)
    ctx = AppContext(conn, root, fs, SETTINGS, now=lambda: NOW)
    capture = CaptureWindow(ctx)
    w = BrowseWindow(ctx, capture)
    w.said = []
    w.say = lambda text, error=False: w.said.append((text, error))
    w.menus = []
    w.run_menu = lambda menu, at: w.menus.append([a.text() for a in menu.actions() if a.text()])
    w.show_browse()
    w.resize(1440, 900)
    yield w
    notes = w.task_pane.notes
    notes.save_now(leaving=True)  # the page's last words saved, and a tile the caret was in made, while docs.db is open
    w.hide()  # its focus gone now, not in a later test, after docs.db is closed
    QApplication.processEvents()
    notes.make_tiles = None
    w.task_pane._tiles_timer.stop()
    capture.deleteLater()


def folds(w, task_id: str) -> dict:
    return json.loads(db.get_state(w.conn, f"page_folds:{task_id}") or "{}")


def open_tasks(w, task_id: str = INSTALL):
    w.go_task(task_id)
    QApplication.processEvents()
    pane = w.task_pane
    pane.mode_buttons["tasks"].click()
    QApplication.processEvents()
    return pane, pane.tasks_view.table


def row_named(table, name: str) -> int:
    return next(i for i, r in enumerate(table.shown) if r.name == name)


def type_in(table, r: int, column: str, words: str, key=Qt.Key.Key_Return) -> None:
    """Edit a cell as you would: the cell current, F2, the words, then Enter (or Tab)."""
    editor = open_cell(table, r, column)
    editor.selectAll()
    QTest.keyClicks(editor, words)
    QTest.keyClick(editor, key)
    for _ in range(3):
        QApplication.processEvents()


def open_cell(table, r: int, column: str) -> QLineEdit:
    """F2 on a cell: its editor (found in the table, as a popup such as Who's list can leave no window active offscreen)."""
    table.window().activateWindow()
    table.setFocus()
    table.setCurrentCell(r, COL[column])
    QTest.keyClick(table, Qt.Key.Key_F2)
    return next(e for e in table.viewport().findChildren(QLineEdit) if e.isVisible())


# ---- the switch (decision 1093) ----
def test_tasks_shows_on_the_switch_when_the_page_has_a_tile(setup):
    w = setup
    pane = w.task_pane
    w.go_task(INSTALL)
    QApplication.processEvents()
    assert not pane.mode_strip.isHidden() and not pane.mode_buttons["tasks"].isHidden() and pane.mode_buttons["page"].isChecked()
    w.go_task(RIGGING)  # its page has no tile
    QApplication.processEvents()
    assert pane.mode_buttons["tasks"].isHidden() and not pane.tasks_mode


def test_tasks_lists_every_tile_in_the_page_s_order_and_is_kept_per_task(setup):
    w = setup
    pane, table = open_tasks(w)
    assert pane.tasks_mode and pane.notes_row.isHidden() and not pane.tasks_view.isHidden()
    assert [(r.name, r.made, r.level) for r in table.shown] == [
        ("Rigging plan", True, 0), ("Book the alignment contractor", True, 1), ("Book the crane", False, 0),
        ("Order the seals", False, 0), ("Check the guard", False, 1), ("Draft monitoring plan", True, 0)]
    seals = table.shown[3]
    assert (seals.who, seals.due, seals.state_words) == ("", "", pt.NOT_MADE)
    assert folds(w, INSTALL)["tasks"] is True
    assert "Order the seals · Not made yet" in pane.text() and "Ring the crane hire" not in pane.text()
    w.go_task(RIGGING)
    QApplication.processEvents()
    assert not pane.tasks_mode and not pane.notes_row.isHidden()
    w.go_task(INSTALL)  # kept: it opens on Tasks again
    QApplication.processEvents()
    assert pane.tasks_mode and pane.mode_buttons["tasks"].isChecked()
    pane.mode_buttons["page"].click()
    QApplication.processEvents()
    assert not pane.tasks_mode and not pane.notes_row.isHidden() and folds(w, INSTALL)["tasks"] is False


def test_a_tile_typed_on_the_page_offers_tasks(setup):
    w = setup
    pane = w.task_pane
    w.go_task(RIGGING)
    QApplication.processEvents()
    assert pane.mode_buttons["tasks"].isHidden()
    notes = pane.notes
    notes.setFocus()
    c = notes.textCursor()
    c.movePosition(c.MoveOperation.End)
    notes.setTextCursor(c)
    notes.textCursor().insertText("\n")
    notes.ctrl_t()  # a tile (release 5.245)
    notes.textCursor().insertText("Hire the crane")
    notes.save_now()  # the save after typing stops
    QApplication.processEvents()
    assert not pane.mode_buttons["tasks"].isHidden() and not pane.tasks_mode
    pane.mode_buttons["tasks"].click()
    QApplication.processEvents()
    assert [r.name for r in pane.tasks_view.table.shown] == ["Hire the crane"]


# ---- a made row's edits go to its task ----
def test_a_made_row_s_due_is_typed_in_words(setup):
    w = setup
    pane, table = open_tasks(w)
    r = row_named(table, "Rigging plan")
    type_in(table, r, "due", "tue")
    assert Model(w.conn).task(RIGGING).due == "2026-12-08"
    assert table.shown[r].due_shown(TODAY) == "Tue 8 Dec" and pane.tasks_mode
    assert table.currentRow() == r + 1 and table.currentColumn() == COL["due"]  # Enter went down a row
    assert pane.notes.tile(RIGGING).days is not None  # the tile reads the same task


def test_words_it_can_t_read_leave_the_due_as_it_was(setup):
    w = setup
    pane, table = open_tasks(w)
    r = row_named(table, "Rigging plan")
    editor = open_cell(table, r, "due")
    assert isinstance(editor, DueEdit)
    editor.selectAll()
    QTest.keyClicks(editor, "when the crane comes")
    assert not editor.hasAcceptableInput() and editor.said()[0] is False
    QTest.keyClick(editor, Qt.Key.Key_Return)  # not taken: the editor stays
    QApplication.processEvents()
    assert editor.isVisible() and table.state() == table.State.EditingState
    QTest.keyClick(editor, Qt.Key.Key_Escape)
    QApplication.processEvents()
    assert Model(w.conn).task(RIGGING).due == "2026-10-14"


def test_a_made_row_is_renamed_and_its_people_changed(setup):
    w = setup
    pane, table = open_tasks(w)
    r = row_named(table, "Rigging plan")
    type_in(table, r, "name", "Rigging plan for the lift")
    assert Model(w.conn).task(RIGGING).title == "Rigging plan for the lift"
    b = block_of(w, "Rigging plan")
    assert b.text() == "Rigging plan for the lift" and tile_edit.task_of(b) == RIGGING  # its tile on the page has the new title
    assert not tile_edit.renamed(b) and not pane.notes.document().isUndoAvailable()  # so leaving it renames nothing back
    r = row_named(table, "Rigging plan for the lift")
    type_in(table, r, "who", "Tom, Priya")
    assert Model(w.conn).task(RIGGING).assignees == ["P003", "P002"]
    assert table.shown[r].who == "Tom Becker, Priya Shah"


def test_who_refuses_a_name_not_on_the_people_list(setup):
    w = setup
    pane, table = open_tasks(w)
    r = row_named(table, "Rigging plan")
    editor = open_cell(table, r, "who")
    editor.selectAll()
    QTest.keyClicks(editor, "Tom, Bob")
    assert not editor.hasAcceptableInput() and "Bob" in editor.said()[1]
    QTest.keyClick(editor, Qt.Key.Key_Escape)
    QApplication.processEvents()
    assert Model(w.conn).task(RIGGING).assignees == ["P004"]


def test_today_is_a_box_space_and_a_click_change(setup):
    w = setup
    pane, table = open_tasks(w)
    r = row_named(table, "Rigging plan")
    table.setFocus()
    table.setCurrentCell(r, COL["today"])
    QTest.keyClick(table, Qt.Key.Key_Space)
    QApplication.processEvents()
    assert any(a.subject == RIGGING for a in Model(w.conn).today_items()) and table.shown[r].today
    rect = table.visualRect(table.model().index(r, COL["today"]))
    QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
    QApplication.processEvents()
    assert not any(a.subject == RIGGING for a in Model(w.conn).today_items()) and not table.shown[r].today


def test_the_circle_opens_the_state_menu_and_the_tile_follows(setup):
    w = setup
    pane, table = open_tasks(w)
    r = row_named(table, "Draft monitoring plan")
    rect = table.visualRect(table.model().index(r, COL["circle"]))
    QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
    assert w.menus and "In progress" in " ".join(w.menus[-1])
    w.set_state(MONITORING, "In progress", after=pane.notes.refresh_tiles)
    pane.refresh_tasks()
    assert table.shown[row_named(table, "Draft monitoring plan")].state == "In progress"
    assert pane.notes.tile(MONITORING).state == "In progress"


def test_a_made_row_s_menu_is_its_tile_s(setup):
    w = setup
    pane, table = open_tasks(w)
    r = row_named(table, "Rigging plan")
    table.menu_asked.emit(table.shown[r].key, QPoint(10, 10))
    assert any("Open" in x for x in w.menus[-1])


# ---- a row to make: its tile's words, or its task made first ----
def line_of(w, words: str) -> str:
    return next(b.text() for b in w.task_pane.notes.blocks() if words in b.text())


def block_of(w, words: str):
    return next(b for b in w.task_pane.notes.blocks() if words in b.text())


def made_now(w, title: str):
    return next((t for t in Model(w.conn).tasks.values() if t.title == title and not t.discarded), None)


def test_a_row_to_make_s_name_is_its_tile_s_words(setup):
    w = setup
    before = len(Model(w.conn).tasks)
    pane, table = open_tasks(w)
    type_in(table, row_named(table, "Order the seals"), "name", "Order the spare seals")
    b = block_of(w, "spare seals")
    assert b.text() == "Order the spare seals" and tile_edit.to_make(b)  # no operator written into a tile's words
    row = table.shown[row_named(table, "Order the spare seals")]
    assert not row.made and table.currentRow() == row_named(table, "Order the spare seals") + 1  # Enter went down
    pane.notes.save_now()
    assert "\\*\\*task, Order the spare seals" in Model(w.conn).pages[INSTALL]
    assert len(Model(w.conn).tasks) == before  # nothing made: it's still a tile to make
    pane.notes.undo()  # one step of the page's undo
    assert tile_edit.to_make(block_of(w, "Order the seals")) and line_of(w, "Order the seals") == "Order the seals"


def test_a_row_to_make_s_due_makes_its_task_then_sets_it_with_the_making_s_undo(setup):
    w = setup
    pane, table = open_tasks(w)
    type_in(table, row_named(table, "Book the crane"), "due", "15 dec")
    crane = made_now(w, "Book the crane")
    assert crane is not None and crane.due == "2026-12-15" and Model(w.conn).parents_of(crane.id) == [INSTALL]
    assert tile_edit.task_of(block_of(w, "Book the crane")) == crane.id  # the tile is its task's now
    row = table.shown[row_named(table, "Book the crane")]
    assert row.made and row.task_id == crane.id and row.due == "2026-12-15"
    assert f"[Book the crane](task:{crane.id})" in Model(w.conn).pages[INSTALL]
    assert w.said[-1][0] == "Book the crane is now a task, due Tue 15 Dec" and w._undo is not None, w.said
    w._undo()
    assert made_now(w, "Book the crane") is None  # discarded, its line words again
    assert f"task:{crane.id}" not in Model(w.conn).pages[INSTALL]


def test_a_row_to_make_s_who_and_today_make_its_task_and_undo_takes_both_back(setup):
    w = setup
    pane, table = open_tasks(w)
    type_in(table, row_named(table, "Order the seals"), "who", "Priya")
    seals = made_now(w, "Order the seals")
    assert seals is not None and seals.assignees == ["P002"]
    assert w.said[-1][0] == "Order the seals is now a task, for Priya Shah"
    r = row_named(table, "Book the crane")
    table.setFocus()
    table.setCurrentCell(r, COL["today"])
    QTest.keyClick(table, Qt.Key.Key_Space)
    QApplication.processEvents()
    crane = made_now(w, "Book the crane")
    assert crane is not None and any(a.subject == crane.id for a in Model(w.conn).today_items())
    assert table.shown[row_named(table, "Book the crane")].today and w.said[-1][0] == "Book the crane is now a task, on Today"
    w._undo()  # off Today first, so the making's Undo can take the task back
    assert made_now(w, "Book the crane") is None and not any(a.subject == crane.id for a in Model(w.conn).today_items())
    assert made_now(w, "Order the seals") is not None  # the other making stays


def test_a_row_to_make_s_circle_makes_it_now_or_shows_its_line(setup):
    w = setup
    pane, table = open_tasks(w)
    r = row_named(table, "Check the guard")
    rect = table.visualRect(table.model().index(r, COL["circle"]))
    QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
    assert w.menus[-1] == ["Make it now", "Show its line on the page"]
    w.run_menu = lambda menu, at: menu.actions()[0].trigger()  # Make it now
    table.state_asked.emit(table.shown[r].key, QPoint())
    QApplication.processEvents()
    assert made_now(w, "Check the guard") is None  # under Order the seals, a tile not made yet
    assert w.said[-1] == ("Check the guard is under a tile that isn't made yet: make that one first.", True)
    table.state_asked.emit(table.shown[row_named(table, "Order the seals")].key, QPoint())
    QApplication.processEvents()
    seals = made_now(w, "Order the seals")
    assert seals is not None and w.said[-1][0] == "Order the seals is now a task" and w._undo is not None
    assert table.shown[row_named(table, "Order the seals")].made
    table.state_asked.emit(table.shown[row_named(table, "Check the guard")].key, QPoint())
    QApplication.processEvents()
    guard = made_now(w, "Check the guard")
    assert guard is not None and Model(w.conn).parents_of(guard.id) == [seals.id]  # a tile under a tile: its subtask
    from docrepo.ui.page_tasks import show_line

    r = row_named(table, "Book the crane")
    show_line(pane, int(table.shown[r].key))
    QApplication.processEvents()
    assert not pane.tasks_mode and pane.notes.textCursor().block().text() == "Book the crane"


# ---- the keys, the order and Copy as table ----
def test_tab_goes_across_and_delete_empties_due(setup):
    w = setup
    pane, table = open_tasks(w)
    r = row_named(table, "Order the seals")
    table.setFocus()
    table.setCurrentCell(r, COL["name"])
    QTest.keyClick(table, Qt.Key.Key_Tab)
    assert table.currentColumn() == COL["who"]
    QTest.keyClick(table, Qt.Key.Key_Tab)
    assert table.currentColumn() == COL["due"]
    before = len(Model(w.conn).tasks)
    QTest.keyClick(table, Qt.Key.Key_Delete)  # an empty Due emptied: nothing to set, so nothing is made
    QApplication.processEvents()
    assert len(Model(w.conn).tasks) == before and tile_edit.to_make(block_of(w, "Order the seals"))


def test_a_head_sorts_the_rows_and_a_third_click_puts_the_page_s_order_back(setup):
    w = setup
    pane, table = open_tasks(w)
    view = pane.tasks_view
    head = table.horizontalHeader()
    head.sectionClicked.emit(COL["name"])
    assert [r.name for r in table.shown][:3] == ["Book the alignment contractor", "Book the crane", "Check the guard"]
    assert view.order.text() == "By Task"
    assert not view.page_order.isHidden()
    head.sectionClicked.emit(COL["name"])
    assert table.shown[0].name == "Rigging plan" and "last first" in view.order.text()
    head.sectionClicked.emit(COL["name"])
    assert table.shown[0].name == "Rigging plan" and table.shown[2].name == "Book the crane" and view.order.text() == "In the page's order"


def test_copy_as_table_puts_the_rows_on_the_clipboard_for_excel(setup):
    w = setup
    pane, table = open_tasks(w)
    pane.tasks_view.copy_button.click()
    text = QGuiApplication.clipboard().text()
    lines = text.splitlines()
    assert lines[0] == "Task\tWho\tDue\tState\tToday" and len(lines) == 7
    assert "Order the seals\t\t\tNot made yet\t" in lines and "Rigging plan\tMike Ortiz\t2026-10-14\tIn progress\t" in lines
    assert w.said[-1][0].startswith("Copied 6 tasks as a table")


def test_the_due_editor_reads_words_as_they_re_typed(qapp):
    e = DueEdit(date(2026, 12, 4))
    e.setText("fri")
    assert e.said() == (True, "Fri 11 Dec") and e.value() == "2026-12-11" and e.hasAcceptableInput()
    e.setText("")
    assert e.said() == (True, "") and e.value() == "" and e.hasAcceptableInput()
    e.setText("soonish")
    assert e.said()[0] is False and e.value() == "" and not e.hasAcceptableInput()
    e.deleteLater()


# ---- the capture window's task section (decision 1093) ----
@pytest.fixture
def capture(qapp, sample_root):
    conn, root, fs = sample_root
    w = CaptureWindow(AppContext(conn, root, fs, SETTINGS, now=lambda: NOW))
    w.show_capture()
    yield w
    QApplication.processEvents()
    w.hide()  # a window left showing can take focus in a later test, after its database is closed
    w.deleteLater()


CRANE = "Crane day.\n@Tom Becker Book the crane **due, Fri.\n**decision, the crane comes on Friday."


def test_the_capture_window_s_tasks_are_a_narrow_list_and_the_rest_keep_cards(capture):
    capture.set_task(INSTALL)
    capture.content.setPlainText(CRANE)
    capture.read_items()
    cards = capture.item_cards
    table = cards.tasks.table
    assert cards.cards[0] is cards.tasks and len(cards.cards) == 3 and cards.cards[-1].tick.text() == "Decision"
    row = cards.task_rows[0]
    assert (row.name, row.who, row.due, row.made) == ("Book the crane", "Tom Becker", "2026-12-11", False)
    assert table.isColumnHidden(COL["state"]) and table.item(0, COL["who"]).text() == "Tom"  # first names, no State
    assert table.item(0, COL["due"]).text() == "11 Dec" and table.item(0, COL["due"]).toolTip().startswith("Fri 11 Dec")
    assert table.editable(row, "who") and table.can_toggle(row)  # written on its line (``ItemCards.rewrite_in``)


def test_a_row_s_name_and_due_in_words_are_what_save_makes(capture):
    capture.set_task(INSTALL)
    capture.content.setPlainText(CRANE)
    capture.read_items()
    cards = capture.item_cards
    table = cards.tasks.table
    due_card = cards.cards[1]
    assert due_card.tick.isChecked()
    type_in(table, 0, "due", "15 dec")
    type_in(table, 0, "name", "Book the big crane")
    row = cards.task_rows[0]
    assert (row.name, row.due) == ("Book the big crane", "2026-12-15")
    assert not cards.cards[1].tick.isChecked()  # the line's **due, sentence is skipped: the Due typed here is the one
    assert capture.item_ov == {row.key: {"due": "2026-12-15", "title": "Book the big crane"}, cards.cards[1].key: {"off": True}}
    capture.save()
    m = Model(capture.ctx.conn)
    crane = next(t for t in m.tasks.values() if t.title == "Book the big crane")
    assert crane.due == "2026-12-15"


def test_a_row_s_circle_says_whether_save_makes_it(capture):
    capture.set_task(INSTALL)
    capture.content.setPlainText(CRANE)
    capture.read_items()
    cards = capture.item_cards
    menus, went = [], []
    cards.go.connect(went.append)

    def pick(text: str):
        def run(menu, _at) -> None:
            menus.append([a.text() for a in menu.actions() if a.text()])
            next(a for a in menu.actions() if a.text().startswith(text)).trigger()
        return run

    cards.run_menu = pick("Show its line")
    rect = cards.tasks.table.visualRect(cards.tasks.table.model().index(0, COL["circle"]))
    QTest.mouseClick(cards.tasks.table.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
    assert menus[-1] == ["Save makes it", "Show its line (line 2)"] and went == [1]
    cards.run_menu = pick("Save makes it")
    cards.tasks.table.state_asked.emit(cards.task_rows[0].key, QPoint())
    QApplication.processEvents()
    assert cards.task_rows[0].off and "task" not in cards.count.text()
    before = len(Model(capture.ctx.conn).tasks)
    capture.save()
    assert len(Model(capture.ctx.conn).tasks) == before


def tile_in(capture, words: str) -> None:
    """The content text holds ``words`` on a line of its own after the crane's lines, made a tile with Ctrl+T (release 5.245)."""
    c = capture.content.textCursor()
    c.movePosition(c.MoveOperation.End)
    c.insertBlock()
    c.insertText(words)
    capture.content.setTextCursor(c)
    capture.content.ctrl_t()
    capture.read_items()


def test_a_tile_s_who_and_today_are_its_fields_on_its_line(capture):
    """Since release 5.248 (decision 1088) a tile to make's Who and Today are its bubbles' fields: kept on the tile, its
    name staying its words, and written on its item line round the name, where Save reads them."""
    capture.set_task(INSTALL)
    capture.content.setPlainText(CRANE)
    tile_in(capture, "Order the seals")
    cards = capture.item_cards
    table = cards.tasks.table
    r = next(i for i, x in enumerate(table.shown) if x.name == "Order the seals")
    assert table.editable(table.shown[r], "who")
    type_in(table, r, "who", "Mike")
    capture.read_items()
    b = capture.content.document().lastBlock()
    assert b.text() == "Order the seals" and tile_edit.to_make(b)  # its name alone
    assert tile_edit.fields_of(b).who == (("P004", "Mike Ortiz"),)
    assert capture.content.plain().splitlines()[-1] == "- **task, @[Mike Ortiz](P004) Order the seals"
    row = next(x for x in cards.task_rows if x.name == "Order the seals")
    assert row.who == "Mike Ortiz"
    r = next(i for i, x in enumerate(table.shown) if x.name == "Order the seals")
    table.setFocus()
    table.setCurrentCell(r, COL["today"])
    QTest.keyClick(table, Qt.Key.Key_Space)
    capture.read_items()
    assert capture.content.plain().splitlines()[-1] == "- **task, @[Mike Ortiz](P004) Order the seals **today"
    assert next(x for x in cards.task_rows if x.name == "Order the seals").today
    capture.content.undo()  # one step of the text's undo
    b = capture.content.document().lastBlock()
    assert tile_edit.fields_of(b).who and not tile_edit.fields_of(b).today


def test_a_plain_line_s_who_is_written_after_its_marker(capture):
    capture.set_task(INSTALL)
    capture.content.setPlainText("- @Tom Becker Book the crane **due, Fri.")
    capture.read_items()
    table = capture.item_cards.tasks.table
    type_in(table, 0, "who", "Priya")
    assert capture.content.document().firstBlock().text() == "- @Priya Shah Book the crane **due, Fri."


def test_a_tile_s_operators_are_coloured_where_its_words_are(capture):
    capture.set_task(INSTALL)
    capture.content.setPlainText("Crane day.")
    tile_in(capture, "@Mike Ortiz Order the seals **due, Fri.")
    b = capture.content.document().lastBlock()
    assert tile_edit.to_make(b) and b.text() == "@Mike Ortiz Order the seals **due, Fri."
    _tint, spans, _found = capture.highlighter._colours(b)
    assert [(s, n, kind) for s, n, kind in spans] == [(0, len("@Mike Ortiz"), "person"), (b.text().index("**due"), len("**due,"), "type")]

