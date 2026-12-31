"""Bulk today edit (release 5.339, the design workspace's docs/mods/today-bulk-edit-plan.md, decisions 1696 to 1716, in place
of New dates…, release 5.335): every task on Today, its dates by type, its state and Discard, changed in one go. No Qt.

``groups`` lists them as Today does: Now, then each priority band, a ``Row`` each with why it's there (``Row.why``), its
Reminder, Due and Deadline, and its open key dates. An ``Edit`` is what the owner changed on one. ``leaves`` says whether that
takes it off Today, and ``discardable`` which can be discarded together; the window asks both as it's filled in.

``apply`` makes the changes in one transaction, then writes the touched pages once. Each date changes only itself: a Due the
Due, a Deadline the Deadline, a key date its own days, a window whole. Everything else follows as when a date is changed
anywhere else (``tasks.update_task``), but a task the window showed keeps the Due it showed, or the one picked, whatever it's
tied to. Refused whole when a row isn't as it was shown, or anything in it can't be done.

``undo`` puts it all back in one step, and is refused once any task it would touch has changed since.

Taking a project off Today (release 5.342, ``off_today``) shares the row, the check (``check``), the save (``make``) and the
undo (``changed_since`` and ``put_back``).
"""
from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from pathlib import Path

from docrepo import agenda, current, tasks, ties
from docrepo.config import Settings
from docrepo.dates import long_date, stamp, to_date
from docrepo.db import get_state, transaction
from docrepo.edits import DISCARD_REASON, DUE, DUE_FIRST, PUT_ON_TODAY, REMINDER, EditError, Outcome, discard_problem, hand_back, model_now, write_all_pages, write_touched_pages
from docrepo.kinds import is_project
from docrepo.later import later_day, on_a_workday
from docrepo.lists import BULK_BY, day_picked, key_dates_come
from docrepo.model import TODAY, AgendaItem, Model, Task
from docrepo.safe_fs import SafeFS
from docrepo.views import project_text, today_bands

log = logging.getLogger(__name__)

NAME = "Bulk today edit…"
#: The status log's via for its lines.
VIA = BULK_BY
#: The group of the tasks on Now, before Today's bands ("" is Not ranked's).
NOW = "now"
#: A task's three dates, as docs.db and the window name them.
DATES = {"reminder": "Reminder", "due": "Due", "deadline": "Deadline"}
CHANGED = "{title} has changed since Bulk today edit was opened, so nothing was changed. Open it again."
CHANGED_SINCE = "{title} has changed since the bulk edit, so Undo would undo that too. Change back what you need by hand."
BEFORE_TODAY = "A new date can't be before today."
TIED = "It's tied to another date, so it can't be left without one. Untie it in Edit task."
FOLLOWS = "It comes from its Duration, and its Start is tied to another date, so it can't be left without one. Change those in Edit task."
REPEATS = "This reminder repeats, so it can't be cleared here. Change its repeat in Edit task."
ROUTINE = "A routine task's dates come from its repeat, which Edit task has."
NOT_TAKEN = "{title}: its {name} couldn't be changed here, so nothing was changed. Change it in Edit task."


@dataclass(frozen=True)
class KeyLine:
    """One of a task's open key dates: ``day`` is its end, or its start when that's all it has."""

    id: int
    day: date
    words: str
    start: str | None
    end: str | None
    come: bool

    @property
    def starts(self) -> bool:
        """A key date with only a start, which is never overdue."""
        return self.end is None


@dataclass(frozen=True)
class Row:
    """A task on Today, as the window shows it."""

    task: str
    title: str
    project: str
    state: str
    reminder: str | None
    due: str | None
    deadline: str | None
    keys: tuple[KeyLine, ...]
    why: tuple[str, ...]                    # "Reminder", "Due", "Deadline", "Key date", or "Added by you"
    item: int | None                        # its Today item; None for a task on Now that isn't on Today
    added: str = ""                         # when it went on Today, a stored time
    added_by: str = ""
    on_now: bool = False
    is_project: bool = False
    meeting: bool = False
    routine: bool = False
    #: The dates that can't be taken off, each with why (decision 1711).
    held: Mapping[str, str] = field(default_factory=dict)

    @property
    def used(self) -> bool:
        """Whether a reminder put it here and was used up doing it: there's none to clear."""
        return self.added_by == REMINDER and not self.reminder

    @property
    def facts(self) -> tuple:
        """What an ``Edit`` was made against."""
        return self.item, self.state, self.reminder, self.due, self.deadline, self.keys, self.routine

    def late(self, today: date) -> bool:
        """Whether one of the dates that put it on Today is before today."""
        own = _own(self, self.due, self.deadline, self.state)
        return (own is not None and own < today) or any(k.come and not k.starts and k.day < today for k in self.keys)


@dataclass(frozen=True)
class Group:
    """Now, or one of Today's priority bands."""

    key: str
    name: str
    rows: tuple[Row, ...]


@dataclass(frozen=True)
class Edit:
    """What the owner changed on one row: only the dates changed are in ``dates`` and ``keys``, each its new day as
    YYYY-MM-DD, or None to take it off."""

    task: str
    state: str | None = None
    dates: Mapping[str, str | None] = field(default_factory=dict)
    keys: Mapping[int, str | None] = field(default_factory=dict)
    discard: bool = False

    @property
    def count(self) -> int:
        """How many changes: a discard is one, whatever else was changed on the row."""
        return 1 if self.discard else (self.state is not None) + len(self.dates) + len(self.keys)


@dataclass(frozen=True)
class Undo:
    """What ``undo`` needs to put everything back."""

    last_log: int                                     # max(status_log.id) when it was done
    before: dict[str, tasks.Fields]                   # each touched task's state, dates, hours, ties and template links
    key_dates: dict[str, tuple[tasks.KeyDateRow, ...]] = field(default_factory=dict)
    discarded: tuple[str, ...] = ()                   # children first
    #: The agenda items it closed: each one's ID, target, subject, and when and by whom it was closed.
    items: tuple[tuple[int, str, str | None, str, str], ...] = ()
    now: tuple[str, ...] = ()                         # Now before
    changed: tuple[str, ...] = ()                     # the tasks changed, for their places on Now
    #: Each touched task's open Today item: its ID, when and by whom it was added, and its note, which a reminder can take over.
    on_today: dict[str, tuple[int, str, str, str]] = field(default_factory=dict)
    picked: frozenset[str] = frozenset()              # the repeating ones whose Reminder was a day the owner picked


# ---- what's on Today ----
def _why(a: AgendaItem | None, t: Task, keys: Iterable[KeyLine], today: date) -> tuple[str, ...]:
    out = ["Reminder"] if a is not None and a.added_by == REMINDER else []
    if not (t.recurrence or is_project(t) or t.state == "Closed"):
        name, day = ("Due", t.due) if t.due else ("Deadline", t.deadline)
        if day and to_date(day) <= today:
            out.append(name)
    if any(k.come for k in keys):
        out.append("Key date")
    return tuple(out) or ("Added by you",)


def row_of(m: Model, t: Task, a: AgendaItem | None, today: date, on_now: bool = False, come: Mapping | None = None) -> Row:
    here = {d.key_date.id for d in (come if come is not None else key_dates_come(m, today)).get(t.id, ())}
    keys = tuple(KeyLine(k.id, to_date(k.end or k.start), k.description or "Key date", k.start, k.end, k.id in here)  # type: ignore[arg-type]
                 for k in m.key_dates_of(t.id) if not k.done)
    held = {}
    tied = {f for f, tie in t.ties.items() if ties.counts_in(m, tie)}
    if "due" in tied:
        held["due"] = TIED
    elif "start" in tied and t.duration is not None and t.due:  # ``tasks.update_task`` gives it back at once
        held["due"] = FOLLOWS
    if t.reminder_repeat:
        held["reminder"] = REPEATS
    return Row(t.id, t.title, project_text(m, t.id), t.state, t.reminder, t.due, t.deadline, keys, _why(a, t, keys, today),
               a.id if a is not None else None, a.added if a is not None else "", a.added_by if a is not None else "", on_now,
               is_project(t), t.meeting, bool(t.recurrence), held)


def groups(m: Model, now: Sequence[str], today: date, workdays: Collection[int]) -> list[Group]:
    """Today's groups that have a task, in Today's own order (decision 1697): Now (``now``, ``current.listed``), whether or
    not each is on Today, then each band, its urgent tasks first. Notes with no task aren't listed."""
    come = key_dates_come(m, today)
    item = {a.subject: a for a in m.today_items() if a.subject}
    out = [Group(NOW, "Now", tuple(row_of(m, m.tasks[x], item.get(x), today, True, come) for x in now if x in m.tasks))]
    for key, name, items in today_bands(m, today, workdays, now):
        out.append(Group(key, name, tuple(row_of(m, m.tasks[a.subject], a, today, False, come) for a in items if a.subject in m.tasks)))
    return [g for g in out if g.rows]


def choices(today: date, workdays: Collection[int]) -> list[tuple[str, date]]:
    """A date's quick choices: Tomorrow and In a week as Later has them (a workday), and the next Monday, or the workday after it."""
    monday = today + timedelta(days=7 - today.weekday())
    return [("Tomorrow", later_day("1d", today, workdays)), ("Monday", on_a_workday(monday, workdays)), ("In a week", later_day("1w", today, workdays))]


def used_words(row: Row, today: date) -> str:
    """What a used reminder says in place of a date: "used today", or "used Mon 5 Oct"."""
    day = to_date(row.added[:10])
    return "used today" if day == today else f"used {long_date(day, today)}"


def first_words(conn: sqlite3.Connection, m: Model, today: date) -> str:
    """The one line about the first day's overdue tasks (decision 1647): "14 overdue tasks were added."; "" when there were
    none, once its × was used, or once nothing overdue is left on Today."""
    n = get_state(conn, DUE_FIRST) or ""
    if not n.isdigit() or not int(n):
        return ""
    come = key_dates_come(m, today)
    if not any(row_of(m, m.tasks[a.subject], a, today, False, come).late(today) for a in m.today_items() if a.subject in m.tasks):
        return ""
    return "1 overdue task was added." if int(n) == 1 else f"{int(n)} overdue tasks were added."


# ---- what a change does ----
def _own(row: Row, due: str | None, deadline: str | None, state: str) -> date | None:
    """The task's own date that can put it on Today: its Due, else its Deadline. A routine task's or a project's can't."""
    day = due or deadline
    return to_date(day) if day and not row.routine and not row.is_project and state != "Closed" else None


def leaves(row: Row, e: Edit, today: date) -> bool:
    """Whether a row leaves Today, and Now, at OK (decision 1708): closed or discarded; its Reminder set to a later day; a
    date that had come moved past today and none left; or such a date taken off, or the task Parked, with none left, when a
    date put it there (``lists.due_gone``'s rule, so not one that stays on Now)."""
    if e.discard or (e.state == "Closed" and row.state != "Closed"):
        return True
    remind = e.dates.get("reminder")
    if remind and to_date(remind) > today:
        return True
    state = e.state or row.state
    due, deadline = e.dates.get("due", row.due), e.dates.get("deadline", row.deadline)
    was, own = _own(row, row.due, row.deadline, row.state), _own(row, due, deadline, state)
    keys = {k.id: to_date(day) for k in row.keys if (day := e.keys.get(k.id, k.day.isoformat()))}
    left = (own is not None and own <= today) or any(day <= today for day in keys.values())
    moved = ((was is not None and was <= today and own is not None and own > today and any(e.dates.get(f) for f in ("due", "deadline")))
             or any(k.come and e.keys.get(k.id) and keys[k.id] > today for k in row.keys))
    if moved and not left:
        return True
    taken = (was is not None and was <= today and ("due" in e.dates or "deadline" in e.dates)) or any(k.come and k.id in e.keys for k in row.keys)
    if row.added_by != DUE or (row.on_now and state != "Parked"):
        return False
    return (e.state == "Parked" and row.state != "Parked") or (taken and not left)


def discardable(m: Model, wanted: Collection[str], today: date | None = None) -> tuple[set[str], dict[str, str]]:
    """Of the tasks to discard, those that can be, all together (decision 1713), and why each of the others can't: a task
    whose subtasks are all going too can go. ``today``: the day a meeting under one is held or still to come by (release 5.343),
    the computer's when it isn't given."""
    going, why = set(wanted), {}
    while True:
        stuck = {x: p for x in going if (p := discard_problem(m, x, going, today))}
        if not stuck:
            return going, why
        why.update(stuck)
        going -= set(stuck)


def _children_first(m: Model, ids: Collection[str]) -> list[str]:
    out: list[str] = []

    def visit(x: str) -> None:
        for y in m.children_of(x):
            if y in ids and y not in out:
                visit(y)
        if x not in out:
            out.append(x)
    for x in ids:
        visit(x)
    return out


def _moved(row: tasks.KeyDateRow, day: date) -> tasks.KeyDateRow:
    """A key date with its end (or its start alone) on ``day``, a window's start moved with it."""
    if row.end is None:
        return replace(row, start=day.isoformat())
    if row.start is None:
        return replace(row, end=day.isoformat())
    by = day - to_date(row.end)
    return replace(row, start=(to_date(row.start) + by).isoformat(), end=day.isoformat())


def check(m: Model, now: Sequence[str], shown: Mapping[str, Row], edits: Sequence[Edit], today: date, *, anywhere: bool = False,
          changed: str = CHANGED) -> None:
    """Refuse the whole save when a row isn't as it was shown (said as ``changed``), or a change on it can't be made.
    ``anywhere``: a row's task needn't be on Today or Now."""
    items = {a.subject: a for a in m.today_items() if a.subject}
    come = key_dates_come(m, today)
    for e in edits:
        was, t = shown.get(e.task), m.tasks.get(e.task)
        here = row_of(m, t, items.get(e.task), today, False, come) if t is not None and not t.discarded and (anywhere or e.task in items or e.task in now) else None
        if was is None or here is None or here.facts != was.facts:
            raise EditError(changed.format(title=was.title if was is not None else e.task))
        if e.discard:
            continue
        if any(day and to_date(day) < today for day in (*e.dates.values(), *e.keys.values())):
            raise EditError(BEFORE_TODAY)
        for f, day in e.dates.items():
            if was.routine and f == "due":
                raise EditError(f"{t.title}: {ROUTINE}")
            if not day and f in here.held:
                raise EditError(f"{t.title}: {here.held[f]}")
    why = discardable(m, {e.task for e in edits if e.discard}, today)[1]
    if why:
        raise EditError(next(iter(why.values())))


def _took(conn: sqlite3.Connection, before: Model, e: Edit) -> None:
    """Refuse the whole save when a change asked for isn't what docs.db has once they're all made: never said and not done."""
    if e.discard:
        return
    t, dates = tasks.get_task(conn, e.task), {r.id: r.end or r.start for r in tasks.key_date_rows(conn, e.task)} if e.keys else {}
    wrong = [name for f, name in DATES.items() if f in e.dates and getattr(t, f) != e.dates[f]]
    wrong += ["state"] if e.state is not None and t.state != e.state else []
    wrong += ["key date" for k, day in e.keys.items() if dates.get(k) != day]
    if wrong:
        raise EditError(NOT_TAKEN.format(title=before.task(e.task).title, name=wrong[0]))


@dataclass(frozen=True)
class Made:
    """What ``make`` did: the tasks that left Today, those the change touched, what moved with it, and what puts it back."""

    off: list[str]
    touched: list[str]
    moved: str
    undo: Undo


def make(conn: sqlite3.Connection, settings: Settings, before: Model, by_task: Mapping[str, Row], edits: Sequence[Edit], at: datetime,
         on_now: tuple[str, ...], *, via: str = VIA, also: Callable[[], None] | None = None) -> Made:
    """The changes in one transaction, already checked (``check``), with what ``undo`` needs. ``also``: the caller's own part of
    it, once the changes are made and before Today's items are closed for them."""
    today = at.date()
    # Every Due the window showed stays as shown, whatever it's tied to, but the ones changed there.
    leave = {r.task for r in by_task.values() if r.due and not r.routine} | {e.task for e in edits if "due" in e.dates}
    links = tasks.all_links(conn)
    open_before = {a.id: a for a in before.agenda if not a.closed}
    by_edit = {e.task: e for e in edits}
    going = [e.task for e in edits if e.discard]
    off = [e.task for e in edits if leaves(by_task[e.task], e, today)]
    key_rows: dict[str, tuple[tasks.KeyDateRow, ...]] = {}
    logged = tasks.Logged()
    with transaction(conn):
        mark = tasks.last_log(conn)
        for e in edits:
            if e.discard:
                continue
            try:
                if e.keys:
                    rows = tasks.key_date_rows(conn, e.task)
                    key_rows[e.task] = tuple(rows)
                    new = [_moved(r, to_date(day)) if (day := e.keys.get(r.id, "")) else r for r in rows if e.keys.get(r.id, "") is not None]  # type: ignore[arg-type]
                    logged += tasks.set_key_dates(conn, e.task, new, at=at, via=via, settings=settings, leave=leave)
                values = {**e.dates, **({"state": e.state} if e.state is not None else {})}
                if values:
                    logged += tasks.update_task(conn, settings, e.task, at=at, via=via, leave=leave, **values)
            except tasks.TaskError as err:
                raise EditError(f"{before.task(e.task).title}: {err}") from err
        for e in edits:
            _took(conn, before, e)
        if also is not None:
            also()
        for x in going:
            for a in before.agendas_on(x):
                agenda.close_item(conn, a.id, how="Removed", closed=stamp(at), closed_by=via)
        order = _children_first(before, going)
        for x in order:
            tasks.set_discarded(conn, settings, x, DISCARD_REASON, at=at, via=via)
        shut = {r["id"] for r in conn.execute("SELECT id FROM agenda_items WHERE closed IS NOT NULL")} & set(open_before)
        for x in off:
            item = by_task[x].item
            if item is not None and item not in shut:
                # one whose date went is DocRepo's to put back, should it have a date again today (``lists.due_for_today``)
                gone = by_task[x].added_by == DUE and not any((*by_edit[x].dates.values(), *by_edit[x].keys.values()))
                agenda.close_item(conn, item, how="Removed", closed=stamp(at), closed_by=DUE if gone else via)
            current.put_down(conn, x)
        closed = tuple((r["id"], r["target"], r["subject"], r["closed"], r["closed_by"]) for r in conn.execute(
            "SELECT id, target, subject, closed, closed_by FROM agenda_items WHERE closed IS NOT NULL ORDER BY id") if r["id"] in open_before)
        touched = [x for x in tasks.logged_since(conn, mark) if x in before.tasks]  # not one ``also`` made
        last = tasks.last_log(conn)
    was = Undo(last, {x: tasks.fields_of(before.task(x), links.get(x, ())) for x in touched}, key_rows, tuple(order), closed, on_now,
               tuple(e.task for e in edits), {a.subject: (a.id, a.added, a.added_by, a.note) for a in before.today_items() if a.subject in touched},
               frozenset(x for x in touched if before.task(x).reminder_repeat and day_picked(before, before.task(x))))
    return Made(off, touched, tasks.moved_words(logged), was)


def apply(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, shown: Sequence[Row], edits: Sequence[Edit], at: datetime,
          model: Model | None = None) -> Outcome:
    """Make every change in one transaction (decision 1714). ``shown`` is every row the window had. Any refusal changes
    nothing. The outcome's ``undo`` is an ``Undo``."""
    before = model_now(conn, model)
    by_task = {r.task: r for r in shown}
    edits = [e for e in edits if e.count]
    if not edits:
        return Outcome("Nothing changed.")
    on_now = tuple(current.stored(conn))
    check(before, on_now, by_task, edits, at.date())
    made = make(conn, settings, before, by_task, edits, at, on_now)
    n, off, moved = sum(e.count for e in edits), made.off, made.moved
    out = Outcome(f"{n} change{'' if n == 1 else 's'}." + (f" {len(off)} task{'' if len(off) == 1 else 's'} off Today." if off else "")
                  + (f" {moved}" if moved else ""), moved=moved)
    out.undo = made.undo
    _write(conn, data_root, fs, at, out, [*made.undo.changed, *made.touched], before, bool(made.undo.discarded))
    log.info("bulk today edit: %d changes on %d tasks, %d off Today, %d discarded", n, len(edits), len(off), len(made.undo.discarded))
    return out


def _write(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, at: datetime, out: Outcome, ids: Sequence[str], before: Model, all_pages: bool) -> None:
    """The pages the change can reach, or, with a task discarded or brought back, all of them, as Discard has it."""
    if all_pages:
        write_all_pages(conn, data_root, fs, at, out.problems, ids, before)
    else:
        hand_back(out, write_touched_pages(conn, data_root, fs, at, out.problems, ids, before))


# ---- Undo ----
def _used_since(conn: sqlite3.Connection, was: Undo) -> dict[str, str]:
    """The touched tasks whose reminder has come and been used up since, by itself, as one set to today is within a minute
    (``edits.reminders_to_today``), each with when. That's the bulk edit's own doing, so Undo puts it back too."""
    return {r["task"]: r["at"] for r in conn.execute("SELECT task, at FROM status_log WHERE id > ? AND field = 'Reminder' AND via = ? ORDER BY id",
                                                     (was.last_log, PUT_ON_TODAY)) if r["task"] in was.before}


def _put_there(conn: sqlite3.Connection, was: Undo, used: Mapping[str, str]) -> dict[str, int]:
    """The Today items those reminders made, on tasks the bulk edit had taken off Today."""
    old = {i for i, *_ in was.on_today.values()}
    return {r["subject"]: int(r["id"]) for r in conn.execute("SELECT id, subject, added FROM agenda_items WHERE target = ? AND added_by = ? AND closed IS NULL", (TODAY, REMINDER))
            if r["id"] not in old and used.get(r["subject"]) == r["added"]}


def changed_since(conn: sqlite3.Connection, was: Undo) -> str:
    """The first task it touched that has changed since: anything newer in its status log but its reminder used up by itself, or
    an agenda item it closed closed again, opened or added since. "" for none."""
    for task_id in was.before:
        if conn.execute("SELECT 1 FROM status_log WHERE id > ? AND task = ? AND NOT (field = 'Reminder' AND via = ?) LIMIT 1",
                        (was.last_log, task_id, PUT_ON_TODAY)).fetchone():
            return task_id
    made = _put_there(conn, was, _used_since(conn, was))
    for item_id, target, subject, closed, closed_by in was.items:
        r = conn.execute("SELECT closed, closed_by FROM agenda_items WHERE id = ?", (item_id,)).fetchone()
        if r is None or r["closed"] != closed or r["closed_by"] != closed_by or (subject and conn.execute(
                "SELECT 1 FROM agenda_items WHERE target = ? AND subject = ? AND closed IS NULL AND id <> ? LIMIT 1",
                (target, subject, made.get(subject, 0))).fetchone()):
            return subject or target
    return ""


def undo(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, was: Undo, at: datetime,
         model: Model | None = None) -> Outcome:
    """Everything as it was, what moved with it too, in one step."""
    before = model_now(conn, model)
    other = changed_since(conn, was)
    if other:
        raise EditError(CHANGED_SINCE.format(title=before.task(other).title if other in before.tasks else other))
    put_back(conn, settings, was, at)
    out = Outcome("Everything is as it was.")
    _write(conn, data_root, fs, at, out, list(dict.fromkeys([*was.changed, *was.before])), before, bool(was.discarded))
    log.info("bulk today edit undone")
    return out


def put_back(conn: sqlite3.Connection, settings: Settings, was: Undo, at: datetime) -> None:
    """``undo``'s change, in one transaction, or the caller's."""
    with transaction(conn):
        used = _used_since(conn, was)
        for item_id in _put_there(conn, was, used).values():
            agenda.close_item(conn, item_id, how="Removed", closed=stamp(at), closed_by="Undo")
        for task_id in used:
            if task_id in was.on_today:
                item_id, *own = was.on_today[task_id]
                conn.execute("UPDATE agenda_items SET added = ?, added_by = ?, note = ? WHERE id = ?", (*own, item_id))
        new_ids: dict[int, int] = {}
        for task_id, rows in was.key_dates.items():
            new_ids.update(tasks.put_key_dates_back(conn, task_id, rows, at=at, via="Undo"))
        for task_id, fields in was.before.items():
            tasks.put_fields_back(conn, settings, task_id, fields, at=at, via="Undo", key_ids=new_ids,
                                  reminder_via=VIA if task_id in was.picked else "Undo")  # so it's still a day the owner picked (``lists.day_picked``)
        for task_id in reversed(was.discarded):  # parents first
            tasks.set_discarded(conn, settings, task_id, None, at=at, via="Undo")
        for item_id, *_ in was.items:
            agenda.reopen_item(conn, item_id)
        current.restore(conn, was.now, was.changed)


__all__ = ["NAME", "NOW", "TODAY", "VIA", "DATES", "KeyLine", "Row", "Group", "Edit", "Undo", "groups", "choices", "leaves", "discardable",
           "check", "make", "apply", "undo", "put_back", "changed_since", "first_words", "used_words"]
