"""The window a workspace sits in (release 5.226, the design workspace's ``docs/mods/work-window-plan.md``, decisions 969 and
1004): what must belong to that window, apart from the app's services, which the workspace still takes from the browse
window (its model, ``ctx``, ``conn``, pages, dates, the capture window, Quick edit, Edit task, Find files, T-mails, the tile
and row menus, links it doesn't handle and the notes' loading and wiring), as Find files' windows do.

``WorkHost`` says what a host gives a ``Workspace``. Since release 5.227 (decisions 965 and 1006) the one host is the work
window's, ``docrepo.ui.work_window.WindowHost``: a task's workspace in a window of its own, beside the browse window. The
browse window's own host (``BrowseHost``, release 5.226) went with the workspace's place in the browse window.

- ``say(text, error=False)`` and ``say_undo(text, undo)``: the window's message line, and Undo's toast on it; ``tell(text,
  undo)`` is either, as Today's commands hand their words over.
- ``do(change)``: a change made (``BrowseWindow._do``: the change, the read again, the windows drawn again), its words
  said through this host's line; the change's result, or None when it wasn't allowed (said why).
- ``ask_text(title, label, text)``: a line typed in a small dialog, over this window; None when cancelled.
- ``run_menu(menu, at)``: a menu shown at a point on the screen, waited for. ``state_menu(task_id, at)`` and
  ``later_menu(task_id, item_id, at)``: a task's state menu and Today's Later menu, from this window.
- ``acting(task_id)``: the task the window's keys act on (N, T, U, A, E, D, M, O, W, Shift+W and Ctrl+K's Task
  commands), told each time the workspace draws.
- ``leave(said="")``: the workspace's window closes, its notes kept (Esc, its task gone); ``said`` goes on the browse
  window's line, where the owner is then.
- ``show_elsewhere(kind, target, block=None, said="")``: a task's page (``kind`` "task") or a capture's ("capture") shown
  in the browse window, brought forward, at a capture's block on the task's notes with ``block``, ``said`` on its line.
- ``browse_forward()``: the browse window shown and brought forward as it is, after one of its own links went to a page
  there.
- ``cards()``: the task card's controller for the window's tiles (``browse_cards.BrowseCards``).
- ``top()``: the window itself, for a dialog's parent and the task card's owner.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QMenu, QWidget

    from docrepo.ui.browse_cards import BrowseCards


class WorkHost:
    """What a workspace's window gives it (decision 1004). Each method is the window's own; a host is made for one
    workspace and lives as long as it does."""

    def say(self, text: str, error: bool = False) -> None:
        """A message on the window's line; ``error`` keeps it until it's dismissed or the next thing is said."""
        raise NotImplementedError

    def say_undo(self, text: str, undo: Callable[[], None]) -> None:
        """A message with Undo on it, for ten seconds; Undo calls ``undo``."""
        raise NotImplementedError

    def tell(self, text: str, undo: Callable[[], None] | None) -> None:
        """``say``, or ``say_undo`` when there's an ``undo``: how Today's commands (``close_today_item``, Later, a state
        picked) hand their words to a window other than the browse window."""
        if undo is not None:
            self.say_undo(text, undo)
        else:
            self.say(text)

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

    def leave(self, said: str = "") -> None:
        """The workspace's window closes, its notes kept, ``said`` on the browse window's line. Nothing's drawn: the
        caller does."""
        raise NotImplementedError

    def show_elsewhere(self, kind: str, target: str, block: str | None = None, said: str = "") -> None:
        """``target``'s page in the browse window, brought forward: a task's (``kind`` "task"), at the block of capture
        ``block`` on its notes when given, or a capture's (``kind`` "capture"), with ``said`` on its line. Nothing happens
        for one that isn't there."""
        raise NotImplementedError

    def browse_forward(self) -> None:
        """The browse window shown, if it was hidden, and brought forward, as it is."""
        raise NotImplementedError

    def cards(self) -> BrowseCards:
        """The task card's controller for this window's tiles: armed while this window is the active one."""
        raise NotImplementedError

    def top(self) -> QWidget:
        """The window: a dialog's parent, the task card's owner."""
        raise NotImplementedError
