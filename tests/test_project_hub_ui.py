"""Release 5.222 in the browse window, offscreen (the design workspace's ``docs/mods/project-plan.md``, decisions 986 and
987): the task page's Projects inside and its click, the scope menu's Include inner projects gathering the inner project's
emails and meetings, a project's History with In its work read as its fold opens, All notes' folded entry unfolding,
and the workspace's project notes with the folded entry and its own Include inner projects, kept per task.
``test_project_hub.py`` has the rest, without Qt. Over the made-up outage of ``hub_example``."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QUrl  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from docrepo import db, detail  # noqa: E402
from docrepo import workspace as ws  # noqa: E402
from docrepo.ui import workspace as workspace_ui  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from hub_example import SETTINGS, TODAY, make  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def setup(qapp, sample_root):
    conn, root, fs = sample_root
    outage = make(conn, root, fs)
    ctx = AppContext(conn, root, fs, SETTINGS, now=lambda: TODAY)
    capture = CaptureWindow(ctx)
    w = BrowseWindow(ctx, capture)
    w.confirm = lambda title, text: True
    w.show_browse()
    w.resize(1500, 900)
    yield w, outage
    for win in list(w.work_windows.values()):
        win.close()  # its notes saved
    capture.deleteLater()
    w.deleteLater()


def settle() -> None:
    for _ in range(5):
        QApplication.processEvents()


def group_text(browse, key: str) -> str:
    g = browse.task_pane.header.groups[key]
    return g.text() if g.present else ""


# ---- the task page (decision 986) ----
def test_projects_inside_shows_after_subtasks_and_opens_the_project(setup):
    browse, o = setup
    browse.go_task(o.outage)
    settle()
    header = browse.task_pane.header
    g = header.groups["projects_inside"]
    assert g.present and g.is_open
    assert "Cooling tower rebuild" in g.text() and "Fill media ordered from vendor B" in g.text()
    keys = list(header.groups)
    assert keys.index("projects_inside") == keys.index("follow_ups") + 1  # after Subtasks (and a meeting's Follow-ups)
    browse.on_link(QUrl(f"task:{o.tower}"))
    settle()
    assert browse.sel == ("task", o.tower)
    assert not browse.task_pane.header.groups["projects_inside"].present  # the tower has none below it


def test_the_scope_menus_tick_gathers_the_inner_projects_work(setup):
    browse, o = setup
    browse.go_task(o.outage)
    settle()
    assert "Crane booking" not in group_text(browse, "emails") and not browse.task_pane.header.groups["meetings"].present
    # The outage is a project: its meetings are its notes' Meetings heading's (release 5.266, decision 1106), gathered the
    # same way, never a section of its header.
    assert o.weekly not in [x.meeting for x in browse.task_pane.notes.extras.found]
    browse.on_link(QUrl("menu:scope"))
    actions = {a.text(): a for a in browse._menu.actions()}
    tick = actions["Include inner projects"]
    assert tick.isCheckable() and not tick.isChecked()
    tick.trigger()
    settle()
    assert browse.state.inner_projects
    assert "Crane booking" in group_text(browse, "emails") and not browse.task_pane.header.groups["meetings"].present
    assert o.weekly in [x.meeting for x in browse.task_pane.notes.extras.found]
    assert "their work included" in group_text(browse, "projects_inside")
    browse._menu.close()
    browse.on_link(QUrl("menu:scope"))
    assert {a.text(): a for a in browse._menu.actions()}["Include inner projects"].isChecked()
    browse._menu.close()
    browse.on_link(QUrl("innerprojects:off"))  # the section's own command
    settle()
    assert not browse.state.inner_projects and "Crane booking" not in group_text(browse, "emails")


def test_no_tick_where_theres_no_project_below(setup):
    browse, o = setup
    browse.go_task(o.permits)
    settle()
    browse.on_link(QUrl("menu:scope"))
    assert "Include inner projects" not in [a.text() for a in browse._menu.actions()]
    browse._menu.close()


# ---- the History (decision 987) ----
def test_a_projects_history_reads_in_its_work_as_its_fold_opens(setup, monkeypatch):
    browse, o = setup
    read = []
    real = detail.Pages.work_history
    monkeypatch.setattr(detail.Pages, "work_history", lambda self, *a: read.append(a[0]) or real(self, *a))
    browse.go_task(o.outage)
    settle()
    header = browse.task_pane.header
    assert header.card.fold.text() == "History · 3 in its work" and read == []  # not read with the page
    header.card.fold.click()
    settle()
    log = header.card.log.toPlainText()
    assert read == [o.outage] and "In its work" in log
    assert log.index("Scaffold drawings sent") < log.index("Fill media ordered") < log.index("Hot work permit form sent")
    header.card.fold.click()
    header.card.fold.click()
    assert read == [o.outage]  # once per drawing


# ---- All notes (decision 986) ----
def test_all_notes_folds_the_inner_project_and_unfolds_it_in_place(setup):
    browse, o = setup
    browse.go_task(o.outage)
    settle()
    browse.task_pane.notes_mode.emit("all")
    settle()
    pane = browse.task_pane
    assert pane.all_mode
    text = pane.all_view.toPlainText()
    assert "Cooling tower rebuild · 3 notes" in text and "Ground bearing study booked." not in text  # as the quiet page counts them
    assert "Cooling tower rebuild" in [e[3] for e in pane.all_outline.entries()]
    browse.on_link(QUrl(f"allnotes:inner:{o.tower}"))
    settle()
    assert "Ground bearing study booked." in pane.all_view.toPlainText()
    browse.on_link(QUrl(f"allnotes:inner:{o.tower}"))
    settle()
    assert "Ground bearing study booked." not in pane.all_view.toPlainText()


# ---- the workspace (decision 986) ----
def test_the_workspaces_project_notes_fold_the_inner_project_and_its_tick_is_kept(setup):
    browse, o = setup
    workspace_ui.open_workspace(browse, o.permits)
    settle()
    w = workspace_ui.opened(browse)
    pane = w.pane
    assert w.notes_shown(browse.model()) == ("project", o.outage)
    assert pane.inner_box.isVisibleTo(w) and not pane.inner_box.isChecked()
    assert "Cooling tower rebuild · 3 notes" in pane.all_view.toPlainText()
    w.on_link(f"allnotes:inner:{o.tower}")
    settle()
    assert "Ground bearing study booked." in pane.all_view.toPlainText()
    pane.inner_box.click()
    settle()
    assert w.state.inner_projects and db.get_state(browse.conn, ws.INNER_KEY + o.permits) == "1"
    assert "Cooling tower rebuild · 3 notes" not in pane.all_view.toPlainText()
    assert "Ground bearing study booked." in pane.all_view.toPlainText()
    w.window().close()
    settle()
    workspace_ui.open_workspace(browse, o.permits)
    settle()
    w = workspace_ui.opened(browse)
    assert w.state.inner_projects and w.pane.inner_box.isChecked()  # kept for the task


def gathered(w) -> str:
    """What the work window's pages list (release 5.275, in place of its resources): Files, Emails, Meetings and Decisions."""
    return "\n".join(page.text() for page in (w.files, w.emails, w.meetings_page, w.decisions))


def test_the_work_windows_pages_and_card(setup):
    browse, o = setup
    workspace_ui.open_workspace(browse, o.outage)
    settle()
    w = workspace_ui.opened(browse)
    words = gathered(w)
    assert "Permit office hours" in words and "Crane booking" not in words
    assert "Not the project inside it" in w.scope.plain()
    assert w.card.fold.text() == "History · 3 in its work"
    w.card.fold.click()
    settle()
    assert "In its work" in w.card.log.toPlainText()
    w.pane.inner_box.click()
    settle()
    assert "Crane booking" in gathered(w)


def test_no_tick_in_the_workspace_of_a_task_with_no_project_below(setup):
    browse, o = setup
    workspace_ui.open_workspace(browse, o.fan_lift)
    settle()
    w = workspace_ui.opened(browse)
    assert not w.pane.inner_box.isVisibleTo(w)


def test_the_fold_words_shorten_on_a_narrow_card(qapp):
    """A project's fold words, "3 updates · 12 in its work", ask for their room and settle for "3 updates" on a card too
    narrow for them, the whole in the tip, so the narrowest task pane holds the card as it did (``FoldButton``)."""
    from PySide6.QtWidgets import QHBoxLayout, QWidget

    from docrepo.ui.status_block import FoldButton

    box = QWidget()
    row = QHBoxLayout(box)
    row.addStretch()
    fold = FoldButton()
    row.addWidget(fold)
    fold.setText("3 updates · 12 in its work")
    box.show()
    box.resize(600, 40)
    settle()
    assert fold.text() == "3 updates · 12 in its work" and fold.toolTip() == "History: 3 updates · 12 in its work"
    assert fold.minimumSizeHint().width() < fold.sizeHint().width()
    box.resize(fold.minimumSizeHint().width() + 4, 40)
    settle()
    assert fold.text() == "3 updates" and fold.minimumSizeHint().width() < fold.sizeHint().width()
    box.resize(600, 40)
    settle()
    assert fold.text() == "3 updates · 12 in its work"
    fold.setText("2 updates")
    settle()
    assert fold.text() == "2 updates" and fold.minimumSizeHint() == fold.sizeHint()
    box.deleteLater()


# ---- the review of 5.222 ----
def test_a_parent_picked_in_the_chain_has_its_own_tick(setup):
    """The workspace of Fan lift, inside the tower, with the outage picked above it: the pages gather the outage's
    work, its tick there to take in the tower's too, kept for the outage; Fan lift picked again has no tick."""
    browse, o = setup
    workspace_ui.open_workspace(browse, o.fan_lift)
    settle()
    w = workspace_ui.opened(browse)
    w.pick(o.outage)
    settle()
    assert w.pane.inner_box.isVisibleTo(w) and not w.pane.inner_box.isChecked()
    assert "Crane booking" not in gathered(w) and "Not the project inside it" in w.scope.plain()
    w.pane.inner_box.click()
    settle()
    assert "Crane booking" in gathered(w) and "Not the project inside it" not in w.scope.plain()
    assert db.get_state(browse.conn, ws.INNER_KEY + o.outage) == "1" and not db.get_state(browse.conn, ws.INNER_KEY + o.fan_lift)
    w.pick(o.fan_lift)
    settle()
    assert not w.pane.inner_box.isVisibleTo(w) and not w.state.inner_projects
    w.pick(o.outage)
    settle()
    assert w.pane.inner_box.isChecked() and "Crane booking" in gathered(w)  # kept for the outage


def test_a_tick_left_on_a_task_with_no_project_below_gathers_as_off(setup):
    browse, o = setup
    db.set_state(browse.conn, ws.INNER_KEY + o.fan_lift, "1")
    workspace_ui.open_workspace(browse, o.fan_lift)
    settle()
    w = workspace_ui.opened(browse)
    assert not w.state.inner_projects and not w.pane.inner_box.isVisibleTo(w)


def test_copy_in_the_workspace_copies_the_decisions_it_lists(setup):
    browse, o = setup
    workspace_ui.open_workspace(browse, o.outage)
    settle()
    w = workspace_ui.opened(browse)
    said = w.window().status  # the work window's own line (release 5.227)
    w.on_link(f"copydecisions:{o.outage}")
    assert said.text() == "There are no decisions to copy."  # the tower's decision isn't listed
    w.pane.inner_box.click()
    settle()
    assert "Lift the fan" in gathered(w)
    w.on_link(f"copydecisions:{o.outage}")
    assert said.text().startswith("Copied the decision register: 1 decision")
    assert "Lift the fan" in QApplication.clipboard().mimeData().text()


def _fold_in_a_box(width: int):
    from PySide6.QtWidgets import QHBoxLayout, QWidget

    from docrepo.ui.status_block import FoldButton

    box = QWidget()
    row = QHBoxLayout(box)
    row.addStretch()
    fold = FoldButton()
    row.addWidget(fold)
    box.resize(width, 40)
    return box, fold


def test_the_fold_words_fit_when_laid_out_while_hidden(qapp):
    """The review of 5.222: a card laid out narrow before it's shown, narrowed while hidden, or on a page of a stack
    switched in, says the project's own words, not the whole cut off."""
    from PySide6.QtWidgets import QStackedWidget, QWidget

    words = "3 updates · 12 in its work"
    box, fold = _fold_in_a_box(10)  # first shown narrow
    fold.setText(words)
    box.show()
    settle()
    assert fold.text() == "3 updates" and fold.width() < fold.sizeHint().width()
    box.resize(600, 40)
    settle()
    assert fold.text() == words
    box.hide()  # narrowed while hidden, then shown
    box.resize(10, 40)
    settle()
    box.show()
    settle()
    assert fold.text() == "3 updates"
    box.deleteLater()
    stack = QStackedWidget()  # a page of a stack switched in
    stack.addWidget(QWidget())
    page, fold = _fold_in_a_box(10)
    stack.addWidget(page)
    stack.resize(10, 40)
    stack.show()
    settle()
    fold.setText(words)
    stack.setCurrentIndex(1)
    settle()
    assert fold.text() == "3 updates"
    stack.deleteLater()
