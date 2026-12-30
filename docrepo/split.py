"""Split off the doing (release 5.240, the design workspace's docs/mods/group-b-2026-12-03-plan.md, decisions 1063 to 1067): a
task that has been both a project and its doing becomes the project, and a new task under it takes the doing. One step,
with one Undo. No Qt.

A project is the bucket, not a step (decision 1061): the doing (a trial's run, an outage's work) is a task under it. When
one task has been both, **Split off the doing…** on its right-click menu makes a new task under it, last among its
subtasks, and gives it what's ticked (decision 1064, each part a tick, all ticked):

- **Dates:** Start, Due, Deadline and its words, Duration, Runs through weekends and Plant event; the ties on its own Start
  and Due; and the ties of the tasks tied to its dates, which follow the new task with the same dates, so they keep theirs.
- **Reminder,** with how it repeats and until when; not one that is its open wait's follow-up, which stays with the wait.
- **Key dates,** each keeping its place and its done day, and the ties of the tasks tied to them.
- **Hours:** the totals and the four rates. With a rate set, they follow the dates, since a rate counts the dates' days.
- **Same people:** the leads and assignees, with their Involvement, copied: the project keeps them too.
- **State:** the new task takes the task's state, its closed day when it's Closed, its priority (just after the task, in
  its bucket) and Urgent; a Today item done when the task closed goes with it. The task keeps its own state, except that a
  Closed one opens again as In progress, since its work goes on.
- **On Today and Now:** its open Today item, the same item in the same place with its history, and its place on Now.
- **Agenda items:** its open items on other agendas, the same items with their history.

What stays with the task, now the project (decision 1065): its notes, files, saved copies and pins; captures, meetings,
emails, T-mails and meeting links; its history, labels (the new task inherits them), description, latest update and
reference fields; its review and template link; its subtasks; the items on its own agenda and the closed items the State
doesn't take; and its open wait, since replies to its emails keep landing on it.

``split_off`` does it all in one transaction (decision 1066), then writes the touched pages once; ``undo_split`` puts it
back in one step (decision 1067), discarding the new task with "Split undone", while nothing newer than the split names
either task. Nothing is deleted.
"""
from __future__ import annotations

import logging
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from docrepo import current, kinds, key_dates, priorities, repeats, ties, tasks, waits
from docrepo.config import Settings
from docrepo.dates import long_date, to_date
from docrepo.db import transaction
from docrepo.edits import BROWSE, EditError, Outcome, hand_back, model_now, write_touched_pages
from docrepo.model import DUE_BY, PRIORITY_NAMES, TODAY, KeyDate, Model, Task, Tie
from docrepo.pages import num
from docrepo.safe_fs import SafeFS

log = logging.getLogger(__name__)

#: The status log's via for the split's lines.
VIA = "Split off the doing"
#: The new task's creator: its details say "Created Thu 3 Dec 2026 from Split off the doing".
CREATED_BY = VIA
#: The task's own line, from None to the new task's title: "Split off the doing: Trial run, 8 to 10 Dec.".
FIELD = "Split off the doing"
#: Undo's line on the task, from None to the new task's title.
UNDONE_FIELD = "Split undone"
#: The new task's discard reason, after Undo.
UNDONE_REASON = "Split undone"
#: The name the form starts with: the task's title and this.
SUFFIX = " execution"
#: What stops a split with no name, and an Undo that would undo more than the split.
NAME_IT = "Name the new task."
CHANGED = "{title} has changed since the split, so Undo would undo that too. Move back what you need by hand."

#: The fields each part moves (decision 1064, with Departure 5's additions).
DATE_FIELDS = ("start", "due", "deadline", "deadline_desc", "duration", "calendar_days", "plant_event")
REMINDER_FIELDS = ("reminder", "reminder_repeat", "reminder_until")
HOUR_FIELDS = tasks.HOUR_FIELDS
#: A flag cleared is False, a text "", the rest None, as Edit task empties them.
_FLAGS = ("calendar_days", "plant_event", "urgent")
#: The form's parts, in its order: ``SplitChoice``'s ticks.
PARTS = ("dates", "reminder", "key_dates", "hours", "people", "state", "today", "agenda")


class SplitError(EditError):
    """A split, or its Undo, that can't be made as asked."""


@dataclass(frozen=True)
class Moves:
    """What the form shows, part by part: words, or "" / () when there's nothing to move."""

    dates: str                  # "Start Tue 8 Dec, Due Thu 10 Dec, Deadline Fri 11 Dec"
    tied: int                   # tasks tied to its own dates
    reminder: str               # "Mon 7 Dec, repeating every week on Mon until Fri 18 Dec"; "" when none or the wait's
    key_dates: tuple[str, ...]  # key_dates.label of each
    hours: str                  # "Dana Whitfield 16 h, Sam Ortiz 24 h"
    by_rate: bool               # an hours rate is set, with dates to move: Hours follows Dates
    people: str                 # "Dana Whitfield (lead), Sam Ortiz"
    state: str                  # "In progress, High, Urgent"
    today: str                  # "On Today and Now", "On Today", "On Now" or ""
    agenda: tuple[str, ...]     # Model.target_name of each open item's agenda
    wait: str                   # who the open wait is on, "" for none
    #: For the State tick's tooltip: the task's own state, and its priority's name ("" for Not ranked).
    own_state: str = ""
    bucket: str = ""

    def has(self, part: str) -> bool:
        """Whether a part has something to move, so the form shows its tick. The State always has."""
        return part == "state" or bool(getattr(self, part))


@dataclass(frozen=True)
class SplitChoice:
    """The form's answer: the new task's name, and each part's tick. A part with nothing to move is ignored."""

    title: str
    dates: bool = True
    reminder: bool = True
    key_dates: bool = True
    hours: bool = True
    people: bool = True
    state: bool = True
    today: bool = True
    agenda: bool = True


@dataclass(frozen=True)
class SplitUndo:
    """What Undo needs to put a split back (decision 1067)."""

    task: str
    new: str
    title: str                                       # the new task's title, for the words
    last_log: int                                    # max(status_log.id) when the split was done
    fields: dict[str, object] = field(default_factory=dict)  # the task's values before, for every field the split changed on it
    closed: str | None = None                        # its closed day before, when the split opened it again
    was_project: bool = False
    links: tuple[str, ...] = ()                      # its task_links fields before
    items: tuple[int, ...] = ()                      # agenda and Today items given to the new task
    own_ties: tuple[str, ...] = ()                   # "start" / "due": the task's own ties given to it
    followers: tuple[tuple[str, str], ...] = ()      # (task, field) of the ties to its dates whose source became the new task
    key_dates: tuple[int, ...] = ()                  # task_dates ids given to it
    now_at: int | None = None                        # the task's place on Now before, None when Now didn't move


# ---- what the form shows ----
def default_title(t: Task) -> str:
    """The name the form starts with: "Line 2 coating trial execution", for the owner to type over."""
    return f"{t.title}{SUFFIX}"


def can_split(t: Task | None) -> bool:
    """Whether a task can be split: there, not discarded, and able to be a project (not a routine task, a meeting or a
    collection), whether it's marked one yet or not."""
    return t is not None and not t.discarded and kinds.can_be_project(t)


def _wait_reminder(m: Model, task_id: str) -> bool:
    """Whether the task's Reminder is its open wait's follow-up, which stays with the wait (Departure 2)."""
    t, w = m.task(task_id), waits.current(m, task_id)
    return w is not None and bool(w.follow_up) and t.reminder == w.follow_up


def _date_words(t: Task, today: date) -> str:
    parts = [f"{name} {long_date(to_date(value), today)}" for name, value in (("Start", t.start), ("Due", t.due), ("Deadline", t.deadline)) if value]
    if not parts and t.duration:
        parts.append(f"Duration {t.duration} day{'' if t.duration == 1 else 's'}")
    if not parts and t.ties:
        parts.append("its ties, with no dates yet")
    if t.plant_event:
        parts.append("a plant event")
    return ", ".join(parts)


def _reminder_words(t: Task, today: date) -> str:
    if not t.reminder:
        return ""
    words = long_date(to_date(t.reminder), today)
    rule = repeats.describe(t.reminder_repeat)
    if rule:
        words += f", repeating {rule[0].lower()}{rule[1:]}"
        if t.reminder_until:
            words += f" until {long_date(to_date(t.reminder_until), today)}"
    return words


def _hours_words(m: Model, t: Task) -> str:
    parts = []
    for role, total, ids in (("lead", t.lead_hours, t.leads), ("assignee", t.assignee_hours, t.assignees)):
        rate = t.rate_of(role)
        if total is None and rate is None:
            continue
        who = ", ".join(m.person_name(p) for p in ids) or ("Lead" if role == "lead" else "Assignees")
        parts.append(f"{who} {num(rate[0])} h a {rate[1]}" if rate else f"{who} {num(total)} h")  # type: ignore[arg-type]
    return ", ".join(parts)


def _on_now(m: Model, task_id: str) -> bool:
    return task_id in current.stored(m.conn) and current.can_be_on_now(m, task_id)


def what_moves(m: Model, task_id: str, today: date) -> Moves:
    """What each part of the form would move, in the task's own values (decision 1064)."""
    t = m.task(task_id)
    dates = _date_words(t, today)
    on_today = any(a.target == TODAY for a in m.agendas_on(task_id))
    on_now = _on_now(m, task_id)
    w = waits.current(m, task_id)
    state = [t.state, *([PRIORITY_NAMES[t.priority]] if t.priority in PRIORITY_NAMES else []), *(["Urgent"] if t.urgent else [])]
    return Moves(
        dates=dates,
        tied=len(ties.own_followers_in(m, task_id)),
        reminder="" if _wait_reminder(m, task_id) else _reminder_words(t, today),
        key_dates=tuple(key_dates.label(kd, today) for kd in m.key_dates_of(task_id)),
        hours=_hours_words(m, t),
        by_rate=bool(dates) and any(t.rate_of(role) for role in ("lead", "assignee")),
        people=", ".join([*(f"{m.person_name(p)} (lead)" for p in t.leads), *(m.person_name(p) for p in t.assignees)]),
        state=", ".join(state),
        today="On Today and Now" if on_today and on_now else "On Today" if on_today else "On Now" if on_now else "",
        agenda=tuple(m.target_name(a.target) for a in m.agendas_on(task_id) if a.target not in (TODAY, task_id)),
        wait=waits.who(m, w, full=True) if w is not None else "",
        own_state=t.state,
        bucket=PRIORITY_NAMES.get(t.priority or "", ""),
    )


def _going(moves: Moves, choice: SplitChoice) -> SplitChoice:
    """The parts that move: ticked and with something to move. With a rate, the hours go with the dates."""
    on = {part: getattr(choice, part) and moves.has(part) for part in PARTS}
    if moves.by_rate:
        on["hours"] = on["dates"] and moves.has("hours")
    return SplitChoice(choice.title, **on)


# ---- ties and key dates, moved from one task to the other ----
def _tie(conn: sqlite3.Connection, task_id: str, f: str) -> Tie | None:
    r = conn.execute("SELECT source, point, amount, unit, direction, key_date FROM task_ties WHERE task = ? AND field = ?", (task_id, f)).fetchone()
    return Tie(r["source"], r["point"], r["amount"], r["unit"], r["direction"], r["key_date"]) if r else None


def _marks(ids: Sequence[object]) -> str:
    return ",".join("?" * len(ids))


def _key_date(r: sqlite3.Row) -> KeyDate:
    return KeyDate(r["id"], r["task"], r["start_day"], r["end_day"], r["description"] or "", bool(r["plant"]), bool(r["deadline"]), r["done"], r["pos"])


def _move_ties(conn: sqlite3.Connection, frm: str, to: str, own: Sequence[str], followers: Sequence[tuple[str, str]], key_ids: Sequence[int],
               at: datetime, via: str) -> list[str]:
    """Give ``to`` the ties on ``frm``'s own dates (``own``), make ``to`` the source of the ties to its dates (``followers``,
    each (task, field)) and give it the key dates ``key_ids``, with the ties to them. Each change is logged in words, as a
    tie's and a key date's are: an own tie and a key date on both tasks, a follower's on the follower. Each moves only while
    it's still where it was. Returns the tasks whose ties changed."""
    keyed = [(r["task"], r["field"]) for r in conn.execute(f"SELECT task, field FROM task_ties WHERE source = ? AND key_date IN ({_marks(key_ids)})",  # noqa: S608 - placeholders only; values are parameters
                                                          (frm, *key_ids))] if key_ids else []
    seen = {(frm, f): _tie(conn, frm, f) for f in own}
    for k in (*followers, *keyed):
        seen.setdefault(k, _tie(conn, *k))
    was = {k: ties.said(conn, tie) for k, tie in seen.items() if tie is not None}
    dates = [_key_date(r) for r in conn.execute(f"SELECT * FROM task_dates WHERE task = ? AND id IN ({_marks(key_ids)}) ORDER BY pos, id",  # noqa: S608 - placeholders only; values are parameters
                                                (frm, *key_ids))] if key_ids else []
    for f in own:
        conn.execute("UPDATE task_ties SET task = ? WHERE task = ? AND field = ?", (to, frm, f))
    for task_id, f in followers:
        conn.execute("UPDATE task_ties SET source = ? WHERE task = ? AND field = ? AND source = ? AND key_date IS NULL", (to, task_id, f, frm))
    if dates:
        ids = [kd.id for kd in dates]
        conn.execute(f"UPDATE task_dates SET task = ? WHERE task = ? AND id IN ({_marks(ids)})", (to, frm, *ids))  # noqa: S608 - placeholders only; values are parameters
        conn.execute(f"UPDATE task_ties SET source = ? WHERE source = ? AND key_date IN ({_marks(ids)})", (to, frm, *ids))  # noqa: S608 - placeholders only; values are parameters
    touched: list[str] = []
    for (task_id, f), before in was.items():
        name = f"{ties.FIELDS[f]} tie"
        if task_id == frm and f in own:
            tasks.record(conn, frm, at, via, [tasks.Change(name, before, None)])
            tasks.record(conn, to, at, via, [tasks.Change(name, None, ties.said(conn, _tie(conn, to, f)))])
            continue
        after = ties.said(conn, _tie(conn, task_id, f))
        if after != before:
            tasks.record(conn, task_id, at, via, [tasks.Change(name, before, after)])
            touched.append(task_id)
    for kd in dates:
        text = key_dates.log_text(kd)
        tasks.record(conn, frm, at, via, [tasks.Change("Key date", text, None)])
        tasks.record(conn, to, at, via, [tasks.Change("Key date", None, text)])
    return list(dict.fromkeys(touched))


# ---- the split ----
def _new_values(t: Task, go: SplitChoice) -> dict[str, object]:
    """``tasks.create_task``'s arguments for the parts that move."""
    values: dict[str, object] = {}
    if go.dates:
        values.update({f: getattr(t, f) for f in DATE_FIELDS})
    if go.reminder:
        values["reminder"] = t.reminder
    if go.hours:
        values.update({f: getattr(t, f) for f in HOUR_FIELDS})
    if go.people:
        values.update(leads=list(t.leads), assignees=list(t.assignees), involvement=dict(t.involvement))
    if go.state:
        values.update(state=t.state, urgent=t.urgent)
    return values


def _cleared(t: Task, go: SplitChoice) -> dict[str, object]:
    """What the task's own fields become: each moved field that has a value, emptied as Edit task empties it; a Closed
    task opened again as In progress when its state moved, and Urgent taken off. People stay (Departure 4)."""
    names = [*(DATE_FIELDS if go.dates else ()), *(REMINDER_FIELDS if go.reminder else ()), *(HOUR_FIELDS if go.hours else ())]
    out: dict[str, object] = {}
    for f in names:
        value = getattr(t, f)
        if value is None or value == "" or value is False:
            continue
        out[f] = False if f in _FLAGS else "" if f == "deadline_desc" else None
    if go.state and t.state == "Closed":
        out["state"] = "In progress"
    if go.state and t.urgent:
        out["urgent"] = False
    return out


def _items(conn: sqlite3.Connection, t: Task, go: SplitChoice) -> tuple[list[int], list[int], list[int]]:
    """The agenda and Today items the new task takes, by ID: its open Today item; with the State, when it's Closed, the
    Today items closed as Done when it closed, by the query release 5.235's ``tasks._today_follows`` uses; and its open
    items on other agendas (not its own)."""
    def ids(sql: str, *values: object) -> list[int]:
        return [int(r["id"]) for r in conn.execute(sql, values)]

    today = ids("SELECT id FROM agenda_items WHERE target = ? AND subject = ? AND closed IS NULL", TODAY, t.id) if go.today else []
    done: list[int] = []
    if go.state and t.state == "Closed":
        when = conn.execute("SELECT max(at) FROM status_log WHERE task = ? AND field = ? AND to_value = 'Closed'", (t.id, tasks.FIELD_NAMES["state"])).fetchone()[0]
        if when:
            done = ids("SELECT id FROM agenda_items WHERE target = ? AND subject = ? AND how = 'Done' AND closed = ?", TODAY, t.id, when)
    agenda = ids("SELECT id FROM agenda_items WHERE subject = ? AND target NOT IN (?, ?) AND closed IS NULL", t.id, TODAY, t.id) if go.agenda else []
    return today, done, agenda


def _next_in_bucket(conn: sqlite3.Connection, task_id: str, bucket: str) -> str | None:
    """The task after this one in its bucket, so the new task goes just after it; None at the end."""
    ids = [r["id"] for r in conn.execute("SELECT id FROM tasks WHERE priority = ? ORDER BY priority_rank, id", (bucket,))]
    i = ids.index(task_id) + 1 if task_id in ids else len(ids)
    return ids[i] if i < len(ids) else None


def _and(items: list[str]) -> str:
    return "".join(items) if len(items) < 2 else ", ".join(items[:-1]) + " and " + items[-1]


def _words(t: Task, title: str, marked: bool, go: SplitChoice, moves: Moves, n_keys: int, n_agenda: int, on: tuple[bool, bool]) -> str:
    """The message, naming only what moved (decision 1066)."""
    took: list[str] = []
    if go.dates:
        took.append("the dates")
    if go.reminder:
        took.append("the reminder")
    if n_keys:
        took.append(f"{n_keys} key date{'' if n_keys == 1 else 's'}")
    if go.hours:
        took.append("the hours")
    if go.state:
        took.append(t.state)
    today, now = on
    if today or now:
        took.append("its places on Today and Now" if today and now else "its place on Today" if today else "its place on Now")
    if n_agenda:
        took.append(f"{n_agenda} agenda item{'' if n_agenda == 1 else 's'}")
    words = f"Split off {title} under {t.title}{', now a project' if marked else ''}."
    if took:
        tied = ""
        if go.dates and moves.tied:
            tied = f"; {moves.tied} task{'' if moves.tied == 1 else 's'} tied to its dates follow{'s' if moves.tied == 1 else ''} it"
        words += f" It took {_and(took)}{tied}."
    return words


def split_off(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, task_id: str, choice: SplitChoice, at: datetime,
              *, model: Model | None = None) -> Outcome:
    """Split off the doing (decisions 1063 to 1066): a new task under the task, named ``choice.title``, takes the parts
    ticked; the task is marked a project, keeping the rest. One transaction, then the touched pages written once. The
    outcome's ``undo`` is a ``SplitUndo``, for ``undo_split``."""
    before = model_now(conn, model)
    t = before.tasks.get(task_id)
    if t is None or t.discarded:
        raise SplitError(f"There's no task {task_id}.")
    if not can_split(t):
        raise SplitError(tasks.NOT_A_PROJECT)
    title = " ".join(choice.title.split())
    if not title:
        raise SplitError(NAME_IT)
    moves = what_moves(before, task_id, at.date())
    go = _going(moves, choice)
    with transaction(conn):
        t = tasks.get_task(conn, task_id)
        links = tuple(r["field"] for r in conn.execute("SELECT field FROM task_links WHERE task = ? ORDER BY field", (task_id,)))
        now_ids = current.stored(conn)
        # The new task, under the task, last among its subtasks, with the parts that move.
        new = tasks.create_task(conn, settings, title=title, at=at, created_by=CREATED_BY, parents=[task_id], inherit_labels=True,
                                **_new_values(t, go))  # type: ignore[arg-type]
        if go.state and t.state == "Closed":
            conn.execute("UPDATE tasks SET closed = ? WHERE id = ?", (t.closed, new))
        if go.reminder and t.reminder_repeat:
            tasks.update_task(conn, settings, new, at=at, via=VIA, reminder_repeat=t.reminder_repeat, reminder_until=t.reminder_until)
        if go.state and t.priority:
            priorities.place(conn, new, t.priority, before=_next_in_bucket(conn, task_id, t.priority), at=at, via=VIA)
        # Its items, before the task opens again, so 5.235's Today rule finds nothing of its own to bring back.
        today_items, done_items, agenda_items = _items(conn, t, go)
        items = list(dict.fromkeys([*today_items, *done_items, *agenda_items]))
        conn.executemany("UPDATE agenda_items SET subject = ? WHERE id = ?", [(new, i) for i in items])
        if not go.dates and not go.key_dates:  # moved by the owner without the date that put it there, so it's theirs (release 5.335)
            conn.executemany("UPDATE agenda_items SET added_by = ? WHERE id = ? AND added_by = ? AND closed IS NULL",
                             [(VIA, i, DUE_BY) for i in today_items])
        # Its ties and key dates, before its dates are cleared, so nothing tied to it loses its dates.
        own = tuple(r["field"] for r in conn.execute("SELECT field FROM task_ties WHERE task = ? ORDER BY field", (task_id,))) if go.dates else ()
        followers = tuple((r["task"], r["field"]) for r in conn.execute(
            "SELECT task, field FROM task_ties WHERE source = ? AND key_date IS NULL ORDER BY task, field", (task_id,))) if go.dates else ()
        key_ids = tuple(r["id"] for r in conn.execute("SELECT id FROM task_dates WHERE task = ? ORDER BY pos, id", (task_id,))) if go.key_dates else ()
        retied = _move_ties(conn, task_id, new, own, followers, key_ids, at, VIA)
        # The task's own fields, emptied where they moved.
        cleared = _cleared(t, go)
        fields = {k: getattr(t, k) for k in cleared}
        if cleared:
            tasks.update_task(conn, settings, task_id, at=at, via=VIA, **cleared)
        # Now: the new task in the task's place. A task on Now is open, so the new task, with its state or Not started, can
        # be on Now too.
        now_at = None
        if go.today and task_id in now_ids and _on_now(before, task_id):
            now_at = now_ids.index(task_id)
            current.put(conn, new, now_at)
            current.take(conn, task_id)
        marked = tasks.set_project(conn, task_id, True, at=at, via=VIA) is not None
        tasks.record(conn, task_id, at, VIA, [tasks.Change(FIELD, None, title)])
        last_log = int(conn.execute("SELECT max(id) FROM status_log").fetchone()[0] or 0)
    out = Outcome(_words(t, title, marked, go, moves, len(key_ids), len(agenda_items), (bool(today_items), now_at is not None)))
    out.undo = SplitUndo(task=task_id, new=new, title=title, last_log=last_log, fields=fields,
                         closed=t.closed if "state" in cleared else None, was_project=t.project, links=links, items=tuple(items),
                         own_ties=own, followers=followers, key_dates=key_ids, now_at=now_at)
    tied = [x for x, _ in followers]
    hand_back(out, write_touched_pages(conn, data_root, fs, at, out.problems, [task_id, new, *tied, *retied], before))
    log.info("split: %s -> %s", task_id, new)
    return out


# ---- Undo ----
def changed_since(conn: sqlite3.Connection, undo: SplitUndo) -> bool:
    """Whether either task has anything newer than the split (decision 1067): a status log line after the split's last, or
    anything naming the new task: a subtask, a capture, a notes page, a file's use or pin, its own agenda, a wait or a
    T-mail."""
    if conn.execute("SELECT 1 FROM status_log WHERE id > ? AND task IN (?, ?) LIMIT 1", (undo.last_log, undo.task, undo.new)).fetchone():
        return True
    for table, column in _NAMING:
        if conn.execute(f"SELECT 1 FROM {table} WHERE {column} = ? LIMIT 1", (undo.new,)).fetchone():  # noqa: S608 - a column or table name of DocRepo's own; values are parameters
            return True
    return False


#: Where something newer than the split would name the new task (decision 1067).
_NAMING = (("task_parents", "parent"), ("captures", "task"), ("captures", "created_task"), ("captures", "filed_to"), ("task_pages", "task"),
           ("document_uses", "task"), ("task_pins", "task"), ("agenda_items", "target"), ("waits", "task"), ("t_mails", "task"))


def undo_split(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, undo: SplitUndo, at: datetime,
               *, model: Model | None = None) -> Outcome:
    """Put a split back in one step (decision 1067): the task's fields, closed day, template links and mark; the items,
    ties, key dates and Now; the new task off the board and discarded with "Split undone". Refused, changing nothing, once
    either task has changed since; an item, tie or key date moved elsewhere since is left where it is."""
    before = model_now(conn, model)
    new, t = before.tasks.get(undo.new), before.tasks.get(undo.task)
    if new is None or new.discarded or t is None or t.discarded or changed_since(conn, undo):
        raise SplitError(CHANGED.format(title=undo.title))
    with transaction(conn):
        if undo.fields:
            tasks.update_task(conn, settings, undo.task, at=at, via=BROWSE, keep_links=True, **undo.fields)
        if undo.closed is not None:
            conn.execute("UPDATE tasks SET closed = ? WHERE id = ? AND state = 'Closed'", (undo.closed, undo.task))
        conn.executemany("UPDATE agenda_items SET subject = ? WHERE id = ? AND subject = ?", [(undo.task, i, undo.new) for i in undo.items])
        key_ids = tuple(r["id"] for r in conn.execute(f"SELECT id FROM task_dates WHERE task = ? AND id IN ({_marks(undo.key_dates)})",  # noqa: S608 - placeholders only; values are parameters
                                                      (undo.new, *undo.key_dates))) if undo.key_dates else ()
        retied = _move_ties(conn, undo.new, undo.task, undo.own_ties, undo.followers, key_ids, at, BROWSE)
        if undo.now_at is not None:
            ids = current.stored(conn)
            if undo.new in ids:
                current.put(conn, undo.task, ids.index(undo.new))
                current.take(conn, undo.new)
        if new.priority:
            priorities.place(conn, undo.new, "", at=at, via=BROWSE)
        tasks.set_links(conn, undo.task, undo.links, at=at, via=BROWSE)
        if not undo.was_project:
            tasks.set_project(conn, undo.task, False, at=at, via=BROWSE)
        tasks.set_discarded(conn, settings, undo.new, UNDONE_REASON, at=at, via=BROWSE)
        tasks.record(conn, undo.task, at, BROWSE, [tasks.Change(UNDONE_FIELD, None, undo.title)])
    out = Outcome(f"Set back: {t.title} is as it was, and {undo.title} is discarded. The history keeps both changes.")
    tied = [x for x, _ in undo.followers]
    hand_back(out, write_touched_pages(conn, data_root, fs, at, out.problems, [undo.task, undo.new, *tied, *retied], before))
    log.info("split undone: %s -> %s", undo.task, undo.new)
    return out
