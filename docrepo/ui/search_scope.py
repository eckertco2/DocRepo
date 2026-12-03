"""The # list in Search everything (release 5.108, decision 414): typing ``#`` in the search box lists tasks, as it does
in the content text, and a pick writes the task's whole name after the ``#``, so the search keeps to that task and what's
under it ("#Reactor impeller upgrade seal", ``docrepo.search.read``). Since release 5.121 (decision 450) the ``#`` comes
at the start of the words, after any filters ("type:links #Reactor impeller upgrade"); 5.108's "search" before it went.

It's the shared task list (``docrepo/ui/task_list.py``) with its rows, matching and levels: Up and Down move, Right lists a
task's subtasks, Enter or Tab picks, Esc hides it. Closed and parked tasks are listed too, since a search looks in them;
discarded ones aren't. With nothing typed after the ``#`` it lists the projects, then the other top-level tasks, each part
under its heading (release 5.221, decision 992), a project inside another with its path in grey, as the capture window has it.
"""
from __future__ import annotations

import re
from collections.abc import Callable

from PySide6.QtCore import QEvent, QObject, QPoint
from PySide6.QtWidgets import QLineEdit, QWidget

from docrepo import items
from docrepo.model import Model
from docrepo.project_lists import projects_then_tops
from docrepo.ui.items_panel import RefPopup
from docrepo.ui.task_list import Row, projects_first, subtask_options, task_mark
from docrepo.views import path_text

#: The ``#`` being typed, at the start or after File search's filters (a date's value may be two words), up to the cursor.
_FILTER = (r"(?:(?:type|in|from|is|tag):(?:\"[^\"]*\"|\S+)|(?:after|since|before):(?:\"[^\"]*\"|\d{1,2}\s+[a-z]{3,9}|[a-z]{3,9}\s+\d{1,2}"
           r"|(?:last|this)\s+(?:week|month)|\S+)|\.\w+)\s+")
_TYPING = re.compile(rf"^\s*(?:{_FILTER})*#([^#]*)$", re.I)
SHOWN = 8


def open_search(box: QLineEdit) -> None:
    """Search everything opened from the wheel, Ctrl+Shift+F or the palette (release 5.165, decision 769): it starts
    clean, its box (with any filters typed in it) cleared, and the cursor in it. Words carried in on purpose (File
    search's or Task search's when nothing matched, the Task view's) are set by their callers instead, and stay."""
    box.clear()
    box.setFocus()


class ScopeList(QObject):
    """Holds the popup for one search box. ``model`` gives the Model as it is now."""

    def __init__(self, box: QLineEdit, model: Callable[[], Model], window: QWidget) -> None:
        super().__init__(box)
        self.box, self.model, self.window = box, model, window
        self.popup = RefPopup(window)
        self.popup.subtasks = lambda task_id: subtask_options(self.model(), task_id, lambda t: not t.discarded)
        self.popup.task_info = lambda task_id: task_mark(self.model(), task_id)
        self.popup.picked.connect(self.pick)
        box.textEdited.connect(lambda _: self.update())
        box.installEventFilter(self)

    def typing(self) -> re.Match | None:
        """The ``#`` word before the cursor, when one is being typed."""
        return _TYPING.match(self.box.text()[:self.box.cursorPosition()])

    def options(self, q: str) -> list[Row]:
        m = self.model()
        live = [t for t in m.tasks.values() if not t.discarded]
        if not q.strip():  # "#" alone: since release 5.221 (decision 992) the projects, then the other top-level tasks, to walk down from
            projects, tops = projects_then_tops(m)
            return projects_first(m, [items.Option(m.tasks[x].title, m.tasks[x].title, path_text(m, x) or "Top-level task", ref=x)
                                      for x in (*projects, *tops) if not m.tasks[x].discarded])
        found = items.task_matches(q, [(t.id, t.title) for t in live], lambda i: items.ancestor_titles(m, i))
        return [items.Option(m.tasks[i].title, m.tasks[i].title, ref=i) for i in found][:SHOWN]

    def update(self) -> None:
        """Show the list for what's typed after the ``#``, or hide it."""
        typed = self.typing()
        options = self.options(typed.group(1)) if typed else []
        if not options:
            self.popup.hide()
            return
        self.popup.show_options(options, self.box.mapTo(self.window, QPoint(0, self.box.height() + 2)))

    def pick(self, option: items.Option) -> None:
        """Write the picked task's name after the ``#``, with a space, ready for the words to find."""
        typed = self.typing()
        self.popup.hide()
        if typed is None:
            return
        text, at = self.box.text(), self.box.cursorPosition()
        start = typed.start(1)
        name = option.value + " "
        self.box.setText(text[:start] + name + text[at:].lstrip())
        self.box.setCursorPosition(start + len(name))

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt's name
        if watched is self.box:
            if event.type() == QEvent.Type.KeyPress and self.popup.handle_key(event.key()):
                return True
            if event.type() == QEvent.Type.FocusOut:
                self.popup.hide()
        return super().eventFilter(watched, event)
