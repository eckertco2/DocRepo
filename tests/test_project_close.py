"""The question before closing a project with open work under it, without Qt (release 5.240, the design workspace's
docs/mods/group-b-2026-12-03-plan.md, decision 1062): what it counts, when it asks, and its words. The menus and forms
that ask are in ``test_project_close_ui.py``. The sample is made up."""
from __future__ import annotations

import sqlite3
from datetime import datetime

from docrepo import edits, project_edits, tasks
from docrepo.config import Settings
from docrepo.model import Model

SETTINGS = Settings(me="P001")
AT = datetime(2026, 12, 4, 9, 0)
RIGGING = "T000012"


def new(conn: sqlite3.Connection, title: str, parents: tuple[str, ...] = (), **fields) -> str:
    return tasks.create_task(conn, SETTINGS, title=title, at=AT, created_by="test", parents=parents, **fields)


def project(conn: sqlite3.Connection) -> tuple[str, list[str]]:
    """Line 2 coating trial, a project, with three open tasks under it at two levels, one closed and one discarded."""
    trial = new(conn, "Line 2 coating trial", state="In progress", project=True)
    run = new(conn, "Trial run, 8 to 10 Dec", (trial,), state="In progress")
    tests = new(conn, "Coating thickness tests", (trial,))
    samples = new(conn, "Samples to the lab", (run,))
    new(conn, "Book the line", (trial,), state="Closed")
    gone = new(conn, "Order spare gaskets", (trial,))
    tasks.set_discarded(conn, SETTINGS, gone, "Made by mistake", at=AT, via="test")
    return trial, [run, samples, tests]


def test_open_under_counts_what_the_branch_close_closes(sample_root):
    conn, root, fs = sample_root
    trial, open_ones = project(conn)
    m = Model(conn)
    under = project_edits.open_under(m, trial)
    assert sorted(under) == sorted(open_ones) and project_edits.close_count(m, trial) == 3
    edits.set_states(conn, root, fs, SETTINGS, {trial: "Closed", **{x: "Closed" for x in under}}, AT)
    m = Model(conn)
    assert all(m.task(x).state == "Closed" for x in open_ones) and project_edits.open_under(m, trial) == []
    assert project_edits.close_count(m, trial) == 0  # Closed already: no question


def test_when_it_asks(sample_conn):
    conn = sample_conn
    trial, _ = project(conn)
    plain = new(conn, "Rig the pump", state="In progress")
    new(conn, "Find a crane", (plain,))
    lone = new(conn, "Supplier audit", project=True)
    new(conn, "Audit notes", (lone,), state="Closed")
    m = Model(conn)
    assert project_edits.close_count(m, trial) == 3
    assert project_edits.close_count(m, plain) == 0  # not a project
    assert project_edits.close_count(m, plain, project=True) == 1  # Edit task's Project box, ticked
    assert project_edits.close_count(m, trial, project=False) == 0  # and unticked
    assert project_edits.close_count(m, lone) == 0  # nothing open under it
    assert project_edits.close_count(m, "T999999") == 0


def test_close_words_for_the_menu_and_for_a_form(sample_conn):
    trial, _ = project(sample_conn)
    m = Model(sample_conn)
    menu = project_edits.close_words(m, trial, 3, form=False)
    assert menu == "Line 2 coating trial is a project with 3 open tasks under it. A project usually closes when the work under it is done."
    assert project_edits.close_words(m, trial, 3, form=True) == menu + ' To close them with it, use "Closed, with its 3 open subtasks" on its state\'s menu.'
    assert project_edits.close_words(m, trial, 1, form=True).endswith('use "Closed, with its 1 open subtask" on its state\'s menu.')
    assert project_edits.CLOSE_TITLE.format(title="Line 2 coating trial") == "Close Line 2 coating trial?"
    assert project_edits.closed_tip(3) == "A project with 3 open tasks under it: you'll be asked first."
    assert project_edits.KEPT_OPEN == "Kept open: pick another state for it."


def test_the_tooltips_say_what_a_project_is():
    assert project_edits.MAKE_TIP.startswith("The bucket for the work under it, not a step: it closes when that work is done.")
    assert project_edits.SPLIT == "Split off the doing…"
    assert project_edits.SPLIT_TIP.startswith("A new task under this one for the doing (a run, a visit, an outage's work)")
