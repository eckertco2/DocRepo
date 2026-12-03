"""Making a task a project, and taking the mark off (release 5.220, the design workspace's docs/mods/project-plan.md,
decision 971): **Make it a project** and **Not a project** on a task's right-click menus.

A project is a mark on the task (``Task.project``, set through ``tasks.set_project``, logged as "Project"); nothing else
about the task changes. Each is one transaction, with the pages written after, as ``edits``' changes are: the task's own
Task.md says "Project: Yes", and the pages of the tasks under it name it as their project.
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
#: What each line does, on hover.
MAKE_TIP = ("The hub for the work under it: every view names it as their project. Will it finish, does information pile up "
            "about it as a whole, would someone ask how it's going? Three yeses make a project")
UNMAKE_TIP = "Take the mark off: the tasks under it go to the next project above, or to none"


class ProjectError(EditError):
    """A project's mark that can't be set as asked."""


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
