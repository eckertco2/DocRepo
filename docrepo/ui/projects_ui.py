"""A row's project line in the browse window (release 5.220, the design workspace's docs/mods/project-plan.md, decision
971): Make it a project and Not a project, beside a task's kind lines (``collections_ui.add_kind_lines``). Each is saved
at once, through ``docrepo.project_edits``, and says what it did in the status line.

Since release 5.240 (the design workspace's docs/mods/group-b-2026-12-03-plan.md, decisions 1062 to 1067):

- **Split off the doing…** (``split_task``): the split's form (``docrepo.ui.split_dialog``), then ``docrepo.split``'s
  split, said in the status line with Undo for ten seconds, as a Move… is.
- **The question before closing a project with open work under it** (decision 1062): ``close_answer`` for the state
  menus (Cancel, Close it alone, Close all), ``may_close`` for the forms (Keep it open, Close it anyway: Edit task, Log
  progress and the workspace's card), and ``check_update`` for an Update in the capture window.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtWidgets import QWidget

from docrepo import edits, project_edits, split, tasks
from docrepo.model import Model
from docrepo.ui import confirm

if TYPE_CHECKING:
    from docrepo.save import CaptureDraft
    from docrepo.ui.browse_window import BrowseWindow
    from docrepo.ui.capture_window import CaptureWindow


def mark(browse: BrowseWindow, task_id: str, on: bool) -> None:
    """Make it a project (``on``), or Not a project."""
    ctx = browse.ctx
    browse._do(lambda: project_edits.set_project(browse.conn, ctx.data_root, ctx.fs, task_id, on, browse._now(), model=browse.model()))


def run(browse: BrowseWindow, task_id: str, do: str) -> bool:
    """What a project line does, or Split off the doing… (release 5.240); False for an entry that isn't one."""
    if do == "split":
        split_task(browse, task_id)
        return True
    if do not in ("project", "not_project"):
        return False
    mark(browse, task_id, do == "project")
    return True


# ---- Split off the doing… (decisions 1063 to 1067) ----
def split_task(browse: BrowseWindow, task_id: str) -> None:
    """Split off the doing: the form, then the split, said with Undo for ten seconds. Undo runs once, from the toast."""
    from docrepo.ui.split_dialog import SplitDialog

    m = browse.model()
    t = m.tasks.get(task_id)
    if not split.can_split(t) or t is None:
        browse.say(tasks.NOT_A_PROJECT if t is not None and not t.discarded else f"There's no task {task_id}.", error=True)
        return
    dialog = SplitDialog(browse, t.title, split.what_moves(m, task_id, browse.today()))
    try:
        if not browse.run_dialog(dialog):
            return
        choice = dialog.choice()
    finally:
        dialog.deleteLater()
    ctx = browse.ctx
    out = browse._do(lambda: split.split_off(browse.conn, ctx.data_root, ctx.fs, ctx.settings, task_id, choice, browse._now(), model=browse.model()))
    if not isinstance(out, edits.Outcome) or not isinstance(out.undo, split.SplitUndo):
        return
    undo_of: split.SplitUndo = out.undo
    line = out.message + (" Problems: " + " ".join(out.problems) if out.problems else "")
    undone: list[bool] = []

    def undo() -> None:
        if undone:
            return
        undone.append(True)
        browse._do(lambda: split.undo_split(browse.conn, ctx.data_root, ctx.fs, ctx.settings, undo_of, browse._now(), model=browse.model()))

    browse.say_undo(line, undo)


# ---- the question before closing a project with open work under it (decision 1062) ----
def close_answer(parent: QWidget | None, m: Model, task_id: str) -> bool | None:
    """For the state menus: whether Closed closes what's open under it too. False, without asking, when it doesn't ask
    (not a project, nothing open under it, or Closed already); otherwise the question, with Cancel filled and on Enter:
    None for Cancel or Esc, False for Close it alone, True for Close all, the branch line's pick."""
    n = project_edits.close_count(m, task_id)
    if not n:
        return False
    title = m.task(task_id).title
    answer = confirm.choose(parent, project_edits.CLOSE_TITLE.format(title=title), project_edits.close_words(m, task_id, n, form=False),
                            confirm.Verbs(yes=f"Close all {n + 1}", no="Cancel", other="Close it alone"), confirm.NO)
    return True if answer == confirm.YES else False if answer == confirm.OTHER else None


def may_close(parent: QWidget | None, m: Model, task_id: str, *, project: bool | None = None) -> bool:
    """For the forms (Edit task, Log progress, the workspace's card, an Update): whether closing the task alone goes ahead.
    True, without asking, when it doesn't ask; otherwise the question, with Keep it open filled and on Enter, True only for
    Close it anyway. ``project`` stands for ``kinds.is_project``, for Edit task's Project box."""
    n = project_edits.close_count(m, task_id, project)
    if not n:
        return True
    title = m.task(task_id).title
    answer = confirm.choose(parent, project_edits.CLOSE_TITLE.format(title=title), project_edits.close_words(m, task_id, n, form=True),
                            confirm.Verbs(yes="Close it anyway", no="Keep it open"), confirm.NO)
    return answer == confirm.YES


def check_update(window: CaptureWindow, draft: CaptureDraft) -> bool:
    """At Save in the capture window: an Update that closes a project with open work under it asks first. Keep it open
    stops the save, with nothing written, saying so in the message line with the cursor on the Update's State."""
    if "update" not in draft.types or not draft.task or draft.update.get("state") != "Closed":
        return True
    if may_close(window, window.ctx.model(), draft.task):
        return True
    window._fail(project_edits.KEPT_OPEN, window.u_state)
    return False
