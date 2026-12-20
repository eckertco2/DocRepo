"""Release 5.201 in the editor and the browse window, offscreen (the design workspace's notes history plan, decisions 890 to
896): a page drawn with only the notes, the page saved as it was read, lines moved with what's hidden under them, Notes ⋯ →
Show what DocRepo added, and All notes By topic first. Since release 5.266 (the notes tasks plan's release K, step 3,
amending 891) a file saved to the task isn't drawn, and the paperclip is gone: only a file placed among a capture's words,
a file dropped on the page and a picture are. ``test_quiet_notes.py`` has the rest, without Qt. Made up."""
from __future__ import annotations

import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent, QTextCursor  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from docrepo import db, notes_page, quiet_notes  # noqa: E402
from docrepo.notes_page import Line  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.notes_edit import LEFT, NotesEdit  # noqa: E402
from notes_example import SETTINGS  # noqa: E402
from quiet_example import FILES_WORDS, NOTE_UPDATE_WORDS, UPDATE_WORDS, make  # noqa: E402

NOW = datetime(2026, 11, 17, 9, 0)
ALT_SHIFT = Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.ShiftModifier
#: Every kind of line DocRepo adds, and the owner's: a day heading, captions, two file lines (one with a description DocRepo
#: made up), a picture with its description, an update and nothing else, a note that's an update too, a task line, a set
#: line, a change line and a pointer line.
PAGE = "\n".join([
    "# Mon 2 Nov 2026",
    "[Mon 2 Nov 2026 · 8:00 am · Note](capture:C000101)",
    "Seals look worn on the east pump.",
    "[File: Pump spec.pdf, the vendor's datasheet](document:D000201)",
    "[File: Seal kit.pdf, Pump trial – Attached document – Seal kit.pdf](document:D000202)",
    "- ![Picture 2026-11-02 0800.png](document:D000203)",
    "  - The worn seal",
    "[Mon 2 Nov 2026 · 9:00 am · Update: Work started.](capture:C000102)",
    "Crane booked for the 9th.",
    "[Mon 2 Nov 2026 · 9:30 am · Update](capture:C000103)",
    "Tyler confirmed vendor B's slot.",
    "[Rigging plan](task:T000010)",
    "[Set from Pump trial's notes](set:T000010) · Due Fri 23 Oct",
    "- [Seals look worn](change:T000010) · Rigging",
    "[Fill media order · 2 lines moved there](moved:T000023/M20261113091500)",
])


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def quiet_page(body: str = PAGE) -> NotesEdit:
    notes = NotesEdit()
    notes.resize(700, 400)
    notes.show_added = False
    notes.added_of = lambda capture_id: [[Line("text", "Crane booked for the 9th.")]] if capture_id == "C000102" else []
    notes.set_page(body)
    return notes


def shown(notes: NotesEdit) -> list[str]:
    return [b.text() for b in notes.blocks() if b.isVisible()]


def block(notes: NotesEdit, text: str):
    return next(b for b in notes.blocks() if b.text() == text)


def test_the_quiet_page_draws_only_the_notes(qapp):
    notes = quiet_page()
    assert shown(notes) == ["Mon 2 Nov 2026", "Seals look worn on the east pump.", "￼", "The worn seal", "Tyler confirmed vendor B's slot.",
                            "Rigging plan", "Seals look worn", "↪ Fill media order · 2 lines moved there"]
    assert notes.day_line(block(notes, "Mon 2 Nov 2026"))  # its day as a day line (release 5.260, decision 1096, amending 892)
    assert [x[0] for x in notes.outline(every=True)] and notes.outline() == []  # Jump to and the outline: no days (892)
    carrier = block(notes, "Seals look worn on the east pump.")
    assert notes.mark_of(carrier) is None  # no caption's mark
    # Its files saved to the task aren't drawn, with no paperclip (release 5.266, amending 891): nothing in the gutter.
    assert not hasattr(notes, "_clips") and not hasattr(notes, "clip_at")
    notes.show()
    QApplication.processEvents()
    at = QPoint(LEFT // 2, notes._row(carrier).center().y())
    notes.mouseMoveEvent(QMouseEvent(QEvent.Type.MouseMove, QPointF(at), QPointF(notes.viewport().mapToGlobal(at)),
                                      Qt.MouseButton.NoButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))
    assert notes.viewport().toolTip() == ""
    notes.hide()


def test_a_file_placed_among_a_capture_s_words_is_drawn(qapp):
    """Release 5.266: a file line whose capture placed it among words of its own (release 5.255) is drawn; the page's other
    file lines aren't, and its picture is, as before."""
    notes = NotesEdit()
    notes.resize(700, 400)
    notes.show_added = False
    notes.placed_of = lambda document_id: document_id == "D000201"
    notes.set_page(PAGE)
    words = shown(notes)
    assert "File: Pump spec.pdf, the vendor's datasheet" in words and not any("Seal kit.pdf" in x for x in words)
    assert "￼" in words and "The worn seal" in words
    assert notes.page() == PAGE


def test_the_quiet_page_saves_what_it_read(qapp):
    notes = quiet_page()
    saved = []
    notes.changed.connect(saved.append)
    assert notes.page() == PAGE  # byte for byte (890)
    notes.save_now()
    assert saved == [] and notes.page_all() == PAGE
    c = QTextCursor(block(notes, "Tyler confirmed vendor B's slot."))
    c.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    notes.setTextCursor(c)
    QTest.keyClicks(notes, " Due in March.")
    notes.save_now()
    assert saved == [PAGE.replace("vendor B's slot.", "vendor B's slot. Due in March.")]  # only the typed words changed


def test_the_switch_on_draws_everything_as_before(qapp):
    notes = quiet_page()
    notes.set_show_added(True)
    assert notes.page() == PAGE
    words = shown(notes)
    assert "Mon 2 Nov 2026" in words and "File: Pump spec.pdf, the vendor's datasheet" in words and "Crane booked for the 9th." in words
    assert "Seals look worn · Rigging" in words and "Set from Pump trial's notes · Due Fri 23 Oct" in words
    assert notes.mark_of(block(notes, "Seals look worn on the east pump.")) is not None  # the caption's mark
    assert [x[0].text() for x in notes.outline()] == ["Mon 2 Nov 2026"]
    notes.set_show_added(False)
    assert notes.page() == PAGE and notes.day_line(block(notes, "Mon 2 Nov 2026"))  # a day line again (release 5.260)


def test_moving_a_block_s_lines_carries_its_hidden_lines(qapp):
    notes = quiet_page()
    notes.setTextCursor(QTextCursor(block(notes, "Seals look worn on the east pump.")))
    notes.move_lines(1)  # past the picture and its description, the next line that shows
    lines = notes.page().split("\n")
    assert lines[:8] == ["# Mon 2 Nov 2026", "- ![Picture 2026-11-02 0800.png](document:D000203)", "  - The worn seal",
                         "[Mon 2 Nov 2026 · 8:00 am · Note](capture:C000101)", "Seals look worn on the east pump.",
                         "[File: Pump spec.pdf, the vendor's datasheet](document:D000201)",
                         "[File: Seal kit.pdf, Pump trial – Attached document – Seal kit.pdf](document:D000202)",
                         "[Mon 2 Nov 2026 · 9:00 am · Update: Work started.](capture:C000102)"]
    assert notes.textCursor().block().text() == "Seals look worn on the east pump."
    notes.move_lines(-1)  # up past the line above, the picture's description, with its caption and files still with it
    lines = notes.page().split("\n")
    i = lines.index("Seals look worn on the east pump.")
    assert lines[i - 1].endswith("(capture:C000101)") and lines[i + 1].endswith("(document:D000201)") and lines[i + 2].endswith("(document:D000202)")
    notes.set_page(PAGE)
    notes.setTextCursor(QTextCursor(block(notes, "Seals look worn on the east pump.")))
    notes.move_lines(-1)  # up past its day line (release 5.260: it shows), its caption and files still with it
    lines = notes.page().split("\n")
    assert lines[:5] == PAGE.split("\n")[1:5] + ["# Mon 2 Nov 2026"]
    assert notes.textCursor().block().text() == "Seals look worn on the east pump."


def test_keys_and_going_to_a_capture_on_the_quiet_page(qapp):
    notes = quiet_page()
    said = []
    notes.message.connect(said.append)
    notes.setTextCursor(QTextCursor(block(notes, "Tyler confirmed vendor B's slot.")))
    QTest.keyClick(notes, Qt.Key.Key_Backspace)  # its caption, hidden, is above it: nothing is joined
    assert notes.page() == PAGE and "doesn't show" in said[-1]
    assert notes.go_to("C000101") and notes.textCursor().block().text() == "Seals look worn on the east pump."
    assert notes.go_to("C000102") and notes.textCursor().block().isVisible()  # an update the page doesn't show: a line near it
    assert notes.go_to("", ["D000202"]) and notes.textCursor().block().text() == "￼"  # the line under it that shows (5.266)
    assert notes.go_to_key("M20261113091500", "moved") and notes.textCursor().block().text().startswith("↪")


def test_a_file_dropped_on_the_page_is_drawn_and_stays_drawn(qapp):
    """A file dropped on the page (an attachment line, release 5.27) is its line, with its description under it, when it's
    put there and once the page is shown again (release 5.266: until then it went behind a paperclip)."""
    notes = quiet_page()
    c = QTextCursor(block(notes, "Tyler confirmed vendor B's slot."))
    c.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    notes.setTextCursor(c)
    notes.insert_item("attachment", "File: Pump curve.pdf", "D000204")
    notes.refold()
    assert "File: Pump curve.pdf" in shown(notes)  # its description is typed under it
    notes.set_page(notes.page())
    assert "File: Pump curve.pdf" in shown(notes)


# ---- in the browse window ----
@pytest.fixture
def setup(qapp, sample_root):
    conn, root, fs = sample_root
    q = make(conn, root, fs)
    ctx = AppContext(conn, root, fs, SETTINGS, now=lambda: NOW)
    capture = CaptureWindow(ctx)
    w = BrowseWindow(ctx, capture)
    w.said = []
    w.say = lambda text, error=False: w.said.append((text, error))
    w.show_browse()
    w.resize(1440, 900)
    yield w, q
    capture.deleteLater()


def test_a_task_page_is_quiet_until_the_switch_is_on(setup):
    w, q = setup
    w.go_task(q.ex.project)
    QApplication.processEvents()
    pane, before = w.task_pane, notes_page.get(w.conn, q.ex.project)
    words = shown(pane.notes)
    assert UPDATE_WORDS not in words and NOTE_UPDATE_WORDS in words and FILES_WORDS in words
    assert words[0] == "Thu 12 Nov 2026" and pane.notes.day_line(block(pane.notes, "Thu 12 Nov 2026"))  # a day line (release 5.260)
    assert not pane.added_action.isChecked() and not pane.old_days_action.isVisible()
    assert not any("Fan deck GA" in x or "Panel detail" in x for x in words)  # its files aren't drawn (release 5.266)
    assert "￼" in words  # the picture is
    pane.added_action.trigger()
    QApplication.processEvents()
    assert db.get_state(w.conn, quiet_notes.SETTING) == "1" and pane.old_days_action.isVisible()
    words = shown(pane.notes)
    assert UPDATE_WORDS in words and "Thu 12 Nov 2026" in words and "File: Fan deck GA, the general arrangement" in words
    pane.added_action.trigger()
    QApplication.processEvents()
    assert db.get_state(w.conn, quiet_notes.SETTING) == "0" and UPDATE_WORDS not in shown(pane.notes)
    assert notes_page.get(w.conn, q.ex.project) == before  # display only (890)


def test_all_notes_opens_by_topic_and_a_kept_by_day_stays(setup):
    w, q = setup
    w.go_task(q.ex.project)
    QApplication.processEvents()
    pane = w.task_pane
    pane.mode_buttons["all"].click()
    QApplication.processEvents()
    assert pane.group_buttons["topic"].isChecked() and w.state.notes_group == "topic"
    text = pane.all_view.toPlainText()
    assert UPDATE_WORDS not in text and NOTE_UPDATE_WORDS in text and " runs" not in text
    folds = json.loads(db.get_state(w.conn, f"page_folds:{q.ex.project}") or "{}")
    assert "notes_group" not in folds  # By topic is no kept choice
    folds["notes_group"] = "day"
    db.set_state(w.conn, f"page_folds:{q.ex.project}", json.dumps(folds))
    w.go_task(q.ex.survey)
    w.go_task(q.ex.project)
    QApplication.processEvents()
    assert pane.all_mode and pane.group_buttons["day"].isChecked() and "Thu 12 Nov 2026" in pane.all_view.toPlainText()


def test_all_notes_draws_no_files_saved_to_the_task(setup):
    """Release 5.266: All notes has no paperclip and no file lines while it's quiet (the paperclip's menu is gone), and draws
    them as before with Show what DocRepo added on."""
    w, q = setup
    w.go_task(q.ex.project)
    QApplication.processEvents()
    pane = w.task_pane
    pane.mode_buttons["all"].click()
    pane.group_buttons["day"].click()
    QApplication.processEvents()
    html, text = pane.all_view.toHtml(), pane.all_view.toPlainText()
    assert 'href="files:' not in html and "the general arrangement" not in text and FILES_WORDS in text
    assert not hasattr(w, "files_menu")
    pane.added_action.trigger()
    QApplication.processEvents()
    assert "the general arrangement" in pane.all_view.toPlainText()  # the owner's words name it over its title (release 5.270)
    pane.added_action.trigger()


def test_the_page_keeps_no_model_of_its_own_and_its_switches_keep_the_shared_one(setup):
    """Release 5.309 (decision 1492): the task page's History reader and the quiet page's blocks ask for the Model when
    they're used, holding none of their own (the blocks worked out kept with that Model); Show what DocRepo added and the
    outline switch are app_state only, kept without reading every table again."""
    from docrepo.model import Model
    from docrepo.pages import Pages

    w, q = setup
    w.go_task(q.ex.project)
    QApplication.processEvents()
    pane = w.task_pane

    def held(fn) -> list:
        return [c.cell_contents for c in (fn.__closure__ or ()) if isinstance(c.cell_contents, (Model, Pages))]

    assert held(pane.header.work_log) == [] and held(pane.notes.added_of) == []
    shared = w.ctx.model()
    blocks = pane.notes.added_of("C999999")
    assert list(blocks) == [] and "ui.notes_pages.added " + w.today().isoformat() in shared.__dict__["_memo"]
    pane.added_action.trigger()
    QApplication.processEvents()
    assert db.get_state(w.conn, quiet_notes.SETTING) == "1" and w.ctx.model() is shared
    pane.added_action.trigger()
    QApplication.processEvents()
    pane.outline_on = not pane.outline_on
    w._notes_menu("outline", pane)
    assert db.get_state(w.conn, "notes_outline") == ("1" if pane.outline_on else "0") and w.ctx.model() is shared
