"""The Today side panel's selected row (release 5.327, the design workspace's docs/mods/email-notes-2026-12-29-plan.md,
decisions 1612 and 1613): which rows a click or the arrow keys select, how the selection is found again after a redraw, and
what the keys do to it.

A task's row can be selected under Now, in the bands, in Overdue and Next 7 days and in Done today; a note only in the
bands, by the arrow keys, as its click opens its detail. The selection is kept as what the row is (``Picked``), never its
place, so it follows its task when the list is drawn again, moved, or the task goes from one part of the panel to another.

The letters are a work window's (``work_window.LETTERS``), done by the same code, ``BrowseWindow.capture_for``; W, Shift+W,
M and G are the panel's own calls to the tile menu's lines, as they were before."""
from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple

from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QAbstractButton, QWidget

from docrepo.ui import current_ui

if TYPE_CHECKING:
    from docrepo.ui.today_panel import TodayPanel, _EdgeFrame

NOW, TODAY, DUE, DONE = "now", "today", "due", "done"
_NONE = Qt.KeyboardModifier.NoModifier


class Picked(NamedTuple):
    """The row selected, as what it is: its part of the panel, its Today item (None off Today), its task (None for a note)
    and its words, which tell a task's key dates in Overdue and Next 7 days apart."""

    part: str
    item_id: int | None
    task_id: str | None
    words: str = ""


def picked_of(row: _EdgeFrame) -> Picked:
    return Picked(row.part, getattr(row, "item_id", None), row.task_id, row.title if row.part == DUE else "")


def rows(panel: TodayPanel) -> list[_EdgeFrame]:
    """The rows the arrow keys go through, from the top: Now's, the bands', and, while they show (widened), Overdue's, Next
    7 days' and Done today's tasks."""
    more = [w for w in panel.extras if getattr(w, "part", "") in (DUE, DONE) and w.task_id] if panel.hover.wide else []
    return [*panel.now_rows, *panel.rows, *more]


def row_of(panel: TodayPanel, picked: Picked | None) -> _EdgeFrame | None:
    """The row ``picked`` is, as the panel is drawn now."""
    return None if picked is None else next((r for r in rows(panel) if picked_of(r) == picked), None)


def after_redraw(panel: TodayPanel, picked: Picked | None) -> Picked | None:
    """The selection once the rows are made again: the same row, else its Today item's or its task's row wherever it is now
    (Now, the bands, then the two sections), else none. While the panel is narrow a row in a section that's out of sight
    keeps the selection, for when it's widened."""
    if picked is None:
        return None
    every = [*panel.now_rows, *panel.rows, *(w for w in panel.extras if getattr(w, "part", ""))]
    found = [picked_of(r) for r in every]
    return next((p for p in found if p == picked),
                next((p for p in found if picked.item_id is not None and p.item_id == picked.item_id),
                     next((p for p in found if picked.task_id and p.task_id == picked.task_id), None)))


def takes_click(panel: TodayPanel, child: QWidget | None, at: QPoint) -> bool:
    """Whether a left click at ``at``, a point on the screen, lands on a task's row itself, which takes the keyboard: never on
    its circle or one of its links, nor on a note's row, a heading, a fold or anything else."""
    w = child
    while w is not None and w is not panel:
        if isinstance(w, QAbstractButton):
            return False
        if getattr(w, "part", ""):
            tile = getattr(w, "tile", None)
            on_circle = tile is not None and tile.circle and tile.circle_rect().contains(tile.mapFromGlobal(at))
            return bool(w.task_id) and not on_circle
        w = w.parentWidget()
    return False


def act(panel: TodayPanel, row: _EdgeFrame, key: int, mods: Qt.KeyboardModifier) -> bool:
    """A key on the selected row. False when it isn't one of its keys, or makes no sense there: Space, Delete and Alt+Up or
    Alt+Down need the task on Today, and Enter, Space, Delete and the letters no modifier held (Alt+Up and Alt+Down move a row under Now among Now's)."""
    on_list = row.part in (NOW, TODAY)
    if mods == Qt.KeyboardModifier.AltModifier and key in (Qt.Key.Key_Up, Qt.Key.Key_Down):
        to = "up" if key == Qt.Key.Key_Up else "down"
        if row.part == TODAY:  # the item itself, one place (release 5.148, decision 646)
            panel.move_item(row.item_id, to=to)
        elif row.part == NOW:
            with panel._drawn_once():
                current_ui.move_on_now(panel.browse, row.task_id, to=to)
            panel.refresh()
            panel.show_picked()
        return True
    if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and mods == _NONE:
        panel.open_detail(row.item_id if on_list else None, row.task_id)
        return True
    if key in (Qt.Key.Key_Space, Qt.Key.Key_Delete) and mods == _NONE:
        if on_list and row.item_id is not None:
            (panel.done if key == Qt.Key.Key_Space else panel.remove)(row.item_id)
        return True
    if row.part == DONE and key == Qt.Key.Key_D and mods == _NONE and not gone(panel, row.task_id):  # back on Today as it was, as its link does
        panel.put_back(row.item_id)
        return True
    return bool(row.task_id) and letter(panel, row.task_id, key, mods)


def gone(panel: TodayPanel, task_id: str | None) -> bool:
    """Whether the task isn't in the model, or is discarded."""
    task = panel._model().tasks.get(task_id) if task_id else None
    return task is None or task.discarded


def letter(panel: TodayPanel, task_id: str, key: int, mods: Qt.KeyboardModifier) -> bool:
    """A letter on a task: the same as in the browse tool and a work window. Nothing happens on a task that's missing or
    discarded. False when the key isn't one."""
    from docrepo.ui.work_window import LETTERS  # it uses the browse window's modules, loaded by now

    is_one = mods == _NONE and (key in (Qt.Key.Key_M, Qt.Key.Key_G) or any(ord(keys) == key for keys, _mode in LETTERS))
    if (is_one or (key == Qt.Key.Key_W and mods in (_NONE, Qt.KeyboardModifier.ShiftModifier))) and gone(panel, task_id):
        return True
    if key == Qt.Key.Key_W and mods in (_NONE, Qt.KeyboardModifier.ShiftModifier):
        (panel.work_on if mods == _NONE else panel.add_to_now)(task_id)  # decisions 884 and 949
        return True
    if mods != _NONE:
        return False
    if key == Qt.Key.Key_M:
        panel.discuss(task_id)  # the tile menu's: a new discussion under a task that isn't a meeting (decision 1069)
        return True
    if key == Qt.Key.Key_G:
        panel.agent_action(task_id)
        return True
    mode = next((mode for keys, mode in LETTERS if ord(keys) == key), None)
    if mode is None:
        return False
    panel.browse.capture_for(task_id, mode, say=lambda text, error=False: panel.tell_state(text, None), parent=panel)
    return True
