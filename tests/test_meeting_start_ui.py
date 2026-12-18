"""A regular meeting's notes start from its topics in the capture window, offscreen (release 5.260; the design workspace's
notes-tasks plan, release F, decision 1099): put in while the notes are empty, followed while untouched, never over the
owner's words, one step of Ctrl+Z, and Start from the agenda writing the same lines. ``test_meeting_topics.py`` has what
goes in, without Qt. Over the sample data's regular meeting, Business team meeting (T000010); made up."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from docrepo import capacity, db, meeting_topics, prompts  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.sample import load_sample  # noqa: E402
from docrepo.save import CaptureDraft, save_capture  # noqa: E402
from docrepo import nesting  # noqa: E402
from docrepo.ui import notes_look  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402

NOW = datetime(2026, 10, 8, 14, 10)
SETTINGS = Settings(me="P001")
MEETING = "T000010"
LAST = "# Vendor quotes\nB is faster.\n\n# Safety review\n## Permits\nHot work."


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(qapp, data_root, fs):
    conn = db.connect(fs, data_root)
    load_sample(conn)
    capacity.rebuild_all(conn, NOW.date(), SETTINGS)
    prompts.write_defaults(fs, data_root)
    save_capture(conn, data_root, fs, SETTINGS, CaptureDraft(content=LAST, formatted=True, task=MEETING, meeting=True), datetime(2026, 10, 1, 14, 0))
    ctx = AppContext(conn, data_root, fs, SETTINGS, notify=lambda t, m: None, now=lambda: NOW)
    w = CaptureWindow(ctx)
    w.show_capture()
    yield w
    w.hide()
    w.deleteLater()
    conn.close()


def start(w):
    return meeting_topics.start(w.ctx.model(), MEETING, NOW.date())


def blocks(w) -> list[tuple[int, str]]:
    out, b = [], w.content.document().begin()
    while b.isValid():
        out.append((b.blockFormat().headingLevel(), b.text()))
        b = b.next()
    return out


def test_meeting_notes_on_a_regular_meeting_start_from_its_topics_and_agenda(window):
    w = window
    w.set_task(MEETING)
    assert w.content.value()[0] == ""  # Meeting notes off: nothing
    w.toggle_meeting()
    s = start(w)
    assert w.content.value() == (s.markup, True) and w.topics_start == s.markup
    assert blocks(w)[:5] == [(1, "Vendor quotes"), (0, ""), (1, "Safety review"), (0, ""),
                             (0, "Agenda: Ask whether the December shutdown dates are confirmed.")]
    assert w.content.textCursor().blockNumber() == 1  # on the empty line under the first heading, ready to type
    assert all(w.ref_ids[k] == v for k, v in s.refs.items())  # each # heading names that very task
    assert not any(w._discussed(a) for a in w.ctx.model().open_items_for(MEETING))  # nothing said yet: nothing ticked
    # One step of Ctrl+Z takes it out, and Ctrl+Y puts it back.
    w.content.undo()
    assert w.content.value()[0] == ""
    w.content.redo()
    assert w.content.value()[0] == s.markup


def unspaced(w) -> list[tuple[int, str]]:
    """The lines without the notes' spacing (release 5.282, decision 1312): a heading's, or a line of text's."""
    out, b = [], w.content.document().begin()
    while b.isValid():
        level = nesting.counted(b.blockFormat().headingLevel())
        want = notes_look.heading_format(level, not b.previous().isValid()) if level else notes_look.text_format(w.content.font())
        if not notes_look.same_spacing(b.blockFormat(), want):
            out.append((b.blockNumber(), b.text()))
        b = b.next()
    return out


def test_a_start_from_the_topics_has_the_notes_spacing_and_so_has_a_line_typed_in_it(window):
    w = window
    w.set_task(MEETING)
    w.toggle_meeting()
    assert w.content.document().blockCount() > 5 and unspaced(w) == []
    w.content.insertPlainText("Quote C came in.")  # on the empty line under the first heading
    w.content.textCursor().insertBlock()
    w.content.insertPlainText("Due Friday.")
    assert unspaced(w) == []


def test_start_from_the_agenda_spaces_its_lines_as_one_step_of_ctrl_z(window):
    w = window
    w.set_task(MEETING)
    w.content.set_value("Walkdown done.", True)
    w.start_from_agenda()
    assert w.content.plain().startswith("Walkdown done.\n\nAgenda: ") and unspaced(w) == []
    w.content.undo()
    assert w.content.plain() == "Walkdown done."
    w.content.clear()
    w.start_from_agenda()
    assert unspaced(w) == []


def test_the_untouched_start_follows_the_pick_and_meeting_notes_turned_off(window):
    w = window
    w.set_task(MEETING)
    w.toggle_meeting()
    w.set_task("T000008")  # not a meeting: Meeting notes make a new one, with no start
    assert w.meeting_on and w.content.value()[0] == "" and w.topics_start is None
    w.set_task(MEETING)
    assert w.content.value()[0] == start(w).markup
    w.toggle_meeting()
    assert not w.meeting_on and w.content.value()[0] == "" and w.topics_start is None


def test_never_over_the_owner_s_words(window):
    w = window
    w.set_task(MEETING)
    w.content.setPlainText("Walkdown done.")
    w.toggle_meeting()
    assert w.content.plain() == "Walkdown done." and w.topics_start is None
    w.toggle_meeting()
    w.content.clear()
    w.toggle_meeting()
    w.content.insertPlainText("Quote C came in.")  # typed under the first heading
    typed = w.content.value()[0]
    assert typed.startswith("# Vendor quotes\nQuote C came in.\n# Safety review")
    w.set_task("T000008")
    assert w.content.value()[0] == typed
    w.set_task(MEETING)
    w.toggle_meeting()
    assert w.content.value()[0] == typed


def test_start_from_the_agenda_writes_the_same_lines(window):
    w = window
    w.set_task(MEETING)
    w.toggle_meeting()
    w.start_from_agenda()
    assert w.error.text() == "Every open item is in the notes already."
    w.content.clear()
    w.start_from_agenda()
    assert w.content.plain() == "\n\n".join(start(w).agenda) + "\n"


def test_a_topic_dropped_is_gone_from_the_next_time_s_start(window):
    w = window
    w.set_task(MEETING)
    w.toggle_meeting()
    w.content.set_value("# Vendor quotes\nQuote C is in.\n\n# Staffing\nTwo short.", True)  # Safety review taken out
    w.save()
    m = Model(w.ctx.conn)
    assert meeting_topics.last_topics(m, MEETING, NOW.date())[1] == ["Vendor quotes", "Staffing"]
    w.show_capture()
    w.set_task(MEETING)
    w.toggle_meeting()
    assert [x for x in blocks(w) if x[0]] == [(1, "Vendor quotes"), (1, "Staffing")]
