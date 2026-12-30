"""A task's state from its row (release 5.76, round 7's item 101, decisions 360 to 364).

Wherever a list shows a task's state, the state is a button: a chevron and a backplate on hover say it opens a menu. The
menu has the four states, each with its mark and the current one ticked, and, for a task with open subtasks, "Closed, with
its n open subtasks", which closes every open level below it. Every task row's right-click menu has the same menu as a
State submenu. A pick saves at once, as Edit task does: a status log line as "Browse tool", no capture. ``UndoButton`` takes
it back for ten seconds. ``docrepo.edits.set_states`` makes the change; this module only draws the menus.

Since release 5.240 (the design workspace's docs/mods/group-b-2026-12-03-plan.md, decision 1062) Closed on a project with
open work under it asks first: Cancel, Close it alone, or Close all, which is the branch line's pick
(``docrepo.ui.projects_ui.close_answer``).
"""
from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QPoint, QTimer
from PySide6.QtGui import QAction, QActionGroup, QIcon, QPainter
from PySide6.QtWidgets import QApplication, QMenu, QPushButton, QWidget

from docrepo import project_edits
from docrepo.db import STATES
from docrepo.model import Model
from docrepo.ui import tokens
from docrepo.ui.icons import icon, tinted

#: Each state's mark: its icon, and the colour token it's drawn in (as the task page's marks and the Task view's rows are).
MARKS = {"Not started": ("state-ns", "text3"), "In progress": ("state-ip", "accent"), "Parked": ("state-pk", "parked"), "Closed": ("state-cl", "success")}
#: How long Undo stays offered after a change (decision 363).
UNDO_MS = 10_000
#: The menu's line for closing a whole branch (decision 364); a form's question names it too (release 5.240).
BRANCH = project_edits.BRANCH
#: The menu's line for a wait (release 5.166, decision 762): Log progress, on that state.
WAITING = "Waiting on a reply…"
#: A collection's pick that makes it a task again (release 5.167, decision 781): ``BrowseWindow.set_state`` knows it.
MAKE_TASK = "make-task"


def state_icon(state: str) -> QIcon:
    name, colour = MARKS.get(state, MARKS["Not started"])
    c = tokens.colour(colour)
    return icon(name, c, on=c)


def open_below(model: Model, task_id: str) -> list[str]:
    """Every task below ``task_id``, at every level, that isn't Closed or discarded, in the tree's order: what "Closed, with
    its open subtasks" closes too (decision 364, as mocked). Since release 5.240 the rule is ``project_edits.open_under``,
    with no Qt, which the question before closing a project counts with too."""
    return project_edits.open_under(model, task_id)


def can_change(model: Model, task_id: str | None) -> bool:
    """Whether a task's state can be changed from a row: it exists and isn't discarded."""
    t = model.tasks.get(task_id) if task_id else None
    return t is not None and not t.discarded


#: The tick after the current state, and how far it sits from the menu's right edge.
TICK, TICK_INSET = 14, 10


class StateMenu(QMenu):
    """A menu whose ticked action has its tick drawn at the right of its row, as the mock has it: Qt draws no tick beside an
    action that has an icon, and each state has its mark."""

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().paintEvent(event)
        p = QPainter(self)
        scale = self.devicePixelRatioF()
        for a in self.actions():
            if a.isCheckable() and a.isChecked():
                r = self.actionGeometry(a)
                p.drawPixmap(QPoint(r.right() - TICK_INSET - TICK, r.top() + (r.height() - TICK) // 2), tinted("tick", tokens.colour("accent"), TICK, scale))
        p.end()


def state_menu(parent: QWidget | None, model: Model, task_id: str, pick: Callable[[str, bool], None], title: str = "State",
               wait: Callable[[], None] | None = None) -> QMenu:
    """The menu of states for a task: picking one calls ``pick(state, branch)``, where ``branch`` closes its open subtasks too.
    The current state is ticked and is where the keyboard starts. ``title`` names it as a submenu. ``wait`` (release 5.166,
    decision 762) adds **Waiting on a reply…** after In progress, for a task that isn't closed: it opens Log progress on
    that state, since a wait is a mark on In progress (decision 580), not a state of its own.

    Since release 5.240 (decision 1062) **Closed** on a project with open work under it asks first (``_pick``): Cancel
    does nothing, Close it alone picks ``("Closed", False)`` and Close all picks the branch line's ``("Closed", True)``.
    Its tooltip says so. The branch line itself asks nothing."""
    t = model.task(task_id)
    if t.collection:
        return collection_menu(parent, model, task_id, pick, title)
    menu = StateMenu(title, parent)
    menu.setObjectName("stateMenu")
    menu.setToolTipsVisible(True)
    menu.setIcon(state_icon(t.state))
    group = QActionGroup(menu)
    group.setExclusive(True)
    current: QAction | None = None
    asks = project_edits.close_count(model, task_id)
    for s in STATES:
        a = menu.addAction(state_icon(s), s)
        a.setCheckable(True)
        a.setChecked(s == t.state)
        group.addAction(a)
        a.triggered.connect(lambda _=False, s=s: _pick(model, task_id, s, pick))
        if s == "Closed" and asks:
            a.setToolTip(project_edits.closed_tip(asks))
        if s == t.state:
            current = a
        if s == "In progress" and wait is not None and t.state != "Closed":
            w = menu.addAction(icon("waiting", tokens.colour("accent")), WAITING)
            w.setToolTip("Log progress on this task, waiting on someone's reply: it stays In progress, with the hourglass")
            w.triggered.connect(lambda _=False: wait())
    below = open_below(model, task_id)
    if below and t.state != "Closed":
        menu.addSeparator()
        a = menu.addAction(state_icon("Closed"), BRANCH.format(n=len(below), s="" if len(below) == 1 else "s"))
        a.setToolTip("Closes every open task below it too, at every level. One Undo takes them all back.")
        a.triggered.connect(lambda: pick("Closed", True))
    if current is not None:
        menu.setActiveAction(current)
    return menu


def states_menu(parent: QWidget | None, state: str, pick: Callable[[str], None]) -> QMenu:
    """The four states alone, ``state`` ticked ("" for none): Bulk today edit's (release 5.339, decision 1712), where a pick
    waits for OK and is that task's alone, so it has no branch line and asks nothing."""
    menu = StateMenu("State", parent)
    menu.setObjectName("stateMenu")
    for s in STATES:
        a = menu.addAction(state_icon(s), s)
        a.setCheckable(True)
        a.setChecked(s == state)
        a.triggered.connect(lambda _=False, s=s: pick(s))
        if s == state:
            menu.setActiveAction(a)
    return menu


def _pick(model: Model, task_id: str, state: str, pick: Callable[[str, bool], None]) -> None:
    """A state picked from the menu (release 5.240, decision 1062): Closed on a project with open work under it asks first,
    over the window in front; any other pick is made at once."""
    if state != "Closed":
        pick(state, False)
        return
    from docrepo.ui import projects_ui

    branch = projects_ui.close_answer(QApplication.activeWindow(), model, task_id)
    if branch is not None:
        pick("Closed", branch)


def collection_menu(parent: QWidget | None, model: Model, task_id: str, pick: Callable[[str, bool], None], title: str = "State") -> QMenu:
    """A collection's menu where a task has its states (release 5.167, decision 781): it has no state to show, so
    Archive (and Archive, with everything under it) or, archived, Restore; and Make it a task. Archived is stored as
    Closed, so the picks are a state's, with the same Undo."""
    from docrepo import collection_edits as ce

    t = model.task(task_id)
    menu = QMenu("Collection" if title == "State" else title, parent)
    menu.setObjectName("collectionMenu")
    menu.setToolTipsVisible(True)
    menu.setIcon(icon("folder", tokens.colour("text2")))
    if t.state == "Closed":
        a = menu.addAction(ce.RESTORE, lambda: pick(ce.restored_state(model, task_id), False))
        a.setToolTip("Back among the open collections, with what's under it as it is")
    elif ce.can_archive(model, task_id):
        a = menu.addAction(ce.ARCHIVE, lambda: pick("Closed", False))
        a.setToolTip("Hidden as closed tasks are, and shown with them. What's under it stays as it is.")
        n = len(open_below(model, task_id))
        if n:
            a = menu.addAction(ce.ARCHIVE_ALL, lambda: pick("Closed", True))
            a.setToolTip(f"It and the {n} open under it: collections archived, tasks closed. One Undo takes them all back.")
    if not quick_built_in(model, task_id):
        menu.addSeparator()
        a = menu.addAction(ce.MAKE_TASK, lambda: pick(MAKE_TASK, False))
        a.setToolTip("Work again: its state, dates, people and the rest come back as they were")
    return menu


def quick_built_in(model: Model, task_id: str) -> bool:
    from docrepo import quick

    return quick.is_parent(model.task(task_id))


def picked_line(model: Model, task_id: str, state: str, others: int) -> str:
    """What the status line says after a pick: "Closed: Order gaskets." or "Closed: Clean up and its 3 open subtasks.".
    A collection's says "Archived: Job aids." or "Restored: Job aids." (release 5.167)."""
    if model.task(task_id).collection:
        more = f" and {others} under it" if others else ""
        return f"{'Archived' if state == 'Closed' else 'Restored'}: {model.task(task_id).title}{more}."
    more = f" and its {others} open subtask{'s' if others != 1 else ''}" if others else ""
    return f"{state}: {model.task(task_id).title}{more}."


class UndoButton(QPushButton):
    """Undo beside a status line, for ten seconds after a change it can take back (decision 363). A new message hides it."""

    TIP = "Set the state back. The history keeps both changes."

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("Undo", parent, objectName="link")
        self.setToolTip(self.TIP)
        self._undo: Callable[[], None] | None = None
        self._timer = QTimer(self, singleShot=True, interval=UNDO_MS, timeout=self.forget)
        self.clicked.connect(self._run)
        self.hide()

    def offer(self, undo: Callable[[], None], tip: str = "") -> None:
        """Offer ``undo`` for ten seconds; ``tip`` says what it takes back, a state unless it says otherwise (a move's,
        release 5.118)."""
        self._undo = undo
        self.setToolTip(tip or self.TIP)
        self.show()
        self._timer.start()

    def forget(self) -> None:
        self._undo = None
        self._timer.stop()
        self.hide()

    def _run(self) -> None:
        undo, self._undo = self._undo, None
        self.forget()
        if undo is not None:
            undo()
