"""The workspace's host (release 5.226, the design workspace's ``docs/mods/work-window-plan.md``, decisions 969, 1004 and
1005), driven offscreen over the sample data with the made-up work of ``workspace_example``: a ``Workspace`` built with a
stand-in host, not the browse window's, says, changes, acts and leaves through that host alone, and the browse window's
message line stays empty. Since release 5.227 the work window's own host (``WindowHost``) is every other workspace
test's."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from docrepo import waits  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.ui import workspace as workspace_ui  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.browse_cards import BrowseCards  # noqa: E402
from docrepo.ui.work_host import WorkHost  # noqa: E402
from docrepo.ui.work_window import WindowHost  # noqa: E402
from workspace_example import AT, make  # noqa: E402


class StandIn(WorkHost):
    """A window of its own, as the work window is: it records what the workspace hands it."""

    def __init__(self, browse) -> None:
        self.window = QWidget()
        self.task_cards = BrowseCards(browse, window=self.window)
        self.said: list[str] = []
        self.done: list[object] = []
        self.acted: list[str] = []
        self.left: list[str] = []
        self.elsewhere: list[tuple[str, str, str | None]] = []
        self.forward = 0

    def say(self, text: str, error: bool = False) -> None:
        self.said.append(text)

    def say_undo(self, text: str, undo) -> None:
        self.said.append(text)

    def do(self, change):
        out = change()
        self.done.append(out)
        return out

    def ask_text(self, title: str, label: str, text: str) -> str | None:
        return None

    def run_menu(self, menu, at) -> None:
        pass

    def state_menu(self, task_id: str, at) -> None:
        pass

    def later_menu(self, task_id: str, item_id, at) -> None:
        pass

    def acting(self, task_id: str) -> None:
        self.acted.append(task_id)

    def leave(self, said: str = "") -> None:
        self.left.append(said)

    def show_elsewhere(self, kind: str, target: str, block: str | None = None, said: str = "") -> None:
        self.elsewhere.append((kind, target, block))
        if said:
            self.said.append(said)

    def browse_forward(self) -> None:
        self.forward += 1

    def cards(self):
        return self.task_cards

    def top(self) -> QWidget:
        return self.window


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def setup(qapp, sample_root):
    conn, root, fs = sample_root
    work = make(conn, root, fs)
    ctx = AppContext(conn, root, fs, Settings(me="P001"), notify=lambda *_: None, now=lambda: AT)
    capture = CaptureWindow(ctx)
    browse = BrowseWindow(ctx, capture)
    browse.confirm = lambda title, text: True
    browse.show_browse()
    browse.resize(1500, 900)
    browse.set_view("today")
    heard: list[str] = []  # the browse window's line, which the stand-in's workspace never uses
    real = browse.say
    browse.say = lambda text, error=False: (heard.append(text), real(text, error))
    host = StandIn(browse)
    w = workspace_ui.Workspace(browse, host)
    w.here = w.picked = work.crane
    w.render()
    yield browse, w, host, heard, work
    for each in [w, *browse.workspaces()]:
        each.pane.notes.save_now()
    w.deleteLater()
    host.window.deleteLater()
    capture.deleteLater()
    browse.deleteLater()


def test_a_stand_in_host_hears_the_workspace_and_the_browse_window_does_not(setup):
    browse, w, host, heard, work = setup
    assert host.acted == [work.crane] and browse.workspaces() == []  # not the browse window's: it holds none
    # Got it, on the status card: said on the host's line.
    got = next(b for b in w.card.actions.buttons if b.text() == "Got it")
    got.click()
    assert waits.current(browse.model(), work.crane) is None
    assert host.said[-1] == "Crane for the fan lift isn't waiting any more; its follow-up is gone."
    # A subtask picked in the chain: the keys act on it, through the host.
    w.chain.cards[work.rig].clicked.emit(work.rig)
    assert host.acted[-1] == work.rig and w.acting == work.rig
    assert host.said[-1].startswith("Editing Rig the east cell first's notes here.")
    w.back()
    assert host.acted[-1] == work.crane
    # A link to another task: its page elsewhere, through the host; Edit there on another task's lines too.
    w.on_link(f"task:{work.outage}")
    w.on_link(f"wspick:{work.outage}")
    w.on_link(f"notesgo:{work.project}:")
    assert host.elsewhere == [("task", work.outage, None), ("task", work.outage, None), ("task", work.project, None)]
    assert host.said[-1] == ("Editing Cooling tower 2 rebuild's notes on its own page. "
                             "The work window of Crane for the fan lift is still open.")
    # A note kept from the quick entry bar: the change made through the host, and said there with Undo.
    w.card.box.setText("Lift plan needs the east cell first")
    QApplication.sendEvent(w.card.box, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier))
    assert len(host.done) == 1 and host.said[-1].startswith("Noted on Crane for the fan lift's notes, under ")
    # Esc: the workspace leaves its window, saying nothing.
    QApplication.sendEvent(w, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
    assert host.left == [""]
    assert heard == [] and browse.status.text() == ""


def test_a_work_window_hosts_its_own_workspace(setup):
    """Release 5.227 (decisions 1006 and 968): the host is the work window's own, its line its own, and the browse
    window's selection is never touched."""
    browse, _w, _host, heard, work = setup
    sel = browse.sel
    win = workspace_ui.open_workspace(browse, work.crane)
    w = workspace_ui.opened(browse, work.crane)
    assert w is win.workspace and isinstance(w.host, WindowHost) and w.host.top() is win and browse.workspaces() == [w]
    assert w.host.cards() is win.cards and win.cards.window is win
    assert workspace_ui.opened(browse, work.rig) is None and browse.sel == sel
    w.chain.cards[work.rig].clicked.emit(work.rig)
    assert browse.sel == sel and win.keys_task == work.rig
    assert win.status.text().startswith("Editing Rig the east cell first's notes here.") and heard == []
    win.close()
    assert workspace_ui.opened(browse) is None and browse.workspaces() == []
