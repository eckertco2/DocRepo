"""A made tile's drawers on a notes page (release 5.259, the design workspace's ``docs/mods/notes-tasks-plan.md``, release C:
decision 1092, with T9): its Notes and Updates marks, Alt+Down, Alt+Up and Esc, the drawers' room under the line, what
closes them, and their links; then in the browse window, what they show from the sample. ``test_drawers.py`` has what they
show, without Qt. Every name here is made up."""
from __future__ import annotations

import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, QPoint, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent, QTextCursor  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from docrepo import db, drawers, notes_page, task_tile  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.drawers import NoteLine, Said  # noqa: E402
from docrepo.ui import tile_drawer, tile_edit  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.notes_edit import NotesEdit  # noqa: E402
from docrepo.ui.tile_drawer import NOTES, UPDATES  # noqa: E402

NOW = datetime(2026, 12, 9, 9, 30)
DAY = NOW.date()
SETTINGS = Settings(me="P001")
ALT = Qt.KeyboardModifier.AltModifier
SHIFT = Qt.KeyboardModifier.ShiftModifier
NONE = Qt.KeyboardModifier.NoModifier
CRANE, SPARES = "T000020", "T000021"
FACTS = {
    CRANE: drawers.Drawers((NoteLine("heading", "Rigging", 2), NoteLine("text", "Slings ordered", 1, "•")), False,
                           (Said("2026-12-08", "Lift plan sent."), Said("2026-12-07", "Crane booked.", "Work started")), 2),
    SPARES: drawers.Drawers((NoteLine("text", "Seals and gaskets."),), False, (), 0),
}


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def notes(qapp):
    titles = {CRANE: "Book the 50 t crane", SPARES: "Order spares"}

    def tile_for(task_id):
        if task_id not in titles:
            return None
        return task_tile.Tile(task_id, titles[task_id], "Not started", "", False, "", -1, "", (None, None, None), None, False)

    e = NotesEdit()
    e.resize(760, 420)
    e.page_task = "T000008"
    e.tile_of = tile_for
    e.tile_today = lambda: DAY
    e.asked = []
    e.drawer_of = lambda task_id: e.asked.append(task_id) or FACTS.get(task_id)
    e.show()
    e.activateWindow()
    e.setFocus()
    QApplication.processEvents()
    yield e
    e.drawers.close_all(strip=False)
    e.bubbles.close()
    e.close()
    e.deleteLater()


PAGE = "\n".join(["Words first", f"[Book the 50 t crane](task:{CRANE})", "Between.", f"[Order spares](task:{SPARES})",
                  notes_page.tile_line("Ring the vendor"), "Last line."])


def page(notes, body: str = PAGE):
    notes.set_page(body)
    QApplication.processEvents()
    return [notes.document().findBlockByNumber(n) for n in range(notes.document().blockCount())]


def caret_on(notes, b) -> None:
    c = QTextCursor(b)
    c.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    notes.setTextCursor(c)


def need_focus(notes) -> None:
    if not notes.hasFocus():
        pytest.skip("the offscreen platform gave the box no focus")


def top_of(notes, b) -> float:
    return notes.document().documentLayout().blockBoundingRect(b).top()


def click(notes, pos: QPoint) -> None:
    QTest.mouseClick(notes.viewport(), Qt.MouseButton.LeftButton, NONE, pos)


def hover(notes, b) -> None:
    """The pointer on ``b``'s line. It goes somewhere else first: Qt sends no move to where the pointer already is, which
    an earlier test's page may have left it at."""
    r = notes.cursorRect(QTextCursor(b))
    QTest.mouseMove(notes.viewport(), QPoint(3, 3))
    QTest.mouseMove(notes.viewport(), QPoint(notes.viewport().width() // 2, r.center().y()))
    QApplication.processEvents()


def test_a_made_tile_has_its_marks_on_hover_and_open_a_tile_to_make_none(notes):
    blocks = page(notes)
    crane, spares, ring = blocks[1], blocks[3], blocks[4]
    assert tile_edit.task_of(crane) == CRANE and tile_edit.to_make(ring)
    assert notes.drawers.marks(crane) == []  # not hovered, not open
    hover(notes, crane)
    assert notes.drawers.hover == CRANE
    assert [k for _r, k in notes.drawers.marks(crane)] == [NOTES, UPDATES]
    hover(notes, spares)
    assert [k for _r, k in notes.drawers.marks(spares)] == [NOTES]  # no updates: no Updates mark
    assert notes.drawers.marks(crane) == []
    hover(notes, ring)
    assert notes.drawers.hover == "" and notes.drawers.marks(ring) == []  # a tile to make has no drawers
    caret_on(notes, crane)
    if notes.hasFocus():
        assert [k for _r, k in notes.drawers.marks(crane)] == [NOTES, UPDATES]  # the open tile
    QTest.mouseMove(notes.viewport(), QPoint(5, 5))
    notes.drawers.set_hover(None)


def test_the_marks_sit_at_the_line_s_end_with_its_days_and_marks_left_of_them(notes):
    blocks = page(notes)
    crane = blocks[1]
    right = notes.viewport().width() - int(notes.document().documentMargin()) - 2
    assert crane.blockFormat().rightMargin() >= tile_drawer.DRAWER_W  # room kept for them, so the words never run under
    hover(notes, crane)
    boxes = [r for r, _k in notes.drawers.marks(crane)]
    assert boxes[-1].right() <= right and boxes[0].left() >= right - tile_drawer.DRAWER_W
    assert notes.drawers.tip_at(boxes[0].center()) == tile_drawer.NOTES_TIP
    assert notes.drawers.tip_at(boxes[1].center()).startswith("Updates: 2 in its History")
    notes.drawers.set_hover(None)


def test_alt_down_opens_notes_then_updates_and_alt_up_or_esc_closes(notes):
    need_focus(notes)
    blocks = page(notes)
    crane, between = blocks[1], blocks[2]
    caret_on(notes, crane)
    below = top_of(notes, between)
    QTest.keyClick(notes, Qt.Key.Key_Down, ALT)
    assert notes.drawers.open_kinds() == [(CRANE, NOTES)]
    box = notes.drawers.box(CRANE)
    assert box.isVisible() and [r[1] for r in box.rows()] == ["Rigging", "Slings ordered"]
    room = top_of(notes, between) - below
    assert room == tile_drawer.GAP_ABOVE + box.wanted_height() + tile_drawer.GAP_BELOW  # the next line moved down for it
    assert box.geometry().top() >= notes.cursorRect(QTextCursor(crane)).bottom() and box.geometry().bottom() < top_of(notes, between)
    QTest.keyClick(notes, Qt.Key.Key_Down, ALT)
    assert notes.drawers.open_kinds() == [(CRANE, UPDATES)]
    assert [r[:2] for r in notes.drawers.box(CRANE).rows()] == [("Tue 8 Dec", "Lift plan sent."), ("Mon 7 Dec", "Work started · Crane booked.")]
    assert notes.drawers.box(CRANE).foot() == "All updates (2)"
    QTest.keyClick(notes, Qt.Key.Key_Up, ALT)
    assert notes.drawers.open_kinds() == [] and top_of(notes, between) == below  # its room given back
    QTest.keyClick(notes, Qt.Key.Key_Down, ALT)
    QTest.keyClick(notes, Qt.Key.Key_Escape)
    assert notes.drawers.open_kinds() == [] and top_of(notes, between) == below
    assert notes.textCursor().block() == crane  # the keys moved nothing


def test_the_keys_are_as_they_were_off_a_made_tile(notes):
    need_focus(notes)
    blocks = page(notes)
    caret_on(notes, blocks[4])  # a tile to make
    QTest.keyClick(notes, Qt.Key.Key_Down, ALT)
    caret_on(notes, blocks[2])  # words
    QTest.keyClick(notes, Qt.Key.Key_Down, ALT)
    assert notes.drawers.open_kinds() == []
    caret_on(notes, blocks[1])  # a made tile with no drawer open: Esc and Alt+Up aren't the drawers'
    for k, mods in ((Qt.Key.Key_Escape, NONE), (Qt.Key.Key_Up, ALT)):
        assert not notes.drawers.claims(QKeyEvent(QEvent.Type.ShortcutOverride, k, mods))
    assert notes.drawers.claims(QKeyEvent(QEvent.Type.ShortcutOverride, Qt.Key.Key_Down, ALT))


def test_a_click_on_a_mark_opens_its_drawer_the_other_changes_it_its_own_closes(notes):
    blocks = page(notes)
    crane = blocks[1]
    hover(notes, crane)
    note_mark, update_mark = [r.center() for r, _k in notes.drawers.marks(crane)]
    click(notes, note_mark)
    assert notes.drawers.open_kinds() == [(CRANE, NOTES)]
    click(notes, update_mark)
    assert notes.drawers.open_kinds() == [(CRANE, UPDATES)]
    assert notes.drawers.marks(crane)  # a tile with a drawer open shows its marks, the pointer gone or not
    click(notes, update_mark)
    assert notes.drawers.open_kinds() == []


def test_several_tiles_each_one_drawer(notes):
    blocks = page(notes)
    notes.drawers.open(blocks[1], NOTES)
    notes.drawers.open(blocks[3], NOTES)
    notes.drawers.open(blocks[1], UPDATES)
    assert notes.drawers.open_kinds() == [(CRANE, UPDATES), (SPARES, NOTES)]
    a, b = notes.drawers.box(CRANE), notes.drawers.box(SPARES)
    assert a.isVisible() and b.isVisible() and a.geometry().bottom() < b.geometry().top()
    assert notes.drawers.box(SPARES).rows()[0][1] == "Seals and gaskets."


def test_a_drawer_is_read_only_and_never_saved(notes):
    blocks = page(notes)
    before = notes.page()
    saved = []
    notes.changed.connect(saved.append)
    notes.drawers.open(blocks[1], NOTES)
    QApplication.processEvents()
    assert notes.page() == before and not notes.dirty and not notes.document().isModified()
    assert notes.toPlainText().count("Rigging") == 0  # not text: search and copy never see it
    notes.save_now()
    assert saved == []
    notes.drawers.close(notes.document().findBlockByNumber(1))
    assert notes.page() == before and saved == []


def test_opening_or_closing_a_drawer_starts_undo_afresh(notes):
    """Qt keeps a line's format change as a step of Ctrl+Z, or forgets the steps before it with undo off: the drawers take
    the second (the module's docstring), so Ctrl+Z never takes a drawer's room away under it."""
    need_focus(notes)
    blocks = page(notes)
    caret_on(notes, blocks[2])
    QTest.keyClicks(notes, " More")
    assert notes.document().availableUndoSteps() > 0
    notes.drawers.open(blocks[1], NOTES)
    assert notes.document().availableUndoSteps() == 0
    caret_on(notes, notes.document().findBlockByNumber(2))
    QTest.keyClicks(notes, "!")
    notes.undo()
    assert notes.drawers.open_kinds() == [(CRANE, NOTES)] and notes.drawers.room_of(notes.document().findBlockByNumber(1))


def test_folding_its_line_away_closes_it(notes):
    blocks = page(notes, "## Rigging\n" + PAGE)
    crane = blocks[2]
    plain = crane.blockFormat().bottomMargin()
    notes.drawers.open(crane, NOTES)
    notes.toggle_fold(notes.document().findBlockByNumber(0))
    QApplication.processEvents()
    assert notes.drawers.open_kinds() == [] and crane.blockFormat().bottomMargin() == plain
    notes.toggle_fold(notes.document().findBlockByNumber(0))
    assert notes.document().findBlockByNumber(2).blockFormat().bottomMargin() == plain  # no gap when it's opened again


def test_moving_its_line_closes_it(notes):
    need_focus(notes)
    blocks = page(notes)
    notes.drawers.open(blocks[1], UPDATES)
    caret_on(notes, blocks[1])
    QTest.keyClick(notes, Qt.Key.Key_Down, ALT | SHIFT)
    QApplication.processEvents()
    assert notes.drawers.open_kinds() == []
    assert all(notes.drawers.room_of(b) is None for b in notes.blocks())
    moved = next(b for b in notes.blocks() if tile_edit.task_of(b) == CRANE)
    assert moved.blockFormat().bottomMargin() == notes.document().findBlockByNumber(3).blockFormat().bottomMargin()


def test_taking_its_line_off_the_page_closes_it(notes):
    blocks = page(notes)
    notes.drawers.open(blocks[1], NOTES)
    c = QTextCursor(blocks[1])
    c.movePosition(QTextCursor.MoveOperation.NextBlock, QTextCursor.MoveMode.KeepAnchor)
    c.removeSelectedText()
    QApplication.processEvents()
    assert notes.drawers.open_kinds() == []
    assert all(b.blockFormat().bottomMargin() < tile_drawer.GAP_ABOVE + tile_drawer.GAP_BELOW for b in notes.blocks())


def test_a_page_put_in_again_closes_them(notes):
    blocks = page(notes)
    notes.drawers.open(blocks[1], NOTES)
    page(notes)
    assert notes.drawers.open_kinds() == []


def test_its_links_open_the_page_and_all_updates(notes):
    blocks = page(notes)
    opened, updates = [], []
    notes.open_ref.connect(opened.append)
    notes.all_updates.connect(updates.append)
    box = notes.drawers.open(blocks[1], NOTES)
    box.repaint()
    assert box.foot() == "Open its page · Ctrl+click on the tile"
    QTest.mouseClick(box, Qt.MouseButton.LeftButton, NONE, box.link_rect().center())
    assert opened == [CRANE]
    box = notes.drawers.open(notes.document().findBlockByNumber(1), UPDATES)
    box.repaint()
    QTest.mouseClick(box, Qt.MouseButton.LeftButton, NONE, box.link_rect().center())
    assert updates == [CRANE]
    # a press elsewhere on the drawer is the drawer's: the caret stays where it was
    caret = notes.textCursor().position()
    QTest.mouseClick(box, Qt.MouseButton.LeftButton, NONE, QPoint(box.width() // 2, tile_drawer.PAD_Y + 4))
    assert notes.textCursor().position() == caret


def test_a_copied_line_doesn_t_take_its_room_with_it(notes):
    need_focus(notes)
    blocks = page(notes)
    notes.drawers.open(blocks[1], NOTES)
    c = QTextCursor(blocks[1])
    c.movePosition(QTextCursor.MoveOperation.NextBlock, QTextCursor.MoveMode.KeepAnchor)
    notes.setTextCursor(c)
    notes.copy()
    end = QTextCursor(notes.document())
    end.movePosition(QTextCursor.MoveOperation.End)
    notes.setTextCursor(end)
    notes.paste()
    QApplication.processEvents()
    copies = [b for b in notes.blocks() if tile_edit.task_of(b) == CRANE]
    assert len(copies) == 2
    assert copies[1].blockFormat().bottomMargin() < tile_drawer.GAP_ABOVE + tile_drawer.GAP_BELOW
    assert notes.drawers.open_kinds() == [(CRANE, NOTES)]


def test_a_page_without_drawers_keeps_its_tiles_as_they_were(qapp):
    e = NotesEdit()
    e.resize(760, 300)
    e.tile_of = lambda task_id: task_tile.Tile(task_id, "Order spares", "Not started", "", False, "", -1, "", (None, None, None), None, False)
    e.set_page(f"[Order spares](task:{SPARES})")
    b = e.document().begin()
    assert not e.drawers.on() and e.drawers.room() == 0 and e.drawers.marks(b) == []
    assert e.drawers.open(b, NOTES) is None
    e.deleteLater()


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
    QApplication.processEvents()
    yield w
    notes = w.task_pane.notes
    notes.drawers.close_all(strip=False)
    notes.bubbles.close()
    w.hide()
    QApplication.processEvents()
    capture.deleteLater()


def test_the_browse_window_s_drawers_show_the_task_s_page_and_history(window):
    w = window
    m = w.model()
    stories = w.pages().stories
    task = next(t for t in sorted(m.tasks) if not m.tasks[t].discarded and drawers.updates(stories.story(t))[1]
                and m.pages.get(t, "").strip())
    home = next(t for t in sorted(m.tasks) if t != task and not m.tasks[t].discarded)
    w.go_task(home)
    QApplication.processEvents()
    notes = w.task_pane.notes
    notes.set_page(notes_page.task_line(m.task(task).title, task) + "\nAfter it.")
    b = notes.document().begin()
    assert tile_edit.task_of(b) == task
    f = notes.drawers.facts(task)
    said, count = drawers.updates(stories.story(task))
    assert f.updates == said and f.count == count > 0
    assert f.notes and all(isinstance(x, drawers.NoteLine) for x in f.notes) and len(f.notes) <= drawers.NOTES_LINES
    box = notes.drawers.open(b, UPDATES)
    assert box.foot() == f"All updates ({count})"
    box.all_updates.emit()
    QApplication.processEvents()
    assert w.sel == ("task", task)
    assert json.loads(db.get_state(w.conn, f"page_folds:{task}") or "{}").get("status_log") is True
    assert w.task_pane.header.card.log_open  # its History unfolded on its page


def test_a_tile_s_drawers_show_a_task_gone_as_none(window):
    notes = window.task_pane.notes
    assert notes.drawer_of("T999999") is None
