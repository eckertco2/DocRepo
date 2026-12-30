"""A tile's fields in the windows, offscreen (release 5.248, the design workspace's ``docs/mods/notes-tasks-plan.md``,
release B: decisions 1088 to 1091): the Who, Due and ⋯ bubbles, Ctrl+Tab and Ctrl+Shift+Tab through them, Enter and Esc
back to the name, ``@`` and ``**`` typed in a name; a tile to make's fields on its item line and its making; a made
tile's fields changed on its task; the collapsed tile; and Task details. ``test_tile_fields.py`` has the rest, without
Qt. Every name here is made up."""
from __future__ import annotations

import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QTextCursor  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from docrepo import db, notes_page, task_tile  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.model import TODAY, Model  # noqa: E402
from docrepo.save import item_names  # noqa: E402
from docrepo.tile_fields import Fields, Pick, line_words  # noqa: E402
from docrepo.ui import tile_edit  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.due_edit import DueEdit  # noqa: E402
from docrepo.ui.notes_edit import NotesEdit  # noqa: E402
from docrepo.ui.page_tasks import WhoEdit  # noqa: E402
from docrepo.ui.tile_bubbles import DUE, MORE, NAME, WHO, MoreEdit  # noqa: E402

NOW = datetime(2026, 12, 7, 9, 30)  # a Monday
DAY = NOW.date()
SETTINGS = Settings(me="P001")
INSTALL = "T000008"
CTRL = Qt.KeyboardModifier.ControlModifier
SHIFT = Qt.KeyboardModifier.ShiftModifier
NONE = Qt.KeyboardModifier.NoModifier


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def press(edit, k, mods=NONE) -> None:
    """A key to whatever has the keyboard: the box, or its bubble."""
    QTest.keyClick(QApplication.focusWidget() or edit, k, mods)


def close_list(edit) -> None:
    """The open bubble's list put away, as a click elsewhere in it would, so Enter is the bubble's."""
    ed = edit.bubbles.editor
    c = ed.completer() if ed is not None else None
    if c is not None and c.popup() is not None:
        c.popup().hide()


def type_in_bubble(edit, words: str, k=Qt.Key.Key_Return) -> None:
    ed = edit.bubbles.editor
    QTest.keyClicks(ed, words)
    close_list(edit)
    QTest.keyClick(ed, k)


def to_end_of(edit, b) -> None:
    c = QTextCursor(b)
    c.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    edit.setTextCursor(c)


def texts(edit) -> list[str]:
    return [p.text for p in edit.bubbles.pills()]


def need_focus(edit) -> None:
    if not edit.hasFocus():
        pytest.skip("the offscreen platform gave the box no focus")


# ---- a notes page alone ----
@pytest.fixture
def notes(qapp, sample_root):
    conn = sample_root[0]
    names = item_names(Model(conn), SETTINGS)
    titles = {"T000020": "Book the 50 t crane"}
    made: list[list] = []

    def tile_for(task_id):
        if task_id not in titles:
            return None
        return task_tile.Tile(task_id, titles[task_id], "Not started", "", False, "", -1, "", (None, None, None), None, False)

    def make(pend):
        made.append(list(pend))
        out = []
        for name, *_rest in pend:
            task_id = f"T{len(titles) + 20:06d}"
            titles[task_id] = name
            out.append(task_id)
        return out

    e = NotesEdit()
    e.resize(760, 420)
    e.page_task = INSTALL
    e.tile_of = tile_for
    e.make_tiles = make
    e.made = made
    e.tile_names = lambda: names
    e.tile_today = lambda: DAY
    e.show()
    e.activateWindow()
    e.setFocus()
    QApplication.processEvents()
    yield e
    e.bubbles.close()
    e.close()
    e.deleteLater()


def open_tile(notes, line: str = notes_page.tile_line("Book the crane")):
    notes.set_page("Words first\n" + line + "\nLast line.")
    b = notes.document().findBlockByNumber(1)
    to_end_of(notes, b)
    return b


def test_ctrl_tab_steps_name_who_due_more_and_back(notes):
    need_focus(notes)
    b = open_tile(notes)
    bub = notes.bubbles
    assert bub.block() == b and texts(notes) == ["+ Who", "+ Due", "⋯"] and all(p.empty for p in bub.pills())
    seen = []
    for _ in range(4):
        press(notes, Qt.Key.Key_Tab, CTRL)
        seen.append(bub.part)
    assert seen == [WHO, DUE, MORE, NAME]
    assert notes.hasFocus() and notes.textCursor().block() == b and notes.textCursor().atBlockEnd()
    seen = []
    for _ in range(4):
        press(notes, Qt.Key.Key_Tab, CTRL | SHIFT)
        seen.append(bub.part)
    assert seen == [MORE, DUE, WHO, NAME]
    assert b.text() == "Book the crane"  # nothing typed into the name
    # Off a tile, Ctrl+Tab isn't the bubbles'.
    to_end_of(notes, notes.document().firstBlock())
    assert bub.block() is None and not bub.pills()


def test_due_in_words_and_enter_or_esc_back_to_the_name(notes):
    need_focus(notes)
    b = open_tile(notes)
    bub = notes.bubbles
    press(notes, Qt.Key.Key_Tab, CTRL)
    press(notes, Qt.Key.Key_Tab, CTRL)
    assert bub.part == DUE and isinstance(bub.editor, DueEdit)
    type_in_bubble(notes, "fri")
    assert bub.part == NAME and bub.editor is None and notes.textCursor().block() == b and notes.textCursor().atBlockEnd()
    assert tile_edit.fields_of(b).due == "2026-12-11" and texts(notes)[:2] == ["+ Who", "Fri 11 Dec"]
    press(notes, Qt.Key.Key_Tab, CTRL)
    press(notes, Qt.Key.Key_Tab, CTRL)
    assert bub.editor.text() == "Fri 11 Dec" and bub.editor.selectedText() == "Fri 11 Dec"  # typing replaces it
    type_in_bubble(notes, "15 dec", Qt.Key.Key_Escape)  # Esc keeps what's typed too
    assert tile_edit.fields_of(b).due == "2026-12-15" and bub.part == NAME
    # Words it can't read leave the Due as it was.
    press(notes, Qt.Key.Key_Tab, CTRL)
    press(notes, Qt.Key.Key_Tab, CTRL)
    type_in_bubble(notes, "soonish")
    assert tile_edit.fields_of(b).due == "2026-12-15"
    # Its line keeps it, the name its words.
    assert notes.page().split("\n")[1] == notes_page.tile_line(line_words("Book the crane", Fields(due="2026-12-15")))
    assert b.text() == "Book the crane"


def test_at_in_a_name_opens_who_and_its_people_are_assignees(notes):
    need_focus(notes)
    b = open_tile(notes)
    bub = notes.bubbles
    QTest.keyClicks(notes, "@")
    assert bub.part == WHO and isinstance(bub.editor, WhoEdit) and b.text() == "Book the crane"
    type_in_bubble(notes, "Tom Becker, priya")
    assert tile_edit.fields_of(b).who == (("P003", "Tom Becker"), ("P002", "Priya Shah"))
    assert texts(notes)[0] == "Tom Becker, Priya Shah"
    press(notes, Qt.Key.Key_Tab, CTRL)  # Who opens with its people and a comma, for one more
    assert bub.editor.text() == "Tom Becker, Priya Shah, "
    type_in_bubble(notes, "Zed Nobody")  # not on the people list: as it was
    assert tile_edit.fields_of(b).who == (("P003", "Tom Becker"), ("P002", "Priya Shah"))
    notes.document().undo()  # each change one step of the page's undo
    assert not tile_edit.fields_of(notes.document().findBlockByNumber(1)).who


def test_stars_in_a_name_open_more_and_each_pick_is_a_pill(notes):
    need_focus(notes)
    b = open_tile(notes)
    bub = notes.bubbles
    QTest.keyClicks(notes, "**")
    assert bub.part == MORE and isinstance(bub.editor, MoreEdit) and b.text() == "Book the crane"
    type_in_bubble(notes, "today")
    for words in ("lead, tom", "label, rigging", "agenda, Rigging plan", "start, 2026-12-08"):
        press(notes, Qt.Key.Key_Tab, CTRL | SHIFT)  # from the name back to ⋯
        assert bub.part == MORE
        type_in_bubble(notes, words)
    f = tile_edit.fields_of(b)
    assert f.today and f.lead == Pick("lead", "Tom Becker", "P003") and Pick("label", "rigging") in f.more
    assert Pick("agenda", "Rigging plan", "T000012") in f.more and Pick("start", "2026-12-08") in f.more
    assert texts(notes) == ["+ Who", "+ Due", "Today", "Lead: Tom Becker", "Label: rigging", "Agenda: Rigging plan",
                            "Start: Tue 8 Dec", "⋯"]
    # Backspace in an empty ⋯ takes its last pick off; a pick's pill offers Remove.
    press(notes, Qt.Key.Key_Tab, CTRL | SHIFT)
    QTest.keyClick(bub.editor, Qt.Key.Key_Backspace)
    assert not tile_edit.fields_of(b).of("start")
    bub.unpick(Pick("today"))
    assert not tile_edit.fields_of(b).today
    # The page's line has them as its operators.
    line = notes.page().split("\n")[1]
    assert line == "- \\*\\*task, Book the crane \\*\\*lead, @Tom Becker. \\*\\*label, rigging. \\*\\*agenda, #T000012."


def test_a_tile_s_fields_are_read_off_its_line_and_its_making_takes_them(notes):
    need_focus(notes)
    fields = Fields((("P003", "Tom Becker"),), "2026-12-11", (Pick("today"),))
    line = notes_page.tile_line(line_words("Book the crane", fields))
    b = open_tile(notes, line)
    assert b.text() == "Book the crane" and tile_edit.fields_of(b) == fields  # the name alone in the box
    assert notes.page().split("\n")[1] == line  # and its line as it was
    assert texts(notes) == ["Tom Becker", "Fri 11 Dec", "Today", "⋯"]
    press(notes, Qt.Key.Key_Down)  # the caret leaves it: made, with its fields
    notes.save_now()
    assert notes.made == [[("Book the crane", None, fields)]]


def test_a_made_tile_s_change_goes_to_its_task_and_it_collapses_once_left(notes):
    need_focus(notes)
    changed = []
    notes.tile_field_changed.connect(lambda task, what, value: changed.append((task, what, value)))
    notes.tile_fields_of = lambda task: Fields(due="2026-12-11") if task == "T000020" else Fields()
    b = open_tile(notes, "[Book the 50 t crane](task:T000020)")
    assert tile_edit.task_of(b) == "T000020" and notes.tile_open(b)
    assert texts(notes) == ["+ Who", "Fri 11 Dec", "⋯"]
    press(notes, Qt.Key.Key_Tab, CTRL)
    type_in_bubble(notes, "Mike")
    press(notes, Qt.Key.Key_Tab, CTRL | SHIFT)
    type_in_bubble(notes, "urgent")
    assert changed == [("T000020", "who", (("P004", "Mike Ortiz"),)), ("T000020", "pick", Pick("urgent"))]
    assert not tile_edit.fields_of(b)  # a made tile keeps none of its own
    press(notes, Qt.Key.Key_Down)
    assert not notes.tile_open(b) and not notes.bubbles.pills()
    assert [kind for _r, kind, _t, _tip in notes.tile_parts(b)] == ["circle"]  # collapsed: its circle and its name


def test_task_details_is_a_key_and_its_words_one_function(notes):
    toggled = []
    notes.details_toggled.connect(toggled.append)
    notes.tile_people_of = lambda task: (["Tom Becker", "Priya Shah"], "2026-12-04", False)
    notes.set_page(notes_page.tile_line(line_words("Book the crane", Fields((("P003", "Tom Becker"),), "2026-12-11")))
                   + "\n[Book the 50 t crane](task:T000020)\n" + notes_page.tile_line("Order spares") + "\nLast line.")
    first, made, bare = (notes.document().findBlockByNumber(n) for n in range(3))
    assert tile_edit.details_text(notes, first) == "Tom · Fri 11 Dec"
    assert tile_edit.details_text(notes, made) == "Tom, Priya · Fri 4 Dec"
    assert tile_edit.details_of(notes, made) == ("Tom, Priya · Fri 4 Dec", True)  # overdue
    assert tile_edit.details_text(notes, bare) == "" and tile_edit.details_text(notes, notes.document().lastBlock()) == ""
    assert not notes.task_details
    notes.setFocus()
    QTest.keyClick(notes, Qt.Key.Key_T, Qt.KeyboardModifier.AltModifier | SHIFT)
    assert notes.task_details and toggled == [True]
    notes.grab()  # drawn without a fault, on and off
    notes.toggle_task_details()
    assert not notes.task_details and toggled == [True, False]
    notes.grab()


# ---- the capture window ----
@pytest.fixture
def capture(qapp, sample_root):
    conn, root, fs = sample_root
    w = CaptureWindow(AppContext(conn, root, fs, SETTINGS, now=lambda: NOW))
    w.show_capture()
    w.activateWindow()
    w.content.setFocus()
    QApplication.processEvents()
    yield w
    w.content.bubbles.close()
    QApplication.processEvents()
    w.hide()
    w.deleteLater()


def test_the_capture_window_s_tile_has_the_bubbles_and_save_makes_its_fields(capture):
    content = capture.content
    capture.set_task(INSTALL)
    assert content.tile_today() == DAY and content.tile_names() is capture.names()
    QTest.keyClicks(content, "Crane day.")
    QTest.keyClick(content, Qt.Key.Key_Return)
    QTest.keyClick(content, Qt.Key.Key_T, CTRL)
    QTest.keyClicks(content, "Book the crane")
    b = content.textCursor().block()
    if not content.hasFocus():
        content.bubbles.go(WHO)  # offscreen without the keyboard: straight to the bubble
    else:
        press(content, Qt.Key.Key_Tab, CTRL)
    if content.bubbles.editor is None:
        pytest.skip("the offscreen platform gave the box no focus")
    type_in_bubble(content, "Tom")
    press(content, Qt.Key.Key_Tab, CTRL)
    press(content, Qt.Key.Key_Tab, CTRL)
    type_in_bubble(content, "fri")
    assert tile_edit.fields_of(b) == Fields((("P003", "Tom Becker"),), "2026-12-11")
    assert content.plain().split("\n")[-1] == "- **task, @[Tom Becker](P003) Book the crane **due, 2026-12-11."
    assert b.text() == "Book the crane"
    capture.read_items()
    row = next(x for x in capture.item_cards.task_rows if x.name == "Book the crane")
    assert (row.who, row.due) == ("Tom Becker", "2026-12-11")
    # A draft brings the tile back with its fields.
    value = content.value()
    content.set_value(*value)
    b = content.document().lastBlock()
    assert b.text() == "Book the crane" and tile_edit.fields_of(b).due == "2026-12-11" and content.value() == value
    capture.save()
    m = Model(capture.ctx.conn)
    t = next(x for x in m.tasks.values() if x.title == "Book the crane")
    assert (t.assignees, t.due) == (["P003"], "2026-12-11")


def test_the_task_section_s_due_on_a_tile_is_its_field(capture):
    content = capture.content
    capture.set_task(INSTALL)
    content.set_value("Crane day.\n" + notes_page.tile_line("Order the seals"), True)
    capture.read_items()
    cards = capture.item_cards
    row = next(x for x in cards.task_rows if x.name == "Order the seals")
    cards._task_edited(row.key, "due", "2026-12-15")
    cards._task_edited(row.key, "today", True)
    b = content.document().lastBlock()
    assert tile_edit.fields_of(b).due == "2026-12-15" and tile_edit.fields_of(b).today and b.text() == "Order the seals"
    capture.read_items()
    row = next(x for x in cards.task_rows if x.name == "Order the seals")
    assert row.due == "2026-12-15" and row.today
    assert capture.item_ov.get(row.key, {}).get("due") is None  # on its line, not the cards' override


def test_a_tile_s_due_and_today_are_in_its_row_only_and_its_other_fields_are_cards(capture):
    """A tile to make's Who, Due and Today show in its row's columns, with no card of their own (decision 1089's reason
    for the card's Due); its other fields keep a small card each, since the narrow list has no column for them. The
    count says only what has a row or a card, and Save still sets each field once."""
    content = capture.content
    capture.set_task(INSTALL)
    cards = capture.item_cards
    plain = Fields((("P003", "Tom Becker"),), "2026-12-11", (Pick("today"),))
    content.set_value("Crane day.\n" + notes_page.tile_line(line_words("Book the crane", plain)), True)
    capture.read_items()
    row = next(x for x in cards.task_rows if x.name == "Book the crane")
    assert (row.who, row.due, row.today) == ("Tom Becker", "2026-12-11", True)
    assert cards.cards == [cards.tasks]  # no Due card, no "Agenda: Today" card
    assert cards.count.text() == "1 task"
    more = Fields(plain.who, plain.due, (Pick("today"), Pick("lead", "Mike Ortiz", "P004"), Pick("label", "Safety")))
    content.set_value("Crane day.\n" + notes_page.tile_line(line_words("Book the crane", more)), True)
    capture.read_items()
    assert [c.tick.text() for c in cards.cards if c is not cards.tasks] == ["Lead", "Labels"]
    assert cards.count.text() == "1 task and 2 fields"
    # A Due typed on a line that isn't a tile keeps its card, as before.
    content.set_value("Crane day.\n@Tom Ring the vendor **due, fri.", False)
    capture.read_items()
    assert [c.tick.text() for c in cards.cards if c is not cards.tasks] == ["Due"]
    content.set_value("Crane day.\n" + notes_page.tile_line(line_words("Book the crane", more)), True)
    capture.save()
    m = Model(capture.ctx.conn)
    t = next(x for x in m.tasks.values() if x.title == "Book the crane")
    assert (t.assignees, t.leads, t.due) == (["P003"], ["P004"], "2026-12-11") and "Safety" in t.labels
    assert [x.target for x in m.agendas_on(t.id)] == [TODAY]  # Today once


def test_the_words_under_the_capture_count_a_tile_s_due_and_today_with_its_task(capture):
    """What Save makes, in the words under the capture: a tile's Due and Today are its task's, so they're not counted
    apart, as the Save makes panel has no card for them."""
    content = capture.content
    capture.set_task(INSTALL)
    plain = Fields((("P003", "Tom Becker"),), "2026-12-11", (Pick("today"),))
    content.set_value("Crane day.\n" + notes_page.tile_line(line_words("Book the crane", plain)), True)
    capture.read_items()
    said = capture._does(Model(capture.ctx.conn), [])
    assert "From its entries it makes 1 task." in said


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
    w.go_task(INSTALL)
    QApplication.processEvents()
    yield w
    notes = w.task_pane.notes
    notes.bubbles.close()
    notes.make_tiles = None
    w.hide()
    QApplication.processEvents()
    capture.deleteLater()


def test_task_details_is_on_the_notes_menu_and_kept_per_page(window):
    w = window
    pane, notes = w.task_pane, w.task_pane.notes
    assert pane.details_action.text() == "Task details\tAlt+Shift+T" and not pane.details_action.isChecked()
    assert not notes.task_details  # off at first
    pane.details_action.trigger()
    assert notes.task_details
    assert json.loads(db.get_state(w.conn, f"page_folds:{INSTALL}") or "{}").get("details") is True
    w.go_task("T000012")
    QApplication.processEvents()
    assert not notes.task_details and not pane.details_action.isChecked()  # another page: its own
    notes.toggle_task_details()  # Alt+Shift+T
    assert pane.details_action.isChecked()
    w.go_task(INSTALL)
    QApplication.processEvents()
    assert notes.task_details and pane.details_action.isChecked()


def test_a_made_tile_s_fields_change_its_task(window):
    w = window
    notes = w.task_pane.notes
    (a,) = notes.make_tiles([("Book the crane", None)])
    assert notes.tile_fields_of(a) == Fields()
    for what, value in (("who", (("P003", "Tom Becker"),)), ("due", "2026-12-11"), ("pick", Pick("lead", "Mike Ortiz", "P004")),
                        ("pick", Pick("urgent")), ("pick", Pick("label", "Safety")), ("pick", Pick("start", "2026-12-08")),
                        ("pick", Pick("today")), ("pick", Pick("agenda", "Priya Shah", "P002")),
                        ("pick", Pick("key date", "2026-12-15 Crane lift"))):
        notes.tile_field_changed.emit(a, what, value)
    m = Model(w.conn)
    t = m.tasks[a]
    assert (t.assignees, t.due, t.leads, t.urgent, t.start) == (["P003"], "2026-12-11", ["P004"], True, "2026-12-08")
    assert "Safety" in t.labels
    assert {x.target for x in m.agendas_on(a)} == {TODAY, "P002"}
    assert [k.description for k in m.key_dates_of(a)] == ["Crane lift"]
    f = notes.tile_fields_of(a)
    assert f.today and f.lead == Pick("lead", "Mike Ortiz", "P004") and Pick("agenda", "Priya Shah", "P002") in f.more
    assert notes.tile_people_of(a) == (["Mike Ortiz", "Tom Becker"], "2026-12-11", False)
    for p in (Pick("today"), Pick("urgent"), Pick("label", "Safety"), Pick("start", "2026-12-08"), Pick("lead", "Mike Ortiz", "P004")):
        notes.tile_field_changed.emit(a, "unpick", p)
    m = Model(w.conn)
    t = m.tasks[a]
    assert (t.leads, t.urgent, t.start) == ([], False, None) and "Safety" not in t.labels
    assert {x.target for x in m.agendas_on(a)} == {"P002"}
    notes.tile_field_changed.emit(a, "unpick", Pick("agenda", "Priya Shah", "P002"))
    assert "take it off its agenda there" in w.said[-1][0]


def test_tasks_shows_a_tile_to_make_s_fields(window):
    from docrepo.ui.page_tasks import page_rows

    w = window
    notes = w.task_pane.notes
    fields = Fields((("P003", "Tom Becker"),), "2026-12-11", (Pick("today"), Pick("lead", "Mike Ortiz", "P004")))
    notes.set_page(notes.page() + "\n" + notes_page.tile_line(line_words("Book the crane", fields)))
    row = next(r for r in page_rows(notes, w.model(), DAY) if r.name == "Book the crane")
    assert (row.who, row.lead, row.due, row.today, row.made) == ("Tom Becker", "Mike Ortiz", "2026-12-11", True, False)


def test_a_pill_click_opens_its_bubble(notes):
    need_focus(notes)
    b = open_tile(notes)
    QApplication.processEvents()
    due = next(p for p in notes.bubbles.pills() if p.part == DUE)
    QTest.mouseClick(notes.viewport(), Qt.MouseButton.LeftButton, pos=due.rect.center().toPoint())
    assert notes.bubbles.part == DUE and isinstance(notes.bubbles.editor, DueEdit)
    assert notes.bubbles.block() == b
    QTest.keyClick(notes.bubbles.editor, Qt.Key.Key_Escape)
    assert notes.bubbles.part == NAME


@pytest.mark.parametrize("how", ["enter", "click"])
def test_a_kind_picked_from_the_list_waits_for_its_value(notes, how):
    """Keys to the open list, as they arrive: the box's own completer slot put "label" back over "label, " (release 5.337)."""
    need_focus(notes)
    open_tile(notes)
    notes.bubbles.go(MORE)
    QTest.qWait(30)
    popup = notes.bubbles.editor.completer().popup()
    assert popup.isVisible()
    rows = [popup.model().index(n, 0).data() for n in range(popup.model().rowCount())]
    n = rows.index("label")
    if how == "enter":
        for _ in range(n + 1):
            QTest.keyClick(popup.windowHandle(), Qt.Key.Key_Down)
        QTest.keyClick(popup.windowHandle(), Qt.Key.Key_Return)
    else:
        QTest.mouseClick(popup.viewport(), Qt.MouseButton.LeftButton, pos=popup.visualRect(popup.model().index(n, 0)).center())
    QTest.qWait(30)
    assert notes.bubbles.part == MORE and notes.bubbles.editor.text() == "label, " and popup.isVisible()
