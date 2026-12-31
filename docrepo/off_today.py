"""Taking a project off Today (release 5.342, the design workspace's docs/mods/work-and-places-plan.md, decisions 1717 to
1727): what under it brings it back, so nothing is forgotten, and the change itself. No Qt; ``ui/off_today.py`` asks.

``comes_back`` is the day a task goes on Today by itself: the first day ``lists.reminders_due`` or ``lists.due_for_today``
picks it, worked out from its dates rather than by stepping through the days. ``view`` is what the window shows: the project,
and every open task under it, soonest back first. A meeting isn't one of them, and never counts (decision 1720).

``apply`` makes it one save: the rows' dates and states, the steps added, the project's Reminder, and the project off Today
and off Now. ``undo`` puts it all back and discards the steps. The row, its check, its save and its undo are Bulk today
edit's (``today_bulk``).
"""
from __future__ import annotations

import logging
import sqlite3
from collections import ChainMap
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from pathlib import Path

from docrepo import agenda, current, project_page, tasks, ties, today_bulk
from docrepo.config import Settings
from docrepo.dates import long_date, stamp, to_date, workday_numbers
from docrepo.db import transaction
from docrepo.edits import DUE, PUT_ON_TODAY, REMINDER, REPEATS, EditError, Outcome, hand_back, model_now, write_touched_pages
from docrepo.kinds import is_project, is_work
from docrepo.later import later_day
from docrepo.lists import OFF_BY, day_began, day_picked, days_come, due_gone, key_dates_come
from docrepo.model import TODAY, Model, Task
from docrepo.safe_fs import SafeFS
from docrepo.schedule import due_of
from docrepo.today_bulk import Edit, Row

log = logging.getLogger(__name__)

NAME = "Off Today"
#: The status log's via for its lines, and who made its steps.
VIA = OFF_BY
UNDONE_REASON = "Off Today undone"
CHANGED = "{title} has changed since this window was opened, so nothing was changed. Close it and take the project off again."
CHANGED_SINCE = "{title} has changed since the project was taken off Today, so Undo would undo that too. Change back what you need by hand."
NOT_THERE = "{title} isn't an open project on Today any more, so nothing was changed."
AFTER_TODAY = "Pick a day after today: today it would come straight back."
NO_TITLE = "A step needs some words."
#: Said in the caution colours when no date under it, or its own, puts it back on Today (decision 1718).
NOTHING = "Nothing here will bring it back. Pick a day below."
NOTHING_PARKED = "Nothing here will bring it back while it's parked."
#: How many tasks with no day are listed before the rest fold (decision 1721).
NO_DAY_SHOWN = 8


# ---- when a task comes back (decisions 1719 and 1720) ----
@dataclass(frozen=True)
class Back:
    """When a task is next on Today: ``here`` now, or on ``day``, by its ``what`` ("Reminder", "Due", "Deadline", or a key
    date's own words, ``key`` true). Neither: nothing brings it back."""

    day: date | None = None
    what: str = ""
    key: bool = False
    here: bool = False

    def __bool__(self) -> bool:
        return self.here or self.day is not None


NEVER = Back()


class Board:
    """Today as it is, read once for many tasks: what's on it, and what was taken off since the day began, which a date
    already come doesn't put back until tomorrow (``lists.due_for_today``). ``at``: now. One whose date has gone leaves Today
    within a minute (``lists.due_gone``), so it isn't on it here, unless it's on Now (``on_now``)."""

    def __init__(self, m: Model, at: datetime, settings: Settings, on_now: Collection[str] = ()) -> None:
        self.today = at.date()
        self.workdays = workday_numbers(settings.workdays)
        since = day_began(self.today, settings)
        self.begun = stamp(at) >= since
        self.here = {a.subject for a in m.open_items_for(TODAY) if a.subject} - {a.subject for a in due_gone(m, self.today, on_now)}
        self.off = {a.subject for a in m.agenda if a.target == TODAY and a.subject and a.closed and a.closed >= since and a.closed_by != DUE}


def comes_back(m: Model, t: Task, board: Board, *, leaving: bool = False, picked: bool = False) -> Back:
    """The day DocRepo puts ``t`` on Today by itself, by the rules in ``lists``:

    - a Reminder ahead that holds it back (``lists.held_back``) is the day, whatever else it has;
    - else the soonest of its Due (its Deadline when it has none), its open key dates and its Reminder, which is then a
      repeating one's next time. A date already come is today; or tomorrow, when it was taken off Today today;
    - a routine task by its Reminder only, and a project by its Reminder or a key date;
    - a closed, discarded or Parked task never, nor a meeting or a collection.

    ``leaving``: it's being taken off Today now. ``picked``: its Reminder is one being picked now, so it holds."""
    if t.meeting or t.collection or t.discarded or t.state == "Closed":
        return NEVER
    if t.id in board.here and not leaving:
        return Back(here=True)
    if not is_work(t):
        return NEVER
    today = board.today
    remind = to_date(t.reminder[:10]) if t.reminder else None
    if remind is not None and remind > today and (not t.reminder_repeat or picked or day_picked(m, t)):
        return Back(remind, REMINDER)
    found: list[tuple[date, int, Back]] = []
    if remind is not None:
        day = max(remind, today)
        found.append((day, 0, Back(day, REMINDER)))
    if not t.recurrence:
        first = today + timedelta(days=1) if (board.begun if leaving else t.id in board.off) else today
        due = None if is_project(t) else due_of(t, today)
        if due is not None:
            day = max(due.date, first)
            found.append((day, 1, Back(day, "Due" if t.due else "Deadline")))
        for k in m.key_dates_of(t.id):
            if not k.done and (k.end or k.start):
                day = max(to_date(k.end or k.start), first)  # type: ignore[arg-type]
                found.append((day, 2, Back(day, k.description or "Key date", key=True)))
    return min(found, key=lambda x: x[:2])[2] if found else NEVER


def day_words(day: date, today: date) -> str:
    return "later today" if day <= today else long_date(day, today)


#: A task that comes back: its ID ("" for a step not made yet), its title, and when.
Found = tuple[str, str, Back]


def soonest(backs: Iterable[Found]) -> Found | None:
    """The one that comes back first, one on Today now before any other, else the first of the same day."""
    best: Found | None = None
    for x in backs:
        b = x[2]
        if b.here:
            return x
        if b and (best is None or b.day < best[2].day):  # type: ignore[operator]
            best = x
    return best


# ---- what the window shows (decision 1718) ----
@dataclass(frozen=True)
class Line:
    """An open task under the project, and when it's back."""

    row: Row
    back: Back
    parked: bool = False


@dataclass(frozen=True)
class View:
    project: Row
    back: Back                      # by the project's own Reminder or key dates, once it's off Today
    update: str                     # its latest update's words, "" for none
    lines: tuple[Line, ...]         # soonest back first, then those with no day, then the parked ones, each in the tree's order
    board: Board

    @property
    def rows(self) -> list[Row]:
        return [self.project, *(x.row for x in self.lines)]


def asks(m: Model, task_id: str | None) -> bool:
    """Whether taking this task off Today asks first (decision 1717): an open project, Parked too."""
    t = m.tasks.get(task_id) if task_id else None
    return is_project(t) and t is not None and t.state != "Closed"


def under(m: Model, project: str) -> list[Task]:
    """Every open task under it, at any depth, inner projects and their tasks too, in the tree's order; not a meeting or a
    collection, whose own tasks are (decision 1720)."""
    return [t for x in m.descendants_of(project) if (t := m.tasks.get(x)) is not None and not (t.discarded or t.state == "Closed" or t.meeting or t.collection)]


def view(m: Model, project: str, at: datetime, settings: Settings, on_now: Collection[str] = ()) -> View:
    board, today = Board(m, at, settings, on_now), at.date()
    come = key_dates_come(m, today)
    item = {a.subject: a for a in m.today_items() if a.subject}
    t = m.task(project)

    def row(x: Task) -> Row:
        return today_bulk.row_of(m, x, item.get(x.id), today, x.id in on_now, come)

    lines = [Line(row(x), b := comes_back(m, x, board), x.state == "Parked" and not b.here) for x in under(m, project)]
    lines.sort(key=lambda x: (x.parked, not x.back.here, x.back.day or date.max))
    told = project_page.updates(m, t)
    return View(row(t), comes_back(m, t, board, leaving=True), told[0][1] if told else "", tuple(lines), board)


class _Dates:
    """The model with some tasks' dates as they're about to be, as ``ties`` reads it."""

    def __init__(self, m: Model) -> None:
        self.changed: dict[str, Task] = {}
        self.tasks = ChainMap(self.changed, m.tasks)
        self.key_dates_of = m.key_dates_of


def _placed(m: Model, v: View, edits: Sequence[Edit]) -> dict[str, Task]:
    """Every task ``edits`` would change, as OK would leave it: those edited, and those anywhere tied to a date that moves, near
    or far. ``tasks.update_task`` and ``tasks.follow`` worked out on the model, an edit at a time in their order, with the
    same ``leave`` as ``today_bulk.make``'s: a task the window shows with a Due keeps it."""
    now, days = _Dates(m), v.board.workdays
    leave = {r.task for r in v.rows if r.due and not r.routine} | {e.task for e in edits if "due" in e.dates}

    def put(t: Task, following: bool = False, **new: object) -> Task:
        if len(t.ties) == 2:
            new["duration"] = None  # the length comes from its ties
        new = tasks.worked_out(t, new, days)[0]
        out = replace(t, **{f: new[f] for f in ("state", "start", "due", "reminder", "duration") if f in new})  # type: ignore[arg-type]
        if not following and out.state != "Closed":  # a date changed by hand keeps its tie, with a new gap
            for f, tie in t.ties.items():
                day, ref = getattr(out, f), ties.ref_in(now, tie)  # type: ignore[arg-type]
                if day and ref and ties.counts_in(now, tie) and ties.landing(ref, tie, days).isoformat() != day:  # type: ignore[arg-type]
                    out = replace(out, ties={**out.ties, f: ties.regapped(tie, ref, to_date(day), days)})
        now.changed[t.id] = out
        return out

    for e in edits:
        t = now.tasks[e.task]
        made = put(t, **e.dates, **({"state": e.state} if e.state else {}))
        if (made.start, made.due) == (t.start, t.due):
            continue
        for x in ties.chain(lambda y: ties.own_followers_in(m, y), ties.own_followers_in(m, e.task)):
            f = now.tasks[x]
            lands = {k: ties.landing_in(now, tie, days) for k, tie in f.ties.items() if ties.counts_in(now, tie)}  # type: ignore[arg-type]
            changes = ties.placement(f, lands, days)
            if changes and not f.discarded and f.state != "Closed":
                put(f, **({} if x in leave else {"following": True, **changes}))
    return now.changed


def outlook(m: Model, v: View, edits: Sequence[Edit]) -> dict[str, Back]:
    """When each task the window shows is back, once ``edits`` are made: those edited, and those whose own dates follow one that
    moves. The rest are back as ``v`` says."""
    edits = [e for e in edits if e.count]
    if not edits:
        return {}
    rows, by, today, out = {r.task: r for r in v.rows}, {e.task: e for e in edits}, v.board.today, {}
    come = key_dates_come(m, today)
    for x, t in _placed(m, v, edits).items():
        row, e = rows.get(x), by.get(x)
        if row is None:
            continue
        leaving = row is v.project or (e is not None and today_bulk.leaves(row, e, today))
        # a date put it on Today, and it has none come any more (``lists.due_gone``)
        gone = row.added_by == DUE and not (row.on_now and t.state != "Parked") and not days_come(t, come, today)
        out[x] = comes_back(m, t, v.board, leaving=leaving or gone, picked=e is not None and "reminder" in e.dates)
    return out


@dataclass(frozen=True)
class Step:
    """A next step to make under the project (decision 1724), with a Reminder, a Due, or neither."""

    title: str
    reminder: str | None = None
    due: str | None = None

    def back(self, today: date) -> Back:
        day = self.reminder or self.due
        return Back(max(to_date(day), today), REMINDER if self.reminder else "Due") if day else NEVER


def in_a_week(today: date, workdays: Collection[int]) -> date:
    """The day the main button offers when nothing brings it back (decision 1725): Later's 1 week."""
    return later_day("1w", today, workdays)


def next_words(project: str, found: Found | None, today: date, parked: bool = False) -> str:
    """The window's line on what comes back next (decision 1718); the project's own date is said as its."""
    if found is None:
        return NOTHING_PARKED if parked else NOTHING
    task, name, b = found
    if b.here:
        return f"{name} is on Today now"
    if task == project:
        name = f"its key date, {b.what}" if b.key and b.what != "Key date" else f"its {b.what if not b.key else 'key date'}"
    return f"Back on Today {day_words(b.day, today)}: {name}"  # type: ignore[arg-type]


# ---- OK (decision 1726) ----
@dataclass(frozen=True)
class Undo:
    was: today_bulk.Undo
    project: str
    steps: tuple[str, ...] = ()


def _ticked(m: Model, was: Row, now: Row) -> bool:
    """Whether a row differs only by what the minute's tick does by itself: its Reminder used up (or on to its next time), its
    date putting it on Today, or its date's going taking it off."""
    if (was.state, was.due, was.deadline, was.keys, was.routine) != (now.state, now.due, now.deadline, now.keys, now.routine):
        return False
    if was.item != now.item:
        put = was.item is None and now.added_by in (REMINDER, DUE)
        taken = now.item is None and any(a.id == was.item and a.closed_by == DUE for a in m.agenda)
        if not (put or taken):
            return False
    if was.reminder == now.reminder:
        return True
    last = next((e for e in reversed(m.status_log_of(was.task)) if e.field == "Reminder"), None)
    return last is not None and last.via in (PUT_ON_TODAY, REPEATS)


def _differ(m: Model, shown: View, now: View, edits: Sequence[Edit]) -> list[tuple[Row | None, Row | None]]:
    """Each row that isn't as it was shown, before and now, None where it wasn't or isn't there. What only the tick changed
    counts on a row changed in the window alone, and not on the project's own: OK takes that off Today whatever put it there."""
    here, was = {r.task: r for r in now.rows}, {r.task: r for r in shown.rows}
    mine = {e.task for e in edits if e.count} - {shown.project.task}
    out = []
    for x in dict.fromkeys([*was, *here]):
        a, b = was.get(x), here.get(x)
        if a is None or b is None or a.title != b.title or (a.facts != b.facts and (x in mine or not _ticked(m, a, b))):
            out.append((a, b))
    return out


#: A row's facts, as ``changes`` names them.
_FACTS = {"title": "title", "state": "state", "reminder": "Reminder", "due": "Due", "deadline": "Deadline", "keys": "key dates", "item": "place on Today",
          "routine": "repeat"}


def changes(m: Model, shown: View, now: View, edits: Sequence[Edit]) -> list[str]:
    """What has changed since the window was opened that OK refuses for, a few words each; [] for nothing."""
    out = []
    for a, b in _differ(m, shown, now, edits):
        if a is None:
            out.append(f"{b.title} has been added")  # type: ignore[union-attr]
        elif b is None:
            out.append(f"{a.title} isn't an open task under it any more")
        else:
            what = [words for f, words in _FACTS.items() if getattr(a, f) != getattr(b, f)]
            many = len(what) > 1 or what == ["key dates"]
            out.append(f"{b.title}: its {' and '.join(what) if len(what) < 3 else ', '.join(what[:-1]) + ' and ' + what[-1]} {'have' if many else 'has'} changed")
    return out


def _check(before: Model, now: View, shown: View, edits: Sequence[Edit], steps: Sequence[Step], on_now: Sequence[str]) -> None:
    """Refuse the whole save when anything the window showed has changed, but by the tick on a row left alone, or a change
    can't be made."""
    today = now.board.today
    for a, b in _differ(before, shown, now, edits):
        raise EditError(CHANGED.format(title=(b or a).title))  # type: ignore[union-attr]
    today_bulk.check(before, on_now, {r.task: r for r in now.rows}, edits, today, anywhere=True, changed=CHANGED)
    for e in edits:
        remind = e.dates.get("reminder")
        if e.task == shown.project.task and remind and to_date(remind) <= today:
            raise EditError(AFTER_TODAY)
    for s in steps:
        if not s.title.strip():
            raise EditError(NO_TITLE)
        if any(day and to_date(day) < today for day in (s.reminder, s.due)):
            raise EditError(today_bulk.BEFORE_TODAY)


def _said(m: Model, project: str, at: datetime, settings: Settings, on_now: Collection[str]) -> str:
    """What brings it back, from what's stored now: "Get a crane quote comes back Fri 8 Jan."."""
    board = Board(m, at, settings, on_now)
    found = soonest((x.id, x.title, comes_back(m, x, board)) for x in (m.task(project), *under(m, project)))
    if found is None:
        return "Nothing under it comes back by itself."
    task, title, b = found
    if b.here:
        return f"{title} is on Today now."
    return f"{'It' if task == project else title} comes back {day_words(b.day, board.today)}."  # type: ignore[arg-type]


def apply(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, shown: View, edits: Sequence[Edit], steps: Sequence[Step],
          how: str, at: datetime, model: Model | None = None) -> Outcome:
    """Everything the window has, in one transaction. ``edits`` may have the project's own, its Reminder; ``how`` is the
    Today item's "Done" or "Removed". The project's state stays as it is, and nothing is logged as progress (decision 1727).
    Any refusal changes nothing. The outcome's ``undo`` is an ``Undo``."""
    before = model_now(conn, model)
    project = shown.project.task
    title = shown.project.title
    item = next((a for a in before.today_items() if a.subject == project), None)
    if item is None or not asks(before, project):
        raise EditError(NOT_THERE.format(title=title))
    on_now = tuple(current.stored(conn))
    edits = [e for e in edits if e.count]
    here = view(before, project, at, settings, on_now)
    _check(before, here, shown, edits, steps, on_now)
    made: list[str] = []

    def also() -> None:
        agenda.close_item(conn, item.id, how=how, closed=stamp(at), closed_by="Today")
        current.put_down(conn, project)
        for s in steps:
            made.append(tasks.create_task(conn, settings, title=" ".join(s.title.split()), at=at, created_by=VIA, parents=[project],
                                          reminder=s.reminder, due=s.due))

    done = today_bulk.make(conn, settings, before, {r.task: r for r in here.rows}, edits, at, on_now, via=VIA, also=also)
    was, changed = done.undo, tuple(dict.fromkeys([project, *done.undo.changed]))
    # Its own fields are kept too, though nothing on it may have changed: a later change to it refuses Undo as a row's does.
    kept = was.before if project in was.before else {**was.before, project: tasks.fields_of(before.task(project), tasks.all_links(conn).get(project, ()))}
    out = Outcome("", moved=done.moved)
    out.undo = Undo(replace(was, before=kept, changed=changed,
                            on_today={**was.on_today, project: (item.id, item.added, item.added_by, item.note)}), project, tuple(made))
    hand_back(out, write_touched_pages(conn, data_root, fs, at, out.problems, [x for x in dict.fromkeys([*changed, *made, *done.touched]) if x != project], before,
                                      alone=(project,)))
    now = out.model if out.model is not None else Model(conn)
    out.message = f"{title} is off Today. {_said(now, project, at, settings, current.stored(conn))}" + (f" {done.moved}" if done.moved else "")
    log.info("project off Today: %s as %s, %d changes, %d steps", project, how, sum(e.count for e in edits), len(made))
    return out


# ---- Undo ----
#: Where something would name a step made here, once it's been used (``split._NAMING``'s, and what's tied to its dates).
_NAMING: Mapping[str, str] = {"task_parents": "parent", "task_pages": "task", "document_uses": "task", "task_pins": "task", "waits": "task",
                              "t_mails": "task", "task_ties": "source", "task_dates": "task", "meeting_links": "task", "saved_copies": "task"}


def _used(conn: sqlite3.Connection, was: Undo) -> str:
    """The first step made here that has been changed or used since: a newer line in its status log, but its Reminder used up by itself;
    something filed on it or under it; or an agenda item of anyone's but its own dates'. "" for none."""
    for x in was.steps:
        if conn.execute("SELECT 1 FROM status_log WHERE id > ? AND task = ? AND NOT (field = 'Reminder' AND via = ?) LIMIT 1", (was.was.last_log, x, PUT_ON_TODAY)).fetchone():
            return x
        if any(conn.execute(f"SELECT 1 FROM {table} WHERE {column} = ? LIMIT 1", (x,)).fetchone() for table, column in _NAMING.items()):  # noqa: S608 - a column or table name of DocRepo's own; values are parameters
            return x
        if conn.execute("SELECT 1 FROM captures WHERE task = ? OR created_task = ? OR filed_to = ? LIMIT 1", (x, x, x)).fetchone():
            return x
        if conn.execute("SELECT 1 FROM agenda_items WHERE target = ? OR (subject = ? AND (target <> ? OR added_by NOT IN (?, ?) OR (closed IS NOT NULL AND closed_by <> ?))) LIMIT 1",
                        (x, x, TODAY, REMINDER, DUE, DUE)).fetchone():
            return x
        if x in current.stored(conn):
            return x
    return ""


def undo(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, was: Undo, at: datetime, model: Model | None = None) -> Outcome:
    """The project on Today and on Now where it was, every date and state as it was, and the steps made discarded, in one
    step. Refused, changing nothing, once any of them has changed or been used."""
    before = model_now(conn, model)
    other = today_bulk.changed_since(conn, was.was) or _used(conn, was)
    if other:
        raise EditError(CHANGED_SINCE.format(title=before.task(other).title if other in before.tasks else other))
    with transaction(conn):
        today_bulk.put_back(conn, settings, was.was, at)
        for x in was.steps:
            for a in before.agendas_on(x):
                agenda.close_item(conn, a.id, how="Removed", closed=stamp(at), closed_by="Undo")
            tasks.set_discarded(conn, settings, x, UNDONE_REASON, at=at, via="Undo")
    n = len(was.steps)
    out = Outcome(f"{before.task(was.project).title} is back on Today, as it was." + (f" The {'step' if n == 1 else f'{n} steps'} made {'is' if n == 1 else 'are'} discarded." if n else ""))
    hand_back(out, write_touched_pages(conn, data_root, fs, at, out.problems, [x for x in dict.fromkeys([*was.was.changed, *was.was.before, *was.steps]) if x != was.project],
                                      before, alone=(was.project,)))
    log.info("project off Today undone: %s", was.project)
    return out


__all__ = ["NAME", "VIA", "Back", "Board", "Line", "Step", "Undo", "View", "apply", "asks", "changes", "comes_back", "day_words", "in_a_week", "next_words",
           "outlook", "soonest", "under", "undo", "view"]
