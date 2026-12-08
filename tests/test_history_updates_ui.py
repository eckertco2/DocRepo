"""Release 5.203, a History of updates (the design workspace's ``docs/mods/notes-history-plan.md``, decisions 901 and 902,
with 921 of the memos of 2026-12-01), driven offscreen over the sample data: the update card's History on the task page
and in the workspace shows the owner's updates, Show every change shows the rest (changes of state among them) until
another task is shown, and the marks' pictures are drawn.
Every name here is made up."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QUrl  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from docrepo.config import Settings  # noqa: E402
from docrepo.ui import workspace as workspace_ui  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.page_view import picture  # noqa: E402

AT = datetime(2026, 10, 8, 9, 0)
INSTALL, RIGGING = "T000008", "T000012"


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def browse(qapp, sample_root):
    conn, root, fs = sample_root
    ctx = AppContext(conn, root, fs, Settings(me="P001"), now=lambda: AT)
    capture = CaptureWindow(ctx)
    w = BrowseWindow(ctx, capture)
    w.confirm = lambda title, text: True
    w.show_browse()
    w.resize(1500, 900)
    yield w
    for win in list(w.work_windows.values()):
        win.close()  # its notes saved
    capture.deleteLater()
    w.deleteLater()


def settle() -> None:
    for _ in range(5):
        QApplication.processEvents()


def test_the_task_pages_history_and_show_every_change(browse):
    browse.go_task(INSTALL)
    header = browse.task_pane.header
    assert header.status_fold.text() == "2 updates"
    header.status_fold.click()
    log = header.status_log.toPlainText()
    assert "Procedure rev 2 approved" in log and "Show every change" in log
    assert "Work started" not in log and "Added to the agenda" not in log  # a change of state alone is under Show every change
    browse.on_link(QUrl("history:every"))
    log = header.status_log.toPlainText()
    assert header.status_fold.text() == "8 changes" and header.log_open and "Added to the agenda" in log and "Show updates only" in log
    browse.on_link(QUrl("history:updates"))
    assert header.status_fold.text() == "2 updates"
    browse.on_link(QUrl("history:every"))
    browse.go_task(RIGGING)
    browse.go_task(INSTALL)  # not kept: another task's page was shown
    assert header.status_fold.text() == "2 updates" and not browse.state.every_change


def test_the_workspaces_card_shows_the_same_and_forgets_it_on_another_task(browse):
    workspace_ui.open_workspace(browse, INSTALL)
    settle()
    ws = workspace_ui.opened(browse)
    assert ws.card.log_button.text() == "2 updates"
    ws.on_link("history:every")
    settle()
    assert ws.card.log_button.text() == "8 changes" and "Added to the agenda" in ws.card.log.toPlainText()
    ws.pick(RIGGING)
    settle()
    ws.pick(INSTALL)
    settle()
    assert ws.card.log_button.text() == "2 updates" and not ws.state.every_change


def test_the_marks_are_drawn(qapp):
    assert picture(QUrl("ft:mail"), 1.0) is not None and picture(QUrl("lk:attach"), 1.0) is not None
