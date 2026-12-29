"""Now and the current task (release 5.177, the design workspace's docs/mods/current-task-plan.md, decisions 825 to 831;
since release 5.219 its docs/mods/card-and-now-plan.md, decisions 948 to 954).

**Now** is the tasks the owner has said they're working on, in their order, first on Today in the view and the side panel.
Its first is the **current task**: the one Back to the task you're working on returns to (decision 829) and Log progress
starts on (decision 830). **Work on it** (the tile menu's line, the W key, the page's action, a Today row's link) and the
workspace bar's **Work on this** put a task at the top of Now, the one first before moving down to second; **Add to Now**
(Shift+W) puts it at the bottom, to line up what's next (decision 949). Opening a task (a double-click, Enter, Task
search, a link) changes nothing: since release 5.174 every task opens in its workspace, so looking a task up would
otherwise take the place of the one being worked on (decision 826).

It's kept in docs.db's ``app_state`` under ``KEY``, a JSON list of task IDs, so it's still there after a restart, and it
isn't written in a task's status log: it's where the owner's attention is, not a fact about the task. Until release 5.219
one current task was kept under ``OLD_KEY``; at the first read it becomes a one-item list and the old key is cleared
(decision 948), with no schema change.

What takes a task off Now (decision 950): **Stop working on it** (its menu's first line, on any task on Now, or the
workspace's toggle pressed again); the owner putting it down, whichever way (release 5.327, decision 1610, ``put_down``,
in the change's own transaction, that task alone); and the task closed, discarded or made a collection by any route, which
``listed`` finds and clears, so nothing else has to remember to end it. Remove from Today doesn't: that only tidies the
list. When the first leaves, the next becomes the current task.

Put down is: a wait started on it (``waits.start``, so from Log progress, the capture window, Ask for an update or the
sort's review); Parked (``tasks.update_task``, so from any menu, form, Update or import); done for today
(``edits.close_today_item``); Later (``edits.later``); and Log progress on it with any of those, or Back on a later day
(``progress.log_progress``): there only In progress with Stays keeps it on. A wait, or Parked, from before the task went on
Now takes nothing off. Where that has an Undo, the Undo puts the task back at its old place (``restore``).
"""
from __future__ import annotations

import json
import sqlite3
from collections.abc import Collection, Sequence
from typing import TYPE_CHECKING

from docrepo.db import get_state, set_state, transaction

if TYPE_CHECKING:
    from docrepo.model import Model

#: The ``app_state`` key holding Now: a JSON list of task IDs, the first the current task (release 5.219, decision 948).
KEY = "now_tasks"
#: Where release 5.177 kept the one current task's ID ("" for none): read once, into ``KEY``, then cleared.
OLD_KEY = "current_task"


def stored(conn: sqlite3.Connection) -> list[str]:
    """The task IDs on Now as they're kept, in order, without checking the tasks. One ``app_state`` read once Now has
    been written; the first time, 5.177's current task (``OLD_KEY``) is read as a one-item list, and, outside a
    transaction, written under ``KEY`` with the old key cleared."""
    raw = get_state(conn, KEY)
    if raw is None:
        old = get_state(conn, OLD_KEY)
        ids = [old] if old else []
        if old is not None and not conn.in_transaction:
            with transaction(conn):
                set_state(conn, KEY, json.dumps(ids))
                set_state(conn, OLD_KEY, "")
        return ids
    try:
        kept = json.loads(raw)
    except ValueError:
        return []
    return list(dict.fromkeys(x for x in kept if isinstance(x, str) and x)) if isinstance(kept, list) else []


def _write(conn: sqlite3.Connection, ids: Sequence[str]) -> None:
    """Keep Now as ``ids``, each once. Joins the caller's transaction, if there is one."""
    with transaction(conn):
        set_state(conn, KEY, json.dumps(list(dict.fromkeys(ids))))


def can_be_on_now(m: Model, task_id: str) -> bool:
    """Whether a task can be on Now: there, not discarded, not Closed and not a collection (decision 825)."""
    t = m.tasks.get(task_id)
    return t is not None and not t.discarded and t.state != "Closed" and not t.collection


def listed(conn: sqlite3.Connection, m: Model) -> list[str]:
    """The tasks on Now, in the owner's order. A task that's gone, discarded, Closed or a collection is left out, and taken
    off what's kept (outside a transaction), so nothing else has to remember to end it (decisions 825 and 948)."""
    ids = stored(conn)
    kept = [x for x in ids if can_be_on_now(m, x)]
    if kept != ids and not conn.in_transaction:
        _write(conn, kept)
    return kept


def get(conn: sqlite3.Connection, m: Model) -> str | None:
    """The current task: the first on Now, or None (decision 948)."""
    ids = listed(conn, m)
    return ids[0] if ids else None


def put(conn: sqlite3.Connection, task_id: str, at: int | None = 0) -> None:
    """Put a task on Now at place ``at`` (0 is the top, where Work on it puts it; None or past the end is the bottom, where
    Add to Now puts it). A task already on Now moves there. The caller checks it can be on Now (``can_be_on_now``)."""
    ids = [x for x in stored(conn) if x != task_id]
    ids.insert(len(ids) if at is None else max(0, min(len(ids), at)), task_id)
    _write(conn, ids)


def take(conn: sqlite3.Connection, task_id: str) -> None:
    """Take a task off Now; the next becomes first when it was. Joins the caller's transaction, if there is one."""
    ids = stored(conn)
    if task_id in ids:
        _write(conn, [x for x in ids if x != task_id])


def put_down(conn: sqlite3.Connection, task_id: str) -> None:
    """The owner has put the task down (release 5.327, decision 1610): off Now, if it's there. Every way of doing it calls
    this inside its own transaction (above)."""
    take(conn, task_id)


def restore(conn: sqlite3.Connection, was: Sequence[str], task_ids: Collection[str]) -> None:
    """Undo of a change that took tasks off Now (release 5.327, decision 1610): each of ``task_ids`` that was on it, by
    ``was`` (``stored`` just before the change), goes back at the place it had. One that wasn't on Now then, or is again
    by now, is left alone. Joins the caller's transaction, if there is one."""
    ids = stored(conn)
    back = [(at, x) for at, x in enumerate(was) if x in task_ids and x not in ids]
    for at, x in back:
        ids.insert(at, x)  # from the first on, so each lands where it was
    if back:
        _write(conn, ids)


def place(conn: sqlite3.Connection, ids: Sequence[str]) -> None:
    """Now in this order (a drag, Alt+Up and Alt+Down, Move to top or bottom of Now): ``ids`` are the tasks on Now, each
    once. A task on Now that ``ids`` leaves out keeps its place after them, so nothing is lost by a list drawn before a
    change. No status log, as Today's order has none (decision 952)."""
    now = stored(conn)
    order = [x for x in dict.fromkeys(ids) if x in now]
    _write(conn, [*order, *(x for x in now if x not in order)])


def moved(ids: Sequence[str], task_id: str, *, to: str | None = None, beside: tuple[str, str] | None = None) -> list[str]:
    """Now's order after a move, without writing it: ``to`` "top", "bottom", "up" or "down" (Move to top or bottom of Now,
    Alt+Up, Alt+Down), or ``beside`` another task on Now and "before" or "after" (a drag's drop). The same list when the
    task isn't on it or wouldn't move."""
    ids = list(ids)
    if task_id not in ids:
        return ids
    at = ids.index(task_id)
    rest = [x for x in ids if x != task_id]
    if beside is not None:
        other, where = beside
        if other == task_id or other not in rest or where not in ("before", "after"):
            return ids
        new = rest.index(other) + (where == "after")
    elif to == "top":
        new = 0
    elif to == "bottom":
        new = len(rest)
    elif to == "up":
        new = max(0, at - 1)
    elif to == "down":
        new = min(len(rest), at + 1)
    else:
        raise ValueError(f"A task on Now moves to the top, the bottom, up or down, not {to!r}.")
    rest.insert(new, task_id)
    return rest


def start(conn: sqlite3.Connection, task_id: str) -> None:
    """Work on it's: the task first on Now, the current task, the one first before moving down to second (decision 949)."""
    put(conn, task_id, 0)


def stop(conn: sqlite3.Connection, task_id: str | None = None) -> None:
    """Stop working on it: ``task_id`` off Now, or with None, nothing on Now. Joins the caller's transaction, if there is one."""
    if task_id is None:
        _write(conn, [])
    else:
        take(conn, task_id)


def is_on_now(conn: sqlite3.Connection, task_id: str, m: Model | None = None) -> bool:
    """Whether ``task_id`` is on Now: as kept, or, given the Model, as ``listed`` checks it."""
    return task_id in (listed(conn, m) if m is not None else stored(conn))


def is_current(conn: sqlite3.Connection, m: Model, task_id: str) -> bool:
    """Whether ``task_id`` is the current task, the first on Now."""
    return get(conn, m) == task_id
