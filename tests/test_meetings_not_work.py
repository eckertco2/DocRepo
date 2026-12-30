"""Meetings stop counting as open work (release 5.336, the design workspace's docs/mods/work-and-places-plan.md, decisions
1648 to 1651), without Qt: which entries are lines of work, and each place that asks, with a meeting held, one to come, an
occurrence, a regular meeting and a task under a meeting. The menus are in ``test_project_close_ui.py``. Made-up data."""
from __future__ import annotations

import sqlite3
from datetime import date, datetime

import pytest

from docrepo import ask_update, collection_edits, edits, kinds, project_edits, project_lists, review, task_tile, tasks, views
from docrepo.config import Settings
from docrepo.model import Model
from docrepo.pages import Pages

SETTINGS = Settings(me="P001")
TODAY = date(2026, 10, 8)
AT = datetime(2026, 10, 8, 9, 0)


def new(conn: sqlite3.Connection, title: str, *parents: str, **fields) -> str:
    return tasks.create_task(conn, SETTINGS, title=title, at=AT, created_by="test", parents=parents, **fields)


def held(conn, *parents: str, **fields) -> str:
    return new(conn, "Vendor call 1 Oct", *parents, meeting=True, state="In progress", due="2026-10-01", **fields)


def coming(conn, *parents: str) -> str:
    return new(conn, "Design review 20 Oct", *parents, meeting=True, state="In progress", due="2026-10-20")


def regular(conn, *parents: str) -> str:
    return new(conn, "Trial team meeting", *parents, meeting=True, state="In progress", start="2026-10-05", recurrence="Weekly")


def occurrence(conn, series: str) -> str:
    return new(conn, "Trial team meeting 5 Oct", series, meeting=True, state="In progress", start="2026-10-05")


@pytest.fixture
def conn(sample_conn):
    return sample_conn


@pytest.fixture
def trial(conn) -> str:
    return new(conn, "Line 2 coating trial", state="In progress", project=True)


def tip(conn, task_id: str) -> str:
    m = Model(conn)
    return task_tile.tile(m, task_id, TODAY, task_tile.marks(m, TODAY)).kind_tip


def lacks(conn, task_id: str) -> bool:
    return task_id in [t.id for t in review.no_next_step(Model(conn), TODAY)]


# ---- the question (decision 1648) ----
def test_what_is_a_line(conn, trial):
    series = regular(conn, trial)
    ids = {"held": held(conn, trial), "coming": coming(conn, trial), "occurrence": occurrence(conn, series), "regular": series,
           "task": new(conn, "Order gaskets", trial), "routine": new(conn, "Grease the bearings", recurrence="Monthly"),
           "collection": new(conn, "Job aids", collection=True), "project": trial}
    m = Model(conn)
    assert {k for k, x in ids.items() if not kinds.is_line(m, m.task(x))} == {"held", "coming", "occurrence"}
    assert all(kinds.is_work(m.task(ids[k])) for k in ("held", "coming", "occurrence"))  # agendas still see them open
    assert {ids["held"], ids["coming"], ids["occurrence"], series} <= {t.id for t in m.open_meetings()}


def test_a_meeting_made_a_collection_is_a_line(conn):
    x = held(conn, collection=True)
    m = Model(conn)
    assert kinds.is_line(m, m.task(x))


# ---- the parent kind and the tile's words (decision 1649) ----
@pytest.mark.parametrize("make", [held, coming])
def test_a_task_with_only_a_meeting_under_it_is_single(conn, trial, make):
    plain = new(conn, "Rig the pump")
    make(conn, plain)
    make(conn, trial)
    m = Model(conn)
    assert kinds.kind_of(m, m.task(plain)) == kinds.kind_of(m, m.task(trial)) == kinds.SINGLE
    assert tip(conn, plain) == "" and tip(conn, trial) == "Project: no subtasks yet"
    assert "| Kind | Single task |" in Pages(m, TODAY, AT).task_page(m.task(plain))
    assert not project_lists.can_choose(m, m.task(plain)) and project_lists.can_choose(m, m.task(trial))


def test_a_regular_meeting_under_a_task_makes_it_a_parent(conn, trial):
    occurrence(conn, regular(conn, trial))
    assert tip(conn, trial) == "Project: 1 subtask, 1 open"


def test_meetings_are_not_among_the_subtasks_counted(conn, trial):
    held(conn, trial)
    coming(conn, trial)
    new(conn, "Order gaskets", trial)
    new(conn, "Book the line", trial, state="Closed")
    assert tip(conn, trial) == "Project: 2 subtasks, 1 open"


def test_a_task_under_a_meeting_counts_in_the_meetings_place(conn, trial):
    call = held(conn, trial)
    new(conn, "Send the drawings", call)
    m = Model(conn)
    assert tip(conn, trial) == "Project: 1 subtask, 1 open"
    plain = new(conn, "Rig the pump")
    second = new(conn, "Find a crane", held(conn, plain), coming(conn, plain))  # under both meetings: counted once
    m = Model(conn)
    assert kinds.kind_of(m, m.task(plain)) == kinds.PARENT and tip(conn, plain) == "Parent task: 1 subtask, 1 open"
    assert project_lists.can_choose(m, m.task(plain))
    tasks.set_discarded(conn, SETTINGS, second, "Made by mistake", at=AT, via="test")
    m = Model(conn)
    assert kinds.kind_of(m, m.task(plain)) == kinds.SINGLE


def test_a_meeting_with_follow_ups_is_a_parent_itself(conn, trial):
    call = held(conn, trial)
    new(conn, "Send the drawings", call)
    assert tip(conn, call) == "Parent task: 1 subtask, 1 open"


# ---- the Tasks count (decision 1649) ----
def test_the_tasks_count_leaves_meetings_out(conn, trial):
    def count() -> int:
        return views.view_counts(Model(conn), TODAY, "P001")["tasks"]

    was = count()
    call = held(conn, trial)
    coming(conn, trial)
    assert count() == was
    new(conn, "Send the drawings", call)
    series = regular(conn, trial)
    occurrence(conn, series)
    assert count() == was + 2 == views.open_tasks(Model(conn))


# ---- No next step (decision 1650) ----
def test_no_meeting_is_a_next_step(conn, trial):
    assert lacks(conn, trial)
    call = held(conn, trial)
    coming(conn, trial)
    series = regular(conn, trial)
    occ = occurrence(conn, series)
    assert lacks(conn, trial)
    for under in (call, series, occ):
        step = new(conn, "Send the drawings", under)
        assert not lacks(conn, trial), under
        tasks.update_task(conn, SETTINGS, step, at=AT, via="test", state="Closed")
        assert lacks(conn, trial)


def test_a_task_under_a_closed_meeting_is_a_next_step(conn, trial):
    call = held(conn, trial)
    new(conn, "Send the drawings", call)
    tasks.update_task(conn, SETTINGS, call, at=AT, via="test", state="Closed")
    assert not lacks(conn, trial)


# ---- closing a project (decisions 1649 and 1651) ----
def test_closing_a_project_leaves_its_meetings(sample_root):
    conn, root, fs = sample_root
    trial = new(conn, "Line 2 coating trial", state="In progress", project=True)
    call, review_, series = held(conn, trial), coming(conn, trial), regular(conn, trial)
    occ, step = occurrence(conn, series), new(conn, "Send the drawings", call)
    m = Model(conn)
    under = project_edits.open_under(m, trial)
    assert sorted(under) == sorted([series, step]) and project_edits.close_count(m, trial) == 2
    assert project_edits.branch_line(len(under)) == "Closed, with its 2 open subtasks"
    edits.set_states(conn, root, fs, SETTINGS, {trial: "Closed", **{x: "Closed" for x in under}}, AT)
    m = Model(conn)
    assert {x: m.task(x).state for x in (series, step, call, review_, occ)} == {
        series: "Closed", step: "Closed", call: "In progress", review_: "In progress", occ: "In progress"}


def test_a_project_with_only_meetings_closes_without_asking(conn, trial):
    held(conn, trial)
    coming(conn, trial)
    m = Model(conn)
    assert project_edits.close_count(m, trial) == 0 and project_edits.open_under(m, trial) == []


def test_archiving_a_collection_with_everything_still_takes_its_meetings(sample_root):
    conn, root, fs = sample_root
    c = new(conn, "Vendor visits", collection=True)
    call = held(conn, c)
    assert collection_edits.ARCHIVE_ALL == "Archive, with everything under it"
    assert project_edits.open_under(Model(conn), c) == [call]


# ---- Ask for an update (decision 1653) ----
def test_an_ask_never_names_a_meeting_as_open_but_names_a_task_under_one(conn, trial):
    call = held(conn, trial)
    coming(conn, trial)
    regular(conn, trial)
    m = Model(conn)
    assert "Still open under it" not in ask_update.question(m, m.task(trial), TODAY)
    new(conn, "Send the coating samples", call)
    m = Model(conn)
    assert ask_update.question(m, m.task(trial), TODAY).endswith("Still open under it: Send the coating samples.")
