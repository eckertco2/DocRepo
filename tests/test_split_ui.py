"""Split off the doing in the browse window, offscreen (release 5.240, the design workspace's
docs/mods/group-b-2026-12-03-plan.md, decisions 1063 to 1067): its line on a row's and a tile's menu, the form, the split
said with Undo, and Cancel. The made-up trial is ``test_split.py``'s."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu  # noqa: E402

from docrepo import people, project_edits, split, tasks, waits  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.ui import task_menus  # noqa: E402
from docrepo.ui import task_tile as tile_ui  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.split_dialog import SplitDialog  # noqa: E402
from tests.test_split import NAME, STAMP, Trial  # noqa: E402

NOW = datetime(2026, 12, 4, 9, 0)
SETTINGS = Settings(me="P001")
RIGGING, REACTOR = "T000012", "T000001"


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def browse(qapp, sample_root):
    conn, root, fs = sample_root
    trial = Trial(conn)
    w = BrowseWindow(AppContext(conn, root, fs, SETTINGS, now=lambda: NOW), None)
    w.menus = []
    w.show_browse()
    QApplication.processEvents()
    yield w, trial
    w.deleteLater()


def labels(menu: QMenu) -> list[str]:
    out = []
    for a in menu.actions():
        if a.isSeparator():
            continue
        out.append(a.text())
        if a.menu() is not None:
            out += labels(a.menu())
    return out


def find(menu: QMenu, text: str):
    for a in menu.actions():
        if a.text() == text:
            return a
        if a.menu() is not None:
            found = find(a.menu(), text)
            if found is not None:
                return found
    return None


def form(w: BrowseWindow, task_id: str) -> SplitDialog:
    m = w.model()
    return SplitDialog(None, m.task(task_id).title, split.what_moves(m, task_id, NOW.date()))


def test_a_rows_menu_and_a_tiles_menu_have_split_off_the_doing_after_the_project_line(browse):
    w, x = browse
    for task_id, first in ((RIGGING, project_edits.MAKE), (REACTOR, project_edits.UNMAKE)):
        for fill in (tile_ui.fill_menu, task_menus.add_row_menus):
            menu = QMenu()
            fill(w, task_id, menu)
            words = labels(menu)
            assert words[words.index(first) + 1] == project_edits.SPLIT, (task_id, words)
            assert find(menu, project_edits.SPLIT).toolTip() == project_edits.SPLIT_TIP
            menu.deleteLater()


def test_the_form_shows_only_parts_with_something_to_move_all_ticked(browse):
    w, x = browse
    bare = tasks.create_task(w.conn, SETTINGS, title="Supplier audit", at=NOW, created_by="test")
    d = form(w, bare)
    try:
        assert list(d.ticks) == ["state"] and d.ticks["state"].text() == "State: Not started" and d.wait_line is None
    finally:
        d.deleteLater()
    d = form(w, x.task)
    try:
        assert d.windowTitle() == "Split off the doing" and d.commit_button.text() == "Split off"
        assert list(d.ticks) == list(split.PARTS) and all(t.isChecked() and t.isEnabled() for t in d.ticks.values())
        assert [t.text() for t in d.ticks.values()] == [
            "Dates: Start Tue 8 Dec, Due Thu 10 Dec, Deadline Fri 11 Dec", "Reminder: Mon 7 Dec", "Key dates: 2",
            "Hours: Dana Whitfield 16 h, Sam Ortiz 24 h", "Same people: Dana Whitfield (lead), Sam Ortiz", "State: In progress, High, Urgent",
            "On Today and Now", "Agenda items: 1, on Weekly coating meeting"]
        assert d.ticks["dates"].toolTip() == ("Its dates, and the ties on them. The 1 task tied to its dates follows the new task, keeping its dates.")
        assert d.ticks["state"].toolTip() == ("The new task takes its state. Line 2 coating trial stays In progress as the project (a Closed one "
                                              "opens again), and the new task goes just after it in High.")
        assert d.ticks["people"].toolTip() == "The new task gets the same lead and assignees. Line 2 coating trial keeps them."
        assert d.ticks["agenda"].toolTip() == "Weekly coating meeting"
        note = d.findChild(type(d.wait_line or d.error), "splitNote")
        assert note is not None and note.text().startswith("Line 2 coating trial stays as the project, with its notes, files, captures")
        assert d.choice() == split.SplitChoice("Line 2 coating trial execution")
    finally:
        d.deleteLater()


def test_the_wait_stays_and_says_so(browse):
    w, x = browse
    waits.start(w.conn, Model(w.conn), x.task, at=STAMP, line="Asked the supplier for slots.", on=[x.sam], follow_up=None, via="test")
    d = form(w, x.task)
    try:
        assert d.wait_line is not None and d.wait_line.text() == "The wait on Sam Ortiz stays with Line 2 coating trial: replies to its emails come to it."
    finally:
        d.deleteLater()


def test_the_name_starts_as_the_title_and_execution(browse):
    w, x = browse
    d = form(w, x.task)
    try:
        assert d.name.text() == "Line 2 coating trial execution" and d.name.selectedText() == d.name.text()
        assert d.check() is None and not d.changed()
        d.name.setText("   ")
        assert d.check() == split.NAME_IT
        d.save()
        assert d.error.text() == split.NAME_IT and d.result() == 0
        d.name.setText(f"  {NAME}  ")
        assert d.choice().title == NAME and d.changed()
    finally:
        d.deleteLater()


def test_hours_set_by_a_rate_follow_the_dates_tick(browse):
    w, x = browse
    dana = people.add_person(w.conn, "Dana Whitfield")
    task = tasks.create_task(w.conn, SETTINGS, title="Line 3 primer trial", at=NOW, created_by="test", start="2026-12-08", due="2026-12-10",
                             leads=[dana], lead_per_day=2)
    d = form(w, task)
    try:
        hours = d.ticks["hours"]
        assert hours.text() == "Hours: Dana Whitfield 2 h a day" and not hours.isEnabled() and hours.isChecked()
        assert hours.toolTip() == "Set as hours a day or a week, so they go with the dates."
        d.ticks["dates"].setChecked(False)
        assert not hours.isChecked() and not d.choice().hours and not d.choice().dates
        d.ticks["dates"].setChecked(True)
        assert hours.isChecked()
    finally:
        d.deleteLater()


def test_split_from_the_menu_then_undo_from_the_toast(browse):
    w, x = browse

    def accept(dialog) -> bool:
        dialog.name.setText(NAME)
        dialog.ticks["people"].setChecked(False)
        return True

    w.run_dialog = accept
    count = w.conn.execute("SELECT count(*) FROM tasks").fetchone()[0]
    menu = QMenu()
    tile_ui.fill_menu(w, x.task, menu)
    find(menu, project_edits.SPLIT).trigger()
    menu.deleteLater()
    m = Model(w.conn)
    made = m.children_of(x.task)[-1]
    assert m.task(made).title == NAME and m.task(made).leads == [] and m.is_project(x.task)
    assert w.status.text().startswith(f"Split off {NAME} under Line 2 coating trial, now a project. It took the dates")
    assert w.conn.execute("SELECT count(*) FROM tasks").fetchone()[0] == count + 1
    w._status_link("undo")
    m = Model(w.conn)
    assert m.task(made).discarded and not m.is_project(x.task) and m.task(x.task).due == "2026-12-10"
    assert w.status.text().startswith("Set back: Line 2 coating trial is as it was")
    w._status_link("undo")  # once only
    assert Model(w.conn).task(made).discarded


def test_cancel_changes_nothing(browse):
    w, x = browse
    w.run_dialog = lambda dialog: False
    count = w.conn.execute("SELECT count(*) FROM tasks").fetchone()[0]
    log = w.conn.execute("SELECT max(id) FROM status_log").fetchone()[0]
    menu = QMenu()
    task_menus.add_row_menus(w, x.task, menu)
    find(menu, project_edits.SPLIT).trigger()
    menu.deleteLater()
    assert w.conn.execute("SELECT count(*) FROM tasks").fetchone()[0] == count
    assert w.conn.execute("SELECT max(id) FROM status_log").fetchone()[0] == log
    assert not Model(w.conn).is_project(x.task)
