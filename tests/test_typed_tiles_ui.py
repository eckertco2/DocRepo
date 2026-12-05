"""Tiles you type in the windows, offscreen (release 5.245, the design workspace's ``docs/mods/notes-tasks-plan.md``,
release A): Ctrl+T, Enter, Tab and Shift+Tab in the capture window's text and on a notes page; a page's tiles to make made
once the caret has left them, with the message's Undo; a made tile renamed, taken off the page, opened and hovered.
``test_typed_tiles.py`` has the rest, without Qt. Every name here is made up."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent, QTextCursor  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from docrepo import edits, notes_page, task_tile  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.ui import tile_edit  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow, ContentEdit  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.notes_edit import NotesEdit  # noqa: E402

NOW = datetime(2026, 10, 16, 9, 45)
SETTINGS = Settings(me="P001")
INSTALLATION = "T000008"
CTRL = Qt.KeyboardModifier.ControlModifier


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def key(edit, k, mods=Qt.KeyboardModifier.NoModifier) -> None:
    QTest.keyClick(edit, k, mods)


def to_end(edit) -> None:
    c = edit.textCursor()
    c.movePosition(QTextCursor.MoveOperation.End)
    edit.setTextCursor(c)


def move(edit, at: QPoint) -> None:
    """The pointer moved to ``at`` on the box, no button held: sent as an event, since QTest.mouseMove sends nothing when
    the pointer is already there."""
    view = edit.viewport()
    QApplication.sendEvent(view, QMouseEvent(QEvent.Type.MouseMove, QPointF(at), QPointF(view.mapToGlobal(at)), Qt.MouseButton.NoButton,
                                             Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))


def tiles(edit) -> list[tuple[str, int]]:
    return [(b.text(), tile_edit.depth_of(b)) for b in edit.blocks() if tile_edit.is_tile(b)]


# ---- the capture window's text ----
@pytest.fixture
def content(qapp):
    e = ContentEdit()
    e.resize(600, 300)
    e.show()
    yield e
    e.close()
    e.deleteLater()


def test_ctrl_t_enter_and_tab_type_a_list_of_tiles(content):
    QTest.keyClicks(content, "Notes first")
    key(content, Qt.Key.Key_Return)
    key(content, Qt.Key.Key_T, CTRL)  # an empty line: an empty tile, the caret in its name
    QTest.keyClicks(content, "Book the crane")
    key(content, Qt.Key.Key_Return)  # at its end: the next tile
    QTest.keyClicks(content, "Ring Tom Becker")
    key(content, Qt.Key.Key_Tab)  # under the tile above: its subtask
    key(content, Qt.Key.Key_Return)
    QTest.keyClicks(content, "Check the - rigging")
    key(content, Qt.Key.Key_Return)
    key(content, Qt.Key.Key_Return)  # an empty tile: a plain line
    QTest.keyClicks(content, "After")
    assert tiles(content) == [("Book the crane", 0), ("Ring Tom Becker", 1), ("Check the - rigging", 1)]
    value = content.value()
    assert value == ("Notes first\n" + "\n".join([notes_page.tile_line("Book the crane"), notes_page.tile_line("Ring Tom Becker", 1),
                                                  notes_page.tile_line("Check the - rigging", 1)]) + "\nAfter", True)
    assert content.plain() == "Notes first\n- **task, Book the crane\n  - **task, Ring Tom Becker\n  - **task, Check the - rigging\nAfter"
    content.set_value(*value)  # a draft, say, comes back as tiles
    assert tiles(content) == [("Book the crane", 0), ("Ring Tom Becker", 1), ("Check the - rigging", 1)]
    assert content.value() == value
    # Shift+Tab brings a subtask out.
    b = next(x for x in content.blocks() if x.text() == "Ring Tom Becker")
    content.setTextCursor(QTextCursor(b))
    key(content, Qt.Key.Key_Backtab)
    assert ("Ring Tom Becker", 0) in tiles(content)


def test_ctrl_t_makes_a_line_or_each_selected_line_a_tile_and_back(content):
    content.set_value("Order spares\nplain words\n# Not a heading here", False)
    c = content.textCursor()
    c.movePosition(QTextCursor.MoveOperation.Start)
    c.movePosition(QTextCursor.MoveOperation.Down, QTextCursor.MoveMode.KeepAnchor)
    content.setTextCursor(c)
    key(content, Qt.Key.Key_T, CTRL)
    assert tiles(content) == [("Order spares", 0)]  # a selection ending at a line's start leaves that line be
    key(content, Qt.Key.Key_T, CTRL)
    assert tiles(content) == []  # on a tile to make alone: words again
    c.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
    content.setTextCursor(c)
    key(content, Qt.Key.Key_T, CTRL)
    assert tiles(content) == [("Order spares", 0), ("plain words", 0)]
    content.setTextCursor(QTextCursor(content.document().firstBlock()))
    key(content, Qt.Key.Key_T, CTRL)  # again on a tile to make: words again
    assert tiles(content) == [("plain words", 0)]
    assert content.value()[0].split("\n")[0] == "Order spares"


def test_the_capture_window_s_item_cards_read_its_tiles(qapp, sample_root):
    """The capture window reads items from ``plain()``: a tile to make is a **task, item, made at Save."""
    conn, root, fs = sample_root
    capture = CaptureWindow(AppContext(conn, root, fs, SETTINGS, now=lambda: NOW))
    try:
        capture.content.set_value(notes_page.tile_line("Book the crane") + "\n" + notes_page.tile_line("Ring Tom Becker", 1), True)
        assert capture.content.takes_tiles
        assert capture.content.plain() == "- **task, Book the crane\n  - **task, Ring Tom Becker"
    finally:
        capture.deleteLater()


# ---- a notes page alone ----
@pytest.fixture
def notes(qapp):
    titles = {"T000020": "Book the 50 t crane"}
    made: list[list] = []

    def tile_for(task_id):
        if task_id not in titles:
            return None
        return task_tile.Tile(task_id, titles[task_id], "Not started", "", False, "", -1, "", (None, None, None), None, False)

    def make(pend):
        made.append(list(pend))
        out = []
        for name, _parent in pend:
            task_id = f"T{len(titles) + 20:06d}"
            titles[task_id] = name
            out.append(task_id)
        return out

    e = NotesEdit()
    e.resize(700, 400)
    e.page_task = INSTALLATION
    e.tile_of = tile_for
    e.make_tiles = make
    e.made = made
    e.show()
    e.activateWindow()
    e.setFocus()
    QApplication.processEvents()
    yield e
    e.close()
    e.deleteLater()


def type_tiles(notes) -> None:
    notes.set_page("# Fri 16 Oct 2026\n[Book the 50 t crane](task:T000020)\nLast line.")
    to_end(notes)
    key(notes, Qt.Key.Key_Return)
    key(notes, Qt.Key.Key_T, CTRL)
    QTest.keyClicks(notes, "Order spares")
    key(notes, Qt.Key.Key_Return)
    QTest.keyClicks(notes, "Ring the vendor")
    key(notes, Qt.Key.Key_Tab)


def test_a_page_s_tiles_are_made_once_the_caret_has_left_them(notes):
    if not notes.hasFocus():
        pytest.skip("the offscreen platform gave the page no focus")
    type_tiles(notes)
    notes.save_now()
    assert notes.made == [[("Order spares", None)]]  # the caret is still in Ring the vendor
    assert notes.page().split("\n")[-1] == notes_page.tile_line("Ring the vendor", 1)
    key(notes, Qt.Key.Key_Up)
    notes.save_now()
    assert notes.made[1] == [("Ring the vendor", "T000021")]  # under the tile above, made the time before
    assert notes.page().split("\n")[-3:] == ["Last line.", "[Order spares](task:T000021)", "  - [Ring the vendor](task:T000022)"]
    assert not notes.document().isUndoAvailable()  # Undo is the message's, which takes the tasks back


def test_a_tile_to_make_read_from_the_page_waits_until_the_caret_has_been_in_it(notes):
    if not notes.hasFocus():
        pytest.skip("the offscreen platform gave the page no focus")
    notes.set_page("Words\n" + notes_page.tile_line("Order spares") + "\nLast line.")
    notes.setTextCursor(QTextCursor(notes.document().firstBlock()))
    notes.save_now()
    assert notes.made == []  # a tile kept on the page isn't made by opening it
    key(notes, Qt.Key.Key_Down)
    key(notes, Qt.Key.Key_Down)
    notes.save_now()
    assert notes.made == [[("Order spares", None)]]


def test_a_made_tile_is_renamed_and_taken_off_the_page(notes):
    notes.set_page("[Book the 50 t crane](task:T000020)\nLast line.")
    renamed, removed = [], []
    notes.tile_renamed.connect(lambda t, name: renamed.append((t, name)))
    notes.tile_removed.connect(lambda t, title: removed.append((t, title)))
    b = notes.document().firstBlock()
    assert b.text() == "Book the 50 t crane" and tile_edit.task_of(b) == "T000020"
    c = QTextCursor(b)
    c.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    notes.setTextCursor(c)
    QTest.keyClicks(notes, " today")
    key(notes, Qt.Key.Key_Down)
    assert renamed == [("T000020", "Book the 50 t crane today")]
    assert notes.page().split("\n")[0] == "[Book the 50 t crane today](task:T000020)"
    c = QTextCursor(notes.document().firstBlock())
    c.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
    notes.setTextCursor(c)
    key(notes, Qt.Key.Key_Delete)
    key(notes, Qt.Key.Key_Backspace)  # on its empty name: the line goes, the task stays
    assert removed == [("T000020", "Book the 50 t crane today")]
    assert "task:T000020" not in notes.page()


def test_ctrl_click_opens_a_made_tile_and_its_name_is_its_card(notes):
    notes.set_page("[Book the 50 t crane](task:T000020)\nLast line.")
    QApplication.processEvents()
    b = notes.document().firstBlock()
    at = notes.cursorRect(QTextCursor(b)).center() + QPoint(20, 0)
    opened, hovered = [], []
    notes.open_ref.connect(opened.append)
    notes.tile_hover.connect(hovered.append)
    QTest.mouseClick(notes.viewport(), Qt.MouseButton.LeftButton, pos=at)
    assert opened == [] and notes.textCursor().block() == b  # a click: the caret in its name
    QTest.mouseClick(notes.viewport(), Qt.MouseButton.LeftButton, CTRL, at)
    assert opened == ["T000020"]
    move(notes, at)
    assert hovered[-1:] == ["T000020"] and notes.tile_rect() is not None
    move(notes, notes.cursorRect(QTextCursor(b.next())).center() + QPoint(200, 0))
    assert hovered[-1] == ""


def test_a_tile_s_circle_is_drawn_dashed_until_it_s_made(notes):
    notes.set_page(notes_page.tile_line("Order spares") + "\n[Book the 50 t crane](task:T000020)")
    first, second = notes.document().firstBlock(), notes.document().firstBlock().next()
    assert tile_edit.to_make(first) and not tile_edit.to_make(second)
    assert tile_edit.circle_rect(notes, first).width() == tile_edit.CIRCLE
    assert notes.tile_parts(second) and notes.tile_parts(second)[0][1] == "circle"


# ---- in the browse window ----
@pytest.fixture
def window(qapp, sample_root):
    conn, root, fs = sample_root
    ctx = AppContext(conn, root, fs, SETTINGS, now=lambda: NOW)
    capture = CaptureWindow(ctx)
    w = BrowseWindow(ctx, capture)
    w.said = []
    w.say = lambda text, error=False: w.said.append((text, error))
    w.show_browse()
    w.resize(1440, 900)
    w.go_task(INSTALLATION)
    QApplication.processEvents()
    yield w
    capture.deleteLater()


def test_the_page_makes_its_tiles_with_undo(window):
    w = window
    notes = w.task_pane.notes
    made = notes.make_tiles([("Order spares", None), ("Ring the vendor", 0)])
    m = Model(w.conn)
    a, b = made
    assert m.parents_of(a) == [INSTALLATION] and m.parents_of(b) == [a]
    assert w.said[-1] == ("2 tasks made", False) and w.toast.undo.isVisible() and w.toast.undo.text() == "Undo"
    assert w.model().tasks[a].title == "Order spares"  # the Model kept, brought up to date
    page = notes.page() + f"\n{notes_page.task_line('Order spares', a)}\n{notes_page.task_line('Ring the vendor', b, 2)}"
    edits.save_page(w.conn, w.ctx.data_root, w.ctx.fs, INSTALLATION, page, NOW)  # as the page's save left it
    w.load_notes(INSTALLATION)
    assert [tile_edit.task_of(x) for x in notes.blocks()][-2:] == [a, b]
    w._status_link("undo")
    m = Model(w.conn)
    assert m.tasks[a].discarded and m.tasks[b].discarded
    assert w.said[-1][0] == "Undone: the 2 tasks are discarded, their lines plain words again."
    assert notes.page().split("\n")[-2:] == ["- Order spares", "  - Ring the vendor"]


def test_a_made_tile_renamed_renames_its_task_and_one_taken_off_offers_discard(window):
    w = window
    notes = w.task_pane.notes
    (a,) = notes.make_tiles([("Order spares", None)])
    notes.tile_renamed.emit(a, "Order the spare seals")
    assert Model(w.conn).tasks[a].title == "Order the spare seals"
    assert w.said[-1] == ("Renamed Order spares to Order the spare seals.", False)
    notes.tile_removed.emit(a, "Order the spare seals")
    assert w.said[-1] == ("Order the spare seals is still a task", False)
    assert w.toast.undo.text() == "Discard it" and w.toast.undo.isVisible()
    asked = []
    w.discard_task = asked.append
    w._status_link("undo")
    assert asked == [a]


def test_resting_on_a_made_tile_s_name_arms_its_card(window, monkeypatch):
    """Release 5.218's card (decision 942), beside the tile's line; off its name, the card goes."""
    w = window
    notes = w.task_pane.notes
    cards, shown = w.task_cards, []
    monkeypatch.setattr(cards, "on", lambda: True)
    monkeypatch.setattr(cards.preview, "show_for", lambda anchor, task_id, side=None, note="": shown.append((task_id, anchor)))
    monkeypatch.setattr(type(w), "isActiveWindow", lambda self: True)
    notes.tile_hover.emit("T000012")
    assert shown == [("T000012", notes.tile_rect)] and cards.source is notes
    notes.tile_hover.emit("")
    assert cards.source is None
