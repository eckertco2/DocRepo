"""The work window (release 5.227, the design workspace's ``docs/mods/work-window-plan.md``, decisions 965 to 968 and 1006
to 1008): a task laid out for doing the work, in a window of its own, beside the browse window rather than in its room.

- **One per task** (966): ``open_work_window`` makes a task's window, or brings it forward when it's open. They're kept
  in ``BrowseWindow.work_windows``; two tasks' windows can sit side by side, as Find files' windows do. The browse window
  stays as it was, on its list and its page, shown or hidden: it isn't maximised, and nothing in it is hidden (682 and
  771 retire for the workspace).
- **Where it opens** (967): one size and place for every task's window, ``work_window_geometry``, kept when one closes;
  1280 × 860 the first time, centred on the monitor the pointer is on. One opened while another is open sits 32 px down
  and right of the last one opened. Esc closes it (in a page's filter box the first Esc clears it; in a day being typed,
  the first Esc leaves the day), and so do Ctrl+W and the title bar.
- **Its own keys** (968): N, T, U, A, E, D, M, O, W, Shift+W and Ctrl+K act on its own task, the one the bar acts on (the
  task, or the subtask being edited in it, 684), never on the browse window's selection, which it never changes. W on a
  subtask opens that subtask's window. Ctrl+F is the page shown's filter box (since release 5.275, decision 1317; Files'
  on Notes), Alt+1 to Alt+5 show its pages, F5 reads docs.db again, F1 shows the keys, and Ctrl+Shift+F brings the browse
  window forward with Search everything.
- **The window** (1006): its title is "Work" and its task's, kept as the task's title changes; it shows in Windows' taskbar. Its
  message line and Undo are its own (the browse window's toast); its dialogs, menus and the task card on its chain's tiles
  are its own (the card arms while it's the active window, ``BrowseCards(browse, window=...)``).
- **Leaving it** (1007): Task page, a link to another task or capture and Edit there bring the browse window forward at
  that place, shown if it was hidden; the work window stays open behind it.
- **Closing and staying current** (1008): closing saves its notes, keeps the size and place and drops it
  (``BrowseWindow.work_window_closed``); every read again draws each open one again (``BrowseWindow.redraw_work``); one
  whose task is discarded closes, saying so on the browse window's line.

``WindowHost`` is its ``work_host.WorkHost``: the workspace speaks, changes, asks and leaves through it alone.
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import replace
from typing import TYPE_CHECKING

from PySide6.QtCore import QByteArray, QPoint, QRect, QSize, Qt
from PySide6.QtGui import QCursor, QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import QVBoxLayout, QWidget

from docrepo import db, usage_count
from docrepo import workspace as ws
from docrepo.ui import confirm
from docrepo.ui.browse_cards import BrowseCards
from docrepo.ui.front import bring_to_front
from docrepo.ui.palette import Command, CommandPalette
from docrepo.ui.state_menu import UNDO_MS
from docrepo.ui.style import style_sheet
from docrepo.ui.window_kinds import dress, title as window_title
from docrepo.ui.toast import Toast
from docrepo.ui.work_host import WorkHost
from docrepo.ui.workspace import Workspace

if TYPE_CHECKING:
    from PySide6.QtWidgets import QMenu

    from docrepo.save import SaveResult
    from docrepo.ui.browse_window import BrowseWindow

log = logging.getLogger(__name__)

#: One size and place for every task's work window (decision 967), as Find files keeps one, in docs.db's ``app_state``.
GEOMETRY_KEY = "work_window_geometry"
#: Its size the first time (decision 967).
FIRST_SIZE = (1280, 860)
#: How far down and right a window opened while another is open sits from the last one opened (decision 967).
OFFSET = 32
#: The letters that act on its task, as the browse window's do on its selection (decision 968), and what each does there
#: (``BrowseWindow.capture_for``).
LETTERS = (("N", "note"), ("T", "new_task"), ("U", "update"), ("A", "agenda"), ("E", "edit"), ("D", "today"),
           ("M", "meeting"), ("O", "find_files"),
           ("G", "agent"))  # Agent action… (release 5.318, decision 1550)
#: What a work window's line says as it opens, after what it gathered (decision 1007's status text).
CLOSES = "Esc closes it."


class WindowHost(WorkHost):
    """The work window's host (decision 1006): its own line and Undo, its menus and dialogs over it, its keys' task, and
    the browse window brought forward for a page there."""

    def __init__(self, window: WorkWindow) -> None:
        self.window = window
        self.browse = window.browse

    def say(self, text: str, error: bool = False) -> None:
        self.window.say(text, error)

    def say_undo(self, text: str, undo: Callable[[], None]) -> None:
        self.window.say_undo(text, undo)

    def do(self, change: Callable[[], object]) -> object | None:
        return self.browse._do(change, say=self.say)  # the change's words on this window's line

    def ask_text(self, title: str, label: str, text: str) -> str | None:
        return self.window.ask_text(title, label, text)

    def run_menu(self, menu: QMenu, at: QPoint) -> None:
        self.browse.run_menu(menu, at)  # the one place menus are shown and waited for (tests replace it)

    def state_menu(self, task_id: str, at: QPoint) -> None:
        self.browse.popup_state_menu(task_id, at, tell=self.tell, parent=self.window)

    def later_menu(self, task_id: str, item_id: int | None, at: QPoint) -> None:
        self.browse.later_menu(task_id, item_id, at, tell=self.tell, parent=self.window)

    def acting(self, task_id: str) -> None:
        self.window.keys_task = task_id  # its own keys' task; the browse window's selection is never touched (968)

    def leave(self, said: str = "") -> None:
        if said:
            self.browse.say(said)
        self.window.close()

    def show_elsewhere(self, kind: str, target: str, block: str | None = None, said: str = "") -> None:
        b = self.browse
        m = b.model()
        if target not in (m.captures if kind == "capture" else m.tasks):
            return
        if not b.isVisible():
            b.show_browse()
        if block:
            b.go_to_block(target, block)
        elif kind == "capture":
            b.go_capture(target)
        else:
            b.go_task(target)
        bring_to_front(b)
        if said:
            b.say(said)

    def browse_forward(self) -> None:
        b = self.browse
        if not b.isVisible():
            b.show_browse()
        bring_to_front(b)

    def cards(self) -> BrowseCards:
        return self.window.cards

    def top(self) -> QWidget:
        return self.window


class WorkWindow(QWidget):
    """A task's work window (decision 1006): its ``workspace``, the host it speaks through, its own line and keys."""

    def __init__(self, browse: BrowseWindow, task_id: str) -> None:
        super().__init__(None, Qt.WindowType.Window)
        self.browse = browse
        self.task_id = task_id
        #: The task its keys act on (decision 968): the workspace's acting task, told as it draws (``WindowHost.acting``).
        self.keys_task = task_id
        self.setObjectName("browse")  # the app's sheet, as Find files' (the browse window's grey frame is its own)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setStyleSheet(style_sheet())
        dress(self, "work")
        #: Asks for a line of text, over this window. Tests replace it.
        self.ask_text: Callable[[str, str, str], str | None] = lambda title, label, text: confirm.ask_text(self, title, label, text)
        self.host = WindowHost(self)
        self.cards = BrowseCards(browse, window=self)  # the card on its chain's tiles, armed while it's active (1006)
        self.workspace = Workspace(browse, self.host)
        w = self.workspace
        w.here = w.picked = task_id
        # The project's notes first (release 5.202, decisions 897 and 900), or what the owner picked for this task since.
        w.mode = db.get_state(browse.conn, ws.NOTES_KEY + task_id) or ws.DEFAULT_NOTES
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(w)
        # Its own message line and Undo (decision 1006): the browse window's toast, at its foot.
        self.toast = Toast(self)
        self.status = self.toast.label
        self._undo: Callable[[], None] | None = None
        self.toast.undo.clicked.connect(self._undo_clicked)
        self.toast.closed.connect(lambda: setattr(self, "_undo", None))
        #: The toast's second button's action, as the browse window's (release 5.295: Show in File Explorer).
        self._extra: Callable[[], None] | None = None
        self.toast.extra_clicked.connect(self._extra_clicked)
        self._closing = False
        self._palette: CommandPalette | None = None
        self._keys()

    # ---- its line (decision 1006) ----
    def say(self, text: str, error: bool = False) -> None:
        """A message at the window's foot for a few seconds; an error stays until it's dismissed or the next thing is said."""
        self._undo = None
        self._extra = None
        self.toast.say(text, error=error)

    def say_undo(self, text: str, undo: Callable[[], None]) -> None:
        """A message with Undo on it, for ten seconds."""
        self.toast.say(text, undo=True, ms=UNDO_MS)
        self._undo = undo

    def say_two(self, text: str, undo: Callable[[], None] | None, extra: str, action: Callable[[], None]) -> None:
        """A message with Undo (when ``undo``) and a second button, ``extra`` its words, for Undo's ten seconds, as the
        browse window's ``say_two`` (release 5.295: a handover folder's Show in File Explorer)."""
        self.toast.say(text, undo=undo is not None, ms=UNDO_MS, extra=extra)
        self._undo = undo
        self._extra = action

    def _extra_clicked(self) -> None:
        action, self._extra = self._extra, None
        if action is not None:
            action()

    def _undo_clicked(self) -> None:
        if self._undo is not None:
            undo, self._undo = self._undo, None
            undo()

    # ---- drawing ----
    def redraw(self) -> None:
        """Drawn again from the model, its title the task's as it is now; closed, saying so, when the task's discarded."""
        if self._closing:
            return
        self.workspace.render()
        if not self._closing:
            self._title()

    def _title(self) -> None:
        t = self.browse.model().tasks.get(self.task_id)
        if t is not None and self.windowTitle() != (name := window_title("work", t.title)):
            self.setWindowTitle(name)  # the taskbar and Alt+Tab name it by its kind and its task (decisions 1006 and 1595)

    # ---- where it opens (decision 967) ----
    def place(self, last: WorkWindow | None) -> None:
        """Its size and place: as the last work window closed left them, else 1280 × 860 centred on the monitor the pointer
        is on; 32 px down and right of ``last``, the last one opened, when that's still open."""
        saved = db.get_state(self.browse.conn, GEOMETRY_KEY)
        if not (saved and self.restoreGeometry(QByteArray.fromHex(saved.encode("ascii")))):
            area = _screen_area(QCursor.pos())
            self.resize(min(FIRST_SIZE[0], area.width()), min(FIRST_SIZE[1], area.height()))
            # Centred, as wide as its bar needs at least; never off the monitor's left or top edge.
            size = self._size()
            self.move(area.x() + max(0, (area.width() - size.width()) // 2), area.y() + max(0, (area.height() - size.height()) // 2))
        if last is not None and not (last.windowState() & Qt.WindowState.WindowMaximized):
            at = last.pos() + QPoint(OFFSET, OFFSET)
            area = _screen_area(last.geometry().center())
            if not area.contains(QRect(at, self._size())):  # off the monitor's edge: back to its top left
                at = area.topLeft() + QPoint(OFFSET, OFFSET)
            self.move(at)

    def _size(self) -> QSize:
        """The size it'll have once shown: its own, but never less than its content needs."""
        return self.size().expandedTo(self.minimumSizeHint())

    def keep_geometry(self) -> None:
        try:
            # app_state only, which no Model reads: the shared Model is kept (release 5.309), so the next hotkey reads nothing
            self.browse.ctx.keep_state(GEOMETRY_KEY, bytes(self.saveGeometry().toHex()).decode("ascii"))
        except Exception as e:  # noqa: BLE001 - a size that isn't kept never stops the window closing
            log.warning("work window: its size wasn't kept: %s", type(e).__name__)

    # ---- closing (decision 1008) ----
    def closeEvent(self, event) -> None:  # noqa: N802 - Qt's name
        """Esc, Ctrl+W or the title bar: its notes saved, its size and place kept, and it's dropped."""
        if not self._closing:
            self._closing = True
            self.cards.hide()
            try:
                self.workspace.pane.notes.save_now()
            finally:
                self.keep_geometry()
                self.browse.work_window_closed(self.task_id, self)
        super().closeEvent(event)

    # ---- its keys (decision 968) ----
    def _keys(self) -> None:
        for keys, mode in LETTERS:
            QShortcut(QKeySequence(keys), self, lambda mode=mode: self.letter(mode))
        for keys, run in (("W", self.work_key), ("Shift+W", self.add_key), ("Ctrl+K", self.open_palette), ("Ctrl+W", self.close),
                          ("F1", self.show_keys), ("F5", self.browse.read_again), ("Ctrl+F", self.find),
                          ("Ctrl+Shift+F", self.search_everything)):
            QShortcut(QKeySequence(keys), self, run)

    def task(self) -> str | None:
        """The task its keys act on, while it's there: the workspace's acting task (684)."""
        t = self.browse.model().tasks.get(self.keys_task)
        return t.id if t is not None and not t.discarded else None

    def letter(self, mode: str) -> None:
        """N, T, U, A, E, D, M, O or G: the browse window's action for that letter (``capture_for``), on this window's task,
        its words on this window's line. Not while typing in a box."""
        task = self.task()
        if task is None or self.browse._typing():
            return
        self.browse.capture_for(task, mode, say=self.say, parent=self)

    def work_key(self) -> None:
        """W: Work on it for its task, which becomes the task you're working on; a subtask being edited here opens in its
        own work window (968)."""
        task = self.task()
        if task is None or self.browse._typing():
            return
        from docrepo.ui import current_ui

        current_ui.work_on(self.browse, task)

    def add_key(self) -> None:
        """Shift+W: Add to Now for its task, said on this window's line too (release 5.219, decision 949)."""
        task = self.task()
        if task is None or self.browse._typing():
            return
        from docrepo.ui import current_ui

        current_ui.add_to_now(self.browse, task, tell=self.host.tell)

    def find(self) -> None:
        """Ctrl+F: the page shown's filter box (decision 968; since release 5.275, decision 1317, a page's own, Files' on
        Notes)."""
        self.workspace.find()

    def search_everything(self) -> None:
        """Ctrl+Shift+F: the browse window forward with Search everything, as Find files' search does (decision 968)."""
        from docrepo.ui.search_scope import open_search

        self.host.browse_forward()
        open_search(self.browse.search_box)

    def show_keys(self) -> None:
        """F1: every key, over this window."""
        from docrepo.ui.keymap import KeyMapDialog

        self.browse.run_dialog(KeyMapDialog(self, self.browse.ctx.settings.hotkey))

    # ---- Ctrl+K (decision 968) ----
    def palette_commands(self) -> list[Command]:
        """The browse window's palette, given this window's task: its Task commands with a letter do what that letter does
        here; a view brings the browse window forward at it; Find in this view and Show or hide the views are the browse
        window's, so they're left out; Search everything and Keys are this window's own."""
        letters = dict(LETTERS)
        out: list[Command] = []
        for c in self.browse.palette_for(self.task()):
            if c.group == "Task" and c.key in letters:
                c = replace(c, run=lambda mode=letters[c.key]: self.letter(mode))
            elif c.group == "View":
                c = replace(c, run=lambda run=c.run: (run(), self.host.browse_forward()))
            elif c.key in ("Ctrl+F", "Ctrl+B"):
                continue
            elif c.key == "Ctrl+Shift+F":
                c = replace(c, run=self.search_everything)
            elif c.key == "F1":
                c = replace(c, run=self.show_keys)
            out.append(c)
        out += [Command("", "Filter this page", self.find, "Ctrl+F"), Command("", "Close this work window", self.close, "Ctrl+W")]
        return out

    def open_palette(self) -> None:
        self._palette = CommandPalette(self, self.palette_commands())
        self._palette.open_over(self)


def _screen_area(at: QPoint) -> QRect:
    """The available area of the monitor at ``at``, else the main one's."""
    screen = QGuiApplication.screenAt(at) or QGuiApplication.primaryScreen()
    return screen.availableGeometry()


def saved_on(browse: BrowseWindow, result: SaveResult) -> list[WorkWindow]:
    """The open work windows a capture window's save was on (``BrowseWindow.capture_saved``): those whose task, or the
    subtask being edited in them, it noted on, updated, picked or made a task or a meeting under."""
    m = browse.model()
    touched = {x for x in (result.created_task, result.updated_task, result.picked_task, result.noted_on, result.meeting) if x}
    for made in (result.created_task, result.meeting):
        if made and made in m.tasks:
            touched.update(m.parents_of(made))
    return [win for win in browse.work_windows.values() if touched & {win.task_id, win.keys_task}]


def open_work_window(browse: BrowseWindow, task_id: str) -> WorkWindow | None:
    """A task's work window (decisions 965 and 966): brought forward when it's open, else made where it was last left
    (967), drawn and brought forward, with what it gathered on its line. None for a task that's gone or discarded. The
    browse window is left as it is, shown or hidden (1008)."""
    m = browse.model()
    t = m.tasks.get(task_id)
    if t is None or t.discarded:
        return None
    usage_count.step("work.open")  # release 5.322
    windows = browse.work_windows
    win = windows.get(task_id)
    if win is not None:
        windows[task_id] = windows.pop(task_id)  # the last one opened now
        bring_to_front(win)
        return win
    browse.save_open_notes()  # another window's typing on the same page is kept first
    last = next(reversed(windows.values()), None)
    win = WorkWindow(browse, task_id)
    windows[task_id] = win
    win.place(last)
    win.redraw()
    win.workspace.pane.verticalScrollBar().setValue(0)
    bring_to_front(win)
    win.workspace.setFocus(Qt.FocusReason.OtherFocusReason)
    win.say(f"{ws.gathered_words(m, task_id, win.workspace.state.stop_at_projects)} {CLOSES}")
    return win
