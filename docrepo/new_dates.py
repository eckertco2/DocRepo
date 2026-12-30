"""New dates… (release 5.335, the design workspace's docs/mods/work-and-places-plan.md, decisions 1645, 1646 and 1652): the
dates on Today that are today or past, each given a new one in one go. No Qt.

``lines`` lists them, one line a date, the latest first: a task's Due, or its Deadline when it has no Due, and each of its
open key dates whose day has come. ``change`` gives those picked their new date in one transaction, then writes the touched
pages once:

- a task's new date is its **Due**, never its Deadline: a Deadline is kept as it is, and the new Due goes in front of it;
- a key date's moves the key date, not the task's Due, nor a project's, whose own dates have no line: a window or a milestone whole, as many days as its end moves;
- a task whose date is now after today leaves Today, and Now, unless another of its dates is still today or past. A
  Reminder isn't touched.

Everything else follows as when a date is changed anywhere else (``tasks.update_task``): a Duration's Start, the tasks tied
to it, the hours worked out from its days. A task whose own date has a line keeps the date picked, or, left alone, the one it
has, whatever it's tied to; what's tied to it stays too.

``undo`` puts it all back in one step, and is refused once any task it would touch has changed since (as ``split.undo_split``).
"""
from __future__ import annotations

import logging
import sqlite3
from collections.abc import Collection, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from pathlib import Path

from docrepo import agenda, current, tasks
from docrepo.config import Settings
from docrepo.dates import stamp, to_date
from docrepo.db import get_state, transaction
from docrepo.edits import DUE_FIRST, EditError, Outcome, hand_back, model_now, write_touched_pages
from docrepo.kinds import is_project
from docrepo.later import later_day, on_a_workday
from docrepo.lists import key_dates_come
from docrepo.model import TODAY, Model
from docrepo.safe_fs import SafeFS
from docrepo.schedule import due_of

log = logging.getLogger(__name__)

NAME = "New dates…"
#: The status log's via for its lines.
VIA = "New dates"
CHANGED = "{title} has changed since New dates was opened, so nothing was changed. Open it again."
CHANGED_SINCE = "{title} has changed since its new date, so Undo would undo that too. Change back what you need by hand."
BEFORE_TODAY = "A new date can't be before today."


@dataclass(frozen=True)
class Line:
    """One date on Today that's today or past: the task's own (``key_date`` None), its Due or Deadline by ``what``, or a key
    date's, ``what`` its description."""

    task: str
    title: str
    day: date
    what: str
    key_date: int | None = None
    #: A key date with only a start, which is never overdue.
    starts: bool = False

    @property
    def key(self) -> tuple[str, int | None]:
        return self.task, self.key_date


@dataclass(frozen=True)
class NewDate:
    """A line's new date, and the one it had when it was shown."""

    task: str
    key_date: int | None
    was: date
    day: date


@dataclass(frozen=True)
class Undo:
    """What ``undo`` needs to put the dates back."""

    last_log: int                                     # max(status_log.id) when it was done
    before: dict[str, tasks.Dates]                    # each touched task's dates, hours, ties and template links
    key_dates: dict[str, tuple[tasks.KeyDateRow, ...]] = field(default_factory=dict)
    items: tuple[tuple[int, str], ...] = ()           # the Today items taken off, each with its task
    closed: str = ""                                  # when
    now: tuple[str, ...] = ()                         # Now before


def _lines_of(m: Model, task_id: str, come: dict, today: date) -> list[Line]:
    t = m.tasks.get(task_id)
    if t is None or t.discarded or t.state == "Closed" or t.collection or t.recurrence:  # a routine task's next time isn't a date to set
        return []
    out = []
    d = None if is_project(t) else due_of(t, today)  # a project's own dates don't put it on Today (decision 1642)
    if d is not None and d.date <= today:
        out.append(Line(t.id, t.title, d.date, d.label))
    out += [Line(t.id, t.title, k.day, k.key_date.description or "Key date", k.key_date.id, k.starts) for k in come.get(task_id, ())]
    return out


def lines(m: Model, today: date) -> list[Line]:
    """Every date on Today that's today or past, the latest first, a task's own before its key dates on the same day."""
    come = key_dates_come(m, today)
    order = [a.subject for a in m.today_items() if a.subject]
    found = [x for task_id in order for x in _lines_of(m, task_id, come, today)]
    return sorted(found, key=lambda x: x.day, reverse=True)


def choices(today: date, workdays: Collection[int]) -> list[tuple[str, date]]:
    """The quick choices: Tomorrow and In a week as Later has them (a workday), and the next Monday, or the workday after it."""
    monday = today + timedelta(days=7 - today.weekday())
    return [("Tomorrow", later_day("1d", today, workdays)), ("Monday", on_a_workday(monday, workdays)), ("In a week", later_day("1w", today, workdays))]


def first_words(conn: sqlite3.Connection, m: Model, today: date) -> str:
    """The one line about the first day's overdue tasks (decision 1647): "14 overdue tasks were added."; "" when there were
    none, once its × was used, or once nothing overdue is left on Today."""
    n = get_state(conn, DUE_FIRST) or ""
    if not n.isdigit() or not int(n) or not any(x.day < today and not x.starts for x in lines(m, today)):
        return ""
    return "1 overdue task was added." if int(n) == 1 else f"{int(n)} overdue tasks were added."


def _moved(row: tasks.KeyDateRow, day: date) -> tasks.KeyDateRow:
    """A key date with its end (or its start alone) on ``day``, a window's start moved with it."""
    if row.end is None:
        return replace(row, start=day.isoformat())
    if row.start is None:
        return replace(row, end=day.isoformat())
    by = day - to_date(row.end)
    return replace(row, start=(to_date(row.start) + by).isoformat(), end=day.isoformat())


def change(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, new: Sequence[NewDate], at: datetime,
           model: Model | None = None, listed: Collection[str] | None = None) -> Outcome:
    """Give these their new dates (decisions 1645, 1646 and 1652), in one transaction. ``listed`` is the tasks whose own Due
    or Deadline had a line in the window (now's, when it isn't given): each keeps the date it has, or the one picked for it,
    whatever it's tied to. Any other task follows its ties, one picked for its key date alone too. Refused whole when a line isn't as it
    was shown, or a day is before today. The outcome's ``undo`` is an ``Undo``."""
    before, today = model_now(conn, model), at.date()
    if not new:
        raise EditError("Pick at least one new date.")
    now_lines = {x.key: x for x in lines(before, today)}
    for n in new:
        there = now_lines.get((n.task, n.key_date))
        if there is None or there.day != n.was:
            t = before.tasks.get(n.task)
            raise EditError(CHANGED.format(title=t.title if t is not None else n.task))
        if n.day < today:
            raise EditError(BEFORE_TODAY)
    new = [n for n in new if n.day != n.was]
    if not new:
        return Outcome("Nothing changed.")
    ids = list(dict.fromkeys(n.task for n in new))
    own = {t for t, k in now_lines if k is None} if listed is None else set(listed)
    leave = own | {n.task for n in new if n.key_date is None}
    on_now = tuple(current.stored(conn))
    links = tasks.all_links(conn)
    off: list[tuple[int, str]] = []
    key_rows: dict[str, tuple[tasks.KeyDateRow, ...]] = {}
    logged = tasks.Logged()
    with transaction(conn):
        mark = tasks.last_log(conn)
        for task_id in ids:
            days = {n.key_date: n.day for n in new if n.task == task_id}
            if any(k is not None for k in days):
                rows = tasks.key_date_rows(conn, task_id)
                key_rows[task_id] = tuple(rows)
                logged += tasks.set_key_dates(conn, task_id, [_moved(r, days[r.id]) if r.id in days else r for r in rows],
                                              at=at, via=VIA, settings=settings, leave=leave)
            if None in days:
                logged += tasks.update_task(conn, settings, task_id, at=at, via=VIA, leave=leave, due=days[None].isoformat())
        for task_id in ids:
            left = [x for k, x in now_lines.items() if k[0] == task_id and k not in {(n.task, n.key_date) for n in new}]
            if left or any(n.day <= today for n in new if n.task == task_id):
                continue
            for a in before.today_items():
                if a.subject == task_id:
                    agenda.close_item(conn, a.id, how="Removed", closed=stamp(at), closed_by=VIA)
                    off.append((a.id, task_id))
            current.put_down(conn, task_id)
        touched = tasks.logged_since(conn, mark)
        last = tasks.last_log(conn)
    moved = tasks.moved_words(logged)
    out = Outcome(f"{len(new)} new date{'' if len(new) == 1 else 's'}."
                  + (f" {len(off)} task{'' if len(off) == 1 else 's'} off Today until {'its day' if len(off) == 1 else 'their days'}." if off else "")
                  + (f" {moved}" if moved else ""), moved=moved)
    out.undo = Undo(last, {x: tasks.dates_of(before.task(x), links.get(x, ())) for x in touched}, key_rows, tuple(off), stamp(at), on_now)
    hand_back(out, write_touched_pages(conn, data_root, fs, at, out.problems, [*ids, *touched], before))
    log.info("new dates: %d, %d off Today", len(new), len(off))
    return out


def changed_since(conn: sqlite3.Connection, was: Undo) -> str:
    """The first task it touched that has changed since: anything newer in its status log, or its Today item closed again,
    opened or added since. "" for none."""
    for task_id in was.before:
        if conn.execute("SELECT 1 FROM status_log WHERE id > ? AND task = ? LIMIT 1", (was.last_log, task_id)).fetchone():
            return task_id
    for item_id, task_id in was.items:
        r = conn.execute("SELECT closed, closed_by FROM agenda_items WHERE id = ?", (item_id,)).fetchone()
        if r is None or r["closed"] != was.closed or r["closed_by"] != VIA or conn.execute(
                "SELECT 1 FROM agenda_items WHERE target = ? AND subject = ? AND closed IS NULL LIMIT 1", (TODAY, task_id)).fetchone():
            return task_id
    return ""


def undo(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, was: Undo, at: datetime,
         model: Model | None = None) -> Outcome:
    """The dates as they were, the ones that moved with them too, and the tasks back on Today and Now, in one step."""
    before = model_now(conn, model)
    other = changed_since(conn, was)
    if other:
        raise EditError(CHANGED_SINCE.format(title=before.task(other).title if other in before.tasks else other))
    with transaction(conn):
        for task_id, rows in was.key_dates.items():
            tasks.set_key_dates(conn, task_id, rows, at=at, via="Undo")
        for task_id, dates in was.before.items():
            tasks.put_dates_back(conn, settings, task_id, dates, at=at, via="Undo")
        for item_id, _ in was.items:
            agenda.reopen_item(conn, item_id)
        current.restore(conn, was.now, [x for _, x in was.items])
    out = Outcome("The dates are as they were.")
    hand_back(out, write_touched_pages(conn, data_root, fs, at, out.problems, list(was.before), before))
    log.info("new dates undone")
    return out
