"""A project's page, ``Tasks\\<ID>\\Project.md``, and every project's, ``Views\\Projects.md`` (release 5.254; the design
workspace's ``docs/mods/agent-map-plan.md``, decisions 1182 and 1184). No Qt.

An agent asked where a project stands reads one page rather than every task's Task.md: its fields, its purpose and
latest updates, what's waiting on whom, its work as a table, the projects inside it, the last 30 days' activity, its
decisions, its email conversations, its files in brief (``file_cards``, decision 1187), and its people. Each list is
newest first, and each has a limit with a line saying what's left out. The **work** is the tasks under the project, not
going into a project inside it (``Model.work_of``, decision 986); a project inside has its own page.

``Views\\Projects.md`` lists every project, open, parked and closed, with its latest update and last activity.

``page`` is printed for every task ``Model.is_project`` says is one, and written with its Task.md (``write``), with its
files' page (``file_cards.files_page``) and its meetings' page (``meeting_page.project_meetings``, decision 1188); a task
that's no longer a project has all three retired, rewritten as one line saying why (``agent_pack.retire``), never
deleted. Section 9, Meetings, is decision 1188's (``meetings_section``).
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Iterable
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING

from docrepo import agent_pack, decisions, email_conversations, file_cards, waits
from docrepo.dates import days_text, minutes, to_date
from docrepo.model import TYPE_NAMES, Model, Task
from docrepo.pages import TASK_FILE, _cell, _text, _value, _write, capture_dir, cut, head_lines, rel_link, task_dir
from docrepo.safe_fs import SafeFS
from docrepo.schedule import is_open, start_of
from docrepo.task_tile import listed

if TYPE_CHECKING:
    from docrepo.pages import Pages

#: A project's page, in its task's folder.
PROJECT_FILE = "Project.md"
#: Every project's page.
PROJECTS_PAGE = ("Views", "Projects.md")
#: The status log's field of a task's latest update, and of its state.
UPDATE_FIELD = "Current status"
STATE_FIELD = "State"
#: How far back Recent activity, and The work's closed tasks, go.
RECENT_DAYS = 30
#: The most rows or lines each part of the page shows.
WORK_ROWS = 80
RECENT_ROWS = 40
DECISION_ROWS = 20
EMAIL_ROWS = 15
NEWEST_FILES = 15
CLOSED_PROJECTS = 100
UPDATES = 3


# ---- what's asked of the Model ----
def path_below(m: Model, project: str, task_id: str) -> list[str]:
    """The tasks between a project and a task in its work, on the task's first way up through the project that meets no
    other project: [] for one directly under it (as ``detail.Pages.path_below``, which ``pages`` can't import)."""
    ids = m.project_ids()
    found: list[str] | None = None
    for chain in m.chains_of(task_id):
        if project in chain:
            between = chain[chain.index(project) + 1:-1]
            if not any(x in ids for x in between):
                return between
            found = between if found is None else found
    return found or []


def newest_entry(m: Model, task_id: str) -> str:
    """A task's newest entry, as stored: the newest of its status log (``status_log_of``) and its raw text log (its
    captures and its documents' versions, ``raw_log_of``); "" when it has none."""
    stamps = [e.at for e in m.status_log_of(task_id)]
    stamps += [c.saved for c in m.notes_of(task_id)]
    stamps += [v.at for v in m.versions_of(task_id)]
    return max(stamps, default="")


def last_activity(m: Model, ids: Iterable[str], cache: dict[str, str] | None = None) -> str:
    """The day of the newest entry across these tasks (``YYYY-MM-DD``), or "None". ``cache`` keeps each task's."""
    best = ""
    for x in ids:
        if cache is None:
            best = max(best, newest_entry(m, x))
            continue
        if x not in cache:
            cache[x] = newest_entry(m, x)
        best = max(best, cache[x])
    return best[:10] or "None"


def updates(m: Model, t: Task) -> list[tuple[str, str]]:
    """A task's updates, newest first, each its day and its words on one line: its status log's latest updates; or, with
    none logged, the one it was made with, dated the day it was made."""
    logged = sorted((e for e in m.status_log_of(t.id) if e.field == UPDATE_FIELD and (e.to_value or "").strip()),
                    key=lambda e: e.at, reverse=True)
    if logged:
        return [(e.at[:10], " ".join((e.to_value or "").split())) for e in logged]
    return [(t.created[:10], " ".join(t.current_status.split()))] if t.current_status.strip() else []


def state_words(t: Task) -> str:
    """A task's state as Task.md says it: "Closed (2026-10-01)"; a collection's "Collection"."""
    return "Collection" if t.collection else t.state + (f" ({t.closed})" if t.closed else "")


def _closed_day(t: Task) -> str:
    return (t.closed or "")[:10]


def _recent(pages: Pages, stamp: str) -> bool:
    return stamp[:10] >= (pages.today - timedelta(days=RECENT_DAYS)).isoformat()


# ---- Project.md ----
def _project_link(here: list[str], m: Model, task_id: str) -> str:
    return f"[{_text(m.task(task_id).title)}]({rel_link(here, [*task_dir(task_id), PROJECT_FILE])})"


def _names(m: Model, people: list[str]) -> str:
    return ", ".join(m.person_name(p) for p in people)


def _fields(pages: Pages, t: Task, here: list[str], work: list[str], ids: list[str]) -> list[str]:
    """1: the Field and Value table."""
    m = pages.m
    rows = [("ID", t.id), ("Task page", f"[Task.md]({rel_link(here, [*here, TASK_FILE])}): its notes, history, captures and files"),
            ("State", state_words(t))]
    inside = m.projects_of(t.id)
    if inside:
        rows.append(("Inside", listed(_project_link(here, m, p) for p in inside)))
    tasks = [m.task(x) for x in work if not m.task(x).collection]
    n = len(tasks)
    counted = (f"{n:,} task{'s' if n != 1 else ''}: {sum(1 for x in tasks if is_open(x)):,} open, "
               f"{sum(1 for x in tasks if x.state == 'Parked'):,} parked, {sum(1 for x in tasks if x.state == 'Closed'):,} closed")
    rows += [
        ("Lead", _names(m, t.leads) or "None"),
        ("Start", start_of(t).isoformat()),
        ("Due", f"{t.due} ({days_text(to_date(t.due), pages.today)})" if t.due else "None"),
        ("Deadline", (f"{t.deadline}, {t.deadline_desc}" if t.deadline_desc else t.deadline) if t.deadline else "None"),
        ("Work", counted if n else "None yet"),
        ("Last activity", last_activity(m, ids, pages.last)),
    ]
    return ["| Field | Value |", "|---|---|", *[f"| {a} | {_cell(b)} |" for a, b in rows], ""]


def _latest(m: Model, t: Task) -> list[str]:
    """3: the last three updates."""
    found = updates(m, t)[:UPDATES]
    return ["## Latest update", "", *([f"- {day}: {words}" for day, words in found] or ["_No update yet._"]), ""]


def _waiting(pages: Pages, here: list[str], ids: list[str]) -> list[str]:
    """4: the open waits on the project and its work, newest first; nothing when there are none."""
    m = pages.m
    open_ = waits.open_waits(m)
    found = sorted((open_[x] for x in ids if x in open_), key=lambda w: (w.since, w.id), reverse=True)
    if not found:
        return []
    out = ["## Waiting", ""]
    for w in found:
        on = waits.who(m, w, full=True)
        if w.on_meeting:  # its name and its day, as the page stays as written (release 5.345, decision 1759)
            on += (f" “{cut(w.meeting, 80)}”" if w.meeting else "") + f" on {w.meeting_at},"
        parts = [pages._task_link(here, w.task), f"waiting on {on} since {w.since[:10]}"]
        if w.on_meeting:
            if w.remind:
                parts.append(f"reminder {w.remind}")
        elif w.follow_up:
            parts.append(f"follow up {str(w.follow_up)[:10]}")
        if w.line.strip():
            parts.append(cut(w.line, 160))
        out.append("- " + " · ".join(parts))
    return [*out, ""]


def _work(pages: Pages, t: Task, here: list[str], work: list[str]) -> list[str]:
    """5: the work as a table, in tree order: the open and parked tasks, then those closed in the last 30 days."""
    m = pages.m
    since = (pages.today - timedelta(days=RECENT_DAYS)).isoformat()
    live = [x for x in work if is_open(m.task(x)) or m.task(x).state == "Parked"]
    closed = [x for x in work if m.task(x).state == "Closed"]
    recent = [x for x in closed if _closed_day(m.task(x)) >= since]
    older = len(closed) - len(recent)
    shown = [*live, *recent]
    out = ["## The work", ""]
    if shown:
        out += ["| Task | State | Due | Lead | Last activity | Files |", "|---|---|---|---|---|---|"]
        for x in shown[:WORK_ROWS]:
            task = m.task(x)
            path = [m.task(p).title for p in path_below(m, t.id, x)]
            name = " › ".join([*path, pages._task_link(here, x)])
            due, lead = ("", "") if task.collection else (task.due or "", _names(m, task.leads))
            out.append(f"| {_cell(name)} | {_cell(state_words(task))} | {due} | {_cell(lead)} | "
                       f"{last_activity(m, [x], pages.last)} | {len(pages.files_of(x))} |")
        out.append("")
        if len(shown) > WORK_ROWS:
            out += [f"_And {len(shown) - WORK_ROWS:,} more; each task's page is in the tree of `Contents.md`._", ""]
    else:
        out += ["_None._", ""]
    if older:
        out += [f"_And {older:,} closed before {since}._", ""]
    return out


def _inside(pages: Pages, t: Task, here: list[str]) -> list[str]:
    """6: the projects inside it, in tree order, each with its state and latest update; nothing when there are none."""
    m = pages.m
    inner = m.inner_projects(t.id)
    if not inner:
        return []
    out = ["## Projects inside", ""]
    for x in inner:
        p = m.task(x)
        found = updates(m, p)
        latest = f"latest update {found[0][0]}: {cut(found[0][1], 160)}" if found else "no update yet"
        out.append(f"- {_project_link(here, m, x)} · {state_words(p)} · {latest}")
    return [*out, ""]


def _activity(pages: Pages, here: list[str], ids: list[str]) -> list[str]:
    """7: the last 30 days' entries on the project and its work, newest first: status log entries, captures and
    documents' versions, each capture and version once."""
    from docrepo.tasks import shown_name  # here, not at the top: tasks imports pages

    m = pages.m
    found: list[tuple[str, str]] = []
    seen: set[str] = set()
    for x in ids:
        link = pages._task_link(here, x)
        for e in m.status_log_of(x):
            if _recent(pages, e.at):
                words = (f"{' '.join(_value(e.from_value).split())} → {' '.join(_value(e.to_value).split())}" if e.field == STATE_FIELD
                         else cut(_value(e.to_value), 200))
                found.append((e.at, f"- {minutes(e.at)} · {link} · {shown_name(e.field)}: {words}"))
        for c in m.notes_of(x):
            if c.id not in seen and _recent(pages, c.saved):
                seen.add(c.id)
                types = ", ".join(TYPE_NAMES[k] for k in c.types if k in TYPE_NAMES) or "None"
                found.append((c.saved, f"- {minutes(c.saved)} · {link} · {types}: "
                                       f"[{_text(c.title)}]({rel_link(here, [*capture_dir(c), 'capture.md'])})"))
        for v in m.versions_of(x):
            key = f"v{v.id}"
            if key not in seen and _recent(pages, v.at):
                seen.add(key)
                found.append((v.at, f"- {minutes(v.at)} · {link} · Document version · {m.documents[v.document].name} changed"))
    found.sort(key=lambda x: x[0], reverse=True)
    out = ["## Recent activity", ""]
    if not found:
        return [*out, f"_Nothing in the last {RECENT_DAYS} days._", ""]
    out += [line for _at, line in found[:RECENT_ROWS]]
    if len(found) > RECENT_ROWS:
        out += ["", f"_Showing the newest {RECENT_ROWS} of {len(found):,} in the last {RECENT_DAYS} days._"]
    return [*out, ""]


def _decisions(pages: Pages, here: list[str], ids: list[str]) -> list[str]:
    """8: the decisions on the project and its work, in Task.md's table, the newest 20, their words read only for those
    shown; nothing when there are none."""
    m = pages.m
    found = decisions.of_tasks(m, ids)
    if not found:
        return []
    shown = [decisions.worded(m, d, pages.content_of) if pages.content_of else d for d in found[:DECISION_ROWS]]
    out = ["## Decisions", "", *pages._decision_table(here, shown), ""]
    if len(found) > DECISION_ROWS:
        out += [f"_Showing the newest {DECISION_ROWS} of {len(found):,}; each task's page has its own._", ""]
    return out


def meetings_section(pages: Pages, t: Task, here: list[str], ids: list[str]) -> list[str]:
    """9 (decision 1188): Meetings: how many across the work and how many with a transcript, a link to ``Project
    meetings.md``, then the newest 10 of ``meeting_rows.rows(m, project, stop_at_projects=True)``, each as a meeting's line
    (``meeting_page.section``); nothing when there are none."""
    from docrepo import meeting_page  # meeting_page imports this module

    return meeting_page.section(pages, t, here)


def _emails(pages: Pages, here: list[str], ids: list[str]) -> list[str]:
    """10: the email conversations on the project and its work, by their newest email, newest first, the newest 15;
    nothing when there are none."""
    m = pages.m
    found = sorted(email_conversations.for_tasks(m, ids), key=lambda cv: cv.newest.at, reverse=True)
    if not found:
        return []
    in_work = set(ids)
    out = ["## Email conversations", ""]
    for cv in found[:EMAIL_ROWS]:
        n = len(cv.emails)
        parts = [cv.newest.at[:10], " ".join(cv.subject.split()), f"{n} email{'s' if n != 1 else ''}"]
        senders = [" ".join(s.split()) for s in cv.senders()]
        if senders:
            parts.append("from " + ", ".join(senders[:3]) + (f" and {len(senders) - 3} more" if len(senders) > 3 else ""))
        on = next((x for x in cv.tasks() if x in in_work), None)
        if on:
            parts.append(f"on {pages._task_link(here, on)}")
        newest = m.captures.get(cv.newest.capture)
        if newest is not None:
            parts.append(f"[the newest]({rel_link(here, [*capture_dir(newest), 'capture.md'])})")
        out.append("- " + " · ".join(parts))
    if len(found) > EMAIL_ROWS:
        out += ["", f"_Showing the newest {EMAIL_ROWS} of {len(found):,}._"]
    return [*out, ""]


def _files(pages: Pages, t: Task, here: list[str], ids: list[str]) -> list[str]:
    """11 (decision 1187): the files across the work counted by kind, with a link to ``Project files.md``; the key
    documents; and the newest 15."""
    m = pages.m
    found = file_cards.files_in(pages, ids)
    out = ["## Files", ""]
    if not found:
        return [*out, "_No files yet._", ""]
    n = len(found)
    listing = rel_link(here, [*here, file_cards.PROJECT_FILES])
    out += [f"{n:,} file{'s' if n != 1 else ''} across the work: {file_cards.kind_counts(pages, found)}. Every one is in "
            f"[{file_cards.PROJECT_FILES}]({listing}), newest first by month; each one's card says what it is and where it "
            "came from.", ""]
    task_of = {d.id: x for d, x in found}
    key: dict[str, str] = {}
    for x in ids:
        for d in m.pins.get(x, []):
            if d in m.documents:
                key.setdefault(d, task_of.get(d, x))
    if key:
        out += ["### Key documents", "", *[file_cards.line(pages, here, m.documents[d], x) for d, x in key.items()], ""]
    out += ["### Newest", "", *[file_cards.line(pages, here, d, x) for d, x in file_cards.newest_first(pages, found)[:NEWEST_FILES]], ""]
    return out


def _people(pages: Pages, t: Task, work: list[str]) -> list[str]:
    """12: each person who leads or is assigned the project or an open or parked task in its work, with how many of each,
    most first; nothing when there are none."""
    m = pages.m
    counted = [t, *(m.task(x) for x in work if not m.task(x).collection and (is_open(m.task(x)) or m.task(x).state == "Parked"))]
    leads: Counter[str] = Counter()
    assigned: Counter[str] = Counter()
    for task in counted:
        leads.update(dict.fromkeys(task.leads, 1))
        assigned.update(dict.fromkeys(task.assignees, 1))
    people = sorted(set(leads) | set(assigned), key=lambda p: (-(leads[p] + assigned[p]), m.person_name(p).lower(), p))
    if not people:
        return []
    out = ["## People", ""]
    for p in people:
        bits = [f"leads {leads[p]}" if leads[p] else "", f"assigned {assigned[p]}" if assigned[p] else ""]
        out.append(" · ".join([f"- {m.person_name(p)}", *(b for b in bits if b)]))
    return [*out, ""]


def page(pages: Pages, t: Task, keep: Collection[str] | None = None) -> str:
    """``Tasks\\<ID>\\Project.md`` (decision 1182): its sections in order, those with nothing to show left out (Waiting,
    Projects inside, Decisions, Meetings, Email conversations, People) or saying so. With ``keep`` (release 5.295, a
    handover folder's README, decision 1448) its work is only the tasks among those: a closed task left out of the folder
    is left out of the page."""
    m = pages.m
    here = task_dir(t.id)
    work = [x for x in m.work_of(t.id)[1:] if keep is None or x in keep]
    ids = [t.id, *work]
    out = [f"# {t.title}: project page", "", *head_lines(pages.generated, "Change the project in the browse tool.")]
    out += _fields(pages, t, here, work, ids)                               # 1. the head
    out += ["## Purpose", "", t.description or "_No description._", ""]     # 2
    out += _latest(m, t)                                                    # 3
    out += _waiting(pages, here, ids)                                       # 4
    out += _work(pages, t, here, work)                                      # 5
    out += _inside(pages, t, here)                                          # 6
    out += _activity(pages, here, ids)                                      # 7
    out += _decisions(pages, here, ids)                                     # 8
    out += meetings_section(pages, t, here, ids)                            # 9
    out += _emails(pages, here, ids)                                        # 10
    out += _files(pages, t, here, ids)                                      # 11
    out += _people(pages, t, work)                                          # 12
    return "\n".join(out)


# ---- Views\Projects.md ----
def projects_page(pages: Pages) -> str:
    """``Views\\Projects.md`` (decision 1184): every project, open, parked and closed, each a link to its project page.
    Open and parked ones by last activity, newest first; closed ones by the day they closed, newest first, the newest 100."""
    m = pages.m
    here = list(PROJECTS_PAGE[:-1])
    found = [m.task(x) for x in sorted(m.project_ids())]
    groups = {"Open": [p for p in found if is_open(p)], "Parked": [p for p in found if p.state == "Parked"],
              "Closed": [p for p in found if p.state == "Closed"]}
    last = {p.id: last_activity(m, m.work_of(p.id), pages.last) for p in found}
    n = len(found)
    out = ["# Projects", "", *head_lines(pages.generated, "Change the projects in the browse tool.")]
    if n:
        out += [f"{n:,} project{'s' if n != 1 else ''}: {len(groups['Open']):,} open, {len(groups['Parked']):,} parked, "
                f"{len(groups['Closed']):,} closed. Each name opens its project page.", ""]
    else:
        out += ["No projects yet: a task marked as a project in the browse tool has a page of its own.", ""]
    for name, rows in groups.items():
        if not rows:
            continue
        if name == "Closed":
            rows = sorted(rows, key=lambda p: (_closed_day(p), p.id), reverse=True)
        else:
            rows = sorted(rows, key=lambda p: (last[p.id] if last[p.id] != "None" else "", p.id), reverse=True)
        shown = rows[:CLOSED_PROJECTS] if name == "Closed" else rows
        out += [f"## {name}", "", "| Project | ID | Inside | State | Due | Open tasks | Latest update | Last activity |",
                "|---|---|---|---|---|---|---|---|"]
        for p in shown:
            inside = listed(m.task(x).title for x in m.projects_of(p.id))
            open_tasks = sum(1 for x in m.work_of(p.id)[1:] if is_open(m.task(x)) and not m.task(x).collection)
            latest = updates(m, p)
            out.append(f"| {_cell(_project_link(here, m, p.id))} | {p.id} | {_cell(inside)} | {_cell(state_words(p))} | {p.due or ''} | "
                       f"{open_tasks:,} | {latest[0][0] if latest else 'None'} | {last[p.id]} |")
        out.append("")
        if len(rows) > len(shown):
            out += [f"_And {len(rows) - len(shown):,} more closed before {_closed_day(shown[-1])}._", ""]
    return "\n".join(out)


# ---- writing ----
def write(pages: Pages, data_root: Path, fs: SafeFS, t: Task) -> int:
    """Write a project's page, its files' page and its meetings' page; or, for a task that's no longer a project
    (unmarked, discarded, or made a meeting, a routine or a collection), retire all three when they're there, never deleting
    them. Returns how many files were written."""
    from docrepo import meeting_page  # meeting_page imports this module

    folder = data_root.joinpath(*task_dir(t.id))
    if pages.m.is_project(t.id):
        return (_write(fs, folder / PROJECT_FILE, page(pages, t))
                + _write(fs, folder / file_cards.PROJECT_FILES, file_cards.files_page(pages, t))
                + _write(fs, folder / meeting_page.PROJECT_MEETINGS, meeting_page.project_meetings(pages, t)))
    why = f"{t.id} is no longer a project"
    return sum(agent_pack.retire(fs, folder / name, why, pages.generated_at)
               for name in (PROJECT_FILE, file_cards.PROJECT_FILES, meeting_page.PROJECT_MEETINGS))
