"""Release 5.291: Notes ⋯ → Show what DocRepo added from a work window whose middle shows no one page to edit (a
project's notes, or a parent's read in place), offscreen over the sample data with ``workspace_example``'s made-up work.
Until 5.291 the menu's handler stopped there, as it does for a page's own commands (fold, Page history), so the tick
moved and nothing else did: the setting wasn't kept and no window was drawn again."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from docrepo import edits  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.ui import workspace as workspace_ui  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from workspace_example import AT, make  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def setup(qapp, sample_root):
    conn, root, fs = sample_root
    work = make(conn, root, fs)
    edits.add_to_today(conn, root, fs, work.crane, "", AT)
    ctx = AppContext(conn, root, fs, Settings(me="P001"), now=lambda: AT)
    capture = CaptureWindow(ctx)
    w = BrowseWindow(ctx, capture)
    w.confirm = lambda title, text: True
    w.show_browse()
    w.resize(1500, 900)
    w.set_view("today")
    yield w, work
    for win in list(w.work_windows.values()):
        win.close()
    capture.deleteLater()
    w.deleteLater()


def settle() -> None:
    for _ in range(5):
        QApplication.processEvents()


def opened(browse, task_id: str):
    workspace_ui.open_workspace(browse, task_id)
    settle()
    return workspace_ui.opened(browse, task_id)


def text(w) -> str:
    return w.pane.all_view.toPlainText()


def test_the_switch_works_from_a_parent_read_in_place(setup):
    browse, work = setup
    w = opened(browse, work.crane)
    w.chain.cards[work.project].clicked.emit(work.project)
    settle()
    assert w.reading() == work.project and not w.pane.task_id  # no one page to edit here
    assert not browse.notes_show_added() and "Meeting notes" not in text(w) and "Update:" not in text(w)
    w.pane.added_action.trigger()  # on, from this window's own Notes ⋯
    settle()
    assert browse.notes_show_added() and w.pane.added_action.isChecked()
    assert "Meeting notes" in text(w) and "Update:" in text(w)
    w.pane.added_action.trigger()  # and off again
    settle()
    assert not browse.notes_show_added() and not w.pane.added_action.isChecked()
    assert "Meeting notes" not in text(w) and "Update:" not in text(w)


def test_the_switch_from_a_project_s_notes_draws_every_window_again(setup):
    browse, work = setup
    reading = opened(browse, work.crane)
    reading.chain.cards[work.project].clicked.emit(work.project)
    own = opened(browse, work.project)
    settle()
    assert own.pane.all_mode and not own.pane.task_id  # the project's notes
    quiet_own, quiet_reading = text(own), text(reading)
    own.pane.added_action.trigger()
    settle()
    assert browse.notes_show_added()
    assert text(own) != quiet_own and text(reading) != quiet_reading  # both drawn again
    assert reading.pane.added_action.isChecked()  # the other window's tick follows
