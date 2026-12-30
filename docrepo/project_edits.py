"""Making a task a project, and taking the mark off (release 5.220, the design workspace's docs/mods/project-plan.md,
decision 971): **Make it a project** and **Not a project** on a task's right-click menus.

A project is a mark on the task (``Task.project``, set through ``tasks.set_project``, logged as "Project"); nothing else
about the task changes. Each is one transaction, with the pages written after, as ``edits``' changes are: the task's own
Task.md says "Project: Yes", and the pages of the tasks under it name it as their project.

Since release 5.240 (the design workspace's docs/mods/group-b-2026-12-03-plan.md, decisions 1061 to 1068) a project is
the bucket, not a step, and closes when the work under it is done (1061). Closing one while work under it is still open
asks first (1062): ``open_under`` is what's open under it, the same tasks "Closed, with its n open subtasks" closes, and
``close_count``, ``CLOSE_TITLE``, ``close_words`` and ``KEPT_OPEN`` are the question's rule and words, with no Qt, for
the state menus and the forms (``docrepo.ui.projects_ui`` asks it). Since release 5.336 (the design workspace's
docs/mods/work-and-places-plan.md, decisions 1649 and 1651) a one-off meeting or an occurrence is neither counted nor
closed, while a regular meeting, and any task under a meeting, still are. **Split off the doing…** (``SPLIT``, 1063) is
``docrepo.split``'s.
"""
from __future__ import annotations

import logging
import sqlite3
from datetime import datetime
from pathlib import Path

from docrepo import kinds, tasks
from docrepo.edits import EditError, Outcome, hand_back, model_now, write_touched_pages
from docrepo.model import Model
from docrepo.safe_fs import SafeFS

log = logging.getLogger(__name__)

#: Where the change comes from, in the status log.
VIA = "Browse tool"
MAKE = "Make it a project"
UNMAKE = "Not a project"
#: What each line does, on hover (since release 5.240, decision 1061: the bucket, not a step).
MAKE_TIP = ("The bucket for the work under it, not a step: it closes when that work is done. Every view names it as their "
            "project. Will it finish, does information pile up about it as a whole, would someone ask how it's going? Three "
            "yeses make a project")
UNMAKE_TIP = "Take the mark off: the tasks under it go to the next project above, or to none"
#: Split off the doing… (release 5.240, decision 1063): the menu line after the project's line, and its tooltip.
SPLIT = "Split off the doing…"
SPLIT_TIP = ("A new task under this one for the doing (a run, a visit, an outage's work), with its dates and state; this one "
             "stays as the project, with its notes and files")
#: The question before closing a project with open work under it (release 5.240, decision 1062): its title, and what a
#: form says when it's kept open.
CLOSE_TITLE = "Close {title}?"
KEPT_OPEN = "Kept open: pick another state for it."
#: The state menu's line that closes a task and what's open under it (decision 364), which a form's question names.
BRANCH = "Closed, with its {n} open subtask{s}"
#: The Closed line's tooltip on a project with open work under it (decision 1062).
CLOSED_TIP = "A project with {n} open task{s} under it: you'll be asked first."


class ProjectError(EditError):
    """A project's mark that can't be set as asked."""


def _s(n: int) -> str:
    return "" if n == 1 else "s"


def branch_line(n: int) -> str:
    """The state menu's branch line: "Closed, with its 3 open subtasks"."""
    return BRANCH.format(n=n, s=_s(n))


# ---- closing a project with open work under it (release 5.240, decision 1062) ----
def open_under(m: Model, task_id: str) -> list[str]:
    """Every task below ``task_id``, at every level, that isn't Closed or discarded, in the tree's order: what "Closed, with
    its open subtasks" closes too (decision 364, as mocked), and what the question before closing a project counts.

    A one-off meeting and an occurrence of a regular one are left as they are (release 5.336, decisions 1649 and 1651); a
    regular meeting is closed, and so is a task under any meeting. Under a collection every meeting is still taken, since
    its line says "Archive, with everything under it"."""
    whole = task_id in m.tasks and kinds.is_collection(m.tasks[task_id])
    return [x for x in m.descendants_of(task_id) if x in m.tasks and m.tasks[x].state != "Closed" and not m.tasks[x].discarded
            and (whole or kinds.is_line(m, m.tasks[x]))]


def close_count(m: Model, task_id: str, project: bool | None = None) -> int:
    """How many open tasks under it make closing this task, alone, ask first (decision 1062); 0 when it doesn't ask. It asks
    for a project (``kinds.is_project``, or ``project`` when Edit task's Project box says otherwise) that isn't Closed yet
    and has open work under it."""
    t = m.tasks.get(task_id)
    if t is None or t.discarded or t.state == "Closed":
        return 0
    if not (kinds.is_project(t) if project is None else project and kinds.can_be_project(t)):
        return 0
    return len(open_under(m, task_id))


def close_words(m: Model, task_id: str, n: int, form: bool) -> str:
    """The question's words (decision 1062): "Line 2 coating trial is a project with 3 open tasks under it. A project
    usually closes when the work under it is done." A form's (``form``: Edit task, Log progress, an Update), which can't
    close the work too, points to the state menu's branch line."""
    words = f"{m.task(task_id).title} is a project with {n} open task{_s(n)} under it. A project usually closes when the work under it is done."
    if form:
        words += f" To close them with it, use \"{branch_line(n)}\" on its state's menu."
    return words


def closed_tip(n: int) -> str:
    """The Closed line's tooltip on a project with ``n`` open tasks under it."""
    return CLOSED_TIP.format(n=n, s=_s(n))


def set_project(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, task_id: str, on: bool, at: datetime, *,
                model: Model | None = None) -> Outcome:
    """Mark a task a project, or take its mark off (decision 971), and say so: "Rigging plan is a project." A routine task,
    a meeting or a collection can't be one."""
    before = model_now(conn, model)
    t = before.tasks.get(task_id)
    if t is None or t.discarded:
        raise ProjectError(f"There's no task {task_id}.")
    if on and not kinds.can_be_project(t):
        raise ProjectError(tasks.NOT_A_PROJECT)
    try:
        change = tasks.set_project(conn, task_id, on, at=at, via=VIA)
    except tasks.TaskError as e:
        raise ProjectError(str(e)) from None
    if change is None:
        words = f"{t.title} is a project already." if on else f"{t.title} isn't a project."
    else:
        words = f"{t.title} is a project." if on else f"{t.title} is no longer a project."
    out = Outcome(words)
    hand_back(out, write_touched_pages(conn, data_root, fs, at, out.problems, [task_id], before))
    log.info("project: %s %s", task_id, "marked" if on else "unmarked")
    return out
