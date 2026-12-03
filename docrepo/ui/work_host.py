"""The window a workspace sits in (release 5.226, the design workspace's ``docs/mods/work-window-plan.md``, decisions 969 and
1004): what must belong to that window, apart from the app's services, which the workspace still takes from the browse
window (its model, ``ctx``, ``conn``, pages, dates, the capture window, Quick edit, Edit task, Find files, T-mails, the tile
and row menus, links it doesn't handle and the notes' loading and wiring), as Find files' windows do.

``WorkHost`` says what a host gives a ``Workspace``; ``BrowseHost`` is the one host in release 5.226, doing each exactly
as the browse window did before, so nothing the owner sees changed. Release 5.227's work window has a host of its own
(its message line, its menus and dialogs, its keys' task), and the workspace is written against this class only.

- ``say(text, error=False)`` and ``say_undo(text, undo)``: the window's message line, and Undo's toast on it.
- ``do(change)``: a change made (``BrowseWindow._do``: the change, the read again, the windows drawn again), its words
  said through this host's line; the change's result, or None when it wasn't allowed (said why).
- ``ask_text(title, label, text)``: a line typed in a small dialog, over this window; None when cancelled.
- ``run_menu(menu, at)``: a menu shown at a point on the screen, waited for. ``state_menu(task_id, at)`` and
  ``later_menu(task_id, item_id, at)``: a task's state menu and Today's Later menu, from this window.
- ``acting(task_id)``: the task the window's keys act on (N, T, U, A, E, D, M, O, W, Shift+W and Ctrl+K's Task
  commands), told each time the workspace draws.
- ``leave()``: the workspace goes from this window, its notes kept (Esc, Task page, its task gone).
- ``show_elsewhere(kind, target, block=None)``: a task's page (``kind`` "task") or a capture's ("capture") shown in the
  browse window, at a capture's block on the task's notes with ``block``; the workspace goes from the browse window first.
- ``top()``: the window itself, for a dialog's parent and the task card's owner.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QMenu, QWidget

    from docrepo.ui.browse_window import BrowseWindow


class WorkHost:
    """What a workspace's window gives it (decision 1004). Each method is the window's own; a host is made for one
    workspace and lives as long as it does."""

    def say(self, text: str, error: bool = False) -> None:
        """A message on the window's line; ``error`` keeps it until it's dismissed or the next thing is said."""
        raise NotImplementedError

    def say_undo(self, text: str, undo: Callable[[], None]) -> None:
        """A message with Undo on it, for ten seconds; Undo calls ``undo``."""
        raise NotImplementedError

    def do(self, change: Callable[[], object]) -> object | None:
        """``change`` made, docs.db read again and the windows drawn again, its words (an ``edits.Outcome``'s) said on
        this window's line; its result, or None when it wasn't allowed, saying why."""
        raise NotImplementedError

    def ask_text(self, title: str, label: str, text: str) -> str | None:
        """A line typed in a small dialog over this window, starting as ``text``; None when it's cancelled."""
        raise NotImplementedError

    def run_menu(self, menu: QMenu, at: QPoint) -> None:
        """``menu`` shown at ``at`` (on the screen), and waited for."""
        raise NotImplementedError

    def state_menu(self, task_id: str, at: QPoint) -> None:
        """The task's state menu at ``at``, from this window: a tile's circle, the status card's state."""
        raise NotImplementedError

    def later_menu(self, task_id: str, item_id: int | None, at: QPoint) -> None:
        """Today's Later menu for the task (its Today item's ``item_id``, or None) at ``at``, from this window."""
        raise NotImplementedError

    def acting(self, task_id: str) -> None:
        """``task_id`` is the task the window's keys act on now."""
        raise NotImplementedError

    def leave(self) -> None:
        """The workspace goes from this window, its notes kept. Nothing's drawn: the caller does."""
        raise NotImplementedError

    def show_elsewhere(self, kind: str, target: str, block: str | None = None) -> None:
        """``target``'s page in the browse window: a task's (``kind`` "task"), at the block of capture ``block`` on its
        notes when given, or a capture's (``kind`` "capture"). Nothing happens for one that isn't there."""
        raise NotImplementedError

    def top(self) -> QWidget:
        """The window: a dialog's parent, the task card's owner."""
        raise NotImplementedError


class BrowseHost(WorkHost):
    """The workspace in the browse window, in the list's and the page's room (release 5.152, decision 682), as it was
    before release 5.226: each method is the browse window's own, looked up when it's called, so what a test puts in its
    place (``say``, ``run_menu``, ``ask_text``) is what's used."""

    def __init__(self, browse: BrowseWindow) -> None:
        self.browse = browse

    def say(self, text: str, error: bool = False) -> None:
        if error:
            self.browse.say(text, error=True)
        else:
            self.browse.say(text)

    def say_undo(self, text: str, undo: Callable[[], None]) -> None:
        self.browse.say_undo(text, undo)

    def do(self, change: Callable[[], object]) -> object | None:
        return self.browse._do(change)  # its words through ``browse.say``, which is this host's

    def ask_text(self, title: str, label: str, text: str) -> str | None:
        return self.browse.ask_text(title, label, text)

    def run_menu(self, menu: QMenu, at: QPoint) -> None:
        self.browse.run_menu(menu, at)

    def state_menu(self, task_id: str, at: QPoint) -> None:
        self.browse.popup_state_menu(task_id, at)

    def later_menu(self, task_id: str, item_id: int | None, at: QPoint) -> None:
        self.browse.later_menu(task_id, item_id, at)

    def acting(self, task_id: str) -> None:
        self.browse.sel = ("task", task_id)  # the browse window's letter keys and Ctrl+K act on its selection (release 5.152)

    def leave(self) -> None:
        from docrepo.ui import workspace as workspace_ui

        workspace_ui.leave(self.browse)

    def show_elsewhere(self, kind: str, target: str, block: str | None = None) -> None:
        b = self.browse
        m = b.model()
        if target not in (m.captures if kind == "capture" else m.tasks):
            return
        from docrepo.ui import workspace as workspace_ui

        workspace_ui.leave(b)  # first: the task's page may be selected already, under the workspace
        if block:
            b.go_to_block(target, block)
        elif kind == "capture":
            b.go_capture(target)
        else:
            b.go_task(target)

    def top(self) -> QWidget:
        return self.browse
