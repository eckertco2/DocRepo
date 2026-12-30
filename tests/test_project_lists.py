"""Projects seen and found, without Qt (release 5.221, the design workspace's docs/mods/project-plan.md, decisions 976, 977
and 988 to 992): the project's mark in the kind slot, the Timeline's rows from the outermost projects with Not in a project
last, the tree's order, Projects only, Choose projects' boxes and hints, and the projects first before anything's typed.
The sample is made up; its projects are the five top-level tasks of work and Holiday coverage schedule."""
from __future__ import annotations

import sqlite3
from datetime import datetime

from docrepo import items, kinds, project_lists, task_tile, tasks, timeline
from docrepo.config import Settings
from docrepo.model import Model
from docrepo.parse import ParsePerson
from docrepo.sample import SAMPLE_AS_OF
from docrepo.views import TreeFilter, task_tree, walk

SETTINGS = Settings(me="P001")
TODAY = SAMPLE_AS_OF.date()
AT = datetime(2026, 10, 8, 9, 0)
START = timeline.default_start(TODAY)
REACTOR, WALKTHROUGH, COST, EXTRUDER, GEARBOX, SAFETY = "T000001", "T000002", "T000003", "T000004", "T000005", "T000006"
INSTALLATION, VENDOR, MEETING, RIGGING, HOLIDAY = "T000008", "T000009", "T000010", "T000012", "T000016"
NONE = timeline.NOT_IN_PROJECT


def mark(conn: sqlite3.Connection, task_id: str, on: bool = True) -> Model:
    tasks.set_project(conn, task_id, on, at=AT, via="test")
    return Model(conn)


def rows(tl: timeline.Timeline) -> list[str]:
    return ["  " * r.depth + r.task + (" ctx" if r.ctx else "") for r in tl.rows]


# ---- the mark (decision 977) ----
def test_a_projects_layers_stand_in_the_circles_place(sample_conn):
    """Release 5.340 (decision 1660, amending 977): in place of its state's circle, whose tooltip says both."""
    m = Model(sample_conn)
    reactor = task_tile.tile(m, REACTOR, TODAY)
    assert task_tile.kind_mark(reactor) is None and task_tile.tint_of(reactor) == task_tile.PROJECT
    assert task_tile.state_words(reactor) == "Project: 4 subtasks, 3 open\nIn progress. Click to change the state."
    assert task_tile.kind_mark(task_tile.tile(m, INSTALLATION, TODAY))[0] == "kind-parent"  # a parent that isn't one
    holiday = task_tile.tile(m, HOLIDAY, TODAY)  # a project with nothing under it
    assert task_tile.state_words(holiday).startswith("Project: no subtasks yet\n")
    assert task_tile.tint_of(task_tile.tile(m, RIGGING, TODAY)) == task_tile.tint_of(task_tile.tile(m, INSTALLATION, TODAY)) == ""
    assert task_tile.kind_mark(task_tile.tile(m, RIGGING, TODAY)) is None  # a single task: no mark


def test_a_routine_task_keeping_a_mark_unseen_shows_its_loop(sample_conn):
    """Decision 994: a mark a routine task keeps (set before it became one) isn't a project's, so its loop shows."""
    sample_conn.execute("UPDATE tasks SET project = 1 WHERE id = ?", (SAFETY,))
    m = Model(sample_conn)
    assert not m.is_project(SAFETY)
    assert task_tile.kind_mark(task_tile.tile(m, SAFETY, TODAY))[0] == "kind-routine"


def test_the_symbol_is_the_owners_pick():
    """Decision 996: two stacked layers, in currentColor, so one file serves both themes."""
    from pathlib import Path

    svg = (Path(task_tile.__file__).parent / "ui" / "icons" / "kind-project.svg").read_text(encoding="utf-8")
    assert svg.startswith('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20"') and "currentColor" in svg
    assert 'd="M10 3.2l7 3.9-7 3.9-7-3.9z"' in svg and 'd="M3 11.2l7 3.9 7-3.9"' in svg


# ---- the Timeline's rows (decision 976) ----
def test_the_timeline_starts_from_the_projects_then_not_in_a_project(sample_conn):
    m = mark(sample_conn, INSTALLATION)  # a project inside Reactor impeller upgrade
    tl = timeline.build(m, TODAY, START, 9)
    assert rows(tl) == [REACTOR, WALKTHROUGH, NONE + " ctx"]  # the routine tasks aren't in a project
    none = tl.rows[-1]
    assert (none.kids, none.open, none.depth, none.key) == (2, False, 0, None)
    opened = timeline.build(m, TODAY, START, 9, open_ids={REACTOR, NONE})
    # The inner project is a row in its fold, as any subtask, and not again at the top; Not in a project's tasks as before.
    assert rows(opened) == [REACTOR, "  " + INSTALLATION, "  " + VENDOR, "  T000011", WALKTHROUGH, NONE + " ctx", "  " + SAFETY, "  " + MEETING]
    by_id = {r.task: r for r in opened.rows}
    assert [by_id[x].colour for x in (REACTOR, INSTALLATION, WALKTHROUGH, SAFETY, MEETING)] == [0, 0, 1, 5, 6]  # by top-level task
    assert by_id[NONE].span is None  # a routine task's own dates make no span, as under any parent


def test_a_project_under_a_task_that_isnt_one_is_a_row_of_its_own(sample_conn):
    """Its top-level task, not a project, is in Not in a project, whose fold stops at the project below."""
    mark(sample_conn, INSTALLATION)
    m = mark(sample_conn, REACTOR, False)
    tl = timeline.build(m, TODAY, START, 9, open_ids={NONE, REACTOR, INSTALLATION})
    assert rows(tl) == [INSTALLATION, "  " + RIGGING, "  T000019", WALKTHROUGH, NONE + " ctx",
                        "  " + REACTOR, "    " + VENDOR, "    T000011", "  " + SAFETY, "  " + MEETING]
    reactor = next(r for r in tl.rows if r.task == REACTOR)
    assert reactor.kids == 2  # its fold leaves Installation out, with what's under it


def test_not_in_a_project_goes_by_the_first_chain_as_the_rows_do(sample_conn):
    """The review of 5.221: a task under a plain top-level task first and under a project second has a project, yet
    ``build`` places it through Not in a project, by its first chain; ``in_no_project`` says so, for the Capacity card's
    link and its spotlight."""
    mark(sample_conn, HOLIDAY, False)
    tasks.set_parents(sample_conn, "T000019", [HOLIDAY, INSTALLATION], at=AT, via="test")
    m = Model(sample_conn)
    assert m.home_of("T000019") == REACTOR and timeline.in_no_project(m, "T000019")
    shown = rows(timeline.build(m, TODAY, START, 9, open_ids={NONE, HOLIDAY}))
    assert shown[shown.index("  " + HOLIDAY + " ctx") + 1] == "    T000019"  # its row, under its first parent
    assert timeline.in_no_project(m, SAFETY) and timeline.in_no_project(m, HOLIDAY)
    assert not timeline.in_no_project(m, RIGGING) and not timeline.in_no_project(m, REACTOR)  # a project is no task of it
    tasks.set_parents(sample_conn, "T000019", [INSTALLATION, HOLIDAY], at=AT, via="test")  # the project's chain first
    assert not timeline.in_no_project(Model(sample_conn), "T000019")


def test_focus_shows_its_task_as_before(sample_conn):
    m = Model(sample_conn)
    assert rows(timeline.build(m, TODAY, START, 9, focus=INSTALLATION, open_ids={INSTALLATION})) == [INSTALLATION, "  " + RIGGING, "  T000019"]
    assert dict(timeline.BARS)["project"] == "Top-level task"  # what colours them (decision 993)


# ---- the tree's order, projects first (decision 992) ----
def test_projects_first_in_the_trees_order_then_the_other_top_level_tasks(sample_conn):
    m = mark(sample_conn, INSTALLATION)
    order = project_lists.tree_order(m)
    assert order[:3] == [REACTOR, "T000007", INSTALLATION] and len(order) == len(set(order))
    projects, tops = project_lists.projects_then_tops(m)
    assert projects == [REACTOR, INSTALLATION, WALKTHROUGH, COST, EXTRUDER, GEARBOX, HOLIDAY]
    assert tops == [SAFETY, MEETING]


def test_hash_alone_lists_the_open_projects_then_the_other_top_level_tasks(sample_conn):
    m = mark(sample_conn, INSTALLATION)
    people = [ParsePerson(p.id, p.name, tuple(p.aliases), p.status, p.id == "P001") for p in m.people.values()]
    listed = [o.ref for o in items.options(items.Typing("#", "", 0), items.names_of(m, people))]
    # A closed project isn't listed, as a closed top-level task wasn't; parked ones are, as # finds parked tasks.
    assert listed == [REACTOR, INSTALLATION, WALKTHROUGH, COST, EXTRUDER, HOLIDAY, SAFETY, MEETING]


# ---- Projects only (decision 990) ----
def test_projects_only_nests_an_inner_project_under_its_outer_one(sample_conn):
    m = mark(sample_conn, INSTALLATION)
    nodes = project_lists.projects_only(m, task_tree(m, TreeFilter(parked=True, closed=True)))
    assert [(n.id, n.depth) for n in walk(nodes)] == [(REACTOR, 0), (INSTALLATION, 1), (WALKTHROUGH, 0), (COST, 0), (EXTRUDER, 0),
                                                     (GEARBOX, 0), (HOLIDAY, 0)]
    assert project_lists.count(nodes) == 7
    # The filters hold: closed and parked projects go with Show closed and Show parked off.
    plain = project_lists.projects_only(m, task_tree(m, TreeFilter()))
    assert [n.id for n in walk(plain)] == [REACTOR, INSTALLATION, WALKTHROUGH, HOLIDAY]


def test_projects_only_with_the_outer_one_not_shown_puts_the_inner_one_at_the_top(sample_conn):
    mark(sample_conn, INSTALLATION)
    m = mark(sample_conn, REACTOR, False)
    nodes = project_lists.projects_only(m, task_tree(m, TreeFilter()))
    assert [(n.id, n.depth) for n in walk(nodes)] == [(INSTALLATION, 0), (WALKTHROUGH, 0), (HOLIDAY, 0)]


# ---- Choose projects and its hints (decisions 988 and 989) ----
def test_a_box_on_each_project_and_each_task_that_could_be_one(sample_conn):
    m = Model(sample_conn)
    boxed = {t.id for t in m.tasks.values() if project_lists.can_choose(m, t)}
    assert {REACTOR, WALKTHROUGH, HOLIDAY, INSTALLATION} <= boxed  # projects, with or without subtasks, and a parent
    assert RIGGING not in boxed  # a single task
    assert SAFETY not in boxed and MEETING not in boxed  # routine tasks can't be projects
    assert all(kinds.can_be_project(m.task(x)) for x in boxed)


def test_the_hints_signs_on_a_made_up_task(sample_conn):
    """Two or more tasks in its work and one sign; each sign alone; none without."""
    m = mark(sample_conn, REACTOR, False)
    t = m.task(REACTOR)
    work = m.work_of(REACTOR)
    assert len(work) - 1 >= project_lists.MIN_WORK

    def signs(emails=None, files=None, updates=None):
        return project_lists._Signs(emails or {}, {x: set() for x in work} | (files or {}), updates or {})

    assert project_lists.hint(m, t, signs()) is None  # no sign
    by_mail = project_lists.hint(m, t, signs(emails={VENDOR: 2}))
    assert by_mail.reasons == ("2 emails",) and by_mail.tip.startswith(f"Looks like a project: {len(work) - 1} tasks in its work; 2 emails.")
    assert project_lists.hint(m, t, signs(files={REACTOR: {"D1"}, VENDOR: {"D2", "D3"}})).reasons == ("3 files",)
    assert project_lists.hint(m, t, signs(files={REACTOR: {"D1", "D2"}})) is None  # two files aren't a sign
    spread = signs(updates={REACTOR: ("2026-09-01", "2026-09-02"), VENDOR: ("2026-09-20", "2026-10-06")})
    assert project_lists.hint(m, t, spread).reasons == ("updates over 5 weeks",)
    assert project_lists.hint(m, t, signs(updates={REACTOR: ("2026-10-01", "2026-10-06")})) is None  # under 21 days
    assert project_lists.hint(m, m.task(INSTALLATION), signs(emails={RIGGING: 1})).reasons == ("an email",)
    # One task in its work is too few, whatever the signs.
    parent = tasks.create_task(sample_conn, SETTINGS, title="Pump seal trial", at=AT, created_by="test")
    child = tasks.create_task(sample_conn, SETTINGS, title="Order the trial seal", at=AT, created_by="test", parents=(parent,))
    m = Model(sample_conn)
    assert project_lists.hint(m, m.task(parent), project_lists._Signs({child: 3}, {parent: set(), child: set()}, {})) is None


def test_hints_read_the_updates_over_its_work_and_never_a_project(sample_conn):
    m = mark(sample_conn, REACTOR, False)
    assert project_lists.hints(m) == {}  # the sample's updates on it span under three weeks
    tasks.record(sample_conn, VENDOR, datetime(2026, 9, 1, 9, 0), "test", [tasks.Change("Current status", None, "Drawings asked for")])
    m = Model(sample_conn)
    found = project_lists.hints(m)
    assert set(found) == {REACTOR} and found[REACTOR].reasons == ("updates over 5 weeks",)
    m = mark(sample_conn, REACTOR)
    assert REACTOR not in project_lists.hints(m)  # a project has its box ticked, and no hint


def test_the_hints_never_tick_anything(sample_conn):
    tasks.record(sample_conn, VENDOR, datetime(2026, 9, 1, 9, 0), "test", [tasks.Change("Current status", None, "Drawings asked for")])
    m = mark(sample_conn, REACTOR, False)
    before = set(m.project_ids())
    project_lists.hints(m)
    assert set(Model(sample_conn).project_ids()) == before

