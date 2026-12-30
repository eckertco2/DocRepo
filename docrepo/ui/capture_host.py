"""Several capture windows, up to four (release 5.253, the design workspace's ``docs/mods/group-c-2026-12-03-plan.md``,
decisions 1155 to 1160; round 7's decisions 333 and 334 change below four, at the owner's yes).

``CaptureHost`` keeps the capture windows and decides which one a command takes. The browse window makes it around the
capture window it's given (``BrowseWindow.capture_host``), so the app, the wheels, the tray and every list reach the
windows through it.

- **Window 1** is the one capture window there always was, made at start-up: it owns every global hotkey's handle and the
  title "Capture", and it's never deleted. **Windows 2 to 4** are made
  on first need, titled "Capture 2" and on, and only hidden after, never deleted, so an Undo or a drop can always
  reach the window it opened (1157).
- **Which window a command takes** (1156), in this order: an Update, or a discussion or meeting, for a task whose Update
  or meeting capture is open already brings that window forward as it is (1159, so two windows never write one task's
  fields over each other); else the last-used window, when it holds nothing; else a hidden window holding nothing; else a
  new window, while there are fewer than four; at four, the last-used window's capture goes to Drafts and the command
  starts there, as the one window always did, its footer saying so (1155). A command is what starts a capture afresh
  (``capture_window.is_command``); any other open (the main hotkey, a type's hotkey, ``keep``) is the last-used window's.
- **The last-used window** (1157): the one most recently shown or activated, window 1 until another is used. Note, New
  task, Update and Agenda, the quick task, Pin, the Outlook email hotkey, the main hotkey, the Capture wheel's selection
  and Ctrl+K, and the tray's Drafts… act on it.
- **Drafts across windows** (1158): every open window's draft is left out of every Drafts list (``draft_ids``); a draft
  another window holds is brought forward there rather than opened twice (``holding``); each window's Drafts count
  follows any window's filing, saving or discarding (``drafts_changed``); the old draft files move in once, as the host
  is made at start-up; quit keeps every window's draft (``keep_all``).
- **Every window hears every save** (1159): each window's ``saved`` goes to the browse window, and the others drop their
  cached names, so a task made in one window is in the others' ``#`` lists.
- **Where they open** (1160): a window shown while another is on screen opens 32 px down and right of the last one shown,
  within the screen, as the work windows do (decision 967); one already on screen stays where it is; with none on screen
  it opens as the one window did, centred near the top of the screen the pointer is on (``where``). Each pinned window
  stacks up from the bottom right (``PinWindow.place``). All stay on top.
"""
from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QPoint, QRect, QSize
from PySide6.QtGui import QGuiApplication

from docrepo import drafts
from docrepo.ui.capture_window import CaptureWindow, is_command
from docrepo.ui.front import bring_to_front
from docrepo.ui.window_kinds import title as window_title

if TYPE_CHECKING:
    from docrepo.ui.browse_window import BrowseWindow
    from docrepo.ui.context import AppContext

log = logging.getLogger(__name__)

#: Up to four capture windows (decision 1155).
LIMIT = 4
#: How far down and right a window opened beside another sits from the last one shown (decision 1160, as decision 967's).
OFFSET = 32
#: Window 1's title; the others add their number (release 5.323, decision 1595).
TITLE = window_title("capture")


def on_screen(w: CaptureWindow) -> bool:
    """Whether a capture window is open: shown in full, or pinned and its small window shown."""
    return w.isVisible() or (w.pinned and w.pin_window is not None and w.pin_window.isVisible())


class CaptureHost:
    """The capture windows (decision 1155): ``windows``, window 1 first, at most ``LIMIT``; ``last``, the last-used one."""

    LIMIT = LIMIT

    def __init__(self, ctx: AppContext, first: CaptureWindow, browse: BrowseWindow | None = None) -> None:
        self.ctx = ctx
        self.browse = browse
        self.windows: list[CaptureWindow] = []
        #: The last-used window (decision 1157): the one most recently shown or activated.
        self.last = first
        #: The windows in the order they were last shown, the last one last: a new one cascades from it (decision 1160).
        self._shown: list[CaptureWindow] = []
        #: What each window's main hotkey badge says: the hotkey, or that hotkeys are paused; a window made later says it too.
        self._hotkey_words: str | None = None
        #: How long each window past the first took to make, in milliseconds (the release's timing).
        self.made_ms: list[float] = []
        # Release 5.8's and 5.41's draft files move into Drafts once, at start-up, not as each window is made (1158).
        drafts.move_old_drafts(ctx.fs, ctx.data_root, ctx.now())
        self._adopt(first)
        self.drafts_changed()

    # ---- the windows ----
    def _adopt(self, w: CaptureWindow) -> None:
        """A window joins: it reaches the host, its saves reach the browse window and the other windows."""
        w.host = self
        self.windows.append(w)
        if self.browse is not None:
            w.saved.connect(self.browse.capture_saved)
        w.saved.connect(lambda result, w=w: self._saved(w, result))

    def make(self) -> CaptureWindow:
        """Window 2, 3 or 4, made on first need (decision 1157), titled by its number and wired as window 1 is."""
        started = time.perf_counter()
        w = CaptureWindow(self.ctx)
        w.setWindowTitle(f"{TITLE} {len(self.windows) + 1}")
        self._adopt(w)
        if self._hotkey_words is not None:
            w.hotkey_label.setText(self._hotkey_words)
        w._sync_drafts()
        took = (time.perf_counter() - started) * 1000
        self.made_ms.append(took)
        log.info("capture window %d made in %.0f ms", len(self.windows), took)
        return w

    def each(self, run: Callable[[CaptureWindow], Any]) -> None:
        """``run`` on every window: a settings change, the links' lists, the hotkey's words."""
        for w in self.windows:
            run(w)

    def set_hotkey_words(self, words: str) -> None:
        """Each window's main hotkey badge: the hotkey, or "Hotkeys paused"; a window made later says it too."""
        self._hotkey_words = words
        self.each(lambda w: w.hotkey_label.setText(words))

    # ---- the last-used window (decision 1157) ----
    def used(self, w: CaptureWindow) -> None:
        """``w`` was activated, pinned or shown: it's the last-used window now."""
        if w in self.windows:
            self.last = w

    def shown(self, w: CaptureWindow) -> None:
        """``w`` was shown: the last-used window, and the one a new window cascades from (1160)."""
        self.used(w)
        if w in self._shown:
            self._shown.remove(w)
        self._shown.append(w)

    # ---- which window a command takes (decision 1156) ----
    def open(self, **options: Any) -> CaptureWindow:
        """``show_capture(**options)`` in the window decision 1156 picks; returns that window. An open that isn't a command
        (the main hotkey's show, a type's hotkey, ``keep``, the mods log) is the last-used window's, as it is."""
        if not is_command(options):
            w = self.last
            w.show_capture(**options)
            return w
        same = self._same_task(options)
        if same is not None:
            if same.holds_draft():
                self.forward(same)  # as it is: what's typed there stays, and the command adds nothing (1159)
            else:
                same.show_capture(**options)
            return same
        w = self._free()
        w.show_capture(**options)  # at four, the last-used one's capture goes to Drafts first, its footer saying so (1155)
        return w

    def blank(self, mode: str | None = None) -> CaptureWindow:
        """The Capture wheel's blank capture: an empty window, by 1156's order; at four the last-used one, its capture to
        Drafts first (``CaptureWindow.open_blank``)."""
        w = self._free()
        w.open_blank(mode)
        return w

    def _same_task(self, options: dict[str, Any]) -> CaptureWindow | None:
        """Step 1 (1159): an Update command for a task that's a window's home, an update used there or asked for (release
        5.337, decision 1688), or a discussion or meeting command for
        a task whose meeting capture is open, finds that window. A meeting going under tasks to make isn't the meeting of the
        task their chain ends on (release 5.328, ``CaptureWindow.meeting_task``)."""
        task = options.get("task")
        if not task or options.get("from_capture"):
            return None
        meeting = bool(options.get("meeting"))
        if not meeting and options.get("mode") != "update":
            return None
        for w in self.windows:
            if on_screen(w) and (w.meeting_on and w.meeting_task() == task if meeting
                                 else w.task == task and w._home_there() and (w.asked == "update" or "update" in w.types)):
                return w
        return None

    def _free(self) -> CaptureWindow:
        """Steps 2 to 5: the last-used window when it holds nothing, shown or hidden; a hidden window holding nothing; a new
        window while there are fewer than four; at four, the last-used window."""
        if not self.last.holds_draft():
            return self.last
        hidden = next((w for w in self.windows if not on_screen(w) and not w.holds_draft()), None)
        if hidden is not None:
            return hidden
        if len(self.windows) < self.LIMIT:
            return self.make()
        return self.last

    def forward(self, w: CaptureWindow) -> None:
        """``w`` brought forward as it is: its pinned window when it's pinned, else the full window."""
        if w.pinned and w.pin_window is not None and w.pin_window.isVisible():
            bring_to_front(w.pin_window)
            self.used(w)
        else:
            w.show_capture(keep=True)

    # ---- the hotkeys' and the wheels' ways in, on the last-used window (decision 1157) ----
    def with_hotkey(self, kind: str) -> None:
        """A capture type's hotkey: Note, New task, Update or Agenda, on the last-used window, keeping what it holds."""
        self.last.open_with_hotkey(kind)

    def quick_task(self) -> None:
        """Ctrl+Shift+D's command, and the wheels' quick task, on the last-used window."""
        self.last.open_quick_task()

    def toggle(self) -> None:
        """The main hotkey: the last-used window shown, or hidden when it's the active window; a pinned one back in full."""
        w = self.last
        if w.pinned:
            w.unpin()
        elif w.isVisible() and w.isActiveWindow():
            w.hide()
        else:
            w.show_capture()

    # ---- where they open (decision 1160) ----
    def where(self, w: CaptureWindow, size: QSize) -> QPoint | None:
        """Where ``w`` opens, ``size`` big: where it is, when it's on screen beside another; 32 px down and right of the last
        one shown, within its screen, when it's shown beside another; None, with no other on screen, for the one window's
        place (centred near the top of the pointer's screen)."""
        others = [x for x in self._shown if x is not w and x.isVisible()]
        if not others:
            return None
        if w.isVisible():
            return w.pos()
        last = others[-1]
        at = last.pos() + QPoint(OFFSET, OFFSET)
        screen = QGuiApplication.screenAt(last.geometry().center()) or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        if not area.contains(QRect(at, size)):  # off the screen's edge: back to its top left
            at = area.topLeft() + QPoint(OFFSET, OFFSET)
        return at

    # ---- Drafts across windows (decision 1158) ----
    def draft_ids(self) -> set[str]:
        """Every open window's draft: left out of every Drafts list."""
        return {w.draft_id for w in self.windows if w.draft_id}

    def holding(self, draft_id: str) -> CaptureWindow | None:
        """The window that holds ``draft_id``, if one does."""
        return next((w for w in self.windows if w.draft_id == draft_id), None)

    def drafts_changed(self) -> None:
        """A window filed, saved, opened or discarded a draft: every window's Drafts count follows."""
        self.each(lambda w: w._sync_drafts())

    def keep_all(self) -> None:
        """Quit: every window's capture waits in Drafts for the next start (release 5.77)."""
        self.each(lambda w: w.keep_draft(closing=True))

    # ---- saves (decision 1159) ----
    def _saved(self, source: CaptureWindow, _result: object) -> None:
        """A window saved: the others' ``#`` lists read the tasks again, and every Drafts count follows."""
        for w in self.windows:
            if w is not source:
                w._names = None
        self.drafts_changed()
