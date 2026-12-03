"""The timeline view (mods log round 1, M0019; round 4, M0067, releases 5.29 and 5.30): open tasks over the coming weeks.

One chart (decision 133): each project is a row that folds, so projects sit on adjacent rows and their overlaps read
straight down. Since release 5.221 (the design workspace's docs/mods/project-plan.md, decision 976) the rows start from the
outermost projects, those with no project above them on their first chain, in the tree's order; a project inside one is a
row inside its fold, as any subtask. Then one last row, **Not in a project** (``NOT_IN_PROJECT``), folded to start with,
holds the top-level tasks outside any project, a top-level collection's tasks in its place (decision 782), each as a
top-level task was, its fold stopping at a project below (which
has its own row). Before, each top-level task was a row. A row's bar runs from Start to Due (or to the Deadline when there's no Due), a deadline is a diamond, and a
routine task is a row of dots, one for each occurrence (a short bar when an occurrence spans days). A row with subtasks
on the chart has a summary bar, their span, with their deadlines; a parent with no dates in view has only that. There are
no group headers: Order by (top-level task, label, person, group, or a parent label's sublabels) sorts the rows that share
a parent by their key, then by their first date, and colours each title by its key. Bars are one colour, or coloured by
project, hours a week or priority (``BARS``; decision 234), and show their hours. The Labels and People filters work as the task tree's do. Parked,
closed and discarded tasks are left out, and open tasks with no dates are named under the chart; in Plan mode (release
5.30) they're rows of their own, to be dragged onto it. A task with a Duration and no Start or Due (release 5.104) has no
window to drag, only its deadline's diamond or its key dates, so in Plan mode its name has the same grip. Focus shows one
task and everything under it.

Key dates (release 5.31, the key dates plan) are marks on their task's row (``KeyMark``): a window a thin segment, a start
alone an opening bracket, an end alone a closing tick, a Deadline end a red diamond, a done one grey. A task whose only dates
in view are key dates has a row of its own, and a parent's summary bar takes in its subtasks' key dates. A key date ticked
as a plant activity is a plant event of its own (decision 149): a ``Band`` with its ``key_date``, in the events lane, down
the chart and in the lines naming what falls during one.

A range typed by hand (release 5.39, item 70, decision 225) is those exact days, from any day of the week: ``build``'s
``days``, which ``Timeline.days`` then gives. ``read_range_day`` reads what's typed.

Nothing here draws anything: ``docrepo/ui/timeline_view.py`` paints it. Ported from the mockup's ``timeline.js``.
"""
from __future__ import annotations

import calendar
import math
from collections.abc import Collection
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta

from docrepo import capacity, key_dates, kinds, tasks, ties
from docrepo.dates import add_months, long_date, monday_of, to_date
from docrepo.model import KeyDate, Model, Task
from docrepo.pages import num
from docrepo.schedule import days_in, due_of, start_of, week_of, windows
from docrepo.stories import and_list

#: What the rows can be ordered and their titles coloured by (decision 133), and "parent:" with a parent label's name.
ORDERS = (("top", "Top-level task"), ("label", "Label"), ("person", "Person"), ("group", "Group"))
PARENT = "parent:"
#: What the bars can be coloured by. "project" colours them by their top-level task, so it's named so since release 5.221
#: (decision 993); its key stays, as saved.
BARS = (("one", "One colour"), ("project", "Top-level task"), ("hours", "Hours a week"), ("priority", "Priority"))
#: The last row (release 5.221, decision 976): the top-level tasks outside any project, and the tasks in top-level
#: collections, which have no rows of their own (decision 782). Its ID is no task's.
NOT_IN_PROJECT = "~not-in-a-project"
NOT_IN_PROJECT_TITLE = "Not in a project"
#: Hours a week, light to dark: (below this many, its name).
HOUR_BINS = ((2.0, "Under 2"), (5.0, "2 to 5"), (10.0, "5 to 10"), (20.0, "10 to 20"), (math.inf, "20 or more"))
#: The ranges the view offers, in weeks.
RANGES = ((9, "9 weeks"), (13, "3 months"), (26, "6 months"), (52, "12 months"))
#: The longest range that can be typed, in days: five years, the capacity calendar's usual horizon.
MAX_RANGE_DAYS = 1830
#: How far a routine task is looked ahead for occurrences, and an undated task for any window at all.
_FAR = timedelta(days=3650)
#: The days a week of work is counted over, for hours a week.
_WORKDAYS = frozenset(range(5))


def order_choices(m: Model) -> list[tuple[str, str]]:
    """What the rows can be ordered by, as (key, name in "Order by …"): the fixed ways, then each parent label."""
    return [*((k, label.lower()) for k, label in ORDERS),
            *((PARENT + lb.name, lb.name) for lb in m.active_labels() if m.is_parent_label(lb.name))]


@dataclass(frozen=True)
class Band:
    """A plant event (release 5.9, M0028), shaded down the whole chart from its start to its end, whatever the filters,
    and a bar in the events lane under the scale (release 5.29)."""

    task: str
    title: str
    start: date
    end: date  # its last day
    key_date: int | None = None  # a key date ticked as a plant activity (release 5.31): its ID; its task's own tick: None


@dataclass(frozen=True)
class KeyMark:
    """A key date on its task's row (release 5.31): its days, its kind (``key_dates.kind``) and its ticks."""

    id: int
    first: date
    last: date
    kind: str  # "window", "on", "from" or "by"
    description: str = ""
    plant: bool = False
    deadline: bool = False
    done: bool = False


@dataclass(frozen=True)
class Row:
    """One task's row: its windows and deadline in view, its subtasks' span, and how to draw them."""

    task: str
    depth: int
    own: bool  # its own dates are in view; else it's here for its subtasks, or (in Plan mode) it has none
    windows: tuple[tuple[date, date], ...] = ()  # first and last day of each window in view
    deadline: date | None = None
    routine: bool = False
    late: bool = False  # an open one-time task whose Due (or Deadline) has passed
    not_started: bool = False
    colour: int = 0  # its top-level task's place among the top-level tasks: the task tree's group colours, in turn
    kids: int = 0  # its subtasks on the chart, shown or folded
    open: bool = False  # its subtasks are shown
    span: tuple[date, date] | None = None  # its subtasks' first and last day, for the summary bar
    sub_deadlines: tuple[date, ...] = ()  # its subtasks' deadlines in view
    undated: bool = False  # it has no dates at all: in Plan mode, a row with a grip, to be dragged onto the chart
    key: int | None = None  # its Order by key's place in ``Timeline.keys``, which colours its title
    plant_event: bool = False
    key_dates: tuple[KeyMark, ...] = ()  # its key dates that reach into view (release 5.31)
    unplaced: bool = False  # a Duration with no Start or Due (release 5.104): its deadline or key dates in view, and no bar

    @property
    def ctx(self) -> bool:
        """A parent here only for its subtasks, its name dimmed."""
        return not self.own and not self.undated

    @property
    def grip(self) -> bool:
        """In Plan mode, a grip to drag the name onto the chart: a task with no dates at all, or one whose Duration has no Start
        or Due to place it (5.48's open point, the owner's yes of 2026-11-07)."""
        return self.undated or self.unplaced


@dataclass(frozen=True)
class Timeline:
    start: date  # a Monday, unless the range was typed
    weeks: int  # a typed range's weeks are rounded up, for how the scale is drawn
    rows: tuple[Row, ...]
    undated: tuple[str, ...]  # open tasks with no dates at all, which aren't on it (outside Plan mode)
    events: tuple[Band, ...] = ()  # the plant events in view
    keys: tuple[str, ...] = ()  # Order by's keys, in order, for the titles' colours and their legend
    typed_days: int | None = None  # a typed range's length in days

    @property
    def end(self) -> date:
        """The day after the last one shown."""
        return self.start + timedelta(days=self.days)

    @property
    def days(self) -> int:
        return self.typed_days or self.weeks * 7

    def week_starts(self) -> list[date]:
        """The Mondays marked on the scale: each week up to three months, every fourth beyond, every thirteenth over two
        years."""
        every = 13 if self.weeks > 104 else 4 if self.weeks > 13 else 1
        first = self.start + timedelta(days=-self.start.weekday() % 7)
        return [first + timedelta(weeks=i) for i in range(0, math.ceil((self.end - first).days / 7), every)]

    def months(self) -> list[date]:
        """Where each month's name goes: its first day, and the range's first day when a week or more of that month is in
        view, or when no month would be named otherwise."""
        out = []
        first_next = add_months(self.start.replace(day=1), 1)
        if (first_next - self.start).days >= 7 or first_next >= self.end:
            out.append(self.start)
        d = first_next
        while d < self.end:
            out.append(d)
            d = add_months(d, 1)
        return out


def default_start(today: date) -> date:
    """The Monday of the week before this one, so the recent past shows too."""
    return monday_of(today) - timedelta(weeks=1)


def step(weeks: int) -> int:
    """How far Earlier and Later move, in weeks."""
    return 26 if weeks > 26 else 13 if weeks > 13 else 4


def step_days(weeks: int, typed_days: int | None = None) -> int:
    """How far Earlier and Later move, in days: ``step``, or for a typed range ``step`` of its length, but never further
    than the range itself, so no days are skipped."""
    if not typed_days:
        return step(weeks) * 7
    return min(step(math.ceil(typed_days / 7)) * 7, typed_days)


def read_range_day(text: str, last: bool = False) -> date | None:
    """A day typed for the range: 2027-01-31, 31 Jan 2027, Sun 31 Jan 2027, Jan 31, 2027, or a month, Jan 2027, which is its
    first day, or its last with ``last``. None when it's none of these, or a year that can only be a slip."""
    s = " ".join(text.replace(",", " ").split())

    def read(*forms: str) -> date | None:
        for form in forms:
            try:
                return datetime.strptime(s, form).date()
            except ValueError:
                continue
        return None

    day = read("%Y-%m-%d", "%a %d %b %Y", "%d %b %Y", "%d %B %Y", "%b %d %Y", "%B %d %Y")
    if day is None:
        day = read("%b %Y", "%B %Y")
        if day is not None and last:
            day = day.replace(day=calendar.monthrange(day.year, day.month)[1])
    return day if day is not None and 1900 <= day.year <= 2199 else None


def _colours(m: Model) -> dict[str, int]:
    return {t.id: i for i, t in enumerate(m.top_level())}


def marks(t: Task, start: date, end: date) -> tuple[tuple[tuple[date, date], ...], date | None]:
    """A task's windows that reach into [start, end), and its deadline when that falls inside."""
    wins = tuple((a, b) for a, b in windows(t, end) if b >= start and a < end)
    dl = to_date(t.deadline) if t.deadline else None
    return wins, dl if dl and start <= dl < end else None


def is_undated(t: Task, today: date, m: Model | None = None) -> bool:
    """No deadline, no window and (given the model) no key date at all: nothing to put on the chart."""
    return not t.deadline and not windows(t, today + _FAR) and not (m is not None and m.key_dates_of(t.id))


def is_unplaced(t: Task) -> bool:
    """A one-time task with a Duration and no Start or Due (release 5.104): ``schedule.windows`` gives it no window, so with a
    Deadline or key dates its row is those marks alone, and in Plan mode its name gets the grip an undated task's has."""
    return bool(t.duration) and not t.start and not t.due and not t.recurrence


def own_span(t: Task, today: date, m: Model | None = None) -> tuple[date, date] | None:
    """A one-time task's first and last day, its deadline included, and (given the model) its key dates (release 5.31); a
    routine one repeats, so its own dates don't count."""
    days = [] if t.recurrence else [d for w in windows(t, today + _FAR)[:1] for d in w] + ([to_date(t.deadline)] if t.deadline else [])
    if m is not None:
        days += [d for kd in m.key_dates_of(t.id) for d in key_dates.first_last(kd)]
    return (min(days), max(days)) if days else None


def key_marks(m: Model, task_id: str, start: date, end: date) -> tuple[KeyMark, ...]:
    """A task's key dates that reach into [start, end), as marks for its row."""
    out = []
    for kd in m.key_dates_of(task_id):
        a, b = key_dates.first_last(kd)
        if b >= start and a < end:
            out.append(KeyMark(kd.id, a, b, key_dates.kind(kd), kd.description, kd.plant, kd.deadline, bool(kd.done)))
    return tuple(out)


# ---- hours (item 53) ----
def workdays(first: date, last: date) -> int:
    """The workdays from ``first`` to ``last``, both counted; at least one."""
    n = sum((first + timedelta(days=i)).weekday() in _WORKDAYS for i in range((last - first).days + 1))
    return max(1, n)


def hours(t: Task, today: date) -> tuple[float, float | None] | None:
    """The task's whole work, as Capacity counts it: each lead's and each assignee's share of their role's hours, by their
    Involvement (``capacity.roles_of``; release 5.48, decision 196), and that a week: the total over its days, times the days
    in a week. Its days are its workdays, or every day with Runs through weekends, as Capacity spreads its hours (decision
    190). A routine task's hours are each time, so it has no week."""
    total = sum(h for _, h in capacity.roles_of(t))
    if not total:
        return None
    if t.recurrence:
        return total, None
    w = windows(t, today + _FAR)
    if not w:
        return total, None
    return total, total * week_of(_WORKDAYS, t.calendar_days) / max(1, days_in(*w[0], _WORKDAYS, t.calendar_days))


def _h(x: float) -> str:
    return f"{round(x, 1):g}"


def hours_label(t: Task, today: date, a_week: bool) -> str:
    """What a bar says (decision 135): "36 h", or "4.5 h/wk"; nothing without hours, or for a routine task."""
    h = hours(t, today)
    if not h or t.recurrence:
        return ""
    if a_week:
        return f"{_h(h[1])} h/wk" if h[1] is not None else ""
    return f"{_h(h[0])} h"


def hours_words(m: Model, t: Task, today: date) -> str:
    """The hours in words, for the tooltip and the card: "16 h: Tom Becker 4 h as lead, Sam and Ana 6 h each as assignees ·
    about 4 h a week". Each person's hours are their own, by their Involvement (release 5.48): "Priya Shah 12 h and Tom
    Becker 3 h (25%) as assignees"."""
    h = hours(t, today)
    if not h:
        return "No hours yet"

    def part(ids: list[str], x: float | None, role: str) -> str:
        if not ids or not x:
            return ""
        many = len(ids) > 1
        if all(t.share(role, p) == 100 for p in ids):
            return f"{and_list([m.person_name(p) for p in ids])} {_h(x)} h{' each' if many else ''} as {role}{'s' if many else ''}"
        own = [f"{m.person_name(p)} {_h(x * t.share(role, p) / 100)} h" + (f" ({t.share(role, p)}%)" if t.share(role, p) != 100 else "")
               for p in ids]
        return f"{and_list(own)} as {role}{'s' if many else ''}"

    parts = ", ".join(p for p in (part(t.leads, t.lead_hours, "lead"), part(t.assignees, t.assignee_hours, "assignee")) if p)
    if t.recurrence:
        return f"{_h(h[0])} h each time: {parts}"
    return f"{_h(h[0])} h: {parts}" + (f" · about {_h(h[1])} h a week" if h[1] is not None else "")


def hour_bin(t: Task, today: date) -> int:
    """Which of ``HOUR_BINS`` a task's hours a week fall in, or -1 without them."""
    h = hours(t, today)
    if not h or h[1] is None:
        return -1
    return next(i for i, (top, _) in enumerate(HOUR_BINS) if h[1] < top)


# ---- Plan mode's drops (release 5.48; the task templates design's Plan mode, decisions 136, 137 and 191) ----
def length_words(days: int, every_day: bool = False) -> str:
    """A length as the task page says it: "5 workdays", or "5 days" for a task that runs through weekends."""
    return f"{days} {'day' if every_day else 'workday'}{'' if days == 1 else 's'}"


def drop_dates(t: Task, start: date, end: date, mode: str) -> tuple[str | None, str | None]:
    """The Start and Due a drop on the chart sends, from the first and last day it was let go on: an end stretched leaves the
    other as it was, and a bar that ends at its deadline gets a Due when it's moved."""
    return (t.start if mode == "end" else start.isoformat()), (t.due if mode == "start" else end.isoformat())


def dropped(t: Task, start: str | None, due: str | None, workdays: Collection[int]) -> Task:
    """The task as a drop leaves it, worked out as ``tasks.update_task`` will make it for Plan mode (``tasks.worked_out``'s
    ``dragged``): a bar with a Duration moved, or an undated one dropped, keeps its number of days, so one moved across a
    weekend is wider but no more work; an end stretched takes the new length; and a rate's total follows the length."""
    new, _ = tasks.worked_out(t, {"start": start, "due": due}, workdays, dragged=True)
    return replace(t, **new)


def drop_changes(before: Task, after: Task) -> list[str]:
    """What a drop changes besides the dates, as the status log has it: "Duration 5 → 3 workdays", "assignee hours 30 → 18"."""
    out = []
    if before.duration is not None and after.duration is not None and before.duration != after.duration:
        out.append(f"Duration {before.duration} → {length_words(after.duration, after.calendar_days)}")
    for name, role in (("lead_hours", "lead"), ("assignee_hours", "assignee")):
        was, now = getattr(before, name), getattr(after, name)
        if was is not None and now is not None and round(was, 2) != round(now, 2):
            out.append(f"{role} hours {num(round(was, 2))} → {num(round(now, 2))}")
    return out


def drop_said(before: Task, after: Task, mode: str, today: date) -> str:
    """What a drop says it did (release 5.48), after the task's title: the dates it gave, as they'll be saved, and what else
    changed with them. A bar with a Duration moved says it kept its days; an undated one dropped, that it took its own. A Due
    that lands past the task's Deadline is said last (release 5.104), as Edit task warns; the Deadline itself never moves."""
    def day(value: str | None) -> str:
        return long_date(to_date(value), today) if value else "none"

    keeps = before.duration is not None and after.duration == before.duration
    length = length_words(after.duration, after.calendar_days) if after.duration is not None else ""
    said = {"new": f"Start and Due set: {day(after.start)} to {day(after.due)}" + (f", its own {length}" if keeps else ""),
            "start": f"Start moved to {day(after.start)}", "end": f"Due moved to {day(after.due)}",
            "move": f"now {day(after.start)} to {day(after.due)}" + (f", still {length}" if keeps else "")}[mode]
    past = [f"past its Deadline {day(after.deadline)}"] if after.due and after.deadline and to_date(after.due) > to_date(after.deadline) else []
    return ", ".join([said, *drop_changes(before, after), *past])


def drop_room(t: Task) -> str:
    """What dropping an undated task's name gives it: "its 3 workdays" with a Duration, else "a week" (decision 136)."""
    return f"its {length_words(t.duration, t.calendar_days)}" if t.duration else "a week"


# ---- ties on the chart (release 5.48, decision 259) ----
@dataclass(frozen=True)
class TieLink:
    """One tie as a selected bar's line shows it: from the date it counts from, ``source``'s start or end (``point``), or its key
    date's when ``key_date`` is set, to ``task``'s tied date, its "start" or "due" (``field``)."""

    source: str
    key_date: int | None
    point: str
    task: str
    field: str


def tie_links(m: Model, task_id: str) -> list[TieLink]:
    """The lines a selected bar draws (decision 259): to what its dates are tied to, and from it, or its key dates, to what's tied
    to them. Nothing for a task with no ties, so the chart stays calm with many."""
    t = m.tasks.get(task_id)
    out = [TieLink(x.source, x.key_date, x.point, task_id, f) for f, x in sorted(t.ties.items())] if t is not None else []
    for other in sorted(m.tied_to(task_id), key=lambda x: x.id):
        out += [TieLink(x.source, x.key_date, x.point, other.id, f) for f, x in sorted(other.ties.items()) if x.source == task_id and other.id != task_id]
    return out


def tie_day(point: str, start: str | None, end: str | None, either: bool = False) -> date | None:
    """The date a tie counts from: a start or an end. A key date with one date has it at both ends (``either``); a task's own
    dates are as they are, so one with no Start has no start to count from yet."""
    value = (start or (end if either else None)) if point == "start" else (end or (start if either else None))
    return to_date(value) if value else None


def follows(m: Model, moved: dict[str, Task], keys: dict[int, tuple[str | None, str | None]], workdays: Collection[int]) -> dict[str, Task]:
    """What a move will take with it, before it's saved (decision 259): each task tied, near or far, to the tasks in ``moved`` (as
    the move leaves them) or to the key dates in ``keys`` (their new start and end), with the dates ``tasks.follow`` will give it,
    worked out by the same rules (``ties.placement``, then ``tasks.worked_out``), each after what it's tied to. A task's key dates
    don't follow its dates. Closed and discarded tasks never move, and a discarded source moves nothing (decisions 185 and 258)."""
    own: dict[str, list[str]] = {}
    by_key: dict[int, list[str]] = {}
    for t in m.tasks.values():
        if t.discarded:
            continue
        for tie in t.ties.values():
            if tie.key_date is None:
                own.setdefault(tie.source, []).append(t.id)
            else:
                by_key.setdefault(tie.key_date, []).append(t.id)
    now = dict(moved)

    def ref(tie) -> date | None:
        if tie.key_date is not None:
            k = next((x for x in m.key_dates_of(tie.source) if x.id == tie.key_date), None)
            start, end = keys[tie.key_date] if tie.key_date in keys else (k.start, k.end) if k is not None else (None, None)
            return tie_day(tie.point, start, end, True)
        src = now.get(tie.source) or m.tasks.get(tie.source)
        return tie_day(tie.point, src.start, src.due) if src is not None else None

    out: dict[str, Task] = {}
    starts = [x for s in moved for x in own.get(s, [])] + [x for k in keys for x in by_key.get(k, [])]
    for x in ties.chain(lambda y: sorted(set(own.get(y, []))), sorted(set(starts))):
        t = m.tasks.get(x)
        if x in moved or t is None or t.discarded or t.state == "Closed":
            continue
        lands = {}
        for f, tie in t.ties.items():
            if ties.counts_in(m, tie):
                day = ref(tie)
                lands[f] = ties.landing(day, tie, workdays).isoformat() if day else None
        changes = ties.placement(t, lands, workdays)
        if not changes:
            continue
        if len(t.ties) == 2:  # with both tied, the length comes from them (decision 251)
            changes["duration"] = None
        new, _ = tasks.worked_out(t, changes, workdays)
        now[x] = out[x] = replace(t, **new)
    return out


# ---- Order by (decision 133) ----
def order_keys(m: Model, order: str) -> list[tuple[str, str]]:
    """The keys rows are ordered by, in order, as (key, name)."""
    if order.startswith(PARENT):
        return [(x, x) for x in m.sublabels(order[len(PARENT):])]
    if order == "label":
        return [(lb.name, lb.name) for lb in m.active_labels()]
    if order == "person":
        return [(p.id, p.name) for p in m.active_people()]
    if order == "group":
        return [(g, g) for g in m.groups()]
    return [(t.id, t.title) for t in m.top_level()]


def keys_of(m: Model, task_id: str, order: str) -> list[str]:
    """A task's keys: its labels (inherited ones too), people, their groups, or its top-level task."""
    t = m.task(task_id)
    if order == "label" or order.startswith(PARENT):
        return [name for name, _ in m.labels_of(task_id)]
    if order == "person":
        return [*dict.fromkeys((*t.leads, *t.assignees))]
    if order == "group":
        return [*dict.fromkeys(m.people[p].group for p in (*t.leads, *t.assignees) if p in m.people and m.people[p].group)]
    return [m.chains_of(task_id)[0][0]]


def key_of(m: Model, task_id: str, order: str, keys: list[tuple[str, str]] | None = None) -> int | None:
    """The first of a task's keys in Order by's order, which colours its title; None when it has none."""
    keys = keys if keys is not None else order_keys(m, order)
    mine = set(keys_of(m, task_id, order))
    return next((i for i, (k, _) in enumerate(keys) if k in mine), None)


def in_no_project(m: Model, task_id: str) -> bool:
    """Whether ``build`` places a task in Not in a project: no project on its first chain, the task itself included
    (release 5.221). Not ``Model.home_of``, which looks along every chain: a task under a plain top-level task first and
    under a project second has a home, yet its row is reached through Not in a project."""
    projects = m.project_ids()
    return not any(x in projects for x in m.chains_of(task_id)[0])


def build(m: Model, today: date, start: date, weeks: int, order: str = "top", labels: tuple[str, ...] = (),
          people: tuple[str, ...] = (), routine: bool = True, open_ids: Collection[str] = (), plan: bool = False,
          focus: str | None = None, typed_days: int | None = None, list_undated: bool = False) -> Timeline:
    """The timeline from ``start`` (a Monday) for ``weeks`` weeks, or from any day for ``typed_days`` days when the range was
    typed: the tree's rows, each shown under its parent when that's in ``open_ids``. In Plan mode, tasks with no dates are
    rows too, and not listed in ``undated`` unless ``list_undated`` asks. ``focus`` shows that task and what's under it."""
    if typed_days:
        weeks = math.ceil(typed_days / 7)
    end = start + timedelta(days=typed_days or weeks * 7)
    colours = _colours(m)
    keys = order_keys(m, order)

    def match(t: Task) -> bool:
        return ((not labels or any(name in labels for name, _ in m.labels_of(t.id)))
                and (not people or any(p in people for p in (*t.leads, *t.assignees))))

    hidden: dict[str, bool] = {}

    def out_with_routine(task_id: str) -> bool:
        """With Show routine off (release 5.167, decision 783): a routine task (a regular meeting's occurrences too) and
        everything reached only through one, as the task tree hides a routine task's subtree."""
        if task_id not in hidden:
            hidden[task_id] = True  # a loop can't be reached only through itself
            parents = [x for x in m.parents_of(task_id) if x in m.tasks]
            hidden[task_id] = kinds.is_routine(m, m.task(task_id)) or (bool(parents) and all(out_with_routine(x) for x in parents))
        return hidden[task_id]

    def base(t: Task) -> bool:  # a collection isn't work (decision 780), Quick tasks being one
        return kinds.is_work(t) and (routine or not out_with_routine(t.id)) and match(t)

    def dated(t: Task) -> bool:
        wins, dl = marks(t, start, end)
        return bool(wins or dl or key_marks(m, t.id, start, end))

    shown = {t.id for t in m.tasks.values() if base(t) and (dated(t) or (plan and is_undated(t, today, m)))}
    projects = m.project_ids()
    below: dict[tuple[str, bool], list[str]] = {}

    def under(task_id: str, free: bool = False) -> list[str]:
        """What's on the chart under a task; ``free``, in Not in a project, stopping at a project below (``Model.work_of``),
        which has a row of its own (release 5.221)."""
        if (task_id, free) not in below:
            ids = m.work_of(task_id)[1:] if free else m.descendants_of(task_id)
            below[task_id, free] = [x for x in ids if x in shown]
        return below[task_id, free]

    def has(task_id: str, free: bool = False) -> bool:
        return task_id in shown or bool(under(task_id, free))

    def first(task_id: str, free: bool = False) -> date:
        span = own_span(m.task(task_id), today, m) if task_id in shown else None
        return (span or sub_span(task_id, free) or (date.max, date.max))[0]

    def span_of(ids: Collection[str]) -> tuple[date, date] | None:
        spans = [s for x in ids if (s := own_span(m.task(x), today, m))]
        return (min(s[0] for s in spans), max(s[1] for s in spans)) if spans else None

    def deadlines_of(ids: Collection[str]) -> tuple[date, ...]:
        """Their deadlines in view: their own, and their key dates' ticked as one (decision 147)."""
        days = {d for x in ids if (d := marks(m.task(x), start, end)[1])}
        days |= {k.last for x in ids for k in key_marks(m, x, start, end) if k.deadline and start <= k.last < end}
        return tuple(sorted(days))

    def sub_span(task_id: str, free: bool = False) -> tuple[date, date] | None:
        return span_of(under(task_id, free))

    def sub_deadlines(task_id: str, free: bool = False) -> tuple[date, ...]:
        """Its subtasks' deadlines in view."""
        return deadlines_of(under(task_id, free))

    def ordered(ids: list[str], free: bool = False) -> list[str]:
        if order == "top":
            return ids
        place = {x: key_of(m, x, order, keys) for x in ids}
        return sorted(ids, key=lambda x: (len(keys) if place[x] is None else place[x], first(x, free), m.task(x).title.lower()))

    rows: list[Row] = []

    def through(ids: list[str], free: bool = False) -> list[str]:
        """The rows ``ids`` make: a collection has no row of its own, so its tasks stand in its place (decision 782); a
        routine task has none while Show routine is off (decision 783); in Not in a project (``free``) a project has none,
        having its own (release 5.221)."""
        out: list[str] = []
        for x in ids:
            t = m.tasks.get(x)
            if t is None or (not routine and out_with_routine(x)) or (free and x in projects):
                continue
            out += through(m.children_of(x), free) if kinds.is_collection(t) else [x]
        return list(dict.fromkeys(out))

    def walk(ids: list[str], depth: int, free: bool = False) -> None:
        for task_id in ordered([x for x in through(ids, free) if has(x, free)], free):
            t = m.task(task_id)
            kids = [x for x in through(m.children_of(task_id), free) if has(x, free)]
            own = task_id in shown and dated(t)
            wins, dl = marks(t, start, end) if own else ((), None)
            due = due_of(t, today)
            span = sub_span(task_id, free) if kids else None
            subs = sub_deadlines(task_id, free) if kids else ()
            rows.append(Row(task_id, depth, own, wins, dl, bool(t.recurrence),
                            own and not t.recurrence and due is not None and due.date < today, t.state == "Not started",
                            colours.get(m.chains_of(task_id)[0][0], 0), len(kids), bool(kids) and task_id in open_ids,
                            span if span and span[0] < end and span[1] >= start else None, subs,
                            task_id in shown and not own, key_of(m, task_id, order, keys), t.plant_event,
                            key_marks(m, task_id, start, end) if own else (), unplaced=own and is_unplaced(t)))
            if kids and task_id in open_ids:
                walk(kids, depth + 1, free)

    if focus and focus in m.tasks:
        walk([focus], 0)
    else:  # the outermost projects, then Not in a project (release 5.221, decision 976)
        from docrepo.project_lists import tree_order

        walk([x for x in tree_order(m) if x in projects and not any(y in projects for y in m.chains_of(x)[0][:-1])], 0)
        tops = [x for x in through([t.id for t in m.top_level()], True) if has(x, True)]
        if tops:
            inside = {y for x in tops for y in (x, *under(x, True)) if y in shown}
            span = span_of(inside)
            folded_open = NOT_IN_PROJECT in open_ids
            rows.append(Row(NOT_IN_PROJECT, 0, False, kids=len(tops), open=folded_open,
                            span=span if span and span[0] < end and span[1] >= start else None, sub_deadlines=deadlines_of(inside)))
            if folded_open:
                walk(tops, 1, True)
    # A collection (release 5.167), the built-in Quick tasks among them, has no dates of its own, so it's left out of them.
    undated = () if plan and not list_undated else tuple(t.id for t in m.tasks.values() if base(t) and is_undated(t, today, m))
    return Timeline(start, weeks, tuple(rows), undated, bands(m, start, end), tuple(name for _, name in keys) if order != "top" else (),
                    typed_days)


def all_bands(m: Model, until: date) -> list[Band]:
    """Every plant event up to ``until``: each task ticked as one, from its Start to its Due (or Deadline), a routine one
    each time it comes round (release 5.9, M0028); and each key date ticked as a plant activity, its own days, titled by
    its description, or its task's title when it has none (release 5.31, decision 149)."""
    out = [Band(t.id, t.title, a, b) for t in m.plant_events() for a, b in windows(t, until)]
    for t, kd in m.plant_activities():
        a, b = key_dates.first_last(kd)
        if a <= until:
            out.append(Band(t.id, kd.description or t.title, a, b, kd.id))
    return out


def bands(m: Model, start: date, end: date) -> tuple[Band, ...]:
    """The plant events that reach into [start, end), in date order."""
    return tuple(sorted((b for b in all_bands(m, end) if b.end >= start and b.start < end), key=lambda b: (b.start, b.title.lower())))


def tasks_during(m: Model, band: Band, today: date) -> int:
    """How many open tasks, other than plant events and the key date's own task, have a window in a plant event's days."""
    return sum(1 for t in m.tasks.values() if kinds.is_work(t) and not t.plant_event
               and not (band.key_date is not None and t.id == band.task)
               and any(a <= band.end and b >= band.start for a, b in windows(t, today + _FAR)))


def during_text(m: Model, dates: list[tuple[str, str | None]], today: date, task_id: str | None = None) -> str:
    """The line under a form's dates naming the plant events they fall in, such as "Start and Due fall during Spring
    outage, Tue 3 Nov to Sat 14 Nov." (release 5.9, M0028). ``dates`` are (name, YYYY-MM-DD or None); the task's own
    event isn't counted."""
    hits: dict[Band, list[str]] = {}
    for name, value in dates:
        try:
            day = date.fromisoformat(value) if value else None
        except ValueError:
            continue
        band = during(m, day, task_id)
        if band:
            hits.setdefault(band, []).append(name)
    return " ".join(f"{and_list(names)} {'falls' if len(names) == 1 else 'fall'} during {band.title}, {days_text(band, today)}."
                    for band, names in hits.items())


def days_text(band: Band, today: date) -> str:
    """A plant event's days: "Tue 3 Nov to Sat 14 Nov", or its one day."""
    if band.start == band.end:
        return long_date(band.start, today)
    return f"{long_date(band.start, today)} to {long_date(band.end, today)}"


def during(m: Model, day: date | None, task_id: str | None = None) -> Band | None:
    """The plant event a day falls in, if any, for the line under a date field (release 5.9, M0028): a plant event task's,
    or a key date ticked as a plant activity (release 5.31). The task's own events don't count."""
    if day is None:
        return None
    return next((b for b in all_bands(m, day + timedelta(days=1)) if b.task != task_id and b.start <= day <= b.end), None)


def tooltip(m: Model, task_id: str, today: date, order: str = "top", plan: bool = False) -> str:
    """What hovering a row shows: its title, dates, hours and people, a line each, and its keys when it has several."""
    t = m.task(task_id)
    lines = [t.title]
    if is_undated(t, today):
        lines.append("No dates yet" + (f": drag its name onto the chart to give it {drop_room(t)}" if plan else ""))
    elif is_unplaced(t):  # release 5.104: its Duration has nothing to count from, so its Deadline or key dates are all it shows
        lines.append("No Start or Due yet" + (f": drag its name onto the chart to give it {drop_room(t)}" if plan else ""))
    elif t.recurrence:
        nxt = due_of(t, today)
        lines.append(f"{t.recurrence} from {long_date(start_of(t), today)}" + (f", next {long_date(nxt.date, today)}" if nxt else ""))
    else:
        end = f" → Due {long_date(to_date(t.due), today)}" if t.due else f" → Deadline {long_date(to_date(t.deadline), today)}" if t.deadline else ""
        lines.append(f"Start {long_date(start_of(t), today)}{end}")
    if t.deadline and (t.due or t.recurrence or is_unplaced(t)):
        lines.append(f"Deadline {long_date(to_date(t.deadline), today)}" + (f", {t.deadline_desc}" if t.deadline_desc else ""))
    lines.append(hours_words(m, t, today))
    for label, ids in (("Lead", t.leads), ("Assignees", t.assignees)):
        if ids:
            lines.append(f"{label}: {', '.join(m.person_name(p) for p in ids)}")
    if order != "top":
        keys = order_keys(m, order)
        mine = set(keys_of(m, task_id, order))
        names = [name for k, name in keys if k in mine]
        if len(names) > 1:
            lines.append(f"{and_list(names)} (coloured by {names[0]})")
    if t.plant_event:
        lines.append("Plant event")
    lines += key_date_lines(m, task_id, today)
    return "\n".join(lines)


def key_date_text(kd: KeyDate, today: date) -> str:
    """One key date for the tooltip and the card: its marks (a flag for a plant activity, a diamond for a deadline), its
    description and dates, and "done"."""
    flags = "".join(x for x, on in (("\u2691 ", kd.plant), ("\u25c6 ", kd.deadline)) if on)
    return f"{flags}{key_dates.label(kd, today)}" + (" (done)" if kd.done else "")


def key_date_lines(m: Model, task_id: str, today: date) -> list[str]:
    """A task's key dates, a line each under "Key dates:", for the tooltip (release 5.31)."""
    kds = m.key_dates_of(task_id)
    return ["Key dates:", *(f"  {key_date_text(kd, today)}" for kd in kds)] if kds else []
