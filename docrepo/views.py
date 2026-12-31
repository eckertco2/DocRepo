"""What the browse tool's views list: the rows of its middle pane, worked out from a Model.

Lists and Documents are shown in tree form: each matching task under its parents,
which show dimmed for context. The task tree keeps a task's parents visible
when a filter hides them, dimmed too. Nothing here draws anything; the browse
window turns these rows into its lists.

Ported from the mockup's ``views.js`` (``treeRows``, ``prunedTree``, ``flatView``,
``docsView``, ``agendaGroups``, ``agendaMarkdown``, ``capacityView``) and the date
cells of ``model.js`` (``dueCell``, ``remText``).
"""
from __future__ import annotations

import sqlite3
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, timedelta

from docrepo import capacity, priorities, urgency
from docrepo.dates import day_diff, days_text, long_date, monday_of, short, to_date
from docrepo.lists import LISTS, TaskList, held_back, key_dates_due, list_tasks
from docrepo.model import TODAY_BAND_NAMES, TODAY_BANDS, AgendaItem, Model, Task, place_key
from docrepo.kinds import NOT_IN_A_PROJECT, is_line, is_work
from docrepo.meetings import PickRow
from docrepo.schedule import DueDate, due_of

#: The capacity view's number of weeks.
CAPACITY_WEEKS = 9


@dataclass(frozen=True)
class ViewDef:
    id: str
    label: str
    section: str = ""  # the heading it's listed under in the views pane
    note: str = ""


LIST_NOTES = {
    "due": "Open one-time tasks due within a week, soonest first. Routine tasks are left out.",
    "reminders": "Open tasks with a reminder in the next 7 days, soonest first. A past reminder stays until you clear it or the task "
                 "closes. On the day, DocRepo also shows a Windows notification.",
    "waiting": "Open tasks assigned to someone other than me.",
    "mine": "Open tasks where I'm an assignee.",
    "unplanned": "Open tasks the capacity calendar can't place: people but no hours, or hours but no dates.",
}

TODAY_NOTE = ("Your list for today, after today's meetings from your Outlook calendar (Settings → Today). Each item stays until you mark it Done, carrying over to the next day. Put a task on it with D "
              "while browsing, or Add to Today on its page. The box makes a quick task (under Quick tasks until Put under… on its "
              "row files it), or a note; Ctrl+Shift+D makes a quick task from anywhere. Below it, reminders whose day has come, and the tasks due in the next "
              "7 days that aren't on it yet, urgent ones first.")

REVIEW_NOTE = ("The weekly review, a step at a time: Unfiled, what's overdue or due soon, what's waiting on others, the projects due for "
               "review, what's gone quiet and the projects with no next step, each list with its own commands. A project is a task "
               "marked as one: Make it a project on its right-click menu. Next and Back (Alt+Right and Alt+Left) move between steps, "
               "passing over empty ones; Review leaves off where you were until it's done.")

ACTIVITY_NOTE = ("What happened, under the tasks it happened to: captures, changes, document versions and agenda items. For meeting "
                 "prep, Select, tick tasks or lines, then Add to agenda: a ticked line goes on as its task, with the line as the "
                 "item's note. No grouping lists everything newest first; What's Captures keeps only what captures made.")
MEETINGS_NOTE = ("The meetings held, newest first, each with where its processing with Copilot stands: Ready to process has a "
                 "transcript and is waiting for you. A click shows a meeting's page, a double-click opens it. The ones still to come "
                 "are in Agendas.")
PRIORITIES_NOTE = ("Open tasks by priority. Drag a card to another column or within its own, or use the keys: 1 to 4 put the selected "
                   "card in a bucket and 0 takes it out, Alt+Up and Alt+Down move it within its bucket, the arrow keys move between "
                   "cards, and Enter opens the task. A move to another column goes into the task's history. Urgent stays a flag "
                   "of its own; parked, closed and routine tasks aren't here.")
TEMPLATES_NOTE = ("Trees of tasks without dates. Nothing here shows on the task tree, the lists, the timeline or Capacity until you make "
                  "tasks from it.")

#: The lists with a view of their own. Urgent is a list still (the report has it), but since release 5.97 (the consolidation
#: plan's decision 386) it's the task tree's Urgent filter, not a view: its tasks are first in Today's Overdue and Next 7 days.
VIEW_LISTS: tuple[TaskList, ...] = tuple(x for x in LISTS if x.id in LIST_NOTES)
#: Views that are gone, and where their name leads instead: the view, and the task tree's filter it turns on. A wheel's
#: slot, the palette or a link that still names one goes there rather than nowhere (release 5.97).
RETIRED_VIEWS: dict[str, tuple[str, str]] = {"urgent": ("tasks", "urgent")}

VIEWS: tuple[ViewDef, ...] = (
    ViewDef("today", "Today", note=TODAY_NOTE),  # mods log round 1, M0016
    ViewDef("review", "Review", note=REVIEW_NOTE),  # release 5.128, the weekly review (decision 496): docrepo/review.py
    ViewDef("unfiled", "Unfiled"),
    ViewDef("tasks", "Task tree"),
    *(ViewDef(x.id, x.label, "Lists", LIST_NOTES[x.id]) for x in VIEW_LISTS),
    ViewDef("agenda", "Agendas", "Plan"),
    ViewDef("activity", "Activity", "Plan", ACTIVITY_NOTE),  # mods log round 2, M0032 (release 5.23): docrepo/activity.py
    ViewDef("meetings", "Meetings", "Plan", MEETINGS_NOTE),  # release 5.330, decision 1619: docrepo/ui/lists/meetings.py
    ViewDef("priorities", "Priorities", "Plan", PRIORITIES_NOTE),  # M0029, M0030 (release 5.23): docrepo/priorities.py
    ViewDef("timeline", "Timeline", "Plan"),  # mods log round 1, M0019: docrepo/timeline.py
    ViewDef("capacity", "Capacity", "Plan"),
    ViewDef("people", "People", "Manage"),
    ViewDef("labels", "Labels", "Manage"),
    ViewDef("tagged", "Tagged labels", "Manage"),  # release 5.79: docrepo/tagged.py
    ViewDef("glossaries", "Glossaries", "Manage"),  # release 5.171: docrepo/glossaries.py
    ViewDef("templates", "Templates", "Manage", TEMPLATES_NOTE),  # release 5.44: docrepo/templates.py
    ViewDef("docs", "Documents", "Manage"),
    ViewDef("discarded", "Discarded", "Manage", "Tasks and captures discarded as made by mistake, newest first. Nothing is deleted: "
                                                 "they're hidden from the other views, the lists, the pickers and search. Bring back "
                                                 "restores one."),
    ViewDef("settings", "Settings", "Manage"),
)
VIEW_IDS = {v.id: v for v in VIEWS}
LIST_IDS = {x.id: x for x in VIEW_LISTS}
#: The views whose counts ask for something: what's on Today, the captures waiting to be filed, and each list. The new
#: look's sidebar counts only these (the visual overhaul's stage O10, decision 81).
ASKS = frozenset({"today", "unfiled", *LIST_IDS})
#: Views that show tasks, so opening a task from them stays in them.
TASK_VIEWS = ("today", "review", "tasks", *LIST_IDS, "agenda", "activity", "meetings", "search")


def open_tasks(m: Model) -> int:
    """How many open tasks there are: the Task tree's count, beside it in the sidebar and in its header. A collection isn't
    counted (release 5.167, decision 780), nor a one-off meeting or an occurrence (release 5.336, decision 1649)."""
    return sum(1 for t in m.tasks.values() if is_work(t) and is_line(m, t))


def view_counts(m: Model, today: date, me: str | None) -> dict[str, int]:
    """The numbers shown next to the views."""
    counts = {
        "today": len(m.today_items()),
        "unfiled": len(m.unfiled_captures()) + len(m.unfiled_meetings()),  # meetings with no place too (release 5.343, decision 1734)
        "tasks": open_tasks(m),
        "people": len(m.active_people()),
        "labels": len(m.active_labels()),
        "docs": sum(1 for d in m.documents if not m.only_in_discarded(d)),
        "discarded": len(m.discarded_tasks()) + len(m.discarded_captures()),
    }
    counts.update({x.id: len(list_tasks(m, x, today, me)) for x in VIEW_LISTS})
    counts["due"] += len(key_dates_due(m, today))  # each key date due is a row of its own (release 5.31, decision 150)
    return counts


# ---- dates in a row ----
@dataclass(frozen=True)
class DueCell:
    text: str  # "16 Oct · 8 d", "Today", "Tomorrow", "3 d late", "2 d ago"
    days: str  # the short form for a narrow list: "8 d"
    cls: str  # "over", "soon" or ""
    tip: str  # "Due Fri 16 Oct, in 8 d"
    deadline: bool = False  # the task has no Due, so this is its deadline, shown in Due's place (M0003)


def rem_text(day: date, today: date) -> str:
    """A reminder that has passed is "ago", not overdue: it's a nudge, not a date the work missed."""
    n = day_diff(today, day)
    return f"{-n} d ago" if n < 0 else days_text(day, today)


def key_date_cell(due: object, today: date) -> DueCell:
    """A key date's Due column on the lists and Today (release 5.31): like a task's, from its end, or its start ("Starts")."""
    cell = due_cell(due.task, today, DueDate(due.day, "Starts" if due.starts else "Due"))  # type: ignore[attr-defined]
    assert cell is not None
    return cell


def due_cell(t: Task, today: date, d: DueDate | None = None, use_due: bool = True) -> DueCell | None:
    """The date a row shows: the task's days until due, or ``d`` (such as its reminder) instead."""
    if d is None and use_due:
        d = due_of(t, today)
    if d is None:
        return None
    n = day_diff(today, d.date)
    rem = d.label == "Reminder"
    if n < 0:
        text = days = f"{-n} d {'ago' if rem else 'late'}"
    elif n == 0:
        text = days = "Today"
    elif n == 1:
        text = days = "Tomorrow"
    else:
        text, days = f"{short(d.date, today)} · {n} d", f"{n} d"
    tip = f"{d.label} {long_date(d.date, today)}, {rem_text(d.date, today) if rem else days_text(d.date, today)}"
    return DueCell(text, days, "over" if n < 0 else "soon" if n <= 2 else "", tip, d.label == "Deadline")


def list_date(task_list: TaskList, t: Task, today: date) -> DueDate | None:
    """The date a list shows and sorts by: days until due, or the reminder for the Reminders list."""
    if task_list.date_of:
        d = task_list.date_of(t, today)
        return DueDate(d, "Reminder") if d else None
    return due_of(t, today)


def markers(m: Model, t: Task, critical: bool = True, routine: bool = True) -> list[tuple[str, str]]:
    """The chips after a task's title: (text, kind), kind being pri-critical, urgent, routine or multi. Of the priorities,
    rows show only Critical, as they show Urgent (decision 77); the task page shows every bucket, so it leaves this one out.
    ``routine`` False leaves out the "↻ Weekly" chip where a tile's kind mark says it instead (release 5.168, decision 786)."""
    out = []
    if critical and t.priority == "critical":
        out.append((priorities.name("critical"), "pri-critical"))
    if t.urgent:
        out.append(("Urgent", "urgent"))
    if routine and t.recurrence:
        out.append((f"↻ {t.recurrence}", "routine"))
    n = len(m.parents_of(t.id))
    if n > 1:
        out.append((f"{n} parents", "multi"))
    return out


def path_text(m: Model, task_id: str) -> str:
    """The first chain of parents above a task: "Reactor impeller upgrade › Installation"."""
    return " › ".join(m.task(x).title for x in m.chains_of(task_id)[0][:-1])


def project_text(m: Model, task_id: str) -> str:
    """A row's context on Today (the list rows review, decision L3): the task's project, the nearest project above it
    (``Model.project_of``, release 5.220, decision 974), or nothing when there's none. The whole path is in the row's
    tooltip."""
    project = m.project_of(task_id)
    return m.task(project).title if project else ""


def full_path(m: Model, task_id: str) -> str:
    return " › ".join(m.task(x).title for x in m.chains_of(task_id)[0])


# ---- tree form ----
@dataclass
class Node:
    """A row in tree form. ``kind`` is task, doc or group. ``match`` False is a parent shown only for context, dimmed.
    ``group`` is the top-level task's group, for its colour (-1 is grey)."""

    id: str
    kind: str = "task"
    depth: int = 0
    group: int = 0
    match: bool = True
    children: list[Node] = field(default_factory=list)
    label: str = ""  # a group's heading


def walk(nodes: list[Node]):
    """Every node, depth first."""
    for n in nodes:
        yield n
        yield from walk(n.children)


@dataclass(frozen=True)
class TreeFilter:
    parked: bool = False
    closed: bool = False
    routine: bool = True
    #: Tasks with any of these labels, and any of these people as lead or assignee (several of each since mods log round 1, M0018).
    labels: tuple[str, ...] = ()
    people: tuple[str, ...] = ()
    #: A task just saved in the capture window: it shows whatever the filters, with its parents, until something else is selected.
    pin: str | None = None
    #: Tasks in any of these priorities, "" being Not ranked (release 5.23).
    priorities: tuple[str, ...] = ()
    #: Only these tasks match (release 5.24): a section of the grouped task tree.
    only: frozenset[str] | None = None
    #: Only urgent tasks match (release 5.97, the consolidation plan's decision 386): the Urgent view's tasks, in the tree.
    urgent: bool = False

    @property
    def filtered(self) -> bool:
        return bool(self.labels or self.people or self.priorities or self.urgent) or self.only is not None


def task_tree(m: Model, f: TreeFilter) -> list[Node]:
    """The task tree: top-level tasks and their subtasks, as the filters allow.

    Show routine off hides recurring tasks, such as meetings, with their subtasks; a subtask with another parent still
    shows there. With a label or person filter on, a parent that doesn't match shows dimmed (``match`` False). A task
    matches with any of the filter's labels and any of its people.
    """
    def pass_state(t: Task) -> bool:
        if t.collection:  # release 5.167 (decision 781): no state to show; archived, it's hidden as closed tasks are
            return not t.discarded and (f.closed or t.state != "Closed")
        return (not t.discarded and (f.parked or t.state != "Parked") and (f.closed or t.state != "Closed")
                and (f.routine or not t.recurrence))

    def pass_filter(t: Task) -> bool:
        if t.collection and (f.people or f.priorities or f.urgent):  # its people, priority and Urgent are kept unseen (779)
            return False
        return ((not f.labels or any(name in f.labels for name, _ in m.labels_of(t.id)))
                and (not f.people or any(p in f.people for p in (*t.leads, *t.assignees)))
                and (not f.priorities or (t.priority or "") in f.priorities)
                and (not f.urgent or t.urgent)
                and (f.only is None or t.id in f.only))

    pinned = {f.pin, *m.ancestors_of(f.pin)} if f.pin and f.pin in m.tasks else set()
    seen: dict[str, bool] = {}

    def visible(task_id: str) -> bool:
        if task_id not in seen:
            t = m.task(task_id)
            seen[task_id] = task_id in pinned or (pass_state(t) and (pass_filter(t) or any(
                pass_state(m.task(d)) and pass_filter(m.task(d)) for d in m.descendants_of(task_id))))
        return seen[task_id]

    groups = 0

    def build(ids: list[str], depth: int, group: int) -> list[Node]:
        nonlocal groups
        out = []
        for task_id in ids:
            if not visible(task_id):
                continue
            g = group
            if depth == 0:
                g, groups = groups, groups + 1
            node = Node(task_id, depth=depth, group=g, match=pass_filter(m.task(task_id)) or task_id == f.pin)
            node.children = build(m.children_of(task_id), depth + 1, g)
            out.append(node)
        return out

    return build([t.id for t in m.top_level()], 0, 0)


# ---- the task tree, grouped (release 5.24) ----
#: The task tree's Group by, besides each parent label (``"pl:"`` and its name), which groups by its sublabels.
TREE_GROUPS = (("", "No grouping"), ("group", "Group"), ("person", "Person"), ("label", "Label"))


@dataclass
class TreeSection:
    """One section of the grouped task tree: a group, person or label, how many of its tasks match, and their tree."""

    name: str
    count: int
    nodes: list[Node]
    sub: str = ""


def tree_sections(m: Model, f: TreeFilter, how: str) -> list[TreeSection]:
    """The task tree grouped by people's groups, people, labels or a parent label's sublabels (``"pl:"`` and its name):
    a section for each, holding its tasks as the filters allow, in tree shape, with their parents dimmed for context.
    With the People or Labels filter on, only the ticked people, their groups or the ticked labels get a section. A task
    in two groups is in both; one in none is in the last section ("No group", "No one", "No label")."""
    matched = [n.id for n in walk(task_tree(m, f)) if n.match]

    def section(name: str, ids: list[str], sub: str = "") -> TreeSection | None:
        ids = list(dict.fromkeys(ids))
        if not ids:
            return None
        return TreeSection(name, len(ids), task_tree(m, replace(f, only=frozenset(ids))), sub)

    def people_of(task_id: str) -> list[str]:
        t = m.task(task_id)
        return [p for p in dict.fromkeys((*t.leads, *t.assignees)) if not f.people or p in f.people]

    out: list[TreeSection | None] = []
    if how in ("group", "person"):
        active = [p for p in m.active_people() if not f.people or p.id in f.people]
        if how == "group":
            for g in m.groups():
                members = {p.id for p in active if p.group == g}
                out.append(section(g, [x for x in matched if members & set(people_of(x))]))
            grouped = {p.id for p in active if p.group}
            out.append(section("No group", [x for x in matched if people_of(x) and not grouped & set(people_of(x))]))
        else:
            for p in active:
                out.append(section(p.name, [x for x in matched if p.id in people_of(x)], ", ".join(v for v in (p.group, p.role) if v)))
        if not f.people:
            out.append(section("No one", [x for x in matched if not people_of(x)]))
    elif how == "label" or how.startswith("pl:"):
        parent = how[3:] if how.startswith("pl:") else None
        names = m.sublabels(parent) if parent else [lb.name for lb in m.active_labels() if not m.is_parent_label(lb.name)]
        names = [n for n in names if not f.labels or n in f.labels]
        for n in names:
            out.append(section(m.label_path(n) if not parent else n, [x for x in matched if any(name == n for name, _ in m.labels_of(x))]))
        if not f.labels:
            none = f"No {parent.lower()}" if parent else "No label"
            out.append(section(none, [x for x in matched if not any(name in names for name, _ in m.labels_of(x))]))
    return [s for s in out if s is not None]


# ---- sorting ----
#: How the task tree and the lists can be sorted (mods log round 1, M0015). Each sorts the tasks under each parent, so
#: the tree keeps its shape. "default" is the view's own order: tree order, or soonest first for a list.
SORTS: tuple[tuple[str, str], ...] = (("default", "Default order"), ("due", "Due date"), ("priority", "Priority"), ("title", "Title"),
                                      ("state", "State"), ("updated", "Last updated"))
STATE_ORDER = {"In progress": 0, "Not started": 1, "Parked": 2, "Closed": 3}


def last_updated(m: Model) -> dict[str, str]:
    """When each task last changed: its latest status log entry or capture, else when it was created ("YYYY-MM-DD HH:MM")."""
    def norm(at: str | None) -> str:
        return (at or "").replace("T", " ")[:16]

    out = {t.id: norm(t.created) for t in m.tasks.values()}
    for e in m.status:
        out[e.task] = max(out.get(e.task, ""), norm(e.at))
    for c in m.live_captures():
        for task_id in m.capture_tasks(c):
            out[task_id] = max(out.get(task_id, ""), norm(c.saved))
    return out


def sort_tree(m: Model, nodes: list[Node], how: str, today: date) -> list[Node]:
    """``nodes`` with each task's subtasks sorted, and the top-level tasks too, their colour bands numbered again in the
    new order. Due date sorts a task by the soonest Due (else Deadline) among it and the subtasks shown under it, undated
    last; Last updated puts the latest first. Ties keep the view's own order."""
    if how == "default" or how not in dict(SORTS):
        return nodes
    updated = last_updated(m) if how == "updated" else {}

    def soonest(n: Node) -> date:
        days = [d.date for x in walk([n]) if x.kind == "task" and (d := due_of(m.task(x.id), today))]
        return min(days, default=date.max)

    def key(n: Node):
        t = m.task(n.id)
        if how == "due":
            return soonest(n)
        if how == "priority":  # release 5.23: Critical first, each bucket in its order, Not ranked last
            return priorities.sort_key(t)
        if how == "title":
            return t.title.casefold()
        if how == "state":
            return STATE_ORDER.get(t.state, 9)
        return updated.get(n.id, "")

    def sort(level: list[Node]) -> list[Node]:
        for n in level:
            n.children = sort(n.children)
        return sorted(level, key=key, reverse=how == "updated")

    out = sort(nodes)
    for g, top in enumerate(out):
        for x in walk([top]):
            x.group = g
    return out


def pruned_tree(m: Model, holds: Callable[[str], bool], first: Callable[[str], str] | None = None) -> list[Node]:
    """The task tree cut down to tasks that hold something, with every parent kept for context (``match`` False).
    ``first`` orders siblings (by default, tree order)."""
    keep_cache: dict[str, bool] = {}

    def keep(task_id: str) -> bool:
        if task_id not in keep_cache:
            keep_cache[task_id] = holds(task_id) or any(holds(d) for d in m.descendants_of(task_id))
        return keep_cache[task_id]

    groups = 0

    def build(ids: list[str], depth: int, group: int) -> list[Node]:
        nonlocal groups
        kept = [x for x in ids if keep(x)]
        if first:
            kept.sort(key=first)
        out = []
        for task_id in kept:
            g = group
            if depth == 0:
                g, groups = groups, groups + 1
            node = Node(task_id, depth=depth, group=g, match=holds(task_id))
            node.children = build(m.children_of(task_id), depth + 1, g)
            out.append(node)
        return out

    return build([t.id for t in m.top_level()], 0, 0)


def list_tree(m: Model, task_list: TaskList, today: date, me: str | None) -> list[Node]:
    """A list in tree form: each matching task under its parents. Groups come soonest-due first, and so do subtasks."""
    matching = {t.id for t in list_tasks(m, task_list, today, me)}

    def when(task_id: str) -> str:
        d = list_date(task_list, m.task(task_id), today)
        return d.date.isoformat() if d else "9999"

    def soonest(task_id: str) -> str:
        return min((when(x) for x in (task_id, *m.descendants_of(task_id)) if x in matching), default="9999")

    return pruned_tree(m, lambda x: x in matching, soonest)


def documents_tree(m: Model, task_filter: str | None = None, include_subtasks: bool = True) -> list[Node]:
    """Documents in tree form: each task that holds documents, under its parents, with its documents first under it.
    With a Task filter, only that task's documents (and its subtasks'); without one, documents not filed yet come last."""
    scope = None
    if task_filter:
        scope = {task_filter, *m.descendants_of(task_filter)} if include_subtasks else {task_filter}
    by_task: dict[str, list[str]] = {}
    for d in m.documents:
        for task_id in m.document_holders(d):
            by_task.setdefault(task_id, []).append(d)

    def in_scope(task_id: str) -> bool:
        return scope is None or task_id in scope

    tree = pruned_tree(m, lambda x: in_scope(x) and bool(by_task.get(x)) and not m.task(x).discarded)
    for node in walk(tree):
        if node.kind == "task" and in_scope(node.id):
            node.children[:0] = [Node(d, "doc", node.depth + 1, node.group) for d in by_task.get(node.id, [])]
    if scope is None:
        unfiled = [d for d in m.documents if not m.document_holders(d) and not m.only_in_discarded(d)]
        if unfiled:
            tree.append(Node("", "group", 0, -1, False, [Node(d, "doc", 1, -1) for d in unfiled], "Not filed yet"))
    return tree


def collapse_level(nodes: list[Node], expanded: set[str]) -> set[str]:
    """Collapse a level: close every expanded task none of whose subtasks is expanded, so each branch folds up one step."""
    shown = list(_shown(nodes, expanded))
    open_ids = {n.id for n in shown if n.children and n.id in expanded}
    closing = {n.id for n in shown if n.id in open_ids and not any(k.id in open_ids for k in n.children)}
    return expanded - closing


def expand_level(nodes: list[Node], expanded: set[str]) -> set[str]:
    """Expand a level: open every collapsed task that has subtasks, so each branch shows one more level."""
    return expanded | {n.id for n in _shown(nodes, expanded) if n.children and n.id not in expanded}


def _shown(nodes: list[Node], expanded: set[str]):
    for n in nodes:
        yield n
        if n.id in expanded:
            yield from _shown(n.children, expanded)


# ---- unfiled captures ----
SOURCE_NAMES = {"typed": "Typed", "outlook_email": "Email", "file_path": "File path"}
#: What a capture the email intake made says, in the Unfiled view and on its page (release 5.265, decision 1198).
INTAKE_CHIP = "From email intake"


@dataclass(frozen=True)
class CaptureRow:
    id: str
    title: str
    sub: str
    source: str
    saved: str
    #: Made by the email intake (release 5.265, the design workspace's docs/mods/email-intake-plan.md, decision 1198): the
    #: row says "From email intake", so the owner can tell it from one they captured by hand.
    intake: bool = False


def unfiled_rows(m: Model, today: date) -> list[CaptureRow]:
    """Unfiled captures, newest first, each the email intake made marked (release 5.265)."""
    rows = []
    unfiled = m.unfiled_captures()
    pulled = m.pulled() if any(c.emails for c in unfiled) else {}
    for c in reversed(unfiled):
        n = len(c.documents)
        sub = f"{n} document{'s' if n > 1 else ''}" if n else ""  # no ID: rows don't show one (decision L4)
        saved = c.saved[11:16] if c.saved[:10] == today.isoformat() else short(to_date(c.saved), today)
        rows.append(CaptureRow(c.id, c.title, sub, SOURCE_NAMES.get(c.source, c.source), saved, c.id in pulled))
    return rows


# ---- discarded tasks and captures (mods log round 1, M0021) ----
@dataclass(frozen=True)
class DiscardedRow:
    kind: str  # task or capture
    id: str
    title: str
    sub: str
    reason: str
    when: str  # when it was discarded, as a row shows it


def discarded_rows(m: Model, today: date, others: Iterable[tuple[str, str, str, str, str, str]] = ()) -> list[DiscardedRow]:
    """Discarded tasks and captures, and ``others`` (templates, as their kind, ID, title, sub-line, reason and when), the most
    recently discarded first."""
    def when(at: str) -> str:
        return at[11:16] if at[:10] == today.isoformat() else short(to_date(at), today)

    items = [(t.discarded or "", DiscardedRow("task", t.id, t.title, path_text(m, t.id), t.discard_reason or "", when(t.discarded or "")))
             for t in m.discarded_tasks()]  # no IDs (decision L4): the row's icon says what it is, and its tooltip has the ID
    items += [(c.discarded or "", DiscardedRow("capture", c.id, c.title, f"saved {short(to_date(c.saved), today)}",
                                               c.discard_reason or "", when(c.discarded or ""))) for c in m.discarded_captures()]
    items += [(at, DiscardedRow(kind, item, title, sub, reason, when(at))) for kind, item, title, sub, reason, at in others]
    return [row for _, row in sorted(items, key=lambda x: x[0], reverse=True)]


# ---- Today (mods log round 1, M0016) ----
def since_text(added: str, today: date) -> str:
    """When a carried-over item was added, as "since Mon": the weekday within the past week, else the date."""
    day = to_date(added)
    return ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")[day.weekday()] if day_diff(day, today) <= 6 else short(day, today)


def today_groups(m: Model, today: date) -> list[tuple[str, list[AgendaItem]]]:
    """Today's open items, under their heading: since release 5.148 (decisions 643 and 644) one list in the owner's order,
    "Today", where a carried item keeps its "since Mon" on its row; until the first drag, those carried over first, the
    oldest first, then today's as they came. Before, Carried over and Added today were two groups. Empty with no items.
    Since release 5.154 the list is in priority order, its bands in ``today_bands``."""
    items = m.today_items()
    return [("Today", items)] if items else []


def today_half(m: Model, a: AgendaItem, urgent: Collection[int]) -> tuple[str, bool]:
    """Where a Today item sits (release 5.176, decision 820): its band, and whether it's in the band's urgent half.
    ``urgent`` is ``urgency.urgent_ids`` of Today's items."""
    return m.today_band(a), a.id in urgent


def on_now(now: str | Collection[str] | None) -> frozenset[str]:
    """The tasks on Now as a set, whether given as a list (release 5.219), one task (release 5.177's current task) or None."""
    if not now:
        return frozenset()
    return frozenset((now,)) if isinstance(now, str) else frozenset(now)


def today_order(m: Model, today: date, workdays: Collection[int] | None = None,
                current: str | Collection[str] | None = None) -> list[AgendaItem]:
    """Today's order, the one everything that shows or walks it reads (release 5.176, the urgency plan's decision 820): by
    band (priority, as ``Model.today_items``), then the band's urgent tasks first (``urgency``: the tick, overdue, or due
    within two workdays), and in each half the owner's own order (``place_key``). The Model has no clock, so its own
    ``today_items`` keeps the band and the owner's order alone; the Today view, the side panel, the moves, the keyboard and
    the next item after a tick go through this. ``current`` is the tasks on Now (release 5.219, the design workspace's
    ``docs/mods/card-and-now-plan.md``, decision 951; the one current task since release 5.177, decision 828): their items
    are left out, as each is shown once, under Now, above the bands. Without it, every open item, as the places are set
    (decision 940)."""
    now = on_now(current)
    items = [a for a in m.today_items() if a.subject not in now]
    hot = urgency.urgent_ids(m, items, today, workdays)
    return sorted(items, key=lambda a: (TODAY_BANDS.index(m.today_band(a)), a.id not in hot, place_key(a)))


def today_bands(m: Model, today: date | None = None, workdays: Collection[int] | None = None,
                current: str | Collection[str] | None = None) -> list[tuple[str, str, list[AgendaItem]]]:
    """Today's bands that have items (release 5.154, decision 688), top to bottom: each band's key ("" for Not ranked), its
    name, and its items in the owner's order. Given a day (release 5.176, decision 820), each band's urgent tasks come
    first, in ``today_order``; without one, the owner's order alone, as ``Model.today_items`` has it. The items of the
    tasks on Now (``current``, release 5.219, decision 951; one current task since release 5.177) are left out of their
    bands: they're under Now."""
    now = on_now(current)
    items = (today_order(m, today, workdays, now) if today is not None
             else [a for a in m.today_items() if a.subject not in now])
    return [(key, TODAY_BAND_NAMES[key], its) for key in TODAY_BANDS if (its := [a for a in items if m.today_band(a) == key])]


def today_due_entries(m: Model, today: date, me: str | None, mine_only: bool = False) -> list:
    """Today's Overdue and Next 7 days, for the Today view and the Today side panel (release 5.43): tasks and key dates
    together, those of urgent tasks first (release 5.97, the consolidation plan's decision 386, as the Urgent view is gone),
    then soonest first; on the same day, a key date before a task."""
    tasks = due_this_week(m, today, me, mine_only)
    # Each key date a row of its own (release 5.31, decision 150); a task waiting for its reminder is left out (decision 418).
    # One whose day has come and whose task is on Today is named on its row there instead (release 5.335, decision 1652).
    on_today = {a.subject for a in m.today_items() if a.subject}
    dues = [d for d in key_dates_due(m, today, me, mine_only)
            if not waiting_for_reminder(m, d.task, today, d.day) and not (d.day <= today and d.task.id in on_today)]
    entries = sorted([*((not t.urgent, d.date if (d := due_of(t, today)) else date.max, 1, i, t) for i, t in enumerate(tasks)),
                      *((not d.task.urgent, d.day, 0, i, d) for i, d in enumerate(dues))], key=lambda e: e[:4])
    return [e[4] for e in entries]


def late_words(days: int, starts: bool = False) -> str:
    """How long ago a date come was: "today", "3 d late", or "started 3 d ago" for a key date with only a start."""
    return "today" if not days else f"started {days} d ago" if starts else f"{days} d late"


def come_words(come: list, today: date) -> str:
    """A Today row's words for its task's key dates whose day has come (release 5.335, decision 1652): "Key date: Vendor
    test, today", "3 d late", or "started 3 d ago" for one with only a start; the first of them, then how many more."""
    if not come:
        return ""
    first = come[0]
    late = (today - first.day).days
    what = f"Key date: {first.key_date.description}" if first.key_date.description else "Key date"
    return f"{what}, {late_words(late, first.starts)}" + (f", and {len(come) - 1} more" if len(come) > 1 else "")


#: The two groups what's due is shown in on Today (release 5.340, decision 1665).
OVERDUE, NEXT_7_DAYS = "Overdue", "Next 7 days"


def due_groups(entries: list, today: date) -> list[tuple[str, list]]:
    """``today_due_entries``' rows as Overdue, left out when nothing is, and Next 7 days, always there, each in its own order
    (release 5.340, decision 1665)."""
    def late(entry: object) -> bool:
        if isinstance(entry, Task):
            due = due_of(entry, today)
            return due is not None and due.date < today
        return entry.day < today  # type: ignore[attr-defined]

    over = [e for e in entries if late(e)]
    return [*([(OVERDUE, over)] if over else []), (NEXT_7_DAYS, [e for e in entries if not late(e)])]


def entry_task(entry: object) -> Task:
    """The task a row of Today's Overdue and Next 7 days is about: the task itself, or a key date's."""
    return entry if isinstance(entry, Task) else entry.task  # type: ignore[attr-defined]


def find_text(m: Model, task_id: str) -> str:
    """What Find in this view looks through for a task (mods log round 2, M0026): its ID, title, description, current
    status, labels (inherited ones too) and people, in lower case."""
    t = m.task(task_id)
    names = [m.person_name(p) for p in dict.fromkeys([*t.leads, *t.assignees])]
    return " ".join([t.id, t.title, t.description, t.current_status, *(name for name, _ in m.labels_of(task_id)), *names]).lower()


def waiting_for_reminder(m: Model, t: Task, today: date, day: date | None) -> bool:
    """A task whose reminder is still to come (release 5.116, decision 418): a reminder says when you want to hear about it,
    so Overdue and Next 7 days leave it out until then. That's how Later takes a row off that list.
    Since release 5.335 a repeating reminder's next time, always ahead, doesn't hide a date (``day``) that has come; a day the
    owner picked still does (``lists.held_back``)."""
    if not t.reminder or to_date(t.reminder) <= today:
        return False
    return day is None or day > today or held_back(m, t, today)


def due_this_week(m: Model, today: date, me: str | None, mine_only: bool = False) -> list[Task]:
    """Today's Overdue and Next 7 days (mods log round 2, M0050): the Overdue and next 7 days list's tasks, soonest first,
    that aren't on Today yet, nor waiting for a reminder still to come (release 5.116, decision 418). With Mine only, those
    I lead or am assigned to. The sidebar's Overdue and next 7 days list keeps them all."""
    on_today = {a.subject for a in m.today_items() if a.subject}
    due = next(x for x in LISTS if x.id == "due")
    return [t for t in list_tasks(m, due, today, me)
            if t.id not in on_today and not waiting_for_reminder(m, t, today, d.date if (d := due_of(t, today)) else None) and (not mine_only or me in t.leads or me in t.assignees)]


# ---- agendas ----
def current_target(m: Model, wanted: str | None) -> str | None:
    """The agenda the Agendas view shows: the one picked, else the first open meeting."""
    targets = m.agenda_targets()
    return wanted if wanted in targets else targets[0] if targets else None


def agenda_groups(m: Model, target: str) -> list[tuple[str, list[AgendaItem]]]:
    """A target's open items, grouped under the project their subject belongs to (``Model.home_of``: a project's own
    item under its own name; release 5.220), then those in no project, then the notes with no task."""
    groups: dict[str, list[AgendaItem]] = {}
    for a in m.open_items_for(target):
        home = m.home_of(a.subject) if a.subject else None
        name = m.task(home).title if home else NOT_IN_A_PROJECT if a.subject else "Other topics"
        groups.setdefault(name, []).append(a)
    for last in (NOT_IN_A_PROJECT, "Other topics"):
        rest = groups.pop(last, None)
        if rest:
            groups[last] = rest
    return list(groups.items())


def closed_items(m: Model, target: str) -> list[AgendaItem]:
    """A target's closed items, most recently closed first."""
    return sorted((a for a in m.agenda if a.target == target and a.closed), key=lambda a: a.closed or "", reverse=True)


def agenda_markdown(m: Model, target: str, today: date) -> str:
    """A target's agenda as Markdown, for Copy as Markdown."""
    when = m.meeting_when(target, today)
    lines = [f"## {m.target_name(target)}{', ' + when if when and when != 'no date set' else ''}", ""]
    for name, items in agenda_groups(m, target):
        lines.append(f"### {name}")
        for a in items:
            lines.append(f"- {item_words(m, a)}")
        lines.append("")
    return "\n".join(lines)


# ---- Coming up, in the Agendas view (release 5.232, the design workspace's docs/mods/calendar-agendas-plan.md, decision
# 999) ----
#: "Agenda for"'s entry after Today: never a task's or a person's ID.
COMING = "coming"


@dataclass(frozen=True)
class ComingEvent:
    """An event in Coming up: its row as the agenda box's list has it (``meetings.event_rows``: its day, time, linked words
    and live target); its target's open items, under the first event linked to that target; and for a later one linked
    to the same, where those items are shown ("Same agenda as Thu 8 Oct")."""

    row: PickRow
    items: tuple[AgendaItem, ...] = ()
    same_as: str = ""


def same_agenda_words(first: PickRow, later: PickRow, today: date) -> str:
    """A later event's words for an agenda shown under an earlier one: "Same agenda as today's", "as tomorrow's", "as Thu 8
    Oct"; on the same day "Same agenda as the one at 10:00", "as the all-day one", or "as the one until 11:00" for one
    that began the day before."""
    if first.day == later.day:
        if first.time == "All day":
            return "Same agenda as the all-day one"
        return f"Same agenda as the one {first.time}" if first.time.startswith("until ") else f"Same agenda as the one at {first.time}"
    n = (first.day - today).days
    return "Same agenda as " + ("today's" if n == 0 else "tomorrow's" if n == 1 else long_date(first.day, today))


def coming_up(m: Model, rows: Sequence[PickRow], today: date) -> list[tuple[str, list[ComingEvent]]]:
    """Coming up's groups (decision 999): ``rows`` (``meetings.event_rows``: today and the next 6 days, by day under heads,
    today's ended and private ones left out) as (day head, events). A linked event has its target's open items under it,
    the first time that target comes; a later event linked to the same, a recurring meeting's next times, says where
    they are instead. An event not linked has none."""
    groups: list[tuple[str, list[ComingEvent]]] = []
    shown: dict[str, PickRow] = {}
    for r in rows:
        if r.appointment is None:
            groups.append((r.head, []))
            continue
        if not groups:  # rows always start with a head; a list without one still has a group
            groups.append(("", []))
        if not r.target:
            groups[-1][1].append(ComingEvent(r))
        elif r.target in shown:
            groups[-1][1].append(ComingEvent(r, same_as=same_agenda_words(shown[r.target], r, today)))
        else:
            shown[r.target] = r
            groups[-1][1].append(ComingEvent(r, tuple(m.open_items_for(r.target))))
    return [(head, events) for head, events in groups if events]


def item_words(m: Model, a: AgendaItem) -> str:
    """An agenda item in Markdown's words, as Copy as Markdown has them: its task's title and its note, or the note alone."""
    return m.task(a.subject).title + (": " + a.note if a.note else "") if a.subject else a.note


def coming_markdown(m: Model, groups: Sequence[tuple[str, Sequence[ComingEvent]]]) -> str:
    """Coming up as Markdown, for its Copy as Markdown (decision 999): each day, its events with what they're linked to, and
    under each its agenda's open items."""
    lines = ["## Coming up", ""]
    for head, events in groups:
        lines.append(f"### {head}")
        for e in events:
            a = e.row.appointment
            words = e.same_as or e.row.linked
            lines.append(f"- {e.row.time} {a.title if a else ''}" + (f" ({words})" if words else ""))
            lines += [f"  - {item_words(m, x)}" for x in e.items]
        lines.append("")
    return "\n".join(lines)


def meetings_for_menu(m: Model, exclude: str | None, today: date) -> list[Task]:
    """Add to agenda's list: the open meetings still to come, those with open items first. A meeting already held isn't
    listed (release 5.238, decision 1051: ``Model.meetings_to_come``): the menu has no box to type its name in, so An
    agenda… finds it, in the capture window's agenda box."""
    meetings = [t for t in m.meetings_to_come(today) if t.id != exclude]
    return sorted(meetings, key=lambda t: not m.open_items_for(t.id))


# ---- capacity ----
@dataclass(frozen=True)
class CapacityCell:
    hours: float
    use: float | None  # hours as a share of the person's hours a week; None when those aren't set
    cls: str  # u0 (none), u1 (under 80%), u2 (80 to 100%), u3 (over 100%)
    tasks: tuple[tuple[str, float], ...]  # (task, hours), most first


@dataclass(frozen=True)
class CapacityRow:
    person: str
    name: str
    hours_a_week: float | None
    cells: tuple[CapacityCell, ...]


def capacity_weeks(today: date, offset: int = 0) -> list[date]:
    """The Mondays the capacity view shows: nine weeks from this one, moved by ``offset`` pages of nine."""
    first = monday_of(today) + timedelta(weeks=CAPACITY_WEEKS * offset)
    return [first + timedelta(weeks=i) for i in range(CAPACITY_WEEKS)]


def capacity_grid(conn: sqlite3.Connection, m: Model, weeks: list[date]) -> list[CapacityRow]:
    """Scheduled hours per active person and week, from work_calendar."""
    cells = capacity.week_cells(conn, weeks)
    rows = []
    for p in m.active_people():
        out = []
        for w in weeks:
            by_task = dict(cells.get(p.id, {}).get(w, {}))
            hours = sum(by_task.values())
            use = hours / p.hours if p.hours else None
            cls = "u0" if not hours else "u1" if use is None else "u3" if use > 1 else "u2" if use >= 0.8 else "u1"
            out.append(CapacityCell(hours, use, cls, tuple(sorted(by_task.items(), key=lambda kv: -kv[1]))))
        rows.append(CapacityRow(p.id, p.name, p.hours, tuple(out)))
    return rows


def open_count(m: Model, test: Callable[[Task], bool]) -> int:
    return sum(1 for t in m.tasks.values() if is_work(t) and test(t))


def label_tasks(m: Model, name: str) -> list[tuple[str, bool]]:
    """The tasks with a label, as (task, inherited). Discarded tasks are left out."""
    out = []
    for t in m.tasks.values():
        if t.discarded:
            continue
        found = next((inh for n, inh in m.labels_of(t.id) if n == name), None)
        if found is not None:
            out.append((t.id, found))
    return out
