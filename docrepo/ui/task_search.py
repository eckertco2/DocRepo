"""Task search (release 5.42, decision 213): the task picker itself, opened on its own at the centre of the monitor, with the
cursor in its box, so it's the same list as a parent's: Recent, the tree, then matches with their paths as you type. Since
release 5.103 that's the `#` list's rows, matching and levels: Right goes into a task's subtasks and Left back out.

A popup opened from no window can't take the keyboard, because Windows gives it to the active window of the program. So a
tiny window of DocRepo's own is shown and activated first, and the picker opens from that: it's a host and nothing else.
Enter opens the task as Settings' Open a task in says, its work window to start, or its page (Shift the other), and
Ctrl+Enter its Find files (release 5.258, the design workspace's docs/mods/task-search-open-plan.md, decision 1163, which
supersedes decision 213 as release 5.43.1 changed it: Enter opened Find files, the Task view until release 5.98). A wheel
slot's ``then`` of ``find_files`` swaps them. Unlike when picking a parent, it also finds closed tasks, marked as closed,
since you browse those too.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QWidget

from docrepo.ui.style import style_sheet
from docrepo.ui.task_picker import TaskPicker

if TYPE_CHECKING:
    from docrepo.app import CaptureApp

WIDTH = 460
#: A slot's ``then`` by its old names: the Task view became Find files (release 5.98), and "page" opened the task as
#: Settings says since release 5.174, so it's "task" (release 5.258).
OLD_THEN = {"task_view": "find_files", "page": "task"}


def hint(then: str, open_tasks_in: str) -> str:
    """The line under the box: what Enter does and what Ctrl+Enter does, the task named as Settings' Open a task in opens it."""
    task = "its page" if open_tasks_in == "page" else "its work window"
    return (f"Enter opens its Find files; Ctrl+Enter {task}" if then == "find_files"
            else f"Enter opens {task}; Ctrl+Enter its Find files")


class TaskSearch(QWidget):
    """The host window, and the picker that opens from it."""

    def __init__(self, app: CaptureApp) -> None:
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.app = app
        self.then = "task"
        self.setFixedSize(1, 1)
        self.setObjectName("capture")
        self.setStyleSheet(style_sheet())
        self.picker = TaskPicker(self, app.ctx.model, none_entry=None)
        self.picker.setMinimumWidth(WIDTH)
        self.picker.closed_too = True
        self.picker.no_match = self._search_everything
        self.picker.picked.connect(self._picked)
        self.picker.aboutToHide.connect(lambda: QTimer.singleShot(0, self._hidden))
        self._chose = False

    def open_it(self, then: str, screen) -> None:
        self.then = OLD_THEN.get(then, then)
        self.picker.hint = hint(self.then, self.app.ctx.settings.open_tasks_in)
        self._chose = False
        area = screen.availableGeometry()
        at = QPoint(area.x() + (area.width() - WIDTH) // 2, area.y() + area.height() // 6)
        self.move(at)
        self.show()
        self.raise_()
        self.activateWindow()
        self.picker.popup(at)
        self.picker.search.setFocus()

    def _hidden(self) -> None:
        """Just after the menu closes, so what it picked has already opened while this window held the foreground."""
        if not self._chose:
            self.app.wheels.give_back()
        self.hide()

    def _picked(self, task_id: str | None) -> None:
        if task_id is None:
            return
        self._chose = True
        held = self.picker.modifiers | QGuiApplication.keyboardModifiers()  # Ctrl with Enter, or with a click
        self.open_task(task_id, bool(held & Qt.KeyboardModifier.ControlModifier), bool(held & Qt.KeyboardModifier.ShiftModifier))

    def open_task(self, task_id: str, other: bool = False, shift: bool = False) -> None:
        """The chosen task: as the wheel's slot says, its task to start (release 5.258, decision 1163), or the other way with
        Ctrl. A task opened (not its files) opens as Settings' Open a task in says, or the other way with Shift (release 5.174,
        decision 815)."""
        if (self.then == "find_files") != other:
            self.app.browse.open_task_view(task_id)
        else:
            from docrepo.ui import task_open

            task_open.open_task(self.app.browse, task_id, other=shift)

    def _search_everything(self, text: str) -> None:
        """Nothing matched: what was typed carries to Search everything."""
        self._chose = True
        self.app.show_browse()
        self.app.browse.search_box.setText(text)
        self.app.browse.search_box.setFocus()
