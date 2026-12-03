"""A task's preview on hover (release 5.200, the design workspace's ``docs/mods/today-work-preview-plan.md``, decisions 885
to 889): what the card beside a row says when the pointer rests on it, from one place, so every list that previews a task
says the same.

**Level A** (decision 885): the task's whole title, then

- its **project**, the nearest project above it on each of its chains (``Model.projects_of``, release 5.220, decision
  974), labelled "Project": "A and B" under two, "A, B and C" under three; none when there's no project above it. A
  project's own card says "Project" under its title (``is_project``);
- its **parent**, when that isn't one of its projects: its title, or "A and B" under several parents;
- its **state** ("In progress", "Parked"…; decision 922 of the design workspace's ``docs/mods/memos-2026-12-01-plan.md``,
  the owner's memo of 2026-12-01); none for a collection;
- its **latest update** (``Task.current_status``; "Last update" once it's closed) with the day it was written, from the
  status log (``Model.status_log_of``, indexed), else the day the task was made, as the status card has it; "No update
  yet" when there's none; then the **two updates before it** (decision 922), each with its day, cut shorter;
- the **waiting mark** while it waits (``waits.words``), which carries the follow-up's day;
- the **next two dates** from today, each with its days to go: Due, Deadline, key dates and plant events, Reminder, and a
  meeting's or routine task's next one, as the workspace's Dates reads them (``workspace.task_dates``). The follow-up is
  the waiting mark's, so it isn't a date here too; a key date's window that's begun counts by its end.

The levels are this module's idea only (``Level``: the facts each shows); there's no glossary term for them. No Qt:
``docrepo.ui.task_preview`` draws the card, and the tests feed this directly.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import Enum

from docrepo import waits
from docrepo.dates import days_words, long_date, to_date
from docrepo.model import Model
from docrepo.task_tile import listed
from docrepo.workspace import KINDS, task_dates

#: How many dates ahead the card names.
NEXT_DATES = 2
#: An update longer than this is cut at a word, with "…": the card is a glance, the task page has the rest.
UPDATE_CHARS = 160
#: How many updates the card names, the latest first (decision 922).
UPDATES = 3
#: The updates before the latest are cut shorter, so three still read at a glance.
EARLIER_CHARS = 100
#: A day's words are kept on one line where the card wraps ("Mon 5 Oct", never "Mon 5" then "Oct").
NBSP = "\u00a0"


def day_words(day: date, today: date) -> str:
    """A day as the card says it, kept on one line: "Tue 17 Nov"."""
    return long_date(day, today).replace(" ", NBSP)


class Level(Enum):
    """How much a preview shows: the facts of each level, in the card's order. Level A is the only one built (decision
    885); a later level adds facts here and the card draws what its level names."""

    A = ("project", "parent", "state", "update", "waiting", "dates")


@dataclass(frozen=True)
class Ahead:
    """A date to come: its kind (``workspace.KINDS``), its own words when they aren't the task's title (a key date's
    description, a deadline's), its day, whether it's the end of a window already begun, and how far off it is."""

    kind: str
    words: str
    day: date
    ends: bool
    when: str

    def text(self, today: date) -> str:
        """"Due Fri 27 Nov · in 15 days", "Key date Tue 24 Nov · in 12 days · Crane on site", "Key date ends Thu 26 Nov ·
        tomorrow · Crane on site", each day's words on one line (``day_words``)."""
        head = f"{self.kind} ends" if self.ends else self.kind
        return " · ".join(x for x in (f"{head} {day_words(self.day, today)}", self.when, self.words) if x)


@dataclass(frozen=True)
class Fact:
    """One line of the card: its name ("" under the line before), its words, and its tone: "" for plain, "quiet" for what
    says there's nothing, "late" for a follow-up that's come."""

    name: str
    text: str
    tone: str = ""


@dataclass(frozen=True)
class Said:
    """An update before the latest (decision 922): its words, cut, and the day they were written."""

    text: str
    day: date


@dataclass(frozen=True)
class Preview:
    """What a task's card says (``facts``). ``rows`` lays it out as the card's lines."""

    task_id: str
    title: str
    project: str
    parent: str
    update_name: str
    update: str
    update_day: date | None
    waiting: str
    waiting_late: bool
    dates: tuple[Ahead, ...]
    collection: bool = False
    state: str = ""  # decision 922; "" for a collection
    earlier: tuple[Said, ...] = ()  # the updates before the latest, newest first (decision 922)
    is_project: bool = False  # release 5.220: a project's own card says so under its title

    def rows(self, today: date, level: Level = Level.A) -> list[Fact]:
        """The card's lines for ``level``: each fact it shows that the task has, in order."""
        out: list[Fact] = []
        for fact in level.value:
            if fact == "project" and self.project:
                out.append(Fact("Project", self.project))
            elif fact == "parent" and self.parent:
                out.append(Fact("Under", self.parent))
            elif fact == "state" and self.state:
                out.append(Fact("State", self.state))
            elif fact == "update" and not self.collection:
                if self.update:
                    when = day_words(self.update_day, today) if self.update_day else ""
                    out.append(Fact(self.update_name, " · ".join(x for x in (self.update, when) if x)))
                    out.extend(Fact("", f"{e.text} · {day_words(e.day, today)}") for e in self.earlier)
                else:
                    out.append(Fact(self.update_name, "No update yet", "quiet"))
            elif fact == "waiting" and self.waiting:
                out.append(Fact("", self.waiting, "late" if self.waiting_late else ""))
            elif fact == "dates" and not self.collection:
                if not self.dates:
                    out.append(Fact("Next", "No dates ahead", "quiet"))
                for i, a in enumerate(self.dates):
                    out.append(Fact("Next" if i == 0 else "", a.text(today)))
        return out


def _cut(text: str, most: int = UPDATE_CHARS) -> str:
    """The words on one line, cut at a word past ``most`` characters, with "…"."""
    words = " ".join(text.split())
    if len(words) <= most:
        return words
    cut = words[:most].rsplit(" ", 1)[0].rstrip(" ,;:·-")
    return cut + "…"


def update_day(m: Model, task_id: str) -> date | None:
    """When the task's latest update was written: its newest "Current status" line in the status log, else the day the
    task was made, for a status that came with it (the Excel import's). None with no update."""
    t = m.task(task_id)
    if not t.current_status:
        return None
    changes = [e.at for e in m.status_log_of(task_id) if e.field == "Current status"]
    return to_date((max(changes) if changes else t.created)[:10])


def earlier_updates(m: Model, task_id: str, n: int = UPDATES - 1) -> tuple[Said, ...]:
    """The ``n`` updates written before the task's latest, newest first (decision 922): the status log's "Current status"
    lines with words, the latest's own line left out, a line that only repeats the one after it skipped."""
    t = m.task(task_id)
    lines = sorted(((e.at, (e.to_value or "").strip()) for e in m.status_log_of(task_id) if e.field == "Current status"),
                   reverse=True)
    out: list[Said] = []
    last = " ".join(t.current_status.split())
    for at, words in lines:
        words = " ".join(words.split())
        if not words or words == last:  # cleared, the latest itself, or the same words again
            continue
        out.append(Said(_cut(words, EARLIER_CHARS), to_date(at[:10])))
        last = words
        if len(out) == n:
            break
    return tuple(out)


def next_dates(m: Model, task_id: str, today: date, n: int = NEXT_DATES) -> tuple[Ahead, ...]:
    """The task's next ``n`` dates from today, soonest first, a day's in Dates' order (``workspace.KINDS``)."""
    t = m.task(task_id)
    found: list[Ahead] = []
    for r in task_dates(m, task_id, today):
        if r.kind == "Follow-up":  # the waiting mark says it
            continue
        day, ends = r.day, False
        if day < today and r.end is not None and r.end >= today:  # a window already begun: its end is what's ahead
            day, ends = r.end, True
        if day < today:
            continue
        words = "" if r.words == t.title else r.words
        found.append(Ahead(r.kind, words, day, ends, days_words(day, today)))
    found.sort(key=lambda a: (a.day, KINDS.index(a.kind), a.words.casefold()))
    return tuple(found[:n])


def facts(m: Model, task_id: str, today: date) -> Preview:
    """A task's preview, level A's facts (decision 885). Reads only what's indexed or the task's own rows, so it's quick
    enough for a hover: under 20 ms on three years of work (``timings``' "preview")."""
    t = m.task(task_id)
    projects = m.projects_of(task_id)
    project = listed(m.task(x).title for x in projects)
    parents = [p for p in m.parents_of(task_id) if p in m.tasks]
    parent = ""
    if len(parents) > 1:
        parent = listed(m.task(p).title for p in parents)
    elif parents and parents[0] not in projects:
        parent = m.task(parents[0]).title
    w = waits.current(m, task_id)
    return Preview(
        task_id=task_id,
        title=t.title,
        project=project,
        parent=parent,
        update_name="Last update" if t.state == "Closed" else "Latest update",
        update=_cut(t.current_status) if t.current_status else "",
        update_day=update_day(m, task_id),
        waiting=waits.words(m, w, today) if w is not None else "",
        waiting_late=bool(w is not None and w.late(today)),
        dates=() if t.collection else next_dates(m, task_id, today),
        collection=t.collection,
        state="" if t.collection else t.state,
        earlier=earlier_updates(m, task_id) if t.current_status and not t.collection else (),
        is_project=m.is_project(task_id),
    )
