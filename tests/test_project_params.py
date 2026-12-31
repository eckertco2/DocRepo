"""A ``**recurrence,`` or ``**meeting, yes`` line in a note on a project that's already there, without Qt (release 5.344,
decisions 1752 and 1753). A project can't be a routine task or a meeting (decision 971), and a note's line isn't Edit
task: it took the project's mark out of sight with nobody asked. Now the line is stopped with its reason on its card,
unticked; nothing on the project changes, the line stays in the notes and the save says one line wasn't used. Every name
here is made up."""
from __future__ import annotations

from datetime import datetime

import pytest

from docrepo import items, kinds, notes_page, tasks
from docrepo.config import Settings
from docrepo.model import Model
from docrepo.parse import ParsePerson
from docrepo.sample import SAMPLE_AS_OF
from docrepo.save import CaptureDraft, save_capture

SETTINGS = Settings(me="P001")
TODAY = SAMPLE_AS_OF.date()
AT = datetime(2026, 10, 8, 9, 0)
REACTOR, RIGGING, MEETING = "T000001", "T000012", "T000010"  # a project, a task that isn't one, a meeting
PLANNED = "T000002"  # a project with a Start and no Due, so a Duration can go on it
ROUTINE = "A project can't be a routine task: change it in Edit task if you mean to"
A_MEETING = "A project can't be a meeting: change it in Edit task if you mean to"
KEPT = r"\*\*recurrence, monthly."  # the line on the notes page, its stars kept as stars


def names_of(m: Model) -> items.Names:
    people = [ParsePerson(p.id, p.name, tuple(p.aliases), p.status, p.id == "P001") for p in m.people.values()]
    return items.names_of(m, people)


def params(r: items.Reading) -> list[items.Item]:
    return [it for it in r.items if it.kind == "param"]


@pytest.mark.parametrize(("line", "why"), [
    ("Walkdown done. **recurrence, monthly.", ROUTINE),
    ("Walkdown done. **repeat, weekly.", ROUTINE),
    ("Design review held. **meeting, yes.", A_MEETING),
])
def test_the_line_is_stopped_on_a_project_with_its_reason(sample_conn, line, why):
    m = Model(sample_conn)
    assert m.is_project(REACTOR)
    (p,) = params(items.read(line, names_of(m), TODAY, home=True, own=REACTOR))
    assert p.problem == why and p.on is False


@pytest.mark.parametrize("line", ["Walkdown done. **recurrence, monthly.", "Design review held. **meeting, yes."])
def test_a_task_that_is_no_project_takes_it_as_before(sample_conn, line):
    m = Model(sample_conn)
    assert not m.is_project(RIGGING)
    (p,) = params(items.read(line, names_of(m), TODAY, home=True, own=RIGGING))
    assert not p.problem and p.on


def test_meeting_no_and_other_fields_still_go_on_a_project(sample_conn):
    m = Model(sample_conn)
    r = items.read("Scope agreed. **meeting, no.\n**label, rigging.", names_of(m), TODAY, home=True, own=REACTOR)
    assert [(p.problem, p.on) for p in params(r)] == [("", True), ("", True)]


def test_a_project_named_by_its_hash_is_stopped_too(sample_conn):
    """In a note on another task: the line is for the # task alone."""
    m = Model(sample_conn)
    title = m.task(REACTOR).title
    (p,) = params(items.read(f"#{title} **recurrence, monthly.", names_of(m), TODAY, home=True, own=RIGGING))
    assert p.problem == ROUTINE and p.on is False


def test_the_facts_say_project_only_for_a_task_that_is_one(sample_conn):
    m = Model(sample_conn)
    assert items.known_of(m.task(REACTOR)).project and not items.known_of(m.task(RIGGING)).project
    # A mark kept out of sight (decision 994) protects nothing: a meeting that was once marked isn't a project.
    sample_conn.execute("UPDATE tasks SET project = 1 WHERE id = ?", (MEETING,))
    kept = Model(sample_conn).task(MEETING)
    assert kept.project and not kinds.is_project(kept) and not items.known_of(kept).project
    # The same facts from the record a save reads, and for a task the capture is making: nothing to protect there, as
    # ``PROJECT_CLASH`` already stops a new project's own lines.
    assert items.known_of(tasks.get_task(sample_conn, REACTOR)).project
    assert not items.known_of(tasks.get_task(sample_conn, REACTOR), made_here=True).project


def test_saving_changes_nothing_on_the_project_and_keeps_the_line(sample_root):
    conn, root, fs = sample_root
    before = Model(conn).task(REACTOR)
    content = "Walkdown done.\n**recurrence, monthly."
    r = save_capture(conn, root, fs, SETTINGS, CaptureDraft(content=content, task=REACTOR, types={"note"}, files=[]), AT)
    m = Model(conn)
    after = m.task(REACTOR)
    assert not after.recurrence and after.project and m.is_project(REACTOR)
    assert (after.recurrence, after.meeting, after.repeat_until) == (before.recurrence, before.meeting, before.repeat_until)
    assert r.unused == 1 and "1 line wasn't used: it stays in the notes." in r.message
    # A note on the project's page: its line is there as typed, where a line that did what it says is a change line.
    assert r.noted_on == REACTOR and KEPT in notes_page.get(conn, REACTOR)


def test_a_line_beside_it_that_can_be_used_still_is(sample_root):
    conn, root, fs = sample_root
    content = "Walkdown done.\n**recurrence, monthly.\n**label, rigging."
    r = save_capture(conn, root, fs, SETTINGS, CaptureDraft(content=content, task=REACTOR, types={"note"}, files=[]), AT)
    m = Model(conn)
    assert "rigging" in m.task(REACTOR).labels and not m.task(REACTOR).recurrence and m.is_project(REACTOR)
    assert r.unused == 1 and r.made == {"param": 1}
    page = notes_page.get(conn, REACTOR)
    assert KEPT in page and "label, rigging" not in page and page.rstrip().endswith("rigging")  # the label's change line


@pytest.mark.parametrize("content", [
    "Walkdown done.\n**recurrence, monthly.\n**duration, 3 days.",
    "Walkdown done.\n**duration, 3 days.\n**recurrence, monthly.",
])
def test_a_stopped_line_makes_nothing_beside_it_a_routine_task(sample_root, content):
    """The recurrence changes nothing, so the project isn't a routine task for the Duration beside it, whichever is first."""
    conn, root, fs = sample_root
    assert not Model(conn).task(PLANNED).duration and Model(conn).is_project(PLANNED)
    r = items.read(content, names_of(Model(conn)), TODAY, home=True, own=PLANNED)
    assert [(p.title.split(",")[0], bool(p.problem), p.on) for p in sorted(params(r), key=lambda p: p.op.task_field)] \
        == [("3 days", False, True), ("Monthly", True, False)]
    out = save_capture(conn, root, fs, SETTINGS, CaptureDraft(content=content, task=PLANNED, types={"note"}, files=[]), AT)
    m = Model(conn)
    assert m.task(PLANNED).duration == 3 and not m.task(PLANNED).recurrence and m.is_project(PLANNED) and out.unused == 1


def test_a_project_and_a_task_on_one_line_keep_their_own_facts(sample_conn):
    """The task takes the recurrence, so a Duration beside it is stopped for the task and not for the project."""
    m = Model(sample_conn)
    both = f"#{m.task(PLANNED).title} #{m.task(RIGGING).title} **recurrence, monthly."
    r = items.read(f"{both}\n#{m.task(PLANNED).title} **duration, 3 days.", names_of(m), TODAY, home=True, own=RIGGING)
    assert [(bool(p.problem), p.on) for p in params(r)] == [(False, True), (False, True)]


def test_saving_a_meeting_line_leaves_the_project_a_project(sample_root):
    conn, root, fs = sample_root
    r = save_capture(conn, root, fs, SETTINGS, CaptureDraft(content="Design review held.\n**meeting, yes.", task=REACTOR, types={"note"}, files=[]), AT)
    m = Model(conn)
    assert not m.task(REACTOR).meeting and m.is_project(REACTOR) and r.unused == 1


def test_a_line_for_a_project_and_a_task_goes_on_the_task_alone(sample_root):
    """Two # tasks on one line, one a project: the task takes it, the project is left as it is."""
    conn, root, fs = sample_root
    m = Model(conn)
    content = f"Checks.\n#{m.task(REACTOR).title} #{m.task(RIGGING).title} **recurrence, monthly."
    save_capture(conn, root, fs, SETTINGS, CaptureDraft(content=content, task=RIGGING, types={"note"}, files=[]), AT)
    m = Model(conn)
    assert m.task(RIGGING).recurrence == "Monthly" and not m.task(REACTOR).recurrence and m.is_project(REACTOR)
