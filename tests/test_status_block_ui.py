"""Release 5.229, one status block (the design workspace's ``docs/mods/views-standard-plan.md``, decisions 959 and 1014),
driven offscreen over the sample data with the made-up work of ``workspace_example``: the task page and the work window
show one widget, ``StatusBlock``, with the same facts for the same task; only the work window's has the quick entry bar
and More; its History fold is always there with its words and kept per task, in both, and shared between them; Got it
and Log progress… work from each; its links come out through one signal; a meeting read in place shows a plain block.
Every name here is made up."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import dataclasses  # noqa: E402
import json  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QGuiApplication, QKeyEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QLineEdit  # noqa: E402

from docrepo import db, progress, waits  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.save import CaptureDraft, NewTaskFields, save_capture  # noqa: E402
from docrepo.ui import workspace as workspace_ui  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.status_block import StatusBlock, StatusFacts  # noqa: E402
from docrepo.ui.style import page_css  # noqa: E402
from workspace_example import AT, MIKE, make  # noqa: E402
from notes_example import SETTINGS  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def setup(qapp, sample_root):
    conn, root, fs = sample_root
    work = make(conn, root, fs)
    ctx = AppContext(conn, root, fs, Settings(me="P001"), now=lambda: AT)
    capture = CaptureWindow(ctx)
    w = BrowseWindow(ctx, capture)
    w.confirm = lambda title, text: True
    w.show_browse()
    w.resize(1500, 900)
    w.set_view("tasks")
    settle()
    yield w, work
    for win in list(w.work_windows.values()):
        win.close()  # its notes saved
    capture.deleteLater()
    w.deleteLater()


@pytest.fixture(autouse=True)
def modifiers_let_go(qapp):
    """A plain key press lets go of the modifiers Qt keeps from the last one (as ``test_progress_card_ui`` does)."""
    yield
    QApplication.sendEvent(QLineEdit(), QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_unknown, Qt.KeyboardModifier.NoModifier))
    assert QGuiApplication.keyboardModifiers() == Qt.KeyboardModifier.NoModifier


def settle() -> None:
    for _ in range(5):
        QApplication.processEvents()


def page_block(browse, task_id: str) -> StatusBlock:
    browse.go_task(task_id)
    settle()
    return browse.task_pane.header.card


def work_block(browse, task_id: str):
    workspace_ui.open_workspace(browse, task_id)
    settle()
    w = workspace_ui.opened(browse, task_id)
    return w, w.card


def facts(block: StatusBlock) -> tuple:
    """What a block says: its name, when, its waiting mark (and whether it's late), its words, its History's words, and
    its commands."""
    return (block.name.text(), block.when.text(), block.when.toolTip(), block.wait.text(), block.wait.toolTip(), block.wait.property("late"),
            block.body.toPlainText(), block.fold.text(), block.fold.isVisibleTo(block), block.actions.text())


def page_folds(browse, task_id: str) -> dict:
    return json.loads(db.get_state(browse.conn, f"page_folds:{task_id}") or "{}")


# ================= one widget, the same facts (decisions 959 and 1014) =================
def test_the_page_and_the_work_window_show_one_block_with_the_same_facts(setup):
    browse, work = setup
    on_page = page_block(browse, work.crane)
    w, in_window = work_block(browse, work.crane)
    assert type(on_page) is StatusBlock and type(in_window) is StatusBlock
    assert on_page.objectName() == in_window.objectName() == "statusCard"
    assert facts(on_page) == facts(in_window)
    name, when, _tip, wait, wait_tip, _late, body, fold, shown, acts = facts(in_window)
    assert name == "Latest update" and when.startswith("· ") and "Asked Mike for the crane vendor's quote" in body
    assert wait.startswith("· waiting on Mike since") and wait_tip.startswith("Waiting on Mike Ortiz")
    assert fold == "1 update" and shown and acts == "Got it Log progress…"
    assert on_page.wait.objectName() == in_window.wait.objectName() == "statusWait"  # one label for the wait in both
    on_page.set_log_open(True)
    in_window.set_log_open(True)
    assert on_page.log.toPlainText() == in_window.log.toPlainText() and "Asked Mike" in on_page.log.toPlainText()


def test_only_the_work_windows_block_has_the_entry_row_and_more(setup):
    browse, work = setup
    on_page = page_block(browse, work.crane)
    _w, in_window = work_block(browse, work.crane)
    assert not on_page.entry and not hasattr(on_page, "entry_row") and not hasattr(on_page, "box")
    assert on_page.findChildren(QLineEdit) == []
    assert in_window.entry and in_window.entry_row.isVisibleTo(in_window) and in_window.more_action is not None
    on_page.set_more(True)  # nothing to open
    assert not on_page.more_open


def test_a_task_with_no_updates_shows_its_history_fold_with_its_words(setup):
    browse, work = setup
    made = save_capture(browse.conn, browse.ctx.data_root, browse.ctx.fs, SETTINGS,
                        CaptureDraft(content="Order the lifting beam", types={"new_task"}, new_task=NewTaskFields(title="Order the lifting beam")),
                        AT).created_task
    browse.refresh()
    _w, in_window = work_block(browse, made)
    on_page = page_block(browse, made)
    assert in_window.fold.isVisibleTo(in_window) and in_window.fold.text() == "History"  # none yet (decision 921's word)
    assert facts(on_page) == facts(in_window)
    assert "No update yet." in in_window.body.toPlainText()
    in_window.fold.click()
    assert in_window.log_open and in_window.log.toPlainText().strip()


# ================= the History's fold, kept per task in both (1014: the task page's rule) =================
def test_the_work_windows_fold_is_kept_per_task_and_shared_with_its_page(setup):
    browse, work = setup
    w, block = work_block(browse, work.crane)
    assert not block.log_open
    block.fold.click()
    assert block.log_open and page_folds(browse, work.crane).get("status_log") is True
    w.pick(work.rig)  # another task's block: its own fold
    settle()
    assert not block.log_open and "status_log" not in page_folds(browse, work.rig)
    w.back()
    settle()
    assert block.log_open  # kept for the crane
    w.window().close()
    settle()
    _w, block = work_block(browse, work.crane)  # opened again
    assert block.log_open
    on_page = page_block(browse, work.crane)
    assert on_page.log_open  # the page keeps it the same way
    on_page.fold.click()
    assert not on_page.log_open and page_folds(browse, work.crane)["status_log"] is False
    w = workspace_ui.opened(browse, work.crane)
    w.render()
    assert not w.card.log_open


def test_the_pages_fold_is_kept_per_task(setup):
    browse, work = setup
    block = page_block(browse, work.crane)
    block.fold.click()
    assert block.log_open
    page_block(browse, work.project)
    assert not block.log_open
    page_block(browse, work.crane)
    assert block.log_open


# ================= Got it and Log progress… from each =================
def test_got_it_and_log_progress_from_the_page(setup):
    browse, work = setup
    asked: list[str] = []
    browse.ctx.log_progress = lambda task_id, *a, **k: asked.append(task_id)
    block = page_block(browse, work.crane)
    next(b for b in block.actions.buttons if b.text() == "Log progress…").click()
    assert asked == [work.crane]
    next(b for b in block.actions.buttons if b.text() == "Got it").click()
    settle()
    assert waits.current(browse.model(), work.crane) is None
    assert not block.wait.isVisibleTo(block) and block.actions.text() == "Log progress…"


def test_got_it_and_log_progress_from_the_work_window(setup):
    browse, work = setup
    asked: list[str] = []
    browse.ctx.log_progress = lambda task_id, *a, **k: asked.append(task_id)
    w, block = work_block(browse, work.crane)
    next(b for b in block.actions.buttons if b.text() == "Log progress…").click()
    assert asked == [work.crane]
    next(b for b in block.actions.buttons if b.text() == "Got it").click()
    settle()
    assert waits.current(browse.model(), work.crane) is None
    assert not block.wait.isVisibleTo(block) and block.actions.text() == "Log progress…"
    assert w.window().status.text() == "Crane for the fan lift isn't waiting any more; its follow-up is gone."


def test_an_update_logged_in_the_work_window_shows_on_the_page(setup):
    browse, work = setup
    w, block = work_block(browse, work.crane)
    block.box.setText("Crane vendor quoted 90 t for 24 Nov")
    QApplication.sendEvent(block.box, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier))
    settle()
    assert "Crane vendor quoted 90 t for 24 Nov" in block.body.toPlainText() and block.fold.text() == "2 updates"
    on_page = page_block(browse, work.crane)
    assert "Crane vendor quoted 90 t for 24 Nov" in on_page.body.toPlainText() and on_page.fold.text() == "2 updates"


# ================= its links: one signal =================
def test_its_links_come_out_through_one_signal(setup):
    browse, work = setup
    block = page_block(browse, work.crane)
    block.log.anchorClicked.emit(QUrl("history:every"))  # Show every change, at the History's foot
    settle()
    assert browse.state.every_change and block.fold.text().endswith("changes")
    w, wblock = work_block(browse, work.crane)
    heard: list[str] = []
    wblock.link.connect(heard.append)
    wblock.log.anchorClicked.emit(QUrl("history:every"))
    settle()
    assert heard == ["history:every"] and w.state.every_change and wblock.fold.text().endswith("changes")


# ================= a meeting read in place =================
def test_a_meeting_read_in_place_shows_a_plain_block(setup):
    browse, work = setup
    w, block = work_block(browse, work.project)
    w.on_link(f"wsmeet:{work.kickoff}")
    settle()
    assert block.name.text() == "Meeting" and block.whose.isVisibleTo(block) and "Cooling tower kickoff" in block.whose.text()
    assert not block.fold.isVisibleTo(block) and not block.log_open and block.actions.buttons == []
    assert not block.entry_row.isVisibleTo(block)
    w.back()
    settle()
    assert block.name.text() == "Latest update" and block.fold.isVisibleTo(block) and block.entry_row.isVisibleTo(block)


# ================= for the side panel's preview (release 5.230): no entry row, narrow =================
def test_a_block_without_the_entry_row_fits_a_narrow_panel(setup):
    browse, work = setup
    parts = browse.pages().task_parts(work.crane, browse.state)
    block = StatusBlock(page_css())
    waiting = StatusFacts.of_parts(parts, log_open=True)
    block.show_facts(dataclasses.replace(waiting, wait="", wait_tip=""))
    block.resize(400, 200)
    block.show()
    settle()
    without = block.minimumSizeHint().width()
    block.show_facts(waiting)
    settle()
    # The waiting mark, the top row's longest words, ends in "…" when there's no room for it, so it doesn't widen the block
    # past what its other words need (offscreen fonts measure wide, so the widths are compared, not set against 400 px).
    mark = block.wait
    assert mark.isVisibleTo(block) and mark.text().startswith("· waiting on Mike since") and mark.toolTip().startswith("Waiting on Mike Ortiz")
    assert block.minimumSizeHint().width() - without <= mark.fontMetrics().horizontalAdvance("· …") + 20
    assert mark.minimumSizeHint().width() < mark.sizeHint().width() // 4
    assert block.log_open and "Asked Mike" in block.log.toPlainText() and not block.entry
    block.deleteLater()


def test_the_facts_from_a_pages_parts(setup):
    browse, work = setup
    progress.log_progress(browse.conn, browse.ctx.data_root, browse.ctx.fs, SETTINGS, task_id=work.rig, line="Asked Mike about the rigging",
                          on=[MIKE], follow_up=AT.date(), at=AT)  # late from its follow-up day
    browse.refresh()
    m = Model(browse.conn)
    parts = browse.pages().task_parts(work.rig, browse.state)
    f = StatusFacts.of_parts(parts, work=lambda: "", log_open=True)
    assert f.history and f.log_open and f.late and f.wait.startswith("no reply from Mike") and m.task(work.rig).current_status in f.body
    assert [a[1] for a in f.actions] == ["Got it", "Log progress…"] and f.work is None  # not a project: nothing to read
