"""The question before closing a project with open work under it, offscreen (release 5.240, the design workspace's
docs/mods/group-b-2026-12-03-plan.md, decision 1062): the circle and every state menu (Cancel, Close it alone, Close all),
Edit task, Log progress, the workspace's card and an Update in the capture window (Keep it open, Close it anyway). The
question is answered by a ``confirm.run`` that presses a button. Every name here is made up."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import types  # noqa: E402
from datetime import datetime  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QMenu  # noqa: E402

from docrepo import progress, project_edits, tasks, views  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.ui import confirm, state_menu  # noqa: E402
from docrepo.ui import workspace as workspace_ui  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.log_progress import LogProgress  # noqa: E402
from docrepo.ui.task_forms import TaskEditDialog  # noqa: E402

NOW = datetime(2026, 12, 4, 9, 0)
SETTINGS = Settings(me="P001")
TITLE = "Close Line 2 coating trial?"


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


class Asked:
    """Stands in for the question's window: records each question and presses ``answer``'s button ("" is Esc)."""

    def __init__(self) -> None:
        self.answer = confirm.NO
        self.boxes: list[tuple[str, str, list[str], str]] = []

    def __call__(self, box: confirm.Confirm) -> bool:
        buttons = [b.text() for b in (box.stay, box.other, box.go) if b is not None]
        filled = next(b.text() for b in (box.stay, box.other, box.go) if b is not None and b.isDefault())
        self.boxes.append((box.windowTitle(), box.text_label.text(), buttons, filled))
        box.answer = self.answer
        return self.answer == confirm.YES


@pytest.fixture
def asked(monkeypatch):
    a = Asked()
    monkeypatch.setattr(confirm, "run", a)
    return a


def new(conn, title: str, parents: tuple[str, ...] = (), **fields) -> str:
    return tasks.create_task(conn, SETTINGS, title=title, at=NOW, created_by="test", parents=parents, **fields)


class Trial:
    def __init__(self, conn) -> None:
        self.task = new(conn, "Line 2 coating trial", state="In progress", project=True)
        self.run = new(conn, "Trial run, 8 to 10 Dec", (self.task,), state="In progress")
        self.tests = new(conn, "Coating thickness tests", (self.task,))
        self.samples = new(conn, "Samples to the lab", (self.run,))
        self.plain = new(conn, "Rig the pump", state="In progress")
        new(conn, "Find a crane", (self.plain,))
        self.lone = new(conn, "Supplier audit", state="In progress", project=True)


@pytest.fixture
def browse(qapp, sample_root, asked):
    conn, root, fs = sample_root
    trial = Trial(conn)
    ctx = AppContext(conn, root, fs, SETTINGS, now=lambda: NOW)
    capture = CaptureWindow(ctx)
    w = BrowseWindow(ctx, capture)
    w.confirm = lambda title, text: True
    w.menus = []
    w.show_browse()
    QApplication.processEvents()
    yield w, trial
    for win in list(w.work_windows.values()):
        win.close()  # its notes saved
    capture.deleteLater()
    w.deleteLater()


def action(menu: QMenu, text: str):
    return next(a for a in menu.actions() if a.text() == text)


def state_of(conn, task_id: str) -> str:
    return Model(conn).task(task_id).state


# ---- the circle and the state menus ----
@pytest.mark.parametrize("answer, picked", [(confirm.NO, []), ("", []), (confirm.OTHER, [("Closed", False)]), (confirm.YES, [("Closed", True)])])
def test_the_circle_asks_before_closing_a_project_with_open_work(browse, asked, answer, picked):
    w, x = browse
    asked.answer = answer
    picks: list[tuple[str, bool]] = []
    menu = state_menu.state_menu(None, w.model(), x.task, lambda s, b: picks.append((s, b)))
    closed = action(menu, "Closed")
    assert closed.toolTip() == "A project with 3 open tasks under it: you'll be asked first."
    closed.trigger()
    assert asked.boxes == [(TITLE, "Line 2 coating trial is a project with 3 open tasks under it. A project usually closes when the work under it is done.",
                            ["Cancel", "Close it alone", "Close all 4"], "Cancel")]
    assert picks == picked
    menu.deleteLater()


def test_close_all_from_the_rows_menu_closes_the_branch_with_one_undo(browse, asked):
    w, x = browse
    asked.answer = confirm.YES
    menu = w.state_menu_for(x.task, None)
    action(menu, "Closed").trigger()
    for task_id in (x.task, x.run, x.tests, x.samples):
        assert state_of(w.conn, task_id) == "Closed", task_id
    assert "Closed: Line 2 coating trial and its 3 open subtasks." in w.status.text()
    w._status_link("undo")
    assert state_of(w.conn, x.task) == "In progress" and state_of(w.conn, x.tests) == "Not started"
    menu.deleteLater()


def test_close_it_alone_closes_only_the_project(browse, asked):
    w, x = browse
    asked.answer = confirm.OTHER
    menu = w.state_menu_for(x.task, None)
    action(menu, "Closed").trigger()
    assert state_of(w.conn, x.task) == "Closed" and state_of(w.conn, x.run) == "In progress"
    menu.deleteLater()


def test_no_question_for_a_task_that_isnt_a_project_or_has_nothing_open(browse, asked):
    w, x = browse
    for task_id in (x.plain, x.lone):
        picks: list[tuple[str, bool]] = []
        menu = state_menu.state_menu(None, w.model(), task_id, lambda s, b, picks=picks: picks.append((s, b)))
        assert "asked first" not in action(menu, "Closed").toolTip()
        action(menu, "Closed").trigger()
        assert picks == [("Closed", False)], task_id
        menu.deleteLater()
    picks = []
    menu = state_menu.state_menu(None, w.model(), x.task, lambda s, b: picks.append((s, b)))
    action(menu, "Parked").trigger()
    assert picks == [("Parked", False)] and asked.boxes == []
    menu.deleteLater()


def test_the_branch_line_asks_nothing(browse, asked):
    w, x = browse
    picks: list[tuple[str, bool]] = []
    menu = state_menu.state_menu(None, w.model(), x.task, lambda s, b: picks.append((s, b)))
    action(menu, "Closed, with its 3 open subtasks").trigger()
    assert picks == [("Closed", True)] and asked.boxes == []
    menu.deleteLater()


def test_state_menus_open_below_is_open_under(browse):
    w, x = browse
    m = w.model()
    assert state_menu.open_below(m, x.task) == project_edits.open_under(m, x.task)
    assert sorted(state_menu.open_below(m, x.task)) == sorted([x.run, x.samples, x.tests])
    assert state_menu.BRANCH == project_edits.BRANCH


# ---- the forms: Keep it open, Close it anyway ----
FORM_WORDS = ("Line 2 coating trial is a project with 3 open tasks under it. A project usually closes when the work under it is done. "
              'To close them with it, use "Closed, with its 3 open subtasks" on its state\'s menu.')


def test_edit_task_asks_and_keep_it_open_keeps_the_form(browse, asked):
    w, x = browse
    d = TaskEditDialog(None, Model(w.conn), x.task, [], [])
    try:
        d.state.setCurrentText("Closed")
        d.save()
        assert asked.boxes == [(TITLE, FORM_WORDS, ["Keep it open", "Close it anyway"], "Keep it open")]
        assert d.result() != QDialog.DialogCode.Accepted and d.error.text() == project_edits.KEPT_OPEN and not d.error.isHidden()
        asked.answer = confirm.YES
        d.save()
        assert d.result() == QDialog.DialogCode.Accepted and d.values()["state"] == "Closed"
    finally:
        d.deleteLater()


def test_edit_tasks_project_box_decides(browse, asked):
    w, x = browse
    d = TaskEditDialog(None, Model(w.conn), x.task, [], [])
    try:
        d.state.setCurrentText("Closed")
        d.project.setChecked(False)  # no longer a project: no question
        d.save()
        assert asked.boxes == [] and d.result() == QDialog.DialogCode.Accepted
    finally:
        d.deleteLater()
    d = TaskEditDialog(None, Model(w.conn), x.plain, [], [])
    try:
        d.state.setCurrentText("Closed")
        d.project.setChecked(True)  # made a project in the same save: asked
        d.save()
        assert [b[0] for b in asked.boxes] == ["Close Rig the pump?"] and d.result() != QDialog.DialogCode.Accepted
    finally:
        d.deleteLater()


def test_log_progress_asks_and_keep_it_open_stops_on_the_content_row(browse, asked):
    w, x = browse
    said: list[tuple[str, bool]] = []
    window = LogProgress(types.SimpleNamespace(ctx=w.ctx, progress_logged=lambda done, text, trouble: said.append((text, trouble))))
    try:
        window.open_for(None, task=x.task)
        n = next(i for i in range(window.state_box.count()) if window.state_box.itemData(i) == progress.CLOSED)
        window.state_box.setCurrentIndex(n)
        window.state_box.activated.emit(n)
        window.line.setText("Run finished")
        window.submit()
        assert [b[2] for b in asked.boxes] == [["Keep it open", "Close it anyway"]]
        assert state_of(w.conn, x.task) == "In progress" and window.form.problems["content"].text() == project_edits.KEPT_OPEN
        asked.answer = confirm.YES
        window.submit()
        assert state_of(w.conn, x.task) == "Closed" and state_of(w.conn, x.run) == "In progress"
    finally:
        window.hide()
        window.deleteLater()
        QApplication.processEvents()


def test_the_workspace_card_asks_and_keep_it_open_stops_on_the_content_row(browse, asked):
    w, x = browse
    w.resize(1500, 900)
    workspace_ui.open_workspace(w, x.task)
    for _ in range(5):
        QApplication.processEvents()
    space = workspace_ui.opened(w)
    card, form = space.card, space.card_form
    card.set_more(True)
    form.pick_state(progress.CLOSED)
    card.box.setText("Run finished")
    space._log_card()
    assert [b[0] for b in asked.boxes] == [TITLE]
    assert state_of(w.conn, x.task) == "In progress" and form.problems["content"].text() == project_edits.KEPT_OPEN


def test_an_update_that_closes_a_project_asks_first(browse, asked):
    w, x = browse
    conn = w.conn
    window = CaptureWindow(w.ctx)
    try:
        window.show_capture()
        window.set_task(x.task)
        window.set_type("update", True)
        window.u_state.setCurrentText("Closed")
        window.content.setPlainText("Run finished.")
        before = len(Model(conn).captures), Model(conn).task(x.task).current_status
        window.save()
        assert [b[1] for b in asked.boxes] == [FORM_WORDS]
        assert state_of(conn, x.task) == "In progress" and (len(Model(conn).captures), Model(conn).task(x.task).current_status) == before
        assert window.error.text() == project_edits.KEPT_OPEN and window.isVisible()
        asked.answer = confirm.YES
        window.save()
        assert state_of(conn, x.task) == "Closed"
    finally:
        QApplication.processEvents()
        window.hide()
        window.deleteLater()


# ---- meetings aren't open work (release 5.336, the design workspace's docs/mods/work-and-places-plan.md) ----
def test_a_projects_meetings_are_neither_asked_about_nor_closed(browse, asked):
    """Decisions 1649 and 1651: a one-off meeting and an occurrence are left as they are; a regular meeting closes."""
    w, x = browse
    call = new(w.conn, "Vendor call 1 Dec", (x.lone,), meeting=True, state="In progress", due="2026-12-01")
    menu = w.state_menu_for(x.lone, None)
    assert not [a for a in menu.actions() if a.text().startswith("Closed, with")]
    action(menu, "Closed").trigger()
    assert asked.boxes == [] and state_of(w.conn, x.lone) == "Closed" and state_of(w.conn, call) == "In progress"

    series = new(w.conn, "Trial team meeting", (x.task,), meeting=True, state="In progress", start="2026-11-30", recurrence="Weekly")
    occ = new(w.conn, "Trial team meeting 30 Nov", (series,), meeting=True, state="In progress", start="2026-11-30")
    menu = w.state_menu_for(x.task, None)
    action(menu, "Closed, with its 4 open subtasks").trigger()
    assert state_of(w.conn, series) == "Closed" and state_of(w.conn, occ) == "In progress"
    w._status_link("undo")
    assert state_of(w.conn, series) == state_of(w.conn, x.task) == "In progress"


def test_the_task_trees_count_leaves_meetings_out(browse):
    """Decision 1649: the header's count is the sidebar's."""
    w, x = browse
    w.set_view("tasks")
    was = views.open_tasks(w.model())
    assert f"{was} open" in w.head.count.text()
    new(w.conn, "Vendor call 1 Dec", (x.lone,), meeting=True, state="In progress", due="2026-12-01")
    w.render_all()
    assert views.open_tasks(w.model()) == was and f"{was} open" in w.head.count.text()
