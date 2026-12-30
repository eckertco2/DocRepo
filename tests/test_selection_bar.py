"""The bar over the words selected (release 5.282, the design workspace's docs/mods/notes-tasks-plan.md, release L, decisions
1314 to 1316, board E), Show the format bar bringing back the fixed bars, and the capture window's text on its ground with a
title that's a line of the notes' type.

The offscreen platform gives a window the keyboard only sometimes, so a box here says it has it (``has_keys``)."""
from __future__ import annotations

import json
import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QFocusEvent, QFont, QMouseEvent, QTextCursor  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QScrollArea, QVBoxLayout, QWidget  # noqa: E402

from docrepo import capacity, db, prompts  # noqa: E402
from docrepo.config import SETTINGS_FILE, Settings  # noqa: E402
from docrepo.sample import load_sample  # noqa: E402
from docrepo.ui import selection_bar, text_links, tokens  # noqa: E402
from docrepo.ui.capture_window import CONTENT_PLACEHOLDER, CaptureWindow, ContentEdit  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.notes_edit import NotesEdit  # noqa: E402
from docrepo.ui.rich_edit import RichEdit  # noqa: E402
from docrepo.ui.selection_bar import GAP, HEIGHT, STILL_MS, SelectionBar  # noqa: E402

NOW = datetime(2026, 10, 8, 14, 10)
TEXT = "First line of the notes\nThe seal on pump three is weeping\nA third line\nThe guard on pump four is loose"


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def fixed_bars_off():
    selection_bar.set_fixed_bars(False)
    yield
    selection_bar.set_fixed_bars(False)


def has_keys(box) -> None:
    box.hasFocus = lambda: True  # what the bar and a tile's bubbles ask, from Python


def box_with(make=NotesEdit, text: str = TEXT):
    box = make()
    if isinstance(box, NotesEdit):
        box.set_page(text)
    else:
        box.set_value(text, True)
    bar = box.use_selection_bar()
    box.resize(480, 300)
    box.show()
    QApplication.processEvents()
    has_keys(box)
    return box, bar


def select(box, block_number: int, start: int, end: int) -> None:
    b = box.document().findBlockByNumber(block_number)
    c = QTextCursor(b)
    c.setPosition(b.position() + start)
    c.setPosition(b.position() + end, QTextCursor.MoveMode.KeepAnchor)
    box.setTextCursor(c)


def mouse_select(box, block_number: int, start: int, end: int) -> None:
    """A selection made with the mouse: pressed, dragged (its selection set), let go."""
    b = box.document().findBlockByNumber(block_number)
    c = QTextCursor(b)
    c.setPosition(b.position() + start)
    QTest.mousePress(box.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, box.cursorRect(c).center())
    select(box, block_number, start, end)
    c.setPosition(b.position() + end)
    QTest.mouseRelease(box.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, box.cursorRect(c).center())
    QApplication.processEvents()


def line_top(box, block_number: int, at: int = 0) -> tuple[int, int]:
    b = box.document().findBlockByNumber(block_number)
    c = QTextCursor(b)
    c.setPosition(b.position() + at)
    r = box.cursorRect(c)
    return r.top(), r.bottom()


def on_text(box, bar) -> QPoint:
    """The bar's place on the text's viewport (it's a child of the text's window)."""
    return box.viewport().mapFrom(bar.parentWidget(), bar.pos())


# ---- when it shows ----
def test_it_shows_over_a_mouse_selection_on_its_first_line(qapp):
    box, bar = box_with()
    assert isinstance(bar, SelectionBar) and bar.isHidden()
    mouse_select(box, 3, 4, 9)
    assert not bar.isHidden() and bar.height() == HEIGHT and bar.parentWidget() is box.window()
    top, _bottom = line_top(box, 3, 4)
    at = on_text(box, bar)
    assert at.y() + HEIGHT + GAP == top  # over the selection's first line, a gap between
    start = QTextCursor(box.document().findBlockByNumber(3))
    start.setPosition(start.position() + 4)
    assert at.x() == min(box.cursorRect(start).left(), box.viewport().width() - bar.sizeHint().width())  # from its start


def test_with_no_room_above_it_goes_under(qapp):
    box, bar = box_with()
    for line in (0, 1):  # the first line, and the second, with less than the bar's room above it in the window
        mouse_select(box, line, 0, 5)
        _top, bottom = line_top(box, line)
        assert not bar.isHidden() and on_text(box, bar).y() == bottom + GAP, line


class Window(QWidget):
    """A window with room above its text (a heading's, a section's), which hears the keys its text leaves it."""

    def __init__(self, above: int, make=NotesEdit, text: str = TEXT, height: int | None = None) -> None:
        super().__init__()
        self.keys: list[int] = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        top = QLabel("Above the text")
        top.setFixedHeight(above)
        lay.addWidget(top)
        self.box = make()
        self.box.set_page(text) if isinstance(self.box, NotesEdit) else self.box.set_value(text, True)
        self.bar = self.box.use_selection_bar()
        if height is None:
            lay.addWidget(self.box)
        else:  # a page taller than its window, scrolled round the text
            self.box.setFixedHeight(height)
            self.area = QScrollArea()
            self.area.setWidget(self.box)
            self.area.setWidgetResizable(True)
            lay.addWidget(self.area)
        self.resize(480, 400)
        self.show()
        QApplication.processEvents()
        has_keys(self.box)

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        self.keys.append(event.key())


def test_with_room_above_in_the_window_it_goes_over_the_line_past_the_texts_top(qapp):
    w = Window(120)
    box, bar = w.box, w.bar
    for line in (0, 1):  # no room above in the text, but the window has it: over the line, as a floating surface goes
        mouse_select(box, line, 0, 5)
        top, _bottom = line_top(box, line)
        assert not bar.isHidden() and bar.parentWidget() is w
        assert on_text(box, bar).y() + HEIGHT + GAP == top and on_text(box, bar).y() < 0, line
        assert bar.y() >= 0 and bar.geometry().bottom() < box.mapTo(w, QPoint(0, 0)).y() + top


def test_a_first_line_out_of_sight_gives_way_to_the_caret_and_it_never_leaves_the_text_in_sight(qapp):
    lines = "\n".join(f"Line {n} of the pump log" for n in range(80))
    box, bar = box_with(RichEdit, lines)  # a box that scrolls its own text
    box.resize(480, 200)
    QApplication.processEvents()
    seen = box.viewport().rect()
    # Shift+Down past a screen: the selection's first line scrolled away above, the caret's in sight
    select(box, 2, 0, 0)
    for _ in range(14):
        QTest.keyClick(box, Qt.Key.Key_Down, Qt.KeyboardModifier.ShiftModifier)
    assert box.verticalScrollBar().value() > 0
    bar.show_now()
    caret = box.cursorRect()
    assert on_text(box, bar).y() + HEIGHT + GAP == caret.top()  # over the caret's line
    assert seen.contains(on_text(box, bar))
    # Ctrl+A, the text scrolled to its middle: neither end in sight, so at the top of the text in sight
    box.verticalScrollBar().setValue(box.verticalScrollBar().maximum() // 2)
    box.selectAll()
    bar.show_now()
    assert not bar.isHidden() and on_text(box, bar).y() == seen.top() + GAP and bar.on_screen()


def test_on_a_page_scrolled_in_its_window_it_stays_by_the_text_in_sight_and_goes_with_it(qapp):
    text = "\n".join(f"Step {n}: check the seal" for n in range(40))
    w = Window(60, text=text, height=1400)
    box, bar = w.box, w.bar
    area = w.area
    area.verticalScrollBar().setValue(400)
    QApplication.processEvents()
    seen = bar.seen()
    assert seen.top() >= 400 - 2 and seen.height() < box.viewport().height()  # only part of the text is in sight
    first = box.cursorForPosition(QPoint(10, seen.top() + 60)).block().blockNumber()
    select(box, 0, 0, 0)  # from the top, scrolled above the pane, to a line in sight
    c = box.textCursor()
    c.setPosition(box.document().findBlockByNumber(first).position() + 4, QTextCursor.MoveMode.KeepAnchor)
    box.setTextCursor(c)
    bar.show_now()
    caret = box.cursorRect()
    assert on_text(box, bar).y() + HEIGHT + GAP == caret.top()  # by the caret, the first line being out of sight
    assert bar.geometry().top() >= area.mapTo(w, QPoint(0, 0)).y() - HEIGHT - GAP
    before = bar.y()
    area.verticalScrollBar().setValue(430)  # the page scrolled under it: it goes with the words
    QApplication.processEvents()
    assert not bar.isHidden() and bar.y() == before - 30


def test_an_esc_is_the_bars_only_while_it_is_on_screen(qapp):
    w = Window(80)
    box, bar = w.box, w.bar
    mouse_select(box, 2, 0, 5)
    assert bar.on_screen()
    QTest.keyClick(box, Qt.Key.Key_Escape)
    assert bar.isHidden() and Qt.Key.Key_Escape not in w.keys  # the bar's
    select(box, 0, 0, 0)  # a press in a selection would only start a drag of it
    mouse_select(box, 2, 0, 5)
    bar.move(w.width() + 40, 0)  # shown, but out of its window
    assert not bar.isHidden() and not bar.on_screen()
    QTest.keyClick(box, Qt.Key.Key_Escape)
    assert Qt.Key.Key_Escape in w.keys  # the window's


def test_shift_and_an_arrow_show_it_once_the_selection_is_still(qapp):
    # Windows other test files left for deleting go first: deleting one can take longer than the wait below.
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    QApplication.processEvents()
    box, bar = box_with()
    select(box, 1, 4, 4)
    for _ in range(4):
        QTest.keyClick(box, Qt.Key.Key_Right, Qt.KeyboardModifier.ShiftModifier)
        assert bar.isHidden()  # not while the selection is still moving
    assert box.textCursor().selectedText() == "seal"
    still = time.monotonic()
    QTest.qWait(STILL_MS - 150)
    assert bar.isHidden()  # not before the selection has been still a moment
    while bar.isHidden() and time.monotonic() - still < 3:
        QTest.qWait(20)
    assert not bar.isHidden()
    assert time.monotonic() - still >= STILL_MS / 1000 - 0.03


def test_its_seven_and_their_keys(qapp):
    box, bar = box_with()
    assert list(bar.buttons) == ["b", "i", "mark", "link", "check", "heading", "more"]
    for key, b in bar.buttons.items():
        assert b.focusPolicy() == Qt.FocusPolicy.NoFocus, key
        assert key == "more" or "Ctrl+" in b.toolTip(), key
    assert [a.text() for a in bar.heading_menu.actions()] == ["Heading 1\tCtrl+Alt+1", "Heading 2\tCtrl+Alt+2", "Text\tCtrl+Alt+0"]
    assert [a.text() for a in bar.more_menu.actions()] == ["Underline\tCtrl+U", "Strikethrough\tCtrl+-", "Bulleted list\tCtrl+.",
                                                           "Numbered list\tCtrl+/", "Make it a task\tCtrl+T"]
    assert [a.text().split("\t")[0] for a in bar.mark_menu.actions()] == ["Yellow", "Green", "Pink", "No highlight"]
    plain, _ = box_with(RichEdit)
    assert "heading" not in plain.selection_bar.buttons  # a box without headings has no Heading
    assert "Make it a task" not in [a.text().split("\t")[0] for a in plain.selection_bar.more_menu.actions()]


def test_each_button_runs_its_command(qapp, monkeypatch):
    box, bar = box_with()

    def fmt():
        return box.textCursor().charFormat()

    select(box, 1, 4, 8)
    bar.buttons["b"].click()
    assert fmt().fontWeight() >= QFont.Weight.DemiBold.value and bar.buttons["b"].isChecked()
    bar.buttons["i"].click()
    assert fmt().fontItalic()
    next(a for a in bar.mark_menu.actions() if a.text().startswith("Yellow")).trigger()
    assert box.current_highlight() == "yellow"
    monkeypatch.setattr("docrepo.ui.link_box.ask", lambda parent, words, address="": "https://example.com/pump")
    select(box, 1, 4, 8)
    bar.buttons["link"].click()
    run = text_links.run_at(box.document(), box.document().findBlockByNumber(1).position() + 5)
    assert run is not None and run[2] == "https://example.com/pump"
    more = {a.text().split("\t")[0]: a for a in bar.more_menu.actions()}
    select(box, 2, 0, 5)
    more["Underline"].trigger()
    assert fmt().fontUnderline()
    more["Strikethrough"].trigger()
    assert fmt().fontStrikeOut()
    more["Bulleted list"].trigger()
    assert box.textCursor().currentList() is not None
    bar.buttons["check"].click()
    assert box.is_check(box.textCursor().block())
    select(box, 0, 0, 5)
    bar.heading_menu.actions()[0].trigger()
    assert box.counted_level(box.textCursor().block()) == 1
    assert box.page().startswith("# First") and "A thi" in box.page()  # the words are kept


def test_make_it_a_task_makes_a_tile(qapp):
    box, bar = box_with(ContentEdit)
    select(box, 1, 0, 8)
    next(a for a in bar.more_menu.actions() if a.text().startswith("Make it a task")).trigger()
    from docrepo.ui import tile_edit

    assert tile_edit.is_tile(box.document().findBlockByNumber(1))


# ---- when it hides ----
def shown_bar():
    box, bar = box_with()
    mouse_select(box, 1, 4, 8)
    assert not bar.isHidden()
    return box, bar


def test_typing_hides_it_and_a_formatting_key_doesnt(qapp):
    box, bar = shown_bar()
    QTest.keyClick(box, Qt.Key.Key_B, Qt.KeyboardModifier.ControlModifier)
    assert not bar.isHidden()
    QTest.keyClick(box, Qt.Key.Key_X)
    assert bar.isHidden()


def test_an_empty_selection_scrolling_and_the_caret_leaving_hide_it(qapp):
    box, bar = shown_bar()
    select(box, 1, 4, 4)
    assert bar.isHidden()
    box, bar = box_with(RichEdit, "\n".join(f"Line {n}" for n in range(80)))  # a box that scrolls its own text
    box.resize(480, 160)
    QApplication.processEvents()
    mouse_select(box, 4, 0, 4)
    assert not bar.isHidden()
    box.verticalScrollBar().setValue(box.verticalScrollBar().value() + 30)
    assert bar.isHidden()
    box, bar = shown_bar()
    QApplication.sendEvent(box, QFocusEvent(QEvent.Type.FocusOut, Qt.FocusReason.PopupFocusReason))
    assert not bar.isHidden()  # to its own menu, it stays
    QApplication.sendEvent(box, QFocusEvent(QEvent.Type.FocusOut, Qt.FocusReason.ActiveWindowFocusReason))
    assert bar.isHidden()


def test_esc_hides_it(qapp):
    box, bar = shown_bar()
    QTest.keyClick(box, Qt.Key.Key_Escape)
    assert bar.isHidden() and box.textCursor().hasSelection()


def mouse(box, kind: QEvent.Type, button: Qt.MouseButton, pos: QPoint) -> None:
    """A mouse event straight to the text, with no window to make a menu of a right-click."""
    held = button if kind == QEvent.Type.MouseButtonPress else Qt.MouseButton.NoButton
    QApplication.sendEvent(box.viewport(), QMouseEvent(kind, QPointF(pos), QPointF(box.viewport().mapToGlobal(pos)), button,
                                                       held, Qt.KeyboardModifier.NoModifier))


def test_a_right_click_in_the_selection_hides_it_and_doesnt_show_it(qapp):
    box, bar = box_with()
    select(box, 1, 4, 8)
    inside = box.cursorRect(box.textCursor()).center() - QPoint(8, 0)
    mouse(box, QEvent.Type.MouseButtonPress, Qt.MouseButton.RightButton, inside)
    mouse(box, QEvent.Type.MouseButtonRelease, Qt.MouseButton.RightButton, inside)
    QApplication.processEvents()
    assert bar.isHidden() and box.textCursor().hasSelection()  # the menu has the words, not the bar
    select(box, 0, 0, 0)
    mouse_select(box, 1, 4, 8)
    assert not bar.isHidden()
    mouse(box, QEvent.Type.MouseButtonPress, Qt.MouseButton.RightButton, inside)
    mouse(box, QEvent.Type.MouseButtonRelease, Qt.MouseButton.RightButton, inside)
    QApplication.processEvents()
    assert bar.isHidden()  # it doesn't stay under the menu


def test_a_drag_that_takes_the_buttons_release_leaves_the_keys_their_bar(qapp):
    box, bar = box_with()
    select(box, 1, 4, 8)
    QTest.mousePress(box.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     box.cursorRect(box.textCursor()).center() - QPoint(8, 0))
    assert bar._mouse
    other = QWidget()  # the drag ends elsewhere: the text never hears the button let go
    other.show()
    QTest.mouseRelease(other, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(5, 5))
    other.close()
    select(box, 2, 0, 0)
    QTest.keyClick(box, Qt.Key.Key_Right, Qt.KeyboardModifier.ShiftModifier)
    assert not bar._mouse and bar._still.isActive()  # a selection by keys shows it once still, as ever
    bar._mouse = True  # and the caret coming back to the text with no button held clears it too
    QApplication.sendEvent(box, QFocusEvent(QEvent.Type.FocusIn, Qt.FocusReason.MouseFocusReason))
    assert not bar._mouse


def test_it_goes_with_its_text(qapp):
    w = Window(40)
    box, bar = w.box, w.bar
    mouse_select(box, 2, 0, 5)
    assert not bar.isHidden()
    w.box.hide()
    assert bar.isHidden()
    w.box.show()
    QApplication.processEvents()
    has_keys(box)
    select(box, 0, 0, 0)
    mouse_select(box, 2, 0, 5)
    assert not bar.isHidden()
    box.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert not [b for b in w.findChildren(SelectionBar) if b.isVisible()]


def test_never_in_a_read_only_view_nor_over_a_tiles_bubbles(qapp):
    box, bar = box_with()
    box.setReadOnly(True)
    mouse_select(box, 1, 4, 8)
    assert bar.isHidden()
    box, bar = box_with(ContentEdit, "Notes\nOrder the seal\nMore")
    select(box, 1, 0, 5)
    box.ctrl_t()  # the line a tile to make: its bubbles show while the caret's on it
    mouse_select(box, 1, 0, 5)
    assert bar.isHidden()


def test_the_browse_windows_capture_text_and_a_plain_box_have_none(qapp):
    assert RichEdit().selection_bar is None and NotesEdit().selection_bar is None  # only where a window asks for it


# ---- the capture window ----
@pytest.fixture
def ctx(qapp, data_root, fs):
    conn = db.connect(fs, data_root)
    load_sample(conn)
    settings = Settings(me="P001")
    capacity.rebuild_all(conn, NOW.date(), settings)
    prompts.write_defaults(fs, data_root)
    context = AppContext(conn, data_root, fs, settings, notify=lambda t, m: None, now=lambda: NOW)
    yield context
    conn.close()


@pytest.fixture
def window(ctx):
    w = CaptureWindow(ctx)
    w.show_capture()
    yield w
    QApplication.processEvents()
    w.hide()
    w.deleteLater()


def test_the_first_esc_in_the_capture_window_hides_the_bar_and_the_second_the_window(window):
    window.content.set_value(TEXT, True)
    has_keys(window.content)
    mouse_select(window.content, 1, 4, 8)
    bar = window.content.selection_bar
    assert not bar.isHidden()
    QTest.keyClick(window.content, Qt.Key.Key_Escape)
    assert bar.isHidden() and window.isVisible()
    QTest.keyClick(window.content, Qt.Key.Key_Escape)
    assert not window.isVisible()


def test_the_capture_windows_text_has_no_frame_and_its_title_no_box(window):
    assert window.editor.property("bare") is True
    sheet = tokens.qss()
    assert 'QFrame#editor[bare="true"] { background: transparent; border: none;' in sheet
    assert "QLineEdit#newTitle, QLineEdit#newTitle:focus { border: none; background: transparent;" in sheet
    assert window.content.placeholderText() == CONTENT_PLACEHOLDER == "Notes: type or paste. @, # and ** make entries."
    title = window.title
    assert title.objectName() == "newTitle" and title.placeholderText() == "Name the new task"
    assert title.font().family() == "Georgia" and title.font().pointSizeF() == tokens.NOTES + 3.5
    assert title.font().weight() == QFont.Weight.DemiBold
    assert not [x for x in window.title_field.findChildren(QLabel) if x.text() == "Title"]  # no label; its ⓘ with Show hints
    assert window.content.font().family() == "Georgia" and window.content.font().pointSizeF() == tokens.NOTES


def test_without_the_format_bar_the_capture_window_has_none(window):
    window.content.setFocus()
    QApplication.processEvents()
    assert not window.format_bar.fixed and window.format_bar.isHidden()
    assert not window.format_bar.sizePolicy().retainSizeWhenHidden()  # no room kept: the text starts under the title


# ---- Show the format bar ----
def test_show_the_format_bar_brings_both_back_and_is_kept(window, ctx):
    window._fill_more()
    more = {a.text(): a for a in window.more_menu.actions()}
    assert "Show the format bar" in more and not more["Show the format bar"].isChecked()
    window._set_format_bar(True)
    assert selection_bar.fixed_bars() and window.format_bar.fixed and window.format_bar.sizePolicy().retainSizeWhenHidden()
    assert ctx.settings.format_bar and json.loads((ctx.data_root / SETTINGS_FILE).read_text(encoding="utf-8"))["format_bar"] is True
    window._fill_more()
    assert next(a for a in window.more_menu.actions() if a.text() == "Show the format bar").isChecked()
    window._set_format_bar(False)
    assert not window.format_bar.fixed and "format_bar" not in json.loads((ctx.data_root / SETTINGS_FILE).read_text(encoding="utf-8"))


# ---- following the switch without keeping the follower alive (release 5.309, decision 1492) ----
class _Follower(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.heard: list[bool] = []

    def apply(self, on: bool) -> None:
        self.heard.append(on)


def test_a_follower_is_kept_alive_by_nothing_of_the_switchs_and_a_live_one_hears_it(qapp):
    """``follow`` holds a bound method weakly: a window that has gone isn't kept by its own entry, nor called; one still
    there is called as before; a function that isn't a bound method is held as it was."""
    import gc
    import weakref

    gone, kept, plain_owner = _Follower(), _Follower(), QWidget()
    plain: list[bool] = []
    selection_bar.follow(gone, gone.apply)
    selection_bar.follow(kept, kept.apply)
    selection_bar.follow(plain_owner, plain.append)  # a builtin's bound method: held strongly, called while its owner lives
    selection_bar.follow(plain_owner, lambda on: plain.append(on))
    assert gone.heard == kept.heard == [False] and plain == [False, False]
    ref = weakref.ref(gone)
    gone.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    del gone
    gc.collect()
    assert ref() is None  # its entry didn't keep it
    selection_bar.set_fixed_bars(True)
    assert kept.heard == [False, True] and plain == [False, False, True]
    selection_bar.set_fixed_bars(False)
    assert kept.heard == [False, True, False]
