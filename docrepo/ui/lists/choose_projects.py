"""The task tree's projects (release 5.221, the design workspace's docs/mods/project-plan.md, decisions 988 to 991): Choose
projects with its hints, Projects only, and Ctrl+Down and Ctrl+Up from project to project. Functions of the browse window,
its tree and the Model, kept out of ``tasks.py``; what they list is ``docrepo.project_lists``.

- **Choose projects** (988): a check under Display, as Select is, the two never both on. While it's on, the tool row says
  "Tick each task that's a project" with Done, and a tick box stands on every row that's a project or could be one,
  ticked when it's a project. A tick (a click on the box, or Space on the current row) sets or clears the mark at once,
  through ``project_edits.set_project``, and says "Made a project" or "No longer a project". Held in memory.
- **Its hints** (989): beside an unticked box, a quiet "looks like a project", its tooltip the reasons; read once, when the
  mode opens (``project_lists.hints``), never in the plain tree. They never tick anything.
- **Projects only** (990): a check under Display, held in memory: only the projects, each under its nearest project above,
  counted in the header. Off while Choose projects is on. Its folds are its own (``opened``, ``level``), every row open
  to start with, so Collapse a level and Expand a level work in it and the plain tree's folds stay as they were.
- **The jump** (991): in the task tree, Ctrl+Down and Ctrl+Up go to the next and the previous project row shown, as a click
  on it would, and do nothing past the last or the first.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtWidgets import QLabel

from docrepo import project_edits, project_lists
from docrepo.ui.tree_view import KEY_ROLE, Line
from docrepo.views import collapse_level, expand_level, walk

if TYPE_CHECKING:
    from docrepo.ui.browse_window import BrowseWindow
    from docrepo.views import Node

#: The tool row's words while Choose projects is on.
TICK_WORDS = "Tick each task that's a project"
CHOOSE_TIP = ("A tick box on every task that's a project or has tasks under it, ticked when it's a project: tick or untick "
              "to mark them, Space on the current row. “Looks like a project” marks a likely one")
ONLY_TIP = "Only the projects, each under the project it's in"
#: Projects only's words when no project shows and no filter is the reason, over its Choose projects button.
NONE_WORDS = "No open projects to show. Choose projects marks the tasks that are projects."
MADE, UNMADE = "Made a project", "No longer a project"


def controls(browse: BrowseWindow) -> None:
    """The task tree's project controls, after Select's: under Display while Choose projects is off, with Projects only;
    in the tool row, as words and Done, while it's on."""
    if browse.choosing:
        browse._filter_widget(QLabel(TICK_WORDS, objectName="hint"), "tool")
        browse._button("Done", lambda: set_choosing(browse, False), tip="Leave Choose projects", where="tool")
        return
    browse._check("Choose projects", False, lambda on: set_choosing(browse, on), CHOOSE_TIP, where="display")
    browse._check("Projects only", browse.projects_only, lambda on: set_projects_only(browse, on), ONLY_TIP, where="display")


def set_choosing(browse: BrowseWindow, on: bool) -> None:
    """Choose projects on or off. On: Select goes off, and the hints are read, once (decision 989)."""
    browse.choosing = on
    browse.project_hints = {}
    if on:
        browse.selecting = False
        browse.ticked.clear()
        browse.project_hints = project_lists.hints(browse.model())
    browse.render_list()
    if on:
        browse.tree.setFocus()


def set_projects_only(browse: BrowseWindow, on: bool) -> None:
    browse.projects_only = on
    browse.render_list()


def has_box(browse: BrowseWindow, task_id: str) -> bool:
    """Whether a task tree row gets Choose projects' tick box (decision 988)."""
    if not browse.choosing or browse.view != "tasks":
        return False
    m = browse.model()
    return task_id in m.tasks and project_lists.can_choose(m, m.task(task_id))


def dress(browse: BrowseWindow, line: object, task_id: str) -> None:
    """A task tree row's project look: Semibold for a project (decision 977); while choosing, an unticked box's hint (989)."""
    if not isinstance(line, Line):
        return
    m = browse.model()
    line.strong = m.is_project(task_id)
    hint = browse.project_hints.get(task_id) if browse.choosing and not line.strong else None
    if hint is not None:
        line.hint, line.hint_tip = project_lists.HINT, hint.tip


def only(browse: BrowseWindow) -> bool:
    """Whether Projects only shapes the task tree: on, and Choose projects off (decision 990)."""
    return browse.projects_only and not browse.choosing


def opened(browse: BrowseWindow, nodes: list[Node]) -> set[str]:
    """Projects only's open rows: every project with a project under it, but those folded there by hand
    (``projects_shut``). The plain tree's ``open`` isn't touched."""
    return {n.id for n in walk(nodes) if n.children} - browse.projects_shut


def level(browse: BrowseWindow, nodes: list[Node], direction: str) -> None:
    """Collapse a level or Expand a level in Projects only, on its own folds; a row a filter hides keeps its fold."""
    now = opened(browse, nodes)
    after = collapse_level(nodes, now) if direction == "collapse" else expand_level(nodes, now)
    parents = {n.id for n in walk(nodes) if n.children}
    browse.projects_shut = (browse.projects_shut - parents) | (parents - after)
    browse.render_list()


def shown_nodes(browse: BrowseWindow, nodes: list[Node]) -> list[Node]:
    """The task tree's rows, or only its projects with Projects only on (decision 990); never while choosing."""
    if not browse.projects_only or browse.choosing:
        return nodes
    return project_lists.projects_only(browse.model(), nodes)


def tick(browse: BrowseWindow, task_id: str, on: bool) -> None:
    """A box ticked or unticked: the mark set or cleared at once, and said (decision 988). Just after the tick, since the
    list is drawn again and the row ticked goes with it, which Qt is still holding while it hands the tick on. Tied to the
    window, so it can't come after the window has gone."""
    QTimer.singleShot(0, browse, lambda: _set_mark(browse, task_id, on))


def _set_mark(browse: BrowseWindow, task_id: str, on: bool) -> None:
    ctx = browse.ctx

    def change():
        out = project_edits.set_project(browse.conn, ctx.data_root, ctx.fs, task_id, on, browse._now(), model=browse.model())
        out.message = f"{MADE if on else UNMADE}: {browse.model().task(task_id).title}."
        return out

    if browse._do(change, counts=False) is None:
        browse.render_list()  # refused: the box goes back as it was


# ---- Ctrl+Down and Ctrl+Up (decision 991) ----
class ProjectKeys(QObject):
    """On the browse window's tree: Ctrl+Down and Ctrl+Up from project to project, in the task tree only."""

    def __init__(self, browse: BrowseWindow) -> None:
        super().__init__(browse.tree)
        self.browse = browse
        browse.tree.installEventFilter(self)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt's name
        if (event.type() == QEvent.Type.KeyPress and self.browse.view == "tasks" and event.key() in (Qt.Key.Key_Down, Qt.Key.Key_Up)
                # the number pad's arrows carry KeypadModifier too (NumLock off), as TimelineView.keyPressEvent allows
                and (event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier) == Qt.KeyboardModifier.ControlModifier):
            jump(self.browse, 1 if event.key() == Qt.Key.Key_Down else -1)
            return True
        return super().eventFilter(watched, event)


def jump(browse: BrowseWindow, step: int) -> bool:
    """The next (``step`` 1) or the previous (-1) project row shown made current, its page beside, as a click makes it; False
    past the last or the first, where nothing moves."""
    tree, m = browse.tree, browse.model()
    shown = [item for item in tree.items() if tree.is_shown(item)]
    current = tree.currentItem()
    at = next((i for i, item in enumerate(shown) if item is current), -1 if step > 0 else len(shown))
    after = shown[at + 1:] if step > 0 else list(reversed(shown[:max(at, 0)]))
    for item in after:
        key = item.data(0, KEY_ROLE)
        if isinstance(key, tuple) and key[0] == "task" and key[1] in m.tasks and m.is_project(key[1]):
            tree.setCurrentItem(item)
            tree.scrollToItem(item)
            return True
    return False
