"""The browse tool's lists: Overdue and next 7 days, Reminders, Waiting on others, Assigned to me, Urgent,
and No dates or hours. Each holds open tasks only, soonest first. Overdue and next 7 days also has the key dates that are
overdue or due soon (release 5.31, decision 150), each a row of its own (``key_dates_due``). Today shows the reminders
whose day has come (release 5.36, ``reminders_due``).
"""
from __future__ import annotations

from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import date, time

from docrepo import key_dates, waits
from docrepo.config import Settings
from docrepo.dates import day_diff, to_date
from docrepo.model import DUE_BY, TODAY, AgendaItem, Model, Task
from docrepo.kinds import is_project, is_work
from docrepo.schedule import due_of


@dataclass(frozen=True)
class TaskList:
    id: str
    label: str
    matches: Callable[[Task, date, str | None], bool]
    #: The date the list sorts by and shows; None means days until due.
    date_of: Callable[[Task, date], date | None] | None = None


def _due_soon(t: Task, today: date, me: str | None) -> bool:
    """Overdue or due in the next 7 days. A meeting isn't something to get done, whatever its dates, so it's left out
    (release 5.82); the tasks under it count by their own dates."""
    due = due_of(t, today)
    return not t.recurrence and not t.meeting and due is not None and day_diff(today, due.date) <= 7


def _reminder_soon(t: Task, today: date, me: str | None) -> bool:
    return bool(t.reminder) and day_diff(today, to_date(t.reminder)) <= 7


def _unplanned(t: Task, today: date, me: str | None) -> bool:
    has_people = bool(t.leads or t.assignees)
    has_hours = bool((t.leads and t.lead_hours) or (t.assignees and t.assignee_hours))
    return has_people and (not has_hours or (not t.recurrence and not t.due and not t.deadline))


LISTS = (
    # Routine tasks are left out, or a weekly meeting would always be on it, and so are meetings (release 5.82).
    TaskList("due", "Overdue and next 7 days", _due_soon),
    TaskList("reminders", "Reminders", _reminder_soon, lambda t, today: to_date(t.reminder) if t.reminder else None),
    TaskList("waiting", "Waiting on others", lambda t, today, me: bool(t.assignees) and me not in t.assignees),
    TaskList("mine", "Assigned to me", lambda t, today, me: me in t.assignees),
    TaskList("urgent", "Urgent", lambda t, today, me: t.urgent),
    TaskList("unplanned", "No dates or hours", _unplanned),
)


def key_dates_due(model: Model, today: date, me: str | None = None, mine_only: bool = False) -> list[key_dates.Due]:
    """The key dates on Overdue and next 7 days and Today's Overdue and Next 7 days (release 5.31, decisions 148 and 150):
    open ones on open tasks, overdue or due (or starting) in the next 7 days, soonest first, each a row of its own. With
    Mine only, those on tasks I lead or am assigned to."""
    ids = {t.id for t in model.tasks.values() if me in t.leads or me in t.assignees} if mine_only else None
    return key_dates.due(model, today, task_ids=ids)


def reminders_due(model: Model, today: date) -> list[Task]:
    """Today's Reminders (item 77, decisions 236 and 237): open tasks whose reminder has come, today or before, the oldest
    first. A reminder still to come stays on the Reminders list until its day."""
    reminders = next(x for x in LISTS if x.id == "reminders")
    return [t for t in list_tasks(model, reminders, today, None) if to_date(t.reminder) <= today]


def before_reminder(reminder: str | None, due: str | None, deadline: str | None) -> bool:
    """Whether a task's date, its Due or else its Deadline, is before its Reminder, which holds it back from Today until
    then (release 5.335, decision 1643): the task forms say so."""
    day = due or deadline
    return bool(reminder and day and day < reminder)


#: What the task forms say then (decision 1643), without refusing.
BEFORE_REMINDER = "It's due before this reminder."


def key_dates_come(model: Model, today: date) -> dict[str, list[key_dates.Due]]:
    """Each open task's open key dates whose day has come (release 5.335, decision 1652), soonest first: an end today or
    before, or, for one with only a start, that start, until it's done or moved. A start is never overdue."""
    out: dict[str, list[key_dates.Due]] = {}
    for task_id, kds in model.key_dates.items():
        t = model.tasks.get(task_id)
        if t is None or not is_work(t):
            continue
        come = [key_dates.Due(t, kd, day, not kd.end, bool(kd.end) and day < today)
                for kd in kds if not kd.done and (day := to_date(kd.end or kd.start)) <= today]
        if come:
            out[task_id] = sorted(come, key=lambda d: (d.day, d.key_date.pos))
    return out


def reminder_time(settings: Settings) -> time:
    """Settings' time for each day's reminders, 08:00 when it can't be read."""
    try:
        return time.fromisoformat(settings.reminder_time)
    except ValueError:
        return time(8, 0)


def day_began(today: date, settings: Settings) -> str:
    """When Today's day begins, as a stored time (release 5.335, decision 1641): at the reminder time, when due tasks come.
    A due task taken off Today from then on stays off for the day; one taken off before it, after midnight say, was taken off
    the day before, so it's back that morning. The one place for the rule: ``due_for_today`` and ``edits.due_waiting``."""
    return f"{today.isoformat()} {reminder_time(settings):%H:%M:%S}"


#: The status log's via of Bulk today edit's changes (release 5.339).
BULK_BY = "Bulk today edit"
#: And of those made as a project is taken off Today (release 5.342).
OFF_BY = "Off Today"
#: The status log's via when Later, Bulk today edit or Off Today set a Reminder, and Log progress with no Update kept (its Back on Today).
PICKED_BY = ("Later", "Log progress", BULK_BY, OFF_BY)


def day_picked(model: Model, t: Task, before_last: bool = False, besides: int | None = None) -> bool:
    """Whether a repeating task's Reminder is a day the owner picked for it, rather than the repeat's next time (release
    5.335, decision 1643). What's stored says so: it's its open wait's follow-up; or the status log's last Reminder line is
    Later's, Bulk today edit's, Off Today's or Log progress's, or a capture's (an Update, Log progress's too), unless that capture ended a wait and so put
    back the reminder kept with it; or Later took its Today item off since that line, to the very day the repeat was on, which
    logs none. ``edits._PICKED`` asks docs.db the same.

    ``before_last``: as it was before the last Reminder line, the Today item ``besides`` left out (``edits.undo_later``)."""
    w = waits.current(model, t.id)
    if w is not None and w.follow_up and w.follow_up == t.reminder and not before_last:
        return True
    said = [e for e in model.status_log_of(t.id) if e.field == "Reminder"]
    if before_last:
        said = said[:-1]
    last = said[-1] if said else None
    if any(a.target == TODAY and a.closed_by == "Later" and a.closed and (last is None or a.closed >= last.at)
           and a.id != besides for a in model.agenda_of(t.id)):
        return True
    if last is None:
        return False
    if last.via in PICKED_BY:
        return True
    return (last.via[:1] == "C" and last.via[1:2].isdigit()
            and not any(x.task == t.id and x.ended == last.at and x.reminder_before == t.reminder for x in model.waits))


def held_back(model: Model, t: Task, today: date) -> bool:
    """Whether a Reminder still to come keeps a task whose date has come off Today and its due lists (release 5.335, decision
    1643). On a task whose reminder repeats, only a day the owner picked does: its next time is always ahead."""
    return bool(t.reminder) and t.reminder[:10] > today.isoformat() and (not t.reminder_repeat or day_picked(model, t))


def _can_come(t: Task) -> bool:
    """Decision 1642's tasks: open, not Parked, a routine task, a meeting or a collection."""
    return is_work(t) and not t.meeting and not t.recurrence


def days_come(t: Task, come: dict[str, list[key_dates.Due]], today: date) -> list[date]:
    """A task's dates that put it on Today: its open key dates come (``key_dates_come``), and its Due, else its Deadline,
    today or before, but not a project's (decision 1642). None for a task that doesn't go on Today by a date."""
    if not _can_come(t):
        return []
    days = [d.day for d in come.get(t.id, ())]
    due = None if is_project(t) else due_of(t, today)
    if due is not None and due.date <= today:
        days.append(due.date)
    return days


def due_for_today(model: Model, today: date, settings: Settings) -> list[Task]:
    """The tasks whose date puts them on Today now (release 5.335, the design workspace's
    ``docs/mods/work-and-places-plan.md``, decisions 1640 to 1643 and 1652), the oldest date first:

    1. open work, not Parked, a routine task, a meeting or a collection, whose Due, else Deadline, is today or before, and
       not a project; or, a project too, with an open key date whose day has come;
    2. not on Today already;
    3. not taken off Today since the day began (``day_began``), whichever way, but by DocRepo as its date went;
    4. with no Reminder holding it back (``held_back``)."""
    come = key_dates_come(model, today)
    since = day_began(today, settings)
    kept_off = {a.subject for a in model.agenda if a.target == TODAY and a.subject
                and (not a.closed or (a.closed >= since and a.closed_by != DUE_BY))}
    found = [(min(days), t.id, t) for t in model.tasks.values()
             if (days := days_come(t, come, today)) and t.id not in kept_off and not held_back(model, t, today)]
    return [t for _, _, t in sorted(found, key=lambda x: x[:2])]


def due_gone(model: Model, today: date, on_now: Collection[str] = ()) -> list[AgendaItem]:
    """The Today items a date put there whose task has no date come any more: a new date, a key date done, the task Parked
    (release 5.335). Not one on Now (``on_now``), nor one the owner has added since, which is theirs (``agenda.add_item``). A
    Reminder ahead doesn't count, and a closed or discarded task is ``edits.to_tidy``'s."""
    items = [a for a in model.open_items_for(TODAY) if a.added_by == DUE_BY and a.subject in model.tasks and a.subject not in on_now]
    if not items:
        return []
    come = key_dates_come(model, today)
    return [a for a in items if (t := model.tasks[a.subject]).state != "Closed" and not t.discarded and not days_come(t, come, today)]


def list_tasks(model: Model, task_list: TaskList, today: date, me: str | None) -> list[Task]:
    """The open tasks on a list, soonest first. Tasks with no date come last, in ID order."""
    def sort_date(t: Task) -> str:
        if task_list.date_of:
            d = task_list.date_of(t, today)
        else:
            due = due_of(t, today)
            d = due.date if due else None
        return d.isoformat() if d else "9999"

    matching = [t for t in model.tasks.values() if is_work(t) and task_list.matches(t, today, me)]
    if task_list.id == "waiting":  # a task the owner waits on someone for (release 5.139, decision 594), by its follow-up
        open_waits = waits.open_waits(model)
        have = {t.id for t in matching}
        matching += [model.tasks[k] for k in open_waits if k not in have and is_work(model.tasks[k])]
        return sorted(matching, key=lambda t: (open_waits[t.id].follow_up or "9999", "") if t.id in open_waits else ("9999", sort_date(t)))
    return sorted(matching, key=sort_date)
