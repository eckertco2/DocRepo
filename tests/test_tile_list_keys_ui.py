"""A tile's bubbles while a list is open over them, offscreen (release 5.344, decisions 1750 and 1751): Tab, Shift+Tab and
Ctrl+Tab move on at the first press, and Backspace in an empty ⋯ takes its last pick off. An open list gets the
keyboard's keys and hands what it doesn't use straight to its box, past the bubbles' own filter, so the keys here go
where Windows sends them: to the list's window while one is open. ``test_tile_fields_ui.py`` has the bubbles with their
lists shut. Every name here is made up."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QTextCursor  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from docrepo import notes_page, task_tile  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.save import item_names  # noqa: E402
from docrepo.tile_fields import Fields, Pick, line_words  # noqa: E402
from docrepo.ui import tile_edit  # noqa: E402
from docrepo.ui.due_edit import DueEdit  # noqa: E402
from docrepo.ui.notes_edit import NotesEdit  # noqa: E402
from docrepo.ui.page_tasks import WhoEdit  # noqa: E402
from docrepo.ui.tile_bubbles import DUE, MORE, NAME, WHO, MoreEdit  # noqa: E402

DAY = datetime(2026, 12, 7, 9, 30).date()  # a Monday
SETTINGS = Settings(me="P001")
CTRL = Qt.KeyboardModifier.ControlModifier
SHIFT = Qt.KeyboardModifier.ShiftModifier
NONE = Qt.KeyboardModifier.NoModifier


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def notes(qapp, sample_root):
    names = item_names(Model(sample_root[0]), SETTINGS)
    e = NotesEdit()
    e.resize(760, 420)
    e.page_task = "T000008"
    e.tile_of = lambda _task_id: None
    e.make_tiles = lambda pend: [f"T{n + 900:06d}" for n, _ in enumerate(pend)]
    e.tile_names = lambda: names
    e.tile_today = lambda: DAY
    e.show()
    e.activateWindow()
    e.setFocus()
    QApplication.processEvents()
    if not e.hasFocus():
        pytest.skip("the offscreen platform gave the box no focus")
    yield e
    e.bubbles.close()
    e.close()
    e.deleteLater()


def send(notes, k, mods=NONE) -> None:
    """A key as Windows gives it: to the open list's window, else to the box's."""
    popup = QApplication.activePopupWidget()
    QTest.keyClick((popup or notes).windowHandle(), k, mods)
    QTest.qWait(30)


def open_tile(notes, fields: Fields | None = None):
    line = notes_page.tile_line(line_words("Book the crane", fields) if fields else "Book the crane")
    notes.set_page("Words first\n" + line + "\nLast line.")
    b = notes.document().findBlockByNumber(1)
    c = QTextCursor(b)
    c.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    notes.setTextCursor(c)
    return b


def to_who(notes) -> None:
    """Who's bubble, whose list opens with it."""
    send(notes, Qt.Key.Key_Tab, CTRL)
    QTest.qWait(30)
    bub = notes.bubbles
    assert bub.part == WHO and isinstance(bub.editor, WhoEdit) and bub._list_open()
    assert QApplication.activePopupWidget() is bub.editor.completer().popup()


def to_more(notes) -> None:
    for _ in range(3):
        send(notes, Qt.Key.Key_Tab, CTRL)
    QTest.qWait(30)
    bub = notes.bubbles
    assert bub.part == MORE and isinstance(bub.editor, MoreEdit) and bub._list_open()


@pytest.mark.parametrize("mods", [NONE, CTRL])
def test_tab_in_who_with_its_list_open_moves_on_at_once(notes, mods):
    open_tile(notes)
    to_who(notes)
    send(notes, Qt.Key.Key_Tab, mods)
    bub = notes.bubbles
    assert bub.part == DUE and isinstance(bub.editor, DueEdit)  # one press, not one to shut the list and one to move
    assert QApplication.activePopupWidget() is None


@pytest.mark.parametrize("mods", [SHIFT, CTRL | SHIFT])
def test_shift_tab_in_who_with_its_list_open_goes_back_at_once(notes, mods):
    b = open_tile(notes)
    to_who(notes)
    send(notes, Qt.Key.Key_Backtab if mods == SHIFT else Qt.Key.Key_Tab, mods)
    bub = notes.bubbles
    assert bub.part == NAME and bub.editor is None and QApplication.activePopupWidget() is None
    assert notes.hasFocus() and notes.textCursor().block() == b


def test_tab_takes_the_row_the_arrows_are_on_and_moves_on(notes):
    """As Tab on a list's row does anywhere: the person is taken, and here the caret goes on to Due with the same press."""
    b = open_tile(notes)
    to_who(notes)
    popup = QApplication.activePopupWidget()
    first = popup.model().index(0, 0).data()
    send(notes, Qt.Key.Key_Down)
    send(notes, Qt.Key.Key_Tab)
    bub = notes.bubbles
    assert bub.part == DUE and QApplication.activePopupWidget() is None
    assert [name for _pid, name in tile_edit.fields_of(b).who] == [first]


def test_what_is_typed_in_who_is_taken_when_tab_moves_on(notes):
    b = open_tile(notes)
    to_who(notes)
    name = QApplication.activePopupWidget().model().index(0, 0).data()
    for c in name:
        popup = QApplication.activePopupWidget()
        QTest.keyClick((popup or notes).windowHandle(), c)
    QTest.qWait(30)
    send(notes, Qt.Key.Key_Tab)
    assert notes.bubbles.part == DUE
    assert [n for _pid, n in tile_edit.fields_of(b).who] == [name]


def test_tab_in_more_with_its_list_open_goes_back_to_the_name(notes):
    b = open_tile(notes)
    to_more(notes)
    send(notes, Qt.Key.Key_Tab)
    bub = notes.bubbles
    assert bub.part == NAME and bub.editor is None and QApplication.activePopupWidget() is None
    assert tile_edit.fields_of(b) == Fields() and b.text() == "Book the crane"


def test_tab_on_a_kind_s_row_in_more_waits_for_its_value(notes):
    """A row that takes a value, with the arrows on it: Tab does what Enter on it does, and the bubble stays for the value."""
    open_tile(notes)
    to_more(notes)
    popup = QApplication.activePopupWidget()
    rows = [popup.model().index(n, 0).data() for n in range(popup.model().rowCount())]
    for _ in range(rows.index("label") + 1):
        send(notes, Qt.Key.Key_Down)
    send(notes, Qt.Key.Key_Tab)
    QTest.qWait(30)
    bub = notes.bubbles
    assert bub.part == MORE and bub.editor is not None and bub.editor.text() == "label, "


def test_backspace_in_an_empty_more_takes_its_last_pick_off_with_the_list_open(notes):
    b = open_tile(notes, Fields(more=(Pick("label", "rigging"), Pick("urgent"))))
    to_more(notes)
    send(notes, Qt.Key.Key_Backspace)
    assert tile_edit.fields_of(b).more == (Pick("label", "rigging"),)
    assert notes.bubbles.part == MORE and notes.bubbles.editor is not None  # still in ⋯, for the next one


# ---- a tile that's a task already: its changes go to the task ----
def made_tile(notes, fields: Fields):
    """The caret on a made tile, its task's fields as given; returns what it sends its task."""
    notes.tile_of = lambda task_id: task_tile.Tile(task_id, "Book the 50 t crane", "Not started", "", False, "", -1, "",
                                                   (None, None, None), None, False) if task_id == "T000020" else None
    notes.tile_fields_of = lambda task: fields if task == "T000020" else Fields()
    changed: list[tuple] = []
    notes.tile_field_changed.connect(lambda task, what, value: changed.append((task, what, value)))
    notes.set_page("Words first\n" + "[Book the 50 t crane](task:T000020)" + "\nLast line.")
    c = QTextCursor(notes.document().findBlockByNumber(1))
    c.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    notes.setTextCursor(c)
    assert tile_edit.task_of(notes.document().findBlockByNumber(1)) == "T000020"
    return changed


def test_tab_on_a_made_tile_s_row_changes_its_task_once_and_moves_on(notes):
    changed = made_tile(notes, Fields())
    to_who(notes)
    popup = QApplication.activePopupWidget()
    send(notes, Qt.Key.Key_Down)
    name = popup.currentIndex().data()
    send(notes, Qt.Key.Key_Tab)
    assert notes.bubbles.part == DUE and QApplication.activePopupWidget() is None
    assert [(task, what, [who for _, who in value]) for task, what, value in changed] == [("T000020", "who", [name])]


def test_tab_on_a_made_tile_with_nothing_picked_changes_nothing(notes):
    changed = made_tile(notes, Fields())
    to_who(notes)
    send(notes, Qt.Key.Key_Tab)
    assert notes.bubbles.part == DUE and not changed


def test_backspace_on_a_made_tile_s_empty_more_takes_one_pick_off_its_task(notes):
    changed = made_tile(notes, Fields(more=(Pick("label", "rigging"), Pick("urgent"))))
    to_more(notes)
    send(notes, Qt.Key.Key_Backspace)
    assert changed == [("T000020", "unpick", Pick("urgent"))] and notes.bubbles.part == MORE


# ---- the list's other keys are as they were ----
def test_escape_and_enter_with_the_list_open_still_go_back_to_the_name(notes):
    b = open_tile(notes)
    to_who(notes)
    send(notes, Qt.Key.Key_Escape)  # the list shuts, as it always did
    if notes.bubbles.editor is not None:
        send(notes, Qt.Key.Key_Escape)
    assert notes.bubbles.part == NAME and notes.bubbles.editor is None and tile_edit.fields_of(b) == Fields()
    to_who(notes)
    popup = QApplication.activePopupWidget()
    send(notes, Qt.Key.Key_Down)
    name = popup.currentIndex().data()
    send(notes, Qt.Key.Key_Return)  # takes the row
    if notes.bubbles.editor is not None:
        send(notes, Qt.Key.Key_Return)
    assert notes.bubbles.part == NAME and [who for _, who in tile_edit.fields_of(b).who] == [name]


def test_typing_with_the_list_open_still_narrows_it(notes):
    open_tile(notes)
    to_who(notes)
    popup = QApplication.activePopupWidget()
    before = popup.model().rowCount()
    send(notes, Qt.Key.Key_M)
    assert notes.bubbles.editor.text().lower() == "m" and 0 < popup.model().rowCount() < before


# ---- the arrows off the list's end put back what was in the box (decision 1754) ----
def who_with_someone(notes):
    """A tile to make with one person, and Who open on it again; returns the block, their name and the box's words."""
    b = open_tile(notes)
    to_who(notes)
    popup = QApplication.activePopupWidget()
    send(notes, Qt.Key.Key_Down)
    name = popup.currentIndex().data()
    send(notes, Qt.Key.Key_Tab)  # taken, and on to Due
    send(notes, Qt.Key.Key_Backtab, SHIFT)
    QTest.qWait(30)
    bub = notes.bubbles
    assert bub.part == WHO and bub._list_open() and bub.editor.text().startswith(name)
    return b, name, bub.editor.text()


@pytest.mark.parametrize("keys", [(Qt.Key.Key_Down, Qt.Key.Key_Up), (Qt.Key.Key_Up, Qt.Key.Key_Down)])
def test_the_arrows_off_the_end_of_who_s_list_keep_who_is_there(notes, keys):
    """Down then Up, or Up then Down, leaves no row picked: the box reads what it read, not nothing."""
    b, name, words = who_with_someone(notes)
    for k in keys:
        send(notes, k)
    assert not QApplication.activePopupWidget().currentIndex().isValid()
    assert notes.bubbles.editor.text() == words
    send(notes, Qt.Key.Key_Tab)
    assert notes.bubbles.part == DUE and [who for _, who in tile_edit.fields_of(b).who] == [name]


def test_the_arrows_off_the_end_of_a_kind_s_values_keep_the_kind(notes):
    open_tile(notes)
    to_more(notes)
    popup = QApplication.activePopupWidget()
    rows = [popup.model().index(n, 0).data() for n in range(popup.model().rowCount())]
    for _ in range(rows.index("lead") + 1):
        send(notes, Qt.Key.Key_Down)
    send(notes, Qt.Key.Key_Return)
    QTest.qWait(30)
    bub = notes.bubbles
    assert bub.editor.text() == "lead, " and bub._list_open()
    send(notes, Qt.Key.Key_Down)
    send(notes, Qt.Key.Key_Up)
    assert bub.editor is not None and bub.editor.text() == "lead, "


@pytest.mark.parametrize("leave", [Qt.Key.Key_Tab, Qt.Key.Key_Escape])
def test_the_arrows_off_the_end_change_nothing_on_a_made_tile_s_task(notes, leave):
    """The worst of it: a task that's there lost its people, at Tab or at Esc."""
    changed = made_tile(notes, Fields(who=(("P004", "Mike Ortiz"),)))
    to_who(notes)
    assert notes.bubbles.editor.text().startswith("Mike Ortiz")
    send(notes, Qt.Key.Key_Down)
    send(notes, Qt.Key.Key_Up)
    assert notes.bubbles.editor.text().startswith("Mike Ortiz")
    send(notes, leave)
    if leave == Qt.Key.Key_Escape and notes.bubbles.editor is not None:
        send(notes, leave)  # the first put the list away
    assert notes.bubbles.editor is None or notes.bubbles.part == DUE
    assert not changed
