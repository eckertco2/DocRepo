"""Tab and Shift+Tab on several selected lines, offscreen (release 5.329, the design workspace's
``docs/mods/email-notes-2026-12-29-plan.md``, decisions 1617 and 1618): the list items and tiles among them a level in or
out together, or not at all, in the capture window's text and on a notes page. Every name here is made up."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QTextCursor  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLineEdit, QVBoxLayout, QWidget  # noqa: E402

from docrepo import notes_page, task_tile  # noqa: E402
from docrepo.ui import tile_edit  # noqa: E402
from docrepo.ui.capture_window import ContentEdit  # noqa: E402
from docrepo.ui.notes_edit import NotesEdit  # noqa: E402

SHIFT = Qt.KeyboardModifier.ShiftModifier
ALT_SHIFT = Qt.KeyboardModifier.AltModifier | SHIFT
TAB, BACK = (Qt.Key.Key_Tab, Qt.KeyboardModifier.NoModifier), (Qt.Key.Key_Backtab, SHIFT)
KEYS = {"Tab": (TAB, BACK), "Shift+Tab as Tab": (TAB, (Qt.Key.Key_Tab, SHIFT)),
        "arrows": ((Qt.Key.Key_Right, ALT_SHIFT), (Qt.Key.Key_Left, ALT_SHIFT))}


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


class _Box:
    """A box of either kind, read and written the same way."""

    def __init__(self, edit) -> None:
        self.edit = edit

    def put(self, *lines: str) -> None:
        text = "\n".join(lines)
        if isinstance(self.edit, NotesEdit):
            self.edit.set_page(text)
        else:
            self.edit.set_value(text, True)

    def lines(self) -> list[str]:
        return (self.edit.page() if isinstance(self.edit, NotesEdit) else self.edit.value()[0]).split("\n")

    def select(self, first: int, last: int, up: bool = False, at_start: bool = False) -> None:
        """Lines ``first`` to ``last`` from the middle of one to the middle of the other, made downwards or ``up``wards;
        ``at_start``: the last only reached at its start."""
        doc = self.edit.document()
        a, b = doc.findBlockByNumber(first), doc.findBlockByNumber(last)
        ends = [a.position() + (1 if a.length() > 2 else 0), b.position() + (0 if at_start else min(2, b.length() - 1))]
        if up:
            ends.reverse()
        c = QTextCursor(doc)
        c.setPosition(ends[0])
        c.setPosition(ends[1], QTextCursor.MoveMode.KeepAnchor)
        self.edit.setTextCursor(c)

    def selection(self) -> tuple[int, int]:
        c = self.edit.textCursor()
        return c.anchor(), c.position()

    def press(self, k) -> None:
        QTest.keyClick(self.edit, *k)


@pytest.fixture(params=["capture", "page"])
def box(request, qapp):
    edit = ContentEdit() if request.param == "capture" else NotesEdit()
    edit.resize(600, 400)
    edit.show()
    yield _Box(edit)
    edit.close()
    edit.deleteLater()


def make(name: str, depth: int = 0) -> str:
    return notes_page.tile_line(name, depth)


@pytest.mark.parametrize("up", [False, True], ids=["down", "up"])
@pytest.mark.parametrize("keys", KEYS.values(), ids=list(KEYS))
def test_selected_items_move_together_and_back_and_stay_selected(box, keys, up):
    start = ["- Guard", "- Rails", "  - Left", "    - Bolts", "- Paint"]
    box.put(*start)
    box.select(1, 3, up)
    held = box.selection()
    box.press(keys[0])
    assert box.lines() == ["- Guard", "  - Rails", "    - Left", "      - Bolts", "- Paint"]
    assert box.selection() == held
    box.press(keys[0])
    assert box.lines() == ["- Guard", "    - Rails", "      - Left", "        - Bolts", "- Paint"]
    box.press(keys[1])
    box.press(keys[1])
    assert box.lines() == start and box.selection() == held


def test_one_undo_puts_the_whole_block_back(box):
    start = ["1. Pump", "2. Valve", "  - Seat", "- [ ] Tag it", make("Book the crane"), make("Ring Dana", 1)]
    box.put(*start)
    before = box.lines()
    box.select(1, 5)
    box.press(TAB)
    moved = box.lines()
    assert moved == ["1. Pump", "  1. Valve", "    - Seat", "  - [ ] Tag it", make("Book the crane", 1), make("Ring Dana", 2)]
    box.edit.undo()  # the one step there is
    assert box.lines() == before and not box.edit.document().isUndoAvailable()
    box.edit.redo()
    assert box.lines() == moved


@pytest.mark.parametrize("up", [False, True], ids=["down", "up"])
def test_out_moves_whole_or_not_at_all(box, up):
    start = ["- Guard", "  - Rails", "- Paint", "  - Primer"]
    box.put(*start)
    box.select(1, 3, up)
    box.press(BACK)  # Paint is at the first level
    assert box.lines() == start and not box.edit.document().isUndoAvailable()
    box.put("- Guard", "  1. Rails", "    - Left", "  2. Paint")
    box.select(1, 3, up)
    box.press(BACK)
    assert box.lines() == ["- Guard", "1. Rails", "  - Left", "2. Paint"]


@pytest.mark.parametrize("up", [False, True], ids=["down", "up"])
def test_plain_lines_headings_and_blanks_stay_and_don_t_stop_the_rest(box, up):
    start = ["Before", "- Guard", "", "# Rigging plan", "- Rails", "After"]
    box.put(*start)
    box.select(0, 5, up)  # the caret on a plain line, whichever way it was made
    box.press(TAB)
    moved = ["Before", "  - Guard", "", "# Rigging plan", "  - Rails", "After"]
    assert box.lines() == moved
    box.press(BACK)
    assert box.lines() == start
    box.press(BACK)  # at the first level: nothing, and no tab typed
    assert box.lines() == start


@pytest.mark.parametrize("up", [False, True], ids=["down", "up"])
def test_a_selection_ending_at_a_line_s_start_leaves_that_line_out(box, up):
    box.put("- Guard", "- Rails", "- Paint")
    box.select(1, 2, up, at_start=True)
    box.press(TAB)
    assert box.lines() == ["- Guard", "  - Rails", "- Paint"]
    box.put("Plain words", "- Rails")  # nothing to move, and the words selected aren't typed over
    box.select(0, 1, up, at_start=True)
    box.press(TAB)
    box.press(BACK)
    assert box.lines() == ["Plain words", "- Rails"]


def test_numbers_carry_on_after_the_move_and_back(box):
    start = ["1. One", "2. Two", "3. Three", "4. Four"]
    for first, last, moved in ((1, 2, ["1. One", "  1. Two", "  2. Three", "2. Four"]),
                               (0, 1, ["  1. One", "  2. Two", "1. Three", "2. Four"]),
                               (2, 3, ["1. One", "2. Two", "  1. Three", "  2. Four"])):
        box.put(*start)
        box.select(first, last)
        box.press(TAB)
        assert box.lines() == moved
        box.press(BACK)
        assert box.lines() == start


def test_lines_left_behind_follow_on_from_the_moved_ones(box):
    start = ["1. One", "  1. Sub", "2. Two", "3. Three", "  1. Under three", "  2. Under it too", "4. Four"]
    box.put(*start)
    box.select(2, 3)
    box.press(TAB)  # Under three and the next are Two's and Three's siblings now
    assert box.lines() == ["1. One", "  1. Sub", "  2. Two", "  3. Three", "  4. Under three", "  5. Under it too", "2. Four"]
    box.press(BACK)
    assert box.lines() == start
    box.put("1. One", "  1. A", "  2. B", "  3. C", "  4. D")
    box.select(2, 3)
    box.press(BACK)  # D is under C now, not A's sibling
    assert box.lines() == ["1. One", "  1. A", "2. B", "3. C", "  1. D"]
    box.press(TAB)
    assert box.lines() == ["1. One", "  1. A", "  2. B", "  3. C", "  4. D"]


def test_numbers_left_on_either_side_of_the_block_join_up_and_part_again(box):
    for between in ("- Seal", make("Book the crane")):
        start = ["1. Pump", "2. Valve", between, "- Paint", "1. Drain", "2. Vent"]
        box.put(*start)
        box.select(2, 3)
        box.press(TAB)
        deeper = make("Book the crane", 1) if between != "- Seal" else "  - Seal"
        assert box.lines() == ["1. Pump", "2. Valve", deeper, "  - Paint", "3. Drain", "4. Vent"]
        box.press(BACK)
        assert box.lines() == start


def test_numbers_carry_on_past_a_tile_under_one_of_them(box):
    box.put("- Guard", "  1. Pump", make("Book the crane", 2), "  2. Valve", "  3. Drain")
    box.select(1, 4)
    box.press(BACK)
    assert box.lines() == ["- Guard", "1. Pump", make("Book the crane", 1), "2. Valve", "3. Drain"]


def test_levels_with_lists_of_their_own_keep_them(box):
    start = ["- Pump", "1. Isolate", "  - [x] Lock", "  - [ ] Tag", "    1. Red", "    2. Blue", "2. Drain", "- Done"]
    box.put(*start)
    box.select(1, 6)
    box.press(TAB)
    assert box.lines() == ["- Pump", "  1. Isolate", "    - [x] Lock", "    - [ ] Tag", "      1. Red", "      2. Blue", "  2. Drain", "- Done"]
    box.press(BACK)
    assert box.lines() == start


def test_what_is_kept_reads_back_the_same(box):
    box.put("1. One", "2. Two", "  - A", "3. Three", "Words", "1. Again", "2. More")
    box.select(1, 6)
    box.press(TAB)
    kept = box.lines()
    assert kept == ["1. One", "  1. Two", "    - A", "  2. Three", "Words", "  1. Again", "  2. More"]
    box.put(*kept)
    assert box.lines() == kept


def test_tiles_move_together_or_stay(box):
    start = [make("Book the crane"), make("Ring Dana"), make("Ask Mike", 1), "- A note", "Words"]
    box.put(*start)
    box.select(1, 3)
    box.press(TAB)
    assert box.lines() == [make("Book the crane"), make("Ring Dana", 1), make("Ask Mike", 2), "  - A note", "Words"]
    box.press(TAB)  # Ring Dana can't be two under Book the crane: none moves
    assert box.lines() == [make("Book the crane"), make("Ring Dana", 1), make("Ask Mike", 2), "  - A note", "Words"]
    box.press(BACK)
    assert box.lines() == start
    box.select(0, 3)
    box.press(TAB)  # the first has nothing to go under
    assert box.lines() == start


def test_a_tile_under_a_moved_list_item_is_judged_with_it_moved(box):
    box.put("- Guard", "- Rails", make("Book the crane", 1))
    box.select(1, 2)
    box.press(TAB)
    assert box.lines() == ["- Guard", "  - Rails", make("Book the crane", 2)]


def test_a_tile_as_deep_as_they_go_stops_the_block(box):
    start = ["- Guard"] + [make(f"Step {n}", n) for n in range(tile_edit.DEEPEST + 1)]
    box.put(*start)
    box.select(2, len(start) - 1)
    box.press(TAB)
    assert box.lines() == start


def test_no_selection_or_one_inside_a_line_is_as_before(box):
    box.put("- Guard", "- Rails", "  - Left")
    box.select(1, 1)
    box.press(TAB)
    assert box.lines() == ["- Guard", "  - Rails", "  - Left"]
    box.press(BACK)
    box.press(BACK)  # alone, out of the first level ends its list
    assert box.lines()[1] == "Rails"


def test_lines_folded_in_the_selection_move_with_it(box):
    box.put("- Guard", "# Rigging plan", "- Rails", "  - Left", "# Paint", "- Primer")
    e = box.edit
    e.toggle_fold(e.document().findBlockByNumber(1))
    assert not e.document().findBlockByNumber(2).isVisible()
    box.select(0, 5)
    box.press(TAB)
    assert box.lines() == ["  - Guard", "# Rigging plan", "  - Rails", "    - Left", "# Paint", "  - Primer"]
    assert not e.document().findBlockByNumber(2).isVisible()


def test_a_tile_in_a_folded_topic_is_judged_by_the_line_above_it_there(box):
    start = ["- Guard", "# Rigging plan", "- Rails", make("Book the crane", 1), "# Paint", "- Primer"]
    box.put(*start)
    e = box.edit
    e.toggle_fold(e.document().findBlockByNumber(1))
    assert not e.document().findBlockByNumber(3).isVisible()
    box.select(0, 5)
    box.press(TAB)
    assert box.lines() == ["  - Guard", "# Rigging plan", "  - Rails", make("Book the crane", 2), "# Paint", "  - Primer"]
    assert not e.document().findBlockByNumber(3).isVisible()
    box.press(BACK)
    assert box.lines() == start
    box.put("- Guard", "# Rigging plan", make("Book the crane"), "# Paint", "- Primer")  # nothing above it to go under
    before = box.lines()
    e.toggle_fold(e.document().findBlockByNumber(1))
    box.select(0, 4)
    box.press(TAB)
    assert box.lines() == before


@pytest.mark.parametrize("up", [False, True], ids=["down", "up"])
def test_a_selection_starting_at_a_line_s_end_leaves_that_line_out(box, up):
    start = ["- Guard", "- Rails", "- Paint", "Words"]

    def select(first: int, last: int) -> None:
        doc = box.edit.document()
        a = doc.findBlockByNumber(first)
        ends = [a.position() + a.length() - 1, doc.findBlockByNumber(last).position() + 2]
        c = QTextCursor(doc)
        c.setPosition(ends[up])
        c.setPosition(ends[not up], QTextCursor.MoveMode.KeepAnchor)
        box.edit.setTextCursor(c)

    box.put(*start)
    select(0, 2)
    box.press(TAB)
    assert box.lines() == ["- Guard", "  - Rails", "  - Paint", "Words"]
    box.press(BACK)
    assert box.lines() == start
    select(2, 3)  # no item but the one it only touches: nothing moves, and the words aren't typed over
    box.press(TAB)
    assert box.lines() == start


def test_an_empty_item_a_selection_starts_on_moves_with_it(box):
    box.put("- Guard", "- Rails", "- Paint")
    c = QTextCursor(box.edit.document().findBlockByNumber(1))
    c.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
    c.removeSelectedText()
    box.select(1, 2)
    box.press(TAB)
    assert [tile_edit.list_depth(box.edit.document().findBlockByNumber(n)) for n in range(3)] == [0, 1, 1]


def test_numbers_past_a_nested_tile_read_back_as_they_were(box):
    box.put("1. One", make("Book the crane"), "1. Two", "2. Three")
    assert box.lines() == ["1. One", make("Book the crane"), "1. Two", "2. Three"]  # a tile at their level ends the list
    box.put("1. One", make("Book the crane", 1), "  1. Sub", make("Ring Dana", 2), "  2. More", "2. Two", "3. Three")
    kept = box.lines()
    assert kept == ["1. One", make("Book the crane", 1), "  1. Sub", make("Ring Dana", 2), "  2. More", "2. Two", "3. Three"]
    box.select(2, 4)
    box.press(BACK)
    moved = box.lines()
    assert moved == ["1. One", make("Book the crane", 1), "2. Sub", make("Ring Dana", 1), "3. More", "4. Two", "5. Three"]
    box.put(*moved)
    assert box.lines() == moved


def test_one_line_moved_out_past_a_nested_tile_carries_the_numbers_on(box):
    box.put("1. One", make("Book the crane", 1), "  1. Two")
    box.select(2, 2)
    box.press(BACK)
    moved = box.lines()
    assert moved == ["1. One", make("Book the crane", 1), "2. Two"]
    box.put(*moved)
    assert box.lines() == moved


def test_a_copy_of_a_moved_block_keeps_its_nesting(box):
    box.put("1. One", "2. Two", "  - A", "3. Three")
    box.select(1, 3)
    box.press(TAB)
    c = box.edit.textCursor()
    c.select(QTextCursor.SelectionType.Document)
    box.edit.setTextCursor(c)
    html = box.edit.createMimeDataFromSelection().html()
    fresh = type(box.edit)()
    try:
        other = _Box(fresh)
        other.put(*box.lines())
        c = fresh.textCursor()
        c.select(QTextCursor.SelectionType.Document)
        fresh.setTextCursor(c)
        assert box.edit.selection_lines() == ["1. One", "  1. Two", "    - A", "  2. Three"]
        assert html == fresh.createMimeDataFromSelection().html() and html.count("<ol") == 2 and html.count("<ul") == 1
    finally:
        fresh.deleteLater()


# ---- the notes page alone ----
@pytest.fixture
def page(qapp):
    e = NotesEdit()
    e.tile_of = lambda t: task_tile.Tile(t, "Book the 50 t crane", "Not started", "", False, "", -1, "", (None, None, None), None, False) \
        if t == "T000020" else None
    e.resize(600, 400)
    e.show()
    yield _Box(e)
    e.close()
    e.deleteLater()


def test_a_page_with_made_tiles_and_files_is_saved_as_it_moved(page):
    start = ["- Lift", "- [Book the 50 t crane](task:T000020)", "- [Rigging plan.pdf](document:D000010)", "  - Rev 2"]
    page.put(*start)
    before = page.lines()
    assert tile_edit.task_of(page.edit.document().findBlockByNumber(1)) == "T000020"
    page.edit._save_timer.stop()
    page.select(1, 3)
    page.press(TAB)
    assert page.edit._save_timer.isActive()  # the page saves itself, as after typing
    assert page.lines() != before
    kept = page.lines()
    page.put(*kept)
    assert page.lines() == kept
    page.select(1, 3)
    page.press(BACK)
    assert page.lines() == before


def test_tab_in_a_table_still_goes_to_the_next_cell(page):
    page.put("- Guard", "- Rails", "| Tag | State |", "|---|---|", "| P-204A | Ready |", "", "- Paint")
    e = page.edit
    table = next(QTextCursor(b).currentTable() for b in e.blocks() if QTextCursor(b).currentTable() is not None)
    before = page.lines()
    c = table.cellAt(0, 0).firstCursorPosition()
    c.setPosition(table.cellAt(0, 1).lastCursorPosition().position(), QTextCursor.MoveMode.KeepAnchor)
    e.setTextCursor(c)
    page.press(TAB)
    assert table.cellAt(e.textCursor()).row() == 1 and page.lines() == before
    c = QTextCursor(e.document())  # across the table, from outside it: only the list items move
    c.setPosition(e.document().firstBlock().next().position())
    c.movePosition(QTextCursor.MoveOperation.End, QTextCursor.MoveMode.KeepAnchor)
    e.setTextCursor(c)
    page.press(TAB)
    assert page.lines() == ["- Guard", "  - Rails", *before[2:-1], "  - Paint"]


def test_a_selection_dragged_out_of_a_table_leaves_the_bullet_above_it(page):
    page.put("- Guard", "| Tag | State |", "|---|---|", "| P-204A | Ready |", "", "- Rails")
    e = page.edit
    before = page.lines()
    table = next(QTextCursor(b).currentTable() for b in e.blocks() if QTextCursor(b).currentTable() is not None)
    c = table.cellAt(1, 0).firstCursorPosition()
    c.movePosition(QTextCursor.MoveOperation.End, QTextCursor.MoveMode.KeepAnchor)
    e.setTextCursor(c)
    page.press(TAB)
    assert page.lines() == [*before[:-1], "  - Rails"]


def test_lines_the_quiet_page_leaves_out_stay(page):
    e = page.edit
    e.set_show_added(False)
    page.put("- Guard", "[Set to In progress](set:T000020)", "- Rails")
    before = page.lines()
    page.select(0, 2)
    page.press(TAB)
    assert page.lines() == ["  - Guard", before[1], "  - Rails"]


# ---- the capture window's text alone ----
def test_shift_tab_leaves_the_text_only_with_no_item_selected(qapp):
    w = QWidget()
    lay = QVBoxLayout(w)
    field, edit = QLineEdit(), ContentEdit()
    lay.addWidget(field)
    lay.addWidget(edit)
    w.show()
    w.activateWindow()
    edit.setFocus()
    QApplication.processEvents()
    try:
        if not edit.hasFocus():
            pytest.skip("the offscreen platform gave the box no focus")
        edit.backtab_leaves = True
        box = _Box(edit)
        box.put("- Guard", "  - Rails", "Words", "More words")
        box.select(1, 2)  # the caret on Words
        box.press(BACK)
        assert edit.hasFocus() and box.lines() == ["- Guard", "- Rails", "Words", "More words"]
        box.press(BACK)  # already at the first level: still not out of the box
        assert edit.hasFocus() and box.lines()[1] == "- Rails"
        box.select(2, 3)
        box.press(BACK)
        assert field.hasFocus()
    finally:
        w.close()
        w.deleteLater()
