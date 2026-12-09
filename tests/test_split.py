"""Split off the doing, without Qt (release 5.240, the design workspace's docs/mods/group-b-2026-12-03-plan.md, decisions
1063 to 1067): what the form would move, the split itself, what stays with the project, one transaction, and Undo.

The sample is made up: Line 2 coating trial is a task that has been both the project and its doing; Trial run, 8 to 10 Dec
is the doing split off it. Dana Whitfield and Sam Ortiz are made-up people."""
from __future__ import annotations

import sqlite3
from datetime import date, datetime

import pytest

from docrepo import agenda, current, people, priorities, split, tasks, templates, waits
from docrepo.config import Settings
from docrepo.model import TODAY, Model, Tie
from docrepo.save import CaptureDraft, save_capture

SETTINGS = Settings(me="P001")
AT = datetime(2026, 12, 4, 9, 0)
DAY = AT.date()
STAMP = "2026-12-04 08:30:00"
RIGGING, SAFETY, MEETING = "T000012", "T000006", "T000010"
NAME = "Trial run, 8 to 10 Dec"


def new(conn: sqlite3.Connection, title: str, parents: tuple[str, ...] = (), **fields) -> str:
    return tasks.create_task(conn, SETTINGS, title=title, at=AT, created_by="test", parents=parents, **fields)


def change(conn: sqlite3.Connection, task_id: str, **values) -> None:
    tasks.update_task(conn, SETTINGS, task_id, at=AT, via="test", **values)


class Trial:
    """The made-up trial and everything around it, by ID."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.dana = people.add_person(conn, "Dana Whitfield")
        self.sam = people.add_person(conn, "Sam Ortiz")
        people.add_label(conn, "Coatings")
        self.prep = new(conn, "Line prep", due="2026-12-07")
        self.meeting = new(conn, "Weekly coating meeting", meeting=True)
        self.task = new(conn, "Line 2 coating trial", state="In progress", start="2026-12-08", due="2026-12-10", deadline="2026-12-11",
                        deadline_desc="Before the line restarts", reminder="2026-12-07", urgent=True, leads=[self.dana], assignees=[self.sam],
                        lead_hours=16, assignee_hours=24, involvement={("assignee", self.sam): 50}, labels=["Coatings"],
                        references={"Change record": "CR-0001"}, current_status="Supplier booked.")
        change(conn, self.task, ties={"start": Tie(self.prep, amount=1)})
        priorities.place(conn, RIGGING, "high", at=AT, via="test")
        priorities.place(conn, self.task, "high", before=RIGGING, at=AT, via="test")
        tasks.set_key_dates(conn, self.task, [tasks.KeyDateRow("2026-12-09", None, "Line stop"), tasks.KeyDateRow("2026-12-10", None, "Samples to lab")],
                            at=AT, via="test")
        self.key_ids = [r["id"] for r in conn.execute("SELECT id FROM task_dates WHERE task = ? ORDER BY pos", (self.task,))]
        self.tests = new(conn, "Coating thickness tests", (self.task,))
        change(conn, self.tests, ties={"start": Tie(self.task, amount=2)})
        self.signoff = new(conn, "Supplier sign-off", (self.task,))
        self.lab = new(conn, "Lab results")
        change(conn, self.lab, ties={"start": Tie(self.task, point="start", amount=1, key_date=self.key_ids[1])})
        self.today_item = agenda.add_item(conn, subject=self.task, target=TODAY, note="", added=STAMP, added_by="test")
        self.agenda_item = agenda.add_item(conn, subject=self.task, target=self.meeting, note="", added=STAMP, added_by="test")
        self.own_item = agenda.add_item(conn, subject=None, target=self.task, note="Ask about the primer", added=STAMP, added_by="test")
        current.put(conn, RIGGING, 0)
        current.put(conn, self.task, None)


@pytest.fixture
def trial(sample_root):
    conn, root, fs = sample_root
    return conn, root, fs, Trial(conn)


def split_it(conn, root, fs, task_id: str, choice: split.SplitChoice | None = None):
    return split.split_off(conn, root, fs, SETTINGS, task_id, choice or split.SplitChoice(NAME), AT)


def lines(m: Model, task_id: str) -> list[tuple[str, str | None, str | None]]:
    return [(e.field, e.from_value, e.to_value) for e in m.status_log_of(task_id)]


# ---- the split ----
def test_split_makes_a_task_under_it_and_marks_the_project(trial):
    conn, root, fs, x = trial
    out = split_it(conn, root, fs, x.task)
    m = Model(conn)
    made = out.undo.new
    assert m.parents_of(made) == [x.task] and m.children_of(x.task)[-1] == made
    assert m.task(made).title == NAME and m.task(made).created_by == split.CREATED_BY
    assert m.is_project(x.task) and m.task(x.task).project
    assert (split.FIELD, None, NAME) in lines(m, x.task)
    assert out.message == (f"Split off {NAME} under Line 2 coating trial, now a project. It took the dates, the reminder, 2 key dates, "
                           "the hours, In progress, its places on Today and Now and 1 agenda item; 1 task tied to its dates follows it.")


def test_the_dates_reminder_and_hours_move(trial):
    conn, root, fs, x = trial
    made = split_it(conn, root, fs, x.task).undo.new
    m = Model(conn)
    t, n = m.task(x.task), m.task(made)
    assert (n.start, n.due, n.deadline, n.deadline_desc, n.reminder) == ("2026-12-08", "2026-12-10", "2026-12-11", "Before the line restarts", "2026-12-07")
    assert (n.lead_hours, n.assignee_hours) == (16, 24)
    assert (t.start, t.due, t.deadline, t.deadline_desc, t.reminder, t.lead_hours, t.assignee_hours) == (None, None, None, None, None, None, None)
    assert n.state == "In progress" and n.urgent and not t.urgent and t.state == "In progress"


def test_the_people_are_on_both(trial):
    conn, root, fs, x = trial
    made = split_it(conn, root, fs, x.task).undo.new
    m = Model(conn)
    for task_id in (x.task, made):
        t = m.task(task_id)
        assert (t.leads, t.assignees, t.involvement) == ([x.dana], [x.sam], {("assignee", x.sam): 50}), task_id


def test_whats_tied_to_its_dates_follows_the_new_task_and_keeps_its_dates(trial):
    conn, root, fs, x = trial
    before = Model(conn).task(x.tests)
    made = split_it(conn, root, fs, x.task).undo.new
    m = Model(conn)
    after = m.task(x.tests)
    assert after.ties["start"].source == made and (after.start, after.due) == (before.start, before.due) == ("2026-12-14", after.due)
    tie_lines = [line for line in lines(m, x.tests) if line[0] == "Start tie"]
    assert NAME in (tie_lines[-1][2] or "") and "Line 2 coating trial" in (tie_lines[-1][1] or "")


def test_its_own_ties_and_key_dates_move_with_the_ties_to_them(trial):
    conn, root, fs, x = trial
    made = split_it(conn, root, fs, x.task).undo.new
    m = Model(conn)
    assert m.task(made).ties["start"].source == x.prep and "start" not in m.task(x.task).ties
    assert [kd.id for kd in m.key_dates_of(made)] == x.key_ids and m.key_dates_of(x.task) == []
    assert m.task(x.lab).ties["start"] == Tie(made, point="start", amount=1, key_date=x.key_ids[1])
    assert m.task(x.lab).start == Model(conn).task(x.lab).start
    task_lines, new_lines = lines(m, x.task), lines(m, made)
    assert ("Start tie", None, None) not in task_lines and any(f == "Start tie" and old and new is None for f, old, new in task_lines)
    assert any(f == "Start tie" and old is None and new for f, old, new in new_lines)
    assert sum(1 for f, old, _ in task_lines if f == "Key date" and old) == 2
    assert sum(1 for f, old, new in new_lines if f == "Key date" and new and old is None) == 2


def test_a_closed_task_splits_into_a_closed_doing_and_an_open_project(sample_root):
    conn, root, fs = sample_root
    task = new(conn, "Line 3 primer trial", state="In progress", due="2026-12-03")
    item = agenda.add_item(conn, subject=task, target=TODAY, note="", added=STAMP, added_by="test")
    tasks.update_task(conn, SETTINGS, task, at=datetime(2026, 12, 4, 8, 0), via="test", state="Closed")
    assert conn.execute("SELECT how FROM agenda_items WHERE id = ?", (item,)).fetchone()["how"] == "Done"
    made = split_it(conn, root, fs, task).undo.new
    m = Model(conn)
    assert (m.task(made).state, m.task(made).closed) == ("Closed", "2026-12-04")
    assert (m.task(task).state, m.task(task).closed) == ("In progress", None)
    assert conn.execute("SELECT subject, closed IS NOT NULL AS done FROM agenda_items WHERE id = ?", (item,)).fetchone()[:] == (made, 1)
    assert not any(a.target == TODAY for a in m.agendas_on(task))


def test_the_today_item_keeps_its_place_and_now_takes_the_new_task(trial):
    conn, root, fs, x = trial
    pos = conn.execute("SELECT pos FROM agenda_items WHERE id = ?", (x.today_item,)).fetchone()["pos"]
    assert current.stored(conn) == [RIGGING, x.task]
    made = split_it(conn, root, fs, x.task).undo.new
    row = conn.execute("SELECT subject, pos, closed FROM agenda_items WHERE id = ?", (x.today_item,)).fetchone()
    assert (row["subject"], row["pos"], row["closed"]) == (made, pos, None)
    assert current.stored(conn) == [RIGGING, made]


def test_agenda_items_move_with_their_history(trial):
    conn, root, fs, x = trial
    made = split_it(conn, root, fs, x.task).undo.new
    m = Model(conn)
    assert [a.id for a in m.agendas_on(made) if a.target == x.meeting] == [x.agenda_item]
    assert [(e.field, e.to_value, e.at) for e in m.status_log_of(made) if e.target == x.meeting] == [("Agenda", "Weekly coating meeting", STAMP)]
    assert not [e for e in m.status_log_of(x.task) if e.target == x.meeting]


def test_the_priority_is_copied_just_after_it_and_urgent_moves(trial):
    conn, root, fs, x = trial
    made = split_it(conn, root, fs, x.task).undo.new
    m = Model(conn)
    ids = [r["id"] for r in conn.execute("SELECT id FROM tasks WHERE priority = 'high' ORDER BY priority_rank, id")]
    assert ids.index(made) == ids.index(x.task) + 1 and ids.index(RIGGING) == ids.index(made) + 1
    assert m.task(made).urgent and not m.task(x.task).urgent and m.task(x.task).priority == "high"


def test_what_stays(trial):
    conn, root, fs, x = trial
    save_capture(conn, root, fs, SETTINGS, CaptureDraft(content="Booked the line for the trial.", task=x.task, types={"note"}, files=[]), AT)
    named = lambda task_id: [conn.execute(f"SELECT count(*) FROM {table} WHERE {column} = ?", (task_id,)).fetchone()[0]  # noqa: E731, S608 - test's own names
                             for table, column in (("task_pages", "task"), ("captures", "task"))]
    held = named(x.task)
    waits.start(conn, Model(conn), x.task, at=STAMP, line="Asked the supplier for slots.", on=[x.sam], follow_up=None, via="test")
    made = split_it(conn, root, fs, x.task).undo.new
    m = Model(conn)
    t, n = m.task(x.task), m.task(made)
    assert t.labels == ["Coatings"] and ("Coatings", True) in m.labels_of(made)
    assert t.references == {"Change record": "CR-0001"} and n.references == {}
    assert t.current_status == "Supplier booked." and n.current_status == ""
    assert set(m.children_of(x.task)) == {x.tests, x.signoff, made}
    assert conn.execute("SELECT subject, target FROM agenda_items WHERE id = ?", (x.own_item,)).fetchone()[:] == (None, x.task)
    assert waits.current(m, x.task) is not None and waits.current(m, made) is None
    assert named(x.task) == held and sum(held) and named(made) == [0, 0]


def test_a_reminder_that_is_the_waits_follow_up_stays(sample_root):
    conn, root, fs = sample_root
    sam = people.add_person(conn, "Sam Ortiz")
    task = new(conn, "Line 2 coating trial", state="In progress", start="2026-12-08")
    follow = date(2026, 12, 9)
    reminder = waits.reminder_for(Model(conn), task, follow)
    waits.start(conn, Model(conn), task, at=STAMP, line="Asked the supplier for slots.", on=[sam], follow_up=follow, via="test")
    change(conn, task, reminder=reminder)
    m = Model(conn)
    moves = split.what_moves(m, task, DAY)
    assert moves.reminder == "" and not moves.has("reminder") and moves.wait == "Sam Ortiz"
    made = split_it(conn, root, fs, task).undo.new
    m = Model(conn)
    assert m.task(task).reminder == reminder and m.task(made).reminder is None


@pytest.mark.parametrize("part", [p for p in split.PARTS if p != "people"])
def test_unticked_parts_stay(trial, part):
    conn, root, fs, x = trial
    before = Model(conn).task(x.task)
    made = split_it(conn, root, fs, x.task, split.SplitChoice(NAME, **{part: False})).undo.new
    m = Model(conn)
    t, n = m.task(x.task), m.task(made)
    if part == "dates":
        assert (t.start, t.due, t.deadline) == (before.start, before.due, before.deadline) and n.due is None and t.ties["start"].source == x.prep
        assert m.task(x.tests).ties["start"].source == x.task
    elif part == "reminder":
        assert t.reminder == before.reminder and n.reminder is None
    elif part == "key_dates":
        assert [kd.id for kd in m.key_dates_of(x.task)] == x.key_ids and m.key_dates_of(made) == []
    elif part == "hours":
        assert (t.lead_hours, t.assignee_hours) == (16, 24) and n.lead_hours is None
    elif part == "state":
        assert n.state == "Not started" and t.urgent and n.priority is None
    elif part == "today":
        assert conn.execute("SELECT subject FROM agenda_items WHERE id = ?", (x.today_item,)).fetchone()["subject"] == x.task
        assert current.stored(conn) == [RIGGING, x.task]
    elif part == "agenda":
        assert conn.execute("SELECT subject FROM agenda_items WHERE id = ?", (x.agenda_item,)).fetchone()["subject"] == x.task


def test_unticked_people_leave_the_new_task_without_them(trial):
    conn, root, fs, x = trial
    made = split_it(conn, root, fs, x.task, split.SplitChoice(NAME, people=False)).undo.new
    m = Model(conn)
    assert (m.task(made).leads, m.task(made).assignees) == ([], []) and m.task(x.task).leads == [x.dana]


def test_refused_for_a_routine_task_a_meeting_a_collection_or_a_discarded_one(sample_root):
    conn, root, fs = sample_root
    shelf = new(conn, "Job aids", collection=True)
    gone = new(conn, "Order spare gaskets")
    tasks.set_discarded(conn, SETTINGS, gone, "Made by mistake", at=AT, via="test")
    for task_id, words in ((SAFETY, tasks.NOT_A_PROJECT), (MEETING, tasks.NOT_A_PROJECT), (shelf, tasks.NOT_A_PROJECT),
                           (gone, f"There's no task {gone}."), ("T999999", "There's no task T999999.")):
        with pytest.raises(split.SplitError) as e:
            split_it(conn, root, fs, task_id)
        assert str(e.value) == words, task_id
        assert not split.can_split(Model(conn).tasks.get(task_id))


def test_an_empty_name_is_refused(trial):
    conn, root, fs, x = trial
    count = conn.execute("SELECT count(*) FROM tasks").fetchone()[0]
    with pytest.raises(split.SplitError, match=split.NAME_IT):
        split_it(conn, root, fs, x.task, split.SplitChoice("   "))
    assert conn.execute("SELECT count(*) FROM tasks").fetchone()[0] == count


def test_template_links_on_moved_fields_end_and_undo_brings_them_back(trial):
    conn, root, fs, x = trial
    top = templates.new_template(conn, "Product trial", AT)
    conn.execute("INSERT INTO task_template (task, row_id, tree) VALUES (?, ?, ?)", (x.task, top, x.task))
    tasks.set_links(conn, x.task, {"due", "deadline", "description"}, at=AT, via="test")
    links = lambda: {r["field"] for r in conn.execute("SELECT field FROM task_links WHERE task = ?", (x.task,))}  # noqa: E731
    assert links() == {"due", "deadline", "description"}
    out = split_it(conn, root, fs, x.task)
    assert links() == {"description"}
    split.undo_split(conn, root, fs, SETTINGS, out.undo, AT)
    assert links() == {"due", "deadline", "description"}


def test_it_is_one_transaction(trial, monkeypatch):
    conn, root, fs, x = trial

    def broken(*args, **kwargs):
        raise sqlite3.OperationalError("disk I/O error")

    before = state(conn, x)
    count = conn.execute("SELECT count(*) FROM tasks").fetchone()[0]
    monkeypatch.setattr(tasks, "set_project", broken)
    with pytest.raises(sqlite3.OperationalError):
        split_it(conn, root, fs, x.task)
    assert conn.execute("SELECT count(*) FROM tasks").fetchone()[0] == count
    assert state(conn, x) == before


# ---- Undo ----
def state(conn: sqlite3.Connection, x: Trial) -> dict:
    """Everything a split changes, read from docs.db (decision 1067's test)."""
    ids = (x.task, x.tests, x.signoff, x.lab, x.prep)
    marks = ",".join("?" * len(ids))
    return {
        "tasks": [tuple(r) for r in conn.execute(f"SELECT * FROM tasks WHERE id IN ({marks}) ORDER BY id", ids)],  # noqa: S608 - placeholders only
        "ties": sorted(tuple(r) for r in conn.execute("SELECT * FROM task_ties")),
        "dates": sorted(tuple(r) for r in conn.execute("SELECT * FROM task_dates")),
        "items": sorted(tuple(r) for r in conn.execute("SELECT id, subject, pos, closed FROM agenda_items")),
        "now": current.stored(conn),
        "order": [r["id"] for r in conn.execute("SELECT id FROM tasks WHERE priority IS NOT NULL AND discarded IS NULL ORDER BY priority, priority_rank, id")],
        "links": sorted(tuple(r) for r in conn.execute("SELECT * FROM task_links")),
        "people": sorted(tuple(r) for r in conn.execute(f"SELECT task, person, role, involvement FROM task_people WHERE task IN ({marks})", ids)),  # noqa: S608 - placeholders only
    }


def test_undo_puts_everything_back(trial):
    conn, root, fs, x = trial
    before = state(conn, x)
    out = split_it(conn, root, fs, x.task)
    assert state(conn, x) != before
    back = split.undo_split(conn, root, fs, SETTINGS, out.undo, AT)
    assert state(conn, x) == before
    m = Model(conn)
    made = m.task(out.undo.new)
    assert made.discarded and made.discard_reason == split.UNDONE_REASON and made.priority is None
    assert back.message == f"Set back: Line 2 coating trial is as it was, and {NAME} is discarded. The history keeps both changes."
    assert (split.UNDONE_FIELD, None, NAME) in lines(m, x.task)


def test_undo_of_a_closed_split_closes_it_again(sample_root):
    conn, root, fs = sample_root
    task = new(conn, "Line 3 primer trial", state="In progress", due="2026-12-03")
    item = agenda.add_item(conn, subject=task, target=TODAY, note="", added=STAMP, added_by="test")
    tasks.update_task(conn, SETTINGS, task, at=datetime(2026, 12, 3, 16, 0), via="test", state="Closed")
    row = lambda: tuple(conn.execute("SELECT state, closed FROM tasks WHERE id = ?", (task,)).fetchone())  # noqa: E731
    before = row()
    out = split_it(conn, root, fs, task)
    split.undo_split(conn, root, fs, SETTINGS, out.undo, AT)
    assert row() == before == ("Closed", "2026-12-03")
    assert conn.execute("SELECT subject, how FROM agenda_items WHERE id = ?", (item,)).fetchone()[:] == (task, "Done")


def test_undo_is_refused_once_the_new_task_has_changed(trial):
    conn, root, fs, x = trial
    out = split_it(conn, root, fs, x.task)
    save_capture(conn, root, fs, SETTINGS, CaptureDraft(content="Run went well.", task=out.undo.new, types={"note"}, files=[]), AT)
    with pytest.raises(split.SplitError, match="has changed since the split"):
        split.undo_split(conn, root, fs, SETTINGS, out.undo, AT)
    out2 = split_it(conn, root, fs, x.signoff, split.SplitChoice("Sign-off visit"))
    change(conn, out2.undo.new, state="Parked")
    with pytest.raises(split.SplitError, match="Sign-off visit has changed since the split"):
        split.undo_split(conn, root, fs, SETTINGS, out2.undo, AT)
    assert not Model(conn).task(out2.undo.new).discarded


def test_what_moves_lists_only_what_is_there(trial):
    conn, root, fs, x = trial
    bare = new(conn, "Supplier audit")
    moves = split.what_moves(Model(conn), bare, DAY)
    assert [p for p in split.PARTS if moves.has(p)] == ["state"] and moves.state == "Not started"
    full = split.what_moves(Model(conn), x.task, DAY)
    assert [p for p in split.PARTS if full.has(p)] == list(split.PARTS)
    assert full.dates == "Start Tue 8 Dec, Due Thu 10 Dec, Deadline Fri 11 Dec"
    assert full.hours == "Dana Whitfield 16 h, Sam Ortiz 24 h" and not full.by_rate
    assert full.people == "Dana Whitfield (lead), Sam Ortiz"
    assert full.state == "In progress, High, Urgent" and (full.own_state, full.bucket) == ("In progress", "High")
    assert full.today == "On Today and Now" and full.agenda == ("Weekly coating meeting",) and full.tied == 1
    assert len(full.key_dates) == 2 and full.wait == ""


def test_hours_set_by_a_rate_go_with_the_dates(sample_root):
    conn, root, fs = sample_root
    dana = people.add_person(conn, "Dana Whitfield")
    task = new(conn, "Line 2 coating trial", start="2026-12-08", due="2026-12-10", leads=[dana], lead_per_day=2)
    moves = split.what_moves(Model(conn), task, DAY)
    assert moves.by_rate and moves.hours == "Dana Whitfield 2 h a day"
    made = split_it(conn, root, fs, task, split.SplitChoice(NAME, hours=False)).undo.new
    m = Model(conn)
    assert m.task(made).lead_per_day == 2 and m.task(task).lead_per_day is None


def test_the_pages_are_written(trial):
    conn, root, fs, x = trial
    made = split_it(conn, root, fs, x.task).undo.new
    page = (root / "Tasks" / x.task / "Task.md").read_text(encoding="utf-8")
    assert "| Project | Yes · [Project page](Project.md) |" in page  # its page linked since release 5.254 (decision 1182)
    assert NAME in (root / "Tasks" / made / "Task.md").read_text(encoding="utf-8")
    assert NAME in (root / "Tasks" / x.tests / "Task.md").read_text(encoding="utf-8")
