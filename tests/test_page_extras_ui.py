"""A project's notes in the editor, offscreen (release 5.266, the design workspace's ``docs/mods/notes-tasks-plan.md``,
release K: decisions 1104 to 1107): the grey Add a heading line and a stock heading made real from it, the Meetings
heading drawn in the page's margins (folded, opened and kept, ten rows then Show all, a meeting opened in its drawer),
the page's text unchanged by either, the outline and folding; then in the browse window and the workspace, the HTML
forms and the header's section gone on a project. ``test_project_notes.py`` has ``docrepo.project_notes`` without Qt.
Every name here is made up."""
from __future__ import annotations

import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import date  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, QPoint, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QKeyEvent, QTextCursor  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from docrepo import db, drawers, project_notes  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.dates import long_date, to_date  # noqa: E402
from docrepo.drawers import NoteLine  # noqa: E402
from docrepo.project_notes import MEETINGS_OPEN, MeetingLine  # noqa: E402
from docrepo.stock_headings import DEFAULTS  # noqa: E402
from docrepo.ui import page_extras  # noqa: E402
from docrepo.ui import workspace as workspace_ui  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.notes_edit import NotesEdit  # noqa: E402
from docrepo.ui.page_extras import DRAWN, ROW_H  # noqa: E402

DAY = date(2026, 12, 9)
PROJECT, TASK = "T000008", "T000009"
ALT = Qt.KeyboardModifier.AltModifier
NONE = Qt.KeyboardModifier.NoModifier
CTRL = Qt.KeyboardModifier.ControlModifier
#: Twelve made-up meetings, newest first; the third's home is a task under the project.
MEETINGS = [MeetingLine(f"T1000{n:02d}", f"2026-12-{20 - n:02d}", f"Line 2 weekly {n}", "Pump works" if n == 2 else "",
                        "T000030" if n == 2 else "") for n in range(12)]
FACTS = drawers.Drawers((NoteLine("heading", "Vendor quotes", 2), NoteLine("text", "Vendor B quoted six weeks", 1, "•")), False, (), 0)
#: A project's page: words, Background, a day line, then its first topic of its own.
PAGE = "\n".join(["Opening words", "# Background", "Why it started.", "# Mon 7 Dec 2026", "# Pumps", "Pump words.", "## Seals",
                  "Seal words.", "Last line."])


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def notes(qapp):
    e = NotesEdit()
    e.resize(760, 640)
    e.page_task = PROJECT
    e.show_added = False
    e.tile_today = lambda: DAY
    e.found = list(MEETINGS)
    e.is_project = lambda t: t == PROJECT
    e.meetings_of = lambda t: e.found if t == PROJECT else []
    e.stock_headings = lambda: list(DEFAULTS)
    e.asked = []
    e.drawer_of = lambda t: e.asked.append(t) or FACTS
    e.opened_refs = []
    e.open_ref.connect(e.opened_refs.append)
    e.show()
    e.activateWindow()
    e.setFocus()
    QApplication.processEvents()
    yield e
    e.drawers.close_all(strip=False)
    e.close()
    e.deleteLater()


def page(notes, body: str = PAGE, folds=None):
    notes.set_page(body, list(folds or ()))
    settle()
    return list(notes.blocks())


def settle(n: int = 4) -> None:
    for _ in range(n):
        QApplication.processEvents()


def block(notes, text: str):
    return next(b for b in notes.blocks() if b.text() == text)


def caret_on(notes, b) -> None:
    c = QTextCursor(b)
    c.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    notes.setTextCursor(c)


def click_on(widget, rect, mods=NONE) -> None:
    QTest.mouseClick(widget, Qt.MouseButton.LeftButton, mods, rect.center())
    settle()


def part(notes, what: str, which: str = ""):
    return next(r for w, x, r in notes.extras.box.parts() if w == what and (not which or x == which))


def rows(notes) -> list[str]:
    return [x for w, x, _r in notes.extras.box.parts() if w == "row"]


# ---- the Add a heading line (1104 as amended) ----
def test_a_project_names_its_missing_stock_headings_on_one_grey_line_not_in_the_page(notes):
    page(notes, "Opening words\nMore words")
    x = notes.extras
    assert x.on and [h.name for h in x.missing] == ["Background", "Path forward", "Decisions", "Open questions"]
    assert x.add.isVisible() and notes.viewportMargins().top() == page_extras.ADD_H  # room above the text, not a block
    assert [h.name for _r, h in x.add.targets()] == ["Background", "Path forward", "Decisions", "Open questions"]
    boxes = [r for r, _h in x.add.targets()]
    assert all(a.right() < b.left() for a, b in zip(boxes, boxes[1:])) and len({r.top() for r in boxes}) == 1  # one line
    assert notes.page() == "Opening words\nMore words" and notes.document().blockCount() == 2
    page(notes)
    assert [h.name for h in x.missing] == ["Path forward", "Decisions", "Open questions"]  # Background's there


def test_a_click_writes_it_in_its_settings_place_with_the_caret_under_it(notes):
    page(notes)
    x = notes.extras
    decisions = next(r for r, h in x.add.targets() if h.name == "Decisions")
    click_on(x.add, decisions)
    assert notes.textCursor().block().text() == "" and notes.textCursor().block().previous().text() == "Decisions"
    lines = notes.page_all().split("\n")
    assert lines[:5] == ["Opening words", "# Background", "Why it started.", "# Decisions", ""]  # after Background's section
    assert notes.page() == PAGE  # untouched, it isn't kept
    assert [h.name for h in x.missing] == ["Path forward", "Open questions"]
    QTest.keyClicks(notes, "Go with vendor B.")
    settle()
    assert notes.page().split("\n")[3:6] == ["# Decisions", "Go with vendor B.", "# Mon 7 Dec 2026"]


def test_left_empty_it_goes_again_with_no_undo_step_of_its_own(notes):
    page(notes)
    x = notes.extras
    steps = notes.document().availableUndoSteps()
    click_on(x.add, next(r for r, h in x.add.targets() if h.name == "Open questions"))
    assert "Open questions" in notes.page_all() and x.pending_lines()
    caret_on(notes, block(notes, "Pump words."))
    settle()
    assert notes.page_all() == PAGE and notes.document().blockCount() == len(PAGE.split("\n"))
    assert notes.document().availableUndoSteps() == steps and not notes.document().isRedoAvailable()
    assert "Open questions" in [h.name for h in x.missing] and x.pending_lines() == set()


def test_picking_a_stock_heading_from_the_list_on_a_project_writes_it_in_its_place(notes):
    page(notes, PAGE + "\n# Dec")  # its first words typed, then Decisions picked from the list
    typed = notes.document().lastBlock()
    option = type("Option", (), {"value": "Decisions"})()
    assert notes.place_stock(typed, option)
    settle()
    lines = notes.page_all().split("\n")
    assert lines[3] == "# Decisions" and lines[-1] == "Last line."  # the line being typed went; it's at its place instead
    notes.is_project = lambda t: False
    page(notes, PAGE + "\n# Dec")
    assert not notes.place_stock(notes.document().lastBlock(), option)  # an ordinary task: where it's typed, as before


def test_the_line_goes_once_all_four_are_there_and_an_ordinary_task_has_none(notes):
    page(notes, "# Background\nWhy.\n# Path forward\n# Decisions\n# Open questions")
    assert notes.extras.missing == [] and not notes.extras.add.isVisible() and notes.viewportMargins().top() == 0
    notes.page_task = TASK
    page(notes)
    x = notes.extras
    assert not x.on and not x.add.isVisible() and not x.box.isVisible()
    assert notes.viewportMargins().top() == 0 and notes.viewportMargins().bottom() == 0
    assert all(x.room_of(b) == 0 for b in notes.blocks()) and notes.outline(drawn=True) == notes.outline()


# ---- the Meetings heading (1106 and 1107 as amended) ----
def test_it_is_folded_at_first_with_its_count_and_last_day(notes):
    page(notes)
    x = notes.extras
    assert x.box.isVisible() and not x.opened and rows(notes) == []
    assert x.head_words() == f"· 12 · last {long_date(to_date('2026-12-20'), DAY)}"
    assert notes.page() == PAGE and MEETINGS_OPEN not in notes.folds()


def test_opened_it_stays_open_when_the_page_is_shown_again(notes):
    page(notes)
    kept = []
    notes.folds_changed.connect(lambda: kept.append(notes.folds()))
    click_on(notes.extras.box, part(notes, "head"))
    assert notes.extras.opened and kept and MEETINGS_OPEN in kept[-1]
    page(notes, folds=notes.folds())
    assert notes.extras.opened and len(rows(notes)) == 10
    page(notes)
    assert not notes.extras.opened  # with no key, folded


def test_ten_rows_of_twelve_then_show_all_until_the_page_is_shown_again(notes):
    page(notes, folds=[MEETINGS_OPEN])
    assert rows(notes) == [m.meeting for m in MEETINGS[:10]]
    assert all(r.height() == ROW_H == 22 for w, _x, r in notes.extras.box.parts() if w == "row")
    click_on(notes.extras.box, part(notes, "more"))
    assert rows(notes) == [m.meeting for m in MEETINGS] and not any(w == "more" for w, _x, _r in notes.extras.box.parts())
    page(notes, folds=[MEETINGS_OPEN])
    assert len(rows(notes)) == 10


def test_its_room_is_the_topic_s_margin_above_its_day_line_and_the_page_is_unchanged(notes):
    page(notes, folds=[MEETINGS_OPEN])
    x = notes.extras
    day, pumps = block(notes, "Mon 7 Dec 2026"), block(notes, "Pumps")
    assert x.room_of(day) == x.box.wanted_height() and x.room_of(pumps) == 0  # above the day line, so the date stays with its topic
    r = notes.document().documentLayout().blockBoundingRect(day)
    above = notes.viewport().mapTo(notes, QPoint(0, round(r.top()) - notes.verticalScrollBar().value())).y()
    assert x.box.geometry().bottom() < above and x.box.geometry().top() > notes.cursorRect(QTextCursor(block(notes, "Why it started."))).top()
    assert notes.page() == PAGE and notes.page_all() == PAGE  # margins aren't text
    assert notes.document().availableUndoSteps() == 0  # and no step of Ctrl+Z
    page(notes, "Opening words\n# Background\nWhy.")  # no topic of its own: under the last line
    assert x._at is None and notes.viewportMargins().bottom() == x.box.wanted_height()


def wait(n: int = 4) -> None:
    """Settled past the page's 150 ms check after an edit."""
    for _ in range(n):
        QTest.qWait(60)
    settle()


def test_an_edit_that_moves_its_room_moves_it_in_the_same_step_of_ctrl_z(notes):
    """The topic it sits over taken off with a selection and Backspace: its room goes to the next topic in that edit's
    step, so one Ctrl+Z puts back the topic and the room together, and the owner's edit is never undone with it."""
    page(notes, "Opening words\n# Background\nWhy.\n# Pumps\nPump words.\n# Valves\nValve words.")
    x, doc = notes.extras, notes.document()
    assert x._at.block().text() == "Pumps"
    pumps = block(notes, "Pumps")
    c = QTextCursor(pumps.previous())
    c.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    c.setPosition(pumps.position() + pumps.length() - 1, QTextCursor.MoveMode.KeepAnchor)
    notes.setTextCursor(c)
    QTest.keyClick(notes, Qt.Key.Key_Backspace)
    wait()
    assert "Pumps" not in [b.text() for b in notes.blocks()]  # the edit stands
    valves = block(notes, "Valves")
    assert x._at.block() == valves and valves.blockFormat().topMargin() == notes.base_top(valves) + x._room and x.box.isVisible()
    notes.undo()
    wait()
    assert notes.page() == "Opening words\n# Background\nWhy.\n# Pumps\nPump words.\n# Valves\nValve words."
    pumps, valves = block(notes, "Pumps"), block(notes, "Valves")
    assert pumps.blockFormat().topMargin() == notes.base_top(pumps) + x._room and valves.blockFormat().topMargin() == notes.base_top(valves)
    assert not doc.isUndoAvailable()


def test_typing_a_topic_above_it_waits_for_the_next_edit_and_never_makes_a_step_of_its_own(notes):
    """A topic's words typed above it: typed characters aren't an edit block Qt can join, so the room stays over the old
    topic, drawn there, until the next edit (Enter) moves it; each Ctrl+Z undoes the owner's own edits."""
    page(notes, "Opening words\n# Background\nWhy.\n# Pumps\nPump words.")
    x = notes.extras
    caret_on(notes, block(notes, "Why."))
    QTest.keyClick(notes, Qt.Key.Key_Return)
    QTest.keyClick(notes, Qt.Key.Key_1, CTRL | ALT)
    QTest.keyClicks(notes, "Valves")
    wait()
    assert x._at.block().text() == "Pumps" and x.box.isVisible()  # it waits, drawn where its room is
    QTest.keyClick(notes, Qt.Key.Key_Escape)
    QTest.keyClick(notes, Qt.Key.Key_End)
    QTest.keyClick(notes, Qt.Key.Key_Return)
    wait()
    valves, pumps = block(notes, "Valves"), block(notes, "Pumps")
    assert x._at.block() == valves and valves.blockFormat().topMargin() == notes.base_top(valves) + x._room
    assert pumps.blockFormat().topMargin() == notes.base_top(pumps)
    while notes.document().isUndoAvailable():
        notes.undo()
        wait(2)
        assert x.box.isHidden() or abs(x._at.block().blockFormat().topMargin() - notes.base_top(x._at.block()) - x._room) < 0.5
    assert notes.page() == "Opening words\n# Background\nWhy.\n# Pumps\nPump words."
    pumps = block(notes, "Pumps")
    assert pumps.blockFormat().topMargin() == notes.base_top(pumps) + x._room and x.box.isVisible()


def test_joinable_tells_an_edit_block_from_typing(qapp):
    from PySide6.QtWidgets import QTextEdit

    e = QTextEdit()
    doc = e.document()
    e.setPlainText("one\ntwo")
    c = QTextCursor(doc)
    c.beginEditBlock()
    c.insertText("Z")
    c.endEditBlock()
    assert page_extras.joinable(doc)
    e.show()
    e.setFocus()
    end = e.textCursor()
    end.movePosition(QTextCursor.MoveOperation.End)
    e.setTextCursor(end)
    QTest.keyClicks(e, "abc")
    assert not page_extras.joinable(doc)
    QTest.keyClicks(e, "def")
    doc.undo()
    assert doc.toPlainText() == "Zone\ntwo"  # the typing still one step, the test having changed nothing
    e.close()
    e.deleteLater()


def test_a_click_on_a_row_opens_its_meeting_in_a_drawer_and_three_ways_close_it(notes):
    page(notes, folds=[MEETINGS_OPEN])
    x = notes.extras
    second = MEETINGS[1].meeting
    before = x.box.wanted_height()
    click_on(x.box, part(notes, "row", second))
    assert x.meeting == second and notes.asked[-1] == second and x.box.drawer.isVisible()
    assert x.box.drawer.foot().endswith("Ctrl+click on the row")
    assert x.box.drawer.geometry().top() >= part(notes, "row", second).bottom()  # under its row
    assert x.box.wanted_height() > before and x.room_of(block(notes, "Mon 7 Dec 2026")) == x.box.wanted_height()
    click_on(x.box, part(notes, "row", second))  # a second click
    assert x.meeting == "" and x.box.drawer is None and x.box.wanted_height() == before
    for key, mods in ((Qt.Key.Key_Escape, NONE), (Qt.Key.Key_Up, ALT)):
        click_on(x.box, part(notes, "row", second))
        notes.setFocus()
        settle()
        if not notes.hasFocus():
            pytest.skip("the offscreen platform gave the page no focus")
        assert x.claims(QKeyEvent(QEvent.Type.ShortcutOverride, key, mods))
        notes.event(QKeyEvent(QEvent.Type.KeyPress, key, mods))
        settle()
        assert x.meeting == "", key
    click_on(x.box, part(notes, "row", second), CTRL)
    assert notes.opened_refs == [second] and x.meeting == ""  # Ctrl+click: its page
    assert notes.page() == PAGE


def test_moving_lines_and_saving_with_it_drawn(notes):
    page(notes, folds=[MEETINGS_OPEN])
    caret_on(notes, block(notes, "Why it started."))
    notes.move_lines(1)  # down past the day line, which shows
    lines = notes.page().split("\n")
    assert lines[:5] == ["Opening words", "# Background", "# Mon 7 Dec 2026", "Why it started.", "# Pumps"]
    notes.undo()
    settle()
    assert notes.page() == PAGE
    caret_on(notes, block(notes, "Pump words."))
    span = notes.line_span()
    assert span is not None and span[2] == ["Pump words."] and PAGE.split("\n")[span[0]] == "Pump words."
    saved = []
    notes.changed.connect(saved.append)
    QTest.keyClicks(notes, " More.")
    notes.save_now()
    assert saved == [PAGE.replace("Pump words.", "Pump words. More.")]  # only the typed words changed


def test_folding_the_page_folds_it_and_alt_shift_0_opens_it(notes):
    page(notes, folds=[MEETINGS_OPEN])
    notes.fold_to(1)
    assert not notes.extras.opened and MEETINGS_OPEN not in notes.folds()
    notes.fold_to(2)
    assert not notes.extras.opened
    notes.fold_to(0)
    assert notes.extras.opened and MEETINGS_OPEN in notes.folds()
    notes.fold_all(True)
    assert not notes.extras.opened


def test_the_outline_lists_meetings_where_it_s_drawn(notes):
    page(notes)
    entries = notes.outline(drawn=True)
    assert [(b.blockNumber() == DRAWN, b.text()) for b, _lv, _day in entries] == [
        (False, "Background"), (True, "Meetings"), (False, "Pumps"), (False, "Seals")]
    assert all(b.blockNumber() != DRAWN for b, _lv, _day in notes.outline())  # the workspace's _to_heading never sees it
    assert all(b.blockNumber() != DRAWN for b, _lv, _day in notes.outline(every=True))


def test_a_typed_meetings_heading_takes_the_list(notes):
    body = "Opening words\n# Meetings\nMy own words on them.\n# Pumps\nPump words."
    page(notes, body)
    x = notes.extras
    assert x.typed_mode() and not any(w == "head" for w, _x, _r in x.box.parts())  # no second heading
    assert rows(notes) == [m.meeting for m in MEETINGS[:10]]  # at its end, under its words
    assert x.room_of(block(notes, "Pumps")) == x.box.wanted_height()
    assert [b.text() for b, _lv, _d in notes.outline(drawn=True)] == ["Meetings", "Pumps"] and notes.page() == body


def test_no_meetings_draw_nothing_and_new_ones_show_when_the_page_is_refreshed(notes):
    notes.found = []
    page(notes)
    x = notes.extras
    assert not x.box.isVisible() and all(x.room_of(b) == 0 for b in notes.blocks()) and x.add.isVisible()
    notes.found = MEETINGS[:3]
    notes.refresh_tiles()
    settle()
    assert x.box.isVisible() and x.head_words().startswith("· 3 ·") and notes.page() == PAGE


# ---- in the browse window and the workspace ----
@pytest.fixture
def setup(qapp, sample_root):
    from workspace_example import AT, make

    conn, root, fs = sample_root
    work = make(conn, root, fs)
    ctx = AppContext(conn, root, fs, Settings(me="P001"), now=lambda: AT)
    capture = CaptureWindow(ctx)
    w = BrowseWindow(ctx, capture)
    w.confirm = lambda title, text: True
    w.show_browse()
    w.resize(1500, 900)
    yield w, work
    for win in list(w.work_windows.values()):
        win.close()
    capture.deleteLater()
    w.deleteLater()


def test_a_project_s_page_has_no_meetings_section_and_draws_its_heading(setup):
    w, work = setup
    w.go_task(work.project)
    settle()
    pane = w.task_pane
    assert not pane.header.groups["meetings"].present  # one list, not two (step 5)
    x = pane.notes.extras
    assert x.on and len(x.found) == len(project_notes.meetings(w.model(), work.project)) > 0 and x.box.isVisible()
    w.go_task(work.crane)  # an ordinary task keeps its section and draws neither
    settle()
    assert not pane.notes.extras.on and not pane.notes.extras.box.isVisible()


def test_all_notes_draws_the_meetings_heading_folded_and_kept_open(setup):
    w, work = setup
    w.go_task(work.project)
    settle()
    pane = w.task_pane
    pane.mode_buttons["all"].click()
    settle()
    first = project_notes.meetings(w.model(), work.project)[0]
    html = pane.all_view.toHtml()
    assert 'href="allnotes:meetings"' in html and f"allnotes:meetrow:{first.meeting}" not in html and "Add a heading" not in html
    w.on_link(QUrl("allnotes:meetings"))
    settle()
    assert MEETINGS_OPEN in json.loads(db.get_state(w.conn, f"notes_folds:{work.project}") or "[]")
    assert f"allnotes:meetrow:{first.meeting}" in pane.all_view.toHtml()
    assert pane.notes.extras.opened  # the page's editor keeps the same
    w.on_link(QUrl(f"allnotes:meetrow:{first.meeting}"))
    settle()
    assert w.state.meeting_open == first.meeting


def test_the_workspace_s_project_notes_draw_it_folded_with_no_add_a_heading_line(setup):
    w, work = setup
    workspace_ui.open_workspace(w, work.crane)
    settle()
    ws = workspace_ui.opened(w)
    assert ws.notes_shown(w.model()) == ("project", work.project)
    html = ws.pane.all_view.toHtml()
    assert 'href="allnotes:meetings"' in html and "Add a heading" not in html and "allnotes:meetrow:" not in html
    ws.on_link("allnotes:meetings")
    settle()
    assert "allnotes:meetrow:" in ws.pane.all_view.toHtml()


def test_a_project_s_meeting_opens_from_its_page_in_the_browse_window(setup):
    w, work = setup
    w.go_task(work.project)
    settle()
    pane = w.task_pane
    x = pane.notes.extras
    x.set_open(True)
    settle()
    first = x.found[0]
    x.open_meeting(first.meeting)
    settle()
    assert x.box.drawer is not None and x.box.drawer.facts is not None  # its page, as a Notes drawer shows a tile's
    x.open_meeting("")
    assert x.box.drawer is None
