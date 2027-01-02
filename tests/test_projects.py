"""Projects, without Qt (release 5.220, the design workspace's docs/mods/project-plan.md, decisions 971 to 975, 978, 993
and 994): schema 32's mark and day one's marking against a copy of release 5.219's rule, ``tasks.set_project`` and what it
logs and refuses, the one answer to "which project" (``Model.projects_of``, ``project_of``, ``home_of``), each place that
reads it, ``**project,`` and the menu's lines. The sample is made up; its projects are the five top-level tasks of work
and Holiday coverage schedule, as day one marks them."""
from __future__ import annotations

import sqlite3
from datetime import date, datetime

import pytest

from docrepo import activity, db, edits, items, kinds, preview, project_edits, quick, summary, task_commands, tasks, topics, views
from docrepo import workspace as ws
from docrepo.config import Settings
from docrepo.model import Model, Task
from docrepo.pages import Pages
from docrepo.parse import ParsePerson
from docrepo.safe_fs import SafeFS
from docrepo.sample import SAMPLE_AS_OF
from docrepo.save import CaptureDraft, save_capture
from docrepo.stories import Stories
from tests.test_migrations import unzip_root

SETTINGS = Settings(me="P001")
TODAY = SAMPLE_AS_OF.date()
AT = datetime(2026, 10, 8, 9, 0)
REACTOR, WALKTHROUGH, COST, EXTRUDER, GEARBOX, SAFETY, INSTALLATION, MEETING = (
    "T000001", "T000002", "T000003", "T000004", "T000005", "T000006", "T000008", "T000010")
RIGGING, OVERTIME, HOLIDAY, RAILS = "T000012", "T000015", "T000016", "T000017"
SAMPLE_PROJECTS = {REACTOR, WALKTHROUGH, COST, EXTRUDER, GEARBOX, HOLIDAY}


def new(conn: sqlite3.Connection, title: str, parents: tuple[str, ...] = (), **fields) -> str:
    return tasks.create_task(conn, SETTINGS, title=title, at=AT, created_by="test", parents=parents, **fields)


# ---- release 5.219's rule, kept here so day one is checked against it (decision 973) ----
def rule_5_219(m: Model, t: Task) -> bool:
    """``review.is_project_like`` as it stood at release 5.219: top-level work (nothing above it but collections, none of
    them the built-in Quick tasks), and not routine, a meeting, a plant event or a collection. Day one leaves out the
    discarded too."""
    def work_parents(task_id: str) -> list[str]:
        out: list[str] = []
        seen = {task_id}

        def go(x: str) -> None:
            for p in m.parents_of(x):
                if p in seen or p not in m.tasks:
                    continue
                seen.add(p)
                if m.task(p).collection:
                    go(p)
                else:
                    out.append(p)

        go(task_id)
        return out

    top_work = not work_parents(t.id) and not any(quick.is_parent(m.task(x)) for x in m.ancestors_of(t.id) if x in m.tasks)
    return not t.recurrence and not t.meeting and not t.plant_event and not t.collection and top_work and not t.discarded


def marked(conn: sqlite3.Connection) -> set[str]:
    return {r[0] for r in conn.execute("SELECT id FROM tasks WHERE project = 1")}


# ---- schema 32 and day one (decisions 971 and 973) ----
def test_the_v31_root_comes_up_with_release_5_219s_projects_marked(tmp_path):
    """The v31 root holds the sample, a quick task under Quick tasks, a plant event, a task under a top-level collection and
    a discarded top-level task (made by release 5.219's own code): day one marks what 5.219's rule took, open or closed."""
    root = unzip_root("v31", tmp_path)
    before = sqlite3.connect(root / "System" / "docs.db")
    assert before.execute("PRAGMA user_version").fetchone()[0] == 31
    assert "project" not in {r[1] for r in before.execute("PRAGMA table_info(tasks)")}
    before.close()
    conn = db.connect(SafeFS([root]), root)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION  # 32's upgrade, then those after
        m = Model(conn)
        expected = {t.id for t in m.tasks.values() if rule_5_219(m, t)}
        assert marked(conn) == expected
        assert SAMPLE_PROJECTS < expected and GEARBOX in expected  # closed, and marked
        titles = {m.task(x).title for x in expected - SAMPLE_PROJECTS}
        assert titles == {"Torque table refresh"}  # under a top-level collection
        left = {t.title for t in m.tasks.values() if t.id not in expected}
        assert {"Call the crane hire firm", "Spring outage", "Old pump survey", "Quick tasks", "Job aids"} <= left
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE tasks SET project = 2 WHERE id = ?", (REACTOR,))
    finally:
        conn.close()


def test_the_sample_is_marked_as_day_one_marks_it(sample_conn):
    m = Model(sample_conn)
    assert marked(sample_conn) == SAMPLE_PROJECTS == {t.id for t in m.tasks.values() if rule_5_219(m, t)}
    assert m.project_ids() == SAMPLE_PROJECTS


def test_day_one_over_the_sample_as_an_upgrade(sample_conn):
    """The same marking, run as the upgrade runs it: the column taken away, the version set back to 31, and docs.db brought
    up to date again."""
    sample_conn.execute("ALTER TABLE tasks DROP COLUMN project")
    sample_conn.execute("DROP TABLE sort_items")  # and schema 33's tables (release 5.264), as a 31 database has none
    sample_conn.execute("DROP TABLE sorts")
    sample_conn.execute("DROP TABLE intake_emails")  # and schema 34's (release 5.265)
    sample_conn.execute("DROP TABLE intake_folders")
    sample_conn.execute("ALTER TABLE documents DROP COLUMN own_name")  # and schema 35's (release 5.270)
    sample_conn.execute("DROP TABLE follows")  # and schema 36's (release 5.274)
    sample_conn.execute("DROP TABLE sort_files")  # and schema 37's (release 5.281)
    sample_conn.execute("DROP TABLE sort_batches")
    sample_conn.execute("DROP TABLE email_reads")  # and schema 38's (release 5.320)
    sample_conn.execute("DROP TABLE email_people")
    sample_conn.execute("DROP TABLE email_people_answers")
    for column in ("meeting", "meeting_at", "remind"):  # and schema 39's (release 5.345)
        sample_conn.execute(f"ALTER TABLE waits DROP COLUMN {column}")
    sample_conn.execute("PRAGMA user_version = 31")
    db._ensure_schema(sample_conn)
    assert marked(sample_conn) == SAMPLE_PROJECTS


# ---- set_project (decisions 971 and 994) ----
def test_set_project_marks_and_clears_and_logs_it(sample_conn):
    change = tasks.set_project(sample_conn, INSTALLATION, True, at=AT, via="Browse tool")
    assert (change.field, change.from_value, change.to_value) == ("Project", "No", "Yes")
    assert tasks.set_project(sample_conn, INSTALLATION, True, at=AT, via="Browse tool") is None
    back = tasks.set_project(sample_conn, INSTALLATION, False, at=AT, via="Browse tool")
    assert (back.from_value, back.to_value) == ("Yes", "No")
    m = Model(sample_conn)
    log = [e for e in m.status_log_of(INSTALLATION) if e.field == "Project"]
    assert [(e.from_value, e.to_value, e.via) for e in log] == [("No", "Yes", "Browse tool"), ("Yes", "No", "Browse tool")]
    stories = Stories(m, TODAY, lambda _c: "")
    assert [stories.field_sentence(e) for e in log] == ["Made a project.", "No longer a project."]


@pytest.mark.parametrize("task_id", [SAFETY, MEETING])
def test_a_routine_task_or_a_meeting_cant_be_marked(sample_conn, task_id):
    with pytest.raises(tasks.TaskError, match="can't be a project"):
        tasks.set_project(sample_conn, task_id, True, at=AT, via="test")


def test_a_collection_cant_be_marked_and_a_plant_event_can(sample_conn):
    shelf = new(sample_conn, "Job aids", collection=True)
    with pytest.raises(tasks.TaskError):
        tasks.set_project(sample_conn, shelf, True, at=AT, via="test")
    with pytest.raises(tasks.TaskError):
        new(sample_conn, "Weekly walk", recurrence="Weekly", project=True)
    outage = new(sample_conn, "Spring outage", plant_event=True, project=True)
    assert Model(sample_conn).is_project(outage)


def test_a_mark_is_kept_unseen_by_a_collection_and_counts_again_as_a_task(sample_conn, data_root, fs):
    from docrepo import collection_edits

    collection_edits.make_collection(sample_conn, data_root, fs, SETTINGS, HOLIDAY, AT)
    m = Model(sample_conn)
    assert m.task(HOLIDAY).project and not m.is_project(HOLIDAY) and not kinds.is_project(m.task(HOLIDAY))
    collection_edits.make_task(sample_conn, data_root, fs, SETTINGS, HOLIDAY, AT)
    assert Model(sample_conn).is_project(HOLIDAY)


def test_a_discarded_project_is_no_ones_and_a_closed_one_still_is(sample_conn):
    sub = new(sample_conn, "Ask Dana for the rota", (HOLIDAY,))
    tasks.set_discarded(sample_conn, SETTINGS, HOLIDAY, "Made by mistake", at=AT, via="test")
    m = Model(sample_conn)
    assert not m.is_project(HOLIDAY) and m.projects_of(sub) == []
    assert m.is_project(GEARBOX) and m.task(GEARBOX).state == "Closed"
    with pytest.raises(tasks.TaskError):
        tasks.set_project(sample_conn, HOLIDAY, False, at=AT, via="test")


# ---- one answer to "which project" (decision 974) ----
def test_projects_of_one_chain_two_chains_nested_and_none(sample_conn):
    m = Model(sample_conn)
    assert m.projects_of(RIGGING) == [REACTOR] and m.project_of(RIGGING) == REACTOR
    assert m.projects_of(OVERTIME) == [COST, REACTOR]  # under two projects: both, in chains_of's order
    assert m.projects_of(REACTOR) == [] and m.project_of(REACTOR) is None and m.home_of(REACTOR) == REACTOR
    assert m.home_of(RIGGING) == REACTOR and m.home_of(SAFETY) is None and m.projects_of(SAFETY) == []
    tasks.set_project(sample_conn, INSTALLATION, True, at=AT, via="test")
    m = Model(sample_conn)
    assert m.projects_of(RIGGING) == [INSTALLATION]  # the nearest
    assert m.projects_of(OVERTIME) == [COST, INSTALLATION]
    assert m.projects_of(INSTALLATION) == [REACTOR] and m.home_of(INSTALLATION) == INSTALLATION


def test_a_live_task_under_a_discarded_project_has_no_project(sample_conn):
    """Edit and Discard never leave one there but a held meeting; since release 5.343 it reads as having nothing above it
    (``Model.hides_link``), so it's in the tree rather than lost under a project that isn't."""
    tasks.set_project(sample_conn, INSTALLATION, True, at=AT, via="test")
    tasks.set_discarded(sample_conn, SETTINGS, INSTALLATION, "Merged into the reactor work", at=AT, via="test")
    m = Model(sample_conn)
    assert m.projects_of(RIGGING) == [] and RIGGING in [t.id for t in m.top_level()] and m.discarded_above(RIGGING) == [INSTALLATION]


def test_work_of_stops_at_a_project_below(sample_conn):
    tasks.set_project(sample_conn, INSTALLATION, True, at=AT, via="test")
    m = Model(sample_conn)
    work = m.work_of(REACTOR)
    assert work[0] == REACTOR and INSTALLATION not in work and RIGGING not in work and "T000009" in work
    assert OVERTIME not in work  # only under Installation, on its way down from the reactor work
    assert set(m.work_of(INSTALLATION)) == {INSTALLATION, RIGGING, OVERTIME, "T000019"}


# ---- each place that reads it ----
def test_a_rows_context_names_the_nearest_project(sample_conn):
    m = Model(sample_conn)
    assert views.project_text(m, RIGGING) == "Reactor impeller upgrade"
    assert views.project_text(m, REACTOR) == "" and views.project_text(m, SAFETY) == ""
    tasks.set_project(sample_conn, INSTALLATION, True, at=AT, via="test")
    assert views.project_text(Model(sample_conn), RIGGING) == "Installation"


def test_the_card_names_both_projects_and_a_project_says_so(sample_conn):
    m = Model(sample_conn)
    p = preview.facts(m, OVERTIME, TODAY)
    assert p.project == "Q4 cost reduction and Reactor impeller upgrade" and p.parent == "Q4 cost reduction and Installation"
    own = preview.facts(m, REACTOR, TODAY)
    assert own.is_project and own.project == "" and "Project" not in [f.name for f in own.rows(TODAY)]
    none = preview.facts(m, SAFETY, TODAY)
    assert not none.is_project and none.project == "" and none.parent == ""
    rig = preview.facts(m, RIGGING, TODAY)
    assert (rig.project, rig.parent) == ("Reactor impeller upgrade", "Installation") and not rig.is_project
    under = preview.facts(m, INSTALLATION, TODAY)
    assert (under.project, under.parent) == ("Reactor impeller upgrade", "")  # its parent is its project: named once


def test_the_workspaces_project_is_the_home(sample_conn):
    m = Model(sample_conn)
    assert ws.project_of(m, RIGGING) == REACTOR and ws.project_of(m, REACTOR) == REACTOR
    assert ws.project_of(m, SAFETY) == SAFETY  # in no project: its own notes
    tasks.set_project(sample_conn, INSTALLATION, True, at=AT, via="test")
    assert ws.project_of(Model(sample_conn), RIGGING) == INSTALLATION


def test_agendas_group_by_project_then_not_in_a_project(sample_conn):
    for subject in (RIGGING, SAFETY, REACTOR):
        sample_conn.execute("INSERT INTO agenda_items (subject, target, note, added, added_by) VALUES (?, ?, '', '2026-10-08 08:00', 'test')",
                            (subject, MEETING))
    groups = dict(views.agenda_groups(Model(sample_conn), MEETING))
    assert list(groups) == ["Reactor impeller upgrade", "Q4 cost reduction", "Holiday coverage schedule", views.NOT_IN_A_PROJECT, "Other topics"]
    assert [a.subject for a in groups[views.NOT_IN_A_PROJECT]] == [SAFETY]
    assert {a.subject for a in groups["Reactor impeller upgrade"]} >= {RIGGING, REACTOR}  # a project's own item under itself


def test_the_quick_summarys_words_count_whats_in_no_project_apart():
    nip = kinds.NOT_IN_A_PROJECT
    assert summary.open_in(["A", "A", "B"]) == "3 open in 2 projects"
    assert summary.open_in(["A", nip]) == "2 open, 1 in 1 project"
    assert summary.open_in([nip, nip], bold=True) == "<b>2</b> open, none in a project"
    assert summary.open_in(["Line 1", "Line 1"], labels=True) == "2 open in 1 label"


def test_the_heading_lists_elsewhere_is_the_projects_work(sample_conn):
    here, others, name = topics.scope(Model(sample_conn), RIGGING)
    assert name == "Reactor impeller upgrade" and RIGGING in here and REACTOR in others and "T000009" in others
    tasks.set_project(sample_conn, INSTALLATION, True, at=AT, via="test")
    m = Model(sample_conn)
    here, others, name = topics.scope(m, RIGGING)
    assert name == "Installation" and REACTOR not in others and INSTALLATION in others
    assert topics.scope(m, REACTOR)[1:] == ([n for n in m.work_of(REACTOR) if n not in m.scope_ids(REACTOR, "descendants")], "")
    here, others, name = topics.scope(m, "T000018")  # under Verification walkthrough readiness, a project
    assert name == "Verification walkthrough readiness"
    lone = new(sample_conn, "Lone step", (SAFETY,))  # under a routine task: in no project, so as before, its top-level task
    assert topics.scope(Model(sample_conn), lone)[2] == "Monthly safety report"


def test_activity_groups_by_project_with_not_in_a_project_last(sample_conn):
    a = activity.Activity(Model(sample_conn), TODAY)
    lines = a.lines(date(2026, 9, 1), TODAY)
    groups = a.groups(lines)
    assert [(g.name, g.colour) for g in groups] == [("Reactor impeller upgrade", 0), ("Verification walkthrough readiness", 1),
                                                    ("Q4 cost reduction", 2), ("Cooling tower fan gearbox", 4),
                                                    ("Holiday coverage schedule", 7), (views.NOT_IN_A_PROJECT, None), ("Not filed yet", None)]
    assert groups[0].task == REACTOR and groups[-2].task is None and not groups[-2].unfiled
    tasks.set_project(sample_conn, INSTALLATION, True, at=AT, via="test")
    a = activity.Activity(Model(sample_conn), TODAY)
    inner = next(g for g in a.groups(a.lines(date(2026, 9, 1), TODAY)) if g.name == "Installation")
    assert inner.task == INSTALLATION and inner.colour == 0  # an inner project keeps its top-level task's colour (decision 993)
    assert sum(len(g.lines) for g in groups) == len(lines)
    assert dict(activity.GROUPS)["top"] == "Project"


def test_task_md_says_project(sample_conn):
    m = Model(sample_conn)
    pages = Pages(m, TODAY, SAMPLE_AS_OF)
    assert "| Project | Yes · [Project page](Project.md) |" in pages.task_page(m.task(REACTOR))  # its page linked since release 5.254 (decision 1182)
    assert "| Project | [Reactor impeller upgrade](../T000001/Task.md) |" in pages.task_page(m.task(RIGGING))
    assert "| Project |" not in pages.task_page(m.task(SAFETY))


# ---- **project, (decision 971) ----
def names_of(m: Model) -> items.Names:
    people = [ParsePerson(p.id, p.name, tuple(p.aliases), p.status, p.id == "P001") for p in m.people.values()]
    return items.names_of(m, people)


@pytest.mark.parametrize(("line", "said"), [
    ("**project, Fan gearbox replacement.", 'Project "Fan gearbox replacement" [home]'),
    ("**project, **collection, Job aids.", 'Project "Job aids" A collection can\'t be a project. [home]'),
    ("**collection, **project, Job aids.", 'Collection "Job aids" A collection can\'t be a project. [home]'),
    ("**task-routine, **project, Walk the line.", 'Project "Walk the line" recurrence Weekly A routine task can\'t be a project. [home]'),
    ("**event, **project, Spring outage, 3 to 14 Nov.", 'Plant event and project "Spring outage" start 2026-11-03 due 2026-11-14 [home]'),
    # The review of 5.220: the event read from either place, and a project only on a task item.
    ("**project, **event, Spring outage, 3 to 14 Nov.", 'Plant event and project "Spring outage" start 2026-11-03 due 2026-11-14 [home]'),
    ("**note, **project, Some words.", 'Note "Some words." Only a new task can be a project. [home]'),
    ("**closed, **project, Done.", 'Update Closed "Done." Only a new task can be a project. [home]'),
])
def test_the_operator_reads_and_clashes(sample_conn, line, said):
    names = names_of(Model(sample_conn))
    r = items.read(line, names, TODAY, home=True)
    assert [items.item_text(it, names) for it in r.items] == [said]
    assert r.items[0].on is ("be a project." not in said) is (not r.items[0].problem)
    assert items.card_name(r.items[0]) == said.split(' "')[0]  # a note or an update keeps its own name


@pytest.mark.parametrize(("line", "why"), [
    ("**project, Walk the line. **recurrence, monthly.", "A routine task can't be a project"),
    ("**project, Design review. **meeting, yes.", "A meeting can't be a project"),
    ("**project, Design review. **meeting, no.", ""),
    ("- **project, Pump P-204A overhaul\n  - **recurrence, monthly.", "A routine task can't be a project"),  # listed under it
])
def test_a_projects_own_recurrence_or_meeting_clashes(sample_conn, line, why):
    """The review of 5.220: a **recurrence, or **meeting, yes on the project's own item makes it a routine task or a
    meeting, which can't be one (decision 971), as a recurrence in its words does; unticked, it doesn't."""
    names = names_of(Model(sample_conn))
    r = items.read(line, names, TODAY, home=True)
    project = r.items[0]
    assert project.project and project.problem == why and project.on is (not why)
    if why:
        param = r.items[1]
        r = items.read(line, names, TODAY, home=True, overrides={param.key: {"off": True}})
        assert not r.items[0].problem and r.items[0].on


def test_a_reference_field_named_project_is_reached_by_its_whole_name(sample_conn):
    """The review of 5.220: ``**project,`` is the operator, so a reference field named "Project no." (whose short name is
    "project") is filled by its whole name, ``**project no.,``, and ``**project #,`` for "Project #"."""
    m = Model(sample_conn)
    people = [ParsePerson(p.id, p.name, tuple(p.aliases), p.status, p.id == "P001") for p in m.people.values()]
    names = items.names_of(m, people, None, ["Project no.", "Project #", "Project number"])
    said = lambda line: [items.item_text(it, names) for it in items.read(line, names, TODAY, home=True).items]  # noqa: E731
    assert said("**project no., 4471.") == ["Project no.: 4471. [home]"]
    assert said("**project #, 4471.") == ["Project #: 4471. [home]"]
    assert said("**project number, 4471.") == ["Project number: 4471. [home]"]
    assert said("**project, 4471.") == ['Project "4471" [home]']  # the operator, not the field


def test_saving_makes_a_project(sample_root):
    conn, root, fs = sample_root
    r = save_capture(conn, root, fs, SETTINGS, CaptureDraft(content="Scope.\n- **project, Fan gearbox replacement\n- **project, **collection, Job aids",
                                                             task=REACTOR, types={"note"}, files=[]), AT)
    m = Model(conn)
    made = [m.task(m.captures[c].created_task) for c in r.items if m.captures[c].created_task]
    assert [(t.title, t.project) for t in made] == [("Fan gearbox replacement", True)]
    assert m.projects_of(made[0].id) == [REACTOR] and m.is_project(made[0].id)


def test_the_operator_is_listed_with_its_example(sample_conn):
    rows = {row[0]: row for row in items.syntax_rows()}
    assert rows["**project,"][3] == "**project, Fan gearbox replacement"
    assert [o.value for o in items.star_options("proj", names_of(Model(sample_conn)))][0] == "project,"


# ---- the menu's lines and Edit task's save (decision 971) ----
def test_the_menus_project_line(sample_conn):
    m = Model(sample_conn)
    assert [(e.label, e.do) for e in task_commands.kind_entries(m, RIGGING)][0] == (project_edits.MAKE, "project")
    assert [(e.label, e.do) for e in task_commands.kind_entries(m, REACTOR)][0] == (project_edits.UNMAKE, "not_project")
    for x in (SAFETY, MEETING):
        assert task_commands.project_entry(m, x) is None
    shelf = new(sample_conn, "Job aids", collection=True)
    q = quick.ensure_parent(sample_conn, SETTINGS, AT)
    m = Model(sample_conn)
    assert task_commands.project_entry(m, shelf) is None
    greyed = task_commands.project_entry(m, q)
    assert greyed is not None and not greyed.enabled and "built in" in greyed.tip


def test_split_line_follows_the_project_line(sample_conn):
    """Release 5.240 (decision 1063): Split off the doing… after Make it a project or Not a project, before Make it a
    collection, on a task that can be a project, marked one already or not."""
    m = Model(sample_conn)
    for x, first in ((RIGGING, "project"), (REACTOR, "not_project")):
        entries = task_commands.kind_entries(m, x)
        assert [e.do for e in entries][:3] == [first, "split", "collection"]
        split_line = entries[1]
        assert (split_line.label, split_line.tip) == (project_edits.SPLIT, project_edits.SPLIT_TIP) and split_line.enabled


def test_no_split_line_for_a_routine_task_a_meeting_a_collection_or_a_discarded_one(sample_conn):
    shelf = new(sample_conn, "Job aids", collection=True)
    gone = new(sample_conn, "Order spare gaskets")
    tasks.set_discarded(sample_conn, SETTINGS, gone, "Made by mistake", at=AT, via=edits.BROWSE)
    q = quick.ensure_parent(sample_conn, SETTINGS, AT)
    m = Model(sample_conn)
    for x in (SAFETY, MEETING, shelf, gone, q):
        assert task_commands.split_entry(m, x) is None, x
        assert "split" not in [e.do for e in task_commands.kind_entries(m, x)], x


def test_project_edits_say_what_they_did(sample_root):
    conn, root, fs = sample_root
    out = project_edits.set_project(conn, root, fs, RIGGING, True, AT)
    assert out.message == "Rigging plan is a project." and Model(conn).is_project(RIGGING)
    assert "| Project | Yes · [Project page](Project.md) |" in (root / "Tasks" / RIGGING / "Task.md").read_text(encoding="utf-8")
    assert (root / "Tasks" / RIGGING / "Project.md").exists()  # written with it (release 5.254, decision 1182)
    assert project_edits.set_project(conn, root, fs, RIGGING, True, AT).message == "Rigging plan is a project already."
    assert project_edits.set_project(conn, root, fs, RIGGING, False, AT).message == "Rigging plan is no longer a project."
    with pytest.raises(project_edits.ProjectError, match="can't be a project"):
        project_edits.set_project(conn, root, fs, MEETING, True, AT)


def test_edit_task_sets_and_clears_the_mark_after_its_fields(sample_root):
    conn, root, fs = sample_root
    edits.edit_task(conn, root, fs, SETTINGS, RIGGING, AT, project=True)
    assert Model(conn).is_project(RIGGING)
    edits.edit_task(conn, root, fs, SETTINGS, MEETING, AT, meeting=False, recurrence=None, project=True)  # Meeting off first
    assert Model(conn).is_project(MEETING)
    edits.edit_task(conn, root, fs, SETTINGS, RIGGING, AT, project=False)
    assert not Model(conn).is_project(RIGGING)


def test_a_second_place_project_on_an_update_saves_nothing(sample_root):
    """The review of 5.220: ``**closed, **project,`` is an update whose card says why it makes nothing, so saving closes
    nothing and makes no project; ``**project, **event,`` saves a plant event that's a project, due on its last day."""
    conn, root, fs = sample_root
    before = Model(conn).task(INSTALLATION).state
    r = save_capture(conn, root, fs, SETTINGS, CaptureDraft(content="Walkdown.\n- **closed, **project, Done.\n- **project, **event, Spring outage, 3 to 14 Nov.",
                                                             task=INSTALLATION, types={"note"}, files=[]), AT)
    m = Model(conn)
    assert m.task(INSTALLATION).state == before
    made = [m.task(m.captures[c].created_task) for c in r.items if m.captures[c].created_task]
    assert [(t.title, t.project, t.plant_event, t.due) for t in made] == [("Spring outage", True, True, "2026-11-14")]
