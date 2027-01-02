"""Quick tasks (mods log round 2, M0039, M0040): one-line tasks put straight on Today.

A quick task is an ordinary task. With no parent of its own it waits under the built-in top-level task Quick tasks,
so it doesn't sit among the projects in the task tree, until Put under… on its row (release 5.99, the consolidation plan's
decision 394) or Edit task puts it under its real task. It's made two ways (decision 393): Today's box, the view's and the
side panel's, and Ctrl+Shift+D, whose command the wheels' slots run; Make it a task turns a note on Today into one. Quick tasks is
made the first time it's needed. Libra knows it by its creator, ``CREATOR``, so renaming it changes nothing; if it's
discarded, the next quick task makes a new one.

Since release 5.167 (the design workspace's docs/mods/collections-and-kinds-plan.md, decision 778) Quick tasks is a
collection, made one by schema 30's migration and made as one since, so it's left out of the work as any collection is.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime

from libra import tasks
from libra.config import Settings
from libra.db import transaction
from libra.model import Task

TITLE = "Quick tasks"
#: What docs.db stores as its creator: the app's name until release 5.346, kept as it is (as ``sent_watch.BY_APP`` is), since the
#: upgrades to schemas 30 and 32 know Quick tasks by it too. ``maker`` is how it's shown.
CREATOR = "DocRepo"
DESCRIPTION = "Built in. Quick tasks made on Today wait here until you put them under their real task: Put under… on its row, or Edit task."


def is_parent(t: Task) -> bool:
    """Whether the task is the built-in Quick tasks."""
    return t.created_by == CREATOR


def maker(created_by: str) -> str:
    """What made a task, as it's shown: ``created_by`` as stored, but Libra's own under its name now."""
    return "Libra" if created_by == CREATOR else created_by


def parent_id(conn: sqlite3.Connection) -> str | None:
    """The built-in Quick tasks' ID, or None before the first quick task (or after it was discarded)."""
    row = conn.execute("SELECT id FROM tasks WHERE created_by = ? AND discarded IS NULL ORDER BY id DESC LIMIT 1", (CREATOR,)).fetchone()
    return str(row["id"]) if row else None


def ensure_parent(conn: sqlite3.Connection, settings: Settings, at: datetime) -> str:
    """Quick tasks' ID, making it first if it isn't there. Joins the caller's transaction."""
    with transaction(conn):
        return parent_id(conn) or tasks.create_task(conn, settings, title=TITLE, at=at, created_by=CREATOR, description=DESCRIPTION,
                                                    state="In progress", collection=True)
