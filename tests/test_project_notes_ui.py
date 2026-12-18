"""Release 5.202 in the browse window, offscreen (the design workspace's notes history plan, decisions 897 to 900): the
workspace opens on its project's notes, read only, this task's own lines under a soft edge; a double-click on one writes
there in place, Alt+Left back; the switch Project · All notes · This page, kept per task apart from the task page's.
Since release 5.269 (the design workspace's notes-tasks-plan.md, release M: CW9 to CW11, decisions 1308 to 1310) one click
on its own lines writes there, the caret at the word clicked and the line kept at its height; the write line and Enter
write at the end of its page. ``test_project_notes.py`` has the rest, without Qt. Over the workspace's made-up work
(``workspace_example``)."""
from __future__ import annotations

import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, QPoint, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent, QTextCursor  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from docrepo import colours, db, edits, tasks, topics  # noqa: E402
from docrepo import workspace as ws  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.save import CaptureDraft, NewTaskFields, add_quick_task, save_capture  # noqa: E402
from docrepo.ui import tokens  # noqa: E402
from docrepo.ui import workspace as workspace_ui  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.task_pane import LineClick  # noqa: E402
from workspace_example import AT, make  # noqa: E402

SETTINGS = Settings(me="P001")


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def setup(qapp, sample_root):
    conn, root, fs = sample_root
    work = make(conn, root, fs)
    edits.add_to_today(conn, root, fs, work.crane, "", AT)
    ctx = AppContext(conn, root, fs, SETTINGS, now=lambda: AT)
    capture = CaptureWindow(ctx)
    w = BrowseWindow(ctx, capture)
    w.confirm = lambda title, text: True
    w.show_browse()
    w.resize(1500, 900)
    w.set_view("today")
    yield w, work
    for win in list(w.work_windows.values()):
        win.close()  # its notes saved
    capture.deleteLater()
    w.deleteLater()


def settle() -> None:
    for _ in range(5):
        QApplication.processEvents()


def opened(browse, task_id: str):
    workspace_ui.open_workspace(browse, task_id)
    settle()
    return workspace_ui.opened(browse)


def folds(browse, task_id: str) -> dict:
    return json.loads(db.get_state(browse.conn, f"page_folds:{task_id}") or "{}")


def switch(w) -> list[str]:
    """The switch's buttons that show, in their order, and the one that's on."""
    pane = w.pane
    lay = pane.mode_strip.layout()
    shown = [lay.itemAt(i).widget() for i in range(lay.count())]
    return [b.text() + (" *" if b.isChecked() else "") for b in shown if b.isVisibleTo(w)]


def double_click(view, words: str) -> None:
    """A double-click on the line of All notes that says ``words``."""
    doc = view.document()
    b = doc.begin()
    while b.isValid() and words not in b.text():
        b = b.next()
    assert b.isValid(), words
    p = doc.documentLayout().blockBoundingRect(b).center().toPoint()
    p.setY(p.y() - view.verticalScrollBar().value())
    QTest.mouseDClick(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p)
    settle()


# ---- the project's notes first (decisions 897 and 898) ----
def test_a_subtasks_workspace_opens_on_its_projects_notes_its_own_marked(setup):
    browse, work = setup
    w = opened(browse, work.crane)
    pane = w.pane
    assert w.notes_shown(browse.model()) == ("project", work.project)
    assert pane.all_mode and pane.notes_row.isHidden()  # read only: no editor
    assert switch(w) == ["Project *", "All notes", "This page"]
    assert pane.group_buttons["topic"].isChecked() and not pane.group_box.isHidden()  # the project's kept grouping, By topic
    assert pane.of_label.text() == "of Cooling tower 2 rebuild"
    text = pane.all_view.toPlainText()
    assert "Attendees: Priya, Tom, Mike." in text and "drawings found; survey booked for 17 Nov" in text  # the project's, the survey's
    assert "Crane vendor's booking page" in text and "Use the 90 t crane" in text  # its own
    assert colours.LIGHT["own_edge"] in pane.all_view.toHtml()  # its own lines' soft edge
    assert "Gathered from" in w.window().status.text()  # the work window's own line (5.227)


def test_a_quick_tasks_workspace_opens_on_itself_not_on_quick_tasks(setup):
    browse, work = setup
    conn, root, fs = browse.conn, browse.ctx.data_root, browse.ctx.fs
    quick = add_quick_task(conn, root, fs, SETTINGS, "Order the spare gaskets", AT).created_task
    browse.refresh()
    w = opened(browse, quick)
    # Its own project with nothing under it: This page alone, typed in at once, the switch hidden (decision 897 as the
    # planning session read it, 2026-11-30).
    assert w.notes_shown(browse.model()) == ("page", quick)
    assert w.pane.mode_strip.isHidden() and w.pane.of_label.text() == ""
    assert "Quick tasks" not in w.pane.all_view.toPlainText()


def test_a_top_level_tasks_project_is_its_own_all_notes(setup):
    browse, work = setup
    w = opened(browse, work.project)
    assert w.notes_shown(browse.model()) == ("project", work.project)
    assert switch(w) == ["Project *", "This page"]  # All notes would be the same page
    assert w.pane.of_label.text() == "" and "Crane vendor's booking page" in w.pane.all_view.toPlainText()


def test_the_outline_is_what_the_projects_notes_give_it(setup):
    browse, work = setup
    w = opened(browse, work.crane)
    words = [e[3] for e in w.pane.all_outline.entries()]
    assert words[0] == "Cooling tower 2 rebuild" and words.count("Cooling tower 2 rebuild") == 1  # its band, once
    assert "Booking" in words and "Crane for the fan lift" in words and words[-1] == "Dates"
    n = words.index("Dates")
    w.pane._all_picked(n)
    settle()
    assert w.notes_shown(browse.model())[0] == "project"  # Dates is a place, not a page


# ---- the acting task's own lines, written in place (decision 899) ----
def test_a_double_click_on_its_own_lines_writes_there_and_alt_left_comes_back(setup):
    browse, work = setup
    w = opened(browse, work.crane)
    double_click(w.pane.all_view, "Crane vendor's booking page")
    pane = w.pane
    assert workspace_ui.opened(browse) is not None and not pane.all_mode and pane.task_id == work.crane
    assert pane.notes.textCursor().block().text().startswith("Crane vendor's booking page")  # the line double-clicked
    assert "to write in here" in pane.banner.text() and "Back to the project&#x27;s notes" in pane.banner.text()
    assert switch(w) == ["Project", "All notes", "This page *"]
    assert db.get_state(browse.conn, ws.NOTES_KEY + work.crane) is None  # only for the while: nothing kept
    QApplication.sendEvent(w, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Left, Qt.KeyboardModifier.AltModifier))
    w.back()
    settle()
    assert pane.all_mode and switch(w)[0] == "Project *" and w.came_from_notes is None
    assert "Back to the project's notes" in w.window().status.text()  # its own line (release 5.227)


def test_a_double_click_in_a_captures_block_lands_on_that_block(setup):
    browse, work = setup
    w = opened(browse, work.crane)
    double_click(w.pane.all_view, "Use the 90 t crane")
    assert not w.pane.all_mode and w.pane.notes.textCursor().block().text().startswith("Use the 90 t crane")


def test_the_pencil_on_its_own_band_writes_there_too(setup):
    browse, work = setup
    w = opened(browse, work.crane)
    w.on_link(f"notesgo:{work.crane}:")
    assert workspace_ui.opened(browse) is not None and not w.pane.all_mode and w.came_from_notes[0] == "project"
    w.back()
    assert w.pane.all_mode


def test_another_tasks_lines_keep_edit_there(setup):
    browse, work = setup
    w = opened(browse, work.crane)
    double_click(w.pane.all_view, "Fan deck is worse")
    assert browse.sel == ("task", work.kickoff)  # its page in the browse window, which comes forward (release 5.227)
    assert browse.status.text().endswith("The work window of Crane for the fan lift is still open.")
    assert workspace_ui.opened(browse) is w and w.here == work.crane and w.notes_shown(browse.model())[0] == "project"


def test_all_notes_marks_its_own_too_and_by_day_its_follow_ups(setup):
    browse, work = setup
    w = opened(browse, work.crane)
    w.pane.mode_buttons["all"].click()
    settle()
    assert w.notes_shown(browse.model()) == ("all", work.crane) and colours.LIGHT["own_edge"] in w.pane.all_view.toHtml()
    w.pane.mode_buttons["project"].click()
    w.pane.group_buttons["day"].click()
    settle()
    assert folds(browse, work.project)["notes_group"] == "day" and "notes_group" not in folds(browse, work.crane)  # the project's
    w.state.notes_weeks = 0
    w.render()
    double_click(w.pane.all_view, "Use the 90 t crane")  # By day, a follow-up opened into its meeting's notes
    assert workspace_ui.opened(browse) is not None and not w.pane.all_mode and w.pane.task_id == work.crane


# ---- the switch and what's kept (decision 900) ----
def test_this_page_chosen_is_kept_for_that_task_and_the_task_pages_switch_is_apart(setup):
    browse, work = setup
    w = opened(browse, work.crane)
    w.pane.mode_buttons["page"].click()
    settle()
    assert not w.pane.all_mode and w.pane.task_id == work.crane and db.get_state(browse.conn, ws.NOTES_KEY + work.crane) == "page"
    assert "all_notes" not in folds(browse, work.crane)  # the task page's This page · All notes is its own
    w.window().close()
    settle()
    w = opened(browse, work.crane)
    assert not w.pane.all_mode and switch(w) == ["Project", "All notes", "This page *"]
    w = opened(browse, work.rig)
    assert w.pane.all_mode and switch(w)[0] == "Project *"  # another task: the project's notes
    w.window().close()
    settle()
    browse.go_task(work.rig)
    settle()
    browse._set_notes_mode("all")  # the task page's All notes for Rig: the workspace's switch is apart
    w = opened(browse, work.rig)
    assert w.notes_shown(browse.model()) == ("project", work.project)
    w.window().close()
    settle()
    browse.go_task(work.crane)
    settle()
    assert not browse.task_pane.all_mode  # the crane's task page: This page, as it was


def test_the_edge_is_lane_cs_rule_in_both_themes(qapp):
    assert ".ownedge" in tokens.css()
    lane = tokens._CSS.template.split("/* ---- lane C (the pages) ---- */")[1].split("/* ---- end lane C ---- */")[0]
    assert ".ownedge { background-color: $own_edge; }" in lane
    assert set(colours.THEMES) == {"light", "dark"} and all("own_edge" in t for t in colours.THEMES.values())


# ---- one click writes (release 5.269, release M: CW9 to CW11, decisions 1308 to 1310) ----
def line_of(view, words: str):
    """The block of All notes (or a page) whose line says ``words``."""
    b = view.document().begin()
    while b.isValid() and words not in b.text():
        b = b.next()
    assert b.isValid(), words
    return b


def spot(view, words: str, at: str = "", step: int = 2) -> QPoint:
    """A point on the viewport inside the line saying ``words``: ``step`` characters into the first ``at`` on it (its
    middle with no ``at``)."""
    b = line_of(view, words)
    i = (b.text().index(at) + step) if at else len(b.text()) // 2
    c = QTextCursor(b)
    c.setPosition(b.position() + i)
    r = view.cursorRect(c)
    return QPoint(r.x() + 2, r.center().y())


def click(view, p: QPoint, mods=Qt.KeyboardModifier.NoModifier) -> None:
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, mods, p)
    settle()


def caret(w) -> tuple[str, int]:
    c = w.pane.notes.textCursor()
    return c.block().text(), c.positionInBlock()


def screen_y(view, p: QPoint) -> int:
    return view.viewport().mapToGlobal(p).y()


def caret_y(w) -> int:
    notes = w.pane.notes
    return notes.viewport().mapToGlobal(notes.cursorRect().center()).y()


def test_a_click_on_its_own_lines_writes_there_the_caret_at_the_word_clicked(setup):
    browse, work = setup
    w = opened(browse, work.crane)
    view = w.pane.all_view
    assert view.writes_for == work.crane
    line = "Crane vendor's booking page: https://crane.example.com/booking"
    click(view, spot(view, "Crane vendor's booking page", "booking"))  # the first "booking", not the link's
    assert workspace_ui.opened(browse) is w and not w.pane.all_mode and w.pane.task_id == work.crane
    text, at = caret(w)
    assert text.startswith("Crane vendor's booking page") and at == line.index("booking") + 2  # the word on the line twice
    assert not w.pane.notes.textCursor().hasSelection() and w.pane.notes.hasFocus()
    assert "to write in here" in w.pane.banner.text() and w.came_from_notes[0] == "project"
    assert db.get_state(browse.conn, ws.NOTES_KEY + work.crane) is None  # only for the while


def test_the_clicked_line_keeps_its_height_and_alt_left_comes_back_to_the_same_scroll(setup):
    browse, work = setup
    conn, root, fs = browse.conn, browse.ctx.data_root, browse.ctx.fs
    page = browse.model().pages[work.crane]
    steps = "\n".join(f"Lift plan step {n}: check the slings and shackles" for n in range(1, 41))
    edits.save_page(conn, root, fs, work.crane, steps + "\n" + page, AT)  # a long page, so there's room to scroll it
    browse.refresh()
    w = opened(browse, work.crane)
    w.window().resize(1280, 700)
    settle()
    view, bar = w.pane.all_view, w.pane.verticalScrollBar()
    w.pane.scroll_to_anchor(topics.band_anchor(work.crane))
    settle()
    # The lowest step on the screen (the 30th until release 5.282's taller lines), the page scrolled to reach it.
    def on_screen(n: int) -> bool:
        return 0 < view.viewport().mapTo(w.pane.viewport(), spot(view, f"Lift plan step {n}:", "shackles")).y() < \
            w.pane.viewport().height() - 10
    n = max(n for n in range(1, 41) if on_screen(n))
    p = spot(view, f"Lift plan step {n}:", "shackles")
    y, scroll = screen_y(view, p), bar.value()
    assert n > 5 and scroll > 0
    click(view, p)
    assert not w.pane.all_mode
    text, at = caret(w)
    assert text.startswith(f"Lift plan step {n}:") and at == text.index("shackles") + 2
    assert abs(caret_y(w) - y) <= 3  # where it was clicked
    QApplication.sendEvent(w, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Left, Qt.KeyboardModifier.AltModifier))
    w.back()
    settle()
    assert w.pane.all_mode and bar.value() == scroll


def test_a_drag_selects_and_doesnt_write(setup):
    browse, work = setup
    w = opened(browse, work.crane)
    view = w.pane.all_view
    a, b = spot(view, "Crane vendor's booking page", "Crane", 0), spot(view, "Crane vendor's booking page", "page", 2)
    QTest.mousePress(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, a)
    for x in range(a.x() + 6, b.x() + 1, 6):
        QTest.mouseMove(view.viewport(), QPoint(x, a.y()), 5)
    QTest.mouseRelease(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, b, 5)
    settle()
    assert w.pane.all_mode and view.textCursor().selectedText().startswith("Crane vendor")


FORM = "https://crane.example.com/form"


def with_a_link(browse, work) -> None:
    """A line on the crane's page with a link on its words (release 5.257)."""
    conn, root, fs = browse.conn, browse.ctx.data_root, browse.ctx.fs
    page = browse.model().pages[work.crane]
    edits.save_page(conn, root, fs, work.crane, page + f'\nThe <a href="{FORM}">booking form</a> is filled in', AT)
    browse.refresh()


def test_a_click_on_a_link_in_its_own_lines_follows_it_and_ctrl_click_doesnt_write(setup):
    browse, work = setup
    with_a_link(browse, work)
    w = opened(browse, work.crane)
    view = w.pane.all_view
    followed: list[str] = []
    w.on_link = followed.append  # the link's address, as All notes' click gives it (the browser isn't started)
    href = view.anchorAt(spot(view, "booking form is filled", "form", 1))
    assert href.startswith("openurl:")
    click(view, spot(view, "booking form is filled", "form", 1))
    assert followed == [href] and w.pane.all_mode
    click(view, spot(view, "Crane vendor's booking page", "booking"), Qt.KeyboardModifier.ControlModifier)
    click(view, spot(view, "Crane vendor's booking page", "booking"), Qt.KeyboardModifier.ShiftModifier)
    assert w.pane.all_mode and followed == [href]


def test_a_click_on_another_tasks_line_doesnt_write_and_its_double_click_still_edits_there(setup):
    browse, work = setup
    w = opened(browse, work.crane)
    view = w.pane.all_view
    before = browse.sel
    click(view, spot(view, "Fan deck is worse"))
    assert w.pane.all_mode and browse.sel == before and w.came_from_notes is None
    double_click(view, "Fan deck is worse")
    assert browse.sel == ("task", work.kickoff) and w.pane.all_mode


def test_a_double_click_on_its_own_lines_does_what_the_click_does(setup):
    browse, work = setup
    w = opened(browse, work.crane)
    view = w.pane.all_view
    QTest.mouseDClick(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                      spot(view, "Crane vendor's booking page", "vendor's"))
    settle()
    text, at = caret(w)
    assert not w.pane.all_mode and at == text.index("vendor's") + 2


def test_the_rest_of_a_double_click_whose_click_wrote_picks_no_word(setup):
    browse, work = setup
    w = opened(browse, work.crane)
    view = w.pane.all_view
    p = spot(view, "Crane vendor's booking page", "booking")
    point = view.viewport().mapToGlobal(p)
    click(view, p)
    notes = w.pane.notes
    here, sel = caret(w), browse.sel
    QTest.mouseDClick(notes.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, notes.viewport().mapFromGlobal(point))
    settle()
    assert not notes.textCursor().hasSelection() and caret(w) == here  # without it, the page would pick "booking"
    QTest.mouseDClick(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p)  # All notes, hidden: nothing
    settle()
    assert browse.sel == sel and not w.pane.all_mode and caret(w) == here


def test_the_pointer_is_the_text_cursor_over_its_own_lines_and_the_arrow_elsewhere(setup):
    browse, work = setup
    with_a_link(browse, work)
    w = opened(browse, work.crane)
    view = w.pane.all_view
    port = view.viewport()

    def shape(p: QPoint):
        QTest.mouseMove(port, p)
        settle()
        return port.cursor().shape()

    assert shape(spot(view, "Crane vendor's booking page", "vendor's")) == Qt.CursorShape.IBeamCursor
    assert shape(spot(view, "Fan deck is worse")) == Qt.CursorShape.ArrowCursor
    assert shape(spot(view, "Crane vendor's booking page", "vendor's")) == Qt.CursorShape.IBeamCursor
    assert shape(spot(view, "booking form is filled", "form", 1)) == Qt.CursorShape.PointingHandCursor


def write_words(w) -> str:
    return f"Write in {browse_title(w)}'s notes"


def browse_title(w) -> str:
    return w.browse.model().task(w.acting).title


def test_the_write_line_ends_its_band_by_topic_and_by_meeting_and_ends_all_notes_by_day(setup):
    browse, work = setup
    w = opened(browse, work.crane)
    words = write_words(w)
    assert words == "Write in Crane for the fan lift's notes"
    for group in ("topic", "meeting"):
        w.pane.group_buttons[group].click()
        settle()
        text = w.pane.all_view.toPlainText()
        assert text.count(words) == 1
        # After its own lines, before the next band (Rig the east cell first, under it).
        assert text.index("Crane vendor's booking page") < text.index(words) < text.index("Crane for the fan lift ›"), group
    w.pane.group_buttons["day"].click()
    settle()
    assert w.pane.all_view.toPlainText().rstrip().endswith(words)  # By day, the newest last
    w.pane.group_buttons["topic"].click()
    w.state.notes_folded = {work.crane}  # its band folded: its lines aren't in view
    w.render()
    assert w.pane.all_view.toPlainText().rstrip().endswith(words)


def test_the_write_line_and_enter_write_at_the_end_of_its_page(setup):
    browse, work = setup
    w = opened(browse, work.crane)
    view = w.pane.all_view
    click(view, spot(view, words := write_words(w), "Write", 2))  # the write line is a link
    notes = w.pane.notes
    assert not w.pane.all_mode and notes.hasFocus() and "to write in here" in w.pane.banner.text()
    c = notes.textCursor()
    assert c.atBlockEnd() and c.block().text().startswith("Crane vendor's booking page")  # its last line that shows
    b = c.block().next()
    while b.isValid():
        assert notes.hidden_here(b)  # nothing after it shows (a Log progress update's block is left out)
        b = b.next()
    w.back()
    settle()
    assert w.pane.all_mode and words in view.toPlainText()
    view.setFocus()
    QTest.keyClick(view, Qt.Key.Key_Return)
    settle()
    assert not w.pane.all_mode and notes.textCursor().atBlockEnd() and notes.textCursor().block().text().startswith("Crane vendor's")
    w.back()
    settle()
    w.setFocus()  # the keyboard on the window itself, as it opens
    QTest.keyClick(w, Qt.Key.Key_Enter, Qt.KeyboardModifier.KeypadModifier)
    settle()
    assert not w.pane.all_mode


def test_enter_on_a_link_chosen_by_tab_follows_it(setup):
    browse, work = setup
    w = opened(browse, work.crane)
    view = w.pane.all_view
    followed: list[str] = []
    w.on_link = followed.append
    view.setFocus()
    QTest.keyClick(view, Qt.Key.Key_Tab)  # Qt picks All notes' first link
    chosen = view.link_chosen()
    assert chosen
    QTest.keyClick(view, Qt.Key.Key_Return)
    settle()
    assert followed == [chosen] and w.pane.all_mode


def test_a_task_with_nothing_in_view_has_the_write_line_at_the_end_and_writes_on_its_empty_page(setup):
    browse, work = setup
    conn, root, fs = browse.conn, browse.ctx.data_root, browse.ctx.fs
    beam = save_capture(conn, root, fs, SETTINGS, CaptureDraft(content="Order the lifting beam", types={"new_task"},
                                                               new_task=NewTaskFields(title="Order the lifting beam")), AT).created_task
    tasks.add_parent(conn, beam, work.project, at=AT, via="test")
    browse.refresh()
    w = opened(browse, beam)
    view = w.pane.all_view
    assert w.notes_shown(browse.model()) == ("project", work.project)
    assert view.toPlainText().rstrip().endswith("Write in Order the lifting beam's notes")
    click(view, spot(view, "Write in Order the lifting beam's notes", "Write", 2))
    notes = w.pane.notes
    assert not w.pane.all_mode and w.pane.task_id == beam and notes.hasFocus()
    QTest.keyClicks(notes, "Beam rated for 12 t")
    notes.save_now()
    assert "Beam rated for 12 t" in browse.model().pages.get(beam, "")


def test_the_task_pages_all_notes_doesnt_write_on_a_click(setup):
    browse, work = setup
    browse.go_task(work.crane)
    settle()
    browse._set_notes_mode("all")
    settle()
    view = browse.task_pane.all_view
    assert view.writes_for == "" and "Write in" not in view.toPlainText()
    click(view, spot(view, "Crane vendor's booking page", "booking"))
    assert browse.task_pane.all_mode


def test_the_caret_goes_to_the_same_place_in_the_same_words():
    line = "Crane vendor's booking page: https://crane.example.com/booking"
    shown = "\u2022  Crane  vendor's booking \ufffcpage: https://crane.example.com/booking"  # a bullet, spaces, a picture
    assert workspace_ui.place_in_line(line, LineClick(shown, shown.index("booking") + 1, 0, QPoint())) == line.index("booking") + 1
    assert workspace_ui.place_in_line(line, LineClick(shown, shown.rindex("booking"), 0, QPoint())) == line.rindex("booking")
    assert workspace_ui.place_in_line(line, LineClick(shown, len(shown), 0, QPoint())) == len(line)
    assert workspace_ui.place_in_line(line, LineClick(shown, 0, 0, QPoint())) == 0  # before the bullet: the first word
    assert workspace_ui.place_in_line(line, None) == len(line)
    assert workspace_ui.place_in_line(line, LineClick("Other words", 3, 0, QPoint())) == len(line)  # not the same: its end
    assert workspace_ui._words(shown) == " ".join(shown.replace("\ufffc", "").split()).lstrip("•◦▪‣-*☐☑✓ ")


def test_the_write_line_goes_before_projects_inside_by_day():
    html = '<p>Tue 3 Nov</p><p class="anday"><a name="inner"><span class="anday">Projects inside</span></a></p><p>Pump skid</p>'
    put = workspace_ui._put_before(html, "inner", "<p>W</p>")
    assert put == '<p>Tue 3 Nov</p><p>W</p><p class="anday"><a name="inner"><span class="anday">Projects inside</span></a></p><p>Pump skid</p>'
    assert workspace_ui._put_before("<p>Tue 3 Nov</p>", "inner", "<p>W</p>") == "<p>Tue 3 Nov</p><p>W</p>"  # none: at the end
