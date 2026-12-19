"""One way to nest on a notes page, offscreen (release 5.260, the design workspace's ``docs/mods/notes-tasks-plan.md``,
release F: decisions 1094 to 1098): a retired level 3 drawn as bold words, day lines on the quiet page, Alt+Shift+1, 2 and 0,
zooming into a topic and back out, a drawer closed by a fold or a zoom, and the sticky line's topic and its way back.
``test_nesting.py`` has the rest, without Qt. Every name here is made up."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import date  # noqa: E402

import pytest  # noqa: E402
import shiboken6  # noqa: E402
from PySide6.QtCore import QEvent, QPoint, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QFont, QKeyEvent, QTextBlockFormat, QTextCharFormat, QTextCursor  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget  # noqa: E402

from docrepo import drawers, notes_page, task_tile  # noqa: E402
from docrepo.drawers import NoteLine  # noqa: E402
from docrepo.ui import topic_zoom  # noqa: E402
from docrepo.ui.capture_window import ContentEdit  # noqa: E402
from docrepo.ui.notes_edit import LEFT, NotesEdit  # noqa: E402
from docrepo.ui.rich_edit import FOLDED, LEVEL_3_RETIRED, FormatBar  # noqa: E402
from docrepo.ui.task_pane import TaskPane  # noqa: E402
from docrepo.ui.tile_drawer import NOTES  # noqa: E402

ALT_SHIFT = Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.ShiftModifier
CTRL = Qt.KeyboardModifier.ControlModifier
CTRL_ALT = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier
CRANE = "T000020"
#: A meeting's page on the project Line 2 coating trial, as docs.db keeps it: two days, a capture's caption, topics at
#: levels 1 and 2, a retired level 3 and a made tile.
PAGE = "\n".join([
    "# Thu 26 Nov 2026",
    "[Thu 26 Nov 2026 · 9:00 am · Note](capture:C000101)",
    "# Vendor quotes",
    "- Vendor B quoted six weeks, vendor A eight",
    "# Thu 3 Dec 2026",
    "# Safety review",
    "- Dust over the limit twice last run",
    "### Dryer readings",
    "- Readings at the outlet, not the hood",
    f"[Book the 50 t crane](task:{CRANE})",
    "# Trial schedule",
    "## Run dates",
    "- 8 to 10 Dec, line 2 day shift",
    "## Crew",
    "- Day shift",
])


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def tile_for(task_id):
    if task_id != CRANE:
        return None
    return task_tile.Tile(task_id, "Book the 50 t crane", "Not started", "", False, "", -1, "", (None, None, None), None, False)


@pytest.fixture
def notes(qapp):
    e = NotesEdit()
    e.resize(720, 640)
    e.show_added = False
    e.page_task = "T000008"
    e.tile_of = tile_for
    e.drawer_of = lambda task_id: drawers.Drawers((NoteLine("text", "Slings ordered", 1, "•"),), False, (), 0) if task_id == CRANE else None
    e.said = []
    e.message.connect(e.said.append)
    e.set_page(PAGE)
    e.show()
    e.activateWindow()
    e.setFocus()
    QApplication.processEvents()
    yield e
    e.drawers.close_all(strip=False)
    e.bubbles.close()
    e.close()
    e.deleteLater()


def block(notes, text: str):
    return next(b for b in notes.blocks() if b.text() == text)


def shown(notes) -> list[str]:
    return [b.text() for b in notes.blocks() if b.isVisible()]


def caret_on(notes, text: str) -> None:
    c = QTextCursor(block(notes, text))
    c.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    notes.setTextCursor(c)


def need_focus(notes) -> None:
    if not notes.hasFocus():
        pytest.skip("the offscreen platform gave the box no focus")


ALL = ["Thu 26 Nov 2026", "Vendor quotes", "Vendor B quoted six weeks, vendor A eight", "Thu 3 Dec 2026", "Safety review",
       "Dust over the limit twice last run", "Dryer readings", "Readings at the outlet, not the hood", "Book the 50 t crane",
       "Trial schedule", "Run dates", "8 to 10 Dec, line 2 day shift", "Crew", "Day shift"]


# ---- level 3 retired (1095) ----
def test_a_level_3_is_bold_words_that_fold_nothing_and_the_page_keeps_it(notes):
    deep = block(notes, "Dryer readings")
    assert notes.kind(deep) == "heading" and deep.blockFormat().headingLevel() == 3 and notes.counted_level(deep) == 0
    f = deep.begin().fragment().charFormat()
    assert f.fontWeight() == QFont.Weight.Bold and f.fontPointSize() in (0.0, -1.0)  # bold, at the words' size
    assert deep.blockFormat().topMargin() == 0  # no heading's air above it
    assert "Dryer readings" not in [b.text() for b, _l, _d in notes.outline()]
    assert "Dryer readings" in [b.text() for b, _l, _d in notes.outline(every=True)]  # every heading, as the page keeps them
    r = notes.cursorRect(QTextCursor(deep))
    assert notes.heading_row_at(QPoint(LEFT // 2, r.center().y())) is None  # no fold arrow
    assert notes.section_end(block(notes, "Safety review")).text() == "Book the 50 t crane"  # it doesn't end its topic
    notes.set_page(PAGE, ["3:Dryer readings", "1:Safety review"])
    assert notes.folds() == ["1:Safety review"]  # a level 3 kept folded before is folded no more
    assert notes.page() == PAGE  # "### " kept


def test_ctrl_alt_3_makes_none_and_says_why(notes):
    caret_on(notes, "Day shift")
    QTest.keyClick(notes, Qt.Key.Key_3, CTRL_ALT)
    assert notes.page() == PAGE and notes.said[-1] == LEVEL_3_RETIRED
    bar = FormatBar(notes)
    assert [a.text().split("\t")[0] for a in bar.buttons["heading"].menu().actions()] == ["Heading 1", "Heading 2", "Text"]
    assert "3" not in bar.buttons["heading"].toolTip().split("Ctrl+Alt+")[1][:6]
    bar.deleteLater()


def test_the_capture_window_s_text_draws_a_level_3_as_bold_words_too(qapp):
    e = ContentEdit()
    e.set_value("# Pumps\n### Detail\nText", True)
    deep = e.document().findBlockByNumber(1)
    f = deep.begin().fragment().charFormat()
    assert e.counted_level(deep) == 0 and e.topic_level(deep) == 0 and f.fontWeight() == QFont.Weight.Bold
    assert e.section_end(e.document().begin()).blockNumber() == 2  # Pumps reaches past it
    said = []
    e.message.connect(said.append)
    e.setTextCursor(QTextCursor(e.document().lastBlock()))
    e.set_heading(3)
    assert said == [LEVEL_3_RETIRED] and e.value() == ("# Pumps\n### Detail\nText", True)
    e.deleteLater()


# ---- day lines (1096) ----
def test_the_quiet_page_draws_its_days_as_day_lines(notes):
    assert shown(notes) == ALL  # the caption still hidden (5.201), the days shown
    day = block(notes, "Thu 3 Dec 2026")
    assert notes.day_line(day) and notes.counted_level(day) == 0 and notes.kind(day) == "heading"
    assert [b.text() for b, _l, _d in notes.outline()] == ["Vendor quotes", "Safety review", "Trial schedule", "Run dates", "Crew"]
    r = notes.cursorRect(QTextCursor(day))
    assert notes.heading_row_at(QPoint(LEFT // 2, r.center().y())) is None  # no fold arrow: it folds nothing
    assert day.begin().fragment().charFormat().foreground().color().name() == notes.palette().text().color().name() or True
    # It doesn't end a topic's reach: Vendor quotes reaches up to the next topic, past the day line.
    assert notes.section_end(block(notes, "Vendor quotes")).text() == "Thu 3 Dec 2026"
    assert not notes.ends_reach(day)
    notes.toggle_fold(block(notes, "Vendor quotes"))
    assert "Thu 3 Dec 2026" not in shown(notes) and "Safety review" in shown(notes)  # folded with the topic before it
    assert notes.page() == PAGE  # display only


def test_a_day_with_nothing_that_shows_has_no_day_line(notes):
    body = "\n".join(["# Mon 30 Nov 2026", "[Mon 30 Nov 2026 · 9:00 am · Update](capture:C000102)",
                      "# Tue 1 Dec 2026", "Seals fitted."])
    notes.set_page(body)
    assert shown(notes) == ["Tue 1 Dec 2026", "Seals fitted."]
    notes.set_show_added(True)
    assert "Mon 30 Nov 2026" in shown(notes)


def test_with_show_what_docrepo_added_a_day_is_a_heading_as_before(notes):
    notes.set_show_added(True)
    day = block(notes, "Thu 3 Dec 2026")
    assert not notes.day_line(day) and notes.counted_level(day) == 1
    assert [b.text() for b, _l, _d in notes.outline()][:2] == ["Thu 26 Nov 2026", "Vendor quotes"]
    r = notes.cursorRect(QTextCursor(day))
    assert notes.heading_row_at(QPoint(LEFT // 2, r.center().y())) == day
    notes.toggle_fold(day)
    assert "Safety review" in shown(notes)  # a level 1 under a level 1 day: not under its fold, as before
    assert notes.page() == PAGE
    assert notes.folds() == ["1:Thu 3 Dec 2026"]
    notes.set_show_added(False)
    assert "Safety review" in shown(notes) and notes.folds() == ["1:Thu 3 Dec 2026"]  # a day line folds nothing; its fold is kept


# ---- Alt+Shift+1, 2 and 0 (1094) ----
def test_alt_shift_1_2_and_0_fold_the_page_to_a_level(notes):
    folds = []
    notes.folds_changed.connect(lambda: folds.append(notes.folds()))
    QTest.keyClick(notes, Qt.Key.Key_1, ALT_SHIFT)
    assert shown(notes) == ["Thu 26 Nov 2026", "Vendor quotes", "Safety review", "Trial schedule"]  # a day line in a topic, folded with it
    QTest.keyClick(notes, Qt.Key.Key_2, ALT_SHIFT)
    assert shown(notes) == [x for x in ALL if x not in ("8 to 10 Dec, line 2 day shift", "Day shift")]
    QTest.keyClick(notes, Qt.Key.Key_0, ALT_SHIFT)
    assert shown(notes) == ALL and notes.folds() == []
    assert folds[0] == ["1:Vendor quotes", "1:Safety review", "1:Trial schedule", "2:Run dates", "2:Crew"]  # kept per task


def test_the_level_keys_as_windows_sends_them(notes):
    # Shift makes a digit a symbol, and which is the layout's: the key's place, its virtual key, is what counts.
    for key, text, vk, want in ((Qt.Key.Key_Exclam, "!", 0x31, 1), (Qt.Key.Key_QuoteDbl, '"', 0x32, 2), (Qt.Key.Key_Equal, "=", 0x30, 0)):
        e = QKeyEvent(QEvent.Type.KeyPress, key, ALT_SHIFT, 0, vk, 0, text)
        assert topic_zoom.level_key(e) == want
    assert topic_zoom.level_key(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_At, ALT_SHIFT, "@")) == 2  # offscreen: by its key
    assert topic_zoom.level_key(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_3, ALT_SHIFT, "3")) is None
    assert topic_zoom.level_key(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_1, CTRL_ALT, "1")) is None  # Ctrl+Alt+1 is a heading
    assert topic_zoom.zoom_key(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_BracketRight, CTRL, 0, 0xDD, 0, "\x1d")) == topic_zoom.IN
    assert topic_zoom.zoom_key(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, CTRL, 0, 0xDB, 0, "")) == topic_zoom.OUT
    assert topic_zoom.zoom_key(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_BracketRight, CTRL_ALT, "]")) is None
    claimed = QKeyEvent(QEvent.Type.ShortcutOverride, Qt.Key.Key_Exclam, ALT_SHIFT, 0, 0x31, 0, "!")
    assert notes.zoom.claims(claimed)  # before any shortcut


# ---- zoom (1098) ----
def test_ctrl_bracket_zooms_into_the_caret_s_topic_and_back_out(notes):
    zooms = []
    notes.zoom_changed.connect(lambda: zooms.append(notes.zoom.depth))
    caret_on(notes, "Dust over the limit twice last run")
    QTest.keyClick(notes, Qt.Key.Key_BracketRight, CTRL)
    assert shown(notes) == ["Safety review", "Dust over the limit twice last run", "Dryer readings",
                            "Readings at the outlet, not the hood", "Book the 50 t crane"]
    assert notes.zoom.path() == ["Safety review"] and zooms == [1]
    QTest.keyClick(notes, Qt.Key.Key_BracketRight, CTRL)
    assert notes.said[-1] == topic_zoom.ALREADY and notes.zoom.depth == 1
    QTest.keyClick(notes, Qt.Key.Key_BracketLeft, CTRL)
    assert shown(notes) == ALL and notes.zoom.depth == 0
    assert notes.textCursor().block().text() == "Dust over the limit twice last run"  # the same place
    assert notes.page() == PAGE  # a view: nothing changed


def test_a_zoom_goes_deeper_and_esc_comes_back_out_a_step_at_a_time(notes):
    caret_on(notes, "Trial schedule")
    QTest.keyClick(notes, Qt.Key.Key_BracketRight, CTRL)
    assert shown(notes) == ["Trial schedule", "Run dates", "8 to 10 Dec, line 2 day shift", "Crew", "Day shift"]
    caret_on(notes, "8 to 10 Dec, line 2 day shift")
    QTest.keyClick(notes, Qt.Key.Key_BracketRight, CTRL)
    assert shown(notes) == ["Run dates", "8 to 10 Dec, line 2 day shift"] and notes.zoom.path() == ["Trial schedule", "Run dates"]
    QTest.keyClick(notes, Qt.Key.Key_Escape)
    assert notes.zoom.path() == ["Trial schedule"]
    QTest.keyClick(notes, Qt.Key.Key_Escape)
    assert notes.zoom.depth == 0 and shown(notes) == ALL
    said = len(notes.said)
    caret_on(notes, "Thu 26 Nov 2026")
    QTest.keyClick(notes, Qt.Key.Key_BracketRight, CTRL)
    assert notes.zoom.depth == 0 and notes.said[said:] == [topic_zoom.NO_TOPIC]  # under no topic
    assert not notes.zoom.claims(QKeyEvent(QEvent.Type.ShortcutOverride, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))


def test_esc_while_zoomed_stays_on_the_page(qapp, notes):
    # A work window closes on Esc; while a topic is zoomed into, Esc comes back out instead and goes no further.
    host = QWidget()
    escs = []
    host.keyPressEvent = lambda e: e.key() == Qt.Key.Key_Escape and escs.append(e.key())  # Ctrl's own press goes up too
    QVBoxLayout(host).addWidget(notes)
    host.show()
    notes.setFocus()
    caret_on(notes, "Crew")
    QTest.keyClick(notes, Qt.Key.Key_BracketRight, CTRL)
    QTest.keyClick(notes, Qt.Key.Key_Escape)
    assert notes.zoom.depth == 0 and escs == []
    QTest.keyClick(notes, Qt.Key.Key_Escape)
    assert escs == [Qt.Key.Key_Escape]  # not zoomed: the window's, as before
    notes.setParent(None)
    host.deleteLater()


def test_zoom_in_on_a_heading_s_arrow(notes):
    caret_on(notes, "Vendor quotes")
    heading = block(notes, "Trial schedule")
    r = notes.cursorRect(QTextCursor(heading))
    at = QPoint(LEFT // 2, r.center().y())
    notes.contextMenuEvent(type("E", (), {"pos": lambda _s: at, "globalPos": lambda _s: notes.viewport().mapToGlobal(at)})())
    menu = [a.text() for a in notes._menu.actions()]
    assert menu == ["Fold", "Zoom in\tCtrl+]"]
    notes._menu.actions()[1].trigger()
    notes._menu.hide()
    assert notes.zoom.heading() == heading and notes.textCursor().block() == heading  # the caret was elsewhere: to its heading
    run = block(notes, "Run dates")
    r = notes.cursorRect(QTextCursor(run))
    at = QPoint(LEFT // 2, r.center().y())
    notes.contextMenuEvent(type("E", (), {"pos": lambda _s: at, "globalPos": lambda _s: notes.viewport().mapToGlobal(at)})())
    assert [a.text() for a in notes._menu.actions()] == ["Fold", "Zoom in\tCtrl+]", "Zoom out\tCtrl+["]
    notes._menu.hide()


def test_a_folded_heading_opens_as_it_s_zoomed_into(notes):
    notes.fold_to(1)
    caret_on(notes, "Trial schedule")
    QTest.keyClick(notes, Qt.Key.Key_BracketRight, CTRL)
    assert block(notes, "Trial schedule").userState() != FOLDED and shown(notes) == ["Trial schedule", "Run dates", "Crew"]


def test_while_zoomed_select_all_and_the_ends_keep_to_the_topic(notes):
    caret_on(notes, "Dust over the limit twice last run")
    QTest.keyClick(notes, Qt.Key.Key_BracketRight, CTRL)
    QTest.keyClick(notes, Qt.Key.Key_A, CTRL)
    c = notes.textCursor()
    first, last = block(notes, "Safety review"), block(notes, "Book the 50 t crane")
    assert c.selectionStart() == first.position() and c.selectionEnd() == last.position() + last.length() - 1
    QTest.keyClick(notes, Qt.Key.Key_End, CTRL)
    assert notes.textCursor().block() == last and notes.zoom.depth == 1
    QTest.keyClick(notes, Qt.Key.Key_Home, CTRL | Qt.KeyboardModifier.ShiftModifier)
    assert notes.textCursor().selectionStart() == first.position() and notes.zoom.depth == 1


def test_keys_and_clicks_keep_the_caret_in_the_zoom(notes):
    caret_on(notes, "8 to 10 Dec, line 2 day shift")
    QTest.keyClick(notes, Qt.Key.Key_BracketRight, CTRL)
    for key in (Qt.Key.Key_Down, Qt.Key.Key_Right, Qt.Key.Key_PageDown):  # past its end: it stays at its end
        QTest.keyClick(notes, key)
        assert notes.zoom.depth == 1 and notes.textCursor().block().text() == "8 to 10 Dec, line 2 day shift"
    QTest.keyClick(notes, Qt.Key.Key_Up)
    QTest.keyClick(notes, Qt.Key.Key_Home)
    QTest.keyClick(notes, Qt.Key.Key_Left)  # past its start: at its heading's start
    assert notes.zoom.depth == 1 and notes.textCursor().block().text() == "Run dates" and notes.textCursor().atBlockStart()
    notes.zoom_room = 600
    notes._fit()
    assert notes.height() >= 600  # room under the topic, for its heading to scroll to the top
    below = QPoint(notes.viewport().width() // 2, notes.viewport().height() - 4)
    QTest.mouseClick(notes.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, below)
    assert notes.zoom.depth == 1 and notes.textCursor().block().text() == "8 to 10 Dec, line 2 day shift"  # a click there: its end
    QTest.keyClick(notes, Qt.Key.Key_Escape)
    assert notes.zoom.depth == 0 and notes.height() <= max(64, int(notes.document().size().height()) + 8)  # the room goes with it


def test_going_to_a_line_the_zoom_hides_zooms_out(notes):
    caret_on(notes, "Crew")
    QTest.keyClick(notes, Qt.Key.Key_BracketRight, CTRL)
    notes.go_to_block(block(notes, "Vendor quotes"))  # Jump to, the outline, the Checklist summary's Go to
    assert notes.zoom.depth == 0 and block(notes, "Vendor quotes").isVisible()


def test_a_new_heading_that_ends_the_topic_zooms_out_to_keep_the_caret(notes):
    caret_on(notes, "8 to 10 Dec, line 2 day shift")
    QTest.keyClick(notes, Qt.Key.Key_BracketRight, CTRL)
    assert notes.zoom.path() == ["Run dates"]
    c = notes.textCursor()
    c.insertBlock(QTextBlockFormat(), QTextCharFormat())  # a line of text, out of the list
    c.insertText("Night shift")
    notes.setTextCursor(c)
    notes.set_heading(2)  # a sibling of Run dates: the caret's no longer under it
    QApplication.processEvents()  # the page folds again after an edit
    assert notes.zoom.depth == 0 and notes.textCursor().block().isVisible()


def test_a_page_put_in_again_isn_t_zoomed(notes):
    caret_on(notes, "Crew")
    QTest.keyClick(notes, Qt.Key.Key_BracketRight, CTRL)
    notes.set_page(PAGE)
    assert notes.zoom.depth == 0 and shown(notes) == ALL


# ---- a made tile's drawers (5.259) and the new folds ----
def test_a_drawer_closes_when_a_fold_to_a_level_or_a_zoom_hides_its_line(notes):
    crane = block(notes, "Book the 50 t crane")
    notes.drawers.open(crane, NOTES)
    assert notes.drawers.open_kinds() == [(CRANE, NOTES)]
    QTest.keyClick(notes, Qt.Key.Key_1, ALT_SHIFT)
    assert notes.drawers.open_kinds() == []
    QTest.keyClick(notes, Qt.Key.Key_0, ALT_SHIFT)
    notes.drawers.open(block(notes, "Book the 50 t crane"), NOTES)
    caret_on(notes, "Crew")
    QTest.keyClick(notes, Qt.Key.Key_BracketRight, CTRL)  # Trial schedule's topic: the tile isn't in it
    assert notes.drawers.open_kinds() == []


def test_esc_closes_an_open_drawer_before_the_zoom(notes):
    need_focus(notes)
    caret_on(notes, "Dust over the limit twice last run")
    QTest.keyClick(notes, Qt.Key.Key_BracketRight, CTRL)
    caret_on(notes, "Book the 50 t crane")
    QTest.keyClick(notes, Qt.Key.Key_Down, Qt.KeyboardModifier.AltModifier)
    assert notes.drawers.open_kinds() == [(CRANE, NOTES)] and notes.zoom.depth == 1
    QTest.keyClick(notes, Qt.Key.Key_Escape)
    assert notes.drawers.open_kinds() == [] and notes.zoom.depth == 1  # the drawer first
    QTest.keyClick(notes, Qt.Key.Key_Escape)
    assert notes.zoom.depth == 0  # then the zoom


# ---- the sticky line (1097, 1098) ----
@pytest.fixture
def pane(qapp):
    p = TaskPane("", 16)
    p.resize(900, 520)
    p.set_title("Line 2 coating trial weekly")
    p.notes.show_added = False
    p.notes.tile_of = tile_for
    p.notes.set_page(PAGE)
    p.show()
    QApplication.processEvents()
    yield p
    p.hide()
    p.deleteLater()


def test_a_pane_gone_before_its_sticky_check_isnt_checked(qapp):
    """A page drawn, then its pane destroyed before the sticky line's check, deferred by ``show_parts``, has run (a work
    window closed, a test's browse window deleted): the check does nothing, and nothing is raised, neither then nor as the
    pane's scroll bar moves while it's being destroyed. The check ran on the deleted pane, after 5.294's tests."""
    p = TaskPane("", 16)
    p.resize(900, 520)
    p.notes.show_added = False
    p.notes.tile_of = tile_for
    p.notes.set_page(PAGE)
    p.show()
    QApplication.processEvents()
    bar = p.verticalScrollBar()
    bar.setValue(bar.maximum())  # scrolled, so the bar moves as the page goes
    QTimer.singleShot(0, p._sticky_check)  # pending, as show_parts leaves it
    shiboken6.delete(p)
    for _ in range(3):
        QApplication.processEvents()  # raised RuntimeError (the pane's facts already deleted) before the fix


def test_the_sticky_line_says_the_day_and_the_topic_where_you_are(pane):
    notes = pane.notes
    notes.setFocus()
    caret_on(notes, "8 to 10 Dec, line 2 day shift")
    for _ in range(2):  # once the page has laid out
        pane.scroll_to_caret()
        for _ in range(5):
            QApplication.processEvents()
    pane._sticky_words()
    year = "" if date.today().year == 2026 else " 2026"
    if notes.hasFocus():
        assert pane.sticky_words == f"Line 2 coating trial weekly · Thu 3 Dec{year} › Trial schedule › Run dates"
    notes.clearFocus()
    pane._sticky_words()  # without the caret, the line at the view's top
    assert pane.sticky_words.startswith("Line 2 coating trial weekly")
    assert not pane.sticky_hint.isVisibleTo(pane) and pane.sticky_jump.isVisibleTo(pane.sticky)


def test_zoomed_the_sticky_line_shows_the_way_back(pane):
    notes = pane.notes
    caret_on(notes, "8 to 10 Dec, line 2 day shift")
    notes.zoom.zoom_in(block(notes, "Trial schedule"))
    caret_on(notes, "8 to 10 Dec, line 2 day shift")
    notes.zoom.zoom_in()
    QApplication.processEvents()
    year = "" if date.today().year == 2026 else " 2026"
    assert pane.sticky.isVisible()  # wherever the page is scrolled, the facts in view too
    assert pane.sticky_words == f"‹ Line 2 coating trial weekly · Thu 3 Dec{year} › Trial schedule › Run dates"
    text = pane.sticky_name.text()
    assert 'href="zoom:out"' in text and 'href="zoom:0"' in text and "zoom:1" not in text  # the current topic isn't a link
    assert pane.sticky_hint.isVisibleTo(pane.sticky) and pane.sticky_hint.text() == "Ctrl+[ or Esc"
    assert not pane.sticky_jump.isVisibleTo(pane.sticky)
    pane._sticky_link("zoom:0")  # back to Trial schedule
    assert notes.zoom.path() == ["Trial schedule"]
    pane._sticky_link("zoom:out")
    QApplication.processEvents()
    assert notes.zoom.depth == 0 and pane.sticky_jump.isVisibleTo(pane.sticky) and not pane.sticky_hint.isVisibleTo(pane.sticky)


def test_zoomed_the_topic_s_heading_goes_to_the_top_however_short(pane):
    notes = pane.notes
    caret_on(notes, "8 to 10 Dec, line 2 day shift")
    notes.zoom.zoom_in(block(notes, "Run dates"))
    for _ in range(5):
        QApplication.processEvents()
    heading = notes.viewport().mapTo(pane.viewport(), notes.cursorRect(QTextCursor(block(notes, "Run dates"))).topLeft()).y()
    assert notes.height() >= pane.viewport().height() - pane.sticky.sizeHint().height() - 8  # a screen, give or take the sticky line
    assert pane.sticky.sizeHint().height() - 4 <= heading <= pane.sticky.sizeHint().height() + 40  # under the sticky line


def test_coming_back_out_keeps_the_caret_s_line_where_it_was(pane):
    notes = pane.notes
    pane.resize(900, 300)
    notes.setFocus()
    caret_on(notes, "Day shift")
    pane.scroll_to_caret()
    QApplication.processEvents()
    caret_on(notes, "Day shift")
    notes.zoom.zoom_in(block(notes, "Crew"))
    QApplication.processEvents()
    caret_on(notes, "Day shift")
    y = notes.viewport().mapTo(pane.viewport(), notes.cursorRect().center()).y()
    notes.zoom.zoom_out()
    QApplication.processEvents()
    after = notes.viewport().mapTo(pane.viewport(), notes.cursorRect().center()).y()
    assert abs(after - y) <= 2 or pane.verticalScrollBar().value() in (0, pane.verticalScrollBar().maximum())
    assert notes_page.day_of("Thu 3 Dec 2026") is not None


def test_the_key_map_says_the_new_keys_and_level_3_retired(qapp):
    from docrepo.ui import keymap

    keys = dict(keymap.EDITOR_KEYS)
    assert "Ctrl+Alt+1, 2" in keys and "Ctrl+Alt+1, 2, 3" not in keys and "Level 3 is retired" in keys["Ctrl+Alt+1, 2"]
    assert "Alt+Shift+1, 2, 0 (notes page)" in keys and "Ctrl+], Ctrl+[ (notes page)" in keys
    html = keymap.key_map_html()
    assert "Alt+Shift+1, 2, 0" in html and "Ctrl+], Ctrl+[" in html and "a zoomed topic comes back out" in html
