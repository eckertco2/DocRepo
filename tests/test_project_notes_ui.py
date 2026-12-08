"""Release 5.202 in the browse window, offscreen (the design workspace's notes history plan, decisions 897 to 900): the
workspace opens on its project's notes, read only, this task's own lines under a soft edge; a double-click on one writes
there in place, Alt+Left back; the switch Project · All notes · This page, kept per task apart from the task page's.
``test_project_notes.py`` has the rest, without Qt. Over the workspace's made-up work (``workspace_example``)."""
from __future__ import annotations

import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from docrepo import colours, db, edits  # noqa: E402
from docrepo import workspace as ws  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.save import add_quick_task  # noqa: E402
from docrepo.ui import tokens  # noqa: E402
from docrepo.ui import workspace as workspace_ui  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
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
