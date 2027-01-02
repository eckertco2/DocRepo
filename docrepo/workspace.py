"""The workspace (release 5.152; the design workspace's ``docs/mods/workspace-view-plan.md``, decisions 663 to 670, 678 to
687 and 698 to 702, from the owner's voice memo of 2026-11-13): the task page laid out for doing the work, with the chain
of tasks above it, its notes and theirs, and their files, emails, meetings and decisions (since release 5.275 its pages and At hand).

- **The chain** (decisions 664 and 686): the project down to this task, a tile each. A task under two parents has a path
  per parent, the second "and under" the first, each task once; nothing is said of a parent's other subtasks.
- **What's gathered** (665, 680 and 700): the task picked in the chain (this task until another is picked), every live
  task under it at any depth, and every task above it. Picking a parent widens it to that parent's other subtasks; this
  task picked leaves them out, as they're other work.
- **The project's notes** (release 5.202, decisions 897 to 900): the middle opens on the project's All notes, read only,
  the project being the task itself when it's one, else the nearest project above it (``project_of``, since release
  5.220), else the task's own; the switch over it is Project · All notes · This page (``notes_modes``), kept per task
  under ``NOTES_KEY``.
- **The outline** (669 and 683): the pages from the project down to this task, then the pages of what's under it, each
  page's days and headings under its name, with Dates at its end. DocRepo runs no model, so the outline and each task's
  status are the summary.
- **Dates** (681, 698 and 699): every date of what's gathered, soonest first: Due, Deadline, a Reminder, a wait's
  follow-up, key dates (a plant activity as a plant event), meetings with their next one, and since release 5.200 a
  routine task's next one (``task_dates``, which the preview on hover reads too). It adds no date kind, so
  it retires none (698): a day is typed in Quick edit's words and written through the calls the task page uses, each
  change in the status log. Add a date (release 5.205, decisions 912 and 913): a key date or a plant event typed as a
  ``**key date,`` line is, Due in Quick edit and a Reminder in Edit task's More options.
- **The pages** (664, 679, 680 and 685; since release 5.275, the design workspace's ``docs/mods/file-navigation-plan.md``,
  decisions 1317 and 1325, in place of the resources column): the files and links (``docrepo.file_list``), the email
  conversations, the meetings and the decisions of what's gathered, the picked task's own first, each saying whose, each
  page with its own filter over each row's name, its second line and whose it is; and At hand beside the notes. Read from
  what's gathered, so there's no new index.
- **A project below stops it** (release 5.222, the design workspace's ``docs/mods/project-plan.md``, decision 986): what's
  under a task is its work (``Model.work_of``), not going into a project below it, whose notes the project's notes show
  as one folded entry; unless Include inner projects is ticked, kept per task under ``INNER_KEY``. Each gatherer here
  takes ``stop_at_projects``, False by default, as ``Model.scope_ids`` does.

No Qt here: ``docrepo.ui.workspace`` draws it, and the tests feed this directly.
"""
from __future__ import annotations

import re
import sqlite3
from collections.abc import Collection
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import quote, urlsplit

from docrepo import (decisions, edits, email_conversations, items, key_dates, later, markup, meeting_rows, meetings, notes_page, tasks,
                     transcripts, waits)
from docrepo.config import Settings
from docrepo.dates import days_words, long_date, short, stamp, to_date
from docrepo.db import transaction
from docrepo.detail import PREPARE, PREPARE_TIP, Pages, esc, link
from docrepo.file_rows import dated_name, type_name
from docrepo.model import Model
from docrepo.overview import file_type
from docrepo.parse import find_dates
from docrepo.safe_fs import SafeFS
from docrepo.text import first_sentence
from docrepo.schedule import due_of, held_on
from docrepo.task_links import links_of

#: The glossary's word, and what the status line and the bar say it is: the work window since release 5.227 (decision 970).
NAME = "Work window"
#: The key that opens it, on a selected task (decision 663).
KEY = "W"


def _live(m: Model, ids: Collection[str]) -> list[str]:
    return [x for x in ids if x in m.tasks and not m.tasks[x].discarded]


def _unique(ids) -> list[str]:
    return list(dict.fromkeys(ids))


# ---- the chain (decisions 664 and 686) ----
@dataclass(frozen=True)
class Chain:
    """The tasks above a task, a path per parent from its project down, each task in the first path it's in, and the task."""

    paths: tuple[tuple[str, ...], ...]
    task: str

    @property
    def above(self) -> list[str]:
        """Every task above, in the chain's order: the first path from its project down, then the next."""
        return [x for p in self.paths for x in p]

    def caption(self, n: int) -> str:
        """The words over a path after the first ("and under"), and over the task under more than one ("under both")."""
        if n == 0 or len(self.paths) < 2:
            return ""
        if n < len(self.paths):
            return "and under"
        return "under both" if len(self.paths) == 2 else f"under all {len(self.paths)}"


def chain(m: Model, task_id: str) -> Chain:
    seen: set[str] = set()
    paths = []
    for c in m.chains_of(task_id):
        part = tuple(x for x in c[:-1] if x not in seen and x in m.tasks)
        seen.update(part)
        if part:
            paths.append(part)
    return Chain(tuple(paths), task_id)


def above(m: Model, task_id: str) -> list[str]:
    return chain(m, task_id).above


def under(m: Model, task_id: str, stop_at_projects: bool = False) -> list[str]:
    """Every live task under a task, at any depth, in the tree's order; with ``stop_at_projects`` (release 5.222, decision
    986) its work only, not going into a project below it."""
    return _live(m, m.work_of(task_id)[1:] if stop_at_projects else m.descendants_of(task_id))


def gathered(m: Model, picked: str, stop_at_projects: bool = False) -> list[str]:
    """What the pages, At hand and Dates gather (680 and 700): the task picked, everything under it and every task above it."""
    return _unique([*above(m, picked), picked, *under(m, picked, stop_at_projects)])


def resource_order(m: Model, picked: str, stop_at_projects: bool = False) -> list[str]:
    """The tasks whose resources are listed, in their order: the picked task's own first (decision 664), then what's under
    it in the tree's order, then the tasks above it, the nearest first."""
    return _unique([picked, *under(m, picked, stop_at_projects), *reversed(above(m, picked))])


def inner_shown(m: Model, here: str, picked: str = "") -> bool:
    """Whether the workspace offers Include inner projects (release 5.222, decision 986) for the task in view, the one
    picked in the chain (``here`` until another is): when it has a project below it; for the workspace's own task, also
    when the project whose notes it opens on has one."""
    if picked and picked != here:
        return bool(m.inner_projects(picked))
    return bool(m.inner_projects(here) or m.inner_projects(project_of(m, here)))


def subtasks(m: Model, task_id: str) -> list[str]:
    """A task's subtasks for the chain's column: the live ones directly under it, the open first, as Subtasks lists them."""
    kids = [m.task(x) for x in _live(m, m.children_of(task_id))]
    return [t.id for t in kids if t.state != "Closed"] + [t.id for t in kids if t.state == "Closed"]


def _count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def scope_words(m: Model, here: str, picked: str, stop_at_projects: bool = False) -> str:
    """The words at the end of the pages' strip (under Resources' search box until release 5.275): whose they are. "Of this task, everything under it (4) and the 2 tasks
    above it."; with a parent picked, "Of Fan deck, everything under it (7) and the task above it."; since release 5.222
    (decision 986) with the projects below left out, "Not the project inside it, which gathers its own." after it."""
    name = "this task" if picked == here else m.task(picked).title
    n_under, n_above = len(under(m, picked, stop_at_projects)), len(above(m, picked))
    inner = len(m.inner_projects(picked)) if stop_at_projects else 0
    left = ("" if not inner else " Not the project inside it, which gathers its own." if inner == 1
            else f" Not the {inner} projects inside it, which gather their own.")
    parts = []
    if n_under:
        parts.append(f"everything under it ({n_under})")
    if n_above:
        parts.append("the task above it" if n_above == 1 else f"the {n_above} tasks above it")
    if not parts:
        return f"Of {name} only.{left}"
    if len(parts) == 1:
        return f"Of {name} and {parts[0]}.{left}"
    return f"Of {name}, {parts[0]} and {parts[1]}.{left}"


def gathered_words(m: Model, here: str, stop_at_projects: bool = False) -> str:
    """The status line as it opens: "Gathered from 7 pages: this task, 4 under it and 2 above it."."""
    n_under, n_above = len(under(m, here, stop_at_projects)), len(above(m, here))
    parts = ["this task"] + ([f"{n_under} under it"] if n_under else []) + ([f"{n_above} above it"] if n_above else [])
    said = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]
    return f"Gathered from {_count(1 + n_under + n_above, 'page', 'pages')}: {said}."


# ---- the project's notes (release 5.202; the design workspace's docs/mods/notes-history-plan.md, decisions 897 to 900) ----
#: The middle's notes, as its switch names them (decision 900): the project's All notes, this task's, or its page.
NOTES_MODES = {"project": "Project", "all": "All notes", "page": "This page"}
#: What the middle opens on until the owner picks another for the task (decision 900).
DEFAULT_NOTES = "project"
#: Where the workspace keeps each task's choice, in docs.db's ``app_state`` (decision 900): its own key, apart from the
#: task page's This page · All notes (``page_folds``' ``all_notes``), which is unchanged.
NOTES_KEY = "workspace_notes:"
#: Where the workspace keeps Include inner projects per task (release 5.222, decision 986; *Claude's call*): "1" ticked.
INNER_KEY = "workspace_inner:"


def project_of(m: Model, task_id: str) -> str:
    """The task whose notes are the workspace's Project (decision 898; release 5.220, decision 974): the task itself when
    it's a project, else the nearest project above it (``Model.home_of``); a task in no project is its own, so its own
    notes are what the middle shows."""
    return (m.home_of(task_id) if task_id in m.tasks else None) or task_id


def notes_modes(m: Model, task_id: str) -> list[str]:
    """The switch's choices over the middle, in its order (decision 900): Project, then All notes when the task has
    something under it (``all_notes.has_more``) and isn't itself the project, then This page. A task that is its own
    project with nothing under it has This page alone: its project's notes would be that one page, read only (decision
    897 as the planning session read it on 2026-11-30, by 900's rule for All notes)."""
    from docrepo import all_notes

    own = project_of(m, task_id) == task_id
    more = all_notes.has_more(m, task_id)
    if own and not more:
        return ["page"]
    return ["project", *(["all"] if more and not own else []), "page"]


def notes_mode(kept: str | None, modes: list[str]) -> str:
    """The middle's notes for a task: the choice kept for it while the switch still offers it, else Project (900), else
    This page when Project isn't offered."""
    if kept in modes:
        return kept
    return DEFAULT_NOTES if DEFAULT_NOTES in modes else modes[-1]


# ---- the outline (decisions 669 and 683) ----
@dataclass(frozen=True)
class Entry:
    """One line of the outline: the page it's on ("" for Dates), its level (1 a page's name or Dates, 2 a day, 3 and on the
    owner's headings), whether it's a day, its words, and which of its page's headings it is (-1 for the page's name)."""

    page: str
    level: int
    day: bool
    text: str
    heading: int = -1


def headings(body: str) -> list[tuple[int, bool, str]]:
    """A page's headings in order, as Jump to lists them: (level, whether it's a day, words); a day is level 1."""
    out = []
    for line in body.split("\n"):
        mt = notes_page.HEADING.match(line)
        if mt:
            text = " ".join(markup.to_plain(mt.group(2)).split())
            out.append((len(mt.group(1)), notes_page.day_of(text) is not None, text or "(an empty heading)"))
    return out


def outline_pages(m: Model, here: str, also: str | None = None, stop_at_projects: bool = False) -> list[str]:
    """The pages the outline names, in its order (683): the project down to this task, this task, then the tasks under it
    that have notes (and ``also``, the subtask being edited, whether it has or not), in the tree's order."""
    below = [x for x in under(m, here, stop_at_projects) if m.pages.get(x, "").strip() or x == also]
    return _unique([*above(m, here), here, *below])


def page_entries(m: Model, page: str) -> list[Entry]:
    """A page's lines of the outline: its name, then its days and headings a level under it. A retired level 3 (release
    5.260, decision 1095) is bold words, no heading: it's left out, each entry keeping its number among ``headings``."""
    out = [Entry(page, 1, False, m.task(page).title)]
    out += [Entry(page, level + 1, day, text, i) for i, (level, day, text) in enumerate(headings(m.pages.get(page, ""))) if level < 3]
    return out


def outline(m: Model, here: str, also: str | None = None, stop_at_projects: bool = False) -> list[Entry]:
    """The whole outline, with Dates at its end."""
    out = [e for p in outline_pages(m, here, also, stop_at_projects) for e in page_entries(m, p)]
    return out + [Entry("", 1, False, "Dates")]


# ---- Dates (decisions 681, 698 and 699) ----
#: The order of a day's dates. "Next" is a routine task's next occurrence (release 5.200, decision 885).
KINDS = ("Deadline", "Due", "Next", "Meeting", "Key date", "Plant event", "Follow-up", "Reminder")
#: The tooltip of the day of a meeting a wait is on (release 5.345, decision 1760): moving a meeting is Outlook's.
MEETING_DAY_TIP = "Moved in Outlook? Log it again."
#: How many earlier dates are folded behind Show earlier: every one before today.
DAY_HINT = "A day in words: tomorrow, fri, 24 nov, or +3 for three workdays. Enter keeps it, Esc leaves it."


@dataclass(frozen=True)
class DateRow:
    """A date in Dates: its day (a key date's first), its kind, the task it's on, its words, and what a change writes:
    "due", "deadline", "reminder" or "start" (the task's field), "key_date", "follow_up" (the wait's), or "" when it can't
    be changed here (a repeating meeting's or routine task's next one; the day of a meeting a wait is on, which is Outlook's,
    release 5.345's decision 1760)."""

    day: date
    kind: str
    task: str
    words: str
    field: str
    end: date | None = None
    key_date: int | None = None
    deadline: bool = False
    wait: int | None = None
    meeting: bool = False  # the day of the meeting a wait is on (release 5.345, decision 1760)

    @property
    def key(self) -> str:
        return f"{self.task}:{self.field}:{self.key_date or ''}:{self.kind}"

    def when(self, today: date) -> str:
        """How far off it is: "today", "tomorrow", "in 2 days", "3 days ago"."""
        return days_words(self.day, today)


def _meetings_of(m: Model, ids: list[str]) -> list[str]:
    """The meetings that are a gathered task's own: gathered ones, and the meetings directly under a gathered task."""
    out = [x for x in ids if m.task(x).meeting]
    for x in ids:
        out += [k for k in _live(m, m.children_of(x)) if m.task(k).meeting]
    return _unique(out)


def task_dates(m: Model, tid: str, today: date) -> list[DateRow]:
    """One task's own dates, unsorted (release 5.200, decision 885: Dates' loop, which the preview on hover reads too). A
    meeting's is its day, its next one when it repeats; any other task's are its Due, Deadline, a wait's follow-up, its
    Reminder (unless the follow-up set it), its open key dates, and since release 5.200 a routine task's next occurrence
    ("Next", ``schedule.due_of``) when it isn't its Due's day. A closed task has none."""
    t = m.task(tid)
    if t.state == "Closed":
        return []
    if t.meeting:
        d = due_of(t, today)
        day = d.date if d else held_on(t)
        if day is None:
            return []
        fld = "" if t.recurrence else "due" if t.due else "start" if t.start else "deadline" if t.deadline else ""
        return [DateRow(day, "Meeting", tid, t.title, fld)]
    rows: list[DateRow] = []
    if t.due:
        rows.append(DateRow(to_date(t.due), "Due", tid, t.title, "due"))
    nxt = due_of(t, today) if t.recurrence else None
    if nxt is not None and nxt.label == "Next" and nxt.date.isoformat() != t.due:
        rows.append(DateRow(nxt.date, "Next", tid, t.title, ""))  # it moves with its series: changed in Edit task
    if t.deadline and t.deadline != t.due:
        rows.append(DateRow(to_date(t.deadline), "Deadline", tid, t.deadline_desc or t.title, "deadline", deadline=True))
    w = waits.current(m, tid)
    if w is not None and w.follow_up:
        rows.append(DateRow(to_date(w.follow_up), "Follow-up", tid, "The meeting", "", wait=w.id, meeting=True) if w.on_meeting
                    else DateRow(to_date(w.follow_up), "Follow-up", tid, f"Follow up with {waits.who(m, w)}", "follow_up", wait=w.id))
    if t.reminder and not waits.reminder_is_the_waits(m, tid):
        rows.append(DateRow(to_date(t.reminder), "Reminder", tid, t.title, "reminder"))
    for kd in m.key_dates_of(tid):
        if kd.done or not (kd.start or kd.end):
            continue
        first, last = to_date(kd.start or kd.end), to_date(kd.end or kd.start)
        rows.append(DateRow(first, "Plant event" if kd.plant else "Key date", tid, kd.description or "A key date", "key_date",
                            end=last if last != first else None, key_date=kd.id, deadline=kd.deadline))
    return rows


def dates(m: Model, picked: str, today: date, stop_at_projects: bool = False) -> list[DateRow]:
    """Every date of what's gathered (680), soonest first, a day's in ``KINDS`` order. Closed tasks' dates are done with.
    With ``stop_at_projects`` (release 5.222) not a project below's, nor a meeting directly under one."""
    ids = gathered(m, picked, stop_at_projects)
    rows = [r for tid in _meetings_of(m, ids) for r in task_dates(m, tid, today)]
    rows += [r for tid in ids if not m.task(tid).meeting for r in task_dates(m, tid, today)]
    return sorted(rows, key=lambda r: (r.day, KINDS.index(r.kind), r.words.casefold()))


def split_dates(rows: list[DateRow], today: date) -> tuple[list[DateRow], list[DateRow]]:
    """The earlier dates, folded behind Show earlier, and today's and the ones to come."""
    return [r for r in rows if r.day < today], [r for r in rows if r.day >= today]


_WORKDAYS = re.compile(r"\+?\s*(\d{1,3})")


def read_day(text: str, today: date, workdays: Collection[int]) -> date | None:
    """A day typed in Quick edit's words (decision 681): "+3" or "3" is three workdays on, as Later's Other… reads a number;
    anything else is the first date Parse and populate reads in it ("tomorrow", "fri", "24 nov", "2026-11-24"). None when
    it's neither."""
    words = " ".join(text.split())
    if not words:
        return None
    mt = _WORKDAYS.fullmatch(words)
    if mt:
        n = int(mt.group(1))
        return later.workdays_after(today, n, workdays) if n > 0 else today
    hits = find_dates(words, today)
    return hits[0].date if hits else None


def day_text(day: date, today: date) -> str:
    """A day as the box shows it to change it: "mon 23 nov", with its year when it isn't this year's."""
    words = long_date(day, today)
    return words.lower()


def _shift(value: str | None, days: int) -> str | None:
    return (to_date(value) + timedelta(days=days)).isoformat() if value else None


def change_day(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, row: DateRow, day: date, at: datetime,
               model: Model | None = None) -> edits.Outcome:
    """Change a date in Dates to ``day`` (decisions 681 and 698), through the calls the task page uses, each change logged:
    a task's field by ``edits.change_task``, a key date by ``edits.set_key_dates`` (one with a start and an end moves
    both), a wait's follow-up by ``set_follow_up``. Undo is the same call with the row at its new day and the old one.
    ``model``, the browse tool's shared Model, goes to the first and the last as the one from before (release 5.163)."""
    if row.field in ("due", "deadline", "reminder", "start"):
        return edits.change_task(conn, data_root, fs, settings, row.task, at, model=model, **{row.field: day.isoformat()})
    if row.field == "key_date":
        rows = tasks.key_date_rows(conn, row.task)
        moved = (day - row.day).days
        hit = False
        for r in rows:
            if r.id == row.key_date:
                r.start, r.end, hit = _shift(r.start, moved), _shift(r.end, moved), True
        if not hit:
            raise edits.EditError("That key date isn't there any more.")
        return edits.set_key_dates(conn, data_root, fs, settings, row.task, rows, at)
    if row.field == "follow_up":
        return set_follow_up(conn, data_root, fs, settings, row.task, day, at, model)
    raise edits.EditError("A repeating meeting's or routine task's next one moves with its series: change it in Edit task.")


#: The status log's field for a follow-up day changed in Dates.
FOLLOW_UP_FIELD = "Follow up"


def set_follow_up(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, task_id: str, day: date,
                  at: datetime, model: Model | None = None) -> edits.Outcome:
    """A wait's follow-up moved to ``day`` (decision 681): logged, and the Reminder it set moved with it, as Log progress
    sets one (``waits.reminder_for``): the task's own earlier reminder stays, and a later one is kept for after. ``model``
    is the Model as docs.db is now, when the caller has one (release 5.163), and the one read after is the outcome's."""
    before = edits.model_now(conn, model)
    w = waits.current(before, task_id)
    if w is None:
        raise edits.EditError(f"{before.task(task_id).title} isn't waiting any more.")
    if w.on_meeting:
        raise edits.EditError(MEETING_DAY_TIP)
    new = day.isoformat()
    if w.follow_up == new:
        return edits.Outcome("Nothing changed.")
    t = before.task(task_id)
    own = w.reminder_before if waits.is_its_reminder(w, t.reminder) else t.reminder
    reminder = own if own and own <= new else new
    kept = own if own and own > new else None
    with transaction(conn):
        conn.execute("UPDATE waits SET follow_up = ?, reminder_before = ? WHERE id = ?", (new, kept, w.id))
        conn.execute("INSERT INTO status_log (task, at, field, from_value, to_value, via) VALUES (?, ?, ?, ?, ?, ?)",
                     (task_id, stamp(at), FOLLOW_UP_FIELD, w.follow_up, new, edits.BROWSE))
    if reminder != t.reminder:
        tasks.update_task(conn, settings, task_id, at=at, via=edits.BROWSE, reminder=reminder)
    out = edits.Outcome(f"Follow up with {waits.who(before, w)}: {long_date(day, at.date())}.")
    edits.hand_back(out, edits.write_touched_pages(conn, data_root, fs, at, out.problems, [task_id], before))
    return out


def key_date_done(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, row: DateRow, done: bool, at: datetime) -> edits.Outcome:
    """A key date's menu's Done (decision 681), as the task page's tick (decision 148)."""
    if row.key_date is None:
        raise edits.EditError("Only a key date is done this way.")
    return edits.set_key_date_done(conn, data_root, fs, row.key_date, done, at)


def take_off(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, row: DateRow, at: datetime) -> tuple[edits.Outcome, list[tasks.KeyDateRow]]:
    """A key date's menu's Take it off: the task's key dates without it. Returns the rows as they were, for Undo."""
    rows = tasks.key_date_rows(conn, row.task)
    kept = [r for r in rows if r.id != row.key_date]
    if len(kept) == len(rows):
        raise edits.EditError("That key date isn't there any more.")
    return edits.set_key_dates(conn, data_root, fs, settings, row.task, kept, at), rows


def put_back(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, task_id: str, rows: list[tasks.KeyDateRow],
             at: datetime) -> edits.Outcome:
    """Undo after Take it off: the key dates as they were (the one taken off comes back as a new one, in its place)."""
    alive = {r.id for r in tasks.key_date_rows(conn, task_id)}
    return edits.set_key_dates(conn, data_root, fs, settings, task_id,
                               [r if r.id in alive else replace(r, id=None) for r in rows], at)


# ---- Add a date (release 5.205, the design workspace's docs/mods/workspace-files-plan.md, decisions 912 and 913) ----
#: Dates' Add a date menu (912), by what each line does: a key date and a plant event typed in the small box, Due in
#: Quick edit (at its Due), a Reminder in Edit task's More options. No editor of dates is new, so none is retired (396).
ADD_DATE = (("key_date", "Key date…"), ("plant", "Plant event…"), ("due", "Due…"), ("reminder", "Reminder…"))
#: What the small box asks for, and the examples it gives, by Add a date's line.
KEY_DATE_ASK = ("Add a key date", "A key date on {task}: what it is and its day, as a **key date line says it, such as "
                "Vendor visit by fri, 24 nov Base plate drawing, or Lift window from 7 dec to 11 dec. "
                "\"plant activity\" makes it a plant event and \"deadline\" a deadline.")
PLANT_EVENT_ASK = ("Add a plant event", "A plant event on {task}: what it is and its days, such as Turnaround from 7 dec to 18 dec, "
                   "or Line 2 outage 30 nov.")


def read_key_date(text: str, today: date, plant: bool = False) -> items.KeyDateText:
    """Add a date's Key date… or Plant event… words (decision 913), read as a capture's ``**key date,`` line is, by
    ``items.read_key_date`` (the mockup's twin, reused as it is): "from" makes a start, "by" or "due" an end, two days
    joined by "to" or a dash a window, "on" or a bare day one day; "plant activity" and "deadline" are its ticks, the rest
    its words. Plant event… ticks the plant tick whatever the words say. Its ``problem`` says what stops it: no day, or
    an end before its start. (Since 5.205; before, a day in Quick edit's words at its start, kept as a start alone.)"""
    kd = items.read_key_date(" ".join(text.split()), today)
    return replace(kd, plant=True) if plant else kd


def key_date_row(kd: items.KeyDateText) -> tasks.KeyDateRow:
    """What a key date read from words writes: its dates and ticks, and its words, "A key date" (or "A plant event") when
    it has none, as Add a key date wrote before."""
    return tasks.KeyDateRow(kd.start, kd.end, kd.description or ("A plant event" if kd.plant else "A key date"), kd.plant, kd.deadline)


def add_key_date(conn: sqlite3.Connection, data_root: Path, fs: SafeFS, settings: Settings, task_id: str, row: tasks.KeyDateRow,
                 at: datetime) -> tuple[edits.Outcome, list[tasks.KeyDateRow]]:
    """Add a key date (decisions 681 and 913) to the task being edited, at the end of its own, logged as "Browse tool".
    Returns the rows as they were, so Undo (``put_back``) takes it off again."""
    before = tasks.key_date_rows(conn, task_id)
    return edits.set_key_dates(conn, data_root, fs, settings, task_id, [*before, row], at), before


def added_words(m: Model, task_id: str, row: tasks.KeyDateRow, today: date) -> str:
    """The status line after Add a date's key date or plant event: "Plant event on Rigging plan: Turnaround, Mon 7 Dec to
    Fri 18 Dec."."""
    return f"{'Plant event' if row.plant else 'Key date'} on {m.task(task_id).title}: {row.description}, {key_dates.when_text(row, today)}."


# ---- the quick entry bar (decisions 678, 701 and 702) ----
def note_page(body: str, line: str, day: date) -> str:
    """The page with a line of notes under the day's heading, starting that day when the page hasn't one (decision 701)."""
    return notes_page.add_block(body, [line], day, True)


def without_note(body: str, line: str, day: date) -> str:
    """Undo after Shift+Enter: the page without that line (its last copy under the day), and the day's heading too when the
    line made it and nothing else is under it."""
    raw = body.split("\n")
    head = notes_page.heading_line(notes_page.day_title(day), 1)
    for i in range(len(raw) - 1, -1, -1):
        if raw[i] == line:
            del raw[i]
            if i > 0 and raw[i - 1] == head and (i == len(raw) or notes_page.HEADING.match(raw[i] or "") and notes_page.day_of(raw[i])):
                del raw[i - 1]
            break
    while raw and not raw[-1].strip():
        raw.pop()
    return "\n".join(raw)


def today_item(m: Model, task_id: str):
    """The task's open item on Today, or None."""
    return next((a for a in m.today_items() if a.subject == task_id), None)


def done_today(m: Model, task_id: str, today: date) -> bool:
    """Whether the task was marked Done on Today today: neither Later… nor Add to Today shows then (702)."""
    return any(a.subject == task_id for a in m.done_on(today))


# ---- what's gathered, for the pages (decisions 664, 679, 680 and 685; the pages since release 5.275) ----
@dataclass
class Row:
    """A resource's row: its section, the task it's on, its name and the line under it (both searched), its day, where a
    click goes, its mark (an ``img`` source), and markup after the name that isn't searched (a count, a pin)."""

    section: str
    task: str
    name: str
    second: str
    day: str
    href: str
    mark: str
    tip: str = ""
    after: str = ""
    whose: str = field(default="", compare=False)
    #: Words the search finds the row by that it doesn't show (release 5.204): a link's host, when the owner's description
    #: is on its row in the host's place.
    also: str = field(default="", compare=False)


def _links(pages: Pages, order: list[str]) -> list[Row]:
    marks = {"reference": "lk:ref", "link": "lk:link", "folder": "lk:folder", "text": "lk:note"}
    rows, seen = [], set()
    for tid in order:
        for x in links_of(pages.m, tid, pages.reference_links):
            if x.address in seen:
                continue
            seen.add(x.address)
            href = f"opendoc:{x.document}" if x.document else "openurl:" + quote(x.address, safe="")
            # Named for what it is, its second line after (release 5.270, decision 1322, amending 5.204's 906 and 907), with
            # its file's type or its app's as its mark.
            host = (urlsplit(x.address).hostname or "") if x.kind in ("link", "text") else ""
            rows.append(Row("links", tid, x.name, x.where, "", href, f"ft:{x.mark}" if x.mark else marks[x.kind], x.opens, also=host))
    return rows


def _files(pages: Pages, order: list[str]) -> list[Row]:
    m = pages.m
    came = {(c.task, d): c.saved for tid in order for c in m.notes_of(tid) for d in c.document_ids}
    rows, seen = [], set()
    for f in pages.files_in(order):
        if f.kind == "Link":  # a link is listed once, under Links (release 5.204, decision 909)
            continue
        key = (f.kind, f.name, f.task) if f.kind == "Old version" else f.document or (f.kind, f.name)
        if key in seen:
            continue
        seen.add(key)
        d = m.documents.get(f.document)
        original = d.original if d and d.original else ""
        kind = file_type(f.name, original)
        day, shown = dated_name(f.name) if f.kind in ("Saved file", "Old version") else ("", f.name)
        day = day or came.get((f.task, f.document), "")[:10]
        href = f"opendoc:{f.document}" if f.kind in ("Link", "Folder") else pages.show_key(f)
        tip = f"{type_name(kind)} · {f.kind}. " + ("Click to open it." if f.kind in ("Link", "Folder") else "Click to show it in File Explorer.")
        rows.append(Row("files", f.task, shown, d.description if d and d.description else "", short(to_date(day), pages.today) if day else "",
                        href, f"ft:{kind}", tip, ' <span class="sub">old version</span>' if f.kind == "Old version" else ""))
    return rows


def _emails(pages: Pages, picked: str, order: list[str]) -> list[Row]:
    ec, m = email_conversations, pages.m
    me = pages.me_name()
    rows = []
    for cv in ec.for_tasks(m, order):
        words = ec.snippet(ec.newest_words(m, cv, pages.content_of))
        second = ec.who(pages.senders(cv), me) + (f" · {words}" if words else "")
        n = len(cv.emails)
        rows.append(Row("emails", ec.task_in(cv, order) or picked, cv.subject, second, short(to_date(cv.newest.at), pages.today),
                        f"conv:{picked}/{cv.id}", "ft:mail", "Open the conversation: its emails, the newest first",
                        f' <span class="rel">&nbsp;{n}</span>' if n > 1 else ""))
    return rows


def _meetings(pages: Pages, picked: str, order: list[str], stop_at_projects: bool = False) -> list[Row]:
    """The picked task's meetings (``meeting_rows``: under it, or whose notes did something on it or under it), and each
    task above's own: a meeting directly under it, or whose notes did something on that task itself, not its other work.
    A meeting's name leaves out its day, said at the row's end (release 5.216, decision 937)."""
    m = pages.m
    found: dict[str, tuple[meeting_rows.MeetingRow, str]] = {
        r.meeting: (r, picked) for r in meeting_rows.rows(m, picked, stop_at_projects)}
    for tid in order:
        if tid == picked or tid not in m.tasks:
            continue
        for r in meeting_rows.rows(m, tid):
            own = tid in m.parents_of(r.meeting) or any(getattr(x, "task", None) == tid for x in r.touches)
            if own and r.meeting not in found:
                found[r.meeting] = (r, tid)
    out = []
    for r, tid in sorted(found.values(), key=lambda x: x[0].day or "", reverse=True):
        said = meeting_rows.words(m, r, tid, pages.content_of)
        out.append(Row("meetings", tid, meetings.name_without_day(m.task(r.meeting).title, r.day), said, short(to_date(r.day), pages.today) if r.day else "",
                       f"wsmeet:{r.meeting}", "lk:meeting", "Read its notes here, read only"))
    return out


def _summary(pages: Pages, picked: str) -> list[Row]:
    """The picked task's summaries and transcripts (release 5.170, decision 796): a meeting's, as its page's Summary
    section has them, each summary a row opening its capture, each transcript one opening in its own program."""
    m = pages.m
    rows = []
    for cid, text in transcripts.summaries(m, picked):
        words = " ".join(text.split())
        name = first_sentence(words) or words[:80]
        rows.append(Row("summary", picked, name, words[:160] if len(words.rstrip(". ")) > len(name) + 1 else "",
                        short(to_date(m.captures[cid].saved), pages.today), f"capture:{cid}", "lk:note", text.strip()))
    for d in transcripts.meeting_transcripts(m, picked):
        rows.append(Row("summary", picked, d.name, "Transcript", "", f"opensaved:{d.id}", "ft:text", "Open the transcript in its own program"))
    return rows


def _decisions(pages: Pages, order: list[str]) -> list[Row]:
    m = pages.m
    rows = []
    for d in (decisions.worded(m, x, pages.content_of) for x in decisions.of_tasks(m, order)):
        where = d.where(pages.today)
        rows.append(Row("decisions", d.task, d.words, f"in {where}" if where else "", short(to_date(d.day), pages.today),
                        f"capture:{d.capture}", "lk:decision", f"{d.more or d.words}\n\nClick to open its capture."))
    return rows


def decision_register(pages: Pages, picked: str, stop_at_projects: bool = False) -> list[tuple[str, str, str, str]]:
    """What the Decisions section's Copy puts on the clipboard here: the register of the decisions it lists, those of what's
    gathered for the task picked, with the same stop at a project below (release 5.222, decision 986), not the task
    page's scope."""
    m = pages.m
    order = [x for x in resource_order(m, picked, stop_at_projects) if x in m.tasks]
    return decisions.rows(m, decisions.of_tasks(m, order, pages.content_of), pages.today)


def resources(pages: Pages, picked: str, stop_at_projects: bool = False) -> dict[str, list[Row]]:
    """Every resource of what's gathered (680), by section, each row's ``whose`` its task's title. With
    ``stop_at_projects`` (release 5.222, decision 986) not a project below's. Since release 5.275 the work window reads
    ``work_lists`` and ``file_list.rows``; this keeps Links and Files beside them, as they were, for whoever asks."""
    m = pages.m
    order = [x for x in resource_order(m, picked, stop_at_projects) if x in m.tasks]
    out = {"links": _links(pages, order), "files": _files(pages, order), **work_lists(pages, picked, stop_at_projects)}
    for key in ("links", "files"):
        for r in out[key]:
            r.whose = m.task(r.task).title if r.task in m.tasks else ""
    return out


def work_lists(pages: Pages, picked: str, stop_at_projects: bool = False) -> dict[str, list[Row]]:
    """The work window's lists of what's gathered (release 5.275, decision 1317): a meeting's summaries and transcripts
    ("summary"), the email conversations ("emails"), the meetings and the decisions, each row's ``whose`` its task's
    title. Its files and links are ``file_list.rows``'."""
    m = pages.m
    order = [x for x in resource_order(m, picked, stop_at_projects) if x in m.tasks]
    out = {"summary": _summary(pages, picked), "emails": _emails(pages, picked, order),
           "meetings": _meetings(pages, picked, order, stop_at_projects), "decisions": _decisions(pages, order)}
    for rows in out.values():
        for r in rows:
            r.whose = m.task(r.task).title if r.task in m.tasks else ""
    return out


def words_of(query: str) -> list[str]:
    return query.casefold().split()


def matches(row: Row, words: list[str]) -> bool:
    """Whether a row has every word of the search (679), in its name, its second line or whose it is; a link by its host
    too (release 5.204), as the owner's description may be on its row in the host's place."""
    hay = f"{row.name}\n{row.second}\n{row.whose}\n{row.also}".casefold()
    return all(w in hay for w in words)


def filtered(found: dict[str, list[Row]], query: str) -> dict[str, list[Row]]:
    words = words_of(query)
    return {k: [r for r in rows if matches(r, words)] for k, rows in found.items()} if words else found


def marked(text: str, words: list[str]) -> str:
    """The words found marked in the text (679), as search marks them; the rest escaped."""
    if not words or not text:
        return esc(text)
    pattern = re.compile("|".join(re.escape(w) for w in sorted(set(words), key=len, reverse=True)), re.IGNORECASE)
    out, at = [], 0
    for mt in pattern.finditer(text):
        out.append(esc(text[at:mt.start()]))
        out.append(f'<span class="mark">{esc(mt.group(0))}</span>')
        at = mt.end()
    out.append(esc(text[at:]))
    return "".join(out)


def whose_chip(m: Model, task_id: str, picked: str, words: list[str]) -> str:
    """Whose a row is, after its name (664): "↑ on Fan deck" for a task above, "↳ on Confirm the frame size" for one under,
    nothing for the picked task's own. A click picks that task in the chain."""
    if not task_id or task_id == picked or task_id not in m.tasks:
        return ""
    up = task_id in above(m, picked)
    title = m.task(task_id).title
    words_html = marked(title if len(title) <= 40 else title[:39] + "…", words)
    tip = f"On {title}, {'above' if up else 'under'} {m.task(picked).title}. Click to pick it in the chain."
    return f' <a href="wspick:{esc(task_id)}" title="{esc(tip)}" style="text-decoration: none"><span class="{"multi" if up else "lbli"}">&nbsp;{"↑" if up else "↳"} on {words_html}&nbsp;</span></a>'


def page_commands(picked: str, page: str, meeting: bool = False) -> str:
    """A page's commands at its top right (release 5.275, decision 1317; Resources' sections' before it): Emails' New
    T-mail, Meetings' Discussion or meeting (release 5.170) with a meeting's Add summary…, Add transcript… and Process with
    Copilot… (release 5.287, decision 1258; Prepare for Copilot… until release 5.297) before it, and Decisions' Copy. "" for
    a page with none."""
    if page == "emails":
        return link(f"tmail:{picked}", "New T-mail", "A new email in Outlook, tagged for the task")
    if page == "meetings":
        out = link(f"meetingnotes:{picked}", "Discussion or meeting", "Notes of a discussion or meeting for the task")
        if meeting:
            out = (link(f"addsummary:{picked}", "Add summary…", "Paste the summary: a Zoom AI summary, or one made later") + " &nbsp;"
                   + link(f"addtranscript:{picked}", "Add transcript…", "Paste the transcript: kept whole as a file of the meeting's")
                   + " &nbsp;" + link(f"prepare:{picked}", PREPARE, PREPARE_TIP) + " &nbsp;" + out)
        return out
    if page == "decisions":
        return link(f"copydecisions:{picked}", "Copy", "Copy the decision register")
    return ""


#: What At hand says with nothing in it (decision 1325).
AT_HAND_EMPTY = "Pinned files, files you open and the newest emails show here."


def at_hand_html(groups: list[tuple[str, list]], fit=lambda name: name) -> str:
    """At hand (release 5.275, decision 1325): each group's name and count, then its rows, one line each: the mark, the
    name (``fit`` cuts it to the column) and the day. ``groups`` are ``file_list.AtHand.groups``: (name, ``HandRow``s)."""
    if not groups:
        return f'<p class="note">{esc(AT_HAND_EMPTY)}</p>'
    out = []
    for name, rows in groups:
        out.append(f'<p style="margin-top: 12px; margin-bottom: 2px"><span class="sub"><b>{esc(name)}</b> &nbsp;{len(rows)}</span></p>')
        cells = []
        for r in rows:
            cells.append(f'<tr><td valign="middle" width="20"><img src="{esc(r.mark)}" width="14" height="14"></td>'
                         f'<td valign="middle"><a href="{esc(r.href)}" title="{esc(r.tip)}"><span class="tl">{esc(fit(r.name))}</span></a></td>'
                         f'<td valign="middle" align="right" class="rel" width="52">{esc(r.day)}</td></tr>')
        out.append(f'<table width="100%" cellspacing="0" cellpadding="3">{"".join(cells)}</table>')
    return "".join(out)


# ---- reading a parent's or a meeting's notes in place (decisions 668 and 685) ----
EDIT_THERE_TIP = "Open its page at these lines in the browse window, to edit them there; this window stays open"


@dataclass(frozen=True)
class Place:
    """A place in notes read in place, for the outline: its anchor's name, its level (2 a day, 3 and on a heading), whether
    it's a day, and its words."""

    anchor: str
    level: int
    day: bool
    text: str


def read_html(pages: Pages, task_id: str, banner: str = "") -> tuple[str, list[Place]]:
    """A page's notes read in place, read only, as All notes shows them (668): each day with Edit there, a meeting's notes
    and a capture's block named, then its lines, a run of files as one line (release 5.201, decision 891). Quiet (Show
    what DocRepo added off, ``pages.quiet``), no block is named and updates and emails aren't drawn, as All notes By day
    draws them (decision 896), and since release 5.266 (release K) no file saved to the task: a file placed among a
    capture's words, a file dropped on the page and a picture are lines of their own. Returns the HTML and its places, in
    order, for the outline."""
    from docrepo import all_notes
    from docrepo.detail import FILE_KINDS

    m = pages.m
    an = all_notes.compose(m, task_id, None, task_id, trim=pages.trim())
    out = [banner] if banner else []
    places: list[Place] = []
    for day, blocks in an.days:
        first = (blocks[0].capture or "") if blocks else ""
        edit = link(f"notesgo:{task_id}:{first}", "Edit there", EDIT_THERE_TIP)
        out.append(f'<p class="anday"><a name="day:{day.isoformat()}"><span class="anday">{esc(notes_page.day_title(day))}</span></a>'
                   f' &nbsp;<span class="rel">{edit}</span></p>')
        places.append(Place(f"day:{day.isoformat()}", 2, True, notes_page.day_title(day)))
        for b in blocks:
            c = m.captures.get(b.capture or "")
            if c is not None and not pages.quiet:
                if c.item == "notes":
                    meeting = meeting_rows.meeting_of(m, c.id)
                    name = (pages.page_chip(meeting, "") + " ") if meeting and meeting != task_id else ""
                    out.append(f'<p class="src">{name}Meeting notes</p>')
                elif b.label:
                    out.append(f'<p class="src">{esc(b.label)}{f" · {esc(b.time)}" if b.time else ""}</p>')
            i = 0
            while i < len(b.lines):
                x = b.lines[i]
                if x.kind in FILE_KINDS and not pages.quiet:  # quiet, each is a line of its own (release 5.266)
                    files, i = pages.file_run(b.lines, i)
                    out.append(pages.files_line(files))
                    continue
                i += 1
                if x.kind == "heading" and not notes_page.day_of(x.text):
                    anchor = f"heading:{len(places)}"
                    out.append(f'<a name="{anchor}"></a>')
                    text = " ".join(markup.to_plain(x.text).split()) or "(an empty heading)"
                    places.append(Place(anchor, 2 + max(1, getattr(x, "level", 2) - 1), False, text))
                out.append(pages.note_line_html(x, page=b.page))
    if not an.days:
        out.append('<p class="note">No notes on this page yet.</p>')
    return "".join(out), places


def banner_html(text: str, back: str = "Back to this task's notes", extra: str = "") -> str:
    """The line over notes read in place or a subtask edited: what it is, then its links."""
    links = (f" &nbsp;{extra}" if extra else "") + f' &nbsp;{link("wsback:", back, "Alt+Left")} <span class="faint">Alt+←</span>'
    return f'<table width="100%" cellspacing="0" cellpadding="8" style="margin-bottom: 6px"><tr><td class="info">{text}{links}</td></tr></table>'


def meeting_words(pages: Pages, meeting: str, task_id: str) -> str:
    """What a meeting's notes did on the task (685), release 5.140's words, or its day."""
    m = pages.m
    r = next((x for x in meeting_rows.rows(m, task_id) if x.meeting == meeting), None)
    if r is None:
        return ""
    return meeting_rows.words(m, r, task_id, pages.content_of)


def short_day(day: str | date, today: date) -> str:
    return short(to_date(day), today)


__all__ = ["ADD_DATE", "Chain", "DEFAULT_NOTES", "DateRow", "Entry", "INNER_KEY", "KEY", "NAME", "NOTES_KEY", "NOTES_MODES", "Row",
           "above", "add_key_date", "at_hand_html", "added_words", "chain", "change_day", "dates", "day_text",
           "decision_register", "done_today", "gathered", "gathered_words", "inner_shown", "key_date_row", "notes_mode", "notes_modes", "outline",
           "outline_pages", "page_commands", "page_entries", "project_of", "read_day", "read_html", "read_key_date", "resource_order",
           "resources", "scope_words", "set_follow_up", "split_dates", "subtasks", "today_item",
           "under", "work_lists"]
